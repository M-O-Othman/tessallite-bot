"""The Live Operations summary: who is working, where, on what, and what needs attention.

Everything here is read from the coordinator's own records: job rows, result
files and the append-only events.  Counters keep strict meanings:

* fixes   - DONE jobs whose purpose is fix or implement and that changed the
            commit (a ``git_sha_observed`` event exists); not "bugs fixed";
* reviews - DONE jobs with a saved, nonempty review artefact; "completed",
            never "approved";
* tests   - jobs whose purpose is test and that ended DONE or FAILED;
* errors  - jobs that ended FAILED or BLOCKED.

A project is one configured repository.  ``project=None`` is the read-only
overview of every project.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from . import conversation, events, fleet_read, harness_defaults, narrator, scenario_runs, task_board, task_ledger, test_infra, test_queue
from .agents import harness_model
from .config import ConfigError

if TYPE_CHECKING:  # pragma: no cover
    from .coordinator import Coordinator

__all__ = ["summary", "current", "project_of_plan", "job_project", "projects"]

ATTENTION_WINDOW = timedelta(hours=24)
RECENT_DONE = timedelta(minutes=30)
FIX_PURPOSES = {"fix", "implement"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse(utc: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(utc) if utc else None
    except ValueError:
        return None


def projects(coordinator: "Coordinator") -> list[dict[str, Any]]:
    cfg = coordinator.config
    default = cfg.default_repository()
    return [
        {
            "id": repo.name,
            "label": repo.label,
            "remote": repo.remote_url,
            "default": default is not None and default.name == repo.name,
        }
        for repo in sorted(cfg.repositories.values(), key=lambda r: r.label.lower())
    ]


def job_project(coordinator: "Coordinator", repository: str | None) -> str | None:
    try:
        return coordinator.config.repository(repository).name
    except ConfigError:
        return repository


def project_of_plan(coordinator: "Coordinator", plan) -> set[str]:
    return {p for p in (job_project(coordinator, j.repository) for j in plan.jobs) if p}


def _job_rows(coordinator: "Coordinator", project: str | None, since: datetime | None = None) -> list[dict[str, Any]]:
    rows = []
    source = fleet_read.jobs(coordinator, project, since) if since else coordinator.db.execute("SELECT * FROM jobs ORDER BY id")
    for row in source:
        job = coordinator._job_view(row)
        repo = job_project(coordinator, job.repository)
        if project and repo != project:
            continue
        rows.append({"view": job, "repository": repo})
    return rows


def _event_index(coordinator: "Coordinator", job_ids: list[str] | None = None) -> dict[str, dict[str, Any]]:
    """Per job: start time, last event, observed commit, saved review.  The owner closing a job in
    Needs you is not job activity: it is left out, so the failure keeps its own time."""
    index: dict[str, dict[str, Any]] = {}
    query = "SELECT * FROM events WHERE job_id IS NOT NULL AND kind != 'needs_you_closed'"
    if job_ids is None:
        source = coordinator.db.execute(query + " ORDER BY id")
    else:
        source = (event for key in job_ids for event in coordinator.db.execute(
            query + " AND job_id=? ORDER BY id", (key,)))
    for row in source:
        item = index.setdefault(row["job_id"], {})
        item["last_event"] = {"kind": row["kind"], "utc": row["utc"]}
        if row["kind"] == "job_started":
            item["started_utc"] = row["utc"]
        elif row["kind"] == "git_sha_observed":
            item["sha"] = json.loads(row["detail_json"] or "{}").get("end_sha")
        elif row["kind"] == "review_artifact_saved":
            item["review"] = True
        elif row["kind"] in {"job_finished", "job_failed", "job_blocked", "job_stopped"}:
            item["ended_utc"] = row["utc"]
            error = json.loads(row["detail_json"] or "{}").get("error")
            if error:
                item["error"] = error
    return index


def _counters(rows: list[dict[str, Any]], index: dict[str, dict[str, Any]]) -> dict[str, int]:
    out = {"fixes": 0, "reviews": 0, "tests_passed": 0, "tests_failed": 0, "errors": 0, "active": 0, "completed": 0}
    for row in rows:
        job = row["view"]
        facts = index.get(job.id, {})
        if job.state in {"RUNNING", "QUEUED"}:
            out["active"] += 1
        if job.state == "DONE":
            out["completed"] += 1
            if job.purpose in FIX_PURPOSES and facts.get("sha"):
                out["fixes"] += 1
            if facts.get("review"):
                out["reviews"] += 1
        if job.purpose == "test" and job.state in {"DONE", "FAILED"}:
            out["tests_passed" if job.state == "DONE" else "tests_failed"] += 1
        if job.state in {"FAILED", "BLOCKED"}:
            out["errors"] += 1
    return out


def _unreachable(coordinator: "Coordinator") -> set[str]:
    return {
        name for name in coordinator.config.machines
        if events.last_for_machine(coordinator.db, name) == "machine_unreachable"
    }


def _job_card(row: dict[str, Any], facts: dict[str, Any]) -> dict[str, Any]:
    """A job as the page shows it, built once per read.  Its instructions (``task``) are read
    only for the cards shown with them (``_with_task``): reading every job's file on every read
    took seconds under the coordinator lock once the history held thousands of jobs."""
    job = row["view"]
    return {
        "id": job.id,
        "plan_id": job.plan_id,
        "short_id": job.short_id,
        "state": job.state,
        "waiting_approval": job.state == "QUEUED" and job.approval == "required",
        "machine": job.machine,
        "harness": job.agent,
        "operator": job.operator,
        "bot": job.operator,
        "repository": row["repository"],
        "branch": job.branch,
        "mode": job.mode,
        "purpose": job.purpose,
        "task": "",
        "started_utc": facts.get("started_utc"),
        "latest_sha": facts.get("sha"),
        "last_event": facts.get("last_event"),
        "error": facts.get("error"),
    }


def _with_task(coordinator: "Coordinator", card: dict[str, Any]) -> dict[str, Any]:
    """The card with the first 240 characters of its job's instructions."""
    instructions = coordinator.plan_dir(card["plan_id"]) / card["short_id"] / "instructions.txt"
    card["task"] = instructions.read_text(encoding="utf-8").strip()[:240] if instructions.is_file() else ""
    return card


def _merged_today(coordinator: "Coordinator", project: str | None, today: str) -> list[str]:
    """Branches merged today, from the routine history (clearing the panel does not touch it)."""
    with coordinator._lock:
        rows = coordinator.db.execute(
            "SELECT DISTINCT r.subject FROM scenario_history h JOIN scenario_runs r ON r.id = h.run_id "
            "WHERE h.outcome = 'merged' AND h.utc >= ? AND (? IS NULL OR r.project = ?) ORDER BY r.subject",
            (today, project, project)).fetchall()
    return [row[0] for row in rows]


def clear_completed(coordinator: "Coordinator", project: str | None) -> int:
    """The owner clears completed branches from the right panel: runs finished so far are left
    out of the loop board.  Nothing is deleted; histories and the day's counts keep them."""
    if project:
        coordinator.config.repository(project)   # an unknown project is refused
    names = [project] if project else [p["id"] for p in projects(coordinator)]
    moment = _now().isoformat()
    with coordinator._lock:
        hidden = coordinator.db.execute(
            "SELECT COUNT(*) FROM scenario_runs WHERE state = 'DONE' AND project IN (%s)"
            % ",".join("?" * len(names)), names).fetchone()[0] if names else 0
        for name in names:
            conversation.state_set(coordinator.db, narrator.cleared_key(name), moment)
        events.record(coordinator.db, "loop_board_cleared", repository=project, runs=hidden)
        coordinator.db.commit()
    return int(hidden)


def close_failure(coordinator: "Coordinator", job_id: str) -> str:
    """The owner closes a failed or blocked job from Needs you: it counts as settled
    (events.settled), so Needs you and the watch leave it out.  Nothing else changes: the job and
    its task keep their state and history.  A later failure of the same kind shows again."""
    with coordinator._lock:
        row = coordinator.db.execute(
            "SELECT plan_id, repository, branch, state FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            raise ConfigError(f"there is no job {job_id}")
        if row["state"] not in {"FAILED", "BLOCKED"}:
            raise ValueError(f"{job_id} is {row['state'].lower()}; only a failed or blocked job can be closed")
        events.record(coordinator.db, "needs_you_closed", plan_id=row["plan_id"], job_id=job_id,
                      repository=row["repository"], branch=row["branch"])
        coordinator.db.commit()
    return job_id


def _scenario_run(coordinator: "Coordinator", run: dict[str, Any]) -> dict[str, Any]:
    """A run without its snapshot, plus the tool its current step uses (for the live network).
    The tool as configured now, which is what the loop driver runs; the contract pinned to the
    run only for a tool no longer configured."""
    snapshot = run.get("snapshot") or {}
    step = next((s for s in snapshot.get("steps", []) if s.get("event") == run.get("event")), {})
    tool = step.get("tool", "")
    contract = (snapshot.get("tool_contracts") or {}).get(tool) or {}
    live = coordinator.config.tools.get(tool)
    item = {k: v for k, v in run.items() if k != "snapshot"}
    item.update(tool=tool, tool_label=(live.label if live else contract.get("label")) or tool,
                adapter=live.adapter if live else contract.get("adapter", ""), task=step.get("task", ""))
    return item


def _operator_status(jobs: list[dict[str, Any]], unreachable: bool) -> str:
    states = [j["state"] for j in jobs]
    if unreachable and "RUNNING" in states:
        return "Unknown"
    if "RUNNING" in states:
        return "Working"
    if any(j["waiting_approval"] for j in jobs):
        return "Waiting"
    if "QUEUED" in states:
        return "Queued"
    if jobs and jobs[-1]["state"] in {"BLOCKED", "FAILED"}:
        return "Blocked"
    if jobs and jobs[-1]["state"] == "DONE":
        ended = _parse((jobs[-1].get("last_event") or {}).get("utc"))
        if ended and _now() - ended < RECENT_DONE:
            return "Completed"
    return "Unknown" if unreachable else "Idle"


def _busy_elsewhere(coordinator, project: str | None) -> set[str]:
    """Bots running a job in another project; only the fact is shown, never the work."""
    if not project:
        return set()
    rows = coordinator.db.execute(
        "SELECT DISTINCT operator FROM jobs WHERE state = 'RUNNING' AND operator IS NOT NULL "
        "AND (repository IS NULL OR repository != ?)", (project,)).fetchall()
    return {r["operator"] for r in rows}


def _operators(coordinator, rows, index, unreachable, cards: dict[str, dict[str, Any]],
               project: str | None = None, *, live: bool = False) -> list[dict[str, Any]]:
    """The team for one project: Bots whose machine has a checkout of it (all Bots for all projects)."""
    cfg = coordinator.config
    elsewhere = _busy_elsewhere(coordinator, project)
    groups: dict[str, dict[str, Any]] = {}
    for op in cfg.operators.values():
        machine = cfg.machines.get(op.machine)
        if project and not (machine and cfg.checkout(machine, project)):
            continue  # cannot work on this project: not part of its team
        groups[op.name] = {
            "id": op.name, "name": op.display_name, "avatar": op.avatar, "configured": True,
            "description": op.description, "personality": op.personality, "machine": op.machine,
            "roles": [cfg.roles[r].label for r in op.roles if r in cfg.roles],
            "harnesses": list(cfg.operator_harnesses(op)), "preferred_harness": op.preferred_harness,
            "rows": [],
        }
    # Bots by the machine they work on: a job given to no Bot still runs in a Bot's
    # container, and when exactly one Bot lives there it is that Bot's work
    residents: dict[str, list[str]] = {}
    for op in cfg.operators.values():
        residents.setdefault(op.machine, []).append(op.name)
    for row in rows:
        job = row["view"]
        key = job.operator if job.operator in groups else None
        if key is None and job.operator is None:
            sole = residents.get(job.machine, [])
            key = sole[0] if len(sole) == 1 and sole[0] in groups else None
        if key is None:
            # no Bot can be named (none or several live on the machine): shown under its
            # real machine and harness, nothing invented
            key = f"{job.machine}/{job.agent}"
            groups.setdefault(key, {
                "id": key, "name": f"{job.machine} · {job.agent}", "avatar": None, "configured": False,
                "description": "", "machine": job.machine, "harnesses": [job.agent],
                "preferred_harness": job.agent, "rows": [],
            })
        groups[key]["rows"].append(row)
    out = []
    for group in groups.values():
        rows_ = group.pop("rows")
        own = [cards[r["view"].id] for r in rows_]
        current = next((c for c in reversed(own) if c["state"] == "RUNNING"), None) or next(
            (c for c in reversed(own) if c["state"] == "QUEUED"), None)
        is_unreachable = group["machine"] in unreachable
        group.update(
            status=_operator_status(own, is_unreachable),
            machine_reachable=not is_unreachable,
            active_harness=current["harness"] if current else group["preferred_harness"],
        )
        bot = cfg.operators.get(group["id"]) if group["configured"] else None
        chosen = cfg.model_for(bot, group["active_harness"]) if bot else ("", "")
        model, effort = running_model(coordinator, group["machine"], group["active_harness"], *chosen)
        group.update(model=model, effort=effort)
        group["current"] = current
        if not live:
            group.update(
                last_event=max((c["last_event"] for c in own if c["last_event"]), key=lambda e: e["utc"], default=None),
                latest_sha=next((c["latest_sha"] for c in reversed(own) if c["latest_sha"]), None),
                counters=_counters(rows_, index),
            )
        group["activity"] = narrator.activity_line(group["status"], current or (own[-1] if own else None))
        if group["configured"] and group["status"] in {"Idle", "Completed"} and group["id"] in elsewhere:
            group.update(status="Elsewhere", activity=narrator.activity_line("Elsewhere", None))
        # a configured Bot is always listed; a machine-and-harness group without a Bot
        # only while it has live work (old finished or failed work alone is not shown)
        if group["configured"] or group["status"] in {"Working", "Queued", "Waiting"}:
            out.append(group)
    order = {"Working": 0, "Unknown": 1, "Waiting": 2, "Queued": 3, "Blocked": 4, "Completed": 5, "Idle": 6}
    out.sort(key=lambda g: (order.get(g["status"], 9), g["name"].lower()))
    return out


def running_model(coordinator, machine: str, harness: str | None, chosen: str = "",
                  chosen_effort: str = "") -> tuple[str, str]:
    """(model, effort) a harness runs on a machine: the Bot's own choice, else the model its
    arguments name, else its own settings file there; '' when none of them says."""
    agent = coordinator.config.agents.get(harness or "")
    if agent is None:
        return chosen, chosen_effort
    file_model, file_effort = harness_defaults.defaults(coordinator, machine, agent.name)
    return (chosen or harness_model(agent) or file_model), (chosen_effort or file_effort)


def _branches(rows, index, cards: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    keyed: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        if row["view"].branch:
            keyed.setdefault((row["repository"], row["view"].branch), []).append(row)
    out = []
    for (repo, branch), rows_ in keyed.items():
        own = [cards[r["view"].id] for r in rows_]
        last = max((c["last_event"]["utc"] for c in own if c["last_event"]), default=None)
        out.append({
            "repository": repo,
            "branch": branch,
            "operators": sorted({c["operator"] or f"{c['machine']} · {c['harness']}" for c in own}),
            "counters": _counters(rows_, index),
            "latest_sha": next((c["latest_sha"] for c in reversed(own) if c["latest_sha"]), None),
            "last_activity_utc": last,
        })
    out.sort(key=lambda b: b["last_activity_utc"] or "", reverse=True)
    out.sort(key=lambda b: -b["counters"]["active"])  # stable: active first, newest first within
    return out


def current(coordinator: "Coordinator", project: str | None = None) -> dict[str, Any]:
    """Read the current assignments and recent outcomes without reconciling past jobs."""
    if project:
        coordinator.config.repository(project)
    scope = " AND project=?" if project else ""
    params = (project,) if project else ()
    with coordinator._lock:
        db = coordinator.db
        runs = [_scenario_run(coordinator, r) for r in scenario_runs.dashboard_runs(coordinator, project)]
        lanes = narrator.loop_board(coordinator, runs, include_history=False)
        jobs = []
        for row in db.execute("SELECT * FROM jobs WHERE state IN ('QUEUED','RUNNING') ORDER BY id"):
            repository = job_project(coordinator, row["repository"])
            if project and repository != project:
                continue
            job = coordinator._job_view(row)
            jobs.append(_job_card({"view": job, "repository": repository}, {}))
        changes = [dict(row) for row in db.execute(
            "SELECT project,branch,title,state,blocker,executor,created_utc,next_action, "
            "json_extract(context_json, '$.routine') AS routine, json_extract(context_json, '$.plan') AS plan_id "
            "FROM work_tasks t "
            "WHERE source_key GLOB 'change:*' AND state IN ('QUEUED','RUNNING','ASSIGNED','BLOCKED','FAILED')"
            + scope + " AND NOT EXISTS (SELECT 1 FROM work_tasks n WHERE n.project=t.project "
            "AND n.branch=t.branch AND n.source_key GLOB 'change:*' AND n.created_utc>t.created_utc) "
            "ORDER BY created_utc", params)]
        results = [dict(row) for row in db.execute(
            "SELECT project,branch,title,state,trigger_ref AS plan_id,updated_utc, "
            "json_extract(evidence_json,'$.verification') AS verification, "
            "json_extract(evidence_json,'$.end_sha') AS end_sha FROM work_tasks "
            "WHERE source_type='job' AND state IN ('COMPLETED','FAILED','BLOCKED')"
            + scope + " AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.id=substr(source_key,5) "
            "AND j.state IN ('RUNNING','QUEUED')) ORDER BY updated_utc DESC LIMIT ?",
            (*params, coordinator.config.web.visible_cards or -1))]
        return {"project": project, "lanes": lanes, "jobs": jobs, "results": results, "changes": changes,
                "bots": [{"id": op.name, "name": op.display_name} for op in coordinator.config.operators.values()
                         if not project or coordinator.config.checkout(coordinator.config.machines[op.machine], project)],
                "service": narrator.service_flag(coordinator.config) or narrator.loop_flag(coordinator, project)}


def summary(coordinator: "Coordinator", project: str | None = None, event_limit: int = 40, *, live: bool = False) -> dict[str, Any]:
    """Everything the Live Operations panel shows, for one project or all.

    The coordinator's single database connection is shared with the scheduler thread, so the
    whole read happens under its lock (a concurrent use fails with sqlite3.InterfaceError).
    """
    with coordinator._lock:
        return _summary(coordinator, project, event_limit, live)


def _summary(coordinator: "Coordinator", project: str | None, event_limit: int, live: bool) -> dict[str, Any]:
    if project:
        coordinator.config.repository(project)  # unknown project: ConfigError
    since = _now() - ATTENTION_WINDOW
    rows = _job_rows(coordinator, project, since if live else None)
    index = _event_index(coordinator, [r["view"].id for r in rows] if live else None)
    unreachable = _unreachable(coordinator)
    views = {r["view"].id: r["view"] for r in rows}
    cards = {r["view"].id: _job_card(r, index.get(r["view"].id, {})) for r in rows}
    active = [c if live else _with_task(coordinator, c) for c in cards.values() if c["state"] in {"RUNNING", "QUEUED"}]
    attention = []
    default = coordinator.config.default_repository()
    for c in cards.values():
        ended = _parse((c["last_event"] or {}).get("utc"))
        if c["waiting_approval"]:
            attention.append({"kind": "approval", "job": c, "text": f"{c['id']} waits for approval"})
        elif c["state"] in {"BLOCKED", "FAILED"} and (ended is None or ended >= since) \
                and not events.settled(coordinator.db, c["branch"], c["purpose"], (c["last_event"] or {}).get("utc"),
                                       repository=c["repository"], default=default.name if default else None):
            result = coordinator.job_result(views[c["id"]]) or {}
            reason = result.get("error") or c["error"] or "no reason recorded"
            if not live:
                _with_task(coordinator, c)
            attention.append({"kind": c["state"].lower(), "job": c, "reason": str(reason)[:300],
                              "text": f"{c['id']} {c['state'].lower()}: {str(reason)[:200]}"})
    for machine in sorted(unreachable):
        attention.append({"kind": "unreachable", "machine": machine, "text": f"machine {machine} does not answer"})
    service = narrator.service_flag(coordinator.config)
    if service and service["mode"] == "pause":   # a restart drain ends by itself; a pause waits for the owner
        attention.append({"kind": "paused", "text": service["text"], "since": service["since"]})
    runs = [_scenario_run(coordinator, run) for run in scenario_runs.current_runs(coordinator, project)]
    team = _operators(coordinator, rows, index, unreachable, cards, project, live=live)
    today = _now().date().isoformat()
    shared = {
        "project": project, "bots": team, "attention": attention, "service": service,
        "visible_cards": coordinator.config.web.visible_cards,
        "loop": narrator.loop_board(coordinator, runs), "loop_off": narrator.loop_flag(coordinator, project),
        "board": task_board.rows(coordinator, project),
        "test_queue": test_queue.status(), "test_infra": test_infra.status(coordinator),
    }
    if live:
        # Job events maintain the ledger. Only the full report repairs older records.
        reviews = coordinator.db.execute(
            "SELECT COUNT(*) FROM events WHERE kind='review_artifact_saved' AND utc>=? AND utc<? "
            "AND (? IS NULL OR repository=? OR repository IS NULL)", (today, today + "T99", project, project)).fetchone()[0]
        return {
            **shared,
            "machines": fleet_read.machines(coordinator, cards, unreachable),
            "task_brief": fleet_read.brief(coordinator.db, project, today),
            "counts": {"waiting": sum(1 for c in active if c["waiting_approval"])},
            "today": {"reviews": reviews, "merged": _merged_today(coordinator, project, today)},
        }
    branches = _branches(rows, index, cards)
    task_ledger.reconcile_jobs(coordinator)
    coordinator.db.commit()
    task_brief = task_ledger.brief(coordinator.db, project)
    task_brief["narration"] = task_ledger.narration(task_brief)
    work_items = task_ledger.list_tasks(coordinator.db, project=project, limit=60)
    day_events = events.on_day(coordinator.db, project, today)
    return {
        **shared,
        "projects": projects(coordinator),
        # every lane once; the page reads the loop list below, so a run's context stays on the server
        "scenario_runs": [{k: v for k, v in run.items() if k != "context"} for run in runs],
        "tasks": work_items,
        "task_brief": task_brief,
        "counts": {
            "running": sum(1 for c in active if c["state"] == "RUNNING"),
            "queued": sum(1 for c in active if c["state"] == "QUEUED" and not c["waiting_approval"]),
            "waiting": sum(1 for c in active if c["waiting_approval"]),
            "blocked": sum(1 for a in attention if a["kind"] in {"blocked", "failed"}),
            "unreachable": len(unreachable),
            "active_branches": sum(1 for b in branches if b["counters"]["active"]),
        },
        "today": {
            "completed": sum(1 for e in day_events if e["kind"] == "job_finished"),
            "reviews": sum(1 for e in day_events if e["kind"] == "review_artifact_saved"),
            "branches_touched": len({(e["repository"], e["branch"]) for e in day_events if e["branch"]}),
            "approvals_requested": sum(1 for e in day_events if e["kind"] == "approval_required"),
            "merged": _merged_today(coordinator, project, today),
        },
        "operators": team,
        "active": active,
        "branches": branches,
        "events": events.recent(coordinator.db, project, event_limit),
        "last_updated_utc": _now().isoformat(),
    }
