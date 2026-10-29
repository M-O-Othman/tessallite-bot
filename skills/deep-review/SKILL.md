---
name: deep-review
description: Use when reviewing a completed feature, phase, change set, or implementation for defects — when you need to judge whether it is correct for users and business outcomes, secure, operationally sound, architecturally compliant, internationalized/accessible, and well-tested. Acts as both a business user and a senior engineer, and returns a complete finding set with root-cause remediation guidance, alternatives analysis, implementation considerations, and fix-complexity estimates. Use for deep/comprehensive reviews, feature validation, pre-merge sign-off, phase close-out audits, or whenever "deep review" / "deep feature review" is requested.
---

# Deep Feature Review

## Purpose

Perform a comprehensive feature review that combines business validation, implementation review, architectural compliance verification, security analysis, operational readiness assessment, and test-quality evaluation.

The reviewer acts simultaneously as:

(1) A business user determining whether the feature delivers its intended value correctly and intuitively.

(2) A senior engineer determining whether the implementation is correct, secure, maintainable, scalable, and aligned with platform architecture.

The primary objective is to identify defects that could negatively affect users, business outcomes, operational stability, security, maintainability, or future development.

---

## Core Review Philosophy

Prioritize user correctness over implementation correctness.

A feature is defective if:

* It produces incorrect business outcomes.
* It behaves differently from user expectations.
* It silently ignores user intent.
* It violates architectural rules.
* It creates operational, security, or scalability risks.

Do not stop at identifying symptoms. Trace every finding to root cause.

Do not assume correctness because tests pass.

Do not assume correctness because code executes successfully.

Verify behaviour through evidence.

---

## Review Mode (REQUIRED — state it in the header)

This skill runs in one of three modes. Modes differ in **what may block**, not in how
carefully you look. State the mode in the report header. When invoked from
`execute-review-loop` or any implement->review loop, the mode is `CHANGE_GATE`.

| Mode | Question it answers | May block |
|---|---|---|
| `CHANGE_GATE` (default) | Does this pinned change satisfy its assigned contract without introducing or reopening a defect? | Only findings passing the admissible-blocker test |
| `PLATFORM_AUDIT` | What defects, weaknesses and risks exist in this subsystem? | Nothing — output is backlog, recall-first and deliberately exhaustive |
| `RELEASE_CERTIFICATION` | Is this frozen release candidate fit to ship? | Release-gating defects on critical journeys, migrations, deployment, security |

`PLATFORM_AUDIT` is the exhaustive sweep: run it per subsystem or milestone, on its
own schedule. It produces registered issues. It does NOT hold an unrelated completed
change hostage. Do not run `RELEASE_CERTIFICATION` after an ordinary bug fix.

Applying audit breadth as a commit gate is the specific failure this split prevents:
it makes every change responsible for every adjacent imperfection in the repository,
which is not a convergent condition.

---

## Scope and Review Rounds
Start by using the skill `refresh-context` to ensure that you have the full context of the repository's governing instructions (CLAUDE.md / AGENTS.md), architecture, and design principles. The project's own instructions take precedence over this skill wherever they are more specific.

Pin the reviewed branch or commit and state the assigned scope, the mode, and the
review round. The assigned scope is the authority — not the reviewer's judgement of
what else deserves attention.

- **Round 1 is one complete bounded pass** over the assigned scope and its direct
  production impacts. Return the COMPLETE finding set established during that pass.
  Do not drip known findings across later rounds.
- **Round 2 is a recheck, not a rediscovery.** Verify the complete prior blocking
  set, the code written to fix it, the direct callers touched by the remediation, and
  the regression tests. Reuse unchanged implementation maps and test evidence. Do NOT
  restart a fresh subsystem investigation.
- **A new BLOCKING finding may be raised in round 2 only when** the remediation
  introduced it, earlier evidence genuinely concealed it, or it could not be
  evaluated until a prior blocker was fixed. A newly noticed pre-existing adjacent
  issue is `REGISTER` — it is logged, and it does not restart the loop.
- **One remediation round.** Round 2 is the single bounded recheck. If blockers
  remain after it, stop and report them with evidence; do not start another pass.
- In `CHANGE_GATE`, load the review dimensions relevant to the lane's risk tier
  as the project's instructions define risk tiers. Where the project defines
  none, use: `T0` docs, generated files, formatting, low-risk config; `T1`
  localized component behaviour; `T2` shared contracts, schemas, cross-component
  behaviour; `T3` wrong results, security, authorization or data isolation, data
  loss, destructive writes, migrations, or protected core components. Do not
  apply every phase below additively to a one-component change. In
  `PLATFORM_AUDIT`, apply all of them.
- Compare the intended fixes against the final reviewed tip. Treat a later cumulative
  commit that removes or bypasses an earlier fix as a current regression.
- Fresh reviewers provide independent judgment. They do not repeat unchanged
  measurements or rediscover already documented call graphs.

### Review grouping

For a plan-level or multi-area review, organize the implementation map, findings,
remediation plan, verification summary, and final dispositions by coarse domain.
Use the governing plan's domains when it supplies them; otherwise derive domains
from connected business outcomes, contracts, producers/consumers, or operational
boundaries. Do not create a separate review section for every implementation
step, commit, or file. Keep related files and tests together under their domain,
and call out cross-domain dependencies explicitly. A single-component review may
use one domain, but it still reports the complete finding set.

---

## Verification Cost Discipline

Rigor and waste are not the same axis — a review can be maximally thorough and
maximally cheap at the same time if it reuses what is already proven and builds
live infrastructure once. Apply both rules on every review, not just when told to:

* **Reuse reported test results.** If the implementer (or whoever briefed you)
  handed you a test report — exact command, scope, pass/fail count — trust it
  unless you have a SPECIFIC reason to doubt a specific result (the test plainly
  doesn't exercise the claimed behavior, or the current diff contradicts it). In
  that case re-run only that one test, never the whole suite "to be sure." A
  blanket full-suite rerun of something already reported is the single biggest
  source of wasted tokens/wall-clock in a review program and is itself a review
  defect, not diligence.
* **Build live infrastructure once, reuse it many times.** When a claim requires
  real execution (a Docker container, a live server process, a real database) to
  verify, build the image/environment ONE time and run every iteration/mutation
  against that same build. Never reinstall dependencies or rebuild an image per
  test run — that turns a cheap probe into a slow, token-heavy one for no
  additional evidence. Keep such probes small and disposable, scoped to the one
  claim under test; do not leave them as committed files unless you are
  deliberately promoting one into a permanent regression test (say so explicitly
  if you do). If an earlier round or a sibling agent already took the same live
  measurement and the code has not changed since, cite that result instead of
  re-deriving the whole apparatus from scratch.

* **Abide by the constitution.** If the project has a constitution or
  core design-principles document (named in its instructions), it governs every
  design decision. Check the reviewed work against it and flag any breach
  immediately, as a blocker.

Neither rule licenses skipping real verification — do not assume correctness
because tests pass or because a prior round "already checked it" if the code
changed. They forbid *redundant* re-verification of something already proven
under the current code, not verification itself.

---

## Review Procedure

### Phases 1-2: Feature overview and implementation map

The report's Feature Overview states the business purpose, users, workflows,
success criteria, and supported modes. Its Implementation Map names every
participating component, from frontend to persistence, jobs, and tests, with its
role and the end-to-end data flows. Judge the implementation against that
overview, not against what the code happens to do.

---

### Phase 3: Validate Business Behaviour

For every user-facing workflow, mode, configuration, parameter, calculation type, aggregation mode, filter type, display mode, strategy, or behavioural variation:

1. Select concrete sample inputs.
2. Follow execution through:
   validation → computation → storage → API → frontend → user-visible outcome.
3. Verify that results match business expectations.
4. Verify consistency across all visual and behavioural indicators.
5. Verify non-default modes behave correctly.

Flag:

* Ignored parameters.
* Silent fallbacks.
* Conflicting indicators.
* Incorrect semantics.
* User-confusing behaviour.

Business correctness is mandatory.

---

### Phase 4: Review Implementation Quality

Inspect all relevant code for:

(functional defects, logic errors, unreachable code, dead code, unused imports, anti-patterns, performance issues, incorrect assumptions, incomplete implementations, configuration gaps, unwired functionality, producer-consumer mismatches, API drift, schema inconsistencies, missing validation, missing error handling).

Verify all produced data is consumed correctly and all consumed data is actually produced.

---

### Phase 5: Root Cause Analysis

For every finding determine:

(root cause, contributing factors, affected components, impact radius).

Avoid reporting symptoms without explaining why they occur.

### Phase 5a: Remediation Design and Fix-Complexity Estimate

For every finding, including non-blocking findings, design an actionable next
step. The review recommends and explains the fix; it does not apply the fix
unless the user separately asks for implementation.

Each finding must include all of the following:

* **Recommended implementation approach** — the minimal root-cause fix, the
  likely files/components to change, and the order in which the change should be
  applied. Do not recommend a symptom-only workaround or a field/guard that is
  never consumed.
* **Implementation considerations** — contracts and invariants to preserve,
  callers and producer/consumer edges to enumerate, migration or compatibility
  effects, security and data-isolation implications, concurrency or rollout concerns, tests
  to add or update, and the evidence needed to verify the fix. Include only the
  considerations relevant to this finding, but do not omit a material risk.
* **Options analysis** — when two or more credible fixes exist, compare each
  option's scope, correctness, architectural fit, compatibility, security and
  reliability implications, test burden, rollout/rollback risk, and future
  maintenance cost. State the trade-off and recommend one option with a reason.
  If there is only one credible root-cause fix, explicitly say
  `No credible alternative identified` and explain why. For an
  `ARCHITECTURE-DECISION`, options analysis and a user-facing recommendation are
  mandatory; do not silently choose a product trade-off.
* **Fix-complexity estimate** — estimate the work required to implement and
  verify the recommended fix separately from severity. Use one of:
  `XS` (one localized edit and focused test), `S` (one component with a small
  caller/test surface), `M` (multiple files in one component or a shared helper
  with integration coverage), `L` (cross-service/schema/API, migration,
  concurrency, rollout, or substantial test-matrix work), or `XL` (broad
  architecture/security/data-isolation/data-correctness work requiring
  coordinated changes or high discovery effort). Include a short rationale,
  major cost drivers, and confidence. Never infer complexity from severity:
  severe defects can have a small fix and low-severity defects can require a
  large coordinated change.

For an `[UNVERIFIED]` concern, provide a verification plan, the evidence needed
before selecting a code fix, and `Fix complexity: UNKNOWN` with the reason. Do
not invent a remediation for a behavior that has not been demonstrated.

### Phase 5b: One Remediation Plan per Report

Produce exactly **one** remediation plan for the entire review report. The plan
must cover every actionable finding and business gap in the report, including
non-blocking items; do not create one disconnected plan per finding. A finding
may be marked `VERIFY-FIRST`, `USER-DECISION`, `FIX-IN-PLAN`, or
`REGISTER-ONLY` when its evidence or authority does not permit immediate code
work, but it must still appear in the plan with its next action and owner/gate.

The plan must be directly executable through `execute-review-loop` and contain:

* **Plan identity and coverage** — a stable plan ID, source report path/date,
  objective, and a one-to-one mapping from every finding/business-gap ID to a
  planned treatment. The coverage mapping must show where an item is fixed,
  verified first, routed for a user decision, or registered as a follow-up.
* **Lane map** — one row per lane with: lane ID and purpose; the grouped finding
  or gap IDs; the correlation/proximity that justifies grouping them; expected
  files/directories/services to touch; shared primitives/contracts involved;
  risk tier; acceptance tests/evidence; and lane fix complexity with rationale.
  Group issues that share a root cause, component, contract, producer/consumer
  path, or nearby files. Keep unrelated work in separate lanes even when it is
  in the same service. Do not split a producer and its consumer into separate
  lanes without an explicit dependency and contract.
* **Dependency graph and execution order** — list `blocked_by` relationships
  between lanes, the artifact/contract that unblocks each dependency, and a
  topological execution order. State which lanes may run concurrently only when
  their files, shared primitives, contracts, and generated artifacts do not
  intersect. Serialize lanes that share a file or mutable contract. Include
  prerequisites such as schema/contract changes, migrations, security policy,
  test fixtures, or user decisions.
* **Complexity view** — preserve each finding's fix complexity and give each lane
  an aggregate complexity (`XS`/`S`/`M`/`L`/`XL`) with cost drivers, uncertainty,
  and the critical-path complexity for the full plan. Complexity is effort and
  coordination, not severity or priority.
* **Execute-review-loop handoff** — state that the operator should invoke
  `execute-review-loop` **once for this report's single plan**, passing all
  authorized finding/gap tasks and this lane/dependency map as the plan input.
  The orchestrator owns lane dispatch and issue tracker reconciliation; it must
  not run one independent loop per finding or silently drop non-blocking items.
  The handoff must state the plan's risk tiers, concurrency limits, required
  suites/evidence, and the lossless outcome-routing rule below. Findings owned
  and fixed by the current lane go to the implementer with their complete
  records; findings not implemented now go to one full-fidelity tracker record each.
  `UNVERIFIED` items enter a verification lane first;
  `ARCHITECTURE-DECISION` items pause at the documented user-decision gate;
  enhancements and registered follow-ups remain mapped rather than vanishing.

The reviewer proposes this plan and its lanes; it does not implement them during
the review. The plan is a handoff artifact, not authorization to widen the
reviewed code scope or to bypass the repository's sensitive-component and
architecture gates.

---

### Phase 6: Security Review

Assess:

(authentication, authorization, data isolation between users or customers, privilege escalation, injection risks, XSS, CSRF, SSRF, secret handling, sensitive-data exposure, unsafe trust boundaries, race conditions, TOCTOU vulnerabilities, insecure logging, insecure storage).

Evaluate both implementation and architectural intent.

---

### Phase 7: Reliability & Cloud Readiness

Review:

(retries, idempotency, failure recovery, observability, logging, metrics, alertability, debugging support, cache consistency, distributed execution, scheduler behaviour, background jobs, rate limiting, locking, state management).

Verify operation in:

(single-instance, multi-instance, autoscaling, cloud-native, stateless deployments).

Flag assumptions that fail under horizontal scaling.

---

### Phase 8: Architecture Compliance

Verify compliance with all documented architectural rules, platform standards, and design invariants.

Validate the implementation against the project's architecture documentation, not against memory or assumption:

* Start at the project's architecture documentation index, if it has one; otherwise at the architecture documents its governing instructions or README name. Use it to identify which architecture files are relevant to the feature under review (subsystem specs, schemas, design decisions, data-flow and invariant documents).
* Open any standing rules document the project names and every relevant architecture document, and read the invariants, contracts, data flows, and design decisions it defines for this feature.
* Check the implementation against each documented rule. Where the code and the architecture doc disagree, that is a finding: either the code violates the documented design, or the doc is stale and the code moved on. State which, with exact evidence from both the code and the doc.
* Also honor the non-negotiable rules in the project's governing instructions (for example protected-component guards, approved data-access paths, code-generation rules, producer/consumer field alignment, terminology, i18n) as first-class architectural invariants.
* If the project has no architecture documentation, say so in the Architecture Compliance Statement and review against the governing instructions, the established patterns in the code, and the general rules in this skill.

For every invariant:

* Confirm compliance.
* Identify violations.
* Confirm that architecture documents are followed or updated according to the new implementation.
* Verify that the help documents are updated to reflect the new implementation if required.
* Distinguish sanctioned exceptions from genuine breaches.
* Provide exact evidence (cite the code location AND the architecture doc that defines the rule).
* Explain risk.

Treat invariant violations as defects. Treat a material divergence between the implementation and the architecture docs as a defect even when the code "works" — either the code or the doc must be corrected, and the review must say which.

---

### Phase 9: Internationalization & Accessibility

Review:

Internationalization:
(hardcoded strings, missing translations, interpolation issues, locale formatting, date handling, number formatting).

Accessibility:
(keyboard navigation, focus handling, semantic structure, screen-reader support, colour dependence, contrast, interaction accessibility).

---

### Phase 10: Completeness Assessment

Identify:

(TODOs, FIXMEs, placeholders, stubs, deferred functionality, scope cuts, rough edges, undocumented limitations, accepted-but-ignored inputs, silent no-op behaviour).

Treat hidden incompleteness as a finding.

---

### Phase 11: Test Assessment

Determine whether tests validate:

(business outcomes, user expectations, non-default modes, edge cases, failure paths, integrations, end-to-end behaviour).

Flag:

* Outcome-free assertions.
* Missing business validation.
* Stale tests.
* Brittle tests.
* Excessive mocking.
* Weak coverage.
* Untested behavioural modes.

If a test, mutation, or live probe you write during this review catches a real
gap no existing test covers, report it as a `tests_to_promote` item (target
file, exact code, what it proves) so the implementer commits it with the fix.
Scratch probes that only confirmed what existing tests already cover need not be
kept. The review itself does not commit tests.

---

## Repository-Specific Review Obligations

Honor the project's governing instructions (CLAUDE.md / AGENTS.md) throughout
the review. In particular:

* Read the project's code map or architecture overview, if it has one, before
  tracing implementation paths.
* Query the project's issue tracker (as named in its instructions) with explicit
  project and repository filters for active bugs and in-flight work, following
  the tracker procedure the instructions document. If the project names no
  tracker, record every finding in the review report itself.
* Preserve every newly identified bug through the lossless outcome-routing
  contract below. Lane-owned findings being implemented now are carried to the
  implementer in full and retained in the review artifact; findings not
  implemented now receive one full-fidelity scoped issue tracker record. Never
  manually allocate issue IDs or use a local queue to transfer a
  lane-generated defect away from its implementer.
* Do not modify the project's protected or sensitive components, as listed in
  its instructions, without a confirmed bug rooted there or explicit user
  approval; and do not recommend such a change when a fix in the consumer
  suffices.
* For shared primitives, enumerate every caller when a new invariant is introduced or
  reviewed; do not validate only the originally reported caller.
* When reviewing a coverage or guard tool, actively inspect its own enumeration logic
  for blind spots, and whether unknown shapes fail open or fail closed.
* Do not descope or defer an assigned item without explicit user approval.
* Check the change against every pinned or non-negotiable fix rule the project's
  instructions list. A change that breaks one is `BLOCKING` (it violates a
  documented architecture invariant). Where the project's instructions do not
  already cover them, apply these general rules:
  1. **Authorization by construction.** Where the project defines a component
     that decides what a user may see or do, access follows only from that
     component applied at the point the data or action is produced. A new check
     that decides access after the fact by comparing names, ids, or lineage is a
     violation, even when it closes a real leak. Never recommend such a check as
     a remediation; the remediation is to apply the owning authorization
     component at the right layer, or to refuse.
  2. **Approved paths only.** Where the project defines approved entry points or
     a governed execution path, a new path that bypasses them, or a consumer
     that recomputes a result the governed path owns, is a violation.
  3. **No redundancy.** New logic that duplicates a feature another module or
     service already owns is a violation; point to the owner.
  4. **Simplest solution.** When the change is far larger than its issue, name
     the simpler alternative in the finding so the user can choose it.

If the review is read-only and the user did not authorize repository changes, report
the required outcome-routing, issue tracker, and test-promotion actions in the output
rather than silently modifying the repository.

---

## Finding Requirements

Every finding must contain:

* Unique identifier.
* Severity.
* Title.
* Evidence (referencing verified implementation locations).
* Root cause.
* User or business impact.
* Recommended implementation approach (the minimal root-cause fix and change
  sequence).
* Implementation considerations (invariants, affected callers, tests, and
  rollout or compatibility concerns as applicable).
* Options analysis and a recommended option, or the explicit statement
  `No credible alternative identified` with its rationale.
* Fix-complexity estimate (`XS`/`S`/`M`/`L`/`XL`, or `UNKNOWN` for an
  unverified concern), with rationale and confidence. This is separate from
  severity.
* Planned treatment and the lane ID in the report's single remediation plan.
* **Relationship to the reviewed change:** `INTRODUCED`, `REOPENED`,
  `MADE-REACHABLE`, `ACCEPTANCE-FAILURE`, `ADJACENT-PRE-EXISTING`, or `ENHANCEMENT`.
* **Disposition:** `BLOCKING`, `REGISTER`, `ENHANCEMENT`, `ARCHITECTURE-DECISION`,
  or `UNVERIFIED`.

If a concern cannot be reproduced or verified directly, mark it `[UNVERIFIED]` and
explain why. Preserve it in the complete findings list with a verification plan;
never speculate about a code fix without that marker.

### Complete Finding Set (REQUIRED)

The report must include every finding or concern identified during this review
round, not only the findings that hold the lane open. This includes
`BLOCKING` and non-blocking `REGISTER`, `ENHANCEMENT`,
`ARCHITECTURE-DECISION`, and `UNVERIFIED` entries. Do not hide a finding in
Feature Overview, notes, a test section, or the final verdict because it is
pre-existing, low severity, unreachable, or already filed.

Round 1 returns the complete set established by its bounded pass. Round 2 is a
recheck, so it must carry forward every prior finding's disposition/status and
include any newly eligible finding under the round-2 rules. A `PASS` verdict
means zero unresolved `BLOCKING` findings; it does not permit an empty finding
list when non-blocking findings were identified. If no findings or concerns
were identified, state that explicitly and return an empty list.

Every finding entry must be self-contained enough for the orchestrator to
reconcile it with issue tracker: stable finding ID, severity, fix complexity,
evidence, relationship, disposition, remediation guidance, and whether an
existing scoped tracker issue captures it. If the reviewer cannot determine
whether it is already captured, mark that capture state `UNKNOWN` for the
orchestrator to resolve; do not omit the entry.

### Lossless Review Outcome Packet (REQUIRED)

The complete report is an implementation artifact, not disposable conversation.
Do not reduce it to a blocker list before handing it forward.

At the end of every primary review and recheck, return a
`REVIEW_OUTCOME_PACKET` containing:

* `shared_handoff` — `<review-artifact location named in the project's instructions>/<plan-id>-<lane-id>-handoff.md`, or
  `INLINE-READ-ONLY` when repository writes were not authorized;
* `report_section` — the unique stage/round heading under which the exact report
  is appended. The implementer, reviewer, and orchestrator read this same file
  directly. Do not create report copies, duplicate manifests, or checksum
  exchanges;
* `implementer_handoff` — `FULL_REPORT`, never `BLOCKERS_ONLY`, together with
  the exact full report content or its verified durable path;
* `finding_routes` — one row for every finding ID, with exactly one primary
  destination:
  * `IMPLEMENTER` for assigned, acceptance-failure, introduced, reopened, or
    made-reachable work that the current lane must fix. Carry the complete
    finding record, its plan lane, and every related `tests_to_promote` item.
    Do not create another tracker issue merely to unload this work from the lane.
  * `REGISTER` for a verified finding not implemented in the current lane. Create
    one scoped tracker record per finding; never bundle several reviewer IDs into an
    umbrella record. The tracker description retains the complete finding body.
  * `USER_DECISION` for an architecture/product decision. Preserve the complete
    finding in one tracker record and the corresponding questions document.
  * `VERIFY` for `UNVERIFIED`. Preserve the evidence gap and complete
    verification plan in one tracker record.
* `other_outputs` — explicit routes for the implementation map, business traces,
  security/reliability/architecture assessments, per-item assessments,
  `tests_to_promote`, and the single remediation plan. These all go to the
  implementer as part of `FULL_REPORT`; they may not be omitted because they are
  not findings.

An existing tracker issue counts as the destination only when it links to a durable
record containing equivalent detail for this finding ID. A terse registry line
without such a linked record is not lossless capture.

For a `REGISTER`, `USER_DECISION`, or `VERIFY` route, keep tracker metadata concise
(`severity`, `title`, `refs`, and other supported fields), then retain the full
finding in its description: evidence, root cause, impact, recommended
implementation, implementation considerations, options and recommendation,
complexity, verification/test plan, shared handoff path/section, and stable finding
ID and shared review artifact.

The packet is invalid when any report finding is absent, any substantive report
section has no forward route, the implementer receives only blocker summaries,
multiple distinct findings are collapsed into one tracker record, or a record retains
only a title/one-line note. The caller must reject an invalid packet and resume
the reviewer with the exact missing material.

### The admissible-blocker test

In `CHANGE_GATE` mode, use `BLOCKING` only when ALL FIVE hold:

1. **Verified** against the pinned current tip — demonstrated, not suspected.
2. **Reachable now**, with the path stated, from a currently supported input,
   configuration, persisted state, concurrency model, or documented deployment
   topology. A code-level proof of a security or data-integrity bypass substitutes
   for a runtime path.
3. **Violates a contract** — an assigned acceptance criterion, a documented
   architecture invariant, a security invariant, or an expected business outcome.
4. **Caused by, or on the path of, this change** — `INTRODUCED`, `REOPENED` or
   `MADE-REACHABLE` by it, or a live CRITICAL/HIGH defect on the exact production
   path being modified.
5. **Needs no product change to reach** — not dependent on a future feature, an
   unsupported configuration, manual database corruption, an impossible
   construction, or a change to the product contract.

Anything `INTRODUCED` or `REOPENED` by the change is `BLOCKING` regardless of
severity, and remains owned by the current implementer. Recording the defect in
issue tracker never transfers responsibility to another lane.

You must not assert `BLOCKING` without stating the clause-2 supported-state witness,
the clause-3 violated contract, and the clause-4 relationship. A finding missing any
of the three is reported as `UNVERIFIED`. A concern reachable only if the product
were first changed is `ENHANCEMENT` or `ARCHITECTURE-DECISION` — never `BLOCKING`.

### Always blocking — never classifiable

The classification system does not reach these, in any mode:

* **A failing test that blocks the lane under the project's failing-test (red
  failure) policy.** Apply that policy as the project's instructions state it.
  Where the project states none: a failure introduced or reopened by the change,
  or one on its changed production path, blocks; calling a failure pre-existing
  requires reproducing the identical failure on the pinned base commit. Do not turn a base-proven adjacent failure
  into implementation scope or a mandatory escalation unless it invalidates the
  lane evidence or the user explicitly required the broader suite to be green.
* Any assigned item unimplemented, or left as a stub, TODO, placeholder or no-op.
* Any test weakened, narrowed, skipped, deleted, or mocked past its boundary to
  obtain green.
* Any deferral or descope of an assigned item without explicit user approval.

### Everything else is preserved

A verified adjacent pre-existing defect that this change neither worsens nor makes
newly reachable is `REGISTER`: route its complete record to one full-fidelity,
explicitly scoped tracker issue, then move on. It does not hold the change open. `ENHANCEMENT` and
`ARCHITECTURE-DECISION` are likewise preserved through their packet routes, not
owned by this lane — `ARCHITECTURE-DECISION` items are also raised to the user per
the project's architectural-decision rules.

Never use a classification to defer an assigned task, hide a failing test, or
override the user's scope.

### Every BLOCKING finding terminates in a test

A blocking finding is not closed on prose. Closing it requires a committed test that
names the finding ID or tracker issue ID and that fails against the pre-fix code. Where
a blocking finding is genuinely untestable, the closeout must state
`Guard: NONE — <specific reason>`. Silence is not an acceptable outcome. Report
these as `tests_to_promote` items with target file, exact code, and what they prove.

---

## Severity Guidelines

CRITICAL:
(Security exposure, data loss, failure of data isolation between users or customers, severe business corruption, architectural breach with production impact.)

HIGH:
(Incorrect business behaviour, broken workflows, significant reliability issues, unsupported feature behaviour.)

MEDIUM:
(Partial correctness issues, maintainability concerns, incomplete implementations, moderate UX defects.)

LOW:
(Minor inconsistencies, edge-case issues, localized quality concerns.)

ENHANCEMENT:
(Non-defective improvements that would materially improve usability, maintainability, or clarity.)

---

## Output Contract

Produce a report with:

1. Header — **mode, pinned code state, assigned scope, risk tier, and review round.**
2. Feature Overview.
3. Implementation Map.
4. Complete Findings, including blocking and non-blocking entries, each carrying
   its relationship, disposition, remediation approach, implementation
   considerations, options analysis, and fix-complexity estimate.
5. Business Logic Verification Traces.
6. Security Assessment.
7. Reliability Assessment.
8. Test Assessment.
9. Architecture Compliance Statement.
10. `tests_to_promote`, when applicable.
11. One Remediation Plan for the complete report, including the finding/gap
    coverage map, lane table, expected file scopes, correlation rationale,
    dependencies, execution order, risk tiers, lane/critical-path complexity,
    and the one-call `execute-review-loop` handoff.
12. `REVIEW_OUTCOME_PACKET` with one shared handoff path/section,
    full-report implementer handoff, one route per finding, and routes for every
    other substantive report output.
13. Final Verdict.

For each finding use this minimum structure (additional evidence is welcome):

```text
FINDING: <stable id>
TITLE: <short defect or concern title>
SEVERITY: <CRITICAL|HIGH|MEDIUM|LOW|ENHANCEMENT>
FIX COMPLEXITY: <XS|S|M|L|XL|UNKNOWN> | confidence=<high|medium|low> | rationale=<...>
RELATIONSHIP: <...>
DISPOSITION: <BLOCKING|REGISTER|ENHANCEMENT|ARCHITECTURE-DECISION|UNVERIFIED>
EVIDENCE: <verified locations or the precise evidence gap>
ROOT CAUSE: <...>
IMPACT: <user/business/operational/security impact>
RECOMMENDED FIX: <implementation approach and sequence>
IMPLEMENTATION CONSIDERATIONS: <relevant invariants, callers, tests, rollout and compatibility concerns>
OPTIONS ANALYSIS: <compared options and trade-offs, or why no credible alternative exists>
RECOMMENDED OPTION: <option and reason; for UNVERIFIED, the verification action>
PLANNED TREATMENT: <FIX-IN-PLAN|VERIFY-FIRST|USER-DECISION|REGISTER-ONLY>
LANE: <lane id in the single remediation plan>
CAPTURE: <existing scoped tracker issue ID, newly created scoped tracker issue ID, or UNKNOWN>
```

Use this report-level structure for the single remediation plan:

```text
REMEDIATION PLAN: <stable plan id>
SOURCE REPORT: <report path/date>
OBJECTIVE: <business outcome and scope of the remediation>
COVERAGE: <every finding/gap id -> FIX-IN-PLAN|VERIFY-FIRST|USER-DECISION|REGISTER-ONLY, with lane id>
LANES:
  - <lane id> | items=<finding/gap ids> | correlation=<why these belong together>
    files=<expected files/dirs/services> | contracts=<shared primitives/contracts>
    risk_tier=<T0|T1|T2|T3> | complexity=<XS|S|M|L|XL> | acceptance=<tests/evidence>
DEPENDENCIES: <lane -> blocked_by lane(s) -> unblocking artifact/contract>
EXECUTION ORDER: <topological order; identify concurrently safe lanes and serialized lanes>
CRITICAL PATH COMPLEXITY: <XS|S|M|L|XL> | rationale=<coordination/uncertainty drivers>
EXECUTE-REVIEW-LOOP HANDOFF: invoke execute-review-loop once with this plan;
  pass all authorized items, lane map, file scopes, dependencies, order, risk tiers,
  concurrency limits, required tests/evidence, and issue tracker capture obligations.
```

Use this report-level packet structure:

```text
REVIEW_OUTCOME_PACKET:
  shared_handoff: <review-artifact path>/<plan-id>-<lane-id>-handoff.md|INLINE-READ-ONLY>
  report_section: <stage and round heading>
  implementer_handoff: FULL_REPORT
  finding_routes:
    - <finding id> -> <IMPLEMENTER|EXISTING|REGISTER|USER_DECISION|VERIFY>
      destination: <remediation lane|tracker issue ID|questions path>
      payload: <FULL_FINDING_RECORD>
      tests_to_promote: <ids or NONE>
  other_outputs:
    implementation_map: IMPLEMENTER_FULL_REPORT
    business_security_reliability_architecture_assessments: IMPLEMENTER_FULL_REPORT
    per_item_assessments: IMPLEMENTER_FULL_REPORT
    tests_to_promote: IMPLEMENTER_ACTION
    verification_gaps: IMPLEMENTER_FULL_REPORT
    remediation_plan: IMPLEMENTER_ACTION
  reconciliation: every finding has exactly one primary route; every substantive
    report section has a destination; tracker records retain full-fidelity descriptions
```

The Final Verdict must state the counts explicitly, in this form:

```
MODE: CHANGE_GATE | ROUND: 1 | TIER: T2
BLOCKING: <n>   REGISTER: <n>   ENHANCEMENT: <n>   ARCHITECTURE-DECISION: <n>   UNVERIFIED: <n>
VERDICT: PASS (zero unresolved blocking findings) | BLOCKED (<n> blocking)
```

`PASS` requires zero unresolved BLOCKING findings. It does NOT require zero
observations. Returning registered observations alongside `PASS` is the expected,
correct outcome — not an unfinished review.

Round 1 must present the complete verified finding set from that pass. Later-round
reports must state which prior findings were rechecked, which files and production
paths changed, which earlier evidence was reused, and whether the final tip still
contains every intended fix.

Every conclusion must be evidence-based.

Never speculate without marking the statement as [UNVERIFIED].

Never report a symptom without identifying root cause.

Never assume behaviour; verify it through implementation and execution flow analysis.
