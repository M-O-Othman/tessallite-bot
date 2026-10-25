# tessallite-bot

`tessallite-bot` — Tessallite Runtime Workplan Orchestrator.

A small Python CLI that executes **one free-form workplan** across independent machines:
the user says what should happen (which coding agent, on which host, which issues, which
tests, whether to push, review or merge), and the coordinator interprets that plan into
concrete job assignments, dispatches them over SSH, and reports actual results.

There is **no** predefined review/fix/merge workflow: review and merge are actions the user
may include in a plan or add later as an amendment.

Everything about the sites — hosts, repositories, agents, agent flags, task policies,
limits — is **configuration**. The package contains no machine, repository or agent fact
and refuses to guess a missing declaration.

## Documentation

| Document | Contents |
|---|---|
| [docs/USAGE.md](docs/USAGE.md) | install, configure, write plans, run, observe, intervene, troubleshoot, the web console |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | components, the life of a plan, concurrency, recovery, extension points |
| [docs/VERIFICATION_LOG.md](docs/VERIFICATION_LOG.md) | every test performed, with evidence and the defects it found |
| [docs/UI-SPEC-CONFORMANCE.md](docs/UI-SPEC-CONFORMANCE.md) | how the console maps to the UI design specification, section by section |
| [docs/SPEC-REVIEW.md](docs/SPEC-REVIEW.md) | full review against both specifications: what conforms, the open gaps, and the recommended order of work |
| [docs/Tessallite_Runtime_Workplan_Orchestrator_Spec_v2.md](docs/Tessallite_Runtime_Workplan_Orchestrator_Spec_v2.md) | the governing specification (rev 2.0) |
| [automation/tessallite_bot/IMPLEMENTATION_PLAN.md](automation/tessallite_bot/IMPLEMENTATION_PLAN.md) | verified environment facts and the design decisions behind the code |
| [automation/tessallite_bot/README.md](automation/tessallite_bot/README.md) | package quick reference |

## Layout

```
automation/tessallite_bot/
  cli.py          the commands: run, amend, status, logs, stop, resume, watch, web
  config.py       load and cross-validate the configuration (including [web])
  models.py       shared types
  planner.py      one planning pass, then deterministic validation
  coordinator.py  the scheduler: state, locks, dispatch, recovery, amendments
  worker.py       runs on the target host: lock, checks, agent, result.json
  agents.py       argument-template driven adapters
  gpt_bridge.py   the optional review bridge
  web/            FastAPI server and minimalist corporate dashboard UI
  config.example.toml   the annotated configuration template
  tests/          unit tests for orchestrator and web API (57 in total)
docs/             usage, architecture, verification log, UI conformance, the governing spec
```

## Quick start

```bash
cp automation/tessallite_bot/config.example.toml ~/.config/tessallite-bot/config.toml
$EDITOR ~/.config/tessallite-bot/config.toml          # machines, repos, agents, policies

automation/tessallite_bot/bin/tessallite-bot status
automation/tessallite_bot/bin/tessallite-bot run --text 'Use Codex on cleo to list the open issues.'

# Start the web dashboard and REST API (binds to host or 127.0.0.1, port 8123)
automation/tessallite_bot/bin/tessallite-bot web
```

Tests: `cd automation && python3 -m unittest discover -s tessallite_bot/tests -v`

## Status

Implemented and exercised on a real codebase with the real agent CLIs (codex, Claude Code,
pi) — see [docs/VERIFICATION_LOG.md](docs/VERIFICATION_LOG.md) for the evidence, the four
defects the runs found, and what is still unverified (SSH transport end-to-end, a live
review action, the Issue Hub path, a writing job).
