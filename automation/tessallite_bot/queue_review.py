"""A queued full review of a routine's integration branch (owner, 27 Nov 2026: "queue a task for
full review of integration-work at the end of the current loop, and add phase 3 to the queue to
run after it").

A review item waits in the change queue like a change (``change_requests.queue``).  When its
turn comes it makes no branch and takes no fixer: once the integration branch has no run of its
own (a merge's review finishes first), a new run of the branch starts at the routine's
integration review step with ``full_review`` set.  That run reviews the whole branch from its
fork point on the base branch instead of from its last trusted commit
(``loop_adapters.start_review``), then goes through the routine's own fix and review rounds.
The item is finished when the run is DONE, so changes queued behind it start only then.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from . import conversation, loop_git, scenario_runs, task_ledger
from .models import ConfigError

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["REVIEW", "STOPPED", "start", "follow", "finished"]

REVIEW = "review"
STOPPED = {"BLOCKED", "FAILED", "STOPPED", "SUPERSEDED"}


def start(coordinator: "Coordinator", project: str, scenario: Any, task: dict[str, Any]) -> bool:
    """Start the review run now if the integration branch is free; False while it waits."""
    branch = scenario.integration_branch
    if branch in scenario_runs.active_subjects(coordinator, scenario.name, project):
        return False   # the integration branch's current review or merge goes first
    focus = str((task["context"].get("review") or {}).get("focus") or "").strip()
    try:
        start_event = scenario.policy.integration_start_event if scenario.policy else ""
        if not start_event:
            raise ConfigError(f"the {scenario.name} routine has no integration review step")
        repo = loop_git.local_checkout(coordinator.config, project)
        loop_git.fetch(repo)
        sha = loop_git.remote_sha(repo, branch)
        if sha is None:
            raise ConfigError(f"branch {branch} is not on origin")
        run = scenario_runs.enqueue(coordinator, scenario.name, project, branch, sha=sha, start_event=start_event,
                                    context={"enrolled_by": "queue", "full_review": True,
                                             "review_goal": focus, "review_task": task["id"]})
    except ConfigError as exc:
        with coordinator._lock:
            task_ledger.change(coordinator.db, task["id"], state="BLOCKED",
                               blocker=f"could not start: {exc}"[:400], actor="Chief of Staff")
            conversation.append(coordinator.db, project, "chief",
                                f"The queued full review of **{branch}** could not start: {exc}. "
                                "The changes queued after it wait.")
            coordinator.db.commit()
        return False
    with coordinator._lock:
        task_ledger.set_context(coordinator.db, task["id"], {**task["context"], "review_run": run["id"]})
        task_ledger.change(coordinator.db, task["id"], state="RUNNING", progress=f"Review run #{run['id']}",
                           next_action="Reviewed and fixed in the routine until it is trusted",
                           actor="Chief of Staff")
        conversation.append(coordinator.db, project, "chief",
                            f"Next in the queue: a full review of **{branch}** at {sha[:12]}, from where it "
                            f"left the base branch. The changes queued after it start once it is trusted.")
        coordinator.db.commit()
    return True


def follow(coordinator: "Coordinator", task: dict[str, Any]) -> bool:
    """Close a running review item whose run ended; True when it was closed."""
    run_id = task["context"].get("review_run")
    try:
        run = scenario_runs.get(coordinator, int(run_id))
    except (ConfigError, TypeError, ValueError):
        run = {"state": "STOPPED", "id": run_id}
    state = run["state"]
    if state != "DONE" and state not in STOPPED:
        return False
    branch = task["branch"]
    with coordinator._lock:
        if state == "DONE":
            task_ledger.change(coordinator.db, task["id"], state="COMPLETED", outcome="trusted",
                               completion=f"Review run #{run['id']} trusted {branch}",
                               evidence={"review_run": run["id"]}, actor="Chief of Staff")
            conversation.append(coordinator.db, task["project"], "chief",
                                f"The full review of **{branch}** is finished and the branch is trusted. "
                                "The changes queued after it can start.")
        else:
            task_ledger.change(coordinator.db, task["id"], state="BLOCKED",
                               blocker=f"review run #{run['id']} ended {state}", actor="Chief of Staff")
            conversation.append(coordinator.db, task["project"], "chief",
                                f"The full review of **{branch}** stopped ({state}). The changes queued after "
                                "it wait until you queue the review again.")
        coordinator.db.commit()
    return True


def finished(coordinator: "Coordinator", task: dict[str, Any]) -> bool:
    """A review item counts as done for the queue only when its run is DONE."""
    if task["state"] != "COMPLETED":
        return False
    try:
        return scenario_runs.get(coordinator, int(task["context"]["review_run"]))["state"] == "DONE"
    except (ConfigError, KeyError, TypeError, ValueError):
        return False
