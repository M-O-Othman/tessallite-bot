# Execution and machines

## From job to running harness

1. The coordinator picks a queued job whose dependencies are done and whose machine has
   capacity (`max_jobs`).
2. It builds a payload: instructions, the Bot's persona and instructions, the harness command
   and arguments (with the Bot's own model and effort inserted), branch policy and worker
   settings.
3. It copies `worker.py`, `agents.py` and `models.py` to the machine's `remote_state_dir` and
   starts the worker over SSH (or `/bin/sh` for a `local` machine).
4. The worker takes the checkout lock, verifies the remote and branch, creates a dedicated
   worktree when the machine has `create_worktree`, runs the harness, records branch evidence
   and writes `result.json`.
5. The coordinator polls, collects the result, records events and finishes the job.

## Machines

| Setting | Meaning |
|---|---|
| `ssh`, `ssh_user`, `local` | how the controller reaches the host |
| `remote_shell` | `posix` (default) or `windows-wsl`: a Windows host whose SSH opens `cmd.exe`; each command is sent base64-encoded and run in WSL bash with `source <(…)`, so quoting, stdin and exit codes pass through unchanged |
| `agents` | harnesses installed on the host |
| `checkouts.<project>` | the bot's dedicated clone of each project on that host |
| `worktree_root`, `create_worktree`, `cleanup_worktree` | one fresh worktree per job |
| `max_jobs` | concurrent jobs on the host; the worker also allows one job per checkout |

One checkout serves one job at a time (`coordinator._lock_path`), so a reviewer that must run
next to a fixer on the same host gets its own machine entry with another checkout (for
example `cleo_review`).

## Harnesses and Bots

A harness (`[agents.<name>]`) is a command template. `model_args` and `effort_args` declare
how the harness takes a model and an effort; `model_position` says where they are inserted.
A Bot (`[operators.<id>]`) works on one machine with its preferred harness; when it names a
`model` or `effort`, `agents.args_with_model` inserts them, otherwise the harness default
applies. `Config.operator_harness` is the one rule for which harness a Bot uses.

## Reviews

A review step runs the review tool's harness (`[tools.<id>].agent`, else
`review_agent` in `data/loop_prompts.toml`) on any machine that has it. The project's own
`review_by` decides, else the global one in `data/loop_prompts.toml`. With
`review_by = "repository"` the prompt names the hosted repository (the project's
`review_repository`, else its GitHub `remote_url`), the branch, the exact commit and the fork
point; the reviewer reads the code there. With `review_by = "diff"` the change is pasted into
the prompt up to `max_diff_chars`.

## Restarts

The service runs with `KillMode=process`: restarting it never stops a running job. On the
next tick the loop driver recovers claimed steps from the database.
For older running steps without event and claim metadata, it first verifies the plan's
jobs belong to the current task in the ledger, then records the missing metadata and
continues polling that plan. A plan belonging to an earlier step is not adopted.

Stop, policy blocks and failures capture unfinished work and branch identity before
worktree cleanup and terminal result publication. Resume revalidates the saved-plan
constraints. Worktree allocation defers TERM until its ownership metadata is recorded.
Dynamic branch derivation inputs are persisted per job; retries validate them against
the current policy using the original UTC date. Jobs from older versions use the
persisted job creation time, falling back to the plan creation time for older ledgers.
Retry preparation archives the old attempt and publishes an atomic receipt
before changing active resume metadata; a restart before the database attempt increment
replays the receipt. The mutable `retry-error.txt` diagnostic is excluded from immutable
attempt evidence. An executed attempt replaces its input snapshot even when its output
is empty; cumulative snapshots retain the original base across inherited local commits,
and dispatch failures retain the unconsumed input.
