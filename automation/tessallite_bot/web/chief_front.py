"""The Chief of Staff front door (spec D4): every owner message goes through here.

The owner's message is stored, then the Chief of Staff model receives the recent
conversation, a facts snapshot and the action catalogue, and returns
``{"reply": ..., "actions": [...]}``.  Software validates every action:

* ``enrol_branch``   runs at once when the owner's message names the branch (it only queues);
                     otherwise it becomes a decision card; protected branches are refused
* ``switch_routine`` becomes a decision card; the owner's button switches it
* ``prepare_branch`` becomes a decision card; the owner's button creates the copy and enrols it
* ``set_bot_model``  becomes a decision card; the owner's button saves the Bot's model and effort
* ``set_bot_roles``  becomes a decision card; the owner's button saves the Bot's roles
* ``run_plan``       becomes a plan preview card; the owner's Start work button starts it
* ``design_routine`` is checked by the configuration loader and drawn as a routine card;
                     Save writes it, Change asks what to change, Discard drops it
* ``show_routine``   draws a saved routine as it is now (no buttons)
* ``change_settings`` shows changes to setting tables as before and after; Save writes them
* ``request_change``  a change to the project's code as a task; Start runs it (change_requests.py)
* ``queue_changes``   a list of changes as a queue card; Queue records them and the loop starts
                     them in turn, one per track at a time (change_requests.queue / advance)
* ``ask_owner``      becomes a question card; the button sends its option's words as the
                     owner's reply
* ``pause_work``     becomes a decision card; the owner's button drains the service (nothing new
                     starts, running work finishes), then it restarts or stays paused
* ``resume_work``    runs at once: new work starts again
* ``archive_chat``   becomes a decision card; the owner's button archives the view's chat
* ``reload_settings`` runs at once: the settings file is read again

If the model is unavailable or its answer cannot be read, a read-only status answer from
the records is given instead, so the owner never meets a dead end.  Model, Git and planner
calls run without the coordinator's lock; only database writes take it.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import (chief_merge, config_watch, conversation, loop_questions, merge_owner, qa_ledger, roles, routine_design,
               routines, scenario_runs, settings_change, team_names)
from ..config import ConfigError
from ..loop_adapters import ProviderError, earlier_answers, retry_at
from ..content import load_toml
from ..scenario_defs import describe_scenario
from . import chat, records_brief
from .chief_chat import _snapshot, ask_model, finished_work
from .chief_actions import apply, carry_out, say

if TYPE_CHECKING:
    from ..coordinator import Coordinator

__all__ = ["submit", "respond", "decide", "reply_to_card", "pending", "suggestions"]

PROMPTS_FILE = Path(__file__).resolve().parents[1] / "data" / "chief_prompts.toml"
HISTORY = 16
MAX_MESSAGE = 4000
STALE_MARGIN_SECONDS = 60   # a reply flag older than the planner timeout plus this is left over
LOG = logging.getLogger("tessallite_bot.chief")
_JSON = re.compile(r"\{.*\}", re.DOTALL)


def _prompts() -> dict[str, Any]:
    return load_toml(PROMPTS_FILE)


def ask_owner_limits() -> dict[str, Any]:
    return _prompts()["ask_owner"]


def suggestions() -> dict[str, Any]:
    return _prompts().get("suggestions", {})


def _pending_key(project: str | None) -> str:
    return f"pending:{project or '*'}"


def pending(coordinator: "Coordinator", project: str | None) -> bool:
    return conversation.state_get(coordinator.db, _pending_key(project)) is not None


# -- facts ---------------------------------------------------------------------

def _facts(coordinator: "Coordinator", project: str | None) -> dict[str, Any]:
    # what waits for the owner comes first: the prompt cuts the facts at a length
    facts = {"merge_decisions": merge_owner.waiting(coordinator, project),
             "fixer_questions": loop_questions.waiting(coordinator, project),
             "lane_cards": loop_questions.lane_cards(coordinator, project),
             "held_runs": scenario_runs.held(coordinator, project),
             "merges_in_progress": chief_merge.in_progress(coordinator, project)}
    facts.update(_snapshot(coordinator, project))
    cfg = coordinator.config
    facts["bot_models"] = [{
        "bot": bot.display_name, "preferred_harness": cfg.operator_harness(bot),
        "by_harness": [{"harness": h, "model": cfg.model_for(bot, h)[0] or "the harness default",
                        "effort": cfg.model_for(bot, h)[1] or "the harness default",
                        "can_change_model": bool(getattr(cfg.agents.get(h), "model_args", ()))}
                       for h in cfg.operator_harnesses(bot)],
    } for bot in cfg.operators.values()
        if not project or (cfg.machines.get(bot.machine) and cfg.checkout(cfg.machines[bot.machine], project))]
    facts["routines"] = [
        {k: r[k] for k in ("id", "title", "state", "queued", "running", "blocked")}
        for r in routines.rows(coordinator, project)
    ]
    return facts


def _routine_facts(coordinator: "Coordinator", project: str | None) -> dict[str, Any]:
    facts = routine_design.catalogue(coordinator, project)
    facts["routines"] = [describe_scenario(s) for s in coordinator.config.scenarios.values()
                         if not project or project in s.projects]
    return facts


def _history(coordinator: "Coordinator", project: str | None) -> list[dict[str, str]]:
    items = conversation.entries(coordinator.db, project, limit=HISTORY)
    gone = team_names.retired(coordinator.db)
    return [{"who": e["kind"], "text": team_names.render(coordinator.config, e["text"], gone)[:600]} for e in items]


def _prompt(coordinator: "Coordinator", project: str | None, message: str, source: str = "owner") -> str:
    content = _prompts()
    prompts, limits = content["respond"], content["facts"]
    chief = coordinator.config.chief
    identity = [prompts["identity"].format(name=chief.display_name, role=chief.role)]
    if chief.personality.strip():
        identity.append(prompts["personality"].format(personality=chief.personality.strip()))
    if chief.instructions.strip():
        identity.append(prompts["instructions"].format(instructions=chief.instructions.strip()))
    identity.append(roles.chief_guidance(coordinator.config))
    return (
        prompts["system"].strip() + "\n" + "\n".join(identity)
        + "\n\nACTIONS:\n" + prompts["actions"].strip()
        + "\n\nSELECTED PROJECT: " + (project or "all projects")
        + "\n\nRECENT CONVERSATION (oldest first):\n"
        + json.dumps(_history(coordinator, project), ensure_ascii=False)
        + "\n\nRECORDED FACTS:\n"
        + json.dumps(_facts(coordinator, project), ensure_ascii=False, default=str)[:int(limits["recorded_chars"])]
        + "\n\nQUESTION LEDGER:\n" + earlier_answers(coordinator, project)
        + "\n\nFINISHED WORK (newest first; each job's own final report and the branches it pushed):\n"
        + json.dumps(finished_work(coordinator, project, int(limits["finished_jobs"]), int(limits["report_chars"])),
                     ensure_ascii=False, default=str)
        + "\n\nSETTINGS (current values by table; change them with change_settings):\n"
        + json.dumps(settings_change.view(coordinator), ensure_ascii=False, default=str)
        + "\n\nROUTINE BUILDING (tools, their outcomes, and the routines that exist):\n"
        + json.dumps(_routine_facts(coordinator, project), ensure_ascii=False, default=str)[:int(limits["routine_chars"])]
        + "\n\n" + _header(source, prompts) + "\n" + message
    )


def _header(source: str, prompts: dict[str, Any]) -> str:
    """What the message below is: the owner's words, the watch's report, or the owner's answer
    to a fixer's question (already passed to the fixer)."""
    if source == "watch":
        return _watch_header()
    if source == "answer":
        return prompts["answer_header"].strip()
    if source == "card":
        return prompts["card_header"].strip()
    return "OWNER'S LATEST MESSAGE:"


def _watch_header() -> str:
    from .. import watch   # data/watch.toml: what the watch tells the Chief
    return watch.settings()["prompt"]["header"]


def _parse(raw: str | None) -> dict[str, Any] | None:
    if not raw:
        return None
    match = _JSON.search(raw)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("reply"), str):
        return None
    actions = data.get("actions") or []
    data["actions"] = [a for a in actions if isinstance(a, dict)] if isinstance(actions, list) else []
    return data


# -- entry points --------------------------------------------------------------

def _fallback(coordinator: "Coordinator", project: str | None, message: str, provider: str = "") -> None:
    """A read-only answer from the records; with the provider's refusal line, says why and until when."""
    with coordinator._lock:
        reply = chat.answer(coordinator, message, project)
    words = _prompts()["fallback"]
    if provider:
        # the provider's own words stay in the log, not in the chat (owner, 6 Dec 2026)
        LOG.info("the Chief of Staff's model refused: %s", provider)
        until = retry_at(provider)
        left = ""
        if until:
            minutes = max(0, int((until - datetime.now(timezone.utc)).total_seconds() // 60))
            left = words["left"].format(hours=minutes // 60, minutes=minutes % 60)
        lead = words["provider"].format(
            agent=coordinator.config.planner.agent,
            until=until.strftime(words["until_format"]) if until else words["until_unknown"], left=left)
    else:
        lead = words["unavailable"]
    # a status question gets the short briefing; a question about one plan or machine its answer
    body = records_brief.brief(coordinator, project, words) if reply.get("intent") == "overview" \
        else str(reply.get("text") or "")
    text = lead + "\n\n" + body
    # text only: the status cards carry plan ids, hosts and paths the owner has no use for
    say(coordinator, project, "chief", text)


def respond(coordinator: "Coordinator", project: str | None, message: str, source: str = "owner",
            words: str | None = None) -> None:
    """Produce the Chief of Staff's reply to the owner's latest message, to the watch's report
    of problems in running work (``source="watch"``), or to the owner's answer to a fixer's
    question (``source="answer"``); slow: calls the model."""
    words = message if words is None else words   # the owner's own words, without the card around them
    owner = source in ("owner", "card")   # a reply typed on a card is the owner's own words too
    try:
        config_watch.refresh(coordinator)   # a settings file changed outside the service is read first
        with coordinator._lock:
            prompt = _prompt(coordinator, project, message, source)
        try:
            parsed, provider = _parse(ask_model(coordinator, prompt, project)), ""
        except ProviderError as exc:
            parsed, provider = None, exc.line
        if parsed is None:
            if owner or source == "watch":
                _fallback(coordinator, project, message, provider)
            else:
                LOG.warning("the Chief of Staff could not read the owner's answer to a fixer")
        else:
            if parsed["reply"].strip():
                say(coordinator, project, "chief", parsed["reply"][:4000])
            # only the owner's own words can confirm a branch; the watch's report never does
            apply(coordinator, project, parsed["actions"], words if owner else "",
                  by=qa_ledger.OWNER if owner else qa_ledger.CHIEF)
    except Exception:
        LOG.exception("the Chief of Staff could not answer")
        say(coordinator, project, "chief", _prompts()["fallback"]["failed"])
    finally:
        if owner:   # the flag is the owner's message being answered; other replies never set it
            with coordinator._lock:
                conversation.state_set(coordinator.db, _pending_key(project), None)
                coordinator.db.commit()


def _still_answering(coordinator: "Coordinator", project: str | None) -> bool:
    """A reply is in progress, unless its flag outlived the longest model call (a crash)."""
    started = conversation.state_get(coordinator.db, _pending_key(project))
    if started is None:
        return False
    limit = coordinator.config.planner.timeout_seconds + STALE_MARGIN_SECONDS
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(started)).total_seconds()
    except (TypeError, ValueError):
        return False
    return age < limit


def replies_in_progress(coordinator: "Coordinator") -> int:
    """Owner messages the Chief of Staff is still answering, in every project.  A restart waits
    for them: the reply runs in a thread of this process, and a restart that ends it leaves the
    flag behind, which refuses the owner's next messages (22 Nov 2026: refused for 16 minutes
    after a restart at 11:29)."""
    with coordinator._lock:
        projects = [row["key"].split(":", 1)[1] for row in coordinator.db.execute(
            "SELECT key FROM conversation_state WHERE key LIKE 'pending:%'")]
        # _pending_key writes "*" for no project
        return sum(1 for p in projects if _still_answering(coordinator, None if p == "*" else p))


def forget_replies(coordinator: "Coordinator") -> None:
    """At service start: a reply flag is from a process that has ended, so no reply is under way."""
    with coordinator._lock:
        coordinator.db.execute("DELETE FROM conversation_state WHERE key LIKE 'pending:%'")
        coordinator.db.commit()


def submit(coordinator: "Coordinator", project: str | None, message: str, *,
           background: bool = True) -> int:
    """Store the owner's message and start the reply; returns the stored entry id.

    One message is answered at a time per project: a second one while the Chief of Staff
    is still answering is refused, so replies never cross.
    """
    text = message.strip()
    if not text:
        raise ValueError("write a message")
    if len(text) > MAX_MESSAGE:
        raise ValueError("that message is too long")
    if project:
        coordinator.config.repository(project)
    with coordinator._lock:
        if _still_answering(coordinator, project):
            raise ValueError("I am still answering your last message; send this one when I reply")
        entry = conversation.append(coordinator.db, project, "owner", text)
        conversation.state_set(coordinator.db, _pending_key(project),
                               datetime.now(timezone.utc).isoformat())
        coordinator.db.commit()
    if background:
        threading.Thread(target=respond, args=(coordinator, project, text), daemon=True).start()
    else:
        respond(coordinator, project, text)
    return entry


def reply_to_card(coordinator: "Coordinator", entry_id: int, message: str, *, background: bool = True) -> int:
    """The owner typed on an open card instead of pressing a button (owner, 22 Nov 2026: "there is
    no way I can ask a follow-up question, request clarification or add option C").

    The words are stored as the owner's message; the Chief of Staff answers with the card in front
    of it.  The card stays open for a question; it closes when the Chief acts on the words
    (close_card) or asks a newer question in reply.  Returns the stored entry id.
    """
    text = message.strip()
    if not text:
        raise ValueError("write a message")
    if len(text) > MAX_MESSAGE:
        raise ValueError("that message is too long")
    with coordinator._lock:
        card = conversation.get(coordinator.db, entry_id)
        if card is None or card["kind"] != "decision":
            raise ValueError("no such question")
        if (card["decision"] or {}).get("resolved"):
            raise ValueError("this question was already answered")
        project = card["project"]
        if _still_answering(coordinator, project):
            raise ValueError("I am still answering your last message; send this one when I reply")
        entry = conversation.append(coordinator.db, project, "owner", text,
                                    details={"reply_to": entry_id, "card": card["text"][:160]})
        qa_ledger.card_thread(coordinator.db, entry_id, qa_ledger.OWNER, text)
        conversation.state_set(coordinator.db, _pending_key(project), datetime.now(timezone.utc).isoformat())
        coordinator.db.commit()
    options = [{"id": o.get("id"), "label": o.get("label"), "action": o.get("action")}
               for o in (card["decision"] or {}).get("options", [])]
    framed = (json.dumps({"card_id": entry_id, "question": card["text"][:3000], "options": options},
                         ensure_ascii=False, default=str)[:6000] + "\n\nTHE OWNER'S WORDS:\n" + text)
    args = (coordinator, project, entry_id, entry, framed, text)
    if background:
        threading.Thread(target=_answer_card, args=args, daemon=True).start()
    else:
        _answer_card(*args)
    return entry


def _answer_card(coordinator: "Coordinator", project: str | None, card_id: int, reply_id: int,
                 framed: str, words: str) -> None:
    respond(coordinator, project, framed, source="card", words=words)
    with coordinator._lock:   # a newer question asked in reply replaces the card
        reply = coordinator.db.execute(
            "SELECT text FROM conversation_entries WHERE id > ? AND kind = 'chief' "
            "AND (project IS ? OR project IS NULL) ORDER BY id LIMIT 1", (reply_id, project)).fetchone()
        if reply:   # the Chief's answer goes on the question's ledger entry
            qa_ledger.card_thread(coordinator.db, card_id, qa_ledger.CHIEF, reply["text"])
            coordinator.db.commit()
        newer = coordinator.db.execute(
            "SELECT id FROM conversation_entries WHERE id > ? AND kind = 'decision' "
            "AND (project IS ? OR project IS NULL) ORDER BY id LIMIT 1", (reply_id, project)).fetchone()
        if newer and conversation.close(coordinator.db, card_id, "Replaced by the newer question below",
                                        superseded_by=newer["id"]):
            coordinator.db.commit()
    _deliver_typed_answer(coordinator, project, card_id, words)


def _deliver_typed_answer(coordinator: "Coordinator", project: str | None, card_id: int, words: str) -> None:
    """The Chief closed a lane's question card on the owner's typed answer without passing it on:
    the owner's words go to the lane as its answer (22 Nov 2026: two lanes stayed paused for hours
    behind cards marked answered, because no action carries a typed answer to a loop decision)."""
    with coordinator._lock:
        card = conversation.get(coordinator.db, card_id)
    decision = (card or {}).get("decision") or {}
    resolved = decision.get("resolved") or {}
    # still open (a follow-up question), replaced by a newer question, or answered by a button
    if not resolved or resolved.get("superseded_by") or resolved.get("choice"):
        return
    action = loop_questions.lane_action(card)
    if action is None or scenario_runs.get(coordinator, int(action["run_id"]))["state"] != "PAUSED":
        return   # not a lane's question, or the Chief already passed the answer on
    action.update(answer=words[:4000], relayed=True)
    action.pop("waive", None)
    action.pop("end", None)
    try:
        carry_out(coordinator, project, action)
    except (ConfigError, ValueError, RuntimeError) as exc:
        say(coordinator, project, "chief", f"I could not pass your answer on: {exc}.")


def decide(coordinator: "Coordinator", entry_id: int, choice: str) -> None:
    """The owner pressed a button on a decision card.

    The card is answered under the lock (once only); the action then runs without it.
    """
    with coordinator._lock:
        entry = conversation.get(coordinator.db, entry_id)
        if entry is None:
            raise ValueError("no such decision")
        option = conversation.resolve(coordinator.db, entry_id, choice)
        coordinator.db.commit()
    try:
        carry_out(coordinator, entry["project"], option.get("action") or {})
    except (ConfigError, ValueError, RuntimeError) as exc:
        # the answer is recorded; say what went wrong where the owner pressed the button
        say(coordinator, entry["project"], "chief", f"I could not do that: {exc}.")
        raise
