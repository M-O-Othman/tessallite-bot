"""Tests for tessallite-bot web REST API and dashboard."""

from __future__ import annotations

import json
import shutil
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

from starlette.testclient import TestClient

from tessallite_bot.config import Config, load_config
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.web.app import create_app

FAKE_PLANNER = """\
#!/usr/bin/env python3
import sys
sys.stdout.write({payload!r})
"""

FAKE_AGENT = """\
#!/usr/bin/env python3
import sys
sys.stdout.write("agent output\\n")
sys.exit(0)
"""


def write_executable(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)
    return path


def build_test_config(tmp: Path, token: str | None = None) -> Config:
    state_root = tmp / "state"
    planner_bin = write_executable(
        tmp / "fakeplanner",
        FAKE_PLANNER.format(
            payload=json.dumps(
                {
                    "jobs": [
                        {
                            "id": "J1",
                            "machine": "localtest",
                            "agent": "fakeagent",
                            "mode": "read",
                            "branch": None,
                            "depends_on": [],
                            "instructions": "list issues",
                        }
                    ]
                }
            )
        ),
    )
    agent_bin = write_executable(tmp / "fakeagent", FAKE_AGENT)
    repo = tmp / "checkout"
    repo.mkdir(parents=True, exist_ok=True)

    token_line = f'token = "{token}"' if token else ""

    config_text = textwrap.dedent(
        f"""
        [paths]
        state_root = "{state_root}"
        database = "{state_root}/state.sqlite3"
        plans_dir = "{state_root}/plans"
        local_work_dir = "{state_root}/work"

        [git]
        repository = "example/test"
        remote_url = "https://example.invalid/test.git"
        allowed_remotes = ["https://example.invalid/test.git"]
        fetch_before_run = false
        allow_dirty_worktree = true

        [planner]
        agent = "fakeplanner"
        max_passes = 1
        timeout_seconds = 30
        system_prompt = "Interpret into JSON."

        [worker]
        governing_files = []
        extra_instructions = ""
        include_full_plan = false
        verify_remote_before_run = false
        require_clean_worktree = false
        result_file = "result.json"
        lock_file = "machine.lock"
        lock_wait_seconds = 0.0

        [dispatch]
        poll_interval_seconds = 0.05
        max_jobs_per_machine = 1
        ssh_connect_timeout = 2
        remote_command_timeout = 5
        result_poll_seconds = 0.05

        [validation]
        allowed_modes = ["read", "code"]
        require_branch_in_plan = false
        require_plan_mentions_machine = false
        max_jobs_per_plan = 8
        plan_id_prefix = "T"

        [modes.read]
        writes = false
        allows_branch_creation = false
        allows_main = false
        requires_named_branch = false

        [modes.code]
        writes = true
        allows_branch_creation = false
        allows_main = false
        requires_named_branch = true

        [agents.fakeplanner]
        command = "{planner_bin}"
        args = []
        prompt_via = "stdin"
        message_file = false

        [agents.fakeagent]
        command = "{agent_bin}"
        args = []
        prompt_via = "stdin"
        message_file = false

        [machines.localtest]
        enabled = true
        local = true
        repo = "{repo}"
        agents = ["fakeagent"]
        python = "python3"

        [web]
        host = "127.0.0.1"
        port = 8123
        {token_line}
        """
    )
    config_file = tmp / "config.toml"
    config_file.write_text(config_text, encoding="utf-8")
    return load_config(config_file)


class TestWebAPI(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="tessallite-bot-web-test-"))
        self.config = build_test_config(self.tmp)
        self.coordinator = Coordinator(self.config)
        self.app = create_app(self.config, self.coordinator)
        self.client = TestClient(self.app)

    def tearDown(self):
        self.coordinator.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_static_index_serves_html(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Tessallite Bot", resp.text)
        self.assertIn('id="chatInput"', resp.text)
        settings = self.client.get("/settings")
        self.assertEqual(settings.status_code, 200)
        self.assertIn('id="settingsNav"', settings.text)
    def test_static_assets(self):
        resp = self.client.get("/static/app.css")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("--bg:", resp.text)
        for script, needle in [
            ("/static/common.js", "export async function api"),
            ("/static/chat.js", "/api/chat"),
            ("/static/settings.js", "/api/settings"),
            ("/static/helper.js", "/api/saved-plans/validate"),
        ]:
            resp = self.client.get(script)
            self.assertEqual(resp.status_code, 200, script)
            self.assertIn(needle, resp.text, script)
        # the old console is gone, not half-kept
        self.assertEqual(self.client.get("/static/app.js").status_code, 404)
    def test_get_system_status(self):
        resp = self.client.get("/api/system")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("hostname", data)
        self.assertEqual(data["planner_agent"], "fakeplanner")
        self.assertIn("localtest", data["machines"])
        self.assertEqual(data["machines"]["localtest"]["enabled"], True)

    def test_plan_lifecycle_and_details(self):
        # Initial empty plans
        resp = self.client.get("/api/plans")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), [])

        # Create plan with empty text -> 400
        resp = self.client.post("/api/plans", json={"plan_text": "   "})
        self.assertEqual(resp.status_code, 400)

        # Create valid plan
        resp = self.client.post("/api/plans", json={"plan_text": "read issues on localtest"})
        self.assertEqual(resp.status_code, 200)
        created = resp.json()["plan"]
        plan_id = created["id"]
        self.assertTrue(plan_id.startswith("T-"))
        self.assertEqual(len(created["jobs"]), 1)
        self.assertEqual(created["jobs"][0]["agent"], "fakeagent")

        # Get plan detail
        resp = self.client.get(f"/api/plans/{plan_id}")
        self.assertEqual(resp.status_code, 200)
        detail = resp.json()
        self.assertEqual(detail["id"], plan_id)
        self.assertEqual(detail["raw_plan_text"], "read issues on localtest")

        # Stop plan
        resp = self.client.post(f"/api/plans/{plan_id}/stop")
        self.assertEqual(resp.status_code, 200)
        plan_after_stop = self.client.get(f"/api/plans/{plan_id}").json()
        self.assertEqual(plan_after_stop["state"], "STOPPED")

        # Resume plan
        resp = self.client.post(f"/api/plans/{plan_id}/resume")
        self.assertEqual(resp.status_code, 200)
        plan_after_resume = self.client.get(f"/api/plans/{plan_id}").json()
        self.assertEqual(plan_after_resume["state"], "RUNNING")

        # Logs endpoint
        resp = self.client.get(f"/api/plans/{plan_id}/logs")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("logs", resp.json())

    def test_amend_plan(self):
        resp = self.client.post("/api/plans", json={"plan_text": "read issues on localtest"})
        plan_id = resp.json()["plan"]["id"]

        resp = self.client.post(
            f"/api/plans/{plan_id}/amend", json={"amendment_text": "check logs"}
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()["plan"]
        self.assertEqual(data["revision"], 2)
        self.assertEqual(len(data["amendments"]), 1)
        self.assertEqual(data["amendments"][0]["name"], "001.md")

    def test_no_client_can_drive_the_scheduler_or_routine_steps(self):
        # the service schedules itself; a page or script cannot tick, claim or complete
        self.assertIn(self.client.post("/api/coordinator/tick").status_code, (404, 405))
        self.assertIn(self.client.post("/api/scenarios/claim", json={"tool": "x"}).status_code,
                      (404, 405))
        self.assertIn(self.client.post("/api/scenarios/runs/1/complete", json={}).status_code,
                      (404, 405))

    def test_config_retrieval_and_update(self):
        resp = self.client.get("/api/config")
        self.assertEqual(resp.status_code, 200)
        config_data = resp.json()
        self.assertIn("raw_toml", config_data)
        self.assertIn("parsed", config_data)
        self.assertEqual(config_data["parsed"]["web"]["port"], 8123)

        # Invalid TOML update -> 400
        resp = self.client.put("/api/config", json={"config_toml": "bad [ toml {"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Configuration validation failed", resp.json()["detail"])

        # Valid TOML update (change max_jobs_per_plan)
        valid_toml = config_data["raw_toml"].replace("max_jobs_per_plan = 8", "max_jobs_per_plan = 16")
        resp = self.client.put("/api/config", json={"config_toml": valid_toml})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["success"])
        self.assertIsNotNone(resp.json()["backup"])

        # Verify config was reloaded
        resp = self.client.get("/api/config")
        self.assertEqual(resp.json()["parsed"]["validation"]["max_jobs_per_plan"], 16)

    def test_machine_diagnostics(self):
        resp = self.client.post("/api/machines/localtest/test")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["machine"], "localtest")
        self.assertTrue(data["enabled"])
        self.assertEqual(data["exit_code"], 0)

        # Non-existent machine -> 404
        resp = self.client.post("/api/machines/ghostmachine/test")
        self.assertEqual(resp.status_code, 404)

    def test_plan_preview(self):
        resp = self.client.post("/api/plans/preview", json={"plan_text": "read issues on localtest"})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["success"])
        self.assertEqual(len(data["jobs"]), 1)
        self.assertEqual(data["jobs"][0]["agent"], "fakeagent")

    def test_config_backups_list_and_restore(self):
        # Initial config update creates a backup
        cfg_resp = self.client.get("/api/config")
        raw_toml = cfg_resp.json()["raw_toml"]
        updated_toml = raw_toml.replace("max_jobs_per_plan = 8", "max_jobs_per_plan = 12")
        self.client.put("/api/config", json={"config_toml": updated_toml})

        # List backups
        resp = self.client.get("/api/config/backups")
        self.assertEqual(resp.status_code, 200)
        backups = resp.json()
        self.assertGreaterEqual(len(backups), 1)

        # Restore from backup
        restore_resp = self.client.post(
            "/api/config/backups/restore", json={"backup_file": backups[0]["path"]}
        )
        self.assertEqual(restore_resp.status_code, 200)
        self.assertTrue(restore_resp.json()["success"])

        # Verify restored value
        reloaded = self.client.get("/api/config").json()
        self.assertEqual(reloaded["parsed"]["validation"]["max_jobs_per_plan"], 8)

    def test_machines_test_all(self):
        resp = self.client.post("/api/machines/test-all")
        self.assertEqual(resp.status_code, 200)
        results = resp.json()["results"]
        self.assertIn("localtest", results)
        self.assertTrue(results["localtest"]["success"])


class TestUIConformance(unittest.TestCase):
    """Conformance of the API surface with the UI design specification."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="tessallite-bot-web-conf-"))
        self.config = build_test_config(self.tmp)
        self.coordinator = Coordinator(self.config)
        self.app = create_app(self.config, self.coordinator)
        self.client = TestClient(self.app)

    def tearDown(self):
        self.coordinator.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_system_exposes_configuration_built_workflow_templates(self):
        resp = self.client.get("/api/system")
        self.assertEqual(resp.status_code, 200)
        templates = resp.json()["templates"]
        self.assertEqual(
            [t["id"] for t in templates],
            ["read_issues", "code_branch", "gpt_review", "multi_machine"],
        )
        # the snippets are built from the configured estate, not hard-coded
        self.assertIn("localtest", templates[0]["content"])

    def test_plan_list_omits_job_result_payloads(self):
        plan_id = self.client.post(
            "/api/plans", json={"plan_text": "read issues on localtest"}
        ).json()["plan"]["id"]

        # dispatch the job and wait for a real result to exist
        deadline = time.time() + 20
        detail = {}
        while time.time() < deadline:
            self.coordinator.tick()
            detail = self.client.get(f"/api/plans/{plan_id}").json()
            if detail["jobs"] and detail["jobs"][0].get("result"):
                break
            time.sleep(0.2)
        self.assertIn("result", detail["jobs"][0])

        listing = self.client.get("/api/plans").json()
        self.assertNotIn("result", listing[0]["jobs"][0])

    def test_backup_restore_rejects_paths_outside_the_backups_directory(self):
        secret = self.tmp / "not-a-backup.toml"
        secret.write_text("[paths]\n", encoding="utf-8")
        resp = self.client.post(
            "/api/config/backups/restore", json={"backup_file": str(secret)}
        )
        self.assertEqual(resp.status_code, 404)

        traversal = self.tmp / ".." / ".." / "etc" / "passwd"
        resp = self.client.post(
            "/api/config/backups/restore", json={"backup_file": str(traversal)}
        )
        self.assertEqual(resp.status_code, 404)

    def test_saved_config_becomes_the_runtime_configuration(self):
        raw_toml = self.client.get("/api/config").json()["raw_toml"]
        updated = raw_toml.replace("[web]\nhost", "[web]\ntoken = \"runtime-token\"\nhost")
        resp = self.client.put("/api/config", json={"config_toml": updated})
        self.assertEqual(resp.status_code, 200)

        # the middleware must now demand the new token
        self.assertEqual(self.client.get("/api/system").status_code, 401)
        self.assertEqual(
            self.client.get(
                "/api/system", headers={"X-API-Token": "runtime-token"}
            ).status_code,
            200,
        )

    def test_rejected_config_save_leaves_the_original_file_intact(self):
        before = self.config.source.read_text(encoding="utf-8")
        resp = self.client.put("/api/config", json={"config_toml": "not = [valid"})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(self.config.source.read_text(encoding="utf-8"), before)

    def test_preview_uses_an_isolated_directory_per_request(self):
        self.client.post("/api/plans/preview", json={"plan_text": "read issues on localtest"})
        self.client.post("/api/plans/preview", json={"plan_text": "read issues on localtest"})
        preview_root = self.config.paths.local_work_dir / "preview"
        self.assertGreaterEqual(len(list(preview_root.iterdir())), 2)

    def test_machine_probe_uses_the_configured_python(self):
        resp = self.client.post("/api/machines/localtest/test")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Python", resp.json()["stdout"])

    def test_background_scheduler_is_reported_and_configurable(self):
        resp = self.client.get("/api/system")
        self.assertIn("background_tick", resp.json())
        self.assertTrue(resp.json()["background_tick"])

    def test_console_markup_carries_the_accessibility_contract(self):
        html = self.client.get("/").text
        self.assertIn('role="log"', html)
        self.assertIn('aria-live="polite"', html)
        self.assertIn('aria-label="Message"', html)
        self.assertIn('aria-label="Project"', html)
        self.assertIn('aria-label="Settings"', html)
        self.assertIn('aria-label="Your Bots"', html)
        self.assertIn('aria-label="Live work and activity"', html)
        settings = self.client.get("/settings").text
        self.assertIn('aria-label="Configuration pages"', settings)
        self.assertIn('aria-label="API bearer token"', self.client.get("/static/settings.js").text)
        # the log card (Show log on a plan card) keeps its live, labelled log region
        js = self.client.get("/static/chat.js").text
        self.assertIn('role="log"', js)
        self.assertIn('aria-label="Execution log output"', js)
    def test_agent_registry_lists_every_bot_and_its_machines(self):
        resp = self.client.get("/api/agents")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["planner_agent"], "fakeplanner")
        names = [a["name"] for a in data["agents"]]
        self.assertIn("fakeplanner", names)
        self.assertIn("fakeagent", names)

        planner = next(a for a in data["agents"] if a["name"] == "fakeplanner")
        self.assertTrue(planner["is_planner"])
        worker = next(a for a in data["agents"] if a["name"] == "fakeagent")
        self.assertFalse(worker["is_planner"])
        self.assertEqual([m["name"] for m in worker["machines"]], ["localtest"])
        self.assertIn("prompt_via", worker)
        self.assertIn("timeout_seconds", worker)

    def test_console_carries_the_tessallite_bot_identity_not_the_tessallite_logo(self):
        # the product is Tessallite Bot (owner, 2026-10-25): its own mark, name and favicon
        for asset in ("/static/brand/bot-icon.png", "/static/brand/favicon.png"):
            served = self.client.get(asset)
            self.assertEqual(served.status_code, 200, asset)
            self.assertTrue(served.content.startswith(b"\x89PNG"), asset)
        for page in ("/", "/settings", "/setup", "/automation"):
            html = self.client.get(page).text
            self.assertIn('class="brand-title">Tessallite Bot<', html, page)
            self.assertIn('src="/static/brand/bot-icon.png"', html, page)
            self.assertIn('href="/static/brand/favicon.png"', html, page)
            self.assertNotIn("tessallite-logo", html, page)

    def test_brand_tokens_match_the_brand_package(self):
        css = self.client.get("/static/app.css").text
        # 02_colour_palette/palette.tokens.css stays defined (logo and focus ring)
        for token in (
            "--tess-brand-green: #006c35",
            "--tess-brand-green-hover: #005a2c",
            "--tess-brand-green-pressed: #004a24",
            "--tess-brand-gold: #d4af37",
            "--tess-charcoal: #333333",
            "--tess-white: #ffffff",
            "--tess-mint: #f2f7f4",
            "--tess-text-muted: #666666",
            "--tess-border: #cbd5e1",
            "--tess-border-accessible: #8a94a6",
        ):
            self.assertIn(token, css)
        # 05_website_ui_kit/ui-tokens.json and 03_typography
        self.assertIn("--radius-button: 10px", css)
        self.assertIn("--radius-card: 14px", css)
        self.assertIn('--font-sans: "Inter"', css)
        self.assertIn('--font-mono: "JetBrains Mono"', css)
        # the identity drives the surfaces: green primary, charcoal text, mint surfaces
        self.assertIn("--primary: var(--tess-brand-green)", css)
        self.assertIn("--text: var(--tess-charcoal)", css)
        self.assertIn("--surface: var(--tess-mint)", css)
        self.assertIn("--border-strong: var(--tess-border-accessible)", css)
        self.assertIn("--focus: var(--tess-brand-green)", css)
        self.assertIn("--bg: var(--tess-white)", css)
        self.assertIn(':root[data-theme="dark"]', css)
        self.assertIn("prefers-color-scheme: dark", css)
        # A professional workspace uses neutral surfaces, not a neon grid.
        self.assertEqual(css.count("gradient("), 0, "no decorative gradients or grid spotlights")
    def test_worker_safeguards_are_configurable_and_exposed(self):
        resp = self.client.get("/api/config")
        worker = resp.json()["parsed"]["worker"]
        self.assertIn("protected_branches", worker)
        self.assertIn("detect_foreign_agents", worker)
        self.assertIn("block_on_foreign_agent", worker)
        self.assertIsInstance(worker["protected_branches"], list)

    def test_branch_protection_is_configured_in_settings_not_shown_in_the_chat(self):
        # guardrails stay in the background (spec section 7): no policy panel in the conversation
        js = self.client.get("/static/chat.js").text
        self.assertNotIn("Pre-flight and branch policy", js)
        pages = self.client.get("/api/settings").json()["pages"]
        worker = next(s for p in pages for s in p.get("sections", []) if s["table"] == "worker")
        self.assertIn("protected_branches", [f["key"] for f in worker["fields"]])

    def test_example_configuration_does_not_allow_the_substituted_repository(self):
        example = (
            Path(__file__).resolve().parents[1] / "config.example.toml"
        ).read_text(encoding="utf-8")
        self.assertIn("tessallite-workspace-mirror", example)
        self.assertNotIn("tessallite/tessallite-workspace.git", example)

    def test_console_carries_the_tessallite_brand_identity(self):
        html = self.client.get("/").text
        self.assertIn('class="brand"', html)
        self.assertIn("Tessallite Bot", html)
        # the coordinating role is the Chief of Staff everywhere the owner reads
        for path in ("/", "/static/chat.js", "/static/setup-wizard.js", "/static/settings.js"):
            self.assertNotIn("Team Lead", self.client.get(path).text, path)
        pages = json.dumps(self.client.get("/api/settings").json())
        self.assertNotIn("Team Lead", pages)
        self.assertIn("Chief of Staff", pages)
    def test_pages_and_modules_are_revalidated_after_a_deploy(self):
        # stale cached modules mixed with new ones break the page silently
        for path in ("/", "/static/live-network.js", "/static/common.js"):
            self.assertEqual(self.client.get(path).headers.get("cache-control"), "no-cache", path)

    def test_console_offers_the_brand_and_spec_themes(self):
        self.assertIn("btnTheme", self.client.get("/static/settings.js").text)
        self.assertIn("initTheme(null)", self.client.get("/static/chat.js").text, "the chosen theme applies to the chat")
        js = self.client.get("/static/common.js").text
        self.assertIn("tessallite_bot_theme", js)
        self.assertIn("data-theme", js)
        self.assertIn("'light'", js)
        self.assertIn("'dark'", js)
        css = self.client.get("/static/app.css").text
        self.assertIn("--bg: var(--tess-white)", css)
        self.assertIn("--bg: #0c1511", css)
    def test_agent_panels_precede_the_fleet_table(self):
        # agents and machines are both reachable: status answers and configuration pages
        from tessallite_bot.web import chat
        for message, card in (("agents", "agents"), ("machines", "machines")):
            reply = chat.answer(self.coordinator, message)
            self.assertEqual(reply["cards"][0]["type"], card)
        ids = [p["id"] for p in self.client.get("/api/settings").json()["pages"]]
        self.assertLess(ids.index("machines"), ids.index("agents"))
    def test_console_stylesheet_uses_local_brand_fonts(self):
        css = self.client.get("/static/app.css").text
        # no external stylesheet request: the pages must work on an isolated LAN
        self.assertNotIn("fonts.googleapis.com", css)
        self.assertNotIn("@import", css)
        self.assertIn("@font-face", css)
        self.assertIn('"Inter"', css)
        self.assertIn("max-width: 700px", css)
        for page in ("/", "/settings"):
            html = self.client.get(page).text
            self.assertNotIn("https://", html, page)

class TestOperatorExperienceMarkup(unittest.TestCase):
    """The chat page carries the project selector, prompts, Live Operations and the wizard link."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="tessallite-bot-web-ux-"))
        self.config = build_test_config(self.tmp)
        self.coordinator = Coordinator(self.config)
        self.client = TestClient(create_app(self.config, self.coordinator))

    def tearDown(self):
        self.coordinator.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_main_screen_is_one_chief_conversation_with_team_and_activity(self):
        html = self.client.get("/").text
        for needle in ('id="projectSelect"', 'id="promptChips"', 'id="teamRoster"',
                       'id="chatPane"', 'id="livePanel"', 'id="routineFeed"',
                       'aria-label="Chief of Staff conversation"', 'Chief of Staff',
                       'workspace.js', 'class="gear" href="/settings"'):
            self.assertIn(needle, html)
        self.assertNotIn('src="/static/network.js"', html,
                         "the large graph should not dominate the default workspace")
        self.assertNotIn('id="netCanvas"', html)
        # the compact live network sits in the side panel and moves only on recorded work
        self.assertIn('id="liveNetwork"', html)
        network = self.client.get("/static/live-network.js").text
        self.assertIn("export function renderNetwork", network)
        self.assertIn("prefers-reduced-motion", network)
        for simulated in ("Demonstration", "sample", "Math.random"):
            self.assertNotIn(simulated, network)
        header = html[html.index('<header'):html.index('</header>')]
        self.assertEqual(header.count("<a "), 2, "logo and gear only")
        for gone in ("btnMenu", "navMore", "opsPanel", "btnToken", "btnTheme"):
            self.assertNotIn(gone, html)
        self.assertEqual(self.client.get("/static/operations-panel.js").status_code, 404)
        css = self.client.get("/static/app.css").text
        self.assertIn(".shell.team-workspace", css)
        self.assertIn("grid-template-columns: minmax(200px, 20fr) minmax(440px, 54fr)", css)
        self.assertIn("@media (max-width:720px)", css)

    def test_the_setup_wizard_is_reachable_from_settings(self):
        self.assertIn('class="gear" href="/settings"', self.client.get("/").text)
        settings_js = self.client.get("/static/settings.js").text
        self.assertIn("['setup', 'Setup Wizard']", settings_js)   # a Settings tab of its own
        self.assertIn('src="/setup?embedded=1', settings_js)
        self.assertIn("Run the Setup Wizard", settings_js)
        self.assertEqual(self.client.get("/setup").status_code, 200)

    def test_live_activity_uses_observed_events_and_not_demo_data(self):
        # Activity is told in the conversation as event lines written by the narrator
        # from recorded events (spec D5); the side panel shows routines and live work.
        js = self.client.get("/static/workspace.js").text
        for needle in ("api('/api/operations'", "renderTeam(", "renderAttention(",
                       "renderQueue(", "renderRoutines(", "hydrateBotAvatars("):
            self.assertIn(needle, js)
        chat = self.client.get("/static/chat.js").text
        for needle in ("/api/conversation", "event-chip", "renderMarkdown("):
            self.assertIn(needle, chat)
        self.assertNotIn("Demonstration only", js + chat)
        self.assertIn("prefers-reduced-motion: reduce", self.client.get("/static/app.css").text)

    def test_plan_card_is_narrated_instead_of_a_technical_table(self):
        js = self.client.get("/static/chat.js").text
        compact = js.split("function renderPlanCompact(data) {", 1)[1].split("\n}\n", 1)[0]
        self.assertIn("plan.title", compact)
        self.assertIn("plan.update", compact)
        self.assertIn("jobSentence(j)", compact)
        self.assertIn("Show details", compact)
        self.assertNotIn("<table", compact)
        self.assertNotIn("Technical references", js)  # no internal identifiers in the chat
        self.assertIn("Chief of Staff", js)

    def test_uploaded_picture_replaces_only_the_fallback_glyph(self):
        js = self.client.get("/static/avatars.js").text
        for glyph in ("compass", "prism", "orbit", "spark", "wave", "grid", "keystone", "delta"):
            self.assertIn(glyph + ":", js)
        self.assertIn("/api/bots/", js)
        self.assertIn("URL.createObjectURL", js)
        self.assertIn("botAvatarMarkup", js)
        # the upload controls are shared by the settings pages and the team panel's editor
        settings = self.client.get("/static/settings-form.js").text
        self.assertIn("Upload picture", settings)
        self.assertIn("accept='image/png,image/jpeg'", settings)   # PNG or JPG
        self.assertIn("'Content-Type':file.type", settings)


class TestWebAuthentication(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="tessallite-bot-web-auth-"))
        self.config = build_test_config(self.tmp, token="secret-token-123")
        self.coordinator = Coordinator(self.config)
        self.app = create_app(self.config, self.coordinator)
        self.client = TestClient(self.app)

    def tearDown(self):
        self.coordinator.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_unauthorized_without_token(self):
        resp = self.client.get("/api/system")
        self.assertEqual(resp.status_code, 401)

    def test_authorized_with_bearer_header(self):
        resp = self.client.get(
            "/api/system", headers={"Authorization": "Bearer secret-token-123"}
        )
        self.assertEqual(resp.status_code, 200)

    def test_authorized_with_x_api_token_header(self):
        resp = self.client.get(
            "/api/system", headers={"X-API-Token": "secret-token-123"}
        )
        self.assertEqual(resp.status_code, 200)

    def test_query_token_is_accepted_only_on_the_log_stream(self):
        # a token in a URL lands in histories and logs; only EventSource needs it
        resp = self.client.get("/api/system?token=secret-token-123")
        self.assertEqual(resp.status_code, 401)
        resp = self.client.get("/api/plans/T-none/logs/stream?token=secret-token-123")
        self.assertEqual(resp.status_code, 404)   # past authentication: the plan is unknown

    def test_a_saved_token_applies_at_once(self):
        from tessallite_bot import config_store
        text = self.coordinator.config.source.read_text(encoding="utf-8")
        config_store.save_text(self.coordinator, text.replace("secret-token-123", "secret-token-456"))
        old = self.client.get("/api/system", headers={"Authorization": "Bearer secret-token-123"})
        new = self.client.get("/api/system", headers={"Authorization": "Bearer secret-token-456"})
        self.assertEqual((old.status_code, new.status_code), (401, 200))

    def test_wrong_token_is_refused(self):
        resp = self.client.get("/api/system", headers={"Authorization": "Bearer secret-token-124"})
        self.assertEqual(resp.status_code, 401)

    def test_no_cross_origin_access_unless_configured(self):
        resp = self.client.get("/api/system", headers={
            "Authorization": "Bearer secret-token-123", "Origin": "https://elsewhere.example"})
        self.assertNotIn("access-control-allow-origin", resp.headers)


if __name__ == "__main__":
    unittest.main()
