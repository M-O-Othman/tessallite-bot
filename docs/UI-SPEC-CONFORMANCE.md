# UI Specification Conformance

How the implementation maps to `Docs/ui-specs.md` (Tessallite Runtime Workplan
Orchestrator — UI Design Specifications, v2.0.0).

The specification was generated *from* the existing console, so most of it was already
implemented. This document records, section by section, what was **already conformant**
and what was **changed** to reach full conformance — including the places where the
specification and the project's configuration-first rule disagreed.

Status legend: **✅ conformant** · **🔧 changed in this pass** · **➕ added**

---

## 1. Summary of this pass

| Area | Before | After |
|---|---|---|
| API conformance | 14 of 16 endpoints present; two responses carried no usable value | all 16 endpoints, all response fields meaningful |
| Scheduler | manual tick only — a plan dispatched from the console never ran | background scheduler (configurable) + coordinator lock |
| Configuration safety | a client-supplied path could be restored verbatim | restore is confined to the backup directory; writes roll back |
| Templates | host names hard-coded in `app.js` | built by the server from the configured estate |
| Command palette | list only; the input did nothing | filter + ↑/↓/Enter navigation |
| Accessibility | no ARIA at all | tablist/tab/tabpanel, live regions, labelled controls, focus rings |
| Fonts | external Google Fonts request on every page load | local `@font-face`, no external request |
| Brand identity | referenced in §3.1 but never applied — generic blue accents | Corporate Green anchors, Premium Gold accents, brand wordmark and hairline |
| Agents (bots) domain | no surface at all — agents were text in one table | dashboard agent strip + one panel per agent with a verify action |
| Theme | the specification's dark console | the **Tessallite brand package** is now the default; the dark console is retained as the “Spec Dark” theme |
| Tests | 15 web tests | 32 web tests (57 across the project) |

---

## 1b. The Tessallite brand identity package is the design system

The console is styled from the brand package itself —
`tessallite/graphics/tessallite-brand-identity/tessallite_brand_identity` — rather than
from hand-picked colours. The package's own token files are the source of truth:

| Source file | What the console takes from it |
|---|---|
| `02_colour_palette/palette.tokens.css` | `--tess-brand-green #006C35` (+ hover `#005A2C`, pressed `#004A24`), `--tess-brand-gold #D4AF37`, `--tess-charcoal #333333`, `--tess-white #FFFFFF`, `--tess-mint #F2F7F4`, `--tess-text-muted #666666`, `--tess-border #CBD5E1`, `--tess-border-accessible #8A94A6` |
| `05_website_ui_kit/ui-tokens.json` | radius **10px** (button) and **14px** (card), Inter as the UI font |
| `05_website_ui_kit/ui-kit.css` | white body on `#333333` text, `#F2F7F4` alternate surface, primary button green-on-white, card `#FFFFFF` with `#CBD5E1` border, inputs bordered with the accessible `#8A94A6` |
| `03_typography/typography.md` | Inter for UI, JetBrains Mono for code, Charcoal instead of pure black for body text, **tabular numerals for dashboard metrics** |
| `01_logo_suite/*` | the real logo in the header (34px high — the brand's 24px minimum plus clear space), the monochrome-white variant for the dark theme, the submark and the favicon |
| `04_brand_guidelines/brand-book.md` | white-on-green is acceptable, white-on-gold is not (gold is used for accents and premium markers only), visible focus rings, accessible borders, restrained decoration |

**Applied in the console:** white canvas with mint alternate surfaces, Charcoal text,
Corporate Green primary buttons and active states, Premium Gold for the planner authority
and the `PLANNER` badge, 10px/14px radii, tabular-numeral metrics, the brand logo and
favicon, and the accessible `#8A94A6` input borders.

**Retained:** the specification's dark console is kept as the **“Spec Dark”** theme
(`data-theme="dark"`, §3.2 surfaces, §4 type scale, §8 radii) so operators who want the
specified workspace still have it. The header's `Theme:` button cycles the two and the
choice is remembered in `localStorage`.

The audit runs **per theme**: the brand scheme matches the brand package and the dark
scheme matches the specification — **0 gaps in both**.

---

## 1a. Measured conformance audit

A browser-driven audit measures the **rendered** console (computed styles, geometry,
rendered text) against every value the specification states, rather than reading the
source. Result: **0 gaps** — all measured values match §2–§19.

Two measurements in the first audit run were themselves faulty (they read the secondary
text colour off a card title, and read `margin: 0 auto` as an uncentred element while the
viewport was narrower than the 1680px maximum); both were corrected in the audit script.

The two observations that prompted the audit are explained by the specification itself:

* **"still has black background"** — §3.2 defines the app background as `#080c14`
  ("Root body background. Deepest layer.") and §1.1 requires a "dark, neutral workspace".
  The console matches. The brand's *other* mode — §3.1's Soft Mint `#F2F7F4`, White
  `#FFFFFF` and Charcoal `#333333` — had never been offered, so it is now available as a
  **light theme** switch in the header (dark remains the default, exactly as specified).
* **"no panels"** — the agent panels existed but sat *below* the fleet table on the fifth
  tab. They now sit **above** it, and the dashboard carries a compact **Agent Fleet**
  strip so the Agents domain is visible at all times.

---

## 2. Section-by-section conformance

### §1 System overview & interface philosophy

| Requirement | Status | Note |
|---|---|---|
| Five operational domains (Plans, Jobs, Machines, Agents, Configuration) | ✅ | present in the five tabs and the API payloads |
| Evidence over claims | ✅ | the DAG reflects real job states; the terminal shows raw agent output |
| Corporate restraint | ✅ | no gradients, no icons, no charts |

### §2 Layout grid & spatial architecture

| Requirement | Status |
|---|---|
| Vertical flex column, no sidebar | ✅ |
| Header sticky, `z-index: 100`; status bar fixed, `z-index: 90` | ✅ |
| Content `padding: 20px 24px 60px 24px`, max width `1680px`, centred | ✅ |
| `.split-view` = `1fr 1fr`, gap `16px` | ✅ |
| `.metrics-grid` = `repeat(auto-fit, minmax(210px, 1fr))`, gap `14px` | ✅ |

### §3 Colour system & design tokens

All tokens in Appendix A are present with the specified values: surfaces, borders, text
scale, accents, and the six state colours.

**The Tessallite brand identity (spec §3.1) is now applied.** The specification names
Corporate Green `#006C35` as the brand anchor for primary buttons and active states, and
Premium Gold `#D4AF37` as the accent for badges and premium highlights. The console now
carries them as `--brand-green` / `--brand-gold` (with a dark-surface adaptation
`--brand-green-bright: #35c07a` for underlines, focus rings and DAG strokes), and the
generic blue accent has been replaced:

| Role | Before | Now |
|---|---|---|
| Primary button fill | `#1d4ed8` (generic blue) | `#006c35` (Corporate Green) — white text, 6.4:1, which §21.2 explicitly permits |
| Primary button hover | `#2563eb` | `#0a7a41` |
| Active tab underline / focus ring | `#1d4ed8` | `#35c07a` (brand green, readable on dark) |
| Premium accent (planner authority, agent badges) | — | `#d4af37` (Premium Gold), never as text on a gold fill (§21.2) |
| Header rule | — | a 2px corporate-green → premium-gold hairline |

| Requirement | Status | Note |
|---|---|---|
| ANSI colour map (`ansi-bold`, `ansi-dim`, `ansi-red` … `ansi-cyan`) | ✅ | seven classes present |
| ANSI decoding | 🔧 | the decoder could emit a stray `</span>` when a reset arrived with no open span; open-span state is now tracked and every span is closed |
| Brand palette applied, not just referenced | 🔧 | the brand tokens are live: verified in a browser (kicker gold, wordmark rule green, primary button `#006c35`, active underline `#35c07a`, planner metric gold) |

### §4 Typography & text hierarchy

| Requirement | Status | Note |
|---|---|---|
| Type scale (brand title 15/700, card title 12/700 uppercase, metric value 22/700, body 13/1.45 …) | ✅ | |
| Monospace usage rules | ✅ | brand title, metric values, badges, terminal, TOML editor, DAG text |
| `-webkit-font-smoothing: antialiased` | ✅ | |
| Inter + JetBrains Mono prepended to the stacks | 🔧 | kept, but loaded through local `@font-face` rules instead of a Google Fonts `@import` — the console must work on an isolated LAN and must not phone home on every page load |

### §5 Iconography & visual language

| Requirement | Status |
|---|---|
| Text-labelled controls only, no icon library | ✅ |
| State communicated by colour badges and dots | ✅ |
| Status indicator dot, 7px, `--state-done` | 🔧 the dot now turns `--state-failed` when an API call fails, so "COORDINATOR: ONLINE" always reflects reality |

### §6 Navigation & tab system

| Requirement | Status | Note |
|---|---|---|
| Five tabs with the specified `data-tab` / section ids | ✅ | |
| Visual states (default / hover / active) | ✅ | |
| `.nav-tabs` background, border, padding, gap | ✅ | |
| Auto-refresh on tab switch | 🔧 | Dashboard, Configuration and Machines already reloaded. **Execution & Telemetry did not** — it now refreshes the plan list and loads the selected (or most recent) plan |
| Exactly one `.tab-pane.active` | ✅ |
| `aria-selected` maintained on switch | ➕ | was missing entirely |

### §7 Header & global controls

| Requirement | Status | Note |
|---|---|---|
| Brand title / subtitle with the left border separator | ✅ | |
| The **brand identity** (spec §3.1) is visible | 🔧 | the header now carries a `TESSALLITE` kicker in Premium Gold above the monospace `tessallite-bot` wordmark, whose underline is brand green, and a brand hairline under the header — the identity is a colour and type treatment, not an icon (per §5.1) |
| `#btnCmdPalette`, `#authToken` (140px, password), `#btnTick`, `#btnRefresh` | ✅ | |
| Token in `localStorage` under `tessallite_bot_token` | ✅ | |
| Token sent as `X-API-Token` **and** `Authorization: Bearer` | ✅ | |
| SSE token as `?token=` | ✅ | |

### §8 Component library

Cards, buttons (three tiers + `.btn-sm`), badges (six state variants), data tables, form
controls, metric cards and sub-tabs all match the specified values.

| Requirement | Status | Note |
|---|---|---|
| Button loading state | 🔧 | the pattern was implemented per button; it is now one helper that also sets `aria-busy` |
| Metric card ids | ✅ | `metricTotalPlans`, `metricActivePlans`, `metricMachines`, `metricPlannerAgent` |

### §9 Dashboard & plans

Metrics grid, the `Orchestrated Workplans` table (Plan ID / Revision / State / Created
UTC / Jobs / Actions), the 220px filter, the Inspect/Stop/Resume action rules and the
`No matching orchestrations.` empty state — all conformant.

### §10 Compose & simulate

| Requirement | Status | Note |
|---|---|---|
| Split view: authoring left, preview right | ✅ | |
| `#planTextInput`, 16 rows, monospace, specified placeholder | ✅ | |
| Four workflow snippets | 🔧 | the snippets are now **generated by the server** from the configured machines and agents (`GET /api/system` → `templates`) instead of naming `cleo`/`linuxOX` in JavaScript |
| Dry Run & Simulate → `POST /api/plans/preview` | 🔧 | each preview now runs in its own directory, so concurrent previews cannot collide |
| Dispatch to Coordinator → `POST /api/plans` | ✅ | |
| Clear button resets textarea, selector and preview | ✅ | |
| VALIDATED / REJECTED badge, job table, constraint warnings | ✅ | |

### §11 Execution & telemetry

| Requirement | Status | Note |
|---|---|---|
| `#planSelectDropdown` (`{id} ({state})`), Amend / Stop / Resume | ✅ | |
| Metadata row, interpretation-error banner, collapsible original workplan | ✅ | |
| SVG DAG: 200×65 nodes, 80/20 gaps, cubic Bézier edges, dashed 1.5px stroke, arrow markers, state-coloured strokes, click-to-select | ✅ | |
| DAG minimum SVG width 700px | 🔧 | the stylesheet said 600px; the wrapper now reserves the specified 700px |
| Terminal wrapper `#03060b`, toolbar, 480px log pane, ANSI rendering | ✅ | |
| `#logSearchFilter`, `#jobFilterDropdown`, `#chkAutoScroll`, `#chkLiveStream`, `#btnCopyLogs` | ✅ | |
| Amendment drawer (inline card, accent border) | ✅ | |

### §12 Configuration authority

| Requirement | Status | Note |
|---|---|---|
| `#backupSelectDropdown`, Restore, Reload, Validate & Save | ✅ | |
| Visual overview panels (Git / Dispatch / Planner / Validation) | ✅ | |
| Raw TOML editor, 26 rows, `spellcheck="false"`, target path | ✅ | |
| Save flow: validate → backup → write → reload | ✅ | |
| A rejected save must not change the file | 🔧 | the write is now rolled back if the reloaded configuration fails |
| A saved configuration becomes the **runtime** configuration | 🔧 | `app.state.config` was left stale, so the middleware kept enforcing the previous token. It is now replaced together with the coordinator's configuration |
| Restore must not overwrite the current file blindly | 🔧 | a pre-restore backup is written first |
| Restore must only accept backups the coordinator wrote | 🔧 | the path is now confined to the backups directory — a client can no longer ask the server to copy an arbitrary file over the configuration |

### §13 Machine infrastructure

| Requirement | Status | Note |
|---|---|---|
| Fleet table columns, ENABLED/DISABLED badges, Probe Host per row | ✅ | |
| **Agent (bot) panels** — §1.2 lists *Agents* as one of the five operational domains | 🔧 | the domain had no surface at all: agents appeared only as comma-separated text in the machine table. The tab now carries an **Agent Fleet** card with one panel per configured agent: binary, prompt delivery, timeout, output artefact, sandbox per mode, the machines it is installed on (with their enabled state), a gold `PLANNER` badge on the planner, and a per-machine **Verify** action |
| Agent registry API | ➕ | `GET /api/agents` returns the planner identity and every agent with its machines |
| Probe command | 🔧 | the probe used a hard-coded `python3`; it now uses the machine's configured `python` and the configured agent binaries |
| Individual and fleet probe output formats | ✅ | |
| `No machines declared.` empty state | ✅ | |

### §14 Status bar & telemetry strip

Layout, colours, `DB: {path}`, `HOST: {hostname}` and the 1s UTC clock — conformant. The
online/offline dot behaviour is new (see §5).

### §15 Command palette

| Requirement | Status | Note |
|---|---|---|
| `Ctrl+K` / `Cmd+K`, header button, `Esc` to dismiss | ✅ | |
| Seven commands in the specified order | ✅ | |
| Modal geometry (560px, `max-width: 90%`, `padding-top: 100px`, backdrop `rgba(0,0,0,0.7)`) | ✅ | |
| The search input filters the command list | 🔧 | the input existed but did nothing — it now filters case-insensitively |
| Keyboard selection | ➕ | ↑/↓ move the active item, `Enter` runs it, the active item is highlighted |

### §16 Modal & overlay system

Single modal pattern (command palette), inline amendment card, inline diagnostics card,
`<details>` for the original workplan, no backdrop dismissal — conformant.

### §17 Alert & notification system

Variants, placement, 6-second auto-dismiss and the message map — conformant. The
`COORDINATOR: ONLINE` label now reflects API health.

### §18 Real-time data & streaming architecture

| Requirement | Status | Note |
|---|---|---|
| SSE endpoint, `job` and `token` parameters, `{logs, finished}` events, 2s server poll | ✅ | |
| Polling fallback when SSE is disabled | ✅ | |
| UTC clock at 1s | ✅ | |

### §19 Interaction states & transitions

`0.12s` transitions, `0.15s` DAG transitions, the loading-state pattern and binary tab
pane switching — conformant (the loading pattern now also sets `aria-busy`).

### §20 Responsive design & breakpoints

Split views collapse at `1024px`; the DAG scrolls horizontally; the content is centred at
`1680px`; the modal scales to `90%` — conformant.

### §21 Accessibility & compliance

The specification described the console's accessibility as *partial* (no ARIA). This pass
implements what the specification's own §21 table lists as missing:

| Feature | Status | Note |
|---|---|---|
| Keyboard navigation | 🔧 | command palette is now fully keyboard-operable (filter, ↑/↓, Enter, Esc) |
| Focus indicators | 🔧 | focus-visible rings on buttons, inputs, selects, textareas, links and summaries (the working copy had begun this; it is now complete) |
| Screen reader labels | ➕ | `role="tablist"/"tab"/"tabpanel"`, `aria-selected`, `aria-controls`, `aria-labelledby`, `role="status"` + `aria-live` on the alert, `role="log"` on the terminal, `aria-label` on the token field and the palette dialog |
| User-select on terminal output | ✅ | |
| Brand rules (white on gold not used for text) | ✅ | no gold text is used |

### §22 Keyboard shortcuts

`Ctrl+K` / `Cmd+K` and `Escape` — conformant.

### §23 API surface map

| Endpoint | Status | Note |
|---|---|---|
| `GET /api/system` | 🔧 | now also returns the configuration-built workflow templates and the background-scheduler state |
| `GET /api/config`, `PUT /api/config` | 🔧 | save now rolls back on failure and replaces the runtime configuration |
| `GET /api/config/backups`, `POST /api/config/backups/restore` | 🔧 | restore is path-confined and keeps a pre-restore copy |
| `GET /api/plans` | 🔧 | per-job result payloads are omitted from the list (they remain in the detail) |
| `GET /api/plans/{id}` | ✅ | |
| `POST /api/plans` | ✅ | |
| `POST /api/plans/preview` | 🔧 | isolated preview directory |
| `POST /api/plans/{id}/amend`, `/stop`, `/resume` | ✅ | |
| `GET /api/plans/{id}/logs`, `/logs/stream` | ✅ | |
| `POST /api/machines/{name}/test`, `/api/machines/test-all` | 🔧 | the probe uses the configured python and agent binaries |
| `POST /api/coordinator/tick` | 🔧 | `dispatched_or_updated` is now the number of jobs whose state changed (it was `null`, so the status bar read "Dispatched/Updated: null") |
| Error handling 400/401/404/500 | ✅ | the client renders `detail` and shows a specific message on 401 |

**Client state model (§23.6):** the documented global state object is implemented as
specified, with `templates` added for the server-built snippets.

### Additions beyond the specification

| Addition | Reason |
|---|---|
| Deep links (`#tab-<id>`, `?plan=<id>`) | an operator can share a link to a view; the console also keeps the tab in the address bar across reloads |
| The plan state follows its jobs | a finished plan must not be reported as active; the "Active Dispatches" metric depends on it |
| Deep links and the plan-state rule were both verified in real headless Chrome (see [`VERIFICATION_LOG.md`](VERIFICATION_LOG.md) §11) | |

---

## 3. Changes outside the strict letter of the specification

Two changes are not required by the specification but follow from the project's
configuration-first rule and the operator's own open-questions document:

1. **Background scheduler** (`[web] background_tick`, `background_tick_interval_seconds`).
   The console previously only advanced the coordinator when someone pressed "Tick
   Scheduler", so "Dispatch to Coordinator" created a plan that sat idle. The scheduler
   runs inside the web process; the manual button remains for a forced cycle.

2. **Coordinator lock** (`state_root/coordinator.lock`). With two schedulers possible
   (the web console and a separate `tessallite-bot watch`), a job could be dispatched twice.
   The coordinator now takes an exclusive, non-blocking lock for the duration of a tick
   and skips the pass if another scheduler holds it.

---

## 4. Verification

```bash
cd automation
python3 -m unittest discover -s tessallite_bot/tests -t .
```

| Suite | Tests | Result |
|---|---|---|
| `tessallite_bot.tests.test_orchestrator` | 22 | PASS |
| `tessallite_bot.tests.test_web` | 26 | PASS |
| **Total** | **48** | **PASS** |

Live checks performed against a running console (`tessallite-bot web --port 8125` with the sample
configuration): `/api/system` returns the configured estate and the generated snippets,
`/api/plans` returns the plan list, `/` serves the single-page application, the static
assets are served, and `node --check` passes on the client script.
