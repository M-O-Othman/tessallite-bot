"""The test queue (Deploy machine and cleo): the test-slot script and the board's reading of it (Q8 A, Q10)."""
from __future__ import annotations

import os
import signal
import socket
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from tessallite_bot import test_queue

SCRIPT = Path(__file__).resolve().parents[3] / "deploy" / "oracle-vm1" / "test-slot"


@unittest.skipUnless(shutil.which("flock") and shutil.which("bash"), "needs bash and flock")
class TestQueue(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="test-queue-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        # cleo is off, and so is this machine's own Docker: a stopped run looks for its containers
        # (stop_containers), and on 15 Dec 2026 that scan of the host's 18 running containers took
        # longer than the test's 10-second wait for the stop. The live test-slot.env is not read:
        # its NARROW_ON_DEPLOY made where a run goes depend on this machine's free disk (16 Dec 2026)
        env = {k: v for k, v in os.environ.items() if k != "DOCKER_CONTEXT"}
        self.env = {**env, "TESSALLITE_TEST_QUEUE_DIR": str(self.dir), "TEST_SLOTS": "1",
                    "TEST_SLOT_SETTINGS": str(self.dir / "no-test-slot.env"),
                    "TEST_SLOT_POLL_SECONDS": "0.1", "TESSALLITE_SHARED_ROOT": str(self.dir),
                    "TESSALLITE_CLEO_DOCKER": str(self.dir / "no-cleo.sock"),
                    "DOCKER_HOST": f"unix://{self.dir / 'no-docker.sock'}"}
        self.procs = []

    def tearDown(self):
        for proc in self.procs:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()

    def start(self, kind: str, label: str, release: Path, cwd: Path | None = None) -> subprocess.Popen:
        # the command runs until its release file appears
        command = f"while [ ! -e {release} ]; do sleep 0.05; done"
        proc = subprocess.Popen(["bash", str(SCRIPT), kind, "--label", label, "--", "bash", "-c", command],
                                env=self.env, cwd=cwd or self.dir, start_new_session=True)
        self.procs.append(proc)
        return proc

    def until(self, check, seconds: float = 10.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            value = check()
            if value:
                return value
            time.sleep(0.05)
        self.fail("the queue did not reach the expected state")

    def labels(self):
        seen = test_queue.status(self.dir)
        return [r["label"] for r in seen["holding"]], [r["label"] for r in seen["waiting"]]

    def test_commands_take_turns_and_a_full_run_waits_for_the_machine_to_be_free(self):
        first = self.start("narrow", "lane-a tests", self.dir / "go-a")
        self.until(lambda: self.labels() == (["lane-a tests"], []))
        self.start("full", "lane-b full gate", self.dir / "go-b")
        self.until(lambda: self.labels() == (["lane-a tests"], ["lane-b full gate"]))
        (self.dir / "go-a").touch()
        self.assertEqual(first.wait(10), 0)
        self.until(lambda: self.labels() == (["lane-b full gate"], []))

    def test_a_merges_run_goes_ahead_of_runs_that_waited_longer(self):
        # owner, 15 Dec 2026: "merges first"; a merge's tests waited behind the fixers' on cleo while
        # every lane ready to merge waited for it.  The fixer's narrow run and the full run were
        # waiting first: each steps back for the merge's run, the full one from the gate it holds.
        holder = self.start("narrow", "fixer running", self.dir / "go-holder")
        self.until(lambda: self.labels() == (["fixer running"], []))
        self.start("narrow", "fixer waiting", self.dir / "go-fixer")
        self.start("full", "full waiting", self.dir / "go-full")
        self.until(lambda: sorted(self.labels()[1]) == ["fixer waiting", "full waiting"])
        # a merge's tests run in its stage folder (chief_merge.py), here in a service below it
        stage = self.dir / "merges" / "stage-0a1b2c3d" / "tessallite" / "services" / "gateway"
        stage.mkdir(parents=True)
        merge = self.start("narrow", "merge", self.dir / "go-merge", cwd=stage)
        self.until(lambda: len(self.labels()[1]) == 3)
        (self.dir / "go-holder").touch()
        self.assertEqual(holder.wait(10), 0)
        self.until(lambda: self.labels()[0] == ["merge"])
        self.assertEqual(sorted(self.labels()[1]), ["fixer waiting", "full waiting"])
        (self.dir / "go-merge").touch()
        self.assertEqual(merge.wait(10), 0)
        # with no merge's run waiting the others go on as before
        self.until(lambda: self.labels()[0] in (["fixer waiting"], ["full waiting"]))

    def test_a_merges_stage_and_scratch_folders_are_a_merges(self):
        # 21 Dec 2026: a merge's check of its failures on the base, in a work tree in its scratch
        # folder, waited behind the fixers' runs for 20 minutes while every lane ready to merge
        # waited for it.  is-merge is the same rule that puts a run first (lane-tests asks it).
        for folder, merge in (("merges/stage-0a1b2c3d/tessallite/services/gateway", True),
                              ("work/merge-scratch-suites-0a1b2c3d/tmp/lane-tests/base-tree", True),
                              ("work/worktrees/P-20261221-138_J1", False),
                              ("merges/stage-notahex1", False)):
            where = self.dir / folder
            where.mkdir(parents=True)
            done = subprocess.run(["bash", str(SCRIPT), "is-merge"], cwd=where, env=self.env,
                                  capture_output=True, text=True, timeout=10)
            self.assertEqual(done.returncode, 0 if merge else 1, (folder, done.stderr))
        scratch = self.dir / "work" / "merge-scratch-suites-0a1b2c3d" / "tmp" / "lane-tests" / "base-tree"
        holder = self.start("narrow", "fixer running", self.dir / "go-holder")
        self.until(lambda: self.labels() == (["fixer running"], []))
        self.start("narrow", "fixer waiting", self.dir / "go-fixer")
        self.until(lambda: self.labels()[1] == ["fixer waiting"])
        base = self.start("narrow", "merge base check", self.dir / "go-base", cwd=scratch)
        self.until(lambda: len(self.labels()[1]) == 2)
        (self.dir / "go-holder").touch()
        self.assertEqual(holder.wait(10), 0)
        self.until(lambda: self.labels()[0] == ["merge base check"])
        (self.dir / "go-base").touch()
        self.assertEqual(base.wait(10), 0)

    def test_the_exit_code_comes_back_and_a_killed_holder_frees_its_slot(self):
        done = subprocess.run(["bash", str(SCRIPT), "narrow", "--", "bash", "-c", "exit 3"],
                              env=self.env, cwd=self.dir, timeout=20)
        self.assertEqual(done.returncode, 3)
        holder = self.start("narrow", "killed", self.dir / "never")
        self.until(lambda: self.labels()[0] == ["killed"])
        # a stopped job's processes end together (job_sweep): the command and its wrapper
        os.killpg(holder.pid, signal.SIGKILL)
        holder.wait()
        self.until(lambda: self.labels() == ([], []))
        quick = subprocess.run(["bash", str(SCRIPT), "narrow", "--", "true"], env=self.env, cwd=self.dir,
                               timeout=20)
        self.assertEqual(quick.returncode, 0)

    def test_stopping_the_wrapper_stops_its_command_and_frees_the_slot(self):
        # 22 Nov 2026: a merge agent ended the wrapper of a running full gate; the gate kept both
        # slots, with no record, until it finished
        pidfile = self.dir / "command.pid"
        holder = subprocess.Popen(["bash", str(SCRIPT), "full", "--label", "gate", "--", "bash", "-c",
                                   f"echo $$ > {pidfile}; while true; do sleep 0.05; done"],
                                  env=self.env, cwd=self.dir, start_new_session=True)
        self.procs.append(holder)
        self.until(lambda: self.labels()[0] == ["gate"] and pidfile.exists() and pidfile.read_text().strip())
        command = int(pidfile.read_text())
        holder.send_signal(signal.SIGTERM)   # the wrapper only, not its process group
        self.assertEqual(holder.wait(10), 143)
        self.until(lambda: not Path(f"/proc/{command}").exists() or "Z" in Path(f"/proc/{command}/stat").read_text().split()[2])
        self.until(lambda: self.labels() == ([], []))
        # a wrapper killed outright (no chance to stop its command) does not leave the slot held
        holder = subprocess.Popen(["bash", str(SCRIPT), "full", "--label", "gate 2", "--", "bash", "-c",
                                   f"echo $$ > {pidfile}; while true; do sleep 0.05; done"],
                                  env=self.env, cwd=self.dir, start_new_session=True)
        self.procs.append(holder)
        self.until(lambda: self.labels()[0] == ["gate 2"])
        holder.kill()
        holder.wait()
        quick = subprocess.run(["bash", str(SCRIPT), "full", "--", "true"], env=self.env, cwd=self.dir, timeout=20)
        self.assertEqual(quick.returncode, 0)

    def test_stopping_a_runner_run_removes_its_containers_and_no_others(self):
        # 15 Dec 2026: a stopped full gate went on testing on cleo; its runner's first process
        # ignored the stop, and the CI's job containers run beside the command, not under it
        state, fake = self.dir / "docker-state", self.dir / "bin"
        for sub in ("running", "containers", "networks", "removed"):
            (state / sub).mkdir(parents=True)
        fake.mkdir()
        (fake / "docker").write_text(f"""#!/bin/bash
S={state}; last="${{!#}}"
case "$1" in
  run) name=""; prev=""; for a in "$@"; do [ "$prev" = --name ] && name="$a"; prev="$a"; done
       [ -n "$name" ] || exit 0
       touch "$S/running/$name"; while [ -e "$S/running/$name" ]; do sleep 0.05; done; exit 137 ;;
  ps) ls "$S/containers" ;;
  inspect) cat "$S/containers/$last" ;;
  rm) rm -f "$S/running/$last"; [ ! -e "$S/containers/$last" ] || mv "$S/containers/$last" "$S/removed/" ;;
  network) if [ "$2" = ls ]; then ls "$S/networks" | grep -F -- "${{last#name=}}"; else mv "$S/networks/$last" "$S/removed/"; fi ;;
esac
exit 0
""")
        (fake / "rsync").write_text("#!/bin/sh\nexit 0\n")
        for tool in ("docker", "rsync"):
            (fake / tool).chmod(0o755)
        sock = socket.socket(socket.AF_UNIX)
        sock.bind(str(self.dir / "cleo.sock"))
        self.addCleanup(sock.close)
        work = self.dir / "w" / "a" / "work"
        work.mkdir(parents=True)
        env = {**self.env, "TESSALLITE_CLEO_DOCKER": str(self.dir / "cleo.sock"), "TEST_SLOT_TARGET": "cleo",
               "TEST_SLOT_IN_RUNNER": "1", "PATH": f"{fake}:{os.environ['PATH']}"}
        holder = subprocess.Popen(["bash", str(SCRIPT), "full", "--label", "gate", "--", "true"],
                                  env=env, cwd=work, start_new_session=True)
        self.procs.append(holder)
        runner = self.until(lambda: next(iter(os.listdir(state / "running")), None))
        now = time.strftime("%Y-%m-%dT%H:%M:%S.123456789Z", time.gmtime())
        containers = {
            "job": f"{now} /eager_job bridge {work}",                                      # a CI job of this run
            "pg": f"{now} /tessallite-ci-pg-{runner}-1 tessallite-ci-net-{runner}-1",      # its database
            "other": f"{now} /other_job bridge {self.dir / 'w' / 'b' / 'work'}",           # another run's job
            "older": f"2020-01-01T00:00:00.0Z /older bridge {work}/sub",                  # older than this run
            "idp": f"{now} /tessallite-idp bridge /srv/idp",
        }
        for cid, line in containers.items():
            (state / "containers" / cid).write_text(line + "\n")
        for net in (f"tessallite-ci-net-{runner}-1", "other-net"):
            (state / "networks" / net).touch()
        holder.send_signal(signal.SIGTERM)
        self.assertEqual(holder.wait(20), 143)
        self.assertEqual(sorted(os.listdir(state / "removed")), sorted(["job", "pg", f"tessallite-ci-net-{runner}-1"]))
        self.assertEqual(sorted(os.listdir(state / "containers")), ["idp", "older", "other"])
        self.assertEqual(os.listdir(state / "running"), [])   # the runner is gone
        self.until(lambda: self.labels() == ([], []))

    def test_cleo_has_its_own_queue_and_a_run_falls_back_when_it_is_off(self):
        """A full run on the Deploy machine does not hold up a run on cleo (owner, 21 Nov 2026, Q10)."""
        fake = self.dir / "bin"
        fake.mkdir()
        for tool in ("docker", "rsync"):   # cleo answers and every copy succeeds
            (fake / tool).write_text("#!/bin/sh\nexit 0\n")
            (fake / tool).chmod(0o755)
        sock = socket.socket(socket.AF_UNIX)
        sock.bind(str(self.dir / "cleo.sock"))
        self.addCleanup(sock.close)
        deploy_env = {**self.env, "TEST_SLOT_TARGET": "deploy"}
        held = subprocess.Popen(["bash", str(SCRIPT), "full", "--label", "deploy gate", "--", "bash", "-c",
                                 f"while [ ! -e {self.dir / 'go'} ]; do sleep 0.05; done"],
                                env=deploy_env, cwd=self.dir, start_new_session=True)
        self.procs.append(held)
        self.until(lambda: self.labels() == (["deploy gate"], []))
        cleo_env = {**self.env, "TESSALLITE_CLEO_DOCKER": str(self.dir / "cleo.sock"),
                    "PATH": f"{fake}:{os.environ['PATH']}"}
        work = self.dir / "work"
        work.mkdir()
        ran = subprocess.run(["bash", str(SCRIPT), "narrow", "--", "bash", "-c",
                              "echo $TESSALLITE_TEST_MACHINE ${TESSALLITE_CI_MAX_JOBS:-unset}"],
                             env=cleo_env, cwd=work, timeout=20, capture_output=True, text=True)
        # on cleo the product's full gate runs four service jobs at once (Bug-15159)
        self.assertEqual((ran.returncode, ran.stdout.strip()), (0, "cleo 4"))
        # cleo off: the run queues behind the Deploy machine's full run
        waiting = self.start("narrow", "after the gate", self.dir / "go-2")
        self.until(lambda: self.labels() == (["deploy gate"], ["after the gate"]))
        (self.dir / "go").touch()
        self.until(lambda: self.labels() == (["after the gate"], []))
        self.assertEqual(test_queue.status(self.dir)["holding"][0]["where"], "deploy")
        (self.dir / "go-2").touch()
        self.assertEqual(waiting.wait(10), 0)

    def test_a_callers_own_narrow_run_goes_to_the_deploy_machine_while_vm1_has_room(self):
        """Owner, 15 Dec 2026: "route narrow fixes to the vm1 test machine". A fixer's run in the
        runner form goes too; full runs and lane-tests' runs of a pushed commit stay on cleo, and so
        does everything when VM 1's disk is low."""
        fake = self.dir / "bin"
        fake.mkdir()
        for tool in ("docker", "rsync"):   # cleo answers and every copy succeeds
            (fake / tool).write_text("#!/bin/sh\nexit 0\n")
            (fake / tool).chmod(0o755)
        sock = socket.socket(socket.AF_UNIX)
        sock.bind(str(self.dir / "cleo.sock"))
        self.addCleanup(sock.close)
        work = self.dir / "work"
        work.mkdir()

        def where(kind: str, **extra: str) -> str:
            env = {**self.env, "TESSALLITE_CLEO_DOCKER": str(self.dir / "cleo.sock"),
                   "PATH": f"{fake}:{os.environ['PATH']}", "TEST_SLOT_NARROW_ON_DEPLOY": "1",
                   "TEST_SLOT_DEPLOY_MIN_FREE_GB": "0", **extra}
            ran = subprocess.run(["bash", str(SCRIPT), kind, "--", "bash", "-c",
                                  "echo ${TESSALLITE_TEST_MACHINE:-deploy}"],
                                 env=env, cwd=work, timeout=20, capture_output=True, text=True)
            self.assertEqual(ran.returncode, 0, ran.stderr)
            return ran.stdout.strip() or "cleo's runner"   # the fake docker runs nothing there

        self.assertEqual(where("narrow"), "deploy")
        self.assertEqual(where("full"), "cleo")
        self.assertEqual(where("narrow", TEST_SLOT_IN_RUNNER="1"), "deploy")   # a fixer's focused tests
        self.assertEqual(where("narrow", TEST_SLOT_IN_RUNNER="1", TEST_SLOT_GIT="1"), "cleo's runner")
        self.assertEqual(where("narrow", TEST_SLOT_DEPLOY_MIN_FREE_GB="1000000"), "cleo")
        self.assertEqual(where("narrow", TEST_SLOT_NARROW_ON_DEPLOY="0"), "cleo")

    def test_a_run_on_the_deploy_machine_keeps_each_jobs_newest_test_image(self):
        """16 Dec 2026: twelve old test images left VM 1 below DEPLOY_MIN_FREE_GB, and every narrow
        run queued on cleo. After a run there, and before a narrow run passes the machine over for want
        of disk, deploy-clean removes older images once no other run holds a slot of the machine; the
        newest of each job, images in use and every other image stay."""
        state, fake = self.dir / "docker-state", self.dir / "bin"
        state.mkdir()
        fake.mkdir()
        (state / "images").write_text(
            "tessallite-ci-query-router:aaa 2026-12-16 08:00:00 +0000 UTC\n"
            "tessallite-ci-shared:ddd 2026-12-14 10:00:00 +0000 UTC\n"
            "postgres:17 2026-12-01 10:00:00 +0000 UTC\n"
            "tessallite-ci-query-router:bbb 2026-12-15 20:00:00 +0000 UTC\n"
            "tessallite-ci-shared:ccc 2026-12-16 07:00:00 +0000 UTC\n"
            "tessallite-ci-shared:eee 2026-12-13 10:00:00 +0000 UTC\n"
            "tessallite-frontend:latest 2026-12-02 10:00:00 +0000 UTC\n")
        (state / "in-use").write_text("tessallite-ci-shared:eee\n")
        (fake / "docker").write_text(f"""#!/bin/bash
S={state}
case "$1" in
  images) cat "$S/images" ;;
  rmi) grep -qxF -- "$2" "$S/in-use" && exit 1; echo "$2" >> "$S/removed"
       grep -vF -- "$2 " "$S/images" > "$S/left"; mv "$S/left" "$S/images" ;;
esac
exit 0
""")
        (fake / "docker").chmod(0o755)
        self.env = {**self.env, "TEST_SLOTS": "2", "PATH": f"{fake}:{os.environ['PATH']}"}
        first = self.start("narrow", "lane-a tests", self.dir / "go-a")
        self.until(lambda: self.labels() == (["lane-a tests"], []))
        # another run holds a slot: nothing is removed
        quick = subprocess.run(["bash", str(SCRIPT), "narrow", "--", "true"], env=self.env, cwd=self.dir,
                               timeout=20, capture_output=True, text=True)
        self.assertEqual(quick.returncode, 0, quick.stderr)
        self.assertFalse((state / "removed").exists())
        # the last run on the machine removes the older images
        (self.dir / "go-a").touch()
        self.assertEqual(first.wait(10), 0)
        self.assertEqual(sorted((state / "removed").read_text().split()),
                         ["tessallite-ci-query-router:bbb", "tessallite-ci-shared:ddd"])
        # a narrow run that finds VM 1 short of disk removes them before it chooses a machine
        (state / "removed").unlink()
        (state / "images").write_text("tessallite-ci-gateway:fff 2026-12-16 09:00:00 +0000 UTC\n"
                                      "tessallite-ci-gateway:ggg 2026-12-15 09:00:00 +0000 UTC\n")
        short = subprocess.run(["bash", str(SCRIPT), "narrow", "--", "test", "-s", str(state / "removed")],
                               env={**self.env, "TEST_SLOT_NARROW_ON_DEPLOY": "1",
                                    "TEST_SLOT_DEPLOY_MIN_FREE_GB": "1000000"},
                               cwd=self.dir, timeout=20, capture_output=True, text=True)
        self.assertEqual(short.returncode, 0, short.stderr)
        self.assertEqual((state / "removed").read_text().split(), ["tessallite-ci-gateway:ggg"])

    def test_copies_of_one_folder_to_cleo_take_turns(self):
        """Parallel runs from one checkout must not copy its git folder at the same time (21 Nov 2026)."""
        fake = self.dir / "bin"
        fake.mkdir()
        (fake / "docker").write_text("#!/bin/sh\nexit 0\n")
        # the fake copy fails when another copy is in progress, as two real rsyncs into one place do
        (fake / "rsync").write_text(f"#!/bin/sh\nmkdir {self.dir}/copying 2>/dev/null || exit 23\n"
                                    f"sleep 0.3; rmdir {self.dir}/copying; exit 0\n")
        for tool in ("docker", "rsync"):
            (fake / tool).chmod(0o755)
        sock = socket.socket(socket.AF_UNIX)
        sock.bind(str(self.dir / "cleo.sock"))
        self.addCleanup(sock.close)
        env = {**self.env, "TEST_SLOTS": "3", "TESSALLITE_CLEO_DOCKER": str(self.dir / "cleo.sock"),
               "PATH": f"{fake}:{os.environ['PATH']}"}
        work = self.dir / "work"
        work.mkdir()
        runs = [subprocess.Popen(["bash", str(SCRIPT), "narrow", "--", "bash", "-c", "echo $TESSALLITE_TEST_MACHINE"],
                                 env=env, cwd=work, stdout=subprocess.PIPE, text=True) for _ in range(3)]
        self.assertEqual([r.communicate(timeout=30)[0].strip() for r in runs], ["cleo"] * 3)

    @unittest.skipUnless(shutil.which("rsync"), "needs rsync")
    def test_cleo_loses_its_copies_of_finished_job_and_merge_folders(self):
        """A test-run slot's work tree and scratch folder and a merge's scratch folder, gone here, go
        from cleo too; the running job's folders and what cleo keeps of its own stay (Bug-17630)."""
        cleo = self.dir / "cleo-disk"   # cleo's disk: each folder at its own path below this one
        fake = self.dir / "bin"
        fake.mkdir()
        # "docker exec [-i] tessbot-sync COMMAND..." runs COMMAND here with its last argument (the
        # folder rsync or mkdir works on) moved onto cleo's disk; the real rsync does the work
        (fake / "docker").write_text(
            '#!/bin/bash\n[ "$1" = exec ] || exit 0\nshift; [ "$1" = -i ] && shift; shift\n'
            f'[ $# -gt 1 ] && set -- "${{@:1:$#-1}}" "{cleo}${{@: -1}}"\nexec "$@"\n')
        (fake / "docker").chmod(0o755)
        sock = socket.socket(socket.AF_UNIX)
        sock.bind(str(self.dir / "cleo.sock"))
        self.addCleanup(sock.close)
        bot = self.dir / "work" / "Elkabeer"
        live = bot / "worktrees" / "P-2_J1"   # the test-run slot's job now running
        for folder in (live, bot / "worktrees" / "scratch" / "P-2_J1", bot / "merges",
                       bot / "merge-scratch-running"):
            folder.mkdir(parents=True)
        (live / "code.py").write_text("now\n")

        def on_cleo(path: Path) -> Path:
            return Path(f"{cleo}{path}")

        gone = [bot / "worktrees" / "P-1_J1", bot / "worktrees" / "scratch" / "P-1_J1",
                bot / "merge-scratch-finished", self.dir / "merge-scratch-before-5-dec"]
        kept = [live, bot / "worktrees" / "scratch" / "P-2_J1", bot / "merge-scratch-running",
                bot / "ci-cache", self.dir / "identity-rig"]   # the last two exist only on cleo
        for folder in gone + kept:
            on_cleo(folder).mkdir(parents=True)
            (on_cleo(folder) / "file").write_text("copy\n")
        env = {**self.env, "TESSALLITE_CLEO_DOCKER": str(self.dir / "cleo.sock"),
               "PATH": f"{fake}:{os.environ['PATH']}"}
        ran = subprocess.run(["bash", str(SCRIPT), "narrow", "--", "true"], env=env, cwd=live,
                             timeout=60, capture_output=True, text=True)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertIn("running on cleo", ran.stderr)
        self.assertEqual([f.name for f in gone if on_cleo(f).exists()], [])
        self.assertEqual([f.name for f in kept if not on_cleo(f).exists()], [])
        # the running job's work tree is mirrored as before
        self.assertEqual((on_cleo(live) / "code.py").read_text(), "now\n")
        self.assertFalse((on_cleo(live) / "file").exists())

    def test_no_queue_is_shown_where_none_is_configured(self):
        os.environ.pop("TESSALLITE_TEST_QUEUE_DIR", None)
        self.assertIsNone(test_queue.status())


if __name__ == "__main__":
    unittest.main()
