"""Declarative, project-scoped scenarios: Event → Task → Tool → Outcomes.

A scenario contains no executable code. An outcome names the event to emit next;
cycles are intentional. No scenario is enabled implicitly.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .models import ConfigError

IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
TERMINALS = frozenset({"$done", "$blocked", "$pause"})


@dataclass(frozen=True)
class ScenarioStep:
    event: str
    task: str
    tool: str
    outcomes: dict[str, str]


@dataclass(frozen=True)
class ScenarioDefinition:
    name: str
    enabled: bool
    projects: tuple[str, ...]
    start_event: str
    steps: dict[str, ScenarioStep]
    description: str = ""
    integration_branch: str | None = None


def parse_scenarios(raw: dict[str, Any]) -> dict[str, ScenarioDefinition]:
    """Fail closed on broken links rather than silently skipping a scenario step."""
    if not isinstance(raw, dict):
        raise ConfigError("[scenarios] must be a table")
    definitions: dict[str, ScenarioDefinition] = {}
    for name, node in raw.items():
        where = f"scenarios.{name}"
        if not IDENTIFIER.fullmatch(name):
            raise ConfigError(f"[{where}] has an invalid scenario id")
        if not isinstance(node, dict):
            raise ConfigError(f"[{where}] must be a table")
        enabled = node.get("enabled", False)
        if not isinstance(enabled, bool):
            raise ConfigError(f"[{where}].enabled must be true or false")
        projects = node.get("projects") or []
        if not isinstance(projects, list) or any(not isinstance(p, str) or not p.strip() for p in projects):
            raise ConfigError(f"[{where}].projects must be a list of repository ids")
        if enabled and not projects:
            raise ConfigError(f"[{where}] must opt in to at least one project to be enabled")
        if len(set(projects)) != len(projects):
            raise ConfigError(f"[{where}].projects contains duplicates")
        steps_raw = node.get("steps") or {}
        if not isinstance(steps_raw, dict) or not steps_raw:
            raise ConfigError(f"[{where}].steps must declare at least one event/task/tool/outcome")
        steps: dict[str, ScenarioStep] = {}
        for event, step in steps_raw.items():
            ref = f"{where}.steps.{event}"
            if not IDENTIFIER.fullmatch(event) or not isinstance(step, dict):
                raise ConfigError(f"[{ref}] must be an event-named table")
            task = step.get("task")
            tool = step.get("tool")
            outcomes = step.get("outcomes")
            if not isinstance(task, str) or not task.strip():
                raise ConfigError(f"[{ref}].task must describe the work")
            if not isinstance(tool, str) or not IDENTIFIER.fullmatch(tool):
                raise ConfigError(f"[{ref}].tool must name an installed tool adapter")
            if not isinstance(outcomes, dict) or not outcomes:
                raise ConfigError(f"[{ref}].outcomes must link named outcomes to next events")
            checked = {}
            for result, destination in outcomes.items():
                if not isinstance(result, str) or not IDENTIFIER.fullmatch(result):
                    raise ConfigError(f"[{ref}] has an invalid outcome label")
                if not isinstance(destination, str) or (
                    destination not in TERMINALS and not IDENTIFIER.fullmatch(destination)
                ):
                    raise ConfigError(f"[{ref}].outcomes.{result} is not an event or terminal")
                checked[result] = destination
            steps[event] = ScenarioStep(event, task.strip(), tool, checked)
        start = node.get("start_event")
        if not isinstance(start, str) or start not in steps:
            raise ConfigError(f"[{where}].start_event must match a step's event")
        for step in steps.values():
            for outcome, target in step.outcomes.items():
                if target not in TERMINALS and target not in steps:
                    raise ConfigError(f"[{where}] {step.event}.{outcome} leads to missing event {target!r}")
        integration = node.get("integration_branch")
        if integration is not None and (not isinstance(integration, str) or not integration.strip()):
            raise ConfigError(f"[{where}].integration_branch must be a branch name or omitted")
        definitions[name] = ScenarioDefinition(
            name=name, enabled=enabled, projects=tuple(projects),
            start_event=start, steps=steps,
            description=str(node.get("description") or ""),
            integration_branch=integration,
        )
    return definitions


def describe_scenario(scenario: ScenarioDefinition) -> dict[str, Any]:
    """JSON form used by the one-screen scenario editor and the operations UI."""
    return {
        "id": scenario.name, "name": scenario.name,
        "enabled": scenario.enabled, "projects": list(scenario.projects),
        "start_event": scenario.start_event, "description": scenario.description,
        "integration_branch": scenario.integration_branch,
        "steps": [
            {"event": step.event, "task": step.task, "tool": step.tool, "outcomes": dict(step.outcomes)}
            for step in scenario.steps.values()
        ],
    }
