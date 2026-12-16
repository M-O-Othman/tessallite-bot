"""Another harness when a provider limit hits: the Chief of Staff's calls and the fixers."""
from __future__ import annotations

import dataclasses
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tessallite_bot import harness_limits, loop_adapters, loop_driver, scenario_runs
from tessallite_bot.models import AgentContext
from tessallite_bot.tests.test_loop import SHA, LoopCase

USAGE_LIMIT = "ERROR: You've hit your usage limit. Upgrade to Pro, or try again at Nov 2nd, 2099 6:04 AM."


def _context(folder: Path, mode: str = "read"):
    def build(agent):
        return AgentContext(repo=str(folder), mode=mode, plan_id="t", job_id="t",
                            prompt_file=str(folder / "p.txt"), message_file=str(folder / "m.txt"),
                            log_file=str(folder / "a.log"), plan_file=str(folder / "p.txt"),
                            sandbox=agent.sandbox_by_mode.get(mode, ""))
    return build


class HarnessCase(LoopCase):
    def setUp(self):
        super().setUp()
        config = self.coordinator.config
        planner = dataclasses.replace(config.planner, fallback_agents=("fakeagent",))
        self.coordinator.config = dataclasses.replace(config, planner=planner)
        (self.tmp / "p.txt").write_text("question")

    def _runner(self, refuse: set[str], calls: list[str]):
        def run(agent, context, cwd, env=None, grace_seconds=None):
            calls.append(agent.name)
            if agent.name in refuse:
                Path(context.log_file).write_text(USAGE_LIMIT + "\n")
                return SimpleNamespace(exit_code=1, timed_out=False, message="", stdout="", stderr=USAGE_LIMIT)
            return SimpleNamespace(exit_code=0, timed_out=False, message="answer")
        return run


class TestChiefOfStaff(HarnessCase):
    def test_concurrent_recovery_uses_one_probe_and_a_free_fallback(self):
        config = self.coordinator.config
        harness_limits.note(config, harness_limits.CONTROLLER, "fakeplanner", USAGE_LIMIT)
        harness_limits.challenge(config, 0)
        started, finish = threading.Event(), threading.Event()
        calls = []

        def run(agent, *args, **kwargs):
            calls.append(agent.name)
            if agent.name == "fakeplanner":
                started.set()
                self.assertTrue(finish.wait(10))
            return SimpleNamespace(exit_code=0, timed_out=False, message="answer")

        with mock.patch.object(harness_limits, "run_agent", run), ThreadPoolExecutor(4) as pool:
            def ask():
                return harness_limits.run_chief(config, _context(self.tmp), str(self.tmp))[0].name

            first = pool.submit(ask)
            try:
                self.assertTrue(started.wait(5))
                self.assertEqual(harness_limits.challenge(config, 0), [])
                others = [pool.submit(ask) for _ in range(3)]
                self.assertEqual([f.result(timeout=5) for f in others], ["fakeagent"] * 3)
            finally:
                finish.set()
            self.assertEqual(first.result(), "fakeplanner")
        self.assertEqual(calls.count("fakeplanner"), 1)
        self.assertEqual(harness_limits.in_force(config), [])

    def test_worker_retry_is_exclusive_per_machine_until_success_reset_or_next_interval(self):
        config = self.coordinator.config
        for machine in ("one", "two"):
            harness_limits.note(config, machine, "fakeagent", USAGE_LIMIT)
        self.assertEqual(len(harness_limits.challenge(config, 0)), 2)
        with ThreadPoolExecutor(8) as pool:
            results = list(pool.map(lambda _: harness_limits.reserve(config, "one", "fakeagent"), range(8)))
        self.assertEqual(results.count(None), 1)
        self.assertIsNone(harness_limits.reserve(config, "two", "fakeagent"))
        harness_limits.note(config, "two", "fakeagent", USAGE_LIMIT)
        self.assertEqual(harness_limits.reserve(config, "two", "fakeagent"), USAGE_LIMIT)
        self.assertEqual(harness_limits.challenge(config, 0, (("one", "fakeagent"),)), ["two/fakeagent"])
        self.assertCountEqual(harness_limits.clear(config), ["one/fakeagent", "two/fakeagent"])
        self.assertIsNone(harness_limits.reserve(config, "one", "fakeagent"))

    def test_a_refused_call_is_answered_by_the_next_harness_which_then_comes_first(self):
        calls: list[str] = []
        with mock.patch.object(harness_limits, "run_agent", self._runner({"fakeplanner"}, calls)):
            agent, run = harness_limits.run_chief(self.coordinator.config, _context(self.tmp), str(self.tmp))
            self.assertEqual((agent.name, run.message), ("fakeagent", "answer"))
            limit = harness_limits.limited(self.coordinator.config, harness_limits.CONTROLLER, "fakeplanner")
            self.assertEqual(datetime.fromisoformat(limit["until"]).year, 2099, "held until the provider's time")
            calls.clear()
            harness_limits.run_chief(self.coordinator.config, _context(self.tmp), str(self.tmp))
        self.assertEqual(calls, ["fakeagent"], "the limited harness is not asked again")

    def test_fallback_failure_does_not_inherit_the_first_refusal(self):
        def fail(agent, context, cwd, **kwargs):
            error = USAGE_LIMIT if agent.name == "fakeplanner" else "Invalid configuration"
            with Path(context.log_file).open("a") as log:
                print(error, file=log)
            return SimpleNamespace(exit_code=1, timed_out=False, stderr=error, stdout="", message="")

        config = self.coordinator.config
        with mock.patch.object(harness_limits, "run_agent", fail):
            agent, run = harness_limits.run_chief(config, _context(self.tmp), str(self.tmp))
        self.assertEqual(agent.name, "fakeagent")
        self.assertFalse(run.provider_line)
        self.assertIsNone(harness_limits.limited(config, harness_limits.CONTROLLER, agent.name))
        self.assertTrue(harness_limits.limited(config, harness_limits.CONTROLLER, "fakeplanner"))

    def test_when_every_harness_is_refused_the_refusal_is_returned(self):
        calls: list[str] = []
        with mock.patch.object(harness_limits, "run_agent", self._runner({"fakeplanner", "fakeagent"}, calls)):
            _, run = harness_limits.run_chief(self.coordinator.config, _context(self.tmp), str(self.tmp))
        self.assertEqual(run.exit_code, 1)
        self.assertEqual(calls, ["fakeplanner", "fakeagent"])

    def test_a_failure_that_is_not_a_provider_limit_is_not_retried_elsewhere(self):
        def broken(agent, context, cwd, env=None, grace_seconds=None):
            Path(context.log_file).write_text("SyntaxError: bad prompt\n")
            return SimpleNamespace(exit_code=2, timed_out=False, message="", stdout="", stderr="SyntaxError: bad prompt")
        with mock.patch.object(harness_limits, "run_agent", side_effect=broken) as run:
            harness_limits.run_chief(self.coordinator.config, _context(self.tmp), str(self.tmp))
        self.assertEqual(run.call_count, 1, "the failure goes back to the caller as it is")
        self.assertIsNone(harness_limits.limited(self.coordinator.config, harness_limits.CONTROLLER, "fakeplanner"))

    def test_a_working_chief_call_is_told_to_work_alone_once_and_a_read_only_one_is_not(self):
        from tessallite_bot import roles
        for mode, times in (("code", 1), ("read", 0)):
            prompts: list[str] = []
            (self.tmp / "p.txt").write_text("question")

            def run(agent, context, cwd, env=None, grace_seconds=None):
                prompts.append(Path(context.prompt_file).read_text())
                return self._runner({"fakeplanner"}, [])(agent, context, cwd)
            with mock.patch.object(harness_limits, "run_agent", side_effect=run):
                harness_limits.run_chief(self.coordinator.config, _context(self.tmp, mode), str(self.tmp))
            self.assertTrue(prompts)
            for prompt in prompts:   # the next harness too, never twice
                self.assertTrue(prompt.startswith("question"))
                self.assertEqual(prompt.count(roles.agent_rules()), times, mode)

    def test_the_chief_asks_each_harness_for_its_own_model_and_effort(self):
        # set on its Setup page or its editor, as a Bot's: only the harness it is set for
        config = self.coordinator.config
        planner = dataclasses.replace(config.agents["fakeplanner"], model_args=("-m", "{model}"),
                                      effort_args=("--effort", "{effort}"))
        chief = dataclasses.replace(config.chief, harness_models={"fakeplanner": {"model": "gpt-x", "effort": "high"}})
        self.coordinator.config = dataclasses.replace(
            config, chief=chief, agents={**config.agents, "fakeplanner": planner})
        argv: dict[str, tuple[str, ...]] = {}

        def run(agent, context, cwd, env=None, grace_seconds=None):
            argv[agent.name] = agent.args_for_mode(context.mode)
            return self._runner({"fakeplanner"}, [])(agent, context, cwd)
        with mock.patch.object(harness_limits, "run_agent", side_effect=run):
            harness_limits.run_chief(self.coordinator.config, _context(self.tmp), str(self.tmp))
        self.assertEqual(argv["fakeplanner"][:4], ("-m", "gpt-x", "--effort", "high"))
        self.assertNotIn("gpt-x", argv["fakeagent"], "the next harness keeps its own default")

    def test_a_chief_model_needs_a_harness_that_takes_one(self):
        from tessallite_bot.config import load_config
        from tessallite_bot.models import ConfigError
        source = self.coordinator.config.source
        source.write_text(source.read_text(encoding="utf-8") +
                          '\n[chief.harness_models.fakeplanner]\nmodel = "gpt-x"\n', encoding="utf-8")
        with self.assertRaisesRegex(ConfigError, r"\[chief\]\.harness_models\.fakeplanner: .*no model_args"):
            load_config(source)


class TestAntigravityRefusals(HarnessCase):
    QUOTA = ("Error: RESOURCE_EXHAUSTED (code 429): Individual quota reached. "
             "Contact your administrator to enable overages. Resets in 4h32m10s.")

    def test_a_quota_refusal_is_a_provider_limit_held_until_its_reset(self):
        line = loop_adapters._provider_line(self.QUOTA)
        self.assertTrue(line)
        left = loop_adapters.retry_at(line) - datetime.now(timezone.utc)
        self.assertAlmostEqual(left.total_seconds(), 4 * 3600 + 32 * 60 + 10, delta=10)

    def test_third_party_usage_duration_is_preserved(self):
        message = "RESOURCE_EXHAUSTED (code 429): 5-hour third-party usage limit reached. Resets in 4h24m45s."
        reset = loop_adapters.retry_at(message)
        self.assertAlmostEqual((reset - datetime.now(timezone.utc)).total_seconds(), 15885, delta=2)

    def test_a_claude_session_limit_in_its_final_message_is_held_until_its_reset(self):
        # 5 Dec 2026: Claude Code prints the refusal as its final message, not on its output
        result = {"agent_exit_code": 1, "agent_message": "You've hit your session limit \u00b7 resets 12:50am (UTC)\n",
                  "commands": [{"argv": ["<agent>", "claude"], "output": ""}]}
        line = loop_adapters.transient_error(result)
        self.assertIn("session limit", line)
        until = loop_adapters.retry_at(line)
        self.assertEqual((until.hour, until.minute), (0, 50))
        self.assertTrue(timedelta(0) < until - datetime.now(timezone.utc) <= timedelta(days=1))
        done = {**result, "agent_exit_code": 0, "agent_message": "Added a usage limit check."}
        self.assertEqual(loop_adapters.transient_error(done), "", "a finished agent's message is its work")
        # 14 Dec 2026: Claude Code named the limit "5-hour"; 45 lanes were blocked instead of held
        five_hour = {**result, "agent_message": "You've hit your 5-hour limit \u00b7 resets 5pm (UTC) \u00b7 out of usage credits\n"}
        line = loop_adapters.transient_error(five_hour)
        self.assertIn("5-hour limit", line)
        self.assertEqual((loop_adapters.retry_at(line).hour, loop_adapters.retry_at(line).minute), (17, 0))

    def test_a_deepseek_account_without_credit_is_a_provider_limit(self):
        # 16 Dec 2026: every pi call failed with this, as its final message or on its output;
        # read as an ordinary failure, it used up lanes' attempts and the Chief kept calling pi
        refusal = "402 Insufficient Balance (request_id: 69d9f423-1048-43b4-b99b-e571da40efaf)"
        final = {"agent_exit_code": 1, "agent_message": refusal,
                 "commands": [{"argv": ["<agent>", "pi"], "output": ""}]}
        printed = {"agent_exit_code": 1, "agent_message": "",
                   "commands": [{"argv": ["<agent>", "pi"], "output": f"[stderr] {refusal}\n"}]}
        for result in (final, printed):
            line = loop_adapters.transient_error(result)
            self.assertIn("Insufficient Balance", line)
            self.assertIsNone(loop_adapters.retry_at(line), "no reset time: held for the default hold")
        self.assertEqual(loop_adapters._provider_line("Checked the balance column: 402 rows match.\n"), "")

    def test_a_machine_that_is_not_signed_in_waits_instead_of_failing_the_lane(self):
        self.assertTrue(loop_adapters._provider_line("Error: authentication required. Run 'agy' to log in, then retry.\n"
                                                     "error: authentication failed or timed out"))

    def test_other_providers_durations_are_read_as_before(self):
        for line in ("rate limit reached, try again in 5m", "usage limit, resets in 5m"):
            self.assertIsNone(loop_adapters.retry_at(line))

    def test_the_task_reaches_a_file_prompt_harness_whole(self):
        from tessallite_bot.agents import build_argv
        agent = dataclasses.replace(self.coordinator.config.agents["fakeagent"], prompt_via="file",
                                    args=("--model", "m", "--print=Do the task in {prompt_file}."))
        argv = build_argv(agent, _context(self.tmp)(agent))
        self.assertEqual(argv[1:], ["--model", "m", f"--print=Do the task in {self.tmp / 'p.txt'}."])


class TestFixers(HarnessCase):
    def _two_harnesses(self, name: str) -> None:
        config = self.coordinator.config
        bot = dataclasses.replace(config.operators[name], allowed_harnesses=("fakeagent", "fakeplanner"),
                                  preferred_harness="fakeagent")
        self.coordinator.config = dataclasses.replace(config, operators={**config.operators, name: bot})

    def test_a_bot_moves_to_its_next_allowed_harness_and_back_when_the_limit_ends(self):
        self._two_harnesses("ada")
        config = self.coordinator.config
        ada = config.operators["ada"]
        self.assertEqual(harness_limits.bot_harness(config, ada), "fakeagent")
        harness_limits.note(config, ada.machine, "fakeagent", USAGE_LIMIT,
                            datetime.now(timezone.utc) + timedelta(hours=1))
        self.assertEqual(harness_limits.bot_harness(config, ada), "fakeplanner")
        harness_limits.note(config, ada.machine, "fakeagent", USAGE_LIMIT,
                            datetime.now(timezone.utc) - timedelta(seconds=1))   # ended: default hold
        self.assertEqual(harness_limits.bot_harness(config, ada), "fakeplanner")
        self.assertTrue(harness_limits.has_free_harness(config, ada))

    def test_a_harness_that_completes_a_call_is_free_again(self):
        # 2 Dec 2026: Codex worked from 17:34, its records said "until 3 Dec", and no queued lane
        # could start, since the queue starts a lane only for a Bot with a free harness
        from tessallite_bot.coordinator import JobView
        config = self.coordinator.config
        ada = config.operators["ada"]
        later = datetime.now(timezone.utc) + timedelta(days=1)
        harness_limits.note(config, ada.machine, "fakeagent", USAGE_LIMIT, later)
        harness_limits.note(config, harness_limits.CONTROLLER, "fakeplanner", USAGE_LIMIT, later)
        harness_limits.note(config, harness_limits.CONTROLLER, "fakeagent", USAGE_LIMIT, later)
        self.assertFalse(harness_limits.has_free_harness(config, ada))
        job = JobView(id="P-1:J1", plan_id="P-1", machine=ada.machine, agent="fakeagent", branch="b", mode="code",
                      depends_on=[], state="RUNNING", result_path=None, remote_pid=None, purpose="fix")
        self.coordinator._record_outcome(SimpleNamespace(id="P-1"), job, "FAILED", {"error": "x"})
        self.assertFalse(harness_limits.has_free_harness(config, ada), "a failed job proves nothing")
        self.coordinator._record_outcome(SimpleNamespace(id="P-1"), job, "DONE", {})
        self.assertTrue(harness_limits.has_free_harness(config, ada))
        # every Chief harness limited: the first is used; its success frees it
        with mock.patch.object(harness_limits, "run_agent", self._runner(set(), [])):
            agent, _ = harness_limits.run_chief(config, _context(self.tmp), str(self.tmp))
        self.assertIsNone(harness_limits.limited(config, harness_limits.CONTROLLER, agent.name))

    def test_a_limit_noted_two_hours_ago_is_challenged_while_work_waits(self):
        # owner, 2 Dec 2026: "i want the limit record challenged every 2 hours if there are queued
        # jobs and the loop is running"
        import json
        from tessallite_bot import routines
        config = self.coordinator.config
        ada = config.operators["ada"]
        far = datetime.now(timezone.utc) + timedelta(days=5)
        harness_limits.note(config, ada.machine, "fakeagent", USAGE_LIMIT, far)
        harness_limits.note(config, harness_limits.CONTROLLER, "fakeplanner", USAGE_LIMIT, far)
        path = harness_limits._file(config)
        records = json.loads(path.read_text())
        records[f"{ada.machine}/fakeagent"]["noted"] = (datetime.now(timezone.utc) - timedelta(hours=2, minutes=1)).isoformat()
        path.write_text(json.dumps(records))
        hold = {"hold_until": far.isoformat()}
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "held", sha=SHA,
                                    start_event="fix", context=hold)
        review = scenario_runs.enqueue(self.coordinator, "loop", "default", "review-held", sha=SHA, context=hold)
        driver = loop_driver.LoopDriver(self.coordinator)

        routines.switch(self.coordinator, "loop", False)
        self.coordinator.db.commit()
        driver._challenge_limits()
        self.assertIsNotNone(harness_limits.limited(config, ada.machine, "fakeagent"), "the loop is off: no challenge")

        routines.switch(self.coordinator, "loop", True)
        self.coordinator.db.commit()
        driver._challenge_limits()
        self.assertIsNone(harness_limits.limited(config, ada.machine, "fakeagent"), "two hours old: challenged")
        self.assertIsNotNone(harness_limits.limited(config, harness_limits.CONTROLLER, "fakeplanner"),
                             "noted just now: kept")
        self.assertEqual(scenario_runs.get(self.coordinator, run["id"])["context"]["hold_until"], far.isoformat())
        restarted = loop_driver.LoopDriver(self.coordinator)
        self.assertIsNone(scenario_runs.claim(self.coordinator, "review", accept=restarted._acceptor("gpt_bridge")))
        self.assertEqual(scenario_runs.get(self.coordinator, review["id"])["context"]["hold_until"], far.isoformat())
        task = scenario_runs.claim(self.coordinator, "fixer", accept=restarted._acceptor("fixer_bot"))
        self.assertEqual(task["run_id"], run["id"])
        kinds = [r[0] for r in self.coordinator.db.execute("SELECT kind FROM events")]
        self.assertIn("provider_limits_challenged", kinds)

    def test_a_bot_that_allows_one_harness_keeps_it(self):
        config = self.coordinator.config
        bo = config.operators["bo"]
        harness_limits.note(config, bo.machine, "fakeagent", USAGE_LIMIT,
                            datetime.now(timezone.utc) + timedelta(hours=1))
        self.assertEqual(harness_limits.bot_harness(config, bo), "fakeagent")
        self.assertFalse(harness_limits.has_free_harness(config, bo))

    def test_a_refused_fix_is_offered_again_soon_on_a_free_harness_without_using_an_attempt(self):
        self._two_harnesses("ada")
        config = self.coordinator.config
        harness_limits.note(config, "localtest", "fakeagent", USAGE_LIMIT,
                            datetime.now(timezone.utc) + timedelta(days=5))
        driver = loop_driver.LoopDriver(self.coordinator)
        self.assertEqual(driver._free_bot("default", "loop"), "ada", "the Bot with a free harness first")
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "fix-me", sha=SHA, start_event="fix")
        task = scenario_runs.claim(self.coordinator, "fixer")
        until = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
        with mock.patch.object(driver, "_release") as release:
            driver._retry_transient(task, "refused", {"transient": USAGE_LIMIT, "retry_at": until,
                                                      "harness": "fakeagent"})
        self.assertEqual(release.call_args.kwargs["pause"], 60)
        context = scenario_runs.get(self.coordinator, run["id"])["context"]
        self.assertNotIn("hold_until", context)
        self.assertFalse(any(k.startswith("transient:") for k in context))

    def test_a_harness_missing_on_the_bots_machine_is_held_there_not_counted_against_the_lane(self):
        missing = {"state": "BLOCKED", "error": "the agent '/root/.local/bin/agy' is not installed or not "
                                                 "executable on host 'hagras'", "commands": []}
        line = loop_adapters.transient_error(missing)
        self.assertIn("not installed", line)
        self.assertEqual(loop_adapters.transient_error({"error": "the fixer job did not finish"}), "")

    def test_when_no_fixer_has_a_free_harness_the_fix_waits_for_the_limit(self):
        config = self.coordinator.config
        harness_limits.note(config, "localtest", "fakeagent", USAGE_LIMIT,
                            datetime.now(timezone.utc) + timedelta(days=5))
        driver = loop_driver.LoopDriver(self.coordinator)
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "fix-me", sha=SHA, start_event="fix")
        task = scenario_runs.claim(self.coordinator, "fixer")
        until = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
        with mock.patch.object(driver, "_release"):
            driver._retry_transient(task, "refused", {"transient": USAGE_LIMIT, "retry_at": until,
                                                      "harness": "fakeagent"})
        self.assertEqual(scenario_runs.get(self.coordinator, run["id"])["context"]["hold_until"], until)

    def test_the_fix_job_names_the_free_harness(self):
        self._two_harnesses("ada")
        harness_limits.note(self.coordinator.config, "localtest", "fakeagent", USAGE_LIMIT,
                            datetime.now(timezone.utc) + timedelta(hours=1))
        report = self.tmp / "report.md"
        report.write_text("- [HIGH] F1: a.py:1 - T. E.\nREVIEW_SEVERITIES: CRITICAL=0 HIGH=1 MEDIUM=0 LOW=0")
        task = {"run_id": 1, "scenario": "loop", "project": "default", "branch": "demo", "task": "fix",
                "context": {"report_path": str(report)}}
        with mock.patch.object(loop_adapters, "_integration_tip", return_value="a" * 40), \
                mock.patch.object(loop_adapters, "_start_plan", return_value="P-2") as start:
            loop_adapters.start_fix(self.coordinator, task, "ada")
        self.assertEqual(start.call_args.args[3]["agent"], "fakeplanner")

