"""One generic task contract for plans, scenario steps and manual/team work.

The endpoint cannot mark coordinator jobs or scenario steps complete: those are
completed only by their owning executors through the established result paths.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from .. import task_board, task_ledger
from ..models import ConfigError

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


class NewTask(BaseModel):
    title: str
    project: str | None = None
    owner: str
    trigger_type: str = "manual"
    trigger_ref: str | None = None
    source_type: str = "manual"
    branch: str | None = None
    executor: str | None = None
    machine: str | None = None
    parent_id: str | None = None
    next_action: str | None = None


class TaskUpdate(BaseModel):
    state: str | None = None
    expected: str | None = None
    owner: str | None = None
    executor: str | None = None
    machine: str | None = None
    progress: str | None = None
    blocker: str | None = None
    completion: str | None = None
    outcome: str | None = None
    next_action: str | None = None
    evidence: dict[str, Any] | None = None


def _validate_project(coordinator, project):
    if project is not None:
        coordinator.config.repository(project)


def _serialize(model: BaseModel, *, unset: bool = False) -> dict:
    return model.model_dump(exclude_unset=unset) if hasattr(model, "model_dump") else model.dict(exclude_unset=unset)


def _sync(coordinator):
    task_ledger.reconcile_jobs(coordinator)
    coordinator.db.commit()


@router.get("")
def list_work_tasks(
    request: Request, project: str | None = Query(default=None),
    branch: str | None = Query(default=None),
    state: str | None = Query(default=None),
    owner: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
) -> dict[str, Any]:
    coordinator = request.app.state.coordinator
    try:
        _validate_project(coordinator, project)
        with coordinator._lock:
            _sync(coordinator)
            return {"tasks": task_ledger.list_tasks(coordinator.db, project=project,
                    branch=branch, state=state, owner=owner, limit=limit)}
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get("/brief")
def work_brief(request: Request, project: str | None = None) -> dict[str, Any]:
    coordinator = request.app.state.coordinator
    try:
        _validate_project(coordinator, project)
        with coordinator._lock:
            _sync(coordinator)
            briefing = task_ledger.brief(coordinator.db, project)
            briefing["narration"] = task_ledger.narration(briefing)
            return briefing
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get("/board")
def tasks_board(request: Request, project: str | None = None) -> dict[str, Any]:
    """Every change task and routine branch with its stages (make, review, fix, merge): the
    task list dialog on the right panel."""
    coordinator = request.app.state.coordinator
    try:
        _validate_project(coordinator, project)
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return task_board.rows(coordinator, project or None)


@router.post("")
def create_work_task(payload: NewTask, request: Request) -> dict[str, Any]:
    coordinator = request.app.state.coordinator
    if payload.source_type in ("job", "scenario"):
        raise HTTPException(status_code=403, detail="Executor-managed tasks can only be created by the engine")
    try:
        _validate_project(coordinator, payload.project)
        with coordinator._lock:
            created = task_ledger.create(coordinator.db, **_serialize(payload), actor="console")
            coordinator.db.commit()
            return created
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get("/{task_id}")
def task_details(task_id: str, request: Request) -> dict[str, Any]:
    coordinator = request.app.state.coordinator
    try:
        with coordinator._lock:
            _sync(coordinator)
            return task_ledger.get(coordinator.db, task_id)
    except ConfigError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.get("/{task_id}/history")
def task_history(task_id: str, request: Request) -> list[dict[str, Any]]:
    coordinator = request.app.state.coordinator
    try:
        with coordinator._lock:
            return task_ledger.history(coordinator.db, task_id)
    except ConfigError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.patch("/{task_id}")
def update_work_task(task_id: str, payload: TaskUpdate, request: Request) -> dict[str, Any]:
    coordinator = request.app.state.coordinator
    try:
        with coordinator._lock:
            existing = task_ledger.get(coordinator.db, task_id)
            if existing["source_type"] in ("scenario", "job"):
                raise HTTPException(status_code=403, detail="Engine-owned tasks must report through their execution controller")
            updated = task_ledger.change(coordinator.db, task_id,
                **_serialize(payload, unset=True), actor="console")
            coordinator.db.commit()
            return updated
    except ConfigError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.post("/{task_id}/follow-up")
def task_follow_up(task_id: str, payload: NewTask, request: Request) -> dict[str, Any]:
    coordinator = request.app.state.coordinator
    if payload.source_type in ("scenario", "job"):
        raise HTTPException(status_code=403, detail="Engine-owned tasks have engine-controlled follow-ups")
    try:
        with coordinator._lock:
            parent = task_ledger.get(coordinator.db, task_id)
            _validate_project(coordinator, payload.project)
            if payload.project != parent["project"]:
                raise ConfigError("follow-up must remain in the same project")
            new = _serialize(payload)
            new.update(parent_id=task_id, trigger_type="outcome",
                       trigger_ref=parent["outcome"] or parent["state"])
            created = task_ledger.create(coordinator.db, **new, actor="console")
            coordinator.db.commit()
            return created
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
