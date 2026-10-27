"""One way to check and save a routine, for the Automation page and the Chief of Staff.

A routine definition arrives as JSON (``describe_scenario`` form: steps as a list of
``{event, task, tool, outcomes}``).  ``check`` builds the configuration table, runs the
same loader the service starts with, and returns the routine as the loader understood it;
``save`` writes it through the validated, backed-up configuration save.  Nothing here
starts a routine: a saved routine is switched off until the owner switches it on.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from . import config_store
from .models import ConfigError
from .scenario_defs import IDENTIFIER, describe_scenario
from .tool_registry import ADAPTER_OUTCOMES, OPTIONAL_OUTCOMES

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["check", "save", "catalogue", "MAX_STEPS"]

MAX_STEPS = 100
_FIELDS = ("task", "tool", "outcomes", "required_evidence")


def _table(definition: dict[str, Any]) -> dict[str, Any]:
    """The ``[scenarios.<id>]`` table for a definition; refuses malformed shapes."""
    if not isinstance(definition, dict):
        raise ConfigError("a routine must be an object")
    raw_steps = definition.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        raise ConfigError("a routine needs at least one step")
    if len(raw_steps) > MAX_STEPS:
        raise ConfigError(f"a routine may have at most {MAX_STEPS} steps")
    steps: dict[str, Any] = {}
    for item in raw_steps:
        event = item.get("event") if isinstance(item, dict) else None
        if not isinstance(event, str) or not IDENTIFIER.fullmatch(event):
            raise ConfigError("every step needs a name of letters, digits, - or _")
        if event in steps:
            raise ConfigError(f"two steps are both called {event}")
        steps[event] = {key: item.get(key) for key in _FIELDS if item.get(key) not in (None, {}, "")}
    table: dict[str, Any] = {
        "enabled": bool(definition.get("enabled", True)),
        "projects": list(definition.get("projects") or []),
        "description": str(definition.get("description") or ""),
        "start_event": definition.get("start_event"),
        "steps": steps,
    }
    if definition.get("integration_branch"):
        table["integration_branch"] = definition["integration_branch"]
    if definition.get("policy"):
        table["policy"] = definition["policy"]
    if definition.get("max_fixers") is not None:
        table["max_fixers"] = definition["max_fixers"]
    return table


def _candidate(coordinator: "Coordinator", routine_id: str, definition: dict[str, Any]) -> tuple[str, str]:
    if not isinstance(routine_id, str) or not IDENTIFIER.fullmatch(routine_id):
        raise ConfigError("a routine name uses letters, digits, - or _ and starts with a letter")
    text = coordinator.config.source.read_text(encoding="utf-8")
    return text, config_store.replace_table(text, ("scenarios", routine_id), _table(definition))


def check(coordinator: "Coordinator", routine_id: str, definition: dict[str, Any]) -> dict[str, Any]:
    """The routine as the loader reads it, or ``ConfigError`` saying what is wrong."""
    _, candidate = _candidate(coordinator, routine_id, definition)
    config = config_store.validate_text(candidate, coordinator.config.source)
    return describe_scenario(config.scenarios[routine_id])


def save(coordinator: "Coordinator", routine_id: str, definition: dict[str, Any]) -> dict[str, Any]:
    with coordinator._lock:  # read, change and save as one step
        _, candidate = _candidate(coordinator, routine_id, definition)
        outcome = config_store.save_text(coordinator, candidate, f"routine-{routine_id}")
    return {"definition": describe_scenario(coordinator.config.scenarios[routine_id]),
            "backup": outcome["backup"]}


def catalogue(coordinator: "Coordinator", project: str | None) -> dict[str, Any]:
    """What a routine can be built from: tools with the outcomes they report, and Bots."""
    cfg = coordinator.config
    tools = []
    for tool in cfg.tools.values():
        if project and tool.projects and project not in tool.projects:
            continue
        tools.append({
            "id": tool.name, "label": tool.label, "adapter": tool.adapter, "enabled": tool.enabled,
            "description": tool.description,
            # a Chief of Staff step names its own outcomes; the others report fixed ones
            "outcomes": list(ADAPTER_OUTCOMES.get(tool.adapter, ())),
            "optional_outcomes": list(OPTIONAL_OUTCOMES.get(tool.adapter, ())),
        })
    return {"tools": tools, "projects": sorted(cfg.repositories),
            "terminals": {"$done": "Done", "$blocked": "Stopped", "$pause": "Paused"}}
