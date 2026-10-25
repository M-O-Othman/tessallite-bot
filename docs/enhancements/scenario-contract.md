# Tessallite Bot — Configurable scenario contract

## The unit of work

**Every scenario is a graph of linked Event → Task → Tool → Outcome units.**

- **Event** — the fact that activates a unit.
- **Task** — what the unit should do, in plain language.
- **Tool** — GPT, Chief of Staff, fixer Bot, Git merger, test script, or another registered capability.
- **Outcome** — a named evidenced result; it emits the next event or closes with $done, $blocked or $pause.

Cycles are intentional. The graph is **opt-in per project**; a project can use no scenarios
or several completely different scenarios. There is no hardcoded default loop.

**Chief of Staff** is the single planner/decision tool, not a fixer Bot.
**GPT review** is a callable tool, not a Bot.
**Fixer Bots** are persistent team members with personalities, distinct PNG avatars,
machines, coding harnesses, context, and achievement histories.

## Example

```toml
[scenarios.branch_convergence]
enabled = false
projects = ["tessallite-workspace"]
start_event = "branch_submitted"
description = "Owner-configured review/fix loop"

[scenarios.branch_convergence.steps.branch_submitted]
task = "Review exact pushed SHA with GPT; save findings by severity"
tool = "gpt_review"
[scenarios.branch_convergence.steps.branch_submitted.outcomes]
reported = "chief_assesses"
failed = "$blocked"

[scenarios.branch_convergence.steps.chief_assesses]
task = "Chief of Staff assesses the report and its severity"
tool = "chief_of_staff"
[scenarios.branch_convergence.steps.chief_assesses.outcomes]
needs_fix = "fix_branch"
ready_to_merge = "integration_gate"
unclear = "$pause"

[scenarios.branch_convergence.steps.fix_branch]
task = "A free fixer Bot fixes, self-reviews, commits and pushes"
tool = "fixer_bot"
[scenarios.branch_convergence.steps.fix_branch.outcomes]
pushed = "branch_submitted"
failed = "$blocked"

[scenarios.branch_convergence.steps.integration_gate]
task = "Merge reviewed SHA only if integration branch is trusted"
tool = "git_merge"
[scenarios.branch_convergence.steps.integration_gate.outcomes]
merged = "$done"
untrusted = "$pause"
failed = "$blocked"
```

This is **only a scenario definition**, not an implementation of any tool. Named
tools above require adapters registered with the controller.

## Exact workday policy for the future branch-convergence adapter

1. Owner develops and pushes a task branch, then explicitly queues that branch in an
   enabled project scenario. Fetch and pin the **exact remote SHA**.
2. GPT reviewer performs a real deep review of that SHA on an eligible machine.
   Save a nonempty report with stable finding IDs and CRITICAL/HIGH/MEDIUM/LOW severities.
3. Chief of Staff reads the actual report and records a structured assessment. Missing,
   malformed or ambiguous results block rather than imply approval.
4. If CRITICAL or HIGH exists, the branch remains untrusted and enters the fixer pool.
   Schedule round-robin across queued branches and currently available real Bots/machines.
   Review and fix can use different tools and different machines.
5. A fixer must perform a self deep review, resolve findings, commit and push.
   Verify the pushed SHA, invalidate any earlier review of the old SHA, then review again.
6. A feature branch with no CRITICAL/HIGH may be considered for merge, subject to the
   **special integration branch** being trusted. Merge only the exact reviewed source SHA.
7. Every scenario configures its own integration branch (e.g.
   enhancement-tasks-loop-integration-work). After any integration merge, trust resets.
   No further branch merges may happen until the new integration SHA is reviewed.
8. On integration, CRITICAL/HIGH always prevents trust. MEDIUM/LOW makes integration
   untrusted and prioritises its review/fix above other queued branches. Only Chief of
   Staff may declare MEDIUM/LOW ceremonial/insignificant, with an audited rationale.
   This waiver cannot bypass CRITICAL/HIGH.
9. Software, not an unconstrained AI shell prompt, owns Git verification and merging:
   check exact SHAs, remote, protected-branch policy, integration trust, writer lock,
   and push outcome. Never force-push. Abort on drift.
10. Every completed tool step emits recorded facts and updates the UI graph and status:
    event, tool/Bot, machine, branch, input/output SHA, evidence and outcome.

The generic router remains independent of this branch-specific trust policy.
Integration review uses the same scenario mechanism; its priority is a property of
the branch-convergence policy adapter, not every scenario on every project.

## Implemented on chatGPT-changes

- Validated project-specific Event/Task/Tool/Outcome graphs saved in existing TOML.
- One-screen Automation editor; no nested scenario configuration wizard.
- SQLite queue for branch enrollments, fair tool claims and linked outcomes, with
  immutable event history and a snapshot of the graph used by each run.
- GET/PUT scenario APIs plus enrollment, tool claim, outcome and history operations.
- Disabled by default, no automatic tool runs from simply saving/enrolling a branch.

## NOT IMPLEMENTED — must not be reported as running

- Automatic GPT invocation, report extraction/severity parsing.
- Chief of Staff AI verdict engine and logged waiver decisions.
- Real Bot fixer pool selection, capacity-aware dispatch, self-review and push verification.
- Trust-gated merger and special integration-priority execution.
- Recovery/lease handling for disconnected tool invocations and full end-to-end live tests.

In this version the claim/complete API is a **tool adapter protocol**. It does not
prove that an external GPT/fixer/merge tool was installed or run. Tool names such
as git_merge are data labels only until safe runtime adapters have been implemented.

## UI principle

The Automation element opens the one-screen scenario editor and links to Bots,
machines and projects. Each scenario row is one small four-part link, with no
extra configuration hierarchy. Bot identities and their PNGs remain stable;
Chief of Staff and GPT are tools, not fictional team members.
