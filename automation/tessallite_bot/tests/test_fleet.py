"""Fleet scheduling: machine choice, job limits, one writer per branch, SSH dispatch.

The SSH test puts an ``ssh`` shim first on PATH.  The coordinator's real SSH code
path runs unchanged (argument building, payload delivery over stdin, detached
start, result collection); the shim records each call and runs the remote
command locally.  The live run against a second machine is recorded in
docs/VERIFICATION_LOG.md.
"""

from __future__ import annotations

import json
import os
import time
import unittest
from pathlib import Path

from tessallite_bot import fleet
from tessallite_bot.config import ConfigError, load_config
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.tests import test_orchestrator as base
from tessallite_bot.tests.test_orchestrator import ConfigDrivenTestCase, write_executable

SSH_SHIM = """\
#!/usr/bin/env python3
import json, subprocess, sys
args = sys.argv[1:]
options, i = [], 0
while i < len(args):
    if args[i] == "-o":
        options.append(args[i + 1]); i += 2; continue
    if args[i].startswith("-"):
        i += 1; continue
    break
host, command = args[i], args[i + 1]
with open({log!r}, "a") as handle:
    handle.write(json.dumps({{"host": host, "options": options, "command": command}}) + "\\n")
sys.exit(subprocess.run(["/bin/sh", "-c", command]).returncode)
"""


class FleetCase(ConfigDrivenTestCase):
    """Two machines; the planner's jobs are set per test."""

    jobs: list[dict] = []

    def planner_payload(self) -> dict:
        return {"jobs": self.jobs}

    def make_repos(self) -> None:
        for name in ("repo-alpha", "repo-beta"):
            base.TestWorkerRepositoryGuards._make_repo(self, name, "https://example.invalid/mirror.git")

    def edit_config(self, *pairs: tuple[str, str]) -> None:
        text = self.config_path.read_text(encoding="utf-8")
        for old, new in pairs:
            self.assertIn(old, text)
            text = text.replace(old, new)
        self.config_path.write_text(text, encoding="utf-8")

    def coordinator(self) -> Coordinator:
        coordinator = Coordinator(self.load())
        self.addCleanup(coordinator.close)
        return coordinator

    def run_until_done(self, coordinator: Coordinator, plan_id: str, seconds: float = 30) -> None:
        deadline = time.time() + seconds
        while time.time() < deadline:
            coordinator.tick()
            if all(j.state not in {"QUEUED", "RUNNING"} for j in coordinator.plan(plan_id).jobs):
                return
            time.sleep(0.2)
        self.fail("jobs did not finish")


def read_job(machine: str = "any", job_id: str = "J1", **extra) -> dict:
    return {"id": job_id, "machine": machine, "agent": "fakeagent", "mode": "read", "branch": None,
            "depends_on": [], "instructions": "Read and report.", **extra}


class TestPlacement(FleetCase):
    jobs = [read_job()]

    def test_any_job_goes_to_the_least_loaded_eligible_machine(self):
        coordinator = self.coordinator()
        db, cfg = coordinator.db, coordinator.config
        first = fleet.place_job(db, cfg, "any", "fakeagent", None, [])
        self.assertEqual(first.machine.name, "alpha")
        db.execute(
            "INSERT INTO jobs (id, plan_id, machine, agent, mode, depends_on_json, state) "
            "VALUES ('X:J9','X','alpha','fakeagent','read','[]','RUNNING')"
        )
        second = fleet.place_job(db, cfg, "any", "fakeagent", None, [])
        self.assertEqual(second.machine.name, "beta")
        db.execute(
            "INSERT INTO jobs (id, plan_id, machine, agent, mode, depends_on_json, state) "
            "VALUES ('X:J8','X','beta','fakeagent','read','[]','RUNNING')"
        )
        full = fleet.place_job(db, cfg, "any", "fakeagent", None, [])
        self.assertIsNone(full.machine)
        self.assertTrue(full.wait)

    def test_capabilities_and_allowed_machines_narrow_the_choice(self):
        self.edit_config(('ssh = "beta"', 'ssh = "beta"\ncapabilities = ["gpu"]'))
        coordinator = self.coordinator()
        placed = fleet.place_job(coordinator.db, coordinator.config, "any", "fakeagent", None, ["gpu"])
        self.assertEqual(placed.machine.name, "beta")
        nowhere = fleet.place_job(coordinator.db, coordinator.config, "any", "fakeagent", None, ["gpu"], ["alpha"])
        self.assertIsNone(nowhere.machine)
        self.assertFalse(nowhere.wait)

    def test_a_machine_job_limit_is_respected(self):
        self.edit_config(('ssh = "alpha"', 'ssh = "alpha"\nmax_jobs = 2'))
        coordinator = self.coordinator()
        db = coordinator.db
        for n in (1, 2):
            placed = fleet.place_job(db, coordinator.config, "alpha", "fakeagent", None, [])
            self.assertIsNotNone(placed.machine, n)
            # running work in other repositories of the same machine
            db.execute(
                "INSERT INTO jobs (id, plan_id, machine, agent, mode, depends_on_json, state, repository) "
                f"VALUES ('X:J{n}','X','alpha','fakeagent','read','[]','RUNNING','elsewhere-{n}')"
            )
        self.assertTrue(fleet.place_job(db, coordinator.config, "alpha", "fakeagent", None, []).wait)

    def test_one_job_at_a_time_per_checkout_even_below_the_limit(self):
        self.edit_config(('ssh = "alpha"', 'ssh = "alpha"\nmax_jobs = 2'))
        coordinator = self.coordinator()
        db = coordinator.db
        db.execute(
            "INSERT INTO jobs (id, plan_id, machine, agent, mode, depends_on_json, state) "
            "VALUES ('X:J1','X','alpha','fakeagent','read','[]','RUNNING')"
        )
        named = fleet.place_job(db, coordinator.config, "alpha", "fakeagent", None, [])
        self.assertIsNone(named.machine)
        self.assertTrue(named.wait)
        self.assertIn("already working in this repository", named.reason)
        self.assertEqual(fleet.place_job(db, coordinator.config, "any", "fakeagent", None, []).machine.name, "beta")

    def test_an_ip_address_is_refused_as_a_machine_host(self):
        self.edit_config(('ssh = "beta"', 'ssh = "192.168.1.20"'))
        with self.assertRaises(ConfigError) as ctx:
            load_config(self.config_path)
        self.assertIn("host name", str(ctx.exception))

    def test_an_any_job_that_no_machine_can_run_is_blocked_with_the_reason(self):
        coordinator = self.coordinator()
        plan, _ = coordinator.create_plan("Read and report.")
        coordinator.db.execute("UPDATE jobs SET requires_json = '[\"gpu\"]'")
        coordinator.db.commit()
        coordinator.tick()
        job = coordinator.plan(plan.id).jobs[0]
        self.assertEqual(job.state, "BLOCKED")
        self.assertIn("capabilities gpu", coordinator.job_result(job)["error"])


class TestRepositoriesAndCheckouts(FleetCase):
    def test_a_legacy_file_describes_one_default_repository(self):
        cfg = self.load()
        self.assertEqual(list(cfg.repositories), ["default"])
        self.assertEqual(cfg.repository(None).allowed_remotes, ("https://example.invalid/mirror.git",))
        self.assertEqual(cfg.checkout(cfg.machine("alpha"), None), str(self.tmp / "repo-alpha"))

    def test_named_repositories_and_checkouts(self):
        text = self.config_path.read_text(encoding="utf-8")
        text = text.replace('repo = "' + str(self.tmp / "repo-beta") + '"',
                            'repo = "' + str(self.tmp / "repo-beta") + '"\ncheckouts = { other = "/srv/other" }')
        text += "\n[repositories.mirror]\ndefault = true\n\n[repositories.other]\nprotected_branches = [\"release-*\"]\n"
        self.config_path.write_text(text, encoding="utf-8")
        cfg = self.load()
        self.assertEqual(cfg.default_repository().name, "mirror")
        self.assertEqual(cfg.checkout(cfg.machine("beta"), "other"), "/srv/other")
        self.assertIsNone(cfg.checkout(cfg.machine("alpha"), "other"))
        coordinator = Coordinator(cfg)
        self.addCleanup(coordinator.close)
        placed = fleet.place_job(coordinator.db, cfg, "any", "fakeagent", "other", [])
        self.assertEqual(placed.machine.name, "beta")


class TestPlanIdsAcrossProcesses(FleetCase):
    jobs = [read_job("alpha")]

    def test_a_plan_created_while_another_is_being_planned_gets_its_own_id(self):
        first = self.coordinator()
        second = self.coordinator()  # another process on the same database
        real = first._interpret
        inner = []

        def interpret_slowly(*args, **kwargs):
            # while the first plan is being interpreted, the other process creates one
            inner.append(second.create_plan("On alpha read and report.")[0].id)
            return real(*args, **kwargs)

        first._interpret = interpret_slowly
        outer, _ = first.create_plan("On alpha read and report.")
        self.assertNotEqual(outer.id, inner[0])
        self.assertEqual(outer.state, "RUNNING")
        self.assertEqual(len({p.id for p in first.plans()}), 2)


class TestOneWriterPerBranch(FleetCase):
    jobs = [
        {"id": "J1", "machine": "alpha", "agent": "fakeagent", "mode": "code", "branch": "feature-x",
         "depends_on": [], "instructions": "Write on feature-x."},
        {"id": "J2", "machine": "beta", "agent": "fakeagent", "mode": "code", "branch": "feature-x",
         "depends_on": [], "instructions": "Write on feature-x."},
    ]

    def setUp(self) -> None:
        super().setUp()
        self.coord = self.coordinator()
        self.dispatched: list[str] = []

        def fake_dispatch(plan, job, machine=None):
            self.dispatched.append(job.id)
            self.coord.db.execute("UPDATE jobs SET state = 'RUNNING' WHERE id = ?", (job.id,))
            self.coord.db.commit()
            return None

        self.coord._dispatch = fake_dispatch

    def test_two_queued_writers_on_one_branch_run_one_at_a_time_across_machines(self):
        plan, _ = self.coord.create_plan("On alpha and beta write to feature-x.")
        self.coord.tick()
        self.assertEqual(len(self.dispatched), 1, "exactly one writer may own the branch")
        states = {j.short_id: j.state for j in self.coord.plan(plan.id).jobs}
        self.assertEqual(sorted(states.values()), ["QUEUED", "RUNNING"])
        # the owner finishes; the other writer is dispatched on the next pass
        self.coord.db.execute("UPDATE jobs SET state = 'DONE' WHERE id = ?", (self.dispatched[0],))
        self.coord.db.commit()
        self.coord.tick()
        self.assertEqual(len(self.dispatched), 2)

    def test_the_rule_holds_across_plans(self):
        first, _ = self.coord.create_plan("On alpha and beta write to feature-x.")
        second, _ = self.coord.create_plan("On alpha and beta write to feature-x.")
        self.coord.tick()
        running = self.coord.db.execute("SELECT COUNT(*) AS n FROM jobs WHERE state = 'RUNNING'").fetchone()["n"]
        self.assertEqual(running, 1)


class TestSshDispatch(FleetCase):
    jobs = [read_job("beta")]

    def setUp(self) -> None:
        super().setUp()
        self.make_repos()
        bindir = self.tmp / "bin"
        bindir.mkdir()
        self.ssh_log = self.tmp / "ssh-calls.jsonl"
        write_executable(bindir / "ssh", SSH_SHIM.format(log=str(self.ssh_log)))
        old_path = os.environ.get("PATH", "")
        os.environ["PATH"] = f"{bindir}{os.pathsep}{old_path}"
        self.addCleanup(os.environ.__setitem__, "PATH", old_path)
        self.edit_config(('ssh = "beta"', 'ssh = "beta"\nssh_user = "worker"'))

    def calls(self) -> list[dict]:
        return [json.loads(line) for line in self.ssh_log.read_text(encoding="utf-8").splitlines()]

    def test_a_job_is_delivered_started_and_collected_over_ssh(self):
        coordinator = self.coordinator()
        machine = coordinator.config.machine("beta")
        stale = Path(machine.remote_state_dir) / "jobs"
        plan, _ = coordinator.create_plan("On beta read and report.")
        # a stale result from an earlier attempt must not be taken as this run's result
        stale_dir = stale / plan.id / "J1"
        stale_dir.mkdir(parents=True)
        (stale_dir / "result.json").write_text(json.dumps({"state": "FAILED"}), encoding="utf-8")
        self.run_until_done(coordinator, plan.id)
        job = coordinator.plan(plan.id).jobs[0]
        self.assertEqual(job.state, "DONE", coordinator.job_result(job))
        self.assertEqual(job.machine, "beta")
        calls = self.calls()
        self.assertTrue(calls)
        self.assertTrue(all(c["host"] == "worker@beta" for c in calls))
        self.assertIn("BatchMode=yes", calls[0]["options"])
        commands = " ".join(c["command"] for c in calls)
        for module in ("worker.py", "agents.py", "models.py", "branches.py", "payload.json"):
            self.assertIn(module, commands)
        self.assertIn("nohup", commands)
        self.assertEqual(coordinator.job_result(job)["machine"], "beta")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
