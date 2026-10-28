"""Regression evidence for Bug-12764, Bug-12765 and Bug-12766.

The detached writer matrix guards F19/F20; the two-controller test guards F21.
"""
import json
import os
import select
import signal
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Event
from unittest import mock

import pytest

from tessallite_bot import coordinator, fleet
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.tests.test_dispatch_followup_review import _base_launch, _configure_agent, _dispose
from tessallite_bot.tests.test_dispatch_lifecycle_review import _exit, _fifo, _lose_ack
from tessallite_bot.tests.test_enhancement_review import co
from tessallite_bot.tests.test_orchestrator import write_executable
from tessallite_bot.tests.test_retry_review import worker_case
from tessallite_bot.tests.test_retry_upgrade_review import writing_case


@pytest.mark.parametrize("operation", ["collection", "stop", "resume"])
@pytest.mark.parametrize("generation", ["historical_checkout", "historical_agent", "supervised"])
def test_unobserved_detached_writer_retains_ownership_after_both_parents_exit(
        co, worker_case, tmp_path, operation, generation):
    historical = generation != "supervised"
    checkout = generation == "historical_checkout"
    machine, p = writing_case(co, worker_case, tmp_path, "fixed")
    ready_path = tmp_path / "ready"
    ready = _fifo(ready_path)
    private = "" if checkout else "import ctypes; assert ctypes.CDLL(None).prctl(4,0)==0; "
    code = ("import os,signal; signal.signal(signal.SIGTERM,signal.SIG_IGN); " + private
            + f"open({str(ready_path)!r},'w').write(str(os.getpid())); signal.pause()")
    parent = write_executable(tmp_path / "parent", "#!/usr/bin/env python3\n"
        "import os,subprocess,sys,signal\n"
        f"open({str(tmp_path / 'parent-pid')!r},'w').write(str(os.getpid()))\n"
        f"subprocess.Popen([sys.executable,'-c',{code!r}],start_new_session=True)\n"
        "signal.pause()\n")
    if checkout:
        hook = Path(machine.repo) / ".git/hooks/post-checkout"
        hook.write_bytes(parent.read_bytes())
        hook.chmod(0o755)
        _configure_agent(co, write_executable(tmp_path / "ok", "#!/bin/sh\necho done\n"))
    else:
        _configure_agent(co, parent)
    pids, handles = [], []
    restarted = None
    unrelated = None
    try:
        worker_pid = (_base_launch if historical else _lose_ack)(co, p)
        assert select.select([ready], [], [], 15)[0]
        child = int(os.read(ready, 4096))
        parent_pid = int((tmp_path / "parent-pid").read_text())
        pids = [worker_pid, parent_pid, child]
        if checkout:
            git_pid = int(Path(f"/proc/{parent_pid}/stat").read_text().rsplit(")", 1)[1].split()[1])
            pids.insert(1, git_pid)
            assert b"TESSALLITE_BOT_DISPATCH=" not in Path(f"/proc/{child}/environ").read_bytes()
        else:
            with pytest.raises(PermissionError):
                Path(f"/proc/{child}/environ").read_bytes()
        handles = [os.pidfd_open(pid) for pid in pids]
        if not historical:
            # Starts after the dispatch, has the same unreadability, and remains
            # alive through collection, Stop and Resume without joining the job.
            unrelated = subprocess.Popen([sys.executable, "-c", code], start_new_session=True)
            assert select.select([ready], [], [], 15)[0]
            assert int(os.read(ready, 4096)) == unrelated.pid
            with pytest.raises(PermissionError):
                Path(f"/proc/{unrelated.pid}/environ").read_bytes()
        # No controller probe has run. Both ancestry roots (and historical Git)
        # disappear before the upgraded controller's first observation.
        for pid, handle in zip(pids[:-1], handles[:-1]):
            os.kill(pid, signal.SIGKILL)
            _exit(handle)
        restarted = Coordinator(co.config)
        if operation == "collection":
            restarted.tick()
        elif operation == "stop":
            restarted.stop(p.id)
        else:
            restarted.resume(p.id)
        current = restarted.plan(p.id).jobs[0]
        assert current.state == "RUNNING" and current.attempt == 0
        assert fleet.branch_owner(restarted.db, restarted.config, "default", "feature", "other") == current.id
        if historical:
            assert not select.select([handles[-1]], [], [], 0)[0]
            assert restarted._worker_state(current) == "unknown"
            restarted.stop(p.id)
            restarted.resume(p.id)
            assert restarted.plan(p.id).jobs[0].attempt == 0
            assert restarted.plan(p.id).jobs[0].stop_requested
            assert not select.select([handles[-1]], [], [], 0)[0]
            # Ending the known child still cannot reconstruct complete
            # historical membership. The dispatch must retain ownership.
            os.kill(child, signal.SIGKILL)
        else:
            restarted.stop(p.id)
            restarted.tick()
        _exit(handles[-1])
        restarted.tick()
        if historical:
            assert restarted.plan(p.id).jobs[0].state == "RUNNING"
            assert restarted.plan(p.id).jobs[0].stop_requested
            restarted.resume(p.id)
            assert restarted.plan(p.id).jobs[0].attempt == 0
            assert restarted._worker_state(restarted.plan(p.id).jobs[0]) == "unknown"
        else:
            assert restarted.plan(p.id).jobs[0].state == "STOPPED"
            restarted.resume(p.id)
            assert restarted.plan(p.id).jobs[0].attempt == 1
            assert unrelated.poll() is None
    finally:
        if unrelated:
            unrelated.kill()
            unrelated.wait()
        _dispose(pids, handles)
        os.close(ready)
        if restarted:
            restarted.close()


def test_stop_serializes_pending_result_publication_and_persists_through_controller_close(co, worker_case, tmp_path):
    _, p = writing_case(co, worker_case, tmp_path, "fixed")
    ready_path, release_path = tmp_path / "ready", tmp_path / "release"
    ready, finish = _fifo(ready_path), _fifo(release_path)
    child_code = ("import os,signal; signal.signal(signal.SIGTERM,signal.SIG_IGN); "
        f"open({str(ready_path)!r},'w').write(str(os.getpid())); open({str(release_path)!r}).read(1)")
    agent = write_executable(tmp_path / "agent", "#!/usr/bin/env python3\nimport subprocess,sys,os,signal\n"
        f"subprocess.Popen([sys.executable,'-c',{child_code!r}],start_new_session=True)\n"
        f"open({str(tmp_path / 'agent-pid')!r},'w').write(str(os.getpid()))\nsignal.pause()\n")
    _configure_agent(co, agent)
    co.config = replace(co.config, worker=replace(co.config.worker, job_process_grace_seconds=3600))
    pids, handles = [], []
    other = None
    publishing, release, stopping, entered_collection = Event(), Event(), Event(), Event()
    try:
        pid = _lose_ack(co, p)
        assert select.select([ready], [], [], 15)[0]
        child = int(os.read(ready, 4096))
        pids = [pid, int((tmp_path / "agent-pid").read_text()), child]
        handles = [os.pidfd_open(value) for value in pids]
        for value, handle in zip(pids[:-1], handles[:-1]):
            os.kill(value, signal.SIGKILL)
            _exit(handle)
        folder = Path(co.plan(p.id).jobs[0].dispatch_dir)
        payload = json.loads((folder / "payload.json").read_text())
        (folder / "result.json").write_text(json.dumps({**payload, "state": "STOPPED"}))
        other = Coordinator(co.config)
        original_replace, original_lock, original_collect = os.replace, other._scheduler_lock, other._collect_job_result

        def publish(source, destination):
            if Path(source).name == "pending-result.json.tmp":
                publishing.set()
                assert release.wait(15)
            return original_replace(source, destination)

        def lock(**kwargs):
            stopping.set()
            return original_lock(**kwargs)

        def collect(*args):
            entered_collection.set()
            return original_collect(*args)

        with mock.patch.object(coordinator.os, "replace", side_effect=publish), \
                mock.patch.object(other, "_scheduler_lock", side_effect=lock), \
                mock.patch.object(other, "_collect_job_result", side_effect=collect), \
                ThreadPoolExecutor(max_workers=2) as threads:
            collection = threads.submit(co.tick)
            assert publishing.wait(15)
            stop = threads.submit(other.stop, p.id)
            try:
                assert stopping.wait(15)
                assert not entered_collection.is_set()
            finally:
                release.set()
            collection.result(timeout=15)
            assert "awaiting termination" in stop.result(timeout=15)[0]
        other.close()
        other = Coordinator(co.config)
        pending = other.plan(p.id).jobs[0]
        assert pending.state == "RUNNING" and pending.stop_requested and pending.attempt == 0
        assert other.plan(p.id).state == "STOPPED"
        assert (other._job_dir(p.id, "J1") / "pending-result.json").is_file()
        assert not select.select([handles[-1]], [], [], 0)[0]
        os.write(finish, b"x")
        _exit(handles[-1])
        guardian = json.loads((folder / "launch.json").read_text())["guardian"]["pid"]
        guardian_handle = os.pidfd_open(guardian)
        try:
            _exit(guardian_handle)
        finally:
            os.close(guardian_handle)
        other.tick()
        stopped = other.plan(p.id).jobs[0]
        assert stopped.state == "STOPPED" and not stopped.stop_requested
        assert not (other._job_dir(p.id, "J1") / "pending-result.json").exists()
    finally:
        release.set()
        _dispose(pids, handles)
        for fd in (ready, finish):
            os.close(fd)
        if other:
            other.close()


def test_historical_cleanup_requires_boot_boundary_and_rejects_empty_receipts():
    from tessallite_bot import launch
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    birth = {"pid": os.getpid(), "start": "1", "boot": boot}
    assert not launch._historical_empty({})
    assert not launch._historical_empty({"state": "terminated"})
    assert not launch._historical_empty({**birth, "state": "terminated"})
    assert not launch._historical_empty({"recovery_boot": boot})
    assert launch._historical_empty({**birth, "boot": "previous-boot"})
    assert launch._historical_empty({"recovery_boot": "previous-boot"})
