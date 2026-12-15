# Tessallite Bot

<img src="docs/brand/tessallite-img-64.png" alt="" width="48" align="right">

Run an AI development team through one conversation.

You talk to a **Chief of Staff**. It understands what you ask, assigns the work to named
**Bots** (coding team members on your machines) and **tools** (GPT review, merge, tests), and
keeps you informed in the same conversation. Recurring work, such as reviewing and fixing
pushed branches until they can be merged, runs as a **routine** you switch on or off.
Everything it tells you is backed by a recorded event, including each finished job's own
report and the commits it pushed. Every hour it also checks the running work and tells you about
blocked runs, overdue jobs, repeated failures and machines that do not answer.

The Chief of Staff is fixed: always on, always in that role, and running inside the service on
the machine it is deployed on. Bots come and go: deleting one hands its waiting work to a
similar Bot, and the work it has started finishes first. Each Bot holds one or more roles
(fixer, reviewer, external reviewer, DevOps, front-end designer, business analyst), which tell
it the kinds of work it takes on; each role can carry an instruction document every member
holding it sees in every turn (Setup, Team and machines, Roles).

![The workspace: the team on the left, the conversation with the Chief of Staff in the centre, the work under way on the right](docs/screenshots/workspace.png)

These screenshots show the earlier interface on the running Tessallite service.
This branch organizes the workspace into **Monitoring**, **Environment setup** and **Loop builder**.

## Contents

- [What you see](#what-you-see): the workspace, the fleet board, all tasks, the loop flowchart, questions and answers
- [How the loop works](#how-the-loop-works): from a queued change to a merged one
- [The team and the machines](#the-team-and-the-machines): Bots, roles, harnesses, machines and the Setup pages
- [Quick start](#quick-start), [running the service](#running-the-service), [command line](#command-line)
- [Tests](#tests), [repository layout](#repository-layout), [documentation](#documentation)

## What you see

**Monitoring** opens the dashboard. Select a machine to see its current queue and last
recorded job. Test slots are logical workers. Each observed deployment is listed separately
under its host. **Simulate stacks** reads machine-demo.json to illustrate service health
when host telemetry is unavailable.

**Loop flowchart** is the dashboard default. Choose **Assignments** for the agent view.
The chart groups recorded transitions by source and destination for the selected routine.
Select a line for outcomes or a step for current branches. **Follow branch** filters playback
to that branch. Repeat steps count subsequent outcomes for the same step in the same run.
The timeline replays the latest 100 project events available at opening. Select a run
or keep **All runs**, then play, step or scrub. Path counts accumulate through the
selected event. A solid step marks the destination and a dashed step marks the source.
A run contributes to its last recorded destination in this window. These positions
cannot reconstruct past queue sizes. **Back to current** or **Back to snapshot**
restores assignments. **Refresh history** replaces the playback window.

**Agents** shows configured bot portraits or their avatar symbols, names and status.
Select a bot to open its job or the team view. Agent and machine status stay outside
historical playback.

**Assignments** pairs each worker with the branch or branches they own. Animated
illustrations identify editing, reviewing, testing and merging. They show activity type,
not completion percentage. Select a worker for the machine, recorded task, job links
and review findings. The bars show findings per review from oldest to newest.
Select a stage below the roster to filter branches. **Pause motion** stops the illustrations.
The VM1 preview shows assignments captured at snapshot time.

**Recorded activity** opens a separate animation and reads the latest 100 recorded routine steps for the selected project.
Each dot follows one run. It appears at its first recorded outcome in the window, then
moves whenever another outcome is recorded. The counts describe this selection only.
The timeline advances one event at a time regardless of elapsed time between events.
Select **Branch history** to pause and inspect the evidence. Closing playback returns
to the dashboard. Playback never submits work or changes a run.

Select a stage or count to filter **Branches**. Select an agent to inspect a job or its
branch history. Jobs, approvals and results open in a dialog over the current page.
Dashboard questions focus the corresponding item in **Inbox**. **All tasks** opens
the detailed record. **Assign work** opens the conversation.

- **Inbox** separates questions and approvals from operational issues. Select a question
  to answer it in context. The dashboard shows automatic waits.
- **Conversation** accepts requests and shows updates, decisions and job controls.
  Chat history lets you archive and restore messages.
- **Active jobs** and **Recent results** open the same dashboard overlay. Select a job
  to see its plan, or a result for verification and commit details. **Up next** shows the queue.
- Select an agent on the dashboard for its role, machine, runtime and current job.
  Select the Chief of Staff to see available tools.
- **Explore loop flowchart** shows the selected routine's status. Select **Branches**
  in the expanded chart for branch history or to queue a branch for the selected project.
- **Simulation** plays a local JSON scenario without dispatching work.

**Environment setup** contains project, machine and team configuration, service controls and routine
activation. In **Loop builder**, select **+** beside an outcome and choose an installed action
or **Condition**. A condition asks the Chief of Staff to evaluate a question and choose Yes
or No. For fixed tool results, connect each named outcome directly. The first destination
defaults to the existing route. Choose the remaining destinations and select **Insert into loop**.
Select **Templates** or the **Step template** field on a route to reuse a review, fix or
decision. Saved loops also supply reusable steps. Each copy has its own name, task and
outcomes. Confirm its destinations in the new loop. A copied step retains its evidence
requirements. The destination loop supplies the policy. Presets live in
`automation/tessallite_bot/web/static/step-templates.json`.
Select a step heading and choose **Save as template** to keep an independent copy from
a draft. Find it under **Templates** in **My templates**. Use **Manage my templates** to
rename or delete a copy. Personal templates live in this browser's local storage for this
site and port. Clearing site data removes them. The snapshot and editable service have
separate libraries. Keep credentials out of step descriptions.
Use **Walk through** to follow a path without executing tools.
Saving a definition and enabling it are separate actions. The snapshot allows drafts and
JSON downloads only. Canvas positions are stored in this browser.

The project picker changes your view. **Inbox** lists what needs your attention.

### Fleet board

![The fleet board: every lane from the queue to merged, with the member working on each](docs/screenshots/fleet-board.png)

**Branches** opens the fleet board and shows every lane in one map, one column per stage: Queue, Making, In
review, Fixing, Merging and Merged. A card names the lane, the time it has spent in its stage
and the findings of its latest review by severity (H1 is one HIGH finding; "clean" means none).
The picture on a card is the member working on it; an hourglass mark means the lane waits for
that member. The tiles above count the Bots at work and show the shared machines: the test
machine with its queue, the deploy machine with its disk use, the test stack and the Windows
Excel test machine.

### All tasks

![All tasks, filtered to active tasks: each task with its make, review, fix and merge stages](docs/screenshots/all-tasks.png)

All tasks lists every planned, active and finished task with one cell per stage: Make, Review,
Fix and Merge. A cell shows the time the stage took and, after a `×`, how many times it ran;
a stage under way shows its earlier time plus the time so far. The review cell carries the
findings of the latest review. Filter by state (Planned, Active, Done, Needs you) and by track;
a task in a routine opens its history.

### Loop flowchart

![The loop flowchart: the running routine with the lanes at each step](docs/screenshots/loop-flowchart.png)

The loop flowchart draws the running routine: each step with the lanes at it now (lit where
work is under way), the outcome that leads to each next step, and where you are brought in, for
example "Needs your decision" or "Deep merge conflict".

### Questions and answers

![Questions and answers: each question with its options, the chosen option and the answer](docs/screenshots/questions.png)

Questions lists every question a Bot or the Chief of Staff asked: the lane, the question, its
options, the option chosen, the answer and who answered (you or the Chief of Staff). Filter by
waiting, answered by you, answered by the Chief of Staff, or replaced and withdrawn, and search
questions, answers and tasks. A question waiting for you is also a card in the conversation.

### Changing settings from the conversation

The Chief of Staff can change settings and routines from the conversation: it shows each change
before and after, and nothing is saved until you press Save (`settings_change.py`).

## How the loop works

Work is done in tasks: an instruction given to one agent, with optional context (repository,
branch, commits, review findings). The loop assigns them; one Bot works one task at a time. A
change you ask for ("add a button") is a task on a new branch that then enters its routine
(`change_requests.py`). A list of changes can be queued at once: the loop starts them in turn,
one per track and within the routine's fixer limit. Part of a list can wait in a later stage until
everything queued before it has merged (a failed change, or one waiting for the owner, holds back
only its own track), and a queue item can be a full review of the integration branch
(`queue_review.py`). A queued lane leaves the queue only by entering its routine or by the owner
removing it: a start that ends without a push has its unfinished work pushed by the Chief of Staff,
is queued again after a fault, and waits for the owner on a card when its fixer stopped on purpose.

A branch then goes round the review and fix loop until it can be merged:

```
branch_queued ──review──► chief_assesses_branch ──needs_fix──► fix_branch ──pushed──► branch_queued
                                     │
                                     └──ready_to_merge──► merge_into_integration ──merged──► $done
                                       (the Chief of Staff attends;  │   └──change_requested──► fix_branch
                                        a deep conflict waits for    │      (the owner's change only)
                                        the owner's decision)        │
                       integration branch untrusted, enrolled ◄──────┘
integration_review ──review──► chief_assesses_integration ──trusted (converged)──► $done
                                     └──needs_fix / converging──► fix_integration ──pushed──► integration_review
```

1. **Review.** A GPT deep review reads the exact pushed commit. Every finding is registered in
   the project's Issue Hub as soon as the review is read, and the fixer is given the record IDs
   (`issue_hub_project` on the project; `tessallite-bot hub-sync` registers findings missed
   while the Hub was down).
2. **Assessment.** The Chief of Staff reads the report: HIGH or CRITICAL findings send the
   branch to the next free fixer; a converged branch goes to merge; an unclear case waits for you.
3. **Fix.** The fixer Bot fixes every finding of the report within the branch's task, runs the
   tests and pushes; a fresh review follows.
4. **Merge.** The Chief of Staff attends every merge into the integration branch: it resolves a
   straightforward conflict without a new review of the branch, and reconciles a deep one too,
   keeping what both sides meant; it asks you, on one card per branch, only when both cannot hold
   together. A converged branch is never reviewed again in full; its open findings follow it to
   the integration branch.
5. **Integration review.** After a merge the integration branch is reviewed and fixed the same
   way; it is trusted, and takes the next merge, only once it has converged.

A fix stopped by a provider error (capacity, rate or usage limit) keeps its unfinished work
for the next attempt, on whichever machine and harness takes it (merged onto the branch if the
branch moved on meanwhile), and does not use up the step's attempts; a harness out of usage is left
until its limit ends, and the Bot (or the Chief of Staff, `[planner] fallback_agents`) carries on
with its next allowed harness. Every process and container a job starts ends with the job, and
so does the job's scratch folder. Every agent works alone: no subagents and no other worktrees
(the prompt says so and the shipped Codex and Claude harnesses switch subagents off).

### Routines

![The Routines page: the Tessallite loop drawn as steps and outcomes, with its settings](docs/screenshots/routines.png)

A routine is a flow of steps: each step gives one task to a tool or a Bot, and each outcome
leads to the next step or to an end. Tell the Chief of Staff what you want ("build a routine that
reviews every branch I add") and it drafts the routine as a card for you to save, or draw and
change it in **Loop builder**. Either way the service checks the routine with its own
configuration loader before it is saved. Each routine names its projects, the step it starts at
and its integration branch, and runs only while its switch is on.

## The team and the machines

![Setup, Bots: each Bot with its machine, preferred harness and description](docs/screenshots/setup-bots.png)

| Part | What it is |
|---|---|
| Chief of Staff | the fixed coordinator inside the service: answers you, assigns work, assesses reviews, attends merges |
| Bots | the coding team members: each has a name, a picture, a machine, a preferred harness, roles and work instructions |
| Roles | the kinds of work a Bot takes on (fixer, reviewer, external reviewer, DevOps, front-end designer, business analyst), each with an optional instruction document |
| Coding harnesses | the agent command lines a Bot runs: the example configuration defines Codex, Claude Code, pi, opencode and GPT (deep reviews through the ChatGPT page); the container deployment's template adds agy, a Codex reviewer and lane tests |
| Machines | where jobs run, reached over SSH; Windows machines run through WSL |
| Projects | the repositories the team works on: remote, base and protected branches, commands, fixer rules and Issue Hub project; `main` is always protected |

Everything above lives in one configuration file (`~/.config/tessallite-bot/config.toml`); the
code names no host, path or model. **Environment setup** groups related settings. Edit routines in **Loop builder**.

| Group | Pages |
|---|---|
| Start | Guided setup |
| Solution | Projects, Change queue tracks |
| Loop | Limits and pacing, Plans, Schedules, Notifications, Pause and resume |
| Review browser | how reviews are made: the ChatGPT page a review harness drives, the fallback reviewer, the harness each review tool uses |
| Team and machines | Machines, Chief of Staff, Bots, Coding harnesses, Roles |
| System | Task modes, General, Access, Advanced |

Every save is checked with the service's own loader and backed up; a rejected save changes
nothing.

### The shared test machine

Long test runs from Bots and merges share one queue per test machine (`test-slot`): a narrow
run takes one slot, a full gate waits for the running narrow ones and then holds the whole
machine, and a merge's runs go ahead of every other waiting run. Time a Bot's run spends waiting
in the queue does not count against the Bot's time limit. The fleet board's test machine
tile shows the queue. The deployment notes in [`deploy/oracle-vm1/`](deploy/oracle-vm1/README.md)
and [`deploy/cleo/`](deploy/cleo/README.md) describe the machines and the queue in full.

## Quick start

```bash
python -m venv ~/.venv/tessallite-bot
~/.venv/tessallite-bot/bin/pip install -e '.[test]'

~/.venv/tessallite-bot/bin/tessallite-bot web
```

Open [the local workspace](http://127.0.0.1:8123/). Without a usable configuration the
service opens **Guided setup**. Add one project, point a local machine at its Git checkout,
test the connection and select the installed harness for a Bot and the Chief of Staff.
On **Review and save**, choose the project and a configured routine, then select **Run rehearsal**.
For a new project, **Local repository review** reads the local snapshot of the base branch.
A routine rehearsal also shows the configured steps and outcomes and uses its integration
branch when specified. It checks local Git and installed commands without fetching, starting
an agent or changing the routine switch. Remote access and provider sign-in still require
separate confirmation. Saving and activation are independent.

If setup creates a token, copy its value from `~/.config/tessallite-bot/.env` into
**Environment setup → System → Access**. For manual configuration see the
[configuration guide](docs/architecture/configuration.md).

Then tell the Chief of Staff what you want: "build a routine that reviews every branch I add"
designs a routine with you; "add branch my-task to the loop" queues a branch. A routine runs
only while enabled under **Environment setup → Routine activation**. See the [user guide](docs/guides/user-guide.md).

## Running the service

Run it as a service with [`deploy/systemd/tessallite-bot-web.service`](deploy/systemd/tessallite-bot-web.service)
(see [deployment](docs/architecture/deployment.md)). Restart it with
`tessallite-bot service drain --restart` (merges and decisions under way finish first and no new
one starts; reviews, fixes and other jobs keep starting, run on the machines and are collected after
the restart; nothing is killed), pause
it with `--pause` and `service resume`; a restart asked while paused restarts and stays paused.
A changed settings file is read without a restart, while the checkout is the commit the service
runs; settings and prompts committed with newer code wait for the restart onto that code.

## Command line

| Command | What it does |
|---|---|
| `tessallite-bot web` | start the web workspace and REST API server |
| `tessallite-bot service status\|drain\|resume` | clean stop, pause and resume of the running service (no kill) |
| `tessallite-bot run` | interpret and execute a workplan |
| `tessallite-bot amend` | attach an amendment to an existing plan |
| `tessallite-bot status` | show plan and job state |
| `tessallite-bot logs` | show the captured output of a plan's jobs |
| `tessallite-bot stop` / `resume` | stop a plan or one of its jobs; resume a stopped plan |
| `tessallite-bot approve` | let a job that waits for approval run |
| `tessallite-bot run-saved` | start one run of a saved plan now |
| `tessallite-bot watch` | run the coordinator loop over every running plan (outside the web service) |
| `tessallite-bot loop-export` / `loop-import` | move a routine's waiting runs and trust to another service, at the same steps |
| `tessallite-bot hub-sync` | register the findings of the latest review of every open branch in the Issue Hub |

Options for each command: `tessallite-bot <command> --help` and
[command line and configuration](docs/guides/usage.md).

## Tests

```bash
python -m pytest
```

The tests keep their folders in `/dev/shm` (in memory) when it exists; on disk every state
database commit waits for a flush. `TESSALLITE_BOT_TEST_TMP` names another folder.
They run in parallel (`pytest-xdist`, installed with `pip install -e .[test]`); the whole suite
takes about 22 seconds. Tests prove behaviour and guard regressions that an ordinary edit could
bring back; no ceremonial tests.

## Repository layout

| Path | Contents |
|---|---|
| `automation/tessallite_bot/` | the Python package: web service, Chief of Staff, routines, coordinator, worker |
| `automation/tessallite_bot/data/` | prompts, sentences and page layouts (content, not code) |
| `automation/tessallite_bot/web/static/` | the pages (plain ES modules and CSS) |
| `automation/tessallite_bot/tests/` | the test suite |
| `automation/scripts/` | operator scripts (sample routine seeder) |
| `deploy/systemd/` | service unit template |
| `deploy/oracle-vm1/` | the container deployment: service, team, test queue, lane tests, harness updates |
| `deploy/cleo/` | the Bots' test machine |
| `deploy/migrations/` | one-off migrations of an existing configuration file |
| `docs/` | product, architecture, guides, decisions, verification, brand, screenshots ([index](docs/README.md)) |
| `work/` | delivery plans |

## Documentation

- [Product requirements](docs/product/requirements.md) and the governing [specification](docs/product/spec.md)
- [Solution architecture](docs/architecture/solution-architecture.md): fixed code, AI and your settings; what the repository ships and what you set
- [Configuration guide](docs/architecture/configuration.md): every settings section, how they refer to each other, with examples
- [Architecture](docs/architecture/overview.md) and [routines and the branch loop](docs/architecture/loop-and-routines.md)
- [User guide](docs/guides/user-guide.md) and [command line and configuration](docs/guides/usage.md)
- [Deployment](docs/architecture/deployment.md) and the [container deployment](deploy/oracle-vm1/README.md)
- [Current plan](work/team-experience-plan.md)

## Licence

Proprietary. Copyright (c) 2026 Mohammed Othman. All rights reserved. See [LICENSE](LICENSE).

## Local fleet preview

Run `python3 deploy/fleet_preview.py deploy/oracle-vm1` from the repository root to compare
the checked-in worker template with the setup team and SSH aliases. Append
`--candidate /path/to/proposed.toml` to compare a proposed inventory with the template.
The preview groups Bots by team machine and reports additions, changed workers, absent
workers and mismatched references. It only reads local files. It never provisions a
machine, edits an inventory, signs in or contacts the VM. The report covers worker
definitions and references. It cannot indicate the state of running containers.

## Local environment with recorded activity

The offline viewer uses a private capture directory outside this checkout. It requires
a consistent SQLite backup named `state.sqlite3` and its matching `display.json` with
the captured Chief name, operators, machines, repositories and scenarios. The viewer
uses the VM1 template to interpret these records. Keep both files private.

With the project dependencies installed, start the viewer from the repository root
with `CAPTURE_DIR` set to that directory and `PREVIEW_PORT` set to the local port.

```sh
PYTHONPATH=automation python deploy/offline-viewer/preview.py
```

**Environment setup → Agents → Edit agent** updates the selected agent.
**Machines → Add machine** creates a machine that can be assigned to an agent.
These actions save to `environment.sqlite3` in the capture directory. Use the same
directory after restarting to keep edits. The viewer never dispatches work or connects
to machines. Recorded activity remains read only. The regular service continues to
use its validated configuration file.
