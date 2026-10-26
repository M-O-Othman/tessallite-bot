# Tessallite Bot — UI Correction Brief (single focused change)

**Intent:** The current interface is too click-heavy and the animation is practically invisible. Replace the main screen experience; do **not** append another feature panel. Review source at `M-O-Othman/tessallite-bot`, `main` commit `e60cb3fe084af9fc71fd454d9ccca1da3f50714f` (or the current successor commit). Use `Tessallite_Live_Network_Demo.html` as the intended **motion/layout reference**, not as production source or real telemetry.

## What is objectively wrong in the current implementation

- `web/static/operations-panel.js`: the SVG network exists but `topology()` displays only an empty-state message if `data.active.length === 0`; `drawTopology()` returns immediately. The moving dots are created only for RUNNING jobs.
- `.topology { height: 210px; }` in `web/static/app.css`; a seven-node maximum and a 36%-width sidebar make the network tiny and unreadable.
- The SVG/animation is rebuilt from scratch on each 4-second poll, so dots lose continuity.
- The topology has Plan → Operator → Branch/(Test or Review), while machine/harness appear only in subordinate text. This misses the central requested visual story: **a named agent operating on a machine via a harness, acting on a branch**.
- The main experience has multiple stacked panels, clickable counters, filters, a view switcher, drawers, menu flyouts, and detail buttons. Every action reveals yet more controls.

## Replace the main screen (no new framework)

Use existing FastAPI, HTML, vanilla JS, CSS, TOML and `/api/operations`.

**Header:** Tessallite logo | project selector | a single settings/gear entry. Put the on-demand wizard inside settings, not repeatedly on the main screen. Keep token/theme controls within settings. Do not display an extra More menu.

**Main screen:** 40% **Chat** / 60% **Live Agent Network** on desktop (responsive stack on narrow screens); no floating drawers, side menus, or secondary screens required to understand current activity. Chat shows the latest exchange and a concise plan summary; details and logs are available only on deliberate request, not auto-expanded under every response.

**Network canvas (primary visual):** at least 430px tall and ~55–60% of the horizontal space on desktop. Show persistent topology even if all agents are idle: Workplan → Operator identity card (avatar + name + real machine + harness) → branch card (fix/review/test counters). Show all configured Operators, not just active jobs, without clutter. Keep no more than 3–4 visible active flows at once; summarise overflow as `+N` without hiding the whole graph. Operator and branch nodes need legible labels at normal desktop widths.

**Motion:** full, visible glowing paths and smooth bright particles following the connections. Active nodes softly lift and brighten; inactive nodes are still visible but dim. Waiting is a subtle gold breathing border; blocked nodes get a steady warning color (no harsh flashing). Prefer CSS/SVG motion, no canvas/graph library. Persist DOM nodes across polling, or only rebuild on topology changes so active particles do not restart every four seconds. Honor `prefers-reduced-motion`.

**Idle behavior:** persistent network, **no live moving data particles** if no job is active. Provide one explicit `Preview motion` affordance that uses clearly labeled sample data. Never depict fictitious work as live. Restore the live view after preview.

**One-line activity strip:** show the last meaningful actual event below the graph; on selecting a node, use one **inline** detail line (machine, harness, branch, job, counters), no modal/drawer/tab chain. Clicking the selected line may request logs, but do not embed more control clusters in it.

**Statistics:** three numbers above canvas: active operators, fix jobs completed, GPT reviews completed for selected project. Per-branch/task counters belong on branch node or one-line detail. Count only recorded outcomes; do not infer test success from agent prose.

## Remove/replace, do not pile on

- Replace `operations-panel.js`'s `summary()`, `topology()`, `drawTopology()`, Operator cards, `attention()`, branch/timeline switcher, `openDrawer()` and nested filtering with one `renderAgentNetwork()` plus a tiny `renderStatusStrip()`.
- Keep detailed data and REST endpoints; those are useful for chat queries and diagnostics. Simplify the **default presentation**, not the actual coordinator capabilities.
- In `chat.js`, default plan card shows only title, progress, and 1–2 human-readable job rows. Keep detailed testing/log/Git policy behind one user-requested `show details` action; do not chain expandable sections.
- Remove duplicated setup prompts from the chat welcome/header. A single settings icon opens the on-demand wizard. First-run wizard remains automatic as before.
- Project selection filters context; it must not reassign active jobs or change coordinator-global state.

## Critical checks that matter (no ceremony)

- Open main screen with zero active jobs: the network is visible; clicking `Preview motion` produces unmistakable animated flows, labelled DEMO.
- Start a real read-only test job, verify particles run only along its actual operator/branch path and stop when it finishes. Confirm the graph stays smooth through several `/api/operations` polls.
- On a 1440px-wide desktop, legibly see two Operators, both machines, their harnesses, current branches and counters **without a click**. Under 950px, canvas stacks below chat and is still directly visible.
- Existing chat, project routing, wizard, SSH workers and execution contracts must keep working. No code changes to the coordinator unless they are required to expose real activity data.

**Do not** add a new analytics page, visual libraries, dashboard tabs, project-management features, wizard stages, entity hierarchy, event pipeline, or redesign the rest of the application. Deliver a visibly simpler screen and an actual animated network—not another set of clickable widgets.
