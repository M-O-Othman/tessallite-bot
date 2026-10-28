"""A task is the unit of work: an instruction, who takes it, optional context and its steps."""
from __future__ import annotations

from types import SimpleNamespace
from unittest import mock

from tessallite_bot import loop_adapters, scenario_runs, task_ledger
from tessallite_bot.loop_driver import LoopDriver
from tessallite_bot.tests.test_loop import LoopCase


class TestWorkOrder(LoopCase):
    def test_a_claimed_step_carries_its_work_order_with_what_the_run_knows(self):
        scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha="a" * 40)
        task = scenario_runs.claim(self.coordinator, "review")
        order = task_ledger.work_order(self.coordinator.db, task["work_task"])
        self.assertEqual((order["instruction"], order["assignee"]), ("Review", "review"))
        self.assertEqual(order["context"], {"repository": "default", "branch": "demo",
                                            "commits": {"submitted_sha": "a" * 40}})

    def test_the_steps_the_agent_reports_go_on_its_task(self):
        scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha="a" * 40)
        task = {**scenario_runs.claim(self.coordinator, "review"), "plan_id": "P-1"}
        message = ("Done.\nSTEP apply changes: done - added the button\n"
                   "STEP deploy: skipped - not asked\nnot a step line\n")
        plan = SimpleNamespace(state="DONE", jobs=[SimpleNamespace(id="P-1:J1")])
        with mock.patch.object(self.coordinator, "plan", lambda _id: plan), \
                mock.patch.object(self.coordinator, "job_result", lambda _job: {"agent_message": message}):
            LoopDriver(self.coordinator)._record_steps(task)
        steps = task_ledger.work_order(self.coordinator.db, task["work_task"])["steps"]
        self.assertEqual([(s["step"], s["state"]) for s in steps], [("apply changes", "done"), ("deploy", "skipped")])

    def test_a_fix_needs_no_review_and_a_change_request_carries_only_the_change(self):
        sent = []
        base = {"run_id": 1, "scenario": "loop", "project": "default", "branch": "demo", "task": "Fix"}
        with mock.patch.object(loop_adapters, "_start_plan",
                               lambda coordinator, project, text, job: sent.append(text) or "P-2"):
            loop_adapters.start_fix(self.coordinator, {**base, "context": {}}, "ada")
            loop_adapters.start_fix(self.coordinator, {**base, "context": {"change_request": {
                "change": "add a button to the toolbar", "source": "loop-integration"}}}, "ada")
        self.assertIn("No review findings come with this task", sent[0])
        self.assertIn("add a button to the toolbar", sent[1])
        self.assertNotIn("Review report", sent[1])
