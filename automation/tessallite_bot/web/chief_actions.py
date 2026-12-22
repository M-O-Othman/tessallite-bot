"""What the Chief of Staff's actions and the owner's buttons do.

``apply`` carries out the actions the model returned (most become decision cards);
``carry_out`` does what a pressed button asks.  Both run without the coordinator's lock:
enrolment and branch copies call Git and a plan proposal calls the planner, which can take
minutes.  Only the writes take the lock (``say``).
"""
from __future__ import annotations

import logging
import re
import threading
from typing import TYPE_CHECKING, Any

from .. import (change_requests, config_store, config_watch, conversation, harness_limits, loop_adapters, loop_enrol, loop_git, loop_questions, qa_ledger,
               merge_owner, routine_design, routines, scenario_runs, service_state, settings_change, team_names)
from ..config import ConfigError
from ..config_sections import model_value
from ..scenario_defs import describe_scenario
from . import chat
from .routes_plans import run_preview

if TYPE_CHECKING:
    from ..coordinator import Coordinator

__all__ = ["say", "apply", "carry_out"]

MAX_ACTIONS = 20   # one message may queue a whole list of branches the owner named


def say(coordinator: "Coordinator", project: str | None, kind: str, text: str, **extra: Any) -> None:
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
    say(coordinator, project, "decision", f"{why} {verb} the {routine.replace('_', ' ')}?".strip(),
         decision={"options": [
             {"id": "yes", "label": verb, "action": {"type": "switch_routine", "routine": routine, "on": on}},
             {"id": "no", "label": "Not now", "action": {"type": "none"}},
         ]},
         details={"routine": routine})


def _enrol_card(coordinator: "Coordinator", project: str | None, branch: str, routine: str) -> None:
    say(coordinator, project, "decision",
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
        say(coordinator, project, "chief", "Which branch should I add? I need its exact name.")
        return
    if scenario is None:
        names = ", ".join(s.name.replace("_", " ") for s in available) or "none is available"
        say(coordinator, project, "chief",
             f"I could not tell which routine should take **{branch}** ({names}). "
             "Tell me the routine, or select the project first.")
        return
    target = project or (scenario.projects[0] if len(scenario.projects) == 1 else None)
    if target is None:
        say(coordinator, project, "chief", "Select the project first, so I know where the branch lives.")
        return
    if message is not None and not _named(branch, message):
        _enrol_card(coordinator, project, branch, scenario.name)
        return
    try:
        loop_enrol.enrol(coordinator, scenario.name, target, branch)
    except ConfigError as exc:
        say(coordinator, project, "chief", f"I could not add **{branch}**: {exc}.")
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
        say(coordinator, project, "chief", "To prepare a branch I need the project, the branch to copy, "
             "a new name and the routine. Tell me what is missing.")
        return
    say(coordinator, project, "decision",
         f"Create **{target}** as an exact copy of **{source}** and add it to the "
         f"{scenario.name.replace('_', ' ')}? **{source}** itself stays untouched.",
         decision={"options": [
             {"id": "yes", "label": "Create and add", "action": {
                 "type": "prepare_branch", "branch": target, "from": source, "routine": scenario.name}},
             {"id": "no", "label": "Not now", "action": {"type": "none"}},
         ]},
         details={"routine": scenario.name, "from": source, "branch": target})


def _roles_card(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    """The Bot's whole new role list, for the owner to confirm with a button."""
    config = coordinator.config
    bot = config.find_operator(str(action.get("bot") or ""))
    if bot is None:
        say(coordinator, project, "chief", "I could not find that Bot. Tell me its name as shown in the team.")
        return
    wanted = [str(r).strip() for r in action.get("roles") or [] if str(r).strip()]
    known = {name: role for name, role in config.roles.items() if not role.pinned}
    unknown = [r for r in wanted if r not in known]
    if not wanted or unknown:
        say(coordinator, project, "chief",
             f"A Bot's roles must come from: {', '.join(r.label for r in known.values())}."
             + (f" I do not know {', '.join(unknown)}." if unknown else ""))
        return
    labels = ", ".join(known[r].label for r in wanted)
    say(coordinator, project, "decision",
         f"Give **{bot.display_name}** the roles {labels}? It applies from its next task; work in "
         "progress is not interrupted.",
         decision={"options": [
             {"id": "yes", "label": "Change roles", "action": {"type": "set_bot_roles", "bot": bot.name,
                                                               "roles": wanted}},
             {"id": "no", "label": "Keep as is", "action": {"type": "none"}},
         ]})


def _save_bot_roles(coordinator: "Coordinator", bot_id: str, wanted: list[str]) -> None:
    with coordinator._lock:  # read, change and save as one step
        text = coordinator.config.source.read_text(encoding="utf-8")
        table = dict(config_store.read_table(text, ("operators", bot_id)) or {})
        if not table:
            raise ConfigError("that Bot is no longer in the team")
        table["roles"] = list(wanted)
        config_store.save_text(coordinator, config_store.replace_table(text, ("operators", bot_id), table),
                               label="bot-roles")


def _model_card(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    bot = coordinator.config.find_operator(str(action.get("bot") or ""))
    model, effort = str(action.get("model") or "").strip(), str(action.get("effort") or "").strip()
    if bot is None:
        say(coordinator, project, "chief", "I could not find that Bot. Tell me its name as shown in the team.")
        return
    try:
        model_value(model, "model", "name")
        model_value(effort, "effort", "name")
    except ConfigError:
        say(coordinator, project, "chief",
             "That does not look like a model or effort name. Tell me the exact name, for example as the harness lists it.")
        return
    # the harness the owner named (a model belongs to a harness), else the one the Bot uses now
    allowed = coordinator.config.operator_harnesses(bot)
    asked = str(action.get("harness") or "").strip()
    harness_name = next((h for h in allowed if h.lower() == asked.lower()), None) if asked else \
        coordinator.config.operator_harness(bot)
    if harness_name is None:
        say(coordinator, project, "chief",
             f"**{bot.display_name}** cannot use {asked}; on {bot.machine} it may use "
             f"{', '.join(allowed) or 'no harness'}. Add the harness to its machine first.")
        return
    harness = coordinator.config.agents.get(harness_name)
    if (model and not (harness and harness.model_args)) or (effort and not (harness and harness.effort_args)):
        say(coordinator, project, "chief",
             f"{harness_name} does not take a model or effort from me, so **{bot.display_name}** "
             "cannot be switched that way. That has to be set in the harness itself.")
        return
    what = (model or "the harness's default model") + (f" at {effort} effort" if effort else "")
    say(coordinator, project, "decision",
         f"Switch **{bot.display_name}** to {harness_name} with {what}? It applies from its next task; "
         "work in progress is not interrupted.",
         decision={"options": [
             {"id": "yes", "label": "Switch", "action": {"type": "set_bot_model", "bot": bot.name,
                                                         "harness": harness_name,
                                                         "model": model, "effort": effort}},
             {"id": "no", "label": "Keep as is", "action": {"type": "none"}},
         ]})


def _save_bot_model(coordinator: "Coordinator", bot_id: str, model: str, effort: str, harness: str = "") -> None:
    """Write the Bot's harness, model and effort together through the validated, backed-up save."""
    with coordinator._lock:  # read, change and save as one step
        text = coordinator.config.source.read_text(encoding="utf-8")
        table = dict(config_store.read_table(text, ("operators", bot_id)) or {})
        if not table:
            raise ConfigError("that Bot is no longer in the team")
        current = coordinator.config.operators.get(bot_id)
        harness = harness or (coordinator.config.operator_harness(current) if current else "")
        table["preferred_harness"] = harness
        # the model belongs to that harness; an older single model moves to the harness it was for
        chosen = {name: dict(v) for name, v in (table.get("harness_models") or {}).items()}
        old_model, old_effort = table.pop("model", ""), table.pop("effort", "")
        if (old_model or old_effort) and current:
            chosen.setdefault(coordinator.config.operator_harness(current), {"model": old_model, "effort": old_effort})
        chosen[harness] = {k: v for k, v in (("model", model), ("effort", effort)) if v}
        table["harness_models"] = {name: v for name, v in chosen.items() if v}
        config_store.save_text(coordinator, config_store.replace_table(text, ("operators", bot_id), table),
                               label="bot-model")


def _run_plan(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    text = str(action.get("text") or "").strip()
    if not text:
        return
    # what the Chief told the owner it would do goes to the planner with the owner's words,
    # so a promise made in the conversation (a GPT review, a branch) is not lost on the way
    understood = str(action.get("understood") or "").strip()
    if understood:
        text = f"{text}\n\nAs the Chief of Staff confirmed with the owner: {understood}"
    if not coordinator.config.chat.confirm_before_dispatch:
        # the owner turned the preview off ([chat].confirm_before_dispatch = false)
        plan, _ = coordinator.create_plan(text, default_repository=project)
        with coordinator._lock:
            card = chat.plan_card(coordinator, plan)
        say(coordinator, project, "chief", "I've started that.", cards=[card])
        return
    preview = run_preview(coordinator, text, project)
    say(coordinator, project, "chief",
         "Here is how the team would do that. Nothing has started; start it when you are ready.",
         cards=[{"type": "preview", "plan_text": text, "preview": preview}])


def _routine_card(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    """Draw the proposed routine with Save, Change and Discard; nothing is saved yet."""
    name, definition = str(action.get("name") or "").strip(), action.get("routine")
    if project and isinstance(definition, dict) and not definition.get("projects"):
        definition = {**definition, "projects": [project]}
    try:
        checked = routine_design.check(coordinator, name, definition)
    except ConfigError as exc:
        # the model sees this in the conversation and sends a corrected routine
        say(coordinator, project, "chief", f"I could not put that routine together yet: {exc}.")
        return
    switch_on = action.get("switch_on") is True
    exists = name in coordinator.config.scenarios
    verb = "Change" if exists else "Create"
    say(coordinator, project, "decision",
         f"{verb} the **{name.replace('_', ' ')}** routine as drawn below?"
         + (" It will start switched on." if switch_on else " It will start switched off."),
         cards=[{"type": "routine", "name": name, "definition": checked,
                 "tools": routine_design.catalogue(coordinator, project)["tools"]}],
         decision={"options": [
             {"id": "save", "label": "Save", "action": {"type": "save_routine", "name": name,
                                                       "routine": checked, "switch_on": switch_on}},
             {"id": "change", "label": "Change", "action": {"type": "change_routine", "name": name}},
             {"id": "discard", "label": "Discard", "action": {"type": "none"}},
         ]},
         details={"routine": name})


def _show_routine(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    """Draw a saved routine as it is now; nothing to save or change."""
    name = str(action.get("name") or "").strip()
    scenario = coordinator.config.scenarios.get(name)
    if scenario is None or (project and project not in scenario.projects):
        known = ", ".join(s.name for s in coordinator.config.scenarios.values()
                          if not project or project in s.projects) or "none"
        say(coordinator, project, "chief", f"There is no routine named {name!r} here. Routines: {known}.")
        return
    state = "switched on" if routines.is_on(coordinator.db, name) else "switched off"
    say(coordinator, project, "chief", f"The **{name.replace('_', ' ')}** routine as saved ({state}):",
        cards=[{"type": "routine", "name": name, "definition": describe_scenario(scenario),
                "tools": routine_design.catalogue(coordinator, project)["tools"]}],
        details={"routine": name})


def _change_request_card(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    """The owner's change as a task, ready to start: a new branch, a fixer Bot, tests, push."""
    change = str(action.get("change") or "").strip()
    if not project or not change:
        say(coordinator, project, "chief", "Which project, and what should change?")
        return
    say(coordinator, project, "decision",
        f"Start this change as a task? A fixer Bot makes it on a new branch, tests it and pushes it:\n> {change}",
        decision={"options": [
            {"id": "start", "label": "Start", "action": {"type": "start_change", "change": change,
                                                        "branch": action.get("branch"),
                                                        "routine": action.get("routine")}},
            {"id": "discard", "label": "Discard", "action": {"type": "none"}},
        ]})


def _queue_card(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    """The owner's list of changes as a queue, ready to record: they start in turn on the loop."""
    items = [i for i in (action.get("items") or []) if isinstance(i, dict)]
    if not project or not items:
        say(coordinator, project, "chief", "Which project, and which changes should be queued?")
        return
    def line(item: dict[str, Any]) -> str:
        after = "after everything queued before it; " if item.get("after_queue") is True else ""
        what = (f"full review of the whole branch {str(item.get('change') or '')[:70]}".rstrip()
                if item.get("kind") == "review" else str(item.get("change") or "")[:90])
        return f"- {str(item.get('track') or '-')}: **{item.get('branch')}** - {after}{what}"

    lines = "\n".join(line(i) for i in items)
    say(coordinator, project, "decision",
        f"Queue these {len(items)} changes? They start in this order, one per track at a time and "
        f"never more at once than the routine's fixer limit; each branch is made from the "
        f"integration branch when its change starts:\n{lines}",
        decision={"options": [
            {"id": "start", "label": "Queue", "action": {"type": "start_queue", "items": items,
                                                        "routine": action.get("routine")}},
            {"id": "discard", "label": "Discard", "action": {"type": "none"}},
        ]})


def _settings_card(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    """Show a settings change as before and after, with Save and Discard; nothing is saved yet."""
    changes = action.get("changes")
    try:
        shown = settings_change.propose(coordinator, changes)
    except ConfigError as exc:
        # the model sees this in the conversation and sends a corrected change
        say(coordinator, project, "chief", f"I could not prepare that settings change: {exc}.")
        return
    why = str(action.get("why") or "").strip()
    say(coordinator, project, "decision",
        ((why + "\n\n") if why else "") + "Change these settings?\n"
        + "\n".join(settings_change.card_lines(shown)),
        decision={"options": [
            {"id": "save", "label": "Save", "action": {"type": "save_settings", "changes": changes}},
            {"id": "discard", "label": "Discard", "action": {"type": "none"}},
        ]})


LOG = logging.getLogger(__name__)

# what the Chief of Staff may do on its own about a question that waits for the owner, when the
# recorded rules settle it; the other actions that answer for the owner need the owner's words
FROM_THE_RULES = {"answer_fixer_question", "choose_option", "continue_change", "retry_lane", "lane_to_end"}
OWNER_WORDS_ONLY = {"request_branch_change", "reconcile_merge", "close_card"}


def _from_the_rules(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> bool:
    """The Chief of Staff answers a waiting question on its own: only from the constitution, the ways
    of work or the owner's recorded answers, which it names, and marked as its own decision (owner,
    22 Dec 2026).  Until then its hourly watch answered with the owner's earlier words and the
    answer was recorded as the owner's: 20 of them, one used as the approval to change protected
    code.  False, and the question stays with the owner, when it names no source, when the action
    needs the owner's own words, or when its answers did not settle the same run already."""
    kind = action.get("type")
    if kind not in FROM_THE_RULES | OWNER_WORDS_ONLY:
        return True   # it proposes a card or a setting, which the owner confirms
    sources = [str(s).strip() for s in action.get("sources") or [] if str(s).strip()] \
        if isinstance(action.get("sources"), list) else []
    run_id = None
    if kind in ("answer_fixer_question", "choose_option"):
        with coordinator._lock:
            try:
                card = conversation.get(coordinator.db, int(action.get("card_id") or 0)) or {}
            except (TypeError, ValueError):
                card = {}
        lane = loop_questions.lane_action(card) if card else None
        if kind == "choose_option" and lane is None:
            return False   # a merge's or a setting's card: the owner's choice
        run_id = (lane or {}).get("run_id")
    limit = int(loop_adapters.settings()["chief_answers_in_a_row"])
    if kind in OWNER_WORDS_ONLY or not sources:
        return False
    if run_id is not None:
        with coordinator._lock:
            if qa_ledger.chief_answers_in_a_row(coordinator.db, int(run_id)) >= limit:
                return False
    action.update(by=qa_ledger.CHIEF, sources=sources)
    what = str(action.get("branch") or "").strip() or "a waiting question"
    say(coordinator, project, "chief", loop_adapters.settings()["chief_decision_mark"].strip().format(
        branch=what, sources="; ".join(sources)))
    return True


def _with_sources(answer: str, action: dict[str, Any]) -> str:
    return f"{answer}\n\nDecided from: {'; '.join(action['sources'])}" if action.get("by") == qa_ledger.CHIEF else answer


def apply(coordinator: "Coordinator", project: str | None, actions: list[dict[str, Any]],
           message: str, by: str = qa_ledger.OWNER) -> None:
    """Carry out the Chief of Staff's actions: from the owner's own words, or (``by`` the Chief) from
    its watch over running work."""
    for action in actions[:MAX_ACTIONS]:
        kind = action.get("type")
        action.pop("by", None)   # who decided is software's to say, never the model's
        if by != qa_ledger.OWNER and not _from_the_rules(coordinator, project, action):
            LOG.info("left to the owner: %s on %s", kind, action.get("branch") or action.get("card_id"))
            continue
        if kind == "enrol_branch":
            _enrol(coordinator, project, action, message)
        elif kind == "switch_routine":
            scenario, _ = _routine_for(coordinator, project, action.get("routine"))
            on = action.get("on", True)
            if scenario is None:
                continue
            if not isinstance(on, bool):
                say(coordinator, project, "chief", "Should I switch it on or pause it?")
                continue
            _switch_card(coordinator, project, scenario.name, on, "")
        elif kind == "run_plan":
            _run_plan(coordinator, project, action)
        elif kind == "prepare_branch":
            _prepare_card(coordinator, project, action)
        elif kind == "set_bot_model":
            _model_card(coordinator, project, action)
        elif kind == "design_routine":
            _routine_card(coordinator, project, action)
        elif kind == "show_routine":
            _show_routine(coordinator, project, action)
        elif kind == "change_settings":
            _settings_card(coordinator, project, action)
        elif kind == "request_change":
            _change_request_card(coordinator, project, action)
        elif kind == "queue_changes":
            _queue_card(coordinator, project, action)
        elif kind == "ask_owner":
            _question_card(coordinator, project, action)
        elif kind == "set_bot_roles":
            _roles_card(coordinator, project, action)
        elif kind == "reload_settings":
            _reload(coordinator, project)
        elif kind == "pause_work":
            _pause_card(coordinator, project, action.get("restart") is True)
        elif kind == "resume_work":
            _resume(coordinator, project)
        elif kind == "archive_chat":
            _archive_card(coordinator, project, action)
        elif kind == "request_branch_change":
            _change_card(coordinator, project, action)
        elif kind == "reconcile_merge":
            _reconcile_card(coordinator, project, action)
        elif kind == "retry_held":
            _held_card(coordinator, project, action)
        elif kind == "answer_fixer_question":
            _fixer_answer_card(coordinator, project, action)
        elif kind == "continue_change":
            _continue_change(coordinator, project, action)
        elif kind == "retry_lane":
            _retry_lane(coordinator, project, action)
        elif kind == "lane_to_end":
            _lane_to_end(coordinator, project, action)
        elif kind == "close_card":
            _close_card(coordinator, project, action)
        elif kind == "choose_option":
            _choose_option(coordinator, project, action)


def _change_card(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    """The owner described a change for a branch waiting at its merge: a fixer gets it."""
    branch, change = str(action.get("branch") or "").strip(), str(action.get("change") or "").strip()
    waiting = {w["branch"]: w for w in merge_owner.waiting(coordinator, project)}
    if branch not in waiting or not change:
        names = ", ".join(waiting) or "none"
        say(coordinator, project, "chief", f"No branch I know of waits for a change with that name (waiting: {names}). "
             "Tell me the branch and the change.")
        return
    _relay(coordinator, project, f"Sent to a fixer for **{branch}**, instead of choosing a side:", change,
           {"type": "branch_change", "run_id": waiting[branch]["run_id"], "change": change[:4000]})


def _reconcile_card(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    """The owner decided how a paused merge goes on, in their own words: the merge resumes and
    follows the decision (owner, 30 Oct)."""
    branch, guidance = str(action.get("branch") or "").strip(), str(action.get("guidance") or "").strip()
    waiting = {w["branch"]: w for w in merge_owner.waiting(coordinator, project)}
    if branch not in waiting or not guidance:
        names = ", ".join(waiting) or "none"
        say(coordinator, project, "chief", f"No merge I know of waits for a decision with that name (waiting: {names}). "
             "Tell me the branch and what the merge should do.")
        return
    _relay(coordinator, project, f"The merge of **{branch}** resumes with your decision:", guidance,
           {"type": "merge_reconcile", "run_id": waiting[branch]["run_id"], "guidance": guidance[:4000]})


def _fixer_answer_card(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    """The owner answered a lane's waiting question in their own words: it goes to that lane.

    With ``card_id`` the card names the lane and how it is answered (a fixer's question or an
    owner decision); the card then closes.  By branch alone only when the branch has one waiting
    question: an answer named by branch once went to an older parked question of the same
    branch instead of the decision the owner was answering (24 Nov 2026)."""
    branch, answer = str(action.get("branch") or "").strip(), str(action.get("answer") or "").strip()
    if answer:
        answer = _with_sources(answer, action)
    if action.get("card_id") not in (None, "") and answer:
        _answer_lane_card(coordinator, project, action, answer)
        return
    cards = [c for c in loop_questions.lane_cards(coordinator, project) if c["branch"] == branch]
    if len(cards) > 1:
        listed = "; ".join(f"card {c['card_id']}, {c['kind']}: {c['question']}" for c in cards)
        say(coordinator, project, "chief", f"More than one question waits on **{branch}** ({listed}). "
            "Tell me which one your answer is for.")
        return
    waiting = {w["branch"]: w for w in loop_questions.waiting(coordinator, project)}
    if len(cards) == 1 and (branch not in waiting or waiting[branch]["run_id"] != cards[0]["run_id"]):
        _answer_lane_card(coordinator, project, {**action, "card_id": cards[0]["card_id"]}, answer)
        return
    if branch not in waiting or not answer:
        names = ", ".join(waiting) or "none"
        say(coordinator, project, "chief", f"No Bot's question waits on a branch with that name (waiting: {names}). "
             "Tell me the branch and your answer.")
        return
    _relay(coordinator, project, f"Sent {_whose(action)} to the Bot on **{branch}**:", answer,
           {"type": "answer_fixer", "run_id": waiting[branch]["run_id"], "answer": answer[:4000], "relayed": True,
            "by": action.get("by", qa_ledger.OWNER)})


def _whose(action: dict[str, Any]) -> str:
    return "my decision" if action.get("by") == qa_ledger.CHIEF else "your answer"


def _answer_lane_card(coordinator: "Coordinator", project: str | None, action: dict[str, Any], answer: str) -> None:
    """The owner's words answer the lane behind one open card, the way its own buttons would."""
    try:
        card_id = int(action["card_id"])
    except (TypeError, ValueError):
        say(coordinator, project, "chief", "I could not tell which card your answer is for. Tell me the question.")
        return
    with coordinator._lock:
        card = conversation.get(coordinator.db, card_id)
    lane = loop_questions.lane_action(card)
    if lane is None or (card["decision"] or {}).get("resolved"):
        say(coordinator, project, "chief", "That card no longer waits for an answer.")
        return
    branch = scenario_runs.get(coordinator, int(lane["run_id"]))["subject"]
    lane.update(answer=answer[:4000], relayed=True, by=action.get("by", qa_ledger.OWNER))
    lane.pop("waive", None)
    lane.pop("end", None)
    if not _relay(coordinator, project, f"Sent {_whose(action)} to **{branch}**:", answer, lane):
        return
    with coordinator._lock:
        if conversation.close(coordinator.db, card_id, "Answered in your own words"):
            coordinator.db.commit()


def _choose_option(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    """The owner chose one of an open card's options in their own words: it is carried out as if
    its button were pressed (6 Dec 2026: the Chief could only close the card, said "Done", and
    X19's merge stayed paused, since no action of its own ran a card's option)."""
    try:
        entry_id = int(action.get("card_id"))
    except (TypeError, ValueError):
        return
    with coordinator._lock:
        card = conversation.get(coordinator.db, entry_id)
        if not card or card["kind"] != "decision" or card["project"] not in (project, None):
            return
        try:
            option = conversation.resolve(coordinator.db, entry_id, str(action.get("option") or ""),
                                          by=action.get("by", qa_ledger.OWNER))
        except ValueError as exc:
            coordinator.db.rollback()
            say(coordinator, project, "chief", f"I could not carry out that choice: {exc}.")
            return
        coordinator.db.commit()
    try:
        chosen = dict(option.get("action") or {})
        if action.get("by") == qa_ledger.CHIEF:
            chosen.update(by=qa_ledger.CHIEF, answer=_with_sources(str(chosen.get("answer") or ""), action), relayed=True)
        carry_out(coordinator, project, chosen)
    except (ConfigError, ValueError, RuntimeError) as exc:
        say(coordinator, project, "chief", f"I could not do that: {exc}.")


def _close_card(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    """The owner's own words decided an open card: it closes, saying how it was answered."""
    try:
        entry_id = int(action.get("card_id"))
    except (TypeError, ValueError):
        return
    note = str(action.get("note") or "Answered in your own words").strip()
    with coordinator._lock:
        card = conversation.get(coordinator.db, entry_id)
        if card and card["project"] in (project, None) and conversation.close(coordinator.db, entry_id, note):
            coordinator.db.commit()


def _continue_change(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    """The owner said how a stopped lane change goes on: it starts again at once, on its branch."""
    branch, instruction = str(action.get("branch") or "").strip(), str(action.get("instruction") or "").strip()
    try:
        began = change_requests.resume_change(coordinator, project or "", branch, instruction)
    except ConfigError as exc:
        say(coordinator, project, "chief", f"I could not go on with **{branch}**: {exc}.")
        return
    carried = " with the work the earlier attempt saved" if began["carried"] else ""
    say(coordinator, project, "chief",
        f"{began['bot']} goes on with **{branch}**{carried}, following your instruction:\n\n> "
        + instruction[:3000].replace(chr(10), chr(10) + "> "))


def _retry_lane(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    """A stopped queued lane goes back to the queue at its place (owner, 14 Dec 2026)."""
    branch = str(action.get("branch") or "").strip()
    try:
        change_requests.requeue_lane(coordinator, project or "", branch)
    except ConfigError as exc:
        say(coordinator, project, "chief", f"I could not queue **{branch}** again: {exc}.")
        return
    say(coordinator, project, "chief", f"**{branch}** is queued again at its place and starts at its turn.")


def _lane_to_end(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    """A queued lane goes to the end of the queue; it is never dropped (owner, 22 Dec 2026)."""
    branch = str(action.get("branch") or "").strip()
    try:
        change_requests.lane_to_end(coordinator, project or "", branch)
    except ConfigError as exc:
        say(coordinator, project, "chief", f"I could not move **{branch}** to the end of the queue: {exc}.")
        return
    say(coordinator, project, "chief", f"**{branch}** goes to the end of the queue and starts when its turn comes.")


def _relay(coordinator: "Coordinator", project: str | None, said: str, words: str, action: dict[str, Any]) -> bool:
    """The owner's own words go where they were meant at once, quoted back (owner, 21 Nov 2026: a
    card asking to send the owner's answer to the Bot "is a waste of time"); False when they
    could not be passed on."""
    try:
        carry_out(coordinator, project, action)
    except (ConfigError, ValueError, RuntimeError) as exc:
        say(coordinator, project, "chief", f"I could not pass that on: {exc}.")
        return False
    say(coordinator, project, "chief", f"{said}\n\n> {words[:3000].replace(chr(10), chr(10) + '> ')}")
    return True


def _held_card(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    """The owner says a provider limit has ended: offer the held branches again."""
    branch = str(action.get("branch") or "").strip() or None
    held = [h for h in scenario_runs.held(coordinator, project) if not branch or h["branch"] == branch]
    limits = [] if branch else harness_limits.in_force(coordinator.config)
    if not held and not limits:
        say(coordinator, project, "chief", "No branch is held by a provider limit.")
        return
    if held:
        names = ", ".join(f"**{h['branch']}**" for h in held)
        text = (f"{names} {'is' if len(held) == 1 else 'are'} held by a provider limit until "
                f"{held[0]['held_until'][:16].replace('T', ' ')} UTC.")
    else:
        text = f"No branch is held, but {len(limits)} fixer harness{'es are' if len(limits) > 1 else ' is'} " \
               "still marked as limited, so queued lanes do not start."
    if limits:
        text += " Retrying lifts the limit for every fixer, and queued lanes start in turn."
    say(coordinator, project, "decision",
         f"{text} Retry now?",
         decision={"options": [
             {"id": "yes", "label": "Retry now", "action": {"type": "retry_held", "branch": branch}},
             {"id": "no", "label": "Not now", "action": {"type": "none"}},
         ]})


def _pause_card(coordinator: "Coordinator", project: str | None, restart: bool) -> None:
    """A clean stop: nothing new starts, running work finishes; then a restart or a pause."""
    from .chief_front import _prompts   # data/chief_prompts.toml [service]

    texts = _prompts()["service"]
    mode = "restart" if restart else "pause"
    say(coordinator, project, "decision", texts[f"ask_{mode}"],
        decision={"options": [
            {"id": "yes", "label": texts[f"button_{mode}"], "action": {"type": "drain_service", "mode": mode}},
            {"id": "no", "label": "Not now", "action": {"type": "none"}},
        ]})


def _archive_card(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    """The owner asked to clear the chat: confirm before it is archived (nothing is deleted)."""
    from datetime import date
    from .chief_front import _prompts   # data/chief_prompts.toml [archive]

    texts = _prompts()["archive"]
    before = str(action.get("before") or "").strip()
    if before:
        try:
            before = date.fromisoformat(before).isoformat()
        except ValueError:
            say(coordinator, project, "chief", texts["bad_date"].format(date=before))
            return
    say(coordinator, project, "decision",
        texts["ask_before"].format(date=before) if before else texts["ask_all"],
        decision={"options": [
            {"id": "yes", "label": texts["button"], "action": {"type": "archive_chat", "before": before or None}},
            {"id": "no", "label": "Not now", "action": {"type": "none"}},
        ]})


def _resume(coordinator: "Coordinator", project: str | None) -> None:
    from .chief_front import _prompts   # data/chief_prompts.toml [service]

    done = service_state.apply(coordinator, "resume", None, by="owner")
    say(coordinator, project, "chief", _prompts()["service"]["resumed" if done else "not_paused"])


def _reload(coordinator: "Coordinator", project: str | None) -> None:
    """Read the settings file again now (the owner asked); nothing changes when it is invalid."""
    from .chief_front import _prompts   # data/chief_prompts.toml [reload]

    texts = _prompts()["reload"]
    outcome = config_watch.refresh(coordinator, force=True)
    if outcome.startswith("invalid"):
        say(coordinator, project, "chief", texts["invalid"].format(reason=outcome.split(": ", 1)[-1]))
    else:
        say(coordinator, project, "chief", texts["done"])


def _question_card(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    """A choice for the owner as buttons; each button sends its option's words as the owner's
    reply, so the Chief of Staff acts on it exactly as on a typed message."""
    from .chief_front import ask_owner_limits   # data/chief_prompts.toml [ask_owner]

    limits = ask_owner_limits()
    question = str(action.get("question") or "").strip()[:int(limits["question_chars"])]
    details = str(action.get("details") or "").strip()[:int(limits["details_chars"])]
    options = [(str(o.get("label") or "").strip()[:int(limits["label_chars"])],
                str(o.get("say") or "").strip()[:int(limits["say_chars"])],
                str(o.get("impact") or "").strip()[:int(limits["impact_chars"])])
               for o in action.get("options") or [] if isinstance(o, dict)]
    options = [(label, words, impact) for label, words, impact in options if label and words]
    if not question or not 2 <= len(options) <= int(limits["max_options"]):
        return   # the reply already says it in words; a malformed card is left out
    earlier = loop_questions.earlier_numbers(action.get("earlier"))   # the record; not in the card's words
    # what exactly is decided and what each option does (owner, 5 Dec 2026: a card asked to approve
    # a rules change without saying what the change was)
    text = "\n\n".join(part for part in (
        question, details, "\n".join(f"- **{label}**: {impact}" for label, _, impact in options if impact)) if part)
    work = str(action.get("work") or "").strip()[:120]   # the ledger names the work (owner, 22 Nov 2026)
    machines = _machines_asked_about(coordinator.config, action.get("machines"))
    say(coordinator, project, "decision", text,
        decision={"work": work or None, "earlier": earlier, **({"machines": machines} if machines else {}),
                  "options": [{"id": f"o{n}", "label": label, "action": {"type": "owner_says", "text": words}}
                              for n, (label, words, _) in enumerate(options, 1)]},
        details={"asked": question})


def _machines_asked_about(config: Any, named: Any) -> dict[str, bool]:
    """The machines a question depends on, named directly or through their Bots, with their state
    when it was asked; conversation.withdraw_outdated closes the card once one is switched."""
    if not isinstance(named, list):
        return {}
    names = {str(n).strip().lower() for n in named if str(n).strip()}
    for bot_id, bot in config.operators.items():
        if bot.machine and names & {bot_id.lower(), bot.display_name.lower()}:
            names.add(bot.machine.lower())
    return {name: machine.enabled for name, machine in config.machines.items() if name.lower() in names}


def carry_out(coordinator: "Coordinator", project: str | None, action: dict[str, Any]) -> None:
    config_watch.refresh(coordinator)   # act on the settings as they are in the file now
    kind = action.get("type")
    if kind == "prepare_branch":
        created = loop_git.copy_branch(coordinator.config, project, action["from"], action["branch"])
        say(coordinator, project, "chief",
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
        say(coordinator, project, "chief",
             f"**{branch}** is trusted from its current commit. Every merge after it will be reviewed.")
    elif kind == "enrol_branch":
        _enrol(coordinator, project, action)
    elif kind == "owner_says":
        # the owner chose this answer on a question card: it is their message to the Chief
        from .chief_front import submit
        submit(coordinator, project, str(action["text"]))
    elif kind == "answer_fixer":
        # the owner's answer to a fixer's question: the waiting run continues with it
        run = loop_questions.owner_answer(coordinator, int(action["run_id"]), str(action["answer"]),
                                          by=action.get("by", qa_ledger.OWNER))
        if action.get("relayed"):
            return   # written in the chat: the Chief is already replying to it
        say(coordinator, project, "chief",
             f"Thank you. **{run['subject']}** continues with your answer on its next fix.")
        # the answer may ask for more than the fixer can do (a role, a model): the Chief reads it too
        from .chief_front import respond
        threading.Thread(target=respond, daemon=True, kwargs={"source": "answer"}, args=(
            coordinator, project,
            f"On **{run['subject']}** the owner answered the fixer's question: {action['answer']}")).start()
    elif kind == "answer_decision":
        # the owner's choice on a loop decision card: the lane ends, or the decision runs again with it
        run = loop_questions.decision_answer(coordinator, int(action["run_id"]), str(action["answer"]),
                                             waive=[str(i) for i in action.get("waive") or []],
                                             end=bool(action.get("end")), report=action.get("report"),
                                             by=action.get("by", qa_ledger.OWNER))
        texts = loop_adapters.settings()["case_file"]
        if action.get("by") == qa_ledger.CHIEF:
            return   # its decision is quoted in the chat already
        say(coordinator, project, "chief",
            texts["answered_end" if action.get("end") else "answered_again"].strip().format(branch=run["subject"]))
    elif kind == "merge_side":
        say(coordinator, project, "chief",
            merge_owner.choose(coordinator, int(action["run_id"]), str(action["file"]), str(action["side"])))
    elif kind == "merge_side_all":
        say(coordinator, project, "chief",
            merge_owner.choose_all(coordinator, int(action["run_id"]), str(action["side"])))
    elif kind == "merge_accept":
        say(coordinator, project, "chief", merge_owner.accept(coordinator, int(action["run_id"])))
    elif kind == "merge_owner_documents_allow":
        say(coordinator, project, "chief", merge_owner.allow_owner_documents(coordinator, int(action["run_id"])))
    elif kind == "merge_owner_documents_undo":
        say(coordinator, project, "chief", merge_owner.undo_owner_documents(coordinator, int(action["run_id"])))
    elif kind == "merge_reconcile":
        say(coordinator, project, "chief", merge_owner.reconcile(coordinator, int(action["run_id"]),
                                                                  str(action.get("guidance") or "")))
    elif kind == "merge_change":
        say(coordinator, project, "chief", merge_owner.change_pending(coordinator, int(action["run_id"])))
    elif kind == "branch_change":
        say(coordinator, project, "chief",
            merge_owner.request_change(coordinator, int(action["run_id"]), str(action["change"])))
    elif kind == "continue_change":   # a stopped lane's card: go on as its fixer recommends
        _continue_change(coordinator, project, action)
    elif kind == "retry_lane":
        _retry_lane(coordinator, project, action)
    elif kind in ("lane_to_end", "remove_lane"):   # remove_lane: a card posted before 22 Dec 2026
        _lane_to_end(coordinator, project, action)
    elif kind == "retry_held":
        released = scenario_runs.clear_holds(coordinator, project, action.get("branch") or None)
        # the limit has ended for every harness, so queued lane changes stopped by it start too
        lifted = [] if action.get("branch") else harness_limits.clear(coordinator.config)
        text = ("Released " + ", ".join(f"**{b}**" for b in released) + "; each starts at its next turn."
                if released else "No branch was held any more.")
        if lifted:
            text += " The provider limit is lifted for every fixer; queued lanes start in turn."
        say(coordinator, project, "chief", text)
    elif kind == "archive_chat":
        from .chief_front import _prompts   # data/chief_prompts.toml [archive]

        before = f"{action['before']}T00:00:00+00:00" if action.get("before") else None
        with coordinator._lock:
            count = conversation.archive(coordinator.db, project, before)
            coordinator.db.commit()
        say(coordinator, project, "chief", _prompts()["archive"]["done"].format(count=count))
    elif kind == "drain_service":
        from .chief_front import _prompts   # data/chief_prompts.toml [service]

        service_state.apply(coordinator, "drain", str(action["mode"]), by="owner")
        say(coordinator, project, "chief", _prompts()["service"][f"done_{action['mode']}"])
    elif kind == "set_bot_roles":
        _save_bot_roles(coordinator, action["bot"], list(action["roles"]))
        bot = coordinator.config.operators[action["bot"]]
        labels = ", ".join(coordinator.config.roles[r].label for r in bot.roles if r in coordinator.config.roles)
        say(coordinator, project, "chief",
             f"Done. **{team_names.bot_token(action['bot'])}** now has the roles {labels}.")
    elif kind == "set_bot_model":
        _save_bot_model(coordinator, action["bot"], action.get("model", ""), action.get("effort", ""),
                        action.get("harness", ""))
        bot = coordinator.config.operators[action["bot"]]
        harness = coordinator.config.operator_harness(bot)
        model, effort = coordinator.config.model_for(bot, harness)
        say(coordinator, project, "chief",
             f"Done. **{team_names.bot_token(action['bot'])}** uses {harness} with "
             f"{model or 'its default model'}"
             f"{' at ' + effort + ' effort' if effort else ''} from its next task.")
    elif kind == "start_change":
        started = change_requests.start(coordinator, project, action["change"], branch=action.get("branch"),
                                        routine=action.get("routine"))
        say(coordinator, project, "chief",
            f"{started['bot']} is making the change on **{started['branch']}** (from {started['source']})."
            + (f" Once pushed it goes into the {started['routine'].replace('_', ' ')}." if started["routine"] else ""))
    elif kind == "start_queue":
        queued = change_requests.queue(coordinator, project, action["items"], routine=action.get("routine"))
        say(coordinator, project, "chief",
            f"Queued {len(queued['queued'])} changes for the {queued['routine'].replace('_', ' ')}"
            + (f"; {len(queued['attached'])} already started keep their place in their track" if queued["attached"] else "")
            + f". They start in turn, at most {queued['cap']} at once, while the routine is switched on.")
    elif kind == "save_settings":
        saved = settings_change.save(coordinator, action["changes"])
        say(coordinator, project, "chief",
            "Saved. Work assigned from now on uses the new settings; work already running keeps "
            "what it started with.\n" + "\n".join(settings_change.card_lines(saved["changes"])))
    elif kind == "save_routine":
        name = action["name"]
        routine_design.save(coordinator, name, action["routine"])
        on = action.get("switch_on") is True
        if on:
            with coordinator._lock:
                routines.switch(coordinator, name, True)
                coordinator.db.commit()
        say(coordinator, project, "chief",
             f"Saved the **{name.replace('_', ' ')}** routine. "
             + ("It is switched on; add a branch to start it." if on else
                "It is switched off; tell me when to switch it on."))
    elif kind == "change_routine":
        say(coordinator, project, "chief",
             f"What should change in the **{action['name'].replace('_', ' ')}** routine?")
    elif kind == "switch_routine":
        name, on = action["routine"], action.get("on") is True
        with coordinator._lock:
            routines.switch(coordinator, name, on)
            coordinator.db.commit()
        words = name.replace("_", " ")
        say(coordinator, project, "chief",
             f"The {words} is on. Queued branches will start at their turn." if on else
             f"The {words} is paused. Work in progress finishes its current step; nothing new starts.")
