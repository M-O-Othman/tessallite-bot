"""The Chief of Staff attends every merge; software checks the work before it commits."""
from __future__ import annotations

import contextlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tessallite_bot import chief_merge, harness_limits, loop_adapters, loop_git, scenario_runs
from tessallite_bot.agents import AgentRun
from tessallite_bot.models import ConfigError
from tessallite_bot.tests.test_loop import LoopCase, _git, git_origin


class AttendedMerge(LoopCase):
    """origin: main (a.txt), task-one (adds b.txt); helpers make the integration branch and conflicts."""

    def setUp(self):
        super().setUp()
        self.repo, self.sha = git_origin(self.tmp)
        self.config = self.coordinator.config
        self.answers: list[dict] = []
        self.edits = None          # what the Chief does in the merge worktree before it answers
        self.prompts: list[str] = []

    def chief(self, config, context_for, cwd, env=None):
        agent = SimpleNamespace(sandbox_by_mode={"code": "danger-full-access"})
        context = context_for(agent)
        self.env = env
        if env:   # what a merge's test runs leave in its temporary folder
            Path(env["TMPDIR"], "copy").mkdir()
        with open(context.prompt_file, encoding="utf-8") as handle:
            self.prompts.append(handle.read())
        if self.edits:
            self.edits(cwd)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer   # a provider limit during the call
        return agent, AgentRun([], 0, "", "", json.dumps(answer), False)

    def attend(self, branch: str = "task-one", sha: str | None = None, context: dict | None = None,
               claim: str | None = None, owner_documents: tuple[str, ...] = ()):
        repository = SimpleNamespace(protected_branches=("main",), base_branch="main", instructions="",
                                     owner_documents=owner_documents)
        task = {"run_id": 1, "scenario": "loop", "project": "default", "branch": branch,
                "context": {"head_sha": sha or self.sha, **(context or {})}}
        if claim:
            task["claim_token"] = claim
        with mock.patch.object(type(self.config), "repository", lambda _self, name: repository), \
                mock.patch.object(loop_git, "local_checkout", lambda config, project: str(self.repo)), \
                mock.patch.object(harness_limits, "run_chief", self.chief):
            return chief_merge.attend(self.coordinator, task)

    def integration_with(self, name: str, text: str) -> str:
        """loop-integration from main with one more commit that writes ``name``."""
        _git("checkout", "-B", "loop-integration", "main", cwd=self.repo)
        (self.repo / name).write_text(text)
        _git("add", ".", cwd=self.repo)
        _git("commit", "-m", f"integration {name}", cwd=self.repo)
        _git("push", "-f", "origin", "loop-integration", cwd=self.repo)
        return _git("rev-parse", "HEAD", cwd=self.repo)

    def remote(self, branch: str) -> str | None:
        _git("fetch", "origin", cwd=self.repo)
        return loop_git.remote_sha(str(self.repo), branch)

    @staticmethod
    def merged(**extra) -> dict:
        return {"outcome": "merged", "files": [], "tests": {"run": "", "passed": True, "summary": ""},
                "reason": "clean", **extra}


class TestMergeInProgress(LoopCase):
    def test_the_chief_in_the_chat_sees_what_its_running_merge_is_doing(self):
        from tessallite_bot import scenario_runs
        from tessallite_bot.web import chief_front
        scenario_runs.enqueue(self.coordinator, "loop", "default", "task-a", sha="a" * 40, start_event="merge")
        task = scenario_runs.claim(self.coordinator, "merger")
        log = self.tmp / "agent.log"
        log.write_text("[stderr] hook: PostToolUse\n[stderr] 6 failed, 8710 deselected in 30.87s\n"
                       "[stderr] checking the failures on the base commit\n")
        steps = self.tmp / "steps.txt"
        steps.write_text("STEP read the conflicts: done - 4 conflicted files\n"
                         "STEP run focused tests: failed - 6 of 30 failed\n")
        scenario_runs.attach(self.coordinator, task["run_id"], task["claim_token"],
                             {"merge_log": str(log), "merge_progress": str(steps)})
        merging = chief_front._facts(self.coordinator, "default")["merges_in_progress"]
        self.assertEqual(merging[0]["branch"], "task-a")
        # followed as a task: the reported steps, the last one is where the merge is
        self.assertEqual([(s["step"], s["state"]) for s in merging[0]["steps"]],
                         [("read the conflicts", "done"), ("run focused tests", "failed")])
        self.assertEqual(merging[0]["latest_activity"],
                         ["6 failed, 8710 deselected in 30.87s", "checking the failures on the base commit"])


class TestCleanMerge(AttendedMerge):
    def test_even_a_clean_merge_is_attended_then_committed_with_both_parents(self):
        self.answers = [self.merged()]
        result = self.attend()
        self.assertTrue(result["created"])
        self.assertEqual(self.remote("loop-integration"), result["merged_sha"])
        parents = _git("rev-list", "--parents", "-n", "1", result["merged_sha"], cwd=self.repo).split()[1:]
        self.assertEqual(parents[1], self.sha)
        self.assertEqual(len(self.prompts), 1, "the Chief of Staff attended the merge")
        self.assertEqual(result["resolved_by"], "none")

    def test_the_owners_decision_for_the_merge_is_in_the_chiefs_brief(self):
        self.answers = [self.merged()]
        self.attend(context={"merge_guidance": "Use integration-work's statistics source."})
        self.assertIn("Use integration-work's statistics source.", self.prompts[-1])
        self.assertIn("it is the owner's decision", self.prompts[-1])

    def test_the_merge_works_in_its_own_temporary_folder_and_it_is_removed(self):
        self.answers = [self.merged()]
        self.attend()
        scratch = Path(self.env["TESSALLITE_BOT_SCRATCH"])
        self.assertEqual(Path(self.env["TMPDIR"]).parent, scratch)
        self.assertFalse(scratch.exists(), "what the merge left in its temporary folder is gone")
        self.assertEqual(scratch.parent, loop_git.merge_scratch_root(self.config))
        # 5 Dec 2026: scratch folders of merges a restart cut off filled the shared disk; the loop's
        # start removes them
        left = loop_git.merge_scratch_root(self.config) / "merge-scratch-cut-off"
        (left / "tmp").mkdir(parents=True)
        (left / "full-gate.log").write_text("gate output")
        with mock.patch.object(loop_git, "local_checkout", lambda config, project: str(self.repo)):
            loop_git.prune_merge_worktrees(self.config)
        self.assertFalse(left.exists())

    def test_a_routine_without_a_review_merges_the_branch_as_enrolled(self):
        self.answers = [self.merged()]
        result = self.attend(context={"head_sha": None, "submitted_sha": self.sha})
        self.assertEqual(self.remote("loop-integration"), result["merged_sha"])
    def test_refuses_unreviewed_commits_and_protected_targets(self):
        with self.assertRaises(ConfigError) as drift:
            self.attend(sha="c" * 40)
        self.assertIsInstance(drift.exception, loop_git.BranchMoved)
        repository = SimpleNamespace(protected_branches=("main",), base_branch="main")
        with mock.patch.object(type(self.config), "repository", lambda _self, name: repository):
            with self.assertRaises(ConfigError) as protected:
                loop_git.open_merge(self.config, "default", str(self.repo), self.tmp / "wt",
                                    source_branch="task-one", source_sha=self.sha, target="main")
        self.assertIn("protected", str(protected.exception))
        self.assertIsNone(self.remote("loop-integration"))
        self.assertEqual(self.prompts, [], "nothing to attend")


class TestOwnerDocuments(AttendedMerge):
    """22 Nov 2026: a fixer rewrote a lane's acceptance in the plan, and the merge took it in."""

    def test_a_branch_that_changes_an_owner_document_waits_for_the_owner_and_merges_once_allowed(self):
        result = self.attend(owner_documents=("docs/decisions/*", "b.txt"))   # task-one adds b.txt
        self.assertTrue(result["owner_decision"])
        self.assertEqual(result["owner_documents"], ["b.txt"])
        self.assertIn("+++ b/b.txt", result["owner_documents_diff"])   # what the owner decides on
        self.assertEqual(self.prompts, [], "the Chief is not asked before the owner decides")
        self.assertIsNone(self.remote("loop-integration"), "nothing is merged")
        self.answers = [self.merged()]
        allowed = self.attend(owner_documents=("b.txt",), context={"owner_documents_allowed": self.sha})
        self.assertEqual(self.remote("loop-integration"), allowed["merged_sha"])
        # the Chief merging it is told which files are the owner's (3 Dec 2026, #182-#185)
        self.assertIn("matching these path patterns (* also\nmatches /): b.txt", self.prompts[-1])

    def test_owner_documents_changed_only_on_the_integration_branch_do_not_count(self):
        self.integration_with("CLAUDE.md", "rules\n")
        self.answers = [self.merged()]
        result = self.attend(owner_documents=("CLAUDE.md",))
        self.assertNotIn("owner_decision", result)
        self.assertEqual(self.remote("loop-integration"), result["merged_sha"])

    def test_a_branch_whose_owner_document_change_is_already_on_the_integration_branch_merges(self):
        # 10 Dec 2026: lane/L100 carried the owner's own rules commit, already word for word on
        # integration-work, and waited for the owner although the merge changed no rule text
        self.integration_with("b.txt", "task\n")   # what task-one writes
        self.answers = [self.merged()]
        result = self.attend(owner_documents=("b.txt",))
        self.assertNotIn("owner_decision", result)
        self.assertEqual(self.remote("loop-integration"), result["merged_sha"])


class TestConflicts(AttendedMerge):
    def setUp(self):
        super().setUp()
        self.start = self.integration_with("b.txt", "integration\n")   # task-one writes b.txt too

    def test_a_straightforward_conflict_is_resolved_tested_and_merged_without_a_review(self):
        def resolve(cwd):
            (Path(cwd) / "b.txt").write_text("integration\ntask\n")
            _git("add", "b.txt", cwd=Path(cwd))
        self.edits = resolve
        self.answers = [self.merged(files=[{"file": "b.txt", "kind": "straightforward", "why": "two entries"}])]
        result = self.attend()
        self.assertEqual(result["conflicts"], ["b.txt"])
        self.assertEqual(result["resolved_by"], "chief")
        self.assertIn("- b.txt", self.prompts[0])
        self.assertEqual(_git("show", f"{result['merged_sha']}:b.txt", cwd=self.repo), "integration\ntask")

    def test_a_deep_conflict_goes_to_the_owner_and_nothing_is_merged(self):
        self.answers = [{"outcome": "owner_decision", "files": [{
            "file": "b.txt", "kind": "deep", "why": "both rewrite the same rule",
            "branch_side": "adds task", "integration_side": "adds integration"}], "tests": {}, "reason": "deep"}]
        result = self.attend()
        self.assertTrue(result["owner_decision"])
        self.assertEqual([f["file"] for f in result["files"]], ["b.txt"])
        self.assertEqual(self.remote("loop-integration"), self.start)

    def test_a_resolution_that_changes_other_files_or_fails_its_tests_goes_to_the_owner(self):
        def overreach(cwd):
            (Path(cwd) / "b.txt").write_text("integration\ntask\n")
            (Path(cwd) / "a.txt").write_text("rewritten\n")
            _git("add", "b.txt", "a.txt", cwd=Path(cwd))
        self.edits = overreach
        # the first answer and both repair rounds leave a.txt changed without naming it
        self.answers = [self.merged(files=[{"file": "b.txt", "kind": "straightforward"}])] * 3
        result = self.attend()
        # a judgement call after the repairs: the owner is asked to confirm, nothing is merged
        self.assertTrue(result["owner_decision"])
        self.assertTrue(result["confirm"])
        self.assertIn("outside the conflicts", result["reason"])
        self.assertEqual(len(result["repaired"]), 2)
        self.assertIn("Software checked your work", self.prompts[-1])
        self.assertEqual(self.remote("loop-integration"), self.start)
        self.assertIn("a.txt", result["saved"]["files"], "every change Elkabeer made is kept for the owner")
        first = result


        def resolve(cwd):
            (Path(cwd) / "b.txt").write_text("integration\ntask\n")
            _git("add", "b.txt", cwd=Path(cwd))
        self.edits = resolve
        self.answers = [self.merged(files=[{"file": "b.txt", "kind": "straightforward"}],
                                    tests={"run": "pytest", "passed": False, "summary": "1 failed"})] * 3
        failing = self.attend()
        self.assertTrue(failing["owner_decision"])
        self.assertIn("tests", failing["reason"])
        self.assertTrue(failing["confirm"], "failing tests are a judgement call, not a block")

        # the owner confirms: the merge is committed exactly as Elkabeer left it, without asking it again
        flag = {"problem": first["reason"], "also_changed": [], "source_sha": first["source_sha"]}
        self.edits, self.answers = None, []
        confirmed = self.attend(context={"merge_saved": first["saved"], "merge_accepted": flag})
        self.assertEqual(confirmed["confirmed_by_owner"], first["reason"])
        self.assertEqual(_git("show", f"{confirmed['merged_sha']}:a.txt", cwd=self.repo), "rewritten")
        self.assertEqual(_git("show", f"{confirmed['merged_sha']}:b.txt", cwd=self.repo), "integration\ntask")

    def test_a_file_the_merge_needs_is_added_when_the_chief_names_it(self):
        # both sides add a migration: the merge needs a third that joins the two heads
        def resolve(cwd):
            (Path(cwd) / "b.txt").write_text("integration\ntask\n")
            (Path(cwd) / "0003_merge_heads.py").write_text("down_revision = ('0001', '0002')\n")
            _git("add", "b.txt", "0003_merge_heads.py", cwd=Path(cwd))
        self.edits = resolve
        self.answers = [self.merged(files=[{"file": "b.txt", "kind": "straightforward"}],
                                    also_changed=[{"file": "0003_merge_heads.py", "why": "joins two heads"}],
                                    tests={"run": "pytest", "passed": True, "summary": "ok"})]
        result = self.attend()
        self.assertNotIn("owner_decision", result)
        self.assertIn("also_changed", self.prompts[0])
        self.assertEqual(_git("show", f"{result['merged_sha']}:0003_merge_heads.py", cwd=self.repo),
                         "down_revision = ('0001', '0002')")

    def test_the_chief_repairs_what_the_check_found_and_the_merge_completes(self):
        def resolve(cwd):
            (Path(cwd) / "b.txt").write_text("integration\ntask\n")
            (Path(cwd) / "0003_merge_heads.py").write_text("down_revision = ('0001', '0002')\n")
            _git("add", "b.txt", "0003_merge_heads.py", cwd=Path(cwd))
        self.edits = resolve
        listed = [{"file": "b.txt", "kind": "straightforward"}]
        self.answers = [self.merged(files=listed, tests={"run": "pytest", "passed": True, "summary": "ok"}),
                        self.merged(files=listed, tests={"run": "pytest", "passed": True, "summary": "ok"},
                                    also_changed=[{"file": "0003_merge_heads.py", "why": "joins two heads"}])]
        result = self.attend()
        self.assertNotIn("owner_decision", result)
        self.assertEqual(len(result["repaired"]), 1)
        self.assertIn("0003_merge_heads.py", self.prompts[1])
        self.assertTrue(result["merged_sha"])

    def test_an_unclassified_conflict_or_a_left_marker_is_never_merged(self):
        self.answers = [self.merged()] * 3   # "merged" without naming or resolving the conflicted file
        self.assertTrue(self.attend()["owner_decision"])

        def markers(cwd):
            (Path(cwd) / "b.txt").write_text("<<<<<<< HEAD\nintegration\n=======\ntask\n>>>>>>> x\n")
            _git("add", "b.txt", cwd=Path(cwd))
        self.edits = markers
        self.answers = [self.merged(files=[{"file": "b.txt", "kind": "straightforward"}])] * 3
        result = self.attend()
        self.assertTrue(result["owner_decision"])
        self.assertIn("conflict markers", result["reason"])

    def test_the_chief_reconciles_a_deep_conflict_and_it_merges_once_its_tests_pass(self):
        def reconcile(cwd):
            (Path(cwd) / "b.txt").write_text("integration and task\n")
            _git("add", "b.txt", cwd=Path(cwd))
        self.edits = reconcile
        deep = [{"file": "b.txt", "kind": "deep", "why": "both rewrite the rule"}]
        # the first answer's tests fail; its repair round passes them, in the same merge
        self.answers = [self.merged(files=deep, tests={"run": "pytest", "passed": False, "summary": "1 failed"}),
                        self.merged(files=deep, tests={"run": "pytest", "passed": True, "summary": "ok"})]
        result = self.attend()
        self.assertIn("tests", result["repaired"][0])
        self.assertIn("Reconcile deep files too", self.prompts[-1])
        self.assertEqual(_git("show", f"{result['merged_sha']}:b.txt", cwd=self.repo), "integration and task")

    def test_a_file_both_sides_changed_cleanly_may_be_reconciled_and_needs_its_tests(self):
        # c.txt: both sides change different lines, so git merges it without a conflict
        _git("checkout", "main", cwd=self.repo)
        (self.repo / "c.txt").write_text("one\ntwo\nthree\n")
        _git("add", ".", cwd=self.repo); _git("commit", "-m", "c", cwd=self.repo); _git("push", "origin", "main", cwd=self.repo)
        for branch, text in (("loop-integration", "ONE\ntwo\nthree\n"), ("task-two", "one\ntwo\nTHREE\n")):
            _git("checkout", "-B", branch, "main", cwd=self.repo)
            (self.repo / "c.txt").write_text(text)
            _git("commit", "-am", branch, cwd=self.repo); _git("push", "-f", "origin", branch, cwd=self.repo)
        sha = _git("rev-parse", "HEAD", cwd=self.repo)

        def reconcile(cwd):
            (Path(cwd) / "c.txt").write_text("ONE\ntwo\nTHREE, both\n")
            _git("add", "c.txt", cwd=Path(cwd))
        self.edits = reconcile
        deep = [{"file": "c.txt", "kind": "deep", "why": "both change the list"}]
        self.answers = [self.merged(files=deep, tests={"run": "", "passed": False, "summary": "not run"}),
                        self.merged(files=deep, tests={"run": "pytest", "passed": True, "summary": "ok"})]
        result = self.attend("task-two", sha)
        self.assertIn("tests", result["repaired"][0])
        self.assertEqual(result["overlap"], ["c.txt"])
        self.assertEqual(_git("show", f"{result['merged_sha']}:c.txt", cwd=self.repo), "ONE\ntwo\nTHREE, both")

    def test_the_merge_reports_its_steps_on_the_merge_task(self):
        import re
        from tessallite_bot import task_ledger
        work = task_ledger.create(self.coordinator.db, title="merge", project="default",
                                  owner="Chief of Staff", source_type="scenario")
        self.coordinator.db.commit()

        def resolve(cwd):
            progress = re.search(r"append one line to the file (\S+):", self.prompts[-1]).group(1)
            Path(progress).write_text("STEP resolve b.txt: done - kept both entries\n"
                                      "STEP run focused tests: done - 3 passed\n")
            (Path(cwd) / "b.txt").write_text("integration\ntask\n")
            _git("add", "b.txt", cwd=Path(cwd))
        self.edits = resolve
        self.answers = [self.merged(files=[{"file": "b.txt", "kind": "straightforward"}],
                                    tests={"run": "pytest", "passed": True, "summary": "ok"})]
        repository = SimpleNamespace(protected_branches=("main",), base_branch="main", instructions="", owner_documents=())
        task = {"run_id": 1, "scenario": "loop", "project": "default", "branch": "task-one",
                "work_task": work["id"], "context": {"head_sha": self.sha}}
        with mock.patch.object(type(self.config), "repository", lambda _self, name: repository), \
                mock.patch.object(loop_git, "local_checkout", lambda config, project: str(self.repo)), \
                mock.patch.object(harness_limits, "run_chief", self.chief):
            self.assertTrue(chief_merge.attend(self.coordinator, task)["merged_sha"])
        steps = task_ledger.get(self.coordinator.db, work["id"])["steps"]
        self.assertEqual([s["step"] for s in steps], ["resolve b.txt", "run focused tests"])

    def test_a_target_deleted_during_the_merge_is_not_recreated(self):
        # ported from bot-integration: the push is a compare-and-swap on the tip the merge started
        # from; an ordinary push would recreate a branch deleted meanwhile
        def resolve_while_the_target_is_deleted(cwd):
            (Path(cwd) / "b.txt").write_text("integration\ntask\n")
            _git("add", "b.txt", cwd=Path(cwd))
            _git("push", "-q", "origin", "--delete", "loop-integration", cwd=self.repo)
        self.edits = resolve_while_the_target_is_deleted
        self.answers = [self.merged(files=[{"file": "b.txt", "kind": "straightforward"}],
                                    tests={"run": "pytest", "passed": True, "summary": "ok"})]
        with self.assertRaises(ConfigError):
            self.attend()
        self.assertIsNone(self.remote("loop-integration"))

    def test_only_a_contradiction_reaches_the_owner_and_the_resolved_files_are_kept(self):
        # owner 29 Oct: one contradiction no longer throws away every file the Chief reconciled
        _git("checkout", "main", cwd=self.repo)
        _git("checkout", "-B", "task-three", "main", cwd=self.repo)
        for name in ("b.txt", "c.txt"):
            (self.repo / name).write_text(f"task {name}\n")
        _git("add", ".", cwd=self.repo); _git("commit", "-m", "task three", cwd=self.repo)
        _git("push", "-f", "origin", "task-three", cwd=self.repo)
        sha = _git("rev-parse", "HEAD", cwd=self.repo)
        _git("checkout", "loop-integration", cwd=self.repo)
        (self.repo / "c.txt").write_text("integration c.txt\n")
        _git("add", ".", cwd=self.repo); _git("commit", "-m", "integration c", cwd=self.repo)
        _git("push", "origin", "loop-integration", cwd=self.repo)

        def resolve_c_only(cwd):
            (Path(cwd) / "c.txt").write_text("integration c.txt\ntask c.txt\n")
            _git("add", "c.txt", cwd=Path(cwd))
        self.edits = resolve_c_only
        files = [{"file": "c.txt", "kind": "deep", "why": "both add an entry"},
                 {"file": "b.txt", "kind": "contradiction", "why": "the two sides promise different numbers",
                  "branch_side": "shows rounded values", "integration_side": "shows exact values"}]
        self.answers = [{"outcome": "owner_decision", "files": files,
                         "tests": {"run": "pytest", "passed": True, "summary": "ok"}, "reason": "one contradiction"}]
        first = self.attend("task-three", sha)
        self.assertEqual([f["file"] for f in first["files"]], ["b.txt"])
        self.assertIn("c.txt", first["saved"]["files"])

        self.edits = None
        self.answers = [self.merged(tests={"run": "pytest", "passed": True, "summary": "ok"})]
        second = self.attend("task-three", sha, context={"merge_resolutions": {"b.txt": "integration"},
                                                        "merge_saved": first["saved"]})
        self.assertEqual(second["kept_from_earlier"], ["c.txt"])
        self.assertNotIn("owner_decision", second, second.get("reason"))
        self.assertIn("c.txt (resolved in an earlier attempt)", self.prompts[-1])
        self.assertEqual(_git("show", f"{second['merged_sha']}:c.txt", cwd=self.repo),
                         "integration c.txt\ntask c.txt")
        self.assertEqual(_git("show", f"{second['merged_sha']}:b.txt", cwd=self.repo), "integration")

    def test_a_failed_merge_call_keeps_what_was_resolved_for_the_next_attempt(self):
        # owner 30 Oct: a capacity refusal 45 minutes into a merge lost every resolution
        _git("checkout", "main", cwd=self.repo)
        _git("checkout", "-B", "task-four", "main", cwd=self.repo)
        (self.repo / "c.txt").write_text("task c.txt\n")
        _git("add", ".", cwd=self.repo); _git("commit", "-m", "task four", cwd=self.repo)
        _git("push", "-f", "origin", "task-four", cwd=self.repo)
        sha = _git("rev-parse", "HEAD", cwd=self.repo)
        _git("checkout", "loop-integration", cwd=self.repo)
        (self.repo / "c.txt").write_text("integration c.txt\n")
        _git("add", ".", cwd=self.repo); _git("commit", "-m", "integration c", cwd=self.repo)
        _git("push", "origin", "loop-integration", cwd=self.repo)

        def resolve_then_refused(cwd):
            (Path(cwd) / "c.txt").write_text("integration c.txt\ntask c.txt\n")
            (Path(cwd) / "a.txt").write_text("a.txt as the Chief left it\n")
            _git("add", "c.txt", "a.txt", cwd=Path(cwd))
            raise loop_adapters.ProviderError("Selected model is at capacity")
        self.edits = resolve_then_refused
        attached: list[dict] = []
        with mock.patch.object(scenario_runs, "attach", lambda c, run, token, facts: attached.append(facts)):
            with self.assertRaises(loop_adapters.ProviderError):
                self.attend("task-four", sha, claim="t")
        saved = next(f["merge_saved"] for f in attached if "merge_saved" in f)
        self.assertEqual(sorted(saved["files"]), ["a.txt", "c.txt"])

        # another lane lands before the next attempt (15 Dec 2026: a merge stage pushes after each
        # lane); it changes a.txt and leaves c.txt alone
        (self.repo / "a.txt").write_text("a.txt from another lane\n")
        (self.repo / "d.txt").write_text("another lane\n")
        _git("add", ".", cwd=self.repo); _git("commit", "-m", "another lane", cwd=self.repo)
        _git("push", "origin", "loop-integration", cwd=self.repo)

        self.edits = None
        self.answers = [self.merged(tests={"run": "pytest", "passed": True, "summary": "ok"})]
        second = self.attend("task-four", sha, context={"merge_saved": saved})
        self.assertEqual(second["kept_from_earlier"], ["c.txt"])
        self.assertEqual(_git("show", f"{second['merged_sha']}:c.txt", cwd=self.repo),
                         "integration c.txt\ntask c.txt")
        self.assertEqual(_git("show", f"{second['merged_sha']}:a.txt", cwd=self.repo), "a.txt from another lane")

    def test_the_owners_side_is_taken_exactly(self):
        self.answers = [self.merged()]
        result = self.attend(context={"merge_resolutions": {"b.txt": "integration"}})
        self.assertEqual(result["resolved_by"], "owner")
        self.assertIn("b.txt (integration)", self.prompts[0])
        self.assertEqual(_git("show", f"{result['merged_sha']}:b.txt", cwd=self.repo), "integration")


class TestMergeStage(AttendedMerge):
    """Every lane waiting at the merge step merges together: one worktree, one gate, one push."""

    def lane(self, name: str, path: str) -> str:
        _git("checkout", "-B", name, "main", cwd=self.repo)
        (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / path).write_text(f"{name}\n")
        _git("add", ".", cwd=self.repo)
        _git("commit", "-m", name, cwd=self.repo)
        _git("push", "-f", "origin", name, cwd=self.repo)
        return _git("rev-parse", "HEAD", cwd=self.repo)

    def stage(self, *lanes: tuple[str, str], on_decided=None):
        repository = SimpleNamespace(protected_branches=("main",), base_branch="main", instructions="",
                                     owner_documents=())
        tasks = [{"run_id": i, "scenario": "loop", "project": "default", "branch": branch,
                  "context": {"head_sha": sha}} for i, (branch, sha) in enumerate(lanes, 1)]
        with mock.patch.object(type(self.config), "repository", lambda _self, name: repository), \
                mock.patch.object(loop_git, "local_checkout", lambda config, project: str(self.repo)), \
                mock.patch.object(harness_limits, "run_chief", self.chief):
            return chief_merge.attend_stage(self.coordinator, tasks, on_decided=on_decided)

    @staticmethod
    def gate(passed: bool = True) -> dict:
        return {"also_changed": [], "tests": {"run": "gate", "passed": passed, "summary": "gate"}, "reason": "ok"}

    def test_the_waiting_lanes_merge_together_with_one_gate_and_one_push(self):
        two = self.lane("task-two", "c.txt")
        self.answers = [self.merged(), self.merged(), self.gate()]
        results = self.stage(("task-one", self.sha), ("task-two", two))
        tip = self.remote("loop-integration")
        self.assertEqual(results[2]["merged_sha"], tip, "the last lane's merge is the pushed tip")
        self.assertEqual(_git("rev-parse", f"{tip}^1", cwd=self.repo), results[1]["merged_sha"])
        self.assertEqual(_git("show", f"{tip}:b.txt", cwd=self.repo), "task")
        self.assertEqual(_git("show", f"{tip}:c.txt", cwd=self.repo), "task-two")
        self.assertIn("Do not run the project's full gate for this lane", self.prompts[0])
        # owner, 11 Dec 2026: merges run narrow tests only; full gates held cleo and stalled lane tests
        for prompt in (self.prompts[0], self.prompts[2]):
            self.assertIn("Never run the project's full gate or a whole service suite", prompt)
            self.assertNotIn("run the project's full gate on", prompt)
        self.assertIn("- task-one\n- task-two", self.prompts[2], "one gate over both lanes")
        start = _git("rev-parse", f"{results[1]['merged_sha']}^1", cwd=self.repo)
        self.assertIn(f"at {start}", self.prompts[2], "the gate compares with the tip before the stage's first lane")

    def test_a_lane_whose_branch_moved_drops_out_and_the_others_merge(self):
        self.lane("task-two", "c.txt")
        self.answers = [self.merged(), self.gate()]
        decided = []
        results = self.stage(("task-two", "d" * 40), ("task-one", self.sha),
                             on_decided=lambda task, outcome: decided.append((task["run_id"], outcome, len(self.prompts))))
        self.assertIsInstance(results[1], loop_git.BranchMoved)
        self.assertEqual(self.remote("loop-integration"), results[2]["merged_sha"])
        # the lane that dropped out moves on before the next lane is merged, not when the stage ends
        self.assertEqual([(run, prompts) for run, _, prompts in decided], [(1, 0)])
        self.assertIs(decided[0][1], results[1])

    def test_a_failed_stage_gate_keeps_the_pushed_lanes_and_records_the_failure(self):
        # owner, 8 Dec 2026: lanes are pushed one by one, so a failed gate no longer discards them
        two = self.lane("task-two", "c.txt")
        self.answers = [self.merged(), self.merged(), self.gate(False), self.gate(False), self.gate(False)]
        registered = []
        with mock.patch.object(chief_merge.issue_hub, "register",
                               lambda coordinator, project, branch, report, **kw: registered.append((branch, report))
                               or {"F1": "Bug-9"}):
            results = self.stage(("task-one", self.sha), ("task-two", two))
        self.assertEqual(self.remote("loop-integration"), results[2]["merged_sha"])
        self.assertIn("the gate did not pass", results[1]["stage_gate_problem"])
        self.assertIn("Bug-9", results[2]["note"])
        self.assertEqual(len(registered), 1)
        self.assertIn("[HIGH] F1: loop-integration", registered[0][1])
        self.assertIn("task-one, task-two", registered[0][1])

    def suites(self, *messages: str):
        """lane-tests stands in for the whole suites: each run answers the next message; the
        requests it was given are kept in ``self.specs``."""
        self.specs: list[str] = []
        answers = list(messages)

        def run(agent, context, cwd, env=None, grace_seconds=None, paused=None):
            self.specs.append(Path(context.prompt_file).read_text(encoding="utf-8"))
            return AgentRun([], 0, answers[0], "", answers.pop(0), False)

        real = loop_adapters.settings()
        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch.object(chief_merge, "run_agent", run))
        stack.enter_context(mock.patch.object(loop_adapters, "settings",
                                              lambda: {**real, "lane_tests_agent": "fakeagent"}))
        return stack

    def test_a_lane_whose_service_suites_fail_is_not_merged_and_the_next_lane_is(self):
        # owner, 15 Dec 2026: a merge runs the whole suite of each service it changes before it
        # lands; on 14 Dec a lane's break passed as "older" and every lane after it failed
        two = self.lane("task-two", "tessallite/services/query-router/src/x.py")
        three = self.lane("task-three", "tessallite/frontend/src/y.ts")
        start = _git("rev-parse", "main", cwd=self.repo)
        self.answers = [self.merged(), self.merged(), self.gate()]
        registered = []
        decided = []
        with self.suites("LANE-TESTS: failed\nFAILING: tests/test_x.py\n- query-router (whole suite): exit 1 in 30s",
                         "LANE-TESTS: passed\n- frontend (whole suite): exit 0 in 20s"), \
                mock.patch.object(loop_adapters.issue_hub, "register_report",
                                  lambda coordinator, project, branch, path, **kw:
                                  registered.append((branch, Path(path).read_text())) or ({"F1": "Bug-7"}, "")):
            results = self.stage(("task-two", two), ("task-three", three),
                                 on_decided=lambda task, outcome: decided.append((task["run_id"], len(self.specs))))
        self.assertEqual(self.specs, [f"SUITE query-router\nBASE {start}\n", f"SUITE frontend\nBASE {start}\n"])
        # 21 Dec 2026: the failed lane goes to its fixer before the next lane's suites, and the
        # pushed lane waits for the gate (it is not reported early)
        self.assertEqual(decided, [(1, 1)])
        failed = results[1]
        self.assertTrue(failed["merge_tests_failed"])
        self.assertNotIn("merged_sha", failed, "an unpushed merge never moves the integration tip")
        self.assertEqual(failed["fix_facts"]["hub_records"], {"F1": "Bug-7"})
        self.assertEqual(registered[0][0], "task-two")
        self.assertIn("[HIGH] F1: tests/test_x.py", registered[0][1])
        tip = self.remote("loop-integration")
        self.assertEqual(tip, results[2]["merged_sha"])
        self.assertEqual(_git("rev-parse", f"{tip}^1", cwd=self.repo), start, "task-three merged onto the tip alone")
        files = _git("ls-tree", "-r", "--name-only", tip, cwd=self.repo).splitlines()
        self.assertIn("tessallite/frontend/src/y.ts", files)
        self.assertNotIn("tessallite/services/query-router/src/x.py", files)

    def test_a_lane_whose_suites_cannot_run_is_not_merged(self):
        two = self.lane("task-two", "tessallite/services/query-router/src/x.py")
        self.answers = [self.merged()]
        with self.suites("LANE-TESTS: not run - no scripts/run-like-ci.sh in /work"):
            results = self.stage(("task-two", two))
        self.assertIsInstance(results[1], ConfigError)
        self.assertIn("could not run", str(results[1]))
        tip = self.remote("loop-integration")
        if tip:
            self.assertNotIn("tessallite/services/query-router/src/x.py",
                             _git("ls-tree", "-r", "--name-only", tip, cwd=self.repo).splitlines())

    def test_each_lane_is_pushed_before_the_next_and_a_limit_keeps_the_pushed_ones(self):
        two = self.lane("task-two", "c.txt")
        self.answers = [self.merged(), loop_adapters.ProviderError("You've hit your session limit")]
        results = self.stage(("task-one", self.sha), ("task-two", two))
        self.assertEqual(self.remote("loop-integration"), results[1]["merged_sha"], "the first lane was pushed")
        self.assertIn("gate did not complete", results[1]["stage_gate_problem"])
        self.assertIsInstance(results[2], loop_adapters.ProviderError)

    def test_a_failed_gate_call_keeps_every_lane_already_decided(self):
        # 16 Dec 2026: the gate's Chief call failed after 7 hours of suites and every lane of the
        # stage went back to the merge step, the pushed one and those whose suites failed included
        two = self.lane("task-two", "tessallite/services/query-router/src/x.py")
        three = self.lane("task-three", "tessallite/frontend/src/y.ts")
        self.answers = [self.merged(), self.merged(),
                        ConfigError("the Chief of Staff could not attend the merge (exit 1)")]
        with self.suites("LANE-TESTS: failed\nFAILING: tests/test_x.py\n- query-router (whole suite): exit 1 in 30s",
                         "LANE-TESTS: passed\n- frontend (whole suite): exit 0 in 20s"), \
                mock.patch.object(loop_adapters.issue_hub, "register_report",
                                  lambda coordinator, project, branch, path, **kw: ({"F1": "Bug-7"}, "")):
            results = self.stage(("task-two", two), ("task-three", three))
        self.assertTrue(results[1]["merge_tests_failed"], "the failed suites still send the lane to a fixer")
        self.assertEqual(self.remote("loop-integration"), results[2]["merged_sha"], "the pushed lane stays merged")
        self.assertIn("could not attend", results[2]["stage_gate_problem"])
