"""The guided setup: setup-only first run, and on-demand edits that preserve everything else.

Its draft is the Setup page's form values by table (data/settings_pages.toml, page "setup")."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
import tomllib
import unittest
import unittest.mock
from pathlib import Path

from starlette.testclient import TestClient

from tessallite_bot import setup
from tessallite_bot.config import load_config
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.tests.test_web import build_test_config
from tessallite_bot.web.app import create_app
from tessallite_bot.web.setup_app import create_setup_app


class SetupCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="tessallite-bot-setup-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env_file = self.tmp / "secrets" / ".env"
        old = os.environ.get("TESSALLITE_BOT_ENV_FILE")
        os.environ["TESSALLITE_BOT_ENV_FILE"] = str(self.env_file)
        self.addCleanup(lambda: os.environ.__setitem__("TESSALLITE_BOT_ENV_FILE", old) if old else os.environ.pop("TESSALLITE_BOT_ENV_FILE", None))
        self.addCleanup(lambda: os.environ.pop(setup.TOKEN_ENV, None))
        self.checkout = self.tmp / "checkout"
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.checkout)], check=True)

    def draft(self, host: str = "127.0.0.1") -> dict:
        return {
            "repositories": {"demo": {"display_name": "Demo", "remote_url": "https://example.invalid/demo.git",
                                      "base_branch": "main", "protected_branches": ["main", "release-*"], "default": True}},
            "machines": {"workstation": {"local": True, "python": "python3", "agents": ["claude", "pi"],
                                         "checkouts": {"demo": str(self.checkout)}, "create_worktree": True,
                                         "worktree_root": str(self.tmp / "worktrees")}},
            "operators": {"atlas": {"display_name": "Atlas", "avatar": "compass", "machine": "workstation",
                                    "allowed_harnesses": ["claude", "pi"], "preferred_harness": "pi"}},
            "planner": {"agent": "pi"},
            "web": {"host": host, "port": 8123, "background_tick": True},
        }


class TestBootstrap(SetupCase):
    def setUp(self):
        super().setUp()
        self.config_path = self.tmp / "conf" / "config.toml"
        self.restarts = []
        self.client = TestClient(create_setup_app(self.config_path, "configuration file not found",
                                                  lambda: self.restarts.append(True)))

    def test_rehearsal_reads_a_local_snapshot_without_saving_or_dispatching(self):
        draft = self.draft()
        body = {"draft": draft, "project": "demo"}
        draft["machines"]["workstation"]["checkouts"]["demo"] = str(self.tmp / "missing")
        missing = self.client.post("/api/setup/check", json=body).json()
        self.assertTrue(missing["ok"])
        self.assertFalse(missing["rehearsal"]["ok"])
        self.assertIn("Git working tree", missing["rehearsal"]["checks"][0]["issues"][0])
        draft["machines"]["workstation"]["checkouts"]["demo"] = str(self.checkout)
        (self.checkout / "report.txt").write_text("sample")
        git = ["git", "-C", str(self.checkout)]
        subprocess.run([*git, "add", "report.txt"], check=True)
        subprocess.run([*git, "-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
                        "commit", "-qm", "sample"], check=True)
        subprocess.run([*git, "remote", "add", "origin", draft["repositories"]["demo"]["remote_url"]], check=True)
        with unittest.mock.patch("tessallite_bot.setup_rehearsal.shutil.which", return_value="/local/pi"):
            trial = self.client.post("/api/setup/check", json=body).json()["rehearsal"]
        self.assertTrue(trial["ok"], trial)
        self.assertEqual(trial["checks"][0]["entries"], 1)
        self.assertEqual(trial["checks"][0]["workers"][0]["name"], "Atlas")
        self.assertFalse(self.config_path.exists())
        self.assertFalse(self.restarts)
        self.assertFalse(self.client.post("/api/setup/check", json={**body, "routine": "unknown"}).json()["rehearsal"]["ok"])

    def test_setup_mode_serves_only_the_wizard(self):
        first = self.client.get("/", follow_redirects=False)
        self.assertIn(first.status_code, (302, 307))
        self.assertEqual(first.headers["location"], "/setup")
        self.assertEqual(self.client.get("/setup").status_code, 200)
        self.assertEqual(self.client.get("/api/plans").status_code, 503)
        self.assertEqual(self.client.post("/api/coordinator/tick").status_code, 503)
        state = self.client.get("/api/setup/state").json()
        self.assertEqual(state["mode"], "bootstrap")
        self.assertIn("pi", state["options"]["agents"])
        self.assertEqual([s["id"] for s in state["steps"]], ["project", "machines", "operators", "chief", "web"])

    def test_setup_mode_listens_on_this_machine_only(self):
        self.assertEqual(setup.bootstrap_host("0.0.0.0"), "127.0.0.1")
        self.assertEqual(setup.bootstrap_host("linuxOX"), "127.0.0.1")
        self.assertEqual(setup.bootstrap_host("127.0.0.1"), "127.0.0.1")

    def test_saving_writes_a_valid_first_configuration_and_a_protected_token(self):
        check = self.client.post("/api/setup/check", json={"draft": self.draft("0.0.0.0")}).json()
        self.assertTrue(check["ok"], check)
        self.assertIn("1 project(s)", check["summary"])
        resp = self.client.post("/api/setup/save", json={"draft": self.draft("0.0.0.0")})
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertTrue(resp.json()["token_created"])
        self.assertTrue(resp.json()["restarting"])
        # the file
        self.assertEqual(stat.S_IMODE(self.config_path.stat().st_mode), 0o600)
        data = tomllib.loads(self.config_path.read_text(encoding="utf-8"))
        self.assertEqual(sorted(data["machines"]), ["workstation"], "the example's machines are not copied")
        self.assertEqual(sorted(data["agents"]), ["claude", "pi"])
        self.assertNotIn("token", data["web"])
        self.assertEqual(data["web"]["token_env"], setup.TOKEN_ENV)
        # the token lives in the protected env file, outside the configuration
        self.assertEqual(stat.S_IMODE(self.env_file.stat().st_mode), 0o600)
        self.assertIn(setup.TOKEN_ENV + "=", self.env_file.read_text(encoding="utf-8"))
        config = load_config(self.config_path)
        self.assertEqual(config.operators["atlas"].preferred_harness, "pi")
        self.assertEqual(config.planner.agent, "pi")

    def test_single_provider_and_explicit_chief_fallback_on_first_setup(self):
        draft = self.draft()
        draft["machines"]["workstation"]["agents"] = ["pi"]
        draft["operators"]["atlas"]["allowed_harnesses"] = ["pi"]
        for fallbacks in ([], ["codex"]):
            if fallbacks:
                draft["planner"]["fallback_agents"] = fallbacks
            text = setup.build_text(None, draft, True)
            self.assertEqual(set(tomllib.loads(text)["agents"]), {"pi", *fallbacks})
            result = self.client.post("/api/setup/check", json={"draft": draft}).json()
            self.assertTrue(result["ok"], result)
            self.assertFalse(result["warnings"])
        draft["machines"]["workstation"]["checkouts"]["demo"] = str(self.tmp / "missing")
        check = self.client.post("/api/setup/check", json={"draft": draft}).json()
        self.assertTrue(check["ok"])
        self.assertIn("workstation: set the checkout for demo", check["warnings"][0])
        self.assertFalse(self.config_path.exists())

    def test_an_incomplete_draft_is_refused_and_nothing_is_written(self):
        draft = self.draft()
        draft["operators"]["atlas"]["allowed_harnesses"] = ["codex"]
        resp = self.client.post("/api/setup/save", json={"draft": draft})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("does not have", resp.json()["detail"])
        self.assertFalse(self.config_path.exists())

    def test_a_value_no_step_shows_is_refused(self):
        draft = self.draft()
        draft["machines"]["workstation"]["max_jobs"] = 2   # set under Limits and pacing, not here
        resp = self.client.post("/api/setup/save", json={"draft": draft})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("does not set max_jobs", resp.json()["detail"])
        draft = self.draft()
        draft["aliases"] = {"one": "workstation"}
        self.assertIn("does not set [aliases]", self.client.post("/api/setup/save", json={"draft": draft}).json()["detail"])
        self.assertFalse(self.config_path.exists())


class TestOnDemand(SetupCase):
    def setUp(self):
        super().setUp()
        config = build_test_config(self.tmp)
        config.source.write_text("# owner's note\n" + config.source.read_text(encoding="utf-8"), encoding="utf-8")
        self.coordinator = Coordinator(load_config(config.source))
        self.addCleanup(self.coordinator.close)
        self.client = TestClient(create_app(self.coordinator.config, self.coordinator))

    def test_the_wizard_starts_from_the_current_configuration(self):
        state = self.client.get("/api/setup/state").json()
        self.assertEqual(state["mode"], "configured")
        self.assertEqual(list(state["draft"]["machines"]), ["localtest"])
        self.assertEqual(state["draft"]["planner"]["agent"], "fakeplanner")

    def test_saving_adds_and_never_removes_and_keeps_plans(self):
        plan, _ = self.coordinator.create_plan("list issues")
        draft = {
            "repositories": {"demo": {"display_name": "Demo", "remote_url": "https://example.invalid/test.git",
                                      "protected_branches": ["main"], "default": True}},
            "machines": {},
            "operators": {"mira": {"display_name": "Mira", "avatar": "prism", "machine": "localtest"}},
            "web": {"host": "127.0.0.1"},
        }
        base = self.client.get("/api/setup/state").json()["draft"]
        resp = self.client.post("/api/setup/save", json={"draft": draft, "base": base})
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertFalse(resp.json()["restarting"])
        text = self.coordinator.config.source.read_text(encoding="utf-8")
        self.assertIn("# owner's note", text)
        self.assertIn("[machines.localtest]", text, "a machine the draft does not mention is kept")
        self.assertIn("mira", self.coordinator.config.operators)
        self.assertEqual(self.coordinator.config.repositories["demo"].label, "Demo")
        self.assertIsNotNone(self.coordinator.plan(plan.id), "plans are untouched")

    def test_two_simultaneous_validations_cannot_overwrite_each_other(self):
        base = self.client.get("/api/setup/state").json()["draft"]
        ready = threading.Barrier(2)
        validate = setup.check

        def checked(*args, **kwargs):
            result = validate(*args, **kwargs)
            ready.wait(timeout=10)
            return result

        def save(name):
            draft = {"operators": {name: {"display_name": name, "avatar": "prism", "machine": "localtest"}}}
            return self.client.post("/api/setup/save", json={"draft": draft, "base": base}).status_code

        with unittest.mock.patch.object(setup, "check", checked), ThreadPoolExecutor(2) as pool:
            codes = list(pool.map(save, ["first", "second"]))
        self.assertCountEqual(codes, [200, 409])
        self.assertEqual(len({"first", "second"}.intersection(self.coordinator.config.operators)), 1)

    def test_a_draft_made_from_older_settings_is_refused(self):
        # 12 Dec 2026: a draft kept in the browser for three weeks was saved over newer settings
        # and put the older values back
        bot = {"avatar": "prism", "machine": "localtest"}
        base = self.client.get("/api/setup/state").json()["draft"]
        newer = {"operators": {"mira": {**bot, "display_name": "Mira"}}}
        self.assertEqual(self.client.post("/api/setup/save", json={"draft": newer, "base": base}).status_code, 200)
        saved = self.coordinator.config.source.read_text(encoding="utf-8")
        older = {"operators": {"mira": {**bot, "display_name": "Old name"}}}
        for body in ({"draft": older, "base": base}, {"draft": older}):
            check = self.client.post("/api/setup/check", json=body).json()
            self.assertFalse(check["ok"])
            self.assertIn("changed since", check["error"])
            resp = self.client.post("/api/setup/save", json=body)
            self.assertEqual(resp.status_code, 409, resp.text)
        self.assertEqual(self.coordinator.config.source.read_text(encoding="utf-8"), saved, "nothing is written")
        # starting over from the current settings saves
        fresh = self.client.get("/api/setup/state").json()["draft"]
        self.assertEqual(self.client.post("/api/setup/save", json={"draft": older, "base": fresh}).status_code, 200)
        self.assertEqual(self.coordinator.config.operators["mira"].display_name, "Old name")

    def test_the_machine_test_is_light_and_reports_harnesses(self):
        result = setup.test_machine({"local": True, "python": "python3", "checkouts": {"demo": str(self.checkout)}},
                                    {"shell": "sh", "missing": "definitely-not-installed-xyz"})
        self.assertTrue(result["ok"])
        self.assertEqual(result["harnesses"], {"shell": True, "missing": False})
        self.assertIn("python: Python 3", result["output"])
        # from the Machines form: its text is read as a save reads it
        form = {"id": "localtest", "local": True, "python": "python3", "checkouts": f"demo = {self.checkout}"}
        result = self.client.post("/api/setup/test-machine", json={"machine": form}).json()
        self.assertTrue(result["ok"], result)
        self.assertIn("checkout demo:", result["output"])



class TestShippedConfigurations(unittest.TestCase):
    def test_every_shipped_configuration_loads_with_this_code(self):
        # a deployment template that no longer loads breaks a fresh install only, long after the
        # change that made it invalid; the example and every deploy/*/config.template.toml load here
        package = Path(load_config.__code__.co_filename).parent
        shipped = [package / "config.example.toml",
                   *sorted((package.parents[1] / "deploy").glob("*/config.template.toml"))]
        self.assertGreater(len(shipped), 1, "no deployment template found")
        for path in shipped:
            with self.subTest(path=path.name), unittest.mock.patch.dict(
                    os.environ, {"TESSALLITE_BOT_WEB_TOKEN": "test-token"}):
                config = load_config(path)
                self.assertTrue(config.scenarios or config.repositories, path)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
