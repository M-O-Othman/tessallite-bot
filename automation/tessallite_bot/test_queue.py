"""Who holds the Deploy machine's test slots and who waits (owner, 21 Nov 2026, Q8 A).

The queue itself is ``deploy/oracle-vm1/test-slot``: Bots, the Chief of Staff and stack deploys
run their heavy test commands through it, and it keeps one record file per waiting or running
command in ``<queue dir>/records``, locked by that command for as long as it lives.  This module
only reads: a record whose lock can be taken belongs to a process that has gone, and is left
out (and removed once it is older than an hour).  The queue directory is
``TESSALLITE_TEST_QUEUE_DIR``; without it the board shows no queue.
"""
from __future__ import annotations

import fcntl
import json
import os
import time
from pathlib import Path
from typing import Any

__all__ = ["status", "queue_dir"]

STALE_SECONDS = 3600


def queue_dir() -> Path | None:
    value = os.environ.get("TESSALLITE_TEST_QUEUE_DIR", "").strip()
    return Path(value) if value else None


def _alive(path: Path) -> bool:
    """True while the command that wrote the record still holds its lock."""
    try:
        with path.open("rb") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return True
            fcntl.flock(handle, fcntl.LOCK_UN)
            return False
    except OSError:
        return False


def status(folder: Path | None = None) -> dict[str, Any] | None:
    """{"holding": [...], "waiting": [...]} oldest first, or None when no queue is configured."""
    folder = folder or queue_dir()
    if folder is None:
        return None
    holding, waiting = [], []
    for path in sorted((folder / "records").glob("*.json")):
        if not _alive(path):
            try:
                if time.time() - path.stat().st_mtime > STALE_SECONDS:
                    path.unlink()
            except OSError:
                pass
            continue
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue   # being written
        entry = {k: str(record.get(k) or "") for k in ("who", "label", "kind", "slots", "where", "since")}
        (holding if record.get("state") == "holding" else waiting).append(entry)
    holding.sort(key=lambda r: r["since"])
    waiting.sort(key=lambda r: r["since"])
    return {"holding": holding, "waiting": waiting}
