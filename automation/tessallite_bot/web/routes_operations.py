"""Live Operations: the summary for the side panel, and closing a failure in Needs you."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from .. import operations
from ..config import ConfigError
from ..coordinator import Coordinator

router = APIRouter(prefix="/api", tags=["operations"])


@router.get("/operations")
def get_operations(
    request: Request,
    project: str | None = Query(default=None),
    events: int = Query(default=40, ge=1, le=200),
) -> dict[str, Any]:
    coordinator: Coordinator = request.app.state.coordinator
    try:
        return operations.summary(coordinator, project or None, events)
    except ConfigError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.get("/projects")
def get_projects(request: Request) -> list[dict[str, Any]]:
    """The projects the page's picker offers, from the settings alone (12 Dec 2026: the picker
    read the whole Live Operations summary for them, a read of the full history under the
    coordinator lock on every page opened)."""
    return operations.projects(request.app.state.coordinator)


@router.post("/operations/close/{job_id}")
def close_failure(job_id: str, request: Request) -> dict[str, Any]:
    """The owner closes a failed or blocked job from Needs you."""
    coordinator: Coordinator = request.app.state.coordinator
    try:
        return {"closed": operations.close_failure(coordinator, job_id)}
    except ConfigError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
