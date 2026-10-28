"""Regression proofs for Bug-12640 through Bug-12647."""
import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from unittest import mock

import pytest

from tessallite_bot import config_store, events, loop_adapters, loop_driver, loop_git, narrator, scenario_runs
from tessallite_bot.config import load_config
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.models import ConfigError
from tessallite_bot.tests.test_enhancement_review import co, job, loop_case, merge_case, plan
from tessallite_bot.tests.test_loop import _git
from tessallite_bot.tests.test_orchestrator import write_executable
from tessallite_bot.tests.test_retry_review import worker_case
from tessallite_bot.worker import execute_job


@pytest.mark.parametrize("restriction", ["repository", "machine", "fixed", "dynamic", "none"])
def test_bug12640_resume_enforces_saved_scope_after_restart(co, restriction):
    machine = co.config.machines["localtest"]
    machine = replace(machine, checkouts={"default": machine.repo, "other": machine.repo})
    repository = co.config.repositories["default"]
    co.config = replace(co.config,
        machines={machine.name: machine, "alternate": replace(machine, name="alternate")},
        repositories={repository.name: repository, "other": replace(repository, name="other")})
    constraints = {"repository": "default", "machines": ["localtest"],
                   "branch_rule": "fixed", "branch": "feature"}
    fields = {"mode": "code", "repository": "default", "branch": "feature"}
    if restriction == "repository":
        fields["repository"] = "other"
    elif restriction == "machine":
        fields["machine"] = "alternate"
    elif restriction in {"dynamic", "none"}:
        constraints["branch_rule"] = restriction
    else:
        constraints["branch"] = "allowed"
    p, _ = co.create_plan("inspect feature", preview={"jobs": [job(**fields)]}, constraints=constraints)
    assert p.jobs[0].state == "BLOCKED"
    if restriction == "dynamic":
        # Simulate the base version's mutation of an explicit fixed request.
        co.db.execute("UPDATE jobs SET branch_rule='dynamic' WHERE plan_id=?", (p.id,))
        co.db.commit()
    restarted = Coordinator(co.config)
    try:
        restarted.resume(p.id)
        assert restarted.plan(p.id).jobs[0].state == "BLOCKED"
        with mock.patch.object(restarted, "_dispatch") as dispatch:
            restarted.tick()
        dispatch.assert_not_called()
    finally:
        restarted.close()


def writing_case(co, worker_case, tmp_path, branch_kind):
    origin = tmp_path / "origin.git"
    _git("init", "--bare", str(origin))
    repo = worker_case._make_repo("writing-repo", str(origin))
    _git("push", "origin", "HEAD:feature", cwd=repo)
    machine = replace(co.config.machines["localtest"], repo=str(repo), create_worktree=True,
                      cleanup_worktree=True, worktree_root=str(tmp_path / "worktrees"),
                      remote_state_dir=str(tmp_path / "remote"))
    co.config = replace(co.config, machines={machine.name: machine},
        repositories={"default": replace(co.config.repositories["default"],
                                         base_branch="master", branch_pattern="retry-{job_id}")})
    fields = {"branch_rule": "dynamic"} if branch_kind == "dynamic" else {"branch": "feature"}
    p = plan(co, mode="code", **fields)
    assert p.jobs[0].state == "QUEUED"
    return machine, p


def run_supervised(remote, source):
    """Exercise worker fault hooks under the production child supervisor."""
    (remote / "worker.py").write_text(source)
    return subprocess.run([sys.executable, "-m", "tessallite_bot.launch", "run"], cwd=remote,
                          capture_output=True, text=True, check=False)


def run_attempt(co, p, machine, script, *, stop=False, late_stop=False):
    agent = write_executable(co.config.paths.state_root / "test-agent", script)
    co.config = replace(co.config, agents={**co.config.agents, "fakeagent": replace(
        co.config.agents["fakeagent"], command=str(agent))})
    payload = co._payload(p, p.jobs[0], "inspect feature", "continue", machine)
    remote = co._remote_job_dir(p.id, machine, "J1")
    if stop or late_stop:
        remote.mkdir(parents=True, exist_ok=True)
        payload_file = remote / "payload.json"
        payload_file.write_text(json.dumps(payload))
        source = "import sys\nfrom tessallite_bot import worker\nsys.exit(worker.main(sys.argv[1:]))\n"
        if late_stop:
            source = ("import os, signal, sys\n"
                "from tessallite_bot import worker\n"
                "original = worker.save_wip\n"
                "def during_capture(*args):\n"
                "    os.kill(os.getpid(), signal.SIGTERM)\n"
                "    return original(*args)\n"
                "worker.save_wip = during_capture\n"
                "sys.exit(worker.main(sys.argv[1:]))\n")
        completed = run_supervised(remote, source)
        assert completed.returncode == (0 if late_stop else 1), completed.stderr
        result = json.loads((remote / "result.json").read_text())
    else:
        result = execute_job(payload, remote)
        (remote / "result.json").write_text(json.dumps(result))
    assert co._collect_job_result(p, p.jobs[0])
    co.db.commit()
    return result


def test_bug12641_late_stop_cannot_interrupt_terminal_work_capture(co, worker_case, tmp_path):
    machine, p = writing_case(co, worker_case, tmp_path, "dynamic")
    result = run_attempt(co, p, machine,
        "#!/bin/sh\necho unfinished > added.txt\ngit branch extra-branch\n", late_stop=True)
    assert result["state"] == "BLOCKED", result
    assert result["wip"]["bytes"] > 0
    assert result["worktree_removed"]
    co.resume(p.id)
    second = run_attempt(co, co.plan(p.id), machine, "#!/bin/sh\ntest -f added.txt\n")
    assert second["state"] == "DONE", second


@pytest.mark.parametrize("branch_kind", ["fixed", "dynamic"])
@pytest.mark.parametrize("committed", [False, True])
@pytest.mark.parametrize("ending", ["stop", "policy"])
def test_bug12641_stop_and_policy_blocks_preserve_work_and_identity(co, worker_case, tmp_path,
                                                                   branch_kind, committed, ending):
    machine, p = writing_case(co, worker_case, tmp_path, branch_kind)
    script = "#!/usr/bin/env python3\nfrom pathlib import Path\nimport os, signal, subprocess\n"
    if committed:
        script += ("Path('committed.txt').write_text('committed')\n"
                   "subprocess.run(['git','add','committed.txt'],check=True)\n"
                   "subprocess.run(['git','-c','user.name=Test','-c','user.email=test@example.invalid',"
                   "'commit','-qm','partial'],check=True)\n")
    script += "Path('added.txt').write_text('unfinished')\nPath('README.md').write_text('edited')\n"
    if ending == "stop":
        script += "os.kill(os.getppid(), signal.SIGTERM)\n"
    else:
        script += "subprocess.run(['git','branch','extra-branch'],check=True)\n"
    first = run_attempt(co, p, machine, script, stop=ending == "stop")
    assert first["state"] == ("STOPPED" if ending == "stop" else "BLOCKED"), first
    assert first["agent_started"]
    assert first["wip"]["patch"] == "wip.patch"
    assert first["worktree_removed"]
    assert first["branch"] == p.jobs[0].branch
    if committed:
        assert first["end_sha"] != first["start_sha"]
    co.resume(p.id)
    retried = co.plan(p.id)
    assert retried.jobs[0].state == "QUEUED"
    # A fresh worker gets only the recorded result, identity and patch.
    second = run_attempt(co, retried, machine, "#!/bin/sh\ntest -f added.txt\n")
    assert second["state"] == "DONE", second
    assert second["resume"]["applied"]
    tree = Path(second["worktree"])
    assert (tree / "added.txt").read_text() == "unfinished"
    assert (tree / "README.md").read_text() == "edited"
    if committed:
        assert (tree / "committed.txt").read_text() == "committed"
        if branch_kind == "dynamic":
            assert second["start_sha"] == first["end_sha"]


@pytest.mark.parametrize("race", ["delete", "rewind", "create"])
def test_bug12642_merge_atomically_checks_the_expected_target(merge_case, race):
    case = merge_case
    target = "loop-integration"
    base = _git("rev-parse", "main", cwd=case.repo)
    origin = case.tmp / "origin.git"
    expected = ""
    if race != "create":
        _git("checkout", "--detach", base, cwd=case.repo)
        _git("commit", "--allow-empty", "-m", "integration", cwd=case.repo)
        expected = _git("rev-parse", "HEAD", cwd=case.repo)
        _git("push", "origin", f"HEAD:refs/heads/{target}", cwd=case.repo)
    original_git = loop_git._git
    raced = False
    def before_push(repo, *args):
        nonlocal raced
        if args[0] == "push":
            raced = True
            if race == "delete":
                _git("update-ref", "-d", f"refs/heads/{target}", cwd=origin)
            else:
                _git("update-ref", f"refs/heads/{target}", base, cwd=origin)
        return original_git(repo, *args)
    with mock.patch.object(loop_git, "_git", side_effect=before_push), \
            pytest.raises(ConfigError, match="target.*changed"):
        loop_git.merge_into(case.coordinator.config, "default", str(case.repo), case.tmp / "merge-race",
                            source_branch="task-one", source_sha=case.sha, target=target,
                            expected_target=expected, message="reviewed change")
    assert raced
    remote = _git("ls-remote", "origin", f"refs/heads/{target}", cwd=case.repo)
    assert remote == "" if race == "delete" else remote.split()[0] == base


def test_bug12642_transport_failure_keeps_the_normal_merge_retry_policy(merge_case):
    case = merge_case
    original_git = loop_git._git
    def fail_push(repo, *args):
        return (1, "connection failed") if args[0] == "push" else original_git(repo, *args)
    with mock.patch.object(loop_git, "_git", side_effect=fail_push), \
            pytest.raises(ConfigError, match="push.*failed") as error:
        loop_git.merge_into(case.coordinator.config, "default", str(case.repo), case.tmp / "merge-failure",
                            source_branch="task-one", source_sha=case.sha, target="loop-integration",
                            expected_target="", message="reviewed change")
    assert "changed" not in str(error.value)


@pytest.mark.parametrize("interrupt_at", ["archive", "resume.json", "previous-attempt.json", "result.json", "database"])
def test_bug12643_later_retry_preparation_recovers_after_interruption(co, worker_case, tmp_path, interrupt_at):
    machine, p = writing_case(co, worker_case, tmp_path, "dynamic")
    script = "#!/bin/sh\necho unfinished >> added.txt\nexit 1\n"
    run_attempt(co, p, machine, script)
    co.resume(p.id)
    second = co.plan(p.id)
    run_attempt(co, second, machine, script)
    second = co.plan(p.id)
    folder = co.plan_dir(p.id) / "J1"
    original_prepare = co._prepare_retry
    original_replace, original_unlink = os.replace, Path.unlink
    class Interrupted(BaseException):
        pass
    def replace_then_interrupt(source, target):
        original_replace(source, target)
        if (Path(target) == folder / interrupt_at
                or interrupt_at == "archive" and Path(target) == folder / "attempts" / "1" / "resume.json"):
            raise Interrupted()
    def unlink_then_interrupt(path, *args, **kwargs):
        original_unlink(path, *args, **kwargs)
        if path == folder / interrupt_at:
            raise Interrupted()
    def prepare_then_interrupt(*args):
        original_prepare(*args)
        raise Interrupted()
    with pytest.raises(Interrupted):
        if interrupt_at == "database":
            with mock.patch.object(co, "_prepare_retry", side_effect=prepare_then_interrupt):
                co.resume(p.id)
        else:
            with mock.patch("os.replace", side_effect=replace_then_interrupt), \
                    mock.patch.object(Path, "unlink", unlink_then_interrupt):
                co.resume(p.id)
    co.db.rollback()
    restarted = Coordinator(co.config)
    try:
        assert restarted.plan(p.id).jobs[0].attempt == 1
        restarted.resume(p.id)
        retried = restarted.plan(p.id)
        assert retried.jobs[0].state == "QUEUED", restarted.resume(p.id)
        assert retried.jobs[0].attempt == 2
        third = run_attempt(restarted, retried, machine, "#!/bin/sh\ntest -f added.txt\n")
        assert third["state"] == "DONE", third
        assert (Path(third["worktree"]) / "added.txt").read_text() == "unfinished\nunfinished\n"
        assert (folder / "attempts" / "1" / "resume.json").read_text() != (folder / "resume.json").read_text()
    finally:
        restarted.close()


@pytest.mark.parametrize("branch_kind", ["fixed", "dynamic"])
def test_bug12644_executed_retry_retires_discarded_work(co, worker_case, tmp_path, branch_kind):
    machine, p = writing_case(co, worker_case, tmp_path, branch_kind)
    run_attempt(co, p, machine, "#!/bin/sh\necho unfinished > added.txt\nexit 1\n")
    co.resume(p.id)
    second = co.plan(p.id)
    result = run_attempt(co, second, machine, "#!/bin/sh\nrm added.txt\nexit 1\n")
    assert result["state"] == "FAILED" and result["wip"] is None
    co.resume(p.id)
    third = co.plan(p.id)
    assert third.jobs[0].attempt == 2
    assert co._resume_work(third, third.jobs[0]) is None
    result = run_attempt(co, third, machine, "#!/bin/sh\ntest ! -e added.txt\n")
    assert result["state"] == "DONE", result
    assert not (Path(result["worktree"]) / "added.txt").exists()


def test_bug12644_dispatch_failure_retains_unconsumed_work(co, worker_case, tmp_path):
    machine, p = writing_case(co, worker_case, tmp_path, "fixed")
    run_attempt(co, p, machine, "#!/bin/sh\necho unfinished > added.txt\nexit 1\n")
    co.resume(p.id)
    second = co.plan(p.id)
    saved = co._resume_work(second, second.jobs[0])
    co._write_result(p.id, "J1", machine.name, "fakeagent", "FAILED", "could not dispatch")
    co.db.execute("UPDATE jobs SET state='FAILED', result_path=? WHERE plan_id=?",
                  (str(co.plan_dir(p.id) / "J1" / "result.json"), p.id))
    co.db.commit()
    co.resume(p.id)
    third = co.plan(p.id)
    assert co._resume_work(third, third.jobs[0]) == saved
    result = run_attempt(co, third, machine, "#!/bin/sh\ntest -f added.txt\n")
    assert result["state"] == "DONE", result


@pytest.mark.parametrize("event,tool", [("queued", "review"), ("fix", "fixer")])
def test_bug12645_upgrade_adopts_active_legacy_plans_without_duplicate_work(loop_case, event, tool):
    co = loop_case.coordinator
    p = plan(co)
    co.db.execute("UPDATE jobs SET state='RUNNING' WHERE plan_id=?", (p.id,))
    co.db.commit()
    row = scenario_runs.enqueue(co, "loop", "default", "feature", start_event=event)
    task = scenario_runs.claim(co, tool)
    bot = next(iter(co.config.operators))
    scenario_runs.attach(co, row["id"], task["claim_token"], {"loop_plan": p.id, "loop_bot": bot})
    driver = loop_driver.LoopDriver(co)
    try:
        with mock.patch.object(loop_adapters, "start_review") as review, \
                mock.patch.object(loop_adapters, "start_fix") as fix:
            driver._recover()
            assert driver._poll() == 0
            driver._start_new()
        review.assert_not_called()
        fix.assert_not_called()
        assert scenario_runs.get(co, row["id"])["state"] == "RUNNING"
        recovered = driver._inflight[row["id"]]
        assert recovered["plan_id"] == p.id
        assert recovered["bot"] == (bot if event == "fix" else None)
        context = scenario_runs.get(co, row["id"])["context"]
        assert context["loop_plan_event"] == event
        assert context["loop_plan_claim"] == task["claim_token"]
        driver._inflight.clear()
        driver._recover()
        assert driver._inflight[row["id"]]["plan_id"] == p.id
    finally:
        driver._pool.shutdown()


def test_bug12645_upgrade_rejects_legacy_context_from_an_earlier_step(loop_case):
    co = loop_case.coordinator
    p = plan(co)
    row = scenario_runs.enqueue(co, "loop", "default", "feature")
    first = scenario_runs.claim(co, "review")
    scenario_runs.attach(co, row["id"], first["claim_token"], {"loop_plan": p.id})
    scenario_runs.complete(co, row["id"], first["claim_token"], "reported", {"plan_id": p.id})
    # A later review event has its own ledger owner, even with the same tool.
    co.db.execute("UPDATE scenario_runs SET event='queued',transitions=transitions+1 WHERE id=?", (row["id"],))
    co.db.commit()
    scenario_runs.claim(co, "review")
    driver = loop_driver.LoopDriver(co)
    try:
        driver._recover()
        assert row["id"] not in driver._inflight
        assert scenario_runs.get(co, row["id"])["state"] == "QUEUED"
    finally:
        driver._pool.shutdown()


def test_bug12646_dotted_prefix_creates_and_reopens_legacy_plans(co):
    source = co.config.source
    text = source.read_text().replace('plan_id_prefix = "T"', 'plan_id_prefix = "BOT.PROD"')
    config_store.save_text(co, text)
    p = plan(co)
    assert p.id.startswith("BOT.PROD-")
    co.stop(p.id)
    # Existing dotted plans stay readable even after the configured prefix changes.
    config_store.save_text(co, text.replace('"BOT.PROD"', '"NEW"'))
    restarted = Coordinator(load_config(source))
    try:
        restarted.resume(p.id)
        assert restarted.plan(p.id).jobs[0].state == "QUEUED"
        assert restarted.plan_workplan_path(restarted.plan(p.id)).read_text() == "inspect feature"
    finally:
        restarted.close()


def test_bug12646_longest_prefix_produces_a_bounded_plan_id(co):
    config_store.save_text(co, co.config.source.read_text().replace('plan_id_prefix = "T"',
                                                                  'plan_id_prefix = "' + "A" * 51 + '"'))
    p = plan(co)
    assert len(p.id) == 64
    assert len(co.config.validation.plan_id_prefix + '-20000101-' + str(2**63 - 1)) == 80
    assert co.plan_dir(p.id).is_dir()


@pytest.mark.parametrize("prefix", ["A" * 68, "../escape", "A/B", ".", "bad space", ""])
def test_bug12646_invalid_prefix_is_rejected_by_load_and_save(co, prefix):
    source = co.config.source
    original = source.read_text()
    bad = original.replace('plan_id_prefix = "T"', f'plan_id_prefix = "{prefix}"')
    with pytest.raises(ConfigError, match="plan_id_prefix"):
        config_store.validate_text(bad, source)
    with pytest.raises(ConfigError, match="plan_id_prefix"):
        config_store.save_text(co, bad)
    assert source.read_text() == original


def test_bug12647_deleted_target_reports_one_trust_transition_across_scheduler_passes(loop_case):
    co = loop_case.coordinator
    scenario_runs.set_trust(co, "loop", "default", "loop-integration", trusted=True,
                            sha="a" * 40, reason="reviewed")
    for branch in ("candidate-one", "candidate-two"):
        scenario_runs.enqueue(co, "loop", "default", branch, start_event="merge")
    narrator.narrate(co)
    start = co.db.execute("SELECT MAX(id) AS id FROM events").fetchone()["id"]
    driver = loop_driver.LoopDriver(co)
    try:
        with mock.patch.object(driver, "_integration_tip", return_value=None), \
                mock.patch.object(loop_adapters, "merge") as merge:
            for _ in range(4):
                driver._start_new()
                narrator.narrate(co)
                events.record(co.db, "job_finished", repository="default", branch="unrelated")
                co.db.commit()
                narrator.narrate(co)
        merge.assert_not_called()
        rows = co.db.execute("SELECT * FROM events WHERE id>? AND kind='integration_trust'", (start,)).fetchall()
        assert len(rows) == 1
        assert not json.loads(rows[0]["detail_json"])["trusted"]
        entries = co.db.execute("SELECT text FROM conversation_entries").fetchall()
        assert sum("was deleted" in row["text"] for row in entries) == 1
        assert sum("was deleted" in row["text"] or "is untrusted" in row["text"] for row in entries) <= 2
    finally:
        driver._pool.shutdown()
