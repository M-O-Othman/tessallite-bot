# Retry and integration recovery review

Mode: CHANGE_GATE. Risk: T3 (authorization, work preservation and Git ownership).
Branch: `enhancement`. Base: `e1a31aef38c87e5047179cd4efab6d937fcaef2a`.
Reviewed implementation tree: `07deb210f45151c4871c8d16d7f0a908fb6f55d3`
(before adding this report). Scope: the supplied F1–F12 review and direct callers.
Date: 2026-10-27. Reviewer: the implementing fixer, performing its own deep review.
Round 1: complete bounded inspection; round 2: remediation and regression recheck.

## Authority and purpose

Read `README.md`, `docs/README.md`, `docs/product/spec.md`, architecture overview,
execution, state, guardrails and routines documents. `Documentation.md`, `AGENTS.md`,
`CLAUDE.md` and `docs/SPEC.md` are absent from this checkout. The README names
`docs/product/spec.md` as governing. No external issue tracker is prescribed; this
report retains the findings and their outcomes.

The owner must be able to retry failed work without widening authorization, losing
unfinished edits, disturbing another worktree or resubmitting a stopped job. Merge
recovery must review integration drift promptly and stop on deletion of a previously
recorded target. This is a fix to those existing workflows, not a claim that all
future product phases in the specification have been delivered.

## Implementation map and business traces

- CLI and plan API call the same coordinator Resume, Stop and Approve methods.
  The coordinator persists validation intent, reuses `planner.validate_jobs`, restores
  flexible placement through `fleet.place_job`, and projects outcomes into the task ledger.
  Plan API and operation cards read the same guarded artifacts and recorded retry error.
- Coordinator migrations add nullable original machine and approval intent. New jobs
  always record both; legacy machine assignments remain explicit when their origin is
  unknown, and legacy writing jobs with unknown approval intent require approval.
- Worker results provide actual branch, final SHA, attempt and worktree identity. Resume
  verifies and archives patches, puts their bytes in `resume.json`, and sends recorded
  identity in the payload. The worker validates branch ownership before detaching anything.
- `wip_carry` saves a complete patch from the attempt's start, plus edits beyond its local
  tip when it made commits. A verified branch continuation uses the latter; a new checkout
  uses the complete patch. Required work must apply at its exact base before the agent runs.
- `loop_driver` removes drift cooldown and distinguishes an absent first target from a
  deleted recorded target. `loop_git.merge_into` retains its exact-target check.
- User help describes retry validation and preservation. Routine architecture describes
  immediate drift admission and the operator path after deletion.

Concrete traces checked: an unmentioned explicit machine stays blocked; a repaired
approval-required job queues but cannot dispatch until approval; an `any` job retries
on an alternate eligible worker; local commits, tracked edits and new files survive a
failed job's cleanup; exceptions during result collection also save work; an independent
worktree keeps its attachment and files; a busy-lock result followed by Stop ends STOPPED;
a saved terminal failure defeats an apparently live PID; blocked-only amendments change
DONE to BLOCKED; invalid persisted IDs and artifact symlinks cannot escape; empty plans
remain failed; the next scheduler pass enrols integration drift; deletion blocks and
reports once without recreating the target.

## Supplied findings: complete disposition

All rows are FIX-IN-PLAN, routed to the implementing fixer, and resolved in this change.
F1–F4 are HIGH; F5–F12 are MEDIUM. Relationship: ACCEPTANCE-FAILURE on the assigned
production path. Blocking while unresolved. Complexity confidence is high.
The permanent guards below are in `automation/tessallite_bot/tests/test_retry_review.py`.

| ID | Root cause and impact | Remediation and evidence | Complexity / lane | Guard name prefix |
|---|---|---|---|---|
| F1 | Blanket validation relaxation authorized explicit assignments absent from the workplan. | Persist `machine_intent`; normal validation in `coordinator._resume` at line 1596. | M / retry | `test_f1_` |
| F2 | Initial blocking discarded required approval, allowing a later retry to write. | Persist `needs_approval` and required status even for blocked jobs; preserve granted approval. `_insert_jobs` line 499 and `_resume`. | M / retry | `test_f2_` |
| F3 | Retry archived results without carrying patches, losing unfinished edits after cleanup. | `_prepare_retry` line 935 verifies size, base and checksum, archives evidence and constructs required resume data. Worker collection exceptions also save WIP at line 761. | M / carry | `test_f3_` |
| F4 | Any matching local dynamic branch was treated as owned; a foreign worktree could be detached. | Worker line 418 checks plan, job, machine, attempt, branch tip and expected previous worktree; `_free_branch` accepts only that owned path. | M / carry | `test_f4_` |
| F5 | Stop treated a second nonterminal busy-lock result as successful termination. | `_try_stop` line 1523 requires a terminal result or confirms death and writes STOPPED; uncertainty retains RUNNING ownership and pending Stop. | S / retry | `test_f5_` |
| F6 | Old PIDs were consulted before saved terminal results, re-adopting completed attempts. | `_resume` reconciles local/remote terminal results before liveness and clears old ownership on retry. | S / retry | `test_f6_` |
| F7 | Merge drift release imposed cooldown before admission could enrol review. | `_run_threaded` line 482 invalidates fetch and releases with zero pause. Next scheduler pass exercises real admission. | S / integration | `test_f7_` |
| F8 | A missing previously trusted target was mistaken for first creation, trapping merge retries. | `_merge_allowed` line 200 retains recorded trust SHA, marks untrusted, blocks and reports restoration/review to the owner once. Real remote deletion exercised. | S / integration | `test_f8_` |
| F9 | Selected placement overwrote flexible assignment intent, pinning retry to an unavailable worker. | Restore recorded `any`; real WIP failover also transports local commits as changes when a matching base exists. | M / retry | `test_f9_`, `test_f3_` |
| F10 | Only queued amendment jobs reopened a terminal parent, leaving blocked work under DONE. | `_amend` line 425 reopens for any new work and synchronizes state; explicit plan Stop remains preserved. | S / retry | `test_f10_` |
| F11 | Only newly inserted identifiers were checked, allowing legacy traversal at later boundaries. | `JobView.short_id`, `plan_dir`, `_job_dir` line 258, `_review_dir`, stored result checks and direct read callers validate containment and reject artifact symlinks before access. | M / retry | `test_f11_` |
| F12 | Resume activated plans without jobs, which state synchronization could not finish. | `_resume` rejects empty plans before activation. | XS / retry | `test_f12_` |

Options and implementation considerations: use the existing planner and fleet contracts
rather than duplicate authorization or placement. Disabling validation is unsafe; pinning
all retries would break F9. Required patch restoration is preferred to warning and running
without work. Preserving both complete and tip-relative patches supports portability
without resetting existing commits. For F4, refusing unknown ownership is the only safe
option without new ownership evidence; branch-name inference is insufficient. For F8,
operator restoration/review is smaller and safer than automatically recreating deleted
history. F5, F6, F10–F12 have no credible alternative identified that preserves their
stated state and containment invariants with less change. Migration defaults fail closed;
existing approval grants survive. No authorization, Git or patch failure is converted into
permission to proceed.

## Additional self-review findings and remediation

- **SR1 — HIGH, M, INTRODUCED, BLOCKING then resolved (carry lane).** Initially selecting
  the tip-relative patch in the coordinator could fail after fleet failover or lose the
  local commits on a new checkout. Evidence: producer in `_prepare_retry` and consumer
  in `worker.execute_job`; `test_f3_resume_restores_real_failed_work_after_worktree_cleanup`
  now covers fixed, dynamic, failover and exceptional completion, with/without commits.
  Root cause: selection occurred before branch ownership was known. Fix: verify and carry
  both variants; select only after verifying reuse of the previous branch. Alternative:
  pin every dynamic retry, which prevents useful safe failover; both variants are preferred.
  Preserve exact-base checks and old archives. Capture: this report; FIX-IN-PLAN.
- **SR2 — HIGH, M, ACCEPTANCE-FAILURE, BLOCKING then resolved (carry lane).** Exception
  handling could omit WIP saving, and an empty complete patch could hide edits undoing a
  local commit. Evidence: worker's exceptional exit and `wip_carry.save_wip` early return.
  Fix: save failed work in `finally`, retaining the worktree on save errors; record the
  tip-relative patch even when the complete change is empty. The exceptional completion
  cases and `test_f3_retry_preserves_edits_that_undo_a_local_commit` are permanent guards.
  No credible alternative identified: retaining an old folder alone does not feed the new
  worktree. Capture: this report; FIX-IN-PLAN; confidence high.
- **SR3 — MEDIUM, S, ADJACENT-PRE-EXISTING, required-suite failure then resolved (fixtures
  lane).** Four Git tests depended on global commit identity. A clean base container
  reproduced their failures. Test repositories now configure synthetic local identity,
  enabling the actual prohibited commits and preserving every policy assertion. A global
  configuration workaround would hide the fixture dependency; local setup is preferred.
  Evidence: `TestWorkerRepositoryGuards._make_repo`, first/full base logs below.
  Capture: this report; FIX-IN-PLAN; confidence high.
- **SR4 — MEDIUM, S, ADJACENT-PRE-EXISTING, required-suite failure then resolved (fixtures
  lane).** The Stop test assumed container PID 1 reaped the killed grandchild; the base
  reproduced its failure. Its worker now reaps the signalled child, retaining the assertion
  that the PID disappears. Treating a zombie as a pass would weaken that assertion and was
  rejected. Evidence: `test_stop_ends_the_worker_and_the_agent_it_started`.
  Capture: this report; FIX-IN-PLAN; confidence high.
- **SR5 — MEDIUM, S, ADJACENT-PRE-EXISTING, required-suite failure then resolved (fixtures
  lane).** The detached-process test published a shell's child PID before the child finished
  starting, racing the process sweep. The first full run failed here; the focused base
  run passed. A pipe handshake now proves the detached child is running before the agent
  exits; the exact stopped-PID and no-running-child assertions remain. Adding an arbitrary
  delay would remain racy, so explicit readiness is preferred. Evidence:
  `test_a_process_the_agent_detached_ends_with_the_job`. Capture: this report;
  FIX-IN-PLAN; confidence high.

No other findings or unverified concerns remain in the bounded final recheck.

## Security, reliability, architecture and test assessment

Specification section 7 and architecture guardrails require machine authorization,
branch ownership, exact commits and no guessing. Validation stays with the planner;
Git ownership is proved before detachment; incomplete saved work blocks execution.
The new artifact guard is consumed by dispatch, collection, retry, logs, task projection,
operation cards, loop collection and plan presentation. State is persisted in the existing
database and artifacts; restarts do not rely on in-memory placement intent. The integration
admission change retains the exact-target merge guard and never force-pushes.

The tests exercise real isolated Git repositories, worktree cleanup, local worker result
collection, patch restoration and remote branch deletion. Mocks are limited to controlled
liveness, process/result races and adapter outcomes; they do not bypass patch application
or Git ownership checks. Existing tests retain their assertions. No new UI interaction,
translation system or accessibility surface is introduced; existing API/CLI actions and
status cards consume the corrected coordinator behavior. Help is updated.

Limit: saved work still requires its exact starting commit. A changed base or missing legacy
ownership evidence blocks for operator attention. Unknown legacy placement is kept explicit;
unknown legacy writing approval fails closed. Those are safety limits of the existing
execution contract, not silently guessed assignments.

## Single remediation plan and review outcome packet

Plan ID: retry-review-20261027. Source: supplied review plus this self-review.
Objective: resolve F1–F12 and SR1–SR5, prove full-suite success, commit and push only enhancement.
Coverage: retry = F1,F2,F5,F6,F9,F10,F11,F12; carry = F3,F4,SR1,SR2;
integration = F7,F8; fixtures = SR3,SR4,SR5. All FIX-IN-PLAN; all implemented.

| Lane | Files and shared contracts | Risk / complexity | Acceptance |
|---|---|---|---|
| retry | coordinator, guarded artifact consumers; validation intent, jobs schema, approval, plan state | T3 / M | F1,F2,F5,F6,F9–F12 guards |
| carry | coordinator, worker, wip_carry; resume payload, previous identity and binary patches | T3 / M | real cleanup/retry/failover and foreign-worktree guards |
| integration | loop_driver; integration trust and scheduler admission | T2 / S | next-pass review and real deletion guards |
| fixtures | test repository and process fixtures; local identity and child readiness/reaping | T1 / S | unchanged policy and process outcome assertions |

Execution order: retry -> carry -> fixtures -> integration -> combined suite -> bounded
recheck -> commit/push. Carry depends on retry's persisted intent and attempt payload;
fixtures support reliable combined evidence. Retry/carry serialize their shared coordinator
contract. Integration is independent, but this implementation used one sequential fixer.
Critical path: M; confidence high after real Git and cleanup tests. No product decision or
follow-up lane remains. Re-execution handoff: execute the plan above with the existing
execute-review-loop contract, preserving these outcomes and tests; no work remains to
redispatch if final verification is green.

`tests_to_promote`: all finding guards are already implemented in
`automation/tessallite_bot/tests/test_retry_review.py`; fixture changes are in their original
test modules. No scratch-only guard is needed.

REVIEW_OUTCOME_PACKET:
- shared_handoff: docs/verification/retry-review.md
- report_section: Retry and integration recovery review / final recheck
- implementer_handoff: FULL_REPORT, this exact document
- finding_routes: F1,F2,F3,F4,F5,F6,F7,F8,F9,F10,F11,F12,SR1,SR2,SR3,SR4,SR5 -> IMPLEMENTER, resolved
- other_outputs: implementation map, business traces, security/reliability/test/architecture
  assessments, guards and the single remediation plan -> IMPLEMENTER, in this document

## Verification and completeness

`git pull --ff-only origin enhancement` exited 0, already current at the base above.
The first required full-suite container exited 1: 377 passed, six failed, three subtests.
The focused base check exited 1: five failures reproduced, two parametrized cases passed.
The second required full suite exited 0: 387 passed, three subtests, one deprecation warning.
Logs are in the worktree's sibling scratch directory: `retry-full-suite.log`,
`retry-base-check.log`, `retry-full-suite-2.log` and `retry-full-suite-3.log`.

Exact required full-suite command (output redirected to the named scratch logs):

```bash
docker run --rm -v "$PWD:/w" -w /w python:3.12 bash -c 'pip install -q -e ".[test]" && cd automation && python -m pytest -q tessallite_bot/tests'
```

Final required run exited **0**: **392 passed, 3 subtests passed, 1 deprecation warning**
in 113.60 seconds. `git diff --cached --check` exited 0. The second diff read and bounded
remediation recheck found no unresolved blocker. Deep-review verdict: **PASS**.
The implementation tree above is unchanged; this report is the only subsequent addition.

Only disposable test containers were started. They publish no ports or additional named
volumes. Existing containers were listed before testing; `ss -ltn` could not run because
`ss` is absent (exit 127). No deployed application stack was needed, no existing stack
was used, and no live bot configuration, state or service was accessed.

Completeness claim: this twelve-finding repair, under specification sections 6–7 and the
owner's workplan. F1–F12 each have code and permanent regression evidence above. Applicable
surfaces are persisted intent, coordinator API/CLI behavior, worker artifacts, scheduler
admission, user help and full tests. No new frontend feature was promised by this repair.
Arithmetic: 12 assigned findings = 12 implemented + 0 deferred + 0 unaccounted.
Feature completeness: **COMPLETE for the assigned twelve-finding repair**. Classification:
F1–F12 = DELIVERED, supported by their permanent guards and the green combined suite.
Parent execution arithmetic before Git closeout: 12 fixes and self-review delivered;
commit and enhancement-only push remain. No deferred deliverable, open assigned bug,
missing guard or unaccounted surface remains. This does not certify future v3 phases.
