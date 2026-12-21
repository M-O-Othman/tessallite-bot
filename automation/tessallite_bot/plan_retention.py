"""Finished plans' folders on the controller go once nothing in them changed for the retention
(owner, 21 Dec 2026: keep 7 days; 6,142 such folders, 4 GB, had filled VM 1's disk).

The dispatch tick calls ``sweep``; a pass runs at most once a day (job_sweep.sweep_old_folders).
A folder stays whatever its age while its plan or one of its jobs has not finished, or while a
routine run that is not finished names the plan: a run carries its review report and a stopped
fix's saved work from the plan folder to its next step.  The plan's record stays; the web pages
show a plan whose folder is gone without its instructions and logs.  The machines remove their
job folders by the same retention, at their next job (worker.execute_job).
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from . import job_sweep

if TYPE_CHECKING:
    import re
    import sqlite3

    from .coordinator import Coordinator

__all__ = ["sweep", "kept_plans"]

FINISHED_PLANS = ("DONE", "FAILED", "STOPPED")
FINISHED_JOBS = ("DONE", "FAILED", "STOPPED")
SETTLED_RUNS = ("DONE", "SUPERSEDED")   # a stopped or blocked run can be resumed with its saved work


def sweep(coordinator: "Coordinator", now: float | None = None) -> list[str] | None:
    """Remove the plan folders past the retention; the plans removed, None when no pass was due."""
    config = coordinator.config
    days = config.worker.folder_retention_days
    if days <= 0:
        return None
    names = job_sweep.plan_folders(config.validation.plan_id_prefix)
    with coordinator._lock:
        keep = kept_plans(coordinator.db, names)
    return job_sweep.sweep_old_folders(config.paths.plans_dir, days, names, keep, now=now)


def kept_plans(db: "sqlite3.Connection", names: "re.Pattern[str]") -> set[str]:
    """The plans whose folder stays whatever its age."""
    def marks(values: tuple[str, ...]) -> str:
        return ",".join("?" * len(values))

    keep = {row[0] for row in db.execute(
        f"SELECT id FROM plans WHERE state NOT IN ({marks(FINISHED_PLANS)})", FINISHED_PLANS)}
    keep |= {row[0] for row in db.execute(
        f"SELECT DISTINCT plan_id FROM jobs WHERE state NOT IN ({marks(FINISHED_JOBS)})", FINISHED_JOBS)}
    for (context,) in db.execute(
            f"SELECT context_json FROM scenario_runs WHERE state NOT IN ({marks(SETTLED_RUNS)})", SETTLED_RUNS):
        keep.update(names.findall(context or ""))
    return keep
