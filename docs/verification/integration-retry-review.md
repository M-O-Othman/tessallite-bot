# Integration retry findings: fixer review

MODE: CHANGE_GATE. TIER: T3. Round 1 complete bounded pass; round 2 remediation
recheck. Branch: `bot-integration`. Date: 2026-10-28.
Base: `9d6da0598f3ce4790e82efde474b8c3fbb700dec`.
Reviewed implementation tree: `96d2d387ba35834e3ac0bf3d5987ea6eee4fda3d`
(staged code, tests and help, before adding this report).
Reviewer: the implementing fixer, performing its own review without delegation.
Scope: supplied F1–F8 and the three supplied earlier findings on the same recovery paths.

## Authority and expected outcome

Read `README.md`, `docs/README.md`, `docs/product/spec.md`, the architecture overview,
execution, state and guardrail documents, the relevant guides and preceding retry
reviews. Root `AGENTS.md`, `CLAUDE.md`, `Documentation.md` and `docs/SPEC.md` are
absent; the README identifies `docs/product/spec.md` as governing. The current user
workplan supplies the branch, test, tracker, isolation and delivery requirements.
Issue Hub scope is project/repository `tessallite-bot`. All eleven records were
looked up with that explicit scope; existing records remain the canonical capture.

Resume must preserve one execution's ownership and work until its termination is
established. A fresh invocation must produce its own review. An upgrade must retain
safe historical jobs and their artifact locations. Retried writing work must use
the patch matching its actual starting commit, and an authorized handover must
retain the replacement placement. The direct API must give an actionable error
for an empty plan without changing it.

## Implementation map and caller assessment

| Domain | Real producer → consumer → outcome |
|---|---|
| Dispatch and collection | coordinator dispatch → unique remote folder and persisted `dispatch_dir` → worker `dispatch_id`/attempt result → identity-checked collection → task ledger, fleet ownership, events and UI. Ownership is committed before the launch command. |
| Retry and Stop | CLI, chat button and direct Resume API → shared scheduler file lock → validation and receipt/archive → payload → worker branch ownership and SHA-selected patch restoration. Stop preserves partially allocated worktrees before terminal publication. |
| Upgrade | idempotent column migration → safe ID validation and startup reservation recovery → legacy payload location proof → legacy result/branch ownership reconstruction → collection, listing and continuation. |
| Handover | authorized team departure → one database transaction for Bot, machine, machine intent, harness and placement evidence → planner validation on Resume → fleet placement within the remaining saved constraints. |

Enumerated shared callers: `valid_job_id` is used by planning, insertion and artifact
boundaries; `validate_jobs` is used by planning, amendments and Resume. Its optional
placement argument comes from trusted handover state, never from model job fields.
Batch validation still checks dependencies and cycles. `_remote_job_dir` supplies
collection and live logs; dispatch creates a fresh folder and then persists it.
`_FileLock` is used by tick and Resume in the same acquisition order (file lock,
then in-process lock); CLI, chat and direct API callers acquire neither first.
Worker Git calls retain ordinary signal behavior except allocation, where only
the worker defers TERM. Direct worker invocations also clear prior message/output
files. Patch preparation verifies and transports both patch forms for all writing
jobs; restoration still checks the exact base and checksum.

## Complete finding set and disposition

All eleven are ACCEPTANCE-FAILURE, initially BLOCKING, FIX-IN-PLAN and resolved
by the final reviewed implementation. No item is out of scope. Complexity estimates
have high confidence. Regression names below are in
`automation/tessallite_bot/tests/test_integration_retry_review.py`.

| Finding / existing capture | Severity; complexity | Root cause, remediation and permanent guard |
|---|---|---|
| F1 / Bug-12681 | HIGH; L | A controller launch diagnostic released ownership, shared folders admitted old results, and Resume did not share tick's process lock. Commit RUNNING ownership and a unique dispatch folder before launching; require matching plan/job/machine/attempt/dispatch identities; restore legacy uncertain reservations on startup; serialize Resume with collection. `test_bug12681_*` covers lost replies, a real detached worker, restart, competing writers, stale copied results and two coordinators collecting/resuming concurrently. |
| F2 / Bug-12682 | HIGH; S | A reused message file outranked fresh stdout. Unique dispatch folders isolate normal launches; the worker also removes prior message/output files for direct and legacy invocations. `test_bug12682_*` proves clean text from a failed review cannot approve the next empty successful invocation. |
| F3 / Bug-12683 | MEDIUM; S | Unconditional history reconciliation applied an incompatible ID grammar. Accept bounded safe dotted and underscore-leading components while retaining path containment and symlink guards. `test_bug12683_*` starts from a schema missing the newer columns and completed/running historical IDs, then checks construction, listing/API and result collection. Existing unsafe-ID regressions remain intact. |
| F4 / Bug-12684 | MEDIUM; M | Baseline results lack branch/attempt fields required by the new ownership consumer. Reconstruct only the original attempt's persisted identity; the worker verifies expected machine, worktree path, registered branch holder and exact tip before reuse. `test_bug12684_*` uses the baseline result shape with real Git worktrees and proves success plus foreign-worktree/tip-drift refusal. |
| F5 / Bug-12685 | MEDIUM; M | Recomputing artifact paths after home resolution lost the old location. Persist each launch's directory; archive it in the retry receipt; adopt a former controller-expanded path only when its payload matches the persisted job, agent, checkout and branch. `test_bug12685_*` covers different homes, result/log/patch collection, rejected unrelated payloads, stable saved locations and archived dispatch evidence. |
| F6 / Bug-12686 | MEDIUM; M | Only dynamic retries transported/selected the head patch. Verify and transport both forms for every writing retry; select the head form only when its base equals the actual start. `test_bug12686_*` commits, pushes, edits, fails and restores successfully on the pushed tip, while rejecting unrelated fast-forward drift. |
| F7 / Bug-12687 | MEDIUM; M | Handover changed placement without changing original intent or authorization evidence. Update them atomically and supply the exact recorded Bot/machine/harness tuple to planner validation. `test_bug12687_*` proves Stop/failure resumes on the replacement after restart and rejects mismatched placement evidence. Saved-plan limits still apply. |
| F8 / Bug-12688 | LOW; XS | Direct Resume did not translate `ConfigError`. Return HTTP 400 with the amend-or-replan explanation. `test_bug12688_*` checks the direct endpoint and unchanged FAILED state. |
| Earlier / Bug-12673 | MEDIUM; M | Git can register a worktree before its checkout hook fails, and inherited TERM masking can leave the hook running. Unmask TERM in Git's child process, verify a newly registered expected path/branch even after nonzero allocation, and record ownership before delivering the worker's pending Stop. `test_bug12673_*` sends process-group TERM during a real hook and then resumes successfully. Foreign-worktree guards remain active. |
| Earlier / Bug-12674 | MEDIUM; M | Creation time can precede a legacy job's first naming. Compare the recorded branch against recorded launch/result dates before persisting derivation inputs. `test_bug12674_*` covers blocked creation on day one, baseline naming on day two and upgrade/Resume on day three with preserved work, using each evidence source. |
| Earlier / Bug-12675 | MEDIUM; S | A failover preflight failure retained an input whose head patch belonged to a different start. SHA-based selection chooses the matching cumulative patch instead. `test_bug12675_*` proves the three-attempt original/alternate/alternate sequence with interruption after restoration. |

Implementation considerations: preserve saved repository/machine/branch/approval
constraints, immutable retry receipts, original-base cumulative work, foreign
worktree ownership, fast-forward Git updates and all direct callers. The two new
nullable job fields use the existing idempotent migration mechanism; no service or
deployed configuration changes are needed. Unknown launches conservatively retain
ownership until a valid result or verified process termination is available.
Unverifiable historical ownership or naming remains blocked with a reason.

Options analysis: clearing a shared result alone cannot isolate late workers, so
unique folders plus identity checks are preferred. Treating an SSH error as proof
of nonexecution cannot be made safe. Silently adopting a branch or artifact folder
without its persisted ownership evidence would widen authority. A controller-wide
lock reuses the existing scheduler primitive rather than adding another queue or
distributed transaction. Permanently pinning all retries to the old machine would
break authorized failover. Patch rebasing onto arbitrary branch changes would lose
the exact-base guarantee. No credible alternative identified for clearing stale
messages, accepting bounded safe historical IDs, preserving partial-allocation
ownership or translating the API exception: omitting those root-cause fixes leaves
the assigned outcomes broken.

## Round 1 refinements and round 2 recheck

The bounded self-review found refinements within the existing F1/F5 records:

* F1: handling the old uncertain diagnostic only in Resume left its branch free
  between startup and Resume. Startup now restores RUNNING before fleet admission.
* F1: a second controller could prepare a retry while tick was collecting the old
  result. Resume now takes tick's file lock before its in-process lock. The permanent
  concurrent-coordinator test verifies the result is archived before attempt 1 queues.
* F5: resetting the active dispatch field erased the prior attempt's remote location
  from history. The immutable preparation receipt now retains that location.

Round 2 rechecked these complete refinements, the unchanged eleven fixes, all
Resume callers, migrations, artifact consumers, and permanent guards. No new
product feature or adjacent audit was introduced. All guards are permanent tests;
there are no unpromoted test probes or unresolved findings.

## Business, security, reliability and architecture assessment

Business traces cover actual Git commits, a real pushed tip followed by new edits,
worktree cleanup/restoration, live process-group Stop, a detached worker whose reply
is discarded, old result formats, safe historical IDs and the direct HTTP route.
The regression assertions check outcomes, retained work and refusal of unrelated
ownership rather than only checking fields.

The governing spec section 7 requires machine isolation, branch ownership and no
guessing. Coordinator reservation/identity checks, worker ownership checks and the
planner's exact handover tuple preserve those rules. Execution/state documentation
now explains the persisted directory, legacy migration, lock and patch contracts.
No additional service, message broker, tracker or execution path was introduced.
The current task-ledger reconciliation model remains as documented in
`docs/architecture/state-and-data.md`; this bounded fix does not claim to complete
the whole product's future D1 architecture.

Shell arguments remain quoted and prompts remain payload data. Unsafe paths and
symlinks remain rejected. Saved-plan authorization and protected branches remain
enforced. Launch uncertainty, restarts and retry receipts retain evidence rather
than releasing ownership. Authentication, browser rendering, translation and
accessibility surfaces are unchanged; the API error follows the existing chat
behavior and both user guides were updated.

## Verification evidence

All execution used disposable `--rm` containers on the configured Docker daemon.
No application stack was deployed, no ports/volumes/networks were created for a
stack, and no existing application container or running bot was changed. Only
this task's own test containers were entered. Temporary files and logs are in
`../scratch`; baseline sources were extracted with `git archive`, without checking
out or changing another branch.

Early focused run: exit 1, 192 passed/3 failed; corrected a test fixture import and
the real inherited-signal-mask failure. Next focused run: exit 0, 195 passed.
An expanded targeted run: exit 0, 60 passed. First full run: exit 1, 474 passed/1
failed because the existing remote-home test still expected the shared directory;
its updated assertions retain the worker-home invariant and verify the isolated
persisted path. The next full run passed: exit 0, 478 passed and 3 subtests passed.
The final lock/schema guard refinements have their own delivery validation below.

Final focused validation: exit 0, **61 passed**, one dependency deprecation warning,
30.51 seconds. Command within the task's disposable container:

```bash
cd /w/automation && python -m pytest -q tessallite_bot/tests/test_integration_retry_review.py tessallite_bot/tests/test_enhancement_review.py
```

Serial base verification used the same permanent regression module against an
archive of `9d6da0598f3ce4790e82efde474b8c3fbb700dec`: expected exit 1,
**21 failed / 3 passed**, 36.56 seconds. Every assigned finding has a failing
positive witness; the three passing cases are existing rejection behavior. This
base run followed the focused run serially, in a separate container/process
namespace from the full suite. Earlier exploratory runs also showed the failures;
they were not substituted for this serial comparison. Log:
`../scratch/integration-serial-guards.log`.

Final required full suite: **exit 0, 479 passed, 3 subtests passed**, one dependency
deprecation warning, **175.31 seconds**. Log:
`../scratch/integration-delivery-full.log`. The full suite is required by the user
and covers the shared coordinator/planner contract and persisted schema additions.
`git diff --check` and `git diff --cached --check` also exited 0.
After completion, `docker ps --filter ancestor=python:3.12` listed no test containers:
all task test containers were removed automatically by `--rm`.

Exact required full-suite command (unchanged):

```bash
docker run --rm -v "$PWD:/w" -w /w python:3.12 bash -c 'pip install -q -e ".[test]" && cd automation && python -m pytest -q tessallite_bot/tests'
```

## One remediation plan and outcome routing

Plan identity: integration-retry-review, source: the user's review of
`9d6da0598f3ce4790e82efde474b8c3fbb700dec`. All assigned items are FIX-IN-PLAN.

| Lane | Items and correlation | Files/contracts | Risk; complexity; acceptance |
|---|---|---|---|
| recovery | F1–F6, Bug-12673–12675: one dispatch/ownership/WIP producer-consumer chain | coordinator, worker, planner ID grammar, regression tests, execution/state/help; launch identity, safe components, retry receipt and patch bases | T3; L; corresponding permanent guards, unsafe-path regressions and full suite |
| placement | F7: authorized replacement placement across handover/Resume | team changes, planner and coordinator; trusted placement tuple | T3; M; Stop/failure, restart and mismatched-evidence guards |
| API | F8: direct consumer of Resume errors | plan route and HTTP regression | T1; XS; actionable 400 and unchanged plan |

Dependency/order: recovery → placement → API → focused tests → one consolidated
self-review → one remediation recheck → required full suite → tracker closeout,
commit and branch push. Lanes sharing coordinator/planner were serialized by one
fixer; concurrency limit one agent. Overall critical-path complexity L, primarily
historical compatibility and execution ownership. No decision or deferral is open.
This is one report-level plan; if handed to an execution orchestrator, invoke
`execute-review-loop` once with this entire coverage map, not once per finding.
The current user authorized direct implementation and own review without delegation.

```text
REVIEW_OUTCOME_PACKET:
  shared_handoff: docs/verification/integration-retry-review.md
  report_section: Complete finding set; Round 1 refinements and round 2 recheck
  implementer_handoff: FULL_REPORT
  finding_routes:
    F1 -> EXISTING Bug-12681
    F2 -> EXISTING Bug-12682
    F3 -> EXISTING Bug-12683
    F4 -> EXISTING Bug-12684
    F5 -> EXISTING Bug-12685
    F6 -> EXISTING Bug-12686
    F7 -> EXISTING Bug-12687
    F8 -> EXISTING Bug-12688
    earlier Stop hook -> EXISTING Bug-12673
    earlier naming date -> EXISTING Bug-12674
    earlier failover patch -> EXISTING Bug-12675
  payload: full finding records, implementation considerations and permanent guards above
  other_outputs:
    implementation_map: IMPLEMENTER_FULL_REPORT
    business_security_reliability_architecture_assessments: IMPLEMENTER_FULL_REPORT
    per_item_assessments: IMPLEMENTER_FULL_REPORT
    tests_to_promote: already permanent in test_integration_retry_review.py
    remediation_plan: IMPLEMENTER_ACTION; single plan above
    verification_gaps: NONE
  reconciliation: eleven findings, eleven existing canonical records; no duplicates
```

## Bounded completeness gate

Claim reviewed: delivery of the eleven assigned integration-branch findings.
Governing sources: user workplan; spec section 7 and branch recovery section 6;
execution/state/guardrail architecture documents. Each row in the finding matrix
is one promised outcome, with its production surface, permanent guard and tracker.

| Deliverable | Applicable surface | Classification | Evidence / tracking |
|---|---|---|---|
| Uncertain launch and stale attempt ownership | scheduler, CLI, chat, direct Resume | DELIVERED | F1 guards / Bug-12681 |
| Fresh nonempty reviews | dispatch, direct worker, review consumer | DELIVERED | F2 guard / Bug-12682 |
| Safe historical job IDs | upgrade, listing/API, collection | DELIVERED | F3 guards / Bug-12683 |
| Baseline dynamic ownership | upgrade, Resume, worker | DELIVERED | F4 guards / Bug-12684 |
| Historical artifact locations | polling, log, patch, retry history | DELIVERED | F5 guard / Bug-12685 |
| Edits after a successful push | fixed-branch retry | DELIVERED | F6 guards / Bug-12686 |
| Authorized replacement placement | handover, Stop/failure, Resume | DELIVERED | F7 guards / Bug-12687 |
| Actionable empty-plan error | direct API | DELIVERED | F8 guard / Bug-12688 |
| Stop during checkout hook | worker allocation, Resume | DELIVERED | Bug-12673 guard |
| Branch first named after creation | legacy upgrade, Resume | DELIVERED | Bug-12674 guards |
| Preflight failure after failover | worker patch restoration | DELIVERED | Bug-12675 guard |

Feature completeness: **assigned eleven-finding repair scope COMPLETE**.
Arithmetic: 11 = 11 delivered + 0 deferred + 0 design-scoped limits + 0 open bugs.
Parent execution roster: eleven repairs and their review/test evidence complete;
tracker closeout, commit and push are the final external delivery actions, performed
after this report is staged. No visual-plan tool is available; the user workplan and
this durable coverage matrix retain all assigned items. No outcome is deferred.
This review makes no claim that unrelated whole-product phases are complete.

```text
MODE: CHANGE_GATE | ROUND: 2 | TIER: T3
BLOCKING: 0   REGISTER: 0   ENHANCEMENT: 0   ARCHITECTURE-DECISION: 0   UNVERIFIED: 0
VERDICT: PASS (zero unresolved blocking findings)
```
