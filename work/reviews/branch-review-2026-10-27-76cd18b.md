# Branch review at 76cd18b

Reviewed 2026-10-27. Scope: accumulated implementation from root commit `65df09f41b6662267495440c9bb4a5c3cb32ba6c` through `76cd18bb928215a881b30a918bcd021b2f1e3975` (197 commits). The supplied worktree is detached at the same commit as `main` and `origin/main`; there is no separate feature-branch diff. Findings below concern defects still present at this head.

Verdict: changes are needed. Ten confirmed findings: four P1 and six P2. No repository files were changed.

## 1. [P1] Recover only plans belonging to the currently claimed adapter

Location: `automation/tessallite_bot/loop_driver.py:137–143`, with collection at `165–175`.

`loop_plan` survives the transition from review into decision and merge. Recovery adopts any existing plan without checking that the current step is actually a review or fixer. Restarting during a decision therefore collects the previous review and raises `KeyError('chief_of_staff')`; the run stays RUNNING after being removed from `_inflight`. Restarting during a merge is worse: the previous review is accepted as the merge result, recording `outcome='merged'` and state DONE without running Git or recording a merged SHA. Both paths were reproduced using the real scenario database and saved review artifacts.

Restrict plan recovery to review/fixer adapters, bind saved plan IDs to their event, and requeue interrupted decision/merge steps after checking any external effects. Require actual merge evidence before recording a merge.

## 2. [P1] Recheck integration trust against the target fetched by the merge

Location: `automation/tessallite_bot/loop_git.py:120–125`; callers: `loop_driver.py:201–227` and `126–131`.

The admission gate can use a target cached for 60 seconds. The merge then fetches again and uses the new target without checking that it equals the trusted SHA. A second clone pushed an unreviewed commit after the cached trust check; admission returned true and the software merge successfully built on that commit. The subsequent integration review starts at this new `start_sha`, excluding the outside commit from its diff. Consequently the trust gate can permanently skip that change.

Carry the admitted target SHA into the merge, compare it after fetch, and refuse/requeue if it changed. Preserve the last trusted point as the review base until all intervening changes have been reviewed.

## 3. [P1] Preserve network authentication when configuration reloads

Location: `automation/tessallite_bot/web/app.py:87–88`; configuration activation: `config_store.py:235–236`.

Only server startup refuses a network listener without a token. Configuration saves and backup restores can load a tokenless configuration while the listener remains bound to its original network address; middleware immediately reads the new empty token and skips authentication. With configured host `0.0.0.0`, a temporary-app probe returned 401 for an unauthenticated `/api/system` request before the edit and 200 afterward, without restarting. Clearing an environment-token setting or restoring an older file can expose every control endpoint.

Validate against the actual running listener before activating a tokenless configuration, or retain required authentication until a restart into loopback mode.

## 4. [P1] Retain branch ownership until a remote stop is confirmed

Location: `automation/tessallite_bot/coordinator.py:1388–1392`; related resume logic: `1421–1430`.

Stop ignores the SSH kill result and records STOPPED even when the host cannot be reached. Since fleet ownership includes only RUNNING jobs, another machine can immediately receive a writing job for the same branch while the original worker may still be writing. A probe returning SSH exit 255 confirmed ownership changed from the first job to none and the second writer was admitted. Resume also converts unknown worker liveness into QUEUED, releasing ownership in the same situation.

Keep the job and branch reserved in an explicit stopping/unknown state until the host confirms termination or returns a final result; distinguish unknown liveness from dead.

## 5. [P2] Validate job IDs before using them as filesystem paths

Location: `automation/tessallite_bot/planner.py:227–231`; file writes: `coordinator.py:439–443`.

Planner IDs are checked only for duplicates. An absolute path is accepted with no validation error, and joining it to the plan directory discards the intended root. A harmless temporary probe created `instructions.txt` outside the configured state directory. Relative traversal can similarly overwrite another plan's artifacts; IDs containing `:` also disagree with `JobView.short_id` and break later lookups. These are model-produced values, so validation must precede any artifact creation, including creation for blocked jobs.

Require a bounded identifier without separators, traversal, or colons, and enforce directory containment at the write boundary.

## 6. [P2] Reserve amendment IDs against the entire incoming batch

Location: `automation/tessallite_bot/coordinator.py:423–435`; insertion uses `INSERT OR REPLACE` at `453–455`.

Amendment renaming checks the database but does not reserve IDs allocated earlier in the same batch. With existing J1 and two proposed jobs J1 and J1-2, the first becomes J1-2 and collides with the second. The second silently overwrites the first job and its instructions. The probe proposed two amendment tasks and persisted only one.

Allocate all IDs against both existing jobs and incoming/reserved IDs, rewrite dependencies once, and use an insert that refuses accidental replacement.

## 7. [P2] Expand remote home paths on the worker host

Location: `automation/tessallite_bot/coordinator.py:904–906`; also `_lock_path`, `_remote_job_dir`, and `_collect_job_result`.

The documented/default `remote_state_dir='~/.local/share/tessallite-bot'` is expanded using the controller's home. A root controller dispatching to `workeruser@worker.example` therefore sends `/root/.local/share/.../payload.json` rather than a path under that worker user's home. The delivery-path probe confirmed this. Non-root SSH users cannot normally create or access that path, so default remote dispatch is blocked whenever home directories differ.

Resolve the home through the target machine and use the same resolved path consistently for delivery, locks, polling, and stop/recovery artifacts.

## 8. [P2] Reopen completed plans when accepting executable amendments

Location: `automation/tessallite_bot/coordinator.py:406–411`.

Amendment handling increments revision and inserts queued work without changing the parent plan's terminal state. The UI offers Amend for completed plans, but the scheduler only visits RUNNING plans. A completed-plan probe accepted the amendment and remained DONE with its new J1-2 permanently QUEUED after a scheduler pass.

When a completed plan receives executable new work, reopen it, or reject the operation explicitly. Preserve the owner's pause for intentionally stopped plans.

## 9. [P2] Make Resume retry failed and blocked jobs

Location: `automation/tessallite_bot/coordinator.py:1414–1418`; UI offers Resume for FAILED and BLOCKED in `web/static/chat.js:225–228`.

Resume sets the plan to RUNNING but skips all FAILED and BLOCKED jobs. After the next scheduler pass, the plan simply becomes FAILED/BLOCKED again; nothing retries even after the underlying problem has been corrected. Both states were reproduced and returned an empty resumed-job list.

Define retry behavior for these job states, handle stale worker results/worktrees safely, and requeue the eligible work. If retries are unsupported, do not offer a successful Resume action for these states.

## 10. [P2] Reject dependency cycles during plan validation

Location: `automation/tessallite_bot/planner.py:415–421`.

Dependency validation checks existence but never checks acyclicity or self-dependencies. A valid-looking J1→J2→J1 plan is accepted without errors and remains RUNNING with both jobs QUEUED across repeated scheduler passes. No failed prerequisite exists for the dependent-blocking logic to act on, so the plan never reports a useful blocker.

Validate the dependency graph before saving executable jobs and reject self-dependencies and cycles with the affected IDs.

## Validation

The first full run produced 319 passes and one worker-lock failure because the test helper defaults to the same home-state lock used by the current job. Repeating the unchanged suite with an isolated HOME passed:

```text
HOME=/tmp/tessallite-review-home-76cd18b /tmp/tessallite-review-76cd18b/bin/python -m pytest -q
320 passed, 1 warning, 3 subtests passed in 57.91s
```

The warning concerns the installed Starlette/httpx TestClient combination. Focused probes used temporary configurations/databases, fake agents, mocked failed SSH, and local bare Git remotes; no production server or remote branch was changed.

Probe sources retained in `/tmp`:

- `tessallite-review-probes.py`: decision recovery, path containment, dependency cycle, and stale-trust merge using a second clone.
- `tessallite-review-recovery-merge.py`: false merged/DONE outcome on restart.
- `tessallite-review-additional-probes.py`: authentication reload, remote-home path, and unknown-worker resume.
- `tessallite-review-stop-proof.py`: failed kill releases a branch to another writer.
- `tessallite-review-plan-probes.py`: amendments to completed plans and Resume on failed/blocked plans.
- `tessallite-review-amend-collision.py`: silently overwritten amendment work.
