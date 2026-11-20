# Components

All code is in `automation/tessallite_bot/`. One module, one responsibility.

## Conversation and presentation (`web/`)

| Module | Responsibility |
|---|---|
| `web/app.py` | FastAPI application, token check, background scheduler (coordinator tick, loop driver tick, narrator) |
| `web/routes_conversation.py` | conversation entries, owner messages, decision answers, routine switches, Chief of Staff profile, suggestion chips |
| `web/chief_front.py` | the Chief of Staff front door: prompt, facts, model call, one message at a time, fallback |
| `web/chief_actions.py` | what the Chief of Staff's actions and the owner's decision buttons do (cards, enrolment, routine save) |
| `routine_design.py` | checks and saves a routine definition for the page and the Chief of Staff; the tool catalogue |
| `content.py` | content files (prompts, sentences, page layouts) cached until they change |
| `scheduler.py` | one scheduler pass (jobs, routines, conversation lines) for the web timer and `watch` |
| `web/chief_chat.py` | the facts snapshot (`_snapshot`) and the single model call (`ask_model`) |
| `web/chat.py`, `web/routes_chat.py` | the earlier phrase-matched chat; now the fallback when the model is unreachable, and card actions (stop, resume, approve, dispatch) |
| `web/routes_operations.py` | the side panel feed (`operations.summary`) |
| `web/routes_bots.py` | PNG/JPEG pictures for Bots and the Chief of Staff |
| `web/routes_settings.py`, `web/routes_system.py` | configuration pages, validated saves with backups, machine probes |
| `web/routes_plans.py`, `routes_saved.py`, `routes_scenarios.py`, `routes_tools.py`, `routes_tasks.py`, `routes_setup.py` | plans, saved plans and schedules, routine definitions, tools, the task ledger, the setup wizard |
| `web/static/` | plain ES modules: `chat.js` (conversation), `workspace.js` (team column, side panel), `fleet-view.js` (fleet at work), `markdown.js` (safe renderer), `avatars.js`, `settings.js` |

## Team, conversation and routines

| Module | Responsibility |
|---|---|
| `conversation.py` | the persistent conversation per project and its decision cards |
| `narrator.py` | event lines, the team activity line and the per-branch loop line, all from `data/narration.toml` |
| `routines.py` | the owner's on/off switch per routine and the Routines panel rows |
| `operations.py` | the read model for the side panel: Bots, jobs, branches, the loop board |
| `task_ledger.py` | durable task records and the briefing counts |

## Work execution

| Module | Responsibility |
|---|---|
| `coordinator.py` | plans and jobs in SQLite, dispatch over SSH, result collection, recovery, the per-Bot model arguments |
| `planner.py` | turns an instruction into jobs with the planner harness; validates machines, Bots and harnesses |
| `worker.py` | runs one job on its machine: checkout and remote checks, dedicated worktree, the harness, branch evidence, `result.json` |
| `agents.py` | renders harness argument templates and runs the process; inserts a Bot's own model and effort |
| `fleet.py` | which job owns which branch across machines |

## The branch loop

| Module | Responsibility |
|---|---|
| `scenario_defs.py` | routine definitions and their policy (parsed from configuration) |
| `scenario_runs.py` | the routine queue: enqueue, claim (integration branch first, switches respected), complete, trust |
| `loop_driver.py` | the tick: claims steps, starts them through the adapters, collects outcomes, picks free fixers |
| `loop_adapters.py` | review, decision, fix and merge steps; review prompts; report verdict reading; guard rules |
| `loop_git.py` | exact SHAs, fork points, branch copies and the software merge |
| `loop_enrol.py` | enrol a pushed branch at its exact commit |
| `tool_registry.py`, `tool_execution.py`, `tool_invocation.py` | tool definitions, typed parameters, the ZIP executor |

## Configuration

| Module | Responsibility |
|---|---|
| `config.py` | loads and cross-validates the TOML file; machines, harnesses, Bots, tools, routines |
| `config_sections.py` | the section types (projects, Bots, Chief of Staff, saved plans, schedules, notifications) |
| `config_store.py` | table-level rewrites of the file, validated save, backups, reload |
| `models.py` | shared types (`AgentConfig`, `AgentContext`, `ConfigError`), copied to worker machines |
