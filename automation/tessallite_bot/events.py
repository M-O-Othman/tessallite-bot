"""Append-only activity events: what the coordinator actually observed.

Each event is written where the fact is observed (a dispatch, a collected
result, a saved review artefact, a commit id, a machine that does not answer).
Nothing here infers progress: there is no "testing" or "reviewing" stage unless
a job with that purpose exists, and no event is ever edited or deleted.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

__all__ = ["EVENTS_SCHEMA", "EVENT_KINDS", "record", "recent", "last_for_machine", "settled"]

EVENTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  utc TEXT NOT NULL,
  kind TEXT NOT NULL,
  plan_id TEXT,
  job_id TEXT,
  machine TEXT,
  repository TEXT,
  branch TEXT,
  operator TEXT,
  detail_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS events_plan_kind ON events(plan_id,kind,utc) WHERE plan_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS events_job ON events(job_id,id) WHERE job_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS events_machine_status ON events(machine,id)
 WHERE kind IN ('machine_unreachable','machine_reachable');
CREATE INDEX IF NOT EXISTS events_repository ON events (repository, id);
-- settled(): the finishes after a failure, read for every failure Needs you shows (12 Dec 2026:
-- without it each read scanned every event, 3.6 s for one Live Operations read)
CREATE INDEX IF NOT EXISTS events_kind_utc ON events (kind, utc);
"""

EVENT_KINDS = (
    "job_started",
    "job_finished",
    "job_blocked",
    "job_failed",
    "job_stopped",
    "approval_required",
    "review_artifact_saved",
    "git_sha_observed",
    "machine_unreachable",
    "machine_reachable",
    "machine_set_aside",
    "scenario_enqueued",
    "scenario_tool_claimed",
    "scenario_outcome",
    "tool_executed",
    "scenario_task_released",
    "scenario_paused",
    "lane_yielded",
    "fixer_question",
    "fixer_answered",
    "owner_case_asked",
    "owner_case_answer",
    "merge_owner_asked",
    "integration_trust",
    "hub_records_closed",
    "loop_activity",
    "work_task_changed",
    "hub_findings_registered",
    "hub_registration_failed",
    "config_reloaded",
    "config_reload_failed",
    "service_restart",
    "service_drain",
    "service_resumed",
    "loop_board_cleared",
    "needs_you_closed",
    "provider_limits_challenged",
)


def record(
    db: sqlite3.Connection,
    kind: str,
    *,
    plan_id: str | None = None,
    job_id: str | None = None,
    machine: str | None = None,
    repository: str | None = None,
    branch: str | None = None,
    operator: str | None = None,
    **detail: Any,
) -> None:
    if kind not in EVENT_KINDS:
        raise ValueError(f"unknown event kind {kind!r}")
    db.execute(
        "INSERT INTO events (utc, kind, plan_id, job_id, machine, repository, branch, operator, detail_json) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (
            datetime.now(timezone.utc).isoformat(),
            kind,
            plan_id,
            job_id,
            machine,
            repository,
            branch,
            operator,
            json.dumps(detail, sort_keys=True, default=str),
        ),
    )


def recent(db: sqlite3.Connection, repository: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    """The newest events, optionally for one repository (machine events always included)."""
    limit = max(1, min(int(limit), 500))
    if repository:
        rows = db.execute(
            "SELECT * FROM events WHERE repository = ? OR repository IS NULL ORDER BY id DESC LIMIT ?",
            (repository, limit),
        ).fetchall()
    else:
        rows = db.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item["detail"] = json.loads(item.pop("detail_json") or "{}")
        out.append(item)
    return out


def on_day(db: sqlite3.Connection, repository: str | None, day: str) -> list[dict[str, Any]]:
    """Every event of one UTC day (``YYYY-MM-DD``) as kind, repository and branch, optionally for one
    repository (machine events always included): the day's counts read all of it (12 Dec 2026:
    they read the newest 500 events, and 11 Dec had 6190)."""
    rows = db.execute(
        "SELECT kind, repository, branch FROM events WHERE utc >= ? AND utc < ? "
        "AND (? IS NULL OR repository = ? OR repository IS NULL)",
        (day, day + "T99", repository, repository)).fetchall()
    return [dict(row) for row in rows]


def last_for_machine(db: sqlite3.Connection, machine: str) -> str | None:
    row = db.execute(
        "SELECT kind FROM events WHERE machine = ? AND kind IN ('machine_unreachable','machine_reachable') "
        "ORDER BY id DESC LIMIT 1",
        (machine,),
    ).fetchone()
    return row["kind"] if row else None


def settled(db: sqlite3.Connection, branch: str | None, purpose: str | None, after_utc: str, *,
            repository: str | None, default: str | None) -> bool:
    """A failed or blocked job is settled once a later job of the same kind (purpose) on the same
    branch has finished (the loop's retry, or the owner's rerun, did the work), or once the owner
    closed it from Needs you.  A later failure of that kind shows again.  The one rule for the
    watch and for Needs you."""
    return db.execute(
        "SELECT 1 FROM events e JOIN jobs j ON j.id = e.job_id WHERE e.kind IN ('job_finished', 'needs_you_closed') "
        "AND j.branch IS ? AND j.purpose IS ? AND e.utc > ? "
        "AND COALESCE(NULLIF(j.repository,''), ?) IS ? LIMIT 1",
        (branch, purpose, after_utc or "", default, repository or default)).fetchone() is not None
