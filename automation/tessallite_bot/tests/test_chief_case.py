"""The Chief of Staff's case file and wider decisions (owner, 21 Nov 2026, Q3 and Q4)."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tessallite_bot import conversation, harness_limits, loop_adapters, loop_questions, qa_ledger, scenario_runs
from tessallite_bot.config import load_config
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.tests.helpers import switch_on_routines
from tessallite_bot.tests.test_loop import LOOP_TOML, SHA
from tessallite_bot.tests.test_web import build_test_config

# the assess step can pause for the owner, as the live routine's Chief steps can
PAUSING_TOML = LOOP_TOML.replace('needs_fix = "fix"\nready = "merge"\n',
                                 'needs_fix = "fix"\nready = "merge"\nunclear = "$pause"\n')


class ChiefCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="chief-case-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        config = build_test_config(self.tmp)
        config.source.write_text(config.source.read_text() + PAUSING_TOML, encoding="utf-8")
        self.coordinator = Coordinator(load_config(config.source))
        self.addCleanup(self.coordinator.close)
        switch_on_routines(self.coordinator)
        self.run = scenario_runs.enqueue(self.coordinator, "loop", "default", "lane-a", sha=SHA)
        self.reports = 0

    def report(self, *lines: str) -> str:
        self.reports += 1
        path = self.tmp / f"report{self.reports}.md"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return str(path)

    def history(self, tool: str, outcome: str, evidence: dict) -> None:
        self.coordinator.db.execute(
            "INSERT INTO scenario_history (run_id, utc, event, tool, outcome, next_event, evidence_json) "
            "VALUES (?, datetime('now'), 'queued', ?, ?, 'assess', ?)",
            (self.run["id"], tool, outcome, json.dumps(evidence)))
        self.coordinator.db.commit()

    def reviewed(self, *lines: str, counts: dict | None = None) -> str:
        path = self.report(*lines)
        self.history("review", "reported", {"report": path, "counts": counts or {}})
        return path

    def at_assess(self, report: str, counts: dict, **context) -> dict:
        self.coordinator.db.execute(
            "UPDATE scenario_runs SET event = 'assess', context_json = ? WHERE id = ?",
            (json.dumps({"report_path": report, "counts": counts, "head_sha": SHA, **context}), self.run["id"]))
        self.coordinator.db.commit()
        return scenario_runs.claim(self.coordinator, "chief")

    def decide(self, task: dict, answer: dict) -> tuple[str, dict, str]:
        seen = {}

        def chief(config, context_for, cwd, env=None):
            context = context_for(SimpleNamespace(sandbox_by_mode={}))
            seen["prompt"] = Path(context.prompt_file).read_text(encoding="utf-8")
            return None, SimpleNamespace(exit_code=0, timed_out=False, message=json.dumps(answer))

        with mock.patch.object(harness_limits, "run_chief", chief):
            outcome, evidence = loop_adapters.decide(self.coordinator, task)
        return outcome, evidence, seen["prompt"]


HIGH = "- [HIGH] F1: src/a.py:10 - totals lose the tenant filter on the second page"
MEDIUM = "- [MEDIUM] F2: src/b.py:4 - an old helper in another service is unused"


class TestCaseFile(ChiefCase):
    def test_the_decision_sees_earlier_reviews_the_finding_that_repeats_notes_and_the_owner(self):
        self.reviewed(HIGH, counts={"HIGH": 1})
        self.history("chief", "needs_fix", {"reason": "F1 is real", "note": "filter in the binder, not the page"})
        conversation.append(self.coordinator.db, "default", "owner", "Keep fixes inside the lane's files.")
        self.coordinator.db.commit()
        latest = self.reviewed(HIGH.replace(":10", ":12"), counts={"HIGH": 1})
        _, _, prompt = self.decide(self.at_assess(latest, {"HIGH": 1}),
                                   {"outcome": "needs_fix", "reason": "still open", "note": "new approach"})
        self.assertIn("Review 1", prompt)
        self.assertIn("Review 2", prompt)
        self.assertIn("F1 [HIGH] totals lose the tenant filter on the second page (src/a.py:12): in the last 2 reviews",
                      prompt)
        self.assertIn("Note to the fixer: filter in the binder, not the page", prompt)
        self.assertIn("Keep fixes inside the lane's files.", prompt)


class TestWiderOutcomes(ChiefCase):
    def test_a_note_reaches_the_next_fix_and_a_minor_finding_outside_the_lane_is_set_aside(self):
        latest = self.reviewed(HIGH, MEDIUM, counts={"HIGH": 1, "MEDIUM": 1})
        outcome, evidence, _ = self.decide(self.at_assess(latest, {"HIGH": 1, "MEDIUM": 1}), {
            "outcome": "needs_fix", "reason": "F1 is in the lane", "note": "fix the filter in the binder",
            "set_aside": {"ids": ["F2", "F1"], "reason": "another service"}})
        self.assertEqual(outcome, "needs_fix")
        self.assertEqual(evidence["counts"]["MEDIUM"], 0)
        self.assertEqual(evidence["counts"]["HIGH"], 1, "only the owner waives a HIGH finding")
        self.assertIn("F1 not set aside", evidence["overridden"])
        patch = evidence["patch"]
        self.assertEqual(patch["chief_note"], "fix the filter in the binder")
        self.assertEqual(list(patch["out_of_scope"]), ["an old helper in another service is unused"])

    def test_merge_waits_for_an_open_high_finding_until_the_owner_waives_it(self):
        latest = self.reviewed(HIGH, counts={"HIGH": 1})
        outcome, _, _ = self.decide(self.at_assess(latest, {"HIGH": 1}), {"outcome": "ready", "reason": "fine"})
        self.assertEqual(outcome, "needs_fix")
        scenario_runs.release(self.coordinator, self.run["id"], scenario_runs.claimed(self.coordinator)[0]["claim_token"], "test")
        outcome, _, _ = self.decide(self.at_assess(latest, {"HIGH": 1}, owner_waived={"report": latest, "ids": ["F1"]}),
                                    {"outcome": "ready", "reason": "the owner waived F1"})
        self.assertEqual(outcome, "ready")


class TestOwnerQuestion(ChiefCase):
    CARD = {"question": "Should totals keep the old rounding?", "what": "The lane changes rounding.",
            "details": "Reports change by a cent; finance sees new totals.", "recommended": "Keep it.",
            "options": [{"label": "Keep the new rounding", "impact": "Waive F1", "answer": "Keep it", "waive": ["F1"]},
                        {"label": "Restore the old rounding", "impact": "Another fix", "answer": "Restore it"}]}

    def test_the_chief_asks_the_owner_and_the_choice_goes_back_to_the_decision(self):
        latest = self.reviewed(HIGH, counts={"HIGH": 1})
        task = self.at_assess(latest, {"HIGH": 1})
        outcome, evidence, _ = self.decide(task, {"outcome": "ask_owner", "reason": "product rule",
                                                  "owner": self.CARD})
        self.assertEqual(outcome, "unclear")
        scenario_runs.complete(self.coordinator, task["run_id"], task["claim_token"], outcome, evidence,
                               evidence.pop("patch"))
        loop_questions.ask_decision(self.coordinator, task, evidence["owner_card"], latest)
        card = conversation.entries(self.coordinator.db, "default")[-1]
        actions = [o["action"] for o in card["decision"]["options"]]
        self.assertEqual([a["type"] for a in actions], ["answer_decision", "answer_decision"])
        self.assertEqual(actions[0]["waive"], ["F1"])

        loop_questions.decision_answer(self.coordinator, task["run_id"], "Keep it", waive=["F1"], report=latest)
        closed = conversation.get(self.coordinator.db, card["id"])["decision"]["resolved"]
        self.assertEqual(closed["note"], "Keep it", "an answer in words closes the card it answers")
        question = [r for r in qa_ledger.rows(self.coordinator.db) if r["entry_id"] == card["id"]][0]
        self.assertEqual((question["state"], question["answer"]), ("answered", "Keep it"))
        run = scenario_runs.get(self.coordinator, task["run_id"])
        self.assertEqual((run["state"], run["event"]), ("QUEUED", "assess"))
        self.assertEqual(run["context"]["owner_waived"], {"report": latest, "ids": ["F1"], "reason": "Keep it"})
        again = scenario_runs.claim(self.coordinator, "chief")
        outcome, _, prompt = self.decide(again, {"outcome": "ask_owner", "reason": "ask again", "owner": self.CARD})
        self.assertIn("Keep it", prompt)
        self.assertEqual(outcome, "needs_fix", "one owner question per review")

    def test_a_lane_that_cannot_reach_its_goal_goes_to_the_end_of_the_queue_never_out_of_it(self):
        latest = self.reviewed(HIGH, counts={"HIGH": 1})
        task = self.at_assess(latest, {"HIGH": 1})
        outcome, evidence, _ = self.decide(task, {"outcome": "stop", "reason": "the goal is not reachable"})
        self.assertEqual(outcome, "unclear")
        self.assertTrue(evidence["owner_card"]["options"][-1]["end"])
        scenario_runs.complete(self.coordinator, task["run_id"], task["claim_token"], outcome, evidence,
                               evidence.pop("patch"))
        loop_questions.decision_answer(self.coordinator, task["run_id"], "Let others go first", end=True, report=latest)
        run = scenario_runs.get(self.coordinator, task["run_id"])
        self.assertEqual((run["state"], run["event"]), ("QUEUED", "assess"))
        self.assertEqual(run["context"]["owner_answer"]["by"], "the owner")


    def test_choosing_the_pause_itself_still_gives_the_owner_a_card(self):
        latest = self.reviewed(counts={})
        task = self.at_assess(latest, {})
        outcome, evidence, _ = self.decide(task, {"outcome": "unclear", "reason": "the review stopped early"})
        self.assertEqual(outcome, "unclear")
        self.assertIn("the review stopped early", evidence["owner_card"]["what"])


class TestApprovalWithoutBlocking(ChiefCase):
    """Owner, 7 Dec 2026: a converged lane merges with its MEDIUM and LOW findings."""

    def test_a_complete_review_with_only_minor_findings_approves_without_the_chief(self):
        latest = self.reviewed(MEDIUM, "REVIEW_SEVERITIES: CRITICAL=0 HIGH=0 MEDIUM=1 LOW=0", f"REVIEW_SHA: {SHA}",
                               counts={"MEDIUM": 1})
        task = self.at_assess(latest, {"MEDIUM": 1})
        with mock.patch.object(harness_limits, "run_chief", side_effect=AssertionError("the Chief was asked")):
            outcome, evidence = loop_adapters.decide(self.coordinator, task)
        self.assertEqual(outcome, "ready")
        self.assertEqual((evidence["decided_by"], evidence["counts"]["MEDIUM"]), ("policy", 1))

    def test_a_blocking_finding_or_an_incomplete_review_still_goes_to_the_chief(self):
        latest = self.reviewed(HIGH, "REVIEW_SEVERITIES: CRITICAL=0 HIGH=1 MEDIUM=0 LOW=0", f"REVIEW_SHA: {SHA}",
                               counts={"HIGH": 1})
        outcome, _, prompt = self.decide(self.at_assess(latest, {"HIGH": 1}), {"outcome": "needs_fix", "reason": "F1"})
        self.assertEqual(outcome, "needs_fix")
        self.assertIn("Review report:", prompt)
        scenario_runs.release(self.coordinator, self.run["id"], scenario_runs.claimed(self.coordinator)[0]["claim_token"], "test")
        # no stated totals: not a complete review, so it is never taken as clean
        latest = self.reviewed(MEDIUM, counts={"MEDIUM": 1})
        outcome, _, _ = self.decide(self.at_assess(latest, {"MEDIUM": 1}), {"outcome": "needs_fix", "reason": "F2"})
        self.assertEqual(outcome, "needs_fix")


class TestBackstop(ChiefCase):
    def test_a_recurring_high_finding_gets_one_redirected_round_then_goes_to_the_owner(self):
        for _ in range(3):
            latest = self.reviewed(HIGH, counts={"HIGH": 1})
        task = self.at_assess(latest, {"HIGH": 1}, chief_note="filter in the binder")
        outcome, evidence, prompt = self.decide(task, {"outcome": "needs_fix", "reason": "again",
                                                       "note": "filter in the binder"})
        self.assertIn("FINDINGS THE FIX ROUNDS ARE NOT CLOSING", prompt)
        self.assertEqual(outcome, "unclear", "the same instruction again goes to the owner")
        self.assertEqual(evidence["owner_card"]["kind"], "backstop")
        self.assertIn(["F1"], [o["waive"] for o in evidence["owner_card"]["options"]])
        scenario_runs.release(self.coordinator, self.run["id"], task["claim_token"], "test")
        outcome, _, _ = self.decide(self.at_assess(latest, {"HIGH": 1}, chief_note="filter in the binder"),
                                    {"outcome": "needs_fix", "reason": "again", "note": "move the filter into the query"})
        self.assertEqual(outcome, "needs_fix", "a changed instruction buys one more round")
        scenario_runs.release(self.coordinator, self.run["id"], scenario_runs.claimed(self.coordinator)[0]["claim_token"], "test")
        latest = self.reviewed(HIGH, counts={"HIGH": 1})
        outcome, evidence, _ = self.decide(self.at_assess(latest, {"HIGH": 1}, chief_note="move the filter into the query"),
                                           {"outcome": "needs_fix", "reason": "again", "note": "a third approach"})
        self.assertEqual((outcome, evidence["owner_card"]["kind"]), ("unclear", "backstop"),
                         "after that round a new note no longer sends it back to a fixer")

    def test_a_finding_met_by_growing_code_goes_to_the_owner_after_two_reviews(self):
        self.reviewed(HIGH, "REVIEW_SHA: " + "a" * 40, counts={"HIGH": 1})
        latest = self.reviewed(HIGH, "REVIEW_SHA: " + "b" * 40, counts={"HIGH": 1})
        with mock.patch.object(loop_adapters.loop_git, "local_checkout", return_value=str(self.tmp)), \
                mock.patch.object(loop_adapters.loop_git, "added_lines", return_value=900) as added:
            outcome, evidence, _ = self.decide(self.at_assess(latest, {"HIGH": 1}),
                                               {"outcome": "needs_fix", "reason": "again", "note": "one more case"})
        added.assert_called_once_with(str(self.tmp), "a" * 40, "b" * 40)
        self.assertEqual(outcome, "unclear")
        self.assertIn("added 900 lines", evidence["owner_card"]["what"])

    def test_growth_counts_the_fixes_not_the_integration_work_merged_into_the_lane(self):
        import subprocess

        repo = self.tmp / "growth-repo"
        repo.mkdir()

        def git(*args):
            return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                                  check=True, capture_output=True, text=True).stdout.strip()

        def commit(name, lines):
            (repo / name).write_text("".join(f"{name} {i}\n" for i in range(lines)))
            git("add", name)
            git("commit", "-q", "-m", name)

        git("init", "-q", "-b", "lane")
        commit("base.txt", 5)
        older = git("rev-parse", "HEAD")
        git("checkout", "-q", "-b", "integration")
        commit("other_lane.txt", 2000)   # another lane's work, landed on the integration branch
        git("checkout", "-q", "lane")
        commit("fix_one.txt", 30)
        git("merge", "-q", "--no-edit", "integration")   # the fixer brings the integration branch in
        commit("fix_two.txt", 12)
        newer = git("rev-parse", "HEAD")
        self.assertEqual(loop_adapters.loop_git.added_lines(str(repo), older, newer), 42)
        self.assertEqual(loop_adapters.loop_git.added_lines(str(repo), older, "no-such-commit"), 0)


class TestIntegrationGoal(ChiefCase):
    def test_the_integration_branch_is_judged_against_the_goals_of_the_lanes_it_holds(self):
        from tessallite_bot import task_ledger

        task_ledger.create(self.coordinator.db, title="L1", project="default", owner="chief", source_type="bot",
                           branch="lane-a", instruction="Fix totals",
                           context={"change": {"change_request": "Totals keep the tenant filter."}})
        self.coordinator.db.commit()
        goal = loop_adapters._goal(self.coordinator, {"project": "default", "branch": "loop-integration",
                                                      "context": {"batch_branches": ["lane-a", "lane-b"]}})
        self.assertIn("- lane-a: Totals keep the tenant filter.", goal)
        self.assertIn("- lane-b: Not recorded for this branch.", goal)

class TestFlowchart(ChiefCase):
    def test_the_chart_names_each_step_that_brings_the_owner_in_and_the_limits_in_force(self):
        from tessallite_bot import chief_outcomes

        config = self.coordinator.config
        routes = chief_outcomes.owner_routes(config.scenarios["loop"], lambda tool: config.tools[tool].adapter)
        self.assertEqual(routes, {"assess": "needs_your_decision", "fix": "question_for_you",
                                  "merge": "deep_merge_conflict", "integration_fix": "question_for_you"},
                         "a Chief step without a pause cannot ask the owner")
        limits = {item["label"]: item["value"] for item in chief_outcomes.limits()}
        self.assertEqual(limits["Reviews in a row with the same CRITICAL or HIGH finding before you are asked"], 3)

if __name__ == "__main__":
    unittest.main()
