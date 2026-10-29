# bot-integration: what to keep (28 Oct 2026)

Status: answered 29 Oct 2026.

`origin/bot-integration` is 11 commits (27-28 Oct) made by the VM 1 review loop on the bot's own
code: 1,730 lines of product code, 4,140 lines of tests and 190 lines of review notes, against
main at 3f7854e. None of it is on main. Each review round found races in the previous round's
new code, and each fix added more of it; the loop did not converge.

## What it contains

| Area | Files | Size | Assessment |
|---|---|---|---|
| Dispatch supervision: a launcher that becomes child subreaper, records process birth receipts, scans `/proc` on every probe, signals through pidfd, overwrites `worker.py` with a fence for "legacy" dispatches | `launch.py` (new), `job_sweep.py`, `worker.py`, coordinator `_dispatch_probe`, `_try_stop`, `_legacy_dispatch_dir` | about 900 lines | Drop. Linux-only, 0.5-1 s per probe, and it answers races (a lost SSH reply, a hook killed mid `git worktree add`) that the per-job marker and the job's own scratch folder already bound. Most of its tests exist to cover its own edge cases. |
| Upgrade compatibility for its own earlier rounds: "baseline worker", "older dispatchers", legacy context recovery in the loop driver, branch date reconstruction from events | coordinator `_resolve_dynamic_branch`, `_init_state`, `loop_driver` | about 150 lines | Drop. It upgrades states that only this branch created. |
| Start-up rewrite: every BLOCKED job whose error begins "cannot start worker on" becomes RUNNING again | coordinator `_init_state` | 6 lines | Defect. On main this would bring back, at every start, jobs that failed weeks ago. |
| Retry with preserved work: an attempt counter, an archive per attempt, a verified patch (`_prepare_retry`) | coordinator, `wip_carry.py`, `worker.py` | about 250 lines | Need is real (a retry must not lose unfinished work); this form is too heavy. Main already carries unfinished work through `resume.json`. Keep the idea, not this code. |
| Path guards: job ids limited to one safe path component, reserved names, plan and job folders checked for symlinks (with a recursive `rglob` on every access) | `planner.py`, coordinator `plan_dir`, `_job_dir`, `_review_dir` | about 120 lines | Keep the job id check (the planner's ids come from a model and become folder names). Drop the symlink scans. |
| Planner: unknown dependencies and dependency cycles block the jobs concerned | `planner.py` | about 40 lines | Keep. |
| Integration merge: merge only onto the trusted tip; push with `--force-with-lease` against that tip; stop merges when a recorded integration branch was deleted | `loop_git.py`, `loop_driver.py` | about 60 lines | Keep. Already ported to main's `chief_merge` on `port/bot-integration`, with tests. |
| An amendment reopens a finished plan | coordinator `amend` | 3 lines | Keep. |
| Review evidence: a retried review collects only its own attempt's report | `loop_adapters.py` | about 10 lines | Keep in a simpler form once retries carry an attempt number. |
| `git_merge` checks in the loop driver | `loop_driver.py` | about 10 lines | Dead after the merge: the adapter is now `chief_merge`. |

## Q1. How should bot-integration reach main?

- A. Port the kept items (merge guards, deleted-branch stop, job id check, dependency checks,
  amendment reopens) onto main as one small change with a few tests; drop the rest; reset
  `bot-integration` to the new main so VM 1's loop starts again from a clean base.
  Recommended.
- B. Merge the whole branch (port/bot-integration holds the merge: 29 tests still fail in 6
  groups), then remove what is not wanted on main.
- C. Leave bot-integration aside; VM 1's loop goes on with it as it is.

## Q2. Retries with preserved work

- A. One `attempt` number per job and the existing `resume.json`: a retry starts from the
  previous attempt's saved patch; no archive per attempt. Recommended, as a separate change.
- B. Not now.

## Until answered

VM 1 stays paused. Its only open run is run 9 (bot-integration, at the Chief's integration
decision); resuming it starts another fix round on this branch.

## Owner's answer (29 Oct 2026)

"ok , port only into main , then marge main into bot-integratio (override) so that next work on
bot integration start at stable stage , then validate the jobs to see if it is worthy of retry"

- Q1: A. Ported onto main: job id check (planner), dependency cycles block their jobs (unknown
  dependencies already did), an amendment with new work reopens a finished plan, the merge
  push is a compare-and-swap on the tip it started from (`--force-with-lease`, fast-forward
  checked), and merges stop when a recorded integration branch was deleted. Dropped: dispatch
  supervision, upgrade compatibility for the branch's own rounds, the start-up rewrite (defect),
  the per-attempt archive, the symlink scans, `authorized_placements`. `bot-integration` is
  overwritten with main.
- Q2: not worth building now. Assessed from the tessallite loop's fix jobs of 26-29 Oct that
  ended without a result (52): 43 stopped before doing any work (provider limits 17, machine
  unreachable 11, unsupported model name 7, agent exits and timeouts), so a retry had nothing
  to preserve; 9 had unpushed work (782 files), and main's existing carry (`resume.json`,
  `wip_carry.py`) saved it and a later attempt picked up all 9. 4 ended with no result file
  ("worker gone"), so their work cannot be counted. The real cost is the 43 early stops:
  provider limits, the unreachable machine and a wrong model name, not lost work.
