"""Live Operations: one read-only summary for the side panel."""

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
