"""A lane that keeps going round fix and review gives up its place (owner, 3 Dec 2026: "sending
the looping lanes to the end of the critical / high queue to prevent blockage", "with special
marker").

This is not a round cap: the lane keeps its branch, its findings and its run, and goes on from the
same fix step when its turn comes again.  On a loop pass where no place under the fixer cap is free
and a queued change waits, a lane's run that waits at a fix step after ``yield_after_fix_rounds``
fix decisions (since it last came back) is set aside.  Its run keeps its step and context and gains
the ``behind_queue`` mark: no claim takes it and it holds no place under the cap.  A queue item
marked ``yield_marker`` goes to the end of the lane's group in the queue: the front items of its
stage (the CRITICAL/HIGH lanes are queued at the front), or the end of the stage for an ordinary
item.  When that item's turn comes, the mark is removed and the run goes on.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Callable

from . import conversation, events, loop_adapters, task_ledger, yield_history

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["MARK", "KIND", "HISTORY", "behind", "fix_events_of", "set_aside_subjects", "set_aside", "release"]

MARK = "behind_queue"   # run context: {"task": the queue item, "rounds": n, "marker": ..., "utc": when}
KIND = "yield"          # change task context "kind": the queue place of a set-aside run
SINCE = "yield_since"   # run context: when the run last came back; rounds are counted after it
HISTORY = "yield_history"   # run context: what worked, was tried and failed before it was set aside


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def behind(context: dict[str, Any] | None) -> bool:
    """The run waits behind the queue: no claim may take it."""
    return bool((context or {}).get(MARK))


def fix_events_of(coordinator: "Coordinator", scenario: Any) -> list[str]:
    tools = coordinator.config.tools
    return [event for event, step in scenario.steps.items()
            if step.tool in tools and tools[step.tool].adapter == "fixer_bot"]


def set_aside_subjects(coordinator: "Coordinator", scenario: str, project: str) -> set[str]:
    with coordinator._lock:
        return {row["subject"] for row in coordinator.db.execute(
            "SELECT subject FROM scenario_runs WHERE scenario = ? AND project = ? AND state = 'QUEUED' "
            f"AND json_extract(context_json, '$.{MARK}') IS NOT NULL", (scenario, project))}


def _end_order(lanes: list[dict[str, Any]], task: dict[str, Any], stage: Callable[[dict[str, Any]], int]) -> int:
    """The order after the last item of the task's group: front items or ordinary ones, same stage."""
    front = int(task["context"]["queue"]["order"]) < 0
    orders = [int(t["context"]["queue"]["order"]) for t in lanes
              if stage(t) == stage(task) and (int(t["context"]["queue"]["order"]) < 0) == front]
    return max(orders) + 1


def set_aside(coordinator: "Coordinator", scenario: Any, project: str, lanes: list[dict[str, Any]],
              stage: Callable[[dict[str, Any]], int]) -> list[str]:
    """Set aside every lane run that waits at a fix step after the configured fix rounds; the
    branches set aside.  ``lanes``: the routine's queued change tasks, ``stage`` their stage."""
    cfg = loop_adapters.settings()
    rounds_needed, marker = int(cfg["yield_after_fix_rounds"]), str(cfg["yield_marker"])
    fix_events = fix_events_of(coordinator, scenario)
    if rounds_needed <= 0 or not fix_events:
        return []
    marks = ",".join("?" * len(fix_events))
    moved = []
    with coordinator._lock:
        db = coordinator.db
        runs = db.execute(
            f"SELECT id, subject, context_json FROM scenario_runs WHERE scenario = ? AND project = ? "
            f"AND state = 'QUEUED' AND event IN ({marks}) AND subject != ?",
            (scenario.name, project, *fix_events, scenario.integration_branch or "")).fetchall()
        for run in runs:
            context = json.loads(run["context_json"] or "{}")
            if behind(context):
                continue
            rounds = db.execute(
                f"SELECT COUNT(*) FROM scenario_history WHERE run_id = ? AND next_event IN ({marks}) AND utc > ?",
                (run["id"], *fix_events, context.get(SINCE, ""))).fetchone()[0]
            placed = [t for t in lanes if t["branch"] == run["subject"] and (t["context"].get("queue") or {})]
            if rounds < rounds_needed or not placed:
                continue   # a branch that never came from the queue has no place in it to go back to
            lane, now = placed[-1], _now()
            history = yield_history.build(db, run["id"], rounds, rounds_needed)
            queue = {**lane["context"]["queue"], "order": _end_order(lanes, lane, stage), "marker": marker}
            item = task_ledger.create(
                db, title=f"[{marker}] {run['subject']}: back in the queue after {rounds} fix rounds",
                project=project, owner=coordinator.config.chief.display_name, source_type="bot",
                source_key=f"change:{KIND}:{run['id']}:{now}", branch=run["subject"],
                instruction=lane.get("instruction") or lane["title"],
                context={"kind": KIND, "run_id": run["id"], "routine": scenario.name, "queue": queue,
                         "rounds": rounds, "history": history},
                next_action="Goes on from its fix step when its turn comes")
            context[MARK] = {"task": item["id"], "rounds": rounds, "marker": marker, "utc": now}
            context[HISTORY] = history   # the next fix prompts carry it (loop_adapters.start_fix)
            updated = db.execute("UPDATE scenario_runs SET context_json = ?, updated_utc = ? "
                                 "WHERE id = ? AND state = 'QUEUED'",
                                 (json.dumps(context, sort_keys=True), now, run["id"]))
            if updated.rowcount != 1:   # claimed meanwhile: it goes on, and its queue item is not needed
                task_ledger.change(db, item["id"], state="CANCELLED", actor="Chief of Staff")
                continue
            lanes.append(item)
            conversation.append(db, project, "chief",
                                f"**Alert: {run['subject']} exceeded the maximum review rounds** ({rounds} fix rounds "
                                f"without converging; the limit is {rounds_needed}). It goes to the back of its queue "
                                f"group, marked **{marker}**, so waiting lanes can start. It keeps its branch and "
                                "findings, and goes on from its fix step when its turn comes, with this history:\n\n"
                                + (history or "No review was recorded."),
                                details={"run_id": run["id"], "rounds": rounds, "limit": rounds_needed})
            events.record(db, "lane_yielded", repository=project, branch=run["subject"], run_id=run["id"],
                          rounds=rounds, limit=rounds_needed, marker=marker)
            moved.append(run["subject"])
        db.commit()
    return moved


def release(coordinator: "Coordinator", task: dict[str, Any]) -> bool:
    """The set-aside run's turn has come: its mark is removed and it goes on; True if it did."""
    run_id, now = task["context"].get("run_id"), _now()
    with coordinator._lock:
        db = coordinator.db
        row = db.execute("SELECT state, subject, project, context_json FROM scenario_runs WHERE id = ?",
                         (run_id,)).fetchone()
        context = json.loads(row["context_json"] or "{}") if row else {}
        mine = bool(row and (context.get(MARK) or {}).get("task") == task["id"])
        if mine:
            context.pop(MARK, None)
            context[SINCE] = now
            db.execute("UPDATE scenario_runs SET context_json = ?, updated_utc = ? WHERE id = ?",
                       (json.dumps(context, sort_keys=True), now, run_id))
            conversation.append(db, row["project"], "chief",
                                f"**{row['subject']}** is back from the end of the queue and goes on from its fix step.")
        task_ledger.change(db, task["id"], state="COMPLETED", outcome="resumed" if mine else "not_needed",
                           completion="Back at its fix step" if mine else "Its run no longer waits behind the queue",
                           evidence={"run_id": run_id, "run_state": row["state"] if row else None},
                           actor="Chief of Staff")
        db.commit()
    return mine and row["state"] == "QUEUED"
