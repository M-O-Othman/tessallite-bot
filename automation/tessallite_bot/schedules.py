"""Schedules: run saved plans on a timetable, until their stop conditions hold.

A schedule (``[schedules.*]``) names a saved plan and either an interval
(``every = "30m" | "6h" | "1d"``) or a daily time (``daily_at = "HH:MM"``,
UTC).  Each saved plan keeps a *series* record in the coordinator database:
how many runs it has had, the last run and, once it has stopped, why.

The series stops — and the schedule no longer starts runs — when a stop
condition of the saved plan holds: the run limit is reached, the end date has
passed, the last run ended in one of the ``stop_on`` states, or the last run's
report contains the ``stop_when_output_contains`` word.  The last case is
reported as *converged*.  Nothing here interprets the work itself; the
conditions are the owner's saved fields.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from .config_sections import SavedPlanConfig, ScheduleConfig
from .saved_plans import fields_of, validate_saved_plan

if TYPE_CHECKING:  # pragma: no cover
    from .coordinator import Coordinator

__all__ = [
    "SERIES_SCHEMA",
    "interval_seconds",
    "is_due",
    "series",
    "stop_reason",
    "run_output",
    "run_due",
    "reset_series",
]

SERIES_SCHEMA = """
CREATE TABLE IF NOT EXISTS series (
  plan TEXT PRIMARY KEY,
  runs INTEGER NOT NULL DEFAULT 0,
  last_run_utc TEXT,
  last_plan_id TEXT,
  stopped_reason TEXT,
  stopped_utc TEXT,
  converged INTEGER NOT NULL DEFAULT 0
);
"""

_INTERVAL = re.compile(r"^\s*(\d+)\s*([mhd])\s*$")
_UNITS = {"m": 60, "h": 3600, "d": 86400}
CONVERGED_PREFIX = "converged"


def interval_seconds(every: str) -> int:
    match = _INTERVAL.match(every or "")
    if not match or int(match.group(1)) <= 0:
        raise ValueError(f"interval {every!r} must look like 30m, 6h or 1d")
    return int(match.group(1)) * _UNITS[match.group(2)]


def _daily_slot(daily_at: str, now: datetime) -> datetime:
    try:
        hours, minutes = (int(p) for p in daily_at.split(":", 1))
    except ValueError:
        raise ValueError(f"daily time {daily_at!r} must look like HH:MM") from None
    if not (0 <= hours < 24 and 0 <= minutes < 60):
        raise ValueError(f"daily time {daily_at!r} must look like HH:MM")
    return now.replace(hour=hours, minute=minutes, second=0, microsecond=0)


def _parse_utc(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value)


def is_due(schedule: ScheduleConfig, last_run_utc: str | None, now: datetime) -> bool:
    last = _parse_utc(last_run_utc)
    if schedule.every:
        if last is None:
            return True
        return (now - last) >= timedelta(seconds=interval_seconds(schedule.every))
    slot = _daily_slot(schedule.daily_at or "", now)
    if now < slot:
        return False
    return last is None or last < slot


def series(coordinator: "Coordinator", plan_name: str) -> dict[str, Any]:
    row = coordinator.db.execute("SELECT * FROM series WHERE plan = ?", (plan_name,)).fetchone()
    if row is None:
        return {
            "plan": plan_name,
            "runs": 0,
            "last_run_utc": None,
            "last_plan_id": None,
            "stopped_reason": None,
            "stopped_utc": None,
            "converged": False,
        }
    data = dict(row)
    data["converged"] = bool(data["converged"])
    return data


def run_output(coordinator: "Coordinator", plan_id: str | None) -> str:
    """Every job report of one run, joined (what the stop word is looked for in)."""
    if not plan_id:
        return ""
    plan = coordinator.plan(plan_id)
    if plan is None:
        return ""
    chunks = []
    for job in plan.jobs:
        result = coordinator.job_result(job) or {}
        chunks.append(str(result.get("agent_message") or result.get("summary") or ""))
    return "\n".join(chunks)


def stop_reason(
    coordinator: "Coordinator", plan: SavedPlanConfig, state: dict[str, Any], now: datetime
) -> str | None:
    if plan.max_runs and state["runs"] >= plan.max_runs:
        return f"run limit reached ({plan.max_runs} runs)"
    if plan.until:
        try:
            if now.date() > date.fromisoformat(plan.until):
                return f"end date passed ({plan.until})"
        except ValueError:
            return f"end date {plan.until!r} is not a date"
    last = coordinator.plan(state["last_plan_id"]) if state["last_plan_id"] else None
    if last is not None and last.state not in {"QUEUED", "RUNNING"}:
        if plan.stop_when_output_contains and plan.stop_when_output_contains in run_output(
            coordinator, last.id
        ):
            return f"{CONVERGED_PREFIX}: run {last.id} reported {plan.stop_when_output_contains!r}"
        if last.state in plan.stop_on:
            return f"run {last.id} ended {last.state}"
    return None


def _record_stop(coordinator: "Coordinator", plan_name: str, reason: str, now: datetime) -> None:
    converged = 1 if reason.startswith(CONVERGED_PREFIX) else 0
    coordinator.db.execute(
        "INSERT INTO series (plan, runs, stopped_reason, stopped_utc, converged) VALUES (?,0,?,?,?) "
        "ON CONFLICT(plan) DO UPDATE SET stopped_reason = excluded.stopped_reason, "
        "stopped_utc = excluded.stopped_utc, converged = excluded.converged",
        (plan_name, reason, now.isoformat(), converged),
    )
    coordinator.db.commit()


def record_run(coordinator: "Coordinator", plan_name: str, plan_id: str, now: datetime) -> None:
    coordinator.db.execute(
        "INSERT INTO series (plan, runs, last_run_utc, last_plan_id) VALUES (?,1,?,?) "
        "ON CONFLICT(plan) DO UPDATE SET runs = runs + 1, last_run_utc = excluded.last_run_utc, "
        "last_plan_id = excluded.last_plan_id",
        (plan_name, now.isoformat(), plan_id),
    )
    coordinator.db.commit()


def reset_series(coordinator: "Coordinator", plan_name: str) -> None:
    """Let a stopped series run again (the run count starts from zero)."""
    coordinator.db.execute("DELETE FROM series WHERE plan = ?", (plan_name,))
    coordinator.db.commit()


def check_stops(coordinator: "Coordinator", now: datetime | None = None) -> list[str]:
    """Record the stop of every series whose condition now holds; notify once."""
    now = now or datetime.now(timezone.utc)
    stopped = []
    for plan in coordinator.config.saved_plans.values():
        state = series(coordinator, plan.name)
        if state["stopped_reason"] or not state["runs"]:
            continue
        reason = stop_reason(coordinator, plan, state, now)
        if reason:
            _record_stop(coordinator, plan.name, reason, now)
            coordinator.emit(
                "converged" if reason.startswith(CONVERGED_PREFIX) else "stopped",
                state["last_plan_id"] or "",
                f"saved plan {plan.name} stopped: {reason}",
                saved_plan=plan.name,
            )
            stopped.append(plan.name)
    return stopped


def run_due(coordinator: "Coordinator", now: datetime | None = None) -> list[str]:
    """Start every scheduled saved plan that is due; return the new plan ids."""
    now = now or datetime.now(timezone.utc)
    check_stops(coordinator, now)
    started: list[str] = []
    for schedule in coordinator.config.schedules.values():
        if not schedule.enabled:
            continue
        plan = coordinator.config.saved_plans.get(schedule.plan)
        if plan is None:
            continue
        state = series(coordinator, plan.name)
        if state["stopped_reason"]:
            continue
        last = coordinator.plan(state["last_plan_id"]) if state["last_plan_id"] else None
        if schedule.skip_if_running and last is not None and last.state == "RUNNING":
            continue
        try:
            due = is_due(schedule, state["last_run_utc"], now)
        except ValueError as exc:
            _record_stop(coordinator, plan.name, f"schedule {schedule.name} is invalid: {exc}", now)
            continue
        if not due:
            continue
        reason = stop_reason(coordinator, plan, state, now)
        if reason:
            _record_stop(coordinator, plan.name, reason, now)
            continue
        check = validate_saved_plan(coordinator.config, fields_of(plan))
        if not check["ok"]:
            problems = "; ".join(i["message"] for i in check["issues"] if i["level"] != "warning")
            _record_stop(coordinator, plan.name, f"the saved plan is incomplete: {problems}", now)
            continue
        view = coordinator.run_saved_plan(plan.name, now=now)
        started.append(view.id)
    return started
