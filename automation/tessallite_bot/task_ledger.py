"""A single auditable task contract for manual work, plans and automation.

This is a work ledger, not an executor. Writing 'completed' here cannot approve
a review, run a tool, bypass scenario policies or merge a branch. Executor facts
are reported separately from a task's accountability and outcome.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, TYPE_CHECKING

from .models import ConfigError

if TYPE_CHECKING:
    from .coordinator import Coordinator

TASK_SCHEMA = """
CREATE TABLE IF NOT EXISTS work_tasks (
 id TEXT PRIMARY KEY,
 source_type TEXT NOT NULL,
 source_key TEXT NOT NULL UNIQUE,
 project TEXT,
 scenario TEXT,
 run_id INTEGER,
 branch TEXT,
 title TEXT NOT NULL,
 owner TEXT NOT NULL,
 executor TEXT,
 machine TEXT,
 trigger_type TEXT NOT NULL,
 trigger_ref TEXT,
 parent_id TEXT,
 state TEXT NOT NULL,
 progress TEXT NOT NULL DEFAULT '',
 blocker TEXT,
 completion TEXT,
 outcome TEXT,
 next_action TEXT,
 evidence_json TEXT NOT NULL DEFAULT '{}',
 attempt INTEGER NOT NULL DEFAULT 0,
 created_utc TEXT NOT NULL,
 updated_utc TEXT NOT NULL,
 completed_utc TEXT
);
CREATE INDEX IF NOT EXISTS work_status ON work_tasks(state,project,completed_utc);
CREATE INDEX IF NOT EXISTS work_changes_active ON work_tasks(state,project,created_utc)
 WHERE source_key GLOB 'change:*';
CREATE INDEX IF NOT EXISTS work_job_results ON work_tasks(project,updated_utc DESC)
 WHERE source_type='job' AND state IN ('COMPLETED','FAILED','BLOCKED');
CREATE INDEX IF NOT EXISTS work_job_results_all ON work_tasks(updated_utc DESC)
 WHERE source_type='job' AND state IN ('COMPLETED','FAILED','BLOCKED');
CREATE INDEX IF NOT EXISTS work_tasks_project ON work_tasks(project,updated_utc);
CREATE INDEX IF NOT EXISTS work_tasks_branch ON work_tasks(project,branch,created_utc);
CREATE INDEX IF NOT EXISTS work_tasks_run ON work_tasks(run_id,created_utc);
CREATE TABLE IF NOT EXISTS work_task_history (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 task_id TEXT NOT NULL,
 utc TEXT NOT NULL,
 actor TEXT NOT NULL,
 action TEXT NOT NULL,
 state TEXT NOT NULL,
 detail_json TEXT NOT NULL DEFAULT '{}',
 FOREIGN KEY(task_id) REFERENCES work_tasks(id)
);
CREATE INDEX IF NOT EXISTS work_task_history_task ON work_task_history(task_id,id);
"""
# The work order (owner, 28 Oct): the instruction, who takes it, optional context and the steps
# the assignee reports.  Added to existing databases by the coordinator's migrations.
MIGRATIONS = {"work_tasks": {
    "instruction": "TEXT",
    "assignee": "TEXT",
    "context_json": "TEXT NOT NULL DEFAULT '{}'",
    "steps_json": "TEXT NOT NULL DEFAULT '[]'",
}}
STEPS_KEPT = 60
# what a routine run knows that a task may carry as context (all of it optional)
RUN_CONTEXT = {
    "commits": ("submitted_sha", "base_sha", "head_sha", "review_base"),
    "findings": ("report_path", "counts"),
    "change": ("change_request",),
}

STATES = frozenset({"QUEUED", "ASSIGNED", "RUNNING", "BLOCKED", "COMPLETED", "FAILED", "CANCELLED"})
FINAL = frozenset({"COMPLETED", "CANCELLED"})
ALLOWED = {
 "QUEUED": {"QUEUED", "ASSIGNED", "RUNNING", "BLOCKED", "FAILED", "COMPLETED", "CANCELLED"},
 "ASSIGNED": {"ASSIGNED", "RUNNING", "QUEUED", "BLOCKED", "FAILED", "COMPLETED", "CANCELLED"},
 "RUNNING": {"RUNNING", "BLOCKED", "FAILED", "COMPLETED", "CANCELLED", "QUEUED"},
 "BLOCKED": {"BLOCKED", "QUEUED", "ASSIGNED", "RUNNING", "FAILED", "CANCELLED", "COMPLETED"},
 "FAILED": {"FAILED", "QUEUED", "ASSIGNED", "RUNNING", "CANCELLED"},
 "COMPLETED": {"COMPLETED"},
 "CANCELLED": {"CANCELLED"},
}


def _utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value: Any, maximum: int = 16000) -> str:
    if not isinstance(value, dict):
        raise ConfigError("task evidence must be a JSON object")
    try:
        text = json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"task evidence is not valid JSON: {exc}") from None
    if len(text.encode("utf-8")) > maximum:
        raise ConfigError("task evidence is too large")
    return text


def _safe(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ConfigError("task text fields must be strings")
    clean = value.strip()
    if len(clean) > limit:
        raise ConfigError(f"task text exceeds {limit} characters")
    return clean or None


def _history(db: sqlite3.Connection, task_id: str, actor: str, action: str,
             state: str, detail: dict[str, Any]) -> None:
    db.execute(
        "INSERT INTO work_task_history (task_id,utc,actor,action,state,detail_json) VALUES (?,?,?,?,?,?)",
        (task_id, _utc(), actor, action, state, _json(detail, 96000)),
    )
    task = db.execute("SELECT source_type,project,branch,title,owner FROM work_tasks WHERE id=?",
                      (task_id,)).fetchone()
    if task and task["source_type"] in {"manual", "planner", "bot", "tool", "event"}:
        from . import events
        events.record(db, "work_task_changed", repository=task["project"],
                      branch=task["branch"], title=task["title"], owner=task["owner"],
                      task_id=task_id, action=action, state=state,
                      blocker=str(detail.get("blocker") or "")[:300],
                      outcome=str(detail.get("outcome") or "")[:150])


def _row(row: sqlite3.Row) -> dict[str, Any]:
    result = dict(row)
    result["evidence"] = json.loads(result.pop("evidence_json"))
    result["context"] = json.loads(result.pop("context_json", None) or "{}")
    result["steps"] = json.loads(result.pop("steps_json", None) or "[]")
    return result


def get(db: sqlite3.Connection, task_id: str) -> dict[str, Any]:
    row = db.execute("SELECT * FROM work_tasks WHERE id=?", (task_id,)).fetchone()
    if row is None:
        raise ConfigError(f"unknown task {task_id!r}")
    return _row(row)


def goal(db: sqlite3.Connection, project: str, branch: str) -> str:
    """What a branch is meant to do: the change it was queued or started with (owner, 21 Nov 2026:
    the reviewer, the fixers and the Chief of Staff get the lane's goal).  '' when none is recorded."""
    for row in db.execute("SELECT context_json FROM work_tasks WHERE project=? AND branch=? "
                          "ORDER BY created_utc DESC", (project, branch)):
        change = (json.loads(row["context_json"] or "{}").get("change") or {}).get("change_request")
        if change:
            return str(change).strip()
    return ""


def by_source(db: sqlite3.Connection, source_key: str) -> dict[str, Any] | None:
    row = db.execute("SELECT * FROM work_tasks WHERE source_key=?", (source_key,)).fetchone()
    return _row(row) if row else None


def create(db: sqlite3.Connection, *, title: str, project: str | None,
           owner: str, source_type: str, source_key: str | None = None,
           trigger_type: str = "manual", trigger_ref: str | None = None,
           scenario: str | None = None, run_id: int | None = None,
           branch: str | None = None, executor: str | None = None,
           machine: str | None = None, parent_id: str | None = None,
           next_action: str | None = None, actor: str = "Chief of Staff",
           instruction: str | None = None, assignee: str | None = None,
           context: dict[str, Any] | None = None) -> dict[str, Any]:
    name = _safe(title, 200)
    accountable = _safe(owner, 100)
    if not name or not accountable:
        raise ConfigError("every task requires a description and accountable owner")
    if source_type not in {"manual", "planner", "bot", "event", "scenario", "job", "tool"}:
        raise ConfigError("unsupported task trigger source")
    if trigger_type not in {"manual", "planner", "bot", "event", "schedule", "outcome", "tool"}:
        raise ConfigError("unsupported task trigger")
    if project is not None and not _safe(project, 100):
        raise ConfigError("project cannot be blank")
    if parent_id:
        get(db, parent_id)
    task_id = uuid.uuid4().hex
    source_key = source_key or f"{source_type}:{task_id}"
    existing = by_source(db, source_key)
    if existing:
        return existing
    timestamp = _utc()
    db.execute(
        "INSERT INTO work_tasks "
        "(id,source_type,source_key,project,scenario,run_id,branch,title,owner,executor,"
        "machine,trigger_type,trigger_ref,parent_id,state,next_action,created_utc,updated_utc,"
        "instruction,assignee,context_json) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (task_id, source_type, source_key, project, scenario, run_id, branch, name,
         accountable, _safe(executor, 100), _safe(machine, 100), trigger_type,
         _safe(trigger_ref, 250), parent_id, "QUEUED", _safe(next_action, 250),
         timestamp, timestamp, instruction if instruction is not None else title,
         _safe(assignee, 100), _json(context or {})),
    )
    _history(db, task_id, actor, "created", "QUEUED",
             {"trigger": trigger_type, "trigger_ref": trigger_ref, "owner": accountable})
    return get(db, task_id)


def change(db: sqlite3.Connection, task_id: str, *, state: str | None = None,
           owner: str | None = None, executor: str | None = None, assignee: str | None = None,
           machine: str | None = None, progress: str | None = None,
           blocker: str | None = None, completion: str | None = None,
           outcome: str | None = None, next_action: str | None = None,
           evidence: dict[str, Any] | None = None,
           actor: str = "Chief of Staff", expected: str | None = None,
           strict: bool = True) -> dict[str, Any]:
    current = get(db, task_id)
    prior = current["state"]
    desired = state or prior
    if desired not in STATES:
        raise ConfigError(f"unsupported task state {desired!r}")
    if expected and prior != expected:
        raise ConfigError(f"task state changed: expected {expected}, found {prior}")
    if strict and desired not in ALLOWED[prior]:
        raise ConfigError(f"task cannot change from {prior} to {desired}")
    fields: dict[str, Any] = {"state": desired}
    for key, value, limit in (
        ("owner", owner, 100), ("executor", executor, 100), ("assignee", assignee, 100),
        ("machine", machine, 100), ("progress", progress, 1500),
        ("blocker", blocker, 1500), ("completion", completion, 200),
        ("outcome", outcome, 150), ("next_action", next_action, 250),
    ):
        if value is not None:
            fields[key] = _safe(value, limit)
    if not fields.get("owner", current["owner"]):
        raise ConfigError("every task must retain an owner")
    if desired == "BLOCKED" and not (fields.get("blocker") or current["blocker"]):
        raise ConfigError("a blocked task needs a blocker reason")
    if desired == "COMPLETED":
        final_outcome = fields.get("outcome") or current["outcome"]
        final_completion = fields.get("completion") or current["completion"]
        if not final_outcome or not final_completion:
            raise ConfigError("completed tasks need an outcome and completion description")
        if not evidence and not current["evidence"]:
            raise ConfigError("completed tasks need recorded evidence")
    if desired == "FAILED" and not (fields.get("blocker") or current["blocker"]):
        raise ConfigError("failed tasks need a recorded reason")
    if desired not in {"BLOCKED", "FAILED"} and prior in {"BLOCKED", "FAILED"} and blocker is None:
        fields["blocker"] = None
    if evidence is not None:
        fields["evidence_json"] = _json(evidence, 64000)
    if desired in FINAL or desired == "FAILED":
        fields["completed_utc"] = current["completed_utc"] or _utc()
    elif prior == "FAILED" and desired in {"QUEUED", "RUNNING", "ASSIGNED"}:
        fields["completed_utc"] = None
    if desired == "RUNNING" and prior != "RUNNING":
        fields["attempt"] = current["attempt"] + 1
    changed = {k: v for k, v in fields.items()
               if v != (json.dumps(current["evidence"], sort_keys=True) if k == "evidence_json" else current.get(k))}
    if not changed:
        return current
    if strict and prior in FINAL:
        raise ConfigError("completed or cancelled tasks are immutable; create a follow-up instead")
    changed["updated_utc"] = _utc()
    db.execute(
        "UPDATE work_tasks SET " + ", ".join(f"{key}=?" for key in changed) + " WHERE id=?",
        (*changed.values(), task_id),
    )
    after = get(db, task_id)
    _history(db, task_id, actor, "state_changed" if prior != desired else "updated", desired,
             {"from": prior, "to": desired,
              "progress": after["progress"], "blocker": after["blocker"],
              "outcome": after["outcome"], "completion": after["completion"],
              "owner": after["owner"], "executor": after["executor"],
              "machine": after["machine"], "next_action": after["next_action"],
              "evidence": after["evidence"] if evidence is not None else None})
    return after


def scenario_step(db: sqlite3.Connection, *, run_id: int, index: int, project: str,
                  scenario: str, branch: str, event: str, task: str, tool: str,
                  parent_id: str | None = None, trigger_type: str = "event",
                  trigger_ref: str | None = None) -> dict[str, Any]:
    return create(db, source_type="scenario", source_key=f"scenario:{run_id}:{index}",
                  title=task[:200], project=project, owner="Chief of Staff",
                  scenario=scenario, run_id=run_id, branch=branch,
                  executor=tool, parent_id=parent_id, trigger_type=trigger_type,
                  trigger_ref=trigger_ref or event,
                  next_action=f"Awaiting {tool}", actor="scenario engine",
                  instruction=task, assignee=tool)


def run_context(project: str, branch: str, facts: dict[str, Any]) -> dict[str, Any]:
    """A routine run's facts as a task's optional context: repository, branch, commits,
    review findings and the requested change, each only when the run has it."""
    context: dict[str, Any] = {"repository": project, "branch": branch}
    for part, keys in RUN_CONTEXT.items():
        found = {k: facts[k] for k in keys if facts.get(k) is not None}
        if found:
            context[part] = found
    return context


def set_context(db: sqlite3.Connection, task_id: str, context: dict[str, Any]) -> None:
    db.execute("UPDATE work_tasks SET context_json = ?, updated_utc = ? WHERE id = ?",
               (_json(context), _utc(), task_id))


def record_steps(db: sqlite3.Connection, task_id: str, steps: list[dict[str, str]]) -> None:
    """The steps the assignee reports (their names are the assignee's own)."""
    if not steps:
        return
    kept = (get(db, task_id)["steps"] + steps)[-STEPS_KEPT:]   # retries add theirs; the latest are kept
    db.execute("UPDATE work_tasks SET steps_json = ?, updated_utc = ? WHERE id = ?",
               (json.dumps(kept, ensure_ascii=False), _utc(), task_id))
    _history(db, task_id, "assignee", "steps", get(db, task_id)["state"], {"steps": steps})


def work_order(db: sqlite3.Connection, task_id: str) -> dict[str, Any]:
    """What the assignee is given: the instruction, who takes it and the optional context."""
    task = get(db, task_id)
    return {"id": task["id"], "instruction": task["instruction"] or task["title"],
            "assignee": task["assignee"] or task["executor"], "context": task["context"],
            "steps": task["steps"]}


JOB_TASK_STATES = {"DONE": "COMPLETED", "FAILED": "FAILED", "STOPPED": "CANCELLED",
                   "BLOCKED": "BLOCKED", "RUNNING": "RUNNING", "QUEUED": "QUEUED"}


def _job_task_state(job_state: str, approval: str | None) -> str:
    """The task state a job's state stands for; a job waiting for approval is blocked on it."""
    if job_state == "QUEUED" and approval == "required":
        return "BLOCKED"  # approval remains a real blocker until granted
    return JOB_TASK_STATES.get(job_state, "QUEUED")


def _job_task_machine(machine: str | None) -> str | None:
    """The machine a job's task names: none for a job that may run on any machine."""
    return machine if machine != "any" else None


def record_job(coordinator: "Coordinator", job_id: str) -> dict[str, Any] | None:
    """Idempotent projection of a genuine coordinator job; no invented completion."""
    db = coordinator.db
    row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if row is None:
        return None
    job = coordinator._job_view(row)
    source = f"job:{job.id}"
    description_file = coordinator.plan_dir(job.plan_id) / job.short_id / "instructions.txt"
    if description_file.is_file():
        try:
            description = next((line.strip() for line in description_file.read_text(encoding="utf-8").splitlines()
                                if line.strip()), "")
        except OSError:
            description = ""
    else:
        description = ""
    task = create(
        db, source_type="job", source_key=source,
        project=job.repository or (coordinator.config.default_repository().name
                if coordinator.config.default_repository() else None),
        branch=job.branch, title=(description or job.purpose or "Assigned work")[:200],
        owner=job.operator or "Chief of Staff",
        executor=job.operator or job.agent,
        machine=job.machine if job.machine != "any" else None,
        trigger_type="planner", trigger_ref=job.plan_id,
        actor="coordinator",
    )
    state = _job_task_state(job.state, job.approval)
    result = coordinator.job_result(job) or {}
    reason = str(result.get("error") or "").strip()[:1500]
    if job.state == "QUEUED" and job.approval == "required":
        reason = "Waiting for your approval"
    facts = {key: result[key] for key in
             ("state", "start_sha", "end_sha", "output_artifact", "exit_code")
             if key in result}
    if state == "COMPLETED":
        facts["observed_status"] = "DONE"
        if not result:
            facts["verification"] = "result file missing; completion not independently verified"
    # Do not rewrite finished tasks that are already current.
    current = get(db, task["id"])
    if state == current["state"] and (not reason or reason == current["blocker"]) and (
        not job.machine or _job_task_machine(job.machine) == current["machine"]
    ):
        return current
    try:
        updated = change(
            db, task["id"], state=state,
            executor=job.operator or job.agent, machine=job.machine if job.machine != "any" else None,
            progress=("Completed on " + job.machine if state == "COMPLETED" else
                      "Running on " + job.machine if state == "RUNNING" else None),
            blocker=reason or ("Worker reported failure" if state == "FAILED" else
                               "Worker blocked without a reason" if state == "BLOCKED" else None),
            completion=("Job completed with worker evidence" if result else
                        "Coordinator says DONE; result evidence is missing")
                       if state == "COMPLETED" else None,
            outcome=("completed" if result else "unverified")
                    if state == "COMPLETED" else None,
            evidence=facts if state == "COMPLETED" else None,
            next_action="Review results" if state == "COMPLETED" else None,
            actor="coordinator", strict=False,
        )
        if updated["parent_id"] and state in {"RUNNING", "BLOCKED", "FAILED"}:
            parent = get(db, updated["parent_id"])
            if parent["state"] == "RUNNING":
                change(db, parent["id"], executor=job.operator or job.agent,
                       machine=job.machine if job.machine != "any" else None,
                       progress="Execution on " + job.machine if state == "RUNNING" else
                                "Execution reported " + state.lower(),
                       actor="coordinator")
        return updated
    except ConfigError:
        # Corrupt external result content must never break the core coordinator.
        return get(db, task["id"])




def link_plan(db: sqlite3.Connection, plan_id: str, parent_id: str) -> None:
    """A scenario step owns its execution plan, avoiding double-counted PM work."""
    parent = get(db, parent_id)
    if parent["source_type"] != "scenario":
        raise ConfigError("only scenario tasks may adopt execution plans")
    for row in db.execute("SELECT id FROM jobs WHERE plan_id=?", (plan_id,)).fetchall():
        job = by_source(db, "job:" + row["id"])
        if not job or job["parent_id"] == parent_id:
            continue
        if job["parent_id"]:
            raise ConfigError("execution job is already owned by another task")
        db.execute("UPDATE work_tasks SET parent_id=?,updated_utc=? WHERE id=?",
                   (parent_id, _utc(), job["id"]))
        _history(db, job["id"], "scenario engine", "linked_to_scenario", job["state"],
                 {"parent_task_id": parent_id, "plan_id": plan_id})

def reconcile_jobs(coordinator: "Coordinator") -> int:
    """Backfill jobs the ledger does not hold or holds out of step; safe after a restart or
    during status reads.

    Every job event records its job (``record_job``), so on a read nearly every job is already
    current.  One query finds the rest: a job with no task, or whose task's state or machine
    differs from the job's.  Only those are recorded again (12 Dec 2026: recording all 5,531 jobs
    on every Live Operations read took 7.7 s under the coordinator lock, and Settings saves waited
    behind it)."""
    changed = 0
    rows = coordinator.db.execute(
        "SELECT j.id, j.state, j.approval, j.machine, t.id AS task_id, t.state AS task_state, "
        "t.machine AS task_machine FROM jobs j LEFT JOIN work_tasks t ON t.source_key = 'job:' || j.id "
        "ORDER BY j.id").fetchall()
    for row in rows:
        if row["task_id"] and row["task_state"] == _job_task_state(row["state"], row["approval"]) \
                and row["task_machine"] == _job_task_machine(row["machine"]):
            continue
        before = by_source(coordinator.db, "job:" + row["id"])
        task = record_job(coordinator, row["id"])
        if task and (before is None or before["updated_utc"] != task["updated_utc"]):
            changed += 1
    return changed


def list_tasks(db: sqlite3.Connection, *, project: str | None = None,
               branch: str | None = None, state: str | None = None,
               owner: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    limit = min(max(limit, 1), 1000)
    filters = []
    args: list[Any] = []
    for key, value in (("project", project), ("branch", branch),
                       ("state", state), ("owner", owner)):
        if value is not None:
            filters.append(key + "=?")
            args.append(value)
    where = " WHERE " + " AND ".join(filters) if filters else ""
    sql = "SELECT * FROM work_tasks" + where + " ORDER BY updated_utc DESC, rowid DESC LIMIT ?"
    return [_row(row) for row in db.execute(sql, (*args, limit)).fetchall()]


def history(db: sqlite3.Connection, task_id: str) -> list[dict[str, Any]]:
    get(db, task_id)
    return [
        {**dict(row), "detail": json.loads(row["detail_json"])}
        for row in db.execute("SELECT id,task_id,utc,actor,action,state,detail_json "
                              "FROM work_task_history WHERE task_id=? ORDER BY id", (task_id,))
    ]


def brief(db: sqlite3.Connection, project: str | None = None) -> dict[str, Any]:
    """Materialised PM briefing. No AI inference or invented stage transitions."""
    # Execution jobs belonging to a scenario step are detail records; counting
    # both the parent and the job would falsely double the team's completed work.
    tasks = [t for t in list_tasks(db, project=project, limit=1000)
             if not (t["source_type"] == "job" and t["parent_id"])]
    where = (" WHERE project=? AND " if project else " WHERE ") + (
        "NOT (source_type='job' AND parent_id IS NOT NULL)")
    rows = db.execute("SELECT state, COUNT(*) AS n FROM work_tasks" + where
                      + " GROUP BY state", (project,) if project else ())
    counts = {state.lower(): 0 for state in STATES}
    for row in rows:
        counts[row["state"].lower()] = row["n"]
    running = [t for t in tasks if t["state"] == "RUNNING"]
    blocked = [t for t in tasks if t["state"] in ("BLOCKED", "FAILED")]
    next_tasks = [t for t in tasks if t["state"] in ("QUEUED", "ASSIGNED")]
    branches: dict[tuple[str, str], dict[str, Any]] = {}
    branch_sql = "SELECT * FROM work_tasks WHERE source_type='scenario'"
    branch_args = ()
    if project:
        branch_sql += " AND project=?"
        branch_args = (project,)
    branch_sql += " ORDER BY rowid ASC"
    for raw_row in db.execute(branch_sql, branch_args).fetchall():
        task = _row(raw_row)
        if not task["branch"]:
            continue
        key = (task["project"] or "", task["branch"])
        result = branches.setdefault(key, {
            "project": task["project"], "branch": task["branch"],
            "scenario": task["scenario"], "reviews": 0,
            "last_findings": None, "reviewed_sha": None,
            "merged_into": None, "merge_sha": None,
            "status": None, "next": None, "owner": None, "machine": None,
            "review_needs_refresh": False,
        })
        evidence = task["evidence"]
        if isinstance(evidence.get("counts"), dict) and evidence.get("report"):
            result["reviews"] += 1
            result["last_findings"] = evidence["counts"]
            result["reviewed_sha"] = evidence.get("head_sha")
            result["review_needs_refresh"] = False
        if evidence.get("pushed_sha"):
            result["review_needs_refresh"] = True
        if evidence.get("merged_sha"):
            result["merged_into"] = evidence.get("target")
            result["merge_sha"] = evidence.get("merged_sha")
        result.update(status=task["state"], next=task["next_action"],
                      owner=task["owner"], machine=task["machine"],
                      updated_utc=task["updated_utc"])
    for item in branches.values():
        counts_found = item["last_findings"]
        item["convergence"] = (
            "not yet reviewed" if item["reviews"] == 0 else
            "review needed after new changes" if item["review_needs_refresh"] else
            "not converged" if counts_found is not None and
            any(int(counts_found.get(level, 0) or 0) for level in ("CRITICAL", "HIGH")) else
            "no blocking findings reported"
        )
    today = datetime.now(timezone.utc).date().isoformat()
    date_where = (("project=? AND " if project else "") +
                  "NOT (source_type='job' AND parent_id IS NOT NULL) "
                  "AND SUBSTR(completed_utc,1,10)=?")
    date_args = (project, today) if project else (today,)
    finished_today = db.execute("SELECT COUNT(*) AS n FROM work_tasks WHERE " + date_where
                                + " AND state='COMPLETED'", date_args).fetchone()["n"]
    trust_query = "SELECT scenario,project,branch,trusted,sha,reason FROM integration_trust"
    params: tuple[Any, ...] = ()
    if project:
        trust_query += " WHERE project=?"
        params = (project,)
    trust = [{**dict(row), "trusted": bool(row["trusted"])}
             for row in db.execute(trust_query, params)]
    ordered_branches = sorted(branches.values(),
                             key=lambda b: b.get("updated_utc") or "", reverse=True)
    priorities = {"BLOCKED": 0, "FAILED": 0, "RUNNING": 1,
                  "QUEUED": 2, "ASSIGNED": 2, "COMPLETED": 3}
    ordered_branches.sort(key=lambda b: priorities.get(b["status"], 9))
    return {
        "counts": counts, "today": {"completed": finished_today},
        "running": running[:20], "blocked": blocked[:20],
        "next": next_tasks[:20], "branches": ordered_branches,
        "integration_trust": trust,
    }


def narration(briefing: dict[str, Any], *, max_items: int = 5) -> str:
    """Deterministic human meeting notes from the same task source as APIs."""
    result: list[str] = []
    active = briefing["running"]
    blockers = briefing["blocked"]
    pending = briefing["next"]
    completed = briefing["counts"].get("completed", 0)
    total_running = briefing["counts"].get("running", 0)
    result.append(f"{total_running} active task{'s' if total_running != 1 else ''}; "
                  f"{completed} completed task{'s' if completed != 1 else ''} recorded.")
    for t in active[:max_items]:
        location = f" on {t['machine']}" if t["machine"] else ""
        result.append(f"{t['owner']} owns {t['title']}; {t['executor'] or 'assignee not chosen'}"
                      f" is executing{location}.")
    for t in blockers[:max_items]:
        result.append(f"Blocked: {t['title']} — {t['blocker'] or 'reason not recorded'}."
                      f" Owner: {t['owner']}.")
    for b in briefing["branches"][:max_items]:
        if b["merged_into"]:
            result.append(f"Branch {b['branch']} merged into {b['merged_into']}.")
        elif b["reviews"]:
            result.append(f"Branch {b['branch']} was reviewed {b['reviews']} time(s):"
                          f" {b['convergence']}.")
    if pending:
        next_item = pending[0]
        result.append(f"Next: {next_item['title']} (owner: {next_item['owner']}).")
    return " ".join(result)
