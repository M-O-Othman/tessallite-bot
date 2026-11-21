"""VM 1's test infrastructure on the fleet board: infra-note records, the board's reading of them."""
from __future__ import annotations

import os
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tessallite_bot import test_infra

NOTE = Path(__file__).resolve().parents[3] / "deploy" / "oracle-vm1" / "infra-note"


class FakeCoordinator:
    def __init__(self):
        self.asked = threading.Event()
        self.commands = []
        self.config = SimpleNamespace(machines={
            "faza3": SimpleNamespace(name="faza3", capabilities=()),
            "jonny": SimpleNamespace(name="jonny", capabilities=("windows-excel", "powerbi")),
        })

    def _run_remote(self, machine, command, timeout=None):
        self.commands.append((machine.name, command))
        self.asked.set()
        return 0, "", ""


class TestInfra(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="test-infra-"))
        self.addCleanup(shutil.rmtree, self.dir, True)

    def note(self, name, *pairs):
        env = {**os.environ, "TESSALLITE_TEST_INFRA_DIR": str(self.dir)}
        subprocess.run([sys.executable, str(NOTE), name, *pairs], env=env, check=True)

    def board(self, containers, coordinator=None):
        with mock.patch.object(test_infra, "_containers", return_value=containers):
            return test_infra.status(coordinator, folder=self.dir)

    def test_stack_steps_merge_and_are_checked_against_its_containers(self):
        self.note("stack", "state=building", "step=deploy", "branch=main", "commit=2065af9")
        self.note("stack", "state=up", "step=", "check=passed")
        stack_containers = [{"name": "infra-core-1", "project": "infra", "status": "Up 2 minutes (healthy)"},
                            {"name": "infra-gateway-1", "project": "infra", "status": "Up 2 minutes (unhealthy)"},
                            {"name": "buildx_buildkit_x", "project": "", "status": "Up 1 hour"}]
        stack = self.board(stack_containers)["stack"]
        self.assertEqual((stack["state"], stack["check"], stack["branch"], stack["commit"]), ("up", "passed", "main", "2065af9"))
        self.assertEqual((stack["containers_up"], stack["containers_unhealthy"]), (2, 1))
        deploy = self.board(stack_containers)["deploy"]
        # the image builder stays up between builds: not "building", not listed
        self.assertTrue(deploy["answered"])
        self.assertFalse(deploy["building"])
        self.assertNotIn("buildx_buildkit_x", [c["name"] for c in deploy["containers"]])
        self.note("stack", "state=building", "step=deploy")
        self.assertTrue(self.board(stack_containers)["deploy"]["building"])
        self.note("stack", "state=up", "step=")
        # recorded up, containers gone: removed some other way; no answer from Deploy: keep the record
        self.assertEqual(self.board([])["stack"]["state"], "gone")
        self.assertEqual(self.board(None)["stack"]["state"], "up")
        self.assertFalse(self.board(None)["deploy"]["answered"])

    def test_a_stack_on_cleo_is_checked_against_cleo_containers(self):
        """test-stack records where the stack runs; the board asks that machine's Docker (Q10 b)."""
        rows = b'[{"Names": ["/infra-core-1"], "Labels": {"com.docker.compose.project": "infra"}, "Status": "Up"}]'

        class Docker(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200 if self.path == "/containers/json" else 404)
                self.end_headers()
                self.wfile.write(rows)

            def log_message(self, *args):
                pass

        sock = str(self.dir / "cleo.sock")
        server = socketserver.UnixStreamServer(sock, Docker)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        test_infra._docker_cache.clear()
        self.note("stack", "state=up", "step=", "where=cleo")
        with mock.patch.dict(os.environ, {"TESSALLITE_CLEO_DOCKER": sock, "TESSALLITE_DEPLOY_DOCKER_URL": ""}):
            stack = test_infra.status(None, folder=self.dir)["stack"]
        self.assertEqual((stack["where"], stack["state"], stack["containers_up"]), ("cleo", "up", 1))

    def test_windows_is_asked_again_only_when_its_record_is_stale(self):
        coordinator = FakeCoordinator()
        self.board([], coordinator)   # never asked: asks the windows-excel machine
        self.assertTrue(coordinator.asked.wait(5))
        self.assertEqual(coordinator.commands, [("jonny", test_infra.STATUS_COMMAND)])

        self.note("windows", "link=answered", "checked=2999-01-01T00:00:00Z", "tunnel=Running")
        fresh = FakeCoordinator()
        windows = self.board([], fresh)["windows"]
        self.assertEqual((windows["link"], windows["tunnel"]), ("answered", "Running"))
        self.assertFalse(fresh.asked.wait(0.3))

        self.note("windows", "checked=2000-01-01T00:00:00Z", "run_state=running")
        running = FakeCoordinator()
        self.board([], running)
        self.assertFalse(running.asked.wait(0.3))   # a run is in progress: leave the link alone

    def test_no_record_folder_no_board_section(self):
        with mock.patch.dict(os.environ, {"TESSALLITE_TEST_INFRA_DIR": ""}):
            self.assertIsNone(test_infra.status())


if __name__ == "__main__":
    unittest.main()
