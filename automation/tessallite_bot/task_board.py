"""Every task of a project on one board: planned, active and done, with its history per stage.

Owner, 20 Nov 2026: "task list ... punchcard style ... all planned, completed tasks with a very
brief representation of current status, and history (implementation duration, review duration
and number of findings by severity, fix duration ...)".  Read only, from records the bot
already keeps:

* change tasks (``change_requests``): the queue's track and order, and the plan that made the
  change (its job's start and end are the *make* stage);
* the routine run of the same branch: ``scenario_history`` has one row per finished step with
  the step's plan and, for a review, the findings by severity; the step's tool adapter says
  whether it was a review or a fix, and the outcome ``merged`` is the merge;
* job events: when each plan's job started and ended.

A routine branch that no change task made (the integration branch, a branch added by hand) is a
row too, without a make stage.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import TYPE_CHECKING, Any

from . import conversation, team_names
from .loop_adapters import ALL_SEVERITIES

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["rows"]

REVIEW, FIX = "gpt_bridge", "fixer_bot"    # the tool adapters of a review step and a fix step
ENDED = ("job_finished", "job_failed", "job_blocked", "job_stopped")


def _minutes(start: str | None, end: str | None) -> float | None:
    try:
        return round((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds() / 60, 1) \
            if start and end else None
    except ValueError:
        return None


def _plan_times(db, plans: set[str]) -> dict[str, dict[str, str]]:
    """plan id -> when its first job started and its last job ended."""
    times: dict[str, dict[str, str]] = {}
    if not plans:
        return times
    for row in db.execute(
            "SELECT plan_id, kind, MIN(utc) AS first, MAX(utc) AS last FROM events "
            "WHERE plan_id IN (SELECT value FROM json_each(?)) "
            f"AND kind IN ('job_started', {','.join('?' * len(ENDED))}) GROUP BY plan_id, kind",
            (json.dumps(list(plans)), *ENDED)):
        item = times.setdefault(row["plan_id"], {})
        if row["kind"] == "job_started":
            item["started"] = row["first"]
        else:
            item["ended"] = max(item.get("ended", ""), row["last"])
    return times


def _stage(state: str = "none", **facts: Any) -> dict[str, Any]:
    return {"state": state, **{k: v for k, v in facts.items() if v not in (None, [], {})}}


def _run_stages(coordinator: "Coordinator", run: dict[str, Any] | None, history: list[dict[str, Any]],
                times: dict[str, dict[str, str]]) -> dict[str, dict[str, Any]]:
    """Review, fix and merge from the run's finished steps and the step it is on now."""
    tools = coordinator.config.tools
    reviews, fixes, merged = [], [], None
    for step in history:
        evidence = step["evidence"]
        adapter = tools[step["tool"]].adapter if step["tool"] in tools else ""
        span = times.get(evidence.get("plan_id") or "", {})
        took = _minutes(span.get("started"), span.get("ended"))
        if adapter == REVIEW and step["outcome"] == "reported":
            counts = {s: int((evidence.get("counts") or {}).get(s, 0) or 0) for s in ALL_SEVERITIES}
            reviews.append({"utc": step["utc"], "minutes": took, "counts": counts})
        elif adapter == FIX and step["outcome"] == "pushed":
            fixes.append({"utc": step["utc"], "minutes": took})
        elif step["outcome"] == "merged":
            merged = step["utc"]
    current = ""
    if run and run["state"] == "RUNNING":
        current = run.get("adapter") or ""
    plan = (run or {}).get("context", {}).get("loop_plan") if current in (REVIEW, FIX) else None
    started = times.get(plan or "", {}).get("started") if plan else None

    def total(items: list[dict[str, Any]]) -> float | None:
        spent = [i["minutes"] for i in items if i["minutes"] is not None]
        return round(sum(spent), 1) if spent else None

    def state(kind: str, items: list[dict[str, Any]]) -> str:
        if current == kind:
            return "running" if started else "waiting"
        return "done" if items else ("planned" if run and run["state"] not in ("DONE", "SUPERSEDED") else "none")

    review = _stage(state(REVIEW, reviews), count=len(reviews), minutes=total(reviews), since=started if current == REVIEW else None,
                    counts=reviews[-1]["counts"] if reviews else None,
                    history=[{"minutes": r["minutes"], "counts": r["counts"]} for r in reviews])
    fix = _stage(state(FIX, fixes), count=len(fixes), minutes=total(fixes), since=started if current == FIX else None)
    if merged:
        merge = _stage("done", utc=merged)
    elif run and run["state"] == "RUNNING" and run.get("event", "").startswith("merge"):
        merge = _stage("running")
    else:
        merge = _stage("planned" if run and run["state"] not in ("DONE", "SUPERSEDED") else "none")
    if not reviews and review["state"] == "planned" and not run:
        review["state"] = "none"
    return {"review": review, "fix": fix, "merge": merge}


def _status(task: dict[str, Any] | None, run: dict[str, Any] | None, stages: dict[str, Any], position: int | None,
            bot: str | None, reason: str = "") -> tuple[str, str]:
    """(state for the filters: planned, active, done or attention; one short line).  ``reason`` is
    why a stopped or waiting run stopped (its last step's error), so a row that needs the owner
    says what it needs."""
    review = bool(task and task["context"].get("kind") == "review")   # queue_review.REVIEW
    if task and task["state"] == "QUEUED":
        queue = task["context"].get("queue") or {}
        track = queue.get("track")
        line = f"queued, #{position} in track {track}" if track and position else "queued"
        if queue.get("marker"):   # a looping lane sent to the back of its queue group (loop_yield)
            line = (f"{queue['marker']}: back in the queue after {task['context'].get('rounds', '?')} fix rounds; "
                    "goes on from its fix step on its turn")
        return "planned", line + (f", stage {queue['stage']}" if queue.get("stage") else "")
    if task and task["state"] in ("RUNNING", "ASSIGNED"):
        return "active", "full review of the whole branch" if review else f"{bot or 'a Bot'} is making the change"
    if task and task["state"] in ("BLOCKED", "FAILED") and not run:
        return "attention", (task.get("blocker") or "the change did not finish")[:120]
    if run is None:
        return ("done", "made; not in a routine") if task else ("planned", "")
    if run["state"] == "DONE":
        merged = stages["merge"].get("utc")
        return "done", f"merged {merged[11:16]} UTC" if merged else "done"
    if run["state"] == "BLOCKED":
        return "attention", f"stopped at {run['event'].replace('_', ' ')}: {reason or 'no reason recorded'}; ask the Chief of Staff to retry it"
    if run["state"] == "PAUSED":
        if not run.get("decision_id"):
            return "attention", f"paused at {run['event'].replace('_', ' ')}: {reason or 'no open question'}"
        return "attention", (f"waiting for your answer at {run['event'].replace('_', ' ')}"
                             + (f": {reason}" if reason else "") + "; the question is in the conversation")
    if run["state"] == "QUEUED":
        return "active", "waiting for its review" if not stages["review"].get("count") else "waiting for its next step"
    for kind, line in (("review", "in review"), ("fix", f"{bot or 'a Bot'} is fixing")):
        if stages[kind]["state"] == "running":
            return "active", line
        if stages[kind]["state"] == "waiting":
            return "active", "waiting for the reviewer" if kind == "review" else "waiting for a fixer"
    if stages["merge"]["state"] == "running":
        return "active", "merging"
    return "active", run["event"].replace("_", " ")


def _stop_reason(steps: list[dict[str, Any]]) -> str:
    """Why the branch's last step stopped or waits, from its recorded evidence."""
    evidence = steps[-1]["evidence"] if steps else {}
    return str(evidence.get("error") or evidence.get("reason") or "")[:200]


def rows(coordinator: "Coordinator", project: str | None = None) -> dict[str, Any]:
    """{"tasks": [...], "totals": {planned, active, done, attention}}; queue order first."""
    from .operations import _scenario_run   # the run with its current step's adapter

    db, config = coordinator.db, coordinator.config
    with coordinator._lock:
        cards = conversation.open_run_cards(db, project)
        gone = team_names.retired(db)
        scope = " AND project=?" if project else ""
        params = (project,) if project else ()
        tasks = [dict(r) for r in db.execute(
            "SELECT * FROM work_tasks WHERE source_key GLOB 'change:*'" + scope + " ORDER BY created_utc", params)]
        for task in tasks:
            task["context"] = json.loads(task.pop("context_json") or "{}")
        # Old runs contribute stage durations and findings, but only the current run
        # supplies a snapshot and determines the branch's state.
        latest = {}
        for row in db.execute(
                "SELECT * FROM scenario_runs WHERE id IN (SELECT MAX(id) FROM scenario_runs "
                "WHERE state!='SUPERSEDED'" + scope + " GROUP BY project,subject) ORDER BY id", params):
            run = dict(row)
            run["context"] = json.loads(run.get("context_json") or "{}")
            run["snapshot"] = json.loads(run.get("snapshot_json") or "{}")
            run["decision_id"] = cards.get(run["id"])
            latest[run["project"], run["subject"]] = _scenario_run(coordinator, run)
        plans = {t["context"].get("plan") for t in tasks}
        plans.update(r["context"].get("loop_plan") for r in latest.values())
        history: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for row in db.execute(
                "SELECT r.project,r.subject,h.utc,h.event,h.tool,h.outcome,h.evidence_json "
                "FROM scenario_runs r JOIN scenario_history h ON h.run_id=r.id "
                "WHERE r.state!='SUPERSEDED'" + scope + " ORDER BY r.id,h.id", params):
            evidence = json.loads(row["evidence_json"] or "{}")
            plans.add(evidence.get("plan_id"))
            history.setdefault((row["project"], row["subject"]), []).append(
                {"utc": row["utc"], "event": row["event"], "tool": row["tool"], "outcome": row["outcome"],
                 "evidence": evidence})
        times = _plan_times(db, {plan for plan in plans if plan})

    queued_in: dict[tuple[str, str], int] = {}
    positions = {}
    for task in sorted(tasks, key=lambda t: (t["context"].get("queue") or {}).get("order", 10 ** 6)):
        track = (task["context"].get("queue") or {}).get("track")
        if task["state"] == "QUEUED" and track:
            queue = task["project"], track
            queued_in[queue] = queued_in.get(queue, 0) + 1
            positions[task["id"]] = queued_in[queue]

    # one row per branch: its newest change task speaks for it (an earlier task on the branch,
    # finished or failed, is its history; owner, 22 Nov 2026: an old L12 row said "needs you")
    newest = {(t["project"], t["branch"]): t for t in tasks}
    out, made = [], set()
    for task in tasks:
        key = (task["project"], task["branch"])
        if newest[key] is not task:
            continue
        made.add(key)
        run = latest.get(key)
        steps = history.get(key, [])
        stages = _run_stages(coordinator, run, steps, times)
        plan = task["context"].get("plan")
        span = times.get(plan or "", {})
        bot = team_names.bot_name(config, task.get("assignee") or "", gone) if task.get("assignee") else task.get("executor")
        if task["state"] == "QUEUED":
            make = _stage("planned")
        elif task["state"] in ("RUNNING", "ASSIGNED"):
            make = _stage("running" if span.get("started") else "waiting", since=span.get("started"), bot=bot,
                          bot_id=task.get("assignee"))
        else:
            # a cancelled task needs nothing from the owner (3 Dec 2026: 74 cancelled tasks each
            # showed under Needs you as "stopped before pushing; tell the Chief how to go on")
            make = _stage({"COMPLETED": "done", "CANCELLED": "cancelled"}.get(task["state"], "failed"),
                          minutes=_minutes(span.get("started"), span.get("ended")), bot=bot)
        if run is None and make["state"] != "failed" and task["context"].get("routine"):
            for later in ("review", "fix", "merge"):   # the routine's stages still ahead of it
                stages[later] = _stage("planned")
        queue = task["context"].get("queue") or {}
        track = queue.get("track")
        position = positions.get(task["id"])
        fixer = team_names.bot_name(config, (run or {}).get("context", {}).get("loop_bot") or "", gone) if run else None
        tone, line = _status(task, run, stages, position, fixer if stages["fix"]["state"] == "running" else bot,
                             _stop_reason(steps))
        out.append({"branch": task["branch"], "project": task["project"], "title": task.get("instruction") or task["title"],
                    "track": track, "order": queue.get("order"), "routine": task["context"].get("routine"),
                    "state": tone, "status": line, "stages": {"make": make, **stages},
                    "in_routine": run is not None, "updated": (run or task)["updated_utc"]})
    for key, run in latest.items():
        if key in made:
            continue
        steps = history.get(key, [])
        stages = _run_stages(coordinator, run, steps, times)
        fixer = team_names.bot_name(config, run["context"].get("loop_bot") or "", gone) if run["context"].get("loop_bot") else None
        tone, line = _status(None, run, stages, None, fixer, _stop_reason(steps))
        out.append({"branch": run["subject"], "project": run["project"], "title": "", "track": None, "order": None,
                    "routine": run["scenario"], "state": tone, "status": line,
                    "stages": {"make": _stage("none"), **stages}, "in_routine": True, "updated": run["updated_utc"]})
    # what needs the owner, then work under way, then the queue in its order, then what is done
    group = {"attention": 0, "active": 1, "planned": 2, "done": 3}
    out.sort(key=lambda r: (group[r["state"]], r["order"] is None, r["order"] if r["order"] is not None else 0,
                            r["updated"] or ""))
    totals = {k: sum(1 for r in out if r["state"] == k) for k in ("planned", "active", "done", "attention")}
    return {"tasks": out, "totals": totals}
