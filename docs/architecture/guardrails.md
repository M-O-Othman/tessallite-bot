# Guardrails

Enforced by software, whatever a model proposes. They stay out of sight until they stop
something, and then say so in one sentence.

| Guardrail | Where |
|---|---|
| Every API call needs the web token when one is configured, in a header; only the log stream may carry it in its URL, and the access log hides it | `web/app.py`, `web/server.py` |
| The service will not listen on a network address without a token | `web/server.py` |
| Cross-origin calls only from listed origins, never with credentials | `web/app.py` |
| Only the service schedules: no client can tick the scheduler or claim and complete a routine step | `scheduler.py`, `loop_driver.py` |
| Machine and user names for SSH are plain names, never options; `--` ends the options | `config.py`, `coordinator._ssh_argv` |
| Configuration is validated on load and on every save; a rejected save changes nothing; each save is backed up | `config.py`, `config_store.py` |
| Unknown machines, harnesses, Bots, branches or tools are errors, never guesses | `config.py`, `planner.py` |
| Allowed remotes per project; protected branches are never written; `main` is always protected | `branches.py`, `worker.py`, `loop_git.py` |
| A protected branch is never queued in a routine | `scenario_runs.enqueue` |
| Model and effort names are plain names, never flags or placeholders | `config_sections.model_value` |
| Configuration saves are one read-change-write step under the coordinator's lock; the service always uses the saved file | `config_store.save_text`, `web/routes_settings.py` |
| Reviews and merges use exact commits; a branch that moved after its review is not merged | `loop_enrol.py`, `loop_git.merge_into` |
| A review report without its stated totals and reviewed commit is unreadable, never clean | `loop_adapters.read_verdict` |
| Merges are made by software, never forced | `loop_git.merge_into` |
| Branch copies never overwrite a branch and never create protected names | `loop_git.copy_branch` |
| The Chief of Staff's work-changing actions wait for the owner's button (proposed plans only when `[chat].confirm_before_dispatch` is on, the default) | `web/chief_front.py` |
| When the Chief of Staff's model is unavailable, the reply only reads the records; nothing is started, stopped or changed | `web/chat.py`, `web/chief_front._fallback` |
| A routine is saved only after the configuration loader accepts it; the Chief of Staff's routine waits for Save | `routine_design.py`, `web/chief_actions.py` |
| Harness prompts are passed by stdin, argument or file, never through a shell string | `agents.py` |
| Uploaded pictures are checked by content (PNG or JPEG structure, at most 2048 px, 2 MB), stored privately | `web/routes_bots.py` |
| Model-written markdown is escaped before rendering | `web/static/markdown.js` |
