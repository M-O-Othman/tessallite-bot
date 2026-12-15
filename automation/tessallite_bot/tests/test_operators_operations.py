"""Operators, job purpose, the event record, the operations summary and project scope."""

from __future__ import annotations

import shutil
import tempfile
import time
import unittest
from pathlib import Path

from starlette.testclient import TestClient

from tessallite_bot import conversation, events, service_state, watch
from tessallite_bot.config import ConfigError, load_config
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.planner import validate_jobs
from tessallite_bot.tests.test_orchestrator import ConfigDrivenTestCase
from tessallite_bot.tests.test_web import build_test_config
from tessallite_bot.web.app import create_app

OPERATORS = """
[operators.atlas]
display_name = "Atlas"
avatar = "compass"
machine = "alpha"
allowed_harnesses = ["fakeagent"]
preferred_harness = "fakeagent"
instructions = "Prefer small, safe changes."
"""


def job(**extra) -> dict:
    return {"id": "J1", "machine": "", "agent": "", "mode": "read", "branch": None,
            "depends_on": [], "instructions": "Read and report.", **extra}


class OperatorConfigCase(ConfigDrivenTestCase):
    def with_operators(self, text: str = OPERATORS):
        self.config_path.write_text(self.config_path.read_text(encoding="utf-8") + text, encoding="utf-8")
        return self.load()


class TestOperatorConfiguration(OperatorConfigCase):
    def test_an_operator_stands_for_a_machine_and_its_harnesses(self):
        cfg = self.with_operators()
        atlas = cfg.find_operator("Atlas")
        self.assertEqual((atlas.name, atlas.machine, atlas.avatar), ("atlas", "alpha", "compass"))
        self.assertEqual(cfg.operator_harnesses(atlas), ("fakeagent",))
        self.assertEqual(atlas.instructions, "Prefer small, safe changes.")

    def test_a_harness_the_machine_lacks_is_refused(self):
        bad = OPERATORS.replace('allowed_harnesses = ["fakeagent"]', 'allowed_harnesses = ["codex"]')
        with self.assertRaises(ConfigError) as ctx:
            self.with_operators(bad)
        self.assertIn("does not have", str(ctx.exception))

    def test_an_unknown_machine_or_avatar_is_refused(self):
        for bad in (OPERATORS.replace('machine = "alpha"', 'machine = "nowhere"'),
                    OPERATORS.replace('avatar = "compass"', 'avatar = "robot"')):
            self.config_path.write_text(self.config_path.read_text(encoding="utf-8").split("[operators")[0] + bad,
                                        encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(self.config_path)


class TestOperatorResolution(OperatorConfigCase):
    def test_a_job_for_an_operator_gets_its_machine_and_preferred_harness(self):
        cfg = self.with_operators()
        jobs, problems = validate_jobs(cfg, {"jobs": [job(operator="Atlas", purpose="fix")]}, "Ask Atlas to read.")
        self.assertEqual(problems, [])
        self.assertEqual((jobs[0].machine, jobs[0].agent, jobs[0].operator, jobs[0].purpose),
                         ("alpha", "fakeagent", "atlas", "fix"))

    def test_a_mismatched_machine_or_harness_is_blocked_with_the_reason(self):
        cfg = self.with_operators()
        _, problems = validate_jobs(cfg, {"jobs": [job(operator="atlas", machine="beta", agent="fakeagent")]},
                                    "Ask Atlas on beta to read.")
        self.assertTrue(any("works on machine 'alpha'" in p for p in problems))
        _, problems = validate_jobs(cfg, {"jobs": [job(operator="atlas", agent="fakeplanner")]}, "Ask Atlas.")
        self.assertTrue(any("may use fakeagent" in p for p in problems))

    def test_an_unknown_purpose_becomes_other_and_plain_jobs_still_work(self):
        cfg = self.with_operators()
        jobs, problems = validate_jobs(
            cfg, {"jobs": [job(machine="alpha", agent="fakeagent", purpose="celebrate")]}, "On alpha read."
        )
        self.assertEqual(problems, [])
        self.assertEqual((jobs[0].purpose, jobs[0].operator), ("other", None))


class OperationsCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="tessallite-bot-ops-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        config = build_test_config(self.tmp)
        text = config.source.read_text(encoding="utf-8") + """
[repositories.demo]
display_name = "Demo"
default = true
allowed_remotes = ["https://example.invalid/test.git"]

[repositories.other]
display_name = "Other"

[operators.atlas]
display_name = "Atlas"
machine = "localtest"
"""
        text = text.replace("[machines.localtest]", f'[machines.localtest]\ncheckouts = {{ other = "{self.tmp / "checkout"}" }}')
        text = text.replace("[web]", "[web]\nbackground_tick = false")
        config.source.write_text(text, encoding="utf-8")
        self.coordinator = Coordinator(load_config(config.source))
        self.addCleanup(self.coordinator.close)
        self.client = TestClient(create_app(self.coordinator.config, self.coordinator))

    def seed(self, purpose: str, state: str, operator: str | None = "atlas", repository: str = "demo",
             changed: bool = False, review: bool = False) -> str:
        plan, _ = self.coordinator.create_plan("list issues", default_repository=repository)
        view = plan.jobs[0]
        self.coordinator.db.execute(
            "UPDATE jobs SET purpose = ?, operator = ?, repository = ?, branch = 'feature-x' WHERE id = ?",
            (purpose, operator, repository, view.id),
        )
        view = self.coordinator.plan(plan.id).jobs[0]
        self.coordinator._event("job_started", view, plan.id, harness=view.agent)
        result = {"state": state, "start_sha": "a" * 40, "end_sha": ("b" if changed else "a") * 40, "error": None}
        if review:
            artefact = self.coordinator.plan_dir(plan.id) / "reviews" / view.short_id / "findings.md"
            artefact.parent.mkdir(parents=True, exist_ok=True)
            artefact.write_text("No findings.", encoding="utf-8")
            result["output_artifact"] = str(artefact)
        self.coordinator.db.execute("UPDATE jobs SET state = ? WHERE id = ?", (state, view.id))
        if state != "RUNNING":
            self.coordinator._record_outcome(plan, view, state, result)
        self.coordinator.db.commit()
        return view.id

    def ops(self, project: str | None = "demo") -> dict:
        resp = self.client.get("/api/operations" + (f"?project={project}" if project else ""))
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()


class TestCounters(OperationsCase):
    def test_counters_count_only_recorded_evidence(self):
        self.seed("fix", "DONE", changed=True)        # a completed fix job with a new commit
        self.seed("fix", "DONE", changed=False)       # finished, but changed nothing: not a fix
        self.seed("review", "DONE", review=True)      # a saved, nonempty review
        self.seed("review", "DONE")                   # finished without an artefact: not counted
        self.seed("test", "FAILED")
        self.seed("implement", "RUNNING")
        atlas = next(o for o in self.ops()["operators"] if o["id"] == "atlas")
        counters = atlas["counters"]
        self.assertEqual(counters["fixes"], 1)
        self.assertEqual(counters["reviews"], 1)
        self.assertEqual((counters["tests_passed"], counters["tests_failed"]), (0, 1))
        self.assertEqual(counters["errors"], 1)
        self.assertEqual(atlas["status"], "Working")

    def test_current_work_separates_project_approvals_and_recorded_results(self):
        self.seed("implement", "RUNNING", repository="other")
        self.seed("test", "DONE")
        job = self.seed("merge", "QUEUED")
        self.coordinator.db.execute("UPDATE jobs SET approval='required' WHERE id=?", (job,))
        self.coordinator.db.commit()
        url = "/api/operations/current"
        data = self.client.get(url, params={"project": "demo"}).json()
        self.assertEqual([(j["id"], j["waiting_approval"]) for j in data["jobs"]], [(job, True)])
        self.assertEqual([r["state"] for r in data["results"]], ["COMPLETED"])
        self.assertEqual(len(self.client.get(url).json()["jobs"]), 2)
        self.assertEqual(self.client.get(url, params={"project": "missing"}).status_code, 404)

    def test_attention_lists_failures_and_approvals(self):
        failed = self.seed("test", "FAILED")
        waiting = self.seed("merge", "QUEUED")
        self.coordinator.db.execute("UPDATE jobs SET approval = 'required' WHERE id = ?", (waiting,))
        self.coordinator.db.commit()
        data = self.ops()
        kinds = {a["kind"]: a for a in data["attention"]}
        self.assertEqual(kinds["failed"]["job"]["id"], failed)
        self.assertEqual(kinds["approval"]["job"]["id"], waiting)
        self.assertEqual(data["counts"]["waiting"], 1)
        # the failure starts the watch at the next scheduler pass, not at the hour
        self.assertEqual(conversation.state_get(self.coordinator.db, watch.DUE), "1")
        # once the same kind of job on the branch has finished, the failure needs nobody
        self.seed("test", "DONE")
        self.assertNotIn("failed", {a["kind"] for a in self.ops()["attention"]})

    def test_the_owner_closes_a_failure_until_the_same_kind_fails_again(self):
        failed = self.seed("implement", "FAILED")
        self.assertIn(failed, [a["job"]["id"] for a in self.ops()["attention"] if a["kind"] == "failed"])
        running = self.seed("review", "RUNNING")
        self.assertEqual(self.client.post(f"/api/operations/close/{running}").status_code, 409)
        self.assertEqual(self.client.post("/api/operations/close/P-nope:J1").status_code, 404)
        resp = self.client.post(f"/api/operations/close/{failed}")
        self.assertEqual(resp.status_code, 200, resp.text)
        data = self.ops()
        self.assertNotIn("failed", {a["kind"] for a in data["attention"]})
        self.assertEqual(data["counts"]["blocked"], 0)
        state = self.coordinator.db.execute("SELECT state FROM jobs WHERE id = ?", (failed,)).fetchone()[0]
        self.assertEqual(state, "FAILED", "closing leaves the job and its history as they were")
        time.sleep(0.01)   # event times are ISO strings; the next failure must come later
        again = self.seed("implement", "FAILED")
        self.assertEqual([a["job"]["id"] for a in self.ops()["attention"] if a["kind"] == "failed"], [again])

    def test_a_drain_or_pause_is_flagged_and_only_a_pause_needs_the_owner(self):
        self.assertIsNone(self.ops()["service"])
        config = self.coordinator.config
        service_state.request(config, "restart", by="command line")
        data = self.ops()
        self.assertEqual((data["service"]["mode"], data["service"]["label"]), ("restart", "Draining"))
        self.assertIn("restarts with the new code", data["service"]["text"])
        self.assertNotIn("paused", {a["kind"] for a in data["attention"]}, "a restart drain ends by itself")
        service_state.request(config, "pause", by="web")
        data = self.ops()
        self.assertEqual(data["service"]["label"], "Paused")
        self.assertIn("paused", {a["kind"] for a in data["attention"]})
        service_state.request(config, "restart", by="deploy")   # a deployment while paused stays paused
        self.assertIn("stays paused", self.ops()["service"]["text"])
        service_state.resume(config)
        self.assertIsNone(self.ops()["service"])

    def test_the_loop_switched_off_is_flagged_until_a_routine_is_on(self):
        from types import SimpleNamespace
        from unittest import mock
        from tessallite_bot import routines
        names = ["demo_loop"]
        routine = SimpleNamespace(name="demo_loop", enabled=True, projects=["demo"])
        patch = mock.patch.dict(self.coordinator.config.scenarios, {"demo_loop": routine})
        patch.start()
        self.addCleanup(patch.stop)
        flag = self.ops()["loop_off"]
        self.assertEqual((flag["mode"], flag["label"]), ("off", "Loop off"))
        routines.switch(self.coordinator, names[0], True)
        self.assertIsNone(self.ops()["loop_off"])
        routines.switch(self.coordinator, names[0], False)
        self.assertEqual(self.ops()["loop_off"]["by"], "owner")

    def test_a_job_without_an_operator_on_a_sole_bots_machine_is_that_bots_work(self):
        # the work runs in that Bot's container: it is shown, and drawn, as that Bot working
        self.seed("inspect", "RUNNING", operator=None)
        data = self.ops()
        atlas = next(o for o in data["operators"] if o["id"] == "atlas")
        self.assertEqual(atlas["status"], "Working")
        self.assertNotIn("localtest · fakeagent", [o["name"] for o in data["operators"]])

    def test_a_job_without_an_operator_is_shown_by_machine_and_harness(self):
        # two Bots share the machine, so no single Bot can be named
        source = self.coordinator.config.source
        source.write_text(source.read_text(encoding="utf-8")
                          + '\n[operators.beacon]\ndisplay_name = "Beacon"\nmachine = "localtest"\n', encoding="utf-8")
        self.coordinator.close()
        self.coordinator = Coordinator(load_config(source))
        self.addCleanup(self.coordinator.close)
        self.client = TestClient(create_app(self.coordinator.config, self.coordinator))
        self.seed("inspect", "RUNNING", operator=None)
        data = self.ops()
        self.assertIn("localtest · fakeagent", [o["name"] for o in data["operators"]])
        self.assertEqual({o["id"]: o["status"] for o in data["operators"] if o["configured"]},
                         {"atlas": "Idle", "beacon": "Idle"})

    def test_an_unreachable_machine_makes_a_running_operator_unknown(self):
        self.seed("fix", "RUNNING")
        events.record(self.coordinator.db, "machine_unreachable", machine="localtest")
        self.coordinator.db.commit()
        data = self.ops()
        atlas = next(o for o in data["operators"] if o["id"] == "atlas")
        self.assertEqual(atlas["status"], "Unknown")
        self.assertIn("unreachable", {a["kind"] for a in data["attention"]})


class TestProjectScope(OperationsCase):
    def test_the_summary_is_scoped_to_the_selected_project(self):
        self.seed("fix", "RUNNING", repository="demo")
        self.seed("fix", "RUNNING", repository="other")
        self.assertEqual(self.ops("demo")["counts"]["running"], 1)
        self.assertEqual(self.ops("other")["counts"]["running"], 1)
        self.assertEqual(self.ops(None)["counts"]["running"], 2)
        self.assertEqual(self.client.get("/api/operations?project=nope").status_code, 404)
        projects = {p["id"]: p for p in self.ops()["projects"]}
        self.assertEqual(projects["demo"]["label"], "Demo")
        # the page's project picker reads the same list without the summary
        self.assertEqual(self.client.get("/api/projects").json(), self.ops()["projects"])

    def test_preview_and_dispatch_use_the_project_sent_by_the_browser(self):
        preview = self.client.post("/api/plans/preview", json={"plan_text": "list issues", "project": "other"}).json()
        self.assertEqual(preview["jobs"][0]["repository"], "other")
        reply = self.client.post("/api/chat/dispatch", json={
            "plan_text": "list issues", "preview_id": preview["preview_id"], "project": "other"}).json()
        plan_id = reply["cards"][0]["plan"]["id"]
        self.assertEqual(self.coordinator.plan(plan_id).jobs[0].repository, "other")
        listed = [p["id"] for p in self.client.get("/api/plans?project=other").json()]
        self.assertIn(plan_id, listed)
        self.assertNotIn(plan_id, [p["id"] for p in self.client.get("/api/plans?project=demo").json()])

    def test_chat_questions_answer_for_the_selected_project(self):
        self.seed("fix", "RUNNING", repository="demo")
        other = self.seed("fix", "RUNNING", repository="other")
        from tessallite_bot.web import chat
        reply = chat.answer(self.coordinator, "show the plan", "other")
        self.assertEqual(reply["cards"][0]["plan"]["id"], other.split(":")[0])
        self.assertEqual(reply["project"], "other")


class TestEvents(OperationsCase):
    def test_events_are_recorded_and_returned_newest_first(self):
        self.seed("fix", "DONE", changed=True)
        kinds = [e["kind"] for e in self.ops()["events"]]
        self.assertEqual(kinds[:3], ["git_sha_observed", "job_finished", "job_started"])
        with self.assertRaises(ValueError):
            events.record(self.coordinator.db, "made_up")


class TestRunningModel(unittest.TestCase):
    def test_a_bot_card_names_the_model_its_harness_really_runs(self):
        from types import SimpleNamespace
        from tessallite_bot import harness_defaults
        from tessallite_bot.models import AgentConfig
        from tessallite_bot.operations import running_model
        tmp = Path(tempfile.mkdtemp(prefix="harness-defaults-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "config.toml").write_text('model = "gpt-6.1-sol"\nmodel_reasoning_effort = "xhigh"\n')
        named = AgentConfig("pi", "pi", ("-p", "--model", "deepseek/v4"), "stdin", None, {}, {}, None, False,
                            model_args=("--model", "{model}"))
        from_file = AgentConfig("codex", "codex", ("exec",), "stdin", None, {}, {}, None, False,
                                model_args=("-m", "{model}"), defaults_file=str(tmp / "config.toml"),
                                default_model_key="model", default_effort_key="model_reasoning_effort")
        coordinator = SimpleNamespace(config=SimpleNamespace(
            agents={"pi": named, "codex": from_file}, machines={},
            dispatch=SimpleNamespace(harness_defaults_refresh_seconds=600.0)))
        local = harness_defaults.LOCAL
        self.assertEqual(running_model(coordinator, local, "pi"), ("deepseek/v4", ""))
        running_model(coordinator, local, "codex")          # the first call starts the read
        for _ in range(50):
            if running_model(coordinator, local, "codex")[0]:
                break
            time.sleep(0.05)
        self.assertEqual(running_model(coordinator, local, "codex"), ("gpt-6.1-sol", "xhigh"))
        self.assertEqual(running_model(coordinator, local, "codex", "gpt-x", "low"), ("gpt-x", "low"))   # the Bot's own


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
