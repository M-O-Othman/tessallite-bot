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

from . import team_names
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


def _plan_times(db) -> dict[str, dict[str, str]]:
    """plan id -> when its first job started and its last job ended."""
    times: dict[str, dict[str, str]] = {}
    for row in db.execute("SELECT plan_id, kind, MIN(utc) AS first, MAX(utc) AS last FROM events "
                          f"WHERE plan_id IS NOT NULL AND kind IN ('job_started', {','.join('?' * len(ENDED))}) "
                          "GROUP BY plan_id, kind", ENDED):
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
        gone = team_names.retired(db)
        times = _plan_times(db)
        tasks = [dict(r) for r in db.execute(
            "SELECT * FROM work_tasks WHERE source_key LIKE 'change:%' AND (? IS NULL OR project = ?) "
            "ORDER BY created_utc", (project, project))]
        runs = [dict(r) for r in db.execute(
            "SELECT * FROM scenario_runs WHERE state != 'SUPERSEDED' AND (? IS NULL OR project = ?) ORDER BY id",
            (project, project))]
        history: dict[int, list[dict[str, Any]]] = {}
        for row in db.execute("SELECT run_id, utc, event, tool, outcome, evidence_json FROM scenario_history ORDER BY id"):
            history.setdefault(row["run_id"], []).append(
                {"utc": row["utc"], "event": row["event"], "tool": row["tool"], "outcome": row["outcome"],
                 "evidence": json.loads(row["evidence_json"] or "{}")})
    for task in tasks:
        task["context"] = json.loads(task.pop("context_json") or "{}")
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    all_runs: dict[tuple[str, str], list[int]] = {}
    for run in runs:
        run["context"] = json.loads(run.get("context_json") or "{}")
        run["snapshot"] = json.loads(run.get("snapshot_json") or "{}")
        key = (run["project"], run["subject"])
        latest[key] = _scenario_run(coordinator, run)
        all_runs.setdefault(key, []).append(run["id"])

    queued_in: dict[str, list[str]] = {}
    for task in sorted(tasks, key=lambda t: (t["context"].get("queue") or {}).get("order", 10 ** 6)):
        track = (task["context"].get("queue") or {}).get("track")
        if task["state"] == "QUEUED" and track:
            queued_in.setdefault(track, []).append(task["id"])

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
        steps = [s for rid in all_runs.get(key, []) for s in history.get(rid, [])]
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
        position = queued_in.get(track, []).index(task["id"]) + 1 if task["id"] in queued_in.get(track, []) else None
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
        steps = [s for rid in all_runs.get(key, []) for s in history.get(rid, [])]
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
