"""A task is the unit of work: an instruction, who takes it, optional context and its steps."""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest import mock

from tessallite_bot import (change_requests, conversation, loop_adapters, loop_history, loop_enrol, loop_git,
                            loop_questions, scenario_runs, task_ledger)
from tessallite_bot.loop_driver import LoopDriver
from tessallite_bot.models import ConfigError
from tessallite_bot.tests.test_loop import LoopCase, _git, git_origin
from tessallite_bot.web import chief_actions


class TestWorkOrder(LoopCase):
    def test_a_claimed_step_carries_its_work_order_with_what_the_run_knows(self):
        scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha="a" * 40)
        task = scenario_runs.claim(self.coordinator, "review")
        order = task_ledger.work_order(self.coordinator.db, task["work_task"])
        self.assertEqual((order["instruction"], order["assignee"]), ("Review", "review"))
        self.assertEqual(order["context"], {"repository": "default", "branch": "demo",
                                            "commits": {"submitted_sha": "a" * 40}})

    def test_the_steps_the_agent_reports_go_on_its_task(self):
        scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha="a" * 40)
        task = {**scenario_runs.claim(self.coordinator, "review"), "plan_id": "P-1"}
        message = ("Done.\nSTEP apply changes: done - added the button\n"
                   "STEP deploy: skipped - not asked\nnot a step line\n")
        plan = SimpleNamespace(state="DONE", jobs=[SimpleNamespace(id="P-1:J1")])
        with mock.patch.object(self.coordinator, "plan", lambda _id: plan), \
                mock.patch.object(self.coordinator, "job_result", lambda _job: {"agent_message": message}):
            LoopDriver(self.coordinator)._record_steps(task)
        steps = task_ledger.work_order(self.coordinator.db, task["work_task"])["steps"]
        self.assertEqual([(s["step"], s["state"]) for s in steps], [("apply changes", "done"), ("deploy", "skipped")])
        scenario_runs.complete(self.coordinator, task["run_id"], task["claim_token"], "reported",
                               {"report": "r", "counts": {}})
        history = loop_history.branch_history(self.coordinator, "default", "loop", "demo")
        shown = [e for e in history["entries"] if e["kind"] == "step"][-1]
        self.assertEqual([s["step"] for s in shown["task_steps"]], ["apply changes", "deploy"])

    def test_a_fix_needs_no_review_and_a_change_request_carries_only_the_change(self):
        sent = []
        base = {"run_id": 1, "scenario": "loop", "project": "default", "branch": "demo", "task": "Fix"}
        with mock.patch.object(loop_adapters, "_integration_tip", return_value="a" * 40), \
                mock.patch.object(loop_adapters, "_start_plan",
                               lambda coordinator, project, text, job: sent.append(text) or "P-2"):
            loop_adapters.start_fix(self.coordinator, {**base, "context": {}}, "ada")
            loop_adapters.start_fix(self.coordinator, {**base, "context": {"change_request": {
                "change": "add a button to the toolbar", "source": "loop-integration"}}}, "ada")
        self.assertIn("No review findings come with this task", sent[0])
        self.assertIn("add a button to the toolbar", sent[1])
        self.assertNotIn("Review report", sent[1])
        for text in sent:   # every fixer deep-reviews its own work before it delivers (27 Nov 2026)
            self.assertIn("deep-review your own work", text)
            self.assertIn("SELF-REVIEW:", text)
            self.assertIn("work/loop-no-work/", text)   # nothing to change still ends on a push


class TestOneTaskPerBot(LoopCase):
    def test_a_bot_running_any_job_is_not_given_another_task(self):
        driver = LoopDriver(self.coordinator)
        free = driver._free_bot("default", "loop")
        self.assertIsNotNone(free)
        self.coordinator.db.execute("INSERT INTO plans (id, revision, raw_plan_path, state, created_utc) "
                                    "VALUES ('P-x', 1, 'x', 'RUNNING', 'now')")
        self.coordinator.db.execute(
            "INSERT INTO jobs (id, plan_id, machine, agent, branch, mode, depends_on_json, state, operator) "
            "VALUES ('P-x:J1', 'P-x', 'localtest', 'fakeagent', NULL, 'code', '[]', 'RUNNING', ?)", (free,))
        self.coordinator.db.commit()
        self.assertNotEqual(driver._free_bot("default", "loop"), free)

    def test_a_job_for_a_bot_on_another_task_waits(self):
        db = self.coordinator.db
        for plan, state in (("P-x", "RUNNING"), ("P-y", "RUNNING")):
            db.execute("INSERT INTO plans (id, revision, raw_plan_path, state, created_utc) "
                       "VALUES (?, 1, 'x', ?, 'now')", (plan, state))
        db.execute("INSERT INTO jobs (id, plan_id, machine, agent, branch, mode, depends_on_json, state, operator) "
                   "VALUES ('P-x:J1', 'P-x', 'localtest', 'fakeagent', NULL, 'code', '[]', 'RUNNING', 'ada')")
        db.execute("INSERT INTO jobs (id, plan_id, machine, agent, branch, mode, depends_on_json, state, operator) "
                   "VALUES ('P-y:J1', 'P-y', 'localtest', 'fakeagent', NULL, 'read', '[]', 'QUEUED', 'ada')")
        db.commit()
        with mock.patch.object(self.coordinator, "_dispatch", return_value=None) as dispatch:
            self.coordinator._dispatch_ready(self.coordinator.plan("P-y"))
        dispatch.assert_not_called()


class TestChangeRequest(LoopCase):
    def test_a_change_is_made_on_a_new_branch_from_integration_then_enters_the_routine(self):
        repo, _ = git_origin(self.tmp)
        _git("checkout", "-B", "loop-integration", "main", cwd=repo)
        _git("push", "origin", "loop-integration", cwd=repo)
        real = self.coordinator.config.repository("default")
        repository = SimpleNamespace(name=real.name, protected_branches=("main",), base_branch="main", instructions="", owner_documents=())
        sent = []
        with mock.patch.object(type(self.coordinator.config), "repository", lambda _self, name: repository), \
                mock.patch.object(loop_git, "local_checkout", lambda config, project: str(repo)), \
                mock.patch.object(loop_adapters, "_start_plan",
                                  lambda coordinator, project, text, job: sent.append(job) or "P-c"):
            head_before = _git("rev-parse", "HEAD", cwd=repo)
            started = change_requests.start(self.coordinator, "default", "Add a button to the toolbar")
            _git("fetch", "origin", cwd=repo)
            tip = loop_git.remote_sha(str(repo), started["branch"])
        self.assertTrue(started["branch"].startswith("change-add-a-button-to-"))
        self.assertEqual((sent[0]["branch"], sent[0]["operator"]), (started["branch"], "ada"))
        # owner, 22 Nov 2026: the branch's first commit is its scope file, on top of integration:
        # the request and the Chief of Staff's instructions to the Bot, for the branch's review
        scope = loop_adapters.scope_path(started["branch"])
        self.assertEqual(_git("rev-parse", f"{tip}^", cwd=repo),
                         loop_git.remote_sha(str(repo), "loop-integration"))
        self.assertEqual(_git("diff", "--name-only", f"{tip}^", tip, cwd=repo).split(), [scope])
        written = _git("show", f"{tip}:{scope}", cwd=repo)
        self.assertIn("Add a button to the toolbar", written)
        self.assertIn(sent[0]["instructions"].strip().splitlines()[0], written)
        self.assertEqual(_git("rev-parse", "HEAD", cwd=repo), head_before)   # checkout untouched
        self.assertEqual(_git("status", "--porcelain", cwd=repo), "")
        self.assertEqual(task_ledger.get(self.coordinator.db, started["task"])["context"]["commits"]["start_sha"], tip)

        job = SimpleNamespace(id="P-c:J1", short_id="J1")
        plan = SimpleNamespace(id="P-c", state="DONE", jobs=[job])
        enrolled = []

        def finish(end_sha, message, enrol=lambda c, routine, project, branch, context=None:
                   enrolled.append((routine, branch, context)), closed=1):
            with mock.patch.object(type(self.coordinator.config), "repository", lambda _self, name: repository), \
                    mock.patch.object(loop_git, "local_checkout", lambda config, project: str(repo)), \
                    mock.patch.object(self.coordinator, "plan", lambda _id: plan), \
                    mock.patch.object(self.coordinator, "job_result", lambda _j: {
                        "end_sha": end_sha, "agent_message": message}), \
                    mock.patch.object(loop_enrol, "enrol", enrol):
                self.assertEqual(change_requests.follow(self.coordinator), closed)
            return task_ledger.get(self.coordinator.db, started["task"])

        # the job ends on a commit it kept local (22 Nov 2026, lane/L12): not pushed, not enrolled
        task = finish("f" * 40, "STEP apply changes: failed - two compatibility checks fail; not pushed")
        self.assertEqual((task["state"], enrolled), ("FAILED", []))
        # the Bot's reason for stopping reaches the owner in the chat (27 Nov 2026, lane/L89)
        said = conversation.entries(self.coordinator.db, "default")[-1]["text"]
        self.assertIn("two compatibility checks fail", said)
        self.assertIn("Tell me how to go on", said)
        self.assertIn("two compatibility checks fail", task["blocker"])

        # the owner says how to go on: the same task starts again on its own branch, with the
        # instruction and the work the earlier attempt saved from the branch's current commit
        tip = loop_git.remote_sha(str(repo), started["branch"])
        self.coordinator.db.execute("INSERT INTO plans (id, revision, raw_plan_path, state, created_utc) "
                        "VALUES ('P-c', 1, 'x', 'DONE', 'now')")
        self.coordinator.db.execute("INSERT INTO jobs (id, plan_id, machine, agent, branch, mode, depends_on_json, state) "
                        "VALUES ('P-c:J1', 'P-c', 'localtest', 'fakeagent', ?, 'code', '[]', 'DONE')",
                        (started["branch"],))
        self.coordinator.db.commit()
        patch = self.tmp / "wip.patch"
        patch.write_text("diff --git a/x b/x\n")
        saved = {"plan_id": "P-c", "patch": str(patch), "base_sha": tip, "files": ["x"]}
        with mock.patch.object(type(self.coordinator.config), "repository", lambda _self, name: repository), \
                mock.patch.object(loop_git, "local_checkout", lambda config, project: str(repo)), \
                mock.patch.object(self.coordinator, "plan", lambda _id: plan), \
                mock.patch.object(self.coordinator, "job_result", lambda _j: {}), \
                mock.patch.object(loop_adapters, "saved_work", lambda c, plan_id, j, r: saved), \
                mock.patch.object(loop_adapters, "_start_plan",
                                  lambda coordinator, project, text, job: sent.append(job) or "P-c2"):
            began = change_requests.resume_change(self.coordinator, "default", started["branch"],
                                                  "Keep Excel and Power BI reports working.")
            with self.assertRaises(ConfigError):   # the change is under way again
                change_requests.resume_change(self.coordinator, "default", started["branch"], "again")
        self.assertEqual((began["task"], began["carried"]), (started["task"], True))
        self.assertEqual(task_ledger.get(self.coordinator.db, started["task"])["state"], "RUNNING")
        self.assertEqual(sent[1]["branch"], started["branch"])
        self.assertIn("Add a button to the toolbar", sent[1]["instructions"])
        self.assertIn("Keep Excel and Power BI reports working.", sent[1]["instructions"])
        for job in sent:   # a new change and a continued one both carry the self-review
            self.assertIn("SELF-REVIEW:", job["instructions"])
        resume = json.loads((self.coordinator.plan_dir("P-c2") / "J1" / "resume.json").read_text())
        self.assertEqual((resume["from_plan"], resume["files"]), ("P-c", ["x"]))

        # this time the Bot pushes: the change is on the branch and enters the routine
        _git("checkout", "-B", started["branch"], f"origin/{started['branch']}", cwd=repo)
        (repo / "button.txt").write_text("button\n")
        _git("add", ".", cwd=repo)
        _git("commit", "-m", "Add the button", cwd=repo)
        _git("push", "origin", started["branch"], cwd=repo)
        plan = SimpleNamespace(id="P-c2", state="DONE", jobs=[job])
        done = ("STEP apply changes: done - button added\n"
                "TESTS: frontend src/toolbar.test.ts\nTESTS: none - the help page needs none")

        # the push cannot enter its routine yet: the task stays open and enters on a later pass
        # (owner, 14 Dec 2026: a lane enters the loop or is removed; it is never closed outside it)
        def refuse(c, routine, project, branch, context=None):
            raise ConfigError("the routine is not enabled for this project")
        task = finish(loop_git.remote_sha(str(repo), started["branch"]), done, enrol=refuse, closed=0)
        self.assertEqual((task["state"], enrolled), ("RUNNING", []))
        self.assertIn("could not enter the loop yet", conversation.entries(self.coordinator.db, "default")[-1]["text"])
        task = finish(loop_git.remote_sha(str(repo), started["branch"]), done)
        # the tests the implementing Bot named go with the branch; it did not say it ran them
        # (no "TESTS-RUN: passed"), so the loop runs them before its review
        self.assertEqual((task["state"], enrolled), ("COMPLETED", [
            ("loop", started["branch"], {"lane_tests": [{"job": "frontend", "paths": "src/toolbar.test.ts"}], "lane_temp_tests": [],
                                         "lane_wider_tests": [], "fixer_ran_tests": False})]))
        self.assertEqual(task["steps"][0]["step"], "apply changes")

        # a lane task that is already COMPLETED (lane/L12, 22 Nov 2026) is not reopened: a new task
        # takes its place in the queue and gets the instruction; no job starts unseen
        queue_facts = {"track": "A", "order": 4, "routine": "loop"}
        task_ledger.set_context(self.coordinator.db, started["task"], {**task["context"], "queue": queue_facts})
        self.coordinator.db.commit()
        with mock.patch.object(type(self.coordinator.config), "repository", lambda _self, name: repository), \
                mock.patch.object(loop_git, "local_checkout", lambda config, project: str(repo)), \
                mock.patch.object(loop_adapters, "_start_plan",
                                  lambda coordinator, project, text, job: sent.append(job) or "P-c3"):
            again = change_requests.resume_change(self.coordinator, "default", started["branch"], "Also add a tooltip.")
        self.assertNotEqual(again["task"], started["task"])
        self.assertEqual(task_ledger.get(self.coordinator.db, started["task"])["state"], "COMPLETED")
        follow_up = task_ledger.get(self.coordinator.db, again["task"])
        self.assertEqual((follow_up["state"], follow_up["context"]["queue"], follow_up["context"]["plan"]),
                         ("RUNNING", queue_facts, "P-c3"))

    def test_queued_changes_start_in_turn_one_per_track_within_the_cap_from_the_current_integration(self):
        """Owner, 20 Nov 2026: the whole lane list at once; lanes of one track are not fixed at the same time."""
        from tessallite_bot import routines

        repo, _ = git_origin(self.tmp)
        _git("checkout", "-B", "loop-integration", "main", cwd=repo)
        _git("push", "origin", "loop-integration", cwd=repo)
        real = self.coordinator.config.repository("default")
        repository = SimpleNamespace(name=real.name, protected_branches=("main",), base_branch="main", instructions="", owner_documents=())
        sent = []
        db = self.coordinator.db

        def task_of(branch):
            return next(t for t in change_requests._change_tasks(self.coordinator, "default") if t["branch"] == branch)

        def tip(branch):
            _git("fetch", "origin", cwd=repo)
            return loop_git.remote_sha(str(repo), branch)

        def start_plan(coordinator, project, text, job):
            """Records the plan's job as the coordinator does: QUEUED until the dispatcher runs it."""
            sent.append(job)
            plan = f"P-{len(sent)}"
            db.execute("INSERT INTO plans (id, revision, raw_plan_path, state, created_utc) "
                       "VALUES (?, 1, 'x', 'RUNNING', 'now')", (plan,))
            db.execute("INSERT INTO jobs (id, plan_id, machine, agent, branch, mode, depends_on_json, state, operator) "
                       "VALUES (?, ?, 'localtest', 'fakeagent', ?, 'code', '[]', 'QUEUED', ?)",
                       (f"{plan}:J1", plan, job["branch"], job["operator"]))
            return plan

        with mock.patch.object(type(self.coordinator.config), "repository", lambda _self, name: repository), \
                mock.patch.object(loop_git, "local_checkout", lambda config, project: str(repo)), \
                mock.patch.object(loop_adapters, "_start_plan", start_plan):
            # a lane started by hand before the queue: listed with its track, it holds that track
            change_requests.start(self.coordinator, "default", "Lane one", branch="lane/a1", routine="loop")
            queued = change_requests.queue(self.coordinator, "default", [
                {"branch": "lane/a1", "change": "Lane one", "track": "A"},
                {"branch": "lane/a2", "change": "Lane two", "track": "A"},
                {"branch": "lane/b1", "change": "Lane three", "track": "B"},
                {"branch": "lane/c1", "change": "Lane four", "track": "C"},
            ], routine="loop")
            self.assertEqual((queued["queued"], queued["attached"], queued["cap"]),
                             (["lane/a2", "lane/b1", "lane/c1"], ["lane/a1"], 2))   # two fixer Bots

            # cap 2 with lane/a1 being made: one more starts; track A is held, so track B
            self.assertEqual(change_requests.advance(self.coordinator), 1)
            self.assertEqual([task_of(b)["state"] for b in ("lane/a2", "lane/b1", "lane/c1")],
                             ["QUEUED", "RUNNING", "QUEUED"])
            self.assertEqual(change_requests.advance(self.coordinator), 0)      # the cap is reached

            # lane/a1 is pushed and under review: it still holds track A, but no place under the cap
            # (owner, 6 Dec 2026: "Option A", the cap counts lanes being made or fixed), so lane/c1
            # starts on track C
            first = task_of("lane/a1")
            task_ledger.change(db, first["id"], state="COMPLETED", outcome="pushed", completion="Pushed",
                               evidence={"plan": "P-1"})
            db.execute("UPDATE jobs SET state = 'DONE' WHERE id = 'P-1:J1'")
            run = scenario_runs.enqueue(self.coordinator, "loop", "default", "lane/a1", sha="a" * 40)
            db.commit()
            self.assertEqual(change_requests.advance(self.coordinator), 1)
            self.assertEqual([task_of(b)["state"] for b in ("lane/a2", "lane/c1")], ["QUEUED", "RUNNING"])
            self.assertEqual(change_requests.advance(self.coordinator), 0)      # lane/b1 and lane/c1 are being made
            # lane/b1 is pushed and under review: its place is free again
            task_ledger.change(db, task_of("lane/b1")["id"], state="COMPLETED", outcome="pushed", completion="Pushed",
                               evidence={"plan": "P-2"})
            db.execute("UPDATE jobs SET state = 'DONE' WHERE id = 'P-2:J1'")
            db.commit()
            # lane/a1 converges and waits for its merge (Q12, owner 21 Nov 2026); integration moved on
            db.execute("UPDATE scenario_runs SET event = 'merge' WHERE id = ?", (run["id"],))
            db.commit()
            (repo / "merged.txt").write_text("lane one\n")
            _git("add", ".", cwd=repo)
            _git("commit", "-m", "merge lane one", cwd=repo)
            _git("push", "origin", "HEAD:loop-integration", cwd=repo)

            routines.switch(self.coordinator, "loop", False)
            db.commit()
            self.assertEqual(change_requests.advance(self.coordinator), 0)      # switched off: nothing starts
            routines.switch(self.coordinator, "loop", True)
            db.commit()

            # track A is free once lane/a1 converged: its next lane starts from integration as it
            # is now, while lane/a1 waits for its merge
            self.assertEqual(change_requests.advance(self.coordinator), 1)
            self.assertEqual(task_of("lane/a2")["state"], "RUNNING")
            # (each lane's first commit is its scope file: compare the commit it was made from)
            self.assertEqual(_git("rev-parse", f"{tip('lane/a2')}^", cwd=repo), tip("loop-integration"))
            self.assertNotEqual(_git("rev-parse", f"{tip('lane/b1')}^", cwd=repo), tip("loop-integration"))
        self.assertEqual([job["branch"] for job in sent], ["lane/a1", "lane/b1", "lane/c1", "lane/a2"])
        # a fixer whose job still waits to start is taken: lanes started together go to different Bots
        first, second, third = (job["operator"] for job in sent[:3])
        self.assertNotEqual(first, second)
        self.assertEqual(third, first)       # lane/a1's Bot finished; lane/b1's is still on its job

    def test_a_queued_change_needing_a_machine_capability_goes_to_a_fixer_on_such_a_machine(self):
        """11 Dec 2026: lane D01's Excel checks went to a machine without the Windows link key."""
        import dataclasses

        config = self.coordinator.config
        self.assertEqual(change_requests._fixers(self.coordinator, "default", ("windows-excel",)), [])
        excel = dataclasses.replace(config.machines["localtest"], capabilities=("windows-excel",))
        self.coordinator.config = dataclasses.replace(config, machines={**config.machines, "localtest": excel})
        self.assertEqual(change_requests._fixers(self.coordinator, "default", ("windows-excel",)),
                         change_requests._fixers(self.coordinator, "default"))
        change_requests.queue(self.coordinator, "default", [
            {"branch": "lane/d1", "change": "Run the Excel checks", "requires": ["windows-excel"]}], routine="loop")
        task = next(t for t in change_requests._change_tasks(self.coordinator, "default") if t["branch"] == "lane/d1")
        self.assertEqual(task["context"]["queue"]["requires"], ["windows-excel"])

        repo, _ = git_origin(self.tmp)
        _git("checkout", "-B", "loop-integration", "main", cwd=repo)
        _git("push", "origin", "loop-integration", cwd=repo)
        asked = []

        def bot(coordinator, project, requires=()):
            asked.append(tuple(requires))
            raise ConfigError("stop here")

        with mock.patch.object(loop_git, "local_checkout", lambda config, project: str(repo)), \
                mock.patch.object(change_requests, "_bot", bot), self.assertRaises(ConfigError):
            change_requests.start(self.coordinator, "default", "Run the Excel checks", branch="lane/d1",
                                  routine="loop", task_id=task["id"])
        self.assertEqual(asked, [("windows-excel",)], "the fixer is chosen among machines with the capability")

    def test_a_queued_lane_stopped_by_a_provider_limit_starts_again_once_the_limit_ends(self):
        """24 Nov 2026: 33 lanes failed on the Codex usage limit, were never started again and held
        their tracks; the owner reset the limit and nothing ran."""
        from tessallite_bot import conversation, harness_limits

        repo, _ = git_origin(self.tmp)
        _git("checkout", "-B", "loop-integration", "main", cwd=repo)
        _git("push", "origin", "loop-integration", cwd=repo)
        real = self.coordinator.config.repository("default")
        repository = SimpleNamespace(name=real.name, protected_branches=("main",), base_branch="main", instructions="", owner_documents=())
        db, config, sent, results = self.coordinator.db, self.coordinator.config, [], {}

        def start_plan(coordinator, project, text, job):
            sent.append(job)
            return f"P-{len(sent)}"

        def plan_of(plan_id):
            job = sent[int(plan_id.split("-")[1]) - 1]
            machine = config.operators[job["operator"]].machine
            return SimpleNamespace(id=plan_id, state="FAILED", jobs=[SimpleNamespace(
                id=f"{plan_id}:J1", short_id="J1", machine=machine, agent=job["agent"], plan_id=plan_id)])

        def task_of(branch):
            return next(t for t in change_requests._change_tasks(self.coordinator, "default") if t["branch"] == branch)

        def tip(branch):
            _git("fetch", "origin", cwd=repo)
            return loop_git.remote_sha(str(repo), branch)

        def chief_said():
            return [e["text"] for e in conversation.entries(db, "default") if e["kind"] == "chief"][-1]

        limit = "ERROR: You've hit your usage limit. Upgrade to Pro or try again at Nov 30th, 2099 4:13 AM."
        with mock.patch.object(type(config), "repository", lambda _self, name: repository), \
                mock.patch.object(loop_git, "local_checkout", lambda config, project: str(repo)), \
                mock.patch.object(loop_adapters, "_start_plan", start_plan), \
                mock.patch.object(self.coordinator, "plan", plan_of), \
                mock.patch.object(self.coordinator, "job_result", lambda job: results[job.plan_id]):
            change_requests.queue(self.coordinator, "default", [
                {"branch": "lane/a1", "change": "Lane one", "track": "A"},
                {"branch": "lane/a2", "change": "Lane two", "track": "A"}], routine="loop")
            self.assertEqual(change_requests.advance(self.coordinator), 1)
            first_branch_tip = tip("lane/a1")
            results["P-1"] = {"error": "agent exited with code 1",
                              "commands": [{"argv": ["<agent>"], "output": f"working\n{limit}\n149,813"}]}
            self.assertEqual(change_requests.follow(self.coordinator), 1)

            # back in the queue with its place and track; the harness waits out the limit
            task = task_of("lane/a1")
            self.assertEqual((task["state"], task["context"]["queue"]["track"]), ("QUEUED", "A"))
            self.assertIn("provider limit", chief_said())
            job = sent[0]
            self.assertIsNotNone(harness_limits.limited(config, config.operators[job["operator"]].machine, job["agent"]))
            self.assertEqual(change_requests.advance(self.coordinator), 0)   # no lane burns through the limit

            # the limit ends and integration has moved on: the lane starts again, before lane/a2,
            # on a branch made again from integration as it is now
            harness_limits._file(config).unlink()
            (repo / "merged.txt").write_text("later work\n")
            _git("add", ".", cwd=repo)
            _git("commit", "-m", "later work", cwd=repo)
            _git("push", "origin", "HEAD:loop-integration", cwd=repo)
            self.assertEqual(change_requests.advance(self.coordinator), 1)
            self.assertEqual([task_of(b)["state"] for b in ("lane/a1", "lane/a2")], ["RUNNING", "QUEUED"])
            self.assertNotEqual(tip("lane/a1"), first_branch_tip)
            self.assertEqual(_git("rev-parse", f"{tip('lane/a1')}^", cwd=repo), tip("loop-integration"))

            # a fault that is not a provider limit (owner, 14 Dec 2026: "make the lanes in the
            # initial queue persistent, either gets into the loop or explicitly removed"; 56 lanes
            # had been set FAILED and were never tried again): the lane is queued again and starts
            # after a wait; its track waits with it
            results["P-2"] = {"error": "agent exited with code 1",
                              "commands": [{"argv": ["<agent>"], "output": "tests failed"}]}
            self.assertEqual(change_requests.follow(self.coordinator), 1)
            task = task_of("lane/a1")
            self.assertEqual((task["state"], task["context"]["queue"]["start_faults"]), ("QUEUED", 1))
            self.assertIn("queued again and starts after", chief_said())
            self.assertEqual(change_requests.advance(self.coordinator), 0)   # it waits, lane/a2 behind it
            self.assertEqual(task_of("lane/a2")["state"], "QUEUED")
            task_ledger.set_context(db, task["id"], {**task["context"], "queue": {
                **task["context"]["queue"], "retry_after": "2000-01-01T00:00:00+00:00"}})
            db.commit()
            self.assertEqual(change_requests.advance(self.coordinator), 1)
            self.assertEqual([task_of(b)["state"] for b in ("lane/a1", "lane/a2")], ["RUNNING", "QUEUED"])

            # the fault again, at the limit (two here): the lane waits for the owner on a card and
            # holds only its track; "Try again" queues it at its place with its faults cleared
            real = loop_adapters.settings()
            two = {**real, "lane_queue": {**real["lane_queue"], "start_faults_max": 2}}
            results["P-3"] = results["P-2"]
            with mock.patch.object(loop_adapters, "settings", lambda: two), \
                    mock.patch.object(loop_questions, "plain_card", lambda *a, **k: None):
                self.assertEqual(change_requests.follow(self.coordinator), 1)
            self.assertEqual(task_of("lane/a1")["state"], "BLOCKED")
            card = [e for e in conversation.entries(db, "default") if e["kind"] == "decision"][-1]
            self.assertIn("agent exited with code 1", card["text"])
            self.assertEqual([o["action"]["type"] for o in card["decision"]["options"]], ["retry_lane", "lane_to_end"])
            chief_actions.carry_out(self.coordinator, "default", card["decision"]["options"][0]["action"])
            task = task_of("lane/a1")
            self.assertEqual(task["state"], "QUEUED")
            self.assertNotIn("start_faults", task["context"]["queue"])
            self.assertTrue(conversation.get(db, card["id"])["decision"]["resolved"])
            self.assertEqual(change_requests.advance(self.coordinator), 1)
            self.assertEqual(task_of("lane/a1")["state"], "RUNNING")

            # a lane is never dropped (owner, 22 Dec 2026): it goes behind every queued lane, also from
            # the button of a card posted before; a lane being made stays
            with self.assertRaises(ConfigError):
                change_requests.lane_to_end(self.coordinator, "default", "lane/a1")
            for kind in ("lane_to_end", "remove_lane"):
                chief_actions.carry_out(self.coordinator, "default", {"type": kind, "branch": "lane/a2"})
                moved = task_of("lane/a2")
                self.assertEqual(moved["state"], "QUEUED")
                self.assertEqual(moved["context"]["queue"]["order"], max(
                    t["context"]["queue"]["order"] for t in change_requests._change_tasks(self.coordinator, "default")
                    if t["context"].get("queue")))

            # a lane that cannot start is queued again after a wait too (it was BLOCKED for good)
            change_requests.queue(self.coordinator, "default", [
                {"branch": "lane/b1", "change": "Lane three", "track": "B"}], routine="loop")
            with mock.patch.object(change_requests, "start", side_effect=ConfigError("no fixer Bot can work on it")):
                self.assertEqual(change_requests.advance(self.coordinator), 0)
            task = task_of("lane/b1")
            self.assertEqual((task["state"], task["context"]["queue"]["start_faults"]), ("QUEUED", 1))
            self.assertIn("it could not start: no fixer Bot can work on it", task["progress"])
        self.assertEqual([j["branch"] for j in sent], ["lane/a1"] * 4)

    def test_a_failed_lane_holds_back_its_track_not_the_next_stage_and_goes_on_from_its_own_branch(self):
        """Owner, 10 Dec 2026 ("Open stage, retry 8 later"): eight failed or blocked lanes of the
        first stage held 172 queued lanes for two days; and lane/X55, queued again after a provider
        limit, stayed blocked on "branch already exists" because its branch held its first commit."""
        repo, _ = git_origin(self.tmp)
        _git("checkout", "-B", "loop-integration", "main", cwd=repo)
        _git("push", "origin", "loop-integration", cwd=repo)
        real = self.coordinator.config.repository("default")
        repository = SimpleNamespace(name=real.name, protected_branches=("main",), base_branch="main", instructions="", owner_documents=())
        db, config, sent, results = self.coordinator.db, self.coordinator.config, [], {}

        def start_plan(coordinator, project, text, job):
            sent.append(job)
            return f"P-{len(sent)}"

        def plan_of(plan_id):
            job = sent[int(plan_id.split("-")[1]) - 1]
            return SimpleNamespace(id=plan_id, state="FAILED", jobs=[SimpleNamespace(
                id=f"{plan_id}:J1", short_id="J1", machine=config.operators[job["operator"]].machine,
                agent=job["agent"], plan_id=plan_id)])

        def task_of(branch):
            return [t for t in change_requests._change_tasks(self.coordinator, "default") if t["branch"] == branch][-1]

        def tip(branch):
            _git("fetch", "origin", cwd=repo)
            return loop_git.remote_sha(str(repo), branch)

        with mock.patch.object(type(config), "repository", lambda _self, name: repository), \
                mock.patch.object(loop_git, "local_checkout", lambda config, project: str(repo)), \
                mock.patch.object(loop_adapters, "_start_plan", start_plan), \
                mock.patch.object(self.coordinator, "plan", plan_of), \
                mock.patch.object(self.coordinator, "job_result", lambda job: results[job.plan_id]):
            change_requests.queue(self.coordinator, "default", [
                {"branch": "lane/a1", "change": "Lane one", "track": "A"},
                {"branch": "lane/a2", "change": "Lane two", "track": "A"},
                {"branch": "lane/b1", "change": "Lane three", "track": "B"},
                {"branch": "lane/m1", "change": "Next stage", "track": "M", "after_queue": True}], routine="loop")
            self.assertEqual(change_requests.advance(self.coordinator), 2)   # lane/a1 and lane/b1

            # lane/b1 is pushed and its run waits for the owner's answer; lane/a1's attempt fails
            task_ledger.change(db, task_of("lane/b1")["id"], state="COMPLETED", outcome="pushed",
                               completion="Pushed", evidence={"plan": "P-2"})
            paused = scenario_runs.enqueue(self.coordinator, "loop", "default", "lane/b1", sha="b" * 40)
            db.execute("UPDATE scenario_runs SET state = 'PAUSED' WHERE id = ?", (paused["id"],))
            db.commit()
            # lane/a1's fixer stops to ask the owner: the lane waits on a card (14 Dec 2026), it is
            # not dropped from the queue
            results["P-1"] = {"agent_message": "STEP apply changes: stopped - two compatibility checks fail; "
                                               "should the old report layout stay? I recommend keeping it."}
            with mock.patch.object(loop_questions, "plain_card", lambda *a, **k: None):
                self.assertEqual(change_requests.follow(self.coordinator), 1)
            self.assertEqual(task_of("lane/a1")["state"], "BLOCKED")

            # the next stage starts: lane/a1 stopped, lane/a2 waits behind it on track A and
            # lane/b1 waits for the owner; none of them is work under way
            self.assertEqual(change_requests.advance(self.coordinator), 1)
            self.assertEqual([task_of(b)["state"] for b in ("lane/a2", "lane/m1")], ["QUEUED", "RUNNING"])

            # the failed attempt left a commit on lane/a1: queued again, the lane goes on from its
            # own branch instead of stopping on "branch already exists"
            _git("checkout", "-B", "attempt", "origin/lane/a1", cwd=repo)
            (repo / "attempt.txt").write_text("first attempt\n")
            _git("add", ".", cwd=repo)
            _git("commit", "-m", "first attempt", cwd=repo)
            _git("push", "origin", "HEAD:lane/a1", cwd=repo)
            _git("checkout", "loop-integration", cwd=repo)
            worked = tip("lane/a1")
            change_requests.queue(self.coordinator, "default", [
                {"branch": "lane/a1", "change": "Lane one", "track": "A"}], routine="loop")
            self.assertEqual(change_requests.advance(self.coordinator), 1)
            self.assertEqual(task_of("lane/a1")["state"], "RUNNING")
            self.assertEqual(tip("lane/a1"), worked)   # its branch kept, not made again
        self.assertEqual([j["branch"] for j in sent], ["lane/a1", "lane/b1", "lane/m1", "lane/a1"])
        self.assertIn("going on with the change on branch lane/a1", sent[-1]["instructions"])
        self.assertIn("queued again after an earlier attempt", sent[-1]["instructions"])

    def test_a_stopped_lanes_unfinished_work_is_pushed_and_the_lane_goes_on_from_the_owners_card(self):
        """Owner, 14 Dec 2026: "push all finished part and make it a in instruction that the chief of
        staff will push the lane tree of work if the lane fail if the tree contain unfinished work
        with comment on what happened"; lane M02-06 stopped half done for a decision and its 32
        changed files stayed on the fixer's machine."""
        repo, _ = git_origin(self.tmp)
        _git("checkout", "-B", "loop-integration", "main", cwd=repo)
        _git("push", "origin", "loop-integration", cwd=repo)
        real = self.coordinator.config.repository("default")
        repository = SimpleNamespace(name=real.name, protected_branches=("main",), base_branch="main", instructions="", owner_documents=())
        db, config, sent, results = self.coordinator.db, self.coordinator.config, [], {}

        def start_plan(coordinator, project, text, job):
            sent.append(job)
            return f"P-{len(sent)}"

        def plan_of(plan_id):
            job = sent[int(plan_id.split("-")[1]) - 1]
            return SimpleNamespace(id=plan_id, state="DONE", jobs=[SimpleNamespace(
                id=f"{plan_id}:J1", short_id="J1", machine=config.operators[job["operator"]].machine,
                agent=job["agent"], plan_id=plan_id)])

        def task_of(branch):
            return [t for t in change_requests._change_tasks(self.coordinator, "default") if t["branch"] == branch][-1]

        def tip(branch):
            _git("fetch", "origin", cwd=repo)
            return loop_git.remote_sha(str(repo), branch)

        decisions = loop_adapters.decisions_path()
        with mock.patch.object(type(config), "repository", lambda _self, name: repository), \
                mock.patch.object(loop_git, "local_checkout", lambda config, project: str(repo)), \
                mock.patch.object(loop_adapters, "_start_plan", start_plan), \
                mock.patch.object(self.coordinator, "plan", plan_of), \
                mock.patch.object(self.coordinator, "job_result", lambda job: results[job.plan_id]), \
                mock.patch.object(loop_questions, "plain_card", lambda *a, **k: None):
            change_requests.queue(self.coordinator, "default", [
                {"branch": "lane/a1", "change": "Lane one", "track": "A"},
                {"branch": "lane/a2", "change": "Lane two", "track": "A"}], routine="loop")
            self.assertEqual(change_requests.advance(self.coordinator), 1)
            start_sha = tip("lane/a1")

            # the job saved its work from the commit it started on: half a change and the decisions file
            _git("checkout", "--detach", start_sha, cwd=repo)
            (repo / "layout.txt").write_text("half of the new layout\n")
            (repo / decisions).parent.mkdir(parents=True, exist_ok=True)
            (repo / decisions).write_text("decisions\n")
            _git("add", ".", cwd=repo)
            job_dir = self.coordinator.plan_dir("P-1") / "J1"
            job_dir.mkdir(parents=True, exist_ok=True)
            (job_dir / "wip.patch").write_text(_git("diff", "--cached", "--binary", start_sha, cwd=repo) + "\n")
            _git("reset", "--hard", start_sha, cwd=repo)
            _git("checkout", "loop-integration", cwd=repo)
            question = ("STEP apply changes: stopped - the new layout breaks two saved reports. "
                        "Should the old layout stay? I recommend keeping it for one release.")
            results["P-1"] = {"end_sha": start_sha, "agent_message": question,
                              "wip": {"patch": "wip.patch", "base_sha": start_sha, "files": ["layout.txt", decisions]}}
            self.assertEqual(change_requests.follow(self.coordinator), 1)

            # the Chief of Staff pushed it on the commit the job started from, saying what happened
            pushed = tip("lane/a1")
            self.assertEqual(_git("rev-parse", f"{pushed}^", cwd=repo), start_sha)
            self.assertEqual(sorted(_git("diff", "--name-only", start_sha, pushed, cwd=repo).split()),
                             sorted(["layout.txt", decisions]))
            said = _git("log", "-1", "--format=%B", pushed, cwd=repo)
            self.assertIn("unfinished work pushed by the Chief of Staff", said)
            self.assertIn("Should the old layout stay?", said)
            self.assertEqual(_git("status", "--porcelain", cwd=repo), "")   # checkout untouched

            # the lane waits on the owner's card, holding its track
            self.assertEqual(task_of("lane/a1")["state"], "BLOCKED")
            card = [e for e in conversation.entries(db, "default") if e["kind"] == "decision"][-1]
            self.assertIn("Should the old layout stay?", card["text"])
            self.assertIn(pushed[:9], card["text"])
            self.assertEqual([o["action"]["type"] for o in card["decision"]["options"]],
                             ["continue_change", "lane_to_end"])
            self.assertEqual(change_requests.advance(self.coordinator), 0)   # lane/a2 waits behind it

            # "Go on as the fixer recommends": the lane goes on from its branch and the pushed work
            chief_actions.carry_out(self.coordinator, "default", card["decision"]["options"][0]["action"])
        self.assertEqual(task_of("lane/a1")["state"], "RUNNING")
        self.assertEqual([j["branch"] for j in sent], ["lane/a1", "lane/a1"])
        self.assertIn("as you recommended at the end of your last attempt", sent[-1]["instructions"])
        self.assertEqual(tip("lane/a1"), pushed)
        self.assertTrue(conversation.get(db, card["id"])["decision"]["resolved"])

    def test_a_looping_lane_goes_to_the_end_of_its_queue_group_marked_and_comes_back_on_its_turn(self):
        """Owner, 3 Dec 2026: X08, X19, X01 and X02 went round fix and review for ten hours and
        held every place under the cap, so the lanes queued first never started; looping lanes go
        to the end of the CRITICAL/HIGH queue, with a marker."""
        from tessallite_bot import loop_yield

        db, started = self.coordinator.db, []

        def start(coordinator, project, change, *, branch=None, routine=None, task_id=None):
            started.append(branch)
            task_ledger.change(db, task_id, state="RUNNING", actor="test")
            return {"bot": "Bot", "branch": branch, "source": "loop-integration"}

        def task_of(branch):
            return [t for t in change_requests._change_tasks(self.coordinator, "default") if t["branch"] == branch][-1]

        change_requests.queue(self.coordinator, "default", [
            {"branch": "lane/m1", "change": "Medium lane", "track": "M"}], routine="loop")
        change_requests.queue(self.coordinator, "default", [
            {"branch": f"lane/x{n}", "change": f"High lane {n}", "track": f"X{n}", "front": True} for n in (1, 2, 3)
        ], routine="loop")
        # lane/x1 was made and goes round fix and review; lane/x2 is being made: both places are taken
        task_ledger.change(db, task_of("lane/x1")["id"], state="COMPLETED", outcome="pushed", completion="Pushed", evidence={"plan": "P"}, actor="test")
        task_ledger.change(db, task_of("lane/x2")["id"], state="RUNNING", actor="test")
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "lane/x1", sha="a" * 40)
        db.execute("UPDATE scenario_runs SET event = 'fix' WHERE id = ?", (run["id"],))
        reports = []
        for n, body in enumerate(("- [CRITICAL] F1: a.py:1 - Hidden fields leak. More.\n"
                                  "- [HIGH] F2: b.py:2 - Workers are not reaped. More.\n",
                                  "- [HIGH] F2: b.py:2 - Workers are not reaped. More.\n")):
            reports.append(self.tmp / f"review{n}.md")
            reports[-1].write_text(body)

        def history(utc, outcome, next_event, evidence):
            db.execute("INSERT INTO scenario_history (run_id, utc, event, tool, outcome, next_event, evidence_json) "
                       "VALUES (?, ?, 'x', 'x', ?, ?, ?)", (run["id"], utc, outcome, next_event, json.dumps(evidence)))

        history("2026-12-03T09:00", "reported", "assess", {"counts": {"CRITICAL": 1, "HIGH": 1}, "report": str(reports[0])})
        for n in range(5):
            history(f"2026-12-03T1{n}:00", "needs_fix", "fix", {"decision": "needs_fix", "note": f"Reap the workers, try {n}"})
            history(f"2026-12-03T1{n}:30", "pushed", "queued", {"bot": "Hadeya", "pushed_sha": f"{n}" * 40})
        history("2026-12-03T16:00", "reported", "assess", {"counts": {"HIGH": 1}, "report": str(reports[1])})
        db.commit()

        with mock.patch.object(change_requests, "start", start):
            self.assertEqual(change_requests.advance(self.coordinator), 1)
            self.assertEqual(started, ["lane/x3"])   # lane/x1 gave up its place
            context = scenario_runs.get(self.coordinator, run["id"])["context"]
            self.assertEqual((context["behind_queue"]["rounds"], context["behind_queue"]["marker"]), (5, "looping"))
            # it carries its history (owner, 3 Dec 2026): what worked, what was tried, what failed, and an alert
            told = context["yield_history"]
            self.assertIn("exceeded the maximum review rounds: 5 fix rounds", told)
            self.assertIn("F1 [CRITICAL] closed after review 1: a.py:1 - Hidden fields leak.", told)
            self.assertIn("F2 [HIGH] in 2 of 2 reviews: b.py:2 - Workers are not reaped.", told)
            self.assertIn("Reap the workers, try 4", told)
            self.assertIn("Hadeya pushed 4444444444", told)
            self.assertIn(told, loop_adapters._render("fix_yield_history", history=told))
            alerts = [e["text"] for e in conversation.entries(db, "default")
                      if e["kind"] == "chief" and e["text"].startswith("**Alert: lane/x1 exceeded the maximum review rounds**")]
            self.assertEqual(len(alerts), 1)
            alert = alerts[0]
            self.assertIn("What failed", alert)
            self.assertFalse(LoopDriver(self.coordinator)._acceptor("fixer_bot")(
                {"run_id": run["id"], "project": "default", "scenario": "loop", "branch": "lane/x1", "event": "fix"}))
            item = task_of("lane/x1")
            orders = {b: task_of(b)["context"]["queue"]["order"] for b in ("lane/x3", "lane/m1")}
            self.assertEqual((item["state"], item["context"]["queue"]["marker"]), ("QUEUED", "looping"))
            self.assertTrue(orders["lane/x3"] < item["context"]["queue"]["order"] < orders["lane/m1"])

            # the high lanes finish their making: lane/x1's turn comes before the medium lane
            for branch in ("lane/x2", "lane/x3"):
                task_ledger.change(db, task_of(branch)["id"], state="COMPLETED", outcome="pushed", completion="Pushed", evidence={"plan": "P"}, actor="test")
            db.commit()
            self.assertEqual(change_requests.advance(self.coordinator), 2)
            self.assertEqual(started, ["lane/x3", "lane/m1"])
            context = scenario_runs.get(self.coordinator, run["id"])["context"]
            self.assertNotIn("behind_queue", context)
            self.assertEqual((task_of("lane/x1")["state"], task_of("lane/x1")["outcome"]), ("COMPLETED", "resumed"))
            # its rounds count again from its return: it is not set aside at once
            lanes = [t for t in change_requests._change_tasks(self.coordinator, "default")]
            self.assertEqual(loop_yield.set_aside(self.coordinator, self.coordinator.config.scenarios["loop"],
                                                  "default", lanes, change_requests._stage), [])
            # sent to the end by the owner's choice (22 Dec 2026): it waits behind the queue, not dropped
            self.assertTrue(change_requests.run_to_end(self.coordinator, scenario_runs.get(self.coordinator, run["id"])))
            context = scenario_runs.get(self.coordinator, run["id"])["context"]
            self.assertEqual(context["behind_queue"]["marker"], "moved to the end")
            self.assertEqual(task_of("lane/x1")["state"], "QUEUED")

    def test_only_lanes_being_made_or_fixed_hold_a_place_under_the_cap(self):
        # 3 Dec 2026: X13 and X22 waited for the owner's answer at the merge and held two places
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "lane/waits", sha="b" * 40)
        self.coordinator.db.execute("UPDATE scenario_runs SET event = 'merge', state = 'PAUSED' WHERE id = ?", (run["id"],))
        self.coordinator.db.commit()
        self.assertIn("lane/waits", scenario_runs.converged_subjects(self.coordinator, "loop", "default"))
        # 5 Dec 2026: X32 waited for the owner's answer at its assessment and held a place too
        asks = scenario_runs.enqueue(self.coordinator, "loop", "default", "lane/asks", sha="c" * 40)
        self.coordinator.db.execute("UPDATE scenario_runs SET event = 'assess', state = 'PAUSED' WHERE id = ?", (asks["id"],))
        self.coordinator.db.commit()
        scenario = self.coordinator.config.scenarios["loop"]
        cap = change_requests._cap(self.coordinator, scenario, "default")
        # 6 Dec 2026 (owner: "Option A"): a lane waiting for its review takes no fixer either; a
        # lane waiting at its fix step does
        scenario_runs.enqueue(self.coordinator, "loop", "default", "lane/reviewed", sha="d" * 40)
        converged = scenario_runs.converged_subjects(self.coordinator, "loop", "default")
        self.assertEqual(change_requests._room(self.coordinator, scenario, "default", converged, set()), cap)
        fixed = scenario_runs.enqueue(self.coordinator, "loop", "default", "lane/fixed", sha="e" * 40)
        self.coordinator.db.execute("UPDATE scenario_runs SET event = 'fix' WHERE id = ?", (fixed["id"],))
        self.coordinator.db.commit()
        self.assertEqual(change_requests._room(self.coordinator, scenario, "default", converged, {"lane/made"}), cap - 2)

    def test_a_front_item_starts_before_every_waiting_item_in_the_open_stage(self):
        # lanes for open CRITICAL/HIGH records no lane owned go first (owner, 2 Dec 2026)
        change_requests.queue(self.coordinator, "default", [
            {"branch": "lane/p1", "change": "Planned one", "track": "A"},
            {"branch": "lane/p2", "change": "Planned two", "track": "B"},
            {"branch": "lane/later", "change": "Next stage", "track": "C", "after_queue": True},
        ], routine="loop")
        change_requests.queue(self.coordinator, "default", [
            {"branch": "lane/urgent", "change": "Fix the dropped records", "track": "U", "front": True},
        ], routine="loop")
        facts = {t["branch"]: t["context"]["queue"] for t in change_requests._change_tasks(self.coordinator, "default")}
        waiting = sorted(facts, key=lambda b: (facts[b]["stage"], facts[b]["order"]))
        self.assertEqual(waiting, ["lane/urgent", "lane/p1", "lane/p2", "lane/later"])
        self.assertEqual(facts["lane/urgent"]["stage"], facts["lane/p1"]["stage"])   # the open stage, not the last

    def test_a_full_review_queued_after_the_queue_waits_for_every_merge_and_the_next_stage_waits_for_it(self):
        """Owner, 27 Nov 2026: "queue a task for full review of integration-work at the end of the
        current loop, and add phase 3 to the queue to run after it"."""
        repo, _ = git_origin(self.tmp)
        _git("checkout", "-B", "loop-integration", "main", cwd=repo)
        (repo / "lane-one.txt").write_text("lane one\n")
        _git("add", ".", cwd=repo)
        _git("commit", "-m", "merge lane one", cwd=repo)
        _git("push", "origin", "HEAD:loop-integration", cwd=repo)
        fork = _git("rev-parse", "main", cwd=repo)
        real = self.coordinator.config.repository("default")
        repository = SimpleNamespace(name=real.name, protected_branches=("main",), base_branch="main",
                                     instructions="", review_by="diff", remote_url=None, owner_documents=(),
                                     issue_hub_project="")
        db, sent = self.coordinator.db, []

        def start_plan(coordinator, project, text, job):
            sent.append(job)
            return f"P-{len(sent)}"

        def task_of(branch):
            return [t for t in change_requests._change_tasks(self.coordinator, "default") if t["branch"] == branch][-1]

        def merged(branch):   # its change pushed and its run DONE
            task_ledger.change(db, task_of(branch)["id"], state="COMPLETED", outcome="pushed", completion="Pushed",
                               evidence={"plan": "P-x"})
            run = scenario_runs.enqueue(self.coordinator, "loop", "default", branch, sha="a" * 40)
            db.execute("UPDATE scenario_runs SET state = 'DONE' WHERE id = ?", (run["id"],))
            db.commit()

        with mock.patch.object(type(self.coordinator.config), "repository", lambda _self, name: repository), \
                mock.patch.object(loop_git, "local_checkout", lambda config, project: str(repo)), \
                mock.patch.object(loop_adapters, "_start_plan", start_plan):
            change_requests.queue(self.coordinator, "default", [
                {"branch": "lane/a1", "change": "Lane one", "track": "A"},
                {"branch": "lane/b1", "change": "Lane two", "track": "B"}], routine="loop")
            with self.assertRaises(ConfigError):   # a review item reviews only the integration branch
                change_requests.queue(self.coordinator, "default", [
                    {"branch": "lane/a1", "kind": "review", "change": "", "after_queue": True}], routine="loop")
            change_requests.queue(self.coordinator, "default", [
                {"branch": "loop-integration", "kind": "review", "change": "security first", "after_queue": True},
                {"branch": "lane/m1", "change": "Phase 3 lane one", "track": "M", "after_queue": True},
                {"branch": "lane/m2", "change": "Phase 3 lane two", "track": "N"}], routine="loop")

            # the first stage starts; the review and the next stage wait
            self.assertEqual(change_requests.advance(self.coordinator), 2)
            self.assertEqual([j["branch"] for j in sent], ["lane/a1", "lane/b1"])
            merged("lane/a1")
            self.assertEqual(change_requests.advance(self.coordinator), 0)   # lane/b1 is not merged yet
            self.assertEqual(task_of("loop-integration")["state"], "QUEUED")

            # every lane merged, but the integration branch's own review of the merge runs first
            merged("lane/b1")
            busy = scenario_runs.enqueue(self.coordinator, "loop", "default", "loop-integration",
                                         sha=_git("rev-parse", "HEAD", cwd=repo), start_event="integration_review")
            self.assertEqual(change_requests.advance(self.coordinator), 0)
            db.execute("UPDATE scenario_runs SET state = 'DONE' WHERE id = ?", (busy["id"],))
            db.commit()
            # trusted since the merge: an ordinary review would start there, the full one from main
            scenario_runs.set_trust(self.coordinator, "loop", "default", "loop-integration", trusted=True,
                                    sha=_git("rev-parse", "HEAD", cwd=repo), reason="merge review passed")
            (repo / "lane-two.txt").write_text("lane two\n")
            _git("add", ".", cwd=repo)
            _git("commit", "-m", "merge lane two", cwd=repo)
            _git("push", "origin", "HEAD:loop-integration", cwd=repo)

            self.assertEqual(change_requests.advance(self.coordinator), 1)
            review = task_of("loop-integration")
            run = scenario_runs.get(self.coordinator, review["context"]["review_run"])
            self.assertEqual((review["state"], run["event"], run["context"]["full_review"]),
                             ("RUNNING", "integration_review", True))
            self.assertEqual(len(sent), 2)   # no Bot took the review
            self.assertEqual([task_of(b)["state"] for b in ("lane/m1", "lane/m2")], ["QUEUED", "QUEUED"])

            began = loop_adapters.start_review(self.coordinator, {
                "project": "default", "branch": "loop-integration", "scenario": "loop", "task": "Review",
                "tool": "review", "run_id": run["id"], "context": run["context"]})[1]
            self.assertEqual(began["base_sha"], fork)   # the whole branch since it left main
            self.assertIn("full review of the integration branch", sent[-1]["instructions"])
            self.assertIn("security first", sent[-1]["instructions"])

            # the review run ends trusted: the item closes and the next stage starts
            db.execute("UPDATE scenario_runs SET state = 'DONE' WHERE id = ?", (run["id"],))
            db.commit()
            self.assertEqual(change_requests.follow(self.coordinator), 1)
            self.assertEqual(task_of("loop-integration")["state"], "COMPLETED")
            self.assertEqual(change_requests.advance(self.coordinator), 2)
        self.assertEqual([j["branch"] for j in sent[-2:]], ["lane/m1", "lane/m2"])
