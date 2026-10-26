"""Plan-card routes: start a previewed plan, the card buttons, and a fresh card."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from ..config import ConfigError
from ..coordinator import Coordinator
from . import chat
from .routes_plans import _stored_preview

router = APIRouter(prefix="/api/chat", tags=["chat"])


class ChatAction(BaseModel):
    action: str
    plan_id: str | None = None
    job_id: str | None = None


class ChatDispatch(BaseModel):
    plan_text: str
    preview_id: str | None = None
    project: str | None = None


def _plan_reply(coordinator: Coordinator, plan_id: str, text: str) -> dict[str, Any]:
    plan = coordinator.plan(plan_id)
    cards = [chat.plan_card(coordinator, plan)] if plan else []
    return {"intent": "action", "read_only": False, "text": text, "cards": cards}


@router.post("/action")
def post_action(payload: ChatAction, request: Request) -> dict[str, Any]:
    """The buttons on plan cards: stop, resume, approve."""
    coordinator: Coordinator = request.app.state.coordinator
    action = payload.action
    try:
        if action not in {"stop", "resume", "approve"}:
            raise HTTPException(status_code=400, detail=f"Unknown action {action!r}")
        if not payload.plan_id or coordinator.plan(payload.plan_id) is None:
            raise HTTPException(status_code=404, detail=f"Plan {payload.plan_id!r} not found")
        if action == "stop":
            stopped = coordinator.stop(payload.plan_id, payload.job_id)
            return _plan_reply(coordinator, payload.plan_id,
                               "Stopped the requested work." if stopped else "Stopped: nothing was running.")
        if action == "resume":
            resumed = coordinator.resume(payload.plan_id)
            coordinator.tick()
            return _plan_reply(coordinator, payload.plan_id,
                               "Resumed work and checked which task can run next." if resumed else "Nothing needed resuming.")
        coordinator.approve(payload.plan_id, payload.job_id or "")
        coordinator.tick()
        return _plan_reply(coordinator, payload.plan_id, "Approved. The next eligible task may proceed.")
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.post("/dispatch")
def post_dispatch(payload: ChatDispatch, request: Request) -> dict[str, Any]:
    """Dispatch a previewed instruction, reusing the preview's interpretation."""
    coordinator: Coordinator = request.app.state.coordinator
    text = payload.plan_text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Plan text cannot be empty")
    preview = _stored_preview(coordinator, payload.preview_id, text)
    try:
        plan, interpretation = coordinator.create_plan(
            text, preview=preview, default_repository=payload.project or None
        )
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    coordinator.tick()
    current = coordinator.plan(plan.id) or plan
    title = chat.plan_card(coordinator, current)["plan"]["title"]
    note = f" The Chief of Staff reported: {interpretation.error}" if interpretation.error else ""
    return _plan_reply(coordinator, plan.id, f"I've started work on {title}.{note}")


@router.get("/plan/{plan_id}")
def get_plan_card(plan_id: str, request: Request) -> dict[str, Any]:
    """A plan card as the chat renders it (used to keep a running plan's card current)."""
    coordinator: Coordinator = request.app.state.coordinator
    plan = coordinator.plan(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail=f"Plan {plan_id!r} not found")
    return chat.plan_card(coordinator, plan)
