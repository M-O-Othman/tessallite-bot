"""Upgrade, process ownership and collection guards for Bug-12717..Bug-12723."""
import json
import os
import select
import signal
import subprocess
import sys
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from unittest import mock

import pytest

from tessallite_bot import fleet, loop_adapters, loop_driver, scenario_runs, worker
from tessallite_bot.config import load_config
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.models import ConfigError
from tessallite_bot.tests.dispatch_cleanup import DispatchCleanup
from tessallite_bot.tests.test_enhancement_review import co, job, loop_case, plan
from tessallite_bot.tests.test_orchestrator import build_config, write_executable
from tessallite_bot.tests.test_retry_review import worker_case
from tessallite_bot.tests.test_retry_upgrade_review import writing_case


@pytest.mark.parametrize("failure", ["never_started", "died_without_result"])
@pytest.mark.parametrize("recovery", ["collection", "stop", "resume"])
@pytest.mark.parametrize("recorded_folder", [True, False])
def test_bug12717_baseline_pidless_upgrade_fences_but_retains_unproven_ownership(co, failure, recovery, recorded_folder):
    machine = co.config.machine("localtest")
    machine = replace(machine, remote_state_dir=str(co.config.paths.state_root / "remote"))
    co.config = replace(co.config, machines={machine.name: machine})
    p = plan(co, mode="code", branch="feature")
    machine = co.config.machine(p.jobs[0].machine)
    folder = co._remote_job_dir(p.id, machine, "J1")
    if recorded_folder:
        folder /= "attempt-0-" + "a" * 32
    folder.mkdir(parents=True)
    payload = co._payload(p, p.jobs[0], "inspect feature", "inspect", machine)
    if recorded_folder:
        payload["dispatch_id"] = folder.name
    else:
        payload.pop("attempt", None)
        payload.pop("dispatch_id", None)
    (folder / "payload.json").write_text(json.dumps(payload))
    entry = folder / "worker.py"
    entry.write_text("raise SystemExit(23)\n")
    if failure == "died_without_result":
        # Baseline start command executed worker.py directly, with no receipt.
        exited = subprocess.run([sys.executable, "worker.py", "--payload", "payload.json"], cwd=folder)
        assert exited.returncode == 23
    co.db.execute("UPDATE jobs SET state='RUNNING',remote_pid=NULL,dispatch_dir=? WHERE plan_id=?",
                  (str(folder) if recorded_folder else None, p.id))
    co.db.execute("ALTER TABLE jobs DROP COLUMN launch_protocol")
    co.db.commit()
    restarted = Coordinator(co.config)
    try:
        with mock.patch.object(restarted, "_run_remote", return_value=(255, "", "offline")):
            if recovery == "stop":
                assert "awaiting termination" in restarted.stop(p.id)[0]
            restarted.resume(p.id)
            restarted._collect_results(restarted.plan(p.id))
        j = restarted.plan(p.id).jobs[0]
        assert j.launch_protocol is None and j.state == "RUNNING"
        assert fleet.branch_owner(restarted.db, restarted.config, "default", "feature", "other") == j.id
        if recovery == "resume":
            restarted.resume(p.id)
        else:
            restarted._collect_results(restarted.plan(p.id))
        restarted.resume(p.id)
        current = restarted.plan(p.id).jobs[0]
        assert current.state == "RUNNING" and current.attempt == 0
        assert restarted._worker_state(current) == "unknown"
        assert fleet.branch_owner(restarted.db, restarted.config, "default", "feature", "other") == current.id
        assert json.loads((folder / "launch.json").read_text())["state"] == "running"
        delayed = subprocess.run([sys.executable, "worker.py", "--payload", "payload.json"], cwd=folder)
        assert delayed.returncode == 1
    finally:
        restarted.close()


def _fifo(path):
    os.mkfifo(path)
    return os.open(path, os.O_RDWR | os.O_NONBLOCK)


def _ready(fd):
    assert select.select([fd], [], [], 15)[0], "child did not reach its ready barrier"
    os.read(fd, 4096)


def _exit(fd):
    assert select.select([fd], [], [], 15)[0], "process did not terminate"


def _lose_ack(co, p, *, baseline=False):
    original = co._run_remote
    launched = []

    def lose(m, command, *args, **kwargs):
        if baseline and "nohup setsid" in command:
            command = command.replace("launch.py start < /dev/null",
                                      "worker.py --payload payload.json < /dev/null > agent.log 2>&1 & echo $!")
        reply = original(m, command, *args, **kwargs)
        if "nohup setsid" in command:
            assert reply[0] == 0, reply
            launched.append(int(reply[1].strip()))
            return 255, "", "reply lost"
        return reply

    with mock.patch.object(co, "_run_remote", side_effect=lose):
        assert co._dispatch(p, p.jobs[0]) is None
    if baseline:
        co.db.execute("UPDATE jobs SET launch_protocol=NULL WHERE plan_id=?", (p.id,))
        co.db.commit()
    return launched[0]


@pytest.mark.parametrize("baseline", [False, True])
@pytest.mark.parametrize("fail_after_ready", [False, True])
def test_bug12718_coordinator_stop_interrupts_checkout_hook_and_resume_succeeds(
        co, worker_case, tmp_path, baseline, fail_after_ready):
    machine, p = writing_case(co, worker_case, tmp_path, "fixed")
    ready_path, release_path = tmp_path / "ready", tmp_path / "release"
    hook = write_executable(Path(machine.repo) / ".git/hooks/post-checkout", "#!/usr/bin/env python3\n"
        f"with open({str(ready_path)!r}, 'w') as stream: stream.write('ready')\n"
        f"with open({str(release_path)!r}) as stream: stream.read(1)\n")
    agent = write_executable(tmp_path / "agent", "#!/bin/sh\necho resumed\n")
    co.config = replace(co.config, agents={**co.config.agents, "fakeagent": replace(
        co.config.agents["fakeagent"], command=str(agent))},
        worker=replace(co.config.worker, job_process_grace_seconds=0.1, remove_job_containers=False))
    injected = AssertionError("Bug-12773: injected failure after readiness")
    expectation = pytest.raises(AssertionError) if fail_after_ready else nullcontext()
    with expectation as raised, DispatchCleanup(co, p.id) as cleanup:
        ready = cleanup.descriptor(_fifo(ready_path))
        cleanup.descriptor(_fifo(release_path))
        pid = _lose_ack(co, p, baseline=baseline)
        fd = cleanup.watch(pid)
        _ready(ready)
        if fail_after_ready:
            raise injected
        assert co._worker_state(co.plan(p.id).jobs[0]) == "alive"
        co.stop(p.id)
        _exit(fd)
        co.tick()
        current = co.plan(p.id).jobs[0]
        result = co.job_result(current)
        if baseline:
            assert current.state == "RUNNING" and current.stop_requested
            result = json.loads((co._job_dir(p.id, "J1") / "pending-result.json").read_text())["result"]
        assert current.state == ("RUNNING" if baseline else "STOPPED") and result["worktree"] and result["branch"] == "feature"
        assert result["end_sha"] and "wip" in result
        hook.unlink()
        co.resume(p.id)
        retried = co.plan(p.id)
        if baseline:
            assert retried.jobs[0].state == "RUNNING" and retried.jobs[0].attempt == 0
            assert co._worker_state(retried.jobs[0]) == "unknown"
            return
        assert retried.jobs[0].state == "QUEUED" and retried.jobs[0].attempt == 1
        assert co._dispatch(retried, retried.jobs[0]) is None
        pid2 = co.plan(p.id).jobs[0].remote_pid
        fd2 = cleanup.descriptor(os.pidfd_open(pid2))
        _exit(fd2)
        co.tick()
        assert co.plan(p.id).jobs[0].state == "DONE"
    if fail_after_ready:
        assert raised.value is injected and not getattr(injected, "__notes__", [])
        cleanup.assert_released(3 if baseline else 4)  # worker, Git, hook, and new supervisor


@pytest.mark.parametrize("recovery", ["collection", "resume"])
def test_bug12719_worker_killed_after_lost_ack_retains_live_agent_and_detached_child(co, worker_case, tmp_path, recovery):
    machine, p = writing_case(co, worker_case, tmp_path, "fixed")
    ready_path, release_path = tmp_path / "ready", tmp_path / "release"
    ready, release = _fifo(ready_path), _fifo(release_path)
    child = "import os,signal; signal.signal(signal.SIGTERM, signal.SIG_IGN); " + \
        f"open({str(ready_path)!r}, 'w').write(str(os.getpid())); " + \
        f"open({str(release_path)!r}).read(1)"
    agent = write_executable(tmp_path / "agent", "#!/usr/bin/env python3\nimport os,subprocess,sys\n"
        f"open({str(tmp_path / 'agent-pid')!r}, 'w').write(str(os.getpid()))\n"
        f"subprocess.Popen([sys.executable, '-c', {child!r}], start_new_session=True)\n"
        f"open({str(release_path)!r}).read(1)\n")
    co.config = replace(co.config, agents={**co.config.agents, "fakeagent": replace(
        co.config.agents["fakeagent"], command=str(agent))},
        worker=replace(co.config.worker, job_process_grace_seconds=0, remove_job_containers=False))
    pids, fds = [], []
    restarted = None
    try:
        pid = _lose_ack(co, p)
        pids.append(pid)
        fds.append(os.pidfd_open(pid))
        assert select.select([ready], [], [], 15)[0]
        descendant = int(os.read(ready, 4096))
        agent_pid = int((tmp_path / "agent-pid").read_text())
        pids.extend((agent_pid, descendant))
        fds.extend(os.pidfd_open(value) for value in pids[1:])
        assert os.getsid(descendant) != os.getsid(pid)
        os.kill(pid, signal.SIGKILL)
        _exit(fds[0])
        restarted = Coordinator(co.config)
        current = restarted.plan(p.id).jobs[0]
        assert current.remote_pid is None and restarted._worker_state(current) == "alive"
        if recovery == "collection":
            # Even an existing terminal report cannot release orphaned writers.
            payload = json.loads((Path(current.dispatch_dir) / "payload.json").read_text())
            (Path(current.dispatch_dir) / "result.json").write_text(json.dumps({**payload, "state": "FAILED"}))
            restarted.tick()
        else:
            restarted.resume(p.id)
        current = restarted.plan(p.id).jobs[0]
        assert current.state == "RUNNING" and current.attempt == 0
        assert fleet.branch_owner(restarted.db, restarted.config, "default", "feature", "other") == current.id
        assert not select.select(fds[1:], [], [], 0)[0]
        restarted.stop(p.id)
        restarted.tick()  # escalation checks the original process births
        for handle in fds[1:]:
            _exit(handle)
        restarted.tick()
        assert restarted.plan(p.id).jobs[0].state in {"STOPPED", "FAILED"}
        restarted.resume(p.id)
        assert restarted.plan(p.id).jobs[0].attempt == 1
    finally:
        for pid, handle in zip(pids, fds):
            if not select.select([handle], [], [], 0)[0]:
                os.kill(pid, signal.SIGKILL)
            os.close(handle)
        if restarted:
            restarted.close()
        os.close(ready)
        os.close(release)


@pytest.mark.parametrize("name", ["launch.lock", "launch.json", "payload.json", "worker.py", "recovery.lock", "recovery",
                                   "job_sweep.py", "../launch.lock", "result.json", "wip.patch",
                                   "worker-phase.json", "worker-phase.json.tmp", "pending-result.json", "pending-result.json.tmp"])
def test_bug12720_control_outputs_rejected_at_config_load(co, tmp_path, name):
    config_path = build_config(tmp_path)
    text = config_path.read_text().replace('[agents.fakeagent]', f'[agents.fakeagent]\noutput_file = {json.dumps(name)}')
    config_path.write_text(text)
    with pytest.raises(ConfigError, match="reserved dispatch"):
        load_config(config_path)


@pytest.mark.parametrize("setting", ["result-control", "custom-result-output", "marker"])
def test_bug12720_result_and_marker_configuration_cannot_replace_control_evidence(co, tmp_path, setting):
    config_path = build_config(tmp_path)
    text = config_path.read_text()
    if setting == "result-control":
        text = text.replace('result_file = "result.json"', 'result_file = "launch.lock"')
    elif setting == "custom-result-output":
        text = text.replace('result_file = "result.json"', 'result_file = "custom.json"')
        text = text.replace('[agents.fakeagent]', '[agents.fakeagent]\noutput_file = "custom.json"')
    else:
        text += '\n[agents.fakeagent.env]\nTESSALLITE_BOT_DISPATCH = "hidden"\n'
    config_path.write_text(text)
    with pytest.raises(ConfigError, match="reserved"):
        load_config(config_path)


@pytest.mark.parametrize("field", ["repo", "branch", "agent_name", "job_id"])
def test_bug12717_unverified_legacy_payload_cannot_fence_or_stop(co, field):
    machine = co.config.machine("localtest")
    machine = replace(machine, remote_state_dir=str(co.config.paths.state_root / "remote"))
    co.config = replace(co.config, machines={machine.name: machine})
    p = plan(co, mode="code", branch="feature")
    folder = co._remote_job_dir(p.id, machine, "J1")
    folder.mkdir(parents=True)
    payload = co._payload(p, p.jobs[0], "inspect feature", "inspect", machine)
    payload[field] = "unrelated"
    (folder / "payload.json").write_text(json.dumps(payload))
    (folder / "worker.py").write_text("original entry point")
    co.db.execute("UPDATE jobs SET state='RUNNING',dispatch_dir=? WHERE plan_id=?", (str(folder), p.id))
    co.db.commit()
    assert "awaiting termination" in co.stop(p.id)[0]
    co.resume(p.id)
    assert co.plan(p.id).jobs[0].state == "RUNNING"
    assert (folder / "worker.py").read_text() == "original entry point"
    assert not (folder / "legacy-fenced").exists()


@pytest.mark.parametrize("operation", ["tick", "stop", "resume"])
@pytest.mark.parametrize("artifact", ["report", "patch"])
def test_bug12721_scheduler_retries_incomplete_artifact_transfer(co, worker_case, tmp_path, operation, artifact):
    machine, p = writing_case(co, worker_case, tmp_path, "fixed")
    agent = write_executable(tmp_path / "agent", "#!/bin/sh\necho partial > added.txt\necho report\nexit 1\n")
    co.config = replace(co.config, agents={**co.config.agents, "fakeagent": replace(
        co.config.agents["fakeagent"], command=str(agent), output_file="review.txt")})
    original = co._run_remote
    with mock.patch.object(co, "_run_remote", side_effect=lambda m, c, *a, **kw:
                           (255, "", "lost") if "nohup setsid" in c else original(m, c, *a, **kw)):
        assert co._dispatch(p, p.jobs[0]) is None
    j = co.plan(p.id).jobs[0]
    folder = Path(j.dispatch_dir)
    result = worker.execute_job(json.loads((folder / "payload.json").read_text()), folder)
    assert result["state"] == "FAILED" and result["wip"]["patch"]
    (folder / "result.json").write_text(json.dumps(result))
    assert co._worker_state(j) == "dead"

    def broken(m, command, *args, **kwargs):
        if artifact == "report" and command.startswith("cat ") and "review.txt" in command:
            return 255, "", "transport unavailable"
        if artifact == "patch" and command.startswith("base64 "):
            return 255, "", "transport unavailable"
        return original(m, command, *args, **kwargs)

    with mock.patch.object(co, "_run_remote", side_effect=broken):
        if operation == "tick":
            co.tick()
        elif operation == "stop":
            co.stop(p.id)
            co.tick()
        else:
            co.resume(p.id)
        current = co.plan(p.id).jobs[0]
        assert current.state == "RUNNING" and current.attempt == 0
        assert co.job_result(current) is None
    co.tick()
    final = co.plan(p.id).jobs[0]
    saved = co.job_result(final)
    assert final.state == "FAILED" and saved["error"] == result["error"]
    assert saved["output_collected_attempt"] == 0
    assert (co._job_dir(p.id, "J1") / saved["wip"]["patch"]).is_file()


@pytest.mark.parametrize("historical_state", ["DONE", "FAILED"])
def test_bug12722_resume_preserves_historical_reserved_identifier_without_allowing_new_allocations(co, historical_state):
    p, _ = co.create_plan("inspect feature", preview={"jobs": [job(), job("J2", depends_on=["J1"])]})
    folder = co.plan_dir(p.id)
    (folder / "J1").rename(folder / "planner-old")
    co.db.execute("UPDATE jobs SET id=?,state=? WHERE id=?", (f"{p.id}:planner-old", historical_state, p.jobs[0].id))
    co.db.execute("UPDATE jobs SET state='FAILED',depends_on_json='[\"planner-old\"]' WHERE id=?", (p.jobs[1].id,))
    co.db.commit()
    restarted = Coordinator(co.config)
    try:
        restarted.resume(p.id)
        jobs = {j.short_id: j for j in restarted.plan(p.id).jobs}
        assert jobs["planner-old"].state == ("DONE" if historical_state == "DONE" else "QUEUED")
        assert jobs["J2"].state == "QUEUED"
        rejected, interpretation = restarted.create_plan("inspect", preview={"jobs": [job("planner-old")]})
        assert rejected.state == "FAILED" and not rejected.jobs and interpretation.error
    finally:
        restarted.close()


def test_bug12723_restart_after_baseline_collection_polls_same_review_without_another_attempt(loop_case):
    co = loop_case.coordinator
    p = plan(co)
    sha = "a" * 40
    run = scenario_runs.enqueue(co, "loop", "default", "feature", context={"head_sha": sha})
    task = scenario_runs.claim(co, "review")
    driver = loop_driver.LoopDriver(co)
    driver._track_plan(task, p.id, {})
    driver._pool.shutdown()
    folder = co._job_dir(p.id, "J1")
    report = co._review_dir(p.id, "J1")
    report.mkdir(parents=True)
    (report / "review.txt").write_text(f"REVIEW_SEVERITIES: CRITICAL=0 HIGH=0 MEDIUM=0 LOW=0\nREVIEW_SHA: {sha}")
    result = {"plan_id": p.id, "job_id": "J1", "machine": p.jobs[0].machine, "state": "DONE",
              "output_artifact": "review.txt", "attempt": 0, "dispatch_id": "attempt-0-" + "a" * 32}
    (folder / "result.json").write_text(json.dumps(result))
    co.db.execute("UPDATE jobs SET state='DONE',result_path=?,dispatch_dir=? WHERE plan_id=?",
                  (str(folder / "result.json"), str(folder / result["dispatch_id"]), p.id))
    co.db.execute("UPDATE plans SET state='DONE' WHERE id=?", (p.id,))
    co.db.execute("ALTER TABLE jobs DROP COLUMN launch_protocol")
    co.db.commit()
    restarted = Coordinator(co.config)
    recovered = loop_driver.LoopDriver(restarted)
    try:
        recovered._recover()
        with mock.patch.object(recovered, "_retry_or_fail") as retry, \
                mock.patch.object(loop_adapters, "start_review") as dispatch:
            assert recovered._poll() == 1
        retry.assert_not_called()
        dispatch.assert_not_called()
        history = scenario_runs.history(restarted, run["id"])
        assert history[-1]["outcome"] == "reported"
        assert restarted.plan(p.id).jobs[0].attempt == 0
    finally:
        recovered._pool.shutdown()
        restarted.close()


def test_bug12723_current_protocol_cannot_consume_an_uncollected_shared_report(co):
    p = plan(co)
    folder = co._job_dir(p.id, "J1")
    report = co._review_dir(p.id, "J1")
    report.mkdir(parents=True)
    (report / "review.txt").write_text('REVIEW_SEVERITIES: CRITICAL=0 HIGH=0 MEDIUM=0 LOW=0')
    (folder / "result.json").write_text(json.dumps({"state": "DONE", "output_artifact": "review.txt"}))
    co.db.execute("UPDATE jobs SET state='DONE',result_path=?,launch_protocol='flock-v1' WHERE plan_id=?",
                  (str(folder / "result.json"), p.id))
    co.db.execute("UPDATE plans SET state='DONE' WHERE id=?", (p.id,))
    co.db.commit()
    success, evidence, _ = loop_adapters.collect_review(co, p.id)
    assert not success and "has not been collected" in evidence["error"]


def test_bug12717_repeated_legacy_stop_preserves_worker_during_terminal_capture(co, tmp_path):
    machine = co.config.machine("localtest")
    machine = replace(machine, remote_state_dir=str(tmp_path / "remote"))
    co.config = replace(co.config, machines={machine.name: machine},
                        worker=replace(co.config.worker, job_process_grace_seconds=0))
    p = plan(co, mode="code", branch="feature")
    folder = co._remote_job_dir(p.id, machine, "J1")
    folder.mkdir(parents=True)
    payload = co._payload(p, p.jobs[0], "inspect feature", "inspect", machine)
    (folder / "payload.json").write_text(json.dumps(payload))
    ready_path, capture_path, release_path = (tmp_path / name for name in ("ready", "capture", "release"))
    ready, capture, release = (_fifo(path) for path in (ready_path, capture_path, release_path))
    entry = folder / "worker.py"
    entry.write_text("import signal,sys\n"
        "def stop(*_):\n"
        "    signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        f"    open({str(capture_path)!r}, 'w').write('capture')\n"
        f"    open({str(release_path)!r}).read(1)\n"
        "    sys.exit(0)\n"
        "signal.signal(signal.SIGTERM, stop)\n"
        f"open({str(ready_path)!r}, 'w').write('ready')\n"
        "signal.pause()\n")
    process = subprocess.Popen([sys.executable, "worker.py", "--payload", "payload.json"], cwd=folder,
                               start_new_session=True)
    handle = os.pidfd_open(process.pid)
    co.db.execute("UPDATE jobs SET state='RUNNING',dispatch_dir=? WHERE plan_id=?", (str(folder), p.id))
    co.db.commit()
    try:
        _ready(ready)
        assert "awaiting termination" in co.stop(p.id)[0]
        _ready(capture)
        current = co.plan(p.id).jobs[0]
        assert current.launch_protocol == "legacy-fenced-v1"
        for _ in range(2):
            co.tick()
            co.stop(p.id)
            assert co.plan(p.id).jobs[0].state == "RUNNING"
            assert not select.select([handle], [], [], 0)[0]
        # A terminal file written before capture finishes still cannot release
        # this upgraded dispatch's ownership while its worker remains alive.
        (folder / "result.json").write_text(json.dumps({**payload, "state": "STOPPED"}))
        co.tick()
        assert co.plan(p.id).jobs[0].state == "RUNNING"
        os.write(release, b"x")
        _exit(handle)
        co.tick()
        assert co.plan(p.id).jobs[0].state == "RUNNING"
        assert co.plan(p.id).jobs[0].stop_requested
        co.resume(p.id)
        assert co.plan(p.id).jobs[0].attempt == 0
        assert co._worker_state(co.plan(p.id).jobs[0]) == "unknown"
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()
        for fd in (handle, ready, capture, release):
            os.close(fd)


def test_bug12719_marker_scan_rejects_process_birth_changed_while_reading_environment(tmp_path):
    from tessallite_bot import job_sweep
    ready_path = tmp_path / "ready"
    ready = _fifo(ready_path)
    process = subprocess.Popen([sys.executable, '-c',
        f"import signal; open({str(ready_path)!r},'w').write('ready'); signal.pause()"],
        env={**os.environ, job_sweep.MARKER: str(tmp_path)})
    _ready(ready)
    birth = job_sweep.process_birth(process.pid)
    original = job_sweep.process_birth
    reads = 0

    def recycled(pid):
        nonlocal reads
        if pid == process.pid:
            reads += 1
            return birth if reads == 1 else {**birth, "start": "changed"}
        return original(pid)

    try:
        with mock.patch.object(job_sweep, 'process_birth', side_effect=recycled):
            evidence = job_sweep.marked_process_evidence(str(tmp_path), strict=True)
        assert reads >= 2 and not evidence
        assert process.poll() is None
    finally:
        process.kill()
        process.wait()
        os.close(ready)


def test_bug12717_legacy_stop_does_not_signal_process_merely_mentioning_worker(co, tmp_path):
    machine = co.config.machine("localtest")
    machine = replace(machine, remote_state_dir=str(tmp_path / "remote"))
    co.config = replace(co.config, machines={machine.name: machine})
    p = plan(co, mode="code", branch="feature")
    folder = co._remote_job_dir(p.id, machine, "J1")
    folder.mkdir(parents=True)
    payload = co._payload(p, p.jobs[0], "inspect feature", "inspect", machine)
    (folder / "payload.json").write_text(json.dumps(payload))
    (folder / "worker.py").write_text("raise SystemExit(0)\n")
    process = subprocess.Popen([sys.executable, '-c', 'import signal; signal.pause()', 'worker.py'], cwd=folder)
    co.db.execute("UPDATE jobs SET state='RUNNING',dispatch_dir=? WHERE plan_id=?", (str(folder), p.id))
    co.db.commit()
    try:
        co.stop(p.id)
        assert co.plan(p.id).jobs[0].state == "RUNNING"
        assert co.plan(p.id).jobs[0].stop_requested
        assert co._worker_state(co.plan(p.id).jobs[0]) == "unknown"
        assert process.poll() is None
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()
