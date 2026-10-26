# Universal Task Engine

## One contract for every task

Every piece of work initiated by a person, the Chief of Staff, a Bot, an event,
a schedule or an external Tool has a **durable task instance**. A scenario step
is a template; each attempt and each repeat of that step has its own task
record and append-only history.

This is a **work ledger**, not a second code executor. It cannot push, merge,
approve, or call tools by changing a task status.

| Field | Meaning |
|---|---|
| id, source_key | Stable task reference and idempotent origin key |
| title | User-readable assignment |
| source_type, trigger_type, trigger_ref | Origin: manual, planner, Bot, tool, event, schedule or prior outcome |
| project, scenario, run_id, branch | Context; Git branch is optional |
| owner | **Always required** accountable owner |
| executor, machine | Actually assigned worker and machine, when known |
| state | QUEUED, ASSIGNED, RUNNING, BLOCKED, COMPLETED, FAILED, CANCELLED |
| progress, blocker | Progress and mandatory reason for blocked work |
| outcome, completion | Reported outcome, distinct from execution status |
| evidence | Structured result facts and artifact references |
| next_action, parent_id, attempt | Follow-up, delegation and retry linkage |
| work_task_history | Immutable changes to state, ownership and result |

Existing coordinator jobs are adopted without execution. Scenario steps
produce a fresh task for every event/outcome transition, including repeated
reviews. The underlying job executing a scenario step is linked as a child
and is not double-counted in the management report.

## API contract

- GET /api/tasks — scoped task list, optional project, branch, state and owner
- GET /api/tasks/brief — management briefing, branch review counts, blockers,
  task owners, executor/machine, next work and integration trust
- POST /api/tasks — create manual, planner, Bot, event or tool-reported work
- GET /api/tasks/{id} — task details
- PATCH /api/tasks/{id} — update an editable task's owner, progress, blocker,
  completion, outcome, evidence and next action, with optional expected state
- GET /api/tasks/{id}/history — immutable task activity
- POST /api/tasks/{id}/follow-up — follow-up triggered by its outcome

Engine-controlled coordinator jobs and scenario tasks are **read-only**
through the generic task API. They are completed only through their original
trusted execution paths. Generic task edits cannot bypass a scenario merge.

The /api/operations response exposes tasks and task_brief, and the Chief of
Staff's read-only reporting uses the same records.

## Example: recurring review and fix

A review task may finish with a report containing two HIGH findings. The
review task is COMPLETED, but the **branch is not converged**. A separate fixer
task may be owned by Atlas on one machine, produce a pushed SHA and result
evidence, then trigger a new review task executed on another machine.

A later review with no HIGH or CRITICAL findings is a separate recorded task.
A merge task completes only when a merge result is recorded, and the integration
branch has a separate trust state. The briefing can say that a branch had three
reviews, still has blocking findings, or merged into integration-work.

No GPT-specific task type or tool implementation is needed for this.

## Generic evidence gates

Scenario steps may declare per-outcome evidence requirements in TOML:

    [scenarios.example.steps.fix.required_evidence]
    pushed = ["pushed_sha", "tests.full_passed=true", "self_review.passed=true"]

    [scenarios.example.steps.merge.required_evidence]
    merged = ["merged_sha", "target"]

An outcome cannot advance if these required paths are absent or false.
The =true suffix requires an actual JSON Boolean true (not the string "true").
Gates are **configuration and validation** in the engine, not changes to
external Tools. The authenticity of evidence depends on the credential and
execution adapter that submits it; this does not create a cryptographic
attestation of an external test result.

## What this branch implements

- Task table, immutable task history and management projections in SQLite.
- Task creation, ownership, retry, progress, blocker and completion APIs.
- Existing-job adoption and automatic ledger updates from job events.
- One ledger entry per scenario event, with outcome-triggered follow-up tasks.
- PM briefing in the Chief of Staff conversation and the live team panel.
- Grounded branch review counts, findings, recorded merges and integration trust.
- Per-outcome evidence gates to prevent missing/failed results advancing work.
- Additional regression tests for task and scenario lifecycle invariants.

## What is not claimed as complete or production verified

The new Python suite has not been run in a live checkout. The previous
real-world gaps remain separate: an end-to-end sample run; automated merge
conflict recovery and findings handover; actual affected-service pre-push test
and fast-deploy controls; 60-minute review timeouts, two-timeout hold and
WhatsApp escalation; parallel isolated fixers and moving-branch rebase tests;
independent loop supervision and full security validation.

The generic evidence gate can prevent **scenario advancement**, but it
cannot retroactively prevent a tool that already pushed code from doing so.
A pre-push quality policy needs an appropriate trusted execution boundary.

**No changes to OpenClaw and no changes to external GPT.** Main is untouched.
