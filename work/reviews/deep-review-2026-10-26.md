# Deep review — tessallite-bot before it takes over the Tessallite loop

- **Mode:** PLATFORM_AUDIT with release-readiness verdict (owner: "deep review on everything before we make it work")
- **Pinned state:** `main` at `f0c7120` (2026-10-26); live configuration `~/.config/tessallite-bot/config.toml`
- **Scope:** the whole repository; three independent read-only reviewers by domain (branch loop; Chief of Staff, pages and security; documentation, dead code, packaging, tests)
- **Round:** 1
- **Evidence:** loop tests 15 passed, conversation and avatar tests 25 passed (full suite 248 passed at f0c7120); probes under `/media/oz/work/tmp/loopreview/` and `/media/oz/work/tmp/chief-review/`; git refs inspected on the controller and Cleo clones

## Verdict

**Not ready to take over Tessallite.** Ten blocking findings: six in the loop (two cause wrong
behaviour, four stall it), two in the Chief of Staff front door, two in the documentation (the owner
would act wrongly). The core bookkeeping is sound: atomic claims with tokens, one active run per
branch, the owner's switch at claim time, integration branch first, strict verdict reading,
exact-SHA merge with no force, the guard on CRITICAL/HIGH, XSS-safe rendering, safe uploads, safe
WSL wrapper, injection-safe configuration writes.

```
BLOCKING: 10   REGISTER: 27   ENHANCEMENT: 8   ARCHITECTURE-DECISION: 1   UNVERIFIED: 3
```

## Blocking findings

| ID | Sev | Finding | Root cause (evidence) | Fix | Cx |
|---|---|---|---|---|---|
| LOOP-1 | CRITICAL | Reviews measure branches from `main`; integration-work is 400 commits / +179k lines ahead, so a 9-commit group branch is reviewed as +182k lines, fixers are sent to fix code not on their branch, and the strict integration review can never be trusted | `loop_adapters.py:146` → `loop_git.review_base` uses merge-base with `origin/main` (`loop_git.py:50-55`) | branch base = later of merge-base with main and with the routine's integration branch; integration review base = last trusted SHA (or the merge's start SHA) | S |
| LOOP-2 | HIGH | A clean report with a summary table counts as CRITICAL/HIGH findings → forced `needs_fix` → fixer has nothing to push → `$blocked` | `severity_counts` matches `\| HIGH` anywhere (`loop_adapters.py:46-54`); `decide` takes the max of three counts (`:263`) | count only `- [SEV] F<n>:` finding lines, or trust the verified `REVIEW_SEVERITIES` line | XS |
| LOOP-3 | HIGH | A blocked or paused integration run cannot recover; transient errors (fetch, push rejection, timeout) end runs as `$blocked`; re-enrolling integration-work starts at the branch step and deadlocks | nothing leaves PAUSED; `_merge_allowed` refuses while PAUSED/untrusted (`loop_driver.py:157-166`); `ConfigError` → fail (`:238, :257`); `loop_enrol` ignores `integration_start_event` | re-enrol the integration branch at `integration_start_event`; resume/cancel for paused runs; release transient errors with the cooldown instead of failing | S |
| LOOP-4 | HIGH | Any push to any protected branch (main, merged-work) during a job blocks that review or fix, even read-only reviews; an `ls-remote` failure makes every ref look pushed | `worker.py:589-603` compares all protected refs before/after; `_remote_refs` returns `{}` on failure (`:133-145`) | attribute pushes to the job (its own target ref for writers; read-only jobs ignore remote movement); treat `{}` as unknown | S |
| LOOP-5 | HIGH | Fixer clones are never fetched (new branches fail "invalid reference"); failed jobs leave worktrees, so the next fix of that branch fails "already checked out" | live `fetch_before_run = false`; `worker.py:370` `worktree add <dir> <branch>`; cleanup only on DONE (`:634`) | fetch before every loop job; build worktrees from `origin/<branch>` (`-B`); prune or reuse leftovers | S |
| LOOP-6 | HIGH | A force-push, a history rewrite or someone else's push is accepted as the fix | `collect_fix` only checks `pushed != reviewed` (`loop_adapters.py:220`); claude code mode allows `Bash(git *)` | require `merge-base --is-ancestor <reviewed> <pushed>` and pushed SHA = the worker's end SHA / pushed refs | XS |
| CHIEF-1 | HIGH | The model can enrol any branch (even `main`) into the loop with no owner button; injected text in history, events or facts can steer it | `chief_front.py:244-245` runs `enrol_branch` directly; `enqueue` does not refuse protected branches (`scenario_runs.py:138`) | run at once only when the branch name is literally in the owner's latest message, else a decision card; refuse protected branches | XS |
| CHIEF-2 | HIGH | Planner model calls (up to 900 s), git fetch and push run while holding the coordinator's single lock: the page, narrator and scheduler freeze | `respond` holds `_lock` across `_apply` (`chief_front.py:273-279`); `decide` copies branches under it (`:310-322`) | collect actions under the lock, run model and git calls outside it, re-take it only to append results | S |
| DOC-1 | HIGH | README quick start leaves the API open on the LAN: putting the token in `.env` does nothing unless `[web].token_env` names it; the unit binds 0.0.0.0 | `README.md:29-30`; `config.py:557-572`; `config.example.toml:370` commented out | document `token_env`; uncomment it in the example; refuse a non-loopback bind without a token (with SEC-1) | XS |
| DOC-2 | HIGH | The guide says `background_tick = false` when `tessallite-bot watch` schedules; `watch` only ticks the coordinator, so every routine silently stops | `docs/guides/usage.md:341`; `cli.py:244-254`; loop and narrator run only in `web/app.py:41-60` | make `watch` run the loop driver and narrator too (preferred), or document that routines need the web process | S |

## Registered findings

| ID | Sev | Finding | Fix | Cx |
|---|---|---|---|---|
| LOOP-7 | MED | Trust gate ignores the integration tip: first merge lands on 400 unreviewed commits; direct pushes after trust are merged on top; missing trust row defaults to trusted; integration-work is not write-granted per routine | trust only when the trust row SHA equals the remote tip, else untrusted + queue review | S |
| LOOP-8 | MED | A branch moving during review ends `$blocked` at merge instead of being re-reviewed; `submitted_sha` unused | on drift return the run to the review step | XS |
| LOOP-9 | MED | Post-merge bookkeeping not atomic (DONE committed before trust/enqueue) | write trust + enqueue in the same transaction as `complete` | S |
| LOOP-10 | MED | Claude code-mode tools cannot run `run-like-ci.sh`; no fixer cap per project (spec: 2) | widen allowed tools in config; `fixer_bot` capacity per project | XS |
| LOOP-11 | LOW | Restart window can create an orphan plan / duplicate job; HTTP `/claim` bypasses the trust gate and claims never expire; HTTP complete skips the guard | attach in the create transaction; remove or gate the HTTP claim/complete API (with DEAD-4) | S |
| LOOP-12 | LOW | Merge worktrees leak after a crash | prune on start | XS |
| SEC-1 | MED | With no token, auth is off and CORS echoes any origin with credentials; the server only warns | require a token unless loopback; same-origin CORS by default | S |
| SEC-2 | MED | `?token=` accepted on every `/api` path and written to the access log (2 lines in the live journal); plain HTTP on the LAN; non-constant-time compare | query token only for the SSE stream (or a short ticket); filter logs; `hmac.compare_digest` | S |
| SEC-3 | LOW | `ssh`/`ssh_user` not validated; a leading `-` becomes an ssh option | validate; `--` before the target | XS |
| CHIEF-3 | MED | Model and effort values unvalidated before config and argv (flag-like values and `{placeholders}` pass) | allow `^[A-Za-z0-9][A-Za-z0-9._:/@-]{0,80}$` in the Chief path and the loader | XS |
| CHIEF-4 | MED | "Thinking…" flag can stick forever; parallel messages clear each other's flag; exceptions leave no reply | clear on start; stale after the agent timeout; one message at a time; apology entry on error | XS |
| CHIEF-5 | MED | The fallback drops cards: dead-end "Confirm…" text; `amend`/`tick`/plan creation can run without a button there | make the fallback read-only (status only) — see DEAD-2 | S |
| CHIEF-6 | LOW | `switch_routine` treats the string "false" as on | accept only a real boolean | XS |
| CHIEF-7 | LOW | Settings saves are read-modify-write without the lock; `decide` leaves `app.state.config` stale | save under the lock; refresh app state | S |
| CHIEF-8 | LOW | Decisions are not scoped to the selected project | scope when more users exist | XS |
| UI-1 | MED | Team roster and routine switches rebuilt every 5 s: keyboard focus lost, screen reader re-reads (`aria-live`) | re-render only on change; drop `aria-live` on the roster | S |
| UI-2 | LOW | Decision buttons stay disabled after a failed POST; routine switch failure silent; decisions answered elsewhere not re-rendered | re-enable with an error; show switch errors; refresh answered decisions | XS |
| DOC-3 | HIGH | User guide §2 and usage describe the old typed-command chat | rewrite around the conversation, decision cards, previews, plan-card buttons | M |
| DOC-4 | MED | Stale guide statements: Token location, PNG-only wording, Team Lead, network, archived links, `confirm_before_dispatch`, help-me-write-a-plan | correct each | S |
| DOC-5 | MED | Seed guide never says the routine needs the owner's switch | add the step | XS |
| DOC-6 | LOW | Architecture doc slips: copied files (branches.py), `PUT /api/routines/{name}`, narration on GET, missing modules in components, `.env` with `--config`, unused `briefing` kind | correct | XS |
| DOC-7 | LOW | Example config lacks `[operators]`, `[chief]`, `[tools]`, `[scenarios]` | add commented examples | S |
| DEAD-1 | HIGH | `gpt_bridge.py` and the `[gpt]` review-bridge settings (settings page, wizard) do nothing; reviews use tool agents | remove module, section, page and wizard field | S |
| DEAD-2 | HIGH | The fallback reuses card handlers but drops cards (same root as CHIEF-5); part of the legacy chat acts without a button | remove the legacy action intents from the fallback; keep a read-only status answer | M |
| DEAD-5 | LOW | Unused imports/names (pyflakes, vulture list) | remove | XS |
| DEAD-6 | LOW | "Team Lead" still in settings, wizard, chat cards | rename to Chief of Staff | XS |
| PKG-1 | MED | The wheel misses `data/seeds/*.toml`; the seeder lives outside the package | include it; move the seeder into the package (`tessallite-bot seed`) | S |
| PKG-2 | LOW | Tests ship in the wheel and fail outside a checkout | exclude `tessallite_bot.tests*` | XS |
| TEST-1 | MED | `test_feature_map` checks the unreachable legacy chat and an archived spec | retire or rewrite against the Chief's actions and pages | M |
| HYG-1 | MED | `work/` plans stale (paths, statuses) | refresh; archive finished plans | S |

## Enhancements

DEAD-3 legacy chat cards and `POST /api/chat` unreachable from pages (remove with DEAD-2) ·
DEAD-4 legacy endpoints (`/api/coordinator/tick`, `/api/scenarios/claim|complete`, …) — decide the API surface ·
PKG-3 CI on 3.11 too, a lint step, declare POSIX-only ·
TEST-2 ~54 source-text assertions in `test_web.py` · TEST-3 missing behaviour tests (WSL stdin/exit passthrough, Bot model in the real payload, switch-off mid-run, fallback starts no work) ·
UI-3 polling cost (hidden tab, narrate under lock, loop_board N+1, TOML re-read) · UI-4 smooth scroll under reduced motion ·
SEC-4 setup wizard machine test ignores `remote_shell` · HYG-2 brand images (size, `Elkabeer.png` case, personal pictures in git).

## Architecture decision

- **ARCH-1 (DEAD-4 / LOOP-11):** which HTTP API remains public. The scenario claim/complete and coordinator tick endpoints let any token holder bypass the loop's gates. Recommendation: remove them (the loop driver is the only claimant), keep plans, settings, conversation, routines and avatars.

## Unverified

- **LOOP-13:** reviews read the GitHub mirror while SHAs come from git.tessallite.io; mirror lag would invalidate reviews and `REVIEW_SHA` is echoed from the prompt. Verify: measure mirror delay; have the reviewer echo the commit subject or tree hash and check it.
- **LOOP-14:** controller fetch and merge worktrees run on linuxOX's fixer clone without the worker's lock. Verify: run both concurrently; look for ref-lock failures. (Likely fix: give the controller its own clone.)
- **CHIEF-3 (part):** whether a harness accepts a flag-like model value as a flag.

## Remediation plan RP-2026-10-26

Objective: make the Tessallite routine safe and convergent, and the documentation truthful, before the switch-over from OpenClaw.

| Lane | Items | Why together | Files | Tier | Cx |
|---|---|---|---|---|---|
| L1 Review base and verdict | LOOP-1, LOOP-2, LOOP-13 (verify) | what a review measures and how it is read | `loop_git.py`, `loop_adapters.py`, `data/loop_prompts.toml`, `tests/test_loop.py` | T2 | S |
| L2 Fixer workspace and acceptance | LOOP-5, LOOP-6, LOOP-4, LOOP-10, LOOP-14 | the worker, clones, worktrees and what counts as a fix | `worker.py`, `loop_adapters.py` (collect_fix), live config, `tests/test_orchestrator.py`, `tests/test_loop.py` | T3 | M |
| L3 Integration trust and recovery | LOOP-3, LOOP-7, LOOP-8, LOOP-9, LOOP-11, LOOP-12 | the routine's state machine and trust | `scenario_runs.py`, `loop_driver.py`, `loop_enrol.py`, `loop_git.py`, `tests/test_loop.py` | T3 | M |
| L4 Front door safety | CHIEF-1, CHIEF-2, CHIEF-3, CHIEF-4, CHIEF-5/DEAD-2, CHIEF-6, CHIEF-7 | the Chief of Staff path and the lock | `web/chief_front.py`, `config_sections.py`, `web/routes_settings.py`, `tests/test_conversation.py` | T2 | M |
| L5 Web security | SEC-1, SEC-2, SEC-3, ARCH-1/DEAD-4 | authentication, CORS, tokens, exposed API | `web/app.py`, `web/server.py`, `config.py`, `coordinator.py` (`--`), `web/static/common.js`, routes | T2 | S |
| L6 Scheduler in watch | DOC-2 | routines must run whichever process schedules | `cli.py`, `web/app.py` (shared tick) | T1 | S |
| L7 Legacy removal | DEAD-1, DEAD-3, DEAD-5, DEAD-6, TEST-1 | code no page reaches | `gpt_bridge.py`, `[gpt]` config/settings/wizard, `web/chat.py`, `chat_phrases.toml`, `chat.js` cards, `feature_map.toml`, tests | T1 | M |
| L8 UI polish | UI-1, UI-2, UI-3, UI-4 | side panel and conversation behaviour | `workspace.js`, `chat.js`, `narrator.py` | T1 | S |
| L9 Documentation and packaging | DOC-1, DOC-3–DOC-7, PKG-1–PKG-3, HYG-1, HYG-2, TEST-2/3 (new tests listed in each lane) | the owner's instructions must match the product | `README.md`, `docs/guides/*`, `docs/architecture/*`, `config.example.toml`, `pyproject.toml`, `work/*` | T0 | M |

Dependencies: L7 before L4's fallback change (CHIEF-5 is removed with the legacy chat); L5 before L9 (DOC-1 documents the new token rule); L1–L3 before the cutover (B3). L1, L5, L6, L8 touch disjoint files and may run in parallel; L2 and L3 both touch `loop_adapters.py`/`tests/test_loop.py` and run in sequence.

Order: L1 → L2 → L3 (critical path, M) · in parallel L5, L6, L8 · then L7 → L4 · L9 last.

Tests to promote: each blocking finding closes with a test that fails before the fix (named by finding id): base from the later fork point; table rows not counted; integration re-enrol starts at its review step and paused runs resume; read-only job ignores remote movement; fixer worktree from origin after fetch and leftover pruned; force-push rejected; model-proposed enrol of a branch not named by the owner becomes a decision card and `main` is refused; lock free while the planner runs; README token step; `watch` advances a routine.
