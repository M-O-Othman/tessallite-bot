"""Saved plans: authoring validation, schedules, stop conditions, approvals, notifications."""

from __future__ import annotations

import json
import time
import unittest
from datetime import datetime, timedelta, timezone

from tessallite_bot import saved_plans, schedules
from tessallite_bot.config_sections import ScheduleConfig
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.tests import test_orchestrator as base
from tessallite_bot.tests.test_orchestrator import ConfigDrivenTestCase, write_executable

EXTRA = """
[repositories.mirror]
default = true
allowed_remotes = ["https://example.invalid/mirror.git"]
protected_branches = ["main"]

[notifications.log]
kind = "file"
path = "{tmp}/notifications.jsonl"

[plans.loop]
text = "On alpha read the issues and write CONVERGED when there are none."
repository = "mirror"
branch_rule = "none"
machines = ["alpha"]
max_runs = 3
stop_when_output_contains = "CONVERGED"
notify = ["log"]
approve_before = ["none"]

[schedules.loop]
plan = "loop"
every = "1m"
"""

COMPLETE = {
    "name": "nightly",
    "text": "Run the test suite in read mode and report failures.",
    "repository": "mirror",
    "branch_rule": "none",
    "machines": ["any"],
    "stop_on": ["FAILED"],
    "notify": ["log"],
    "approve_before": ["none"],
}


class SavedPlanCase(ConfigDrivenTestCase):
    extra = EXTRA
    def planner_payload(self) -> dict:
        return {"jobs": [{"id": "J1", "machine": "alpha", "agent": "fakeagent", "mode": "read",
                          "branch": None, "depends_on": [], "instructions": "Read the issues."}]}

    def setUp(self) -> None:
        super().setUp()
        text = self.config_path.read_text(encoding="utf-8").replace("local = false", "local = true", 1)
        self.config_path.write_text(text + self.extra.format(tmp=self.tmp), encoding="utf-8")
        base.TestWorkerRepositoryGuards._make_repo(self, "repo-alpha", "https://example.invalid/mirror.git")
        self.coordinator = Coordinator(self.load())
        self.addCleanup(self.coordinator.close)

    def events(self) -> list[dict]:
        path = self.tmp / "notifications.jsonl"
        if not path.is_file():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


class TestAuthoringHelper(SavedPlanCase):
    def test_templates_and_guidance_come_from_the_data_file(self):
        templates = {t["id"]: t for t in saved_plans.templates(self.coordinator.config)}
        self.assertIn("review-fix-merge", templates)
        self.assertIn("nightly-test-sweep", templates)
        self.assertIn("mirror", templates["nightly-test-sweep"]["text"])
        guidance = saved_plans.guidance()
        for field in ("text", "repository", "branch_rule", "machines", "notify", "approve_before"):
            self.assertIn(field, guidance)

    def test_an_empty_plan_lists_everything_that_is_missing(self):
        result = saved_plans.validate_saved_plan(self.coordinator.config, {})
        self.assertFalse(result["ok"])
        fields = {i["field"] for i in result["issues"] if i["level"] == "missing"}
        self.assertEqual(
            fields,
            {"name", "text", "repository", "branch_rule", "machines", "stop_conditions", "notify", "approve_before"},
        )
        repo_message = next(i["message"] for i in result["issues"] if i["field"] == "repository")
        self.assertIn("Configured repositories: mirror", repo_message)

    def test_a_complete_plan_passes(self):
        self.assertTrue(saved_plans.validate_saved_plan(self.coordinator.config, COMPLETE)["ok"])

    def test_ambiguous_and_invalid_fields_are_explained(self):
        cases = [
            ({"text": "Fix the bug, commit and merge it."}, "branch_rule", "ambiguous"),
            ({"branch_rule": "fixed", "branch": "main"}, "branch", "invalid"),
            ({"branch_rule": "dynamic"}, "branch_pattern", "missing"),
            ({"notify": ["pager"]}, "notify", "invalid"),
            ({"notify": ["none", "log"]}, "notify", "ambiguous"),
            ({"machines": ["nowhere"]}, "machines", "invalid"),
            ({"until": "next week"}, "until", "invalid"),
            ({"approve_before": ["none", "merge"]}, "approve_before", "ambiguous"),
        ]
        for change, field, level in cases:
            result = saved_plans.validate_saved_plan(self.coordinator.config, {**COMPLETE, **change})
            self.assertFalse(result["ok"], change)
            self.assertIn((field, level), {(i["field"], i["level"]) for i in result["issues"]}, change)

    def test_a_scheduled_plan_must_say_when_it_stops(self):
        plan = {k: v for k, v in COMPLETE.items() if k != "stop_on"}
        result = saved_plans.validate_saved_plan(self.coordinator.config, plan)
        self.assertIn("stop_conditions", {i["field"] for i in result["issues"]})


class TestSchedules(SavedPlanCase):
    def test_interval_and_daily_timing(self):
        now = datetime(2026, 10, 25, 12, 0, tzinfo=timezone.utc)
        every = ScheduleConfig("s", "p", "30m", None, True, True)
        self.assertTrue(schedules.is_due(every, None, now))
        self.assertFalse(schedules.is_due(every, (now - timedelta(minutes=10)).isoformat(), now))
        self.assertTrue(schedules.is_due(every, (now - timedelta(minutes=31)).isoformat(), now))
        daily = ScheduleConfig("s", "p", None, "11:30", True, True)
        self.assertTrue(schedules.is_due(daily, (now - timedelta(days=1)).isoformat(), now))
        self.assertFalse(schedules.is_due(daily, now.replace(hour=11, minute=45).isoformat(), now))
        self.assertFalse(schedules.is_due(ScheduleConfig("s", "p", None, "13:00", True, True), None, now))

    def test_a_due_schedule_starts_one_run_and_does_not_overlap(self):
        started = schedules.run_due(self.coordinator)
        self.assertEqual(len(started), 1)
        plan = self.coordinator.plan(started[0])
        self.assertEqual(plan.saved_plan, "loop")
        self.assertIn("Saved plan: loop", self.coordinator.plan_workplan_path(plan).read_text(encoding="utf-8"))
        # due again a minute later, but the previous run is still going
        later = datetime.now(timezone.utc) + timedelta(minutes=2)
        self.assertEqual(schedules.run_due(self.coordinator, later), [])

    def test_the_series_converges_on_the_stop_word_and_tells_the_channel(self):
        write_executable(self.tmp / "fake-agent", "#!/usr/bin/env python3\nprint('No issues left. CONVERGED')\n")
        plan_id = schedules.run_due(self.coordinator)[0]
        deadline = time.time() + 120   # a real job; a loaded machine needs longer, a quick one leaves at once
        while time.time() < deadline and self.coordinator.plan(plan_id).state == "RUNNING":
            self.coordinator.tick()
            time.sleep(0.2)
        self.assertEqual(self.coordinator.plan(plan_id).state, "DONE")
        later = datetime.now(timezone.utc) + timedelta(minutes=2)
        self.assertEqual(schedules.run_due(self.coordinator, later), [], "a converged series runs no more")
        state = schedules.series(self.coordinator, "loop")
        self.assertTrue(state["converged"])
        self.assertIn("CONVERGED", state["stopped_reason"])
        kinds = [e["event"] for e in self.events()]
        self.assertIn("started", kinds)
        self.assertIn("finished", kinds)
        self.assertIn("converged", kinds)
        schedules.reset_series(self.coordinator, "loop")
        self.assertEqual(len(schedules.run_due(self.coordinator, later)), 1)

    def test_the_run_limit_stops_the_series(self):
        self.coordinator.db.execute("INSERT INTO series (plan, runs) VALUES ('loop', 3)")
        self.coordinator.db.commit()
        self.assertEqual(schedules.run_due(self.coordinator), [])
        self.assertIn("run limit", schedules.series(self.coordinator, "loop")["stopped_reason"])


class TestApprovalPoints(SavedPlanCase):
    # no schedule here: a scheduled run would compete for the machine during the ticks
    extra = EXTRA.split("[schedules.loop]")[0]
    def planner_payload(self) -> dict:
        return {"jobs": [
            {"id": "J1", "machine": "alpha", "agent": "fakeagent", "mode": "read", "branch": None,
             "depends_on": [], "instructions": "Review the branch."},
            {"id": "J2", "machine": "alpha", "agent": "fakeagent", "mode": "read", "branch": None,
             "depends_on": [], "instructions": "Merge the branch when the review is clean."},
        ]}

    def test_a_job_at_an_approval_point_waits_until_approved(self):
        dispatched = []

        def fake_dispatch(plan, job, machine=None):
            dispatched.append(job.short_id)
            self.coordinator.db.execute("UPDATE jobs SET state = 'RUNNING' WHERE id = ?", (job.id,))
            return None

        self.coordinator._dispatch = fake_dispatch
        constraints = {"saved_plan": "loop", "approve_before": ["merge"], "notify": ["log"]}
        plan, _ = self.coordinator.create_plan("On alpha review, then merge.", constraints=constraints)
        approvals = {j.short_id: j.approval for j in plan.jobs}
        self.assertEqual(approvals, {"J1": None, "J2": "required"})
        self.assertIn("approval", [e["event"] for e in self.events()])
        self.coordinator.tick()
        self.assertEqual(dispatched, ["J1"])
        self.coordinator.db.execute("UPDATE jobs SET state = 'DONE' WHERE id = ?", (f"{plan.id}:J1",))
        self.coordinator.db.commit()
        self.coordinator.tick()
        self.assertEqual(dispatched, ["J1"], "J2 must wait for approval")
        self.coordinator.approve(plan.id, "J2")
        self.coordinator.tick()
        self.assertEqual(dispatched, ["J1", "J2"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
