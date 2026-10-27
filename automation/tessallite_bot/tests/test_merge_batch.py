"""Every ready branch merges at once, and one integration review covers the batch."""
from __future__ import annotations

import hashlib

from tessallite_bot import merge_batch, scenario_runs
from tessallite_bot.config import load_config
from tessallite_bot.tests import test_loop
from tessallite_bot.tests.test_loop import SHA, FakeWork, LoopCase

TRUSTED = "c" * 40


class BatchWork(FakeWork):
    """Each merge moves the integration branch to a new commit; reviews are counted per branch."""

    def __init__(self, decisions):
        super().__init__(decisions)
        self.reviewed: list[tuple[str, str | None]] = []
        self.tip = TRUSTED

    def start_review(self, coordinator, task):
        self.reviewed.append((task["branch"], task["context"].get("review_base")))
        return super().start_review(coordinator, task)

    def merge(self, coordinator, task):
        self.merged.append(task["branch"])
        start, self.tip = self.tip, hashlib.sha1(task["branch"].encode()).hexdigest()
        return {"merged_sha": self.tip, "start_sha": start}


class TestMergeBatches(LoopCase):
    # the driver run of the flow tests (taken by attribute, so those tests do not run twice)
    run_driver = test_loop.TestDriverFlow.run_driver
    states = test_loop.TestDriverFlow.states

    def setUp(self):
        super().setUp()
        source = self.coordinator.config.source
        source.write_text(source.read_text().replace(
            'integration_start_event = "integration_review"',
            'integration_start_event = "integration_review"\nmerge_in_batches = true', 1))
        self.coordinator.config = load_config(source)
        scenario_runs.set_trust(self.coordinator, "loop", "default", "loop-integration",
                                trusted=True, sha=TRUSTED, reason="test")

    def test_all_ready_branches_merge_and_one_review_covers_them(self):
        branches = ["task-a", "task-b", "task-c"]
        for branch in branches:   # reviewed and approved: waiting to merge
            scenario_runs.enqueue(self.coordinator, "loop", "default", branch, sha=SHA, start_event="merge",
                                  context={"head_sha": SHA})
        fake = BatchWork({"loop-integration": ["waived"]})
        self.run_driver(fake)
        self.assertEqual(sorted(fake.merged), branches)
        integration = [r for r in fake.reviewed if r[0] == "loop-integration"]
        self.assertEqual(integration, [("loop-integration", TRUSTED)], "one review, from the trusted commit")
        self.assertEqual(self.states()["loop-integration"], ("DONE", "integration_assess"))
        trust = scenario_runs.trust(self.coordinator, "loop", "default", "loop-integration")
        self.assertEqual((trust["trusted"], trust["sha"]), (True, SHA))

    def test_a_branch_ready_after_the_batch_closed_waits_for_the_review(self):
        scenario_runs.enqueue(self.coordinator, "loop", "default", "task-a", sha=SHA)
        fake = BatchWork({"task-a": ["ready"], "loop-integration": ["needs_fix"]})
        self.run_driver(fake, passes=8)
        self.assertEqual(fake.merged, ["task-a"])
        scenario = self.coordinator.config.scenarios["loop"]
        self.assertIsNone(merge_batch.open_batch(self.coordinator, scenario, "default"))   # closed
        scenario_runs.enqueue(self.coordinator, "loop", "default", "task-late", sha=SHA)
        fake.decisions["task-late"] = ["ready"]
        self.run_driver(fake, passes=6)
        self.assertEqual(fake.merged, ["task-a"], "no merge into an integration branch under review")

    def test_a_batch_does_not_take_a_branch_once_something_else_moved_the_integration_branch(self):
        scenario = self.coordinator.config.scenarios["loop"]
        merge_batch.note_merge(self.coordinator, scenario, "default", branch="task-a",
                               merged_sha="d" * 40, start_sha=TRUSTED)
        self.assertTrue(merge_batch.may_merge(self.coordinator, scenario, "default", "d" * 40))
        self.assertFalse(merge_batch.may_merge(self.coordinator, scenario, "default", "e" * 40))
        merge_batch.note_merge(self.coordinator, scenario, "default", branch="task-b",
                               merged_sha="e" * 40, start_sha="d" * 40)
        batch = merge_batch.open_batch(self.coordinator, scenario, "default")
        self.assertEqual((batch["context"]["batch_branches"], batch["context"]["review_base"]),
                         (["task-a", "task-b"], TRUSTED))
        self.assertTrue(merge_batch.close_if_done(self.coordinator, scenario, "default",
                                                  merging=False, waiting=False))
        self.assertIsNone(merge_batch.open_batch(self.coordinator, scenario, "default"))
