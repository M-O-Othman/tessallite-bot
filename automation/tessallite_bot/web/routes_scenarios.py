"""Routines (scenarios): their definitions for the Automation page, saving, and queueing a branch.

Saving a routine never starts it: a routine runs only while the owner's switch is on, and
only the loop driver claims its steps.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .. import chief_outcomes, routine_design, scenario_runs
from ..team_names import performer
from ..models import ConfigError
from ..scenario_defs import describe_scenario
from ..tool_registry import describe_tool

router = APIRouter(prefix="/api/scenarios", tags=["scenarios"])


class ScenarioInput(BaseModel):
    enabled: bool = False
    projects: list[str] = Field(default_factory=list)
    description: str = ""
    integration_branch: str | None = None
    policy: dict[str, Any] | None = None
    max_fixers: int | None = None
    start_event: str
    steps: list[dict[str, Any]] = Field(max_length=routine_design.MAX_STEPS)


class Enrollment(BaseModel):
    scenario: str
    project: str
    branch: str
    sha: str | None = None
    context: dict[str, Any] = Field(default_factory=dict)


@router.get("")
def list_scenarios(request: Request, project: str | None = Query(default=None)) -> dict[str, Any]:
    coordinator = request.app.state.coordinator
    if project:
        try:
            coordinator.config.repository(project)
        except ConfigError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
    return {
        "definitions": [
            describe_scenario(s) for s in coordinator.config.scenarios.values()
            if not project or project in s.projects
        ],
        "projects": [{"id": r.name, "label": r.label} for r in coordinator.config.repositories.values()],
        # each tool with the team member who carries it out (the Chief of Staff, the fixer Bots by name)
        "tools": [{**describe_tool(t), "performed_by": performer(coordinator.config, t.name)}
                  for t in coordinator.config.tools.values()],
        "catalogue": routine_design.catalogue(coordinator, project),
        # every run with what the page shows of it; open runs always listed, finished ones behind +N
        "runs": [{k: run[k] for k in ("id", "scenario", "project", "subject", "state", "event", "updated_utc")}
                 for run in scenario_runs.list_runs(coordinator, project)],
        "visible_cards": coordinator.config.web.visible_cards,
        # the loop flowchart: where the owner comes in and why, and the limits in force (Q5)
        "owner": {**chief_outcomes.flowchart_texts(), "routes": {
            s.name: chief_outcomes.owner_routes(s, lambda tool: getattr(coordinator.config.tools.get(tool), "adapter", ""))
            for s in coordinator.config.scenarios.values() if not project or project in s.projects}},
        "limits": chief_outcomes.limits(),
    }


@router.put("/{scenario_id}")
def save_scenario(scenario_id: str, payload: ScenarioInput, request: Request) -> dict[str, Any]:
    """Save a routine drawn on the Automation page; the same check as the configuration file."""
    try:
        saved = routine_design.save(request.app.state.coordinator, scenario_id, payload.model_dump())
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=f"Not saved: {exc}") from None
    return {"ok": True, **saved}


@router.post("/enroll")
def enroll_branch(payload: Enrollment, request: Request) -> dict[str, Any]:
    try:
        return scenario_runs.enqueue(
            request.app.state.coordinator, payload.scenario, payload.project,
            payload.branch, sha=payload.sha, context=payload.context,
        )
    except (ConfigError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get("/runs/{run_id}/history")
def run_history(run_id: int, request: Request) -> list[dict[str, Any]]:
    try:
        return scenario_runs.history(request.app.state.coordinator, run_id)
    except ConfigError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
