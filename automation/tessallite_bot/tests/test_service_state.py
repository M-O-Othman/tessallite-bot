"""A clean stop and resume: nothing new starts, running work finishes, then a restart or a pause."""
from __future__ import annotations

import shutil
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from tessallite_bot import cli, content, conversation, loop_driver, service_state
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.tests.test_loop import LoopCase
from tessallite_bot.tests.test_web import build_test_config
from tessallite_bot.web import chief_actions, chief_front
from datetime import datetime, timezone


class ServiceCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="tessallite-bot-service-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.coordinator = Coordinator(build_test_config(self.tmp))
        self.addCleanup(self.coordinator.close)
        self.config = self.coordinator.config

    def _job_state(self, plan_id: str) -> str:
        return self.coordinator.db.execute("SELECT state FROM jobs WHERE plan_id = ?", (plan_id,)).fetchone()[0]

    def _kinds(self) -> list[str]:
        return [r[0] for r in self.coordinator.db.execute("SELECT kind FROM events ORDER BY id")]


class TestDrain(ServiceCase):
    def test_while_paused_no_job_starts_and_resume_lets_it_start(self):
        service_state.apply(self.coordinator, "drain", "pause", by="test")
        plan, _ = self.coordinator.create_plan("On localtest use the fake agent to read.")
        self.coordinator.tick()
        self.assertEqual(self._job_state(plan.id), "QUEUED")
        self.assertTrue(service_state.apply(self.coordinator, "resume", None, by="test"))
        self.coordinator.tick()
        self.assertNotEqual(self._job_state(plan.id), "QUEUED")
        self.assertEqual([k for k in self._kinds() if k.startswith("service_")],
                         ["service_drain", "service_resumed"])

    def test_a_restart_waits_for_steps_in_the_service_not_for_jobs_then_is_recorded_once(self):
        loop = loop_driver.LoopDriver(self.coordinator)
        service_state.apply(self.coordinator, "drain", "restart", by="test")
        loop._inflight[1] = {"scenario": "loop"}          # a routine step still under way
        self.assertFalse(service_state.ready_to_restart(self.coordinator, loop))
        loop._inflight[1] = {"scenario": "loop", "plan_id": "P-9", "future": object()}   # reading its result
        self.assertFalse(service_state.ready_to_restart(self.coordinator, loop))
        # a step whose job has not started: the drain holds the job, so waiting for it would never
        # end; the step is taken up again after the restart (LoopDriver._recover)
        loop._inflight[1] = {"scenario": "loop", "plan_id": "P-9"}
        # a job running on a machine does not hold the restart: it outlives it (owner, 21 Nov 2026)
        self.coordinator.db.execute(
            "INSERT INTO plans (id, revision, raw_plan_path, state, created_utc) VALUES ('P-R', 1, 'x', 'RUNNING', 'now')")
        self.coordinator.db.execute(
            "INSERT INTO jobs (id, plan_id, machine, agent, branch, mode, depends_on_json, state) "
            "VALUES ('P-R:J1', 'P-R', 'localtest', 'fakeagent', 'b', 'code', '[]', 'RUNNING')")
        self.coordinator.db.commit()
        self.assertTrue(service_state.ready_to_restart(self.coordinator, loop))
        self.assertIsNone(service_state.drain_mode(self.config), "the request is fulfilled")
        self.assertFalse(service_state.ready_to_restart(self.coordinator, loop))
        self.assertEqual(self._kinds().count("service_restart"), 1)

    def test_a_restart_waits_for_the_chiefs_reply_and_a_start_clears_a_left_over_flag(self):
        # 22 Nov 2026: a restart ended the reply thread, its flag stayed, and the owner's next
        # messages were refused as "still answering" for 16 minutes
        loop = loop_driver.LoopDriver(self.coordinator)
        service_state.apply(self.coordinator, "drain", "restart", by="test")
        conversation.state_set(self.coordinator.db, "pending:tessallite", datetime.now(timezone.utc).isoformat())
        self.coordinator.db.commit()
        self.assertEqual(service_state.work_in_progress(self.coordinator, loop)["replies"], 1)
        self.assertFalse(service_state.ready_to_restart(self.coordinator, loop))
        chief_front.forget_replies(self.coordinator)      # what the service does when it starts
        self.assertFalse(chief_front.pending(self.coordinator, "tessallite"))
        self.assertTrue(service_state.ready_to_restart(self.coordinator, loop))

    def test_a_start_fulfils_a_restart_request_but_keeps_a_pause(self):
        service_state.request(self.config, "restart", by="test")
        running = service_state.record_running(self.config)
        self.assertIsNone(service_state.drain_mode(self.config))
        self.assertEqual(service_state.running(self.config)["pid"], running["pid"])
        service_state.request(self.config, "pause", by="test")
        service_state.record_running(self.config)
        self.assertEqual(service_state.drain_mode(self.config), "pause")

    def test_a_restart_asked_while_paused_leaves_the_service_paused(self):
        loop = loop_driver.LoopDriver(self.coordinator)
        service_state.apply(self.coordinator, "drain", "pause", by="test")
        service_state.apply(self.coordinator, "drain", "restart", by="deployment")
        self.assertTrue(service_state.ready_to_restart(self.coordinator, loop))
        service_state.record_running(self.config)
        self.assertEqual(service_state.drain_mode(self.config), "pause")

    def test_a_resume_never_cancels_a_restart_waiting_to_happen(self):
        service_state.apply(self.coordinator, "drain", "restart", by="deployment")
        self.assertFalse(service_state.apply(self.coordinator, "resume", None, by="owner"))
        self.assertEqual(service_state.drain_mode(self.config), "restart")
        # asked during a pause: the resume ends the pause, the restart still loads the new code
        service_state.apply(self.coordinator, "drain", "pause", by="owner")
        service_state.apply(self.coordinator, "drain", "restart", by="deployment")
        self.assertTrue(service_state.apply(self.coordinator, "resume", None, by="owner"))
        self.assertEqual(service_state.drain_request(self.config)["mode"], "restart")
        self.assertIsNone(service_state.drain_request(self.config)["then"])
        service_state.record_running(self.config)
        self.assertIsNone(service_state.drain_mode(self.config), "after the restart the service works normally")

    def test_an_unknown_mode_is_refused(self):
        with self.assertRaises(ValueError):
            service_state.apply(self.coordinator, "drain", "kill", by="test")

    def test_the_command_line_drains_and_resumes_without_a_token(self):
        argv = ["--config", str(self.config.source), "service"]
        self.assertEqual(cli.main([*argv, "drain"]), 2, "drain needs --restart or --pause")
        self.assertEqual(cli.main([*argv, "drain", "--pause"]), 0)
        self.assertEqual(service_state.drain_mode(self.config), "pause")
        self.assertEqual(cli.main([*argv, "resume"]), 0)
        self.assertIsNone(service_state.drain_mode(self.config))

    def test_the_chief_asks_before_pausing_and_resumes_at_once(self):
        chief_actions.apply(self.coordinator, None, [{"type": "pause_work", "restart": True}], "")
        card = conversation.entries(self.coordinator.db, None)[-1]
        self.assertIsNone(service_state.drain_mode(self.config), "nothing happens before the button")
        button = card["decision"]["options"][0]["action"]
        chief_actions.carry_out(self.coordinator, None, button)
        self.assertEqual(service_state.drain_mode(self.config), "restart")
        # resume ends a pause only: the restart the owner asked for still happens (owner, 24 Nov 2026)
        chief_actions.apply(self.coordinator, None, [{"type": "resume_work"}], "")
        self.assertEqual(service_state.drain_mode(self.config), "restart")
        chief_actions.apply(self.coordinator, None, [{"type": "pause_work"}], "")
        chief_actions.carry_out(self.coordinator, None,
                                conversation.entries(self.coordinator.db, None)[-1]["decision"]["options"][0]["action"])
        self.assertEqual(service_state.drain_mode(self.config), "pause")
        chief_actions.apply(self.coordinator, None, [{"type": "resume_work"}], "")
        self.assertIsNone(service_state.drain_mode(self.config))


class TestRoutinesWhileDrained(LoopCase):
    def test_a_drained_service_starts_no_routine_step(self):
        driver = loop_driver.LoopDriver(self.coordinator)
        service_state.request(self.coordinator.config, "pause", by="test")
        with unittest.mock.patch.object(driver, "_start_new") as start:
            driver.tick()
        start.assert_not_called()
        service_state.resume(self.coordinator.config)
        with unittest.mock.patch.object(driver, "_start_new", return_value=0) as start:
            driver.tick()
        start.assert_called_once()


class TestContentPinnedToRunningCode(unittest.TestCase):
    """29 Oct: a prompt committed for new code reached the old code running a merge (KeyError)."""

    def tearDown(self):
        content.pin_code("", lambda: "")

    def test_a_file_committed_for_newer_code_waits_for_the_restart_and_an_edit_does_not(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "prompts.toml"
            path.write_text('text = "old {a}"\n')
            checkout = {"sha": "run1"}
            content.pin_code("run1", lambda: checkout["sha"])
            self.assertEqual(content.load_toml(path)["text"], "old {a}")
            # an edit while the checkout is the running commit is read at once
            path.write_text('text = "edited {a}"\n')
            os.utime(path, ns=(1, 1))
            content._PINNED["checked"] = 0.0
            self.assertEqual(content.load_toml(path)["text"], "edited {a}")
            # a newer commit checked out: its version waits for the restart onto it
            checkout["sha"] = "new2"
            path.write_text('text = "new {a} {progress_file}"\n')
            os.utime(path, ns=(2, 2))
            content._PINNED["checked"] = 0.0
            self.assertEqual(content.load_toml(path)["text"], "edited {a}")
            content.pin_code("new2", lambda: checkout["sha"])
            self.assertEqual(content.load_toml(path)["text"], "new {a} {progress_file}")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()


class TestLoopWhileARestartWaits(LoopCase):
    """Owner, 22 Nov 2026: while a restart waited for a merge's gate, the whole loop stood still.
    Steps that run as jobs on the machines outlive a restart, so they keep starting; only steps in
    the service wait.  A pause still starts nothing."""

    def started(self, mode):
        launched = []
        loop = loop_driver.LoopDriver(self.coordinator)
        if mode:
            service_state.apply(self.coordinator, "drain", mode, by="test")
        with unittest.mock.patch.object(loop_driver.LoopDriver, "_launch",
                                        lambda _self, adapter, task: launched.append(adapter)), \
                unittest.mock.patch.object(loop_driver.LoopDriver, "_merge_allowed", lambda _self, task: True):
            loop.tick()
        if mode:
            service_state.resume(self.coordinator.config)   # clear the request for the next case
        return sorted(launched)

    def test_reviews_start_while_a_restart_waits_merges_wait_and_a_pause_holds_both(self):
        from tessallite_bot import scenario_runs
        scenario_runs.enqueue(self.coordinator, "loop", "default", "lane/review-me", sha="a" * 40)
        scenario_runs.enqueue(self.coordinator, "loop", "default", "lane/merge-me", sha="b" * 40, start_event="merge")
        self.assertEqual(self.started("pause"), [])
        self.assertEqual(self.started("restart"), ["gpt_bridge"])
        self.assertIn("chief_merge", self.started(None))         # nothing holds the merge now
