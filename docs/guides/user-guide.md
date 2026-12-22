# tessallite-bot — User Guide

tessallite-bot runs an AI development team through one conversation. You talk to a Chief of
Staff; it assigns work to named Bots (coding agents on your machines) and tools (GPT review,
merge), runs routines such as the branch review and fix loop, and reports what really
happened (exit codes, commits, findings).

You use it through three pages:

* the **workspace** (`http://<host>:8123/`): the conversation, your team and live work;
* **Automation** (`http://<host>:8123/automation`): the routines, drawn as flows;
* the **configuration pages** (`http://<host>:8123/settings`) for everything that is set.

Every settings section, how the sections refer to each other, and an example of each are in
the [configuration guide](../architecture/configuration.md).

The command line (`tessallite-bot ...`) does the same things and is described in
[USAGE.md](usage.md).

---

## 1. Start the web server

```bash
cd tessallite-bot/automation
./tessallite_bot/bin/tessallite-bot web                    # uses [web] host and port
./tessallite_bot/bin/tessallite-bot web --host 0.0.0.0 --port 8123
```

The server also runs the scheduler (`[web].background_tick = true`): started plans,
scheduled saved plans and switched-on routines advance by themselves.

A network address (such as `0.0.0.0`) needs a token; without one the server does not start.
If the server has a token, open the gear (Setup), System, **Access** and paste it there; it is
kept in your browser only.

### Stop, pause and restart cleanly

Never kill the service to restart it. A pause starts nothing new (no job, no routine step), lets
the work already running finish and be collected, then stays idle. A restart holds only the steps
that run inside the service (the Chief of Staff's decisions and merges) and restarts once those
under way have finished; reviews, fixes and other jobs keep starting meanwhile, since they run on
the machines and outlive the restart (owner, 22 Nov 2026: the loop stood still for a merge's whole
gate while a restart waited).

```bash
./tessallite_bot/bin/tessallite-bot service status            # drain state, running and checkout code, jobs running, Chief replies under way
./tessallite_bot/bin/tessallite-bot service drain --restart   # finish merges, decisions and Chief replies under way (jobs run on), then restart with the code now checked out
./tessallite_bot/bin/tessallite-bot service drain --pause     # finish running work, then stay idle (also after a restart)
./tessallite_bot/bin/tessallite-bot service resume            # take on new work again
```

A restart asked while the service is paused (for example by `setup.sh` after new code) restarts
it and leaves it paused until `service resume`. Resume ends only a pause: a restart waiting to
happen always goes ahead, so code already checked out is never left unloaded (owner, 24 Nov
2026). Resumed during such a pause, the service restarts and then works normally.

When every routine of the project is switched off, the top bar shows **Loop off** (its tooltip
names the routines, since when and who switched them off); it goes when one is switched on. A
drain or pause takes the flag's place while it is in force. The workspace shows a drain or pause
while it is in force: **Draining** or **Paused** in the top
bar (its tooltip says what happens next, since when and who asked), the same tag on every Bot
(each one starts nothing new until the drain ends), "held by the drain" on each routine that is
switched on, and the same sentence in the live summary. A pause is service-wide: it holds every
Bot and the loop together; a restart holds only decisions and merges. A pause also appears under Needs you, because it lasts until someone
resumes work (ask the Chief of Staff, or run `service resume`).

In the conversation, ask the Chief of Staff to pause, restart or resume the team; pausing and
restarting wait for your button. The same is `GET`/`POST /api/service`. A restart ends the
service with exit status 75, which its supervisor (systemd `Restart=on-failure`, or a container's
entry loop) treats as "start again". The service records the commit it runs, so `service
status` says when new code is waiting. Settings changes never need a restart (section 6).

## 1a. First run and the guided setup

With no configuration yet, `tessallite-bot web` opens the **guided setup** at
`http://127.0.0.1:8123/setup` (on this machine only; from another machine use an SSH tunnel,
for example `ssh -L 8123:127.0.0.1:8123 <host>`). Its steps show the same forms as the Setup
page (section 6), so each setting is entered in one place only:

1. **Projects**: each repository's name, remote, base and protected branches, commands and
   rules, and the branches protected in every project.
2. **Machines**: host name (never an IP address), user, installed harnesses, checkouts, worktree
   folder, and **Test connection**, which only checks reachability, Python, the checkouts'
   remotes and which harnesses exist. **Use the harnesses found** fills in the installed ones.
3. **Bots**: name, machine, roles, harnesses, model and effort per harness, personality and
   instructions. After saving, upload a picture (PNG or JPEG) with the pencil on each Bot card.
4. **Chief of Staff**: its profile, picture, model and effort per harness, its harness and its planning instructions.
5. **Web server**: bind address and port. A network address (for example `0.0.0.0`) creates an
   access token in `~/.config/tessallite-bot/.env`; enter it under Setup, System, **Access**.
6. **Review and save**: every step is sent together and checked by the coordinator's own loader
   before anything is written, because a first configuration is valid only once it has projects,
   machines and Bots. The server then restarts in normal mode.

Limits (jobs at once, time limits, intervals) are not part of the guided setup; they start at
their defaults and are set under Setup, Loop, **Limits and pacing**.

Later, Setup, Start, **Guided setup** (or **Open in the guided setup** on the Projects, Machines,
Bots and Chief of Staff pages) opens the same steps filled in from the current configuration. It
adds and updates; it never deletes anything, and running work is unaffected. Values left in the
steps without saving are kept in this browser only while the settings stay unchanged; after any
other save they are dropped and the steps show the current settings. A save is refused when the
settings changed while the steps were open: press **Start over from the current configuration**
and make the change again.

## 1b. Projects, Bots and Live Execution

* **Project** (top bar): the repository you are working on. It filters the conversation,
  answers and the panel, and new plans use it by default. **All projects** is an overview.
  The choice is kept in the address, so a link opens the same project.
* **Bots** are durable working identities, for example *Atlas on cleo using Codex or Pi*.
  Say "Ask Atlas to inspect issue 12" and the Chief of Staff uses Atlas's assigned machine and
  preferred harness. Bot instructions are included in its work; per-job worktrees are placed
  under the Bot's own namespace when worktrees are enabled. The existing fleet lock and branch
  protection remain authoritative.
* **Name**: renaming a Bot keeps its old name under **Earlier names**, so saved plans and
  schedules that use the old name still find it. Everything shown (cards, history, the Chief of
  Staff's answers) uses the current name, because the records keep the Bot's fixed id (the
  editor does not change it). Two Bots can never share a name or an earlier name.
* **Deleting a Bot** (pencil, **Delete Bot**): its waiting work moves to a similar Bot (one
  whose machine is on and has the project, with the same harness first, then the same machine,
  then the least busy). Work it has already started is not stopped: it finishes first, so no
  work is lost, and the branch's next step goes to another Bot. The Chief of Staff says in the
  conversation what moved where, and lists saved plans that still name the Bot. If no other
  Bot can take its waiting work, the deletion is refused with that list. Earlier lines and
  histories keep its name, marked "(left the team)".
* **Roles**: the kinds of work a Bot takes on, ticked in its editor; a Bot may hold several.
  Shipped: Fixer, Reviewer, External reviewer (reviews branches it did not work on), DevOps,
  Front-end designer, Business analyst. Each role lists the actions it allows, the task modes
  it works in and the tools it expects on its machine (`data/roles.toml`). A Bot's job prompt
  tells it its roles and what they allow; this guides the Bot, it is not enforced in code. A Bot
  with no role ticked is a Fixer. Add an action or a role in the configuration file
  (`[actions]`, `[roles.<id>]`). The Chief of Staff holds its own pinned role.
* **Model and harness**: in the Bot's editor, tick the harnesses it may use (only its machine's
  harnesses are offered) and give each harness its own model and effort: a GPT model on Codex,
  a Claude model on Claude Code. A job uses the model set for the harness it runs on; a harness
  with none uses its own default. Or ask the Chief of Staff ("put Hazal20m on Claude with
  claude-opus-5-5"): the card names the harness and the model together, and saves the model for
  that harness only. A harness the Bot's machine does not have is refused.
* **Role documents**: Setup, Team and machines, **Roles** lists each role, what it allows and who holds it.
  Each role can have an instruction document (an AGENTS.md or CLAUDE.md style Markdown file,
  written there or uploaded, at most 64 KB). It is stored as `roles/<role>.md` next to the
  configuration file and read fresh for every prompt: every job of a member holding the role,
  and every Chief of Staff turn for its own role, includes it. A change applies from the next
  turn.
* **Role instructions**: a role may carry standing instructions every member holding it
  receives. The Fixer role's: when testing needs a running stack and the task gives no details
  of an existing development environment, deploy a new stack of your own on your own machine;
  never stop, change or reuse a stack already deployed there; choose free ports and a unique
  project name; remove the stack, its volumes and networks after testing.
* **The Chief of Staff** is fixed: its role is always Chief of Staff, it is always on (its
  loop tool cannot be switched off), and it runs inside this service on the machine the
  service is deployed on, so it cannot be moved. It cannot be deleted. Its name, picture,
  personality and standing instructions can be edited.
* **Picture**: press the pencil on the Bot's card in the team panel, then **Upload picture**
  (PNG or JPEG, at most 2 MB and 2048 pixels per side). Pictures are stored privately outside
  the static web tree and served only through authenticated requests. Removing it restores
  the fallback symbol. A Bot keeps its avatar when tasks or harnesses change.
* **Harness picture**: a harness that works without a Bot, such as the GPT review harness, is
  shown on the fleet board with its harness's picture. Upload it under Setup, on the harness's
  entry (Review browser, Review harnesses; or Team and machines, Coding harnesses), with
  **Upload picture**. The same limits apply; deleting the harness deletes its picture.
* **One Chief-of-Staff conversation** (centre): tell the Chief of Staff what needs doing,
  review its proposed workplan, and receive real task results. There are no separate Bot chats.
  The workspace shows human task titles and progress sentences by default, never database ids.
* **Team roster** (left): the Chief of Staff and the Bots, each with its picture, name, role
  and current activity. Every card names where it runs, the harness it uses and its current
  model, for example `Faza3 · codex · gpt-6.1-sol (xhigh)`. A Bot without a model of its own
  shows the model its harness is set to on that machine, read from the harness's own settings
  file (`defaults_file`, `default_model_key`, `default_effort_key` in `[agents.<harness>]`,
  read again every `[dispatch] harness_defaults_refresh_seconds`). The Chief of Staff card also
  lists its tools.
  The ring around a Bot's picture is its state: grey available, green working or just
  finished, amber queued or waiting for approval, red needs attention or unreachable.
  The pencil on a card opens its editor (name, picture, machine, harnesses, model, effort,
  role, personality, instructions); the plus next to "Your team" adds a Bot. The Chief of
  Staff's editor has the same fields as its Setup page: profile, picture, model and effort per
  harness, and Planning (its harness, the harnesses it moves to when limited, and its planning
  instructions). A Bot can be
  deleted from its editor; the Chief of Staff cannot. The same settings are on the Setup
  page under Team and machines.
* **Live work** (right): tasks, queue, attention items and events reported from the coordinator.
  Needs you lists what waits for you: every open question card in the conversation (click it to
  go to the card), a change whose Bot stopped before pushing (its track waits until you say how to
  go on), a Redshift check a Bot deferred (it runs only when you press **Run it**; the sources
  that need this are `owner_confirmed_checks` in `data/loop_prompts.toml`), a branch blocked or
  paused for your answer, a job waiting for
  approval, the service paused, a machine not answering, and a job that failed or was blocked (who, what, on which
  branch, the tool's own reason, how long ago) until a later job of the same kind on that branch
  finishes. **Close** on a failed or blocked job removes it from Needs you, and **Close all** removes
  every one listed; the job and its task keep their state and history, the Chief of Staff's watch
  stops reporting it, and a later failure of the same kind on that branch shows again. Closing does
  not re-run the work. The bell counts the same items.
  Each task is a compact card: its id and name on one line (for example **L05** query log
  access) with its track and its stage (Making, Review, Fix, Merge, Queued, Blocked, Merged), the
  narrator's line beneath it (in full on hover), then the Bot, the time at this stage, the number
  of reviews and the latest review's findings by severity (C, H, M, L; "clean" for none). A change
  a Bot is making from the queue has a card under Working now; it opens the task list. Click a
  branch card (or press Enter on it) for its history: where it is now, its fix cycles, reviews,
  findings raised, fixes pushed, retries and questions; a chart of the findings per review with a
  legend; and every step in order, with each review's findings and each question with its answer
  and who gave it. Branches in the loop starts with the change queue: how many changes wait to be
  made and the next one in each track. Up next shows the next queued change of each track as a
  card with its place in the queue, then how many more are queued (it opens the task list), then
  other work waiting to be picked up.
  **All tasks** opens the task list: one row per task (every change in the queue, being made or
  done, and every branch in a routine), with its track, a one-line status, and one cell per stage
  (make, review, fix, merge). A cell's mark shows the stage's state (filled done, half running,
  dashed waiting, hollow planned, crossed did not finish) with the time it took or has taken so
  far; the review cell adds the number of reviews and the latest review's findings by severity,
  and its tooltip lists each review with its time and findings. Filter by state (Planned, Active,
  Done, Needs you) or by track. Rows needing you come first, then work under way, then the queue in
  its order, then finished work. Click a row of a branch in a routine for its history. The list
  updates every 10 seconds while open.
  **Loop flowchart** draws each routine that is switched on (or still has branches in it) as a
  flowchart, the same picture as the Automation page. A routine that takes changes from the queue
  starts with a "Make the change" step. Each step carries the branches now at it; a step with work
  is outlined. A step that can bring you in shows that route first, in amber ("Needs your
  decision → You", "Deep merge conflict → You", "Question for you → You"). Under the chart, your
  box lists when you are asked, and a Limits table shows the retries, pauses and round limits in
  force (`[flowchart]` in `data/loop_prompts.toml`). The chart follows the panel's refreshes while
  open.
  **Fleet at work** answers who is doing what. The stages stand as stations on one line (Queue,
  Making, In review, Fixing, Merging, Merged), each with its lane count; a station with work
  under way has a moving halo. In review covers the GPT review and the Chief of Staff reading
  it; Merging holds the lanes at the merge step, dashed while they wait for their turn, and the
  lanes merged together in one merge stage stay there until the stage ends; a lane that drops
  out of the stage leaves it at once. A merged lane
  stays under Merged with the time it was merged. Every lane in the loop is on the line. A lane at
  work or waiting for an event (its review, the Chief of Staff, a fixer Bot, a merge) is always
  shown. A waiting lane carries the member it waits for, greyed, with a dashed ring and an
  hourglass mark; point at it for who it waits for, why, and for how long. A fix lane waits for
  "a free fixer Bot" until a Bot takes it. The Chief of Staff sits on every lane of a merge it is
  running. The Queue and Merged stations, the finished lanes in the side panel, the next changes,
  failed jobs, unreachable machines and the finished runs on the Routines page show their first
  cards (Settings, Limits and pacing, "Cards shown in a fleet station or side panel list"; default
  5, 0 shows all). Their **+N more** button opens the rest, and **Show fewer** closes them; an
  opened list stays open while the page refreshes. Under the line the Chief of Staff and every member at work have a
  card: a coloured ring (green making, blue reviewing, gold fixing or coordinating), the lane id
  and the time in the step as one chip, elapsed: HH:MM (every elapsed time in the pages uses
  this format). Idle members share one row. **Open the fleet board** shows the whole
  map: a status strip with the counts, each lane as a token at its station (the latest review
  findings on each token, dashed while a lane waits for its turn) and the whole crew under the line. Each member at work sits on the top
  edge of its lane's card, its ring in the colour of its work; point at it (or focus it with the
  keyboard) for who it is, what it does, for how long, and where it runs. Elapsed times tick in place. Motion stops when the
  system asks for reduced motion.
  The **test machine** figure counts the runs in the test queue; its tooltip names each run, its
  share and where it runs: on cleo when cleo is up, otherwise on the Deploy machine
  (`deploy/cleo/README.md`). A fixer's or a merge's own narrow runs go to the Deploy machine
  on VM 1 while VM 1's disk has at least `DEPLOY_MIN_FREE_GB` free (`NARROW_ON_DEPLOY=1` in
  `test-slot.env`); the loop's test runs after a push and every full run stay on cleo.
  A second strip shows the test infrastructure (when Elkabeer's `.env` sets
  `TESSALLITE_TEST_INFRA_DIR`); point at a tile for its detail:
  **deploy machine** shows what the Deploy machine is doing (idle, building images, or no
  answer), with how full the disk that holds its images is in small print and the containers
  running there in its detail; **test stack** shows the stack made with `test-stack up` (up,
  building and its step, failed and the step, removing, gone, down with the last commit, or none),
  the branch and commit it came from, who started it, the machine it runs on (cleo, or the Deploy
  machine) and the smoke check result; **windows
  excel** shows roshmagicbook (ready, running and the scenario, sign in, offline), the tunnel,
  codex's session, the installed harness and the last install and run with their results. The
  Windows machine is asked again when its record is older than ten minutes
  (`TESSALLITE_WINDOWS_STATUS_SECONDS`), never during a run.
  The board fits the room it has: in a wide side panel it shows each stage's lanes too; in a
  narrow window the stations stack. Drag the bottom-right corner of the board to resize it.
* **Panel widths**: drag the divider between the team panel and the conversation, or between
  the conversation and the activity panel, to make a side panel wider or narrower. The width
  comes from the conversation, which keeps at least 380 pixels. A focused divider also moves
  with the arrow keys; Home or a double click gives the panel its natural width back. The
  widths are remembered in this browser. In narrow windows the panels stack and the dividers
  are hidden. Under
  Branches in the loop a finished branch is marked completed and merged (or completed, for an
  integration branch that passed its review). Clear completed removes the finished branches
  from the panel; nothing is deleted: their histories stay, and the summary still counts the
  branches merged today. A branch that finishes later shows again until the next clearing.
  The Routines link opens the routines, drawn as flows, and the reusable Tools. The large animated network is not
  the default screen. Work statuses reflect actual jobs and evidence rather than sample data.
  Precise timestamps, commit ids, host paths and database references are in Details only.
* **Light or dark mode**: the moon or sun button left of the gear switches it; this browser
  remembers the choice. Until you pick one, the pages follow the system setting.
* **Setup** (the gear, top right): every setting, grouped into Start, Solution, Loop, Review
  browser, Team and machines, and System (section 6). The Routines link in the live panel opens
  Setup, Loop, Routines.
* The ready-made prompts under the box are examples; select one to ask it, or to complete it
  first.

## Universal task tracking

Every action initiated manually, by the Chief of Staff, a Bot, an event, or
a registered Tool is recorded as a task with an owner, execution status,
blocker (if any), completion outcome, evidence and follow-up. Reports are
derived from the recorded work: review cycles, remaining findings, responsible
executor/machine, completed tasks, blockages and next assignments.

The optional per-outcome evidence gates (`required_evidence` on a routine step) can require
structured proof before the routine advances.

**Tasks are the unit of work.** A task is an instruction given to one agent (a Bot, the reviewer
or the Chief of Staff), with what the configuration gives that agent (its rules, the project's
rules, the tools it may use). Commits, review findings, branches and the repository are optional
context: a task carries them when there are any. The agent decides how to do the task and
reports its steps in its own words (document requirements, apply changes, test, deploy, raise a
question, ...); the steps show in the branch's history. The loop only assigns tasks: a routine
step's outcome, or the Chief of Staff's decision, gives the next task to the next agent. One Bot
works one task at a time, whatever it came from; more work at once comes only from more agents.
A Bot whose job you started from the conversation is not given a routine's task until that job
ends.

**A change you ask for is a task.** Tell the Chief of Staff "add a button to the toolbar": it
offers the change as a task (**Start**, **Discard**). A free fixer Bot makes a new branch from the
routine's integration branch (from the base branch when the project has no routine with one),
makes the change, tests it by the project rules, deep-reviews its own work and fixes what it
finds, then pushes it. The branch then enters the routine like any other. Every change and fix
job ends with this self-review (`self_review` in `data/loop_prompts.toml`): the Bot reads its
whole diff against the integration branch, checks it as the reviewer would, fixes every finding
within its task at any severity, and lists what it checked and fixed under SELF-REVIEW: in its
final message. When the Bot stops without pushing (a decision for the owner,
or checks that cannot pass), the Chief of Staff posts the end of its final message in the chat;
say how to go on and the change continues on the same branch. A Bot that finds nothing to
change writes a short record under `work/loop-no-work/` in the repository, commits and pushes it,
so the step ends like any other. Commands to the Chief of Staff (stop the loop, retry, assign a Bot, switch a
routine) are not tasks. The new branch is named by `change_branch` in
`data/loop_prompts.toml`.

The new branch starts with one commit: its scope file, `work/branch-scopes/<branch>.md` (the
branch name with `/` as `-`). It records what the branch is for (your request, word for word),
where it was made from, the Bot, the routine, and the Chief of Staff's full instructions to the
Bot. Every review of the branch is told to read it first, so the reviewer knows the feature or
fix the branch is meant to deliver. The Bot's own commits follow it; a Bot that pushes nothing
still counts as not done. The path, the commit author and the file's wording are in
`[branch_scope]` of `data/loop_prompts.toml`. Continuing a change on an existing branch adds
no second scope file; your later instructions stay with the branch's task and review history.

The task list shows one row per branch, from its newest task; an earlier task on the branch is
its history. A row under **Needs you** says why the branch stopped (the step and its recorded reason)
and what to do. A stopped branch whose change a Bot is continuing is shown as active, in the task list
and the live panel ("<Bot> is continuing the change").

**Many changes at once: the queue.** Give the Chief of Staff the whole list ("queue lanes L05 to
L43 of the plan, by track"): it shows them as one card (**Queue**, **Discard**), each with its
branch and track. After **Queue**, each change waits in the Tasks list as QUEUED and the loop
starts them by itself (`change_requests.queue` and `advance`):

- in the order given, one per track at a time: the next change of a track starts once the
  previous one has converged (its run waits for, or is in, the merge step) or is merged. Merges
  go one at a time and do not hold the fixers up; a change a merge sends back to a fixer holds
  its track again. Changes without a track have one each;
- never more being made or fixed at once than the routine's `max_fixers` (every fixer Bot when it
  is not set; a converged change waiting for its merge does not count), and
  only when a fixer Bot is free (one with no job running or waiting for it), so lanes started
  together go to different Bots and the machines are not overloaded;
- each branch is made from the integration branch as it is when its change starts, so it
  includes everything merged before it;
- only while the routine is switched on: switch it off to stop new starts.

**A queued lane stays queued until it enters the loop; a lane is never dropped.** When a lane's first
change ends without a push, the lane is never dropped (`change_requests.follow`, `[lane_queue]` in
`data/loop_prompts.toml`):

- unfinished work the fixer left (files beyond the decisions file and the scope file) is pushed to
  the lane's branch by the Chief of Staff, on the commit the job started from, with what happened
  and the fixer's final message in the commit message. The next attempt goes on from it;
- a provider limit puts the lane back in the queue at its place; it starts once a harness is free;
- another fault (the tool failed, the lane could not start) puts it back after `retry_after_seconds`,
  and its track waits with it. After `start_faults_max` faults in a row it waits for you on a card:
  **Try again** (back in the queue at its place) or **Move the lane to the end of the queue**;
- a fixer that stopped on purpose (a question or a decision) or a job you stopped leaves the lane
  waiting for you on a card: **Go on as the fixer recommends**, **Move the lane to the end of the queue**,
  or answer in your own words and the Chief of Staff goes on with the lane as you say.

A waiting lane holds only its own track. To let the others go first, tell the Chief of Staff
("move lane X to the end of the queue"); a lane in the loop goes there from its own card. A pushed change that cannot
enter its routine yet stays open and is tried again on every pass.

**Running something after the queue: stages and a full review.** Say what should wait ("a full
review of integration-work after the current queue, then the phase 3 lanes"). The Chief of Staff
marks the first item that waits with `after_queue`; the card shows it as "after everything
queued before it". That item, and the items listed after it, start only when every change queued
before it has merged. A change that failed, could not start or waits for your answer does not
hold the next stage back: it and the changes queued behind it on its track wait until you or the
Chief of Staff deal with it, and the next stage starts without them. A second marked item further
down the list opens the next stage. A change queued again without the mark keeps its stage; a new
change without it joins the last stage. A change queued again whose branch already holds an
earlier attempt's commits goes on from that branch; a branch that holds only its scope commit is
made again from the integration branch.

A queue item of kind `review` is a full review of the routine's integration branch (`queue_review.py`).
It makes no branch and takes no fixer. When its turn comes and the integration branch has no
review or merge of its own running, a new run of the integration branch starts at its review step
and covers the whole branch from where it left the base branch, not only the lanes merged since
it was last trusted. The routine then fixes and reviews it as usual until it is trusted; every
round of that run covers the whole branch. The task list shows the item as "full review of the
whole branch" while it runs. Changes queued after it start once it is trusted.

A change counts as pushed only when its branch on the remote is at the Bot's last commit; a Bot
that keeps its work local (for example because its checks fail) leaves the change stopped, and its
work is saved. When a lane change stopped, tell the Chief of Staff how it should go on ("fix report
compatibility on L12, keep the access restrictions"): the lane's own change starts again at once on
its branch, with your instruction and the saved work, and keeps its track. A lane request never
becomes a general plan.

A branch already started by hand can be listed with its track; it keeps its task and holds the
track. A change whose fixer stops on a provider limit (a usage or rate limit) goes back to the
queue with its place and track: no queued change starts while every fixer's harness is limited,
and it starts again once the limit ends, on a branch made again from the integration branch as it
is then. A change that fails for any other reason, or whose run is blocked, keeps holding its
track, and the Chief of Staff says that the later changes of that track wait. A change that
failed or could not start (for example its branch already exists) can be queued again: list it
again in a lane queue, and it starts on a fresh branch when its first attempt pushed nothing.

## 1c. The automation loop (scenarios)

A routine (scenario) is a flow you configure: each step gives one task to a tool or the
fixer Bots, and each outcome leads to the next step or ends the routine.

**Building a routine.** Describe it to the Chief of Staff, for example "build a routine that
reviews every branch I add, fixes HIGH findings and merges the rest into integration-work".
It asks a few questions until it knows the project, the steps, where each outcome leads and
the rules, then shows the routine as a drawn flow with **Save**, **Change** and **Discard**.
Nothing is saved until you press Save; a saved routine is switched off until you switch it on
(Routines panel) or ask the Chief of Staff to. To change a routine, say what should change.
Ask to see a routine ("show me the tessallite bot loop") and the Chief of Staff draws it as
saved now.

**Changing settings from the conversation.** Ask the Chief of Staff for a change ("let the
reviewer take two branches at once", "make the first step of the bot loop a Chief of Staff
decision", "give Mira the opus model"). It shows each change as before and after with **Save**
and **Discard**; nothing changes until you press Save. A change that would break the settings is
refused with the reason, and every save keeps a backup. Work assigned after the save uses the new
settings; work already running keeps what it started with. The web token, folders, secrets and
the harnesses' environment stay yours, in Settings (`data/chief_settings.toml`). Saving a table
rewrites it, so comments inside that table are not kept.

A routine need not contain a review. A Chief of Staff step reads the branch's latest review
while no fix has been pushed to the branch since (also from an earlier run of the routine), and
the routine's rules then hold it to that review's findings; with no such review it decides by
the step's task. A merge takes the branch as the run last saw it and stops when another lane
pushed to the branch since; the routine then starts again for the new work.

**The Automation page** draws each routine as boxes and labelled arrows. Select a box to edit
its task, who does it and where each outcome leads; with no box selected the side panel holds
the routine's settings (projects, first step, integration branch, and under Advanced the
number of Bots fixing at once and the rules as JSON). **Add step** adds a box; **Save**
checks the routine exactly as the configuration file is checked and refuses a broken one with
the reason; **Discard changes** goes back to the saved routine.

1. Push a task branch.
2. Tell the Chief of Staff `add branch <name> to the loop`. The branch is queued at the commit
   the remote shows now.
3. Make sure the routine's switch is on (Routines panel in the workspace, or ask the Chief of
   Staff). A switched-off routine keeps its queue and starts nothing.
4. At its turn the loop runs the routine: for example GPT reviews the branch, the Chief of
   Staff reads the report and decides, a free fixer Bot fixes, self-reviews, commits and
   pushes, and the branch is reviewed again until it converges; then the Chief of Staff merges
   it into the scenario's integration branch (see "The Chief of Staff attends every merge").
   Only a Bot holding a role that addresses findings (Fixer) is given a fix; a reviewer or
   business analyst never is. Before it fixes a lane, the fixer merges the integration branch's
   latest work into the lane (never a rebase), so the lane is fixed and tested against current
   code rather than the copy it was started from (owner, 15 Dec 2026).
5. After a merge, the integration branch is untrusted: it is reviewed first, and nothing else
   merges into it until the Chief of Staff marks it trusted. Which findings stop trust is the
   routine's policy: with `trusted` among `approving_outcomes`, only CRITICAL and HIGH findings
   stop it; with `trusted` among `clean_outcomes`, any finding stops it. A routine whose
   integration assessment declares `converging` (the Tessallite loops) trusts it only once it
   has converged (see "The integration branch converges before it is trusted").
   Each integration review covers everything that arrived since the branch was last trusted.
6. Every review covers the whole change (owner, 21 Nov 2026): a branch from where it left the
   integration branch, the integration branch from its last trusted point. After a fix round the
   reviewer also gets the previous report, cleared of its step lines, and reports again any
   finding the fix did not remove or made worse elsewhere. Each review is told what the branch is
   meant to do (the change it was queued or started with) and is asked to follow the change to
   its callers and consumers in other services and clients, and to check it still fits what the
   integration branch already holds. The fixers and the Chief of Staff's step decisions get the
   same goal. A pasted diff (`review_by = "diff"`) must stay within `max_diff_chars`. A step that succeeds has all its
   attempts again the next time the run reaches it.
7. A product finding outside the branch's task (the code it names came from another group's
   work) is registered in the issue tracker as outside the branch. A small one the fixer fixes
   too; otherwise it stays in the tracker and the fixer names it on an `OUT_OF_SCOPE:` line.
   The next review is told those findings are kept in the tracker and does not count them
   against the branch again, unless the branch's new commits made one worse. A CI, test or
   test-fixture problem is never out of scope: the fixer fixes it on the spot (owner, 29 Oct).
8. Each fixer ends with its normal session handout (`HANDOUT:`), with all the usual detail:
   goal, what was done and how it was proved, what was tried and failed, current state, what
   it left in the tracker, blockers, next steps, key files. The next fixer of the branch gets
   the whole handout, not the previous fixer's context, and is told to trust it: not to verify
   again what it records or explore again what it mapped, so it starts where the last one
   stopped (`handout_chars`, default 40000, only bounds a runaway message).

**Findings go to the issue tracker when the review is read.** When a project names its Issue
Hub project (`issue_hub_project`, and `issue_hub_repository` when it differs; Setup,
Projects), the loop registers every finding of every review, branch and integration alike, as
soon as it reads the report, before the Chief of Staff decides. This includes MEDIUM and LOW
findings on a branch that is approved and merges with them. Each record carries the severity,
the file and line, the branch, the review plan and the commit, a tag with the branch name and
`loop-review`, and an "Issue explanation" section. The fixer that takes the branch is given the
record IDs and updates those records instead of registering the findings again. A finding that
a later review reports again (same file and title) keeps its record. The Hub is reached through
its own client (`issue_hub_command`, default `issue`; give the full path when it is not on the
service's PATH), which keeps the Hub address and token in its own configuration. When the Hub
cannot be reached the review still counts; the failure is recorded as a
`hub_registration_failed` event, and `tessallite-bot hub-sync` registers the findings of the
latest review of every open run later (running it twice creates nothing new). The record
template is `[issue_hub]` in `data/loop_prompts.toml`.

**How the Chief of Staff decides a loop step.** Each decision gets a case file with the review
report: what the branch is meant to do (for the integration branch, the goals of the lanes merged
into it since it was last trusted), every review of the branch with its counts, the findings that
earlier reviews also reported, the earlier decisions and notes, the fixers' questions and the
answers, your answers for this branch and your latest answers elsewhere in the project, and your
latest messages to the Chief. Besides the step's outcomes the Chief may:

- send the branch to a fixer with a **note** on which findings matter and why; the fixer gets it;
- **set aside** MEDIUM or LOW findings that are outside the lane, with the reason; they stay in
  the issue tracker and the next review does not count them;
- **ask you now**, the first time a finding needs your decision (product behaviour, a security
  contract, the governing documents or the plan, or a finding the reviewer marked as yours);
- **stop the lane** when it cannot reach its goal as written.

Asking and stopping post a card the Chief wrote; your choice goes back to the same decision, and
an option may waive named findings or end the lane. You are asked at most once per review. Only
you waive a CRITICAL or HIGH finding: software never merges a branch with one open that you have
not waived, and refuses a Chief's set-aside of one. When a CRITICAL or HIGH finding appears in
three reviews in a row (`backstop_reviews` in `[case_file]`) and the Chief decides another fix
without a new note, you get the card instead: fix again, waive those findings, or end the lane.
Wording and sizes: `[case_file]` and `decision` in `data/loop_prompts.toml`.

**Merging ready branches together.** With `merge_in_batches = true` in a routine's policy (the
Tessallite loop has it: owner, 24 Nov 2026), a converged branch does not merge straight into the
integration branch. Its merge step merges it into the batch branch, named after the integration
branch with `-batch` added (`batch_branch_suffix` in `data/loop_prompts.toml`), for example
`integration-work-batch`. This happens whatever state the integration branch is in, so branches
keep joining while the integration branch is still under review or fix. The batch branch is
created from the integration branch's tip, and the Chief of Staff attends each merge into it as
before (conflicts, your decisions, focused tests).

**Tests in the fix cycle.** A fixer runs the narrow tests of its change before it pushes: the tests
of the code it changed, of its direct callers and consumers, and the tests it added (owner, 14 Dec
2026). It runs them through the project's CI runner on the test queue, with the command the
project rules give for focused tests, and pushes only when they pass. It names them on TESTS lines
of its final message and writes `TESTS-RUN: passed`. A temporary test it does not commit goes in
its final message as a `lane-test` block. When the test queue could not run its tests, it writes
`TESTS-RUN: not run - <why>`, and the loop runs them after the push.

When a change can reasonably make a whole service or other services fail, the fixer also
requests a wider run on a `WIDER-TESTS` line: the CI jobs whose whole suites must run. Each suite
takes one of the test machine's places, so other fixes and merges go on beside it. The fixer asks
for `gate`, the project's full gate, only for a database migration or a build or dependency
change: the gate takes the whole test machine for about 23 minutes and every other fix and merge
waits for it. The fixer does not run the wider run itself. A run can take longer on the test
machine than the 15 minutes the project allows on its own CI machine: when that time is the only
failure, the run counts as passed and its report shows the time.

The loop runs the wider run, and any narrow tests the fixer could not run, as soon as the push
arrives. It does this through the project's CI runner, also while the reviewer works on another
branch, and the branch then waits for the reviewer with its tests passed. It does not run again
the tests the fixer ran. When the tests pass, the review follows and is told who ran which tests.
When they fail, the failure goes back to a fixer as one HIGH finding with its log, without a
review, so no review is spent on a change whose tests fail. A change only to documentation, help
pages or plain configuration names no tests and goes straight to review.

**Going on after a limit.** When a fix stops on a usage or session limit, or runs out of time, its
unfinished changes are saved and applied to the next attempt's worktree. With Claude Code, the
next attempt also continues the earlier conversation (`--resume`) when it runs on the same Bot:
the loop gives the retry to that Bot when it is free, and the Bot is told only how to go on.

**Merge stages.** When the Chief of Staff starts a merge into the batch branch, it takes the
branches waiting at the merge step at that moment, up to eight (`merge_stage_lanes` in
`data/loop_prompts.toml`; the rest wait for the next stage), and merges them together as one stage:
one after another in one worktree. After the Chief of Staff merges a branch, software runs the whole test
suite of every service the branch changes (`merge_suite_paths` in `data/loop_prompts.toml`) on
the merged commit; a failure that the batch branch's tip has too does not count, nor does a suite
that passes and only takes longer than the project's time budget. Two or more
suites run together, side by side, in one run on the whole test machine, as the full gate runs its
jobs; the merge's runs, its checks on the batch branch's tip included, go ahead of every other
waiting test run. When the suites
pass, the branch is pushed to the batch branch before the next one merges. When they fail, the
branch is not merged: it goes back to a fixer with the failing tests as its report, and the
others go on. When the suites cannot run at all, the branch waits unmerged for the next stage.
One stage gate on the combined result runs at the end; when it fails, the merged branches stay
and one HIGH record is registered on the integration branch. A branch that needs your decision
or whose branch moved drops out of the stage alone. A branch that drops out (its suites failed or
could not run, it needs your decision, its branch moved) moves on at once, while the stage goes
on: to its fixer, to you, or back to the merge step for a later stage. Before, it waited for the
whole stage to end (21 Dec 2026: lanes whose suites failed in the first hour of a 25-lane stage
waited all day). The branches pushed in the stage wait for its gate. Branches that become ready
during a stage form the next stage, on top of the batch.

The batch lands after each merge stage, when the integration branch is trusted at its tip, and
before the next stage starts. Branches still waiting at the merge step, and merges that wait for
you, do not hold it: they join the next batch. Landing is one
step: a fast-forward of the integration branch when it did not move since the batch was cut, or
otherwise one merge the Chief attends (only conflicts with the integration fixes made meanwhile).
The batch branch is then deleted and one integration review covers every branch of the batch,
from the last trusted commit; their open findings follow them (`batch_branches`). The landing
closes the records pending verification of each landed branch and of the batch branch's own fix
rounds. While a batch
lands no branch merges into the batch branch; the next ones start a new batch. A landing that only
waits in the queue for the integration branch's trust does not hold branches back: they keep
joining the batch, and the landing takes the batch's newest state. Without the
setting, each branch merges into the integration branch and is reviewed before the next.

**Changing a routine reaches its open runs.** When a routine's saved definition changes, the
branches already in it follow the new steps and outcomes from their next step on. A branch
whose current step the change removed keeps the routine it started with. Tool contracts already
pinned to a run stay as they were.

**The Chief of Staff attends every merge.** A merge into the integration branch is never left
to software alone. Software starts the merge of the converged commit in a worktree of its own
on the controller and does not commit it; the Chief of Staff (`[planner] agent`, then
`[planner] fallback_agents`) works in that worktree in code mode:

- It classifies every conflicted file, and every file both sides changed. *Straightforward*:
  both sides add independent content (index or list entries, imports, translations,
  documentation, a generated file such as a checksum manifest, which it regenerates).
  *Deep*: the two sides change the same logic in different ways, one deletes what the other
  changes, migration order, or anything it is not sure of.
- A straightforward conflict it resolves, keeping both sides, stages, and tests with the
  focused tests of the resolved files. The merge is then committed and pushed without a new
  review of the branch.
- It does the merge as an engineer asked to do it would (owner, 29 Oct): when the merged
  result needs another file added or changed to be correct (a migration that joins two
  migration heads, a regenerated generated file, a test the combination breaks), it makes the
  change and names the file with why.
- The merge is followed as a task: as it finishes each step (reading the conflicts, resolving
  a file, running the focused tests) the Chief writes a `STEP` line to the merge's progress
  file. In the chat the Chief says what the merge has done and where it is from those steps,
  not from raw log lines, and when the merge ends its steps are recorded on the merge step's
  task, as a review's or a fix's are.
- Before committing, software checks the work: no unmerged file and no conflict marker is
  left, no file outside the conflicted ones changed unless the Chief named it, nothing was
  left unstaged, and the focused tests passed. A failure that also happens on the integration
  branch without the merge does not count: the Chief proves it on the commit it merges into,
  keeps it in the issue tracker and does not fix it in the merge (owner, 30 Oct). The merge
  commits and pushes itself; the Chief never takes it over from the conversation. A merge call
  that fails (a provider refusal such as "model at capacity", a timeout, an unreadable answer)
  keeps every file the Chief had resolved and staged; the next attempt restores them (owner,
  30 Oct). The Chief and the Bots run on Codex, and on the Antigravity CLI while Codex is at its
  usage limit (`[planner] fallback_agents = ["agy"]`, each Bot's `allowed_harnesses =
  ["codex", "agy"]`; owner, 1 Dec 2026, replacing Codex only of 30 Oct). Reviews stay on GPT.
- The Chief of Staff may answer a waiting question itself when the constitution, the ways of work or
  one of your recorded answers settles it. It names that source, and the answer is marked as its
  decision, not yours, in the chat and on the Questions page. When no source covers the question, or
  its answers did not settle the lane twice in a row, the question stays with you.
- Every question the loop asks you comes as a plain, stand-alone card (owner, 30 Oct): the
  decision as one sentence, what is happening, why it matters, what it means for users, each
  choice with its impact and cost, and the Chief's recommendation. A Bot's question is written
  by the Chief from the Bot's message; a card the software builds (a merge to confirm, files that
  contradict, a branch that did not converge) is rewritten by the Chief with the same buttons.
  No file names, ids, links or the Bot's own reasoning, and no reference to earlier answers or
  earlier work (owner, 24 Nov 2026): what still holds is stated as a fact about the product now.
  The full notes stay in the branch's history. When the Chief cannot write it, the earlier card is shown (`[owner_card]` and
  `owner_card_writer` in `data/loop_prompts.toml`).
- A merge waiting for you can also be decided in the chat in your own words ("for group 34, use
  integration-work's statistics source and keep the rest"). The merge resumes at once (no
  confirmation card), and the Chief quotes your decision back; the merge follows it in its own worktree (owner, 30 Oct). When a check fails, the Chief gets the problem
  back in the same worktree and fixes it (up to `merge_repair_rounds`, default 2). What is left
  after that reaches you without blocking the work (owner, 29 Oct): a judgement call (a file
  changed beyond the conflicts, tests that did not all pass, a file that differs from the side
  you chose) comes as a confirmation card with Elkabeer's view: commit the merge as it left it,
  ask it to change it first, or send the branch back. Its work is saved, so "commit" commits
  exactly that. A mechanical fault (a file still unmerged, a conflict marker) comes as a card
  naming the problem. Nothing is merged until you choose.
- A branch that changes one of your documents is not merged, and Elkabeer does not start the
  merge (owner, 22 Nov 2026). Your documents are the path patterns in the project's
  `owner_documents` setting (Setup, Projects): for the Tessallite project the constitution, the
  rules of engagement, the agent instructions, recorded decisions and questions, and the plans.
  Only files the branch itself changed count, never the integration branch's own commits, and
  only when the merge would change their text on the integration branch: a change already there
  word for word does not ask (owner, 10 Dec 2026). One
  card lists the files; choose one of: undo these changes on the branch and keep the rest (a
  fixer restores the files, then only that change is reviewed), allow them and merge (for that
  commit only: a later commit on the branch is asked about again), or send the branch back with
  a change you describe.
- A deep conflict it reconciles too (owner, 29 Oct): for each deep file it writes a result
  that keeps what both sides meant, and the focused tests of every file it rewrote must pass;
  the same checks apply, and the integration branch's review after the merge checks the
  result. `chief_reconciles_deep = false` in `data/loop_prompts.toml` sends every deep file to
  you instead.
- When two sides seem to contradict, it decides from the project's own rules first (its
  constitution, governing documents and answered decisions), follows them, and names the rule
  it used. Only a file those rules do not settle reaches you; every other file it resolved stays
  resolved while you decide, and the next attempt starts from them (unless either branch moved
  meanwhile). Notes on the card describe each side in plain product language.
- Only when both sides cannot hold together does it ask you: one decision card per branch,
  listing every such file with what each side does. Choose one of:
  - **Ask the Chief of Staff to try reconciling both sides again**.
  - **Keep the branch's version of every file**, or **the integration branch's**: the Chief of
    Staff completes the merge with those versions.
  - **Send the branch back for a change**: describe the change in a reply on the card or in the
    chat. The card stays open until the change goes to a fixer, so its other choices remain
    available. A fixer then makes only that change (the merge step's `change_requested` outcome),
    only the change is reviewed, and the branch goes back to the merge.

A branch waiting for you at its merge always has an open card. When its card closes while the
branch still waits (closed by hand, or answered in words that did not decide it), the same card is
posted again.

A converged branch is never given a full review again. When it moved after its review (someone
pushed), only the new commits are reviewed. The prompt is `chief_merge` in
`data/loop_prompts.toml`; the card texts are `[merge_owner]` there.

**The integration branch converges before it is trusted.** After a merge the integration branch
is reviewed. Its fixer is given every open tracker record it carries: the merged branches' open
MEDIUM and LOW records, and the integration branch's own earlier and new records. The
integration branch is trusted, and merges continue, only when its review has no CRITICAL, HIGH,
MEDIUM or LOW finding and every carried record is closed. Until then the trust decision becomes
`converging` (a fix round, `fix_integration` in the Tessallite loops) and merges wait. A tracker
that cannot be reached counts as not converged. The fix rounds have no cap: the loop does not
stop to ask whether to trust the branch as it is.
A record that only a test machine (the project's full gate, real Excel or Power BI, a Windows
deployment) or the owner can verify is a deferred check: the fixer tags it `deferred-check`
(`deferred_check_tag`), it stays open in the tracker and on the DEFERRED-CHECKS line, and it does
not hold the integration branch.

Looping lanes: when every place under the fixer cap is taken and a queued lane waits, a lane that
has gone round fix and review `yield_after_fix_rounds` times (5) without converging gives up its
place. It goes to the end of its queue group (the CRITICAL/HIGH lanes queued at the front, or the
end of its stage), marked `looping` on the board, and keeps its branch and findings. When its turn
comes it goes on from its fix step. This is not a round cap, and the integration branch never
yields. The chat raises an alert that the lane exceeded the maximum review rounds, with its
history: what worked (findings closed), what was tried (the Chief's instruction and the fixer's
push each round) and what still fails (open findings, most recurring first). The same history
goes into the lane's next fix instructions, so the fixer does not repeat a failed approach. A lane waiting for your answer at its merge holds no place either.

Reviews: the reviewer cannot reach the issue tracker, so it reviews against the goal's root
cause, issue list and acceptance; the Chief of Staff checks the records. A review that answers
BLOCKED is unreadable, whatever counts follow it, and is tried again. Agents that may write to a
branch are told the repository's owner-document patterns (`owner_documents`) and never touch
those files.

The Chief of Staff and the review service remain tools, not fixer Bots. Their recorded
activities appear in the live work panel; fixer Bots retain their personalities and avatars
in the team roster. A step that fails to start waits `retry_after_seconds` (10 minutes by
default) before it is tried again.

A fixer that stops on a provider error (the model at capacity, a rate limit, a usage limit)
did nothing wrong. Such a failure does not use one of the step's `max_attempts`: it waits
`transient_retry_after_seconds` (30 minutes by default) and is retried up to
`max_transient_attempts` times. Its unfinished work is saved as `wip.patch` in the job folder,
and the next attempt starts with those changes applied, uncommitted, on any machine and any
harness. When the branch moved on between the attempts, the changes are merged onto its new
commit: a file that conflicts is left with git's conflict marks, unmerged, and the fixer is told to
settle it first; the patch itself is also in the job's scratch folder (`earlier-work.patch`). The
decisions file the worker writes into every worktree counts as work only once the job changed it,
so an attempt refused before it did anything saves nothing, and the run goes on carrying the
earlier attempt's work. A fix that reaches its harness's `timeout_seconds` uses a normal
attempt, but its saved work is handed on in the same way. Time the fix's tests spend waiting in
the test queue does not count against `timeout_seconds`. The job's result shows that time as
`test_wait_seconds`. The patterns that mark a provider error are
`transient_agent_errors` in `data/loop_prompts.toml`.

Fixers address every review finding within the branch's task, whatever its severity: CRITICAL
and HIGH first. MEDIUM and LOW findings do not block a merge, but they are fixed too. A finding
outside the branch's task is recorded in the issue tracker as out of scope for the branch, with
the reason, instead of being fixed there.

A fix job is also given the open tracker records near its work: earlier records of its own
branch, and records of branches already merged (and of the integration branch) in the folders its
findings touch. The fixer addresses those within its task, as it would an issue it finds while
working, and updates their records (`max_nearby_records` in `data/loop_prompts.toml`).

A fixer marks the records it fixed as fixed, pending verification; the loop closes them when the
fix is verified (owner, 22 Nov 2026): a lane's records when the lane merges (its review converged
and the merge gate passed), the integration branch's when its review passes and it is trusted
(also when it is trusted with records parked for your answer; not when you trust it as it is after
the fix rounds, since its review did not pass).
Each record gets the merge or review commit as evidence (`[issue_hub]` `pending_status`,
`closed_note` in `data/loop_prompts.toml`); the closing is recorded as a `hub_records_closed`
event.

Fixers run focused tests: the tests of the code they changed and of its direct callers and
consumers. A full suite or whole CI job runs only when the change carries a risk focused tests
cannot cover (a shared module, a migration or schema change, a security, tenant or row-security
boundary, configuration, build or dependency changes, or a change across several services), and
the fixer names that risk in its report. A failure is shown to be on the base commit by running
only the failing tests there. A fixer may write tests to prove its fix; it keeps the leanest and
fastest form of one in the permanent suite only when the feature can practically regress after
the fix is applied, and it names the commands it ran and how they ended. Before a merge the Chief
of Staff assesses the branch's work and runs the project's full gate on the merged result when
the work can affect other areas (a shared contract or schema, security, persistence or
migrations, a core engine, more than one service); otherwise the focused tests are enough. The
rule is the fixer role's standing instructions (`data/roles.toml`) and the fix and merge prompts
(`data/loop_prompts.toml`); a project's own rules for fixers may say how to select tests.

Every job works in its own worktree, removed when the job ends, whatever its outcome: a writing
job's unfinished work is saved as a patch in the job folder first. A worktree is kept only when
saving its work failed, and is swept after `kept_worktree_hours`.

A fixer that pushed its fix and then ran out of time while still checking has done its job:
the loop sends the pushed commit to review, provided it is the fixer's own commit and builds on
the reviewed one. Files it changed after the push are listed in the step's evidence.

A run whose fix ran out of time on its last attempt stops with that attempt's saved work. To try
again, tell the Chief of Staff `add branch <name> to the loop`: the run resumes at the fix step
with fresh attempts and the saved work applied, instead of starting over with a review.

A merge works the same way. A merge attempt that fails or runs out of time keeps the files the
Chief of Staff resolved, and the next attempt starts from them. It keeps each file whose content
on the batch branch has not changed since then, even when other lanes have been merged in the
meantime; a file that another lane changed is resolved again. A merge stopped after its last
attempt resumes at the merge step, with fresh attempts and its resolved files, when its branch is
added to the loop again.

A harness that runs out of time is stopped together with every command it started, such as a
test request waiting for the test machine: they are asked to stop, and after
`job_process_grace_seconds` whatever is left is ended.

A harness refused for a provider reason is not used on that machine until the limit ends (the
time the provider names, else `provider_limit_hold_seconds`). Meanwhile:

- a fix goes to the Bot's next harness in its `allowed_harnesses` (for example Claude when Codex
  is out of usage), and the step is offered again after `harness_switch_retry_seconds` without
  using an attempt; a Bot with a free harness is chosen before one without. A Bot that allows one
  harness keeps it;
- the Chief of Staff's calls (decisions, answers to fixers, the conversation, plan reading) go
  to `[planner] fallback_agents`, in order, and the refused call is asked again there.

Only when every harness is limited does a step wait for the limit, as below.

A provider error that says when the limit ends (Codex: "You've hit your usage limit ... try
again at Nov 2nd, 2026 6:04 AM."; Claude Code: "You've hit your 5-hour limit · resets 5pm (UTC)",
or the session, weekly, Opus or Sonnet limit) holds the run until that time instead of retrying every 30
minutes, and does not use a retry; the hold is kept on the run, so a restart does not try earlier.
The hold stops only the harness that refused: a held fix is taken as soon as a Bot has a harness
no limit holds, and a held Chief of Staff step as soon as one of its harnesses is free. When the
limit has ended early (credits added, the account reset), tell the Chief of Staff, for example
"the limit has reset, retry the held branches": it lists them on a card, and **Retry now**
offers them again at once.
The Chief of Staff's decisions get the same treatment: a refused decision is a provider error,
not a failed attempt. While the Chief of Staff's model is unavailable, a decision the routine's
rules settle on their own is taken by them and recorded as "decided by the routine's rules":
blocking findings go to the fixers, and a review without them is approved (or, for the
integration branch, trusted) when the step offers that outcome. A decision that needs judgment,
such as a waiver, waits for the Chief of Staff (`policy_decides_when_chief_unavailable`). The time formats read are `retry_at_formats` in `data/loop_prompts.toml`.

A fixer that finishes without pushing (it stopped to ask, for example whether to widen its
scope) is not a failed attempt. Its work is saved, and the Chief of Staff answers its question from
the project's constitution and architecture documents; the next attempt gets the answer and the
work. When the Chief of Staff cannot answer with high confidence, or the answer would change the
product, the architecture or the ways of work, a decision card in the conversation asks you, and
the branch waits for your choice (`fixer_question_chars`, `max_fixer_questions` in
`data/loop_prompts.toml`).

The Chief of Staff passes a question on only when it understands it. It first reads what the
lane is for and what the fixer changed, and writes down what the fixer asks and the facts it
verified. When the question is unclear or nothing could be verified, the fixer is told to ask
again with what it found, where, and the options (`fixer_question_unclear`), and you are not
asked. Every card follows one set of rules (`card_rules`): the question, two or three sentences
of facts, the exact thing decided (a change to one of your documents is quoted as it reads now
and as it would read), the options with what each changes, and the recommendation, in about 150
words. A card for a branch that changes one of your documents also shows the change itself
below the card (`owner_documents_changes`, cut at `owner_documents_diff_chars`).

After `max_fixer_questions` questions in one pass through the fix step, every further question
of that pass comes to you. The count starts again when the step completes, so each later
review-and-fix cycle has its questions for the Chief of Staff again. The Chief of Staff knows how
many attempts of the pass have already ended without a push. When a fixer reports that it cannot
meet a condition an earlier answer set (an input it cannot get, evidence that does not exist),
the Chief of Staff does not repeat that answer: its card says the condition cannot be met and
offers ways to end the hold. When a fixer needs a live system it cannot reach, the Chief of Staff
first looks for a test container in the project's governing files. Without one, or when only the
coordinator can run the check (real Excel and Power BI run on another machine), the check goes in
the fixer's DEFERRED-CHECKS line and does not hold the branch.

The Chief of Staff reads the project's rules and code at the current tip of the routine's
integration branch (for Tessallite, `integration-work`), in a copy kept in
`<local_work_dir>/rules/<project>` and moved to each new tip. This applies to its answers to
fixers, the owner cards it writes and the conversation. A rule merged or pushed to the
integration branch reaches the Chief at once, also for lanes cut before it; the lane branches
need no copy of it.

A question on the integration branch does not hold the merges (owner, 21 Nov 2026,
`park_integration_questions`). Its open findings are parked: the Chief of Staff says which
tracker records, the integration branch is trusted at its current commit with them carried, and
finished branches keep merging, each with its review. Parked records do not stop the integration
branch from converging while they wait. Your answer, on the same card, starts their fix on the
integration branch as it is then; when the integration branch is already under review or fix, its
next fix gets your answer. A question is parked only when its records are in the tracker and the
integration branch has not moved since the fixer started; otherwise it waits as above. The waiting
questions the Chief of Staff lists include parked ones.

Some documents are yours alone (owner, 29 Oct): the project's constitution and governing rules,
recorded decisions and answered questions, and plans or specifications for work not yet built.
A reviewer judges a plan as a plan (does it agree with the constitution, the decisions and the
code it will change), never as if its work were already delivered. A fixer never changes these
documents: when a finding could only be resolved by changing one, the fixer pushes nothing and
asks, and the Chief of Staff always passes that question to you.

Branches that have already spent fix cycles in the loop are served before new ones. The priority
is the number of fixes pushed after a review, and it starts again every
`priority_reset_after_cycles` cycles (5), so no branch holds the lead for ever. The integration
branch always goes first. A branch that has waited at its step longer than
`max_queue_wait_minutes` (90) goes next, the longest-waiting first, whatever its cycles, so a new
branch is not held back for ever by branches with more fix rounds.

When an agent ends, the worker stops every process it started, including ones it detached
with `setsid`, and removes the Docker containers that started during the job and mount the
job's own folder (`[worker] stop_job_processes`, `remove_job_containers`). A failed job's
worktree is removed once its work is saved in `wip.patch`; it is kept only when the work
could not be saved (for example larger than `[worker] wip_patch_max_bytes`). A step whose job
never reached its machine (the task could not be delivered, the worker could not start, the
machine did not answer; `machine_errors` in `data/loop_prompts.toml`) does not use one of the
branch's attempts or provider-error retries: it is the machine's fault, and the step is offered
again after `machine_retry_after_seconds` (300), to any free member. A machine that fails to
receive `machine_fault_limit` (3) jobs in a row is set aside for `machine_set_aside_seconds`
(15 minutes): its Bots get no fixes meanwhile, their work goes to the other machines, and the
Chief of Staff tells you once. A finished job's worktree is removed even when files are left in
it beyond its last commit (test output, uncommitted edits): they are saved first as
`wip.patch` in the job folder (`leftover_wip` in its result). When a test container wrote files
as root into the worktree, git cannot delete them and keeps its record of the worktree; with
`[worker] leftover_cleanup_image` set (for example `alpine:3.20`) the worker removes the folder
through that image and git's record with it. A worktree kept for unsaved work (larger than
`wip_patch_max_bytes`) or left by a crash is removed at the next job on that machine once it is
`[worker] kept_worktree_hours` (48) old.

Each job with a worktree has a scratch folder of its own, `scratch/<plan>_<job>` next to the
job worktrees: the agent is told its path, `TMPDIR` points to its `tmp` folder, and it is removed
when the job ends, whatever the outcome (root-owned files through `leftover_cleanup_image`).
Anything in `scratch` older than `kept_worktree_hours` is swept at the next job. Before, every
Bot shared one `../scratch` folder that nothing emptied (42 GB on cleo by 28 Oct). The text the
agent gets is `[workspace] scratch_note` in `data/roles.toml`.

Finished work does not stay for ever. Once a day the controller removes the folder of every
finished plan (its instructions, logs, reviews and saved work) in which nothing changed for
`[worker] folder_retention_days` (7) days, and each machine removes its job folders by the same
rule at its next job. A plan that has not finished, a plan with a job still at work, and a plan
named by a routine run that has not finished (a stopped fix's saved work is handed on from it)
keep their folder whatever its age. Only folders named as plans are (`P-20261221-001`); anything
else placed there stays, and a job started by hand outside a `jobs` folder removes nothing. The
plan's record stays: the Plans page shows an old plan
without its instructions and logs. The last pass is noted in `.folder-retention` in the plans
folder and in each machine's jobs folder; a pass that fails is written to `retention-error.txt`
in the state folder and dispatch goes on. 0 keeps every folder. On 21 Dec 2026, 6,142
finished plans' folders (4 GB, from 26 Oct on) had left VM 1 below the free space its test
machine needs.

A merge the Chief of Staff attends works the same way: its temporary files (test copies, test
databases, logs) go to a folder of its own, `merge-scratch-<id>` in the service's temporary
folder, removed when the merge call ends, files a test container wrote as root included (owner,
30 Oct: merges had left 29 GB there).

The harnesses keep no session files of their own for the jobs: Codex runs with `--ephemeral`
and Claude Code with `--no-session-persistence` (the `args` of `[agents.codex]` and
`[agents.claude]`); both grew by gigabytes in `~/.codex` and `~/.claude/projects` before.

Every agent works alone. Each prompt (fix, review, GPT review, Chief of Staff call) ends with
`[workspace] agent_rules` from `data/roles.toml`: no subagents, no other worktrees or clones;
each fix is proven by a test run, and a test is added to the suite only when the issue could
regress through an ordinary later edit and the test is not ceremonial. Reviews apply the same
rule: the review prompts (`data/loop_prompts.toml`) and the review steps of the shipped
routines say not to ask for theatrical or ceremonial tests or tests of behaviour that cannot
regress.

**The governing documents.** Every loop instruction (review, the Chief of Staff's decision,
fix, self-review, change, merge and fixer question) names the project's governing documents and
says they bind the work in full: the agent opens and reads each one at the commit it works on.
The list is `[worker] governing_files` in the configuration (Settings, General). The documents
are named, never copied, so a change to the constitution, the rules of engagement, CLAUDE.md /
AGENTS.md or the recorded decisions binds the next job at once; to add a document, add it to the
list. The Chief of Staff decides in a read-only copy of the integration branch, where it can read
them.

**Your decisions.** Every answer you give in a loop (on a card, on the Questions page, or to a
fixer's parked question) is a decision for the whole project, not only for the branch that
asked. Each review, Chief of Staff decision, fix and fixer-question prompt lists all of them,
oldest first, with the branch each was asked on, and says they bind the work as the governing
documents do: behaviour a decision asks for is not a defect, is not undone, and is not asked
about again. A later decision replaces an earlier one where they differ. Answers that are only a
button press (Queue, Add it, Retry now) carry no instruction and are not listed.

**Provider limits.** When a provider refuses a harness for a usage or rate limit, the loop
records the limit until the time the provider named and uses another harness meanwhile. A job
or Chief call that succeeds on a harness clears its record. While the loop is on and work waits,
any limit recorded two hours ago or more is challenged: the record is dropped and runs held by
it are offered again. If the provider still refuses, the limit is recorded again with its new
time and the lane's attempt is not used. The interval is `limit_challenge_seconds` in
`data/loop_prompts.toml`.

**Queueing ahead of the waiting lanes.** A queue item marked `"front": true` starts before every
item waiting, in the stage now open. It is used for lanes of open CRITICAL and HIGH records no
lane owned.

**Lanes that need a particular machine.** A queue item can name machine capabilities in
`"requires"`, for example `["windows-excel"]` for checks on the Windows test machine. Its fixer Bot
is then chosen only among Bots whose machine has every capability listed.

**What a review checks.** The governing documents are the standard for every finding. The
reviewer reads the code at the reviewed commit, not only the changed lines. It checks four things:
1. **The task.** It opens the plan entry, lane or issue named in the goal and checks every
   acceptance item.
2. **The change.** Correctness, security, tenant and permission boundaries, data loss, error
   handling, and the repository's governing rules.
3. **Effects elsewhere.** Callers and consumers in other services and surfaces, including web
   pages, Excel, JDBC, XMLA, BI tools, the agent, help pages and translations.
4. **Fit, only in a merge review.** A lane review judges the lane on its own, from its fork
   point to the reviewed commit. The review of the integration branch (and of its batch branch)
   checks how the merged work fits together.

The routine's focus text names rules to check first. For tessallite these are the four
pinned fix rules, the SQL generation rules and the protected engines. The focus never narrows
the governing documents.

The prompt defines what each severity means. CRITICAL is wrong numbers, a crossed security or
tenant boundary, or lost data. HIGH is a broken feature, client or contract, an unmet
acceptance item, or a broken governing rule.

Each finding is one line: what goes wrong and for whom, its cause, and the fix.

Defects the reviewer finds in code next to the change, that the change did not cause, come in
their own section as `ADJACENT [SEVERITY] A<n>` lines:
- They never count toward the branch's severities and never block it.
- They are registered in the issue tracker with the `review-adjacent` tag. They are not
  tagged `loop-review`, so they are neither the fixer's work nor carried to the integration
  branch.
The shipped harnesses also switch subagents off: Codex with `--disable multi_agent`, Claude Code
with `--disallowedTools=Agent`.

## 2. The conversation with the Chief of Staff

Type in the box and press Enter (Shift+Enter for a new line, Up arrow to recall, Ctrl+K to
jump to the box). There is one conversation per project with the Chief of Staff; the team's
progress appears in it as short event lines.

* **Questions** ("how are we doing?", "who is working on what?", "what did the review find on
  demo-1?", "does the constitution settle this conflict?") are investigated and answered in the
  reply. Nothing starts. The Chief of Staff works read-only in the project's checkout: it reads
  the constitution, rules, decision records, documents, code and git history, and the reports
  and logs the facts name, instead of asking a Bot to find out (owner, 29 Oct). A plan is
  proposed only for work that changes code or documents or runs tests. The facts include the latest
  finished jobs (`[facts] finished_jobs` in `data/chief_prompts.toml`, 8): each job's own final
  report, for example what it fixed and whether its tests passed, and the branches it pushed.
  The Chief of Staff gives a report as the Bot's claim ("Faza3 reports ..."). A finished review
  also shows its findings by severity and its saved report, which a fix plan hands to the fixer.
* **Choices** come as a question card: what is decided, one button per route with what it
  changes, the Chief's recommendation first. Pressing one sends that route's words as your reply,
  as if you had typed them.
* **Work** ("add a unit test for the parser on a new branch") comes back as a proposal card:
  each step, the Bot and machine, the branch. Nothing runs until you select **Start work**.
  (`[chat].confirm_before_dispatch = false` starts it at once.)
* **The loop**: "add branch demo-1 to the loop" queues the branch when you name it; a branch you
  did not name, a routine switch, a branch copy or a Bot's model change waits for your button.
  Protected branches are never queued.
* **Routines**: "build a routine that ..." starts the routine design described in section 1c.
* **Bots' models**: "switch Mira to gpt-6-luna at max effort" shows a button; the change
  applies from the Bot's next task.
* **Bots' roles**: "make Mira a fixer too" shows the Bot's new role list with a button.
* **A fixer's question**: your answer goes to the fixer, and the Chief of Staff reads it too.
  When it asks for something the fixer cannot do (a role, a model, a routine switch), the
  Chief offers that change as a card. You can also answer in your own words instead of
  pressing an option: the Chief passes your whole answer on at once and quotes back what it
  sent (no confirmation card; owner, 21 Nov 2026).

**Chat history.** **Chat history** (top right of the conversation) archives old messages:
everything before a date, or everything up to now. Telling the Chief of Staff "clear chat" (or
"clear the chat before 1 November") shows a card; only its **Archive** button archives. Archived
messages leave the chat and the Chief of Staff's memory of the conversation, so it starts afresh.
A question still waiting for your answer stays. Nothing is deleted: **Show archived** lists the
archived messages in the dialog, and **Restore all** brings them back. Every open page of the same
project reloads its chat when the archive changes.

Plan cards have **Stop**, **Resume** and **Show details**; the details list every job by
dependency, its report, **Approve** for a job that waits, **Stop job**, **Amend** and
**Show log** (the captured output, live while the plan runs, with search and Copy). A running
plan's card updates itself.

**The watch.** Every `[chief] watch_interval_minutes` (60; 0 turns it off), and at once when a
job fails or is blocked, the Chief of Staff reads the records for problems in running work: a
routine run that is blocked, or has waited for you for over an hour; a job past its harness's
time limit; a failed or blocked job (one problem per error, whichever Bots it struck; provider
errors the loop retries by itself, such as a usage limit, are left out, and so is a failure a
later job of the same kind on that branch has already settled); a machine that did not
answer. Each problem is posted once, with what the Chief proposes: a fix you confirm with one
button (for example a Bot model the harness refuses), or a question card; a failure is posted
again when it comes back on a later day. A failed job's error ends with the tool's own last message, so a review tool that is
signed out says so ("Not logged in"); the Chief then asks you to sign in again, and the reviews
wait for it (see the VM 1 README, "Sign in"). The
watch posts nothing when nothing is wrong. A blocked run whose branch has received new commits
since it was blocked is posted again, with a card to add the branch to the routine again.
Anything the Chief proposes in reply to the watch waits for your button, even when the report
names the branch. Limits and the watch's instructions: `data/watch.toml`.

The Chief of Staff answers one message at a time; while it is thinking, wait for its reply
before sending the next. If its model cannot be reached, it says so and answers from the
records only; nothing is started, stopped or changed until it can answer properly.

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

A job's worker is started by an SSH command, which does not read the login profile
(`~/.profile`), so folders it adds to PATH, such as `~/.local/bin`, are missing. List such
folders, as full paths, in the machine's `path_prepend` (Setup, Team and machines, Machines: "Folders added to
PATH for jobs"); the worker puts them before PATH. On cleo this makes the `issue` CLI found.

A Windows machine reached through SSH runs commands in WSL (`remote_shell = "windows-wsl"`).
WSL stops the processes an SSH session started once the session ends, so such a machine needs
`worker_launch = "systemd-user"` (Setup, Team and machines, Machines: How jobs are started): each job then runs
as a systemd user unit and outlives the session. WSL must run systemd (`[boot] systemd=true`
in `/etc/wsl.conf`). WSL also stops the whole distro when it thinks it is idle, and services
inside it do not count; so while such a machine has jobs, the coordinator holds one SSH
session open to it (`keep_awake`, Setup, Team and machines, Machines: "Keep it awake while jobs run"; on by
default for windows-wsl machines) and closes it when the last job ends. A dropped session is
reopened on the next scheduler pass; the jobs themselves do not depend on it.

## 5. Saved plans (recurring workflows)

A saved plan is a workflow in your own words that can run on a schedule. There is no workflow
built into the code: the text is the authority, and the coordinator only enforces the fields
around it.

Write one with the helper: open **Setup > Loop > Plans > Add**.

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

## 6. The Setup page

The gear opens **Setup**. Its left-hand list groups the pages into six areas, so that what the
loop does, what the solution is and how reviews reach ChatGPT are kept apart. Each setting
appears on one page only.

| Area | Page | What you set |
|---|---|---|
| Start | Guided setup | the first-run steps (section 1a) over the same forms |
| Solution | Projects | repositories, remotes, base and protected branches (per project and in every project), commands, rules for fixers, Issue Hub project |
| Solution | Change queue tracks | read only: each track of queued changes, what runs now, what is next, how many wait and how many are done |
| Loop | Routines | the routines, drawn as flows, and the reusable Tools. **Allowed to run at all** off: the routine cannot be switched on in the workspace; on: the workspace switch starts and pauses it |
| Loop | Limits and pacing | every limit, time limit and interval in one table (below) |
| Loop | Plans, Schedules, Notifications | saved plans (through the helper) and Run now; when they run; file, command or webhook channels |
| Loop | Pause and resume | **Pause work**, **Restart when idle**, **Resume work**; what runs now and whether newer code waits for a restart |
| Review browser | Review browser | how a review reaches ChatGPT: signing in, which harness each review tool uses, the review harnesses and the fallback reviewer, how each project's code reaches the reviewer |
| Team and machines | Machines | hosts, checkouts, installed harnesses, aliases |
| Team and machines | Chief of Staff | its profile, picture, model and effort per harness, harness and planning instructions; its planning passes, time limit and watch interval are shown and set under Limits and pacing |
| Team and machines | Bots | the same form as the pencil on a Bot card in the workspace |
| Team and machines | Coding harnesses | command lines of the coding harnesses. Each shows its command line as it will run, with a legend for the parts filled in per job. The review harnesses are under Review browser |
| Team and machines | Roles | each role, what it allows and who holds it |
| System | Task modes, General | task modes; plan validation, worker safeguards, chat, web server, state folders |
| System | Access | this browser's access token (light or dark mode is the sun or moon button in the main page header) |
| System | Advanced | the whole configuration file; backups and Restore |

**Limits and pacing** lists, in groups: how much work runs at once (jobs per machine, per plan,
Bots fixing at once per routine), time limits, how often the service checks, and when the watch
reports. Each value stays in the table of the configuration file the bot reads it from; an empty
field uses the default shown. The limits built into the bot (one task per Bot, one job per
checkout, one change at a time per track) are shown as fixed. **Save changes** saves every
changed row together, with one check and one backup. The watch's thresholds are kept in the
`[watch]` section of the configuration file; without it, the defaults in `data/watch.toml`
apply.

When a deployment places its own `review-signin.md` next to the configuration file, the Review
browser page shows those sign-in steps instead of the general ones.

On the main page, the bell in the top bar counts what needs you (decisions waiting in the
conversation, blocked branches, approvals, machines not answering, a missing access token)
and lists them; selecting one goes to it. A question names its branch and starts with its
own words; a blocked branch that waits on a question goes to that question card, in the bell and
in the live panel. While a question card is scrolled out of view, a button at the top of the
conversation says how many wait and leads to the oldest. A question asked again closes its
earlier card ("Asked again below"), so only the newest copy waits for your answer.

Every open question card has a reply box under its buttons. Use it for a follow-up question, a
request for clarification, or an answer that is not one of the options. The Chief of Staff
answers with the card in front of it, and your message is marked "Reply to: <question>".
- A question or clarification leaves the card open for your choice.
- When the Chief acts on your own answer, it closes the card with a note saying how you
  answered.
- When the Chief asks a new question in reply, the new card replaces the old one.
- On a lane's question card (a Bot's question or a loop decision), an answer in your own words
  goes to the waiting lane as its answer when the card closes; the lane then continues with it.
  An answer typed in the chat goes to the card it answers, not just to the branch. When a branch
  has more than one question waiting and it is unclear which one you mean, the Chief asks.

Going to a card from the bell or the live panel puts the cursor in its reply box. When the
server does not accept this browser's access token, a banner says so and links to **Access**.

**Questions** (in the live panel, next to **All tasks**) opens the question ledger. It lists every
question raised by a Bot or by the Chief of Staff, newest first. Each entry shows:
- the task, who asked and when;
- the question and its options, with the option you chose marked "Chosen";
- the answer, who gave it (you or the Chief of Staff) and when;
- any follow-up typed on the card and the Chief's replies;
- under **Technical notes** (folded), the Bot's own message with its working notes.

A Bot's question that the Chief of Staff answered from the project's documents is listed with
that answer. A Bot's question sent to you also shows why the Chief sent it on. A question asked
again is marked "Replaced by a newer question", with that question's number. An answer you gave
in your own words, not with a button, is listed in those words. Filter by Waiting, Answered by
you, Answered by the Chief of Staff or Replaced, or search the questions, answers and task names.
A waiting question has **Go to its card**, so you can answer it there. The ledger starts with the
cards and the Bots' questions recorded before it existed.

Before the Chief of Staff asks you anything (a Bot's question, a review decision, a card the
software builds, or a question in the chat), it reads your earlier answers and the questions
still waiting in the ledger.
- When an earlier answer already settles the question, it follows that answer and says which
  one (its number in the ledger) instead of asking again.
- It does not ask what a waiting question already asks.
- A card never refers to earlier answers or numbers. The answers it builds on are kept in the
  card's record, not shown in its words.
- An option that needs work that does not exist yet (a hosting change, a new component, another
  lane) says so and names that work.
- A change that users would notice, such as a query refused or a sign-in behaving differently,
  always comes to you, even when it is the secure choice.

Each entry names the work it is about: the branch or task the card acts on, the work the Chief
named when it asked, or a branch named in the question or its options. "No task" means the
question is about none.

Every save is checked by the same loader the coordinator uses. A rejected save changes nothing
and shows the reason. A save that sends a setting its page does not list is refused (naming
the setting) rather than reported as saved; edit such settings on **Advanced**. The project
page lists the project rules every fixer receives, the hosted copy reviewers read and how
reviews reach the code. The previous file is backed up first. Comments outside the table you
edit are kept. `[paths] merge_work_dir` sets where merges into the integration branch are
worked (empty: `<local_work_dir>/merges`); with it and the local machine's checkout under the
test queue's shared root, a merge's full gate runs on the faster test machine. With `[paths] config_backup_mirror`, every backup and the settings in use are also
copied to that folder (for example on the host of a container), so they survive the loss of the
state folder.

A change made to the file any other way (a restored backup, an edit by hand) is read before the
service's next step: the file's time and size are checked on every pass and before every action
of the Chief of Staff, and a changed file is loaded through the same checks. A file that does not
load is not applied: the settings in use stay, and the reason is recorded once. Ask the Chief of
Staff to reload the settings to do it at once.

A section in the file that the program does not read (left over from an older version, or
misspelt) has no effect. Every Setup page names such sections in a notice, and the service
lists them when it starts; remove them under **Advanced**.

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
