# tessctl

Execute **one natural-language Tessallite workplan** across independent machines.

You describe what should happen — which coding agent, on which host, which issues, which
tests, whether to push, review or merge. `tessctl` interprets that plan into concrete job
assignments, dispatches them over SSH, and reports what actually happened.

There is **no** built-in review/fix/merge workflow. Review and merge are actions you may put
in a plan, or add later as an amendment.

---

## Configuration first — nothing is hard-coded

`tessctl` has **no built-in defaults** for machines, hosts, repositories, agents, agent
flags, policies or timeouts. Everything is declared in one TOML file:

```bash
mkdir -p ~/.config/tessctl
cp automation/tessctl/config.example.toml ~/.config/tessctl/config.toml
$EDITOR ~/.config/tessctl/config.toml
```

The file decides:

| Section | What it configures |
|---|---|
| `[paths]` | where state, plans and artefacts live |
| `[git]` | the authoritative remote, the allowed-remote list, fetch/dirty policy |
| `[planner]` | which agent interprets the plan, its system prompt, pass limit |
| `[worker]` | governing files, prompt extra, worktree/remote verification, lock names |
| `[dispatch]` | poll interval, one-job-per-machine limit, SSH timeouts |
| `[validation]` | allowed modes, branch/plan-mention rules, plan id prefix |
| `[gpt]` | the review bridge: real command, real arguments, timeout |
| `[agents.*]` | each agent CLI: binary, argument template, prompt delivery, sandbox per mode, output artefact |
| `[modes.*]` | what each task mode may do (write, branch, main) |
| `[machines.*]` | each host: SSH target, checkout path, installed agents, remote state dir |
| `[aliases]` | the words you use ("machine 1") mapped to the machines above |

A missing declaration is an **error**, never a guess: an unconfigured agent, an unknown
machine, an unavailable branch or a wrong Git remote blocks that job and says why.

Secrets (Git tokens, provider keys, `ISSUE_HUB_TOKEN`) do not belong in this file — they
stay on each worker.

### Agent argument templates

Agent invocations are templates, so any CLI whose interface you can describe can be used:

```toml
[agents.codex]
command = "codex"
args = ["exec", "-C", "{repo}", "-s", "{sandbox}", "--output-last-message", "{message_file}", "-"]
prompt_via = "stdin"        # stdin | arg | file
message_file = true

[agents.codex.sandbox_by_mode]
read = "read-only"
code = "workspace-write"
```

Placeholders: `{repo}` `{mode}` `{sandbox}` `{prompt_file}` `{message_file}` `{log_file}`
`{plan_id}` `{job_id}` `{plan_file}`.

The prompt is delivered by stdin, an argument or a file — it is never interpolated into a
shell string.

### The review bridge is just another agent

The installed review tool is declared as an ordinary agent entry, so a plan can name it
directly and the rules are configuration, not code:

```toml
[agents.gpt]
command = "GPT"
args = ["--out", "{message_file}"]
prompt_via = "arg"              # the user's exact review wording is the argument
message_file = true
output_file = "Deep-review findings.md"
require_nonempty_output = true  # an empty review is BLOCKED, never an approval
prompt_content = "task"         # pass the assigned wording only, not the whole plan
```

### Per-job worktree isolation

When a machine declares `create_worktree = true` (and a `worktree_root`), the worker builds
a dedicated detached worktree per job instead of touching the checkout in `repo` — which
matters when that checkout is dirty or shared.

---

## Commands

```bash
tessctl run    --text '...' | --plan FILE      # interpret and execute a workplan
tessctl amend  PLAN_ID --text '...' | --plan FILE   # attach an amendment, keep history
tessctl status [PLAN_ID]                     # plan and job state
tessctl logs   PLAN_ID [--job J1] [--follow]  # captured worker output
tessctl stop   PLAN_ID [--job J1]            # stop a plan or one job
tessctl resume PLAN_ID                       # re-open, re-adopting live workers
tessctl watch  [--once]                      # coordinator loop over running plans
```

Run it from the source tree:

```bash
automation/tessctl/bin/tessctl --config ~/.config/tessctl/config.toml status
# or
PYTHONPATH=automation python3 -m tessctl --config ~/.config/tessctl/config.toml status
```

For unattended execution, run the coordinator under `tmux`:

```bash
tmux new -d -s tessctl 'automation/tessctl/bin/tessctl --config ~/.config/tessctl/config.toml run --plan ~/workplans/today.md'
```

`run --detach` dispatches the jobs and returns; a separate `tessctl watch` loop then
collects their results (also runnable under `tmux`):

```bash
tmux new -d -s tessctl 'automation/tessctl/bin/tessctl --config ~/.config/tessctl/config.toml watch'
```

---

## Copyable examples

**A. Issue discovery only (no writes)**

```text
Use Codex on cleo and Claude Code on linuxOX simultaneously.
Both should read the authoritative Tessallite Issue Hub, split the
OPEN issues by branch without duplicating ownership, and return
one combined issue inventory (ID, severity, branch, status).
No code changes, commits, pushes, GPT reviews or merges.
```

**B. Parallel implementation with local CI (still no review/merge)**

```text
On cleo use Codex to fix the assigned OPEN issues on
issue-group-13-EVIDENCE. On linuxOX use Claude Code to fix
issue-group-17-PERIOD. Use separate checkouts and the exact mirror.
Read governing repository instructions. For each task, apply the
minimal root-cause fix, run relevant local tests and Tessallite
fast-deploy/smoke only if needed; commit and push the named branches.
Return real test exit codes and full pushed SHAs.
Do not run GPT and do not merge anything.
```

**C. Follow-up review — entirely user-authored**

```text
Amend the existing plan: review the just-pushed PERIOD branch
using GPT. Use the exact base/head SHAs and the review wording
in /home/oz/workplans/period-review.md. Save the findings file.
Do not automatically fix or merge.
```

```bash
tessctl amend P-20261023-001 --text 'review the just-pushed PERIOD branch using GPT ...'
```

---

## How a job runs

1. The coordinator takes the machine lock (one job per host) and the branch lock (one
   writer per branch).
2. The worker on that host verifies the checkout, the `origin` remote against the
   allowed-remote list, the checked-out branch against the branch named in the plan, and
   the worktree state. It never resets, stashes or switches anything.
3. It fetches the mirror when configured to, then launches the configured agent with the
   original workplan **and** the job's own excerpt.
4. It records the real exit codes, the start/end SHAs and the changed paths, and writes
   `result.json` atomically.

Job states: `QUEUED`, `RUNNING`, `DONE`, `BLOCKED`, `FAILED`, `STOPPED`.
`DONE` means *the assigned job finished* — not that anything was reviewed or merged.

---

## Artefacts

```
~/.local/share/tessctl/
  state.sqlite3
  plans/P-20261023-001/
    original-workplan.md
    amendments/001.md
    interpreted-jobs.json
    J1/instructions.txt
    J1/agent.log
    J1/result.json
```

The database holds only plan and job state; everything else is an ordinary file. Secrets are
never written to the plan, the job JSON, the database or the logs.

---

## Tests

```bash
cd automation && python3 -m unittest tessctl.tests.test_orchestrator -v
```

The suite covers the failure paths that matter: fake CLI output, a wrong Git remote, two
writers to one branch, an occupied host, a restart that must not double-launch, and a
missing GPT findings file (which is reported as `BLOCKED`, never as an approval).
