# tessallite-bot

Execute **one natural-language Tessallite workplan** across independent machines.

You describe what should happen — which coding agent, on which host, which issues, which
tests, whether to push, review or merge. `tessallite-bot` interprets that plan into concrete job
assignments, dispatches them over SSH, and reports what actually happened.

There is **no** review/fix/merge workflow in the code. Review and merge are actions you put
in a plan, add as an amendment, or keep in a **saved plan**: your own text, run on a
schedule, with its repository, branch rule, machines, stop conditions, notifications and
approval points enforced around it.

The web server (`tessallite-bot web`) serves a chat page and configuration pages; see
[`docs/user-guide.md`](../../docs/user-guide.md).

## Documentation

| Document | Contents |
|---|---|
| [`docs/user-guide.md`](../../docs/user-guide.md) | the chat, configuration pages, saved plans, branches, fleet |
| [`docs/USAGE.md`](../../docs/USAGE.md) | install, configure, write plans, run, observe, intervene, troubleshoot |
| [`docs/ui-specs.md`](../../docs/ui-specs.md) | interface specification and the former-console feature map |
| [`docs/ARCHITECTURE.md`](../../docs/ARCHITECTURE.md) | components, the life of a plan, concurrency, recovery, extension points |
| [`docs/VERIFICATION_LOG.md`](../../docs/VERIFICATION_LOG.md) | every test performed, with evidence and the defects it found |
| [`docs/Tessallite_Runtime_Workplan_Orchestrator_Spec_v2.md`](../../docs/Tessallite_Runtime_Workplan_Orchestrator_Spec_v2.md) | the governing specification |
| [`IMPLEMENTATION_PLAN.md`](IMPLEMENTATION_PLAN.md) | verified environment facts and the design decisions behind the code |

## Quick start

```bash
mkdir -p ~/.config/tessallite-bot
cp config.example.toml ~/.config/tessallite-bot/config.toml
$EDITOR ~/.config/tessallite-bot/config.toml        # machines, repos, agents, policies

./bin/tessallite-bot status
./bin/tessallite-bot run --text 'On cleo use codex to list the OPEN issues. No writes.'
```

## Configuration first — nothing is hard-coded

`tessallite-bot` has **no** built-in defaults for machines, hosts, repositories, agents, agent
flags, policies or timeouts. Everything is declared in one TOML file, and a missing
declaration is an error rather than a guess.

| Section | What it configures |
|---|---|
| `[paths]` | where state, plans and artefacts live |
| `[git]` | the legacy single repository, used when no `[repositories.*]` is declared |
| `[repositories.*]` | each repository: remote, allowed remotes, protected branches, writable protected branches, base branch, dynamic branch pattern |
| `[planner]` | which agent interprets plans, its system prompt, pass limit |
| `[worker]` | governing files, prompt extras, worktree/remote verification, lock names |
| `[dispatch]` | poll interval, one-job-per-machine limit, SSH timeouts |
| `[validation]` | allowed modes, branch/plan-mention rules, plan id prefix |
| `[gpt]` | the review bridge: command, arguments, timeout |
| `[agents.*]` | each agent CLI: binary, argument template, prompt delivery, sandbox per mode, output artefact |
| `[modes.*]` | what each task mode may do (write, branch, main) |
| `[machines.*]` | each host: SSH host name, checkouts, installed agents, capabilities, job limit, worktree folder |
| `[plans.*]`, `[schedules.*]` | saved plans and when they run |
| `[notifications.*]` | file, command or webhook channels |
| `[chat]`, `[web]` | the chat page; the web server, token or `token_env` |
| `[aliases]` | the words you use ("machine 1") mapped to the machines above |

Agent invocations are templates, so any CLI whose interface you can describe can be used:

```toml
[agents.codex]
command = "codex"
args = ["exec", "-C", "{repo}", "-s", "{sandbox}", "--output-last-message", "{message_file}", "-"]
prompt_via = "stdin"        # stdin | arg | file
message_file = true
```

Placeholders: `{repo}` `{mode}` `{sandbox}` `{prompt_file}` `{message_file}` `{log_file}`
`{plan_id}` `{job_id}` `{plan_file}`. The prompt is delivered by stdin, an argument or a
file — it is never interpolated into a shell string.

Secrets (Git tokens, provider keys, `ISSUE_HUB_TOKEN`) do not belong in this file: they
stay on each worker.

## Commands

```bash
tessallite-bot run    --text '...' | --plan FILE      # interpret and execute a workplan
tessallite-bot amend  PLAN_ID --text '...' | --plan FILE   # attach an amendment, keep history
tessallite-bot status [PLAN_ID]                     # plan and job state
tessallite-bot logs   PLAN_ID [--job J1] [--follow]  # captured worker output
tessallite-bot stop   PLAN_ID [--job J1]            # stop a plan or one job
tessallite-bot resume PLAN_ID                       # re-open, re-adopting live workers
tessallite-bot approve PLAN_ID JOB_ID               # release a job waiting for approval
tessallite-bot run-saved NAME                       # start one run of a saved plan
tessallite-bot watch  [--once]                      # coordinator loop (runs schedules too)
tessallite-bot web    [--host H] [--port P]         # chat and configuration pages
```

## Tests

```bash
cd .. && python3 -m unittest discover -s tessallite_bot/tests
```

The suite covers the failure paths that matter (fake CLI output, a wrong Git remote, two
writers to one branch, an occupied host, a restart that must not double-launch, an empty
review reported as `BLOCKED`), protected and dynamic branches at every layer, fleet
placement and SSH dispatch, saved plans, schedules, approvals and notifications, the chat
(questions never start work), the configuration pages, and the map of every former console
feature.
