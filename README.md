# tessallite-bot

> **Governing specification:** [docs/SPEC.md](docs/SPEC.md) (v3, team experience). Owner requirement: [docs/requirements-hl.md](docs/requirements-hl.md). Current work: [work/team-experience-plan.md](work/team-experience-plan.md).

The Tessallite runtime workplan orchestrator. You describe the work in your own words; a
Team Lead (the internal planner) turns it into jobs for independent, named Bots. Each Bot
has a permanent identity, a custom PNG avatar, an assigned machine, supported coding harnesses
(Codex, Claude Code, pi, OpenCode), and its own working instructions. GPT review and the
Chief of Staff are callable tools rather than separate Bots. Jobs run over SSH;
the coordinator records actual exit codes, commits and output.

* **Workspace** (`/`): one conversation with the Chief of Staff, a persistent Bot team roster,
  and a compact live work/queue panel. Plans are named by their real instructions and explained
  in words; opaque ids and precise timestamps are hidden behind Details. No individual Bot chats.
  Click **Automation** to configure scenarios and reusable tools. Status questions never start work.
  Unrecognised questions are answered by the Chief of Staff using a bounded, read-only
  coordinator snapshot. Requests to change code still use the existing preview/confirmation.
* **My Bots** (`/settings#operators`): manage each Bot, choose its machine and available
  harnesses, and upload/replace/remove a private PNG avatar (2 MB maximum). Other settings
  cover machines, projects, saved plans, schedules and notifications in the existing TOML file.
* **Saved plans**: recurring workflows written in your own words and run on a schedule, with a
  helper that checks them before they are saved. No workflow is built into the code.
* **Sample workday seeding**: preview and seed the optional sample review/fix/merge
  scenario with `python3 automation/scripts/seed_sample_workday.py`.
  See [sample seed instructions](docs/sample-workday-seed.md); apply never queues a
  fake branch or changes an external Tool.
* **Scenarios** (/automation): optional project-scoped Event → Task → Tool → Outcome graphs.
  The web server runs enabled scenarios through four generic adapters: GPT review, Chief of
  Staff decision (checked against the scenario's own policy), fixer Bot, and a software merge
  into a trust-gated integration branch. Queue a branch from chat: `add branch <name> to the
  loop`. See docs/enhancements/scenario-contract.md.
* **Universal tasks**: every task has an owner, status, blocker, outcome, evidence,
  follow-up and durable history. GET /api/tasks/brief gives a PM-style update.
  See docs/enhancements/universal-task-engine.md for the contract and caveats.
* **Tools**: reusable capabilities in the same Automation screen (collapsed by default).
  Chief of Staff proposes typed inputs from the task. ZIP has a safe local adapter; the
  review, decision, fixer and merge adapters run only as scenario steps.
* **Branch rules**: fixed or dynamic branch names; `main` and every protected branch are
  preserved unless the configuration allows a write for that repository.
* **Fleet**: any configured machine can run work; one writer per branch across the fleet.

## Documentation

| Document | Contents |
|---|---|
| [docs/user-guide.md](docs/user-guide.md) | using the chat, the configuration pages, saved plans, branches and the fleet |
| [docs/USAGE.md](docs/USAGE.md) | install, configure, the command line, troubleshooting |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | components, the life of a plan, concurrency, recovery |
| [docs/ui-specs.md](docs/ui-specs.md) | interface specification, including the map of every former console feature |
| [docs/Tessallite_Runtime_Workplan_Orchestrator_Spec_v2.md](docs/Tessallite_Runtime_Workplan_Orchestrator_Spec_v2.md) | the governing specification (with the saved-plan amendment) |
| [docs/VERIFICATION_LOG.md](docs/VERIFICATION_LOG.md) | every test and live run, with evidence |
| [docs/SPEC-REVIEW.md](docs/SPEC-REVIEW.md) | the earlier review against both specifications |
| [docs/known_issues.md](docs/known_issues.md) | defects found and their resolution |
| [docs/questions/questions_chat-interface.md](docs/questions/questions_chat-interface.md) | open product questions |
| [work/chat-interface-and-fleet-plan.md](work/chat-interface-and-fleet-plan.md) | the plan and roster of the chat, saved-plan, branch and fleet work |

## Layout

```
automation/tessallite_bot/
  cli.py              commands: run, amend, status, logs, stop, resume, approve, run-saved, watch, web
  config.py           load and cross-validate the configuration
  config_sections.py  repositories, saved plans, schedules, notifications, chat
  config_store.py     write one table of the file, validated, with backups
  planner.py          one planning pass, then deterministic validation
  coordinator.py      state, dispatch, recovery, amendments, approvals
  fleet.py            machine choice, job limits, one writer per branch
  branches.py         protected branches and dynamic names (shipped to workers)
  saved_plans.py      saved-plan validation, templates, constraints
  schedules.py        schedules, series, stop conditions
  notify.py           file, command and webhook notifications
  worker.py           runs on the machine: lock, checks, agent, result.json
  agents.py           argument-template driven agent adapters
  data/               chat phrases, page fields, plan templates (content, not code)
  web/                FastAPI server, chat and configuration pages
  tests/              unit and API tests
docs/                 user guide, usage, architecture, specifications, verification log
```

## Quick start

```bash
mkdir -p ~/.config/tessallite-bot
cp automation/tessallite_bot/config.example.toml ~/.config/tessallite-bot/config.toml
chmod 600 ~/.config/tessallite-bot/config.toml
$EDITOR ~/.config/tessallite-bot/config.toml      # machines, repositories, agents

automation/tessallite_bot/bin/tessallite-bot status
automation/tessallite_bot/bin/tessallite-bot web  # then open http://<host>:8123/
```

Secrets (the web token, webhook addresses) go in `~/.config/tessallite-bot/.env`, never in
the configuration file or this repository.

## Tests

```bash
cd automation
python3 -m unittest discover -s tessallite_bot/tests
```

## Repository

Remote: `https://git.tessallite.io/tessallite/tessallite-bot.git` (`origin`). Work is
committed on `main`. git.tessallite.io pushes every commit (and every 8 hours) to the private
GitHub mirror `https://github.com/M-O-Othman/tessallite-bot` through a Gitea SSH push mirror;
the GitHub side accepts it with a write deploy key limited to that repository. Never push to
the GitHub mirror directly.
