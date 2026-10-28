"""Saved plans: the owner's own workflows, kept as text in the configuration.

A saved plan is not code.  Its text is the authority, exactly like a plan typed
into the chat; its fields (repository, branch rule, machines, stop conditions,
notification and approval points) are facts the coordinator enforces around
that text.  This module provides the authoring helper's back end:

* :func:`templates` and :func:`guidance` — starter templates and field help,
  read from ``data/plan_templates.toml`` (content, not source);
* :func:`validate_saved_plan` — plain-word problems that stop a plan being
  saved, and warnings that do not;
* :func:`constraints_for` / :func:`apply_constraints` — the saved fields turned
  into rules on the planner's jobs;
* :func:`run_text` — the text a scheduled run sends to the planner.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any, Iterable

from .branches import BRANCH_PLACEHOLDERS, protected_set, protected_write_allowed, render_branch_name
from .config import Config, ConfigError
from .config_sections import BRANCH_RULES, SavedPlanConfig
from .content import load_toml
from .planner import ANY_MACHINE, PlannedJob

__all__ = [
    "NAME_PATTERN",
    "STOP_STATES",
    "data",
    "templates",
    "guidance",
    "validate_saved_plan",
    "constraints_for",
    "apply_constraints",
    "approval_matches",
    "run_text",
    "fields_of",
]

DATA_FILE = Path(__file__).resolve().parent / "data" / "plan_templates.toml"
NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
STOP_STATES = ("FAILED", "BLOCKED", "STOPPED")
NONE_WORD = "none"


class _Blank(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def data() -> dict[str, Any]:
    return load_toml(DATA_FILE)


def _estate(config: Config) -> dict[str, str]:
    default = config.default_repository()
    enabled = [m.name for m in config.enabled_machines()]
    return {
        "repository": default.name if default else "",
        "machines": ", ".join(enabled) or ANY_MACHINE,
        "planner": config.planner.agent,
    }


def templates(config: Config) -> list[dict[str, Any]]:
    """Starter templates with their text filled from the configured estate."""
    estate = _Blank(_estate(config))
    out = []
    for template_id, body in (data().get("templates") or {}).items():
        item = dict(body)
        item["id"] = template_id
        item["text"] = str(body.get("text", "")).strip().format_map(estate)
        if not item.get("repository"):
            item["repository"] = estate["repository"]
        out.append(item)
    return out


def guidance() -> dict[str, str]:
    return {str(k): str(v) for k, v in (data().get("guidance") or {}).items()}


def fields_of(plan: SavedPlanConfig) -> dict[str, Any]:
    return {
        "name": plan.name,
        "description": plan.description,
        "text": plan.text,
        "repository": plan.repository,
        "branch_rule": plan.branch_rule,
        "branch": plan.branch,
        "branch_pattern": plan.branch_pattern,
        "machines": list(plan.machines),
        "max_runs": plan.max_runs,
        "until": plan.until,
        "stop_on": list(plan.stop_on),
        "stop_when_output_contains": plan.stop_when_output_contains,
        "notify": list(plan.notify),
        "approve_before": list(plan.approve_before),
        "template": plan.template,
    }


# --------------------------------------------------------------------------
# validation
# --------------------------------------------------------------------------


def _list(value: Any) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    return [str(v).strip() for v in value if str(v).strip()]


def _mentions(text: str, words: Iterable[str]) -> list[str]:
    lowered = text.lower()
    return [w for w in words if re.search(r"\b" + re.escape(w.lower()) + r"\b", lowered)]


def validate_saved_plan(config: Config, fields: dict[str, Any]) -> dict[str, Any]:
    """Check a saved plan; ``ok`` is False when anything blocks saving it.

    Each issue is ``{"field", "level", "message"}`` where level is ``missing``,
    ``ambiguous`` or ``invalid`` (all block saving) or ``warning``.
    """
    issues: list[dict[str, str]] = []

    def add(field: str, level: str, message: str) -> None:
        issues.append({"field": field, "level": level, "message": message})

    words = data().get("words") or {}
    name = str(fields.get("name") or "").strip()
    text = str(fields.get("text") or "").strip()
    if not name:
        add("name", "missing", "Give the plan a short name.")
    elif not NAME_PATTERN.match(name):
        add("name", "invalid", "Use only letters, digits, hyphens and underscores in the name (at most 64).")
    if not text:
        add("text", "missing", "Write what the plan should do, in your own words.")

    configured = ", ".join(sorted(config.repositories)) or "none"
    repo = None
    repo_name = str(fields.get("repository") or "").strip()
    if not repo_name:
        add("repository", "missing", f"Name the target repository. Configured repositories: {configured}.")
    else:
        try:
            repo = config.repository(repo_name)
        except ConfigError:
            add("repository", "invalid", f"Repository '{repo_name}' is not configured. Configured: {configured}.")

    _check_branch(config, fields, repo, text, words, add)
    _check_machines(config, fields, repo, add)
    _check_stops(fields, text, add)
    _check_notify(config, fields, add)
    _check_approvals(config, fields, text, words, add)

    blocking = [i for i in issues if i["level"] != "warning"]
    return {"ok": not blocking, "issues": issues}


def _check_branch(config, fields, repo, text, words, add) -> None:
    rule = str(fields.get("branch_rule") or "").strip()
    if not rule:
        add(
            "branch_rule",
            "missing",
            "Choose a branch rule: fixed (one branch you name), dynamic (a new branch per task) "
            "or none (the plan only reads).",
        )
        return
    if rule not in BRANCH_RULES:
        add("branch_rule", "invalid", "The branch rule must be fixed, dynamic or none.")
        return
    branch = str(fields.get("branch") or "").strip()
    pattern = str(fields.get("branch_pattern") or "").strip()
    if rule == "fixed":
        if not branch:
            add("branch", "missing", "The branch rule is fixed but no branch name is given.")
        elif repo is not None:
            protected = protected_set(repo.protected_branches, config.worker.protected_branches)
            allowed = any(
                protected_write_allowed(branch, protected, repo.allow_protected_writes, m.allows_main)
                for m in config.modes.values()
                if m.writes
            )
            if not allowed:
                add(
                    "branch",
                    "invalid",
                    f"Branch '{branch}' is protected in repository '{repo.name}'; no job may write "
                    "to it. Choose another branch or a dynamic name.",
                )
    elif rule == "dynamic":
        if branch:
            add("branch", "ambiguous", "The branch rule is dynamic, so leave the fixed branch name empty.")
        effective = pattern or (repo.branch_pattern if repo is not None else "")
        if not effective:
            add(
                "branch_pattern",
                "missing",
                "The branch rule is dynamic but neither the plan nor the repository gives a naming "
                "pattern (for example bot/{plan_id}-{task}).",
            )
        else:
            try:
                sample = render_branch_name(effective, {k: k for k in BRANCH_PLACEHOLDERS})
            except ValueError as exc:
                add("branch_pattern", "invalid", str(exc))
            else:
                if repo is not None and sample in protected_set(repo.protected_branches):
                    add("branch_pattern", "invalid", "The naming pattern produces a protected branch name.")
    elif rule == NONE_WORD:
        writing = _mentions(text, words.get("writing") or [])
        if branch or pattern:
            add("branch", "ambiguous", "The branch rule is none, so leave the branch and pattern empty.")
        if writing:
            add(
                "branch_rule",
                "ambiguous",
                "The branch rule is none (the plan only reads), but the text asks to "
                + ", ".join(writing)
                + ". Choose a fixed or dynamic branch, or remove the writing steps.",
            )


def _check_machines(config, fields, repo, add) -> None:
    machines = _list(fields.get("machines"))
    if not machines:
        add("machines", "missing", "List the machines that may run this plan, or any to let the coordinator choose.")
        return
    for name in machines:
        if name == ANY_MACHINE:
            continue
        try:
            machine = config.resolve_machine(name)
        except ConfigError:
            add("machines", "invalid", f"Machine '{name}' is not configured.")
            continue
        if not machine.enabled:
            add("machines", "warning", f"Machine '{machine.name}' is disabled; runs will not use it until it is enabled.")
        if repo is not None and not config.checkout(machine, repo.name):
            add("machines", "invalid", f"Machine '{machine.name}' has no checkout of repository '{repo.name}'.")


def _check_stops(fields, text, add) -> None:
    max_runs = fields.get("max_runs")
    until = str(fields.get("until") or "").strip()
    stop_on = _list(fields.get("stop_on"))
    marker = str(fields.get("stop_when_output_contains") or "").strip()
    try:
        max_runs = int(max_runs) if max_runs not in (None, "") else 0
    except (TypeError, ValueError):
        add("max_runs", "invalid", "The run limit must be a whole number.")
        max_runs = 0
    if max_runs < 0:
        add("max_runs", "invalid", "The run limit cannot be negative.")
    if until:
        try:
            date.fromisoformat(until)
        except ValueError:
            add("until", "invalid", "Write the end date as YYYY-MM-DD.")
    unknown = [s for s in stop_on if s not in STOP_STATES]
    if unknown:
        add("stop_on", "invalid", f"Stop states must be among {', '.join(STOP_STATES)}; not {', '.join(unknown)}.")
    if not (max_runs or until or stop_on or marker):
        add(
            "stop_conditions",
            "missing",
            "Say when the plan stops: a run limit, an end date, the states that stop it, or a word "
            "in the report (such as CONVERGED).",
        )
    if marker and marker not in text:
        add(
            "stop_when_output_contains",
            "warning",
            f"The stop word '{marker}' does not appear in the text; ask the agent to write it when the work is done.",
        )


def _check_notify(config, fields, add) -> None:
    notify = _list(fields.get("notify"))
    if not notify:
        add("notify", "missing", "Say who is told about runs: name a notification channel, or none.")
        return
    if NONE_WORD in notify and len(notify) > 1:
        add("notify", "ambiguous", "Notification channels include none and a channel; choose one or the other.")
    for name in notify:
        if name != NONE_WORD and name not in config.notifications:
            add(
                "notify",
                "invalid",
                f"Notification channel '{name}' is not configured. Configured: "
                + (", ".join(sorted(config.notifications)) or "none")
                + ".",
            )


def _check_approvals(config, fields, text, words, add) -> None:
    points = _list(fields.get("approve_before"))
    if not points:
        add(
            "approve_before",
            "missing",
            "Name the approval points (for example merge, push, main-write), or none if every step may run without approval.",
        )
        return
    if NONE_WORD in points and len(points) > 1:
        add("approve_before", "ambiguous", "Approval points include none and other points; choose one or the other.")
        return
    risky = _mentions(text, words.get("approval") or [])
    if NONE_WORD in points and risky:
        add(
            "approve_before",
            "warning",
            "The text mentions " + ", ".join(risky) + " but no step waits for approval.",
        )
    elif risky and not any(p in config.modes or p in risky for p in points):
        add(
            "approve_before",
            "warning",
            "The text mentions " + ", ".join(risky) + ", which is not an approval point.",
        )


# --------------------------------------------------------------------------
# constraints and run text
# --------------------------------------------------------------------------


def constraints_for(plan: SavedPlanConfig) -> dict[str, Any]:
    machines = [m for m in plan.machines if m]
    return {
        "saved_plan": plan.name,
        "repository": plan.repository,
        "branch_rule": plan.branch_rule,
        "branch": plan.branch,
        "branch_pattern": plan.branch_pattern,
        "machines": [] if ANY_MACHINE in machines else machines,
        "approve_before": [p for p in plan.approve_before if p != NONE_WORD],
        "stop_when_output_contains": plan.stop_when_output_contains,
        "notify": list(plan.notify),
    }


def approval_matches(points: Iterable[str], mode: str, instructions: str) -> bool:
    for point in points:
        if point == mode or _mentions(instructions, [point]):
            return True
    return False


def apply_constraints(config: Config, jobs: list[PlannedJob], constraints: dict[str, Any] | None) -> None:
    """Enforce a saved plan's fields on the planner's jobs (in place)."""
    if not constraints:
        return
    repo_name = constraints.get("repository")
    machines = constraints.get("machines") or []
    rule = constraints.get("branch_rule")
    fixed = constraints.get("branch")
    points = constraints.get("approve_before") or []
    for job in jobs:
        problems: list[str] = []
        if repo_name and job.repository != repo_name:
            problems.append(f"the saved plan works on repository {repo_name!r}, not {job.repository!r}")
        if machines and job.machine != ANY_MACHINE and job.machine not in machines:
            problems.append(f"the saved plan allows machines {', '.join(machines)}, not {job.machine!r}")
        mode = config.modes.get(job.mode)
        if mode is not None and mode.writes:
            if rule == "fixed":
                if job.branch in (None, fixed) and job.branch_rule != "dynamic":
                    job.branch = fixed
                    job.branch_rule = "fixed"
                else:
                    problems.append(f"the saved plan writes only to branch {fixed!r}")
            elif rule == "dynamic":
                if job.branch:
                    problems.append("the saved plan derives branch names; this job named a fixed branch")
                else:
                    job.branch_rule = "dynamic"
            elif rule == NONE_WORD:
                problems.append("the saved plan only reads; this job would write")
        if points and approval_matches(points, job.mode, job.instructions):
            job.needs_approval = True
        if problems:
            job.problems.extend(problems)
            job.state = "BLOCKED"


def run_text(plan: SavedPlanConfig) -> str:
    """The owner's text plus the saved fields, as the planner sees a scheduled run."""
    template = str((data().get("run") or {}).get("facts", ""))
    if plan.branch_rule == "fixed":
        detail = f" ({plan.branch})"
    elif plan.branch_rule == "dynamic":
        detail = f" (pattern {plan.branch_pattern})" if plan.branch_pattern else ""
    else:
        detail = ""
    facts = template.format_map(
        _Blank(
            name=plan.name,
            repository=plan.repository or "",
            branch_rule=plan.branch_rule or "",
            branch_detail=detail,
            machines=", ".join(plan.machines) or ANY_MACHINE,
            approve_before=", ".join(plan.approve_before) or NONE_WORD,
        )
    )
    return plan.text.strip() + "\n\n" + facts.strip() + "\n"
