# Action plan: provider errors keep the fixer's work; job processes end with the job

Branch `fix/provider-errors-and-orphans` (worktree `../tessallite-bot-fix`). Not deployed:
the service runs from the main checkout, and the worker modules are shipped from it on every
dispatch, so no change is made there until the owner deploys.

Source: `docs/known_issues.md`, the two OPEN entries found 2026-10-26 (P-20261026-036, -039).

## Issue 1: a provider capacity or rate-limit error throws away the fixer's work

1. Worker (`worker.py`): when a writing job ends FAILED or timed out in a dedicated worktree,
   save every change since `start_sha` (commits not pushed, edits, new files) as
   `wip.patch` in the job folder (binary-safe `git diff`), up to
   `[worker] wip_patch_max_bytes`; record `result["wip"]` (base SHA, files, bytes).
2. Coordinator (`coordinator.py`): copy `wip.patch` back with the result; when the job folder
   holds a `resume.json`, put it in the payload as `resume`.
3. Worker: with `payload.resume`, after the worktree is created at the same base SHA, apply
   the patch uncommitted (`git apply --binary`) and add the matching note to the prompt;
   at a different base, or when the patch does not apply, add the "not applied" note.
   Record `result["resume"]`.
4. Loop (`loop_adapters.collect_fix`): mark a failure as transient when the last lines of the
   agent's output match `transient_agent_errors` (data/loop_prompts.toml); pass the saved
   patch in the evidence.
5. Loop (`loop_driver`): a transient failure is not a normal attempt; it has its own counter
   (`max_transient_attempts`) and pause (`transient_retry_after_seconds`), and records
   `resume_from` in the run context. A normal failure or a success clears `resume_from`.
6. Loop (`loop_adapters.start_fix`): with `resume_from`, write `resume.json` into the new job
   folder under the coordinator lock, before the job can be dispatched.

## Issue 2: a fixer's detached child processes outlive the job

7. Worker: the agent runs with `TESSALLITE_BOT_JOB=<plan>:<job>` in its environment. When the
   agent ends (and in `finally`, also on Stop through a SIGTERM handler), stop every process of
   this user that carries the marker (TERM, `[worker] job_process_grace_seconds`, then KILL).
8. Worker: remove the Docker containers that started during the job and bind-mount the Bot's
   own folder (or the job worktree when the job has no Bot). Switches:
   `[worker] stop_job_processes`, `[worker] remove_job_containers`. Record `result["cleanup"]`.
9. Config (`config.py`, `config.example.toml`): the new `[worker]` keys with defaults.

## Tests (behaviour)

- Worker: a failing writing job leaves `wip.patch` with edits and new files; a resumed job
  starts with those changes applied; a different base is reported, not applied.
- Worker: a process detached with `setsid` by the agent is gone when the job ends.
- Loop: a capacity error does not use a normal attempt, records `resume_from`, waits the longer
  pause; a normal failure clears it; `start_fix` writes `resume.json`.
- Full suite green.

## Docs

- `docs/known_issues.md`: both entries FIXED (on the branch, not deployed).
- `docs/guides/user-guide.md`, `docs/architecture/loop-and-routines.md`, README if it lists
  worker settings, `config.example.toml`.

## Scope Guard

| Item | Status |
|---|---|
| 1 wip.patch saved | done |
| 2 coordinator copy + payload | done |
| 3 resume applied | done |
| 4 transient classification | done |
| 5 separate counter/pause | done |
| 6 resume.json under lock | done |
| 7 marked processes stopped | done |
| 8 job containers removed | done |
| 9 config keys | done |
| Tests | done |
| Docs | done |

Added during the work (owner informed): a failed job's worktree is removed once its work is
saved in wip.patch; failed worktrees had filled /media/oz/work on 2026-10-26.

Out of scope (logged in docs/future_features.md): the shared Bot scratch folder is never cleaned.
