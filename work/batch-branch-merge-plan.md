# Batch branch merge — plan

Authority: owner, 24 Nov 2026, `docs/decisions/questions/questions_batch-merge.md` (Q1 = B,
Q2/Q3 = the whole batch waits). Owner's words: batch merging "was to save time by merging the
lanes queued for merging together before merging them into integration work".

## Target behaviour (policy `merge_in_batches = true`)

1. A converged lane never merges straight into the integration branch. Its merge step merges
   it into the **batch branch** `<integration>-batch` (suffix in `data/loop_prompts.toml`),
   whatever the integration branch's trust. The batch branch is created from the integration
   branch's tip when it does not exist. The Chief attends the merge as today (conflicts,
   owner decisions, focused tests). The lane's run ends; its fixed records close as today.
2. **Landing**: when the integration branch is trusted at its tip, the batch branch holds at
   least one lane, no lane merge into it is running, and none waits for the owner (the whole
   batch waits), the loop queues one landing run (subject: the batch branch, step: the merge
   step). It merges the batch branch into the integration branch:
   - integration tip is an ancestor of the batch tip (nothing moved): fast-forward push, no
     Chief job;
   - otherwise the Chief attends the merge as for a lane (conflicts with the integration
     fixes made meanwhile; deep ones to the owner on the landing run).
3. After landing: the batch branch is deleted on the remote, the integration branch becomes
   untrusted, and one integration review is queued with `review_base` = the trusted commit and
   `batch_branches` = every lane of the batch (their open findings follow them).
4. While a landing run is queued or running, no lane merges into the batch branch (its tip
   must not move under the landing). The next lanes start a new batch after it lands.
5. The old batch mechanism (an open integration review that later merges join) is removed:
   `merge_batch.py`, `_close_merge_batches`, the review hold in `_acceptor`, the `may_merge`
   path in `_merge_allowed`.

## Roster

| Lane | Status | Acceptance | Verification |
|---|---|---|---|
| 1 git helpers | DONE | `open_merge(start_from=)` creates a target from a given commit; `fast_forward` pushes with lease; `delete_branch` with lease | unit test on a real git origin |
| 2 batch state | DONE | `batch_branch.py`: name, lanes, landing conditions, landed; state in conversation state, restart-safe | unit tests |
| 3 chief_merge target | DONE | lane run merges into the batch branch; landing run merges into the integration branch, fast-forward without the Chief | test_merge_batch rewritten |
| 4 loop_driver wiring | DONE | post-merge handling per target; landing enqueue; lane merges held during landing; old batch code removed | test_merge_batch, test_loop |
| 5 docs | DONE | user guide, configuration, known issues, deploy README | read-through |
| 6 deploy | DONE | drain pause, jobs 0, pull, restart, resume; first batch observed live | live events |

Lane 6 evidence: VM1 restarted on 4af8916 (02:3x, 24 Nov). 02:38: run 88 (L114) claimed the merge
step while integration-work was under fix (run 94, fix_integration); the old code held every merge
while the integration branch was untrusted. L26, L46 and L52 are queued behind it (one Chief merge
at a time). 03:29: L114 merged into the batch branch (batch state: lanes [L114], tip 2477e67;
integration-work trust unchanged); L52 started its merge into the batch. Still to observe: the
landing once integration-work is trusted, and the one review over the batch.

By 06:21 the batch held L114, L52, L26, L46 and L57 (merged 02:38-06:21 while integration-work
was under fix and then paused on an owner question). 06:23: L96's merge into the batch asked the
owner about a rules-of-engagement change that was integration-work's own commit (the batch is
not refreshed; L96 had been updated from the newer integration-work). Fixed in ecd572b
(`open_merge` measures a lane's own changes from the integration branch); the false card was
withdrawn as the coordinator and run 95 requeued; 06:51 L96 merged into the batch with no question.

Landing, 24 Nov 14:24-14:25 (code ecd572b): the owner answered integration-work's PostgreSQL
question at 14:09 (#105, coordinator coverage). 14:24:57 integration-work trusted at f97e1cd (its
open findings parked for the owner's #111). 14:25:00 run 97 (subject `integration-work-batch`)
landed the batch: merged SHA = batch tip f1efa34 (fast-forward, no Chief job, 7 s). The batch
branch is gone from the remote (`git ls-remote` lists only integration-work), batch state cleared,
lane records closed for all six lanes (L96 1, L114 2, L26 13, L46 24, L57 35, L52 38) and the
integration branch's own 23. 14:25:07 one integration review queued (run 98) with
`batch_branches` = the six lanes; integration-work untrusted until it passes. Lane 6 DONE.

d8b85ce live on VM1 from 03:29 (restart drain waited for the L114 merge). Close route check
against the live service: a running job refused (409), an unknown job 404; nothing closed.

## Test log

(command, scope, outcome, wall time per run)

- 2026-11-24 02:5x `pytest test_merge_batch.py`: rewritten batch tests, 24 passed, 14 s.
- `pytest` on the 12 files that use chief_merge, loop_git or loop_driver: 254 passed, 28 s.
- After closing lane records at landing (code change in loop_driver): `pytest test_merge_batch.py
  test_loop.py test_issue_hub.py test_config_watch.py`: 78 passed, 20 s.
- After the template change: `pytest test_setup.py`: 9 passed, 10 s.

## Interface fixes (owner, 24 Nov 2026, after this plan) — DONE in d8b85ce

Owner's words: "stale needs you items stay forever with no way to close or remove them"; "middle
panel header leak conetents"; "fleat board bottom tasks (below the avater ) leak contents with
long task names".

- Needs you: the 33 items were the first implementation jobs of L56 to L105 and L120, failed on
  the Codex usage limit on 23 Nov 04:08-04:21 and never re-run (no retry for planned jobs: known
  issue). Close and Close all record `needs_you_closed`, settled like a later finished job.
- Header: `.conversation-top` shrank in the chat pane's flex column; now `flex:none`. The question
  button floats under the header.
- Fleet board: `.fleet-doing` had `nowrap` without overflow; now ellipsis with the full text on hover.
- Tests: `pytest test_operators_operations.py test_watch.py`: 1 failed (the close event became
  the job's last event), fixed in `_event_index`; then the same two plus `test_task_board.py
  test_conversation.py`: 119 passed, 19 s. `node --check` on the three changed scripts.
- Open for the owner: re-running the 33 lanes.
