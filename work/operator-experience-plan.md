# Operator experience redesign — plan

Status: DONE. Authority: `docs/enhancements/bries.md`,
`docs/enhancements/Tessallite_Bot_Experience_Redesign_Spec.md` (the specification),
`docs/enhancements/high-level.md` (concept). Owner: "look at docs/enhancements" after asking
for UI changes; commit and push at will.

## Scope (from the specification)

One pass, existing stack only: FastAPI, plain JS/CSS, TOML, SQLite, SSH workers. No React,
D3, WebSockets, broker or new engine. No new review/fix/merge workflow.

## Roster

| Lane | Status | Acceptance | Verification |
|---|---|---|---|
| E1 Config | DONE | `[operators.<id>]` (display_name, avatar, machine, allowed_harnesses, preferred_harness, description) validated against machines/agents; optional `display_name` on repositories | `test_operators` |
| E2 Planner and jobs | DONE | planned job may name an `operator` (resolved to machine and preferred harness before validation, mismatch blocks); operator names and aliases count as machine mentions; job `purpose` (inspect, implement, fix, test, review, deploy, merge, other) stored separately from `mode`; jobs keep their `operator` | `test_operators` |
| E3 Events | DONE | append-only `events` table: job_started, job_finished, job_blocked, job_failed, approval_required, review_artifact_saved, git_sha_observed, machine_unreachable, machine_reachable | `test_operations_api` |
| E4 Operations API | DONE | `GET /api/operations?project=` one response: counts, operators (configured or derived), active jobs, branches keyed by (repository, branch), attention, recent events; counters only from records (fix = completed fix/implement job with a changed commit; review = completed review job with a nonempty artifact; test = completed test job) | `test_operations_api` |
| E5 Project scope | DONE | project passed explicitly on preview, dispatch, chat and lists (never server-global); default repository for planning; plans filtered by repository | `test_operations_api`, `test_chat` |
| E6 Frontend | DONE | top-bar project selector (`?project=`, browser fallback); Live Operations panel (summary with filters, SVG topology of active work only, operator cards with drawer, attention, branches/timeline), collapsible, slide-over at medium width, tab on phones; prompt chips under the composer; reduced motion; light/dark | `test_web` markup tests, browser check |
| E7 Operator editor | DONE | Operators configuration page: one form per operator | `test_settings_api` |
| E8 Setup wizard | DONE | `/setup` five steps, prefilled; bootstrap mode when the configuration is missing or invalid: loopback only, no coordinator or scheduler, token created in the protected `.env`; save validates and writes atomically, then the server restarts into normal mode | `test_setup` |
| E9 Docs, spec, close | DONE | ui-specs, user guide, feature map unchanged features still reachable, full suite, one real non-destructive smoke, commit and push | suite + smoke |

## Decisions

* Operator status derives from coordinator state: RUNNING to Working, QUEUED with approval to
  Waiting, QUEUED to Queued, BLOCKED or FAILED to Blocked, recent DONE to Completed, machine
  unreachable to Unknown, otherwise Idle.
* A job without an operator is shown under a derived operator named after its machine and
  harness; nothing is invented.
* Avatars are a fixed set of abstract glyphs drawn in SVG by the page (no uploads, no robots).
* The topology shows Plan, Operator, Branch and Result nodes for running and waiting work only,
  at most 7 nodes, the rest as "+N".

## Evidence

* Suite: 164 tests passing (`test_operators_operations`, `test_setup`, markup tests added).
* Browser check (headless Chrome): desktop, dark, Operator drawer, Operators page, wizard on
  demand and first run, medium width and phone; no console errors. Setup-only mode bound to
  127.0.0.1 although 0.0.0.0 was requested.
* Live smoke on the real server: Operator Atlas configured through the Operators API, project
  `sample` selected, "Ask Atlas to list the top-level files ... read mode" previewed by the live
  planner (pi, DeepSeek V4 Pro) as Atlas / sample / claude / read / inspect, dispatched as
  `P-20261025-005`; the operations summary showed Atlas Working on that job, then Completed,
  with `job_started` and `job_finished` recorded; no file changes, no policy violations.

## Correction lane (owner: docs/enhancements/review1, "UI Correction Brief")

| Lane | Status | Acceptance | Verification |
|---|---|---|---|
| R1 Main screen | DONE | Header: logo, project selector, one settings gear (token, theme and the wizard live in Settings). Chat 40% / Live Agent Network 60%, stacked under 950 px. Network at least 430 px: Workplan, every configured Operator (avatar, name, machine, harness), branch with counters; at most 4 rows, "+N"; glowing paths and particles only for RUNNING jobs; waiting gold breathing border, blocked steady amber; DOM kept across polls (rebuilt only when the topology changes); "Preview motion" with labelled sample data; three numbers above; one status line and one inline detail line; no drawers, filters, tabs or menus. Chat plan cards compact with one "Show details". Old panel code removed. | markup tests, browser check, live read-only job |
