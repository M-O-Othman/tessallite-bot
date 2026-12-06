# Fixer tests and session resume plan

Status: R1-R4 done (6 Dec 2026); R5 at deploy.

## Owner instructions (verbatim, 6 Dec 2026)

- "advice if we can skip the testing at the fixing phase and apply it at the merging phase only"
- After the advice (the bot runs the focused tests after the fixer pushes, alongside the review;
  tier T0 changes skip tests; no repeated base proofs): "ok , apply the enhancements then restart
  the loop , it stopped because of limit hit , reuse the agent context and worktrees"

## Roster

| Lane | Status | Acceptance | Verification |
|---|---|---|---|
| R1 Unblock runs stopped by the limit; Hagras has no agy | DONE | six runs requeued with their saved work; a missing harness is held like a limit, not an attempt | test_harness_limits; live requeue |
| R2 Claude session resume | DONE | a fix retried after a limit or timeout on the same Bot resumes the earlier Claude session in the new worktree, with the saved work applied; other harnesses or another Bot fall back to the saved work only | unit tests on argv and session copy |
| R3 Bot-run focused tests | DONE | the fixer pushes without running tests and names the affected tests on a TESTS line; the review plan runs them on a fixer machine through the CI runner at the same time as the review; a failure enters the review report as a blocking finding with the log | tests on job building and report merge |
| R4 Fixer prompt | DONE | fixers stop running tests; docs, help and plain configuration changes (T0) name no tests; no repeated base proofs | prompt review |
| R5 Deploy and restart | TODO | the loop runs on the new code; the first fix after a limit resumes its session | live events |

## Test record

- `python3 -m pytest -q tessallite_bot/tests` (automation/): 556 passed, 34 subtests, 20.8 s (6 Dec 2026).
