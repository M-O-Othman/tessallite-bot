"""Queue a pushed branch in a scenario, pinned to the commit the remote shows now."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from . import loop_git, scenario_runs
from .models import ConfigError

if TYPE_CHECKING:
    from .coordinator import Coordinator


def enrol(coordinator: "Coordinator", scenario: str, project: str, branch: str,
          context: dict[str, Any] | None = None) -> dict[str, Any]:
    """Queue a branch; a paused run resumes; the integration branch starts at its own review.
    ``context`` joins a new run's context (the tests the implementing fixer named)."""
    resumed = scenario_runs.resume(coordinator, scenario, project, branch)
    if resumed is not None:
        return resumed
    repo = loop_git.local_checkout(coordinator.config, project)
    loop_git.fetch(repo)
    sha = loop_git.remote_sha(repo, branch)
    if sha is None:
        raise ConfigError(f"branch {branch!r} is not on origin; push it first")
    definition = coordinator.config.scenarios.get(scenario)
    if definition and definition.integration_branch == branch and definition.policy \
            and definition.policy.integration_start_event:
        trust = scenario_runs.trust(coordinator, scenario, project, branch)
        return scenario_runs.enqueue(coordinator, scenario, project, branch, sha=sha,
                                     start_event=definition.policy.integration_start_event,
                                     context={"enrolled_by": "chat", "review_base": trust.get("sha")})
    return scenario_runs.enqueue(coordinator, scenario, project, branch, sha=sha,
                                 context={"enrolled_by": "chat", **(context or {})})
