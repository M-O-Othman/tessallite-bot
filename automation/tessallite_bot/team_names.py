"""Who is who: Bot ids and tool ids turned into the names the owner knows.

Records keep stable ids (a Bot's id, a tool's id); everything the owner or the Chief of
Staff reads names the actual team member instead: the Bot's display name, the Chief of
Staff's own name for its decisions, the fixer Bots by name for a fixer step, and the review
harness with its machine for a review step.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .config import Config

__all__ = ["bot_name", "performer", "roster", "bot_token", "CHIEF_TOKEN", "render"]

# Text the software stores (conversation lines) refers to team members by id, as tokens; the
# name is filled in each time the text is read, so a rename shows everywhere at once.
CHIEF_TOKEN = "[[chief]]"
TOKEN = re.compile(r"\[\[(chief|bot:([A-Za-z0-9_-]+))\]\]")


def bot_token(bot_id: Any) -> str:
    return f"[[bot:{bot_id}]]"


def render(config: "Config", text: str) -> str:
    """Stored text with its team tokens replaced by the current names."""
    return TOKEN.sub(lambda m: config.chief.display_name if m.group(1) == "chief"
                     else str(bot_name(config, m.group(2))), text or "")


def bot_name(config: "Config", value: Any) -> Any:
    """A Bot's display name for its id; anything else unchanged."""
    bot = config.operators.get(str(value)) if value else None
    return bot.display_name if bot else value


def _fixers(config: "Config", project: str | None) -> list[str]:
    names = []
    for bot in config.operators.values():
        machine = config.machines.get(bot.machine)
        if project and not (machine and config.checkout(machine, project)):
            continue
        names.append(bot.display_name + ("" if machine and machine.enabled else " (machine off)"))
    return sorted(names)


def performer(config: "Config", tool_id: Any, project: str | None = None) -> str:
    """Who carries out a step that uses this tool, in the owner's words."""
    tool = config.tools.get(str(tool_id)) if tool_id else None
    if tool is None:
        return str(bot_name(config, tool_id) or "")
    if tool.adapter == "chief_of_staff":
        return config.chief.display_name
    if tool.adapter == "fixer_bot":
        fixers = _fixers(config, project)
        return "a fixer Bot: " + ", ".join(fixers) if fixers else "a fixer Bot (none configured)"
    if tool.adapter == "gpt_bridge":
        agent = tool.agent or ""
        machines = sorted(m.name for m in config.machines.values() if m.enabled and agent in m.agents)
        return f"{tool.label} ({agent}{' on ' + ', '.join(machines) if machines else ''})" if agent else tool.label
    return tool.label


def roster(config: "Config", project: str | None = None) -> list[dict[str, Any]]:
    """The team as the Chief of Staff should name it: name first, the internal id only to map records."""
    team = []
    for bot_id, bot in sorted(config.operators.items()):
        machine = config.machines.get(bot.machine)
        if project and not (machine and config.checkout(machine, project)):
            continue
        team.append({"name": bot.display_name, "internal_id": bot_id, "machine": bot.machine,
                     "machine_enabled": bool(machine and machine.enabled), "role": bot.description})
    return team
