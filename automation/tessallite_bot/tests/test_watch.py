"""The Chief of Staff's watch over running work: problems come from the records, once each."""
from __future__ import annotations

import dataclasses
import json
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from tessallite_bot import conversation, watch
from tessallite_bot.config import load_config
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.models import ConfigError
from tessallite_bot.tests.test_web import build_test_config
from tessallite_bot.web import chief_front

NOW = datetime(2026, 10, 27, 12, 0, tzinfo=timezone.utc)


class WatchCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        config = build_test_config(self.tmp)
        self.coordinator = Coordinator(load_config(config.source))
        self.addCleanup(self.coordinator.close)
        self.db = self.coordinator.db

    def run_row(self, state: str, updated: datetime, subject: str = "feature-x") -> int:
        cur = self.db.execute(
            "INSERT INTO scenario_runs (scenario, project, subject, state, event, snapshot_json, created_utc, updated_utc) "
            "VALUES ('loop', 'demo', ?, ?, 'branch_queued', '{}', ?, ?)",
            (subject, state, updated.isoformat(), updated.isoformat()))
        self.db.commit()
        return cur.lastrowid

    def event(self, kind: str, utc: datetime, job_id: str | None = None, **detail) -> None:
        self.db.execute("INSERT INTO events (utc, kind, job_id, detail_json) VALUES (?, ?, ?, ?)",
                        (utc.isoformat(), kind, job_id, json.dumps(detail)))
        self.db.commit()

    def job_row(self, job_id: str, state: str, branch: str | None = None, purpose: str | None = None) -> None:
        self.db.execute("INSERT INTO jobs (id, plan_id, machine, agent, mode, depends_on_json, state, branch, purpose) "
                        "VALUES (?, 'P-1', 'localtest', 'fakeagent', 'read', '[]', ?, ?, ?)",
                        (job_id, state, branch, purpose))
        self.db.commit()

    def kinds(self) -> list[str]:
        return [f["kind"] for f in watch.findings(self.coordinator, NOW)]


class TestFindings(WatchCase):
    def test_a_blocked_run_is_found_with_its_last_reason(self):
        run_id = self.run_row("BLOCKED", NOW - timedelta(minutes=5))
        self.event("scenario_task_released", NOW - timedelta(minutes=6), run_id=run_id,
                   reason="commit abc adds nothing relative to main")
        found = watch.findings(self.coordinator, NOW)
        self.assertEqual([f["kind"] for f in found], ["run_blocked"])
        self.assertIn("feature-x is blocked", found[0]["text"])
        self.assertIn("adds nothing relative to main", found[0]["text"])

    def test_a_run_paused_for_the_owner_is_found_only_after_an_hour(self):
        self.run_row("PAUSED", NOW - timedelta(minutes=20))
        self.assertEqual(self.kinds(), [])
        self.run_row("PAUSED", NOW - timedelta(minutes=90), subject="older")
        self.assertEqual(self.kinds(), ["run_paused"])

    def test_a_job_past_its_harness_time_limit_is_found(self):
        cfg = self.coordinator.config
        agent = dataclasses.replace(cfg.agents["fakeagent"], timeout_seconds=3600)
        self.coordinator.config = dataclasses.replace(cfg, agents={**cfg.agents, "fakeagent": agent})
        self.job_row("P-1:J1", "RUNNING")
        self.event("job_started", NOW - timedelta(minutes=50), job_id="P-1:J1")
        self.assertEqual(self.kinds(), [], "still within its limit")
        self.event("job_started", NOW - timedelta(minutes=90), job_id="P-1:J1")
        self.db.execute("DELETE FROM events WHERE utc = ?", ((NOW - timedelta(minutes=50)).isoformat(),))
        self.assertEqual(self.kinds(), ["job_overdue"])

    def test_a_failed_job_is_found_the_first_time_and_once_whichever_bots_it_struck(self):
        refused = "agent exited with code 1 (its last message: ERROR: model is not supported)"
        self.job_row("P-1:J1", "FAILED")
        self.event("job_failed", NOW - timedelta(hours=2), job_id="P-1:J1", error=refused, purpose="fix")
        found = watch.findings(self.coordinator, NOW)
        self.assertEqual([f["kind"] for f in found], ["job_failure"])
        self.assertIn("model is not supported", found[0]["text"])
        # the loop hands the step to the next Bot and it fails the same way: still one problem
        self.job_row("P-2:J1", "FAILED")
        self.event("job_failed", NOW - timedelta(hours=1), job_id="P-2:J1", error=refused, purpose="fix")
        again = watch.findings(self.coordinator, NOW)
        self.assertEqual([f["kind"] for f in again], ["job_failure"])
        self.assertIn("2 job(s) failed", again[0]["text"])
        self.assertEqual(again[0]["key"], found[0]["key"], "reported once")

        # the same failure weeks later is a new finding, not one reported before
        later = NOW + timedelta(days=25)
        self.job_row("P-3:J1", "FAILED")
        self.event("job_failed", later - timedelta(hours=1), job_id="P-3:J1", error=refused)
        weeks = watch.findings(self.coordinator, later)
        self.assertNotEqual(weeks[0]["key"], found[0]["key"])

    def test_a_failure_a_later_job_of_the_same_kind_settled_is_not_reported(self):
        self.job_row("P-1:J1", "FAILED", branch="integration-work", purpose="fix")
        self.event("job_failed", NOW - timedelta(minutes=30), job_id="P-1:J1", error="agent exited with code 1")
        self.job_row("P-2:J1", "DONE", branch="lane/other", purpose="fix")
        self.event("job_finished", NOW - timedelta(minutes=20), job_id="P-2:J1")
        self.assertEqual(self.kinds(), ["job_failure"], "a fix on another branch settles nothing")
        self.job_row("P-3:J1", "DONE", branch="integration-work", purpose="fix")
        self.event("job_finished", NOW - timedelta(minutes=10), job_id="P-3:J1")
        self.assertEqual(self.kinds(), [], "the retry on the branch did the work")

    def test_the_configurations_watch_limits_override_the_defaults(self):
        self.job_row("P-1:J1", "FAILED")
        self.event("job_failed", NOW - timedelta(minutes=5), job_id="P-1:J1", error="agent exited with code 1")
        self.assertEqual(self.kinds(), ["job_failure"], "the default reports the first failure")
        self.coordinator.config = dataclasses.replace(self.coordinator.config, watch={"failures_to_report": 2})
        self.assertEqual(self.kinds(), [], "Limits and pacing asked for two")

    def test_a_provider_error_the_loop_retries_is_not_reported(self):
        self.job_row("P-1:J1", "FAILED")
        self.event("job_failed", NOW - timedelta(minutes=5), job_id="P-1:J1",
                   error="agent exited with code 1 (its last message: ERROR: usage limit reached)")
        self.assertEqual(self.kinds(), [])

    def test_a_blocked_run_whose_branch_moved_is_reported_again_as_ready_to_go_back_in(self):
        run_id = self.run_row("BLOCKED", NOW - timedelta(minutes=5), subject="enhancement")
        self.db.execute("UPDATE scenario_runs SET context_json = ? WHERE id = ?",
                        (json.dumps({"submitted_sha": "3f7854e0" + "0" * 32}), run_id))
        self.db.commit()
        git = mock.patch.multiple(watch.loop_git, local_checkout=mock.DEFAULT, fetch=mock.DEFAULT, remote_sha=mock.DEFAULT)
        with git as fake:
            fake["remote_sha"].return_value = "3f7854e0" + "0" * 32
            unchanged = watch.findings(self.coordinator, NOW)
            fake["remote_sha"].return_value = "e1a31aef" + "0" * 32
            moved = watch.findings(self.coordinator, NOW)
        self.assertEqual([f["kind"] for f in unchanged], ["run_blocked"])
        self.assertIn("enhancement is on the remote at the commit the run had", unchanged[0]["text"])
        self.assertEqual([f["kind"] for f in moved], ["run_blocked_moved"])
        self.assertIn("has new commits since it was blocked (now e1a31aef0000", moved[0]["text"])
        self.assertNotEqual(unchanged[0]["key"], moved[0]["key"], "a moved branch is a new finding")

    def test_a_blocked_run_whose_branch_is_gone_says_so(self):
        run_id = self.run_row("BLOCKED", NOW - timedelta(minutes=5), subject="enhancement")
        self.db.execute("UPDATE scenario_runs SET context_json = ? WHERE id = ?",
                        (json.dumps({"head_sha": "2a4058bc" + "0" * 32}), run_id))
        self.db.commit()
        with mock.patch.multiple(watch.loop_git, local_checkout=mock.DEFAULT, fetch=mock.DEFAULT,
                                 remote_sha=mock.DEFAULT) as fake:
            fake["remote_sha"].return_value = None
            found = watch.findings(self.coordinator, NOW)
        self.assertIn("enhancement is not on the remote now", found[0]["text"])

    def test_a_project_without_a_local_checkout_still_reports_the_blocked_run(self):
        run_id = self.run_row("BLOCKED", NOW - timedelta(minutes=5))
        self.db.execute("UPDATE scenario_runs SET context_json = ? WHERE id = ?",
                        (json.dumps({"head_sha": "a" * 40}), run_id))
        self.db.commit()
        with mock.patch.object(watch.loop_git, "local_checkout", side_effect=ConfigError("no checkout")):
            self.assertEqual(self.kinds(), ["run_blocked"])


class TestReporting(WatchCase):
    def test_each_problem_goes_to_the_chief_as_the_watch_once(self):
        self.run_row("BLOCKED", NOW - timedelta(minutes=5))
        with mock.patch.object(chief_front, "respond") as respond:
            self.assertEqual(watch.run(self.coordinator, NOW), 1)
            self.assertEqual(watch.run(self.coordinator, NOW), 0, "already reported")
        respond.assert_called_once()
        self.assertEqual(respond.call_args.kwargs["source"], "watch")
        self.assertIn("feature-x is blocked", respond.call_args.args[2])

    def test_nothing_wrong_means_no_message(self):
        with mock.patch.object(chief_front, "respond") as respond:
            self.assertEqual(watch.run(self.coordinator, NOW), 0)
        respond.assert_not_called()

    def test_while_the_owner_is_talking_to_the_chief_the_report_waits(self):
        self.run_row("BLOCKED", NOW - timedelta(minutes=5))
        with mock.patch.object(chief_front, "pending", return_value=True), \
                mock.patch.object(chief_front, "respond") as respond:
            self.assertEqual(watch.run(self.coordinator, NOW), 0)
        respond.assert_not_called()
        with mock.patch.object(chief_front, "respond") as respond:
            self.assertEqual(watch.run(self.coordinator, NOW), 1, "reported at the next watch")

    def test_the_chief_is_told_the_report_comes_from_the_records(self):
        prompt = chief_front._prompt(self.coordinator, None, "- run 1 is blocked", source="watch")
        self.assertIn(watch.settings()["prompt"]["header"], prompt)
        self.assertNotIn("OWNER'S LATEST MESSAGE", prompt)


class TestSchedule(WatchCase):
    def test_the_watch_starts_when_due_and_not_again_before_the_interval(self):
        with mock.patch.object(watch, "run") as run:
            self.assertTrue(watch.maybe_start(self.coordinator, NOW))
            watch._running.acquire()   # wait for the started watch to finish
            watch._running.release()
            self.assertFalse(watch.maybe_start(self.coordinator, NOW + timedelta(minutes=30)))
            self.assertTrue(watch.maybe_start(self.coordinator, NOW + timedelta(minutes=61)))
            watch._running.acquire()
            watch._running.release()
        self.assertEqual(run.call_count, 2)
        self.assertEqual(conversation.state_get(self.db, watch.LAST_RUN), (NOW + timedelta(minutes=61)).isoformat())

    def test_a_failed_job_starts_the_watch_before_the_interval(self):
        with mock.patch.object(watch, "run") as run:
            self.assertTrue(watch.maybe_start(self.coordinator, NOW))
            watch._running.acquire()
            watch._running.release()
            watch.due_now(self.db)
            self.assertTrue(watch.maybe_start(self.coordinator, NOW + timedelta(minutes=2)))
            watch._running.acquire()
            watch._running.release()
            self.assertFalse(watch.maybe_start(self.coordinator, NOW + timedelta(minutes=3)), "the mark is used once")
        self.assertEqual(run.call_count, 2)

    def test_an_interval_of_zero_turns_the_watch_off(self):
        cfg = self.coordinator.config
        self.coordinator.config = dataclasses.replace(cfg, chief=dataclasses.replace(cfg.chief, watch_interval_minutes=0))
        self.assertFalse(watch.maybe_start(self.coordinator, NOW))

    def test_a_negative_interval_is_refused(self):
        source = self.coordinator.config.source
        source.write_text(source.read_text(encoding="utf-8") + "\n[chief]\nwatch_interval_minutes = -5\n", encoding="utf-8")
        with self.assertRaises(ConfigError):
            load_config(source)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
