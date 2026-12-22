"""A fixer's question: the Chief of Staff answers it, or asks the owner.

A fixer that finishes without pushing its fix (it stopped for a scope or rule question, for
example) is not a failed attempt.  The Chief of Staff reads the project's constitution and
architecture in the checkout and answers; the answer and the fixer's saved work go to the next
attempt.  When the Chief cannot answer with high confidence, or the answer would change the
product, the architecture or the ways of work, the owner chooses on a decision card and the run
waits for that choice.  Prompts and limits: data/loop_prompts.toml.
"""
from __future__ import annotations

import json
import uuid
from typing import TYPE_CHECKING, Any

from . import conversation, events, harness_limits, loop_adapters, loop_git, loop_parking, qa_ledger, scenario_runs, task_ledger
from .models import AgentContext, ConfigError
from .planner import _extract_json

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["ask_chief", "ask_owner", "owner_answer", "asked", "waiting", "plain_card", "render_card",
           "ask_decision", "decision_answer", "DECIDER"]

DECIDER = {qa_ledger.OWNER: "the owner",
           qa_ledger.CHIEF: "the Chief of Staff, from the recorded rules (not the owner)"}

CONFIDENT = "high"
NO_CHANGE = "none"


def ask_chief(coordinator: "Coordinator", task: dict[str, Any], bot_name: str, question: str,
              attempt: int = 1) -> dict[str, Any]:
    """The Chief of Staff's verdict: answer, confidence, change, options, reason, needs_owner.
    ``attempt`` is the number of this question in the current pass through the step: every
    question means the fixer's attempt ended without a push, so a second one under the same
    answer shows that answer is not working (prompts.fixer_question)."""
    config = coordinator.config
    repo = loop_git.rules_checkout(config, task["project"], task.get("scenario"))
    report = (loop_adapters._report_text(task["context"]) if task["context"].get("report_path")
              else "(no saved report)")
    prompt = loop_adapters._render(
        "fixer_question", bot=bot_name, branch=task["branch"], repository=task["project"],
        question=question, report=report, attempt=attempt, goal=loop_adapters._goal(coordinator, task),
        card_rules=loop_adapters.settings()["prompts"]["card_rules"].strip(),
        project_rules=loop_adapters.project_rules(config, task["project"]),
        earlier=loop_adapters.earlier_answers(coordinator, task["project"]),
        governing_files=loop_adapters.governing_files(config),
        governing=loop_adapters.governing(config),
        owner_decisions=loop_adapters.owner_decisions(coordinator, task["project"]),
    )
    folder = config.paths.local_work_dir / "fixer-questions" / uuid.uuid4().hex
    folder.mkdir(parents=True, mode=0o700)
    (folder / "prompt.txt").write_text(prompt, encoding="utf-8")
    _, run = harness_limits.run_chief(config, lambda agent: AgentContext(
        repo=repo, mode="read", plan_id="fixer-question", job_id=task["branch"],
        prompt_file=str(folder / "prompt.txt"), message_file=str(folder / "message.txt"),
        log_file=str(folder / "agent.log"), plan_file=str(folder / "prompt.txt"),
        sandbox=agent.sandbox_by_mode.get("read", ""),
    ), cwd=repo)
    if run.exit_code != 0 or run.timed_out:
        raise ConfigError(f"the Chief of Staff could not answer (exit {run.exit_code})")
    try:
        raw = _extract_json(run.message)
    except (ValueError, json.JSONDecodeError):
        raise ConfigError("the Chief of Staff did not answer with a JSON object") from None
    understood = raw.get("understood") if isinstance(raw.get("understood"), dict) else {}
    verdict = {
        "understood": {"asks": str(understood.get("asks") or "").strip()[:1500],
                       "facts": str(understood.get("facts") or "").strip()[:1500],
                       "clear": understood.get("clear") is True},
        "answer": str(raw.get("answer") or "").strip()[:3000],
        "confidence": str(raw.get("confidence") or "").lower(),
        "change": str(raw.get("change") or "").lower(),
        "options": [str(o).strip()[:400] for o in (raw.get("options") or []) if str(o).strip()][:4],
        "reason": str(raw.get("reason") or "").strip()[:1500],
        "record": str(folder / "verdict.json"),
        "card": owner_card_from(raw.get("card")),
    }
    if verdict["card"]:   # the card's choices are the owner's options, each with its instruction
        verdict["options"] = [o["answer"] for o in verdict["card"]["options"]]
    # the rule, enforced here and not left to the model: anything less than a confident answer
    # that changes nothing goes to the owner
    verdict["needs_owner"] = not (verdict["answer"] and verdict["confidence"] == CONFIDENT
                                  and verdict["change"] == NO_CHANGE)
    reading = verdict["understood"]
    if verdict["needs_owner"] and not (reading["clear"] and reading["asks"] and reading["facts"]):
        # never a question the Chief cannot explain (owner, 5 Dec 2026): the fixer restates it
        texts = loop_adapters.settings()["prompts"]
        asks = texts["fixer_question_unclear_reading"].format(asks=reading["asks"]) if reading["asks"] else ""
        verdict.update(needs_owner=False, unclear=True, confidence=CONFIDENT, change=NO_CHANGE,
                       answer=texts["fixer_question_unclear"].strip().format(asks=asks).strip())
    (folder / "verdict.json").write_text(json.dumps({"raw": raw, **verdict}, indent=2), encoding="utf-8")
    return verdict


def asked(question: str) -> str:
    """The question without the STEP lines the fixer reports its work in: they come last in its
    message and pushed the question itself off the card (29 Oct)."""
    lines = [line for line in question.splitlines() if not loop_adapters.STEP_LINE.match(line)]
    return "\n".join(lines).strip()


def waiting(coordinator: "Coordinator", project: str | None) -> list[dict[str, Any]]:
    """Fixers' questions waiting for the owner (facts for the Chief of Staff), parked ones too."""
    chars = int(loop_adapters.settings()["owner_question_chars"])
    with coordinator._lock:
        rows = coordinator.db.execute(
            "SELECT id FROM scenario_runs WHERE state = 'PAUSED' "
            "AND json_extract(context_json, '$.fixer_question') IS NOT NULL"
            + (" AND project = ?" if project else ""), (project,) if project else ()).fetchall()
    found = []
    for row in rows:
        run = scenario_runs.get(coordinator, row["id"])
        held = run["context"]["fixer_question"]
        chief = held.get("chief") or {}
        found.append({"run_id": run["id"], "branch": run["subject"],
                      "question": asked(str(held.get("question") or ""))[-chars:],
                      "options": chief.get("options", []), "why_the_owner": chief.get("reason", "")[:400]})
    for scenario in coordinator.config.scenarios.values():
        for name in ([project] if project else list(scenario.projects)):
            if not scenario.integration_branch or name not in scenario.projects:
                continue
            for entry in loop_parking.waiting(coordinator, scenario.name, name):
                run = scenario_runs.get(coordinator, entry["run_id"])
                held = run["context"].get("fixer_question") or {}
                found.append({"run_id": entry["run_id"], "branch": entry["branch"], "parked": entry["records"],
                              "question": asked(str(held.get("question") or ""))[-chars:],
                              "options": entry["options"], "why_the_owner": entry["why"]})
    return found


CARD_FIELDS = ("question", "what", "details", "recommended")
DETAILS_CHARS = 4000   # "details" quotes the change decided on (owner, 5 Dec 2026)


# the card actions that answer a paused lane's question; the owner's own words take the place of
# the option's fixed answer
LANE_ANSWERS = ("answer_decision", "answer_fixer")


def lane_action(card: dict[str, Any] | None) -> dict[str, Any] | None:
    """The action that answers the lane behind a decision card (``answer_decision`` for an owner
    case, ``answer_fixer`` for a fixer's question), with its run id; None for any other card."""
    for option in ((card or {}).get("decision") or {}).get("options", []):
        action = option.get("action") or {}
        if action.get("type") in LANE_ANSWERS and action.get("run_id"):
            return dict(action)
    return None


def lane_cards(coordinator: "Coordinator", project: str | None, limit: int = 300) -> list[dict[str, Any]]:
    """Open cards whose answer goes to a waiting lane: {card_id, branch, run_id, kind, question}.
    A branch can have more than one (24 Nov 2026: integration-work had a parked fixer question
    and an owner decision at once, and an answer named by branch went to the wrong one)."""
    with coordinator._lock:
        rows = coordinator.db.execute(
            "SELECT id FROM conversation_entries WHERE kind = 'decision' "
            + ("AND project = ? " if project else "") + "ORDER BY id DESC LIMIT ?",
            ((project, limit) if project else (limit,))).fetchall()
        cards = [conversation.get(coordinator.db, row["id"]) for row in rows]
    found = []
    for card in cards:
        action = lane_action(card)
        if action is None or (card["decision"] or {}).get("resolved"):
            continue
        run_id = int(action["run_id"])
        try:
            run = scenario_runs.get(coordinator, run_id)
        except ConfigError:   # the run was removed: its card answers nothing
            continue
        found.append({"card_id": card["id"], "branch": run["subject"], "run_id": run_id,
                      "kind": "owner decision" if action["type"] == "answer_decision" else "fixer question",
                      "question": card["text"].split("\n", 1)[0][:300]})
    return found


def owner_card_from(raw: Any) -> dict[str, Any] | None:
    """The Chief's plain card for the owner, or None when it is incomplete (then the old card)."""
    if not isinstance(raw, dict):
        return None
    card = {k: str(raw.get(k) or "").strip()[:DETAILS_CHARS if k == "details" else 1200] for k in CARD_FIELDS}
    options = [{"label": str(o.get("label") or "").strip()[:120],
                "impact": str(o.get("impact") or "").strip()[:600],
                "answer": str(o.get("answer") or "").strip()[:3000]}
               for o in (raw.get("options") or []) if isinstance(o, dict)][:4]
    options = [o for o in options if o["label"] and o["answer"]]
    if not all(card.values()) or len(options) < 2:
        return None
    return {**card, "options": options, "earlier": earlier_numbers(raw.get("earlier"))}


def earlier_numbers(raw: Any) -> list[int]:
    """The question ledger numbers a card builds on ("#42" or 42), at most eight."""
    found = []
    for item in raw if isinstance(raw, list) else []:
        text = str(item).strip().lstrip("#")
        if text.isdigit() and int(text) not in found:
            found.append(int(text))
    return found[:8]


def render_card(branch: str, card: dict[str, Any]) -> str:
    """The owner's decision card in plain words (data/loop_prompts.toml [owner_card]).  It stands
    on its own (owner, 24 Nov 2026): the earlier answers it builds on stay in the card's decision
    record, not in its words."""
    texts = loop_adapters.settings()["owner_card"]
    options = "\n".join(texts["option"].format(label=o["label"], impact=o["impact"]) for o in card["options"])
    return texts["text"].strip().format(branch=branch, options=options, **{k: card[k] for k in CARD_FIELDS})


def plain_card(coordinator: "Coordinator", project: str, branch: str, situation: str,
               options: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]] | None:
    """A card the software built, rewritten by the Chief as a plain stand-alone question: the
    card's text and its options with plain labels (the same ids and actions).  None when the
    Chief cannot write it; the caller then posts its own card (owner, 30 Oct)."""
    config = coordinator.config
    choices = "\n".join(f"- {o['id']}: {o['label']}" for o in options)
    with coordinator._lock:
        goal = task_ledger.goal(coordinator.db, project, branch) or loop_adapters.settings()["prompts"]["goal_unknown"]
    prompt = loop_adapters._render("owner_card_writer", branch=branch, repository=project,
                                   situation=situation[:6000], choices=choices, goal=goal.strip(),
                                   card_rules=loop_adapters.settings()["prompts"]["card_rules"].strip(),
                                   earlier=loop_adapters.earlier_answers(coordinator, project))
    try:
        repo = loop_git.rules_checkout(config, project)
        folder = config.paths.local_work_dir / "owner-cards" / uuid.uuid4().hex
        folder.mkdir(parents=True, mode=0o700)
        (folder / "prompt.txt").write_text(prompt, encoding="utf-8")
        _, run = harness_limits.run_chief(config, lambda agent: AgentContext(
            repo=repo, mode="read", plan_id="owner-card", job_id=branch,
            prompt_file=str(folder / "prompt.txt"), message_file=str(folder / "message.txt"),
            log_file=str(folder / "agent.log"), plan_file=str(folder / "prompt.txt"),
            sandbox=agent.sandbox_by_mode.get("read", ""),
        ), cwd=repo)
        if run.exit_code != 0 or run.timed_out:
            return None
        raw = _extract_json(run.message)
    except (ConfigError, OSError, ValueError, json.JSONDecodeError):
        return None
    by_id = {o["id"]: o for o in options}
    written = [o for o in (raw.get("options") or []) if isinstance(o, dict) and o.get("id") in by_id]
    card = owner_card_from({**raw, "options": [{**o, "answer": o["id"]} for o in written]})
    if not card or {o["answer"] for o in card["options"]} != set(by_id):
        return None   # every fixed choice must be on the card, none invented
    relabelled = [{**by_id[o["answer"]], "label": o["label"]} for o in card["options"]]
    return render_card(branch, card), relabelled


def ask_owner(coordinator: "Coordinator", task: dict[str, Any], bot_name: str,
              question: str, verdict: dict[str, Any]) -> None:
    """A decision card: the Chief's options as buttons; the run waits for the choice.

    With the Chief's plain card (owner, 30 Oct) the owner reads a stand-alone question with the
    so-what and the user impact; the Bot's own message stays in the branch's history."""
    card = verdict.get("card")
    if card:
        with coordinator._lock:
            conversation.append(coordinator.db, task["project"], "decision", render_card(task["branch"], card),
                                decision={"ledger": verdict.get("ledger"), "earlier": card.get("earlier") or [], "options": [
                {"id": f"a{i}", "label": o["label"],
                 "action": {"type": "answer_fixer", "run_id": task["run_id"], "answer": o["answer"]}}
                for i, o in enumerate(card["options"], 1)]})
            coordinator.db.commit()
        return
    options = verdict.get("options") or ([verdict["answer"]] if verdict.get("answer") else [])
    if not options:
        options = ["Fix only the reported findings; do not widen the scope",
                   "Widen the scope as the fixer proposes"]
    why = verdict.get("reason") or "The Chief of Staff could not settle it from the project's documents."
    if verdict.get("change") not in (None, "", NO_CHANGE):
        why += f" The answer would change the {verdict['change']}."
    shown = asked(question)[-int(loop_adapters.settings()["owner_question_chars"]):]
    text = (f"**{bot_name}** stopped on **{task['branch']}** before pushing and asks:\n\n"
            f"> {shown.replace(chr(10), chr(10) + '> ')}\n\n{why}\n\nWhich answer should it follow?")
    with coordinator._lock:
        conversation.append(coordinator.db, task["project"], "decision", text, decision={
            "ledger": verdict.get("ledger"), "options": [
            {"id": f"a{i}", "label": option[:200],
             "action": {"type": "answer_fixer", "run_id": task["run_id"], "answer": option}}
            for i, option in enumerate(options, 1)
        ]})
        coordinator.db.commit()


def owner_answer(coordinator: "Coordinator", run_id: int, answer: str, by: str = qa_ledger.OWNER) -> dict[str, Any]:
    """The owner chose an answer (or the Chief of Staff found it in the recorded rules, ``by``): the waiting run is queued again with it, or, for a parked
    question, its fix goes on (:mod:`tessallite_bot.loop_parking`)."""
    run = scenario_runs.get(coordinator, run_id)
    asked = (run["context"].get("fixer_question") or {}).get("question", "")
    if run["state"] != "PAUSED" and loop_parking.holds(coordinator, run):
        repo = loop_git.local_checkout(coordinator.config, run["project"])
        loop_git.fetch(repo)
        queued = loop_parking.answer(coordinator, run, asked, answer, loop_git.remote_sha(repo, run["subject"]))
    else:
        queued = scenario_runs.requeue(coordinator, run_id, {
            "fixer_answer": {"question": asked, "answer": answer, "by": DECIDER[by]}})
    with coordinator._lock:
        events.record(coordinator.db, "fixer_answered", repository=run["project"], branch=run["subject"],
                      scenario=run["scenario"], run_id=run_id, answer=answer, by=by)
        conversation.answer_run(coordinator.db, run_id, by, answer)   # answered in words
        coordinator.db.commit()
    return queued


def ask_decision(coordinator: "Coordinator", task: dict[str, Any], card: dict[str, Any], report: str | None) -> None:
    """The Chief of Staff's question at a loop decision (or the backstop's): the owner's choice
    goes back to the same decision step (owner, 21 Nov 2026, Q3/Q4)."""
    actions = [{"id": f"d{i}", "label": o["label"],
                "action": {"type": "answer_decision", "run_id": task["run_id"], "answer": o["answer"],
                           "waive": o.get("waive") or [], "end": bool(o.get("end")), "report": report}}
               for i, o in enumerate(card["options"], 1)]
    with coordinator._lock:
        conversation.append(coordinator.db, task["project"], "decision", render_card(task["branch"], card),
                            decision={"options": actions, "earlier": card.get("earlier") or []})
        events.record(coordinator.db, "owner_case_asked", repository=task["project"], branch=task["branch"],
                      scenario=task["scenario"], run_id=task["run_id"], event=task["event"],
                      reason=card.get("kind"), question=card.get("question", "")[:300])
        coordinator.db.commit()


def decision_answer(coordinator: "Coordinator", run_id: int, answer: str, *, waive: list[str] | None = None,
                    end: bool = False, report: str | None = None, by: str = qa_ledger.OWNER) -> dict[str, Any]:
    """The owner chose on a decision card (or the Chief of Staff answered it from the recorded
    rules, ``by``): the decision step runs again with the answer (and the findings the owner
    waived for that report), at once or, with ``end``, from the end of the queue."""
    run = scenario_runs.get(coordinator, run_id)
    facts: dict[str, Any] = {"owner_answer": {"answer": answer, "report": report, "by": DECIDER[by]}}
    if waive:
        facts["owner_waived"] = {"report": report, "ids": list(waive), "reason": answer}
    done = scenario_runs.requeue(coordinator, run_id, facts)
    if end:   # never dropped (owner, 22 Dec 2026)
        from . import change_requests   # change_requests imports this module
        change_requests.run_to_end(coordinator, run)
    with coordinator._lock:
        events.record(coordinator.db, "owner_case_answer", repository=run["project"], branch=run["subject"],
                      scenario=run["scenario"], run_id=run_id, answer=answer, waive=list(waive or []),
                      end=end, by=by)
        conversation.answer_run(coordinator.db, run_id, by, answer)
        coordinator.db.commit()
    return done
