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
from typing import TYPE_CHECKING, Any

from . import events
from .branches import sanitize_ref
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


def list_runs(coordinator: "Coordinator", project: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    with coordinator._lock:
        if project:
            coordinator.config.repository(project)
            rows = coordinator.db.execute(
                "SELECT * FROM scenario_runs WHERE project = ? ORDER BY id DESC LIMIT ?",
                (project, min(max(limit, 1), 500)),
            )
        else:
            rows = coordinator.db.execute(
                "SELECT * FROM scenario_runs ORDER BY id DESC LIMIT ?",
                (min(max(limit, 1), 500),),
            )
        return [_row(row) for row in rows.fetchall()]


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
) -> dict[str, Any]:
    """Submitting a branch records work, never automatically starts a tool."""
    with coordinator._lock:
        scenario: ScenarioDefinition | None = coordinator.config.scenarios.get(scenario_name)
        if not scenario or not scenario.enabled or project not in scenario.projects:
            raise ConfigError(f"scenario {scenario_name!r} is not enabled for project {project!r}")
        coordinator.config.repository(project)
        if not branch or sanitize_ref(branch) != branch:
            raise ConfigError("branch must be a valid, unchanged Git ref name")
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
            (scenario.name, project, branch, "QUEUED", scenario.start_event,
                 json.dumps(doc), json.dumps(payload, sort_keys=True), moment, moment),
            )
        except sqlite3.IntegrityError:
            coordinator.db.rollback()
            raise ConfigError(f"branch {branch!r} is already enrolled in this scenario") from None
        events.record(coordinator.db, "scenario_enqueued", repository=project, branch=branch,
                      scenario=scenario.name, run_id=cursor.lastrowid, event=scenario.start_event)
        coordinator.db.commit()
        return _row(_get(coordinator, cursor.lastrowid))


def claim(
    coordinator: "Coordinator", tool: str, *, project: str | None = None,
) -> dict[str, Any] | None:
    """A registered tool runner requests its next turn; oldest waiting branch wins.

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
        runs.sort(key=lambda r: (
            0 if (_definition(r).get("integration_branch") == r["subject"]) else 1,
            r["last_claimed_utc"] or r["created_utc"], r["id"],
        ))
        for run in runs:
            snapshot = _definition(run)
            step = next((s for s in snapshot["steps"] if s["event"] == run["event"]), None)
            if step is None or step["tool"] != tool:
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
            }
        return None


def complete(
    coordinator: "Coordinator", run_id: int, claim_token: str,
    outcome: str, evidence: dict[str, Any],
) -> dict[str, Any]:
    """Advance only on the current tool's attested outcome; preserve full audit history."""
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
        turns = run["transitions"] + 1
        if turns > 500:
            raise ConfigError("scenario exceeded 500 transitions; pause and inspect the loop")
        next_state = {
            "$done": "DONE", "$blocked": "BLOCKED", "$pause": "PAUSED",
        }.get(target, "QUEUED")
        now = _now()
        updated = coordinator.db.execute(
            "UPDATE scenario_runs SET state = ?, event = ?, transitions = ?, "
            "claim_token = NULL, claimed_utc = NULL, updated_utc = ? "
            "WHERE id = ? AND state = 'RUNNING' AND claim_token = ?",
            (next_state, target if next_state == "QUEUED" else run["event"],
             turns, now, run_id, claim_token),
        )
        if updated.rowcount != 1:
            coordinator.db.rollback()
            raise ConfigError("scenario task was already completed or claimed elsewhere")
        coordinator.db.execute(
            "INSERT INTO scenario_history (run_id, utc, event, tool, outcome, next_event, evidence_json) "
            "VALUES (?,?,?,?,?,?,?)",
            (run_id, now, run["event"], step["tool"], outcome, target,
             json.dumps(evidence, sort_keys=True, default=str)),
        )
        events.record(coordinator.db, "scenario_outcome", repository=run["project"],
                      branch=run["subject"], scenario=run["scenario"], run_id=run_id,
                      event=run["event"], tool=step["tool"], outcome=outcome, next_event=target)
        coordinator.db.commit()
        return _row(_get(coordinator, run_id))
