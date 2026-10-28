# Dispatch and upgrade recovery: fixer deep review

MODE: CHANGE_GATE. TIER: T3. Round 1 bounded review and round 2 remediation recheck.
Branch: `bot-integration`. Date: 2026-10-28. Implementer performed its own review;
no agents were delegated work.
Base: `b37b247114daa4373dc97bc05ca576553bff1a29`.
Reviewed implementation tree, before adding this report:
`c69f750651decda02c54e83c2e6904ebcffc31fd`.
Assigned scope: F2, F9, F3, F7, F10 and F11 from review P-20261028-008.

## Authority and feature overview

Read `README.md`, the documentation index, `docs/product/spec.md`, architecture
overview, execution, state and guardrail documents, the relevant user guides and
preceding retry reviews. `Documentation.md`, `AGENTS.md`, `CLAUDE.md` and
`docs/SPEC.md` are absent from the checkout. The README identifies the current
governing specification. The user's workplan governs scope, branch, testing,
isolation, issue updates, commit and push.

The expected business outcome is safe continuation: a review must deliver its
current report, a lost launch reply must neither duplicate work nor strand a new
dispatch after its machine returns, and upgrades must retain authorized historical
jobs and handovers. A rejected identifier batch must queue no partial work. Every
configured prompt delivery mode must retain the current instructions.

Issue Hub was queried explicitly with project and repository `tessallite-bot`.
The six supplied IDs were verified individually. A scoped active-issue lookup
returned exactly those six issues; none was registered again. All are in scope.

## Implementation map and shared callers

| Domain | Producer, consumer and observable result |
|---|---|
| Dispatch recovery | Coordinator commits dispatch folder and launch protocol before launch; standalone `launch.py` owns the process receipt and inherited lock; collection, Stop and Resume query the matching dispatch. Valid termination releases ownership, while unavailable or inconsistent evidence retains it. |
| Review evidence | Worker output is transferred into `reviews/<job>/attempt-<number>/`; controller-owned collection metadata is stored with the result; `loop_adapters.collect_review` consumes that attempt and emits counts and report evidence to the existing routine/UI paths. |
| Upgrade and authorization | Existing idempotent column migration precedes `team_changes.recover_placements` and task reconciliation. Job-linked handover history plus retired identity and currently permitted placement reconstruct `placement_json` and `machine_intent`; the existing planner and saved-plan constraints still decide retry eligibility. |
| Planning and prompt inputs | Identifier validation rejects unsafe/reserved batches; insertion preflights every artifact destination. Worker output cleanup precedes prompt creation; `agents.run_agent` consumes stdin, an argument or the prompt file as configured. |

Shared caller enumeration: `valid_job_id` serves planner validation, `JobView.short_id`,
job directories and insertion. The reserved-name restriction applies to new planning
and insertion, leaving safe historical components readable. `validate_jobs` serves
preview/create, planner interpretation (including amendments and follow-ups), and
Resume. `_review_dir` serves collection, outcome events and the review consumer.
`_worker_state` serves collection, Stop, Resume and `_worker_alive`; the new probe
belongs to that existing lifecycle. `recover_placements` runs before startup
reconciliation. `run_agent` remains the owner of prompt delivery for worker and
planner callers; its delivery contract was not duplicated.

## Complete findings and treatment

The six supplied findings are ACCEPTANCE-FAILURE, initially BLOCKING and now fixed
in lane `fixer`. Each violated a reachable existing outcome specified above.
The seventh entry is the complete additional finding from the own review. Its
root path is part of F7 and is captured in that existing issue. No concern was
discarded or deferred. Complexity confidence is high unless otherwise stated.

### F2 — Bug-12704

HIGH; complexity S (controller and review-consumer contract). Evidence:
`coordinator.py:_collect_job_result`, `_review_dir`, `_record_outcome` and
`loop_adapters.py:collect_review`. A shared local report survived retry and a
failed transfer still published completion. The impact was a stale clean verdict
approving a current HIGH report for the same SHA. The implemented root fix is an
attempt-specific destination, controller-owned transfer metadata and no terminal
result publication on failed report transfer. Legacy completed, original-attempt
reviews retain their historical location. Directory boundaries reject symlinks.
Clearing the shared report alone leaves overlapping evidence ambiguous; attempt
isolation plus an explicit successful transfer is the recommended option.
Guard: `test_bug12704_failed_clean_then_high_report_transfer_failure_cannot_approve`.
FIX-IN-PLAN; lane `fixer`; BLOCKING resolved; existing capture Bug-12704.

### F9 — Bug-12705

HIGH; complexity L (remote process lifecycle, controller recovery and restart
evidence). Evidence: `launch.py`, coordinator dispatch, `_dispatch_probe`,
`_worker_state`, `_collect_results`, `_try_stop` and Resume. Launch errors retained
ownership without any recoverable process identity, so jobs that never started or
died without results could reserve a checkout and branch forever. New dispatches
record their protocol before launch; the launcher records exact dispatch identity,
PID, process birth and boot identity while holding a lock inherited by the worker.
An unowned dispatch is fenced under that same lock before termination is reported.
A delayed launch refuses the fence. Stop checks the receipt and process birth and
uses a stable process handle before signalling. Verified replies are preserved
with local attempt evidence. Collection no longer skips PID-free jobs.
An SSH exit code or a PID file alone cannot exclude a delayed start or PID reuse;
the receipt, process lock and fence are the recommended option. Compatibility:
pre-protocol dispatches retain their original result/PID recovery; missing evidence
is never retrospectively invented or treated as proof of nonexecution.
Guards: `test_bug12705_*` exercise never-started and died-without-result dispatches
through disconnection, collection, Stop, Resume and controller restart; a real live
worker survives a lost reply and is stopped without a stored PID. Mismatched
payloads, receipts and process birth cannot authorize Stop. Delayed launches fail.
FIX-IN-PLAN; lane `fixer`; BLOCKING resolved; existing capture Bug-12705.

### F3 — Bug-12706

MEDIUM; complexity S (shared bounded-component grammar). Evidence:
`planner.py:valid_job_id` and unconditional startup task reconciliation. Safe
leading dot/hyphen IDs were rejected while historical completed and running jobs
were read, preventing service startup. The grammar now accepts bounded ASCII
components including those prefixes, while refusing `.`/`..`, separators, colons,
overlength values and symlink escapes. Migrating IDs would rewrite database and
artifact links unnecessarily; retaining safe components is the recommended option.
Guard: expanded `test_bug12683_baseline_ids_survive_startup_listing_and_collection`
names Bug-12706 and checks `-J1`/`.J1` in completed and running baseline-shaped
databases, startup, listing/API and collection. Existing unsafe-path guards remain.
FIX-IN-PLAN; lane `fixer`; BLOCKING resolved; existing capture Bug-12706.

### F7 — Bug-12707

MEDIUM; complexity M (historical authorization recovery). Evidence:
`team_changes.py:recover_placements` and startup/Resume placement consumers.
Baseline handover updated Bot, machine and harness but left the old machine
intent; adding a nullable placement column did not recover the authorization.
Retries therefore rejected the replacement. Recovery now requires a task linked
to the exact job, its recorded team-change owner/executor, the matching retired
Bot record, and a current replacement machine and allowed harness matching the
job. It stores that evidence and replacement intent before reconciliation.
Unknown, unrelated or inconsistent history remains blocked, and saved-plan
machine limits still apply. Parsing a global conversation or adopting a Bot's
current placement without linked history would widen authority; recovering the
existing job-linked record is the recommended option.
Guard: `test_bug12707_baseline_handover_recovers_only_job_linked_authority`
reproduces baseline `hand_on` database writes with no placement column, then tests
Stop/failure recovery, unrelated history, wrong executor/machine, saved limits,
permitted nonpreferred harnesses and revoked harnesses after restart.
FIX-IN-PLAN; lane `fixer`; BLOCKING resolved; existing capture Bug-12707.

### F10 — Bug-12708

MEDIUM; complexity S (identifier namespace and insertion preflight). Evidence:
`planner.py:reserved_job_id`, `validate_jobs`, and `Coordinator._insert_jobs`.
Metadata names such as `passes.json` were accepted as directories. Insertion
failed after earlier jobs were queued, leaving partial runnable work. New IDs
cannot occupy plan metadata names or the planner namespace, and any invalid or
duplicate identifier rejects the complete batch. Insertion preflights every
artifact destination before writing a job. Metadata names are compared without
case sensitivity. Catching only the late filesystem exception would leave partial
work; whole-batch validation and preflight are the recommended option.
Guards: `test_bug12708_*` check creation and amendment rejection, preserved workplan
and pass metadata, no dispatch, and a second destination collision preserving the
first destination and database. The prior dependency test now asserts the stronger
whole-batch rejection and still checks the unknown-dependency diagnostic.
FIX-IN-PLAN; lane `fixer`; BLOCKING resolved; existing capture Bug-12708.

### F11 — Bug-12709

LOW; complexity XS (cleanup ordering). Evidence: `worker.py:execute_job`, cleanup
before prompt construction. Output cleanup ran after writing the current input,
so accepted `output_file="prompt.txt"` deleted that input. Cleanup now precedes
current prompt creation, preserving both stale-output protection and accepted
configuration. Rejecting the existing filename would break a usable configuration;
ordering cleanup before inputs is the recommended option. Guard:
`test_bug12709_output_named_prompt_preserves_current_input`, parameterized over
stdin, argument and file delivery, with stale output and stale message present.
FIX-IN-PLAN; lane `fixer`; BLOCKING resolved; existing capture Bug-12709.

### SR1 — preferred harness overconstrained the F7 migration

MEDIUM; complexity XS (one predicate and positive/negative regression cases).
INTRODUCED; BLOCKING, resolved. Evidence: the first recovery implementation compared
the job harness to `config.operator_harness(bot)`, which selects a preference.
Supported-state witness: an authorized baseline handover, followed by a preference
change while the recorded harness remains in `allowed_harnesses`. The violated
contract was recovery of that authorized job through the planner's allowed-harness
rules. The root cause was treating preference as authorization. The impact was
another blocked Stop/failure retry after upgrade. The recommended and implemented
fix uses `operator_harnesses(bot)` membership; the planner still verifies actual
machine availability and every other retry constraint. Ignoring the harness check
would also accept revoked authorization and is rejected as an alternative.
Two new `preferred_changed` cases failed against the first implementation (exit 1);
the matching `revoked_harness` cases ensure the correction does not widen access.
FIX-IN-PLAN; lane `fixer`; existing capture Bug-12707, same assigned recovery path.

## Business verification traces

1. Failed clean review → retry at the same SHA → successful HIGH review → failed
   report transfer: no completion/approval is accepted. Restored transport saves the
   current attempt's report and returns HIGH=1; the old clean report remains historical.
2. Lost launch acknowledgement → machine unavailable → reservation retained →
   controller restart → machine answers: the process lock/receipt establishes live
   or terminated ownership. Never-started/crashed workers fail or stop and Resume
   queues a fresh attempt; the old dispatch cannot subsequently start.
3. Baseline completed/running jobs named `-J1` and `.J1` → schema migration → startup,
   list/API and terminal result collection succeed with their existing references.
4. Baseline team handover → Stop or failed job → upgrade → linked history recovery
   → existing planner and saved-plan validation → replacement machine retry.
   Unrelated history, revoked harnesses and saved machine limits still refuse it.
5. Valid first job plus reserved second ID → creation/amendment validation → no new
   queued job, preserved metadata and no partial dispatch.
6. Stale `prompt.txt` output → cleanup → current prompt → stdin/arg/file harness →
   current result, rather than a missing-input failure or stale message.

## Security, reliability and architecture assessment

The review traced dispatch identities, receipt locking, delayed starts, PID reuse,
Stop signalling, loss of connectivity, startup ordering and all modified shared
callers. No signal is authorized from a new dispatch's unverified numeric PID.
Evidence mismatch and transport failure fail closed. Historical placement is
reconstructed before the existing planner authorizes work, and saved-plan limits
remain in force. The metadata namespace cannot overlap new job directories.

The implementation adds one standalone lifecycle helper to the existing worker
transport, not another scheduler or service. Process receipts and fences are owned
there; the coordinator consumes them through its existing recovery paths. It reuses
the existing column migration, task history, planner authorization and attempt
archive. Git ownership, protected branches and exact-base WIP rules are unchanged.
No frontend flow, dependency, deployed configuration or protected service change
is required. Existing CLI, API, routine, event and UI consumers observe the corrected
job states and report evidence. No new internationalization or accessibility surface
was introduced. Architecture assessment: compliant with the governing scope.

Pre-protocol jobs cannot gain process evidence that was never recorded. They keep
the conservative legacy behavior; this review does not claim that a missing legacy
PID alone can prove termination. Actual systemd/SSH services were not started;
shared launch/probe logic was exercised with real local detached processes in
disposable test containers. No production bot or existing stack was used.

## Test assessment and promotion

Permanent guards are in `test_dispatch_recovery_review.py`, the expanded baseline-ID
cases in `test_integration_retry_review.py`, and the strengthened whole-batch case
in `test_enhancement_review.py`. The tests above are the `tests_to_promote` items;
all are included with this fix. No scratch-only discovered defect was left unguarded.
The lost-reply test models unavailable probe transport at the remote-command boundary;
separate real-process guards cover a reachable live worker, termination and fencing.
No test was skipped or narrowed to obtain green.

Observed validation before the final recheck:

| Run | Observed result | Log under `../scratch/` |
|---|---|---|
| Initial focused direct callers | exit 1; 236 passed, one old partial-batch expectation failed | `focused.log` |
| Focused corrected contract and new process evidence guards | exit 0; 71 passed | `focused-recheck.log` |
| Selected new guards on isolated base export | expected exit 1; 25 failed, 6 passed, 31 deselected | `base-regressions.log` |
| Lost-reply guard at the transport boundary | exit 0; 1 passed | `transport-guard.log` |
| First full suite | exit 0; 519 passed, 3 subtests passed in 183.10 seconds | `full-suite.log` |
| SR1 before correcting the preference predicate | expected exit 1; 2 failed, 38 deselected | `preferred-harness-red.log` |

The base comparison exported only `b37b247114daa4373dc97bc05ca576553bff1a29`
to `../scratch/base`; it ran only the new regression selection, not the full base
suite. Every assigned finding has a positive failing witness there. The additional
SR1 guards fail on the first implementation before the predicate correction.

The required full command is:

```bash
docker run --rm -v "$PWD:/w" -w /w python:3.12 bash -c 'pip install -q -e ".[test]" && cd automation && python -m pytest -q tessallite_bot/tests'
```

Full-suite risk: shared coordinator/planner contracts, a persisted launch-protocol
column and historical placement migration. The second full run was required by the
SR1 code correction. Its final result is recorded below.

## Single remediation plan and round 2 recheck

REMEDIATION PLAN: P-20261028-009. SOURCE REPORT: user review P-20261028-008 and this
own review. OBJECTIVE: safe review evidence, launch recovery and upgrade continuation.
COVERAGE: F2, F9, F3, F7, F10, F11 and SR1 → FIX-IN-PLAN → lane `fixer`.
LANES: `fixer`, serialized; files are the coordinator, launch helper, review adapter,
planner, team changes, worker, their regression tests and execution/state/user guides.
Correlation: these share job identity, lifecycle, placement and artifact contracts.
Risk T3; complexity L; acceptance is the permanent guards and required full suite.
DEPENDENCIES: fix HIGH evidence/launch paths first, then identifier/placement/prompt
paths, then one own review and the SR1 correction/recheck, tests and external closeout.
CRITICAL PATH COMPLEXITY: L due to dispatch/process and restart evidence.
EXECUTE-REVIEW-LOOP HANDOFF: one complete plan with the above serialized lane, all
seven finding records, full report, tests and existing issue capture; no delegation
or additional implementation lane was invoked for this user-authorized fixer task.

Round 1 reread the implementation diff twice and traced all six assigned outcomes.
It found SR1, reproduced it and corrected it. Round 2 is limited to that predicate,
the linked-history/planner consumers and positive/revoked-harness guards. Unchanged
implementation maps and base proofs are reused. The final implementation still
contains every intended fix; there is no deferred or out-of-scope assigned finding.

## Bounded completeness inventory

The authority is the supplied six-finding workplan plus the governing specification's
review/recovery, machine isolation and authorization contracts. This is a bounded
fix, not certification of every product feature.

| Promised outcome | Applicable surfaces | Evidence | Classification |
|---|---|---|---|
| Current report required for approval | worker → collection → routine/report UI | F2 guard | DELIVERED |
| New PID-free dispatch recovery without duplication | dispatch, collection, Stop, Resume, restart, fleet ownership | F9 guards | DELIVERED |
| Safe historical IDs remain readable | startup, listing/API, collection | F3 expanded guards | DELIVERED |
| Authorized historical handover survives retry | migration, task history, Stop/failure, planner, saved limits | F7/SR1 guards | DELIVERED |
| Rejected batches cannot dispatch partial work | create, amend, insertion, scheduler | F10 guards | DELIVERED |
| Current prompt survives output cleanup | stdin, argument and file harnesses | F11 guards | DELIVERED |

The required final suite is green. No missing product surface was substituted by
backend-only evidence; the existing surfaces consume these lifecycle contracts.
Bounded implementation completeness: COMPLETE. Issue evidence updates, commit and
push follow this review; their actual outcomes belong in the final delivery response.

## Review outcome packet

```text
REVIEW_OUTCOME_PACKET:
  shared_handoff: docs/verification/dispatch-recovery-review.md
  report_section: Dispatch and upgrade recovery / rounds 1 and 2
  implementer_handoff: FULL_REPORT (this entire artifact)
  finding_routes:
    F2 -> EXISTING Bug-12704; full F2 record and test_bug12704_* above
    F9 -> EXISTING Bug-12705; full F9 record and test_bug12705_* above
    F3 -> EXISTING Bug-12706; full F3 record and expanded baseline-ID guards above
    F7 -> EXISTING Bug-12707; full F7 record and test_bug12707_* above
    F10 -> EXISTING Bug-12708; full F10 record and test_bug12708_* above
    F11 -> EXISTING Bug-12709; full F11 record and test_bug12709_* above
    SR1 -> EXISTING Bug-12707; full SR1 record and preferred/revoked cases above
  other_outputs:
    implementation_map: IMPLEMENTER_FULL_REPORT
    business_security_reliability_architecture_assessments: IMPLEMENTER_FULL_REPORT
    per_item_assessments: IMPLEMENTER_FULL_REPORT
    tests_to_promote: IMPLEMENTER_ACTION (included with the fix)
    verification_gaps: IMPLEMENTER_FULL_REPORT
    remediation_plan: IMPLEMENTER_ACTION (implemented)
  reconciliation: seven records, six existing scoped issues; no duplicate issue,
    omitted finding or deferred assigned item; every substantive section retained
```

## Final verification and verdict

The exact full-suite command above exited 0: **523 passed, 3 subtests passed in
182.81 seconds**. Log: `../scratch/final-full-suite.log`. The only pytest warning
is the installed Starlette/httpx dependency deprecation. No dependency was changed.
The final full run includes the allowed-nonpreferred and revoked-harness cases and
the transport-boundary lost-reply guard.

Every test container used `--rm` on the configured daemon. The post-test container
listing contains only the three containers seen before testing; all test containers
were removed. No application stack was deployed, and no stack ports, volumes or
networks were created. The running bot, its configuration/state and its service were
not accessed or changed. Scratch exports and logs remain next to the worktree under
`../scratch/`. `git diff --check` passed.

Seven complete finding records are resolved in the six supplied issue captures;
zero unresolved blocker, unregistered issue, deferred item or verification gap
remains within this bounded implementation. The final recheck found no additional
defect, and all original fixes remain present in the reviewed implementation tree.

```text
MODE: CHANGE_GATE | ROUND: 2 | TIER: T3
BLOCKING: 0   REGISTER: 0   ENHANCEMENT: 0   ARCHITECTURE-DECISION: 0   UNVERIFIED: 0
VERDICT: PASS (zero unresolved blocking findings)
```
