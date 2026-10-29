"""Plan interpretation.

The planner is a *function*, not a second autonomous manager: it makes one
call to the configured coding-agent CLI, asks for a small JSON job list, and
then validates that list deterministically.  It never runs a command taken
from the generated text, and it never widens the user's plan.
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import harness_limits
from .agents import AgentContext
from .branches import protected_set, protected_write_allowed
from .config import Config, ConfigError
from .config_sections import JOB_PURPOSES

__all__ = [
    "ANY_MACHINE",
    "PlannedJob",
    "PlanInterpretation",
    "interpret_plan",
    "render_plan_prompt",
    "validate_jobs",
]

# A job may leave the machine to the coordinator, which picks one at dispatch.
ANY_MACHINE = "any"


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
    repository: str | None = None
    branch_rule: str | None = None  # None/"fixed" = the named branch; "dynamic" = derived
    needs_approval: bool = False
    conflict: str | None = None   # how the job differs from the request; it then needs approval
    requires: list[str] = field(default_factory=list)
    operator: str | None = None
    purpose: str | None = None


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
        checkouts = sorted(
            name for name in config.repositories if config.checkout(machine, name)
        )
        lines.append(
            f"- machine {machine.name!r} ({state}); agents: "
            f"{', '.join(machine.agents) if machine.agents else 'none'}; "
            f"capabilities: {', '.join(machine.capabilities) or 'none'}; "
            f"repositories: {', '.join(checkouts) or 'none'}"
        )
    lines.append(f"- machine {ANY_MACHINE!r}: let the coordinator choose a suitable machine")
    if config.operators:
        lines.append("")
        lines.append("Bots (persistent team identities; each has its own machine, coding harnesses and role):")
        for op in sorted(config.operators.values(), key=lambda o: o.name):
            lines.append(
                f"- Bot {op.name!r} ({op.display_name}; role: {(op.description or 'general coding')[:120]}; "
                f"personality: {op.personality[:180] or 'not specified'}): "
                f"machine {op.machine!r}; harnesses: "
                f"{', '.join(config.operator_harnesses(op)) or 'none'}; preferred: "
                f"{op.preferred_harness or 'none'}; assign using the job operator field"
            )
    lines.append("")
    lines.append("Job purposes: " + ", ".join(JOB_PURPOSES))
    lines.append("")
    lines.append("Repositories:")
    for repo in sorted(config.repositories.values(), key=lambda r: r.name):
        lines.append(
            f"- {repo.name!r}{' (default)' if repo.default or len(config.repositories) == 1 else ''}: "
            f"protected branches: {', '.join(protected_set(repo.protected_branches))}; "
            f"dynamic branch pattern: {repo.branch_pattern or 'none'}"
            + (f"; CI command: {repo.ci_command}" if repo.ci_command else "")
            + (f"; local deployment command: {repo.deploy_command}" if repo.deploy_command else "")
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


def _request_check_rules() -> str:
    """The check of the job list against the request (data/planner_rules.toml)."""
    path = Path(__file__).with_name("data") / "planner_rules.toml"
    return str(tomllib.loads(path.read_text(encoding="utf-8"))["rules"]).strip()


def render_plan_prompt(
    config: Config,
    plan_text: str,
    previous: dict[str, Any] | None = None,
    results: dict[str, Any] | None = None,
    existing_job_ids: list[str] | None = None,
) -> str:
    """Build the planner prompt from the configured system prompt + facts."""
    parts = [config.planner.system_prompt, _request_check_rules()]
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


def valid_job_id(value: str) -> bool:
    """A job id is one bounded path component: it becomes a folder name and a key after a colon."""
    return value not in {".", ".."} and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", value) is not None


def reserved_job_id(value: str) -> bool:
    """Names a plan folder already uses for its own files."""
    return value.casefold() in {
        "original-workplan.md", "constraints.json", "interpreted-jobs.json", "passes.json",
        "interpretation-error.txt", "followup-error.txt", "amendments", "reviews", "planner",
    } or value.casefold().startswith("planner-")


def validate_jobs(
    config: Config,
    payload: dict[str, Any],
    plan_text: str,
    known_extra_ids: set[str] | None = None,
    default_repository: str | None = None,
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
        # the planner's ids come from a model and become folder names (ported from bot-integration)
        if not valid_job_id(job_id) or reserved_job_id(job_id):
            problems.append(f"invalid job id {job_id!r}: use a safe 1-80 character path component "
                            "that is not reserved for plan metadata")
            continue
        if job_id in seen_ids:
            problems.append(f"duplicate job id {job_id!r}")
            continue
        seen_ids.add(job_id)

        machine_name = str(raw_job.get("machine") or "")
        repository_name = raw_job.get("repository")
        repository_name = str(repository_name) if repository_name not in (None, "", "null") else None
        branch_rule = raw_job.get("branch_rule")
        branch_rule = str(branch_rule) if branch_rule not in (None, "", "null") else None
        needs_approval = bool(raw_job.get("needs_approval", False))
        # the planner found that this job differs from the request: the owner confirms it first
        conflict = raw_job.get("conflict")
        conflict = str(conflict).strip() if conflict not in (None, "", "null") else None
        if conflict:
            needs_approval = True
        requires = [str(r) for r in (raw_job.get("requires") or [])]
        purpose = raw_job.get("purpose")
        purpose = str(purpose).lower() if purpose not in (None, "", "null") else None
        operator_name = raw_job.get("operator")
        operator_name = str(operator_name) if operator_name not in (None, "", "null") else None
        agent_name = str(raw_job.get("agent") or "")
        mode_name = str(raw_job.get("mode") or "")
        branch = raw_job.get("branch")
        branch = str(branch) if branch not in (None, "", "null") else None
        depends_on = [str(d) for d in (raw_job.get("depends_on") or [])]
        instructions = str(raw_job.get("instructions") or "").strip()

        job_problems: list[str] = []

        if purpose is not None and purpose not in JOB_PURPOSES:
            purpose = "other"

        # An operator stands for a machine and its harnesses: resolve it first,
        # so the usual machine and agent checks below apply unchanged.
        operator = None
        if operator_name:
            operator = config.find_operator(operator_name)
            if operator is None:
                job_problems.append(
                    f"operator {operator_name!r} is not configured "
                    f"(configured: {', '.join(sorted(config.operators)) or 'none'})"
                )
            else:
                harnesses = config.operator_harnesses(operator)
                if machine_name.strip().lower() in {ANY_MACHINE, ""}:
                    machine_name = operator.machine
                else:
                    try:
                        named = config.resolve_machine(machine_name).name
                    except ConfigError:
                        named = machine_name
                    if named != operator.machine:
                        job_problems.append(
                            f"operator {operator.display_name!r} works on machine "
                            f"{operator.machine!r}, not {machine_name!r}"
                        )
                if not agent_name:
                    agent_name = config.operator_harness(operator)
                elif agent_name not in harnesses:
                    job_problems.append(
                        f"operator {operator.display_name!r} may use {', '.join(harnesses) or 'no harness'}, "
                        f"not {agent_name!r}"
                    )

        repository = None
        try:
            repository = config.repository(repository_name or default_repository)
        except ConfigError as exc:
            job_problems.append(str(exc))

        any_machine = machine_name.strip().lower() in {ANY_MACHINE, ""}
        machine = None
        if not any_machine:
            try:
                machine = config.resolve_machine(machine_name)
            except ConfigError as exc:
                job_problems.append(str(exc))
        elif repository is not None:
            candidates = [
                m
                for m in config.enabled_machines()
                if agent_name in m.agents
                and config.checkout(m, repository.name)
                and set(requires) <= set(m.capabilities)
            ]
            if not candidates:
                job_problems.append(
                    f"no enabled machine has agent {agent_name!r}, a checkout of repository "
                    f"{repository.name!r} and the capabilities {requires or 'none'}"
                )

        if machine is not None and repository is not None:
            if not config.checkout(machine, repository.name):
                job_problems.append(
                    f"machine {machine.name!r} has no checkout of repository {repository.name!r}"
                )
            missing = [r for r in requires if r not in machine.capabilities]
            if missing:
                job_problems.append(
                    f"machine {machine.name!r} lacks the required capabilities: {', '.join(missing)}"
                )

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
                # the owner may name the machine by any of its aliases ("machine 1")
                and not any(
                    _mentions(plan_text, alias)
                    for alias, target in config.aliases.items()
                    if target == machine.name
                )
                # or by an operator that works on it
                and not any(
                    any(_mentions(plan_text, n) for n in op.known_as())
                    for op in config.operators.values()
                    if op.machine == machine.name
                )
                # or the plan asks for a tool only this machine has ("GPT review"): no assumption
                and [m.name for m in config.enabled_machines() if agent_name in m.agents
                     and (repository is None or config.checkout(m, repository.name))] != [machine.name]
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
        if branch_rule not in (None, "fixed", "dynamic"):
            job_problems.append(f"branch_rule {branch_rule!r} must be 'fixed' or 'dynamic'")
        dynamic = branch_rule == "dynamic"
        if dynamic:
            if mode is not None and not mode.writes:
                job_problems.append("a dynamic branch is only meaningful for a writing job")
            if branch:
                job_problems.append("a dynamic branch job must not also name a fixed branch")
        if (
            mode is not None
            and mode.writes
            and branch
            and repository is not None
            and not protected_write_allowed(
                branch,
                protected_set(repository.protected_branches, config.worker.protected_branches),
                repository.allow_protected_writes,
                mode.allows_main,
            )
        ):
            job_problems.append(
                f"branch {branch!r} is protected in repository {repository.name!r}; the "
                "configuration does not allow writing to it"
            )
        if mode is not None and not dynamic:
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
                machine=machine.name if machine is not None else (ANY_MACHINE if any_machine else machine_name),
                agent=agent_name,
                mode=mode_name,
                branch=branch,
                depends_on=depends_on,
                instructions=instructions,
                state="BLOCKED" if job_problems else "QUEUED",
                problems=job_problems,
                repository=repository.name if repository is not None else repository_name,
                branch_rule=branch_rule,
                needs_approval=needs_approval,
                requires=requires,
                operator=operator.name if operator is not None else None,
                purpose=purpose,
                conflict=conflict,
            )
        )

    # a dependency cycle blocks every job in it (ported from bot-integration)
    known = {job.id for job in jobs}
    graph = {job.id: set(job.depends_on) & known for job in jobs}
    ready = [key for key, deps in graph.items() if not deps]
    while ready:
        done = ready.pop()
        graph.pop(done)
        for key, deps in graph.items():
            if done in deps:
                deps.discard(done)
                if not deps:
                    ready.append(key)
    if graph:
        reason = "dependency cycle involving " + ", ".join(sorted(graph))
        problems.append(reason)
        for job in jobs:
            if job.id in graph:
                job.state = "BLOCKED"
                job.problems.append(reason)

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
    default_repository: str | None = None,
) -> PlanInterpretation:
    """Run one planning pass and return validated jobs."""
    work_dir.mkdir(parents=True, exist_ok=True)
    prompt_file = work_dir / "planner-prompt.txt"
    message_file = work_dir / "planner-message.txt"
    log_file = work_dir / "planner.log"

    prompt = render_plan_prompt(
        config, plan_text, previous=previous, results=results, existing_job_ids=existing_job_ids
    )
    prompt_file.write_text(prompt, encoding="utf-8")

    agent, run = harness_limits.run_chief(config, lambda agent: AgentContext(
        repo=str(work_dir),
        mode="read",
        plan_id="plan",
        job_id="planner",
        prompt_file=str(prompt_file),
        message_file=str(message_file),
        log_file=str(log_file),
        plan_file=str(prompt_file),
        sandbox=agent.sandbox_by_mode.get("read", ""),
    ), cwd=str(work_dir))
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

    jobs, problems = validate_jobs(
        config,
        payload,
        plan_text,
        known_extra_ids=set(existing_job_ids or ()),
        default_repository=default_repository,
    )
    for job in jobs:
        if job.problems:
            job.state = "BLOCKED"
    return PlanInterpretation(jobs=jobs, raw=payload, error="; ".join(problems) or None)
