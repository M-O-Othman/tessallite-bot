# tessallite-bot — Usage Guide

Operating `tessallite-bot`: install it, configure it, write plans, watch them run, and recover
when something blocks.

* Architecture: [`ARCHITECTURE.md`](../architecture/overview.md)
* Governing spec: [`Tessallite_Runtime_Workplan_Orchestrator_Spec_v2.md`](../archive/orchestrator-spec-v2.md)
* What has been tested: [`VERIFICATION_LOG.md`](../verification/verification-log.md)

---

## 1. Install

Requirements: Python 3.12, git, bash; on the worker hosts the coding-agent CLIs you
intend to use, each already authenticated with its own provider.

```bash
git clone https://git.tessallite.io/tessallite/tessallite-bot.git
cd tessallite-bot/automation
```

There is nothing to build. The tool runs from the source tree:

```bash
./tessallite_bot/bin/tessallite-bot --help                      # from automation/
python3 -m tessallite_bot --help                         # PYTHONPATH=automation
```

To use it from anywhere, add a tiny wrapper to `~/bin`:

```bash
#!/usr/bin/env bash
exec /path/to/tessallite-bot/automation/tessallite_bot/bin/tessallite-bot "$@"
```

---

## 2. Configure

```bash
mkdir -p ~/.config/tessallite-bot
cp /path/to/tessallite-bot/automation/tessallite_bot/config.example.toml ~/.config/tessallite-bot/config.toml
chmod 600 ~/.config/tessallite-bot/config.toml
$EDITOR ~/.config/tessallite-bot/config.toml
```

The configuration file is the **only** place site facts live. The loader refuses to
start on a contradiction (unknown planner agent, a machine listing an agent that does not
exist, an allowed mode that is not defined).

`[validation] plan_id_prefix` may contain letters, digits, dots, underscores and hyphens,
starting with a letter or digit. Load and save reject a prefix longer than 51 characters,
leaving space for the daily sequence to grow within the 80-character identifier limit.
Existing dotted plan identifiers
remain accessible when the configured prefix changes.

Harness `output_file` must be a single filename, such as `review.txt`. Load and
save reject paths and filenames used for dispatch locks, launch receipts, payloads,
worker modules, retry evidence or saved work. It must also differ from
`[worker].result_file`. The dispatch environment marker is reserved for execution
recovery and cannot be set in a harness's `env` configuration.

### The minimum for a single local machine

```toml
[paths]
state_root = "~/.local/share/tessallite-bot"

[git]
repository = "you/your-repo"
remote_url = "https://github.com/you/your-repo.git"
allowed_remotes = ["https://github.com/you/your-repo.git"]

[planner]
agent = "codex"
system_prompt = """...the planner instruction..."""

[agents.codex]
command = "codex"
args = ["exec", "--skip-git-repo-check", "-C", "{repo}", "-s", "{sandbox}",
        "--output-last-message", "{message_file}", "-"]
prompt_via = "stdin"
message_file = true

[agents.codex.sandbox_by_mode]
read = "read-only"
code = "workspace-write"

[modes.read]
writes = false
allows_branch_creation = false
allows_main = false
requires_named_branch = false

[modes.code]
writes = true
allows_branch_creation = false
allows_main = false
requires_named_branch = true

[validation]
allowed_modes = ["read", "code"]
require_branch_in_plan = true
require_plan_mentions_machine = true

[machines.local]
enabled = true
local = true
repo = "/absolute/path/to/your/checkout"
agents = ["codex"]
python = "python3"
```

`config.example.toml` is the fully annotated version — start from it rather than from the
snippet above.

### Adding a remote host

```toml
[machines.cleo]
enabled = true
ssh = "cleo"                 # or "user@host"
ssh_user = "oz"              # optional
ssh_options = ["-i", "~/.ssh/id_ed25519"]
repo = "/work/my-code/tessallite-workspace/tessallite-workspace"
agents = ["codex", "claude"] # only what is installed there
python = "python3"
remote_state_dir = "~/.local/share/tessallite-bot"
```

Requirements on that host: SSH access from the control host with a verified key, its own
checkout of the authoritative remote, its own Git credentials, the agent CLIs it is
credited with, and its own Tessallite environment and secrets. **Secrets are never copied
to the coordinator.**

### Adding an agent

```toml
[agents.claude]
command = "claude"
args = ["-p"]
prompt_via = "stdin"          # stdin | arg | file
message_file = false
timeout_seconds = 3600

[agents.claude.extra_args_by_mode]
read = ["--allowedTools", "Read,Grep,Glob,Bash(git *)"]
```

Check the installed CLI's `--help` before writing the template; the flags differ per tool
and per version.

### Aliases

```toml
[aliases]
"machine 1" = "cleo"
"machine 2" = "linuxOX"
```

Then a plan may say "use Codex on machine 1" and the planner resolves the alias.

### Secrets

`ISSUE_HUB_TOKEN`, Git tokens, provider API keys: keep them on the workers. Nothing in
this file, the plan, the job JSON, the database or the logs should ever contain a
credential.

---

## 3. Write a plan

A plan is **one free-form instruction**. You describe what should happen; you do not
choose a command or a schema.

Good plans state, in your own words:

* **who** — which agent, on which machine (aliases are fine);
* **what** — the work itself;
* **where** — the branch, issue family, files or repository;
* **dependencies** — "first …, then …";
* **how far** — read-only, implement and commit, stop after tests fail, report back;
* **what you want back** — an issue list, changed files, pushed SHAs, a findings file.

Things tessallite-bot will *not* do unless you say so:

| You say | tessallite-bot does **not** assume |
|---|---|
| "get the issues" | that it should fix, close, push, review or merge them |
| "the tests passed" | that it may merge |
| "fix it" | that it may create a branch, or push |
| "review it" | that the review must be a specific tool, prompt or severity bar |

### Worked examples

**Inventory only**

```text
On cleo use codex and on linuxOX use claude to read the authoritative
Tessallite Issue Hub. Split the OPEN issues by branch without duplicating
ownership and return one combined inventory (ID, severity, branch, status).
No code changes, commits, pushes, reviews or merges.
```

**Parallel implementation, no review, no merge**

```text
On cleo use codex to fix the assigned OPEN issues on issue-group-13-EVIDENCE.
On linuxOX use claude to fix issue-group-17-PERIOD. Use separate checkouts and
the exact mirror. Read the governing repository instructions. For each task
apply the minimal root-cause fix, run the relevant local tests and the
fast-deploy smoke only if needed, then commit and push the named branches.
Return the real test exit codes and the full pushed SHAs.
Do not run any review and do not merge anything.
```

**A later, user-authored review**

```text
Amend the current plan: review the just-pushed PERIOD branch using GPT.
Use the exact base and head SHAs and the review wording in
/home/oz/workplans/period-review.md. Save the findings file in this plan's
artifacts. Do not fix anything and do not merge.
```

```bash
tessallite-bot amend P-20261024-001 --text 'review the just-pushed PERIOD branch using GPT ...'
```

---

## 4. Run it

```bash
# inline
tessallite-bot run --text 'On cleo use codex to list the OPEN issues. No writes.'

# from a file (Markdown is fine, no template needed)
tessallite-bot run --plan ~/workplans/today.md
```

The output is an interpretation summary — agents, machines, task boundaries and
dependencies — followed by the live job states:

```
plan P-20261024-003 (revision 1) — RUNNING
interpreted assignment summary:
  J1: codex on sample [read] -> QUEUED
  J2: claude on sample [read] after=J1 -> QUEUED
plan P-20261024-003  revision=1  state=RUNNING
  J1 codex@sample [read] -> DONE
  J2 claude@sample [read] -> DONE
```

### Unattended operation

```bash
# foreground, following the plan to completion
tessallite-bot run --plan ~/workplans/today.md

# detached: dispatch now, collect later
tessallite-bot run --detach --plan ~/workplans/today.md
tmux new -d -s tessallite-bot 'tessallite-bot watch'      # the coordinator loop
```

`watch --once` performs a single scheduler pass — useful in a cron or a health check.

---

## 5. Observe

```bash
tessallite-bot status                 # every plan
tessallite-bot status P-20261024-003  # one plan
tessallite-bot logs P-20261024-003            # all jobs of the plan
tessallite-bot logs P-20261024-003 --job J1   # one job
tessallite-bot logs P-20261024-003 --follow   # stream
```

Job states:

| State | Meaning |
|---|---|
| `QUEUED` | waiting for a dependency, a free host or a free branch |
| `RUNNING` | dispatched; the worker holds the machine lock |
| `DONE` | the assigned job finished — **not** reviewed, merged or production-ready |
| `BLOCKED` | a rule stopped it (wrong remote, unnamed branch, unavailable agent, empty review) |
| `FAILED` | the agent or the worker exited non-zero, or died without a result |
| `STOPPED` | stopped by you |

The reason for a `BLOCKED` or `FAILED` job is in
`~/.local/share/tessallite-bot/plans/<PLAN_ID>/<JOB>/result.json` (`error`), and the agent's own
output is in the same directory's `agent.log`.

---

## 6. Intervene

```bash
tessallite-bot stop P-20261024-003              # stop the plan
tessallite-bot stop P-20261024-003 --job J2     # stop one job
tessallite-bot resume P-20261024-003            # re-open it
```

`resume` inspects before it acts: a saved terminal result must also have verified
dispatch termination; a worker that is alive or whose termination is uncertain retains ownership.
If the launch reply was lost, the job keeps ownership until its dispatch evidence proves
the worker finished or never started. It can then fail or stop normally and be resumed.
An unreachable machine keeps ownership until it answers again. Older dispatches without
complete process evidence stay reserved through Stop and Resume, even when known processes
have ended. A verified operating-system restart establishes historical cleanup.
Failed, blocked and stopped work is revalidated against the workplan and amendments.
Saved-plan limits on repositories, machines, branches, writes and approval still apply.
Explicit machine assignments and approval requirements still apply; a recorded original `any`
assignment may move to another eligible machine. Older writing jobs without recorded
approval intent require approval before retrying. A plan without jobs must be amended
or replanned first.
An authorized team handover carries the replacement Bot's machine assignment into retries.
Older handovers recover that assignment from verified job-linked team-change history.

Before retrying, the previous result, log and unfinished patches are preserved under
`attempts/`. Saved work is verified and handed to the new worktree; a missing, damaged
or inapplicable patch blocks execution. An existing dynamic branch is reused only when
its tip and worktree match recorded previous-attempt ownership. A branch held by another
worktree is left for its owner.
The date in a dynamic branch name stays at its original UTC derivation date, so a retry
after midnight keeps the authorized branch.
Older jobs recover their naming date from recorded execution evidence when naming first
happened after creation. Safe historical job IDs containing dots or starting with a dot,
hyphen or underscore remain usable after upgrades. New IDs cannot use plan metadata names
such as `passes.json`, `reviews` or the `planner-` namespace; a rejected identifier batch
queues no jobs. Existing jobs keep their verified artifact location
even when controller and worker home directories differ.
Stop and policy blocks also save unfinished edits and local commits, including commits
inherited by an unchanged retry before moving to another machine. Retry preparation
can be replayed after a restart. Once an attempt runs, its resulting work replaces the
earlier snapshot, including when it deliberately removes all restored changes; an attempt
that never starts retains the work waiting for it.
If the previous attempt pushed a commit before failing, retry restores subsequent edits
on that exact pushed commit. An unrelated branch change still blocks restoration.

---

## 7. Amend a plan

```bash
tessallite-bot amend P-20261024-003 --text 'For the next round use pi on cleo instead.'
```

The amendment is appended to the plan's history (`amendments/NNN.md`), the revision is
bumped, and only the **new** work is planned — completed jobs are never rewritten. A new
job that would reuse an existing id is renamed rather than dropped.

---

## 8. The web interface: workspace, Automation and configuration pages

```bash
tessallite-bot web                                # [web] host and port (default 127.0.0.1:8123)
tessallite-bot web --host 0.0.0.0 --port 8123     # LAN access; refused without a token
```

* `http://<host>:8123/` is the **workspace**: the conversation with the Chief of Staff, the
  team and live work. Questions are answered from the records; work is proposed as a card and
  starts on **Start work**; Stop, Resume and Approve are buttons on the plan cards.
* `http://<host>:8123/automation` draws each **routine** as a flow you can edit; the Chief of
  Staff can also design one with you in the conversation.
* `http://<host>:8123/settings` are the **configuration pages**: machines, agents,
  repositories and branches, saved plans, schedules, notifications, general settings, and the
  whole file with its backups. Every save is validated by the loader; a rejected save changes
  nothing.

The [user guide](user-guide.md) describes the pages; `automation/tessallite_bot/web/feature_map.toml`
lists where each feature of the former console now lives.

### The web service as the scheduler

By default the web service advances the coordinator on a timer, so a dispatched plan and
every due saved-plan schedule start by themselves:

```toml
[web]
background_tick = true
background_tick_interval_seconds = 5.0
```

Set `background_tick = false` if a separate `tessallite-bot watch` process owns scheduling;
`watch` runs the same pass (jobs, routines and the conversation's event lines).
Only one scheduler works at a time: a cycle takes an exclusive lock
(`state_root/coordinator.lock`) and a second scheduler skips its pass.

### Branch rules and worker safeguards

```toml
[repositories.tessallite]
protected_branches = ["main", "investor-demo", "issue-group-*"]   # main is always protected
allow_protected_writes = []        # protected branches a job may write (with a mode that allows it)
branch_pattern = "bot/{plan_id}-{task}"   # names dynamic branches
base_branch = "main"               # where a dynamic branch starts

[worker]
detect_foreign_agents = true      # look for agents already running on the target host
block_on_foreign_agent = false    # true = refuse when one works in the same checkout
```

* a job that targets a protected branch it may not write is `BLOCKED` before the agent runs;
* a job whose agent created, moved or deleted a protected branch (or changed one on the
  remote) is `BLOCKED` afterwards;
* a **read-only** job that created, moved or deleted a branch is `BLOCKED`;
* a branch created without authorisation is `BLOCKED`;
* a missing agent binary is `BLOCKED` before anything is launched;
* agents already running on the host are recorded with their pid.

A dynamic branch is created by the worker in a dedicated worktree, so the machine needs
`worktree_root` and `create_worktree = true`. Show details on the plan card lists every
job with its report.

### Fleet

```toml
[machines.cleo]
ssh = "cleo"                      # host name; IP addresses are refused
agents = ["codex", "claude"]
capabilities = ["gpu"]            # free words a job may require
max_jobs = 1                      # jobs at once (default [dispatch].max_jobs_per_machine)
checkouts = { tessallite = "/work/tessallite-workspace" }
```

A job names its machine or says `any`; the coordinator then picks an enabled machine with the
agent, a checkout of the repository and the capabilities, below its limit, least loaded
first. One writing job per (repository, branch) runs at a time across the fleet.

### Saved plans, schedules, approvals and notifications

Saved plans (`[plans.*]`), their schedules (`[schedules.*]`) and notification channels
(`[notifications.*]`) are best written on the configuration pages (Settings > Plans); the fields are described in the [user guide](user-guide.md#5-saved-plans-recurring-workflows).

```bash
tessallite-bot run-saved nightly-tests        # start one run now
tessallite-bot approve P-20261025-004 J2      # release a job that waits for approval
```

### Running the web server in the background

```bash
setsid tessallite-bot web --host 0.0.0.0 --port 8123 > /tmp/tessallite-bot-web.log 2>&1 < /dev/null &
```

On a network address, set a token: put `TESSALLITE_BOT_WEB_TOKEN=...` in
`~/.config/tessallite-bot/.env` and `token_env = "TESSALLITE_BOT_WEB_TOKEN"` under `[web]`.
Every API call then needs it; the pages ask for it under Token. Without a token the
server refuses to start on any address other than 127.0.0.1, localhost or ::1.

---

## 9. Where things are

```
~/.local/share/tessallite-bot/
  state.sqlite3
  plans/P-20261024-003/
    original-workplan.md     your text, verbatim
    amendments/001.md
    interpreted-jobs.json
    J1/instructions.txt      the exact task the agent received
    J1/agent.log             the agent's stdout/stderr
    J1/result.json           exit codes, SHAs, changed paths, error
  backups/                   automatic timestamped configuration backups
```

---

## 10. Troubleshooting

| Symptom | Cause | Action |
|---|---|---|
| `configuration error: … not found` | No configuration file, or it is somewhere else | Copy the example; or set `TESSALLITE_BOT_CONFIG=/path/config.toml` |
| `the planner produced no executable job` | The planner could not map the plan onto an available machine/agent | Read `interpretation-error.txt`; check `[machines.*].agents` and the plan wording |
| `origin remote … is not an authorised mirror` | The checkout is attached to another remote | Add the remote to `git.allowed_remotes`, or fix the checkout's `origin` |
| `checked-out branch … is not the branch named in the plan` | The host is on another branch | Check out the named branch on that host, or amend the plan |
| `machine … is busy (lock held …)` | Another job holds the host lock | Wait, or `tessallite-bot stop` the other job |
| `agent timed out` / `exited with code …` | The agent failed | Read `J<n>/agent.log`; raise `timeout_seconds` for that agent if it was a timeout |
| An empty review is `BLOCKED` | The review tool produced nothing | That is intentional — an empty review is not an approval. Check the tool's own output |
| The worker is gone and the job is `FAILED` | It died without writing a result | Read `agent.log`; `tessallite-bot resume` re-queues it |

---

## 10. Operating rules worth keeping

1. One job per machine at a time; the local stack has fixed ports.
2. One writer per branch, across machines.
3. Never let a worker reset, stash or switch a checkout that is not clean and owned.
4. Never push unless the plan says to; never force-push.
5. Never write to `main` unless the plan says to.
6. Keep credentials on the workers.
7. `DONE` is not "merged" and not "reviewed".
