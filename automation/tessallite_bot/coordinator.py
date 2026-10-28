"""The coordinator.

A deterministic scheduler: it owns the plan/job state, decides when a job may
start, dispatches it to the configured machine, watches for its real result and
records it.  It never invents work and never interprets the plan itself beyond
calling the configured planner.

Everything site-specific — host names, checkout paths, agent binaries, flag
templates, limits, timeouts, policy — comes from the configuration file.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shlex
import sqlite3
import subprocess
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import fcntl

from . import conversation, events, fleet, notify, roles, routines, saved_plans, schedules, scenario_runs, task_ledger, team_changes
from .agents import args_with_model
from .branches import protected_set, protected_write_allowed, render_branch_name
from .config import Config, ConfigError, MachineConfig
from .machine_awake import KeepAwake
from .models import valid_plan_id
from .planner import PlanInterpretation, PlannedJob, interpret_plan, reserved_job_id, validate_jobs, valid_job_id

__all__ = ["Coordinator", "JobView", "PlanView"]

JOB_STATES = {"QUEUED", "RUNNING", "DONE", "BLOCKED", "FAILED", "STOPPED"}
TERMINAL_STATES = {"DONE", "BLOCKED", "FAILED", "STOPPED"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS plans (
  id TEXT PRIMARY KEY,
  revision INTEGER NOT NULL,
  raw_plan_path TEXT NOT NULL,
  state TEXT NOT NULL,
  created_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY,
  plan_id TEXT NOT NULL,
  machine TEXT NOT NULL,
  agent TEXT NOT NULL,
  branch TEXT,
  mode TEXT NOT NULL,
  depends_on_json TEXT NOT NULL,
  state TEXT NOT NULL,
  result_path TEXT,
  remote_pid INTEGER
);
"""

# Columns added after the first release; existing databases are migrated in place.
MIGRATIONS = {
    "plans": {"saved_plan": "TEXT"},
    "jobs": {
        "repository": "TEXT",
        "branch_rule": "TEXT",
        "approval": "TEXT",
        "requires_json": "TEXT",
        "operator": "TEXT",
        "purpose": "TEXT",
        "stop_requested": "INTEGER NOT NULL DEFAULT 0",
        "attempt": "INTEGER NOT NULL DEFAULT 0",
        "machine_intent": "TEXT",
        "needs_approval": "INTEGER",
        "dispatch_dir": "TEXT",
        "placement_json": "TEXT",
        "launch_protocol": "TEXT",
    },
}

# How much of a running agent's log is copied on each scheduler pass.
LIVE_LOG_BYTES = 400_000

# Files the coordinator ships to a worker host for every job.
WORKER_MODULES = ("worker.py", "launch.py", "agents.py", "models.py", "branches.py", "job_sweep.py", "wip_carry.py")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class _FileLock:
    """Exclusive file lock; scheduler passes are non-blocking by default.

    Used so that two schedulers (for example the web console's background
    tick and a separate ``tessallite-bot watch`` process) never dispatch the same job
    at the same time.  If the lock is held, the caller simply skips this pass.
    """

    def __init__(self, path: Path, blocking: bool = False) -> None:
        self.path = Path(path)
        self.blocking = blocking
        self._handle = None
        self.acquired = False

    def __enter__(self) -> "_FileLock":
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            handle = open(self.path, "a+")
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | (0 if self.blocking else fcntl.LOCK_NB))
        except OSError:
            self.acquired = False
            return self
        self._handle = handle
        self.acquired = True
        return self

    def __exit__(self, *exc_info) -> None:
        if self._handle is not None:
            try:
                fcntl.flock(self._handle.fileno(), fcntl.LOCK_UN)
            finally:
                self._handle.close()
                self._handle = None
                self.acquired = False


@dataclass
class JobView:
    id: str
    plan_id: str
    machine: str
    agent: str
    branch: str | None
    mode: str
    depends_on: list[str]
    state: str
    result_path: str | None
    remote_pid: int | None
    repository: str | None = None
    branch_rule: str | None = None
    approval: str | None = None
    requires: list[str] | None = None
    operator: str | None = None
    purpose: str | None = None
    stop_requested: bool = False
    attempt: int = 0
    machine_intent: str | None = None
    needs_approval: bool | None = None
    dispatch_dir: str | None = None
    launch_protocol: str | None = None

    @property
    def short_id(self) -> str:
        short_id = self.id.split(":", 1)[-1]
        if not valid_job_id(short_id):
            raise ConfigError(f"invalid job id {short_id!r}")
        return short_id


@dataclass
class PlanView:
    id: str
    revision: int
    raw_plan_path: str
    state: str
    created_utc: str
    jobs: list[JobView]
    saved_plan: str | None = None


def remote_command_for(remote_shell: str, command: str) -> str:
    """The command as the host's SSH shell must receive it.

    ``windows-wsl``: cmd.exe would mangle POSIX syntax, so the command is sent encoded and
    run in WSL bash byte for byte; stdin and the exit code pass through unchanged.
    """
    if remote_shell == "windows-wsl":
        encoded = base64.b64encode(command.encode("utf-8")).decode("ascii")
        return f'bash -lc "source <(echo {encoded} | base64 -d)"'
    return command


# what wsl.exe prints (UTF-16, on stdout) when it cannot reach WSL; it fails before running anything
WSL_LAUNCH_FAILURE = "A connection attempt failed because the connected party did not properly respond"


def _text(raw: bytes) -> str:
    """Command output as text; Windows tools such as wsl.exe write UTF-16."""
    if raw.count(b"\x00") > len(raw) // 4:
        return raw.decode("utf-16-le", "replace")
    return raw.decode("utf-8", "replace")


def _start_command(machine: MachineConfig, folder: str, unit: str) -> str:
    """Start the worker in ``folder`` so it outlives the SSH session; prints the worker's pid.

    The launcher supervises the worker's entire child tree. The detached launch
    acknowledges the worker PID; a user unit reports its supervisor PID.
    """
    run = f"{shlex.quote(machine.python)} launch.py run < /dev/null > agent.log 2>&1"
    if machine.worker_launch == "systemd-user":
        # a transient user unit belongs to the user's systemd, not to the SSH session, so the
        # session's end cannot stop it (WSL stops the session's own processes, setsid or not);
        # PATH is passed on because the unit does not start from the login shell
        unit = re.sub(r"[^A-Za-z0-9_.-]", "-", unit)
        return (f"cd {shlex.quote(folder)} || exit 1; "
                f"systemd-run --user --collect --quiet --unit={unit} --setenv=PATH "
                f"-p WorkingDirectory={shlex.quote(folder)} /bin/sh -c {shlex.quote('exec ' + run)} "
                f"&& systemctl --user show -p MainPID --value {unit}")
    # start detaches a child supervisor and acknowledges only after the worker's
    # birth receipt is durable. Its log descriptors do not hold the SSH channel.
    start = f"{shlex.quote(machine.python)} launch.py start < /dev/null"
    return f"cd {shlex.quote(folder)} || exit 1; nohup setsid {start}"


class Coordinator:
    def __init__(self, config: Config) -> None:
        self.config = config
        self._remote_homes: dict[tuple, Path] = {}
        self._init_state()
        self.awake = KeepAwake(self._ssh_argv)

    # -- state -----------------------------------------------------------
    def _init_state(self) -> None:
        self.config.paths.state_root.mkdir(parents=True, exist_ok=True)
        self.config.paths.plans_dir.mkdir(parents=True, exist_ok=True)
        self.config.paths.local_work_dir.mkdir(parents=True, exist_ok=True)
        # the web console serves requests while its background scheduler ticks:
        # the same coordinator is therefore used from several threads
        self._lock = threading.RLock()
        self.db = sqlite3.connect(self.config.paths.database, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.executescript(schedules.SERIES_SCHEMA)
        self.db.executescript(events.EVENTS_SCHEMA)
        self.db.executescript(scenario_runs.SCENARIO_SCHEMA)
        self.db.executescript(task_ledger.TASK_SCHEMA)
        self.db.executescript(conversation.CONVERSATION_SCHEMA)
        self.db.executescript(routines.ROUTINES_SCHEMA)
        for table, columns in MIGRATIONS.items():
            present = {r["name"] for r in self.db.execute(f"PRAGMA table_info({table})")}
            for column, kind in columns.items():
                if column not in present:
                    self.db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
        # Older dispatchers stored a controller diagnostic as BLOCKED when the
        # launch reply was lost. Restore its reservation before fleet admission.
        for row in self.db.execute("SELECT * FROM jobs WHERE state='BLOCKED'").fetchall():
            job = self._job_view(row)
            result = self.job_result(job) or {}
            if str(result.get("error") or "").startswith("cannot start worker on "):
                self.db.execute("UPDATE jobs SET state='RUNNING' WHERE id=?", (job.id,))
                self.db.execute("UPDATE plans SET state='RUNNING' WHERE id=? AND state!='STOPPED'", (job.plan_id,))
        team_changes.recover_placements(self)
        task_ledger.reconcile_jobs(self)  # idempotent backfill after migrations
        self.db.commit()

    def close(self) -> None:
        self.awake.close()
        self.db.close()

    # -- plans -----------------------------------------------------------
    def plan_dir(self, plan_id: str) -> Path:
        if not valid_plan_id(plan_id):
            raise ConfigError(f"invalid plan id {plan_id!r}")
        folder = self.config.paths.plans_dir / plan_id
        if folder.is_symlink() or folder.resolve().parent != self.config.paths.plans_dir.resolve():
            raise ConfigError("plan directory escapes the plans root")
        return folder

    def _job_dir(self, plan_id: str, short_id: str) -> Path:
        """Guard persisted identifiers and symlinks at every job artifact boundary."""
        if not valid_job_id(short_id):
            raise ConfigError(f"invalid job id {short_id!r}")
        root = self.plan_dir(plan_id)
        folder = root / short_id
        if folder.is_symlink() or folder.resolve().parent != root.resolve() or any(p.is_symlink() for p in folder.rglob("*")):
            raise ConfigError(f"job id {short_id!r} escapes its plan directory through a symlink")
        return folder

    def _review_dir(self, plan_id: str, short_id: str, attempt: int | None = None) -> Path:
        self._job_dir(plan_id, short_id)
        root = self.plan_dir(plan_id)
        folder = root / "reviews" / short_id
        if (folder.is_symlink() or (root / "reviews").is_symlink()
                or folder.resolve().parent != (root / "reviews").resolve()
                or (root / "reviews").resolve().parent != root.resolve()
                or any(p.is_symlink() for p in folder.rglob("*"))):
            raise ConfigError("review artifacts escape the plan directory")
        if attempt is not None:
            folder = folder / f"attempt-{int(attempt)}"
            if folder.is_symlink():
                raise ConfigError("review artifacts escape the plan directory")
        return folder

    def plan_workplan_path(self, plan: PlanView) -> Path:
        """The workplan text of a plan.

        The stored path is used when it still exists; otherwise the plan's own
        directory is consulted, so a relocated state directory keeps working.
        """
        stored = Path(plan.raw_plan_path)
        if stored.is_file():
            return stored
        fallback = self.plan_dir(plan.id) / "original-workplan.md"
        return fallback if fallback.is_file() else stored

    def _new_plan_id(self) -> str:
        prefix = self.config.validation.plan_id_prefix
        today = datetime.now(timezone.utc).strftime("%Y%m%d")
        row = self.db.execute(
            "SELECT COUNT(*) AS n FROM plans WHERE id LIKE ?", (f"{prefix}-{today}-%",)
        ).fetchone()
        return f"{prefix}-{today}-{int(row['n']) + 1:03d}"

    def _reserve_plan_id(self, saved_plan: str | None) -> str:
        """Take the next plan id before planning starts.

        Planning can take minutes, and another process (the web server, a CLI
        run, a schedule) may create a plan meanwhile.  The row is inserted at
        once in state PLANNING, so the id is unique across processes; on a
        clash the next id is tried.
        """
        for _ in range(20):
            plan_id = self._new_plan_id()
            try:
                self.db.execute(
                    "INSERT INTO plans (id, revision, raw_plan_path, state, created_utc, saved_plan) "
                    "VALUES (?,?,?,?,?,?)",
                    (plan_id, 1, str(self.plan_dir(plan_id) / "original-workplan.md"), "PLANNING", _now(), saved_plan),
                )
                self.db.commit()
                return plan_id
            except sqlite3.IntegrityError:
                self.db.rollback()
        raise ConfigError("could not allocate a plan id; another process keeps taking them")

    def create_plan(
        self,
        plan_text: str,
        preview: dict[str, Any] | None = None,
        constraints: dict[str, Any] | None = None,
        default_repository: str | None = None,
    ) -> tuple[PlanView, PlanInterpretation]:
        """Store the plan verbatim, interpret it once and record the jobs.

        ``preview`` is the planner's raw output from an earlier dry run of the
        same text: it is validated again against the current configuration and
        used instead of a second planner call.  ``constraints`` are a saved
        plan's fields (see :mod:`tessallite_bot.saved_plans`).
        """
        with self._lock:
            return self._create_plan(plan_text, preview, constraints, default_repository)

    def _interpret(
        self,
        plan_text: str,
        work_dir: Path,
        preview: dict[str, Any] | None,
        constraints: dict[str, Any] | None,
        default_repository: str | None = None,
        **kwargs: Any,
    ) -> PlanInterpretation:
        # a saved plan's repository wins; otherwise the project the owner selected
        default_repo = (constraints or {}).get("repository") or default_repository
        if preview is not None:
            jobs, problems = validate_jobs(
                self.config,
                preview,
                plan_text,
                known_extra_ids=set(kwargs.get("existing_job_ids") or ()),
                default_repository=default_repo,
            )
            interpretation = PlanInterpretation(jobs=jobs, raw=preview, error="; ".join(problems) or None)
        else:
            interpretation = interpret_plan(
                self.config, plan_text, work_dir, default_repository=default_repo, **kwargs
            )
        saved_plans.apply_constraints(self.config, interpretation.jobs, constraints)
        return interpretation

    def _create_plan(
        self,
        plan_text: str,
        preview: dict[str, Any] | None = None,
        constraints: dict[str, Any] | None = None,
        default_repository: str | None = None,
    ) -> tuple[PlanView, PlanInterpretation]:
        saved = (constraints or {}).get("saved_plan")
        plan_id = self._reserve_plan_id(saved)
        plan_dir = self.plan_dir(plan_id)
        (plan_dir / "amendments").mkdir(parents=True, exist_ok=True)
        plan_file = plan_dir / "original-workplan.md"
        plan_file.write_text(plan_text, encoding="utf-8")
        if constraints:
            (plan_dir / "constraints.json").write_text(
                json.dumps(constraints, indent=2, sort_keys=True), encoding="utf-8"
            )

        try:
            interpretation = self._interpret(
                plan_text, plan_dir / "planner", preview, constraints, default_repository
            )
        except Exception as exc:
            # the reserved row must not stay PLANNING forever
            (plan_dir / "interpretation-error.txt").write_text(f"{type(exc).__name__}: {exc}", encoding="utf-8")
            self.db.execute("UPDATE plans SET state = 'FAILED' WHERE id = ?", (plan_id,))
            self.db.commit()
            raise
        (plan_dir / "interpreted-jobs.json").write_text(
            json.dumps(interpretation.raw, indent=2, sort_keys=True), encoding="utf-8"
        )
        (plan_dir / "passes.json").write_text(json.dumps({"passes": 1}), encoding="utf-8")

        # a plan that could not be interpreted is not a plan that is running
        state = "RUNNING"
        if not interpretation.jobs:
            state = "FAILED"
            reason = interpretation.error or (
                "the planner produced no executable job for this plan; the requested "
                "machine, agent or operation may not be available"
            )
            (plan_dir / "interpretation-error.txt").write_text(reason, encoding="utf-8")
            interpretation.error = reason

        self.db.execute(
            "UPDATE plans SET raw_plan_path = ?, state = ? WHERE id = ?",
            (str(plan_file), state, plan_id),
        )
        self._insert_jobs(plan_id, interpretation.jobs)
        self.db.commit()
        if state == "RUNNING":
            self.emit("started", plan_id, f"plan {plan_id} started with {len(interpretation.jobs)} job(s)")
        else:
            self.emit("failed", plan_id, f"plan {plan_id} could not be interpreted: {interpretation.error}")
        return self.plan(plan_id), interpretation

    def amend(self, plan_id: str, amendment_text: str) -> tuple[PlanView, PlanInterpretation | None]:
        """Attach an amendment to an existing plan and plan only the new text."""
        with self._lock:
            return self._amend(plan_id, amendment_text)

    def _amend(self, plan_id: str, amendment_text: str) -> tuple[PlanView, PlanInterpretation | None]:
        plan = self.plan(plan_id)
        if plan is None:
            raise ConfigError(f"unknown plan {plan_id!r}")
        plan_dir = self.plan_dir(plan_id)
        amendments_dir = plan_dir / "amendments"
        amendments_dir.mkdir(parents=True, exist_ok=True)
        existing = sorted(amendments_dir.glob("*.md"))
        number = len(existing) + 1
        (amendments_dir / f"{number:03d}.md").write_text(amendment_text, encoding="utf-8")

        existing_ids = [job.short_id for job in plan.jobs]
        interpretation = self._interpret(
            amendment_text,
            plan_dir / f"planner-{number}",
            None,
            self.constraints(plan_id),
            existing_job_ids=existing_ids,
        )
        self.db.execute(
            "UPDATE plans SET revision = revision + 1 WHERE id = ?", (plan_id,)
        )
        self._insert_jobs(plan_id, interpretation.jobs, avoid_existing=True)
        if plan.state in {"DONE", "FAILED", "BLOCKED"} and interpretation.jobs:
            self.db.execute("UPDATE plans SET state = 'RUNNING' WHERE id = ?", (plan_id,))
            self._sync_plan_state(plan)
        self.db.commit()
        return self.plan(plan_id), interpretation

    def _insert_jobs(
        self, plan_id: str, jobs: Iterable[PlannedJob], avoid_existing: bool = False
    ) -> None:
        jobs = list(jobs)
        incoming = {job.id for job in jobs}
        if len(incoming) != len(jobs) or any(not valid_job_id(job.id) or reserved_job_id(job.id) for job in jobs):
            raise ConfigError("invalid or duplicate job id; no job artifacts were written")
        taken = {row["id"].split(":", 1)[1] for row in self.db.execute(
            "SELECT id FROM jobs WHERE plan_id = ?", (plan_id,))}
        if not avoid_existing and incoming & taken:
            raise ConfigError("duplicate job id; existing job artifacts were preserved")
        # a job id that is already taken in this plan gets a fresh suffix, so an
        # amendment never silently drops work
        renames: dict[str, str] = {}
        for job in jobs:
            if not avoid_existing:
                continue
            candidate = job.id
            suffix = 2
            while candidate in taken or (candidate != job.id and candidate in incoming):
                ending = f"-{suffix}"
                candidate = f"{job.id[:80 - len(ending)]}{ending}"
                suffix += 1
            if candidate != job.id:
                renames[job.id] = candidate
                job.id = candidate
            taken.add(candidate)
        if renames:
            for job in jobs:
                job.depends_on = [renames.get(dep, dep) for dep in job.depends_on]

        root = self.plan_dir(plan_id).resolve()
        for job in jobs:
            folder = self._job_dir(plan_id, job.id)
            if folder.exists() and not folder.is_dir():
                raise ConfigError(f"job id {job.id!r} collides with plan metadata; no jobs were inserted")
            if folder.resolve().parent != root or (folder / "instructions.txt").resolve().parent != folder.resolve():
                raise ConfigError(f"job id {job.id!r} escapes its plan directory")
            if (folder / "instructions.txt").exists() and not (folder / "instructions.txt").is_file():
                raise ConfigError(f"job id {job.id!r} has invalid instruction artifacts; no jobs were inserted")
        constraints = self.constraints(plan_id)
        for job in jobs:
            job_id = f"{plan_id}:{job.id}"
            # the assigned text is an artefact, not a database column
            job_dir = self._job_dir(plan_id, job.id)
            job_dir.mkdir(parents=True, exist_ok=True)
            (job_dir / "instructions.txt").write_text(job.instructions, encoding="utf-8")
            if job.state != "BLOCKED" and job.branch_rule == "dynamic" and not job.branch:
                self._resolve_dynamic_branch(plan_id, job, constraints)
            approval = "required" if job.needs_approval else None
            result_path = None
            if job.state == "BLOCKED" and job.problems:
                result_path = self._write_result(
                    plan_id, job.id, job.machine, job.agent, "BLOCKED", "; ".join(job.problems)
                )
                self._event("job_blocked", job, plan_id, error="; ".join(job.problems))
            self.db.execute(
                "INSERT INTO jobs "
                "(id, plan_id, machine, agent, branch, mode, depends_on_json, state, "
                " result_path, remote_pid, repository, branch_rule, approval, requires_json, "
                " operator, purpose, machine_intent, needs_approval) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    job_id,
                    plan_id,
                    job.machine,
                    job.agent,
                    job.branch,
                    job.mode,
                    json.dumps(job.depends_on),
                    job.state,
                    result_path,
                    None,
                    job.repository,
                    job.branch_rule,
                    approval,
                    json.dumps(job.requires or []),
                    job.operator,
                    job.purpose,
                    job.machine,
                    int(job.needs_approval),
                ),
            )
            task_ledger.record_job(self, job_id)
            if approval:
                self._event("approval_required", job, plan_id, mode=job.mode)
                self.emit(
                    "approval",
                    plan_id,
                    f"job {job_id} ({job.mode} on {job.machine}) waits for approval",
                    extra={"job_id": job_id},
                )

    def _resolve_dynamic_branch(
        self, plan_id: str, job: PlannedJob, constraints: dict[str, Any] | None
    ) -> None:
        """Name a dynamic branch from the plan's or the repository's pattern."""
        try:
            repo = self.config.repository(job.repository)
        except ConfigError as exc:
            job.problems.append(str(exc))
            job.state = "BLOCKED"
            return
        pattern = (constraints or {}).get("branch_pattern") or repo.branch_pattern
        if not pattern:
            job.problems.append(
                f"the job asks for a dynamic branch but neither the plan nor repository "
                f"{repo.name!r} sets a branch pattern"
            )
            job.state = "BLOCKED"
            return
        try:
            inputs_file = self._job_dir(plan_id, job.id) / "branch-inputs.json"
            values = {"plan_id": plan_id, "job_id": job.id, "task": job.instructions, "repository": repo.name}
            if inputs_file.is_file():
                original = json.loads(inputs_file.read_text(encoding="utf-8"))
                date = original.get("date") if isinstance(original, dict) else None
                if (not isinstance(date, str) or not re.fullmatch(r"[0-9]{8}", date)
                        or original != {**values, "date": date}):
                    raise ValueError("the recorded dynamic branch inputs do not match this job")
                values["date"] = date
            else:
                # Upgrade compatibility: use the persisted job creation time
                # (including amendments), or the plan's time for older ledgers.
                existing = self.db.execute("SELECT * FROM jobs WHERE id=?", (f"{plan_id}:{job.id}",)).fetchone()
                created = self.db.execute("SELECT created_utc FROM work_tasks WHERE source_key=?",
                                          (f"job:{plan_id}:{job.id}",)).fetchone() if existing else None
                if existing and created is None:
                    created = self.db.execute("SELECT created_utc FROM plans WHERE id=?", (plan_id,)).fetchone()
                values["date"] = (datetime.fromisoformat(created["created_utc"]).astimezone(timezone.utc)
                                  if created else datetime.now(timezone.utc)).strftime("%Y%m%d")
                if existing and existing["branch"]:
                    # A blocked job may first have received its name days after
                    # creation. Match the persisted branch against recorded run
                    # dates, rather than publishing an incorrect creation date.
                    dates = [values["date"]]
                    for event in self.db.execute(
                            "SELECT utc FROM events WHERE job_id=? AND branch=? AND kind='job_started' ORDER BY id",
                            (existing["id"], existing["branch"])):
                        dates.append(datetime.fromisoformat(event["utc"]).astimezone(timezone.utc).strftime("%Y%m%d"))
                    result = self.job_result(self._job_view(existing)) or {}
                    if (self._result_matches(self._job_view(existing), result) and result.get("started_utc")):
                        dates.append(datetime.fromisoformat(result["started_utc"]).astimezone(timezone.utc).strftime("%Y%m%d"))
                    matches = [date for date in dict.fromkeys(dates)
                               if render_branch_name(pattern, {**values, "date": date}) == existing["branch"]]
                    if not matches:
                        raise ValueError("the recorded dynamic branch has no matching historical derivation date")
                    values["date"] = matches[0]
            name = render_branch_name(pattern, values)
        except (OSError, ValueError, TypeError) as exc:
            job.problems.append(str(exc))
            job.state = "BLOCKED"
            return
        protected = protected_set(repo.protected_branches, self.config.worker.protected_branches)
        if not protected_write_allowed(name, protected, (), False):
            job.problems.append(f"the dynamic branch name {name!r} is a protected branch")
            job.state = "BLOCKED"
            return
        if not inputs_file.is_file():
            try:
                temporary = inputs_file.with_suffix(".json.tmp")
                temporary.write_text(json.dumps(values, sort_keys=True), encoding="utf-8")
                os.replace(temporary, inputs_file)
            except OSError as exc:
                job.problems.append(f"could not record dynamic branch inputs: {exc}")
                job.state = "BLOCKED"
                return
        job.branch = name

    def _write_result(
        self, plan_id: str, short_id: str, machine: str, agent: str, state: str, error: str
    ) -> str:
        local_dir = self._job_dir(plan_id, short_id)
        local_dir.mkdir(parents=True, exist_ok=True)
        path = local_dir / "result.json"
        path.write_text(
            json.dumps(
                {
                    "plan_id": plan_id,
                    "job_id": short_id,
                    "machine": machine,
                    "agent": agent,
                    "state": state,
                    "error": error,
                    "finished_utc": _now(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return str(path)

    # -- saved plans, approvals, notifications ------------------------------
    def constraints(self, plan_id: str) -> dict[str, Any] | None:
        path = self.plan_dir(plan_id) / "constraints.json"
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None

    def run_saved_plan(self, name: str, now: datetime | None = None) -> PlanView:
        """Start one run of a saved plan now (a schedule or the owner asked)."""
        saved = self.config.saved_plans.get(name)
        if saved is None:
            raise ConfigError(f"saved plan {name!r} is not configured")
        check = saved_plans.validate_saved_plan(self.config, saved_plans.fields_of(saved))
        if not check["ok"]:
            raise ConfigError(
                f"saved plan {name!r} is incomplete: "
                + "; ".join(i["message"] for i in check["issues"] if i["level"] != "warning")
            )
        view, _ = self.create_plan(
            saved_plans.run_text(saved), constraints=saved_plans.constraints_for(saved)
        )
        schedules.record_run(self, name, view.id, now or datetime.now(timezone.utc))
        return view

    def approve(self, plan_id: str, job_id: str) -> str:
        """Let a job that waits for approval be dispatched."""
        with self._lock:
            full_id = job_id if ":" in job_id else f"{plan_id}:{job_id}"
            row = self.db.execute(
                "SELECT state, approval FROM jobs WHERE id = ? AND plan_id = ?", (full_id, plan_id)
            ).fetchone()
            if row is None:
                raise ConfigError(f"unknown job {full_id!r}")
            if row["approval"] != "required":
                raise ConfigError(f"job {full_id!r} is not waiting for approval")
            if row["state"] != "QUEUED":
                raise ConfigError(f"job {full_id!r} is {row['state']}, not waiting to run")
            self.db.execute("UPDATE jobs SET approval = 'granted' WHERE id = ?", (full_id,))
            self.db.commit()
            return full_id

    def emit(
        self,
        event: str,
        plan_id: str,
        message: str,
        saved_plan: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> list[str]:
        constraints = self.constraints(plan_id) if plan_id else None
        if saved_plan is None and constraints:
            saved_plan = constraints.get("saved_plan")
        notify_list = None
        if saved_plan and saved_plan in self.config.saved_plans:
            notify_list = list(self.config.saved_plans[saved_plan].notify) or ["none"]
        return notify.notify(
            self.config, event, plan_id, message, notify_list, saved_plan=saved_plan, extra=extra
        )

    # -- reads -----------------------------------------------------------
    def plan(self, plan_id: str) -> PlanView | None:
        row = self.db.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
        if row is None:
            return None
        jobs = [self._job_view(r) for r in self.db.execute(
            "SELECT * FROM jobs WHERE plan_id = ? ORDER BY id", (plan_id,)
        )]
        return PlanView(
            id=row["id"],
            revision=row["revision"],
            raw_plan_path=row["raw_plan_path"],
            state=row["state"],
            created_utc=row["created_utc"],
            jobs=jobs,
            saved_plan=row["saved_plan"],
        )

    def plans(self) -> list[PlanView]:
        ids = [r["id"] for r in self.db.execute("SELECT id FROM plans ORDER BY created_utc")]
        return [p for p in (self.plan(i) for i in ids) if p is not None]

    def _job_view(self, row: sqlite3.Row) -> JobView:
        return JobView(
            id=row["id"],
            plan_id=row["plan_id"],
            machine=row["machine"],
            agent=row["agent"],
            branch=row["branch"],
            mode=row["mode"],
            depends_on=json.loads(row["depends_on_json"]),
            state=row["state"],
            result_path=row["result_path"],
            remote_pid=row["remote_pid"],
            repository=row["repository"],
            branch_rule=row["branch_rule"],
            approval=row["approval"],
            requires=json.loads(row["requires_json"] or "[]"),
            operator=row["operator"],
            purpose=row["purpose"],
            stop_requested=bool(row["stop_requested"]),
            attempt=row["attempt"],
            machine_intent=row["machine_intent"],
            needs_approval=bool(row["needs_approval"]) if row["needs_approval"] is not None else None,
            dispatch_dir=row["dispatch_dir"],
            launch_protocol=row["launch_protocol"],
        )

    def job_result(self, job: JobView) -> dict[str, Any] | None:
        folder = self._job_dir(job.plan_id, job.short_id)
        result = None
        if job.result_path:
            path = Path(job.result_path)
            if not path.resolve().is_relative_to(folder.resolve()):
                raise ConfigError("job result escapes its plan directory")
            if path.is_file():
                try:
                    result = json.loads(path.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    pass
        retry_error = folder / "retry-error.txt"
        if job.state == "BLOCKED" and retry_error.is_file():
            return {**(result or {}), "state": "BLOCKED", "error": retry_error.read_text(encoding="utf-8")}
        return result

    # -- ssh helpers ------------------------------------------------------
    def _ssh_argv(self, machine: MachineConfig, remote_command: str) -> list[str]:
        target = machine.ssh or ""
        if machine.ssh_user:
            target = f"{machine.ssh_user}@{target}"
        argv = ["ssh"]
        argv.extend(machine.ssh_options)
        argv.extend(
            [
                "-o",
                f"ConnectTimeout={self.config.dispatch.ssh_connect_timeout}",
                "-o",
                "BatchMode=yes",
            ]
        )
        argv.append("--")   # the target is a host, never an option
        argv.append(target)
        argv.append(remote_command_for(machine.remote_shell, remote_command))
        return argv

    def _run_remote(
        self,
        machine: MachineConfig,
        remote_command: str,
        stdin_data: bytes | None = None,
        timeout: int | None = None,
    ) -> tuple[int, str, str]:
        if machine.local:
            argv = ["/bin/sh", "-c", remote_command]
        else:
            argv = self._ssh_argv(machine, remote_command)
        retries = self.config.dispatch.wsl_launch_retries if machine.remote_shell == "windows-wsl" else 0
        for attempt in range(retries + 1):
            try:
                completed = subprocess.run(
                    argv,
                    input=stdin_data,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=timeout or self.config.dispatch.remote_command_timeout,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                return 124, "", "remote command timed out"
            except FileNotFoundError as exc:
                return 127, "", f"cannot reach machine {machine.name!r}: {exc}"
            out, err = _text(completed.stdout), _text(completed.stderr)
            # wsl.exe could not reach WSL: nothing ran there, so sending it again is safe
            if completed.returncode == 0 or WSL_LAUNCH_FAILURE not in out + err or attempt == retries:
                break
        if completed.returncode != 0 and not err.strip():
            err = out   # Windows tools print their errors on stdout
        return completed.returncode, out, err

    def _put_remote_file(
        self, machine: MachineConfig, remote_path: str, content: bytes
    ) -> tuple[int, str]:
        quoted = shlex.quote(remote_path)
        return self._run_remote(machine, f"mkdir -p $(dirname {quoted}) && cat > {quoted}", content)

    # -- dispatch ---------------------------------------------------------
    def _branch_writer(
        self, branch: str | None, plan_id: str, job_id: str, repository: str | None = None
    ) -> str | None:
        """Return the id of the running writing job that already owns the branch."""
        return fleet.branch_owner(self.db, self.config, repository, branch, job_id)

    def _job_instructions(self, plan: PlanView, job: JobView) -> str:
        path = self._job_dir(plan.id, job.short_id) / "instructions.txt"
        if path.is_file():
            return path.read_text(encoding="utf-8")
        return ""

    def _build_prompt(self, plan: PlanView, job: JobView, plan_text: str) -> str:
        worker = self.config.worker
        parts: list[str] = []
        if worker.include_full_plan:
            parts.append("=== USER WORKPLAN (verbatim — this is your authority) ===")
            parts.append(plan_text)
            parts.append("=== END USER WORKPLAN ===")
            parts.append("")
        parts.append("=== YOUR ASSIGNED TASK ===")
        parts.append(self._job_instructions(plan, job))
        parts.append("")
        if worker.governing_files:
            parts.append(
                "Repository governing files you must read in the checkout before acting: "
                + ", ".join(worker.governing_files)
            )
        if worker.extra_instructions:
            parts.append("")
            parts.append(worker.extra_instructions)
        parts.append("")
        parts.append(
            "Report what actually happened: real command exit codes, real file paths, "
            "real commit SHAs. Do not claim success you did not observe."
        )
        return "\n".join(parts)

    def _lock_path(self, machine: MachineConfig, checkout: str) -> str:
        """The worker's lock: one per machine, or one per checkout when it runs several jobs.

        Even with dedicated worktrees, jobs on one checkout share its branches, and the
        worker's branch evidence covers the whole repository; so one job at a time per
        checkout keeps that evidence sound.
        """
        state_dir = self._remote_state_dir(machine)
        if self.config.machine_capacity(machine) <= 1:
            return str(state_dir / self.config.worker.lock_file)
        safe = "".join(c if c.isalnum() else "_" for c in checkout).strip("_")[-120:]
        return str(state_dir / "locks" / f"{safe}.lock")

    def _bot_model(self, operator: str | None, harness: str) -> tuple[str, str]:
        """(model, effort) a Bot chose for this harness; empty strings keep the harness defaults."""
        bot = self.config.operators.get(operator or "")
        return self.config.model_for(bot, harness) if bot else ("", "")

    def _payload(
        self, plan: PlanView, job: JobView, plan_text: str, prompt: str, machine: MachineConfig
    ) -> dict[str, Any]:
        agent = self.config.agent(job.agent)
        mode_cfg = self.config.mode(job.mode)
        repo = self.config.repository(job.repository)
        checkout = self.config.checkout(machine, repo.name) or ""
        return {
            "plan_id": plan.id,
            "job_id": job.short_id,
            "attempt": job.attempt,
            "machine": machine.name,
            "agent_name": agent.name,
            "bot_id": job.operator,
            "bot_instructions": self.config.operators[job.operator].instructions if job.operator in self.config.operators else "",
            "bot_personality": self.config.operators[job.operator].personality if job.operator in self.config.operators else "",
            "bot_roles": (roles.guidance(self.config, self.config.operators[job.operator])
                          if job.operator in self.config.operators else ""),
            "mode": job.mode,
            "branch": job.branch,
            "repository": repo.name,
            "repo": checkout,
            "worktree_root": machine.worktree_root,
            "create_worktree": machine.create_worktree,
            "cleanup_worktree": machine.cleanup_worktree,
            "prompt": prompt,
            "instructions": self._job_instructions(plan, job),
            "plan_file": str(self.plan_workplan_path(plan)),
            "lock_path": self._lock_path(machine, checkout),
            "git": {
                "allowed_remotes": list(repo.allowed_remotes),
                "remote_url": repo.remote_url,
                "fetch_before_run": repo.fetch_before_run or self.config.git.fetch_before_run,
            },
            "branch_policy": {
                "protected": list(
                    protected_set(repo.protected_branches, self.config.worker.protected_branches)
                ),
                "allow_protected_writes": list(repo.allow_protected_writes),
                "create_branch": job.branch_rule == "dynamic",
                "base_ref": repo.base_branch,
            },
            "worker": {
                "governing_files": list(self.config.worker.governing_files),
                "extra_instructions": self.config.worker.extra_instructions,
                "include_full_plan": self.config.worker.include_full_plan,
                "verify_remote_before_run": self.config.worker.verify_remote_before_run,
                "require_clean_worktree": self.config.worker.require_clean_worktree,
                "result_file": self.config.worker.result_file,
                "lock_file": self.config.worker.lock_file,
                "lock_wait_seconds": self.config.worker.lock_wait_seconds,
                "protected_branches": list(self.config.worker.protected_branches),
                "detect_foreign_agents": self.config.worker.detect_foreign_agents,
                "block_on_foreign_agent": self.config.worker.block_on_foreign_agent,
                "stop_job_processes": self.config.worker.stop_job_processes,
                "remove_job_containers": self.config.worker.remove_job_containers,
                "job_process_grace_seconds": self.config.worker.job_process_grace_seconds,
                "wip_patch_max_bytes": self.config.worker.wip_patch_max_bytes,
                "leftover_cleanup_image": self.config.worker.leftover_cleanup_image,
            },
            # an earlier attempt's unfinished work, left by the loop in the job folder
            "resume": self._resume_work(plan, job),
            "previous_attempt": self._previous_attempt(plan, job),
            "agent": {
                "name": agent.name,
                "command": agent.command,
                "args": args_with_model(agent, job.mode, *self._bot_model(job.operator, agent.name)),
                "prompt_via": agent.prompt_via,
                "sandbox": agent.sandbox_by_mode.get(job.mode, ""),
                "timeout_seconds": agent.timeout_seconds,
                "message_file": agent.message_file,
                "output_file": agent.output_file,
                "require_nonempty_output": agent.require_nonempty_output,
                "prompt_content": agent.prompt_content,
                "env": dict(agent.env),
            },
            "writes": mode_cfg.writes,
            "mode_allows_branch_creation": mode_cfg.allows_branch_creation,
            "mode_allows_main": mode_cfg.allows_main,
        }

    def _resume_work(self, plan: PlanView, job: JobView) -> dict[str, Any] | None:
        path = self._job_dir(plan.id, job.short_id) / "resume.json"
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            raise ConfigError("saved retry work is invalid; refusing to discard it")

    def _previous_attempt(self, plan: PlanView, job: JobView) -> dict[str, Any] | None:
        path = self._job_dir(plan.id, job.short_id) / "previous-attempt.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

    def _prepare_retry(self, plan: PlanView, job: JobView, previous: dict[str, Any] | None) -> None:
        """Verify and preserve the previous attempt before any worker can overwrite it."""
        folder = self._job_dir(plan.id, job.short_id)
        archive = folder / "attempts" / str(job.attempt)
        prepared = archive / "prepared.json"

        def atomic_json(path: Path, value: Any) -> None:
            temporary = path.with_suffix(".json.tmp")
            temporary.write_text(json.dumps(value), encoding="utf-8")
            os.replace(temporary, path)

        def activate(evidence: dict[str, Any]) -> None:
            for name, key in (("resume.json", "resume"), ("previous-attempt.json", "identity")):
                if evidence[key] is None:
                    (folder / name).unlink(missing_ok=True)
                else:
                    atomic_json(folder / name, evidence[key])
            for name in ("result.json", "agent.log", "wip.patch", "wip-head.patch", "launch-evidence.json"):
                (folder / name).unlink(missing_ok=True)

        if prepared.is_file():
            # The receipt was published before active files changed. A restart
            # before the DB attempt increment replays exactly that preparation.
            activate(json.loads(prepared.read_text(encoding="utf-8")))
            return
        previous = previous or {}
        wip = previous.get("wip") or {}
        if wip.get("error"):
            raise ConfigError(f"unfinished work could not be saved: {wip['error']}")

        def verified(saved: dict[str, Any]) -> dict[str, Any]:
            name = saved["patch"]
            if name not in {"wip.patch", "wip-head.patch"}:
                raise ConfigError("invalid unfinished work patch name")
            patch_file = folder / name
            if not patch_file.is_file():
                raise ConfigError("unfinished work patch is missing; retry was not queued")
            patch = patch_file.read_bytes()
            digest = hashlib.sha256(patch).hexdigest()
            if (len(patch) != saved.get("bytes") or len(patch) > self.config.worker.wip_patch_max_bytes
                    or not re.fullmatch(r"[0-9a-f]{40,64}", str(saved.get("base_sha") or ""))
                    or (saved.get("sha256") and digest != saved["sha256"])):
                raise ConfigError("unfinished work patch failed verification; retry was not queued")
            return {**saved, "from_plan": plan.id, "patch_b64": base64.b64encode(patch).decode("ascii"),
                    "sha256": digest, "required": True}

        resume = verified(wip) if wip.get("patch") else None
        if resume and wip.get("head"):
            resume["head"] = verified(wip["head"])
        archive.mkdir(parents=True, exist_ok=True)
        # retry-error.txt describes the latest preparation/validation failure.
        # It is mutable controller state, not immutable worker attempt evidence.
        for name in ("result.json", "agent.log", "wip.patch", "wip-head.patch", "resume.json", "previous-attempt.json", "launch-evidence.json"):
            source = folder / name
            if source.is_file():
                # Retry preparation may have been interrupted: never overwrite saved evidence.
                target = archive / name
                if target.exists() and target.read_bytes() != source.read_bytes():
                    raise ConfigError("retry archive already contains different evidence")
                temporary = target.with_suffix(target.suffix + ".tmp")
                temporary.write_bytes(source.read_bytes())
                os.replace(temporary, target)
        # A worker that ran owns the new work snapshot, including an empty one.
        # Dispatch/preflight failures retain the input they have not consumed.
        executed = previous.get("agent_started") or "agent_exit_code" in previous or any(
            command.get("argv", [])[:1] == ["<agent>"] for command in previous.get("commands", []))
        if not executed:
            # Stop can interrupt restoring the input before the agent starts.
            # Such a partial snapshot must not replace the complete saved work.
            resume = self._resume_work(plan, job) or resume
        identity = self._previous_attempt(plan, job)
        # Record the previous attempt's actual branch identity, not just its requested name.
        if previous.get("worktree") and previous.get("end_sha"):
            identity = {key: previous.get(key) for key in
                        ("plan_id", "job_id", "machine", "branch", "worktree", "end_sha", "attempt")}
            # Baseline workers did not emit branch/attempt. The worker still
            # proves the expected worktree, local branch and exact tip before
            # accepting this legacy identity.
            if ("branch" not in previous and "attempt" not in previous and job.attempt == 0
                    and previous.get("plan_id") == plan.id and previous.get("job_id") == job.short_id
                    and previous.get("machine") == job.machine):
                identity.update(branch=job.branch, attempt=0)
        evidence = {"resume": resume, "identity": identity, "dispatch_dir": job.dispatch_dir}
        atomic_json(prepared, evidence)
        activate(evidence)

    def _dispatch(self, plan: PlanView, job: JobView, machine: MachineConfig | None = None) -> str | None:
        """Dispatch one job; return an error message when it could not start."""
        try:
            machine = machine or self.config.machine(job.machine)
            repo = self.config.repository(job.repository)
            mode_cfg = self.config.mode(job.mode)
        except ConfigError as exc:
            return str(exc)
        if not machine.enabled:
            return f"machine {machine.name!r} is disabled"
        if not self.config.checkout(machine, repo.name):
            return f"machine {machine.name!r} has no configured checkout of repository {repo.name!r}"
        protected = protected_set(repo.protected_branches, self.config.worker.protected_branches)
        if (
            mode_cfg.writes
            and job.branch
            and not protected_write_allowed(
                job.branch, protected, repo.allow_protected_writes, mode_cfg.allows_main
            )
        ):
            return (
                f"branch {job.branch!r} is protected in repository {repo.name!r}; the "
                "configuration does not allow this job to write to it"
            )
        if job.machine != machine.name:
            # an `any` job is pinned to the machine the fleet chose
            self.db.execute("UPDATE jobs SET machine = ? WHERE id = ?", (machine.name, job.id))
            job.machine = machine.name

        plan_text = self.plan_workplan_path(plan).read_text(encoding="utf-8")
        job_dir = self._job_dir(plan.id, job.short_id)
        job_dir.mkdir(parents=True, exist_ok=True)
        instructions = self._job_instructions(plan, job)
        if not instructions:
            return f"no instructions recorded for job {job.short_id}"
        (job_dir / "instructions.txt").write_text(instructions, encoding="utf-8")

        prompt = self._build_prompt(plan, job, plan_text)
        try:
            payload = self._payload(plan, job, plan_text, prompt, machine)
            remote_dir = (self._remote_state_dir(machine) / "jobs" / plan.id / job.short_id
                          / f"attempt-{job.attempt}-{uuid.uuid4().hex}")
            payload["dispatch_id"] = remote_dir.name
        except ConfigError as exc:
            return str(exc)
        remote_dir_str = str(remote_dir)
        # a result left by an earlier attempt (for example "machine busy") must not
        # be collected as this attempt's result
        code, _, err = self._run_remote(
            machine,
            f"rm -f {shlex.quote(remote_dir_str + '/' + self.config.worker.result_file)}",
        )
        if code != 0:
            return f"cannot clear the previous result on {machine.name}: {err.strip()[:400]}"
        code, _, err = self._put_remote_file(
            machine, f"{remote_dir_str}/payload.json", json.dumps(payload, indent=2).encode()
        )
        if code != 0:
            return f"cannot deliver payload to {machine.name}: {err.strip()[:400]}"

        # ship the worker and the modules it needs
        here = Path(__file__).resolve().parent
        for module in WORKER_MODULES:
            code, _, err = self._put_remote_file(
                machine, f"{remote_dir_str}/{module}", (here / module).read_bytes()
            )
            if code != 0:
                return f"cannot deliver {module} to {machine.name}: {err.strip()[:400]}"

        # Commit ownership before a launch can reach the machine. A failed SSH
        # reply cannot prove that the detached worker did not start.
        self.db.execute(
            "UPDATE jobs SET state='RUNNING', remote_pid=NULL, dispatch_dir=?, result_path=?, launch_protocol='flock-v1' WHERE id=?",
            (remote_dir_str, str(job_dir / "result.json"), job.id),
        )
        self.db.commit()
        job.dispatch_dir = remote_dir_str
        job.launch_protocol = "flock-v1"
        start_command = _start_command(machine, remote_dir_str, f"tessallite-bot-{plan.id}-{job.short_id}-{remote_dir.name}")
        code, out, err = self._run_remote(machine, start_command)
        if code != 0:
            (job_dir / "launch-error.txt").write_text(
                f"worker launch acknowledgement unavailable; ownership retained: {err.strip()[:400]}",
                encoding="utf-8")
            self._event("job_started", job, plan.id, launch_uncertain=True)
            self.db.commit()
            return None
        pid_text = out.strip().splitlines()[-1].strip() if out.strip() else ""
        try:
            remote_pid = int(pid_text)
        except ValueError:
            remote_pid = None

        self.db.execute(
            "UPDATE jobs SET state = 'RUNNING', remote_pid = ?, result_path = ? WHERE id = ?",
            (remote_pid, str(job_dir / "result.json"), job.id),
        )
        self._event("job_started", job, plan.id, harness=job.agent, purpose=job.purpose)
        self.db.commit()
        return None

    # -- event loop -------------------------------------------------------
    def tick(self) -> int:
        """One scheduler pass: collect results, then dispatch what is ready.

        Returns the number of jobs whose state changed (results collected,
        jobs dispatched, jobs blocked).  The scheduler lock makes sure that a
        web console and a separate ``tessallite-bot watch`` process never dispatch
        the same job twice.
        """
        with self._scheduler_lock() as lock:
            if not lock.acquired:
                return 0
            with self._lock:
                changed = 0
                for plan in self.plans():
                    if plan.state == "STOPPED":
                        # Pausing dispatch does not prove remote workers have terminated.
                        changed += self._collect_results(plan)
                        continue
                    if plan.state != "RUNNING":
                        continue
                    changed += self._collect_results(plan)
                    changed += self._block_unreachable_dependents(plan)
                    changed += self._dispatch_ready(plan)
                    # reflect reality first, so a slow follow-up pass cannot leave a
                    # finished plan looking active
                    changed += self._sync_plan_state(plan)
                    changed += self._maybe_follow_up(plan)
                    if self._sync_plan_state(plan):
                        changed += 1
                busy = {row["machine"] for row in self.db.execute("SELECT machine FROM jobs WHERE state = 'RUNNING'")}
                self.awake.update(self.config, busy)
            # saved plans on a schedule; planning may take a while, so this runs
            # outside the state lock (create_plan takes it itself)
            try:
                changed += len(schedules.run_due(self))
            except Exception as exc:  # a broken schedule must never stop dispatch
                (self.config.paths.state_root / "schedule-error.txt").write_text(
                    f"{_now()} {type(exc).__name__}: {exc}", encoding="utf-8"
                )
            return changed

    def _sync_plan_state(self, plan: PlanView) -> int:
        """Reflect the jobs' state in the plan state.

        A plan whose jobs have all finished is no longer active: it becomes
        DONE, FAILED, BLOCKED or STOPPED, so the console (and the "Active
        Dispatches" metric) never reports a finished plan as running.
        """
        rows = self.db.execute(
            "SELECT state FROM jobs WHERE plan_id = ?", (plan.id,)
        ).fetchall()
        if not rows:
            return 0
        states = {row["state"] for row in rows}
        if states & {"QUEUED", "RUNNING"}:
            return 0
        if "FAILED" in states:
            terminal = "FAILED"
        elif "BLOCKED" in states:
            terminal = "BLOCKED"
        elif "STOPPED" in states:
            terminal = "STOPPED"
        else:
            terminal = "DONE"
        current = self.db.execute(
            "SELECT state FROM plans WHERE id = ?", (plan.id,)
        ).fetchone()
        if current is None or current["state"] == terminal:
            return 0
        self.db.execute("UPDATE plans SET state = ? WHERE id = ?", (terminal, plan.id))
        self.db.commit()
        event = {"DONE": "finished", "FAILED": "failed", "BLOCKED": "blocked", "STOPPED": "stopped"}
        self.emit(event[terminal], plan.id, f"plan {plan.id} ended {terminal}")
        return 1

    def _scheduler_lock(self, *, blocking: bool = False):
        """Serialize dispatch and retry; only explicit commands wait for the lock."""
        return _FileLock(self.config.paths.state_root / "coordinator.lock", blocking=blocking)

    def _collect_results(self, plan: PlanView) -> int:
        changed = 0
        for job in plan.jobs:
            if job.state != "RUNNING":
                continue
            if job.stop_requested:
                if self._try_stop(job):
                    changed += 1
                continue
            collected = self._collect_job_result(plan, job)
            if collected:
                changed += 1
                continue
            if collected is None:
                worker = self._worker_state(job)
                self._note_machine_answer(job.machine, worker != "unknown")
                if worker == "unknown":
                    self._note_unreachable(plan, job)
                elif worker == "alive":
                    self._fetch_live_log(plan, job)
                continue
            # no result yet.  An unreachable machine says nothing about the
            # worker: the job stays RUNNING (and keeps its branch) until the
            # machine answers again.
            worker = self._worker_state(job)
            self._note_machine_answer(job.machine, worker != "unknown")
            if worker == "alive":
                self._fetch_live_log(plan, job)
                continue
            if worker == "unknown":
                self._note_unreachable(plan, job)
                continue
            # The worker is gone.  It writes its result and then exits, so look
            # once more: it may have finished between the two checks.
            collected = self._collect_job_result(plan, job)
            if collected:
                changed += 1
                continue
            if collected is None:
                continue
            path = self._write_result(
                plan.id, job.short_id, job.machine, job.agent, "FAILED",
                "the worker process is gone and produced no result file",
            )
            self._event("job_failed", job, plan.id, error="the worker process is gone and produced no result file")
            self.db.execute(
                "UPDATE jobs SET state = 'FAILED', result_path = ? WHERE id = ?", (path, job.id)
            )
            changed += 1
        self.db.commit()
        return changed

    def _event(self, kind: str, job: JobView | PlannedJob | None = None, plan_id: str | None = None, **detail: Any) -> None:
        """Record one observed fact about a job (see events.py)."""
        if job is not None:
            job_id = job.id if ":" in str(job.id) else f"{plan_id}:{job.id}"
            repository = getattr(job, "repository", None)
            try:
                repository = self.config.repository(repository).name
            except ConfigError:
                pass
            events.record(
                self.db, kind,
                plan_id=plan_id or job_id.split(":", 1)[0], job_id=job_id, machine=job.machine,
                repository=repository, branch=job.branch, operator=getattr(job, "operator", None), **detail,
            )
            task_ledger.record_job(self, job_id)
        else:
            events.record(self.db, kind, plan_id=plan_id, **detail)

    def _dispatch_probe(self, job: JobView, *, stop: bool = False) -> str:
        machine = self.config.machines.get(job.machine)
        if machine is None:
            return "unknown"
        legacy = job.launch_protocol in {None, "legacy-fenced-v1"}
        try:
            folder = self._legacy_dispatch_dir(job, machine) or self._remote_job_dir(job.plan_id, machine, job.short_id)
        except ConfigError:
            return "unknown"
        # Upgrade the probe, not the running worker. Old dispatches did not
        # contain this recovery protocol, and current workers may predate it.
        here = Path(__file__).resolve().parent
        for source, destination in (("launch.py", "recovery/launch.py"), ("job_sweep.py", "recovery/job_sweep.py")):
            code, _, _ = self._put_remote_file(machine, str(folder / destination), (here / source).read_bytes())
            if code != 0:
                return "unknown"
        expected = {"plan_id": job.plan_id, "job_id": job.short_id, "machine": job.machine,
                    "attempt": job.attempt, "dispatch_id": folder.name}
        contract = {"repo": self.config.checkout(machine, job.repository), "branch": job.branch,
                    "agent_name": job.agent}
        command = (f"cd {shlex.quote(str(folder))} && {shlex.quote(machine.python)} recovery/launch.py "
                   f"{'stop' if stop else 'probe'} --identity {shlex.quote(json.dumps(expected))}")
        if legacy:
            command += f" --contract {shlex.quote(json.dumps(contract))}"
        code, out, _ = self._run_remote(machine, command)
        if code != 0:
            return "unknown"
        try:
            evidence = json.loads(out)
        except ValueError:
            return "unknown"
        if not isinstance(evidence, dict) or any(evidence.get(k) != v for k, v in expected.items()):
            return "unknown"
        state = evidence.get("state")
        if state not in {"alive", "dead"}:
            return "unknown"
        if legacy:
            self.db.execute("UPDATE jobs SET dispatch_dir=?,launch_protocol='legacy-fenced-v1' WHERE id=?",
                            (str(folder), job.id))
            job.dispatch_dir = str(folder)
            job.launch_protocol = "legacy-fenced-v1"
        # Retain exactly the verified reply with the local attempt evidence.
        (self._job_dir(job.plan_id, job.short_id) / "launch-evidence.json").write_text(
            json.dumps(evidence, sort_keys=True), encoding="utf-8")
        return state

    def _worker_state(self, job: JobView) -> str:
        """'alive', 'dead', or 'unknown' when the machine cannot be asked.

        Only an answer from the machine proves the worker gone; an SSH failure
        or timeout proves nothing.
        """
        if job.dispatch_dir or job.launch_protocol in {"flock-v1", "legacy-fenced-v1"} or not job.remote_pid:
            return self._dispatch_probe(job)
        machine = self.config.machines.get(job.machine)
        if machine is None or not job.remote_pid:
            return "unknown"
        code, out, _ = self._run_remote(
            machine,
            f"if kill -0 {int(job.remote_pid)} 2>/dev/null; then echo worker-alive; "
            f"else echo worker-dead; fi",
        )
        if code == 0 and "worker-alive" in out:
            return "alive"
        if code == 0 and "worker-dead" in out:
            return "dead"
        return "unknown"

    def _worker_alive(self, job: JobView) -> bool:
        return self._worker_state(job) == "alive"

    def _remote_state_dir(self, machine: MachineConfig) -> Path:
        path = Path(machine.remote_state_dir)
        if machine.local:
            return path.expanduser()
        if path.is_absolute():
            return path
        if machine.remote_state_dir.startswith("~") and path.parts[0] != "~":
            raise ConfigError("remote_state_dir supports only the worker's own home (~)")
        key = (machine.name, machine.ssh, machine.ssh_user, machine.ssh_options, machine.remote_shell)
        if key not in self._remote_homes:
            code, out, _ = self._run_remote(machine, 'printf \'%s\\n\' "$HOME"')
            home = out.strip().splitlines()[-1] if out.strip() else ""
            if code != 0 or not Path(home).is_absolute():
                raise ConfigError(f"cannot resolve the home directory on {machine.name}")
            self._remote_homes[key] = Path(home)
        relative = Path(*path.parts[1:]) if path.parts and path.parts[0] == "~" else path
        return self._remote_homes[key] / relative

    def _remote_job_dir(self, plan_id: str, machine: MachineConfig, short_id: str) -> Path:
        self._job_dir(plan_id, short_id)
        row = self.db.execute("SELECT dispatch_dir, machine FROM jobs WHERE id=?",
                              (f"{plan_id}:{short_id}",)).fetchone()
        if row and row["dispatch_dir"] and row["machine"] == machine.name:
            return Path(row["dispatch_dir"])
        return self._remote_state_dir(machine) / "jobs" / plan_id / short_id

    def _result_matches(self, job: JobView, result: Any) -> bool:
        if not isinstance(result, dict):
            return False
        if any(result.get(key) != value for key, value in
               (("plan_id", job.plan_id), ("job_id", job.short_id), ("machine", job.machine))):
            return False
        if job.dispatch_dir and re.fullmatch(r"attempt-[0-9]+-[0-9a-f]{32}", Path(job.dispatch_dir).name):
            return (result.get("attempt") == job.attempt
                    and result.get("dispatch_id") == Path(job.dispatch_dir).name)
        # A baseline result can only belong to the original attempt.
        return result.get("attempt", 0) == job.attempt

    def _legacy_dispatch_dir(self, job: JobView, machine: MachineConfig) -> Path | None:
        """Recover the old controller-expanded location only with its payload proof."""
        if job.dispatch_dir or job.attempt:
            return None
        legacy = Path(machine.remote_state_dir).expanduser() / "jobs" / job.plan_id / job.short_id
        code, out, _ = self._run_remote(machine, f"cat {shlex.quote(str(legacy / 'payload.json'))} 2>/dev/null")
        if code != 0:
            return None
        try:
            payload = json.loads(out)
        except (ValueError, TypeError):
            return None
        if (not self._result_matches(job, payload) or payload.get("branch") != job.branch
                or payload.get("repo") != self.config.checkout(machine, job.repository)
                or payload.get("agent_name") != job.agent):
            return None
        self.db.execute("UPDATE jobs SET dispatch_dir=? WHERE id=?", (str(legacy), job.id))
        job.dispatch_dir = str(legacy)
        return legacy

    def _fetch_live_log(self, plan: PlanView, job: JobView) -> None:
        """Copy the running agent's log so far, for the logs card and stream."""
        machine = self.config.machines.get(job.machine)
        if machine is None:
            return
        try:
            remote_log = self._remote_job_dir(plan.id, machine, job.short_id) / "agent.log"
        except ConfigError:
            return
        code, text, _ = self._run_remote(
            machine, f"tail -c {LIVE_LOG_BYTES} {shlex.quote(str(remote_log))} 2>/dev/null"
        )
        if code == 0 and text:
            local_dir = self._job_dir(plan.id, job.short_id)
            local_dir.mkdir(parents=True, exist_ok=True)
            (local_dir / "agent.log").write_text(text, encoding="utf-8", errors="replace")

    def _note_machine_answer(self, machine: str, answered: bool) -> None:
        """One event when a machine stops answering, one when it answers again."""
        last = events.last_for_machine(self.db, machine)
        if not answered and last != "machine_unreachable":
            events.record(self.db, "machine_unreachable", machine=machine)
        elif answered and last == "machine_unreachable":
            events.record(self.db, "machine_reachable", machine=machine)

    def _note_unreachable(self, plan: PlanView, job: JobView) -> None:
        local_dir = self._job_dir(plan.id, job.short_id)
        local_dir.mkdir(parents=True, exist_ok=True)
        (local_dir / "unreachable.txt").write_text(
            f"{_now()} machine {job.machine!r} did not answer; the job stays RUNNING\n",
            encoding="utf-8",
        )

    def _collect_job_result(self, plan: PlanView, job: JobView) -> bool | None:
        """True: collected; False: no valid result; None: collection pending."""
        machine = self.config.machines.get(job.machine)
        if machine is None:
            return False
        current = self.db.execute("SELECT attempt, machine, dispatch_dir FROM jobs WHERE id=?", (job.id,)).fetchone()
        if (current is None or current["attempt"] != job.attempt or current["machine"] != job.machine
                or current["dispatch_dir"] != job.dispatch_dir):
            return False
        try:
            remote_dir = self._legacy_dispatch_dir(job, machine) or self._remote_job_dir(plan.id, machine, job.short_id)
        except ConfigError:
            return False
        result_file = remote_dir / self.config.worker.result_file
        local_dir = self._job_dir(plan.id, job.short_id)
        local_dir.mkdir(parents=True, exist_ok=True)
        pending = local_dir / "pending-result.json"
        result = None
        if pending.is_file():
            saved = json.loads(pending.read_text(encoding="utf-8"))
            candidate = saved.get("result")
            if (saved.get("dispatch_dir") == job.dispatch_dir and self._result_matches(job, candidate)
                    and candidate.get("state") in TERMINAL_STATES | {"QUEUED"}):
                result = candidate
        if result is None:
            absence = ("import os,sys\ntry: os.stat(sys.argv[1])\n"
                       "except FileNotFoundError: sys.exit(44)\nexcept OSError: sys.exit(45)\nsys.exit(45)")
            code, out, _ = self._run_remote(
                machine, f"cat {shlex.quote(str(result_file))} 2>/dev/null || "
                f"{shlex.quote(machine.python)} -c {shlex.quote(absence)} {shlex.quote(str(result_file))}"
            )
            if code == 44:
                return False  # explicit absence, distinct from transport/read failure
            if code != 0:
                return None
            try:
                result = json.loads(out)
            except json.JSONDecodeError:
                return False
            if not self._result_matches(job, result) or result.get("state") not in TERMINAL_STATES | {"QUEUED"}:
                return False
            temporary = pending.with_suffix(".json.tmp")
            temporary.write_text(json.dumps({"dispatch_dir": job.dispatch_dir, "result": result}), encoding="utf-8")
            os.replace(temporary, pending)
        # Collection metadata is controller-owned, never accepted from a worker.
        result.pop("output_collected_attempt", None)
        # keep a copy of the worker's log next to the result
        remote_log = remote_dir / "agent.log"
        code, log_text, _ = self._run_remote(
            machine, f"cat {shlex.quote(str(remote_log))} 2>/dev/null"
        )
        if code == 0 and log_text.strip():
            (local_dir / "agent.log").write_text(log_text, encoding="utf-8", errors="replace")
        # and the agent's own output artefact (e.g. a review findings file)
        output_artifact = result.get("output_artifact")
        if output_artifact:
            remote_output = remote_dir / Path(output_artifact).name
            code, output_text, _ = self._run_remote(
                machine, f"cat {shlex.quote(str(remote_output))} 2>/dev/null"
            )
            if code != 0:
                # A terminal worker result does not prove its report reached us.
                # Keep ownership and retry collection; never publish a stale report.
                return None
            name = Path(output_artifact).name
            review_dir = self._review_dir(plan.id, job.short_id, job.attempt)
            review_dir.mkdir(parents=True, exist_ok=True)
            (review_dir / name).write_text(output_text, encoding="utf-8", errors="replace")
            (local_dir / name).write_text(output_text, encoding="utf-8", errors="replace")
            result["output_collected_attempt"] = job.attempt
        # a failed writing job's unfinished work, for the next attempt
        wip = result.get("wip") or {}
        for saved in (wip, wip.get("head") or {}):
            if not saved.get("patch"):
                continue
            remote_patch = remote_dir / Path(saved["patch"]).name
            code, encoded, _ = self._run_remote(
                machine, f"base64 -w0 {shlex.quote(str(remote_patch))} 2>/dev/null"
            )
            if code != 0:
                return None
            try:
                patch = base64.b64decode(encoded.strip(), validate=True)
            except ValueError:
                return None
            (local_dir / Path(saved["patch"]).name).write_bytes(patch)
        # A result is written just before worker exit. Orphaned descendants can
        # still write after a crash; publication must retain their reservation.
        if (job.dispatch_dir or job.launch_protocol or job.remote_pid) and self._worker_state(job) != "dead":
            return None
        # the agent's final message feeds the follow-up planning pass
        message = result.get("agent_message")
        if message:
            result["summary"] = message[:8000]
        state = result.get("state", "FAILED")
        if state not in JOB_STATES:
            state = "FAILED"
        (local_dir / "result.json").write_text(
            json.dumps(result, indent=2, sort_keys=True), encoding="utf-8"
        )
        self.db.execute(
            "UPDATE jobs SET state = ?, result_path = ? WHERE id = ?",
            (state, str(local_dir / "result.json"), job.id),
        )
        self._record_outcome(plan, job, state, result)
        pending.unlink(missing_ok=True)
        return True

    def _record_outcome(self, plan: PlanView, job: JobView, state: str, result: dict[str, Any]) -> None:
        kind = {"DONE": "job_finished", "BLOCKED": "job_blocked", "FAILED": "job_failed",
                "STOPPED": "job_stopped"}.get(state)
        if kind is None:
            return
        self._event(kind, job, plan.id, error=result.get("error"), purpose=job.purpose)
        start, end = result.get("start_sha"), result.get("end_sha")
        if end and end != start:
            self._event("git_sha_observed", job, plan.id, start_sha=start, end_sha=end)
        artifact = result.get("output_artifact")
        if state == "DONE" and artifact:
            collected = result.get("output_collected_attempt") == job.attempt
            saved = self._review_dir(plan.id, job.short_id, job.attempt if collected else None) / Path(artifact).name
            if saved.is_file() and saved.stat().st_size > 0:
                self._event("review_artifact_saved", job, plan.id, artifact=str(saved), bytes=saved.stat().st_size)

    def _dispatch_ready(self, plan: PlanView) -> int:
        changed = 0
        allowed = (self.constraints(plan.id) or {}).get("machines") or None
        for job in plan.jobs:
            if job.state != "QUEUED":
                continue
            if job.approval == "required":
                continue
            if not self._dependencies_met(plan, job):
                continue
            owner = self._branch_writer(job.branch, plan.id, job.id, job.repository)
            if owner:
                continue
            placement = fleet.place_job(
                self.db, self.config, job.machine, job.agent, job.repository, job.requires or [], allowed
            )
            if placement.machine is None:
                if placement.wait:
                    continue
                error = placement.reason
            else:
                error = self._dispatch(plan, job, placement.machine)
            if error:
                path = self._write_result(plan.id, job.short_id, job.machine, job.agent, "BLOCKED", error)
                self.db.execute(
                    "UPDATE jobs SET state = 'BLOCKED', result_path = ? WHERE id = ?", (path, job.id)
                )
                self._event("job_blocked", job, plan.id, error=error)
                self.db.commit()
            changed += 1
        return changed

    def _block_unreachable_dependents(self, plan: PlanView) -> int:
        """A queued job whose dependency ended without DONE can never run: block it."""
        changed = 0
        progress = True
        while progress:  # a blocked job may in turn block its own dependents
            progress = False
            states = {
                r["id"].split(":", 1)[-1]: r["state"]
                for r in self.db.execute("SELECT id, state FROM jobs WHERE plan_id = ?", (plan.id,))
            }
            for row in self.db.execute(
                "SELECT * FROM jobs WHERE plan_id = ? AND state = 'QUEUED'", (plan.id,)
            ).fetchall():
                job = self._job_view(row)
                failed = [
                    f"{dep} ended {states[dep]}"
                    for dep in job.depends_on
                    if states.get(dep) in TERMINAL_STATES - {"DONE"}
                ]
                if not failed:
                    continue
                reason = "a job this one depends on did not finish: " + ", ".join(failed)
                path = self._write_result(plan.id, job.short_id, job.machine, job.agent, "BLOCKED", reason)
                self.db.execute(
                    "UPDATE jobs SET state = 'BLOCKED', result_path = ? WHERE id = ?", (path, job.id)
                )
                self._event("job_blocked", job, plan.id, error=reason)
                changed += 1
                progress = True
        if changed:
            self.db.commit()
        return changed

    def _dependencies_met(self, plan: PlanView, job: JobView) -> bool:
        for dependency in job.depends_on:
            dep_id = f"{plan.id}:{dependency}"
            row = self.db.execute("SELECT state FROM jobs WHERE id = ?", (dep_id,)).fetchone()
            if row is None or row["state"] != "DONE":
                return False
        return True

    def _maybe_follow_up(self, plan: PlanView) -> int:
        """One extra planning pass when a plan's later work depends on real results."""
        passes = self._pass_count(plan)
        if passes >= self.config.planner.max_passes:
            return 0
        if not plan.jobs:
            return 0
        if any(job.state in {"QUEUED", "RUNNING"} for job in plan.jobs):
            return 0
        results = {}
        for job in plan.jobs:
            result = self.job_result(job)
            if result:
                results[job.short_id] = {
                    "state": result.get("state"),
                    "exit_codes": [c.get("exit_code") for c in result.get("commands", [])],
                    "end_sha": result.get("end_sha"),
                    "output": (result.get("summary") or result.get("error") or "")[:4000],
                }
        if not results:
            return 0
        # a follow-up pass is only meaningful when the plan actually had a
        # dependency: otherwise every finished single-job plan would cost a
        # planner call
        if self.config.planner.follow_up_requires_dependency:
            has_dependency = any(job.depends_on for job in plan.jobs)
            if not has_dependency:
                return 0
        plan_text = self.plan_workplan_path(plan).read_text(encoding="utf-8")
        previous = self._interpreted(plan)
        try:
            interpretation = self._interpret(
                plan_text,
                self.plan_dir(plan.id) / f"planner-followup-{passes + 1}",
                None,
                self.constraints(plan.id),
                previous=previous,
                results=results,
            )
        except Exception as exc:
            # a failing follow-up must never break the scheduler
            (self.plan_dir(plan.id) / "followup-error.txt").write_text(
                f"{type(exc).__name__}: {exc}", encoding="utf-8"
            )
            self._store_pass_count(plan, passes + 1)
            return 0
        self._store_pass_count(plan, passes + 1)
        new_jobs = [job for job in interpretation.jobs if job.id not in {j.short_id for j in plan.jobs}]
        if new_jobs:
            self._insert_jobs(plan.id, new_jobs, avoid_existing=True)
            # the plan is active again
            self.db.execute("UPDATE plans SET state = 'RUNNING' WHERE id = ?", (plan.id,))
            self.db.commit()
            return len(new_jobs)
        return 0

    def _pass_count(self, plan: PlanView) -> int:
        path = self.plan_dir(plan.id) / "passes.json"
        if not path.is_file():
            return 1
        try:
            return int(json.loads(path.read_text(encoding="utf-8")).get("passes", 1))
        except (json.JSONDecodeError, TypeError, ValueError):
            return 1

    def _store_pass_count(self, plan: PlanView, passes: int) -> None:
        (self.plan_dir(plan.id) / "passes.json").write_text(
            json.dumps({"passes": passes}), encoding="utf-8"
        )

    def _interpreted(self, plan: PlanView) -> dict[str, Any]:
        path = self.plan_dir(plan.id) / "interpreted-jobs.json"
        if not path.is_file():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}

    # -- user commands ----------------------------------------------------
    def _try_stop(self, job: JobView) -> bool:
        """Keep the RUNNING reservation until the worker confirms it is gone."""
        plan = self.plan(job.plan_id)
        collected = self._collect_job_result(plan, job) if plan is not None else False
        if collected:
            final = self.db.execute("SELECT state FROM jobs WHERE id = ?", (job.id,)).fetchone()
            if final["state"] in TERMINAL_STATES:
                self.db.execute("UPDATE jobs SET stop_requested = 0 WHERE id = ?", (job.id,))
                return True
        machine = self.config.machines.get(job.machine)
        if job.dispatch_dir or job.launch_protocol in {"flock-v1", "legacy-fenced-v1"} or not job.remote_pid:
            self._dispatch_probe(job, stop=True)
        elif machine is not None and job.remote_pid:
            pid = int(job.remote_pid)
            self._run_remote(
                machine, f"kill -TERM -{pid} 2>/dev/null || kill -TERM {pid} 2>/dev/null || true"
            )
        worker = self._worker_state(job)
        self._note_machine_answer(job.machine, worker != "unknown")
        if worker != "dead":
            self.db.execute("UPDATE jobs SET state = 'RUNNING' WHERE id = ?", (job.id,))
            return False
        collected = self._collect_job_result(plan, job) if plan is not None else False
        if collected:
            final = self.db.execute("SELECT state FROM jobs WHERE id = ?", (job.id,)).fetchone()
            if final["state"] in TERMINAL_STATES:
                self.db.execute("UPDATE jobs SET stop_requested = 0 WHERE id = ?", (job.id,))
                return True
        if collected is None:
            return False
        path = self._write_result(job.plan_id, job.short_id, job.machine, job.agent,
                                  "STOPPED", "worker termination confirmed after Stop")
        self.db.execute(
            "UPDATE jobs SET state = 'STOPPED', result_path = ?, remote_pid = NULL, stop_requested = 0 WHERE id = ?",
            (path, job.id),
        )
        self._event("job_stopped", job, job.plan_id)
        return True

    def stop(self, plan_id: str, job_id: str | None = None) -> list[str]:
        """Stop a plan or one job; remote workers are terminated if possible."""
        with self._scheduler_lock(blocking=True) as lock:
            if not lock.acquired:
                raise ConfigError("cannot lock the coordinator for Stop; try again")
            with self._lock:
                return self._stop(plan_id, job_id)

    def _stop(self, plan_id: str, job_id: str | None = None) -> list[str]:
        affected: list[str] = []
        rows = self.db.execute(
            "SELECT * FROM jobs WHERE plan_id = ? AND state IN ('QUEUED','RUNNING')",
            (plan_id,),
        ).fetchall()
        for row in rows:
            if job_id and row["id"].split(":", 1)[-1] != job_id:
                continue
            job = self._job_view(row)
            if job.state == "RUNNING":
                self.db.execute("UPDATE jobs SET stop_requested = 1 WHERE id = ?", (job.id,))
                self._event("job_stop_requested", job, plan_id)
                stopped = self._try_stop(job)
                affected.append(job.id if stopped else f"{job.id} (stop requested; awaiting termination)")
            else:
                self.db.execute("UPDATE jobs SET state = 'STOPPED' WHERE id = ?", (job.id,))
                self._event("job_stopped", job, plan_id)
                affected.append(job.id)
        if job_id is None:
            self.db.execute("UPDATE plans SET state = 'STOPPED' WHERE id = ?", (plan_id,))
        self.db.commit()
        # stopping one job leaves the plan running; its state follows its jobs
        if job_id is not None:
            plan = self.plan(plan_id)
            if plan is not None:
                self._block_unreachable_dependents(plan)
                self._sync_plan_state(plan)
        return affected

    def resume(self, plan_id: str) -> list[str]:
        """Re-open a stopped plan, inspecting running workers before relaunching."""
        # Share tick's cross-process lock: collection must finish publishing its
        # evidence before another controller can archive it and replace the attempt.
        with self._scheduler_lock(blocking=True) as lock:
            if not lock.acquired:
                raise ConfigError("cannot lock the coordinator for Resume; try again")
            with self._lock:
                return self._resume(plan_id)

    def _resume(self, plan_id: str) -> list[str]:
        plan = self.plan(plan_id)
        if plan is None:
            raise ConfigError(f"unknown plan {plan_id!r}")
        if not plan.jobs:
            raise ConfigError("this plan has no jobs; amend or replan it before resuming")
        # Preflight the whole batch before reading instructions or moving any artifacts.
        for job in plan.jobs:
            self._job_dir(plan.id, job.short_id)
        authorized_text = self.plan_workplan_path(plan).read_text(encoding="utf-8")
        for amendment in sorted((self.plan_dir(plan_id) / "amendments").glob("*.md")):
            authorized_text += "\n" + amendment.read_text(encoding="utf-8")
        placements = {}
        for j in plan.jobs:
            placement = self.db.execute("SELECT placement_json FROM jobs WHERE id=?", (j.id,)).fetchone()[0]
            if placement:
                try:
                    evidence = json.loads(placement)
                except ValueError:
                    continue
                if isinstance(evidence, dict):
                    placements[j.short_id] = {key: evidence.get(key) for key in ("operator", "machine", "agent")}
        checked, _ = validate_jobs(self.config, {"jobs": [
            {"id": j.short_id, "machine": j.machine_intent or j.machine, "agent": j.agent, "mode": j.mode,
             "repository": j.repository, "branch": None if j.branch_rule == "dynamic" else j.branch,
             "branch_rule": j.branch_rule, "depends_on": j.depends_on,
             "instructions": self._job_instructions(plan, j), "requires": j.requires,
             "needs_approval": j.needs_approval if j.needs_approval is not None else
                 bool(j.approval or self.config.modes.get(j.mode) and self.config.modes[j.mode].writes),
             "operator": j.operator, "purpose": j.purpose}
            for j in plan.jobs]}, authorized_text, authorized_placements=placements,
            existing_ids={j.short_id for j in plan.jobs})
        checked_by_id = {j.id: j for j in checked}
        constraints = self.constraints(plan_id)
        saved_plans.apply_constraints(self.config, checked, constraints)
        original = {str(j.get("id")): j for j in self._interpreted(plan).get("jobs", []) if isinstance(j, dict)}
        for job in plan.jobs:
            validated = checked_by_id.get(job.short_id)
            if validated and validated.branch_rule == "dynamic" and job.branch:
                # Legacy saved-plan validation could label a rejected fixed
                # branch dynamic. Only a genuinely derived name may be reused.
                self._resolve_dynamic_branch(plan_id, validated, constraints)
                if (validated.branch != job.branch
                        or original.get(job.short_id, {}).get("branch") not in (None, "", "null")):
                    validated.problems.append("the recorded branch is not an authorized dynamic branch")
                validated.branch = None
        self.db.execute("UPDATE plans SET state = 'RUNNING' WHERE id = ?", (plan_id,))
        resumed: list[str] = []
        for job in plan.jobs:
            if job.state == "DONE":
                continue
            previous = self.job_result(job)
            # Old collectors could publish FAILED after losing the worker while
            # its agent was still alive. Terminal results do not prove termination.
            prepared = self._job_dir(plan.id, job.short_id) / "attempts" / str(job.attempt) / "prepared.json"
            uncertain = str((previous or {}).get("error") or "").startswith("cannot start worker on ")
            finished = (not uncertain and (job.state in {"FAILED", "BLOCKED"}
                        or (previous or {}).get("state") in TERMINAL_STATES or prepared.is_file()))
            dispatched = bool(job.dispatch_dir or job.launch_protocol or job.remote_pid or uncertain
                              or (previous or {}).get("error") == "the worker process is gone and produced no result file")
            if dispatched:
                termination = self._worker_state(job)
                if (finished or termination == "dead") and not (job.dispatch_dir or job.launch_protocol):
                    # A historical bare PID can prove liveness, never complete
                    # termination. Recover and verify that dispatch before retry.
                    termination = self._dispatch_probe(job)
                if termination != "dead":
                    self.db.execute("UPDATE jobs SET state = 'RUNNING' WHERE id = ?", (job.id,))
                    note = ("worker still running, re-adopted" if termination == "alive"
                            else "dispatch termination unverified; ownership retained")
                    resumed.append(f"{job.id} ({note})")
                    continue
            if not finished and (job.remote_pid or job.state == "RUNNING" or uncertain):
                collected = self._collect_job_result(plan, job)
                if collected is None:
                    resumed.append(f"{job.id} (result collection pending; ownership retained)")
                    continue
                if collected:
                    current = self.db.execute("SELECT * FROM jobs WHERE id = ?", (job.id,)).fetchone()
                    previous = self.job_result(self._job_view(current))
                    finished = (previous or {}).get("state") in TERMINAL_STATES
            if (previous or {}).get("state") == "DONE":
                self.db.execute("UPDATE jobs SET state = 'DONE' WHERE id = ?", (job.id,))
                resumed.append(f"{job.id} (result found, job closed)")
                continue
            worker = self._worker_state(job) if not finished and (job.remote_pid or job.state == "RUNNING" or uncertain) else "dead"
            if worker != "dead":
                self.db.execute("UPDATE jobs SET state = 'RUNNING' WHERE id = ?", (job.id,))
                note = "worker still running, re-adopted" if worker == "alive" else "worker unreachable; ownership retained"
                if job.stop_requested:
                    note = "stop requested; awaiting termination"
                resumed.append(f"{job.id} ({note})")
                continue
            validated = checked_by_id.get(job.short_id)
            problems = validated.problems if validated else ["job failed current validation"]
            if not problems:
                try:
                    if job.state != "QUEUED" or finished:
                        self._prepare_retry(plan, job, previous)
                except (ConfigError, OSError, ValueError) as exc:
                    problems = [str(exc)]
            if problems:
                # Keep the original result and its WIP metadata intact for a later retry.
                folder = self._job_dir(plan_id, job.short_id)
                (folder / "retry-error.txt").write_text("; ".join(problems), encoding="utf-8")
                self.db.execute("UPDATE jobs SET state = 'BLOCKED', remote_pid = NULL WHERE id = ?", (job.id,))
                self._event("job_blocked", job, plan_id, error="; ".join(problems))
                resumed.append(f"{job.id} (blocked by current validation or saved work)")
                continue
            branch = job.branch if validated.branch_rule == "dynamic" else validated.branch
            if validated.branch_rule == "dynamic" and not branch:
                self._resolve_dynamic_branch(plan_id, validated, constraints)
                branch = validated.branch
                if validated.problems:
                    self.db.execute("UPDATE jobs SET state = 'BLOCKED' WHERE id = ?", (job.id,))
                    resumed.append(f"{job.id} (blocked by branch validation)")
                    continue
            approval = job.approval
            if validated.needs_approval and approval != "granted":
                approval = "required"
            (self._job_dir(plan_id, job.short_id) / "retry-error.txt").unlink(missing_ok=True)
            attempt = job.attempt + (job.state != "QUEUED" or finished)
            self.db.execute(
                "UPDATE jobs SET state = 'QUEUED', machine = ?, branch = ?, approval = ?, needs_approval = ?, "
                "remote_pid = NULL, result_path = NULL, dispatch_dir = NULL, launch_protocol = NULL, stop_requested = 0, attempt = ? WHERE id = ?",
                (validated.machine, branch, approval, int(validated.needs_approval), attempt, job.id),
            )
            resumed.append(f"{job.id} (re-queued)")
        task_ledger.reconcile_jobs(self)
        self.db.commit()
        self._sync_plan_state(plan)
        return resumed

    def logs(self, plan_id: str, job_id: str | None = None) -> str:
        chunks: list[str] = []
        plan = self.plan(plan_id)
        if plan is None:
            raise ConfigError(f"unknown plan {plan_id!r}")
        for job in plan.jobs:
            if job_id and job.short_id != job_id:
                continue
            log_path = self._job_dir(plan_id, job.short_id) / "agent.log"
            chunks.append(f"----- {job.id} -----")
            if log_path.is_file():
                chunks.append(log_path.read_text(encoding="utf-8", errors="replace"))
            else:
                chunks.append("(no log captured yet)")
        return "\n".join(chunks)
