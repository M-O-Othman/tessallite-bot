"""A change the owner asks for ("add a button") is a task (owner, 28 Oct 2026).

``start`` makes a new branch from the routine's integration branch (the repository's base
branch when the project has no such routine), gives the change to a free fixer Bot (make it,
test it by the project rules, commit and push to the new branch) and records the task in the
ledger.  ``follow`` runs on every loop pass: once the Bot's job has ended, a pushed branch is
enrolled in the routine as its next task, and the task is closed either way.  Commands to the
Chief of Staff (stop, retry, assign) are not tasks; they never come here.

``queue`` records a list of changes the owner gives at once (owner, 20 Nov 2026: "add the
entire lane list ... so that we do not need to add it lane by lane"); ``advance`` starts them
on the loop's passes, in order, one per track at a time and at most the routine's fixer cap at
once, each from the integration branch as it is when the change starts.  A lane frees its track
and its place under the cap once it converges (its run waits for, or is in, the merge step;
owner, 21 Nov 2026, Q12): merges go one at a time, and the fixers do not wait for them.

Stages (owner, 27 Nov 2026: a full review "at the end of the current loop", then phase 3 after
it): an item marked ``after_queue`` and the items listed after it wait until every item queued
before it has merged.  An item of kind ``review`` reviews the routine's integration branch as a
whole instead of making a change (``queue_review``).  A lane that failed, could not start or
waits for the owner, and the items queued behind it on its track, hold back only that track,
not the next stage (owner, 10 Dec 2026).
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from . import (conversation, deferred_checks, fleet, harness_limits, loop_adapters, loop_enrol, loop_git, loop_yield,
               queue_review, roles, routines, scenario_runs, task_ledger)
from .models import ConfigError

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["start", "resume_change", "follow", "queue", "advance"]

RECORD_ID = re.compile(r"\bBug-\d+\b")
SOURCE = "change"
FINISHED = {"DONE", "FAILED", "BLOCKED", "STOPPED"}
FRONT = 1_000_000   # a ``front`` item's order is below every ordinary item's


def _routine(coordinator: "Coordinator", project: str, name: str | None):
    """The routine the new branch enters: the one named, or the project's only enabled one."""
    scenarios = [s for s in coordinator.config.scenarios.values() if s.enabled and project in s.projects]
    if name:
        scenarios = [s for s in scenarios if s.name == name]
        if not scenarios:
            raise ConfigError(f"there is no enabled routine {name!r} for {project}")
    return scenarios[0] if len(scenarios) == 1 else None


def _branch_name(change: str) -> str:
    cfg = loop_adapters.settings()
    words = re.findall(r"[a-z0-9]+", change.lower())[: int(cfg["change_branch_words"])] or ["change"]
    return cfg["change_branch"].format(words="-".join(words),
                                       date=datetime.now(timezone.utc).strftime("%Y%m%d"))


def _fixers(coordinator: "Coordinator", project: str, requires: tuple[str, ...] = ()) -> list[str]:
    """Fixer Bots whose machine can work on ``project`` and has every capability ``requires`` names
    (11 Dec 2026: lane D01's Excel checks went to a machine without the Windows link key)."""
    config = coordinator.config
    return [name for name, op in sorted(config.operators.items())
            if roles.can_fix(config, op) and op.machine in config.machines
            and config.machines[op.machine].enabled and config.checkout(config.machines[op.machine], project)
            and set(requires) <= set(config.machines[op.machine].capabilities)]


def _free_fixers(coordinator: "Coordinator", fixers: list[str]) -> list[str]:
    """Fixers with no work now and a harness whose provider limit is not in force."""
    config = coordinator.config
    with coordinator._lock:
        taken = fleet.operators_with_work(coordinator.db)
    return [name for name in fixers
            if name not in taken and harness_limits.has_free_harness(config, config.operators[name])]


def _bot(coordinator: "Coordinator", project: str, requires: tuple[str, ...] = ()) -> str:
    """A fixer Bot for the change: one without a task now first, then any that may fix."""
    fixers = _fixers(coordinator, project, requires)
    if not fixers:
        raise ConfigError(f"no fixer Bot can work on {project}"
                          + (f" on a machine with {', '.join(requires)}" if requires else ""))
    return (_free_fixers(coordinator, fixers) or fixers)[0]   # a busy Bot's job waits for its current task


def start(coordinator: "Coordinator", project: str, change: str, *, branch: str | None = None,
          routine: str | None = None, task_id: str | None = None) -> dict[str, Any]:
    """Start a change now; ``task_id`` is a queued change task (``queue``) that starts with it."""
    change = change.strip()
    if not change:
        raise ConfigError("say what should change")
    scenario = _routine(coordinator, project, routine)
    source = (scenario.integration_branch if scenario and scenario.integration_branch
              else coordinator.config.repository(project).base_branch)
    name = (branch or "").strip() or _branch_name(change)
    requires: tuple[str, ...] = ()
    if task_id:
        with coordinator._lock:
            queued = task_ledger.get(coordinator.db, task_id)
        requires = tuple(((queued or {}).get("context", {}).get("queue") or {}).get("requires") or ())
        tip = _drop_unworked_branch(coordinator, project, name, task_id)
        if tip:
            # its branch holds an earlier attempt's commits: the change goes on with them, on that
            # branch (owner, 10 Dec 2026: a failed lane queued again "continues on its own
            # branch"; lane/X55 stayed blocked from 7 Dec on "branch already exists")
            change = f"{change}\n\nThe owner adds:\n{loop_adapters._render('change_requeued')}"
            return _launch(coordinator, project, scenario, name, name, tip, change, task_id,
                           prompt="change_continue", saved=_newest_saved(coordinator, name, tip),
                           requires=requires)
    bot, text = _instructions(coordinator, project, "change_request", name, source, change, requires)
    created = loop_git.copy_branch(coordinator.config, project, source, name,
                                   first_file=_scope_file(coordinator, project, name, source, bot, scenario,
                                                          change, text))
    return _launch(coordinator, project, scenario, name, source, created["sha"], change, task_id,
                   prompt="change_request", prepared=(bot, text))


def _drop_unworked_branch(coordinator: "Coordinator", project: str, branch: str, task_id: str) -> str | None:
    """A queued change starting again after an attempt that pushed nothing: its branch still
    holds only the scope commit, cut from an older integration branch, and is made again from
    the current one (24 Nov 2026: 33 lanes stopped on a provider limit before any work).  A
    branch that moved past that commit is left alone.  Returns the branch's remote tip when it
    stays, None when there is no branch (any more)."""
    with coordinator._lock:
        task = task_ledger.get(coordinator.db, task_id)
    start_sha = ((task or {}).get("context", {}).get("commits") or {}).get("start_sha")
    repo = loop_git.local_checkout(coordinator.config, project)
    loop_git.fetch(repo)
    tip = loop_git.remote_sha(repo, branch)
    if tip and tip == start_sha:
        loop_git.delete_branch(repo, branch, start_sha)
        return None
    return tip


def _scope_file(coordinator: "Coordinator", project: str, branch: str, source: str, bot: str, scenario: Any,
                change: str, instructions: str) -> tuple[str, str, str, tuple[str, str]]:
    """The first file of a change task's branch: what the branch is for and the Chief of Staff's
    instructions to its Bot, so its review knows the intended feature or fix (owner, 22 Nov 2026)."""
    cfg = loop_adapters.settings()["branch_scope"]
    repo = loop_git.local_checkout(coordinator.config, project)
    content = cfg["template"].strip().format(
        branch=branch, repository=project, source=source, source_sha=loop_git.remote_sha(repo, source) or "?",
        created=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
        bot=coordinator.config.operators[bot].display_name,
        routine=scenario.name.replace("_", " ") if scenario else "none", change=change, instructions=instructions)
    return (loop_adapters.scope_path(branch), content + "\n", cfg["message"].format(branch=branch),
            (cfg["author_name"], cfg["author_email"]))


def _instructions(coordinator: "Coordinator", project: str, prompt: str, name: str, source: str,
                  change: str, requires: tuple[str, ...] = ()) -> tuple[str, str]:
    """(the free fixer Bot that takes the change, its instructions)."""
    bot = _bot(coordinator, project, requires)
    rules = loop_adapters.project_rules(coordinator.config, project, "None beyond the repository's own instructions.")
    text = loop_adapters._render(prompt, bot=coordinator.config.operators[bot].display_name, branch=name,
                                 repository=project, source=source, change=change, project_rules=rules,
                                 governing=loop_adapters.governing(coordinator.config))
    prompts = loop_adapters.settings()["prompts"]
    text += "\n" + loop_adapters._render("decisions_file_commit", path=loop_adapters.decisions_path())
    return bot, text + "\n" + "\n".join(prompts[k].strip() for k in ("tests_rule", "self_review", "steps_report"))


def resume_change(coordinator: "Coordinator", project: str, branch: str, instruction: str) -> dict[str, Any]:
    """Go on with a lane change that stopped, on its own branch, with the owner's instruction
    (owner, 22 Nov 2026: lane/L12 kept its work local after two checks failed; the owner's "fix
    report compatibility" had no way back into the lane).

    The lane's change task starts again (it keeps its track), a fixer gets the change with the
    owner's instruction added and the newest work saved on this branch, and a push enters the
    routine as before.  Refused while the task or the branch's routine run is still active."""
    instruction = instruction.strip()
    if not instruction:
        raise ConfigError("say how the change should go on")
    tasks = [t for t in _change_tasks(coordinator, project) if t["branch"] == branch]
    if not tasks:
        raise ConfigError(f"{branch} has no change task to go on with")
    task = tasks[-1]
    if task["state"] in {"QUEUED", "RUNNING", "ASSIGNED"}:
        raise ConfigError(f"the change on {branch} is still {task['state'].lower()}")
    routine = task["context"].get("routine")
    if routine and branch in scenario_runs.active_subjects(coordinator, routine, project):
        raise ConfigError(f"{branch} is still in the {routine.replace('_', ' ')}; it is not stopped")
    repo = loop_git.local_checkout(coordinator.config, project)
    loop_git.fetch(repo)
    tip = loop_git.remote_sha(repo, branch)
    if tip is None:
        raise ConfigError(f"{branch} is not on the remote")
    change = str((task["context"].get("change") or {}).get("change_request") or task.get("instruction") or "")
    change = f"{change}\n\nThe owner adds:\n{instruction}"
    scenario = coordinator.config.scenarios.get(routine) if routine else None
    # a finished task stays as it is (22 Nov 2026: L12's task was COMPLETED by the old push rule
    # and could not run again); a new task takes over its place in the queue
    reopen = "RUNNING" in task_ledger.ALLOWED[task["state"]]
    return _launch(coordinator, project, scenario, branch, branch, tip, change, task["id"] if reopen else None,
                   prompt="change_continue", saved=_newest_saved(coordinator, branch, tip),
                   queue=task["context"].get("queue"))


def _newest_saved(coordinator: "Coordinator", branch: str, tip: str) -> dict[str, Any] | None:
    """The newest unfinished work a job saved on ``branch`` from its current commit, if any."""
    with coordinator._lock:
        rows = coordinator.db.execute("SELECT plan_id FROM jobs WHERE branch = ? ORDER BY rowid DESC LIMIT 20",
                                      (branch,)).fetchall()
    for (plan_id,) in rows:
        plan = coordinator.plan(plan_id)
        job = plan.jobs[0] if plan and plan.jobs else None
        saved = loop_adapters.saved_work(coordinator, plan_id, job, coordinator.job_result(job)) if job else None
        if saved and saved.get("base_sha") == tip:
            return saved
    return None


def _launch(coordinator: "Coordinator", project: str, scenario: Any, name: str, source: str, start_sha: str,
            change: str, task_id: str | None, *, prompt: str, saved: dict[str, Any] | None = None,
            queue: dict[str, Any] | None = None, prepared: tuple[str, str] | None = None,
            requires: tuple[str, ...] = ()) -> dict[str, Any]:
    """Give the change on ``name`` to a free fixer Bot and record it in the ledger (a new task
    takes ``queue``: its track and order; ``prepared`` is the Bot and instructions already chosen;
    ``requires``: capabilities the Bot's machine must have)."""
    bot, text = prepared or _instructions(coordinator, project, prompt, name, source, change, requires)
    operator = coordinator.config.operators[bot]
    cfg = loop_adapters.settings()
    job = {"id": "J1", "operator": bot, "mode": cfg["fix_mode"], "branch": name,
           "branch_rule": "fixed", "repository": project, "instructions": text, "purpose": "implement",
           "agent": harness_limits.bot_harness(coordinator.config, operator)}
    with coordinator._lock:   # held across both steps: the job cannot start before its resume file exists
        plan_id = loop_adapters._start_plan(coordinator, project, text, job)
        loop_adapters._hand_on(coordinator, plan_id, saved, cfg, notes="change_resume",
                               machine=operator.machine, agent=job["agent"])
        loop_adapters.seed_decisions(coordinator, plan_id, project)
    context = {"repository": project, "branch": name, "source": source, "plan": plan_id,
               "commits": {"start_sha": start_sha}, "change": {"change_request": change},
               "routine": scenario.name if scenario else None}
    if queue:
        context["queue"] = queue
    with coordinator._lock:
        if task_id:
            task = task_ledger.get(coordinator.db, task_id)
            task_ledger.set_context(coordinator.db, task_id, {**context, "queue": task["context"].get("queue")})
            task_ledger.change(coordinator.db, task_id, state="RUNNING", executor=operator.display_name,
                               assignee=bot, blocker=None, progress=f"{operator.display_name} is on it",
                               next_action="Waiting for the change to be pushed", actor="Chief of Staff")
        else:
            task = task_ledger.create(
                coordinator.db, title=change[:200], project=project, owner=coordinator.config.chief.display_name,
                source_type="bot", source_key=f"{SOURCE}:{plan_id}", trigger_type="manual", branch=name,
                executor=operator.display_name, instruction=change, assignee=bot, context=context,
                next_action="Waiting for the change to be pushed")
            task_ledger.change(coordinator.db, task["id"], state="RUNNING",
                               progress=f"{operator.display_name} is on it", actor="Chief of Staff")
        coordinator.db.commit()
    return {"task": task["id"], "branch": name, "source": source, "bot": operator.display_name,
            "plan": plan_id, "routine": context["routine"], "carried": bool(saved)}


def follow(coordinator: "Coordinator") -> int:
    """Close change tasks whose Bot's job ended; a pushed branch enters its routine."""
    with coordinator._lock:
        rows = coordinator.db.execute(
            "SELECT id FROM work_tasks WHERE source_key LIKE ? AND state = 'RUNNING'", (f"{SOURCE}:%",)).fetchall()
    closed = 0
    for (task_id,) in rows:
        with coordinator._lock:
            task = task_ledger.get(coordinator.db, task_id)
        context = task["context"]
        if context.get("kind") == queue_review.REVIEW:   # no Bot job: its review run decides
            closed += queue_review.follow(coordinator, task)
            continue
        plan = coordinator.plan(context.get("plan", ""))
        if plan is not None and plan.state not in FINISHED:
            continue
        result = (coordinator.job_result(plan.jobs[0]) if plan and plan.jobs else None) or {}
        pushed = plan is not None and plan.state == "DONE" and result.get("end_sha") \
            and result.get("end_sha") != (context.get("commits") or {}).get("start_sha") \
            and _on_remote(coordinator, task["project"], task["branch"], result["end_sha"])
        steps = loop_adapters.reported_steps(coordinator, plan.id) if plan else []
        # a provider limit is not the change's fault (24 Nov 2026: 33 lanes failed on the Codex
        # usage limit and were never started again): the harness waits out the limit on that
        # machine, and a queued change goes back to the queue, keeping its place and its track
        provider = "" if pushed else loop_adapters.transient_error(result)
        if provider and plan and plan.jobs:
            harness_limits.note(coordinator.config, plan.jobs[0].machine, plan.jobs[0].agent, provider,
                                loop_adapters.retry_at(provider))
        requeue = bool(provider and context.get("queue"))
        text, enrolled = "", None
        if pushed:   # a Redshift check on its DEFERRED-CHECKS line waits for the owner (28 Nov 2026)
            deferred_checks.raise_cards(coordinator, task["project"], task["branch"],
                                        str(result.get("agent_message") or ""))
        if pushed and context.get("routine"):
            try:
                loop_enrol.enrol(coordinator, context["routine"], task["project"], task["branch"],
                                 loop_adapters.fixer_tests(str(result.get("agent_message") or "")))
                enrolled = context["routine"]
            except ConfigError as exc:
                text = f" It could not enter the {context['routine'].replace('_', ' ')}: {exc}."
        with coordinator._lock:
            task_ledger.record_steps(coordinator.db, task_id, steps)
            if pushed:
                task_ledger.change(coordinator.db, task_id, state="COMPLETED", outcome="pushed",
                                   completion=f"Pushed to {task['branch']}",
                                   evidence={"plan": plan.id, "end_sha": result.get("end_sha"),
                                             "enrolled_in": enrolled}, actor="Chief of Staff")
                conversation.append(coordinator.db, task["project"], "chief",
                                    f"The change is on **{task['branch']}**."
                                    + (f" It is in the {enrolled.replace('_', ' ')} now." if enrolled else "") + text)
            elif requeue:
                task_ledger.change(coordinator.db, task_id, state="QUEUED", blocker=None,
                                   progress=f"Stopped by a provider limit: {provider}"[:400],
                                   next_action="Starts again when a fixer's harness is free", actor="Chief of Staff")
                conversation.append(coordinator.db, task["project"], "chief",
                                    f"The change on **{task['branch']}** stopped on a provider limit ({provider}). "
                                    "It is queued again and starts once the limit ends.")
            else:
                reason = str(provider or result.get("error") or "the change was not pushed")[:400]
                # a Bot that stopped on purpose ends its final message with why, often a question
                # for the owner (27 Nov 2026: lane/L89 asked for an owner decision and the chat
                # said only "the change was not pushed")
                stopped = "" if provider or result.get("error") or not result.get("agent_message") \
                    else loop_adapters._question(result)
                task_ledger.change(coordinator.db, task_id, state="FAILED",
                                   blocker=(f"{reason}: {stopped[-300:]}" if stopped else reason)[:400],
                                   actor="Chief of Staff")
                held = (" Later changes of its track wait until it is queued again."
                        if context.get("queue") else "")
                said = (f"\n\nThe Bot's final message ends:\n\n{stopped}\n\nTell me how to go on with "
                        f"**{task['branch']}** and I continue the change with your instruction."
                        if stopped else "")
                conversation.append(coordinator.db, task["project"], "chief",
                                    f"The change on **{task['branch']}** did not finish: {reason}.{held}{said}")
            coordinator.db.commit()
        closed += 1
    return closed


def _on_remote(coordinator: "Coordinator", project: str, branch: str, sha: str) -> bool:
    """The remote branch is at ``sha``: a job's last commit counts as pushed only then (22 Nov
    2026: lane/L12's job ended on a local commit it kept unpushed, and the unchanged branch was
    enrolled and blocked as "adds nothing")."""
    repo = loop_git.local_checkout(coordinator.config, project)
    loop_git.fetch(repo)
    return loop_git.remote_sha(repo, branch) == sha


# -- the queue: many changes given at once, started in turn ------------------------------------

QUEUE = f"{SOURCE}:queue"
HOLDING_RUN = {"QUEUED", "RUNNING", "PAUSED", "BLOCKED", "FAILED", "STOPPED"}   # not merged yet
STOPPED_RUN = HOLDING_RUN - {"QUEUED", "RUNNING"}   # waits for the owner, or failed or stopped


def _change_tasks(coordinator: "Coordinator", project: str | None = None) -> list[dict[str, Any]]:
    with coordinator._lock:
        rows = coordinator.db.execute(
            "SELECT id FROM work_tasks WHERE source_key LIKE ? AND state != 'CANCELLED'"
            + (" AND project = ?" if project else "") + " ORDER BY created_utc",
            (f"{SOURCE}:%", project) if project else (f"{SOURCE}:%",)).fetchall()
        return [task_ledger.get(coordinator.db, task_id) for (task_id,) in rows]


def laned_records(coordinator: "Coordinator", project: str, scenario: str) -> set[str]:
    """Tracker records a lane not yet merged names in its change: that lane fixes them (owner,
    6 Dec 2026: the X lanes backfill the records merged lanes left open), so no other fixer takes
    them meanwhile."""
    found: set[str] = set()
    for task in _change_tasks(coordinator, project):
        if task["state"] == "COMPLETED" and _run_state(coordinator, scenario, project, task["branch"]) == "DONE":
            continue
        text = " ".join([str(task.get("title") or ""),
                         str((task["context"].get("change") or {}).get("change_request") or "")])
        found.update(RECORD_ID.findall(text))
    return found


def queue(coordinator: "Coordinator", project: str, items: list[dict[str, Any]],
          routine: str | None = None) -> dict[str, Any]:
    """Record changes to start in turn: each item is {"branch", "change", "track"}, with
    optional "kind" ("change" or "review"), "after_queue" and "front".

    Items start in the order given, one per track at a time; an item without a track has a
    track of its own.  A branch that already has a change task keeps it and takes the queue
    facts, so a lane started by hand holds its track.  A queued or blocked-before-start item is
    queued again with the new facts.

    Stages: ``after_queue`` puts an item, and the items after it in this list, in a new stage
    behind every item already queued; a stage starts only when the stages before it have
    merged.  Another ``after_queue`` later in the list opens the next stage.  An item queued
    again without it keeps its stage; a new one joins the last stage.  A ``review`` item names
    the routine's integration branch and reviews it whole (``queue_review``).

    ``front``: the item starts before every item waiting, in the stage now open (lanes for open
    CRITICAL and HIGH records no lane owned; owner, 2 Dec 2026).

    ``requires``: machine capabilities its fixer Bot's machine must have, such as
    ``windows-excel`` for checks on the Windows test machine (11 Dec 2026)."""
    from .branches import sanitize_ref

    scenario = _routine(coordinator, project, routine)
    if scenario is None:
        raise ConfigError("a queue needs the routine its branches enter; name the routine")
    tasks = _change_tasks(coordinator, project)
    base = max((_stage(t) for t in tasks if (t["context"].get("queue") or {}).get("routine") == scenario.name),
               default=0)
    gate = _gate(coordinator, [t for t in tasks if (t["context"].get("queue") or {}).get("routine") == scenario.name],
                 scenario.name)
    stage, behind = base, False
    seen, entries = set(), []
    for order, item in enumerate(items):
        kind = str(item.get("kind") or "change").strip()
        branch = str(item.get("branch") or "").strip()
        change = str(item.get("change") or "").strip()
        if kind not in ("change", queue_review.REVIEW):
            raise ConfigError(f"item {order + 1}: kind is 'change' or 'review', not {kind!r}")
        if kind == queue_review.REVIEW and branch != scenario.integration_branch:
            raise ConfigError(f"item {order + 1}: a review item reviews the routine's integration branch "
                              f"{scenario.integration_branch!r}")
        if not branch or not (change or kind == queue_review.REVIEW):
            raise ConfigError(f"item {order + 1} needs a branch and the change")
        if sanitize_ref(branch) != branch:
            raise ConfigError(f"{branch!r} is not a valid branch name")
        if branch in seen:
            raise ConfigError(f"branch {branch!r} is listed twice")
        seen.add(branch)
        if item.get("after_queue") is True:
            stage, behind = stage + 1, True
        front = item.get("front") is True
        requires = [str(r).strip() for r in item.get("requires") or [] if str(r).strip()]
        entries.append((order - FRONT if front else order, kind, branch, change,
                        str(item.get("track") or "").strip() or branch, gate if front else stage if behind else None,
                        requires))
    existing = {t["branch"]: t for t in tasks}   # newest per branch
    queued, attached = [], []
    with coordinator._lock:
        for order, kind, branch, change, track, staged, requires in entries:
            task = existing.get(branch)
            if staged is None:
                prior = (task or {}).get("context", {}).get("queue")
                staged = int(prior.get("stage", 0)) if prior else base
            facts = {"track": track, "order": order, "routine": scenario.name, "stage": staged}
            if requires:
                facts["requires"] = requires
            if kind == queue_review.REVIEW:
                _queue_review(coordinator, project, scenario, task, branch, change, facts)
                queued.append(branch)
                continue
            # a FAILED change task pushed nothing (``follow``): like one blocked before it began,
            # it is queued again, and its untouched branch is made again when it starts
            restart = task and (task["state"] == "FAILED"
                                or (task["state"] == "BLOCKED" and not task["context"].get("plan")))
            if task and not restart:
                task_ledger.set_context(coordinator.db, task["id"], {**task["context"], "queue": facts})
                (queued if task["state"] == "QUEUED" else attached).append(branch)
                continue
            context = {"repository": project, "branch": branch, "routine": scenario.name,
                       "change": {"change_request": change}, "queue": facts}
            if task:   # its start failed before any work: queued again
                task_ledger.set_context(coordinator.db, task["id"], {**task["context"], **context})
                task_ledger.change(coordinator.db, task["id"], state="QUEUED", blocker=None,
                                   progress="Queued again", next_action="Waiting for its turn")
            else:
                task_ledger.create(
                    coordinator.db, title=change[:200], project=project, owner=coordinator.config.chief.display_name,
                    source_type="bot", source_key=f"{QUEUE}:{uuid.uuid4().hex}", trigger_type="manual",
                    branch=branch, instruction=change, context=context, next_action="Waiting for its turn")
            queued.append(branch)
        coordinator.db.commit()
    return {"routine": scenario.name, "queued": queued, "attached": attached, "cap": _cap(coordinator, scenario, project)}


def _queue_review(coordinator: "Coordinator", project: str, scenario: Any, task: dict[str, Any] | None,
                  branch: str, focus: str, facts: dict[str, Any]) -> None:
    """Record a review item (the caller holds the lock).  A review still waiting takes the new
    facts; one that ran before stays as it was, and a new item is queued."""
    if task and task["state"] == "QUEUED" and task["context"].get("kind") == queue_review.REVIEW:
        task_ledger.set_context(coordinator.db, task["id"], {**task["context"], "queue": facts,
                                                             "review": {"focus": focus}})
        return
    title = f"Full review of {branch}" + (f": {focus}" if focus else "")
    task_ledger.create(
        coordinator.db, title=title[:200], project=project, owner=coordinator.config.chief.display_name,
        source_type="bot", source_key=f"{QUEUE}:{uuid.uuid4().hex}", trigger_type="manual", branch=branch,
        instruction=title, next_action="Waiting for the changes queued before it",
        context={"repository": project, "branch": branch, "routine": scenario.name, "kind": queue_review.REVIEW,
                 "review": {"focus": focus}, "queue": facts})


def _stage(task: dict[str, Any]) -> int:
    return int((task["context"].get("queue") or {}).get("stage", 0))


def _gate(coordinator: "Coordinator", lanes: list[dict[str, Any]], scenario: str) -> int:
    """The stage that may start: the lowest one that still has unfinished work under way or
    waiting its turn.  A stopped lane (``_stopped``) and the items queued behind it on its track
    hold back only that track (owner, 10 Dec 2026: "Open stage, retry 8 later"; eight failed or
    blocked lanes of stage 0 held 172 queued lanes for two days while the chat said only their
    tracks wait)."""
    unfinished = [t for t in lanes if not _finished(coordinator, t, scenario)]
    stopped = {t["id"]: t["context"]["queue"]["track"] for t in unfinished if _stopped(coordinator, t, scenario)}
    return min((_stage(t) for t in unfinished if t["id"] not in stopped
                and not (t["state"] == "QUEUED" and t["context"]["queue"]["track"] in stopped.values())), default=0)


def _stopped(coordinator: "Coordinator", task: dict[str, Any], scenario: str) -> bool:
    """A lane that failed, could not start, or whose run waits for the owner or stopped: it goes
    on only when the owner or the Chief of Staff acts."""
    if task["context"].get("kind") in {queue_review.REVIEW, loop_yield.KIND}:
        return False
    if task["state"] in {"FAILED", "BLOCKED"}:
        return True
    return task["state"] == "COMPLETED" and _run_state(coordinator, scenario, task["project"], task["branch"]) in STOPPED_RUN


def _finished(coordinator: "Coordinator", task: dict[str, Any], scenario: str) -> bool:
    """Done for the stage gate: a change is merged (its run DONE); a review item's run is DONE."""
    if task["context"].get("kind") == queue_review.REVIEW:
        return queue_review.finished(coordinator, task)
    return task["state"] == "COMPLETED" and _run_state(coordinator, scenario, task["project"], task["branch"]) == "DONE"


def _cap(coordinator: "Coordinator", scenario: Any, project: str) -> int:
    """Lanes in flight at once: the routine's fixer cap, or every fixer Bot when it has none."""
    return scenario.max_fixers or max(len(_fixers(coordinator, project)), 1)


def _room(coordinator: "Coordinator", scenario: Any, project: str, converged: set[str], making: set[str]) -> int:
    """Places free under the cap: the cap counts the lanes a fixer works on, those whose change is
    being made (``making``) and those waiting at a fix step (owner, 6 Dec 2026: "Option A"; five
    fixers sat idle while four lanes waited for their tests or review and held the three places).
    A lane waiting for its tests, review, assessment, the owner's answer or its merge takes no
    fixer, and a lane set aside waits behind the queue: none holds a place."""
    fix_events = loop_yield.fix_events_of(coordinator, scenario)
    with coordinator._lock:
        fixing = {row["subject"] for row in coordinator.db.execute(
            f"SELECT subject FROM scenario_runs WHERE scenario = ? AND project = ? AND state IN ('QUEUED', 'RUNNING') "
            f"AND event IN ({','.join('?' * len(fix_events))})", (scenario.name, project, *fix_events))} if fix_events else set()
    fixing -= {scenario.integration_branch} | converged | loop_yield.set_aside_subjects(coordinator, scenario.name, project)
    return _cap(coordinator, scenario, project) - len(fixing | making)


def _run_state(coordinator: "Coordinator", scenario: str, project: str, branch: str) -> str | None:
    with coordinator._lock:
        row = coordinator.db.execute(
            "SELECT state FROM scenario_runs WHERE scenario = ? AND project = ? AND subject = ? "
            "ORDER BY id DESC LIMIT 1", (scenario, project, branch)).fetchone()
    return row["state"] if row else None


def _holds_track(coordinator: "Coordinator", task: dict[str, Any], scenario: str, converged: set[str]) -> bool:
    """A lane holds its track from its start until it converges (``converged``: its run waits
    for, or is in, the merge step) or its run is DONE; a lane that failed or is blocked keeps
    holding it, so later lanes wait for the owner.  A lane a merge sends back to a fixer holds
    it again."""
    if task["state"] == "QUEUED":
        return False
    if task["state"] != "COMPLETED":
        return True
    if task["branch"] in converged:
        return False
    state = _run_state(coordinator, scenario, task["project"], task["branch"])
    return state is None or state in HOLDING_RUN


def advance(coordinator: "Coordinator") -> int:
    """Start queued changes whose turn has come; returns how many started."""
    started = 0
    tasks = _change_tasks(coordinator)
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for task in tasks:
        facts = task["context"].get("queue")
        if facts and task["project"]:
            groups.setdefault((task["project"], facts["routine"]), []).append(task)
    for (project, name), lanes in groups.items():
        scenario = coordinator.config.scenarios.get(name)
        with coordinator._lock:
            on = bool(scenario and scenario.enabled and routines.is_on(coordinator.db, name))
        waiting = sorted((t for t in lanes if t["state"] == "QUEUED"),
                         key=lambda t: (_stage(t), t["context"]["queue"]["order"]))
        if not on or not waiting:
            continue
        # the stage gate: only the lowest stage that still has unfinished items may start
        gate = _gate(coordinator, lanes, name)
        converged = scenario_runs.converged_subjects(coordinator, name, project)
        held = {t["context"]["queue"]["track"] for t in lanes if _holds_track(coordinator, t, name, converged)}
        making = {t["branch"] for t in tasks if t["project"] == project and t["state"] in {"RUNNING", "ASSIGNED"}
                  and t["context"].get("kind") != queue_review.REVIEW}
        room = _room(coordinator, scenario, project, converged, making)
        if room <= 0 and any(_stage(t) <= gate and t["context"].get("kind") not in {queue_review.REVIEW, loop_yield.KIND}
                             for t in waiting):
            # no place is free and a lane waits: a lane going round fix and review gives up its
            # place and goes to the end of its queue group (owner, 3 Dec 2026)
            if loop_yield.set_aside(coordinator, scenario, project, lanes, _stage):
                waiting = sorted((t for t in lanes if t["state"] == "QUEUED"),
                                 key=lambda t: (_stage(t), t["context"]["queue"]["order"]))
                room = _room(coordinator, scenario, project, converged, making)
        for task in waiting:
            track = task["context"]["queue"]["track"]
            if _stage(task) > gate:
                break   # sorted by stage: everything after waits too
            if task["context"].get("kind") == queue_review.REVIEW:   # takes no fixer and no place
                if track not in held and queue_review.start(coordinator, project, scenario, task):
                    held.add(track)
                    started += 1
                continue
            if room <= 0 or not _free_fixers(coordinator, _fixers(coordinator, project)):
                break
            if task["context"].get("kind") == loop_yield.KIND:   # its lane holds its own track
                if loop_yield.release(coordinator, task):
                    room -= 1
                    started += 1
                continue
            if track in held:
                continue
            held.add(track)
            change = task["context"]["change"]["change_request"]
            try:
                began = start(coordinator, project, change, branch=task["branch"], routine=name, task_id=task["id"])
            except ConfigError as exc:
                with coordinator._lock:
                    task_ledger.change(coordinator.db, task["id"], state="BLOCKED",
                                       blocker=f"could not start: {exc}"[:400], actor="Chief of Staff")
                    conversation.append(coordinator.db, project, "chief",
                                        f"The queued change on **{task['branch']}** could not start: {exc}. "
                                        "Later changes of its track wait.")
                    coordinator.db.commit()
                continue
            room -= 1
            started += 1
            with coordinator._lock:
                conversation.append(coordinator.db, project, "chief",
                                    f"Next in the queue: {began['bot']} is making the change on "
                                    f"**{began['branch']}** (from {began['source']}).")
                coordinator.db.commit()
    return started
