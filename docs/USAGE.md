# tessallite-bot — Usage Guide

Operating `tessallite-bot`: install it, configure it, write plans, watch them run, and recover
when something blocks.

* Architecture: [`ARCHITECTURE.md`](ARCHITECTURE.md)
* Governing spec: [`Tessallite_Runtime_Workplan_Orchestrator_Spec_v2.md`](Tessallite_Runtime_Workplan_Orchestrator_Spec_v2.md)
* What has been tested: [`VERIFICATION_LOG.md`](VERIFICATION_LOG.md)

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

`resume` inspects before it acts: a worker that is still alive is re-adopted (never
launched twice), a worker that finished leaves its result and the job is closed, and
anything else is re-queued.

---

## 7. Amend a plan

```bash
tessallite-bot amend P-20261024-003 --text 'For the next round use pi on cleo instead.'
```

The amendment is appended to the plan's history (`amendments/NNN.md`), the revision is
bumped, and only the **new** work is planned — completed jobs are never rewritten. A new
job that would reuse an existing id is renamed rather than dropped.

---

## 8. Web Dashboard & Cross-Machine Access

Start the web service to control plans, inspect logs, and manage configuration from any browser:

```bash
tessallite-bot web                                # defaults to 127.0.0.1:8123
tessallite-bot web --host 0.0.0.0 --port 8123     # allow LAN access
```

Access the UI at `http://localhost:8123` or `http://<hostname>:8123`.

* **Plans & Graph**: Visual dependency DAG of job assignments, interactive stop, resume, and amendment authoring.
* **Live SSE Log Streaming**: Real-time terminal log viewer without manual polling.
* **Full Configuration Authority**: Edit and validate `config.toml` in-browser with automated timestamped backups.
* **Machine Diagnostics**: Test remote SSH reachability and agent installations with a single click.

### The web service as the scheduler

By default the web service advances the coordinator on a timer, so a plan dispatched
from the console starts by itself:

```toml
[web]
background_tick = true
background_tick_interval_seconds = 5.0
```

Set `background_tick = false` if a separate `tessallite-bot watch` process owns scheduling.
Either way only one scheduler dispatches at a time: the coordinator takes an exclusive
lock (`state_root/coordinator.lock`) for the duration of a cycle, so the console and a
CLI watcher can run side by side without ever dispatching the same job twice.

### Worker safeguards

The worker enforces the mode policy and the host pre-flight before and after every job:

```toml
[worker]
protected_branches = ["main"]     # a job may not write here unless its mode allows it
detect_foreign_agents = true      # look for agents already running on the target host
block_on_foreign_agent = false    # true = refuse when one works in the same checkout
```

* a **read-only** job that created or moved a branch is `BLOCKED`;
* a job that created a branch it was not authorised to create is `BLOCKED`;
* a job that wrote to a protected branch its mode does not allow is `BLOCKED`;
* a missing agent binary is `BLOCKED` before anything is launched;
* agents already running on the host are recorded with their pid and whether they are
  working in the same checkout.

The **Policy & Pre-flight** card in the Execution & Telemetry tab shows all of this for
the selected job, and the Configuration Authority tab lists the safeguards in force.

### Console appearance

The console is styled from the **Tessallite brand identity package**
(`tessallite/graphics/tessallite-brand-identity`): the corporate green and premium gold
palette, the 10px/14px radii, Inter and JetBrains Mono, the brand logo and favicon, and
accessible input borders.

The header's `Theme:` button switches between **Brand** (the default) and **Spec Dark**
(the dark workspace described in the UI design specification). The choice is remembered in
the browser.

### Console conformance

The console implements the design specification in
[`Docs/ui-specs.md`](../../../Docs/ui-specs.md); the section-by-section mapping is in
[`UI-SPEC-CONFORMANCE.md`](UI-SPEC-CONFORMANCE.md).

Two console behaviours are worth knowing:

* The workflow snippets in **Compose & Simulate** are generated by the server from the
  configured machines and agents — the console never hard-codes a host name.
* The status-bar dot turns red and reads `OFFLINE` when the API stops answering.

### Deep links

| URL | Opens |
|---|---|
| `http://host:8123/#tab-plan-detail` | the Execution & Telemetry tab |
| `http://host:8123/?plan=P-20261024-003#tab-plan-detail` | that tab with that plan loaded |
| `http://host:8123/#tab-config` | the Configuration Authority tab |

The active tab stays in the address bar, so a reload — or a shared link — returns to the
same view.

### Running the console in the background

```bash
setsid tessallite-bot web --host 0.0.0.0 --port 8123 > /tmp/tessallite-bot-web.log 2>&1 < /dev/null &
```

Bind to `0.0.0.0` for access from other machines on the LAN, and set `web.token` in the
configuration if the network is not trusted — the console then demands that bearer token
on every API call.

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
