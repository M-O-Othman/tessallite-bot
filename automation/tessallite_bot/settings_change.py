"""Settings changes the Chief of Staff proposes from the conversation.

The Chief of Staff sees the current settings (``view``) and proposes changes to whole tables:
keys to set and keys to remove.  ``propose`` applies them to the file as it is now and loads the
result as the service would, so a change that breaks the settings is refused with the loader's
reason; the owner sees each change as before and after and saves it.  ``save`` applies the same
changes again to the file as it is at that moment (another change may have been saved since),
backed up through ``config_store.save_text``.  Tables and keys named in
data/chief_settings.toml (the web token, folders, secrets) are neither shown nor changed.
"""
from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import config_store
from .content import load_toml
from .models import ConfigError

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["view", "propose", "card_lines", "save"]

RULES_FILE = Path(__file__).with_name("data") / "chief_settings.toml"


def _rules() -> dict[str, Any]:
    return load_toml(RULES_FILE)


def _refused_key(key: str, rules: dict[str, Any]) -> bool:
    return any(part in key.lower() for part in rules["refused_key_parts"])


def _refused_path(path: tuple[str, ...], rules: dict[str, Any]) -> bool:
    return bool(path) and (path[0] in rules["refused_tables"] or any(_refused_key(p, rules) for p in path))


def _shown(value: Any, chars: int) -> Any:
    if isinstance(value, str) and len(value) > chars:
        return value[:chars] + f"... ({len(value)} characters; send the whole new text to change it)"
    return value


def view(coordinator: "Coordinator") -> dict[str, Any]:
    """The current settings as the Chief of Staff may see them: every table by its dotted name,
    without routines (shown apart), refused tables and refused keys; long texts cut."""
    rules = _rules()
    data = tomllib.loads(coordinator.config.source.read_text(encoding="utf-8"))
    tables: dict[str, Any] = {}

    def walk(path: tuple[str, ...], node: dict[str, Any]) -> None:
        if _refused_path(path, rules) or path[:1] == ("scenarios",):
            return
        values = {k: _shown(v, int(rules["shown_text_chars"])) for k, v in node.items()
                  if not isinstance(v, dict) and not _refused_key(k, rules)}
        if values and path:
            tables[".".join(path)] = values
        for key, value in node.items():
            if isinstance(value, dict):
                walk(path + (key,), value)

    walk((), data)
    text = json.dumps(tables, ensure_ascii=False, default=str)
    while len(text) > int(rules["shown_total_chars"]) and tables:
        tables.pop(max(tables, key=lambda t: len(json.dumps(tables[t], default=str))))
        tables["(omitted)"] = "some long tables are not shown; the owner can change them in Settings"
        text = json.dumps(tables, ensure_ascii=False, default=str)
    return tables


def _apply(text: str, changes: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """The new settings text and, per changed key, its value before and after."""
    rules = _rules()
    if not isinstance(changes, list) or not changes:
        raise ConfigError("a settings change names at least one table to change")
    shown: list[dict[str, Any]] = []
    for change in changes:
        table = str((change or {}).get("table") or "").strip()
        path = tuple(p for p in table.split(".") if p)
        if not path:
            raise ConfigError("each change names its table, for example planner or tools.fixer_bot")
        if _refused_path(path, rules):
            raise ConfigError(f"the {table} settings are changed by the owner in Settings, not here")
        values = change.get("set") or {}
        removed = change.get("remove") or []
        if not isinstance(values, dict) or not isinstance(removed, list):
            raise ConfigError(f"the change to {table} needs 'set' as an object and 'remove' as a list")
        for key in list(values) + list(removed):
            if _refused_key(str(key), rules):
                raise ConfigError(f"{table}.{key} is changed by the owner in Settings, not here")
        current = config_store.read_table(text, path) or {}
        updated = {**current, **values}
        for key in removed:
            updated.pop(str(key), None)
        for key in sorted(set(values) | {str(k) for k in removed}):
            before, after = current.get(key), updated.get(key)
            if before != after:
                shown.append({"table": table, "key": key, "before": before, "after": after})
        text = config_store.replace_table(text, path, updated)
    if not shown:
        raise ConfigError("the settings already have those values; nothing would change")
    return text, shown


def propose(coordinator: "Coordinator", changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The changes as before and after, after loading the result as the service would."""
    text, shown = _apply(coordinator.config.source.read_text(encoding="utf-8"), changes)
    config_store.validate_text(text, coordinator.config.source)
    return shown


def card_lines(shown: list[dict[str, Any]]) -> list[str]:
    chars = int(_rules()["card_value_chars"])

    def say(value: Any) -> str:
        if value is None:
            return "(not set)"
        words = json.dumps(value, ensure_ascii=False, default=str)
        return words if len(words) <= chars else words[:chars] + "..."
    return [f"- `{s['table']}` **{s['key']}**: {say(s['before'])} -> {say(s['after'])}" for s in shown]


def save(coordinator: "Coordinator", changes: list[dict[str, Any]]) -> dict[str, Any]:
    with coordinator._lock:   # read, change and save as one step
        text, shown = _apply(coordinator.config.source.read_text(encoding="utf-8"), changes)
        outcome = config_store.save_text(coordinator, text, "chief-settings")
    return {"changes": shown, "backup": outcome.get("backup")}
