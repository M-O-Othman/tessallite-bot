"""Durable, fair, opt-in scenario queues.

A scenario runs its *declared* events. Tool adapters claim one event and return
one declared outcome. This module never runs external commands, grants trust,
merges a branch or invents tool success.
"""
from __future__ import annotations

import json
import secrets
import sqlite3
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Callable

from . import events, routines, task_ledger
from .branches import is_protected, protected_set, sanitize_ref
from .models import ConfigError
from .scenario_defs import ScenarioDefinition, describe_scenario
from .tool_registry import describe_tool

if TYPE_CHECKING:
    from .coordinator import Coordinator

SCENARIO_SCHEMA = """
CREATE TABLE IF NOT EXISTS scenario_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  scenario TEXT NOT NULL,
  project TEXT NOT NULL,
  subject TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'QUEUED',
  event TEXT NOT NULL,
  snapshot_json TEXT NOT NULL,
  context_json TEXT NOT NULL DEFAULT '{}',
  transitions INTEGER NOT NULL DEFAULT 0,
  claim_token TEXT,
  claimed_utc TEXT,
  last_claimed_utc TEXT,
  created_utc TEXT NOT NULL,
  updated_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS scenario_run_queue
 ON scenario_runs(state, project, last_claimed_utc, id);
CREATE UNIQUE INDEX IF NOT EXISTS scenario_one_active_branch
 ON scenario_runs(scenario, project, subject)
 WHERE state IN ('QUEUED','RUNNING','PAUSED');
CREATE INDEX IF NOT EXISTS scenario_lane_latest ON scenario_runs(project,scenario,subject,id);
CREATE INDEX IF NOT EXISTS scenario_recent ON scenario_runs(state,updated_utc DESC);
CREATE INDEX IF NOT EXISTS scenario_project_recent ON scenario_runs(state,project,updated_utc DESC);
CREATE TABLE IF NOT EXISTS scenario_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL,
  utc TEXT NOT NULL,
  event TEXT NOT NULL,
  tool TEXT NOT NULL,
  outcome TEXT NOT NULL,
  next_event TEXT NOT NULL,
  evidence_json TEXT NOT NULL,
  FOREIGN KEY (run_id) REFERENCES scenario_runs(id)
);
CREATE INDEX IF NOT EXISTS history_run_latest ON scenario_history(run_id,id);
CREATE TABLE IF NOT EXISTS integration_trust (
  scenario TEXT NOT NULL,
  project TEXT NOT NULL,
  branch TEXT NOT NULL,
  trusted INTEGER NOT NULL,
  sha TEXT,
  reason TEXT NOT NULL DEFAULT '',
  updated_utc TEXT NOT NULL,
  PRIMARY KEY (scenario, project, branch)
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["context"] = json.loads(item.pop("context_json"))
    item["snapshot"] = json.loads(item.pop("snapshot_json"))
    item.pop("claim_token", None)
    return item


def _definition(run: sqlite3.Row) -> dict[str, Any]:
    return json.loads(run["snapshot_json"])


def list_runs(coordinator: "Coordinator", project: str | None = None) -> list[dict[str, Any]]:
    """Every run, newest first: the Routines page's run history (it shows a set number of finished
    runs and opens the rest from its "+N more" button).  The live views read ``current_runs``."""
    with coordinator._lock:
        if project:
            coordinator.config.repository(project)
        rows = coordinator.db.execute(
            "SELECT * FROM scenario_runs WHERE (? IS NULL OR project = ?) ORDER BY id DESC", (project, project))
        return [_row(row) for row in rows.fetchall()]


def dashboard_runs(coordinator: "Coordinator", project: str | None) -> list[dict[str, Any]]:
    """Every open lane, then recent completions. Older attempts belong in branch history."""
    scope = " AND r.project = ?" if project else ""
    params = (project,) if project else ()
    latest = (" AND NOT EXISTS (SELECT 1 FROM scenario_runs newer WHERE newer.project=r.project "
              "AND newer.scenario=r.scenario AND newer.subject=r.subject AND newer.id>r.id)")
    active = coordinator.db.execute(
        "SELECT r.* FROM scenario_runs r WHERE r.state IN ('RUNNING','QUEUED','PAUSED','BLOCKED')"
        + scope + latest + " ORDER BY r.id DESC", params).fetchall()
    completed = coordinator.db.execute(
        "SELECT r.* FROM scenario_runs r WHERE r.state='DONE'" + scope + latest
        + " ORDER BY r.updated_utc DESC LIMIT ?", (*params, coordinator.config.web.visible_cards or -1))
    return [_row(row) for row in (*active, *completed)]


def current_runs(coordinator: "Coordinator", project: str | None = None) -> list[dict[str, Any]]:
    """The newest run of every branch in every routine, newest first: each lane once, however many
    the loop holds.  The fleet chart, the side panel and the Chief's status read every lane; a view
    shows what fits and keeps the rest in its overflow (owner, 12 Dec 2026: with 53 lanes open the
    chart showed one of seven lanes being merged, because it read the newest 40 runs only)."""
    with coordinator._lock:
        if project:
            coordinator.config.repository(project)
        rows = coordinator.db.execute(
            "SELECT * FROM scenario_runs WHERE id IN (SELECT MAX(id) FROM scenario_runs "
            "WHERE (? IS NULL OR project = ?) GROUP BY scenario, project, subject) ORDER BY id DESC",
            (project, project))
        return [_row(row) for row in rows.fetchall()]


def get(coordinator: "Coordinator", run_id: int) -> dict[str, Any]:
    """One run by its id (ConfigError when unknown)."""
    with coordinator._lock:
        return _row(_get(coordinator, run_id))


def _get(coordinator: "Coordinator", run_id: int) -> sqlite3.Row:
    row = coordinator.db.execute("SELECT * FROM scenario_runs WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        raise ConfigError(f"unknown scenario run #{run_id}")
    return row


def history(coordinator: "Coordinator", run_id: int) -> list[dict[str, Any]]:
    with coordinator._lock:
        _get(coordinator, run_id)
        return [
            {**dict(row), "evidence": json.loads(row["evidence_json"])}
            for row in coordinator.db.execute(
                "SELECT * FROM scenario_history WHERE run_id = ? ORDER BY id", (run_id,)
            )
        ]


def enqueue(
    coordinator: "Coordinator", scenario_name: str, project: str, branch: str,
    *, sha: str | None = None, context: dict[str, Any] | None = None,
    start_event: str | None = None,
) -> dict[str, Any]:
    """Submitting a branch records work, never automatically starts a tool.

    ``start_event`` lets the loop driver start an integration-branch run at the
    event its scenario policy names; owners always start at the scenario start.
    """
    with coordinator._lock:
        scenario: ScenarioDefinition | None = coordinator.config.scenarios.get(scenario_name)
        if not scenario or not scenario.enabled or project not in scenario.projects:
            raise ConfigError(f"scenario {scenario_name!r} is not enabled for project {project!r}")
        repository = coordinator.config.repository(project)
        first_event = start_event or scenario.start_event
        if first_event not in scenario.steps:
            raise ConfigError(f"scenario {scenario_name!r} has no event {first_event!r}")
        if not branch or sanitize_ref(branch) != branch:
            raise ConfigError("branch must be a valid, unchanged Git ref name")
        if is_protected(branch, protected_set(repository.protected_branches,
                                              coordinator.config.worker.protected_branches)):
            # a fixer would push to it and the merge step would write it: never in a routine
            raise ConfigError(f"{branch} is a protected branch; routines never work on it")
        if sha is not None and (len(sha) != 40 or any(c not in "0123456789abcdefABCDEF" for c in sha)):
            raise ConfigError("submitted SHA must be a full 40-character commit id")
        if context is not None and (not isinstance(context, dict) or len(json.dumps(context)) > 16_000):
            raise ConfigError("scenario context must be a JSON object smaller than 16 KB")
        active = coordinator.db.execute(
            "SELECT id FROM scenario_runs WHERE scenario = ? AND project = ? "
            "AND subject = ? AND state IN ('QUEUED','RUNNING','PAUSED')",
            (scenario_name, project, branch),
        ).fetchone()
        if active:
            raise ConfigError(f"branch {branch!r} is already active in scenario run #{active['id']}")
        moment = _now()
        payload = dict(context or {})
        payload["integration"] = bool(scenario.integration_branch and branch == scenario.integration_branch)
        if sha:
            payload["submitted_sha"] = sha.lower()
        doc = describe_scenario(scenario)
        # Pin Tool signatures to this run so later catalog edits cannot silently
        # rewrite the LLM parameter contract mid-automation.
        doc["tool_contracts"] = {
            step.tool: describe_tool(coordinator.config.tools[step.tool])
            for step in scenario.steps.values() if step.tool in coordinator.config.tools
        }
        try:
            cursor = coordinator.db.execute(
                "INSERT INTO scenario_runs "
            "(scenario, project, subject, state, event, snapshot_json, context_json, created_utc, updated_utc) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (scenario.name, project, branch, "QUEUED", first_event,
                 json.dumps(doc), json.dumps(payload, sort_keys=True), moment, moment),
            )
        except sqlite3.IntegrityError:
            coordinator.db.rollback()
            raise ConfigError(f"branch {branch!r} is already enrolled in this scenario") from None
        first = scenario.steps[first_event]
        task_ledger.scenario_step(
            coordinator.db, run_id=cursor.lastrowid, index=0, project=project,
            scenario=scenario.name, branch=branch, event=first_event,
            task=first.task, tool=first.tool,
            trigger_type="event" if context and context.get("enrolled_by") == "loop driver after merge"
                else "manual", trigger_ref=first_event,
        )
        events.record(coordinator.db, "scenario_enqueued", repository=project, branch=branch,
                      scenario=scenario.name, run_id=cursor.lastrowid, event=first_event)
        supersede_older(coordinator, scenario.name, project, branch, cursor.lastrowid)
        coordinator.db.commit()
        return _row(_get(coordinator, cursor.lastrowid))


def supersede_older(coordinator: "Coordinator", scenario: str, project: str, branch: str, newer: int) -> list[int]:
    """Older blocked runs of a branch that has a newer run are history, not current work.

    Their state becomes SUPERSEDED and their open tasks are cancelled, so no report, panel or
    Chief of Staff answer counts the branch as stuck on an attempt that was replaced.
    """
    with coordinator._lock:
        older = [r["id"] for r in coordinator.db.execute(
            "SELECT id FROM scenario_runs WHERE scenario = ? AND project = ? AND subject = ? "
            "AND state = 'BLOCKED' AND id < ?", (scenario, project, branch, newer))]
        for run_id in older:
            coordinator.db.execute("UPDATE scenario_runs SET state = 'SUPERSEDED', updated_utc = ? WHERE id = ?",
                                   (_now(), run_id))
            for task in coordinator.db.execute(
                    "SELECT id FROM work_tasks WHERE run_id = ? AND state NOT IN ('COMPLETED','CANCELLED')",
                    (run_id,)).fetchall():
                task_ledger.change(coordinator.db, task["id"], state="CANCELLED",
                                   outcome=f"Replaced by run #{newer}", next_action="None",
                                   actor="scenario engine")
        return older


def claim(
    coordinator: "Coordinator", tool: str, *, project: str | None = None,
    accept: "Callable[[dict[str, Any]], bool] | None" = None,
    priority: "Callable[[dict[str, Any]], int] | None" = None,
    max_wait_seconds: float = 0,
) -> dict[str, Any] | None:
    """A registered tool runner requests its next turn.

    The integration branch first; then a branch that has waited at its step longer than
    ``max_wait_seconds`` (0: never), the longest first, so no branch waits for ever behind
    others; then the higher ``priority`` (computed by the caller from the run's context); then
    the branch that waited longest.

    The caller's identity and capacity are verified by the tool adapter layer,
    not by claiming to be a Bot here. This is a queue primitive, not a dispatcher.
    """
    with coordinator._lock:
        args: list[Any] = []
        sql = "SELECT * FROM scenario_runs WHERE state = 'QUEUED'"
        if project:
            coordinator.config.repository(project)
            sql += " AND project = ?"
            args.append(project)
        runs = coordinator.db.execute(sql, args).fetchall()
        # Integration branch takes first turn in its own configured scenario;
        # per-tool capacity still comes from the eventual executable adapter.
        overdue_before = (datetime.now(timezone.utc).timestamp() - max_wait_seconds) if max_wait_seconds else None

        def overdue(r: sqlite3.Row) -> bool:
            return overdue_before is not None and datetime.fromisoformat(r["updated_utc"]).timestamp() < overdue_before

        runs.sort(key=lambda r: (
            0 if (_definition(r).get("integration_branch") == r["subject"]) else 1,
            0 if overdue(r) else 1, r["updated_utc"] if overdue(r) else "",
            -(priority(json.loads(r["context_json"])) if priority else 0),
            r["last_claimed_utc"] or r["created_utc"], r["id"],
        ))
        for run in runs:
            snapshot = _definition(run)
            step = next((s for s in snapshot["steps"] if s["event"] == run["event"]), None)
            if step is None or step["tool"] != tool:
                continue
            if not routines.is_on(coordinator.db, run["scenario"]):
                continue  # the owner's switch is off: the branch waits in the queue
            if accept is not None and not accept(
                {"run_id": run["id"], "scenario": run["scenario"], "project": run["project"],
                 "branch": run["subject"], "event": run["event"], "snapshot": snapshot}
            ):
                continue
            token = secrets.token_hex(24)
            now = _now()
            updated = coordinator.db.execute(
                "UPDATE scenario_runs SET state = 'RUNNING', claim_token = ?, "
                "claimed_utc = ?, last_claimed_utc = ?, updated_utc = ? "
                "WHERE id = ? AND state = 'QUEUED'",
                (token, now, now, now, run["id"]),
            )
            if updated.rowcount != 1:
                coordinator.db.rollback()
                continue
            task = task_ledger.scenario_step(
                coordinator.db, run_id=run["id"], index=run["transitions"],
                project=run["project"], scenario=run["scenario"],
                branch=run["subject"], event=run["event"],
                task=step["task"], tool=tool,
            )
            task_ledger.change(coordinator.db, task["id"], state="RUNNING",
                               executor=tool, progress="Tool accepted this step.",
                               next_action="Awaiting tool result", actor="scenario engine")
            # the work order's optional context: what the run knows when the step starts
            task_ledger.set_context(coordinator.db, task["id"], task_ledger.run_context(
                run["project"], run["subject"], json.loads(run["context_json"])))
            events.record(coordinator.db, "scenario_tool_claimed", repository=run["project"],
                          branch=run["subject"], scenario=run["scenario"], run_id=run["id"],
                          event=run["event"], tool=tool)
            coordinator.db.commit()
            return {
                "run_id": run["id"], "scenario": run["scenario"], "project": run["project"],
                "branch": run["subject"], "event": run["event"], "task": step["task"],
                "tool": step["tool"], "outcomes": step["outcomes"],
                "tool_contract": snapshot.get("tool_contracts", {}).get(step["tool"]),
                "context": json.loads(run["context_json"]), "claim_token": token,
                "step_index": run["transitions"], "work_task": task["id"],
            }
        return None


def complete(
    coordinator: "Coordinator", run_id: int, claim_token: str,
    outcome: str, evidence: dict[str, Any], context_patch: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Advance only on the current tool's attested outcome; preserve full audit history.

    ``context_patch`` carries facts later steps need (the reviewed SHA, the
    report path); it is merged into the run context in the same transaction.
    """
    with coordinator._lock:
        run = _get(coordinator, run_id)
        if run["state"] != "RUNNING" or not secrets.compare_digest(run["claim_token"] or "", claim_token):
            raise ConfigError("scenario result does not match the currently claimed task")
        snapshot = _definition(run)
        step = next(s for s in snapshot["steps"] if s["event"] == run["event"])
        target = step["outcomes"].get(outcome)
        if target is None:
            raise ConfigError(f"{step['event']!r} has no declared outcome {outcome!r}")
        if not isinstance(evidence, dict) or not evidence or len(json.dumps(evidence)) > 64_000:
            raise ConfigError("tool results require bounded, nonempty evidence")
        # Generic quality gates are configuration, not code for a specific tool.
        # Missing or false evidence can never advance a protected outcome.
        for rule in (step.get("required_evidence") or {}).get(outcome, []):
            path, equals, expected = rule.partition("=")
            value = evidence
            for field in path.split("."):
                value = value.get(field) if isinstance(value, dict) else None
            if equals:
                valid = (value is (expected == "true"))
            else:
                valid = value is not None and value is not False and value != "" and value != []
            if not valid:
                raise ConfigError(
                    f"cannot accept outcome {outcome!r}: evidence {rule!r} is absent or failing"
                )
        merged_context = json.loads(run["context_json"])
        # the step is done: its passing failures are spent, so the next time the run reaches it
        # (the next cycle) it has all its attempts; a failure that ends the step re-records them.
        # Its fixer questions are spent the same way: max_fixer_questions counts the questions of
        # one pass through the step, not of the branch's whole life (it never reset, so every
        # question of a lane past its third went to the owner in every later cycle).
        merged_context.pop(f"attempts:{run['event']}", None)
        merged_context.pop(f"questions:{run['event']}", None)
        # a provider limit held this step; the step is done (perhaps on another harness), so the
        # hold is spent. Kept, it held the next step, whose tool the limit never touched.
        merged_context.pop("hold_until", None)
        merged_context.update(context_patch or {})
        if len(json.dumps(merged_context)) > 64_000:
            raise ConfigError("scenario context must stay smaller than 64 KB")
        turns = run["transitions"] + 1
        if turns > 500:
            raise ConfigError("scenario exceeded 500 transitions; pause and inspect the loop")
        next_state = {
            "$done": "DONE", "$blocked": "BLOCKED", "$pause": "PAUSED",
        }.get(target, "QUEUED")
        now = _now()
        try:
            updated = coordinator.db.execute(
                "UPDATE scenario_runs SET state = ?, event = ?, transitions = ?, context_json = ?, "
                "claim_token = NULL, claimed_utc = NULL, updated_utc = ? "
                "WHERE id = ? AND state = 'RUNNING' AND claim_token = ?",
                (next_state, target if next_state == "QUEUED" else run["event"],
                 turns, json.dumps(merged_context, sort_keys=True), now, run_id, claim_token),
            )
            if updated.rowcount != 1:
                coordinator.db.rollback()
                raise ConfigError("scenario task was already completed or claimed elsewhere")
            recorded = task_ledger.by_source(coordinator.db, f"scenario:{run_id}:{run['transitions']}")
            if recorded is None:
                recorded = task_ledger.scenario_step(
                    coordinator.db, run_id=run_id, index=run["transitions"],
                    project=run["project"], scenario=run["scenario"],
                    branch=run["subject"], event=step["event"],
                    task=step["task"], tool=step["tool"],
                )
            coordinator.db.execute(
                "INSERT INTO scenario_history (run_id, utc, event, tool, outcome, next_event, evidence_json) "
                "VALUES (?,?,?,?,?,?,?)",
                (run_id, now, run["event"], step["tool"], outcome, target,
                 # the step's task (its work order) is named, so its history can show the task's steps
                 json.dumps({**evidence, "work_task": recorded["id"]}, sort_keys=True, default=str)),
            )
            factual = dict(evidence)
            if isinstance(factual.get("counts"), dict) and factual.get("report"):
                factual["head_sha"] = merged_context.get("head_sha")
            failed = target in {"$blocked", "$pause"} or outcome.lower() in {
                "failed", "error", "timeout", "blocked", "review_failed"
            }
            next_step = next((item for item in snapshot["steps"] if item["event"] == target), None)
            reason = str(evidence.get("error") or evidence.get("reason") or outcome)[:1500]
            task_ledger.change(
                coordinator.db, recorded["id"],
                state="BLOCKED" if target in {"$blocked", "$pause"} else "FAILED" if failed else "COMPLETED",
                outcome=outcome if not failed else None,
                completion=(str(evidence.get("summary") or outcome)[:200] if not failed else None),
                progress="Step finished: " + outcome,
                blocker=reason if failed else None,
                evidence=factual,
                next_action=(next_step["task"][:250] if next_step
                             else "Workflow complete" if next_state == "DONE"
                             else "Attention required"),
                actor="scenario engine",
            )
            if next_step is not None:
                task_ledger.scenario_step(
                    coordinator.db, run_id=run_id, index=turns,
                    project=run["project"], scenario=run["scenario"],
                    branch=run["subject"], event=target, task=next_step["task"],
                    tool=next_step["tool"], parent_id=recorded["id"],
                    trigger_type="outcome", trigger_ref=outcome,
                )
            events.record(coordinator.db, "scenario_outcome", repository=run["project"],
                          branch=run["subject"], scenario=run["scenario"], run_id=run_id,
                          event=run["event"], tool=step["tool"], outcome=outcome, next_event=target)
        except Exception:
            # Revert the scenario claim and its audit task together on any error.
            coordinator.db.rollback()
            raise
        coordinator.db.commit()
        return _row(_get(coordinator, run_id))


def attach(coordinator: "Coordinator", run_id: int, claim_token: str, facts: dict[str, Any]) -> None:
    """Record facts about a claimed task in progress (for example its plan id), so a restart can resume it."""
    with coordinator._lock:
        run = _get(coordinator, run_id)
        if run["state"] != "RUNNING" or not secrets.compare_digest(run["claim_token"] or "", claim_token):
            raise ConfigError("scenario task is no longer claimed by this runner")
        context = json.loads(run["context_json"])
        context.update(facts)
        coordinator.db.execute(
            "UPDATE scenario_runs SET context_json = ?, updated_utc = ? WHERE id = ?",
            (json.dumps(context, sort_keys=True), _now(), run_id),
        )
        record = task_ledger.by_source(coordinator.db, f"scenario:{run_id}:{run['transitions']}")
        if record and record["state"] == "RUNNING":
            tool_plan = facts.get("loop_plan")
            bot = facts.get("loop_bot")
            if tool_plan:
                task_ledger.link_plan(coordinator.db, str(tool_plan), record["id"])
            task_ledger.change(
                coordinator.db, record["id"],
                owner=str(bot) if bot else None,
                progress="Executing assigned work" if tool_plan else "Tool progress recorded",
                executor=str(bot) if bot else None,
                next_action="Await result and verify evidence",
                actor="scenario engine",
            )
        coordinator.db.commit()


def release(coordinator: "Coordinator", run_id: int, claim_token: str, reason: str) -> None:
    """Give a claimed task back to the queue unchanged (a tool could not start it)."""
    with coordinator._lock:
        updated = coordinator.db.execute(
            "UPDATE scenario_runs SET state = 'QUEUED', claim_token = NULL, claimed_utc = NULL, "
            "updated_utc = ? WHERE id = ? AND state = 'RUNNING' AND claim_token = ?",
            (_now(), run_id, claim_token),
        )
        if updated.rowcount == 1:
            run = _get(coordinator, run_id)
            task = task_ledger.by_source(coordinator.db, f"scenario:{run_id}:{run['transitions']}")
            if task:
                task_ledger.change(
                    coordinator.db, task["id"], state="BLOCKED",
                    blocker=reason[:1500] or "Tool could not start",
                    progress="Retry pending",
                    next_action="Retry when capacity or dependency is available",
                    actor="scenario engine",
                )
            events.record(coordinator.db, "scenario_task_released", repository=run["project"],
                          branch=run["subject"], scenario=run["scenario"], run_id=run_id,
                          event=run["event"], reason=reason[:300])
        coordinator.db.commit()


def pause(coordinator: "Coordinator", run_id: int, claim_token: str, reason: str) -> None:
    """A claimed step waits for the owner: the run keeps its step and context until it is queued again."""
    with coordinator._lock:
        updated = coordinator.db.execute(
            "UPDATE scenario_runs SET state = 'PAUSED', claim_token = NULL, claimed_utc = NULL, "
            "updated_utc = ? WHERE id = ? AND state = 'RUNNING' AND claim_token = ?",
            (_now(), run_id, claim_token),
        )
        if updated.rowcount != 1:
            raise ConfigError("scenario task is no longer claimed by this runner")
        run = _get(coordinator, run_id)
        events.record(coordinator.db, "scenario_paused", repository=run["project"], branch=run["subject"],
                      scenario=run["scenario"], run_id=run_id, event=run["event"], reason=reason[:300])
        coordinator.db.commit()


def requeue(coordinator: "Coordinator", run_id: int, facts: dict[str, Any], *,
            event: str | None = None, outcome: str | None = None) -> dict[str, Any]:
    """A paused run goes back to the queue, with ``facts`` added to its context: at its own step,
    or at ``event`` as the paused step's ``outcome`` (an owner's decision chose it)."""
    with coordinator._lock:
        run = _get(coordinator, run_id)
        if run["state"] != "PAUSED":
            raise ConfigError(f"run {run_id} is {run['state'].lower()}, not waiting for an answer")
        context = {**json.loads(run["context_json"]), **facts}
        snapshot = _definition(run)
        turns = run["transitions"]
        if event is not None and event != run["event"]:
            step = next(s for s in snapshot["steps"] if s["event"] == run["event"])
            following = next((s for s in snapshot["steps"] if s["event"] == event), None)
            if following is None or step["outcomes"].get(outcome or "") != event:
                raise ConfigError(f"{run['event']!r} has no outcome {outcome!r} leading to {event!r}")
            turns += 1
            moment = _now()
            coordinator.db.execute(
                "INSERT INTO scenario_history (run_id, utc, event, tool, outcome, next_event, evidence_json) "
                "VALUES (?,?,?,?,?,?,?)",
                (run_id, moment, run["event"], step["tool"], outcome, event,
                 json.dumps({"decided_by": "owner"})))
            task_ledger.scenario_step(
                coordinator.db, run_id=run_id, index=turns, project=run["project"], scenario=run["scenario"],
                branch=run["subject"], event=event, task=following["task"], tool=following["tool"],
                trigger_type="outcome", trigger_ref=outcome)
            events.record(coordinator.db, "scenario_outcome", repository=run["project"], branch=run["subject"],
                          scenario=run["scenario"], run_id=run_id, event=run["event"], tool=step["tool"],
                          outcome=outcome, next_event=event)
        coordinator.db.execute(
            "UPDATE scenario_runs SET state = 'QUEUED', event = ?, transitions = ?, context_json = ?, "
            "updated_utc = ? WHERE id = ?",
            (event or run["event"], turns, json.dumps(context, sort_keys=True), _now(), run_id))
        events.record(coordinator.db, "scenario_enqueued", repository=run["project"], branch=run["subject"],
                      scenario=run["scenario"], run_id=run_id, event=event or run["event"], resumed=True)
        coordinator.db.commit()
        return _row(_get(coordinator, run_id))


def update_paused(coordinator: "Coordinator", run_id: int, facts: dict[str, Any]) -> None:
    """Add facts to a run that waits for the owner, which keeps waiting (a decision in parts)."""
    with coordinator._lock:
        run = _get(coordinator, run_id)
        if run["state"] != "PAUSED":
            raise ConfigError(f"run {run_id} is {run['state'].lower()}, not waiting for an answer")
        context = {**json.loads(run["context_json"]), **facts}
        coordinator.db.execute("UPDATE scenario_runs SET context_json = ?, updated_utc = ? WHERE id = ?",
                               (json.dumps(context, sort_keys=True), _now(), run_id))
        coordinator.db.commit()


def finish_paused(coordinator: "Coordinator", run_id: int, reason: str, *,
                  outcome: str = "closed_by_owner", by: str = "owner") -> dict[str, Any]:
    """A waiting run is done as it is: the owner ended it, or (``outcome="parked"``, by the loop)
    its owner question was parked so merges go on (:mod:`tessallite_bot.loop_parking`)."""
    with coordinator._lock:
        run = _get(coordinator, run_id)
        if run["state"] != "PAUSED":
            raise ConfigError(f"run {run_id} is {run['state'].lower()}, not waiting for an answer")
        moment = _now()
        coordinator.db.execute("UPDATE scenario_runs SET state = 'DONE', transitions = transitions + 1, "
                               "updated_utc = ? WHERE id = ?", (moment, run_id))
        coordinator.db.execute(
            "INSERT INTO scenario_history (run_id, utc, event, tool, outcome, next_event, evidence_json) "
            "VALUES (?,?,?,?,?,?,?)",
            (run_id, moment, run["event"], by, outcome, "$done", json.dumps({"reason": reason[:500]})))
        for task in coordinator.db.execute(
                "SELECT id FROM work_tasks WHERE run_id = ? AND state NOT IN ('COMPLETED','CANCELLED')",
                (run_id,)).fetchall():
            task_ledger.change(coordinator.db, task["id"], state="COMPLETED", outcome=outcome,
                               completion=reason[:200], evidence={"decided_by": by, "reason": reason[:500]},
                               next_action="Workflow complete", actor=by)
        coordinator.db.commit()
        return _row(_get(coordinator, run_id))


def clear_holds(coordinator: "Coordinator", project: str | None = None, branch: str | None = None) -> list[str]:
    """Waiting runs held by a provider limit are offered again now (the owner says it has ended);
    the branches released."""
    with coordinator._lock:
        rows = coordinator.db.execute(
            "SELECT id, subject, context_json FROM scenario_runs WHERE state = 'QUEUED' "
            "AND json_extract(context_json, '$.hold_until') IS NOT NULL"
            + (" AND project = ?" if project else "") + (" AND subject = ?" if branch else ""),
            tuple(v for v in (project, branch) if v)).fetchall()
        for row in rows:
            context = json.loads(row["context_json"])
            context.pop("hold_until", None)
            coordinator.db.execute("UPDATE scenario_runs SET context_json = ?, updated_utc = ? WHERE id = ?",
                                   (json.dumps(context, sort_keys=True), _now(), row["id"]))
        coordinator.db.commit()
        return [row["subject"] for row in rows]


def held(coordinator: "Coordinator", project: str | None = None) -> list[dict[str, str]]:
    """Waiting runs held by a provider limit, with the time it ends (facts for the Chief of Staff)."""
    with coordinator._lock:
        rows = coordinator.db.execute(
            "SELECT subject, json_extract(context_json, '$.hold_until') AS until FROM scenario_runs "
            "WHERE state = 'QUEUED' AND json_extract(context_json, '$.hold_until') IS NOT NULL"
            + (" AND project = ?" if project else ""), (project,) if project else ()).fetchall()
    return [{"branch": row["subject"], "held_until": row["until"]} for row in rows]


def resume(coordinator: "Coordinator", scenario: str, project: str, branch: str) -> dict[str, Any] | None:
    """A paused run of this branch goes back to the queue at the step where it paused.

    So does a run stopped after its attempts ran out while it holds a fix's saved work (a fix
    that ran out of time) or a merge's resolved files (owner, 15 Dec 2026): it starts again at
    that step with fresh attempts and the work, so the hours already spent are not lost.
    """
    with coordinator._lock:
        row = coordinator.db.execute(
            "SELECT * FROM scenario_runs WHERE scenario = ? AND project = ? AND subject = ? "
            "AND (state = 'PAUSED' OR (state = 'BLOCKED' AND (json_extract(context_json, '$.resume_from') IS NOT NULL "
            "OR json_extract(context_json, '$.merge_saved') IS NOT NULL))) "
            "ORDER BY id DESC LIMIT 1",
            (scenario, project, branch)).fetchone()
        if row is None:
            return None
        if any(r["subject"] == branch for r in coordinator.db.execute(
                "SELECT subject FROM scenario_runs WHERE scenario = ? AND project = ? AND state IN ('QUEUED','RUNNING')",
                (scenario, project))):
            return None   # the branch already has a newer run
        context = json.loads(row["context_json"])
        if row["state"] == "BLOCKED":
            context.pop(f"attempts:{row['event']}", None)
        coordinator.db.execute("UPDATE scenario_runs SET state = 'QUEUED', context_json = ?, claim_token = NULL, "
                               "updated_utc = ? WHERE id = ?",
                               (json.dumps(context, sort_keys=True), _now(), row["id"]))
        events.record(coordinator.db, "scenario_enqueued", repository=project, branch=branch,
                      scenario=scenario, run_id=row["id"], event=row["event"], resumed=True)
        coordinator.db.commit()
        return _row(_get(coordinator, row["id"]))


def restart(coordinator: "Coordinator", run_id: int, claim_token: str, reason: str,
            start_event: str, facts: dict[str, Any] | None = None) -> None:
    """Send a claimed run back to a review step (the branch moved after its review), with
    ``facts`` added (what the next review covers)."""
    with coordinator._lock:
        run = _get(coordinator, run_id)
        context = json.loads(run["context_json"])
        for stale in ("report_path", "counts", "head_sha", "loop_plan", "decision"):
            context.pop(stale, None)
        context.update(facts or {})
        moment = _now()
        updated = coordinator.db.execute(
            "UPDATE scenario_runs SET state = 'QUEUED', event = ?, transitions = transitions + 1, "
            "context_json = ?, claim_token = NULL, claimed_utc = NULL, updated_utc = ? "
            "WHERE id = ? AND state = 'RUNNING' AND claim_token = ?",
            (start_event, json.dumps(context, sort_keys=True), moment, run_id, claim_token))
        if updated.rowcount != 1:
            coordinator.db.rollback()
            raise ConfigError("scenario task was already completed or claimed elsewhere")
        coordinator.db.execute(
            "INSERT INTO scenario_history (run_id, utc, event, tool, outcome, next_event, evidence_json) "
            "VALUES (?,?,?,?,?,?,?)",
            (run_id, moment, run["event"], "loop", "restarted", start_event, json.dumps({"reason": reason[:500]})))
        events.record(coordinator.db, "scenario_task_released", repository=run["project"],
                      branch=run["subject"], scenario=run["scenario"], run_id=run_id,
                      event=run["event"], reason=reason[:300])
        coordinator.db.commit()


def claimed(coordinator: "Coordinator") -> list[dict[str, Any]]:
    """Tasks currently claimed, with their tokens: only the loop driver uses this, to resume after a restart."""
    with coordinator._lock:
        rows = coordinator.db.execute("SELECT * FROM scenario_runs WHERE state = 'RUNNING'").fetchall()
        result = []
        for row in rows:
            snapshot = _definition(row)
            step = next((s for s in snapshot["steps"] if s["event"] == row["event"]), None)
            result.append({
                "run_id": row["id"], "scenario": row["scenario"], "project": row["project"],
                "branch": row["subject"], "event": row["event"], "claim_token": row["claim_token"],
                "task": step["task"] if step else "", "tool": step["tool"] if step else "",
                "outcomes": step["outcomes"] if step else {},
                "context": json.loads(row["context_json"]), "snapshot": snapshot,
                "step_index": row["transitions"],
            })
        return result


def note(coordinator: "Coordinator", run_id: int, facts: dict[str, Any]) -> None:
    """Add facts to a run waiting in the queue (no claim is held on it)."""
    with coordinator._lock:
        run = _get(coordinator, run_id)
        if run["state"] != "QUEUED":
            raise ConfigError(f"run {run_id} is {run['state'].lower()}, not waiting in the queue")
        context = {**json.loads(run["context_json"]), **facts}
        coordinator.db.execute("UPDATE scenario_runs SET context_json = ?, updated_utc = ? WHERE id = ?",
                               (json.dumps(context, sort_keys=True), _now(), run_id))
        coordinator.db.commit()


def merge_events(coordinator: "Coordinator", scenario: str) -> list[str]:
    """The steps of a routine that merge a branch into its integration branch (chief_merge)."""
    definition = coordinator.config.scenarios.get(scenario)
    tools = coordinator.config.tools
    return [event for event, step in (definition.steps.items() if definition else ())
            if step.tool in tools and tools[step.tool].adapter == "chief_merge"]


def converged_subjects(coordinator: "Coordinator", scenario: str, project: str) -> set[str]:
    """Branches whose run is queued for, in, or waiting for the owner at its merge step: their
    fixing is over (3 Dec 2026: X13 and X22 waited for the owner's answer at the merge and held two
    of the four places under the fixer cap, so the lanes queued first did not start)."""
    events = merge_events(coordinator, scenario)
    if not events:
        return set()
    with coordinator._lock:
        return {row["subject"] for row in coordinator.db.execute(
            f"SELECT subject FROM scenario_runs WHERE scenario = ? AND project = ? AND state IN ('QUEUED','RUNNING','PAUSED') "
            f"AND event IN ({','.join('?' * len(events))})", (scenario, project, *events))}


def active_subjects(coordinator: "Coordinator", scenario: str, project: str,
                    states: tuple[str, ...] = ("QUEUED", "RUNNING", "PAUSED")) -> set[str]:
    with coordinator._lock:
        return {
            row["subject"] for row in coordinator.db.execute(
                "SELECT subject FROM scenario_runs WHERE scenario = ? AND project = ? "
                f"AND state IN ({','.join('?' * len(states))})", (scenario, project, *states),
            )
        }


def trust(coordinator: "Coordinator", scenario: str, project: str, branch: str) -> dict[str, Any]:
    """An integration branch nobody has merged into yet is trusted."""
    with coordinator._lock:
        row = coordinator.db.execute(
            "SELECT * FROM integration_trust WHERE scenario = ? AND project = ? AND branch = ?",
            (scenario, project, branch),
        ).fetchone()
        if row is None:
            # never reviewed here: no trusted starting point until the owner sets one or a
            # review passes (an absent integration branch is handled by the merge gate)
            return {"trusted": False, "sha": None, "reason": "no trusted starting point yet",
                    "updated_utc": None}
        return {"trusted": bool(row["trusted"]), "sha": row["sha"], "reason": row["reason"],
                "updated_utc": row["updated_utc"]}


def last_review_records(coordinator: "Coordinator", scenario: str, project: str, subject: str) -> frozenset[str]:
    """The tracker records the subject's last review registered (its ``hub_records``); empty when
    that review found nothing."""
    with coordinator._lock:
        rows = coordinator.db.execute(
            "SELECT h.evidence_json FROM scenario_history h JOIN scenario_runs r ON r.id = h.run_id "
            "WHERE r.scenario = ? AND r.project = ? AND r.subject = ? ORDER BY h.id DESC",
            (scenario, project, subject)).fetchall()
    for (evidence,) in rows:
        found = json.loads(evidence or "{}")
        if "report" in found and "counts" in found:   # a review's row, not the Chief's or a fixer's
            return frozenset(str(v) for v in (found.get("hub_records") or {}).values())
    return frozenset()


def merged_lanes(coordinator: "Coordinator", scenario: str, project: str, integration: str) -> list[str]:
    """Every lane merged into the integration branch, from its runs' ``batch_branches`` (owner,
    5 Dec 2026: the merged lanes' open findings are addressed by the next integration fixes, also
    after the run that merged them has ended)."""
    with coordinator._lock:
        rows = coordinator.db.execute(
            "SELECT context_json FROM scenario_runs WHERE scenario = ? AND project = ? AND subject = ? "
            "ORDER BY id", (scenario, project, integration)).fetchall()
    found: dict[str, None] = {}
    for (context,) in rows:
        for lane in json.loads(context or "{}").get("batch_branches") or []:
            found[str(lane)] = None
    # a batch also lists lanes its merge sent back to their fixer (6 Dec 2026: X13's open records
    # went to the integration fixer while X13's own fixer worked on them): only a lane whose
    # latest run is DONE has merged
    with coordinator._lock:
        done = {subject for subject, state in coordinator.db.execute(
            "SELECT subject, state FROM scenario_runs r WHERE scenario = ? AND project = ? AND id = "
            "(SELECT MAX(id) FROM scenario_runs WHERE scenario = r.scenario AND project = r.project "
            "AND subject = r.subject)", (scenario, project)).fetchall() if state == "DONE"}
    return [lane for lane in found if lane in done]


def set_trust(
    coordinator: "Coordinator", scenario: str, project: str, branch: str,
    *, trusted: bool, sha: str | None, reason: str,
) -> None:
    with coordinator._lock:
        coordinator.db.execute(
            "INSERT INTO integration_trust (scenario, project, branch, trusted, sha, reason, updated_utc) "
            "VALUES (?,?,?,?,?,?,?) ON CONFLICT(scenario, project, branch) DO UPDATE SET "
            "trusted = excluded.trusted, sha = excluded.sha, reason = excluded.reason, "
            "updated_utc = excluded.updated_utc",
            (scenario, project, branch, int(trusted), sha, reason[:2000], _now()),
        )
        events.record(coordinator.db, "integration_trust", repository=project, branch=branch,
                      scenario=scenario, trusted=trusted, sha=sha, reason=reason[:300])
        coordinator.db.commit()


def adopt_definition(coordinator: "Coordinator", scenario: ScenarioDefinition) -> int:
    """Open runs of a changed routine follow its saved definition from their next step on.

    A run whose current step the routine no longer has keeps the definition it started with.
    Tool contracts pinned to a run stay pinned; only a tool the change adds gets its contract.
    Returns the number of runs that took the new definition.
    """
    doc = describe_scenario(scenario)
    adopted = 0
    with coordinator._lock:
        rows = coordinator.db.execute(
            "SELECT id, event, snapshot_json FROM scenario_runs WHERE scenario = ? "
            "AND state IN ('QUEUED','RUNNING','PAUSED')", (scenario.name,)).fetchall()
        for row in rows:
            old = json.loads(row["snapshot_json"])
            if row["event"] not in scenario.steps:
                continue
            pinned = old.get("tool_contracts", {})
            fresh = {**doc, "tool_contracts": {
                **{step.tool: describe_tool(coordinator.config.tools[step.tool])
                   for step in scenario.steps.values()
                   if step.tool in coordinator.config.tools and step.tool not in pinned},
                **pinned}}
            if fresh == old:
                continue
            coordinator.db.execute("UPDATE scenario_runs SET snapshot_json = ? WHERE id = ?",
                                   (json.dumps(fresh), row["id"]))
            adopted += 1
        coordinator.db.commit()
    return adopted
