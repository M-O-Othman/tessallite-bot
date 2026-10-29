"""Content files (prompts, sentences, page layouts) read once and again only when they change.

A service pins the commit it runs (``pin_code``).  While the checkout is still at that commit, a
changed file is read again at once (an edited setting takes effect without a restart).  Once a
newer commit is checked out, the service keeps the content it read until it restarts onto that
commit: a prompt written for the new code (a new placeholder) must not reach the old code
(29 Oct 2026: the EVIDENCE merge died on KeyError 'progress_file' an hour in)."""
from __future__ import annotations

import copy
import threading
import time
import tomllib
from pathlib import Path
from typing import Any, Callable

__all__ = ["load_toml", "pin_code"]

_CACHE: dict[Path, tuple[int, dict[str, Any]]] = {}
_GUARD = threading.Lock()
_PINNED: dict[str, Any] = {"sha": None, "checkout": None, "checked": 0.0}
CHECK_SECONDS = 15.0


def pin_code(sha: str, checkout: Callable[[], str]) -> None:
    """This process runs commit ``sha``; ``checkout`` reads the checkout's current commit."""
    _PINNED.update(sha=sha or None, checkout=checkout, checked=0.0, current=sha)


def _newer_code_checked_out() -> bool:
    if not _PINNED["sha"] or _PINNED["checkout"] is None:
        return False
    now = time.monotonic()
    if now - _PINNED["checked"] > CHECK_SECONDS:
        _PINNED.update(current=_PINNED["checkout"]() or _PINNED["sha"], checked=now)
    return _PINNED["current"] != _PINNED["sha"]


def load_toml(path: Path) -> dict[str, Any]:
    """The parsed file; a fresh copy each time, so a caller can never change the cache."""
    stamp = path.stat().st_mtime_ns
    with _GUARD:
        cached = _CACHE.get(path)
        if cached is not None and cached[0] != stamp and _newer_code_checked_out():
            return copy.deepcopy(cached[1])   # written for code this process does not run yet
        if cached is None or cached[0] != stamp:
            cached = (stamp, tomllib.loads(path.read_text(encoding="utf-8")))
            _CACHE[path] = cached
        return copy.deepcopy(cached[1])
