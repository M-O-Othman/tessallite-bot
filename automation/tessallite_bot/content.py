"""Content files (prompts, sentences, page layouts) read once and again only when they change."""
from __future__ import annotations

import copy
import threading
import tomllib
from pathlib import Path
from typing import Any

__all__ = ["load_toml"]

_CACHE: dict[Path, tuple[int, dict[str, Any]]] = {}
_GUARD = threading.Lock()


def load_toml(path: Path) -> dict[str, Any]:
    """The parsed file; a fresh copy each time, so a caller can never change the cache."""
    stamp = path.stat().st_mtime_ns
    with _GUARD:
        cached = _CACHE.get(path)
        if cached is None or cached[0] != stamp:
            cached = (stamp, tomllib.loads(path.read_text(encoding="utf-8")))
            _CACHE[path] = cached
        return copy.deepcopy(cached[1])
