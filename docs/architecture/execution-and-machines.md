# Execution and machines

## From job to running harness

1. The coordinator picks a queued job whose dependencies are done and whose machine has
   capacity (`max_jobs`).
2. It builds a payload: instructions, the Bot's persona and instructions, the harness command
   and arguments (with the Bot's own model and effort inserted), branch policy and worker
   settings.
3. It copies the worker modules and payload to a unique dispatch folder under the machine's
   `remote_state_dir`. It records that exact folder and reserves ownership before starting
   the worker over SSH (or `/bin/sh` for a `local` machine).
4. The worker takes the checkout lock, verifies the remote and branch, creates a dedicated
   worktree when the machine has `create_worktree`, runs the harness, records branch evidence
   and writes `result.json`.
5. The coordinator polls the recorded folder and validates the plan, job, machine, attempt
   and dispatch identity before collecting the result and finishing the job. Losing the
   launch reply retains the RUNNING reservation until termination can be established.
   Stop and Resume share the scheduler's file lock, so separate controller processes cannot
   replace an attempt while its result is being collected.

New dispatches run through `launch.py`, which records the dispatch identity, process
birth time and boot identity before executing the worker. A per-dispatch Linux child
subreaper supervises the worker and adopts detached descendants when their parents
exit. Both retain the launch lock; Git, hooks and agents also inherit a dispatch
marker. The detached launcher acknowledges the worker PID only after saving its birth
receipt. The supervisor reaps the whole child tree and records completion under the
recovery lock. Collection, Stop and Resume inspect this kernel membership evidence
alongside process births and markers, including nondumpable detached writers whose
worker and agent died before the first probe. Unrelated unreadable processes do not
join the supervised child tree. Losing the supervisor without its completion receipt
retains ownership until a verified boot boundary. A released lock alone cannot release ownership. A delayed
launch refuses a fenced dispatch. Stop uses stable process handles to signal verified
descendants and the worker; repeated probes track newly forked descendants until
the worker acknowledges evidence capture, then preserve its new capture Git processes
while escalating the recorded execution descendants. An unreachable machine or mismatched evidence retains
ownership. Recovery probes are shipped separately from a running worker's modules.

Historical launch receipts retain process birth and session evidence after worker
SIGKILL. Recovery can signal independently verified checkout Git, hooks and marked
agents, but these scans cannot reconstruct complete historical membership after
parents exit. Without a supervisor completion receipt, the dispatch stays unknown
through collection, Stop, restart and Resume, even after known children are gone.
A verified boot boundary proves historical cleanup; receiptless recovery records its
first observed boot so a later boot can also establish cleanup. A session number or
empty marker scan never authorizes release. Resume applies this rule to terminal
results inherited from earlier collectors as well.

For older launches without a PID, recovery first verifies the dispatch payload against
the persisted identity, checkout, branch and harness. It atomically fences the old
`worker.py` entry point before inspecting already loaded workers and their descendants,
including detached agents carrying the original job marker. Verified adoption records
`legacy-fenced-v1`; subsequent collection keeps the same process checks. Future direct
launches of the old entry point refuse to run.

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

Collected reports live under `reviews/<job>/attempt-<number>/`. The controller records
successful transfer on the current result before publishing completion. It atomically
saves a validated pending result before any artifact transfer, so restarts and later
result-file transport failures cannot replace that evidence with synthetic failure.
Explicit remote absence is distinguished from read or transport failure. A failed transfer
retains the running reservation and is retried by collection, Stop and Resume. Report
and saved-work transfers must both finish. Baseline completed first-attempt reviews
retain their original report location when they have no launch protocol, including
baseline versions that already stored a dispatch directory.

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
constraints. Worktree allocation defers TERM in the worker until its ownership metadata
is recorded; Git and checkout hooks still receive TERM. A failed checkout that registered
the requested new worktree retains verified ownership for terminal capture.
Dynamic branch derivation inputs are persisted per job; retries validate them against
the current policy using the original UTC date. Jobs from older versions use the
persisted job creation time, falling back to the plan creation time for older ledgers.
If a blocked legacy job first received its branch later, its recorded launch events or
matching worker result supply the actual naming date. The derived name must equal the
persisted branch before the inputs are saved.
Retry preparation archives the old attempt and publishes an atomic receipt
before changing active resume metadata; a restart before the database attempt increment
replays the receipt. The mutable `retry-error.txt` diagnostic is excluded from immutable
attempt evidence. An executed attempt replaces its input snapshot even when its output
is empty; cumulative snapshots retain the original base across inherited local commits,
and dispatch failures retain the unconsumed input.

Baseline results without branch/attempt fields can recover the original dynamic branch
only when the job, machine, expected worktree and local branch tip match. Baseline dispatch
folders at the former controller-expanded home path are adopted only after their payload
matches the persisted job, agent, checkout and branch. The verified location is then saved
for log, result and patch collection. New launches use the worker's resolved home.

Both cumulative and head patches travel on all writing retries. The actual starting SHA
selects the matching patch; unrelated branch drift blocks restoration. Each invocation
clears message/output artifacts even for direct invocations that reuse an older folder.
An authorized team handover atomically records the replacement machine intent and its
placement evidence; Resume validates that evidence through the planner and retains the
saved plan's other limits.
Upgrades reconstruct older handovers only from the job-linked task's team-change history
and the retired Bot record, with the current replacement Bot, machine and harness all
matching the stored job. Unrelated or inconsistent history supplies no authorization.
