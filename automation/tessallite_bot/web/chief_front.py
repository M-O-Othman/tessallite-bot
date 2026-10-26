"""The Chief of Staff front door (spec D4): every owner message goes through here.

The owner's message is stored, then the Chief of Staff model receives the recent
conversation, a facts snapshot and the action catalogue, and returns
``{"reply": ..., "actions": [...]}``.  Software validates every action:

* ``enrol_branch``   runs at once when the owner's message names the branch (it only queues);
                     otherwise it becomes a decision card; protected branches are refused
* ``switch_routine`` becomes a decision card; the owner's button switches it
* ``prepare_branch`` becomes a decision card; the owner's button creates the copy and enrols it
* ``set_bot_model``  becomes a decision card; the owner's button saves the Bot's model and effort
* ``run_plan``       becomes a plan preview card; the owner's Start work button starts it

If the model is unavailable or its answer cannot be read, a read-only status answer from
the records is given instead, so the owner never meets a dead end.  Model, Git and planner
calls run without the coordinator's lock; only database writes take it.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import tomllib
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import config_store, conversation, loop_enrol, loop_git, routines, scenario_runs
from ..config import ConfigError
from ..config_sections import model_value
from . import chat
from .chief_chat import _snapshot, ask_model
from .routes_plans import run_preview

if TYPE_CHECKING:
    from ..coordinator import Coordinator

__all__ = ["submit", "respond", "decide", "pending", "suggestions"]

PROMPTS_FILE = Path(__file__).resolve().parents[1] / "data" / "chief_prompts.toml"
HISTORY = 16
MAX_MESSAGE = 4000
STALE_MARGIN_SECONDS = 60   # a reply flag older than the planner timeout plus this is left over
LOG = logging.getLogger("tessallite_bot.chief")
_JSON = re.compile(r"\{.*\}", re.DOTALL)


def _prompts() -> dict[str, Any]:
    return tomllib.loads(PROMPTS_FILE.read_text(encoding="utf-8"))


def suggestions() -> dict[str, Any]:
    return _prompts().get("suggestions", {})


def _pending_key(project: str | None) -> str:
    return f"pending:{project or '*'}"


def pending(coordinator: "Coordinator", project: str | None) -> bool:
    return conversation.state_get(coordinator.db, _pending_key(project)) is not None


# -- facts ---------------------------------------------------------------------

def _facts(coordinator: "Coordinator", project: str | None) -> dict[str, Any]:
    facts = _snapshot(coordinator, project)
    cfg = coordinator.config
    facts["bot_models"] = [{
        "bot": bot.display_name, "harness": cfg.operator_harness(bot),
        "model": bot.model or "the harness default", "effort": bot.effort or "the harness default",
        "can_change_model": bool(getattr(cfg.agents.get(cfg.operator_harness(bot)), "model_args", ())),
    } for bot in cfg.operators.values()
        if not project or (cfg.machines.get(bot.machine) and cfg.checkout(cfg.machines[bot.machine], project))]
    facts["routines"] = [
        {k: r[k] for k in ("id", "title", "state", "queued", "running", "blocked")}
        for r in routines.rows(coordinator, project)
    ]
    return facts


def _history(coordinator: "Coordinator", project: str | None) -> list[dict[str, str]]:
    items = conversation.entries(coordinator.db, project, limit=HISTORY)
    return [{"who": e["kind"], "text": e["text"][:600]} for e in items]


def _prompt(coordinator: "Coordinator", project: str | None, message: str) -> str:
    prompts = _prompts()["respond"]
    chief = coordinator.config.chief
    identity = [prompts["identity"].format(name=chief.display_name, role=chief.role)]
    if chief.personality.strip():
        identity.append(prompts["personality"].format(personality=chief.personality.strip()))
    if chief.instructions.strip():
        identity.append(prompts["instructions"].format(instructions=chief.instructions.strip()))
    return (
        prompts["system"].strip() + "\n" + "\n".join(identity)
        + "\n\nACTIONS:\n" + prompts["actions"].strip()
        + "\n\nSELECTED PROJECT: " + (project or "all projects")
        + "\n\nRECENT CONVERSATION (oldest first):\n"
        + json.dumps(_history(coordinator, project), ensure_ascii=False)
        + "\n\nRECORDED FACTS:\n"
        + json.dumps(_facts(coordinator, project), ensure_ascii=False, default=str)[:16000]
        + "\n\nOWNER'S LATEST MESSAGE:\n" + message
    )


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


# -- actions -------------------------------------------------------------------
# The actions run without the coordinator's lock: enrolment fetches from Git and a plan
# proposal calls the planner, which can take minutes.  Only the writes take the lock.

def _say(coordinator: "Coordinator", project: str | None, kind: str, text: str, **extra: Any) -> None:
    with coordinator._lock:
        conversation.append(coordinator.db, project, kind, text, **extra)
        coordinator.db.commit()


def _named(branch: str, message: str) -> bool:
    """Did the owner write this exact branch name in the message?"""
    return bool(re.search(r"(?<![\w./-])" + re.escape(branch) + r"(?![\w./-])", message))


def _routine_for(coordinator: "Coordinator", project: str | None, name: str | None):
    available = [s for s in coordinator.config.scenarios.values()
                 if s.enabled and (not project or project in s.projects)]
    if name:
        available = [s for s in available if s.name == name]
    if len(available) != 1:
        return None, available
    return available[0], available


def _switch_card(coordinator: "Coordinator", project: str | None, routine: str, on: bool, why: str) -> None:
    verb = "Switch on" if on else "Pause"
    _say(coordinator, project, "decision", f"{why} {verb} the {routine.replace('_', ' ')}?".strip(),
         decision={"options": [
             {"id": "yes", "label": verb, "action": {"type": "switch_routine", "routine": routine, "on": on}},
             {"id": "no", "label": "Not now", "action": {"type": "none"}},
         ]},
         details={"routine": routine})


def _enrol_card(coordinator: "Coordinator", project: str | None, branch: str, routine: str) -> None:
    _say(coordinator, project, "decision",
         f"Add **{branch}** to the {routine.replace('_', ' ')}?",
         decision={"options": [
             {"id": "yes", "label": "Add it", "action": {"type": "enrol_branch", "branch": branch, "routine": routine}},
             {"id": "no", "label": "Not now", "action": {"type": "none"}},
         ]},
         details={"routine": routine, "branch": branch})


def _enrol(coordinator: "Coordinator", project: str | None, action: dict[str, Any],
           message: str | None = None) -> None:
    """Queue the branch.  ``message`` is the owner's text when the model proposed it: a
    branch the owner did not name there is offered as a decision card instead."""
    branch = str(action.get("branch") or "").strip()
    scenario, available = _routine_for(coordinator, project, action.get("routine"))
    if not branch:
        _say(coordinator, project, "chief", "Which branch should I add? I need its exact name.")
        return
    if scenario is None:
        names = ", ".join(s.name.replace("_", " ") for s in available) or "none is available"
        _say(coordinator, project, "chief",
             f"I could not tell which routine should take **{branch}** ({names}). "
             "Tell me the routine, or select the project first.")
        return
    target = project or (scenario.projects[0] if len(scenario.projects) == 1 else None)
    if target is None:
        _say(coordinator, project, "chief", "Select the project first, so I know where the branch lives.")
        return
    if message is not None and not _named(branch, message):
        _enrol_card(coordinator, project, branch, scenario.name)
        return
    try:
        loop_enrol.enrol(coordinator, scenario.name, target, branch)
    except ConfigError as exc:
        _say(coordinator, project, "chief", f"I could not add **{branch}**: {exc}.")
        return
    with coordinator._lock:
        on = routines.is_on(coordinator.db, scenario.name)
    if not on:
        _switch_card(coordinator, project, scenario.name, True,
                     f"**{branch}** is queued, but the {scenario.name.replace('_', ' ')} is paused, so nothing will start.")


def _prepare_card(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    target, source = str(action.get("branch") or "").strip(), str(action.get("from") or "").strip()
    scenario, _ = _routine_for(coordinator, project, action.get("routine"))
    if not target or not source or scenario is None or not project:
        _say(coordinator, project, "chief", "To prepare a branch I need the project, the branch to copy, "
             "a new name and the routine. Tell me what is missing.")
        return
    _say(coordinator, project, "decision",
         f"Create **{target}** as an exact copy of **{source}** and add it to the "
         f"{scenario.name.replace('_', ' ')}? **{source}** itself stays untouched.",
         decision={"options": [
             {"id": "yes", "label": "Create and add", "action": {
                 "type": "prepare_branch", "branch": target, "from": source, "routine": scenario.name}},
             {"id": "no", "label": "Not now", "action": {"type": "none"}},
         ]},
         details={"routine": scenario.name, "from": source, "branch": target})


def _model_card(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    bot = coordinator.config.find_operator(str(action.get("bot") or ""))
    model, effort = str(action.get("model") or "").strip(), str(action.get("effort") or "").strip()
    if bot is None:
        _say(coordinator, project, "chief", "I could not find that Bot. Tell me its name as shown in the team.")
        return
    try:
        model_value(model, "model", "name")
        model_value(effort, "effort", "name")
    except ConfigError:
        _say(coordinator, project, "chief",
             "That does not look like a model or effort name. Tell me the exact name, for example as the harness lists it.")
        return
    harness_name = coordinator.config.operator_harness(bot)
    harness = coordinator.config.agents.get(harness_name)
    if (model and not (harness and harness.model_args)) or (effort and not (harness and harness.effort_args)):
        _say(coordinator, project, "chief",
             f"**{bot.display_name}** works with {harness_name}, which does not take a "
             "model or effort from me. That has to be set in the harness itself.")
        return
    what = (model or "its harness's default model") + (f" at {effort} effort" if effort else "")
    _say(coordinator, project, "decision",
         f"Switch **{bot.display_name}** to {what}? It applies from its next task; work in progress is not interrupted.",
         decision={"options": [
             {"id": "yes", "label": "Switch", "action": {"type": "set_bot_model", "bot": bot.name,
                                                         "model": model, "effort": effort}},
             {"id": "no", "label": "Keep as is", "action": {"type": "none"}},
         ]})


def _save_bot_model(coordinator: "Coordinator", bot_id: str, model: str, effort: str) -> None:
    """Write the Bot's model and effort through the validated, backed-up configuration save."""
    with coordinator._lock:  # read, change and save as one step
        text = coordinator.config.source.read_text(encoding="utf-8")
        table = dict(config_store.read_table(text, ("operators", bot_id)) or {})
        for key, value in (("model", model), ("effort", effort)):
            if value:
                table[key] = value
            else:
                table.pop(key, None)
        config_store.save_text(coordinator, config_store.replace_table(text, ("operators", bot_id), table),
                               label="bot-model")


def _run_plan(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    text = str(action.get("text") or "").strip()
    if not text:
        return
    if not coordinator.config.chat.confirm_before_dispatch:
        # the owner turned the preview off ([chat].confirm_before_dispatch = false)
        plan, _ = coordinator.create_plan(text, default_repository=project)
        with coordinator._lock:
            card = chat.plan_card(coordinator, plan)
        _say(coordinator, project, "chief", "I've started that.", cards=[card])
        return
    preview = run_preview(coordinator, text, project)
    _say(coordinator, project, "chief",
         "Here is how the team would do that. Nothing has started; start it when you are ready.",
         cards=[{"type": "preview", "plan_text": text, "preview": preview}])


def _apply(coordinator: "Coordinator", project: str | None, actions: list[dict[str, Any]],
           message: str) -> None:
    for action in actions[:4]:
        kind = action.get("type")
        if kind == "enrol_branch":
            _enrol(coordinator, project, action, message)
        elif kind == "switch_routine":
            scenario, _ = _routine_for(coordinator, project, action.get("routine"))
            on = action.get("on", True)
            if scenario is None:
                continue
            if not isinstance(on, bool):
                _say(coordinator, project, "chief", "Should I switch it on or pause it?")
                continue
            _switch_card(coordinator, project, scenario.name, on, "")
        elif kind == "run_plan":
            _run_plan(coordinator, project, action)
        elif kind == "prepare_branch":
            _prepare_card(coordinator, project, action)
        elif kind == "set_bot_model":
            _model_card(coordinator, project, action)


# -- entry points --------------------------------------------------------------

def _fallback(coordinator: "Coordinator", project: str | None, message: str) -> None:
    with coordinator._lock:
        reply = chat.answer(coordinator, message, project)
    text = _prompts()["fallback"]["unavailable"] + "\n\n" + str(reply.get("text") or "")
    # text only: the status cards carry plan ids, hosts and paths the owner has no use for
    _say(coordinator, project, "chief", text)


def respond(coordinator: "Coordinator", project: str | None, message: str) -> None:
    """Produce the Chief of Staff's reply to the owner's latest message (slow: calls the model)."""
    try:
        with coordinator._lock:
            prompt = _prompt(coordinator, project, message)
        parsed = _parse(ask_model(coordinator, prompt))
        if parsed is None:
            _fallback(coordinator, project, message)
        else:
            _say(coordinator, project, "chief", parsed["reply"][:4000])
            _apply(coordinator, project, parsed["actions"], message)
    except Exception:
        LOG.exception("the Chief of Staff could not answer")
        _say(coordinator, project, "chief", _prompts()["fallback"]["failed"])
    finally:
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
        _carry_out(coordinator, entry["project"], option.get("action") or {})
    except (ConfigError, ValueError, RuntimeError) as exc:
        # the answer is recorded; say what went wrong where the owner pressed the button
        _say(coordinator, entry["project"], "chief", f"I could not do that: {exc}.")
        raise


def _carry_out(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    kind = action.get("type")
    if kind == "prepare_branch":
        created = loop_git.copy_branch(coordinator.config, project, action["from"], action["branch"])
        _say(coordinator, project, "chief",
             f"Created **{created['branch']}** as a copy of **{created['source']}**; "
             f"adding it to the {action['routine'].replace('_', ' ')}.")
        _enrol(coordinator, project, {"branch": created["branch"], "routine": action["routine"]})
    elif kind == "trust_integration":
        name, branch = action["routine"], action["branch"]
        repo = loop_git.local_checkout(coordinator.config, project)
        loop_git.fetch(repo)
        tip = loop_git.remote_sha(repo, branch)
        if tip is None:
            raise ValueError(f"{branch} is not on the remote")
        with coordinator._lock:
            scenario_runs.set_trust(coordinator, name, project, branch, trusted=True, sha=tip,
                                    reason="the owner set this commit as the trusted starting point")
            coordinator.db.commit()
        _say(coordinator, project, "chief",
             f"**{branch}** is trusted from its current commit. Every merge after it will be reviewed.")
    elif kind == "enrol_branch":
        _enrol(coordinator, project, action)
    elif kind == "set_bot_model":
        _save_bot_model(coordinator, action["bot"], action.get("model", ""), action.get("effort", ""))
        bot = coordinator.config.operators[action["bot"]]
        _say(coordinator, project, "chief",
             f"Done. **{bot.display_name}** uses {bot.model or 'its harness default model'}"
             f"{' at ' + bot.effort + ' effort' if bot.effort else ''} from its next task.")
    elif kind == "switch_routine":
        name, on = action["routine"], action.get("on") is True
        with coordinator._lock:
            routines.switch(coordinator, name, on)
            coordinator.db.commit()
        words = name.replace("_", " ")
        _say(coordinator, project, "chief",
             f"The {words} is on. Queued branches will start at their turn." if on else
             f"The {words} is paused. Work in progress finishes its current step; nothing new starts.")
