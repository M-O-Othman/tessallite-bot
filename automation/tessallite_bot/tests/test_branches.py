"""Branch rules: protected branches are preserved at every layer; dynamic names.

Protection must hold in the planner, before dispatch and in the worker (before and
after the agent runs), and must fail closed: ``main`` stays protected even when a
payload carries no protected list.
"""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

from tessallite_bot.branches import render_branch_name, sanitize_ref
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.tests import test_orchestrator as base
from tessallite_bot.tests.test_orchestrator import ConfigDrivenTestCase, write_executable
from tessallite_bot.worker import execute_job

REPOSITORIES = """
[repositories.mirror]
default = true
remote_url = "https://example.invalid/mirror.git"
allowed_remotes = ["https://example.invalid/mirror.git"]
protected_branches = ["main", "issue-group-*"]
branch_pattern = "bot/{plan_id}-{task}"
base_branch = "master"
"""

COMMITTING_AGENT = (
    "#!/usr/bin/env python3\n"
    "import os, subprocess, pathlib\n"
    "pathlib.Path('ran.marker').write_text('x')\n"
    "subprocess.run(['git','add','ran.marker'], capture_output=True)\n"
    "subprocess.run(['git','-c','user.email=a@b.c','-c','user.name=t','commit','-qm','work'],"
    " capture_output=True)\n"
    "print('committed in ' + os.getcwd())\n"
)


class WorkerBranchCase(ConfigDrivenTestCase):
    _make_repo = base.TestWorkerRepositoryGuards._make_repo
    _payload = base.TestWorkerRepositoryGuards._payload

    def writing_payload(self, repo: Path, branch: str | None, **policy) -> dict:
        write_executable(self.tmp / "commit-agent", COMMITTING_AGENT)
        payload = self._payload(repo, mode="code", branch=branch)
        payload["agent"]["command"] = str(self.tmp / "commit-agent")
        payload["writes"] = True
        payload["mode_allows_branch_creation"] = False
        payload["mode_allows_main"] = policy.pop("mode_allows_main", False)
        payload["branch_policy"] = policy
        return payload

    def checkout(self, repo: Path, branch: str) -> None:
        subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", branch], check=True)


class TestWorkerProtectsBranches(WorkerBranchCase):
    def test_protected_target_is_refused_before_the_agent_runs(self):
        repo = self._make_repo("repo-main", "https://example.invalid/mirror.git")
        self.checkout(repo, "main")
        payload = self.writing_payload(repo, "main", protected=["main"], mode_allows_main=True)
        result = execute_job(payload, self.tmp / "job-main")
        self.assertEqual(result["state"], "BLOCKED")
        self.assertIn("protected", result["error"])
        self.assertFalse((repo / "ran.marker").exists(), "the agent must not have run")

    def test_repository_permission_and_mode_together_allow_a_protected_write(self):
        repo = self._make_repo("repo-allowed", "https://example.invalid/mirror.git")
        self.checkout(repo, "main")
        payload = self.writing_payload(
            repo, "main", protected=["main"], allow_protected_writes=["main"], mode_allows_main=True
        )
        result = execute_job(payload, self.tmp / "job-allowed")
        self.assertEqual(result["state"], "DONE", result.get("error"))
        self.assertNotEqual(result["start_sha"], result["end_sha"])

    def test_repository_permission_without_mode_permission_is_refused(self):
        repo = self._make_repo("repo-mode", "https://example.invalid/mirror.git")
        self.checkout(repo, "main")
        payload = self.writing_payload(repo, "main", allow_protected_writes=["main"])
        result = execute_job(payload, self.tmp / "job-mode")
        self.assertEqual(result["state"], "BLOCKED")

    def test_main_is_protected_even_without_a_protected_list(self):
        repo = self._make_repo("repo-closed", "https://example.invalid/mirror.git")
        self.checkout(repo, "main")
        payload = self.writing_payload(repo, None)
        payload.pop("branch_policy")
        payload["worker"].pop("protected_branches", None)
        result = execute_job(payload, self.tmp / "job-closed")
        self.assertEqual(result["state"], "BLOCKED")
        self.assertIn("'main' is protected", result["error"])

    def test_protected_patterns_match(self):
        repo = self._make_repo("repo-pattern", "https://example.invalid/mirror.git")
        self.checkout(repo, "issue-group-7")
        payload = self.writing_payload(repo, "issue-group-7", protected=["issue-group-*"])
        result = execute_job(payload, self.tmp / "job-pattern")
        self.assertEqual(result["state"], "BLOCKED")
        self.assertIn("issue-group-7", result["error"])

    def test_an_agent_that_moves_another_protected_branch_is_blocked(self):
        repo = self._make_repo("repo-other", "https://example.invalid/mirror.git")
        subprocess.run(["git", "-C", str(repo), "branch", "issue-group-1"], check=True)
        self.checkout(repo, "feature-x")
        write_executable(
            self.tmp / "sneaky",
            "#!/usr/bin/env python3\nimport subprocess\n"
            "subprocess.run(['git','commit','--allow-empty','-qm','x'], capture_output=True)\n"
            "subprocess.run(['git','branch','-f','issue-group-1','HEAD'], capture_output=True)\n",
        )
        payload = self.writing_payload(repo, "feature-x", protected=["issue-group-*"])
        payload["agent"]["command"] = str(self.tmp / "sneaky")
        result = execute_job(payload, self.tmp / "job-other")
        self.assertEqual(result["state"], "BLOCKED")
        self.assertIn("issue-group-1", result["policy"]["protected_changed"])

    def test_deleting_a_protected_branch_is_blocked(self):
        repo = self._make_repo("repo-delete", "https://example.invalid/mirror.git")
        subprocess.run(["git", "-C", str(repo), "branch", "main"], check=True)
        self.checkout(repo, "feature-y")
        write_executable(
            self.tmp / "deleter",
            "#!/usr/bin/env python3\nimport subprocess\n"
            "subprocess.run(['git','branch','-D','main'], capture_output=True)\n",
        )
        payload = self.writing_payload(repo, "feature-y")
        payload["agent"]["command"] = str(self.tmp / "deleter")
        result = execute_job(payload, self.tmp / "job-delete")
        self.assertEqual(result["state"], "BLOCKED")
        self.assertIn("main", result["policy"]["deleted_branches"])


class TestDynamicBranches(WorkerBranchCase):
    def test_pattern_rendering_and_sanitising(self):
        name = render_branch_name(
            "bot/{plan_id}-{task}", {"plan_id": "P-20261025-001", "task": "Fix the login bug, now!"}
        )
        self.assertEqual(name, "bot/P-20261025-001-fix-the-login-bug-now")
        self.assertEqual(sanitize_ref("feature/..odd name~^:?*[x.lock"), "feature/odd-name-x")
        with self.assertRaises(ValueError):
            render_branch_name("bot/{unknown}", {})

    def test_worker_creates_the_branch_in_a_worktree_and_commits_on_it(self):
        repo = self._make_repo("repo-dyn", "https://example.invalid/mirror.git")
        payload = self.writing_payload(
            repo, "bot/T-1-new-work", protected=["main"], create_branch=True, base_ref="master"
        )
        payload["worktree_root"] = str(self.tmp / "worktrees")
        payload["create_worktree"] = True
        result = execute_job(payload, self.tmp / "job-dyn")
        self.assertEqual(result["state"], "DONE", result.get("error"))
        head = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "bot/T-1-new-work"], capture_output=True, text=True
        ).stdout.strip()
        self.assertEqual(head, result["end_sha"])
        self.assertNotEqual(result["start_sha"], result["end_sha"])
        # the checkout itself is untouched
        self.assertFalse((repo / "ran.marker").exists())

    def test_a_dynamic_branch_without_a_worktree_is_refused(self):
        repo = self._make_repo("repo-nowt", "https://example.invalid/mirror.git")
        payload = self.writing_payload(repo, "bot/T-1-x", create_branch=True)
        result = execute_job(payload, self.tmp / "job-nowt")
        self.assertEqual(result["state"], "BLOCKED")
        self.assertIn("worktree", result["error"])


class RepositoryCase(ConfigDrivenTestCase):
    """A configuration with a declared repository; the planner returns one job."""

    job = {"machine": "alpha", "agent": "fakeagent", "depends_on": []}
    override: dict = {}

    def planner_payload(self) -> dict:
        return {"jobs": [dict(self.job, id="J1", **self.override)]}

    def setUp(self) -> None:
        super().setUp()
        self.config_path.write_text(
            self.config_path.read_text(encoding="utf-8") + REPOSITORIES, encoding="utf-8"
        )
        self.coordinator = Coordinator(self.load())
        self.addCleanup(self.coordinator.close)


class TestCoordinatorProtectsBranches(RepositoryCase):
    override = {"mode": "main-write", "branch": "main", "instructions": "write main"}

    def test_planning_refuses_a_protected_branch(self):
        plan, interpretation = self.coordinator.create_plan("On alpha write to main.")
        self.assertEqual(plan.jobs[0].state, "BLOCKED")
        self.assertIn("protected", interpretation.jobs[0].problems[0])
        result = self.coordinator.job_result(plan.jobs[0])
        self.assertIn("protected", result["error"])

    def test_dispatch_refuses_a_protected_branch_that_bypassed_planning(self):
        plan, _ = self.coordinator.create_plan("On alpha write to main.")
        job_id = plan.jobs[0].id
        self.coordinator.db.execute(
            "UPDATE jobs SET state = 'QUEUED', branch = 'issue-group-3', mode = 'code' WHERE id = ?",
            (job_id,),
        )
        self.coordinator.db.commit()
        self.coordinator.tick()
        job = self.coordinator.plan(plan.id).jobs[0]
        self.assertEqual(job.state, "BLOCKED")
        self.assertIsNone(job.remote_pid)
        self.assertIn("protected", self.coordinator.job_result(job)["error"])


class TestCoordinatorNamesDynamicBranches(RepositoryCase):
    override = {"mode": "code", "branch": None, "branch_rule": "dynamic", "instructions": "Add the export button"}

    def test_dynamic_branch_is_named_from_the_repository_pattern(self):
        plan, _ = self.coordinator.create_plan("On alpha add the export button on a new branch.")
        job = plan.jobs[0]
        self.assertEqual(job.state, "QUEUED")
        self.assertEqual(job.branch, f"bot/{plan.id}-add-the-export-button")
        self.assertEqual(job.branch_rule, "dynamic")
        self.assertEqual(job.repository, "mirror")

    def test_payload_asks_the_worker_to_create_the_branch(self):
        plan, _ = self.coordinator.create_plan("On alpha add the export button on a new branch.")
        job = plan.jobs[0]
        machine = self.coordinator.config.machine("alpha")
        payload = self.coordinator._payload(plan, job, "", "prompt", machine)
        self.assertTrue(payload["branch_policy"]["create_branch"])
        self.assertEqual(payload["branch_policy"]["base_ref"], "master")
        self.assertIn("main", payload["branch_policy"]["protected"])
        self.assertIn("issue-group-*", payload["branch_policy"]["protected"])
        json.dumps(payload)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
