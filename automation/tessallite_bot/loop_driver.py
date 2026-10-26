"""Runs enabled scenarios: claims queued steps, hands them to adapters, records outcomes.

The driver is generic.  What happens, in which order and under which rules is
the scenario's configuration; the driver only knows the four adapter contracts
(see :mod:`tessallite_bot.loop_adapters`) and the capacity in data/loop_prompts.toml.

* Review and fixer steps become coordinator plans; the driver polls them.
* Decision and merge steps run in worker threads, so the scheduler never waits.
* A restart resumes claimed review/fix steps from their recorded plan id and
  returns interrupted decision/merge steps to the queue.
* The integration branch is gated by its recorded trust: no merge while it is
  untrusted, and a merge makes it untrusted and queues its own review.
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

from . import events, loop_adapters, scenario_runs
from .models import ConfigError
from .tool_registry import ADAPTER_OUTCOMES

if TYPE_CHECKING:
    from .coordinator import Coordinator

KNOWN_ADAPTERS = ("gpt_bridge", "fixer_bot", "chief_of_staff", "git_merge")
TERMINAL_PLAN_STATES = {"DONE", "FAILED", "BLOCKED", "STOPPED"}


class LoopDriver:
    def __init__(self, coordinator: "Coordinator") -> None:
        self.coordinator = coordinator
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="scenario-loop")
        self._mutex = threading.Lock()
        self._inflight: dict[int, dict[str, Any]] = {}   # run_id -> task (+ plan_id / future / bot)
        self._recovered = False
        self._bot_turns: dict[str, int] = {}             # round robin across fixer Bots
        self._cooldown: dict[int, float] = {}            # run_id -> monotonic time it may run again

    # -- public ------------------------------------------------------------
    def tick(self) -> int:
        """One pass; returns the number of steps started or finished."""
        if not any(s.enabled for s in self.coordinator.config.scenarios.values()):
            return 0
        if not self._recovered:
            self._recover()
            self._recovered = True
        changed = self._poll()
        changed += self._start_new()
        return changed

    def busy_bots(self) -> set[str]:
        with self._mutex:
            return {t["bot"] for t in self._inflight.values() if t.get("bot")}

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
                patch: dict[str, Any] | None = None, *, literal: bool = False) -> None:
        """Complete a step.  Adapters report 'ok'/'fail'; decisions report a declared outcome."""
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
        if self._adapter(task["tool"]) == "git_merge" and "merged_sha" in evidence:
            scenario_runs.set_trust(self.coordinator, scenario.name, task["project"], target,
                                    trusted=False, sha=str(evidence["merged_sha"]),
                                    reason=f"{task['branch']} merged; waiting for review")
            if policy.integration_start_event and target not in scenario_runs.active_subjects(
                self.coordinator, scenario.name, task["project"]
            ):
                scenario_runs.enqueue(self.coordinator, scenario.name, task["project"], target,
                                      sha=str(evidence["merged_sha"]),
                                      start_event=policy.integration_start_event,
                                      context={"enrolled_by": "loop driver after merge",
                                               # review only what this merge brought in
                                               "review_base": evidence.get("start_sha")})

    # -- resume after a restart ---------------------------------------------
    def _recover(self) -> None:
        for task in scenario_runs.claimed(self.coordinator):
            plan_id = task["context"].get("loop_plan")
            if plan_id and self.coordinator.plan(plan_id) is not None:
                task.update(plan_id=plan_id, bot=task["context"].get("loop_bot"))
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
            try:
                if self._adapter(task["tool"]) == "fixer_bot":
                    ok, evidence, patch = loop_adapters.collect_fix(self.coordinator, task["plan_id"], task)
                else:
                    ok, evidence, patch = loop_adapters.collect_review(
                        self.coordinator, task["plan_id"], (task.get("context") or {}).get("head_sha"))
            except ConfigError as exc:
                ok, evidence, patch = False, {"plan_id": task["plan_id"], "error": str(exc)}, {}
            self._finish(task, "ok" if ok else "fail", evidence, patch)
            changed += 1
        return changed

    def _capacity(self, adapter: str) -> int:
        limits = loop_adapters.settings().get("capacity", {})
        with self._mutex:
            used = sum(1 for t in self._inflight.values() if self._adapter(t["tool"]) == adapter)
        return max(int(limits.get(adapter, 1)) - used, 0)

    def _merge_allowed(self, candidate: dict[str, Any]) -> bool:
        scenario = self.coordinator.config.scenarios.get(candidate["scenario"])
        if not scenario or not scenario.integration_branch:
            return False
        if scenario.policy and not scenario.policy.merge_requires_trusted_integration:
            return True
        target = scenario.integration_branch
        if target in scenario_runs.active_subjects(self.coordinator, scenario.name, candidate["project"]):
            return False
        return scenario_runs.trust(self.coordinator, scenario.name, candidate["project"], target)["trusted"]

    def _free_bot(self, project: str, scenario: str | None = None) -> str | None:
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
            if name not in busy and op.machine in config.machines
            and config.machines[op.machine].enabled
            and config.checkout(config.machines[op.machine], project)
        ]
        if not eligible:
            return None
        return min(eligible, key=lambda name: self._bot_turns.get(name, 0))

    def _start_new(self) -> int:
        started = 0
        config = self.coordinator.config
        tools = {step.tool for s in config.scenarios.values() if s.enabled for step in s.steps.values()}
        for tool in sorted(tools):
            adapter = self._adapter(tool)
            if adapter not in KNOWN_ADAPTERS:
                continue
            while adapter == "fixer_bot" or self._capacity(adapter) > 0:
                # integration-branch steps come first: scenario_runs.claim orders them first
                task = scenario_runs.claim(self.coordinator, tool, accept=self._acceptor(adapter))
                if task is None:
                    break
                self._launch(adapter, task)
                started += 1
        return started

    def _acceptor(self, adapter: str):
        def accept(candidate: dict[str, Any]) -> bool:
            if self._cooldown.get(candidate["run_id"], 0) > time.monotonic():
                return False
            if adapter == "git_merge":
                return self._merge_allowed(candidate)
            if adapter == "fixer_bot":
                return self._free_bot(candidate["project"], candidate.get("scenario")) is not None
            return True
        return accept

    def _release(self, task: dict[str, Any], reason: str) -> None:
        """Back to the queue, not retried before the configured pause (no rapid re-runs)."""
        pause = float(loop_adapters.settings().get("retry_after_seconds", 600))
        self._cooldown[task["run_id"]] = time.monotonic() + pause
        scenario_runs.release(self.coordinator, task["run_id"], task["claim_token"], reason)
        self._activity(task, f"{task['tool']} postponed: {reason}")

    def _launch(self, adapter: str, task: dict[str, Any]) -> None:
        try:
            if adapter == "gpt_bridge":
                plan_id, facts = loop_adapters.start_review(self.coordinator, task)
                self._track_plan(task, plan_id, facts)
                self._activity(task, f"review started as plan {plan_id}", plan_id=plan_id)
            elif adapter == "fixer_bot":
                bot = self._free_bot(task["project"], task["scenario"])
                if bot is None:
                    self._release(task, "no free fixer Bot")
                    return
                self._bot_turns[bot] = max(self._bot_turns.values(), default=0) + 1
                plan_id = loop_adapters.start_fix(self.coordinator, task, bot)
                self._track_plan(task, plan_id, {"loop_bot": bot}, bot=bot)
                self._activity(task, f"fix started as plan {plan_id}", plan_id=plan_id, bot=bot)
            else:
                future = self._pool.submit(self._run_threaded, adapter, task)
                with self._mutex:
                    self._inflight[task["run_id"]] = {**task, "future": future}
                self._activity(task, f"{task['tool']} started")
        except ConfigError as exc:
            # a step that cannot start (missing branch, diff too large, no checkout) is a failed step
            self._finish(task, "fail", {"error": str(exc)}) if adapter in ADAPTER_OUTCOMES else \
                self._release(task, str(exc))

    def _track_plan(self, task: dict[str, Any], plan_id: str, facts: dict[str, Any], bot: str | None = None) -> None:
        scenario_runs.attach(self.coordinator, task["run_id"], task["claim_token"], {"loop_plan": plan_id, **facts})
        task["context"].update({"loop_plan": plan_id, **facts})
        with self._mutex:
            self._inflight[task["run_id"]] = {**task, "plan_id": plan_id, "bot": bot}

    def _run_threaded(self, adapter: str, task: dict[str, Any]) -> None:
        try:
            if adapter == "chief_of_staff":
                outcome, evidence = loop_adapters.decide(self.coordinator, task)
                self._finish(task, outcome, evidence, {"decision": evidence}, literal=True)
            else:
                evidence = loop_adapters.merge(self.coordinator, task)
                self._finish(task, "ok", evidence, {"merged_sha": evidence["merged_sha"]})
        except ConfigError as exc:
            if adapter == "git_merge":
                self._finish(task, "fail", {"error": str(exc)})
            else:
                self._release(task, str(exc))
        except Exception as exc:  # pragma: no cover - a thread must never die silently
            self._release(task, f"{type(exc).__name__}: {exc}")
