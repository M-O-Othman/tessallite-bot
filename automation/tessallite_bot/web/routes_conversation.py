"""The conversation and routine switches (spec 3.2, 3.3, D4, D6)."""

from __future__ import annotations

import socket
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from .. import conversation, harness_defaults, loop_history, narrator, qa_ledger, routines, team_names
from .. import operations
from ..operations import running_model
from ..config import ConfigError
from ..coordinator import Coordinator
from . import chief_front

router = APIRouter(prefix="/api", tags=["conversation"])


class OwnerMessage(BaseModel):
    message: str
    project: str | None = None


class DecisionChoice(BaseModel):
    choice: str


class CardReply(BaseModel):
    message: str


class RoutineSwitch(BaseModel):
    on: bool


class ArchiveRequest(BaseModel):
    project: str | None = None
    before: str | None = None   # ISO date or time; everything up to now when empty


def _coordinator(request: Request) -> Coordinator:
    return request.app.state.coordinator


@router.get("/conversation")
def get_conversation(request: Request, project: str | None = None, after: int = 0,
                     open_ids: str = Query(default="", alias="open"), archived: bool = False) -> dict[str, Any]:
    """Entries newer than ``after``; the page polls this.  Narrates new events first.

    ``open`` lists the decision cards the page still shows unanswered; those answered
    meanwhile (in another browser) come back in ``answered``.  ``archived_upto`` tells the
    page when the view was archived elsewhere; ``archived=true`` returns the archived entries.
    """
    coordinator = _coordinator(request)
    narrator.narrate(coordinator)
    waiting = [int(x) for x in open_ids.split(",")[:50] if x.strip().isdigit()]
    with coordinator._lock:
        items = conversation.entries(coordinator.db, project or None, after=max(0, after), archived=archived)
        answered = [e for e in (conversation.get(coordinator.db, i) for i in waiting)
                    if e and e["kind"] == "decision" and (e.get("decision") or {}).get("resolved")]
        gone = team_names.retired(coordinator.db)
        for entry in items + answered:   # team members are stored by id; show their current names
            entry["text"] = team_names.render(coordinator.config, entry["text"], gone)
        return {"entries": items, "answered": answered,
                "archived_upto": conversation.archived_upto(coordinator.db, project or None),
                "pending": chief_front.pending(coordinator, project or None)}


@router.get("/questions")
def get_questions(request: Request, project: str | None = None) -> dict[str, Any]:
    """The question ledger (owner, 22 Nov 2026): every question a Bot or the Chief of Staff asked,
    newest first, with who answered it, the answer and the option the owner chose."""
    coordinator = _coordinator(request)
    config = coordinator.config
    with coordinator._lock:
        rows = qa_ledger.rows(coordinator.db, project or None)
        daily = qa_ledger.daily_answers(coordinator.db, project or None)
        gone = team_names.retired(coordinator.db)

    def who(value: str | None) -> str | None:
        if value == qa_ledger.CHIEF:
            return config.chief.display_name
        if value == qa_ledger.OWNER:
            return "You"
        return team_names.bot_name(config, value, gone) if value and value != "bot" else ("A Bot" if value else None)

    for row in rows:
        row["answered_by_id"] = row["answered_by"]
        row["asked_by"], row["answered_by"] = who(row["asked_by"]), who(row["answered_by"])
        row["question"] = team_names.render(config, row["question"], gone)
        row["answer"] = team_names.render(config, row["answer"] or "", gone)
        for item in row["thread"]:
            item["by"], item["text"] = who(item["by"]), team_names.render(config, item["text"], gone)
    return {"questions": rows, "daily_answers": daily}


def _instant(text: str | None) -> str | None:
    """An ISO date or time as a UTC timestamp to compare with the entries' ``utc``."""
    if not (text or "").strip():
        return None
    try:
        moment = datetime.fromisoformat(text.strip())
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{text!r} is not a date (YYYY-MM-DD)") from None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).isoformat()


@router.post("/conversation/archive")
def archive_conversation(payload: ArchiveRequest, request: Request) -> dict[str, Any]:
    """Archive the view's chat before a date (all of it when none): hidden from the page and
    from the Chief of Staff; unanswered questions stay."""
    coordinator = _coordinator(request)
    before = _instant(payload.before)
    with coordinator._lock:
        count = conversation.archive(coordinator.db, payload.project or None, before)
        coordinator.db.commit()
        return {"archived": count, "archived_upto": conversation.archived_upto(coordinator.db, payload.project or None)}


@router.post("/conversation/restore")
def restore_conversation(payload: ArchiveRequest, request: Request) -> dict[str, Any]:
    """Show the view's archived chat again, to the page and the Chief of Staff."""
    coordinator = _coordinator(request)
    with coordinator._lock:
        count = conversation.restore(coordinator.db, payload.project or None)
        coordinator.db.commit()
        return {"restored": count}


@router.post("/conversation")
def post_conversation(payload: OwnerMessage, request: Request) -> dict[str, Any]:
    """The owner's message; the Chief of Staff's reply arrives through polling."""
    coordinator = _coordinator(request)
    try:
        entry = chief_front.submit(coordinator, payload.project or None, payload.message,
                                   background=request.app.state.chief_in_background)
    except (ValueError, ConfigError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"entry_id": entry, "pending": chief_front.pending(coordinator, payload.project or None)}


@router.post("/conversation/decisions/{entry_id}")
def post_decision(entry_id: int, payload: DecisionChoice, request: Request) -> dict[str, Any]:
    coordinator = _coordinator(request)
    try:
        chief_front.decide(coordinator, entry_id, payload.choice)
    except (ValueError, ConfigError) as exc:
        with coordinator._lock:
            coordinator.db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"ok": True}


@router.post("/conversation/decisions/{entry_id}/reply")
def post_card_reply(entry_id: int, payload: CardReply, request: Request) -> dict[str, Any]:
    """The owner's own words on an open card: a question, a clarification or another option."""
    coordinator = _coordinator(request)
    try:
        entry = chief_front.reply_to_card(coordinator, entry_id, payload.message,
                                          background=request.app.state.chief_in_background)
    except (ValueError, ConfigError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"entry_id": entry}


@router.get("/conversation/suggestions")
def get_suggestions() -> dict[str, Any]:
    """Ready-made questions for the chips under the message box (content, not code)."""
    data = chief_front.suggestions()
    return {"ask": list(data.get("ask", [])), "edit": list(data.get("edit", []))}


@router.get("/chief")
def get_chief(request: Request) -> dict[str, Any]:
    """How the Chief of Staff is shown (avatar via /api/bots/chief), and what it works with.

    It runs inside this service, so its machine is this host; its harness is the planner's
    agent; its tools are the enabled loop tools.
    """
    config = _coordinator(request).config
    chief = config.chief
    harness = config.planner.agent
    tools = [{"label": t.label, "description": t.description} for t in config.tools.values() if t.enabled]
    model, effort = running_model(_coordinator(request), harness_defaults.LOCAL, harness, *config.chief_model(harness))
    return {"id": "chief", "name": chief.display_name, "role": chief.role, "avatar": chief.avatar,
            "machine": socket.gethostname(), "harness": harness,
            "model": model, "effort": effort, "tools": tools}


@router.get("/loop/history")
def get_loop_history(request: Request, project: str = Query(...), routine: str = Query(...),
                     branch: str = Query(...)) -> dict[str, Any]:
    """Everything recorded for one branch in one routine: steps, reviews, retries, questions."""
    coordinator = _coordinator(request)
    try:
        coordinator.config.repository(project)
    except ConfigError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    history = loop_history.branch_history(coordinator, project, routine, branch)
    if history["state"] is None:
        raise HTTPException(status_code=404, detail=f"{branch} is not in the {routine} routine")
    return history


@router.post("/loop/clear")
def clear_loop(request: Request, project: str | None = None) -> dict[str, Any]:
    """Clear completed branches from the right panel; their histories stay."""
    try:
        return {"cleared": operations.clear_completed(_coordinator(request), project or None)}
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get("/routines")
def get_routines(request: Request, project: str | None = None) -> dict[str, Any]:
    coordinator = _coordinator(request)
    with coordinator._lock:
        return {"routines": routines.rows(coordinator, project or None)}


@router.put("/routines/{name}")
def put_routine(name: str, payload: RoutineSwitch, request: Request) -> dict[str, Any]:
    """The switch in the Routines panel; the change is told in the conversation."""
    coordinator = _coordinator(request)
    with coordinator._lock:
        try:
            changed = routines.switch(coordinator, name, payload.on)
        except ConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        if changed:
            scenario = coordinator.config.scenarios[name]
            project = scenario.projects[0] if len(scenario.projects) == 1 else None
            words = name.replace("_", " ")
            conversation.append(coordinator.db, project, "chief",
                                f"You switched the {words} on. Queued branches will start at their turn."
                                if payload.on else
                                f"You paused the {words}. Work in progress finishes its current step; nothing new starts.")
        coordinator.db.commit()
        return {"routines": routines.rows(coordinator)}
