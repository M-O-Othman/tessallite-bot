# Workday loop — questions (ANSWERED 2026-10-25)

Owner answers, verbatim in substance:
- Q1: B (the AI decides each step; software only enforces the rules).
- Q2: the severity format is already defined in GPT.
- Q3: fine for the sample, where Bots may override each other's work; a real project needs isolated work.
- Q4: defined in the flow; the Chief of Staff (planner) creates the integration branch.
- Q5: starts with a user request and continues until every branch is converged, merged, reviewed and its findings fixed.
- Clarification: the workday flow is one configured scenario; scenarios are configured, so the engine stays generic.

## Q1. How does the Chief of Staff decide?

- A. Software applies the severity rule (any HIGH/CRITICAL = fix; else merge). The AI
  (pi with DeepSeek) is used only to propose a waiver of MEDIUM/LOW on the integration
  branch, with a written reason that is recorded. Recommended: decisions are repeatable
  and cannot be talked out of a HIGH finding.
- B. The AI reads the report and returns a structured verdict for every step; software
  only checks that the verdict never approves a HIGH/CRITICAL.

## Q2. GPT report format

- A. The review prompt requires a fixed table (id, severity, file, title) that software
  parses; a report that does not parse blocks the branch. Recommended.
- B. Free text, with the Chief of Staff AI extracting the severities.

## Q3. Fixer capacity on the sample project

All three Bots use machine `sample`, and one job runs per checkout at a time, so fixes run
one after another there. Options:
- A. Keep it: fixers rotate but run one at a time on the sample. Recommended for the sample.
- B. Give each fixer its own worktree so they run in parallel (changes the one-job-per-checkout rule).
- C. Add a sample checkout on cleo so fixes spread across two machines.

## Q4. Integration branch on the sample project

`enhancement-tasks-loop-integration-work` does not exist yet in File-Commander.
- A. Software creates it from `lite-version` (the sample's base branch) on first merge. Recommended.
- B. You create it by hand before the first run.

## Q5. When does the loop run?

- A. Continuously in the web server's background scheduler, one task per free capacity slot. Recommended.
- B. Only during configured working hours.
- C. Only when started from chat.
