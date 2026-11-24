"""The Chief of Staff's facts snapshot and the one call to its model harness."""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import harness_limits
from ..loop_adapters import ProviderError, _provider_line, severity_counts
from ..models import AgentContext, ConfigError
from ..operations import job_project, summary as operations_summary
from ..team_names import bot_name, performer, retired, roster

if TYPE_CHECKING:
    from ..coordinator import Coordinator


def _snapshot(coordinator: "Coordinator", project: str | None) -> dict:
    """Small allowlisted facts, avoiding configuration secrets and raw log text.

    Every Bot and tool appears under the name the owner uses (the team roster maps the
    records' internal ids); only each branch's current run is listed, so a run replaced by
    a newer one is never reported as still stuck.
    """
    raw = operations_summary(coordinator, project, event_limit=24)
    config = coordinator.config
    with coordinator._lock:
        gone = retired(coordinator.db)
    who = lambda value: performer(config, value, project) if value in config.tools else bot_name(config, value, gone)  # noqa: E731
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
            "bot": bot_name(config, item.get("operator"), gone), "machine": item.get("machine"),
            "text": str(detail.get("text") or "")[:180],
            "done_by": who(detail.get("tool")) if detail.get("tool") else None, "outcome": detail.get("outcome"),
        })
    current: dict[tuple[str, str], dict] = {}
    for run in raw.get("scenario_runs", []):   # newest first: the first run of a branch is its current one
        if run.get("state") != "SUPERSEDED":
            current.setdefault((run.get("scenario"), run.get("subject")), run)
    runs = [{
        "branch": run.get("subject"), "scenario": run.get("scenario"),
        "state": run.get("state"), "step": run.get("event"),
        "done_by": who(run.get("tool")),
    } for run in list(current.values())[:20]]
    task_brief = raw.get("task_brief") or {}
    def fact(task: dict) -> dict:
        item = {name: task.get(name) for name in (
            "title", "owner", "executor", "machine", "branch",
            "project", "state", "progress", "blocker", "completion",
            "outcome", "next_action"
        )}
        item["owner"], item["executor"] = who(item["owner"]), who(item["executor"])
        return item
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
        "chief": {"name": config.chief.display_name, "role": config.chief.role},
        "team": roster(config, project),
        "bots": bots, "automation": runs,
        "attention": [str(a.get("text") or "")[:220] for a in raw.get("attention", [])[:8]],
        "recent_events": events,
    }


def finished_work(coordinator: "Coordinator", project: str | None, limit: int, report_chars: int) -> list[dict]:
    """The latest finished jobs, newest first: what each reported in its own words and the
    branches it moved (from its result's branch heads before and after the work)."""
    config = coordinator.config
    with coordinator._lock:
        gone = retired(coordinator.db)
        rows = coordinator.db.execute(
            "SELECT j.*, MAX(e.utc) AS finished_utc FROM jobs j JOIN events e ON e.job_id = j.id "
            "AND e.kind IN ('job_finished', 'job_failed', 'job_blocked', 'job_stopped') "
            "GROUP BY j.id ORDER BY finished_utc DESC").fetchall()
    out: list[dict] = []
    for row in rows:
        job = coordinator._job_view(row)
        if project and job_project(coordinator, job.repository) != project:
            continue
        result = coordinator.job_result(job) or {}
        policy = result.get("policy") or {}
        before, after = policy.get("branches_before") or {}, policy.get("branches_after") or {}
        out.append({
            # a job without a Bot (a tool such as the GPT review) is named by its harness
            "bot": bot_name(config, job.operator or result.get("bot_id"), gone) or job.agent,
            "purpose": job.purpose, "state": job.state, "finished_utc": row["finished_utc"][:16],
            "report": str(result.get("agent_message") or result.get("error") or "")[:report_chars],
            "pushed": [{"branch": branch, "commit": sha[:12]} for branch, sha in after.items()
                       if sha and before.get(branch) != sha],
            **_saved_findings(coordinator, job, result),
        })
        if len(out) >= limit:
            break
    return out


def _saved_findings(coordinator: "Coordinator", job, result: dict) -> dict:
    """A review's saved report: where it is (for a fixer's instructions) and its counts."""
    artifact = result.get("output_artifact")
    saved = coordinator.plan_dir(job.plan_id) / "reviews" / job.short_id / Path(artifact).name if artifact else None
    if not saved or not saved.is_file():
        return {}
    counts = severity_counts(saved.read_text(encoding="utf-8", errors="replace"))
    return {"findings_file": str(saved), "findings": counts}


def _checkout(config: Any, project: str | None) -> str | None:
    """Where the Chief reads the project: its integration branch's current tip
    (loop_git.rules_checkout); None when there is no local checkout."""
    if not project:
        return None
    from ..loop_git import rules_checkout
    try:
        return rules_checkout(config, project)
    except ConfigError:
        return None


def ask_model(coordinator: "Coordinator", prompt: str, project: str | None = None) -> str | None:
    """Run the Chief of Staff model once, read-only; None on any failure.

    It works in the project's checkout (owner, 29 Oct: the Chief reads what it needs and answers
    itself, instead of asking Bots to find it out), read-only; its question and answer files stay
    in a private folder.  Without a project or a local checkout it works in that folder.

    A refusal for a provider reason (a usage or rate limit) raises ProviderError with the
    provider's own line, so the owner is told why and until when, not "try again"."""
    config = coordinator.config
    parent = config.paths.local_work_dir / "chief-questions"
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        with tempfile.TemporaryDirectory(prefix="q-", dir=parent) as temp:
            folder = Path(temp)
            folder.chmod(0o700)
            prompt_file = folder / "question.txt"
            prompt_file.write_text(prompt, encoding="utf-8")
            workdir = _checkout(config, project) or str(folder)
            _, response = harness_limits.run_chief(config, lambda agent: AgentContext(
                repo=workdir, mode="read", plan_id="question", job_id="chief",
                prompt_file=str(prompt_file), message_file=str(folder / "answer.txt"),
                log_file=str(folder / "agent.log"), plan_file=str(prompt_file),
                sandbox=agent.sandbox_by_mode.get("read", ""),
            ), cwd=workdir)
            if response.exit_code or response.timed_out or not response.message.strip():
                log = folder / "agent.log"
                line = _provider_line(log.read_text(encoding="utf-8", errors="replace") if log.is_file() else "")
                if line:
                    raise ProviderError(line)
                return None
            return response.message.strip()
    except (OSError, ValueError):
        return None
