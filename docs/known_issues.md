# Known issues

## OPEN: jobs on a Windows host (WSL) die when the SSH session ends

- Found 2026-10-26 on ALEX, the first job ever sent there (P-20261026-010, Hagras fixing
  `issue-group-20-DEMO-DEPLOY`): the worker started, left an empty `agent.log` and was gone
  8 seconds later ("the worker process is gone and produced no result file").
- Reproduced: `nohup setsid sleep 120 &` started through `remote_command_for("windows-wsl", ...)`
  (`automation/tessallite_bot/coordinator.py`) is gone once the SSH session closes. WSL stops
  the session's processes when the `bash` it started for SSH exits; `setsid` does not keep it.
- Effect: every job routed to a `remote_shell = "windows-wsl"` machine fails and uses one of
  the branch's three attempts.
- Mitigation in place: `[machines.alex] enabled = false` in the live configuration (backup
  `config_20261026_061135_231349_machines-alex.toml`); the fixer rota skips Bots on a
  disabled machine.
- Root-cause fix (needs the owner, because ALEX also hosts the investor demo): start the
  worker so it outlives the SSH session, for example through systemd in WSL
  (`systemd-run --user`) or a WSL instance kept alive, then prove it with the same probe
  and switch the machine back on.

## FIXED: Codex on Cleo could not start its sandbox

- Found 2026-10-26 (P-20261026-011, Faza3): `bwrap: Can't bind mount ... /tmp/model-service-test-env.eTCuL0`.
  Cleo's `~/.codex/config.toml` listed that deleted scratch folder in
  `[sandbox_workspace_write] writable_roots`, so every Codex command failed before running.
- Fixed: the stale entry removed (backup next to the file); `codex exec` on Cleo runs a shell
  command again. linuxOX has no such entry.

## FIXED: Codex fixers could never commit inside Codex's sandbox

- Found 2026-10-26: every Codex fix on Cleo reported `git pull` failing on a read-only
  `.git/worktrees/<job>/FETCH_HEAD`. Codex's `workspace-write` sandbox keeps every `.git`
  folder read-only; `--add-dir <checkout>/.git` does not lift it (tested on Cleo).
- Fixed on the owner's decision: `[agents.codex.sandbox_by_mode] code` and `main-write` are
  `danger-full-access`, as on Oracle VM 1. Each fix still runs in its own worktree and the
  worker still blocks pushes to protected branches. Proved: `codex exec -s danger-full-access`
  fetches inside a worktree on Cleo.
- Six branches blocked by this were re-enrolled through `loop_enrol.enrol`.

## OPEN: a Bot model name is not checked against its harness

- Found 2026-10-26: Hazal20m was saved through Elkabeer as `GPT-6.1-Sol`; Codex refused it
  ("model is not supported"), and every fix by that Bot failed. Corrected to `gpt-6.1-sol`.
- `config_sections.model_value` accepts any well-formed name. The model action should try the
  name with the Bot's harness before saving, or refuse it with the harness's own message.

## FIXED: the bot service on linuxOX ran an old Codex

- Found 2026-10-26: Hazal20m's fixes failed with "The 'gpt-6.1-sol' model is not supported"
  although `codex` in a shell accepted it. The service's PATH finds `~/.npm-global/bin/codex`
  first, which was 0.153.2; the shell finds `~/.local/bin/codex` 0.164.0.
- Fixed: the user npm copy was removed (`npm uninstall -g @openai/codex`); the service now finds
  the self-updating standalone `~/.local/bin/codex` (0.164.0), the same one the shell uses.
  A system copy (`/usr/lib/node_modules/@openai/codex`, 0.118.0) remains; it needs sudo to
  remove and is not on the service's path before `~/.local/bin`.

## OPEN: a provider capacity or rate-limit error throws away the fixer's work

- Found 2026-10-26 (P-20261026-036, Faza3 on Cleo, `issue-group-13-EVIDENCE`): after 13 minutes
  and about 190k tokens Codex stopped with `Selected model is at capacity`; P-20261026-039
  stopped with `429 Too Many Requests`. Both counted as a normal failed attempt
  (`loop_driver._retry_or_fail`, 1 of 3).
- The worktree kept 11 modified files, uncommitted. The next attempt runs in a new worktree from
  the remote tip (`worker._free_branch` detaches the old one), so the work is lost.
- Root-cause fix: classify provider errors (capacity, 429, usage limit) in the worker result as
  transient; the loop should not count them toward `max_attempts`, should back off longer, and
  should give the next attempt the previous worktree (or resume the agent session) instead of
  starting over.

## OPEN: a fixer's detached child processes outlive the job

- Found 2026-10-26 (P-20261026-036 on Cleo): the agent started test gates with
  `start_new_session=True` (`scratch/faza3/run-gate.sh`). After the agent exited they kept
  running with two `docker run` containers and two `tessallite-ci-pg-*` Postgres containers,
  next to the following job on a `max_jobs = 1` host. Removed by hand.
- `worker.py` waits only for the agent process. Root-cause fix: mark every process the job
  starts (an environment variable such as the job id, or a `systemd-run --user --scope`
  unit) and stop all of them, and containers labelled with the job, when the job ends.
- Related: the Bot scratch folder (`worktrees/bots/<bot>/scratch`) is shared by every job of
  that Bot and is never cleaned.

## OPEN: GPT reviews on Oracle VM 1 are not reliable yet

- Found 2026-10-26 on the sample integration review (run 4, `sample-loop-integration`):
  1. P-20261026-011: the report arrived as one line (399 bytes, `Deep-review findings.md`): the
     answer's line breaks were lost when the page text was read in Elkabeer, so the bot found no
     separate `REVIEW_SEVERITIES` line. linuxOX reads the same kind of answer with line breaks.
  2. P-20261026-012/013: `Could not select model 'latest' with effort 'max'`: the ChatGPT menu
     listed GPT-6 but clicking it left GPT-5.6 Sol selected (`select_model: the model did not change`).
- Effect: the run stopped as blocked after three attempts. The first branch's two reviews worked.
- Next: compare the chatgpt-cli version and its answer extraction in Elkabeer with linuxOX's;
  find why the model choice does not take in the headless page.
