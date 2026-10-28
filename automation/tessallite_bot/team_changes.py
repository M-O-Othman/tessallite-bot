"""A Bot leaves the team: its waiting work moves to a similar Bot, nothing is lost.

``departure`` reads what the Bot holds; ``hand_on`` moves it once the Bot is out of the
configuration.  Work the Bot has already started is not stopped: it finishes under the leaving
Bot (stopping would throw that work away), and the next step of that branch goes to another Bot
because the leaving one is no longer offered.  Waiting work with no similar Bot to take it
refuses the deletion, so nothing is stranded.  The leaving Bot's name is kept, so earlier
conversation lines and histories still read it.
"""
from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

from . import conversation, task_ledger, team_names

if TYPE_CHECKING:
    from .config import Config
    from .coordinator import Coordinator
    from .loop_driver import LoopDriver

__all__ = ["departure", "hand_on"]

OPEN_TASKS = ("QUEUED", "ASSIGNED", "RUNNING", "BLOCKED")


def _load(coordinator: "Coordinator") -> dict[str, int]:
    rows = coordinator.db.execute(
        "SELECT operator, COUNT(*) n FROM jobs WHERE state IN ('QUEUED','RUNNING') AND operator IS NOT NULL "
        "GROUP BY operator").fetchall()
    return {r["operator"]: r["n"] for r in rows}


def similar_bot(config: "Config", leaving: str, project: str | None, load: dict[str, int]) -> str | None:
    """Another Bot that can work on the project: same harness first, then same machine, then the least busy."""
    gone = config.operators[leaving]
    harness = config.operator_harness(gone)
    candidates = []
    for name, bot in config.operators.items():
        machine = config.machines.get(bot.machine)
        if name == leaving or machine is None or not machine.enabled:
            continue
        if project and not config.checkout(machine, project):
            continue
        candidates.append((config.operator_harness(bot) != harness, bot.machine != gone.machine,
                           load.get(name, 0), name))
    return min(candidates)[-1] if candidates else None


def _names_bot(text: str, names: tuple[str, ...]) -> bool:
    return any(re.search(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])", text, re.IGNORECASE) for n in names if n)


def departure(coordinator: "Coordinator", bot_id: str) -> dict[str, Any]:
    """What the Bot holds now and who takes each waiting piece; ``stranded`` lists work no one can take."""
    config = coordinator.config
    load = _load(coordinator)
    jobs = coordinator.db.execute(
        "SELECT id, plan_id, state, repository FROM jobs WHERE operator = ? AND state IN ('QUEUED','RUNNING') "
        "ORDER BY id", (bot_id,)).fetchall()
    moves, finishing, stranded = [], [], []
    for job in jobs:
        if job["state"] == "RUNNING":
            finishing.append({"job": job["id"], "plan": job["plan_id"]})
            continue
        to = similar_bot(config, bot_id, job["repository"], load)
        (moves if to else stranded).append({"job": job["id"], "plan": job["plan_id"], "project": job["repository"],
                                            "to": to})
        if to:
            load[to] = load.get(to, 0) + 1
    running = {f"job:{f['job']}" for f in finishing}
    tasks = []
    for task in coordinator.db.execute(
            f"SELECT id, source_key, project, title FROM work_tasks WHERE (owner = ? OR executor = ?) "
            f"AND state IN ({','.join('?' * len(OPEN_TASKS))})", (bot_id, bot_id, *OPEN_TASKS)).fetchall():
        if task["source_key"] in running:
            continue   # it follows its job, which the leaving Bot finishes
        moved = next((m["to"] for m in moves if task["source_key"] == f"job:{m['job']}"), None)
        to = moved or similar_bot(config, bot_id, task["project"], load)
        (tasks if to else stranded).append({"task": task["id"], "title": task["title"], "to": to})
    names = config.operators[bot_id].known_as()
    plans = sorted(p.name for p in config.saved_plans.values() if _names_bot(p.text, names))
    return {"bot": bot_id, "name": config.operators[bot_id].display_name, "moves": moves, "tasks": tasks,
            "finishing": finishing, "stranded": stranded, "saved_plans": plans,
            "schedules": sorted(s.name for s in config.schedules.values() if s.plan in plans)}


def hand_on(coordinator: "Coordinator", plan: dict[str, Any], loop: "LoopDriver | None" = None) -> str:
    """Carry out a departure (the Bot is already out of the configuration); returns what was told."""
    config, db, bot_id = coordinator.config, coordinator.db, plan["bot"]
    with coordinator._lock:
        for move in plan["moves"]:
            bot = config.operators[move["to"]]
            harness = config.operator_harness(bot)
            evidence = json.dumps({"from": bot_id, "operator": bot.name, "machine": bot.machine, "agent": harness})
            db.execute("UPDATE jobs SET operator=?, machine=?, machine_intent=?, agent=?, placement_json=? "
                       "WHERE id=? AND state='QUEUED'",
                       (bot.name, bot.machine, bot.machine, harness, evidence, move["job"]))
        for item in plan["tasks"]:
            task_ledger.change(db, item["task"], owner=item["to"], executor=item["to"],
                               progress=f"Handed over from {plan['name']}, who left the team",
                               actor="team change", strict=False)
        retired = team_names.retired(db)
        retired[bot_id] = plan["name"]
        conversation.state_set(db, team_names.RETIRED_KEY, json.dumps(retired, sort_keys=True))
        task_ledger.reconcile_jobs(coordinator)
        text = _told(plan)
        conversation.append(db, None, "chief", text)
        db.commit()
    if loop is not None:
        loop.reassign(bot_id, {m["plan"]: m["to"] for m in plan["moves"]})
    return text


def _told(plan: dict[str, Any]) -> str:
    who = team_names.bot_token(plan["bot"])
    lines = [f"**{who}** has left the team."]
    for move in plan["moves"]:
        lines.append(f"- Plan {move['plan']} ({move['project'] or 'default project'}) moved to "
                     f"**{team_names.bot_token(move['to'])}**.")
    for item in plan["tasks"]:
        lines.append(f"- Task \"{item['title']}\" moved to **{team_names.bot_token(item['to'])}**.")
    for job in plan["finishing"]:
        lines.append(f"- Plan {job['plan']} was already running; {who} finishes it, so no work is lost.")
    if plan["saved_plans"]:
        lines.append(f"- Saved plans that name {who}: {', '.join(plan['saved_plans'])}"
                     + (f" (scheduled: {', '.join(plan['schedules'])})" if plan["schedules"] else "")
                     + ". Name another Bot in them; until then their runs cannot give work to it.")
    if len(lines) == 1:
        lines.append("It held no work.")
    return "\n".join(lines)
