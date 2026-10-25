"""Project-scoped scenario definitions and event queue API.

Scenario configuration is separate from execution. A tool runner must claim a
queued task and submit its actual, evidenced outcome; saving a scenario does
not cause review, fixing, pushing, or merging.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .. import config_store, scenario_runs
from ..models import ConfigError
from ..scenario_defs import IDENTIFIER, describe_scenario
from ..tool_registry import describe_tool

router = APIRouter(prefix="/api/scenarios", tags=["scenarios"])


class ScenarioInput(BaseModel):
    enabled: bool = False
    projects: list[str] = Field(default_factory=list)
    description: str = ""
    integration_branch: str | None = None
    policy: dict[str, Any] | None = None
    start_event: str
    steps: list[dict[str, Any]]


class Enrollment(BaseModel):
    scenario: str
    project: str
    branch: str
    sha: str | None = None
    context: dict[str, Any] = Field(default_factory=dict)


class Claim(BaseModel):
    tool: str
    project: str | None = None


class Outcome(BaseModel):
    claim_token: str
    outcome: str
    evidence: dict[str, Any]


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
        "tools": [describe_tool(t) for t in coordinator.config.tools.values()],
        "runs": scenario_runs.list_runs(coordinator, project),
    }


@router.put("/{scenario_id}")
def save_scenario(scenario_id: str, payload: ScenarioInput, request: Request) -> dict[str, Any]:
    if not IDENTIFIER.fullmatch(scenario_id):
        raise HTTPException(status_code=400, detail="Invalid scenario name")
    if len(payload.steps) > 100:
        raise HTTPException(status_code=400, detail="A scenario may have at most 100 linked events")
    steps = {}
    for item in payload.steps:
        event = item.get("event")
        if not isinstance(event, str) or not IDENTIFIER.fullmatch(event):
            raise HTTPException(status_code=400, detail="Every scenario link needs a valid event id")
        if event in steps:
            raise HTTPException(status_code=400, detail=f"Duplicate event: {event}")
        steps[event] = {
            "task": item.get("task"), "tool": item.get("tool"), "outcomes": item.get("outcomes"),
            "required_evidence": item.get("required_evidence") or {},
        }
    candidate = {
        "enabled": payload.enabled,
        "projects": payload.projects,
        "description": payload.description,
        "integration_branch": payload.integration_branch,
        "start_event": payload.start_event,
        "steps": steps,
    }
    if payload.policy is not None:
        candidate["policy"] = payload.policy
    coordinator = request.app.state.coordinator
    with coordinator._lock:
        source = coordinator.config.source
        source_text = source.read_text(encoding="utf-8")
        updated = config_store.replace_table(source_text, ("scenarios", scenario_id), candidate)
        try:
            outcome = config_store.save_text(coordinator, updated, f"scenario-{scenario_id}")
        except ConfigError as exc:
            raise HTTPException(status_code=400, detail=f"Not saved: {exc}") from None
        request.app.state.config = coordinator.config
        return {"ok": True, "definition": describe_scenario(coordinator.config.scenarios[scenario_id]),
                "backup": outcome["backup"]}


@router.post("/enroll")
def enroll_branch(payload: Enrollment, request: Request) -> dict[str, Any]:
    try:
        return scenario_runs.enqueue(
            request.app.state.coordinator, payload.scenario, payload.project,
            payload.branch, sha=payload.sha, context=payload.context,
        )
    except (ConfigError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.post("/claim")
def claim_task(payload: Claim, request: Request) -> dict[str, Any] | None:
    if not IDENTIFIER.fullmatch(payload.tool):
        raise HTTPException(status_code=400, detail="Invalid tool id")
    try:
        return scenario_runs.claim(request.app.state.coordinator, payload.tool, project=payload.project)
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.post("/runs/{run_id}/complete")
def complete_task(run_id: int, payload: Outcome, request: Request) -> dict[str, Any]:
    try:
        return scenario_runs.complete(
            request.app.state.coordinator, run_id, payload.claim_token,
            payload.outcome, payload.evidence,
        )
    except ConfigError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.get("/runs/{run_id}/history")
def run_history(run_id: int, request: Request) -> list[dict[str, Any]]:
    try:
        return scenario_runs.history(request.app.state.coordinator, run_id)
    except ConfigError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
