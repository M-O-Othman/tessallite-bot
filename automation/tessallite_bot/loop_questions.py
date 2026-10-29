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

from . import conversation, events, harness_limits, loop_adapters, loop_git, scenario_runs
from .models import AgentContext, ConfigError
from .planner import _extract_json

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["ask_chief", "ask_owner", "owner_answer", "asked", "waiting"]

CONFIDENT = "high"
NO_CHANGE = "none"


def ask_chief(coordinator: "Coordinator", task: dict[str, Any], bot_name: str, question: str) -> dict[str, Any]:
    """The Chief of Staff's verdict: answer, confidence, change, options, reason, needs_owner."""
    config = coordinator.config
    repo = loop_git.local_checkout(config, task["project"])
    report = (loop_adapters._report_text(task["context"]) if task["context"].get("report_path")
              else "(no saved report)")
    prompt = loop_adapters._render(
        "fixer_question", bot=bot_name, branch=task["branch"], repository=task["project"],
        question=question, report=report,
        project_rules=config.repository(task["project"]).instructions.strip() or "None.",
        governing_files=", ".join(config.worker.governing_files) or "the repository's governing files",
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
    verdict = {
        "answer": str(raw.get("answer") or "").strip()[:3000],
        "confidence": str(raw.get("confidence") or "").lower(),
        "change": str(raw.get("change") or "").lower(),
        "options": [str(o).strip()[:400] for o in (raw.get("options") or []) if str(o).strip()][:4],
        "reason": str(raw.get("reason") or "").strip()[:1500],
        "record": str(folder / "verdict.json"),
    }
    # the rule, enforced here and not left to the model: anything less than a confident answer
    # that changes nothing goes to the owner
    verdict["needs_owner"] = not (verdict["answer"] and verdict["confidence"] == CONFIDENT
                                  and verdict["change"] == NO_CHANGE)
    (folder / "verdict.json").write_text(json.dumps({"raw": raw, **verdict}, indent=2), encoding="utf-8")
    return verdict


def asked(question: str) -> str:
    """The question without the STEP lines the fixer reports its work in: they come last in its
    message and pushed the question itself off the card (29 Oct)."""
    lines = [line for line in question.splitlines() if not loop_adapters.STEP_LINE.match(line)]
    return "\n".join(lines).strip()


def waiting(coordinator: "Coordinator", project: str | None) -> list[dict[str, Any]]:
    """Fixers' questions waiting for the owner (facts for the Chief of Staff)."""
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
    return found


def ask_owner(coordinator: "Coordinator", task: dict[str, Any], bot_name: str,
              question: str, verdict: dict[str, Any]) -> None:
    """A decision card: the Chief's options as buttons; the run waits for the choice."""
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
        conversation.append(coordinator.db, task["project"], "decision", text, decision={"options": [
            {"id": f"a{i}", "label": option[:200],
             "action": {"type": "answer_fixer", "run_id": task["run_id"], "answer": option}}
            for i, option in enumerate(options, 1)
        ]})
        coordinator.db.commit()


def owner_answer(coordinator: "Coordinator", run_id: int, answer: str) -> dict[str, Any]:
    """The owner chose an answer: the waiting run is queued again with it."""
    run = scenario_runs.get(coordinator, run_id)
    asked = (run["context"].get("fixer_question") or {}).get("question", "")
    queued = scenario_runs.requeue(coordinator, run_id, {
        "fixer_answer": {"question": asked, "answer": answer, "by": "the owner"}})
    with coordinator._lock:
        events.record(coordinator.db, "fixer_answered", repository=run["project"], branch=run["subject"],
                      scenario=run["scenario"], run_id=run_id, answer=answer, by="owner")
        coordinator.db.commit()
    return queued
