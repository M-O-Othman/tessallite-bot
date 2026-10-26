# tessallite-bot — User Guide

tessallite-bot carries out work you describe in your own words across several machines. A
planner turns your text into jobs; each job runs one coding agent on one machine; the
coordinator records what really happened (exit codes, commits, output).

You use it through two pages:

* the **chat** (`http://<host>:8123/`) for everything that happens;
* the **configuration pages** (`http://<host>:8123/settings`) for everything that is set.

The command line (`tessallite-bot ...`) does the same things and is described in
[USAGE.md](usage.md).

---

## 1. Start the web server

```bash
cd tessallite-bot/automation
./tessallite_bot/bin/tessallite-bot web                    # uses [web] host and port
./tessallite_bot/bin/tessallite-bot web --host 0.0.0.0 --port 8123
```

The server also runs the scheduler (`[web].background_tick = true`), so dispatched plans and
scheduled saved plans start by themselves.

A network address (such as `0.0.0.0`) needs a token; without one the server does not start.
If the server has a token, select **Token** at the top right and paste it; it is kept in your
browser only.

## 1a. First run and the Setup Wizard

With no configuration yet, `tessallite-bot web` opens the **Setup Wizard** at
`http://127.0.0.1:8123/setup` (on this machine only; from another machine use an SSH tunnel,
for example `ssh -L 8123:127.0.0.1:8123 <host>`). Five steps:

1. **Projects**: id, name, Git URL, base branch, protected branches, optional CI and
   deployment commands.
2. **Machines**: host name (never an IP address), user, checkouts, worktree folder, and
   **Test connection**, which only checks reachability, Python, the checkouts' remotes and which
   harnesses exist.
3. **Your Bots**: name, assigned machine, available harnesses, preferred harness and individual
   working instructions. After saving, upload a PNG directly on each Bot profile card.
4. **Automation**: the Chief of Staff harness, the review agent command, scheduler, and
   who may open the pages. Choosing the network creates a token in
   `~/.config/tessallite-bot/.env`; enter it under **Token**.
5. **Review and save**: the configuration is checked by the coordinator's own loader before
   anything is written. The server then restarts in normal mode.

Later, the gear (Settings) > **Setup Wizard** (or **Run the Setup Wizard** on any Settings
page, or typing `setup` in the chat) opens the same wizard filled in from the current
configuration. It adds and updates; it never deletes anything, and running work is unaffected.

## 1b. Projects, Bots and Live Execution

* **Project** (top bar): the repository you are working on. It filters the conversation,
  answers and the panel, and new plans use it by default. **All projects** is an overview.
  The choice is kept in the address, so a link opens the same project.
* **Bots** are durable working identities, for example *Atlas on cleo using Codex or Pi*.
  Say "Ask Atlas to inspect issue 12" and the Chief of Staff uses Atlas's assigned machine and
  preferred harness. Bot instructions are included in its work; per-job worktrees are placed
  under the Bot's own namespace when worktrees are enabled. The existing fleet lock and branch
  protection remain authoritative.
* **PNG avatar**: open **My Bots** in Settings and press **Upload PNG** on the Bot's card.
  A 2 MB limit and 2048-pixel maximum per dimension apply. PNGs are stored privately outside
  the static web tree, served only through authenticated API requests. **Remove PNG** restores
  the fallback symbol. A Bot keeps its avatar when tasks or harnesses change.
* **One Chief-of-Staff conversation** (centre): tell the Chief of Staff what needs doing,
  review its proposed workplan, and receive real task results. There are no separate Bot chats.
  The workspace shows human task titles and progress sentences by default, never database ids.
* **Team roster** (left): persistent uploaded Bot avatars, names and one-line statuses.
  Select a Bot to see its current machine, harness, branch and working personality on the right;
  doing so does not start a conversation or launch a task.
* **Live work** (right): tasks, queue, attention items and events reported from the coordinator.
  The Automation link opens the routines, drawn as flows, and the reusable Tools. The large animated network is not
  the default screen. Work statuses reflect actual jobs and evidence rather than sample data.
  Precise timestamps, commit ids, host paths and database references are in Details only.
* **Settings** (the gear, top right): the Setup Wizard, all configuration pages, and under
  *This browser* the access token and light or dark mode.
* The ready-made prompts under the box are the questions the chat understands; select one to
  ask it.

## Universal task tracking

Every action initiated manually, by the Chief of Staff, a Bot, an event, or
a registered Tool is recorded as a task with an owner, execution status,
blocker (if any), completion outcome, evidence and follow-up. Reports are
derived from the recorded work: review cycles, remaining findings, responsible
executor/machine, completed tasks, blockages and next assignments.

The optional per-outcome evidence gates can require structured proof before
the scenario advances. See docs/enhancements/universal-task-engine.md.

## 1c. The automation loop (scenarios)

A routine (scenario) is a flow you configure: each step gives one task to a tool or the
fixer Bots, and each outcome leads to the next step or ends the routine.

**Building a routine.** Describe it to the Chief of Staff, for example "build a routine that
reviews every branch I add, fixes HIGH findings and merges the rest into integration-work".
It asks a few questions until it knows the project, the steps, where each outcome leads and
the rules, then shows the routine as a drawn flow with **Save**, **Change** and **Discard**.
Nothing is saved until you press Save; a saved routine is switched off until you switch it on
(Routines panel) or ask the Chief of Staff to. To change a routine, say what should change.

**The Automation page** draws each routine as boxes and labelled arrows. Select a box to edit
its task, who does it and where each outcome leads; with no box selected the side panel holds
the routine's settings (projects, first step, integration branch, and under Advanced the
number of Bots fixing at once and the rules as JSON). **Add step** adds a box; **Save**
checks the routine exactly as the configuration file is checked and refuses a broken one with
the reason; **Discard changes** goes back to the saved routine.

1. Push a task branch.
2. In chat, write `add branch <name> to the loop` and confirm.  The branch is queued at the
   commit the remote shows now.
3. At its turn the loop runs the scenario: for example GPT reviews the branch, the Chief of
   Staff reads the report and decides, a free fixer Bot fixes, self-reviews, commits and
   pushes, and the branch is reviewed again until it converges; then software merges it into
   the scenario's integration branch.
4. After a merge, the integration branch is untrusted: it is reviewed first, and nothing else
   merges into it until the Chief of Staff marks it trusted (or waives minor findings with a
   written reason).

The Chief of Staff and the review service remain tools, not fixer Bots. Their recorded
activities appear in the live work panel; fixer Bots retain their personalities and avatars
in the team roster. A step that fails to start waits `retry_after_seconds` (10 minutes by
default) before it is tried again.

## 2. The chat

Type in the box and press Enter (Shift+Enter for a new line, Up arrow to recall, Ctrl+K to
jump to the box). There is one Chief-of-Staff conversation, not a separate chat per Bot.
Common status questions are answered directly from records. Other questions can use the
configured Chief-of-Staff model with a bounded read-only snapshot; missing evidence is
reported as unknown. Code-changing instructions still follow the proposed workplan and
explicit Start work confirmation. Internal plan references and precise timestamps appear
only under technical details.

### Questions (never start work)

| Ask | You get |
|---|---|
| `status`, `give me an update`, `what needs my attention?` | A concise briefing about running work, approvals and automation queue; technical metrics are behind Details |
| `what's running on cleo?` | the machine and its running and queued jobs |
| `machines` | every machine, how it is reached, agents, capabilities, jobs running of its limit, repositories |
| `agents` | every agent and the machines that have it |
| `list plans`, `list failed plans` | Work titles, real progress, and a concise next-step description; expand Details only when needed |
| `show the plan`, `show plan P-20261025-001` | A narrative update first; its exact plan id, jobs, machines and reports remain available on demand |
| `show job P-20261025-001:J1` | one job with its pre-flight checks and branch policy |
| `logs P-20261025-001 J1` | captured output with search, job selector, Live and Copy |
| `which groups converged?` | each saved plan, the branches it wrote, its runs, and whether it converged |
| `saved plans`, `schedules` | saved plans with their series; schedules with the next run |
| `probe all machines`, `probe cleo` | connection, Python and agent binaries (a diagnostic, not a job) |
| `help`, `examples`, `settings` | examples, example instructions, links to the pages |

Every answer to a question says "Answered from the records; nothing was started."

### Instructions

Anything that is not a question is an instruction, for example:

> On cleo use codex in code mode on a new branch: add a unit test for the parser and run the
> tests. Do not push.

The Chief of Staff's workplan appears as a card: each job, its machine, mode, branch and any
problem. Nothing has run yet. Select **Dispatch** to start it, **Edit** to change the text, or
**Discard**. (`[chat].confirm_before_dispatch = false` dispatches at once.)

### Actions

* Plan cards have **Stop**, **Resume**, **Logs** and **Amend**; each job has **Approve** (when it
  waits), **Stop job**, **Details** and **Logs**. A running plan's card updates itself.
* Typed actions (`stop P-…`, `resume P-…`, `approve P-…:J2`, `run saved plan nightly now`)
  show a confirm card; nothing happens until you select **Confirm**.
* `amend P-…: also run the tests on linuxOX` adds work to a plan.
* `run the scheduler now` forces one scheduler pass.

## 3. Branches

* A writing job uses either a **fixed** branch named in the plan, or a **dynamic** branch: say
  "on a new branch" and the coordinator names it from the repository's pattern, for example
  `bot/P-20261025-003-add-a-unit-test`. Dynamic branches are created by the worker in a
  dedicated worktree, so the machine needs `worktree_root` and `create_worktree = true`.
* `main` is always protected. Each repository lists more protected branches (patterns such as
  `issue-group-*` work). No job writes a protected branch unless the repository's
  `allow_protected_writes` names it **and** the job's mode allows it. This is checked when the
  plan is read, before dispatch, before the agent starts and after it finishes; a job that
  breaks it ends BLOCKED with the reason.

## 4. Machines and the fleet

* Each machine is a configuration entry reached by host name (IP addresses are refused), with
  its agents, capabilities, a job limit and a checkout of each repository.
* A plan may name machines or let the coordinator choose (`any`): it picks an enabled machine
  that has the agent, a checkout of the repository and the required capabilities, below its
  limit, least loaded first.
* Only one job writes a given branch at a time, across all plans and machines.

## 5. Saved plans (recurring workflows)

A saved plan is a workflow in your own words that can run on a schedule. There is no workflow
built into the code: the text is the authority, and the coordinator only enforces the fields
around it.

Write one with the helper: type `help me write a plan` in the chat, or open
**Settings > Plans > Add**.

1. Pick a starter template (review, fix and merge loop; nightly test sweep; issue triage) or
   start empty.
2. Fill the fields; guidance is under each one:
   * **What should happen** — the steps, in your words.
   * **Repository**, **Branch rule** (fixed, dynamic or none) and the branch or pattern.
   * **Machines** — names, or `any`.
   * **Stop conditions** — at least one of: a run limit, an end date, the run states that stop
     it, or a stop word the agent writes in its report (for example `CONVERGED`).
   * **Notifications** — channels, or `none`.
   * **Approval points** — modes or words (for example `merge`, `push`, `main-write`); a
     matching job waits for your Approve. `none` if nothing needs approval.
   * **Run every** (`30m`, `6h`, `1d`) or **daily at** (`HH:MM`, UTC), or leave both empty to run
     it only on request.
3. The helper checks the plan as you type and says in plain words what is missing or
   ambiguous. **Save plan** is enabled when nothing blocks it.

Each saved plan keeps a series: runs, last run, and why it stopped. A schedule never starts a
run while the previous one is running. When a stop condition holds the series stops (the
channels hear `stopped` or `converged`); **Let it run again** restarts it.

## 6. Configuration pages

| Page | What you set |
|---|---|
| Machines | machines, aliases; Probe, Probe all |
| Bots | bot names, machines, harnesses, working instructions and private PNG avatars |
| Coding harnesses | command lines, the Chief of Staff, the review agent; Verify binaries |
| Repositories and branches | repositories, protected branches, writable protected branches, base branch, dynamic branch pattern; task modes |
| Plans | saved plans (through the helper); Run now |
| Schedules | when saved plans run; next run |
| Notifications | file, command or webhook channels and their events |
| General | dispatch limits, plan validation, worker safeguards, chat, web server, state folders |
| Advanced | the whole configuration file; backups and Restore |

Every save is checked by the same loader the coordinator uses. A rejected save changes nothing
and shows the reason. The previous file is backed up first. Comments outside the table you
edit are kept.

## 7. Secrets

* Keep the web token and webhook addresses out of the configuration file: put them in
  `~/.config/tessallite-bot/.env` (for example `TESSALLITE_BOT_WEB_TOKEN=...`) and name the
  variable in `[web].token_env` or `[notifications.<name>].url_env`.
* The token is never shown by the pages or returned by the API.
* Without a token, anyone who can reach the port can read plans and change the configuration.
  Set a token whenever the server listens on a network address.

## 8. When something blocks

| You see | Meaning | What to do |
|---|---|---|
| job BLOCKED: branch is protected | the job tried to write a protected branch | name another branch, use a dynamic branch, or allow that branch for the repository on purpose |
| job BLOCKED: no machine can run agent … | no enabled machine has the agent, a checkout of the repository and the capabilities | fix the machine entries, or name a machine |
| job waits, badge WAITING | an approval point | select Approve on the job |
| saved plan INCOMPLETE | its fields no longer validate (for example a machine was removed) | open it on the Plans page; the helper lists what is missing |
| series stopped | a stop condition held | read the reason in `saved plans`; Let it run again if wanted |
| "Access token required" | the server has a token | select Token and paste it |
