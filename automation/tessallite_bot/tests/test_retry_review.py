"""Authorization, work preservation and ownership regressions for retry and merge recovery."""
import base64
import json
from dataclasses import replace
from pathlib import Path
from unittest import mock

import pytest

from tessallite_bot import loop_adapters, loop_driver, scenario_runs, worker
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.models import ConfigError
from tessallite_bot.planner import PlanInterpretation, validate_jobs
from tessallite_bot.tests import test_orchestrator as worker_helpers
from tessallite_bot.tests.test_enhancement_review import co, job, loop_case, merge_case, plan
from tessallite_bot.tests.test_loop import _git
from tessallite_bot.worker import execute_job


def test_f1_resume_keeps_an_explicit_unauthorized_assignment_blocked(co):
    co.config = replace(co.config, validation=replace(co.config.validation, require_plan_mentions_machine=True))
    p = plan(co, mode="code", branch="feature")
    assert p.jobs[0].state == "BLOCKED"
    co.resume(p.id)
    assert co.plan(p.id).state == "BLOCKED"
    assert co.plan(p.id).jobs[0].state == "BLOCKED"
    with mock.patch.object(co, "_dispatch") as dispatch:
        co.tick()
    dispatch.assert_not_called()


def test_f2_blocked_job_keeps_its_approval_requirement_after_restart_and_resume(co):
    machine = co.config.machines["localtest"]
    co.config = replace(co.config, machines={"localtest": replace(machine, enabled=False)})
    p = plan(co, mode="code", branch="feature", needs_approval=True)
    assert p.jobs[0].state == "BLOCKED"
    restarted = Coordinator(replace(co.config, machines={"localtest": machine}))
    try:
        restarted.resume(p.id)
        retried = restarted.plan(p.id)
        assert retried.jobs[0].state == "QUEUED"
        assert retried.jobs[0].approval == "required"
        with mock.patch.object(restarted, "_dispatch", return_value=None) as dispatch:
            assert restarted._dispatch_ready(retried) == 0
            dispatch.assert_not_called()
            restarted.approve(p.id, "J1")
            assert restarted._dispatch_ready(restarted.plan(p.id)) == 1
    finally:
        restarted.close()


@pytest.mark.parametrize("original", ["FAILED", "BLOCKED", "RUNNING"])
@pytest.mark.parametrize("termination", ["alive", "unknown", "dead"])
def test_f6_bug12747_terminal_result_requires_complete_dispatch_proof_despite_old_pid(co, original, termination):
    p = plan(co)
    path = co._write_result(p.id, "J1", "localtest", "fakeagent", "FAILED", "finished failure")
    co.db.execute("UPDATE jobs SET state=?,result_path=?,remote_pid=12345 WHERE plan_id=?", (original, path, p.id))
    co.db.commit()
    with mock.patch.object(co, "_worker_state", return_value="alive"), \
            mock.patch.object(co, "_dispatch_probe", return_value=termination) as proof:
        co.resume(p.id)
    proof.assert_called_once()
    current = co.plan(p.id).jobs[0]
    assert current.state == ("QUEUED" if termination == "dead" else "RUNNING")
    assert current.remote_pid == (None if termination == "dead" else 12345)
    assert current.attempt == (1 if termination == "dead" else 0)
    if termination != "dead":
        assert co.job_result(current)["error"] == "finished failure"


def test_f9_flexible_retry_can_move_to_a_second_eligible_worker(co):
    first = co.config.machines["localtest"]
    p = plan(co, machine="any")
    co.db.execute("UPDATE jobs SET machine='localtest',state='FAILED' WHERE plan_id=?", (p.id,))
    co.db.commit()
    co.config = replace(co.config, machines={"localtest": replace(first, enabled=False),
                                            "alternate": replace(first, name="alternate")})
    restarted = Coordinator(co.config)
    try:
        restarted.resume(p.id)
        assert restarted.plan(p.id).jobs[0].machine == "any"
        with mock.patch.object(restarted, "_dispatch", return_value=None) as dispatch:
            assert restarted._dispatch_ready(restarted.plan(p.id)) == 1
        assert dispatch.call_args.args[2].name == "alternate"
    finally:
        restarted.close()


@pytest.mark.parametrize("first_result", [False, True])
def test_f5_job_stop_turns_a_busy_lock_result_into_stopped(co, first_result):
    p = plan(co)
    co.db.execute("UPDATE jobs SET state='RUNNING',remote_pid=12345 WHERE plan_id=?", (p.id,))
    co.db.commit()
    calls = 0
    def collect(*args):
        nonlocal calls
        calls += 1
        if calls == 1 and not first_result:
            return False
        co.db.execute("UPDATE jobs SET state='QUEUED' WHERE plan_id=?", (p.id,))
        return True
    with mock.patch.object(co, "_collect_job_result", side_effect=collect), \
            mock.patch.object(co, "_worker_state", return_value="dead"), \
            mock.patch.object(co, "_run_remote", return_value=(0, "", "")):
        co.stop(p.id, "J1")
    assert co.plan(p.id).jobs[0].state == "STOPPED"
    assert not co.plan(p.id).jobs[0].stop_requested
    with mock.patch.object(co, "_dispatch") as dispatch:
        co.tick()
    dispatch.assert_not_called()


def test_f5_busy_lock_result_cannot_release_a_pending_stop_while_unreachable(co):
    p = plan(co)
    co.db.execute("UPDATE jobs SET state='RUNNING',remote_pid=12345 WHERE plan_id=?", (p.id,))
    co.db.commit()
    def collect(*args):
        co.db.execute("UPDATE jobs SET state='QUEUED' WHERE plan_id=?", (p.id,))
        return True
    with mock.patch.object(co, "_collect_job_result", side_effect=collect), \
            mock.patch.object(co, "_worker_state", return_value="unknown"), \
            mock.patch.object(co, "_run_remote", return_value=(255, "", "unreachable")):
        co.stop(p.id, "J1")
    assert co.plan(p.id).jobs[0].state == "RUNNING"
    assert co.plan(p.id).jobs[0].stop_requested


def test_f10_blocked_only_amendment_updates_a_completed_parent(co):
    p = plan(co)
    co.db.execute("UPDATE jobs SET state='DONE' WHERE plan_id=?", (p.id,))
    co.db.execute("UPDATE plans SET state='DONE' WHERE id=?", (p.id,))
    co.db.commit()
    jobs, _ = validate_jobs(co.config, {"jobs": [job("J2", agent="missing-agent")]}, "inspect")
    with mock.patch.object(co, "_interpret", return_value=PlanInterpretation(jobs=jobs, raw={})):
        updated, _ = co.amend(p.id, "inspect more")
    assert updated.state == "BLOCKED"
    assert updated.jobs[-1].state == "BLOCKED"


@pytest.mark.parametrize("unsafe", ["../outside", "absolute", "nested/../../outside"])
def test_f11_legacy_ids_cannot_escape_during_resume(co, tmp_path, unsafe):
    p = plan(co)
    outside = tmp_path / "outside"
    outside.mkdir()
    marker = outside / "result.json"
    marker.write_text("preserve")
    short_id = str(outside) if unsafe == "absolute" else unsafe
    co.db.execute("UPDATE jobs SET id=?,state='FAILED' WHERE plan_id=?", (f"{p.id}:{short_id}", p.id))
    co.db.commit()
    with pytest.raises(ConfigError, match="invalid job id"):
        co.resume(p.id)
    assert marker.read_text() == "preserve"
    assert not (outside / "attempts").exists()


@pytest.mark.parametrize("target", ["job", "attempts", "result.json"])
def test_f11_resume_rejects_symlinked_artifact_boundaries(co, tmp_path, target):
    import shutil
    p = plan(co)
    folder = co.plan_dir(p.id) / "J1"
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "result.json").write_text("preserve")
    if target == "job":
        shutil.rmtree(folder)
        folder.symlink_to(outside, target_is_directory=True)
    else:
        (folder / target).symlink_to(outside if target == "attempts" else outside / target)
    with pytest.raises(ConfigError, match="escapes"):
        co.resume(p.id)
    assert (outside / "result.json").read_text() == "preserve"


def test_f12_resume_rejects_a_zero_job_plan_without_activating_it(co):
    p, _ = co.create_plan("uninterpretable", preview={"jobs": []})
    assert p.state == "FAILED"
    with pytest.raises(ConfigError, match="no jobs"):
        co.resume(p.id)
    assert co.plan(p.id).state == "FAILED"


@pytest.fixture
def worker_case():
    case = worker_helpers.TestWorkerRepositoryGuards()
    case.setUp()
    yield case
    case.doCleanups()


@pytest.mark.parametrize("branch_kind", ["fixed", "dynamic", "dynamic_failover", "dynamic_exception"])
@pytest.mark.parametrize("committed", [False, True])
def test_f3_resume_restores_real_failed_work_after_worktree_cleanup(co, worker_case, tmp_path, committed, branch_kind):
    case = worker_case
    origin = tmp_path / "origin.git"
    _git("init", "--bare", str(origin))
    repo = case._make_repo("retry-repo", str(origin))
    _git("push", "origin", "HEAD:feature", cwd=repo)
    machine = replace(co.config.machines["localtest"], repo=str(repo), create_worktree=True,
                      cleanup_worktree=True, worktree_root=str(tmp_path / "worktrees"),
                      remote_state_dir=str(tmp_path / "remote"))
    co.config = replace(co.config, machines={machine.name: machine},
                        modes={**co.config.modes, "code": replace(co.config.modes["code"], allows_branch_creation=True)},
                        repositories={"default": replace(co.config.repositories["default"],
                            base_branch="master", branch_pattern="retry-{job_id}")})
    commands = ""
    if committed:
        commands = "echo committed > committed.txt\ngit add committed.txt\ngit -c user.name=Test -c user.email=test@example.invalid commit -qm partial\n"
    failing = worker_helpers.write_executable(tmp_path / "failing", "#!/bin/sh\n" + commands +
                                              "echo edited >> README.md\necho unfinished > added.txt\nexit 1\n")
    co.config = replace(co.config, agents={**co.config.agents, "fakeagent": replace(
        co.config.agents["fakeagent"], command=str(failing))})
    fields = {"branch_rule": "dynamic"} if branch_kind != "fixed" else {"branch": "feature"}
    p = plan(co, mode="code", machine="any" if branch_kind == "dynamic_failover" else machine.name, **fields)
    if branch_kind == "dynamic_failover":
        co.db.execute("UPDATE jobs SET machine=? WHERE plan_id=?", (machine.name, p.id))
        co.db.commit()
        p = co.plan(p.id)
    assert p.jobs[0].state == "QUEUED"
    payload = co._payload(p, p.jobs[0], "inspect feature", "do the work", machine)
    remote = co._remote_job_dir(p.id, machine, "J1")
    if branch_kind == "dynamic_exception":
        original_run = worker.run_agent
        def run_then_raise(*args, **kwargs):
            original_run(*args, **kwargs)
            raise OSError("result collection failed")
        with mock.patch.object(worker, "run_agent", side_effect=run_then_raise):
            first = execute_job(payload, remote)
    else:
        first = execute_job(payload, remote)
    assert first["state"] == "FAILED", first
    assert first["worktree_removed"]
    (remote / "result.json").write_text(json.dumps(first))
    assert co._collect_job_result(p, p.jobs[0])
    original_patch = (co.plan_dir(p.id) / "J1" / "wip.patch").read_bytes()
    co.db.commit()
    if branch_kind == "dynamic_failover":
        second_repo = case.tmp / "second-repo"
        _git("clone", str(origin), str(second_repo))
        _git("checkout", "-b", "master", first["start_sha"], cwd=second_repo)
        alternate = replace(machine, name="alternate", repo=str(second_repo),
                            worktree_root=str(tmp_path / "alternate-worktrees"),
                            remote_state_dir=str(tmp_path / "alternate-remote"))
        co.config = replace(co.config, machines={machine.name: replace(machine, enabled=False),
                                                alternate.name: alternate})
        machine = alternate
    co.resume(p.id)
    retried = co.plan(p.id)
    assert retried.jobs[0].state == "QUEUED"
    archived = co.plan_dir(p.id) / "J1" / "attempts" / "0" / "wip.patch"
    assert archived.read_bytes() == original_patch
    succeeding = worker_helpers.write_executable(tmp_path / "succeeding", "#!/bin/sh\ntest -f added.txt\n")
    co.config = replace(co.config, agents={**co.config.agents, "fakeagent": replace(
        co.config.agents["fakeagent"], command=str(succeeding))})
    payload = co._payload(retried, retried.jobs[0], "inspect feature", "continue", machine)
    payload["cleanup_worktree"] = False
    second = execute_job(payload, co._remote_job_dir(p.id, machine, "J1"))
    assert second["state"] == "DONE", second
    assert second["resume"]["applied"]
    tree = Path(second["worktree"])
    assert (tree / "added.txt").read_text() == "unfinished\n"
    assert (tree / "README.md").read_text() == "xedited\n"
    if committed:
        assert (tree / "committed.txt").read_text() == "committed\n"
        if branch_kind == "dynamic":
            assert second["start_sha"] == first["end_sha"]
    assert archived.read_bytes() == original_patch


@pytest.mark.parametrize("damage", ["missing", "truncated", "checksum"])
def test_f3_retry_refuses_unverified_work_without_overwriting_it(co, damage):
    p = plan(co, mode="code", branch="feature")
    folder = co.plan_dir(p.id) / "J1"
    wip = {"base_sha": "a" * 40, "patch": "wip.patch", "bytes": 4, "sha256": "0" * 64}
    result = {"state": "FAILED", "wip": wip}
    (folder / "result.json").write_text(json.dumps(result))
    if damage != "missing":
        (folder / "wip.patch").write_bytes(b"xx" if damage == "truncated" else b"xxxx")
    co.db.execute("UPDATE jobs SET state='FAILED',result_path=? WHERE plan_id=?", (str(folder / "result.json"), p.id))
    co.db.commit()
    co.resume(p.id)
    assert co.plan(p.id).jobs[0].state == "BLOCKED"
    assert "patch" in co.job_result(co.plan(p.id).jobs[0])["error"]
    assert json.loads((folder / "result.json").read_text()) == result
    assert not (folder / "attempts").exists()


@pytest.mark.parametrize("recorded", [False, True])
def test_f4_dynamic_retry_refuses_an_independently_owned_worktree(worker_case, recorded):
    case = worker_case
    repo = case._make_repo("foreign-repo", "https://example.invalid/mirror.git")
    payload = case._payload(repo, mode="code", branch="feature")
    payload.update(create_worktree=True, cleanup_worktree=False, worktree_root=str(case.tmp / "worktrees"),
                   writes=True, mode_allows_branch_creation=True,
                   branch_policy={"create_branch": True, "base_ref": "master"})
    first = execute_job(payload, case.tmp / "first")
    assert first["state"] == "DONE"
    _git("worktree", "remove", first["worktree"], cwd=repo)
    foreign = case.tmp / "independent"
    _git("worktree", "add", str(foreign), "feature", cwd=repo)
    (foreign / "private.txt").write_text("preserve")
    tip = _git("rev-parse", "HEAD", cwd=foreign)
    payload["attempt"] = 1
    if recorded:
        payload["previous_attempt"] = first
    second = execute_job(payload, case.tmp / "second")
    assert second["state"] == "BLOCKED"
    assert "ownership" in second["error"] or "foreign worktree" in second["error"]
    assert _git("branch", "--show-current", cwd=foreign) == "feature"
    assert _git("rev-parse", "HEAD", cwd=foreign) == tip
    assert (foreign / "private.txt").read_text() == "preserve"


def test_f7_integration_drift_is_admitted_on_the_next_scheduler_pass(loop_case):
    co = loop_case.coordinator
    row = scenario_runs.enqueue(co, "loop", "default", "feature", start_event="merge")
    task = scenario_runs.claim(co, "merger")
    scenario_runs.set_trust(co, "loop", "default", "loop-integration", trusted=True, sha="a" * 40, reason="reviewed")
    driver = loop_driver.LoopDriver(co)
    try:
        with mock.patch.object(loop_adapters, "merge", side_effect=ConfigError("integration target changed")):
            driver._run_threaded("git_merge", task)
        with mock.patch.object(driver, "_integration_tip", return_value="b" * 40), \
                mock.patch.object(driver, "_launch") as launch:
            driver._start_new()
        assert any(call.args[1]["branch"] == "loop-integration" for call in launch.call_args_list)
        assert scenario_runs.get(co, row["id"])["state"] == "QUEUED"
    finally:
        driver._pool.shutdown()


def test_f8_deleted_trusted_integration_is_blocked_and_escalated_once(merge_case):
    case = merge_case
    base = _git("rev-parse", "main", cwd=case.repo)
    _git("push", "origin", base + ":refs/heads/loop-integration", cwd=case.repo)
    scenario_runs.set_trust(case.coordinator, "loop", "default", "loop-integration", trusted=True, sha=base, reason="reviewed")
    _git("push", "origin", ":refs/heads/loop-integration", cwd=case.repo)
    driver = loop_driver.LoopDriver(case.coordinator)
    candidate = {"scenario": "loop", "project": "default"}
    try:
        assert not driver._merge_allowed(candidate)
        assert not driver._merge_allowed(candidate)
        assert not scenario_runs.trust(case.coordinator, "loop", "default", "loop-integration")["trusted"]
        entries = case.coordinator.db.execute("SELECT text FROM conversation_entries").fetchall()
        assert sum("was deleted" in row["text"] for row in entries) == 1
        assert not _git("ls-remote", "origin", "refs/heads/loop-integration", cwd=case.repo)
    finally:
        driver._pool.shutdown()


@pytest.mark.parametrize("isolated", [True, False])
def test_f3_inapplicable_required_work_never_starts_an_agent(worker_case, isolated):
    case = worker_case
    repo = case._make_repo("required-repo", "https://example.invalid/mirror.git")
    marker = case.tmp / "agent-started"
    agent = worker_helpers.write_executable(case.tmp / "recording-agent", f"#!/bin/sh\necho started > {marker}\n")
    payload = case._payload(repo, mode="code", branch="feature" if isolated else None)
    payload.update(create_worktree=isolated, worktree_root=str(case.tmp / "worktrees"),
                   writes=True, mode_allows_branch_creation=True,
                   branch_policy={"create_branch": isolated, "base_ref": "master"})
    payload["agent"]["command"] = str(agent)
    payload["resume"] = {"required": True, "base_sha": "0" * 40,
                         "patch_b64": base64.b64encode(b"saved work").decode()}
    result = execute_job(payload, case.tmp / "required-job")
    assert result["state"] == "BLOCKED"
    assert not marker.exists()


def test_f3_retry_preserves_edits_that_undo_a_local_commit(worker_case):
    case = worker_case
    repo = case._make_repo("undo-repo", "https://example.invalid/mirror.git")
    failing = worker_helpers.write_executable(case.tmp / "undo-agent", "#!/bin/sh\n"
        "echo committed > README.md\ngit add README.md\ngit commit -qm partial\nprintf x > README.md\nexit 1\n")
    payload = case._payload(repo, mode="code", branch="feature")
    payload.update(create_worktree=True, cleanup_worktree=True, worktree_root=str(case.tmp / "worktrees"),
                   writes=True, mode_allows_branch_creation=True,
                   branch_policy={"create_branch": True, "base_ref": "master"})
    payload["agent"]["command"] = str(failing)
    first_dir = case.tmp / "undo-first"
    first = execute_job(payload, first_dir)
    assert first["state"] == "FAILED"
    assert first["worktree_removed"]
    assert first["wip"]["bytes"] == 0
    def carried(saved):
        return {**saved, "required": True,
                "patch_b64": base64.b64encode((first_dir / saved["patch"]).read_bytes()).decode()}
    payload.update(attempt=1, previous_attempt=first, cleanup_worktree=False,
                   resume={**carried(first["wip"]), "head": carried(first["wip"]["head"])})
    payload["agent"]["command"] = str(case.tmp / "fake-agent")
    second = execute_job(payload, case.tmp / "undo-second")
    assert second["state"] == "DONE", second
    assert second["resume"]["applied"]
    assert (Path(second["worktree"]) / "README.md").read_text() == "x"
