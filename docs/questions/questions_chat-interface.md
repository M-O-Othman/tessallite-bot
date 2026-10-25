# Questions: chat interface, saved plans, branch rules and fleet

Status: Q4, Q6 and Q7 answered; Q1, Q2, Q3 and Q5 stand as implemented unless the owner says otherwise. Each question records the conservative choice that was implemented so work
could continue. None of them blocks the current build.

## Q1. Should a chat instruction run at once or after a preview?

The owner said instructions go to the existing planner. The old console separated "Dry Run"
from "Dispatch".

* Option A: send the text to the planner and dispatch at once.
* Option B: show the planner's interpretation as a card with Dispatch and Discard; dispatch
  reuses that interpretation (no second planner call).

Implemented: B, behind `[chat].confirm_before_dispatch = true`. Setting it to `false` gives A.

## Q2. What is a "group" in "which groups converged?"

In the Tessallite workspace a group is an issue-group branch worked by a recurring loop.

Implemented: a group is one saved plan's series of runs, reported per branch the runs wrote
to. A group has converged when its schedule stopped because a stop condition was met, or when
the latest run's job output contains the plan's `stop_when_output_contains` marker. The bot
does not judge review findings itself; the marker is the owner's own wording in the saved plan.

## Q3. Typed Stop and Approve

Typing "stop P-20261025-001" could stop work by mistake (a typo in the plan id).

Implemented: typed Stop, Resume and Approve return a confirm card; only the card's button acts.
The inline buttons on plan and job cards act directly.

## Q4. Web server open on all interfaces without a token

The running web server on this host binds `0.0.0.0:8123` and its configuration has no
`[web].token`, so any host on the network can read plans and rewrite the configuration file
(which decides which commands run on every machine). The owner asked to keep binding and
token authentication as they are; nothing was changed. `[web].token_env` was added so a token
can live in a gitignored env file rather than in the configuration.

Answered (owner): a token is set (kept in the gitignored env file, named by `token_env`).

## Q5. Which folder holds the parent-folder documents?

`/media/oz/work/my-code/tessallite-automation` is not a git repository. Its `Docs/ui-specs.md`
is the only copy of the UI specification.

Implemented: the specification was copied into the repository at `docs/ui-specs.md` (rewritten for
the chat interface). The parent folder's `docs` and `Docs` were merged into one `docs` folder;
the older copies there are superseded by the repository's `docs/` and say so in the parent
README.

## Q6. Planner agent while Codex is out of credit

The configured planner (`[planner].agent = "codex"`) answers "usage limit" until 30 October
2026, so every new plan fails at interpretation. The live verification used `claude` as the
planner in an isolated copy of the configuration; the real configuration was not changed.

Answered (owner): the planner is `pi` with `deepseek/deepseek-v4-pro` at high thinking.

## Q7. Claude in code mode needs edit permission

The configured `claude` agent passes no permission arguments in `code` mode, so in print mode
it cannot edit files. The live code-writing run added
`--permission-mode acceptEdits --allowedTools Read,Edit,Write,Bash(git *)` for `code` mode in
the isolated copy only.

Answered (owner): added to the real configuration.
