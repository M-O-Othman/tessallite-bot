# Batch merge — questions (ANSWERED 2026-11-24)

Owner, 24 Nov 2026: Q1 = B (a batch branch prepared while integration-work converges);
Q2 and Q3 = the whole batch waits (no lane is dropped from a batch).

## What the owner asked for

Owner, 24 Nov 2026: batch merging "was to save time by merging the lanes queued for merging
together before merging them into integration work", and "i think it was incorrectly
implemented". The earlier instruction (27 Oct): merge all ready branches together and review once.

## What the loop does today

`merge_in_batches` (`merge_batch.py`, `loop_driver._merge_allowed`) saves only the integration
review between merges. The lanes still go into `integration-work` one at a time, and each merge
is a separate Chief of Staff merge job of about 30 minutes (worktree, conflict classification,
focused tests, push):

- 23-24 Nov: 11 lanes merged at 19:28, 20:09, 20:42, 21:04, 21:32, 22:03, 22:31, 22:59, 23:31,
  00:02 and 00:30, about 5 hours in a row.
- L114, L52 and L26 were ready at 20:43, 21:16 and 21:19 and waited behind that queue. The batch
  then closed, the integration review started at 01:04, and they wait again until
  `integration-work` is trusted.
- Nothing merges while `integration-work` is untrusted (merge-flow Q5 = A, 28 Oct). On 24 Nov it
  has been under review or fix since 01:04.

## Q1. How are the ready lanes merged together?

- A. **One merge job for the whole batch.** When `integration-work` is trusted, one Chief of
  Staff merge job merges every ready lane into `integration-work` in one worktree, one after
  another, resolves their conflicts with each other, runs the focused tests once, and pushes
  once. One integration review follows. Nothing merges while `integration-work` is untrusted
  (Q5 = A stays). Ready lanes still wait during an integration fix cycle, but the 11 merges of
  23 Nov would have taken one job, not 5 hours. Least new machinery. Recommended.
- B. **A batch branch prepared while integration-work converges.** While `integration-work` is
  untrusted, the Chief merges the ready lanes into a batch branch cut from the
  `integration-work` tip (pushed, so a restart keeps it). When `integration-work` is trusted,
  the batch branch merges in one step. Its only new conflicts are with the integration fixes
  made meanwhile. One integration review follows. Saves the wait during integration fix cycles
  too, but needs: a loop-created branch per batch (deleted after the merge), refreshing the
  batch when the integration fixer pushes, and a rule for a lane whose conflict goes to the
  owner (it leaves the batch and the others go on).
- C. Keep today's behaviour.

## Q2. A lane whose merge needs the owner (a deep conflict or an owner document)

- A. That lane leaves the batch and waits for the owner. The other lanes merge without it.
  Recommended.
- B. The whole batch waits for the owner.

## Q3. A batch whose focused tests fail

- A. The Chief finds the lane that breaks them (it merges in order, so it re-tests without the
  last lanes added), drops it from the batch with the failure as its finding, and merges the
  rest. Recommended.
- B. The whole batch is abandoned and the lanes merge one at a time as today.
