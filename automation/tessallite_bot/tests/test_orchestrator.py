"""Tests for the tessallite-bot coordinator itself.

These exercise the failure paths that matter (spec §11.10): fake CLI output,
wrong Git remote, two writers to one branch, occupied host, restart without
double-launch and a missing GPT findings file.  They are tests of the
orchestrator, not a Tessallite test suite.

Everything is driven by a configuration file written by the test, which also
demonstrates that no machine, repository or agent fact is hard-coded in the
implementation.
"""

from __future__ import annotations

import json
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tessallite_bot import planner as planner_module  # noqa: E402
from tessallite_bot.coordinator import Coordinator  # noqa: E402
from tessallite_bot.config import ConfigError, load_config  # noqa: E402
from tessallite_bot.worker import execute_job  # noqa: E402

FAKE_PLANNER = """\
#!/usr/bin/env python3
import sys
sys.stdout.write({payload!r})
"""

FAKE_AGENT = """\
#!/usr/bin/env python3
import os, sys
sys.stdout.write("agent ran in " + os.getcwd() + "\\n")
sys.exit(0)
"""


def write_executable(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)
    return path


def build_config(tmp: Path, **overrides) -> Path:
    """Write a configuration file for the test.  No site facts live in the code."""
    state_root = tmp / "state"
    config_body = textwrap.dedent(
        f"""
        [paths]
        state_root = "{state_root}"
        database = "{state_root}/state.sqlite3"
        plans_dir = "{state_root}/plans"
        local_work_dir = "{state_root}/work"

        [git]
        repository = "example/mirror"
        remote_url = "https://example.invalid/mirror.git"
        allowed_remotes = ["https://example.invalid/mirror.git"]
        fetch_before_run = false
        allow_dirty_worktree = false

        [planner]
        agent = "fakeplanner"
        max_passes = 1
        timeout_seconds = 60
        system_prompt = "Interpret the workplan into JSON."

        [worker]
        governing_files = ["AGENTS.md"]
        extra_instructions = ""
        include_full_plan = true
        verify_remote_before_run = true
        require_clean_worktree = false
        result_file = "result.json"
        lock_file = "machine.lock"
        lock_wait_seconds = 0.0

        [dispatch]
        poll_interval_seconds = 0.05
        max_jobs_per_machine = 1
        ssh_connect_timeout = 5
        remote_command_timeout = 10
        result_poll_seconds = 0.05

        [validation]
        allowed_modes = ["read", "code", "main-write"]
        require_branch_in_plan = true
        require_plan_mentions_machine = true
        max_jobs_per_plan = 8
        plan_id_prefix = "T"

        [modes.read]
        writes = false
        allows_branch_creation = false
        allows_main = false
        requires_named_branch = false

        [modes.code]
        writes = true
        allows_branch_creation = false
        allows_main = false
        requires_named_branch = true

        [modes.main-write]
        writes = true
        allows_branch_creation = false
        allows_main = true
        requires_named_branch = true

        [agents.fakeplanner]
        command = "{tmp}/fake-planner"
        args = []
        prompt_via = "stdin"
        message_file = false

        [agents.fakeagent]
        command = "{tmp}/fake-agent"
        args = []
        prompt_via = "stdin"
        message_file = false

        [machines.alpha]
        enabled = true
        ssh = "alpha"
        repo = "{tmp}/repo-alpha"
        agents = ["fakeagent"]
        python = "python3"
        remote_state_dir = "{state_root}"
        local = false

        [machines.beta]
        enabled = true
        ssh = "beta"
        repo = "{tmp}/repo-beta"
        agents = ["fakeagent"]
        python = "python3"
        remote_state_dir = "{state_root}"
        local = false

        [aliases]
        "machine 1" = "alpha"
        "machine 2" = "beta"
        """
    )
    for key, value in overrides.items():
        config_body = config_body.replace(f"{key} = ", f"{key} = {value} # ", 1)
    path = tmp / "config.toml"
    path.write_text(config_body, encoding="utf-8")
    return path


class ConfigDrivenTestCase(unittest.TestCase):
    def setUp(self) -> None:
        import tempfile

        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

        write_executable(
            self.tmp / "fake-planner",
            FAKE_PLANNER.format(payload=json.dumps(self.planner_payload())),
        )
        write_executable(self.tmp / "fake-agent", FAKE_AGENT)
        self.config_path = build_config(self.tmp)

    def planner_payload(self) -> dict:
        return {
            "jobs": [
                {
                    "id": "J1",
                    "machine": "alpha",
                    "agent": "fakeagent",
                    "mode": "read",
                    "branch": None,
                    "depends_on": [],
                    "instructions": "Read the plan and report.",
                }
            ]
        }

    def load(self):
        return load_config(self.config_path)


class TestConfigurationIsTheOnlySourceOfFacts(ConfigDrivenTestCase):
    def test_missing_config_is_an_error_not_a_default(self):
        with self.assertRaises(ConfigError):
            load_config(self.tmp / "does-not-exist.toml")

    def test_machine_facts_come_from_the_file(self):
        config = self.load()
        self.assertEqual(sorted(config.machines), ["alpha", "beta"])
        self.assertEqual(config.resolve_machine("machine 1").name, "alpha")
        self.assertEqual(config.git.allowed_remotes, ("https://example.invalid/mirror.git",))

    def test_unconfigured_planner_agent_is_rejected(self):
        text = self.config_path.read_text(encoding="utf-8").replace(
            'agent = "fakeplanner"', 'agent = "notconfigured"'
        )
        broken = self.tmp / "broken.toml"
        broken.write_text(text, encoding="utf-8")
        with self.assertRaises(ConfigError):
            load_config(broken)

    def test_code_contains_no_site_specific_names(self):
        package = Path(planner_module.__file__).parent
        forbidden = ["cleo", "linuxOX", "roshmagicbook", "tessallite-workspace"]
        shipped = [
            p
            for pattern in ("*.py", "web/*.py", "data/*.toml", "web/static/*.js", "web/static/*.html")
            for p in package.glob(pattern)
        ]
        for path in shipped:
            body = path.read_text(encoding="utf-8").lower()
            for name in forbidden:
                self.assertNotIn(name.lower(), body, f"{path.name} hard-codes {name!r}")

    def test_the_team_skills_are_not_written_for_one_project(self):
        # skills/ is installed for every project the team works on; each project's own rules
        # come from its CLAUDE.md / AGENTS.md, never from the skills
        skills = Path(planner_module.__file__).parents[2] / "skills"
        files = sorted(skills.glob("*/SKILL.md"))
        self.assertTrue(files, "no skills shipped")
        forbidden = ["tessallite", "query-router", "model-service", "issue hub", "linuxox", "roshmagicbook",
                     "acme-demo", "run-like-ci", "fast-deploy", "sqlglot", "connector_qualify"]
        for path in files:
            body = path.read_text(encoding="utf-8").lower()
            for name in forbidden:
                self.assertNotIn(name, body, f"{path.parent.name} names {name!r}")


class TestPlannerOutput(ConfigDrivenTestCase):
    def test_valid_planner_output_produces_jobs(self):
        config = self.load()
        plan_text = "On alpha use the fake agent to read the issues."
        jobs, problems = planner_module.validate_jobs(config, self.planner_payload(), plan_text)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].machine, "alpha")
        self.assertEqual(jobs[0].state, "QUEUED")
        self.assertEqual(problems, [])

    def test_invalid_planner_output_is_rejected(self):
        config = self.load()
        jobs, problems = planner_module.validate_jobs(config, {"nope": True}, "text")
        self.assertEqual(jobs, [])
        self.assertTrue(problems)

    def test_machine_not_in_plan_is_blocked(self):
        config = self.load()
        payload = self.planner_payload()
        jobs, problems = planner_module.validate_jobs(config, payload, "no machine named here")
        self.assertEqual(jobs[0].state, "BLOCKED")
        self.assertTrue(problems)

    def test_branch_not_named_in_plan_is_blocked(self):
        config = self.load()
        payload = self.planner_payload()
        payload["jobs"][0].update(mode="code", branch="feature-x")
        jobs, problems = planner_module.validate_jobs(
            config, payload, "On alpha use the fake agent to read the issues."
        )
        self.assertEqual(jobs[0].state, "BLOCKED")
        self.assertTrue(any("feature-x" in p for p in problems))

    def test_agent_not_installed_on_machine_is_blocked(self):
        config = self.load()
        payload = self.planner_payload()
        payload["jobs"][0]["agent"] = "fakeplanner"
        jobs, _ = planner_module.validate_jobs(
            config, payload, "On alpha use the fake agent to read the issues."
        )
        self.assertEqual(jobs[0].state, "BLOCKED")


class TestWorkerRepositoryGuards(ConfigDrivenTestCase):
    def _make_repo(self, name: str, remote: str) -> Path:
        repo = self.tmp / name
        repo.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", "-b", "master", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", remote], check=True)
        (repo / "README.md").write_text("x", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
        subprocess.run(
            ["git", "-C", str(repo), "-c", "user.email=a@b.c", "-c", "user.name=t",
             "commit", "-qm", "init"],
            check=True,
        )
        return repo

    def _payload(self, repo: Path, mode: str = "read", branch=None) -> dict:
        return {
            "plan_id": "T-1",
            "job_id": "J1",
            "machine": "alpha",
            "agent_name": "fakeagent",
            "mode": mode,
            "branch": branch,
            "repo": str(repo),
            "prompt": "do the thing",
            "plan_file": str(self.tmp / "plan.md"),
            "lock_path": str(self.tmp / "machine.lock"),
            "git": {"allowed_remotes": ["https://example.invalid/mirror.git"], "fetch_before_run": False},
            "worker": {
                "verify_remote_before_run": True,
                "require_clean_worktree": False,
                "result_file": "result.json",
                "lock_file": "machine.lock",
                "lock_wait_seconds": 0.0,
            },
            "agent": {
                "name": "fakeagent",
                "command": str(self.tmp / "fake-agent"),
                "args": [],
                "prompt_via": "stdin",
                "sandbox": "",
                "timeout_seconds": 60,
                "message_file": False,
                "env": {},
            },
        }

    def test_wrong_git_remote_blocks_the_job(self):
        repo = self._make_repo("repo-wrong", "https://somewhere.else.invalid/other.git")
        result = execute_job(self._payload(repo), self.tmp / "job-wrong")
        self.assertEqual(result["state"], "BLOCKED")
        self.assertIn("not an authorised mirror", result["error"])

    def test_authorised_remote_runs_the_agent(self):
        repo = self._make_repo("repo-ok", "https://example.invalid/mirror.git")
        result = execute_job(self._payload(repo), self.tmp / "job-ok")
        self.assertEqual(result["state"], "DONE")
        self.assertEqual(result["agent_exit_code"], 0)
        self.assertTrue(result["start_sha"])

    def test_named_branch_must_be_checked_out(self):
        repo = self._make_repo("repo-branch", "https://example.invalid/mirror.git")
        current = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True,
        ).stdout.strip()
        result = execute_job(self._payload(repo, mode="code", branch="feature-x"), self.tmp / "job-branch")
        self.assertEqual(result["state"], "BLOCKED")
        self.assertIn(current, result["error"])

    def test_empty_review_output_is_blocked(self):
        repo = self._make_repo("repo-review", "https://example.invalid/mirror.git")
        write_executable(
            self.tmp / "empty-review",
            "#!/usr/bin/env python3\n"
            "import sys\n"
            "open(sys.argv[sys.argv.index('--out') + 1], 'w').write('')\n",
        )
        payload = self._payload(repo)
        payload["agent"].update(
            command=str(self.tmp / "empty-review"),
            args=["--out", "{message_file}"],
            message_file=True,
            output_file="Deep-review findings.md",
            require_nonempty_output=True,
            prompt_content="task",
        )
        payload["prompt"] = "the whole plan text"
        payload["instructions"] = "review exactly this"
        result = execute_job(payload, self.tmp / "job-review")
        self.assertEqual(result["state"], "BLOCKED")
        self.assertIn("not an approval", result["error"])

    def test_task_only_prompt_uses_the_exact_assigned_wording(self):
        repo = self._make_repo("repo-task", "https://example.invalid/mirror.git")
        payload = self._payload(repo)
        payload["agent"].update(prompt_content="task")
        payload["prompt"] = "the whole plan text"
        payload["instructions"] = "review exactly this"
        job_dir = self.tmp / "job-task"
        execute_job(payload, job_dir)
        self.assertEqual(
            (job_dir / "prompt.txt").read_text(encoding="utf-8"), "review exactly this"
        )

    def test_dedicated_worktree_is_created_when_configured(self):
        repo = self._make_repo("repo-wt", "https://example.invalid/mirror.git")
        payload = self._payload(repo)
        payload["worktree_root"] = str(self.tmp / "worktrees")
        payload["create_worktree"] = True
        payload["cleanup_worktree"] = False
        result = execute_job(payload, self.tmp / "job-wt")
        self.assertEqual(result["state"], "DONE")
        self.assertTrue(result["worktree"].endswith("T-1_J1"))
        self.assertTrue(Path(result["worktree"]).is_dir())
        self.assertEqual(result["start_sha"], result["end_sha"])

    def test_missing_agent_binary_blocks_the_job(self):
        repo = self._make_repo("repo-noagent", "https://example.invalid/mirror.git")
        payload = self._payload(repo)
        payload["agent"]["command"] = "definitely-not-an-installed-agent-binary"
        result = execute_job(payload, self.tmp / "job-noagent")
        self.assertEqual(result["state"], "BLOCKED")
        self.assertIn("not installed", result["error"])
        self.assertFalse(result["preflight"]["agent_available"])

    def test_read_only_job_that_commits_is_blocked(self):
        repo = self._make_repo("repo-readonly", "https://example.invalid/mirror.git")
        # an agent that commits on a read-only job
        write_executable(
            self.tmp / "committing-agent",
            "#!/usr/bin/env python3\n"
            "import subprocess, sys\n"
            "subprocess.run(['git','-C',sys.argv[1],'commit','--allow-empty','-qm','sneaky'],"
            " capture_output=True)\n"
            "print('committed')\n",
        )
        payload = self._payload(repo)
        payload["agent"]["command"] = str(self.tmp / "committing-agent")
        payload["agent"]["args"] = [str(repo)]
        payload["mode"] = "read"
        payload["writes"] = False
        result = execute_job(payload, self.tmp / "job-readonly")
        self.assertEqual(result["state"], "BLOCKED")
        self.assertIn("read-only job modified the checkout", result["error"])
        self.assertTrue(result["policy"]["read_only_violation"])

    def test_unauthorised_branch_creation_is_blocked(self):
        repo = self._make_repo("repo-branchpolicy", "https://example.invalid/mirror.git")
        write_executable(
            self.tmp / "branching-agent",
            "#!/usr/bin/env python3\n"
            "import subprocess, sys\n"
            "subprocess.run(['git','-C',sys.argv[1],'branch','sneaky-branch'], capture_output=True)\n"
            "print('branched')\n",
        )
        payload = self._payload(repo)
        payload["agent"]["command"] = str(self.tmp / "branching-agent")
        payload["agent"]["args"] = [str(repo)]
        payload["mode"] = "code"
        payload["writes"] = True
        payload["mode_allows_branch_creation"] = False
        payload["mode_allows_main"] = False
        payload["worker"]["protected_branches"] = ["main"]
        result = execute_job(payload, self.tmp / "job-branchpolicy")
        self.assertEqual(result["state"], "BLOCKED")
        self.assertIn("without authorisation", result["error"])
        self.assertIn("sneaky-branch", result["policy"]["created_branches"])

    def test_protected_branch_write_is_blocked(self):
        repo = self._make_repo("repo-protected", "https://example.invalid/mirror.git")
        subprocess.run(["git", "-C", str(repo), "branch", "main"], check=True)
        write_executable(
            self.tmp / "mainwriter-agent",
            "#!/usr/bin/env python3\n"
            "import subprocess, sys\n"
            "subprocess.run(['git','-C',sys.argv[1],'checkout','-q','main'], capture_output=True)\n"
            "subprocess.run(['git','-C',sys.argv[1],'commit','--allow-empty','-qm','on main'],"
            " capture_output=True)\n"
            "print('wrote main')\n",
        )
        payload = self._payload(repo)
        payload["agent"]["command"] = str(self.tmp / "mainwriter-agent")
        payload["agent"]["args"] = [str(repo)]
        payload["mode"] = "code"
        payload["writes"] = True
        payload["mode_allows_branch_creation"] = True
        payload["mode_allows_main"] = False
        payload["worker"]["protected_branches"] = ["main"]
        result = execute_job(payload, self.tmp / "job-protected")
        self.assertEqual(result["state"], "BLOCKED")
        self.assertIn("protected branch", result["error"])
        self.assertIn("main", result["policy"]["protected_changed"])

    def test_clean_policy_run_records_the_evidence(self):
        repo = self._make_repo("repo-policy-ok", "https://example.invalid/mirror.git")
        payload = self._payload(repo)
        payload["worker"]["protected_branches"] = ["main"]
        result = execute_job(payload, self.tmp / "job-policy-ok")
        self.assertEqual(result["state"], "DONE")
        self.assertEqual(result["policy"]["violations"], [])
        self.assertIn("branches_before", result["policy"])
        self.assertIn("branches_after", result["policy"])
        self.assertTrue(result["preflight"]["agent_available"])

    def test_worker_artefacts_never_land_in_the_checkout(self):
        repo = self._make_repo("repo-clean", "https://example.invalid/mirror.git")
        write_executable(
            self.tmp / "out-agent",
            "#!/usr/bin/env python3\n"
            "import sys\n"
            "out = sys.argv[sys.argv.index('--out') + 1]\n"
            "open(out, 'w').write('agent report\\n')\n",
        )
        payload = self._payload(repo)
        payload["agent"].update(
            command=str(self.tmp / "out-agent"),
            args=["--out", "{message_file}"],
            message_file=True,
        )
        job_dir = self.tmp / "job-clean"
        result = execute_job(payload, job_dir)
        self.assertEqual(result["state"], "DONE")
        # the agent's message file is written beside the job, not into the repo
        self.assertTrue((job_dir / "agent-message.txt").is_file())
        self.assertFalse((repo / "agent-message.txt").exists())
        self.assertEqual(result["changed_paths"], [])

    def test_occupied_host_leaves_the_job_queued(self):
        repo = self._make_repo("repo-lock", "https://example.invalid/mirror.git")
        lock_path = self.tmp / "busy.lock"
        import fcntl

        handle = open(lock_path, "a+")
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        payload = self._payload(repo)
        payload["lock_path"] = str(lock_path)
        try:
            result = execute_job(payload, self.tmp / "job-lock")
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            handle.close()
        self.assertEqual(result["state"], "QUEUED")
        self.assertIn("busy", result["error"])


class TestCoordinatorLocks(ConfigDrivenTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.coordinator = Coordinator(self.load())
        self.addCleanup(self.coordinator.close)

    def test_one_writer_per_branch(self):
        plan, _ = self.coordinator.create_plan(
            "On alpha and on beta, write to the branch feature-x."
        )
        coordinator = self.coordinator
        coordinator.db.execute(
            "UPDATE jobs SET branch = 'feature-x', mode = 'code', state = 'RUNNING' "
            "WHERE id = ?",
            (f"{plan.id}:J1",),
        )
        coordinator.db.commit()
        jobs = coordinator.plan(plan.id).jobs
        owner = coordinator._branch_writer("feature-x", plan.id, f"{plan.id}:J9")
        self.assertEqual(owner, f"{plan.id}:J1")
        self.assertEqual(jobs[0].branch, "feature-x")

    def test_finished_plan_stops_being_reported_as_active(self):
        coordinator = self.coordinator
        plan, _ = coordinator.create_plan("On alpha use the fake agent to read.")
        # the job is done: the plan must no longer claim to be RUNNING
        coordinator.db.execute(
            "UPDATE jobs SET state = 'DONE' WHERE id = ?", (f"{plan.id}:J1",)
        )
        coordinator.db.commit()
        coordinator.tick()
        self.assertEqual(coordinator.plan(plan.id).state, "DONE")

    def test_plan_state_follows_the_worst_job_outcome(self):
        coordinator = self.coordinator
        for job_state, expected in [
            ("FAILED", "FAILED"),
            ("BLOCKED", "BLOCKED"),
            ("STOPPED", "STOPPED"),
            ("DONE", "DONE"),
        ]:
            plan, _ = coordinator.create_plan("On alpha use the fake agent to read.")
            coordinator.db.execute(
                "UPDATE jobs SET state = ? WHERE id = ?", (job_state, f"{plan.id}:J1")
            )
            coordinator.db.commit()
            coordinator.tick()
            self.assertEqual(coordinator.plan(plan.id).state, expected)

    def test_plan_with_running_jobs_stays_running(self):
        coordinator = self.coordinator
        plan, _ = coordinator.create_plan("On alpha use the fake agent to read.")
        coordinator.db.execute(
            "UPDATE jobs SET state = 'RUNNING' WHERE id = ?", (f"{plan.id}:J1",)
        )
        coordinator.db.commit()
        coordinator.tick()
        self.assertEqual(coordinator.plan(plan.id).state, "RUNNING")

    def test_plan_and_jobs_are_recorded(self):
        plan, interpretation = self.coordinator.create_plan("On alpha use the fake agent.")
        self.assertEqual(plan.state, "RUNNING")
        self.assertEqual(len(plan.jobs), 1)
        self.assertTrue((self.coordinator.plan_dir(plan.id) / "original-workplan.md").is_file())
        self.assertTrue((self.coordinator.plan_dir(plan.id) / "interpreted-jobs.json").is_file())


class TestRestartWithoutDoubleLaunch(ConfigDrivenTestCase):
    def setUp(self) -> None:
        super().setUp()
        # a machine that is "local" so the coordinator can inspect it without SSH
        text = self.config_path.read_text(encoding="utf-8").replace(
            "local = false", "local = true", 1
        )
        self.config_path.write_text(text, encoding="utf-8")
        self.coordinator = Coordinator(self.load())
        self.addCleanup(self.coordinator.close)

    def test_live_worker_is_readopted_not_relaunched(self):
        plan, _ = self.coordinator.create_plan("On alpha use the fake agent.")
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(child.kill)
        self.coordinator.db.execute(
            "UPDATE jobs SET state = 'RUNNING', remote_pid = ? WHERE id = ?",
            (child.pid, f"{plan.id}:J1"),
        )
        self.coordinator.db.commit()
        resumed = self.coordinator.resume(plan.id)
        self.assertTrue(any("re-adopted" in item for item in resumed))
        self.assertEqual(self.coordinator.plan(plan.id).jobs[0].state, "RUNNING")


if __name__ == "__main__":  # pragma: no cover
    unittest.main(verbosity=2)


class TestPlanIsCheckedAgainstTheRequest(ConfigDrivenTestCase):
    """A job the planner finds different from the request waits for the owner's approval."""

    def planner_payload(self) -> dict:
        payload = super().planner_payload()
        payload["jobs"][0]["conflict"] = "You asked for a GPT review; Codex would review instead."
        return payload

    def test_a_job_that_differs_from_the_request_waits_for_approval(self):
        from tessallite_bot.coordinator import Coordinator
        coordinator = Coordinator(self.load())
        self.addCleanup(coordinator.close)
        plan, interpretation = coordinator.create_plan("On alpha use the fake agent to read.")
        self.assertEqual(interpretation.jobs[0].conflict, "You asked for a GPT review; Codex would review instead.")
        self.assertTrue(interpretation.jobs[0].needs_approval)
        job = coordinator.plan(plan.id).jobs[0]
        self.assertEqual(job.state, "QUEUED")
        self.assertEqual(job.approval, "required")

    def test_the_planner_is_always_told_to_check_its_jobs_against_the_request(self):
        from tessallite_bot.planner import render_plan_prompt
        prompt = render_plan_prompt(self.load(), "GPT review of feature-x")
        self.assertIn("Check your job list against the request", prompt)
        self.assertLess(prompt.index("Check your job list"), prompt.index("BEGIN USER WORKPLAN"))
