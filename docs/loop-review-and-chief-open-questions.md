# Loop review scope and Chief of Staff decisions: open questions

Status: Q1 to Q9 answered (owner, 21 Nov 2026); Q9 (a) open, used whenever the machine is on until answered.
Raised 21 Nov 2026 from the owner's two concerns:

1. "the GPT command seems to be configured too narrow to look at the change and the issues that
   can emerge from it; there is too much ceremony about the branch and commit numbers that makes
   the review completely isolated"
2. "the loop configuration makes it so hard for the Chief of Staff to understand what is
   required and how to handle the tasks; that is why it keeps failing in addressing simple
   diversions or requesting owner involvement at the right time"

Nothing has been changed. The findings below come from the live routine `tessallite_loop` on
VM1, the review prompt sent for lane L07 (plan P-20261120-080), `data/loop_prompts.toml` and
`loop_adapters.decide`.

## Finding 1: the reviewer never learns what the lane is for, and sees less each round

| What the reviewer gets | Effect |
|---|---|
| "Task for this review" is the routine step's text, the same for every lane in the queue | The lane's own goal (its plan entry, the defect it fixes, its acceptance) is never sent. "Whether the change does what it claims" has nothing to compare against, and a deliberate behaviour change looks like a regression. L07's embed exemption change was reported as a conflict with the constitution, went to a fixer, then to the owner as a card. |
| After the first round: "This review covers only the commits since the previous review" | Each round sees only the newest fix commits. How a fix interacts with the rest of the change, and what it breaks in callers, falls outside the review. L03 has carried the same two HIGH findings through three rounds. |
| The opening paragraph is the repository, the exact commit, "do not substitute", "say BLOCKED" | The substance of the request is two lines; commit pinning takes as much room as the review itself. |
| The previous report is pasted with the reviewer's own STEP lines ("STEP resolve commit: done ...") | Noise, repeated every round. |
| Nothing asks about the blast radius | No instruction to trace callers and consumers outside the diff (other services, UI, Excel, JDBC), or to check what the integration branch already holds from other lanes that touch the same code. |

Commit pinning has a real purpose (the review must judge the pushed commit), so one line of it
stays.

## Finding 2: the Chief's loop decision is a stateless count, and the owner is reached by counters

- The flowchart shows seven steps. The behaviour that decides outcomes lives outside it: more
  than 25 settings and about 30 prompt texts in `data/loop_prompts.toml` (fixer questions,
  owner cards, converging rounds, merge repair, deep conflicts, holds, priorities). The chart
  does not show where the owner comes in, or why.
- A Chief step (`chief_assesses_branch`, `chief_assesses_integration`) is one call with five
  inputs: the routine name, the branch, the step text, the review report, and the severity
  rules. Software then replaces its choice whenever it disagrees with the severity counts. In
  practice the outcome is fixed by counting HIGH and CRITICAL findings; the Chief adds nothing.
- The Chief never sees: what the lane is meant to achieve; earlier rounds and whether findings
  shrink or repeat; the owner's earlier answers for this lane or the project; findings the
  reviewer marked "owner decision"; the other lanes.
- Its outcomes are fix, merge, or "unclear" (the whole run pauses with a generic message). It
  cannot ask the owner a specific question, set an out-of-scope finding aside, or say "this
  finding contradicts what the lane was asked to do".
- The owner is reached by counters: after three fixer questions on one step, or three
  integration rounds. Real decisions reach the owner late, after fixers have spent rounds on
  them, while questions the rules could settle still produce cards.
- The Chief the owner talks to (Elkabeer, `data/chief_prompts.toml`) and the Chief that decides
  loop steps (`decision` in `data/loop_prompts.toml`) are separate calls with separate context.
  What the owner tells Elkabeer does not reach the next step decision.

## Questions

### Q1. What does each review round look at?

- **A (recommended): the whole change from the fork point, every round.** The earlier report
  comes with it as "check these are fixed". The reviewer sees how fixes interact with the rest
  of the change. Cost: each round reads more; with `review_by = "repository"` there is no size
  limit.
- B: as now, only the commits since the last review, plus the earlier report.

### Q2. Where does the lane's goal come from?

- **A (recommended): the plan entry the lane was queued from** (for Phase 2, its section of
  `work/fable-review-remediation-plan.md`), stored with the queued branch when the Chief queues
  it, and sent to the reviewer, the fixers and the Chief.
- B: the branch's own commit messages and handout (no change to queuing; less reliable).

### Q3. What may the Chief decide at a loop step?

- **A (recommended): one Chief with a case file and wider outcomes.** Each step gets a short
  case file: the lane goal, the rounds so far with the finding trend, owner answers recorded
  for this lane and project-wide, findings marked "owner decision", and the owner's standing
  instructions from the conversation. Outcomes: fix (with a note to the fixer on which
  findings matter and why), merge, ask the owner now (the Chief writes the card), set a finding
  aside as outside the lane (registered in the Hub), or stop the lane. Software keeps one hard
  guard: no merge with an open CRITICAL or HIGH finding the owner has not waived.
- B: keep the count-based decision, add only the case file as information.

### Q4. When is the owner asked?

- **A (recommended): by the Chief's judgment, with one backstop.** The Chief asks when the
  finding needs an owner decision (product, security contract, governing documents) the first
  time it appears. Backstop: a finding that survives two fix rounds forces the Chief either to
  change the fix instruction or to ask the owner.
- B: as now, after the question and round counters run out.

### Q5. The flowchart

- **A (recommended):** show the owner as a box in the chart, with each arrow into it labelled
  by its reason (owner decision finding, finding not converging, deep merge conflict), and move
  the timing and retry settings off the chart into a "Limits" panel.
- B: leave the chart as it is.

### Q6. Rollout

- **A (recommended): in two steps.** First Q1 and Q2 (the review prompt and the lane goal):
  mostly prompt text plus storing the goal when queuing, low risk, deployable at the next
  pause. Then Q3 to Q5, which change how the loop decides, with tests, at a second pause.
- B: all at once.

## Answers

Owner, 21 Nov 2026: "i agree to all recommendations". Q1 to Q6 are answered A. Step 1 (Q1, Q2)
comes first, then Q3 to Q5.

## Owner's further concerns (21 Nov 2026)

"1) are there any tests or gates run by the fixer or by the chief of staff? 2) is the old
isolated worktree deleted after the branch is merged and the fixer is ready for a different
task?"

### Tests and gates (what happens today)

- Fixers are told to run the focused tests of what they changed. All 21 fixes that completed on
  20-21 Nov report real test runs in their final message (pytest or vitest in a disposable
  container, with counts). Software does not check this: a fix is accepted when it is pushed,
  whatever its tests did.
- The GPT reviewer reads code only; it does not run tests ("execute tests: skipped").
- At a merge the Chief of Staff runs the focused tests only of files it changed in the merge;
  with no conflict it runs none, or reuses the branch's earlier evidence. Software refuses the
  merge only when the Chief itself reports the tests failed.
- Nothing runs the project's own test gate on the integration branch after merges. A
  combination of lanes that breaks the build or a test is caught only if the GPT reviewer spots
  it by reading.

### Q7. A test gate the loop runs itself

- **A (recommended): one gate per merge batch, run by software.** After a merge batch lands on
  the integration branch, the loop runs the project's narrow gate (its configured command, in a
  disposable container on the Deploy machine) before the integration review. A failure becomes
  the integration branch's next fix, with the failing output as its report. Fixers also end with
  a TESTS line (command and result) that software records and shows on the task.
- B: keep the fixers' own tests as the only evidence.

### Worktrees (what happens today)

- Every job gets its own worktree and removes it when the job ends: 22 of 22 fix jobs on 20-21
  Nov removed theirs. A worktree a failed job kept is swept after a set time. A fixer never
  carries a worktree to its next task.
- Merged branches stayed on the repository: 23 lane branches on origin, 11 already merged.
  Fixed (owner, 21 Nov 2026: "make the chief of staff do the delete when the merge is done"):
  the merge step deletes the merged branch once every commit of it is on the integration branch
  (commit 3f0aac3). Branches merged before that change are still there.

### Q7 answer and the worktree answer (owner, 21 Nov 2026)

"narrow tests to check the fix by the agent as part of the fix work, the fixer might create new
tests to verify the correctness of the fix, if the feature being tested can practically regress
even after the fix is applied, the fixer might choose to add the leanest and fastest form of the
test to the permanent test suites; the fixer chooses to run full test suite or full gate if the
impact of his work is expected to affect other areas, chief of staff might choose to run full
gates on a branch before merging based on assessment of the type of work done on the branch,
there is no need to delete the merged branches; it is required to delete the isolated worktrees
on the disk so that we do not run out of space"

- No software gate. The fix, change and owner-change prompts carry the fixer's rule; the merge
  prompt lets the Chief of Staff run the full gate on the merged result when the branch's work
  can affect other areas.
- The merged-branch delete (3f0aac3) is reverted; no branch was deleted while it was live.
- Worktrees: a blocked job, and a failed read-only job, kept their worktree until a 48-hour
  sweep; 11 such review worktrees held 4.3 GB on VM1. Now every job's worktree goes when the job
  ends (a writing job's work saved as a patch first); the 11 were removed.

## Q8. Who runs the queue for the test machine? (owner, 21 Nov 2026)

"bots will need to queue for deploying their branches and running tests on the test machine, do
we need to specify an organiser bot (jonny) or elkabeer can do that (handle the queue of
requests to deploy and run test suites and gates)"

What happens today:

- Every fixer runs its own disposable test containers on the Deploy machine (one Docker daemon),
  at the same time as the others; nothing makes them take turns.
- No Bot deploys a branch. A check that needs a running product stack, real Excel or Power BI
  is only listed in the fixer's DEFERRED-CHECKS line.
- VM1 gives the Bots, Elkabeer and the Deploy daemon together 2 CPUs and 10 GB of memory. Four
  fixers' test containers already share that; whether a full product stack fits beside them is
  not measured.
- The coordinator already queues jobs per machine (a machine's `max_jobs`, and the
  capabilities a job requires); a Bot's command inside a job has no queue.

Options:

- **A (recommended): software keeps the queue; Elkabeer decides what needs it.** Test slots on
  the Deploy machine: every heavy test command and every stack deploy goes through one shared,
  first-come-first-served queue (a lock the command waits on). Narrow tests share a small
  number of slots; a full gate or a stack deploy takes the machine alone. Elkabeer decides
  which branches need a full gate or a stack deploy (the Q7 rule) and asks for it; the fleet
  board shows the queue and who holds the machine. No extra model calls, nothing to fall
  asleep, and one owner of the function (the coordinator, which already queues jobs).
- B: Elkabeer runs the queue itself: each request is a Chief of Staff call that grants or holds
  a turn. Every turn costs a model call and waits for it, and a Bot's command already running
  cannot be held by a conversation.
- C: an organiser Bot (Jonny): a dedicated agent that takes requests and grants turns. The same
  costs as B, plus an agent that must stay up, and a second owner of what the coordinator
  already does (queueing work for a machine).

Before relying on stack deploys on VM1, the memory and CPU a full stack needs beside the
fixers' tests should be measured once.

Answer (owner, 21 Nov 2026): "Q8A".

## Q9. A Windows machine for Excel and Power BI tests (owner, 21 Nov 2026)

"the limit is we do not have a windows machine for excel, windows and powerBI tests accessible
from the bots, can we configure roshmagicbook to be that machine?"

What is known:

- roshmagicbook has real Excel, the Tessallite local CA certificate and the Excel harness
  (`D:\tessallite-excel-harness\excel-xmla`, driven by a scheduled task, because Excel needs a
  logged-in desktop session). It is reached by SSH as `rasha` from the Linux dev PC on the home
  network or the phone hotspot.
- VM1 is in Oracle's cloud and cannot connect into the home network. On 21 Nov it did not
  answer from the dev PC either (off, asleep or on another network), so whether Power BI
  Desktop is installed is not known.
- Excel must reach the stack under test: for a Bot's branch, the stack on VM1's Deploy machine.

Yes, it can be that machine, with these parts (recommended):

1. **Reach without new software:** roshmagicbook opens an outbound SSH tunnel to VM1 at sign-in
   (Windows' own OpenSSH, a scheduled task that reconnects). It carries VM1's calls to the
   harness one way and Excel's and Power BI's connection to the stack on VM1 the other way.
2. **Its own Windows account for tests**, not `rasha`: the Bots run as root on VM1, so whatever
   the tunnel reaches, every Bot can reach. A dedicated account limited to the harness folder
   keeps the personal files out of reach.
3. **In the bot:** roshmagicbook becomes a machine with the capabilities `windows-excel` and
   `powerbi` and one job at a time, so the coordinator's existing queue (Q8 A) gives the Bots
   turns. A Linux-side job drives the harness over the tunnel and collects its log.
4. **Availability:** signed in to that account, not sleeping, and not in use by a person while
   a run is on (a run closes Excel). When it is off, Excel and Power BI checks stay deferred,
   as today, and the board says so.

Owner decisions:

- (a) Use roshmagicbook as an always-on test machine on those terms, or only at set hours.
- (b) A dedicated Windows test account (recommended) or the existing `rasha` account.
- (c) Install Power BI Desktop on it if it is missing.

Answer (owner, 21 Nov 2026): "B use codex, powerbi installed". (a) not answered: the machine is
used whenever it is on and reachable.

Checked on 21 Nov 2026 over SSH from the dev PC: Windows 11 Home, 8 logical CPUs, 7 GB memory,
on mains power, sleep and hibernate off on mains; Excel at
`C:\Program Files\Microsoft Office\Root\Office16\EXCEL.EXE`; Power BI Desktop 2.158 at
`D:\Microsoft Power BI Desktop\bin\PBIDesktop.exe`; the harness at
`D:\tessallite-excel-harness\excel-xmla`; the `codex` account exists, is an administrator and
accepts the dev PC's SSH key; drive C has 5 GB free, drive D 333 GB (test files and caches go
on D).

Build order: (1) the test queue on VM1 and one measured product stack on the Deploy machine
(Q8); (2) the tunnel from roshmagicbook's `codex` account to VM1 and the machine in the bot with
the capabilities `windows-excel` and `powerbi`; (3) a job that runs a harness scenario against
the stack on VM1 and returns its log. Excel needs `codex` signed in to a desktop session.

## Step 2 as built (21 Nov 2026)

Plan and record: `work/chief-case-file-plan.md`. Two implementation choices within the answers:

- "Ask the owner" and "stop the lane" use the step's existing pausing outcome; no routine
  configuration changed.
- Q5: one arrow per step into one owner box crossed the whole chart and could not be read, so
  each step that can bring the owner in carries a "→ You" marker with its reason, and the owner's
  box with the reasons and the Limits table sits under the chart.

## What is blocked

Q8 is live (test queue, 21 Nov 2026). The Windows machine (Q9) waits for the owner to sign in to
roshmagicbook as codex; its wiring is in `work/chief-case-file-plan.md`.

## Q10. cleo as the test machine (owner, 21 Nov 2026)

"this is very un productive, setup cleo to be the test machine"; "nothing useful in cleo now".

What is known (checked 21 Nov 2026): VM 1 has two CPUs for Elkabeer, the Bots, the GPT
reviewer's browser and the Deploy machine, and cannot be resized; tests wait for CPU. cleo is
on the home network (192.168.1.188), Debian 13, Intel i7-8550U with 8 threads, 7 GB memory,
96 GB free on `/work`, Docker 29.8 with rootless support, idle, x86-64.

How it can work:

1. **Reach:** cleo keeps an outbound SSH tunnel to VM 1 (as roshmagicbook does); VM 1 cannot
   connect into the home network.
2. **One change point:** every heavy test already runs through `/shared/bin/test-slot`. It
   copies the job's folder to the same path on cleo (rsync over the tunnel), runs the command
   there and copies the results back. `test-stack` runs the same way. Bots change nothing.
3. **Containment (open):** whatever runs Docker can be root on that machine, and the tests are
   Bot-written code. A dedicated account with rootless Docker (no root on cleo) and a firewall
   rule that blocks that account from the home network keeps cleo's owner files and the other
   devices out of reach; the internet and the tunnel stay open.
4. **Capacity:** 8 threads but 7 GB memory: two test slots, or one stack and one slot.
5. **Excel (open):** roshmagicbook reaches a stack on cleo either over the tunnel through VM 1
   (no change to its containment) or directly on the home network (codex would need an
   exception for cleo's gateway port).
6. **arm64:** cleo is x86-64; VM 1's Deploy machine stays for arm64 checks (Bug-15141).

Owner's answers, 21 Nov 2026: containment "Dedicated account" (tessbot, rootless Docker, home
network blocked for that account); scope "Tests and stacks" (VM 1's Deploy machine stays for
arm64 checks only); Excel "Through VM 1" (no change to codex's containment).

## Q11. An owner question on integration-work stops every merge (open, 21 Nov 2026)

Owner, 21 Nov 2026: "why it blocked waiting me while work was queued in other lanes".

What happened: at 09:53 the integration-work fixer (Hazal2om) held a sign-in fix that needed a
product choice, and the Chief of Staff sent it to the owner. The run paused until the owner's
answer at 16:18. Four converged lanes (L10, L18, L31, L33) waited to merge the whole time, and
with no other lane enrolled every Bot except the paused one was idle.

Why: the routine setting `merge_requires_trusted_integration = true` (in the bot's design since
25 Oct 2026, not an owner decision). Nothing merges into integration-work until it is trusted at
its current tip (converged: no open finding). The reason for the rule: each merge is reviewed
against the last trusted point, so a fault can be traced to the merge that brought it; merging
onto an unconverged branch mixes the open finding with the new code, and the held fix must then
be redone on a moved branch.

Options:

1. **Park the finding (recommended).** When an integration fix needs the owner, the Chief of
   Staff records the finding as an open Issue Hub record carried with integration-work, puts the
   fixer's saved work aside, and lets the merges continue. The owner's answer starts the fix as
   its own step on the current tip. Merges keep their review trail; only the waiting finding is
   carried longer.
2. **Merge anyway while paused.** Converged lanes merge while the fix waits; each merge still
   gets its review. The held fix has to be redone on a moved branch, and the next review mixes
   the open finding with the new merges.
3. **Keep the rule, reach the owner sooner.** No change to the loop; an owner question sends an
   alert (for example a phone notification) so the wait is minutes, not hours.

Owner's answer, 21 Nov 2026: "Park the finding". Built as `park_integration_questions`
(`loop_parking`); a question is parked only when its records are in the tracker and the
integration branch has not moved since the fixer started, otherwise it waits as before.
Tests, 21 Nov 2026: `tests/test_loop_questions.py` (new: parked question lets merges go on and
the answer starts the fix on the moved tip; an answer during review reaches the next fix once; no
parking when the branch moved) with test_loop, test_merge_batch, test_conversation, test_work_order,
test_harness_limits: 157 passed (5 s); the Chief action suites: 134 passed (5 s); ruff clean.

## Q12. A track waits for its lane's merge before starting the next lane (answered, 21 Nov 2026)

Owner, 21 Nov 2026: "we have many idle agents and 21 queued tasks but none is picked up".

What is known (18:25 UTC): 21 lanes are queued in four tracks (A 12, B 4, C 8, D 1). Each track's
current lane (L10, L31, L18, L33) converged hours ago (L10 at 09:32) and waits to merge into
integration-work. `change_requests._holds_track`: a lane holds its track from its start until
its run is DONE (merged). Merges go one at a time, only while integration-work is trusted, each
with a full gate on cleo (and a second full gate on the base when the first fails); today
integration-work was untrusted for most of the day (owner questions, fix rounds). So the merge
line holds every track, and the fixer Bots sit idle.

Options:

1. **Release the track when its lane converges (recommended).** The next lane in the track starts
   from integration-work as it then is, while the converged lane waits for its merge. Fixers keep
   working; merges catch up in batches. Cost: a lane may start without its track predecessor's
   change, so the later merge can conflict in the same service; the Chief resolves a
   straightforward conflict, a deep one comes to the owner.
2. **Keep the rule.** Lanes start only after the previous lane in the track merged; no conflicts
   inside a track, but the fixers wait for the merge line.
3. **More tracks.** Spread the queued lanes over more tracks (up to `max_fixers`, 6); more lanes in
   flight, the same merge line.

**Owner's answer (21 Nov 2026): option 1, "When lane converges".** Built in
`change_requests.advance`: a lane whose run waits for, or is in, the merge step
(`scenario_runs.converged_subjects`) frees its track and does not count under `max_fixers`.
Test: `tests/test_work_order.py` (a lane under review still holds its track; once converged the
next lane starts from the current integration branch; fails without the change).

