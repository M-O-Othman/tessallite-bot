"""What happened to one branch in a routine: every step, review, retry, question and answer.

Read only, from records the loop already keeps: ``scenario_history`` (each finished step with
its evidence), the events of its runs (retries, pauses, enrolments, fixer questions and
answers) and the saved review reports (their findings).  ``review_series`` gives the finding
counts of every review of every branch, for the progress chart on the branch cards.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import team_names
from .loop_adapters import ALL_SEVERITIES

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["review_series", "branch_history"]

EVENT_KINDS = ("scenario_enqueued", "scenario_task_released", "scenario_paused", "fixer_question", "fixer_answered",
               "merge_owner_asked", "owner_case_asked", "owner_case_answer")
FINDING = re.compile(r"^\s*[-*]?\s*\[(CRITICAL|HIGH|MEDIUM|LOW)\]\s*(F\d+):\s*(.+?)\s+-\s+(.+?)(?:\.\s|$)",
                     re.IGNORECASE | re.MULTILINE)
# the evidence a step keeps that is worth showing; paths and record files stay out
SHOWN = ("plan_id", "counts", "decision", "final", "reason", "overridden", "note", "set_aside", "bot", "previous_sha",
         "pushed_sha", "merged_sha", "error", "machine")


def _counts(value: Any) -> dict[str, int]:
    value = value if isinstance(value, dict) else {}
    return {s: int(value.get(s, 0) or 0) for s in ALL_SEVERITIES}


def review_series(coordinator: "Coordinator", limit: int = 12, *, project: str | None = None
                  ) -> dict[tuple[str, str, str], list[dict[str, Any]]]:
    """Recent review counts and lifetime total, isolated by project, routine and branch."""
    series: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    scope = " AND r.project=?" if project else ""
    params = (project, limit) if project else (limit,)
    # Rank small identifiers first. Read the evidence only for points the chart displays.
    with coordinator._lock:
        rows = coordinator.db.execute(
            "WITH ranked AS (SELECT r.project,r.scenario,r.subject,h.id, "
            "ROW_NUMBER() OVER (PARTITION BY r.project,r.scenario,r.subject ORDER BY h.id DESC) AS rank, "
            "COUNT(*) OVER (PARTITION BY r.project,r.scenario,r.subject) AS total "
            "FROM scenario_history h JOIN scenario_runs r ON r.id=h.run_id WHERE h.outcome='reported'"
            + scope + ") SELECT ranked.project,ranked.scenario,ranked.subject,ranked.total,h.utc,h.evidence_json "
            "FROM ranked JOIN scenario_history h ON h.id=ranked.id WHERE ranked.rank<=? ORDER BY h.id",
            params).fetchall()
    for repo, scenario, subject, total, utc, raw in rows:
        evidence = json.loads(raw or "{}")
        series.setdefault((repo, scenario, subject), []).append(
            {"utc": utc, "counts": _counts(evidence.get("counts")), "plan_id": evidence.get("plan_id"), "total": total})
    return series


@lru_cache(maxsize=512)
def _findings(report: str) -> tuple[dict[str, str], ...]:
    """The findings of a saved review report (reports never change once saved)."""
    try:
        text = Path(report).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ()
    return tuple({"severity": m.group(1).upper(), "id": m.group(2), "where": m.group(3).strip("` "),
                  "title": m.group(4).strip()[:240]} for m in FINDING.finditer(text))


def branch_history(coordinator: "Coordinator", project: str, scenario: str, branch: str) -> dict[str, Any]:
    """Every recorded step of the branch in this routine, oldest first, with a summary."""
    tools = coordinator.config.tools
    with coordinator._lock:
        runs = coordinator.db.execute(
            "SELECT id, state, event, context_json FROM scenario_runs WHERE project = ? AND scenario = ? "
            "AND subject = ? ORDER BY id", (project, scenario, branch)).fetchall()
        run_ids = [r["id"] for r in runs]
        marks = ",".join("?" * len(run_ids)) or "NULL"
        steps = coordinator.db.execute(
            f"SELECT run_id, utc, event, tool, outcome, next_event, evidence_json FROM scenario_history "
            f"WHERE run_id IN ({marks}) ORDER BY id", run_ids).fetchall()
        happened = coordinator.db.execute(
            f"SELECT utc, kind, detail_json FROM events WHERE repository = ? AND branch = ? "
            f"AND kind IN ({','.join('?' * len(EVENT_KINDS))}) ORDER BY id",
            (project, branch, *EVENT_KINDS)).fetchall()
        gone = team_names.retired(coordinator.db)
        # the steps each step's agent reported on its task (its work order), by run, newest last
        reported = {row[0]: json.loads(row[1]) for row in coordinator.db.execute(
            f"SELECT id, steps_json FROM work_tasks WHERE run_id IN ({marks}) AND steps_json != '[]'", run_ids)}
    entries: list[dict[str, Any]] = []
    for row in steps:
        evidence = json.loads(row["evidence_json"] or "{}")
        tool = tools.get(row["tool"])
        if evidence.get("bot"):
            evidence["bot"] = team_names.bot_name(coordinator.config, evidence["bot"], gone)   # its name, not its id
        entry = {"utc": row["utc"], "kind": "step", "run": row["run_id"], "step": row["event"],
                 "adapter": tool.adapter if tool else "", "outcome": row["outcome"], "next": row["next_event"],
                 "evidence": {k: evidence[k] for k in SHOWN if evidence.get(k) not in (None, "", [], {})}}
        if row["outcome"] == "reported" and evidence.get("report"):
            entry["findings"] = list(_findings(str(evidence["report"])))
            entry["report"] = str(evidence["report"])
        if evidence.get("work_task") in reported:
            entry["task_steps"] = reported[evidence["work_task"]]
        entries.append(entry)
    for row in happened:
        detail = json.loads(row["detail_json"] or "{}")
        if detail.get("scenario") not in (None, scenario) or (detail.get("run_id") and detail["run_id"] not in run_ids):
            continue
        entries.append({"utc": row["utc"], "kind": row["kind"], "run": detail.get("run_id"),
                        "step": detail.get("event"), "detail": {k: v for k, v in detail.items()
                                                                if k not in ("scenario", "run_id", "event")}})
    entries.sort(key=lambda e: e["utc"])
    current = runs[-1] if runs else None
    context = json.loads(current["context_json"]) if current else {}
    reviews = [e for e in entries if e["kind"] == "step" and e["outcome"] == "reported"]
    return {
        "branch": branch, "routine": scenario, "project": project, "chief": coordinator.config.chief.display_name,
        "state": current["state"] if current else None, "step": current["event"] if current else None,
        "cycles": int(context.get("cycles", 0) or 0),
        "summary": {
            "reviews": len(reviews),
            "findings": {s: sum(_counts(e["evidence"].get("counts"))[s] for e in reviews) for s in ALL_SEVERITIES},
            "fixes_pushed": sum(1 for e in entries if e["kind"] == "step" and e["outcome"] == "pushed"),
            "retries": sum(1 for e in entries if e["kind"] == "scenario_task_released"),
            "questions": sum(1 for e in entries if e["kind"] == "fixer_question"),
            "owner_answers": sum(1 for e in entries if e["kind"] == "fixer_answered"),
        },
        "series": [{"utc": e["utc"], "counts": _counts(e["evidence"].get("counts"))} for e in reviews],
        "entries": entries,
    }
