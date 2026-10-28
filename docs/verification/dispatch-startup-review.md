# Dispatch startup and test cleanup: self-review

Mode: `CHANGE_GATE`. Round: 1. Tier: T3 (dispatch ownership), with T1 test
cleanup changes. Branch: `bot-integration`.
Base: `e0d7f14ccf5c37d85c8517b361c5924e416a135f`.
Reviewed implementation tree, excluding this report and its index entry:
`9cf6616553d3bd58c3ddbbb4407ea05f5283377f`.

Scope: F22/Bug-12772 and F23/Bug-12773, their regression guards and direct
consumers. This is the fixer's own consolidated review; no agents were delegated.
The first command, `git pull --ff-only origin bot-integration`, exited 0 and
reported already up to date. Authority: the supplied workplan, README.md,
docs/README.md, docs/product/spec.md sections 6 and 7, and the execution, state
and guardrail architecture documents. AGENTS.md, CLAUDE.md, Documentation.md and
docs/SPEC.md are absent; README identifies the current specification.

Both existing issues were queried individually with history, explicitly scoped
to project/repository `tessallite-bot`. The active scoped tracker query returned
only these two findings. No duplicate record was created.

## Feature overview and implementation map

A dispatch whose worker dies before execution must finish supervision and become
recoverable without reboot. A failing regression test must retain its original
error and end every process it launched, while closing descriptors and controllers.

| Component | Producer, consumer and invariant |
|---|---|
| `launch.run`, `launch.start` | The subreaper forks a gated worker, saves worker/supervisor births, releases the gate and acknowledges launch. A failed gate write must still reach the existing waitpid loop and completion publication. Both direct and detached launch entry points use this function. |
| `launch.probe` | Process evidence and the completion certificate determine alive/dead/unknown. Certificate publication remains serialized with probes under recovery.lock; launch.lock remains held through reaping. |
| Coordinator | `_dispatch` reserves the attempt before starting; `_dispatch_probe` and `_worker_state` feed `_collect_job_result`, `_collect_results`, `_try_stop` and `_resume`. CLI and web Stop/Resume continue through these shared methods. No caller or receipt format changes. |
| `tests/dispatch_cleanup.py` | Birth-verified pidfds identify worker/supervisor roots and their descendants. Children are killed through those handles; the supervisor is allowed to reap and exit. ExitStack closes registered descriptors/controllers even after cleanup errors. A secondary cleanup error annotates the original exception. |
| Three test callers | Checkout interruption, lost-ack recovery and integration retry now share this cleanup. Normal assertions are retained. Additional cases raise a specific assertion after real readiness and verify that exact exception survives, all expected processes exit, descriptors close and the restarted controller closes. |

## Complete assigned findings

### F22 / Bug-12772 — MEDIUM — resolved

Relationship: ACCEPTANCE-FAILURE. Disposition: BLOCKING until fixed; resolved.
Capture: existing Bug-12772. Lane: startup-cleanup. Treatment: FIX-IN-PLAN.
Complexity: S, high confidence; one production exception boundary plus three
controller-recovery cases.

Evidence: `automation/tessallite_bot/launch.py:239` previously let BrokenPipeError
escape between receipt publication and waitpid. The running receipt then had no
children_reaped certificate, so same-boot empty scans could not release ownership.
The supported witness is SIGKILL of the real gated worker after `_save` publishes
its running receipt. This violates the assigned recovery contract and specification
section 6's task recovery expectation on the exact production path being changed.

Fix: catch BrokenPipeError at the one-byte gate write, close the writer in finally,
then retain the existing acknowledgement, child reaping and serialized certificate.
The worker's real SIGKILL status is preserved as exit 137. No other error is hidden,
and an empty process scan still cannot substitute for supervision evidence.

Options: marking the dispatch dead directly on gate failure would bypass the kernel
completion proof; broad exception suppression could hide unrelated failures.
The narrow catch followed by the existing reaper is the smallest root-cause fix.

Guard: `test_bug12772_worker_killed_between_receipt_and_gate_recovers_without_reboot`
in `tests/test_dispatch_startup_review.py` interposes only at receipt publication.
It uses a real fork, pipe, pidfd SIGKILL, readiness wait, waitpid and certificate.
It proves the worker entry point never executes, exit 137 is retained, the current
boot is unchanged, and a restarted controller can collect, Stop or Resume. Collection
and Stop release branch ownership; all paths queue attempt 1 and permanently fence
delayed launch of attempt 0. The unchanged base fails all three cases with
BrokenPipeError and exit 1.

### F23 / Bug-12773 — LOW — resolved

Relationship: ACCEPTANCE-FAILURE. Disposition: BLOCKING until fixed; resolved.
Capture: existing Bug-12773. Lane: startup-cleanup. Treatment: FIX-IN-PLAN.
Complexity: M, high confidence; shared test resource cleanup and three callers,
including historical checkout launch compatibility.

Evidence: the old finally blocks in `test_dispatch_lifecycle_review.py` and
`test_dispatch_recovery_review.py` used the acknowledged worker PID as a process
group ID. The new worker does not lead that group. An assertion after readiness
therefore led to ProcessLookupError, masking the assertion and skipping descriptor
and controller closure. The same root cause was present in
`test_integration_retry_review.py` and is fixed under this existing finding.

Fix: `DispatchCleanup` uses the saved dispatch identity and verified process births,
opens stable pidfds, follows live ancestry, signals execution children and waits
for termination. The supervisor remains available to reap the children. A supervisor
that fails to exit is also terminated through its verified handle. ExitStack resource
callbacks run unconditionally, and secondary errors do not replace the test failure.
Historical receipts with roots rather than a top-level pid are supported.

Options: suppressing ProcessLookupError around killpg would leave the execution
tree running. Signalling only the worker would leave hooks or agents. Using normal
Stop as the sole test cleanup would depend on the code under test and its retry/grace
policy. The shared local pidfd cleanup avoids all three problems and does not alter
production stop policy. The remaining integration test killpg calls create their
own explicit `start_new_session=True` supervisor and correctly address that group.

Guards: all three affected tests add `fail_after_ready=True` cases naming Bug-12773.
Checkout covers both historical and current launchers. Expected process counts cover
worker/Git/hook and, for current dispatches, supervisor; agent cases cover worker,
agent and supervisor. Every registered descriptor and restarted-controller database
is checked after cleanup. The exact injected assertion object must survive without
cleanup error notes. Base probes call the two unchanged reported tests and inject
that assertion at their first worker-state check after readiness; both fail because
ProcessLookupError replaces it.

## Business, security, reliability and architecture assessment

Trace: receipt published -> gated worker killed -> gate write fails -> writer closes
-> supervisor reaps until ECHILD -> certificate published under recovery.lock ->
controller verifies dead in the same boot -> collection/Stop finishes or Resume
replaces the attempt. Delayed launch remains fenced. This preserves the execution
architecture's rule that a released lock or empty scan alone cannot release a job.

Trace: test reaches real hook/agent readiness -> injected assertion -> cleanup captures
verified roots and descendants -> pidfd signals execution children -> supervisor exits
-> all resource callbacks execute -> the original assertion reaches pytest.
Historical and current receipt shapes are covered. The cleanup helper is confined
to tests and reuses the launch module's birth/liveness/root definitions.

No new API, frontend, configuration, schema, migration, authorization boundary or
product wording is introduced. Internationalization and accessibility surfaces are
unchanged. No secret values, machine names or person names were added to code/tests.
The production change preserves existing locking, completion and ownership policy
in `docs/architecture/execution-and-machines.md` and `state-and-data.md`, and the
no-guessing principle in `guardrails.md`. No architecture deviation was identified.

The test helper is deliberately for these barrier-blocked test dispatches; it is
not a new production recovery protocol. Linux procfs and pidfd/subreaper requirements
are inherited from the existing launcher. Historical unproven ownership retains the
existing boot-bound recovery policy; this fix adds no relaxation.

## Test evidence

All tests ran in disposable `python:3.12` containers on the configured Docker daemon.
Existing containers were listed before testing and left alone. `ss -ltn` was attempted
but the command is unavailable (127); these tests publish no ports and deploy no stack.
Every container uses --rm. Host scratch files/logs are in `../scratch/startup-review/`.

1. Initial gate cases: exit 0, 3 passed in 3.72s (`gate-fixed.log`).
2. Initial focused run: exit 1, 95 passed and one failed in 53.37s (`focused.log`).
   The helper assumed a top-level pid in a historical roots-only receipt. This was
   corrected using the existing `_roots` function; no assertion was weakened.
3. Corrected directly changed cases: exit 0, 9 passed in 7.87s (`changed-cases.log`).
4. Unchanged-base probes: exit 1, 5 failed in 3.13s (`base-probes.log`): three real
   gate failures and two masked assertion failures. Only those probes ran on base
   e0d7f14ccf5c37d85c8517b361c5924e416a135f, exported under scratch without checking
   out or committing to another branch. The baseline probe file is retained in
   scratch, not installed as a product test.
5. Final focused run: exit 0, 153 passed in 128.81s (`focused-final.log`).
   A subsequent helper hardening requires an identical birth before reusing a
   cached pidfd; the mandatory full suite covers that final implementation tree.
6. Mandatory full suite: exit 0, 614 passed and 3 subtests passed in 333.19s
   (`full-suite.log`). One Starlette/httpx deprecation warning was reported.
   The base probes also reported this dependency warning.

Final focused command:

```bash
docker run --rm -v "$PWD:/w" -v "$PWD/../scratch:/scratch" -w /w python:3.12 bash -c 'pip install -q -e ".[test]" && cd automation && python -m pytest -q tessallite_bot/tests/test_dispatch_startup_review.py tessallite_bot/tests/test_dispatch_lifecycle_review.py tessallite_bot/tests/test_dispatch_recovery_review.py tessallite_bot/tests/test_integration_retry_review.py tessallite_bot/tests/test_dispatch_membership_review.py tessallite_bot/tests/test_dispatch_followup_review.py --basetemp=/scratch/startup-review/focused-final'
```

The full suite is required explicitly by the user before push. It also protects
the cross-component dispatch ownership contract from an erroneous completion proof.
The exact required command is:

```bash
docker run --rm -v "$PWD:/w" -w /w python:3.12 bash -c 'pip install -q -e ".[test]" && cd automation && python -m pytest -q tessallite_bot/tests'
```

## Review disposition and remediation plan

No additional finding, enhancement, architecture decision or unverified concern
remains from this bounded review. The repeated F23 location is covered by the same
existing issue and committed guard. `tests_to_promote`: F22's three recovery cases
and F23's four injected-failure cases are already included in the implementation.

Plan: `dispatch-startup-cleanup-20261028`. Source: supplied F22/F23 report at the
base SHA above. Objective: recover startup deaths and clean failed test dispatches.
Coverage: F22 -> FIX-IN-PLAN; F23 -> FIX-IN-PLAN, both implemented and verified.
One lane, startup-cleanup, groups the shared launcher/receipt/process-identity contract.
Files: launch.py, the shared test helper, startup tests and the three test consumers.
Tier T3; aggregate/critical-path complexity M due to real process and controller
recovery tests. Order: gate fix -> cleanup and all three callers -> focused tests ->
self-review -> required full suite -> issue evidence -> commit/push. No independent
agent lanes or dependencies. A future execute-review-loop handoff would invoke it
once with this complete plan, concurrency 1 and both existing issue records; no new
implementation loop is required for the clean reviewed change.

```text
REVIEW_OUTCOME_PACKET:
  shared_handoff: docs/verification/dispatch-startup-review.md
  report_section: Dispatch startup and test cleanup: self-review / round 1
  implementer_handoff: FULL_REPORT
  finding_routes:
    F22 -> IMPLEMENTER; startup-cleanup; existing Bug-12772; resolved;
           full record and permanent gate-recovery guards above
    F23 -> IMPLEMENTER; startup-cleanup; existing Bug-12773; resolved;
           full record and permanent injected-failure guards above
  other_outputs:
    implementation_map: IMPLEMENTER_FULL_REPORT
    business_security_reliability_architecture_assessments: IMPLEMENTER_FULL_REPORT
    per_item_assessments: IMPLEMENTER_FULL_REPORT
    tests_to_promote: IMPLEMENTER_ACTION (already included)
    verification_gaps: IMPLEMENTER_FULL_REPORT (none in implementation)
    remediation_plan: IMPLEMENTER_ACTION (closeout after mandatory tests)
  reconciliation: both findings retained in full and routed once; no duplicate issues
```

MODE: CHANGE_GATE | ROUND: 1 | TIER: T3
BLOCKING: 0 | REGISTER: 0 | ENHANCEMENT: 0 | ARCHITECTURE-DECISION: 0 | UNVERIFIED: 0
VERDICT: PASS for the implementation; delivery remains subject to the mandatory
issue/commit/push closeout. The required full suite passed on the final code.

## Completeness gate

Feature completeness: COMPLETE for the assigned F22/F23 implementation.
Claim reviewed: both supplied findings fixed, permanently guarded, self-reviewed
and verified through their existing consumers. Governing sources: the workplan,
product specification sections 6/7 and execution architecture cited above.

| Deliverable | User outcome / surfaces | Classification | Evidence / tracking |
|---|---|---|---|
| F22 startup-death recovery | Collection, Stop and Resume recover a certified empty dispatch in the same boot, through existing coordinator entry points | DELIVERED | Real gated-worker kill matrix; full suite; Bug-12772 |
| F23 failure cleanup | Failed checkout and agent tests preserve the original assertion and terminate execution, including the additional integration caller | DELIVERED | Four injected-failure cases; original success cases; full suite; Bug-12773 |

Arithmetic: 2 = 2 delivered + 0 deferred + 0 design limits + 0 open bugs.
No frontend, configuration, client or help feature is separately promised by this
fix; the existing Stop/Resume controls use the reviewed coordinator path. The review
and its index entry supply the durable implementation/test handoff.

Parent execution at this pre-commit snapshot: 8 required actions = 5 completed
(two fixes, focused verification, own deep review, mandatory full suite) + 3 pending
(commit, push, existing issue evidence updates). No implementation or test item is
deferred. The final response must report those remaining actions' actual SHAs,
exit codes and tracker outcomes; this file cannot prospectively certify them.
The workplan and this report agree; no separate visual task board was established.
No new tracker record is required, and there is no out-of-scope finding.
