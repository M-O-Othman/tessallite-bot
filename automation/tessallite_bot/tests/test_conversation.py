"""The conversation, the narrator, routine switches and the Chief of Staff front door."""

from __future__ import annotations

import dataclasses
import json
import shutil
import threading
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from starlette.testclient import TestClient

from tessallite_bot import (conversation, events, harness_limits, loop_questions, narrator, qa_ledger, routines,
                           scenario_runs, scheduler, team_names)
from tessallite_bot.config import load_config
from tessallite_bot.models import ConfigError
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.tests.test_loop import LOOP_TOML
from tessallite_bot.tests.test_web import build_test_config
from tessallite_bot.web import chief_actions, chief_front
from tessallite_bot.web.app import create_app


class SimpleThread:
    """Runs the target when started, so a test sees what a background thread would do."""
    def __init__(self, target, args, kwargs):
        self.target, self.args, self.kwargs = target, args, kwargs

    def start(self):
        self.target(*self.args, **self.kwargs)


class ConversationCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="conversation-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        config = build_test_config(self.tmp)
        config.source.write_text(config.source.read_text() + LOOP_TOML, encoding="utf-8")
        self.coordinator = Coordinator(load_config(config.source))
        self.addCleanup(self.coordinator.close)
        self.db = self.coordinator.db

    def entries(self, project="default"):
        return conversation.entries(self.db, project)

    def model_says(self, reply: str, *actions: dict):
        payload = json.dumps({"reply": reply, "actions": list(actions)})
        return mock.patch.object(chief_front, "ask_model", return_value=payload)

    def fake_enrol(self):
        """Enrolment without a Git remote: the branch is queued at a fixed commit."""
        def enrol(coordinator, scenario, project, branch):
            return scenario_runs.enqueue(coordinator, scenario, project, branch, sha="a" * 40)
        return mock.patch.object(chief_actions.loop_enrol, "enrol", side_effect=enrol)


class TestEntries(ConversationCase):
    def test_a_project_sees_its_own_and_global_entries_in_order(self):
        conversation.append(self.db, "default", "owner", "hello")
        conversation.append(self.db, None, "event", "linuxOX is answering again")
        conversation.append(self.db, "other", "owner", "elsewhere")
        self.db.commit()
        self.assertEqual([e["text"] for e in self.entries()], ["hello", "linuxOX is answering again"])
        newest = self.entries()[-1]["id"]
        conversation.append(self.db, "default", "chief", "hi")
        self.assertEqual([e["text"] for e in conversation.entries(self.db, "default", after=newest)], ["hi"])

    def test_a_decision_is_answered_once(self):
        entry = conversation.append(self.db, "default", "decision", "Switch on?",
                                    decision={"options": [{"id": "yes", "label": "Yes"}]})
        self.assertEqual(conversation.resolve(self.db, entry, "yes")["label"], "Yes")
        with self.assertRaises(ValueError):
            conversation.resolve(self.db, entry, "yes")

    def test_a_question_asked_again_closes_its_earlier_card(self):
        # 22 Nov 2026: "Add lane/bug-15141 to the loop?" was asked twice; the owner answered the
        # second card and the first kept counting as a decision waiting for them
        def enrol(branch):
            return {"options": [{"id": "yes", "label": "Add it", "action": {"type": "enrol_branch", "branch": branch}},
                                {"id": "no", "label": "Not now", "action": {"type": "none"}}]}
        first = conversation.append(self.db, "default", "decision", "Add lane/a?", decision=enrol("lane/a"))
        other = conversation.append(self.db, "default", "decision", "Add lane/b?", decision=enrol("lane/b"))
        plain = conversation.append(self.db, "default", "decision", "Clear the chat?",
                                    decision={"options": [{"id": "yes", "label": "Yes", "action": {"type": "none"}}]})
        again = conversation.append(self.db, "default", "decision", "Add lane/a?", decision=enrol("lane/a"))
        state = {i: (conversation.get(self.db, i)["decision"]["resolved"] or {}).get("superseded_by")
                 for i in (first, other, plain, again)}
        self.assertEqual(state, {first: again, other: None, plain: None, again: None})
        with self.assertRaises(ValueError):          # the closed card takes no answer
            conversation.resolve(self.db, first, "yes")
        self.assertEqual(conversation.resolve(self.db, again, "yes")["label"], "Add it")


class TestArchive(ConversationCase):
    """Owner, 20 Nov 2026: archive old chat ("Hide, Elkabeer forgets"); nothing is deleted."""

    def test_archived_chat_leaves_the_view_and_the_chiefs_memory_but_open_questions_stay(self):
        old = conversation.append(self.db, "default", "owner", "an old request")
        conversation.append(self.db, "default", "chief", "an old reply")
        answered = conversation.append(self.db, "default", "decision", "Switch on?",
                                       decision={"options": [{"id": "yes", "label": "Yes"}]})
        conversation.resolve(self.db, answered, "yes")
        conversation.append(self.db, "default", "decision", "Merge it?",
                            decision={"options": [{"id": "yes", "label": "Merge"}]})
        conversation.append(self.db, "other", "owner", "another project")
        self.db.execute("UPDATE conversation_entries SET utc = '2026-01-01T00:00:00+00:00' WHERE id = ?", (old,))
        self.db.commit()

        # before a date: only what was written before it
        self.assertEqual(conversation.archive(self.db, "default", "2026-06-01T00:00:00+00:00"), 1)
        self.assertEqual([e["text"] for e in self.entries()], ["an old reply", "Switch on?", "Merge it?"])

        # everything now: the question still waiting for an answer stays, other projects are untouched
        self.assertEqual(conversation.archive(self.db, "default"), 3)
        self.assertEqual([e["text"] for e in self.entries()], ["Merge it?"])
        self.assertEqual([h["text"] for h in chief_front._history(self.coordinator, "default")], ["Merge it?"])
        self.assertEqual([e["text"] for e in self.entries("other")], ["another project"])
        conversation.append(self.db, "default", "owner", "a new start")
        self.assertEqual([e["text"] for e in self.entries()], ["Merge it?", "a new start"])
        self.assertEqual([e["text"] for e in conversation.entries(self.db, "default", archived=True)],
                         ["an old request", "an old reply", "Switch on?"])

        self.assertEqual(conversation.restore(self.db, "default"), 3)
        self.assertEqual(len(self.entries()), 5)   # the three archived back, the open question, the new start

    def test_a_waiting_question_older_than_the_first_page_still_shows(self):
        waiting = conversation.append(self.db, "default", "decision", "Restore old versions?",
                                      decision={"options": [{"id": "yes", "label": "Verified only"}]})
        answered = conversation.append(self.db, "default", "decision", "Switch on?",
                                       decision={"options": [{"id": "yes", "label": "Yes"}]})
        conversation.resolve(self.db, answered, "yes")
        for i in range(5):
            conversation.append(self.db, "default", "chief", f"update {i}")
        shown = conversation.entries(self.db, "default", limit=3)
        self.assertEqual([e["text"] for e in shown], ["Restore old versions?", "update 2", "update 3", "update 4"])
        self.assertEqual(shown[0]["id"], waiting)

    def test_clear_chat_asks_first_and_archives_on_the_button(self):
        conversation.append(self.db, "default", "owner", "an old request")
        self.db.commit()
        with self.model_says("Shall I?", {"type": "archive_chat"}):
            chief_front.submit(self.coordinator, "default", "clear chat", background=False)
        card = self.entries()[-1]
        self.assertEqual(card["kind"], "decision")
        self.assertEqual(conversation.archived_upto(self.db, "default"), 0, "nothing archived before the button")
        chief_front.decide(self.coordinator, card["id"], "yes")
        self.assertEqual([e["kind"] for e in self.entries()], ["chief"])
        self.assertIn("Archived 4 messages", self.entries()[0]["text"])


class TestNarrator(ConversationCase):
    def test_history_is_not_replayed_and_new_events_become_plain_chips(self):
        events.record(self.db, "machine_unreachable", machine="old")
        self.db.commit()
        self.assertEqual(narrator.narrate(self.coordinator), 0)  # first pass sets the cursor only
        routines.switch(self.coordinator, "loop", True)
        scenario_runs.enqueue(self.coordinator, "loop", "default", "demo-1", sha="b" * 40)
        self.assertEqual(narrator.narrate(self.coordinator), 1)
        chip = self.entries()[-1]
        self.assertEqual(chip["kind"], "event")
        self.assertIn("**demo-1**", chip["text"])
        self.assertNotIn("b" * 12, chip["text"])          # identifiers stay in details
        self.assertIn("run_id", chip["details"])

    def test_a_review_outcome_reports_severities_from_the_recorded_evidence(self):
        narrator.narrate(self.coordinator)
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo-1", sha="c" * 40)
        self.db.execute(
            "INSERT INTO scenario_history (run_id, utc, event, tool, outcome, next_event, evidence_json) "
            "VALUES (?,?,?,?,?,?,?)",
            (run["id"], "now", "queued", "review", "reported", "assess",
             json.dumps({"counts": {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 0}})))
        events.record(self.db, "scenario_outcome", repository="default", branch="demo-1", scenario="loop",
                      run_id=run["id"], event="queued", tool="review", outcome="reported", next_event="assess")
        self.db.commit()
        narrator.narrate(self.coordinator)
        self.assertEqual(self.entries()[-1]["text"], "Review of **demo-1** finished: 1 HIGH, 2 MEDIUM")

    def test_a_fix_is_told_when_it_starts_not_again_when_it_finishes(self):
        narrator.narrate(self.coordinator)
        common = dict(repository="default", branch="demo-1", scenario="loop", run_id=1, event="fix", tool="fixer")
        events.record(self.db, "loop_activity", operator="ada", plan_id="P-1", text="fix started", **common)
        events.record(self.db, "loop_activity", text="fixer finished: pushed", outcome="pushed", **common)
        self.db.commit()
        narrator.narrate(self.coordinator)
        texts = [team_names.render(self.coordinator.config, e["text"]) for e in self.entries() if e["kind"] == "event"]
        self.assertEqual(texts, ["Ada is fixing **demo-1**"])

    def test_a_resumed_run_continues_where_it_paused_not_at_a_new_review(self):
        narrator.narrate(self.coordinator)
        events.record(self.db, "scenario_enqueued", repository="default", branch="demo-1", scenario="loop",
                      run_id=1, event="fix", resumed=True)
        self.db.commit()
        narrator.narrate(self.coordinator)
        self.assertIn("**demo-1** continues", self.entries()[-1]["text"])
        self.assertNotIn("review is queued", self.entries()[-1]["text"])

    def test_a_job_not_yet_placed_is_told_as_on_any_machine(self):
        narrator.narrate(self.coordinator)
        events.record(self.db, "approval_required", machine="any", plan_id="P-1", mode="read")
        self.db.commit()
        narrator.narrate(self.coordinator)
        self.assertEqual(self.entries()[-1]["text"], "A task on any machine is waiting for your approval")

    def test_a_repeated_sentence_is_written_once(self):
        narrator.narrate(self.coordinator)
        for _ in range(3):
            events.record(self.db, "machine_unreachable", machine="cleo")
        self.db.commit()
        self.assertEqual(narrator.narrate(self.coordinator), 1)


class TestLoopBoard(ConversationCase):
    def board(self):
        from tessallite_bot.operations import _scenario_run
        runs = [_scenario_run(self.coordinator, r) for r in scenario_runs.list_runs(self.coordinator, "default")]
        return narrator.loop_board(self.coordinator, runs)

    def test_only_an_open_card_makes_a_pause_an_owner_decision(self):
        from tessallite_bot import operations, task_board
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha="f" * 40)
        self.db.execute("UPDATE scenario_runs SET state='PAUSED' WHERE id=?", (run["id"],))
        def lane():
            return operations.current(self.coordinator, "default")["lanes"][0]

        self.assertIsNone(lane()["decision_id"])
        self.assertNotIn("your decision", lane()["line"])
        self.assertNotIn("your answer", task_board.rows(self.coordinator)["tasks"][0]["status"])
        card = conversation.append(self.db, "default", "decision", "Continue?", decision={"options": [
            {"label": "Continue", "action": {"type": "answer_decision", "run_id": run["id"]}}]})
        self.assertEqual(lane()["decision_id"], card)
        self.assertIn("your decision", lane()["line"])
        self.assertIn("your answer", task_board.rows(self.coordinator)["tasks"][0]["status"])
        conversation.close(self.db, card, "Withdrawn")
        self.assertIsNone(lane()["decision_id"])

    def test_current_work_keeps_every_active_lane_and_limits_completed_history(self):
        from tessallite_bot import operations
        count = self.coordinator.config.web.visible_cards + 4
        for n in range(count):
            scenario_runs.enqueue(self.coordinator, "loop", "default", f"completed-{n}", sha="f" * 40)
        self.db.execute("UPDATE scenario_runs SET state='DONE'")
        for n in range(count):
            scenario_runs.enqueue(self.coordinator, "loop", "default", f"active-{n}", sha="e" * 40)
        lanes = operations.current(self.coordinator, "default")["lanes"]
        self.assertEqual({r["branch"] for r in lanes if r["state"] == "QUEUED"}, {f"active-{n}" for n in range(count)})
        self.assertEqual(sum(r["state"] == "DONE" for r in lanes), self.coordinator.config.web.visible_cards)

    def test_each_branch_is_one_plain_line(self):
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo-1", sha="f" * 40)
        self.assertEqual(self.board()[0]["line"], "Waiting: the loop is paused")
        routines.switch(self.coordinator, "loop", True)
        self.assertEqual(self.board()[0]["line"], "Waiting for its review")
        self.db.execute("UPDATE scenario_runs SET state = 'BLOCKED' WHERE id = ?", (run["id"],))
        self.db.execute(
            "INSERT INTO scenario_history (run_id, utc, event, tool, outcome, next_event, evidence_json) "
            "VALUES (?,?,?,?,?,?,?)", (run["id"], "now", "queued", "review", "failed", "$blocked",
                                        json.dumps({"error": "the review job did not finish"})))
        entry = self.board()[0]
        self.assertEqual(entry["tone"], "attention")
        self.assertEqual(entry["line"], "Stopped: the review job did not finish. Ask Chief of Staff to retry it.")

    def test_a_step_waiting_for_its_busy_tool_is_not_shown_as_worked_on(self):
        routines.switch(self.coordinator, "loop", True)
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo-1", sha="f" * 40)
        claimed = scenario_runs.claim(self.coordinator, "review")
        self.db.execute("INSERT INTO plans (id, revision, raw_plan_path, state, created_utc) "
                        "VALUES ('P-x', 1, 'x', 'RUNNING', 'now')")
        self.db.execute("INSERT INTO jobs (id, plan_id, machine, agent, branch, mode, depends_on_json, state) "
                        "VALUES ('P-x:J1', 'P-x', 'localtest', 'fakeagent', NULL, 'read', '[]', 'QUEUED')")
        scenario_runs.attach(self.coordinator, run["id"], claimed["claim_token"], {"loop_plan": "P-x"})
        self.db.commit()
        entry = self.board()[0]
        self.assertEqual((entry["tone"], entry["waiting"]), ("waiting", True))
        self.assertIn("Waiting for the reviewer", entry["line"])
        self.db.execute("UPDATE jobs SET state = 'RUNNING' WHERE id = 'P-x:J1'")
        self.db.commit()
        self.assertEqual(self.board()[0]["tone"], "active")

    def test_a_review_step_running_its_tests_is_not_shown_as_reviewed(self):
        routines.switch(self.coordinator, "loop", True)
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo-1", sha="f" * 40)
        claimed = scenario_runs.claim(self.coordinator, "review")
        self.db.execute("INSERT INTO plans (id, revision, raw_plan_path, state, created_utc) "
                        "VALUES ('P-t', 1, 'x', 'RUNNING', 'now')")
        self.db.execute("INSERT INTO jobs (id, plan_id, machine, agent, branch, mode, depends_on_json, state) "
                        "VALUES ('P-t:J1', 'P-t', 'localtest', 'fakeagent', 'demo-1', 'read', '[]', 'QUEUED')")
        scenario_runs.attach(self.coordinator, run["id"], claimed["claim_token"],
                             {"loop_plan": "P-t", "loop_plan_stage": "tests"})
        self.db.commit()
        entry = self.board()[0]
        self.assertEqual((entry["waiting"], entry["testing"]), (True, True))
        self.assertIn("test slot", entry["line"], "it waits for a test slot, not for the reviewer")
        self.db.execute("UPDATE jobs SET state = 'RUNNING' WHERE id = 'P-t:J1'")
        self.db.commit()
        entry = self.board()[0]
        self.assertEqual((entry["tone"], entry["testing"]), ("active", True))
        self.assertIn("tests are running", entry["line"])
        self.assertNotIn("Being reviewed", entry["line"])

    def test_reviews_are_counted_per_branch_across_its_runs(self):
        first = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo-1", sha="f" * 40)
        self.db.execute("UPDATE scenario_runs SET state = 'DONE' WHERE id = ?", (first["id"],))
        second = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo-1", sha="e" * 40)
        other = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo-2", sha="d" * 40)
        for run_id in (first["id"], second["id"], other["id"]):
            self.db.execute(
                "INSERT INTO scenario_history (run_id, utc, event, tool, outcome, next_event, evidence_json) "
                "VALUES (?,?,?,?,?,?,?)", (run_id, "now", "queued", "review", "reported", "assess", "{}"))
        self.db.commit()
        counts = {e["branch"]: e["reviews"] for e in self.board()}
        self.assertEqual(counts, {"demo-1": 2, "demo-2": 1})

    def test_a_withdrawn_branch_is_not_on_the_board(self):
        first = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo-1", sha="f" * 40)
        self.db.execute("UPDATE scenario_runs SET state = 'DONE' WHERE id = ?", (first["id"],))
        later = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo-1", sha="e" * 40)
        self.db.execute("UPDATE scenario_runs SET state = 'SUPERSEDED' WHERE id = ?", (later["id"],))
        self.db.commit()
        self.assertEqual(self.board(), [])   # not the newer withdrawn run, nor the older finished one

    def test_clearing_completed_branches_hides_them_but_the_day_keeps_them(self):
        from tessallite_bot import operations
        merged = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo-1", sha="f" * 40)
        scenario_runs.enqueue(self.coordinator, "loop", "default", "demo-2", sha="e" * 40)
        today = operations._now().date().isoformat()
        self.db.execute("UPDATE scenario_runs SET state = 'DONE', updated_utc = ? WHERE id = ?",
                        (operations._now().isoformat(), merged["id"]))
        self.db.execute(
            "INSERT INTO scenario_history (run_id, utc, event, tool, outcome, next_event, evidence_json) "
            "VALUES (?,?,?,?,?,?,?)", (merged["id"], operations._now().isoformat(), "merge", "merge", "merged", "$done", "{}"))
        self.db.commit()
        self.assertEqual({e["branch"]: e["tone"] for e in self.board()}, {"demo-1": "done", "demo-2": "waiting"})
        self.assertEqual(operations.clear_completed(self.coordinator, "default"), 1)
        self.assertEqual([e["branch"] for e in self.board()], ["demo-2"])
        self.assertEqual(operations._merged_today(self.coordinator, "default", today), ["demo-1"])
        # a branch that completes after the clearing shows again
        self.db.execute("UPDATE scenario_runs SET updated_utc = ? WHERE id = ?",
                        ((operations._now() + timedelta(seconds=1)).isoformat(), merged["id"]))
        self.db.commit()
        self.assertIn("demo-1", [e["branch"] for e in self.board()])


class TestSettingsChange(ConversationCase):
    def ask(self, *changes):
        action = {"type": "change_settings", "why": "The owner asked.", "changes": list(changes)}
        with self.model_says("Ready for your Save.", action):
            chief_front.submit(self.coordinator, "default", "change it", background=False)
        return self.entries()[-1]

    def test_a_change_is_shown_before_and_after_and_written_only_on_save(self):
        card = self.ask({"table": "planner", "set": {"max_passes": 2}})
        self.assertEqual(card["kind"], "decision")
        self.assertIn("**max_passes**: 1 -> 2", card["text"])
        self.assertEqual(self.coordinator.config.planner.max_passes, 1)
        chief_front.decide(self.coordinator, card["id"], "save")
        self.assertEqual(self.coordinator.config.planner.max_passes, 2)

    def test_the_owners_tables_and_a_change_that_breaks_the_settings_are_refused(self):
        self.assertIn("owner in Settings", self.ask({"table": "web", "set": {"host": "0.0.0.0"}})["text"])
        broken = self.ask({"table": "planner", "set": {"agent": "no-such-agent"}})
        self.assertEqual(broken["kind"], "chief")
        self.assertIn("could not prepare that settings change", broken["text"])
        from tessallite_bot import settings_change
        shown = settings_change.view(self.coordinator)
        self.assertIn("planner", shown)
        self.assertFalse([t for t in shown if t.split(".")[0] in ("web", "paths")])


class TestRoutineSwitch(ConversationCase):
    def test_routines_start_off_and_the_queue_waits_until_switched_on(self):
        self.assertFalse(routines.is_on(self.db, "loop"))
        scenario_runs.enqueue(self.coordinator, "loop", "default", "demo-1", sha="d" * 40)
        self.assertIsNone(scenario_runs.claim(self.coordinator, "review"))
        routines.switch(self.coordinator, "loop", True)
        self.assertIsNotNone(scenario_runs.claim(self.coordinator, "review"))


class TestFrontDoor(ConversationCase):
    def test_a_question_gets_the_models_reply_and_no_work_starts(self):
        with self.model_says("Nothing is running right now."):
            chief_front.submit(self.coordinator, "default", "How are we doing?", background=False)
        kinds = [(e["kind"], e["text"]) for e in self.entries()]
        self.assertEqual(kinds, [("owner", "How are we doing?"), ("chief", "Nothing is running right now.")])
        self.assertFalse(chief_front.pending(self.coordinator, "default"))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM scenario_runs").fetchone()[0], 0)

    def test_enrolment_queues_the_branch_and_offers_to_switch_a_paused_routine_on(self):
        with self.model_says("Adding **demo-1** to the loop.", {"type": "enrol_branch", "branch": "demo-1"}), \
                self.fake_enrol():
            chief_front.submit(self.coordinator, "default", "add branch demo-1 to the loop", background=False)
        self.assertEqual(scenario_runs.list_runs(self.coordinator, "default")[0]["subject"], "demo-1")
        card = self.entries()[-1]
        self.assertEqual(card["kind"], "decision")
        chief_front.decide(self.coordinator, card["id"], "yes")
        self.assertTrue(routines.is_on(self.db, "loop"))
        self.assertIn("is on", self.entries()[-1]["text"])

    def test_preparing_a_branch_waits_for_the_owner_then_copies_and_enrols_it(self):
        action = {"type": "prepare_branch", "branch": "loop-lite", "from": "lite", "routine": "loop"}
        copied = {"branch": "loop-lite", "source": "lite", "sha": "e" * 40}
        with self.model_says("I can prepare that.", action), \
                mock.patch.object(chief_actions.loop_git, "copy_branch", return_value=copied) as copy:
            chief_front.submit(self.coordinator, "default", "benchmark the loop on lite", background=False)
            card = self.entries()[-1]
            self.assertEqual(card["kind"], "decision")
            copy.assert_not_called()                        # nothing happens before the owner agrees
            with self.fake_enrol():
                chief_front.decide(self.coordinator, card["id"], "yes")
            copy.assert_called_once()
        self.assertEqual(scenario_runs.list_runs(self.coordinator, "default")[0]["subject"], "loop-lite")
        texts = [e["text"] for e in self.entries()]
        self.assertTrue(any("Created **loop-lite**" in t for t in texts))

    def test_an_unreadable_model_answer_falls_back_to_the_records(self):
        with mock.patch.object(chief_front, "ask_model", return_value="not json at all"):
            chief_front.submit(self.coordinator, "default", "status", background=False)
        reply = self.entries()[-1]
        self.assertEqual(reply["kind"], "chief")
        self.assertIn("cannot act on this yet", reply["text"])

    def plans(self):
        return self.db.execute("SELECT COUNT(*) AS n FROM plans").fetchone()["n"]

    def test_proposed_work_waits_for_start_work(self):
        with self.model_says("Here is the plan.", {"type": "run_plan", "text": "read issues on localtest"}):
            chief_front.submit(self.coordinator, "default", "read the issues", background=False)
        card = self.entries()[-1]["cards"][0]
        self.assertEqual(card["type"], "preview")
        self.assertEqual(card["plan_text"], "read issues on localtest")
        self.assertEqual(self.plans(), 0, "nothing starts before the owner selects Start work")

    def test_what_the_chief_promised_reaches_the_plan_with_the_owners_words(self):
        action = {"type": "run_plan", "text": "review the branch from the beginning",
                  "understood": "a GPT deep review of the whole code on branch enhancement"}
        with self.model_says("A GPT review of enhancement, from the beginning.", action):
            chief_front.submit(self.coordinator, "default", "review the branch from the beginning", background=False)
        text = self.entries()[-1]["cards"][0]["plan_text"]
        self.assertTrue(text.startswith("review the branch from the beginning"))
        self.assertIn("a GPT deep review of the whole code on branch enhancement", text)

    def test_with_the_preview_switched_off_proposed_work_starts_at_once(self):
        import dataclasses
        cfg = self.coordinator.config
        self.coordinator.config = dataclasses.replace(
            cfg, chat=dataclasses.replace(cfg.chat, confirm_before_dispatch=False))
        with self.model_says("Starting.", {"type": "run_plan", "text": "read issues on localtest"}):
            chief_front.submit(self.coordinator, "default", "read the issues", background=False)
        card = self.entries()[-1]["cards"][0]
        self.assertEqual(card["type"], "plan")
        self.assertEqual(self.plans(), 1)

    def test_the_fallback_never_starts_work(self):
        def plans():
            return self.coordinator.db.execute("SELECT COUNT(*) AS n FROM plans").fetchone()["n"]
        for message in ("read issues on localtest", "run the scheduler now", "help me write a plan"):
            with mock.patch.object(chief_front, "ask_model", return_value=None), \
                    mock.patch.object(self.coordinator, "tick") as tick:
                chief_front.submit(self.coordinator, "default", message, background=False)
            tick.assert_not_called()
            self.assertEqual(plans(), 0, message)
            self.assertFalse(any(e["cards"] for e in self.entries()), message)


class TestLimitFallback(ConversationCase):
    def test_a_limited_model_gives_a_short_briefing_without_the_raw_error(self):
        # owner, 6 Dec 2026: the fallback pasted the provider's JSON, prompt text and repeated lines
        for branch in ("lane/X13-calculated", "lane/X19-dialect", "lane/X20-measures"):
            run = scenario_runs.enqueue(self.coordinator, "loop", "default", branch, sha="a" * 40)
            if branch != "lane/X20-measures":
                with self.coordinator._lock:
                    self.db.execute("UPDATE scenario_runs SET state = 'BLOCKED' WHERE id = ?", (run["id"],))
                    self.db.execute(
                        "INSERT INTO scenario_history (run_id, utc, event, tool, outcome, next_event, evidence_json) "
                        "VALUES (?, '2026-12-06T05:00:00', 'review', 'fixer', 'fail', '$blocked', ?)",
                        (run["id"], json.dumps({"error": "the agent 'agy' is not installed on host 'hagras' "
                                                         "(after 3 attempts)"})))
                    self.db.commit()
        raw = 'AGY_ERROR: {"short_error":"RESOURCE_EXHAUSTED (code 429)"} Resets in 1h54m17s.'
        with mock.patch.object(chief_front, "ask_model", side_effect=chief_front.ProviderError(raw)):
            chief_front.submit(self.coordinator, "default", "How are we doing?", background=False)
        text = self.entries()[-1]["text"]
        self.assertNotIn("AGY_ERROR", text)
        self.assertNotIn("RESOURCE_EXHAUSTED", text)
        self.assertIn("usage limit until", text)
        self.assertIn("- Stopped, needs attention: X13, X19. Reason: the agent 'agy' is not installed on host "
                      "'hagras'.", text)
        self.assertNotIn("after 3 attempts", text)
        self.assertIn("Waiting to start: 1 in the loop", text)


class TestFrontDoorSafety(ConversationCase):
    def runs(self):
        return scenario_runs.list_runs(self.coordinator, "default")

    def test_a_branch_the_owner_did_not_name_waits_for_a_button(self):
        # text in the history or the facts must not be able to steer work onto a branch
        with self.model_says("Adding it.", {"type": "enrol_branch", "branch": "other-work"}), self.fake_enrol():
            chief_front.submit(self.coordinator, "default", "add my latest branch to the loop", background=False)
        self.assertEqual(self.runs(), [])
        card = self.entries()[-1]
        self.assertEqual(card["kind"], "decision")
        with self.fake_enrol():
            chief_front.decide(self.coordinator, card["id"], "yes")
        self.assertEqual(self.runs()[0]["subject"], "other-work")

    def test_a_branch_named_only_in_the_watch_report_waits_for_a_button(self):
        # the watch writes branch names into its report; only the owner's own words confirm one
        with self.model_says("It can go back in.", {"type": "enrol_branch", "branch": "demo-2"}), self.fake_enrol():
            chief_front.respond(self.coordinator, "default", "- demo-2 is blocked and has new commits", source="watch")
        self.assertEqual(self.runs(), [])
        self.assertEqual(self.entries()[-1]["kind"], "decision")

    def test_a_choice_is_asked_with_buttons_that_answer_as_the_owner(self):
        ask = {"type": "ask_owner", "question": "How should demo-2 continue?",
               "details": "Its last fix stopped on a provider limit; nothing was pushed.",
               "options": [{"label": "Retry", "say": "add demo-2 to the loop", "impact": "Starts the fix again."},
                           {"label": "Leave it", "say": "leave demo-2 as it is"}]}
        with self.model_says("Two routes.", ask):
            chief_front.respond(self.coordinator, "default", "- demo-2 is blocked", source="watch")
        card = self.entries()[-1]
        self.assertEqual(card["kind"], "decision")
        # what is decided and what each option does are on the card (owner, 5 Dec 2026)
        self.assertIn("nothing was pushed", card["text"])
        self.assertIn("- **Retry**: Starts the fix again.", card["text"])
        self.assertEqual([o["label"] for o in card["decision"]["options"]], ["Retry", "Leave it"])
        with mock.patch.object(chief_front, "submit") as submit:
            chief_front.decide(self.coordinator, card["id"], card["decision"]["options"][0]["id"])
        submit.assert_called_once_with(self.coordinator, "default", "add demo-2 to the loop")

    def test_a_question_without_two_usable_options_is_not_drawn(self):
        ask = {"type": "ask_owner", "question": "Retry?", "options": [{"label": "Yes", "say": "retry"}]}
        with self.model_says("Shall I retry?", ask):
            chief_front.respond(self.coordinator, "default", "- demo-2 is blocked", source="watch")
        self.assertEqual(self.entries()[-1]["kind"], "chief")

    def test_a_bots_roles_change_only_on_the_owners_button(self):
        with self.model_says("Ready.", {"type": "set_bot_roles", "bot": "Ada", "roles": ["external_reviewer", "fixer"]}):
            chief_front.submit(self.coordinator, "default", "make Ada a fixer too", background=False)
        card = self.entries()[-1]
        self.assertEqual(card["kind"], "decision")
        self.assertEqual(self.coordinator.config.operators["ada"].roles, ("fixer",), "nothing saved yet")
        chief_front.decide(self.coordinator, card["id"], "yes")
        self.assertEqual(self.coordinator.config.operators["ada"].roles, ("external_reviewer", "fixer"))

    def test_an_unknown_role_is_refused(self):
        with self.model_says("Ready.", {"type": "set_bot_roles", "bot": "Ada", "roles": ["wizard"]}):
            chief_front.submit(self.coordinator, "default", "make Ada a wizard", background=False)
        self.assertIn("wizard", self.entries()[-1]["text"])
        self.assertEqual(self.coordinator.config.operators["ada"].roles, ("fixer",))

    def test_the_owners_answer_to_a_fixer_also_reaches_the_chief(self):
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo-3", sha="d" * 40)
        with mock.patch.object(chief_actions.loop_questions, "owner_answer", return_value=run), \
                mock.patch.object(chief_front, "respond") as respond, \
                mock.patch.object(chief_actions.threading, "Thread",
                                  side_effect=lambda target, args, kwargs, daemon: SimpleThread(target, args, kwargs)):
            chief_actions.carry_out(self.coordinator, "default",
                                    {"type": "answer_fixer", "run_id": run["id"], "answer": "add Fixer to Ada"})
        self.assertEqual(respond.call_args.kwargs["source"], "answer")
        self.assertIn("add Fixer to Ada", respond.call_args.args[2])

    def test_a_reply_to_the_watch_leaves_the_owners_pending_message_alone(self):
        with self.coordinator._lock:
            conversation.state_set(self.db, chief_front._pending_key("default"), "2026-10-27T00:00:00+00:00")
            self.db.commit()
        with self.model_says("Noted."):
            chief_front.respond(self.coordinator, "default", "- demo-1 is blocked", source="watch")
        self.assertTrue(chief_front.pending(self.coordinator, "default"))

    def test_a_usage_limit_is_told_with_its_reset_time_not_try_again(self):
        from types import SimpleNamespace
        line = "ERROR: You've hit your usage limit. Visit the settings or try again at Nov 2nd, 2026 6:04 AM."

        def refused(agent, context, cwd, env=None, grace_seconds=None):
            Path(context.log_file).write_text("[stderr] " + line + "\n", encoding="utf-8")
            return SimpleNamespace(exit_code=1, timed_out=False, message="", stdout="", stderr=line)

        with mock.patch.object(harness_limits, "run_agent", side_effect=refused):
            chief_front.submit(self.coordinator, "default", "retry enhancement", background=False)
        reply = self.entries()[-1]["text"]
        self.assertIn("usage limit until 06:04 UTC on 02 Nov", reply)
        self.assertIn("usage limit", reply)
        self.assertNotIn("Send it again in a moment", reply)

    def test_an_ordinary_model_failure_still_says_try_again(self):
        from types import SimpleNamespace
        with mock.patch.object(harness_limits, "run_agent",
                               return_value=SimpleNamespace(exit_code=1, timed_out=False, message="", stdout="", stderr="")):
            chief_front.submit(self.coordinator, "default", "how are we doing?", background=False)
        self.assertIn("Send it again in a moment", self.entries()[-1]["text"])

    def test_a_protected_branch_is_never_queued(self):
        with self.assertRaises(ConfigError):
            scenario_runs.enqueue(self.coordinator, "loop", "default", "main", sha="a" * 40)
        with self.model_says("Adding main.", {"type": "enrol_branch", "branch": "main"}), self.fake_enrol():
            chief_front.submit(self.coordinator, "default", "add main to the loop", background=False)
        self.assertEqual(self.runs(), [])
        self.assertIn("protected", self.entries()[-1]["text"])

    def test_model_and_git_calls_run_without_the_lock(self):
        free = []

        def lock_is_free(*_args, **_kwargs):
            seen = []

            def probe():  # another thread, as the page or the scheduler would be
                got = self.coordinator._lock.acquire(timeout=2)
                if got:
                    self.coordinator._lock.release()
                seen.append(got)

            worker = threading.Thread(target=probe)
            worker.start()
            worker.join()
            free.append(seen[0])
            return json.dumps({"reply": "On it.", "actions": [{"type": "enrol_branch", "branch": "demo-2"}]})

        def enrol(coordinator, scenario, project, branch):
            lock_is_free()
            return scenario_runs.enqueue(coordinator, scenario, project, branch, sha="a" * 40)

        with mock.patch.object(chief_front, "ask_model", side_effect=lock_is_free), \
                mock.patch.object(chief_actions.loop_enrol, "enrol", side_effect=enrol):
            chief_front.submit(self.coordinator, "default", "add demo-2 to the loop", background=False)
        self.assertEqual(free, [True, True], "the page and the scheduler must not wait for the model or Git")

    def test_a_model_name_must_be_a_plain_name(self):
        with self.model_says("Switching.", {"type": "set_bot_model", "bot": "Ada", "model": "--config=/etc/x"}):
            chief_front.submit(self.coordinator, "default", "switch Ada's model", background=False)
        self.assertEqual(self.entries()[-1]["kind"], "chief")
        self.assertIn("does not look like a model", self.entries()[-1]["text"])
        text = self.coordinator.config.source.read_text().replace(
            '[operators.ada]\n', '[operators.ada]\nmodel = "{prompt}"\n', 1)
        self.coordinator.config.source.write_text(text, encoding="utf-8")
        with self.assertRaises(ConfigError):
            load_config(self.coordinator.config.source)

    def test_one_message_is_answered_at_a_time(self):
        conversation.state_set(self.db, chief_front._pending_key("default"),
                               datetime.now(timezone.utc).isoformat())
        self.db.commit()
        with self.assertRaises(ValueError):
            chief_front.submit(self.coordinator, "default", "second message", background=False)
        # a flag left by a crash is ignored once it is older than the longest model call
        conversation.state_set(self.db, chief_front._pending_key("default"),
                               (datetime.now(timezone.utc) - timedelta(days=1)).isoformat())
        self.db.commit()
        with self.model_says("Here."):
            chief_front.submit(self.coordinator, "default", "second message", background=False)
        self.assertEqual(self.entries()[-1]["text"], "Here.")

    def test_a_failed_answer_says_so_and_clears_the_thinking_flag(self):
        with mock.patch.object(chief_front, "ask_model", side_effect=RuntimeError("boom")):
            chief_front.submit(self.coordinator, "default", "status", background=False)
        self.assertIn("nothing was done", self.entries()[-1]["text"])
        self.assertFalse(chief_front.pending(self.coordinator, "default"))

    def test_switching_a_routine_needs_a_real_yes_or_no(self):
        with self.model_says("Pausing.", {"type": "switch_routine", "routine": "loop", "on": "false"}):
            chief_front.submit(self.coordinator, "default", "pause the loop", background=False)
        self.assertEqual(self.entries()[-1]["kind"], "chief")
        self.assertIn("switch it on or pause it", self.entries()[-1]["text"])


REVIEW_ONLY = {
    "description": "Review a branch and stop", "start_event": "review",
    "steps": [
        {"event": "review", "task": "Review the exact commit", "tool": "review",
         "outcomes": {"reported": "decide", "failed": "$blocked"}},
        {"event": "decide", "task": "Read the report", "tool": "chief",
         "outcomes": {"fine": "$done", "unclear": "$pause"}},
    ],
}


class TestRoutineDesign(ConversationCase):
    def propose(self, routine, **extra):
        action = {"type": "design_routine", "name": "review_only", "routine": routine, **extra}
        with self.model_says("Here is the routine.", action):
            chief_front.submit(self.coordinator, "default", "build a review-only routine", background=False)
        return self.entries()[-1]

    def test_a_proposed_routine_is_drawn_and_saved_only_on_save(self):
        card = self.propose(REVIEW_ONLY)
        self.assertEqual(card["kind"], "decision")
        drawn = card["cards"][0]
        self.assertEqual((drawn["type"], drawn["definition"]["start_event"]), ("routine", "review"))
        self.assertEqual(drawn["definition"]["projects"], ["default"], "the selected project is filled in")
        self.assertNotIn("review_only", self.coordinator.config.scenarios)
        chief_front.decide(self.coordinator, card["id"], "save")
        saved = self.coordinator.config.scenarios["review_only"]
        self.assertEqual(saved.steps["review"].outcomes["reported"], "decide")
        self.assertFalse(routines.is_on(self.db, "review_only"), "a saved routine starts switched off")
        self.assertIn("switched off", self.entries()[-1]["text"])

    def test_a_saved_routine_is_drawn_again_as_saved(self):
        chief_front.decide(self.coordinator, self.propose(REVIEW_ONLY)["id"], "save")
        with self.model_says("Here it is.", {"type": "show_routine", "name": "review_only"}):
            chief_front.submit(self.coordinator, "default", "show me the review only flow", background=False)
        drawn = self.entries()[-1]["cards"][0]["definition"]
        self.assertEqual([s["event"] for s in drawn["steps"]], ["review", "decide"])

    def test_switched_on_only_when_the_owner_asked(self):
        card = self.propose(REVIEW_ONLY, switch_on=True)
        chief_front.decide(self.coordinator, card["id"], "save")
        self.assertTrue(routines.is_on(self.db, "review_only"))

    def test_a_broken_routine_is_refused_with_the_reason(self):
        broken = {**REVIEW_ONLY, "steps": [dict(REVIEW_ONLY["steps"][0], outcomes={"reported": "nowhere"})]}
        reply = self.propose(broken)
        self.assertEqual(reply["kind"], "chief")
        self.assertIn("could not put that routine together", reply["text"])
        self.assertIn("nowhere", reply["text"])

    def test_change_and_discard_save_nothing(self):
        card = self.propose(REVIEW_ONLY)
        chief_front.decide(self.coordinator, card["id"], "change")
        self.assertIn("What should change", self.entries()[-1]["text"])
        card = self.propose(REVIEW_ONLY)
        chief_front.decide(self.coordinator, card["id"], "discard")
        self.assertNotIn("review_only", self.coordinator.config.scenarios)

    def test_the_model_sees_the_tools_their_outcomes_and_the_routines(self):
        prompt = chief_front._prompt(self.coordinator, "default", "build a routine")
        header = "ROUTINE BUILDING (tools, their outcomes, and the routines that exist):\n"
        building = json.loads(prompt.split(header, 1)[1].split("\n\nOWNER", 1)[0])
        review = next(t for t in building["tools"] if t["id"] == "review")
        self.assertEqual(review["outcomes"], ["reported", "failed"])
        self.assertIn("loop", [r["id"] for r in building["routines"]])


class TestQuestionLedger(ConversationCase):
    """Owner, 22 Nov 2026: a ledger of the questions the Bots and the Chief of Staff raised and how
    the Chief of Staff or the owner answered them, with the option the owner chose."""

    def test_the_option_the_owner_presses_is_recorded_with_its_instruction(self):
        card = conversation.append(self.db, "default", "decision", "Merge L22 now?", decision={"options": [
            {"id": "a", "label": "Merge now", "action": {"type": "none"}},
            {"id": "b", "label": "Wait for the review", "action": {"type": "answer_decision", "run_id": 99,
                                                                    "answer": "Hold the merge until the review."}}]})
        self.db.commit()
        with mock.patch.object(chief_front, "carry_out"):   # the routine run is not under test
            chief_front.decide(self.coordinator, card, "b")
        (row,) = qa_ledger.rows(self.db)
        self.assertEqual((row["asked_by"], row["question"], row["options"]),
                         ("chief", "Merge L22 now?", ["Merge now", "Wait for the review"]))
        self.assertEqual((row["state"], row["answered_by"], row["choice"], row["answer"]),
                         ("answered", "owner", "Wait for the review", "Hold the merge until the review."))

    def test_a_chat_question_names_its_work_and_the_chief_reads_the_ledger_before_asking(self):
        chief_actions.apply(self.coordinator, "default", [{
            "type": "ask_owner", "question": "Fix hosting now or wait?", "work": "lane/L43-password-guessing-limits",
            "earlier": ["#49"], "options": [{"label": "Fix now", "say": "Fix hosting now"},
                                            {"label": "Wait", "say": "Wait for the hosting change"}]}], "")
        (row,) = qa_ledger.rows(self.db)
        self.assertEqual(row["branch"], "lane/L43-password-guessing-limits")
        # the card stands on its own (owner, 24 Nov 2026): the earlier answer is in its record only
        self.assertEqual(row["question"], "Fix hosting now or wait?")
        (card,) = [e for e in conversation.entries(self.db, "default") if e.get("decision")]
        self.assertEqual(card["decision"]["earlier"], [49])
        prompt = chief_front._prompt(self.coordinator, "default", "hello")
        self.assertIn(f"#{row['id']} (", prompt)
        self.assertIn("WAITING for the owner: Fix hosting now or wait?", prompt)

    def test_a_question_about_machines_is_withdrawn_once_one_is_switched(self):
        # owner, 10 Dec 2026: a card asked to switch the fixers on after a settings change had
        # switched them on, and its later answer "keep them off" stood as an owner decision
        chief_actions.apply(self.coordinator, "default", [
            {"type": "ask_owner", "question": "Ada's machine is on. Switch it off to save usage?",
             "machines": ["Ada"], "options": [{"label": "Switch off", "say": "Switch Ada's machine off"},
                                              {"label": "Keep on", "say": "Keep Ada's machine on"}]},
            {"type": "ask_owner", "question": "Fix hosting now or wait?",
             "options": [{"label": "Fix now", "say": "Fix hosting now"},
                         {"label": "Wait", "say": "Wait for the hosting change"}]}], "")
        about_machine, other = [e for e in conversation.entries(self.db, "default") if e.get("decision")]
        self.assertEqual(about_machine["decision"]["machines"], {"localtest": True}, "named through its Bot")
        scheduler._withdraw_outdated(self.coordinator)
        self.assertIsNone(conversation.get(self.db, about_machine["id"])["decision"].get("resolved"),
                          "nothing changed yet")

        machine = self.coordinator.config.machines["localtest"]
        self.coordinator.config.machines["localtest"] = dataclasses.replace(machine, enabled=False)
        scheduler._withdraw_outdated(self.coordinator)

        resolved = conversation.get(self.db, about_machine["id"])["decision"]["resolved"]
        self.assertEqual((resolved["choice"], resolved["withdrawn"]), (None, True))
        self.assertIn("localtest is off", resolved["note"])
        self.assertIsNone(conversation.get(self.db, other["id"])["decision"].get("resolved"))
        rows = {row["question"]: row for row in qa_ledger.rows(self.db)}
        withdrawn = rows["Ada's machine is on. Switch it off to save usage?"]
        self.assertEqual((withdrawn["state"], withdrawn["answered_by"]), ("withdrawn", "chief"))
        self.assertEqual(rows["Fix hosting now or wait?"]["state"], "open")
        self.assertEqual(qa_ledger.project_decisions(self.db, "default", question_chars=500, answer_chars=500), [],
                         "a withdrawn question is no owner decision")

    def test_the_page_reads_the_ledger_with_names_and_earlier_questions_are_filled_in_once(self):
        conversation.append(self.db, "default", "decision", "[[chief]] asks: keep the scope?", decision={
            "options": [{"id": "y", "label": "Keep it", "action": {"type": "none"}},
                        {"id": "n", "label": "Widen it", "action": {"type": "none"}}]})
        card = conversation.append(self.db, "default", "decision", "**integration-work: Second question**", decision={
            "options": [{"id": "y", "label": "Yes", "action": {"type": "none"}},
                        {"id": "n", "label": "No", "action": {"type": "none"}}]})
        conversation.resolve(self.db, card, "n")
        # a Bot's question the Chief answered; its event kept only the end of the Bot's message
        events.record(self.db, "fixer_question", repository="default", branch="lane/L12-x", operator="ada",
                      question=("x" * 1990 + "rtial word\nShould I widen the scope?")[-2000:],
                      answer="No.", needs_owner=False)
        self.db.execute("DELETE FROM qa_ledger")   # as before the ledger existed
        self.assertEqual(qa_ledger.backfill(self.db), 3)
        self.assertEqual(qa_ledger.backfill(self.db), 0, "only into an empty ledger")
        self.db.commit()
        body = TestClient(create_app(self.coordinator.config, self.coordinator)).get(
            "/api/questions", params={"project": "default"}).json()
        bot, second, first = sorted(body["questions"], key=lambda r: -r["id"])
        self.assertEqual(bot["question"], qa_ledger.CUT_MARK + "\n\nShould I widen the scope?")
        self.assertEqual(bot["answered_by"], self.coordinator.config.chief.display_name)
        chief = self.coordinator.config.chief.display_name
        self.assertEqual((first["asked_by"], first["question"], first["state"]),
                         (chief, f"{chief} asks: keep the scope?", "open"))
        self.assertEqual((second["answered_by"], second["choice"], second["branch"]),
                         ("You", "No", "integration-work"))   # the work named at the card's start
        # a long Bot message keeps its end from a whole line; the ledger summary shows its question
        long = "x" * 50 + " half a word\nThe report line.\nMay I widen the scope?\nSTEP done"
        kept = qa_ledger.keep_end(long, 50)
        self.assertEqual(kept, qa_ledger.CUT_MARK + "\n\nThe report line.\nMay I widen the scope?\nSTEP done")
        lid = qa_ledger.ask(self.db, "default", "lane/L12-x", None, "ada", kept)
        self.assertIn(f"#{lid} (", qa_ledger.digest(self.db, "default", entries=5, question_chars=100, answer_chars=100))
        self.assertIn("WAITING for the owner: May I widen the scope?",
                      qa_ledger.digest(self.db, "default", entries=5, question_chars=100, answer_chars=100))
        queue = "Queue these?\nA: lane/L07-roles - Implement\nB: lane/L42-backup - Implement"
        self.assertEqual(qa_ledger.work_of(self.db, queue, {"options": []}), ("2 tasks", None))


class TestReplyOnACard(ConversationCase):
    """Owner, 22 Nov 2026: on a card with options A and B there was no way to ask a follow-up
    question, ask for clarification or give option C."""

    def card(self) -> int:
        entry = conversation.append(self.db, "default", "decision", "Push L12 now or verify first?", decision={
            "options": [{"id": "a", "label": "Push now", "action": {"type": "none"}},
                        {"id": "b", "label": "Verify first", "action": {"type": "none"}}]})
        self.db.commit()
        return entry

    def prompt_of(self, ask) -> str:
        return ask.call_args.args[1]

    def test_a_question_on_the_card_is_answered_with_the_card_in_view_and_the_card_stays_open(self):
        card = self.card()
        with self.model_says("Pushing now means the desktop checks run before the merge.") as ask:
            chief_front.reply_to_card(self.coordinator, card, "What does verify first cost us?", background=False)
        prompt = self.prompt_of(ask)
        self.assertIn("Push L12 now or verify first?", prompt)
        self.assertIn('"label": "Verify first"', prompt)
        self.assertTrue(prompt.rstrip().endswith("What does verify first cost us?"))
        owner, reply = self.entries()[-2:]
        self.assertEqual((owner["kind"], owner["details"]["reply_to"]), ("owner", card))
        self.assertEqual(reply["kind"], "chief")
        self.assertIsNone(conversation.get(self.db, card)["decision"]["resolved"], "still waiting for a choice")
        self.assertFalse(chief_front.pending(self.coordinator, "default"))
        (row,) = qa_ledger.rows(self.db)   # the follow-up is on the question's ledger entry
        self.assertEqual(row["state"], "open")
        self.assertEqual([(t["by"], t["text"]) for t in row["thread"]],
                         [("owner", "What does verify first cost us?"),
                          ("chief", "Pushing now means the desktop checks run before the merge.")])

    def test_another_option_acted_on_closes_the_card_with_a_note(self):
        card = self.card()
        with self.model_says("Doing that.", {"type": "close_card", "card_id": card, "note": "Your option: push to a test branch"}):
            chief_front.reply_to_card(self.coordinator, card, "Option C: push it to a test branch", background=False)
        resolved = conversation.get(self.db, card)["decision"]["resolved"]
        self.assertEqual((resolved["choice"], resolved["note"]), (None, "Your option: push to a test branch"))
        (row,) = qa_ledger.rows(self.db)   # the owner's own words are the answer
        self.assertEqual((row["answered_by"], row["answer"], row["choice"]),
                         ("owner", "Option C: push it to a test branch", None))

    def test_a_typed_choice_runs_the_options_action_like_its_button(self):
        # 6 Dec 2026: the owner typed "drop the file and merge" on X19's card; the Chief could only
        # close the card, said "Done", and the merge stayed paused
        options = [{"id": "undo", "label": "Drop the plan", "action": {"type": "merge_owner_documents_undo", "run_id": 158}},
                   {"id": "allow", "label": "Keep the plan", "action": {"type": "merge_owner_documents_allow", "run_id": 158}}]
        card = conversation.append(self.db, "default", "decision", "Keep the plan file?", decision={"options": options})
        self.db.commit()
        with mock.patch.object(chief_actions.merge_owner, "undo_owner_documents", return_value="A fixer drops it.") as undo, \
                mock.patch.object(chief_actions.merge_owner, "allow_owner_documents") as allow, \
                self.model_says("Dropping it.", {"type": "choose_option", "card_id": card, "option": "undo"}):
            chief_front.reply_to_card(self.coordinator, card, "drop the file and merge", background=False)
        undo.assert_called_once_with(self.coordinator, 158)
        allow.assert_not_called()
        self.assertEqual(conversation.get(self.db, card)["decision"]["resolved"]["choice"], "undo")

    def test_a_typed_answer_on_a_lanes_decision_card_reaches_the_paused_lane(self):
        # 22 Nov 2026: the Chief closed L46's and L47's cards on the owner's typed answers, and both
        # lanes stayed paused for hours: no action carries a typed answer to a loop decision
        options = [{"id": "d1", "label": "Allow a clear error", "action": {
                       "type": "answer_decision", "run_id": 70, "answer": "Allow a clear error", "report": "r.md"}},
                   {"id": "d2", "label": "Keep it working", "action": {
                       "type": "answer_decision", "run_id": 70, "answer": "Keep it working", "report": "r.md"}}]
        card = conversation.append(self.db, "default", "decision", "May L46 reject the logarithm?",
                                   decision={"options": options})
        self.db.commit()
        words = "Rounding differences are accepted; in tests accept an error below 0.0001."
        answered = []
        state = {"value": "PAUSED"}
        with mock.patch.object(chief_front.scenario_runs, "get",
                                        lambda coordinator, run_id: {"state": state["value"], "subject": "lane/L46"}), \
                mock.patch.object(loop_questions, "decision_answer",
                                           lambda coordinator, run_id, answer, **kw: answered.append((run_id, answer, kw))
                                           or {"subject": "lane/L46"}):
            # a follow-up question leaves the card open and the lane waiting
            with self.model_says("It would refuse LN on two sources."):
                chief_front.reply_to_card(self.coordinator, card, "Which sources does it affect?", background=False)
            self.assertEqual(answered, [])
            with self.model_says("Noted.", {"type": "close_card", "card_id": card, "note": "Keep logarithms working"}):
                chief_front.reply_to_card(self.coordinator, card, words, background=False)
        self.assertEqual(answered, [(70, words, {"waive": [], "end": False, "report": "r.md", "by": "owner"})])

    def test_the_chiefs_own_answer_names_its_source_and_is_marked_never_the_owners(self):
        # owner, 22 Dec 2026: the hourly watch had answered 20 questions with the owner's earlier
        # words, recorded as the owner's answers
        def ask(run_id):
            card = conversation.append(self.db, "default", "decision", "Refuse or support it?", decision={"options": [
                {"id": "d1", "label": "Refuse", "action": {"type": "answer_decision", "run_id": run_id, "answer": "Refuse it"}}]})
            self.db.commit()
            return card

        answered = []
        def decide(coordinator, run_id, answer, **kw):
            answered.append((run_id, kw["by"]))
            conversation.answer_run(self.db, run_id, kw["by"], answer)
            return {"subject": "lane/L80"}

        def watch(*actions):
            with self.model_says("Looking.", *actions):
                chief_front.respond(self.coordinator, "default", "a lane has waited an hour", source="watch")

        with mock.patch.object(chief_front.scenario_runs, "get",
                               lambda coordinator, run_id: {"state": "PAUSED", "subject": "lane/L80"}), \
                mock.patch.object(loop_questions, "decision_answer", decide):
            card = ask(80)
            answer = {"type": "answer_fixer_question", "card_id": card, "branch": "lane/L80", "answer": "Refuse it"}
            watch(answer, {"type": "close_card", "card_id": card, "note": "done"})
            self.assertEqual(answered, [], "without a source the question stays with the owner")
            self.assertFalse(conversation.get(self.db, card)["decision"].get("resolved"))
            for n in (1, 2):
                watch({**answer, "by": "owner", "sources": ["constitution 3.2"]})
                self.assertEqual(answered, [(80, "chief")] * n)
                row = qa_ledger.rows(self.db)[0]
                self.assertEqual((row["answered_by"], row["state"]), ("chief", "answered"))
                self.assertIn("Decided from: constitution 3.2", row["answer"])
                self.assertIn("not by you", " ".join(e["text"] for e in self.entries()))
                answer = {**answer, "card_id": ask(80)}
            watch({**answer, "sources": ["constitution 3.2"]})
            self.assertEqual(len(answered), 2, "its answers did not settle the lane: the owner decides")

    def test_a_typed_answer_the_chief_already_passed_on_is_not_sent_twice(self):
        options = [{"id": "d1", "label": "Go on", "action": {"type": "answer_decision", "run_id": 71, "answer": "Go on"}}]
        card = conversation.append(self.db, "default", "decision", "Go on with L47?", decision={"options": options})
        self.db.commit()
        answered = []
        with mock.patch.object(chief_front.scenario_runs, "get",
                                        lambda coordinator, run_id: {"state": "QUEUED", "subject": "lane/L47"}), \
                mock.patch.object(loop_questions, "decision_answer",
                                           lambda *a, **kw: answered.append(a) or {"subject": "lane/L47"}):
            with self.model_says("Done.", {"type": "close_card", "card_id": card, "note": "Go on"}):
                chief_front.reply_to_card(self.coordinator, card, "Go on, new reports only", background=False)
        self.assertEqual(answered, [], "the lane was no longer waiting")

    def test_a_newer_question_asked_in_reply_replaces_the_card(self):
        card = self.card()
        ask = {"type": "ask_owner", "question": "Push to which branch?",
               "options": [{"label": "lane/L12-test", "say": "Push to lane/L12-test"},
                           {"label": "lane/L12-alt", "say": "Push to lane/L12-alt"}]}
        with self.model_says("One more thing.", ask):
            chief_front.reply_to_card(self.coordinator, card, "Push it somewhere else", background=False)
        newer = self.entries()[-1]
        self.assertEqual(newer["kind"], "decision")
        self.assertEqual(conversation.get(self.db, card)["decision"]["resolved"]["superseded_by"], newer["id"])
        latest, first = qa_ledger.rows(self.db)
        self.assertEqual((first["state"], latest["state"], latest["entry_id"]), ("replaced", "open", newer["id"]))
        self.assertIn(f"question #{latest['id']}", first["answer"])

    def test_an_answered_card_takes_no_reply(self):
        card = self.card()
        chief_front.decide(self.coordinator, card, "a")
        with self.assertRaises(ValueError):
            chief_front.reply_to_card(self.coordinator, card, "wait", background=False)


class TestRoutes(ConversationCase):
    def setUp(self):
        super().setUp()
        app = create_app(self.coordinator.config, self.coordinator)
        app.state.chief_in_background = False
        self.client = TestClient(app)

    def test_post_then_poll_and_switch_a_routine(self):
        with self.model_says("Hello."):
            posted = self.client.post("/api/conversation", json={"message": "hi", "project": "default"})
        self.assertEqual(posted.status_code, 200)
        listed = self.client.get("/api/conversation", params={"project": "default"}).json()
        self.assertEqual([e["kind"] for e in listed["entries"]], ["owner", "chief"])
        self.assertFalse(listed["pending"])
        switched = self.client.put("/api/routines/loop", json={"on": True}).json()
        self.assertEqual(next(r for r in switched["routines"] if r["id"] == "loop")["state"], "Active")
        self.assertEqual(self.client.put("/api/routines/nope", json={"on": True}).status_code, 400)

    def test_archive_restore_and_show_archived(self):
        conversation.append(self.db, "default", "owner", "an old request")
        self.db.commit()
        self.assertEqual(self.client.post("/api/conversation/archive", json={"project": "default", "before": "soon"}).status_code, 400)
        done = self.client.post("/api/conversation/archive", json={"project": "default", "before": "2999-01-01"}).json()
        self.assertEqual(done["archived"], 1)
        listed = self.client.get("/api/conversation", params={"project": "default"}).json()
        self.assertEqual((listed["entries"], listed["archived_upto"]), ([], done["archived_upto"]))
        shown = self.client.get("/api/conversation", params={"project": "default", "archived": "true"}).json()
        self.assertEqual([e["text"] for e in shown["entries"]], ["an old request"])
        self.assertEqual(self.client.post("/api/conversation/restore", json={"project": "default"}).json(), {"restored": 1})
        self.assertEqual(len(self.client.get("/api/conversation", params={"project": "default"}).json()["entries"]), 1)

    def test_a_decision_answered_elsewhere_comes_back_answered(self):
        card = conversation.append(self.db, "default", "decision", "Switch on?", decision={"options": [
            {"id": "yes", "label": "Switch on", "action": {"type": "switch_routine", "routine": "loop", "on": True}},
            {"id": "no", "label": "Not now", "action": {"type": "none"}}]})
        self.db.commit()
        newest = self.entries()[-1]["id"]
        poll = lambda: self.client.get("/api/conversation", params={
            "project": "default", "after": newest, "open": str(card)}).json()
        self.assertEqual(poll()["answered"], [])
        self.client.post(f"/api/conversation/decisions/{card}", json={"choice": "yes"})   # another browser
        answered = poll()["answered"]
        self.assertEqual([e["id"] for e in answered], [card])
        self.assertEqual(answered[0]["decision"]["resolved"]["choice"], "yes")


class TestChiefProfile(ConversationCase):
    def test_the_profile_shapes_the_page_and_the_voice(self):
        text = self.coordinator.config.source.read_text()
        self.coordinator.config.source.write_text(
            text + '\n[chief]\ndisplay_name = "Cleo"\npersonality = "Brief and direct"\n')
        coordinator = Coordinator(load_config(self.coordinator.config.source))
        self.addCleanup(coordinator.close)
        client = TestClient(create_app(coordinator.config, coordinator))
        self.assertEqual(client.get("/api/chief").json()["name"], "Cleo")
        prompt = chief_front._prompt(coordinator, "default", "hi")
        self.assertIn("Cleo", prompt)
        self.assertIn("Brief and direct", prompt)

    def test_the_profile_says_where_the_chief_runs_and_with_what(self):
        chief = TestClient(create_app(self.coordinator.config, self.coordinator)).get("/api/chief").json()
        config = self.coordinator.config
        self.assertTrue(chief["machine"])
        self.assertEqual(chief["harness"], config.planner.agent)
        self.assertEqual({t["label"] for t in chief["tools"]},
                         {t.label for t in config.tools.values() if t.enabled})

    def test_the_chief_of_staff_keeps_its_role_and_stays_on(self):
        source = self.coordinator.config.source
        text = source.read_text()
        source.write_text(text + '\n[chief]\nrole = "Head of Delivery"\n')
        with self.assertRaises(ConfigError) as refused:
            load_config(source)
        self.assertIn("role is fixed", str(refused.exception))
        source.write_text(text + '\n[tools.cos]\nlabel = "Chief"\ndescription = "Assesses"\n'
                          'adapter = "chief_of_staff"\nenabled = false\n')
        with self.assertRaises(ConfigError) as refused:
            load_config(source)
        self.assertIn("always on", str(refused.exception))

    def test_no_bot_may_take_the_chief_of_staffs_id(self):
        text = self.coordinator.config.source.read_text()
        self.coordinator.config.source.write_text(text.replace("[operators.ada]", "[operators.chief]", 1))
        with self.assertRaises(Exception) as refused:
            load_config(self.coordinator.config.source)
        self.assertIn("reserved", str(refused.exception))


class TestBotModels(ConversationCase):
    def with_model_args(self):
        source = self.coordinator.config.source
        source.write_text(source.read_text().replace(
            '[agents.fakeagent]\n',
            '[agents.fakeagent]\nmodel_args = ["-m", "{model}"]\neffort_args = ["-e", "{effort}"]\n', 1))
        self.coordinator.config = load_config(source)

    def test_a_bots_model_is_inserted_only_when_set(self):
        from tessallite_bot.agents import args_with_model
        self.with_model_args()
        agent = self.coordinator.config.agents["fakeagent"]
        self.assertEqual(args_with_model(agent, "code"), [])
        self.assertEqual(args_with_model(agent, "code", "m1", "max"), ["-m", "m1", "-e", "max"])

    def test_the_chief_changes_a_bots_model_after_the_owner_agrees(self):
        self.with_model_args()
        action = {"type": "set_bot_model", "bot": "Ada", "model": "small-model", "effort": "max"}
        with self.model_says("I can switch Ada.", action):
            chief_front.submit(self.coordinator, "default", "put Ada on small-model", background=False)
        card = self.entries()[-1]
        self.assertEqual(card["kind"], "decision")
        config = self.coordinator.config
        self.assertEqual(config.model_for(config.operators["ada"], "fakeagent"), ("", ""))   # nothing before the button
        chief_front.decide(self.coordinator, card["id"], "yes")
        config = self.coordinator.config
        self.assertEqual(config.model_for(config.operators["ada"], "fakeagent"), ("small-model", "max"))
        self.assertIn("[operators.ada.harness_models.fakeagent]", config.source.read_text())

    def test_the_model_goes_on_the_harness_the_owner_named(self):
        self.with_model_args()
        action = {"type": "set_bot_model", "bot": "Ada", "harness": "Claude", "model": "opus"}
        with self.model_says("Ready for your confirmation.", action):
            chief_front.submit(self.coordinator, "default", "put Ada on Claude with opus", background=False)
        self.assertIn("cannot use Claude", self.entries()[-1]["text"])   # never put on another harness
        action = {**action, "harness": "FakeAgent"}
        with self.model_says("Ready for your confirmation.", action):
            chief_front.submit(self.coordinator, "default", "put Ada on fakeagent with opus", background=False)
        card = self.entries()[-1]
        self.assertIn("fakeagent with opus", card["text"])
        chief_front.decide(self.coordinator, card["id"], "yes")
        config = self.coordinator.config
        bot = config.operators["ada"]
        self.assertEqual((bot.preferred_harness, config.model_for(bot, "fakeagent")[0]), ("fakeagent", "opus"))

    def test_a_harness_without_model_args_cannot_be_given_a_model(self):
        with self.model_says("Switching.", {"type": "set_bot_model", "bot": "Ada", "model": "x"}):
            chief_front.submit(self.coordinator, "default", "put Ada on x", background=False)
        self.assertEqual(self.entries()[-1]["kind"], "chief")
        self.assertIn("does not take a model", self.entries()[-1]["text"])


class TestPortSettings(ConversationCase):
    def test_a_windows_wsl_machine_receives_commands_encoded_for_wsl_bash(self):
        import base64, dataclasses
        machine = dataclasses.replace(self.coordinator.config.machines["localtest"], local=False,
                                      ssh="alex", ssh_user="mothm", remote_shell="windows-wsl")
        argv = self.coordinator._ssh_argv(machine, "mkdir -p '/a b' && cat > '/a b/x'")
        self.assertEqual(argv[-2], "mothm@alex")
        encoded = argv[-1].split("echo ", 1)[1].split(" |", 1)[0]
        self.assertTrue(argv[-1].startswith('bash -lc "source <(echo '))
        self.assertEqual(base64.b64decode(encoded).decode(), "mkdir -p '/a b' && cat > '/a b/x'")
        posix = dataclasses.replace(machine, remote_shell="posix")
        self.assertEqual(self.coordinator._ssh_argv(posix, "ls")[-1], "ls")

    def test_a_review_tool_may_name_its_harness_which_must_exist(self):
        source = self.coordinator.config.source
        text = source.read_text().replace('adapter = "gpt_bridge"\n', 'adapter = "gpt_bridge"\nagent = "nope"\n', 1)
        source.write_text(text)
        with self.assertRaises(Exception) as refused:
            load_config(source)
        self.assertIn("unconfigured harness", str(refused.exception))
        source.write_text(text.replace('agent = "nope"', 'agent = "fakeagent"', 1))
        self.assertEqual(load_config(source).tools["review"].agent, "fakeagent")


class TestProjectIsolation(ConversationCase):
    def test_a_project_team_is_only_bots_that_can_work_on_it(self):
        from tessallite_bot import operations
        source = self.coordinator.config.source
        source.write_text(source.read_text() + (
            '\n[machines.farhost]\nenabled = true\nssh = "farhost"\nagents = ["fakeagent"]\n'
            '\n[operators.cy]\ndisplay_name = "Cy"\nmachine = "farhost"\n'))
        self.coordinator.config = load_config(source)
        team = {b["id"] for b in operations.summary(self.coordinator, "default")["bots"]}
        self.assertEqual(team, {"ada", "bo"})                       # Cy's machine has no checkout
        everyone = {b["id"] for b in operations.summary(self.coordinator, None)["bots"] if b["configured"]}
        self.assertEqual(everyone, {"ada", "bo", "cy"})
        facts = chief_front._facts(self.coordinator, "default")
        self.assertNotIn("Cy", [b["bot"] for b in facts["bot_models"]])

    def test_a_bot_busy_in_another_project_shows_no_details_here(self):
        from tessallite_bot import operations
        with mock.patch.object(operations, "_busy_elsewhere", return_value={"ada"}):
            ada = next(b for b in operations.summary(self.coordinator, "default")["bots"] if b["id"] == "ada")
        self.assertEqual((ada["status"], ada["activity"]), ("Elsewhere", "Working on another project"))


class TestFinishedWork(ConversationCase):
    def finished_job(self, job_id, result, operator="fakeagent-bot", finished="2026-10-27T00:57:00+00:00"):
        folder = self.tmp / job_id.replace(":", "_")
        folder.mkdir()
        (folder / "result.json").write_text(json.dumps(result), encoding="utf-8")
        self.db.execute("INSERT INTO jobs (id, plan_id, machine, agent, mode, depends_on_json, state, result_path, "
                        "repository, operator, purpose) VALUES (?, 'P-1', 'localtest', 'fakeagent', 'code', '[]', "
                        "'DONE', ?, 'default', ?, 'fix the review findings')",
                        (job_id, str(folder / "result.json"), operator))
        self.db.execute("INSERT INTO events (utc, kind, job_id, detail_json) VALUES (?, 'job_finished', ?, '{}')",
                        (finished, job_id))
        self.db.commit()

    def test_the_chief_reads_each_finished_job_report_and_what_it_pushed(self):
        self.finished_job("P-1:J1", {
            "agent_message": "Fixed all 10 findings; 357 tests passed.",
            "policy": {"branches_before": {"enhancement": "3f7854e0" + "0" * 32, "main": "76cd18bb" + "0" * 32},
                       "branches_after": {"enhancement": "e1a31aef" + "0" * 32, "main": "76cd18bb" + "0" * 32}}})
        prompt = chief_front._prompt(self.coordinator, "default", "how did the fix go?")
        work = prompt.split("FINISHED WORK", 1)[1]
        self.assertIn("357 tests passed", work)
        self.assertIn('"pushed": [{"branch": "enhancement", "commit": "e1a31aef0000"}]', work)

    def test_finished_work_is_newest_first_limited_and_of_the_selected_project(self):
        from tessallite_bot.web.chief_chat import finished_work
        self.finished_job("P-1:J1", {"agent_message": "older"}, finished="2026-10-26T10:00:00+00:00")
        self.finished_job("P-1:J2", {"agent_message": "newer"}, finished="2026-10-27T10:00:00+00:00")
        self.assertEqual([w["report"] for w in finished_work(self.coordinator, "default", 1, 100)], ["newer"])
        self.assertEqual(finished_work(self.coordinator, "another-project", 8, 100), [])

    def test_a_finished_review_points_to_its_saved_findings(self):
        from tessallite_bot.web.chief_chat import finished_work
        self.finished_job("P-1:J1", {"agent_message": "Found 2 issues", "output_artifact": "review.md"}, operator=None)
        saved = self.coordinator.plan_dir("P-1") / "reviews" / "J1" / "review.md"
        saved.parent.mkdir(parents=True)
        saved.write_text("- [HIGH] F1: a.py:1 - one\n- [LOW] F2: b.py:2 - two\n", encoding="utf-8")
        work = finished_work(self.coordinator, "default", 8, 100)[0]
        self.assertEqual(work["findings_file"], str(saved))
        self.assertEqual((work["findings"]["HIGH"], work["findings"]["LOW"]), (1, 1))

    def test_a_job_without_a_bot_is_named_by_its_harness(self):
        from tessallite_bot.web.chief_chat import finished_work
        self.finished_job("P-1:J1", {"agent_message": "10 findings"}, operator=None)
        self.assertEqual(finished_work(self.coordinator, "default", 8, 100)[0]["bot"], "fakeagent")


class TestWslLaunchFailure(ConversationCase):
    def test_a_wsl_launch_failure_is_sent_again_and_windows_errors_are_readable(self):
        import dataclasses, subprocess
        from unittest import mock
        from tessallite_bot.coordinator import WSL_LAUNCH_FAILURE
        machine = dataclasses.replace(self.coordinator.config.machines["localtest"], local=False,
                                      ssh="alex", ssh_user="mothm", remote_shell="windows-wsl")
        failed = subprocess.CompletedProcess([], 1, (WSL_LAUNCH_FAILURE + ".\r\n").encode("utf-16-le"), b"")
        done = subprocess.CompletedProcess([], 0, b"ok\n", b"")
        with mock.patch("subprocess.run", side_effect=[failed, done]) as run:
            self.assertEqual(self.coordinator._run_remote(machine, "true", b"payload"), (0, "ok\n", ""))
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args.kwargs["input"], b"payload")   # sent again unchanged
        retries = self.coordinator.config.dispatch.wsl_launch_retries
        with mock.patch("subprocess.run", return_value=failed) as run:
            code, _, err = self.coordinator._run_remote(machine, "true")
        self.assertEqual((code, run.call_count), (1, retries + 1))
        self.assertIn(WSL_LAUNCH_FAILURE, err)   # readable, on stderr, not empty
        other = subprocess.CompletedProcess([], 1, b"", b"No such file")
        with mock.patch("subprocess.run", return_value=other) as run:
            self.coordinator._run_remote(machine, "false")
        self.assertEqual(run.call_count, 1)   # any other failure is not repeated


class TestKeepAwake(ConversationCase):
    def test_a_wsl_machine_with_work_is_held_awake_and_released_after(self):
        import dataclasses
        from unittest import mock
        config = self.coordinator.config
        alex = dataclasses.replace(config.machines["localtest"], name="alex", local=False, ssh="alex",
                                   remote_shell="windows-wsl", keep_awake=True)
        config = dataclasses.replace(config, machines={**config.machines, "alex": alex})
        sessions = []
        def popen(argv, **kw):
            session = mock.Mock(argv=argv)
            session.poll.return_value = None   # running
            sessions.append(session)
            return session
        with mock.patch("subprocess.Popen", side_effect=popen):
            self.coordinator.awake.update(config, {"alex", "localtest"})
            self.coordinator.awake.update(config, {"alex"})       # still working: the same session
            self.assertEqual(len(sessions), 1)                    # localtest is local: none for it
            self.assertEqual(self.coordinator.awake.awake(), ["alex"])
            sessions[0].poll.return_value = 1                     # the session dropped
            self.coordinator.awake.update(config, {"alex"})
            self.assertEqual(len(sessions), 2)                    # reopened
            self.coordinator.awake.update(config, set())          # no work left
            sessions[1].terminate.assert_called_once()
            self.assertEqual(self.coordinator.awake.awake(), [])



class TestChiefReadsTheProject(unittest.TestCase):
    """Owner 29 Oct: the Chief investigates and answers; it reads the project read-only."""

    def test_the_chief_works_in_the_projects_checkout_and_its_prompt_says_to_answer(self):
        import tempfile
        from types import SimpleNamespace
        from tessallite_bot import harness_limits, loop_git
        from tessallite_bot.agents import AgentRun
        from tessallite_bot.web import chief_chat
        seen = {}
        with tempfile.TemporaryDirectory() as checkout, tempfile.TemporaryDirectory() as work:
            # no routine with an integration branch: the Chief reads the checkout itself
            config = SimpleNamespace(paths=SimpleNamespace(local_work_dir=Path(work)), scenarios={})
            coordinator = SimpleNamespace(config=config)

            def run_chief(cfg, context_for, cwd):
                agent = SimpleNamespace(sandbox_by_mode={"read": "read-only"})
                context = context_for(agent)
                seen.update(cwd=cwd, repo=context.repo, mode=context.mode)
                return agent, AgentRun([], 0, "", "", '{"reply": "ok", "actions": []}', False)
            with mock.patch.object(harness_limits, "run_chief", run_chief), \
                    mock.patch.object(loop_git, "local_checkout", lambda cfg, project: checkout):
                self.assertTrue(chief_chat.ask_model(coordinator, "question", "tessallite"))
            self.assertEqual((seen["cwd"], seen["repo"], seen["mode"]), (checkout, checkout, "read"))
        rules = chief_front._prompts()["respond"]["system"]
        self.assertIn("investigate it and answer it in this reply", rules)
        self.assertIn("Never ask a Bot, plan or tool", rules)


if __name__ == "__main__":
    unittest.main()
