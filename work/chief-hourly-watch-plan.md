# Chief of Staff hourly watch

Status: built (2026-10-27); live proof on VM 1 pending.

## Owner request

"also i want a persistent ticker to rin every 1 hour to review the running plans for any thing
wrong and fix any problem in configuration or alert the user for problems or ask the user for
direction (do the task you are doing right now watching over the running loop)"

## What it does

Every hour (configurable) the Chief of Staff reviews the running work of every project, the way
a person watching the loop would, and acts on what it finds:

1. **Fix** configuration problems it can fix safely: through the existing validated, backed-up
   saves only, and only where the right value is not in doubt (for example a Bot model saved as
   `GPT-6.1-Sol` that the harness rejects, corrected to `gpt-6.1-sol`). Each fix is reported in
   the conversation with its backup.
2. **Alert** the owner to problems it cannot fix: a message in the conversation and a
   notification, once per problem (not every hour while it lasts).
3. **Ask** for direction when the right action is a choice: a decision card (the existing owner
   question flow), for example "enhancement has no changes and is retried every 10 minutes:
   stop it?".

Quiet when nothing is wrong: no hourly "all good" message.

## Findings (facts from the bot's own records; no model needed to detect them)

| Finding | Source |
|---|---|
| A run postponed again and again for the same reason (e.g. no changes to review) | scenario_runs, events |
| A run blocked or paused waiting for the owner for more than an hour | scenario_runs |
| A job running longer than its harness timeout | jobs, events |
| The same failure repeating across jobs of one Bot or harness (e.g. model not supported) | jobs results |
| A machine not answering | events (machine_unreachable) |
| A Bot whose saved model or effort its harness rejects | job errors, harness check |
| A routine switched on with nothing queued for a long time | routine_switches, scenario_runs |

The Chief model reads the findings with the project's state and chooses fix, alert or ask for
each; its prompt and the limits live in data/chief_prompts.toml, the interval in
`[chief] watch_interval_minutes` (60; 0 turns the watch off).

## Boundaries

- Never stops, deletes or merges work on its own; those are asked.
- Configuration fixes only through the existing validated saves, never by editing files.
- Every fix and alert is in the conversation; nothing silent.

## Lanes

| Lane | Status | Acceptance |
|---|---|---|
| W1 Findings collector | DONE (watch.py; tests/test_watch.py) | `watch.findings(coordinator)` returns each finding above from the records; tests seed each case |
| W2 Hourly trigger | DONE (scheduler pass; `[chief] watch_interval_minutes`, Chief of Staff settings page) | background tick runs the watch when due; interval from config; survives restart (last run recorded) |
| W3 Chief decides | DONE (chief_front.respond source="watch"; data/watch.toml) | findings go to the Chief model; fix / alert / ask applied through existing actions; a problem is alerted once |
| W4 Live proof on VM 1 | TODO | the watch finds run #6 (enhancement, no changes) and asks the owner |

Added 2026-10-27: a blocked run whose branch moved since it was blocked is reported again
(`_note_new_commits`), and anything the Chief proposes in reply to the watch is a card; a choice
is asked with the `ask_owner` question card.

Not built from the first list: a Bot setting the harness rejects is found through its repeated
failure ("model is not supported"), not by trying every setting; a routine switched on with
nothing to do is not reported (it is not a problem by itself).
