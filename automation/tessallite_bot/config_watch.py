"""The running service picks up a changed configuration file before it acts.

A save made through the service (Settings, the Chief of Staff's actions) applies at once.  A
change made any other way (a script, a restore from a backup, an edit by hand) used to wait for
a restart.  Before every scheduler pass and every Chief of Staff action, the file's modification
time and size are compared with the ones last loaded; a change is loaded through the same
validation as a save.  A file that does not load keeps the running settings and is reported
once, until the file changes again.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from . import events
from .config import load_config
from .models import ConfigError

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["fingerprint", "remember", "refresh"]

LOG = logging.getLogger(__name__)


def fingerprint(path: Path) -> tuple[int, int] | None:
    try:
        stat = Path(path).stat()
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size


def remember(coordinator: "Coordinator") -> None:
    """The file as it is now is the one in use (after a start or a save)."""
    coordinator._config_print = fingerprint(coordinator.config.source)


def refresh(coordinator: "Coordinator", *, force: bool = False) -> str:
    """"unchanged", "reloaded" or "invalid: <reason>"; ``force`` loads the file even unchanged."""
    with coordinator._lock:
        source = coordinator.config.source
        now = fingerprint(source)
        known = getattr(coordinator, "_config_print", None)
        if known is None and not force:
            coordinator._config_print = now   # the service loaded this file when it started
            return "unchanged"
        if now == known and not force:
            return "unchanged"
        try:
            config = load_config(source)
        except (ConfigError, OSError, ValueError) as exc:
            reason = str(exc)[:500]
            if getattr(coordinator, "_config_rejected", None) != now:
                coordinator._config_rejected = now
                LOG.warning("the changed configuration was not loaded: %s", reason)
                events.record(coordinator.db, "config_reload_failed", error=reason, source=str(source))
                coordinator.db.commit()
            return f"invalid: {reason}"
        coordinator.config = config
        coordinator._config_print = now
        coordinator._config_rejected = None
        events.record(coordinator.db, "config_reloaded", source=str(source))
        coordinator.db.commit()
        from .config_store import mirror   # config_store imports this module

        problem = mirror(config)
        if problem:
            LOG.warning(problem)
        LOG.info("configuration reloaded from %s", source)
        return "reloaded"
