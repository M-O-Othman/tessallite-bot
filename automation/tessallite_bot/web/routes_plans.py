"""FastAPI routes for workplans, jobs, logs, and execution state."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..coordinator import Coordinator, JobView, PlanView
from ..models import ConfigError
from ..operations import project_of_plan

router = APIRouter(prefix="/api/plans", tags=["plans"])


class CreatePlanRequest(BaseModel):
    plan_text: str
    # the project (repository) selected in the browser: the default repository
    # for jobs that name none; never stored on the server
    project: str | None = None
    # the id of an earlier dry run of the same text: its interpretation is
    # reused, so dispatching after a preview costs no second planner call
    preview_id: str | None = None


class ApproveJobRequest(BaseModel):
    job_id: str


class AmendPlanRequest(BaseModel):
    amendment_text: str


class StopJobRequest(BaseModel):
    job_id: str | None = None


def _serialize_job(job: JobView, coordinator: Coordinator, include_result: bool = True) -> dict[str, Any]:
    res: dict[str, Any] = {
        "id": job.id,
        "short_id": job.short_id,
        "plan_id": job.plan_id,
        "machine": job.machine,
        "agent": job.agent,
        "branch": job.branch,
        "mode": job.mode,
        "depends_on": job.depends_on,
        "state": job.state,
        "result_path": job.result_path,
        "remote_pid": job.remote_pid,
        "stop_requested": job.stop_requested,
        "repository": job.repository,
        "branch_rule": job.branch_rule,
        "approval": job.approval,
        "requires": job.requires or [],
        "operator": job.operator,
        "operator_name": (
            coordinator.config.operators[job.operator].display_name
            if job.operator in coordinator.config.operators else job.operator
        ),
        "purpose": job.purpose,
    }
    if include_result:
        result = coordinator.job_result(job)
        if result is not None:
            res["result"] = result
    return res



def _human_title(text: str, plan: PlanView, coordinator: Coordinator) -> str:
    """A truthful, readable work title from the owner's recorded instructions."""
    for line in text.splitlines():
        candidate = line.strip().lstrip("#*- ").strip()
        if not candidate or candidate.lower() in {"plan", "workplan", "instructions", "tasks", "overview"}:
            continue
        # Do not expose multi-paragraph instructions as a heading.
        candidate = " ".join(candidate.split())
        return candidate if len(candidate) <= 110 else candidate[:107].rstrip() + "…"
    if plan.saved_plan:
        return plan.saved_plan.replace("_", " ").replace("-", " ")
    for job in plan.jobs:
        task_path = coordinator._job_dir(plan.id, job.short_id) / "instructions.txt"
        if task_path.is_file():
            try:
                task = task_path.read_text(encoding="utf-8").strip().splitlines()[0].strip()
            except (OSError, IndexError):
                task = ""
            if task:
                return task if len(task) <= 110 else task[:107].rstrip() + "…"
        if job.branch:
            return f"Work on {job.branch}"
    return "Untitled work"


def _human_progress(plan: PlanView, coordinator: Coordinator) -> str:
    """Describe observed work, never infer a phase from an unrelated timestamp."""
    jobs = plan.jobs
    if plan.state == "PLANNING":
        return "The Chief of Staff is preparing the work."
    if not jobs:
        return "No tasks were scheduled."
    if any(j.stop_requested and j.state == "RUNNING" for j in jobs):
        return "Stop was requested; waiting for the worker to confirm termination."
    approvals = [j for j in jobs if j.state == "QUEUED" and j.approval == "required"]
    working = next((j for j in jobs if j.state == "RUNNING"), None)
    if working:
        name = (coordinator.config.operators[working.operator].display_name
                if working.operator in coordinator.config.operators
                else f"The {working.agent} tool")
        actions = {"review": "reviewing", "fix": "fixing", "test": "testing",
                   "implement": "implementing", "inspect": "inspecting",
                   "deploy": "deploying", "merge": "merging"}
        action = actions.get(working.purpose or "", "working on")
        target = f" {working.branch}" if working.branch else " the assigned task"
        return f"{name} is {action}{target}."
    if approvals:
        count = len(approvals)
        return f"{count} task{' needs' if count == 1 else 's need'} your approval before work can continue."
    if plan.state == "RUNNING":
        queued = sum(j.state == "QUEUED" for j in jobs)
        if queued:
            return f"{queued} task{' is' if queued == 1 else 's are'} waiting to start."
        return "Work is in progress."
    if plan.state == "DONE":
        return "The task is complete." if len(jobs) == 1 else f"All {len(jobs)} tasks are complete."
    if plan.state == "BLOCKED":
        return "Work is blocked. Details explain what prevented progress."
    if plan.state == "FAILED":
        return "A task failed. Open details to see the recorded error."
    if plan.state == "STOPPED":
        return "Work was stopped."
    return f"Current status: {plan.state.lower()}."

def _serialize_plan(plan: PlanView, coordinator: Coordinator, include_detail: bool = False) -> dict[str, Any]:
    plan_dir = coordinator.plan_dir(plan.id)
    error_file = plan_dir / "interpretation-error.txt"
    error = error_file.read_text(encoding="utf-8").strip() if error_file.is_file() else None

    raw_plan_text = ""
    raw_path = coordinator.plan_workplan_path(plan)
    if raw_path.is_file():
        try:
            raw_plan_text = raw_path.read_text(encoding="utf-8")
        except OSError:
            raw_plan_text = ""

    amendments: list[dict[str, str]] = []
    amendments_dir = plan_dir / "amendments"
    if amendments_dir.is_dir():
        for f in sorted(amendments_dir.glob("*.md")):
            try:
                amendments.append({"name": f.name, "text": f.read_text(encoding="utf-8")})
            except OSError:
                continue

    data: dict[str, Any] = {
        "id": plan.id,
        "title": _human_title(raw_plan_text, plan, coordinator),
        "update": _human_progress(plan, coordinator),
        "revision": plan.revision,
        "state": plan.state,
        "created_utc": plan.created_utc,
        "raw_plan_path": plan.raw_plan_path,
        "job_count": len(plan.jobs),
        "saved_plan": plan.saved_plan,
        "jobs": [_serialize_job(j, coordinator, include_result=include_detail) for j in plan.jobs],
        "interpretation_error": error,
    }

    if include_detail:
        data["raw_plan_text"] = raw_plan_text
        data["amendments"] = amendments

    return data


@router.get("")
def list_plans(request: Request, project: str | None = Query(default=None)) -> list[dict[str, Any]]:
    coordinator: Coordinator = request.app.state.coordinator
    plans = coordinator.plans()
    if project:
        plans = [p for p in plans if project in project_of_plan(coordinator, p)]
    return [_serialize_plan(p, coordinator, include_detail=False) for p in reversed(plans)]


@router.get("/{plan_id}")
def get_plan(plan_id: str, request: Request) -> dict[str, Any]:
    coordinator: Coordinator = request.app.state.coordinator
    plan = coordinator.plan(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail=f"Plan {plan_id!r} not found")
    return _serialize_plan(plan, coordinator, include_detail=True)


def run_preview(coordinator: Coordinator, text: str, project: str | None = None) -> dict[str, Any]:
    """Interpret ``text`` with the planner without recording a plan or a job."""
    if project:
        coordinator.config.repository(project)  # an unknown project is an error, not a guess
    from ..planner import interpret_plan

    # each preview gets its own directory: concurrent previews never collide
    preview_id = datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')
    preview_dir = _preview_root(coordinator) / preview_id
    preview_dir.mkdir(parents=True, exist_ok=True)
    interpretation = interpret_plan(coordinator.config, text, preview_dir, default_repository=project)

    jobs_summary = []
    problems = []
    for j in interpretation.jobs:
        jobs_summary.append({
            "id": j.id,
            "machine": j.machine,
            "agent": j.agent,
            "mode": j.mode,
            "branch": j.branch,
            "branch_rule": j.branch_rule,
            "repository": j.repository,
            "needs_approval": j.needs_approval,
            "operator": j.operator,
            "operator_name": (coordinator.config.operators[j.operator].display_name
                              if j.operator in coordinator.config.operators else j.operator),
            "purpose": j.purpose,
            # the text named another project: dispatch must be a conscious choice
            "outside_project": bool(project and j.repository and j.repository != project),
            "depends_on": j.depends_on,
            "instructions": j.instructions,
            "problems": j.problems,
        })
        problems.extend(j.problems)

    (preview_dir / "preview.json").write_text(
        json.dumps({"plan_text": text, "raw": interpretation.raw, "project": project}), encoding="utf-8"
    )
    return {
        "preview_id": preview_id,
        "project": project,
        "success": bool(interpretation.jobs and not interpretation.error),
        "jobs": jobs_summary,
        "problems": problems,
        "interpretation_error": interpretation.error,
    }


@router.post("/preview")
def preview_plan(payload: CreatePlanRequest, request: Request) -> dict[str, Any]:
    text = payload.plan_text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Plan text cannot be empty")
    try:
        return run_preview(request.app.state.coordinator, text, payload.project)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


def _preview_root(coordinator: Coordinator) -> Path:
    root = coordinator.config.paths.local_work_dir / "preview"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _stored_preview(coordinator: Coordinator, preview_id: str | None, text: str) -> dict[str, Any] | None:
    """The planner output of an earlier preview of exactly this text, if any."""
    if not preview_id or not preview_id.isdigit():
        return None
    path = _preview_root(coordinator) / preview_id / "preview.json"
    if not path.is_file():
        return None
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    if stored.get("plan_text") != text or not isinstance(stored.get("raw"), dict) or not stored["raw"]:
        return None
    return stored["raw"]


@router.post("")
def create_plan(payload: CreatePlanRequest, request: Request) -> dict[str, Any]:
    text = payload.plan_text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Plan text cannot be empty")
    coordinator: Coordinator = request.app.state.coordinator
    try:
        preview = _stored_preview(coordinator, payload.preview_id, text)
        plan, interpretation = coordinator.create_plan(
            text, preview=preview, default_repository=payload.project or None
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

    problems = []
    if interpretation and interpretation.jobs:
        for j in interpretation.jobs:
            if j.problems:
                problems.extend(j.problems)

    return {
        "plan": _serialize_plan(plan, coordinator, include_detail=True),
        "interpretation_error": interpretation.error if interpretation else None,
        "problems": problems,
    }


@router.post("/{plan_id}/amend")
def amend_plan(plan_id: str, payload: AmendPlanRequest, request: Request) -> dict[str, Any]:
    text = payload.amendment_text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Amendment text cannot be empty")
    coordinator: Coordinator = request.app.state.coordinator
    plan = coordinator.plan(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail=f"Plan {plan_id!r} not found")

    try:
        updated_plan, interpretation = coordinator.amend(plan_id, text)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

    return {
        "plan": _serialize_plan(updated_plan, coordinator, include_detail=True),
        "interpretation_error": interpretation.error if interpretation else None,
    }


@router.post("/{plan_id}/stop")
def stop_plan(plan_id: str, request: Request, payload: StopJobRequest | None = None) -> dict[str, Any]:
    coordinator: Coordinator = request.app.state.coordinator
    plan = coordinator.plan(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail=f"Plan {plan_id!r} not found")
    job_id = payload.job_id if payload else None
    stopped = coordinator.stop(plan_id, job_id)
    return {"plan_id": plan_id, "stopped": stopped}


@router.post("/{plan_id}/approve")
def approve_job(plan_id: str, payload: ApproveJobRequest, request: Request) -> dict[str, Any]:
    coordinator: Coordinator = request.app.state.coordinator
    if coordinator.plan(plan_id) is None:
        raise HTTPException(status_code=404, detail=f"Plan {plan_id!r} not found")
    try:
        approved = coordinator.approve(plan_id, payload.job_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"plan_id": plan_id, "approved": approved}


@router.post("/{plan_id}/resume")
def resume_plan(plan_id: str, request: Request) -> dict[str, Any]:
    coordinator: Coordinator = request.app.state.coordinator
    plan = coordinator.plan(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail=f"Plan {plan_id!r} not found")
    try:
        resumed = coordinator.resume(plan_id)
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"plan_id": plan_id, "resumed": resumed}


@router.get("/{plan_id}/logs")
def get_logs(plan_id: str, request: Request, job: str | None = Query(default=None)) -> dict[str, Any]:
    coordinator: Coordinator = request.app.state.coordinator
    plan = coordinator.plan(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail=f"Plan {plan_id!r} not found")
    logs = coordinator.logs(plan_id, job)
    return {"plan_id": plan_id, "job": job, "logs": logs}


@router.get("/{plan_id}/logs/stream")
async def stream_logs(
    plan_id: str,
    request: Request,
    job: str | None = Query(default=None),
) -> StreamingResponse:
    coordinator: Coordinator = request.app.state.coordinator
    plan = coordinator.plan(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail=f"Plan {plan_id!r} not found")

    async def event_generator():
        last_log = ""
        while True:
            if await request.is_disconnected():
                break
            current_log = coordinator.logs(plan_id, job)
            if current_log != last_log:
                last_log = current_log
                yield f"data: {json.dumps({'logs': current_log})}\n\n"

            p = coordinator.plan(plan_id)
            if p is None or p.state in {"DONE", "FAILED", "STOPPED", "BLOCKED"}:
                yield f"data: {json.dumps({'logs': current_log, 'finished': True, 'state': p.state if p else 'UNKNOWN'})}\n\n"
                break
            await asyncio.sleep(2.0)

    return StreamingResponse(event_generator(), media_type="text/event-stream")
