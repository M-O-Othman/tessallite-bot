"""Read and write the configuration file one table at a time.

The configuration pages change one table (``[machines.<name>]``, ``[planner]``,
``[plans.nightly]`` ...).  This module replaces exactly that table and its
sub-tables in the file text and leaves every other line, including comments,
as it was.  Comments inside the replaced table are not kept.

Every write goes through :func:`save_text`: the new text is validated by the
real loader on a temporary copy, the current file is backed up, the new file
is written atomically with the old file's permissions, and the coordinator is
switched to the new configuration.  A rejected write changes nothing.

There is no TOML writer in the standard library and no dependency is added:
:func:`dumps_table` writes the small subset the configuration uses (strings,
booleans, numbers, lists of those, and nested tables).
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import tomllib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import config_watch
from .config import Config, ConfigError, load_config

if TYPE_CHECKING:  # pragma: no cover
    from .coordinator import Coordinator

__all__ = [
    "Block",
    "split_blocks",
    "dumps_table",
    "replace_table",
    "read_table",
    "save_text",
    "validate_text",
    "backups_dir",
    "mirror",
]

LOG = logging.getLogger(__name__)

_BARE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")


@dataclass
class Block:
    path: tuple[str, ...] | None  # None = the lines before the first table
    start: int
    end: int  # exclusive


def _parse_header(line: str) -> tuple[str, ...] | None:
    # table headers start in the first column; an indented "[" is a value line
    # (for example a continuation of a multi-line array)
    stripped = line.rstrip()
    if not stripped.startswith("[") or stripped.startswith("[["):
        return None
    body = stripped[1:]
    parts: list[str] = []
    current = ""
    quote = None
    index = 0
    while index < len(body):
        char = body[index]
        if quote:
            if char == "\\" and quote == '"' and index + 1 < len(body):
                current += body[index : index + 2]
                index += 2
                continue
            if char == quote:
                quote = None
            current += char
        elif char in "\"'":
            quote = char
            current += char
        elif char == ".":
            parts.append(current.strip())
            current = ""
        elif char == "]":
            parts.append(current.strip())
            return tuple(_unquote(p) for p in parts)
        else:
            current += char
        index += 1
    return None


def _unquote(part: str) -> str:
    if len(part) >= 2 and part[0] == part[-1] and part[0] in "\"'":
        return json.loads(part) if part[0] == '"' else part[1:-1]
    return part


def split_blocks(text: str) -> list[Block]:
    """Split the file into table blocks; multi-line strings are respected."""
    lines = text.splitlines(keepends=True)
    blocks: list[Block] = []
    current = Block(None, 0, 0)
    in_string: str | None = None
    for number, line in enumerate(lines):
        if in_string is None:
            header = _parse_header(line)
            if header is not None:
                current.end = number
                blocks.append(current)
                current = Block(header, number, number)
                continue
        for delimiter in ('"""', "'''"):
            count = line.count(delimiter)
            if in_string is None and count % 2 == 1:
                in_string = delimiter
                break
            if in_string == delimiter and count % 2 == 1:
                in_string = None
                break
    current.end = len(lines)
    blocks.append(current)
    return blocks


def _key(key: str) -> str:
    return key if _BARE_KEY.match(key) else json.dumps(key, ensure_ascii=False)


def _value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        if "\n" in value:
            body = value.replace("\\", "\\\\").replace('"""', '""\\"')
            return '"""\n' + body + ('"""' if body.endswith("\n") else '\n"""')
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_value(v) for v in value) + "]"
    raise ConfigError(f"cannot write a value of type {type(value).__name__} to the configuration")


def dumps_table(path: tuple[str, ...], data: dict[str, Any]) -> str:
    """Serialise one table (and its sub-tables) as TOML text."""
    header = "[" + ".".join(_key(p) for p in path) + "]\n"
    scalars = [f"{_key(k)} = {_value(v)}\n" for k, v in data.items() if v is not None and not isinstance(v, dict)]
    out = header + "".join(scalars)
    for key, value in data.items():
        if isinstance(value, dict):
            out += "\n" + dumps_table(path + (key,), value)
    return out


def _within(path: tuple[str, ...] | None, prefix: tuple[str, ...]) -> bool:
    return path is not None and path[: len(prefix)] == prefix


def replace_table(text: str, path: tuple[str, ...], data: dict[str, Any] | None) -> str:
    """Replace (or with ``data=None`` remove) one table and its sub-tables."""
    lines = text.splitlines(keepends=True)
    blocks = split_blocks(text)
    keep: list[str] = []
    insert_at: int | None = None
    for block in blocks:
        if _within(block.path, path):
            if insert_at is None:
                insert_at = len(keep)
            continue
        keep.extend(lines[block.start : block.end])
    if data is None:
        return "".join(keep)
    rendered = dumps_table(path, data)
    if insert_at is None:
        body = "".join(keep)
        if body and not body.endswith("\n"):
            body += "\n"
        return body + ("\n" if body.strip() else "") + rendered
    return "".join(keep[:insert_at]) + rendered + "\n" + "".join(keep[insert_at:])


def read_table(text: str, path: tuple[str, ...]) -> dict[str, Any] | None:
    node: Any = tomllib.loads(text)
    for part in path:
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node if isinstance(node, dict) else None


def backups_dir(config: Config) -> Path:
    return config.paths.state_root / "backups"


MIRROR_CURRENT = "config-current.toml"


def mirror(config: Config, backup: Path | None = None) -> str | None:
    """Copy a backup, and the settings in use, to ``[paths] config_backup_mirror``.

    The second copy survives the loss of the state folder (a container's volume).  It never
    stops a save: a failure is returned (and logged by the caller), not raised.
    """
    folder = config.paths.config_backup_mirror
    if folder is None:
        return None
    try:
        (folder / "backups").mkdir(parents=True, exist_ok=True, mode=0o700)
        if backup is not None and backup.is_file():
            target = folder / "backups" / backup.name
            target.write_bytes(backup.read_bytes())
            os.chmod(target, 0o600)
        temp = folder / (MIRROR_CURRENT + ".tmp")
        temp.write_bytes(config.source.read_bytes())
        os.chmod(temp, 0o600)
        os.replace(temp, folder / MIRROR_CURRENT)
    except OSError as exc:
        return f"the settings backup could not be copied to {folder}: {exc}"
    return None


def validate_text(text: str, source: Path) -> Config:
    """Load ``text`` as the configuration would be loaded, without saving it."""
    with tempfile.NamedTemporaryFile(
        "w", suffix=".toml", delete=False, encoding="utf-8", dir=str(source.parent)
    ) as handle:
        handle.write(text)
        temp_path = Path(handle.name)
    try:
        return load_config(temp_path)
    finally:
        temp_path.unlink(missing_ok=True)


def save_text(coordinator: "Coordinator", text: str, label: str = "") -> dict[str, Any]:
    """Validate, back up, write and apply a new configuration text.

    A caller that reads the file, changes it and saves it holds ``coordinator._lock``
    across all three, so two saves never lose each other's change.
    """
    with coordinator._lock:  # one writer at a time; callers that read first hold it too
        source = coordinator.config.source
        if not text.strip():
            raise ConfigError("the configuration cannot be empty")
        validate_text(text, source)

        backup = None
        if source.is_file():
            directory = backups_dir(coordinator.config)
            directory.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
            suffix = f"_{label}" if label else ""
            backup = directory / f"config_{stamp}{suffix}.toml"
            backup.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
            os.chmod(backup, 0o600)

        mode = source.stat().st_mode & 0o777 if source.is_file() else 0o600
        source.parent.mkdir(parents=True, exist_ok=True)
        temp = source.with_name(source.name + ".tmp")
        temp.write_text(text, encoding="utf-8")
        os.chmod(temp, mode)
        os.replace(temp, source)
        coordinator.config = load_config(source)
        config_watch.remember(coordinator)
        problem = mirror(coordinator.config, backup)
        if problem:
            LOG.warning(problem)
        return {"backup": str(backup) if backup else None, "config": coordinator.config}
