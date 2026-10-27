"""The service refuses unsafe exposure; remote targets are names; one scheduler pass."""
from __future__ import annotations

import logging
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tessallite_bot import scheduler
from tessallite_bot.config import load_config
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.models import ConfigError
from tessallite_bot.tests.test_web import build_test_config
from tessallite_bot.web import server


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="tb-safety-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def config_with(self, extra: str = "", token: str | None = None):
        cfg = build_test_config(self.tmp, token=token)
        if extra:
            cfg.source.write_text(cfg.source.read_text(encoding="utf-8") + extra, encoding="utf-8")
            cfg = load_config(cfg.source)
        return cfg


class TestExposure(Case):
    def test_network_bind_without_a_token_is_refused(self):
        cfg = self.config_with()
        with mock.patch.object(server.uvicorn.Server, "run") as run:
            with self.assertRaises(SystemExit) as stop:
                server.run_web_server(cfg, host="0.0.0.0")
            run.assert_not_called()
        self.assertIn("token", str(stop.exception))

    def test_loopback_without_a_token_and_network_with_one_are_served(self):
        # served through uvicorn.Server, so a clean restart can end it from inside (service_state)
        with mock.patch.object(server.uvicorn.Server, "run") as run:
            server.run_web_server(self.config_with(), host="127.0.0.1")
            server.run_web_server(self.config_with(token="t-123"), host="0.0.0.0")
        self.assertEqual(run.call_count, 2)

    def test_access_log_never_shows_the_token(self):
        record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s "%s"', (
            "1.2.3.4", "GET /api/plans/T/logs/stream?token=s3cret&job=J1 HTTP/1.1"), None)
        server.RedactToken().filter(record)
        text = record.getMessage()
        self.assertNotIn("s3cret", text)
        self.assertIn("job=J1", text)


class TestRemoteTargets(Case):
    MACHINE = """
[machines.remote1]
enabled = true
ssh = "{ssh}"
repo = "/srv/checkout"
agents = ["fakeagent"]
"""

    def test_a_target_that_looks_like_an_option_is_rejected(self):
        for bad in ("-oProxyCommand=touch x", "host name", "host;rm"):
            with self.subTest(bad=bad), self.assertRaises(ConfigError):
                self.config_with(self.MACHINE.format(ssh=bad))

    def test_ssh_ends_options_before_the_target(self):
        cfg = self.config_with(self.MACHINE.format(ssh="builder.lan"))
        coordinator = Coordinator(cfg)
        self.addCleanup(coordinator.close)
        argv = coordinator._ssh_argv(cfg.machines["remote1"], "true")
        self.assertEqual(argv[-3:-1], ["--", "builder.lan"])


class TestSchedulerPass(Case):
    def test_one_pass_runs_jobs_routines_and_narration_even_if_one_fails(self):
        calls = []
        coordinator = mock.Mock()
        coordinator.tick.side_effect = lambda: calls.append("jobs") or 1 / 0
        loop = mock.Mock()
        loop.tick.side_effect = lambda: calls.append("routines")
        with mock.patch.object(scheduler.narrator, "narrate",
                               side_effect=lambda c: calls.append("narration")):
            scheduler.run_pass(coordinator, loop)
        self.assertEqual(calls, ["jobs", "routines", "narration"])

    def test_watch_once_uses_the_shared_pass(self):
        from tessallite_bot import cli
        cfg = self.config_with()
        with mock.patch.object(scheduler, "run_pass") as run_pass:
            self.assertEqual(cli.main(["--config", str(cfg.source), "watch", "--once"]), 0)
        run_pass.assert_called_once()


class TestContentFiles(Case):
    def test_a_content_file_is_read_again_only_when_it_changes(self):
        import os
        from tessallite_bot.content import load_toml
        path = self.tmp / "words.toml"
        path.write_text('greeting = "hello"\n', encoding="utf-8")
        first = load_toml(path)
        first["greeting"] = "changed by a caller"
        self.assertEqual(load_toml(path)["greeting"], "hello", "callers get their own copy")
        path.write_text('greeting = "welcome"\n', encoding="utf-8")
        stat = path.stat()
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
        self.assertEqual(load_toml(path)["greeting"], "welcome")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
