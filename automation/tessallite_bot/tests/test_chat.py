"""Status answers never start work; plan cards act only through their buttons."""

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
from tessallite_bot.web import chat
from tessallite_bot.web.app import create_app
from tessallite_bot.web.routes_plans import run_preview

STATUS_QUESTIONS = [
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
]
# What the old chat acted on, or sent to the planner, is now answered from the records.
FORMER_ACTIONS = [
    "read issues on localtest",
    "Can you fix the failing tests?",
    "Why is the latest review queue waiting?",
    "run the scheduler now",
    "probe all machines",
    "help me write a plan",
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
        return chat.answer(self.coordinator, message)

    def planner_calls(self) -> int:
        return len(self.marker.read_text()) if self.marker.is_file() else 0

    def counts(self) -> tuple[int, int]:
        db = self.coordinator.db
        return (
            db.execute("SELECT COUNT(*) AS n FROM plans").fetchone()["n"],
            db.execute("SELECT COUNT(*) AS n FROM jobs").fetchone()["n"],
        )

    def dispatch_one_plan(self) -> str:
        # what the conversation's preview card does when the owner selects Start work
        preview = run_preview(self.coordinator, "read issues on localtest")
        out = self.client.post(
            "/api/chat/dispatch", json={"plan_text": "read issues on localtest", "preview_id": preview["preview_id"]}
        ).json()
        return out["cards"][0]["plan"]["id"]


class TestStatusAnswers(ChatCase):
    def test_no_message_starts_work_or_calls_the_planner(self):
        plan_id = self.dispatch_one_plan()
        self.coordinator.db.execute("UPDATE plans SET state = 'RUNNING' WHERE id = ?", (plan_id,))
        self.coordinator.db.commit()
        before_counts, before_calls = self.counts(), self.planner_calls()
        typed_actions = [f"stop {plan_id}", f"approve {plan_id}:J1", f"amend {plan_id}: also test"]
        for message in STATUS_QUESTIONS + FORMER_ACTIONS + typed_actions + [f"show plan {plan_id}"]:
            reply = self.say(message)
            self.assertIn(reply["intent"], chat.HANDLERS, message)
            self.assertFalse(any(c["type"] in {"confirm", "preview"} for c in reply["cards"]), message)
        self.assertEqual(self.counts(), before_counts, "a message created a plan or a job")
        self.assertEqual(self.planner_calls(), before_calls, "a message called the planner")
        self.assertEqual(self.coordinator.plan(plan_id).state, "RUNNING", "typing never stops work")

    def test_machine_question_reports_what_runs_there(self):
        plan_id = self.dispatch_one_plan()
        self.coordinator.db.execute("UPDATE jobs SET state = 'RUNNING' WHERE plan_id = ?", (plan_id,))
        self.coordinator.db.commit()
        reply = self.say("what's running on localtest?")
        self.assertEqual(reply["intent"], "machine_status")
        self.assertIn("1 job(s) running on localtest", reply["text"])
        unknown = self.say("what's running on nowhere?")
        self.assertIn("not configured", unknown["text"])

    def test_plan_answers_use_real_work_descriptions_not_database_ids(self):
        plan_id = self.dispatch_one_plan()
        response = self.say(f"show plan {plan_id}")
        self.assertIn("read issues on localtest", response["text"])
        self.assertNotIn(plan_id, response["text"])
        listing = self.say("list plans")
        self.assertNotIn(plan_id, listing["text"])
        self.assertEqual(listing["cards"][0]["plans"][0]["title"], "read issues on localtest")
        self.assertTrue(listing["cards"][0]["plans"][0]["update"])

    def test_progress_questions_and_unknown_messages_get_the_overview(self):
        plan_id = self.dispatch_one_plan()
        self.coordinator.db.execute(
            "UPDATE jobs SET state = 'QUEUED', approval = 'required' WHERE plan_id = ?", (plan_id,))
        self.coordinator.db.commit()
        for question in ("give me an update", "any progress?", "what needs my attention?",
                         "how is the team doing?", "Why is the latest review queue waiting?"):
            answer = self.say(question)
            self.assertEqual(answer["intent"], "overview", question)
            self.assertIn("1 task needs your approval", answer["text"], question)


class TestPlanCards(ChatCase):
    def test_a_preview_is_dispatched_with_one_planner_call(self):
        preview = run_preview(self.coordinator, "read issues on localtest")
        self.assertEqual(self.counts(), (0, 0), "a preview must not record anything")
        self.assertEqual(self.planner_calls(), 1)
        out = self.client.post(
            "/api/chat/dispatch", json={"plan_text": "read issues on localtest", "preview_id": preview["preview_id"]}
        ).json()
        self.assertEqual(self.planner_calls(), 1, "dispatch reused the preview")
        self.assertEqual(self.counts()[0], 1)
        self.assertEqual(out["cards"][0]["type"], "plan")
        self.assertEqual(out["cards"][0]["plan"]["jobs"][0]["machine"], "localtest")

    def test_the_stop_button_stops(self):
        plan_id = self.dispatch_one_plan()
        self.coordinator.db.execute("UPDATE jobs SET state = 'QUEUED' WHERE plan_id = ?", (plan_id,))
        self.coordinator.db.execute("UPDATE plans SET state = 'RUNNING' WHERE id = ?", (plan_id,))
        self.coordinator.db.commit()
        out = self.client.post("/api/chat/action", json={"action": "stop", "plan_id": plan_id}).json()
        self.assertIn("Stopped", out["text"])
        self.assertEqual(self.coordinator.plan(plan_id).state, "STOPPED")

    def test_the_approve_button_releases_a_waiting_job(self):
        plan_id = self.dispatch_one_plan()
        self.coordinator.db.execute(
            "UPDATE jobs SET state = 'QUEUED', approval = 'required' WHERE plan_id = ?", (plan_id,)
        )
        self.coordinator.db.commit()
        self.client.post("/api/chat/action", json={"action": "approve", "plan_id": plan_id, "job_id": "J1"})
        self.assertEqual(self.coordinator.plan(plan_id).jobs[0].approval, "granted")

    def test_only_card_actions_are_accepted(self):
        plan_id = self.dispatch_one_plan()
        for action in ("run_saved", "reset_saved", "enroll", "tick"):
            resp = self.client.post("/api/chat/action", json={"action": action, "plan_id": plan_id})
            self.assertEqual(resp.status_code, 400, action)
        self.assertIn(self.client.post("/api/chat", json={"message": "status"}).status_code, (404, 405))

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
