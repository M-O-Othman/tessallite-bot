"""Permanent guards for Bug-12704 through Bug-12709."""
import json
import fcntl
import os
from dataclasses import replace
from pathlib import Path
import select
import signal
import subprocess
import sys
from contextlib import nullcontext
from unittest import mock

import pytest

from tessallite_bot import conversation, fleet, loop_adapters, task_ledger, team_changes, team_names
from tessallite_bot.config_sections import OperatorConfig
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.models import ConfigError
from tessallite_bot.tests.dispatch_cleanup import DispatchCleanup
from tessallite_bot.planner import validate_jobs
from tessallite_bot.tests.test_enhancement_review import co, job, plan
from tessallite_bot.tests.test_orchestrator import write_executable
from tessallite_bot.tests.test_retry_review import worker_case
from tessallite_bot.tests.test_retry_upgrade_review import run_attempt, writing_case


def test_bug12704_failed_clean_then_high_report_transfer_failure_cannot_approve(co, worker_case, tmp_path):
    machine, p = writing_case(co, worker_case, tmp_path, "fixed")
    co.config = replace(co.config, agents={**co.config.agents, "fakeagent": replace(
        co.config.agents["fakeagent"], output_file="review.txt", require_nonempty_output=True)})
    sha = "a" * 40
    clean = f"REVIEW_SEVERITIES: CRITICAL=0 HIGH=0 MEDIUM=0 LOW=0\nREVIEW_SHA: {sha}"
    high = clean.replace("HIGH=0", "HIGH=1")
    first = run_attempt(co, p, machine, f"#!/bin/sh\necho '{clean}'\nexit 1\n")
    assert first["state"] == "FAILED"
    root = co._review_dir(p.id, "J1")
    old_report = root / "attempt-0" / "review.txt" if (root / "attempt-0").is_dir() else root / "review.txt"
    assert old_report.read_text().strip() == clean
    # Also retain the shared filename that a pre-upgrade collector produced.
    (co._review_dir(p.id, "J1") / "review.txt").write_text(clean)
    co.resume(p.id)
    retried = co.plan(p.id)
    remote_run = co._run_remote

    def broken_transfer(m, command, *args, **kwargs):
        if command.startswith("cat ") and "review.txt" in command:
            return 255, "", "artifact transfer failed"
        return remote_run(m, command, *args, **kwargs)

    # Execute the successful current worker; fail only the report transport.
    agent = write_executable(tmp_path / "high-review", f"#!/bin/sh\necho '{high}'\n")
    co.config = replace(co.config, agents={**co.config.agents, "fakeagent": replace(
        co.config.agents["fakeagent"], command=str(agent))})
    payload = co._payload(retried, retried.jobs[0], "inspect feature", "review", machine)
    from tessallite_bot.worker import execute_job
    remote = co._remote_job_dir(p.id, machine, "J1")
    current = execute_job(payload, remote)
    assert current["state"] == "DONE", current
    (remote / "result.json").write_text(json.dumps(current))
    co.db.execute("UPDATE jobs SET state='RUNNING' WHERE plan_id=?", (p.id,))
    co.db.commit()
    with mock.patch.object(co, "_run_remote", side_effect=broken_transfer):
        assert not co._collect_job_result(co.plan(p.id), co.plan(p.id).jobs[0])
    assert co.job_result(co.plan(p.id).jobs[0]) is None
    assert not loop_adapters.collect_review(co, p.id, sha)[0]
    assert co._collect_job_result(co.plan(p.id), co.plan(p.id).jobs[0])
    co.db.commit()
    co._sync_plan_state(co.plan(p.id))
    success, evidence, _ = loop_adapters.collect_review(co, p.id, sha)
    assert success and evidence["counts"]["HIGH"] == 1
    assert Path(evidence["report"]) == co._review_dir(p.id, "J1", 1) / "review.txt"
    assert old_report.read_text().strip() == clean


@pytest.mark.parametrize("failure", ["never_started", "died_without_result"])
@pytest.mark.parametrize("recovery", ["collection", "stop", "resume"])
def test_bug12705_pidless_launch_recovers_after_reconnection_and_restart(co, failure, recovery):
    p = plan(co, mode="code", branch="feature")
    remote_run = co._run_remote
    launches = []

    def no_ack(m, command, *args, **kwargs):
        if "nohup setsid" in command:
            launches.append(command)
            return 255, "", "launch acknowledgement lost"
        return remote_run(m, command, *args, **kwargs)

    with mock.patch.object(co, "_run_remote", side_effect=no_ack):
        assert co._dispatch(p, p.jobs[0]) is None
    uncertain = co.plan(p.id).jobs[0]
    folder = Path(uncertain.dispatch_dir)
    assert uncertain.remote_pid is None
    if failure == "died_without_result":
        # A real launcher records its PID/birth then execs a worker that dies.
        (folder / "worker.py").write_text("raise SystemExit(23)\n")
        completed = subprocess.run([sys.executable, "launch.py", "run"], cwd=folder, check=False)
        assert completed.returncode == 23
        assert json.loads((folder / "launch.json").read_text())["children_reaped"] is True
    with mock.patch.object(co, "_run_remote", return_value=(255, "", "offline")):
        if recovery == "stop":
            assert "awaiting termination" in co.stop(p.id)[0]
        co.resume(p.id)
        co._collect_results(co.plan(p.id))
    assert co.plan(p.id).jobs[0].state == "RUNNING"
    assert fleet.branch_owner(co.db, co.config, "default", "feature", "other") == uncertain.id
    restarted = Coordinator(co.config)
    try:
        if recovery == "resume":
            restarted.resume(p.id)
            assert restarted.plan(p.id).jobs[0].state == "QUEUED"
        else:
            restarted._collect_results(restarted.plan(p.id))
            assert restarted.plan(p.id).jobs[0].state == ("STOPPED" if recovery == "stop" else "FAILED")
            assert fleet.branch_owner(restarted.db, restarted.config, "default", "feature", "other") is None
            restarted.resume(p.id)
        current = restarted.plan(p.id).jobs[0]
        assert current.state == "QUEUED" and current.attempt == 1 and current.dispatch_dir is None
        fence = json.loads((folder / "launch.json").read_text())
        assert fence["state"] == "terminated" and fence["dispatch_id"] == folder.name
        # Even a delayed copy of the original launch cannot start after recovery.
        delayed = subprocess.run([sys.executable, "launch.py", "run"], cwd=folder, check=False)
        assert delayed.returncode == 1
        assert len(launches) == 1
        assert restarted._dispatch(restarted.plan(p.id), current) is None
        assert restarted.plan(p.id).jobs[0].dispatch_dir != str(folder)
    finally:
        # Stop any fresh detached worker started by the last assertion.
        restarted.stop(p.id)
        restarted.close()


@pytest.mark.parametrize("fail_after_ready", [False, True])
def test_bug12705_lost_ack_live_worker_is_verified_and_stoppable_without_pid(co, worker_case, tmp_path, fail_after_ready):
    machine, p = writing_case(co, worker_case, tmp_path, "fixed")
    ready_path, release_path = tmp_path / "ready", tmp_path / "release"
    for path in (ready_path, release_path):
        os.mkfifo(path)
    agent = write_executable(tmp_path / "waiting-agent", "#!/usr/bin/env python3\nfrom pathlib import Path\n"
        f"Path({str(ready_path)!r}).write_text('ready')\n"
        f"with open({str(release_path)!r}) as stream: stream.read(1)\n")
    co.config = replace(co.config, agents={**co.config.agents, "fakeagent": replace(
        co.config.agents["fakeagent"], command=str(agent))})
    original = co._run_remote
    launched = []

    def lose_ack(m, command, *args, **kwargs):
        reply = original(m, command, *args, **kwargs)
        if "nohup setsid" in command:
            assert reply[0] == 0, reply
            launched.append(int(reply[1].strip()))
            return 255, "", "reply lost"
        return reply

    injected = AssertionError("Bug-12773: injected failure after readiness")
    expectation = pytest.raises(AssertionError) if fail_after_ready else nullcontext()
    with expectation as raised, DispatchCleanup(co, p.id) as cleanup:
        ready = cleanup.descriptor(os.open(ready_path, os.O_RDWR | os.O_NONBLOCK))
        cleanup.descriptor(os.open(release_path, os.O_RDWR | os.O_NONBLOCK))
        with mock.patch.object(co, "_run_remote", side_effect=lose_ack):
            assert co._dispatch(p, p.jobs[0]) is None
        assert select.select([ready], [], [], 10)[0]
        os.read(ready, 5)
        process_fd = cleanup.watch(launched[0])
        restarted = cleanup.controller(Coordinator(co.config))
        if fail_after_ready:
            raise injected
        j = restarted.plan(p.id).jobs[0]
        assert j.remote_pid is None and restarted._worker_state(j) == "alive"
        restarted.resume(p.id)
        assert restarted.plan(p.id).jobs[0].attempt == 0
        restarted.stop(p.id)
        assert select.select([process_fd], [], [], 15)[0]
        restarted._collect_results(restarted.plan(p.id))
        assert restarted.plan(p.id).jobs[0].state == "STOPPED"
        restarted.resume(p.id)
        assert restarted.plan(p.id).jobs[0].attempt == 1
    if fail_after_ready:
        assert raised.value is injected and not getattr(injected, "__notes__", [])
        cleanup.assert_released(3)  # worker, agent, supervisor


@pytest.mark.parametrize("fault", ["payload", "receipt", "birth"])
def test_bug12705_unverified_dispatch_or_process_never_authorizes_stop(co, fault):
    from tessallite_bot.launch import _birth, identity
    p = plan(co, mode="code", branch="feature")
    original = co._run_remote
    with mock.patch.object(co, "_run_remote", side_effect=lambda m, c, *a, **kw:
                           (255, "", "lost reply") if "nohup setsid" in c else original(m, c, *a, **kw)):
        assert co._dispatch(p, p.jobs[0]) is None
    j = co.plan(p.id).jobs[0]
    folder = Path(j.dispatch_dir)
    payload = json.loads((folder / "payload.json").read_text())
    receipt = {**identity(payload), "state": "running", **_birth(os.getpid())}
    if fault == "payload":
        payload["dispatch_id"] = "unrelated"
        (folder / "payload.json").write_text(json.dumps(payload))
    elif fault == "receipt":
        receipt["dispatch_id"] = "unrelated"
    else:
        receipt["start"] = "0"
    (folder / "launch.json").write_text(json.dumps(receipt))
    with (folder / "launch.lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert co._worker_state(j) == "unknown"
        assert "awaiting termination" in co.stop(p.id)[0]
        co.resume(p.id)
        assert co.plan(p.id).jobs[0].state == "RUNNING"
    assert json.loads((folder / "launch.json").read_text()) == receipt


@pytest.mark.parametrize("ending", ["stop", "failure"])
@pytest.mark.parametrize("history_fault", [None, "other_job", "wrong_executor", "wrong_machine", "saved_limit",
                                         "preferred_changed", "revoked_harness"])
def test_bug12707_baseline_handover_recovers_only_job_linked_authority(co, ending, history_fault):
    first = co.config.machine("localtest")
    second = replace(first, name="alternate")
    bots = {name: OperatorConfig(name=name, display_name=name, avatar="", machine=machine,
                                allowed_harnesses=("fakeagent",), preferred_harness="fakeagent", description="")
            for name, machine in (("firstbot", first.name), ("nextbot", second.name))}
    co.config = replace(co.config, machines={first.name: first, second.name: second}, operators=bots,
                        validation=replace(co.config.validation, require_plan_mentions_machine=True))
    p, _ = co.create_plan("firstbot inspect feature", preview={"jobs": [job(operator="firstbot")]},
                          constraints={"machines": [first.name]} if history_fault == "saved_limit" else None)
    handover = team_changes.departure(co, "firstbot")
    # Execute the baseline hand_on writer (3f7854e), before placement_json existed.
    co.db.execute("ALTER TABLE jobs DROP COLUMN placement_json")
    co.db.execute("UPDATE jobs SET operator=?, machine=?, agent=? WHERE id=? AND state='QUEUED'",
                  ("nextbot", second.name, "fakeagent", p.jobs[0].id))
    for item in handover["tasks"]:
        task_ledger.change(co.db, item["task"], owner=item["to"], executor=item["to"],
                           progress="Handed over from firstbot, who left the team", actor="team change", strict=False)
    conversation.state_set(co.db, team_names.RETIRED_KEY, json.dumps({"firstbot": "firstbot"}))
    if history_fault == "other_job":
        co.db.execute("UPDATE work_task_history SET task_id='unrelated' WHERE actor='team change'")
    elif history_fault == "wrong_executor":
        co.db.execute("UPDATE work_task_history SET detail_json=json_set(detail_json,'$.executor','other') "
                      "WHERE actor='team change'")
    elif history_fault == "wrong_machine":
        co.db.execute("UPDATE jobs SET machine=? WHERE plan_id=?", (first.name, p.id))
    if ending == "stop":
        co.db.execute("UPDATE jobs SET state='STOPPED' WHERE plan_id=?", (p.id,))
    else:
        path = co._write_result(p.id, "J1", second.name, "fakeagent", "FAILED", "agent failed")
        co.db.execute("UPDATE jobs SET state='FAILED',result_path=? WHERE plan_id=?", (path, p.id))
    co.db.commit()
    replacement = bots["nextbot"]
    if history_fault in {"preferred_changed", "revoked_harness"}:
        second = replace(second, agents=(*second.agents, "fakeplanner"))
        replacement = replace(replacement, preferred_harness="fakeplanner",
                              allowed_harnesses=("fakeagent", "fakeplanner") if history_fault == "preferred_changed"
                              else ("fakeplanner",))
    co.config = replace(co.config, machines={first.name: first, second.name: second},
                        operators={"nextbot": replacement})
    restarted = Coordinator(co.config)
    try:
        restarted.resume(p.id)
        retried = restarted.plan(p.id).jobs[0]
        authorized = history_fault in {None, "preferred_changed"}
        assert retried.state == ("QUEUED" if authorized else "BLOCKED")
        if authorized:
            assert retried.machine_intent == retried.machine == second.name
            evidence = json.loads(restarted.db.execute("SELECT placement_json FROM jobs WHERE id=?",
                                                      (retried.id,)).fetchone()[0])
            assert evidence["operator"] == "nextbot" and evidence["history_task"]
    finally:
        restarted.close()


@pytest.mark.parametrize("reserved", ["passes.json", "original-workplan.md", "constraints.json", "interpreted-jobs.json",
                                     "interpretation-error.txt", "followup-error.txt", "amendments", "reviews", "planner",
                                     "planner-1", "planner-followup-2"])
def test_bug12708_rejects_entire_batch_without_runnable_partial_plan(co, reserved):
    payload = {"jobs": [job("J2"), job(reserved)]}
    checked, problems = validate_jobs(co.config, payload, "inspect feature")
    assert checked == [] and problems
    p, interpretation = co.create_plan("inspect feature", preview=payload)
    assert p.state == "FAILED" and p.jobs == [] and interpretation.error
    assert json.loads((co.plan_dir(p.id) / "passes.json").read_text()) == {"passes": 1}
    assert (co.plan_dir(p.id) / "original-workplan.md").read_text() == "inspect feature"
    assert not (co.plan_dir(p.id) / "J2").exists()
    with mock.patch.object(co, "_dispatch") as dispatch:
        co.tick()
    dispatch.assert_not_called()
    existing = plan(co)
    co.stop(existing.id)
    before = (co.plan_dir(existing.id) / "passes.json").read_bytes()
    with mock.patch("tessallite_bot.planner.run_agent", return_value=mock.Mock(
            exit_code=0, message=json.dumps(payload))):
        amended, result = co.amend(existing.id, "inspect more")
    assert result.error and len(amended.jobs) == 1 and amended.state == "STOPPED"
    assert (co.plan_dir(existing.id) / "passes.json").read_bytes() == before
    with mock.patch.object(co, "_dispatch") as dispatch:
        co.tick()
    dispatch.assert_not_called()


def test_bug12708_insertion_preflights_all_artifact_collisions(co):
    p = plan(co)
    root = co.plan_dir(p.id)
    (root / "J3").write_text("existing metadata")
    jobs, _ = validate_jobs(co.config, {"jobs": [job("J2"), job("J3")]}, "inspect")
    with pytest.raises(ConfigError, match="collides"):
        co._insert_jobs(p.id, jobs)
    co.db.commit()
    assert len(co.plan(p.id).jobs) == 1 and not (root / "J2").exists()
    assert (root / "J3").read_text() == "existing metadata"


@pytest.mark.parametrize("prompt_via", ["stdin", "arg", "file"])
def test_bug12709_output_named_prompt_preserves_current_input(co, worker_case, tmp_path, prompt_via):
    machine, p = writing_case(co, worker_case, tmp_path, "fixed")
    script = "#!/usr/bin/env python3\nimport sys\nfrom pathlib import Path\n"
    if prompt_via == "stdin":
        script += "prompt = sys.stdin.read()\n"
    elif prompt_via == "arg":
        script += "prompt = sys.argv[1]\n"
    else:
        script += "prompt = Path(sys.argv[1]).read_text()\n"
    script += "assert prompt == 'continue', repr(prompt)\nprint('current result')\n"
    co.config = replace(co.config, agents={**co.config.agents, "fakeagent": replace(
        co.config.agents["fakeagent"], prompt_via=prompt_via, output_file="prompt.txt", require_nonempty_output=True,
        args=("{prompt_file}",) if prompt_via == "file" else ())})
    remote = co._remote_job_dir(p.id, machine, "J1")
    remote.mkdir(parents=True, exist_ok=True)
    (remote / "prompt.txt").write_text("stale output")
    (remote / "agent-message.txt").write_text("stale message")
    result = run_attempt(co, p, machine, script)
    assert result["state"] == "DONE", result
    assert result["agent_message"].strip() == "current result"
