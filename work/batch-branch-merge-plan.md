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
| 6 deploy | TODO | drain pause, jobs 0, pull, restart, resume; first batch observed live | live events |

## Test log

(command, scope, outcome, wall time per run)

- 2026-11-24 02:5x `pytest test_merge_batch.py`: rewritten batch tests, 24 passed, 14 s.
- `pytest` on the 12 files that use chief_merge, loop_git or loop_driver: 254 passed, 28 s.
- After closing lane records at landing (code change in loop_driver): `pytest test_merge_batch.py
  test_loop.py test_issue_hub.py test_config_watch.py`: 78 passed, 20 s.
- After the template change: `pytest test_setup.py`: 9 passed, 10 s.

## Next task (owner, 24 Nov 2026, after this plan)

"one gap in the interface, stale needs you items stay forever with no way to close or remove
them." Sources: the live panel's "Needs you" group (`web/static/workspace.js`,
`web/static/attention.js`, `web/static/task-board.js`). To do: find why items go stale (the
underlying run, card or question already settled) and give the owner a way to close or remove
one. Root cause first; not part of the batch merge lanes.
