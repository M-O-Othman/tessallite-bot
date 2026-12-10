"""One scheduler pass, shared by the web service's timer and ``tessallite-bot watch``.

A pass dispatches and collects jobs (coordinator), advances the switched-on routines
(loop driver) and turns new events into conversation lines (narrator).  Whichever process
schedules runs all three, so routines never stop because a different process ticks.
"""
from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from . import config_watch, conversation, narrator, watch

if TYPE_CHECKING:
    from .coordinator import Coordinator
    from .loop_driver import LoopDriver

__all__ = ["run_pass", "run_forever"]

LOG = logging.getLogger("tessallite_bot.scheduler")


def run_pass(coordinator: "Coordinator", loop: "LoopDriver") -> None:
    """One pass; a failing part is logged and never stops the others."""
    for name, step in (("settings", lambda: config_watch.refresh(coordinator)),
                       ("questions", lambda: _withdraw_outdated(coordinator)),
                       ("coordinator", coordinator.tick), ("routines", loop.tick),
                       ("narration", lambda: narrator.narrate(coordinator)),
                       ("watch", lambda: watch.maybe_start(coordinator))):
        try:
            step()
        except Exception:  # pragma: no cover - the scheduler must never die
            LOG.exception("scheduler pass failed in %s", name)


def _withdraw_outdated(coordinator: "Coordinator") -> None:
    """Questions about machines being on or off close once one is switched, by any route."""
    with coordinator._lock:
        states = {name: machine.enabled for name, machine in coordinator.config.machines.items()}
        if conversation.withdraw_outdated(coordinator.db, states):
            coordinator.db.commit()


def run_forever(coordinator: "Coordinator", loop: "LoopDriver", interval: float) -> None:
    while True:
        run_pass(coordinator, loop)
        time.sleep(max(interval, 0.5))
