"""Regression tests for the independent review of 25 October 2026 (TB-02 to TB-10)."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path

from tessallite_bot.agents import run_agent
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.models import AgentConfig, AgentContext
from tessallite_bot.planner import validate_jobs
from tessallite_bot.tests import test_orchestrator as base
from tessallite_bot.tests.test_orchestrator import ConfigDrivenTestCase, write_executable
from tessallite_bot.worker import execute_job


def job(job_id: str, **extra) -> dict:
    return {"id": job_id, "machine": "alpha", "agent": "fakeagent", "mode": "read", "branch": None,
            "depends_on": [], "instructions": "Read and report.", **extra}


class CoordinatorCase(ConfigDrivenTestCase):
    jobs = [job("J1")]

    def planner_payload(self) -> dict:
        return {"jobs": self.jobs}

    def setUp(self) -> None:
        super().setUp()
        self.coordinator = Coordinator(self.load())
        self.addCleanup(self.coordinator.close)

    def set_jobs(self, plan_id: str, **states) -> None:
        for short_id, (state, pid) in states.items():
            self.coordinator.db.execute(
                "UPDATE jobs SET state = ?, remote_pid = ? WHERE id = ?", (state, pid, f"{plan_id}:{short_id}")
            )
        self.coordinator.db.commit()


class TestUnreachableMachine(CoordinatorCase):
    """TB-02: an unreachable machine is not a dead worker."""

    jobs = [job("J1", mode="code", branch="feature-x")]

    def answer(self, liveness: tuple[int, str]):
        def fake(machine, command, stdin_data=None, timeout=None):
            if "kill -0" in command:
                return liveness[0], liveness[1], ""
            return 255, "", "ssh: connect to host alpha port 22: No route to host"
        self.coordinator._run_remote = fake

    def test_a_job_on_an_unreachable_machine_stays_running_and_keeps_its_branch(self):
        plan, _ = self.coordinator.create_plan("On alpha write to feature-x.")
        self.set_jobs(plan.id, J1=("RUNNING", 4242))
        self.answer((255, ""))
        self.coordinator.tick()
        self.assertEqual(self.coordinator.plan(plan.id).jobs[0].state, "RUNNING")
        self.assertEqual(
            self.coordinator._branch_writer("feature-x", plan.id, "other:J9"), f"{plan.id}:J1"
        )
        self.assertTrue((self.coordinator.plan_dir(plan.id) / "J1" / "unreachable.txt").is_file())

    def test_a_worker_the_machine_reports_gone_fails_the_job(self):
        plan, _ = self.coordinator.create_plan("On alpha write to feature-x.")
        self.set_jobs(plan.id, J1=("RUNNING", 4242))
        self.answer((0, "worker-dead\n"))
        self.coordinator.tick()
        job_view = self.coordinator.plan(plan.id).jobs[0]
        self.assertEqual(job_view.state, "FAILED")
        self.assertIn("gone", self.coordinator.job_result(job_view)["error"])


class TestStop(CoordinatorCase):
    jobs = [job("J1"), job("J2")]

    def setUp(self) -> None:
        super().setUp()
        # a local machine, so stop really signals processes
        text = self.config_path.read_text(encoding="utf-8").replace("local = false", "local = true", 1)
        self.config_path.write_text(text, encoding="utf-8")
        self.coordinator.close()
        self.coordinator = Coordinator(self.load())
        self.addCleanup(self.coordinator.close)

    def test_stop_ends_the_worker_and_the_agent_it_started(self):
        """TB-03: the whole process group is stopped."""
        pid_file = self.tmp / "agent.pid"
        worker = subprocess.Popen(
            ["setsid", sys.executable, "-c",
             "import subprocess, sys, time\n"
             f"child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
             f"open({str(pid_file)!r}, 'w').write(str(child.pid))\n"
             "time.sleep(60)\n"],
        )
        self.addCleanup(worker.kill)
        deadline = time.time() + 10
        # the file exists before the child's pid is written into it
        while not (pid_file.is_file() and pid_file.read_text().strip()) and time.time() < deadline:
            time.sleep(0.05)
        agent_pid = int(pid_file.read_text())
        plan, _ = self.coordinator.create_plan("On alpha read.")
        self.set_jobs(plan.id, J1=("RUNNING", worker.pid))
        self.coordinator.stop(plan.id, "J1")
        worker.wait(timeout=10)
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                os.kill(agent_pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.05)
        with self.assertRaises(ProcessLookupError, msg="the agent survived Stop"):
            os.kill(agent_pid, 0)

    def test_stopping_one_job_leaves_the_plan_and_its_other_jobs_running(self):
        """TB-04."""
        sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(sleeper.kill)
        plan, _ = self.coordinator.create_plan("On alpha read.")
        self.set_jobs(plan.id, J1=("RUNNING", 999999), J2=("RUNNING", sleeper.pid))
        self.coordinator.stop(plan.id, "J1")
        states = {j.short_id: j.state for j in self.coordinator.plan(plan.id).jobs}
        self.assertEqual(states, {"J1": "STOPPED", "J2": "RUNNING"})
        self.assertEqual(self.coordinator.plan(plan.id).state, "RUNNING")


class TestDeadDependencies(CoordinatorCase):
    """TB-05: work that waits on a failed job is blocked, and the plan ends."""

    jobs = [job("J1"), job("J2", depends_on=["J1"]), job("J3", depends_on=["J2"])]

    def test_dependents_of_a_failed_job_are_blocked_and_the_plan_ends(self):
        plan, _ = self.coordinator.create_plan("On alpha read, then read again.")
        self.set_jobs(plan.id, J1=("FAILED", None))
        self.coordinator.tick()
        view = self.coordinator.plan(plan.id)
        states = {j.short_id: j.state for j in view.jobs}
        self.assertEqual(states, {"J1": "FAILED", "J2": "BLOCKED", "J3": "BLOCKED"})
        self.assertIn("J1 ended FAILED", self.coordinator.job_result(view.jobs[1])["error"])
        self.assertEqual(view.state, "FAILED")


class WorkerCase(ConfigDrivenTestCase):
    _make_repo = base.TestWorkerRepositoryGuards._make_repo
    _payload = base.TestWorkerRepositoryGuards._payload

    def agent(self, name: str, body: str) -> str:
        return str(write_executable(self.tmp / name, "#!/usr/bin/env python3\n" + body))


class TestReadOnlyFiles(WorkerCase):
    """TB-06: a read-only job may not change files, committed or not."""

    def test_an_untracked_file_written_by_a_read_only_job_blocks_it(self):
        repo = self._make_repo("repo-ro-new", "https://example.invalid/mirror.git")
        payload = self._payload(repo)
        payload["agent"]["command"] = self.agent("writer", "open('notes.txt', 'w').write('x')\n")
        result = execute_job(payload, self.tmp / "job-ro-new")
        self.assertEqual(result["state"], "BLOCKED")
        self.assertIn("notes.txt", result["error"])
        self.assertEqual(result["policy"]["files_changed"], ["notes.txt"])

    def test_an_edit_to_a_tracked_file_blocks_a_read_only_job(self):
        repo = self._make_repo("repo-ro-edit", "https://example.invalid/mirror.git")
        payload = self._payload(repo)
        payload["agent"]["command"] = self.agent("editor", "open('README.md', 'a').write('more')\n")
        result = execute_job(payload, self.tmp / "job-ro-edit")
        self.assertEqual(result["state"], "BLOCKED")
        self.assertIn("README.md", result["error"])

    def test_a_writing_job_may_change_files(self):
        repo = self._make_repo("repo-rw", "https://example.invalid/mirror.git")
        subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", "feature-x"], check=True)
        payload = self._payload(repo, mode="code", branch="feature-x")
        payload["writes"] = True
        payload["agent"]["command"] = self.agent("rw", "open('notes.txt', 'w').write('x')\n")
        self.assertEqual(execute_job(payload, self.tmp / "job-rw")["state"], "DONE")


class TestWorktreeCleanup(WorkerCase):
    """TB-07: cleanup never destroys unfinished work."""

    def payload_with_worktree(self, repo: Path, agent: str) -> dict:
        payload = self._payload(repo)
        payload.update(worktree_root=str(self.tmp / "wt"), create_worktree=True, cleanup_worktree=True)
        payload["agent"]["command"] = agent
        return payload

    def test_a_finished_clean_worktree_is_removed(self):
        repo = self._make_repo("repo-wt-ok", "https://example.invalid/mirror.git")
        result = execute_job(self.payload_with_worktree(repo, str(self.tmp / "fake-agent")), self.tmp / "job-wt-ok")
        self.assertEqual(result["state"], "DONE")
        self.assertTrue(result["worktree_removed"])
        self.assertFalse(Path(result["worktree"]).exists())

    def test_a_failed_jobs_work_is_saved_before_its_worktree_goes(self):
        repo = self._make_repo("repo-wt-fail", "https://example.invalid/mirror.git")
        agent = self.agent("failing", "open('half-done.txt', 'w').write('x')\nimport sys; sys.exit(3)\n")
        payload = self.payload_with_worktree(repo, agent)
        payload["writes"] = True
        result = execute_job(payload, self.tmp / "job-wt-fail")
        self.assertEqual(result["state"], "FAILED")
        self.assertIn("half-done.txt", (self.tmp / "job-wt-fail" / result["wip"]["patch"]).read_text())
        self.assertFalse(Path(result["worktree"]).exists())

    def test_a_blocked_or_failed_jobs_worktree_goes_with_its_work_saved(self):
        # owner, 21 Nov 2026: worktrees left by blocked jobs filled the disk
        repo = self._make_repo("repo-wt-blocked", "https://example.invalid/mirror.git")
        reader = self.payload_with_worktree(repo, self.agent("ro-writer", "open('notes.txt', 'w').write('x')\n"))
        blocked = execute_job(reader, self.tmp / "job-wt-blocked")
        self.assertEqual(blocked["state"], "BLOCKED")
        self.assertTrue(blocked["worktree_removed"])
        self.assertFalse(Path(blocked["worktree"]).exists())
        quiet = self.payload_with_worktree(repo, self.agent("ro-failing", "import sys; sys.exit(3)\n"))
        failed = execute_job(quiet, self.tmp / "job-wt-ro-fail")
        self.assertEqual(failed["state"], "FAILED")
        self.assertFalse(Path(failed["worktree"]).exists(), "a read-only job has no work to keep")

    def test_a_failed_jobs_worktree_is_kept_when_its_work_cannot_be_saved(self):
        repo = self._make_repo("repo-wt-big", "https://example.invalid/mirror.git")
        agent = self.agent("failing-big", "open('half-done.txt', 'w').write('x' * 100)\nimport sys; sys.exit(3)\n")
        payload = self.payload_with_worktree(repo, agent)
        payload["writes"] = True
        payload["worker"]["wip_patch_max_bytes"] = 10
        result = execute_job(payload, self.tmp / "job-wt-big")
        self.assertIn("limit", result["wip"]["error"])
        self.assertTrue((Path(result["worktree"]) / "half-done.txt").is_file())


class TestMachineAliases(ConfigDrivenTestCase):
    """TB-08: a plan may name a machine by its alias."""

    def test_a_plan_naming_the_alias_is_accepted(self):
        config = self.load()
        jobs, problems = validate_jobs(config, {"jobs": [job("J1")]}, "On machine 1 read the issues.")
        self.assertEqual(problems, [])
        self.assertEqual(jobs[0].machine, "alpha")

    def test_the_only_machine_with_the_requested_tool_needs_no_mention(self):
        # "ask GPT to review": GPT runs on one machine only, so choosing it assumes nothing
        text = self.config_path.read_text()
        beta = text.index("[machines.beta]")
        self.config_path.write_text(text[:beta] + text[beta:].replace("enabled = true", "enabled = false", 1))
        jobs, problems = validate_jobs(self.load(), {"jobs": [job("J1")]}, "Read the issues somewhere.")
        self.assertEqual(problems, [])
        self.assertEqual(jobs[0].machine, "alpha")


class TestReviewTarget(WorkerCase):
    """TB-09: a review records the commits it was asked about, verified."""

    def test_requested_commits_are_recorded_and_resolved(self):
        repo = self._make_repo("repo-review", "https://example.invalid/mirror.git")
        head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        payload = self._payload(repo)
        payload["instructions"] = f"Review commit {head[:7]} against deadbeef0 and report findings."
        payload["agent"].update(
            command=self.agent("reviewer", "import sys\nprint('No findings.')\n"),
            output_file="findings.md",
        )
        result = execute_job(payload, self.tmp / "job-review")
        target = result["review_target"]
        self.assertEqual(target["requested"][0], {"ref": head[:7], "commit": head})
        self.assertEqual(target["requested"][1], {"ref": "deadbeef0", "commit": None})
        self.assertEqual(target["checkout_start"], head)


class TestLiveAgentLog(unittest.TestCase):
    """TB-10: the agent's output reaches its log while it runs."""

    def test_output_is_written_before_the_agent_finishes(self):
        import tempfile

        tmp = Path(tempfile.mkdtemp(prefix="tessallite-bot-live-log-"))
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(tmp)]))
        script = write_executable(
            tmp / "slow-agent",
            "#!/usr/bin/env python3\nimport sys, time\nprint('first line', flush=True)\n"
            "time.sleep(3)\nprint('last line', flush=True)\n",
        )
        agent = AgentConfig(
            name="slow", command=str(script), args=(), prompt_via="stdin", workdir=None,
            sandbox_by_mode={}, extra_args_by_mode={}, timeout_seconds=30, message_file=False,
        )
        (tmp / "prompt.txt").write_text("go", encoding="utf-8")
        context = AgentContext(
            repo=str(tmp), mode="read", plan_id="P", job_id="J1", prompt_file=str(tmp / "prompt.txt"),
            message_file=str(tmp / "message.txt"), log_file=str(tmp / "agent.log"), plan_file="",
        )
        outcome = {}
        runner = threading.Thread(target=lambda: outcome.update(run=run_agent(agent, context, cwd=str(tmp))))
        runner.start()
        deadline = time.time() + 2.5
        seen = False
        while time.time() < deadline and not seen:
            log = tmp / "agent.log"
            seen = log.is_file() and "first line" in log.read_text(encoding="utf-8")
            time.sleep(0.1)
        runner.join(timeout=20)
        self.assertTrue(seen, "the first line was not in the log while the agent ran")
        self.assertEqual(outcome["run"].exit_code, 0)
        self.assertIn("last line", outcome["run"].stdout)

    def test_an_agent_that_runs_out_of_time_ends_with_what_it_started(self):
        # owner, 15 Dec 2026: a merge that ran out of time left its test request queued for cleo
        import tempfile

        tmp = Path(tempfile.mkdtemp(prefix="tessallite-bot-timeout-"))
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(tmp)]))
        script = write_executable(
            tmp / "agent-with-a-helper",
            "#!/bin/bash\n"
            "( trap 'echo stopped > \"$1/helper-stopped\"; exit 0' TERM\n"
            "  echo $BASHPID > \"$1/helper.pid\"; while :; do sleep 0.1; done ) &\n"
            "sleep 30\n",
        )
        agent = AgentConfig(
            name="stuck", command=str(script), args=(str(tmp),), prompt_via="stdin", workdir=None,
            sandbox_by_mode={}, extra_args_by_mode={}, timeout_seconds=1, message_file=False,
        )
        (tmp / "prompt.txt").write_text("go", encoding="utf-8")
        context = AgentContext(
            repo=str(tmp), mode="read", plan_id="P", job_id="J1", prompt_file=str(tmp / "prompt.txt"),
            message_file=str(tmp / "message.txt"), log_file=str(tmp / "agent.log"), plan_file="",
        )
        run = run_agent(agent, context, cwd=str(tmp), grace_seconds=5)
        helper = int((tmp / "helper.pid").read_text())
        self.addCleanup(lambda: subprocess.run(["kill", "-9", str(helper)], capture_output=True))
        self.assertEqual((run.exit_code, run.timed_out), (124, True))
        # the helper was asked to stop, so it could end what it had started, and it is gone
        self.assertEqual((tmp / "helper-stopped").read_text().strip(), "stopped")
        deadline = time.time() + 5
        while time.time() < deadline and Path(f"/proc/{helper}").exists() \
                and Path(f"/proc/{helper}/stat").read_text().split()[2] != "Z":
            time.sleep(0.1)
        alive = Path(f"/proc/{helper}").exists() and Path(f"/proc/{helper}/stat").read_text().split()[2] != "Z"
        self.assertFalse(alive, "the helper the agent started outlived the agent")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
