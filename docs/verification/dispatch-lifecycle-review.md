# Dispatch lifecycle and collection: fixer deep review

MODE: CHANGE_GATE. TIER: T3. Round 1 complete bounded review and round 2
remediation recheck. Branch: `bot-integration`. Date: 2026-10-28.
Base: `891dc775d0f3eb99681689aadd2de7655a05138d`.
Pinned implementation tree, excluding this report:
`3a221e4eb32bd1b40ff7dba178fc794c33b756ce`.
Scope: F9, F12–F17 in the user's integration review and their direct callers.
The fixer performed the review herself; no agents were delegated work.

## Authority and intended outcome

The user's workplan controls branch, task, isolation, testing, issue updates,
commit and push. Read `README.md`, `docs/README.md`, `docs/product/spec.md`,
architecture overview, execution, state/data, guardrails, usage and the preceding
recovery review. `AGENTS.md`, `CLAUDE.md`, `Documentation.md` and `docs/SPEC.md`
are absent. The README identifies the current governing specification.

The owner must be able to recover an interrupted dispatch without overlapping
writers or losing saved work. Stop must terminate a waiting checkout hook while
letting its worker capture ownership and unfinished work. Upgrades must retain
safe historical retries and already collected reviews. A failed artifact transfer
must remain retryable through scheduler collection, Stop and Resume.

The seven supplied Issue Hub records were individually queried with explicit
project/repository `tessallite-bot`; all were OPEN and in scope. No duplicate
records were created. The active-issue lookup returned those same seven records.

## Implementation map and callers

| Domain | Producer → consumer → observed outcome |
|---|---|
| Dispatch lifecycle | Coordinator persists dispatch ownership → standalone launcher holds its lock, records birth and injects an inherited dispatch marker → recovery probe verifies payload/process evidence → collection, Stop and Resume retain or release reservations. Legacy probes fence the direct entry point and persist `legacy-fenced-v1`. |
| Process discovery | `job_sweep.marked_process_evidence` captures birth before/after marker inspection → launch recovery combines those receipts, verified worker ancestry and prior members → stable process handles signal the same processes. Detached agents retain their marker. |
| Configuration | `AgentConfig` and configuration load validate output names; worker also validates direct payloads → output cleanup and result publication cannot replace execution controls. Configuration save uses the same loader. |
| Collection/review | Worker terminal result and artifact names → coordinator downloads report and both saved-work patch forms → completion publication → routine review/fix consumers, events, task ledger and existing API/UI state. A pending transfer publishes no synthetic terminal outcome. |
| Historical planning | Resume reads persisted IDs → planner permits those safe existing IDs while revalidating all other policy/constraints → only unfinished eligible jobs are queued. New allocations retain reserved-name rejection. |
| Historical review | Baseline DONE result plus first-attempt shared report → loop review consumer distinguishes absence of launch protocol from current protocol collection evidence → restart polling completes the existing review step without spending another attempt. |

Caller enumeration: `_worker_state` serves collection, Stop, Resume and
`_worker_alive`; `_dispatch_probe` is their verified lifecycle path.
`_collect_job_result` serves scheduler collection (including its second check),
Stop (both checks), and Resume; every caller handles pending collection.
`marked_processes` remains the PID-list compatibility wrapper used by worker
cleanup; recovery consumes birth-bearing evidence. `AgentConfig` is shared by
configuration, worker and agent/planner/tool callers, so its filename invariant
is checked with the full suite. `validate_jobs` serves interpretation, create,
preview, amendments, follow-ups and Resume; only Resume supplies the trusted
persisted-ID allowance. `_review_dir` serves collection, events and the routine
consumer; current-protocol reviews still require current-attempt collection.

## Complete findings and dispositions

All entries below were BLOCKING during implementation and are resolved. The
supplied findings are ACCEPTANCE-FAILURE; R1–R5 are INTRODUCED self-review
findings in the remediation, also resolved. No concern was discarded, deferred,
waived or routed out of scope. Complexity estimates have high confidence.

### F9 — Bug-12717

HIGH; complexity L (upgrade fencing and remote process lifecycle); lane L.
Evidence: `coordinator.py:1337`, `:1383`, `launch.py:132` and the upgrade tests.
Root cause: a null historical protocol and missing PID prevented any liveness
query. Impact: checkout and branch ownership could remain reserved forever.
Fix: verify identity, checkout, branch and harness in the original payload;
atomically replace the old direct worker entry point with a refusal; inspect
already loaded workers, descendants and marked agents; persist the verified
location/protocol before subsequent collection. Unreachable or inconsistent
evidence retains ownership. A mismatched interpreter also fails closed.
Options: inferring death from a missing PID allows delayed launches; merely
adding a PID file does not fence them. Entry-point fencing plus verified process
evidence preserves the legacy launch contract. Guards:
`test_bug12717_baseline_pidless_upgrade_reconnect_fences_and_recovers` covers
never-started/dead workers, both historical directory forms, upgrade, offline
recovery, restart, collection, Stop, Resume and refusal of delayed starts;
`test_bug12717_unverified_legacy_payload_cannot_fence_or_stop` checks mismatches.
Treatment: FIX-IN-PLAN; BLOCKING resolved; existing capture Bug-12717.

### F12 — Bug-12718

HIGH; complexity M (signal propagation and terminal capture); lane L.
Evidence: `launch.py:_processes`, `probe`, `worker.py` allocation/finally paths.
Root cause: only the worker received TERM while allocation masked it. Impact:
a blocking hook prevented Stop and Resume indefinitely. Fix: capture verified
worker descendants and signal Git/hooks before the worker; retain root identity
and restrict escalation to the original descendants while capture completes.
Options: unmasking worker allocation can lose worktree ownership; killing the
whole group without verification lacks birth protection and misses detached
agents. Verified member signals preserve capture and isolation. Guard:
`test_bug12718_coordinator_stop_interrupts_checkout_hook_and_resume_succeeds`
executes a real blocking hook under both current and baseline launches, stops
through the coordinator, verifies branch/worktree/WIP evidence and completes a
fresh resumed worker. FIX-IN-PLAN; BLOCKING resolved; Bug-12718.

### F13 — Bug-12719

HIGH; complexity L (crash/restart ownership and process identity); lane L.
Evidence: `launch.py:68`, `job_sweep.py:31`, collection publication guard.
Root cause: releasing the worker's descriptor was mistaken for termination of
its agents. Impact: orphaned agents could write or push after branch release.
Fix: inherit a dispatch marker across worker exec, retain the baseline agent
marker, exclude zombies, capture birth-bound evidence and prior verified
members, and require an empty verified process set before fencing/releasing.
Even an available terminal result waits for that proof. Stop uses pidfds and
rechecks birth before signalling; escalation also handles detached survivors.
Options: descriptor inheritance alone is defeated by normal close-on-exec
subprocess behavior; a process group misses detached children. Existing marker
ownership plus birth receipts covers both and reuses the sweep owner.
Guard: `test_bug12719_worker_killed_after_lost_ack_retains_live_agent_and_detached_child`
checks collection and Resume after worker SIGKILL with a live agent and a
TERM-ignoring child in another session, then actual termination and retry.
FIX-IN-PLAN; BLOCKING resolved; Bug-12719.

### F14 — Bug-12720

HIGH; complexity M (shared configuration and worker validation); lane C.
Evidence: `models.py:31`, config load and worker preflight. Root cause: output
cleanup could unlink a live execution-control inode. Impact: probes could
incorrectly release a live worker's reservation. Fix: reject paths and reserved
execution/collection/retry filenames, result/output collisions and dispatch
marker overrides at configuration load/save; validate direct worker payloads
before cleanup or lock acquisition. Options: isolating all outputs changes the
established artifact contract, including supported prompt-file output. A shared
reserved namespace is smaller and preserves that contract. Guards:
`test_bug12720_control_outputs_rejected_at_config_load` and
`test_bug12720_result_and_marker_configuration_cannot_replace_control_evidence`.
Existing prompt delivery/output guards remain unchanged. FIX-IN-PLAN;
BLOCKING resolved; Bug-12720.

### F15 — Bug-12721

MEDIUM; complexity M (collection producer/consumer contract); lane A.
Evidence: `coordinator.py:1499`, scheduler, Stop and Resume call sites.
Root cause: False represented both absent results and incomplete artifact
transfers. Impact: dead-worker handling overwrote a real outcome with synthetic
failure and lost access to its report/WIP. Fix: a validated result with an
incomplete report or patch transfer returns pending; all callers keep its
reservation and retry. Decode failure also retains patch collection. Options:
a permanent terminal failure or a retry flag nobody consumes cannot recover the
report. An explicit third collection result preserves the existing missing-result
contract. Guard: `test_bug12721_scheduler_retries_incomplete_artifact_transfer`
covers an exited worker, report/patch transport failure, tick/Stop/Resume and
restored transport with original result and saved work. FIX-IN-PLAN;
BLOCKING resolved; Bug-12721.

### F16 — Bug-12722

MEDIUM; complexity S (planner/Resume compatibility); lane I.
Evidence: `planner.py:219`, `coordinator.py:_resume`. Root cause: new allocation
restrictions were reapplied to all historical job identifiers. Impact: completed
`planner-old` rejected the whole retry batch and blocked J2. Fix: Resume supplies
only its existing safe persisted IDs to validation; creation/insertion retain
reserved-name checks, and path, placement, dependency, approval and saved-plan
constraints remain enforced. Options: skipping DONE jobs entirely complicates
dependency validation and does not preserve eligible historical failed jobs.
The explicit trusted-ID allowance handles both. Guard:
`test_bug12722_resume_preserves_historical_reserved_identifier_without_allowing_new_allocations`
covers DONE/FAILED historical jobs, restart, J2 dependency and rejection of a new
reserved submission. FIX-IN-PLAN; BLOCKING resolved; Bug-12722.

### F17 — Bug-12723

MEDIUM; complexity S (review-consumer upgrade evidence); lane A.
Evidence: `loop_adapters.py:225`. Root cause: dispatch directory presence was
used as proof of the newer collection protocol. Impact: valid baseline reviews
consumed failure/retry budget after restart. Fix: recognize protocol-free,
first-attempt completed reviews at their original shared report location;
current protocols and retries still require collection metadata. Options:
relaunching/recollecting a completed review unnecessarily consumes resources or
requires transport that baseline completion already satisfied. Existing local
first-attempt collection evidence is sufficient. Guards:
`test_bug12723_restart_after_baseline_collection_polls_same_review_without_another_attempt`
executes restart/recovery/polling with no retry or review launch;
`test_bug12723_current_protocol_cannot_consume_an_uncollected_shared_report`
retains the current-protocol guard. FIX-IN-PLAN; BLOCKING resolved; Bug-12723.

### R1 — Preserve legacy roots during repeated Stop

HIGH; complexity S; INTRODUCED; lane L; Bug-12717. Evidence: `launch.py:_roots`
and escalation in `probe`. Initial legacy receipts lacked a top-level worker PID,
so escalation could KILL the worker during capture. Fix: retain normalized root
births, signal roots last, and exclude live roots from descendant escalation.
A longer arbitrary delay cannot establish capture completion; root identity is
the recommended option. Guard:
`test_bug12717_repeated_legacy_stop_preserves_worker_during_terminal_capture`.
FIX-IN-PLAN; BLOCKING resolved.

### R2 — Keep verified checks after legacy adoption

HIGH; complexity S; INTRODUCED; lane L; Bug-12719. Evidence:
`coordinator.py:_dispatch_probe`, `_collect_job_result`. Initial adoption left the
protocol null, so a subsequent result could bypass process-set verification.
Fix: persist and consume `legacy-fenced-v1` through restart and collection.
An unconsumed receipt flag is insufficient; the existing protocol discriminator
is the recommended option. The repeated-Stop guard publishes a terminal file
while capture remains live and proves ownership is retained. FIX-IN-PLAN;
BLOCKING resolved.

### R3 — Bind marker discovery to the same process birth

HIGH; complexity S; INTRODUCED; lane L; Bug-12719. Evidence:
`job_sweep.py:31`, `launch.py:_processes`, `_signal`. Reading a marker as a PID list
and only later reading birth could adopt a recycled PID. Fix: capture birth
before marker inspection, recheck it afterward, and retain that exact receipt
through discovery and pidfd signalling. A later birth check alone proves only
the replacement process's identity; paired evidence is the recommended option.
Guard: `test_bug12719_marker_scan_rejects_process_birth_changed_while_reading_environment`.
FIX-IN-PLAN; BLOCKING resolved.

### R4 — Verify the legacy worker invocation

HIGH; complexity S; INTRODUCED; lane L; Bug-12717. Evidence:
`launch.py:_processes`; scratch negative probe returned `alive` and the unrelated
process exited -15. Matching any argument named `worker.py` could select a
Python `-c` process inspecting the same folder. Fix: require script position,
matching payload path, dispatch cwd and the verified Python executable;
interpreter mismatch retains ownership. Cwd or a command-line substring alone
cannot authorize signalling; the exact invocation is the recommended option.
Guard: `test_bug12717_legacy_stop_does_not_signal_process_merely_mentioning_worker`.
FIX-IN-PLAN; BLOCKING resolved; the scratch probe became a permanent test.

### R5 — Preserve the established missing-result contract

MEDIUM; complexity XS; INTRODUCED; lane A; Bug-12721. Evidence: first full-suite
failure in `TestUnreachableMachine.test_a_worker_the_machine_reports_gone_fails_the_job`.
An added early pending return on result-read transport failure prevented the
existing dead-worker/no-result path. Fix: apply pending semantics after a valid
worker result establishes incomplete artifact transfer; retain existing absent
result recovery. Altering the existing test would hide a compatibility
regression; reverting the unnecessary early branch is the recommended option.
The existing test was left unchanged and passes in the focused recheck.
FIX-IN-PLAN; BLOCKING resolved.

## Verification traces and assessments

Legacy never-started/dead dispatch → offline query retains reservation → upgrade
and restart → verified payload → atomic entry-point fence → empty process set →
FAILED/STOPPED collection or requeue → delayed direct launch exits 1.

Blocking Git hook → verified ancestry and births → TERM to hook/Git and worker →
allocation records the registered worktree → terminal WIP/branch capture → result
and worker termination → coordinator Stop completes → Resume launches successfully.

Lost acknowledgement → worker SIGKILL → agent and detached child still live →
collection/Resume retain RUNNING and attempt zero, including with a terminal file
→ Stop and escalation terminate both → only then does retry advance the attempt.

Validated exited-worker result → failed report or patch transport → pending
collection through every caller → transport restored → original outcome, report,
patch and current-attempt collection metadata published.

Security: payload and process birth mismatches fail closed; stable handles avoid
PID reuse during signalling; legacy argv matching excludes unrelated readers;
reserved outputs cannot unlink control files. No new network/authentication/API
surface was added. Process discovery uses the existing inherited-marker ownership
contract; it is not a sandbox for deliberately marker-stripping processes.

Reliability: delayed launches are fenced; zombies are not writers; detached
survivors retain ownership; repeated Stop leaves live roots time to capture.
Pending report/WIP collection cannot become a synthetic terminal outcome.
Historical identifiers and review reports retain their first-attempt semantics.

Architecture: configuration remains the site-fact owner, planner remains the
validation owner, coordinator remains the lifecycle/publication owner, sweep
remains the marker-discovery owner, and routine review consumption remains in
its existing adapter. No duplicate scheduler, state registry or issue store was
introduced. Existing CLI/API/UI paths consume the same job states/events.

Test quality: real disposable repositories, worktrees, hooks, worker/agent
processes, FIFOs and pidfds establish outcomes. Transport failures are injected
at the remote-command boundary; restored collection uses real artifacts.
No existing test was narrowed, skipped, deleted or mocked past its boundary.
No live production bot, service, configuration or state was accessed. There was
no deployed stack and no published test port. Tests ran only in `--rm` containers
on the configured Docker daemon; the reusable focused container was exited and
removed. `ss` was unavailable (127); `docker ps` succeeded before testing.
Actual SSH connectivity, systemd-user execution and a live browser were not
exercised; process lifecycle tests use the real local remote-command adapter.

## Tests and evidence

New permanent guards live in
`automation/tessallite_bot/tests/test_dispatch_lifecycle_review.py`; all include
canonical issue IDs. R4's scratch negative probe was promoted there. No other
scratch-only behavior test requires promotion.

Scratch logs are next to the worktree under `../scratch/`:

| Run | Observed result |
|---|---|
| `focused-1.log` | exit 1; 30 failed, 72 passed; initial setup/probe failures |
| `focused-2.log` | exit 1; 1 failed, 101 passed; new test used the wrong configured review outcome name |
| `focused-3.log` | exit 0; 174 passed; lifecycle, recovery, retry integration, orchestrator, loop and job-carry consumers |
| `focused-4.log` | exit 0; 112 passed; legacy adoption/capture recheck |
| `focused-5.log` | exit 0; 121 passed; birth evidence and job-carry recheck |
| `focused-final.log` | exit 0; 61 passed; final lifecycle module and unchanged review-findings consumers |
| `baseline-guards.log` | exit 1; seven selected new regressions failed on archived base `891dc775…`, one per assigned finding; no base full suite |
| `legacy-negative.log` | exit 0; probe recorded the defect: unrelated process exited -15; permanent R4 guard added |
| `full-suite.log` | exit 1; 1 failed, 567 passed, 3 subtests passed; R5 found and fixed |

Final full-suite and mutation results are recorded below after completion.
The full suite is required by the user's workplan and by the role's shared-module,
configuration and process-ownership risk rules. It ran with exactly:

```bash
docker run --rm -v "$PWD:/w" -w /w python:3.12 bash -c 'pip install -q -e ".[test]" && cd automation && python -m pytest -q tessallite_bot/tests'
```

## One remediation plan and bounded recheck

Plan ID: `dispatch-lifecycle-fixes`. Source: user's P-20261028-011 workplan and
this review. Objective: recover and stop dispatches safely, collect real outcomes,
and preserve historical retries/reviews. All findings are FIX-IN-PLAN.

| Lane | Items | Correlation, files, contract | Risk / complexity / acceptance |
|---|---|---|---|
| L lifecycle | F9, F12, F13, R1, R2, R3, R4 | launcher, sweep, coordinator, worker comments and lifecycle tests; one process-ownership/fencing contract | T3 / L / upgrade, hook, crash, descendant, birth, negative-identity and repeated-Stop guards |
| C configuration | F14 | models, config, worker validation and usage; shared artifact/control namespace | T3 / M / rejected control outputs and unchanged prompt modes |
| A collection | F15, F17, R5 | coordinator and loop adapter; collection status and legacy review evidence | T2 / M / scheduler/Stop/Resume transport recovery, restart review polling, unchanged absent-result guard |
| I identifiers | F16 | planner and Resume; persisted identifier versus new allocation | T2 / S / historical DONE/FAILED retry and new reserved-name rejection |

Dependencies: C consumes L's control filenames; A consumes L's termination proof;
I is independent. Execution was serial: L → C → A → I → own review/remediation →
focused recheck → required full suite → commit/push and issue closeout. No agents
were dispatched. Critical-path complexity L: remote lifecycle races and upgrade
compatibility require real process and restart evidence.

Round 2 rechecks the complete assigned and R1–R5 set, final changed callers and
regression guards. It reuses the implementation map and prior focused evidence;
new guard mutations and the final full suite cover the later remediations. No
new subsystem audit or deferred assigned work remains. For a future reopening,
one execute-review-loop invocation can consume this complete plan, lane scope,
dependencies, tests and existing issue destinations; this authorized serial
fixer run has already performed the listed work and does not dispatch another workflow.

## Completeness gate

Governing sources: user workplan; product specification sections 2, 6 and 7;
execution and configuration architecture. Claim: the seven assigned recovery
and compatibility fixes are implemented through their existing product paths.

| Deliverable | Surface and owner outcome | Classification / evidence / capture |
|---|---|---|
| F9 | scheduler, Stop, Resume, restart; historical reservations recover | DELIVERED / upgrade and fence guards / Bug-12717 |
| F12 | Stop/Resume; blocked hook ends and work is captured | DELIVERED / real hook plus resumed worker / Bug-12718 |
| F13 | collection/Resume/Stop; no orphaned writer loses ownership | DELIVERED / live agent and detached child crash guards / Bug-12719 |
| F14 | load/save and worker; outputs preserve execution controls | DELIVERED / config rejection and prompt-mode regressions / Bug-12720 |
| F15 | scheduler/Stop/Resume; real result and WIP survive transfer errors | DELIVERED / restored-transport guard matrix / Bug-12721 |
| F16 | Resume/planner; historical names do not block J2 | DELIVERED / historical retry and new allocation rejection / Bug-12722 |
| F17 | routine restart/poll; collected baseline review completes once | DELIVERED / same-plan polling, no retry or launch / Bug-12723 |

Product arithmetic: 7 = 7 delivered + 0 deferred + 0 design limits + 0 open bugs.
No separate new frontend/client surface was promised; existing state/events and
routine adapters expose these changes. No deployment was authorized or needed
for these process regressions. The verification completion verdict is added
below after the required final suite. At report creation, commit, branch push
and seven issue closeouts remain explicit execution gates. Their actual SHA and
outcomes belong to the final response and canonical issue records; this report
does not claim an unobserved push. There is no separate visual-plan tool in this
session; this durable coverage table retains every assigned item.

## Review outcome packet

```text
REVIEW_OUTCOME_PACKET:
  shared_handoff: docs/verification/dispatch-lifecycle-review.md
  report_section: Round 1 complete bounded review and round 2 remediation recheck
  implementer_handoff: FULL_REPORT
  finding_routes:
    F9, R1, R4 -> IMPLEMENTER, lane L, existing Bug-12717
    F12 -> IMPLEMENTER, lane L, existing Bug-12718
    F13, R2, R3 -> IMPLEMENTER, lane L, existing Bug-12719
    F14 -> IMPLEMENTER, lane C, existing Bug-12720
    F15, R5 -> IMPLEMENTER, lane A, existing Bug-12721
    F16 -> IMPLEMENTER, lane I, existing Bug-12722
    F17 -> IMPLEMENTER, lane A, existing Bug-12723
  payload: every complete finding above; all guards are permanent committed tests
  other_outputs:
    implementation_map: IMPLEMENTER_FULL_REPORT
    business_security_reliability_architecture_assessments: IMPLEMENTER_FULL_REPORT
    per_item_assessments: IMPLEMENTER_FULL_REPORT
    tests_to_promote: IMPLEMENTER_ACTION, completed in lifecycle test module
    verification_gaps: IMPLEMENTER_FULL_REPORT, stated execution bounds only
    remediation_plan: IMPLEMENTER_ACTION, executed serially
  reconciliation: twelve finding records, seven existing scoped captures;
    no duplicate issue, missing route, omitted assigned item or approved deferral
```

## Final verification and verdict

`full-suite-final.log`: exact full-suite command above exited **0**:
**569 passed, 3 subtests passed, 1 dependency deprecation warning**, in 221.14 s.
The warning concerns Starlette's httpx integration and did not fail a test.

`mutation-check.log`: scratch mutation driver exited **0**. For each of R1, R2,
R3 and R4 it removed the corresponding guard in an isolated copy of the staged
implementation and ran only that finding's targeted regression. Every targeted
pytest invocation exited **1**, demonstrating the guard detects the defect.
The actual worktree was unchanged. R5 was demonstrated by the unchanged existing
test in the first full suite and passed in the final focused and full runs.

The final implementation recheck retains all seven assigned fixes and all five
self-review remediations. `git diff --check` and staged diff checks exited 0.
Feature completeness for the assigned fix scope: **COMPLETE**. All seven product
deliverables are delivered, all twelve finding records are resolved, no deferred
item or failed required test remains. No production deployment is claimed.
Commit, push and canonical issue-closeout outcomes are recorded separately after
they occur, as described above.

```text
MODE: CHANGE_GATE | ROUND: 2 | TIER: T3
BLOCKING: 0   REGISTER: 0   ENHANCEMENT: 0   ARCHITECTURE-DECISION: 0   UNVERIFIED: 0
VERDICT: PASS (zero unresolved blocking findings)
Complete finding set: F9, F12, F13, F14, F15, F16, F17, R1, R2, R3, R4, R5;
all resolved, with permanent regression guards and existing issue destinations.
```
