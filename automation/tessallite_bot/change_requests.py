"""A change the owner asks for ("add a button") is a task (owner, 28 Oct 2026).

``start`` makes a new branch from the routine's integration branch (the repository's base
branch when the project has no such routine), gives the change to a free fixer Bot (make it,
test it by the project rules, commit and push to the new branch) and records the task in the
ledger.  ``follow`` runs on every loop pass: once the Bot's job has ended, a pushed branch is
enrolled in the routine as its next task, and the task is closed either way.  Commands to the
Chief of Staff (stop, retry, assign) are not tasks; they never come here.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from . import conversation, fleet, harness_limits, loop_adapters, loop_enrol, loop_git, roles, task_ledger
from .models import ConfigError

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["start", "follow"]

SOURCE = "change"
FINISHED = {"DONE", "FAILED", "BLOCKED", "STOPPED"}


def _routine(coordinator: "Coordinator", project: str, name: str | None):
    """The routine the new branch enters: the one named, or the project's only enabled one."""
    scenarios = [s for s in coordinator.config.scenarios.values() if s.enabled and project in s.projects]
    if name:
        scenarios = [s for s in scenarios if s.name == name]
        if not scenarios:
            raise ConfigError(f"there is no enabled routine {name!r} for {project}")
    return scenarios[0] if len(scenarios) == 1 else None


def _branch_name(change: str) -> str:
    cfg = loop_adapters.settings()
    words = re.findall(r"[a-z0-9]+", change.lower())[: int(cfg["change_branch_words"])] or ["change"]
    return cfg["change_branch"].format(words="-".join(words),
                                       date=datetime.now(timezone.utc).strftime("%Y%m%d"))


def _bot(coordinator: "Coordinator", project: str) -> str:
    """A fixer Bot for the change: one without a task now first, then any that may fix."""
    config = coordinator.config
    fixers = [name for name, op in sorted(config.operators.items())
              if roles.can_fix(config, op) and op.machine in config.machines
              and config.machines[op.machine].enabled and config.checkout(config.machines[op.machine], project)]
    if not fixers:
        raise ConfigError(f"no fixer Bot can work on {project}")
    with coordinator._lock:
        free = [name for name in fixers if not fleet.operator_busy(coordinator.db, name, "")]
    return (free or fixers)[0]   # a busy Bot's job waits until its current task ends


def start(coordinator: "Coordinator", project: str, change: str, *, branch: str | None = None,
          routine: str | None = None) -> dict[str, Any]:
    change = change.strip()
    if not change:
        raise ConfigError("say what should change")
    scenario = _routine(coordinator, project, routine)
    source = (scenario.integration_branch if scenario and scenario.integration_branch
              else coordinator.config.repository(project).base_branch)
    name = (branch or "").strip() or _branch_name(change)
    created = loop_git.copy_branch(coordinator.config, project, source, name)
    bot = _bot(coordinator, project)
    operator = coordinator.config.operators[bot]
    rules = coordinator.config.repository(project).instructions.strip() or \
        "None beyond the repository's own instructions."
    text = loop_adapters._render("change_request", bot=operator.display_name, branch=name, repository=project,
                                 source=source, change=change, project_rules=rules)
    text += "\n" + loop_adapters.settings()["prompts"]["steps_report"].strip()
    job = {"id": "J1", "operator": bot, "mode": loop_adapters.settings()["fix_mode"], "branch": name,
           "branch_rule": "fixed", "repository": project, "instructions": text, "purpose": "implement",
           "agent": harness_limits.bot_harness(coordinator.config, operator)}
    plan_id = loop_adapters._start_plan(coordinator, project, text, job)
    context = {"repository": project, "branch": name, "source": source, "plan": plan_id,
               "commits": {"start_sha": created["sha"]}, "change": {"change_request": change},
               "routine": scenario.name if scenario else None}
    with coordinator._lock:
        task = task_ledger.create(
            coordinator.db, title=change[:200], project=project, owner=coordinator.config.chief.display_name,
            source_type="bot", source_key=f"{SOURCE}:{plan_id}", trigger_type="manual", branch=name,
            executor=operator.display_name, instruction=change, assignee=bot, context=context,
            next_action="Waiting for the change to be pushed")
        task_ledger.change(coordinator.db, task["id"], state="RUNNING", progress=f"{operator.display_name} is on it",
                           actor="Chief of Staff")
        coordinator.db.commit()
    return {"task": task["id"], "branch": name, "source": source, "bot": operator.display_name,
            "plan": plan_id, "routine": context["routine"]}


def follow(coordinator: "Coordinator") -> int:
    """Close change tasks whose Bot's job ended; a pushed branch enters its routine."""
    with coordinator._lock:
        rows = coordinator.db.execute(
            "SELECT id FROM work_tasks WHERE source_key LIKE ? AND state = 'RUNNING'", (f"{SOURCE}:%",)).fetchall()
    closed = 0
    for (task_id,) in rows:
        with coordinator._lock:
            task = task_ledger.get(coordinator.db, task_id)
        context = task["context"]
        plan = coordinator.plan(context.get("plan", ""))
        if plan is not None and plan.state not in FINISHED:
            continue
        result = (coordinator.job_result(plan.jobs[0]) if plan and plan.jobs else None) or {}
        pushed = plan is not None and plan.state == "DONE" and result.get("end_sha") \
            and result.get("end_sha") != (context.get("commits") or {}).get("start_sha")
        steps = loop_adapters.reported_steps(coordinator, plan.id) if plan else []
        text, enrolled = "", None
        if pushed and context.get("routine"):
            try:
                loop_enrol.enrol(coordinator, context["routine"], task["project"], task["branch"])
                enrolled = context["routine"]
            except ConfigError as exc:
                text = f" It could not enter the {context['routine'].replace('_', ' ')}: {exc}."
        with coordinator._lock:
            task_ledger.record_steps(coordinator.db, task_id, steps)
            if pushed:
                task_ledger.change(coordinator.db, task_id, state="COMPLETED", outcome="pushed",
                                   completion=f"Pushed to {task['branch']}",
                                   evidence={"plan": plan.id, "end_sha": result.get("end_sha"),
                                             "enrolled_in": enrolled}, actor="Chief of Staff")
                conversation.append(coordinator.db, task["project"], "chief",
                                    f"The change is on **{task['branch']}**."
                                    + (f" It is in the {enrolled.replace('_', ' ')} now." if enrolled else "") + text)
            else:
                reason = str(result.get("error") or "the change was not pushed")[:400]
                task_ledger.change(coordinator.db, task_id, state="FAILED", blocker=reason, actor="Chief of Staff")
                conversation.append(coordinator.db, task["project"], "chief",
                                    f"The change on **{task['branch']}** did not finish: {reason}.")
            coordinator.db.commit()
        closed += 1
    return closed
