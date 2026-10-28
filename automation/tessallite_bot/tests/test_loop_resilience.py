"""Held runs, failing machines and the role check (found on 28 Oct 2026)."""
from __future__ import annotations

import time

from tessallite_bot import harness_limits, loop_adapters, scenario_runs
from tessallite_bot.config import load_config
from tessallite_bot.loop_driver import LoopDriver
from tessallite_bot.models import ConfigError
from tessallite_bot.tests.test_harness_limits import USAGE_LIMIT
from tessallite_bot.tests.test_loop import SHA, LoopCase, conversation_entries
from tessallite_bot.web import chief_actions


class TestHeldRuns(LoopCase):
    def hold(self, branch: str, start_event: str | None = None) -> dict:
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", branch, sha=SHA, start_event=start_event,
                                    context={"hold_until": "2099-11-02T06:04:00+00:00", "head_sha": SHA})
        return run

    def test_a_held_fix_goes_when_a_bot_has_a_harness_no_limit_holds(self):
        self.hold("task-a", start_event="fix")
        driver = LoopDriver(self.coordinator)
        claimed = scenario_runs.claim(self.coordinator, "fixer", accept=driver._acceptor("fixer_bot"))
        self.assertEqual(claimed["branch"], "task-a", "the limit was recorded, not the harnesses free now")
        scenario_runs.release(self.coordinator, claimed["run_id"], claimed["claim_token"], "test")
        for bot in self.coordinator.config.operators.values():
            harness_limits.note(self.coordinator.config, bot.machine, "fakeagent", USAGE_LIMIT,
                                loop_adapters.retry_at(USAGE_LIMIT))
        self.assertIsNone(scenario_runs.claim(self.coordinator, "fixer", accept=driver._acceptor("fixer_bot")))

    def test_a_held_review_waits_and_the_owner_can_release_it(self):
        self.hold("task-a")
        driver = LoopDriver(self.coordinator)
        self.assertIsNone(scenario_runs.claim(self.coordinator, "review", accept=driver._acceptor("gpt_bridge")))
        self.assertEqual([h["branch"] for h in scenario_runs.held(self.coordinator, "default")], ["task-a"])
        chief_actions.apply(self.coordinator, "default", [{"type": "retry_held"}], "the limit has reset, retry")
        card = [e for e in conversation_entries(self.coordinator) if e["kind"] == "decision"][-1]
        self.assertIn("task-a", card["text"])
        chief_actions.carry_out(self.coordinator, "default", card["decision"]["options"][0]["action"])
        self.assertEqual(scenario_runs.held(self.coordinator, "default"), [])
        self.assertEqual(scenario_runs.claim(self.coordinator, "review",
                                             accept=driver._acceptor("gpt_bridge"))["branch"], "task-a")

    def test_a_held_run_is_offered_again_soon_not_at_the_end_of_the_limit(self):
        driver = LoopDriver(self.coordinator)
        scenario_runs.enqueue(self.coordinator, "loop", "default", "task-b", sha=SHA)
        task = scenario_runs.claim(self.coordinator, "review")
        until = loop_adapters.retry_at(USAGE_LIMIT).isoformat()
        driver._retry_transient(task, "usage limit", {"transient": USAGE_LIMIT, "retry_at": until})
        pause = driver._cooldown[task["run_id"]] - time.monotonic()
        self.assertLessEqual(pause, float(loop_adapters.settings()["harness_switch_retry_seconds"]))


class TestFailingMachine(LoopCase):
    def test_a_machine_that_keeps_failing_to_receive_jobs_is_set_aside_without_using_retries(self):
        driver = LoopDriver(self.coordinator)
        machine = self.coordinator.config.operators["ada"].machine
        scenario_runs.enqueue(self.coordinator, "loop", "default", "task-a", sha=SHA, start_event="fix")
        limit = int(loop_adapters.settings()["machine_fault_limit"])
        for _ in range(limit):
            task = scenario_runs.claim(self.coordinator, "fixer")
            driver._retry_transient(task, "cannot deliver", {"transient": "cannot deliver payload to ada",
                                                             "machine_fault": True, "bot": "ada"})
            driver._cooldown.clear()
        self.assertIsNone(driver._free_bot("default", "loop"), "both test Bots share the machine set aside")
        context = scenario_runs.list_runs(self.coordinator, "default")[0]["context"]
        self.assertFalse([k for k in context if k.startswith("transient:")])
        said = [e["text"] for e in conversation_entries(self.coordinator) if e["kind"] == "chief"]
        self.assertTrue(any(machine in text and "minutes" in text for text in said))
        driver._set_aside[machine] = time.monotonic() - 1   # the pause is over
        self.assertIsNotNone(driver._free_bot("default", "loop"))


class TestRoleCheck(LoopCase):
    def test_a_merge_step_needs_the_chief_of_staffs_merge_action(self):
        source = self.coordinator.config.source
        text = source.read_text() + (
            '\n[roles.chief_of_staff]\nactions = ["ask_owner", "register_outcome"]\n')
        source.write_text(text)
        with self.assertRaises(ConfigError) as refused:
            load_config(source)
        self.assertIn("'merge'", str(refused.exception))

    def test_a_fix_step_needs_a_bot_role_that_addresses_findings(self):
        source = self.coordinator.config.source
        source.write_text(source.read_text() + '\n[roles.fixer]\nactions = ["modify_code", "run_tests"]\n')
        with self.assertRaises(ConfigError) as refused:
            load_config(source)
        self.assertIn("'address_findings'", str(refused.exception))
