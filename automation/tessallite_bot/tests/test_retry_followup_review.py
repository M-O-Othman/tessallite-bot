"""Regression proofs for Bug-12654 through Bug-12658."""
import json
import os
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import pytest

from tessallite_bot import config_store, worker
from tessallite_bot.config import load_config
from tessallite_bot.config_sections import SavedPlanConfig
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.models import ConfigError, valid_plan_id
from tessallite_bot.tests.test_enhancement_review import co, job, plan
from tessallite_bot.tests.test_loop import _git
from tessallite_bot.tests.test_orchestrator import write_executable
from tessallite_bot.tests.test_retry_review import worker_case
from tessallite_bot.tests.test_retry_upgrade_review import run_attempt, writing_case


@pytest.mark.parametrize("change", ["unchanged", "edit", "revert"])
def test_bug12654_third_attempt_carries_inherited_commits_to_another_checkout(co, worker_case, tmp_path, change):
    machine, p = writing_case(co, worker_case, tmp_path, "dynamic")
    co.db.execute("UPDATE jobs SET machine_intent='any' WHERE plan_id=?", (p.id,))
    co.db.commit()
    first = run_attempt(co, p, machine, "#!/bin/sh\necho committed > committed.txt\n"
        "git add committed.txt\ngit commit -qm partial\nexit 1\n")
    assert first["state"] == "FAILED" and first["end_sha"] != first["start_sha"]
    co.resume(p.id)
    co.db.execute("UPDATE jobs SET machine=? WHERE plan_id=?", (machine.name, p.id))
    co.db.commit()
    command = {"unchanged": ":", "edit": "echo updated > committed.txt", "revert": "git rm -q committed.txt"}[change]
    second = run_attempt(co, co.plan(p.id), machine, f"#!/bin/sh\n{command}\nexit 1\n")
    assert second["state"] == "FAILED" and second["start_sha"] == first["end_sha"]
    assert second["wip"]["base_sha"] == first["start_sha"]
    assert second["wip"]["head"]["base_sha"] == first["end_sha"]
    alternate_repo = tmp_path / "alternate-repo"
    _git("clone", str(tmp_path / "origin.git"), str(alternate_repo))
    _git("checkout", "-b", "master", first["start_sha"], cwd=alternate_repo)
    absent = subprocess.run(["git", "-C", str(alternate_repo), "cat-file", "-e", first["end_sha"]],
                            capture_output=True, check=False)
    assert absent.returncode != 0
    alternate = replace(machine, name="alternate", repo=str(alternate_repo),
                        worktree_root=str(tmp_path / "alternate-worktrees"),
                        remote_state_dir=str(tmp_path / "alternate-remote"))
    co.config = replace(co.config, machines={machine.name: replace(machine, enabled=False), alternate.name: alternate})
    co.resume(p.id)
    co.db.execute("UPDATE jobs SET machine=? WHERE plan_id=?", (alternate.name, p.id))
    co.db.commit()
    expected = "test ! -e committed.txt" if change == "revert" else (
        "test \"$(cat committed.txt)\" = " + ("updated" if change == "edit" else "committed"))
    third = run_attempt(co, co.plan(p.id), alternate, f"#!/bin/sh\n{expected}\n")
    assert third["state"] == "DONE", third
    assert third["resume"]["applied"] and third["start_sha"] == first["start_sha"]
    assert third["attempt"] == 2


@pytest.mark.parametrize("restored", [False, True])
def test_bug12654_stop_while_restoring_cannot_replace_cumulative_input(co, worker_case, tmp_path, restored):
    machine, p = writing_case(co, worker_case, tmp_path, "dynamic")
    run_attempt(co, p, machine, "#!/bin/sh\necho committed > committed.txt\n"
        "git add committed.txt\ngit commit -qm partial\necho unfinished > added.txt\nexit 1\n")
    co.resume(p.id)
    p = co.plan(p.id)
    complete = co._resume_work(p, p.jobs[0])
    original_apply = worker.apply_resume
    def interrupted_restore(*args):
        if restored:
            original_apply(*args)
        raise worker.WorkerStopped()
    with mock.patch.object(worker, "apply_resume", side_effect=interrupted_restore):
        second = run_attempt(co, p, machine, "#!/bin/sh\nexit 0\n")
    assert second["state"] == "STOPPED" and not second["agent_started"]
    co.resume(p.id)
    p = co.plan(p.id)
    assert co._resume_work(p, p.jobs[0]) == complete
    third = run_attempt(co, p, machine, "#!/bin/sh\ntest -f added.txt && test -f committed.txt\n")
    assert third["state"] == "DONE", third


@pytest.mark.parametrize("cleanup", [False, True])
def test_bug12655_stop_between_git_allocation_and_ownership_record_can_resume(co, worker_case, tmp_path, cleanup):
    machine, p = writing_case(co, worker_case, tmp_path, "dynamic")
    machine = replace(machine, cleanup_worktree=cleanup)
    co.config = replace(co.config, machines={machine.name: machine})
    payload = co._payload(p, p.jobs[0], "inspect feature", "continue", machine)
    remote = co._remote_job_dir(p.id, machine, "J1")
    remote.mkdir(parents=True)
    payload_file = remote / "payload.json"
    payload_file.write_text(json.dumps(payload))
    hook = ("import os, signal, sys\nfrom tessallite_bot import worker\n"
        "original = worker._git\n"
        "def stop_after_allocation(repo, *args, **kwargs):\n"
        "    result = original(repo, *args, **kwargs)\n"
        "    if args[:2] == ('worktree', 'add') and result[0] == 0:\n"
        "        os.kill(os.getpid(), signal.SIGTERM)\n"
        "    return result\n"
        "worker._git = stop_after_allocation\n"
        "sys.exit(worker.main(sys.argv[1:]))\n")
    completed = subprocess.run([sys.executable, "-c", hook, "--payload", str(payload_file)],
                               capture_output=True, text=True, check=False)
    assert completed.returncode == 1, completed.stderr
    first = json.loads((remote / "result.json").read_text())
    assert first["state"] == "STOPPED" and not first["agent_started"]
    assert first["branch"] == p.jobs[0].branch and first["end_sha"] == first["start_sha"]
    assert Path(first["worktree"]).exists() is not cleanup
    assert co._collect_job_result(p, p.jobs[0])
    co.db.commit()
    co.resume(p.id)
    second = run_attempt(co, co.plan(p.id), machine, "#!/bin/sh\nexit 0\n")
    assert second["state"] == "DONE", second
    assert second["start_sha"] == first["end_sha"] and second["attempt"] == 1
    assert second["worktree"] != first["worktree"]


@pytest.mark.parametrize("legacy_diagnostic", [False, True])
def test_bug12656_caught_preparation_error_keeps_diagnostics_mutable(co, worker_case, tmp_path, legacy_diagnostic):
    machine, p = writing_case(co, worker_case, tmp_path, "dynamic")
    run_attempt(co, p, machine, "#!/bin/sh\necho unfinished > added.txt\nexit 1\n")
    config = co.config
    co.config = replace(config, validation=replace(config.validation, require_plan_mentions_machine=True))
    co.resume(p.id)
    folder = co.plan_dir(p.id) / "J1"
    diagnostic = folder / "retry-error.txt"
    original_diagnostic = diagnostic.read_bytes()
    archive = folder / "attempts" / "0"
    if legacy_diagnostic:
        archive.mkdir(parents=True)
        (archive / diagnostic.name).write_bytes(original_diagnostic)
    co.config = config
    original_replace = os.replace
    def fail_receipt(source, target):
        if Path(target) == archive / "prepared.json":
            raise OSError("preparation publication unavailable")
        return original_replace(source, target)
    with mock.patch("os.replace", side_effect=fail_receipt):
        co.resume(p.id)
    assert co.plan(p.id).jobs[0].state == "BLOCKED"
    assert "publication unavailable" in diagnostic.read_text()
    immutable = {p.name: p.read_bytes() for p in archive.iterdir() if not p.name.endswith(".tmp")}
    restarted = Coordinator(config)
    try:
        restarted.resume(p.id)
        assert restarted.plan(p.id).jobs[0].state == "QUEUED"
        assert not diagnostic.exists()
        for name, data in immutable.items():
            assert (archive / name).read_bytes() == data
        second = run_attempt(restarted, restarted.plan(p.id), machine, "#!/bin/sh\ntest -f added.txt\n")
        assert second["state"] == "DONE", second
        assert second["resume"]["applied"]
    finally:
        restarted.close()


@contextmanager
def utc_day(day):
    moment = datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
    with mock.patch("tessallite_bot.coordinator.datetime", wraps=datetime) as coordinator_clock, \
            mock.patch("tessallite_bot.branches.datetime", wraps=datetime) as branch_clock, \
            mock.patch("tessallite_bot.task_ledger.datetime", wraps=datetime) as ledger_clock:
        for clock in (coordinator_clock, branch_clock, ledger_clock):
            clock.now.return_value = moment
        yield


@pytest.mark.parametrize("saved", [False, True])
@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("ending", ["failure", "stop"])
def test_bug12657_dated_branch_resumes_after_midnight_with_preserved_work(co, worker_case, tmp_path, saved, legacy, ending):
    machine, _ = writing_case(co, worker_case, tmp_path, "dynamic")
    pattern = "dated-{date}-{plan_id}-{job_id}"
    co.config = replace(co.config, repositories={"default": replace(co.config.repositories["default"], branch_pattern=pattern)})
    with utc_day("2026-01-01T23:59:59"):
        preview = {"jobs": [job(mode="code", branch_rule="dynamic")]}
        if saved:
            definition = SavedPlanConfig(name="dated", description="", text="inspect feature",
                repository="default", branch_rule="dynamic", branch=None, branch_pattern=pattern,
                machines=(machine.name,), max_runs=1, until=None, stop_on=("FAILED",),
                stop_when_output_contains=None, notify=("none",), approve_before=("none",), template=None)
            co.config = replace(co.config, saved_plans={definition.name: definition})
            planner = Path(co.config.agents[co.config.planner.agent].command)
            write_executable(planner, "#!/usr/bin/env python3\nprint(" + repr(json.dumps(preview)) + ")\n")
            p = co.run_saved_plan(definition.name)
            assert p.saved_plan == definition.name
        else:
            p, _ = co.create_plan("inspect feature", preview=preview)
        first = run_attempt(co, p, machine,
            "#!/usr/bin/env python3\nimport os, signal\nfrom pathlib import Path\n"
            "Path('added.txt').write_text('unfinished')\n" +
            ("os.kill(os.getppid(), signal.SIGTERM)\n" if ending == "stop" else "raise SystemExit(1)\n"),
            stop=ending == "stop")
    assert first["state"] == ("STOPPED" if ending == "stop" else "FAILED")
    branch = p.jobs[0].branch
    assert branch.startswith("dated-20260101-")
    inputs = co.plan_dir(p.id) / "J1" / "branch-inputs.json"
    if legacy:
        inputs.unlink(missing_ok=True)
    restarted = Coordinator(co.config)
    try:
        with utc_day("2026-01-02T00:00:01"):
            restarted.resume(p.id)
            retried = restarted.plan(p.id)
            assert retried.jobs[0].state == "QUEUED", restarted.job_result(retried.jobs[0])
            assert retried.jobs[0].branch == branch
            second = run_attempt(restarted, retried, machine, "#!/bin/sh\ntest -f added.txt\n")
        assert second["state"] == "DONE", second
        assert second["resume"]["applied"] and second["branch"] == branch
        assert json.loads(inputs.read_text())["date"] == "20260101"
    finally:
        restarted.close()


@pytest.mark.parametrize("legacy", [False, True])
def test_bug12657_amended_job_uses_its_own_derivation_day(co, legacy):
    co.config = replace(co.config, repositories={"default": replace(co.config.repositories["default"],
                                                                    branch_pattern="dated-{date}-{job_id}")})
    with utc_day("2026-01-01T12:00:00"):
        p = plan(co)
    with utc_day("2026-01-02T12:00:00"):
        preview = {"jobs": [job("J2", mode="code", branch_rule="dynamic")]}
        planner = Path(co.config.agents[co.config.planner.agent].command)
        write_executable(planner, "#!/usr/bin/env python3\nprint(" + repr(json.dumps(preview)) + ")\n")
        amended, _ = co.amend(p.id, "inspect feature on a new branch")
        branch = amended.jobs[1].branch
        assert branch == "dated-20260102-J2"
        co.stop(p.id)
    if legacy:
        (co.plan_dir(p.id) / "J2" / "branch-inputs.json").unlink(missing_ok=True)
    with utc_day("2026-01-03T12:00:00"):
        co.resume(p.id)
    assert co.plan(p.id).jobs[1].state == "QUEUED"
    assert co.plan(p.id).jobs[1].branch == branch


@pytest.mark.parametrize("damage", ["branch", "inputs", "pattern"])
def test_bug12657_persisted_date_does_not_bypass_current_authorization(co, damage):
    co.config = replace(co.config, repositories={"default": replace(co.config.repositories["default"],
                                                                    branch_pattern="dated-{date}-{job_id}")})
    with utc_day("2026-01-01T12:00:00"):
        p = plan(co, mode="code", branch_rule="dynamic")
        co.stop(p.id)
    if damage == "branch":
        co.db.execute("UPDATE jobs SET branch='unrelated' WHERE plan_id=?", (p.id,))
        co.db.commit()
    elif damage == "inputs":
        inputs = co.plan_dir(p.id) / "J1" / "branch-inputs.json"
        values = json.loads(inputs.read_text())
        values["repository"] = "unrelated"
        inputs.write_text(json.dumps(values))
    else:
        co.config = replace(co.config, repositories={"default": replace(co.config.repositories["default"],
                                                                        branch_pattern="different-{date}-{job_id}")})
    with utc_day("2026-01-02T12:00:00"):
        co.resume(p.id)
    assert co.plan(p.id).jobs[0].state == "BLOCKED"
    with mock.patch.object(co, "_dispatch") as dispatch:
        co.tick()
    dispatch.assert_not_called()


@pytest.mark.parametrize("prefix", ["A" * 52, "A" * 67])
def test_bug12658_configuration_rejects_prefixes_without_counter_headroom(co, prefix):
    source = co.config.source
    original = source.read_text()
    invalid = original.replace('plan_id_prefix = "T"', f'plan_id_prefix = "{prefix}"')
    with pytest.raises(ConfigError, match="plan_id_prefix"):
        config_store.validate_text(invalid, source)
    with pytest.raises(ConfigError, match="plan_id_prefix"):
        config_store.save_text(co, invalid)
    assert source.read_text() == original


def test_bug12658_longest_prefix_allocates_plans_across_999_to_1000(co):
    prefix = "A" * 51
    config_store.save_text(co, co.config.source.read_text().replace('plan_id_prefix = "T"',
                                                                  f'plan_id_prefix = "{prefix}"'))
    assert valid_plan_id(f"{prefix}-20260101-{2**63 - 1}")
    assert load_config(co.config.source).validation.plan_id_prefix == prefix
    with utc_day("2026-01-01T12:00:00"):
        co.db.executemany("INSERT INTO plans (id,revision,raw_plan_path,state,created_utc) VALUES (?,1,'','DONE',?)",
            [(f"{prefix}-20260101-{n:03d}", "2026-01-01T00:00:00+00:00") for n in range(1, 999)])
        co.db.commit()
        before = plan(co)
        after = plan(co)
    assert before.id.endswith("-999") and after.id.endswith("-1000")
    assert co.plan_dir(before.id).is_dir() and co.plan_dir(after.id).is_dir()
    assert co.plan(after.id).jobs[0].state == "QUEUED"
