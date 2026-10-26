"""Roles: what each role allows, who holds it, and its instruction document (Settings, Roles)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from .. import roles
from ..models import ConfigError

router = APIRouter(prefix="/api/roles", tags=["roles"])


class Document(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str


@router.get("")
def list_roles(request: Request) -> dict[str, Any]:
    config = request.app.state.coordinator.config
    return {"limit": roles.document_limit(), "roles": [{
        "id": name, "label": role.label, "description": role.description, "pinned": role.pinned,
        "actions": [config.actions[a] for a in role.actions], "modes": list(role.modes), "tools": list(role.tools),
        "instructions": role.instructions, "document": roles.read_document(config, name),
        "holders": ([config.chief.display_name] if role.pinned else
                    sorted(b.display_name for b in config.operators.values() if name in b.roles)),
    } for name, role in config.roles.items()]}


@router.put("/{role}/document")
def put_document(role: str, payload: Document, request: Request) -> dict[str, Any]:
    coordinator = request.app.state.coordinator
    try:
        with coordinator._lock:
            roles.write_document(coordinator.config, role, payload.text)
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=f"Not saved: {exc}") from None
    return {"saved": True, "document": roles.read_document(coordinator.config, role)}
