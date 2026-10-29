---
name: feature-completeness-gate
description: Audit a plan, phase, feature, release, merge, orchestrator idle transition, or session handoff against its whole governing specification before calling it complete or letting a long-running parent plan stop. Use for completion claims, scope checks, feature handoffs, release readiness, parent-plan closure, or when backend work may have omitted the frontend, automation, client or integration exposure, docs/help, or another promised product surface. This is a completeness gate, not a code-quality review or implementation workflow.
---

# Feature Completeness Gate

## Purpose

Prevent a narrowed implementation plan or green review from hiding an unbuilt
product deliverable. A `deep-review` proves that implemented scope is correct;
this gate separately proves that the governing specification's whole promised
product was accounted for.

Run this gate before saying a feature, plan, phase, release, or version is
complete; before a feature merge to the main branch; and when preparing a
session handoff that makes a completion claim. Also run it before an
orchestrated run with an explicit "finish/deliver/stay until closed" parent
objective becomes idle after a lane or subtask completes.

This skill audits and reports by default. It does not implement missing work,
approve a deferral, decide product scope, close issues, or broaden the user's
authorization.

## Establish the authority chain

Read current files rather than relying on a remembered checklist:

1. The project's governing instructions (CLAUDE.md / AGENTS.md), especially its
   rules on feature/plan completeness, anti-descoping, issue tracking, test
   discipline, and architectural decisions.
2. The project's top-level documentation index, then the relevant domain index,
   if it has them; otherwise its README and the documents its instructions name.
3. The governing architecture specification and strategy for the whole
   feature. A phase plan, ticket list, or review report is evidence, not the
   governing feature boundary.
4. The active implementation plan and the latest relevant session handoff, in
   the locations the project's instructions name.
5. Explicit user decisions that approve or reject scope boundaries or
   deferrals.
6. Scoped issue-tracker history, any frozen historical registries when relevant,
   current code, tests, help, and exact verification reports needed to establish
   delivery.

Verify the active plan/roster is durable and visible to normal repository
inspection. An ignored, excluded, or otherwise hidden file may be evidence but
may not be the sole governing authority. If it is, return `INDETERMINATE` and
name the authority defect.

If the governing specification cannot be identified after targeted index and
reference tracing, return `INDETERMINATE`; do not infer a feature boundary from
the files that happened to change and do not permit a completion claim.

## Build the deliverable inventory

Extract every promised outcome from the governing specification or strategy.
For each, record its source section, intended user role and business outcome,
applicable product surfaces, acceptance evidence, and tracking state.

Use the project's own product definition (its primary users, operator and
administrator roles, and the clients, integrations, and interfaces that consume
the product) when interpreting promises. Take it from the project's
instructions, README, or architecture documents; do not assume one. When the
specification promises that one capability is usable through several surfaces
(for example a web UI, an API, a CLI, an SDK, external clients, or an AI
assistant), check each promised surface.

Check only surfaces implicated by the governing feature. Do not apply the
following list additively to every change:

- authoring and management in the control plane, admin tooling, and frontend;
- schema, persistence, versioning/deploy, import/export, and migration
  behaviour;
- serving through the project's approved entry points and its governed runtime
  path;
- background processing, scheduled refresh, caching, staleness, fallback,
  retirement, and recovery;
- catalogue, discovery, and client or integration exposure for every promised
  consumer (API, SDK, CLI, external clients, embeds, AI or conversational
  interfaces);
- authorization, role, and data-isolation parity between users, roles, and
  customers or accounts;
- audit, lineage, provenance, health, and operational visibility;
- edition or licensing variants, installation, deployment, configuration, and
  demo or sample-data behaviour when the spec makes them part of the outcome;
- frontend i18n/accessibility plus the user guide and paired help pages when
  the user-facing workflow changes;
- behaviour, contract, integration, deployed-environment, and external-client
  tests required by the risk and promised boundary.

Do not treat a review PASS, a backend suite, a checked plan box, a route that
returns 200, a schema field, or code presence alone as proof that a user can
reach the promised outcome. Reuse exact verification already reported for the
same code state unless there is a concrete reason to doubt its coverage.

## Classify every deliverable

Use exactly these final classifications:

- `DELIVERED` — the promised outcome is implemented, wired through its real
  producer-consumer path, reachable by the intended user, and supported by
  proportionate verification evidence.
- `DEFERRED-DELIVERABLE` — the governing specification promises the capability
  but it is not built. The feature remains incomplete. A valid deferral needs
  explicit current user approval, an active feature-completion issue in the
  project's tracker, and re-surfacing in the current completion statement.
- `DESIGN-SCOPED-LIMIT` — the governing specification itself deliberately
  excludes or limits the capability. A boundary introduced only by a phase
  plan, implementation convenience, or available time is not a design limit.
- `OPEN-BUG` — the capability exists but a verified defect prevents or corrupts
  its promised business outcome. Cite the active tracker issue ID and its
  reachable path.

When evidence is insufficient, use `PENDING-EVIDENCE` only as a temporary audit
state. It is not a fifth disposition: the overall result is `INDETERMINATE`, and
the feature cannot be called complete until the evidence resolves to one of the
four final classifications.

Do not move an unbuilt planned capability to the project's future-ideas or
enhancement backlog document. Such a document is for new ideas, not deferred
pieces of the feature under review.

## Decide the gate

Return one of these outcomes:

- `COMPLETE` — every promised deliverable is `DELIVERED`; any
  `DESIGN-SCOPED-LIMIT` is explicit in the governing design; no blocking open
  bug, red required test, missing assigned item, stub, TODO, or evidence gap
  remains.
- `<BOUNDED SCOPE> COMPLETE; FEATURE INCOMPLETE` — the reviewed phase, plan, or
  release scope is finished, but one or more whole-feature deliverables remain.
  Name the bounded scope exactly. Every deferral must have explicit current
  user approval and an active tracker issue, and each is re-surfaced now. Never
  shorten this outcome to "feature complete".
- `INCOMPLETE` — a promised deliverable is missing, broken, unapproved for
  deferral, untracked, or not re-surfaced; or an assigned item/test remains
  incomplete. State exactly: `feature INCOMPLETE — <deliverable> not built or
  not working (<issue ID or TRACKER RECORD REQUIRED>)`.
- `INDETERMINATE` — the governing boundary or required evidence is missing or
  contradictory. State the precise evidence or decision needed; do not guess.

An open issue blocks this completeness gate only when it lies on a promised
deliverable path and prevents that deliverable from satisfying the governing
outcome. Do not turn adjacent backlog into feature scope.

## Parent-run continuation gate

For an active parent objective, audit both product deliverables and execution
roster arithmetic: original lanes/items, decisions, reconciliation lanes,
required live or phase gates, combined integration, issue closeouts, and final
handoff. Compare the durable roster with the visual task/plan mirror. A missing
visual item is restored from the durable authority; a visual item scrolling out
of view never removes scope.

If any parent item is runnable, blocked, partial, deferred without current user
approval, or unaccounted, the caller must not become idle or emit a terminal
handoff. Return the exact remaining items and next runnable item. The owning
execution workflow then continues already-authorized work; this audit itself
does not implement it. A progress/status response is not a stop instruction.

Only a balanced parent roster with `parent remaining = 0`, plus a permitted
feature-completeness outcome, allows the caller to complete the goal or use
unqualified `done` wording.

## Preserve findings and authority

For a newly verified missing or broken deliverable, create the issue immediately
in the project's issue tracker when the current request authorizes workspace
changes. Scope every create, reserve, find, and update call to the project and
repository named in the project's instructions, and follow `log-issue`; reserve
a record when the durable ID is needed before the full record is ready, if the
tracker supports it. Never allocate an ID by guesswork, write a retired Markdown
registry, or use a local queue. A deferred deliverable stays active even when
the user approves the deferral. If the project names no tracker, record the
deliverable in full in the completeness report and the active handoff.

For a read-only audit, report `TRACKER RECORD REQUIRED` with the proposed
severity, area, title, references, and note instead of mutating the workspace.
Do not mark an issue fixed without code-level verification of the actual fix. If
an existing tracker issue is a match, use a scoped exact/history lookup before
updating it; do not create duplicates.

If classification requires a genuine product or architecture decision, write
or identify the project's questions document for the subject only when edits
are authorized, then stop for the user's decision. Never convert missing
authority into `DESIGN-SCOPED-LIMIT`.

Do not spawn agents unless the user explicitly requests agent or parallel work.

## Output contract

Return a compact, auditable report:

```text
Feature completeness: COMPLETE | <BOUNDED SCOPE> COMPLETE; FEATURE INCOMPLETE | INCOMPLETE | INDETERMINATE
Claim reviewed: <the exact completion, merge, release, or handoff claim>
Governing sources: <spec/strategy and explicit user decisions>

Deliverables
ID | Source | User role/outcome | Applicable surfaces | Classification | Evidence | Tracking/approval

Arithmetic: <total> = <delivered> delivered + <deferred> deferred + <design limits> design-scoped limits + <open bugs> open bugs [+ <pending evidence>]
Parent execution arithmetic: <assigned total> = <done> + <reconciled> + <approved deferred> + <escalated>; parent remaining = <n>
Visual plan parity: <matches durable roster | missing items restored | mismatch>
Deferred deliverables re-surfaced: <issue ID and exact missing capability, or none>
Blocking open bugs/tests: <items or none>
Tracker records required/created: <items or none>
Permitted completion wording: <exact honest statement>
```

List every deferred deliverable individually. Do not replace the matrix with a
summary paragraph, and do not use `COMPLETE` when the arithmetic or evidence is
unresolved.
