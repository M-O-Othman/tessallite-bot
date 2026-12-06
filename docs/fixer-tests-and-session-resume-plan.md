# Fixer tests and session resume plan

Status: R1-R5 done (6 Dec 2026); R6 at deploy.

## Owner instructions (verbatim, 6 Dec 2026)

- "advice if we can skip the testing at the fixing phase and apply it at the merging phase only"
- After the advice (the bot runs the focused tests after the fixer pushes, alongside the review;
  tier T0 changes skip tests; no repeated base proofs): "ok , apply the enhancements then restart
  the loop , it stopped because of limit hit , reuse the agent context and worktrees"
- On the parallel order: "that order is not correct , what use of a review if the test is not run ,
  if the test fail will we redo fix and review ?" and "also the fixer might introduce new fixes
  (temporary or added to the perminent test suits)"

## Roster

| Lane | Status | Acceptance | Verification |
|---|---|---|---|
| R1 Unblock runs stopped by the limit; Hagras has no agy | DONE | six runs requeued with their saved work; a missing harness is held like a limit, not an attempt | test_harness_limits; live requeue |
| R2 Claude session resume | DONE | a fix retried after a limit or timeout on the same Bot resumes the earlier Claude session in the new worktree, with the saved work applied; other harnesses or another Bot fall back to the saved work only | unit tests on argv and session copy |
| R3 Bot-run focused tests | DONE (order changed by R6) | the fixer pushes without running tests and names the affected tests on a TESTS line; the review plan runs them on a fixer machine through the CI runner at the same time as the review; a failure enters the review report as a blocking finding with the log | tests on job building and report merge |
| R4 Fixer prompt | DONE | fixers stop running tests; docs, help and plain configuration changes (T0) name no tests; no repeated base proofs | prompt review |
| R5 Deploy and restart | DONE | the loop runs on the new code; the first fix after a limit resumes its session | live events |
| R6 Tests before the review; temporary tests | IN_PROGRESS | the review step runs the named tests first and starts the review only when they pass; a failure is the round's report and goes to a fixer without a review; the test run does not take the review slot; temporary tests travel in lane-test blocks and are written into the test worktree | TestSoftwareTestRun (4); lane-tests with a fake runner; live: first test stage before a review |

## Test record

- `python3 -m pytest -q tessallite_bot/tests` (automation/): 556 passed, 34 subtests, 20.8 s (6 Dec 2026).
- R6 first deploy (249a2ca): both test plans were refused live, "branch does not appear in the
  workplan": the test plan's text held only JOB lines.  The unit test had replaced the planner
  with a mock.  Fix: the plan's first line names the branch and commit, and the job carries the
  same text (the worker otherwise adds the plan again and every test would run twice).  Test
  escape: the planner was mocked; Guard: test_named_and_temporary_tests_go_to_the_test_plan now
  runs the real planner and counts the JOB lines in the built prompt; Tier: T1.
- Instruction review (6 Dec 2026): one shared Tests section for every fix and change prompt;
  contradictions removed (run tests / do not run tests; close records / never close records;
  the skill's report format / the loop's report form); confirmations left out of the decisions
  list; an `OUT_OF_SCOPE: none` line no longer becomes a carried finding.
- `python3 -m pytest -q tessallite_bot/tests`: 558 passed, 34 subtests, 40.1 s.
