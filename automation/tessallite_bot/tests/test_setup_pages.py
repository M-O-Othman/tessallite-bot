"""The Setup page's areas: each field defined once, edit-only sections, the review harnesses kept
apart, and the limits table writing every value in its own table in one save."""
from __future__ import annotations

import tomllib
from pathlib import Path

from tessallite_bot.config import ConfigError, load_config
from tessallite_bot.config_store import replace_table
from tessallite_bot.tests.test_settings_api import SettingsCase


class TestAreasAndFieldOwnership(SettingsCase):
    def test_every_page_is_in_an_area_and_each_field_is_defined_once(self):
        data = self.client.get("/api/settings").json()
        areas = data["areas"]["order"]
        self.assertEqual({p["area"] for p in data["pages"]} - set(areas), set())
        owners: dict[tuple[str, str], str] = {}
        for page in data["pages"]:
            for section in page.get("sections", []):
                if section.get("same_fields_as"):
                    continue   # shows another page's fields for other entries of the table
                for field in section.get("fields", []):
                    key = (section["table"], field["key"])
                    self.assertNotIn(key, owners, f"{key} is on {owners.get(key)} and {page['id']}")
                    owners[key] = page["id"]
        self.assertNotIn("git", {s.get("table") for p in data["pages"] for s in p.get("sections", [])})

    def test_a_table_shown_in_two_sections_saves_the_fields_of_both(self):
        # display_name is on Solution, Projects; review_by on Review browser
        resp = self.client.put("/api/settings/repositories/default",
                               json={"values": {"display_name": "Demo", "review_by": "diff"}})
        self.assertEqual(resp.status_code, 200, resp.text)
        repo = tomllib.loads(self.text())["repositories"]["default"]
        self.assertEqual((repo["display_name"], repo["review_by"]), ("Demo", "diff"))

    def test_an_edit_only_section_cannot_create_an_entry(self):
        before = self.text()
        resp = self.client.put("/api/settings/tools/invented", json={"values": {"agent": "fakeagent"}})
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(self.text(), before)

    def test_review_harnesses_are_kept_apart_from_the_coding_harnesses(self):
        text = self.text()
        harness = tomllib.loads(text)["agents"]["fakeagent"]   # the fallback reviewer, as a copy
        self.config.source.write_text(replace_table(text, ("agents", "codex_review"), harness), encoding="utf-8")
        self.coordinator.config = load_config(self.config.source)
        options = self.client.get("/api/settings").json()["options"]
        self.assertIn("codex_review", options["review_agents"], "the page's listed fallback reviewer")
        self.assertNotIn("codex_review", options["coding_agents"])
        self.assertIn("fakeagent", options["coding_agents"])


class TestLimitsTable(SettingsCase):
    def test_the_table_lists_each_entry_and_the_fixed_limits(self):
        rows = self.client.get("/api/settings/limits").json()["rows"]
        self.assertIn(("machines", "localtest", "max_jobs"), {(r.get("table"), r.get("name"), r.get("key")) for r in rows})
        self.assertTrue(any("fixed" in r for r in rows))
        watch = next(r for r in rows if r.get("table") == "watch" and r["key"] == "failures_to_report")
        self.assertEqual(watch["default"], 1, "the default comes from data/watch.toml")

    def test_changes_are_written_in_their_own_tables_in_one_save(self):
        resp = self.client.put("/api/settings/limits", json={"changes": [
            {"table": "machines", "name": "localtest", "key": "max_jobs", "value": "2"},
            {"table": "watch", "key": "failures_to_report", "value": "3"},
            {"table": "chief", "key": "watch_interval_minutes", "value": "15"},
        ]})
        self.assertEqual(resp.status_code, 200, resp.text)
        config = self.coordinator.config
        self.assertEqual(config.machine("localtest").max_jobs, 2)
        self.assertEqual(config.watch, {"failures_to_report": 3})
        self.assertEqual(config.chief.watch_interval_minutes, 15)
        self.assertTrue(Path(resp.json()["backup"]).is_file(), "one backup for the whole save")
        cleared = self.client.put("/api/settings/limits", json={"changes": [
            {"table": "machines", "name": "localtest", "key": "max_jobs", "value": ""}]})
        self.assertEqual(cleared.status_code, 200, cleared.text)
        self.assertNotIn("max_jobs", tomllib.loads(self.text())["machines"]["localtest"], "empty: the default")

    def test_a_key_that_is_not_a_limit_is_refused_and_nothing_changes(self):
        before = self.text()
        resp = self.client.put("/api/settings/limits", json={"changes": [
            {"table": "machines", "name": "localtest", "key": "max_jobs", "value": "2"},
            {"table": "machines", "name": "localtest", "key": "python", "value": "python9"}]})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("is not a limit", resp.json()["detail"])
        self.assertEqual(self.text(), before)


class TestWatchSection(SettingsCase):
    def test_the_watch_section_accepts_only_its_limits(self):
        text = self.text()
        self.config.source.write_text(text + "\n[watch]\nfailures_to_report = 2\n", encoding="utf-8")
        self.assertEqual(load_config(self.config.source).watch, {"failures_to_report": 2})
        for bad in ("unknown_limit = 1", "failures_to_report = 0", "paused_after_minutes = -1"):
            self.config.source.write_text(text + f"\n[watch]\n{bad}\n", encoding="utf-8")
            with self.assertRaises(ConfigError, msg=bad):
                load_config(self.config.source)
