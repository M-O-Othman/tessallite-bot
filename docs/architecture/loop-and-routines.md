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
                                       (the Chief of Staff attends;  │   └──change_requested──► fix_branch
                                        a deep conflict waits for    │      (the owner's change only)
                                        the owner's decision)        │
                       integration branch untrusted, enrolled ◄──────┘
integration_review ──review──► chief_assesses_integration ──trusted (converged)──► $done
                                     └──needs_fix / converging──► fix_integration ──pushed──► integration_review
```

| Rule | Where |
|---|---|
| A branch is enrolled at its exact remote commit | `loop_enrol.enrol` |
| The integration branch is claimed before every other branch | `scenario_runs.claim` |
| A review report counts only with one `REVIEW_SEVERITIES` line and a `REVIEW_SHA` naming the reviewed commit | `loop_adapters.read_verdict` |
| The Chief of Staff picks a declared outcome; the routine's policy replaces a choice that breaks it (CRITICAL/HIGH always need fixing; waivers only where the policy lists them, with a reason) | `loop_adapters.decide`, `loop_adapters.guard` |
| A decision reads a case file built from the loop's own records (reviews and recurring findings, earlier decisions and notes, questions and answers, the owner's answers and latest messages) | `chief_case`, `loop_history.branch_history` |
| A decision may carry a note to the fixer, set aside MEDIUM/LOW findings (into the run's `out_of_scope`, which the next review is told about), or ask the owner / stop the lane through the step's pausing outcome with the Chief's card; the owner's choice requeues the same decision, may waive named findings for that report or end the run; one owner question per report; only the owner waives CRITICAL/HIGH | `chief_outcomes`, `loop_questions.ask_decision` / `decision_answer`, `chief_actions.carry_out` (`answer_decision`) |
| A complete review (totals stated, reviewed commit named) with no blocking finding approves the step by the routine's rules without the Chief of Staff: a lane merges with its MEDIUM and LOW findings, which stay registered and are carried by the integration branch's next fix rounds; the fixer still addresses every finding of a review it is given | `loop_adapters._approved_without_blocking`, `read_verdict`, `policy_outcome` |
| A merge stage pushes the batch branch after each merged lane (leased on the tip last pushed); a provider limit keeps the lanes already pushed; one stage gate runs at the end, and a failed gate keeps the lanes and registers one HIGH record on the integration branch | `chief_merge.attend_stage`, `_register_gate_failure`, `loop_git.push_stage` |
| Before a merged lane is pushed, the whole suite of each service it changes runs on the merged commit (lane-tests `SUITE` requests, `BASE` the tip it merged into); a failure the tip has too does not count. A failing lane is not merged and goes to `fix_branch` (`change_requested`) with the failure as its report; a run that cannot happen leaves the lane unmerged | `chief_merge._merge_suites`, `loop_adapters.merge_suites`, `loop_adapters.tests_failure`, `merge_suite_paths` |
| The integration branch's jobs (its tests, and its review, known by the run's `loop_plan`) take a free machine before any lane's job; lane plans follow oldest first | `Coordinator._dispatch_order` |
| A registered review finding carries the whole detail the review wrote under it (locations, reproduction, evidence, cause, fixing procedure, proof), up to the next finding or section heading, capped by `detail_max_chars` | `issue_hub.parse`, `SECTION_END` |
| Backstop: a CRITICAL/HIGH finding in `backstop_reviews` reviews in a row and a fix decision with no new note become an owner card | `chief_outcomes.backstop` |
| The integration branch's goal is the goals of the lanes in its open batch | `loop_adapters._goal` |
| The loop flowchart marks each step that can bring the owner in and lists the reasons and limits (`[flowchart]`) | `chief_outcomes.owner_routes` / `limits`, `GET /api/scenarios`, `web/static/loop-flow.js` |
| Fixers are chosen round robin among free Bots whose machine has a checkout of the project | `loop_driver._free_bot` |
| A branch is reviewed from its later fork point (main or the integration branch); the integration branch from the point before the merge or its last trusted commit | `loop_git.review_base` |
| Only `- [SEVERITY] F<n>:` lines count as findings | `loop_adapters.severity_counts` |
| A fix counts only when it fast-forwards the reviewed commit and the tip is the commit the fixer finished on | `loop_adapters.collect_fix` |
| Only the converged commit is merged, never with force, and the Chief of Staff attends every merge in a merge worktree: a straightforward conflict it resolves, stages and tests; it may add or change another file the merge needs when it names it with why; software refuses a resolution that leaves an unmerged file or a marker, changes an unnamed file outside the conflicts, leaves changes unstaged or fails its tests, and gives the problem back to the Chief for up to `merge_repair_rounds` repairs before the owner sees one card naming it; a deep conflict pauses the run behind one owner card per file (keep a side, or send the branch back for a change) | `chief_merge.attend`, `loop_git.open_merge` / `commit_and_push`, `merge_owner` |
| Before the merge step is recorded, the integration branch is untrusted and its review queued; nothing merges into it until it is trusted at its current tip | `loop_driver._after_outcome` |
| A converged branch is never reviewed again: a branch that moved after its review is reviewed for the new commits only; an owner's change is reviewed alone, without the converged report | `loop_driver._run_threaded`, `loop_adapters.collect_fix` |
| The integration branch is trusted only once converged: no finding in its review and every carried tracker record (the merged branches' open MEDIUM and LOW, its own open ones) closed; until then `converging` sends it to its fixer, who gets the carried records, with no cap on the rounds | `loop_driver._converging`, `issue_hub.carried` |
| A run held by a provider limit goes as soon as a harness no limit holds can take it; the owner can release held runs (`retry_held`) | `loop_driver._hold_bypassed`, `scenario_runs.clear_holds` |
| A job that never reached its machine uses none of the branch's retries; a machine that fails `machine_fault_limit` deliveries in a row is set aside for `machine_set_aside_seconds` | `loop_driver._machine_failed`, `loop_driver._free_bot` |
| A routine step whose adapter needs an action its executor's roles do not hold is refused at load | `roles.check_steps`, `data/roles.toml` `[step_actions]` |
| Trust is tied to the integration tip: a push outside the loop makes it untrusted and queues a review of what arrived, unless the routine's policy sets `review_outside_pushes = false`, when the new tip is trusted (whoever pushed it reviews their own work) and merges and the batch landing go on; lane merges and the batch landing apply the same rule; with no trusted starting point the owner is asked once (trust the current commit, or review it first) | `loop_driver._trusted_at_tip`, `loop_driver._merge_allowed`, `loop_driver._land_batches`, `scenario_defs.ScenarioPolicy` |
| A step that fails for a passing reason is retried after the pause, up to `max_attempts`; a branch that moved after its review goes back to review; adding a paused branch again resumes it, adding the integration branch starts at its review | `loop_driver._retry_or_fail`, `scenario_runs.restart`, `loop_enrol.enrol` |
| A fixer stopped by a provider error (matched in the last lines of the agent's output) uses `max_transient_attempts`, not `max_attempts`, waits `transient_retry_after_seconds`, and the next attempt, on any machine and harness, gets the saved `wip.patch` applied (merged three ways onto the branch when it moved on, conflicts left marked and unmerged); a seeded file the job did not change is not saved work; any other failure or a success drops the saved work | `loop_adapters.transient_error`, `loop_driver._retry_transient`, `loop_adapters._hand_on`, `wip_carry` |
| A queued lane leaves the queue only by entering its routine or by the owner's `remove_lane`: a start that ends without a push has its unfinished work (beyond the decisions and scope files) pushed by the Chief of Staff on the start commit with what happened; a provider limit queues it again; another fault queues it again after `[lane_queue] retry_after_seconds`, up to `start_faults_max`, then a card (`retry_lane`, `remove_lane`); a fixer that stopped on purpose or a stopped job leaves it BLOCKED on a card (`continue_change`, `remove_lane`); a pushed change that cannot enter its routine stays RUNNING and is tried again each pass | `change_requests.follow`, `_fault`, `_wait_for_owner`, `_keep_unfinished`, `loop_git.commit_patch`, `requeue_lane`, `remove_lane` |
| A job's processes end with the job: processes carrying its `TESSALLITE_BOT_JOB` marker are stopped, and containers it started that mount its own folder are removed, also on Stop | `job_sweep`, `worker._end_job_processes` |
| The constitution, governing rules, recorded decisions, answered questions and plans for unbuilt work are the owner's: a review judges a plan as a plan, a fixer never changes them and asks instead, and the Chief always sends such a question to the owner | `data/loop_prompts.toml` (`review`, `review_repository`, `fix`, `fixer_question`) |
| A branch made for a new change task starts with one commit adding its scope file (the owner's request and the Chief of Staff's instructions to the Bot), made without touching the checkout; its review prompts name the file (owner, 22 Nov 2026) | `change_requests._scope_file`, `loop_git.copy_branch(first_file=...)`, `loop_adapters.scope_path`, `[branch_scope]` in `data/loop_prompts.toml` |
| A record a fixer marked fixed, pending verification, is closed on the evidence that verifies it (owner, 22 Nov 2026): a lane's at its merge, the integration branch's when it is trusted after converging (or converging but for parked records; not on the owner's trust as it is); off the loop's thread, recorded as `hub_records_closed` | `issue_hub.close_fixed`, `issue_hub.close_fixed_later`, `loop_driver._close_fixed`, `loop_parking.park` |
| `max_fixers` counts only the lanes being made or waiting at, or in, a fix step; a lane waiting for its tests, review, assessment or the owner holds its track but no place (owner, 6 Dec 2026) | `change_requests._room` |
| A queued lane frees its track and its place under `max_fixers` once it converges (its run waits for, or is in, the merge step; owner, 21 Nov 2026, Q12); a lane a merge sends back to a fixer holds its track again | `change_requests.advance` / `_holds_track`, `scenario_runs.converged_subjects` |
| An owner question on the integration branch parks its findings (owner, 21 Nov 2026, Q11): when its records are in the tracker and the branch has not moved, the run ends, the branch is trusted at its tip with the records carried, merges go on, and parked records count neither for convergence nor in a fixer's carried list; the owner's answer starts the fix at the parked step on the current tip (report, records, answer), or reaches the next fix of an active integration run | `loop_parking`, `loop_driver._park`, `loop_questions.owner_answer`, `loop_adapters.carried_records` / `start_fix` |
| A fixer that finishes without pushing is a question: the Chief of Staff answers from the constitution and architecture (read-only in the checkout) and the step is requeued with the answer and the saved work; an unsure answer, or one that changes product, architecture or process, pauses the run behind an owner decision card | `loop_questions`, `loop_driver._answer_question`, `chief_actions.carry_out` (`answer_fixer`) |
| Claim order: integration branch, then most fix cycles (restarting every `priority_reset_after_cycles`), then the longest wait | `scenario_runs.claim(priority=)`, `loop_driver._priority` |
| A review's `REVIEW_SEVERITIES` and `REVIEW_SHA` count wherever they stand, exactly once each | `loop_adapters.read_verdict` |
| A branch's history (steps with evidence, retries, pauses, questions and answers, each review's findings) is read from `scenario_history`, its run events and the saved reports; the board carries each branch's findings per review | `loop_history`, `GET /api/loop/history`, `narrator.loop_board` (`series`) |

## How a review reaches the code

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

From spec section 6: a timeout count per commit with hold and notification, and a test-evidence
gate before a push is accepted.
