# Tessallite Orchestrator — User Guide

## 1. Overview
`tessallite-bot` is a multi-machine workplan orchestrator that interprets natural-language or Markdown instructions into concrete jobs and dispatches them across configured worker hosts over SSH.

The Web Service provides a minimalist, corporate-grade web dashboard and REST API enabling cross-machine access from any browser on the local network or VPN.

---

## 2. Configuration

Web service parameters are declared in the `[web]` section of `~/.config/tessallite-bot/config.toml`:

```toml
[web]
# Host to bind: hostname, localhost, 127.0.0.1, or 0.0.0.0 (all interfaces)
host = "127.0.0.1"
port = 8123

# Optional bearer token for machine-to-machine authentication.
# When omitted or set to null, the API operates in open mode across the LAN.
token = "orchestrator-secret-token"

# Allowed CORS origins
cors_origins = ["*"]
```

---

## 3. Starting the Web Dashboard

From the repository checkout:

```bash
cd tessallite-bot/automation
./tessallite_bot/bin/tessallite-bot web
```

### CLI Options

- `--host`: Override binding host (e.g. `--host 0.0.0.0` or `--host linuxOX`).
- `--port`: Override listening port (e.g. `--port 8123`).
- `--config`: Specify a custom path to `config.toml`.

Example:
```bash
./tessallite_bot/bin/tessallite-bot web --host 0.0.0.0 --port 8123
```

---

## 4. Web Dashboard Features

### 4.1 Dashboard & Plans
- **Metrics Summary**: Real-time counts of total dispatches, active plans, registered worker hosts, and planner authority.
- **Search & Filter**: Live plan search bar filtering by plan ID, state, or date.
- **Quick Actions**: Direct buttons to Inspect plan, Stop running jobs, or Resume stopped orchestrations.

### 4.2 Compose & Simulate (Split View)
- **Interactive Split View**: Left pane provides the workplan editor with quick snippet insertion; right pane provides real-time simulation output.
- **Dry Run & Simulate (`/api/plans/preview`)**: Evaluates the plan with the planner without saving to SQLite or dispatching to worker machines.
- **Workflow Snippets**: One-click insertions for Issue Retrieval, Branch Feature Implementation, GPT Review, and Multi-Machine Parallel execution.

### 4.3 Execution & Telemetry
- **Interactive SVG Execution Graph**: Custom SVG canvas drawing job nodes organized in topological dependency columns connected by bezier curves with arrowheads. Click any node to filter logs and inspect node metadata.
- **Terminal Log Console**:
  - Full ANSI escape sequence decoder translating terminal color codes into styled text.
  - In-line log search filter for fast keyword matching.
  - Real-time Server-Sent Events (SSE) streaming with auto-scroll and line count telemetry.
  - "Copy Output" button.
- **Amendments Drawer**: Append follow-up instructions to running or completed plans.

### 4.4 Configuration Authority
- **Visual Overview Subtab**: Real-time readouts of Git policies, Concurrency limits, Planner rules, and Task mode boundaries.
- **Raw TOML Subtab**: Full `config.toml` editor with pre-save validation.
- **Backup Rollbacks**: Dropdown list of timestamped backups with one-click restore.

### 4.5 Machine Infrastructure & Fleet Diagnostics
- **Host Overview**: Real-time fleet status table showing SSH hosts, users, installed agent binaries, and remote repository checkout paths.
- **Probe All Machines (`/api/machines/test-all`)**: Concurrently tests all registered worker hosts via SSH, displaying exit codes, latency, and agent binary availability.

### 4.6 Command Palette (`Ctrl+K`)
- Pressing `Ctrl+K` (or clicking the Command button) opens a modal enabling fast keyboard navigation across views, triggering scheduler ticks, and running fleet diagnostics.

---

## 5. REST API Endpoints

| Endpoint | Method | Description |
|---|---|---|
| `/api/system` | `GET` | System facts, hostname, paths, and machine summaries |
| `/api/plans` | `GET` | List all historical and active plans |
| `/api/plans` | `POST` | Create and interpret a new workplan |
| `/api/plans/preview` | `POST` | Dry-run interpretation of a plan without saving |
| `/api/plans/{id}` | `GET` | Get plan details, raw text, and jobs |
| `/api/plans/{id}/amend` | `POST` | Attach an amendment to an existing plan |
| `/api/plans/{id}/stop` | `POST` | Stop a plan or specific job |
| `/api/plans/{id}/resume` | `POST` | Resume a stopped plan |
| `/api/plans/{id}/logs` | `GET` | Get captured execution logs |
| `/api/plans/{id}/logs/stream` | `GET` | Real-time Server-Sent Events (SSE) log stream |
| `/api/config` | `GET` | Retrieve active TOML and parsed configuration |
| `/api/config` | `PUT` | Validate, backup, and save updated `config.toml` |
| `/api/config/backups` | `GET` | List timestamped configuration backups |
| `/api/config/backups/restore` | `POST` | Restore configuration from a specific backup |
| `/api/machines/test-all` | `POST` | Test connectivity for all configured machines |
| `/api/machines/{name}/test` | `POST` | Test remote SSH reachability and agent binaries |
| `/api/coordinator/tick` | `POST` | Trigger an on-demand scheduler tick pass |
