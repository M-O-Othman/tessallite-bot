# Conversation and narration

## One conversation per project

`conversation_entries` holds five kinds of entry: `owner`, `chief` (markdown), `event` (one
line), `decision` (a question with buttons, answered once) and `briefing`. The page polls
`GET /api/conversation?after=<id>`; every browser sees the same conversation. Identifiers
(plan ids, run ids, SHAs, paths) are kept out of text; details stay in the database.

## The Chief of Staff front door

`chief_front.submit` stores the owner's message, sets the "thinking" flag and answers in a
background thread:

1. Prompt = `data/chief_prompts.toml` (identity from `[chief]`, rules, action catalogue) +
   the last 16 entries + a facts snapshot (`chief_chat._snapshot`: Bots, runs, tasks,
   routines, Bot models) + the owner's message.
2. The planner harness answers once (`chief_chat.ask_model`); the reply must be one JSON
   object `{reply, actions}`.
3. Actions are validated:

| Action | Effect |
|---|---|
| `enrol_branch` | queues the branch at once; if its routine is off, a decision card offers to switch it on (also the way to retry a blocked branch) |
| `switch_routine` | decision card; the button switches |
| `prepare_branch` | decision card; the button creates an exact copy of a branch and enrols it |
| `set_bot_model` | decision card; the button saves the Bot's model and effort through a validated configuration save |
| `run_plan` | a plan preview card; the owner's Start button dispatches it |

4. If the model cannot be reached or answers unreadably, the earlier phrase-matched chat
   answers from the records, as text only.

## Event lines

`narrator.narrate` reads events after its cursor and writes one line per significant event,
chosen from `data/narration.toml` by `<kind>:<adapter>:<outcome>` and filled from the event and
its routine history (severity counts, reason, Bot name). No model is called. A line identical
to the previous one for the project is written once. The first pass only sets the cursor.

## Side panel and team column

`operations.summary` feeds the side panel: Bots with an activity line
(`narrator.activity_line`), the loop board (`narrator.loop_board`, one plain line per branch
per routine), routines, attention items. `live-network.js` draws the Chief of Staff, tools,
Bots and branches and animates a connection only while that step is running.
