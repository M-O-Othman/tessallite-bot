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

    def runner_prints(self, text: str, code: int) -> None:
        """The CI runner, standing in: prints ``text`` and exits ``code``."""
        (self.repo / "scripts" / "run-like-ci.sh").write_text(f"cat <<'OUT'\n{text}\nOUT\nexit {code}\n")

    def test_a_gate_that_only_ran_over_the_ci_time_budget_passes_within_the_machine_limit(self):
        # 14 Dec 2026: the full gate takes about 1400 s on the test machine, over the project's
        # 900 s budget for its CI machine; every requested gate failed with every test passing
        self.runner_prints("== 3812 passed in 260s\nFAIL: extended workflow took 1399s; budget is strictly below 900s.\n"
                           "gate FAILED (1 blocking job(s): wall-clock-budget)", 1)
        out = self.run_lane_tests("GATE\n")
        self.assertIn("LANE-TESTS: passed", out)
        self.assertIn("over the project's CI time budget", out)
        self.assertIn("budget is strictly below 900s", out)
        self.env["LANE_TESTS_RUN_SECONDS"] = "-1"   # a run over this machine's own limit still fails
        self.assertIn("LANE-TESTS: failed", self.run_lane_tests("GATE\n"))
        self.env.pop("LANE_TESTS_RUN_SECONDS")
        self.runner_prints("== 1 failed, 3811 passed in 260s\n"
                           "gate FAILED (2 blocking job(s): selected-jobs wall-clock-budget)", 1)
        self.assertIn("LANE-TESTS: failed", self.run_lane_tests("GATE\n"), "a failing test still fails the run")

    # the full gate as the CI runner prints it: each job runs on its own with the project's budget,
    # its output follows the progress lines, and the whole run's result comes last
    GATE_LOG = ("Starting model-service\nStarting shared\nFinished shared: exit 0, 350.1s\n"
                "Finished model-service: exit {model_exit}, 1105.2s\n\n"
                "=== model-service ===\n== 2140 passed in 1001.00s ==\n"
                "FAIL: extended workflow took 1105s; budget is strictly below 900s.\n"
                "  total 1105s (extended budget <900s, including setup and cleanup)\n"
                "gate FAILED (1 blocking job(s): wall-clock-budget)\n\n"
                "=== shared ===\n{shared_result}\n"
                "  total 350s (extended budget <900s, including setup and cleanup)\n{shared_gate}\n"
                "  TIME: selected-jobs 1390s (setup + checks, exit 1)\n  FAIL: selected-jobs exited 1\n"
                "FAIL: extended workflow took 1392s; budget is strictly below 900s.\n"
                "  total 1392s (extended budget <900s, including setup and cleanup)\n"
                "gate FAILED (2 blocking job(s): selected-jobs wall-clock-budget)")

    def test_a_gate_over_the_budget_only_passes_on_its_run_time_not_its_wait(self):
        # 15 Dec 2026: with five fixers a gate waited 15 to 30 minutes for the test machine, and that
        # wait counted against this machine's limit; in the full gate model-service alone runs over
        # the budget, which failed every gate with every test passing
        clock = self.dir / "bin"
        clock.mkdir()
        (clock / "date").write_text(f'#!/bin/sh\nn=$(cat {self.dir}/clock 2>/dev/null || echo 0)\n'
                                    f'echo $((n + 1)) > {self.dir}/clock\n'
                                    '[ "$n" = 0 ] && echo 1000 || echo 6000\n')   # 5000 s with the wait
        (clock / "date").chmod(0o755)
        self.env["PATH"] = f"{clock}:{self.env['PATH']}"
        self.runner_prints(self.GATE_LOG.format(model_exit=1, shared_result="== 3899 passed in 287.93s ==",
                                                shared_gate="gate passed."), 1)
        out = self.run_lane_tests("GATE\n")
        self.assertIn("LANE-TESTS: passed", out)
        self.assertIn("every check passed in 1392s (5000s with the wait for the test machine)", out)
        (self.dir / "clock").unlink()
        self.runner_prints(self.GATE_LOG.format(
            model_exit=1, shared_result="FAILED tests/unit/test_a.py::test_a\n== 1 failed, 3898 passed in 287.93s ==",
            shared_gate="gate FAILED (1 blocking job(s): shared)").replace(
            "Finished shared: exit 0", "Finished shared: exit 1"), 1)
        self.assertIn("LANE-TESTS: failed", self.run_lane_tests("GATE\n"), "a job with a failing test fails the gate")
        (self.dir / "clock").unlink()
        self.runner_prints(self.GATE_LOG.format(model_exit=1, shared_result="== 3899 passed in 287.93s ==",
                                                shared_gate="gate passed.").replace(
            "Finished shared: exit 0", "Finished shared: exit 1"), 1)
        self.assertIn("LANE-TESTS: failed", self.run_lane_tests("GATE\n"),
                      "a job that failed without a result of its own is not a budget failure")

    def test_a_failed_gate_shows_the_failed_jobs_own_output(self):
        # 15 Dec 2026, M15-04: query-router failed, and the report's tail, the end of the whole log,
        # was shared's output ending "gate passed."
        self.env["LANE_TESTS_TAIL_LINES"] = "4"
        self.runner_prints(
            "Finished query-router: exit 1, 600.0s\nFinished shared: exit 0, 350.1s\n"
            "=== query-router ===\nFAILED tests/test_complex_sql_split.py::test_split - AssertionError\n"
            "== 1 failed, 900 passed in 500.00s ==\n=== gate summary ===\ngate FAILED (1 blocking job(s): query-router)\n"
            "=== shared ===\n" + "".join(f"shared line {n}\n" for n in range(10)) + "gate passed.\n"
            "gate FAILED (1 blocking job(s): selected-jobs)", 1)
        out = self.run_lane_tests("GATE\n")
        self.assertIn("LANE-TESTS: failed", out)
        self.assertIn("CI job query-router", out)
        self.assertIn("FAILED tests/test_complex_sql_split.py::test_split", out)
        self.assertNotIn("shared line 9", out, "a job that passed is not shown")

    def test_the_failing_file_is_read_from_the_pytest_summary(self):
        # 14 Dec 2026: an earlier FAILED line in the log named tests/test_query_rewriter.py
        self.runner_prints("FAILED tests/test_query_rewriter.py - printed by a test of the runner itself\n"
                           "=========================== short test summary info ============================\n"
                           "FAILED shared/semantic/tests/test_join_population_coverage.py::test_wired - AssertionError\n"
                           "== 1 failed, 3811 passed in 260s ==\ngate FAILED (1 blocking job(s): shared)", 1)
        out = self.run_lane_tests("GATE\n")
        self.assertIn("FAILING: shared/semantic/tests/test_join_population_coverage.py\n", out)


if __name__ == "__main__":
    unittest.main()
