# Tessallite Bot

<img src="docs/brand/tessallite-img-64.png" alt="" width="48" align="right">

Run an AI development team through one conversation.

You talk to a **Chief of Staff**. It understands what you ask, assigns the work to named
**Bots** (coding team members on your machines) and **tools** (GPT review, merge, tests), and
keeps you informed in the same conversation. Recurring work, such as reviewing and fixing
pushed branches until they can be merged, runs as a **routine** you switch on or off.
Everything it tells you is backed by a recorded event.

## What you see

- **Left:** your team, each member with a picture, a role and one line about what they are doing.
- **Centre:** the conversation with the Chief of Staff, with the loop's progress told as short
  event lines, and questions for you as buttons.
- **Right:** the live network of the team at work, routines with their switches, what needs
  you, what is running, the branches in the loop and what comes next.

## Quick start

```bash
python -m venv ~/.venv/tessallite-bot
~/.venv/tessallite-bot/bin/pip install -e '.[test]'

mkdir -p ~/.config/tessallite-bot
cp automation/tessallite_bot/config.example.toml ~/.config/tessallite-bot/config.toml
# edit machines, harnesses, projects, Bots and routines; put the web token in
# ~/.config/tessallite-bot/.env as TESSALLITE_BOT_WEB_TOKEN=...

~/.venv/tessallite-bot/bin/tessallite-bot web     # http://<host>:8123/
```

Run it as a service with [`deploy/systemd/tessallite-bot-web.service`](deploy/systemd/tessallite-bot-web.service)
(see [deployment](docs/architecture/deployment.md)).

## Tests

```bash
python -m pytest
```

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
- [Architecture](docs/architecture/overview.md)
- [User guide](docs/guides/user-guide.md) and [command line and configuration](docs/guides/usage.md)
- [Current plan](work/team-experience-plan.md)

## Licence

Proprietary. Copyright (c) 2026 Mohammed Othman. All rights reserved. See [LICENSE](LICENSE).
