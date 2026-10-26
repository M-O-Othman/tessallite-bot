# Action plan: keep every valid review; the Chief of Staff answers fixer questions; priority to branches already in the loop

Owner, 2026-10-26: "the goal is not converging, it is finding issues and fixing them for a better
product even if this delays the conversion". Full deep reviews stay; delta reviews and an
integration trust baseline are not wanted.

## 1. Never throw a valid review away

- `loop_adapters.read_verdict`: the `REVIEW_SEVERITIES` and `REVIEW_SHA` lines count wherever they
  stand in the report (ChatGPT's answer sometimes joins them to the last finding), still exactly
  once each and still for the reviewed commit.
- chatgpt-cli: the answer rebuilt as Markdown keeps line breaks inside a paragraph (`<br>`), so the
  two lines arrive on their own lines.

## 2. The Chief of Staff answers a fixer's question

- Worker: a writing job that ends without pushing its branch saves its work as `wip.patch`
  (as a failed job already does), so a local commit is never lost.
- `loop_adapters.collect_fix`: a fixer that finished (DONE) without pushing hands back its final
  message as the question, with its saved work.
- `loop_driver`: such a step goes to the Chief of Staff (`loop_adapters.answer_fixer`, run in the
  project's checkout so it can read the constitution and architecture, read-only). It answers in
  JSON: `answer`, `confidence` (high/low), `change` (none/product/architecture/process),
  `options` for the owner.
  - High confidence and no change: the step goes back to the queue with the answer and the saved
    work; this is not a failed attempt (own limit `max_fixer_questions`).
  - Otherwise: a decision card asks the owner (the Chief's options as buttons); the run waits
    (PAUSED). The owner's choice queues it again with that answer (action `answer_fixer`).
- `loop_adapters.start_fix`: the next fix prompt carries the question and the answer
  (`fix_answer` in data/loop_prompts.toml).
- Content (prompts, limits) in data/loop_prompts.toml.

## 3. Priority to branches already in the loop

- A run counts its cycles (a fix pushed after a review). `scenario_runs.claim` takes a priority
  from the caller: the integration branch first, then more cycles first, then the oldest turn.
- The priority restarts after `priority_reset_after_cycles` (5) so no branch holds the lead for
  ever: priority = cycles mod 5.

## Tests (behaviour, targeted)

- A report whose verdict lines are joined to the last finding is read; two verdicts are refused.
- A DONE fix without a push: the Chief's high-confidence answer requeues the run with the answer
  and the work; a low-confidence answer pauses the run and posts a decision card; the owner's
  choice requeues it with that answer.
- Claim order: more cycles first; after 5 cycles back to the start.

## Docs

- docs/known_issues.md, docs/guides/user-guide.md, docs/architecture/loop-and-routines.md,
  chatgpt-cli CLAUDE.md.

## Scope Guard

| Item | Status |
|---|---|
| 1 verdict anywhere | done |
| 1 chatgpt-cli line breaks | done |
| 2 save work when not pushed | done |
| 2 question to Chief | done |
| 2 owner decision card + answer_fixer | done |
| 2 answer in next fix prompt | done |
| 3 cycles + priority + reset | done |
| Tests | done |
| Docs | done |
| Deploy linuxOX + VM 1 | done |
