# Agent Rules

## Task Completion
Before declaring any task done, run a validation pass:
- All assigned tasks are complete
- No unwired or unreachable code
- No unused files or dead imports
- No incomplete stubs or TODOs left behind
- Import paths are consistent across the codebase
- Field names are aligned between producer and consumer

## Configuration and Secrets
- Never hard-code parameters, prompts, config values, or static data in source code
- Use .env for secrets and environment-specific values
- Use config.json, .md, .txt, .json, or .csv for non-secret config and content
- Never write credentials into any file not listed in .gitignore

## Root Cause Discipline
- Never patch over a symptom
- Trace every bug to its root cause and fix it there
- Apply the fix to every affected component, not only the file where the symptom appeared

## Architectural Decisions
- Stop before making any critical architectural decision
- Write the question and options to /docs/<Subject>-open-questions.md
- Ask the user to review before proceeding

## Anti-Descoping Protocol
- Before implementation of each task, re-read the task list in the plan and confirm all items are addressed
- If a task cannot be completed as written, do NOT silently skip it. Instead:
  - Log it to docs/questions/ with the reason
  - Flag it to the user before proceeding
- At the end of each task, run through any Scope Guard table and verify nothing was dropped
- Session handouts must include a "Scope Check" section listing any items at risk of deferral
- Context loss mitigation: at session start, always read the active plan file and the latest work/sessions/*.md before coding. The plan is the source of truth, not memory
- Never defer, descope, or mark a planned item as "Future" without explicit user approval

## Test Discipline
- Never dismiss a failing test
- Required checks for the assigned task must pass before it is declared done
- Write tests against behavior, not implementation details

## Coding Principles
- Target 200-400 lines per file
- One responsibility per module
- Keep public interfaces small
- Fail clearly and early
- Document decisions, not obvious code

## Thinking Loops
- If stuck in a reasoning loop, stop immediately
- Notify the user, then continue with care

## User Requests
- Never ask the user for something that can be done via a tool or MCP
- Never give vague instructions like "Test now" or "Redeploy and check"
- When user action is required, state exactly what is needed, why, and provide full detail to complete it

## Output Quality
- No emojis, unprofessional icons, or decorative elements in any output, UI, report, or document
- No funky colors or childish design
- No buzzwords, jargon, or filler language
- All output is corporate-grade quality

## Session Handouts
Write a handout to `/work/sessions/YYYY-MM-DD-HHmmss.md` before any long task OR when user types "handout".
Structure: Project · Session Goal · What Was Done · What Was Tried and Failed · Current State · Blockers · Next Steps · Key Files.
On session start OR when user types "handout pickup": read latest file in /work/sessions/ by filename sort, respond "Picked up handout from session YYYY-MM-DD HHmmss." If none, stay silent.

## Project workflows
Follow the active project's instructions for planning, documentation, issue tracking,
testing, review, and commits. This global file does not authorize additional work
or a commit.

<!-- owner-documents-rule 2026-10-29 -->
## Owner documents

These documents belong to the project owner (owner rule, 29 Oct 2026). Never create, change or
delete them unless the owner explicitly asks for that change in the current task:

- the project's constitution and other governing rules (for example
  `docs/architecture/architecture_tessallite-constitution.md`,
  `docs/architecture/rules-of-engagement.md`, `CLAUDE.md`, `AGENTS.md`);
- recorded owner decisions and answered questions (`docs/decisions/`, answered
  `docs/questions/` files);
- plans and specifications for work not yet built (for example the specs in
  `work/issue-tackling-plans/`).

When a finding or a task can only be resolved by changing one of these documents, do not change
it, and do not commit or push a change to it. Stop and ask the owner: state the finding, the
change it would need, and the options.

When you review a plan or a specification, review it as a plan: is it consistent with the
constitution, the recorded decisions and the code it will change? Code that does not yet do
what a plan describes is not a finding.
