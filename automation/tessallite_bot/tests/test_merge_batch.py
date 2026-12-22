"""Converged lanes merge together on a batch branch and land in the integration branch at once
(owner, 24 Nov 2026, batch_branch.py)."""
from __future__ import annotations

import dataclasses
import hashlib
import json
from unittest import mock

from tessallite_bot import batch_branch, chief_merge, issue_hub, loop_adapters, loop_driver, loop_git, merge_owner, scenario_runs
from tessallite_bot.config import load_config
from tessallite_bot.tests import test_loop
from tessallite_bot.tests.test_loop import SHA, FakeWork, LoopCase, _git, git_origin

TRUSTED = "c" * 40
BATCH = "loop-integration-batch"


class BatchWork(FakeWork):
    """Each merge moves its target to a new commit, where batch_branch.merge_target sends it;
    reviews are counted per branch with their base and lanes."""

    def __init__(self, decisions):
        super().__init__(decisions)
        self.reviewed: list[tuple[str, str | None]] = []
        self.review_lanes: list[list[str]] = []
        self.tips = {"loop-integration": TRUSTED}

    @property
    def tip(self):
        return self.tips["loop-integration"]

    def start_review(self, coordinator, task):
        self.reviewed.append((task["branch"], task["context"].get("review_base")))
        if task["branch"] == "loop-integration":
            self.review_lanes.append(list(task["context"].get("batch_branches") or []))
        return super().start_review(coordinator, task)

    def merge(self, coordinator, task):
        self.merged.append(task["branch"])
        scenario = coordinator.config.scenarios[task["scenario"]]
        target, start_from, landing = batch_branch.merge_target(scenario, task["branch"])
        start = self.tips.get(target) or self.tips[start_from]
        self.tips[target] = hashlib.sha1(f"{task['branch']}{start}".encode()).hexdigest()
        if landing:
            self.tips.pop(task["branch"], None)
        return {"target": target, "merged_sha": self.tips[target], "start_sha": start}


def batches_on(case: LoopCase) -> None:
    source = case.coordinator.config.source
    source.write_text(source.read_text().replace(
        'integration_start_event = "integration_review"',
        'integration_start_event = "integration_review"\nmerge_in_batches = true', 1))
    case.coordinator.config = load_config(source)


class TestMergeBatches(LoopCase):
    # the driver run of the flow tests (taken by attribute, so those tests do not run twice)
    run_driver = test_loop.TestDriverFlow.run_driver
    states = test_loop.TestDriverFlow.states

    def setUp(self):
        super().setUp()
        batches_on(self)
        self.scenario = self.coordinator.config.scenarios["loop"]
        scenario_runs.set_trust(self.coordinator, "loop", "default", "loop-integration",
                                trusted=True, sha=TRUSTED, reason="test")
        self.deleted: list[tuple[str, str]] = []
        self.closed: list[tuple[str, str]] = []   # (branch, evidence) of records closed after a merge
        for patcher in (mock.patch.object(batch_branch.loop_git, "local_checkout", lambda config, project: "/repo"),
                        mock.patch.object(issue_hub, "close_fixed_later",
                                          lambda coordinator, project, subject, evidence, **options:
                                          self.closed.append((subject, evidence))),
                        mock.patch.object(batch_branch.loop_git, "delete_branch",
                                          lambda repo, branch, sha: self.deleted.append((branch, sha)) or True)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def ready(self, *branches):
        for branch in branches:   # reviewed and approved: waiting to merge
            scenario_runs.enqueue(self.coordinator, "loop", "default", branch, sha=SHA, start_event="merge",
                                  context={"head_sha": SHA})

    def test_ready_lanes_merge_into_the_batch_and_land_together_under_one_review(self):
        lanes = ["task-a", "task-b", "task-c"]
        self.ready(*lanes)
        fake = BatchWork({"loop-integration": ["waived"]})
        self.run_driver(fake)
        self.assertEqual(sorted(fake.merged[:3]), lanes)
        self.assertEqual([sorted(s) for s in fake.stages], [lanes], "the waiting lanes merge as one stage")
        self.assertEqual(fake.merged[3:], [BATCH], "the batch lands once, after every lane joined it")
        self.assertEqual([r for r in fake.reviewed if r[0] == "loop-integration"], [("loop-integration", TRUSTED)])
        self.assertEqual(sorted(fake.review_lanes[0]), lanes, "every lane's findings follow it to the review")
        self.assertEqual(len(self.deleted), 1)
        self.assertEqual(self.deleted[0][0], BATCH)
        self.assertEqual(batch_branch.lanes(self.coordinator, self.scenario, "default"), [])
        merged = [(b, e) for b, e in self.closed if b in lanes]
        self.assertEqual(sorted(b for b, _ in merged), lanes, "each lane's records close once, at landing")
        self.assertTrue(all("loop-integration" in e and BATCH not in e for _, e in merged))
        # the batch's own fix rounds' records close at landing too (10 Dec 2026: 14 stayed pending)
        self.assertEqual([b for b, _ in self.closed if b == BATCH], [BATCH])
        self.assertEqual(self.states()["loop-integration"], ("DONE", "integration_assess"))
        self.assertTrue(scenario_runs.trust(self.coordinator, "loop", "default", "loop-integration")["trusted"])

    def test_lanes_join_the_batch_while_the_integration_branch_is_under_review_and_land_after(self):
        scenario_runs.set_trust(self.coordinator, "loop", "default", "loop-integration",
                                trusted=False, sha=TRUSTED, reason="test")
        scenario_runs.enqueue(self.coordinator, "loop", "default", "loop-integration", sha=TRUSTED,
                              start_event="integration_review", context={"review_base": "a" * 40})
        self.ready("task-a", "task-b")
        fake = BatchWork({"loop-integration": ["needs_fix"] * 3})
        self.run_driver(fake, passes=6)
        self.assertEqual(sorted(fake.merged), ["task-a", "task-b"], "both joined; nothing landed yet")
        self.assertEqual(sorted(batch_branch.lanes(self.coordinator, self.scenario, "default")), ["task-a", "task-b"])
        self.assertEqual(fake.tips["loop-integration"], TRUSTED, "the integration branch is untouched")

    def test_a_lane_joining_the_batch_leaves_the_integration_branchs_trust_alone(self):
        self.ready("task-a")
        fake = BatchWork({"loop-integration": ["waived"]})
        with mock.patch.object(loop_driver.LoopDriver, "_land_batches", lambda driver: None):
            self.run_driver(fake, passes=3)
        trust = scenario_runs.trust(self.coordinator, "loop", "default", "loop-integration")
        self.assertEqual((bool(trust["trusted"]), trust["sha"]), (True, TRUSTED))
        self.assertEqual(batch_branch.lanes(self.coordinator, self.scenario, "default"), ["task-a"])
        self.assertEqual([b for b, _ in self.closed if b == "task-a"], [], "its records wait for the landing")


class TestBatchLanding(LoopCase):
    def setUp(self):
        super().setUp()
        batches_on(self)
        self.scenario = self.coordinator.config.scenarios["loop"]
        batch_branch.note_lane(self.coordinator, self.scenario, "default", branch="task-a", merged_sha="d" * 40)

    def land(self, trusted=True):
        return batch_branch.should_land(self.coordinator, self.scenario, "default", trusted_at_tip=trusted,
                                        merge_steps={"merge"})

    def test_the_batch_lands_only_on_a_trusted_integration_branch(self):
        self.assertFalse(self.land(trusted=False))
        self.assertTrue(self.land())

    def test_the_batch_lands_after_a_push_from_outside_the_loop_that_its_pusher_reviews(self):
        # 11 Dec 2026: a session pushed to the integration branch (owner, 10 Dec: whoever pushes
        # outside the loop reviews their own work); the batch then never landed and its lanes'
        # records stayed pending for hours
        config = self.coordinator.config
        loop = config.scenarios["loop"]
        policy = dataclasses.replace(loop.policy, review_outside_pushes=False)
        self.coordinator.config = dataclasses.replace(
            config, scenarios={**config.scenarios, "loop": dataclasses.replace(loop, policy=policy)})
        scenario_runs.set_trust(self.coordinator, "loop", "default", "loop-integration",
                                trusted=True, sha="c" * 40, reason="test")
        with mock.patch.object(loop_driver.LoopDriver, "_integration_tip", lambda d, p, b: "f" * 40):
            loop_driver.LoopDriver(self.coordinator)._land_batches()
        landing = batch_branch.landing_run(self.coordinator, self.scenario, "default")
        self.assertIsNotNone(landing, "the batch lands")
        self.assertEqual(scenario_runs.get(self.coordinator, landing["id"])["context"]["batch_lanes"], ["task-a"])
        trust = scenario_runs.trust(self.coordinator, "loop", "default", "loop-integration")
        self.assertEqual((bool(trust["trusted"]), trust["sha"]), (True, "f" * 40))

    def test_the_batch_waits_only_for_a_merge_that_runs(self):
        # owner, 22 Dec 2026: the batch lands after each merge stage; a queue that never emptied and
        # one merge waiting for the owner had kept everything off the integration branch for 5 days
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "task-b", sha=SHA, start_event="merge")
        self.assertTrue(self.land(), "a queued lane joins the next batch")
        self._pause(run["id"])
        self.assertTrue(self.land(), "so does one whose merge waits for the owner")
        self._set(run["id"], "RUNNING")
        self.assertFalse(self.land())

    def test_a_batch_that_can_land_does_before_the_next_stage_starts(self):
        scenario_runs.set_trust(self.coordinator, "loop", "default", "loop-integration",
                                trusted=True, sha=TRUSTED, reason="test")
        driver = loop_driver.LoopDriver(self.coordinator)
        lane = {"scenario": "loop", "project": "default", "branch": "task-b", "run_id": 0}
        with mock.patch.object(loop_driver.LoopDriver, "_integration_tip", lambda d, p, b: TRUSTED):
            self.assertFalse(driver._merge_allowed(lane), "a new stage would hold the landing back again")
            driver._land_batches()
            self.assertIsNotNone(batch_branch.landing_run(self.coordinator, self.scenario, "default"))
            self.assertFalse(driver._merge_allowed(lane))
            scenario_runs.enqueue(self.coordinator, "loop", "default", "loop-integration", sha=TRUSTED,
                                  start_event="integration_review")
            self.assertTrue(driver._merge_allowed(lane), "it cannot land during an integration review: lanes join")

    def test_lanes_join_a_waiting_landing_but_not_one_that_runs(self):
        driver = loop_driver.LoopDriver(self.coordinator)
        lane = {"scenario": "loop", "project": "default", "branch": "task-b", "run_id": 0}
        self.assertTrue(driver._merge_allowed(lane), "a lane merges whatever the integration branch's trust")
        landing = batch_branch.enqueue_landing(self.coordinator, self.scenario, "default", "merge")
        self.assertFalse(self.land(), "one landing at a time")
        # the landing waits for the integration branch's trust: the lane joins and the landing takes it
        self.assertTrue(driver._merge_allowed(lane))
        batch_branch.note_lane(self.coordinator, self.scenario, "default", branch="task-b", merged_sha="e" * 40)
        context = scenario_runs.get(self.coordinator, landing["id"])["context"]
        self.assertEqual((context["head_sha"], context["batch_lanes"]), ("e" * 40, ["task-a", "task-b"]))
        # once the landing runs, the batch's tip must not move under it
        self._pause(landing["id"])
        self.assertFalse(driver._merge_allowed(lane))

    def _pause(self, run_id):
        self._set(run_id, "PAUSED")

    def _set(self, run_id, state):
        with self.coordinator._lock:
            self.coordinator.db.execute("UPDATE scenario_runs SET state = ? WHERE id = ?", (state, run_id))
            self.coordinator.db.commit()


class TestBatchBranchGit(LoopCase):
    """The landing and the branch delete on a real origin."""

    def setUp(self):
        super().setUp()
        self.repo, self.sha = git_origin(self.tmp)   # main, and task-one one commit ahead of it
        _git("push", "origin", "origin/main:refs/heads/loop-integration", cwd=self.repo)
        _git("push", "origin", f"{self.sha}:refs/heads/{BATCH}", cwd=self.repo)
        _git("fetch", "origin", cwd=self.repo)

    def test_a_batch_cut_from_an_unmoved_integration_branch_lands_as_a_fast_forward(self):
        landed = chief_merge._fast_forward(str(self.repo), BATCH, self.sha, "loop-integration")
        _git("fetch", "origin", cwd=self.repo)
        self.assertEqual((landed["merged_sha"], landed.get("fast_forward")), (self.sha, True))
        self.assertEqual(_git("rev-parse", "origin/loop-integration", cwd=self.repo), self.sha)
        self.assertFalse(loop_git.delete_branch(str(self.repo), BATCH, "e" * 40), "only at the landed tip")
        self.assertTrue(loop_git.delete_branch(str(self.repo), BATCH, self.sha))
        _git("fetch", "--prune", "origin", cwd=self.repo)
        self.assertIsNone(loop_git.remote_sha(str(self.repo), BATCH))

    def test_a_moved_integration_branch_needs_a_merge_and_a_moved_batch_is_refused(self):
        _git("checkout", "-b", "integ", "origin/loop-integration", cwd=self.repo)
        (self.repo / "fix.txt").write_text("an integration fix\n")
        _git("add", ".", cwd=self.repo)
        _git("commit", "-m", "integration fix", cwd=self.repo)
        _git("push", "origin", "integ:loop-integration", cwd=self.repo)
        self.assertIsNone(chief_merge._fast_forward(str(self.repo), BATCH, self.sha, "loop-integration"))
        with self.assertRaises(loop_git.BranchMoved):
            chief_merge._fast_forward(str(self.repo), BATCH, "e" * 40, "loop-integration")

    def test_a_lane_updated_from_the_integration_branch_brings_only_its_own_changes_to_the_batch(self):
        """24 Nov 2026: L96 was updated from integration-work after the batch was cut; its merge
        into the batch counted integration-work's own rules edit as the lane's and asked the owner."""
        _git("checkout", "-b", "integ", "origin/loop-integration", cwd=self.repo)
        (self.repo / "rules.md").write_text("an approved rules edit on the integration branch\n")
        _git("add", ".", cwd=self.repo)
        _git("commit", "-m", "integration fix", cwd=self.repo)
        _git("push", "origin", "integ:loop-integration", cwd=self.repo)
        _git("checkout", "-b", "task-two", cwd=self.repo)   # the lane, updated from the integration branch
        (self.repo / "c.txt").write_text("the lane's own work\n")
        _git("add", ".", cwd=self.repo)
        _git("commit", "-m", "lane", cwd=self.repo)
        _git("push", "origin", "task-two", cwd=self.repo)
        lane = _git("rev-parse", "HEAD", cwd=self.repo)
        work = self.tmp / "wt"
        merge = loop_git.open_merge(self.coordinator.config, "default", str(self.repo), work,
                                    source_branch="task-two", source_sha=lane, target=BATCH,
                                    start_from="loop-integration")
        try:
            self.assertEqual(merge.changed, ("c.txt",))
            self.assertEqual((merge.conflicted, merge.overlap), ([], []))
        finally:
            loop_git.close_merge(str(self.repo), merge, work)


    def test_the_decisions_file_never_conflicts_and_is_written_fresh_in_a_merge(self):
        path = loop_adapters.decisions_path()
        _git("checkout", "-b", "integ", "origin/loop-integration", cwd=self.repo)
        (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / path).write_text("the integration branch's copy\n")
        _git("add", ".", cwd=self.repo)
        _git("commit", "-m", "decisions on integration", cwd=self.repo)
        _git("push", "origin", "integ:loop-integration", cwd=self.repo)
        _git("checkout", "-b", "task-three", "HEAD~1", cwd=self.repo)
        (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / path).write_text("the lane's older copy\n")
        (self.repo / "d.txt").write_text("the lane's own work\n")
        _git("add", ".", cwd=self.repo)
        _git("commit", "-m", "lane", cwd=self.repo)
        _git("push", "origin", "task-three", cwd=self.repo)
        lane = _git("rev-parse", "HEAD", cwd=self.repo)
        work = self.tmp / "wt3"
        merge = loop_git.open_merge(self.coordinator.config, "default", str(self.repo), work,
                                    source_branch="task-three", source_sha=lane, target="loop-integration")
        try:
            self.assertIn(path, merge.conflicted, "both sides added the file differently")
            chief_merge._refresh_decisions(self.coordinator, "default", merge)
            self.assertEqual((merge.conflicted, merge.changed), ([], ("d.txt",)))
            self.assertEqual((work / path).read_text(), loop_adapters.decisions_file(self.coordinator, "default"))
            self.assertEqual(_git("diff", "--name-only", "--diff-filter=U", cwd=work), "")
        finally:
            loop_git.close_merge(str(self.repo), merge, work)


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


class SuitesWork(DeepWork):
    """The first merge of each branch fails the whole suites of what it changes (owner, 15 Dec 2026)."""

    def merge(self, coordinator, task):
        if task["branch"] not in self.asked:
            self.asked.add(task["branch"])
            return {"unpushed_sha": "e" * 40, "merge_tests_failed": True, "merge_suites": ["query-router"],
                    "report": "suites.md", "counts": {"HIGH": 1}, "tests_base": self.tip,
                    "fix_facts": {"report_path": "suites.md", "counts": {"HIGH": 1}, "hub_records": {"F1": "Bug-7"}}}
        return super().merge(coordinator, task)


class OwnerDocumentsWork(DeepWork):
    """The branch changes one of the owner's documents."""

    def merge(self, coordinator, task):
        if task["branch"] not in self.asked:
            self.asked.add(task["branch"])
            return {"owner_decision": True, "target": "loop-integration", "source_sha": SHA, "start_sha": self.tip,
                    "owner_documents": ["work/plan-lanes.json"], "files": [],
                    "owner_documents_diff": "-Lane L3 runs after L2.\n+Lane L3 runs first."}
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
        # the change itself is on the card (owner, 5 Dec 2026: a rules change was asked without it)
        self.assertIn("+Lane L3 runs first.", card["text"])
        self.assertEqual([o["action"]["type"] for o in card["decision"]["options"]],
                         ["merge_owner_documents_undo", "merge_owner_documents_allow", "merge_change"])
        with self.assertRaises(ValueError):   # not a confirmation card
            merge_owner.accept(self.coordinator, self.run["id"])
        chief_actions.carry_out(self.coordinator, "default", card["decision"]["options"][0]["action"])
        self.run_driver(fake)
        self.assertIn("- work/plan-lanes.json", fake.fix_contexts[0]["owner_change"])
        self.assertIn("Restore these files", fake.fix_contexts[0]["owner_change"])
        self.assertEqual((fake.merged, self.states()["task-a"]), (["task-a"], ("DONE", "merge")))

    def test_a_merge_waiting_for_the_owner_always_has_a_card_to_answer(self):
        # 21 Dec 2026, M27-14: "Send back" closed the card at once; the owner's next message was
        # about something else, and the lane waited a day at its merge with nothing to answer
        from tessallite_bot import conversation
        from tessallite_bot.web import chief_front
        fake = OwnerDocumentsWork({"task-a": ["ready"], "loop-integration": ["waived"]})
        self.run_driver(fake, passes=4)
        card = self.cards()[-1]
        chief_front.decide(self.coordinator, card["id"], "change")
        self.assertIn("Describe it", test_loop.conversation_entries(self.coordinator)[-1]["text"])
        self.assertIsNone(conversation.get(self.coordinator.db, card["id"])["decision"]["resolved"],
                          "Send back keeps the card open for the change")
        self.run_driver(fake, passes=2)
        self.assertEqual(len(self.cards()), 1, "an open card is not asked again")
        # a card closed while the merge still waits (as M27-14's was): asked again, word for word
        with self.coordinator._lock:
            conversation.close(self.coordinator.db, card["id"], "the owner wrote about something else")
            self.coordinator.db.commit()
        self.run_driver(fake)
        again = self.cards()[-1]
        self.assertNotEqual(again["id"], card["id"])
        self.assertEqual((again["text"], again["details"]), (card["text"], card["details"]))
        self.assertEqual([o["action"] for o in again["decision"]["options"]],
                         [o["action"] for o in card["decision"]["options"]])
        self.assertIsNone(again["decision"]["resolved"])
        self.run_driver(fake, passes=2)
        self.assertEqual(len(self.cards()), 2, "asked again once")
        # the change described afterwards goes to a fixer and answers the card
        merge_owner.request_change(self.coordinator, self.run["id"], "Keep lane L3 after L2.")
        self.assertIsNotNone(conversation.get(self.coordinator.db, again["id"])["decision"]["resolved"])
        self.run_driver(fake)
        self.assertEqual(fake.fix_contexts[0]["owner_change"], "Keep lane L3 after L2.")
        self.assertEqual(len(self.cards()), 2, "a run that moved on is not asked again")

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


class TestMergeSuites(LoopCase):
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
        scenario_runs.enqueue(self.coordinator, "loop", "default", "task-a", sha=SHA, start_event="merge",
                              context={"head_sha": SHA, "report_path": "r"})

    def test_a_merge_whose_suites_fail_is_not_merged_and_its_failure_goes_to_a_fixer(self):
        fake = SuitesWork({"loop-integration": ["waived"]})
        self.run_driver(fake, passes=2)
        self.assertEqual(fake.merged, [], "the lane is not merged")
        self.assertEqual(len(fake.fix_contexts), 1, "a fixer takes the lane at once")
        context = fake.fix_contexts[0]
        self.assertEqual(context["report_path"], "suites.md", "the fixer works from the failed suites")
        self.assertEqual(context["hub_records"], {"F1": "Bug-7"})
        self.assertNotIn("merged_sha", context)
        trust = scenario_runs.trust(self.coordinator, "loop", "default", "loop-integration")
        self.assertEqual((trust["trusted"], trust["sha"]), (True, TRUSTED), "the integration branch is untouched")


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


class TestOpenFindingsAfterTrust(LoopCase):
    """Owner, 5 Dec 2026: only CRITICAL and HIGH block the merges; every other finding of the
    integration branch is addressed in the next fixes and checked by the next reviews."""

    def setUp(self):
        super().setUp()
        batches_on(self)
        self.scenario = self.coordinator.config.scenarios["loop"]
        self.driver = loop_driver.LoopDriver(self.coordinator)
        self.report = self.tmp / "report.md"
        self.report.write_text("- [MEDIUM] F1: a.py:1 - Minor. Detail.\n")

    def trusted(self, counts, carried=()):
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "loop-integration", sha=TRUSTED,
                                    start_event="integration_assess",
                                    context={"head_sha": TRUSTED, "report_path": str(self.report),
                                             "batch_branches": ["task-a"]})
        task = scenario_runs.claim(self.coordinator, "chief")
        with mock.patch.object(loop_driver.loop_adapters, "carried_records", lambda c, t: list(carried)), \
                mock.patch.object(issue_hub, "close_fixed_later", lambda *a, **k: None):
            self.driver._finish(task, "trusted", {"reason": "no CRITICAL or HIGH", "counts": counts}, {},
                                literal=True)
        return run

    def open_runs(self):
        with self.coordinator._lock:
            return [dict(r) for r in self.coordinator.db.execute(
                "SELECT event, context_json FROM scenario_runs WHERE subject = 'loop-integration' "
                "AND state IN ('QUEUED','RUNNING','PAUSED')")]

    def test_open_findings_get_a_fix_round_and_landings_wait_for_its_review(self):
        self.trusted({"CRITICAL": 0, "HIGH": 0, "MEDIUM": 1, "LOW": 0})
        runs = self.open_runs()
        self.assertEqual([r["event"] for r in runs], ["integration_fix"])
        self.assertIn(str(self.report), runs[0]["context_json"], "the fix works from the review just read")
        self.assertFalse(scenario_runs.trust(self.coordinator, "loop", "default", "loop-integration")["trusted"],
                         "the fix round's push is reviewed before it is trusted")

    def test_a_waiting_batch_lands_first(self):
        batch_branch.note_lane(self.coordinator, self.scenario, "default", branch="task-b", merged_sha="d" * 40)
        self.trusted({"CRITICAL": 0, "HIGH": 0, "MEDIUM": 1, "LOW": 0})
        self.assertEqual(self.open_runs(), [], "the batch's own run carries the findings")
        self.assertTrue(scenario_runs.trust(self.coordinator, "loop", "default", "loop-integration")["trusted"])

    def test_nothing_left_open_needs_no_round(self):
        self.trusted({"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0})
        self.assertEqual(self.open_runs(), [])
        self.assertTrue(scenario_runs.trust(self.coordinator, "loop", "default", "loop-integration")["trusted"])

    def test_records_of_lanes_merged_by_earlier_runs_stay_carried(self):
        old = scenario_runs.enqueue(self.coordinator, "loop", "default", "loop-integration", sha=TRUSTED,
                                    start_event="integration_review", context={"batch_branches": ["task-old"]})
        with self.coordinator._lock:
            self.coordinator.db.execute("UPDATE scenario_runs SET state = 'DONE' WHERE id = ?", (old["id"],))
            self.coordinator.db.commit()
        for lane, state in (("task-old", "DONE"), ("task-sent-back", "QUEUED")):
            run = scenario_runs.enqueue(self.coordinator, "loop", "default", lane, sha=TRUSTED,
                                        start_event="integration_review", context={})
            with self.coordinator._lock:
                self.coordinator.db.execute("UPDATE scenario_runs SET state = ? WHERE id = ?", (state, run["id"]))
                self.coordinator.db.execute("UPDATE scenario_runs SET context_json = ? WHERE id = ?",
                                            (json.dumps({"batch_branches": ["task-old", "task-sent-back"]}), old["id"]))
                self.coordinator.db.commit()
        seen = {}
        task = {"scenario": "loop", "project": "default", "branch": "loop-integration",
                "context": {"batch_branches": ["task-new"]}}
        with mock.patch.object(issue_hub, "carried",
                               lambda coordinator, project, **k: seen.update(k) or []):
            self.assertEqual(loop_driver.loop_adapters.carried_records(self.coordinator, task), [])
            # the landed batch branch's own open findings are carried too (11 Dec 2026)
            self.assertEqual(seen["merged"], ["task-old", "task-new", batch_branch.name(self.scenario)])
            self.assertEqual(set(seen["severities"]), {"CRITICAL", "HIGH", "MEDIUM", "LOW"})
            # a batch still waiting to land fixes its own records
            batch_branch.note_lane(self.coordinator, self.scenario, "default", branch="task-b", merged_sha="d" * 40)
            loop_driver.loop_adapters.carried_records(self.coordinator, task)
            self.assertEqual(seen["merged"], ["task-old", "task-new"])

    def test_a_record_a_waiting_lane_backfills_is_not_carried(self):
        # owner, 6 Dec 2026: the X lanes backfill the records merged lanes left open
        from tessallite_bot import change_requests
        change_requests.queue(self.coordinator, "default",
                              [{"branch": "lane/X99-backfill", "change": "Fix Bug-11 and Bug-12 at their root cause."}],
                              routine="loop")
        records = [{"issue_id": f"Bug-{n}", "severity": "MEDIUM"} for n in (11, 12, 13)]
        task = {"scenario": "loop", "project": "default", "branch": "loop-integration", "context": {}}
        with mock.patch.object(issue_hub, "carried", lambda coordinator, project, **k: records):
            carried = loop_driver.loop_adapters.carried_records(self.coordinator, task)
        self.assertEqual([r["issue_id"] for r in carried], ["Bug-13"])

