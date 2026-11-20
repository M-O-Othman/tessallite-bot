# Tessallite Bot — Governing Specification (v3, Team Experience)

Status: governing. Owner requirement: [requirements-hl.md](requirements.md).
This document decides *what* the product is and *how it is built*. Every change is checked
against it. Where an older document disagrees, this one wins:

Owner's workday scenario (verbatim, 2026-10-25) is the source of section 6; where it and
`requirements.md` differ, the open point is recorded in
[questions_team-experience.md](../decisions/questions/questions_team-experience.md).

| Older document | Status under v3 |
|---|---|
| `../archive/orchestrator-spec-v2.md` | Superseded for product behaviour. Its execution rules (machine isolation, Git ownership, agent templates, no guessing) remain in force through section 7. |
| `../archive/ui-spec-v2.md`, `../archive/enhancements/Tessallite_Bot_Experience_Redesign_Spec.md` | Superseded by section 3. Visual tokens (colours, type) still apply. |
| `../archive/enhancements/scenario-contract.md`, `../archive/enhancements/universal-task-engine.md` | Superseded by sections 4 to 6. Their implemented code is reused, not discarded. |
| `../archive/architecture-v2.md` | The v2 architecture; the current one is in `../architecture/`. |

---

## 1. The product in one paragraph

The owner manages an AI development team by talking to one **Chief of Staff**. The Chief of
Staff understands the request, turns it into **tasks**, assigns them to **Bots** (named team
members) and **Tools** (GPT review, Git merge, test runner, ZIP), and keeps the owner
informed in the same conversation. Recurring work, such as the branch review and fix loop,
runs as a **Routine** the owner switches on or off. Everything the product says is backed by
a recorded task and its evidence.

The measure of success is a feeling: opening the page is like walking into a good team
meeting. **Who is doing what, what is done, what is blocked, what is next** is visible at a
glance and answerable in one question.

**Governance and control are helpers, not the target.** The target is work moving with ease
and the owner enjoying running it. Ledgers, policies, guards and evidence exist so that what
the team says is true and nothing dangerous happens; they stay invisible until they matter,
and they are built only as far as a delivered experience needs them. When a choice is between
a richer control model and a smoother experience with the same safety, choose the experience.

## 2. The experience (the acceptance story)

This story is the product. Every phase is accepted by playing part of it on the live page.

1. **Morning.** The owner opens the page. The Chief of Staff has already posted a short
   briefing in the conversation: what moved overnight, what is blocked and why, what is next.
   The left column shows the team with avatars, roles and one sentence each about what they
   are doing right now.
2. **Asking for work.** The owner types *"add branch demo-1 to the enhancement loop"*. The
   Chief of Staff answers in one or two sentences. An event chip appears:
   *Enrolled demo-1 · review queued*. If the loop routine was off, the Chief of Staff says so
   and offers a button to switch it on.
3. **Watching it move.** Without being asked, the conversation receives short updates as
   recorded events happen:
   *"GPT review of demo-1 finished: one HIGH finding. Atlas is fixing it on linuxOX."* ·
   *"Atlas pushed a fix and the required tests passed. Re-review started."* ·
   *"demo-1 passed and was merged into integration-work. Integration review has priority;
   no more merges until it is trusted."*
4. **Asking questions.** *"How are we doing?"*, *"Why is group-27 blocked?"*,
   *"What did Atlas change?"*, *"What did we finish today?"* get direct answers grounded in
   the records, with technical identifiers available behind a Details link only.
5. **Being needed.** When a decision belongs to the owner (merge conflict needing judgement,
   approval, two review timeouts on the same commit), it appears in the conversation as a
   question with buttons, and in the right panel under *Needs you*.
6. **Pausing.** The owner flips the loop routine off in the right panel. Running work
   finishes its current step; nothing new starts. The Chief of Staff confirms in the chat.
7. **Failure is ordinary.** A machine goes offline, a review hangs, someone pushes to a
   branch under review: each becomes a visible task condition with a reason, an owner and a
   next action, reported once, in plain words.

## 3. Interface

Three columns, conversation dominant. Visual tokens from the existing design (green
`#006C35`, mint, charcoal; Inter, JetBrains Mono). No robot imagery, no emoji.

### 3.1 Left: the team
- Chief of Staff first, then Bots. Each row: avatar (uploaded PNG, monogram fallback),
  name, role badge, and **one present-tense sentence** derived from the Bot's current task
  (*"Fixing the HIGH finding on group-24"*) or its last finished one
  (*"Finished demo-1 fix 12 min ago"*). Never a raw branch name, never the personality text.
- Selecting a member opens their details in the right column. There is one conversation;
  selecting a Bot does not open a separate chat.

### 3.2 Centre: the conversation
- One persistent conversation per project, stored on the server, shared by every browser.
- Entry kinds: owner message, Chief of Staff message (markdown rendered safely), **event
  chip** (one line, icon plus sentence, e.g. *Merged demo-1 into integration-work*),
  **decision card** (question plus buttons), **briefing** (morning or on request).
- Identifiers (task ids, plan ids, SHAs, paths) never appear in sentences. Each message that
  refers to records carries a *Details* expander listing them.
- The composer is the only command surface. There is no command syntax to learn.
- **Chat history** archives messages before a date or up to now (also by telling the Chief of
  Staff, confirmed on a card). Archived messages leave the chat and the Chief of Staff's context;
  unanswered questions stay; nothing is deleted, and archived messages can be listed and restored.

### 3.3 Right: what is happening
Tabs for the selected subject (Chief of Staff by default):
- **Now**: *Needs you*, *Working now*, *Up next*, *Branches in the loop* (a compact card each:
  task id and name, track, stage, Bot, time at the stage, review rounds, latest findings by
  severity; a change being made from the queue has its card too).
- **All tasks**: every task (queued, being made, in a routine, done) in one grid, one cell per
  stage (make, review, fix, merge) with its state, duration and findings by severity.
- **Loop flowchart**: each running routine as a flowchart, starting with the make step when it
  takes changes from the queue, with the branches now at each step.
- **Routines**: every routine with its plain description, an on/off switch, state
  (*Active*, *Paused*, *Holding: reason*) and last/next run.
- **Library**: reports and artefacts produced for the selected subject (review reports,
  test logs, diffs), newest first.
- **Computer**: for a Bot, its machine, harness, worktree and live log tail of the current
  task; for the Chief of Staff, the machines and their reachability.

**Live network** (owner workday point 9): a compact animated chart of the routine at work
(Chief of Staff, change queue, review tool, fixer Bots, branches being made and in the routine,
integration branch) sits at the top of the
*Now* tab. It moves only when a recorded event arrives, so after every completed task by the
Chief of Staff, a review tool or a fixer the chart and the status records update together. No
simulated motion.

Configuration stays behind the gear icon. Scenario editing is one screen (section 5.4).

## 4. The five concepts

| Concept | What it is | Persisted as |
|---|---|---|
| **Task** | Something that must happen, with an owner, an executor, a state, an outcome and evidence. The only unit of work. | `work_tasks`, `work_task_history` |
| **Bot** | A named team member: identity, personality, role, preferred machine and harness. Executes agent tasks. | `[operators.*]` in config, avatar file |
| **Tool** | A capability with a declared contract: inputs, outcomes, evidence. Executes tool tasks. | `[tools.*]` in config |
| **Routine** | A configured scenario (event, task, tool, outcome graph) plus its policy and a switch. | `[scenarios.*]` in config, switch state in the database |
| **Conversation** | The ordered record of what the owner said, what the Chief of Staff said, and what happened. | `conversation_entries` |

The Chief of Staff is not a sixth concept. It is the software-controlled planning and
narration intelligence that reads and writes these five.

## 5. Architecture decisions

These decisions serve the experience in section 2. Each is implemented only to the depth the
current phase's story needs; none is a deliverable on its own.

### D1. The task ledger is the system of record and the work queue
- Every unit of work is a task: owner request, Chief of Staff action, routine step, tool run,
  agent job, recovery action.
- Executors (agent jobs on machines, tool runs) are **attached to** a task
  (`execution_ref`) and report transitions **into** the ledger as they happen. Copying state
  into the ledger after the fact (`reconcile_jobs` on read) is removed.
- A task carries: description, owner, executor, machine, trigger (event and source task),
  dependencies (list), state, **completion** (how the work ended) and **outcome** (what it
  means for the objective), blocker (reason, waiting for, owner of the resolution, next
  action), evidence, attempts, history.
- States: `queued`, `running`, `waiting`, `blocked`, `completed`, `cancelled`.
  Completion: `succeeded`, `failed`, `partial`, `timed_out`. Outcome: a word declared by the
  routine step (`reported`, `needs_fix`, `pushed`, `merged`, `trusted`, ...).
- Restarts recover from the ledger alone. No in-memory scheduling state survives a restart
  by accident or is lost by one.

### D2. Routines are generic graphs; review rules live in a policy pack
- A routine step is `event → task → tool or Bot → outcome → next event`. Outcomes map to
  the next step, to `$done`, `$blocked` or `$ask_owner`.
- The engine knows nothing about branches, severities or integration. A **policy pack**
  supplies subject handling and guards for a family of routines. `branch_convergence` is the
  first pack: subject = Git branch at an exact SHA; severity counting; integration trust and
  merge gating; approval invalidation on push; strict or waivable minor findings.
- A routine declares `policy_pack = "branch_convergence"` and its parameters. A new kind of
  routine needs a new pack only when it needs new subject semantics; otherwise it is
  configuration only.

### D3. Tools have contracts and return one result shape
- A tool declares: inputs (typed, validated), outcomes it may return, evidence keys it
  guarantees, executor kind (`agent_job`, `command`, `builtin`) and limits (timeout,
  retries).
- Every execution returns `ToolResult {outcome, summary, evidence, artefacts}` attached to
  its task. The summary is one plain sentence used by narration.
- Routines may use any registered tool. Existing adapters (GPT review, Chief of Staff
  decision, fixer, Git merge, ZIP) are re-expressed as tools under this contract.

### D4. The Chief of Staff is the single front door
- Every owner message goes to the Chief of Staff model with: the recent conversation, a
  facts snapshot from the ledger for the selected project, and the action catalogue.
- It returns structured output: `{reply, actions[]}`. Actions come from a fixed catalogue
  (`enrol_branch`, `create_task`, `switch_routine`, `answer_decision`, `stop_task`,
  `retry_task`, `run_plan`). Software validates each action; actions that change work are
  either executed (safe, reversible) or shown as a decision card for one-click
  confirmation, as declared per action.
- Pattern matching survives only as a fast path for exact button actions. Questions never
  bypass the model.
- The model never states a number, state or result that is not in the facts snapshot. The
  snapshot is the only source for counts and states.

### D5. Narration is deterministic; conversation is the event feed
- Each significant ledger transition produces one conversation entry: an event chip from a
  per-outcome sentence template filled from the task record. No model call, so it is fast,
  cheap and cannot invent.
- The Chief of Staff model writes only replies, briefings and decision questions.
- Repeated identical conditions are reported once and then summarised, never repeated per
  tick.

### D6. Routine switches replace the global scheduler switch
- The engine always runs. Each routine has a persisted switch, off by default. Switching
  off lets running steps finish and starts nothing new. `background_tick` remains only as
  an emergency stop for the whole engine.

### D7. Reliability is policy on tasks, not special code
Per tool or step, declared in configuration: timeout, maximum attempts, retry delay
(persisted), hold after N timeouts on the same subject version, escalation channels
(conversation, notification command such as WhatsApp). Machine reachability has its own
timeout; a task on an unreachable machine becomes `blocked` with reason and next action.

## 6. The branch convergence routine (the workday)

Configuration of the `branch_convergence` pack, Tessallite profile:

- **Enrol**: by conversation; the branch must exist on the configured remote; its exact SHA
  is pinned.
- **Queue and fairness**: integration branch first while untrusted; then owner priority
  list; then oldest waiting. Fixers by round robin over free Bots; at most N concurrent
  fixers per project (Tessallite: 2).
- **Review**: the configured review tool against the exact SHA, base = the later fork
  point of the configured base branches. The report must contain a severities line and the
  reviewed SHA; otherwise the review result is `invalid` (never clean). Minimum gap between
  reviews of the same branch is configurable (Tessallite: 15 minutes). Time limit 60 minutes;
  two timeouts on the same SHA hold the branch and escalate.
- **Decide**: the Chief of Staff picks a declared outcome; the pack guard overrides any
  choice that breaks policy. CRITICAL or HIGH always means `needs_fix`.
- **Fix**: a free Bot in its own worktree receives the findings, the project instructions
  and its personality; it self-reviews, runs the required tests through the project's test
  command, commits and pushes. Accepted only if: the push is a fast-forward of the reviewed
  SHA on the same branch, and test evidence (command, exit code, log path) is recorded.
  A new push invalidates the previous review.
- **Merge**: the Chief of Staff attends every merge of the exact converged SHA into the
  integration branch (owner, 28 Oct 2026); software never force-pushes and refuses on drift.
  A straightforward conflict the Chief of Staff resolves and tests, without a new review of
  the branch; a deep one (contradicting work) goes to the owner, who keeps a side per file or
  sends the branch back for a change they define. A converged branch is never fully reviewed
  again.
- **Integration trust**: after each merge the integration branch is untrusted, blocks
  further merges and is reviewed with priority. Remaining findings of the merged branch (its
  MEDIUM and LOW) are carried over to the integration branch's fixer with the integration
  branch's own findings, old and new; the review loop ends when the integration branch has
  converged. Whether the Chief of Staff may
  declare remaining MEDIUM and LOW findings insignificant and mark the integration branch
  trusted is a setting of each project's own scenario (`waiver_outcomes` in its policy):
  one scenario may allow it with a written reason shown in the conversation, another may
  require every finding fixed. The product never fixes this rule globally. CRITICAL and HIGH
  can never be waived.
- **Recovery**: a fixer session that ends without pushing is resumed with a standard
  continue instruction at most twice, 45 minutes apart; then the task is blocked for the
  Chief of Staff.

## 6a. Building a routine (owner, 2026-10-26: "the automation page is impossible to use")

The owner never fills a routine form by hand. Two ways in, one result:

1. **Conversation (primary).** The owner describes the routine in their own words. The Chief of
   Staff asks follow-up questions, one or two at a time, until it knows: the project, what
   starts it, each step's task and tool or Bot, the outcomes of each step and where each leads,
   the rules (what blocks, what may be waived, the integration branch), and whether it should
   start switched on. It then posts a **routine card**: the flow drawn as connected steps, a
   plain summary, and **Save**, **Change** and **Discard** buttons. Saving writes the routine
   through the validated configuration save; the routine starts switched off unless the owner
   asks otherwise. Changing an existing routine works the same way ("add a test step after
   the fix").
2. **The Automation page.** Each routine is drawn as a flow (n8n-like: step boxes, labelled
   outcome arrows, tool or Bot on each box). Selecting a box shows its task, tool and outcomes
   in plain fields; adding a step or an outcome arrow is a button on the canvas. Everything
   the page saves is validated the same way. Advanced fields stay folded away.

The routine card and the page draw the same picture from the same definition.

## 7. Guardrails (in the background, enforced by software)

These keep the team safe without the owner thinking about them. They surface only when they
stop something, as one plain sentence in the conversation. Allowed repositories and remotes; protected branches with explicit per-routine write
grants; exact SHA verification before review, merge and after push; no force-push;
fast-forward checks; permissions per mode; agent prompts delivered without shell
interpolation; configuration validated at load and on every save; no guessing of missing
machines, agents or branches (unknown means blocked with a reason).

## 8. Delivery phases and acceptance

Each phase ends with a live demonstration on the deployed page, recorded in
`docs/VERIFICATION_LOG.md`, plus the full test suite green.

Every phase delivers something the owner uses. Supporting work (D1 to D3, D7, section 7)
is pulled into a phase only where its story needs it, never scheduled as a phase of its own.

| Phase | The owner gets | Accepted when (live) |
|---|---|---|
| **A. Talk and watch** | A Chief of Staff that answers everything and acts on requests (D4); the loop narrating itself in the conversation (D5); the loop as a routine with a switch (D6); markdown, identifiers behind Details; team members saying what they do. Supporting: review reports that cannot pass as clean when unreadable. | On the sample project the owner enrols demo-1 by one sentence and watches review, fix, re-review, merge and integration review narrated in the conversation, without opening settings. A branch moved during review is reported in plain words. |
| **B. Tessallite runs here** | The Tessallite workday (section 6) running in this product, so OpenClaw can be switched off. Supporting, as needed by the workday: reviewer parity with OpenClaw, protected-branch grants, test evidence, conflict resolution, findings carry-over, priority and hold lists, timeouts with hold and WhatsApp, restart-safe progress (D1, D7). | One real Tessallite branch completes a full cycle here while OpenClaw is paused for it; then the owner switches OpenClaw's loop off and this routine on. |
| **C. The team at a glance** | Live network chart driven by recorded events (3.3), Library and Computer tabs, morning briefing, Chief of Staff avatar, mobile layout. | Owner walk-through of section 2 steps 1 to 7. |
| **D. New routines by conversation** | A second, non-branch routine (for example scheduled tests or document processing) created through configuration and conversation. Supporting: generic tool contract (D3) and policy pack extraction (D2), done here because this story needs them. | The owner describes the new routine to the Chief of Staff, confirms it, switches it on and watches its first run narrated. |

## 9. Out of scope

Modifying OpenClaw or the GPT tool; new external services or frameworks; multi-repository
projects; per-Bot private conversations; simulated activity or decorative animation not
driven by recorded events.
