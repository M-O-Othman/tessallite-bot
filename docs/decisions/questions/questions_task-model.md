# Tasks as the unit the Bots are assigned (owner, 28 Oct 2026)

Status: open, for the owner.

The owner: "the bots are supposed to be assigned tasks; tasks can be a branch (from branching
point to tip), a change request (add a button) or whatever. I do not like the concept of a
commit: parallel lanes work and things can break."

## Where the bot is now

- A routine run follows one branch. Its steps (review, Chief of Staff decision, fix, merge) are
  recorded as work tasks in the task ledger (`task_ledger`, the Live work panel), but the steps
  themselves key on commits: a review reads one commit, a merge merges the reviewed commit, a
  fix pushes a new commit that needs a new review.
- Since 5cba24b a Chief of Staff decision no longer keys on a commit: it stands on the branch's
  latest review task until a fix task pushes to the branch.
- A change request ("add a button") is not a routine run: it is a plan in the conversation
  (`run_plan`), with no review, fix or merge steps around it.

## Q1. What is a task?

- A. One record type for everything a Bot is given: kind (branch, change request, other), its
  scope (for a branch: branching point to tip; for a change request: the owner's words and the
  branch it lands on), its state, and the tasks it gave rise to (reviews, fixes, merges).
  Routines become the way a task of a kind moves (a branch task: review, decide, fix, merge).
  Recommended.
- B. Keep routine runs for branches and plans for change requests; only make both visible as
  tasks in the panel and the history.

## Q2. Where commits remain

Under either option, git still needs exact commits at two points: what a review read, and what
a merge brings in (merging "the branch" while another lane pushes would bring in unreviewed
work). Proposed: these stay internal evidence on the task, never something the owner or the
Chief of Staff reasons about; when the branch moves, the task says "changed since its review"
and goes back to review for only the new part.

- A. As proposed. Recommended.
- B. Other (owner to say).

## Q3. Parallel lanes on one task

- A. One Bot works a task at a time; a second lane on the same branch is a separate task on its
  own branch, merged into the first by the Chief of Staff. Recommended.
- B. Several Bots may work one branch task at once; the task records each Bot's part.
