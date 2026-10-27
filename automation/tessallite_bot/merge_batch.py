"""Merging every ready branch at once, with one integration review for the whole batch.

With ``merge_in_batches`` in a routine's policy, the first merge into a trusted integration
branch opens a batch: the integration review is queued as usual, but marked open and not
started.  While it is open, the next ready branch may merge too, as long as the integration
branch is exactly where the loop's last merge left it (nothing else moved it).  When no merge
is running and no ready branch waits, the batch closes and the one review covers everything
merged since the last trusted commit.  Until that review has actually started (it may wait for
the reviewer, or for a retry after a provider error), a branch that becomes ready still joins:
the batch opens again, so the review covers it too.

The batch lives in the queued review run's context (``batch_open``, ``batch_tip``,
``batch_branches``), so a restart keeps it.
"""
from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from . import scenario_runs

if TYPE_CHECKING:
    from .coordinator import Coordinator
    from .scenario_defs import ScenarioDefinition

__all__ = ["open_batch", "note_merge", "may_merge", "close_if_done"]


def open_batch(coordinator: "Coordinator", scenario: "ScenarioDefinition", project: str,
               *, unstarted: bool = False) -> dict[str, Any] | None:
    """The integration review run holding an open batch, if there is one.

    ``unstarted`` also returns a closed batch whose review has not started yet.
    """
    policy = scenario.policy
    if not policy or not policy.integration_start_event:
        return None
    with coordinator._lock:
        row = coordinator.db.execute(
            "SELECT id, context_json FROM scenario_runs WHERE scenario = ? AND project = ? AND subject = ? "
            "AND state = 'QUEUED' AND event = ?",
            (scenario.name, project, scenario.integration_branch, policy.integration_start_event)).fetchone()
    if row is None:
        return None
    context = json.loads(row["context_json"] or "{}")
    if context.get("batch_open") or (unstarted and context.get("batch_tip")):
        return {"run_id": row["id"], "context": context}
    return None


def note_merge(coordinator: "Coordinator", scenario: "ScenarioDefinition", project: str, *,
               branch: str, merged_sha: str, start_sha: str | None) -> None:
    """A merge into the integration branch: open a batch, or add the merge to the open one."""
    batch = open_batch(coordinator, scenario, project, unstarted=True)
    if batch is not None:
        context = batch["context"]
        if context.get("batch_tip") == merged_sha:
            return   # this merge is already recorded (the outcome is handled twice)
        scenario_runs.note(coordinator, batch["run_id"], {
            "batch_open": True, "batch_tip": merged_sha,
            "batch_branches": [*context.get("batch_branches", []), branch]})
        return
    scenario_runs.enqueue(coordinator, scenario.name, project, scenario.integration_branch, sha=merged_sha,
                          start_event=scenario.policy.integration_start_event,
                          context={"enrolled_by": "loop driver after merge",
                                   # review everything the batch brings in, from the trusted commit
                                   "review_base": start_sha, "batch_open": True,
                                   "batch_tip": merged_sha, "batch_branches": [branch]})


def may_merge(coordinator: "Coordinator", scenario: "ScenarioDefinition", project: str, tip: str | None) -> bool:
    """Another branch may join the batch whose review has not started: the integration branch is
    where the batch left it."""
    batch = open_batch(coordinator, scenario, project, unstarted=True)
    return batch is not None and tip is not None and batch["context"].get("batch_tip") == tip


def close_if_done(coordinator: "Coordinator", scenario: "ScenarioDefinition", project: str, *,
                  merging: bool, waiting: bool) -> bool:
    """The batch stays open while a merge runs (``merging``) or a ready branch could join
    (``waiting``), and opens again for one while its review has not started; True when it closed."""
    batch = open_batch(coordinator, scenario, project, unstarted=True)
    if batch is None:
        return False
    keep = merging or waiting
    if keep == bool(batch["context"].get("batch_open")):
        return False
    scenario_runs.note(coordinator, batch["run_id"], {"batch_open": keep})
    return not keep
