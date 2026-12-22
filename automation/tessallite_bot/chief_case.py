"""The Chief of Staff's case file for one loop decision (owner, 21 Nov 2026, Q3 and Q4).

A decision used to see one review report and the severity rules.  The case file adds what a
person deciding the step would look at: every review of the branch and whether its findings
shrink or repeat, the earlier decisions and their notes to the fixers, the fixers' questions
and the answers they got, the owner's answers for this branch and the latest ones elsewhere in
the project, the owner's latest messages, and the findings already set aside or waived.

Read only, from records the loop already keeps (``loop_history.branch_history``, events, the
conversation).  Wording and sizes: ``[case_file]`` in data/loop_prompts.toml.
"""
from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

from . import loop_history
from .loop_adapters import ALL_SEVERITIES, settings

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["case_file", "recurring"]

WORD = re.compile(r"[a-z0-9]{4,}")


def _texts() -> dict[str, Any]:
    return settings()["case_file"]


def _file(where: str) -> str:
    return where.split(":", 1)[0].strip().lower()


def _same(a: dict[str, str], b: dict[str, str]) -> bool:
    """One finding seen again: the same id in the same file, or most of the same title words."""
    if a["id"].upper() == b["id"].upper() and _file(a["where"]) == _file(b["where"]):
        return True
    wa, wb = set(WORD.findall(a["title"].lower())), set(WORD.findall(b["title"].lower()))
    return bool(wa and wb) and len(wa & wb) / min(len(wa), len(wb)) >= 0.6


def _reviews(history: dict[str, Any]) -> list[dict[str, Any]]:
    return [e for e in history["entries"] if e["kind"] == "step" and e["outcome"] == "reported"]


def recurring(history: dict[str, Any]) -> list[dict[str, Any]]:
    """The newest review's findings with the number of reviews in a row they appear in (2 or more)
    and ``since``, the report of the first review of that run."""
    reviews = _reviews(history)
    if not reviews:
        return []
    found = []
    for finding in reviews[-1].get("findings") or []:
        seen, since = 1, reviews[-1].get("report")
        for earlier in reversed(reviews[:-1]):
            if not any(_same(finding, other) for other in earlier.get("findings") or []):
                break
            seen, since = seen + 1, earlier.get("report")
        if seen > 1:
            found.append({**finding, "seen": seen, "since": since})
    return found


def _counts(counts: dict[str, Any]) -> str:
    return ", ".join(f"{s} {int((counts or {}).get(s, 0) or 0)}" for s in ALL_SEVERITIES)


def _clip(text: Any, size: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= size else text[: size - 3] + "..."


def _owner_elsewhere(coordinator: "Coordinator", project: str, branch: str, limit: int) -> list[str]:
    with coordinator._lock:
        rows = coordinator.db.execute(
            "SELECT utc, branch, detail_json FROM events WHERE repository = ? AND branch != ? "
            "AND kind IN ('fixer_answered', 'owner_case_answer') ORDER BY id DESC LIMIT 50",
            (project, branch)).fetchall()
    out = []
    for utc, other, raw in rows:
        detail = json.loads(raw or "{}")
        if detail.get("by") == "owner":
            out.append(f"{utc[:16]} {other}: {_clip(detail.get('answer'), 300)}")
        if len(out) >= limit:
            break
    return out


def _owner_messages(coordinator: "Coordinator", project: str, limit: int) -> list[str]:
    with coordinator._lock:
        rows = coordinator.db.execute(
            "SELECT utc, text FROM conversation_entries WHERE project = ? AND kind = 'owner' "
            "ORDER BY id DESC LIMIT ?", (project, limit)).fetchall()
    return [f"{utc[:16]}: {_clip(text, 400)}" for utc, text in reversed(rows)]


def case_file(coordinator: "Coordinator", task: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    """The case file text for the decision prompt, and the recurring findings (for the backstop)."""
    t = _texts()
    size = int(t.get("line_chars", 400))
    history = loop_history.branch_history(coordinator, task["project"], task["scenario"], task["branch"])
    lines: list[str] = []
    reviews = _reviews(history)
    lines.append(t["reviews"].strip())
    lines += [f"- Review {n} ({e['utc'][:16]}): {_counts(e['evidence'].get('counts'))}"
              for n, e in enumerate(reviews[-int(t.get("max_reviews", 8)):], 1)] or [f"- {t['none']}"]
    again = recurring(history)
    lines.append(t["recurring"].strip())
    lines += [f"- {f['id']} [{f['severity']}] {_clip(f['title'], size)} ({f['where']}): in the last {f['seen']} reviews"
              for f in again] or [f"- {t['none']}"]
    decisions = [e for e in history["entries"] if e["kind"] == "step" and e.get("adapter") == "chief_of_staff"]
    lines.append(t["decisions"].strip())
    lines += [f"- {e['utc'][:16]} {e['outcome']}: {_clip(e['evidence'].get('reason'), size)}"
              + (f" Note to the fixer: {_clip(e['evidence'].get('note'), size)}" if e["evidence"].get("note") else "")
              for e in decisions[-int(t.get("max_decisions", 6)):]] or [f"- {t['none']}"]
    asked = [e for e in history["entries"] if e["kind"] in ("fixer_question", "fixer_answered", "owner_case_answer")]
    lines.append(t["questions"].strip())
    lines += [f"- {e['utc'][:16]} " + (
        f"fixer asked: {_clip(e['detail'].get('question'), size)}; Chief answered: {_clip(e['detail'].get('answer'), size)}"
        if e["kind"] == "fixer_question" else
        f"{e['detail'].get('by', 'chief')} answered: {_clip(e['detail'].get('answer'), size)}")
        for e in asked[-int(t.get("max_questions", 8)):]] or [f"- {t['none']}"]
    context = task.get("context") or {}
    if context.get("out_of_scope"):
        lines.append(t["set_aside"].strip())
        lines += [f"- {_clip(k, 120)}: {_clip(v, size)}" for k, v in sorted(context["out_of_scope"].items())]
    waived = context.get("owner_waived") or {}
    if waived.get("ids"):
        lines.append(t["waived"].strip())
        lines.append(f"- {', '.join(waived['ids'])}: {_clip(waived.get('reason'), size)}")
    answered = context.get("owner_answer") or {}
    if answered.get("answer"):
        lines.append(t["owner_answer"].strip().format(by=answered.get("by") or "the owner"))
        lines.append(f"- {_clip(answered['answer'], 2000)}")
    lines.append(t["owner_elsewhere"].strip())
    lines += [f"- {x}" for x in _owner_elsewhere(coordinator, task["project"], task["branch"],
                                                  int(t.get("max_owner_answers", 5)))] or [f"- {t['none']}"]
    lines.append(t["owner_messages"].strip())
    lines += [f"- {x}" for x in _owner_messages(coordinator, task["project"],
                                                 int(t.get("max_owner_messages", 5)))] or [f"- {t['none']}"]
    return "\n".join(lines), again
