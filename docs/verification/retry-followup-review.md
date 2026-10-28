# Retry follow-up fixes: self-review

Mode: CHANGE_GATE. Risk tier: T3 (unfinished-work preservation and branch ownership).
Round 1: one bounded review of all five assigned findings and their direct consumers.
Round 2: recheck of the interrupted-restoration refinement described below.
Date: 2026-10-28. Branch: `enhancement`.
Base/reviewed input: `338470a7a2080d11bdd31d06e125270333d90e0c`.
Reviewed implementation tree: `108a5869afe584d1fba8f6628b70a8339af5f4d9`
(code, tests and guides, before adding this report).
Reviewer: implementing fixer, performing its own review without delegation.

## Authority, scope and intended outcomes

Read `README.md`, `docs/README.md`, `docs/product/spec.md`, and the architecture
overview, execution, state and guardrail documents. The requested root
`Documentation.md`, `AGENTS.md`, `CLAUDE.md` and `docs/SPEC.md` are absent.
The README identifies `docs/product/spec.md` as governing.
The user's report assigns F10, F2, F4, F9 and F7 and provides existing Issue Hub
records, scoped to project/repository `tessallite-bot`, branch `enhancement`.
Their exact records and histories were read. All five findings are in scope.

An owner must retain unfinished work through repeated failures, Stop and machine
changes; Resume must retain branch authorization after midnight and recover from
preparation errors. Valid prefix configuration must allow daily counter growth.
These are repairs to existing API/CLI and plan-card Stop/Resume workflows, not a
new feature or a certification of the specification's future delivery phases.

## Implementation map and all direct callers

| Domain | Producer, consumer and outcome |
|---|---|
| Work preservation | Worker payload's cumulative `resume` and optional tip-relative `head` patch → `apply_resume` → worker's `wip_base_sha` → both normal and exceptional `save_wip` capture sites → coordinator patch collection → `_prepare_retry` → next worker. Executed attempts publish a new cumulative snapshot; attempts interrupted before execution retain complete input. |
| Ownership and Stop | `worker.main` TERM handler → `execute_job` allocation under a temporary TERM mask → worktree/start/end/branch recording → mask restoration → STOPPED capture, optional cleanup and terminal result → coordinator Resume → verified previous-attempt ownership. |
| Retry evidence | API/CLI Resume → `_resume` (the sole production caller of `_prepare_retry`) → immutable archive and atomic receipt → active retry metadata. `job_result` continues exposing the latest mutable `retry-error.txt`; it is excluded from the archive comparison. |
| Dynamic naming | `_insert_jobs` (creation and amendment) and both `_resume` derivation paths → `_resolve_dynamic_branch` → persisted job inputs, current saved/repository pattern and protection rules → original authorized branch or BLOCKED. |
| Identifiers | `load_config` → validated configuration save and all load consumers → `_new_plan_id` → `_reserve_plan_id` → plan creation and `plan_dir`. `valid_plan_id` still accepts existing safe identifiers independently of the current prefix. |

`wip_carry.save_wip` has only the two production worker callers above;
`apply_resume` has one. The worker still ships only its existing standard-library
dependencies. No alternate dispatch, scheduler or patch-restoration path was added.

## Complete finding dispositions

Each supplied finding has relationship ACCEPTANCE-FAILURE, treatment FIX-IN-PLAN,
and was initially BLOCKING. All fixes use the existing tracker record; none is
deferred, waived, duplicated or routed out of scope. Complexity confidence is high.
Permanent guards are in `automation/tessallite_bot/tests/test_retry_followup_review.py`.

### F10 — Bug-12654 — HIGH — complexity M

Root cause: a continuing dynamic retry started at an inherited local commit and
captured only differences from that tip. An unchanged failure produced no patch,
so the coordinator retired the earlier cumulative snapshot. A fresh checkout then
lost the unpushed commit's contents.

Fix: after restoring work, both worker capture paths use the original cumulative
base; the tip-relative head patch remains available for same-checkout retries.
Tests exercise three attempts with an unpushed commit, an unchanged failure and
failover to a clone proven not to contain that commit. Edit and revert variants
prove that the latest work, including intentional removal, reaches failover.

Review refinement: Stop immediately before or after restoration, before the agent
starts, can leave a partial snapshot. `_prepare_retry` now prefers complete saved
input for any unexecuted attempt. Two additional guards prove input equality and
successful third-attempt restoration. This is the same cumulative-work-loss issue,
recorded under Bug-12654. Round 2 rechecked this consumer and both capture sites.

Options: retaining every earlier patch would resurrect deliberately discarded
changes, contrary to the existing Bug-12644 contract. Recomputing a cumulative
snapshot after execution and retaining input before execution preserves both
contracts. The fix spans worker capture, coordinator consumption and real Git
integration coverage, hence M.

### F2 — Bug-12655 — MEDIUM — complexity S

Root cause: Git could create the branch/worktree before TERM interrupted the
assignment to `result["worktree"]`. Terminal capture lacked the ownership proof,
so Resume rejected its own branch.

Fix: block TERM during allocation and successful ownership recording, then restore
the prior signal mask. Failed allocation claims no worktree. A real subprocess
sends TERM immediately after actual Git allocation, before `_git` returns;
both cleanup settings produce STOPPED evidence and successful Resume in a fresh
attempt path. Existing foreign-worktree rejection tests remain unchanged and pass.

Options: inferring ownership from an existing path could claim another worktree;
recording ownership before Git succeeds has the same risk. A bounded signal mask
keeps allocation and its record together without relaxing ownership checks. One
worker boundary with existing consumers makes this S. This does not promise
recovery from SIGKILL or machine failure during allocation.

### F4 — Bug-12656 — MEDIUM — complexity S

Root cause: immutable attempt archives included mutable retry diagnostics. A caught
filesystem error changed the active error message after its first copy, and every
subsequent archive verification rejected that difference.

Fix: exclude `retry-error.txt` from worker evidence. Real result, patch, log and
identity comparisons remain immutable. Tests first produce a validation error,
inject an OSError at receipt publication, restart the coordinator, then restore
work and execute successfully. A second case retains an old archived diagnostic
from the previous version; every immutable archived byte remains unchanged.

Options: overwriting archived diagnostics would weaken archive immutability;
versioning controller diagnostic history would add an unnecessary contract. Keeping
the latest diagnostic separate is the smallest root-cause fix. One coordinator
archive boundary and recovery guards make this S.

### F9 — Bug-12657 — MEDIUM — complexity M

Root cause: revalidation used the current UTC date to regenerate an already named
branch. After midnight, authorized jobs incorrectly failed branch-name matching.

Fix: atomically persist each job's derivation values, including UTC date. Reuse
those values while checking the current pattern, job identity and protection
policy. For older jobs without the file, use their persisted ledger creation time,
or plan creation time when that ledger entry is absent. Input publication errors
block the job with a diagnostic rather than silently adopting a branch.

Tests cover ordinary and actual saved-plan runs, FAILED and STOPPED results,
coordinator restart, preserved work and cross-day Resume, with and without the
new input file. Amendment cases prove that a later job uses its own day. Negative
cases reject a changed recorded branch, changed repository input and changed
current naming pattern; legacy fixed-to-dynamic rejection remains covered by
the existing tests. The no-ledger fallback was inspected through its persisted
timestamp query; no production upgrade was performed.

Options: accepting every recorded name would bypass authorization; always using
the plan's creation day would misname later amendments. Persisting job derivation
values preserves the original name and current validation. Multiple creation,
amendment, saved-plan and restart consumers make this M.

### F7 — Bug-12658 — LOW — complexity S

Root cause: prefix validation reserved only a minimum three-digit counter even
though the SQLite daily count grows beyond 999. A previously accepted 67-character
prefix then produced an invalid 81-character identifier.

Fix: budget the full decimal width of a signed 64-bit SQLite count; maximum new
prefix length is 51. Configuration load/save reject longer prefixes without
changing the source. A real database seeded through sequence 998 then creates
plans 999 and 1000 using the longest accepted prefix. The maximum-width generated
identifier remains within 80 characters. The earlier longest-prefix test now
checks the new limit and the maximum counter width; its path checks are retained.
Existing safe identifiers retain their separate path validator.

Options: reserving just one extra digit would repeat the failure at a later
boundary; truncating names would change identity. Full count-width headroom is
bounded and keeps the existing allocator and legacy access. One configuration
rule, its direct consumers and a database boundary test make this S.

## Business, security, reliability and architecture assessment

Business traces above run through real Git worktrees and patch application,
coordinator result collection, database transitions and retry payload generation.
The saved-plan cross-day tests use `run_saved_plan` and its real planner harness.
The new guards control the failure boundary, not ownership or patch verification.

Security: branch protection, current saved constraints, exact branch ownership,
patch checksums and exact-base application remain enforced. Persisted inputs are
inside the existing guarded job-artifact directory. No new shell interpolation,
remote trust, credentials, network routes or external data sink was introduced.

Reliability: TERM cannot expose an allocated but unrecorded worktree; immutable
attempt evidence and replay receipts retain their ordering. Unchanged retries
carry cumulative contents, while executed reverts still retire obsolete work.
Mutable controller errors can change without invalidating worker evidence.

Architecture: the changes follow governing spec sections 6–7 (recovery, evidence,
no guessing and guarded Git writes) and the existing coordinator/worker execution
and state boundaries. `docs/architecture/execution-and-machines.md` documents the
new invariants. Both user guides describe cross-day and failover behavior, and the
configuration guide gives the new prefix limit. No UI controls changed, so no
new accessibility or translation surface is introduced. Dates remain UTC.

Limits: patch transfer preserves contents, not original commit objects; a fresh
checkout still requires the exact recorded base. There was no production service,
configuration or state access, restart, live UI exercise or deployment. Verification
uses disposable containers and isolated test repositories.

## Test evidence and environment

All pytest runs took place on the configured Docker daemon. Host scratch artifacts
are beside the worktree under `../scratch/`; test temporary directories stayed
inside disposable containers. `docker ps` was inspected; `ss -ltn` was unavailable
(command not found). No deployed stack, port, volume or network was needed.

- `git pull --ff-only origin enhancement`: exit 0, already current at the base SHA.
- Initial focused run (five retry/branch/carry modules): exit 0, 113 passed,
  one dependency deprecation warning, 47.93 seconds.
  Log: `../scratch/retry-followup-focused.log`.
- Expanded focused run (eight modules including configuration/plan consumers):
  exit 1, 168 passed, 2 failed, 74.49 seconds.
  Log: `../scratch/retry-followup-focused-final.log`.
  Concurrent baseline/current pytest runs shared a container and reused job
  markers, so one run's process cleanup killed the other's agents (observed
  exits -15 and -9). This was test orchestration interference. The two affected
  tests passed serially with no source or assertion change: exit 0, 2 passed,
  23 deselected, 1.87 seconds. Log: `../scratch/retry-followup-failure-recheck.log`.
- The new module against an exported base tree: exit 1, 21 failed and 4 passed,
  14.48 seconds. Log: `../scratch/retry-followup-base-regressions.log`.
  Because that run overlapped the expanded run, a clean serial check selected
  one regression guard per assigned finding: exit 1, all 5 failed for the
  reported defects, 2.48 seconds.
  Log: `../scratch/retry-followup-base-five-guards.log`.
- Full suite: exit 0, 455 passed, 3 subtests passed, one dependency deprecation
  warning, 148.47 seconds. This includes all 25 new regression cases and all
  existing direct-consumer tests on the reviewed implementation tree.

The full suite is required by the user's workplan and by the configuration change
affecting plan creation. Exact command:

```bash
docker run --rm -v "$PWD:/w" -w /w python:3.12 bash -c 'pip install -q -e ".[test]" && cd automation && python -m pytest -q tessallite_bot/tests'
```

Log: `../scratch/retry-followup-full-suite.log`. The focused helper container was
created with `--rm`, without ports, and removed after use (`docker stop` exit 0;
its idle shell exited 137). The full-suite container also uses `--rm`.

## Single remediation plan and outcome routing

Plan identity: RETRY-FOLLOWUP-20261028, source: user's review of base commit above.
Objective: repair all five findings without weakening scope, ownership or saved-work
verification. This table records one plan for the entire assigned report.

| Lane | Coverage and treatment | Files/contracts | Tier; complexity; acceptance |
|---|---|---|---|
| recovery | F10/Bug-12654, F2/Bug-12655, F4/Bug-12656, F9/Bug-12657: FIX-IN-PLAN | coordinator, worker, carry documentation, tests and guides; cumulative patch, allocation ownership, archive receipt and branch derivation | T3; M; all `test_bug12654_*` through `test_bug12657_*`, existing retry/branch tests and full suite |
| identifiers | F7/Bug-12658: FIX-IN-PLAN | config, prefix tests and guide; allocator/path-length contract | T2; S; load/save denial, 999→1000 allocation, existing config consumers and full suite |

Dependencies: neither lane requires the other, but tests and evidence are serialized
because worker process cleanup uses shared job markers. Execution order: F10 first,
then remaining recovery repairs and identifier validation, focused tests, one complete
self-review, bounded remediation recheck, full suite, existing-record updates, commit
and non-forced push to `enhancement`. Concurrency: one implementing fixer; no agents.
Critical-path complexity: M (shared retry-state contracts and fault-boundary coverage).
Execute-review-loop handoff: this is the single plan for all authorized findings;
if handed to that workflow, invoke it once for the complete report, with these
scopes, serial evidence requirement and existing issue IDs. No further work is
authorized by the handoff itself.

`tests_to_promote`: all identified missing guards are already permanent tests in
`test_retry_followup_review.py`; none remains scratch-only or unimplemented.
The interrupted-restoration recheck retains every original fix.

```text
REVIEW_OUTCOME_PACKET:
  shared_handoff: docs/verification/retry-followup-review.md
  report_section: CHANGE_GATE rounds 1 and 2
  implementer_handoff: FULL_REPORT
  finding_routes:
    F10 -> EXISTING Bug-12654; full record and test_bug12654_* above
    F2  -> EXISTING Bug-12655; full record and test_bug12655_* above
    F4  -> EXISTING Bug-12656; full record and test_bug12656_* above
    F9  -> EXISTING Bug-12657; full record and test_bug12657_* above
    F7  -> EXISTING Bug-12658; full record and test_bug12658_* above
  other_outputs:
    implementation_map: IMPLEMENTER_FULL_REPORT
    business_security_reliability_architecture_assessments: IMPLEMENTER_FULL_REPORT
    per_item_assessments: IMPLEMENTER_FULL_REPORT
    tests_to_promote: IMPLEMENTER_ACTION (all promoted)
    verification_gaps: IMPLEMENTER_FULL_REPORT (deployment/UI not exercised)
    remediation_plan: IMPLEMENTER_ACTION (single plan)
  reconciliation: 5 findings, 5 existing destinations, no duplicate records
```

## Completeness gate and verdict

Claim reviewed: completion of the five assigned repairs, not overall product delivery.
Governing sources: user's workplan/report, spec sections 6–7, execution and guardrail
architecture. Applicable surfaces: existing API/CLI/plan-card Stop/Resume and
configuration load/save, plus their documentation.

| Deliverable | Classification | Acceptance and tracking |
|---|---|---|
| Preserve inherited work through repeated retry and failover | DELIVERED | F10 guards and full suite; Bug-12654 |
| Resume after Stop at allocation | DELIVERED | F2 guards, existing foreign rejection and full suite; Bug-12655 |
| Recover after caught preparation error | DELIVERED | F4 restart guards and full suite; Bug-12656 |
| Resume original dated branch on later days | DELIVERED | F9 ordinary/saved/amended/negative cases and full suite; Bug-12657 |
| Accept only prefixes with counter headroom | DELIVERED | F7 load/save and 999→1000 guards and full suite; Bug-12658 |

Feature completeness: COMPLETE for the five assigned repairs. Arithmetic:
5 = 5 delivered + 0 deferred + 0 design limits + 0 open bugs. No missing or deferred
deliverable, stub, waiver, out-of-scope finding or required failing test remains.
Parent execution before commit/push: five repairs and test/review gates are complete;
the explicit remaining closeout steps are existing-record evidence updates, commit
and push to the assigned branch. This report is their code/test acceptance evidence.
The durable roster is the user's five-finding report; the table mirrors all five.
Permitted wording: all five assigned findings are fixed and verified; publication
must be reported from the actual commit and push results.

```text
MODE: CHANGE_GATE | ROUND: 2 | TIER: T3
BLOCKING: 0   REGISTER: 0   ENHANCEMENT: 0   ARCHITECTURE-DECISION: 0   UNVERIFIED: 0
VERDICT: PASS (zero unresolved blocking findings in the assigned scope)
```
