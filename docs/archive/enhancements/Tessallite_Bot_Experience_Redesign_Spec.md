# Tessallite Bot — Operator Experience Redesign

**UI information architecture, interaction design and implementation specification**  
**Target:** `M-O-Othman/tessallite-bot`, inspected at `da86c0b34a1f7164d30cac7baf9675a1cba5eea9` (25 October 2026)  
**Scope:** One lean implementation pass. Reuse the existing FastAPI, plain JavaScript/CSS, TOML configuration, SQLite coordinator, SSH workers and natural-language workplans.

## 1. Product concept

**Talk to your team. See the work move.**

The chat remains the primary command surface. A compact **Live Operations** panel beside it shows real activity across named **Operators**, their machines, coding harnesses, branches and outcomes. A global **Project** selector switches context. A **Setup Wizard** configures the system at first run or later on demand.

**Terminology**

| User-facing concept | Meaning | Existing technical owner |
|---|---|---|
| **Project** | A named workspace backed initially by one configured Git repository | `[repositories.<id>]`; legacy `[git]` maps to default project |
| **Operator** | A recognisable, named worker identity with avatar, machine and permitted harnesses | New optional `[operators.<id>]` profile referencing existing machine/agent configurations |
| **Machine** | A physical or virtual host where jobs actually run | `[machines.<id>]` |
| **Harness** | An installed coding/review CLI, e.g. Codex, Claude Code, Pi, OpenCode, GPT | `[agents.<id>]` |
| **Plan / Task** | Workplan and actual dispatched jobs | Existing `plans`, `jobs` and results |
| **Branch** | Git branch in a specific project repository | Existing `jobs.repository`, `jobs.branch`, worker Git evidence |

An Operator is a **display and assignment profile**, not a new agent runtime, security boundary or autonomous planner. Its identity remains stable if its preferred harness changes. The interface must always show the underlying real machine and harness.

## 2. Screen architecture

### 2.1 Primary desktop experience

```text
┌─────────────────────────────────────────────────────────────────────────────────────────────┐
│ TESSALLITE  bot    [ Project: Tessallite Workspace ▾ ]    [Operators] [Setup] [Theme] [● 2] │
├───────────────────────────────────────────────────┬─────────────────────────────────────────┤
│ CHAT / WORKPLANS                                  │ LIVE OPERATIONS                         │
│                                                   │  3 active   2 branches   1 attention   │
│  You: Ask Atlas on cleo to use Codex...           │                                         │
│                                                   │     [Plan]  ···→  [Atlas ✧]             │
│  Plan preview:                                    │                   cleo · Codex          │
│   Atlas / cleo / Codex — fix issue 1              │                      ···→ [branch]      │
│   Mira / linuxOX / Pi — inspect issue 2           │                                 ↓       │
│   [Edit]  [Dispatch]                              │                          [results]       │
│                                                   │                                         │
│  Latest job / test output / approval cards        │  ATLAS ✧  Working  • cleo / Codex       │
│                                                   │   issue-group-10...  ·  12m             │
│                                                   │  MIRA ◇  Reading  • linuxOX / Pi        │
│                                                   │   integration-work   ·   3m             │
│                                                   │                                         │
│                                                   │  Attention: GPT response unavailable    │
│  ┌─────────────────────────────────────────────┐  │  Latest: Atlas committed 6d9…          │
│  │ Ask a question or describe the work  Send  │  │  [Branches] [Timeline]                 │
│  └─────────────────────────────────────────────┘  │                                         │
└───────────────────────────────────────────────────┴─────────────────────────────────────────┘
```

Desktop: chat approximately 64% width, live panel 36% (minimum about 350px). Keep chat as the dominant surface. The panel can be collapsed. At medium widths it becomes a slide-over; on mobile it becomes an **Operations** tab. Never squeeze the composer or shrink operator names into unreadable mini-cards.

### 2.2 Global project selector

Add an always-visible searchable selector to the top bar, showing project **display name**, repo identity and a small status indicator. Entries:

- Named projects configured from the existing repository sections; current project is highlighted.
- **All projects**: cross-project read-only overview, not an implicit target for new writing jobs.
- **Add / manage projects**: opens the wizard or project editor.

Selecting a project filters the chat's plan/history cards, active operations, Operators eligible for the project, branches, counters, and activity feed. New chat entries and plan cards carry their project identity; **legacy browser-local chat entries without one stay visible as Unassigned/All**, never silently reclassified. It sets the **default repository** for new workplan previews. It does **not** rewrite an existing plan, switch branches or stop running jobs.

Preserve selected project in the URL (`?project=<id>`) with the last selection as a browser-local fallback. The selected project must be explicitly supplied to preview and dispatch APIs; it must **not** be a mutable server-global setting. If the text explicitly names a different project, surface the difference clearly in preview and require conscious dispatch rather than silently substituting repositories.

**One project maps to one repository in this release.** Avoid inventing another grouping or portfolio database. If a project contains multiple repositories in the future, design that when needed.

### 2.3 Operator Roster

Use named profiles such as **Atlas**, **Mira** or **Cleo**, with abstract glyph/monogram avatars (not robots). The *Operator* card is the primary visual unit. It displays:

- Identity: avatar, name and optional short description.
- Machine: real hostname, connection state.
- Harnesses: installed/allowed options; actual active harness prominently shown.
- Work: current project, branch, task and plan/job ID.
- Status: `Idle`, `Queued`, `Working`, `Waiting`, `Blocked`, `Completed` or `Unknown`; use the actual coordinator state where possible.
- Evidence: last real event time, commit SHA if recorded, link to log/artifact.

Clicking an Operator opens a detail drawer (current job, branch, events, latest output, stop/approve where already supported). Operators on the same machine **do not imply parallel capacity**; existing machine and checkout limits still govern scheduling.

In **Operators → Edit**, give the user **one form** for name, avatar, machine, permitted harnesses and preferred harness. Show validated machine availability. Under the hood, reference the existing `machines`/`agents` definitions; do not duplicate CLI command definitions inside Operator profiles. Support the user's sentence “Ask Atlas to use Pi on machine 2” by resolving the Operator name and validating the requested machine/harness against its configuration. Existing instructions such as “Codex on machine 1” must continue working.

### 2.4 Live Operations panel

Stack these regions in order of usefulness:

1. **Fleet summary:** Running, Waiting, Blocked, Active branches. One-click filtering.
2. **Animated topology:** one small graph of only the current project’s **active** workflow.
3. **Operator cards:** actual machine/harness and work state; scrollable if needed.
4. **Attention:** failures, blocked jobs, approvals, unreachable machines.
5. **Branch / Activity switcher:** branch cards or chronological event timeline.

The panel must be useful **without animation**. Every node and counter opens the corresponding details; it is not merely decorative.

### 2.5 Branch and task drill-downs

**Branch card:** project/repository; branch; operators; active tasks; completed implementation jobs; review artifacts; test jobs and known outcomes; latest recorded SHA; last activity. Do not label a branch “approved” from a review count alone.

**Task card:** owner, machine, harness, job state, elapsed time, attempt count, most recent SHA, review rounds, fix-job completions, test evidence and errors, as available. Link directly to the original workplan instruction, logs and finding file.

## 3. Animated topology / motion language

Make the animation **event-driven**, not a fake “agent is thinking” simulation.

**Visual grammar:**

- Nodes: **Plan → Operator (machine · harness) → Project / branch → observed result**. Avoid separate machine and harness nodes unless expanded; the default graph should fit into a narrow side panel.
- Active connections: 1–2 soft luminous dots moving along the path. Use a gently raised Operator card and subtle green/mint edge light.
- Idle paths: static and low contrast. Waiting: static amber label. Blocked: one amber outline and icon, **no rapid pulsing**. Completed: a short settling transition, then stop.
- A `test` or `review` result node appears **only when that type of job/evidence actually exists**. Do not infer “running tests” from an ordinary `RUNNING` coding-agent job.
- 4–7 visible nodes maximum; collapse overflow into `+N active`. Click to see details.
- SVG for lines, ordinary HTML for interactive nodes, CSS animations; no D3, Canvas/WebGL or graph-layout framework.
- 2–3 second gentle travel; pause animation when the document is hidden; honour `prefers-reduced-motion`; no continuous screen-shake, rainbow colours or audio.

**Tessallite design identity (reuse existing tokens):** primary green `#006C35`, mint `#F2F7F4`, gold `#D4AF37` only for subtle premium accents, charcoal `#333333`, existing light/dark surfaces, Inter and JetBrains Mono. Distinguish actual status with icon and text as well as colour. No robot-face or smart-toy avatar imagery.

## 4. Counters — strict meanings

Counters must come from observed coordinator/worker records, not invented model claims.

| Counter | Meaning / evidence |
|---|---|
| **Active tasks** | Jobs presently `RUNNING` in coordinator state; if host is unreachable show `Unknown`, not falsely `Idle`. |
| **Fixes** | Completed jobs explicitly classified as issue-fix/implementation **and** with recorded changed commit SHA, labelled **completed fix jobs**, not number of bugs proven fixed. |
| **Reviews** | Completed review jobs with a retained, nonempty findings artifact; `review completed` is **not** `review approved`. |
| **Review rounds** | Distinct completed review jobs for the same project, task or branch. |
| **Tests** | Explicit test jobs with recorded result; individual tests passed may be shown only when reliable structured results exist. |
| **Branches active** | Distinct project/branch keys with queued or running work. |
| **Findings by severity** | Show only when the reviewer produces a reliably structured severity summary. Otherwise show a link to Markdown, not a guessed number. |

Persist a **job purpose** (`inspect`, `implement`, `fix`, `test`, `review`, `deploy`, `merge`, `other`) separately from its existing permission `mode` (`read`, `code`, `main-write`). The planner supplies purpose based on the user's instruction; the worker still performs only the authorised action. Purpose is a label, **not proof of a completed outcome**.

Add a minimal append-only activity-event record for `job_started`, `job_finished`, `job_blocked`, `job_failed`, `approval_required`, `review_artifact_saved` and `git_sha_observed`. Use existing SQLite and result files. No message broker. Do not claim an inner execution stage without either a dedicated job or an explicit instrumented worker signal; a generic `Working` label is acceptable.

## 5. First-run and on-demand Setup Wizard

### Entry points

- **First run:** if the main configuration is absent or not yet valid, load a **bootstrap-only** setup view rather than crashing before the web app can start.
- **On demand:** `Setup` in the header and `Settings → Run setup wizard`, prefilled from the existing configuration.
- **Add project / Operator:** direct entry into the corresponding wizard step with existing values preserved.

### Five compact steps

| Step | What user sees | What system does |
|---|---|---|
| **1. Project** | Friendly name, Git URL, default/base branch, protected branches; Add another project | Creates/updates `[repositories.<id>]`; shows exact remote and ensures source-of-truth identity is clear |
| **2. Machines** | Add `cleo`, `linuxOX`, etc.; SSH hostname/user, checkout path; **Test connection** | Checks reachability, Git checkout/remote and Python; never alters branches as part of testing |
| **3. Operators & harnesses** | Avatar, name, machine, installed CLI checkboxes, preferred harness, provider/model if supported by that CLI | Reuses `[agents.*]` and `[machines.*]`; adds only lightweight `[operators.*]` profiles; detects availability without exposing credentials |
| **4. Working tools & safety** | Existing local deployment/CI commands, optional `GPT` command, worktree location, Git write boundaries, scheduler and web access | Prefills existing Tessallite commands when applicable; defaults to no push/merge/review; validates setup, does not run workloads |
| **5. Review & Save** | Human-readable summary: “2 projects · 2 machines · 3 Operators · 4 harnesses” and meaningful warnings; **Save** | Validates full TOML, writes atomically with backup, loads configuration, opens selected project’s chat |

The wizard is **non-destructive**, skippable for optional details and resumable as a draft. On demand, running jobs keep their already-dispatched payloads; changes affect future jobs. If the user tries to remove a machine/project used by active jobs, show that dependency rather than silently breaking tracking.

**Bootstrap security:** before the first configuration exists, bind the setup view to loopback only, do not start workers or the scheduler, and create the web API bearer token in the existing protected `.env` file outside the repository before offering network access. Do not put secrets in TOML, the URL, localStorage in cleartext beyond the existing browser session token mechanism, agent logs, or the project repository. Do not permit a LAN-accessible unauthenticated first-run wizard.

**Connection tests** remain light: SSH reachability, Git origin identity, agent binary presence and local deployment-command presence. Do **not** deploy Tessallite, run expensive CI suites, or trigger GPT as part of the setup wizard.

### Key workflows

**First run:** launch bot → welcome/setup → configure project → machines → Operators → tools → review/save → enter chat. If configuration already exists, go straight to chat.

**On-demand reconfiguration:** click `Setup` → edit only relevant step → save → preserve current plans and operator activity.

**Project switching:** select project → chat history/results and live panel re-filter → new workplan uses project as default repository → preview explicitly shows resolved project, operator, machine, harness and branch.

**Work assignment:** type “Atlas, use Codex on cleo to investigate Bug-123; ask Mira on linuxOX with Pi to check the other issues. Don’t review or merge.” → preview of two parallel jobs → dispatch → edges animate on real start → cards update on actual results. No review or merge stage appears unless requested.

## 6. Backend and UI implementation (one pass)

**Reuse instead of rebuilding:**

- Current `automation/tessallite_bot/web/static/index.html` and `chat.js` for the conversation.
- Existing CSS/theme tokens and plain JavaScript; **no React/Vue migration**.
- Current FastAPI app and settings/config-store save/rollback logic.
- Existing `[repositories]`, `[machines]`, `[agents]`, `[aliases]`, SQLite plans/jobs and worker evidence.
- Existing planner/worker/SSH architecture; **no new agent framework or GitHub Actions**.

**Small additions:**

| Change | Implementation approach |
|---|---|
| Operator profiles | Add optional `[operators.<id>]` with `display_name`, `avatar`, `machine`, `allowed_harnesses`, `preferred_harness`; validate harnesses are available on named machine; if absent derive fallback label from job's existing machine/harness. |
| Project names | Add optional `display_name` to existing repository configuration; stable ID remains the repository key. |
| Project-scoped APIs | Extend existing list/preview/chat endpoints with optional explicit `project` query/body field; filter plans/jobs by repository; preserve old callers and legacy default. |
| Operator resolution | Add optional `operator` to planned job; resolve to machine and preferred harness **before** existing planner validation; explicit mismatch blocks with a clear reason. Existing machine+agent jobs remain valid. Fix alias validation of “machine 1 / machine 2” at the same point. |
| Activity feed and counts | One SQLite events table plus lightweight aggregation from existing job/result records. Keep events append-only and bounded in API responses. |
| Operations API | `GET /api/operations?project=...` returns summary, operators, active jobs, branch summaries and recent events in one response. |
| Setup wizard | One `/setup` page/JS module and minimal bootstrap mode for missing config; reuse existing settings/config writer after validation. First-run server must launch without a configured coordinator. |
| Frontend modules | Add `project-selector.js`, `operations-panel.js`, `operator-editor.js`, `setup-wizard.js` and minimal accompanying CSS; preserve existing chat and settings routes. |

**API response concept** (example shape, not an existing endpoint):

```json
{
  "project": "tessallite",
  "counts": {"running": 2, "blocked": 1, "approvals": 0, "active_branches": 2},
  "operators": [
    {
      "id": "atlas", "name": "Atlas", "avatar": "compass",
      "machine": "cleo", "harnesses": ["codex", "claude"],
      "active_harness": "codex", "status": "RUNNING",
      "task_id": "P-20261025-004:J1", "branch": "issue-group-10-FIELDLIST",
      "latest_sha": "<real_sha_or_null>"
    }
  ],
  "branches": [], "events": [], "last_updated_utc": "<timestamp>"
}
```

One read-only operations endpoint is sufficient. **Poll every 3–5 seconds** while visible, slower when hidden. Reuse HTTP and browser rendering; skip WebSockets, Redis, Celery, D3 and separate telemetry infrastructure.

### Important implementation safeguards

- Do not infer operation success or job stage merely because an animation ran. Distinguish `FAILED`, `BLOCKED` and `UNKNOWN` (unreachable host).
- UI must not automatically start reviews, merges, pushes or deployments. Only runtime workplans and existing permissions authorise execution.
- A branch is keyed by **(repository, branch)**, never branch name alone.
- A reviewer Markdown file is not a structured approval unless the workflow explicitly produces/validates that verdict.
- Wizard updates may not rewrite or erase existing plans, logs, saved plans, secrets or machine checkouts.
- Operator renaming/avatar changes must not change job history IDs. Running jobs retain their dispatched machine and harness.
- Browser-selected project is per-user view state, not a global coordinator setting.

## 7. Practical build sequence

Implement in one development pass, reusing existing code and components:

1. Add backward-compatible project display fields, Operator profiles, and machine-alias resolution.
2. Add project-scoped aggregation and the small operations-events feed using existing SQLite/job evidence.
3. Add project selector, Operator cards/editor and the Live Operations panel alongside the existing chat.
4. Add the lightweight SVG motion graph, keyboard/reduced-motion/responsive behaviour, and task/branch drill-downs.
5. Add bootstrap/setup mode for missing configuration; reuse existing validated atomic TOML writes for on-demand wizard changes.
6. Run targeted existing UI/API/config tests and **one real non-destructive** smoke of selecting a project, configuring an Operator, dispatching a read-only workplan and seeing the same real task in the panel. No ceremonial sign-off checklist or repeated full suite unless relevant changes require it.

Do not build a new backend architecture or change review/merge semantics to support this UI. Address existing job-state correctness bugs separately or as small related fixes, because a polished live display must not disguise incorrect worker state.

## 8. Explicitly out of scope

- A social/chat persona with separate LLM memory, character dialogue or autonomous goals.
- New agent execution engines, agent-to-agent messaging or nested subagents.
- GitHub Actions, third-party CI orchestration, queues, brokers or event streaming platforms.
- Automated review acceptance, convergence scoring, or merge policy.
- Full dependency/issue-management system, BI dashboards or analytics warehouse.
- Unrestricted avatar uploads, a 3D visualisation engine, or a dense animated dependency graph.

**Definition of the experience:** an owner can select a project, recognise the named people-like Operators running the work, give instructions in chat, and see exactly what those Agents are doing on real machines and branches — with a little animated delight and no loss of operational truth.

---

### Repository baseline inspected

- `automation/tessallite_bot/web/static/index.html` — existing chat-first layout.
- `automation/tessallite_bot/web/static/chat.js` and `app.css` — existing chat cards, statuses and Tessallite design tokens.
- `automation/tessallite_bot/config.py` and `config_sections.py` — machine, harness, repository configuration and legacy compatibility.
- `automation/tessallite_bot/coordinator.py`, `planner.py`, `fleet.py`, `worker.py` — plan/job evidence, dispatch and state.
- `automation/tessallite_bot/web/routes_plans.py`, `routes_settings.py`, `routes_system.py` — existing API and configuration-edit paths.
- `docs/ui-specs.md` — existing brand/layout conventions.
