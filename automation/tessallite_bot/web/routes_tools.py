"""Reusable Tool registry APIs; no new UI route or automatic scenario execution."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, ConfigDict

from .. import config_store, events
from ..models import ConfigError
from ..tool_execution import run_zip
from ..tool_invocation import propose_parameters
from .routes_bots import avatar_files
from ..tool_registry import ID, check_parameters, describe_tool, starter_tools

router = APIRouter(prefix="/api/tools", tags=["tools"])


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")   # an unknown field is refused, never dropped silently

    label: str
    description: str
    adapter: str = "manual"
    enabled: bool = False
    projects: list[str] = Field(default_factory=list)
    parameters: dict[str, dict[str, Any]] = Field(default_factory=dict)
    agent: str | None = None   # None: keep the harness the tool already has


class ProposeInput(BaseModel):
    task: str
    project: str | None = None
    context: dict[str, Any] = Field(default_factory=dict)


class ExecuteInput(BaseModel):
    project: str
    parameters: dict[str, Any]


def _configured(request: Request, tool_id: str):
    tool = request.app.state.coordinator.config.tools.get(tool_id)
    if tool is None:
        raise HTTPException(status_code=404, detail=f"Tool {tool_id!r} is not registered")
    return tool


@router.get("")
def list_tools(request: Request) -> dict[str, Any]:
    cfg = request.app.state.coordinator.config
    return {
        "tools": [describe_tool(t) for t in cfg.tools.values()],
        "examples": starter_tools(),
        "executors": {
            "archive_zip": "Available locally",
            "gpt_bridge": "Scenario step: review job by the configured review agent",
            "chief_of_staff": "Scenario step: decision by the planner, checked against the scenario policy",
            "fixer_bot": "Scenario step: a free fixer Bot fixes, self-reviews, commits and pushes",
            "chief_merge": "Scenario step: the Chief of Staff merges the converged commit into the integration branch and resolves straightforward conflicts; deep ones go to the owner",
        },
    }


@router.put("/{tool_id}")
def put_tool(tool_id: str, payload: ToolInput, request: Request) -> dict[str, Any]:
    if not ID.fullmatch(tool_id):
        raise HTTPException(status_code=400, detail="Tool ID must use letters, digits, hyphens or underscores")
    coordinator = request.app.state.coordinator
    values = payload.model_dump(exclude_none=True) if hasattr(payload, 'model_dump') else payload.dict(exclude_none=True)
    with coordinator._lock:
        source = coordinator.config.source.read_text(encoding="utf-8")
        # keys the form does not send (the tool's harness, for example) are kept, as on the settings pages
        merged = {**(config_store.read_table(source, ("tools", tool_id)) or {}), **values}
        next_text = config_store.replace_table(source, ("tools", tool_id), merged)
        try:
            result = config_store.save_text(coordinator, next_text, f"tool-{tool_id}")
        except ConfigError as exc:
            raise HTTPException(status_code=400, detail=f"Tool not saved: {exc}") from None
        return {"saved": True, "tool": describe_tool(coordinator.config.tools[tool_id]),
                "backup": result["backup"]}


@router.delete("/{tool_id}")
def delete_tool(tool_id: str, request: Request) -> dict[str, Any]:
    coordinator = request.app.state.coordinator
    with coordinator._lock:
        if tool_id not in coordinator.config.tools:
            raise HTTPException(status_code=404, detail="Tool not found")
        users = [s.name for s in coordinator.config.scenarios.values()
                 if any(step.tool == tool_id for step in s.steps.values())]
        if users:
            raise HTTPException(status_code=409, detail="Tool is used by scenario(s): " + ", ".join(users))
        source = coordinator.config.source.read_text(encoding="utf-8")
        updated = config_store.replace_table(source, ("tools", tool_id), None)
        try:
            config_store.save_text(coordinator, updated, f"delete-tool-{tool_id}")
        except ConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        for picture in avatar_files(coordinator.config.source, tool_id, "tool").values():
            picture.unlink(missing_ok=True)
        return {"deleted": True, "tool": tool_id}


@router.post("/{tool_id}/parameters")
def propose_tool_parameters(tool_id: str, payload: ProposeInput, request: Request) -> dict[str, Any]:
    tool = _configured(request, tool_id)
    cfg = request.app.state.coordinator.config
    if payload.project:
        try:
            cfg.repository(payload.project)
        except ConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
    if tool.projects and (not payload.project or payload.project not in tool.projects):
        raise HTTPException(status_code=403, detail="Tool is not available for this project")
    context = dict(payload.context)
    if payload.project:
        context["project"] = payload.project
    try:
        return propose_parameters(cfg, tool, payload.task, context)
    except (ConfigError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.post("/{tool_id}/execute")
def execute_tool(tool_id: str, payload: ExecuteInput, request: Request) -> dict[str, Any]:
    tool = _configured(request, tool_id)
    if not tool.enabled:
        raise HTTPException(status_code=403, detail="Tool is disabled")
    if tool.adapter != "archive_zip":
        raise HTTPException(status_code=409, detail="This tool runs only as a scenario step, not on its own")
    coordinator = request.app.state.coordinator
    try:
        # File compression is I/O-heavy: do not hold the coordinator state lock
        # while reading or writing an archive.
        config = coordinator.config
        verified = check_parameters(tool, payload.parameters)
        result = run_zip(config, tool, payload.project, verified)
        with coordinator._lock:
            events.record(coordinator.db, "tool_executed", repository=payload.project,
                          tool=tool_id, adapter=tool.adapter, state=result["state"],
                          files=result["files"], archive=result["archive_path"])
            coordinator.db.commit()
        return result
    except (ConfigError, OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
