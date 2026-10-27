---
name: refresh-context
description: Re-read the project's governing agent instructions, indexed project documentation, persistent parent objective, visual task plan, active plan/session context, and current workflow skill contracts in place without deleting conversation context or requesting compaction. Use when the user invokes `/refresh-context`, after context compaction or interruption, or whenever a long-running agent starts forgetting project protocols, agent-dispatch rules, or deep-review/execute-review-loop contracts.
---

# Refresh Context

## Purpose

Use this skill as a manual, read-only project reorientation command. Refresh the
instructions and project knowledge needed for the current task in the existing
conversation, then return a short summary and resume the pending user request.

This command does not clear, delete, summarize away, or compact the current
conversation. Do not request or initiate platform compaction. Do not create a
durable certificate or refresh artifact.

The command itself must not mutate the workspace. It may restore the session's
visual task-plan mirror from an already-established durable parent roster; that
is session state, not a workspace mutation. Do not edit files, create or update
tracker issues, change historical snapshots, spawn agents, run tests or services,
stage or commit, reset or clean the worktree, or change configuration. Reading
files and running a read-only session-orientation script named by the project
are allowed.

## Refresh sequence

Follow this order. Do not rely on a previous summary of any item that this
command is meant to refresh.

### 1. Reload the agent constitution

Read the project's canonical governing instruction file (CLAUDE.md or
AGENTS.md, whichever the project declares canonical) in full. If the project
keeps generated copies of that file for other agents, do not edit them. If the
canonical and generated instruction files appear inconsistent, report the
inconsistency and continue using the canonical source. Run the project's
read-only orientation helper when its instructions name one.

Pay particular attention to the rules governing:

- the code map or architecture overview and any required documentation-first
  orientation;
- issue recording in the project's tracker, including when a finding must be
  recorded immediately (blocking or high-risk) and when at lane close;
- protected or sensitive components and architecture decisions;
- any prohibition on hand-rolled review loops;
- test ownership and the failing-test (red failure) rules;
- scope, generated-copy, and no-silent-descoping requirements.

Do not replace these rules with a remembered checklist. The file is the
authority.

### 2. Re-enter the documentation index

Use the project's documentation router, if it has one, rather than guessing a
document path:

1. Read the top-level documentation index.
2. Select the relevant domain from that index and read its index.
3. Read the specific architecture, execution, guide, question, or review
   documents relevant to the current task.

For any code task, read the project's code map or architecture overview first
if it has one, then the relevant subsystem architecture document. For active
work, read the plan named by the current conversation or latest handoff and the
project's issue-tracker operating instructions. Use a scoped tracker lookup for
the relevant issue ID or search; do not treat Markdown registries the project has
frozen as current. Do not pull in archived documents or answered questions
unless the current instructions require them. Do not read the entire
documentation tree when the indexes identify a smaller route.

If a domain index materially misrepresents a document, report that as a
documentation problem; do not repair it during this read-only command.

If the project has no documentation index, read its README and the documents its
governing instructions name, and say so in the summary.

### 3. Reload the active workflow contract

Identify the operation the user is asking for and read the complete canonical
skill that owns it:

| Current operation | Required skill |
| --- | --- |
| Comprehensive feature or implementation review | `deep-review` |
| Multiple independent remediation areas | `execute-review-loop` |
| One sequential phased remediation plan | `exec-loop` |
| One hard, design-sensitive change | `complex-creative-execute-review-loop` |
| Completion, merge, release, or handoff claim | `feature-completeness-gate` |
| Filing a new defect or observation | `log-issue` |
| Backlog counts and next-work recommendation | `backlog-triage` |
| Staging, commit, or CI verification | the project's own commit or CI skill, if it provides one |

When a workflow skill requires another skill, read that dependency too. In
particular, `execute-review-loop`, `exec-loop`, and
`complex-creative-execute-review-loop` require the `deep-review` contract for
their review stage.

Do not reconstruct agent assignment, agent roles, concurrency limits, review
rounds, issue reconciliation, or completion criteria from memory. Invoke the
owning skill and follow its current text. Do not replace it with an ad-hoc
implementer/reviewer loop. Do not spawn agents merely because a remembered
workflow usually does so; follow the current user authorization and the
owning skill's dispatch contract.

### 4. Reconnect the live task

First recover any explicit unresolved parent objective: wording such as "finish
the plan", "continue until delivered", or "stay on top until closed" survives
lane completion, progress questions, interruption, and compaction. Interpret the
current user request within that objective unless the user explicitly cancelled,
replaced, stopped, or narrowed it. A lane-specific follow-up normally amends that
lane; it does not erase sibling lanes or parent gates.

Then read:

- the project's constitution or core design-principles document, if it has one;
- the active plan file, if one is named or already established;
- the latest relevant session handoff, in the location the project's
  instructions name;
- the current issue or review artifact named by the task;
- any explicit user decisions that constrain scope, branch, sequencing, or
  whether to stop before edits.

Verify the governing plan is durable and visible to normal repository inspection.
An ignored, excluded, or hidden plan may not be the sole authority; report the
authority failure and use the latest visible plan/handoff evidence without
inventing scope. Reconcile contradictory instructions chronologically: a later
explicit user decision supersedes an older stop marker, which remains historical
evidence rather than an active command.

Read the current session goal and visual task/plan state when those mechanisms
exist. Rebuild the visual plan from the durable parent roster, preserving every
pending lane, decision, reconciliation item, live gate, integration check,
completeness deliverable, and closeout. Do not replace it with only the most recent
lane. If the user explicitly established a terminal objective but its goal record
is missing, report that session-state gap; after this read-only refresh, the
owning workflow must restore it before execution resumes.

Do not invent a missing plan, decision, issue ID, review result, test result,
or agent handoff. If the project files and an old summary disagree, trust the
current files and report the disagreement. If a genuine architectural choice
is unresolved, stop at the project's documented question gate instead of
choosing one.

## Response after refresh

Return a compact summary, not a durable certificate:

```text
Context refreshed in place.
Rules: <canonical instruction file> and session orientation re-read.
Docs: <top index -> domain index -> documents actually read>.
Workflow: <canonical skill that governs the pending task>.
Protocol reminders: <only the few rules relevant to the next action>.
Parent objective: <active objective or none; source>.
Plan mirror: <reconciled item arithmetic and next runnable item>.
Next: <the next user-authorized action; resume it after this summary>.
No conversation context was deleted or compacted; no workspace changes were made.
```

After the summary, continue the pending parent task unless the refresh exposed a real
contradiction, missing user decision, or insufficient evidence. In those cases,
state the precise blocker and stop; do not silently improvise.

## Refresh triggers

Use `/refresh-context` explicitly when:

- the user asks to refresh or says "continue" after an interruption;
- a context compaction or handoff has occurred;
- the agent cannot name the governing plan, documentation path, or active skill;
- the agent is about to log an issue, dispatch agents, review code, or integrate
  changes but is relying on remembered protocol;
- the agent notices it is paraphrasing `execute-review-loop` or `deep-review`
  instead of following the canonical skill.

The command is intentionally manual. It does not run continuously, monitor
token usage, maintain a second state machine, or alter the session lifecycle.
