"""Routine switches (spec D6): the owner turns a configured scenario on or off.

A scenario in the configuration says what the routine is and that it is
available (``enabled``).  Whether it is *running* is the owner's switch, kept in
the database so flipping it never rewrites the configuration file.  A switch is
off until the owner turns it on.  Off means: running steps finish, no new step
is claimed; queued branches wait.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from .models import ConfigError

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["ROUTINES_SCHEMA", "is_on", "switch", "rows"]

ROUTINES_SCHEMA = """
CREATE TABLE IF NOT EXISTS routine_switches (
  scenario TEXT PRIMARY KEY,
  is_on INTEGER NOT NULL,
  actor TEXT NOT NULL,
  updated_utc TEXT NOT NULL
);
"""


def is_on(db: sqlite3.Connection, scenario: str) -> bool:
    row = db.execute("SELECT is_on FROM routine_switches WHERE scenario = ?", (scenario,)).fetchone()
    return bool(row and row["is_on"])


def switch(coordinator: "Coordinator", scenario: str, on: bool, actor: str = "owner") -> bool:
    """Set the switch; returns True when the state changed.  The caller commits."""
    definition = coordinator.config.scenarios.get(scenario)
    if definition is None:
        raise ConfigError(f"there is no routine {scenario!r}")
    if on and not definition.enabled:
        raise ConfigError(f"routine {scenario!r} is not available: it is disabled in the configuration")
    if is_on(coordinator.db, scenario) == on:
        return False
    coordinator.db.execute(
        "INSERT INTO routine_switches (scenario, is_on, actor, updated_utc) VALUES (?,?,?,?) "
        "ON CONFLICT(scenario) DO UPDATE SET is_on = excluded.is_on, actor = excluded.actor, "
        "updated_utc = excluded.updated_utc",
        (scenario, int(on), actor, datetime.now(timezone.utc).isoformat()),
    )
    return True


def rows(coordinator: "Coordinator", project: str | None = None) -> list[dict[str, Any]]:
    """Every configured routine for the project, with its switch and queue in plain words."""
    out = []
    for name, scenario in sorted(coordinator.config.scenarios.items()):
        if project and project not in scenario.projects:
            continue
        counts = {r["state"]: r["n"] for r in coordinator.db.execute(
            "SELECT state, COUNT(*) AS n FROM scenario_runs WHERE scenario = ? GROUP BY state", (name,))}
        on = is_on(coordinator.db, name)
        updated = coordinator.db.execute(
            "SELECT updated_utc FROM routine_switches WHERE scenario = ?", (name,)).fetchone()
        if not scenario.enabled:
            state = "Unavailable"
        elif on:
            state = "Active"
        else:
            state = "Paused"
        out.append({
            "id": name,
            "title": name.replace("_", " ").capitalize(),
            "description": scenario.description or "",
            "projects": list(scenario.projects),
            "available": scenario.enabled,
            "on": on,
            "state": state,
            "queued": counts.get("QUEUED", 0),
            "running": counts.get("RUNNING", 0),
            "blocked": counts.get("BLOCKED", 0) + counts.get("PAUSED", 0),
            "switched_utc": updated["updated_utc"] if updated else None,
        })
    return out
