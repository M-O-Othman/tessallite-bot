# Tasks as the unit the Bots are assigned (owner, 28 Oct 2026)

Status: answered by the owner (28 Oct); plan in work/action-plan.md.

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

Answer (owner, 28 Oct): "the concept of task as unit of work: a task is given to an agent and
a tool with supporting information from the configuration; the loop is simply the assignment of
tasks based on the loop and the Chief of Staff's decisions." This is option A.

## Q2. Where commits remain

Under either option, git still needs exact commits at two points: what a review read, and what
a merge brings in (merging "the branch" while another lane pushes would bring in unreviewed
work). Proposed: these stay internal evidence on the task, never something the owner or the
Chief of Staff reasons about; when the branch moves, the task says "changed since its review"
and goes back to review for only the new part.

- A. As proposed. Recommended.
- B. Other (owner to say).

Answer (owner, 28 Oct): "commits, review findings, branches, repo are the task's optional
context (information); the agent decides what tool to use for the task, and so on." A task is an
instruction to an agent; the context is attached when there is any, and nothing requires it.

## Q3. Parallel lanes on one task

- A. One Bot works a task at a time; a second lane on the same branch is a separate task on its
  own branch, merged into the first by the Chief of Staff. Recommended.
- B. Several Bots may work one branch task at once; the task records each Bot's part.

Answer (owner): "one Bot per task at a time; parallelism is through the multiplicity of agents only."

## Q4. A change request ("add a button")

- A. A change request is a task of its own kind: a fixer Bot implements it on a new branch;
  that branch then becomes a branch task and follows its routine (review if the routine has
  one, the Chief of Staff's decision, merge). Recommended.
- B. As today: a plan the owner starts from the conversation, outside any routine.

Answer (owner): requests to the Chief of Staff such as stop the loop, retry, or a task assignment
are not tasks. "Add a button" becomes a task: create a new branch from the current integration
branch if one is defined, otherwise from main; apply the change; test according to the rules;
commit and push to the new branch.

## Q5. Runs in flight at the change

- A. At the deployment, each open routine run becomes its branch task, at the step it is in,
  with its history; nothing is restarted. Recommended.
- B. Runs in flight finish on the current code; only new work uses tasks.

Answer (owner): the updates are picked up by the next tasks; tasks already running are not interrupted.

## Q6. What a routine step names, now that the agent chooses its tool

- A. A step names the task (its instruction), who takes it (a role, such as reviewer or fixer,
  or a Bot) and its outcomes. The configuration lists the tools each agent may use; the agent
  chooses among them. The guards stay inside the tools, whoever calls them (a merge only onto
  the integration branch, never force-pushed, never onto a protected branch). Recommended.
- B. A step may still pin one tool; without one the agent chooses.

Answer (owner): a task can have steps; their names are not a concern. Known steps include
document requirements, apply changes, test, deploy, raise a question.
