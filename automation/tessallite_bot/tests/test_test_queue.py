"""The Deploy machine's test queue: the test-slot script and the board's reading of it (Q8 A)."""
from __future__ import annotations

import os
import signal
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
        self.env = {**os.environ, "TESSALLITE_TEST_QUEUE_DIR": str(self.dir), "TEST_SLOTS": "1",
                    "TEST_SLOT_POLL_SECONDS": "0.1"}
        self.procs = []

    def tearDown(self):
        for proc in self.procs:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()

    def start(self, kind: str, label: str, release: Path) -> subprocess.Popen:
        # the command runs until its release file appears
        command = f"while [ ! -e {release} ]; do sleep 0.05; done"
        proc = subprocess.Popen(["bash", str(SCRIPT), kind, "--label", label, "--", "bash", "-c", command],
                                env=self.env, cwd=self.dir, start_new_session=True)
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

    def test_no_queue_is_shown_where_none_is_configured(self):
        os.environ.pop("TESSALLITE_TEST_QUEUE_DIR", None)
        self.assertIsNone(test_queue.status())


if __name__ == "__main__":
    unittest.main()
