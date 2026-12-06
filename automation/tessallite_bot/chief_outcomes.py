"""What a Chief of Staff decision may do beyond choosing a step outcome (owner, 21 Nov 2026, Q3/Q4).

- ``note``: a note to the next fixer on which findings matter and why.
- ``set_aside``: MEDIUM or LOW findings outside the lane leave the counts and join the run's
  ``out_of_scope`` record, the one fixers already fill, so the next review does not report them
  again (they stay registered in the Hub).  A CRITICAL or HIGH finding is never set aside by the Chief; only the owner
  waives one, from a card.
- ``ask_owner`` / ``stop``: the step pauses at its pausing outcome (the one leading to
  ``$pause``) and the owner gets the Chief's card; the choice goes back to the same decision.
- Backstop: a CRITICAL or HIGH finding seen in ``backstop_reviews`` reviews in a row, with a
  plain fix decision and no new note, becomes a question to the owner.

One owner question per review: after the owner answered for a report, the decision follows the
answer.  Wording and limits: ``[case_file]`` in data/loop_prompts.toml.
"""
from __future__ import annotations

from typing import Any, Callable

from .loop_adapters import settings

__all__ = ["pausing", "adjust", "owner_route", "backstop", "owner_routes", "limits", "flowchart_texts",
           "OWNER_KINDS"]

OWNER_KINDS = ("ask_owner", "stop")
BLOCKING = ("CRITICAL", "HIGH")


def pausing(outcomes: dict[str, str]) -> str | None:
    """The step's outcome that pauses the run for the owner, or None when it has none."""
    return next((o for o, target in (outcomes or {}).items() if target == "$pause"), None)


def _ids(raw: Any) -> list[str]:
    return [str(i).strip().upper() for i in (raw or []) if str(i).strip()][:20]


def adjust(task: dict[str, Any], answer: dict[str, Any], findings: list[dict[str, str]],
           report: str | None, counts: dict[str, int]) -> tuple[dict[str, int], dict[str, Any], list[str]]:
    """Counts after the findings set aside (MEDIUM/LOW, by the Chief) and waived (by the owner)
    for this report; the context to keep; and what software refused."""
    severity = {f["id"].upper(): f["severity"] for f in findings}
    titles = {f["id"].upper(): f for f in findings}
    counts, keep, refused = dict(counts), {}, []
    raw = answer.get("set_aside") if isinstance(answer.get("set_aside"), dict) else {}
    asked = [i for i in _ids(raw.get("ids")) if i in severity]
    blocked = [i for i in asked if severity[i] in BLOCKING]
    aside = [i for i in asked if i not in blocked]
    if blocked:
        refused.append(f"{', '.join(blocked)} not set aside: only the owner waives a CRITICAL or HIGH finding")
    if aside:
        why = str(raw.get("reason") or "").strip()[:300]
        kept = dict((task.get("context") or {}).get("out_of_scope") or {})
        for i in aside:
            kept[titles[i]["title"][:80]] = f"set aside by the Chief of Staff: {why} ({titles[i]['where']})"
        keep["out_of_scope"] = kept
        keep["set_aside_ids"] = aside
    waived = (task.get("context") or {}).get("owner_waived") or {}
    gone = aside + ([i for i in _ids(waived.get("ids")) if i in severity] if waived.get("report") == report else [])
    for i in dict.fromkeys(gone):
        counts[severity[i]] = max(0, int(counts.get(severity[i], 0)) - 1)
    return counts, keep, refused


def _options(raw: dict[str, Any], severity: dict[str, str]) -> list[dict[str, Any]]:
    out = []
    for o in [o for o in (raw.get("options") or []) if isinstance(o, dict)][:4]:
        label, text = str(o.get("label") or "").strip()[:120], str(o.get("answer") or "").strip()[:3000]
        if label and text:
            out.append({"label": label, "impact": str(o.get("impact") or "").strip()[:600], "answer": text,
                        "waive": [i for i in _ids(o.get("waive")) if i in severity], "end": bool(o.get("end"))})
    return out


def _fallback_card(why: str, ids: list[str]) -> dict[str, Any]:
    t = settings()["case_file"]
    options = [{"label": t["again_label"], "impact": t["again_impact"], "answer": t["again_answer"],
                "waive": [], "end": False}]
    if ids:
        options.append({"label": t["waive_label"], "impact": t["waive_impact"].format(ids=", ".join(ids)),
                        "answer": t["waive_answer"].format(ids=", ".join(ids)), "waive": ids, "end": False})
    options.append({"label": t["end_label"], "impact": t["end_impact"], "answer": t["end_answer"],
                    "waive": [], "end": True})
    return {"question": t["fallback_question"], "what": why[:1200], "details": t["fallback_details"],
            "recommended": t["fallback_recommended"], "options": options}


def owner_route(task: dict[str, Any], answer: dict[str, Any], findings: list[dict[str, str]],
                report: str | None, reason: str) -> dict[str, Any] | None:
    """The card when the Chief asks the owner or stops the lane, or None (not asked, not
    possible at this step, or the owner already answered for this report)."""
    from .loop_questions import owner_card_from   # loop_questions imports loop_adapters too

    kind = str(answer.get("outcome") or "")
    pause = pausing(task.get("outcomes") or {})
    # choosing the pausing outcome itself waits for the owner too, so it needs a card as well
    # (3 Dec 2026: X19 waited on "unclear" with nothing for the owner to answer)
    if not pause or (kind not in OWNER_KINDS and kind != pause):
        return None
    if ((task.get("context") or {}).get("owner_answer") or {}).get("report") == report:
        return None
    severity = {f["id"].upper(): f["severity"] for f in findings}
    raw = answer.get("owner") if isinstance(answer.get("owner"), dict) else {}
    card, options = owner_card_from(raw), _options(raw, severity)
    if not card or len(options) < 2:
        blocking = [i for i, s in severity.items() if s in BLOCKING]
        return {**_fallback_card(reason, blocking), "kind": kind}
    if kind == "stop" and not any(o["end"] for o in options):
        t = settings()["case_file"]
        options.append({"label": t["end_label"], "impact": t["end_impact"], "answer": t["end_answer"],
                        "waive": [], "end": True})
    return {**card, "options": options, "kind": kind}


def stuck(again: list[dict[str, Any]], grown: Callable[[dict[str, Any]], int]) -> list[dict[str, Any]]:
    """The blocking findings a fixer can no longer be sent back for: seen in ``backstop_reviews``
    reviews in a row, or in two while the fixes since they first appeared added more than
    ``backstop_growth_lines`` lines (owner, 6 Dec 2026: X19 went 15 rounds on one finding met
    by a new special case each round, its shared module growing from 755 to 2,276 lines).
    Each carries ``grew`` (lines added since it first appeared, 0 when not measured) and
    ``by_growth`` (stuck by growth rather than by the count)."""
    t = settings()["case_file"]
    limit, growth = int(t.get("backstop_reviews", 3)), int(t.get("backstop_growth_lines", 0))
    out = []
    for f in again:
        if f["severity"] not in BLOCKING:
            continue
        grew = grown(f) if growth else 0
        by_growth = bool(growth and grew > growth)
        if f["seen"] >= limit or by_growth:
            out.append({**f, "grew": grew, "by_growth": by_growth})
    return out


def backstop(task: dict[str, Any], chosen: str, fallback: str, stuck_findings: list[dict[str, Any]],
             note: str, report: str | None) -> dict[str, Any] | None:
    """A fallback (fix) decision on findings ``stuck`` found: the owner's card instead; None
    otherwise.  A new note to the fixer buys one more round, once: only while every stuck finding
    was seen exactly ``backstop_reviews`` times and none is stuck by growth (6 Dec 2026: the Chief
    wrote a new note every round, as its rules ask, and the backstop never fired on X19)."""
    context = task.get("context") or {}
    t = settings()["case_file"]
    limit = int(t.get("backstop_reviews", 3))
    if (chosen != fallback or not stuck_findings or not pausing(task.get("outcomes") or {})
            or (context.get("owner_answer") or {}).get("report") == report):
        return None
    redirected = note and note != str(context.get("chief_note") or "")
    if redirected and all(f["seen"] == limit and not f.get("by_growth") for f in stuck_findings):
        return None
    why = t["backstop_what"].format(findings="; ".join(_stuck_line(f) for f in stuck_findings))
    return {**_fallback_card(why, [f["id"].upper() for f in stuck_findings]), "kind": "backstop"}


def _stuck_line(f: dict[str, Any]) -> str:
    t = settings()["case_file"]
    line = t["stuck_line"].format(id=f["id"], severity=f["severity"], title=f["title"], seen=f["seen"])
    return line + (t["stuck_grew"].format(lines=f["grew"]) if f.get("by_growth") else "")


def must_ask(stuck_findings: list[dict[str, Any]]) -> str:
    """The decision prompt's instruction when findings are stuck: ask the owner, not another fix."""
    if not stuck_findings:
        return ""
    return settings()["case_file"]["must_ask"].strip().format(
        findings="\n".join(f"- {_stuck_line(f)}" for f in stuck_findings))


def owner_routes(scenario: Any, adapter_of: Any) -> dict[str, str]:
    """For the flowchart: each step that can bring the owner in, with its arrow label (Q5)."""
    arrows = settings()["flowchart"]["arrows"]
    routes = {}
    for event, step in scenario.steps.items():
        adapter = adapter_of(step.tool)
        if adapter == "chief_of_staff" and not pausing(dict(step.outcomes)):
            continue
        if arrows.get(adapter):
            routes[event] = arrows[adapter]
    return routes


def limits() -> list[dict[str, Any]]:
    """For the flowchart's Limits panel: each limit in force with its plain label."""
    cfg, out = settings(), []
    for item in cfg["flowchart"]["limits"]:
        section, _, key = item["key"].rpartition(".")
        value = (cfg.get(section) or {}).get(key) if section else cfg.get(key)
        if value is not None:
            out.append({"label": item["label"], "value": value, "unit": item.get("unit", "")})
    return out


def flowchart_texts() -> dict[str, Any]:
    texts = settings()["flowchart"]
    return {"owner_box": texts["owner_box"], "owner_task": texts["owner_task"],
            "when_asked": list(texts["when_asked"])}
