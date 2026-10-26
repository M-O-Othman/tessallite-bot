# Team experience transformation — plan

Governing spec: [`docs/product/spec.md`](../docs/product/spec.md). Owner requirement:
[`docs/product/requirements.md`](../docs/product/requirements.md). Open questions:
[`docs/decisions/questions/questions_team-experience.md`](../docs/decisions/questions/questions_team-experience.md).

## Parent objective (owner, 2026-10-25, verbatim in substance)

"I want you to undertake the responsibility of the big transformation. You know what we do
with OpenClaw, what Grokbot offers, what is needed and the gap. Work spec-first so you do
not get lost in the details." · "I want to deliver the ability to run these review and fix
cycles with ease and joy, similar to what Grokbot offers." · "Governance and control are a
helper function, not the target."

Phases (spec section 8): A talk and watch · B Tessallite runs here · C team at a glance ·
D new routines by configuration. Each phase is accepted live on http://linuxOX:8123/.

## Phase A roster — Talk and watch

Story to pass: on the sample project the owner types "add branch demo-1 to the enhancement
loop" and watches review, fix, re-review, merge and integration review narrated in the
conversation, without opening settings.

| Lane | Status | Acceptance | Depends on | Verification |
|---|---|---|---|---|
| A1 Conversation on the server | DONE | One persistent conversation per project (`conversation_entries`): owner, Chief of Staff, event chip, decision card, briefing. Browser loads and polls it; no sessionStorage history. Markdown rendered safely (own small renderer, no new dependency). Identifiers only inside a Details expander. | — | API tests; two browsers see the same conversation |
| A2 Chief of Staff front door | DONE | Every owner message goes to the Chief of Staff with recent conversation, a ledger facts snapshot and the action catalogue; returns `{reply, actions[]}`. Actions: enrol_branch, switch_routine, stop_task, retry_task, answer_decision, run_plan (preview card). Software validates; work-changing actions run or become a decision card per catalogue entry. Phrase matching kept only for button actions. Canned overview and host/database cards removed. | A1 | tests with a stub model: question, enrolment, switch; live: "how are we doing?" answered from records |
| A3 Narration | DONE | Each significant task or routine transition writes one event chip from per-outcome sentence templates in a data file; identical repeats collapse. Covers enrol, review started/finished (with severity counts), fix assigned/pushed, re-review, merged, integration untrusted/trusted, blocked (reason), needs owner. | A1 | tests per transition; live chip sequence |
| A4 Routine switches | DONE | Per-routine persisted switch (database), off by default; engine always ticks, runs only switched-on routines; switch-off finishes current step and starts nothing new. Right panel Routines tab lists routines with description, switch, state, last/next run. Chief of Staff can switch with confirmation. `background_tick` becomes emergency stop only. | — | tests; live toggle |
| A5 Team activity lines | DONE | Left column: role badge and one present-tense sentence from the member's current or last task. | A3 | UI test; visual check |
| A6 Truthful review results | DONE | A review report without a severities line and the reviewed SHA is `invalid`, never clean; the review prompt asks for both. Sample review machine and integration branch ready. | — | parser tests on real report fixtures |
| A7 Live story | TODO | Full sample story run live, plus one failure (branch moved during review) reported in plain words. Recorded in `docs/VERIFICATION_LOG.md`. | A1–A6, Q2 | live run evidence |

## Evidence (phase A so far)

- Suite: 235 passed (`python3 -m pytest tessallite_bot/tests`), including `tests/test_conversation.py`
  (entries, narrator, routine switch gating claims, front door with stub model, routes) and the
  report verdict test in `tests/test_loop.py`.
- Live on http://linuxOX:8123/ (sample project): "How are we doing?" answered by the Chief of
  Staff from the records in markdown, no identifiers; Routines panel with switches; team
  activity lines and role badges. The service needed `~/.npm-global/bin` on its PATH for `pi`.
- Q1 settled by measurement: `pi` with DeepSeek at high thinking answers in about 3 seconds,
  so one model setting serves conversation and planning.

## Working rules for this plan

- Judge every lane by what the owner sees; build supporting machinery only as deep as the
  story needs (spec section 1).
- Reuse the existing code: task ledger, scenario runs, loop driver, adapters, chief_chat.
- Commit on `main` of tessallite-bot in lane-sized commits; full test suite green before
  each push to `git.tessallite.io`.
- Scratch and caches under `/media/oz/work`, never the root disk.

## Scope check

Items at risk of deferral: none yet. Phase B depends on owner decisions in the questions
file (cutover approach). Ledger unification (D1), tool contract (D3) and policy pack (D2)
are deliberately pulled into later phases only where their stories need them (spec 8).

## Phase B roster — Tessallite runs here (owner, 2026-10-26: "port the loop of tessallite workspace; one fixer on linuxOX, one on Cleo, one on Alex, each in an isolated worktree; do not start the loop yet, just fix all configuration needed")

| Lane | Status | Acceptance | Verification |
|---|---|---|---|
| B1 Configuration | DONE | Project `tessallite` on git.tessallite.io, reviews read the GitHub mirror `M-O-Othman/tessallite-workspace-mirror`; routine `tessallite_loop` (integration branch `integration-work`, no waivers, switched off); reviewer `gpt_linuxox` (OpenClaw's GPT-linuxox on Cleo) on machine `cleo_review`; fixers Hazal20m on linuxOX, Faza3 on Cleo, Hagras on ALEX, each with worktrees on its machine's work disk; loop branches writable, `main`, `investor-demo`, `merged-work`, `pending-verrification`, `migration/*`, `preserve/*` protected | config loads; bot probe passes on linuxOX, cleo, cleo_review |
| B2 ALEX ready | DONE | WSL on ALEX answers over SSH; Codex, Claude, pi and Git signed in inside WSL; clone at /home/mothm/tessallite-bot/checkouts/tessallite-workspace; machine `alex` enabled | bot probe passes on alex |
| B3 Cutover | TODO (owner) | OpenClaw's Tessallite loop stopped; group branches enrolled through the Chief of Staff; routine switched on | first branch completes a cycle here |

Known gaps carried into B3 (not blocking configuration):
- Review base: OpenClaw measures a branch from the later fork point of main or integration-work; this product uses main.
- Timeout count per commit with hold and WhatsApp alert, merge-conflict resolution task, findings carry-over, test-evidence gate (spec section 6) are not built yet.
- Faza3's Codex on Cleo is signed in with a ChatGPT account, which does not offer gpt-6-luna.

Isolated checkouts (shared objects with the existing repository on each machine):
- linuxOX: /media/oz/work/tessallite-bot/checkouts/tessallite-workspace, worktrees in /media/oz/work/tessallite-bot/worktrees
- Cleo: /work/tessallite-bot/checkouts/tessallite-workspace, worktrees in /work/tessallite-bot/worktrees


## Remediation and routine builder (owner, 2026-10-26: "start working on your findings + the automation page is impossible to use ... either the Chief of Staff fills it from the scenario the user describes, interrogating until it has enough, or an intuitive builder like n8n")

Source: [`work/reviews/deep-review-2026-10-26.md`](reviews/deep-review-2026-10-26.md), plan RP-2026-10-26; builder: spec section 6a.

| Lane | Items | Status |
|---|---|---|
| L1 Review base and verdict | LOOP-1, LOOP-2 | DONE (real branches: 390→9, 298→11, 303→7 commits reviewed) |
| L2 Fixer workspace and acceptance | LOOP-4, LOOP-5, LOOP-6, LOOP-10 | DONE (live config: Claude fixer may run run-like-ci.sh; tessallite has no fixer cap, three fixers work at once) |
| L3 Integration trust and recovery | LOOP-3, LOOP-7, LOOP-8, LOOP-9, LOOP-11, LOOP-12 | DONE (LOOP-11 HTTP claim/complete moves to L5) |
| L4 Front door safety | CHIEF-1..7, DEAD-2 | DONE (a branch the owner did not name gets a decision card; protected branches refused at enqueue; model, Git and planner calls outside the lock; model/effort names validated in the loader and the Chief path; one message at a time, stale flag ignored, failed replies apologise; switch needs a real boolean; settings saves read-change-write under the lock, the stale app config copy removed; CHIEF-5/DEAD-2 done in L7; CHIEF-8 stays an enhancement; `TestFrontDoorSafety`, `test_a_saved_token_applies_at_once`) |
| L5 Web security and API surface | SEC-1..3, ARCH-1 (remove claim/complete/tick endpoints, recommended) | DONE (no network bind without a token; query token only on the log stream; constant-time compare; CORS off by default and outside auth; SSH names validated, `--` before the target; claim/complete/tick removed; `test_service_safety.py`, `test_web.py`, `test_feature_map.py`) |
| L6 Scheduler in watch | DOC-2 | DONE (`scheduler.run_pass` shared by the web timer and `watch`; `test_service_safety.py`) |
| L7 Legacy removal | DEAD-1, DEAD-3, DEAD-5, DEAD-6, TEST-1 | DONE (GPT bridge module and `[gpt]` settings removed; typed-command chat removed, the model-down fallback answers status only (also CHIEF-5/DEAD-2); `POST /api/chat` and saved-plan/enrol card actions removed; log card kept behind Show log; `[chat].confirm_before_dispatch` honoured by the Chief of Staff (decision Q1); Team Lead renamed; pyflakes clean; feature map rewritten: every former feature reachable, `tick` and `clear` retired, owner to confirm; `test_chat.py`, `test_feature_map.py`, `test_conversation.py`) |
| L8 UI polish | UI-1..4 | DONE (side panel redraws a section only when its data changed; roster no longer aria-live; routine switch and decision failures shown, buttons re-enabled; decisions answered in another browser redrawn; hidden tabs stop polling; scrolling honours reduced motion; content files cached by modification time; loop board counts in one query; tests in `test_conversation.py`, `test_service_safety.py`) |
| L9 Documentation and packaging | DOC-1, DOC-3..7, PKG-1..3, HYG-1..2 | DONE (README token step and first steps; user guide and usage rewritten around the conversation, routines and the Automation page; routine switch step in the seed guide; architecture slips corrected, unused `briefing` kind removed; example config: token_env on, integration branch no longer protected, team and tool examples; wheel carries the seeds and no tests; finished plans archived. Skipped on the owner's word (2026-10-26, "do not do ceremonial test or CI plays"): PKG-3 (CI on 3.11, lint step). HYG-2 (team pictures in git) left to the owner) |
| R1 Routine design in the conversation | spec 6a.1: interrogation, routine card with flow, save/change/discard | DONE (Chief of Staff interviews the owner (prompt rules), `design_routine` is checked by the loader and drawn as a routine card with Save, Change, Discard; saved switched off unless asked; `TestRoutineDesign`; checked on a throwaway server: card drawn, Save writes the routine) |
| R2 Automation page as a flow canvas | spec 6a.2 | DONE (Automation page redrawn as a flow canvas: routine list, step boxes with labelled outcome arrows, side panel for the selected step or the routine settings, Add step, Save, Discard; shared `flow.js`; saves through `routine_design` (the page no longer drops `max_fixers`); tool library moved to `tool-library.js`; `test_scenarios.py`, `test_tools.py`; checked in the browser on the live service) |

Order: L1 → L2 → L3, L5, L6 → L7 → L4 → L8 → R1 → R2 → L9.
