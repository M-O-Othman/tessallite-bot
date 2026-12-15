"""Read a local Git snapshot for a wizard draft without starting a routine or worker."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .config import Config
from .roles import can_fix


def choices(config: Config) -> dict[str, list[str]]:
    return {project: [s.name for s in config.scenarios.values() if project in s.projects]
            for project in config.repositories}


def rehearse(config: Config, project: str, routine: str) -> dict[str, Any]:
    if project not in config.repositories or (routine and routine not in choices(config)[project]):
        return {"ok": False, "issues": ["Select a project and a routine assigned to that project."]}
    scenario = config.scenarios.get(routine)
    repository = config.repositories[project]
    branch = (scenario and scenario.integration_branch) or repository.base_branch
    issues = []
    steps = []
    needs_fixer = False
    if scenario:
        if not scenario.enabled:
            issues.append(f"{routine} is disabled in the configuration.")
        for event in dict.fromkeys([scenario.start_event, *scenario.steps]):
            step = scenario.steps[event]
            tool = config.tools.get(step.tool)
            if not tool or not tool.enabled or (tool.projects and project not in tool.projects):
                issues.append(f"Check the tool {step.tool} for {event} on {project}.")
            elif tool.adapter == "fixer_bot":
                needs_fixer = True
            steps.append({"event": event, "task": step.task, "tool": step.tool,
                          "outcomes": step.outcomes})
    checks = []
    for machine in config.enabled_machines():
        checkout = config.checkout(machine, project)
        if not machine.local or not checkout:
            continue
        path = Path(checkout).expanduser()
        check = {"machine": machine.name, "issues": [], "workers": []}
        checks.append(check)
        if not (path / ".git").exists():
            check["issues"].append(f"Under Machines, set the {project} checkout to a Git working tree.")
            continue
        try:
            check.update(_snapshot(config, path, branch, repository.allowed_remotes))
        except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
            check["issues"].append(str(exc) if isinstance(exc, ValueError) else "Check Git availability and checkout access.")
            continue
        for bot in config.operators.values():
            if bot.machine != machine.name:
                continue
            harness = config.operator_harness(bot)
            search_path = os.pathsep.join([*(str(Path(folder).expanduser()) for folder in machine.path_prepend),
                                           os.environ.get("PATH", os.defpath)])
            if harness and harness in machine.agents and shutil.which(config.agent(harness).command, path=search_path):
                check["workers"].append({"name": bot.display_name, "harness": harness, "fixer": can_fix(config, bot)})
        if not check["workers"]:
            check["issues"].append("Assign a Bot with an installed harness on this machine.")
    if not checks:
        issues.append(f"Under Machines, add a local checkout for {project} on an enabled machine.")
    if needs_fixer and not any(w["fixer"] for c in checks for w in c["workers"]):
        issues.append("This routine needs a Bot with permission to fix code.")
    return {"ok": not issues and any(not c["issues"] for c in checks), "issues": issues,
            "checks": checks, "steps": steps, "branch": branch or "HEAD"}


def _snapshot(config: Config, path: Path, branch: str | None, allowed: tuple[str, ...]) -> dict[str, Any]:
    def git(*args: str) -> bytes:
        result = subprocess.run(["git", "--no-optional-locks", "-C", str(path), *args],
                                env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""},
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=config.dispatch.remote_command_timeout)
        return result.stdout.strip() if not result.returncode else b""

    if config.worker.verify_remote_before_run and allowed:
        if git("remote", "get-url", "origin").decode(errors="replace") not in allowed:
            raise ValueError("Check the project remote and the checkout’s origin. They do not match.")
    refs = [f"refs/remotes/origin/{branch}", f"refs/heads/{branch}"] if branch else ["HEAD"]
    for ref in refs:
        sha = git("rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").decode()
        if sha:
            entries = git("ls-tree", "-z", sha)
            if not entries:
                raise ValueError("Choose a readable commit with tracked files.")
            return {"sha": sha, "ref": ref, "entries": entries.count(b"\0")}
    raise ValueError(f"Choose a checkout containing a commit on {branch or 'HEAD'}.")
