# State and data

## Configuration and runtime data on the controller

| Location | Contents | In Git |
|---|---|---|
| `~/.config/tessallite-bot/config.toml` | the live configuration: machines, harnesses, projects, Bots, Chief of Staff, tools, routines | no |
| `~/.config/tessallite-bot/.env` | the web token (`TESSALLITE_BOT_WEB_TOKEN`) | no |
| `~/.config/tessallite-bot/bot-avatars/` | uploaded pictures, `<id>.png` or `<id>.jpg` | no |
| `~/.local/share/tessallite-bot/state.sqlite3` | all records (below) | no |
| `~/.local/share/tessallite-bot/plans/<plan>/` | workplan text, amendments, job instructions, logs, results, review reports | no |
| `~/.local/share/tessallite-bot/backups/` | the configuration before each save | no |
| `automation/tessallite_bot/config.example.toml` | a documented example configuration | yes |
| `automation/tessallite_bot/data/*.toml` | prompts, sentences, settings page layout | yes |

A different file is used with `tessallite-bot --config <path>` or `TESSALLITE_BOT_CONFIG`. The
`.env` is read from the default configuration folder, or from `TESSALLITE_BOT_ENV_FILE`; it
does not follow `--config`.

## Database tables (`state.sqlite3`)

| Table | Written by | Holds |
|---|---|---|
| `plans`, `jobs` | coordinator | every dispatched plan and job, state, machine, Bot, branch, SHAs; exact dispatch folder, launch protocol and authorized handover placement |
| `events` | coordinator, scenario runs, loop driver, task ledger | append-only observed facts; the narrator's source |
| `conversation_entries`, `conversation_state` | conversation, narrator, Chief of Staff | the conversation per project, decision cards, the narrator cursor, the "thinking" flag |
| `routine_switches` | routines | the owner's on/off switch per routine |
| `scenario_runs`, `scenario_history`, `integration_trust` | scenario runs | one run per branch per routine, each step's outcome and evidence, trust of integration branches |
| `work_tasks`, `work_task_history` | task ledger | durable task records for the briefing |
| `series` | schedules | saved-plan schedule series |

Plans and jobs are the execution record; scenario runs are the loop's queue; events are the
shared fact stream that the conversation and the side panel read. The task ledger copies
jobs and steps into one briefing format; it does not drive execution (spec D1 describes the
target where it would).

## On worker machines

| Location (per machine configuration) | Contents |
|---|---|
| `checkouts.<project>` | a dedicated clone used only by the bot |
| `worktree_root` | one fresh worktree per job, removed after the job when `cleanup_worktree` is true |
| `remote_state_dir` | the copied worker code, job payloads, logs and results |

Each new dispatch retains `launch.json` and a supervisor/worker-held `launch.lock` beside
its payload. The receipt includes worker and supervisor process births and the supervisor's
`children_reaped` completion certificate. Historical recovery retains its boot identity;
a missing certificate or an empty old termination receipt cannot prove complete cleanup.
Verified probe replies are saved locally as `launch-evidence.json` and archived with the
attempt on retry. Reports are retained separately per attempt. Plan metadata names and
the `planner-` namespace cannot be new job IDs; invalid identifier batches queue no work.
Resume preserves safe identifiers already stored in historical jobs while applying the
current placement, dependency, approval and saved-plan checks.

`worker-phase.json` binds the worker's capture acknowledgement to its process birth;
recovery stops adding newly observed capture children to the termination set.
The controller's `pending-result.json` binds a validated result to its dispatch and
attempt until reports and saved-work patches are collected and termination is verified.
Both filenames and their atomic temporary files are reserved from agent outputs.

Agent output filenames and the worker's result filename cannot replace dispatch
locks, receipts, payloads, executable modules or saved-work files. Output names must
be single filenames, distinct from the configured result file. The inherited dispatch
marker is reserved and cannot be overridden in harness environment configuration.
