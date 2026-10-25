# Workday loop — plan

Status: ENGINE BUILT; live end-to-end run (W9) waits for the owner to push a task branch
to the sample project (the brief forbids the agent creating branches).
Answers: `docs/questions/questions_workday-loop.md`.  Design: `docs/enhancements/scenario-contract.md`.

Owner clarification: the workday flow is one configured scenario.  Every workday rule is
configuration (`[scenarios.workday_loop.policy]`); the engine knows only generic adapters.

## Owner request (verbatim intent, 2026-10-25)

1. Bots are team members with attitude and personality, not cards and tasks.
2. Fully support the workday scenario:
   - a. I develop plan tasks and push each task to a branch.
   - b. I ask the Chief of Staff (planner) to add the branch to the automation loop.
   - c. The branch is queued and enters the loop at its turn.
   - d. The loop starts with the GPT review tool against the branch; the report classifies findings by severity.
   - e. The Chief of Staff reads the report.
     - No HIGH or CRITICAL: merge into the loop's integration branch (for example `enhancement-tasks-loop-integration-work`).
     - The integration branch is untrusted while it has any MEDIUM or LOW finding; it is treated like any other branch in the loop, gets priority in review and fix, and nothing merges into it until it is trusted.
     - The Chief of Staff may declare MEDIUM or LOW findings insignificant and mark the integration branch trusted.
     - HIGH or CRITICAL: the branch is untrusted and enters review/fix cycles in round-robin order across available fixers and reviewers, until no HIGH or CRITICAL remains.
3. Exactly one Chief of Staff; several reviewers and fixers.
4. Fix and review of one branch need not run back to back or on the same tool or machine; the Chief of Staff decides by capacity and can move work between machines.
5. Every fixer commits and pushes after its own deep review and after addressing those findings.
6. The live network and status records update after every completed task by the Chief of Staff, review tools and fixers.
7. The Chief of Staff and review tools are tools under software control, not Bots; they run on any machine.

## Roster

| Lane | Status | Acceptance | Dependency | Verification |
|---|---|---|---|---|
| W1 Configure sample project | DONE | `workday_loop` scenario enabled for `sample` with integration branch `enhancement-tasks-loop-integration-work`; Tools `gpt_review`, `chief_of_staff`, `fixer_bot`, `integration_merge`; fixer Bots Atlas, Mira, Juno with personalities | none | live config loads; Automation page and network show them |
| W2 Loop driver | DONE | background tick claims queued scenario tasks and dispatches them to adapters; integration-branch tasks claimed first; round-robin across queued branches | Q1, Q5 | unit tests on claim order; live run on sample |
| W3 GPT review adapter | DONE | runs `GPT` against the exact pinned SHA on any machine with the gpt capability; saves the report; parses findings with stable ids and severities; malformed report blocks | Q2 | parser tests on real report fixtures; one live review |
| W4 Chief of Staff adapter | DONE | (Q1 = B) the AI picks a declared outcome from the saved report; the scenario policy replaces a decision that breaks a rule; waivers need a reason and never cover HIGH/CRITICAL | Q1 | decision tests; waiver audit event |
| W5 Fixer adapter | DONE | next free fixer Bot by round robin; job prompt carries findings and the Bot's personality; Bot self-reviews, commits, pushes; pushed SHA verified; earlier review invalidated | Q3 | live fix on sample |
| W6 Integration merge adapter | DONE | software-owned merge of the exact reviewed SHA; refuses when untrusted, on SHA drift, or on a protected branch; never force-pushes; trust resets after each merge | Q4 | merge/refusal tests; live merge on sample |
| W7 Chat enrolment | DONE | "add branch X to the loop" in chat enrols the branch through the Chief of Staff with its pinned SHA | W2 | chat test |
| W8 Team-member presentation | DONE | network cards show each Bot's personality line and current activity in first person; Chief of Staff and GPT shown as tools, not Bots | none | UI test; visual check |
| W9 Live end-to-end | BLOCKED (owner pushes a task branch) | one branch with a seeded HIGH finding converges and merges; integration review runs with priority | W2-W7 | live run, events recorded |

## Evidence

- `tests/test_loop.py` (13 tests): policy override rules, severity counting, policy validation,
  adapter outcome declaration, chat enrolment, live feed fields, driver flow (converge, merge,
  integration review until trusted, round robin across Bots), merge gate while untrusted,
  no rapid retry, software merge into a new integration branch, drift and protected refusals,
  review diff.  Full suite: 199 passed.

## Scope Check

At risk of deferral: W9 only, blocked on the owner pushing a task branch.  Real-project
isolation (Q3: each fixer in its own worktree) applies when a real project is configured;
worktrees per Bot already exist when the machine enables create_worktree.
