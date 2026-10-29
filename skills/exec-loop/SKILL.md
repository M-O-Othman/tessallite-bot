---
name: exec-loop
description: Execute one visible, sequential plan through implementation, required tests, one consolidated post-plan deep review, and evidence-backed closeout. Use when the user asks to execute a phased plan or continue until delivered.
---

# Exec Loop: Sequential Plan Execution

Use this skill for one ordered plan. The durable plan is the authority; the
visual task list mirrors it. Preserve the whole parent objective across status
questions, context refreshes, and individual phase returns.

The project's governing instructions (CLAUDE.md / AGENTS.md) take precedence
over this skill wherever they are more specific. This skill's review policy is
deliberately bounded:

- Development and implementation work is done by the implementer agent the
  project or the orchestrator assigns, at the reasoning effort it assigns.
- After every planned phase is implemented and its required tests pass, run one
  consolidated post-plan deep review with the reviewer agent the project or the
  orchestrator assigns, in a fresh context that did not write the code.
- Do not run a deep review after each phase. Do not change the assigned
  implementer or reviewer unless the user names another one, and do not add a
  phase-local reviewer or an automatic review loop.
- If the consolidated review finds an admissible blocker, the implementer fixes
  it and the same consolidated review stage performs a bounded recheck of that
  blocker and its direct regression test. This is still one post-plan review
  stage.

## Inputs and authority

The `plan` parameter is a path to a visible plan file in the location the
project's instructions name, or plan text already supplied by the user. Read it
completely before editing. Also read the project's governing instructions, its
code map or architecture overview if it has one, the relevant documentation
index, the latest session handoff, and the project's issue-tracker operating
instructions.

Before each phase, re-read the phase objective, exact file scope, dependencies,
acceptance criteria, required tests, and scope guard. Do not silently drop,
defer, rename, or widen an assigned item. A genuine product or architecture
choice pauses at the project's documented question location (a questions
document, if the instructions name one) and needs the user's decision.

Create or reconcile the visual task mirror from the durable plan. Keep parent
items visible: every phase, final completeness, consolidated review, combined
verification, and handoff. A phase return never completes the parent goal.

## Issue tracker contract

The current issue authority is the issue tracker named in the project's
instructions, scoped to the project and repository they name. Markdown
registries, intake files, promoter scripts, and temporary issue files that the
project has retired are historical material, not an active queue. Do not write
them during ordinary execution. If the project names no tracker, findings are
recorded in full in the review report and the plan handoff.

Each issue description must contain a section titled "Issue explanation" that
describes the issue in plain language for non-technical readers, with no jargon
or unnecessary technical terms and no reference to other sections or files. This
section stands on its own, in addition to the sections with technical detail.

Every tracker call is explicitly scoped. Use the exact command or API syntax the
project documents for: create (with severity, title, description, area, domain
or component, category), reserve (if supported), exact/history lookup, and
update (set status, append evidence). Follow `log-issue` for the procedure.

Search before creating. Reserve when a durable ID is needed before the complete
description is ready. Use the scoped exact/history lookup before updating an
existing ID; if the update endpoint is selected by ID alone, that lookup is the
ownership precondition, so do not invent additional update flags or API
parameters. Required issue metadata includes severity, title, description, area,
domain or component, category, source references, and creation/closure evidence
when known.

If the tracker is unavailable or a create response is lost, do not guess an ID,
use a local queue, dual-write, edit a historical registry, access the tracker's
database directly, or retry an unverified create blindly. Keep the complete
unnumbered finding in the current plan or review handoff, retry a scoped search
first, and record the outage as an execution blocker.

## Phase execution

For each phase, in dependency order:

1. Mark implementation in progress and give the implementer only that phase's
   objective, scope, acceptance criteria, and required evidence. The implementer
   is the agent the project or orchestrator assigns and stays inside the named
   files.
2. Preserve existing user edits and generated-file ownership. Make repository
   edits with the harness's file-edit tool; regenerate managed or generated
   copies only through the project's synchronization scripts.
3. Run the phase's required focused tests and deterministic checks, using the
   test commands the project's instructions give. Handle a red test under the
   project's failing-test policy. Where the project states none, apply this
   rule: a failure the phase introduced or that sits on its changed path blocks
   the phase; calling one pre-existing requires reproducing the identical
   failure on the pinned base commit.
4. Perform implementer self-review against the phase scope, producer/consumer
   fields, imports, reachable wiring, documentation, and scope guard. This is
   not a deep review and does not create a phase review cycle.
5. Record the phase handoff with HEAD, files, tests, open concerns, and the
   explicit statement that consolidated review remains pending. Continue to the
   next dependency-eligible phase; do not wait for or invent a phase reviewer.

Before moving between isolated worktrees or merging parallel trees, run an
issue-reference overlap gate (the project's documented procedure, if it has
one). Compare the introduced or meaningfully changed issue references in each
tree using scoped tracker lookups. Classify each overlap as SAME-ISSUE,
REFERENCE-ONLY, OWNERSHIP-COLLISION, or UNREGISTERED. For an ownership
collision, obtain a new tracker ID and rewrite the references in the incoming
worktree only, using the project's documented reassignment tool if it has one
(dry run first, then the real run after approval) or otherwise a manual edit
recorded in the handoff. Never rewrite references in the shared/main tree or
another incoming tree, and do not build an automatic resolver or migration
framework.

## Consolidated post-plan review

When every phase has implementation evidence and all required tests pass, run
the `feature-completeness-gate` against the whole governing specification. Then
perform exactly one consolidated `deep-review` of the final current tip with the
assigned reviewer. The reviewer reads the current files and their impact
radius, not only a diff, and:

- reports the review by coarse domain, using the governing plan's domain map
  when present rather than producing one review section per phase, step,
  commit, or file;
- keeps each domain's connected contracts, producers/consumers, tests, findings,
  and verification evidence together, with cross-domain dependencies explicit;

and checks:

- user and business outcome correctness;
- security, data integrity, outage behaviour, and operational readiness;
- architecture invariants and protected or sensitive component boundaries as
  listed in the project's instructions;
- producer/consumer names and end-to-end wiring;
- documentation, i18n/a11y where applicable, and generated-copy parity;
- required tests and whether they assert behaviour rather than shape alone;
- every plan item, scope guard, closeout, and historical-preservation rule.

The review returns the complete finding set, including non-blocking
observations. Every finding has a stable ID, severity, evidence, root cause,
impact, relationship to the change, disposition, implementation recommendation,
complexity, test/verification plan, and an explicit tracker capture or
user-decision route. Existing records are reused only after a scoped
exact/history lookup. New findings are created immediately in the tracker with
full detail; no finding is silently held in a local file or omitted because it
is non-blocking.

An admissible `BLOCKING` finding must be verified at the current tip, reachable
from a supported state, violate a named contract, be caused or newly reachable
on this plan's path, and require no product change to reach. Any introduced,
reopened, acceptance-failure, or assigned item is blocking. Every other verified
observation is preserved as `REGISTER`, `ENHANCEMENT`,
`ARCHITECTURE-DECISION`, or `UNVERIFIED`; classification never discards it.

If blockers remain, the implementer fixes the root cause and adds a committed
regression test naming the finding ID or tracker ID. If a blocker is genuinely
not testable, the closeout must say `Guard: NONE — <specific reason>`. The
reviewer then rechecks only the prior blocker set, remediation paths, direct
callers, and tests. Stop after the bounded recheck if blockers remain and report
the exact evidence; never lower the gate or start a new phase review.

## Completion gate and handoff

The plan is complete only when:

- every phase and governing deliverable is delivered or explicitly surfaced as
  an approved, currently tracked incomplete deliverable;
- all required tests and checks are green;
- the consolidated review and any bounded blocker recheck are complete;
- zero unresolved admissible blockers remain;
- every other review observation has a complete scoped tracker record (or, if
  the project has no tracker, a complete entry in the review report) or a
  documented user-decision/verification route;
- the overlap gate is recorded for any isolated-tree merge;
- generated instruction copies and managed skills pass the project's sync
  checks, where the project has them; and
- the final handoff states exact files, commands, results, unresolved concerns,
  and any live verification intentionally not run.

Do not claim full-plan completion while any phase, live gate, issue closeout,
combined integration check, or deliverable-completeness item is pending.
