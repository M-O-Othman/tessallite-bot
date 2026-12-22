"""The scenario loop: configured policy, generic driver flow, integration trust, git facts."""
from __future__ import annotations

import dataclasses
import json

import shutil
import subprocess
import tempfile
import time
import unittest
from concurrent.futures import wait
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tessallite_bot import chief_merge, loop_adapters, loop_driver, loop_git, scenario_runs
from tessallite_bot.config import load_config
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.tests.helpers import switch_on_routines
from tessallite_bot.models import ConfigError
from tessallite_bot.scenario_defs import ScenarioPolicy, parse_scenarios
from tessallite_bot.tests.test_web import build_test_config

LOOP_TOML = """
[operators.ada]
display_name = "Ada"
avatar = "compass"
machine = "localtest"
allowed_harnesses = ["fakeagent"]
description = "Fixer"
personality = "Calm"

[operators.bo]
display_name = "Bo"
avatar = "prism"
machine = "localtest"
allowed_harnesses = ["fakeagent"]
description = "Fixer"
personality = "Quick"

[tools.review]
label = "Review"
description = "Review a branch"
adapter = "gpt_bridge"
enabled = true

[tools.chief]
label = "Chief"
description = "Decide"
adapter = "chief_of_staff"
enabled = true

[tools.fixer]
label = "Fixer"
description = "Fix"
adapter = "fixer_bot"
enabled = true

[tools.merger]
label = "Merge"
description = "Merge"
adapter = "chief_merge"
enabled = true

[scenarios.loop]
enabled = true
projects = ["default"]
start_event = "queued"
integration_branch = "loop-integration"

[scenarios.loop.policy]
blocking_severities = ["CRITICAL", "HIGH"]
minor_severities = ["MEDIUM", "LOW"]
approving_outcomes = ["ready"]
clean_outcomes = ["trusted"]
waiver_outcomes = ["waived"]
trust_outcomes = ["trusted", "waived"]
fallback_outcome = "needs_fix"
integration_start_event = "integration_review"

[scenarios.loop.steps.queued]
task = "Review"
tool = "review"
[scenarios.loop.steps.queued.outcomes]
reported = "assess"
failed = "$blocked"

[scenarios.loop.steps.assess]
task = "Assess"
tool = "chief"
[scenarios.loop.steps.assess.outcomes]
needs_fix = "fix"
ready = "merge"

[scenarios.loop.steps.fix]
task = "Fix"
tool = "fixer"
[scenarios.loop.steps.fix.outcomes]
pushed = "queued"
failed = "$blocked"

[scenarios.loop.steps.merge]
task = "Merge"
tool = "merger"
[scenarios.loop.steps.merge.outcomes]
merged = "$done"
failed = "$blocked"

[scenarios.loop.steps.integration_review]
task = "Review integration"
tool = "review"
[scenarios.loop.steps.integration_review.outcomes]
reported = "integration_assess"
failed = "$blocked"

[scenarios.loop.steps.integration_assess]
task = "Assess integration"
tool = "chief"
[scenarios.loop.steps.integration_assess.outcomes]
trusted = "$done"
waived = "$done"
needs_fix = "integration_fix"

[scenarios.loop.steps.integration_fix]
task = "Fix integration"
tool = "fixer"
[scenarios.loop.steps.integration_fix.outcomes]
pushed = "integration_review"
failed = "$blocked"
"""

SHA = "a" * 40
POLICY = ScenarioPolicy(
    blocking_severities=("CRITICAL", "HIGH"), minor_severities=("MEDIUM", "LOW"),
    approving_outcomes=("ready",), clean_outcomes=("trusted",), waiver_outcomes=("waived",),
    fallback_outcome="needs_fix",
)


class TestPolicyAndFindings(unittest.TestCase):
    def test_only_finding_lines_are_counted_never_a_summary_table_LOOP_2(self):
        report = ("- [HIGH] F1: a.py:3 - x\n- [critical] F4: b.py:1 - y\n"
                  "| Severity | Count |\n| HIGH | 0 |\n| MEDIUM | 0 |\nSeverity: **LOW** is not used\n"
                  "REVIEW_SEVERITIES: CRITICAL=1 HIGH=1 MEDIUM=0 LOW=0\n")
        self.assertEqual(loop_adapters.severity_counts(report),
                         {"CRITICAL": 1, "HIGH": 1, "MEDIUM": 0, "LOW": 0})
        clean = "| Severity | Count |\n| CRITICAL | 0 |\n| HIGH | 0 |\nNO FINDINGS\n"
        self.assertEqual(sum(loop_adapters.severity_counts(clean).values()), 0)

    def test_a_hosted_review_names_the_github_repository(self):
        self.assertEqual(loop_adapters.hosted_name("https://github.com/M-O-Othman/File-Commander.git"),
                         "M-O-Othman/File-Commander")
        self.assertEqual(loop_adapters.hosted_name("git@github.com:o/n.git"), "o/n")
        with self.assertRaises(ConfigError):
            loop_adapters.hosted_name("https://git.example.invalid/o/n.git")
        prompt = loop_adapters._render("review_repository", hosted="o/n", branch="b", base_branch="main",
                                       head_sha="h" * 40, base_sha="a" * 40, task="t", severities="HIGH",
                                       earlier="", compared="compared with x", goal="g", integration="i",
                                       scope_path=loop_adapters.scope_path("lane/b"), governing="", owner_decisions="", tests="",
                                       fit="")
        self.assertIn("REVIEW_SHA: " + "h" * 40, prompt)
        self.assertIn("work/branch-scopes/lane-b.md", prompt)   # the reviewer reads the branch's scope file

    def test_a_report_counts_only_with_its_stated_totals_and_the_reviewed_commit(self):
        sha = "abc1234def5678"
        good = "- [HIGH] F1: a.py:3 - bug\nREVIEW_SEVERITIES: CRITICAL=0 HIGH=1 MEDIUM=0 LOW=0\nREVIEW_SHA: abc1234\n"
        self.assertEqual(loop_adapters.read_verdict(good, sha)[0],
                         {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 0, "LOW": 0})
        # unlabelled prose is unreadable, never clean
        self.assertIsNone(loop_adapters.read_verdict("Looks fine to me.", sha)[0])
        # a verdict about another commit does not count
        self.assertIn("different commit", loop_adapters.read_verdict(good.replace("abc1234", "9999999"), sha)[1])
        # two verdict lines are ambiguous
        self.assertIsNone(loop_adapters.read_verdict(good + good, sha)[0])
        # a BLOCKED answer is not a review, whatever counts follow it (3 Dec 2026)
        counts, why = loop_adapters.read_verdict("BLOCKED - the Issue Hub records could not be opened.\n\n" + good, sha)
        self.assertIsNone(counts)
        self.assertIn("answered BLOCKED", why)

    def test_policy_overrides_decisions_that_break_the_owners_rules(self):
        high = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 0, "LOW": 0}
        minor = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 2, "LOW": 0}
        none = dict.fromkeys(("CRITICAL", "HIGH", "MEDIUM", "LOW"), 0)
        self.assertEqual(loop_adapters.guard(POLICY, "ready", high, "fine")[0], "needs_fix")
        self.assertEqual(loop_adapters.guard(POLICY, "ready", minor, "")[0], "ready")
        self.assertEqual(loop_adapters.guard(POLICY, "trusted", minor, "ok")[0], "needs_fix")
        self.assertEqual(loop_adapters.guard(POLICY, "trusted", none, "")[0], "trusted")
        self.assertEqual(loop_adapters.guard(POLICY, "waived", minor, "")[0], "needs_fix")
        self.assertEqual(loop_adapters.guard(POLICY, "waived", minor, "cosmetic only")[0], "waived")
        self.assertEqual(loop_adapters.guard(POLICY, "waived", high, "cosmetic")[0], "needs_fix")

    def test_policy_must_name_declared_outcomes_and_a_fallback(self):
        steps = {"a": {"task": "T", "tool": "t", "outcomes": {"ok": "$done", "no": "$blocked"}}}
        base = {"enabled": False, "projects": ["default"], "start_event": "a", "steps": steps}
        with self.assertRaises(ConfigError):
            parse_scenarios({"s": {**base, "policy": {"approving_outcomes": ["missing"], "fallback_outcome": "no"}}})
        with self.assertRaises(ConfigError):
            parse_scenarios({"s": {**base, "policy": {"approving_outcomes": ["ok"]}}})
        with self.assertRaises(ConfigError):
            parse_scenarios({"s": {**base, "policy": {"surprise": 1}}})


class LoopCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="scenario-loop-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        config = build_test_config(self.tmp)
        config.source.write_text(config.source.read_text() + LOOP_TOML, encoding="utf-8")
        self.coordinator = Coordinator(load_config(config.source))
        self.addCleanup(self.coordinator.close)
        switch_on_routines(self.coordinator)  # the owner's switch; routines start off


class TestNarration(LoopCase):
    def test_a_step_waiting_for_the_owner_is_told_as_a_decision_not_a_block(self):
        from tessallite_bot import narrator

        def said(tool, outcome, nxt):
            return narrator.sentence(self.coordinator, {
                "kind": "scenario_outcome", "branch": "lane/x",
                "detail": {"tool": tool, "outcome": outcome, "next_event": nxt, "scenario": "loop"}})

        self.assertEqual(said("chief", "unclear", "$pause"), "**lane/x** needs your decision; it waits for your answer")
        self.assertEqual(said("merger", "conflict", "$pause"), "**lane/x** waits for your decision")
        self.assertIn("is blocked", said("review", "failed", "$blocked"))


class TestConfiguration(LoopCase):
    def test_the_integration_branchs_jobs_take_free_machines_first(self):
        # owner, 7 Dec 2026: integration-work's tests and review waited behind lane jobs and held every merge
        from types import SimpleNamespace as NS
        lane = NS(id="P-1", jobs=[NS(branch="lane/a")])
        review = NS(id="P-2", jobs=[NS(branch=None)])          # a review job names no branch
        tests = NS(id="P-3", jobs=[NS(branch="loop-integration")])
        other = NS(id="P-4", jobs=[NS(branch=None)])
        self.coordinator.db.execute(
            "INSERT INTO scenario_runs (scenario, project, subject, state, event, context_json, snapshot_json, created_utc, updated_utc) "
            "VALUES ('loop', 'default', 'loop-integration', 'RUNNING', 'integration_review', ?, '{}', '', '')",
            ('{"loop_plan": "P-2"}',))
        order = [p.id for p in self.coordinator._dispatch_order([lane, review, tests, other])]
        self.assertEqual(order, ["P-2", "P-3", "P-1", "P-4"])

    def test_a_machine_freed_in_a_pass_goes_to_the_first_plan_in_order(self):
        # 11 Dec 2026: the integration tests (first in order) waited ten hours, because a lane test
        # that finished on the one test machine was collected after their turn and the machine went
        # to the next lane's tests in the same pass
        from types import SimpleNamespace as NS
        from unittest import mock
        first, finishing, later = (NS(id=i, state="RUNNING", jobs=[]) for i in ("P-1", "P-2", "P-3"))
        machine = {"holder": "P-2"}

        def collect(plan):
            if plan is finishing:
                machine["holder"] = None
            return 0

        def dispatch(plan):
            if plan is not finishing and machine["holder"] is None:
                machine["holder"] = plan.id
            return 0

        with mock.patch.multiple(self.coordinator, plans=lambda: [first, finishing, later],
                                 _dispatch_order=lambda plans: plans, _collect_results=collect,
                                 _block_unreachable_dependents=lambda plan: 0, _dispatch_ready=dispatch,
                                 _sync_plan_state=lambda plan: 0, _maybe_follow_up=lambda plan: 0):
            self.coordinator.tick()
        self.assertEqual(machine["holder"], "P-1")

    def test_a_routine_may_cap_its_fixers_LOOP_10(self):
        text = self.coordinator.config.source.read_text().replace(
            'integration_branch = "loop-integration"', 'integration_branch = "loop-integration"\nmax_fixers = 1', 1)
        self.coordinator.config.source.write_text(text)
        config = load_config(self.coordinator.config.source)
        self.assertEqual(config.scenarios["loop"].max_fixers, 1)
        driver = loop_driver.LoopDriver(self.coordinator)
        self.coordinator.config = config
        driver._inflight[1] = {"bot": "ada", "scenario": "loop"}
        self.assertIsNone(driver._free_bot("default", "loop"))          # the cap is reached
        self.coordinator.config.source.write_text(text.replace("max_fixers = 1", "max_fixers = 0"))
        with self.assertRaises(ConfigError):
            load_config(self.coordinator.config.source)

    def test_only_a_bot_whose_role_addresses_findings_is_given_a_fix(self):
        config = self.coordinator.config
        reviewer = dataclasses.replace(config.operators["ada"], roles=("external_reviewer",))
        self.coordinator.config = dataclasses.replace(config, operators={**config.operators, "ada": reviewer})
        driver = loop_driver.LoopDriver(self.coordinator)
        self.assertEqual(driver._free_bot("default", "loop"), "bo")
        driver._inflight[1] = {"bot": "bo", "scenario": "loop"}
        self.assertIsNone(driver._free_bot("default", "loop"), "a reviewer never takes a fix")

    def test_a_step_that_succeeds_has_all_its_attempts_and_questions_the_next_time(self):
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "task-attempts", sha=SHA)
        event = run["event"]
        self.coordinator.db.execute("UPDATE scenario_runs SET context_json = ? WHERE id = ?",
                                    (json.dumps({f"attempts:{event}": 2, f"questions:{event}": 5,
                                                 "questions:other-step": 1,
                                                 "hold_until": "2099-12-03T21:31:00+00:00"}), run["id"]))
        self.coordinator.db.commit()
        task = scenario_runs.claim(self.coordinator, "review")
        scenario_runs.complete(self.coordinator, task["run_id"], task["claim_token"], "reported",
                               {"plan_id": "P-1", "report": "r", "counts": {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 0, "LOW": 0}})
        context = scenario_runs.get(self.coordinator, run["id"])["context"]
        self.assertNotIn(f"attempts:{event}", context)
        # the next pass through the step has its questions for the Chief of Staff again
        self.assertNotIn(f"questions:{event}", context)
        self.assertEqual(context["questions:other-step"], 1, "another step's count is its own")
        # the limit that held this step does not hold the next one (a review after a fix on agy)
        self.assertNotIn("hold_until", context)

    def test_a_step_must_declare_the_outcomes_its_adapter_reports(self):
        text = self.coordinator.config.source.read_text().replace('reported = "assess"\n', "", 1)
        self.coordinator.config.source.write_text(text, encoding="utf-8")
        with self.assertRaises(ConfigError) as caught:
            load_config(self.coordinator.config.source)
        self.assertIn("reported", str(caught.exception))


class TestLiveNetworkFeed(LoopCase):
    def test_the_feed_names_the_tool_each_branch_is_with_and_each_bots_personality(self):
        from tessallite_bot import operations
        scenario_runs.enqueue(self.coordinator, "loop", "default", "task-one", sha=SHA)
        scenario_runs.claim(self.coordinator, "review")
        feed = operations.summary(self.coordinator, "default")
        run = feed["scenario_runs"][0]
        self.assertEqual((run["state"], run["tool_label"], run["adapter"]), ("RUNNING", "Review", "gpt_bridge"))
        self.assertNotIn("snapshot", run)
        # a run started before its tool changed shows the tool as the driver runs it now
        row = self.coordinator.db.execute("SELECT id, snapshot_json FROM scenario_runs").fetchone()
        snapshot = json.loads(row["snapshot_json"])
        snapshot["tool_contracts"]["review"].update(adapter="git_merge", label="Old")
        self.coordinator.db.execute("UPDATE scenario_runs SET snapshot_json = ? WHERE id = ?",
                                    (json.dumps(snapshot), row["id"]))
        run = operations.summary(self.coordinator, "default")["scenario_runs"][0]
        self.assertEqual((run["tool_label"], run["adapter"]), ("Review", "gpt_bridge"))
        bots = {b["id"]: b for b in feed["operators"]}
        self.assertEqual(bots["ada"]["personality"], "Calm")

    def test_the_feed_carries_every_lane_once_however_many_the_loop_holds(self):
        from tessallite_bot import operations
        finished = scenario_runs.enqueue(self.coordinator, "loop", "default", "task-done", sha=SHA)
        self.coordinator.db.execute("UPDATE scenario_runs SET state = 'DONE' WHERE id = ?", (finished["id"],))
        scenario_runs.enqueue(self.coordinator, "loop", "default", "task-oldest", sha=SHA)
        scenario_runs.claim(self.coordinator, "review")
        again = scenario_runs.enqueue(self.coordinator, "loop", "default", "task-again", sha=SHA)
        self.coordinator.db.execute("UPDATE scenario_runs SET state = 'DONE' WHERE id = ?", (again["id"],))
        scenario_runs.enqueue(self.coordinator, "loop", "default", "task-again", sha=SHA)   # its second run
        for n in range(60):   # more lanes queued behind them than the feed ever read (the newest 40 runs)
            scenario_runs.enqueue(self.coordinator, "loop", "default", f"task-{n}", sha=SHA)
        web = dataclasses.replace(self.coordinator.config.web, visible_cards=3)
        with mock.patch.object(self.coordinator, "config", dataclasses.replace(self.coordinator.config, web=web)):
            feed = operations.summary(self.coordinator, "default")
        subjects = [r["subject"] for r in feed["scenario_runs"]]
        self.assertEqual(sorted(subjects), sorted({"task-done", "task-oldest", "task-again", *(f"task-{n}" for n in range(60))}),
                         "every lane, finished or not, once")
        runs = {r["subject"]: r for r in feed["scenario_runs"]}
        self.assertEqual(runs["task-again"]["state"], "QUEUED", "a lane run twice shows its newest run")
        self.assertEqual((runs["task-oldest"]["state"], runs["task-oldest"]["adapter"]), ("RUNNING", "gpt_bridge"))
        self.assertNotIn("context", runs["task-oldest"], "the page reads the loop list; a run's context stays on the server")
        self.assertIn("task-oldest", {e["branch"] for e in feed["loop"]}, "the fleet chart and side panel show it")
        self.assertEqual(feed["visible_cards"], 3, "the views show the configured number of cards, the rest behind +N more")

    def test_the_days_counts_read_every_event_of_the_day(self):
        from tessallite_bot import events, operations
        for _ in range(501):   # the counts read the newest 500 events (11 Dec 2026 had 6190)
            events.record(self.coordinator.db, "job_finished", repository="default")
        self.coordinator.db.commit()
        self.assertEqual(operations.summary(self.coordinator, "default")["today"]["completed"], 501)


class FakeWork:
    """Stands in for review/fix plans and the Chief of Staff; the driver logic is real."""

    def __init__(self, decisions: dict[str, list[str]]):
        self.decisions = decisions
        self.plans: dict[str, str] = {}
        self.fixed_by: list[str] = []
        self.merged: list[str] = []
        self.stages: list[list[str]] = []   # the lanes of each merge stage, in merge order
        self.counter = 0

    def plan(self, plan_id):
        return SimpleNamespace(state="DONE", jobs=[]) if plan_id in self.plans else None

    def start_review(self, coordinator, task):
        self.counter += 1
        pid = f"P{self.counter}"
        self.plans[pid] = task["branch"]
        return pid, {"head_sha": SHA}

    def start_fix(self, coordinator, task, bot):
        self.counter += 1
        pid = f"P{self.counter}"
        self.plans[pid] = task["branch"]
        self.fixed_by.append(bot)
        return pid, {}

    def collect_review(self, coordinator, plan_id, head_sha=None, task=None):
        return True, {"report": "r"}, {"report_path": "r"}

    def collect_fix(self, coordinator, plan_id, task):
        return True, {"pushed_sha": SHA}, {"head_sha": SHA}

    def decide(self, coordinator, task):
        outcome = self.decisions[task["branch"]].pop(0)
        return outcome, {"final": outcome, "reason": "test"}

    def merge_stage(self, coordinator, tasks, on_decided=None):
        self.stages.append([t["branch"] for t in tasks])
        return {t["run_id"]: self.merge(coordinator, t) for t in tasks}

    def merge(self, coordinator, task):
        self.merged.append(task["branch"])
        return {"merged_sha": "b" * 40}


class TestDriverFlow(LoopCase):
    def run_driver(self, fake: FakeWork, passes: int = 30) -> loop_driver.LoopDriver:
        driver = loop_driver.LoopDriver(self.coordinator)
        patches = [mock.patch.object(loop_adapters, name, getattr(fake, name)) for name in
                   ("start_review", "start_fix", "collect_review", "collect_fix", "decide")]
        patches.append(mock.patch.object(chief_merge, "attend", fake.merge))
        patches.append(mock.patch.object(chief_merge, "attend_stage", fake.merge_stage))
        patches.append(mock.patch.object(self.coordinator, "plan", fake.plan))
        # the integration branch's tip is the commit the loop last recorded (nobody pushes outside it)
        patches.append(mock.patch.object(
            loop_driver.LoopDriver, "_integration_tip",
            lambda driver, project, branch: scenario_runs.trust(self.coordinator, "loop", project, branch)["sha"]))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        for _ in range(passes):
            driver.tick()
            with driver._mutex:
                futures = [t["future"] for t in driver._inflight.values() if "future" in t]
            wait(futures)
        return driver

    def states(self):
        return {r["subject"]: (r["state"], r["event"]) for r in scenario_runs.list_runs(self.coordinator)}

    def test_branch_converges_merges_and_the_integration_branch_is_reviewed_until_trusted(self):
        scenario_runs.enqueue(self.coordinator, "loop", "default", "task-one", sha=SHA)
        fake = FakeWork({"task-one": ["needs_fix", "ready"], "loop-integration": ["needs_fix", "waived"]})
        self.run_driver(fake)
        self.assertEqual(fake.merged, ["task-one"])
        self.assertEqual(self.states()["task-one"], ("DONE", "merge"))
        self.assertEqual(self.states()["loop-integration"], ("DONE", "integration_assess"))
        self.assertEqual(len(fake.fixed_by), 2)
        self.assertEqual(len(set(fake.fixed_by)), 2, "fixes rotate across the free Bots")
        trust = scenario_runs.trust(self.coordinator, "loop", "default", "loop-integration")
        self.assertTrue(trust["trusted"])

    def test_no_branch_merges_while_the_integration_branch_is_untrusted(self):
        scenario_runs.set_trust(self.coordinator, "loop", "default", "loop-integration",
                                trusted=False, sha="b" * 40, reason="test")
        scenario_runs.enqueue(self.coordinator, "loop", "default", "task-two", sha=SHA)
        fake = FakeWork({"task-two": ["ready"]})
        self.run_driver(fake, passes=6)
        self.assertEqual(fake.merged, [])
        self.assertEqual(self.states()["task-two"], ("QUEUED", "merge"))

    def test_a_lane_that_drops_out_of_a_merge_stage_moves_on_before_the_stage_ends(self):
        # 21 Dec 2026: lanes whose merge suites failed early in a 25-lane stage waited all day for it to end
        for branch in ("task-one", "task-two"):
            scenario_runs.enqueue(self.coordinator, "loop", "default", branch, sha=SHA, start_event="merge")
        tasks = [scenario_runs.claim(self.coordinator, "merger") for _ in range(2)]
        first, second = (t["run_id"] for t in tasks)
        during = {}

        def stage(coordinator, stage_tasks, on_decided=None):
            on_decided(stage_tasks[0], ConfigError("the merge's suites could not run"))
            during.update({t["run_id"]: scenario_runs.get(coordinator, t["run_id"])["state"] for t in stage_tasks})
            return {first: ConfigError("the merge's suites could not run"), second: ConfigError("the batch moved")}

        driver = loop_driver.LoopDriver(self.coordinator)
        with mock.patch.object(chief_merge, "attend_stage", stage), \
                mock.patch.object(driver, "_apply_merge", wraps=driver._apply_merge) as applied:
            driver._run_stage(tasks)
        self.assertEqual(during, {first: "QUEUED", second: "RUNNING"}, "back in the queue while the stage runs")
        self.assertEqual([c.args[0]["run_id"] for c in applied.call_args_list], [first, second],
                         "each lane's outcome is applied once")
        for run in (first, second):
            self.assertEqual(scenario_runs.get(self.coordinator, run)["context"]["attempts:merge"], 1)

    def test_a_merge_stage_takes_a_limited_number_of_lanes(self):
        # owner, 22 Dec 2026: finished lanes waited a day for a 25-lane stage to end
        for n in range(5):
            scenario_runs.enqueue(self.coordinator, "loop", "default", f"task-{n}", sha=SHA, start_event="merge")
        driver = loop_driver.LoopDriver(self.coordinator)
        real = loop_adapters.settings()
        sizes = []
        with mock.patch.object(driver, "_merge_allowed", return_value=True), \
                mock.patch.object(loop_driver.batch_branch, "enabled", return_value=True), \
                mock.patch.object(loop_driver.batch_branch, "name", return_value="batch"):
            for limit in (3, 0):
                with mock.patch.object(loop_adapters, "settings", return_value={**real, "merge_stage_lanes": limit}):
                    sizes.append(len(driver._merge_stage(scenario_runs.claim(self.coordinator, "merger"))))
        self.assertEqual(sizes, [3, 2], "the rest wait for the next stage; 0 takes every waiting lane")

    def test_a_failed_decision_is_not_retried_in_rapid_succession(self):
        scenario_runs.enqueue(self.coordinator, "loop", "default", "task-three", sha=SHA)
        calls = []

        def failing(coordinator, task):
            calls.append(time.monotonic())
            raise ConfigError("planner unavailable")

        fake = FakeWork({})
        fake.decide = failing
        self.run_driver(fake, passes=8)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.states()["task-three"], ("QUEUED", "assess"))


def _git(*args: str, cwd: Path | None = None) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)
    return done.stdout.strip()


def git_origin(tmp: Path) -> tuple[Path, str]:
    """A bare origin with main (a.txt) and task-one (adds b.txt), and a clone: (clone, task-one's SHA)."""
    origin = tmp / "origin.git"
    _git("init", "--bare", "-b", "main", str(origin))
    repo = tmp / "clone"
    _git("clone", str(origin), str(repo))
    for key, value in (("user.email", "t@example.invalid"), ("user.name", "Test")):
        _git("config", key, value, cwd=repo)
    (repo / "a.txt").write_text("base\n")
    _git("add", ".", cwd=repo)
    _git("commit", "-m", "base", cwd=repo)
    _git("push", "origin", "HEAD:refs/heads/main", cwd=repo)
    _git("checkout", "-b", "task-one", cwd=repo)
    (repo / "b.txt").write_text("task\n")
    _git("add", ".", cwd=repo)
    _git("commit", "-m", "task", cwd=repo)
    _git("push", "origin", "task-one", cwd=repo)
    return repo, _git("rev-parse", "HEAD", cwd=repo)


class TestGitFacts(LoopCase):
    def setUp(self):
        super().setUp()
        self.repo, self.sha = git_origin(self.tmp)
        self.config = self.coordinator.config

    def copy(self, source: str, target: str):
        repository = SimpleNamespace(protected_branches=("main",), base_branch="main")
        with mock.patch.object(type(self.config), "repository", lambda _self, name: repository), \
                mock.patch.object(loop_git, "local_checkout", lambda config, project: str(self.repo)):
            return loop_git.copy_branch(self.config, "default", source, target)

    def test_setup_rehearses_the_selected_routine_against_its_local_target(self):
        from tessallite_bot import setup_rehearsal

        _git("branch", "loop-integration", "main", cwd=self.repo)
        machine = dataclasses.replace(self.config.machines["localtest"], repo=str(self.repo))
        config = dataclasses.replace(self.config, machines={machine.name: machine})
        result = setup_rehearsal.rehearse(config, "default", "loop")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["checks"][0]["ref"], "refs/heads/loop-integration")
        self.assertEqual(result["steps"][0]["event"], "queued")
        self.assertEqual(result["steps"][0]["outcomes"]["reported"], "assess")
        self.assertEqual(self.coordinator.db.execute("SELECT count(*) FROM jobs").fetchone()[0], 0)

    def test_the_chief_reads_the_integration_branchs_current_rules_not_the_checkouts(self):
        self.assertEqual(self.config.scenarios["loop"].integration_branch, "loop-integration")
        _git("checkout", "-b", "loop-integration", "origin/main", cwd=self.repo)
        (self.repo / "RULES.md").write_text("rule one\n")
        _git("add", ".", cwd=self.repo)
        _git("commit", "-m", "rule one", cwd=self.repo)
        _git("push", "origin", "loop-integration", cwd=self.repo)
        _git("checkout", "main", cwd=self.repo)   # the controller's checkout stays on its base branch
        with mock.patch.object(loop_git, "local_checkout", lambda config, project: str(self.repo)):
            first = Path(loop_git.rules_checkout(self.config, "default", "loop"))
            self.assertNotEqual(first, self.repo)
            self.assertEqual((first / "RULES.md").read_text(), "rule one\n")
            # a rule added on the integration branch reaches the next read, in the same copy
            other = self.tmp / "other"
            _git("clone", "-b", "loop-integration", str(self.tmp / "origin.git"), str(other))
            for key, value in (("user.email", "t@example.invalid"), ("user.name", "Test")):
                _git("config", key, value, cwd=other)
            (other / "RULES.md").write_text("rule one\nrule two\n")
            _git("commit", "-am", "rule two", cwd=other)
            _git("push", "origin", "loop-integration", cwd=other)
            second = Path(loop_git.rules_checkout(self.config, "default", "loop"))
        self.assertEqual(second, first)
        self.assertEqual((second / "RULES.md").read_text(), "rule one\nrule two\n")
        self.assertFalse((self.repo / "RULES.md").exists(), "the checkout itself is left as it was")

    def test_a_branch_copy_is_exact_and_never_overwrites_or_touches_protected_names(self):
        result = self.copy("task-one", "loop-task-one")
        _git("fetch", "origin", cwd=self.repo)
        self.assertEqual(_git("rev-parse", "origin/loop-task-one", cwd=self.repo), self.sha)
        self.assertEqual(result["sha"], self.sha)
        for target, words in (("loop-task-one", "already exists"), ("main", "protected"),
                              ("bad name", "not a valid branch name")):
            with self.assertRaises(ConfigError) as refused:
                self.copy("task-one", target)
            self.assertIn(words, str(refused.exception))

    def test_a_branch_is_reviewed_from_its_later_fork_point_LOOP_1(self):
        # integration moves ahead of main; a group branch takes it in and adds one commit
        _git("checkout", "-b", "integration", "main", cwd=self.repo)
        for n in range(3):
            (self.repo / f"i{n}.txt").write_text(f"integration {n}\n")
            _git("add", ".", cwd=self.repo)
            _git("commit", "-m", f"integration {n}", cwd=self.repo)
        _git("push", "origin", "integration", cwd=self.repo)
        integration_tip = _git("rev-parse", "HEAD", cwd=self.repo)
        _git("checkout", "-b", "group", cwd=self.repo)
        (self.repo / "g.txt").write_text("group work\n")
        _git("add", ".", cwd=self.repo)
        _git("commit", "-m", "group work", cwd=self.repo)
        _git("push", "origin", "group", cwd=self.repo)
        head = _git("rev-parse", "HEAD", cwd=self.repo)
        _git("fetch", "origin", cwd=self.repo)
        main = _git("rev-parse", "origin/main", cwd=self.repo)
        self.assertEqual(loop_git.review_base(str(self.repo), "main", head), main)
        self.assertEqual(loop_git.review_base(str(self.repo), "main", head, also="integration"), integration_tip)
        base, diff = loop_git.review_diff(str(self.repo), "main", head, 10_000, also="integration")
        self.assertIn("g.txt", diff)
        self.assertNotIn("i0.txt", diff)          # integrated work is not this branch's change
        # the integration branch is reviewed from its last reviewed point only
        self.assertEqual(loop_git.review_base(str(self.repo), "main", head, since=integration_tip), integration_tip)
        self.assertEqual(loop_git.review_base(str(self.repo), "main", integration_tip, since="0" * 40), main)

    def _commit(self, cwd: Path, name: str, branch: str | None = None) -> str:
        if branch:
            _git("checkout", branch, cwd=cwd)
        (cwd / name).write_text(name + "\n")
        _git("add", ".", cwd=cwd)
        _git("commit", "-m", name, cwd=cwd)
        return _git("rev-parse", "HEAD", cwd=cwd)

    def _collect(self, end_sha: str | None, **facts):
        job = SimpleNamespace(operator="ada")
        plan = SimpleNamespace(state="DONE", jobs=[job])
        task = {"project": "default", "branch": "task-one", "context": {"head_sha": self.sha, **facts}}
        with mock.patch.object(self.coordinator, "plan", lambda _id: plan), \
                mock.patch.object(self.coordinator, "job_result", lambda _j: {"end_sha": end_sha}), \
                mock.patch.object(loop_git, "local_checkout", lambda config, project: str(self.repo)):
            return loop_adapters.collect_fix(self.coordinator, "P-1", task)

    def test_fixer_must_include_dispatch_commit_even_when_integration_advances(self):
        _git("checkout", "-B", "loop-integration", "main", cwd=self.repo)
        required = self._commit(self.repo, "base.txt")
        _git("push", "origin", "loop-integration", cwd=self.repo)
        task = {"scenario": "loop", "project": "default", "branch": "task-one", "task": "fix", "context": {}}
        with mock.patch.object(loop_git, "local_checkout", return_value=str(self.repo)), \
                mock.patch.object(loop_adapters, "_start_plan", return_value="P-1") as start:
            _, facts = loop_adapters.start_fix(self.coordinator, task, "ada")
            self.assertIn(required, start.call_args.args[2])
        self._commit(self.repo, "later.txt")
        _git("push", "origin", "loop-integration", cwd=self.repo)
        fixed = self._commit(self.repo, "fix.txt", "task-one")
        _git("push", "origin", "task-one", cwd=self.repo)
        ok, evidence, patch = self._collect(fixed, **facts)
        self.assertFalse(ok)
        self.assertEqual(patch, {})
        self.assertIn(required, evidence["error"])
        _git("merge", "--no-edit", required, cwd=self.repo)
        _git("push", "origin", "task-one", cwd=self.repo)
        merged = _git("rev-parse", "HEAD", cwd=self.repo)
        ok, evidence, patch = self._collect(merged, **facts)
        self.assertTrue(ok, evidence)
        self.assertEqual(patch["head_sha"], merged)

    def test_a_fix_that_pushed_and_then_ran_out_of_time_goes_to_review(self):
        fixed = self._commit(self.repo, "fix.txt", "task-one")
        _git("push", "origin", "task-one", cwd=self.repo)
        job = SimpleNamespace(operator="ada", short_id="J1")
        plan = SimpleNamespace(state="FAILED", jobs=[job])
        task = {"project": "default", "branch": "task-one", "context": {"head_sha": self.sha}}
        timed_out = {"end_sha": fixed, "error": "agent timed out", "wip": {"files": ["notes.md"]}}
        with mock.patch.object(self.coordinator, "plan", lambda _id: plan), \
                mock.patch.object(self.coordinator, "job_result", lambda _j: timed_out), \
                mock.patch.object(loop_git, "local_checkout", lambda config, project: str(self.repo)):
            ok, evidence, facts = loop_adapters.collect_fix(self.coordinator, "P-1", task)
            self.assertTrue(ok, evidence)
            self.assertEqual((facts["head_sha"], evidence["unpushed_after_push"]), (fixed, ["notes.md"]))
            job.machine, job.agent = "localtest", "fakeagent"
            timed_out["session"] = "saved-session"
            task["context"]["required_integration_sha"] = "f" * 40
            ok, evidence, facts = loop_adapters.collect_fix(self.coordinator, "P-1", task)
            self.assertFalse(ok)
            self.assertTrue(evidence["timed_out"])
            self.assertEqual(evidence["wip"]["session"], "saved-session")
            self.assertEqual(facts, {})
            # a commit it made but did not push is still a timed-out attempt
            timed_out["end_sha"] = "f" * 40
            ok, evidence, _ = loop_adapters.collect_fix(self.coordinator, "P-1", task)
            self.assertFalse(ok)
            self.assertTrue(evidence["timed_out"])

    def test_a_fix_must_fast_forward_the_reviewed_commit_and_be_the_fixers_own_LOOP_6(self):
        fixed = self._commit(self.repo, "fix.txt", "task-one")
        _git("push", "origin", "task-one", cwd=self.repo)
        ok, evidence, _ = self._collect(fixed)
        self.assertTrue(ok, evidence)
        self.assertFalse(self._collect("f" * 40)[0])          # someone else's commit is the tip
        # a rewrite: the reviewed commit is no longer in the branch history
        _git("checkout", "-B", "rewritten", "main", cwd=self.repo)
        rewritten = self._commit(self.repo, "other.txt")
        _git("push", "--force", "origin", "rewritten:task-one", cwd=self.repo)
        ok, evidence, _ = self._collect(rewritten)
        self.assertFalse(ok)
        self.assertIn("rewritten", evidence["error"])

    def test_only_the_jobs_own_pushes_are_its_pushes_LOOP_4(self):
        from tessallite_bot import worker
        start = _git("rev-parse", "HEAD", cwd=self.repo)
        own = self._commit(self.repo, "own.txt")
        self.assertTrue(worker._made_by_job(str(self.repo), own, start))
        other = self.tmp / "other-clone"
        _git("clone", str(self.tmp / "origin.git"), str(other))
        for key, value in (("user.email", "o@example.invalid"), ("user.name", "Other")):
            _git("config", key, value, cwd=other)
        foreign = self._commit(other, "foreign.txt", "main")
        _git("push", "origin", "main", cwd=other)
        self.assertFalse(worker._made_by_job(str(self.repo), foreign, start))   # never fetched here
        # a fetch in the shared repository (the controller's) brings it in: still not the job's
        _git("fetch", "origin", cwd=self.repo)
        self.assertFalse(worker._made_by_job(str(self.repo), foreign, start))
        self.assertTrue(worker._made_by_job(str(self.repo), own, start))

    def test_a_branch_left_in_an_old_worktree_is_freed_for_the_next_job_LOOP_5(self):
        from tessallite_bot import worker
        _git("checkout", "main", cwd=self.repo)
        leftover = self.tmp / "wt-old"
        _git("worktree", "add", str(leftover), "task-one", cwd=self.repo)
        fresh = self.tmp / "wt-new"
        self.assertEqual(worker._free_branch(str(self.repo), "task-one", str(fresh)), (True, ""))
        _git("worktree", "add", "-B", "task-one", str(fresh), "origin/task-one", cwd=self.repo)
        self.assertEqual(_git("rev-parse", "HEAD", cwd=fresh), self.sha)
        self.assertTrue((leftover / "b.txt").exists())        # the old files are kept

    def test_review_diff_is_the_branch_change_and_a_too_large_change_is_refused(self):
        _git("fetch", "origin", cwd=self.repo)
        base, diff = loop_git.review_diff(str(self.repo), "main", self.sha, 10_000)
        self.assertEqual(base, _git("rev-parse", "origin/main", cwd=self.repo))
        self.assertIn("b.txt", diff)
        self.assertNotIn("a.txt", diff)
        with self.assertRaises(ConfigError):
            loop_git.review_diff(str(self.repo), "main", self.sha, 10)

    def test_each_project_chooses_how_its_review_reaches_the_code(self):
        """A project's review_by overrides loop_prompts.toml: diff pastes the change, repository names it."""
        sent = {}

        def review(review_by: str) -> str:
            repository = SimpleNamespace(base_branch="main", review_by=review_by, review_repository="",
                                         remote_url="https://github.com/o/sample.git")
            task = {"project": "default", "branch": "task-one", "scenario": "loop", "tool": "review",
                    "task": "Review", "context": {}}
            with mock.patch.object(type(self.config), "repository", lambda _self, name: repository), \
                    mock.patch.object(loop_git, "local_checkout", lambda config, project: str(self.repo)), \
                    mock.patch.object(loop_adapters, "settings",
                                      lambda: {**loop_adapters.load_toml(loop_adapters.PROMPTS_FILE),
                                               "review_by": "repository"}), \
                    mock.patch.object(loop_adapters, "_start_plan",
                                      lambda coordinator, project, text, job: sent.update(text=text) or "P1"):
                loop_adapters.start_review(self.coordinator, task)
            return sent["text"]

        by_diff = review("diff")
        self.assertIn("+task", by_diff)              # the change itself is in the prompt
        self.assertNotIn("o/sample", by_diff)
        by_repository = review("")                   # unset: the global value (repository) applies
        self.assertIn("GitHub repository o/sample", by_repository)
        self.assertNotIn("+task", by_repository)
        # a first review is measured from the fork point on the branch it came from
        self.assertIn(f"compared with its fork point {_git('rev-parse', 'main', cwd=self.repo)} on main", by_repository)
        # owner 14 Dec 2026: a lane review is stand alone; only a merge review checks the fit
        for lane_prompt in (by_diff, by_repository):
            self.assertIn("This lane on its own", lane_prompt)
            self.assertNotIn("Fit with", lane_prompt)
        from tessallite_bot import batch_branch
        scenario = SimpleNamespace(integration_branch="integration-work",
                                   policy=SimpleNamespace(merge_in_batches=True))
        coordinator = SimpleNamespace(config=SimpleNamespace(scenarios={"loop": scenario}))
        for branch, check in (("integration-work", "Fit with integration-work"),
                              (batch_branch.name(scenario), "Fit with integration-work"),
                              ("lane/M17-12", "This lane on its own")):
            self.assertIn(check, loop_adapters._review_fit(coordinator, {"scenario": "loop", "branch": branch},
                                                           "integration-work"), branch)

    def test_a_re_review_is_said_to_cover_what_came_after_its_previous_review(self):
        # owner 30 Oct: a re-review called the previous reviewed commit "its fork point on main"
        previous = self.sha
        _git("checkout", "task-one", cwd=self.repo)
        head = self._commit(self.repo, "later.txt")
        _git("push", "origin", "task-one", cwd=self.repo)
        base_args = {"also": None, "since": previous}
        base = loop_git.review_base(str(self.repo), "main", head, **base_args)
        self.assertEqual(loop_adapters._compared(str(self.repo), base, head, base_args, "main"),
                         f"compared with {previous}, the commit its previous review covered")

    def test_after_a_fix_the_integration_review_covers_the_fix_with_the_report_it_answers(self):
        # the integration branch was reviewed at `reviewed`; a fixer then pushed `fixed` on top
        _git("checkout", "-B", "loop-integration", "main", cwd=self.repo)
        reviewed = self._commit(self.repo, "integrated.txt")
        fixed = self._commit(self.repo, "fix.txt")
        _git("push", "origin", "loop-integration", cwd=self.repo)
        report = self.tmp / "report.md"
        report.write_text("- [HIGH] F1: integrated.txt:1 - Earlier finding.\n")
        task = {"project": "default", "branch": "loop-integration", "scenario": "loop", "tool": "review",
                "task": "Review", "context": {"integration": True, "head_sha": reviewed,
                                              "report_path": str(report)}}
        plan = SimpleNamespace(state="DONE", jobs=[SimpleNamespace(operator="ada")])
        checkout = mock.patch.object(loop_git, "local_checkout", lambda config, project: str(self.repo))
        with mock.patch.object(self.coordinator, "plan", lambda _id: plan), checkout, \
                mock.patch.object(self.coordinator, "job_result", lambda _j: {"end_sha": fixed}):
            ok, evidence, facts = loop_adapters.collect_fix(self.coordinator, "P-1", task)
        self.assertTrue(ok, evidence)
        self.assertEqual((facts["review_base"], facts["previous_report"]), (reviewed, str(report)))

        task["context"].update(facts)
        repository = SimpleNamespace(base_branch="main", review_by="diff", review_repository="", remote_url="")
        sent = {}
        carried = [{"issue_id": "Bug-9", "severity": "MEDIUM", "refs": "lane.py:3", "title": "Carried lane finding",
                    "branch": "task-old"}]
        with mock.patch.object(type(self.config), "repository", lambda _self, name: repository), checkout, \
                mock.patch.object(loop_adapters, "carried_records", lambda coordinator, t: carried), \
                mock.patch.object(loop_adapters, "_start_plan",
                                  lambda coordinator, project, text, job: sent.update(text=text) or "P2"):
            _, started = loop_adapters.start_review(self.coordinator, task)
        self.assertEqual(started["base_sha"], reviewed)
        self.assertIn("+fix.txt", sent["text"])
        self.assertNotIn("+integrated.txt", sent["text"], "the reviewed change is not reviewed again")
        self.assertIn("Earlier finding", sent["text"])
        # owner, 5 Dec 2026: the open findings that did not block a merge are checked by the next review
        self.assertIn("Bug-9 [MEDIUM] lane.py:3: Carried lane finding (from task-old)", sent["text"])

    def test_a_fix_round_hands_on_its_out_of_scope_findings_and_its_handout(self):
        # owner, 29 Oct: a product finding left in the tracker is not counted against the branch
        # again, and the next fixer gets the previous fixer's handout, not its context
        _git("checkout", "-B", "loop-integration", "main", cwd=self.repo)
        reviewed = self._commit(self.repo, "integrated.txt")
        fixed = self._commit(self.repo, "fix.txt")
        _git("push", "origin", "loop-integration", cwd=self.repo)
        report = self.tmp / "report.md"
        report.write_text("- [HIGH] F7: other.py:1 - Inherited finding.\n")
        message = ("STEP fix: done - fixed F1\n"
                   "OUT_OF_SCOPE: F7 Bug-12810 - Group 12 calculation context, commit 1ac1b26\n"
                   "HANDOUT:\nF1 fixed in fix.txt, proved by test_fix.\nF7 left in the tracker.\n")
        task = {"run_id": 1, "project": "default", "branch": "loop-integration", "scenario": "loop",
                "tool": "review", "task": "Review",
                "context": {"integration": True, "head_sha": reviewed, "report_path": str(report)}}
        plan = SimpleNamespace(state="DONE", jobs=[SimpleNamespace(operator="ada")])
        checkout = mock.patch.object(loop_git, "local_checkout", lambda config, project: str(self.repo))
        with mock.patch.object(self.coordinator, "plan", lambda _id: plan), checkout, \
                mock.patch.object(self.coordinator, "job_result",
                                  lambda _j: {"end_sha": fixed, "agent_message": message}):
            ok, evidence, facts = loop_adapters.collect_fix(self.coordinator, "P-1", task)
        self.assertTrue(ok, evidence)
        self.assertEqual(facts["out_of_scope"], {"F7": "Bug-12810 - Group 12 calculation context, commit 1ac1b26"})
        self.assertEqual(facts["handout"], "F1 fixed in fix.txt, proved by test_fix.\nF7 left in the tracker.")

        task["context"].update(facts)
        repository = SimpleNamespace(base_branch="main", review_by="diff", review_repository="", remote_url="",
                                     instructions="", issue_hub_project="", owner_documents=())
        sent = []
        with mock.patch.object(type(self.config), "repository", lambda _self, name: repository), checkout, \
                mock.patch.object(loop_adapters, "_start_plan",
                                  lambda coordinator, project, text, job: sent.append(text) or "P2"):
            loop_adapters.start_review(self.coordinator, task)
            loop_adapters.start_fix(self.coordinator, task, "ada")
        self.assertIn("outside this branch's task", sent[0])
        self.assertIn("- F7: Bug-12810", sent[0])
        self.assertIn("Handout from the previous fixer", sent[1])
        self.assertIn("F7 left in the tracker.", sent[1])
        self.assertIn("trust it: do not verify", sent[1], "the next fixer starts from the handout")
        self.assertIn("OUT_OF_SCOPE:", sent[1], "the fixer is told how to report a finding it leaves")
        # owner, 15 Dec 2026 (option A): a lane's fixer first merges the integration branch's latest
        # work into the lane; the integration branch's own fixer has nothing to take in
        self.assertNotIn("git merge --no-edit origin/", sent[1])
        with checkout, mock.patch.object(loop_adapters, "_start_plan",
                                         lambda coordinator, project, text, job: sent.append(text) or "P3"):
            loop_adapters.start_fix(self.coordinator, {**task, "branch": "lane/L1"}, "ada")
        self.assertIn("git pull --ff-only origin lane/L1\n   Then bring in the latest loop-integration", sent[2])
        self.assertIn("git merge --no-edit origin/loop-integration", sent[2])
        self.assertIn("Never rebase.", sent[2])

    def test_every_branch_review_covers_the_whole_change_its_goal_and_the_findings_to_check(self):
        # owner, 21 Nov 2026: every round reviews the whole change, with the lane's goal and the
        # earlier report (without the reviewer's own STEP lines) as the findings to check
        from tessallite_bot import task_ledger
        with self.coordinator._lock:
            task_ledger.create(self.coordinator.db, title="L99", project="default", owner="Chief",
                               source_type="bot", source_key="change:L99", trigger_type="manual",
                               branch="task-one", context={"change": {"change_request": "Implement lane L99."}})
            self.coordinator.db.commit()
        report = self.tmp / "earlier.md"
        report.write_text("- [HIGH] F1: b.txt:1 - wrong word.\nSTEP resolve commit: done - opened it\n")
        fixed = self._commit(self.repo, "fix.txt", "task-one")
        _git("push", "origin", "task-one", cwd=self.repo)
        _, _, facts = self._collect(fixed)
        self.assertEqual(facts["review_base"], self.sha)
        repository = SimpleNamespace(base_branch="main", review_by="diff", review_repository="", remote_url="")
        sent = {}

        def review(context):
            task = {"project": "default", "branch": "task-one", "scenario": "loop", "tool": "review",
                    "task": "Review", "context": context}
            with mock.patch.object(type(self.config), "repository", lambda _self, name: repository), \
                    mock.patch.object(loop_git, "local_checkout", lambda config, project: str(self.repo)), \
                    mock.patch.object(loop_adapters, "_start_plan",
                                      lambda coordinator, project, text, job: sent.update(text=text) or "P"):
                loop_adapters.start_review(self.coordinator, task)
            return sent["text"]

        first = review({})
        self.assertIn("+task", first)                   # b.txt: the branch's own work
        self.assertIn("Implement lane L99.", first)
        again = review({"review_base": facts["review_base"], "previous_report": str(report)})
        self.assertIn("+fix.txt", again)
        self.assertIn("+task", again, "the whole change is reviewed again")
        self.assertIn("[HIGH] F1: b.txt:1", again)
        self.assertNotIn("STEP resolve commit", again.split("At the end of your final message")[0])

    def test_a_project_review_mode_must_be_known(self):
        from tessallite_bot.config_sections import parse_repositories
        self.assertEqual(parse_repositories({"p": {"review_by": "diff"}})["p"].review_by, "diff")
        with self.assertRaises(ConfigError):
            parse_repositories({"p": {"review_by": "email"}})


class TestRecovery(LoopCase):
    """L3: the loop recovers instead of freezing (LOOP-3, LOOP-7, LOOP-8)."""

    def setUp(self):
        super().setUp()
        switch_on_routines(self.coordinator)
        self.driver = loop_driver.LoopDriver(self.coordinator)

    def claim(self, tool="review"):
        return scenario_runs.claim(self.coordinator, tool)

    def test_a_passing_failure_is_retried_before_the_run_stops_LOOP_3(self):
        scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha="a" * 40)
        for attempt in (1, 2):
            task = self.claim()
            self.driver._retry_or_fail(task, "review timed out")
            self.driver._cooldown.clear()
            run = scenario_runs.list_runs(self.coordinator, "default")[0]
            self.assertEqual((run["state"], run["context"][f"attempts:{task['event']}"]), ("QUEUED", attempt))
        self.driver._retry_or_fail(self.claim(), "review timed out")
        self.assertEqual(scenario_runs.list_runs(self.coordinator, "default")[0]["state"], "BLOCKED")

    def test_re_enrolling_the_integration_branch_starts_at_its_review_and_a_paused_run_resumes_LOOP_3(self):
        from tessallite_bot import loop_enrol
        with mock.patch.object(loop_enrol.loop_git, "local_checkout", lambda c, p: "/repo"), \
                mock.patch.object(loop_enrol.loop_git, "fetch", lambda repo: None), \
                mock.patch.object(loop_enrol.loop_git, "remote_sha", lambda repo, b: "b" * 40):
            run = loop_enrol.enrol(self.coordinator, "loop", "default", "loop-integration")
            self.assertEqual(run["event"], "integration_review")
            self.coordinator.db.execute("UPDATE scenario_runs SET state = 'PAUSED' WHERE id = ?", (run["id"],))
            self.coordinator.db.commit()
            resumed = loop_enrol.enrol(self.coordinator, "loop", "default", "loop-integration")
        self.assertEqual((resumed["id"], resumed["state"]), (run["id"], "QUEUED"))

    def test_trust_is_tied_to_the_integration_tip_LOOP_7(self):
        candidate = {"scenario": "loop", "project": "default"}
        tip = "c" * 40
        with mock.patch.object(loop_driver.LoopDriver, "_integration_tip", lambda d, p, b: tip):
            self.assertFalse(self.driver._merge_allowed(candidate))       # no trusted starting point
            asked = [e for e in conversation_entries(self.coordinator) if e["kind"] == "decision"]
            self.assertEqual(len(asked), 1)
            self.assertFalse(self.driver._merge_allowed(candidate))       # asked only once
            self.assertEqual(len([e for e in conversation_entries(self.coordinator) if e["kind"] == "decision"]), 1)
            scenario_runs.set_trust(self.coordinator, "loop", "default", "loop-integration",
                                    trusted=True, sha=tip, reason="owner")
            self.assertTrue(self.driver._merge_allowed(candidate))
            tip = "d" * 40                                                # pushed outside the loop
            self.assertFalse(self.driver._merge_allowed(candidate))
        run = scenario_runs.list_runs(self.coordinator, "default")[0]
        self.assertEqual((run["subject"], run["event"], run["context"]["review_base"]),
                         ("loop-integration", "integration_review", "c" * 40))

    def test_a_push_outside_the_loop_is_trusted_when_the_routine_does_not_review_them(self):
        # owner, 10 Dec 2026: whoever pushes outside the loop reviews their own work; merges go on
        config = self.coordinator.config
        loop = config.scenarios["loop"]
        policy = dataclasses.replace(loop.policy, review_outside_pushes=False)
        self.coordinator.config = dataclasses.replace(
            config, scenarios={**config.scenarios, "loop": dataclasses.replace(loop, policy=policy)})
        candidate = {"scenario": "loop", "project": "default"}
        scenario_runs.set_trust(self.coordinator, "loop", "default", "loop-integration",
                                trusted=True, sha="c" * 40, reason="owner")
        with mock.patch.object(loop_driver.LoopDriver, "_integration_tip", lambda d, p, b: "d" * 40):
            self.assertTrue(self.driver._merge_allowed(candidate))
        trust = scenario_runs.trust(self.coordinator, "loop", "default", "loop-integration")
        self.assertEqual((trust["trusted"], trust["sha"]), (True, "d" * 40))
        self.assertEqual(scenario_runs.list_runs(self.coordinator, "default"), [])

    def test_a_deleted_integration_branch_stops_merges_instead_of_being_recreated(self):
        # ported from bot-integration: a recorded integration branch that vanished is never
        # recreated from the base branch; the owner is told once
        candidate = {"scenario": "loop", "project": "default"}
        scenario_runs.set_trust(self.coordinator, "loop", "default", "loop-integration",
                                trusted=True, sha="c" * 40, reason="owner")
        with mock.patch.object(loop_driver.LoopDriver, "_integration_tip", lambda d, p, b: None):
            self.assertFalse(self.driver._merge_allowed(candidate))
            self.assertFalse(self.driver._merge_allowed(candidate))
        told = [e for e in conversation_entries(self.coordinator) if "was deleted" in e["text"]]
        self.assertEqual(len(told), 1)
        self.assertFalse(scenario_runs.trust(self.coordinator, "loop", "default", "loop-integration")["trusted"])

    def test_a_branch_that_moved_after_review_goes_back_to_review_LOOP_8(self):
        scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha="a" * 40)
        task = self.claim()
        scenario_runs.restart(self.coordinator, task["run_id"], task["claim_token"],
                              "branch demo moved since this run recorded it", "queued")
        run = scenario_runs.list_runs(self.coordinator, "default")[0]
        self.assertEqual((run["state"], run["event"]), ("QUEUED", "queued"))

    def test_an_unclear_decision_with_blocking_findings_becomes_a_fix(self):
        policy = self.coordinator.config.scenarios["loop"].policy
        self.assertEqual(loop_adapters.guard(policy, "unclear", {"HIGH": 1}, "")[0], policy.fallback_outcome)


def conversation_entries(coordinator):
    from tessallite_bot import conversation
    return conversation.entries(coordinator.db, None)


class TestHandover(LoopCase):
    def test_a_waiting_branch_moves_to_another_bot_at_its_step_with_its_report(self):
        from tessallite_bot import loop_handover, routines

        source = self.coordinator
        run = scenario_runs.enqueue(source, "loop", "default", "task-one", sha=SHA)
        report = self.tmp / "report.md"
        report.write_text("- [HIGH] F1: a.py:1 - bug\n", encoding="utf-8")
        source.db.execute("UPDATE scenario_runs SET event = 'fix', context_json = ? WHERE id = ?",
                          (f'{{"report_path": "{report}", "head_sha": "{SHA}", "loop_bot": "ada"}}', run["id"]))
        source.db.commit()
        scenario_runs.set_trust(source, "loop", "default", "loop-integration", trusted=True, sha="b" * 40,
                                reason="clean review")
        with self.assertRaises(ConfigError):   # the routine is still on here
            loop_handover.export_state(source, "loop", "default")
        routines.switch(source, "loop", False, actor="test")
        source.db.commit()
        bundle = loop_handover.export_state(source, "loop", "default")

        other = self.tmp / "other"
        other.mkdir()
        config = build_test_config(other)
        config.source.write_text(config.source.read_text() + LOOP_TOML, encoding="utf-8")
        target = Coordinator(load_config(config.source))
        self.addCleanup(target.close)
        loop_handover.import_state(target, bundle)

        moved = scenario_runs.list_runs(target, "default")[0]
        self.assertEqual((moved["subject"], moved["state"], moved["event"]), ("task-one", "QUEUED", "fix"))
        self.assertNotIn("loop_bot", moved["context"])
        self.assertTrue(moved["context"]["report_path"].startswith(str(target.config.paths.state_root)))
        self.assertEqual(Path(moved["context"]["report_path"]).read_text(), report.read_text())
        self.assertEqual(scenario_runs.trust(target, "loop", "default", "loop-integration")["sha"], "b" * 40)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
