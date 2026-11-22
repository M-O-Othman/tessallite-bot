"""Every ready branch merges at once, and one integration review covers the batch."""
from __future__ import annotations

import hashlib

from tessallite_bot import merge_batch, merge_owner, scenario_runs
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


class DeepWork(BatchWork):
    """The first attended merge of each branch finds a deep conflict in app/models.py."""

    def __init__(self, decisions):
        super().__init__(decisions)
        self.asked: set[str] = set()
        self.seen: list[dict] = []
        self.fix_contexts: list[dict] = []

    def merge(self, coordinator, task):
        self.seen.append(dict(task["context"].get("merge_resolutions") or {}))
        if task["branch"] not in self.asked:
            self.asked.add(task["branch"])
            return {"owner_decision": True, "target": "loop-integration", "source_sha": SHA, "start_sha": self.tip,
                    "reason": "contradicting rules", "files": [{
                        "file": "app/models.py", "kind": "deep", "why": "both change the rule",
                        "branch_side": "rounds up", "integration_side": "rounds down"}]}
        return super().merge(coordinator, task)

    def start_fix(self, coordinator, task, bot):
        self.fix_contexts.append(dict(task["context"]))
        return super().start_fix(coordinator, task, bot)


class UnfinishedWork(DeepWork):
    """The Chief's merge still fails software's check after its repair rounds."""

    def merge(self, coordinator, task):
        self.asked.add(task["branch"])
        return {"owner_decision": True, "unfinished": True, "target": "loop-integration", "source_sha": SHA,
                "start_sha": self.tip, "reason": "the focused tests of the resolved files did not pass: 1 failed",
                "files": [{"file": "app/models.py", "kind": "deep", "why": "the focused tests did not pass",
                           "branch_side": "see the branch", "integration_side": "see the integration branch"}]}


class FlaggedWork(DeepWork):
    """Elkabeer finished the merge, but its tests did not all pass: a judgement call."""

    def merge(self, coordinator, task):
        self.asked.add(task["branch"])
        return {"owner_decision": True, "confirm": True, "target": "loop-integration", "source_sha": SHA,
                "start_sha": self.tip, "reason": "the focused tests of the resolved files did not pass: 2 failed",
                "chief_view": "Both failures also fail on the integration branch before the merge.",
                "files": [], "saved": {"source_sha": SHA, "start_sha": self.tip, "files": {}}, "also_changed": []}


class OwnerDocumentsWork(DeepWork):
    """The branch changes one of the owner's documents."""

    def merge(self, coordinator, task):
        if task["branch"] not in self.asked:
            self.asked.add(task["branch"])
            return {"owner_decision": True, "target": "loop-integration", "source_sha": SHA, "start_sha": self.tip,
                    "owner_documents": ["work/plan-lanes.json"], "files": []}
        return BatchWork.merge(self, coordinator, task)


class TestDeepConflicts(LoopCase):
    run_driver = test_loop.TestDriverFlow.run_driver
    states = test_loop.TestDriverFlow.states

    def setUp(self):
        super().setUp()
        source = self.coordinator.config.source
        source.write_text(source.read_text().replace(
            '[scenarios.loop.steps.merge.outcomes]\n',
            '[scenarios.loop.steps.merge.outcomes]\nchange_requested = "fix"\n', 1))
        self.coordinator.config = load_config(source)
        scenario_runs.set_trust(self.coordinator, "loop", "default", "loop-integration",
                                trusted=True, sha=TRUSTED, reason="test")
        self.run = scenario_runs.enqueue(self.coordinator, "loop", "default", "task-a", sha=SHA, start_event="merge",
                                         context={"head_sha": SHA, "report_path": "r"})

    def cards(self):
        return [e for e in test_loop.conversation_entries(self.coordinator) if e["kind"] == "decision"]

    def test_the_owner_keeps_a_side_and_the_chief_merges_without_a_review(self):
        fake = DeepWork({"loop-integration": ["waived"]})
        self.run_driver(fake, passes=4)
        self.assertEqual(self.states()["task-a"], ("PAUSED", "merge"))
        self.assertEqual(len(self.cards()), 1, "one card for the branch, not one per file")
        card = self.cards()[-1]
        self.assertIn("app/models.py", card["text"])
        self.assertIn("rounds up", card["text"])
        actions = [o["action"] for o in card["decision"]["options"]]
        self.assertEqual([a["type"] for a in actions],
                         ["merge_reconcile", "merge_side_all", "merge_side_all", "merge_change"])
        said = merge_owner.choose_all(self.coordinator, self.run["id"], "integration")
        self.assertIn("merging it now", said)
        self.run_driver(fake)
        self.assertEqual(fake.merged, ["task-a"])
        self.assertEqual(fake.seen[-1], {"app/models.py": "integration"})
        self.assertEqual(self.states()["task-a"], ("DONE", "merge"))
        self.assertEqual([b for b, _ in fake.reviewed if b == "task-a"], [], "a converged branch is not reviewed")

    def test_an_unfinished_merge_names_its_problem_not_contradicting_files(self):
        self.run_driver(UnfinishedWork({"loop-integration": ["waived"]}), passes=4)
        self.assertEqual(self.states()["task-a"], ("PAUSED", "merge"))
        text = self.cards()[-1]["text"]
        self.assertIn("could not finish merging", text)
        self.assertIn("1 failed", text)
        self.assertNotIn("contradict", text)
        self.assertNotIn("app/models.py", text)

    def test_a_judgement_call_asks_the_owner_to_confirm_and_confirming_commits_it(self):
        self.run_driver(FlaggedWork({"loop-integration": ["waived"]}), passes=4)
        self.assertEqual(self.states()["task-a"], ("PAUSED", "merge"))
        card = self.cards()[-1]
        self.assertIn("needs your judgement", card["text"])
        self.assertIn("also fail on the integration branch", card["text"])
        self.assertEqual([o["action"]["type"] for o in card["decision"]["options"]],
                         ["merge_accept", "merge_reconcile", "merge_change"])
        self.assertIn("committed as", merge_owner.accept(self.coordinator, self.run["id"]))
        run = scenario_runs.get(self.coordinator, self.run["id"])
        self.assertEqual((run["state"], run["context"]["merge_accepted"]["problem"]),
                         ("QUEUED", "the focused tests of the resolved files did not pass: 2 failed"))

    def test_a_change_to_the_owners_documents_is_undone_by_a_fixer_or_merged_once_allowed(self):
        from tessallite_bot.web import chief_actions
        fake = OwnerDocumentsWork({"task-a": ["ready"], "loop-integration": ["waived"]})
        self.run_driver(fake, passes=4)
        self.assertEqual(self.states()["task-a"], ("PAUSED", "merge"))
        card = self.cards()[-1]
        self.assertIn("work/plan-lanes.json", card["text"])
        self.assertEqual([o["action"]["type"] for o in card["decision"]["options"]],
                         ["merge_owner_documents_undo", "merge_owner_documents_allow", "merge_change"])
        with self.assertRaises(ValueError):   # not a confirmation card
            merge_owner.accept(self.coordinator, self.run["id"])
        chief_actions.carry_out(self.coordinator, "default", card["decision"]["options"][0]["action"])
        self.run_driver(fake)
        self.assertIn("- work/plan-lanes.json", fake.fix_contexts[0]["owner_change"])
        self.assertIn("Restore these files", fake.fix_contexts[0]["owner_change"])
        self.assertEqual((fake.merged, self.states()["task-a"]), (["task-a"], ("DONE", "merge")))

    def test_allowing_the_change_to_the_owners_documents_merges_that_commit(self):
        fake = OwnerDocumentsWork({"loop-integration": ["waived"]})
        self.run_driver(fake, passes=4)
        self.assertIn("allowed", merge_owner.allow_owner_documents(self.coordinator, self.run["id"]))
        run = scenario_runs.get(self.coordinator, self.run["id"])
        self.assertEqual((run["state"], run["context"]["owner_documents_allowed"]), ("QUEUED", SHA))
        self.run_driver(fake)
        self.assertEqual((fake.merged, self.states()["task-a"]), (["task-a"], ("DONE", "merge")))

    def test_the_owner_lets_the_chief_reconcile_the_deep_files_in_the_merge(self):
        from tessallite_bot.web import chief_actions
        fake = DeepWork({"loop-integration": ["waived"]})
        self.run_driver(fake, passes=4)
        chief_actions.carry_out(self.coordinator, "default", self.cards()[-1]["decision"]["options"][0]["action"])
        contexts = []
        merge = fake.merge
        fake.merge = lambda coordinator, task: contexts.append(dict(task["context"])) or merge(coordinator, task)
        self.run_driver(fake)
        self.assertEqual(contexts[0]["merge_reconcile"], ["app/models.py"])
        self.assertEqual((fake.merged, self.states()["task-a"]), (["task-a"], ("DONE", "merge")))

    def test_a_change_the_owner_asks_for_goes_to_a_fixer_then_only_the_change_is_reviewed(self):
        fake = DeepWork({"task-a": ["ready"], "loop-integration": ["waived"]})
        self.run_driver(fake, passes=4)
        with self.assertRaises(ValueError):
            merge_owner.request_change(self.coordinator, self.run["id"], "  ")
        merge_owner.request_change(self.coordinator, self.run["id"], "Round half up, as the spec says.")
        self.run_driver(fake)
        self.assertEqual(fake.fix_contexts[0]["owner_change"], "Round half up, as the spec says.")
        self.assertIsNone(fake.fix_contexts[0].get("merge_question"))
        self.assertEqual(fake.merged, ["task-a"])
        self.assertEqual(self.states()["task-a"], ("DONE", "merge"))

    def test_the_chat_buttons_and_the_chiefs_change_card_carry_the_owners_decision(self):
        from tessallite_bot.web import chief_actions, chief_front
        fake = DeepWork({"task-a": ["ready"], "loop-integration": ["waived"]})
        self.run_driver(fake, passes=4)
        facts = chief_front._facts(self.coordinator, "default")
        self.assertEqual(facts["merge_decisions"][0]["files_waiting"], ["app/models.py"])
        self.assertEqual(facts["merge_decisions"][0]["notes"]["app/models.py"]["branch_side"], "rounds up")
        change = self.cards()[-1]["decision"]["options"][3]["action"]
        chief_actions.carry_out(self.coordinator, "default", change)
        said = test_loop.conversation_entries(self.coordinator)[-1]["text"]
        self.assertIn("Describe it", said)
        chief_actions.apply(self.coordinator, "default", [{"type": "request_branch_change", "branch": "task-a",
                                                          "change": "Round half up."}], "round half up on task-a")
        self.assertIn("> Round half up.", test_loop.conversation_entries(self.coordinator)[-1]["text"])
        run = scenario_runs.get(self.coordinator, self.run["id"])
        self.assertEqual((run["state"], run["event"], run["context"]["owner_change"]), ("QUEUED", "fix", "Round half up."))

    def test_the_owners_decision_written_in_the_chat_resumes_the_merge_and_reaches_it(self):
        # owner 30 Oct: a decision written in the chat for a paused merge had no way to reach it
        from tessallite_bot.web import chief_actions
        fake = DeepWork({"task-a": ["ready"], "loop-integration": ["waived"]})
        self.run_driver(fake, passes=4)
        chief_actions.apply(self.coordinator, "default", [{
            "type": "reconcile_merge", "branch": "task-a",
            "guidance": "Use integration-work's statistics source; keep the rounding rule."}], "use integration's stats")
        contexts = []
        merge = fake.merge
        fake.merge = lambda coordinator, task: contexts.append(dict(task["context"])) or merge(coordinator, task)
        self.run_driver(fake)
        self.assertEqual(contexts[0]["merge_guidance"],
                         "Use integration-work's statistics source; keep the rounding rule.")
        self.assertEqual(contexts[0]["merge_reconcile"], ["app/models.py"])
        self.assertEqual(self.states()["task-a"], ("DONE", "merge"))
        self.assertIsNone(scenario_runs.get(self.coordinator, self.run["id"])["context"].get("merge_guidance"))

    def test_new_commits_after_convergence_are_reviewed_alone_never_the_whole_branch(self):
        from tessallite_bot.loop_git import BranchMoved
        fake = BatchWork({})

        def moved(coordinator, task):
            raise BranchMoved("branch task-a moved since this run recorded it")
        fake.merge = moved
        self.run_driver(fake, passes=2)
        self.assertEqual(fake.reviewed, [("task-a", SHA)], "the review starts from the converged commit")
        self.assertEqual(scenario_runs.get(self.coordinator, self.run["id"])["context"]["previous_report"], "r")


class TestRoutineChangesReachOpenRuns(LoopCase):
    def test_an_open_run_takes_a_changed_routine_and_keeps_its_pinned_contracts(self):
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "task-a", sha=SHA, start_event="merge",
                                    context={"head_sha": SHA})
        old = scenario_runs.get(self.coordinator, run["id"])["snapshot"]
        source = self.coordinator.config.source
        source.write_text(source.read_text().replace(
            '[scenarios.loop.steps.merge.outcomes]\n',
            '[scenarios.loop.steps.merge.outcomes]\nchange_requested = "fix"\n', 1))
        self.coordinator.config = load_config(source)
        self.assertEqual(scenario_runs.adopt_definition(self.coordinator, self.coordinator.config.scenarios["loop"]), 1)
        new = scenario_runs.get(self.coordinator, run["id"])["snapshot"]
        merge = next(s for s in new["steps"] if s["event"] == "merge")
        self.assertEqual(merge["outcomes"]["change_requested"], "fix")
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
        scenario_runs.enqueue(self.coordinator, "loop", "default", "busy-branch", sha=SHA,
                                     context={"cycles": 3})
        with self.coordinator._lock:   # new-branch has waited two hours at its step
            self.coordinator.db.execute("UPDATE scenario_runs SET updated_utc = '2026-01-01T00:00:00+00:00' "
                                        "WHERE id = ?", (old["id"],))
            self.coordinator.db.commit()

        def cycles(context):
            return int(context.get("cycles", 0))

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


class TestIntegrationConverges(LoopCase):
    def setUp(self):
        super().setUp()
        source = self.coordinator.config.source
        source.write_text(source.read_text().replace(
            '[scenarios.loop.steps.integration_assess.outcomes]\n',
            '[scenarios.loop.steps.integration_assess.outcomes]\nconverging = "integration_fix"\nunclear = "$pause"\n', 1))
        self.coordinator.config = load_config(source)
        from tessallite_bot import loop_driver
        self.driver = loop_driver.LoopDriver(self.coordinator)
        self.run = scenario_runs.enqueue(self.coordinator, "loop", "default", "loop-integration", sha=SHA,
                                         start_event="integration_assess",
                                         context={"head_sha": SHA, "batch_branches": ["task-a"]})
        self.task = scenario_runs.claim(self.coordinator, "chief")

    def converging(self, counts, carried):
        from unittest import mock
        from tessallite_bot import loop_adapters
        with mock.patch.object(loop_adapters, "carried_records", lambda c, t: carried):
            return self.driver._converging(self.task, "trusted", counts)

    def test_trusted_only_when_nothing_is_left_open(self):
        none = dict.fromkeys(("CRITICAL", "HIGH", "MEDIUM", "LOW"), 0)
        minor = {**none, "MEDIUM": 2}
        record = [{"issue_id": "Bug-1", "severity": "LOW", "title": "t", "refs": "a.py", "branch": "task-a"}]
        self.assertEqual(self.converging(none, []), ("trusted", {}))
        self.assertEqual(self.converging(minor, []), ("converging", {"integration_fix_rounds": 1}))
        self.assertEqual(self.converging(none, record), ("converging", {"integration_fix_rounds": 1}),
                         "a merged branch's open LOW record keeps it untrusted")
        self.assertEqual(self.converging(none, None)[0], "converging", "an unreachable tracker is not converged")
        outcome, extra = self.converging(minor, [])
        self.driver._finish(self.task, outcome, {"reason": "ok"}, extra, literal=True)
        self.assertEqual(scenario_runs.get(self.coordinator, self.run["id"])["event"], "integration_fix")
        self.assertFalse(scenario_runs.trust(self.coordinator, "loop", "default", "loop-integration")["trusted"],
                         "merges wait until it has converged")

    def test_after_the_cycles_the_owner_trusts_it_as_it_is_or_gives_another_round(self):
        from tessallite_bot import loop_adapters
        cycles = int(loop_adapters.settings()["max_integration_cycles"])
        self.task["context"]["integration_fix_rounds"] = cycles
        minor = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 1, "LOW": 0}
        outcome, extra = self.converging(minor, [])
        self.assertEqual(outcome, "unclear")
        self.driver._finish(self.task, outcome, {"reason": "not converged"}, extra, literal=True)
        self.driver._after_decision(self.task, extra)
        card = [e for e in test_loop.conversation_entries(self.coordinator) if e["kind"] == "decision"][-1]
        self.assertEqual([o["action"]["type"] for o in card["decision"]["options"]],
                         ["integration_round", "integration_trust_as_is"])
        queued = merge_owner.another_round(self.coordinator, self.run["id"])
        self.assertEqual((queued["state"], queued["event"]), ("QUEUED", "integration_fix"))
        self.assertEqual(queued["context"]["integration_fix_rounds"], 0)
        with self.coordinator._lock:
            self.coordinator.db.execute("UPDATE scenario_runs SET state = 'PAUSED', event = 'integration_assess' "
                                        "WHERE id = ?", (self.run["id"],))
            self.coordinator.db.commit()
        done = merge_owner.trust_as_is(self.coordinator, self.run["id"], "d" * 40)
        self.assertEqual(done["state"], "DONE")
        trust = scenario_runs.trust(self.coordinator, "loop", "default", "loop-integration")
        self.assertEqual((trust["trusted"], trust["sha"]), (True, "d" * 40))
