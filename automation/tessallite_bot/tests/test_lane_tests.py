"""deploy/oracle-vm1/lane-tests: the loop's run of a lane's focused tests before its review."""
from __future__ import annotations

import os
import re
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
        # asked whether its folder is a merge's (is-merge): yes when the file "merge" exists
        queue.write_text(f'#!/bin/sh\n[ "$1" = is-merge ] && {{ [ -e {self.dir}/merge ]; exit $?; }}\n'
                         f'echo "$1" >> {self.dir}/kinds\n'
                         'while [ "$1" != "--" ]; do shift; done; shift; exec "$@"\n')
        queue.chmod(0o755)
        self.env = {**os.environ, "LANE_TESTS_TEST_SLOT": str(queue), "TMPDIR": str(self.dir),
                    "LANE_TESTS_LOG_DIR": str(self.dir / "kept")}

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

    def test_a_merges_whole_suites_run_together_on_the_whole_test_machine(self):
        # owner, 21 Dec 2026: "i need the converged lanes to get merged soonest"; run one after
        # another, each in a slot of its own, a merge's whole suites took about 70 minutes a lane
        (self.repo / "scripts" / "run-like-ci.sh").write_text(
            f'echo "$* | ${{TESSALLITE_GATE_PYTEST_PATHS-none}}" >> {self.dir}/runs\n'
            'echo "Finished gateway: exit 0, 104.2s"\necho "Finished shared: exit 0, 350.1s"\n'
            'echo "== 10 passed in 2s =="\n')
        prompt = "SUITE shared\nSUITE gateway\nSUITE nonsense\n"
        out = self.run_lane_tests(prompt)
        self.assertIn("LANE-TESTS: passed", out)
        self.assertEqual((self.dir / "runs").read_text().splitlines(), [
            "--profile extended shared | none", "--profile extended gateway | none"],
            "a fixer's suites run one after another")
        self.assertEqual((self.dir / "kinds").read_text().split(), ["narrow", "narrow"])
        for name in ("runs", "kinds"):
            (self.dir / name).unlink()
        (self.dir / "merge").touch()
        out = self.run_lane_tests(prompt)
        self.assertIn("LANE-TESTS: passed", out)
        self.assertEqual((self.dir / "runs").read_text().splitlines(), ["--profile extended shared gateway | none"])
        self.assertEqual((self.dir / "kinds").read_text().split(), ["full"], "they hold the whole test machine")
        self.assertIn("- suites (whole suites of shared, gateway, side by side): exit 0", out)
        self.assertIn("\n  gateway: exit 0 in 104s\n  shared: exit 0 in 350s\n", out)
        self.assertIn("- nonsense: refused", out)
        (self.dir / "runs").unlink()
        self.assertEqual(self.run_lane_tests("SUITE shared\n").count("(whole suite)"), 1,
                         "one suite of a merge's runs as before")
        self.assertEqual((self.dir / "runs").read_text().splitlines(), ["--profile extended shared | none"])
        self.runner_prints("Finished gateway: exit 1, 10.0s\nFinished shared: exit 0, 350.1s\n"
                           "=== gateway ===\nno tests could be collected\ngate FAILED (1 blocking job(s): selected-jobs)", 1)
        out = self.run_lane_tests(prompt)
        self.assertIn("LANE-TESTS: failed", out)
        self.assertIn("FAILING: gateway\n", out, "a failure that names no test file names its job")
        self.assertIn("CI job gateway", out)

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

    def git_lane(self, base_out: str, head_out: str, head_files: dict[str, str] | None = None) -> str:
        """A fresh repository with the base commit and the lane's commit over it, checked out at the
        lane's.  The CI runner, standing in, prints its commit's out.txt (and fails when it says
        something), and notes which commit it ran on and what it was asked.  Returns the base."""
        self.repo = self.dir / f"repo-{len(list(self.dir.glob('repo-*')))}"
        (self.repo / "scripts").mkdir(parents=True)
        (self.repo / "scripts" / "run-like-ci.sh").write_text(
            f'echo "$(cat which) $* | ${{TESSALLITE_GATE_PYTEST_PATHS-none}}" >> {self.dir}/runs\n'
            'cat out.txt; [ ! -s out.txt ]\n')

        def git(*args: str) -> str:
            return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True,
                                  text=True).stdout.strip()

        git("init", "-q")
        git("config", "user.email", "t@example.invalid")
        git("config", "user.name", "t")
        for which, out, files in (("base", base_out, {}), ("head", head_out, head_files or {})):
            (self.repo / "which").write_text(which)
            (self.repo / "out.txt").write_text(out)
            for path, text in files.items():
                (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
                (self.repo / path).write_text(text)
            git("add", "-A")
            git("commit", "-q", "-m", which)
            if which == "base":
                base = git("rev-parse", "HEAD")
        (self.dir / "runs").unlink(missing_ok=True)
        return base

    def test_a_failure_the_base_has_too_is_older_and_does_not_fail_the_lane(self):
        # 15 Dec 2026: four lanes went round fix and test for hours on tests/test_complex_sql_split.py
        # (and lint), which failed the same way on integration-work; a base-proven failure is not
        # the lane's work
        old = "FAILED tests/test_split.py::test_cte[cte] - AssertionError\n== 1 failed, 3 passed in 1s ==\n"
        base = self.git_lane(old, old)
        out = self.run_lane_tests(f"SUITE query-router\nBASE {base}\n")
        self.assertIn("LANE-TESTS: passed", out)
        self.assertIn("\nOLDER: tests/test_split.py::test_cte[cte] AssertionError\n", out)
        self.assertEqual((self.dir / "runs").read_text().splitlines(), [
            "head --profile extended query-router | none",
            "base --profile narrow query-router | tests/test_split.py"], "on the base only the failing file runs")
        self.assertIn("LANE-TESTS: failed", self.run_lane_tests("SUITE query-router\n"), "no base, no comparison")

        new = old.replace("== 1 failed", "FAILED tests/test_new.py::test_b - AssertionError\n== 2 failed")
        out = self.run_lane_tests(f"SUITE query-router\nBASE {self.git_lane(old, new)}\n")
        self.assertIn("LANE-TESTS: failed", out, "a failure of the lane's own still fails it")
        self.assertNotIn("OLDER:", out)
        out = self.run_lane_tests(f"SUITE query-router\nBASE {self.git_lane(old.replace('AssertionError', 'TypeError'), old)}\n")
        self.assertIn("LANE-TESTS: failed", out, "the same test failing another way is the lane's")

        base = self.git_lane(old, old, {"tessallite/services/query-router/tests/test_split.py": "changed\n"})
        self.assertIn("LANE-TESTS: failed", self.run_lane_tests(f"SUITE query-router\nBASE {base}\n"),
                      "a test the lane changed is the lane's, even when it failed before")
        self.assertEqual((self.dir / "runs").read_text().splitlines(), ["head --profile extended query-router | none"])

    def test_lint_findings_the_base_has_too_are_older_wherever_the_lane_moved_their_lines(self):
        def gate(*findings: str) -> str:
            ruff = "".join(f"F401 [*] `{name}` imported but unused\n --> pkg/a.py:{line}:8\n" for name, line in findings)
            return (f"Finished lint: exit 1, 20.0s\nFinished shared: exit 0, 300.0s\n=== lint ===\n{ruff}"
                    f"Found {len(findings)} errors.\n=== shared ===\n== 10 passed in 2s ==\n"
                    "gate FAILED (1 blocking job(s): lint)\n")
        base_lint = "=== lint ===\nF401 [*] `x` imported but unused\n --> pkg/a.py:3:8\nFound 1 error.\n"
        out = self.run_lane_tests(f"GATE\nBASE {self.git_lane(base_lint, gate(('x', 9)))}\n")
        self.assertIn("LANE-TESTS: passed", out)
        self.assertIn("OLDER: pkg/a.py F401 `x` imported but unused", out)
        self.assertEqual((self.dir / "runs").read_text().splitlines()[-1], "base --profile narrow lint | none")
        out = self.run_lane_tests(f"GATE\nBASE {self.git_lane(base_lint, gate(('x', 9), ('y', 10)))}\n")
        self.assertIn("LANE-TESTS: failed", out, "an unused import of the lane's own fails it")

    # a merge's run of two suites, as the CI runner prints it: model-service passed every test over
    # the project's time budget, query-router has a failing test
    MIXED = ("Finished query-router: exit 1, 600.0s\nFinished model-service: exit 1, 940.0s\n"
             "=== model-service ===\n{model}\n"
             "FAIL: extended workflow took 940s; budget is strictly below 900s.\n"
             "  total 940s (extended budget <900s, including setup and cleanup)\n{model_gate}\n"
             "=== query-router ===\n=================================== FAILURES ===================================\n"
             "__________________________ TestCte.test_old ___________________________\nold traceback\n"
             "__________________________ test_mine[a] ___________________________\nline 1\nline 2\nE   assert 1 == 2\n"
             "=========================== short test summary info ============================\n{router}"
             "== 1 failed, 900 passed in 500.00s ==\n  total 600s (extended budget <900s, including setup and cleanup)\n"
             "gate FAILED (1 blocking job(s): query-router)\n"
             "  TIME: selected-jobs 950s (setup + checks, exit 1)\n  FAIL: selected-jobs exited 1\n"
             "FAIL: extended workflow took 960s; budget is strictly below 900s.\n"
             "  total 960s (extended budget <900s, including setup and cleanup)\n"
             "gate FAILED (2 blocking job(s): selected-jobs wall-clock-budget)\n")
    OLD = "FAILED tests/test_split.py::TestCte::test_old - AssertionError\n"
    MINE = "FAILED tests/test_new.py::test_mine[a] - AssertionError\n"
    TIME_ONLY = {"model": "== 1473 passed in 891.80s ==", "model_gate": "gate FAILED (1 blocking job(s): wall-clock-budget)"}

    def test_a_suite_only_over_its_time_does_not_fail_a_merge_whose_other_failures_are_older(self):
        # 22 Dec 2026, M04-02 and M12-05: refused at the merge for model-service, which passed every
        # test in 940 s, because query-router beside it had failures the batch branch has too
        (self.dir / "merge").touch()
        prompt = "SUITE model-service\nSUITE query-router\nBASE {}\n"
        head = self.MIXED.format(router=self.OLD, **self.TIME_ONLY)
        out = self.run_lane_tests(prompt.format(self.git_lane(self.OLD, head)))
        self.assertIn("LANE-TESTS: passed", out)
        self.assertIn("\nOLDER: tests/test_split.py::TestCte::test_old AssertionError\n", out)
        self.env["LANE_TESTS_RUN_SECONDS"] = "930"
        self.assertIn("LANE-TESTS: failed", self.run_lane_tests(prompt.format(self.git_lane(self.OLD, head))),
                      "a suite over this machine's own limit still fails")
        self.env.pop("LANE_TESTS_RUN_SECONDS")
        broken = self.MIXED.format(router=self.OLD, model="collection crashed", model_gate="gate FAILED (1 blocking job(s): model-service)")
        out = self.run_lane_tests(prompt.format(self.git_lane(self.OLD, broken)))
        self.assertIn("LANE-TESTS: failed", out, "a job that failed naming no test is still the lane's")
        self.assertIn("    model-service: failed without naming a test\n", out)

    def test_a_failed_run_says_which_failures_are_the_lanes_and_keeps_the_complete_log(self):
        # 22 Dec 2026: the report held the last 80 lines, so lanes went back to a fixer to recover
        # the failures and to compare each with the base
        (self.dir / "merge").touch()
        self.env.update(LANE_TESTS_TAIL_LINES="1", LANE_TESTS_FAILURE_LINES="2")
        head = self.MIXED.format(router=self.OLD + self.MINE, **self.TIME_ONLY)
        out = self.run_lane_tests("SUITE model-service\nSUITE query-router\nBASE " + self.git_lane(self.OLD, head) + "\n")
        self.assertIn("LANE-TESTS: failed\nFAILING: tests/test_new.py\n", out)
        self.assertIn("own failures, to fix (1):\n    tests/test_new.py::test_mine[a] AssertionError\n", out)
        self.assertIn("not this branch's to fix (1):\n    tests/test_split.py::TestCte::test_old AssertionError\n", out)
        self.assertIn("test_mine[a] ___________________________\nline 2\nE   assert 1 == 2\n", out)
        self.assertNotIn("old traceback", out, "an older failure is named, not shown")
        self.assertNotIn("CI job model-service", out, "a suite that passed over its time is not shown as failed")
        kept = re.search(r"^  complete log: (.+)$", out, re.M).group(1)
        self.assertEqual(Path(kept).read_text(), head)

        old = Path(kept).with_name("old.log")
        old.write_text("x")
        os.utime(old, (0, 0))
        out = self.run_lane_tests("SUITE query-router\n")
        self.assertIn("old traceback", out, "with no base to compare with, every failure is shown")
        self.assertFalse(old.exists(), "logs older than the kept days are removed")


if __name__ == "__main__":
    unittest.main()
