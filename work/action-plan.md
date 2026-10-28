# Action plan: tasks as the unit of work (owner, 28 Oct 2026)

Status: implemented 28 Oct (d7084bd to this commit); owner said "proceed".

Owner's model: a task is an instruction given to an agent, with supporting information from
the configuration. Commits, review findings, branches and the repository are optional context.
The agent decides which tools to use. The loop only assigns tasks, by the routine and the Chief
of Staff's decisions. One Bot per task at a time; parallelism comes only from having several
agents. The owner's commands to the Chief of Staff (stop the loop, retry, assign) are not tasks.

## Phase 1: the task record is the work order
- work_tasks (task_ledger) carries the instruction, the assignee (a Bot or agent), optional
  context (repository, branch, its branching point, commits, review findings, the task it came
  from), its steps, state, outcome and evidence. No new table; the ledger becomes the executor's
  input instead of a record kept beside it.
- A task's steps are free text the agent reports as it works (for example document
  requirements, apply changes, test, deploy, raise a question); their names are not checked.

## Phase 2: one way to give a task to an agent
- The executor builds the agent's instructions from the task and its context plus what the
  configuration gives that agent (agent rules, governing files, test rules, the tools it may
  use), sends it through the existing plan and job transport, and records the agent's outcome,
  steps and evidence on the task.
- Reviews, fixes, Chief of Staff decisions and merges become tasks given this way; the
  safety checks stay inside the code that pushes or merges (integration target, no force push,
  protected branches, a branch moved by another lane since the task saw it).
- A step "raise a question" becomes a question card for the owner; the answer goes back to the
  same task.

## Phase 3: the loop assigns tasks
- A routine says, for each outcome, which task comes next and for whom (a role or a Bot); a
  Chief of Staff decision chooses among them. A routine run is the chain of tasks for one piece
  of work; the panel and histories read it from the tasks.
- One Bot per task at a time: a Bot is assigned only when it has no running task.

## Phase 4: change requests become tasks
- The owner's request for a change ("add a button") becomes a task for a fixer Bot: create a
  new branch from the current integration branch if one is defined, otherwise from main; apply
  the change; test according to the rules; commit and push to the new branch. When it is
  pushed, the branch enters the project's routine as its next task.
- Commands (stop, pause, retry, assign, switch a routine) stay Chief of Staff actions, not tasks.

## Phase 5: changes reach the next tasks
- A saved change to routines or settings applies to tasks assigned after it; a running task
  keeps what it started with and is not interrupted.
- Right panel, branch history, Chief narration; README, user guide, known issues; tests that
  can regress only.

## Scope Guard
| Item | Status |
|---|---|
| Questions answered | done |
| Plan reviewed by the owner | done ("proceed") |
| Chief of Staff changes settings (owner's addition) | done (d7084bd) |
| Phase 1 work order, Phase 2 steps, fixes without review | done (e20a01c) |
| Phase 3 one Bot one task | done (bfffa3c) |
| Phase 4 change requests | done (8a3d710) |
| Phase 5 history shows steps; docs | done |
| Deploy linuxOX, VM 1 | open |

# Action plan: take bot-integration into main; lean test suite (owner, 2026-10-28 19:00)

Owner: "apply all your advices"; "no ceremonial and theatrics tests"; "no tests against issues
that can not regress if the code is applied"; the suite must be fast.

## 1. VM 1 loop
- `branch_queued` back to the review tool (done; backup config.toml.bak-20261028-branch-queued).
- Drain VM 1 to pause after the running fix round (requested).

## 2. bot-integration code into main
- Merge origin/bot-integration into a working branch off main; resolve against the attended merge:
  `merge_into`'s trust gate (`expected_target`, compare-and-swap push) moves into
  `loop_git.commit_and_push` / `chief_merge`; dispatch, launch, Stop and recovery code kept.
- Drop docs/verification/*.md, work/reviews/* from the branch, and test fixtures that only
  freeze old source text.
- Keep tests that prove real behaviour; drop ceremonial ones, duplicates and tests for defects
  the code can no longer produce.

## 3. Lean suite (whole suite)
- Apply the classification (delete / merge / trim); remove helpers left unused.
- Find and remove real waits that make tests slow (grace periods, lock waits, docker).
- Full suite green, measured time recorded.

## 4. Settings: linuxOX and VM 1 aligned (owner, 28 Oct: "see if they diverged")
- Both: migration 2026-10-28 (attended merge, converging on every integration decision without
  a waiver, harness flags); workday_loop keeps its waiver (sample, owner's design).
- VM 1: tessallite_loop switched off (linuxOX owns it; both pointed at integration-work of the
  same repository with separate trust records).
- linuxOX: [planner] fallback_agents = ["claude"] (VM 1 and the shipped defaults have it; the
  Chief had no fallback harness).
- Kept as they are, by design: fleets, review agents (gpt_linuxox / gpt), VM 1 codex sandbox
  (containers), workday_loop integration branch names, VM 1 worker protected_branches.
- Left for the owner: linuxOX [planner] follow_up_requires_dependency = false (shipped: true).

## 4. Deploy
- Push main; linuxOX: migration, Q7 run moves, restart, resume.
- VM 1: setup.sh to the new main, migration inside Elkabeer, resume.

## Scope Guard
| Item | Status |
|---|---|
| VM 1 first step | done |
| VM 1 drain | done (paused) |
| bot-integration merged, resolved | open: docs/decisions/questions/questions_bot-integration.md |
| verification docs dropped | done on port/bot-integration |
| ceremonial tests removed | done (main 3e8b0cd) |
| suite fast | done (397 tests, about 20 s on an idle machine) |
| linuxOX deploy | done: migration, Chief fallback, runs 6 and 23 to the Chief's merge, restart requested |
| VM 1 deploy | done: code 3db8e27, migration, tessallite_loop off; paused until Q1 is answered |

# Action plan: merge flow attended by the Chief of Staff (owner, 2026-10-28)

Status: answered (A to Q1-Q7, docs/decisions/questions/questions_merge-flow.md); phases 1-5
implemented and tested; phase 6 deployment below.

## Phase 1: the Chief of Staff attends every merge
- New step tool `chief_merge` (adapter `chief_merge`) replaces `integration_merge` in the
  routines: the Chief of Staff merges the exact converged SHA into the integration branch in a
  merge worktree (Q1), classifies each conflict (Q2), resolves a straightforward one, runs the
  focused tests and pushes. Outcomes: `merged`, `owner_decision`, `failed`.
- Software checks before the push: the merge's parents are the integration tip and the
  converged SHA; nothing outside the conflicted files changed; the focused tests passed.
- Prompt text in data/loop_prompts.toml; nothing hard-coded.

## Phase 2: deep conflicts go to the owner
- Decision card per conflicted file (Q3): keep the branch's version, keep the integration
  branch's version, or send the branch for a change (owner's text).
- Winner chosen: the Chief of Staff completes the merge with that side; no review.
- Change requested: the branch goes to a fixer with the owner's text; then the review in Q6,
  then `chief_merge` again.

## Phase 3: findings follow the merge to the integration branch
- After `merged`, the integration review runs (existing step).
- `fix_integration` receives the carried findings: the merged branches' open LOW and MEDIUM
  Issue Hub records and the integration branch's earlier and new findings.
- The integration loop ends when the integration branch has converged (Q4); merges wait (Q5).

## Phase 4: no full review of a converged branch
- Remove `resolve_conflicts -> branch_queued` from the shipped routines, the template and the
  live configuration; a converged branch goes only to `chief_merge`.
- Runs in flight move per Q7.

## Phase 5: defects found on 28 Oct (docs/known_issues.md)
- Role check: a routine step whose tool needs an action (merge, address_findings) that the
  executing role does not hold is refused when the configuration loads.
- Chief action to retry held runs (clears `hold_until` after the owner confirms); the
  `enrol_branch` description no longer says it retries an active run.
- A run held by a provider limit is accepted when another free Bot or harness can take it.
- A machine that fails to receive jobs several times in a row is set aside for a pause; its
  failures do not use the branches' retry budget.

- Disk (owner, 28 Oct): a scratch folder per job, removed with the job; finished worktrees
  removed even with root-owned files; kept worktrees swept after 48 h; harnesses without session
  files (`--ephemeral`, `--no-session-persistence`).
- No subagents (owner, 28 Oct): every agent prompt (jobs, GPT reviews, Chief calls) ends with
  `[workspace] agent_rules`; Codex `--disable multi_agent`, Claude `--disallowedTools=Agent`.

## Phase 6: tests, documentation, deployment
- Tests against behaviour for every phase; full suite green.
- README, user guide, help pages, docs/architecture/loop-and-routines.md, known issues.
- Deploy to linuxOX and VM 1 with a clean restart (`tessallite-bot service drain --restart`).

# Action plan: UI fixes (owner, 2026-10-26 21:40)

1. Findings chart in Tessallite colours: an ordered scale from mint (LOW) through green to gold
   (CRITICAL), validated for colour-blind separation and contrast in light and dark.
2. Agent editor:
   - harnesses as a checkbox list (the machine's harnesses);
   - a model and effort per harness (a GPT model cannot run on Claude Code): `[operators.<id>.harness_models]`,
     used for the harness a job runs on; the old single model and effort stay as the fallback;
   - role instruction documents: a Roles settings page where each role's instructions (an
     AGENTS.md / CLAUDE.md style Markdown file) is uploaded or edited; stored next to the
     configuration (`roles/<role>.md`); every job prompt of a member holding the role, and every
     Chief of Staff turn for its own role, includes it, so every turn sees it.
3. Settings: the access token (and theme) on a tab of its own, "Access", instead of above every page.
4. Main page: a clear banner when the access token is missing or wrong, with a link to that tab.
5. Main page: a bell in the top bar with the count of things that need the owner (decisions
   waiting, blocked work, missing token); it opens the list.
6. Coding harnesses page: each harness shows its command line as it will run, with the parts
   filled in per job ({placeholders}) marked and explained, so fixed text and parameters differ.
7. Setup Wizard on a settings tab of its own (inside Settings), not a separate link above the tabs.
8. Left panel: the count reads "3 Agents".

# Action plan: roles (owner's answers in docs/roles-open-questions.md, 2026-10-26)

Principles from the answers: keep it simple (a manager, the Chief of Staff, and executors); roles
give agents genuinely new kinds of work, not ceremony; the action catalogue guides by prompt, it is
not enforced in code, and it must be easy to extend.

## Phase 1: roles exist and are visible (this round)

- `data/roles.toml`: the action catalogue (extendable: add a line) and the shipped roles:
  chief_of_staff (pinned to the Chief), fixer, reviewer, external_reviewer, devops,
  frontend_designer, business_analyst. Each role: label, description, actions, modes, tools
  (CLI tools, skills, plugins by name, installed on the machine).
- Configuration may add or change roles (`[roles.<id>]`), merged over the shipped ones.
- A Bot holds several roles (`[operators.<id>].roles`, default `["fixer"]`); a Bot cannot hold
  chief_of_staff; an unknown role is refused.
- Prompt guidance: a Bot's job prompt states its roles, the actions they allow, its modes and
  tools; the Chief of Staff's facts list each Bot's roles; its own pinned role lists its actions.
- Editor: the Bot dialog edits roles (a checkbox list); all editable Bot properties stay there.
- Fix: the Chief's model card ignored the harness the owner named and put the model on the
  Bot's current harness. `set_bot_model` takes the harness too, checks it is one the Bot may
  use, and writes preferred_harness, model and effort together.

## Phase 2: work goes to the right role

- The loop gives fixes only to Bots holding `fixer`; reviews by a Bot need `reviewer` or
  `external_reviewer` (a reviewer that did not fix the branch).
- Hand-over (deleted Bot, transfer) prefers Bots holding the work's roles and tools; when none
  does, a card asks the owner to add the missing role to the chosen Bot.
- Transfer a task between Bots (Chief action, owner card).

## Phase 3: tools on machines

- The machine probe checks each role's CLI tools; a missing tool marks the Bot not ready for that role.
- A Bot can ask the Chief of Staff to install a tool or plugin on its machine; the Chief asks the
  owner (card) and runs the installation as a job.

## Phase 4: approvals that are remembered (allowlist)

- A task type that needs the owner the first time (new deployment platform, cloud login) asks
  once; on that card the owner chooses whether future runs are allowed and adds a descriptive
  filter ("only project xyz", "budget 10 dollars"). Allowed tasks run without asking while the
  filter holds; the filter is part of the task's prompt.
- DevOps: rebuild and redeploy run without asking after the first approval; new infrastructure is
  requested from the Chief of Staff, which provisions it (after approval) and notifies the
  requesting Bot with its access.

# Action plan: a fixed Chief of Staff; deleting a Bot hands its work on; the settings API refuses what it cannot write

Owner, 2026-10-26. Roles (a set of permitted actions an agent holds; an agent may hold several) are
assessed in docs/roles-open-questions.md and wait for the owner's answers; nothing of them is built here.

## 1. The Chief of Staff is fixed

- Its role is always "Chief of Staff" (data/chief_prompts.toml `[profile] role`); `[chief].role` is
  refused by the loader with a clear message, and the Role field leaves its page.
- It is always on: the loader refuses a `chief_of_staff` tool with `enabled = false`.
- It runs inside the service, on the deployment machine; no setting names another machine. The
  editor says so (read-only line from `/api/chief`).
- It cannot be deleted (already: no delete button, no operators entry).
- Deploy: remove `role` from `[chief]` on linuxOX and VM1 before restarting.

## 2. Deleting a Bot hands its work to a similar Bot

New module `team_changes.py`, called by `DELETE /api/settings/operators/<id>`:
- Similar Bot: another Bot whose machine is on and has the project's checkout; same harness first,
  then same machine, then the least busy.
- Queued jobs of the Bot (not started): moved to the similar Bot (operator, machine, harness).
  A loop fix waiting on such a job follows it (`LoopDriver.reassign`).
- A running job is not killed: it finishes under the leaving Bot, so no work is lost; the loop gives
  the branch's next fix to another Bot by itself.
- Open ledger tasks owned or carried by the Bot move to the similar Bot.
- Saved plans and schedules that name the Bot are listed in the answer and in the conversation.
- The removed Bot's name is kept (conversation state `retired_bots`), so old lines and charts still
  show its name, marked "(removed)".
- No similar Bot for queued work: the delete is refused with the list of that work.
- The conversation tells the owner what moved where.

## 3. Settings API

- A save that carries a key its page does not list is refused (400) naming the key, instead of
  succeeding without writing it. The repositories page lists `instructions` (project rules).

# Action plan: keep every valid review; the Chief of Staff answers fixer questions; priority to branches already in the loop

Owner, 2026-10-26: "the goal is not converging, it is finding issues and fixing them for a better
product even if this delays the conversion". Full deep reviews stay; delta reviews and an
integration trust baseline are not wanted.

## 1. Never throw a valid review away

- `loop_adapters.read_verdict`: the `REVIEW_SEVERITIES` and `REVIEW_SHA` lines count wherever they
  stand in the report (ChatGPT's answer sometimes joins them to the last finding), still exactly
  once each and still for the reviewed commit.
- chatgpt-cli: the answer rebuilt as Markdown keeps line breaks inside a paragraph (`<br>`), so the
  two lines arrive on their own lines.

## 2. The Chief of Staff answers a fixer's question

- Worker: a writing job that ends without pushing its branch saves its work as `wip.patch`
  (as a failed job already does), so a local commit is never lost.
- `loop_adapters.collect_fix`: a fixer that finished (DONE) without pushing hands back its final
  message as the question, with its saved work.
- `loop_driver`: such a step goes to the Chief of Staff (`loop_adapters.answer_fixer`, run in the
  project's checkout so it can read the constitution and architecture, read-only). It answers in
  JSON: `answer`, `confidence` (high/low), `change` (none/product/architecture/process),
  `options` for the owner.
  - High confidence and no change: the step goes back to the queue with the answer and the saved
    work; this is not a failed attempt (own limit `max_fixer_questions`).
  - Otherwise: a decision card asks the owner (the Chief's options as buttons); the run waits
    (PAUSED). The owner's choice queues it again with that answer (action `answer_fixer`).
- `loop_adapters.start_fix`: the next fix prompt carries the question and the answer
  (`fix_answer` in data/loop_prompts.toml).
- Content (prompts, limits) in data/loop_prompts.toml.

## 3. Priority to branches already in the loop

- A run counts its cycles (a fix pushed after a review). `scenario_runs.claim` takes a priority
  from the caller: the integration branch first, then more cycles first, then the oldest turn.
- The priority restarts after `priority_reset_after_cycles` (5) so no branch holds the lead for
  ever: priority = cycles mod 5.

## Tests (behaviour, targeted)

- A report whose verdict lines are joined to the last finding is read; two verdicts are refused.
- A DONE fix without a push: the Chief's high-confidence answer requeues the run with the answer
  and the work; a low-confidence answer pauses the run and posts a decision card; the owner's
  choice requeues it with that answer.
- Claim order: more cycles first; after 5 cycles back to the start.

## Docs

- docs/known_issues.md, docs/guides/user-guide.md, docs/architecture/loop-and-routines.md,
  chatgpt-cli CLAUDE.md.

## Scope Guard

| Item | Status |
|---|---|
| 1 verdict anywhere | done |
| 1 chatgpt-cli line breaks | done |
| 2 save work when not pushed | done |
| 2 question to Chief | done |
| 2 owner decision card + answer_fixer | done |
| 2 answer in next fix prompt | done |
| 3 cycles + priority + reset | done |
| Tests | done |
| Docs | done |
| Deploy linuxOX + VM 1 | done |

# Plan: every review finding is addressed (owner, 27 Oct 2026)

Owner's rule: every finding within a branch's task is addressed; MEDIUM and LOW only do not block
a merge. Done (67e2ed1): the fix prompt and the fixer role say so.

## A. Fixers address open findings in their proximity
Owner: "fixer attend the issues as they work in its proximity, before merge or after merge, the
same way they address issues they discover during their work."
- A fix job's prompt lists the open tracker records near its work: all open loop-review records of
  its own branch, and open loop-review records of other branches and integration-work whose file is
  in a directory the branch's findings touch. Read from the Issue Hub when the fix starts
  (`issue_hub.open_records`), capped (`[issue_hub] max_nearby_records`).
- The fixer addresses those within its task, updates their records, and leaves the others.
- No new routine step: merged branches' findings are reached by the next fix nearby.

## B. integration-work's MEDIUM/LOW findings are fixed while it is trusted
Owner chose "fix while trusted": merges pause for one review each time.
- The integration decision has an extra outcome `trusted_with_findings` -> `fix_integration`; it
  also marks the branch trusted (policy `trust_outcomes`).
- The driver turns `trusted` into `trusted_with_findings` when MEDIUM/LOW findings remain, the step
  declares it and the batch has had fewer than `max_minor_fix_rounds` (2) such rounds, so
  reviews that keep finding new minors cannot loop for ever.

## Tests
- open_records: own branch and nearby records, cap, Hub down -> nothing listed, fix still starts.
- trusted with minors -> fix_integration and trusted; after the cap -> $done; no minors -> $done.

## Docs
user guide, known issues, config example.

## Scope Guard
| Item | Status |
|---|---|
| Fix prompt / role: all in-scope findings | done 67e2ed1 |
| A. nearby open records in fix prompt | done |
| B. integration minors fixed while trusted, capped | done (routine: trusted_with_findings) |
