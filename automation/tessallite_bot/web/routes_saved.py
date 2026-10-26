"""Saved plans and schedules: the authoring helper, runs and series state.

Saving a plan goes through the configuration pages (``PUT /api/settings/plans/{name}``);
these routes give the helper its templates, guidance and live validation, start
a run on request, and report each plan's series (runs, stop, convergence) and
each schedule's next run.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .. import saved_plans, schedules
from ..config import ConfigError
from ..coordinator import Coordinator

router = APIRouter(prefix="/api", tags=["saved-plans"])


class PlanFields(BaseModel):
    fields: dict[str, Any]


@router.get("/saved-plans/templates")
def get_templates(request: Request) -> dict[str, Any]:
    coordinator: Coordinator = request.app.state.coordinator
    return {
        "templates": saved_plans.templates(coordinator.config),
        "guidance": saved_plans.guidance(),
    }


@router.post("/saved-plans/validate")
def validate(payload: PlanFields, request: Request) -> dict[str, Any]:
    coordinator: Coordinator = request.app.state.coordinator
    return saved_plans.validate_saved_plan(coordinator.config, payload.fields)


def saved_plan_rows(coordinator: Coordinator) -> list[dict[str, Any]]:
    rows = []
    for plan in sorted(coordinator.config.saved_plans.values(), key=lambda p: p.name):
        state = schedules.series(coordinator, plan.name)
        check = saved_plans.validate_saved_plan(coordinator.config, saved_plans.fields_of(plan))
        with coordinator._lock:   # the database connection is shared with the scheduler thread
            branches = {row["branch"] for row in coordinator.db.execute(
                "SELECT DISTINCT j.branch AS branch FROM jobs j JOIN plans p ON p.id = j.plan_id "
                "WHERE p.saved_plan = ? AND j.branch IS NOT NULL",
                (plan.name,),
            )}
        output = schedules.run_output(coordinator, state["last_plan_id"])
        marker = plan.stop_when_output_contains
        rows.append(
            {
                **saved_plans.fields_of(plan),
                "complete": check["ok"],
                "issues": check["issues"],
                "series": state,
                "branches": sorted(branches),
                "converged": bool(state["converged"]) or bool(marker and marker in output),
                "schedules": [s.name for s in coordinator.config.schedules.values() if s.plan == plan.name],
            }
        )
    return rows


@router.get("/saved-plans")
def list_saved_plans(request: Request) -> list[dict[str, Any]]:
    return saved_plan_rows(request.app.state.coordinator)


@router.post("/saved-plans/{name}/run")
def run_saved(name: str, request: Request) -> dict[str, Any]:
    coordinator: Coordinator = request.app.state.coordinator
    try:
        view = coordinator.run_saved_plan(name)
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"plan_id": view.id, "state": view.state, "jobs": len(view.jobs)}


@router.post("/saved-plans/{name}/reset")
def reset(name: str, request: Request) -> dict[str, Any]:
    coordinator: Coordinator = request.app.state.coordinator
    if name not in coordinator.config.saved_plans:
        raise HTTPException(status_code=404, detail=f"saved plan {name!r} is not configured")
    schedules.reset_series(coordinator, name)
    return {"plan": name, "reset": True}


def next_run(schedule, last_run_utc: str | None, now: datetime) -> str | None:
    try:
        if schedule.every:
            if not last_run_utc:
                return now.isoformat()
            return (
                datetime.fromisoformat(last_run_utc) + timedelta(seconds=schedules.interval_seconds(schedule.every))
            ).isoformat()
        hours, minutes = (int(p) for p in (schedule.daily_at or "").split(":", 1))
        slot = now.replace(hour=hours, minute=minutes, second=0, microsecond=0)
        if schedules.is_due(schedule, last_run_utc, now):
            return now.isoformat()
        if slot <= now:
            slot += timedelta(days=1)
        return slot.isoformat()
    except ValueError:
        return None


def schedule_rows(coordinator: Coordinator) -> list[dict[str, Any]]:
    now = datetime.now(timezone.utc)
    rows = []
    for schedule in sorted(coordinator.config.schedules.values(), key=lambda s: s.name):
        state = schedules.series(coordinator, schedule.plan)
        rows.append(
            {
                "name": schedule.name,
                "plan": schedule.plan,
                "every": schedule.every,
                "daily_at": schedule.daily_at,
                "enabled": schedule.enabled,
                "skip_if_running": schedule.skip_if_running,
                "series": state,
                "next_run_utc": None if state["stopped_reason"] or not schedule.enabled
                else next_run(schedule, state["last_run_utc"], now),
            }
        )
    return rows


@router.get("/schedules")
def list_schedules(request: Request) -> list[dict[str, Any]]:
    return schedule_rows(request.app.state.coordinator)
