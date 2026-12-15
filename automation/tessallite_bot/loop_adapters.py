"""The generic scenario tool adapters.

* ``gpt_bridge``      review job: the configured review agent reviews one exact SHA.
* ``fixer_bot``       fixer job: a Bot fixes, self-reviews, commits and pushes.
* ``chief_of_staff``  decision: the planner AI picks one declared outcome; the
                      scenario policy (configuration) overrides a decision that
                      breaks the owner's rules.
* ``chief_merge``     the Chief of Staff attends the merge of the converged SHA into the
                      integration branch (chief_merge.py).

Review and fixer work are ordinary coordinator plans, so they use the same
placement, Bot identities, branch protection and live network as every other job.
Scenario-specific rules live in ``[scenarios.<id>.policy]``, never in this module.
"""
from __future__ import annotations

import base64
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable

from . import deferred_checks, harness_limits, issue_hub, loop_git, loop_parking, qa_ledger, scenario_runs, task_ledger
from .content import load_toml
from .models import AgentContext, ConfigError
from .planner import _extract_json
from .scenario_defs import ScenarioPolicy

if TYPE_CHECKING:
    from .config import Config
    from .coordinator import Coordinator

PROMPTS_FILE = Path(__file__).parent / "data" / "loop_prompts.toml"
ALL_SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW")


def settings() -> dict[str, Any]:
    return load_toml(PROMPTS_FILE)


def earlier_answers(coordinator: Any, project: str | None) -> str:
    """The question ledger as the Chief of Staff reads it before asking the owner anything
    (prompts.earlier_answers, limits in [ledger])."""
    limits = settings()["ledger"]
    with coordinator._lock:
        digest = qa_ledger.digest(coordinator.db, project, entries=int(limits["entries"]),
                                  question_chars=int(limits["question_chars"]),
                                  answer_chars=int(limits["answer_chars"]))
    return settings()["prompts"]["earlier_answers"].strip().format(digest=digest)


def _decision_lines(coordinator: Any, project: str | None) -> list[str]:
    limits = settings()["ledger"]
    with coordinator._lock:
        return qa_ledger.project_decisions(coordinator.db, project, question_chars=int(limits["question_chars"]),
                                           answer_chars=int(limits["decision_chars"]),
                                           skip=tuple(limits.get("not_decisions", ())))


def decisions_path() -> str:
    """The decisions file the bot keeps on every branch ([ledger] decisions_file)."""
    return str(settings()["ledger"]["decisions_file"])


def decisions_file(coordinator: Any, project: str | None) -> str:
    """The decisions file's text, written into a worktree before each fix and merge commit."""
    lines = _decision_lines(coordinator, project)
    body = "\n".join(f"- {line}" for line in lines) or settings()["prompts"]["owner_decisions_none"].strip()
    return _render("decisions_file_text", decisions=body).strip() + "\n"


def owner_decisions(coordinator: Any, project: str | None, *, in_file: bool = False) -> str:
    """The owner's decisions in this project's loop, for every prompt that works on any of its
    branches (prompts.owner_decisions, limits in [ledger]); with ``in_file``, the commit carries
    the decisions file, and the prompt refers to it in place of the list (owner, 6 Dec 2026)."""
    if in_file:
        return _render("owner_decisions_ref", path=decisions_path())
    lines = _decision_lines(coordinator, project)
    if not lines:
        return settings()["prompts"]["owner_decisions_none"].strip()
    return _render("owner_decisions", decisions="\n".join(f"- {line}" for line in lines))


def seed_decisions(coordinator: Any, plan_id: str, project: str | None) -> None:
    """Give a writing job the current decisions file: the worker writes it into the worktree,
    and the job commits it with its change (seed.json next to the job's resume.json)."""
    folder = coordinator.plan_dir(plan_id) / "J1"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "seed.json").write_text(json.dumps({decisions_path(): decisions_file(coordinator, project)}),
                                      encoding="utf-8")


def scope_path(branch: str) -> str:
    """Where a branch's scope file is: written as its first commit by a change task, named in its
    review prompt (owner, 22 Nov 2026)."""
    return settings()["branch_scope"]["path"].format(slug=branch.replace("/", "-"))


def _render(name: str, **values: Any) -> str:
    return settings()["prompts"][name].strip().format_map({k: str(v) for k, v in values.items()})


def governing_files(config: "Config") -> str:
    """The governing documents, as configured ([worker] governing_files)."""
    return ", ".join(config.worker.governing_files) or "the repository's governing files"


def project_rules(config: "Config", project: str, none: str = "None.") -> str:
    """The repository's own instructions for a prompt that may write to its branches, with the
    owner's documents it must leave alone ({project_rules}); ``none`` when it has neither."""
    repository = config.repository(project)
    parts = [repository.instructions.strip()]
    if repository.owner_documents:
        parts.append(_render("owner_documents_rule", patterns=", ".join(repository.owner_documents)))
    return "\n\n".join(part for part in parts if part) or none


def governing(config: "Config") -> str:
    """The pointer to the governing documents every agent-facing loop prompt carries ({governing}):
    their names, never their text, so a change to them binds the next job (owner, 2 Dec 2026)."""
    return _render("governing_rule", governing_files=governing_files(config))


# -- findings -----------------------------------------------------------------

FINDING_LINE = re.compile(r"^\s*(?:[-*]\s*)?\[\s*(CRITICAL|HIGH|MEDIUM|LOW)\s*\]", re.IGNORECASE | re.MULTILINE)


def severity_counts(report: str) -> dict[str, int]:
    """Count finding lines of the required form '- [SEVERITY] F<n>: ...'.

    Severity words elsewhere (summary tables, prose, the REVIEW_SEVERITIES line) are not
    findings and are never counted.
    """
    counts = dict.fromkeys(ALL_SEVERITIES, 0)
    for match in FINDING_LINE.finditer(report):
        counts[match.group(1).upper()] += 1
    return counts


# The answer the review prompt asks for when the reviewer cannot open the commit: whatever counts
# follow it, it is not a review (3 Dec 2026: seven BLOCKED answers carried zero counts).
BLOCKED_ANSWER = re.compile(r"\A\W*BLOCKED\b")

# The two closing lines count wherever they stand: ChatGPT's answer sometimes joins them to the
# last finding, and a complete review must not be thrown away for that.  Each must appear once.
VERDICT = re.compile(r"REVIEW_SEVERITIES:\s*CRITICAL=(\d+)\s+HIGH=(\d+)\s+MEDIUM=(\d+)\s+LOW=(\d+)\b")
REVIEWED = re.compile(r"REVIEW_SHA:\s*([0-9a-f]{7,40})\b", re.IGNORECASE)


def read_verdict(report: str, head_sha: str | None) -> tuple[dict[str, int] | None, str]:
    """(counts, '') for a readable report about ``head_sha``; (None, why) otherwise.

    A report counts only when it is not a BLOCKED answer, states its totals in one
    REVIEW_SEVERITIES line and names the reviewed commit in one REVIEW_SHA line.  An unreadable report is
    never treated as clean.
    """
    if BLOCKED_ANSWER.match(report):
        line = report.strip().splitlines()[0][:200]
        return None, f"the reviewer answered BLOCKED: {line}"
    verdicts = VERDICT.findall(report)
    if len(verdicts) != 1:
        return None, "the report does not state REVIEW_SEVERITIES exactly once"
    shas = REVIEWED.findall(report)
    if len(shas) != 1:
        return None, "the report does not name the reviewed commit"
    if head_sha and not head_sha.lower().startswith(shas[0].lower()):
        return None, "the report describes a different commit"
    return dict(zip(ALL_SEVERITIES, (int(n) for n in verdicts[0]))), ""


def guard(policy: ScenarioPolicy | None, outcome: str, counts: dict[str, int], reason: str) -> tuple[str, str]:
    """Apply the scenario's rules to a decision: (final outcome, why it was replaced or '')."""
    if policy is None:
        return outcome, ""
    blocking = sum(counts.get(s, 0) for s in policy.blocking_severities)
    minor = sum(counts.get(s, 0) for s in policy.minor_severities)
    if blocking and outcome != policy.fallback_outcome:
        # any other choice (approve, trust, waive, unclear) with blocking findings is a fix
        return policy.fallback_outcome, f"{blocking} blocking finding(s) remain"
    if outcome in policy.clean_outcomes and minor:
        return policy.fallback_outcome, f"{minor} finding(s) remain and were not waived"
    if outcome in policy.waiver_outcomes and not reason.strip():
        return policy.fallback_outcome, "a waiver needs a written reason"
    return outcome, ""


def policy_outcome(policy: ScenarioPolicy | None, outcomes: list[str], counts: dict[str, int]) -> str | None:
    """The one outcome the routine's rules leave for these findings, or None when judgment is needed.

    Blocking findings leave only the fallback (a fix).  Without them, an approving outcome the
    step declares is left when no finding at all remains, or when the minor ones may stay
    (it is not a clean-only outcome); a waiver always needs the Chief of Staff's written reason.
    """
    if policy is None:
        return None
    blocking = sum(counts.get(s, 0) for s in policy.blocking_severities)
    minor = sum(counts.get(s, 0) for s in policy.minor_severities)
    if blocking:
        return policy.fallback_outcome if policy.fallback_outcome in outcomes else None
    left = [o for o in outcomes if o in policy.approving_outcomes + policy.clean_outcomes
            and not (minor and o in policy.clean_outcomes and o not in policy.approving_outcomes)]
    return left[0] if len(left) == 1 else None


def measured_counts(task: dict[str, Any]) -> dict[str, int]:
    """The strictest of the report's labelled findings and its stated totals."""
    measured = severity_counts(_report_text(task["context"]))
    stated = task["context"].get("counts") or {}
    return {s: max(measured[s], int(stated.get(s, 0) or 0)) for s in ALL_SEVERITIES}


def _rules(policy: ScenarioPolicy | None) -> str:
    if policy is None:
        return "- No extra rules."
    lines = []
    if policy.approving_outcomes:
        lines.append(f"- {', '.join(policy.approving_outcomes)}: only when there are no "
                     f"{'/'.join(policy.blocking_severities)} findings.")
    if policy.clean_outcomes:
        lines.append(f"- {', '.join(policy.clean_outcomes)}: only when there are no findings at all.")
    if policy.waiver_outcomes:
        lines.append(f"- {', '.join(policy.waiver_outcomes)}: only when there are no "
                     f"{'/'.join(policy.blocking_severities)} findings and the remaining "
                     f"{'/'.join(policy.minor_severities)} findings are insignificant; give the reason.")
    if policy.fallback_outcome:
        lines.append(f"- Otherwise: {policy.fallback_outcome}.")
    return "\n".join(lines) or "- No extra rules."


# -- review and fix jobs (coordinator plans) -----------------------------------

def _start_plan(coordinator: "Coordinator", project: str, text: str, job: dict[str, Any],
                *more: dict[str, Any]) -> str:
    plan, interpretation = coordinator.create_plan(text, preview={"jobs": [job, *more]}, default_repository=project)
    if interpretation.error:
        raise ConfigError(f"plan {plan.id} could not start: {interpretation.error}")
    return plan.id


HOSTED = re.compile(r"github\.com[/:]([\w.-]+/[\w.-]+?)(?:\.git)?/?$")


def hosted_name(remote_url: str | None) -> str:
    """'owner/name' of a GitHub remote; the reviewer opens the code there."""
    match = HOSTED.search(remote_url or "")
    if not match:
        raise ConfigError("reviewing by repository needs a GitHub remote_url for the project; "
                          "set review_by = \"diff\" for the project otherwise")
    return match.group(1)


def _review_fit(coordinator: "Coordinator", task: dict[str, Any], target: str) -> str:
    """Check 4 of a review: a lane is judged on its own change; the integration branch's review
    (or its batch branch's) judges how the work fits what is already merged (owner, 14 Dec 2026:
    "a lane review is stand alone, a merge review is looking at the big picture")."""
    from . import batch_branch   # batch_branch imports this module
    scenario = coordinator.config.scenarios[task["scenario"]]
    merged_here = {scenario.integration_branch} if scenario.integration_branch else set()
    if batch_branch.enabled(scenario):
        merged_here.add(batch_branch.name(scenario))
    return _render("review_fit_merge" if task["branch"] in merged_here else "review_fit_lane", integration=target)


def start_review(coordinator: "Coordinator", task: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    cfg = settings()
    repo = loop_git.local_checkout(coordinator.config, task["project"])
    loop_git.fetch(repo)
    head = loop_git.remote_sha(repo, task["branch"])
    if head is None:
        raise ConfigError(f"branch {task['branch']} does not exist on origin")
    # the commit carries the decisions file (a fix or merge wrote it): the prompt refers to it
    in_file = loop_git.has_file(repo, head, decisions_path())
    repository = coordinator.config.repository(task["project"])
    policy = coordinator.config.scenarios[task["scenario"]].policy
    severities = ", ".join((policy.blocking_severities + policy.minor_severities) if policy else ALL_SEVERITIES) or "LOW"
    integration = coordinator.config.scenarios[task["scenario"]].integration_branch
    # every round reviews the whole change (owner, 21 Nov 2026), with the earlier report as the list
    # of findings to check: a branch from its fork point, the integration branch from its trusted point
    if integration and task["branch"] == integration and task["context"].get("full_review"):
        # a queued full review (queue_review): every round covers the whole branch from main
        base_args = {"since": None}
    elif integration and task["branch"] == integration:
        trust = scenario_runs.trust(coordinator, task["scenario"], task["project"], integration)
        base_args = {"since": trust.get("sha") or task["context"].get("review_base")}
    else:
        base_args = {"also": integration, "since": None}
    earlier = _earlier_review(task["context"], cfg)
    carried = carried_records(coordinator, task) if integration and task["branch"] == integration else []
    if carried:
        earlier += "\n" + _render("review_carried", records=_listed(carried))
    goal = _goal(coordinator, task)
    scope = scope_path(task["branch"])
    fit = _review_fit(coordinator, task, integration or repository.base_branch)
    if (repository.review_by or cfg.get("review_by", "diff")) == "repository":
        # the reviewer reads the exact commit in the hosted repository: no size limit
        base = loop_git.review_base(repo, repository.base_branch, head, **base_args)
        hosted = repository.review_repository or hosted_name(repository.remote_url)
        text = _render("review_repository", hosted=hosted, branch=task["branch"],
                       base_branch=repository.base_branch, head_sha=head, base_sha=base,
                       compared=_compared(repo, base, head, base_args, repository.base_branch),
                       task=task["task"], severities=severities, earlier=earlier, goal=goal,
                       integration=integration or repository.base_branch, scope_path=scope,
                       governing=governing(coordinator.config), fit=fit,
                       owner_decisions=owner_decisions(coordinator, task["project"], in_file=in_file),
                       tests=_tests_note(task, head))
    else:
        base, diff = loop_git.review_diff(repo, repository.base_branch, head, int(cfg["max_diff_chars"]),
                                          **base_args)
        text = _render("review", repository=task["project"], branch=task["branch"], head_sha=head,
                       base_sha=base, task=task["task"], severities=severities, diff=diff, earlier=earlier,
                       goal=goal, integration=integration or repository.base_branch, scope_path=scope,
                       governing=governing(coordinator.config), fit=fit,
                       owner_decisions=owner_decisions(coordinator, task["project"], in_file=in_file),
                       tests=_tests_note(task, head))
    text += "\n" + cfg["prompts"]["steps_report"].strip()
    tool = coordinator.config.tools.get(task["tool"])
    job = {"id": "J1", "machine": "any", "agent": (tool.agent if tool and tool.agent else cfg["review_agent"]),
           "mode": cfg["review_mode"],
           "repository": task["project"], "instructions": text, "purpose": "review"}
    return _start_plan(coordinator, task["project"], text, job), {"head_sha": head, "base_sha": base}


TESTS_LINE = re.compile(r"^\s*TESTS:\s*(.+?)\s*$", re.MULTILINE)


def named_tests(message: str) -> list[dict[str, str]] | None:
    """The focused tests a fixer names on its TESTS lines ("TESTS: <CI job> <test files>", or
    "TESTS: none - <why>"); None when it names none at all."""
    lines = TESTS_LINE.findall(message or "")
    if not lines:
        return None
    jobs = settings().get("lane_test_jobs", [])
    named = []
    for line in lines:
        job, _, paths = line.partition(" ")
        job, paths = job.strip().rstrip(":"), " ".join(paths.split())
        if job in jobs and paths:
            named.append({"job": job, "paths": paths})
    return named


TEMP_TEST = re.compile(r"^```lane-test[ \t]+(\S+)[ \t]*\n(.*?)^```[ \t]*$", re.MULTILINE | re.DOTALL)


def temporary_tests(message: str) -> list[dict[str, str]]:
    """The temporary tests a fixer did not commit, each in a ```lane-test <path>``` block of its
    final message (owner, 6 Dec 2026: a fixer may add temporary tests as well as permanent ones).
    The path is relative to the repository; one leaving it is refused."""
    limit = int(settings().get("lane_temp_test_chars", 20000))
    tests = []
    for path, content in TEMP_TEST.findall(message or ""):
        if path.startswith("/") or ".." in path.split("/") or len(content) > limit:
            continue
        tests.append({"path": path, "content": content})
    return tests


TESTS_RUN_LINE = re.compile(r"^\s*TESTS-RUN:\s*(\S+)", re.MULTILINE)
WIDER_TESTS_LINE = re.compile(r"^\s*WIDER-TESTS:\s*(.+?)\s*$", re.MULTILINE)


def wider_tests(message: str) -> list[str]:
    """The wider run a fixer requests on its WIDER-TESTS line: ``["gate"]`` for the project's full
    gate, otherwise the CI jobs whose whole suites run; ``[]`` for none."""
    jobs = settings().get("lane_test_jobs", [])
    named = [word.strip(",;.") for line in WIDER_TESTS_LINE.findall(message or "") for word in line.split()]
    if "gate" in named:
        return ["gate"]
    return list(dict.fromkeys(word for word in named if word in jobs))


def fixer_tests(message: str) -> dict[str, Any]:
    """What the loop tests after a fix, before the review (owner, 14 Dec 2026: "fixers run the
    narrow scoped tests before pushing unless it is reasonable to expect the change can cause full
    service or other services to fail, in such case the full suite or even full gate is
    requested").  The narrow tests and temporary tests a fixer ran itself (``TESTS-RUN: passed``)
    are not run again; when it could not run them the loop runs them.  The wider run it requests
    always runs."""
    ran = (TESTS_RUN_LINE.search(message or "") or [None, ""])[1].lower().strip(".,;") == "passed"
    named = named_tests(message)
    return {"lane_tests": None if ran else named, "lane_temp_tests": [] if ran else temporary_tests(message),
            "lane_wider_tests": wider_tests(message), "fixer_ran_tests": bool(ran and named)}


def tests_due(task: dict[str, Any]) -> bool:
    """Tests run after the push and before the review (owner, 6 Dec 2026: a review of a change whose
    tests fail is wasted; a failure goes straight back to a fixer): the narrow tests the fixer
    could not run, and the wider run it requested."""
    context = task.get("context") or {}
    due = context.get("lane_tests") or context.get("lane_wider_tests")
    return bool(due) and bool(settings().get("lane_tests_agent"))


def start_tests(coordinator: "Coordinator", task: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """A plan running the named tests on the branch's pushed head, the fixer's temporary tests
    written into the worktree first (one ``FILE <path>`` ... ``END FILE <path>`` block each)."""
    cfg = settings()
    repo = loop_git.local_checkout(coordinator.config, task["project"])
    loop_git.fetch(repo)
    head = loop_git.remote_sha(repo, task["branch"])
    if head is None:
        raise ConfigError(f"branch {task['branch']} does not exist on origin")
    context = task["context"]
    wider = context.get("lane_wider_tests") or []
    # a whole suite holds the job's narrow tests, and the gate every job's
    spec = [] if "gate" in wider else [f"JOB {t['job']} {t['paths']}" for t in context.get("lane_tests") or []
                                       if t["job"] not in wider]
    spec += ["GATE"] if "gate" in wider else [f"SUITE {job}" for job in wider]
    for temp in context.get("lane_temp_tests") or []:
        spec += [f"FILE {temp['path']}", temp["content"].rstrip("\n"), f"END FILE {temp['path']}"]
    # a failure that fails the same way on the integration branch commit the lane was last brought
    # up to date with is older, not the lane's (deploy/oracle-vm1/lane-tests: OLDER lines)
    scenario = coordinator.config.scenarios.get(task.get("scenario") or "")
    integration = scenario.integration_branch if scenario else None
    code, base = loop_git._git(repo, "merge-base", head, f"refs/remotes/origin/{integration}") if integration else (1, "")
    base = base if code == 0 and len(base) == 40 else None
    if base:
        spec.append(f"BASE {base}")
    job = {"id": "J1", "machine": "any", "agent": cfg["lane_tests_agent"], "mode": cfg["fix_mode"],
           "branch": task["branch"], "branch_rule": "fixed", "repository": task["project"],
           "purpose": "test"}
    # the planner authorises a writing job only on a branch its plan text names; the job carries
    # the same text, so the worker does not add the plan a second time (each test would run twice)
    text = cfg["prompts"]["tests_plan"].format(branch=task["branch"], head_sha=head) + "\n" + "\n".join(spec)
    job["instructions"] = text
    return _start_plan(coordinator, task["project"], text, job), {"head_sha": head, "tests_base": base}


TESTS_VERDICT = re.compile(r"^LANE-TESTS:\s*(passed|failed)\b", re.IGNORECASE | re.MULTILINE)
OLDER_FAILURE = re.compile(r"^OLDER: (.+)$", re.MULTILINE)


def collect_tests(coordinator: "Coordinator", plan_id: str, task: dict[str, Any]
                  ) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """("passed" | "not run" | "failed", evidence, facts).  A failure is the round's report: one
    HIGH finding with the log, registered like a review finding, so the branch goes to a fixer
    without a GPT review."""
    plan = coordinator.plan(plan_id)
    job = plan.jobs[0] if plan and plan.jobs else None
    result = (coordinator.job_result(job) if job else None) or {}
    message = str(result.get("agent_message") or "")
    head = (task.get("context") or {}).get("head_sha")
    evidence: dict[str, Any] = {"plan_id": plan_id, "tests_sha": head}
    verdict = TESTS_VERDICT.search(message)
    if not job or job.state != "DONE" or not verdict:
        # the run itself did not work (no machine, the queue): the review goes ahead and the
        # merge gate still runs the tests
        return "not run", {**evidence, "lane_tests_error": str(result.get("error") or message[-300:])}, {}
    older = OLDER_FAILURE.findall(message)
    if older:
        # failures the base has too: the review is told, and judges whether the lane was to fix them
        evidence.update({"older_failures": older, "tests_base": (task.get("context") or {}).get("tests_base")})
    if verdict.group(1).lower() == "passed":
        return "passed", evidence, {}
    saved = coordinator.plan_dir(plan_id) / "reviews" / "J1" / "lane-tests.md"
    found, facts = tests_failure(coordinator, task, message, head, saved, "lane_tests_finding", plan_id=plan_id)
    evidence.update({**found, "lane_tests": "failed"})
    return "failed", evidence, facts


def tests_failure(coordinator: "Coordinator", task: dict[str, Any], message: str, head: str | None,
                  saved: Path, template: str, plan_id: str | None = None, **fields: str
                  ) -> tuple[dict[str, Any], dict[str, Any]]:
    """A failed lane-tests run as the branch's report: one HIGH finding (prompts ``template``) with
    the run's output, saved at ``saved`` and registered in the issue tracker.  (evidence, facts):
    the facts give the fixer the report."""
    failing = re.search(r"^FAILING:\s*(\S+)", message, re.MULTILINE)
    report = _render(template, number=1, location=failing.group(1) if failing else "tests",
                     sha=(head or "")[:12], log="\n  ".join(message.strip().splitlines()), **fields)
    report = (report.strip() + "\n\nREVIEW_SEVERITIES: CRITICAL=0 HIGH=1 MEDIUM=0 LOW=0\n"
              f"REVIEW_SHA: {head or ''}\n")
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_text(report, encoding="utf-8")
    counts, _ = read_verdict(report, head)
    evidence: dict[str, Any] = {"report": str(saved), "counts": counts}
    facts: dict[str, Any] = {"report_path": str(saved), "counts": counts}
    records, problem = issue_hub.register_report(coordinator, task["project"], task["branch"], str(saved),
                                                 plan_id=plan_id, head_sha=head)
    facts["hub_records"] = records
    evidence.update({"hub_records": records} if records else {})
    evidence.update({"hub_error": problem} if problem else {})
    return evidence, facts


def merge_suites(paths: Iterable[str]) -> list[str]:
    """The CI jobs whose whole suites a merge changing ``paths`` runs (merge_suite_paths), in the
    table's order."""
    table: dict[str, str] = settings().get("merge_suite_paths") or {}
    changed = list(paths)
    return list(dict.fromkeys(job for prefix, job in table.items()
                              if any(path.startswith(prefix) for path in changed)))


def _tests_note(task: dict[str, Any], head: str) -> str:
    """What the review is told about the tests of this commit: the fixer ran its narrow tests
    before pushing it, and the loop's run after the push passed or could not run; nothing when no
    tests are known for it."""
    context = task.get("context") or {}
    result = context.get("lane_tests_result") or {}
    texts = settings()["prompts"]
    by_fixer = context.get("fixer_ran_tests") and context.get("head_sha") == head
    notes = [texts["tests_by_fixer"]] if by_fixer else []
    if result.get("sha") == head:
        notes.append({"passed": texts["tests_passed"], "not run": texts["tests_not_run"]}.get(result.get("verdict"), ""))
        if result.get("verdict") == "passed" and result.get("older"):
            notes.append(texts["tests_older"].format(base=result.get("base") or "the integration branch",
                                                     tests="\n".join(f"- {t}" for t in result["older"])))
    return "  ".join(note for note in notes if note)


def _goal(coordinator: "Coordinator", task: dict[str, Any]) -> str:
    """The branch's goal for a prompt: the change it was queued with, or the prompts' goal_unknown."""
    if (task.get("context") or {}).get("full_review"):
        texts = settings()["prompts"]
        focus = " ".join(str(task["context"].get("review_goal") or "").split())
        return texts["full_review_goal"].strip() + ("\n" + texts["full_review_focus"].format(focus=focus) if focus else "")
    with coordinator._lock:
        recorded = task_ledger.goal(coordinator.db, task["project"], task["branch"])
        merged = [(b, task_ledger.goal(coordinator.db, task["project"], b))
                  for b in (task.get("context") or {}).get("batch_branches") or [] if b != task["branch"]]
    if not recorded and merged:
        # the integration branch's goal: the goals of the lanes merged into it since it was trusted
        texts = settings()["prompts"]
        return texts["integration_goal"].strip() + "\n" + "\n".join(
            texts["integration_goal_line"].format(branch=b, goal=" ".join((g or texts["goal_unknown"]).split())[:600])
            for b, g in merged)
    return recorded or settings()["prompts"]["goal_unknown"].strip()


# the reviewer's own step lines ("STEP resolve commit: done - ...") are not findings to check again
STEP_REPORT_LINE = re.compile(r"^\s*STEP [^:\n]+:.*$\n?", re.MULTILINE)


def _earlier_review(context: dict[str, Any], cfg: dict[str, Any]) -> str:
    """After a fix round a branch is reviewed from the commit reviewed before (``review_base``),
    so the reviewer gets that review's report to check its findings are gone."""
    path = context.get("previous_report")
    if not path or not Path(path).is_file():
        return ""
    report = STEP_REPORT_LINE.sub("", Path(path).read_text(encoding="utf-8", errors="replace"))
    report = re.sub(r"\n{3,}", "\n\n", report).strip()[:int(cfg["earlier_report_chars"])]
    kept = context.get("out_of_scope") or {}
    findings = "\n".join(f"- {key}: {note}" for key, note in sorted(kept.items()))
    out_of_scope = _render("earlier_out_of_scope", findings=findings) if kept else ""
    return _render("earlier_review", previous_sha=context.get("review_base") or "", report=report,
                   out_of_scope=out_of_scope)


def _integration_tip(coordinator: "Coordinator", project: str, branch: str) -> str:
    repo = loop_git.local_checkout(coordinator.config, project)
    loop_git.fetch(repo)
    tip = loop_git.remote_sha(repo, branch)
    if not tip:
        raise ConfigError(f"Cannot start the fix because origin/{branch} has no integration commit")
    return tip


def start_fix(coordinator: "Coordinator", task: dict[str, Any], bot: str) -> tuple[str, dict[str, Any]]:
    required = None
    cfg = settings()
    operator = coordinator.config.operators[bot]
    scenario = coordinator.config.scenarios[task["scenario"]]
    policy = scenario.policy
    blocking = "/".join(policy.blocking_severities) if policy and policy.blocking_severities else "reported"
    rules = project_rules(coordinator.config, task["project"], "None beyond the repository's own instructions.")
    if task["context"].get("change_request"):
        # the owner's change on a new branch: no findings, only the change
        request = task["context"]["change_request"]
        text = _render("change_request", bot=operator.display_name, branch=task["branch"],
                       repository=task["project"], source=request.get("source", ""),
                       change=request.get("change", ""), project_rules=rules,
                       governing=governing(coordinator.config))
    elif task["context"].get("owner_change"):
        # a converged branch sent back by the owner: only the owner's change, not its findings
        text = _render("fix_owner_change", bot=operator.display_name, branch=task["branch"],
                       repository=task["project"], target=scenario.integration_branch or "",
                       change=task["context"]["owner_change"], project_rules=rules,
                       governing=governing(coordinator.config))
    else:
        review = current_review(coordinator, task)
        report = (Path(review["report_path"]).read_text(encoding="utf-8", errors="replace") if review
                  else settings()["prompts"]["fix_no_report"].strip())
        handout = task["context"].get("handout")
        # a lane first takes in the integration branch's latest work (owner, 15 Dec 2026, option A)
        integration = scenario.integration_branch
        update = ""
        if integration and task["branch"] != integration:
            required = _integration_tip(coordinator, task["project"], integration)
            update = "\n   " + _render("fix_update", integration=integration, integration_sha=required)
        text = _render("fix", bot=operator.display_name, branch=task["branch"], repository=task["project"],
                       update=update,
                       task=task["task"], blocking=blocking, report=report, goal=_goal(coordinator, task),
                       project_rules=rules, hub_records=_records_note(coordinator, task),
                       handout=_render("fix_handout", handout=handout) if handout else "",
                       governing=governing(coordinator.config),
                       owner_decisions=owner_decisions(coordinator, task["project"], in_file=True))
    text += "\n" + _render("decisions_file_commit", path=decisions_path())
    if task["context"].get("yield_history"):
        # a lane that went to the end of the queue for looping: what worked, was tried and failed
        text += "\n" + _render("fix_yield_history", history=task["context"]["yield_history"])
    if task["context"].get("chief_note"):
        # the Chief of Staff's note on which findings matter and why (owner, 21 Nov 2026, Q3)
        text += "\n" + _render("fix_chief_note", note=task["context"]["chief_note"])
    # an owner's answer to a parked question of this branch reaches its next fix (loop_parking)
    answered = task["context"].get("fixer_answer") or loop_parking.take_answer(coordinator, task)
    if answered:
        # the previous attempt's question and the answer it was given (Chief of Staff or owner)
        by = answered.get("by", "chief")
        by = coordinator.config.chief.display_name if by == "chief" else by
        text += "\n" + _render("fix_answer", question=answered.get("question", ""),
                               answer=answered.get("answer", ""), by=by)
    text += "\n" + cfg["prompts"]["tests_rule"].strip()
    text += "\n" + cfg["prompts"]["self_review"].strip()
    text += "\n" + cfg["prompts"]["steps_report"].strip()
    job = {"id": "J1", "operator": bot, "mode": cfg["fix_mode"], "branch": task["branch"],
           "branch_rule": "fixed", "repository": task["project"], "instructions": text, "purpose": "fix",
           # the Bot's first harness that no provider limit holds on its machine
           "agent": harness_limits.bot_harness(coordinator.config, operator)}
    # held across both steps, so the job cannot be dispatched before its resume file exists
    with coordinator._lock:
        plan_id = _start_plan(coordinator, task["project"], text, job)
        _hand_on(coordinator, plan_id, task["context"].get("resume_from"), cfg,
                 machine=operator.machine, agent=job["agent"])
        seed_decisions(coordinator, plan_id, task["project"])
    return plan_id, {"required_integration_sha": required}


def _records_note(coordinator: "Coordinator", task: dict[str, Any]) -> str:
    """What the fixer is told about the tracker records of the report's findings."""
    if not coordinator.config.repository(task["project"]).issue_hub_project:
        return ""
    cfg = settings()["issue_hub"]
    records = task["context"].get("hub_records") or {}
    status_rule = cfg["fix_status_rule"].strip().format(pending=cfg["pending_status"],
                                                        deferred_tag=cfg["deferred_check_tag"])
    if not records:
        note = cfg["fix_no_records"].strip().format(status_rule=status_rule)
    else:
        lines = "\n".join(f"- {number}: {issue}" for number, issue in sorted(records.items(), key=lambda r: int(r[0][1:])))
        note = cfg["fix_records"].strip().format(records=lines, status_rule=status_rule)
    report_path = task["context"].get("report_path")
    report = Path(report_path).read_text(encoding="utf-8", errors="replace") if report_path and Path(report_path).is_file() else ""
    carried = [r for r in carried_records(coordinator, task) or [] if r["issue_id"] not in set(records.values())]
    if carried:
        # the integration branch: every carried record is this fix's work
        note += "\n\n" + cfg["fix_carried"].strip().format(records=_listed(carried))
    nearby = issue_hub.open_records(coordinator, task["project"], task["branch"], report,
                                    skip=set(records.values()) | {r["issue_id"] for r in carried})
    if nearby:
        note += "\n\n" + cfg["fix_nearby"].strip().format(records=_listed(nearby))
    return note


def _listed(records: list[dict[str, Any]]) -> str:
    return "\n".join(f"- {r['issue_id']} [{r['severity']}] {r['refs'] or '-'}: {r['title']}"
                     + ("" if r.get("own") else f" (from {r['branch']})") for r in records)


def carried_records(coordinator: "Coordinator", task: dict[str, Any]) -> list[dict[str, Any]] | None:
    """The open tracker records the integration branch carries: its own (earlier and new) and those
    of every lane merged into it, of every severity, less those parked for the owner's answer
    (loop_parking).  Owner, 5 Dec 2026: only a review's CRITICAL and HIGH block the merges; every
    other finding is addressed by the next integration fixes and checked by the next reviews, so
    it is carried until it is closed, not only by the run that merged its lane.
    [] for any other branch; None when the tracker cannot be read."""
    scenario = coordinator.config.scenarios.get(task.get("scenario") or "")
    if scenario is None or not scenario.integration_branch or task["branch"] != scenario.integration_branch:
        return []
    merged = list(dict.fromkeys([*scenario_runs.merged_lanes(coordinator, scenario.name, task["project"],
                                                             task["branch"]),
                                 *(task["context"].get("batch_branches") or [])]))
    from . import batch_branch   # batch_branch imports this module
    if batch_branch.enabled(scenario) and not batch_branch.lanes(coordinator, scenario, task["project"]):
        # the landed batch branch's own open findings (11 Dec 2026: Bug-17368 and Bug-17369 of the
        # batch's fix rounds stayed open with no fixer after it landed); a batch still waiting to
        # land fixes its own records
        merged.append(batch_branch.name(scenario))
    found = issue_hub.carried(coordinator, task["project"], integration=task["branch"],
                              merged=merged, severities=ALL_SEVERITIES)
    if not found:
        return found
    from . import change_requests   # change_requests imports this module
    skip = (loop_parking.parked_ids(coordinator, scenario.name, task["project"])
            | change_requests.laned_records(coordinator, task["project"], scenario.name))
    return [r for r in found if r["issue_id"] not in skip]


def saved_work(coordinator: "Coordinator", plan_id: str, job: Any, result: dict[str, Any] | None) -> dict[str, Any] | None:
    """The unfinished work ``job`` saved (wip_carry), as handed to a later attempt, or None."""
    wip = (result or {}).get("wip") or {}
    saved = coordinator.plan_dir(plan_id) / job.short_id / str(wip.get("patch") or "-")
    # the agent's kept conversation, continued by the next attempt on the same machine and harness
    session = (result or {}).get("session") or None
    if not saved.is_file() and not session:
        return None
    return {"plan_id": plan_id, "patch": str(saved) if saved.is_file() else None, "base_sha": wip.get("base_sha"),
            "files": wip.get("files") or [], "session": session, "machine": job.machine, "agent": job.agent}


def _hand_on(coordinator: "Coordinator", plan_id: str, saved: dict[str, Any] | None, cfg: dict[str, Any],
             notes: str = "fix_resume", *, machine: str = "", agent: str = "") -> None:
    """Give the new job the unfinished work an earlier attempt saved (see wip_carry); ``notes``
    names the prompts that tell the job about it (``<notes>_applied``, ``<notes>_unapplied``).
    The earlier conversation goes with it when the new job runs on the same machine and harness
    (owner, 6 Dec 2026: "reuse the agent context and worktrees")."""
    if not saved:
        return
    patch = Path(str(saved.get("patch") or ""))
    resume: dict[str, Any] = {"from_plan": saved.get("plan_id"), "base_sha": saved.get("base_sha"),
                              "files": list(saved.get("files") or [])}
    if saved.get("patch") and patch.is_file():
        resume.update(patch_b64=base64.b64encode(patch.read_bytes()).decode("ascii"),
                      note_applied=cfg["prompts"][f"{notes}_applied"].strip(),
                      note_conflicts=cfg["prompts"].get(f"{notes}_conflicts", "").strip(),
                      note_unapplied=cfg["prompts"][f"{notes}_unapplied"].strip())
    if saved.get("session") and machine and saved.get("machine") == machine and saved.get("agent") == agent:
        resume.update(session=saved["session"], note_session=cfg["prompts"]["session_resume"].strip())
    if "patch_b64" not in resume and "session" not in resume:
        return
    folder = coordinator.plan_dir(plan_id) / "J1"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "resume.json").write_text(json.dumps(resume), encoding="utf-8")


OUT_OF_SCOPE_LINE = re.compile(r"^\s*OUT_OF_SCOPE:\s*(\S+)\s+(.*?)\s*$", re.MULTILINE)
HANDOUT = re.compile(r"^\s*HANDOUT:\s*$(.*)", re.MULTILINE | re.DOTALL)
STEP_LINE = re.compile(r"^\s*STEP\s+(.+?):\s*(done|failed|skipped)\b\s*(?:-\s*)?(.*)$", re.IGNORECASE | re.MULTILINE)


def reported_steps(coordinator: "Coordinator", plan_id: str) -> list[dict[str, str]]:
    """The steps an agent listed in its final message (STEP <step>: <state> - <note>)."""
    plan = coordinator.plan(plan_id)
    steps = []
    for job in (plan.jobs if plan else []):
        message = str((coordinator.job_result(job) or {}).get("agent_message") or "")
        steps += [{"step": m.group(1).strip()[:120], "state": m.group(2).lower(), "note": m.group(3).strip()[:300]}
                  for m in STEP_LINE.finditer(message)]
    return steps


def _report_text(context: dict[str, Any]) -> str:
    path = context.get("report_path")
    if not path or not Path(path).is_file():
        raise ConfigError("this step needs a saved review report, and the run has none")
    return Path(path).read_text(encoding="utf-8", errors="replace")


def _compared(repo: str, base: str, head: str, base_args: dict[str, Any], base_branch: str) -> str:
    """Say truly what the review is measured from (owner, 30 Oct: a re-review of integration-work
    called its previous reviewed commit "its fork point on main")."""
    if base == base_args.get("since"):
        return _render("compared_previous", base_sha=base)
    also = base_args.get("also")
    ref = loop_git.remote_sha(repo, also) if also else None
    fork_branch = also if ref and loop_git._must(repo, "merge-base", ref, head) == base else base_branch
    return _render("compared_fork", base_sha=base, branch=fork_branch)


def collect_review(coordinator: "Coordinator", plan_id: str, head_sha: str | None = None,
                   task: dict[str, Any] | None = None) -> tuple[bool, dict[str, Any], dict[str, Any]]:
    """(succeeded, evidence, context facts) for a finished review plan.

    A readable report's findings are registered in the project's issue tracker at once
    (``task`` names the project and branch); a tracker that cannot be reached does not stop
    the review, and ``tessallite-bot hub-sync`` registers the findings later.
    """
    plan = coordinator.plan(plan_id)
    job = plan.jobs[0] if plan and plan.jobs else None
    result = coordinator.job_result(job) if job else None
    evidence: dict[str, Any] = {"plan_id": plan_id, "plan_state": plan.state if plan else "missing"}
    if not job or job.state != "DONE" or not result:
        evidence["error"] = (result or {}).get("error") or "the review job did not finish"
        provider_error = transient_error(result or {})
        if provider_error:
            evidence["transient"] = provider_error   # a rate limit, not the review's fault
            evidence["retry_at"] = _iso(retry_at(provider_error))
        elif machine_error(evidence["error"]):
            evidence.update(transient=machine_error(evidence["error"]), machine_fault=True)
        return False, evidence, {}
    artifact = result.get("output_artifact")
    saved = coordinator.plan_dir(plan_id) / "reviews" / job.short_id / Path(artifact or "-").name
    if not artifact or not saved.is_file() or not saved.read_text(encoding="utf-8", errors="replace").strip():
        evidence["error"] = "the review produced no report; an empty review is not an approval"
        return False, evidence, {}
    counts, problem = read_verdict(saved.read_text(encoding="utf-8", errors="replace"), head_sha)
    if counts is None:
        evidence.update({"report": str(saved), "error": f"the review report is not readable: {problem}"})
        return False, evidence, {}
    evidence.update({"report": str(saved), "counts": counts, "machine": job.machine})
    facts: dict[str, Any] = {"report_path": str(saved), "counts": counts}
    if task is not None:
        records, problem = issue_hub.register_report(coordinator, task["project"], task["branch"], str(saved),
                                                     plan_id=plan_id, head_sha=head_sha)
        facts["hub_records"] = records
        evidence.update({"hub_records": records} if records else {})
        evidence.update({"hub_error": problem} if problem else {})
    return True, evidence, facts


def collect_fix(coordinator: "Coordinator", plan_id: str, task: dict[str, Any]) -> tuple[bool, dict[str, Any], dict[str, Any]]:
    plan = coordinator.plan(plan_id)
    job = plan.jobs[0] if plan and plan.jobs else None
    result = coordinator.job_result(job) if job else None
    evidence: dict[str, Any] = {"plan_id": plan_id, "plan_state": plan.state if plan else "missing",
                                "bot": job.operator if job else None}
    if job and plan.state != "DONE" and _pushed_before_time_ran_out(coordinator, task, result or {}):
        # it pushed its fix and was still checking when its time ran out: the fix goes to review
        evidence["note"] = "the fixer pushed its fix, then ran out of time while still checking"
        if (result or {}).get("wip"):
            evidence["unpushed_after_push"] = (result or {}).get("wip", {}).get("files") or []
    elif not job or plan.state != "DONE":
        evidence["error"] = (result or {}).get("error") or "the fixer job did not finish"
        provider_error = transient_error(result or {})
        if provider_error:
            evidence["transient"] = provider_error
            evidence["retry_at"] = _iso(retry_at(provider_error))
            if job:
                # that harness is not used on that machine until the limit ends
                harness_limits.note(coordinator.config, job.machine, job.agent, provider_error,
                                    retry_at(provider_error))
                evidence["harness"] = job.agent
        elif machine_error(evidence["error"]):
            evidence.update(transient=machine_error(evidence["error"]), machine_fault=True)
        if (result or {}).get("error") == "agent timed out":
            evidence["timed_out"] = True   # a normal attempt, but its work is carried on
        if job and (saved := saved_work(coordinator, plan_id, job, result)):
            evidence["wip"] = saved
        return False, evidence, {}
    repo = loop_git.local_checkout(coordinator.config, task["project"])
    loop_git.fetch(repo)
    pushed = loop_git.remote_sha(repo, task["branch"])
    reviewed = task["context"].get("head_sha")
    if not pushed or pushed == reviewed:
        evidence["error"] = "the fixer finished without pushing a new commit to the branch"
        # it finished but held its fix: its final message goes to the Chief of Staff as a question
        evidence["question"] = (result or {}).get("agent_message") and _question(result)
        if saved := saved_work(coordinator, plan_id, job, result):
            evidence["wip"] = saved
        return False, evidence, {}
    if reviewed and not loop_git.is_ancestor(repo, reviewed, pushed):
        evidence["error"] = ("the branch was rewritten (the reviewed commit is no longer in its history); "
                             "a fix must build on the reviewed commit, never force-push")
        return False, evidence, {}
    if result.get("end_sha") and result["end_sha"] != pushed:
        evidence["error"] = ("the branch tip is not the commit the fixer finished on; "
                             "someone else may have pushed during the fix")
        return False, evidence, {}
    evidence.update({"previous_sha": reviewed, "pushed_sha": pushed})
    required = task["context"].get("required_integration_sha")
    if required:
        evidence["required_integration_sha"] = required
        if not loop_git.is_ancestor(repo, required, pushed):
            if result.get("error") == "agent timed out":
                evidence["timed_out"] = True
                if saved := saved_work(coordinator, plan_id, job, result):
                    evidence["wip"] = saved
            evidence["error"] = (f"Fix {pushed} omits required integration commit {required}. "
                                 "Keep the pushed work and merge integration before review.")
            return False, evidence, {}
    # the earlier review described the old SHA; the next review must start fresh
    # one more cycle in the loop (it sets the branch's priority); the question and answer are spent
    facts = {"head_sha": pushed, "report_path": None, "counts": None, "resume_from": None,
             "fixer_question": None, "fixer_answer": None, "owner_change": None,
             "cycles": int(task["context"].get("cycles", 0)) + 1}
    facts.update(_handed_on(task["context"], str(result.get("agent_message") or "")))
    facts.update(fixer_tests(str(result.get("agent_message") or "")))
    # a Redshift check on its DEFERRED-CHECKS line waits for the owner's confirmation (28 Nov 2026)
    deferred_checks.raise_cards(coordinator, task["project"], task["branch"], str(result.get("agent_message") or ""))
    if reviewed:
        # the next review covers the whole change again (owner, 21 Nov 2026), with the report it
        # answers as the findings to check (an owner's change answers no report)
        facts.update(review_base=reviewed, previous_report=None if task["context"].get("owner_change")
                     else task["context"].get("report_path"))
    return True, evidence, facts


def _handed_on(context: dict[str, Any], message: str) -> dict[str, Any]:
    """What a fix round passes on: the product findings it left in the tracker as outside the
    branch (the next review does not count them against it) and its handout for the next fixer
    (owner, 29 Oct: share the handout, not the context)."""
    facts: dict[str, Any] = {}
    kept = dict(context.get("out_of_scope") or {})
    for match in OUT_OF_SCOPE_LINE.finditer(message):
        if match.group(1).strip().rstrip(":.,").lower() in ("none", "-", "n/a"):
            continue   # "OUT_OF_SCOPE: none ..." names no finding (6 Dec 2026: it reached a review as "- none: new.")
        kept[match.group(1).strip()[:40]] = match.group(2).strip()[:400]
    if kept:
        facts["out_of_scope"] = kept
    handout = HANDOUT.search(message)
    if handout and handout.group(1).strip():
        facts["handout"] = handout.group(1).strip()[:int(settings().get("handout_chars", 3000))]
    return facts


def _pushed_before_time_ran_out(coordinator: "Coordinator", task: dict[str, Any], result: dict[str, Any]) -> bool:
    """A fixer that timed out after its own commit became the branch's new tip."""
    end, reviewed = result.get("end_sha"), task["context"].get("head_sha")
    if result.get("error") != "agent timed out" or not end or end == reviewed:
        return False
    repo = loop_git.local_checkout(coordinator.config, task["project"])
    loop_git.fetch(repo)
    return loop_git.remote_sha(repo, task["branch"]) == end and (
        not reviewed or loop_git.is_ancestor(repo, reviewed, end))


def _question(result: dict[str, Any]) -> str:
    limit = int(settings().get("fixer_question_chars", 4000))
    return qa_ledger.keep_end(str(result.get("agent_message") or "").strip(), limit)


def machine_error(error: Any) -> str:
    """The job's error when the job never reached its machine (data/loop_prompts.toml machine_errors), or ''."""
    text = str(error or "").strip()
    patterns = [re.compile(p, re.IGNORECASE) for p in settings().get("machine_errors", [])]
    return text[:300] if text and any(p.search(text) for p in patterns) else ""


class ProviderError(ConfigError):
    """The Chief of Staff's model refused for a provider reason (a usage or rate limit)."""

    def __init__(self, line: str) -> None:
        self.line = line
        super().__init__(f"the Chief of Staff's model is unavailable: {line}")


RETRY_AT = re.compile(r"try again (?:at|after) (.+?)(?:\.\s*$|$)", re.IGNORECASE)


# agy's wording only: the same function reads the GPT review's messages, which must not change
RESETS_IN = re.compile(r"\b(?:quota|third-party usage limit)\b.*\bresets in "
                       r"(?=\d)(?:(\d+)d\s*)?(?:(\d+)h\s*)?(?:(\d+)m\s*)?(?:(\d+)(?:\.\d+)?s)?", re.IGNORECASE)


# Claude Code's wording: "You've hit your session limit · resets 12:50am (UTC)"
RESETS_AT = re.compile(r"\bresets (\d{1,2})(?::(\d{2}))?\s*(am|pm)\s*\(([^)]+)\)", re.IGNORECASE)


def _resets_at(line: str) -> datetime | None:
    """The next moment at the clock time a limit message names, in the zone it names."""
    found = RESETS_AT.search(line or "")
    if not found:
        return None
    hour, minute, half, zone_name = int(found.group(1)) % 12, int(found.group(2) or 0), found.group(3), found.group(4)
    try:
        from zoneinfo import ZoneInfo
        zone = timezone.utc if zone_name.strip().upper() == "UTC" else ZoneInfo(zone_name.strip())
    except (KeyError, ValueError, ImportError):
        return None
    now = datetime.now(zone)
    moment = now.replace(hour=hour + (12 if half.lower() == "pm" else 0), minute=minute, second=0, microsecond=0)
    return (moment if moment > now else moment + timedelta(days=1)).astimezone(timezone.utc)


def retry_at(line: str) -> datetime | None:
    """When a provider's limit message says to try again ("... try again at Nov 2nd, 2026 6:04 AM.",
    or in a duration: "... Resets in 4h32m10s.")."""
    clock = _resets_at(line)
    if clock:
        return clock
    wait = RESETS_IN.search(line or "")
    if wait and any(wait.groups()):
        days, hours, minutes, seconds = (int(n or 0) for n in wait.groups())
        return datetime.now(timezone.utc) + timedelta(days=days, hours=hours, minutes=minutes, seconds=seconds)
    found = RETRY_AT.search(line or "")
    if not found:
        return None
    text = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", found.group(1).strip().rstrip("."))
    for fmt in settings().get("retry_at_formats", []):
        try:
            moment = datetime.strptime(text, fmt)
        except ValueError:
            continue
        # the provider names its own local time; read it as this machine's local time
        return moment.astimezone() if moment.tzinfo is None else moment
    return None


def _iso(moment: datetime | None) -> str | None:
    return moment.isoformat() if moment else None


def _provider_line(text: str) -> str:
    """A provider-error line among the last lines of an agent's output, or ''."""
    return transient_error({"commands": [{"argv": ["<agent>"], "output": text}]})


def transient_error(result: dict[str, Any]) -> str:
    """The agent's provider-error line (capacity, rate or usage limit), or ''.

    Only the last lines of the agent's own output are read, so a test log that happens to
    mention a status code earlier is not mistaken for one.  A crash trace the tool prints
    while closing (Python's "Exception ignored in ..." and "Traceback" blocks) is not the
    agent's output: the lines above it are read too, so it cannot push the real error out of
    view (its own last lines are still read, in case the error is the trace's own message).
    """
    cfg = settings()
    # a harness missing on the Bot's machine is that machine's fact, not the step's fault: it is
    # held like a limit, so the next allowed harness takes the step (6 Dec 2026: five runs were
    # blocked "after 3 attempts" when Hagras, which has no agy, fell back to it)
    error = str(result.get("error") or "")
    if any(re.search(p, error, re.IGNORECASE) for p in cfg.get("missing_agent_errors", [])):
        return error[:300]
    patterns = [re.compile(p, re.IGNORECASE) for p in cfg.get("transient_agent_errors", [])]
    outputs = [c.get("output") or "" for c in result.get("commands") or [] if (c.get("argv") or [""])[0] == "<agent>"]
    if not outputs or not patterns:
        return ""
    text = outputs[-1]
    if result.get("agent_exit_code") not in (None, 0) and result.get("agent_message"):
        # Claude Code prints its limit refusal as its final message, with no command output
        # (5 Dec 2026: eleven lanes and integration-work stopped "after 3 attempts" on it)
        text += "\n" + str(result["agent_message"])
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    starts = tuple(cfg.get("teardown_trace_starts", []))
    cut = next((i for i, line in enumerate(lines) if starts and line.startswith(starts)), len(lines))
    count = int(cfg.get("transient_scan_lines", 12))
    for line in reversed(lines[:cut][-count:] + lines[-count:]):
        if any(p.search(line) for p in patterns):
            return line[:300]
    return ""


# -- decision (run in the driver's worker threads) ------------------------------

def current_review(coordinator: "Coordinator", task: dict[str, Any]) -> dict[str, Any] | None:
    """The branch's latest review task while it still stands: no fix task has pushed to the
    branch since, in this run or an earlier run of the routine.  None when the routine has no
    review or a fix came after it.  {"report_path", "counts", "head_sha"} or None."""
    context = task["context"]
    if context.get("report_path") and Path(context["report_path"]).is_file():
        return {k: context.get(k) for k in ("report_path", "counts", "head_sha")}
    tools = coordinator.config.tools

    def adapter(tool: str) -> str:
        return tools[tool].adapter if tool in tools else ""

    with coordinator._lock:
        rows = coordinator.db.execute(
            "SELECT h.tool, h.outcome, h.evidence_json, r.context_json FROM scenario_history h "
            "JOIN scenario_runs r ON r.id = h.run_id WHERE r.scenario = ? AND r.project = ? AND r.subject = ? "
            "ORDER BY h.id DESC", (task["scenario"], task["project"], task["branch"])).fetchall()
    for tool, outcome, evidence_json, run_context in rows:
        if adapter(tool) == "fixer_bot" and outcome == "pushed":
            return None   # a fix landed after every earlier review: none of them stands
        if adapter(tool) == "gpt_bridge" and outcome == "reported":
            evidence = json.loads(evidence_json or "{}")
            report = evidence.get("report")
            if report and Path(report).is_file():
                return {"report_path": report, "counts": evidence.get("counts"),
                        "head_sha": json.loads(run_context or "{}").get("head_sha")}
            return None
    return None


def _review_sha(report: str | None) -> str | None:
    """The commit a review report says it reviewed (its REVIEW_SHA line)."""
    try:
        text = Path(report).read_text(encoding="utf-8", errors="replace") if report else ""
    except OSError:
        return None
    match = re.search(r"^REVIEW_SHA:\s*([0-9a-f]{7,40})", text, re.M)
    return match.group(1) if match else None


def _grown(coordinator: "Coordinator", task: dict[str, Any], since: str | None, report: str | None) -> int:
    """Lines the fixes added from the review ``since`` to the review ``report`` (0 when unknown)."""
    older, newer = _review_sha(since), _review_sha(report)
    if not older or not newer or older == newer:
        return 0
    try:
        return loop_git.added_lines(loop_git.local_checkout(coordinator.config, task["project"]), older, newer)
    except ConfigError:
        return 0


def _approved_without_blocking(policy: ScenarioPolicy | None, outcomes: list[str], review: dict[str, Any] | None,
                               report: str) -> tuple[str, dict[str, Any]] | None:
    """A standing review with no blocking finding approves the step without the Chief of Staff
    (owner, 7 Dec 2026: a converged lane merges with its MEDIUM and LOW findings; waiting for a
    clean review wastes rounds).  The minor findings stay registered in the issue tracker, and
    the integration branch's next fix round carries them.  None when no review stands, a finding
    blocks, or the rules leave no single approving outcome."""
    if policy is None or review is None:
        return None
    # only a complete review approves on its own: totals stated once and the reviewed commit
    # named; a review that stopped early, or a BLOCKED answer, goes to the Chief of Staff
    verdict, _ = read_verdict(report, review.get("head_sha"))
    if verdict is None:
        return None
    stated = review.get("counts") or {}
    measured = severity_counts(report)
    counts = {s: max(verdict[s], measured[s], int(stated.get(s, 0) or 0)) for s in ALL_SEVERITIES}
    outcome = policy_outcome(policy, outcomes, counts)
    if outcome is None or outcome == policy.fallback_outcome:
        return None
    minor = sum(counts.get(s, 0) for s in policy.minor_severities)
    reason = settings()["prompts"]["approved_without_blocking_reason"].format(outcome=outcome, minor=minor)
    return outcome, {"decision": outcome, "final": outcome, "reason": reason, "counts": counts,
                     "overridden": None, "record": None, "report": review["report_path"], "note": None,
                     "set_aside": None, "owner_card": None, "decided_by": "policy",
                     "patch": {"chief_note": None}}


def decide(coordinator: "Coordinator", task: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """One Chief of Staff decision with its case file (owner, 21 Nov 2026, Q3/Q4): an outcome,
    and optionally a note to the fixer, findings set aside, or a card for the owner
    (chief_outcomes.py).  ``evidence["patch"]`` is the run context the decision leaves."""
    from . import chief_case, chief_outcomes, loop_history   # they import this module

    config = coordinator.config
    scenario = config.scenarios[task["scenario"]]
    # a routine need not review: without a standing review the Chief of Staff decides by the
    # step's task, and the rules bind the findings of a review only when one stands
    review = current_review(coordinator, task)
    outcomes = list(task["outcomes"])
    report = (Path(review["report_path"]).read_text(encoding="utf-8", errors="replace") if review
              else settings()["prompts"]["decision_no_report"].strip())
    integration = bool(scenario.integration_branch and task["branch"] == scenario.integration_branch)
    approved = _approved_without_blocking(scenario.policy, outcomes, review, report)
    if approved:
        if review["report_path"] != task["context"].get("report_path"):
            approved[1]["carried"] = review   # an earlier run's review stands for this run
        return approved
    case, again = chief_case.case_file(coordinator, task)
    can_pause = chief_outcomes.pausing(task["outcomes"]) is not None
    report_path = review["report_path"] if review else None
    stuck = chief_outcomes.stuck(again, lambda f: _grown(coordinator, task, f.get("since"), report_path))
    if stuck and can_pause and ((task["context"].get("owner_answer") or {}).get("report") != report_path):
        case += "\n\n" + chief_outcomes.must_ask(stuck)
    prompt = _render(
        "decision", scenario=scenario.name, repository=task["project"], branch=task["branch"],
        integration_note=" (the scenario's integration branch)" if integration else "",
        goal=_goal(coordinator, task),
        task=task["task"], outcomes=", ".join(outcomes + (list(chief_outcomes.OWNER_KINDS) if can_pause else [])),
        rules=_rules(scenario.policy), report=report, case=case,
        owner_kinds=settings()["prompts"]["decision_owner_kinds"].strip().replace(
            "{card_rules}", settings()["prompts"]["card_rules"].strip()) if can_pause else "",
        earlier=earlier_answers(coordinator, task["project"]) if can_pause else "",
        governing=governing(config),
        owner_decisions=owner_decisions(coordinator, task["project"]),
    )
    folder = config.paths.local_work_dir / "decisions" / uuid.uuid4().hex
    folder.mkdir(parents=True, mode=0o700)
    (folder / "prompt.txt").write_text(prompt, encoding="utf-8")
    # the Chief decides where it can read the governing documents and the code: the rules checkout
    # (it decided in an empty folder from 25 Oct and never saw them; owner, 2 Dec 2026)
    rules = loop_git.rules_checkout(config, task["project"], task.get("scenario"))
    _, run = harness_limits.run_chief(config, lambda agent: AgentContext(
        repo=rules, mode="read", plan_id="decision", job_id=task["scenario"],
        prompt_file=str(folder / "prompt.txt"), message_file=str(folder / "message.txt"),
        log_file=str(folder / "agent.log"), plan_file=str(folder / "prompt.txt"),
        sandbox=agent.sandbox_by_mode.get("read", ""),
    ), cwd=rules)
    if run.exit_code != 0 or run.timed_out:
        line = run.provider_line
        if line:
            raise ProviderError(line)   # not the decision's fault: held like a fixer's provider error
        raise ConfigError(f"the Chief of Staff could not decide (exit {run.exit_code})")
    try:
        answer = _extract_json(run.message)
    except (ValueError, json.JSONDecodeError):
        raise ConfigError("the Chief of Staff did not answer with a JSON decision") from None
    chosen = str(answer.get("outcome", ""))
    reason = str(answer.get("reason", ""))[:2000]
    claimed = answer.get("counts") if isinstance(answer.get("counts"), dict) else {}
    measured = severity_counts(report)
    stated = (review or {}).get("counts") or {}
    # the strictest of the report's stated totals, its labelled lines and the Chief of Staff's count
    counts = {s: max(measured[s], int(stated.get(s, 0) or 0), int(claimed.get(s, 0) or 0))
              for s in ALL_SEVERITIES}
    findings = list(loop_history._findings(report_path)) if report_path else []
    counts, patch, refused = chief_outcomes.adjust(task, answer, findings, report_path, counts)
    fallback = scenario.policy.fallback_outcome if scenario.policy else ""
    to_fixer = str(answer.get("note") or "").strip()[:2000]
    owner = chief_outcomes.owner_route(task, answer, findings, report_path, reason)
    if owner:
        chosen, note = chief_outcomes.pausing(task["outcomes"]), ""
    elif chosen not in outcomes:
        chosen, note = (fallback if fallback in outcomes else ""), f"{chosen!r} is not a declared outcome"
        if not chosen:
            raise ConfigError(f"the Chief of Staff chose {answer.get('outcome')!r}, which this step does not declare")
    else:
        chosen, note = guard(scenario.policy, chosen, counts, reason)
    if not owner:
        owner = chief_outcomes.backstop(task, chosen, fallback, stuck, to_fixer, report_path)
        if owner:
            chosen = chief_outcomes.pausing(task["outcomes"])
    (folder / "decision.json").write_text(json.dumps(answer, indent=2), encoding="utf-8")
    note = "; ".join(x for x in [note, *refused] if x)
    patch["chief_note"] = to_fixer if chosen == fallback and to_fixer else None
    if owner:
        patch["owner_answer"] = None   # a new question; its answer is recorded when given
    evidence = {"decision": answer.get("outcome"), "final": chosen, "reason": reason, "counts": counts,
                "overridden": note or None, "record": str(folder / "decision.json"),
                "report": report_path, "note": patch["chief_note"],
                "set_aside": patch.pop("set_aside_ids", None),
                "owner_card": owner, "patch": patch}
    if review and review["report_path"] != task["context"].get("report_path"):
        # an earlier run's review stands for this run: the next steps act on it
        evidence["carried"] = review
    return chosen, evidence
