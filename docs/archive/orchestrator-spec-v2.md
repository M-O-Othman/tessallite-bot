# Tessallite Runtime Workplan Orchestrator

> **Naming note (25 October 2026).** This specification was written when the product was
> called `tessctl`. The product has since been renamed to **tessallite-bot** across the
> code, the command line, the console and the documentation. Every occurrence of
> `tessctl` below refers to the same tool. The command is now
> `tessallite-bot run --text …` (the Python package is `tessallite_bot`).

**One-phase implementation plan + technical specification**
**Revision:** 2.0 — 23 October 2026
**Design principle:** YAGNI. One natural-language workplan at runtime. No predefined review, fix, or merge workflow in the code.

> **Amendment (25 October 2026, owner decision): workflows are the owner's saved text, not code.**
> A recurring loop (for example review, fix and merge) is a *saved plan*: text the owner wrote,
> kept in the configuration and run on a schedule. The coordinator enforces only the plan's
> declared fields around that text (repository, branch rule, machines, stop conditions,
> notifications, approval points). Nothing in the code decides what the loop does; changing
> the loop means editing its text. See `docs/ui-specs.md` section 6.

> **Fundamental contract:** The user writes *what should happen*, including which coding agents run on which machines, the work to perform, dependencies, test/deployment expectations, and any desired reviews or merges. The system interprets and executes only that plan. It does **not** substitute the historical Tessallite automation loop as a permanent workflow.

## 1. The requirement — corrected

The previous specification made users submit separate, highly structured implementation, review, and merge commands. That is too restrictive. The new front door accepts **a complete free-form instruction or Markdown workplan**, for example:

> Use Codex on machine 1 and Claude Code on machine 2 to retrieve the open issues from Tessallite Issue Hub. Split the work between the two machines without duplication. When each agent finishes, show me the issue lists and the machine status. Do not change code or merge anything.

Or a more involved plan:

> On cleo, use Codex for the assigned integration-work issues. On linuxOX, use Claude Code for the issues tagged issue-group-17-PERIOD. Each agent should use its own local Tessallite checkout, fetch the mirror, investigate and fix its assigned issues, deploy locally when relevant, run appropriate existing tests, and push only its assigned branch. If either agent is blocked, report the blocker. Leave GPT reviews and all merges for my later instructions.

The user can then supply another instruction in the same plan:

> Amend the current plan: ask GPT to review the exact pushed commit on issue-group-17-PERIOD using the attached review prompt. Put its findings file in this plan's artifacts. Do not merge yet.

**All three are runtime examples—not coded policies or default instructions.** Review and merge are merely actions the user *may* include in a plan or add in an amendment. The user is free to define a completely different workflow on the next run.

### Expected interaction

1. User supplies a full workplan as text or a file.
2. A **planning pass through an existing configured coding-agent CLI** converts that text into a small set of executable job assignments. No separate AI-provider SDK or orchestration platform is added.
3. A deterministic Python coordinator dispatches jobs to the named machines, respecting stated dependencies, host availability and branch ownership.
4. Each worker uses its named coding agent and existing Tessallite tools; reports actual results, not a model-generated claim of success.
5. If the workplan requires decisions based on an earlier job's results (such as first retrieve the issues, then allocate fixes), the planner is called **again at that boundary**, not continuously during execution.
6. The user can amend, stop or resume the plan. The original plan and amendments remain visible in plain text.

**Important ambiguity rule:** “get the issues” alone means **retrieve/report issues**, not automatically fix, close, push, review, or merge them. If a request omits necessary details for a write (for example, the target branch), stop that specific write task rather than inventing authorisation. Read-only investigation may continue.

## 2. What the supplied Tessallite files mean

The two supplied files are valuable as **source context**, not mandatory reusable orchestration logic:

- `tessallite-automation-spec.md` describes the 19 October GPT-review/Codex-fix loop: cleo, linuxOX, the existing `GPT` tool, local issue registries, detached Codex workers, worktree ownership, special rulings and hard safeguards. Its *old prioritisation, convergence and merge steps must not become the new coordinator's defaults*.
- `tessallite-status-handout.md` is a historical status snapshot, last directly checked on **19 October 2026 at 20:18 BST**. It says all routines were paused and later process/machine state is unknown. It is **not a live inventory**. Check machines, branches and processes when starting any workplan that depends on them.

The connected Git repository already contains `CLAUDE.md` / `AGENTS.md`, a code map, `scripts/run-like-ci.sh`, `scripts/ci_gate_manifest.py`, `scripts/scoped-commit.sh`, and `deploy/fast-rebuild-deploy/fast-deploy.sh`. **Reuse those**. Current governing instructions restrict branch creation and prescribe existing deployment processes. A runtime workplan supplies the user's specific assignment/authorisation but must not silently bypass security or overwrite dirty workspaces.

**Repository authority:** `M-O-Othman/tessallite-workspace-mirror`. Do not substitute `M-O-Othman/tessallite-workspace`, even if a worker has another checkout or Git remote configured.

## 3. Scope and architectural decision

Build **one lightweight Python CLI application**, deployed to the control machine and workers from the same source tree. It has three responsibilities:

- **Interpret a workplan:** use an existing Claude Code, Codex, Pi or OpenCode CLI to break free-form text into machine/agent/task assignments; preserve the original words.
- **Execute and coordinate:** queue jobs, dispatch over SSH, run the specified local coding agent, track progress, collect evidence and resume after disconnects.
- **Expose existing tools:** Git, Tessallite's local deployment/test commands, Issue Hub, and the installed `GPT` script are invoked only as directed by the runtime plan.

Do **not** use Agent Orchestrator, OpenClaw, GitHub Actions, Jenkins, Kubernetes, Redis, Celery, a message broker, another test matrix, an always-on agent swarm, or a new issue tracker. Do not build a web dashboard in this delivery.

### Logical topology

```text
User's complete workplan (text / Markdown)
                   |
         tessctl coordinator
        /          |         \
    cleo/Codex  linuxOX/Claude  other workers
      local Git + local Tessallite + local tests
                   |
          Common mirror Git remote
                   |
   Optional only when user instructs:
     GPT review / explicit Git merge
```

**One job per machine at a time** is the initial concurrency limit; the local Tessallite stack has fixed project/ports and must not be mutated by concurrent jobs on the same host. Multiple machines run independently and concurrently. No shared filesystem between computers is needed.

## 4. Components and boundaries

| Component | Smallest implementation | Responsibility |
|---|---|---|
| Workplan intake | `tessctl run --plan FILE` / `--text TEXT` | Receive the complete instruction, no mandatory template. |
| Plan interpreter | One call to an installed coding-agent CLI with JSON output instructions | Extract concrete jobs, named workers/agents, dependencies, permitted operations. Revisit only when a dependency yields new work. |
| Coordinator | Python 3.12 + SQLite + SSH | Deterministic scheduling, branch/machine locks, job progress, plan amendments. |
| Worker runner | Python subprocess wrapper on each host | Launch the selected agent in the correct checkout; capture logs, status and actual Git/test results. |
| Agent adapters | Four small CLI command templates | Claude Code, Codex, Pi and OpenCode, using each host's existing model/provider settings. |
| Tessallite local runtime | Existing repository deployment tooling | Independent, host-local development stack and applicable smoke tests. |
| Local CI | `scripts/run-like-ci.sh` + existing tests | Actual CI commands selected by workplan/agent under existing testing guidance. |
| Git remote | Existing mirror | Shared code authority; normal fetch/commit/push only when authorised by the plan. |
| Issue source | Existing Tessallite Issue Hub | Read/update issues when instructed; no second issue store. |
| GPT review bridge | Wrapper around the installed `GPT` script | If requested, launch remote review and collect its findings file; no hardcoded review prompt or verdict. |
| Artifacts | Files under a plan directory | Plain-text plan, task instruction, stdout/stderr, result JSON, review file if any. |

The **plan interpreter is a function, not a second autonomous manager process**. The coordinator owns scheduling; the planner cannot run commands or grant itself permissions. The worker coding agents own engineering decisions inside the user's assigned tasks.

## 5. Free-form workplan semantics

A plan may specify in ordinary language:

- **Who:** “Use Codex on cleo and Claude Code on linuxOX.” Agent type is chosen **per task at runtime**, not permanently bound to a machine.
- **What:** fetch issues, investigate, fix, run tests, deploy, commit/push, obtain GPT findings, amend records, integrate or merge.
- **Where:** machine alias, Git branch/worktree, issue family, source/target repository, artifact folder.
- **When/dependencies:** in parallel, sequentially, after an issue inventory, after a push, after a named review, or only if a condition is met.
- **How far:** read-only, implementation only, stop after test failure, repeat a specified fix loop, stop on a named blocker, report and await directions.
- **Model/provider:** any locally configured model that the selected CLI supports, if specifically requested.
- **Output:** issue list, changed files, tests, pushed commit SHA, `Deep-review findings.md`, concise progress summary.

Do not require the user to learn `task_type`, YAML schemas, machine IDs, or orchestration keywords. The planner extracts them internally. Files are supported because long plans are easier to maintain as Markdown, but free text remains first class.

### Planner output (internal, deliberately small)

```json
{
  "plan_id": "P-20261023-001",
  "revision": 1,
  "jobs": [
    {"id":"J1", "machine":"cleo", "agent":"codex",
     "mode":"read", "branch":null, "depends_on":[],
     "instructions":"Retrieve allocated Issue Hub issues; report IDs. No writes."},
    {"id":"J2", "machine":"linuxOX", "agent":"claude",
     "mode":"read", "branch":null, "depends_on":[],
     "instructions":"Retrieve allocated Issue Hub issues; report IDs. No writes."}
  ]
}
```

**The original workplan is always supplied to the worker alongside its assigned excerpt.** Derived job text cannot broaden it. `mode` is only a coarse boundary: `read`, `code`, or `main-write`. An explicit user instruction is required for code modification, branch creation, pushing, review invocation, and main updates. The coordinator is not authorised to infer “fix” from “get”, or “merge” from “tests passed”.

For a long plan with a “retrieve issues → divide work → fix assigned issues” dependency, the first planner pass schedules issue inventory jobs and a *deferred allocation step*. When the inventory is available, one additional planner pass expands the authorised fix step using the real returned IDs. There is no endless replanning loop and no guessing of issue numbers.

### Rule resolution

- **Runtime workplan and latest explicit amendments:** the only authority for this execution's requested work and sequence.
- **Repository governing files:** authority for existing product invariants, local deployment, testing and Git discipline. The agent reads the relevant files in the actual target revision.
- **Historical automation-spec/status files:** useful context only when the workplan references them; never silently treated as current instructions.
- **Technical safeguards:** exact repository/branch identity, no accidental shared-stack mutations, no secret exposure, no force pushes or destructive workspace resets without specifically authorised exception.

If a proposed action conflicts with a binding repository constraint, preserve the conflict and ask for the precise authority needed **only for that action**. Other independent safe jobs continue. Do not invent a wholesale policy override.

## 6. User-facing commands

Keep one entry point and five straightforward management commands:

```bash
# Natural-language instruction (runs/dispatches the entire workplan)
tessctl run --text 'Use Codex on cleo and Claude Code on linuxOX to get the open issues...'

# Equivalent long-form file; no special template required
tessctl run --plan /home/oz/workplans/tessallite-today.md

# Modify an existing plan without replacing its history
tessctl amend P-20261023-001 --text 'For the next round use Pi on cleo instead.'

# Observe, inspect, intervene
tessctl status [PLAN_ID]
tessctl logs PLAN_ID [--job J1] [--follow]
tessctl stop PLAN_ID [--job J1]
tessctl resume PLAN_ID
```

`run` starts the coordinator event loop if necessary; use `tmux` or the machine's existing service supervisor to leave it running unattended. **No hourly timer, GitHub trigger or always-on separate planner service is necessary.** When stopped, worker jobs already running remain discoverable; `resume` first inspects them rather than launching duplicates.

The coordinator shows a short interpreted assignment summary (agents, machines, task boundaries and dependencies) in the output. **Submission is the authorisation for explicitly requested tasks; it does not require a ceremonial approval click.** If the planner cannot reliably identify a target for a potentially destructive operation, it blocks that operation and requests the missing detail.

## 7. Dispatch, execution and machine isolation

### Machine setup

Workers only require:

1. SSH reachable from the control host, with keys and verified host keys.
2. Git checkout of the exact mirror; their own Git credentials.
3. Locally installed/authenticated Claude Code, Codex, Pi or OpenCode as needed.
4. Python 3.12, Git, Bash, Docker and Tessallite's existing dependencies.
5. Local Tessallite environment and secrets already provisioned **per machine**, not copied from the coordinator.
6. A writable job/log folder and an ordinary OS-level lock (`flock` on Linux).

Do not assume a host is available from the old handout. At start, check live SSH connectivity, installed agents, checkout path, current branch, current process owner, local stack ownership and whether another task is active. Detect and respect already running detached Codex/Claude jobs, including the historic cleo/integration-work runner where applicable.

### Agent execution

The worker runner performs a small deterministic sequence:

1. Acquire its machine lock and receive the exact plan/job text.
2. Verify the repository's `origin` URL, branch context and clean/owned worktree. Never reset, stash or overwrite unrelated work.
3. For tasks requiring up-to-date code, fetch the authoritative Git remote; check actual branch/SHA. A branch is created only when the runtime plan explicitly permits it.
4. Launch the specified coding-agent CLI with the authorised task, the user plan, local repo instructions and available artifact references.
5. Let the agent call Issue Hub/Git/tests/deploy as instructed. The wrapper does **not** force every task through a build → test → push → GPT sequence.
6. Collect process exit code, command logs, produced files, changed paths and SHA where applicable; verify only factual claims that control a subsequent action.
7. Write `result.json` and release its lock.

**Example adapters**, subject to the installed CLI version:

```text
codex   -> codex exec ... -C <repo-or-worktree>
claude  -> claude -p <prompt-or-input>
pi      -> pi --print <prompt-or-input>
opencode-> opencode run <prompt-or-input>
```

Actual flags must be checked against each machine's installed `--help`. Avoid embedding provider tokens or the runtime text inside shell command strings; pass argv or stdin. The old automation spec's `danger-full-access` Codex command is **not** an unconditional default for every new job.

### Git ownership

- **Authoritative remote** is exactly `M-O-Othman/tessallite-workspace-mirror`.
- **One writing owner for each active branch** across machines; read-only jobs may inspect the same branch concurrently.
- The user names a branch or explicitly authorises branch creation; the planner may not invent a writable branch by itself.
- Each worker uses its own checkout or explicitly authorised existing worktree. No shared local checkout between machines.
- Stage only assigned paths; reuse `scripts/scoped-commit.sh` when appropriate.
- A normal non-force push is allowed only when the plan says to commit/push. Rejected remote updates block instead of triggering force push or unrequested rebase.
- `main` writes and merges happen **only by the user's instructions at runtime**, not because an internal review/CI threshold was reached.

### Local Tessallite deployment/testing

Reuse the actual repository's tools:

```bash
# Affected local CI jobs, only if instructed / justified by the task
bash scripts/run-like-ci.sh gateway query-router shared

# Existing complete local gate, when requested
bash scripts/run-like-ci.sh all

# Existing local dev-stack rebuild, migrations and smoke
bash deploy/fast-rebuild-deploy/fast-deploy.sh
```

`python scripts/ci_gate_manifest.py --json` already names the local CI jobs; do **not** build a second YAML test matrix. The worker chooses applicable test commands from the runtime instruction and repository testing guidance, reports skipped/blocked checks honestly, and retains exit codes. Running everything after every minor change is not the default.

Use one independently managed stack per physical host and do not touch another host's volumes or shared `infra-*` PostgreSQL. Avoid direct ad-hoc Compose mutations where the repository requires `fast-deploy`. A temporary stack an agent is expressly allowed to create must be cleaned up by that agent; do not tear down a pre-existing local stack owned by another process. Never deploy the public website as a side effect.

## 8. GPT review and merging are plan actions, not a workflow

### GPT review action

If (and only if) a runtime workplan requests a GPT review:

- Take the **user's exact review text**, repository identity, specified branch/commit range and any attached scope notes.
- Resolve the installed local `GPT` entry point on the nominated host (the historical files describe the local GPT chat-mode CLI; **inspect the real script before implementing flags**).
- Launch the existing GPT tool, which engages the independent remote AI reviewer with its own access to the Git remote.
- Save its actual output, including `Deep-review findings.md` if produced, and record the reviewed target SHA and command exit status.
- Reject empty/unavailable output as **BLOCKED**, not as an approving review.
- Do not create a review prompt, severity threshold, fix/review loop, or issue registration policy on behalf of the user.

The user may decide to run several reviews, review a full range, request fresh-eye re-reviews, send findings to another agent, or skip reviewing altogether. The old integration-work r1/r19 convergence rules are **examples of previous directions**, not system features that run autonomously.

### Merge and integration action

If a runtime workplan explicitly requests a merge or integration operation:

- Send its **exact merge instructions** and repository context to the named coding agent on the specified machine.
- Confirm only the necessary target repository/branch identity and that the user actually authorised changing the destination.
- Let the named agent perform the requested fetch/merge/conflict resolution/tests/push using standard Git tools.
- Preserve the actual commands, outcomes and resulting SHA. No inferred `--no-ff`, fast-forward, integration branch, retirement, or merge-on-green rule.

There is deliberately **no built-in merge state machine**. An instruction like “merge when there are no HIGH/CRITICAL findings” is permissible *if the user puts it in that run's plan*; the coordinator must not apply that rule to the next plan automatically. A rule the owner wants every time belongs in a saved plan's text (amendment of 25 October 2026); it then applies to that saved plan's runs only, never to other plans.

## 9. Lightweight state, evidence and recovery

Store only two SQLite tables on the coordinator, plus ordinary files:

```sql
CREATE TABLE plans (
  id TEXT PRIMARY KEY,
  revision INTEGER NOT NULL,
  raw_plan_path TEXT NOT NULL,
  state TEXT NOT NULL,
  created_utc TEXT NOT NULL
);
CREATE TABLE jobs (
  id TEXT PRIMARY KEY,
  plan_id TEXT NOT NULL,
  machine TEXT NOT NULL,
  agent TEXT NOT NULL,
  branch TEXT,
  mode TEXT NOT NULL,
  depends_on_json TEXT NOT NULL,
  state TEXT NOT NULL,
  result_path TEXT,
  remote_pid INTEGER
);
```

Layout:

```text
~/.local/share/tessctl/
  state.sqlite3
  plans/P-20261023-001/
    original-workplan.md
    amendments/001.md
    interpreted-jobs.json
    J1/instructions.txt
    J1/agent.log
    J1/result.json
    J2/agent.log
    J2/result.json
    reviews/<requested-review>/Deep-review findings.md  # only if requested
```

`result.json` is written atomically by the worker. Minimal fields: `plan_id`, `job_id`, `machine`, `agent`, `state`, `start_sha`, `end_sha`, `commands` with exit codes, `artifacts`, `error`, `finished_utc`. A user-facing `DONE` means the assigned job finished, **not** that its branch was reviewed, merged or production-ready.

Only these states are needed: `QUEUED`, `RUNNING`, `DONE`, `BLOCKED`, `FAILED`, `STOPPED`. Do not add artificial per-stage gates; the plan defines sequencing.

On coordinator restart or SSH disconnection, inspect the worker lock, PID, result and actual Git head before deciding whether to resume monitoring or restart a job. Never duplicate an already running agent. On an agent crash, preserve files and ask the user or the runtime plan's explicit recovery rule what to do. On branch divergence or missing GPT output, stop that affected action; continue independent work.

Do not treat previous `runs.txt`, `LEDGER.md`, queue markers or `.done` files as proof of **current** activity without checking the worker. When a new workplan explicitly references them, read them as context and reconcile with live Git/process state. Never erase append-only histories or delete valuable artifacts.

## 10. Configuration — machine capabilities, not permanent task roles

Use one non-secret TOML file on the control computer. **Agent-to-machine assignment remains a runtime workplan decision.**

```toml
[git]
repository = "M-O-Othman/tessallite-workspace-mirror"
remote_url = "git@github.com:M-O-Othman/tessallite-workspace-mirror.git"

[planner]
agent = "codex"   # locally installed CLI for one planning pass; can change

[machines.cleo]
ssh = "automation@cleo"      # replace with the host's actual SSH identity
repo = "/work/my-code/tessallite-workspace/tessallite-workspace"
agents = ["codex", "claude", "pi", "opencode"]  # keep only installed ones

[machines.linuxOX]
ssh = "automation@linuxOX"
repo = "/path/to/verified/checkout"  # inspect live, not supplied as fact
agents = ["claude", "codex", "pi", "opencode"]

[machines.roshmagicbook]
ssh = "automation@roshmagicbook"
repo = "/path/to/verified/checkout"
agents = ["codex"]
# Assign this host only for Excel checks explicitly requested by the plan.
```

The supplied historical document places the `integration-work` worktree at `/work/my-code/tessallite-workspace/wt-integration-work` on cleo and describes roshmagicbook as a live Excel test machine with no config changes. These are **known prior paths/roles**, to be verified before use—not automatic assignments. Real machine aliases such as “machine 1”/“machine 2” are resolved by a one-time local alias setting or a user-supplied mapping in the plan.

Secrets remain on each worker. Do not copy `.env`, Git tokens, provider API keys or `ISSUE_HUB_TOKEN` into the plan, task JSON, SQLite database or logs. Credentials are not part of the scheduling system.

## 11. Single-phase implementation worklist

Implement the whole tool as **one bounded engineering task**. The ordering below is simply the most efficient coding sequence, not multiple phases or release ceremonies.

1. **Inspect the existing stack:** read `CLAUDE.md`/`AGENTS.md`, local CI/deploy scripts, Issue Hub tooling, current worker processes, CLI `--help`, and the actual installed `GPT` command. Resolve the two host paths and current Git remotes; don't rely on 19 October status.
2. **Create a tiny Python package** under `automation/tessctl/`: `cli.py`, `planner.py`, `coordinator.py`, `worker.py`, `agents.py`, `gpt_bridge.py`, one `config.example.toml`, and `README.md`. Combine modules if simpler; no framework or API server.
3. **Implement one natural-language entry point:** `run --text` and `run --plan`; preserve unmodified input. Planner invokes one existing coding-agent CLI to emit the small internal JSON job list. Validate machine/agent names, operations and dependencies; never execute generated shell from the planner.
4. **Implement SSH dispatch and concurrency:** one job per host, branch-owner lock for writes, detached worker process, progress/result files, `status/logs/stop/resume`. Worker processes continue if the control terminal disconnects.
5. **Add four coding-agent adapters:** use the local CLI and its provider settings. Agent arguments are arrays/stdin, with no prompt interpolation into a shell. Keep permissions aligned with the task mode.
6. **Wire real Tessallite operations:** exact-mirror check, fetch/branch ownership, Issue Hub access, existing test and deploy scripts, normal commit/push operations when authorised. Preserve local `.env` and existing worktree state.
7. **Add optional runtime GPT/merge execution:** GPT uses only the actual installed script interface and saves the findings artifact. Merge actions are delegated to the user-named agent with the user's exact instructions—no predefined algorithm.
8. **Support dependent plans and amendments:** when a plan says “first get issues, then assign fixes,” collect the real issue results and perform one follow-on planning pass. Keep amendments attached to the same plan; never retroactively rewrite completed jobs.
9. **Write compact operational help:** copyable examples for two-machine issue retrieval, parallel fixes, and later user-authored review/merge directions. Keep existing source instructions canonical; do not create a second policy hierarchy.
10. **Exercise the few failure paths that matter:** fake CLI output; wrong Git remote; two writers to one branch; occupied host; restart without double-launch; no GPT findings file. These are tests of the coordinator itself, **not** a new Tessallite test suite or ceremonial sign-off pack.

### Files to add (maximum practical footprint)

```text
automation/tessctl/
  README.md
  __init__.py
  __main__.py
  cli.py
  planner.py
  coordinator.py
  worker.py
  agents.py
  gpt_bridge.py
  config.example.toml
  tests/test_orchestrator.py
```

It is reasonable to merge `cli.py`/`coordinator.py` or `agents.py`/`worker.py` if this reduces complexity. SQLite holds only plan/job state; review records and evidence are ordinary files.

## 12. Explicitly out of scope

- A fixed “main first → branch review → issue registration → fix → re-review → integration-work merge” control flow.
- Hardcoded machine-agent pairs, fixed model/providers, automatic machine switching or algorithmic provider benchmarking.
- Automatic GPT review requests, review severity adjudication, mandatory review loops or hidden merge rules.
- Merging, rebasing, branch retirement or updating `main` unless the user's **current** plan instructs it.
- GitHub Actions, CI runners, a new test matrix, or a parallel issue database.
- Web dashboard, workplan editor, agent-to-agent chat, long-term vector memory, additional service layer, RabbitMQ, Redis, Celery, Kubernetes, metrics stack, or cloud-control-plane product.
- Rebuilding Tessallite's current tests, local deployment, Git abstraction or `GPT` reviewer.
- Mandatory acceptance-criteria ceremonies, redundant approval steps, endless validations or blanket full-suite runs after small changes.

## 13. Illustrative runtime plans

**A. Issue discovery only (no writes)**

```text
Use Codex on cleo and Claude Code on linuxOX simultaneously.
Both should read the authoritative Tessallite Issue Hub, split the
OPEN issues by branch without duplicating ownership, and return
one combined issue inventory (ID, severity, branch, status).
No code changes, commits, pushes, GPT reviews or merges.
```

**B. Parallel implementation with local CI (still no review/merge)**

```text
On cleo use Codex to fix the assigned OPEN issues on
issue-group-13-EVIDENCE. On linuxOX use Claude Code to fix
issue-group-17-PERIOD. Use separate checkouts and the exact mirror.
Read governing repository instructions. For each task, apply the
minimal root-cause fix, run relevant local tests and Tessallite
fast-deploy/smoke only if needed; commit and push the named branches.
Return real test exit codes and full pushed SHAs.
Do not run GPT and do not merge anything.
```

**C. Follow-up review or merge — entirely user-authored**

```text
Amend the existing plan: review the just-pushed PERIOD branch
using GPT. Use the exact base/head SHAs and the review wording
in /home/oz/workplans/period-review.md. Save the findings file.
Do not automatically fix or merge.
```

The same interface can execute a later *explicit* merge plan whose instructions you supply at that time. No review or merge wording is stored as a default template.

## 14. Source notes and implementation caution

**Inputs used:** `tessallite-automation-spec.md` (reconstructed 23 Oct 2026 from the paused 19 Oct routine), `tessallite-status-handout.md` (last direct check 19 Oct), and the connected mirror's existing `AGENTS.md`, `CLAUDE.md`, local CI, deployment and issue-handling references. The source files describe a specific historical automation arrangement; this design does **not** claim that it is still running or that its branch tips are current.

**Key implementation caveats:** Verify actual agent CLI flags and the on-machine `GPT` interface rather than guessing; do not leak secrets into prompts/logs; respect the repository's restrictions on branch creation, existing local stacks and dirty working trees; do not make historical convergence thresholds default policy.

**Outcome:** A small system that lets the user **describe a whole Tessallite workplan once**—including per-machine AI agent assignments—and have it carried out across independent hosts. The tooling is reusable; the **workflow remains the user's runtime instruction**.
