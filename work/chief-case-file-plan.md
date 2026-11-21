# Chief case file, owner timing, test queue, Windows test machine — plan

Status: IN PROGRESS. Answers: `docs/loop-review-and-chief-open-questions.md` (Q3, Q4, Q5, Q8,
Q9 answered A or as written there). Step 1 (Q1, Q2) is live since b2f66ac.

## Owner request (verbatim, 21 Nov 2026)

- "i agree to all recommendations" (Q1 to Q6 A).
- Q8: "Q8A, but the limit is we do not have a windows machine for excel, windows and powerBI
  test accessible from the bots, can we configure roshmagicbook to be that machine?"
- Q9: "B use codex, powerbi installed".
- "proceed".

## Design decisions (implementation choices, within the answers)

- The decision step keeps the routine's declared outcomes. "Ask the owner" and "stop the lane"
  are two decision kinds the software maps to the step's pausing outcome (the one leading to
  `$pause`); no routine configuration changes. Both post a card the Chief wrote.
- The owner's choice on such a card goes back to the same decision step with the answer added
  to the case file; a waiver option records the waived finding ids for that report, and the
  merge guard counts them as closed. Only the owner waives a CRITICAL or HIGH finding.
- The Chief may set aside a MEDIUM or LOW finding as outside the lane: it joins the run's
  existing `out_of_scope` record (the one fixers fill), so the next review does not count it; it
  stays registered in the Hub. A CRITICAL or HIGH set aside by the Chief becomes a question to the
  owner instead.
- Backstop (Q4): a CRITICAL or HIGH finding seen in three reviews in a row (it survived two fix
  rounds) and a plain "fix" decision with no new note become a question to the owner.
- Finding identity across reviews: the same id and the same file, or the same title words.
- Flowchart: one arrow per step into an owner box crossed the chart (checked in the preview), so
  each step that can bring the owner in shows a "-> You" ending with its reason and the owner's box,
  the reasons and the Limits table sit under the chart. Server names the routes; texts and limits
  in `[flowchart]`.
- The test queue is one lock per Deploy machine slot, taken by a command wrapper the Bots call;
  no new service.

## Roster

| Lane | Status | Acceptance | Dependency | Verification |
|---|---|---|---|---|
| C1 Case file | DONE | each Chief decision prompt carries: lane goal (integration: the goals of the lanes merged since it was last trusted), every review of the branch with counts, findings that recur, earlier decisions and notes, fixer questions and answers, owner answers for the branch and the latest project-wide, the owner's latest messages | none | unit tests on the case text from recorded history |
| C2 Wider outcomes | DONE | decision JSON may carry `note` (to the fixer), `set_aside` (ids and reason), `ask_owner` / `stop` with a card; the fixer prompt shows the note; set-aside MEDIUM/LOW leave the counts; blocking set-aside asks the owner; the merge guard holds for unwaived CRITICAL/HIGH | C1 | decision and guard tests |
| C3 Owner answer path | DONE | card options carry the answer and optional waiver ids; choosing one requeues the run at its decision step with the answer; waived ids count as closed for that report | C2 | action and requeue tests |
| C4 Backstop | DONE | recurring blocking finding after two fix rounds with no new note becomes an owner question | C1, C3 | decision test |
| C5 Flowchart | DONE | owner box with labelled reasons; Limits panel with the values in force | C2 | UI check in the preview; API test |
| C6 Docs | DONE | user guide, loop-and-routines architecture doc, questions doc | C1-C5 | doc check |
| C7 Deploy step 2 | TODO | deployed at a pause, running code confirmed | C1-C6 | service status |
| Q8a Measure a stack | TODO | one product stack on the Deploy machine beside the fixers' tests: memory and CPU recorded | none | measurement in this plan |
| Q8b Test queue | TODO | heavy test commands and stack deploys wait in one queue per Deploy machine; full gate or deploy takes it alone; board shows holder and waiters | Q8a | queue tests; live check |
| Q9a Tunnel | TODO | roshmagicbook `codex` keeps an outbound SSH tunnel to VM1 | owner keeps `codex` signed in | tunnel answers from VM1 |
| Q9b Machine in the bot | TODO | machine with `windows-excel`, `powerbi`, max_jobs 1 | Q9a | config loads; job routed |
| Q9c Harness job | TODO | a job runs a harness scenario against the VM1 stack and returns its log | Q8b, Q9b | one live run |

## Test record

| When | Command | Scope | Outcome | Time |
|---|---|---|---|---|
| 21 Nov | `pytest -n 0 tests/test_chief_case.py` | new decision, case file, owner path, backstop, flowchart, integration goal | 8 passed | 1 s |
| 21 Nov | `pytest tests/test_chief_case.py test_loop.py test_loop_questions.py test_loop_resilience.py test_scenarios.py test_merge_batch.py test_chief_merge.py test_job_carry.py test_web.py` | changed loop, decision, scenario API and web paths | 158 passed | 15 s |
| 21 Nov | `node --check` on loop-flow.js, flow.js, loop-history.js; `ruff check --select F` on changed modules | syntax and unused names | clean | 2 s |
| 21 Nov | local preview (test config, pausing routine): Loop flowchart | owner markers, owner box, Limits table | as designed after one layout change | manual |
