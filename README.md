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

## What you see

- **Left:** your team, each member with a picture, a role and one line about what they are doing.
- **Centre:** the conversation with the Chief of Staff, with the loop's progress told as short
  event lines, and questions for you as buttons. Chat history archives old messages (by date,
  or by telling the Chief "clear chat"), lists them and restores them.
- **Right:** the fleet at work (the stages with their lane counts and who is doing what, the test
  queue, the deploy machine, the test stack and Windows testing; Open the fleet board shows the
  whole map), routines with their switches, what needs you, what is running, the branches in the loop
  as compact cards (completed ones marked, with Clear completed) and what comes next. **All
  tasks** opens every task with its make, review, fix and merge stages; **Loop flowchart** draws
  the running routine with the branches at each step, where you are brought in and why, and the
  limits in force. Each loop decision of the Chief of Staff reads a case file (earlier reviews,
  repeating findings, notes, questions and your answers) and may ask you the first time a finding
  needs your decision.

The Chief of Staff can change settings and routines from the conversation: it shows each change
before and after, and nothing is saved until you press Save (`settings_change.py`).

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

## Quick start

```bash
python -m venv ~/.venv/tessallite-bot
~/.venv/tessallite-bot/bin/pip install -e '.[test]'

mkdir -p ~/.config/tessallite-bot
cp automation/tessallite_bot/config.example.toml ~/.config/tessallite-bot/config.toml
# edit machines, harnesses, projects, Bots and routines

# the access token: [web].token_env in the example names this variable
echo "TESSALLITE_BOT_WEB_TOKEN=$(python -c 'import secrets; print(secrets.token_urlsafe(32))')" \
  >> ~/.config/tessallite-bot/.env
chmod 600 ~/.config/tessallite-bot/.env

~/.venv/tessallite-bot/bin/tessallite-bot web     # http://<host>:8123/
```

Open the page, select the gear (Setup), then System, **Access**, and paste the token there. Without a token
the server only starts on 127.0.0.1.

Then tell the Chief of Staff what you want: "build a routine that reviews every branch I add"
designs a routine with you; "add branch my-task to the loop" queues a branch. A routine runs
only while its switch is on (Routines panel).

The Chief of Staff attends every merge into the integration branch: it resolves a
straightforward conflict without a new review of the branch, and reconciles a deep one too, keeping
what both sides meant; it asks you, on one card per branch, only when both cannot hold together. A converged branch is never
reviewed again in full; its open findings follow it to the integration branch, which is trusted,
and takes the next merge, only once it has converged.

Every finding of a loop review is registered in the project's Issue Hub as soon as the review
is read, and the fixer is given the record IDs (`issue_hub_project` on the project;
`tessallite-bot hub-sync` registers findings missed while the Hub was down).

A fix stopped by a provider error (capacity, rate or usage limit) keeps its unfinished work
for the next attempt and does not use up the step's attempts; a harness out of usage is left
until its limit ends, and the Bot (or the Chief of Staff, `[planner] fallback_agents`) carries on
with its next allowed harness. Every process and container a job starts ends with the job, and
so does the job's scratch folder. Every agent works alone: no subagents and no other worktrees
(the prompt says so and the shipped Codex and Claude harnesses switch subagents off). See
the [user guide](docs/guides/user-guide.md).

Run it as a service with [`deploy/systemd/tessallite-bot-web.service`](deploy/systemd/tessallite-bot-web.service)
(see [deployment](docs/architecture/deployment.md)). Restart it with
`tessallite-bot service drain --restart` (merges and decisions under way finish first and no new
one starts; reviews, fixes and other jobs keep starting, run on the machines and are collected after
the restart; nothing is killed), pause
it with `--pause` and `service resume`; a restart asked while paused restarts and stays paused.
A changed settings file is read without a restart, while the checkout is the commit the service
runs; settings and prompts committed with newer code wait for the restart onto that code.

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
| `deploy/` | service unit template |
| `docs/` | product, architecture, guides, decisions, verification, brand ([index](docs/README.md)) |
| `work/` | delivery plans |

## Documentation

- [Product requirements](docs/product/requirements.md) and the governing [specification](docs/product/spec.md)
- [Solution architecture](docs/architecture/solution-architecture.md): fixed code, AI and your settings; what the repository ships and what you set
- [Configuration guide](docs/architecture/configuration.md): every settings section, how they refer to each other, with examples
- [Architecture](docs/architecture/overview.md)
- [User guide](docs/guides/user-guide.md) and [command line and configuration](docs/guides/usage.md)
- [Current plan](work/team-experience-plan.md)

## Licence

Proprietary. Copyright (c) 2026 Mohammed Othman. All rights reserved. See [LICENSE](LICENSE).
