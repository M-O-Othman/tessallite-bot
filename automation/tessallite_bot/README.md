# tessallite-bot

Execute **one natural-language Tessallite workplan** across independent machines.

You describe what should happen — which coding agent, on which host, which issues, which
tests, whether to push, review or merge. `tessallite-bot` interprets that plan into concrete job
assignments, dispatches them over SSH, and reports what actually happened.

There is **no** built-in review/fix/merge workflow. Review and merge are actions you may put
in a plan, or add later as an amendment.

## Documentation

| Document | Contents |
|---|---|
| [`docs/USAGE.md`](../../docs/USAGE.md) | install, configure, write plans, run, observe, intervene, troubleshoot |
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
| `[git]` | the authoritative remote, the allowed-remote list, fetch/dirty policy |
| `[planner]` | which agent interprets plans, its system prompt, pass limit |
| `[worker]` | governing files, prompt extras, worktree/remote verification, lock names |
| `[dispatch]` | poll interval, one-job-per-machine limit, SSH timeouts |
| `[validation]` | allowed modes, branch/plan-mention rules, plan id prefix |
| `[gpt]` | the review bridge: command, arguments, timeout |
| `[agents.*]` | each agent CLI: binary, argument template, prompt delivery, sandbox per mode, output artefact |
| `[modes.*]` | what each task mode may do (write, branch, main) |
| `[machines.*]` | each host: SSH target, checkout path, installed agents, remote state dir |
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
tessallite-bot watch  [--once]                      # coordinator loop over running plans
```

## Tests

```bash
cd .. && python3 -m unittest tessallite_bot.tests.test_orchestrator -v
```

22 tests covering the failure paths that matter: fake CLI output, a wrong Git remote, two
writers to one branch, an occupied host, a restart that must not double-launch, a missing
GPT findings file (reported as `BLOCKED`, never as an approval), worktree isolation, and
the guarantee that worker artefacts never land in a user's checkout.
