# Change queue plan

Status: in progress, 2026-11-20.

## Owner instruction (verbatim, 2026-11-20)

"is there a way to add the entire lane list to elkabeer as task list to the Elkabeer to that we do
not need to add it lane by lane , also it is better to cap the number of worker so that the VM1 do
not choke of resources , and make the test machine suitable larger"

Answers to the follow-up questions: "Build a lane queue (Recommended)"; "Stay on VM1 for now".

## Problem

A change (`request_change`, `change_requests.start`) is one card and one Start press. Starting
many at once does not work: each branch is copied from the integration branch at Start, so a
change that waits gets an old base; a change started while every fixer is busy goes to the
first fixer by name, not the next free one; and nothing keeps lanes that share a service apart.

## Design

- **Queue entries are change tasks.** `change_requests.queue` records each change as a task in
  the work-task ledger, state QUEUED, with `context.queue = {track, order, routine}`. The Tasks
  list shows them; no new table. A branch that already has a change task (started by hand) gets
  the queue facts added, so its track counts.
- **The loop starts them.** `change_requests.advance` runs on every loop pass after `follow`.
  While the routine is switched on, it starts the head of each track whose earlier lane is
  finished, in queue order, while lanes in flight < the routine's `max_fixers` (every fixer
  Bot when unset) and a fixer Bot is free. It calls `start` with the queued task, so the branch
  is copied from the integration branch at that moment and the change goes to the free fixer.
- **Track rule.** A lane holds its track from Start until its routine run is DONE (merged).
  A lane that failed, is blocked, or whose run is blocked keeps holding its track: later lanes
  of that track wait for the owner. A start that fails marks that task BLOCKED with the reason.
- **Cap.** Lanes in flight = branches with an open run in the routine (except the
  integration branch) + change tasks still being made. Switching the routine off stops new starts.
- **Owner entry.** Chief action `queue_changes` (routine, items: branch, change, track) becomes a
  decision card listing the lanes; its Start button records the queue.

## Tasks

| Task | Status | Verification |
|---|---|---|
| `queue`, `advance`, `start(task_id=...)` in `change_requests.py` | DONE | unit tests |
| `advance` called by `LoopDriver.tick` | DONE | unit test |
| `queue_changes` card and `start_queue` decision in `web/chief_actions.py`; action text in `data/chief_prompts.toml`; `web/chief_front.py` action list | DONE | unit test |
| Tests in `tests/test_work_order.py` (extend `TestChangeRequest`) | DONE | pytest |
| User guide, README, known issues | DONE | review |
| Deploy to VM 1 (pull, restart the service when no review is mid-answer) | TODO | live check |

## Test record

(command, scope, result, wall-clock time)

- `python3 -m pytest -q tessallite_bot/tests/test_work_order.py` (from `automation/`): 7 passed, 4.8 s.
- Suites that import the changed modules or `USAGE_LIMIT` (test_chief_merge, test_merge_batch,
  test_config_watch, test_harness_limits, test_watch, test_service_state, test_loop_resilience,
  test_job_carry, test_loop_questions, test_loop, test_work_order, test_conversation): first run
  227 passed, 1 failed (`test_a_held_run_is_offered_again_soon_not_at_the_end_of_the_limit`);
  the same failure on unchanged main 77ac370 (fixed date 2 Nov 2026 in `USAGE_LIMIT` now past).
  After the fixture fix: 228 passed, 2 subtests passed, 14.1 s.
