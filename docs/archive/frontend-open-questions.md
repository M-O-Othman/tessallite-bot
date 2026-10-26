# Frontend Architecture & Implementation: Open Questions

## Project Overview
The `tessallite-bot` (`tessallite-bot`) system is a distributed workplan orchestrator that interprets natural language or Markdown workplans into concrete jobs, dispatches them across machines via SSH, monitors execution status in SQLite, and captures agent outputs and review findings.

The goal is to provide a clean, corporate-grade, minimal Web UI that provides full control of all orchestrator features and configurations with cross-machine network access.

---

## 1. Web Backend and UI Technology Stack
To support cross-machine access from any browser without unnecessary overhead:

### Options:
* **Option A (Recommended: Python Lightweight Async Server + Single-Page Zero-Build Minimal UI)**:
  - Backend: Python `aiohttp` or `FastAPI` / `Starlette` (or lightweight native `http.server`/`asyncio`) running directly on the coordinator machine.
  - Frontend: Minimal corporate-grade UI built with modern HTML5, vanilla JavaScript (ES modules) or lightweight reactive framework (e.g., Vue 3 Petite or Preact without node build requirements), styled with clean semantic CSS.
  - Advantages: No Node.js/npm dependencies to deploy or maintain; runs directly on Python 3.12 already present; zero build step; single command startup (`tessallite-bot web`).
* **Option B (FastAPI + Node-based Build: React / Vue 3 / Vite)**:
  - Separate Node.js development environment producing bundled static assets.
  - Advantages: Rich component libraries available.
  - Disadvantages: Requires npm/Node.js build toolchain on the host; heavier maintenance.
* **Option C (Server-Rendered HTML + HTMX + SSE)**:
  - Server-rendered HTML templates with HTMX for dynamic interactions and Server-Sent Events (SSE) for log streaming and status updates.
  - Advantages: Pure Python, very minimal client logic.

---

## 2. Coordinator Execution and Concurrency Architecture
Currently, `tessallite-bot` relies on `Coordinator.tick()` called via CLI commands (`run`, `watch`, `status`, etc.). When running a web service:

### Options:
* **Option A (Integrated Background Scheduler Loop - Recommended)**:
  - The web server process spawns a background coordinator tick task that runs every `poll_interval_seconds`.
  - Also provides a manual "Tick Now" trigger and "Pause/Resume Watcher" switch in the UI.
* **Option B (Decoupled Process)**:
  - The web server only reads/writes the SQLite database and plan files.
  - The coordinator scheduler runs as an external detached process (e.g., `tessallite-bot watch` in tmux or a systemd service).
* **Option C (Hybrid)**:
  - Web UI can operate in decoupled mode if an external `tessallite-bot watch` lock is active, or run its own tick worker if enabled in settings.

---

## 3. Network Binding, Port, and Cross-Machine Security
The UI must allow cross-machine access across the local network or VPN.

### Options:
* **Option A (Configurable Host/Port with Optional Token / Basic Auth - Recommended)**:
  - Default binding to `0.0.0.0:8080` (or configured in `config.toml` under `[web]`).
  - Optional simple Bearer token or HTTP Basic Auth configurable in `config.toml` to prevent unauthorized triggers from the network, with an option to run open/unauthenticated on trusted LANs.
* **Option B (Open Unauthenticated on LAN)**:
  - Directly exposes endpoints to anyone on the network without authentication.
* **Option C (Session-Based User Authentication)**:
  - Username/password login with session cookies.

---

## 4. Configuration Management Capabilities ("Full Control")
The configuration file (`config.toml`) governs machines, agents, task modes, validation rules, git settings, and paths.

### Options:
* **Option A (Dual Mode: Form-Based GUI + Direct TOML Editor - Recommended)**:
  - Visual forms for structured editing: Machines (enable/disable, SSH user, path, agents), Agents (commands, sandboxes, timeouts), Modes, Git, Planner, and Dispatch settings.
  - Raw TOML Editor tab with syntax highlighting, validation check prior to saving, and automated backup of previous config revisions.
  - Built-in machine connectivity test ("Ping SSH / Verify Agent Binaries" button).
* **Option B (Direct TOML Editor Only)**:
  - In-browser code editor with TOML validation and rollback.
* **Option C (Form-Based Only)**:
  - Strictly structured forms, saving back into TOML format.

---

## 5. Workplan Lifecycle, Real-Time Log Streaming, and Inspection
Full control over orchestrator operations includes creating plans, amendments, tracking jobs, and inspecting outputs.

### Proposed Capabilities:
1. **Plan Authoring**:
   - Inline text editor with plan templates, dry-run interpretation preview (displaying parsed jobs, target machines, and modes before execution), and option to execute detached.
2. **Interactive Plan Management**:
   - Live visual status (QUEUED, RUNNING, DONE, BLOCKED, FAILED, STOPPED).
   - Dependency graph / flow view showing job sequence and branch assignments.
   - One-click actions: Stop Job/Plan, Resume Plan, Amend Plan.
3. **Log & Artifact Viewer**:
   - Real-time log streaming via Server-Sent Events (SSE) for running jobs.
   - Artifact viewer for `result.json`, git commit SHAs, changed file lists, and review findings (`Deep-review findings.md`).

---

## 6. Location in Codebase
Where should the web service and frontend assets reside?

### Options:
* **Option A (Inside `tessallite-bot` package: `automation/tessallite_bot/web/` - Recommended)**:
  - CLI command: `tessallite-bot web [--host 0.0.0.0] [--port 8080] [--config ...]`.
  - Keeps orchestrator and frontend tightly integrated in the single package.
* **Option B (Separate package: `automation/tessallite_bot_web/` or `web/`)**:
  - Independent entry point script e.g. `automation/tessallite_bot_web/server.py`.
