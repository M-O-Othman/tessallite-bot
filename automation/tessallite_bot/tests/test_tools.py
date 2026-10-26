"""Reusable Tool contracts and safe ZIP artifacts."""
from __future__ import annotations

import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from starlette.testclient import TestClient

from tessallite_bot.config import load_config
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.models import ConfigError
from tessallite_bot.tests.test_web import build_test_config, write_executable
from tessallite_bot.tool_registry import check_parameters, parameter_prompt, parse_tools, starter_tools
from tessallite_bot.web.app import create_app


class TestToolContracts(unittest.TestCase):
    def test_gpt_and_zip_use_the_same_generic_manifest(self):
        registry = parse_tools(starter_tools())
        self.assertEqual(set(registry), {"gpt_review", "zip"})
        self.assertEqual(registry["zip"].adapter, "archive_zip")
        self.assertEqual(registry["gpt_review"].adapter, "gpt_bridge")
        self.assertFalse(registry["zip"].enabled)
        zip_tool = registry["zip"]
        params = {"sources": ["README.md"], "archive_name": "bundle.zip"}
        self.assertEqual(check_parameters(zip_tool, params), params)
        for invalid in (
            {"sources": ["README.md"]},
            {**params, "undocumented": "not permitted"},
            {"sources": "README.md", "archive_name": "bundle.zip"},
        ):
            with self.assertRaises(ConfigError):
                check_parameters(zip_tool, invalid)
        prompt = parameter_prompt(zip_tool, "Compress README.md", {"project": "default"})
        self.assertIn("Return exactly one JSON object", prompt)
        self.assertIn("sources", prompt)

    def test_unknown_parameter_types_are_rejected(self):
        template = starter_tools()["zip"]
        template["parameters"]["archive_name"]["type"] = "executable"
        with self.assertRaises(ConfigError):
            parse_tools({"zip": template})


class ToolApiCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bot-tools-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        config = build_test_config(self.tmp)
        self.coordinator = Coordinator(load_config(config.source))
        self.addCleanup(self.coordinator.close)
        self.client = TestClient(create_app(self.coordinator.config, self.coordinator))

    def register(self, name: str, enabled=True):
        payload = {**starter_tools()[name], "enabled": enabled}
        res = self.client.put("/api/tools/" + name, json=payload)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["tool"]


class TestToolAPI(ToolApiCase):
    def test_scenario_picker_can_read_registered_catalog(self):
        self.register("gpt_review")
        data = self.client.get("/api/scenarios").json()
        self.assertEqual(data["tools"][0]["id"], "gpt_review")
        self.assertIn("toolCatalogPanel", self.client.get("/automation").text)
        # the routine editor offers the outcomes the review tool really reports
        tool = data["catalogue"]["tools"][0]
        self.assertEqual((tool["id"], tool["outcomes"]), ("gpt_review", ["reported", "failed"]))
        self.assertEqual(self.client.get("/api/tools").json()["tools"][0]["adapter"], "gpt_bridge")

    def test_saving_a_tool_keeps_the_harness_the_form_does_not_send(self):
        payload = {**starter_tools()["gpt_review"], "enabled": True, "agent": "fakeagent"}
        self.assertEqual(self.client.put("/api/tools/gpt_review", json=payload).status_code, 200)
        payload.pop("agent")
        payload["enabled"] = False   # the tool editor sends no agent
        tool = self.client.put("/api/tools/gpt_review", json=payload).json()["tool"]
        self.assertEqual((tool["agent"], tool["enabled"]), ("fakeagent", False))

    def test_disabled_tool_does_not_execute(self):
        self.register("zip", enabled=False)
        res = self.client.post("/api/tools/zip/execute", json={
            "project": "default",
            "parameters": {"sources": ["README.md"], "archive_name": "x.zip"}})
        self.assertEqual(res.status_code, 403)

    def test_gpt_adapter_refuses_direct_execution_outside_a_scenario(self):
        self.register("gpt_review")
        res = self.client.post("/api/tools/gpt_review/execute", json={
            "project": "default", "parameters": {
                "repository": "default", "branch": "main",
                "base_sha": "a"*40, "head_sha": "b"*40}})
        self.assertEqual(res.status_code, 409)
        self.assertIn("only as a scenario step", res.text)

    def test_chief_of_staff_proposes_inputs_without_executing_zip(self):
        self.register("zip")
        write_executable(self.tmp / "fakeplanner",
                         '#!/usr/bin/env python3\n'
                         'import json\n'
                         'print(json.dumps({"sources": ["README.md"], "archive_name": "handoff.zip"}))\n')
        res = self.client.post("/api/tools/zip/parameters", json={
            "task": "Compress README.md into handoff.zip",
            "project": "default", "context": {"requested_by": "Chief of Staff"}})
        self.assertEqual(res.status_code, 200, res.text)
        proposal = res.json()
        self.assertEqual(proposal["parameters"]["archive_name"], "handoff.zip")
        self.assertFalse(proposal["executed"])
        self.assertFalse((self.tmp / "state" / "tool-artifacts").exists())

    def test_zip_executes_from_local_checkout_without_writing_to_it(self):
        self.register("zip")
        checkout = self.tmp / "checkout"
        (checkout / "README.md").write_text("safe example", encoding="utf-8")
        (checkout / "src").mkdir()
        (checkout / "src" / "app.py").write_text("print(42)\n", encoding="utf-8")
        res = self.client.post("/api/tools/zip/execute", json={
            "project": "default",
            "parameters": {"sources": ["README.md", "src/app.py"], "archive_name": "bundle.zip"}})
        self.assertEqual(res.status_code, 200, res.text)
        artifact = Path(res.json()["archive_path"])
        self.assertTrue(artifact.is_relative_to(self.tmp / "state" / "tool-artifacts"))
        with zipfile.ZipFile(artifact) as z:
            self.assertEqual(z.namelist(), ["README.md", "src/app.py"])
            self.assertEqual(z.read("src/app.py"), b"print(42)\n")
        self.assertEqual((checkout / "README.md").read_text(), "safe example")

    def test_zip_rejects_paths_outside_checkout(self):
        self.register("zip")
        checkout = self.tmp / "checkout"
        (checkout / "README.md").write_text("safe example", encoding="utf-8")
        other = self.tmp / "elsewhere"
        other.write_text("private example", encoding="utf-8")
        (checkout / "link").symlink_to(other)
        for entry in ("../elsewhere", str(other), "link"):
            res = self.client.post("/api/tools/zip/execute", json={
                "project": "default",
                "parameters": {"sources": [entry], "archive_name": "example.zip"}})
            self.assertEqual(res.status_code, 400, (entry, res.text))


if __name__ == "__main__":
    unittest.main()
