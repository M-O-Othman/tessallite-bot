# tessctl — Implementation Preparation

Prepared from `docs/Tessallite_Runtime_Workplan_Orchestrator_Spec_v2.md` (rev 2.0, 23 Oct 2026)
against the **live** environment on 24 Oct 2026. Every fact below was verified by inspection,
not carried over from the 19 October handout.

Status: **ready to implement** — one bounded task, no phases, no ceremonies.

---

## 1. Verified environment facts

### 1.1 Hosts

| Host | Reachable | Role in this delivery |
|---|---|---|
| `linuxOX` (this machine, `oz@linuxox`) | local | **Control machine** + worker. Python 3.12.12, SQLite 3.45.1, `tmux`, `flock`, `jq` present. |
| `cleo` (`oz@cleo`, key `~/.ssh/id_ed25519`) | yes, `BatchMode` OK | Worker. Codex + Claude Code only. |
| `roshmagicbook` | **no** — `Permission denied (publickey,password,keyboard-interactive)` | Excel test host from the old handout. **Unusable until a key is installed.** Configured but disabled. |

Real machine aliases ("machine 1" / "machine 2") must be mapped by the user or a local alias
table; they are not guessable.

### 1.2 Agent CLIs (installed & `--help` checked)

| Agent | linuxOX | cleo | Verified invocation |
|---|---|---|---|
| codex | `/home/oz/.local/bin/codex` | `/usr/local/bin/codex` | `codex exec -C <dir> -s <sandbox> --output-last-message <file> -` (prompt on stdin); `--json` for JSONL events |
| claude | `/home/oz/.npm-global/bin/claude` | `/usr/local/bin/claude` | `claude -p` (prompt on stdin), `--allowedTools`, `--permission-mode`, `--add-dir` |
| pi | `/home/oz/.npm-global/bin/pi` | **absent** | `pi -p --mode json` (prompt on stdin), `--no-session`, `--tools/-t`, `--exclude-tools/-xt` |
| opencode | `/home/oz/.npm-global/bin/opencode` | **absent** | `opencode run --dir <dir> --format json --agent <a>`, `-f/--file` to attach files |

Notably **absent**: `codex exec` has **no** `--cd` flag (it is `-C/--cd`), `pi` has no
`--print <file>` variant (it is `-p/--print` with the prompt as a positional/stdin), and
`opencode` has no documented stdin mode — its prompt must be passed positionally or via `-f`.

The old automation spec's `danger-full-access` Codex invocation is **not** a default here:
sandbox is chosen per job mode (`read` → `read-only`, `code`/`main-write` → `workspace-write`).

### 1.3 The `GPT` review bridge (real interface, inspected)

`/home/oz/.local/bin/GPT` — bash script, drives the browser-backed `chatgpt-cli`
(`/home/oz/gpt/chatgpt-cli/scripts/run.py`).

```
Usage: GPT "prompt" [--out PATH]
exit 0 = success, 1 = ChatGPT command failed, 2 = usage error
```

No timeout (Pro reasoning can take 30+ minutes). Only present on linuxOX — a GPT review job
must be routed to a host that has it. Empty/missing output ⇒ `BLOCKED`, never "approved".

### 1.4 Tessallite workspace checkouts (authoritative code)

| Host | Checkout | `origin` | HEAD |
|---|---|---|---|
| linuxOX | `/media/oz/work/my-code/tessallite-workspace/tessallite-workspace` | `https://git.tessallite.io/tessallite/tessallite-workspace.git` | `d7c806911` (main, **dirty**: 2 modified files + 1 untracked tarball) |
| cleo | `/work/my-code/tessallite-workspace/tessallite-workspace` | same URL | `bd12426de` (main) |

Both hosts also have `remotes/github-mirror/*` and `remotes/mirror/merged-work` refs.

**The spec's "authoritative remote" (`M-O-Othman/tessallite-workspace-mirror`) is a GitHub repo
that exists and is reachable** (`git ls-remote` → `bd12426de`, the same SHA as the GitLab
`origin` HEAD). The spec's rule "do not substitute `M-O-Othman/tessallite-workspace`" refers
to the *tessallite-workspace* repo, which is exactly what both live checkouts point at.

> **Open question O-1 (needs owner ruling):** the live `origin` on both workers is the GitLab
> `tessallite-workspace.git`, but the spec names the GitHub mirror as repository authority.
> Default: accept **either** of the two known URLs as the authoritative mirror (config lists
> both), and fail closed on anything else. The agent is instructed to use the *mirror named in
> the plan* for fetch/push.

### 1.5 Repository tooling to reuse (do not rebuild)

From the workspace repo (`AGENTS.md` / `CLAUDE.md` are the governing instructions):

| Tool | Interface |
|---|---|
| `scripts/run-like-ci.sh` | `bash scripts/run-like-ci.sh [job ...]` — jobs: `model-service query-router optimizer scheduler agent-service gateway shared frontend lint docs-index lockfile-check agentic-testing-guards community-export-leakcheck all` |
| `scripts/ci_gate_manifest.py` | `python3 scripts/ci_gate_manifest.py --json` → required gates: `lint, docs-index, lockfile-check, agentic-testing-guards, community-export-leakcheck, frontend, model-service, query-router, optimizer, scheduler, agent-service, gateway, shared` |
| `scripts/scoped-commit.sh` | `scripts/scoped-commit.sh --message-file FILE -- PATH...` (uses `git commit --only`; never `git add -A`) |
| `deploy/fast-rebuild-deploy/fast-deploy.sh` | **the only** sanctioned local-stack rebuild/migrate/smoke path |

Binding repo constraints extracted from `AGENTS.md` (must be honoured by worker agents, and
enforced by the coordinator where mechanical):

1. **Never create a branch without explicit user approval** (any prefix, local or remote).
   Stay on the branch the user named; apply to another worktree's branch with detached HEAD +
   `git push origin HEAD:<branch>` — no staging branch.
2. **One local stack, one port set** per host: compose project `infra`, web 3000, add-in 3443,
   gateway 8080, JDBC 5433. No second compose project / override file / port set.
3. Never `docker compose build|up|restart|down` by hand — use `fast-deploy.sh`.
4. Public addresses come from `tessallite/.env`, by machine name.
5. Warn the user before any redeploy (Excel add-in breaks on frontend restart).
6. Stage only task-owned files; `git commit -a` / `git add -A` are forbidden.

### 1.6 Issue Hub (single source of truth, read/use as instructed)

* CLI: `issue` (pyenv shim) → `issue create|find|update`, with `--url/--token/--project/
  --repository/--branch/--worktree` overrides.
* Config on linuxOX: `~/.config/tessallite-issue-hub/config.json` →
  `ISSUE_HUB_URL=https://tessallite-issue-hub-7jiuajtkzq-uw.a.run.app`,
  `ISSUE_HUB_PROJECT=tessallite-workspace`, `ISSUE_HUB_REPOSITORY=tessallite-workspace`,
  token present (mode 0600). **Token must never enter plans, job JSON, SQLite or logs.**
* Source of the client: `/media/oz/work/my-code/issue-registry` (`src/issue_cli`, handbook
  `docs/Agent.md`).
* `issue find` supports `--status --severity --tag --branch --owner --limit --offset --export
  --fields` — enough for the "retrieve issues" jobs without writing anything.

### 1.7 Live process state (must be respected, not duplicated)

On cleo: long-lived `codex` TUI + `codex app-server` daemons and a `claude` session are
already running; ~30 detached worktrees exist under
`/work/my-code/tessallite-workspace/{codex,claude}-worktrees-cleo/`. The worker must detect
an occupied host and an occupied branch before dispatch, and must never re-use or reset a
worktree it does not own.

---

## 2. Repository target

* Remote: `https://git.tessallite.io/tessallite/tessallite-bot.git` — cloned to
  `/media/oz/work/my-code/tessallite-automation/tessallite-bot`; **the repo is empty**
  (no commits), so this delivery is the repo's first content.
* Push credentials for `git.tessallite.io` exist in `~/.git-credentials` (git identity
  `M-O-Othman <mothman.post@gmail.com>`).
* New package root: `automation/tessctl/` (per spec §11), plus `docs/` for the spec.

---

## 3. Component design (spec §4/§11 → files)

```
automation/tessctl/
  README.md              operational help: 3 copyable plan examples (§11.9)
  __init__.py
  __main__.py            python -m tessctl
  cli.py                 argparse: run | amend | status | logs | stop | resume
  config.py              TOML load/merge, machine aliases, remote allow-list
  planner.py             one coding-agent CLI call → validated job JSON
  coordinator.py         SQLite state, event loop, dispatch, locks, recovery
  worker.py              runs ON the target host: lock, repo checks, agent, result.json
  agents.py              codex / claude / pi / opencode argv builders
  gpt_bridge.py          GPT "<exact user text>" --out <artifact>; empty ⇒ BLOCKED
  config.example.toml
  tests/test_orchestrator.py
```

### 3.1 State (spec §9 — exactly two tables)

`plans(id, revision, raw_plan_path, state, created_utc)` and
`jobs(id, plan_id, machine, agent, branch, mode, depends_on_json, state, result_path,
remote_pid)`. States: `QUEUED RUNNING DONE BLOCKED FAILED STOPPED`.

State root: `~/.local/share/tessctl/` with the artifact layout from §9
(`plans/<PLAN_ID>/{original-workplan.md,amendments/NNN.md,interpreted-jobs.json,J*/…}`).

### 3.2 Planner (spec §5)

* One call to the configured CLI (`[planner] agent = "codex"`) using
  `codex exec -o <last-message-file> -` with the plan text on **stdin**.
* The planner prompt contains: the **verbatim plan**, the machine/agent capability table, the
  mode vocabulary (`read|code|main-write`), the JSON schema, and the hard rules
  (never invent a branch, never widen the plan, no shell, "get the issues" ≠ "fix").
* Output is parsed from the agent's final message, then validated **deterministically**:
  machine must exist in config, agent must be installed on that machine, `mode` ∈ vocabulary,
  `depends_on` must reference known job ids, `branch` must appear in the plan text when the
  job is not `read` (else the job is emitted as `BLOCKED` with a missing-authority note).
* The planner output is **never** executed as shell. Only known fields are used.

### 3.3 Coordinator (spec §7)

* Event loop tick (default 5 s): for each `RUNNING` plan, find `QUEUED` jobs whose
  `depends_on` are all `DONE`; enforce **one job per machine** and **one writer per branch**;
  dispatch ready jobs.
* Dispatch = copy `worker.py` + a job payload JSON to
  `~/.local/share/tessctl/jobs/<PLAN>/<JOB>/` on the target host, then
  `ssh <host> 'nohup python3 worker.py … > agent.log 2>&1 & echo $!'` → the **remote PID** is
  stored in `jobs.remote_pid`, so the job survives a disconnected control terminal.
* Idempotent dispatch: a job already `RUNNING` with a live remote PID is never re-launched;
  on coordinator restart the worker lock/PID/result are inspected first (§9).
* `amend` appends `amendments/NNN.md`, bumps `plans.revision`, and re-runs the planner **only**
  for the new text, adding jobs — completed jobs are never rewritten.
* Deferred expansion: a plan whose jobs depend on "issue inventory" gets one extra planner
  pass when the upstream job reaches `DONE`, with the real issue IDs in the context.

### 3.4 Worker (runs on the target host)

1. `flock` the machine lock (`~/.local/share/tessctl/machine.lock`) — non-blocking; if held,
   the job stays `QUEUED` and the coordinator retries later.
2. Verify the checkout exists, and that `git remote get-url origin` is in the allow-list
   (§1.4). Wrong remote ⇒ `BLOCKED` with the actual URL in `result.json`.
3. Verify branch/worktree: if the plan names a branch, `git rev-parse --abbrev-ref HEAD` must
   match, else `BLOCKED` (never silently switch). Dirty tree ⇒ report, do not reset/stash.
4. `git fetch` the named mirror when the task needs current code; record `start_sha`.
5. Build the agent argv from `agents.py` (argv list, prompt on stdin, **no shell string
   interpolation**), and record the exact argv + exit code in `result.json`.
6. Collect: `end_sha`, `git status --porcelain` paths, produced artifacts, exit code.
7. Write `result.json` **atomically** (tmp file + `os.replace`) and release the lock.

### 3.5 Agent adapters (verified flags, per §1.2)

| Agent | argv sketch | Mode → permissions |
|---|---|---|
| codex | `codex exec -C <dir> -s <read-only\|workspace-write> --output-last-message <file> --json -` | `read` ⇒ `read-only`; `code`/`main-write` ⇒ `workspace-write` (never `danger-full-access` by default) |
| claude | `claude -p --output-format stream-json --verbose` (+ `--allowedTools`/`--permission-mode` per mode) | `read` ⇒ no edit/write tools; else default tools |
| pi | `pi -p --mode json --no-session` (+ `-t`/`-xt` per mode) | `read` ⇒ `-xt edit write` |
| opencode | `opencode run --dir <dir> --format json` (+ `-f <prompt-file>`) | `read` ⇒ `--agent plan` where available |

Prompt = *the original plan text* + *the job's assigned excerpt* + the machine's governing
instruction files (referenced, not inlined wholesale) + the artefact paths.

### 3.6 GPT bridge (spec §8)

Run on a host that has `GPT`. Command: `GPT "<user's exact review text>" --out <plan>/reviews/<name>/review-output.md`.
Record the reviewed base/head SHA and exit code. If the output file is missing/empty ⇒ job
state `BLOCKED` with `error="no review output"`. Never synthesise a verdict, prompt template
or severity policy.

### 3.7 Merge / integration (spec §8)

No merge state machine. A merge request in the plan becomes a normal `code`/`main-write` job
whose instruction text is the user's exact merge wording; the coordinator only verifies the
destination branch identity and that the plan authorised it, then lets the named agent do the
Git work and report the resulting SHA.

---

## 4. Configuration

`~/.config/tessctl/config.toml` (copy from `config.example.toml`):

```toml
[git]
repository = "M-O-Othman/tessallite-workspace-mirror"
remote_url  = "https://github.com/M-O-Othman/tessallite-workspace-mirror.git"
allowed_remotes = [
  "https://github.com/M-O-Othman/tessallite-workspace-mirror.git",
  "git@github.com:M-O-Othman/tessallite-workspace-mirror.git",
  "https://git.tessallite.io/tessallite/tessallite-workspace.git",
]

[planner]
agent = "codex"

[state]
root = "~/.local/share/tessctl"

[machines.linuxOX]
ssh = "linuxox"
repo = "/media/oz/work/my-code/tessallite-workspace/tessallite-workspace"
agents = ["codex", "claude", "pi", "opencode"]
gpt = true
local = true

[machines.cleo]
ssh = "cleo"
repo = "/work/my-code/tessallite-workspace/tessallite-workspace"
agents = ["codex", "claude"]
gpt = false

[machines.roshmagicbook]
ssh = "roshmagicbook"
repo = ""
agents = []
enabled = false            # unreachable: publickey denied
```

No secrets in this file. `ISSUE_HUB_TOKEN` and provider keys stay on each worker.

---

## 5. Implementation order (single pass)

1. `config.py`, `cli.py` skeleton, SQLite schema + `state.sqlite3` init.
2. `planner.py` (prompt, CLI call, validation) with a fake-CLI test.
3. `agents.py` argv builders + unit tests per agent/mode.
4. `worker.py` (lock, repo verification, agent launch, `result.json`).
5. `coordinator.py` (dispatch loop, machine/branch locks, SSH, recovery, amendments,
   deferred planner pass).
6. `gpt_bridge.py`.
7. `tests/test_orchestrator.py` — the six failure paths the spec names (§11.10):
   fake CLI output · wrong Git remote · two writers to one branch · occupied host ·
   restart without double-launch · missing GPT findings file.
8. `README.md` (help + examples) and `config.example.toml`.

---

## 6. Failure-path test plan (spec §11.10)

| # | Case | Assertion |
|---|---|---|
| 1 | Fake planner CLI emitting valid/invalid JSON | valid ⇒ jobs created; invalid ⇒ plan rejected with a readable reason, no dispatch |
| 2 | Worker in a checkout whose `origin` is not allow-listed | job ⇒ `BLOCKED`, no agent launched, actual URL recorded |
| 3 | Two write jobs, same branch, different machines | second job waits for the first to release the branch lock |
| 4 | Host already locked (stale `flock` held by another process) | second job stays `QUEUED`, no SSH launch |
| 5 | Coordinator restarted while a job is `RUNNING` with a live remote PID | job is re-adopted, **not** re-launched |
| 6 | GPT returns empty output / no findings file | job ⇒ `BLOCKED`, artefact recorded as missing — never "approved" |

---

## 7. Open questions for the owner (need a ruling before/while implementing)

* **O-1 — authoritative remote.** Live workers use GitLab `tessallite-workspace.git`; the spec
  names the GitHub mirror. Proposal: allow-list both (config above), plan decides which is
  pushed. *Default if no answer: allow-list both, and block only unknown remotes.*
* **O-2 — roshmagicbook.** SSH is denied from linuxOX. Options: install the public key
  (then it becomes the Excel-check host for plans that ask for it) or leave it disabled.
  *Default: leave disabled; the coordinator reports it as unreachable rather than failing the plan.*
* **O-3 — GPT host.** `GPT` exists only on linuxOX. A "review on cleo" plan must therefore run
  the review on linuxOX (or cleo must get the script). *Default: route the GPT job to a host
  that has it and record that substitution in the job instructions.*
* **O-4 — dirty linuxOX checkout.** The main linuxOX workspace has 2 modified files and an
  untracked tarball. Workers must use a dedicated worktree or refuse; they must never reset it.
  *Default: prefer a per-job detached worktree derived from the named branch; never touch the
  dirty tree.*
* **O-5 — control host.** linuxOX runs both roles (coordinator + worker). Acceptable, but the
  coordinator's own process must never be counted as "host busy" for its own local jobs.

---

## 8. Out of scope (reaffirmed from spec §12)

No fixed review/fix/merge workflow · no hardcoded machine-agent pairs · no automatic GPT
reviews or severity adjudication · no merges/`main` writes without the current plan's
instruction · no GitHub Actions / new CI matrix / second issue store · no web dashboard ·
no broker/queue infrastructure · no rebuild of Tessallite's own tests, deploy scripts or the
`GPT` reviewer.
