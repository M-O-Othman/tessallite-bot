"""Roles: the kinds of work a team member takes on (data/roles.toml, extended by the configuration).

A Bot holds one or more roles; the Chief of Staff holds the pinned ``chief_of_staff`` role.
A role's actions guide by prompt (the member is told what its roles allow).  Two are enforced:
a routine fix goes only to a Bot whose roles allow addressing findings, and a routine step whose
adapter needs an action (data/roles.toml [step_actions]) its executor's roles do not hold is
refused when the settings load.  Modes and tools are named so work can go to a member that has them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .content import load_toml
from .models import ConfigError

if TYPE_CHECKING:
    from .config import Config
    from .config_sections import OperatorConfig

__all__ = ["RoleConfig", "CHIEF_ROLE", "DEFAULT_BOT_ROLES", "parse_roles", "guidance", "chief_guidance",
           "can_fix", "check_steps", "scratch_note", "agent_rules", "document_path", "read_document", "write_document", "document_limit"]

ROLES_FILE = Path(__file__).resolve().parent / "data" / "roles.toml"
CHIEF_ROLE = "chief_of_staff"
DEFAULT_BOT_ROLES = ("fixer",)   # a Bot with no roles named keeps doing what every Bot did before roles
FIX_ACTION = "address_findings"   # a role allowing this action may be given a routine's fixes
ID = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


@dataclass(frozen=True)
class RoleConfig:
    name: str
    label: str
    description: str
    actions: tuple[str, ...]
    modes: tuple[str, ...]
    tools: tuple[str, ...]
    pinned: bool = False
    instructions: str = ""   # standing instructions every member holding the role receives


def _strings(body: dict[str, Any], key: str, where: str) -> tuple[str, ...]:
    value = body.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise ConfigError(f"[{where}].{key} must be a list of names")
    return tuple(v.strip() for v in value)


def parse_roles(raw_actions: Any, raw_roles: Any) -> tuple[dict[str, str], dict[str, RoleConfig]]:
    """The action catalogue and the roles: the shipped ones, with the configuration's added or changed."""
    shipped = load_toml(ROLES_FILE)
    actions = {**shipped.get("actions", {}), **(raw_actions or {})}
    for name, text in actions.items():
        if not ID.fullmatch(name) or not isinstance(text, str) or not text.strip():
            raise ConfigError(f"[actions].{name} must be a short identifier with a description")
    tables = {name: dict(body) for name, body in shipped.get("roles", {}).items()}
    for name, body in (raw_roles or {}).items():
        if not isinstance(body, dict):
            raise ConfigError(f"[roles.{name}] must be a table")
        tables[name] = {**tables.get(name, {}), **body}
    roles: dict[str, RoleConfig] = {}
    for name, body in tables.items():
        where = f"roles.{name}"
        if not ID.fullmatch(name):
            raise ConfigError(f"[{where}]: a role id uses lower-case letters, digits and _")
        role = RoleConfig(name=name, label=str(body.get("label") or name.replace("_", " ").capitalize()),
                          description=str(body.get("description", "")),
                          actions=_strings(body, "actions", where), modes=_strings(body, "modes", where),
                          tools=_strings(body, "tools", where), pinned=bool(body.get("pinned", False)),
                          instructions=str(body.get("instructions", "")).strip())
        unknown = [a for a in role.actions if a not in actions]
        if unknown:
            raise ConfigError(f"[{where}].actions names {', '.join(unknown)}, which [actions] does not list")
        roles[name] = role
    if CHIEF_ROLE not in roles or not roles[CHIEF_ROLE].pinned:
        raise ConfigError(f"[roles.{CHIEF_ROLE}] must exist and stay pinned to the Chief of Staff")
    return actions, roles


# A role's instruction document (an AGENTS.md / CLAUDE.md style Markdown file the owner uploads):
# kept next to the configuration file, read fresh for every prompt, so every turn sees the
# current text.
def can_fix(config: "Config", bot: "OperatorConfig") -> bool:
    """May this Bot be given a routine's fix: does one of its roles allow addressing findings?"""
    return any(FIX_ACTION in config.roles[name].actions for name in bot.roles if name in config.roles)


def scratch_note() -> str:
    """What a job with a worktree is told about its own scratch folder ({scratch}: its path)."""
    return str(load_toml(ROLES_FILE).get("workspace", {}).get("scratch_note", "")).strip()


def agent_rules() -> str:
    """The rules every agent call is given (no subagents, no other worktrees)."""
    return str(load_toml(ROLES_FILE).get("workspace", {}).get("agent_rules", "")).strip()


def check_steps(config: "Config") -> None:
    """Every enabled routine step's adapter action is held by the member who carries it out."""
    needs = load_toml(ROLES_FILE).get("step_actions", {})
    bot_actions = {a for role in config.roles.values() if not role.pinned for a in role.actions}
    for scenario in config.scenarios.values():
        if not scenario.enabled:
            continue
        for step in scenario.steps.values():
            tool = config.tools.get(step.tool)
            need = needs.get(tool.adapter) if tool else None
            if not need:
                continue
            held = set(config.roles[CHIEF_ROLE].actions) if need["executor"] == "chief" else bot_actions
            if need["action"] not in held:
                who = "the Chief of Staff's role" if need["executor"] == "chief" else "no Bot role"
                raise ConfigError(
                    f"[scenarios.{scenario.name}.steps.{step.event}] uses tool {tool.name!r}, which needs "
                    f"the action {need['action']!r}, and {who} holds it")


def document_path(config: "Config", role: str) -> Path:
    if not ID.fullmatch(role):
        raise ConfigError(f"{role!r} is not a role id")
    return Path(config.source).parent / "roles" / f"{role}.md"


def document_limit() -> int:
    return int(load_toml(ROLES_FILE).get("document_max_bytes", 65536))


def read_document(config: "Config", role: str) -> str:
    try:
        return document_path(config, role).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError, ConfigError):
        return ""


def write_document(config: "Config", role: str, text: str) -> None:
    """Save a role's document; empty text removes it."""
    if role not in config.roles:
        raise ConfigError(f"{role!r} is not a role")
    data = text.encode("utf-8")
    if len(data) > document_limit():
        raise ConfigError(f"the document is {len(data)} bytes; at most {document_limit()} are kept")
    path = document_path(config, role)
    if not text.strip():
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".md.tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def _describe(config: "Config", names: tuple[str, ...]) -> list[str]:
    lines = []
    for name in names:
        role = config.roles[name]
        allowed = "; ".join(config.actions[a] for a in role.actions)
        lines.append(f"- {role.label}: {role.description} Allowed: {allowed}."
                     + (f" Modes: {', '.join(role.modes)}." if role.modes else "")
                     + (f" Tools: {', '.join(role.tools)}." if role.tools else "")
                     + (f"\n  Standing instructions for every {role.label}: {role.instructions}" if role.instructions else ""))
        document = read_document(config, name)
        if document:
            lines.append(f"  The owner's instructions for every {role.label} (follow them in this turn):\n<<<\n{document}\n>>>")
    return lines


def guidance(config: "Config", bot: "OperatorConfig") -> str:
    """What a Bot's job prompt says about its roles."""
    return "\n".join(["Your roles in the team (stay within what they allow; ask the Chief of Staff "
                      "before doing anything else):", *_describe(config, bot.roles)])


def chief_guidance(config: "Config") -> str:
    return "\n".join(["Your role:", *_describe(config, (CHIEF_ROLE,))])
