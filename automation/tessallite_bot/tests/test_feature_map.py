"""Every feature in web/feature_map.toml is reachable: its question, page, table or API route."""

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

PACKAGE = Path(__file__).resolve().parents[1]
MAP_FILE = PACKAGE / "web" / "feature_map.toml"

FORMER_API = [
    ("GET", "/api/system"), ("GET", "/api/agents"), ("GET", "/api/plans"), ("POST", "/api/plans"),
    ("POST", "/api/plans/preview"), ("GET", "/api/plans/{plan_id}"), ("POST", "/api/plans/{plan_id}/amend"),
    ("POST", "/api/plans/{plan_id}/stop"), ("POST", "/api/plans/{plan_id}/resume"),
    ("GET", "/api/plans/{plan_id}/logs"), ("GET", "/api/plans/{plan_id}/logs/stream"),
    ("GET", "/api/config"), ("PUT", "/api/config"), ("GET", "/api/config/backups"),
    ("POST", "/api/config/backups/restore"), ("POST", "/api/machines/test-all"),
    ("POST", "/api/machines/{machine_name}/test"),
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

    def test_every_question_reaches_its_status_answer(self):
        plan = f"T-{datetime.now(timezone.utc):%Y%m%d}-001"
        for name, feature in self.features.items():
            if not feature.get("ask"):
                continue
            message = feature["ask"].format(plan=plan, machine="localtest")
            intent, _ = classify(self.coordinator, message)
            self.assertEqual(intent, feature["intent"], f"{name}: {message!r}")

    def test_every_page_and_table_exists(self):
        pages = {p["id"]: p for p in self.client.get("/api/settings").json()["pages"]}
        for name, feature in self.features.items():
            if not feature.get("page"):
                continue
            self.assertIn(feature["page"], pages, name)
            tables = {s["table"] for p in pages.values() for s in p.get("sections", []) if s.get("table")}
            for table in [feature.get("table"), *feature.get("also_tables", [])]:
                if table:
                    self.assertIn(table, tables, name)

    def test_the_former_rest_api_is_kept(self):
        published = self.app.openapi()["paths"]
        for method, path in FORMER_API:
            self.assertIn(path, published, path)
            self.assertIn(method.lower(), published[path], f"{method} {path}")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
