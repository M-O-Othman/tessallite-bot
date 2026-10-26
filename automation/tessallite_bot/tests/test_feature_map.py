"""Every feature of the former console is reachable, or retired with the owner's approval.

FORMER_CONSOLE is the inventory of the five-tab console (index.html, app.js and the
REST API as they were before the chat interface), fixed here so that the map cannot
lose an entry without this test failing.  RETIRED names the features that no longer
exist by design; retiring another one means changing this list.
"""

from __future__ import annotations

import shutil
import tempfile
import tomllib
import unittest
from datetime import datetime, timezone
from pathlib import Path

from starlette.testclient import TestClient

from tessallite_bot.coordinator import Coordinator
from tessallite_bot.tests.test_web import build_test_config
from tessallite_bot.web.app import create_app
from tessallite_bot.web.chat import classify
from tessallite_bot.web.chief_front import _prompts as chief_prompts

PACKAGE = Path(__file__).resolve().parents[1]
MAP_FILE = PACKAGE / "web" / "feature_map.toml"
SPEC = PACKAGE.parents[1] / "docs" / "archive" / "ui-spec-v2.md"  # the former console's feature list

FORMER_CONSOLE = {
    # header
    "command_palette", "token", "tick", "theme", "refresh",
    # dashboard
    "metrics", "agent_strip", "plans_table", "plan_search", "inspect", "stop", "resume", "new_plan",
    # compose and simulate
    "snippets", "editor", "dry_run", "dispatch", "clear",
    # execution and telemetry
    "plan_selector", "metadata", "amend", "graph", "job_select", "job_stop", "logs", "policy_panel",
    "log_search", "log_job_filter", "log_autoscroll", "log_stream", "log_copy", "log_ansi", "log_lines",
    # configuration authority
    "config_overview", "config_raw", "config_save", "config_reload", "config_backups",
    # machine infrastructure
    "agent_grid", "verify_binaries", "fleet_table", "test_all", "probe_one", "diagnostics_log",
    # status bar, alerts, links
    "status_coordinator", "status_db", "status_host", "status_clock", "alerts", "deep_link",
}
RETIRED = {"tick", "clear"}

FORMER_API = [
    ("GET", "/api/system"), ("GET", "/api/agents"), ("GET", "/api/plans"), ("POST", "/api/plans"),
    ("POST", "/api/plans/preview"), ("GET", "/api/plans/{plan_id}"), ("POST", "/api/plans/{plan_id}/amend"),
    ("POST", "/api/plans/{plan_id}/stop"), ("POST", "/api/plans/{plan_id}/resume"),
    ("GET", "/api/plans/{plan_id}/logs"), ("GET", "/api/plans/{plan_id}/logs/stream"),
    ("GET", "/api/config"), ("PUT", "/api/config"), ("GET", "/api/config/backups"),
    ("POST", "/api/config/backups/restore"), ("POST", "/api/machines/test-all"),
    ("POST", "/api/machines/{machine_name}/test"),
]
# Removed on purpose: the scheduler runs inside the service and routine steps are
# claimed only by the loop driver, so no client may tick, claim or complete.
REMOVED_API = [
    ("POST", "/api/coordinator/tick"), ("POST", "/api/scenarios/claim"),
    ("POST", "/api/scenarios/runs/{run_id}/complete"),
]


class TestFeatureMap(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="tessallite-bot-map-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.config = build_test_config(self.tmp)
        self.coordinator = Coordinator(self.config)
        self.addCleanup(self.coordinator.close)
        self.app = create_app(self.config, self.coordinator)
        self.client = TestClient(self.app)
        self.features = tomllib.loads(MAP_FILE.read_text(encoding="utf-8"))["features"]

    def test_every_former_feature_is_mapped(self):
        self.assertEqual(set(self.features), FORMER_CONSOLE)
        for name, feature in self.features.items():
            self.assertTrue(feature.get("now"), name)
            reachable = feature.get("ask") or feature.get("chief") or feature.get("page") or feature.get("ui")
            self.assertTrue(reachable or feature.get("retired"), name)
            self.assertFalse(reachable and feature.get("retired"), name)
        self.assertEqual({n for n, f in self.features.items() if f.get("retired")}, RETIRED)

    def test_every_question_reaches_its_status_answer(self):
        plan = f"T-{datetime.now(timezone.utc):%Y%m%d}-001"
        for name, feature in self.features.items():
            if not feature.get("ask"):
                continue
            message = feature["ask"].format(plan=plan, machine="localtest")
            intent, _ = classify(self.coordinator, message)
            self.assertEqual(intent, feature["intent"], f"{name}: {message!r}")

    def test_every_chief_action_is_in_the_chief_of_staffs_catalogue(self):
        catalogue = chief_prompts()["respond"]["actions"]
        for name, feature in self.features.items():
            if feature.get("chief"):
                self.assertIn(f'"type": "{feature["chief"]}"', catalogue, name)

    def test_every_page_and_table_exists(self):
        pages = {p["id"]: p for p in self.client.get("/api/settings").json()["pages"]}
        for name, feature in self.features.items():
            if not feature.get("page"):
                continue
            self.assertIn(feature["page"], pages, name)
            tables = {s["table"] for p in pages.values() for s in p.get("sections", [])}
            for table in [feature.get("table"), *feature.get("also_tables", [])]:
                if table:
                    self.assertIn(table, tables, name)

    def test_every_page_element_is_served(self):
        for name, feature in self.features.items():
            for file_name, needle in feature.get("ui", []):
                served = self.client.get(f"/static/{file_name}")
                self.assertEqual(served.status_code, 200, f"{name}: {file_name}")
                self.assertIn(needle, served.text, f"{name}: {needle!r} missing from {file_name}")

    def test_the_spec_lists_every_feature(self):
        spec = SPEC.read_text(encoding="utf-8")
        for name, feature in self.features.items():
            self.assertIn(feature["former"], spec, name)

    def test_the_former_rest_api_is_kept(self):
        # Check the public OpenAPI contract rather than router implementation details:
        # app.routes can omit method metadata for mounted/extended endpoints.
        published = self.app.openapi()["paths"]
        for method, path in FORMER_API:
            self.assertIn(path, published, path)
            self.assertIn(method.lower(), published[path], f"{method} {path}")
        for method, path in REMOVED_API:
            self.assertNotIn(method.lower(), published.get(path, {}), f"{method} {path}")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
