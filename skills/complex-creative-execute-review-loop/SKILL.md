---
name: complex-creative-execute-review-loop
description: Drive one hard, creative, or architecturally sensitive change spec-first, implement it with an explicit self-check, then run one consolidated review after the complete plan is green. Use when design correctness is the main risk, including novel algorithms, changes to core or protected engines, correctness-critical cross-cutting features, and protocol changes.
---

# Complex-Creative Execute-Review-Loop: Spec-First → Implement → One Final Review

## Purpose

Take ONE genuinely hard change — where the correctness of the design is the
dominant risk — and drive it to a verified-correct state through three gates:

0. **Requirements clarity** — the intent, acceptance criteria, and boundaries are
   unambiguous.
1. **Spec authoring** — the implementer writes and self-checks a detailed
   technical spec when the change has meaningful design risk.
2. **Implementation and final review** — the implementer builds the complete plan and
   performs an implementation self-check; one consolidated review runs
   only after the complete plan and required tests are green.

The design record makes invariants, proof obligations, edge cases, and tests
explicit before implementation. The final review checks both the
implementation and spec fidelity as part of the same post-plan review. This
keeps the workflow rigorous without adding a separate reviewer stage or an
automatic review loop.

This skill layers an optional spec phase on top of
`execute-review-loop`. For implementation mechanics, test discipline, and the
single final review, follow `execute-review-loop` ("Implementation
lanes" and "One consolidated post-plan review") and `deep-review`. The
project's governing instructions (CLAUDE.md / AGENTS.md) take precedence over
this skill wherever they are more specific.

## When to use

- Changes to the project's core or protected engines (as listed in its
  instructions) where output correctness is at stake — for example query
  planning, code generation, pricing, ledger, scheduling, or data-transformation
  engines where a defect yields wrong results.
- Novel or subtle algorithms: equivalence or matching rules, approximate or
  derived computation, cache coherence, transitive closure, cost models,
  concurrency protocols.
- Correctness-critical cross-cutting features that touch a producer and many
  consumers with a non-obvious contract.
- Anything under the project's **protected or sensitive component** rules that
  the user has explicitly approved changing for a confirmed bug or feature.

## When NOT to use

- A flat list of independent fixes → use `execute-review-loop` (parallel lanes).
- A single, mechanically-obvious change with no design risk → implement it and
  get one final review; a full spec phase is overhead.
- A phased plan already written and approved → use `exec-loop`.

## Parameters

- `task` — the one change to make. A description, a bug/feature reference, or a
  pointer to an already-written problem statement. If the intent is ambiguous,
  run the clarity gate before anything else.
- `spec_author` — the implementer agent the project or the orchestrator assigns
  for the optional design record, at the reasoning effort it assigns.
- `implementer` — the implementer agent the project or the orchestrator assigns
  for every implementation lane, including protected-component work.
- `reviewer` — the reviewer agent the project or the orchestrator assigns for the
  one consolidated review after the whole plan is implemented and green, run in
  a fresh context that did not write the code. Use another agent for any of
  these roles only when the user names one.
- `spec_path` — where the design record lives. Default: the project's
  architecture or design-document location as named in its instructions, using
  its file-naming convention, when architecture changes require a durable spec.
- `max_review_rounds` — one final review stage, with at most one bounded
  recheck of the same blocker set after one remediation batch.

---

## Orchestration

You are the **orchestrator**: run the clarity gate, keep the plan visible, and
use the `implementer` for any authoring or implementation work that is
required. After the complete plan is green, run exactly one consolidated review
stage with the `reviewer`. Give any implementation worker a description
beginning with `implementer:` and the review stage a description beginning with
`reviewer:`.

### Phase 0 — Requirements clarity gate

Judge whether the intent, acceptance criteria, and scope boundary are
unambiguous. For a creative change, capture the confirmed problem statement
(the "what must be true when this is done") in the plan or spec. Only stop to
ask the user when a genuine either/or would send the whole design down the wrong
path. Write such questions to the project's documented questions location and
wait; otherwise proceed.

### Phase 1 — Spec authoring and self-check

Use the `spec_author` to produce a detailed technical spec at `spec_path` when
the change warrants one. The author must actively investigate the real codebase,
tests, and architecture docs. The author self-checks the design before
implementation; there is no separate design reviewer stage.

The spec is not ready until it covers all of:

1. **Problem and context** — concrete failure evidence and business impact.
2. **Invariants** — non-negotiable correctness, security, and data-integrity
   properties.
3. **Design** — data structures, decision points, matching rules, and emitted
   behaviour.
4. **Exact scope and seams** — every file/function and producer/consumer contract.
5. **Edge cases and failure modes** — chosen serve, refuse, or error behaviour;
   fail closed for security- or correctness-sensitive cases.
6. **Correctness argument** — a proof sketch for each invariant.
7. **Test plan** — known-answer, adversarial, regression, and contract coverage.
8. **Rollout and rollback** — flags/configuration, disable path, and persisted
   artifact behaviour.
9. **Open questions** — unresolved decisions that require user authority.

### Phase 2 — Implement and self-check

Use the `implementer` for implementation. The implementer:

- Implements the complete plan and the design record without silent scope drift.
- Investigates any mismatch at root cause, updates the plan/spec and records the
  clarification before proceeding.
- Runs the required deterministic tests (using the project's test commands) and
  performs a self-check for unwired code, dead imports, producer/consumer
  mismatches, boundary cases, and documentation gaps.
- Keeps all protected-component approvals and architecture decision gates intact.

### Phase 3 — One consolidated final review and closeout

After the complete plan and required tests are green, run exactly one
consolidated `deep-review` with the `reviewer`. The review includes spec fidelity,
business correctness, security, operational soundness, architecture invariants,
field alignment, i18n/a11y where applicable, and test quality. Report that one
review by coarse domain, keeping connected contracts, findings, and verification
evidence together rather than splitting it by implementation phase or file.

If that review identifies admissible blockers, the implementer performs one bounded
remediation batch. The same review stage then performs one bounded
recheck of the listed blockers, changed direct callers, and regression tests.
The recheck is not a new discovery loop. Route every finding through the
project's scoped issue-tracker protocol (`log-issue`), or, if the project names
no tracker, preserve it in full in the review report.

### Phase 4 — Final integration and closeout

- Run the combined integration check for affected components and preserve exact
  test commands/results.
- Reconcile the design record with the implementation and document any approved
  clarification.
- Record the structured summary: `items_done`, `files_touched`,
  `review_rounds`, `status`, `open_findings`,
  `scope_requests`, and `new_bugs`, plus `spec_path` and the
  invariant-to-test mapping.
- Commit and push only when the user-authorized task includes that boundary.
- Keep frozen historical records unchanged except for explicitly authorized
  read-only banners or status annotations.

---

## Why this shape

- **Design-first catches expensive design errors.** A written spec exposes
  invariants and edge cases before implementation buries them in code.
- **Implementer self-check preserves speed and ownership.** The author/implementer
  validates the design and implementation against the plan without inserting a
  second default review workflow.
- **One final review in a fresh context is the independent gate.** It checks the integrated
  result end to end after the complete plan is green, with a bounded recheck only
  when the first review identifies blockers.
- **Invariants become tests.** Each important proof obligation maps to a
  behaviour or contract test instead of remaining prose.

## Failure modes to avoid

- Implementing before requirements or the design record are clear when the
  change is genuinely design-sensitive.
- Letting the implementer silently deviate from the plan/spec.
- Treating a passing shape assertion or partial suite as end-to-end evidence.
- Starting a second discovery loop after the bounded review recheck.
- Sprawling beyond the approved scope under a "while I'm here" temptation.
