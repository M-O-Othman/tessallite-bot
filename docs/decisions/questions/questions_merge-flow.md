# Merge flow — questions (ANSWERED 2026-10-28)

Owner, 28 Oct: apply the recommendations if they stand after another review of the current
state. Reviewed against the loop's history from 13:28 to 16:06 on 28 Oct (three converged
branches sent back into fix cycles by full re-reviews); every recommendation stands, so the
answers are A to every question.

## Owner's decision (28 Oct, the basis of every question below)

- A merge into the integration branch is never left to the tool alone: the Chief of Staff
  attends every merge.
- A straightforward conflict is resolved by the Chief of Staff without a review, and the merge
  is executed.
- A deep conflict (the two branches introduce contradicting work) raises a decision to the
  owner: the owner names the winner, or sends the branch back for a change the owner defines.
- The review runs on the integration branch after the merge. The integration fixer receives the
  merged branch's open findings (LOW and MEDIUM) and the integration branch's review findings
  (earlier open ones and new ones).
- The review loop ends on the integration branch when that branch has converged.
- An already converged branch is never given a full review again.

Today's flow, replaced by the above: `integration_merge` (a plain git merge by the controller)
-> on conflict `resolve_conflicts` (a fixer, on the full fix instruction) -> `branch_queued`
(a full review of the whole branch) -> merge again. On 26-27 Oct, OPTIMIZER and FIELDLIST were
converged and conflicted 3 and 2 times; the full re-review waited up to 4 h, the integration
branch moved meanwhile, and the merge conflicted again.

## Q1. Where does the Chief of Staff's merge run?

The Chief of Staff today only reads reports and returns an outcome; it has no checkout.
- A. A code-mode job on the controller machine (linuxOX), in a merge worktree of its own,
  run by `[planner] agent` with `[planner] fallback_agents`. Recommended: the controller
  already holds the repository checkout the merge uses.
- B. On a machine named in the routine (`merge_machine`), with its own harness setting.

## Q2. What counts as a straightforward conflict?

- A. The Chief of Staff classifies every conflicted hunk. Straightforward: both sides add
  independent content (index and list entries, imports, translations, docs, a generated file
  such as `MANIFEST.sha256` regenerated). The resolution keeps both sides with no change of
  meaning, and the focused tests of the conflicted files pass. Anything else is deep: the same
  logic changed two ways, modified against deleted, migration order, a failing focused test,
  or a resolution the Chief is not sure of. Software refuses a "straightforward" result whose
  tests did not pass. Recommended.
- B. The Chief of Staff decides freely, with no fixed rule.

## Q3. At what level does the owner name the winner?

- A. Per conflicted file: keep the branch's version, keep the integration branch's version,
  or send the branch for a change (the owner writes the change). Recommended.
- B. For the whole branch at once.

## Q4. When has the integration branch converged?

The fixer works on every carried finding, of every severity.
- A. A review of the integration branch reports no CRITICAL or HIGH, and every carried finding
  (the merged branches' LOW and MEDIUM, the integration branch's earlier and new findings) is
  closed in the Issue Hub. After `max_integration_cycles` rounds without that, the owner is
  asked. Recommended.
- B. No CRITICAL or HIGH in the review; the carried LOW and MEDIUM are fixed in one round and
  not checked again.

## Q5. Do further merges wait while the integration branch converges?

- A. Yes, as today: no merge while the integration branch is untrusted; ready branches wait
  and then merge in a batch. Recommended: one known-good point at a time.
- B. Merges continue; findings accumulate on the integration branch.

## Q6. A branch the owner sent back for a change: what is reviewed?

- A. Only the change: a review of the range from the converged commit to the new tip, then
  back to the Chief of Staff's merge. Recommended.
- B. No review; it goes straight to the merge, and the integration review covers it.

## Q7. Branches already in the loop

Four converged branches are in `resolve_conflicts` or its re-review now (FIELDLIST,
OPTIMIZER, DRILL-REST, group-33).
- A. At the deployment, a converged run at `resolve_conflicts` or at its re-review moves to
  the Chief of Staff's merge step; a running conflict fix is allowed to finish first.
  Recommended.
- B. They finish on the old flow.
