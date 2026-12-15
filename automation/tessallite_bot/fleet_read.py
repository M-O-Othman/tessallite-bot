"""Read the records the Fleet screen uses without materialising its historical report."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .coordinator import Coordinator


def jobs(coordinator: "Coordinator", project: str | None, since: datetime) -> list[sqlite3.Row]:
    """Active work, unsettled failure candidates and the last job that sets each Bot's status."""
    config, db = coordinator.config, coordinator.db
    default = config.default_repository()
    scope = ""
    params = ()
    if project:
        scope = " AND repository=?"
        if default and default.name == project:
            scope = " AND (repository=? OR repository IS NULL OR repository='')"
        params = (project,)
    marked = {r["id"]: r for r in db.execute(
        "SELECT * FROM jobs WHERE state IN ('QUEUED','RUNNING')" + scope, params)}
    for row in db.execute(
            "SELECT * FROM jobs WHERE state IN ('FAILED','BLOCKED')" + scope +
            " AND COALESCE((SELECT utc FROM events WHERE job_id=jobs.id AND kind!='needs_you_closed' "
            "ORDER BY id DESC LIMIT 1), ?) >= ?", (*params, since.isoformat(), since.isoformat())):
        marked[row["id"]] = row
    # Jobs without a named operator count for the sole resident on that machine.
    # Keep the same id ordering used by the full report, including after a restart.
    for column, names in (("operator", config.operators), ("machine", config.machines)):
        unnamed = " AND operator IS NULL" if column == "machine" else ""
        for name in names:
            row = db.execute(f"SELECT * FROM jobs WHERE {column}=?" + unnamed + scope +
                             " ORDER BY id DESC LIMIT 1", (name, *params)).fetchone()
            if row:
                marked[row["id"]] = row
    # Operators can move between machines. Keep the last finished job on each
    # machine even when its operator has since taken another assignment.
    for name in config.machines:
        row = db.execute("SELECT * FROM jobs WHERE machine=? AND state NOT IN ('RUNNING','QUEUED')" +
                         scope + " ORDER BY id DESC LIMIT 1", (name, *params)).fetchone()
        if row:
            marked[row["id"]] = row
    return [marked[key] for key in sorted(marked)]


def brief(db: sqlite3.Connection, project: str | None, today: str) -> dict[str, Any]:
    """Job details linked to a parent task are excluded, just as in the full briefing."""
    where = " WHERE NOT (source_type='job' AND parent_id IS NOT NULL)"
    params = ()
    if project:
        where += " AND project=?"
        params = (project,)
    counts = {row["state"].lower(): row["n"] for row in db.execute(
        "SELECT state, COUNT(*) AS n FROM work_tasks" + where +
        " AND state IN ('RUNNING','BLOCKED','FAILED') GROUP BY state", params)}
    completed = db.execute(
        "SELECT COUNT(*) FROM work_tasks" + where +
        " AND state='COMPLETED' AND completed_utc>=? AND completed_utc<?",
        (*params, today, today + "T99")).fetchone()[0]
    upcoming = db.execute(
        "SELECT title,owner,branch FROM work_tasks" + where +
        " AND state IN ('QUEUED','ASSIGNED') AND (branch IS NULL OR branch='') "
        "ORDER BY updated_utc DESC, rowid DESC", params)
    return {"counts": counts, "today": {"completed": completed}, "next": [dict(row) for row in upcoming]}


def recent_steps(coordinator: "Coordinator", project: str | None, limit: int) -> list[dict[str, Any]]:
    """Bounded replay in recorded order. Exclude tool input, output and evidence payloads."""
    if project:
        coordinator.config.repository(project)
    scope = "WHERE r.project=?" if project else ""
    params = (project, limit) if project else (limit,)
    with coordinator._lock:
        rows = coordinator.db.execute(
            "SELECT h.run_id, h.utc, h.event, h.outcome, h.next_event, "
            "r.project, r.scenario AS routine, r.subject AS branch "
            "FROM scenario_history h JOIN scenario_runs r ON r.id=h.run_id "
            + scope + " ORDER BY h.id DESC LIMIT ?", params
        ).fetchall()
    return [dict(row) for row in reversed(rows)]


def machines(coordinator: "Coordinator", cards: dict[str, dict[str, Any]], unreachable: set[str]) -> list[dict[str, Any]]:
    """Include quiet workers and test slots. Job details follow the selected project."""
    from .loop_adapters import settings

    cfg = coordinator.config
    test_agent = settings().get("lane_tests_agent")
    inventory = []
    for name, machine in cfg.machines.items():
        assigned = [card for card in cards.values() if card["machine"] == name]
        current = [card for card in assigned if card["state"] in {"RUNNING", "QUEUED"}]
        previous = max((card for card in assigned if card["state"] not in {"RUNNING", "QUEUED"}),
                       key=lambda card: (card["last_event"] or {}).get("utc") or "", default=None)
        inventory.append({
            "name": name, "enabled": machine.enabled, "capacity": cfg.machine_capacity(machine),
            "capabilities": list(machine.capabilities), "agents": list(machine.agents),
            "operators": [op.display_name for op in cfg.operators.values() if op.machine == name],
            "test_slot": test_agent in machine.agents, "unreachable": name in unreachable,
            "jobs": current, "previous": previous,
        })
    return inventory
