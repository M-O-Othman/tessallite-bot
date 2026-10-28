"""Startup-gate and failed-test cleanup regressions for Bug-12772/Bug-12773."""
import json
import signal
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from unittest import mock

import pytest

from tessallite_bot import fleet
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.tests.test_enhancement_review import co, plan


@pytest.mark.parametrize("recovery", ["collection", "stop", "resume"])
def test_bug12772_worker_killed_between_receipt_and_gate_recovers_without_reboot(co, tmp_path, recovery):
    machine = co.config.machine("localtest")
    machine = replace(machine, remote_state_dir=str(tmp_path / "remote"))
    co.config = replace(co.config, machines={machine.name: machine})
    p = plan(co, mode="code", branch="feature")
    remote_run = co._run_remote

    def no_launch(machine, command, *args, **kwargs):
        if "nohup setsid" in command:
            return 255, "", "launch acknowledgement lost"
        return remote_run(machine, command, *args, **kwargs)

    with mock.patch.object(co, "_run_remote", side_effect=no_launch):
        assert co._dispatch(p, p.jobs[0]) is None
    folder = Path(co.plan(p.id).jobs[0].dispatch_dir)
    (folder / "worker.py").write_text("from pathlib import Path\nPath('executed').touch()\n")
    # Interpose only at receipt publication. The real kernel pipe, fork,
    # subreaper, gate write, waitpid and completion certificate remain in use.
    source = """
import os, select, signal, sys
import launch
save = launch._save
killed = False
def publish(receipt):
    global killed
    save(receipt)
    if not killed:
        killed = True
        fd = os.pidfd_open(receipt['pid'])
        try:
            signal.pidfd_send_signal(fd, signal.SIGKILL)
            assert select.select([fd], [], [], 15)[0]
        finally:
            os.close(fd)
launch._save = publish
sys.exit(launch.run())
"""
    result = subprocess.run([sys.executable, "-c", source], cwd=folder,
                            capture_output=True, text=True, check=False)
    assert result.returncode == 128 + signal.SIGKILL, result.stderr
    receipt = json.loads((folder / "launch.json").read_text())
    assert receipt["children_reaped"] is True
    assert not (folder / "executed").exists()
    assert receipt["boot"] == Path("/proc/sys/kernel/random/boot_id").read_text().strip()

    restarted = Coordinator(co.config)
    try:
        current = restarted.plan(p.id).jobs[0]
        assert restarted._worker_state(current) == "dead"
        if recovery == "resume":
            restarted.resume(p.id)
        else:
            if recovery == "stop":
                restarted.stop(p.id)
            else:
                restarted._collect_results(restarted.plan(p.id))
            current = restarted.plan(p.id).jobs[0]
            assert current.state == ("STOPPED" if recovery == "stop" else "FAILED")
            assert fleet.branch_owner(restarted.db, restarted.config, "default", "feature", "other") is None
            restarted.resume(p.id)
        current = restarted.plan(p.id).jobs[0]
        assert current.state == "QUEUED" and current.attempt == 1 and current.dispatch_dir is None
        assert json.loads((folder / "launch.json").read_text())["state"] == "terminated"
        delayed = subprocess.run([sys.executable, "launch.py", "run"], cwd=folder, check=False)
        assert delayed.returncode == 1
    finally:
        restarted.close()
