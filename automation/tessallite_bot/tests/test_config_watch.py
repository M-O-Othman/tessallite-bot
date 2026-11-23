"""A configuration file changed outside the service is read before the next action."""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from starlette.testclient import TestClient

from tessallite_bot import config_store, config_watch, conversation, scheduler
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.loop_driver import LoopDriver
from tessallite_bot.tests.test_web import build_test_config
from tessallite_bot.web import chief_actions
from tessallite_bot.web.app import create_app


class TestConfigReload(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="tessallite-bot-reload-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.coordinator = Coordinator(build_test_config(self.tmp))
        self.addCleanup(self.coordinator.close)
        self.source = self.coordinator.config.source

    def _edit(self, old: str, new: str) -> None:
        text = self.source.read_text(encoding="utf-8")
        self.assertIn(old, text)
        self.source.write_text(text.replace(old, new, 1), encoding="utf-8")
        stamp = self.source.stat().st_mtime_ns + 2_000_000_000   # a different time, whatever the clock
        os.utime(self.source, ns=(stamp, stamp))

    def _kinds(self) -> list[str]:
        return [r[0] for r in self.coordinator.db.execute("SELECT kind FROM events ORDER BY id")]

    def test_a_change_made_outside_the_service_applies_on_the_next_pass(self):
        self.assertEqual(config_watch.refresh(self.coordinator), "unchanged")
        self._edit("timeout_seconds = 30", "timeout_seconds = 31")
        # the watch starts a thread of its own that would outlive this test's database
        with unittest.mock.patch.object(scheduler.watch, "maybe_start"):
            scheduler.run_pass(self.coordinator, LoopDriver(self.coordinator))
        self.assertEqual(self.coordinator.config.planner.timeout_seconds, 31)
        self.assertIn("config_reloaded", self._kinds())
        self.assertEqual(config_watch.refresh(self.coordinator), "unchanged")

    def test_an_invalid_file_keeps_the_running_settings_and_is_reported_once(self):
        running = self.coordinator.config
        self._edit("[web]", "[web\n")
        self.assertTrue(config_watch.refresh(self.coordinator).startswith("invalid"))
        self.assertTrue(config_watch.refresh(self.coordinator).startswith("invalid"))
        self.assertIs(self.coordinator.config, running)
        self.assertEqual(self._kinds().count("config_reload_failed"), 1)

    def test_the_chief_reloads_on_request_and_says_why_an_invalid_file_was_kept(self):
        self._edit("timeout_seconds = 30", "timeout_seconds = 32")
        chief_actions.apply(self.coordinator, None, [{"type": "reload_settings"}], "")
        self.assertEqual(self.coordinator.config.planner.timeout_seconds, 32)
        self._edit("[web]", "[web\n")
        chief_actions.apply(self.coordinator, None, [{"type": "reload_settings"}], "")
        said = [e["text"] for e in conversation.entries(self.coordinator.db, None)]
        self.assertIn("kept the settings in use", said[-1])
        self.assertEqual(self.coordinator.config.planner.timeout_seconds, 32)


class TestIgnoredSections(unittest.TestCase):
    setUp = TestConfigReload.setUp
    _edit = TestConfigReload._edit

    def test_a_section_the_program_does_not_read_is_listed_on_the_settings_page(self):
        client = TestClient(create_app(self.coordinator.config, self.coordinator))
        self.assertEqual(client.get("/api/settings").json()["ignored_sections"], [])
        self._edit("[web]", '[gpt]\ncommand = "old-bridge"\n\n[web]')
        config_watch.refresh(self.coordinator)
        self.assertEqual(self.coordinator.config.ignored_sections, ("gpt",))
        self.assertEqual(client.get("/api/settings").json()["ignored_sections"], ["gpt"])


class TestBackupMirror(unittest.TestCase):
    setUp = TestConfigReload.setUp
    _edit = TestConfigReload._edit

    def test_every_save_and_every_reload_reaches_the_second_folder(self):
        mirror = self.tmp / "host-copy"
        self._edit("[paths]\n", f'[paths]\nconfig_backup_mirror = "{mirror}"\n')
        self.assertEqual(config_watch.refresh(self.coordinator), "reloaded")
        current = mirror / config_store.MIRROR_CURRENT
        self.assertEqual(current.read_text(), self.source.read_text(), "the settings in use after a reload")
        text = self.source.read_text().replace("timeout_seconds = 30", "timeout_seconds = 33", 1)
        saved = config_store.save_text(self.coordinator, text, label="mirror-test")
        backup = Path(saved["backup"])
        self.assertEqual((mirror / "backups" / backup.name).read_text(), backup.read_text())
        self.assertIn("timeout_seconds = 33", current.read_text())
        self.assertEqual(current.stat().st_mode & 0o777, 0o600)

    def test_merges_are_worked_in_the_merge_folder_when_one_is_set(self):
        # 22 Nov 2026: merges under the state folder ran their full gate on the slower Deploy
        # machine, because the test queue copies only folders under its shared root to cleo
        paths = self.coordinator.config.paths
        self.assertEqual(paths.merges, paths.local_work_dir / "merges")
        folder = self.tmp / "shared" / "work" / "Elkabeer" / "merges"
        self._edit("[paths]\n", f'[paths]\nmerge_work_dir = "{folder}"\n')
        self.assertEqual(config_watch.refresh(self.coordinator), "reloaded")
        self.assertEqual(self.coordinator.config.paths.merges, folder)

    def test_without_a_second_folder_nothing_is_copied(self):
        self.assertIsNone(self.coordinator.config.paths.config_backup_mirror)
        self.assertIsNone(config_store.mirror(self.coordinator.config))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
