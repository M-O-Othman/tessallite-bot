# Dispatch membership fixes: self-review

Mode: `CHANGE_GATE`. Round: 1. Risk tier: T3, dispatch ownership and saved-work
integrity. Branch: `bot-integration`. Base: `4629c60bf725189e6a7f4fe4247998322ad0c653`.
Reviewed implementation tree, before this report and its index entry:
`664ad3dbb27a93372a9e23837dc0c870071f29fd`.

Scope: all three supplied findings, F19/Bug-12764, F20/Bug-12765 and
F21/Bug-12766, including their direct production consumers. This is the fixer's
own consolidated deep review, as requested; no agents were delegated.
Authority: the supplied workplan; README.md; docs/README.md; governing
`docs/product/spec.md`, sections 6 and 7; and the execution, state and guardrail
architecture documents. This checkout contains no AGENTS.md, CLAUDE.md,
Documentation.md or docs/SPEC.md. The README identifies the current specification.

The first command, `git pull --ff-only origin bot-integration`, exited 0 and
reported already up to date. All three existing Issue Hub records were queried
individually with history, scoped to project/repository `tessallite-bot`.

## Purpose and implementation map

Owners must be able to stop a dispatch or restart its controller without
releasing a branch while an earlier writer still runs. A pending Stop must
survive a concurrent collection pass and the requesting controller's closure.

| Domain | Producers, state and consumers |
|---|---|
| Kernel membership | `launch.run` installs a Linux child subreaper before forking the worker. A pipe holds the worker until its birth and supervisor birth are saved in launch.json. Detached children are adopted by the supervisor when their parents die. The supervisor records `children_reaped` under recovery.lock only after waitpid reports no remaining children. |
| Recovery | `_processes` includes the birth-verified supervisor in ancestry evidence, preserving public process metadata before UID filtering. Markers supplement kernel membership. `probe` excludes the supervisor from Stop signals and refuses dead without a completion certificate or boot-bound cleanup proof. |
| Historical ownership | `_historical_empty` rejects same-boot empty scans and old terminated receipts. Recovery records its boot even when earlier collectors erased the launch birth. A later verified boot establishes cleanup; unknown remains reserved. |
| Launch and collection | `_start_command` uses an acknowledgement from `launch.start` after receipt publication. The supervisor redirects its log descriptors so the SSH channel closes normally. User-unit launches run the supervisor directly. Collection and Resume consume the same alive/dead/unknown contract. |
| Stop serialization | `Coordinator.stop` takes the blocking scheduler file lock before its instance lock, matching Resume and tick. Validated pending-result publication, stop_requested and termination signalling therefore share the scheduler's critical section. |

Direct consumers reviewed: `_dispatch`, `_dispatch_probe`, `_worker_state`,
`_collect_job_result`, `_collect_results`, `_try_stop`, `_resume`, and worker
capture acknowledgement/cleanup. Public Stop callers are the CLI and the plan
and chat routes. Both result-collection entry points are reached under tick,
Stop or Resume's shared file lock. No production caller uses `_stop` directly.

## Complete assigned findings and dispositions

All three are assigned acceptance failures and BLOCKING until fixed and
verified. All are FIX-IN-PLAN. No additional defect, enhancement, architecture
decision or unverified concern was identified in this bounded review.

### F19 / Bug-12764 — HIGH — resolved

Root cause: ancestry and historical session evidence disappeared when the
marker-free checkout's worker, Git and hook parents exited; a detached writer
then escaped the scan. Evidence: `launch.py:184` and `launch.py:357`.
Impact: collection or Resume could release the branch while the old writer
could still modify or push.

Remediation: require complete supervisor termination evidence or verified
boot-bound cleanup before publishing dead. Older dispatches without that proof
stay unknown through restart, Stop and Resume, including when a historical
collector already wrote terminated and erased the launch birth. Independently
verified live historical members may still be signalled, but ambiguous detached
processes are never guessed or signalled.

Guard: the `historical_checkout` cases of
`test_unobserved_detached_writer_retains_ownership_after_both_parents_exit` use
the unchanged historical launcher. The hook forks a marker-free detached child;
the test kills worker, Git and hook before any upgraded probe. Collection,
Stop and Resume retain attempt 0 and branch ownership across controller restart.
Even ending the known child cannot certify that no unobserved child remains.
`test_historical_cleanup_requires_boot_boundary_and_rejects_empty_receipts`
checks the old/current boot boundary and rejects empty/old terminal receipts.

Options: more marker/session/cwd scans cannot reconstruct missing history.
Installing a supervisor helps future launches but cannot retroactively contain
historical children. Retaining unknown until a boot proves cleanup is the
smallest safe historical policy. The deliberate availability cost is documented
in both guides; no reboot or service restart was performed here.
Complexity M, high confidence: probe compatibility, historical fixtures and
consumer expectations. Lane: membership. Relationship: ACCEPTANCE-FAILURE.
Disposition: BLOCKING, resolved. Capture: existing Bug-12764.

### F20 / Bug-12765 — HIGH — resolved

Root cause: candidate-only environment errors excluded a detached nondumpable
writer when both parents died before any probe cached membership. Evidence:
`launch.py:74`, `launch.py:107`, `launch.py:170`, and `launch.py:212`.
Impact: an active writer could be declared dead, releasing ownership.

Remediation: make kernel child membership independent of markers and live
worker/agent ancestry. A supervisor waits for and reaps all descendants, with a
serialized completion certificate. Birth-verified ancestry identifies adopted
unreadable children for Stop. Public ancestry is captured before UID filtering
because nondumpable processes can expose root-owned /proc directories to their
launching non-root user. A lost acknowledgement does not terminate supervision;
a lost supervisor without its certificate retains ownership.

Guards: `historical_agent` cases of the detached-writer matrix prove older
uncontained launches fail closed. `supervised` cases prove new launches preserve
ownership before the first probe and terminate the child through Stop, then
Resume to attempt 1. An unrelated nondumpable process starts after the dispatch
and survives collection, Stop and Resume. The complete new regression module
also passes as an unprivileged user, exercising actual protected environments.

Options: environment-only or cached-PID scans cannot recover unseen members;
mandatory writable cgroups would introduce a new deployment privilege contract.
A per-dispatch subreaper uses kernel membership without a service or cgroup
provisioning dependency. Completion requires ECHILD and the existing fence;
the supervisor is never included in execution-process escalation.
Complexity L, high confidence: launch acknowledgement, kernel process lifetime,
root/non-root permissions and result consumers. Lane: membership.
Relationship: ACCEPTANCE-FAILURE. Disposition: BLOCKING, resolved.
Capture: existing Bug-12765.

### F21 / Bug-12766 — MEDIUM — resolved

Root cause: Stop used only an instance lock and raced another controller's
pending-result.json.tmp replacement, raising before signalling and rolling back
its uncommitted request on closure. Evidence: `coordinator.py:1821`.
Impact: the owner's Stop could disappear while a descendant remained alive.

Remediation: take the scheduler's blocking file lock before the instance lock,
serializing the entire Stop path with collection and Resume. Lock ordering is
consistent with both consumers; no internal caller recursively invokes Stop.

Guard: `test_stop_serializes_pending_result_publication_and_persists_through_controller_close`
pauses tick at actual pending-result replacement while a descendant is alive,
starts another Coordinator's Stop, and proves it cannot enter collection until
the file lock is released. Stop then persists its request. Closing/reopening that
controller preserves stop_requested, the stopped plan, attempt 0 and pending
result. The child exits, its supervisor completes, and the next tick publishes
STOPPED and clears the request and pending result.

Options: unique temporary files avoid one exception but still allow concurrent
collection and state transitions. The existing scheduler lock serializes the
whole shared contract and requires no additional state authority.
Complexity S, high confidence: one entry point and a two-controller regression.
Lane: stop. Relationship: ACCEPTANCE-FAILURE. Disposition: BLOCKING, resolved.
Capture: existing Bug-12766.

## Business, security, reliability and architecture assessment

Business traces: historical detached writer -> parents gone -> controller restart
-> unknown -> Stop persists -> Resume keeps attempt and branch; supervised private
writer -> parents gone -> adopted child remains owned -> Stop terminates child
-> supervisor completion -> STOPPED -> Resume attempt 1; concurrent collection
-> Stop waits -> request persisted -> controller closes -> next tick completes.

Birth checks and pidfds still precede every signal. Unknown evidence never
permits another writer, and unrelated unreadable processes are neither adopted
nor signalled. Payload identity, historical contract matching, delayed-launch
fences and capture-phase preservation remain intact. The supervisor is a child
of one authorized dispatch, not a background scheduler or separate task ledger.
There is no new schema, dependency, service, configuration or write surface.

The Linux process API requirement is consistent with the existing /proc, flock
and pidfd execution contract. Historical uncertainty deliberately retains the
reservation until boot-bound cleanup; this is an operational limitation, not
missing assigned work. A supervisor lost before its completion receipt follows
the same conservative rule. User-unit execution retains its existing delivery
path. The architecture and both user guides now describe the resulting behavior.
UI accessibility and translation surfaces are unchanged.

## Test assessment and evidence

The new file names all three issue IDs and maps its guards to F19/F20/F21. These
are permanent regressions, not scratch probes. FIFO/pidfd barriers establish
readiness, death and the concurrent publication point without timing sleeps.
The older PID-reuse guard now waits for actual child exec readiness before
reading its marker. Historical fixtures retain their original definitions;
helpers select the historical shell launch command explicitly. Legacy tests
now assert ownership retention instead of treating empty scans as cleanup.
A saved-work transfer fixture supplies complete termination evidence explicitly;
the checkout process-group regression runs through the supervised launcher.
The retry fault-injection helpers also run their subprocess workers beneath the
production supervisor, preserving their Stop, capture and saved-work assertions.

Focused work used one disposable interactive container with dependencies
installed once:

```sh
docker run --rm -i -v "$PWD:/w" -v "$PWD/../scratch:/scratch" -w /w python:3.12 bash
```

Within it: `pip install -q -e '.[test]'`, then `cd automation`.
The eight-module focused pass ended with 224 passed and three failures in
121.71 seconds (exit 1), in `../scratch/membership-focused3.log`. The three
failures exposed a child-exec readiness race and two obsolete historical fixture
assumptions; all were corrected. The final focused command selected the entire
new regression module and those three tests:

```sh
python -m pytest -q tessallite_bot/tests/test_dispatch_membership_review.py tessallite_bot/tests/test_dispatch_lifecycle_review.py::test_bug12719_marker_scan_rejects_process_birth_changed_while_reading_environment tessallite_bot/tests/test_integration_retry_review.py::test_bug12685_upgrade_collects_old_home_result_log_and_work tessallite_bot/tests/test_integration_retry_review.py::test_bug12673_stop_process_group_during_checkout_hook_can_resume --basetemp=/scratch/membership-final-cases
```

Exit 0, 14 passed in 14.50 seconds. Log: `../scratch/membership-final-cases.log`.
The same new module ran as an unprivileged user with
`--basetemp=/scratch/membership-nonroot/pytest`: exit 0, 11 passed in 15.90 seconds.
Log: `../scratch/membership-nonroot.log`.

Negative evidence uses a detached source snapshot of the pinned base under
`../scratch/membership-base`, copying only the new regression module. Its
file-only run exited 1: all 11 cases failed, in 23.73 seconds. The nine historical
and unreadable-writer cases reproduce premature release; the Stop race fails
its serialization assertion; the cleanup-policy guard detects the absent
boot-bound contract. Log: `../scratch/membership-base-cases.log`. No baseline
full suite ran.

The full suite is required by the user and warranted by changes to the shared
launch, process ownership and result-consumption boundary. Exact command:

```sh
docker run --rm -v "$PWD:/w" -w /w python:3.12 bash -c 'pip install -q -e ".[test]" && cd automation && python -m pytest -q tessallite_bot/tests'
```

The first full suite exited 1: 596 passed, 11 failed, 3 subtests passed in
300.98 seconds. Log: `../scratch/membership-full.log`. All failures were older
retry fixtures launching subprocess workers directly without a supervisor
certificate. Those fixtures now run their original worker fault hooks beneath
`launch.run`. The two retry consumer modules then passed: exit 0, 63 passed in
29.91 seconds. Log: `../scratch/membership-retry-consumers.log`.

Final full-suite result: exit 0, 607 passed, 3 subtests passed, one existing
dependency deprecation warning, in 306.46 seconds.
Log: `../scratch/membership-full-final.log`.

No running stack was needed or deployed. All execution used disposable test
containers on the configured daemon, without ports, volumes or networks of
our own. Initial docker ps exited 0; ss was unavailable (127). Existing containers,
the running bot, its configuration/state and its service were untouched. Scratch
artifacts are confined to `../scratch`. The focused container exited 0 and was
removed; both full-suite containers were removed after their observed exits.
Final docker ps showed only the three containers present at task start.

## Single remediation plan and outcome routing

Plan: `dispatch-membership`, supplied integration review of 2026-10-28.
Objective: fix all three findings and publish only after required tests, this
self-review, existing issue updates and a fast-forward push to bot-integration.

| Lane | Coverage and correlation | Files / shared contracts | Tier / complexity | Acceptance |
|---|---|---|---|---|
| membership | F19, F20; complete dispatch-process ownership | launch.py, launch command, historical helpers, process/retry consumers and docs; launch.json, recovery/launch locks, birth evidence, completion certificate | T3 / L, kernel lifetimes and upgrade/non-root compatibility | historical marker-free and private descendants survive both parents before first probe; no release; supervised Stop/Resume and unrelated exclusion |
| stop | F21; shared collection transaction | Coordinator.stop and new regression; scheduler lock, pending-result and stop_requested | T3 / S, concurrency barrier | two-controller publication exclusion, persisted Stop across closure, final termination |

Coverage: F19 -> FIX-IN-PLAN/membership; F20 -> FIX-IN-PLAN/membership;
F21 -> FIX-IN-PLAN/stop. No omitted severity or out-of-scope item.
Dependencies: stop blocked_by membership's alive/dead/completion contract; both
share coordinator.py and lifecycle evidence, so work is serialized. Critical
path complexity L, high confidence. No decision or migration gate is pending.
If externally resumed, invoke execute-review-loop once with this entire plan,
all three existing issue IDs, T3 risk, concurrency one, the exact required full
command, the focused guards and the full-fidelity routing below. The current
user-authorized fixer already owns serial implementation and publication.

```text
REVIEW_OUTCOME_PACKET:
  shared_handoff: docs/verification/dispatch-membership-review.md
  report_section: CHANGE_GATE round 1
  implementer_handoff: FULL_REPORT
  finding_routes:
    F19 -> EXISTING Bug-12764; full finding and historical detached-writer guards
    F20 -> EXISTING Bug-12765; full finding and supervised/private/non-root guards
    F21 -> EXISTING Bug-12766; full finding and concurrent publication guard
  other_outputs:
    implementation_map: IMPLEMENTER_FULL_REPORT
    business_security_reliability_architecture_assessments: IMPLEMENTER_FULL_REPORT
    per_item_assessments: IMPLEMENTER_FULL_REPORT
    tests_to_promote: already staged; none outstanding
    verification_gaps: none in code/test scope; publication recorded at closeout
    remediation_plan: IMPLEMENTER_ACTION
  reconciliation: three assigned findings, three existing records, no duplicates
```

## Completeness and verdict

Claim reviewed: the three assigned integration findings are fixed. This does
not certify unrelated product phases. Governing boundary: supplied findings
and spec sections 6 and 7, across launch, collection, restart, Stop and Resume.

| ID | Source / owner outcome | Surfaces | Classification / evidence | Tracking |
|---|---|---|---|---|
| F19 | supplied F19; historical writers retain ownership | historical launch, collection, restart, Stop/Resume | DELIVERED; detached hook with all parents gone before first probe, conservative boot policy | Bug-12764 |
| F20 | supplied F20; unreadable owned writers cannot escape | launch, collection, restart, Stop/Resume | DELIVERED; real nondumpable descendants, kernel completion, unrelated process remains alive, unprivileged run | Bug-12765 |
| F21 | supplied F21; Stop persists under concurrent collection | scheduler, CLI/API Stop, restart | DELIVERED; real publication barrier, two Coordinators, controller closure and final STOPPED | Bug-12766 |

Deliverable arithmetic: 3 = 3 delivered + 0 deferred + 0 design limits + 0 open
assigned bugs. All three original records still require the final code/test
and commit evidence update. No new finding or deferral requires registration.
Execution arithmetic: initial pull, all remediations and focused verification are
complete; the full suite and consolidated review also passed. Canonical issue
closeout and commit/push remain the two final execution gates at report publication.
The supplied workplan and this report contain the complete roster; no separate
visual plan is configured.

Feature completeness: COMPLETE for the three assigned integration findings.
No promised surface, assigned item, deferral or required test remains unaccounted.
The commit/push SHA and final Issue Hub update outcomes must be reported after
publication in the final response and the three existing canonical records.

```text
MODE: CHANGE_GATE | ROUND: 1 | TIER: T3
BLOCKING: 0   REGISTER: 0   ENHANCEMENT: 0   ARCHITECTURE-DECISION: 0   UNVERIFIED: 0
VERDICT: PASS (zero unresolved blocking findings)
```

The bounded review found no additional defects. Its final check includes the
retry test-helper compatibility corrections and reuses the observed focused,
unprivileged and final full-suite evidence. All intended fixes remain present.
