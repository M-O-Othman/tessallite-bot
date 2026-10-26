"""The model and effort a harness uses by default on a machine, read from its own settings file.

A Bot without a model of its own runs whatever its harness is set to on that machine (for
Codex, ``model`` in ``~/.codex/config.toml``).  The harness entry names that file and its keys
(``defaults_file``, ``default_model_key``, ``default_effort_key``).  Reading a remote file
takes an SSH call, so answers are cached and refreshed in the background: a page never waits
for a machine, and shows nothing rather than a guess until the first answer arrives.
"""
from __future__ import annotations

import shlex
import threading
import time
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING

from .models import AgentConfig

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["defaults", "parse", "LOCAL"]

LOCAL = ""   # the machine name used for this host (the Chief of Staff runs here)
_cache: dict[tuple[str, str], tuple[float, tuple[str, str]]] = {}
_pending: set[tuple[str, str]] = set()
_lock = threading.Lock()


def parse(text: str, agent: AgentConfig) -> tuple[str, str]:
    """(model, effort) from the harness's settings file text; '' for what it does not name."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return "", ""
    pick = lambda key: str(data.get(key) or "") if key else ""   # noqa: E731
    return pick(agent.default_model_key), pick(agent.default_effort_key)


def _remote_path(path: str) -> str:
    # "~/x" must be expanded by the remote shell, so it is not quoted as a whole
    return '"$HOME"/' + shlex.quote(path[2:]) if path.startswith("~/") else shlex.quote(path)


def _read(coordinator: "Coordinator", machine_name: str, agent: AgentConfig) -> tuple[str, str]:
    if machine_name == LOCAL:
        try:
            return parse(Path(agent.defaults_file).expanduser().read_text(encoding="utf-8"), agent)
        except OSError:
            return "", ""
    machine = coordinator.config.machines.get(machine_name)
    if machine is None or not machine.enabled:
        return "", ""
    code, out, _ = coordinator._run_remote(machine, f"cat {_remote_path(agent.defaults_file)} 2>/dev/null", timeout=15)
    return parse(out, agent) if code == 0 else ("", "")


def _refresh(coordinator: "Coordinator", key: tuple[str, str], agent: AgentConfig) -> None:
    try:
        value = _read(coordinator, key[0], agent)
        with _lock:
            _cache[key] = (time.monotonic(), value)
    finally:
        with _lock:
            _pending.discard(key)


def defaults(coordinator: "Coordinator", machine_name: str, harness: str) -> tuple[str, str]:
    """The cached (model, effort) of ``harness`` on ``machine_name`` (LOCAL: this host)."""
    agent = coordinator.config.agents.get(harness or "")
    if agent is None or not agent.defaults_file:
        return "", ""
    key = (machine_name, agent.name)
    refresh_after = coordinator.config.dispatch.harness_defaults_refresh_seconds
    with _lock:
        fetched, value = _cache.get(key, (None, ("", "")))
        stale = fetched is None or time.monotonic() - fetched > refresh_after
        start = stale and key not in _pending
        if start:
            _pending.add(key)
    if start:
        threading.Thread(target=_refresh, args=(coordinator, key, agent), daemon=True,
                         name=f"harness-defaults-{machine_name}-{agent.name}").start()
    return value
