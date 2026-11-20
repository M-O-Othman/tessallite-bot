"""Fleet scheduling: which machine runs a job, and who owns a branch.

The coordinator's database is the single record of what runs where, so the
rules here hold across every plan and every machine:

* a machine runs at most ``max_jobs`` jobs (``[dispatch].max_jobs_per_machine``
  when the machine sets none);
* a job may name its machine or say ``any``; for ``any`` the coordinator picks
  an enabled machine that has the agent, a checkout of the repository and the
  required capabilities, and that is below its limit, least loaded first;
* one job at a time per checkout (machine, repository): jobs on one checkout share
  its branches, and the worker's branch evidence covers the whole repository;
* one writer per (repository, branch) across the fleet.  Only a RUNNING
  writing job owns a branch, so two queued writers for one branch never wait
  on each other: the first to be dispatched owns it, the second waits.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from .config import Config, ConfigError, MachineConfig
from .planner import ANY_MACHINE

__all__ = ["Placement", "running_on", "branch_owner", "place_job"]


@dataclass
class Placement:
    """Where a job can run now.

    ``machine`` is set when the job can start.  Otherwise ``wait`` says whether
    the job should stay queued (machines busy) or be blocked (no machine can
    ever run it), with the reason in ``reason``.
    """

    machine: MachineConfig | None
    wait: bool
    reason: str


def running_on(db: sqlite3.Connection, machine_name: str) -> int:
    row = db.execute(
        "SELECT COUNT(*) AS n FROM jobs WHERE machine = ? AND state = 'RUNNING'",
        (machine_name,),
    ).fetchone()
    return int(row["n"])


def operators_with_work(db: sqlite3.Connection) -> set[str]:
    """Bots that hold a job not yet finished, running or still waiting for them (QUEUED).
    Choosing a Bot for new work uses this: a job is QUEUED until the dispatcher starts it, so
    counting only running jobs gives every change started in one pass to the same Bot."""
    return {row[0] for row in db.execute(
        "SELECT DISTINCT operator FROM jobs WHERE operator IS NOT NULL AND state IN ('QUEUED', 'RUNNING')")}


def operator_busy(db: sqlite3.Connection, operator: str | None, job_id: str) -> bool:
    """The Bot already works another job: one Bot, one task at a time (the dispatcher's gate;
    a Bot's own waiting jobs must not block each other, so only running jobs count here)."""
    return bool(operator) and db.execute(
        "SELECT 1 FROM jobs WHERE operator = ? AND state = 'RUNNING' AND id != ? LIMIT 1",
        (operator, job_id)).fetchone() is not None


def checkout_busy(db: sqlite3.Connection, config: Config, machine_name: str, repository: str | None) -> bool:
    """Is a job already running in this machine's checkout of the repository?"""
    try:
        wanted = config.repository(repository).name
    except ConfigError:
        wanted = repository
    for row in db.execute(
        "SELECT repository FROM jobs WHERE machine = ? AND state = 'RUNNING'", (machine_name,)
    ):
        try:
            other = config.repository(row["repository"]).name
        except ConfigError:
            other = row["repository"]
        if other == wanted:
            return True
    return False


def branch_owner(
    db: sqlite3.Connection,
    config: Config,
    repository: str | None,
    branch: str | None,
    job_id: str,
) -> str | None:
    """The id of the RUNNING writing job that owns (repository, branch), if any."""
    if not branch:
        return None
    try:
        repo_name = config.repository(repository).name
    except ConfigError:
        repo_name = repository
    rows = db.execute(
        "SELECT id, mode, repository FROM jobs WHERE branch = ? AND state = 'RUNNING'",
        (branch,),
    ).fetchall()
    for row in rows:
        if row["id"] == job_id:
            continue
        mode = config.modes.get(row["mode"])
        if mode is None or not mode.writes:
            continue
        try:
            other_repo = config.repository(row["repository"]).name
        except ConfigError:
            other_repo = row["repository"]
        if other_repo == repo_name:
            return row["id"]
    return None


def _eligible(
    config: Config, machine: MachineConfig, agent: str, repository: str | None, requires: list[str]
) -> str | None:
    """Why ``machine`` can never run the job, or None when it can."""
    if not machine.enabled:
        return f"machine {machine.name!r} is disabled"
    if agent not in machine.agents:
        return f"agent {agent!r} is not installed on machine {machine.name!r}"
    try:
        checkout = config.checkout(machine, repository)
    except ConfigError as exc:
        return str(exc)
    if not checkout:
        return f"machine {machine.name!r} has no checkout of the job's repository"
    missing = [c for c in requires if c not in machine.capabilities]
    if missing:
        return f"machine {machine.name!r} lacks capabilities: {', '.join(missing)}"
    return None


def place_job(
    db: sqlite3.Connection,
    config: Config,
    machine_name: str,
    agent: str,
    repository: str | None,
    requires: list[str],
    allowed_machines: list[str] | None = None,
) -> Placement:
    """Choose the machine for one job, or say why it must wait or block."""
    if machine_name and machine_name != ANY_MACHINE:
        try:
            machine = config.machine(machine_name)
        except ConfigError as exc:
            return Placement(None, False, str(exc))
        reason = _eligible(config, machine, agent, repository, requires)
        if reason:
            return Placement(None, False, reason)
        if running_on(db, machine.name) >= config.machine_capacity(machine):
            return Placement(None, True, f"machine {machine.name!r} is at its job limit")
        if checkout_busy(db, config, machine.name, repository):
            return Placement(None, True, f"machine {machine.name!r} is already working in this repository")
        return Placement(machine, False, "")

    pool = [
        m
        for m in sorted(config.machines.values(), key=lambda m: m.name)
        if not allowed_machines or m.name in allowed_machines
    ]
    eligible = [m for m in pool if _eligible(config, m, agent, repository, requires) is None]
    if not eligible:
        return Placement(
            None,
            False,
            f"no machine can run agent {agent!r} on this repository"
            + (f" with capabilities {', '.join(requires)}" if requires else "")
            + (f" among {', '.join(allowed_machines)}" if allowed_machines else ""),
        )
    free = [
        m
        for m in eligible
        if running_on(db, m.name) < config.machine_capacity(m)
        and not checkout_busy(db, config, m.name, repository)
    ]
    if not free:
        return Placement(None, True, "every suitable machine is at its job limit")
    free.sort(key=lambda m: (running_on(db, m.name), m.name))
    return Placement(free[0], False, "")
