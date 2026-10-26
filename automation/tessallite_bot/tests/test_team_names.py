"""Records keep ids; everything the owner and the Chief of Staff read names the team member."""
from __future__ import annotations

from tessallite_bot import scenario_runs, team_names
from tessallite_bot.tests.test_loop import LoopCase
from tessallite_bot.web import chief_chat

SHA = "a" * 40


class TestTeamNames(LoopCase):
    def test_tools_and_bot_ids_are_named_by_who_does_the_work(self):
        config = self.coordinator.config
        self.assertEqual(team_names.performer(config, "chief"), config.chief.display_name)
        self.assertEqual(team_names.performer(config, "fixer", "default"), "a fixer Bot: Ada, Bo")
        self.assertEqual(team_names.bot_name(config, "ada"), "Ada")
        self.assertEqual(team_names.bot_name(config, "someone-else"), "someone-else")

    def test_a_new_run_supersedes_the_blocked_one_and_cancels_its_tasks(self):
        old = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha=SHA)
        task = scenario_runs.claim(self.coordinator, "review")
        scenario_runs.complete(self.coordinator, task["run_id"], task["claim_token"], "failed", {"error": "x"})
        self.assertEqual(scenario_runs.get(self.coordinator, old["id"])["state"], "BLOCKED")
        new = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha=SHA)
        self.assertEqual(scenario_runs.get(self.coordinator, old["id"])["state"], "SUPERSEDED")
        open_tasks = self.coordinator.db.execute(
            "SELECT COUNT(*) FROM work_tasks WHERE run_id = ? AND state NOT IN ('COMPLETED','CANCELLED')",
            (old["id"],)).fetchone()[0]
        self.assertEqual(open_tasks, 0)
        snapshot = chief_chat._snapshot(self.coordinator, "default")
        self.assertEqual([r["state"] for r in snapshot["automation"]], ["QUEUED"])   # only the current run
        self.assertEqual(snapshot["automation"][0]["done_by"], "Review")
        self.assertEqual([m["name"] for m in snapshot["team"]], ["Ada", "Bo"])
        self.assertNotEqual(new["id"], old["id"])


class TestRename(LoopCase):
    def test_a_renamed_bot_is_still_found_by_its_old_name_and_names_cannot_clash(self):
        from starlette.testclient import TestClient
        from tessallite_bot.web.app import create_app
        client = TestClient(create_app(self.coordinator.config, self.coordinator))
        values = client.get("/api/settings").json()["values"]["operators"]["ada"]
        res = client.put("/api/settings/operators/ada", json={"values": {**values, "display_name": "Adalyn"}})
        self.assertEqual(res.status_code, 200, res.text)
        config = self.coordinator.config
        self.assertEqual(config.operators["ada"].previous_names, ("Ada",))
        self.assertEqual(config.find_operator("Ada").name, "ada")        # a saved plan saying "Ada"
        self.assertEqual(team_names.bot_name(config, "ada"), "Adalyn")   # what everyone reads now
        values = client.get("/api/settings").json()["values"]["operators"]["bo"]
        res = client.put("/api/settings/operators/bo", json={"values": {**values, "display_name": "Ada"}})
        self.assertEqual(res.status_code, 400)
        self.assertIn("also used by Bot", res.text)


class TestConversationNames(LoopCase):
    def test_a_conversation_line_stores_the_bot_id_and_shows_its_current_name(self):
        from starlette.testclient import TestClient
        from tessallite_bot import events, narrator
        from tessallite_bot.web.app import create_app
        client = TestClient(create_app(self.coordinator.config, self.coordinator))
        narrator.narrate(self.coordinator)   # the first pass only sets the reading position
        with self.coordinator._lock:
            events.record(self.coordinator.db, "loop_activity", plan_id="P-1", repository="default",
                          branch="demo", operator="ada", scenario="loop", run_id=1, event="fix",
                          tool="fixer", text="fix started as plan P-1")
            self.coordinator.db.commit()
        narrator.narrate(self.coordinator)
        stored = self.coordinator.db.execute(
            "SELECT text FROM conversation_entries WHERE kind = 'event' ORDER BY id DESC LIMIT 1").fetchone()[0]
        self.assertIn("[[bot:ada]]", stored)
        shown = lambda: client.get("/api/conversation", params={"project": "default"}).json()["entries"][-1]["text"]  # noqa: E731
        self.assertIn("Ada", shown())
        values = client.get("/api/settings").json()["values"]["operators"]["ada"]
        client.put("/api/settings/operators/ada", json={"values": {**values, "display_name": "Adalyn"}})
        self.assertIn("Adalyn", shown())
        self.assertNotIn("[[", shown())


class TestBotLeaves(LoopCase):
    def _queued_fix(self, bot):
        from tessallite_bot import loop_adapters
        cfg = loop_adapters.settings()
        job = {"id": "J1", "operator": bot, "mode": cfg["fix_mode"], "branch": "demo", "branch_rule": "fixed",
               "repository": "default", "instructions": "Fix the findings.", "purpose": "fix"}
        return loop_adapters._start_plan(self.coordinator, "default", "Fix the findings on branch demo.", job)

    def test_a_deleted_bots_waiting_work_moves_to_a_similar_bot_and_its_name_stays_readable(self):
        from starlette.testclient import TestClient
        from tessallite_bot.web.app import create_app
        client = TestClient(create_app(self.coordinator.config, self.coordinator))
        plan_id = self._queued_fix("ada")
        res = client.delete("/api/settings/operators/ada")
        self.assertEqual(res.status_code, 200, res.text)
        job = self.coordinator.db.execute("SELECT operator, state FROM jobs WHERE plan_id = ?", (plan_id,)).fetchone()
        self.assertEqual((job["operator"], job["state"]), ("bo", "QUEUED"))
        told = client.get("/api/conversation", params={"project": "default"}).json()["entries"][-1]["text"]
        self.assertIn("Ada (left the team)", told)
        self.assertIn(f"Plan {plan_id}", told)
        self.assertIn("Bo", told)

    def test_waiting_work_no_one_can_take_refuses_the_deletion(self):
        from starlette.testclient import TestClient
        from tessallite_bot.web.app import create_app
        client = TestClient(create_app(self.coordinator.config, self.coordinator))
        self._queued_fix("ada")
        self.assertEqual(client.delete("/api/settings/operators/bo").status_code, 200)   # Bo held nothing
        res = client.delete("/api/settings/operators/ada")
        self.assertEqual(res.status_code, 409)
        self.assertIn("ada", self.coordinator.config.operators)


class TestRoles(LoopCase):
    def test_a_bot_holds_several_roles_and_is_told_what_they_allow(self):
        from tessallite_bot import roles
        from tessallite_bot.config import load_config
        from tessallite_bot.models import ConfigError
        config = self.coordinator.config
        self.assertEqual(config.operators["ada"].roles, ("fixer",))   # none named: a fixer, as before roles
        source = config.source
        text = source.read_text()
        source.write_text(text.replace("[operators.ada]", '[operators.ada]\nroles = ["fixer", "reviewer"]', 1))
        config = load_config(source)
        told = roles.guidance(config, config.operators["ada"])
        self.assertIn("Fixer:", told)
        self.assertIn("Reviewer:", told)
        self.assertIn("Run a deep review of a branch", told)
        self.assertIn("deploy a new stack of your own", told)   # the Fixer role's standing instructions
        for wrong, why in (('["chief_of_staff"]', "Chief of Staff only"), ('["astronaut"]', "not a role")):
            source.write_text(text.replace("[operators.ada]", f"[operators.ada]\nroles = {wrong}", 1))
            with self.assertRaises(ConfigError) as refused:
                load_config(source)
            self.assertIn(why, str(refused.exception))
        source.write_text(text + '\n[actions]\nsketch = "Sketch an idea"\n[roles.ideas]\nactions = ["sketch"]\n')
        self.assertIn("ideas", load_config(source).roles)   # catalogue and roles extend by configuration


class TestHarnessModelsAndRoleDocuments(LoopCase):
    def test_a_model_goes_only_to_its_harness_and_role_documents_reach_every_prompt(self):
        from starlette.testclient import TestClient
        from tessallite_bot import roles
        from tessallite_bot.config import load_config
        from tessallite_bot.web.app import create_app
        source = self.coordinator.config.source
        source.write_text(source.read_text().replace(
            "[agents.fakeagent]", '[agents.fakeagent]\nmodel_args = ["-m", "{model}"]', 1)
            + '\n[operators.ada.harness_models.fakeagent]\nmodel = "gpt-6.1-sol"\n')
        config = load_config(source)
        ada = config.operators["ada"]
        self.assertEqual(config.model_for(ada, "fakeagent"), ("gpt-6.1-sol", ""))
        self.assertEqual(config.model_for(ada, "claude"), ("", ""))   # never handed to another harness
        self.coordinator.config = config
        client = TestClient(create_app(config, self.coordinator))
        res = client.put("/api/roles/fixer/document", json={"text": "# Fixer rules\nAlways run the parser tests."})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertIn("Always run the parser tests.", roles.guidance(config, ada))   # every job prompt
        self.assertEqual(client.put("/api/roles/astronaut/document", json={"text": "x"}).status_code, 400)
        client.put("/api/roles/fixer/document", json={"text": ""})
        self.assertNotIn("Fixer rules", roles.guidance(config, ada))
