# Dispatch recovery follow-up: fixer deep review

Mode: `CHANGE_GATE`. Round: 1. Risk tier: T3 (process ownership and saved-work
integrity). Branch: `bot-integration`. Base:
`a55b42f0bbfcbb7e30d91596f170c6b3b2c3234e`. Reviewed implementation tree:
`4fea9799322d84c0025834f4cb464bf9204a0755` (before adding this report).
The assigned fixer performed this consolidated self-review as explicitly requested.

Scope is the five supplied findings, F12, F13, F18, F19 and F15, and their direct
callers. Authority: the supplied workplan; `README.md`; `docs/README.md`;
`docs/product/spec.md`, sections 6 and 7; and the execution and state architecture
documents. This checkout has no `Documentation.md`, `CLAUDE.md`, `AGENTS.md`, or
`docs/SPEC.md`; the README identifies the current documentation and specification.
The first `git pull --ff-only origin bot-integration` exited 0, already current.

## Purpose and implementation map

Owners must be able to Stop a dispatch, preserve unfinished work, and Resume
without leaving an earlier writer alive. Upgrading or losing artifact transport
must not release reservations or discard a validated result.

| Domain | Connected implementation and consumers |
|---|---|
| Process ownership | `launch._processes` establishes process birth, ancestry, marker and allocation evidence; `job_sweep.marked_process_evidence` requires protected inspection only for candidates. `probe` persists membership and uses stable process handles. Coordinator collection, Stop and Resume consume its alive/dead/unknown evidence. |
| Stop and capture | `worker._capture_phase` atomically acknowledges capture before allocation metadata Git and after masking further TERM in final cleanup. Launcher Stop tracks execution descendants until that acknowledgement, then preserves new capture children. Historical workers acknowledge cleanup through their TERM disposition. |
| Collection | `_collect_job_result` atomically saves a dispatch-bound validated result before report/patch transfers. Scheduler collection, `_try_stop` and `_resume` retain pending ownership until artifacts and termination are verified. Reserved filenames protect both new control files. |
| Retry | `_resume` checks dispatch termination before archiving terminal attempts or clearing dispatch identity. A historical bare PID cannot establish complete termination. Saved-plan validation and retry archive/WIP verification remain on the existing path. |

Caller review covered `_worker_state`, `_dispatch_probe`, `_collect_results`,
`_collect_job_result`, `_try_stop`, `_resume`, `_prepare_retry`, worker allocation
and final capture, output validation, and the existing routine review consumer.

## Complete assigned finding set and dispositions

All five findings are assigned acceptance failures, `BLOCKING` until verified.
Each follows the existing Issue Hub record in project/repository `tessallite-bot`;
each record was individually queried with its history. No replacement IDs exist.

### F12 — Bug-12746 — HIGH

Root cause: escalation retained only the initial process snapshot. A hook child
forked after that snapshot could retain Git's captured output pipe while the
worker waited with TERM blocked. Evidence: `launch.py:238`, `worker.py:268` and
`worker.py:490`. The fix durably adds newly verified execution descendants before
signalling them, until a birth-bound capture acknowledgement is observed. Old
execution children still escalate; new capture Git is preserved. The worker
masks late TERM before writing its final acknowledgement.

Guard: `test_bug12746_stop_catches_hook_child_forked_after_snapshot_and_resume_succeeds`
forces the fork between enumeration and signalling, keeps real capture Git
blocked during repeated Stop, verifies a saved patch, and completes a new worker
after Resume. `test_bug12746_stop_during_capture_ack_keeps_saved_work` injects a
late TERM into acknowledgement and verifies patch capture.

Options: rescanning and killing all children indefinitely interrupts capture;
the explicit phase boundary preserves both termination and saved work. Complexity
L, high confidence: cross-process interleaving and worker/probe compatibility.
Treatment: FIX-IN-PLAN, ownership lane; resolved in the reviewed tree.

### F13 — Bug-12747 — HIGH

Root cause: `finished` trusted inherited terminal results before inspecting
dispatch processes. Evidence: `coordinator.py:1915`. Resume now requires complete
dispatch termination before retry, including inherited FAILED evidence and
historical jobs retaining only a PID. Alive/unknown dispatches are re-adopted
without changing attempt, dispatch identity or saved result.

Guard: `test_bug12747_actual_base_collection_then_upgrade_retains_surviving_agent`
executes the historical launcher and collector, SIGKILLs the worker, observes the
base collector publish FAILED while an agent and detached child survive, then
restarts and verifies that upgraded Resume retains ownership until Stop completes.
The older terminal-result test is expanded to nine state/termination combinations:
verified dead dispatches still retry even when a bare PID appears alive; alive
and unknown dispatches retain ownership. Its obsolete assertion that process
verification must never run is replaced by the supplied safety contract.

Options: a schema flag would still need to verify all inherited evidence; the
existing dispatch probe directly supplies that proof without a migration.
Complexity M, high confidence: retry consumer and historical-result coverage.
Treatment: FIX-IN-PLAN, ownership lane; resolved in the reviewed tree.

### F18 — Bug-12748 — HIGH

Root cause: strict scanning required every same-user environment to be readable
before establishing ownership. Evidence: `job_sweep.py:31`, `launch.py:69`.
Candidate ancestry, birth receipts and historical session evidence now precede
protected inspection. Unrelated unreadable environments are skipped; owned
unreadable processes return unknown. Verified ancestry is saved before that
unknown reply so a detached child remains owned after its roots die and the
controller restarts.

Guard: `test_bug12748_nondumpable_process_only_blocks_its_own_dispatch` uses real
`prctl` nondumpable processes. An unrelated one stays alive throughout collection,
restart, another dispatch, Stop and Resume. The owned detached case outlives
both ancestry roots and retains ownership across restart until explicitly ended.

No credible alternative identified: globally ignoring read failures loses owned
processes, while globally requiring access reproduces the machine-wide stall.
Complexity M, high confidence: shared scan helper and actual permission boundaries.
Treatment: FIX-IN-PLAN, ownership lane; resolved in the reviewed tree.

### F19 — Bug-12749 — HIGH

Root cause: an orphaned marker-free historical checkout had no live worker root
or cached membership. Evidence: `launch.py:69`. Recovery now combines historical
birth/session evidence with independently verified Git identity and its exact
per-job allocation target or dispatch directory, then tracks descendants.
Session numbers alone cannot authorize Stop or a dead reply. An unreadable
matching allocation remains unknown, including after an old collector discarded
the launcher's birth receipt. Termination receipts retain available history.

Guard: `test_bug12749_actual_base_launcher_checkout_survives_worker_crash_and_upgrade`
covers collection, Resume, Stop, actual base collection followed by inherited
Resume, and an unreadable matching allocation. It verifies that the live hook has
neither marker, SIGKILLs the worker before any upgraded probe, and proves recovery
retains ownership and later completes termination and retry.

Options: a session-number-only adoption risks signalling an unrelated recycled
session; marker-only scanning misses the historical checkout. Combined verified
membership is the recommended root-cause fix. Complexity L, high confidence:
historical launch/collection compatibility and process-generation evidence.
Treatment: FIX-IN-PLAN, ownership lane; resolved in the reviewed tree.

### F15 — Bug-12750 — MEDIUM

Root cause: a validated result survived only in memory while artifact transfer
was pending, and all failed remote reads meant absence. Evidence:
`coordinator.py:1505`. Collection atomically saves the validated result with its
dispatch identity, reuses it across restart, and removes it after publication.
Remote `stat` distinguishes verified absence (44) from read/transport failure.
Pending transfers retain reachability reporting and live-log collection without
synthesizing a terminal outcome. The existing remote test double now explicitly
returns verified absence for its absent-result case.

Guards: `test_bug12750_pending_result_survives_successive_transfer_failures_and_restart`
covers report and patch failures through scheduler collection, Stop and Resume,
then verifies the original result, report and patch after restored transport.
`test_bug12750_result_transport_failure_is_not_verified_absence` covers failure
before a result has ever been observed. Existing absence and unreachable-worker
tests retain their original business assertions.

Options: a pending flag alone cannot recover the validated saved-work metadata;
persisting the complete dispatch-bound result does. Complexity M, high confidence:
durable controller evidence and its three consumers. Treatment: FIX-IN-PLAN,
collection lane; resolved in the reviewed tree.

## Business, security, reliability and architecture assessment

Traces verified: late hook fork -> repeated Stop -> capture Git preserved ->
patch retained -> successful Resume; base collection -> inherited FAILED ->
upgrade/restart -> live writer retains reservation; marker-free checkout crash ->
upgrade -> verified survivors -> Stop -> retry; artifact failure -> durable result
-> restart/read failure -> restored transport -> original evidence published.

Stable process handles and birth checks still precede signals. Payload identity,
legacy contract matching, delayed-launch fencing and unrelated-process exclusion
remain enforced. New control files and their temporary files are reserved from
output configuration. No credentials or site-specific names were introduced.

Atomic process receipts and pending results preserve crash recovery through the
existing coordinator. No database migration, second scheduler, state authority,
service deployment or new UI contract was introduced. The current execution and
state architecture documents describe the new evidence. Existing web, CLI and
routine entry points continue through the same coordinator methods. Accessibility
and translation surfaces are unchanged by these internal lifecycle fixes.

## Verification evidence

All execution used disposable `docker run --rm` containers on the configured
daemon. No stack, ports, volumes or network were created. Initial `docker ps`
exited 0; `ss -ltn` was unavailable (127). Existing containers were untouched.
The running bot, its configuration/state and service were not accessed or changed.
Scratch logs and the detached source snapshot are under `../scratch`.

The historical fixtures contain unchanged definitions from
`891dc775d0f3eb99681689aadd2de7655a05138d`; an AST/source comparison against Git
verified both fixtures (exit 0). They exercise actual historical collection and
launch behavior without depending on Git history at test execution time.

Focused lifecycle command:

```sh
docker run --rm -v "$PWD:/w" -v "$PWD/../scratch:/scratch" -w /w python:3.12 bash -c 'pip install -q -e ".[test]" && cd automation && python -m pytest -q tessallite_bot/tests/test_dispatch_followup_review.py tessallite_bot/tests/test_dispatch_lifecycle_review.py tessallite_bot/tests/test_dispatch_recovery_review.py tessallite_bot/tests/test_retry_upgrade_review.py --basetemp=/scratch/followup-delivery-pytest'
```

Exit 0: 145 passed. Log: `../scratch/followup-delivery-focused.log`.
After the full suite identified consumer compatibility gaps, the final consumer
run replaced the four module arguments with `test_dispatch_followup_review.py`,
`test_retry_review.py`, `test_review_findings.py` and `test_orchestrator.py`, and
used `/scratch/followup-consumer-pytest`. Exit 0: 101 passed. Log:
`../scratch/followup-consumer.log`.

Negative evidence runs only the new regression file against detached source from
`a55b42f`: `../scratch/followup-base-final.log`, exit 1, 14 failed and 1 passed.
That passing case verifies the existing fail-closed owned-process behavior; the
unrelated-process case fails. The additional inherited unreadable allocation
guard also fails on that base: `../scratch/followup-base-proof.log`, exit 1,
1 failed and 57 deselected. No baseline full suite was run.

The first required full run ended with 7 failures, 581 passes and 3 subtest
passes. Those failures were addressed, including retaining live re-adoption
messages, reachability reporting, explicit missing-file evidence, and replacing
the obsolete terminal-result bypass assertion. Log: `../scratch/followup-full.log`.

The final full command is mandatory in the supplied workplan and also warranted
by the shared process ownership and collection paths:

```sh
docker run --rm -v "$PWD:/w" -w /w python:3.12 bash -c 'pip install -q -e ".[test]" && cd automation && python -m pytest -q tessallite_bot/tests'
```

Final full result: exit 0, 596 passed, 3 subtests passed, one existing dependency
deprecation warning, in 281.64 seconds. Log: `../scratch/followup-full-final.log`.
`git diff --cached --check` exits 0.

## One remediation plan and outcome routing

Plan `dispatch-followup`, source: supplied integration review of `a55b42f`.
Objective: fix all five findings and publish only after focused tests, the full
suite, consolidated review, existing issue updates and a fast-forward push.

| Lane | Coverage / correlation | Scope / contracts | Tier / complexity | Acceptance |
|---|---|---|---|---|
| ownership | F12, F13, F18, F19; shared process evidence and retry ownership | launcher, sweep, worker, coordinator, reserved files, historical fixtures and lifecycle tests | T3 / L, concurrency and upgrade evidence | actual fork, crash, historical collection, permission, Stop and Resume guards |
| collection | F15; validated result and artifact consumers | coordinator, reserved files and collection/consumer tests | T3 / M, durable state through restart | successive report/patch/read failures, original result restored, absence distinguished |

All five treatments are FIX-IN-PLAN. Collection follows ownership because the
coordinator and termination contract are shared; implementation and review are
serial. Critical path L, high confidence. One-call execute-review-loop handoff,
if resumed externally: pass this entire plan/report, the five existing issue IDs,
the serialized lanes and the exact required test command; no new issue IDs or
independent per-finding loops. The current user-authorized fixer already executed
the implementation serially and owns commit/push and issue closeout.

```text
REVIEW_OUTCOME_PACKET:
  shared_handoff: docs/verification/dispatch-followup-review.md
  report_section: CHANGE_GATE round 1
  implementer_handoff: FULL_REPORT
  finding_routes:
    F12 -> EXISTING Bug-12746; full record and committed fork/capture guards
    F13 -> EXISTING Bug-12747; full record and historical collection/Resume guards
    F18 -> EXISTING Bug-12748; full record and real nondumpable process guards
    F19 -> EXISTING Bug-12749; full record and marker-free historical checkout guards
    F15 -> EXISTING Bug-12750; full record and durable collection/read-failure guards
  other_outputs:
    implementation_map: IMPLEMENTER_FULL_REPORT
    business_security_reliability_architecture_assessments: IMPLEMENTER_FULL_REPORT
    per_item_assessments: IMPLEMENTER_FULL_REPORT
    tests_to_promote: already in the staged tests; none outstanding
    verification_gaps: none in the assigned scope
    remediation_plan: IMPLEMENTER_ACTION
  reconciliation: five findings, five existing destinations, no duplicate issues
```

## Completeness and verdict

Claim: the five assigned integration findings are fixed; this does not certify
all product phases. Governing sources are the supplied workplan and spec sections
6 and 7. Applicable surfaces are allocation, collection, Stop/Resume, restart,
routine review evidence and saved-work retry, all through their existing entry
points. The five finding sections above constitute the deliverable inventory.
There are no approved deferrals, out-of-scope findings or new review findings.

Feature completeness: COMPLETE for the five assigned integration findings.

| Deliverable | Source / user outcome | Applicable surfaces | Classification / evidence | Tracking |
|---|---|---|---|---|
| F12 | supplied F12; Stop ends late forks and preserves work | allocation, Stop, Resume | DELIVERED; real fork, repeated capture Stop, patch and successful resumed worker | Bug-12746 |
| F13 | supplied F13 and spec 7; retries cannot duplicate surviving writers | historical collection, restart, Resume | DELIVERED; actual base collector and nine terminal/proof combinations | Bug-12747 |
| F18 | supplied F18; unrelated unreadable processes cannot stall recovery | collection, Stop, restart, Resume | DELIVERED; real unrelated and owned nondumpable processes | Bug-12748 |
| F19 | supplied F19 and spec 7; marker-free checkout ownership survives upgrade | historical launcher, crash, collection, Stop, Resume | DELIVERED; five historical checkout recovery modes | Bug-12749 |
| F15 | supplied F15; original reports and saved work survive failed transfers | collection, restart, Stop, Resume, report/patch consumers | DELIVERED; six successive-transfer cases and first-read transport failure | Bug-12750 |

Arithmetic: 5 = 5 delivered + 0 deferred + 0 design limits + 0 open bugs.
Execution mirror: initial pull, five remediations, focused/full verification and
consolidated review are complete; issue publication and commit/push remain the
two execution gates at the time this report is written. No parent work may stop
until both are observed successful. The supplied workplan remains the authority.
No new tracker record, approved deferral or implementation decision is pending.

```text
MODE: CHANGE_GATE | ROUND: 1 | TIER: T3
BLOCKING: 0   REGISTER: 0   ENHANCEMENT: 0   ARCHITECTURE-DECISION: 0   UNVERIFIED: 0
VERDICT: PASS (zero unresolved blocking findings)
```

All four HIGH and the MEDIUM assigned findings are resolved. No remediation
recheck round is required: the consolidated review found no additional findings.
Commit, fast-forward push and canonical issue-closeout outcomes must be recorded
after the code/test gate in the final response and the five existing Hub records.
