# Workday loop — open questions

Blocks: lanes W2 to W6 in `work/workday-loop-plan.md`. The scenario is configured but
nothing executes until these are answered.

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
