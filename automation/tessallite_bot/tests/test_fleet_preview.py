"""Local deployment fixture checks. No setup script is executed."""
import json
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

from tessallite_bot.config_store import replace_table


class TestFleetPreview(unittest.TestCase):
    def test_unchanged_inventory_and_one_additional_worker(self):
        deploy = Path(__file__).resolve().parents[3] / "deploy"
        folder = deploy / "oracle-vm1"
        command = [sys.executable, str(deploy / "fleet_preview.py"), str(folder)]
        before = json.loads(subprocess.check_output(command))
        self.assertTrue(before["workers"])
        self.assertFalse(any(before[k] for k in before if k != "workers"))
        source = (folder / "config.template.toml").read_text()
        data = tomllib.loads(source)
        name = before["workers"][0]
        machine = json.loads(json.dumps(data["machines"][name]).replace(data["operators"][name]["display_name"], "Extra"))
        bot = data["operators"][name]
        text = replace_table(source, ("aliases",), {**data["aliases"], "extra": "extra"})
        text = replace_table(text, ("machines", "extra"), {**machine, "ssh": "extra"})
        text = replace_table(text, ("operators", "extra"), {**bot, "machine": "extra", "display_name": "Extra"})
        with tempfile.TemporaryDirectory() as temp:
            candidate = Path(temp) / "candidate.toml"
            candidate.write_text(text)
            result = json.loads(subprocess.check_output([*command, "--candidate", str(candidate)]))
            self.assertEqual(result["provision"], ["extra"])
            self.assertEqual(result["update"], [])
            self.assertEqual(result["absent_from_candidate"], [])
            self.assertEqual(result["reference_changes"], {
                file: {"add": ["extra"], "remove": []} for file in ("setup.sh", "ssh-team.conf")})
            self.assertEqual(candidate.read_text(), text)
