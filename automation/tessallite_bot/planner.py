"""Plan interpretation.

The planner is a *function*, not a second autonomous manager: it makes one
call to the configured coding-agent CLI, asks for a small JSON job list, and
then validates that list deterministically.  It never runs a command taken
from the generated text, and it never widens the user's plan.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .agents import AgentContext, run_agent
from .config import Config, ConfigError

__all__ = ["PlannedJob", "PlanInterpretation", "interpret_plan", "render_plan_prompt"]


@dataclass
class PlannedJob:
    id: str
    machine: str
    agent: str
    mode: str
    branch: str | None
    depends_on: list[str]
    instructions: str
    state: str = "QUEUED"
    problems: list[str] = field(default_factory=list)


@dataclass
class PlanInterpretation:
    jobs: list[PlannedJob]
    raw: dict[str, Any]
    error: str | None = None


# --------------------------------------------------------------------------
# prompt construction
# --------------------------------------------------------------------------


def _capability_summary(config: Config) -> str:
    lines: list[str] = []
    for machine in sorted(config.machines.values(), key=lambda m: m.name):
        state = "enabled" if machine.enabled else "disabled"
        lines.append(
            f"- machine {machine.name!r} ({state}); agents: "
            f"{', '.join(machine.agents) if machine.agents else 'none'}"
        )
    lines.append("")
    lines.append("Task modes and what they permit:")
    for mode in sorted(config.modes.values(), key=lambda m: m.name):
        lines.append(
            f"- {mode.name}: writes={mode.writes}, "
            f"allows_branch_creation={mode.allows_branch_creation}, "
            f"allows_main={mode.allows_main}, "
            f"requires_named_branch={mode.requires_named_branch}"
        )
    if config.aliases:
        lines.append("")
        lines.append("Machine aliases the user may use:")
        for alias, target in sorted(config.aliases.items()):
            lines.append(f"- {alias!r} -> {target!r}")
    return "\n".join(lines)


def render_plan_prompt(
    config: Config,
    plan_text: str,
    previous: dict[str, Any] | None = None,
    results: dict[str, Any] | None = None,
    existing_job_ids: list[str] | None = None,
) -> str:
    """Build the planner prompt from the configured system prompt + facts."""
    parts = [config.planner.system_prompt]
    if config.planner.extra_instructions:
        parts.append(config.planner.extra_instructions)
    parts.append("Available machines, modes and aliases:")
    parts.append(_capability_summary(config))
    parts.append("")
    parts.append("=== BEGIN USER WORKPLAN (verbatim, this is the only authority) ===")
    parts.append(plan_text)
    parts.append("=== END USER WORKPLAN ===")
    if existing_job_ids:
        parts.append("")
        parts.append(
            "Job ids already used by earlier parts of this plan: "
            + ", ".join(existing_job_ids)
            + ". Use fresh, unused job ids for the jobs you add now."
        )
    if previous is not None:
        parts.append("")
        parts.append("=== PREVIOUS INTERPRETATION OF THE SAME PLAN (for reference only) ===")
        parts.append(json.dumps(previous, indent=2, sort_keys=True))
    if results:
        parts.append("")
        parts.append("=== ACTUAL RESULTS OF ALREADY FINISHED JOBS ===")
        parts.append(json.dumps(results, indent=2, sort_keys=True)[:20000])
        parts.append(
            "Use only the real identifiers and values above. Never invent issue numbers, "
            "branches or SHAs."
        )
    return "\n\n".join(parts)


# --------------------------------------------------------------------------
# JSON extraction and validation
# --------------------------------------------------------------------------


def _extract_json(text: str) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        # strip a fenced block
        match = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
        if match:
            text = match.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    if start == -1:
        raise ValueError("planner output contains no JSON object")
    depth = 0
    in_string = False
    escape = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start : index + 1])
    raise ValueError("planner output contains no complete JSON object")


def _mentions(text: str, needle: str) -> bool:
    return needle.lower() in text.lower()


def validate_jobs(
    config: Config,
    payload: dict[str, Any],
    plan_text: str,
    known_extra_ids: set[str] | None = None,
) -> tuple[list[PlannedJob], list[str]]:
    """Validate the planner's job list against the configuration and the plan."""
    problems: list[str] = []
    known_extra_ids = known_extra_ids or set()
    raw_jobs = payload.get("jobs")
    if not isinstance(raw_jobs, list):
        return [], ["planner output has no 'jobs' array"]

    jobs: list[PlannedJob] = []
    seen_ids: set[str] = set()

    for index, raw_job in enumerate(raw_jobs):
        if not isinstance(raw_job, dict):
            problems.append(f"job #{index + 1} is not an object")
            continue
        job_id = str(raw_job.get("id") or f"J{index + 1}")
        if job_id in seen_ids:
            problems.append(f"duplicate job id {job_id!r}")
            continue
        seen_ids.add(job_id)

        machine_name = str(raw_job.get("machine") or "")
        agent_name = str(raw_job.get("agent") or "")
        mode_name = str(raw_job.get("mode") or "")
        branch = raw_job.get("branch")
        branch = str(branch) if branch not in (None, "", "null") else None
        depends_on = [str(d) for d in (raw_job.get("depends_on") or [])]
        instructions = str(raw_job.get("instructions") or "").strip()

        job_problems: list[str] = []

        try:
            machine = config.resolve_machine(machine_name)
        except ConfigError as exc:
            job_problems.append(str(exc))
            machine = None

        if machine is not None:
            if not machine.enabled:
                job_problems.append(f"machine {machine.name!r} is disabled in configuration")
            if agent_name not in machine.agents:
                job_problems.append(
                    f"agent {agent_name!r} is not available on machine {machine.name!r} "
                    f"(available: {', '.join(machine.agents) or 'none'})"
                )
            if (
                config.validation.require_plan_mentions_machine
                and not _mentions(plan_text, machine.name)
                and machine.name not in (config.aliases and plan_text)
            ):
                job_problems.append(
                    f"the workplan does not mention machine {machine.name!r}; refusing to "
                    "assume the assignment"
                )

        if agent_name and agent_name not in config.agents:
            job_problems.append(f"agent {agent_name!r} is not configured")

        if mode_name not in config.modes:
            job_problems.append(
                f"mode {mode_name!r} is not configured "
                f"(configured modes: {', '.join(sorted(config.modes))})"
            )
        elif mode_name not in config.validation.allowed_modes:
            job_problems.append(f"mode {mode_name!r} is not an allowed mode")

        mode = config.modes.get(mode_name)
        if mode is not None:
            if mode.requires_named_branch and mode.writes:
                if not branch:
                    job_problems.append(
                        "the plan requires an explicit target branch for a writing job; "
                        "no branch was named"
                    )
                elif config.validation.require_branch_in_plan and not _mentions(plan_text, branch):
                    job_problems.append(
                        f"branch {branch!r} does not appear in the workplan; refusing to invent "
                        "branch authorisation"
                    )
            if branch and mode_name == "main" and not mode.allows_main:
                job_problems.append(f"mode {mode_name!r} does not permit writing to main")
            if branch and mode.allows_branch_creation is False and mode.requires_named_branch:
                if not _mentions(plan_text, branch):
                    job_problems.append(
                        f"branch {branch!r} is not named in the workplan and this mode does not "
                        "permit creating branches"
                    )

        if not instructions:
            job_problems.append("job has no instructions")

        for dependency in depends_on:
            if (
                dependency not in seen_ids
                and dependency not in known_extra_ids
                and dependency not in {str(j.get("id")) for j in raw_jobs[index + 1 :]}
            ):
                job_problems.append(f"dependency {dependency!r} refers to an unknown job")

        if job_problems:
            problems.extend(f"{job_id}: {problem}" for problem in job_problems)

        jobs.append(
            PlannedJob(
                id=job_id,
                machine=machine.name if machine is not None else machine_name,
                agent=agent_name,
                mode=mode_name,
                branch=branch,
                depends_on=depends_on,
                instructions=instructions,
                state="BLOCKED" if job_problems else "QUEUED",
                problems=job_problems,
            )
        )

    if len(jobs) > config.validation.max_jobs_per_plan:
        problems.append(
            f"planner returned {len(jobs)} jobs, more than the configured maximum "
            f"({config.validation.max_jobs_per_plan})"
        )
    return jobs, problems


# --------------------------------------------------------------------------
# interpretation entry point
# --------------------------------------------------------------------------


def interpret_plan(
    config: Config,
    plan_text: str,
    work_dir: Path,
    previous: dict[str, Any] | None = None,
    results: dict[str, Any] | None = None,
    existing_job_ids: list[str] | None = None,
) -> PlanInterpretation:
    """Run one planning pass and return validated jobs."""
    agent = config.agent(config.planner.agent)
    work_dir.mkdir(parents=True, exist_ok=True)
    prompt_file = work_dir / "planner-prompt.txt"
    message_file = work_dir / "planner-message.txt"
    log_file = work_dir / "planner.log"

    prompt = render_plan_prompt(
        config, plan_text, previous=previous, results=results, existing_job_ids=existing_job_ids
    )
    prompt_file.write_text(prompt, encoding="utf-8")

    context = AgentContext(
        repo=str(work_dir),
        mode="read",
        plan_id="plan",
        job_id="planner",
        prompt_file=str(prompt_file),
        message_file=str(message_file),
        log_file=str(log_file),
        plan_file=str(prompt_file),
        sandbox=agent.sandbox_by_mode.get("read", ""),
    )

    run = run_agent(agent, context, cwd=str(work_dir))
    if run.exit_code != 0:
        return PlanInterpretation(
            jobs=[],
            raw={},
            error=(
                f"planner agent {agent.name!r} exited with code {run.exit_code}; "
                f"see {log_file}"
            ),
        )

    try:
        payload = _extract_json(run.message)
    except (ValueError, json.JSONDecodeError) as exc:
        return PlanInterpretation(
            jobs=[],
            raw={},
            error=f"planner output is not usable JSON: {exc}",
        )

    jobs, problems = validate_jobs(config, payload, plan_text, known_extra_ids=set(existing_job_ids or ()))
    for job in jobs:
        if job.problems:
            job.state = "BLOCKED"
    return PlanInterpretation(jobs=jobs, raw=payload, error="; ".join(problems) or None)
