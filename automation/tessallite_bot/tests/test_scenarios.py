"""Project opt-in scenarios, generic linked outcomes, fair queue and API round trips."""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from starlette.testclient import TestClient

from tessallite_bot import scenario_runs
from tessallite_bot.config import load_config
from tessallite_bot.models import ConfigError
from tessallite_bot.scenario_defs import parse_scenarios
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.tests.helpers import switch_on_routines
from tessallite_bot.tests.test_web import build_test_config
from tessallite_bot.web.app import create_app


SCENARIO_TOML = """
[scenarios.review_flow]
enabled = true
projects = ["default"]
start_event = "branch_queued"
description = "A project-specific review loop"

[scenarios.review_flow.steps.branch_queued]
task = "Review the submitted branch SHA and save the report."
tool = "gpt_review"

[scenarios.review_flow.steps.branch_queued.outcomes]
reported = "chief_decides"
failed = "$blocked"

[scenarios.review_flow.steps.chief_decides]
task = "Assess report severity and choose the next action."
tool = "chief_of_staff"

[scenarios.review_flow.steps.chief_decides.outcomes]
fix = "branch_queued"
pass = "$done"
hold = "$pause"
"""


class ScenarioCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="scenario-contract-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        config = build_test_config(self.tmp)
        config.source.write_text(config.source.read_text() + SCENARIO_TOML, encoding="utf-8")
        self.coordinator = Coordinator(load_config(config.source))
        self.addCleanup(self.coordinator.close)
        switch_on_routines(self.coordinator)  # the owner's switch; routines start off
        self.client = TestClient(create_app(self.coordinator.config, self.coordinator))


class TestDefinitions(ScenarioCase):
    def test_project_scoped_and_linked(self):
        definition = self.coordinator.config.scenarios["review_flow"]
        self.assertEqual(definition.projects, ("default",))
        self.assertEqual(definition.start_event, "branch_queued")
        self.assertEqual(definition.steps["chief_decides"].outcomes["fix"], "branch_queued")

    def test_rejects_missing_event_and_empty_project_selection(self):
        with self.assertRaises(ConfigError):
            parse_scenarios({"bad": {
                "enabled": True, "projects": ["default"], "start_event": "a",
                "steps": {"a": {"task": "T", "tool": "manual", "outcomes": {"ok": "missing"}}}
            }})
        with self.assertRaises(ConfigError):
            parse_scenarios({"bad": {
                "enabled": True, "projects": [], "start_event": "a",
                "steps": {"a": {"task": "T", "tool": "manual", "outcomes": {"ok": "$done"}}}
            }})


class TestQueue(ScenarioCase):
    def test_enroll_claim_transition_and_attested_history(self):
        run = scenario_runs.enqueue(self.coordinator, "review_flow", "default", "feature-a", sha="a"*40)
        self.assertEqual(run["state"], "QUEUED")
        self.assertEqual(run["context"]["submitted_sha"], "a"*40)
        self.assertEqual(self.coordinator.plans(), [], "enrolling a branch never launches an agent")
        claimed = scenario_runs.claim(self.coordinator, "gpt_review")
        self.assertEqual((claimed["branch"], claimed["tool"]), ("feature-a", "gpt_review"))
        with self.assertRaises(ConfigError):
            scenario_runs.complete(self.coordinator, run["id"], "wrong-token", "reported", {"sha": "a"*40})
        next_run = scenario_runs.complete(self.coordinator, run["id"], claimed["claim_token"],
                                          "reported", {"sha": "a"*40, "report": "saved"})
        self.assertEqual((next_run["state"], next_run["event"]), ("QUEUED", "chief_decides"))
        chief = scenario_runs.claim(self.coordinator, "chief_of_staff")
        self.assertEqual(chief["event"], "chief_decides")
        done = scenario_runs.complete(self.coordinator, run["id"], chief["claim_token"], "pass",
                                     {"assessment": "no blocking findings"})
        self.assertEqual(done["state"], "DONE")
        self.assertEqual(len(scenario_runs.history(self.coordinator, run["id"])), 2)

    def test_round_robin_across_branches_and_duplicate_guard(self):
        first = scenario_runs.enqueue(self.coordinator, "review_flow", "default", "branch-a")
        second = scenario_runs.enqueue(self.coordinator, "review_flow", "default", "branch-b")
        with self.assertRaises(ConfigError):
            scenario_runs.enqueue(self.coordinator, "review_flow", "default", "branch-a")
        claim_a = scenario_runs.claim(self.coordinator, "gpt_review")
        self.assertEqual(claim_a["run_id"], first["id"])
        scenario_runs.complete(self.coordinator, first["id"], claim_a["claim_token"], "failed",
                               {"error": "review process failed"})
        claim_b = scenario_runs.claim(self.coordinator, "gpt_review")
        self.assertEqual(claim_b["run_id"], second["id"])

    def test_rejects_branch_ref_mutation(self):
        with self.assertRaises(ConfigError):
            scenario_runs.enqueue(self.coordinator, "review_flow", "default", "branch name")


class TestScenarioApi(ScenarioCase):
    def test_editor_enroll_and_audit_access(self):
        page = self.client.get("/automation")
        self.assertEqual(page.status_code, 200)
        info = self.client.get("/api/scenarios").json()
        self.assertEqual(info["definitions"][0]["id"], "review_flow")
        response = self.client.post("/api/scenarios/enroll", json={
            "scenario": "review_flow", "project": "default", "branch": "feature-api"
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(self.client.get("/api/scenarios").json()["runs"]), 1)
        # every run is listed, not the newest 100: the page shows a set number of finished ones
        # and opens the rest from +N more (owner, 12 Dec 2026)
        for n in range(120):
            run = scenario_runs.enqueue(self.coordinator, "review_flow", "default", f"feature-{n}")
            self.coordinator.db.execute("UPDATE scenario_runs SET state = 'DONE' WHERE id = ?", (run["id"],))
        listed = self.client.get("/api/scenarios").json()
        self.assertEqual(len(listed["runs"]), 121)
        self.assertNotIn("context", listed["runs"][0], "the page shows a run's branch, step and state only")
        self.assertEqual(listed["visible_cards"], self.coordinator.config.web.visible_cards)

    def test_save_scenario_as_one_validated_config_table(self):
        payload = {"enabled": True, "projects": ["default"], "start_event": "start",
                   "steps": [{"event": "start", "task": "Inspect one file",
                              "tool": "manual", "outcomes": {"ok": "$done"}}]}
        response = self.client.put("/api/scenarios/simple", json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.coordinator.config.scenarios["simple"].steps["start"].tool, "manual")

    def test_saving_from_the_page_keeps_what_the_page_does_not_change(self):
        payload = {"enabled": True, "projects": ["default"], "start_event": "start", "max_fixers": 2,
                   "steps": [{"event": "start", "task": "Inspect one file",
                              "tool": "manual", "outcomes": {"ok": "$done"}}]}
        self.assertEqual(self.client.put("/api/scenarios/simple", json=payload).status_code, 200)
        listed = next(d for d in self.client.get("/api/scenarios").json()["definitions"] if d["id"] == "simple")
        self.assertEqual(listed["max_fixers"], 2)
        # the page sends back what it was given: a save round trip changes nothing
        again = self.client.put("/api/scenarios/simple", json={k: v for k, v in listed.items() if k not in ("id", "name")})
        self.assertEqual(again.status_code, 200, again.text)
        self.assertEqual(self.coordinator.config.scenarios["simple"].max_fixers, 2)

    def test_the_page_gets_the_tools_and_their_outcomes(self):
        listed = self.client.get("/api/scenarios").json()
        catalogue = listed["catalogue"]
        self.assertEqual([t["id"] for t in catalogue["tools"]], [t["id"] for t in listed["tools"]])
        self.assertEqual(catalogue["terminals"]["$blocked"], "Stopped")

    def test_bad_outcome_wont_be_saved(self):
        response = self.client.put("/api/scenarios/invalid", json={
            "enabled": True, "projects": ["default"], "start_event": "start",
            "steps": [{"event": "start", "task": "do", "tool": "manual",
                       "outcomes": {"ok": "nonexistent"}}]})
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("invalid", self.coordinator.config.scenarios)


if __name__ == "__main__":
    unittest.main()
