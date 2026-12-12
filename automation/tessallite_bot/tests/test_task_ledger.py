"""Generic task lifecycle, scenario cycles, PM reports and API safety."""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from starlette.testclient import TestClient

from tessallite_bot import scenario_runs, task_ledger
from tessallite_bot.config import load_config
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.tests.helpers import switch_on_routines
from tessallite_bot.models import ConfigError
from tessallite_bot.tests.test_web import build_test_config
from tessallite_bot.web.app import create_app


FLOW = """
[scenarios.pm]
enabled = true
projects = ["default"]
start_event = "review"

[scenarios.pm.steps.review]
task = "Examine the exact branch revision and save the report"
tool = "reviewer"
[scenarios.pm.steps.review.outcomes]
reported = "decision"
failed = "$blocked"
[scenarios.pm.steps.review.required_evidence]
reported = ["counts", "report"]

[scenarios.pm.steps.decision]
task = "Assess findings and choose the next task"
tool = "chief"
[scenarios.pm.steps.decision.outcomes]
needs_fix = "fix"
ready = "merge"

[scenarios.pm.steps.fix]
task = "Address findings and verify a pushed commit"
tool = "fixer"
[scenarios.pm.steps.fix.outcomes]
pushed = "review"
failed = "$blocked"
[scenarios.pm.steps.fix.required_evidence]
pushed = ["pushed_sha", "self_review.passed=true", "tests.full_passed=true"]

[scenarios.pm.steps.merge]
task = "Apply the reviewed branch to the configured destination"
tool = "merge_tool"
[scenarios.pm.steps.merge.outcomes]
merged = "$done"
failed = "$blocked"
[scenarios.pm.steps.merge.required_evidence]
merged = ["target", "merged_sha"]
"""


class TaskCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="task-ledger-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        cfg = build_test_config(self.tmp)
        cfg.source.write_text(cfg.source.read_text(encoding="utf-8") + FLOW, encoding="utf-8")
        self.coordinator = Coordinator(load_config(cfg.source))
        self.addCleanup(self.coordinator.close)
        switch_on_routines(self.coordinator)  # the owner's switch; routines start off
        self.client = TestClient(create_app(self.coordinator.config, self.coordinator))


class TestTaskLifecycle(TaskCase):
    def test_manual_task_has_owner_status_history_blocker_and_completion(self):
        r = self.client.post("/api/tasks", json={
            "title": "Prepare deployment evidence", "project": "default",
            "owner": "Atlas", "source_type": "manual",
        })
        self.assertEqual(r.status_code, 200, r.text)
        task = r.json()
        self.assertEqual((task["state"], task["owner"]), ("QUEUED", "Atlas"))
        failed = self.client.patch("/api/tasks/" + task["id"], json={"state": "BLOCKED"})
        self.assertEqual(failed.status_code, 409, failed.text)
        blocked = self.client.patch("/api/tasks/" + task["id"], json={
            "state": "BLOCKED", "blocker": "Awaiting service owner approval",
            "next_action": "Obtain approval", "expected": "QUEUED",
        })
        self.assertEqual(blocked.status_code, 200, blocked.text)
        self.assertEqual(blocked.json()["blocker"], "Awaiting service owner approval")
        active = self.client.patch("/api/tasks/" + task["id"], json={
            "state": "RUNNING", "executor": "Mira", "machine": "localtest",
            "progress": "Validating the selected service",
        })
        self.assertEqual(active.status_code, 200, active.text)
        self.assertIsNone(active.json()["blocker"])
        no_proof = self.client.patch("/api/tasks/" + task["id"], json={
            "state": "COMPLETED", "outcome": "passed", "completion": "Validation passed",
        })
        self.assertEqual(no_proof.status_code, 409)
        done = self.client.patch("/api/tasks/" + task["id"], json={
            "state": "COMPLETED", "outcome": "passed",
            "completion": "Validation passed", "evidence": {"artifact": "checks.json"},
            "next_action": "Notify the requester",
        })
        self.assertEqual(done.status_code, 200, done.text)
        final = done.json()
        self.assertEqual(final["owner"], "Atlas")
        self.assertEqual(final["executor"], "Mira")
        self.assertEqual(final["machine"], "localtest")
        self.assertEqual(final["completion"], "Validation passed")
        self.assertEqual(final["attempt"], 1)
        events = self.client.get("/api/tasks/" + task["id"] + "/history").json()
        self.assertEqual(events[0]["action"], "created")
        self.assertEqual(events[-1]["state"], "COMPLETED")
        self.assertGreaterEqual(len(events), 4)

    def test_completed_task_cannot_be_rewritten_and_followup_links_outcome(self):
        t = self.client.post("/api/tasks", json={"title": "Validate", "owner": "Juno"}).json()
        self.client.patch("/api/tasks/" + t["id"], json={
            "state": "COMPLETED", "completion": "Done", "outcome": "verified",
            "evidence": {"result": "recorded"},
        })
        late = self.client.patch("/api/tasks/" + t["id"], json={"state": "RUNNING"})
        self.assertEqual(late.status_code, 409)
        rewrite = self.client.patch("/api/tasks/" + t["id"], json={
            "state": "COMPLETED", "outcome": "rewritten",
            "completion": "Changed retroactively",
            "evidence": {"claim": "changed"},
        })
        self.assertEqual(rewrite.status_code, 409)
        child = self.client.post("/api/tasks/" + t["id"] + "/follow-up", json={
            "title": "Publish findings", "owner": "Chief of Staff",
        })
        self.assertEqual(child.status_code, 200, child.text)
        self.assertEqual(child.json()["parent_id"], t["id"])
        self.assertEqual(child.json()["trigger_ref"], "verified")
        self.assertEqual(child.json()["trigger_type"], "outcome")

    def test_tool_writes_use_generic_contract_but_cannot_bypass_scenario(self):
        tool_task = self.client.post("/api/tasks", json={
            "title": "Compress a project artifact", "owner": "Chief of Staff",
            "source_type": "tool", "trigger_type": "tool",
            "executor": "zip",
        })
        self.assertEqual(tool_task.status_code, 200, tool_task.text)
        task_id = tool_task.json()["id"]
        finished = self.client.patch("/api/tasks/" + task_id, json={
            "state": "COMPLETED", "outcome": "archive_written",
            "completion": "Archive created", "evidence": {"path": "result.zip"},
        })
        self.assertEqual(finished.status_code, 200, finished.text)
        self.assertEqual(finished.json()["outcome"], "archive_written")

    def test_project_scoping_and_brief(self):
        self.client.post("/api/tasks", json={
            "title": "Resolve external dependency", "project": "default",
            "owner": "Mira",
        })
        listing = self.client.get("/api/tasks?project=default").json()["tasks"]
        self.assertEqual(len([t for t in listing if t["source_type"] == "manual"]), 1)
        report = self.client.get("/api/tasks/brief?project=default")
        self.assertEqual(report.status_code, 200, report.text)
        self.assertIn("counts", report.json())
        self.assertIn("narration", report.json())


class TestScenarioLedger(TaskCase):
    def _claim(self, name):
        claimed = scenario_runs.claim(self.coordinator, name)
        self.assertIsNotNone(claimed, name)
        return claimed

    def _complete(self, claimed, outcome, evidence):
        return scenario_runs.complete(self.coordinator, claimed["run_id"],
                                      claimed["claim_token"], outcome, evidence)

    def test_cycles_create_individual_tasks_not_overwriting_previous_reviews(self):
        run = scenario_runs.enqueue(self.coordinator, "pm", "default", "branch-xxx",
                                    sha="a" * 40)
        review = self._claim("reviewer")
        self.assertEqual(review["run_id"], run["id"])
        self._complete(review, "reported", {
            "report": "report-1.md", "counts": {"CRITICAL": 0, "HIGH": 2, "MEDIUM": 1, "LOW": 0},
        })
        decision = self._claim("chief")
        self._complete(decision, "needs_fix", {"decision": "High findings remain"})
        fixer = self._claim("fixer")
        with self.assertRaises(ConfigError):  # no test or self-review evidence
            self._complete(fixer, "pushed", {"pushed_sha": "b" * 40})
        with self.assertRaises(ConfigError):  # evidence must be real booleans
            self._complete(fixer, "pushed", {
                "pushed_sha": "b" * 40, "tests": {"full_passed": "true"},
                "self_review": {"passed": "yes"},
            })
        self.assertEqual(scenario_runs.list_runs(self.coordinator)[0]["state"], "RUNNING")
        self._complete(fixer, "pushed", {
            "pushed_sha": "b" * 40, "tests": {"full_passed": True},
            "self_review": {"passed": True},
        })
        review2 = self._claim("reviewer")
        self._complete(review2, "reported", {
            "report": "report-2.md", "counts": {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 0, "LOW": 0},
        })
        decision2 = self._claim("chief")
        self._complete(decision2, "needs_fix", {"decision": "One high finding remains"})
        fixer2 = self._claim("fixer")
        self._complete(fixer2, "pushed", {
            "pushed_sha": "c" * 40, "tests": {"full_passed": True},
            "self_review": {"passed": True},
        })
        review3 = self._claim("reviewer")
        self._complete(review3, "reported", {
            "report": "report-3.md", "counts": {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 1, "LOW": 0},
        })
        brief = task_ledger.brief(self.coordinator.db, "default")
        branch = next(x for x in brief["branches"] if x["branch"] == "branch-xxx")
        self.assertEqual(branch["reviews"], 3)
        self.assertEqual(branch["convergence"], "no blocking findings reported")
        current = self._claim("chief")
        self._complete(current, "ready", {"decision": "Ready for integration"})
        merger = self._claim("merge_tool")
        with self.assertRaises(ConfigError):  # the merge target is required evidence
            self._complete(merger, "merged", {"merged_sha": "d" * 40})
        self._complete(merger, "merged", {
            "target": "integration-work", "merged_sha": "d" * 40,
        })
        result = task_ledger.brief(self.coordinator.db, "default")
        branch = next(x for x in result["branches"] if x["branch"] == "branch-xxx")
        self.assertEqual(branch["reviews"], 3)
        self.assertEqual(branch["merged_into"], "integration-work")
        self.assertIn("Branch branch-xxx merged into integration-work",
                      task_ledger.narration(result))
        self.assertEqual(scenario_runs.list_runs(self.coordinator)[0]["state"], "DONE")
        tasks = [t for t in task_ledger.list_tasks(self.coordinator.db)
                 if t["run_id"] == run["id"]]
        self.assertEqual(len(tasks), 9)
        self.assertEqual(len({t["source_key"] for t in tasks}), 9)
        self.assertEqual(len([t for t in tasks if t["state"] == "COMPLETED"]), 9)

    def test_release_retains_blocker_and_retry_in_same_task(self):
        run = scenario_runs.enqueue(self.coordinator, "pm", "default", "branch-yyy")
        claimed = self._claim("reviewer")
        scenario_runs.release(self.coordinator, run["id"], claimed["claim_token"],
                              "Tool unavailable; retry later")
        current = task_ledger.by_source(self.coordinator.db, f"scenario:{run['id']}:0")
        self.assertEqual(current["state"], "BLOCKED")
        self.assertIn("unavailable", current["blocker"])
        retried = self._claim("reviewer")
        self.assertEqual(retried["run_id"], run["id"])   # the same run is retried
        refreshed = task_ledger.get(self.coordinator.db, current["id"])
        self.assertEqual(refreshed["state"], "RUNNING")
        self.assertIsNone(refreshed["blocker"])
        self.assertEqual(refreshed["attempt"], 2)

    def test_coordinator_jobs_sync_into_the_same_task_contract(self):
        db = self.coordinator.db
        # A historical coordinator job can be adopted without re-running it.
        db.execute(
            "INSERT INTO jobs (id,plan_id,machine,agent,branch,mode,depends_on_json,"
            "state,result_path,remote_pid,repository,branch_rule,approval,requires_json,"
            "operator,purpose) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("P-older:J1", "P-older", "localtest", "fakeagent", "branch-history",
             "read", "[]", "RUNNING", None, None, "default", "fixed",
             None, "[]", None, "inspect"),
        )
        db.commit()
        adopted = task_ledger.record_job(self.coordinator, "P-older:J1")
        self.assertEqual(adopted["state"], "RUNNING")
        self.assertEqual(adopted["owner"], "Chief of Staff")
        self.assertEqual(adopted["machine"], "localtest")
        # A completed job without a result file must not be described as verified.
        db.execute("UPDATE jobs SET state='DONE' WHERE id='P-older:J1'")
        db.commit()
        finished = task_ledger.record_job(self.coordinator, "P-older:J1")
        self.assertEqual(finished["outcome"], "unverified")
        self.assertIn("missing", finished["completion"])
        self.assertEqual(finished["evidence"]["observed_status"], "DONE")
        self.assertEqual(task_ledger.reconcile_jobs(self.coordinator), 0)
        # A job whose state changed with no event of its own is still caught up by the next
        # reconcile, which reads only the jobs out of step with their tasks.
        db.execute("UPDATE jobs SET state='FAILED' WHERE id='P-older:J1'")
        db.commit()
        self.assertEqual(task_ledger.reconcile_jobs(self.coordinator), 1)
        self.assertEqual(task_ledger.by_source(db, "job:P-older:J1")["state"], "FAILED")
        self.assertEqual(task_ledger.reconcile_jobs(self.coordinator), 0)

    def test_underlying_execution_job_not_counted_twice(self):
        run = scenario_runs.enqueue(self.coordinator, "pm", "default", "task-work")
        parent = task_ledger.by_source(self.coordinator.db, f"scenario:{run['id']}:0")
        db = self.coordinator.db
        db.execute(
            "INSERT INTO jobs (id,plan_id,machine,agent,branch,mode,depends_on_json,"
            "state,result_path,remote_pid,repository,branch_rule,approval,requires_json,"
            "operator,purpose) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("P-child:J1", "P-child", "localtest", "fakeagent", "task-work",
             "read", "[]", "QUEUED", None, None, "default", "fixed",
             None, "[]", None, "review"),
        )
        task_ledger.record_job(self.coordinator, "P-child:J1")
        task_ledger.link_plan(db, "P-child", parent["id"])
        counted = task_ledger.brief(db, "default")["counts"]
        self.assertEqual(counted["queued"], 1)
        child = task_ledger.by_source(db, "job:P-child:J1")
        self.assertEqual(child["parent_id"], parent["id"])

    def test_api_cannot_override_engine_owned_task(self):
        run = scenario_runs.enqueue(self.coordinator, "pm", "default", "branch-guard")
        current = task_ledger.by_source(self.coordinator.db, f"scenario:{run['id']}:0")
        response = self.client.patch("/api/tasks/" + current["id"], json={
            "state": "COMPLETED", "completion": "Approval", "outcome": "ready",
            "evidence": {"approval": True},
        })
        self.assertEqual(response.status_code, 403)
        self.assertEqual(task_ledger.get(self.coordinator.db, current["id"])["state"], "QUEUED")


if __name__ == "__main__":
    unittest.main()
