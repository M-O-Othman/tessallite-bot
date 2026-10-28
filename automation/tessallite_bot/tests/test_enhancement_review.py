"""Regression proofs for the ten findings in the 2026-10-27 branch review."""
from dataclasses import replace
from pathlib import Path
from unittest import mock

import pytest
from fastapi.testclient import TestClient

from tessallite_bot import config_store, fleet, loop_adapters, loop_driver, loop_git, scenario_runs
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.models import ConfigError
from tessallite_bot.planner import PlanInterpretation, PlannedJob, validate_jobs
from tessallite_bot.tests import test_loop as loop_helpers
from tessallite_bot.tests.test_web import build_test_config
from tessallite_bot.web.app import create_app


@pytest.fixture
def co(tmp_path):
    coordinator = Coordinator(build_test_config(tmp_path))
    yield coordinator
    coordinator.close()


def job(job_id="J1", **fields):
    return {"id": job_id, "machine": "localtest", "agent": "fakeagent", "mode": "read",
            "instructions": "inspect", **fields}


def plan(co, **fields):
    return co.create_plan("inspect feature", preview={"jobs": [job(**fields)]})[0]


@pytest.fixture
def loop_case():
    case = loop_helpers.LoopCase()
    case.setUp()
    yield case
    case.doCleanups()


@pytest.mark.parametrize("event,tool", [("assess", "chief"), ("merge", "merger"), ("fix", "fixer"), ("queued", "review")])
def test_f1_recovery_does_not_adopt_a_previous_steps_plan(loop_case, event, tool):
    co = loop_case.coordinator
    previous = plan(co)
    row = scenario_runs.enqueue(co, "loop", "default", "feature", start_event=event,
                               context={"loop_plan": previous.id, "loop_plan_event": "queued"})
    scenario_runs.claim(co, tool)
    driver = loop_driver.LoopDriver(co)
    try:
        driver._recover()
        assert driver._poll() == 0
        assert scenario_runs.get(co, row["id"])["state"] == "QUEUED"
        assert row["id"] not in driver._inflight
        assert not any(h["outcome"] == "merged" for h in scenario_runs.history(co, row["id"]))
    finally:
        driver._pool.shutdown()


def test_f1_recovery_adopts_the_current_steps_plan(loop_case):
    co = loop_case.coordinator
    previous = plan(co)
    row = scenario_runs.enqueue(co, "loop", "default", "feature")
    task = scenario_runs.claim(co, "review")
    driver = loop_driver.LoopDriver(co)
    try:
        driver._track_plan(task, previous.id, {})
        driver._inflight.clear()
        driver._recover()
        assert driver._inflight[row["id"]]["plan_id"] == previous.id
    finally:
        driver._pool.shutdown()


@pytest.fixture
def merge_case():
    case = loop_helpers.TestSoftwareMerge()
    case.setUp()
    co = case.coordinator
    co.config = replace(co.config,
        machines={"localtest": replace(co.config.machines["localtest"], repo=str(case.repo))},
        repositories={"default": replace(co.config.repositories["default"], base_branch="main")})
    yield case
    case.doCleanups()


@pytest.mark.parametrize("has_policy", [True, False])
def test_f2_merge_rejects_a_target_changed_since_trust(merge_case, has_policy):
    c = merge_case
    if not has_policy:
        c.coordinator.config = replace(c.coordinator.config, scenarios={
            "loop": replace(c.coordinator.config.scenarios["loop"], policy=None)})
    git = lambda *args, cwd=c.repo: loop_helpers._git(*args, cwd=cwd)
    base = git("rev-parse", "main")
    git("push", "origin", base + ":refs/heads/loop-integration")
    loop_git.fetch(str(c.repo))
    scenario_runs.set_trust(c.coordinator, "loop", "default", "loop-integration",
                           trusted=True, sha=base, reason="reviewed")
    driver = loop_driver.LoopDriver(c.coordinator)
    try:
        assert driver._merge_allowed({"scenario": "loop", "project": "default"})
        other = c.tmp / "outside-clone"
        git("clone", str(c.tmp / "origin.git"), str(other))
        git("config", "user.name", "Other", cwd=other)
        git("config", "user.email", "other@example.invalid", cwd=other)
        git("checkout", "-b", "outside", base, cwd=other)
        (other / "outside.txt").write_text("unreviewed\n")
        git("add", ".", cwd=other)
        git("commit", "-m", "outside change", cwd=other)
        outside = git("rev-parse", "HEAD", cwd=other)
        git("push", "origin", "HEAD:loop-integration", cwd=other)
        task = {"run_id": 1, "scenario": "loop", "project": "default", "branch": "task-one",
                "context": {"head_sha": c.sha}}
        with pytest.raises(ConfigError, match="integration.*changed|target.*changed"):
            loop_adapters.merge(c.coordinator, task)
        assert git("ls-remote", "origin", "refs/heads/loop-integration").split()[0] == outside
        driver._fetched.clear()
        assert not driver._merge_allowed({"scenario": "loop", "project": "default"})
        if has_policy:
            run = scenario_runs.list_runs(c.coordinator)[0]
            assert run["context"]["review_base"] == base
    finally:
        driver._pool.shutdown()


def test_f2_target_drift_requeues_without_spending_merge_attempts(loop_case):
    co = loop_case.coordinator
    row = scenario_runs.enqueue(co, "loop", "default", "feature", start_event="merge")
    task = scenario_runs.claim(co, "merger")
    driver = loop_driver.LoopDriver(co)
    driver._fetched["default"] = 123
    try:
        with mock.patch.object(loop_adapters, "merge", side_effect=ConfigError("integration target changed")):
            driver._run_threaded("git_merge", task)
        recovered = scenario_runs.get(co, row["id"])
        assert recovered["state"] == "QUEUED"
        assert "attempts:merge" not in recovered["context"]
        assert "default" not in driver._fetched
    finally:
        driver._pool.shutdown()


@pytest.mark.parametrize("actual_host", ["0.0.0.0", "127.0.0.1"])
def test_f3_authentication_survives_a_tokenless_reload(tmp_path, actual_host):
    co = Coordinator(build_test_config(tmp_path, token="original-token"))
    try:
        # The CLI can override the file's host. A reload cannot change the actual listener.
        co.config = replace(co.config, web=replace(co.config.web, host=actual_host))
        app = create_app(co.config, co)
        client = TestClient(app)
        source = co.config.source.read_text().replace('token = "original-token"', "")
        config_store.save_text(co, source)
        assert client.get("/api/system").status_code == 401
        assert client.get("/api/system", headers={"X-API-Token": "original-token"}).status_code == 200
        config_store.save_text(co, source.replace('[web]', '[web]\ntoken = "rotated-token"'))
        assert client.get("/api/system", headers={"X-API-Token": "original-token"}).status_code == 401
        assert client.get("/api/system", headers={"X-API-Token": "rotated-token"}).status_code == 200
    finally:
        co.close()


def test_f3_a_network_host_override_remains_closed_after_loopback_config_reload(co):
    app = create_app(co.config, co, host="0.0.0.0")
    assert TestClient(app).get("/api/system").status_code == 401


def test_f4_failed_stop_reserves_branch_until_termination(co):
    first = plan(co, mode="code", branch="feature")
    second = plan(co, mode="code", branch="feature")
    co.db.execute("UPDATE jobs SET state='RUNNING',remote_pid=12345 WHERE plan_id=?", (first.id,))
    co.db.commit()
    with mock.patch.object(co, "_run_remote", return_value=(255, "", "unreachable")):
        co.stop(first.id)
        assert co.plan(first.id).jobs[0].state == "RUNNING"
        assert fleet.branch_owner(co.db, co.config, "default", "feature", second.jobs[0].id) == first.jobs[0].id
        with mock.patch.object(co, "_dispatch") as dispatch:
            assert co._dispatch_ready(second) == 0
            dispatch.assert_not_called()
    with mock.patch.object(co, "_worker_state", return_value="dead"), \
            mock.patch.object(co, "_collect_job_result", return_value=False), \
            mock.patch.object(co, "_dispatch", return_value=None):
        co.tick()
    assert co.plan(first.id).jobs[0].state == "STOPPED"
    assert fleet.branch_owner(co.db, co.config, "default", "feature", second.jobs[0].id) is None


def test_f4_resume_preserves_unknown_worker_ownership(co):
    p = plan(co, mode="code", branch="feature")
    co.db.execute("UPDATE jobs SET state='STOPPED',remote_pid=12345 WHERE plan_id=?", (p.id,))
    co.db.commit()
    with mock.patch.object(co, "_worker_state", return_value="unknown"), \
            mock.patch.object(co, "_collect_job_result", return_value=False):
        co.resume(p.id)
    assert co.plan(p.id).jobs[0].state == "RUNNING"
    assert fleet.branch_owner(co.db, co.config, "default", "feature", "other") == p.jobs[0].id


def test_f4_pending_stop_survives_a_controller_restart(co):
    p = plan(co, mode="code", branch="feature")
    co.db.execute("UPDATE jobs SET state='RUNNING',remote_pid=12345 WHERE plan_id=?", (p.id,))
    co.db.commit()
    with mock.patch.object(co, "_run_remote", return_value=(255, "", "unreachable")):
        assert "awaiting termination" in co.stop(p.id)[0]
    restarted = Coordinator(co.config)
    try:
        assert restarted.plan(p.id).jobs[0].stop_requested
        from tessallite_bot.web.routes_plans import _human_progress
        assert "waiting" in _human_progress(restarted.plan(p.id), restarted)
        with mock.patch.object(restarted, "_run_remote", return_value=(0, "", "")), \
                mock.patch.object(restarted, "_worker_state", return_value="alive"):
            restarted.tick()
        assert restarted.plan(p.id).jobs[0].state == "RUNNING"
        with mock.patch.object(restarted, "_worker_state", return_value="dead"), \
                mock.patch.object(restarted, "_collect_job_result", return_value=False):
            restarted.tick()
        assert restarted.plan(p.id).jobs[0].state == "STOPPED"
        assert not restarted.plan(p.id).jobs[0].stop_requested
    finally:
        restarted.close()


@pytest.mark.parametrize("unsafe", ["/tmp/escaped", "../escaped", "J1/../../escaped", "J1:other", "x" * 100])
def test_f5_invalid_ids_never_create_job_artifacts(co, unsafe):
    jobs, errors = validate_jobs(co.config, {"jobs": [job(unsafe)]}, "inspect")
    assert errors
    assert jobs == []
    forged = PlannedJob(id=unsafe, machine="localtest", agent="fakeagent", mode="read",
                        branch=None, depends_on=[], instructions="unsafe", state="BLOCKED")
    p = plan(co)
    with pytest.raises(ConfigError, match="job id"):
        co._insert_jobs(p.id, [forged])


def test_f5_write_boundary_rejects_a_symlink_outside_the_plan(co, tmp_path):
    p = plan(co)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "instructions.txt").write_text("preserve this")
    (co.plan_dir(p.id) / "J2").symlink_to(outside, target_is_directory=True)
    jobs, _ = validate_jobs(co.config, {"jobs": [job("J2")]}, "inspect")
    with pytest.raises(ConfigError, match="escapes"):
        co._insert_jobs(p.id, jobs)
    assert (outside / "instructions.txt").read_text() == "preserve this"


def test_f5_a_dependency_on_a_rejected_id_rejects_the_whole_batch(co):
    jobs, errors = validate_jobs(co.config, {"jobs": [job("J1", depends_on=["../bad"]), job("../bad")]}, "inspect")
    assert errors
    assert any("unknown job" in problem for problem in errors)
    assert jobs == []  # Bug-12708: no partial batch can become runnable.


def test_f6_amendment_reserves_ids_for_the_whole_batch(co):
    p = plan(co)
    jobs, _ = validate_jobs(co.config, {"jobs": [job("J1", instructions="first"),
                job("J1-2", instructions="second", depends_on=["J1"])]}, "inspect")
    with mock.patch.object(co, "_interpret", return_value=PlanInterpretation(jobs=jobs, raw={})):
        updated, _ = co.amend(p.id, "do both")
    assert len(updated.jobs) == 3
    first = next(j for j in updated.jobs if (co.plan_dir(p.id) / j.short_id / "instructions.txt").read_text() == "first")
    second = next(j for j in updated.jobs if (co.plan_dir(p.id) / j.short_id / "instructions.txt").read_text() == "second")
    assert second.depends_on == [first.short_id]


def test_f6_accidental_reinsertion_preserves_existing_artifacts(co):
    p = plan(co)
    jobs, _ = validate_jobs(co.config, {"jobs": [job(instructions="overwrite")]}, "inspect")
    with pytest.raises(ConfigError, match="duplicate"):
        co._insert_jobs(p.id, jobs)
    assert (co.plan_dir(p.id) / "J1" / "instructions.txt").read_text() == "inspect"


def test_f7_remote_home_is_resolved_on_the_worker(co):
    remote = replace(co.config.machines["localtest"], local=False, ssh="worker.example", ssh_user="workeruser")
    co.config = replace(co.config, machines={"localtest": remote})
    p = plan(co)
    deliveries = {}
    commands = []
    def run(machine, command, **kwargs):
        commands.append(command)
        if '"$HOME"' in command:
            return 0, "/home/workeruser\n", ""
        if command.startswith("cat "):
            return 1, "", "no result yet"
        return 0, "12345\n", ""
    def put(machine, path, body):
        deliveries[path] = body
        return 0, "", ""
    with mock.patch.object(co, "_run_remote", side_effect=run), \
            mock.patch.object(co, "_put_remote_file", side_effect=put):
        assert co._dispatch(p, p.jobs[0]) is None
        co._collect_job_result(p, p.jobs[0])
        co._fetch_live_log(p, p.jobs[0])
    root = Path("/home/workeruser/.local/share/tessallite-bot")
    dispatch_root = Path(co.plan(p.id).jobs[0].dispatch_dir)
    assert dispatch_root.parent == root / "jobs" / p.id / "J1"
    assert dispatch_root.name.startswith("attempt-0-")
    assert str(dispatch_root / "payload.json") in deliveries
    import json
    payload = json.loads(next(body for path, body in deliveries.items() if path.endswith("payload.json")))
    assert payload["lock_path"] == str(root / "machine.lock")
    assert any(str(dispatch_root / "result.json") in cmd for cmd in commands)
    assert all("/root/.local/share/tessallite-bot" not in cmd for cmd in commands)


def test_f7_home_resolution_failure_never_falls_back_to_controller_home(co):
    remote = replace(co.config.machines["localtest"], local=False, ssh="worker.example")
    co.config = replace(co.config, machines={"localtest": remote})
    p = plan(co)
    with mock.patch.object(co, "_run_remote", return_value=(255, "", "unreachable")), \
            mock.patch.object(co, "_put_remote_file") as put:
        assert "cannot resolve the home" in co._dispatch(p, p.jobs[0])
    put.assert_not_called()


@pytest.mark.parametrize("original,expected", [("DONE", "RUNNING"), ("FAILED", "RUNNING"), ("BLOCKED", "RUNNING"), ("STOPPED", "STOPPED")])
def test_f8_amendments_reopen_terminal_plans_but_preserve_stop(co, original, expected):
    p = plan(co)
    co.db.execute("UPDATE plans SET state=? WHERE id=?", (original, p.id))
    co.db.execute("UPDATE jobs SET state='DONE' WHERE plan_id=?", (p.id,))
    co.db.commit()
    updated, _ = co.amend(p.id, "inspect more")
    assert updated.state == expected
    with mock.patch.object(co, "_dispatch", return_value=None) as dispatch:
        co.tick()
    assert dispatch.call_count == (0 if original == "STOPPED" else 1)


@pytest.mark.parametrize("original", ["FAILED", "BLOCKED"])
def test_f9_resume_retries_terminal_work_without_recollecting_its_old_result(co, original):
    p = plan(co)
    result = co._write_result(p.id, "J1", "localtest", "fakeagent", original, "previous failure")
    co.db.execute("UPDATE jobs SET state=?,result_path=? WHERE plan_id=?", (original, result, p.id))
    co.db.execute("UPDATE plans SET state=? WHERE id=?", (original, p.id))
    co.db.commit()
    assert co.resume(p.id)
    retried = co.plan(p.id).jobs[0]
    assert retried.state == "QUEUED"
    assert retried.result_path is None
    assert retried.attempt == 1
    assert (co.plan_dir(p.id) / "J1" / "attempts" / "0" / "result.json").is_file()
    with mock.patch.object(co, "_dispatch", return_value=None) as dispatch:
        co.tick()
    dispatch.assert_called_once()


@pytest.mark.parametrize("creates_branch", [False, True])
def test_f9_retry_uses_a_fresh_worktree_and_preserves_the_previous_attempt(creates_branch):
    from tessallite_bot.tests import test_orchestrator as helpers
    from tessallite_bot.worker import execute_job
    case = helpers.TestWorkerRepositoryGuards()
    case.setUp()
    try:
        repo = case._make_repo("retry-repo", "https://example.invalid/mirror.git")
        payload = case._payload(repo)
        payload.update(create_worktree=True, cleanup_worktree=False, worktree_root=str(case.tmp / "worktrees"))
        if creates_branch:
            payload.update(branch="feature", writes=True, mode="code", mode_allows_branch_creation=True,
                           branch_policy={"create_branch": True, "base_ref": "master"})
        first = execute_job(payload, case.tmp / "first-attempt")
        if creates_branch:
            previous = Path(first["worktree"])
            (previous / "unfinished.txt").write_text("keep this unpushed work\n")
            loop_helpers._git("add", ".", cwd=previous)
            loop_helpers._git("commit", "-m", "unfinished first attempt", cwd=previous)
            saved_sha = loop_helpers._git("rev-parse", "HEAD", cwd=previous)
        payload["attempt"] = 1
        if creates_branch:
            payload["previous_attempt"] = {**first, "end_sha": saved_sha}
        second = execute_job(payload, case.tmp / "second-attempt")
        assert first["state"] == second["state"] == "DONE"
        assert first["worktree"] != second["worktree"]
        assert Path(first["worktree"]).is_dir()
        if creates_branch:
            assert second["start_sha"] == saved_sha
            assert (Path(second["worktree"]) / "unfinished.txt").read_text() == "keep this unpushed work\n"
    finally:
        case.doCleanups()


def test_f9_resume_retries_a_job_that_the_fleet_assigned_to_a_machine(co):
    co.config = replace(co.config, validation=replace(co.config.validation, require_plan_mentions_machine=True))
    p = plan(co, machine="any")
    co.db.execute("UPDATE jobs SET machine='localtest',state='FAILED' WHERE plan_id=?", (p.id,))
    co.db.commit()
    co.resume(p.id)
    assert co.plan(p.id).jobs[0].state == "QUEUED"


def test_f9_resume_preserves_branch_authorization_from_amendments(co):
    co.config = replace(co.config, validation=replace(co.config.validation, require_branch_in_plan=True))
    p = plan(co, mode="code", branch="feature")
    jobs, errors = validate_jobs(co.config, {"jobs": [job("J2", mode="code", branch="second")]}, "fix second")
    assert not errors
    with mock.patch.object(co, "_interpret", return_value=PlanInterpretation(jobs=jobs, raw={})):
        co.amend(p.id, "fix second")
    co.db.execute("UPDATE jobs SET state='FAILED' WHERE id=?", (f"{p.id}:J2",))
    co.db.commit()
    co.resume(p.id)
    assert next(j for j in co.plan(p.id).jobs if j.short_id == "J2").state == "QUEUED"


@pytest.mark.parametrize("dependencies", [["J1"], ["J2", "J1"]])
def test_f10_cycles_are_blocked_before_dispatch(co, dependencies):
    raw = [job(f"J{i + 1}", depends_on=[dep]) for i, dep in enumerate(dependencies)]
    p, interpretation = co.create_plan("inspect", preview={"jobs": raw})
    assert "cycle" in interpretation.error
    assert all(j.state == "BLOCKED" for j in p.jobs)
    with mock.patch.object(co, "_dispatch") as dispatch:
        co.tick()
    dispatch.assert_not_called()
    assert co.plan(p.id).state == "BLOCKED"
    co.resume(p.id)
    with mock.patch.object(co, "_dispatch") as dispatch:
        co.tick()
    dispatch.assert_not_called()
    assert co.plan(p.id).state == "BLOCKED"
