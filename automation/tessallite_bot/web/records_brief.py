"""The Chief of Staff's short briefing from the records, for when its model cannot answer.

Owner, 6 Dec 2026: the fallback pasted the provider's raw error, fixer prompt text as task names
and one line per blocked task.  This briefing names each branch once by its short name, groups
the stopped runs by their reason, and takes every phrase from ``[fallback]`` in
data/chief_prompts.toml.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..coordinator import Coordinator

_LANE = re.compile(r"^lane/([A-Za-z]+\d+)-")
_NOISE = re.compile(r"\s*(\(after \d+ attempts\)|;\s*trying again later \(attempt \d+ of \d+\))\s*$")
_ADAPTER_KIND = {"fixer_bot": "fix", "gpt_bridge": "review", "chief_merge": "merge"}


def short_name(branch: str) -> str:
    """lane/X13-calculated-attribute-validation -> X13; other branches keep their name."""
    match = _LANE.match(branch or "")
    return match.group(1) if match else (branch or "?")


def _kind(coordinator: "Coordinator", run: dict[str, Any]) -> str:
    scenario = coordinator.config.scenarios.get(run["scenario"])
    step = scenario.steps.get(run["event"]) if scenario else None
    tool = coordinator.config.tools.get(step.tool) if step else None
    return _ADAPTER_KIND.get(tool.adapter if tool else "", "other")


def _reason(coordinator: "Coordinator", run_id: int, limit: int) -> str:
    row = coordinator.db.execute(
        "SELECT evidence_json FROM scenario_history WHERE run_id = ? ORDER BY id DESC LIMIT 1", (run_id,)).fetchone()
    evidence = json.loads(row["evidence_json"] or "{}") if row else {}
    text = _NOISE.sub("", str(evidence.get("error") or "").strip())
    return (text[:limit].rstrip() + "...") if len(text) > limit else text


def brief(coordinator: "Coordinator", project: str | None, words: dict[str, Any]) -> str:
    """Running work, what waits, what is stopped (grouped by reason) and what waits for the owner."""
    query = "SELECT * FROM scenario_runs WHERE state IN ('RUNNING','QUEUED','BLOCKED','PAUSED')"
    args: tuple[Any, ...] = ()
    if project:
        query, args = query + " AND project = ?", (project,)
    with coordinator._lock:
        runs = [dict(r) for r in coordinator.db.execute(query + " ORDER BY id", args).fetchall()]
        for run in runs:
            run["context"] = json.loads(run.get("context_json") or "{}")
        running: dict[str, list[str]] = {}
        stopped: dict[str, list[str]] = {}
        for run in runs:
            name = short_name(run["subject"])
            if run["state"] == "RUNNING":
                bot = run["context"].get("loop_bot")
                kind = _kind(coordinator, run)
                running.setdefault(kind, []).append(
                    words["brief_on"].format(name=name, bot=str(bot).capitalize()) if bot and kind == "fix" else name)
            elif run["state"] == "BLOCKED":
                reason = _reason(coordinator, run["id"], int(words["brief_reason_chars"])) or words["brief_no_reason"]
                stopped.setdefault(reason, []).append(name)
        changes = coordinator.db.execute(
            "SELECT COUNT(*) AS n FROM work_tasks WHERE state = 'QUEUED'" + (" AND project = ?" if project else ""),
            args).fetchone()["n"]
    lines = [words["brief_head"]]
    if running:
        kinds = words["brief_kinds"]
        lines.append(words["brief_running"].format(items="; ".join(
            f"{kinds.get(kind, kind)}: {', '.join(names)}" for kind, names in running.items())))
    else:
        lines.append(words["brief_idle"])
    queued = sum(r["state"] == "QUEUED" for r in runs)
    if queued or changes:
        lines.append(words["brief_waiting"].format(runs=queued, changes=changes))
    for reason, names in stopped.items():
        lines.append(words["brief_blocked"].format(branches=", ".join(names), reason=reason))
    paused = [short_name(r["subject"]) for r in runs if r["state"] == "PAUSED"]
    if paused:
        lines.append(words["brief_paused"].format(branches=", ".join(paused)))
    return "\n".join(lines)
