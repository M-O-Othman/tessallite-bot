# tessallite-bot — User Guide

tessallite-bot carries out work you describe in your own words across several machines. A
planner turns your text into jobs; each job runs one coding agent on one machine; the
coordinator records what really happened (exit codes, commits, output).

You use it through two pages:

* the **chat** (`http://<host>:8123/`) for everything that happens;
* the **configuration pages** (`http://<host>:8123/settings`) for everything that is set.

The command line (`tessallite-bot ...`) does the same things and is described in
[USAGE.md](USAGE.md).

---

## 1. Start the web server

```bash
cd tessallite-bot/automation
./tessallite_bot/bin/tessallite-bot web                    # uses [web] host and port
./tessallite_bot/bin/tessallite-bot web --host 0.0.0.0 --port 8123
```

The server also runs the scheduler (`[web].background_tick = true`), so dispatched plans and
scheduled saved plans start by themselves.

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
3. **Operators and harnesses**: name, avatar, machine, harnesses, preferred harness.
4. **Tools and safety**: the planner harness, the review bridge command, the scheduler, and
   who may open the pages. Choosing the network creates a token in
   `~/.config/tessallite-bot/.env`; enter it under **Token**.
5. **Review and save**: the configuration is checked by the coordinator's own loader before
   anything is written. The server then restarts in normal mode.

Later, the gear (Settings) > **Setup Wizard** (or **Run the Setup Wizard** on any Settings
page, or typing `setup` in the chat) opens the same wizard filled in from the current
configuration. It adds and updates; it never deletes anything, and running work is unaffected.

## 1b. Projects, Operators and Live Operations

* **Project** (top bar): the repository you are working on. It filters the conversation,
  answers and the panel, and new plans use it by default. **All projects** is an overview.
  The choice is kept in the address, so a link opens the same project.
* **Operators** are named workers, for example *Atlas on cleo with Codex*. Say "Ask Atlas to
  inspect issue 12" and the plan uses Atlas's machine and preferred harness. Edit them on
  **Operators**. The real machine and harness are always shown beside the name.
* **Live Agent Network** (right side): every Operator with its machine, harness and branch,
  and three numbers above (Operators working, fix jobs completed, reviews completed). Light
  moves along an Operator's paths only while its job really runs; a gold card waits for your
  approval; amber is blocked. Select a card for one line of detail; select that line for the
  logs. **Preview motion** shows labelled sample data so you can see what live work looks like.
  Counters count recorded evidence only: a *fix job* is a finished fix with a new commit; a
  *review* is a saved review file, not an approval.
* **Settings** (the gear, top right): the Setup Wizard, all configuration pages, and under
  *This browser* the access token and light or dark mode.
* The ready-made prompts under the box are the questions the chat understands; select one to
  ask it.

## 2. The chat

Type in the box and press Enter (Shift+Enter for a new line, Up arrow to recall, Ctrl+K to
jump to the box).

### Questions (never start work)

| Ask | You get |
|---|---|
| `status` | overview: plans, active plans, running jobs, jobs waiting for approval, machines, planner |
| `what's running on cleo?` | the machine and its running and queued jobs |
| `machines` | every machine, how it is reached, agents, capabilities, jobs running of its limit, repositories |
| `agents` | every agent and the machines that have it |
| `list plans`, `list failed plans` | plans, newest first, with a filter box |
| `show the plan`, `show plan P-20261025-001` | the plan with every job, its machine, branch, state and report |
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

The planner's interpretation appears as a card: each job, its machine, mode, branch and any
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
| Agents | agent command lines, the planner, the review bridge; Verify binaries |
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
