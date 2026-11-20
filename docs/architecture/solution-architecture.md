# Solution architecture

Tessallite Bot runs a small software team made of AI assistants. You talk to one of them, the
**Chief of Staff**, in a chat page. The others, the **Bots**, write and fix code on your machines.
A **routine** is a repeated piece of work, such as "review every branch, fix what the review finds,
then merge it". The system runs routines for you and tells you what happened in the same chat.

This document explains how the solution is built, in two parts:

1. Which parts are **fixed code**, which parts are **AI**, and which parts are **your settings**.
2. What the repository **gives you ready-made**, and what **you set** to make it work on your
   own machines.

---

## Part 1. Code, AI and settings

### The three kinds of parts

| Kind | What it is | Behaves | Who changes it |
|---|---|---|---|
| **Fixed code** | The program itself | The same way every time. It follows rules, keeps records, starts and stops work, enforces limits | The maintainers, by changing the program |
| **AI** | Language models called by the program | Uses judgment. It reads, writes, reviews and proposes; its answers vary | No one directly. You shape it with instructions (prompts, role notes) |
| **Your settings** | One settings file plus a few small files on your controller machine | As you set them | You, through the Setup page (including its guided setup), or the Chief of Staff in chat |

One rule connects them: **the AI proposes; the code decides and acts.** Anything the AI suggests
is checked by fixed code against your settings before it takes effect. Actions that change work
(switching a routine on, merging, changing a Bot) wait for your button.

### The picture

The controller is in the middle of everything: even your chat with the Chief of Staff passes
through it. Every connection is shown in both directions where it goes both ways.

```
                                ┌──────────────────────────────┐
                                │ You                          │
                                └─────────┬───────────┬────────┘
                                          │           ▲
                                          │           │ A
                                          ▼           │
┌──────────────────────┐   B    ┌─────────────────────┴────────┐   C    ┌──────────────────────┐
│ Your settings        │───────►│ The controller        [CODE] │───────►│ Chief of Staff       │
│             [CONFIG] │◄───────│ runs routines, records       │◄───────│                 [AI] │
└──────────────────────┘        └─┬─┬───────┬──────────┬────┬─┬┘        └──────────────────────┘
                                  │ │       ▲          │    │ ▲
                    F             │ │       │          │    │ │
            ┌─────────────────────┘ │  D    │          │    │ │ E
            │                       │       │          │    │ │
            ▼                       ▼       │          │    ▼ │
┌──────────────────────┐      ┌─────────────┴──────┐   │  ┌───┴──────────────────┐
│ Issue tracker        │  G   │ Bots          [AI] │   │  │ Reviewer        [AI] │
│                      │◄─────│ write, fix, push   │   │  │ reads one commit     │
└──────────────────────┘      └───────┬─────┬──────┘   │  └───────┴──────────────┘
                                      │     ▲          │          ▲
                                      │ H   │          │J         │ I
                                      │     │          │          │
                                      ▼     │          ▼          │
                              ┌─────────────┴─────────────────────┬──────────────┐
                              │ Your Git repository                              │
                              └──────────────────────────────────────────────────┘
```

| | From → to | What travels |
|---|---|---|
| **A** | You → controller | Your messages and your button presses |
| | Controller → you | The Chief of Staff's replies, buttons to press, activity lines ("review started", "merged") |
| **B** | Settings → controller | Machines, projects, team, tools, routines and their rules, read before every action |
| | Controller → settings | Changes you approve (on the Setup page or with a button in chat), checked, then saved |
| **C** | Controller → Chief of Staff | Your message with the current facts; a review to decide; a Bot's question |
| | Chief of Staff → controller | A reply and proposed actions; a decision; an answer. The controller checks each one |
| **D** | Controller → Bots | A job: the branch, the task, the findings to fix, the rules to follow |
| | Bots → controller | The result: pushed, stopped with a question, or failed (with its unfinished work kept) |
| **E** | Controller → reviewer | A review request naming one exact commit |
| | Reviewer → controller | The review report, with findings counted by severity |
| **F** | Controller → issue tracker | Every finding of every review, recorded as soon as the report is read |
| **G** | Bots → issue tracker | Updates to those records: the fix and its evidence |
| **H** | Repository ⇄ Bots | Bots pull their branch and push their fixes |
| **I** | Repository → reviewer | The reviewer reads the exact commit it was asked about |
| **J** | Controller → repository | The controller merges approved branches into the integration branch (it also reads branch tips) |

### Where AI is used, and what fixed code does around it

| The AI does | Fixed code around it |
|---|---|
| **Chats with you** (Chief of Staff): answers, explains, proposes actions | Each proposed action is checked; actions that change work become buttons only you can press |
| **Turns your request into jobs** (who works on what, where) | Machines, projects, branches and permissions are checked; protected branches cannot be written |
| **Decides a review's outcome** (fix it, or ready to merge) | Your rule overrides a wrong decision: a CRITICAL or HIGH finding always goes to a fixer. If the Chief of Staff is unavailable, the rule decides whatever it can settle on its own |
| **Answers a Bot's question** during a fix | The answer is recorded; questions that change the product or the way of working come to you |
| **Reviews code** (the reviewer) | The review must name the exact commit and count its findings in a fixed format, or it does not count |
| **Writes and fixes code** (the Bots) | The Bot works only on its own branch, in its own copy of the code, within a time limit; its push must build on the reviewed commit; its unfinished work is kept if it stops |

Everything else is fixed code: the queue of branches, the order they are served, retries and
pauses, merging, keeping the integration branch trustworthy, recording findings in the issue
tracker, the activity lines in the chat, and the Setup page.

### One branch's journey through the review routine

| Step | Done by | What happens |
|---|---|---|
| 1. You add a branch | You, then **code** | The branch is queued at its current commit |
| 2. Review | **AI** (reviewer) | The reviewer reads that exact commit and lists findings by severity |
| 3. Record findings | **Code** | Each finding is registered in the issue tracker at once |
| 4. Decide | **AI** (Chief of Staff), checked by **code** | Fix it, or ready to merge. CRITICAL or HIGH always means fix |
| 5. Fix | **AI** (a Bot) | Fixes every finding within the branch's task, runs focused tests, pushes. Back to step 2 |
| 6. Merge | **Code** | Every branch ready at the same time is merged into the integration branch together |
| 7. Check the merge | **AI** (reviewer), **code** | One review covers the whole batch. Until it passes, nothing else merges |
| 8. Conflicts | **Code**, then **AI** | A branch that does not merge cleanly goes to a Bot to resolve the conflict, then back to step 2 |

Which steps exist, in what order, and which rule applies at each are **your settings** (the
routine). The steps above are the review routine as it ships.

---

## Part 2. What the repository gives you, and what you set

### What the repository gives you ready-made

| Item | Where | What it gives you | Do you change it? |
|---|---|---|---|
| **The program** | `automation/tessallite_bot/` | Everything in "fixed code" above | No |
| **Default wording and defaults** | `automation/tessallite_bot/data/*.toml` | The instructions given to the AI, the chat sentences, the roles (fixer, reviewer, DevOps, …), loop timings and limits | Rarely. These are sensible defaults; roles can be extended in your settings |
| **Example settings file** | `automation/tessallite_bot/config.example.toml` | A complete, commented settings file to copy | You copy it once and fill it in |
| **Sample routine (seed)** | `automation/tessallite_bot/data/seeds/sample_workday.toml`, `automation/scripts/seed_sample_workday.py` | The review, fix and merge routine, with three sample Bots, ready to add to your settings | You choose the project and the branch names; it starts switched off |
| **Team skills** | `skills/`, `skills/install.sh` | Shared working methods for the coding assistants (deep review, issue logging, …) | No; install them on each machine |
| **Service setup** | `deploy/systemd/`, `deploy/oracle-vm1/` | Running the program as a service, and a complete example deployment | You adapt names and paths |
| **Documentation** | `docs/`, `README.md` | The user guide and these architecture notes | No |

### What you set to make it work on your platform

Everything below lives on your controller machine, outside the repository, so updating the
program never overwrites it.

| You set | Where | Example of what you decide |
|---|---|---|
| **Your machines** | Settings file, `[machines.*]` | Which computers do the work, how to reach them, where their work folders are |
| **Your coding assistants** | Settings file, `[agents.*]` | Which assistant programs are installed (Codex, Claude Code, …) and how to start them |
| **Your projects** | Settings file, `[repositories.*]` | Repository address, main branch, protected branches, test command, rules for fixers, issue tracker |
| **Your team** | Settings file, `[chief]`, `[operators.*]` | Bot names, personalities, which machine each uses, which assistants and models, which roles |
| **Your tools** | Settings file, `[tools.*]` | Which reviewer reviews (for example GPT), which merge step merges |
| **Your routines and their rules** | Settings file, `[scenarios.*]` | The steps, the integration branch, which findings block a merge, whether ready branches merge together |
| **Role notes** | `roles/<role>.md` next to the settings file | Your own standing instructions for every Bot in a role, read at every job |
| **Secrets** | `.env` next to the settings file | The web page token and other keys. Never in the settings file or the repository |
| **Routine switches** | The Routines panel or the chat | Which routines run now |

The settings file is `~/.config/tessallite-bot/config.toml`. You can edit it through the Setup
page (including its guided setup) or the Chief of Staff. Every change is checked before it is saved, and a
broken change is refused with the reason. The [configuration guide](configuration.md) describes
every section, with an example of each.

### Getting started, in order

1. Copy `config.example.toml` to `~/.config/tessallite-bot/config.toml`, or run the guided setup.
2. Add your machines and the coding assistants installed on them.
3. Add your project, with its test command and its rules for fixers.
4. Add your Bots, and the reviewer and merge tools.
5. Put the web token in `.env`, and start the service.
6. Add the sample routine with `seed_sample_workday.py` (it starts switched off), and adjust its
   steps and rules.
7. Install the team skills on each machine (`skills/install.sh`).
8. Switch the routine on and tell the Chief of Staff which branch to add.

---

## For maintainers: where each part lives in the code

| Part | Main modules |
|---|---|
| Chief of Staff (AI calls) | `web/chief_chat.py`, `web/chief_front.py`, `web/chief_actions.py`, `planner.py`, `loop_questions.py` |
| Review decisions (AI call, then rules) | `loop_adapters.py` (`decide`, `guard`, `policy_outcome`) |
| Bots and reviewer at work (AI calls) | `worker.py`, `agents.py`, `tool_invocation.py` |
| Running routines (code) | `loop_driver.py`, `scenario_runs.py`, `merge_batch.py`, `loop_git.py` |
| Jobs and machines (code) | `coordinator.py`, `machine_awake.py`, `job_sweep.py` |
| Issue tracker (code) | `issue_hub.py` |
| Settings (code) | `config.py`, `config_sections.py`, `scenario_defs.py`, `roles.py`, `settings_schema.py`, `web/routes_settings.py`, `web/routes_limits.py`, `setup.py` |

More detail: [overview.md](overview.md), [loop-and-routines.md](loop-and-routines.md),
[guardrails.md](guardrails.md), [state-and-data.md](state-and-data.md).
