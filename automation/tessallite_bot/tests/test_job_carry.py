"""A failed fix keeps its work for the next attempt; a job's processes end with the job."""
from __future__ import annotations

import base64
import fcntl
import json
import os
import signal
import subprocess
import threading
import time
from pathlib import Path
from unittest import mock

from tessallite_bot import agents, harness_limits, loop_adapters, scenario_runs, test_queue, worker
from tessallite_bot.loop_driver import LoopDriver
from tessallite_bot.tests.test_loop import LoopCase
from tessallite_bot.tests import test_orchestrator
from tessallite_bot.tests.test_orchestrator import ConfigDrivenTestCase, write_executable
from tessallite_bot.worker import execute_job

CAPACITY = "ERROR: Selected model is at capacity. Please try a different model."
SLOT = Path(__file__).resolve().parents[3] / "deploy" / "oracle-vm1" / "test-slot"


def _running(pid: int) -> bool:
    """Alive and not a zombie waiting to be reaped."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"
    except OSError:
        return False


class TestWorkerCarriesAndCleans(ConfigDrivenTestCase):
    # the repository and payload of the worker guard tests (imported by module, so they do not run twice)
    _make_repo = test_orchestrator.TestWorkerRepositoryGuards._make_repo
    _base_payload = test_orchestrator.TestWorkerRepositoryGuards._payload

    def _payload(self, repo: Path, plan_id: str, agent: str) -> dict:
        payload = self._base_payload(repo, mode="code")
        payload.update(plan_id=plan_id, writes=True, worktree_root=str(self.tmp / "worktrees"),
                       create_worktree=True, cleanup_worktree=True)
        payload["agent"]["command"] = agent
        payload["worker"]["remove_job_containers"] = False
        payload["worker"]["job_process_grace_seconds"] = 2
        return payload

    def test_failed_fix_saves_its_work_and_the_next_attempt_continues_it(self):
        repo = self._make_repo("repo-carry", "https://example.invalid/mirror.git")
        failing = write_executable(self.tmp / "failing-agent",
                                   "#!/bin/sh\necho edited >> README.md\necho new > added.txt\n"
                                   f"echo '{CAPACITY}' >&2\nexit 1\n")
        first = execute_job(self._payload(repo, "T-1", str(failing)), self.tmp / "job-1")
        self.assertEqual(first["state"], "FAILED")
        self.assertEqual(sorted(first["wip"]["files"]), ["README.md", "added.txt"])
        self.assertTrue(first["worktree_removed"])   # the work is in the patch, not the folder
        self.assertEqual(loop_adapters.transient_error(first), CAPACITY)

        patch = (self.tmp / "job-1" / first["wip"]["patch"]).read_bytes()
        payload = self._payload(repo, "T-2", str(write_executable(self.tmp / "ok-agent", "#!/bin/sh\nexit 0\n")))
        payload["cleanup_worktree"] = False
        payload["resume"] = {"from_plan": "T-1", "base_sha": first["wip"]["base_sha"], "files": first["wip"]["files"],
                             "patch_b64": base64.b64encode(patch).decode(), "note_applied": "carried: {files}",
                             "note_unapplied": "not carried: {reason}"}
        second = execute_job(payload, self.tmp / "job-2")
        self.assertTrue(second["resume"]["applied"])
        worktree = Path(second["worktree"])
        self.assertEqual((worktree / "added.txt").read_text(), "new\n")
        self.assertIn("carried: README.md, added.txt", (self.tmp / "job-2" / "prompt.txt").read_text())

    def test_a_fix_on_another_harness_keeps_the_earlier_work_after_the_branch_moved(self):
        # 15 Dec 2026: seven attempts' work (up to 36 files) was dropped because the branch had
        # moved between the attempts; a refusal that held only the seeded decisions file then
        # replaced the earlier work the run carried
        repo = self._make_repo("repo-moved", "https://example.invalid/mirror.git")
        commit = ["git", "-C", str(repo), "-c", "user.email=a@b.c", "-c", "user.name=t", "commit", "-qam"]
        (repo / "lines.txt").write_text("".join(f"{n}\n" for n in range(1, 11)), encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "lines.txt"], check=True)
        subprocess.run([*commit, "lines"], check=True)
        seed = {"work/decisions.md": "decided\n"}
        failing = write_executable(self.tmp / "editing-agent",
                                   "#!/bin/sh\nsed -i 's/^2$/two/' lines.txt\necho mine > README.md\n"
                                   f"echo new > added.txt\necho '{CAPACITY}' >&2\nexit 1\n")
        payload = self._payload(repo, "M-1", str(failing))
        payload["seed_files"] = seed
        first = execute_job(payload, self.tmp / "job-m1")
        self.assertEqual(sorted(first["wip"]["files"]), ["README.md", "added.txt", "lines.txt"])

        # the branch moves on: one change merges cleanly, one conflicts
        (repo / "lines.txt").write_text((repo / "lines.txt").read_text().replace("9\n", "nine\n"), encoding="utf-8")
        (repo / "README.md").write_text("theirs\n", encoding="utf-8")
        subprocess.run([*commit, "moved"], check=True)
        refusing = write_executable(self.tmp / "refusing-agent", f"#!/bin/sh\necho '{CAPACITY}' >&2\nexit 1\n")
        second_payload = self._payload(repo, "M-2", str(refusing))
        second_payload.update(seed_files=seed, cleanup_worktree=False)
        patch = (self.tmp / "job-m1" / first["wip"]["patch"]).read_bytes()
        second_payload["resume"] = {"from_plan": "M-1", "base_sha": first["wip"]["base_sha"],
                                    "files": first["wip"]["files"], "patch_b64": base64.b64encode(patch).decode(),
                                    "note_applied": "carried: {files}", "note_unapplied": "not carried: {reason}",
                                    "note_conflicts": "settle {conflicts}; earlier work in {patch}"}
        second = execute_job(second_payload, self.tmp / "job-m2")
        self.assertTrue(second["resume"]["applied"])
        self.assertEqual(second["resume"]["conflicts"], ["README.md"])
        worktree = Path(second["worktree"])
        self.assertEqual((worktree / "lines.txt").read_text().split(), ["1", "two", *map(str, range(3, 9)), "nine", "10"])
        self.assertEqual((worktree / "added.txt").read_text(), "new\n")
        self.assertIn("<<<<<<<", (worktree / "README.md").read_text())
        self.assertIn(f"settle README.md; earlier work in {second['resume']['patch']}",
                      (self.tmp / "job-m2" / "prompt.txt").read_text())
        # refused at once, it still saves the merged earlier work, conflict marks and all
        self.assertEqual(sorted(second["wip"]["files"]), ["README.md", "added.txt", "lines.txt"])

        # a refusal that received only the seeded file saves nothing, so the run keeps the work it carries
        third_payload = self._payload(repo, "M-3", str(refusing))
        third_payload["seed_files"] = seed
        third = execute_job(third_payload, self.tmp / "job-m3")
        self.assertEqual((third["state"], third["wip"]), ("FAILED", None))

    def test_a_retried_fix_continues_the_earlier_conversation_in_its_new_worktree(self):
        repo = self._make_repo("repo-session", "https://example.invalid/mirror.git")
        store = self.tmp / "sessions"
        log = self.tmp / "argv.log"
        # a harness that keeps its conversation under the store, in a folder named after its cwd
        agent = write_executable(self.tmp / "keeping-agent", f"""#!/bin/sh
echo "$@" >> {log}
id=""; prev=""; for a in "$@"; do [ "$prev" = "--session-id" ] && id="$a"; prev="$a"; done
if [ -n "$id" ]; then
  dir={store}/$(pwd | sed 's/[^A-Za-z0-9]/-/g'); mkdir -p "$dir"; echo talk > "$dir/$id.jsonl"
  echo edited >> README.md; echo '{CAPACITY}' >&2; exit 1
fi
exit 0
""")
        payload = self._payload(repo, "S-1", str(agent))
        payload["agent"].update(session_store=str(store), session_args=["--session-id", "{session}"],
                                resume_args=["--resume", "{session}"])
        first = execute_job(payload, self.tmp / "job-s1")
        session = first["session"]
        self.assertFalse(session["resumed"])

        second_payload = self._payload(repo, "S-2", str(agent))
        second_payload["agent"].update(payload["agent"])
        second_payload["cleanup_worktree"] = False
        patch = (self.tmp / "job-s1" / first["wip"]["patch"]).read_bytes()
        second_payload["resume"] = {"from_plan": "S-1", "base_sha": first["wip"]["base_sha"],
                                    "files": first["wip"]["files"], "patch_b64": base64.b64encode(patch).decode(),
                                    "note_applied": "carried: {files}", "note_unapplied": "not carried",
                                    "session": session, "note_session": "Go on from where you stopped."}
        second = execute_job(second_payload, self.tmp / "job-s2")
        self.assertEqual(second["state"], "DONE")
        self.assertTrue(second["session"]["resumed"])
        self.assertIn(f"--resume {session['id']}", log.read_text().splitlines()[-1])
        moved = store / "".join(c if c.isalnum() else "-" for c in second["worktree"]) / f"{session['id']}.jsonl"
        self.assertEqual(moved.read_text(), "talk\n", "the conversation is found from the new worktree")
        prompt = (self.tmp / "job-s2" / "prompt.txt").read_text()
        self.assertTrue(prompt.startswith("Go on from where you stopped."))
        self.assertIn("carried: README.md", prompt)

    def test_a_process_the_agent_detached_ends_with_the_job(self):
        repo = self._make_repo("repo-sweep", "https://example.invalid/mirror.git")
        pid_file = self.tmp / "orphan.pid"
        agent = write_executable(self.tmp / "detaching-agent",
                                 f"#!/bin/sh\nsetsid sleep 300 > /dev/null 2>&1 < /dev/null &\necho $! > {pid_file}\nexit 0\n")
        result = execute_job(self._payload(repo, "T-3", str(agent)), self.tmp / "job-3")
        pid = int(pid_file.read_text())
        self.assertEqual([p["pid"] for p in result["cleanup"]["processes_stopped"]], [pid])
        self.assertFalse(_running(pid))

    def test_a_fixs_time_limit_stands_still_while_its_tests_wait_in_the_queue(self):
        # owner, 15 Dec 2026: "test are slow so make sure the fixers do not time up"
        repo = self._make_repo("repo-queue", "https://example.invalid/mirror.git")
        queue = self.tmp / "queue"
        queue.mkdir()
        queue_env = {"TESSALLITE_TEST_QUEUE_DIR": str(queue), "TEST_SLOTS": "1", "TEST_SLOT_POLL_SECONDS": "0.1",
                     "TESSALLITE_SHARED_ROOT": str(queue), "TESSALLITE_CLEO_DOCKER": str(queue / "no-cleo.sock")}
        go = queue / "go"
        holder = subprocess.Popen(["bash", str(SLOT), "narrow", "--label", "other fix", "--", "bash", "-c",
                                   f"while [ ! -e {go} ]; do sleep 0.05; done"],
                                  env={**os.environ, **queue_env}, cwd=queue, start_new_session=True)
        self.addCleanup(lambda: holder.poll() is None and os.killpg(holder.pid, signal.SIGKILL))
        end = time.monotonic() + 10
        while not test_queue.status(queue)["holding"] and time.monotonic() < end:
            time.sleep(0.05)
        self.assertTrue(test_queue.status(queue)["holding"])
        # the fix has two seconds; its own tests wait about four for the other fix's
        agent = write_executable(self.tmp / "testing-agent", f"#!/bin/sh\nbash {SLOT} narrow -- true\n")
        payload = self._payload(repo, "W-1", str(agent))
        payload["agent"].update(timeout_seconds=2, env=queue_env)
        release = threading.Timer(4, go.touch)
        release.start()
        self.addCleanup(release.cancel)
        with mock.patch.object(agents, "PAUSE_CHECK_SECONDS", 0.2):
            result = execute_job(payload, self.tmp / "job-w1")
        self.assertEqual(result["agent_exit_code"], 0)
        self.assertGreaterEqual(result["test_wait_seconds"], 2)
        # a marker left by a request that has gone does not stop the clock; a live one does
        git_dir = Path(subprocess.run(["git", "-C", str(repo), "rev-parse", "--absolute-git-dir"],
                                      capture_output=True, text=True, check=True).stdout.strip())
        mark = git_dir / "test-slot-waiting.1"
        mark.touch()
        self.assertFalse(worker._test_wait(str(repo))())
        with mark.open("rb") as handle:
            fcntl.flock(handle, fcntl.LOCK_SH)
            self.assertTrue(worker._test_wait(str(repo))())


class TestProviderErrorRetry(LoopCase):
    def test_a_provider_error_keeps_the_attempts_and_hands_the_work_on(self):
        driver = LoopDriver(self.coordinator)
        scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha="a" * 40)
        task = scenario_runs.claim(self.coordinator, "review")
        saved = {"plan_id": "P-1", "patch": str(self.tmp / "wip.patch"), "base_sha": "a" * 40, "files": ["x"]}
        driver._retry_transient(task, "agent exited with code 1", {"transient": CAPACITY, "wip": saved})
        run = scenario_runs.list_runs(self.coordinator, "default")[0]
        self.assertEqual(run["state"], "QUEUED")
        self.assertEqual(run["context"]["resume_from"], saved)
        self.assertNotIn(f"attempts:{task['event']}", run["context"])
        self.assertGreater(driver._cooldown[task["run_id"]] - time.monotonic(),
                           float(loop_adapters.settings()["retry_after_seconds"]))
        # a further refusal whose attempt saved nothing keeps the work the run carries
        driver._cooldown.clear()
        driver._retry_transient(scenario_runs.claim(self.coordinator, "review"), "refused", {"transient": CAPACITY})
        self.assertEqual(scenario_runs.list_runs(self.coordinator, "default")[0]["context"]["resume_from"], saved)
        # an ordinary failure does not carry the work on
        driver._cooldown.clear()
        driver._retry_or_fail(scenario_runs.claim(self.coordinator, "review"), "review timed out")
        self.assertIsNone(scenario_runs.list_runs(self.coordinator, "default")[0]["context"]["resume_from"])

    def test_a_rate_limit_above_a_teardown_trace_is_still_a_provider_error(self):
        # a rate limit, then asyncio teardown noise
        trace = ["Exception ignored in: <function BaseSubprocessTransport.__del__ at 0x7>",
                 "Traceback (most recent call last):"] + [f'  File "x.py", line {i}, in f' for i in range(12)] + [
                 "RuntimeError: Event loop is closed"]
        output = "\n".join(["[chatgpt] select_model: final model='GPT-6'",
                            "Error: Rate limit reached. Wait before trying again.", *trace])
        result = {"commands": [{"argv": ["<agent>"], "output": output}]}
        self.assertIn("Rate limit reached", loop_adapters.transient_error(result))
        crash = {"commands": [{"argv": ["<agent>"], "output": "\n".join(trace)}]}
        self.assertEqual(loop_adapters.transient_error(crash), "")   # a plain crash stays a failure

    def test_a_job_that_never_reached_its_machine_does_not_use_an_attempt(self):
        driver = LoopDriver(self.coordinator)
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha="a" * 40)
        task = scenario_runs.claim(self.coordinator, "review")
        job = {"id": "J1", "machine": "any", "agent": "fakeagent", "mode": "read", "repository": "default",
               "instructions": "Review the branch demo.", "purpose": "review"}
        plan_id = loop_adapters._start_plan(self.coordinator, "default", "Review the branch demo.", job)
        with self.coordinator._lock:   # what the coordinator records when delivery fails
            path = self.coordinator._write_result(plan_id, "J1", "localtest", "fakeagent", "BLOCKED",
                                                  "cannot deliver payload to alex: connection failed")
            self.coordinator.db.execute("UPDATE jobs SET state = 'BLOCKED', result_path = ? WHERE plan_id = ?",
                                        (path, plan_id))
            self.coordinator.db.commit()
        ok, evidence, _ = loop_adapters.collect_review(self.coordinator, plan_id)
        self.assertFalse(ok)
        self.assertTrue(evidence["machine_fault"])
        driver._retry_transient(task, evidence["error"], evidence)
        context = scenario_runs.get(self.coordinator, run["id"])["context"]
        self.assertNotIn(f"attempts:{task['event']}", context)
        self.assertNotIn(f"transient:{task['event']}", context, "the machine's fault uses none of the branch's retries")
        pause = driver._cooldown[task["run_id"]] - time.monotonic()
        self.assertLessEqual(pause, float(loop_adapters.settings()["machine_retry_after_seconds"]))
        self.assertEqual(loop_adapters.machine_error("agent exited with code 1"), "")   # a real failure stays one
        self.assertTrue(loop_adapters.machine_error("the worker process is gone and produced no result file"))

    def test_a_timed_out_fix_uses_an_attempt_but_hands_its_work_on(self):
        driver = LoopDriver(self.coordinator)
        scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha="a" * 40)
        task = scenario_runs.claim(self.coordinator, "review")
        saved = {"plan_id": "P-2", "patch": str(self.tmp / "wip.patch"), "base_sha": "a" * 40, "files": ["y"]}
        driver._retry_or_fail(task, "agent timed out", {"timed_out": True, "wip": saved})
        context = scenario_runs.list_runs(self.coordinator, "default")[0]["context"]
        self.assertEqual((context[f"attempts:{task['event']}"], context["resume_from"]), (1, saved))

    def test_a_fix_that_times_out_on_its_last_attempt_keeps_its_work_for_a_resume(self):
        driver = LoopDriver(self.coordinator)
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha="a" * 40)
        task = scenario_runs.claim(self.coordinator, "review")
        limit = int(loop_adapters.settings()["max_attempts"])
        task["context"][f"attempts:{task['event']}"] = limit - 1
        saved = {"plan_id": "P-3", "patch": str(self.tmp / "wip.patch"), "base_sha": "a" * 40, "files": ["y"]}
        driver._retry_or_fail(task, "agent timed out", {"timed_out": True, "wip": saved})
        stopped = scenario_runs.get(self.coordinator, run["id"])
        self.assertEqual((stopped["state"], stopped["context"]["resume_from"]), ("BLOCKED", saved))

        resumed = scenario_runs.resume(self.coordinator, "loop", "default", "demo")
        self.assertEqual((resumed["state"], resumed["event"]), ("QUEUED", task["event"]))
        self.assertNotIn(f"attempts:{task['event']}", resumed["context"])   # fresh attempts
        self.assertEqual(resumed["context"]["resume_from"], saved)

    def test_a_merge_stopped_on_its_last_attempt_resumes_with_its_resolved_files(self):
        # owner, 15 Dec 2026: lane M11-03's merge ran out of time three times holding 66 resolved files
        driver = LoopDriver(self.coordinator)
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha="a" * 40, start_event="merge")
        task = scenario_runs.claim(self.coordinator, "merger")
        saved = {"source_sha": "a" * 40, "start_sha": "b" * 40, "files": {"c.txt": str(self.tmp / "c.txt")}}
        scenario_runs.attach(self.coordinator, task["run_id"], task["claim_token"], {"merge_saved": saved})
        task["context"][f"attempts:{task['event']}"] = int(loop_adapters.settings()["max_attempts"]) - 1
        driver._retry_or_fail(task, "the Chief of Staff could not attend the merge (exit 124)")
        self.assertEqual(scenario_runs.get(self.coordinator, run["id"])["state"], "BLOCKED")

        resumed = scenario_runs.resume(self.coordinator, "loop", "default", "demo")
        self.assertEqual((resumed["state"], resumed["event"]), ("QUEUED", task["event"]))
        self.assertNotIn(f"attempts:{task['event']}", resumed["context"])   # fresh attempts
        self.assertEqual(resumed["context"]["merge_saved"], saved)

    def test_a_run_stopped_without_saved_work_is_not_resumed(self):
        driver = LoopDriver(self.coordinator)
        scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha="a" * 40)
        task = scenario_runs.claim(self.coordinator, "review")
        task["context"][f"attempts:{task['event']}"] = int(loop_adapters.settings()["max_attempts"]) - 1
        driver._retry_or_fail(task, "agent exited with code 1", {})
        self.assertIsNone(scenario_runs.resume(self.coordinator, "loop", "default", "demo"))

    def test_a_step_that_crashes_while_starting_goes_back_to_the_queue(self):
        from unittest import mock
        driver = LoopDriver(self.coordinator)
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha="a" * 40)
        task = scenario_runs.claim(self.coordinator, "review")
        with mock.patch.object(loop_adapters, "start_review", side_effect=KeyError("earlier")), \
                self.assertLogs("tessallite_bot.loop_driver", "ERROR"):
            driver._launch("gpt_bridge", task)
        self.assertEqual(scenario_runs.get(self.coordinator, run["id"])["state"], "QUEUED")
        self.assertNotIn(run["id"], driver._inflight)
        self.assertGreater(driver._cooldown[run["id"]], time.monotonic())   # not claimed again at once


class TestRecoveryKeepsBotsFree(LoopCase):
    def test_after_a_restart_a_review_does_not_hold_the_bot_of_an_earlier_fix(self):
        from unittest import mock
        scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha="a" * 40)
        task = scenario_runs.claim(self.coordinator, "review")
        scenario_runs.attach(self.coordinator, task["run_id"], task["claim_token"],
                             {"loop_plan": "P-9", "loop_plan_step": task["step_index"],
                              "loop_bot": "ada"})   # the review's own plan; the Bot is left by an earlier fix
        driver = LoopDriver(self.coordinator)
        with mock.patch.object(self.coordinator, "plan", return_value=object()):
            driver._recover()
        self.assertIn(task["run_id"], driver._inflight)
        self.assertEqual(driver.busy_bots(), set())

    def test_after_a_restart_a_plan_left_by_an_earlier_step_is_not_read_again(self):
        from unittest import mock
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha="a" * 40)
        review = scenario_runs.claim(self.coordinator, "review")
        scenario_runs.attach(self.coordinator, review["run_id"], review["claim_token"],
                             {"loop_plan": "P-7", "loop_plan_step": review["step_index"]})
        scenario_runs.complete(self.coordinator, review["run_id"], review["claim_token"], "reported", {"r": 1})
        decision = scenario_runs.claim(self.coordinator, "chief")   # the next step carries P-7 along
        self.assertEqual(decision["context"]["loop_plan"], "P-7")
        driver = LoopDriver(self.coordinator)
        with mock.patch.object(self.coordinator, "plan", return_value=object()):
            driver._recover()
        self.assertNotIn(run["id"], driver._inflight)   # released, decided again
        self.assertEqual(scenario_runs.get(self.coordinator, run["id"])["state"], "QUEUED")


class TestLeftWorktrees(ConfigDrivenTestCase):
    """Job worktrees never pile up: leftovers are saved and removed, root-owned files go through the
    cleanup image, and worktrees kept for unsaved work go after the retention."""
    _make_repo = test_orchestrator.TestWorkerRepositoryGuards._make_repo
    _base_payload = test_orchestrator.TestWorkerRepositoryGuards._payload
    _payload = TestWorkerCarriesAndCleans._payload

    @staticmethod
    def git(repo, *args) -> str:
        import subprocess
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout

    def docker(self, calls):
        import shutil
        import subprocess

        def run(*args):   # stands in for `docker run ... rm -rf /leftover/<name>` as root
            calls.append(args)
            target = Path(args[args.index("-v") + 1].split(":")[0]) / args[-1].rsplit("/", 1)[-1]
            subprocess.run(["chmod", "-R", "u+w", str(target)], check=False)
            shutil.rmtree(target)
            return 0, ""
        return run

    def test_a_finished_job_with_leftover_files_saves_them_and_its_worktree_goes(self):
        repo = self._make_repo("repo-left", "https://example.invalid/mirror.git")
        agent = write_executable(self.tmp / "messy-agent", "#!/bin/sh\necho output > test-run.log\nexit 0\n")
        result = execute_job(self._payload(repo, "T-4", str(agent)), self.tmp / "job-4")
        self.assertEqual(result["state"], "DONE")
        self.assertTrue(result["worktree_removed"])
        self.assertEqual(result["leftover_wip"]["files"], ["test-run.log"])
        self.assertTrue((self.tmp / "job-4" / result["leftover_wip"]["patch"]).is_file())
        self.assertFalse(Path(result["worktree"]).exists())

    def test_files_git_cannot_delete_go_through_the_cleanup_image_and_git_forgets_the_worktree(self):
        from unittest import mock
        from tessallite_bot import job_sweep
        repo = self._make_repo("repo-root", "https://example.invalid/mirror.git")
        # a folder the job's user cannot write, as a test container's root-owned output is
        agent = write_executable(self.tmp / "root-agent",
                                 "#!/bin/sh\nmkdir -p build && echo x > build/egg && chmod 555 build\nexit 0\n")
        payload = self._payload(repo, "T-5", str(agent))
        payload["worker"]["leftover_cleanup_image"] = "alpine:3.20"
        calls: list = []
        with mock.patch.object(job_sweep, "_docker", self.docker(calls)):
            result = execute_job(payload, self.tmp / "job-5")
        self.assertTrue(result["worktree_removed"], result.get("worktree_kept"))
        self.assertEqual(len(calls), 1)
        self.assertNotIn(result["worktree"], self.git(repo, "worktree", "list"))
        payload["worker"]["leftover_cleanup_image"] = ""
        payload["plan_id"] = "T-6"
        kept = execute_job(payload, self.tmp / "job-6")
        self.assertFalse(kept["worktree_removed"])
        self.assertIn("set [worker] leftover_cleanup_image", kept["worktree_kept"])
        __import__("subprocess").run(["chmod", "-R", "u+w", kept["worktree"]], check=False)   # tmp cleanup

    def test_a_worktree_git_still_holds_for_its_work_is_not_removed_without_release(self):
        from tessallite_bot import job_sweep
        folder = self.tmp / "known"
        (self.tmp / "meta").mkdir()
        folder.mkdir()
        (folder / ".git").write_text(f"gitdir: {self.tmp / 'meta'}\n")
        self.assertFalse(job_sweep.remove_left_worktree(str(self.tmp), str(folder), "alpine:3.20")["removed"])
        self.assertTrue(folder.exists())

    def test_worktrees_kept_past_the_retention_are_swept_and_the_current_one_never(self):
        import os
        from unittest import mock
        from tessallite_bot import job_sweep
        repo = self._make_repo("repo-sweep-kept", "https://example.invalid/mirror.git")
        space, jobs = self.tmp / "space", self.tmp / "state" / "jobs"
        for name in ("P-1_J1", "P-2_J1", "P-3_J1"):
            self.git(repo, "worktree", "add", "--detach", str(space / name))
        (jobs / "P-1" / "J1").mkdir(parents=True)
        (jobs / "P-1" / "J1" / "result.json").write_text("{}")
        old = time.time() - 72 * 3600
        os.utime(jobs / "P-1" / "J1" / "result.json", (old, old))   # ended three days ago
        os.utime(space / "P-3_J1", (old, old))                       # no result: left by a crash
        with mock.patch.object(job_sweep, "_docker", self.docker([])):
            swept = job_sweep.sweep_kept_worktrees(repo, str(space), str(jobs), 48, "alpine:3.20",
                                                   current=str(space / "P-3_J1"))
        self.assertEqual(swept, ["P-1_J1"])
        self.assertTrue((space / "P-2_J1").exists(), "recent: kept")
        self.assertTrue((space / "P-3_J1").exists(), "the job about to run")
        self.assertEqual(job_sweep.sweep_kept_worktrees(repo, str(space), str(jobs), 0, "", ""), [])


USAGE_LIMIT = ("ERROR: You’ve hit your usage limit. Visit https://chatgpt.com/settings/usage to purchase "
               "more credits or try again at Nov 2nd, 2099 6:04 AM.")


class TestProviderLimitWithAResetTime(LoopCase):
    def test_the_reset_time_is_read_from_the_message(self):
        moment = loop_adapters.retry_at(USAGE_LIMIT)
        self.assertEqual((moment.year, moment.month, moment.day, moment.hour, moment.minute), (2099, 11, 2, 6, 4))
        self.assertIsNone(loop_adapters.retry_at("Rate limit reached. Wait before trying again."))

    def test_a_run_is_held_until_the_limit_ends_without_using_a_retry(self):
        driver = LoopDriver(self.coordinator)
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha="a" * 40)
        task = scenario_runs.claim(self.coordinator, "review")
        until = loop_adapters.retry_at(USAGE_LIMIT).isoformat()
        driver._retry_transient(task, "usage limit", {"transient": USAGE_LIMIT, "retry_at": until})
        context = scenario_runs.get(self.coordinator, run["id"])["context"]
        self.assertEqual(context["hold_until"], until)
        self.assertNotIn(f"transient:{task['event']}", context)
        driver._cooldown.clear()   # as after a restart: the hold on the run still applies
        self.assertIsNone(scenario_runs.claim(self.coordinator, "review", accept=driver._acceptor("gpt_bridge")))

    def test_the_chief_of_staff_running_out_of_quota_is_a_provider_error(self):
        from unittest import mock
        from types import SimpleNamespace
        report = self.tmp / "report.md"
        report.write_text("- [HIGH] F1: a.py:1 - Broken. Why.\nREVIEW_SEVERITIES: CRITICAL=0 HIGH=1 MEDIUM=0 LOW=0\n")
        scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha="a" * 40, start_event="assess",
                              context={"report_path": str(report)})
        task = scenario_runs.claim(self.coordinator, "chief")

        def refused(agent, context, cwd, env=None, grace_seconds=None):
            Path(context.log_file).write_text("[stderr] hook: SessionStart\n[stderr] " + USAGE_LIMIT + "\n")
            return SimpleNamespace(exit_code=1, timed_out=False, message="", stdout="", stderr=USAGE_LIMIT)

        with mock.patch.object(harness_limits, "run_agent", refused):
            with self.assertRaises(loop_adapters.ProviderError) as caught:
                loop_adapters.decide(self.coordinator, task)
        self.assertIn("usage limit", caught.exception.line)

    def test_a_decision_is_bound_by_the_branchs_review_only_while_it_stands(self):
        from unittest import mock
        from types import SimpleNamespace
        prompts = []

        def chief(agent, context, cwd, env=None, grace_seconds=None):
            prompts.append(Path(context.prompt_file).read_text())
            return SimpleNamespace(exit_code=0, timed_out=False, message='{"outcome": "ready", "reason": "fine"}')

        def decide():
            run = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha="a" * 40, start_event="assess")
            task = scenario_runs.claim(self.coordinator, "chief")
            with mock.patch.object(harness_limits, "run_agent", chief):
                outcome, evidence = loop_adapters.decide(self.coordinator, task)
            self.coordinator.db.execute("UPDATE scenario_runs SET state = 'DONE' WHERE id = ?", (run["id"],))
            return run["id"], outcome, evidence

        def history(run_id, tool, outcome, evidence):
            self.coordinator.db.execute(
                "INSERT INTO scenario_history (run_id, utc, event, tool, outcome, next_event, evidence_json) "
                "VALUES (?,?,?,?,?,?,?)", (run_id, "now", "step", tool, outcome, "next", json.dumps(evidence)))
            self.coordinator.db.commit()

        first, outcome, _ = decide()   # no review in the routine: the Chief decides by the step
        self.assertEqual(outcome, "ready")
        self.assertIn("No review of this branch stands", prompts[-1])
        report = self.tmp / "report.md"
        report.write_text("- [HIGH] F1: a.py:1 - Broken. Why.\nREVIEW_SEVERITIES: CRITICAL=0 HIGH=1 MEDIUM=0 LOW=0\n")
        history(first, "review", "reported", {"report": str(report), "counts": {"HIGH": 1}})
        _, outcome, evidence = decide()   # an earlier run's review stands: its HIGH finding binds
        self.assertEqual((outcome, evidence["carried"]["report_path"]), ("needs_fix", str(report)))
        history(first, "fixer", "pushed", {})
        _, outcome, _ = decide()   # a fix pushed since: that review no longer stands
        self.assertEqual(outcome, "ready")

class TestPolicyDecidesWhenTheChiefIsUnavailable(LoopCase):
    def _decide(self, report_text: str, start: str = "assess", branch: str = "demo"):
        from unittest import mock
        report = self.tmp / f"report-{branch}.md"
        report.write_text(report_text)
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", branch, sha="a" * 40, start_event=start,
                                    context={"report_path": str(report)})
        task = scenario_runs.claim(self.coordinator, "chief")
        driver = LoopDriver(self.coordinator)

        def refused(coordinator, task):
            raise loop_adapters.ProviderError(USAGE_LIMIT)

        with mock.patch.object(loop_adapters, "decide", refused):
            driver._run_threaded("chief_of_staff", task)
        return scenario_runs.get(self.coordinator, run["id"])

    def test_findings_the_rules_settle_are_decided_by_them(self):
        clean = self._decide("- [MEDIUM] F1: a.py:1 - Minor. Why.\n", branch="ok-branch")
        self.assertEqual(clean["event"], "merge")                     # approved: no blocking finding
        broken = self._decide("- [HIGH] F1: a.py:1 - Broken. Why.\n", branch="bad-branch")
        self.assertEqual(broken["event"], "fix")
        self.assertEqual(broken["context"]["decision"]["decided_by"], "policy")

    def test_a_decision_that_needs_judgment_waits_for_the_chief_of_staff(self):
        # the integration branch with minor findings: trust needs none, so only a waiver could pass it
        held = self._decide("- [MEDIUM] F1: a.py:1 - Minor. Why.\n", start="integration_assess",
                            branch="loop-integration")
        self.assertEqual((held["state"], held["event"]), ("QUEUED", "integration_assess"))
        self.assertTrue(held["context"]["hold_until"])


class TestJobScratch(ConfigDrivenTestCase):
    """Each job keeps its temporary files in a scratch folder of its own, gone when the job ends."""
    _make_repo = test_orchestrator.TestWorkerRepositoryGuards._make_repo
    _base_payload = test_orchestrator.TestWorkerRepositoryGuards._payload
    _payload = TestWorkerCarriesAndCleans._payload

    def test_the_agent_is_told_its_scratch_folder_its_temp_files_go_there_and_it_is_removed(self):
        from tessallite_bot import roles
        repo = self._make_repo("repo-scratch", "https://example.invalid/mirror.git")
        seen = self.tmp / "seen.txt"
        agent = write_executable(self.tmp / "scratch-agent",
                                 f"#!/bin/sh\necho \"$TMPDIR\" > {seen}\nmkdir -p \"$TMPDIR/cache\"\n"
                                 "head -c 1000 /dev/zero > \"$TMPDIR/cache/blob\"\nexit 0\n")
        payload = self._payload(repo, "T-7", str(agent))
        payload["scratch_note"] = roles.scratch_note()
        result = execute_job(payload, self.tmp / "job-7")
        self.assertEqual(seen.read_text().strip(), str(Path(result["scratch"], "tmp")))
        self.assertIn(result["scratch"], (self.tmp / "job-7" / "prompt.txt").read_text())
        self.assertTrue(result["scratch_removed"])
        self.assertFalse(Path(result["scratch"]).exists())

    def test_every_job_agent_is_told_to_work_alone(self):
        from tessallite_bot import roles
        repo = self._make_repo("repo-alone", "https://example.invalid/mirror.git")
        agent = write_executable(self.tmp / "alone-agent", "#!/bin/sh\nexit 0\n")
        payload = self._payload(repo, "T-8", str(agent))
        payload["agent_rules"] = roles.agent_rules()
        execute_job(payload, self.tmp / "job-8")
        self.assertIn(roles.agent_rules(), (self.tmp / "job-8" / "prompt.txt").read_text())

    def test_an_agent_given_only_the_task_gets_no_working_rules(self):
        # the GPT review page fixes nothing in a worktree; the rules read as a request to fix
        from tessallite_bot import roles
        repo = self._make_repo("repo-review", "https://example.invalid/mirror.git")
        agent = write_executable(self.tmp / "review-agent", "#!/bin/sh\nexit 0\n")
        payload = self._payload(repo, "T-9", str(agent))
        payload["agent_rules"] = roles.agent_rules()
        payload["agent"]["prompt_content"] = "task"
        payload["instructions"] = "Review the commit."
        execute_job(payload, self.tmp / "job-9")
        prompt = (self.tmp / "job-9" / "prompt.txt").read_text()
        self.assertIn("Review the commit.", prompt)
        self.assertNotIn(roles.agent_rules(), prompt)

    def test_ending_a_job_leaves_another_run_of_the_same_job_id_alone(self):
        import os
        import subprocess
        import sys
        from tessallite_bot import job_sweep
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                                 env={**os.environ, job_sweep.MARKER: "T-7:J1"})
        self.addCleanup(other.kill)
        repo = self._make_repo("repo-other-run", "https://example.invalid/mirror.git")
        agent = write_executable(self.tmp / "quick-agent", "#!/bin/sh\nexit 0\n")
        execute_job(self._payload(repo, "T-7", str(agent)), self.tmp / "job-other-run")
        self.assertIsNone(other.poll(), "a run with the same plan and job id was stopped")

    def test_a_stale_scratch_entry_is_swept_and_a_recent_one_kept(self):
        import os
        from tessallite_bot import job_sweep
        space = self.tmp / "space"
        old, new = space / "scratch" / "faza3-old", space / "scratch" / "P-9_J1"
        for folder in (old, new):
            (folder / "tmp").mkdir(parents=True)
            (folder / "tmp" / "f").write_text("x")
        past = time.time() - 72 * 3600
        for item in (old / "tmp" / "f", old / "tmp", old):
            os.utime(item, (past, past))
        swept = job_sweep.sweep_kept_worktrees(str(self.tmp), str(space), str(self.tmp / "jobs"), 48, "", "")
        self.assertEqual(swept, ["scratch/faza3-old"])
        self.assertTrue(new.exists())

    def test_job_folders_unchanged_past_the_retention_go_at_the_next_job_once_a_day(self):
        # owner, 21 Dec 2026: keep 7 days; finished plans' folders (4 GB) had filled VM 1's disk
        import os
        jobs = self.tmp / "jobs"   # the controller's layout: <state>/jobs/<plan>/<job>
        past = time.time() - 8 * 86400

        def job_folder(root: Path, plan: str, recent_log: bool = False) -> None:
            folder = root / plan / "J1"
            folder.mkdir(parents=True)
            (folder / "result.json").write_text("{}")
            for item in (folder / "result.json", folder, folder.parent):
                os.utime(item, (past, past))
            if recent_log:
                (folder / "agent.log").write_text("still writing")

        job_folder(jobs, "T-20261201-001")
        job_folder(jobs, "T-20261201-002", recent_log=True)
        job_folder(jobs, "notes")   # not a plan's folder: never swept
        repo = self._make_repo("repo-retention", "https://example.invalid/mirror.git")
        agent = write_executable(self.tmp / "retention-agent", "#!/bin/sh\nexit 0\n")
        payload = self._payload(repo, "T-20261221-005", str(agent))
        payload["worker"]["folder_retention_days"] = 7
        result = execute_job(payload, jobs / "T-20261221-005" / "J1")
        self.assertEqual(result["swept_job_folders"], 1)
        self.assertEqual(sorted(p.name for p in jobs.iterdir() if p.is_dir()),
                         ["T-20261201-002", "T-20261221-005", "notes"])
        job_folder(jobs, "T-20261201-003")   # old already, but the day's pass has run
        later = execute_job({**payload, "plan_id": "T-20261221-006"}, jobs / "T-20261221-006" / "J1")
        self.assertNotIn("swept_job_folders", later)
        self.assertTrue((jobs / "T-20261201-003").exists())
        # a job run outside that layout (worker.py --job-dir by hand) removes nothing around it
        elsewhere = self.tmp / "elsewhere"
        job_folder(elsewhere, "T-20261201-004")
        apart = execute_job({**payload, "plan_id": "T-20261221-007"}, elsewhere / "T-20261221-007" / "J1")
        self.assertNotIn("swept_job_folders", apart)
        self.assertTrue((elsewhere / "T-20261201-004").exists())


class TestPlanFolderRetention(LoopCase):
    """Finished plans' folders on the controller go after the retention, once a day."""

    def test_a_finished_plan_no_unfinished_run_names_goes_and_every_other_folder_stays(self):
        import os
        from tessallite_bot import plan_retention
        db = self.coordinator.db
        root = self.coordinator.config.paths.plans_dir
        past = time.time() - 8 * 86400
        p = self.coordinator.config.validation.plan_id_prefix + "-20261201-"
        plans = {p + "001": "DONE", p + "002": "RUNNING", p + "003": "DONE",
                 p + "004": "STOPPED", p + "005": "DONE", p + "006": "DONE"}
        for plan, state in plans.items():
            db.execute("INSERT INTO plans (id, revision, raw_plan_path, state, created_utc) VALUES (?,1,'',?,'')",
                       (plan, state))
        db.execute("INSERT INTO jobs (id, plan_id, machine, agent, mode, depends_on_json, state) "
                   "VALUES (?, ?, 'm', 'a', 'code', '[]', 'RUNNING')", (p + "003-J1", p + "003"))
        for state, named in (("STOPPED", p + "004"), ("DONE", p + "005")):
            db.execute("INSERT INTO scenario_runs (scenario, project, subject, state, event, context_json, "
                       "snapshot_json, created_utc, updated_utc) VALUES ('loop', 'default', ?, ?, 'fix', ?, '{}', '', '')",
                       (f"lane-{named[-1]}", state, json.dumps({"resume_from": {"plan_id": named}})))
        db.commit()
        # 007: a folder whose plan record is gone; "other": not a plan's folder, never swept
        for plan in [*plans, p + "007", "other"]:
            report = root / plan / "reviews" / "J1" / "report.md"
            report.parent.mkdir(parents=True)
            report.write_text("findings")
            if plan != p + "006":   # 006 changed today
                for item in (report, report.parent, report.parent.parent, root / plan):
                    os.utime(item, (past, past))
        removed = plan_retention.sweep(self.coordinator)
        # 002 still runs, 003 has a running job, 004's saved work goes to the run's next attempt
        self.assertEqual(removed, [p + "001", p + "005", p + "007"])
        self.assertEqual(sorted(f.name for f in root.iterdir() if f.is_dir()),
                         [p + "002", p + "003", p + "004", p + "006", "other"])
        self.assertIsNone(plan_retention.sweep(self.coordinator), "one pass a day")


class TestConversationHandOn(LoopCase):
    def test_the_conversation_goes_on_only_on_the_same_machine_and_harness(self):
        saved = {"plan_id": "P-1", "patch": None, "files": [], "session": {"id": "s1", "workdir": "/w"},
                 "machine": "faza3", "agent": "claude"}
        cfg = loop_adapters.settings()
        for machine, agent, kept in (("faza3", "claude", True), ("jonny", "claude", False), ("faza3", "codex", False)):
            plan = f"P-{machine}-{agent}"
            loop_adapters._hand_on(self.coordinator, plan, saved, cfg, machine=machine, agent=agent)
            path = self.coordinator.plan_dir(plan) / "J1" / "resume.json"
            self.assertEqual(path.is_file(), kept, (machine, agent))


class TestSoftwareTestRun(LoopCase):
    """The fixer names its tests; software runs them before the review, and a failure goes to a
    fixer without a review (owner, 6 Dec 2026)."""

    def collect(self, message: str, state: str = "DONE"):
        from types import SimpleNamespace
        from unittest import mock
        from tessallite_bot import issue_hub
        job = SimpleNamespace(id="P-t:J1", short_id="J1", purpose="test", state=state, machine="faza3")
        task = {"project": "default", "branch": "lane/x", "context": {"head_sha": "a" * 40}}
        with mock.patch.object(self.coordinator, "plan", lambda _id: SimpleNamespace(id="P-t", state=state, jobs=[job])), \
                mock.patch.object(self.coordinator, "job_result", lambda _job: {"agent_message": message}), \
                mock.patch.object(issue_hub, "register_report", return_value=({"F1": "Bug-1"}, "")) as hub:
            verdict, evidence, facts = loop_adapters.collect_tests(self.coordinator, "P-t", task)
        return verdict, evidence, facts, hub

    def test_a_failed_run_is_the_rounds_report_with_one_blocking_finding(self):
        from tessallite_bot import issue_hub
        verdict, evidence, facts, hub = self.collect("LANE-TESTS: failed\nFAILING: tests/unit/test_a.py\n"
                                                     "- shared (tests/unit/test_a.py): exit 1 in 30s\nE assert 1 == 2")
        self.assertEqual(verdict, "failed")
        self.assertEqual(facts["counts"], {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 0, "LOW": 0})
        self.assertEqual(facts["hub_records"], {"F1": "Bug-1"})
        hub.assert_called_once()
        findings = issue_hub.parse(Path(facts["report_path"]).read_text())
        self.assertEqual([(f.severity.upper(), f.location) for f in findings], [("HIGH", "tests/unit/test_a.py")])
        self.assertIn("assert 1 == 2", findings[0].explanation)

    def test_a_passing_run_or_one_that_could_not_run_lets_the_review_go_ahead(self):
        for message, state, said in (("LANE-TESTS: passed\n- shared: exit 0 in 20s", "DONE", "passed"),
                                     ("", "BLOCKED", "not run")):
            verdict, evidence, facts, hub = self.collect(message, state)
            self.assertEqual((verdict, facts), (said, {}))
            hub.assert_not_called()

    def test_named_and_temporary_tests_go_to_the_test_plan(self):
        from unittest import mock
        message = ("Done.\nTESTS: query-router tests/test_a.py  tests/tmp_probe.py\nTESTS: none - docs only\n"
                   "TESTS: nonsense x.py\n```lane-test tessallite/services/query-router/tests/tmp_probe.py\n"
                   "def test_probe():\n    assert True\n```\n```lane-test ../outside.py\nx = 1\n```\n")
        tests = loop_adapters.fixer_tests(message)
        self.assertEqual(tests["lane_tests"], [{"job": "query-router", "paths": "tests/test_a.py tests/tmp_probe.py"}])
        self.assertEqual([t["path"] for t in tests["lane_temp_tests"]],
                         ["tessallite/services/query-router/tests/tmp_probe.py"], "a path leaving the repository is refused")
        task = {"branch": "lane/x", "project": "default", "context": tests}
        real = loop_adapters.settings()
        with mock.patch.object(loop_adapters.loop_git, "local_checkout"), mock.patch.object(loop_adapters.loop_git, "fetch"), \
                mock.patch.object(loop_adapters.loop_git, "remote_sha", return_value="b" * 40), \
                mock.patch.object(loop_adapters, "settings", lambda: {**real, "lane_tests_agent": "fakeagent"}):
            # the real planner: it refuses a writing job on a branch its plan text does not name
            plan_id, facts = loop_adapters.start_tests(self.coordinator, task)
        self.assertEqual(facts, {"head_sha": "b" * 40, "tests_base": None}, "no scenario: no base to compare with")
        plan = self.coordinator.plan(plan_id)
        job = plan.jobs[0]
        self.assertEqual((job.purpose, job.branch), ("test", "lane/x"))
        prompt = self.coordinator._build_prompt(plan, job, self.coordinator.plan_workplan_path(plan).read_text(encoding="utf-8"))
        self.assertEqual(prompt.count("JOB query-router"), 1, "the worker does not send the tests twice")
        self.assertEqual([l for l in self.coordinator._job_instructions(plan, job).splitlines()[1:]], [
            "JOB query-router tests/test_a.py tests/tmp_probe.py",
            "FILE tessallite/services/query-router/tests/tmp_probe.py", "def test_probe():", "    assert True",
            "END FILE tessallite/services/query-router/tests/tmp_probe.py"])
        self.assertIsNone(loop_adapters.named_tests("Done, no tests named."))
        self.assertFalse(loop_adapters.tests_due({"context": {"lane_tests": None}}))

        # owner, 14 Dec 2026: the fixer ran its narrow tests before pushing; the loop does not run
        # them again and runs only the wider run it requested
        ran = message + "TESTS-RUN: passed\nWIDER-TESTS: gateway, nonsense\n"
        tests = loop_adapters.fixer_tests(ran)
        self.assertEqual((tests["lane_tests"], tests["lane_temp_tests"], tests["lane_wider_tests"], tests["fixer_ran_tests"]),
                         (None, [], ["gateway"], True))
        self.assertFalse(loop_adapters.tests_due({"context": loop_adapters.fixer_tests(message + "TESTS-RUN: passed\n"
                                                                                       "WIDER-TESTS: none\n")}))
        cases = ((tests, ["SUITE gateway"]),
                 ({**loop_adapters.fixer_tests(message), "lane_wider_tests": ["query-router"], "lane_temp_tests": []},
                  ["SUITE query-router"]),   # the whole suite holds the narrow tests the fixer could not run
                 (loop_adapters.fixer_tests(ran + "WIDER-TESTS: gate\n"), ["GATE"]))
        for context, spec in cases:
            self.assertTrue(loop_adapters.tests_due({"context": context}))
            with mock.patch.object(loop_adapters.loop_git, "local_checkout"), mock.patch.object(loop_adapters.loop_git, "fetch"), \
                    mock.patch.object(loop_adapters.loop_git, "remote_sha", return_value="b" * 40), \
                    mock.patch.object(loop_adapters, "settings", lambda: {**real, "lane_tests_agent": "fakeagent"}):
                plan_id, _ = loop_adapters.start_tests(self.coordinator, {**task, "context": context})
            plan = self.coordinator.plan(plan_id)
            self.assertEqual(self.coordinator._job_instructions(plan, plan.jobs[0]).splitlines()[1:], spec)
        # the review is told who ran which tests on the commit it reviews
        note = loop_adapters._tests_note({"context": {**tests, "head_sha": "b" * 40, "lane_tests_result":
                                                      {"verdict": "passed", "sha": "b" * 40}}}, "b" * 40)
        texts = real["prompts"]
        self.assertEqual(note, texts["tests_by_fixer"] + "  " + texts["tests_passed"])
        self.assertEqual(loop_adapters._tests_note({"context": {**tests, "head_sha": "b" * 40}}, "c" * 40), "",
                         "a later commit is not the one the fixer tested")

    def test_the_test_run_knows_the_base_and_the_review_hears_of_failures_the_base_has_too(self):
        # 15 Dec 2026: four lanes went round fix and test for hours on failures integration-work had
        # too; the run compares each failure with the base (deploy/oracle-vm1/lane-tests)
        from unittest import mock
        real = loop_adapters.settings()
        task = {"branch": "lane/x", "project": "default", "scenario": "loop",
                "context": loop_adapters.fixer_tests("TESTS-RUN: passed\nWIDER-TESTS: query-router\n")}
        with mock.patch.object(loop_adapters.loop_git, "local_checkout", return_value="/repo"), \
                mock.patch.object(loop_adapters.loop_git, "fetch"), \
                mock.patch.object(loop_adapters.loop_git, "remote_sha", return_value="b" * 40), \
                mock.patch.object(loop_adapters.loop_git, "_git", return_value=(0, "c" * 40)) as git, \
                mock.patch.object(loop_adapters, "settings", lambda: {**real, "lane_tests_agent": "fakeagent"}):
            plan_id, facts = loop_adapters.start_tests(self.coordinator, task)
        integration = self.coordinator.config.scenarios["loop"].integration_branch
        git.assert_called_once_with("/repo", "merge-base", "b" * 40, f"refs/remotes/origin/{integration}")
        self.assertEqual(facts, {"head_sha": "b" * 40, "tests_base": "c" * 40})
        plan = self.coordinator.plan(plan_id)
        self.assertEqual(self.coordinator._job_instructions(plan, plan.jobs[0]).splitlines()[1:],
                         ["SUITE query-router", "BASE " + "c" * 40])

        verdict, evidence, facts, hub = self.collect("LANE-TESTS: passed\n- query-router (whole suite): exit 1 in 30s\n"
                                                     "OLDER: tests/test_split.py::test_cte[cte]\n")
        self.assertEqual((verdict, evidence["older_failures"]), ("passed", ["tests/test_split.py::test_cte[cte]"]))
        hub.assert_not_called()
        note = loop_adapters._tests_note({"context": {"lane_tests_result": {
            "verdict": "passed", "sha": "b" * 40, "older": evidence["older_failures"], "base": "c" * 40}}}, "b" * 40)
        self.assertEqual(note, real["prompts"]["tests_passed"] + "  " + real["prompts"]["tests_older"].format(
            base="c" * 40, tests="- tests/test_split.py::test_cte[cte]"))

    def test_tests_start_while_the_reviewer_is_busy_and_no_second_review_does(self):
        # 11 Dec 2026: a branch's tests started a median 3.5 hours after its push, only when it
        # reached the front of the review queue
        from unittest import mock
        driver = LoopDriver(self.coordinator)
        driver._inflight[0] = {"tool": "review", "run_id": 0}   # a review is running
        self.assertEqual(driver._capacity("gpt_bridge"), 0)
        ready = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo-ready", sha="a" * 40, context={})
        pushed = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo-pushed", sha="a" * 40,
                                       context={"lane_tests": [{"job": "shared", "paths": "tests/unit/test_a.py"}]})
        with mock.patch.object(loop_adapters, "start_tests", return_value=("P-T", {"head_sha": "a" * 40})) as tests, \
                mock.patch.object(loop_adapters, "start_review") as review:
            driver._start_new(frozenset({"gpt_bridge"}))
        self.assertEqual([c.args[1]["branch"] for c in tests.call_args_list], ["demo-pushed"])
        review.assert_not_called()
        self.assertEqual(scenario_runs.get(self.coordinator, ready["id"])["state"], "QUEUED", "it waits for the reviewer")
        self.assertEqual(scenario_runs.get(self.coordinator, pushed["id"])["state"], "RUNNING")

    def test_the_review_starts_only_after_the_tests_pass_and_a_failure_skips_it(self):
        from types import SimpleNamespace
        from unittest import mock
        driver = LoopDriver(self.coordinator)
        named = [{"job": "shared", "paths": "tests/unit/test_a.py"}]
        for verdict in ("failed", "passed"):
            scenario_runs.enqueue(self.coordinator, "loop", "default", f"demo-{verdict}", sha="a" * 40,
                                  context={"lane_tests": named})
            task = scenario_runs.claim(self.coordinator, "review")
            event = task["event"]
            with mock.patch.object(loop_adapters, "start_tests", return_value=("P-T", {"head_sha": "a" * 40})), \
                    mock.patch.object(loop_adapters, "start_review") as review:
                driver._launch("gpt_bridge", task)
            review.assert_not_called()
            self.assertEqual(driver._capacity("gpt_bridge"), 1, "the test run leaves the review slot free")
            report = {"report_path": "r.md", "counts": {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 0, "LOW": 0}}
            # a passed run may name failures the base has too; the review step gets them
            older = {} if verdict == "failed" else {"older_failures": ["tests/t.py::t"], "tests_base": "c" * 40}
            outcome = (verdict, {"plan_id": "P-T", "tests_sha": "a" * 40, **older},
                       report if verdict == "failed" else {})
            with mock.patch.object(self.coordinator, "plan", return_value=SimpleNamespace(state="DONE", jobs=[])), \
                    mock.patch.object(loop_adapters, "collect_tests", return_value=outcome):
                driver._poll()
            run = scenario_runs.get(self.coordinator, task["run_id"])
            self.assertIsNone(run["context"]["lane_tests"])
            if verdict == "passed":
                self.assertEqual((run["state"], run["event"]), ("QUEUED", event), "back to its review step")
                result = run["context"]["lane_tests_result"]
                self.assertEqual((result["older"], result["base"]), (["tests/t.py::t"], "c" * 40))
                again = scenario_runs.claim(self.coordinator, "review")
                with mock.patch.object(loop_adapters, "start_tests") as tests, \
                        mock.patch.object(loop_adapters, "start_review", return_value=("P-R", {"head_sha": "a" * 40})) as review:
                    driver._launch("gpt_bridge", again)
                tests.assert_not_called()
                review.assert_called_once()
            else:
                self.assertNotEqual(run["event"], event, "the failure is the round's report: no review")
                self.assertEqual(run["context"]["counts"]["HIGH"], 1)
