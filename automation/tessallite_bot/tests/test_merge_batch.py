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

    def test_a_merge_untrusts_the_integration_branch_once(self):
        # seen on VM 1, 28 Oct: every merge recorded "merged; waiting for review" twice
        scenario_runs.enqueue(self.coordinator, "loop", "default", "task-a", sha=SHA, start_event="merge",
                              context={"head_sha": SHA})
        self.run_driver(BatchWork({"loop-integration": ["waived"]}))
        reasons = [row["detail_json"] for row in self.coordinator.db.execute(
            "SELECT detail_json FROM events WHERE kind = 'integration_trust' ORDER BY id")]
        self.assertEqual(sum("task-a merged; waiting for review" in r for r in reasons), 1)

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


class ConflictWork(BatchWork):
    """The first merge of each branch conflicts; after a fixer resolves it, it merges."""

    def __init__(self, decisions):
        super().__init__(decisions)
        self.conflicted: set[str] = set()
        self.fix_prompts: list[str] = []

    def merge(self, coordinator, task):
        from tessallite_bot.loop_git import MergeConflict
        if task["branch"] not in self.conflicted:
            self.conflicted.add(task["branch"])
            raise MergeConflict(task["branch"], "loop-integration", self.tip,
                                "CONFLICT (content): Merge conflict in app/models.py\n")
        return super().merge(coordinator, task)

    def start_fix(self, coordinator, task, bot):
        self.fix_prompts.append(task["context"].get("merge_conflict"))
        return super().start_fix(coordinator, task, bot)


class TestMergeConflicts(LoopCase):
    run_driver = test_loop.TestDriverFlow.run_driver
    states = test_loop.TestDriverFlow.states

    def setUp(self):
        super().setUp()
        source = self.coordinator.config.source
        text = source.read_text()
        text = text.replace('[scenarios.loop.steps.merge.outcomes]\n',
                            '[scenarios.loop.steps.merge.outcomes]\nconflict = "resolve"\n', 1)
        text += ('\n[scenarios.loop.steps.resolve]\ntask = "Resolve conflicts"\ntool = "fixer"\n'
                 '[scenarios.loop.steps.resolve.outcomes]\npushed = "queued"\nfailed = "$blocked"\n')
        source.write_text(text)
        self.coordinator.config = load_config(source)
        scenario_runs.set_trust(self.coordinator, "loop", "default", "loop-integration",
                                trusted=True, sha=TRUSTED, reason="test")

    def test_a_conflicting_merge_goes_to_a_fixer_then_is_reviewed_and_merged(self):
        scenario_runs.enqueue(self.coordinator, "loop", "default", "task-a", sha=SHA, start_event="merge",
                              context={"head_sha": SHA})
        fake = ConflictWork({"task-a": ["ready"], "loop-integration": ["waived"]})
        self.run_driver(fake)
        self.assertEqual(fake.merged, ["task-a"])
        self.assertEqual(fake.fix_prompts, [{"target": "loop-integration", "target_sha": TRUSTED,
                                             "files": ["app/models.py"]}])
        self.assertEqual(self.states()["task-a"], ("DONE", "merge"))

    def test_the_conflict_instructions_name_the_files_and_forbid_rebasing(self):
        from tessallite_bot import loop_adapters
        text = loop_adapters._render("fix_conflict", branch="task-a", target="loop-integration",
                                     target_sha=TRUSTED, files="- app/models.py")
        self.assertIn("- app/models.py", text)
        self.assertIn("git merge origin/loop-integration", text)
        self.assertIn("Do not rebase", text)


class TestRoutineChangesReachOpenRuns(LoopCase):
    def test_an_open_run_takes_a_changed_routine_and_keeps_its_pinned_contracts(self):
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "task-a", sha=SHA, start_event="merge",
                                    context={"head_sha": SHA})
        old = scenario_runs.get(self.coordinator, run["id"])["snapshot"]
        source = self.coordinator.config.source
        source.write_text(source.read_text().replace(
            '[scenarios.loop.steps.merge.outcomes]\n',
            '[scenarios.loop.steps.merge.outcomes]\nconflict = "fix"\n', 1))
        self.coordinator.config = load_config(source)
        self.assertEqual(scenario_runs.adopt_definition(self.coordinator, self.coordinator.config.scenarios["loop"]), 1)
        new = scenario_runs.get(self.coordinator, run["id"])["snapshot"]
        merge = next(s for s in new["steps"] if s["event"] == "merge")
        self.assertEqual(merge["outcomes"]["conflict"], "fix")
        self.assertEqual(new["tool_contracts"], old["tool_contracts"])
        self.assertEqual(scenario_runs.adopt_definition(self.coordinator, self.coordinator.config.scenarios["loop"]), 0)

    def test_a_run_whose_step_was_removed_keeps_its_definition(self):
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "task-a", sha=SHA)
        with self.coordinator._lock:
            self.coordinator.db.execute("UPDATE scenario_runs SET event = 'gone' WHERE id = ?", (run["id"],))
            self.coordinator.db.commit()
        self.assertEqual(scenario_runs.adopt_definition(self.coordinator, self.coordinator.config.scenarios["loop"]), 0)


class TestLateBranchesJoin(LoopCase):
    def setUp(self):
        super().setUp()
        self.scenario = self.coordinator.config.scenarios["loop"]

    def test_a_branch_ready_before_the_review_starts_joins_the_batch(self):
        merge_batch.note_merge(self.coordinator, self.scenario, "default", branch="task-a",
                               merged_sha="d" * 40, start_sha=TRUSTED)
        merge_batch.note_merge(self.coordinator, self.scenario, "default", branch="task-a",
                               merged_sha="d" * 40, start_sha=TRUSTED)   # the same merge, recorded again
        self.assertTrue(merge_batch.close_if_done(self.coordinator, self.scenario, "default",
                                                  merging=False, waiting=False))
        # the review waits (a provider error); another branch becomes ready and may still join
        self.assertTrue(merge_batch.may_merge(self.coordinator, self.scenario, "default", "d" * 40))
        self.assertFalse(merge_batch.close_if_done(self.coordinator, self.scenario, "default",
                                                   merging=False, waiting=True))
        self.assertIsNotNone(merge_batch.open_batch(self.coordinator, self.scenario, "default"))   # open again
        merge_batch.note_merge(self.coordinator, self.scenario, "default", branch="task-b",
                               merged_sha="e" * 40, start_sha="d" * 40)
        batch = merge_batch.open_batch(self.coordinator, self.scenario, "default")
        self.assertEqual((batch["context"]["batch_branches"], batch["context"]["review_base"]),
                         (["task-a", "task-b"], TRUSTED))

    def test_no_branch_joins_once_the_review_has_started(self):
        merge_batch.note_merge(self.coordinator, self.scenario, "default", branch="task-a",
                               merged_sha="d" * 40, start_sha=TRUSTED)
        merge_batch.close_if_done(self.coordinator, self.scenario, "default", merging=False, waiting=False)
        scenario_runs.claim(self.coordinator, "review")   # the integration review starts
        self.assertFalse(merge_batch.may_merge(self.coordinator, self.scenario, "default", "d" * 40))


class TestQueueFairness(LoopCase):
    def test_a_branch_waiting_past_the_limit_goes_before_branches_with_more_cycles(self):
        old = scenario_runs.enqueue(self.coordinator, "loop", "default", "new-branch", sha=SHA)
        busy = scenario_runs.enqueue(self.coordinator, "loop", "default", "busy-branch", sha=SHA,
                                     context={"cycles": 3})
        with self.coordinator._lock:   # new-branch has waited two hours at its step
            self.coordinator.db.execute("UPDATE scenario_runs SET updated_utc = '2026-01-01T00:00:00+00:00' "
                                        "WHERE id = ?", (old["id"],))
            self.coordinator.db.commit()
        cycles = lambda context: int(context.get("cycles", 0))
        first = scenario_runs.claim(self.coordinator, "review", priority=cycles, max_wait_seconds=90 * 60)
        self.assertEqual(first["branch"], "new-branch")
        scenario_runs.release(self.coordinator, first["run_id"], first["claim_token"], "test")
        with self.coordinator._lock:
            self.coordinator.db.execute("UPDATE scenario_runs SET updated_utc = ? WHERE id = ?",
                                        (scenario_runs._now(), old["id"]))
            self.coordinator.db.commit()
        # not waiting long: the branch with more cycles goes first, as before
        self.assertEqual(scenario_runs.claim(self.coordinator, "review", priority=cycles,
                                             max_wait_seconds=90 * 60)["branch"], "busy-branch")


class TestBatchWaitsForADecision(LoopCase):
    def test_the_batch_stays_open_while_a_branch_is_being_decided(self):
        from unittest import mock
        from tessallite_bot import loop_driver
        source = self.coordinator.config.source
        source.write_text(source.read_text().replace(
            'integration_start_event = "integration_review"',
            'integration_start_event = "integration_review"\nmerge_in_batches = true', 1))
        self.coordinator.config = load_config(source)
        scenario = self.coordinator.config.scenarios["loop"]
        merge_batch.note_merge(self.coordinator, scenario, "default", branch="task-a",
                               merged_sha="d" * 40, start_sha=TRUSTED)
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "task-b", sha=SHA, start_event="assess")
        driver = loop_driver.LoopDriver(self.coordinator)
        with mock.patch.object(loop_driver.LoopDriver, "_integration_tip", lambda d, p, b: "d" * 40):
            driver._close_merge_batches()
            self.assertIsNotNone(merge_batch.open_batch(self.coordinator, scenario, "default"))   # held open
            with self.coordinator._lock:   # decided: it needs a fix, so nothing can join any more
                self.coordinator.db.execute("UPDATE scenario_runs SET event = 'fix' WHERE id = ?", (run["id"],))
                self.coordinator.db.commit()
            driver._close_merge_batches()
        self.assertIsNone(merge_batch.open_batch(self.coordinator, scenario, "default"))


class TestIntegrationMinorFindings(LoopCase):
    def setUp(self):
        super().setUp()
        source = self.coordinator.config.source
        text = source.read_text()
        text = text.replace('trust_outcomes = ["trusted", "waived"]',
                            'trust_outcomes = ["trusted", "waived", "trusted_with_findings"]', 1)
        text = text.replace('[scenarios.loop.steps.integration_assess.outcomes]\n',
                            '[scenarios.loop.steps.integration_assess.outcomes]\n'
                            'trusted_with_findings = "integration_fix"\n', 1)
        source.write_text(text)
        self.coordinator.config = load_config(source)

    def test_minor_findings_go_to_a_fixer_while_trusted_and_stop_after_the_cap(self):
        from tessallite_bot import loop_driver
        driver = loop_driver.LoopDriver(self.coordinator)
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "loop-integration", sha=SHA,
                                    start_event="integration_assess", context={"head_sha": SHA})
        task = scenario_runs.claim(self.coordinator, "chief")
        minor = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 2, "LOW": 0}
        self.assertEqual(driver._with_findings(task, "trusted", minor),
                         ("trusted_with_findings", {"minor_fix_rounds": 1}))
        self.assertEqual(driver._with_findings(task, "trusted", dict.fromkeys(minor, 0)), ("trusted", {}))
        task["context"]["minor_fix_rounds"] = 2   # the cap is reached: trusted, done
        self.assertEqual(driver._with_findings(task, "trusted", minor), ("trusted", {}))
        del task["context"]["minor_fix_rounds"]
        outcome, extra = driver._with_findings(task, "trusted", minor)
        driver._finish(task, outcome, {"reason": "ok"}, extra, literal=True)
        state = scenario_runs.get(self.coordinator, run["id"])
        self.assertEqual(state["event"], "integration_fix")
        self.assertTrue(scenario_runs.trust(self.coordinator, "loop", "default", "loop-integration")["trusted"])
