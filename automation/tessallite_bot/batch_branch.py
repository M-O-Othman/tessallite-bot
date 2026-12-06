"""Converged lanes merge together on a batch branch, then land in the integration branch at once.

Owner, 24 Nov 2026 (docs/decisions/questions/questions_batch-merge.md): batch merging is "to
save time by merging the lanes queued for merging together before merging them into integration
work".  With ``merge_in_batches`` in a routine's policy:

* a converged lane's merge step merges it into the batch branch (``<integration branch>`` plus
  ``batch_branch_suffix`` from data/loop_prompts.toml), whatever the integration branch's trust,
  so lanes join while the integration branch is still under review or fix.  The batch branch is
  created from the integration branch's tip.  The Chief of Staff attends each merge as before;
* the batch **lands** when the integration branch is trusted at its tip and no lane merge into
  the batch is queued, running or waiting for the owner (the whole batch waits, owner Q2/Q3).
  One landing run merges the batch branch into the integration branch: a fast-forward when the
  integration branch did not move, otherwise a merge the Chief attends.  The batch branch is
  then deleted and one integration review covers every lane of the batch;
* while a landing run is open no lane merges into the batch branch; the next lanes start a new
  batch after it lands.

The batch (its branch, lanes and tip) lives in the conversation state under
``batch:<scenario>:<project>``, so a restart keeps it.
"""
from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from . import conversation, loop_git, scenario_runs

if TYPE_CHECKING:
    from .coordinator import Coordinator
    from .scenario_defs import ScenarioDefinition

__all__ = ["enabled", "name", "merge_target", "lanes", "note_lane", "landing_run", "should_land", "enqueue_landing", "landed"]


def _settings() -> dict[str, Any]:
    from . import loop_adapters   # loop_adapters imports the merge modules: imported when used
    return loop_adapters.settings()


def enabled(scenario: "ScenarioDefinition | None") -> bool:
    return bool(scenario and scenario.integration_branch and scenario.policy and scenario.policy.merge_in_batches)


def name(scenario: "ScenarioDefinition") -> str:
    """The routine's batch branch."""
    return f"{scenario.integration_branch}{_settings()['batch_branch_suffix']}"


def merge_target(scenario: "ScenarioDefinition", branch: str) -> tuple[str, str | None, bool]:
    """Where a merge step merges ``branch``: (target, branch a new target starts from, landing).
    Without batches every branch merges into the integration branch."""
    if not enabled(scenario):
        return scenario.integration_branch, None, False
    if branch == name(scenario):
        return scenario.integration_branch, None, True
    return name(scenario), scenario.integration_branch, False


def _key(scenario: "ScenarioDefinition", project: str) -> str:
    return f"batch:{scenario.name}:{project}"


def _load(coordinator: "Coordinator", scenario: "ScenarioDefinition", project: str) -> dict[str, Any]:
    with coordinator._lock:
        raw = conversation.state_get(coordinator.db, _key(scenario, project))
    return json.loads(raw) if raw else {"lanes": [], "tip": None}


def _save(coordinator: "Coordinator", scenario: "ScenarioDefinition", project: str, batch: dict[str, Any] | None) -> None:
    with coordinator._lock:
        conversation.state_set(coordinator.db, _key(scenario, project), json.dumps(batch) if batch else None)
        coordinator.db.commit()


def lanes(coordinator: "Coordinator", scenario: "ScenarioDefinition", project: str) -> list[str]:
    """The lanes merged into the batch branch and not landed yet."""
    return list(_load(coordinator, scenario, project)["lanes"])


def note_lane(coordinator: "Coordinator", scenario: "ScenarioDefinition", project: str, *,
              branch: str, merged_sha: str) -> None:
    """A lane merged into the batch branch, which is now at ``merged_sha``."""
    batch = _load(coordinator, scenario, project)
    if branch not in batch["lanes"]:
        batch["lanes"].append(branch)
    batch["tip"] = merged_sha
    _save(coordinator, scenario, project, batch)
    landing = landing_run(coordinator, scenario, project)
    if landing and landing["state"] == "QUEUED":
        # a landing still waiting for the integration branch's trust takes the lane with it
        # (owner, 6 Dec 2026: merge all candidates together); it lands the batch's new tip
        scenario_runs.note(coordinator, landing["id"], {"head_sha": merged_sha, "batch_lanes": batch["lanes"]})


def landing_run(coordinator: "Coordinator", scenario: "ScenarioDefinition", project: str) -> dict[str, Any] | None:
    """The open run that lands the batch branch, if there is one."""
    with coordinator._lock:
        row = coordinator.db.execute(
            "SELECT id, state FROM scenario_runs WHERE scenario = ? AND project = ? AND subject = ? "
            "AND state IN ('QUEUED','RUNNING','PAUSED')", (scenario.name, project, name(scenario))).fetchone()
    return dict(row) if row else None


def should_land(coordinator: "Coordinator", scenario: "ScenarioDefinition", project: str, *,
                trusted_at_tip: bool, merge_steps: set[str], deciding_steps: set[str] = frozenset()) -> bool:
    """The batch lands now: the integration branch is trusted at its tip, the batch holds a lane,
    and no lane is about to join it: none at a merge step (queued, running, or waiting for the
    owner: the whole batch waits) and none being decided with an outcome that goes straight to a
    merge (queued or running; one paused for the owner's answer does not hold the batch)."""
    if not trusted_at_tip or not lanes(coordinator, scenario, project) or landing_run(coordinator, scenario, project):
        return False
    lane_states = (("('QUEUED','RUNNING','PAUSED')", set(merge_steps)), ("('QUEUED','RUNNING')", set(deciding_steps)))
    with coordinator._lock:
        for states, steps in lane_states:
            if steps and coordinator.db.execute(
                    f"SELECT 1 FROM scenario_runs WHERE scenario = ? AND project = ? AND subject NOT IN (?, ?) "
                    f"AND state IN {states} AND event IN ({','.join('?' * len(steps))}) LIMIT 1",
                    (scenario.name, project, name(scenario), scenario.integration_branch, *sorted(steps))).fetchone():
                return False
    return True


def enqueue_landing(coordinator: "Coordinator", scenario: "ScenarioDefinition", project: str,
                    merge_step: str) -> dict[str, Any]:
    """Queue the run that merges the batch branch into the integration branch."""
    batch = _load(coordinator, scenario, project)
    return scenario_runs.enqueue(coordinator, scenario.name, project, name(scenario), sha=batch["tip"],
                                 start_event=merge_step,
                                 context={"head_sha": batch["tip"], "batch_lanes": batch["lanes"],
                                          "enrolled_by": "the merge batch is ready to land"})


def landed(coordinator: "Coordinator", scenario: "ScenarioDefinition", project: str) -> list[str]:
    """The batch branch merged into the integration branch: it is deleted (only while it is
    still at the landed tip) and a new batch starts.  Returns the batch's lanes."""
    batch = _load(coordinator, scenario, project)
    if batch["tip"]:
        repo = loop_git.local_checkout(coordinator.config, project)
        loop_git.delete_branch(repo, name(scenario), batch["tip"])
    _save(coordinator, scenario, project, None)
    return list(batch["lanes"])
