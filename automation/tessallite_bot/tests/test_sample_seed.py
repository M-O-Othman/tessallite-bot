"""Sample workday seed: validate the recipe, dry-run safety and idempotent apply."""
from __future__ import annotations

import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path

from tessallite_bot import config_store, scenario_runs, task_ledger
from tessallite_bot.config import load_config
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.models import ConfigError
from tessallite_bot.tests.test_web import build_test_config

from scripts import seed_sample_workday as seed


class SampleWorkdaySeedTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="sample-workday-seed-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.cfg = build_test_config(self.root)
        self.before = self.cfg.source.read_text(encoding="utf-8")

    def test_recipe_is_declarative_and_integrates_all_workday_stages(self):
        recipe = seed.recipe_data()
        scenario = recipe["scenarios"]["workday_loop"]
        steps = scenario["steps"]
        self.assertEqual(scenario["integration_branch"],
                         "enhancement-tasks-loop-integration-work")
        self.assertEqual(scenario["start_event"], "branch_queued")
        self.assertEqual(len(steps), 7)
        self.assertEqual(steps["branch_queued"]["outcomes"]["reported"], "chief_assesses")
        self.assertEqual(steps["fix_branch"]["outcomes"]["pushed"], "branch_queued")
        self.assertEqual(steps["merge_branch"]["outcomes"]["merged"], "$done")
        self.assertEqual(steps["integration_review"]["outcomes"]["reported"],
                         "integration_assesses")
        self.assertEqual(steps["integration_fix"]["outcomes"]["pushed"], "integration_review")
        policy = scenario["policy"]
        self.assertEqual(policy["trust_outcomes"], ["trusted"])
        self.assertEqual(policy["waiver_outcomes"], [])
        self.assertEqual(policy["clean_outcomes"], ["trusted"])

    def test_preview_is_read_only_and_result_is_valid_config(self):
        proposed, messages = seed.build_seed(self.cfg, project="default")
        self.assertEqual(self.cfg.source.read_text(encoding="utf-8"), self.before)
        self.assertFalse((self.root / "state").exists(), "dry-run must not touch the database")
        self.assertIn("disabled workday_loop", " ".join(messages))
        parsed = tomllib.loads(proposed)
        self.assertFalse(parsed["scenarios"]["workday_loop"]["enabled"])
        self.assertEqual(parsed["scenarios"]["workday_loop"]["projects"], ["default"])
        with tempfile.TemporaryDirectory() as tmp:
            check = Path(tmp) / "config.toml"
            check.write_text(proposed, encoding="utf-8")
            validated = load_config(check)
        self.assertEqual(set(validated.tools) & set(seed.recipe_data()["tools"]),
                         set(seed.recipe_data()["tools"]))
        self.assertEqual(set(validated.operators), {"atlas", "mira", "juno"})
        self.assertTrue(all(b.machine == "localtest" for b in validated.operators.values()))
        self.assertEqual(set(validated.scenarios["workday_loop"].steps),
                         set(seed.recipe_data()["scenarios"]["workday_loop"]["steps"]))

    def test_apply_seeds_one_real_preparation_task_without_running_tools(self):
        text, _ = seed.build_seed(self.cfg, project="default")
        result = seed.apply_seed(self.cfg, project="default",
                                 scenario_name="workday_loop", text=text,
                                 seed_prep_task=True)
        self.assertIsNone(result["enqueued"])
        task = result["preparation_task"]
        self.assertEqual(task["state"], "QUEUED")
        self.assertEqual(task["owner"], "Project owner")
        self.assertIn("push", task["title"])
        fresh = load_config(self.cfg.source)
        self.assertFalse(fresh.scenarios["workday_loop"].enabled)
        coordinator = Coordinator(fresh)
        try:
            self.assertFalse(scenario_runs.list_runs(coordinator))
            self.assertFalse(coordinator.plans())
            tasks = task_ledger.list_tasks(coordinator.db, project="default")
            self.assertEqual(len(tasks), 1)
            self.assertEqual(tasks[0]["id"], task["id"])
        finally:
            coordinator.close()
        self.assertNotEqual(self.cfg.source.read_text(encoding="utf-8"), self.before)
        backups = sorted((self.root / "state" / "backups").glob("config_*sample-workday-seed.toml"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), self.before)

    def test_idempotent_second_run_does_not_replace_bot_or_create_task(self):
        initial, _ = seed.build_seed(self.cfg, project="default")
        seed.apply_seed(self.cfg, project="default", scenario_name="workday_loop",
                        text=initial, seed_prep_task=True)
        live = load_config(self.cfg.source)
        same, changes = seed.build_seed(live, project="default")
        self.assertEqual(same, live.source.read_text(encoding="utf-8"))
        self.assertEqual(changes, ["preserve existing scenario workday_loop unchanged"])
        followup = seed.apply_seed(live, project="default", scenario_name="workday_loop",
                                   text=same, seed_prep_task=True)
        coordinator = Coordinator(load_config(self.cfg.source))
        try:
            tasks = task_ledger.list_tasks(coordinator.db, project="default")
            self.assertEqual(len(tasks), 1)
            self.assertEqual(tasks[0]["id"], followup["preparation_task"]["id"])
        finally:
            coordinator.close()
        self.assertEqual(len(list((self.root / "state" / "backups").glob("config_*"))), 1)

    def test_activate_requires_explicit_opt_in_and_existing_tools_preserved(self):
        text, _ = seed.build_seed(self.cfg, project="default")
        seed.apply_seed(self.cfg, project="default", scenario_name="workday_loop",
                        text=text, seed_prep_task=False)
        live = load_config(self.cfg.source)
        activated, messages = seed.build_seed(live, project="default", activate=True)
        self.assertIn("activate scenario workday_loop", messages)
        seed.apply_seed(live, project="default", scenario_name="workday_loop",
                        text=activated, seed_prep_task=False)
        after = load_config(self.cfg.source)
        self.assertTrue(after.scenarios["workday_loop"].enabled)
        self.assertEqual(after.scenarios["workday_loop"].policy.waiver_outcomes, ())
        self.assertEqual(set(after.tools), set(seed.recipe_data()["tools"]))
        self.assertEqual(after.scenarios["workday_loop"].integration_branch,
                         "enhancement-tasks-loop-integration-work")
        coordinator = Coordinator(after)
        try:
            self.assertFalse(coordinator.plans())  # no branch was submitted
        finally:
            coordinator.close()

    def test_existing_adapter_or_custom_scenario_is_never_overwritten(self):
        changed = config_store.replace_table(self.before, ("tools", "gpt_review"), {
            "adapter": "custom_impl", "enabled": False,
            "label": "My tool", "description": "Keep this owner-defined tool",
        })
        self.cfg.source.write_text(changed, encoding="utf-8")
        modified = load_config(self.cfg.source)
        with self.assertRaisesRegex(ConfigError, "Nothing was overwritten"):
            seed.build_seed(modified, project="default")
        self.assertEqual(self.cfg.source.read_text(encoding="utf-8"), changed)

        self.cfg.source.write_text(self.before, encoding="utf-8")
        different = config_store.replace_table(self.before, ("scenarios", "workday_loop"), {
            "enabled": False, "projects": ["default"], "start_event": "custom",
            "steps": {"custom": {"task": "Never replace me", "tool": "manual",
                                 "outcomes": {"ok": "$done"}}},
        })
        self.cfg.source.write_text(different, encoding="utf-8")
        custom = load_config(self.cfg.source)
        with self.assertRaisesRegex(ConfigError, "Refusing to overwrite"):
            seed.build_seed(custom, project="default")
        self.assertEqual(self.cfg.source.read_text(encoding="utf-8"), different)

    def test_can_seed_config_only_without_adding_bots(self):
        proposed, _ = seed.build_seed(self.cfg, project="default", seed_bots=False)
        data = tomllib.loads(proposed)
        self.assertNotIn("operators", data)
        self.assertIn("workday_loop", data["scenarios"])

    def test_missing_project_fails_without_modifying_config(self):
        with self.assertRaisesRegex(ConfigError, "not configured"):
            seed.build_seed(self.cfg, project="sample")
        self.assertEqual(self.cfg.source.read_text(encoding="utf-8"), self.before)

    def test_enqueue_requires_explicit_activation(self):
        with self.assertRaises(SystemExit) as denied:
            seed.main(["--config", str(self.cfg.source), "--enqueue", "feature/a"])
        self.assertEqual(denied.exception.code, 2)
        self.assertEqual(self.cfg.source.read_text(encoding="utf-8"), self.before)


if __name__ == "__main__":
    unittest.main()
