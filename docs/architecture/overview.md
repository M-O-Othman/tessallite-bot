# Architecture overview

Tessallite Bot lets one owner run an AI development team by talking to a Chief of Staff.
The governing product decisions are in [`../product/spec.md`](../product/spec.md); this
folder describes how the code delivers them.

## The system in one picture

```
 Browser (owner)                         linuxOX (controller)                      Worker machines
 ───────────────                         ────────────────────                      ───────────────
 conversation  ──POST /api/conversation──► chief_front ──model──► Chief of Staff
 side panel    ◄──GET  /api/conversation── conversation store ◄── narrator ◄── events
 routines      ──PUT  /api/routines/<id>─► routines (switches)
                                          │
                                          ▼
                                    loop_driver (tick) ── claims ──► scenario_runs (routine queue)
                                          │                               │
                                          ▼                               ▼
                                    loop_adapters ── plan ──► coordinator ── SSH + payload ──► worker.py
                                    (review, decide, fix,      (jobs, dispatch,                 (worktree, agent
                                     merge)                     collection)                      harness, result)
                                          │
                                          ▼
                                    loop_git (exact SHAs, software merge into the integration branch)
```

## Request paths

| The owner does | Path through the code |
|---|---|
| Sends a message | `routes_conversation` → `chief_front.submit` stores it, answers in a background thread: facts snapshot + recent conversation + action catalogue → model → `{reply, actions}` → validated actions (enrol, decision cards, plan preview, routine card) |
| Presses a decision button | `chief_front.decide` → `chief_actions.carry_out` (switch a routine, create and enrol a branch, change a Bot's model, save a routine) → a confirmation line |
| Switches a routine | `routines.switch` → the owner's switch in the database; `scenario_runs.claim` skips switched-off routines |
| Watches the loop | `app.start_background_scheduler` ticks the coordinator, the loop driver and the narrator; each recorded event becomes one line in the conversation |

## Documents

| Document | Contents |
|---|---|
| [configuration.md](configuration.md) | the configuration: where it lives, how its sections refer to each other, every section with an example |
| [solution-architecture.md](solution-architecture.md) | the solution in plain words: fixed code, AI and your settings; what the repository ships and what you set |
| [components.md](components.md) | every module, its one responsibility and its main callers |
| [state-and-data.md](state-and-data.md) | database tables, files on disk, what is configuration and what is runtime data |
| [execution-and-machines.md](execution-and-machines.md) | dispatch over SSH, the worker, worktrees, locks, harnesses, Windows WSL machines |
| [loop-and-routines.md](loop-and-routines.md) | routines as event, task, tool and outcome graphs; the branch review and fix loop |
| [conversation-and-narration.md](conversation-and-narration.md) | the Chief of Staff front door, decision cards, event lines, the side panel |
| [guardrails.md](guardrails.md) | what software enforces regardless of any model |
| [deployment.md](deployment.md) | running the service, configuration locations, adding a machine |

## Principles that shape the code

1. **The experience is the target; governance helps it.** Records, guards and evidence exist so
   that what the team says is true; they surface only when they stop something.
2. **Configuration, not code, describes the site.** Machines, harnesses, projects, Bots, tools
   and routines live in one TOML file; the code names no host, path or model.
3. **Sentences are content.** Prompts, event lines, branch lines and activity lines live in
   `automation/tessallite_bot/data/*.toml`.
4. **The model describes and proposes; software decides and acts.** Every action a model
   proposes is validated; work-changing actions wait for the owner's button.
