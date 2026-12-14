"""deploy/oracle-vm1/lane-tests: the loop's run of a lane's focused tests before its review."""
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[3] / "deploy" / "oracle-vm1" / "lane-tests"


class LaneTestsTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.repo = self.dir / "repo"
        (self.repo / "scripts").mkdir(parents=True)
        # the project's CI runner, standing in: records the uncommitted files it was told it may read
        # and what it was asked to run: its arguments and the test selection
        (self.repo / "scripts" / "run-like-ci.sh").write_text(
            f'printf "%s" "${{TESSALLITE_GATE_SCOPE:-}}" > {self.dir}/scope\n'
            f'echo "$* | ${{TESSALLITE_GATE_PYTEST_PATHS-none}}" >> {self.dir}/runs\necho "== 1 passed in 0.1s"\n')
        queue = self.dir / "test-slot"   # the queue, standing in: notes the slot kind, runs what follows "--"
        queue.write_text(f'#!/bin/sh\necho "$1" >> {self.dir}/kinds\n'
                         'while [ "$1" != "--" ]; do shift; done; shift; exec "$@"\n')
        queue.chmod(0o755)
        self.env = {**os.environ, "LANE_TESTS_TEST_SLOT": str(queue), "TMPDIR": str(self.dir)}

    def run_lane_tests(self, prompt: str) -> str:
        done = subprocess.run(["bash", str(SCRIPT)], input=prompt, cwd=self.repo, env=self.env,
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def test_a_temporary_test_is_named_to_the_ci_runner(self):
        # 11 Dec 2026: the CI runner refused the work tree with the fixer's temporary test in it
        # (WORKTREE SCOPE ERROR) and lane M04-03 went back to three fixers for a failure no test made
        path = "tessallite/frontend/src/components/Probe.test.tsx"
        out = self.run_lane_tests(f"JOB frontend {path}\nFILE {path}\nit('works', () => {{}})\nEND FILE {path}\n")
        self.assertIn("LANE-TESTS: passed", out)
        self.assertEqual((self.dir / "scope").read_text(), path)
        self.assertEqual((self.repo / path).read_text(), "it('works', () => {})\n")

    def test_without_temporary_tests_the_ci_runner_wants_a_clean_tree(self):
        out = self.run_lane_tests("JOB shared tests/unit/test_a.py\n")
        self.assertIn("LANE-TESTS: passed", out)
        self.assertEqual((self.dir / "scope").read_text(), "")

    def test_a_requested_whole_suite_or_gate_runs_in_place_of_the_narrow_tests_it_holds(self):
        # owner, 14 Dec 2026: a change that can make a whole service or other services fail gets
        # the whole suite or the full gate, requested by the fixer and run by the loop
        out = self.run_lane_tests("SUITE query-router\nJOB query-router tests/test_a.py\nJOB shared tests/unit/test_b.py\n")
        self.assertIn("LANE-TESTS: passed", out)
        self.assertIn("- query-router (whole suite): exit 0", out)
        self.assertEqual((self.dir / "runs").read_text().splitlines(), [
            "--profile extended query-router | none", "--profile narrow shared | tests/unit/test_b.py"])
        self.assertEqual((self.dir / "kinds").read_text().split(), ["narrow", "narrow"])
        for name in ("runs", "kinds"):
            (self.dir / name).unlink()
        out = self.run_lane_tests("GATE\nSUITE gateway\nJOB shared tests/unit/test_b.py\n")
        self.assertIn("- gate (full gate): exit 0", out)
        self.assertEqual((self.dir / "runs").read_text().splitlines(), ["--profile extended | none"])
        self.assertEqual((self.dir / "kinds").read_text().split(), ["full"], "the gate takes the whole test machine")


if __name__ == "__main__":
    unittest.main()
