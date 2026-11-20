# Portal: chat archive, task punchcard, live network, compact cards, loop flowchart

Status: DONE and deployed on VM 1 (f541039, 2026-11-20): /api/tasks/board, the board on /api/operations, loop steps and the chat archive point answer live.

## Owner request (verbatim, 20 Nov 2026)

"need to additional features at the automation portal 1)clear old chats oprion (Achive chat
history from a specific date or based on a command clear chat to Elkabeer) 2)ltask list at the
righ pannel : shows punchcard style dialog box with all planned , complated tasks with a very
brief representation of current status , and history (implementation duration , review duration
and number of findings by sevirirty , fix duration ... displayed in compact format ) 3)fixing the
automation diagram to illustrated planned and active tasks , enhance the layout and animation
4)fix the task cards at the right pannel to show the information in more compact way with better
illustration of task name and details 5)add a new button at the righ bannel to display the
flowchart graph of the running loop as popup dialogue bix"

Owner answers (20 Nov 2026):
- Archive: "Hide, Elkabeer forgets" — archived messages leave the chat and the Chief of Staff's
  context; they stay in the database, can be shown again and restored. Open decision cards are
  never archived.
- Task list: "Stage grid" — one row per task, columns make / review / fix / merge, each cell a
  done / running / planned mark with its duration and findings by severity; filters.
- Diagram: "Improved network" — keep Chief -> GPT review / Merge -> Bots -> branches; add the
  queue and the make step; clearer layout and animation.

Recorded decision that applies: a typed command that changes things answers with a confirm card;
only its button acts (`docs/decisions/questions/questions_chat-interface.md` Q3).

## Roster

| Lane | Status | Acceptance | Verification |
|---|---|---|---|
| F1 chat archive | DONE | Archive before a date or everything now, from the chat menu or by telling the Chief ("clear chat", a confirm card). Archived entries are not returned by `conversation.entries` (so neither the page nor the Chief's RECENT CONVERSATION sees them) except unanswered decisions; "Show archived" lists them; "Restore" brings them back. | unit tests on `conversation` and the route; Chief action through `carry_out` |
| F2 task punchcard | DONE | Right-panel button "All tasks" opens a dialog: every change task (queued, running, done) and every routine branch without one, with track, order, a one-line status, and per stage (make, review, fix, merge) a mark, duration, review count and findings by severity; filters All / Planned / Active / Done and by track. | unit test of `task_board.rows` on recorded jobs, events and history |
| F3 live network | DONE | The network shows the queue (count, next lane per track) and a change being made (Bot -> branch tile, "making"); layout spaced by column, animation on active edges kept, reduced motion respected. | `/api/operations` carries `making` and `queue`; served-page test |
| F4 compact cards | DONE | Branch cards: name on one line with track/stage badges, Bot, findings chips, age; change tasks being made appear as cards. | served-page test; visual check on a copy of the VM 1 database |
| F5 loop flowchart popup | DONE | Right-panel button opens a dialog with the flowchart of each enabled routine, a "make the change" step before it when the routine has change tasks (Bug-15054), and on each step the branches now at it. | served-page test; visual check |

## Design

- F1: `conversation.archive(db, view, before_utc=None)` stores the highest archived entry id per
  view under `chat_archived:<project or *>` in `conversation_state`; `entries()` skips ids at or
  below it unless asked, keeping unanswered decisions. Routes: `POST /api/conversation/archive`,
  `POST /api/conversation/restore`, `GET /api/conversation?archived=1`. Chief action
  `archive_chat` (card Archive / Not now, carry_out `archive_chat`).
- F2: `task_board.py` (read only) joins change tasks, routine runs, `scenario_history` evidence
  (`plan_id`, counts, outcome) and job events (start, end). Route `GET /api/tasks/board`.
  Front end `task-board.js` in a native `<dialog>`.
- F3/F4: `operations.summary` adds `making` (change tasks running, with Bot and since) and
  `queue` (count and next lane per track); `loop_board` adds `step` (the run's current step).
- F5: `flow.js` takes an optional prelude step and per-step markers; `loop-flow.js` opens the
  dialog from the right panel with `/api/scenarios` definitions and the board's `step`.

## Test record

| When | Command | Scope | Outcome | Time |
|---|---|---|---|---|
| 20 Nov | `pytest -q tessallite_bot/tests/test_conversation.py` | F1 conversation, routes, Chief action | 70 passed | 4 s |
| 20 Nov | `pytest -q tessallite_bot/tests/test_task_board.py` | F2 board (first run failed on test setup: completed task needs outcome and evidence; scenario_history.next_event not null; fixed in the test) | 1 passed | 3 s |
| 20 Nov | `pytest -q -x` test_task_board, test_conversation, test_operators_operations, test_loop, test_loop_questions, test_web, test_orchestrator | every changed path (operations summary, loop board, served pages) | 181 passed, 11 subtests | 9 s |
| 20 Nov | `pytest -q tessallite_bot/tests/test_task_board.py` | rerun: sort order and planned stages changed after the visual check | 1 passed | 3 s |
| 20 Nov | `ruff check` on the ten changed Python files | lint | 4 errors, all in `tests/test_conversation.py` and identical on HEAD (known issue "lint errors on main"); none in this change | 1 s |
| 20 Nov | `node --check` on the eight changed scripts | syntax | ok | 1 s |
| 20 Nov | Visual check: VM 1 API read with GET only and the new board computed read-only from its database, served with the new front end by a local stub; screenshots of the panel, task list, network, flowchart and chat history (Playwright) | F1 to F5 on real data | fixed after the first look: planned stages unmarked, sort order, "$make" title, dimmed nodes see-through, crowded Bot labels, duplicate Bot name on making cards, clipped step markers, archive dialog Close position | — |
