"""The Chief of Staff's facts snapshot and the one call to its model harness."""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from ..agents import run_agent
from ..models import AgentContext
from ..operations import summary as operations_summary

if TYPE_CHECKING:
    from ..coordinator import Coordinator


def _snapshot(coordinator: "Coordinator", project: str | None) -> dict:
    """Small allowlisted facts, avoiding configuration secrets and raw log text."""
    raw = operations_summary(coordinator, project, event_limit=24)
    bots = []
    for bot in (raw.get("bots") or [])[:20]:
        current = bot.get("current") or {}
        bots.append({
            "name": bot.get("name"), "role": bot.get("description"),
            "status": bot.get("status"), "machine": bot.get("machine"),
            "harness": bot.get("active_harness"),
            "current_branch": current.get("branch"),
            "current_state": current.get("state"),
            "current_purpose": current.get("purpose"),
            "counters": bot.get("counters"),
        })
    events = []
    for item in raw.get("events", [])[:18]:
        detail = item.get("detail") or {}
        events.append({
            "kind": item.get("kind"), "branch": item.get("branch"),
            "bot": item.get("operator"), "machine": item.get("machine"),
            "text": str(detail.get("text") or "")[:180],
            "tool": detail.get("tool"), "outcome": detail.get("outcome"),
        })
    runs = [{
        "branch": run.get("subject"), "scenario": run.get("scenario"),
        "state": run.get("state"), "event": run.get("event"),
        "tool": run.get("tool_label") or run.get("tool"),
    } for run in raw.get("scenario_runs", [])[:20]]
    task_brief = raw.get("task_brief") or {}
    def fact(task: dict) -> dict:
        return {name: task.get(name) for name in (
            "title", "owner", "executor", "machine", "branch",
            "project", "state", "progress", "blocker", "completion",
            "outcome", "next_action"
        )}
    return {
        "task_status": {
            "counts": task_brief.get("counts", {}),
            "today": task_brief.get("today", {}),
            "running": [fact(x) for x in task_brief.get("running", [])[:15]],
            "blocked": [fact(x) for x in task_brief.get("blocked", [])[:15]],
            "next": [fact(x) for x in task_brief.get("next", [])[:15]],
            "branches": task_brief.get("branches", [])[:40],
            "integration_trust": task_brief.get("integration_trust", [])[:20],
        },
        "project": project or "all",
        "counts": raw.get("counts", {}),
        "today": raw.get("today", {}),
        "bots": bots, "automation": runs,
        "attention": [str(a.get("text") or "")[:220] for a in raw.get("attention", [])[:8]],
        "recent_events": events,
    }






def ask_model(coordinator: "Coordinator", prompt: str) -> str | None:
    """Run the Chief of Staff model once, read-only, in a private folder; None on any failure."""
    config = coordinator.config
    agent = config.agent(config.planner.agent)
    parent = config.paths.local_work_dir / "chief-questions"
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        with tempfile.TemporaryDirectory(prefix="q-", dir=parent) as temp:
            folder = Path(temp)
            folder.chmod(0o700)
            prompt_file = folder / "question.txt"
            prompt_file.write_text(prompt, encoding="utf-8")
            context = AgentContext(
                repo=str(folder), mode="read", plan_id="question", job_id="chief",
                prompt_file=str(prompt_file), message_file=str(folder / "answer.txt"),
                log_file=str(folder / "agent.log"), plan_file=str(prompt_file),
                sandbox=agent.sandbox_by_mode.get("read", ""),
            )
            response = run_agent(agent, context, cwd=str(folder))
            if response.exit_code or response.timed_out or not response.message.strip():
                return None
            return response.message.strip()
    except (OSError, ValueError):
        return None
