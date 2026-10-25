# Specification Review — tessallite-bot

A full review of the implementation against the two governing specifications:

* **S1** — `docs/ui-specs.md` (version 2.0 at the time of this review; now 3.0) (Tessallite Runtime Workplan Orchestrator — UI Design
  Specifications, v2.0.0)
* **S2** — `docs/Tessallite_Runtime_Workplan_Orchestrator_Spec_v2.md` (the
  orchestrator behaviour specification, rev 2.0)
* **S3** — the Tessallite brand identity package
  (`tessallite/graphics/tessallite-brand-identity`)

**Date:** 25 October 2026 · **Verdict:** the implementation conforms to S1 and S3 with
**0 measured gaps**, and to S2 with **five open gaps (G1–G5)**. All five have since been
addressed — see §3a. Two of them were safety-relevant.

---

## 1. Method

| Check | How |
|---|---|
| API surface | every route in the running app diffed against S1 §23 — **0 missing**, 1 addition (`GET /api/agents`) |
| Command surface | CLI `--help` for all commands diffed against S2 §6 — **all present**, 2 additions (`watch`, `web`) |
| Rendered design | headless Chrome over the DevTools protocol, measuring computed styles, geometry and rendered text for ~60 values in both themes — **0 gaps** per theme |
| State & evidence | live artefact tree and `result.json` field list diffed against S2 §9 — **all fields present** |
| Behavioural requirements | source inspection for the S2 clauses that cannot be measured from the outside |

---

## 2. Conformance summary

### S1 — UI design specifications

| Section | Verdict |
|---|---|
| §1 philosophy, §1.2 five operational domains | ✅ all five present (Plans, Jobs, Machines, Agents, Configuration) |
| §2 layout, §3 tokens, §4 typography | ✅ measured 0 gaps in both themes |
| §5 iconography, §6 tabs, §7 header | ✅ |
| §8 component library | ✅ |
| §9–§13 the five views | ✅ |
| §14 status bar, §15 command palette, §16 modals, §17 alerts | ✅ |
| §18 streaming, §19 states, §20 responsive, §21 a11y, §22 shortcuts | ✅ |
| §23 API surface map | ✅ 16/16 endpoints, plus `GET /api/agents` |

### S2 — orchestrator behaviour

| Clause | Verdict |
|---|---|
| §1 free-form intake, no predefined workflow | ✅ |
| §2 reuse existing repo tooling, exact repository authority | ⚠️ **G5** |
| §3 one CLI app, no framework, one job per machine | ✅ |
| §4–§5 component boundaries, planner is a function, mode vocabulary | ✅ |
| §6 five commands + management surface | ✅ (2 additions) |
| §7 dispatch, worker sequence, agent adapters, Git ownership | ⚠️ **G1, G2, G3** |
| §7 local CI / deployment reuse | ✅ delegated to the agent by design; tessctl never runs a second matrix |
| §8 GPT review and merge as plan actions | ⚠️ **G4** |
| §9 two tables, artefact layout, states, recovery | ✅ (layout deviation = G4) |
| §10 configuration-driven, no secrets in the coordinator | ✅ |
| §11 worklist items 1–10 | ✅ 10/10 (failure paths covered by 22 orchestrator + 32 web tests) |
| §13 out-of-scope list | ✅ nothing from the list was built |

### S3 — brand identity package

| Item | Verdict |
|---|---|
| Colour tokens (`palette.tokens.css`) | ✅ applied verbatim, including the accessible `#8A94A6` |
| UI-kit radii (10px button / 14px card) and Inter | ✅ |
| Logo suite (horizontal, monochrome-white, submark, favicon) | ✅ used in the header and as the favicon |
| Typography (Inter / JetBrains Mono, tabular metrics) | ✅ |
| Accessibility rules (white-on-green yes, white-on-gold no, visible focus rings) | ✅ |

---

## 3. The gaps

### G1 — Mode policy is declared but never enforced at execution time · **severity: high**

**The spec says**

* §5: *"An explicit user instruction is required for code modification, **branch creation**, pushing, review invocation, and **main updates**."*
* §7 Git ownership: *"One writing owner for each active branch"*; *"The user names a branch or explicitly authorises branch creation; the planner may not invent a writable branch by itself."*
* The repository's own `AGENTS.md`: *"Never create a branch without explicit user approval — local or remote, and whatever the prefix… Stay on the branch the user named."*

**The code does**

`[modes.*] allows_branch_creation`, `allows_main` and `requires_named_branch` are parsed
(`config.py`), shown to the planner (`planner.py:61-63`) and used to **validate the plan**.
Nothing checks what the agent then *did*: `worker.py` records `git status --porcelain`,
`rev-parse HEAD` and the changed paths, but never compares the branch list before and
after, never checks whether `main` moved, and never checks whether a new branch appeared.

```bash
$ grep -rn "allows_branch_creation" automation/tessallite_bot/*.py
config.py:…      (parsed)
planner.py:…     (validation and prompt only)
web/routes_system.py:…  (reported in the config API)
# → no enforcement anywhere in the execution path
```

**Why it matters.** The safeguard the specification singles out most often is currently
advisory. A `code`-mode agent that creates a branch, or writes to `main`, is reported as a
successful job.

**Proposed fix.** Snapshot `git for-each-ref refs/heads` before the agent runs and compare
after. If a branch appeared that is not the plan's branch and the mode does not allow
branch creation → `BLOCKED` with *"the agent created branch X without authorisation"*. If
the SHA of `main` changed while the mode does not allow main → `BLOCKED`. Both facts belong
in `result.json` so the follow-up pass can reason about them.

---

### G2 — The worker does not verify that the agent binary exists on the host · **severity: medium**

**The spec says** §7 machine setup: *"Locally installed/authenticated Claude Code, Codex,
Pi or OpenCode as needed."*

**The code does** the console's probe endpoint checks binaries
(`web/routes_system.py:406`), but the worker launches the agent directly
(`worker.py`), so a missing or non-executable binary surfaces as an opaque non-zero exit
code rather than a clear "not installed here".

**Proposed fix.** In the worker, before launching: `command -v <configured command>` (or
`test -x` for an absolute path) on the target host; on failure → `BLOCKED` with
*"agent X is not available on host Y"*.

---

### G3 — Already-running agent processes on the host are not detected · **severity: medium**

**The spec says** §7: *"At start, check live SSH connectivity, installed agents, checkout
path, current branch, **current process owner**, local stack ownership and whether another
task is active. **Detect and respect already running detached Codex/Claude jobs**, including
the historic cleo/integration-work runner where applicable."*

**The code does** the machine lock serialises *tessctl's own* jobs against each other. An
agent started outside tessctl — a manually launched `codex` on cleo, or the historic
integration-work runner — is invisible to it.

**Proposed fix.** Before dispatch, list processes matching the configured agent binaries on
the host (`ps -eo pid,etimes,cmd`). Report them in the job record; optionally block the job
when the process is not one of ours (config-driven, since a shared host may legitimately
run another agent).

---

### G4 — Review evidence lands outside the specified layout, and the reviewed SHA is not recorded · **severity: low**

**The spec says** §9 layout: `reviews/<requested-review>/Deep-review findings.md  # only
if requested`; §8: *"Save its actual output, including `Deep-review findings.md` if
produced, and record the reviewed target SHA and command exit status."*

**The code does** the agent's `output_file` is written into the job directory
(`worker.py:245`) and the coordinator copies it next to the result — so the findings are
recorded, but not under `reviews/`, and `result.json` carries the checkout's start/end SHA
rather than an explicit *reviewed base → head* pair.

**Proposed fix.** When `output_file` is configured, also write
`plans/<plan>/reviews/<job>/<output_file>` and add `reviewed: {base, head}` to
`result.json`.

---

### G5 — The shipped example configuration accepts the remote the spec forbids · **severity: medium**

**The spec says** §2: *"**Repository authority:** `M-O-Othman/tessallite-workspace-mirror`.
**Do not substitute** `M-O-Othman/tessallite-workspace`, even if a worker has another
checkout or Git remote configured."*

**The code does** `config.example.toml` lists all three URLs in `allowed_remotes`:

```toml
allowed_remotes = [
  "https://github.com/M-O-Othman/tessallite-workspace-mirror.git",
  "git@github.com:M-O-Othman/tessallite-workspace-mirror.git",
  "https://git.tessallite.io/tessallite/tessallite-workspace.git",   # ← the substituted repo
]
```

The worker's remote check only refuses remotes *outside* this list, so the example
configuration effectively authorises the very substitution the spec forbids.

**Proposed fix.** Remove the third entry from the example; keep the two mirror URLs. (The
local test configuration has its own list and is unaffected.)

---

## 3a. What was done about the gaps

All five gaps are now closed. Each fix is covered by a test, and the safeguards are
visible in the console.

### G1 — the mode policy is now enforced against what the agent actually did ✅

The worker snapshots the repository before the agent runs and compares afterwards:

* `git for-each-ref refs/heads` → the branch list and the commit each branch points at
* `git ls-remote --heads origin` → the remote refs (best effort)

After the agent finishes, the worker derives `created_branches`, `deleted_branches`,
`moved_branches`, `protected_changed` and `pushed_refs`, and applies the mode policy:

| Rule | Outcome |
|---|---|
| a **read-only** job created or moved a branch | `BLOCKED` — *"a read-only job modified the checkout"* |
| a job created a branch it was not authorised to create | `BLOCKED` — *"the agent created branch(es) without authorisation: …"* |
| a job wrote to a **protected** branch its mode does not allow | `BLOCKED` — *"the agent wrote to protected branch(es): …"* |

The protected branches are configuration (`[worker] protected_branches`, default `main`),
and the mode permissions are the ones already declared in `[modes.*]`. Every fact is
recorded in `result.json` under `policy`, so the follow-up pass can reason about it.

*Tests:* `test_read_only_job_that_commits_is_blocked`,
`test_unauthorised_branch_creation_is_blocked`,
`test_protected_branch_write_is_blocked`, `test_clean_policy_run_records_the_evidence`.

### G2 — the worker verifies the agent binary before launching it ✅

`command -v <command>` (or an executable check for an absolute path) runs on the target
host first. A missing binary is now `BLOCKED` with *"the agent … is not installed or not
executable on host …"* instead of an opaque exit code. The fact is recorded as
`preflight.agent_available`.

*Test:* `test_missing_agent_binary_blocks_the_job`.

### G3 — already-running agents on the host are detected ✅

Before launching, the worker lists the processes whose **executable is** the configured
agent binary (a helper that merely mentions the name is not counted) and compares each
process's working directory with the checkout. The findings land in
`preflight.foreign_agents`; a process in the same checkout is flagged
`same_checkout: true`. The job is blocked when `[worker] block_on_foreign_agent = true`
(default `false`: report and continue).

*Verified live:* a read-only run reported three real `claude` processes on the host, none
in the sample checkout, while the plugin daemon and the browser host were correctly
ignored.

### G4 — review evidence follows the specified layout and records the target ✅

The coordinator copies an agent's output artefact to
`plans/<plan>/reviews/<job>/<artefact>` (the layout the specification gives) as well as
beside the result, and the worker records `review_target: {base, head}` for any
evidence-producing action, so a review is tied to a commit range.

### G5 — the example configuration no longer accepts the substituted repository ✅

`config.example.toml` now lists only the two mirror URLs. The repository the
specification forbids substituting is no longer an accepted authority.

### The console now shows the safeguards

A **Policy & Pre-flight** card in the Execution & Telemetry tab reports, for the selected
job: the agent binary and whether it was available, the foreign agents found (pid, command,
whether it was in the same checkout), the protected branches, the branches created, moved
and deleted, the protected branches that changed, the refs that were pushed, the review
target, and any violation. The Configuration Authority tab gained a **Worker Safeguards**
panel showing `protected_branches`, `detect_foreign_agents`, `block_on_foreign_agent`,
`verify_remote_before_run` and `require_clean_worktree`, and the machine probe now lists
the agents already running on the host.

---

## 4. Deliberate deviations (documented, not defects)

| Deviation | Reason |
|---|---|
| Package `automation/tessallite_bot/`, command `tessallite-bot`, state root `~/.local/share/tessallite-bot` | the rename requested on 25 Oct 2026 |
| The console's default appearance is the **brand package**; the specification's dark console is retained as the "Spec Dark" theme | the brand identity package was supplied as the design system |
| The workflow snippets are generated by the server from the configured estate instead of the literal §10.1 text | the console must not hard-code a host name |
| The machine probe uses the machine's configured `python` instead of a literal `python3` | the interface is configuration-driven |
| `GET /api/agents`, the `watch` and `web` commands, the background scheduler | additions; the UI specification's five operational domains need an Agents surface, and the orchestrator specification expects the scheduler to be runnable unattended |
| Plan-level state is derived from the jobs (`DONE`/`FAILED`/`BLOCKED`/`STOPPED`) | so the console's "Active Dispatches" metric is truthful |
| The worker never pushes, merges, builds or deploys itself | by design (§7: the agent performs those actions); tessctl records the resulting SHA, changed paths and exit codes |

---

## 5. What is *not* verified

| Item | Why it is open |
|---|---|
| SSH transport end-to-end | the automated suite drives a `local = true` machine; the SSH path was exercised manually against `cleo` |
| A live review action | the bridge is unit-tested and wired as an agent, but no plan has driven a real `GPT` review |
| The Issue Hub path from a worker | no plan has yet asked a worker to read the live Issue Hub |
| A writing job (commit/push) | only read-only plans have been dispatched |
| Browser-level visual review of the brand scheme | the DOM and computed styles are asserted programmatically; no human has signed off the rendered result |

---

## 6. Recommended order of work

1. **G1** — enforce the branch/main policy after the agent runs (the only gap that can
   invalidate a completed job).
2. **G5** — one-line fix in the example configuration.
3. **G2** + **G3** — host-side pre-flight checks in the worker; together they make the
   "occupied host" case explicit instead of implicit.
4. **G4** — evidence organisation only.
5. Then close the five unverified paths in §5 with live runs.
