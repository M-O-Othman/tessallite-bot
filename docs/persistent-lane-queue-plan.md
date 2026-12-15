# Persistent lane queue

Status: implemented, deployed (f83a376, 15 Dec 2026 00:10 UTC) and the 56 leaked lanes restarted.

## Owner instructions (verbatim, 14 Dec 2026)

1. "this is a massive leak and a show stopper , make the lanes in the initial queue persistent ,
   either gets into the loop or explicitly removed"
2. "1.restart all leaked lanes , 2.fix failed start 3.push all finished part and make it a in
   instruction that the chief of staff will push the lane tree of work if the lane fail if the tree
   contain unfinsihed work with comment on what happened 4.there is no lane questions that i can see
   on the board , what are they 5.deploy all fixes and tests"

## Finding

56 queued lane tasks were FAILED and never tried again (52 of the 312 planned lanes never entered
the loop, plus V-IW, X14, X38 and X48). See `docs/known_issues.md`, the entry of 15 Dec 2026.

## Rule as built

A queued lane leaves the queue only by entering its routine or by the owner's explicit removal.

| Outcome of a lane's start | What happens | Code |
|---|---|---|
| Pushed | Enters its routine; if it cannot enter yet, the task stays RUNNING and is tried again each pass | `change_requests._close_pushed` |
| Not pushed, unfinished work left | The Chief of Staff pushes the work (files beyond the decisions and scope files) on the start commit, with what happened and the fixer's final message in the commit message | `_keep_unfinished`, `loop_git.commit_patch` |
| Provider limit | QUEUED again; the harness waits out the limit | `_requeue_after_limit` |
| Other fault, or the lane could not start | QUEUED again after `retry_after_seconds` (1800), its track held; after `start_faults_max` (6) faults: BLOCKED with a card (Try again, Remove) | `_fault`, `_waits`, `advance` |
| Fixer stopped on purpose, or the job was stopped | BLOCKED with a card (Go on as the fixer recommends, Remove, or the owner's own words) | `_wait_for_owner`, `_lane_card` |
| Owner removes it | CANCELLED, outcome "removed"; its branch stays | `remove_lane`, Chief action `remove_lane` |
| Owner tries again | QUEUED at its place, fault count cleared | `requeue_lane`, Chief action `retry_lane` |

Changes the owner asks for outside the queue keep their earlier behaviour (FAILED and a chat
message asking how to go on); when such a change belongs to a routine, its unfinished work is now
pushed the same way.

Settings and texts: `[lane_queue]` in `automation/tessallite_bot/data/loop_prompts.toml`.

## Not changed (owner question)

A fix step inside the loop that stops without a push already carries its saved work to the next
attempt on the same commit (`loop_adapters._hand_on`). The Chief of Staff does not push that work.
Whether it should is put to the owner.

## Test record

| When (UTC) | Command (from `automation/`) | Scope | Result | Time |
|---|---|---|---|---|
| 15 Dec 00:00 | `python3 -m pytest -q -x tessallite_bot/tests/test_work_order.py` | changed queue paths | 15 passed | 4.9 s |
| 15 Dec 00:00 | `python3 -m pytest -q tessallite_bot/tests` | whole bot suite | 586 passed, 34 subtests | 25.4 s |

## Deploy and restart record

| When (UTC) | Step | Outcome |
|---|---|---|
| 15 Dec 00:02-00:10 | Deploy f83a376 on VM 1: state backup, fast-forward, `service drain --restart` | Drain waited for the M17-10 merge (merged 00:10:24); running f83a376 at 00:10:44 |
| 15 Dec 00:05 | Restart script, dry run | 56 leaked lanes: 21 owner cards, 35 queued again |
| 15 Dec 00:10:50 | Restart script, first apply | Stopped at the first card lane: the ledger refuses FAILED to BLOCKED; nothing changed except M01-07's work push |
| 15 Dec 00:12-00:17 | Restart script, corrected apply (FAILED to QUEUED to BLOCKED in one transaction; an earlier `[wip]` push is recognised) | 35 QUEUED, 21 BLOCKED with 21 cards, work pushed to 21 branches, one chat summary; no FAILED queued lane left |

The question texts are kept on VM 1 in `/root/leaked_lane_questions.json`.
