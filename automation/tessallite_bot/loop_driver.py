"""Runs enabled scenarios: claims queued steps, hands them to adapters, records outcomes.

The driver is generic.  What happens, in which order and under which rules is
the scenario's configuration; the driver only knows the four adapter contracts
(see :mod:`tessallite_bot.loop_adapters`) and the capacity in data/loop_prompts.toml.

* Review and fixer steps become coordinator plans; the driver polls them.
* Decision and merge steps run in worker threads, so the scheduler never waits.
* A restart resumes claimed review/fix steps from their recorded plan id and
  returns interrupted decision/merge steps to the queue.
* The integration branch is gated by its recorded trust, tied to its exact tip: no
  merge while it is untrusted or moved since it was trusted; a merge makes it
  untrusted and queues its own review.  With no trusted starting point the owner
  is asked once to set one.
* A step that fails for a passing reason is retried after a pause, up to
  ``max_attempts`` (data/loop_prompts.toml), before the run stops.
* A fixer stopped by a provider error (capacity, rate or usage limit) uses its own
  budget, ``max_transient_attempts``, waits longer, and the next attempt continues the
  work the failed one saved.
* A fixer that finishes without pushing (it asks a question) is answered by the Chief of
  Staff, or by the owner on a decision card (:mod:`tessallite_bot.loop_questions`).  On the
  integration branch the owner's question parks its findings, so merges go on while it waits
  (:mod:`tessallite_bot.loop_parking`).
* The Chief of Staff attends every merge (:mod:`tessallite_bot.chief_merge`); a deep conflict
  waits for the owner's decision (:mod:`tessallite_bot.merge_owner`).  A converged branch is
  never reviewed again: the integration branch's review follows the merge, and the integration
  branch is trusted only once it has converged.
* A machine that keeps failing to receive jobs is set aside for a while; its failures do not
  use the branches' retries.
* Branches that already spent fix cycles go first; the priority restarts every
  ``priority_reset_after_cycles`` cycles.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
import time
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

from . import (batch_branch, change_requests, chief_merge, conversation, events, fleet, harness_limits, issue_hub, loop_adapters, loop_git, loop_yield,
               loop_parking,
               loop_questions, merge_owner, qa_ledger, roles, routines, scenario_runs, service_state, task_ledger, team_names)
from .models import ConfigError
from .tool_registry import ADAPTER_OUTCOMES

if TYPE_CHECKING:
    from .coordinator import Coordinator

KNOWN_ADAPTERS = ("gpt_bridge", "fixer_bot", "chief_of_staff", "chief_merge")
# steps that run as jobs on the machines: they outlive a restart of this service
JOB_ADAPTERS = frozenset({"gpt_bridge", "fixer_bot"})
TERMINAL_PLAN_STATES = {"DONE", "FAILED", "BLOCKED", "STOPPED"}


# adapters whose step runs as a coordinator plan, and the purpose of that plan's job
PLAN_PURPOSE = {"gpt_bridge": "review", "fixer_bot": "fix"}

class LoopDriver:
    def __init__(self, coordinator: "Coordinator") -> None:
        self.coordinator = coordinator
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="scenario-loop")
        self._mutex = threading.Lock()
        self._inflight: dict[int, dict[str, Any]] = {}   # run_id -> task (+ plan_id / future / bot)
        self._recovered = False
        self._adopted_for: Any = None   # the configuration whose routines the open runs follow
        self._bot_turns: dict[str, int] = {}             # round robin across fixer Bots
        self._cooldown: dict[int, float] = {}            # run_id -> monotonic time it may run again
        self._fetched: dict[str, float] = {}             # project -> monotonic time of the last fetch
        self._machine_faults: dict[str, int] = {}       # machine -> jobs in a row it did not receive
        self._set_aside: dict[str, float] = {}          # machine -> monotonic time it is used again

    # -- public ------------------------------------------------------------
    def tick(self) -> int:
        """One pass; returns the number of steps started or finished."""
        followed = change_requests.follow(self.coordinator)   # a pushed change enters its routine
        if not any(s.enabled for s in self.coordinator.config.scenarios.values()):
            return followed
        self._challenge_limits()   # a limit noted long ago may have ended: try the harness again
        followed += change_requests.advance(self.coordinator)   # queued changes whose turn has come
        if not self._recovered:
            self._recover()
            self._recovered = True
        if self._adopted_for is not self.coordinator.config:
            # a saved routine change reaches the runs already in it
            self._adopted_for = self.coordinator.config
            for scenario in self.coordinator.config.scenarios.values():
                scenario_runs.adopt_definition(self.coordinator, scenario)
        changed = self._poll()
        self._land_batches()
        merge_owner.reshow_cards(self.coordinator)   # a merge waiting for the owner has a card to answer
        drain = service_state.drain_mode(self.coordinator.config)
        if drain == "restart":
            # a restart waits only for steps inside this service; steps that run as jobs on the
            # machines outlive it, so they keep starting (owner, 22 Nov 2026: the loop stood still
            # for a merge's whole gate while a restart waited)
            return changed + self._start_new(adapters=JOB_ADAPTERS)
        if drain:
            return changed   # a pause: steps under way finish, none starts
        changed += self._start_new()
        return changed

    def steps_to_finish(self) -> int:
        """Steps under way in this service that a restart would cut short (a drain waits for them).
        A step that only waits for its plan's job is not one: its job outlives the restart, and
        after it ``_recover`` takes the step up again.  Counting it made a drain wait for a job."""
        with self._mutex:
            return sum(1 for t in self._inflight.values() if "future" in t or not t.get("plan_id"))

    def busy_bots(self) -> set[str]:
        """Bots with a task now: one in this loop, or any job running or waiting for them (from the
        conversation, a saved plan, another routine).  One Bot works one task at a time."""
        with self._mutex:
            busy = {t["bot"] for t in self._inflight.values() if t.get("bot")}
        with self.coordinator._lock:
            busy |= fleet.operators_with_work(self.coordinator.db)
        return busy

    def reassign(self, leaving: str, plans: dict[str, str]) -> None:
        """A Bot left the team: a fix whose waiting job moved (plan id -> new Bot) follows it."""
        with self._mutex:
            moved = [t for t in self._inflight.values() if t.get("bot") == leaving and t.get("plan_id") in plans]
            for task in moved:
                task["bot"] = plans[task["plan_id"]]
        for task in moved:
            scenario_runs.attach(self.coordinator, task["run_id"], task["claim_token"], {"loop_bot": task["bot"]})

    # -- bookkeeping ---------------------------------------------------------
    def _adapter(self, tool: str) -> str | None:
        definition = self.coordinator.config.tools.get(tool)
        return definition.adapter if definition and definition.enabled else None

    def _activity(self, task: dict[str, Any], text: str, **detail: Any) -> None:
        with self.coordinator._lock:
            events.record(self.coordinator.db, "loop_activity", repository=task["project"],
                          branch=task["branch"], operator=detail.pop("bot", None),
                          scenario=task["scenario"], run_id=task["run_id"], event=task["event"],
                          tool=task["tool"], text=text, **detail)
            self.coordinator.db.commit()

    def _finish(self, task: dict[str, Any], word_or_outcome: str, evidence: dict[str, Any],
                patch: dict[str, Any] | None = None, *, literal: bool = False,
                handled: bool = False) -> None:
        """Complete a step.  Adapters report 'ok'/'fail'; decisions report a declared outcome.

        ``handled``: the outcome's consequences were already applied (a merge applies them before
        the step is recorded), so they are not applied a second time.
        """
        outcome = word_or_outcome
        if not literal:
            words = ADAPTER_OUTCOMES[self._adapter(task["tool"]) or ""]
            outcome = words[0] if word_or_outcome == "ok" else words[1]
        try:
            scenario_runs.complete(self.coordinator, task["run_id"], task["claim_token"],
                                   outcome, evidence or {"note": "no evidence"}, patch)
        except ConfigError as exc:
            self._release(task, str(exc))
            return
        self._activity(task, f"{task['tool']} finished: {outcome}", outcome=outcome)
        if not handled:
            self._after_outcome(task, outcome, evidence, patch or {})

    def _after_outcome(self, task: dict[str, Any], outcome: str, evidence: dict[str, Any],
                       patch: dict[str, Any]) -> None:
        scenario = self.coordinator.config.scenarios.get(task["scenario"])
        policy = scenario.policy if scenario else None
        if not scenario or not scenario.integration_branch or policy is None:
            return
        target = scenario.integration_branch
        if task["branch"] == target and outcome in policy.trust_outcomes:
            scenario_runs.set_trust(self.coordinator, scenario.name, task["project"], target,
                                    trusted=True, sha=task["context"].get("head_sha"),
                                    reason=str(evidence.get("reason") or outcome))
            self._close_fixed(task, target, "closed_trust", branch=target,
                              sha=str(task["context"].get("head_sha") or ""))
            self._fix_open_findings(task, scenario, evidence)
        if self._adapter(task["tool"]) == "chief_merge" and "merged_sha" in evidence:
            merged_sha, merged_into = str(evidence["merged_sha"]), str(evidence.get("target") or target)
            self._fetched.pop(task["project"], None)   # the next check reads the new tip
            batch = batch_branch.enabled(scenario)
            if batch and merged_into != target:
                # the lane joined the batch branch; the integration branch is untouched, and the
                # lane's records close when the batch lands
                batch_branch.note_lane(self.coordinator, scenario, task["project"], branch=task["branch"],
                                       merged_sha=merged_sha)
                return
            landing = batch and task["branch"] == batch_branch.name(scenario)
            lanes = batch_branch.landed(self.coordinator, scenario, task["project"]) if landing else [task["branch"]]
            for lane in lanes:
                self._close_fixed(task, lane, "closed_merge", target=target, sha=merged_sha, open_too=True,
                                  keep=scenario_runs.last_review_records(self.coordinator, scenario.name,
                                                                         task["project"], lane))
            if landing:
                # the batch's own fixes passed its review and the landing gate too (10 Dec 2026: 14
                # records of the batch's fix rounds stayed pending after it landed); its open
                # findings stay open, carried to the integration fixes
                self._close_fixed(task, task["branch"], "closed_merge", target=target, sha=merged_sha)
            if merged_sha == evidence.get("start_sha"):
                return   # the integration branch already had it: nothing new to review
            scenario_runs.set_trust(self.coordinator, scenario.name, task["project"], target,
                                    trusted=False, sha=merged_sha,
                                    reason=f"{', '.join(lanes)} merged; waiting for review")
            if policy.integration_start_event and target not in scenario_runs.active_subjects(
                self.coordinator, scenario.name, task["project"]
            ):
                scenario_runs.enqueue(self.coordinator, scenario.name, task["project"], target,
                                      sha=merged_sha, start_event=policy.integration_start_event,
                                      context={"enrolled_by": "loop driver after merge",
                                               # review only what this merge brought in
                                               "review_base": evidence.get("start_sha"),
                                               # their open findings follow them to the integration fixer
                                               "batch_branches": lanes})

    # -- resume after a restart ---------------------------------------------
    def _recover(self) -> None:
        loop_git.prune_merge_worktrees(self.coordinator.config)
        for task in scenario_runs.claimed(self.coordinator):
            plan_id = task["context"].get("loop_plan")
            # a plan left by an earlier step (a review before this decision, the last review before
            # this one) is not this step's work: reattaching it re-reads an old result
            adapter = self._adapter(task["tool"])
            plan = self.coordinator.plan(plan_id) if plan_id and adapter in PLAN_PURPOSE else None
            if "loop_plan_step" in task["context"]:
                this_step = task["context"]["loop_plan_step"] == task.get("step_index")
            else:
                # tracked before plans named their step: a running plan of this step's kind
                job = plan.jobs[0] if plan is not None and plan.jobs else None
                this_step = (job is not None and getattr(job, "purpose", None) == PLAN_PURPOSE[adapter]
                             and plan.state not in TERMINAL_PLAN_STATES)
            if plan is not None and this_step:
                # only a fix occupies a Bot; a review keeps the Bot of an earlier fix in its context
                fixing = self._adapter(task["tool"]) == "fixer_bot"
                task.update(plan_id=plan_id, bot=task["context"].get("loop_bot") if fixing else None,
                            stage=task["context"].get("loop_plan_stage"))
                with self._mutex:
                    self._inflight[task["run_id"]] = task
            else:
                scenario_runs.release(self.coordinator, task["run_id"], task["claim_token"],
                                      "the controller restarted before this step finished")

    # -- progress --------------------------------------------------------------
    def _poll(self) -> int:
        changed = 0
        with self._mutex:
            tasks = list(self._inflight.values())
        for task in tasks:
            if "future" in task:
                if task["future"].done():
                    with self._mutex:
                        self._inflight.pop(task["run_id"], None)
                    changed += 1
                continue
            plan = self.coordinator.plan(task["plan_id"])
            if plan is not None and plan.state not in TERMINAL_PLAN_STATES:
                continue
            with self._mutex:
                self._inflight.pop(task["run_id"], None)
            if task.get("stage") == "tests":
                self._after_tests(task)
                changed += 1
                continue
            try:
                if self._adapter(task["tool"]) == "fixer_bot":
                    ok, evidence, patch = loop_adapters.collect_fix(self.coordinator, task["plan_id"], task)
                else:
                    ok, evidence, patch = loop_adapters.collect_review(
                        self.coordinator, task["plan_id"], (task.get("context") or {}).get("head_sha"), task)
            except ConfigError as exc:
                ok, evidence, patch = False, {"plan_id": task["plan_id"], "error": str(exc)}, {}
            self._record_steps(task)
            if ok:
                self._machine_answered(task, evidence)
                self._finish(task, "ok", evidence, patch)
            elif evidence.get("question"):
                future = self._pool.submit(self._answer_question, task, evidence)
                with self._mutex:
                    self._inflight[task["run_id"]] = {**task, "future": future}
            elif evidence.get("transient"):
                self._retry_transient(task, str(evidence.get("error") or "the step did not succeed"), evidence)
            else:
                self._retry_or_fail(task, str(evidence.get("error") or "the step did not succeed"), evidence)
            changed += 1
        return changed

    def _after_tests(self, task: dict[str, Any]) -> None:
        """The fixer's tests ended: passed (or could not run), the run goes back to its review step
        for the review; failed, the failure is the round's report and goes to a fixer."""
        try:
            verdict, evidence, facts = loop_adapters.collect_tests(self.coordinator, task["plan_id"], task)
        except ConfigError as exc:
            verdict, evidence, facts = "not run", {"plan_id": task["plan_id"], "lane_tests_error": str(exc)}, {}
        cleared = {"lane_tests": None, "lane_temp_tests": None, "lane_wider_tests": None, "loop_plan_stage": None,
                   "lane_tests_result": {"verdict": verdict, "sha": evidence.get("tests_sha"),
                                         "plan_id": task["plan_id"], "older": evidence.get("older_failures"),
                                         "base": evidence.get("tests_base")}}
        if verdict == "failed":
            self._finish(task, "ok", evidence, {**facts, **cleared})
            return
        try:
            scenario_runs.attach(self.coordinator, task["run_id"], task["claim_token"], {**cleared, "loop_plan": None})
            scenario_runs.release(self.coordinator, task["run_id"], task["claim_token"],
                                  f"tests {verdict}; the review is next")
        except ConfigError:
            return   # no longer ours
        self._activity(task, f"tests {verdict}; the review is next", plan_id=task["plan_id"])

    def _record_steps(self, task: dict[str, Any]) -> None:
        """The steps the agent reported go on the step's task (its work order)."""
        steps = loop_adapters.reported_steps(self.coordinator, task["plan_id"])
        with self.coordinator._lock:
            work = task.get("work_task") or (task_ledger.by_source(
                self.coordinator.db, f"scenario:{task['run_id']}:{task['step_index']}") or {}).get("id")
            if work and steps:
                task_ledger.record_steps(self.coordinator.db, work, steps)
                self.coordinator.db.commit()

    def _capacity(self, adapter: str) -> int:
        limits = loop_adapters.settings().get("capacity", {})
        with self._mutex:
            used = sum(1 for t in self._inflight.values()
                       if self._adapter(t["tool"]) == adapter and t.get("stage") != "tests")
        return max(int(limits.get(adapter, 1)) - used, 0)

    def _lane_merge_running(self, scenario: Any, project: str) -> bool:
        with self._mutex:
            return any(self._adapter(t["tool"]) == "chief_merge" and t.get("scenario") == scenario.name
                       and t.get("project") == project and t.get("branch") != batch_branch.name(scenario)
                       for t in self._inflight.values())

    def _merge_allowed(self, candidate: dict[str, Any]) -> bool:
        scenario = self.coordinator.config.scenarios.get(candidate["scenario"])
        if not scenario or not scenario.integration_branch:
            return False
        if scenario.policy and not scenario.policy.merge_requires_trusted_integration:
            return True
        project, target = candidate["project"], scenario.integration_branch
        if batch_branch.enabled(scenario) and candidate["branch"] != batch_branch.name(scenario):
            # a lane merges into the batch branch whatever the integration branch's state, and
            # while the batch's landing only waits in the queue (it then lands the new tip:
            # batch_branch.note_lane); not while the landing runs or waits for the owner, when
            # the batch's tip must not move under it, nor when the batch can land: it lands before
            # the next stage starts (owner, 22 Dec 2026)
            landing = batch_branch.landing_run(self.coordinator, scenario, project)
            return (landing is None or landing["state"] == "QUEUED") and not self._can_land(scenario, project)
        if batch_branch.enabled(scenario) and self._lane_merge_running(scenario, project):
            return False   # the landing waits for a merge stage into the batch to finish
        if target in scenario_runs.active_subjects(self.coordinator, scenario.name, project):
            return False
        tip = self._integration_tip(project, target)
        trust = scenario_runs.trust(self.coordinator, scenario.name, project, target)
        missing_key = f"integration_missing:{scenario.name}:{project}"
        if tip is None:
            if trust["sha"] is None:
                return True   # the integration branch does not exist yet: the merge creates it
            # it existed and was deleted: never recreate it from the base branch (ported from
            # bot-integration); tell the owner once
            if trust["trusted"]:
                scenario_runs.set_trust(self.coordinator, scenario.name, project, target, trusted=False,
                                        sha=trust["sha"], reason="the integration branch was deleted")
            with self.coordinator._lock:
                if not conversation.state_get(self.coordinator.db, missing_key):
                    conversation.append(self.coordinator.db, project, "chief",
                                        f"**{target}** was deleted after the loop recorded it. Merges into it "
                                        "are stopped until it is restored and enrolled for review.")
                    conversation.state_set(self.coordinator.db, missing_key, "1")
                    self.coordinator.db.commit()
            return False
        with self.coordinator._lock:
            if conversation.state_get(self.coordinator.db, missing_key):
                conversation.state_set(self.coordinator.db, missing_key, "")
                self.coordinator.db.commit()
        if trust["sha"] is None:
            self._ask_for_baseline(scenario.name, project, target)
            return False
        return self._trusted_at_tip(scenario, project, target, tip)

    def _can_land(self, scenario: Any, project: str) -> bool:
        """The batch holds a lane and the integration branch is trusted at its tip with no run of its own."""
        target = scenario.integration_branch
        if (not batch_branch.lanes(self.coordinator, scenario, project)
                or not scenario_runs.trust(self.coordinator, scenario.name, project, target)["trusted"]
                or target in scenario_runs.active_subjects(self.coordinator, scenario.name, project)):
            return False
        tip = self._integration_tip(project, target)
        return tip is not None and self._trusted_at_tip(scenario, project, target, tip)

    def _trusted_at_tip(self, scenario: Any, project: str, target: str, tip: str) -> bool:
        """The integration branch is trusted at its tip.  A tip moved outside the loop since it was
        trusted is trusted again when whoever pushed it reviews their own work, and is otherwise
        queued for review first.  Lane merges and the batch landing both ask here (11 Dec 2026:
        the landing compared the trusted commit with the tip alone, so after a push from outside
        the loop the batch never landed and its lanes' records stayed pending)."""
        trust = scenario_runs.trust(self.coordinator, scenario.name, project, target)
        if trust["trusted"] and trust["sha"] == tip:
            return True
        if trust["trusted"] and scenario.policy and not scenario.policy.review_outside_pushes:
            # it moved outside the loop, and whoever pushed it reviews their own work (owner,
            # 10 Dec 2026): the new tip is trusted and merges go on; the loop reviews its own merges
            scenario_runs.set_trust(self.coordinator, scenario.name, project, target, trusted=True,
                                    sha=tip, reason="changed outside the loop; reviewed by whoever pushed it")
            return True
        if trust["trusted"]:
            # it moved outside the loop since it was trusted: review what arrived first
            scenario_runs.set_trust(self.coordinator, scenario.name, project, target, trusted=False,
                                    sha=trust["sha"], reason="changed outside the loop since it was trusted")
            if scenario.policy and scenario.policy.integration_start_event:
                scenario_runs.enqueue(self.coordinator, scenario.name, project, target, sha=tip,
                                      start_event=scenario.policy.integration_start_event,
                                      context={"enrolled_by": "loop driver: integration branch moved",
                                               "review_base": trust["sha"]})
        return False

    def _integration_tip(self, project: str, branch: str) -> str | None:
        """The integration branch's remote tip, fetched at most once a minute per project."""
        repo = loop_git.local_checkout(self.coordinator.config, project)
        if time.monotonic() - self._fetched.get(project, 0) > 60:
            loop_git.fetch(repo)
            self._fetched[project] = time.monotonic()
        return loop_git.remote_sha(repo, branch)

    def _ask_for_baseline(self, scenario: str, project: str, branch: str) -> None:
        """Ask the owner once to trust the integration branch's current commit as the start."""
        key = f"baseline_asked:{scenario}:{project}"
        with self.coordinator._lock:
            if conversation.state_get(self.coordinator.db, key):
                return
            conversation.append(
                self.coordinator.db, project, "decision",
                f"**{branch}** has never been reviewed in the {scenario.replace('_', ' ')}, so nothing can "
                f"merge into it yet. Trust its current commit as the starting point? Everything merged "
                f"after it will be reviewed.",
                decision={"options": [
                    {"id": "yes", "label": "Trust the current commit",
                     "action": {"type": "trust_integration", "routine": scenario, "branch": branch}},
                    {"id": "no", "label": "Review it first",
                     "action": {"type": "enrol_branch", "routine": scenario, "branch": branch}},
                ]},
            )
            conversation.state_set(self.coordinator.db, key, "1")
            self.coordinator.db.commit()

    def _free_bot(self, project: str, scenario: str | None = None, prefer_machine: str = "") -> str | None:
        config = self.coordinator.config
        busy = self.busy_bots()
        definition = config.scenarios.get(scenario or "")
        if definition and definition.max_fixers:
            with self._mutex:
                fixing = sum(1 for t in self._inflight.values()
                             if t.get("bot") and t.get("scenario") == scenario)
            if fixing >= definition.max_fixers:
                return None
        eligible = [
            name for name, op in sorted(config.operators.items())
            if name not in busy and roles.can_fix(config, op) and op.machine in config.machines
            and config.machines[op.machine].enabled and not self._is_set_aside(op.machine)
            and config.checkout(config.machines[op.machine], project)
        ]
        if not eligible:
            return None
        # a Bot with a harness no provider limit holds comes first, then the round-robin order
        # then the Bot whose machine holds the run's earlier conversation, so it can go on with it
        return min(eligible, key=lambda name: (
            not harness_limits.has_free_harness(config, config.operators[name]),
            config.operators[name].machine != prefer_machine if prefer_machine else False,
            self._bot_turns.get(name, 0)))

    def _fixer_has_free_harness(self, task: dict[str, Any]) -> bool:
        config = self.coordinator.config
        return any(
            roles.can_fix(config, op) and op.machine in config.machines and config.machines[op.machine].enabled
            and config.checkout(config.machines[op.machine], task["project"])
            and harness_limits.has_free_harness(config, op)
            for op in config.operators.values())

    def _start_new(self, adapters: frozenset[str] | None = None) -> int:
        """Start the steps their tools can take now (only those of ``adapters`` when given)."""
        started = 0
        config = self.coordinator.config
        tools = {step.tool for s in config.scenarios.values() if s.enabled for step in s.steps.values()}
        for tool in sorted(tools):
            adapter = self._adapter(tool)
            if adapter not in KNOWN_ADAPTERS or (adapters is not None and adapter not in adapters):
                continue
            while True:
                free = adapter == "fixer_bot" or self._capacity(adapter) > 0
                # a review step's tests take no review capacity (_launch), so they start while the
                # reviewer is busy and a failure goes back to a fixer at once (11 Dec 2026: tests
                # started a median 3.5 hours after the push, when the branch reached the front of
                # the review queue; 13 of 45 then failed)
                if not free and adapter != "gpt_bridge":
                    break
                # integration-branch steps come first: scenario_runs.claim orders them first
                task = scenario_runs.claim(
                    self.coordinator, tool, accept=self._acceptor(adapter, tests_only=not free),
                    priority=self._priority,
                    max_wait_seconds=60 * float(loop_adapters.settings().get("max_queue_wait_minutes", 0)))
                if task is None:
                    break
                self._launch(adapter, task)
                started += 1
        return started

    def _acceptor(self, adapter: str, tests_only: bool = False):
        def accept(candidate: dict[str, Any]) -> bool:
            if self._cooldown.get(candidate["run_id"], 0) > time.monotonic():
                return False
            context = scenario_runs.get(self.coordinator, candidate["run_id"])["context"] or {}
            if loop_yield.behind(context):
                return False   # set aside behind the queue until its queue item's turn
            if tests_only and not loop_adapters.tests_due({"context": context}):
                return False   # the reviewer is busy: only a run whose tests are due starts now
            held = context.get("hold_until")
            if held and datetime.fromisoformat(held) > datetime.now(timezone.utc) and not self._hold_bypassed(
                    adapter, candidate):
                return False   # a provider limit that ends at a known time, and no other harness is free
            if adapter == "chief_merge":
                return self._merge_allowed(candidate)
            if adapter == "fixer_bot":
                return self._free_bot(candidate["project"], candidate.get("scenario")) is not None
            return True
        return accept

    def _hold_bypassed(self, adapter: str, candidate: dict[str, Any]) -> bool:
        """A run held by a provider limit may still go when a harness no limit holds can take it:
        the limits are recorded per machine and harness (harness_limits.py), the hold on the run
        only for the harness that refused."""
        config = self.coordinator.config
        if adapter == "fixer_bot":
            bot = self._free_bot(candidate["project"], candidate.get("scenario"))
            return bot is not None and harness_limits.has_free_harness(config, config.operators[bot])
        if adapter in ("chief_of_staff", "chief_merge"):
            return any(not harness_limits.limited(config, harness_limits.CONTROLLER, name)
                       for name in harness_limits.chief_agents(config))
        return False

    def _challenge_limits(self) -> None:
        """Every ``limit_challenge_seconds``, while a routine is on and work waits, the provider
        limits noted that long ago are offered one retry per resource
        (harness_limits.challenge; owner, 2 Dec 2026)."""
        db = self.coordinator.db
        with self.coordinator._lock:
            on = any(s.enabled and routines.is_on(db, s.name) for s in self.coordinator.config.scenarios.values())
            if not on:
                return
            active = db.execute(
                "SELECT state, machine, agent, purpose FROM jobs WHERE state IN ('QUEUED','RUNNING')"
            ).fetchall()
            waiting = any(row["state"] == "QUEUED" and row["purpose"] in ("fix", "implement") for row in active)
            if not waiting and not scenario_runs.held(self.coordinator) and not db.execute(
                    "SELECT 1 FROM work_tasks WHERE state = 'QUEUED' AND source_key GLOB 'change:*' LIMIT 1").fetchone():
                return
            busy = tuple((row["machine"], row["agent"]) for row in active if row["state"] == "RUNNING")
            every = harness_limits.challenge_interval()
            due = harness_limits.challenge(self.coordinator.config, every, busy)
            if not due:
                return
            events.record(db, "provider_limits_challenged", limits=due, released=[])
            db.commit()

    def _is_set_aside(self, machine: str) -> bool:
        return self._set_aside.get(machine, 0) > time.monotonic()

    def _fault_machine(self, task: dict[str, Any], evidence: dict[str, Any]) -> str | None:
        bot = evidence.get("bot") or (task.get("context") or {}).get("loop_bot")
        operator = self.coordinator.config.operators.get(bot or "")
        return operator.machine if operator and self._adapter(task["tool"]) == "fixer_bot" else None

    def _machine_answered(self, task: dict[str, Any], evidence: dict[str, Any]) -> None:
        machine = self._fault_machine(task, evidence)
        if machine:
            self._machine_faults.pop(machine, None)

    def _machine_failed(self, task: dict[str, Any], evidence: dict[str, Any]) -> None:
        """One more job its machine did not receive; at machine_fault_limit in a row it is set aside."""
        machine = self._fault_machine(task, evidence)
        if not machine:
            return
        cfg = loop_adapters.settings()
        self._machine_faults[machine] = self._machine_faults.get(machine, 0) + 1
        if self._machine_faults[machine] < int(cfg.get("machine_fault_limit", 3)) or self._is_set_aside(machine):
            return
        seconds = float(cfg.get("machine_set_aside_seconds", 900))
        self._set_aside[machine] = time.monotonic() + seconds
        self._machine_faults[machine] = 0
        with self.coordinator._lock:
            events.record(self.coordinator.db, "machine_set_aside", machine=machine, repository=task["project"],
                          reason=str(evidence.get("transient") or "")[:300], minutes=int(seconds // 60))
            self.coordinator.db.commit()
        self._say(task, f"{machine} failed to receive {cfg.get('machine_fault_limit', 3)} jobs in a row "
                        f"({str(evidence.get('transient') or '')[:200]}). I am giving its Bots no fixes for "
                        f"{int(seconds // 60)} minutes; their work goes to the other machines.")

    def _land_batches(self) -> None:
        """A merge batch lands when the integration branch is trusted at its tip and no merge stage
        into the batch is running (batch_branch.py)."""
        config = self.coordinator.config
        for scenario in config.scenarios.values():
            if not (scenario.enabled and batch_branch.enabled(scenario)):
                continue
            merge_steps = {e for e, st in scenario.steps.items() if self._adapter(st.tool) == "chief_merge"}
            for project in scenario.projects:
                target = scenario.integration_branch
                if not batch_branch.should_land(self.coordinator, scenario, project, merge_steps=merge_steps,
                                                trusted_at_tip=self._can_land(scenario, project)):
                    continue
                try:
                    run = batch_branch.enqueue_landing(self.coordinator, scenario, project, sorted(merge_steps)[0])
                except ConfigError as exc:
                    logging.getLogger(__name__).warning("the merge batch of %s could not land: %s", scenario.name, exc)
                    continue
                self._activity({"project": project, "branch": batch_branch.name(scenario),
                                "scenario": scenario.name, "run_id": run["id"], "event": "merge_batch",
                                "tool": "chief_merge"},
                               f"the merge batch lands in {target}: "
                               f"{', '.join(batch_branch.lanes(self.coordinator, scenario, project))}")

    def _retry_or_fail(self, task: dict[str, Any], reason: str, evidence: dict[str, Any] | None = None) -> None:
        """A passing failure is retried after the pause; after max_attempts the step fails."""
        key = f"attempts:{task['event']}"
        attempts = int((task.get("context") or {}).get(key, 0)) + 1
        limit = int(loop_adapters.settings().get("max_attempts", 3))
        # only a fix that ran out of time hands its saved work on; other failures do not
        carried = (evidence or {}).get("wip") if (evidence or {}).get("timed_out") else None
        if attempts >= limit:
            final = {**(evidence or {}), "error": f"{reason} (after {attempts} attempts)"}
            if self._adapter(task["tool"]) in ADAPTER_OUTCOMES:
                # the stopped run keeps the last attempt's saved work for when it is resumed
                self._finish(task, "fail", final, {key: attempts, "resume_from": carried} if carried else None)
            elif "unclear" in (task.get("outcomes") or {}):
                self._finish(task, "unclear", final, literal=True)   # waits for the owner
            else:
                self._release(task, final["error"])
            return
        try:
            scenario_runs.attach(self.coordinator, task["run_id"], task["claim_token"],
                                 {key: attempts, "resume_from": carried})
        except ConfigError:
            return   # no longer ours
        self._release(task, f"{reason}; trying again later (attempt {attempts} of {limit})")

    def _answer_question(self, task: dict[str, Any], evidence: dict[str, Any]) -> None:
        """The fixer held its fix and asked: the Chief of Staff answers, or the owner is asked."""
        try:
            cfg = loop_adapters.settings()
            # named when read, also after the Bot has left the team
            bot_name = team_names.bot_token(evidence["bot"]) if evidence.get("bot") else "The fixer"
            question = str(evidence["question"])
            key = f"questions:{task['event']}"
            asked = int((task.get("context") or {}).get(key, 0)) + 1
            try:
                verdict = loop_questions.ask_chief(self.coordinator, task, bot_name, question, attempt=asked)
            except ConfigError as exc:
                verdict = {"answer": "", "options": [], "needs_owner": True,
                           "reason": f"The Chief of Staff could not answer: {exc}."}
            if asked > int(cfg.get("max_fixer_questions", 3)):
                verdict = {**verdict, "needs_owner": True,
                           "reason": f"This step has already been answered {asked - 1} times."}
            facts = {key: asked, "resume_from": evidence.get("wip"),
                     "fixer_question": {"question": question, "plan_id": evidence.get("plan_id"), "chief": verdict}}
            with self.coordinator._lock:   # the branch history shows every question and its answer
                events.record(self.coordinator.db, "fixer_question", plan_id=evidence.get("plan_id"),
                              repository=task["project"], branch=task["branch"], operator=evidence.get("bot"),
                              scenario=task["scenario"], run_id=task["run_id"], question=question[-2000:],
                              answer=verdict.get("answer", ""), confidence=verdict.get("confidence", ""),
                              change=verdict.get("change", ""), reason=verdict.get("reason", ""),
                              needs_owner=verdict["needs_owner"], options=verdict.get("options", []))
                # the question ledger (owner, 22 Nov 2026): the Bot's question and who answers it
                ledger = qa_ledger.ask(self.coordinator.db, task["project"], task["branch"], task["run_id"],
                                       evidence.get("bot") or "bot", loop_questions.asked(question))
                if verdict["needs_owner"]:
                    qa_ledger.note(self.coordinator.db, ledger, qa_ledger.CHIEF,
                                   verdict.get("reason") or "Sent to the owner.")
                    verdict = {**verdict, "ledger": ledger}   # the card carries it (ask_owner)
                else:   # with the Chief's grounds (the documents or the owner's earlier answer)
                    qa_ledger.answer(self.coordinator.db, ledger, qa_ledger.CHIEF, verdict["answer"])
                    if verdict.get("reason"):
                        qa_ledger.note(self.coordinator.db, ledger, qa_ledger.CHIEF, verdict["reason"])
                self.coordinator.db.commit()
            if not verdict["needs_owner"]:
                facts["fixer_answer"] = {"question": question, "answer": verdict["answer"],
                                         "by": "chief"}   # named when shown: a rename follows
                scenario_runs.attach(self.coordinator, task["run_id"], task["claim_token"], facts)
                self._say(task, f"{bot_name} stopped on **{task['branch']}** with a question; I answered from "
                                f"the project's documents: {verdict['answer'][:600]}")
                self._release(task, "the Chief of Staff answered the fixer's question", pause=0.0)
            else:
                scenario_runs.attach(self.coordinator, task["run_id"], task["claim_token"], facts)
                loop_questions.ask_owner(self.coordinator, task, bot_name, question, verdict)
                scenario_runs.pause(self.coordinator, task["run_id"], task["claim_token"],
                                    "waiting for the owner to answer the fixer's question")
                if self._park(task, bot_name, verdict, evidence):
                    self._activity(task, loop_adapters.settings()["parked"]["activity"])
                else:
                    self._activity(task, "waiting for the owner to answer the fixer's question")
        except ConfigError as exc:
            self._release(task, f"the fixer's question could not be handled: {exc}")
        except Exception as exc:  # pragma: no cover - a thread must never die silently
            self._release(task, f"{type(exc).__name__}: {exc}")

    def _park(self, task: dict[str, Any], bot_name: str, verdict: dict[str, Any],
              evidence: dict[str, Any]) -> bool:
        """The integration branch's question waits for the owner without holding the merges
        (owner, 21 Nov 2026, Q11; :mod:`tessallite_bot.loop_parking`).  Only when its records are
        known and the branch is still at the commit the fixer was given; False leaves the run
        paused as before."""
        scenario = self.coordinator.config.scenarios.get(task["scenario"])
        if not loop_parking.enabled() or not scenario or task["branch"] != scenario.integration_branch:
            return False
        carried = loop_adapters.carried_records(self.coordinator, task)
        if carried is None:
            return False   # the tracker cannot be read: nothing would carry the findings
        records = sorted({r["issue_id"] for r in carried} | set((task["context"].get("hub_records") or {}).values()))
        self._fetched.pop(task["project"], None)
        tip = self._integration_tip(task["project"], task["branch"])
        if not records or tip is None or tip != task["context"].get("head_sha"):
            return False
        loop_parking.park(self.coordinator, task, records=records, tip=tip,
                          bot_name=bot_name, verdict=verdict, resume_from=evidence.get("wip"))
        return True

    def _fix_open_findings(self, task: dict[str, Any], scenario: Any, evidence: dict[str, Any]) -> None:
        """Trusted with open findings (owner, 5 Dec 2026): only CRITICAL and HIGH block the merges,
        and every other finding is addressed in the next fixes.  A waiting batch lands first (its
        run's fixes carry the findings); otherwise one fix round runs now on the review just read,
        and landings wait for its review, so no unreviewed commit is trusted."""
        if batch_branch.enabled(scenario) and batch_branch.lanes(self.coordinator, scenario, task["project"]):
            return
        policy = scenario.policy
        counts = evidence.get("counts") or {}
        minor = sum(int(counts.get(s, 0) or 0) for s in policy.minor_severities)
        carried = loop_adapters.carried_records(self.coordinator, task) or []
        if not minor and not carried:
            return
        cfg = loop_adapters.settings()
        context = task["context"]
        head = context.get("head_sha")
        target = scenario.integration_branch
        # the integration branch's fix step: the fixer step whose push leads to its review
        fix_step = next((step.event for step in scenario.steps.values() if self._adapter(step.tool) == "fixer_bot"
                         and policy.integration_start_event in step.outcomes.values()), None)
        if not fix_step or target in scenario_runs.active_subjects(self.coordinator, scenario.name, task["project"]):
            return
        scenario_runs.set_trust(self.coordinator, scenario.name, task["project"], target, trusted=False,
                                sha=head, reason=cfg["prompts"]["minor_round_reason"].format(count=minor + len(carried)))
        scenario_runs.enqueue(self.coordinator, scenario.name, task["project"], target, sha=head,
                              start_event=fix_step,
                              context={"enrolled_by": cfg["prompts"]["minor_round_enrolled"], "head_sha": head,
                                       "report_path": context.get("report_path"), "counts": counts,
                                       "hub_records": context.get("hub_records") or {},
                                       "batch_branches": list(context.get("batch_branches") or [])})

    def _say(self, task: dict[str, Any], text: str) -> None:
        with self.coordinator._lock:
            conversation.append(self.coordinator.db, task["project"], "chief", text)
            self.coordinator.db.commit()

    def _priority(self, context: dict[str, Any]) -> int:
        """Fix cycles already spent: the more, the sooner; it restarts every N cycles."""
        every = max(1, int(loop_adapters.settings().get("priority_reset_after_cycles", 5)))
        return int(context.get("cycles", 0) or 0) % every

    def _close_fixed(self, task: dict[str, Any], subject: str, note: str, *, open_too: bool = False,
                     keep: frozenset[str] = frozenset(), **values: str) -> None:
        """The branch's records a fixer marked pending verification are verified now (a merge with
        its gate passed, or a trusted review): they are closed in the tracker.  A lane's merge also
        closes its OPEN records but its last review's (``open_too``, ``keep``)."""
        issue_hub.close_fixed_later(self.coordinator, task["project"], subject,
                                    issue_hub._settings()[note].format(**values), open_too=open_too, keep=keep)

    def _decide_by_policy(self, task: dict[str, Any], why: str) -> bool:
        """The Chief of Staff's model is unavailable: apply the routine's rules when they leave
        one outcome (data/loop_prompts.toml policy_decides_when_chief_unavailable)."""
        if not loop_adapters.settings().get("policy_decides_when_chief_unavailable", False):
            return False
        scenario = self.coordinator.config.scenarios[task["scenario"]]
        try:
            counts = loop_adapters.measured_counts(task)
        except ConfigError:
            return False
        outcome = loop_adapters.policy_outcome(scenario.policy, list(task["outcomes"]), counts)
        if outcome is None:
            return False
        reason = (f"Decided by the routine's rules ({outcome}); the Chief of Staff was unavailable: "
                  f"{why[:200]}")
        evidence = {"decision": outcome, "final": outcome, "reason": reason, "counts": counts,
                    "decided_by": "policy"}
        self._finish(task, outcome, evidence, {"decision": evidence, "hold_until": None}, literal=True)
        return True

    def _retry_transient(self, task: dict[str, Any], reason: str, evidence: dict[str, Any]) -> None:
        """A provider or machine error is not the step's fault: own budget, a pause, work carried on."""
        cfg = loop_adapters.settings()
        key = f"transient:{task['event']}"
        # the attempt's own saved work, or else the work the run already carried: a refused attempt
        # that saved nothing must not drop it (6 Dec 2026: two and a half hours of integration-work
        # fixes were lost after an attempt that never started)
        carried = evidence.get("wip") or (task.get("context") or {}).get("resume_from")
        kind = "machine error" if evidence.get("machine_fault") else "provider error"
        if (evidence.get("harness") and not evidence.get("machine_fault")
                and self._adapter(task["tool"]) == "fixer_bot" and self._fixer_has_free_harness(task)):
            # another harness is free: no wait for the limit, and no attempt used
            try:
                scenario_runs.attach(self.coordinator, task["run_id"], task["claim_token"],
                                     {"resume_from": carried})
            except ConfigError:
                return
            self._release(task, f"{kind}: {evidence['transient']}; {evidence['harness']} is limited, "
                                "trying again on another harness",
                          pause=float(cfg.get("harness_switch_retry_seconds", 60)))
            return
        until = evidence.get("retry_at")
        if until and datetime.fromisoformat(until) > datetime.now(timezone.utc):
            # the provider named when its limit ends: wait for it, without using a retry; the
            # hold is kept on the run, so a restart does not try again before then
            try:
                scenario_runs.attach(self.coordinator, task["run_id"], task["claim_token"],
                                     {"hold_until": until, "resume_from": carried})
            except ConfigError:
                return
            # the acceptor checks the hold, and lets the run go early when another harness is free
            self._release(task, f"{kind}: {evidence['transient']}; held until {until[:16]}",
                          pause=float(cfg.get("harness_switch_retry_seconds", 60)))
            return
        if evidence.get("machine_fault"):
            # the machine's fault: no retry of the branch is used, and a failing machine is set aside
            self._machine_failed(task, evidence)
            try:
                scenario_runs.attach(self.coordinator, task["run_id"], task["claim_token"],
                                     {"resume_from": carried})
            except ConfigError:
                return
            self._release(task, f"{kind}: {evidence['transient']}; trying again on a machine that answers",
                          pause=float(cfg.get("machine_retry_after_seconds", 300)))
            return
        count = int((task.get("context") or {}).get(key, 0)) + 1
        limit = int(cfg.get("max_transient_attempts", 6))
        if count > limit:
            self._retry_or_fail(task, f"{reason} ({kind} {limit} times: {evidence['transient']})", evidence)
            return
        try:
            scenario_runs.attach(self.coordinator, task["run_id"], task["claim_token"],
                                 {key: count, "resume_from": carried})
        except ConfigError:
            return   # no longer ours
        kept = "; its unfinished work is kept for the next attempt" if carried else ""
        pause = cfg.get("transient_retry_after_seconds", 1800)
        self._release(task, f"{kind}: {evidence['transient']}{kept}; trying again later "
                            f"({kind} {count} of {limit})", pause=float(pause))

    def _release(self, task: dict[str, Any], reason: str, pause: float | None = None) -> None:
        """Back to the queue, not retried before the configured pause (no rapid re-runs)."""
        if pause is None:
            pause = float(loop_adapters.settings().get("retry_after_seconds", 600))
        self._cooldown[task["run_id"]] = time.monotonic() + pause
        scenario_runs.release(self.coordinator, task["run_id"], task["claim_token"], reason)
        self._activity(task, f"{task['tool']} postponed: {reason}")

    def _launch(self, adapter: str, task: dict[str, Any]) -> None:
        try:
            if adapter == "gpt_bridge" and loop_adapters.tests_due(task):
                # the fixer's tests run first; the review starts only when they pass (owner, 6 Dec
                # 2026); the test run does not take the review's place under its capacity
                plan_id, facts = loop_adapters.start_tests(self.coordinator, task)
                self._track_plan(task, plan_id, {**facts, "loop_bot": None}, stage="tests")
                self._activity(task, f"tests started as plan {plan_id}; the review follows when they pass",
                               plan_id=plan_id)
            elif adapter == "gpt_bridge":
                plan_id, facts = loop_adapters.start_review(self.coordinator, task)
                self._track_plan(task, plan_id, {**facts, "loop_bot": None})   # no Bot works on a review
                self._activity(task, f"review started as plan {plan_id}", plan_id=plan_id)
            elif adapter == "fixer_bot":
                bot = self._free_bot(task["project"], task["scenario"],
                                     prefer_machine=str((task["context"].get("resume_from") or {}).get("machine") or ""))
                if bot is None:
                    self._release(task, "no free fixer Bot")
                    return
                self._bot_turns[bot] = max(self._bot_turns.values(), default=0) + 1
                plan_id, base = loop_adapters.start_fix(self.coordinator, task, bot)
                self._track_plan(task, plan_id, {"loop_bot": bot, **base}, bot=bot)
                self._activity(task, f"fix started as plan {plan_id}", plan_id=plan_id, bot=bot)
            elif adapter == "chief_merge" and len(stage := self._merge_stage(task)) > 1:
                future = self._pool.submit(self._run_stage, stage)
                with self._mutex:
                    for member in stage:
                        self._inflight[member["run_id"]] = {**member, "future": future}
                for member in stage:
                    self._activity(member, f"{member['tool']} started in a merge stage of {len(stage)} lanes: "
                                           f"{', '.join(m['branch'] for m in stage)}")
            else:
                future = self._pool.submit(self._run_threaded, adapter, task)
                with self._mutex:
                    self._inflight[task["run_id"]] = {**task, "future": future}
                self._activity(task, f"{task['tool']} started")
        except ConfigError as exc:
            # a step that cannot start (fetch failure, missing branch, no checkout) is retried
            # after the pause, and fails only when it keeps failing
            self._retry_or_fail(task, str(exc))
        except Exception as exc:   # noqa: BLE001 - a fault in the software itself
            # the claim must not stay held with nothing running: the run would sit in RUNNING
            # and its tool's capacity would count nothing, so the next run would be claimed too
            logging.getLogger(__name__).exception("step %s of run %s could not start", task["event"], task["run_id"])
            self._release(task, f"the step could not start: {exc.__class__.__name__}: {exc}")

    def _merge_stage(self, task: dict[str, Any]) -> list[dict[str, Any]]:
        """A lane's merge into the batch branch takes with it every other lane waiting at a merge
        step at this moment, up to ``merge_stage_lanes`` lanes: they merge together, pushed lane by
        lane, with one gate (owner, 6 and 8 Dec 2026).  The rest wait for the next stage: a
        lane counts as merged only when its stage ends (owner, 22 Dec 2026: a 25-lane stage held
        finished lanes for a day)."""
        scenario = self.coordinator.config.scenarios.get(task["scenario"])
        if not scenario or not batch_branch.enabled(scenario) or task["branch"] == batch_branch.name(scenario):
            return [task]
        accept = self._acceptor("chief_merge")

        def companion(candidate: dict[str, Any]) -> bool:
            if candidate["scenario"] != task["scenario"] or candidate["project"] != task["project"]:
                return False
            if candidate["branch"] == batch_branch.name(scenario):
                return False
            return accept(candidate)

        stage = [task]
        limit = int(loop_adapters.settings().get("merge_stage_lanes") or 0)   # 0: no limit
        merge_tools = {st.tool for st in scenario.steps.values() if self._adapter(st.tool) == "chief_merge"}
        for tool in sorted(merge_tools):
            while (not limit or len(stage) < limit) and (
                    more := scenario_runs.claim(self.coordinator, tool, project=task["project"], accept=companion)):
                stage.append(more)
        return stage

    def _run_stage(self, stage: list[dict[str, Any]]) -> None:
        # a lane that leaves the stage unpushed moves on at once (a fixer, the owner, a retry);
        # its outcome is applied once, never again when the stage ends
        applied: set[int] = set()

        def decided(task: dict[str, Any], outcome: Any) -> None:
            applied.add(task["run_id"])
            self._apply_merge(task, outcome)

        try:
            results = chief_merge.attend_stage(self.coordinator, stage, on_decided=decided)
        except ConfigError as exc:   # the stage could not start: every lane is retried as one would be
            results = {t["run_id"]: exc for t in stage}
        except Exception as exc:  # pragma: no cover - a thread must never die silently
            for task in stage:
                if task["run_id"] not in applied:
                    self._release(task, f"{type(exc).__name__}: {exc}")
            return
        for task in stage:
            if task["run_id"] not in applied:
                self._apply_merge(task, results.get(task["run_id"],
                                                    ConfigError("the merge stage gave this lane no outcome")))

    def _apply_merge(self, task: dict[str, Any], result: Any) -> None:
        """What a merge attempt's outcome does to its run: evidence, or the exception it raised."""
        try:
            if isinstance(result, BaseException):
                raise result
            evidence = result
            if evidence.get("owner_decision"):
                merge_owner.ask_files(self.coordinator, task, evidence)
                self._activity(task, "waiting for the owner to decide the merge conflict")
                return
            if evidence.get("merge_tests_failed"):
                # the whole suites of what it changes failed on the merged commit: the lane was not
                # merged and goes to a fixer with the failure as its report (owner, 15 Dec 2026)
                facts = evidence.pop("fix_facts", None) or {}
                self._finish(task, merge_owner.CHANGE_OUTCOME, evidence,
                             {**facts, "merge_question": None, "merge_resolutions": None, "merge_saved": None,
                              "merge_flag": None, "merge_accepted": None, "merge_fix": None,
                              "merge_guidance": None}, literal=True)
                return
            # untrust the integration branch and queue its review before the merge step is
            # recorded done, so a crash in between can never leave it trusted
            self._after_outcome(task, ADAPTER_OUTCOMES["chief_merge"][0], evidence, {})
            self._finish(task, "ok", evidence, {"merged_sha": evidence["merged_sha"],
                                                "merge_resolutions": None, "merge_question": None,
                                                "merge_saved": None, "merge_accepted": None,
                                                "merge_flag": None, "merge_fix": None,
                                                "merge_guidance": None},
                         handled=True)
        except loop_adapters.ProviderError as exc:
            moment = loop_adapters.retry_at(exc.line)
            self._retry_transient(task, str(exc), {"transient": exc.line,
                                                   "retry_at": moment.isoformat() if moment else None})
        except loop_git.BranchMoved as exc:
            # new commits since the run recorded the branch: the routine starts again for
            # them alone (a review reads only what is new), never the whole branch
            definition = self.coordinator.config.scenarios[task["scenario"]]
            scenario_runs.restart(self.coordinator, task["run_id"], task["claim_token"], str(exc),
                                  definition.start_event, {
                                      "review_base": task["context"].get("head_sha"),
                                      "previous_report": task["context"].get("report_path")})
        except ConfigError as exc:
            self._retry_or_fail(task, str(exc))
        except Exception as exc:  # pragma: no cover - a thread must never die silently
            self._release(task, f"{type(exc).__name__}: {exc}")

    def _track_plan(self, task: dict[str, Any], plan_id: str, facts: dict[str, Any], bot: str | None = None,
                    stage: str | None = None) -> None:
        # the plan is this step's: a restart reattaches it only while the run is still at this step
        mine = {"loop_plan": plan_id, "loop_plan_step": task.get("step_index"), "loop_plan_stage": stage, **facts}
        scenario_runs.attach(self.coordinator, task["run_id"], task["claim_token"], mine)
        task["context"].update(mine)
        with self._mutex:
            self._inflight[task["run_id"]] = {**task, "plan_id": plan_id, "bot": bot, "stage": stage}

    def _run_threaded(self, adapter: str, task: dict[str, Any]) -> None:
        try:
            if adapter == "chief_of_staff":
                outcome, evidence = loop_adapters.decide(self.coordinator, task)
                patch = evidence.pop("patch", None) or {}
                card = evidence.get("owner_card")
                # an earlier run's standing review: the next steps act on it
                carried = {k: v for k, v in (evidence.pop("carried", None) or {}).items() if v is not None}
                self._finish(task, outcome, evidence, {"decision": evidence, **carried, **patch}, literal=True)
                if card:   # the Chief asks the owner (or the backstop does): the run waits for the choice
                    loop_questions.ask_decision(self.coordinator, task, card, evidence.get("report"))
            else:
                try:
                    result: Any = chief_merge.attend(self.coordinator, task)
                except ConfigError as exc:   # ProviderError and BranchMoved included
                    result = exc
                self._apply_merge(task, result)
        except loop_adapters.ProviderError as exc:
            if self._decide_by_policy(task, exc.line):
                return
            moment = loop_adapters.retry_at(exc.line)
            self._retry_transient(task, str(exc), {"transient": exc.line,
                                                   "retry_at": moment.isoformat() if moment else None})
        except ConfigError as exc:
            self._retry_or_fail(task, str(exc))
        except Exception as exc:  # pragma: no cover - a thread must never die silently
            self._release(task, f"{type(exc).__name__}: {exc}")
