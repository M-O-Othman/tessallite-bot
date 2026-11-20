# Conversation and narration

## One conversation per project

`conversation_entries` holds four kinds of entry: `owner`, `chief` (markdown, may carry
cards), `event` (one line) and `decision` (a question with buttons, answered once). The page polls
`GET /api/conversation?after=<id>`; every browser sees the same conversation. Identifiers
(plan ids, run ids, SHAs, paths) are kept out of text; details stay in the database.

## The Chief of Staff front door

`chief_front.submit` stores the owner's message (actions and buttons are in `chief_actions`), sets the "thinking" flag and answers in a
background thread:

1. Prompt = `data/chief_prompts.toml` (identity from `[chief]`, rules, action catalogue) +
   the last 16 entries + a facts snapshot (`chief_chat._snapshot`: Bots, runs, tasks,
   routines, Bot models) + the routine-building facts (tools with their outcomes, existing
   routine definitions) + the owner's message.
2. The planner harness answers once (`chief_chat.ask_model`); the reply must be one JSON
   object `{reply, actions}`.
3. Actions are validated:

| Action | Effect |
|---|---|
| `enrol_branch` | queues the branch at once when the owner's latest message names it, otherwise a decision card asks first; protected branches are refused; if its routine is off, a decision card offers to switch it on (also the way to retry a blocked branch) |
| `switch_routine` | decision card; the button switches |
| `prepare_branch` | decision card; the button creates an exact copy of a branch and enrols it |
| `set_bot_model` | decision card; the button saves the Bot's model and effort through a validated configuration save; a value that is not a plain name is refused |
| `design_routine` | checked by the configuration loader (`routine_design.check`), then a routine card drawing the flow with Save, Change and Discard; Save writes it switched off unless the owner asked for it on; a broken routine is answered with the reason so the model can correct it |
| `run_plan` | a plan preview card; the owner's Start work button dispatches it (with `[chat].confirm_before_dispatch = false` the work starts at once and a plan card is shown) |

4. If the model cannot be reached or answers unreadably, a status answer from the records
   (`chat.answer`: patterns in `data/chat_phrases.toml`, every intent read-only) is given as
   text, with a note that nothing was acted on.

One message is answered at a time per project: a second one while the reply is in progress is
refused (a flag older than the planner timeout plus a minute is treated as left over). A reply
that fails leaves a short apology, never silence. The model, Git and planner calls run without
the coordinator's lock; only the database writes take it, so the page and the scheduler never
wait for the model.

## Plan cards

A plan card (`chat.plan_card`) shows the work in plain sentences; Show details adds the jobs
by dependency level, each job's report, Amend and Show log (the log card, live while the plan
runs). Its buttons call `/api/chat/action` (stop, resume, approve only), `/api/chat/dispatch`
(Start work on a preview) and `/api/chat/plan/<id>` (a running card refreshes itself).

## Event lines

On every scheduler pass and whenever the page polls, `narrator.narrate` reads events after its cursor and writes one line per significant event,
chosen from `data/narration.toml` by `<kind>:<adapter>:<outcome>` and filled from the event and
its routine history (severity counts, reason, Bot name). No model is called. A line identical
to the previous one for the project is written once. The first pass only sets the cursor.

## Side panel and team column

`operations.summary` feeds the side panel: Bots with an activity line
(`narrator.activity_line`), the loop board (`narrator.loop_board`, one plain line per branch
per routine), routines, attention items. `fleet-view.js` draws the fleet as a transit map: the
stages are stations, each lane a token at its stage, and each crew member at work sits on its
lane's token. It reads only the recorded operations data and redraws only when a recorded state changes.
