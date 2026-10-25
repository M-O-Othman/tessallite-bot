"""Minimal trusted adapter for ZIP compression, independent of scenario logic.

Other declared adapters stay unconnected until installed by the controller.
No user or LLM can introduce a shell command through Tool parameters.
"""
from __future__ import annotations

import os
import re
import stat
import uuid
import zipfile
from pathlib import Path
from typing import Any

from .config import Config
from .models import ConfigError
from .tool_registry import ToolDefinition, check_parameters

_ARCHIVE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}\.zip$", re.IGNORECASE)
MAX_FILES = 256
MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_TOTAL_BYTES = 256 * 1024 * 1024


def run_zip(
    config: Config, tool: ToolDefinition, project: str, parameters: dict[str, Any],
) -> dict[str, Any]:
    """Compress project files; never follow symlinks or write into the checkout."""
    if tool.adapter != "archive_zip" or not tool.enabled:
        raise ConfigError(f"tool {tool.name!r} is not an enabled ZIP adapter")
    if tool.projects and project not in tool.projects:
        raise ConfigError(f"tool {tool.name!r} is not permitted for project {project!r}")
    config.repository(project)
    args = check_parameters(tool, parameters)
    sources = args.get("sources")
    archive_name = args.get("archive_name")
    if not isinstance(sources, list) or not sources or len(sources) > MAX_FILES:
        raise ConfigError("ZIP requires between 1 and 256 file paths")
    if not isinstance(archive_name, str) or not _ARCHIVE.fullmatch(archive_name):
        raise ConfigError("ZIP archive_name must be a simple .zip filename")
    # This built-in adapter is local only. Remote machines need an installed adapter.
    local = next((m for m in config.machines.values()
                  if m.local and m.enabled and config.checkout(m, project)), None)
    if local is None:
        raise ConfigError("ZIP has no configured local checkout of this project")
    root = Path(config.checkout(local, project)).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ConfigError("project checkout directory is not available")
    files: list[tuple[Path, str, int]] = []
    total = 0
    seen: set[str] = set()
    for entry in sources:
        if not isinstance(entry, str) or not entry.strip() or "\x00" in entry:
            raise ConfigError("ZIP sources must be nonempty relative file paths")
        rel = Path(entry)
        if rel.is_absolute() or not rel.parts or any(part in ("..", ".", ".git") for part in rel.parts):
            raise ConfigError(f"ZIP source is not allowed: {entry!r}")
        path = root / rel
        resolved = path.resolve(strict=True)
        if not resolved.is_relative_to(root) or resolved != path:
            raise ConfigError(f"ZIP source escapes the checkout or uses a symlink: {entry!r}")
        st = path.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_FILE_BYTES:
            raise ConfigError(f"ZIP source is not a regular file under 64 MB: {entry!r}")
        total += st.st_size
        if total > MAX_TOTAL_BYTES:
            raise ConfigError("ZIP sources exceed 256 MB in total")
        name = rel.as_posix()
        if name in seen:
            raise ConfigError(f"duplicate ZIP source: {name!r}")
        seen.add(name)
        files.append((path, name, st.st_size))
    dest_dir = config.paths.state_root / "tool-artifacts" / project / tool.name
    dest_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    destination = dest_dir / (uuid.uuid4().hex + "-" + archive_name)
    try:
        with zipfile.ZipFile(destination, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for path, name, size in files:
                fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
                with os.fdopen(fd, "rb") as source:
                    st = os.fstat(source.fileno())
                    if not stat.S_ISREG(st.st_mode) or st.st_size != size:
                        raise ConfigError(f"ZIP source changed during read: {name!r}")
                    with archive.open(name, "w") as target:
                        while True:
                            chunk = source.read(1024 * 1024)
                            if not chunk:
                                break
                            target.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    destination.chmod(0o600)
    return {
        "state": "DONE", "tool": tool.name, "adapter": tool.adapter,
        "project": project, "machine": local.name,
        "archive_path": str(destination), "files": [name for _, name, _ in files],
        "bytes": destination.stat().st_size,
    }
