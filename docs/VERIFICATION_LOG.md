# tessallite-bot — Verification Log

Every test performed against `tessallite-bot` from first implementation to the live sample-project
runs, with the evidence that was actually observed. This is a record of what was proven, not
a plan.

* **Date of the live runs:** 24 October 2026
* **Control host:** `linuxOX` (`oz@linuxox`), Python 3.12.12, git 2.43.0
* **Sample project:** `File-Commander` (`https://github.com/M-O-Othman/File-Commander.git`),
  branch `lite-version`, base commit `32d9692`
* **Agent CLIs exercised:** codex-cli 0.164.0, Claude Code 2.1.296, pi 1.4.0, opencode 1.15.13

---

## 1. Test inventory

| # | Layer | What it proves |
|---|---|---|
| U1–U22 | Unit (fake CLIs) | The six failure paths from spec §11.10 plus the configuration contract |
| S1 | Smoke (fake CLIs) | The whole pipeline: plan → planner → dispatch → worker → agent → result |
| L1–L8 | Live (real CLIs) | The same pipeline with real agents on a real codebase |

---

## 2. Unit tests — `automation/tessallite_bot/tests/test_orchestrator.py`

Run: `cd automation && python3 -m unittest tessallite_bot.tests.test_orchestrator -v`
Result: **22 tests, all passing** (see §6 for the run that closed the last defect).

| # | Test | Proves | Result |
|---|---|---|---|
| U1 | `test_code_contains_no_site_specific_names` | No host/repo/agent name appears in any package source file | PASS |
| U2 | `test_missing_config_is_an_error_not_a_default` | A missing configuration file is an error, never a built-in default | PASS |
| U3 | `test_machine_facts_come_from_the_file` | Machines, aliases and allowed remotes are read from the file | PASS |
| U4 | `test_unconfigured_planner_agent_is_rejected` | A planner agent that is not configured is rejected before execution | PASS |
| U5 | `test_valid_planner_output_produces_jobs` | A well-formed planner response yields a QUEUED job | PASS |
| U6 | `test_invalid_planner_output_is_rejected` | A malformed planner response produces no jobs and a readable reason | PASS |
| U7 | `test_machine_not_in_plan_is_blocked` | A job for a machine the plan never mentions is BLOCKED | PASS |
| U8 | `test_agent_not_installed_on_machine_is_blocked` | A job naming an agent absent from that host is BLOCKED | PASS |
| U9 | `test_branch_not_named_in_plan_is_blocked` | A writing job whose branch is not in the plan is BLOCKED (no invented authorisation) | PASS |
| U10 | `test_one_writer_per_branch` | A second writer on the same branch is held back | PASS |
| U11 | `test_plan_and_jobs_are_recorded` | Plan, workplan text and interpretation are persisted as artefacts | PASS |
| U12 | `test_wrong_git_remote_blocks_the_job` | A checkout whose `origin` is not allow-listed is BLOCKED, agent never launched | PASS |
| U13 | `test_authorised_remote_runs_the_agent` | An allow-listed remote proceeds and records the start SHA | PASS |
| U14 | `test_named_branch_must_be_checked_out` | A job naming a branch that is not checked out is BLOCKED (no silent switch) | PASS |
| U15 | `test_occupied_host_leaves_the_job_queued` | A held machine lock leaves the job QUEUED instead of running it | PASS |
| U16 | `test_live_worker_is_readopted_not_relaunched` | On restart, a live worker is re-adopted, never launched twice | PASS |
| U17 | `test_empty_review_output_is_blocked_not_approved` | An empty review is BLOCKED, not an approval | PASS |
| U18 | `test_real_output_is_recorded` | A non-empty review output is recorded with its size | PASS |
| U19 | `test_empty_review_output_is_blocked` | An agent configured with `require_nonempty_output` that writes nothing ⇒ BLOCKED | PASS |
| U20 | `test_task_only_prompt_uses_the_exact_assigned_wording` | `prompt_content = "task"` sends only the assigned wording | PASS |
| U21 | `test_dedicated_worktree_is_created_when_configured` | `create_worktree` produces a detached per-job worktree with matching SHAs | PASS |
| U22 | `test_worker_artefacts_never_land_in_the_checkout` | The agent's output file is written beside the job, never into the repository | PASS |

---

## 3. Smoke test — fake CLIs (S1)

A throwaway configuration in `/tmp` with a fake planner, a fake agent and a `local = true`
machine. Nothing site-specific is in the code; the test writes the whole configuration.

| Step | Observed |
|---|---|
| `tessallite-bot run --text "On localhost use the fake agent …"` | Plan `S-20261024-001` created, summary printed, job dispatched |
| Worker on the "host" | Fake agent executed in the checkout; `result.json` written with `state=DONE` |
| `tessallite-bot status` | Job reported DONE |
| `tessallite-bot amend S-… --text "…"` | Revision bumped to 2; a colliding job id was renamed `J1-2` (work is never dropped) |
| `tessallite-bot stop` / `resume` | Stopped and resumed correctly; a live worker was re-adopted |
| `tessallite-bot logs` | Worker stdout captured in `J1/agent.log` |

---

## 4. Live runs — real CLIs on the sample project

Each run used the real planner (codex) and a real worker agent. Evidence is the plan
directory under `~/.local/share/tessallite-bot/plans/`.

### L1 — Planner cannot start outside a git repository → **DEFECT D1**

| | |
|---|---|
| Plan | `P-20261024-001` |
| Plan text | "On sample use codex to inspect the File-Commander repository …" |
| Expected | The planner interprets the plan |
| Actual | `planner agent 'codex' exited with code 1` — stderr: *"Not inside a trusted directory and --skip-git-repo-check was not specified."* |
| Verdict | **FAIL** → defect D1 |

### L2 — First successful live run (codex) → **DEFECT D2 found**

| | |
|---|---|
| Plan | `P-20261024-002` |
| Result | `state=DONE`, agent exit 0, `start_sha == end_sha == 32d969218262` |
| Report | A real, correct report of the stack (FastAPI/Uvicorn backend, React 19 + Vite 7 frontend), the entry points and the documented start commands, with the agent stating it modified nothing |
| Verdict | **PASS with defect** — the report was correct, but `changed_paths` contained `agent-message.txt`: the agent's output file had been written **into the sample repository** → defect D2 |

### L3 — Re-run after D1/D2 fixes

| | |
|---|---|
| Plan | `P-20261024-003` |
| Result | `state=DONE`, exit 0, `changed_paths = []`, sample repository `git status` **clean** afterwards |
| Verdict | **PASS** — D1 and D2 confirmed fixed on the real path |

### L4 — Claude Code as the worker agent

| | |
|---|---|
| Plan | `P-20261024-004` |
| Result | `state=DONE`, exit 0, SHA unchanged, `changed_paths = []` |
| Report | A real, accurate summary of the backend behaviour (five routers, document gathering, LLM chat, knowledge graph) |
| Verdict | **PASS** |

### L5 — pi as the worker agent

| | |
|---|---|
| Plan | `P-20261024-005` |
| Result | `state=DONE`, exit 0, SHA unchanged, `changed_paths = []` |
| Report | A real, per-file description of the five files under `backend/routers` with sizes and responsibilities |
| Verdict | **PASS** — after the prompt-delivery fix (§5, D3) |

### L6 — A request the planner must refuse

| | |
|---|---|
| Plan | `P-20261024-006` |
| Plan text | "On sample use **opencode** to review the backend code …" (opencode is not an available agent on that host) |
| Expected | The assignment is refused, visibly |
| Actual | Planner returned `{"jobs": []}`; the plan silently had **zero jobs** and still reported `RUNNING` |
| Verdict | **FAIL** → defect D4 |

### L7 — Refusal is now explicit

| | |
|---|---|
| Plan | `P-20261024-007` |
| Actual | `plan P-20261024-007 — FAILED`, with the reason printed and stored in `interpretation-error.txt` |
| Verdict | **PASS** — D4 confirmed fixed |

### L8 — Dependency sequencing on one host

| | |
|---|---|
| Plan | `P-20261024-008` |
| Plan text | "On sample use codex to list the files under backend/services. **After that job is finished**, use claude on sample to summarise …" |
| Interpretation | `J1: codex on sample [read]`, `J2: claude on sample [read] after=J1` |
| Execution | J1 DONE, then J2 DONE (serialised by the dependency *and* by the one-job-per-machine rule) |
| Verdict | **PASS** |

---

## 5. Defects found by these tests, and their fixes

| ID | Found by | Symptom | Fix | Commit |
|---|---|---|---|---|
| **D1** | L1 | The planner could not start: codex refuses to run outside a git repository | `--skip-git-repo-check` added to the codex template in the configuration (a configuration change, not a code change) | `9bca436` (config) |
| **D2** | L2 | The worker's job directory was relative, so the agent's output file (`agent-message.txt`) was written **into the user's repository** | The worker resolves the job directory, payload path and all artefact paths to absolute paths before running | `9bca436` |
| **D3** | L5 | `pi` ignores stdin — the prompt never reached it, and its `--mode json` produced event noise instead of the answer | The pi template was corrected to `prompt_via = "arg"` with the default text mode, verified against the installed CLI | configuration only |
| **D4** | L6 | A plan the planner refused (zero jobs) was recorded as `RUNNING` with nothing to do and no message | A plan with no executable job is marked `FAILED` and the reason is stored in `interpretation-error.txt` and printed | `9bca436` |

D2 is the important one: without it, every read-only job would have left a file in the
user's working tree. It is now covered by the regression test U22.

---

## 6. State of the suite after the fixes

```
$ cd automation && python3 -m unittest tessallite_bot.tests.test_orchestrator -v
...
Ran 22 tests in 1.069s
OK
```

---

## 7. Findings that are **not** defects in tessallite-bot

| Observation | Meaning |
|---|---|
| `opencode run` on this host prints only a `step_start` event and exits 0 with no model output | opencode has no working provider here. It is therefore **not** listed as an available agent for the local test machine; the template stays in the example configuration for hosts where it works. |
| A codex agent reported `cat` failing with a "sandbox loopback error" and recovered by using `rg` | Codex sandbox behaviour on this host, not a tessallite-bot fault. The agent still produced a correct report. |
| The first codex run of a trivial prompt consumed ~24k tokens | Codex's own system-prompt overhead, not tessallite-bot's. |

---

## 8. Not yet verified

| Item | Why it matters |
|---|---|
| A job on a **remote** host (SSH transport) end-to-end | The SSH path was exercised manually against `cleo`; the automated suite uses a `local = true` machine |
| The `GPT` review bridge as a live plan action | The bridge is unit-tested (U17/U18/U19) and wired as a configurable agent, but no live `GPT` review has been driven through a plan |
| The Issue Hub path from a worker | No live plan has yet asked a worker to read the real Issue Hub |
| The follow-up planning pass with a dependency that yields new work | The code path exists and is unit-covered; no live plan has produced a second pass |
| A **writing** job (commit/push) on the sample project | Only read-only jobs have been run; the write path needs an explicit branch-authorised plan |

---

## 9. How to reproduce

```bash
cd /media/oz/work/my-code/tessallite-automation/tessallite_bot/automation

# unit suite (fake CLIs, no network, no agents)
python3 -m unittest tessallite_bot.tests.test_orchestrator -v

# web API + console conformance suite
python3 -m unittest tessallite_bot.tests.test_web -v

# live read-only run against the sample project
./tessallite_bot/bin/tessallite-bot --config tessallite_bot/config.toml run --text \
  "On sample use codex to inspect the File-Commander repository and report its tech stack. Do not modify any file."

# inspect the evidence
tessallite-bot status
./tessallite_bot/bin/tessallite-bot --config tessallite_bot/config.toml logs P-<id>
```

---

## 10. Web console conformance (second pass, 25 October 2026)

The console added in commit `dd112f7` was reconciled against the UI specification 2.0 (now `docs/ui-specs.md` version 3.0)
(UI Design Specifications v2.0.0). The section-by-section mapping was kept in
`UI-SPEC-CONFORMANCE.md`, retired with the console; its successor is the feature map in
`docs/ui-specs.md` section 9, checked by `tests/test_feature_map.py`.

### Tests added — `automation/tessallite_bot/tests/test_web.py` (26 tests, all passing)

| # | Test | Proves |
|---|---|---|
| W1 | `test_tick_reports_the_number_of_changed_jobs` | `POST /api/coordinator/tick` returns a number, not `null` (the status bar previously read "Dispatched/Updated: null") |
| W2 | `test_system_exposes_configuration_built_workflow_templates` | The four workflow snippets are generated by the server from the configured estate — no host name is hard-coded in the client |
| W3 | `test_plan_list_omits_job_result_payloads` | The dashboard list stays light; the detail view carries the full result |
| W4 | `test_backup_restore_rejects_paths_outside_the_backups_directory` | A client cannot make the server copy an arbitrary file over the configuration |
| W5 | `test_saved_config_becomes_the_runtime_configuration` | After a save, the new token is enforced by the middleware |
| W6 | `test_rejected_config_save_leaves_the_original_file_intact` | A rejected save does not corrupt the configuration file |
| W7 | `test_preview_uses_an_isolated_directory_per_request` | Concurrent previews cannot collide |
| W8 | `test_machine_probe_uses_the_configured_python` | The probe uses the machine's configured interpreter and agent binaries |
| W9 | `test_background_scheduler_is_reported_and_configurable` | The scheduler setting is visible to the console |
| W10 | `test_console_markup_carries_the_accessibility_contract` | ARIA roles, states and labels are present in the markup |
| W11 | `test_console_stylesheet_uses_local_brand_fonts` | No external font request; brand fonts load locally; the DAG reserves 700px |

The pre-existing 15 web tests (static assets, system status, plan lifecycle, amend, tick,
config retrieval/update, machine diagnostics, preview, backups, fleet probe, and the four
authentication cases) continue to pass.

### Live console check

With `tessallite-bot web --port 8125` running against the sample configuration: `/api/system`
returned the configured estate and the generated snippets, `/api/plans` returned the plan
list, `/` served the single-page application, the static assets were served, and
`node --check` passed on the client script.

### Defects found by this pass and fixed

| ID | Symptom | Fix |
|---|---|---|
| **D5** | The console's "Dispatch to Coordinator" created a plan that never ran — the coordinator only advanced when someone pressed "Tick Scheduler" | A background scheduler inside the web service (`[web] background_tick`), with the manual button kept |
| **D6** | With two schedulers possible (console + `tessallite-bot watch`), a job could be dispatched twice | The coordinator takes an exclusive lock (`state_root/coordinator.lock`) for the duration of a tick |
| **D7** | `POST /api/config/backups/restore` accepted any path from the client and wrote it over the configuration | The path is confined to the backups directory; a pre-restore copy is kept |
| **D8** | After saving a configuration, the running service kept the old one (the auth middleware still enforced the previous token) | `app.state.config` is replaced together with the coordinator's configuration |
| **D9** | A configuration save that failed to reload left the broken file in place | The write is rolled back to the previous content |
| **D10** | The status bar always read "COORDINATOR: ONLINE" | The dot and label follow the actual API health |
| **D11** | The command-palette search input did nothing; there was no keyboard selection | Filtering plus ↑/↓/Enter navigation |
| **D12** | The console fetched its brand fonts from Google's CDN on every page load | Local `@font-face` rules — the console now works on an isolated LAN |
| **D13** | The Execution & Telemetry tab did not reload when it was activated | It now refreshes the plan list and loads the selected plan |
| **D14** | The machine probe used a hard-coded `python3` | It uses the machine's configured interpreter |
| **D15** | The ANSI decoder could emit a stray closing tag | Open-span state is tracked |

### Still unverified on the console

* The SSE log stream against a **remote** worker (the stream was exercised against a
  local machine).
* The console driving a **writing** job end to end (commit/push) — only read-only plans
  have been dispatched from the UI.

---

## 11. Browser-driven verification (25 October 2026)

The console was driven in **real headless Chrome over the DevTools protocol**
(`--remote-debugging-port` + WebSocket), not just through the API: every tab was
activated, its data awaited, and the rendered DOM and computed styles read back.

### What was observed

| View | Result |
|---|---|
| Dashboard & Plans | 9 plan rows, 9 state badges, metrics `9 / 2 / 4 / codex`, status bar showing the DB path, host and a live UTC clock |
| Compose & Simulate | The four server-built workflow snippets, the default preview message, split view resolving to `768px 768px` |
| Execution & Telemetry | DAG with 1 node (`J1: codex`, `@sample [read]`, `Status: DONE`, green stroke `#10b981`), the metadata row, the collapsible original workplan, and **1482 lines** of the real agent log in the terminal |
| Configuration Authority | The real parsed configuration (repository, remote, dispatch limits, planner, validation policies) and the 10 680-character TOML editor |
| Machine Infrastructure | 4 hosts with their enabled/disabled badges and one probe button each |
| Command palette | Opens on `Ctrl+K`, all 7 commands listed, typing `machine` filters to 2, the first match becomes active, `Escape` closes |
| Accessibility | 5 tab roles, 1 `aria-selected="true"`, 5 tabpanels, `aria-live="polite"` on the alert, `role="log"` on the terminal, labelled token field, **0 external font requests** |
| Computed styles | Brand fonts applied (`JetBrains Mono` for metrics/badges, `Inter` for the body), metric value `22px/700`, badge `10px` uppercase, active tab underline `rgb(29, 78, 216)`, body background `rgb(8, 12, 20)` — every value matches the specification's token table |

### Defects the browser run found (and the fixes)

| ID | Symptom | Fix |
|---|---|---|
| **D16** | Clicking a tab switched the pane but **loaded nothing** — the Configuration, Machines and Execution views stayed empty. The click handler referenced a helper that was never defined, so the handler threw before the load calls. | The helper was defined; every tab now loads its data on activation. (Introduced and caught within the same session — the committed version was never affected.) |
| **D17** | A plan whose only job was `DONE` still reported the plan state as `RUNNING`, so the dashboard's "Active Dispatches" metric counted finished plans as active. | The coordinator now derives the plan state from its jobs (`DONE` / `FAILED` / `BLOCKED` / `STOPPED`), and the metric dropped from 8 to 2 on the test data. |
| **D18** | The scheduler could stall: the follow-up planning pass ran synchronously inside `tick()`, and a failing planner call would abort the whole cycle. | The plan state is synced *before* the follow-up pass, a failing follow-up is caught and recorded in `followup-error.txt`, and a follow-up is only planned when the plan really had a dependency (`planner.follow_up_requires_dependency`). |
| **D19** | The coordinator's SQLite connection was shared between the request handlers and the background scheduler thread. | The connection is opened with `check_same_thread=False` and every state-changing operation is serialised by a re-entrant lock. |

### Added while testing

* **Deep links**: `#tab-<id>` selects a tab and `?plan=<id>` selects a plan, so an
  operator can share a link to a specific view (and the console keeps the tab in the
  address bar across reloads).
* **Tessallite brand identity applied** (§3.1): the generic blue accent was replaced by
  Corporate Green `#006C35` for primary actions and active states, with Premium Gold
  `#D4AF37` for premium accents (planner authority, planner badge) and a brand hairline
  under the header. Verified in the browser: kicker `rgb(212,175,55)`, wordmark rule
  `rgb(53,192,122)`, primary button `rgb(0,108,53)`, active tab underline
  `rgb(53,192,122)`.
* **Agent ("bot") panels** (§1.2): the Agents domain had no surface in the console. The
  Machine Infrastructure tab now carries an **Agent Fleet** card — placed **above** the
  fleet table — with one panel per configured agent: binary, prompt delivery, timeout,
  output artefact, sandbox per mode, the machines it runs on, a gold `PLANNER` badge, and
  a per-machine **Verify** action. The dashboard carries a compact **Agent Fleet** strip
  (5 chips, planner marked) so the domain is always in view. Backed by a new
  `GET /api/agents` endpoint. Verified in the browser: 5 panels (claude, codex, gpt,
  opencode, pi), the planner marked, 4 verify buttons, panels above the table.
* **Brand light theme**: superseded — the **Tessallite brand package** is now the
  console's default design system (see below); the specification's dark console remains
  available as the “Spec Dark” theme.
* **Tessallite brand package applied** — the console is now styled from the brand
  identity package itself (`tessallite/graphics/tessallite-brand-identity`): its colour
  tokens, the 10px/14px radii, Inter + JetBrains Mono, tabular-numeral metrics, the real
  logo and favicon, and the accessible `#8A94A6` input borders. Verified in the browser:
  body `rgb(255,255,255)`, text `rgb(51,51,51)`, card `r14px p20px`, primary button
  `rgb(0,108,53)` on white, gold badge `rgb(212,175,55)`, input border
  `rgb(138,148,166)`, metric `32px/700` with tabular numerals, logo rendered 128×34.
* **Per-theme design audit**: the browser-driven audit now runs against both themes —
  **0 gaps** for the brand scheme and **0 gaps** for the specification's dark console.

### The specification gaps, closed

The review in `SPEC-REVIEW.md` found five gaps against the orchestrator specification.
All five are implemented and tested:

| Gap | What changed | Test |
|---|---|---|
| G1 | the worker snapshots the branches and remote refs before the agent runs and enforces the mode policy afterwards — a read-only job that commits, an unauthorised branch creation and a protected-branch write are all `BLOCKED` | 4 new tests |
| G2 | the agent binary is verified on the target host before launch | `test_missing_agent_binary_blocks_the_job` |
| G3 | agents already running on the host are detected (exact executable match, so plugin daemons and browser hosts are not counted) and reported | live run: 3 real `claude` processes reported, none in the checkout |
| G4 | review artefacts land in `plans/<id>/reviews/<job>/` and the reviewed base/head pair is recorded | — |
| G5 | the example configuration no longer allows the repository the specification forbids substituting | `test_example_configuration_does_not_allow_the_substituted_repository` |

The console gained a **Policy & Pre-flight** card (agent availability, foreign agents,
created/moved/deleted branches, protected changes, pushed refs, review target, violations)
and a **Worker Safeguards** panel in the Configuration tab. The machine probe now lists the
agents running on the host.

### Test count

| Suite | Tests | Result |
|---|---|---|
| `tessallite_bot.tests.test_orchestrator` | 25 | PASS |
| `tessallite_bot.tests.test_web` | 32 | PASS |
| **Total** | **65** | **PASS** |

---

## 12. Chat interface, saved plans, branch rules and fleet (25 October 2026)

### Automated suite

```bash
cd automation
python3 -m unittest discover -s tessallite_bot/tests
```

| Suite | Tests | Covers |
|---|---|---|
| `test_orchestrator` | 30 | the original failure paths (unchanged intent; the code-name guard now also scans `web/`, `data/` and the pages) |
| `test_web` | 35 | API, authentication, and the console markup tests rewritten for the chat and configuration pages with the same intent |
| `test_branches` | 14 | protected branches refused before the agent runs, after it runs (moved, deleted, other protected branches), patterns, fail-closed `main`, repository permission plus mode; dynamic names; worker-created branch in a worktree; planner and dispatch refusal |
| `test_fleet` | 12 | `any` placement, capabilities, job limits, one job per checkout, IP addresses refused, legacy and named repositories, one writer per branch across machines and plans, plan ids across processes, SSH dispatch through an `ssh` shim (delivery, detached start, collection, stale result) |
| `test_saved_plans` | 10 | templates and guidance from data, plain-word validation (missing, ambiguous, invalid), schedule timing, no overlapping runs, convergence on the stop word with notifications, run limit, approval points |
| `test_chat` | 8 | questions never create a plan or a job and never call the planner; machine status; plan card shows machines; preview then dispatch with one planner call; typed stop and approve need the button |
| `test_settings_api` | 11 | one-table saves keep comments and unknown keys, rejected saves change nothing, saved-plan validation on save, schedules, multi-line text, dependent deletes refused, token never returned, `token_env` |
| `test_feature_map` | 6 | every former console feature is mapped; each chat example reaches its intent; each page, table and page element exists; the spec lists every feature; the former REST API is kept |
| **Total** | **126** | **PASS** |

The SSH dispatch test was repeated eight times after the result-collection race was fixed
(ISSUE-013); all passed.

### Browser check

The chat and configuration pages were driven in headless Chrome (Playwright with the
installed Chrome) against a scratch server: welcome state, status, an instruction previewed
and dispatched, plan card, machine and machines cards, logs card, the authoring helper, dark
mode, the Machines, Plans and Advanced pages, and a 390 px wide phone layout. No console
errors.

### Live runs

All runs used a copy of the real configuration with its own state folder and plan prefix
`L`, so the web server already running on this host (old code, same default state folder)
could not touch them. The configured planner (Codex) was out of provider credit until
30 October 2026, so the copy used `claude` as the planner (ISSUE-015). Claude in `code` mode
was given `--permission-mode acceptEdits` with git allowed, in the copy only.

| # | Path | Plan | Outcome |
|---|---|---|---|
| 1 | SSH dispatch to a second machine | `L-20261025-002`: "On cleo use claude in read mode to list the five largest tracked files…" | DONE on `cleo` over SSH (BatchMode, host name). The worker ran in a throwaway worktree of a throwaway clone of the sample project (`~/tessallite-bot-sandbox` on cleo). Start and end commit `32d9692`; no policy violation; the report listed the five files with sizes. |
| 2 | Code-writing job | `L-20261025-004`: "On sample … on a new branch: create the file sandbox/bot-write-check.txt … commit only that file … Do not push." | DONE. The coordinator named the dynamic branch `bot/L-20261025-004-on-a-new-branch-create-the-file-sandbox`; the worker created it in a dedicated worktree from `lite-version`; the agent committed `2909342` "Add bot write check" (one file, one line). Protected `lite-version` stayed at `32d9692`; nothing pushed; the main checkout untouched; policy: created = the dynamic branch only, violations none. |
| 3 | Review through the GPT review bridge | `L-20261025-007`: "On sample ask gpt in read mode to review this change … commit 2909342 …" | **Not completed by the bridge.** The planner chose the `gpt` agent on `sample` in read mode; the worker launched `GPT --out …/agent-message.txt "<the exact review text>"`, which opened a ChatGPT conversation ("Review commit findings") and ChatGPT answered (read from the bridge's browser page: no findings, CRITICAL/HIGH/MEDIUM/LOW none). The `GPT` script never detected the answer as complete and never returned, so no output file was written. After about 10 minutes the job was stopped through the bot (`tessallite-bot stop L-20261025-007`, state STOPPED) and the bridge processes it had started were ended. The bot's side worked: dispatch, the exact review wording (`prompt_content = "task"`), and an absent output is never taken as an approval. The defect was in the external `GPT` tool (ISSUE-017) and is fixed there: GPT-6 at "Extra High, 4 of 4", answer returned. The review was not re-run through the bot, to avoid further test prompts. |
| 4 | Issue Hub read | `L-20261025-006`: "On sample use claude in read mode to run exactly this read-only command … issue … find calendar …" | DONE. The worker ran the Issue Hub CLI `find` with credentials from the protected file `~/.config/tessallite-issue-hub/config.json`; 647 matches, first five reported with ids, states and titles. Nothing created or changed; no credential in the captured log. |

The first attempts of runs 2 and 4 ran in parallel and exposed two defects, both fixed at the
root before the reruns above: the same plan id taken by two processes (ISSUE-012; the first
attempt's agent received the other plan's text and correctly refused to write) and two jobs
running in one checkout blaming each other's branch changes (ISSUE-016). Run 1's first
attempt failed at planning because of the Codex credit limit.

Throwaway material left in place as evidence: branches `bot/L-20261025-003-…` (empty) and
`bot/L-20261025-004-…` (commit `2909342`) in the sample project with their worktrees under
`~/.local/share/tessallite-bot/worktrees`, and `~/tessallite-bot-sandbox` on cleo. None of it
is in the Tessallite workspace or on any Tessallite branch.

---

## 13. Fixes for the independent review (25 October 2026)

`tests/test_review_findings.py` (14 tests) covers TB-02 to TB-10: unreachable machine versus
dead worker, process-group stop (real processes), single-job stop, dependents of a failed
job, read-only file changes (untracked and tracked), worktree cleanup only after success,
machine aliases, requested review commits, and live agent output. The process-group test
found that dash rejects `kill -TERM -- -PID`; the coordinator now uses `kill -TERM -PID`.

```bash
cd automation
python3 -m unittest discover -s tessallite_bot/tests      # 140 tests, OK (three runs)
```

---

## 14. Operator experience (25 October 2026)

* `tests/test_operators_operations.py` (14) and `tests/test_setup.py` (7) plus markup tests;
  suite 164 passing.
* Live smoke on the real server, read-only: Operator Atlas on machine `sample` with `claude`;
  project `sample`; the live planner turned "Ask Atlas to list the top-level files ... read
  mode" into Atlas / sample / claude / read / inspect; plan `P-20261025-005` ran; the Live
  Operations summary showed the same job Working, then Completed; events `job_started`,
  `job_finished`; worker evidence: no file changes, no policy violations.

---

## 15. Main screen correction (owner brief `docs/enhancements/review1`, 25 October 2026)

* Suite: 165 tests passing (markup tests restated for the chat beside the network, the gear,
  Settings holding token, theme and wizard; feature map updated).
* Scratch data (one running, one waiting, one failed job): particles on the running Operator's
  two paths only; the same SVG element kept through two polls and a node selection; Preview
  motion shows the "Sample data · not live" badge and four sample particles, Back to live
  restores the real view; no console errors; 1440 px, 900 px (stacked) and 390 px layouts.
* Live server, real read-only job `P-20261025-006` (Atlas, sample, claude, inspect): idle
  canvas had 0 particles; while the job ran, 2 particles along Atlas's paths and the same SVG
  element through eight 4-second polls; on completion the picture was rebuilt with 0 particles
  and the status line read "Atlas finished J1".
