"""Integration review regressions: dispatch identity, upgrades and retry recovery."""
import json
import os
import select
import signal
import subprocess
import sys
from contextlib import nullcontext
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest import mock

import pytest
from fastapi.testclient import TestClient

from tessallite_bot import events, team_changes, worker
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.tests.dispatch_cleanup import DispatchCleanup
from tessallite_bot.tests.test_enhancement_review import co, job, plan
from tessallite_bot.tests.test_loop import _git
from tessallite_bot.tests.test_orchestrator import write_executable
from tessallite_bot.tests.test_retry_followup_review import utc_day
from tessallite_bot.tests.test_retry_review import worker_case
from tessallite_bot.tests.test_retry_upgrade_review import run_attempt, writing_case
from tessallite_bot.web.app import create_app
from tessallite_bot.wip_carry import save_wip


def publish_baseline(co, p, machine, *, branch=None, short_id="J1", state="FAILED"):
    """Allocate work and emit the result shape used before attempt/branch fields.

    Mirrors the baseline writer at 3f7854e: dedicated worktree, real edits,
    command evidence, SHAs and WIP, without the later ownership fields.
    """
    j = co.plan(p.id).jobs[0]
    branch = branch or j.branch
    worktree = Path(machine.worktree_root) / f"{p.id}_{short_id}"
    worktree.parent.mkdir(parents=True, exist_ok=True)
    _git("worktree", "add", "-b", branch, str(worktree), "master", cwd=machine.repo)
    sha = _git("rev-parse", "HEAD", cwd=worktree)
    (worktree / "added.txt").write_text("unfinished")
    remote = co._remote_job_dir(p.id, machine, short_id)
    remote.mkdir(parents=True, exist_ok=True)
    result = {"plan_id": p.id, "job_id": short_id, "machine": machine.name,
              "agent": j.agent, "mode": j.mode, "state": state,
              "start_sha": sha, "end_sha": sha, "worktree": str(worktree),
              "commands": [{"argv": ["<agent>", j.agent], "exit_code": 1, "output": ""}],
              "artifacts": [], "error": "agent exited with code 1",
              "started_utc": "2026-01-02T01:00:00+00:00",
              "finished_utc": "2026-01-02T01:01:00+00:00",
              "wip": save_wip(str(worktree), sha, remote, 5_000_000)}
    (remote / "result.json").write_text(json.dumps(result))
    return result, remote


def test_bug12681_lost_launch_reply_retains_ownership_and_rejects_stale_results(co, worker_case, tmp_path):
    machine, p = writing_case(co, worker_case, tmp_path, "fixed")
    remote_run = co._run_remote
    launched = []

    def lose_reply(machine, command, *args, **kwargs):
        if "nohup setsid" in command:
            launched.append(command)
            # The remote accepted the launch; only the SSH acknowledgement was lost.
            return 255, "", "connection lost after launch"
        if "launch.py probe" in command:
            return 255, "", "connection unavailable"
        return remote_run(machine, command, *args, **kwargs)

    with mock.patch.object(co, "_run_remote", side_effect=lose_reply):
        assert co._dispatch(p, p.jobs[0]) is None
    first = co.plan(p.id).jobs[0]
    first_dir = Path(first.dispatch_dir)
    assert first.state == "RUNNING" and first.remote_pid is None
    restarted = Coordinator(co.config)
    try:
        with mock.patch.object(restarted, "_run_remote", side_effect=lose_reply):
            restarted.resume(p.id)
        current = restarted.plan(p.id).jobs[0]
        assert current.state == "RUNNING" and current.attempt == 0
        contender = plan(restarted, mode="code", branch="feature")
        with mock.patch.object(restarted, "_run_remote", side_effect=lose_reply), \
                mock.patch.object(restarted, "_dispatch") as dispatch:
            restarted.tick()
        dispatch.assert_not_called()
        assert restarted.plan(contender.id).jobs[0].state == "QUEUED"
        payload = json.loads((first_dir / "payload.json").read_text())
        payload["agent"]["command"] = str(write_executable(tmp_path / "fail", "#!/bin/sh\nexit 1\n"))
        result = worker.execute_job(payload, first_dir)
        assert result["state"] == "FAILED", result
        (first_dir / "result.json").write_text(json.dumps(result))
        assert restarted._collect_job_result(restarted.plan(p.id), current)
        restarted.db.commit()
        restarted.resume(p.id)
        second_plan = restarted.plan(p.id)
        with mock.patch.object(restarted, "_run_remote", side_effect=lambda m, c, *a, **kw:
                               (255, "", "lost") if "nohup setsid" in c else remote_run(m, c, *a, **kw)):
            assert restarted._dispatch(second_plan, second_plan.jobs[0]) is None
        second = restarted.plan(p.id).jobs[0]
        assert second.attempt == 1 and second.dispatch_dir != first.dispatch_dir
        # Even a stale result copied into the current folder cannot complete it.
        stale = {**result, "state": "DONE"}
        (Path(second.dispatch_dir) / "result.json").write_text(json.dumps(stale))
        assert not restarted._collect_job_result(restarted.plan(p.id), second)
        assert not restarted._collect_job_result(p, first)
        assert restarted.plan(p.id).jobs[0].state == "RUNNING"
        assert len(launched) == 1
    finally:
        restarted.close()


def test_bug12681_baseline_lost_reply_diagnostic_is_not_completion(co):
    p = plan(co, mode="code", branch="feature")
    path = co._write_result(p.id, "J1", p.jobs[0].machine, p.jobs[0].agent,
                            "BLOCKED", "cannot start worker on test: SSH reply lost")
    co.db.execute("UPDATE jobs SET state='BLOCKED',result_path=? WHERE plan_id=?", (path, p.id))
    co.db.commit()
    restarted = Coordinator(co.config)
    try:
        j = restarted.plan(p.id).jobs[0]
        assert j.state == "RUNNING" and j.attempt == 0
        contender = plan(restarted, mode="code", branch="feature")
        with mock.patch.object(restarted, "_collect_job_result", return_value=False), \
                mock.patch.object(restarted, "_dispatch") as dispatch:
            restarted.tick()
            restarted.resume(p.id)
        dispatch.assert_not_called()
        assert restarted.plan(contender.id).jobs[0].state == "QUEUED"
        assert restarted.plan(p.id).jobs[0].attempt == 0
    finally:
        restarted.close()


@pytest.mark.parametrize("fail_after_ready", [False, True])
def test_bug12681_real_worker_survives_lost_launch_reply_without_relaunch(co, worker_case, tmp_path, fail_after_ready):
    machine, p = writing_case(co, worker_case, tmp_path, "fixed")
    ready_path, release_path = tmp_path / "ready", tmp_path / "release"
    for path in (ready_path, release_path):
        os.mkfifo(path)
    agent = write_executable(tmp_path / "waiting-agent", "#!/usr/bin/env python3\nfrom pathlib import Path\n"
        f"Path({str(ready_path)!r}).write_text('ready')\n"
        f"with open({str(release_path)!r}) as stream: stream.read(1)\nraise SystemExit(1)\n")
    co.config = replace(co.config, agents={**co.config.agents, "fakeagent": replace(
        co.config.agents["fakeagent"], command=str(agent))})
    original = co._run_remote
    launched = []

    def launch_without_reply(m, command, *args, **kwargs):
        reply = original(m, command, *args, **kwargs)
        if "nohup setsid" in command:
            assert reply[0] == 0, reply
            launched.append(int(reply[1].strip()))
            return 255, "", "launch reply lost"
        return reply

    injected = AssertionError("Bug-12773: injected failure after readiness")
    expectation = pytest.raises(AssertionError) if fail_after_ready else nullcontext()
    with expectation as raised, DispatchCleanup(co, p.id) as cleanup:
        ready = cleanup.descriptor(os.open(ready_path, os.O_RDWR | os.O_NONBLOCK))
        release = cleanup.descriptor(os.open(release_path, os.O_RDWR | os.O_NONBLOCK))
        with mock.patch.object(co, "_run_remote", side_effect=launch_without_reply):
            assert co._dispatch(p, p.jobs[0]) is None
            assert select.select([ready], [], [], 10)[0]
            assert os.read(ready, 5) == b"ready"
            if fail_after_ready:
                raise injected
            co.resume(p.id)
            co.tick()
        assert len(launched) == 1
        current = co.plan(p.id).jobs[0]
        assert current.state == "RUNNING" and current.attempt == 0 and current.remote_pid is None
        process_fd = cleanup.watch(launched[0])
        os.write(release, b"x")
        assert select.select([process_fd], [], [], 15)[0]
        assert co._collect_job_result(co.plan(p.id), current)
        assert co.plan(p.id).jobs[0].state == "FAILED"
    if fail_after_ready:
        assert raised.value is injected and not getattr(injected, "__notes__", [])
        cleanup.assert_released(3)  # worker, agent, supervisor


def test_bug12681_resume_serializes_with_another_coordinators_collection(co):
    p = plan(co, mode="code", branch="feature")
    co.db.execute("UPDATE jobs SET state='RUNNING' WHERE plan_id=?", (p.id,))
    co.db.commit()
    other = Coordinator(co.config)
    collecting, release, resuming = Event(), Event(), Event()
    result = {"plan_id": p.id, "job_id": "J1", "machine": p.jobs[0].machine, "state": "FAILED",
              "commands": [{"argv": ["<agent>"], "exit_code": 1}]}
    original_lock = other._scheduler_lock

    def remote(machine, command, **kwargs):
        if "result.json" in command:
            collecting.set()
            assert release.wait(10)
            return 0, json.dumps(result), ""
        return 1, "", ""

    def retry_lock(**kwargs):
        resuming.set()
        return original_lock(**kwargs)

    try:
        with mock.patch.object(co, "_run_remote", side_effect=remote), \
                mock.patch.object(other, "_scheduler_lock", side_effect=retry_lock), \
                ThreadPoolExecutor(max_workers=2) as threads:
            collection = threads.submit(co.tick)
            assert collecting.wait(10)
            retry = threads.submit(other.resume, p.id)
            try:
                assert resuming.wait(10)
                current = other.plan(p.id).jobs[0]
                assert current.state == "RUNNING" and current.attempt == 0
            finally:
                release.set()
            collection.result(timeout=10)
            retry.result(timeout=10)
        j = other.plan(p.id).jobs[0]
        assert j.state == "QUEUED" and j.attempt == 1 and j.result_path is None
        archive = other.plan_dir(p.id) / "J1" / "attempts" / "0" / "result.json"
        assert json.loads(archive.read_text()) == result
    finally:
        release.set()
        other.close()


def test_bug12682_failed_review_then_empty_success_stays_blocked(co, worker_case, tmp_path):
    machine, p = writing_case(co, worker_case, tmp_path, "fixed")
    co.config = replace(co.config, agents={**co.config.agents, "fakeagent": replace(
        co.config.agents["fakeagent"], message_file=True, args=("{message_file}",),
        output_file="review.txt", require_nonempty_output=True)})
    first = run_attempt(co, p, machine, "#!/bin/sh\necho clean > \"$1\"\nexit 1\n")
    assert first["state"] == "FAILED" and first["agent_message"].strip() == "clean"
    co.resume(p.id)
    second = run_attempt(co, co.plan(p.id), machine, "#!/bin/sh\nexit 0\n")
    assert second["state"] == "BLOCKED" and "no output" in second["error"]
    assert not (co.plan_dir(p.id) / "J1" / "review.txt").read_text().strip()


@pytest.mark.parametrize("short_id", ["J.1", "_J1", "-J1", ".J1"])
@pytest.mark.parametrize("state", ["DONE", "RUNNING"])
def test_bug12683_baseline_ids_survive_startup_listing_and_collection(co, short_id, state):
    """Also guards Bug-12706: all bounded historical leading characters survive."""
    p = plan(co)
    folder = co.plan_dir(p.id) / short_id
    (co.plan_dir(p.id) / "J1").rename(folder)
    co.db.execute("UPDATE jobs SET id=?,state=? WHERE plan_id=?", (f"{p.id}:{short_id}", state, p.id))
    present = {row["name"] for row in co.db.execute("PRAGMA table_info(jobs)")}
    for column in ("attempt", "machine_intent", "needs_approval", "dispatch_dir", "placement_json"):
        if column in present:
            co.db.execute(f"ALTER TABLE jobs DROP COLUMN {column}")
    co.db.commit()
    restarted = Coordinator(co.config)
    try:
        upgraded = restarted.plan(p.id)
        assert upgraded.jobs[0].short_id == short_id
        assert any(item.id == p.id for item in restarted.plans())
        assert TestClient(create_app(restarted.config, restarted)).get("/api/plans").status_code == 200
        if state == "RUNNING":
            machine = restarted.config.machine(upgraded.jobs[0].machine)
            remote = restarted._remote_job_dir(p.id, machine, short_id)
            remote.mkdir(parents=True, exist_ok=True)
            (remote / "result.json").write_text(json.dumps({"plan_id": p.id, "job_id": short_id,
                "machine": machine.name, "state": "DONE", "commands": []}))
            assert restarted._collect_job_result(upgraded, upgraded.jobs[0])
            assert restarted.plan(p.id).jobs[0].state == "DONE"
    finally:
        restarted.close()


@pytest.mark.parametrize("fault", ["none", "foreign", "drift"])
def test_bug12684_baseline_dynamic_identity_is_recovered_only_for_its_own_worktree(co, worker_case, tmp_path, fault):
    machine, p = writing_case(co, worker_case, tmp_path, "dynamic")
    result, remote = publish_baseline(co, p, machine)
    assert "branch" not in result and "attempt" not in result
    if fault == "foreign":
        other = tmp_path / "unrelated-worktree"
        _git("worktree", "move", result["worktree"], str(other), cwd=machine.repo)
    elif fault == "drift":
        _git("commit", "--allow-empty", "-m", "unrelated", cwd=result["worktree"])
    assert co._collect_job_result(p, p.jobs[0])
    co.db.commit()
    co.resume(p.id)
    second = run_attempt(co, co.plan(p.id), machine, "#!/bin/sh\ntest -f added.txt\n")
    assert second["state"] == ("DONE" if fault == "none" else "BLOCKED"), second
    if fault == "foreign":
        assert _git("branch", "--show-current", cwd=other) == p.jobs[0].branch
    elif fault == "none":
        assert second["resume"]["applied"] and second["start_sha"] == result["end_sha"]


def test_bug12685_upgrade_collects_old_home_result_log_and_work(co, worker_case, tmp_path):
    machine, p = writing_case(co, worker_case, tmp_path, "dynamic")
    controller_home, remote_home = tmp_path / "controller-home", tmp_path / "worker-home"
    legacy = controller_home / "state" / "jobs" / p.id / "J1"
    machine = replace(machine, local=False, remote_state_dir="~/state")
    co.config = replace(co.config, machines={machine.name: machine})
    real_run = co._run_remote

    def remote_run(m, command, *args, **kwargs):
        if '"$HOME"' in command:
            return 0, str(remote_home), ""
        return real_run(replace(m, local=True), command, *args, **kwargs)

    with mock.patch.dict(os.environ, {"HOME": str(controller_home)}), \
            mock.patch.object(co, "_run_remote", side_effect=remote_run):
        assert co._remote_state_dir(machine) == remote_home / "state"
        # Build baseline artifacts in the path the old dispatcher actually used.
        with mock.patch.object(co, "_remote_job_dir", return_value=legacy):
            result, _ = publish_baseline(co, p, machine)
        payload = co._payload(p, p.jobs[0], "inspect feature", "continue", machine)
        (legacy / "payload.json").write_text(json.dumps({**payload, "repo": str(tmp_path / "unrelated-repo")}))
        assert co._legacy_dispatch_dir(p.jobs[0], machine) is None
        (legacy / "payload.json").write_text(json.dumps(payload))
        (legacy / "agent.log").write_text("old worker log\n")
        co.db.execute("UPDATE jobs SET state='RUNNING',remote_pid=999999 WHERE plan_id=?", (p.id,))
        co.db.commit()
        with mock.patch.object(co, "_worker_state", return_value="dead"):
            assert co._collect_results(co.plan(p.id)) == 1
        j = co.plan(p.id).jobs[0]
        assert j.state == "FAILED" and j.dispatch_dir == str(legacy)
        assert co._remote_job_dir(p.id, replace(machine, remote_state_dir="~/moved-state"), "J1") == legacy
        assert co.job_result(j)["error"] == result["error"]
        assert "old worker log" in co.logs(p.id)
        assert (co.plan_dir(p.id) / "J1" / "wip.patch").read_bytes() == (legacy / "wip.patch").read_bytes()
        # This artifact fixture has no running dispatch. Supply complete cleanup
        # evidence explicitly; historical result files alone no longer prove it.
        with mock.patch.object(co, "_dispatch_probe", return_value="dead"):
            co.resume(p.id)
        assert co._resume_work(co.plan(p.id), co.plan(p.id).jobs[0])["required"]
        receipt = co.plan_dir(p.id) / "J1" / "attempts" / "0" / "prepared.json"
        assert json.loads(receipt.read_text())["dispatch_dir"] == str(legacy)


@pytest.mark.parametrize("drift", [False, True])
def test_bug12686_fixed_retry_after_push_selects_patch_by_actual_sha(co, worker_case, tmp_path, drift):
    machine, p = writing_case(co, worker_case, tmp_path, "fixed")
    first = run_attempt(co, p, machine, "#!/bin/sh\necho committed > committed.txt\n"
        "git add committed.txt\ngit -c user.name=Test -c user.email=test@example.invalid commit -qm partial\n"
        "git push origin HEAD:feature\necho unfinished > added.txt\nexit 1\n")
    assert first["state"] == "FAILED" and first["end_sha"] != first["start_sha"]
    if drift:
        _git("checkout", "--detach", first["end_sha"], cwd=machine.repo)
        _git("commit", "--allow-empty", "-m", "unrelated", cwd=machine.repo)
        _git("push", "origin", "HEAD:feature", cwd=machine.repo)
    co.resume(p.id)
    second = run_attempt(co, co.plan(p.id), machine, "#!/bin/sh\ntest -f committed.txt && test -f added.txt\n")
    assert second["state"] == ("BLOCKED" if drift else "DONE"), second
    if not drift:
        assert second["resume"]["applied"] and second["start_sha"] == first["end_sha"]


@pytest.mark.parametrize("ending", ["stop", "failure"])
@pytest.mark.parametrize("valid_evidence", [False, True])
def test_bug12687_handover_updates_retry_intent_and_authorization(co, ending, valid_evidence):
    from tessallite_bot.config_sections import OperatorConfig
    first = co.config.machine("localtest")
    second = replace(first, name="alternate")
    bots = {name: OperatorConfig(name=name, display_name=name, avatar="", machine=machine,
                                allowed_harnesses=("fakeagent",), preferred_harness="fakeagent", description="")
            for name, machine in (("firstbot", first.name), ("nextbot", second.name))}
    co.config = replace(co.config, machines={first.name: first, second.name: second}, operators=bots,
                        validation=replace(co.config.validation, require_plan_mentions_machine=True))
    p, _ = co.create_plan("firstbot inspect feature", preview={"jobs": [job(operator="firstbot")]})
    assert p.jobs[0].state == "QUEUED"
    handover = team_changes.departure(co, "firstbot")
    co.config = replace(co.config, operators={"nextbot": bots["nextbot"]})
    team_changes.hand_on(co, handover)
    moved = co.plan(p.id).jobs[0]
    assert moved.machine == moved.machine_intent == second.name
    if ending == "stop":
        co.stop(p.id)
    else:
        path = co._write_result(p.id, "J1", second.name, moved.agent, "FAILED", "agent failed")
        co.db.execute("UPDATE jobs SET state='FAILED',result_path=? WHERE plan_id=?", (path, p.id))
        co.db.commit()
    if not valid_evidence:
        co.db.execute("UPDATE jobs SET placement_json=? WHERE plan_id=?",
                      (json.dumps({"operator": "nextbot", "machine": first.name, "agent": moved.agent}), p.id))
        co.db.commit()
    restarted = Coordinator(co.config)
    try:
        restarted.resume(p.id)
        retried = restarted.plan(p.id).jobs[0]
        assert retried.state == ("QUEUED" if valid_evidence else "BLOCKED")
        assert retried.operator == "nextbot" and retried.machine == second.name
    finally:
        restarted.close()


def test_bug12688_direct_resume_empty_plan_returns_actionable_400(co):
    p, _ = co.create_plan("uninterpretable", preview={"jobs": []})
    client = TestClient(create_app(co.config, co))
    response = client.post(f"/api/plans/{p.id}/resume")
    assert response.status_code == 400
    assert "amend or replan" in response.json()["detail"]
    assert co.plan(p.id).state == "FAILED"


def test_bug12673_stop_process_group_during_checkout_hook_can_resume(co, worker_case, tmp_path):
    machine, p = writing_case(co, worker_case, tmp_path, "dynamic")
    marker = tmp_path / "hook-started"
    os.mkfifo(marker)
    ready = os.open(marker, os.O_RDWR | os.O_NONBLOCK)
    hook = Path(machine.repo) / ".git" / "hooks" / "post-checkout"
    write_executable(hook, "#!/usr/bin/env python3\nfrom pathlib import Path\nimport signal\n"
                     f"Path({str(marker)!r}).write_text('ready')\nsignal.pause()\n")
    remote = co._remote_job_dir(p.id, machine, "J1")
    remote.mkdir(parents=True, exist_ok=True)
    payload = co._payload(p, p.jobs[0], "inspect feature", "continue", machine)
    payload_file = remote / "payload.json"
    payload_file.write_text(json.dumps(payload))
    from tessallite_bot import coordinator
    for name in coordinator.WORKER_MODULES:
        source = Path(coordinator.__file__).parent / name
        (remote / name).write_bytes(source.read_bytes())
    process = subprocess.Popen([sys.executable, "-m", "tessallite_bot.launch", "run"], cwd=remote,
                               start_new_session=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        # A pipe lets the parent wait for the actual hook, without timing guesses.
        assert select.select([ready], [], [], 10)[0]
        assert os.read(ready, 5) == b"ready"
        os.killpg(process.pid, signal.SIGTERM)
        _, stderr = process.communicate(timeout=15)
        assert process.returncode == 1, stderr.decode()
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
        hook.unlink(missing_ok=True)
        os.close(ready)
    result = json.loads((remote / "result.json").read_text())
    assert result["state"] == "STOPPED" and result["branch"] == p.jobs[0].branch
    assert co._collect_job_result(p, p.jobs[0])
    co.db.commit()
    co.resume(p.id)
    second = run_attempt(co, co.plan(p.id), machine, "#!/bin/sh\nexit 0\n")
    assert second["state"] == "DONE", second


@pytest.mark.parametrize("date_source", ["result", "event"])
def test_bug12674_legacy_job_first_named_after_creation_recovers_run_date(co, worker_case, tmp_path, date_source):
    machine, _ = writing_case(co, worker_case, tmp_path, "dynamic")
    co.config = replace(co.config, repositories={"default": replace(co.config.repositories["default"],
                                                                     branch_pattern="dated-{date}-{job_id}")})
    original_config = co.config
    co.config = replace(co.config, machines={machine.name: replace(machine, enabled=False)})
    with utc_day("2026-01-01T01:00:00"):
        p = plan(co, mode="code", branch_rule="dynamic")
    assert p.jobs[0].state == "BLOCKED" and p.jobs[0].branch is None
    co.config = original_config
    # The baseline first Resume named this branch on the following day.
    co.db.execute("UPDATE jobs SET state='RUNNING',branch='dated-20260102-J1' WHERE plan_id=?", (p.id,))
    co.db.commit()
    p = co.plan(p.id)
    result, _ = publish_baseline(co, p, machine)
    if date_source == "event":
        events.record(co.db, "job_started", plan_id=p.id, job_id=p.jobs[0].id, branch=p.jobs[0].branch)
        co.db.execute("UPDATE events SET utc='2026-01-02T01:00:00+00:00' WHERE job_id=? AND kind='job_started'",
                      (p.jobs[0].id,))
        result["started_utc"] = "2026-01-03T01:00:00+00:00"
        remote = co._remote_job_dir(p.id, machine, "J1")
        (remote / "result.json").write_text(json.dumps(result))
    assert co._collect_job_result(p, p.jobs[0])
    co.db.commit()
    inputs = co.plan_dir(p.id) / "J1" / "branch-inputs.json"
    inputs.unlink(missing_ok=True)
    with utc_day("2026-01-03T01:00:00"):
        co.resume(p.id)
    retried = co.plan(p.id)
    assert retried.jobs[0].state == "QUEUED", co.job_result(retried.jobs[0])
    assert json.loads(inputs.read_text())["date"] == "20260102"
    second = run_attempt(co, retried, machine, "#!/bin/sh\ntest -f added.txt\n")
    assert second["state"] == "DONE", second


def test_bug12675_preflight_failure_after_failover_uses_matching_cumulative_patch(co, worker_case, tmp_path):
    machine, p = writing_case(co, worker_case, tmp_path, "dynamic")
    co.db.execute("UPDATE jobs SET machine_intent='any' WHERE plan_id=?", (p.id,))
    co.db.commit()
    first = run_attempt(co, p, machine, "#!/bin/sh\necho committed > committed.txt\ngit add committed.txt\n"
        "git -c user.name=Test -c user.email=test@example.invalid commit -qm partial\nexit 1\n")
    alternate_repo = tmp_path / "alternate-repo"
    _git("clone", str(tmp_path / "origin.git"), str(alternate_repo))
    _git("checkout", "-b", "master", first["start_sha"], cwd=alternate_repo)
    alternate = replace(machine, name="alternate", repo=str(alternate_repo),
        worktree_root=str(tmp_path / "alternate-worktrees"), remote_state_dir=str(tmp_path / "alternate-remote"))
    co.config = replace(co.config, machines={machine.name: replace(machine, enabled=False), alternate.name: alternate})
    co.resume(p.id)
    co.db.execute("UPDATE jobs SET machine=? WHERE plan_id=?", (alternate.name, p.id))
    co.db.commit()
    with mock.patch.object(worker, "_agent_binary_available", return_value=False):
        second = run_attempt(co, co.plan(p.id), alternate, "#!/bin/sh\nexit 0\n")
    assert second["state"] == "BLOCKED" and second["resume"]["applied"] and not second["agent_started"]
    co.resume(p.id)
    co.db.execute("UPDATE jobs SET machine=? WHERE plan_id=?", (alternate.name, p.id))
    co.db.commit()
    third = run_attempt(co, co.plan(p.id), alternate, "#!/bin/sh\ntest -f committed.txt\n")
    assert third["state"] == "DONE" and third["start_sha"] == first["start_sha"], third
