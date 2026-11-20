# Setup pages revamp: plan

Status: DONE (20 Nov 2026): deployed on VM 1 (7e7d19a) and checked live

## Authority

- Owner, 20 Nov 2026: "the setup and limit management are redundant and scattered across many
  screens, the layout of setup pages need a complete revamp to be easy to understand, better
  isolation of loop setup, solution setup and browser setup".
- Owner, 20 Nov 2026, to every question in `docs/decisions/questions/questions_setup-pages.md`:
  "accept all proposed". The decisions table there is the specification of this plan.

Parent objective: deliver the whole revamp (all lanes below), deploy to VM 1, verify there.

## Design

- **One Setup page** (`/settings`, title "Setup") with five areas in its left-hand navigation:
  Solution, Loop, Review browser, Team and machines, System. Each page in
  `data/settings_pages.toml` names its `area`; the navigation groups pages by area. Old page ids
  stay as hash routes so existing links still open the right page.
- **Each field is defined once.** A table may appear in several sections (for example
  `repositories` under Solution and its review fields under Review browser). The server takes the
  union of a table's fields across all sections when it validates a save, so a section shows only
  its own fields and still saves through the same routes.
- **Limits and pacing** (Loop) is a new section kind `limits`: rows that each name a table, an
  optional entry (`*` = one row per entry, for example every machine) and a key. It edits values in
  their current keys through the existing settings routes. Limit fields are removed from the other
  forms. Values that are fixed in code are rows with `fixed = "..."` text and no input.
- **One save for the limits table**: `GET/PUT /api/settings/limits`. The rows are the allow-list
  of keys it may write; the changes are applied to the file text together and saved once (one
  validation by the loader, one backup). A routine's "Bots fixing at once" goes the same way: the
  routine save's own checks cover only the shape of its steps, and the loader validates
  `max_fixers`.
- **Watch thresholds** move to a `[watch]` configuration section read by `watch.settings()`, with
  `data/watch.toml` as defaults.
- **Review browser** shows the harnesses the review tools use, the loop's default reviewer and the
  page's listed fallback (`also_agents`), each tool's harness (`tools.*.agent`), each project's
  review route (`review_by`, `review_repository`), and the sign-in steps from a content file. Team ›
  Coding harnesses leaves those harnesses out.
- **Routines** (Loop) embed the Automation page in embedded mode, like the Wizard today. "Available to
  switch on" is relabelled "Allowed to run at all", with its meaning explained.
- **Pause and resume** (Loop) uses the existing `/api/service` API.
- **Wizard** (guided setup): its steps are listed in the schema (page `setup`, `steps`) and render
  the same section forms; the values stay in the browser and the last step sends them together to
  `/api/setup/save`. The schema loader and the field coercion moved from `web/routes_settings.py`
  to `settings_schema.py`, used by both the Setup page saves and `setup.py`, so a field is coerced
  the same way wherever it is saved. A first run needs projects, machines and Bots together before
  the file validates, which is why it sends them together.
- `[git]` and `git.allow_dirty_worktree` leave the screens (still read from the file).

## Roster

| Lane | Status | Acceptance | Dependency | Verification |
|---|---|---|---|---|
| S1 Areas and field ownership | DONE | Pages carry an area; grouped navigation; title Setup; table fields are the union across sections; `[git]` hidden; Task modes under System; worker protected branches under Solution with the projects | none | settings route tests; screenshot |
| S2 Limits and pacing | DONE | One table with every concurrency limit, timeout, interval and watch threshold, editable in place; fixed limits read-only; limit fields removed elsewhere; `[watch]` section with defaults | S1 | tests for the limits save, `[watch]` loading and the watch overlay; screenshot |
| S3 Review browser | DONE | Review harness forms, tools' harness choice, per-project review route, sign-in steps; Coding harnesses leaves review harnesses out | S1 | settings route test for the filter; screenshot |
| S4 Loop area | DONE | Routines (embedded Automation), saved plans, schedules, notifications, Pause/Resume/Restart buttons, "Allowed to run at all"; tracks list under Solution | S1 | service button test through the API; screenshot |
| S5 Team and machines | DONE | Bots in Setup with the workspace's form; Chief of Staff page with `[chief]` and `[planner]` (limits shown read-only); Machines; Coding harnesses; Roles | S1, S2 | screenshot |
| S6 Wizard over the same forms | DONE | Wizard steps use the schema forms; no wizard-only fields; first run still saves in one step; defaults kept | S1, S5 | setup tests updated to the new payload; screenshot of a first run |
| S7 Links, documents, deployment | DONE | Gear, Automation link, project picker and Automation page links open the right area; user guide, README, spec updated; deployed on VM 1 and checked live | S1-S6 | scoped suites; live check on VM 1 |

## Test record

| When | Command | Scope | Outcome | Time |
|---|---|---|---|---|
| 20 Nov, S1-S2 server | `python3 -m pytest -q tessallite_bot/tests/test_settings_api.py ... test_harness_*` (settings, setup, web, config, watch, tools, chief, harness files) | settings schema, limits route, `[watch]` | 104 passed | ~10 s |
| 20 Nov, new tests | `python3 -m pytest -q tessallite_bot/tests/test_setup_pages.py` | areas, field ownership, edit-only sections, review harness sets, limits save and refusal, `[watch]` | 8 passed | 3.4 s |
| 20 Nov, watch overlay | `python3 -m pytest -q tessallite_bot/tests/test_watch.py` | `[watch]` overrides the defaults | 18 passed | 3.3 s |
| 20 Nov, schema move | `python3 -m pytest -q test_settings_api.py test_setup_pages.py` | after moving coercion to `settings_schema.py` (behaviour must not change) | 20 passed | 3.8 s |
| 20 Nov, S6 | `python3 -m pytest -q tessallite_bot/tests/test_setup.py` | guided setup over schema steps; first run in one save; refused keys; connection test from form text | 9 passed | 3.4 s |
| 20 Nov, lane close | `python3 -m pytest -q` over the 15 test files that use the changed modules (grep for routes_settings, settings_pages, /api/settings, /api/setup, settings_schema, setup., watch, config_sections, /automation, feature_map) | changed paths and their consumers | first run: 1 failed, 238 passed (`test_feature_map`: assumed every section has a table, and the feature map still pointed at the removed `[dispatch]` and `[git]` sections); after fixing the test's table read (intent kept) and the feature map entry: 239 passed | 12 s |
| 20 Nov, browser | throwaway local server on the test configuration; every Setup page opened in Chrome | rendering, script errors, guided setup round trip | 19 pages render, no script errors; the sign-in text broke mid-sentence (the renderer keeps line breaks), fixed in the content file; the guided setup's last step validates the unchanged configuration | - |

| 20 Nov, VM 1 live | `/api/settings`, `/api/settings/limits`, `/api/setup/state`, `/api/service`, `/settings`, `/static/setup-pages.js`, `/automation?embedded=1` inside Elkabeer, after the restart onto 7e7d19a | deployed Setup page | six areas, 19 pages; review harnesses codex_review and gpt apart from coding harnesses claude, codex, pi; 33 limit rows; five guided steps; pages 200. Before the restart the owner saw only Machines: the old server answered the new page during the drain (deploy gap, `docs/known_issues.md`); handled by a pause drain, the running commit checked out again, and the new code pulled once no job ran | - |

## Scope check

Nothing deferred. Items at risk: S6 (the Wizard's first-run save must stay one step).
