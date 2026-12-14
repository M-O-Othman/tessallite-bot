# Fixers run their narrow tests before pushing

Status: T1-T4 done; T5 at deploy (14 Dec 2026).

## Owner instruction (verbatim, 14 Dec 2026)

"for owner decision , fixers run the narrow scoped tests before pushing unless it is reasonable to
expect the the change can cause full service or other services to fail , in such case the full
suite or even full gate is requested"

It replaces the rule of 6 Dec 2026 ("fixers do not run tests"; the loop ran the named tests after
the push, before the review). Reason given to the owner: a fixer's mistakes were found only by the
next review, a full round later (lane M17-12, 13 Dec).

## Design

- The fixer runs the narrow scoped tests of its change (the tests of the code it changed, of its
  direct callers and consumers, and the tests it added) through the project's test queue before it
  pushes, with the command the project rules give for focused tests. It reports them on its TESTS
  lines and says `TESTS-RUN: passed`.
- When the fixer could not run them (`TESTS-RUN: not run - <why>`, or no TESTS-RUN line), the loop
  runs them after the push, before the review, as before.
- When it is reasonable to expect the change can make a whole service or other services fail, the
  fixer requests the wider run instead of running it: `WIDER-TESTS: <CI jobs>` (each job's whole
  suite) or `WIDER-TESTS: gate` (the project's full gate). The loop runs it through the test queue
  after the push, before the review; a failure goes back to a fixer as one HIGH finding, as a
  failed named test does today.
- The loop does not run again the narrow tests the fixer ran (no rerun without a reason to expect
  a different outcome).
- The merge's rules do not change.

## Roster

| Lane | Status | Acceptance | Verification |
|---|---|---|---|
| T1 Fixer prompt and project rules | DONE | tests_rule and the project rules (template and live) say: run narrow tests before pushing; request whole suites or the gate on WIDER-TESTS | prompt test |
| T2 Loop reads TESTS-RUN and WIDER-TESTS | DONE | fixer_tests carries the wider request and whether the fixer ran its tests; tests_due and start_tests run only what the fixer did not run, plus the wider request | TestSoftwareTestRun |
| T3 lane-tests runs whole suites and the gate | DONE | SUITE <job> runs the job's whole suite; GATE runs the full gate on the whole test machine | test_lane_tests.py |
| T4 Review note | DONE | the review is told who ran which tests on the reviewed commit | prompt test |
| T5 Docs, deploy | IN_PROGRESS | user guide, README, known issues; deployed on VM1 | live: first fix after deploy |

## Test record

- `python3 -m pytest -q tessallite_bot/tests/test_lane_tests.py` (automation/): 3 passed, 2.0 s.
- `python3 -m pytest -q tessallite_bot/tests/test_job_carry.py -k TestSoftwareTestRun`: 5 passed, 3.7 s.
- `python3 -m pytest -q tessallite_bot/tests` (automation/): 1 failed, 582 passed, 21.7 s. The
  failure: `test_work_order.py`, a made branch's context had the two new keys
  (`lane_wider_tests`, `fixer_ran_tests`); the expected value was updated to the new shape, the
  behaviour it checks unchanged (no `TESTS-RUN: passed`, so the loop runs the named tests).
- Rerun after that update (the test changed): 583 passed, 34 subtests, 26.9 s.
