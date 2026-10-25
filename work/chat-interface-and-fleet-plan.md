# Chat interface, saved plans, branch rules and fleet — plan

Status: DONE. One path not completed by an external tool: the GPT review bridge (ISSUE-017). Repository: `tessallite-bot` (branch `main`, no remote).

## Authority (owner decisions, verbatim intent)

1. **Interface.** Replace the console. Every existing feature stays reachable through two
   surfaces only: a chat page and configuration pages. Grok chatbot design language: one
   centred conversation column, one prominent input, minimal chrome, neutral palette, light
   and dark mode, status as compact cards inline in replies. Read-only questions are
   answered from the coordinator database without starting a job; instructions go to the
   existing planner; Stop and Approve are inline actions. Configuration pages (machines,
   agents, repositories/branches, plans, schedules, notifications) replace the config-editor
   tab; config stays file-backed; the pages read and write that file with validation. List
   every console feature and map it to its chat command or configuration page in the spec;
   nothing may be dropped.
2. **Saved recurring plans with an authoring helper.** The owner writes the loop in their own
   words and it runs on a schedule. Starter templates (review-fix-merge loop, nightly test
   sweep), field-by-field guidance, plain-word validation of what is missing or ambiguous
   (target repo, branch rule, machines, stop conditions, notification rules, approval points)
   before the plan can be saved. Reachable from chat ("help me write a plan") and from the
   plans configuration page. Spec rule becomes: workflows are the owner's saved text, not code.
3. **Branches are configurable** per plan or task: a fixed name or a dynamic name derived from
   the task with a configurable pattern. `main` and every branch the configuration marks
   protected are always preserved; no job writes to them unless the configuration explicitly
   allows it for that repository. Enforced in the worker and coordinator, fail closed.
4. **Multi-machine fleet.** Machines are configuration entries (name, SSH host by hostname,
   capabilities, concurrency); the coordinator schedules across them, keeps one writer per
   branch fleet-wide; the chat shows where each job runs. SSH dispatch to a second machine is
   implemented and tested.

Also: Tessallite as an example repository entry (config only); exercise SSH dispatch, one
code-writing job (throwaway path, sample repo), one review, one Issue Hub read; merge
`docs`/`Docs`; rewrite the top-level README; update the user guide; keep web binding and
token auth; no new dependencies; no hard-coded config/prompts/static data in source.

## Design decisions (implementation choices, not product decisions)

| Topic | Choice |
|---|---|
| Config file | Stays the single TOML file. New tables: `[repositories.*]`, `[plans.*]`, `[schedules.*]`, `[notifications.*]`, `[chat]`; machines gain `capabilities`, `max_jobs`, `checkouts`. |
| Writing the file | New `config_store.py`: replaces only the edited table block, keeps every other line and comment, validates with `load_config` on a temporary copy, backs up, writes atomically, reloads. No TOML-writer dependency. |
| Protected branches | `branches.py` (shipped to workers with `worker.py`). Protected = `main` always, plus repository `protected_branches` (glob patterns allowed) plus `[worker].protected_branches`. Writing a protected branch needs the mode to allow it and the repository's `allow_protected_writes` to name it. Checked at planning, before dispatch, before the agent runs and after it runs. A payload without the list is treated as `["main"]`. |
| Dynamic branches | `branch_rule = "dynamic"`; pattern from the plan or the repository's `branch_pattern`; placeholders `{plan_id}` `{job_id}` `{task}` `{repository}` `{date}`; sanitised to a valid ref; the worker creates it in a dedicated worktree from the repository `base_branch`. Needs a machine with `worktree_root`. |
| Fleet | `fleet.py`: a job may name a machine or `any`; at dispatch the coordinator picks an enabled machine that has the agent, a checkout of the repository and the required capabilities, below its `max_jobs`, least loaded first. One writer per (repository, branch) across every plan and machine; only RUNNING writers own a branch, so two queued writers cannot deadlock. |
| Approvals | Job column `approval`. A job waits (QUEUED, `approval = required`) when the plan's approval points match its mode or wording, or the planner flags it. Approve is an inline chat action. |
| Schedules | `[schedules.*]`: `plan`, `every` (`30m`, `6h`, `1d`) or `daily_at` (`HH:MM` UTC), `enabled`. Run inside the coordinator tick. No overlap with a still-running run of the same plan. Stop conditions: `max_runs`, `until`, `stop_on` states, `stop_when_output_contains`. |
| Notifications | `[notifications.*]` channels: `file`, `command`, `webhook` (URL from an env variable). Events: `started`, `finished`, `failed`, `blocked`, `approval`, `converged`. |
| Chat | `chat.py` + `data/chat_phrases.toml` (patterns are data). Read-only intents answer from the database; Stop/Resume/Approve typed as text return a confirm card; buttons act. Unrecognised text is an instruction: planner preview card with Dispatch (setting `[chat].confirm_before_dispatch`, default true); Dispatch reuses the preview, no second planner call. |
| Templates and guidance | `data/plan_templates.toml` (starter templates and field guidance), not source. The old Compose snippets move there. |
| Secrets | Web token may come from `[web].token_env`; env file `~/.config/tessallite-bot/.env` (outside the repository) is loaded without overriding the environment. The token is never returned by the API. |
| Frontend | Vanilla JS and CSS as before (no build, no library). `index.html` = chat, `settings.html` = configuration pages. |
| Visual identity | Owner correction during the build: Grok layout (one column, one input, minimal chrome) in the **Tessallite identity**: Corporate Green primary, gold accent sparingly, charcoal text, mint surfaces, accessible borders, UI-kit radii; dark mode is the same identity on a green-charcoal canvas. |
| Docs folder | One folder: `docs/` (lowercase). |

## Roster

| Lane | Status | Acceptance | Verification |
|---|---|---|---|
| L1 Config model | DONE | Repositories, machine fleet fields (hostname only, capabilities, max_jobs, checkouts), saved plans, schedules, notifications, chat section, env file and `token_env`; old configs still load | `test_config_sections` |
| L2 Branch rules | DONE | Fixed and dynamic branches; protected branches enforced in planner, coordinator, worker (pre and post), fail closed; worktree attaches the branch | `test_branches` |
| L3 Fleet scheduling | DONE | `any` machine, capabilities, per-machine concurrency, one writer per branch fleet-wide without deadlock, stale result removed before redispatch, SSH path tested with an ssh shim | `test_fleet` |
| L4 Saved plans, schedules, approvals, notifications | DONE | Templates and guidance from data; plain-word validation blocks save; schedules run in the tick; stop conditions; approval holds dispatch; notifications fire | `test_saved_plans` |
| L5 Configuration pages API | DONE | Read/write each page's tables with validation, comments kept, rejected save leaves file unchanged, backups, token redacted | `test_settings_api` |
| L6 Chat backend | DONE | Intents from data; read-only answers start no job and call no planner; confirm cards; preview then dispatch | `test_chat` |
| L7 Frontend | DONE | Chat page and configuration pages replace the console; light/dark; inline cards; logs card with search, job filter, live stream, copy, ANSI | `test_web` (rewritten markup tests) |
| L8 Spec and feature map | DONE | `docs/ui-specs.md` rewritten; feature-to-surface table; spec rule on workflows updated; `web/feature_map.toml`; every former console feature reachable | `test_feature_map` |
| L9 Live exercises | DONE | SSH dispatch to cleo, a code-writing job on a throwaway branch of the sample repo, a review, an Issue Hub read — or an exact reason | `docs/VERIFICATION_LOG.md` section 12 |
| L10 Housekeeping | DONE | `docs`+`Docs` merged, links fixed, top-level README rewritten, user guide updated, known issues logged, remote absence noted | link check |
| L11 Close | DONE | Full suite green, lane self-review, commits on `main` | `python3 -m unittest discover -s tessallite_bot/tests` |

## Old UI tests that change with the approved replacement

The console markup tests in `tests/test_web.py` assert elements of the console that decision 1
replaces. Each is rewritten so the same intent is checked on the new surfaces; none is dropped.

| Old test | Intent kept as |
|---|---|
| `test_console_markup_carries_the_accessibility_contract` | chat log `role="log"` + `aria-live`, labelled input, labelled token field, nav landmarks |
| `test_console_shows_the_policy_and_preflight_panel` | job card renders pre-flight and policy (`renderPolicy`, `foreign_agents`, `protected_changed`) |
| `test_console_offers_the_brand_and_spec_themes` | light and dark themes, choice remembered |
| `test_agent_panels_precede_the_fleet_table` | agents and machines both reachable (chat cards + pages) via the feature map |
| `test_console_carries_the_tessallite_brand_identity` | logo and favicon still served and used |
| `test_brand_tokens_match_the_brand_package` | brand tokens and UI-kit radii drive the surfaces (owner correction: Tessallite identity) |
| `test_system_exposes_configuration_built_workflow_templates` | templates come from the data file and the configured estate |
| `test_console_stylesheet_uses_local_brand_fonts` | no external font request, local `@font-face`, narrow-screen rule |

## Needs owner approval

* No new external dependency is introduced.

## Scope check

Nothing deferred. Items at risk are recorded in `docs/questions/questions_chat-interface.md`.

## Evidence and findings during the build

* Live runs (isolated copy of the configuration, plan prefix `L`): SSH dispatch to cleo
  (`L-20261025-002`, DONE), code-writing job on a dynamic branch (`L-20261025-004`, commit
  `2909342` on `bot/L-20261025-004-on-a-new-branch-create-the-file-sandbox`), Issue Hub read
  (`L-20261025-006`, DONE); GPT review (`L-20261025-007`): ChatGPT answered "no findings" but
  the external bridge never returned, job stopped (ISSUE-017). Details in `docs/VERIFICATION_LOG.md` section 12.
* Defects found and fixed at the root: ISSUE-003 to ISSUE-013 and ISSUE-016 in
  `docs/known_issues.md` (plan-id collision across processes, result-collection race,
  per-checkout concurrency, scheduler lock, queued-writer deadlock, stale results, attached
  worktrees, protected-branch rule, invalid example file, token in the API).
* Environment: the Codex planner is out of provider credit until 30 October 2026 (ISSUE-015);
  live runs used `claude` as the planner in the isolated copy.
* Owner correction during the build: Tessallite identity design language and colour theme.
* The web server on this host was restarted on the owner's request with the same command,
  configuration and binding, so the new chat and configuration pages are live on port 8123.
