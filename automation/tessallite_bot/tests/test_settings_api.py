"""Configuration pages: file-backed, validated, comments kept, secrets never returned."""

from __future__ import annotations

import os
import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path

from starlette.testclient import TestClient

from tessallite_bot.config import ConfigError, load_config
from tessallite_bot.config_store import replace_table, split_blocks
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.tests.test_web import build_test_config
from tessallite_bot.web.app import create_app

PLAN = {
    "text": "Run the tests in read mode and report failures.",
    "repository": "default",
    "branch_rule": "none",
    "machines": ["localtest"],
    "stop_on": ["FAILED"],
    "notify": ["none"],
    "approve_before": ["none"],
}


class SettingsCase(unittest.TestCase):
    token = None

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="tessallite-bot-settings-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.config = build_test_config(self.tmp, token=self.token)
        source = self.config.source
        source.write_text("# owner's note at the top\n" + source.read_text(encoding="utf-8")
                          .replace("[machines.localtest]", "# the only test machine\n[machines.localtest]"),
                          encoding="utf-8")
        self.config = load_config(source)
        self.coordinator = Coordinator(self.config)
        self.addCleanup(self.coordinator.close)
        self.client = TestClient(create_app(self.config, self.coordinator))
        self.headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}

    def text(self) -> str:
        return self.config.source.read_text(encoding="utf-8")


class TestPagesReadAndWriteTheFile(SettingsCase):
    def test_every_page_subject_is_present(self):
        pages = {p["id"] for p in self.client.get("/api/settings").json()["pages"]}
        for page in ("machines", "agents", "repositories", "plans", "schedules", "notifications", "general", "advanced"):
            self.assertIn(page, pages)

    def test_saving_one_table_keeps_the_rest_of_the_file_and_its_comments(self):
        before = self.text()
        resp = self.client.put("/api/settings/machines/localtest",
                               json={"values": {"capabilities": "gpu\nexcel", "python": "python3.12"}})
        self.assertEqual(resp.status_code, 200, resp.text)
        after = self.text()
        self.assertIn("# owner's note at the top", after)
        self.assertIn("# the only test machine", after)
        machine = tomllib.loads(after)["machines"]["localtest"]
        self.assertEqual(machine["capabilities"], ["gpu", "excel"])
        self.assertEqual(machine["python"], "python3.12")
        self.assertEqual(machine["agents"], ["fakeagent"], "keys the form did not send are kept")
        self.assertEqual(self.coordinator.config.machine("localtest").python, "python3.12", "the new file is in force")
        self.assertTrue(Path(resp.json()["backup"]).read_text(encoding="utf-8") == before)

    def test_a_rejected_save_changes_nothing(self):
        before = self.text()
        resp = self.client.put("/api/settings/machines/remote", json={"values": {"ssh": "10.1.2.3", "enabled": True}})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("host name", resp.json()["detail"])
        resp = self.client.put("/api/settings/planner", json={"values": {"agent": "not-an-agent"}})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(self.text(), before)

    def test_an_incomplete_saved_plan_is_refused_with_the_reasons(self):
        resp = self.client.put("/api/settings/plans/nightly", json={"values": {"text": "Run the tests."}})
        self.assertEqual(resp.status_code, 400)
        fields = {i["field"] for i in resp.json()["detail"]["issues"]}
        self.assertTrue({"repository", "branch_rule", "machines", "stop_conditions"} <= fields)
        self.assertNotIn("[plans.nightly]", self.text())

    def test_a_complete_plan_and_its_schedule_are_saved(self):
        self.assertEqual(self.client.put("/api/settings/plans/nightly", json={"values": PLAN}).status_code, 200)
        resp = self.client.put("/api/settings/schedules/nightly",
                               json={"values": {"plan": "nightly", "daily_at": "02:00", "enabled": True}})
        self.assertEqual(resp.status_code, 200, resp.text)
        data = tomllib.loads(self.text())
        self.assertEqual(data["plans"]["nightly"]["text"], PLAN["text"])
        self.assertEqual(data["schedules"]["nightly"]["daily_at"], "02:00")
        rows = self.client.get("/api/schedules").json()
        self.assertEqual(rows[0]["plan"], "nightly")
        self.assertIsNotNone(rows[0]["next_run_utc"])

    def test_a_multi_line_text_round_trips(self):
        text = 'Line one with "quotes" and a back\\slash.\nLine two """ ends here.\n'
        self.client.put("/api/settings/plans/nightly", json={"values": {**PLAN, "text": text}})
        self.assertEqual(tomllib.loads(self.text())["plans"]["nightly"]["text"], text)

    def test_deleting_an_entry_that_others_depend_on_is_refused(self):
        self.client.put("/api/settings/plans/nightly", json={"values": PLAN})
        self.client.put("/api/settings/schedules/nightly", json={"values": {"plan": "nightly", "every": "1d"}})
        resp = self.client.delete("/api/settings/plans/nightly")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("nightly", self.text())

    def test_a_key_the_page_cannot_write_is_refused_not_ignored(self):
        before = self.text()
        resp = self.client.put("/api/settings/repositories/default", json={"values": {"no_such_key": "x"}})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("no_such_key", resp.json()["detail"])
        self.assertEqual(self.text(), before)
        resp = self.client.put("/api/settings/repositories/default",
                               json={"values": {"instructions": "Run the unit tests before pushing."}})
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(self.coordinator.config.repository("default").instructions,
                         "Run the unit tests before pushing.")

    def test_table_splitting_respects_multi_line_strings(self):
        text = '[a]\nx = """\n[not.a.table]\n"""\n[b]\ny = 1\n'
        self.assertEqual([b.path for b in split_blocks(text)], [None, ("a",), ("b",)])
        replaced = replace_table(text, ("a",), {"x": "new"})
        self.assertEqual(tomllib.loads(replaced), {"a": {"x": "new"}, "b": {"y": 1}})


class TestSecrets(SettingsCase):
    token = "page-test-token"

    def test_the_token_is_never_returned(self):
        settings = self.client.get("/api/settings", headers=self.headers).json()
        self.assertEqual(settings["values"]["web"]["token"], "")
        self.assertTrue(settings["values"]["web"]["token__set"])
        parsed = self.client.get("/api/config", headers=self.headers).json()["parsed"]["web"]
        self.assertNotIn("token", parsed)
        self.assertTrue(parsed["token_set"])

    def test_an_empty_secret_field_keeps_the_stored_token(self):
        resp = self.client.put("/api/settings/web", headers=self.headers, json={"values": {"token": "", "port": "8124"}})
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(tomllib.loads(self.text())["web"]["token"], self.token)

    def test_the_token_can_come_from_the_environment(self):
        source = self.config.source
        text = self.text().replace(f'token = "{self.token}"', 'token_env = "TESSALLITE_BOT_TEST_TOKEN"')
        source.write_text(text, encoding="utf-8")
        os.environ.pop("TESSALLITE_BOT_TEST_TOKEN", None)
        with self.assertRaises(ConfigError):
            load_config(source)
        os.environ["TESSALLITE_BOT_TEST_TOKEN"] = "from-env"
        self.addCleanup(os.environ.pop, "TESSALLITE_BOT_TEST_TOKEN", None)
        self.assertEqual(load_config(source).web.token, "from-env")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
