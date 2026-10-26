# tessallite-bot — Interface Specification

**Version:** 3.1 (adds section 8a, the Operator experience)
**Product:** tessallite-bot (Tessallite Runtime Workplan Orchestrator)
**Supersedes:** version 2.0, the five-tab operations console. Every console feature is
mapped to its new place in section 9; none was dropped.

---

## 1. Principles

| Principle | Meaning |
|---|---|
| Two surfaces | A **chat page** for everything that happens, and **configuration pages** for everything that is set. Nothing else. |
| One column, one input | The chat is a single centred conversation column with one prominent input box and minimal chrome. |
| Evidence over claims | Every card shows recorded state: job states, real exit codes, commit ids, agent output. |
| Questions never start work | Read-only questions are answered from the coordinator's database and configuration. They never create a plan or a job. |
| Instructions go to the planner | Anything that is not a recognised question or command is an instruction for the existing planner. |
| Workflows are the owner's saved text | See section 6. |
| Configuration stays a file | The pages read and write the TOML configuration file, validated by the same loader the coordinator uses. |
| Plain and professional | Tessallite identity, calm and restrained: no gradients, no decorative icons, no emojis, plain wording. |

## 2. Layout

```
+--------------------------------------------------------------+
| tessallite-bot                    Chat  Settings  Token  Dark |
+--------------------------------------------------------------+
|                                                              |
|              [ centred conversation column ]                 |
|              user message (right, subtle bubble)             |
|              reply text                                      |
|              [ compact card ] [ compact card ]               |
|                                                              |
+--------------------------------------------------------------+
|        [ Ask a question or write an instruction   Send ]     |
|        Coordinator online · host · machines · UTC time       |
+--------------------------------------------------------------+
```

* Column width 780 px; 12 px side padding below 700 px.
* Before the first message the input sits in the middle of the page under the heading
  "What should happen?" and six suggestion chips. After the first message it docks to the
  bottom of the window.
* The top bar has only: product name with the Tessallite submark, Chat, Settings, Token
  (an access-token field, kept in the browser), and the Light/Dark switch.
* The status line under the input shows coordinator reachability, host, machine count and
  UTC time, refreshed every 30 seconds.

## 3. Colour, type, components

The pages use the **Tessallite identity** (brand package `tessallite_brand_identity`:
02_colour_palette, 03_typography, 04_brand_guidelines, 05_website_ui_kit).

| Token | Light | Dark | Use |
|---|---|---|---|
| Corporate Green `#006C35` | primary | primary | primary buttons (Send, Dispatch, Save), active navigation, focus ring, the status dot |
| Premium Gold `#D4AF37` | accent | accent | sparingly: the PLANNER badge, search highlights; never white text on gold |
| Charcoal `#333333` | text | — | headlines and body text (never pure black) |
| White `#FFFFFF` | canvas | — | page background, cards |
| Soft Mint `#F2F7F4` | surface | — | user messages, statistics, hover, alternate sections |
| `#CBD5E1` / `#8A94A6` | borders | — | card borders / accessible input and UI boundaries |
| Dark canvas | — | `#0C1511`, surface `#132019`, text `#EDF3EF` | the same identity on a deep green-charcoal canvas; green stays the primary, the focus ring lightens to `#3FAE73` for contrast |

* Theme: follows the system until the owner chooses Light or Dark; the choice is remembered
  (`tessallite_bot_theme`). The top bar shows the horizontal Tessallite logo (white version in
  dark mode) followed by "bot".
* Type: Inter (Arial fallback) for text, JetBrains Mono for logs, ids, paths and code; body
  16 px with line height 1.6; tabular numerals for counts. Fonts are used when installed; no
  external font or script request.
* Radii from the UI kit: buttons and inputs 10 px, cards and the composer 14 px, badges 6 px.
* State colours: queued and stopped grey, running blue, done Corporate Green, blocked and
  waiting amber, failed red; shown as outlined badges with the state word.
* Components: card (title, subtitle, actions on the right), compact table, badge, chip,
  button (default, primary green, danger), form field with guidance text under it. No
  gradients, illustrations or decorative icons.

## 4. Chat

### 4.1 Messages

| Input | Behaviour |
|---|---|
| Enter | send |
| Shift+Enter | new line |
| Up arrow in an empty input | recall the previous message |
| Ctrl+K | focus the input from anywhere |
| Escape | leave the input |

The conversation is kept for the browser session (last 40 entries) and cleared by `clear`.
A link `/?plan=<id>` opens that plan.

### 4.2 Recognition

Recognition is deterministic: regular expressions in `data/chat_phrases.toml`, tried in a
fixed order. There is no model call to classify a message. Intents:

| Intent | Example | Read-only | Reply |
|---|---|---|---|
| overview | `status` | yes | overview card and recent plans |
| machine_status | `what's running on cleo?` | yes | the machine with its running and queued jobs |
| machines | `machines` | yes | every machine, where it is reached, agents, capabilities, running jobs of its limit, repositories |
| agents | `agents` | yes | every agent, its command and the machines that have it |
| list_plans | `list failed plans` | yes | plans card with a filter box |
| show_plan | `show the plan`, `show plan P-…` | yes | plan card |
| show_job | `show job P-…:J1` | yes | job card with pre-flight and branch policy |
| logs | `logs P-… J1` | yes | logs card |
| groups | `which groups converged?` | yes | saved plans, the branches they wrote, runs, stop reason, converged |
| saved_plans | `saved plans` | yes | saved plans card |
| schedules | `schedules` | yes | schedules with next run |
| probe_all / probe_machine | `probe all machines`, `probe cleo` | yes (diagnostic command, no job) | probe card |
| help, snippets, settings | `help`, `examples`, `settings` | yes | examples, example instructions, links to the pages |
| author_plan | `help me write a plan` | yes | the plan-authoring helper inline |
| stop, resume, approve | `stop P-…`, `approve P-…:J2` | no | confirm card; only its button acts |
| run_saved, reset_saved | `run saved plan nightly now` | no | confirm card |
| amend | `amend P-…: also run the tests` | no | planner pass on the amendment, plan card |
| tick | `run the scheduler now` | no | one scheduler pass |
| preview | `preview: …` | no job | planner interpretation card |
| instruction | anything else | no | planner interpretation card with Dispatch, Edit, Discard (`[chat].confirm_before_dispatch = true`, the default); with `false`, the plan is created at once |

Every read-only reply is marked "Answered from the records; nothing was started."

### 4.3 Cards

| Card | Content | Inline actions |
|---|---|---|
| overview | plans, active plans, jobs running, waiting for approval, machines, agents, saved plans, schedules, planner, scheduler mode, database, configuration file | Run the scheduler now |
| plans | id, state, jobs, machines, created | open plan, Stop, Resume, filter |
| plan | state, revision, created, saved plan; jobs in dependency order, indented by level, each with agent, **machine**, mode, branch, repository, state, `after` list, error, report; plan text and amendments | Stop, Resume, Logs, Amend; per job: Approve, Stop job, Details, Logs. A running plan's card refreshes every 5 seconds. |
| job | ids, machine, commits, worktree, required capabilities, pre-flight (agent installed, agents already running), branch policy (protected, created, moved, deleted, protected changed, pushed, violations) | as plan job row |
| logs | captured output, ANSI colours, line count | search, job selector, Live (server-sent events), Follow, Copy |
| machines / machine | as in 4.2 | Probe, Probe all |
| agents | as in 4.2 | Verify binaries |
| groups / saved plans | name, complete or not, converged, runs of limit, branches, last run, stop reason | Run now, Let it run again, Edit |
| schedules | name, plan, timing, next run, stop reason | Edit |
| preview | planner jobs with problems; nothing recorded | Dispatch, Edit, Discard |
| confirm | the action in words | Confirm, Cancel |
| author | the helper (section 6.3) | Save plan |

## 5. Configuration pages

`/settings`, one page per subject, left navigation. Pages and fields are content in
`data/settings_pages.toml`.

| Page | Tables |
|---|---|
| Machines | `[machines.*]` (host name, SSH user and options, agents, capabilities, job limit, checkouts per repository, worktree folder), `[aliases]`; Probe and Probe all |
| Agents | `[agents.*]`, `[planner]`, `[gpt]`; Verify binaries |
| Repositories and branches | `[repositories.*]` (remote, allowed remotes, protected branches, protected branches that may be written, base branch, dynamic branch pattern), `[modes.*]`, legacy `[git]` |
| Plans | `[plans.*]` through the authoring helper; Run now, Let it run again |
| Schedules | `[schedules.*]` with next run and stop reason |
| Notifications | `[notifications.*]` |
| General | `[dispatch]`, `[validation]`, `[worker]`, `[chat]`, `[web]`, `[paths]` |
| Advanced | the whole file, Reload, Validate and save, backups and Restore |

Saving rules:

* A form changes one table. Keys in the file that the form does not know are kept. Comments
  outside the edited table are kept.
* The new text is validated by the configuration loader on a temporary copy; a rejected save
  changes nothing and shows the loader's message.
* The current file is backed up before every save; the file keeps its permissions.
* Secrets: the web token is write-only on the page and never returned by the API; webhook
  addresses and the token can live in environment variables (`url_env`, `token_env`) loaded
  from `~/.config/tessallite-bot/.env`.

## 6. Saved plans

### 6.1 Rule: workflows are the owner's saved text, not code

There is still no built-in review, fix or merge workflow in the code. A recurring loop is a
**saved plan**: text the owner wrote, stored in the configuration, run on a schedule. The
coordinator enforces only the plan's declared fields around that text: repository, branch
rule, machines, stop conditions, notifications and approval points. Changing the workflow
means editing the text.

### 6.2 Fields

| Field | Meaning |
|---|---|
| `text` | what should happen, in the owner's words |
| `repository` | the target repository |
| `branch_rule`, `branch`, `branch_pattern` | `fixed` (one named branch), `dynamic` (a new branch per task from the pattern), `none` (read only) |
| `machines` | machine names or `any` |
| `max_runs`, `until`, `stop_on`, `stop_when_output_contains` | stop conditions; at least one is required |
| `notify` | channels, or `none` |
| `approve_before` | mode names or words; a matching job waits for Approve. `none` if no step needs approval |

### 6.3 Authoring helper

Reachable from the chat (`help me write a plan`) and from the Plans page. It offers starter
templates (review, fix and merge loop; nightly test sweep; issue triage report), shows the
guidance for each field, and validates as the owner types. Problems are in plain words and
are one of: missing, ambiguous, invalid (these block Save) or warning. Examples: "Name the
target repository. Configured repositories: sample, tessallite."; "The branch rule is none
(the plan only reads), but the text asks to commit, push."; "Say when the plan stops: …".
A schedule can be set in the same form.

### 6.4 Schedules and series

`every = "30m" | "6h" | "1d"` or `daily_at = "HH:MM"` (UTC). A schedule never starts a run
while the previous run of the same plan is running. Each saved plan keeps a series record
(runs, last run, stop reason, converged). When a stop condition holds the series stops and
the channels hear `stopped` or `converged`. "Let it run again" clears the series.

## 7. Branch rules

* A job writes either a **fixed** branch (named in the plan) or a **dynamic** branch named
  from a pattern (`{plan_id}`, `{job_id}`, `{task}`, `{repository}`, `{date}`), sanitised to a
  valid Git name. A dynamic branch is created by the worker in a dedicated worktree from the
  repository's base branch.
* `main` is always protected. Repositories add protected names or patterns. A protected
  branch is written only when the job's mode allows it **and** the repository's
  `allow_protected_writes` names it.
* Enforcement is at every layer and fails closed: planner validation, saved-plan validation,
  the coordinator before dispatch, the worker before the agent runs (target branch) and after
  (any protected branch created, moved, deleted, or changed on the remote). A worker payload
  without a protected list still protects `main`.

## 8. Fleet

* Machines are configuration entries reached by host name (IP addresses are refused), with
  agents, capabilities, a job limit and a checkout per repository.
* A job names a machine or `any`. For `any` the coordinator chooses, at dispatch, an enabled
  machine with the agent, a checkout of the repository and the required capabilities, under
  its job limit, least loaded first. A saved plan can restrict the choice to its machines.
* One writer per (repository, branch) across all plans and machines: a running writing job
  owns its branch; another writer for that branch waits.
* The chat shows the machine of every job (plan card, machine card, machines card).

## 8a. Operator experience (Projects, Operators, Live Operations, Setup Wizard)

Authority: `docs/enhancements/Tessallite_Bot_Experience_Redesign_Spec.md`.

**Layout** (owner's correction brief, `docs/enhancements/review1`). Header: logo, project
selector, one settings gear; nothing else. Main screen: **chat about 40%**, **Live Agent
Network about 60%**; under 950 px the network stacks below the chat. No drawers, menus,
filters or tabs are needed to see what is happening. The access token, the theme and the Setup
Wizard live in Settings (the gear). Six ready-made questions sit under the input; `help` lists
the rest.

**Chat plan cards** show the title, a progress bar ("2 of 4 jobs finished") and one or two
job rows in plain words, with **Approve** on a job that waits. Reports, branch policy, logs
and amendments are behind one **Show details**.

**Project selector.** In the top bar: every configured repository by its display name, **All
projects** (a read-only overview) and **Add or manage projects** (the wizard). The selection
is this browser's view only: it is kept in the address (`?project=`) and in the browser, sent
with every chat, preview and dispatch request, and never stored on the server. It filters the
conversation, the plan lists and answers, and the panel, and it is the default repository for
new plans. A preview whose job works on another project says so, and the button reads
**Dispatch anyway**.

**Operators.** `[operators.<id>]`: name, avatar (one of eight abstract glyphs: compass,
prism, orbit, spark, wave, grid, keystone, delta), machine, harnesses it may use, preferred
harness, description. An Operator is a display and assignment profile over an existing
machine and its harnesses; it runs nothing and adds no capacity. "Ask Atlas to ..." resolves
to Atlas's machine and preferred harness before the usual checks; a contradicting machine or
harness blocks the job with the reason. Jobs without an Operator are shown by machine and
harness while that group has current or recent work. Edited on **Settings > Operators** (one form) or in the wizard.

**Live Agent Network** (`network.js`), top to bottom:

| Region | Content |
|---|---|
| Three numbers | Operators working, fix jobs completed, reviews completed (selected project). |
| Canvas (at least 430 px, deep brand green in both themes) | Workplan → every configured Operator (glyph avatar, name, status, real machine → harness) → its current or latest branch with counters (fix jobs, reviews, tests). Shown even when idle. At most 4 rows, the rest as "+N more Operators". |
| Status line | The last recorded event; after selecting a node, one inline detail line (machine, harness, branch, job, counters); selecting that line asks the chat for the job's logs. |

Motion: glowing paths and bright particles move only along an Operator's two paths while its
job is RUNNING; working cards gently lift; waiting cards breathe gold (no particles); blocked
cards are a steady amber; idle cards are dimmed but visible. The SVG is rebuilt only when the
picture changes (Operators, status, branch, plan), so particles keep moving through the
4-second polls; selection only changes a class. Hidden tab: animation paused.
`prefers-reduced-motion`: no particles, no lift or breathing. **Preview motion** shows clearly
labelled sample data ("Sample data · not live", gold border, watermark) for 30 seconds or until
**Back to live**; sample data never mixes with real records.

Status comes from the coordinator: RUNNING is Working; QUEUED with an approval is Waiting; a
RUNNING job on a machine that does not answer is Unknown, never Idle.

**Counters** (strict): *fix jobs* are DONE jobs whose purpose is fix or implement and that
changed the commit; *reviews* are DONE jobs with a saved, nonempty review artefact (completed,
not approved); *tests* are test-purpose jobs that ended DONE or FAILED; *errors* are FAILED or
BLOCKED jobs. A job's **purpose** (inspect, implement, fix, test, review, deploy, merge, other)
is a label from the planner, separate from its permission mode, and never proof of an outcome.

**Events.** An append-only `events` table records what the coordinator observes:
job_started, job_finished, job_blocked, job_failed, job_stopped, approval_required,
review_artifact_saved, git_sha_observed, machine_unreachable, machine_reachable.

**Setup Wizard** (`/setup`), reachable from Settings (the gear): **Setup Wizard** at the top
of the Settings menu and **Run the Setup Wizard** on every configuration page (opening the
matching step); also from the chat ("setup", "setup wizard", "add a machine"). Five steps: Projects, Machines (with a
light **Test connection**: reachability, Python, checkout remotes, harness commands; nothing
is changed), Operators and harnesses, Tools and safety (planner harness, review bridge
command, scheduler, who can open the pages), Review and save (the loader's verdict, a plain
summary and warnings). The draft is kept in the browser until saved. On demand the wizard
starts from the current configuration and only adds or updates entries; it never deletes,
and plans, logs, saved plans, secrets and running jobs are untouched.

**First run.** When the configuration is missing or invalid, `tessallite-bot web` starts in
setup-only mode: loopback only (a requested network address is refused), no coordinator, no
scheduler, every other API answering 503. Saving writes the first configuration (the
example's sections for what the wizard does not ask), creates the web token in
`~/.config/tessallite-bot/.env` when the pages are to be reachable from the network, and
restarts the server in normal mode.

## 9. Feature mapping: former console to the two surfaces

Generated from `automation/tessallite_bot/web/feature_map.toml`; the test
`tests/test_feature_map.py` checks that every former feature is listed and that each chat
example, page and page element exists.

| Former console feature | Now | Chat | Configuration page |
|---|---|---|---|
| Header: command palette (Ctrl+K) | The chat input is the command line; Ctrl+K focuses it and the up arrow recalls earlier messages. |  |  |
| Header: API token field | Token in the top bar of both pages, kept in the browser. |  |  |
| Header: Tick Scheduler | Chat: run the scheduler now (also a button on the status card). | `run the scheduler now` |  |
| Header: theme switch | Light and dark mode in the top bar of both pages, remembered. |  |  |
| Header: Refresh | Ask again; running plan cards refresh themselves. |  |  |
| Dashboard: metrics (total, active, hosts, planner) | Chat: status (overview card). | `status` |  |
| Dashboard: agent fleet strip and Open Agent Panels | Chat: agents (agents card); Agents configuration page. | `agents` | Agents (`[agents]`) |
| Dashboard: workplans table | Chat: list plans (plans card). | `list plans` |  |
| Dashboard: plan search and filter | Chat: list failed plans, or the filter box on the plans card. | `list failed plans` |  |
| Dashboard: Inspect plan | Chat: show plan <id>, or select the plan id on any plans card. | `show plan {plan}` |  |
| Dashboard and Execution: Stop plan | Stop button on plan and plans cards; typed stop asks for confirmation. | `stop {plan}` |  |
| Dashboard and Execution: Resume plan | Resume button on plan and plans cards; typed resume asks for confirmation. | `resume {plan}` |  |
| Dashboard: New Workplan | Write the instruction in the chat input. | `On {machine} list the open issues in read mode and summarise them.` |  |
| Compose: workflow snippets | Chat: examples (built from the configured machines and agents). | `examples` |  |
| Compose: free-form workplan editor | The chat input (Shift+Enter for new lines). |  |  |
| Compose: Dry Run and Simulate | Chat: preview: <instruction>; every instruction is previewed first by default. | `preview: On {machine} list the open issues.` |  |
| Compose: Dispatch to Coordinator | Dispatch button on the preview card (reuses the preview, no second planner call). |  |  |
| Compose: Clear | Chat: clear. | `clear` |  |
| Execution: plan selector | Chat: show plan <id> or show the plan (latest). | `show the plan` |  |
| Execution: plan metadata (revision, created, text, amendments) | Plan card header and its Plan text section. |  |  |
| Execution: Amend plan | Chat: amend <id>: <text>, or Amend on the plan card. | `amend {plan}: also run the tests` |  |
| Execution: pipeline graph (dependencies and job states) | Plan card: jobs ordered and indented by dependency level, each with after <job> and its state. |  |  |
| Execution: select a job in the graph | Chat: show job <id>:<job>, or Details on a job row. | `show job {plan}:J1` |  |
| Execution: stop one job | Stop job on a job row. |  |  |
| Execution: telemetry and execution logs | Chat: logs <id> [job] (logs card). | `logs {plan} J1` |  |
| Logs: search in log | Search box on the logs card. |  |  |
| Logs: job filter | Job selector on the logs card. |  |  |
| Logs: auto-scroll | Follow on the logs card. |  |  |
| Logs: live stream (SSE) | Live on the logs card. |  |  |
| Logs: Copy Output | Copy on the logs card. |  |  |
| Logs: ANSI colour decoding | Logs card renders ANSI colours. |  |  |
| Logs: line count | Line count on the logs card. |  |  |
| Execution: policy and pre-flight panel | Job details: pre-flight and branch policy. | `show job {plan}:J1` |  |
| Configuration: visual overview (git, dispatch, planner, validation, worker safeguards) | General, Agents and Repositories pages edit these tables. |  | General (`[dispatch]`) |
| Configuration: raw TOML editor | Advanced page: the configuration file. |  | Advanced |
| Configuration: Validate and Save | Every page saves through the loader's validation; Advanced saves the whole file. |  |  |
| Configuration: Reload | Reload on the Advanced page. |  |  |
| Configuration: backups and Restore | Backups list and Restore on the Advanced page. |  |  |
| Machines: agent panels | Agents page and the agents chat card. | `which agents are installed?` | Agents (`[agents]`) |
| Machines: Verify Binaries | Verify binaries on the agents card and the Agents page (probes every machine). | `probe all machines` |  |
| Machines: worker fleet table | Chat: machines (with running jobs per machine); Machines page. | `machines` | Machines (`[machines]`) |
| Machines: Test All Machines | Chat: probe all machines; Probe all on the Machines page. | `probe all machines` |  |
| Machines: per-machine probe | Chat: probe <machine>; Probe on each machine entry. | `probe {machine}` |  |
| Machines: diagnostics probe log | Probe card shows each machine's output. |  |  |
| Status bar: coordinator state | Status line under the input. |  |  |
| Status bar: database path | Overview card. | `status` |  |
| Status bar: host | Status line and overview card. |  |  |
| Status bar: UTC clock | Status line (UTC). |  |  |
| Global alert banner | Errors appear as replies in the chat and as notices on the pages. |  |  |
| Deep links to a plan | /?plan=<id> opens the plan in the chat. |  |  |

## 10. API surface

| Endpoint | Method | Purpose |
|---|---|---|
| `/api/chat` | POST | one message in, reply with cards out |
| `/api/chat/action` | POST | card buttons: stop, resume, approve, run_saved, reset_saved |
| `/api/chat/dispatch` | POST | dispatch a previewed instruction |
| `/api/chat/plan/{id}` | GET | a plan card |
| `/api/settings` | GET | pages, field schema, option lists, values from the file |
| `/api/settings/{table}` | PUT | save a single table or map |
| `/api/settings/{table}/{name}` | PUT, DELETE | save or delete one entry |
| `/api/saved-plans` | GET | saved plans with series state |
| `/api/saved-plans/templates` | GET | templates and field guidance |
| `/api/saved-plans/validate` | POST | plain-word validation |
| `/api/saved-plans/{name}/run`, `/reset` | POST | start a run; clear a stopped series |
| `/api/schedules` | GET | schedules with next run |
| `/api/system`, `/api/agents` | GET | system facts, agent registry |
| `/api/plans`, `/api/plans/{id}` | GET | plans |
| `/api/plans`, `/api/plans/preview` | POST | create, preview (accepts `preview_id` to reuse a preview) |
| `/api/plans/{id}/amend`, `/stop`, `/resume`, `/approve` | POST | plan actions |
| `/api/plans/{id}/logs`, `/logs/stream` | GET | logs, server-sent events |
| `/api/config`, `/api/config/backups`, `/api/config/backups/restore` | GET, PUT, GET, POST | whole-file editing and backups |
| `/api/machines/test-all`, `/api/machines/{name}/test` | POST | probes |
| `/api/coordinator/tick` | POST | one scheduler pass |
| `/api/operations?project=` | GET | the Live Operations summary (counts, operators, active work, branches, attention, events) |
| `/api/setup/state`, `/check`, `/test-machine`, `/save` | GET, POST | the Setup Wizard (also in setup-only mode) |

Authentication is unchanged: when `[web].token` (or `token_env`) is set, every `/api/` call
needs it as `Authorization: Bearer`, `X-API-Token` or `?token=` (the last for the log stream).

## 11. Files

| File | Role |
|---|---|
| `web/static/index.html`, `chat.js` | chat page |
| `web/static/settings.html`, `settings.js` | configuration pages |
| `web/static/helper.js` | plan-authoring helper (both pages) |
| `web/static/common.js` | API, theme, token, menu, ANSI decoding, log stream |
| `web/static/project-selector.js`, `operations-panel.js`, `avatars.js` | Project selector, Live Operations panel, Operator glyphs |
| `web/static/setup.html`, `setup-wizard.js` | Setup Wizard |
| `operations.py`, `events.py`, `setup.py`, `web/routes_operations.py`, `web/routes_setup.py`, `web/setup_app.py` | operations summary, event record, wizard and setup-only mode |
| `web/static/app.css` | styles |
| `web/chat.py`, `routes_chat.py` | recognition and replies |
| `web/routes_settings.py`, `routes_saved.py` | configuration pages, saved plans, schedules |
| `data/chat_phrases.toml`, `data/settings_pages.toml`, `data/plan_templates.toml` | content |
| `web/feature_map.toml` | section 9 |
