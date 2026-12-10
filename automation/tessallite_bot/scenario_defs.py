"""Declarative, project-scoped scenarios: Event → Task → Tool → Outcomes.

A scenario contains no executable code. An outcome names the event to emit next;
cycles are intentional. No scenario is enabled implicitly.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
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
    # For each outcome, a list of required evidence paths (e.g. tests.passed).
    required_evidence: dict[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class ScenarioDefinition:
    name: str
    enabled: bool
    projects: tuple[str, ...]
    start_event: str
    steps: dict[str, ScenarioStep]
    description: str = ""
    integration_branch: str | None = None
    policy: "ScenarioPolicy | None" = None
    max_fixers: int | None = None   # Bots fixing at once for this routine; None = every free Bot


@dataclass(frozen=True)
class ScenarioPolicy:
    """Owner-configured decision rules; the loop driver enforces them, the AI cannot override them.

    Outcome names refer to the scenario's own declared outcomes, so each
    scenario defines its own vocabulary and rules.
    """
    blocking_severities: tuple[str, ...] = ()
    minor_severities: tuple[str, ...] = ()
    approving_outcomes: tuple[str, ...] = ()   # refused while any blocking finding exists
    clean_outcomes: tuple[str, ...] = ()       # refused while any finding exists
    waiver_outcomes: tuple[str, ...] = ()      # no blocking finding, and a written reason
    trust_outcomes: tuple[str, ...] = ()       # mark the integration branch trusted
    fallback_outcome: str = ""                 # used when a decision breaks a rule
    integration_start_event: str = ""          # where a run for the integration branch starts
    merge_requires_trusted_integration: bool = True
    # every ready branch merges while the integration review waits; one review covers the batch
    merge_in_batches: bool = False
    # false: a push to the integration branch from outside the loop is reviewed by whoever pushed
    # it; the loop trusts the new tip and merges go on (owner, 10 Dec 2026)
    review_outside_pushes: bool = True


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
            required = step.get("required_evidence") or {}
            if not isinstance(required, dict):
                raise ConfigError(f"[{ref}].required_evidence must be a table")
            checks = {}
            for outcome, paths in required.items():
                if outcome not in checked:
                    raise ConfigError(f"[{ref}].required_evidence names undeclared outcome {outcome!r}")
                if not isinstance(paths, list) or len(paths) > 32 or any(
                    not isinstance(x, str) or not re.fullmatch(
                        r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*(?:=(?:true|false))?", x
                    ) for x in paths
                ):
                    raise ConfigError(f"[{ref}].required_evidence.{outcome} must list valid evidence paths")
                checks[outcome] = tuple(paths)
            steps[event] = ScenarioStep(event, task.strip(), tool, checked, checks)
        start = node.get("start_event")
        if not isinstance(start, str) or start not in steps:
            raise ConfigError(f"[{where}].start_event must match a step's event")
        for step in steps.values():
            for outcome, target in step.outcomes.items():
                if target not in TERMINALS and target not in steps:
                    raise ConfigError(f"[{where}] {step.event}.{outcome} leads to missing event {target!r}")
        policy = _parse_policy(where, node.get("policy"), steps)
        if policy and policy.integration_start_event and not node.get("integration_branch"):
            raise ConfigError(f"[{where}.policy].integration_start_event needs an integration_branch")
        integration = node.get("integration_branch")
        if integration is not None and (not isinstance(integration, str) or not integration.strip()):
            raise ConfigError(f"[{where}].integration_branch must be a branch name or omitted")
        definitions[name] = ScenarioDefinition(
            name=name, enabled=enabled, projects=tuple(projects),
            start_event=start, steps=steps,
            description=str(node.get("description") or ""),
            integration_branch=integration,
            policy=policy,
            max_fixers=_max_fixers(node, where),
        )
    return definitions


_OUTCOME_LISTS = ("approving_outcomes", "clean_outcomes", "waiver_outcomes", "trust_outcomes")


def _parse_policy(where: str, raw: Any, steps: dict[str, ScenarioStep]) -> ScenarioPolicy | None:
    if raw is None:
        return None
    ref = f"{where}.policy"
    if not isinstance(raw, dict):
        raise ConfigError(f"[{ref}] must be a table")
    declared = {name for step in steps.values() for name in step.outcomes}

    def names(key: str, *, outcomes: bool) -> tuple[str, ...]:
        value = raw.get(key, [])
        if not isinstance(value, list) or any(not isinstance(v, str) or not v.strip() for v in value):
            raise ConfigError(f"[{ref}].{key} must be a list of names")
        if outcomes:
            unknown = [v for v in value if v not in declared]
            if unknown:
                raise ConfigError(f"[{ref}].{key} names undeclared outcome(s): {', '.join(unknown)}")
            return tuple(value)
        return tuple(v.upper() for v in value)

    fallback = raw.get("fallback_outcome", "")
    if not isinstance(fallback, str) or (fallback and fallback not in declared):
        raise ConfigError(f"[{ref}].fallback_outcome must be a declared outcome")
    start = raw.get("integration_start_event", "")
    if not isinstance(start, str) or (start and start not in steps):
        raise ConfigError(f"[{ref}].integration_start_event must match a step's event")
    gate = raw.get("merge_requires_trusted_integration", True)
    if not isinstance(gate, bool):
        raise ConfigError(f"[{ref}].merge_requires_trusted_integration must be true or false")
    batches = raw.get("merge_in_batches", False)
    if not isinstance(batches, bool):
        raise ConfigError(f"[{ref}].merge_in_batches must be true or false")
    outside = raw.get("review_outside_pushes", True)
    if not isinstance(outside, bool):
        raise ConfigError(f"[{ref}].review_outside_pushes must be true or false")
    known = {"blocking_severities", "minor_severities", "fallback_outcome",
             "integration_start_event", "merge_requires_trusted_integration", "merge_in_batches",
             "review_outside_pushes", *_OUTCOME_LISTS}
    extra = sorted(set(raw) - known)
    if extra:
        raise ConfigError(f"[{ref}] has unknown key(s): {', '.join(extra)}")
    policy = ScenarioPolicy(
        blocking_severities=names("blocking_severities", outcomes=False),
        minor_severities=names("minor_severities", outcomes=False),
        fallback_outcome=fallback,
        integration_start_event=start,
        merge_requires_trusted_integration=gate,
        merge_in_batches=batches,
        review_outside_pushes=outside,
        **{key: names(key, outcomes=True) for key in _OUTCOME_LISTS},
    )
    guarded = policy.approving_outcomes + policy.clean_outcomes + policy.waiver_outcomes
    if guarded and not policy.fallback_outcome:
        raise ConfigError(f"[{ref}] guards outcomes, so it needs a fallback_outcome")
    return policy


def policy_dict(policy: ScenarioPolicy | None) -> dict[str, Any] | None:
    if policy is None:
        return None
    return {
        "blocking_severities": list(policy.blocking_severities),
        "minor_severities": list(policy.minor_severities),
        "fallback_outcome": policy.fallback_outcome,
        "integration_start_event": policy.integration_start_event,
        "merge_requires_trusted_integration": policy.merge_requires_trusted_integration,
        "merge_in_batches": policy.merge_in_batches,
        "review_outside_pushes": policy.review_outside_pushes,
        **{key: list(getattr(policy, key)) for key in _OUTCOME_LISTS},
    }


def describe_scenario(scenario: ScenarioDefinition) -> dict[str, Any]:
    """JSON form used by the one-screen scenario editor and the operations UI."""
    return {
        "id": scenario.name, "name": scenario.name,
        "enabled": scenario.enabled, "projects": list(scenario.projects),
        "start_event": scenario.start_event, "description": scenario.description,
        "integration_branch": scenario.integration_branch,
        "policy": policy_dict(scenario.policy),
        "max_fixers": scenario.max_fixers,
        "steps": [
            {"event": step.event, "task": step.task, "tool": step.tool,
             "outcomes": dict(step.outcomes),
             "required_evidence": {key: list(paths) for key, paths in step.required_evidence.items()}}
            for step in scenario.steps.values()
        ],
    }


def _max_fixers(node: dict, where: str) -> int | None:
    value = node.get("max_fixers")
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ConfigError(f"[{where}].max_fixers must be a whole number of at least 1")
    return value
