# Tessallite Bot UI Redesign — Implementation Brief

Implement the accompanying UI specification in one focused development pass, following YAGNI and preserving existing application behaviour.

**Product goals**

- Make the chat and natural-language workplan experience the main control surface.
- Add a global Project selector using existing configured repositories.
- Introduce named Operators with avatars, machines, supported harnesses and preferred harnesses.
- Add a persistent Live Operations panel alongside the main chat.
- Display a compact animated topology of observed work, with moving light dots, subtle node highlighting and accurate status indications.
- Display Operator, task and branch counters for completed fix jobs, reviews, tests, active work and errors.
- Provide a guided configuration wizard automatically on first run and on demand.

**Implementation principles**

Reuse the existing FastAPI backend, plain JavaScript/CSS frontend, TOML configuration, SQLite coordinator, SSH workers, and Git integration. Do not introduce React, a new workflow engine, broker, or separate orchestration service.

Keep the existing Tessallite green, mint, gold and charcoal design language. Use abstract symbolic avatars rather than robot or toy characters. Support light/dark mode, keyboard accessibility, responsive layouts and reduced-motion preferences.

Project selection is per-browser context, never mutable global coordinator state. Operators are identity and assignment profiles over existing machines and harnesses, not new execution engines.

The Operations panel must show real persisted events and evidence. Do not invent execution phases or count an AI claim as a successful test, fix or review.

The first-run wizard must work before the normal coordinator configuration exists. Its setup-only mode must be secure and must not dispatch workloads. On-demand edits must preserve existing configuration, plans, logs and running jobs.

**Preserve runtime authority**

All development, review, merging, Git operations and CI execution continue to follow user-supplied runtime workplans and existing permissions. No new hardcoded review, fix or merge workflow.

Implement the specification without unrelated refactors, ceremonial acceptance procedures, or unnecessary infrastructure.