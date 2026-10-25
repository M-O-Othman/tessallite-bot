"""The chat page's back end: recognise the message, answer it, return cards.

Recognition is deterministic: the patterns in ``data/chat_phrases.toml`` (no
model call).  Read-only intents are answered from the coordinator's database
and configuration; they never create a plan or a job.  Actions typed as text
(stop, resume, approve, run a saved plan) return a confirm card; only the
card's button acts.  A message that matches no intent is an instruction for
the existing planner: a preview card (the planner's interpretation, nothing
recorded) when ``[chat].confirm_before_dispatch`` is true, else a new plan.

The reply is ``{"intent", "read_only", "text", "cards"}``; the page renders
each card type.
"""

from __future__ import annotations

import re
import tomllib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ..config import ConfigError
from ..coordinator import Coordinator, PlanView
from ..operations import project_of_plan
from .routes_plans import _serialize_job, _serialize_plan, run_preview
from .routes_saved import saved_plan_rows, schedule_rows
from .routes_system import _probe_machine, agent_registry, workflow_templates

__all__ = ["phrases", "classify", "answer", "plan_card"]

PHRASES_FILE = Path(__file__).resolve().parents[1] / "data" / "chat_phrases.toml"
INSTRUCTION = "instruction"
STATE_WORDS = {"active": "RUNNING", "running": "RUNNING", "finished": "DONE"}


def phrases() -> dict[str, Any]:
    return tomllib.loads(PHRASES_FILE.read_text(encoding="utf-8"))


def _patterns(coordinator: Coordinator) -> list[tuple[str, re.Pattern[str]]]:
    data = phrases()
    plan_id = re.escape(coordinator.config.validation.plan_id_prefix) + r"-\d{8}-\d{3}"
    name = r"[A-Za-z0-9][\w-]*"
    compiled = []
    for intent in data["order"]:
        for pattern in data["intents"][intent]["patterns"]:
            source = pattern.replace("{plan_id}", plan_id).replace("{name}", name)
            compiled.append((intent, re.compile(source, re.IGNORECASE | re.DOTALL)))
    return compiled


def classify(coordinator: Coordinator, message: str) -> tuple[str, dict[str, str]]:
    text = " ".join(message.strip().split()) if "\n" not in message else message.strip()
    for intent, pattern in _patterns(coordinator):
        match = pattern.fullmatch(text)
        if match:
            return intent, {k: v for k, v in match.groupdict().items() if v}
    # Keep questions read-only even when their exact wording wasn't preconfigured.
    from .chief_chat import looks_like_question
    if looks_like_question(message):
        return "ask_chief", {"text": message.strip()}
    return INSTRUCTION, {"text": message.strip()}


def _is_read_only(intent: str) -> bool:
    if intent == INSTRUCTION:
        return False
    if intent == "ask_chief":
        return True
    return bool(phrases()["intents"][intent].get("read_only", False))


# --------------------------------------------------------------------------
# cards
# --------------------------------------------------------------------------


def _levels(plan: PlanView) -> dict[str, int]:
    by_id = {job.short_id: job for job in plan.jobs}
    levels: dict[str, int] = {}

    def level(job_id: str, seen: frozenset[str] = frozenset()) -> int:
        if job_id in levels:
            return levels[job_id]
        job = by_id.get(job_id)
        if job is None or job_id in seen or not job.depends_on:
            levels[job_id] = 0
            return 0
        value = 1 + max(level(d, seen | {job_id}) for d in job.depends_on)
        levels[job_id] = value
        return value

    for job_id in by_id:
        level(job_id)
    return levels


def plan_card(coordinator: Coordinator, plan: PlanView) -> dict[str, Any]:
    data = _serialize_plan(plan, coordinator, include_detail=True)
    levels = _levels(plan)
    jobs = []
    for job in plan.jobs:
        result = coordinator.job_result(job) or {}
        jobs.append(
            {
                **_serialize_job(job, coordinator, include_result=False),
                "level": levels.get(job.short_id, 0),
                "error": result.get("error"),
                "summary": str(result.get("agent_message") or "")[:1200],
                "start_sha": result.get("start_sha"),
                "end_sha": result.get("end_sha"),
                "worktree": result.get("worktree"),
                "preflight": result.get("preflight"),
                "policy": result.get("policy"),
            }
        )
    jobs.sort(key=lambda j: (j["level"], j["short_id"]))
    data["jobs"] = jobs
    return {"type": "plan", "plan": data}


def _plan_summary(coordinator: Coordinator, plan: PlanView) -> dict[str, Any]:
    return _serialize_plan(plan, coordinator, include_detail=False)


def _in_project(coordinator: Coordinator, plans: list[PlanView], project: str | None) -> list[PlanView]:
    if not project:
        return plans
    return [p for p in plans if project in project_of_plan(coordinator, p)]


def _find_plan(coordinator: Coordinator, plan_id: str | None, project: str | None = None) -> PlanView | None:
    if not plan_id:
        plans = _in_project(coordinator, coordinator.plans(), project)
        return plans[-1] if plans else None
    plan = coordinator.plan(plan_id)
    if plan is not None:
        return plan
    for candidate in coordinator.plans():
        if candidate.id.lower() == plan_id.lower():
            return candidate
    return None


def _reply(intent: str, text: str, *cards: dict[str, Any]) -> dict[str, Any]:
    return {"intent": intent, "read_only": _is_read_only(intent), "text": text, "cards": list(cards)}


def _machines_card(coordinator: Coordinator) -> dict[str, Any]:
    cfg = coordinator.config
    rows = []
    for machine in sorted(cfg.machines.values(), key=lambda m: m.name):
        jobs = coordinator.db.execute(
            "SELECT id, state FROM jobs WHERE machine = ? AND state IN ('RUNNING','QUEUED') ORDER BY id",
            (machine.name,),
        ).fetchall()
        rows.append(
            {
                "name": machine.name,
                "enabled": machine.enabled,
                "ssh": machine.ssh,
                "local": machine.local,
                "agents": list(machine.agents),
                "capabilities": list(machine.capabilities),
                "max_jobs": cfg.machine_capacity(machine),
                "repositories": sorted(r for r in cfg.repositories if cfg.checkout(machine, r)),
                "running": [r["id"] for r in jobs if r["state"] == "RUNNING"],
                "queued": [r["id"] for r in jobs if r["state"] == "QUEUED"],
            }
        )
    return {"type": "machines", "machines": rows}


# --------------------------------------------------------------------------
# handlers
# --------------------------------------------------------------------------


def _help(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    data = phrases()["help"]
    machines = sorted(c.config.machines)
    first = machines[0] if machines else "machine"
    agent = c.config.machines[first].agents[0] if machines and c.config.machines[first].agents else "agent"
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    values = {
        "machine": first,
        "other_machine": machines[1] if len(machines) > 1 else first,
        "agent": agent,
        "plan": f"{c.config.validation.plan_id_prefix}-{today}-001",
        "saved": sorted(c.config.saved_plans)[0] if c.config.saved_plans else "my-plan",
    }
    examples = [str(e).format_map(values) for e in data["examples"]]
    return _reply("help", data["intro"], {"type": "help", "examples": examples})


def _author(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    from .. import saved_plans

    return _reply(
        "author_plan",
        "Pick a starter template or start from an empty plan. Each field has guidance; the plan is "
        "checked as you write it and can be saved once nothing is missing.",
        {"type": "author", "templates": saved_plans.templates(c.config), "guidance": saved_plans.guidance()},
    )


def _snippets(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    return _reply("snippets", "Example instructions built from the configured machines and agents.",
                  {"type": "snippets", "snippets": workflow_templates(c.config)})


def _setup(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    links = [
        {"label": "Setup Wizard", "href": "/setup"},
        {"label": "Projects", "href": "/setup#project"},
        {"label": "Machines", "href": "/setup#machines"},
        {"label": "Bots", "href": "/setup#operators"},
        {"label": "Tools and safety", "href": "/setup#tools"},
    ]
    return _reply("setup", "The Setup Wizard walks through projects, machines, Bots and automation, and checks "
                  "everything before saving. It changes nothing until you save.", {"type": "links", "links": links})


def _settings(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    from .routes_settings import pages

    links = [{"label": "Setup Wizard", "href": "/setup"}] + [
        {"label": p["title"], "href": f"/settings#{p['id']}"} for p in pages()
    ]
    return _reply("settings", "The configuration pages read and write the configuration file.",
                  {"type": "links", "links": links})


def _clear(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    return _reply("clear", "Conversation cleared.")


def _confirm(intent: str, label: str, **fields: Any) -> dict[str, Any]:
    return _reply(intent, f"Confirm: {label}.", {"type": "confirm", "action": intent, "label": label, **fields})


def _stop(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    plan = _find_plan(c, g.get("plan"))
    if plan is None:
        return _reply("stop", f"There is no plan {g.get('plan')}.")
    target = f"job {g['job']} of plan {plan.id}" if g.get("job") else f"plan {plan.id}"
    return _confirm("stop", f"stop {target}", plan_id=plan.id, job_id=g.get("job"))


def _resume(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    plan = _find_plan(c, g.get("plan"))
    if plan is None:
        return _reply("resume", f"There is no plan {g.get('plan')}.")
    return _confirm("resume", f"resume plan {plan.id}", plan_id=plan.id)


def _approve(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    plan = _find_plan(c, g.get("plan"))
    if plan is None:
        return _reply("approve", f"There is no plan {g.get('plan')}.")
    job = next((j for j in plan.jobs if j.short_id.lower() == g["job"].lower()), None)
    if job is None:
        return _reply("approve", f"Plan {plan.id} has no job {g['job']}.")
    if job.approval != "required":
        return _reply("approve", f"Job {job.id} is not waiting for approval.", plan_card(c, plan))
    return _confirm("approve", f"approve job {job.id} ({job.mode} on {job.machine})",
                    plan_id=plan.id, job_id=job.short_id)


def _enroll(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    """The Chief of Staff queues a pushed branch in an enabled scenario; the loop starts it at its turn."""
    project = g.get("_project")
    enabled = [s for s in c.config.scenarios.values()
               if s.enabled and (not project or project in s.projects)]
    if g.get("name"):
        enabled = [s for s in enabled if s.name == g["name"]]
    if not enabled:
        where = f" for project {project}" if project else ""
        return _reply("enroll", f"No enabled scenario{where} can take the branch. Open Automation to enable one.")
    if len(enabled) > 1:
        return _reply("enroll", "More than one scenario is enabled; name one: add "
                      f"{g['branch']} to scenario " + " | ".join(s.name for s in enabled) + ".")
    scenario = enabled[0]
    if not project and len(scenario.projects) != 1:
        return _reply("enroll", f"Select the project first; scenario {scenario.name} serves "
                      + ", ".join(scenario.projects) + ".")
    target = project or scenario.projects[0]
    return _confirm("enroll", f"queue branch {g['branch']} of {target} in scenario {scenario.name}",
                    name=scenario.name, branch=g["branch"], project=target)


def _amend(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    plan = _find_plan(c, g.get("plan"))
    if plan is None:
        return _reply("amend", f"There is no plan {g.get('plan')}.")
    updated, interpretation = c.amend(plan.id, g["text"].strip())
    note = f" Team Lead: {interpretation.error}" if interpretation and interpretation.error else ""
    return _reply("amend", f"Amendment added to plan {plan.id}.{note}", plan_card(c, updated))


def _run_saved(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    name = g.get("name", "")
    if name not in c.config.saved_plans:
        return _reply("run_saved", f"There is no saved plan {name}. Saved plans: "
                      + (", ".join(sorted(c.config.saved_plans)) or "none") + ".")
    return _confirm("run_saved", f"start one run of saved plan {name} now", name=name)


def _reset_saved(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    name = g.get("name", "")
    if name not in c.config.saved_plans:
        return _reply("reset_saved", f"There is no saved plan {name}.")
    return _confirm("reset_saved", f"let the stopped series of {name} run again", name=name)


def _tick(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    changed = c.tick()
    return _reply("tick", f"Scheduler pass complete: {changed} job(s) changed state.")


def _preview(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    text = g["text"].strip()
    preview = run_preview(c, text, g.get("_project"))
    return _reply("preview", "The Team Lead interpreted your workplan. Nothing has been started.",
                  {"type": "preview", "plan_text": text, "preview": preview})


def _show_job(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    plan = _find_plan(c, g.get("plan"))
    if plan is None:
        return _reply("show_job", f"There is no plan {g.get('plan')}.")
    card = plan_card(c, plan)
    job = next((j for j in card["plan"]["jobs"] if j["short_id"].lower() == g["job"].lower()), None)
    if job is None:
        return _reply("show_job", f"Plan {plan.id} has no job {g['job']}.")
    return _reply("show_job", f"Job {job['id']} runs on {job['machine']}.",
                  {"type": "job", "plan_id": plan.id, "job": job})


def _logs(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    plan = _find_plan(c, g.get("plan"))
    if plan is None:
        return _reply("logs", f"There is no plan {g.get('plan')}.")
    job = g.get("job")
    return _reply("logs", f"Logs of plan {plan.id}" + (f", job {job}" if job else "") + ".",
                  {"type": "logs", "plan_id": plan.id, "job": job, "jobs": [j.short_id for j in plan.jobs],
                   "state": plan.state, "logs": c.logs(plan.id, job)})


def _show_plan(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    plan = _find_plan(c, g.get("plan"), g.get("_project"))
    if plan is None:
        return _reply("show_plan", "There are no plans yet." if not g.get("plan") else f"There is no plan {g['plan']}.")
    summary = _plan_summary(c, plan)
    return _reply("show_plan", f"{summary['title']}: {summary['update']}", plan_card(c, plan))


def _list_plans(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    plans = list(reversed(_in_project(c, c.plans(), g.get("_project"))))
    needle = (g.get("filter") or "").strip().lower()
    if needle:
        state = STATE_WORDS.get(needle, needle.upper())
        plans = [p for p in plans if p.state == state or needle in p.id.lower()
                 or any(needle in (j.machine or "").lower() for j in p.jobs)]
    else:
        plans = plans[: c.config.chat.recent_plans]
    text = ("Here is the work matching your request." if needle else
            "Here is the work I am tracking, with active items first.") if plans else (
            "I couldn\'t find any matching work." if needle else "There is no recorded work yet.")
    return _reply("list_plans", text, {"type": "plans", "filter": needle,
                                       "plans": [_plan_summary(c, p) for p in plans]})


def _machine_status(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    try:
        machine = c.config.resolve_machine(g.get("machine", ""))
    except ConfigError:
        return _reply("machine_status", f"Machine {g.get('machine')} is not configured. Machines: "
                      + ", ".join(sorted(c.config.machines)) + ".")
    rows = c.db.execute(
        "SELECT id FROM jobs WHERE machine = ? AND state IN ('RUNNING','QUEUED') ORDER BY id", (machine.name,)
    ).fetchall()
    jobs = []
    for row in rows:
        plan = c.plan(row["id"].split(":", 1)[0])
        job = next(j for j in plan.jobs if j.id == row["id"])
        jobs.append({**_serialize_job(job, c, include_result=False), "plan_state": plan.state})
    running = [j for j in jobs if j["state"] == "RUNNING"]
    text = (f"Nothing is running on {machine.name}." if not running
            else f"{len(running)} job(s) running on {machine.name}.")
    queued = len(jobs) - len(running)
    if queued:
        text += f" {queued} queued for it."
    machine_row = next(m for m in _machines_card(c)["machines"] if m["name"] == machine.name)
    return _reply("machine_status", text, {"type": "machine", "machine": machine_row, "jobs": jobs})


def _probe(c: Coordinator, names: list[str], intent: str) -> dict[str, Any]:
    results = {}
    for name in names:
        machine = c.config.machines[name]
        results[name] = (_probe_machine(c, machine) if machine.enabled
                         else {"enabled": False, "success": False, "message": "Disabled in configuration"})
    ok = sum(1 for r in results.values() if r.get("success"))
    return _reply(intent, f"{ok} of {len(results)} machine(s) answered the probe. No job was started.",
                  {"type": "probe", "results": results})


def _probe_all(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    return _probe(c, sorted(c.config.machines), "probe_all")


def _probe_machine_intent(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    try:
        machine = c.config.resolve_machine(g.get("machine", ""))
    except ConfigError:
        return _reply("probe_machine", f"Machine {g.get('machine')} is not configured.")
    return _probe(c, [machine.name], "probe_machine")


def _machines(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    card = _machines_card(c)
    busy = sum(len(m["running"]) for m in card["machines"])
    return _reply("machines", f"{len(card['machines'])} machine(s); {busy} job(s) running.", card)


def _agents(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    registry = agent_registry(c.config)
    return _reply("agents", f"{registry['count']} coding harness(es); Team Lead uses {registry['planner_agent']}.",
                  {"type": "agents", **registry})


def _groups(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    rows = saved_plan_rows(c)
    if g.get("name"):
        rows = [r for r in rows if r["name"] == g["name"]]
    converged = [r["name"] for r in rows if r["converged"]]
    if not rows:
        text = "There are no saved plans, so no groups."
    elif converged:
        text = "Converged: " + ", ".join(converged) + "."
    else:
        text = "No group has converged yet."
    return _reply("groups", text, {"type": "groups", "groups": rows})


def _saved_plans(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    rows = saved_plan_rows(c)
    return _reply("saved_plans", f"{len(rows)} saved plan(s).", {"type": "saved_plans", "plans": rows})


def _schedules(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    rows = schedule_rows(c)
    return _reply("schedules", f"{len(rows)} schedule(s).", {"type": "schedules", "schedules": rows})


def _overview(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    import socket

    cfg = c.config
    plans = _in_project(c, c.plans(), g.get("_project"))
    # Scope counts to the selected project's plans, never the entire fleet.
    running_jobs = sum(j.state == "RUNNING" for plan in plans for j in plan.jobs)
    waiting = sum(j.state == "QUEUED" and j.approval == "required"
                  for plan in plans for j in plan.jobs)
    card = {
        "type": "overview",
        "hostname": socket.gethostname(),
        "database": str(cfg.paths.database),
        "config_source": str(cfg.source),
        "planner_agent": cfg.planner.agent,
        "plans": len(plans),
        "active_plans": sum(1 for p in plans if p.state == "RUNNING"),
        "running_jobs": running_jobs,
        "awaiting_approval": waiting,
        "machines": len(cfg.machines),
        "enabled_machines": len(cfg.enabled_machines()),
        "agents": len(cfg.agents),
        "saved_plans": len(cfg.saved_plans),
        "schedules": len(cfg.schedules),
        "background_tick": cfg.web.background_tick,
        "utc": datetime.now(timezone.utc).isoformat(),
    }
    # A status question needs a briefing, not the entire historical plans table.
    recent = [_plan_summary(c, p) for p in reversed(plans)
              if p.state in {"RUNNING", "BLOCKED", "FAILED"}][:3]
    from .. import events, scenario_runs
    active_tool_runs = scenario_runs.list_runs(c, g.get("_project"), limit=100)
    tool_count = sum(r["state"] == "RUNNING" for r in active_tool_runs)
    if running_jobs:
        text = f"{running_jobs} task{'' if running_jobs == 1 else 's'} {'is' if running_jobs == 1 else 'are'} currently running."
    elif tool_count:
        text = "Automation is processing work right now."
    elif card["active_plans"]:
        text = "There is work in progress, but no task is executing at this moment."
    else:
        text = "No tasks are executing right now."
    if waiting:
        text += f" {waiting} task{' needs' if waiting == 1 else 's need'} your approval."
    # Branch automation can be queued even when no coding Bot is actively running.
    runs = active_tool_runs
    queued = sum(r["state"] == "QUEUED" for r in runs)
    blocked = sum(r["state"] == "BLOCKED" for r in runs)
    if queued:
        text += f" {queued} branch{' is' if queued == 1 else 'es are'} queued for automation."
    if blocked:
        text += f" {blocked} automation run{' needs' if blocked == 1 else 's need'} attention."
    today = datetime.now(timezone.utc).date().isoformat()
    observed = [event for event in events.recent(c.db, g.get("_project"), limit=500)
                if event["utc"].startswith(today)]
    completed_today = sum(e["kind"] == "job_finished" for e in observed)
    reviews_today = sum(e["kind"] == "review_artifact_saved" for e in observed)
    if completed_today:
        text += f" Today, {completed_today} task{' has' if completed_today == 1 else 's have'} finished."
    if reviews_today:
        text += f" {reviews_today} review report{' was' if reviews_today == 1 else 's were'} saved."
    from .. import task_ledger
    # PM facts are generated from one ledger, including manual/event/tool tasks
    # rather than just coordinator jobs.
    with c._lock:
        task_ledger.reconcile_jobs(c)
        c.db.commit()
        pm = task_ledger.brief(c.db, g.get("_project"))
    text += " " + task_ledger.narration(pm)
    if recent:
        current = recent[0]
        label = "Current focus" if current["state"] == "RUNNING" else "Needs attention"
        text += f" {label}: {current['title']}. {current['update']}"
        return _reply("overview", text, card, {"type": "plans", "filter": "", "plans": recent})
    return _reply("overview", text, card)


def _ask_chief(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    from .chief_chat import answer_question
    text = answer_question(c, g.get("text", ""), g.get("_project"))
    return _reply("ask_chief", text)


def _instruction(c: Coordinator, g: dict[str, str]) -> dict[str, Any]:
    text = g["text"]
    if c.config.chat.confirm_before_dispatch:
        preview = run_preview(c, text, g.get("_project"))
        reply = _reply(INSTRUCTION, "Here is how I would handle that. Nothing has started; "
                       "review the proposed steps and choose when to begin.",
                       {"type": "preview", "plan_text": text, "preview": preview})
        return reply
    plan, interpretation = c.create_plan(text, default_repository=g.get("_project"))
    note = f" Team Lead: {interpretation.error}" if interpretation.error else ""
    work = _plan_summary(c, plan)
    return _reply(INSTRUCTION, f"I've prepared work on {work['title']}. {work['update']}{note}",
                  plan_card(c, plan))


HANDLERS: dict[str, Callable[[Coordinator, dict[str, str]], dict[str, Any]]] = {
    "help": _help,
    "author_plan": _author,
    "snippets": _snippets,
    "setup": _setup,
    "settings": _settings,
    "clear": _clear,
    "enroll": _enroll,
    "approve": _approve,
    "stop": _stop,
    "resume": _resume,
    "amend": _amend,
    "run_saved": _run_saved,
    "reset_saved": _reset_saved,
    "tick": _tick,
    "preview": _preview,
    "show_job": _show_job,
    "logs": _logs,
    "show_plan": _show_plan,
    "list_plans": _list_plans,
    "machine_status": _machine_status,
    "probe_all": _probe_all,
    "probe_machine": _probe_machine_intent,
    "machines": _machines,
    "agents": _agents,
    "groups": _groups,
    "saved_plans": _saved_plans,
    "schedules": _schedules,
    "overview": _overview,
    "ask_chief": _ask_chief,
    INSTRUCTION: _instruction,
}


def answer(coordinator: Coordinator, message: str, project: str | None = None) -> dict[str, Any]:
    """``project`` is the project selected in the browser (None = all projects)."""
    if not message.strip():
        return _reply("help", "Write a question or an instruction.")
    if project:
        coordinator.config.repository(project)
    intent, groups = classify(coordinator, message)
    groups["_project"] = project
    reply = HANDLERS[intent](coordinator, groups)
    reply["project"] = project
    return reply
