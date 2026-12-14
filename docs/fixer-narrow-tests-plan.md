# Fixers run their narrow tests before pushing

Status: done; deployed on VM 1 (14 Dec 2026, 07:37 UTC).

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
| T5 Docs, deploy | DONE | user guide, README, known issues; deployed on VM1 | live: first fix after deploy |

## Test record

- `python3 -m pytest -q tessallite_bot/tests/test_lane_tests.py` (automation/): 3 passed, 2.0 s.
- `python3 -m pytest -q tessallite_bot/tests/test_job_carry.py -k TestSoftwareTestRun`: 5 passed, 3.7 s.
- `python3 -m pytest -q tessallite_bot/tests` (automation/): 1 failed, 582 passed, 21.7 s. The
  failure: `test_work_order.py`, a made branch's context had the two new keys
  (`lane_wider_tests`, `fixer_ran_tests`); the expected value was updated to the new shape, the
  behaviour it checks unchanged (no `TESTS-RUN: passed`, so the loop runs the named tests).
- Rerun after that update (the test changed): 583 passed, 34 subtests, 26.9 s.

## Deploy record (14 Dec 2026)

- `lane-tests` installed at /srv/agents-shared/bin/lane-tests (atomic rename); sha256 9513b5a7...
  matches the repository.
- Live project rules changed through the settings validation, backup
  `backups/config_20261214_073651_211594_fixer-tests-rule.toml`. The one-off script's mirror step
  read the deleted validation copy (it passed `validate_text`'s result to `mirror`; the bot's own
  save reloads the file first). The host mirror was complete anyway: the backup copy was written
  first and `config-current.toml` was refreshed when the bot restarted; it matches the live file.
- Bot state backed up (`state-20261214-073648-before-922d16a.sqlite3`); the bot restarted on
  922d16a at 07:37:03.
- Live check pending: the first fix after the fixers are turned on again (they are off by the
  owner's choice of 12 Dec).

## Follow-up (14 Dec 2026, evening): limit hold, gate time budget, failing name

M10-07's requested full gate failed with every test passing: the project's CI runner failed it on
its own time budget (1399 s against under 900 s, a budget set for the project's CI machine), and
the report named `tests/test_query_rewriter.py`, the first `FAILED` line anywhere in the log,
instead of the summary's failing file. In the same window 52 runs were blocked on Claude Code's new
"5-hour limit" wording. Owner: "deploy the fixes" (6f93751).

| Fix | Change | Guard |
|---|---|---|
| Claude limit held | `transient_agent_errors`: any "hit your ... limit" | `test_harness_limits.py` |
| Gate time budget | `lane-tests`: a run whose only failure is `wall-clock-budget` passes within `LANE_TESTS_RUN_SECONDS` (default 2400 s), its time shown | `test_lane_tests.py` |
| Failing name | `lane-tests`: first failure of the pytest summary | `test_lane_tests.py` |

Test record (automation/):

- `python3 -m pytest -q tessallite_bot/tests/test_harness_limits.py`: 19 passed.
- `python3 -m pytest -q tessallite_bot/tests/test_lane_tests.py`: 5 passed, 2.7 s.
- `python3 -m pytest -q tessallite_bot/tests` (code changed): 585 passed, 34 subtests, 40.6 s.
- Four more whole runs, to catch the text of the earlier single failure of
  `test_loop_questions.py::...::test_an_answer_during_a_merge_waits_for_the_fix_after_it`
  (`--tb=long` into a file): 585 passed each, 34.7-42.3 s. Not reproduced; recorded as OPEN in
  `known_issues.md`.

Deploy record: `lane-tests` installed (atomic rename, sha256 7bc74e21... matches the repository,
`bash -n` in Elkabeer); state backed up (`state-20261214-231257-before-6f93751.sqlite3`); the bot
restarted on 6f93751 at 23:15:10 (one job ran through the drain). At 23:15 the 56 stopped runs were
queued again: 51 lanes and integration-work on the Claude limit, M12-01 and M14-06 (paused at the
Chief's assessment without a question) and M17-10 (merge) on the Chief of Staff's failures, M16-09
on a ChatGPT rate limit. Runs after: DONE 266, QUEUED 56, RUNNING 1.

After the re-queue (23:15:30 on): M12-01 and M14-06 were assessed (needs fix) and went to their
fixers, the M16-09 review started, and Claude fixes ran again. M17-10's merge was put off: the
Chief of Staff's Antigravity hit its "5-hour third-party usage limit", Codex is limited until
19 Dec, and Claude was wrongly recorded as limited until 19 Dec with Codex's message (shared log
of the Chief's harness attempts, 21:36). That record was removed by hand at 23:20; the Chief now
tries Claude first. Both code faults are in `known_issues.md` (OPEN), not fixed in this follow-up.
