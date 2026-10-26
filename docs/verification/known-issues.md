# Known Issues and Defect Log

Paths are relative to the repository root.

## Open

## Resolved (independent review of 25 October 2026, findings TB-01 to TB-10)

Each fix is guarded by `automation/tessallite_bot/tests/test_review_findings.py` unless noted.

| Review | Finding | Fix |
|---|---|---|
| TB-01 | GPT review could not complete | fixed in the external bridge (ISSUE-017, ISSUE-018) |
| TB-02 | an SSH failure was taken as a dead worker; the job failed and released its branch while the agent kept working | `coordinator._worker_state` answers alive, dead or unknown; only the machine's own answer proves a worker gone; an unreachable machine leaves the job RUNNING (noted in `unreachable.txt`) |
| TB-03 | Stop killed the worker but not the agent it started | the worker starts with `setsid` and leads its own process group; Stop signals the whole group (`kill -TERM -PID`, which dash and bash both accept; the `--` form is rejected by dash and was caught by the test) |
| TB-04 | stopping one job marked the whole plan STOPPED | a job stop leaves the plan alone; its state follows its jobs |
| TB-05 | jobs waiting on a failed job stayed QUEUED and the plan never ended | a queued job whose dependency ended FAILED, BLOCKED or STOPPED is BLOCKED with the reason, transitively; the plan then ends |
| TB-06 | a read-only job could change files without being caught | the worker takes a tree snapshot of the whole working tree (tracked and untracked, in a private index) before and after; any difference blocks a read-only job and is listed in `policy.files_changed`. Files covered by `.gitignore` are outside the snapshot |
| TB-07 | `cleanup_worktree` force-removed worktrees even after failures | only a DONE job's worktree is removed, and never with `--force` (git refuses a worktree with changes); the outcome is recorded |
| TB-08 | a plan naming a machine by its alias ("machine 1") was refused | the mention check accepts the machine's configured aliases |
| TB-09 | `review_target` claimed the checkout's start and end commits were the reviewed range | `review_target` now holds `requested` (commit ids named in the job's wording, each resolved in the checkout or `null`) and, separately, `checkout_start` and `checkout_end` |
| TB-10 | agent output reached the log only when the agent finished | the agent's output is written to its log line by line; the coordinator copies the running job's log on every pass, so the logs card and stream show progress |

Not changed, by design or outside this repository:

* Server-side branch protection (the review's advice to rely on the Git server, not only on
  the worker's after-the-fact check) is a setting of each Git server and repository, for the
  owner to apply. The worker's checks stay as a second line.
* The live evidence still covers the sample project only; an end-to-end Tessallite cycle
  (several agents, local deployments, CI, reviews, merges on disposable branches) has not
  been run.

## Resolved (chat interface and fleet work, 25 October 2026)

### ISSUE-018: GPT bridge answers lost list markers and code fences
- **File**: external tool `/home/oz/gpt/chatgpt-cli/scripts/chatgpt.py` (`_ANSWER_TO_MARKDOWN_JS`)
- **Resolution**: the answer is rebuilt as Markdown from the page: headings, lists, tables, inline code, links and the current code viewer (language from `data-language`, one line per `<div>`, header and buttons left out). Checked with one live prompt and offline against two saved real answers. Committed in the same bridge commit `1423944`.

### ISSUE-017: The GPT review bridge did not return, and used the wrong model and effort
- **File**: external tool `/home/oz/gpt/chatgpt-cli/scripts/chatgpt.py`, `scripts/config.py`, wrapper `~/.local/bin/GPT`
- **Cause**: ChatGPT's page changed after the bridge was last updated (22 August). The model button is now labelled "Select ChatGPT model", the effort is a four-step "Power" slider, and answers are marked with `data-chatgpt-search-unit-key=…:assistant` and a turn state `complete`. The bridge found neither the button (so it silently stayed on the default model at Medium) nor the answer (so it waited forever).
- **Resolution**: selection uses the labelled button, the model radios and the slider; `--model latest` takes the newest usable model and `--effort max` the highest level; a failed selection is now an error instead of a silent fallback. Completion uses the turn state, the Stop button and the assistant turn. The wrapper asks for `latest` and `max`. Verified live: GPT-6 at "Extra High, 4 of 4" (Pro is locked on this account), answer returned, exit 0. Committed as `1423944` in the bridge repository `https://git.tessallite.io/tessallite/chatgpt-cli` (private, mirrored to `github.com/M-O-Othman/chatgpt-cli`).

### ISSUE-014: The running web server was open on the network
- **File**: local `automation/tessallite_bot/config.toml`
- **Resolution**: on the owner's instruction the server now requires a token. It is kept in `~/.config/tessallite-bot/.env` (mode 600, outside every repository) and named by `[web].token_env`. Every API call without it answers 401.

### ISSUE-015: The configured planner agent was out of provider credit
- **File**: local `automation/tessallite_bot/config.toml`
- **Resolution**: on the owner's instruction the planner is `pi` with `deepseek/deepseek-v4-pro` at high thinking; checked with a live preview through the server.

### ISSUE-003: The scheduler lock was taken but not honoured
- **File**: `automation/tessallite_bot/coordinator.py` (`tick`)
- **Description**: `tick()` entered the scheduler lock but ran the pass even when the lock was held, so the web server's loop and a `watch` process could dispatch at the same time.
- **Resolution**: a pass that does not get the lock returns without doing anything.

### ISSUE-004: Two queued writers for one branch blocked each other forever
- **File**: `automation/tessallite_bot/coordinator.py` (`_branch_writer`), now `fleet.branch_owner`
- **Description**: a QUEUED writing job counted as the owner of its branch, so two queued writers each waited for the other.
- **Resolution**: only a RUNNING writing job owns a (repository, branch); the first dispatched wins. Guard: `tests/test_fleet.py::TestOneWriterPerBranch`.

### ISSUE-005: A redispatched job could pick up an old result
- **File**: `automation/tessallite_bot/coordinator.py` (`_dispatch`)
- **Description**: a `result.json` left by an earlier attempt (for example "machine busy") stayed in the remote job folder and was collected as the new attempt's result.
- **Resolution**: the old result is removed before the worker starts. Guard: `tests/test_fleet.py::TestSshDispatch`.

### ISSUE-006: A named branch in a dedicated worktree was checked out detached
- **File**: `automation/tessallite_bot/worker.py`
- **Description**: `git worktree add --detach <path> <branch>` meant the agent's commits did not move the branch it was asked to work on; the worker also insisted that the main checkout had the branch checked out even when a worktree was used.
- **Resolution**: a named branch is attached in the worktree; the checked-out-branch check applies only without a worktree.

### ISSUE-007: Protected branches were enforced by mode alone
- **File**: `automation/tessallite_bot/worker.py`, `planner.py`, `coordinator.py`
- **Description**: a `main-write` job could write any protected branch; there was no repository-level permission, no pre-run check, no pattern support, no check of remote changes, and a read-only job that deleted a branch was not flagged.
- **Resolution**: `branches.py` holds one rule used by the planner, the coordinator and the worker (before and after the agent), with `main` always protected and a write requiring both the mode and the repository's `allow_protected_writes`. Guard: `tests/test_branches.py`.

### ISSUE-008: The example configuration was not valid TOML
- **File**: `automation/tessallite_bot/config.example.toml`
- **Description**: `[web]` declared `cors_origins` twice; copying the example produced a file the loader rejected.
- **Resolution**: duplicate removed; the example loads.

### ISSUE-009: The API returned the web token in clear
- **File**: `automation/tessallite_bot/web/routes_system.py` (`GET /api/config`)
- **Description**: the parsed configuration included `web.token`.
- **Resolution**: the API reports only whether a token is set; the pages treat it as write-only. Guard: `tests/test_settings_api.py::TestSecrets`.

### ISSUE-010: Workflow snippet wording was hard-coded in the server
- **File**: `automation/tessallite_bot/web/routes_system.py` (`workflow_templates`)
- **Description**: the snippet texts lived in source code.
- **Resolution**: moved to `data/plan_templates.toml` and filled from the configured estate.

### ISSUE-012: Two processes creating plans at once took the same plan id
- **File**: `automation/tessallite_bot/coordinator.py` (`_create_plan`, `_new_plan_id`)
- **Description**: the id was counted before the planner ran (minutes) and inserted afterwards. Found in the live runs: two CLI runs both took `L-20261025-003`; the second crashed on the unique constraint after overwriting the first plan's workplan file, so the first plan's agent received the other plan's text (it refused to write, correctly).
- **Resolution**: the id is reserved by inserting the plan row (state PLANNING) before planning, retrying on a clash; a failed interpretation marks the row FAILED. Guard: `tests/test_fleet.py::TestPlanIdsAcrossProcesses`.

### ISSUE-013: A job that finished between two checks was marked FAILED
- **File**: `automation/tessallite_bot/coordinator.py` (`_collect_results`)
- **Description**: the coordinator looked for the result, then checked whether the worker was alive. A worker that wrote its result and exited between the two checks was recorded as "gone and produced no result file". Found as an intermittent failure of the SSH dispatch test.
- **Resolution**: when the worker is gone, the result is looked for once more before the job is failed. Guard: `tests/test_fleet.py::TestSshDispatch` (stable over repeated runs).

### ISSUE-016: Concurrent jobs in one checkout blamed each other's branch changes
- **File**: `automation/tessallite_bot/coordinator.py` (`_lock_path`), `automation/tessallite_bot/fleet.py`
- **Description**: introduced during this work and found in the live runs. With `max_jobs > 1` and a worktree per job, two jobs could run in the same repository checkout; the worker's branch evidence covers the whole repository, so a read-only job was BLOCKED because a parallel writing job moved its own branch.
- **Resolution**: one job at a time per checkout (machine, repository), enforced by the worker lock and by placement; different repositories on one machine still run in parallel. Guard: `tests/test_fleet.py::TestPlacement::test_one_job_at_a_time_per_checkout_even_below_the_limit`.

### ISSUE-011: Tests depended on the host's default Git branch name
- **File**: `automation/tessallite_bot/tests/test_orchestrator.py` (`_make_repo`)
- **Description**: `git init` used `init.defaultBranch`; with `main` as the default, writing-job tests would meet the protected-branch rule instead of the behaviour they test.
- **Resolution**: test repositories are created on `master` explicitly.

## Resolved earlier

### ISSUE-001: SQLite thread affinity in asynchronous web frameworks
- **File**: `automation/tessallite_bot/coordinator.py` (`_init_state`)
- **Description**: SQLite connections created without `check_same_thread=False` raised `sqlite3.ProgrammingError` when used from FastAPI worker threads.
- **Resolution**: the connection is opened with `check_same_thread=False`; access is serialised by the coordinator's lock.

### ISSUE-002: Remote machine agent probe path resolution
- **File**: `automation/tessallite_bot/web/routes_system.py` (`_probe_machine`)
- **Description**: the probe used `which <command>`, which fails for agent commands given as paths.
- **Resolution**: the probe evaluates `(command -v <target> || test -x <target>)`.
