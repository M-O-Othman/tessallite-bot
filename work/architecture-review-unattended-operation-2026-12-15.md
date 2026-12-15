# Tessallite Bot review and recommendations for unattended operation

# A Overall assessment

**Tessallite Bot has substantial accumulated structural debt.** The owner is doing work the controller should do. A routine that stops can require someone to compare provider logs, branch history, task state and conversation cards before they know whether to wait, retry or decide. A simpler screen alone would hide that work.

Prioritize a single unattended workflow. An owner adds a branch, closes the browser and returns to a verified result, an explained wait with a scheduled next action, or a specific decision. Keep the current controller, task records and Git checks. Start with retry isolation and truthful escalation. A replacement frontend or scheduler would carry the same ambiguity forward.

Reviewed 15 December 2026 on main at `15c0416`. The recent window covers 100 commits from `ee7d983` on 27 November through 15 December. Package references below are relative to `automation/tessallite_bot/`.

# B Architecture and responsibility map

The intended split is sound. The Chief proposes, code validates and acts, and the conversation records progress. See `docs/architecture/solution-architecture.md:16–27` and `work/team-experience-plan.md:7–23`. Several operating decisions have drifted across that boundary.

| Decision | Current sources | Recommended owner |
| --- | --- | --- |
| Can a job run again? | Provider text, machine limit file, run timer and scheduler | Scheduler using evidence from one attempt |
| Does the owner need to act? | Paused state, question cards, board, bell and watch | Run status joined to a live action |
| Did a fix include its required base? | Prompt and agent execution | Git checks at collection |
| Is a project ready? | Configuration loader, optional probes, deployment instructions | Setup check for the selected routine |
| What should the browser load? | Full operations summary and independent refresh triggers | A small current status response with detail on demand |

# C What the history shows

**Recovery has improved, but several fixes address one symptom at a time.** On 14 December, `6f93751` recognized another provider message. The incident log records a different failure where one provider inherited another’s reset and an operator removed the record by hand. On 15 December, `f83a376` repaired lost queue entries and `2ddaaac` improved merge recovery and timeout cleanup. Preserve those changes. They address real failure modes.

**The interface keeps compensating for uncertain status.** The last 100 commits begin with a missed question in Needs you (`ee7d983`). Later changes corrected cancelled tasks (`84c11aa`), missing lanes (`8ebe654`), waiting states (`7776a9d`) and tests displayed as a GPT review (`ba111df`). Each display can be locally reasonable while the owner still has to reconcile them.

**The cost is visible in recorded incidents.** Eight failed lanes held 172 queued lanes for two days before a queue fix. A later record describes 52 lanes stopped by an unrecognized provider message. These are historical examples, not current failure rates. See `docs/known_issues.md:187–198,2591–2606`.

# D Findings and occurrence inventory

## SA-01 Isolate retries by provider and attempt

**Critical operational impact. High confidence. Consolidate.** A single eligible recheck can remove unrelated waits. The scheduler calls the challenge on a pass, drops old machine and harness records, then calls `clear_holds` without filters. That removes the timer from every held queued run. Other eligibility rules can still prevent dispatch. The configured hourly recheck is intentional and explains a plausible mechanism for hourly retries, although the exact affected jobs require event correlation.

See `loop_driver.py:80,500–540`, `harness_limits.py:101–117`, `scenario_runs.py:587–604`, `data/loop_prompts.toml:100–108` and `docs/known_issues.md:275–282`. The test at `tests/test_harness_limits.py:201–234` keeps a newer limit record but exercises only one held run.

The evidence can also be wrong before scheduling. Agent output appends to a shared file. After a failure, the Chief reads the entire file for a recognized refusal. A later ordinary error can inherit an earlier provider’s refusal. See `agents.py:134–142`, `planner.py:528–542`, `chief_merge.py:384`, `harness_limits.py:187–208` and the manual recovery at `docs/known_issues.md:225–237`. The duration parser also expects “quota” for one reset format at `loop_adapters.py:873,903`.

Give each attempt its own result and log range. Record which provider and machine blocked each run, the known reset and the next permitted check. Let one eligible job test recovery for that resource. Retain fallback to an available alternative and explicit owner overrides. Remove the automatic global release. Prove with two unrelated holds, a restart and a fallback that fails for a different reason. Only the eligible job should run and the second failure must preserve its own cause.

## SA-02 Make owner attention actionable

**High impact. High confidence. Consolidate.** The task board promises a question for every paused run. The workspace labels a paused attention entry “Needs you” and can fall back to history when no card exists. The watch has its own age rule. A real question and a failed automated step therefore compete for the same attention.

See `task_board.py:132–137`, `web/static/workspace.js:147,185–195,210–232`, `watch.py:71–72`, `scenario_runs.py:371,498` and `docs/known_issues.md:212–224`. Existing card matching in `loop_questions.py:140–153,304–313` provides a starting point.

Have the server return the reason, responsible party, next action, next check and matching decision or approval ID. Use it in chat, watch, board, fleet and bell. Preserve technical failures as visible incidents. Reserve “Needs you” for an executable action. A provider outage should show a wait or a specific recovery action. One real decision should appear once, open the correct card and clear everywhere after an answer.

## SA-03 Verify the integration base before spending another cycle

**High impact. High confidence in the missing check. Relocate.** On 15 December, 56 of 58 lanes had older fork dates and five went back for a test already addressed on integration. Fork age alone does not establish failure. The latest commit instructs lane fixers to merge current integration first. The regression check verifies the prompt. Collection verifies that the pushed tip advanced, retains the reviewed commit and agrees with the worker result. Those safeguards do not prove that it contains the required integration commit.

See `docs/known_issues.md:1–13`, `loop_adapters.py:541–548,783–805`, `data/loop_prompts.toml:1045–1056`, `tests/test_loop.py:793–801` and `loop_git.py:124–125`. Live confirmation remains open.

Record the required integration SHA at dispatch for applicable fixes. Verify ancestry before accepting the result for wider testing. Preserve the pushed work on a mismatch and route it to synchronization with the exact missing SHA. Keep conflict judgment with the fixer. Test an omitted merge, a valid merge while integration advances again, and the existing owner-change and integration exemptions. Never chase a moving tip during one attempt.

## SA-04 Separate first success from administration

**High impact. High confidence in workflow complexity. Simplify.** The quick start asks for a copied example and manual edits. The web command already opens a local wizard when configuration is unusable. The settings definition has 19 pages across six areas. The wizard reuses five steps plus review. Connection testing is optional, and the loader can return success with warnings about machines without checkouts or disabled machines. A saved file is weak evidence that the intended routine can run.

See `README.md:55–67`, `cli.py:180–192`, `data/settings_pages.toml:28–53`, `web/static/setup-wizard.js:16,160–189` and `setup.py:236–271`. Keep the shared form definitions, backups and stale-save protection from `89b83e1`.

Lead with one supported route. Choose a repository and target, detect available workers, select a compatible preset and run a read-only rehearsal. Show what is missing beside the relevant field. Keep incomplete drafts savable while distinguishing saved, verified and enabled. Require explicit activation. Prove a clean install reaches a sample review without editing TOML, and a missing checkout gives one precise correction. Preserve existing custom configurations.

## SA-05 Make the home screen answer three questions cheaply

**High impact. High confidence in the mechanism. Simplify.** What needs my decision? What is progressing or waiting? What finished and with what evidence? Keep the conversation and a short list answering these questions. Open fleet, flowchart, full queue, historical failures and routine editing on demand. Preserve immediate access to all active lanes, approvals, pause and stop. Validate this layout with the owner before changing the current visibility contract.

The browser refreshes operations and routines, redraws the fleet and schedules another refresh five seconds after completion. Fresh chat entries can trigger another refresh. The server reads all jobs before project filtering and walks historical job events under the coordinator lock. The return limit for events does not bound that work. See `web/static/chat.js:176–199`, `web/static/workspace.js:413–466`, `web/routes_operations.py:15–33` and `operations.py:73–101,361–379`.

Commit `2e20ae6` already cut recorded warm reads to roughly 1.1 seconds on a historical database copy, and the client skips some unchanged sections. Keep those improvements. See `docs/known_issues.md:2660–2685`. Coalesce concurrent refresh requests, discard stale project responses as chat already does, and query current work by project. Fetch history separately. With fixed active work and ten times the archived history, compare rows read, lock time and save latency. Require no full history scan on idle refresh, one outstanding refresh per view and no stale project display.

## SA-06 Reduce manual fleet setup

**Medium impact. High confidence for the VM deployment. Consolidate.** Adding one VM worker involves Compose, an SSH host list, a shell array, harness sign-in, machine and operator settings, then a probe. Setup can also start deployment services and request a controller restart. This is specific to the VM fleet and does not explain every local setup problem.

See `deploy/oracle-vm1/README.md:491–503`, `deploy/oracle-vm1/ssh-team.conf:4` and `deploy/oracle-vm1/setup.sh:34,188,348–369`. Use one inventory for worker names, validate generated or existing references before changes, and distinguish initial provisioning from an ordinary update. Keep interactive sign-in explicit. A second unchanged run should show no pending changes. Adding one worker should identify only that worker and any genuine shared dependency.

# E What to keep

Keep the event history, durable queue, existing Git ancestry checks, saved work, explicit approvals, shared settings loader and separate lane and integration reviews. The latter distinction stopped reviews chasing unrelated changes (`db00032`, `docs/known_issues.md:249–262`). Keep plain browser modules until measured evidence warrants replacement. No evidence here justifies replacing the database or adding another monitoring service.

# F Recommended delivery order

1. **Measure intervention first.** For one representative batch, count manual requeues, manual state edits, repeated attempts without changed evidence, and owner alerts without actions. Separate genuine decisions from recovery work. Record elapsed time from enrollment to verified completion.
2. **Repair recovery and escalation together.** Implement SA-01 and SA-02 in the existing controller. Replay a provider outage, a fallback failure and a restart with the browser closed. Require zero manual state edits, no unrelated releases and one actionable notification per unresolved decision.
3. **Protect expensive work.** Add SA-03 before increasing concurrency. Track repeated test runs for the same commit, test selection and environment. Keep explicit reruns for new evidence or suspected intermittent failures.
4. **Simplify the owner experience.** Apply SA-04 and SA-05 using the verified statuses. Test a new installation and a busy existing project. Measure time to first successful review and whether an owner can identify the next action without opening logs.
5. **Separate fleet administration.** Apply SA-06 to the VM deployment. Pilot with one worker before widening rollout. Preserve the current configuration and compare old and new status results before retiring existing paths.

# G Decisions and uncertainties

**Owner choices before implementation.** Keep an hourly recovery check or honor explicit reset times without early probes. The recommended compromise is one scoped check per eligible resource. Choose whether the full fleet must remain visible by default or can open from a compact summary. Choose the first supported setup profile based on who installs it most often. A single-project rehearsal is the smallest useful starting point.

**What remains unproven.** Correlate challenge events with actual dispatches to attribute individual hourly retries. Check post-change lane ancestry before closing the stale-base incident. Observe a clean installation before assigning a failure rate. Replay current data before estimating performance savings. The intermittent conversation test recorded at `docs/known_issues.md:177–186` remains a separate verification concern.

# H Coverage and verification

Repository `tessallite-bot`, local main at `15c0416b196fc2fa81f328dfa92dc4b83faab8c8`. Initial `git status -sb` was clean. `git log -100 --format=%s` supplied 100 subjects. `git log -1 --skip=99 --format='%h %ad' --date=short` established the start date. `git show --stat -1` confirmed the latest change. `rg -n '^\[\[pages\]\]' automation/tessallite_bot/data/settings_pages.toml | wc -l` returned 19. `git diff --check` produced no tracked diff warnings.

Static review of the repository structure, current plan, architecture guidance, incident records, selected history, setup, deployment, scheduler, Git collection, browser refresh, status and related tests. Source references identify sampled paths. No live fleet access, browser usability session, installation, deployment, full test run or independent timing benchmark. Historical measurements are from the repository. No production changes, commits or pushes.
