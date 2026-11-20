# Setup pages revamp: open questions

Status: answered by the owner on 20 Nov 2026: every proposed option (A) is accepted.

Owner, 20 Nov 2026: "the setup and limit management are redundant and scattered across many
screens, the layout of setup pages need a complete revamp to be easy to understand, better
isolation of loop setup, solution setup and browser setup".

## What exists today

Settings can be changed in five places, each with its own forms:

| Place | How it is reached | What it edits |
|---|---|---|
| Settings page (`/settings`) | the gear | Machines, coding harnesses (including the Chief of Staff's harness), projects and branches, saved plans, schedules, notifications, General (dispatch, validation, worker safeguards, chat, web server, folders), Roles, Access, Advanced (raw file, backups) |
| Setup Wizard (`/setup`, also a tab in Settings) | Settings, the project picker, the Automation page | Projects, machines, Bots, Chief of Staff harness, web server: second copies of fields on the Settings page, with different labels |
| Workspace dialogs | the pencil on a Bot or the Chief of Staff | Bots (including model and effort), Chief of Staff profile and watch interval |
| Automation page (`/automation`) | the "Automation" link in the live panel only | routines (steps, rules, Bots fixing at once, available to switch on), tools |
| Chief of Staff chat | a message | most settings, Bot model and roles, routines, tracks, pause and resume |

### Redundancy and scattering found

1. **Concurrency limits live in five places**:
   - machine job limit: Settings › Machines and the Wizard;
   - default job limit per machine: Settings › General;
   - job limit per plan: Settings › General;
   - Bots fixing at once: Automation › Routine settings › Advanced.

   Three more limits are fixed in code with no setting: one task per Bot, one job per checkout, and
   one change per track at a time.
2. **Timeouts and intervals are spread over three pages**:
   - harness timeout and Chief planning timeout: Coding harnesses;
   - SSH and remote command timeouts, lock wait and the three poll intervals: General;
   - watch interval: the Chief of Staff dialog in the workspace.

   The watch thresholds (`data/watch.toml`) have no screen at all.
3. **The same fields exist on two forms with different labels**:
   - projects, machines and Bots: Wizard and Settings or workspace;
   - Chief of Staff harness, web server and review agent command: Wizard and Settings.

   The Wizard labels a Bot's description "Role", while the Bot dialog has a separate Roles field.
4. **The Chief of Staff is set up in three places**: its profile and watch interval in the workspace
   dialog (`[chief]`), its harness, passes, timeout and prompts under Coding harnesses
   (`[planner]`), and its harness again in the Wizard. Its instructions are split between
   `chief.instructions` and `planner.system_prompt` / `planner.extra_instructions`.
5. **Overlapping settings**:
   - protected branches: per project, for every repository (`worker`), "may be written" per
     project, and per task mode;
   - remote and fetch settings: per project and in the legacy `[git]` section;
   - clean worktree: `worker.require_clean_worktree` and `git.allow_dirty_worktree`.
6. **A routine has two on/off controls**: "Available to switch on" on the Automation page
   (`scenarios.*.enabled`) and the switch in the workspace (database).
7. **The review browser (ChatGPT bridge) has no home**:
   - its command, timeout and environment sit among the coding harnesses;
   - which harness a review tool uses (`tools.*.agent`) has no field;
   - how the code reaches the reviewer is a project field;
   - the sign-in procedure lives only in the deployment README.
8. **Drain, pause and resume have no screen.** The web API for them exists, but no page uses it;
   only the chat and the command line can pause or resume.

## Proposed layout (for the questions below)

One Setup page with four separate areas, each self-contained, plus a System area for rarely
changed settings:

| Area | Contents |
|---|---|
| **Solution** (what is worked on) | Projects: identity, Git remote, branches and protection in one place, CI and deploy commands, project rules for fixers, Issue Hub project and repository. Tracks of the change queue (read-only list). |
| **Loop** (how work runs) | Routines (steps, tools, rules, one on/off switch); **Limits and pacing**: every concurrency limit, timeout, interval and watch threshold in one table, each stored where it is today; saved plans, schedules, notifications; drain, pause and resume. |
| **Review browser** | Reviewer harness (command, timeout, environment), which harness each review tool uses, how the code reaches the reviewer, the fallback reviewer, the sign-in procedure. |
| **Team and machines** | Bots (one form, used by the workspace pencil too), Chief of Staff (`[chief]` and `[planner]` on one page), machines with their checkouts, coding harnesses. |
| **System** | Web server, folders, worker safeguards, dispatch polling, plan validation, task modes, access token and theme, raw file and backups. |

The Setup Wizard becomes a guided first run over the same forms, so each field is defined once.
The workspace keeps only live controls (routine switches, the Bot pencil opening the same Bot
form), and the "Automation" link opens Setup › Loop.

## Questions

### Q1. Overall structure
- **A (proposed).** One Setup page with the five areas above as its left-hand navigation; the
  gear, the Automation link and the project picker all open it at the right area.
- B. Keep separate pages (Settings, Automation), re-sorted into the same areas.

### Q2. The Setup Wizard
- **A (proposed).** A guided first run that steps through the same area forms; no fields of its
  own.
- B. Keep it as a separate form set, made consistent with the Setup page.
- C. Remove it; first run opens Setup › Solution.

### Q3. Limits
- **A (proposed).** One "Limits and pacing" table in the Loop area showing every limit, timeout
  and interval with its meaning and where it applies, editable there. Each value stays in its
  current configuration key, so no data moves. The three limits fixed in code are shown read-only.
- B. As A, and the three fixed limits also become settings (new behaviour; more scope).
- C. Keep each limit in its own section, with a read-only summary table in the Loop area.

### Q4. Duplicate and legacy settings
These change what the configuration file accepts, so each needs your decision:
- a. `dispatch.max_jobs_per_machine` (only the default for a machine's own limit): keep as "default
  job limit" in the Limits table (proposed), or remove.
- b. Legacy `[git]` section (repeats per-project remote and fetch settings): hide it from the
  screens and leave it readable in the file (proposed), or remove it from the configuration.
- c. `worker.protected_branches` (for every repository) next to each project's protected branches:
  show both together under Solution with clear labels (proposed), or merge into the per-project
  field.
- d. `git.allow_dirty_worktree` against `worker.require_clean_worktree`: keep only the worker
  setting on screen (proposed).

### Q5. Routine on/off
- **A (proposed).** One switch, as in the workspace today. "Available to switch on" moves to the
  routine's advanced options and is explained as "allowed to run at all".
- B. Remove "Available to switch on"; the workspace switch alone decides.

### Q6. Chief of Staff
- **A (proposed).** One Chief of Staff page under Team showing its profile, watch interval,
  harness, planning passes, timeout and both instruction fields with clear labels; configuration
  keys unchanged.
- B. As A, and merge `chief.instructions` with `planner.extra_instructions` into one field
  (configuration change).

### Q7. Review browser area
- **A (proposed).** Configuration only: reviewer harness, review tools' harness, how the code
  reaches the reviewer, fallback reviewer, and the sign-in steps shown on the page.
- B. As A, plus a live sign-in status check of the ChatGPT browser (new feature; needs a status
  probe that sends no prompt).

### Q8. Drain, pause and resume controls
- **A (proposed).** Buttons in Setup › Loop ("Pause work", "Resume work", "Restart when idle") using
  the existing service API, next to the drain flag added to the workspace today.
- B. No buttons; chat and command line only.

### Q9. Watch thresholds
- **A (proposed).** Show the watch interval and thresholds (`data/watch.toml` limits) in the Limits
  table, editable. `data/watch.toml` ships with the code, so editable thresholds move to a
  `[watch]` section of the configuration file, with the data file as their defaults.
- B. Show them read-only.
- C. Leave them in the data file.

## Answers

Owner, 20 Nov 2026, verbatim: "accept all proposed".

| Question | Decision |
|---|---|
| Q1 | A: one Setup page with five areas in its left-hand navigation; the gear, the Automation link and the project picker open it at the right area |
| Q2 | A: the Wizard is a guided first run over the same area forms, with no fields of its own |
| Q3 | A: one editable "Limits and pacing" table in the Loop area; values stay in their current keys; the three limits fixed in code shown read-only |
| Q4 | a: keep the default job limit in the Limits table; b: hide `[git]` from the screens, still readable in the file; c: show `worker.protected_branches` with each project's protected branches under Solution; d: only `worker.require_clean_worktree` on screen |
| Q5 | A: one on/off switch; "Available to switch on" moves to the routine's advanced options as "allowed to run at all" |
| Q6 | A: one Chief of Staff page under Team; configuration keys unchanged |
| Q7 | A: the Review browser area is configuration only, with the sign-in steps shown on the page |
| Q8 | A: Pause work, Resume work and Restart when idle buttons in Setup › Loop, using the existing service API |
| Q9 | A: the watch interval and thresholds are editable in the Limits table, moved to a `[watch]` configuration section with `data/watch.toml` as defaults |
