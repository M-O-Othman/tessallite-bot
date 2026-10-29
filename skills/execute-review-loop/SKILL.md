---
name: execute-review-loop
description: Execute a multi-area plan with explicit scope, parallel-safe implementation lanes, required tests, one consolidated post-plan deep review, and lossless issue outcomes. Use when the user asks to execute a multi-area plan or continue until delivery.
---

# Execute Review Loop: Multi-area Implementation, One Final Review

Use this skill for one complete plan containing independent implementation
areas. The durable plan is the source of truth. The visual task list is only a
live mirror and must retain the parent objective, all lanes, dependencies,
combined checks, completeness, review, and handoff.

The project's governing instructions (CLAUDE.md / AGENTS.md) take precedence
over this skill wherever they are more specific. The agent policy is:

- Every development or implementation worker (the implementer) is the
  implementer agent the project or the orchestrator assigns, at the reasoning
  effort it assigns.
- After all authorized implementation lanes and required tests finish, one
  consolidated post-plan deep review is run by the reviewer agent the project or
  the orchestrator assigns, in a fresh context that did not write the code.
- There is no deep review after an individual lane or phase. Do not change the
  assigned implementer or reviewer unless the user names another one, and never
  add an automatic phase-review loop.
- If the consolidated review identifies blockers, the implementer remediates
  them and the same consolidated review stage performs one bounded recheck of
  that blocker set. This is not a new lane review.

## Scope and plan validation

Read the complete plan, the project's governing instructions, its code map or
architecture overview if it has one, the relevant documentation index, the
latest handoff, and the project's issue-tracker operating instructions before
dispatch. Normalize one coverage map containing every finding, gap, deliverable,
acceptance criterion, required test, user-decision gate, integration check, and
handoff item exactly once. Record lane scope, expected files, dependencies,
risk tier, acceptance evidence, and complexity. Do not silently rewrite a
contradictory plan; pause and report the exact plan defect.

Keep implementation lanes separate unless their files, contracts, migrations,
shared primitives, or generated outputs overlap. Serialize shared scope. A
parallel lane may not edit another lane's files, generated copies, or handoff.
Do not dispatch agents unless the user (or the orchestrator acting within the
user's authorization) authorizes agent or parallel work; when working without
agents, execute the same lane boundaries in the current session.

Before every lane, re-read its plan entry and scope guard. Do not descope,
defer, rename, or widen assigned work. A genuine architecture or product choice
goes to the project's documented question location (a questions document, if
the instructions name one) and waits for the user's decision.

## Issue tracker authority and outcome routing

The current issue authority is the issue tracker named in the project's
instructions, scoped to the project and repository they name. Markdown
registries and retired intake or temporary-ID material remain historical only.
No normal execution step writes them, uses a local fallback queue, performs dual
writes, guesses IDs, or accesses the tracker's database directly. If the project
names no tracker, every finding is preserved in full in the review report and
the shared handoff instead, and the routes below that say "tracker record" mean
"complete entry in the review report".

Every create, reserve, find, and update call must carry explicit project and
repository scope. Use only the command or API syntax the project documents, and
follow `log-issue` for the procedure.

Route outcomes as follows:

1. `IMPLEMENTER`: assigned, acceptance-failure, introduced, reopened, or
   made-reachable work stays with its implementation lane in full detail.
2. `EXISTING`: use only after a scoped exact/history lookup proves that an
   existing tracker issue contains the same finding and equivalent evidence.
3. `TRACKER_CREATE`: every verified finding not fixed in the current plan gets
   an immediate, complete scoped tracker record. Preserve the full finding body,
   evidence, impact, root cause, relationship, disposition, fix plan, and
   verification plan.
4. `USER_DECISION`: preserve the complete finding in the tracker and link the
   questions document; do not turn a missing decision into a scope limit.
5. `VERIFY`: preserve the evidence gap and verification plan in a complete
   tracker record. `UNVERIFIED` is not permission to omit the observation.

Reserve a record when a durable ID is needed before full metadata is ready, if
the tracker supports it. Search before any create. If a response is lost or the
tracker is down, do not retry blindly: keep the complete unnumbered record in the
shared handoff, search first, and report the outage as a blocker. Do not print
or commit tracker credentials.

## Implementation lanes

For each lane in topological order:

1. Mark implementation in progress and give the worker only the lane objective,
   exact scope, acceptance criteria, required tests, known dependencies, and
   complete assigned finding records. The worker is the assigned implementer.
2. Preserve existing uncommitted work. Regenerate generated instruction copies
   and managed skill copies only through the project's synchronization scripts.
3. Run the lane's required focused tests and deterministic checks, using the
   test commands the project's instructions give. Handle a red test under the
   project's failing-test policy; where it states none, a failure the lane
   introduced or that sits on its changed path blocks the lane. Reproducing the
   identical failure on the pinned base commit is the only evidence that it is
   pre-existing.
4. Perform implementation self-checks for reachability, imports, field names,
   shared-primitive callers, protected or sensitive component boundaries (as
   listed in the project's instructions), documentation, and scope. This is
   not a deep review.
5. Record one shared handoff section containing HEAD, exact files, tests and
   results, acceptance evidence, open concerns, and lane status. Keep all report
   material lossless; a blocker-only digest is invalid.

### Isolated-tree overlap gate

Before merging isolated trees, compare introduced or meaningfully changed issue
references from pinned base and tip commits. Use scoped tracker exact/history
lookups and classify each overlap as `SAME-ISSUE`, `REFERENCE-ONLY`,
`OWNERSHIP-COLLISION`, or `UNREGISTERED`.

For `OWNERSHIP-COLLISION`, reserve or create the correct new scoped tracker
issue, then rewrite the colliding references in the incoming worktree only. Use
the project's documented reassignment tool and exact invocation if it has one:
run a dry run first and, after approval, the real command against that incoming
tree. If the project has no such tool, make the rewrite as a manual, reviewed
edit in the incoming tree and record it in the handoff.

The incoming tree must be clean for the actual rewrite. Never run the rewrite
against shared/main or another incoming tree. Resolve the overlap manually and
document the decision; do not create an automatic conflict resolver or a
migration framework.

## One consolidated post-plan review

After every lane, required test, combined integration check, and plan
deliverable is implemented, run the `feature-completeness-gate` against the
whole governing specification. Then run exactly one consolidated `deep-review`
of the current final tip with the assigned reviewer. The reviewer reads current
files and their impact radius, not only the diff, and returns the complete
finding set, including non-blocking observations.

The consolidated review is grouped by coarse domain, not by implementation lane,
step, commit, or individual file. Use the governing plan's domain map when one
exists; otherwise group by connected contracts and business outcomes. Keep each
domain's files, producers/consumers, tests, findings, and verification evidence
together, and record cross-domain dependencies once at the relevant boundary.

The review covers user/business outcomes, strict compliance with the project's
constitution or core design principles (if it has such a document), security
and data integrity, operational readiness and outage behaviour, architecture and
protected components, producer/consumer alignment, i18n/a11y where relevant,
generated-copy parity, tests, deployment assumptions, and every plan acceptance
item.

Every finding record contains a stable ID, severity, title, evidence, root
cause, impact, relationship to the change, disposition, complexity,
implementation recommendation, affected callers, tests or verification plan,
and its tracker or user-decision destination. The review packet retains the full
report in the shared handoff and routes every substantive section, not just
blockers.

An admissible `BLOCKING` finding is verified at the current tip, reachable from
a supported state, violates a named contract or invariant, is caused or made
reachable by this plan, and needs no product change to reach. Any unimplemented
assigned item, weakened/skipped test, red required test, introduced/reopened
defect, or acceptance failure is blocking. Other verified observations remain
`REGISTER`, `ENHANCEMENT`, `ARCHITECTURE-DECISION`, or `UNVERIFIED` and receive
complete tracker capture; they are never silently discarded.

Every blocker closes at root cause with a committed regression test naming the
finding ID or tracker ID. If genuinely untestable, the closeout states
`Guard: NONE — <specific reason>`. The implementer fixes blockers; the reviewer
then performs one bounded recheck of the prior blockers, remediation paths,
direct callers, and tests. If a blocker remains, stop and report it with
evidence.

## Completion and handoff

Do not close a lane or the run merely because implementation returned. The
parent run is complete only when:

- all coverage-map entries, phases, deliverables, dependencies, decisions, and
  combined checks are accounted for;
- required tests are green and no tests were weakened, skipped, or deleted to
  obtain green;
- the one consolidated review and any bounded blocker recheck are complete;
- zero unresolved admissible blockers remain;
- every non-blocking observation has a complete scoped tracker record (or a
  complete review-report entry where the project has no tracker) or a
  documented decision/verification route;
- any isolated-tree overlap has its overlap-gate evidence;
- generated instruction copies and managed workflow skills pass the project's
  sync checks, where the project has them;
- historical reports, plans, comments, and snapshots remain preserved; and
- the final handoff names exact files, exact commands/results, unresolved
  concerns, and live checks intentionally not run.

Return counts for plan items, implemented lanes, tests, review findings by
disposition, tracker routes, and remaining work. Never use an unqualified
`COMPLETE` while any original item, required gate, or parent handoff remains.
