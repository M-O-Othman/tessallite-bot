"""The chat page: read-only answers never start work; actions need a button."""

from __future__ import annotations

import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from starlette.testclient import TestClient

from tessallite_bot.coordinator import Coordinator
from tessallite_bot.tests.test_web import build_test_config, write_executable
from tessallite_bot.web.app import create_app

READ_ONLY_QUESTIONS = [
    "status",
    "what's running on localtest?",
    "what is localtest doing?",
    "which groups converged?",
    "show the plan",
    "list plans",
    "list failed plans",
    "machines",
    "agents",
    "saved plans",
    "schedules",
    "help",
    "examples",
    "settings",
    "help me write a plan",
    "probe all machines",
]


class ChatCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="tessallite-bot-chat-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.config = build_test_config(self.tmp)
        # the planner leaves a mark every time it is called
        self.marker = self.tmp / "planner-calls"
        planner = Path(self.config.agents["fakeplanner"].command)
        body = planner.read_text(encoding="utf-8")
        write_executable(
            planner,
            body.replace("import sys\n", f"import sys\nopen({str(self.marker)!r}, 'a').write('x')\n", 1),
        )
        self.coordinator = Coordinator(self.config)
        self.addCleanup(self.coordinator.close)
        self.client = TestClient(create_app(self.config, self.coordinator))

    def say(self, message: str) -> dict:
        resp = self.client.post("/api/chat", json={"message": message})
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()

    def planner_calls(self) -> int:
        return len(self.marker.read_text()) if self.marker.is_file() else 0

    def counts(self) -> tuple[int, int]:
        db = self.coordinator.db
        return (
            db.execute("SELECT COUNT(*) AS n FROM plans").fetchone()["n"],
            db.execute("SELECT COUNT(*) AS n FROM jobs").fetchone()["n"],
        )

    def dispatch_one_plan(self) -> str:
        reply = self.say("read issues on localtest")
        preview = reply["cards"][0]["preview"]
        out = self.client.post(
            "/api/chat/dispatch", json={"plan_text": "read issues on localtest", "preview_id": preview["preview_id"]}
        ).json()
        return out["cards"][0]["plan"]["id"]


class TestReadOnlyAnswers(ChatCase):
    def test_questions_are_answered_without_starting_work_or_calling_the_planner(self):
        plan_id = self.dispatch_one_plan()
        before_counts, before_calls = self.counts(), self.planner_calls()
        questions = READ_ONLY_QUESTIONS + [f"show plan {plan_id}", f"logs {plan_id}", f"show job {plan_id}:J1"]
        for question in questions:
            reply = self.say(question)
            self.assertTrue(reply["read_only"], question)
            self.assertNotEqual(reply["intent"], "instruction", question)
        self.assertEqual(self.counts(), before_counts, "a question created a plan or a job")
        self.assertEqual(self.planner_calls(), before_calls, "a question called the planner")

    def test_machine_question_reports_what_runs_there(self):
        plan_id = self.dispatch_one_plan()
        self.coordinator.db.execute("UPDATE jobs SET state = 'RUNNING' WHERE plan_id = ?", (plan_id,))
        self.coordinator.db.commit()
        reply = self.say("what's running on localtest?")
        self.assertEqual(reply["intent"], "machine_status")
        self.assertIn("1 job(s) running on localtest", reply["text"])
        self.assertEqual(reply["cards"][0]["jobs"][0]["id"], f"{plan_id}:J1")
        unknown = self.say("what's running on nowhere?")
        self.assertIn("not configured", unknown["text"])

    def test_plan_card_shows_where_each_job_runs(self):
        plan_id = self.dispatch_one_plan()
        card = self.say(f"show plan {plan_id}")["cards"][0]
        self.assertEqual(card["type"], "plan")
        self.assertEqual(card["plan"]["jobs"][0]["machine"], "localtest")



class TestHumanNarration(ChatCase):
    def test_plan_names_are_real_work_descriptions_not_database_ids(self):
        plan_id = self.dispatch_one_plan()
        response = self.say(f"show plan {plan_id}")
        self.assertIn("read issues on localtest", response["text"])
        self.assertNotIn(plan_id, response["text"])
        plan = response["cards"][0]["plan"]
        self.assertEqual(plan["id"], plan_id, "technical references remain available")
        self.assertEqual(plan["title"], "read issues on localtest")
        self.assertTrue(
            "waiting to start" in plan["update"] or "working on" in plan["update"],
            "must describe actual queued or running work, never a manufactured fixed stage",
        )

    def test_list_work_sends_titles_and_real_updates(self):
        plan_id = self.dispatch_one_plan()
        response = self.say("list plans")
        self.assertEqual(response["cards"][0]["type"], "plans")
        listing = response["cards"][0]["plans"]
        self.assertEqual(listing[0]["id"], plan_id)
        self.assertEqual(listing[0]["title"], "read issues on localtest")
        self.assertTrue(listing[0]["update"])
        self.assertNotIn(plan_id, response["text"])

    def test_natural_progress_questions_are_read_only(self):
        self.dispatch_one_plan()
        count_before, planner_before = self.counts(), self.planner_calls()
        for question in ("give me an update", "any progress?", "what happened today?",
                         "what needs my attention?", "what is next?", "what's happening?",
                         "how are we doing?", "tell me what's happening", "how is the team doing?"):
            answer = self.say(question)
            self.assertTrue(answer["read_only"], question)
            self.assertEqual(answer["intent"], "overview", question)
        self.assertEqual(self.counts(), count_before)
        self.assertEqual(self.planner_calls(), planner_before)



class TestChiefConversation(ChatCase):
    def test_unfamiliar_question_is_read_only_even_with_a_planner(self):
        plan_id = self.dispatch_one_plan()
        before = self.counts()
        response = self.say("Why is the latest review queue waiting?")
        self.assertEqual(response["intent"], "ask_chief")
        self.assertTrue(response["read_only"])
        self.assertEqual(self.counts(), before, "questions must not create a plan")
        self.assertNotIn(plan_id, response["text"])
        self.assertNotIn('"jobs"', response["text"], "planner JSON is not a chat answer")

    def test_a_genuine_chief_answer_is_displayed_as_narration(self):
        planner = Path(self.config.agents["fakeplanner"].command)
        write_executable(planner,
                         '#!/usr/bin/env python3\n'
                         'print("I can see the current queue, but no review result is recorded yet.")\n')
        response = self.say("What did the review tool discover in the last pass?")
        self.assertEqual(response["intent"], "ask_chief")
        self.assertTrue(response["read_only"])
        self.assertIn("no review result", response["text"])
        self.assertEqual(self.counts(), (0, 0))
        folder = self.config.paths.local_work_dir / "chief-questions"
        self.assertFalse(list(folder.glob("q-*")), "read-only prompts are not retained")

    def test_action_requests_still_go_through_plan_preview(self):
        from tessallite_bot.web.chief_chat import looks_like_question
        from tessallite_bot.web.chat import classify
        self.assertFalse(looks_like_question("Can you fix the failing tests?"))
        self.assertEqual(classify(self.coordinator, "Can you fix the failing tests?")[0],
                         "instruction")
        self.assertEqual(classify(self.coordinator, "Implement the new dashboard")[0],
                         "instruction")



class TestActions(ChatCase):
    def test_an_instruction_is_previewed_then_dispatched_with_one_planner_call(self):
        reply = self.say("read issues on localtest")
        self.assertEqual(reply["intent"], "instruction")
        self.assertEqual(reply["cards"][0]["type"], "preview")
        self.assertEqual(self.counts(), (0, 0), "a preview must not record anything")
        self.assertEqual(self.planner_calls(), 1)
        preview_id = reply["cards"][0]["preview"]["preview_id"]
        out = self.client.post(
            "/api/chat/dispatch", json={"plan_text": "read issues on localtest", "preview_id": preview_id}
        ).json()
        self.assertEqual(self.planner_calls(), 1, "dispatch reused the preview")
        self.assertEqual(self.counts()[0], 1)
        self.assertEqual(out["cards"][0]["type"], "plan")

    def test_typed_stop_asks_for_confirmation_and_the_button_stops(self):
        plan_id = self.dispatch_one_plan()
        self.coordinator.db.execute("UPDATE jobs SET state = 'QUEUED' WHERE plan_id = ?", (plan_id,))
        self.coordinator.db.execute("UPDATE plans SET state = 'RUNNING' WHERE id = ?", (plan_id,))
        self.coordinator.db.commit()
        reply = self.say(f"stop {plan_id}")
        self.assertEqual(reply["cards"][0]["type"], "confirm")
        self.assertEqual(self.coordinator.plan(plan_id).state, "RUNNING", "typing must not stop by itself")
        out = self.client.post("/api/chat/action", json={"action": "stop", "plan_id": plan_id}).json()
        self.assertIn("Stopped", out["text"])
        self.assertEqual(self.coordinator.plan(plan_id).state, "STOPPED")

    def test_approve_button_releases_a_waiting_job(self):
        plan_id = self.dispatch_one_plan()
        self.coordinator.db.execute(
            "UPDATE jobs SET state = 'QUEUED', approval = 'required' WHERE plan_id = ?", (plan_id,)
        )
        self.coordinator.db.commit()
        confirm = self.say(f"approve {plan_id}:J1")
        self.assertEqual(confirm["cards"][0]["type"], "confirm")
        self.client.post("/api/chat/action", json={"action": "approve", "plan_id": plan_id, "job_id": "J1"})
        self.assertEqual(self.coordinator.plan(plan_id).jobs[0].approval, "granted")

    def test_overview_reports_waiting_approvals(self):
        plan_id = self.dispatch_one_plan()
        self.coordinator.db.execute("UPDATE jobs SET state = 'QUEUED', approval = 'required' WHERE plan_id = ?", (plan_id,))
        self.coordinator.db.commit()
        reply = self.say("status")
        self.assertEqual(reply["cards"][0]["awaiting_approval"], 1)


class TestRunningPlansRefresh(ChatCase):
    def test_plan_card_endpoint_reflects_progress(self):
        plan_id = self.dispatch_one_plan()
        deadline = time.time() + 20
        state = ""
        while time.time() < deadline:
            self.coordinator.tick()
            state = self.client.get(f"/api/chat/plan/{plan_id}").json()["plan"]["state"]
            if state != "RUNNING":
                break
            time.sleep(0.2)
        self.assertEqual(state, "DONE")
        json.dumps(self.client.get(f"/api/chat/plan/{plan_id}").json())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
