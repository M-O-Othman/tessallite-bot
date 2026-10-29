"""A job's worker is started by an SSH command that reads no login profile."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from tessallite_bot.coordinator import _start_command


class TestWorkerStart(unittest.TestCase):
    def test_the_machines_extra_folders_come_first_on_the_workers_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "worker.py").write_text(
                "import os\nopen('seen', 'w').write(os.environ['PATH'])\n", encoding="utf-8")
            machine = SimpleNamespace(python=sys.executable, worker_launch="setsid",
                                      path_prepend=("/opt/my tools/bin", "/home/me/.local/bin"))
            subprocess.run(["sh", "-c", _start_command(machine, str(folder), "unit")], check=True,
                           env={"PATH": "/usr/bin:/bin"}, capture_output=True, timeout=10)
            seen = folder / "seen"
            deadline = time.time() + 10
            while not (seen.is_file() and seen.read_text()) and time.time() < deadline:
                time.sleep(0.05)
            self.assertEqual(seen.read_text(), "/opt/my tools/bin:/home/me/.local/bin:/usr/bin:/bin")
