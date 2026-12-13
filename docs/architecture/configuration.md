# Configuration guide

Everything that makes Tessallite Bot work on your machines is configuration: which computers
do the work, which coding assistants run there, which projects they work on, who is on the
team, and which routines run. The program itself has no built-in machines, projects, Bots or
routines. If something the program needs is not configured, the program stops and names
what is missing; it never guesses.

This guide describes where the configuration lives, how the parts refer to each other, and
what each part contains, with an example for each.

---

## 1. Where the configuration lives

```
~/.config/tessallite-bot/          on the controller machine, outside every repository
├── config.toml                    the settings file: everything in sections 3 to 7 below
├── .env                           secrets, one NAME=value per line
└── roles/
    ├── fixer.md                   your standing instructions for every Bot holding a role
    └── <role>.md

automation/tessallite_bot/         in the repository, shipped with the program
├── config.example.toml            a complete, commented settings file to copy once
└── data/
    ├── roles.toml                 the shipped roles (fixer, reviewer, DevOps, ...)
    ├── loop_prompts.toml          routine wording, waits, retries and limits
    ├── chief_prompts.toml         the Chief of Staff's instructions
    ├── narration.toml             the activity lines shown in the chat
    └── seeds/sample_workday.toml  the sample routine and three sample Bots
```

| File | Holds | Changed by | Survives a program update |
|---|---|---|---|
| `config.toml` | Machines, harnesses, projects, team, tools, routines, plans | You: the Setup page and its guided setup, the Chief of Staff, or a text editor | Yes |
| `.env` | The web page token and any other secret | You, in a text editor | Yes |
| `roles/<role>.md` | Your own rules for one role | You: Setup > Team and machines > Roles | Yes |
| `data/*.toml` | Default wording, roles, loop timings | The maintainers | No: updated with the program |

**What wins.** A role you declare in `config.toml` with the same name as a shipped role
replaces the fields you set and keeps the rest. Everything else in `data/*.toml` is the
program's own default; there is no copy of it in your settings.

**Secrets never go in `config.toml`.** The settings file names the environment variable that
holds a secret (for example `token_env = "TESSALLITE_BOT_WEB_TOKEN"`); the value is in `.env`.
Git credentials and model provider keys stay on each worker machine, in that machine's own
assistant and Git setup.

---

## 2. How the sections refer to each other

Sections refer to each other by id: the name after the dot in the section header. In
`[machines.linuxOX]` the id is `linuxOX`; a Bot uses it with `machine = "linuxOX"`. Every
reference is checked when the file is loaded. A reference to an id that does not exist is
refused with the section and field named.

```
                                 ┌────────────────────────────┐
                                 │ Routine                    │
                                 │ [scenarios.<id>]           │
                                 └──────┬───────────────┬─────┘
                  steps.*.tool          │               │           projects
             ┌──────────────────────────┘               └────────────────────────┐
             │                                                                   │
             ▼                                                                   ▼
┌──────────────────────────┐                                      ┌────────────────────────────┐
│ Tool                     │                                      │ Project                    │
│ [tools.<id>]             ├────────────────────┐                 │ [repositories.<id>]        │
└────────────┬─────────────┘                    │                 └──────────────┬─────────────┘
             │                                  │                                ▲
             │ agent                            │ fixer tools pick               │ repo /
             │ (reviews)                        │ a free Bot whose               │ checkouts
             │                                  │ role may fix                   │
             ▼                                  │                                │
┌──────────────────────────┐  agents            │                 ┌──────────────┴─────────────┐
│ Harness                  │◄───────────────────┼─────────────────┤ Machine                    │
│ [agents.<id>]            │                    │                 │ [machines.<id>]            │
└────────────┬─────────────┘                    │                 └──────────────┬─────────────┘
             ▲                                  │                                ▲
             │                                  │                                │
             └──────────────────────────┐       │                                │
               allowed_harnesses        │       │                                │
                                        │       ▼                     machine    │
┌────────────────────┐           ┌──────┴───────┴─────────────┐                  │
│ Role               │   roles   │ Bot                        ├──────────────────┘
│ [roles.<id>]       │◄──────────┤ [operators.<id>]           │
└────────────────────┘           └────────────────────────────┘
```

| Field | In | Points to | Meaning |
|---|---|---|---|
| `steps.<event>.tool` | Routine | Tool | Which tool carries out this step |
| `projects` | Routine | Project | Which projects the routine may work on |
| `agent` | Tool | Harness | Which assistant program a review tool runs |
| `agents` | Machine | Harness | Which assistant programs are installed on that machine |
| `repo`, `checkouts` | Machine | Project | Where that machine keeps its copy of each project |
| `machine` | Bot | Machine | The one machine the Bot works on |
| `allowed_harnesses`, `preferred_harness` | Bot | Harness | Which assistant programs the Bot may use, and which first |
| `roles` | Bot | Role | What kind of work the Bot takes on |

A fix step does not name a Bot. Its tool picks the next free Bot whose role allows fixing
(the shipped `fixer` role does), so adding a Bot adds capacity without changing any routine.

---

## 3. The working environment

### Machines: `[machines.<id>]`

One section per computer that does work. The controller reaches each one over SSH by host
name; IP addresses are refused.

| Field | Meaning |
|---|---|
| `enabled` | `false` keeps the machine out of all work without deleting it |
| `ssh`, `ssh_user`, `ssh_options` | How to reach it |
| `local` | `true` when the machine is the controller itself |
| `agents` | Harness ids installed on it |
| `repo` | Its copy of the default project |
| `checkouts` | Its copies of other projects: `{ project-id = "/path" }` |
| `worktree_root`, `create_worktree`, `cleanup_worktree` | Give each job its own working copy under `worktree_root`, and remove it afterwards |
| `max_jobs` | Jobs it runs at once (default: `[dispatch].max_jobs_per_machine`) |
| `capabilities` | Free words a job may require, for example `["docker", "gpu"]` |
| `remote_shell`, `worker_launch`, `keep_awake` | For Windows machines running WSL: `"windows-wsl"`, `"systemd-user"`, `true` |
| `python`, `remote_state_dir` | The Python to run the worker with, and where it keeps its files |

```toml
[machines.cleo]
enabled = true
ssh = "cleo"
ssh_user = "oz"
agents = ["codex", "claude"]
repo = "/work/my-code/tessallite-workspace/tessallite-workspace"
worktree_root = "/work/my-code/tessallite-workspace/bot-worktrees"
create_worktree = true
max_jobs = 1
python = "python3"
remote_state_dir = "~/.local/share/tessallite-bot"
local = false
```

`[aliases]` maps the words you use to machine ids: `"workstation" = "linuxOX"`.

### Harnesses: `[agents.<id>]`

A harness is a coding assistant program (Codex, Claude Code, ...) and the exact way to start
it. The program fills the placeholders `{repo}`, `{mode}`, `{sandbox}`, `{prompt_file}`,
`{message_file}`, `{model}` and `{effort}` for each job.

| Field | Meaning |
|---|---|
| `command`, `args` | The program and its arguments |
| `prompt_via` | How the task reaches it: `"stdin"`, `"arg"` or `"file"` |
| `message_file` | `true` when the arguments make it write its final answer to `{message_file}` |
| `timeout_seconds` | The longest a job may run |
| `sandbox_by_mode`, `extra_args_by_mode` | Extra limits for each work mode (read only, code) |
| `model_args`, `effort_args` | How a Bot's own model and effort are passed |
| `defaults_file`, `default_model_key` | Where the harness keeps its own default model, shown on the Bot cards |
| `output_file`, `require_nonempty_output`, `prompt_content` | For a review harness: the report file, refuse an empty report, give it the task text only |

```toml
[agents.codex]
command = "codex"
args = ["exec", "--skip-git-repo-check", "-C", "{repo}", "-s", "{sandbox}",
        "--output-last-message", "{message_file}", "-"]
prompt_via = "stdin"
message_file = true
timeout_seconds = 3600
model_args = ["-m", "{model}"]
effort_args = ["-c", "model_reasoning_effort={effort}"]

[agents.codex.sandbox_by_mode]
read = "read-only"
code = "workspace-write"
"main-write" = "workspace-write"
```

### Work modes: `[modes.<id>]`

The coarse limits a job runs under. The shipped example has three:

| Mode | Writes | May touch a protected branch |
|---|---|---|
| `read` | No | No |
| `code` | Yes, on a named branch | No |
| `main-write` | Yes, on a named branch | Only when the project allows that branch |

### Running behaviour: `[dispatch]`, `[worker]`, `[paths]`

These have working values in the example and rarely change.

| Section | Typical changes |
|---|---|
| `[dispatch]` | `max_jobs_per_machine`, SSH and command timeouts |
| `[worker]` | `governing_files` every assistant must read first (`AGENTS.md`, `CLAUDE.md`); `protected_branches` for every project; `extra_instructions` added to every job |
| `[paths]` | Where the controller keeps its database, plans and work files |

---

## 4. Projects: `[repositories.<id>]`

One section per Git repository the team works on. `main` is always protected.

| Field | Meaning |
|---|---|
| `display_name`, `description` | How the project is shown |
| `default` | `true` for the project a request means when it names none |
| `remote_url`, `allowed_remotes` | Where the code lives. A worker refuses a copy whose origin is not in this list |
| `base_branch` | The branch new work starts from |
| `protected_branches` | Branches no job writes; names or patterns such as `"release/*"` |
| `allow_protected_writes` | Protected branches a `main-write` job may still write |
| `branch_pattern` | How new branch names are made: `{plan_id}`, `{task}`, `{date}`, ... |
| `instructions` | Your rules for every job on this project: test commands, push rules, where scratch files go |
| `ci_command`, `deploy_command` | How to run the project's checks and deploy it |
| `review_repository`, `review_by` | Where the reviewer reads the code: the hosted repository, or the change pasted into the review (`"diff"`) when the reviewer cannot reach the remote |
| `issue_hub_project`, `issue_hub_repository`, `issue_hub_command` | The issue tracker where every review finding is recorded |
| `owner_documents` | Path patterns of the owner's documents (`*` also matches `/`); a branch that changes one is not merged until the owner decides |

```toml
[repositories.tessallite]
display_name = "Tessallite Workspace"
default = true
remote_url = "https://git.example.com/team/workspace.git"
allowed_remotes = ["https://git.example.com/team/workspace.git"]
review_repository = "team/workspace-mirror"
base_branch = "main"
protected_branches = ["main", "release/*"]
allow_protected_writes = []
branch_pattern = "bot/{plan_id}-{task}"
issue_hub_project = "workspace"
issue_hub_repository = "workspace"
issue_hub_command = ["issue"]
instructions = """
Run focused tests only: the tests of the code you changed and of its direct callers.
Push with `git push origin HEAD:<branch>`; never force-push.
"""
```

A routine's integration branch must not be protected: the routine merges into it.

---

## 5. The team

### Chief of Staff: `[chief]`

| Field | Meaning |
|---|---|
| `display_name`, `avatar` | Name and picture in the chat |
| `personality`, `instructions` | How it speaks, and your standing instructions to it |
| `watch_interval_minutes` | How often it looks over running work unprompted |
| `harness_models.<harness>` | The model and effort it asks of its harness and of each harness it moves to when limited (`[planner] agent`, `fallback_agents`); empty: the harness default. The harness must have `model_args` / `effort_args`. |

```toml
[chief]
display_name = "Elkabeer"
personality = "Brief and exact. States what happened, then what it proposes."

[chief.harness_models.codex]
model = "gpt-6.1-sol"
effort = "xhigh"
```

### Bots: `[operators.<id>]`

The id is permanent and used in records; the display name is what you see and can change.

| Field | Meaning |
|---|---|
| `display_name`, `avatar`, `description`, `personality` | How the Bot is shown and how it works |
| `machine` | The machine it works on |
| `allowed_harnesses`, `preferred_harness` | The assistant programs it may use, and its first choice |
| `harness_models.<harness>` | The model and effort to use with each harness (empty: the harness default) |
| `roles` | Its roles (default: `["fixer"]`) |
| `instructions` | Standing instructions for this Bot only |

```toml
[operators.atlas]
display_name = "Hazal20m"
avatar = "compass"
machine = "linuxOX"
allowed_harnesses = ["claude", "codex"]
preferred_harness = "codex"
roles = ["fixer", "reviewer"]
description = "Fixer and self-reviewer"
personality = "Methodical and calm. Fixes the root cause and explains each change in one sentence."

[operators.atlas.harness_models.codex]
model = "gpt-6.1-sol"
effort = "xhigh"
```

### Roles: `[roles.<id>]` and `roles/<role>.md`

The program ships seven roles (`data/roles.toml`): Chief of Staff, fixer, reviewer, external
reviewer, DevOps, front-end designer, business analyst. A role lists the actions it allows and
carries instructions every holder receives. You can:

- add a role, or change a shipped role's fields, with a `[roles.<id>]` section;
- give every holder of a role your own rules in `roles/<role>.md` (Setup > Team and machines > Roles).

```toml
[roles.security_reviewer]
label = "Security reviewer"
description = "Reviews a branch for tenant, permission and data exposure defects."
actions = ["run_review", "report_findings", "ask_chief"]
modes = ["read"]
tools = ["git"]
```

A Bot is given fixes only when one of its roles allows the action `address_findings`.

---

## 6. Automation

### Tools: `[tools.<id>]`

A tool is a named action a routine step uses. Each tool is backed by one of four built-in
adapters, which fix what the tool can report. The member who carries out a step must hold the
action it needs (`[step_actions]` in `data/roles.toml`: `chief_merge` needs the Chief of Staff's
`merge`, `fixer_bot` a Bot role with `address_findings`); a routine that breaks this is refused
when the settings load:

| Adapter | Does | Reports |
|---|---|---|
| `gpt_bridge` | Reviews one exact commit with a review harness | `reported`, `failed` |
| `chief_of_staff` | Asks the Chief of Staff to decide on a report | The outcomes the step declares |
| `fixer_bot` | Gives the work to the next free fixer Bot | `pushed`, `failed` |
| `chief_merge` | The Chief of Staff merges the converged commit into the integration branch: resolves a straightforward conflict, asks the owner about a deep one | `merged`, `failed`, and optionally `change_requested` |

| Field | Meaning |
|---|---|
| `label`, `description` | How the tool is shown, and what it promises |
| `adapter` | One of the four above |
| `enabled` | `false` stops every step that uses it |
| `projects` | Projects it may be used on |
| `agent` | For `gpt_bridge`: the review harness to run |

```toml
[tools.tessallite_review]
label = "GPT deep review (Tessallite)"
description = "Review an exact commit and return findings classified CRITICAL, HIGH, MEDIUM or LOW."
adapter = "gpt_bridge"
enabled = true
projects = ["tessallite"]
agent = "gpt_linuxox"
```

### Routines: `[scenarios.<id>]`

A routine is a set of **steps**. Each step is named by the event that starts it, says what is to
be done (`task`), names the tool that does it (`tool`), and links each result the tool can
report (`outcomes`) to the next step. Three endings exist: `$done`, `$blocked` (stops and tells
you), `$pause` (waits for you). Loops are intended: a fixed branch goes back to review.

**Routine fields**

| Field | Meaning |
|---|---|
| `enabled` | Whether it runs. A new routine starts switched off |
| `projects` | The projects it works on |
| `description` | One sentence shown on the Routines panel |
| `start_event` | The step a new branch starts at |
| `integration_branch` | The branch reviewed work is merged into |
| `max_fixers` | Bots fixing at once for this routine (default: every free one) |

**Rules: `[scenarios.<id>.policy]`.** The rules are enforced by the program; the Chief of
Staff's decision cannot override them.

| Field | Meaning |
|---|---|
| `blocking_severities` | Findings that always send the branch to a fixer, for example `["CRITICAL", "HIGH"]` |
| `minor_severities` | Findings that do not block a merge but are still fixed |
| `approving_outcomes` | Decisions refused while a blocking finding exists |
| `clean_outcomes` | Decisions refused while any finding exists |
| `waiver_outcomes` | Decisions that need a written reason and no blocking finding |
| `fallback_outcome` | What a refused decision becomes, for example `"needs_fix"` |
| `trust_outcomes` | Decisions that mark the integration branch trusted |
| `integration_start_event` | The step where the integration branch's own review starts |
| `merge_requires_trusted_integration` | Merge only while the integration branch is trusted |
| `merge_in_batches` | Merge converged branches into the batch branch, then land the batch in the integration branch at once under one review |

**Example: the review, fix and merge routine.** The picture shows its steps; each arrow is
an outcome, labelled with its name. `failed` leads to `$blocked` and `unclear` to `$pause` at
every step; they are left out of the picture.

```
┌───────────────┐         ┌───────────────────────┐         ┌────────────────────────┐ merged
│ branch_queued │────────►│ chief_assesses_branch │────────►│ merge_into_integration │──► $done
└───┴───────────┘reported └─────┬─────────────────┘         └─────┬──────────────────┘
    ▲                           │                  ready_to_merge │
    │                           │ needs_fix                       │ change_requested
    │                           ▼                                 │ (the owner's change
    │   pushed            ┌───────────────────────┐               │  on a deep conflict)
    └─────────────────────┤ fix_branch            │◄──────────────┘
                          └───────────────────────┘



┌────────────────────┐        ┌────────────────────────────┐ trusted (converged)
│ integration_review │───────►│ chief_assesses_integration │──► $done
└─────────┴──────────┘reported└─────────┬──────────────────┘
          ▲                             │
          │                             │ needs_fix, or
          │                             │ converging
          │                             ▼
          │   pushed          ┌────────────────────────────┐
          └───────────────────┤ fix_integration            │
                              └────────────────────────────┘

```

The Chief of Staff attends every merge; a straightforward conflict it resolves, a deep one waits
for the owner's decision at the merge step. A converged branch is not reviewed again; after a
`change_requested` fix the whole branch is reviewed again, like every review (each covers the
whole change, with the branch's goal from `task_ledger.goal`). A merge queues the integration branch's
review at `integration_review`. Until the integration branch has converged and is trusted,
nothing else merges.

```toml
[scenarios.tessallite_loop]
enabled = true
projects = ["tessallite"]
description = "Branches are reviewed, fixed until no CRITICAL or HIGH remains, then merged into integration-work."
start_event = "branch_queued"
integration_branch = "integration-work"

[scenarios.tessallite_loop.policy]
blocking_severities = ["CRITICAL", "HIGH"]
minor_severities = ["MEDIUM", "LOW"]
approving_outcomes = ["ready_to_merge", "trusted"]
trust_outcomes = ["trusted"]
fallback_outcome = "needs_fix"
integration_start_event = "integration_review"
merge_requires_trusted_integration = true
merge_in_batches = true

[scenarios.tessallite_loop.steps.branch_queued]
task = "Deep review of the exact pushed commit; give every finding a severity, file:line evidence and a suggested fix."
tool = "tessallite_review"
outcomes = { reported = "chief_assesses_branch", failed = "$blocked" }

[scenarios.tessallite_loop.steps.chief_assesses_branch]
task = "Read the report: HIGH or CRITICAL goes to the fixers; otherwise the branch is ready to merge."
tool = "chief_of_staff"
outcomes = { needs_fix = "fix_branch", ready_to_merge = "merge_into_integration", unclear = "$pause" }

[scenarios.tessallite_loop.steps.fix_branch]
task = "Fix the findings, run focused tests, commit and push."
tool = "fixer_bot"
outcomes = { pushed = "branch_queued", failed = "$blocked" }

[scenarios.tessallite_loop.steps.merge_into_integration]
task = "The Chief of Staff merges the exact converged commit into the integration branch; a deep conflict goes to the owner."
tool = "integration_merge"   # adapter = "chief_merge"
outcomes = { merged = "$done", change_requested = "fix_branch", failed = "$blocked" }

[scenarios.tessallite_loop.steps.integration_review]
task = "Deep review of the integration branch: everything merged since it was last trusted."
tool = "tessallite_review"
outcomes = { reported = "chief_assesses_integration", failed = "$blocked" }

[scenarios.tessallite_loop.steps.chief_assesses_integration]
task = "Trusted only once converged: no finding and every carried record closed; otherwise a fix round while merges wait."
tool = "chief_of_staff"
outcomes = { trusted = "$done", converging = "fix_integration", needs_fix = "fix_integration", unclear = "$pause" }

[scenarios.tessallite_loop.steps.fix_integration]
task = "Fix the integration branch findings, run focused tests, commit and push."
tool = "fixer_bot"
outcomes = { pushed = "integration_review", failed = "$blocked" }
```

The easiest way to build or change a routine is to describe it to the Chief of Staff, or draw
it under Setup > Loop > Routines. The sample routine (`seed_sample_workday.py`) writes a complete one
to start from, switched off.

---

## 7. Plans, schedules, notifications and the web page

| Section | Holds | Example |
|---|---|---|
| `[plans.<id>]` | A saved piece of work in your own words, with the limits around it | `text = "In read mode, run the full test suite and report every failing test."` |
| `[schedules.<id>]` | When a saved plan runs | `plan = "nightly-tests"`, `daily_at = "02:00"` |
| `[notifications.<id>]` | Who is told when work starts, ends, fails or waits: a file, a command, or a web address held in an environment variable | `kind = "file"`, `path = "~/.local/share/tessallite-bot/notifications.jsonl"` |
| `[planner]`, `[validation]` | The assistant that turns a request into jobs, and the limits on its output | `agent = "codex"`, `max_jobs_per_plan = 32` |
| `[web]` | The address of the web page, and the name of the variable holding its token | `host = "127.0.0.1"`, `port = 8123`, `token_env = "TESSALLITE_BOT_WEB_TOKEN"` |
| `[chat]` | Whether a workplan is shown for approval before it runs | `confirm_before_dispatch = true` |
| `[watch]` | When the Chief of Staff's watch reports a problem; each key overrides `data/watch.toml` (keys: `paused_after_minutes`, `overdue_grace_minutes`, `failures_to_report`, `failure_window_hours`, `remember`; whole numbers) | `failures_to_report = 2` |

---

## 8. Changing the configuration safely

| Way | Use it for |
|---|---|
| Setup page | Every setting, by area: Solution (projects), Loop (routines and tools drawn as steps, limits and pacing, plans, schedules, notifications, pause and resume), Review browser, Team and machines, System. Each setting is on one page; every limit, time limit and interval is in the Limits and pacing table |
| Chief of Staff in chat | Any change described in words; it proposes, you press the button |
| Guided setup (Setup > Start) | A first configuration, over the same forms. It sends every value its steps show, so a save made from settings that changed after the steps were opened is refused |
| Text editor | Anything; the service loads the changed file before its next action |

Every change made through the program is checked before it is saved: the file must read
correctly, every reference must exist, every routine step must link only to declared steps
or endings, and rules may name only declared outcomes. A broken change is refused with the
section and field named, and the file on disk stays as it was. Each save through the
program first keeps a copy of the previous file; Setup > System > Advanced lists the copies and
restores one. A file edited by hand is checked the same way when the service loads it: a
broken file is not used, the running settings stay in force, and the reason is recorded once.
A section the program does not read is named at start and on every Settings page, so a
leftover or misspelt section does not pass unnoticed.

A changed routine applies to the branches already in it from their next step; a branch whose
current step was removed finishes that step under the definition it had.
