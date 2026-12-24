## FIXED (2026-12-24): a test stack could not load its demo tenant with the shared settings

`test-stack up` stopped at the demo load (Bug-15307 in the product's Issue Hub): the product loads
the demo only through a dedicated database role, and `/srv/agents-shared/test-stack-secrets.env` on
VM 1 did not name it. Fix: `TESSALLITE_DEMO_SOURCE_DSN` was added there for the role
`tessallite_demo_reseed`; the product's `fast-deploy.sh` creates the role from it. No code changed.

## FIXED (2026-12-24): a test stack's smoke check used an old demo administrator password

`test-stack up` ended at 7 of 10 (Bug-15330 in the product's Issue Hub): every load of the demo
tenant makes a new administrator password, but `tessallite/.env` still held the one from the shared
secrets, so the demo sign-in, the query and the signed-in XMLA check were refused.
Fix: the `seed` step of `deploy/oracle-vm1/test-stack` takes the new sign-in from the product's
one-time handoff (`deploy/demo-tenant/demo_credentials.py`) and writes it to `tessallite/.env`
(0600, ignored by git) as `DEMO_TENANT_EMAIL` and `DEMO_TENANT_PASSWORD`, which the smoke check and
the tests read. It is never printed.

## FIXED (2026-12-22): the Chief of Staff answered questions in the owner's name; lanes could be dropped

The hourly watch reports a lane that waited 60 minutes for the owner. The Chief then answered its card
with the owner's earlier words, and `loop_questions` recorded every such answer as the owner's: 20
answers between 23 Nov and 22 Dec (#70-73, 78, 79, 132, 143, 285, 386-390, 399, 401, 403, 405, 407,
411). Every prompt then carried them as owner decisions, and #132 was used as approval to change a
protected engine. Separately, a stopped lane's card offered only "go on" or "remove", so five lanes
left the queue with every other fix they carried (#300, #304, #309, #311, #318).
Fix (owner, 22 Dec): the Chief answers on its own only from the constitution, the ways of work or the
owner's recorded answers, names the source, and software marks the answer as the Chief's, in the chat
and the ledger (`chief_actions._from_the_rules`); with no source, for a merge's card, or after two in
a row on one lane (`chief_answers_in_a_row`) the question stays with the owner. A lane is never
dropped: it goes to the end of the queue (`change_requests.lane_to_end`, `run_to_end`,
`loop_yield.to_end`).
Tests in `tests/test_conversation.py`, `tests/test_chief_case.py`, `tests/test_work_order.py`.

## FIXED (2026-12-22): nothing landed on the integration branch for five days

The batch landed only when no lane was queued, merging or waiting for the owner at the merge step
(owner, 24 Nov: the whole batch waits). With lanes always queued, and M27-14 waiting for the owner,
that never came: the last landing was on 17 Dec. Owner, 22 Dec: land after each merge stage.
Fix: `batch_branch.should_land` waits only for a running merge; `loop_driver._merge_allowed` starts
no new stage while the batch can land (`_can_land`), so the landing comes first. During an
integration review lanes go on joining the batch.
Files: `batch_branch.py`, `loop_driver.py`; tests in `tests/test_merge_batch.py`.

## FIXED (2026-12-22): merges refused lanes that broke nothing, and failure reports were cut short

A merge's whole suites run together since 21 Dec. When one service passed every test but took over
the project's 900 s budget, and another had failures the batch branch has too, the lane was refused:
the run was not "over time only" (tests failed) and not "older only" (the service over time named no
failing test). M04-02 (model-service 940 s) and M12-05 (922 s) hit it. Also, a failed run's report
held each job's last 80 lines and did not say which failures the base has too, so lanes went back to
a fixer to recover logs and compare; and a stage took every waiting lane, so finished lanes of a
25-lane stage were not counted as merged for a day.
Fix: `lane-tests` checks each job of a combined run on its own, and one that only ran over the
budget, within the machine's limit, has passed. A failed run lists the branch's own failures and
those the base has too, shows the branch's own in full, and keeps the complete log
(`/shared/work/<host>/test-logs`, 7 days). A merge stage takes at most `merge_stage_lanes` (8) lanes.
Files: `deploy/oracle-vm1/lane-tests`, `loop_driver.py`, `data/loop_prompts.toml`; tests in
`tests/test_lane_tests.py`, `tests/test_loop.py`.

## FIXED (2026-12-21): "Send back" on a merge card left the branch waiting with no card to answer

M27-14 changed owner documents and its merge card offered undo, allow and send back. On 20 Dec
the owner pressed "Send back"; `chief_front.decide` resolved the card at once and the Chief asked
for the change in the next message. The next message was about something else, so the run stayed
PAUSED at `merge_into_integration` with its `merge_question` and no open card: nothing on any page
to answer, and the lane did not move for a day. The root cause: a choice that needs the owner's
words closed the card before the words came, and the pending state lived only in the chat.
Fix: an option marked `keeps_open` (every `merge_change` option, set in `merge_owner._decide`) does
not resolve its card when pressed; the card is answered when the change goes to a fixer
(`request_change`). `merge_owner.reshow_cards`, called on every loop pass, posts a waiting merge's
newest card again, word for word, when it has no open card, whatever closed it; M27-14's card
returns at the next restart.
Files: `conversation.py`, `merge_owner.py`, `loop_driver.py`, `data/loop_prompts.toml`; test in
`tests/test_merge_batch.py`.

## FIXED (2026-12-21): a merge's whole suites ran one after another, and its base checks waited behind fixers

In the merge stage of 21 Dec each lane took about 70 minutes: `lane-tests` ran each changed
service's whole suite in turn, each on one test slot (lane 317: 589 + 984 + 1028 + 220 + 137 +
435 s), while the other slots served fixers. A failure was then checked on the base in a work tree
in the merge's scratch folder (`merge-scratch-suites-<hex>`), which `test-slot` did not count as a
merge's folder, so that check waited in line behind the fixers' runs (20 minutes and more on
21 Dec, behind a fixer's full gate). Every lane ready to merge waited for both.
Fix: `test-slot` has one rule for a merge's folders (`is_merge_folder`: the stage folder or a
merge's scratch folder), used for merges first and asked by `lane-tests` through
`test-slot is-merge`. `lane-tests` runs a merge's two or more whole suites as one run of the CI
runner on the whole machine (`test-slot full`), whose own parallel run puts the service jobs side
by side in one work tree, as the full gate does, and reports each job's own result. The same
suites run with the same assertions. Fixers' suites still run one after another, each on a slot:
a run of the whole machine would leave slots idle for a fixer's one or two suites.
Files: `deploy/oracle-vm1/lane-tests`, `deploy/oracle-vm1/test-slot`; tests in
`tests/test_lane_tests.py` and `tests/test_test_queue.py`.

## FIXED (2026-12-21): a lane that dropped out of a merge stage waited for the whole stage to end

The merge stage of 21 Dec took the 25 lanes waiting at the merge step at 08:06 UTC. Each lane's
whole suites run one after another, so the stage runs for many hours. M05-01's suites failed at
08:26 and M16-03's at 11:27, but `chief_merge.attend_stage` returned every lane's outcome only
when the stage ended, and `loop_driver._run_stage` applied them then: lanes with failed suites
waited all day before reaching a fixer, and so did lanes waiting for the owner or for a retry.
Fix: `attend_stage` takes `on_decided(task, outcome)` and calls it as soon as a lane leaves the
stage unpushed (suites failed or could not run, owner decision, branch moved, nothing recorded to
merge, the batch branch moved under the push). `_run_stage` applies that outcome at once and
never a second time when the stage ends. Pushed lanes still wait for the stage gate. A lane
released this way cannot start a second stage meanwhile: the stage's lanes fill the merge
capacity (`[capacity] chief_merge = 1`) until it ends.
Files: `automation/tessallite_bot/chief_merge.py`, `automation/tessallite_bot/loop_driver.py`.
Guard: `test_chief_merge.TestMergeStage.test_a_lane_whose_service_suites_fail_is_not_merged_and_the_next_lane_is`,
`test_a_lane_whose_branch_moved_drops_out_and_the_others_merge`,
`test_loop.TestDriverFlow.test_a_lane_that_drops_out_of_a_merge_stage_moves_on_before_the_stage_ends`.

## FIXED (2026-12-21): finished plans' folders were never removed and filled VM 1's disk

Nothing removed a plan's folder on the controller (`plans/<plan>`: instructions, logs, reviews,
saved work) or a job's folder on a machine (`jobs/<plan>/<job>`). By 21 Dec VM 1 had 8,690 plan
folders from 26 Oct on and 4.3 GB free, below the 7 GB the VM 1 test machine needs
(`DEPLOY_MIN_FREE_GB`), so every narrow test run went to cleo and queued there. At the owner's
request, 6,142 finished plans' folders unchanged for 7 days (4.07 GB) were removed by hand; 8.5 GB
are free now and narrow runs go to the VM 1 test machine again.
Fix: once a day the controller removes every finished plan's folder in which nothing changed for
`[worker] folder_retention_days` (7) days (`plan_retention.sweep`, from the dispatch tick), and
each machine removes its job folders by the same rule at its next job (`worker.execute_job`).
Both use `job_sweep.sweep_old_folders`, which touches only folders named as plan ids; a machine
sweeps only when its job runs in the controller's `jobs/<plan>/<job>` layout. A plan that has
not finished, a plan with a job not finished, and a plan named by a routine run that is not DONE
or SUPERSEDED keep their folder. 0 keeps every folder.
Files: `automation/tessallite_bot/plan_retention.py`, `automation/tessallite_bot/job_sweep.py`,
`automation/tessallite_bot/worker.py`, `automation/tessallite_bot/coordinator.py`,
`automation/tessallite_bot/config.py`, `automation/tessallite_bot/config.example.toml`.
Guard: `test_job_carry.TestPlanFolderRetention`,
`test_job_carry.TestJobScratch.test_job_folders_unchanged_past_the_retention_go_at_the_next_job_once_a_day`.
Open: the other folders under the work folder (`owner-cards`, `fixer-questions`, `merge-saved`,
`merge-decisions`, `merge-suites`, `decisions`) also grow without limit; they are small today.

## OPEN (2026-12-21): when every provider is out of quota for days, lanes stop as failed instead of waiting

On 17 Dec, Claude (weekly limit until 21 Dec 07:00 UTC), Codex (until 21 Dec 23:35 UTC),
Antigravity (until 24 Dec) and DeepSeek (no credit) all refused on the same day. A refusal with a
reset time holds the run, but the holds kept returning to refusals: a refusal without a reset
time is retried `max_transient_attempts` (6) times 30 minutes apart, then counts as an
attempt, and an unrecognised one (DeepSeek's 402 until `109b87c`; a review harness answering
"Could not select model 'latest' with effort 'extra-high'") counts at once. Between 06:00 and 14:00,
62 lanes stopped (25 at merge, 19 at fix, 18 at review), and the loop had no work from 17 Dec 17:12
until the owner's answers on 20 Dec 05:32. `scenario_runs.resume` restarts a stopped run at its
step only when it holds saved work (27 of the 62); the others could only restart from review.
On 21 Dec, at the owner's request, all 62 went back to the queue at their own step with fresh
attempts (same update as `resume`, by hand).
Open: whether a lane whose step failed only on provider refusals should wait for a free harness
instead of stopping, and whether `resume` should restart such a run at its step without saved work.

## FIXED (2026-12-16): a failed Chief call at a merge stage's gate sent every lane of the stage back

The merge stage of 16 Dec (14 lanes, 15:47 to 22:49) pushed M10-06 into the batch branch at 16:18
and ran the whole suites of five more lanes; M18-07 and M16-03 failed theirs (Bug-18838,
Bug-18854). The Chief's calls then failed with DeepSeek's `402 Insufficient Balance` (above), not
yet a provider limit. The per-lane failures were handled, but the gate's failed call raised a
`ConfigError` out of `chief_merge.attend_stage`; `loop_driver._run_stage` read that as "the stage
could not start" and returned all 14 lanes to the merge step at attempt 1 of 3: the pushed lane,
the two failed verdicts and seven hours of suites were lost. A provider limit at the same point
kept only the pushed lanes and dropped the failed verdicts too.
Fix: a provider limit or a failed Chief call during a stage keeps the outcome of every lane decided
so far (pushed lanes stay merged and carry `stage_gate_problem`: the gate did not complete; lanes
whose suites failed go to their fixers); only the undecided lanes wait.
File: `automation/tessallite_bot/chief_merge.py`.
Guard: `test_chief_merge.TestMergeStage.test_a_failed_gate_call_keeps_every_lane_already_decided`,
`test_each_lane_is_pushed_before_the_next_and_a_limit_keeps_the_pushed_ones`.

## FIXED (2026-12-16): pi's DeepSeek account ran out of credit and the Chief of Staff kept calling pi

From about 22:25 on 16 Dec every pi call ended with `402 Insufficient Balance`: the Chief of Staff's
assessments and merge calls, Hadeya's build jobs and pi fixes. The provider-limit patterns
(`transient_agent_errors`) had no entry for it, so each refusal counted as an ordinary failure: it
used up one of the lane's attempts (19 jobs failed in 15 minutes, two assessments reached attempt 2
of 3), and pi was never recorded as limited, so the Chief never moved to `[planner]
fallback_agents` (codex, then claude).
Fix: `402 insufficient balance` is a provider-limit pattern, so the refusal holds pi on that machine
(no reset time is given: `provider_limit_hold_seconds`, then the hourly recheck) and the Chief's
calls and Bots' fixes go to their next harness. Until the service restarts onto this commit, pi was
recorded as limited by hand with `harness_limits.note` on the controller, hadeya and hazal2om for
12 hours; a successful recheck lifts it once the account has credit again.
File: `automation/tessallite_bot/data/loop_prompts.toml`.
Guard: `test_harness_limits.TestAntigravityRefusals.test_a_deepseek_account_without_credit_is_a_provider_limit`.

## FIXED (2026-12-15): a test-queue test reached the host's own Docker and timed out on a busy machine

`test_test_queue.TestQueue.test_stopping_the_wrapper_stops_its_command_and_frees_the_slot` waits 10
seconds for a stopped wrapper to exit. On a stop, test-slot looks for the run's containers
(`stop_containers`: `docker ps`, then `docker inspect` of each). The tests turned cleo off but left
the host's Docker reachable, so on 15 Dec, with 18 product test containers running on the
development PC, that scan took 9 to 10 seconds and the test failed on unchanged main too.
Fix: the tests point the local Docker at a missing socket as well (`DOCKER_HOST`, no
`DOCKER_CONTEXT`); the tests that need Docker already use a fake one on PATH. The test can no longer
remove a real container of the machine that runs it.
File: `automation/tessallite_bot/tests/test_test_queue.py`.

## FIXED (2026-12-15): a lane's merge broke a whole service's suite and every later lane failed

On 14 Dec the merges of M01-03, M01-04 and M01-09 landed in integration-work (batch cb358f40a).
Each merge ran only the focused tests of its files, and the stage gate ran focused tests too
(owner, 11 Dec: no full gate in a merge). Together they broke 57 query-router tests (Bug-18538 and
others). From then on every lane whose tests ran query-router failed on them: 51 lanes went back to
fixers 86 times in two days for failures that were not theirs.
Fix (owner, 15 Dec 2026: "Whole suite per changed service"): before a merged lane is pushed,
`chief_merge._merge_suites` runs the whole suite of each service the lane changes
(`merge_suite_paths` in `data/loop_prompts.toml`) through lane-tests, with `BASE` the tip it merged
into, so a failure the tip has too does not count. A failing lane is dropped from the stage and
goes to `fix_branch` with the failure registered as its report (`merge_suites_finding`); a run
that cannot happen leaves it unmerged. Files: `automation/tessallite_bot/chief_merge.py`,
`automation/tessallite_bot/loop_adapters.py`, `automation/tessallite_bot/loop_driver.py`,
`automation/tessallite_bot/data/loop_prompts.toml`.
Guard: `test_chief_merge.TestMergeStage.test_a_lane_whose_service_suites_fail_is_not_merged_and_the_next_lane_is`,
`test_a_lane_whose_suites_cannot_run_is_not_merged`,
`test_merge_batch.TestMergeSuites.test_a_merge_whose_suites_fail_is_not_merged_and_its_failure_goes_to_a_fixer`.

## FIXED (2026-12-16): VM 1 stays below DEPLOY_MIN_FREE_GB without old test images; narrow runs still go to cleo

After the image clean-up (below) was installed, a run on Deploy removed the one replaced image left
and freed 0.3 GB: VM 1 went from 8.8 to 9.1 GB free, still under `DEPLOY_MIN_FREE_GB` (10), so
fixers' and merges' narrow runs still queue on cleo behind full gates. The test images are no
longer the cause: Deploy's images share most layers and total 5.8 GB (9.6 GB for all of Deploy's
Docker). The 83 GB disk holds the bots' homes (30 GB; Elkabeer 13.3 GB, of which job records under
`.local/share/tessallite-bot`: plans 4.6 GB, local-jobs 1.3 GB, test-jobs 1.5 GB), the host's
container images (7.8 GB) and the shared work folders (14 GB). Job records older than 7 days come to
1.2 GB. VM 1's size stays as it is (owner, 16 Dec 2026).
Fix (owner, 16 Dec 2026: "Lower minimum to 7 GB"): `DEPLOY_MIN_FREE_GB=7` in
`deploy/oracle-vm1/test-slot.env`. Replaced test images go after every run, so a run on Deploy
adds at most one new image's own layers and its test containers. Job records were kept.

## FIXED (2026-12-16): test-slot stopped silently without its settings file, and its tests read the live one

`setting()` in `deploy/oracle-vm1/test-slot` returned the failed file check when `test-slot.env`
was absent, and `set -e` ended the script with status 1 and no message at the first setting read,
although every setting has a default. The queue tests read the repository's live `test-slot.env`
(`NARROW_ON_DEPLOY=1`, `DEPLOY_MIN_FREE_GB=10`), so where a narrow run went depended on the free
disk of the machine running them: `test_cleo_has_its_own_queue_and_a_run_falls_back_when_it_is_off`
expected cleo only because the development PC had less than 10 GB free. Fix: an absent settings
file means the defaults; the tests point `TEST_SLOT_SETTINGS` at a file that does not exist and set
routing explicitly.
Files: `deploy/oracle-vm1/test-slot`, `automation/tessallite_bot/tests/test_test_queue.py`.

## FIXED (2026-12-16): test images refill VM 1's disk within hours, and narrow runs fall back to cleo

Since 15 Dec the Deploy machine also runs fixers' and merges' narrow runs (NARROW_ON_DEPLOY). Each
run whose dependencies changed builds a new CI image (1.4 to 2.2 GB); `deploy-clean` removes unused
images only once a day and only when more than a day old. On 15 Dec VM 1 went from 12 GB free at
17:00 to 8 GB at 18:15 (four images built in that hour); below DEPLOY_MIN_FREE_GB (10) every narrow
run went back to cleo and the merge's test run (stage-7a3db484) waited 10 minutes behind four
lane-test runs. Removing the three images newer ones replaced gave back only 2 GB (shared layers).
Files: `deploy/oracle-vm1/deploy-clean`, `deploy/oracle-vm1/deploy-start.sh`,
`deploy/oracle-vm1/test-slot.env`. On 16 Dec twelve such images left 8 GB free again and every
narrow run queued on cleo behind its full gates (merges took up to 7 hours).
Fix (owner, 16 Dec 2026: "ok , apply the fix , do not change the vm1 size"): the product's CI names each
image `tessallite-ci-<job>:<digest of its inputs>`, so an older image of a job is one a newer
digest replaced. `deploy-clean test-images` removes those whatever their age; each job keeps its
newest, an image a container uses stays, no other image is touched. The daily run includes the
step; test-slot runs it after every run on Deploy, and before a narrow run passes Deploy over for
want of disk (otherwise, once short, no run would reach Deploy to free it), each time only while
no other run holds a slot there, so no run is about to start a container from an image being
removed. VM 1's disk was not resized.
Files: `deploy/oracle-vm1/deploy-clean`, `deploy/oracle-vm1/test-slot`, `deploy/oracle-vm1/setup.sh`.
Guard: `test_test_queue.TestQueue.test_a_run_on_the_deploy_machine_keeps_each_jobs_newest_test_image`.

## OPEN (2026-12-15): a full run can take the test machine between two runs of one merge

"Merges first" (test-slot) holds only while a merge's run waits. A merge runs its tests one
after another, and in the gap between two of them no merge's run waits. On 15 Dec at 17:02 a
full lane-tests gate, waiting since 16:40, took every cleo slot in that gap: the merge's next
narrow run (17:01:56, stage-7a3db484) then waited for the whole gate (about 23 minutes).
File: `deploy/oracle-vm1/test-slot` (`take`, `first_waiting`). Not fixed: needs a hold that spans
a merge's runs, which is a change to the queue's order rules.

## FIXED (2026-12-15): fixes ran out of time while their tests waited in the test queue

On 15 Dec 8 fix jobs ran out of time (`agent timed out`). The worker gave each agent
`timeout_seconds` (two hours) of wall-clock time (`agents.run_agent`), and the time its tests
waited in the test queue counted too. That afternoon fixers' narrow runs waited behind a merge's
tests, lane tests and a full gate on cleo. VM 1's two test slots stood idle because its disk had
6.4 GB free, below `DEPLOY_MIN_FREE_GB` (10).
Fix: while test-slot waits it keeps a lock on `test-slot-waiting.<pid>` in the caller's git folder;
`worker._test_wait` reads it, and `agents.run_agent(paused=...)` moves the agent's end on by the
time spent waiting (`test_wait_seconds` in the result). VM 1 disk freed to 12 GB (stale test folders
from 27 Nov to 8 Dec, state backups older than the newest four, the Deploy build cache, and
Bots' job folders older than a week, whose results the controller keeps).
Guard: `test_a_fixs_time_limit_stands_still_while_its_tests_wait_in_the_queue` (fails on the old
code: exit 124).

## FIXED (2026-12-15): a fix moved to another harness could lose the earlier attempt's work

On 15 Dec the owner asked that a change of harness never drop the work done by the previous one.
Of 1,171 resumed fix attempts in December, 11 did not get the earlier attempt's work: the branch
had moved between the attempts, and `wip_carry.apply_resume` applied a patch only on the commit it
was made from, so the fixer was told to start from the branch as it was. Checked on the real
patches: two (36 and 25 files) applied as they were on the newer commit; four were already on the
branch; one (22 files, P-20261210-006) merged except three conflicting files. That one was then
lost for good: the next attempt, refused at once, saved a "work" patch holding only the seeded
decisions file, which replaced the run's `resume_from`.
Fix: `apply_resume` applies the patch where it still applies, otherwise merges it three ways onto
the new commit (`git apply --3way`, from the blobs the `--full-index` patch names), leaves a
conflict marked and unmerged for the fixer (`fix_resume_conflicts`), and puts the patch in the
job's scratch folder (`earlier-work.patch`, named in the prompt); `save_wip` leaves out a seeded
file the job did not change. Guard:
`test_a_fix_on_another_harness_keeps_the_earlier_work_after_the_branch_moved` (fails on the old code).

## FIXED (2026-12-15): lanes went back to fixers for failures integration-work had too

On 15 Dec lanes went round fix, test and fix again for hours on failures that fail the same way on
integration-work: `tests/test_complex_sql_split.py::...[cte]` (Bug-18539), 27 lint findings and
`src/api/queryErrorTypes.test.ts`. `lane-tests` turned any failure into the lane's HIGH finding
and the lane went to a fixer without a review; nothing compared it with the base (project rule: a
base-proven pre-existing failure does not become the lane's work).
Fix: `loop_adapters.start_tests` passes `BASE <merge base with the integration branch>`;
`deploy/oracle-vm1/lane-tests` runs each failing test (with its error type) or lint finding again
on that commit, narrow, and passes the run with `OLDER:` lines when every failure fails the same
way there; the review is told (`tests_older`). A failure in a test file the lane changed, in a
temporary test, or naming no test stays the lane's. Guards:
`test_a_failure_the_base_has_too_is_older_and_does_not_fail_the_lane`,
`test_lint_findings_the_base_has_too_are_older_wherever_the_lane_moved_their_lines`,
`test_the_test_run_knows_the_base_and_the_review_hears_of_failures_the_base_has_too`.
Limit: a full gate where one job fails only on the CI time budget and another on older failures
still fails the lane (the budget job names no failure to compare).

## FIXED (2026-12-15): stopping a test run on cleo did not stop its tests

On 15 Dec at 09:51 UTC the owner had lane M20-01's full gate stopped. test-slot received the stop and
signalled its command, but the gate went on starting jobs on cleo until its runner and nine CI
containers were removed by hand. Two causes:

- The runner form runs the command as the first process of the `tessbot-runner` container, and the
  first process of a container ignores TERM unless it handles it; `run-like-ci.sh` does not.
- The product's CI starts each job in a container of its own on the same Docker, beside the
  command and not under it, so no signal to the command or its processes reaches a job. A
  stopped run on the Deploy machine left its job containers running the same way.

Fix: `deploy/oracle-vm1/test-slot` names the runner container after its host name, and on a stop
(`stop_containers`) removes the runner, then every container of the run on the machine it ran on:
named after the runner's host name or on a network named after it, or created since the run began
with a folder of its work tree mounted (only for a work tree at least four folders deep). Networks
named after the runner go too. Guard: `test_stopping_a_runner_run_removes_its_containers_and_no_others`.

## OPEN (2026-12-15): a requested restart holds Chief decisions for as long as a merge waits for tests

`service drain --restart` waits for steps inside the service, and holds new ones meanwhile: Chief of
Staff decisions and merges (jobs keep starting, 22 Nov). A merge is such a step, and its tests wait
for cleo; on 15 Dec a merge's tests waited behind full gates, so from 09:27 the restart held every
Chief decision while reviews kept finishing, and the loop showed only GPT reviews. Workaround used:
withdraw the request and make it again when no merge runs (no process works in
`/shared/work/Elkabeer/merges/stage-*`).
That workaround stopped working the same evening: merges now run back to back. The four-lane merge
landed at 18:49:42 and the seven-lane one started at 18:50:02; a watcher that asked for the restart
only while no merge run was RUNNING (polling every 3 to 4 s) did not restart in that gap. Used
instead: ask for the restart while a merge runs (Chief decisions wait until it ends) and move the
checkout to the new code only after the old service exits, in the 5 s before `elkabeer-start.sh`
starts it again, so the old server never serves the new pages.

## OPEN (2026-12-15): lanes are tested on a base days behind the batch branch, so they fail on what it already fixed

Of the 58 lanes in the loop on 15 Dec at 09:05 UTC, 56 forked from integration-work on 10 to 13 Dec
(33 on 12 Dec); nothing brings a lane up to date with it (the fixer's first step pulls only its own
branch). Their tests after the push therefore run without fixes the batch branch took since: on
15 Dec five lanes (M14-04, M18-07, M15-02, M17-01, M17-04) were sent back for
`tests/test_query_rewriter.py`, whose tests integration-work aligned at 02:06 (cbe144c4f,
Bug-18518); M14-04 changes no query-router code. 23 of the 30 branch assessments since 00:00 sent
the lane back; about ten for test failures not shown to be the lane's. Stale lanes also make the
merges large (M11-03: 66 resolved files; three one-hour time-outs).
Fix (owner, 15 Dec 2026, option A): the fix prompt's first step merges the integration branch's
latest work into the lane before fixing (`fix_update` in `data/loop_prompts.toml`,
`loop_adapters.start_fix`). Stays OPEN until fixed lanes are seen to carry it.

## FIXED (2026-12-15): a merge's resolved files were lost when other lanes merged first, and a blocked merge could not resume

Lane M11-03's merge into the batch branch failed three times on 15 Dec (04:27, 05:38 and 08:33
UTC); the last two ran out of the one-hour limit while its tests waited for cleo behind a full test
run. Every attempt kept the files the Chief resolved (`chief_merge._keep_on_failure`, 66 files by
the third). Two faults put them at risk:

- The next attempt restored them only when the batch branch had not moved at all
  (`saved start_sha == merge.start`). A merge stage pushes after every lane, so a lane merged after
  another lost every saved file: after the 08:39 restart M11-03 and M11-01 (16 files) came third and
  second in a stage behind M17-03. Now a saved file is restored when the batch branch has not
  changed that file since it was saved (`chief_merge._still_valid`, `loop_git.unchanged_since`); a
  file another lane changed is resolved again.
- A time-out counts as one of `max_attempts` (3), so the third marks the run BLOCKED, and
  `scenario_runs.resume` restarted a blocked run only when it held a fix's saved work
  (`resume_from`). It now also resumes a run holding a merge's resolved files (`merge_saved`), at
  the merge step with fresh attempts, when the branch is added to the loop again.

Tests: `tests/test_chief_merge.py` (a saved file is kept after another lane lands; one the other
lane changed is not), `tests/test_job_carry.py` (a merge stopped on its last attempt resumes).

## FIXED (2026-12-15): a harness that ran out of time left its test request in the queue

`agents.run_agent` stopped a harness that ran out of time with `process.kill()`, which stops only
the harness process. A command it started kept running: on 15 Dec at 08:33 the Chief's M11-03
merge (pi) timed out while its narrow test request (`/shared/bin/test-slot narrow`) waited for
cleo; the request stayed in the queue for a merge that no longer existed and would have taken a
place on cleo when its turn came (stopped by hand at 08:35). Job workers sweep their processes by
the job marker (`job_sweep.stop_marked`); the Chief's own calls (`harness_limits.run_chief`) did
not. Now every harness runs in its own process group; on a time-out the group gets TERM (the test
queue's request ends its own run and leaves the queue), then KILL after
`job_process_grace_seconds`. Test: `tests/test_review_findings.py`.

## FIXED (2026-12-15): VM 1's disk filled up; nothing removed old test images and build cache on Deploy

On 15 Dec at 08:20 UTC VM 1's only disk (83 GB, shared by the bot database, every bot's home and
work folders, and the Deploy machine's Docker) had 743 MB free. The Deploy machine keeps every CI
test image it builds (one per content hash, 1.3 to 2.2 GB each), and its fast-deploy builder keeps
its whole build cache (8.5 GB); nothing removes either. Removed by hand: unused images on Deploy
(3.5 GB), Deploy's and VM 1's build cache (1.8 and 2.8 GB), and the fast-deploy builder's cache
down to its latest 2 GB (6.4 GB); 14 GB free afterwards. Also found: a postgres:15 container on
Deploy (`pg-2a4015`, started 13 Dec 14:18 UTC, no labels) that no test removed. Fix (owner's
option 1): `deploy/oracle-vm1/deploy-clean`, run by `deploy-start.sh` at start and once a day,
removes containers running for more than a day (except the builders' and the test-stack relay),
images no container uses built more than a day ago, and each builder's cache beyond 2 GB.

## FIXED (2026-12-15): a failed full gate showed the fixer another job's output

When a full gate failed, `deploy/oracle-vm1/lane-tests` named the failing test correctly (from the
pytest summary) but attached the last 80 lines of the whole log. The gate prints every CI job's
output in a fixed order, so the end of the log is the last job's: on 15 Dec (M15-04) query-router
failed `tests/test_complex_sql_split.py` and the report showed shared's output ending
"gate passed.". The report now attaches the end of each failed job's own output. Tests:
`tests/test_lane_tests.py`.

## FIXED (2026-12-15): a full gate failed on the time budget alone, counted with its queue wait

`deploy/oracle-vm1/lane-tests` lets a run pass when its only failure is the project's CI time
budget (900 s for the full gate, set for the project's CI machine) and the run stayed within this
machine's limit (2400 s). Two faults made that rule fail. It compared the limit with the time from
the call to the test queue, which includes the wait for the test machine: with five fixers a run
waited 15 to 30 minutes for its turn. And it recognised the budget failure only as the whole run's
single blocking item, while in the full gate each CI job runs on its own with the same budget:
model-service alone takes over 900 s there, so its job failed on the budget, the gate reported
`selected-jobs wall-clock-budget`, and no full gate could pass. The limit now applies to the run's
own time (the CI runner's last `total <n>s`), and a run passes when every failure, the whole run's
or a job's own, is the budget, every failed job printed that result, and no test failed. Tests:
`tests/test_lane_tests.py`.

## FIXED (2026-12-15, live configuration and template): pi and lane tests stopped after one hour

pi and the lane tests had a one-hour limit; Codex, Claude and Antigravity have two. The time
includes the wait for the shared test machine, which a full gate takes whole for about 23
minutes. On 15 Dec between 02:00 and 07:50 UTC, three of Hadeya's eight pi fixes (M05-05,
M07-04, M07-14), three of the Chief of Staff's merge attempts (M11-03 twice, M11-01), which run on
pi, and four lane-test runs (M11-03, M10-06, M10-09, M17-05) hit the limit. The four lanes went
to review with their tests not run. Both now have two hours: VM 1 (backup
`config.toml.bak-*-before-two-hour-limits`, reloaded 07:54 UTC) and
`deploy/oracle-vm1/config.template.toml`.

## CHANGED (2026-12-15, owner): fixers request whole suites first, the full gate only for migrations and dependencies

Fixers requested the full gate on 11 of 13 lane-test runs on 15 Dec. The gate takes the whole
test machine for about 23 minutes, so every other fix and merge waited behind it. The owner chose
"suites first": a fixer requests the whole suites of the CI jobs its change can make fail (each on
one test slot), and the full gate only for a database migration or a build or dependency change.
`automation/tessallite_bot/data/loop_prompts.toml` (`tests_rule`), the project rules in
`deploy/oracle-vm1/config.template.toml` and on VM 1, the user guide and the VM 1 README.

## OPEN (2026-12-15): the model fields offer harnesses that cannot take a model

The "Model and effort per harness" field (Settings and the guided setup,
`web/static/settings-form.js`, `harness_models`) shows a model and an effort box for every
harness in its list, including harnesses without `model_args` (on VM 1: `gpt` and `lane_tests`)
and harnesses without `effort_args`. A value typed there is refused only at the check, as
"harness 'x' has no model_args, so it cannot be given a model" (`config.py`,
`_check_harness_models`). The form should show the boxes only for harnesses that can take them.

## FIXED (2026-12-15, live configuration and templates): pi could not be given a model

The guided setup refused a Chief of Staff model for pi: "[chief].harness_models.pi: harness 'pi'
has no model_args, so it cannot be given a model". pi takes `--model` and `--thinking`, but its
harness entry did not say so. Its entry on VM 1 (backup
`config.toml.bak-20261215-011707-before-pi-model-args`), `deploy/oracle-vm1/config.template.toml`
and `automation/tessallite_bot/config.example.toml` now carry `model_args` and `effort_args`; on
VM 1 they follow pi's default model and thinking level, which pi then overrides (its argument
parser keeps the last value). The service reloaded the file at 01:17 UTC.

## FIXED (2026-12-15, chatgpt-cli 28dfc65): a GPT review read a line of its own prompt as a rate limit

The review of `lane/M16-09-website-legal-pages-assets` stopped four times (14 Dec 15:23, 23:15,
23:47; 15 Dec 00:11) as "Rate limit reached", about 50 seconds in, each time on the lane's own
acceptance line `HTTP 429 with {"error": "too many requests"}: ...`, which the ChatGPT page showed
outside the conversation turns. Reviews of other lanes passed in between, so the account was not
limited. Each stop used one of the step's six provider-error attempts. Fix in the review bridge
(`/shared/repos/chatgpt-cli`, `scripts/page_notices.py`): a page line within one line of the sent
prompt is never a notice. Tests: `tests/test_page_notices.py`.

## FIXED (2026-12-15, deployed f83a376): a lane whose first change was not pushed left the queue for good

52 of the 312 planned lanes (`work/fable-review-remediation-lanes.json`) never entered the loop.
The loop enrols a lane only after its first change is pushed (`change_requests.py`, the closing of a
change task). When that first change ends without a push, the change task is set FAILED. Four
behaviours then keep the lane out:

1. A tool error counts as the lane's own failure. Only a recognised provider limit
   (`loop_adapters.transient_error`) puts the change back in the queue. 26 lanes failed on
   14 Dec 11:38-11:59, on Claude's then-unrecognised "5-hour limit" (now recognised, 6f93751).
   8 lanes failed on 12 Dec 10:20-10:39, when Codex refused its configured model
   ("The 'gpt-6.3-astra' model is not supported when using Codex with a ChatGPT account"), which
   is not a limit.
2. A fixer that stops for a decision keeps its work on its own machine. All 18 other failures
   stopped on purpose. 17 stopped for an owner decision or approval, and M02-06 stopped half done.
   Their drafts stay in the job worktrees on hadeya, hagras and faza3; the controller also keeps
   each one as a saved patch (`wip.patch`, 21 lanes), but a restart from a newer integration commit
   cannot apply it. M12-03 committed six fixes locally (7a76964) and set their six Hub records to
   FIXED-PENDING-VERIFICATION, but the commit never reached `lane/M12-03-...`.
3. A FAILED change task is never tried again. Since 10 Dec, `_gate` lets the queue move past it,
   and `_stopped` waits for the owner or the Chief of Staff. Nothing retries it once the queue has
   run out.
4. It does not show on the Loop board. `narrator` builds the Loop board from `scenario_runs` only.
   A failed start shows under Needs you ("stopped before pushing", `task_board`) and in one chat
   message that quotes up to 4,000 characters of the fixer's final message; the task's blocker on
   the Tasks page keeps the last 300. No question card is raised, so nothing asks for an answer.

Fix (`change_requests.follow`, `[lane_queue]` in `data/loop_prompts.toml`): a queued lane leaves
the queue only by entering its routine or by the owner's explicit `remove_lane`. Unfinished work
beyond the decisions and scope files is pushed to the lane's branch by the Chief of Staff with what
happened (`loop_git.commit_patch`). A provider limit queues the lane again; another fault queues it
again after 30 minutes, up to 6 times, then raises a card (Try again, Remove). A fixer that stopped
on purpose leaves the lane BLOCKED on a card (Go on as the fixer recommends, Remove, or the owner's
own words). A start that could not begin counts as a fault instead of BLOCKED for good. A pushed
change that cannot enter its routine stays open and is tried again. Tests:
`test_work_order.py` (queued-lane fault, limit card, removal, start fault, saved-work push, enrolment retry).

Deployed 15 Dec 00:10 UTC (f83a376, state backed up first). The 56 leaked lanes were put back
through the new rule by a one-off script at 00:12-00:17: 35 queued again (26 Claude limit, 8 Codex
model refusal since fixed by the Codex update, V-IW tool fault); 21 that stopped for a decision are
BLOCKED with one card each; unfinished work was pushed to 21 lane branches (M17-09 had none). The
task ledger refuses FAILED to BLOCKED, so the script moved those through QUEUED in the same
transaction; live `follow()` only meets RUNNING tasks and is not affected.

## OPEN (2026-12-14): a conversation test fails about once in seven whole-suite runs

`test_loop_questions.py::TestParkedIntegrationQuestion::test_an_answer_during_a_merge_waits_for_the_fix_after_it`
failed once in a whole run of the bot's tests (`python3 -m pytest -q tessallite_bot/tests`,
582 passed, 1 failed) and passed in the next six whole runs and alone. The failure's text was not
kept (the run printed only the summary line). The test reads the Chief of Staff's replies after
`chief_actions.carry_out`, whose own reply "may follow"; a reply written later, or state left by an
earlier test, are the likely causes. Next step: keep the failure's text the next time it fails
(`--tb=long` into a file) and fix its cause.

## FIXED (2026-12-14): Claude's "5-hour limit" stopped 52 lanes instead of holding them

faza3's Claude account hit its five-hour limit three times on 14 Dec (resets 12pm, 5pm and 10pm
UTC). Claude Code now words it "You've hit your 5-hour limit · resets 5pm (UTC) · out of usage
credits". The provider-error list (`transient_agent_errors` in `data/loop_prompts.toml`) knew only
the session, weekly, Opus and Sonnet limits, so each fix counted as a failure and the lane was
blocked after three attempts: 51 lanes and integration-work. The pattern now takes any
"hit your ... limit"; the reset time was already read (`loop_adapters._resets_at`), so the run is
held until then. Deployed as 6f93751 at 23:15 UTC; the 56 stopped runs (52 on this limit, three on
the Chief of Staff, one on a ChatGPT rate limit) were queued again at 23:15. Guard:
`test_harness_limits.py::test_a_claude_session_limit_in_its_final_message_is_held_until_its_reset`.

## FIXED (2026-12-14): a requested full gate always failed on the CI time budget

The fixer's `WIDER-TESTS: gate` (deployed the same morning) runs the project's full gate with
`--profile extended`, whose budget (`scripts/ci-profiles.json`, under 900 s) is set for the
project's CI machine. On the test machine the gate took 1399 s, so the run failed on
`wall-clock-budget` even with every test passing (lane M10-07). `lane-tests` now counts a run whose
only failure is that budget as passed when it stayed within the test machine's own limit
(`LANE_TESTS_RUN_SECONDS`, default 2400 s), and reports its time. The same run named
`tests/test_query_rewriter.py` as the failing file, though the failures were in
`shared/semantic/tests/test_join_population_coverage.py`: the first `FAILED` line anywhere in the
log was taken. The failing file is now the first failure of the pytest summary. Guard:
`test_lane_tests.py`.

## OPEN (2026-12-14): a Chief of Staff step stopped on limits shows "Waiting for your decision" with no question

Between 10:21 and 21:25 the Chief of Staff's steps ended with exit 1, three times each. Its call
logs (`work/decisions/`, `work/merge-decisions/`) show why: all three of its harnesses were
limited. Antigravity said "Individual quota reached", Codex said "try again at Dec 19th, 2026
4:05 AM", and Claude said "You've hit your 5-hour limit · resets 12pm (UTC)" (10:21-10:41) or
"resets 10pm (UTC)" (20:52-21:03). The loop did not recognise Claude's wording, so the step
failed instead of waiting. 6f93751 fixed that. M12-01 and M14-06 were paused at
`chief_assesses_branch` and the Loop page showed "Waiting for your decision", though no question
was asked. M17-10's merge was blocked the same way. All three were queued again. Still open: the
failure's own message is not kept on the run ("exit 1" only), and a run paused this way is shown
as waiting for the owner.

## FIXED BY HAND, CODE OPEN (2026-12-14): a Chief harness took the previous harness's limit

`harness_limits.run_chief` tries the Chief's harnesses in turn, and every attempt appends to one
log file (`planner.log` / `agent.log`). When a later harness fails without a limit message the
loop recognises, the last recognised one in the log belongs to the harness before it. At 21:36
Claude's refusal ("5-hour limit", then unrecognised) was recorded with Codex's message and reset:
Claude was limited until 19 Dec 04:05, though its own limit ended at 22:00. The Chief of Staff
then had no harness until Antigravity's reset. The record was removed by hand at 23:20
(`harness-limits.json`, backup `backups/harness-limits-*-before-claude-lift.json`); the Chief's
order is now Claude, Antigravity, Codex. With 6f93751 Claude's own message is recognised and read
last, so this case does not recur. Any other failure of a later harness still inherits the
earlier limit. Fix: read only the attempt's own part of the log (`harness_limits.run_chief`).

## OPEN (2026-12-14): Antigravity's "5-hour third-party usage limit" is held 30 minutes, not until its reset

Antigravity now says "RESOURCE_EXHAUSTED (code 429): 5-hour third-party usage limit reached.
Switch to Gemini models or wait for your limit to reset. Resets in 4h24m45s." (the Chief of
Staff's Antigravity uses `claude-sonnet-5-5`, a third-party model there). The message is
recognised (`AGY_ERROR.*RESOURCE_EXHAUSTED`). The reset is not read, because
`loop_adapters.RESETS_IN` requires the word "quota". The harness is held for
`provider_limit_hold_seconds` (30 min), then tried again and refused again. A step with no other
harness free uses a transient retry each time. M17-10's merge was put off this way at 23:15.
Fix: read "Resets in ..." after Antigravity's usage-limit wording as well.

## FIXED (2026-12-14): a lane review judged the lane against newer integration work, so its fixes never caught up

Every review prompt had check 4, "Fit with integration-work: where this change no longer fits
work already merged there". A lane is reviewed from its fork point, but the reviewer checked
fit against the integration branch's newest commit. Each lane that landed moved that target. On
lane M17-12 finding F2 (the configuration reference misses settings) came back in three reviews
(13 Dec): each fix matched the settings of its time, and other lanes then added more. The merge
already reconciles both sides and runs the focused tests on the combined result. Owner, 14 Dec
2026: "a lane review is stand alone, a merge review is looking at the big picture". A lane
review now judges only the lane's own change (`review_fit_lane`). The fit check
(`review_fit_merge`) is kept for the reviews of the integration branch and of its batch branch
(`loop_adapters._review_fit`). Guard: `test_loop.py`,
`test_each_project_chooses_how_its_review_reaches_the_code`.

## FIXED (2026-12-14): the owner was asked "the fixes did not remove this finding" after two rounds, on inflated growth

A CRITICAL or HIGH finding that comes back goes to the owner after three reviews in a row, or
after two when the fixes since it first appeared added more than `backstop_growth_lines` (800)
lines. Those lines were counted with `git diff` between the two reviewed commits
(`loop_git.added_lines`). That diff also holds every other lane the fixer brought in by merging
the integration branch. On lane M17-12 the bot reported 11,085 and 4,253 lines; the fixes made
261 and 159. The owner got two "fix again?" cards (13 Dec, 16:35 and 20:57) that the rule would
not have raised. `added_lines` now counts only the commits made on the branch (first-parent,
no merges). Guard: `test_chief_case.py`,
`test_growth_counts_the_fixes_not_the_integration_work_merged_into_the_lane`.

## OPEN (2026-12-14): a step held for a harness limit still runs, and fails, every hour

Codex answers "usage limit ... try again at Dec 19th, 2026 4:05 AM". Steps that use it are
released "held until 2026-12-19T04:05", yet they run again about an hour later and fail the same
way. Examples: the M10-09 fix (14 Dec, 04:29, 05:31 and 06:32) and the M20-03 merge (04:23,
05:23 and 06:23). Not yet traced: whether the hold is not applied, or applies only to a harness
the next attempt no longer uses.

## OPEN (2026-12-13): a full `setup.sh` run on VM 1 would recreate the Deploy machine

On 20 Nov 2026, Deploy's memory was raised to 6 GB in `/opt/agents/compose.override.yaml`, and the
running container was resized in place, not recreated. Its settings match the file, but Docker
Compose's fingerprint of its definition (`com.docker.compose.config-hash`) is still the one from
26 Oct. Step 7 of `setup.sh` (`docker compose up -d elkabeer deploy`) therefore recreates Deploy.
That stops the test databases, the stack relay and the build worker inside it, along with any lane
test using them. Until Deploy is recreated once at a quiet moment (no test job running, so the
loss is only cached state), run the steps you need by hand instead of the whole script. On
13 Dec the harness update was installed that way.

## FIXED (2026-12-13): the VM 1 containers kept old harnesses, and Claude Code's own update removed `claude`

Codex and Claude Code were installed once, when the agent image was built on 26 Oct 2026. After
that they changed only when someone updated them by hand in each container (Codex on 12 Dec).
Nothing updated them at a container or VM start. A recreated container would have gone back to the
October versions. On 13 Dec, Claude Code 2.1.310 ran interactively in Faza3 and Elkabeer and
started its own update. That update runs npm in place, which fails in these containers (ENOTEMPTY
on a folder left from the image build). While it tried, there was no `claude` command, so any
Claude job starting then would have failed. `harness-update`, run by
`agents-harness-update.service` at every agent container start, now keeps the versions in
`deploy/oracle-vm1/harness-versions`. Each new version is installed beside the old one and
switched in one step. The old folder is removed only when no run of that harness is under way: a
run starts programs from its own folder, so removing it under a running job (first version of
`harness-update`, before any job was affected) could stop that job partway. Claude Code's own
updater is off. See README "Harness updates".

## FIXED (2026-12-13): the guided setup saved a three-week-old draft over newer settings

The guided setup keeps its values in the browser until they are saved, and it offered them again
on any later visit, however old.  On 12 Dec 2026 at 10:44 the owner opened it, changed two Bots'
models and saved: the page still held values from about 21 Nov, and every field it shows was
written back.  That removed agy from four machines' harnesses and every Bot's harness list,
jonny's windows-excel and powerbi capabilities, the Chief's fallback harnesses, the project's
owner documents, and put back the 21 Nov project instructions (fixers running tests), the
21 Nov plan interpreter prompt and Chief personality.  On 13 Dec the guided setup then refused
to give faza3 agy ("machine 'faza3' does not have" it).  Now the kept values carry the settings they were
made from: the page drops them when the settings have changed since, and the server refuses a
check or save whose starting point is not what the file holds (`setup.outdated`, HTTP 409).
"Start over from the current configuration" reads the settings again.  The VM 1 settings were
restored value by value from the backup taken before that save.

## FIXED (2026-12-06): Claude Code's session limit stopped ten lanes and integration-work as failures

On 5 Dec 22:00-22:40 UTC every fixer hit Claude Code's session limit ("You've hit your session
limit · resets 12:50am (UTC)").  Claude Code prints that refusal as its final message and
nothing on its command output, and `loop_adapters.transient_error` read only the command
output, so each refusal counted as a failed attempt and, after three, X08, X13, X16-X20, X22,
X32, X04 and integration-work ended BLOCKED instead of waiting for the reset.  Now the agent's
final message is read too when the agent failed, `retry_at` reads Claude's "resets 12:50am
(UTC)" clock time, and limits are challenged every hour (limit_challenge_seconds 3600, owner).

## FIXED (2026-12-05): integration-work's findings that do not block a merge were never sure to be fixed

With trust on convergence (no CRITICAL or HIGH), the MEDIUM and LOW findings must still be
addressed by the next integration fixes and checked by the next reviews (owner, 5 Dec 2026).
Three gaps stopped that: a fix round ran only when a review had a CRITICAL or HIGH; a new
integration run (after a merge) reviewed only what the merge brought in and was not told of the
open findings; and the fixer was given only the current batch's lanes' MEDIUM and LOW records, so
records of lanes merged by earlier runs (9 open CRITICAL/HIGH on L75, L87 and L109 among them)
reached no fixer.  Now `loop_adapters.carried_records` carries every open record of the
integration branch and of every lane merged into it (`scenario_runs.merged_lanes`), of every
severity, less deferred checks and parked records; every integration review gets that list to
check (`review_carried`); and a trusted decision with open findings and no batch waiting starts
one integration fix round on the review just read (`LoopDriver._fix_open_findings`), with
landings waiting only for that round's review.

## FIXED (2026-12-05): integration-work had to reach zero findings before any merge, which good reviewers never allow

Since 28 Oct (8127162) `loop_driver._converging` turned every "trusted" decision on
integration-work into another fix round while the review had any MEDIUM or LOW finding or any
carried record of a merged branch was open, and the Chief's step task said "any finding,
including MEDIUM and LOW, needs fixing".  The owner had asked for convergence (no CRITICAL or
HIGH), not zero findings; a strong reviewer always finds something minor, so integration-work
was trusted twice in a week and every merge waited (one fix cycle took 193 steps over five days).
Now integration-work is trusted when no CRITICAL or HIGH remains, as a branch is; open MEDIUM and
LOW records stay open and are carried into the next integration fix (fix_carried).

## FIXED (2026-12-05): the fixer got a one-line summary of each finding instead of the deep review

The review prompt asked for "every finding of this change on one line, in exactly this form, and
nothing more for it": the reviewer traced code paths and checked evidence, then wrote one line
per finding (X32: 3.5 KB for three HIGH findings), and the fixer, given that report verbatim,
had to reproduce and trace each defect again and tended to patch the cited line (X08's CRITICAL
came back in 12 of 12 reviews).  Now the reviewer writes the full report its deep-review skill
defines, unshortened; each finding keeps one heading line (all parsers read only it) with the
skill's detail indented under it, covering at least where, reproduction, evidence, cause, fixing
procedure, proof, and why an earlier fix did not close it.  The fix prompt tells the fixer to work from it, and
`issue_hub.parse` puts the detail into the finding's Hub record.

## FIXED (2026-12-05): merge scratch folders left on the shared disk filled it and stopped integration-work's fix

On 5 Dec the VM disk (83 GB, shared by every machine) reached 100 %; Hagras's fix of
integration-work, a GPT review and fixes failed copying the project, so the integration branch
could not be fixed and no merge could land. About 10 GB were 48 merge scratch folders (full-gate
logs, CI caches, Docker gate folders) from merges a restart or a crash cut off before their own
cleanup ran, plus older merge folders from 22-24 Nov; 7 GB were unused images on the Deploy
daemon. A merge kept its scratch in the service's temporary folder while its tests needed it on
the shared root, so copies were made there that nothing removed. Now the scratch is beside the
merge worktrees (`loop_git.merge_scratch_root`, on the shared root when `merge_work_dir` is set)
and the loop's start removes leftover `merge-scratch-*` folders (`loop_git.prune_merge_worktrees`).

## FIXED (2026-12-05): owner cards were long and said too little; the Chief passed on questions it did not understand

The owner was asked to approve a change to the rules of engagement (lane D02) without being told
what the change was, and long-standing cards carried general sentences instead of facts. Causes:
the merge card for owner documents gave the Chief only the file names (`merge_owner`); the chat
card had 600 characters and no place for the change (`chief_actions._question_card`); the card
fields "why it matters" and "for users" invited general sentences while every concrete name was
banned; the Chief answering a fixer's question was not given the lane's goal or the fixer's
change. Now: one set of card rules (`card_rules` in `data/loop_prompts.toml`) used by every card
prompt, with the fields question, what (facts), details (the exact change, quoted), options and
recommendation; the owner-documents card carries the branch's diff of those documents
(`loop_git.document_diff`) for the Chief and under the card; the chat card has details and an
impact per option; the fixer-question prompt has the lane's goal and asks the Chief to read the
branch's change; and the Chief must record what the fixer asks and what it verified
(`understood`): when it is unclear, the fixer restates the question and the owner is not asked
(`loop_questions.ask_chief`).

## OPEN (2026-12-05): a chat-reply thread can outlive its test's database

Once in several full runs, `TestBatchBranchGit.test_a_moved_integration_branch_needs_a_merge_and_a_moved_batch_is_refused`
reported an unhandled exception in a `respond` thread: `chief_front.respond`, started by an
earlier test in the same worker, wrote its failure message after that test closed its database
("Cannot operate on a closed database"). The tests pass; the thread is not joined at teardown.
Seen once with the card changes applied, then not in three runs with warnings as errors, nor in
two runs without the changes.

## FIXED (2026-12-05): a lane waiting for the owner's answer at its assessment held a place under the fixer cap

The 3 Dec fix counted a lane paused at its merge as converged, but a lane paused at any other
step (X32, waiting since 4 Dec for the owner's answer at its assessment) still took one of the
five places, so only four fixers worked. `change_requests._room` now counts only QUEUED and
RUNNING runs: a paused run takes no fixer. When the owner answers, the lane goes on; the number
of fixers working at once stays capped by `max_fixers` in `loop_driver._free_bot`.

## FIXED (2026-12-05): Claude Code limits and sign-in errors were not seen as provider errors

When Codex and Antigravity reached their usage limits (Codex until 10 Dec, agy until 8 Dec), the
fixer Bots were moved to Claude Code (owner, 5 Dec 2026). Claude Code's own messages ("You've hit
your session limit", "5-hour limit reached ... resets", "OAuth session expired", "Please run
/login") matched none of `transient_agent_errors` (`data/loop_prompts.toml`), so a Claude limit
would have blocked a lane instead of waiting for the limit to end. The patterns now include them.
The Claude sign-in on the team containers had expired about 39 days earlier; the agents now read a
long-lived token (`claude setup-token`) from a root-only file through a wrapper, never from the
bot configuration.

## FIXED (2026-12-03): lanes going round fix and review held every place, and the lanes queued first never started

From 12:16 to 22:25 on 3 Dec, X08, X19, X01 and X02 each ran 9 to 10 rounds of fix and review
without converging; each review found defects in code the previous fix had added. They held all
four places under the fixer cap (`change_requests._cap`), so D01 and D02, queued at the front at
11:44 and 13:08, never started. Two more places were held by X13 and X22, which waited for the
owner's answer at their merge: `scenario_runs.converged_subjects` counted only QUEUED and RUNNING
runs at a merge step, so a PAUSED one still took a place. The owner chose to send looping lanes
to the end of the CRITICAL/HIGH queue, with a marker (3 Dec 2026). `loop_yield.set_aside` runs
when no place is free and a queued lane waits: a lane run waiting at a fix step after
`yield_after_fix_rounds` fix rounds (`data/loop_prompts.toml`) gets the `behind_queue` mark (no
claim takes it, it holds no place) and a queue item marked `yield_marker` (`looping`) at the end
of its queue group; on that item's turn `loop_yield.release` removes the mark and the run goes on
from its fix step, its rounds counted again from then. The integration branch never yields. A lane set aside carries its history (owner, 3 Dec 2026):
`yield_history.build` lists what worked (findings closed), what was tried (the Chief's note and
the fixer's push each round) and what failed (findings of the last review, most recurring first)
under an alert that the lane exceeded the maximum review rounds; the history goes on its queue
item, into its next fix prompts (`fix_yield_history`) and into the chat alert, and the event
`lane_yielded` is recorded.
`converged_subjects` now counts a run waiting for the owner at its merge as converged.
Test escape: no test covered lanes that never converge filling the cap. Guards:
`tests/test_work_order.py::test_a_looping_lane_goes_to_the_end_of_its_queue_group_marked_and_comes_back_on_its_turn`,
`tests/test_work_order.py::test_a_lane_waiting_for_the_owner_at_its_merge_holds_no_place_under_the_cap`.

## FIXED (2026-12-03): integration-work went round without end on records no fixer can close

From 00:16 to 11:30 on 3 Dec, integration-work ran 49 rounds of fix, review and "converging":
every review reported no findings and the Chief of Staff judged it trusted, but six carried
records stayed open (Bug-15810, Bug-15181, Bug-15195, Bug-15618, Bug-15619, Bug-15711). Each
one needs a full gate on cleo, native Excel or a Windows deployment, which a fixer cannot run.
`loop_driver._converging` turns trust into a fix round while any carried record is open
(`loop_adapters.carried_records`), so the rounds never end. They take about half of the
reviewer's capacity and one fixer, and nothing merges further meanwhile. Whether records that
only a machine or the owner can verify still block convergence was the owner's to decide; the
owner chose to treat them as deferred checks (3 Dec 2026). Such a record carries the Hub tag
`deferred_check_tag` (`deferred-check`, `data/loop_prompts.toml` [issue_hub]), stays open, and is
no longer carried (`issue_hub.carried`); every fix prompt tells the fixer to tag such a record and
name the check on its DEFERRED-CHECKS line (`fix_status_rule`). Guard:
`tests/test_issue_hub.py::test_the_integration_branch_carries_its_own_records_and_the_merged_branches_minor_ones`.

## FIXED (2026-12-03): reviews answered BLOCKED for want of Issue Hub records, and counted as clean

Lane goals name Issue Hub records; the review prompt told the reviewer to open them, and web
GPT cannot reach the Hub. Eleven reviews answered BLOCKED, seven with zero counts that were
read as clean reviews (X09 and X21 went on to merge after the Chief checked the records
itself). The review prompt now says the Hub is not reachable and the goal is the reviewer's
account of the records (`data/loop_prompts.toml` review, review_repository). A BLOCKED answer is
unreadable whatever counts follow it (`loop_adapters.read_verdict`). Guard:
`tests/test_loop.py::test_a_report_counts_only_with_its_stated_totals_and_the_reviewed_commit`.

## FIXED (2026-12-03): every lane stopped its merge to ask about its own plan file

Fixers add `work/<lane>-plan.md` as the governing documents ask, and `work/*-plan.md` is an
owner-document pattern, so the merges of X08, X09, X26 and X11 each asked the owner, who dropped
the plan every time (#182-#185); each answer cost a fix round and a review. Every prompt that may
write to a branch now names the owner-document patterns and tells the agent not to touch them
(`loop_adapters.project_rules`, prompt `owner_documents_rule`). Guard:
`tests/test_chief_merge.py::test_a_branch_that_changes_an_owner_document_waits_for_the_owner_and_merges_once_allowed`.

## FIXED (2026-12-03): a lane waited for the owner with no question card

X19's Chief of Staff chose the step's pausing outcome ("unclear") directly. Only ask_owner and
stop raised a card, so the lane showed "Waiting for your decision" with nothing to answer.
Choosing the pausing outcome now raises the fallback card too (`chief_outcomes.owner_route`).
Guard: `tests/test_chief_case.py::test_choosing_the_pause_itself_still_gives_the_owner_a_card`.

## FIXED (2026-12-03): three reviews came back as their own prompt (chatgpt-cli)

X22's three review attempts returned the prompt text within a minute. When the answer's turn
was not on the page yet, chatgpt-cli's fallback read the last conversation turn of any author,
which was the prompt. The fallback now reads assistant turns only (`chatgpt-cli`
`scripts/chatgpt.py` wait_for_response). Guard: NONE - needs the live ChatGPT page, and test
prompts to the review account are not allowed.

## OPEN (2026-12-03): a queued change that stops for an owner decision raises no question card

`change_requests` (the result of a queued change that was not pushed) posts the fixer's final
message in the chat and marks the task FAILED. It raises no decision card and writes no
question-ledger row, so the decision is not on the bell as a question, is not in the owner's
decisions given to later prompts, and is easy to miss. Seen on lane/X01 on 2 Dec 21:33: the fixer
asked how full teardown should treat GCP resources whose identity cannot be enforced at
deletion (retain for manual cleanup, delete within an exclusive maintenance window, or design
GCP-side isolation). Fix to make: raise a card like a routine fixer's question, and continue the
change with the owner's answer.

## FIXED (2026-12-03): cancelled tasks filled Needs you

The 74 intake tasks cancelled on 2 Dec each showed under Needs you and on the bell as "stopped
before pushing; tell the Chief of Staff how to go on": the task board drew every finished task
that was not COMPLETED as failed. A cancelled task now shows as cancelled and needs nothing
(`task_board.rows`). Guard:
`tests/test_task_board.py::test_a_cancelled_task_is_not_a_stop_that_needs_the_owner`.

## FIXED (2026-12-03): the owner was asked the same questions again

- integration-work asked "has not converged after 3 fix rounds: trust it as it is, or another
  round?" (#181) after every 3 rounds, although the owner had answered "Continue fixing" (#177).
  The owner chose no cap (3 Dec 2026). The cap, its card and its two actions are removed
  (`loop_driver._converging`). This departs from Q4 option A of 28 Oct in
  `docs/decisions/questions/questions_merge-flow.md` ("after `max_integration_cycles` rounds the
  owner is asked"), at the owner's instruction; that file is the owner's to update. Guard:
  `tests/test_merge_batch.py::test_the_fix_rounds_have_no_cap_and_never_ask_the_owner`.
- The Redshift check was asked again (#178, #179) after the owner had answered. The card key
  became branch plus source on 2 Dec; the decision is project level, so it is now project plus
  source (`deferred_checks.raise_cards`). The check itself cannot run: the runner that tried it
  on 2 Dec at 21:18 has no cloud access to Redshift. Guard: `tests/test_deferred_checks.py`.

## FIXED (2026-12-02): a harness that worked again stayed limited, so no queued lane could start

Codex jobs succeeded from 17:34, but the Codex limit records still said "until 3 Dec 21:31" and
agy's said 8 Dec. The change queue starts a lane only for a Bot with a harness free of limits,
so lanes X01-X42 waited, while running lanes went on using the first harness. Nothing ever
removed a record before its time. Fix: `harness_limits.lift`, called when a job finishes DONE
(`coordinator._record_outcome`) and when a Chief call succeeds (`run_chief`). Guard:
`tests/test_harness_limits.py::test_a_harness_that_completes_a_call_is_free_again`.
Also (owner, 2 Dec 2026): every `limit_challenge_seconds` (7200) while a routine is on and work
waits, limits noted that long ago are dropped and held runs are released, so the next job tries
the harness; a refusal records the limit again without using an attempt
(`LoopDriver._challenge_limits`, `harness_limits.challenge`; guard
`test_a_limit_noted_two_hours_ago_is_challenged_while_work_waits`).

## FIXED (2026-12-02): a deferred Redshift check asked the owner again whenever it was reworded

After the owner kept the Redshift check deferred (#172), integration-work's fixers listed it as
"... under #172" and "owner-deferred ...". Cards were keyed on the exact wording, so each raised a
new card (#175, #176). Fix: one card per branch and source (`deferred_checks.raise_cards`).
Guard: `tests/test_deferred_checks.py`.

## FIXED (2026-12-02): the merge-and-trust closing test failed about one run in five

`tests/test_issue_hub.py::TestClosingVerifiedFixes::test_a_merge_closes_the_lanes_records_and_a_trusted_review_the_integration_branchs`
failed 3 of 15 runs on a287e1c. Two record-closing threads ran the fake Hub client at once; each
read and rewrote the whole JSON store, and the later write lost the earlier update. The fake now
takes a file lock per call, as the Hub server serialises updates. 0 of 30 runs failed after.

## FIXED (2026-12-02): owner decisions reached only the step that asked them

On L75 the owner answered the same calendar question three times (#171, #174). Each answer went
only into the decision step that asked it (`owner_answer`, keyed to one report, cleared when the
next question was asked). The reviewer never saw it, so the next review reported the decided
behaviour as CRITICAL again, and the Chief, reading a free-text answer as "no formal waiver",
asked again. Fix: `qa_ledger.project_decisions` and `loop_adapters.owner_decisions` put every
owner answer of the project's loop into the review, review_repository, decision, fix and
fixer_question prompts (`owner_decisions` in `data/loop_prompts.toml`); the decision prompt no
longer says only a waiver settles a finding. Guard: `tests/test_governing_rules.py`
(TestOwnerDecisionsReachEveryPrompt).

## FIXED (2026-12-02): CRITICAL and HIGH records no work owned were never queued

70 CRITICAL and 212 HIGH Hub records were open with nothing working on them: problems reviewers
saw outside their lane, records left open on merged lanes, older records. The queue held only
planned lanes. Fix: the coordinating session builds lanes of related records (owner, 2 Dec 2026:
"chief does not make the lanes, you do") and queues them with `change_requests.queue(...,
front=True)`, ahead of the waiting lanes. Guard: `tests/test_work_order.py` (front item).
An automatic intake (cda9910) ran once at 18:35 after the restart, before it was switched off,
and queued 74 folder-chunk fixes; they were cancelled unstarted and replaced by lanes X01-X42
(record on Elkabeer: `/root/.local/share/tessallite-bot/lanes/dropped-issue-lanes-20261202.json`).

## FIXED (2026-12-02): the loop's agents stopped seeing the governing documents and the owner's rules

From 22 Nov lanes needed 6 to 8 review rounds instead of about 2 (L77: 17 rounds, a new form of
the same defect each time). Four causes:
- The VM 1 containers' global instructions (`~/.codex/AGENTS.md`, `~/.claude/CLAUDE.md`) held only
  the owner-documents rule from 29 Oct; the owner's root cause, anti-descoping and test rules,
  which the earlier Codex Bots had, were missing. agy had no global file.
- 443edd7 (22 Nov) made the governing documents one item of four in the review prompt, with the
  routine's focus (the four pinned rules) named as "the rules that matter most".
- The Chief of Staff's decision ran in an empty folder and its prompt named no governing document.
- The GPT reviewer gets only the task, so the worker's governing-files line never reached it; the
  fix prompt bound CLAUDE.md only for "the pinned fix rules, protected engines and issue rules".
Fix: `governing_rule` in loop_prompts.toml names `[worker] governing_files` (never their text) in
every agent prompt through `{governing}`, which rendering requires; the review judges against
them again; the Chief decides in the rules checkout; setup.sh step 5f installs
`deploy/oracle-vm1/agent-global-rules.md` for Codex, Claude Code and agy; the repository
instruction binds every governing document in full. Also found: agy keeps 24,000 bytes of an
instruction file and the repository's GEMINI.md is 32,683, so its last part was cut silently.
Test escape: no test covered what each prompt points to, or the containers' global files.
Guard: `test_governing_rules.py`. Tier: T1.

## FIXED (2026-12-02): a Codex limit held the review after the fix was done on agy

L77, L75, L86, L120, L87 and integration-work were fixed on agy and pushed between 1 Dec 18:33
and 2 Dec 04:09, then waited for their review until 3 Dec 21:31. Codex had refused their fix
earlier, which set `hold_until` on the run. `scenario_runs.complete` did not clear it, so the
next step (the GPT review) inherited a hold that applied to a harness it does not use. Fix:
a step that completes clears `hold_until`. Test escape: the hold tests covered the step that was
refused, never the step after it. Guard: `test_loop.py::test_a_step_that_succeeds_has_all_its_attempts_and_questions_the_next_time`.
Tier: T1.

## FIXED (2026-12-01): The loop stood still while the ChatGPT account was at its usage limit

From 28 Nov 03:12 the fixers and the Chief of Staff, all Codex only, were refused until 3 Dec
21:31. Owner decision (1 Dec 2026): the Antigravity CLI (`agy`, model `gemini-4-neon-high`, signed in
with the personal subscription) is the fallback harness of the Chief and every Bot; GPT review does
not change. agy's refusals are provider limits (`transient_agent_errors`), and `retry_at` reads
"Resets in 4h32m10s", so a lane waits for agy's limit without using its attempts. The prompt goes
by file: agy cut a 400 KB prompt on standard input and still ended with exit 0.
Guard: `test_harness_limits.py` (TestAntigravityRefusals). Tier: T1.

## FIXED (2026-11-28): Redshift deferred checks run only after the owner confirms them

Owner decision (28 Nov 2026, option A, Redshift only): a deferred check that needs Redshift stays
on the DEFERRED-CHECKS line and in the issue record, appears under Needs you, and runs only after
the owner confirms it. `deferred_checks.py` reads the DEFERRED-CHECKS line of every pushed fix and
change; an item naming a source in `owner_confirmed_checks` (data/loop_prompts.toml, "redshift")
becomes one question card per branch and check (Run it, Keep it deferred). The card shows in the
conversation, on the bell and under Needs you; Run it passes the owner's confirmation to the
Chief of Staff. Guard: `test_deferred_checks.py`.

## OPEN (2026-11-28): The Chief cannot change an answer a parked fix already carries

The owner answered card 169 at 23:56, then at 00:38 sent a corrected instruction for the same
integration-work fix. `answer_fixer_question` needs an open card, and card 169 was answered, so
the Chief had no action for it and proposed a one-off plan; the planner refused it ("the workplan
does not mention machine 'hadeya'") and left a BLOCKED task. Handled by hand on 28 Nov 00:45: the
owner's 00:38 words were added to the parked answer (`parked:tessallite_loop:tessallite`, run 130;
backup in backups/parked-20261128-0045.json) and the stray task cancelled. Needed: a Chief action
that amends the answer a parked or waiting fix will receive, so the owner's later word reaches it.

## FIXED (2026-11-28): A fix step with nothing to change went round the loop and reached the owner

On integration-work the Chief of Staff answered six fixer questions (ledger 161 to 168) with "the
work is already published; nothing to push; mark the step complete". A fix step ends only on a
pushed commit, so each fixer that followed the answer stopped again without a push, the Chief
was asked again, and after three answers the question went to the owner (card 169). The answers
also handed checks and a code repair to "the coordinator", a person outside the loop. Owner
decisions (28 Nov 2026): a fixer that finds nothing to change writes a record under
work/loop-no-work/, commits and pushes it; nobody outside the loop is given loop work. Fix: the
`self_review` block (every fix and change job) carries the no-work record rule; the Chief's
`fixer_question` prompt never answers "nothing to push", answers with the record instead, and
never hands work to a coordinator. Guard: `test_work_order.py` (every fix and change job carries
the rule).

## FIXED (2026-11-27): Needs you said "Nothing needs you right now" while a question card was open

Card 169 on integration-work waited for the owner, but its run was parked (findings set aside so
merges go on) rather than paused, and the Needs you panel listed only paused or blocked runs,
failed jobs, approvals and machines. The bell counted the card; the panel did not. A change whose
Bot stopped before pushing (lane/L89) was missing too. Fix: `web/static/workspace.js` lists every
open question card the conversation shows (the bell's own list, from `attention:decisions`) and
every board change whose make stage failed, each leading to the card or the task list.
Guard: NONE - the page has no front-end test harness; checked on the live page.

## FIXED (2026-11-27): A change whose Bot stopped for an owner decision showed only "the change was not pushed"

lane/L89's Bot stopped before pushing because its fix needs an owner rule change, and ended its
final message with the decision and the options. `change_requests.follow` marked the change
FAILED with the blocker "the change was not pushed" and told the chat the same, so the owner never
saw the question and the track stayed held. Fix: when the job ended normally without pushing, the
end of the Bot's final message goes into the blocker and the chat message, with how to go on; the
`change_request` prompt tells the Bot to end with the reason when it stops. Guard:
`test_work_order.py` (the unpushed change's chat message and blocker carry the Bot's reason).

## FIXED (2026-11-27): Bots delivered work with findings the reviewer then had to send back

The owner saw that reviews of the Bots' work kept finding more, and more serious, findings than
normal. A new change (`change_request`) and a continued change (`change_continue`) carried no
self-review step at all, and a fix carried a one-line "run your own deep review". Fix: one
`self_review` block in `data/loop_prompts.toml`, added to every change and fix job before the
steps report. It tells the Bot to read the whole diff and every changed file, to check them
against a named list (task completeness, pinned rules, field alignment, boundaries, errors,
concurrency, access, text and help, dead code, tests), to fix every finding at any severity, to
repeat until nothing new comes up, and to report under SELF-REVIEW:. Guard: `test_work_order.py`
(the fix, owner-change, new-change and continued-change instructions all carry it).

Follow-up (27 Nov 2026, 21:10): L80 took five self-reviewed rounds. Each fixed the case the
reviewer named and the next review found the same cause on a sibling path (one deletion order
fixed, the reverse order still resolved a withdrawn JDBC alias). The block now tells the Bot to
fix the cause on every path it applies to: reverse order, other entry point or protocol, other
caller, fresh session, other persona.

## FIXED (2026-11-27): the Chief made up branch names and re-listed started lanes when the owner added to a queue

On 27 Nov 2026 the owner asked the Chief to queue the 29 remaining phase 3 lanes. Its card
("Queue these 38 changes?") listed nine phase 2 lanes already in progress (L61 to L75) and gave 22
of the 29 lanes branch names it made up (for example `lane/M02-03-stored-answer-freshness` for
`lane/M02-03-serving-freshness-and-route-reasons`). The owner did not press it; a second message
naming the lanes and their `branch` field gave a correct card. Cause: the `queue_changes`
instructions told the Chief to list every started branch again (meant for re-ordering a whole
list) and did not say that a plan's branch names are used as written. Fix:
`data/chief_prompts.toml` says to list only the new changes when adding to a recorded queue and
to copy a plan's branch name exactly. Guard: NONE - the Chief's wording is a language-model
choice; the coordinator checks each queue card against the lane file before the owner presses it.

## FIXED (2026-11-27): a failed worktree kept git's progress output instead of the error

On 27 Nov 2026 a fixer step on `integration-work` (Hazal2om) stopped with "cannot create the
dedicated worktree", but the recorded reason held only git's "Updating files: n%" progress lines:
the checkout of 20,047 files printed them first, and the reason is cut at 1,500 characters, so
git's actual error was lost. The cause was VM 1's disk at 98% (1.7 GB free; the Deploy daemon's
unused images and build cache were pruned, 3.6 GB). Fix: every `git worktree add` in
`worker.py` and `loop_git.py` runs with `--quiet`, so its output is git's error alone. Guard: NONE
- git's progress output depends on the checkout size and cannot be produced in a unit test;
the existing worktree tests (`test_loop.py`, `test_job_carry.py`) pass with the flag.

## FIXED (2026-11-26): a waiting question older than the newest 200 chat entries disappeared

The page's first load (`conversation.entries`, `after == 0`) returned only the newest 200
entries. A card still waiting for the owner but older than that was not loaded, so the chat, the
attention list and "Go to its card" could not show it. On 26 Nov 2026 the L61 card (405 entries
older) and the L119 card (265 entries older) were invisible. Archived chat already kept waiting
cards in view; the plain first page did not. Fix: the first page also returns every older card
still waiting for an answer, oldest first, ahead of the newest entries. Guard:
`test_conversation.py` (`test_a_waiting_question_older_than_the_first_page_still_shows`).

## FIXED (2026-11-26): a card answered in the owner's own words stayed open on the page

When the owner answered a loop question in words rather than with a button, the Chief of Staff
passed the words on (`loop_questions.owner_answer`, `decision_answer`, `merge_owner._answered`).
Only the question ledger recorded the answer (`qa_ledger.answer_run`); the card on the page kept
its buttons and still counted as waiting. The L26 card answered on 23 Nov 2026 was still open on
26 Nov. Fix: `conversation.answer_run` records the words in the ledger and closes that question's
card; the three callers use it. Guard: `test_chief_case.py`
(`TestOwnerQuestion.test_the_chief_asks_the_owner_and_the_choice_goes_back_to_the_decision`).

## FIXED (2026-11-24): owner cards referred back to earlier answers and earlier work

The owner asked on 30 Oct for plain stand-alone questions, and again on 24 Nov ("questions that do
not reference thought process or previous work"). Cards still opened with lines such as "The
earlier approval required ...", ended with "Earlier answers: #115, #118" and "The full notes are in
the branch's history.", and the Questions page showed the Bot's own message, with bug ids, file
names and test recipes, as the first follow-up under the question.

Root cause: the prompts contradicted themselves. `prompts.earlier_answers`, included in every card
prompt, told the Chief to "say in 'what' what is new since" the earlier answers, so it wrote the
card as a sequel. `render_card` and the chat card (`chief_actions._question_card`) printed the
earlier answer numbers and a pointer to the branch history into the card's words.

Fix: `earlier_answers` now forbids any reference back (earlier answers, approvals, rounds, Bots,
#n) and asks for what still holds as a plain fact about the product now; the numbers are kept in
the card's decision record (`decision.earlier`) and no longer printed (`automation/tessallite_bot/
loop_questions.py`, `web/chief_actions.py`, `data/loop_prompts.toml`). The Questions page folds a
Bot's message under **Technical notes** (`web/static/question-ledger.js`). Tests:
`test_loop_questions` and `test_conversation` assert that the card's words carry no earlier-answer
numbers and that the record keeps them.

## FIXED (2026-11-24): a lane merging into the batch branch was charged with the integration branch's own changes

- The batch branch is cut from the integration branch and not refreshed. L96 was updated from
  integration-work after the cut; its merge into `integration-work-batch` listed integration-work's
  own approved rules-of-engagement edit (#96, #99) as L96's change, and the owner-document check
  asked the owner a false question (run 95, 06:23).
- Root cause: `loop_git.open_merge` measured the source's changes from its merge base with the
  target (the batch), which is the integration branch as it was at the cut.
- Fix: with `start_from` (a merge into the batch branch), the source's own changes are measured
  from its merge base with the integration branch. Guard: `test_merge_batch.py::
  test_a_lane_updated_from_the_integration_branch_brings_only_its_own_changes_to_the_batch`
  (fails without the fix with `('c.txt', 'rules.md')`).

## OPEN (2026-11-24): a GPT review whose findings were lost was passed to the fixers

- 24 Nov 2026, 15:04: the web GPT review of L98 at `1a5b00e` (plan P-20261124-058) came back as a
  code block holding only `build_limiter()`, then `REVIEW_SEVERITIES: ... HIGH=1` and the step
  lines. The finding line itself (path, cause, fix) was not in the captured answer
  (`local-jobs/jobs/P-20261124-058/J1/agent-message.txt`). Whether ChatGPT left it out or the page
  reader in `/shared/repos/chatgpt-cli` dropped it is not yet known.
- The loop accepted the review: the counts said one HIGH, so the run went to `fix_branch`. Three
  fixers in a row (#112, #113, #114) stopped to ask for the full finding, and the run paused for
  the owner (#116).
- Expected: a review whose severity counts name more findings than its `- [SEVERITY]` lines list
  is treated as a failed review and run again, not handed to a fixer (`loop_adapters.py`, the
  `gpt_bridge` review outcome).

## FIXED (2026-11-24): a queued lane that stopped on a provider usage limit was never started again

- 23 Nov 2026, 04:08-04:21: the first implementation job of 33 lanes (L56 to L105 and L120, plans
  P-20261123-040 to -083) failed with "You've hit your usage limit". Each pushed only its scope
  commit, and no job ran for those lanes again; their tasks stayed FAILED and held their tracks,
  so 15 later lanes (L61, L68, L70, ...) never started either. The owner reset the Codex limit
  when told of it, and nothing ran.
- The owner was not told the lanes had stopped: the chat showed 33 plain lines ("The change on
  ... did not finish: agent exited with code 1 (its last message: ...)") among 172 entries in 13
  minutes, without the limit or the held tracks. Loop steps retry a provider limit
  (`loop_adapters.collect_fix`, `harness_limits.note`), and the watch skips such an error as
  "retried by the loop" (`watch.py`, `_failures`), but a change task did neither.
- Root cause: `change_requests.follow` marked any unpushed change FAILED; `advance` started the next
  queued lane at once on a fixer whose harness had just been refused, so the queue ran through
  in minutes; and `queue` could not queue a FAILED lane again (its branch also blocked `start`).
- Fix: `follow` notes the harness limit and puts a queued change back to QUEUED, with a chat line
  naming the limit; `_free_fixers` leaves out fixers with no free harness, so nothing starts while
  the limit holds; a real failure says the later changes of its track wait; `queue` takes a FAILED
  change again, and `start` makes its untouched branch again from the current integration branch.
  When the owner says the limit has ended ("retry held", the Chief's card), the harness limits are
  cleared too (`harness_limits.clear`): on 23 Nov the owner reset the Codex limit, the Chief
  released the 12 held loop runs, and the limits noted "until 27 Nov" stayed in
  `harness-limits.json`. Guard: `test_loop_resilience.py::test_a_held_review_waits_and_the_owner_can_release_it`.
  Guard: `test_work_order.py::test_a_queued_lane_stopped_by_a_provider_limit_starts_again_once_the_limit_ends`
  (without the fix: the lane is FAILED, not QUEUED).

## FIXED (2026-11-24): failed jobs stayed under Needs you with no way to remove them

- A failed or blocked job stays under Needs you until a later job of the same kind on its branch
  finishes (`events.settled`). When nothing re-runs the job (the 33 lanes above), it stayed until
  the 24-hour window passed, and the owner could not close it.
- Fix: **Close** and **Close all** in Needs you (`POST /api/operations/close/{job_id}`,
  `operations.close_failure`) record `needs_you_closed`, which `events.settled` treats like a later
  finished job, so Needs you and the watch use the one rule. The close event is not job activity
  (`operations._event_index` leaves it out). Guard:
  `test_operators_operations.py::test_the_owner_closes_a_failure_until_the_same_kind_fails_again`.

## FIXED (2026-11-24): conversation header and fleet board captions drew over other content

- The conversation header (`.conversation-top`) shrank under the growing conversation (flex item
  with the default shrink), so the Chief's portrait and wrapped text spilled over the messages;
  the "question is waiting" button sat over the Chief's name. The fleet board caption under each
  portrait (`.fleet-doing`, for example "Fixing integration-work") ran past its column.
- Fix: the header does not shrink; the button floats under the header (`chat.js` sets its top
  from the header's height); the caption ends with an ellipsis and shows in full on hover.
  Guard: NONE, a layout change checked on the live page.

## OPEN (2026-11-21): a Bot whose machine is disabled still shows as idle and reachable

- After `[machines.hagras] enabled = false` (container stopped, owner 21 Nov 2026), `/api/operations`
  lists Hagras with `configured: true` and `machine_reachable: true`, so the fleet board puts it
  in the Idle row as if it could take work. Work assignment is correct (`change_requests._fixers`,
  `loop_driver` skip disabled machines); only the display is wrong.
- Where: `operations.py` team rows (the reachability comes from the last machine event, and a
  disabled machine is never contacted again). Expected: such a Bot is shown as off, not idle.

## OPEN (2026-11-21): a chat reply thread outlives its test and writes to a closed database

- Running `tests/test_chief_merge.py`, `test_merge_batch.py`, `test_loop.py` and
  `test_loop_questions.py` in one pytest call ends with PytestUnhandledThreadExceptionWarning:
  `web/chief_front.respond` (via `chief_actions.say` and `conversation.append`) writes after a
  test closed its database. Each file alone passes without the warning.
- Cause not yet traced: a test starts a Chief reply thread and does not wait for it before its
  tearDown closes the database. Not caused by the merged-branch delete (3f0aac3), which does
  not touch the chat.
- 2026-11-21: one run of `pytest tessallite_bot/tests -k "prompt or loop or chief"` (after the
  fixer test-rule change in `data/loop_prompts.toml`) ended 1 failed, 115 passed; four reruns
  of the same set passed 116. The failing test's name was not captured. The set includes the
  four files above, so this thread is the likely cause; the next intermittent failure must be
  run with `-rf` to name it.
## FIXED (2026-11-20): an empty outlined oval in the top bar when nothing drains

- Found while moving the theme switch to the header: the top bar showed an empty gold-outlined
  oval beside the project picker whenever the service ran normally.
- Cause: `.service-flag` in `web/static/app.css` sets `display: inline-flex`, which overrides the
  browser's own `[hidden] { display: none }`, so the flag that `workspace.js` hides still showed.
- Fix: `.service-flag[hidden] { display: none; }`, the pattern the stylesheet already uses for
  its other hidden elements (`.token-banner[hidden]`, `.tool-editor[hidden]`).
- Test escape: the drain flag was checked only in a screenshot while draining; Guard: NONE, a
  one-line style rule checked in the browser (the flag hidden while running). Tier: T0.

## FIXED (2026-11-20): a Bot's failed job reached neither the Chief of Staff nor Needs you

- Owner: "Elkabeer ignored the issue, he did not fix it or ask me to fix it; the Needs you panel
  stayed empty". 21:31 Faza3's fix of integration-work failed (the Bots' Codex refused
  gpt-6.2-sol); the loop postponed the step; the 21:37 watch said nothing.
- Cause 1: `watch._repeated_failures` read `job_finished` and `job_blocked` events only; a failed
  job is `job_failed`, so it was never seen. Cause 2: it grouped by Bot, and the loop hands a failed
  step to the next Bot, so one refusal never repeated for the same Bot. Cause 3: the watch ran only
  hourly. Cause 4: Needs you (`workspace.js renderAttention`) dropped the failed and blocked jobs
  that `/api/operations` lists under `attention`.
- Fix: `watch._failures` reads failed, blocked and errored jobs, one finding per error whichever
  Bots it struck, from the first occurrence (`failures_to_report = 1` in `data/watch.toml`), leaving
  out provider errors the loop retries (`transient_agent_errors`); recording a failed or blocked
  job marks the watch due (`watch.due_now`) and the next scheduler pass starts it. `/api/operations`
  leaves out a failure once a later job of the same kind on the branch finished, and carries the
  reason; Needs you and the bell show who, what, the reason and how long ago.
- Test escape: the watch test seeded only `job_finished` events and one Bot; Guard:
  `test_a_failed_job_is_found_the_first_time_and_once_whichever_bots_it_struck`,
  `test_a_provider_error_the_loop_retries_is_not_reported`,
  `test_a_failed_job_starts_the_watch_before_the_interval` (fail on the old code), and
  `test_attention_lists_failures_and_approvals` (the watch mark; a settled failure leaves). Tier: T1.
- Follow-up the same day: the watch reported failures already settled (Faza3's, after Hagras's
  retry succeeded; the 17:00-19:10 review blocks of the GPT sign-out, whose watch key changed with
  the new grouping). `events.settled` is now the one rule for the watch and for Needs you: a
  failure is settled once a later job of the same purpose on the same branch finished. Guard:
  `test_a_failure_a_later_job_of_the_same_kind_settled_is_not_reported` (fails on 3b229ff).

## FIXED (2026-11-20): a Bot's failed job said only "agent exited with code 1"

- 21:31 Faza3's fix of integration-work failed in 22 seconds; the chat said "A task on faza3
  failed: agent exited with code 1". Codex's last line said why: "The 'gpt-6.2-sol' model is not
  supported when using Codex with a ChatGPT account". `worker.py` added the tool's last message
  only when a job produced no output; a job that exits with an error code now carries it too
  (`_last_said`), so the chat line, the Chief and the watch see the reason at once.
- Test escape: the guard of 436de3a covered the no-output path only; Guard:
  `test_a_tool_that_exits_with_an_error_says_why` (fails on the old code). Tier: T1.

## OPEN (2026-11-20): the Bot editor accepts a model the harness's sign-in cannot use

- 21:16 every Bot was saved with Codex model `gpt-6.2-sol`; Codex signed in with a ChatGPT account
  refuses it, so every new Bot job fails at once. The editor does not check the model against
  what the harness accepts.

## FIXED (2026-11-20): Up next said nothing was queued while 35 changes waited

- Owner: "the right panel says nothing is queued". `web/static/workspace.js` `renderNext` listed only
  waiting tasks without a branch (so they would not repeat a branch card); every queued change names
  its branch before it is made, so all 35 were left out. Up next now shows the next queued change of
  each track from the task board, then the count of the rest, then the other waiting tasks.
- Test escape: the visual check looked at the new sections, not at Up next; Guard: NONE — the page
  has no JavaScript test harness; checked on the VM 1 snapshot (four track heads and "+31 more
  queued"). Tier: T1.

## FIXED (2026-11-20): "merges into it are paused" is wrong for a routine that merges in batches

- `data/narration.toml` `integration_trust:untrusted` says merges into the integration branch are
  paused. With `merge_in_batches = true` (the VM 1 tessallite loop) ready branches still join the
  batch until its integration review starts (`merge_batch.py`), so on 20 Nov L122, L24 and L05
  merged after that line was posted for L04. The merges were correct; the sentence is not. The text
  should say that the review covers every branch merged before it starts and later merges wait
  for it, which holds with and without batches.
- Fix: the `integration_trust:untrusted` line now says that. Guard: NONE - one line of narration
  text with no logic behind it.

## FIXED (2026-11-20): the chat reloaded itself every 2.5 seconds after the portal update

- Owner: "the chat middle panel keeps refreshing (scrolling up and down)". `web/static/chat.js`
  compared the server's `archived_upto` with the value it had stored, reading a missing one as
  `undefined` on one side and 0 on the other, so a server without archiving (VM 1's running code
  while its drain waited for jobs) looked changed on every poll and the chat was redrawn. Fixed:
  a missing archive point is read as 0 on both sides.
- Test escape: the visual check used a snapshot that carried no archive field and polled only
  once per page; Guard: NONE — the page has no JavaScript test harness; the comparison is one
  normalised value. Tier: T1.

## OPEN (2026-11-20): a deploy serves the new page before the new server runs

- `git pull` in `/root/tessallite-bot` changes `web/static/` at once, while `service drain
  --restart` keeps the old Python code running until the running jobs finish (minutes to an
  hour). For that time the new page talks to the old API. Pages must tolerate a missing field
  (as above); a deploy that pulls only after the drain, or serves static files from the running
  commit, would close the gap.
- The same gap reaches the data files the server reads on every use (`data/*.toml`). 20 Nov,
  21:44-21:54: the old server (f541039) read the new `data/watch.toml`, whose limits had been
  renamed, and the watch failed twice with `KeyError: 'repeated_window_hours'`
  (`/root/.local/state/elkabeer/tessallite-bot.log`). No report was lost: the watch reported at
  21:57 on the new code. Until the gap is closed, a change that renames a data key ships in two
  deploys, or the deploy pulls after the drain.
- 20 Nov, from about 22:45 (deploy of 2232512, the Setup page revamp): the owner saw only the
  Machines page. The new `settings.js` expects `areas` and the limits route; the old server
  (446db0c, draining for one running job) answered `/api/settings` without areas and
  `/api/settings/limits` with 405. The page works from the restart on. Handled at once by
  switching to a pause drain and checking out the running commit again (the old server then
  serves its own pages), with the new code checked out only once no job ran.
- Procedure until the code closes the gap: pause drain, wait for "jobs running: 0", pull,
  restart drain, resume (`deploy/oracle-vm1/README.md`, Restart). Still open: `setup.sh` step 9
  pulls before it drains, and the server should serve its pages and data files from the commit
  it runs.

## FIXED (2026-11-20): a restart waited for a job its own drain held back

- At 19:16 a drain for a restart onto 436de3a never finished: L05's review step had been
  claimed at 19:11 and its GPT job was still QUEUED. The drain stops new jobs, and
  `service_state.work_in_progress()` counted every step under way, so the restart waited for a
  job that could not start.
- Fixed: `LoopDriver.steps_to_finish()` counts only steps doing work in the service (a result
  being read, a decision, a merge). A step that only waits for its plan's job is left to the
  restart; `LoopDriver._recover()` takes it up again. Guard:
  `test_a_restart_waits_for_running_work_then_is_recorded_once`. Tier: T1.

## FIXED (2026-11-20): GPT reviews failed for an hour and the owner was not told

- From 17:58 every web GPT review on VM 1 failed within a minute: ChatGPT had signed the
  review browser out ("Not logged in", then "Could not select model 'latest'"). The owner saw
  only "A task on elkabeer is blocked: the agent produced no output", and the Chief said nothing.
- Cause 1: `watch._repeated_failures()` named a failure by Bot and error text only. The same
  "no output" failure had been reported on 26 Oct, so today's ten counted as reported.
  Fixed: the key carries the day of the latest failure; a failure that comes back, or still
  fails the next day, is reported again. Guard: `test_the_same_failure_twice_is_found_once_is_not`.
- Cause 2: `worker.execute_job()` replaced the tool's own error with "the agent produced no
  output". Fixed: the tool's last message is kept ("... (its last message: Error: Not logged
  in ...)"). Guard: `test_empty_review_output_is_blocked`.
- "not logged in" is a provider error (`transient_agent_errors`), like "could not select
  model": the review waits for the sign-in instead of using its attempts; `data/watch.toml`
  tells the Chief to tell the owner at once. Tier: T1.

## FIXED (2026-11-20): queued changes started together all went to one fixer Bot

- At 18:59 the queue started L05, L122 and L24 in one pass; all three went to Faza3, so two
  waited behind the first while four fixers stood idle.
- Cause: a fixer counted as busy only once its job was RUNNING; a job just given to it stays
  QUEUED until the dispatcher starts it. The loop's own choice (`LoopDriver.busy_bots`) had the
  same gap. Fixed: `fleet.operators_with_work()` (QUEUED or RUNNING) is the one rule both use;
  the dispatcher's gate (`operator_busy`) still counts running jobs only, so a Bot's own waiting
  jobs never block each other. Guard: `test_queued_changes_start_in_turn_one_per_track_within_the_cap_from_the_current_integration`
  (the test now records the jobs as the coordinator does). Tier: T1.

## OPEN (2026-11-20): lint errors on main

- `ruff check tessallite_bot/` reports 13 errors on 5ab068a: `loop_adapters.py` (1),
  `tests/test_chief_merge.py` (7), `tests/test_conversation.py` (4), `tests/test_merge_batch.py` (1).
  None is in the files of the two fixes above.

## FIXED (2026-11-20): a list of changes had to be started one card at a time

- Owner 20 Nov, on VM 1 with 45 review lanes: "is there a way to add the entire lane list to
  elkabeer as task list ... so that we do not need to add it lane by lane". Each change was one
  card and one Start; changes started while every fixer was busy went to the first fixer by
  name, and each branch was copied from the integration branch at Start, not when work began.
- Fixed: `change_requests.queue` records the list as QUEUED change tasks (track, order,
  routine); `change_requests.advance`, on every loop pass, starts the next change of each free
  track within the routine's `max_fixers` while a fixer is free and the routine is on, making
  the branch at that moment. Chief action `queue_changes` (card **Queue**). Guard:
  `test_queued_changes_start_in_turn_one_per_track_within_the_cap_from_the_current_integration`.
  Tier: T1.

## FIXED (2026-11-20): two tests broke when a fixed date in their data passed

- `test_a_held_run_is_offered_again_soon_not_at_the_end_of_the_limit` failed on main from
  2 Nov: `USAGE_LIMIT` in `tests/test_harness_limits.py` says "try again at Nov 2nd, 2026", now
  past, so the run is correctly not held. Fixed: the sample date is 2099 (the same change was
  already in an uncommitted local tree). Tier: T0.

## OPEN (2026-11-20): Hub Bug-15053 and Bug-15054

- Bug-15053: the Chief offered a general plan for a new-branch change; workaround on VM 1 in
  `[chief] instructions`. Bug-15054: the routine graph shows no implement step for a change task.
  Fixed for the Loop flowchart on the right panel (`web/static/loop-flow.js`: a routine with change
  tasks starts with "Make the change"). Still open for the routine card in the conversation and
  the Automation page, which draw the routine definition alone.

## FIXED (2026-10-31): the GPT review prompt misnamed its base and carried the fixers' rules

- Owner 31 Oct, reading an integration-work review prompt: it said "compared with its fork point
  c82a5b0 on main" although c82a5b0 was the commit the previous review covered (a later paragraph
  said so), and it ended with the fixers' working rules ("work alone, in this working directory;
  prove each fix by running a test"), which mean nothing to the ChatGPT page and read as a request
  to fix. The step's task text also repeated the template's test rule and a scheduling note.
- Fixed: `loop_adapters._compared` says what the review is measured from (`compared_previous`, or
  `compared_fork` naming the branch the fork came from); `worker.py` adds `agent_rules` only for
  agents given the full prompt, not `prompt_content = "task"` (the GPT bridge); the duplicated
  rule and the note were removed from the review steps in the linuxOX and VM 1 configurations.
  Guards: `test_a_re_review_is_said_to_cover_what_came_after_its_previous_review`,
  `test_an_agent_given_only_the_task_gets_no_working_rules`. Tier: T1.

## FIXED (2026-10-30): the owner's questions were not understandable

- Owner 30 Oct: questions from the loop were "always not comprehensible (like asking about the
  agent chain of thoughts that I cannot see)". The XMLA sign-in question (integration-work F3)
  quoted the end of the fixer's message: test results, protocol terms, a rule section number and
  links into a work folder that had already been removed. Merge confirmation cards listed file
  paths ("changed without being listed in also_changed").
- Fixed: the Chief's fixer-question answer includes a `card` (question, what, so-what, users,
  options with impact and the fixer's instruction, recommendation), rendered by
  `loop_questions.render_card` from `[owner_card]`; software-built cards (merge files, merge
  confirmation, not converged) go through `loop_questions.plain_card`, a read-only Chief call
  (`owner_card_writer`) that keeps the same choices and refuses to drop or invent one; either
  falls back to the earlier card. The chat's `ask_owner` action has the same rule. Guards:
  `test_the_owner_reads_a_plain_stand_alone_card_not_the_bots_notes`,
  `test_an_incomplete_card_falls_back_to_the_old_one`,
  `test_a_software_card_is_rewritten_plainly_with_the_same_choices`. Tier: T1.

## FIXED (2026-10-30): the chat Chief was given the coders' working rules and refused to act

- After the reconcile_merge action shipped, the owner sent the group-34 decision again (12:06);
  the Chief again said the session was read-only and it had "started no other sessions".
  Reproduced offline: `harness_limits.run_chief` appended the Bots' working rules ("Work alone
  ... do all of this task yourself, in this working directory, in this one session") to every
  Chief call, the read-only chat included, so the Chief took the owner's instruction as work to do
  itself in its read-only checkout.
- Fixed: the working rules go only to Chief calls that change files (not mode "read"); the chat
  prompt says to act through an action when the owner asks for work, never to explain that it
  cannot, and that its own earlier refusals are not a precedent. Verified offline: the same
  message now gives a reconcile_merge action. Guard:
  `test_a_working_chief_call_is_told_to_work_alone_once_and_a_read_only_one_is_not`. Tier: T1.

## FIXED (2026-10-30): a merge decision written in the chat could not reach the merge

- group-34-pocket-revamp's merge paused at 08:21 (4 contradicting files; the combined optimizer
  failed to load). At 11:00 the owner wrote the decision in the chat (use integration-work's
  statistics source, keep the rest, validate, continue the merge). The Chief answered that it
  could not apply it, being read-only on main: the merge card had buttons for a side, "reconcile
  again" and "send back", but no action carried the owner's own words to the merge, and the Chief
  read the project's session rules (CLAUDE.md/AGENTS.md) as its own.
- Fixed: chat action `reconcile_merge` (branch, guidance) shows a "Resume the merge" card;
  `merge_owner.reconcile(..., guidance)` requeues the merge with `merge_guidance`, which
  `chief_merge._ask_chief` adds to the merge brief (`chief_merge_owner_guidance`); cleared when
  the merge completes or the branch is sent back. The chat prompt says the project's session rules
  are for Bots and coding sessions. Guards:
  `test_the_owners_decision_written_in_the_chat_resumes_the_merge_and_reaches_it`,
  `test_the_owners_decision_for_the_merge_is_in_the_chiefs_brief`. Tier: T1.

## FIXED (2026-10-30): a provider refusal mid-merge lost all its resolutions

- The issue-group-31-HYGIENE merge (24 conflicts, 13 split router files, 47 both-sides files)
  started 00:38. About 01:22 Codex refused ("Selected model is at capacity"); the Chief's backup,
  Claude, ran with a one-hour limit and a tool list without Python or Docker, produced nothing and
  timed out at 02:22. The failed call kept nothing, so the next attempt started from scratch:
  about 1 h 45 min lost.
- Fixed: `chief_merge._keep_on_failure` saves every resolved, staged file onto the run
  (`merge_saved`) when a merge call raises, and the next attempt restores it as it does after an
  owner decision. Owner 30 Oct: Codex only; `[planner] fallback_agents = []` and every Bot's
  `allowed_harnesses = ["codex"]` on linuxOX and VM 1, so a refusal waits and retries Codex.
  Guard: `test_a_failed_merge_call_keeps_what_was_resolved_for_the_next_attempt`. Tier: T1.

## FIXED (2026-10-30): merges filled the work disk with test copies nothing removed

- /media/oz/work reached 99% (1.4 GB free): /media/oz/work/tmp/tessallite-bot held 29 GB, one
  1-3.5 GB folder per attended merge and repair round since 28 Oct. A merge runs in the service,
  so its agent inherited the service's TMPDIR and wrote its test copies, databases and logs there;
  the job scratch cleanup covers Bot jobs only.
- Fixed: `chief_merge.attend` gives the merge agent its own TMPDIR (`merge-scratch-<id>`, through
  the new `env` of `harness_limits.run_chief`) and removes it with `job_sweep.remove_scratch` when
  the call ends, whatever the outcome. The existing leftovers were removed by hand. Guard:
  `test_the_merge_works_in_its_own_temporary_folder_and_it_is_removed`. Tier: T1.

## FIXED (2026-10-30): merges were repeated to repair failures already proved older

- The merge of issue-group-29-DOCS finished at 23:28 with no failure caused by the merge (every
  remaining query-router, gateway and optimizer failure replayed identically on the
  integration-work commit and kept in the tracker), but reported its focused tests as not passed.
  `chief_merge._check` treats that as a problem, so a repair round started and spent over 30
  minutes repairing older test-setup failures inside the merge.
- In the chat, the owner said "proceed, commit and push when done"; the Chief tried to do it
  itself and answered about read-only sessions and worktrees.
- Fixed (`data/loop_prompts.toml` `chief_merge`, `chief_merge_repair`): a failure proven on the
  target commit without the merge does not fail the merge; it stays in the tracker and is not
  fixed in the merge, and the merge reports passed. `data/chief_prompts.toml`: the merge commits
  and pushes itself; the Chief never takes it over from the conversation and tells the owner so.
  Guard: NONE - prompt wording; the behaviour is the model's. Tier: T1.

## FIXED (2026-10-29): fixer bots rewrote the owner's constitution rules on a plan-only branch

- docs/pocket-demand-rules held only the owner's pocket rules (constitution 4.19-4.21) and the
  group 34 plan. The review judged the plan as delivered code ("whole-model pockets cannot be
  served today", 4 HIGH), and two fixers "fixed" it in three commits: rule 4.19 became
  "Reserved", 4.20 and the help page were rewritten, and the plan grew by 220 lines. No owner
  decided any of it. The branch was withdrawn from the loop (a stub of group 34).
- Fixed (`data/loop_prompts.toml`): the review prompts review a plan as a plan and mark a finding
  that needs an owner document changed ("owner decision:"); the fix prompt forbids changing the
  constitution, governing rules, recorded decisions, answered questions or plans for unbuilt work,
  and has the fixer push nothing and ask instead; the Chief's fixer-question prompt classes every
  such answer as a product change, so `loop_questions.ask_chief` sends it to the owner.
- Also fixed: a branch whose newest run is withdrawn (SUPERSEDED) showed on the board and the
  live network as "Waiting for its review"; `narrator.loop_board` now leaves it out. Guard:
  `test_a_withdrawn_branch_is_not_on_the_board`. Tier: T1.

## FIXED (2026-10-29): the Chief in the chat could not tell a working merge from a stalled one

- 13:25 the owner asked what happened to the merge of issue-group-13-EVIDENCE; the Chief
  said it was "still marked running, awaiting the merge tool's result". The merge agent was
  working (26 minutes in, focused tests running, 6 failures being checked against the base
  commit), but the chat's facts carried only the run's state.
- Fixed: the merge records where its log is (`merge_log`), and `chief_merge.in_progress`
  puts each attended merge's start, last log time and latest meaningful lines in the Chief's
  facts (`[merge_activity]` in `data/loop_prompts.toml`). Guard:
  `test_the_chief_in_the_chat_sees_what_its_running_merge_is_doing`.

## FIXED (2026-10-29): the software check blocked merges that needed a judgement call

- Owner: for two days the tool's checks fought the Chief's merges. Every check problem was a
  block: a file the merge needed, or tests that failed for reasons the Chief had traced to the
  parent branches, stopped the merge or turned it into a list of files.
- Fixed: after the repair rounds, a judgement problem (unnamed file changed, focused tests not
  all passing, a file differing from the owner's chosen side) posts a confirmation card with
  the Chief's view; "commit as it is" restores the Chief's saved work and commits it without
  asking it again; "change it first" hands the Chief the problem with its saved work. Only
  mechanical faults (unmerged path, conflict marker, unstaged change) stay errors. Guards:
  `test_a_resolution_that_changes_other_files_or_fails_its_tests_goes_to_the_owner`,
  `test_a_judgement_call_asks_the_owner_to_confirm_and_confirming_commits_it`.

## FIXED (2026-10-29): the Chief answered questions with plans instead of answers

- Recurring (owner): asked whether the constitution breaks a merge tie, the Chief replied that
  the facts did not include the constitution and offered a read-only investigation plan that
  waited for Start; no answer came. The chat Chief ran in an empty private folder with "use
  ONLY the RECORDED FACTS", so anything needing a read became a Bot's plan.
- Fixed: the chat Chief runs read-only in the project's checkout; its rules say to investigate
  and answer a question in the reply, to read documents, code, git history and the named
  reports itself, and to propose a plan only for work that changes code or runs tests. Guard:
  `test_the_chief_works_in_the_projects_checkout_and_its_prompt_says_to_answer`.

## FIXED (2026-10-29): finished jobs' worktrees filled the disk

- /media/oz/work reached 100% (562 MB free): atlas's seven finished job worktrees and its
  scratch folder held about 11 GB. Test containers write root-owned files (PostgreSQL data,
  pytest output), so git could not delete the worktrees; the fallback deletes them through a
  container, but the service's PATH lacked /snap/bin, where Docker lives on linuxOX, so every
  fallback and every retention sweep failed with "No such file or directory: 'docker'".
- Fixed: /snap/bin added to the service PATH (installed unit and deploy/systemd template).
  Cleared by hand: the leftovers removed through a container, git's worktree records pruned;
  the one leftover whose unsaved work was over the patch limit (P-20261027-065, 27 Oct) was
  archived to its job folder first. Disk back to 80%.

## FIXED (2026-10-29): one contradiction put every merge file on the owner's card

- OPTIMIZER (16 files) and FRONTEND-PANELS (29 files) reached the owner although only one or
  two files truly contradicted: the reconcile rule said "change nothing" on any contradiction,
  so the Chief undid its work and every file was listed. Fixed: the Chief settles a
  contradiction from the constitution, governing documents and answered decisions first;
  only an unsettled file is a "contradiction" for the owner; every other resolution is saved
  and restored on the next attempt when neither branch moved. Guard:
  `test_only_a_contradiction_reaches_the_owner_and_the_resolved_files_are_kept`.
- The Chief's messages to the owner stand on their own: plain language, no earlier context,
  file or function names; decisions asked are product or session decisions (owner, 29 Oct).

## FIXED (2026-10-29): a merge died an hour in on a prompt written for newer code

- 16:15: the issue-group-13-EVIDENCE merge (started 15:17 on aa44252) failed with
  `KeyError: 'progress_file'` and was released to start again. e1ec319 was committed while it
  ran; its loop_prompts.toml added the `{progress_file}` placeholder, the running service read
  the changed file at once (content files reload on change), and the old code rendered the
  repair prompt without that value. An hour of merge work was lost.
- Fixed: `content.pin_code` pins the commit the service runs (service_state.record_running);
  while the checkout is that commit a changed file is read at once, but once a newer commit is
  checked out the service keeps what it read until it restarts onto it. Shipped data files are
  read at start. Guard:
  `test_a_file_committed_for_newer_code_waits_for_the_restart_and_an_edit_does_not`.

## FIXED (2026-10-29): the Chief in the chat could not follow a running merge

- The owner asked about the merge of issue-group-13-EVIDENCE; the Chief answered from the
  merge log's last lines, which were Issue Hub command help, and could not say what the merge
  had done. Reviews and fixes report STEP lines that go on their task; the merge ran as a
  direct agent call with no job, so its task never got steps and the chat saw only the log.
- Fixed (owner: follow the merge as a task): the chief_merge prompt has the Chief append a
  STEP line to a progress file as it finishes each step; `in_progress` gives the chat those
  steps, and the merge records them on the merge step's task when it answers. Guards:
  `test_the_chief_in_the_chat_sees_what_its_running_merge_is_doing`,
  `test_the_merge_reports_its_steps_on_the_merge_task`.

## FIXED (2026-10-29): the tessallite loop merged 9 branches in 3.5 days

Measured from the loop's records, 26-29 Oct: 98 branch reviews, 73 fix rounds, 9 merges;
252 h queued for a review, 292 h in fix rounds; 33 reviews and 362 h after a branch had first
converged. Causes and outcome:

- Converged branches reviewed again: a merge conflict sent the branch to a fixer, who merged
  the integration branch in, and the branch was reviewed again, often finding HIGHs in the
  absorbed code; OPTIMIZER converged three times. Removed with the attended merge (28 Oct)
  and the Chief finishing merges itself (aa44252); no such review since 28 Oct 16:00.
- An out-of-scope finding never cleared: the fixer registered it as another group's work, the
  next review reported it again, and the Chief sent the branch back (DRILL-REST: F7 and F8 for
  six rounds, four of them pushing only notes). Fixed: `OUT_OF_SCOPE:` lines are kept in the
  run and the next review does not count them; small ones are fixed; CI and test-fixture
  problems are always fixed on the spot. Guard:
  `test_a_fix_round_hands_on_its_out_of_scope_findings_and_its_handout`.
- Fixers rotated without context: the next fixer now gets the previous fixer's whole session
  handout and is told to trust it, not to verify or explore again.
- Open, not changed: 23 of 148 review jobs and 52 of 177 fix jobs stopped without a result
  (provider usage limits, an unsupported model name on 26 Oct, timeouts, machine alex
  unreachable); 5 commits were reviewed to completion twice. The integration gate (merges wait
  for a trusted integration branch) stays as the owner's safety rule.

## FIXED (2026-10-29): a merge that needed one more file went to the owner as ten contradictions

- 14:52: Elkabeer resolved issue-group-23-OPTIMIZER's 10 conflicts and added
  `0276_merge_optimizer_period.py`, the migration that joins the two branches' migration heads.
  The prompt said "change no other file" and `_check` refused any unlisted file, so software
  rejected the merge, and `attend` posted the rejection as a "contradiction" on every conflicted
  file: the owner saw a list of conflict files instead of a question.
- Fixed (owner: Elkabeer does the merge himself, as if the owner had asked it): the Chief may
  change a file the merge needs when it names it in `also_changed` with why; a check problem
  goes back to the Chief for `merge_repair_rounds` repairs; a problem left after them posts the
  `unfinished` card, which names the problem. Guards:
  `test_a_file_the_merge_needs_is_added_when_the_chief_names_it`,
  `test_the_chief_repairs_what_the_check_found_and_the_merge_completes`,
  `test_an_unfinished_merge_names_its_problem_not_contradicting_files`.

## FIXED (2026-10-29): a reconciled merge was refused for the files it was asked to reconcile

- 12:59: Elkabeer reconciled group-32-issue-intervension (8 conflicts, 29 files checked,
  focused suites passing), and software refused it: "files outside the conflicts changed",
  listing files both sides had changed that git merged cleanly. `chief_merge.attend` removed
  the reconcile files from the guarded set, and `_check` then counted every unguarded file
  that was not conflicted as added. Introduced with `chief_reconciles_deep` (e338bc0).
- Fixed: `_check` takes the reconcile files and counts neither them as added. Guard:
  `test_a_file_both_sides_changed_cleanly_may_be_reconciled_and_needs_its_tests` (fails on
  the old check).

## FIXED (2026-10-29): the owner could answer a Bot's question only with the Chief's options

- Faza3's F12 question offered A or B; the owner's answer was neither (union the predicate
  variants into one pocket up to the row limit), and nothing carried free words to the Bot.
- Fixed: the Chief's `answer_fixer_question` action drafts the owner's answer on a card; "Send
  it" continues the waiting run with it (`chief_actions._fixer_answer_card`). Guard:
  `test_the_owners_own_words_reach_the_fixer_after_they_confirm_them`.

## FIXED (2026-10-29): Bots on remote machines did not find tools in ~/.local/bin

- At 02:54 Faza3 on cleo reported "the `issue` CLI is not installed", so no Issue Hub record
  was updated. It is installed at `/home/oz/.local/bin/issue`, but the worker starts through
  a non-login SSH command (`coordinator._start_command`) whose PATH lacks `~/.local/bin`
  (cleo's `.profile` adds it only for login shells).
- Fixed: a machine's `path_prepend` folders go before PATH for both launch kinds; cleo has
  `path_prepend = ["/home/oz/.local/bin"]`. Guard: `tests/test_worker_start.py`.

## FIXED (2026-10-29): the stop test could read the agent's pid file before it was written

- `TestStop.test_stop_ends_the_worker_and_the_agent_it_started` failed once in a full parallel
  run and passed alone: it waited only for `agent.pid` to exist, and the child creates the file
  before writing the pid. Fixed: the test waits until the file holds the pid.

## CHANGED (2026-10-29): the Chief of Staff reconciles deep merge conflicts itself

- Owner, 29 Oct: Elkabeer reconciles a deep conflict, keeping both sides' intents, and asks
  the owner only when both cannot hold together (`chief_reconciles_deep` in
  `data/loop_prompts.toml`; prompts `chief_merge_reconcile` and `chief_merge_deep_owner`).
  Tests are required for every file it rewrote, including ones git merged without a conflict.
  The five branches waiting since 05:10 on linuxOX were sent back to it.

## OPEN (2026-10-29): decision cards stay open after their subject is settled

- linuxOX has 24 open cards from 26-28 Oct whose subject no longer waits: "Switch on the
  tessallite loop?" (it is on), two copies of nine "Add <branch> to the tessallite loop?" cards
  (every branch is in the loop), and two cards about alex being unreachable. Nothing retires a
  card when what it asks about is settled another way (`conversation.resolve` is only called
  by its own button). Not fixed yet; the owner decides whether to retire such cards.

## FIXED (2026-10-29): one merge card per deep file flooded the chat; the Chief could not see them

- Between 04:48 and 05:10 five converged branches met deep conflicts merging into
  integration-work, and the Chief posted 28 decision cards, one per file
  (`merge_owner.ask_files`). Asked about them at 06:30, the Chief said the records omitted the
  conflict details: the facts held file names only, and the whole facts text was cut at a
  hard-coded 16000 characters (`web/chief_front.py`), with the merge decisions near its end.
- Fixed: one card per branch listing every deep file with its notes; buttons let the Chief
  reconcile both sides in the merge (`merge_owner.reconcile`, `chief_merge` with
  `merge_reconcile`, prompt `chief_merge_reconcile`), keep one side for every file
  (`choose_all`) or send the branch back. The notes are kept on the run and are in the Chief's
  facts; what waits for the owner comes first in the facts, and the cut lengths are
  `[facts] recorded_chars` and `routine_chars` in `data/chief_prompts.toml`. The open cards on
  linuxOX were regrouped by `deploy/migrations/2026-10-29-one-merge-card-per-branch.py`.
  Guards: `test_the_owner_keeps_a_side_and_the_chief_merges_without_a_review`,
  `test_the_owner_lets_the_chief_reconcile_the_deep_files_in_the_merge`,
  `test_a_deep_file_the_owner_lets_the_chief_reconcile_is_merged_once_its_tests_pass`.

## FIXED (2026-10-29): a fixer's question card showed its STEP lines, not the question

- At 02:54 Faza3's question on issue-group-22-DRILL-REST reached the owner as
  "l or configure the `issue` CLI ..." followed by 15 STEP lines: the card showed the last 1200
  characters of the fixer's message, and the STEP report (added 28 Oct) comes last. The Chief's
  facts did not list fixers' questions at all, so at 04:28 it said the question was missing.
- Fixed: `loop_questions.asked()` drops STEP lines (they are recorded on the task) before the
  card and the facts take the end of the question (`owner_question_chars` in
  `data/loop_prompts.toml`); `loop_questions.waiting()` puts the open questions in the Chief's
  facts. Guard: `test_the_owner_and_the_chief_see_the_question_not_the_step_lines_after_it`.

## FIXED: the web tests used the live service's state folder for their test machine

`tests/test_web.py` gave its `localtest` machine no `remote_state_dir`, so it defaulted to
`~/.local/share/tessallite-bot`, the state folder of the service running on the same computer.
Test jobs wrote their folders there (six `T-...` job folders found in the live folder) and every
test shared the live service's machine lock; with the suite in parallel, two tests contended
for that lock and one failed now and then. Fix: the test machine's state folder is in the test's
own temporary folder; the left-over test folders were removed.

## FIXED: merged branches stayed in the live network

`web/static/live-network.js` drew every branch's newest routine run, a finished (merged) one as a
dimmed tile, so the network kept growing with branches no longer in the loop. Fix: it draws only
branches still in a routine.

## FIXED: the live network showed a changed tool as it was when the run started

`operations._scenario_run` took a step's adapter and label from the tool contract pinned in the
run's snapshot, while the loop driver runs the tool as configured now. After the 28 Oct migration
(`integration_merge` from `git_merge` to `chief_merge`), a branch being merged by the Chief of Staff
was drawn without its merge connection and read "Waiting for its review". Fix: the feed uses the
configured tool; the pinned contract only for a tool no longer configured.

## FIXED: a restart asked while paused dropped the pause

`service_state.request` replaced a pause with the restart request, and the restart cleared it, so
the service came back working. `setup.sh` step 9 asks for a restart whenever the checkout has new
code; on VM 1 (28 Oct) this would have started routine steps on settings not yet migrated. Fix: a
restart asked while paused restores the pause once it is fulfilled (`service_state._restarted`).

## FIXED: the 28 Oct settings migration could leave "trusted" without a severity guard

`deploy/migrations/2026-10-28-attended-merge.py` moved `trusted` out of `clean_outcomes` but added
it to `approving_outcomes` only when that list was exactly `["ready_to_merge"]`. A routine with
another approving outcome (the sample seed's `["ready"]`, linuxOX `workday_loop_seed`) then let
the Chief of Staff answer `trusted` with HIGH findings open. The same migration chose the steps
that get the review test rule by their wording, so it put the rule on two fixer steps and missed
reviews whose task does not mention tests; and joined it without a full stop. Fix: the lists are
edited as lists; the rule goes on every step whose tool is a review (adapter `gpt_bridge`) and
off every other step. The shipped seed and the VM 1 template were brought to the migrated form
(the template's `tessallite_loop` lacked `converging`).

## FIXED: ending a job could stop another run of the same job id

`worker.py` marked a job's processes with `TESSALLITE_BOT_JOB=<plan>:<job>` and stopped every
process with that marker when the job ended (`job_sweep.stop_marked`). Plan ids are dated
(`T-YYYYMMDD-NNN`), so two controllers using one machine, or two runs of one job, share the
marker and one run's end stops the other's agent. Found when the tests ran in parallel: agents
of other tests were killed (exit -15). Fix: the marker carries a per-run id.

## FIXED: the test suite took over five minutes

Every state database commit in the tests waited for a disk flush (the test folders were on
disk), and the suite carried ceremonial and duplicate tests. Fix: `tests/conftest.py` keeps
test folders in `/dev/shm`; ceremonial, duplicate and cannot-regress tests removed; the suite
runs in parallel (`pytest-xdist`, `-n auto` in `pyproject.toml`): about 22 s for 396 tests.

## FIXED: a Chief of Staff decision step with no review report fails instead of deciding

On VM 1 (28 Oct 17:35) the owner made `branch_queued` of `tessallite_bot_loop` a Chief of Staff
decision. `loop_adapters.decide` required a review report on the run and raised without one, so a
newly enrolled branch failed its first step; this lane put the step back on the review at 17:47,
which undid the owner's change on the Automation page. Fix: the decision stands on the branch's
latest review task while no fix task has pushed to the branch since, in this run or an earlier
run of the routine (`loop_adapters.current_review`); an earlier run's review travels with the run
to the next steps. A routine need not review: without a standing review the Chief of Staff decides
by the step's task. The merge step merges the branch as the run last recorded it (its review, its
fix's push, or its enrolment) and refuses when another lane pushed since (`loop_git.BranchMoved`).
The owner's change was restored.

## FIXED: the Chief of Staff could not draw a saved routine again

The chat drew a routine only as a proposal (`design_routine`, with Save, Change and Discard).
Asked to show a saved routine, the Chief of Staff had no way to draw it. Fix: action
`show_routine` draws the saved routine as it is now.

## FIXED: agents started subagents, each in a worktree of its own

On 28 Oct the fixers' Codex and Claude sessions started subagents, and each subagent worked in an
isolated worktree of its own: work outside the job's worktree, more disk and more provider use.
Nothing told an agent to work alone, and both harnesses allow subagents by default (Codex feature
`multi_agent`, Claude Code tool `Agent`). Fix: every agent call gets `[workspace] agent_rules`
(`data/roles.toml`): the worker adds it to every job prompt (fixes and GPT reviews,
`worker.py`), `harness_limits.run_chief` to every Chief of Staff call; the shipped Codex harness
runs with `--disable multi_agent` and Claude Code with `--disallowedTools=Agent`; the 28 Oct
migration adds both to a live settings file.

## FIXED: job worktrees and the harnesses' own files filled the disk

On 28 Oct cleo's `/work` was 96% full with 42 GB in one Bot's `scratch` folder: the project rules
told every fixer to keep temporary files, caches and test-container data in `../scratch`, shared
by all of the Bot's jobs and never emptied. Fix: each job gets `scratch/<plan>_<job>` (TMPDIR
points there, the agent is told its path, `data/roles.toml` `[workspace]`), removed when the job
ends (`job_sweep.remove_scratch`); older entries are swept after `kept_worktree_hours`; the
project rules name the job's folder.
On 28 Oct `/media/oz/work` was 99% full: 16 GB of finished fix worktrees on linuxOX
(`worktrees/bots/*/P-*_J1`, one full Tessallite checkout each, 41 of them). 16 were stopped by
files a test container wrote as root: `git worktree remove` failed with "Permission denied", git
kept its record, and `job_sweep.remove_orphaned_worktree` then refused because git still knew the
worktree (it assumed git drops its record first; it does not). One finished job left untracked
files, which git refuses without `--force`. Worktrees kept for unsaved work (a 22 MB patch over
`wip_patch_max_bytes`) or left without a result were never reclaimed. Codex's own
`~/.codex/thread_history_1.sqlite` (2.2 GB) and Claude Code's `~/.claude/projects` grew with
every job. Fix: `worker.py` saves a finished job's leftovers to `wip.patch` and then removes the
worktree; `job_sweep.remove_left_worktree` removes a folder git accepted removing (or that git
dropped) through `leftover_cleanup_image`, then prunes git's record; `sweep_kept_worktrees`
removes kept worktrees after `[worker] kept_worktree_hours` (48) at the next job on the machine;
the shipped Codex and Claude harnesses run with `--ephemeral` and `--no-session-persistence`.

## FIXED: a converged branch that conflicts is sent through fixes and full reviews again

`merge_into_integration` is a plain git merge by the controller; a conflict goes to
`resolve_conflicts`, a fixer on the full fix instruction (`loop_adapters.start_fix`,
`data/loop_prompts.toml` `fix_conflict`), which also works on the report's MEDIUM findings, and
then to `branch_queued`, a full review. The re-review waited up to 4 h, the integration branch
moved, and the merge conflicted again: OPTIMIZER 3 times, FIELDLIST 2 times (26-27 Oct). The
re-review also measured the integration branch's merged code as the branch's own change and
reported other branches' findings against it. Fix (owner's decision, 28 Oct;
docs/decisions/questions/questions_merge-flow.md): the Chief of Staff attends every merge
(`chief_merge.py`); a straightforward conflict it resolves and tests, a deep one goes to the
owner (`merge_owner.py`); no full review of a converged branch; the merged branch's MEDIUM and
LOW records go to the integration fixer, and the integration branch is trusted only once
converged. `resolve_conflicts`, `fix_conflict` and `loop_git.merge_into` are gone.

## FIXED: a routine can give a step to a role that does not allow it

`data/roles.toml` gives `merge` to the Chief of Staff only, but the routine's `resolve_conflicts`
step tells a fixer to merge the integration branch. Roles guide by prompt only; nothing checks a
step's tool against the roles of the member who runs it. Fix: `data/roles.toml` `[step_actions]`
names the action each step adapter needs and who carries it out; `roles.check_steps` refuses a
routine that breaks it when the settings load. Merges are the Chief of Staff's (`chief_merge`).

## FIXED: asking the Chief of Staff to retry held branches offers buttons that always fail

`data/chief_prompts.toml` describes `enrol_branch` as the way to retry a blocked run, but a
branch whose run is queued (held by a provider limit) is refused as "already active"; there is
no action that clears `hold_until`. Seen 28 Oct: two rounds of nine failing cards. Fix: the
Chief's facts list `held_runs`; its action `retry_held` offers them on a card and **Retry now**
clears the holds (`scenario_runs.clear_holds`); `enrol_branch` is described for stopped runs only.

## FIXED: a run held by a provider limit waits although another Bot could take it

`LoopDriver._acceptor` (`loop_driver.py`) refuses a run with a future `hold_until` before it
looks for a free Bot. Holds recorded before `harness_limits.py` (27 Oct) kept nine runs waiting
until 2 Nov although the limit had ended; they were cleared by hand on 28 Oct. Fix:
`LoopDriver._hold_bypassed` lets a held fix go when a Bot has a harness no limit holds, and a held
Chief of Staff step when one of its harnesses is free; the in-memory pause after a hold is
`harness_switch_retry_seconds`, not the whole limit.

## FIXED: a machine that cannot receive jobs keeps being given them

On 28 Oct alex's WSL stopped answering (`0x8007274c`); from 12:57 to 13:22 the loop sent a fix
there about every 3 minutes, each failed delivery used one of that branch's provider or machine
error retries (`max_transient_attempts`), and the branches were tried one after another. Fix: a
machine error uses none of the branch's retries; `machine_fault_limit` failed deliveries in a row
set the machine aside for `machine_set_aside_seconds` (`LoopDriver._machine_failed`), its Bots
get no fixes meanwhile, and the Chief of Staff tells the owner once.

## OPEN: fix rounds can add more blocking findings than they remove

On VM 1 (28 Oct) each fix round of `bot-integration` added about 960 lines, and the review after
the second round found 4 HIGH (2 before), three of them in the module the fix created. No limit
applies to fix rounds for blocking findings. Questions for the owner:
docs/decisions/questions/questions_fix-convergence.md.

## FIXED (2026-10-28): every merge was handled twice

- On VM 1 at 14:07 the merge of `enhancement` into `bot-integration` recorded "enhancement merged;
  waiting for review" twice. `loop_driver._run_threaded` applies a merge's consequences (untrust
  the integration branch, open or extend the batch, queue its review) before the step is recorded,
  so a crash cannot leave it trusted; `_finish` then applied them again. The batch had a guard
  against the second pass (`merge_batch.note_merge`), the trust record did not.
- Fixed: `_finish(..., handled=True)` for a merge skips the second pass. Guard:
  `tests/test_merge_batch.py` `test_a_merge_untrusts_the_integration_branch_once` (fails without
  the fix). Tier: T1.

## FIXED: a settings section the program does not read was accepted without a word

`config.load` reads only the sections it knows and ignores any other top-level table, so a
leftover or misspelt section stayed in the file looking as if it had effect (the live file has a
`[gpt]` table nothing has read since review harnesses moved to `[agents.<id>]`). Owner, 27 Oct:
warn. Fix: `Config.ignored_sections` (against `config.KNOWN_SECTIONS`); every Settings page shows
them in a notice, `/api/settings` returns them and the service prints them at start.

## FIXED: a settings file changed outside the service waited for a restart

Only a save through the service applied at once; a restored backup or an edit by hand needed a
restart, and VM 1's restarts were done by killing the process. Fix: `config_watch.refresh` before
every scheduler pass and every Chief of Staff action (modification time and size); an invalid
file keeps the running settings and is recorded once; the Chief of Staff's `reload_settings`.

## FIXED: a usage limit on one harness stopped the whole team for days

VM 1's Bots and its Chief of Staff all used one Codex account; from 27 Oct it was out of usage
until 2 Nov, and every fix and decision waited, although the Bots allow Claude too. Fix:
`harness_limits.py` records a refused harness per machine until the provider's time; fixes move
to the Bot's next allowed harness and the Chief of Staff to `[planner] fallback_agents`.

## FIXED: restarting the service meant killing it

A deployment pulled new code but kept running the old one until someone killed the process, and
only while no job ran. Fix: `service_state.py` (drain, pause, resume; the service records the
commit it runs), `tessallite-bot service`, `/api/service`, the Chief of Staff's `pause_work` and
`resume_work`; VM 1's `setup.sh` asks for a clean restart when the checkout moved on. The restart
ends uvicorn from inside, not by a signal: a SIGTERM exit (status 143) is not restarted by
systemd's `Restart=on-failure`.

## FIXED: the VM 1 configuration template no longer loaded

`deploy/oracle-vm1/config.template.toml` still set `[chief].role`, which the program refuses since
the Chief of Staff's role became fixed (69e8bd2). The live VM 1 file had lost the key through a
settings save, so nothing showed it, but a fresh install (setup.sh step 6 copies the template)
would not have started. Nothing loaded the shipped templates. Fix: the key is removed;
`test_setup.TestShippedConfigurations` loads `config.example.toml` and every
`deploy/*/config.template.toml`.

## FIXED (instruction): fixers were told MEDIUM and LOW findings were optional

The fix prompt said "Fix every CRITICAL/HIGH finding ... Fix lower findings when the fix is small
and safe", so minor findings were often left: of 194 loop-registered Hub records on 27 Oct, 105
were open, about 60 of them MEDIUM/LOW on branches already merged. The owner's rule: every finding
within the branch's task is addressed; MEDIUM and LOW only do not block the merge. Fix: the fix
prompt and the fixer role say so; out-of-scope findings are recorded as such in the tracker.
Follow-up (owner's choices): a fix job is given the open records near its work, including merged
branches' (`issue_hub.open_records`); the integration branch's minor findings are fixed while it is
trusted (`trusted_with_findings`, at most `max_minor_fix_rounds` per batch).

## FIXED: with the Chief of Staff's model out of quota, clean branches could not merge

From 27 Oct 10:10 every review stopped at the Chief of Staff's decision (Codex usage limit until
2 Nov), including group-33 with no findings and DRILL-REST with one MEDIUM, although the
routine's own rules settle both. Fix: `loop_adapters.policy_outcome` and
`loop_driver._decide_by_policy` take a decision the rules leave to one outcome when the Chief of
Staff's model refuses for a provider reason; merges and GPT reviews do not need Codex.

## FIXED: a usage limit lasting days would have stopped every branch within hours

On 27 Oct at 09:45 Codex refused with "You've hit your usage limit ... try again at Nov 2nd,
2026 6:04 AM." The Chief of Staff and all three fixers run on Codex. Fixes were retried every 30
minutes and would stop after six provider errors (three hours); the Chief of Staff's refused
decisions counted as ordinary failed attempts and would stop runs after three. Fix: the reset
time is read (`loop_adapters.retry_at`) and the run is held until then without using a retry
(`hold_until` on the run, honoured after a restart); a refused decision raises
`ProviderError` and is held the same way.

## FIXED: a branch approved seconds after a batch review started waited a whole review

On 27 Oct OPTIMIZER's review ended at 09:01:13 and freed the reviewer; the batch review of
ui-design-update took it at once, and the Chief of Staff approved OPTIMIZER at 09:01:32, too late
to join. Fix: the batch stays open while a branch is at a Chief of Staff step with an outcome that
leads straight to a merge (`loop_driver._close_merge_batches`).

## FIXED: branches without fix rounds waited hours for a review

Branches that had spent more fix cycles always went first. With one GPT reviewer and nine
branches waiting, group-32 and group-33 (one cycle) had waited from 02:06 to 05:36 on 27 Oct
and FRONTEND-PANELS from 02:34. Fix: `max_queue_wait_minutes` (90, `data/loop_prompts.toml`):
past it a branch goes first after the integration branch, the longest-waiting first
(`scenario_runs.claim`).

## FIXED: after a restart, a step re-read the plan of the step before it

At the 04:43 restart (27 Oct) DRILL-REST was at the Chief of Staff's decision; its context still
held `loop_plan` from the review before it. Recovery reattached that plan, read the old review
again (its findings were registered twice, with the same records), then tried to finish the
decision as a plan step and raised `KeyError: 'chief_of_staff'`, leaving the run claimed with
nothing running. The same stale reference caused the four leaked review claims at 02:00.
Fix: a tracked plan records its step (`loop_plan_step`, the run's transition count) and recovery
reattaches only a plan of the current step, for a step that runs plans
(`loop_driver._recover`, `PLAN_PURPOSE`); plans tracked before the change are reattached when
their job is of the step's kind and still running.

## FIXED: a fix that pushed and then ran out of time counted as a failed attempt

Hagras pushed the SQL-DIALECT fix (74512fc) and kept running the full suites until the two-hour
limit (27 Oct 04:40). The loop read only the job's state (timed out), counted a failed attempt
and queued another fix instead of reviewing the pushed commit. Fix: `collect_fix` sends the
branch to review when the timed-out job's own final commit is the branch tip and builds on the
reviewed commit (`_pushed_before_time_ran_out`).

## FIXED: a branch ready minutes after a batch closed waited a whole review; a merge was listed twice

On 27 Oct AGENT-SVC merged at 04:14 and the batch closed; OPTIMIZER became ready at 04:24, while
the batch review had not started (it then waited 30 minutes after a provider error), and had to
wait for that review. The batch also listed AGENT-SVC twice: the merge outcome is handled before
the step is recorded and again while recording it. Fix (`merge_batch.py`): a branch joins any
batch whose review has not started, the batch's open state follows whether a merge runs or a
ready branch waits, and a merge already recorded is not added again.
ChatGPT side: when the model menu is missing (page still loading), the review opens a fresh chat
and tries once more (chatgpt-cli `8464e7a`).

## FIXED: a routine change did not reach the branches already in it

Each run keeps a copy of its routine from when it was queued, and nothing refreshed it, so the
conflict route added on 27 Oct 03:40 reached none of the 14 open runs, including the four
conflicting merges. Fix: `scenario_runs.adopt_definition`, called by the loop driver when the
configuration changes; a run whose current step was removed keeps its copy, and pinned tool
contracts stay pinned.

## FIXED: a branch that conflicted with the integration branch was retried and then stopped

At 03:23 on 27 Oct the first merge batch found CI-GATES, AGENT-SVC, OPTIMIZER and DEMO-DEPLOY
in conflict with integration-work. A conflict counted as a passing failure: the merge was
retried after a pause and the run stopped after three attempts, although retrying cannot
change a conflict. Fix: `loop_git.MergeConflict` names the conflicted files; a merge step that
declares the optional outcome `conflict` sends the branch there (`loop_driver._run_threaded`),
and the fixer is told to merge the integration branch in and resolve the files
(`fix_conflict` in `data/loop_prompts.toml`). The Tessallite loop routes it to
`resolve_conflicts`, then review, then merge.

## FIXED: ready branches waited for one integration review each

Each merge made the integration branch untrusted until its own review, so six approved
branches needed six reviews in a row (25-45 minutes each) before the last could merge.
Owner's standing instruction (27 Oct): merge all ready branches together and review once.
Fix: policy `merge_in_batches` (`merge_batch.py`, `loop_driver._merge_allowed` and
`_close_merge_batches`), on for the Tessallite loop.

## FIXED: a step that crashed while starting stayed claimed, and the next run was claimed too

On 27 Oct at 02:00 the linuxOX checkout was updated to new commits without a restart; the running
code read the new `loop_prompts.toml`, whose review prompt has an `{earlier}` placeholder it did
not fill, and every review start raised `KeyError`. Only `ConfigError` was caught, so each claimed
run stayed RUNNING with no job; the review capacity counts only started work, so the next queued
review was claimed 15 s later (four "Review started" lines, no Chrome). Fix: any error while a
step starts releases the run to the queue with the usual pause, and is logged
(`loop_driver._launch`). The four runs were returned to the queue and the service restarted on the
matching code. Deploying: pull and restart together; a pull alone mixes old code with new prompts.

## FIXED: a fix that timed out on its last attempt lost its saved work

When the third attempt of a fix ran out of time, the run stopped without the work the attempt
had saved, and enrolling the branch again started over (issue-group-11-SQL-DIALECT, 27 Oct 01:49,
two hours and a 132 KB patch). Fix: the stopped run keeps the saved work
(`loop_driver._retry_or_fail`), and enrolling the branch again resumes such a run at its step
with fresh attempts and the work (`scenario_runs.resume`). The SQL-DIALECT run was resumed so.

## FIXED: reviews failed with "Failed to connect to browser" on a busy linuxOX

nodriver gives Chrome under three seconds to open its debugging port; at load 16 with 1 GB free
Chrome often needs longer. Fix (chatgpt-cli `scripts/browser_engine.py`, also in the shared skills
copy): the Chrome left behind is closed and the start retried after a growing pause
(`CHATGPT_BROWSER_START_TRIES`, `CHATGPT_BROWSER_START_PAUSE`).

## FIXED: review findings were not registered in the Issue Hub until a fixer started, and never on approved branches

The loop itself did not register findings: it relied on each fixer following the project's
rules. Integration findings stayed out of the Hub for hours while the fix waited for a free
Bot (the 00:53 integration review's HIGH F1, fast-deploy tenant selection, was still missing
at 01:07), and MEDIUM/LOW findings on branches approved for merge were never registered (28 on
the six branches waiting to merge on 27 Oct).
Fix: `issue_hub.py` registers every finding when the review is read
(`loop_adapters.collect_review`), the fixer prompt carries the record IDs, repeat findings
keep their record (`hub_findings` table plus a title search), and `tessallite-bot hub-sync`
registers what was missed. Configured per project (`issue_hub_project`).

## FIXED: empty GPT reviews hid their reason (rate limit, busy browser, no answer within an hour)

- 11 GPT reviews on 2026-10-26 ended "the agent produced no output". 7 were the morning's model
  menu fault (fixed then). 1 (16:07) was ChatGPT's "Rate limit reached": a crash trace the tool
  printed while closing pushed that line out of the 12 lines the loop reads, so it counted as an
  attempt. 3 hit the 60-minute harness limit with nothing logged: the GPT wrapper waited without
  limit for the shared browser lock and for the answer, and printed its progress only at the end.
- Fixed: the loop reads the lines above a closing crash trace (`teardown_trace_starts`) and
  recognises provider errors in failed reviews too (`loop_adapters.collect_review`); "the ChatGPT
  browser is busy" and "Timeout waiting for ChatGPT response" are provider errors. chatgpt-cli:
  the browser's transport is closed before the event loop ends (unverified: not reproducible
  outside a real run), and a timeout is reported as one with the page's state instead of a
  partial answer. `~/.local/bin/GPT`: `--answer-timeout` and `--lock-wait` (the bot passes 2700
  and 600, under its 3600-second limit), progress shown live; `GPT-remote-review` and Cleo's
  `GPT-linuxox` pass them on. Verified: a review while another held the browser ended after 30
  seconds with "the ChatGPT browser is busy".

## FIXED: WSL on ALEX shut its distro down when idle, killing running jobs

- Found 2026-10-26 22:17: the integration fix on ALEX (P-20261026-114) was stopped after 3 minutes.
  The worker ran as a systemd user unit (survives the SSH session), but at 22:17:53 WSL shut the
  whole Ubuntu distro down (user manager to exit.target; init restarted 22:18:19). WSL counts a
  distro idle when no Windows-side session is attached; services inside do not count. The earlier
  hour-long job survived only because another session was open on ALEX. `loginctl` Linger is off.
- Done: ALEX switched off again; the lost attempt given back; "the worker process is gone" is now a
  machine error (`data/loop_prompts.toml` machine_errors), so it no longer uses a branch attempt.
- Open (owner's machine, needs approval): keep the distro running, either with a Windows scheduled
  task at log-on that runs `wsl.exe -d Ubuntu --exec sleep infinity` (no WSL restart), or
  `instanceIdleTimeout=-1` / `vmIdleTimeout=-1` in `%USERPROFILE%\.wslconfig` (applies after a WSL
  restart, which stops the demo stack briefly). Enabling lingering (`sudo loginctl enable-linger
  mothm`) needs ALEX's sudo password.
- Fixed 2026-10-26 without changing ALEX: while a WSL machine has jobs the coordinator holds an
  SSH session open to it (`machine_awake.KeepAwake`, `keep_awake`). Proved on ALEX with nothing
  else running in its WSL: a systemd-user job stayed active for 20 minutes and the distro was not
  restarted (init start 22:39:12 before and after). ALEX switched on again.

## FIXED: commands to ALEX failed intermittently: wsl.exe could not reach WSL

- Found 2026-10-26 20:18, the first fix sent to ALEX after the systemd-user launch fix
  (P-20261026-104, issue-group-13-EVIDENCE): "cannot deliver payload to alex:" with no reason;
  one of the branch's three attempts used. ALEX switched off again.
- Cause found: Windows' `wsl.exe` sometimes cannot reach WSL and, after about 30 s, prints "A
  connection attempt failed because the connected party did not properly respond" in UTF-16 on
  stdout, before anything runs in WSL. The bot read stderr only, as UTF-8, so the reason was
  empty. Measured: 2 of 20 delivery cycles failed; with retries, 6 of 20 needed one and 1 of 20
  still failed after three tries, some commands taking 2 minutes.
- ALEX at the time: Windows 2.8 GB free of 32 GB, the WSL VM using 9.5 GB, load average 5.6,
  8 containers and another Claude Code session running. No leaked wsl.exe processes from the bot.
- Done: `coordinator._run_remote` sends a command again when wsl.exe reports this failure
  (nothing ran, so it is safe; `[dispatch] wsl_launch_retries`, 2) and reads Windows output as
  UTF-16 and from stdout, so the reason is shown.
- Open (owner's machine): either free memory on ALEX, or run an SSH server inside WSL (own
  port, mirrored networking) so commands reach Linux without wsl.exe at all. ALEX stays off until
  one of them is done and a 20-cycle delivery test passes.
- Resolved 2026-10-26: the owner freed memory on ALEX (Windows 9.2 GB free); the 20-cycle
  delivery test then passed (0 failures, 1 retried, median 1 s) and ALEX was switched on again.
  If memory runs short again, the same failures return; running an SSH server inside WSL
  would remove wsl.exe from the path.

## FIXED: the Chief's model card put a model on the wrong harness, and said "done" before the owner confirmed

- Owner, 2026-10-26: "Switch Hazal20m to claude-opus-5-5 (harness Claude)". The `set_bot_model`
  action had no harness, so the card switched Hazal20m's model on its current Codex harness;
  the Chief's reply ("Doing both now") claimed the change before the button was pressed.
- Fixed: `set_bot_model` carries the harness the owner named, checks it is one the Bot's machine
  has, and saves preferred harness, model and effort together (`web/chief_actions._model_card`,
  `_save_bot_model`); the Chief's rules say a confirmed action is "ready for your confirmation",
  never done (`data/chief_prompts.toml`).

# Known issues

## FIXED: jobs on a Windows host (WSL) died when the SSH session ended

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
- Fixed 2026-10-26: `[machines.<name>] worker_launch = "systemd-user"` starts the worker as a
  transient systemd user unit (`coordinator._start_command`), which belongs to the user's
  systemd, not to the SSH session. Proved on ALEX with the exact command the coordinator sends:
  `nohup setsid sleep` was gone 15 s after the session closed; the systemd-user worker was
  alive, wrote its log, reported the right pid, and Stop's process-group kill ended it. ALEX's
  WSL runs systemd (`ps -p 1` is systemd).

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

## FIXED (deployed to Oracle VM 1 on 2026-10-26; linuxOX not yet): a provider capacity or rate-limit error throws away the fixer's work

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
- Fixed: the worker saves a failed writing job's work since its start commit as `wip.patch`
  (`wip_carry.save_wip`); `loop_adapters.transient_error` marks provider errors from the last
  lines of the agent output (`transient_agent_errors`, data/loop_prompts.toml);
  `loop_driver._retry_transient` uses `max_transient_attempts` and
  `transient_retry_after_seconds` and records `resume_from`; `loop_adapters._hand_on` gives the
  next fix job a `resume.json`, and the worker applies the patch uncommitted on the same start
  commit (`wip_carry.apply_resume`) and tells the agent in its prompt.

## FIXED (deployed to Oracle VM 1 on 2026-10-26; linuxOX not yet): a fixer's detached child processes outlive the job

- Found 2026-10-26 (P-20261026-036 on Cleo): the agent started test gates with
  `start_new_session=True` (`scratch/faza3/run-gate.sh`). After the agent exited they kept
  running with two `docker run` containers and two `tessallite-ci-pg-*` Postgres containers,
  next to the following job on a `max_jobs = 1` host. Removed by hand.
- `worker.py` waits only for the agent process. Root-cause fix: mark every process the job
  starts (an environment variable such as the job id, or a `systemd-run --user --scope`
  unit) and stop all of them, and containers labelled with the job, when the job ends.
- Related: the Bot scratch folder (`worktrees/bots/<bot>/scratch`) is shared by every job of
  that Bot and is never cleaned. OPEN, logged in docs/future_features.md.
- Fixed: the agent runs with `TESSALLITE_BOT_JOB=<plan>:<job>`; when it ends, and on Stop
  (SIGTERM now ends the worker through `finally`), `job_sweep.stop_marked` stops every
  process carrying the marker and `job_sweep.remove_job_containers` removes containers that
  started during the job and mount the Bot's folder (or the job worktree).
  `[worker] stop_job_processes`, `remove_job_containers`, `job_process_grace_seconds`.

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
## FIXED (deployed to Oracle VM 1 on 2026-10-26; linuxOX not yet): failed jobs' worktrees fill the disk

- Found 2026-10-26 08:40: `/media/oz/work` reached 100% (137 MB free). The worker removed a
  worktree only for a DONE job, so every failed fix kept a full worktree (about 450 MB each);
  14 had piled up under `/media/oz/work/tessallite-bot/worktrees/bots/atlas` (6.7 GB).
- Immediate action: the 13 clean failed-job worktrees were removed with `git worktree remove`
  (5.3 GB freed). `P-20261026-008_J1` (1.1 GB) remains: a CI container left root-owned files
  (`.ruff_cache`, `__pycache__`), so removing it needs `sudo`.
- Fixed: a failed job's worktree is removed once its work is saved in `wip.patch` (or it had
  none); it is kept only when saving failed (`worker.execute_job`, `finally`).
- FIXED 2026-10-26 (needs `[worker] leftover_cleanup_image` on each machine with Docker): containers
  that write into a worktree as root left files the worker could not delete. `git worktree
  remove` had already dropped git's record, so the folder was orphaned for good; 8 such folders
  (4.2 GB) filled `/media/oz/work` again on 2026-10-26 18:45. `job_sweep.remove_orphaned_worktree`
  now removes an orphan (and only an orphan) through that image (`worker.execute_job`, `finally`).
- OPEN: `/media/oz/work` stays near full: `my-code/tessallite-workspace/codex-worktrees` (25 GB)
  and `gemini-worktrees` (9.6 GB) hold old manual worktrees outside the bot.

## OPEN: a plan-card test fails only inside the full suite

- Found 2026-10-26: `tests/test_chat.py::TestPlanCards::test_plan_card_endpoint_reflects_progress`
  failed once in a full run and passed alone on the same code. It depends on timing or on state
  left by an earlier test; not investigated yet.

## FIXED (deployed 2026-10-26 09:24): a timed-out GPT review kept the ChatGPT browser busy

- Found 2026-10-26: P-20261026-041 (review of `issue-group-22-DRILL-REST`) produced nothing in
  60 minutes. The worker's timeout killed only `GPT-linuxox` on Cleo; its `ssh` child lived on,
  so the SSH session to linuxOX stayed open and `GPT-remote-review`'s watchdog (it stops the
  browser run when the session ends) never fired. The next review (P-20261026-045,
  integration-work) waited behind it. The leftover run was stopped by hand at 09:28.
- Fixed by the job marker sweep (`job_sweep`): the `ssh` client carries the job marker and is
  stopped when the job ends, which ends the session and the remote run.
- OPEN: why ChatGPT gave no answer within 60 minutes is not known; the run printed nothing.

## FIXED (linuxOX, 2026-10-26 09:45): GPT reviews could not select the model

- Found 2026-10-26 09:26: every review stopped within a minute with "Could not select model".
  ChatGPT's model menu now has two levels: the model button opens a panel with an opener
  ("5.6 Medium >") and the effort slider; the model list (GPT-6, GPT-5.6 Sol, Pro) opens from
  the opener. Its entries exist in the page while hidden, and GPT-6's hidden position lies on
  the opener, so the click opened the list instead of choosing GPT-6, and the slider keys then
  went to the list. Eight branches lost a review attempt (reset by hand) and reviews were held
  from 09:33 to 09:45.
- Fixed in `~/gpt/chatgpt-cli/scripts/chatgpt.py` on linuxOX (not committed in that repository):
  hidden entries open the list first; "latest" tries the usable models newest first; the effort
  is set after the menu is opened again at its first level; the page must be in Chat mode, never
  Work mode (owner). `~/.local/bin/GPT` asks for `--model latest --effort max` (it asked for
  `gpt-6`). Proved: a prompt answered with GPT-6 at Extra High in Chat mode.

## FIXED (2026-10-26): saving a tool through the tools API drops its harness

- `web/routes_tools.py` `ToolInput` has no `agent` field, and `put_tool` replaces the whole
  `[tools.<id>]` table, so saving `tessallite_review` that way removes `agent = "gpt_linuxox"`
  and the review falls back to the loop default. Found 2026-10-26 while holding reviews; the
  file was edited directly instead.
- Fixed: `put_tool` merges the saved values into the existing table, so keys the form does not
  send are kept (as on the settings pages); `ToolInput.agent` is optional and, when given, sets
  the harness. Test: `test_saving_a_tool_keeps_the_harness_the_form_does_not_send`.

## FIXED (2026-10-26): pages read the database while the scheduler wrote to it

- Found 2026-10-26 09:25 on linuxOX: `GET /api/operations` failed with
  `sqlite3.InterfaceError: bad parameter or other API misuse`. The coordinator has one database
  connection, shared by the web requests and the scheduler thread; `operations.summary`, the
  chat status answers (`web/chat.py`) and `saved_plan_rows` read it without the coordinator lock.
- Fixed: each of them reads under `coordinator._lock` (re-entrant). Other routes already did.

## FIXED (2026-10-26): after a restart a review held the Bot of an earlier fix

- Found 2026-10-26 09:54 on linuxOX: Faza3 finished P-20261026-043, yet no queued fix started.
  A run's context keeps `loop_bot` from its last fix; `loop_driver._recover` gave every claimed
  step that Bot, so the running integration review (run 19, P-20261026-051) counted as Faza3's
  work and both Bots looked busy until the review ended.
- Fixed: on recovery only a fixer step takes its recorded Bot, and starting a review clears
  `loop_bot`. Test: `test_after_a_restart_a_review_does_not_hold_the_bot_of_an_earlier_fix`.

## FIXED (2026-10-26 evening): a fixer's question to the owner is treated as a failed attempt

- Found 2026-10-26: DEMO-DEPLOY (P-20261026-052, -064), EVIDENCE (P-20261026-062) and FIELDLIST
  (P-20261026-068) fixed their findings and committed, then held the push because test jobs failed
  that also fail on the base commit, and asked the owner whether to widen the scope. The loop only
  sees "no new commit pushed", retries with the same instructions, and after three attempts blocks
  the run; each new attempt starts from origin, so the local commit is orphaned.
- Owner decision 2026-10-26 17:20: a fix may be pushed when every failing job also fails on the
  base commit (proved, and listed with Bug IDs). Applied to `[repositories.tessallite].instructions`
  on linuxOX; the held commits 3a70e53 (DEMO-DEPLOY), 81714ff (EVIDENCE) and 5a26469 (FIELDLIST)
  were pushed and the branches re-enrolled for review. Copies are kept under
  `refs/tessallite-bot/kept/<plan>` in the checkouts.
- Fixed (owner, 2026-10-26: "making the Chief of Staff answer the fixer questions reactively based on
  the architecture and constitution and requesting my input if an answer with high confidence can
  not be found or a change in product, architecture or ways of work is required"): a fixer that
  finishes without pushing saves its work (`wip.patch`) and its final message goes to the Chief of
  Staff (`loop_questions.ask_chief`, read-only in the project checkout). A confident answer that
  changes nothing requeues the step with the answer and the work, not as a failed attempt; any
  other verdict posts a decision card and pauses the run until the owner chooses
  (`answer_fixer`).

## FIXED: the settings API silently ignored keys its page does not list

- `PUT /api/settings/repositories/<id>` with a changed `instructions` returned success and a backup
  but left the file unchanged: `instructions` is not a field of the repositories page in
  `data/settings_pages.toml`, and keys outside the page are kept as they were. A save should refuse
  a key it will not write, or the page should list it.
- Fixed 2026-10-26: `web/routes_settings._merge` refuses (400) a key the page does not list,
  naming it; the repositories page lists `instructions`, `review_repository` and `review_by`.
  `web/routes_tools.ToolInput` refuses unknown fields too (pydantic dropped them silently).

## FIXED (2026-10-26 evening): complete reviews were discarded when the verdict was joined to the last finding

- Found 2026-10-26 in the big-picture check: P-20261026-069 and -082 (and others) were complete
  reviews, but `REVIEW_SEVERITIES` / `REVIEW_SHA` stood at the end of the last finding instead of on
  their own lines. `read_verdict` only accepted them as whole lines, so the review was retried, a
  different review of the same commit came back, and an attempt was spent.
- Root cause in chatgpt-cli: a list item's line breaks were turned into spaces when the answer was
  rebuilt as Markdown; ChatGPT puts the two closing lines inside the last list item.
- Fixed in both places: the converter keeps line breaks inside a list item (indented under it);
  `read_verdict` accepts each line wherever it stands, still exactly once and for the reviewed
  commit.

## FIXED (2026-10-26 evening): the Chief of Staff named Bots by their ids and reported replaced runs as stuck

- Found by the owner: asked what blocks Hagras, Elkabeer answered that no Bot named Hagras
  exists and listed mira, atlas and juno as stuck on many branches. Its facts carried Bot ids
  (`operator`, task `executor`) and tool ids (`fixer_bot`, `chief_of_staff`) without names, and
  every run of a branch, including blocked runs already replaced by a newer run of the same branch.
- Fixed: `team_names` turns Bot ids into names and tools into who performs them (the Chief of
  Staff's own name, the fixer Bots by name, the reviewer with its machine); the snapshot carries the
  team roster with each Bot's machine and whether that machine is on (Hagras: ALEX is switched
  off), and only each branch's current run. Enrolling a branch again marks its older blocked runs
  SUPERSEDED and cancels their open tasks (`scenario_runs.supersede_older`). The Automation page
  names who performs each step.
- Renaming a Bot: records keep its id; its old name is kept in `previous_names`, so plans, saved
  plans and schedules still find it; names may not clash.
- Remaining: the task ledger's default actor text is still "Chief of Staff" (`task_ledger.change`).

## FIXED (2026-10-27): a review asked for with GPT ran on Codex on a fixer's container

- Found 2026-10-27 on Oracle VM 1 (P-20261027-001): the owner asked for the branch to be reviewed
  "from the beginning"; the Chief of Staff answered that a GPT deep review of the whole code on
  `enhancement` would run, but its `run_plan` action sends only the owner's words, so the plan
  said "review the branch from the begining". The planner, told nothing about which harness is
  for what, chose `codex_review` on machine "any" with no branch, and Faza3 ran it.
- Fixed: `run_plan` carries `understood` (what the Chief told the owner) and the workplan is the
  owner's words plus that line (`web/chief_actions.py`); the planner always checks its jobs
  against the request (`data/planner_rules.toml`) and marks a job that differs with `conflict`,
  which makes it wait for the owner's approval; the preview shows "Differs from your request".
  Tests: `test_what_the_chief_promised_reaches_the_plan_with_the_owners_words`,
  `test_a_job_that_differs_from_the_request_waits_for_approval`,
  `test_the_planner_is_always_told_to_check_its_jobs_against_the_request`.

## FIXED (2026-10-27): work on a Bot's container without a named Bot was invisible

- A job with no Bot was listed as `<machine> · <harness>` and the Bot on that container stayed
  Idle; the live network draws only Bots, so the work did not appear.
- Fixed (`operations.py`): when exactly one Bot lives on the job's machine, the job is that Bot's
  work; with none or several, it keeps its machine entry. Tests in `test_operators_operations.py`.

## FIXED (2026-10-27): "Show log" on a running plan closed after a few seconds

- A running plan's card redraws itself every 5 seconds and dropped the open log, an amendment
  being written and the expanded plan text. Fixed (`web/static/chat.js`): the redraw keeps them.
  Guard: none automated (no browser tests for the page scripts); checked on the live page.

## OPEN: a branch with no changes ends as a generic failure; the Chief offers to re-add an active run

- `enhancement` (a copy of `main`) was postponed twice ("adds nothing relative to main or
  bot-integration"), then the third attempt ended the review as "failed" and blocked run #6. The
  owner sees a failure, not "nothing to review". While the run was still queued, the Chief
  offered to add the branch again and only then found it active.
- Wanted: a branch with nothing to review stops at once with that reason; the Chief checks
  whether a branch is already in the loop before offering to add it. The hourly watch
  (work/chief-hourly-watch-plan.md) reports such runs meanwhile.

## FIXED (2026-10-27): the Chief could not tell what a finished job did or pushed

- After Faza3 fixed the ten findings on `enhancement` (commit pushed, 357 tests passed), the
  Chief of Staff told the owner the records did not show what was fixed or whether tests passed.
  Its facts listed jobs and their states but never a job's final report or the commits it pushed.
- Fixed: `web/chief_chat.py` `finished_work()` adds a FINISHED WORK section to every Chief prompt
  (the latest finished jobs of the project: Bot, purpose, state, final report, branches moved,
  from each job's result); limits in `[facts]` of `data/chief_prompts.toml`.
  Test escape: the facts were tested for runs and Bots, never for job results.
  Guard: `tests/test_conversation.py` TestFinishedWork. Tier: T1.

## FIXED (2026-10-27): a blocked run did not notice new commits on its branch

- Run #6 (`enhancement`) was blocked on "adds nothing relative to main"; Faza3 then pushed a fix,
  but nothing noticed: the watch had already reported the run once, and the run kept its old
  verdict.
- Fixed: `watch.py` `_note_new_commits()` fetches the project and compares a blocked run's
  branch with the commit the run knew; a moved branch is a new finding, and the watch's
  instructions (`data/watch.toml`) have the Chief offer to add the branch again.
  Guard: `tests/test_watch.py` (moved and unchanged branch; project without a checkout). Tier: T1.

## FIXED (2026-10-27): a watch report could enrol a branch without the owner's button

- A branch the owner names in a message is enrolled at once. The watch's report goes through
  the same path and names branches, so a Chief reply to the watch proposing `enrol_branch` would
  have queued the branch without the owner's confirmation.
- Fixed: `web/chief_front.py` `respond()` passes the owner's text to the actions only when the
  owner wrote it; for the watch every proposal becomes a decision card.
  Test escape: the watch tests mocked the Chief's reply path. Guard: `tests/test_conversation.py`
  `test_a_branch_named_only_in_the_watch_report_waits_for_a_button`. Tier: T1.

## FIXED (2026-10-27): each integration review was larger than the last

- The integration branch's review starting point was set once, when the run began, and never
  moved. After every fix round the whole change was reviewed again with the new fix on top, so
  the change only grew; on VM 1 run #5 (`sample-loop-integration`) blocked at 93,906 characters
  against the 90,000 limit.
- Fixed: `loop_adapters.py` `collect_fix()` records the reviewed commit as `review_base` and the
  review report as `previous_report` for an integration run; `start_review()` measures from there
  and adds the previous report (`earlier_review` in `data/loop_prompts.toml`, up to
  `earlier_report_chars`), so findings the fix did not remove are reported again. Branch
  reviews still cover the whole branch.
  Test escape: the loop tests faked the review and fix steps; no test followed a real fix round
  on the integration branch. Guard: `tests/test_loop.py`
  `test_after_a_fix_the_integration_review_covers_the_fix_with_the_report_it_answers`. Tier: T2.
- Run #5 itself stays blocked: its next start needs the owner (re-add `sample-loop-integration`).

## FIXED (2026-10-27): the Chief asked the owner's choices in text

- The watch's instructions asked for a decision card, but the Chief had no action for a free
  choice, so it wrote "Which route do you prefer?" as a sentence and the owner had to type.
- Fixed: the `ask_owner` action (`web/chief_actions.py` `_question_card`) draws two to four
  buttons; a button sends its words as the owner's message (`owner_says`). Limits in
  `[ask_owner]` of `data/chief_prompts.toml`. Guard: `tests/test_conversation.py`
  `test_a_choice_is_asked_with_buttons_that_answer_as_the_owner`. Tier: T1.

## FIXED (2026-10-27): the Chief could not point a fixer at a review's findings

- On "fix the reported findings on enhancement" the Chief prepared a plan saying "the findings
  aren't included in these records". Fixed: FINISHED WORK shows a review's findings by severity
  and its saved report (`findings_file`), which the Chief puts in the plan for the fixer.
  Guard: `test_a_finished_review_points_to_its_saved_findings`. Tier: T1.

## FIXED (2026-10-27): a review was stopped when someone else moved a protected branch during it

- On VM 1 the GPT review of `enhancement` (run #7, plan P-20261027-003) ran 26 minutes and then
  ended BLOCKED with "a protected branch changed on the remote during the job: main", because
  tessallite-bot `main` was pushed from outside the loop while it ran. The run lost one of its
  three attempts. A review is pinned to its commit range, so an update elsewhere cannot affect it.
- Root cause: `worker._made_by_job()` took a pushed commit as the job's own when it existed in
  the job's checkout and grew from the job's start. The checkout shares its repository with the
  controller, whose fetches brought in the outside push, so it was blamed on the review (its
  result shows `pushed_by_job: ['main']`).
- Fixed: a commit is the job's own only when the job's checkout had it at HEAD (its HEAD reflog).
  Others' updates no longer stop any job, review or fix; a job's own push to a protected branch
  is still blocked, and a read-only job that changes its checkout is still caught.
  Test escape: the test pushed the foreign commit but never fetched it into the job's repository.
  Guard: `tests/test_loop.py` `test_only_the_jobs_own_pushes_are_its_pushes_LOOP_4` (fetched
  foreign commit). Tier: T2.

## FIXED (2026-10-27): the loop gave fixes to Bots whose roles do not fix

- On VM 1 the fix of `enhancement` (run #7) went to Dr. Babie, whose only role is External
  reviewer (read-only); the Bot rightly stopped and asked. `loop_driver._free_bot()` chose any
  free Bot with a checkout, and the Chief's list of fixers (`team_names._fixers`) did the same.
- Fixed: `roles.can_fix()`: a Bot is given a fix only when one of its roles allows
  `address_findings`; both places use it. Guard: `tests/test_loop.py`
  `test_only_a_bot_whose_role_addresses_findings_is_given_a_fix`. Tier: T1.

## FIXED (2026-10-27): the owner's answer to a fixer could ask for a change nobody made

- The owner answered Dr. Babie's question with "Approve adding Fixer to Dr_Rabie and retry in code
  mode". The answer only went into the next fix job's prompt (given to Faza3); the Chief had no
  action for a Bot's roles, so the role was never added.
- Fixed: the `set_bot_roles` action (a card the owner confirms, saved through the validated,
  backed-up save), and `answer_fixer` also hands the answer to the Chief (`source="answer"`,
  `answer_header` in `data/chief_prompts.toml`), which offers such a change as a card.
  Guards: `test_a_bots_roles_change_only_on_the_owners_button`,
  `test_the_owners_answer_to_a_fixer_also_reaches_the_chief`. Tier: T1.

## FIXED (2026-10-27): a reply to the watch cleared the owner's "being answered" flag

- `chief_front.respond()` cleared the per-project pending flag after every reply, also for the
  watch, so an owner message sent during a watch reply lost its flag and a second message could
  cross it. Fixed: only a reply to the owner clears it. Guard:
  `test_a_reply_to_the_watch_leaves_the_owners_pending_message_alone`. Tier: T1.

## FIXED (2026-10-27): a resumed run was told as "its review is queued"

- When a paused run continued (run #7 at its fix step), the conversation said "Enrolled ... its
  review is queued". Fixed: `scenario_enqueued` with `resumed` reads "continues in the routine
  where it paused" (`data/narration.toml`). Guard:
  `test_a_resumed_run_continues_where_it_paused_not_at_a_new_review`. Tier: T0.

## FIXED (2026-10-27): a branch's re-review grew until it hit the review size limit

- After Faza3's second fix round, the re-review of `enhancement` (run #7 on VM 1) was refused:
  153,509 characters against `max_diff_chars` 90,000. Every review of a branch measured the
  whole branch from `main`, so each fix round made the next review larger.
- Fixed: `loop_adapters.collect_fix()` records the reviewed commit for every run, and
  `start_review()` measures a branch from it after a fix round, with the previous report
  (`earlier_review`). The first review still covers the whole branch. Guard:
  `tests/test_loop.py` `test_after_a_fix_a_branch_review_covers_the_fix_and_its_first_review_the_whole_branch`.
  Tier: T2. On VM 1 the tessallite-bot project also reviews from its private GitHub mirror now,
  so a large first review is not refused either.

## FIXED (2026-10-27): a step's failed attempts outlived the step's success

- Run #7's review lost an attempt at 01:59 (the false protected-branch stop), succeeded at
  02:30, and at the next cycle was on "attempt 2 of 3": `attempts:<step>` was cleared only when
  a blocked run was re-added. Fixed: `scenario_runs.complete()` clears the completed step's
  attempts. Guard: `test_a_step_that_succeeds_has_all_its_attempts_the_next_time` (fails
  without the fix). Tier: T1.

## FIXED (2026-10-27): the Chief offered a settings change it cannot make

- The Chief offered to "raise the limit" on the owner's "proceed", then turned it into a plan
  of read-only jobs that changed nothing. Fixed: its instructions (`data/chief_prompts.toml`)
  allow only changes its actions make, say plainly when it cannot, and forbid a run_plan that
  changes the bot itself. Guard: none automated (model instruction).

## FIXED (2026-10-27): a GPT review job was refused for the only machine that has GPT

- In that plan the GPT review job was BLOCKED: "the workplan does not mention machine
  'elkabeer'". `require_plan_mentions_machine` refused the only machine with the GPT agent.
  Fixed: `planner.validate_jobs` accepts an unnamed machine when it is the only enabled one with
  the job's agent and checkout. Guard: `tests/test_review_findings.py`
  `test_the_only_machine_with_the_requested_tool_needs_no_mention`. Tier: T1.

## FIXED (2026-10-27): "A task on any is waiting for your approval"

- A job not yet placed on a machine was told as on a machine called "any". Fixed: it reads
  "any machine" (`[words] any_machine` in `data/narration.toml`). Guard:
  `test_a_job_not_yet_placed_is_told_as_on_any_machine`. Tier: T0.


## FIXED (2026-10-27): the GitHub push mirror deleted tessallite-bot's loop branches on git.tessallite.io

- Between 03:09 and 03:26 UTC on 27 Oct `enhancement` and `bot-integration` vanished from
  git.tessallite.io and GitHub (not the first time). Forgejo recorded no deletion and still
  listed both branches. Run #7 on VM 1 blocked because its fix could not fetch the branch.
- Root cause, reproduced in a sandbox with the server's exact remote settings: Forgejo's push
  mirror remote had `fetch = +refs/*:refs/*` and `mirror = true`, and the mirror's branch
  filter (`main`) limited its push refspec. A sync runs `git push --force --mirror`, which
  deletes every GitHub branch outside the filter; because of the fetch refspec, git then
  "updates the tracking refs", which are the server's own branches, and deletes them too.
  No receive hook runs, so Forgejo's branch table and branch protection never see it.
- Trigger this time: at 03:08 `enhancement` and `bot-integration` were pushed to GitHub by hand
  (for the GPT review) while the filter was still `main`; the sync after the 03:20 push removed
  them on both sides. Earlier losses fit the same pattern (an old all-branches mirror remote put
  branches on GitHub; the `main`-only mirror then removed them everywhere).
- Fixed on the server (backups in /var/lib/forgejo/mirror-config-backups-20261027): every push
  mirror (tessallite-bot, tessallite-workspace, chatgpt-cli, tessallite-issue-hub) pushes all
  branches and tags, and its `fetch` line is removed, so a mirror push can never change the
  server's branches even if a filter is set again. The orphaned old tessallite-bot mirror
  remote was removed. Branches restored at their last commits; Forgejo protection on
  `bot-integration` and `enhancement` stays, but it does not stop this kind of deletion.
- Watch: editing a push mirror in Forgejo's settings may write the `fetch` line again; check
  `git config --get-regexp remote` in the repository afterwards.
## FIXED (2026-10-27): the watch left the Chief guessing where a blocked run's branch was

- At 04:10 the watch reported run #7 (blocked: "couldn't find remote ref enhancement") and the
  Chief told the owner "the records do not explain the fetch failure" and offered to
  investigate, although the branch had been restored at the same commit. The watch said where a
  blocked run's branch was only when it had moved.
- Fixed: `watch._note_new_commits()` always states it: not on the remote, on the remote at the
  commit the run had (adding it again resumes the run), or moved. Guard: `tests/test_watch.py`
  (unchanged, moved, gone). Tier: T1.

## FIXED (2026-10-27): the Chief said "send it again in a moment" during a six-day usage limit

- At 12:40 the owner pressed "Investigate and recover" on run #7's card; the Chief answered in
  four seconds "I could not reach my planning model just now ... Send it again in a moment".
  The real reason: the Codex account every VM 1 container shares had hit its usage limit
  ("try again at Nov 2nd, 2026 6:04 AM"). `chief_chat.ask_model()` returned None for every
  failure, so the reply could not say why.
- Fixed: `ask_model()` raises `loop_adapters.ProviderError` with the provider's own line (read
  with the loop's `_provider_line`, the same patterns), and `chief_front._fallback()` says the
  model is unavailable until the time the provider names (`retry_at`), that Bots on the same
  account are stopped too, and how to continue sooner (`[fallback] provider` in
  `data/chief_prompts.toml`). Guards: `test_a_usage_limit_is_told_with_its_reset_time_not_try_again`,
  `test_an_ordinary_model_failure_still_says_try_again`. Tier: T1.

## OPEN (2026-11-21): the Chief's reply thread can outlive a test's database

`web/chief_actions.py` (`answer_fixer`) starts `chief_front.respond` on a daemon thread. A test
that carries out the action and ends at once closes the database while the thread still writes,
so pytest sometimes prints `PytestUnhandledThreadExceptionWarning` ("Cannot operate on a closed
database") for `tests/test_loop_questions.py`. The tests pass; the warning comes and goes with
timing. Root cause: the thread is not joined or stubbed in tests.

## FIXED (2026-11-21): a step waiting for the owner was told as "blocked: no reason was recorded"

`narrator.sentence` treated a `$pause` outcome as a failure, so the Chief of Staff's decision card on
lane/bug-15159-full-gate-jobs appeared next to "is blocked: no reason was recorded". A pause now uses
the outcome's own sentence, else "waits for your decision" (`data/narration.toml`). Test:
`tests/test_loop.py::TestNarration`.

## OPEN (2026-11-22): a question card stays pressable after its run moved on

At 00:38 the owner pressed an option on an earlier card for lane/bug-15159-full-gate-jobs (run 36,
merged at 22:05); the reply was "I could not do that: run 36 is done, not waiting for an answer".
A card for a run that is no longer waiting should show as settled instead of offering its buttons
(`web/chief_actions.py` answer actions, `conversation.resolve`).

## FIXED (2026-11-22): no way to continue a blocked lane change with the owner's instruction

lane/L12-model-catalogue-scope: the change task kept its work local (two compatibility checks
failed) and its run blocked at 23:13 ("adds nothing"). The owner authorized extending the fix; the
Chief had no action for "continue this lane change with this instruction" and used `run_plan`, a
general plan outside the loop (against the lane rule "a lane request is a change task, never a
general plan"). That plan again kept the work as a patch (P-20261121-097) and its review had nothing
to review; the lane run is still blocked. `data/chief_prompts.toml` actions, `change_requests.start`.

Fixed: the Chief's `continue_change` action (`change_requests.resume_change`) starts the lane's own
change task again on its branch with the owner's instruction and the newest work saved there, at
once; a push enters the routine as usual. The underlying cause is fixed too: a change job's last
commit counts as pushed only when the remote branch is at it (`change_requests._on_remote`); L12's
job had ended on a local commit, and the unchanged branch was enrolled. Test:
`tests/test_work_order.py::TestChangeRequest`.

## OPEN: style warnings in older bot test files

`ruff check automation/tessallite_bot/` reports E702 (several statements on one line) in
`tests/test_chief_merge.py` (lines 262, 266, 327, 332, 364, 369), E731 (a lambda assigned to a name) in
`tests/test_conversation.py:678` and E401 (several imports on one line) in
`tests/test_conversation.py:783` and `:875`. Style only; no test result depends on them.

## OPEN: intermittent failure of an answer-during-merge test

`tests/test_loop_questions.py::TestParkedIntegrationQuestion::test_an_answer_during_a_merge_waits_for_the_fix_after_it`
failed once in a full parallel run of the bot suite on 22 Nov 2026 and passed in the next five
runs of its file, twelve parallel runs with neighbouring files and the following full run. Likely
cause: `chief_actions.carry_out` (`answer_fixer`) starts the Chief's reply in a background thread
(`chief_front.respond`) that writes to the same database the test reads right after; the failing
assertion was not captured. A fix makes the test wait for that thread, or lets the test run the
reply in the foreground.


## FIXED: the runner image tessbot-runner was missing on cleo

Found on 24 Nov 2026: `tessbot-runner` was absent from tessbot's Docker on cleo, so every
`test-stack up|seed|check|down` step that runs in it (`test-slot` with `TEST_SLOT_IN_RUNNER=1`)
would fail on cleo. Rebuilt with `deploy/cleo/setup-tessbot.sh` step 5. Cause not established:
most likely an image prune on cleo (a lane's cleanup or a disk-space prune) removed it while no
container used it. Guard: none yet; a prune on cleo should keep `tessbot-runner` and
`tessbot-sync`, or `test-slot` should rebuild the runner when it is missing.

## FIXED (2026-11-24): a lane asked the owner the same question every round

L119 and L57 held for hours: each fixer round checked, changed nothing, pushed nothing and asked
again; the Chief of Staff answered from the owner's earlier answer ("hold until ...") whose
condition the fixer could not meet, and its card recommended the same hold. Three causes:
- `questions:<step>` in the run context was never reset (`scenario_runs.complete` reset only
  `attempts:<step>`), so once a lane had asked `max_fixer_questions` times, every question in every
  later cycle went to the owner.
- The Chief of Staff did not know that the previous attempts of the pass had ended without a push.
- `prompts.fixer_question` told it to answer from an earlier owner answer that settles the
  question, but said nothing about a condition the fixer reports it cannot meet, nor about the
  loop's test containers and the deferred-checks rule for live systems a fixer cannot reach.
Fix: the count resets when the step completes; `ask_chief(..., attempt=)` puts the number of the
question in the prompt; the prompt forbids repeating or recommending an unmet hold and applies the
test-container and deferred-checks rules (a fixer cannot reach another machine's capability, such
as real Excel). Guard: `test_loop.py::test_a_step_that_succeeds_has_all_its_attempts_and_questions_the_next_time`,
`test_loop_questions.py::test_the_chief_knows_the_attempt_and_past_the_limit_the_owner_decides`.

## FIXED (2026-11-24): "Resume work" cancelled a restart waiting to happen

`service_state.apply("resume")` deleted the drain request whatever it held, so a resume while a
restart waited (after `setup.sh` or `drain --restart` loaded new code) cancelled the restart and
the service kept the old code. Owner decision (24 Nov 2026): the restart wins. Resume now ends only
a pause (`service_state.lift_pause`); a restart asked during a pause keeps its restart and loses
only the pause it would return to. No separate control calls a restart off. Guard:
`test_service_state.py::test_a_resume_never_cancels_a_restart_waiting_to_happen` and the updated
`test_the_chief_asks_before_pausing_and_resumes_at_once`.

## FIXED (2026-11-24): the Chief of Staff read rules eight days older than the loop's

The Chief of Staff answered fixers' questions, wrote owner cards and chatted in the controller's
checkout (`loop_git.local_checkout`), which stays on the repository's base branch: for Tessallite,
`main` at 16 Nov 2026. Only the checkout's remote refs were fetched, never its files. So it never
saw rules added to `integration-work` since then, among them the owner's 22 Nov deferred-checks
rule, and kept recommending holds that rule ends (L26, L57, L119). Fix: `loop_git.rules_checkout`
gives these three readers one detached worktree per project at the integration branch's current
tip (`<local_work_dir>/rules/<project>`, moved to each new tip; one copy, as a workspace copy is
about 450 MB). Merges already worked on the integration branch; decisions read no files. Guard:
`test_loop.py::test_the_chief_reads_the_integration_branchs_current_rules_not_the_checkouts`.

## FIXED (2026-11-24): an owner's answer went to an older question on the same branch

On 24 Nov 2026 the owner answered the integration branch's decision card #96 (run 94, an owner
decision) in the chat. The Chief passed it on with `answer_fixer_question`, which names only a
branch. `chief_actions._fixer_answer_card` looked the branch up in `loop_questions.waiting()`,
which lists fixer questions and parked integration questions but not owner decisions. That
branch still had a parked question from 23 Nov (run 72, card #77), so the answer unparked that
question, and run 94 and the merge queue behind it stayed held. Fix: `loop_questions.lane_cards`
lists every open card that waits for an answer before a lane goes on (a fixer question or an owner
decision) by card id. The Chief gets that list and names the card it answers. An answer by branch
alone is used only when one question waits there; with more than one, the Chief asks which.
`chief_front._deliver_typed_answer` uses the same card lookup (`loop_questions.lane_action`). The
misrouted answer was undone on VM1 (card #77 waits again) and given to run 94. Guard:
`test_loop_questions.py::test_an_answer_in_the_owners_words_reaches_the_card_named_not_an_older_parked_question`.

## FIXED (2026-12-06): the Chief's limit message pasted raw errors and prompt text

When the Chief's model hit a usage limit, its reply quoted the provider's raw error (JSON) and
appended the general task summary, which names loop tasks by their prompt text and repeats one
line per blocked task. Fix: the limit line gives the harness and reset time only (the raw error
goes to the log), and `web/records_brief.py` writes a short briefing: running work by kind,
waiting counts, stopped runs grouped by reason, each branch by its short name. Wording in
`[fallback]` of `data/chief_prompts.toml`. Guard:
`test_conversation.py::TestLimitFallback`.

## FIXED (2026-12-06): a refused fix attempt dropped the saved work the run carried

integration-work's fix ran 2 hours on Faza3 (5-6 Dec) and timed out with its changes saved; the
next attempts carried them on until a refused attempt that saved nothing (a provider limit or a
harness missing on its machine) replaced the carried work with its own empty result. Later
attempts, and the requeue after the limit, started from scratch. Fix:
`loop_driver._retry_transient` keeps the run's carried work when the refused attempt saved none.
The run's saved changes were reattached by hand (6 Dec 06:59). Guard:
`test_job_carry.py::test_a_provider_error_keeps_the_attempts_and_hands_the_work_on`.

## FIXED (2026-12-06): a waiting batch landing stopped every lane from joining the batch

A landing run queued while the integration branch was trusted then waited for it again through
its fix cycle (queued 5 Dec 20:22). `loop_driver._merge_allowed` refused every lane merge while
any landing run existed, so four converged lanes (X06, X16, X22, D02) waited for hours. Fix:
lanes join while the landing only waits in the queue, and `batch_branch.note_lane` moves the
queued landing to the batch's new tip and lanes; a running or paused landing still holds them,
and a landing waits while a lane merge stage runs. Guard:
`test_merge_batch.py::test_lanes_join_a_waiting_landing_but_not_one_that_runs`.

## FIXED (2026-12-06): a fix fell back to a harness its machine does not have

When Claude reached its session limit on Hagras, `harness_limits.bot_harness` chose the next
allowed harness that no limit held, agy, which is not installed there. Each attempt ended "agent
not installed" and counted against the run: five runs (four lanes and integration-work) stopped
"after 3 attempts", and the batch could not land while integration-work was blocked. Fix: a job
error matching `missing_agent_errors` is a held limit of that harness on that machine, like a
provider limit (`loop_adapters.transient_error`), so no attempt is used and the next harness
takes the step; agy was removed from Hagras in the configuration. The runs were requeued with
their saved work. Guard:
`test_harness_limits.py::test_a_harness_missing_on_the_bots_machine_is_held_there_not_counted_against_the_lane`.

## OPEN: type hints name `Config` without importing it in loop_adapters.py

`ruff check --select F` reports four F821 errors: `governing_files`, `project_rules` and two
other functions in `automation/tessallite_bot/loop_adapters.py` annotate `config: "Config"`, but
`Config` is not imported under `TYPE_CHECKING`. No runtime effect (string annotations); a type
checker cannot resolve them.

## FIXED (2026-12-06): each lane merged into the batch branch as its own Chief merge with its own gate

Lanes waiting at the merge step were merged one per Chief of Staff job, each with its own full
gate assessment, so a queue of converged lanes took one merge cycle each. Owner, 6 Dec 2026: when
the Chief starts a merge it takes every available candidate, merges them together, then merges
the result into the integration branch. Fix: `loop_driver._merge_stage` claims every waiting lane
merge of the routine with the first; `chief_merge.attend_stage` merges them in one worktree
(`loop_git.merge_next`, `commit_local`), drops a lane that needs the owner or moved, runs one
gate (`chief_merge_stage_gate`) and pushes once (`loop_git.push_stage`). A failed stage gate
marks its lanes `merge_alone`. Guard: `test_chief_merge.py::TestMergeStage`,
`test_merge_batch.py::test_ready_lanes_merge_into_the_batch_and_land_together_under_one_review`.

## FIXED (2026-12-06): a merge closed only a lane's FIXED-PENDING-VERIFICATION records

Each review round registers new records; fixers did not always update earlier rounds' records,
and a merge closed only records set to FIXED-PENDING-VERIFICATION, so merged lanes left open
records behind for the integration branch to carry. Owner, 6 Dec 2026: when a converged lane
merges, only the remaining findings of its last review stay open; everything else closes. Fix:
`issue_hub.close_fixed(open_too=True, keep=...)` with `scenario_runs.last_review_records`, called
from the lane merge in `loop_driver`. 197 stale records of 122 merged lanes were closed by script
the same day. Guard: `test_issue_hub.py` merge test.

## FIXED (2026-12-06): merged_lanes counted lanes sent back for a change

`scenario_runs.merged_lanes` took every lane in the batch record, including lanes whose latest
run was sent back, so their records counted as merged. Fix: only lanes whose latest run is DONE.
Guard: `test_merge_batch.py` merged-lanes test (sent-back lane case).

## FIXED (2026-12-06): the integration branch carried records a waiting lane backfills

`loop_adapters.carried_records` handed the integration branch records already named by a queued
lane (X lanes), so two workers fixed the same records. Fix: `change_requests.laned_records`
excluded from the carry. Guard: `test_merge_batch.py::test_a_record_a_waiting_lane_backfills_is_not_carried`.

## FIXED (2026-11-24): batch merging merged the lanes into the integration branch one at a time

`merge_in_batches` saved only the integration review between merges. Each converged lane still
merged straight into the integration branch as its own Chief of Staff merge job of about 30
minutes, and only while the integration branch was trusted. On 23-24 Nov 11 lanes merged one
after another over 5 hours; L114, L52 and L26, ready at 20:43-21:19, waited behind them and then
behind the integration branch's fix cycle. Owner, 24 Nov 2026: the batch was meant to merge the
queued lanes together before they reach the integration branch
(`docs/decisions/questions/questions_batch-merge.md`, Q1 = B, the whole batch waits). Fix:
`batch_branch.py`. A lane merges into the batch branch (`<integration>-batch`) whatever the
integration branch's state; the batch lands in one step (a fast-forward when the integration
branch did not move, otherwise one attended merge) when the integration branch is trusted and no
lane is about to join; the batch branch is then deleted, the lanes' records close, and one review
covers the batch. `merge_batch.py` (the open-review batch) is removed. Guard:
`test_merge_batch.py` (`TestMergeBatches`, `TestBatchLanding`, `TestBatchBranchGit`).

## Intermittent: parked integration question test (6 Dec 2026)

`tests/test_loop_questions.py::TestParkedIntegrationQuestion::test_merges_go_on_while_the_question_waits_and_the_answer_starts_the_fix`
failed once in a full suite run and passed in the next full run and in three runs of its file.
Cause not yet found; likely timing-dependent.

## FIXED (2026-12-10): a push to the integration branch from outside the loop stopped every merge

A session working outside the loop pushed optimizer commits to integration-work. The trust gate
marked the branch untrusted ("changed outside the loop since it was trusted") and queued a review
of those commits (run 228). The review raised HIGH findings and the Chief asked the owner (cards
240 and 241) about work the pushing session was already handling with the owner; while the run
waited, the batch landing (run 227) and every later merge stopped. Owner, 10 Dec 2026: the loop
skips that work and moves on; the session that pushed it fixes it. Fix: routine policy
`review_outside_pushes` (default true); with false, as on the VM 1 tessallite loop, a push from
outside the loop makes the loop trust the new tip and merges go on; the loop still reviews its own
merges. Guard: `test_loop.py::test_a_push_outside_the_loop_is_trusted_when_the_routine_does_not_review_them`.

## FIXED (2026-12-12): branches running their tests read "Being reviewed by GPT"

Found on 12 Dec 2026: the owner saw GPT as not active. GPT was reviewing integration-work, but two
lanes whose tests were running also read "Being reviewed by GPT", and the fleet chart put GPT's
portrait on the first of them (a review job names no branch, and the chart took the first lane at
the review step). Since 08b8276 a review step runs its tests while the reviewer works on another
branch, and the line for a running review step assumed the reviewer. Fix: `narrator.loop_board`
marks a run whose plan is its tests stage (`loop_plan_stage = "tests"`) as `testing`, with its own
lines ("Its tests are running; the GPT review follows when they pass", or waiting for a free test
slot); the fleet chart seats GPT on the lane at the review step that is not testing, and a lane
waiting for a test slot carries no member. Guard:
`test_conversation.py::test_a_review_step_running_its_tests_is_not_shown_as_reviewed` (fails on
the old code).

## FIXED (2026-12-12): the live views cut lanes and counts at fixed numbers nobody set

Found on 12 Dec 2026: seven lanes were in one merge stage, but the fleet chart showed only
V-X57-deferred-checks under Merging. 53 loop lanes were open; the operations summary that feeds
the fleet chart and the side panel read the newest 40 runs by number (runs 280 to 319), so 25 open
lanes, six of them in the merge, were not shown anywhere. The same kind of fixed number cut other
places: the Chief's status line counted lanes from the newest 100 runs; the day's counts (panel
and Chief) read the newest 500 events (11 Dec had 6190); the side panel dropped rows past 5, 4, 3
or 8 without saying so; the fleet chart showed 4 queued and 4 merged lanes with a "+N more" that
did not open; the Routines page listed the newest 100 runs. None of these numbers came from the owner. Fix (owner, 12 Dec 2026: "the cap is on
the number of cards visible, then the rest is in overflow"): the feed carries every lane once
(`scenario_runs.current_runs`, the newest run of each branch, without its context); the day's
counts read every event of the day (`events.on_day`); each fleet station and side panel list shows
`[web] visible_cards` cards (Settings, default 5, 0 shows all) and opens the rest from its "+N
more" button, but a lane at work or waiting for an event is always shown (owner, 12 Dec 2026); a
waiting lane carries the member it waits for with an hourglass mark, and the Chief sits on every
lane of a merge it runs. The Routines page lists every run the same way. Guards: `test_loop.py::TestLiveNetworkFeed::test_the_feed_carries_every_lane_once_however_many_the_loop_holds`
and `::test_the_days_counts_read_every_event_of_the_day` (both fail on the old code).
Still bounded by a number, as they are not lane lists: the recent activity feed (newest events) and
the Chief's briefing of next tasks.

## FIXED (2026-12-12): a branch's tests started only when it reached the front of the review queue

Found on 12 Dec 2026: after 15:45 on 11 Dec, a pushed branch's tests started a median 211 minutes
(at most 267) after its push, and 13 of 45 runs then failed and went back to a fixer. Cause: the
review step claims its runs only while the reviewer has room (`_start_new` looped only while
`_capacity("gpt_bridge") > 0`). The tests run under the review step but take no review capacity,
yet a run whose tests were due was not even claimed while a review ran, so its tests waited for
its turn in the review queue. Fix: while the reviewer is busy, the loop still claims the runs whose
tests are due and starts their tests (`_acceptor(..., tests_only=True)`); no second review
starts. Guard:
`test_job_carry.py::TestSoftwareTestRun::test_tests_start_while_the_reviewer_is_busy_and_no_second_review_does`
(fails on the old code: no test run starts).

## FIXED (2026-12-12): after a push from outside the loop the merge batch never landed

Found on 12 Dec 2026: 575 Issue Hub records stood at FIXED-PENDING-VERIFICATION. The batch
branch had not landed in integration-work since 11 Dec 12:36 and was 60 commits ahead of it, so
no merged lane's records were closed (they close when the batch lands). Cause: at about 14:55 on
11 Dec a session pushed optimizer commits to integration-work. The 10 Dec fix above trusts such a
push, but only in `_merge_allowed`, which runs for a queued landing. `_land_batches`, which decides
whether to queue the landing, compared the trusted commit with the tip directly. The two never
matched again, so the landing was never queued and the step that would trust the new tip never
ran. Fix: one rule, `LoopDriver._trusted_at_tip`, used by both the lane merges and the batch
landing. Guard:
`test_merge_batch.py::TestBatchLanding::test_the_batch_lands_after_a_push_from_outside_the_loop_that_its_pusher_reviews`
(fails on the old code: no landing is queued).

## FIXED (2026-12-10): cleo kept a copy of every test-run job's work tree and every merge scratch folder

Found on 10 Dec 2026 (Bug-17630): cleo's `/work` was filling up. 270 work trees (110 GB) sat in
`/shared/work/Elkabeer/worktrees` on cleo, with 262 scratch folders beside them and 130
`merge-scratch-*` folders (30 GB) in `/shared/work/Elkabeer` and `/shared`. VM 1 had none of
them: every job's result showed its work tree removed. Cause: test-slot copies a job's folders to
cleo and later removes cleo's copies of folders gone from VM 1, but only in the folders it
listed: a Bot's job space (`worktrees/bots/<bot>`) and the merges folder. The test-run slots
tests-1 and tests-2 (6 Dec 2026) keep their jobs in the machine's own space (`worktrees`), and a
merge's scratch folder sits beside the merges folder (before 5 Dec at the top of `/shared`);
neither was compared, so their copies stayed. The job sweep on VM 1
(`job_sweep.sweep_kept_worktrees`) was not at fault. Fix: `prune_cleo` also compares
`worktrees` and `worktrees/scratch`, and compares only the `merge-scratch-*` entries of `/shared`
and `/shared/work/<bot>`, with anchored patterns (an unanchored exclude protects the files inside
a scratch folder and rsync then refuses to delete it). Guard:
`test_test_queue.py::test_cleo_loses_its_copies_of_finished_job_and_merge_folders` (real rsync
against a stand-in cleo disk; fails on the previous script with all four folders left).

## FIXED (2026-12-10): eight failed lanes held 172 queued lanes for two days

From 9 Dec midday the fixers ran 0-3 jobs an hour instead of 40-60. The M lanes (172, queued on
27 Nov) wait in stage 2, and `change_requests._gate` opened a stage only when every item of the
stages before it had finished. Seven stage-0 lanes had failed ("the change was not pushed": L94,
L97, X14, X15, X38, X48, D01), X55 was blocked on "branch already exists", and L100 waited for the
owner, so stage 2 never opened, while the chat said only each failed lane's track waits. X55's
block had its own cause: its fixer pushed a commit, then stopped on a provider session limit; the
lane went back to the queue, and `start` made only untouched branches again and refused one that
held work. Owner, 10 Dec 2026 ("Open stage, retry 8 later"): a failed, blocked or owner-paused
lane, and the items queued behind it on its track, hold back only that track; a queued lane whose
branch already holds commits goes on from that branch (`change_continue` with `change_requeued`).
The eight lanes were queued again at the end of the last stage. Guard:
`test_work_order.py::test_a_failed_lane_holds_back_its_track_not_the_next_stage_and_goes_on_from_its_own_branch`
(fails on the previous code: the next stage does not start).

## FIXED (2026-12-10): a lane carrying the owner's own rules commit waited for the owner although the merge changed no rule

The owner's 9 Dec rules commit (optimizer work is logical analysis; background work counts its
calls) went onto every lane branch and onto integration-work. At its merge, lane/L100 stopped on
an owner-documents card from 20:25 to 22:40: `chief_merge._resolve` counted every owner document
the branch changed since it forked (`OpenMerge.changed`), not what the merge changes on the
target, and integration-work already held the three passages word for word. X38, X55, L94 and
the other older lanes carry the same commit and would each have stopped the same way. Owner,
10 Dec 2026: an owner document counts only when the merge changes its text on the target
(`loop_git.merge_changes`: the merged index differs from the target's tip, or the file is in
conflict; every file when git cannot tell). Guard:
`test_chief_merge.py::test_a_branch_whose_owner_document_change_is_already_on_the_integration_branch_merges`.

## FIXED (2026-12-10): a landed batch left its own fix rounds' records pending verification

When integration-work-batch landed on integration-work at 20:24 on 10 Dec, the loop closed each
landed lane's records (`LoopDriver._after_outcome`, `closed_merge`), but not the records the
batch branch's own fix rounds had marked FIXED-PENDING-VERIFICATION: they are registered under
the batch branch, which is deleted at landing, so no later merge or trusted review ever covered
them. Fourteen records (Bug-17514 to Bug-17637) stayed pending. Now the landing also closes the
batch branch's pending records (its open findings stay open and are carried to the integration
fixes), and the fourteen were closed by hand with the same note. Guard:
`test_merge_batch.py::test_ready_lanes_merge_into_the_batch_and_land_together_under_one_review`
(fails on the previous code: the batch branch's records are not closed).

## OPEN (2026-12-11): step task records stay RUNNING after their run has finished

On 11 Dec 2026 eight work_tasks of lanes whose runs are DONE and merged still said RUNNING,
with no job behind them: scenario steps of X09, X26 and X22 (3 Dec), X11 and X13 (3 Dec), D02
(4 Dec), X19 (6 Dec) and X54 (10 Dec, scenario:209:9). Fifteen BLOCKED step records of merged
lanes (L11, L26, L35, L43, L46, L47, L52, L57, L58, L61, L75, L86, L89, bug-15159) are left the
same way. Nothing reads them to start work, but the board and any count of running tasks
overstate what the loop is doing. Root cause not yet traced: the step's task is not closed
when the run moves on or finishes (`LoopDriver` step completion, `task_ledger.change`).

## FIXED (2026-12-11): a landed batch branch's open findings reached no fixer

`loop_adapters.carried_records` carried the open records of integration-work and of every lane
merged into it, but not those of integration-work-batch itself: the batch branch is not a lane
of any run's `batch_branches`. After the 10 Dec landing, Bug-17368 (CRITICAL) and Bug-17369 of
the batch's fix rounds stayed open with no fixer, although the landing's comment said they were
carried. Now the batch branch's records are carried once no batch waits to land (a waiting batch
fixes its own). Guard: `test_merge_batch.py::test_records_of_lanes_merged_by_earlier_runs_stay_carried`.

## FIXED (2026-12-11): a lane's Excel checks went to a machine without the Windows link key

Lane D01 (deferred machine checks) was started on faza3 on 3 Dec; `excel-harness status` exited 2
there ("no link key here"), because only Jonny's machine holds the key, and its Excel checks never
ran. A queued change chose any free fixer. Now a queue item may name machine capabilities in
`requires` (for example `windows-excel`), and its fixer is chosen among Bots whose machine has
them (`change_requests._fixers`). Guard:
`test_work_order.py::test_a_queued_change_needing_a_machine_capability_goes_to_a_fixer_on_such_a_machine`.

## FIXED (2026-12-12): the loop page took 15 to 25 seconds to load, and Settings saves seemed to do nothing

The owner reported both on 12 Dec 2026. On VM1, `/api/operations` took 24 s and `/api/scenarios`
took 11 to 15 s. Both waited on the coordinator lock. The Live Operations summary held that lock
while it did work proportional to the whole history, on every page refresh. Settings saves take the
same lock, so a save waited behind each refresh. Profiled on a copy of the live database (5,531 jobs,
50,046 events), one read took 14 s:

- `task_ledger.reconcile_jobs` recorded every job ever run again, reading each job's instructions
  and result files: 7.7 s.
- `events.settled` scanned every event once for each failure the page checks (339 times): 3.6 s.
- Every job card read its instructions file, and the cards were built three times (summary, team,
  branches).
- The page's project picker read the whole summary just for the project list.

Fixes:

- `reconcile_jobs` now records only the jobs that have no task, or whose task state or machine
  differs from the job's. The job's own events already record the rest. The state and machine rules
  are now one helper each, shared with `record_job`.
- New index `events_kind_utc ON events (kind, utc)`.
- Cards are built once. Instructions are read only for the cards shown with them (running, queued,
  needing attention).
- New `GET /api/projects` for the picker.

Measured on the same copy: 1.5 s for the first read and 1.1 s after that; `reconcile_jobs` takes
0.03 s.

Guards:

- `test_task_ledger.py::test_coordinator_jobs_sync_into_the_same_task_contract` now also checks that
  a job whose state changed with no event is still caught up. It fails if the reconcile filter skips
  such a job.
- `test_operators_operations.py::test_the_summary_is_scoped_to_the_selected_project` checks
  `/api/projects`.

Still open: the summary payload is about 1.4 MB, because it lists every branch ever worked on.
