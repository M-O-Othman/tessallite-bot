# Retry and upgrade recovery: fixer deep review

Mode: CHANGE_GATE. Round: 1 complete bounded pass, followed by round 2 remediation
recheck. Tier: T3 (authorization, work preservation, configuration and remote Git
updates). Date: 2026-10-28. Branch: `enhancement`.
Base: `2a4058bc25c78714ef32e5ca2ea02aec13daae6c`.
Reviewed implementation tree: `cfec89059da4bc0fb691ddd043479f9bbeaa70b0`
(code, regression tests and help; before adding this report).
Reviewer: the implementing fixer performing its own review, without delegation.
Assigned scope: all eight supplied findings, F1–F8, and their direct consumers.

## Authority and intended behavior

Read `README.md`, `docs/README.md`, `docs/product/spec.md`, the architecture overview,
execution, state, guardrail and routine documents, and the existing retry review.
The requested root `Documentation.md`, `AGENTS.md`, `CLAUDE.md` and `docs/SPEC.md`
are absent. The README identifies `docs/product/spec.md` as governing.
The user supplies the Issue Hub authority: project and repository `tessallite-bot`,
branch `enhancement`, existing records Bug-12640–Bug-12647. Their scoped records and
histories were read before closeout; no duplicate records are needed.

An owner must be able to resume stopped or blocked work without widening its saved
scope, losing edits or resurrecting discarded edits. A controller upgrade must keep
tracking active review/fix plans. An integration merge must honor the target that
was approved even if it changes during the merge. Configuration must accept safe
dotted prefixes and reject unsafe or oversized prefixes before saving anything.
Repeated deleted-target admissions must produce one transition and warning.

## Implementation map

| Domain | Producer → consumer → outcome |
|---|---|
| Retry authorization | API/CLI Resume → `Coordinator._resume` → `planner.validate_jobs` plus `saved_plans.apply_constraints` → blocked or approved queue entry; fleet placement also retains the saved machine list. |
| Work and retry state | `worker.main` TERM handler → `execute_job` terminal collection → `wip_carry.save_wip` → coordinator result/patch collection → `_prepare_retry` archive and receipt → payload resume data and branch identity → fresh worker. |
| Merge safety | `LoopDriver` trust admission → adapter's expected target → `loop_git.merge_into` ancestry check and explicit remote SHA lease → atomic guarded update or refusal; normal transport errors retain ordinary retry policy. |
| Upgrade and narration | persisted scenario claim and current ledger step → legacy job-parent ownership proof → event/claim backfill and original plan polling; deletion changes trust once → event feed → narrator and conversation. |
| Configuration | load and validated save → `valid_plan_id` and prefix checks → plan artifact containment; dotted existing IDs remain accessible independently of the current prefix. |

## Complete supplied finding dispositions

Every finding is in scope, relationship ACCEPTANCE-FAILURE on the assigned path,
treatment FIX-IN-PLAN, initially BLOCKING and now resolved. Complexity confidence
is high. Existing records remain the canonical issue destinations.
All permanent guards are in
`automation/tessallite_bot/tests/test_retry_upgrade_review.py`; test prefixes below
refer to that file and contain each canonical issue number.

| Finding / capture | Severity / complexity | Root cause, fix and evidence |
|---|---|---|
| F1 / Bug-12640 | HIGH / M | Resume ran general validation without the persisted constraints. It now reapplies saved repository, machine, branch, write and approval limits before queueing. Saved-plan validation preserves explicit fixed-branch intent; legacy dynamic labels are checked against the derived branch and original request. `test_bug12640_*` proves all five denial cases after restart and prevents dispatch. |
| F2 / Bug-12641 | HIGH / M | Policy returns skipped WIP capture; TERM exited before publishing a terminal result. A dedicated Stop exception is collected as STOPPED, with further TERM ignored during teardown. FAILED, BLOCKED and STOPPED writing worktrees preserve final SHA, branch and patches before cleanup. `test_bug12641_*` covers real TERM, policy blocks, fixed/dynamic branches, with/without local commits, cleanup, fresh retries and late TERM during capture. |
| F3 / Bug-12642 | HIGH / M | Checking the fetched target before an ordinary push did not prevent recreation or restoration after concurrent deletion/rewind. The merge proves the expected tip is an ancestor, then uses an explicit target SHA lease. On failure it distinguishes observed target drift from transport errors. `test_bug12642_*` changes a real bare remote immediately before push: deletion, rewind and concurrent creation all survive unchanged; transport errors retain the normal retry path. |
| F4 / Bug-12643 | MEDIUM / M | Active resume metadata changed before the database attempt increment; the next preparation conflicted with its own archive. Archive copies and a preparation receipt are published atomically before active files change. Reentry replays that receipt, including when the old result is already removed. `test_bug12643_*` interrupts archive publication, resume replacement, identity replacement, result removal and the gap before the DB commit, then restarts and executes the next attempt. |
| F5 / Bug-12644 | MEDIUM / S | A later empty result left an earlier resume snapshot active. The worker records whether execution began; preparation retires superseded input after execution, including empty output, while dispatch/preflight failures retain unconsumed input and identity. `test_bug12644_*` proves three-attempt revert sequences on fixed/dynamic branches and dispatch-failure preservation. |
| F6 / Bug-12645 | MEDIUM / M | Recovery required fields older running claims never stored and released their ownership. It now verifies every plan job belongs to the current ledger step before backfilling event and claim metadata. `test_bug12645_*` proves active review and fixer plans stay RUNNING, occupy the correct Bot, survive another recovery, and do not schedule replacements; stale prior-step context is rejected. |
| F7 / Bug-12646 | MEDIUM / S | A job-ID regex rejected safe dotted plan IDs while configuration accepted arbitrary prefixes. Plans now have a separate bounded safe-component validator; load/save reject invalid syntax and an oversized generated dated ID. `test_bug12646_*` covers dotted creation and access after a prefix change, load/save rejection without modifying the file, and the 80-character boundary. |
| F8 / Bug-12647 | LOW / S | Every missing-target admission invoked the event-producing trust setter. It now runs only when the trust condition changes. `test_bug12647_*` exercises four scheduler passes, two merge candidates, narrator passes and interleaved unrelated completion events: exactly one trust event and one explicit deletion warning, with no merge. |

Implementation considerations: keep the existing planner, fleet, task ledger and
artifact contracts. No database migration is introduced. Required patches retain
base/checksum checks; archive evidence is not overwritten. A dynamic continuation
must retain its verified branch/worktree identity. The explicit lease cannot bypass
the ancestry check: every successful target update remains a fast-forward. Legacy
scenario recovery uses durable ownership rather than guessing from matching tool
names. Config saves still validate before backup/replacement. No new UI interaction
or translation/accessibility surface is introduced.

Options analysis: duplicating authorization rules in Resume would drift from plan
creation; the shared constraint function is preferred. Retaining a stopped folder
alone does not feed fresh workers, so terminal patch capture is required. Pinning
every retry to the original worker would break existing safe failover. A second
pre-push read cannot close the target race; ancestry plus atomic comparison is
preferred to any unguarded update. A filesystem receipt uses the existing archive
and avoids introducing distributed transactions. Disabling legacy recovery or
adopting every context plan would respectively lose ownership or adopt stale work;
the current ledger parent is the supported ownership proof. Applying the job regex
to plan names is incompatible, while accepting arbitrary paths is unsafe. Emitting
and filtering duplicate trust events later would still grow the event log. For
F2, F5 and F8, no credible alternative identified preserves the required behavior
with a smaller root-cause change.

## Self-review refinements and round 2 recheck

The complete round 1 pass found three refinements on these same finding paths:

1. F1: the initial constraint function could relabel a forbidden explicit fixed
   branch as dynamic. Resume then erased the evidence of the explicit request.
   Fixed both new validation and legacy recovery. The dynamic denial case simulates
   the base version's persisted label. Capture: Bug-12640. HIGH, M, resolved.
2. F2: handling TERM only around the execution body left artifact collection open
   to a late TERM. Teardown now disables that interruption. A real subprocess sends
   TERM from inside WIP capture and still publishes its BLOCKED result and usable
   saved work. Capture: Bug-12641. HIGH, S, resolved.
3. F3: the first push-error message called every failure target drift, which would
   bypass the ordinary transport-error retry budget. A failed push now refreshes
   remote facts and reports drift only when observed; a transport regression guards
   the direct caller's string-based routing contract. Capture: Bug-12642.
   MEDIUM, S, introduced during remediation and resolved.

Round 2 rechecked these refinements, all eight original findings, the final diff,
direct callers and permanent tests. Archive copies also use atomic replacement,
so interruption during the copy cannot publish partial evidence. Existing guards
for approvals, dynamic failover, independent worktree ownership, exact review SHAs
and prior-step plan rejection remain intact. No unresolved findings or unverified
concerns remain in this bounded review.

## Business, security, reliability and architecture assessment

Business traces exercised: a forbidden saved-plan job remains blocked after restart
and Resume; a stopped or policy-blocked writer's commits/edits appear in a fresh
worktree; an interrupted second retry continues as the third attempt; intentionally
removed edits stay removed; a dispatch failure preserves work; active pre-upgrade
review/fix plans remain attached; dotted legacy plans reopen; deleted integration
targets retain their deletion while the owner sees one warning.

Security: specification section 7 requires configuration validation, authorization,
exact SHA checks and no history rewrites. The saved constraints are enforced before
queueing; branch ownership and required-patch checks still fail closed. Safe plan
components still pass existing containment/symlink guards. No secrets are written
to code, tests, report or logs. Issue Hub calls carry explicit project/repository
scope. No unrelated tracker records are created.

Reliability: the receipt bridges filesystem preparation and the database attempt
commit; it is keyed by the old attempt and replayed only before that increment.
Stop publishes evidence after job-process cleanup. Terminal capture precedes
worktree removal. Upgrade recovery reads durable ledger ownership. The remote lease
protects the update through the server's ref transaction, rather than merely checking
an earlier fetched value. Trust event emission remains tied to a state transition.

Architecture compliance: `docs/product/spec.md` sections 6–7 and D5, plus
`docs/architecture/guardrails.md`, require recovery, guarded Git writes, validated
configuration and once-only narration. The changes use the existing coordinator,
worker, ledger and event flow. Execution/routine architecture and both user guides
describe the corrected behavior. This change neither introduces a new scheduler
nor alters deployment topology. No running service or production configuration or
state was accessed or changed.

Limits: patch restoration still requires its exact recorded base and verified
ownership. A legacy plan without current-step ledger ownership is not guessed.
This report certifies the eight requested repairs, not every future product phase
listed in the governing specification.

## Test assessment and observed commands

Tests use isolated real Git repositories, subprocess TERM, actual patch application,
remote ref changes, database restart and filesystem interruption. Mocks control the
specific race boundaries, adapter launch counts and transport outcome; they do not
bypass Git's push checks, patch application or ownership validation. Existing tests
and assertions were retained. No tests ran on the work machine.

Scratch evidence directory (relative to this checkout):
`../scratch/finding-recovery/`.

- `git pull --ff-only origin enhancement`: exit 0, already up to date at the base SHA.
- First focused regression run: exit 1, 30 passed and 4 failed; one exposed the
  dynamic-intent refinement, three were corrected test fixture/setup mistakes.
- Focused retry/loop run: exit 0, 133 passed, one dependency deprecation warning
  (`focused-2.log`).
- Broader focused run: exit 0, 229 passed, one warning, 82.23 seconds
  (`focused-3.log`). Command:
  `docker exec recovery-review-tests bash -c 'cd automation && python -m pytest -q tessallite_bot/tests/test_retry_upgrade_review.py tessallite_bot/tests/test_retry_review.py tessallite_bot/tests/test_enhancement_review.py tessallite_bot/tests/test_loop.py tessallite_bot/tests/test_orchestrator.py tessallite_bot/tests/test_saved_plans.py tessallite_bot/tests/test_scenarios.py tessallite_bot/tests/test_web.py'`.
- Regression proof on the base SHA used only the new test module, copied into an
  exported base tree in scratch; exit 1, 32 failed and 3 passed
  (`base-regressions.log`). A follow-up of the corrected repository-denial fixture,
  the other authorization cases and late Stop failed all six selected tests on
  base (`base-extra-regressions.log`). Each original finding has a failing base guard.
- Full suite: exit 0, 430 passed, 3 subtests passed, one dependency deprecation
  warning, 137.08 seconds. Required because authorization and shared configuration
  behavior changed. Exact command:

  ```bash
  docker run --rm -v "$PWD:/w" -w /w python:3.12 bash -c 'pip install -q -e ".[test]" && cd automation && python -m pytest -q tessallite_bot/tests'
  ```

  Output is captured in `../scratch/finding-recovery/full-suite.log`.

The focused container was created with `docker run --rm`, no published ports and
only the worktree/scratch mounts. Its dependencies were installed once and reused
for iterations. `docker ps` was inspected first; `ss -ltn` was unavailable on this
machine (command not found), and no listener or application stack was needed.
The full suite used its own disposable `--rm` container, removed on exit.
`docker rm -f recovery-review-tests` exited 0 and removed the focused container.
The following `docker ps` showed only the same three pre-existing containers.
No application stack, listener, named volume or network was created or changed.

## One completed remediation plan

Plan: `retry-upgrade-20261028`. Source: the user's F1–F8 review at the base SHA.
Objective: safe, lossless retries and upgrade recovery, atomic integration admission,
compatible prefix validation and once-only deletion reporting.

| Lane | Coverage and correlation | Files / shared contracts | Tier / complexity / acceptance |
|---|---|---|---|
| retry | F1, F2, F4, F5: one producer/consumer path for authorization, work, identity and attempt state | coordinator, worker, saved_plans; patches, payload, results, archive | T3 / L; scope denial, real Stop/policy matrices, interruption recovery and three-attempt tests |
| integration | F3: remote target transaction | loop_git and driver error consumer; expected SHA and ancestry | T3 / M; real deletion/rewind/creation races and transport failure |
| recovery | F6, F8: scheduler recovery and event emission | loop_driver, scenario_runs; ledger ownership, claims, trust and narrator | T2 / M; legacy review/fix upgrade and repeated scheduler/narrator tests |
| identifiers | F7: shared plan identifier contract | models, config, coordinator; validated load/save and artifact path | T3 / S; dotted legacy plans, boundary and rejection tests |

All eight map to FIX-IN-PLAN and the corresponding existing issue. No descope or
deferral. Execution order was retry's HIGH items, integration, remaining retry,
recovery and identifiers, followed by combined tests and one consolidated review.
Lanes sharing coordinator/driver were serialized; concurrency limit: one agent.
No outstanding blocked_by relationship remains. Critical path complexity: L due to
the retry/worker state matrix and restart/remote-race tests; confidence high.
Execute-review-loop handoff: if further remediation is needed, invoke it once for
this whole plan, retaining all finding records, lane dependencies, T3 tests and
tracker closeouts. The current authorized implementation was performed by the
assigned fixer and its own consolidated review; there is no pending delegated lane.

## Completeness gate and outcome packet

The bounded inventory is F1–F8, focused tests, full suite, own deep review,
documentation, existing tracker updates, commit and push to enhancement. Code,
tests, documentation, own review, full suite and container cleanup are delivered.
The eight tracker updates, commit and branch push are the remaining external
closeout steps; their actual outcomes and commit SHA are recorded in the issue
records and final response. This is a repair scope, not
a release or deployment of the full product.

`tests_to_promote`: all guards above are already in the added permanent module;
none remain scratch-only or pending.

```text
REVIEW_OUTCOME_PACKET:
  shared_handoff: docs/verification/retry-upgrade-review.md
  report_section: Self-review refinements and round 2 recheck
  implementer_handoff: FULL_REPORT (this verified durable path)
  finding_routes:
    F1 -> IMPLEMENTER/retry; capture Bug-12640; full record and test_bug12640_* above
    F2 -> IMPLEMENTER/retry; capture Bug-12641; full record and test_bug12641_* above
    F3 -> IMPLEMENTER/integration; capture Bug-12642; full record and test_bug12642_* above
    F4 -> IMPLEMENTER/retry; capture Bug-12643; full record and test_bug12643_* above
    F5 -> IMPLEMENTER/retry; capture Bug-12644; full record and test_bug12644_* above
    F6 -> IMPLEMENTER/recovery; capture Bug-12645; full record and test_bug12645_* above
    F7 -> IMPLEMENTER/identifiers; capture Bug-12646; full record and test_bug12646_* above
    F8 -> IMPLEMENTER/recovery; capture Bug-12647; full record and test_bug12647_* above
  other_outputs:
    implementation_map: IMPLEMENTER_FULL_REPORT
    business_security_reliability_architecture_assessments: IMPLEMENTER_FULL_REPORT
    per_item_assessments: IMPLEMENTER_FULL_REPORT
    tests_to_promote: IMPLEMENTER_ACTION (already permanent)
    verification_gaps: IMPLEMENTER_FULL_REPORT
    remediation_plan: IMPLEMENTER_ACTION (all code items resolved)
  reconciliation: eight supplied findings; eight canonical issue destinations;
    no omitted severity, deferral or duplicate registration
```

Review verdict after bounded round 2 recheck and the successful required suite:

```text
MODE: CHANGE_GATE | ROUND: 2 | TIER: T3
BLOCKING: 0   REGISTER: 0   ENHANCEMENT: 0   ARCHITECTURE-DECISION: 0   UNVERIFIED: 0
VERDICT: PASS (zero unresolved code-review findings)
```
