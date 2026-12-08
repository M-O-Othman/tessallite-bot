# Staged merge plan

Status: S1-S4 done (6 Dec 2026); S5 after deploy.

## Owner instruction (verbatim, 6 Dec 2026)

"one additional optimisation , cheif of staff should merge all merge candidates together before
applying merge , this will make less cycles of review and fix , noting that this can be done in
multiple stages (merge candidates with a merged candiates) ; the rule is when the chief of staf
start a merge , it look at all avaiable candidates at that point of time , merge them together ,
then merge the resulting branch into integration work"

## Design

1. When the loop driver claims a lane's merge into the batch branch, it also claims every other
   lane run waiting at a merge step at that moment (not the batch's landing run, not runs waiting
   for the owner). These runs form one stage.
2. `chief_merge.attend_stage` opens one merge worktree at the batch branch tip (created from the
   integration branch when absent) and merges the stage's lanes one after another in it:
   - each lane: `git merge --no-commit` of its reviewed commit; the Chief resolves its conflicts
     as today (focused tests of the resolved files), with the instruction not to run the full gate;
     the merge is committed locally;
   - a lane that needs the owner (owner documents, a deep conflict, an unsettled flag) is reset out
     of the worktree and waits for the owner; a lane whose branch moved restarts alone; the others
     continue.
3. After the last lane, one Chief call runs the project's full gate on the combined result (when the
   stage's changes call for it) and repairs what it finds.  Since 8 Dec 2026 (owner) each lane is
   pushed to the batch branch as soon as it is merged, leased on the tip last pushed: the stage's
   progress is visible, and a provider limit no longer discards merged lanes.  A failed stage gate
   keeps the lanes and registers one HIGH record on the integration branch, which its next fix
   round carries.
4. Every merged lane's run is finished as merged (records close under the 6 Dec closing rule; the
   batch records the lane). The batch lands in the integration branch as today, with one
   integration review for the whole batch. The next stage merges the next candidates onto the batch.

## Roster

| Lane | Status | Acceptance | Verification |
|---|---|---|---|
| S1 loop_git: chain a further merge in an open worktree; local commit; one push | DONE | merges chained, parents checked, push leased on the stage start | unit tests in test_chief_merge |
| S2 chief_merge: attend_stage with per-lane outcomes and one gate call | DONE | owner cards and moved branches drop one lane only | tests with fake Chief |
| S3 loop_driver: claim the stage's runs together and finish each | DONE | all waiting lanes merge in one run of the merge step | test_merge_batch |
| S4 prompts: stage wording (no gate per lane; stage gate) | DONE | settings in data/loop_prompts.toml | review |
| S5 deploy and watch the first stage | TODO | first stage merges several lanes in one push | live events |

## Test record

- `python3 -m pytest -q tessallite_bot/tests` (automation/): 550 passed, 34 subtests, 25.7 s (6 Dec 2026).
