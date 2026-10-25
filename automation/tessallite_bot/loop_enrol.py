"""Queue a pushed branch in a scenario, pinned to the commit the remote shows now."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from . import loop_git, scenario_runs
from .models import ConfigError

if TYPE_CHECKING:
    from .coordinator import Coordinator


def enrol(coordinator: "Coordinator", scenario: str, project: str, branch: str) -> dict[str, Any]:
    repo = loop_git.local_checkout(coordinator.config, project)
    loop_git.fetch(repo)
    sha = loop_git.remote_sha(repo, branch)
    if sha is None:
        raise ConfigError(f"branch {branch!r} is not on origin; push it first")
    return scenario_runs.enqueue(coordinator, scenario, project, branch, sha=sha,
                                 context={"enrolled_by": "chat"})
