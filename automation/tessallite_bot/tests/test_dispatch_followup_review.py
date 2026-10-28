"""Real fork, upgrade and transport regressions for Bug-12746..Bug-12750."""
import json
import os
import select
import shlex
import signal
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from unittest import mock

import pytest

from tessallite_bot import coordinator, fleet, job_sweep, worker
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.tests.test_dispatch_lifecycle_review import _exit, _fifo, _lose_ack, _ready
from tessallite_bot.tests.test_enhancement_review import co, plan
from tessallite_bot.tests.test_orchestrator import write_executable
from tessallite_bot.tests.test_retry_review import worker_case
from tessallite_bot.tests.test_retry_upgrade_review import writing_case


BASE = Path(__file__).parent / "fixtures" / "dispatch_base"


def _base_methods():
    namespace = dict(vars(coordinator))
    exec((BASE / "coordinator.py.txt").read_text(), namespace)
    return {name: namespace[name] for name in ("_dispatch", "_collect_job_result", "_collect_results",
                                              "_worker_state", "_dispatch_probe")}


def _base_launch(co, p):
    original = co._put_remote_file

    def historical(machine, destination, content):
        if destination.endswith("/launch.py"):
            content = (BASE / "launch.py.txt").read_bytes()
        return original(machine, destination, content)

    with mock.patch.object(co, "_put_remote_file", side_effect=historical):
        original_run = co._run_remote
        def start_old(machine, command, *args, **kwargs):
            command = command.replace("launch.py start < /dev/null",
                                      "launch.py run < /dev/null > agent.log 2>&1 & echo $!")
            return original_run(machine, command, *args, **kwargs)
        with mock.patch.object(co, "_run_remote", side_effect=start_old):
            return _lose_ack(co, p)


def _configure_agent(co, path):
    co.config = replace(co.config, agents={**co.config.agents, "fakeagent": replace(
        co.config.agents["fakeagent"], command=str(path))},
        worker=replace(co.config.worker, job_process_grace_seconds=0, remove_job_containers=False))


def _dispose(pids, handles):
    for pid, handle in zip(pids, handles):
        if not select.select([handle], [], [], 0)[0]:
            os.kill(pid, signal.SIGKILL)
        os.close(handle)


def test_bug12746_stop_catches_hook_child_forked_after_snapshot_and_resume_succeeds(co, worker_case, tmp_path):
    machine, p = writing_case(co, worker_case, tmp_path, "fixed")
    ready_path, fork_path, child_path = [tmp_path / name for name in ("ready", "fork", "child")]
    ready, fork, child_ready = [_fifo(path) for path in (ready_path, fork_path, child_path)]
    capture_path, release_path = tmp_path / "capturing", tmp_path / "release"
    capture_ready, release = _fifo(capture_path), _fifo(release_path)
    child = ("import os,signal; signal.signal(signal.SIGTERM,signal.SIG_IGN); "
             f"open({str(child_path)!r},'w').write(str(os.getpid())); signal.pause()")
    hook = write_executable(Path(machine.repo) / ".git/hooks/post-checkout", "#!/usr/bin/env python3\n"
        "import os,subprocess,sys,signal\n"
        "open('unfinished.txt','w').write('saved')\n"
        f"open({str(ready_path)!r},'w').write(str(os.getpid()))\n"
        f"open({str(fork_path)!r}).read(1)\n"
        f"subprocess.Popen([sys.executable,'-c',{child!r}],start_new_session=True)\n"
        "signal.pause()\n")
    agent = write_executable(tmp_path / "agent", "#!/bin/sh\necho resumed\n")
    _configure_agent(co, agent)
    pids, handles = [], []
    original = co._put_remote_file
    try:
        capture = (f"import os; open({str(capture_path)!r},'w').write(str(os.getpid())); "
                   f"open({str(release_path)!r}).read(1)")
        alias = "alias.capture=!" + shlex.quote(sys.executable) + " -c " + shlex.quote(capture)

        def pause_capture(machine, destination, content):
            if destination.endswith("/worker.py"):
                content = content.replace(b'                registered = _git(repo, "worktree", "list", "--porcelain")[1]',
                    f"                _git(repo, '-c', {alias!r}, 'capture')\n".encode()
                    + b'                registered = _git(repo, "worktree", "list", "--porcelain")[1]')
            return original(machine, destination, content)

        with mock.patch.object(co, "_put_remote_file", side_effect=pause_capture):
            pid = _lose_ack(co, p)
        pids.append(pid)
        handles.append(os.pidfd_open(pid))
        assert select.select([ready], [], [], 15)[0]
        hook_pid = int(os.read(ready, 4096))
        barrier = ("\n_original_signal = _signal\n"
            "def _signal(birth, sig):\n"
            f"    if birth['pid'] == {hook_pid} and not Path('forked').exists():\n"
            "        Path('forked').touch()\n"
            f"        open({str(fork_path)!r}, 'w').write('x')\n"
            f"        import select\n        fd = os.open({str(child_path)!r}, os.O_RDWR | os.O_NONBLOCK)\n"
            "        assert select.select([fd], [], [], 15)[0]\n"
            "        Path('child-pid').write_bytes(os.read(fd,4096))\n        os.close(fd)\n"
            "    _original_signal(birth,sig)\n\n")

        def interleave(machine, destination, content):
            if destination.endswith("/recovery/launch.py"):
                content = content.replace(b'if __name__ == "__main__":',
                                          barrier.encode() + b'if __name__ == "__main__":')
            return original(machine, destination, content)

        with mock.patch.object(co, "_put_remote_file", side_effect=interleave):
            co.stop(p.id)
            folder = Path(co.plan(p.id).jobs[0].dispatch_dir)
            descendant = int((folder / "child-pid").read_text())
            # The supervisor can reap an escalated child before Stop returns.
            try:
                child_handle = os.pidfd_open(descendant)
            except ProcessLookupError:
                pass
            else:
                pids.append(descendant)
                handles.append(child_handle)
            assert select.select([capture_ready], [], [], 15)[0]
            capture_pid = int(os.read(capture_ready, 4096))
            pids.append(capture_pid)
            handles.append(os.pidfd_open(capture_pid))
            for _ in range(4):
                co.stop(p.id)
                assert not select.select([handles[0], handles[-1]], [], [], 0)[0]
            os.write(release, b"x")
        for handle in handles:
            _exit(handle)
        co.tick()
        stopped = co.plan(p.id).jobs[0]
        result = co.job_result(stopped)
        assert stopped.state == "STOPPED" and result["end_sha"] and result["branch"] == "feature"
        assert result["wip"]["patch"] and not result["wip"].get("error")
        assert b"saved" in (co._job_dir(p.id, "J1") / result["wip"]["patch"]).read_bytes()
        hook.unlink()
        co.resume(p.id)
        retry = co.plan(p.id)
        assert retry.jobs[0].attempt == 1
        assert co._dispatch(retry, retry.jobs[0]) is None
        pid = co.plan(p.id).jobs[0].remote_pid
        pids.append(pid)
        handles.append(os.pidfd_open(pid))
        _exit(handles[-1])
        co.tick()
        assert co.plan(p.id).jobs[0].state == "DONE"
    finally:
        _dispose(pids, handles)
        for fd in (ready, fork, child_ready, capture_ready, release):
            os.close(fd)


def test_bug12747_actual_base_collection_then_upgrade_retains_surviving_agent(co, worker_case, tmp_path):
    _, p = writing_case(co, worker_case, tmp_path, "fixed")
    ready_path = tmp_path / "ready"
    ready = _fifo(ready_path)
    child = ("import os,signal; signal.signal(signal.SIGTERM,signal.SIG_IGN); "
             f"open({str(ready_path)!r},'w').write(str(os.getpid())); signal.pause()")
    agent = write_executable(tmp_path / "agent", "#!/usr/bin/env python3\nimport subprocess,sys,signal,os\n"
        f"open({str(tmp_path / 'agent-pid')!r},'w').write(str(os.getpid()))\n"
        f"subprocess.Popen([sys.executable,'-c',{child!r}],start_new_session=True)\n"
        "signal.pause()\n")
    _configure_agent(co, agent)
    pids, handles = [], []
    restarted = None
    try:
        with mock.patch.multiple(Coordinator, **_base_methods()):
            pid = _base_launch(co, p)
            pids.append(pid)
            handles.append(os.pidfd_open(pid))
            assert select.select([ready], [], [], 15)[0]
            descendant = int(os.read(ready, 4096))
            pids.extend((int((tmp_path / "agent-pid").read_text()), descendant))
            handles.extend(os.pidfd_open(value) for value in pids[1:])
            os.kill(pid, signal.SIGKILL)
            _exit(handles[0])
            co._collect_results(co.plan(p.id))
            old = co.plan(p.id).jobs[0]
            assert old.state == "FAILED"
            assert co.job_result(old)["error"] == "the worker process is gone and produced no result file"
            assert json.loads((Path(old.dispatch_dir) / "launch.json").read_text())["state"] == "terminated"
        restarted = Coordinator(co.config)
        restarted.resume(p.id)
        current = restarted.plan(p.id).jobs[0]
        assert current.state == "RUNNING" and current.attempt == 0 and current.dispatch_dir == old.dispatch_dir
        assert fleet.branch_owner(restarted.db, restarted.config, "default", "feature", "other") == current.id
        assert not select.select(handles[1:], [], [], 0)[0]
        restarted.stop(p.id)
        restarted.tick()
        for handle in handles[1:]:
            _exit(handle)
        restarted.tick()
        restarted.resume(p.id)
        # This historical collector erased the launch birth. Empty scans cannot
        # certify that no unobserved detached checkout child remains.
        assert restarted.plan(p.id).jobs[0].attempt == 0
        assert restarted.plan(p.id).jobs[0].state == "RUNNING"
        assert restarted._worker_state(restarted.plan(p.id).jobs[0]) == "unknown"
    finally:
        _dispose(pids, handles)
        os.close(ready)
        if restarted:
            restarted.close()


def test_bug12746_stop_during_capture_ack_keeps_saved_work(co, worker_case, tmp_path):
    machine, p = writing_case(co, worker_case, tmp_path, "fixed")
    _configure_agent(co, write_executable(tmp_path / "agent", "#!/bin/sh\necho saved > unfinished.txt\nexit 1\n"))
    folder = co._remote_job_dir(p.id, machine, "J1")
    folder.mkdir(parents=True)
    (folder / "payload.json").write_text(json.dumps(co._payload(p, p.jobs[0], "inspect feature", "inspect", machine)))
    script = ("import os,signal,sys\nfrom tessallite_bot import worker\n"
        "original = worker._capture_phase\ncaptures = 0\n"
        "def acknowledge(path,phase='capture'):\n"
        "    global captures\n"
        "    if phase == 'capture':\n"
        "        captures += 1\n"
        "        if captures == 2: os.kill(os.getpid(),signal.SIGTERM)\n"
        "    original(path,phase)\n"
        "worker._capture_phase = acknowledge\nsys.exit(worker.main(sys.argv[1:]))\n")
    done = subprocess.run([sys.executable, "-c", script, "--payload", str(folder / "payload.json")], capture_output=True)
    assert done.returncode == 1, done.stderr
    result = json.loads((folder / "result.json").read_text())
    assert result["state"] == "FAILED" and result["wip"]["patch"] and not result["wip"].get("error")
    assert b"saved" in (folder / result["wip"]["patch"]).read_bytes()


@pytest.mark.parametrize("operation", ["collection", "resume", "stop", "inherited_resume", "inherited_unreadable"])
def test_bug12749_actual_base_launcher_checkout_survives_worker_crash_and_upgrade(co, worker_case, tmp_path, operation):
    machine, p = writing_case(co, worker_case, tmp_path, "fixed")
    ready_path = tmp_path / "ready"
    ready = _fifo(ready_path)
    hook = write_executable(Path(machine.repo) / ".git/hooks/post-checkout", "#!/usr/bin/env python3\n"
        "import os,signal\n"
        f"open({str(ready_path)!r},'w').write(str(os.getpid()))\nsignal.pause()\n")
    _configure_agent(co, write_executable(tmp_path / "agent", "#!/bin/sh\necho resumed\n"))
    pids, handles = [], []
    restarted = None
    try:
        pid = _base_launch(co, p)
        pids.append(pid)
        handles.append(os.pidfd_open(pid))
        assert select.select([ready], [], [], 15)[0]
        hook_pid = int(os.read(ready, 4096))
        pids.append(hook_pid)
        handles.append(os.pidfd_open(hook_pid))
        assert job_sweep.MARKER.encode() not in Path(f"/proc/{hook_pid}/environ").read_bytes()
        assert b"TESSALLITE_BOT_DISPATCH=" not in Path(f"/proc/{hook_pid}/environ").read_bytes()
        os.kill(pid, signal.SIGKILL)
        _exit(handles[0])
        if operation.startswith("inherited_"):
            with mock.patch.multiple(Coordinator, **_base_methods()):
                co._collect_results(co.plan(p.id))
                assert co.plan(p.id).jobs[0].state == "FAILED"
        restarted = Coordinator(co.config)
        if operation == "collection":
            restarted._collect_results(restarted.plan(p.id))
        elif operation in {"resume", "inherited_resume"}:
            restarted.resume(p.id)
        elif operation == "inherited_unreadable":
            git_pid = int(Path(f"/proc/{hook_pid}/stat").read_text().rsplit(")", 1)[1].split()[1])
            original = restarted._put_remote_file
            guard = ("\n_original_readlink = os.readlink\n"
                "def protected(path,*args,**kwargs):\n"
                f"    if str(path) == '/proc/{git_pid}/exe': raise PermissionError('protected executable')\n"
                "    return _original_readlink(path,*args,**kwargs)\n"
                "os.readlink = protected\n\n")

            def protect(machine, destination, content):
                if destination.endswith("/recovery/launch.py"):
                    content = content.replace(b'if __name__ == "__main__":',
                        guard.encode() + b'if __name__ == "__main__":')
                return original(machine, destination, content)

            with mock.patch.object(restarted, "_put_remote_file", side_effect=protect):
                restarted.resume(p.id)
        else:
            restarted.stop(p.id)
        current = restarted.plan(p.id).jobs[0]
        if operation != "stop":
            assert current.state == "RUNNING" and current.attempt == 0
            assert fleet.branch_owner(restarted.db, restarted.config, "default", "feature", "other") == current.id
            assert not select.select([handles[1]], [], [], 0)[0]
        restarted.stop(p.id)
        restarted.tick()
        _exit(handles[1])
        restarted.tick()
        hook.unlink()
        restarted.resume(p.id)
        assert restarted.plan(p.id).jobs[0].attempt == 0
        assert restarted._worker_state(restarted.plan(p.id).jobs[0]) == "unknown"
    finally:
        _dispose(pids, handles)
        os.close(ready)
        if restarted:
            restarted.close()


@pytest.mark.parametrize("owned", [False, True])
def test_bug12748_nondumpable_process_only_blocks_its_own_dispatch(co, worker_case, tmp_path, owned):
    machine, p = writing_case(co, worker_case, tmp_path, "fixed")
    ready_path = tmp_path / "ready"
    ready = _fifo(ready_path)
    code = ("import ctypes,os,signal; assert ctypes.CDLL(None).prctl(4,0)==0; "
            f"open({str(ready_path)!r},'w').write(str(os.getpid())); signal.pause()")
    agent = write_executable(tmp_path / "agent", "#!/usr/bin/env python3\nimport os,signal,subprocess,sys\n"
        f"open({str(tmp_path / 'agent-pid')!r},'w').write(str(os.getpid()))\n"
        f"subprocess.Popen([sys.executable,'-c',{code!r}],start_new_session=True)\nsignal.pause()\n")
    _configure_agent(co, agent if owned else write_executable(tmp_path / "ok", "#!/bin/sh\necho done\n"))
    process = None
    pids, handles = [], []
    restarted = None
    try:
        if not owned:
            process = subprocess.Popen([sys.executable, "-c", code])
            _ready(ready)
            with pytest.raises(PermissionError):
                Path(f"/proc/{process.pid}/environ").read_bytes()
        pid = _lose_ack(co, p)
        pids.append(pid)
        handles.append(os.pidfd_open(pid))
        if owned:
            assert select.select([ready], [], [], 15)[0]
            descendant = int(os.read(ready, 4096))
            pids.extend((int((tmp_path / "agent-pid").read_text()), descendant))
            handles.extend(os.pidfd_open(value) for value in pids[1:])
            with pytest.raises(PermissionError):
                Path(f"/proc/{descendant}/environ").read_bytes()
            assert co._worker_state(co.plan(p.id).jobs[0]) == "alive"
            # The owned unreadable child changes session and then outlives both
            # its ancestry roots and the controller that observed that ancestry.
            for value, handle in zip(pids[:2], handles[:2]):
                os.kill(value, signal.SIGKILL)
                _exit(handle)
        else:
            _exit(handles[0])
        restarted = Coordinator(co.config)
        restarted._collect_results(restarted.plan(p.id))
        current = restarted.plan(p.id).jobs[0]
        assert current.state == ("RUNNING" if owned else "DONE")
        if owned:
            assert restarted._worker_state(current) == "alive"
            restarted.stop(p.id)
            _exit(handles[2])
            restarted.tick()
            restarted.resume(p.id)
            assert restarted.plan(p.id).jobs[0].attempt == 1
        else:
            # Keep the unrelated process alive throughout a second dispatch and Stop.
            agent = write_executable(tmp_path / "waiting", "#!/usr/bin/env python3\n"
                f"import signal\nopen({str(ready_path)!r},'w').write('ready')\nsignal.pause()\n")
            _configure_agent(restarted, agent)
            other = plan(restarted, mode="code", branch="feature")
            pid = _lose_ack(restarted, other)
            pids.append(pid)
            handles.append(os.pidfd_open(pid))
            _ready(ready)
            restarted.stop(other.id)
            for _ in range(3):
                restarted.tick()
            _exit(handles[-1])
            restarted.tick()
            assert restarted.plan(other.id).jobs[0].state == "STOPPED"
            restarted.resume(other.id)
            assert restarted.plan(other.id).jobs[0].attempt == 1
            assert process.poll() is None
    finally:
        _dispose(pids, handles)
        if process:
            process.kill()
            process.wait()
        os.close(ready)
        if restarted:
            restarted.close()


@pytest.mark.parametrize("artifact", ["report", "patch"])
@pytest.mark.parametrize("operation", ["collection", "stop", "resume"])
def test_bug12750_pending_result_survives_successive_transfer_failures_and_restart(co, worker_case, tmp_path, artifact, operation):
    _, p = writing_case(co, worker_case, tmp_path, "fixed")
    agent = write_executable(tmp_path / "agent", "#!/bin/sh\necho partial > added.txt\necho report\nexit 1\n")
    _configure_agent(co, agent)
    co.config = replace(co.config, agents={**co.config.agents, "fakeagent": replace(
        co.config.agents["fakeagent"], output_file="review.txt")})
    pid = _lose_ack(co, p)
    handle = os.pidfd_open(pid)
    try:
        _exit(handle)
    finally:
        os.close(handle)
    current = co.plan(p.id).jobs[0]
    remote = json.loads((Path(current.dispatch_dir) / "result.json").read_text())
    original = co._run_remote

    def broken(m, command, *args, **kwargs):
        if ((artifact == "report" and command.startswith("cat ") and "review.txt" in command)
                or (artifact == "patch" and command.startswith("base64 "))):
            return 255, "", "transfer failed"
        return original(m, command, *args, **kwargs)

    with mock.patch.object(co, "_run_remote", side_effect=broken):
        co._collect_results(co.plan(p.id))
    pending = co._job_dir(p.id, "J1") / "pending-result.json"
    assert pending.is_file() and json.loads(pending.read_text())["result"]["wip"] == remote["wip"]
    restarted = Coordinator(co.config)
    original = restarted._run_remote

    def unavailable(m, command, *args, **kwargs):
        if command.startswith(("cat ", "base64 ")):
            return 255, "", "transport failed again"
        return original(m, command, *args, **kwargs)

    try:
        with mock.patch.object(restarted, "_run_remote", side_effect=unavailable):
            if operation == "stop":
                restarted.stop(p.id)
            elif operation == "resume":
                restarted.resume(p.id)
            else:
                restarted._collect_results(restarted.plan(p.id))
            current = restarted.plan(p.id).jobs[0]
            assert current.state == "RUNNING" and current.attempt == 0
            assert restarted.job_result(current) is None and pending.is_file()
        restarted.tick()
        current = restarted.plan(p.id).jobs[0]
        saved = restarted.job_result(current)
        assert current.state == "FAILED" and saved["error"] == remote["error"]
        assert saved["wip"] == remote["wip"] and saved["output_collected_attempt"] == 0
        assert (restarted._review_dir(p.id, "J1", 0) / "review.txt").read_text().strip() == "report"
        assert (restarted._job_dir(p.id, "J1") / remote["wip"]["patch"]).is_file()
        assert not pending.exists()
    finally:
        restarted.close()


def test_bug12750_result_transport_failure_is_not_verified_absence(co, worker_case, tmp_path):
    _, p = writing_case(co, worker_case, tmp_path, "fixed")
    _configure_agent(co, write_executable(tmp_path / "agent", "#!/bin/sh\necho done\n"))
    pid = _lose_ack(co, p)
    handle = os.pidfd_open(pid)
    try:
        _exit(handle)
    finally:
        os.close(handle)
    original = co._run_remote
    with mock.patch.object(co, "_run_remote", side_effect=lambda m, command, *a, **kw:
                           (255, "", "failed") if command.startswith("cat ") and "result.json" in command
                           else original(m, command, *a, **kw)):
        co.tick()
        assert co.plan(p.id).jobs[0].state == "RUNNING"
    co.tick()
    assert co.plan(p.id).jobs[0].state == "DONE"
