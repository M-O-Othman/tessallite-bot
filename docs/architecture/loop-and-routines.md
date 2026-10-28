# Routines and the branch loop

## A routine is a graph

A routine (`[scenarios.<id>]`) is a set of steps. Each step names a task, a tool and the
outcomes it may return; each outcome names the next step or an end (`$done`, `$blocked`,
`$pause`). A routine is available when `enabled = true` in configuration and runs only while
the owner's switch is on (`routines.py`); switched off, running steps finish and nothing new
is claimed.

## Designing a routine

A routine is designed in the conversation or on the Automation page; both produce the same
JSON definition (`describe_scenario` form) and both save through `routine_design`:
`check` writes the candidate `[scenarios.<id>]` table into a copy of the configuration and
runs the service's own loader on it, `save` does the same through the validated, backed-up
configuration save. The Chief of Staff's `design_routine` action is checked first and shown
as a routine card (decision: Save, Change, Discard); the page's Save calls
`PUT /api/scenarios/<id>`. `GET /api/scenarios` carries a `catalogue`: the tools with the
outcomes each reports (`tool_registry.ADAPTER_OUTCOMES`). `web/static/flow.js` draws a
definition for both: rows by distance from the start (and from the integration start),
arrows back to an earlier step routed around the right side, ends shown inside the box.

## The branch review and fix loop

Typical steps (the `workday_loop` and `tessallite_loop` configurations):

```
branch_queued ──review──► chief_assesses_branch ──needs_fix──► fix_branch ──pushed──► branch_queued
                                     │
                                     └──ready_to_merge──► merge_into_integration ──merged──► $done
                                                                   │
                       integration branch untrusted, enrolled ◄────┘
integration_review ──review──► chief_assesses_integration ──trusted──► $done
                                     └──needs_fix──► fix_integration ──pushed──► integration_review
```

| Rule | Where |
|---|---|
| A branch is enrolled at its exact remote commit | `loop_enrol.enrol` |
| The integration branch is claimed before every other branch | `scenario_runs.claim` |
| A review report counts only with one `REVIEW_SEVERITIES` line and a `REVIEW_SHA` naming the reviewed commit | `loop_adapters.read_verdict` |
| The Chief of Staff picks a declared outcome; the routine's policy replaces a choice that breaks it (CRITICAL/HIGH always need fixing; waivers only where the policy lists them, with a reason) | `loop_adapters.decide`, `loop_adapters.guard` |
| Fixers are chosen round robin among free Bots whose machine has a checkout of the project | `loop_driver._free_bot` |
| A branch is reviewed from its later fork point (main or the integration branch); the integration branch from the point before the merge or its last trusted commit | `loop_git.review_base` |
| Only `- [SEVERITY] F<n>:` lines count as findings | `loop_adapters.severity_counts` |
| A fix counts only when it fast-forwards the reviewed commit and the tip is the commit the fixer finished on | `loop_adapters.collect_fix` |
| Only the reviewed commit is merged, never with force; before the merge step is recorded, the integration branch is untrusted and its review queued; nothing merges into it until it is trusted at its current tip | `loop_git.merge_into`, `loop_driver` |
| Trust is tied to the integration tip: a push outside the loop makes it untrusted and queues a review of what arrived; with no trusted starting point the owner is asked once (trust the current commit, or review it first) | `loop_driver._merge_allowed` |
| Integration drift retries admission on the next scheduler pass without the merge cooldown. Deleting a previously recorded integration branch blocks merges and asks the owner to restore and enrol it for review; only a target with no recorded starting point may be created automatically | `loop_driver._merge_allowed`, `loop_driver._run_threaded` |
| A step that fails for a passing reason is retried after the pause, up to `max_attempts`; a branch that moved after its review goes back to review; adding a paused branch again resumes it, adding the integration branch starts at its review | `loop_driver._retry_or_fail`, `scenario_runs.restart`, `loop_enrol.enrol` |
| A fixer stopped by a provider error (matched in the last lines of the agent's output) uses `max_transient_attempts`, not `max_attempts`, waits `transient_retry_after_seconds`, and the next attempt gets the saved `wip.patch` applied on the same start commit; any other failure or a success drops the saved work | `loop_adapters.transient_error`, `loop_driver._retry_transient`, `loop_adapters._hand_on`, `wip_carry` |
| A job's processes end with the job: processes carrying its `TESSALLITE_BOT_JOB` marker are stopped, and containers it started that mount its own folder are removed, also on Stop | `job_sweep`, `worker._end_job_processes` |
| A fixer that finishes without pushing is a question: the Chief of Staff answers from the constitution and architecture (read-only in the checkout) and the step is requeued with the answer and the saved work; an unsure answer, or one that changes product, architecture or process, pauses the run behind an owner decision card | `loop_questions`, `loop_driver._answer_question`, `chief_actions.carry_out` (`answer_fixer`) |
| Claim order: integration branch, then most fix cycles (restarting every `priority_reset_after_cycles`), then the longest wait | `scenario_runs.claim(priority=)`, `loop_driver._priority` |
| A review's `REVIEW_SEVERITIES` and `REVIEW_SHA` count wherever they stand, exactly once each | `loop_adapters.read_verdict` |
| A branch's history (steps with evidence, retries, pauses, questions and answers, each review's findings) is read from `scenario_history`, its run events and the saved reports; the board carries each branch's findings per review | `loop_history`, `GET /api/loop/history`, `narrator.loop_board` (`series`) |

## How a review reaches the code

Integration pushes verify that the merged commit descends from the expected target and
use an explicit SHA lease for the remote update. The lease is a compare-and-swap guard;
the ancestry check forbids rewriting history. Deletion, rewind or creation of the target
during the merge rejects the push. A missing previously recorded target changes trust
and notifies the owner once per deletion, across repeated merge candidates and ticks.

Each project chooses with `review_by` in `[repositories.<id>]`; without it the global
`review_by` in `data/loop_prompts.toml` applies (`loop_adapters.start_review`).

| `review_by` | The review prompt |
|---|---|
| `repository` | names the hosted GitHub repository (`review_repository`, else `remote_url`), the branch, the exact commit and the fork point; the reviewer opens the code there, with no size limit |
| `diff` | carries the change itself, up to `max_diff_chars`; a larger change blocks the step. Use it for a private remote the reviewer cannot open, such as the Forgejo sample |

## Policy per routine

`[scenarios.<id>.policy]` holds the severities that block, the outcomes that approve or
waive, and the fallback. Whether minor findings may be waived is a choice of each routine:
the Tessallite routine lists no waiver outcome, so every finding on `integration-work` must be
fixed.

## Not built yet

From spec section 6: a timeout count per commit with hold and notification, a resolution task for merge conflicts, carrying a merged
branch's remaining findings to the integration branch, and a test-evidence gate before a
push is accepted.
