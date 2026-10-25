# tessallite-bot — Architecture

How the Tessallite Runtime Workplan Orchestrator is put together, and why.

The governing requirement is in
[`Tessallite_Runtime_Workplan_Orchestrator_Spec_v2.md`](Tessallite_Runtime_Workplan_Orchestrator_Spec_v2.md).
This document describes the implementation of that requirement.

---

## 1. The idea in one paragraph

The user writes **one free-form workplan**: which coding agent, on which machine, doing
what, with which dependencies, tests, and whether to push, review or merge. `tessallite-bot`
turns that text into a small list of concrete jobs, dispatches each job to the machine it
names, and reports what actually happened. There is no built-in review/fix/merge workflow:
review and merge exist only when a plan asks for them.

Two consequences shape the whole design:

1. **The plan is the only authority.** The coordinator never infers "fix" from "get", and
   never widens what the user wrote.
2. **Everything about the site is configuration.** Machines, repositories, agent binaries,
   flag templates, task policies and limits live in a TOML file. The code contains no host
   name, no repository path and no agent name, and it refuses to guess a missing one.

---

## 2. Component map

```
                         ┌──────────────────────────────────────────┐
   user workplan ───────►│ cli.py                                   │
   (text or Markdown)    │   run · amend · status · logs · stop ·    │
                         │   resume · watch                         │
                         └───────────────┬──────────────────────────┘
                                         │
                         ┌───────────────▼──────────────────────────┐
                         │ coordinator.py        (the scheduler)      │
                         │   SQLite state · locks · dispatch · poll   │
                         │   amendments · follow-up pass · recovery   │
                         └───┬──────────────────────────────┬─────────┘
                             │                              │
              ┌──────────────▼───────────┐   ┌──────────▼────────────────────┐
              │ planner.py  (one pass)   │   │ config.py / models.py         │
              │  configured agent CLI    │   │  the only source of site facts│
              │  → JSON → validation     │   └────────────────────────────────┘
              └──────────────────────────┘
                             │ job payload (JSON)
              ┌──────────────▼───────────────────────────────────────────┐
              │ worker.py                (runs on the target host)        │
              │  flock · remote check · branch check · worktree · agent   │
              │  → result.json (exit codes, SHAs, changed paths)         │
              └──────────────┬───────────────────────────────────────────┘
                             │
              ┌──────────────▼───────────┐   ┌─────────────────────────────┐
              │ agents.py  (templates)   │   │ gpt_bridge.py (review tool) │
              └──────────────────────────┘   └─────────────────────────────┘
```

| Module | Responsibility | Knows about the site? |
|---|---|---|
| `cli.py` | Argument parsing, the six commands, human-readable summaries | No |
| `config.py` | Loads, validates and cross-checks the TOML configuration | Only what the file says |
| `models.py` | Shared types (`AgentConfig`, `AgentContext`, `ConfigError`) | No |
| `planner.py` | One planning pass; JSON extraction; deterministic validation of the job list | No — the machine/agent lists come from the config |
| `coordinator.py` | The scheduler: state, locks, dispatch, result collection, amendments, recovery | No |
| `worker.py` | Executes one job on the target host | No — everything arrives in the payload |
| `agents.py` | Renders argument templates and runs the process | No — no agent-specific code |
| `gpt_bridge.py` | Runs the configured review tool; empty output ⇒ BLOCKED | No |

`worker.py`, `agents.py` and `models.py` are copied to the worker host at dispatch time, so
the remote side has no dependency on the control machine's checkout or configuration.

---

## 3. Configuration as the architecture's keystone

Because site facts live in configuration, the same code runs unchanged in three different
setups: a single local machine, a control host with two remote workers, or a host with one
agent and another with three.

```toml
[git]        authoritative remote, allowed-remote list, fetch/dirty policy
[planner]    which agent interprets plans, its system prompt, pass limit
[worker]     governing files, prompt extras, verification, lock/result names
[dispatch]   poll interval, one-job-per-machine, SSH timeouts
[validation] allowed modes, branch-in-plan rule, plan id prefix
[gpt]        the review bridge: command, arguments, prompt delivery
[agents.*]   binary, argument template, prompt delivery, sandbox per mode
[modes.*]    what each task mode may do (write / branch / main)
[machines.*] SSH target, checkout, installed agents, remote state dir
[aliases]    the words the user uses for the machines
```

Two rules follow:

* **A missing declaration is an error.** `load_config` cross-validates the file (the
  planner agent must exist, every machine agent must be configured, every allowed mode
  must exist) and refuses to start on a contradiction.
* **An unknown request is a blocked job, not a guess.** If a plan names an agent that is
  not installed on the target host, or a branch that is not in the plan text, the job is
  created in state `BLOCKED` with the reason recorded.

### Agent adapters are templates, not code

```toml
[agents.codex]
command = "codex"
args = ["exec", "--skip-git-repo-check", "-C", "{repo}", "-s", "{sandbox}",
        "--output-last-message", "{message_file}", "-"]
prompt_via = "stdin"          # stdin | arg | file
sandbox_by_mode = { read = "read-only", code = "workspace-write" }
```

Placeholders available to any template: `{repo}` `{mode}` `{sandbox}` `{prompt_file}`
`{message_file}` `{log_file}` `{plan_id}` `{job_id}` `{plan_file}`.

The prompt is delivered by stdin, by argument or by file — **never** interpolated into a
shell string. A new agent is a new `[agents.*]` block; no Python changes.

---

## 4. The life of a plan

```
tessallite-bot run --text "..."
        │
        ├─► plan id  P-YYYYMMDD-NNN            (validation.plan_id_prefix)
        ├─► artefacts/plans/<id>/original-workplan.md      ← the text, verbatim
        │
        ├─► planner.py: one call to the configured agent
        │      prompt = configured system prompt
        │             + machine/mode/alias summary (from the config)
        │             + the user's workplan, verbatim
        │      output = JSON job list
        │
        ├─► validate: machine known & enabled · agent installed there · mode allowed ·
        │             branch named in the plan · dependencies resolvable
        │      → each job becomes QUEUED or BLOCKED
        │
        ├─► coordinator loop (tick):
        │      1. collect results of RUNNING jobs
        │      2. for each QUEUED job whose dependencies are DONE:
        │           - one job per machine?          (dispatch.max_jobs_per_machine)
        │           - one writer per branch?        (mode.writes)
        │           - otherwise dispatch
        │      3. if every job is terminal and the plan allows another pass,
        │         run one follow-up planning pass with the real results
        │
        └─► worker.py on the target host:
               flock machine lock
               verify origin against git.allowed_remotes
               verify the checked-out branch against the branch named in the plan
               fetch the configured remote (optional)
               optional dedicated detached worktree
               run the configured agent with the plan + the job's excerpt
               write result.json atomically
```

### Job states

`QUEUED` → `RUNNING` → `DONE` | `BLOCKED` | `FAILED` | `STOPPED`

`DONE` means **the assigned job finished** — not that anything was reviewed, merged or
production-ready. There is no hidden success threshold.

---

## 5. Concurrency and isolation

| Guard | Where | Behaviour |
|---|---|---|
| Scheduler lock | coordinator | An exclusive `flock` on `state_root/coordinator.lock` for the duration of a tick. Two schedulers (the web console's background loop and a separate `tessallite-bot watch`) can coexist; the second skips the pass. |
| One job per machine | coordinator | `dispatch.max_jobs_per_machine` (default 1). The local Tessallite stack has fixed ports, so two mutating jobs must not share a host. |
| One writer per branch | coordinator | Jobs whose mode has `writes = true` exclude each other per branch, across machines. Read-only jobs may inspect the same branch concurrently. |
| Machine lock | worker | An OS-level `flock` on the host; a second job stays `QUEUED`. |
| Repository identity | worker | `origin` must be in `git.allowed_remotes`, else BLOCKED. |
| Branch identity | worker | The checked-out branch must be the branch the plan named, else BLOCKED — no silent switch, no reset, no stash. |
| Worktree | worker | Optional per-job detached worktree (`create_worktree`), so a dirty or shared checkout is never touched. |

### Recovery

The coordinator keeps the remote PID of each dispatched worker. After a restart or an SSH
drop it inspects, in order: the worker's result file, then the liveness of the recorded
PID, then the job state. A worker that is still alive is **re-adopted**; a worker that
finished leaves its result and the job is closed; a worker that died without a result is
marked `FAILED`. A job is never launched twice.

---

## 6. The planner is a function, not a second manager

The planner may only *suggest* jobs. It cannot run commands, grant permissions, or widen
the plan:

* its output is parsed as JSON and then validated deterministically;
* an unknown machine, an unavailable agent, an unnamed branch or an unresolvable
  dependency produces a `BLOCKED` job with the reason recorded;
* the planner's own prompt forbids inventing issues, branches, SHAs or commands;
* the **original workplan is always handed to the worker** together with the job's
  excerpt, so derived text cannot broaden the user's instruction.

A plan that says "first get the issues, then assign the fixes" produces an inventory job
plus a dependent job. When the inventory finishes, one additional planning pass (bounded
by `planner.max_passes`) receives the **real** results and expands the fix step using the
actual identifiers — never invented ones.

---

## 7. Reviews and merges are plan actions

* A **review** is an ordinary agent entry pointing at the installed review tool:

  ```toml
  [agents.gpt]
  command = "GPT"
  args = ["--out", "{message_file}"]
  prompt_via = "arg"
  output_file = "Deep-review findings.md"
  require_nonempty_output = true
  prompt_content = "task"
  ```

  `prompt_content = "task"` passes the user's exact review wording and nothing else.
  `require_nonempty_output = true` turns an empty review into `BLOCKED` — never into an
  approval. There is no severity threshold, no verdict engine and no fix loop.

* A **merge** is a writing job whose instruction is the user's exact merge wording. The
  coordinator verifies that the destination branch is named in the plan and that the mode
  permits it; the named agent then performs the fetch/merge/tests/push with ordinary Git.
  There is no merge state machine, no `--no-ff` inference and no merge-on-green rule.

---

## 8. State and evidence

```
~/.local/share/tessallite-bot/
  state.sqlite3                     plans + jobs only (two tables)
  plans/<PLAN_ID>/
    original-workplan.md            the user's text, verbatim
    amendments/NNN.md               every amendment, in order
    interpreted-jobs.json           what the planner produced
    interpretation-error.txt        why a plan produced no job
    passes.json                     how many planning passes were used
    J1/instructions.txt             the exact assigned task
    J1/agent.log                    the agent's real stdout/stderr
    J1/result.json                  exit codes, SHAs, changed paths, error
    reviews/...                     a review's findings file, when requested
```

`result.json` is written atomically (temporary file + `os.replace`) by the worker, so a
partially written file can never be mistaken for a result. Secrets are never written to
the plan, the job JSON, the database or the logs — credentials stay on the worker.

---

## 9. The web interface

`tessallite-bot web` serves the same coordinator through a FastAPI application and two
zero-build pages (no Node toolchain, no bundler): the chat (`/`) and the configuration
pages (`/settings`).

```
Browser ──HTTP/JSON──► FastAPI (web/) ──► Coordinator ──► SQLite + plan artefacts
   ▲                     │   │
   └─SSE (log stream)────┘   └──► config_store ──► the TOML file (validated, backed up)
```

* **Chat** (`web/chat.py`): messages are classified by the patterns in
  `data/chat_phrases.toml`. Read-only intents read the database and the configuration;
  unrecognised text goes to the planner as a preview; Dispatch reuses that preview.
* **Configuration pages** (`web/routes_settings.py`, `data/settings_pages.toml`): a save
  replaces one table in the file text (`config_store.replace_table`), is validated by
  `load_config` on a temporary copy, backs up the old file and switches the coordinator to
  the new configuration.
* **Scheduling**: the server advances the coordinator on a timer (`[web] background_tick`);
  the tick also starts due saved-plan schedules. All paths take the scheduler lock.
* **Secrets**: the bearer token lives in the browser's `localStorage` and, on the server, in
  the file or an environment variable (`token_env`); it is never returned by the API or
  written to plans, jobs, the database or logs.

## 9a. Branches, fleet and saved plans

| Concern | Owner | Rule |
|---|---|---|
| Protected branches | `branches.py` (also shipped to every worker) | `main` always; plus repository and worker lists (glob patterns). A write needs the mode's permission and the repository's `allow_protected_writes`. Checked by the planner validation, the coordinator before dispatch, and the worker before and after the agent. |
| Dynamic branches | `branches.py`, coordinator, worker | named from a pattern at plan creation; created by the worker in a dedicated worktree from the repository's base branch |
| Machine choice | `fleet.py` | named machine or `any`: enabled, has the agent, a checkout of the repository and the capabilities, below `max_jobs`, least loaded |
| One writer per branch | `fleet.branch_owner` | a RUNNING writing job owns (repository, branch) across all plans and machines |
| Saved plans | `saved_plans.py` | the owner's text is the authority; the coordinator enforces repository, branch rule, machines and approval points (`apply_constraints`) |
| Schedules and series | `schedules.py` | due runs start in the tick; stop conditions end the series; `converged` when the stop word appears |
| Approvals | coordinator | a job matching an approval point waits (`approval = required`) until approved |
| Notifications | `notify.py` | file, command or webhook channels; failures are logged, never fatal |
| Worker liveness | coordinator | alive, dead or unknown; only the machine's answer proves a worker gone, an unreachable machine leaves the job RUNNING |
| Stop | coordinator | the worker leads its own process group (`setsid`); Stop ends the group; a job stop does not stop the plan |
| Dependencies | coordinator | a queued job whose dependency ended without DONE is blocked, so a plan always ends |
| Read-only evidence | worker | tree snapshot of the working tree before and after; any change blocks a read-only job |
| Live logs | `agents.py`, coordinator | agent output is written as it arrives; running jobs' logs are copied on every pass |
| Operators | `config_sections.py`, `planner.py` | `[operators.*]` profiles over machines and harnesses; resolved before planner validation; stored on each job with its purpose |
| Events | `events.py`, coordinator | append-only record of observed facts (dispatch, outcome, commit, review artefact, approval, machine reachability) |
| Operations summary | `operations.py`, `web/routes_operations.py` | per project: counts, Operators, active work, branches, attention, events; counters from records only |
| Setup | `setup.py`, `web/routes_setup.py`, `web/setup_app.py` | wizard draft to configuration text; setup-only mode on loopback with no coordinator when the configuration is missing or invalid |

---

## 10. Deliberate non-goals

No review/fix/merge workflow in the code (a recurring workflow is the owner's saved text) · no hard-coded machine-agent pairs · no automatic
reviews or severity adjudication · no merges or `main` writes without the current plan's
instruction · no GitHub Actions, CI matrix or second issue store · no dashboard · no
broker, queue or service layer · no rebuild of Tessallite's own tests, deployment scripts
or review tool.

---

## 11. Where to change things

| To change… | Edit |
|---|---|
| Which hosts exist, where they check out, what they can run | `[machines.*]` in the configuration |
| A new coding agent | a new `[agents.*]` block |
| Which CLI interprets plans, and how | `[planner]` |
| What a task mode may do | `[modes.*]` |
| The review tool and its interface | `[gpt]` and/or `[agents.<reviewer>]` |
| Scheduling limits and timeouts | `[dispatch]` |
| Guardrails | `[validation]`, `[git]`, `[worker]` |
| Behaviour | the code — but only for logic, never for site facts |
