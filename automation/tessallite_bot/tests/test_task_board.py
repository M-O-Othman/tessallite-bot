"""The task list dialog: every task with its stages and their durations (owner, 20 Nov 2026)."""

from __future__ import annotations

import json

from tessallite_bot import scenario_runs, task_board, task_ledger
from tessallite_bot.tests.test_loop import LoopCase


class TestTaskBoard(LoopCase):
    def event(self, plan: str, kind: str, utc: str) -> None:
        self.coordinator.db.execute("INSERT INTO events (utc, kind, plan_id, job_id) VALUES (?, ?, ?, ?)",
                                    (utc, kind, plan, f"{plan}:J1"))

    def step(self, run_id: int, utc: str, event: str, tool: str, outcome: str, **evidence) -> None:
        self.coordinator.db.execute(
            "INSERT INTO scenario_history (run_id, utc, event, tool, outcome, next_event, evidence_json) "
            "VALUES (?, ?, ?, ?, ?, '$next', ?)", (run_id, utc, event, tool, outcome, json.dumps(evidence)))

    def change(self, branch: str, state: str, order: int, plan: str | None = None, key: str = "queue"):
        task = task_ledger.create(self.coordinator.db, title=f"Make {branch}", project="default", owner="Chief",
                                  source_type="bot", source_key=f"change:{key}:{branch}", branch=branch,
                                  instruction=f"Make {branch}", assignee="ada",
                                  context={"plan": plan, "routine": "loop",
                                           "queue": {"track": "A", "order": order, "routine": "loop"}})
        if state != "QUEUED":
            task_ledger.change(self.coordinator.db, task["id"], state="RUNNING", actor="test")
            if state != "RUNNING":
                task_ledger.change(self.coordinator.db, task["id"], state=state, outcome="pushed",
                                   completion="Pushed", evidence={"plan": plan}, actor="test")
        return task

    def test_each_task_shows_its_stages_with_durations_findings_and_its_place_in_the_queue(self):
        db = self.coordinator.db
        # lane one: made (12 min), reviewed twice (HIGH then clean), fixed once (20 min), merged
        self.change("lane/one", "COMPLETED", 0, plan="P-1")
        self.event("P-1", "job_started", "2026-11-20T10:00:00+00:00")
        self.event("P-1", "job_finished", "2026-11-20T10:12:00+00:00")
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "lane/one", sha="a" * 40)
        self.event("P-2", "job_started", "2026-11-20T10:13:00+00:00")
        self.event("P-2", "job_finished", "2026-11-20T10:23:00+00:00")
        self.step(run["id"], "2026-11-20T10:23:00+00:00", "queued", "review", "reported", plan_id="P-2",
                  counts={"HIGH": 1, "MEDIUM": 2})
        self.event("P-3", "job_started", "2026-11-20T10:24:00+00:00")
        self.event("P-3", "job_finished", "2026-11-20T10:44:00+00:00")
        self.step(run["id"], "2026-11-20T10:44:00+00:00", "fix_branch", "fixer", "pushed", plan_id="P-3")
        self.event("P-4", "job_started", "2026-11-20T10:45:00+00:00")
        self.event("P-4", "job_finished", "2026-11-20T10:50:00+00:00")
        self.step(run["id"], "2026-11-20T10:50:00+00:00", "queued", "review", "reported", plan_id="P-4", counts={})
        self.step(run["id"], "2026-11-20T10:55:00+00:00", "merge_into_integration", "merger", "merged")
        db.execute("UPDATE scenario_runs SET state = 'DONE' WHERE id = ?", (run["id"],))
        # lane two waits in the queue behind it; lane three is being made now
        self.change("lane/two", "QUEUED", 2)
        self.change("lane/three", "RUNNING", 1, plan="P-5")
        self.event("P-5", "job_started", "2026-11-20T11:00:00+00:00")
        db.commit()

        board = task_board.rows(self.coordinator, "default")
        by = {row["branch"]: row for row in board["tasks"]}
        self.assertEqual([row["branch"] for row in board["tasks"]], ["lane/three", "lane/two", "lane/one"])
        one = by["lane/one"]["stages"]
        self.assertEqual((by["lane/one"]["state"], by["lane/one"]["status"]), ("done", "merged 10:55 UTC"))
        self.assertEqual((one["make"]["state"], one["make"]["minutes"]), ("done", 12.0))
        self.assertEqual((one["review"]["count"], one["review"]["minutes"]), (2, 15.0))
        self.assertEqual([r["counts"]["HIGH"] for r in one["review"]["history"]], [1, 0])
        self.assertEqual((one["fix"]["count"], one["fix"]["minutes"]), (1, 20.0))
        self.assertEqual(one["merge"], {"state": "done", "utc": "2026-11-20T10:55:00+00:00"})
        self.assertEqual((by["lane/two"]["state"], by["lane/two"]["status"]), ("planned", "queued, #1 in track A"))
        self.assertEqual({k: v["state"] for k, v in by["lane/two"]["stages"].items()},
                         {"make": "planned", "review": "planned", "fix": "planned", "merge": "planned"})
        three = by["lane/three"]
        self.assertEqual((three["state"], three["stages"]["make"]["state"]), ("active", "running"))
        self.assertEqual(three["stages"]["make"]["since"], "2026-11-20T11:00:00+00:00")
        self.assertEqual(board["totals"], {"planned": 1, "active": 1, "done": 1, "attention": 0})

    def test_a_stopped_lane_says_why_and_a_lane_being_continued_does_not_need_the_owner(self):
        # 22 Nov 2026: an old L12 task row sat under "needs you" saying only "blocked at branch
        # queued", while a newer task on the branch was already continuing the change
        from tessallite_bot import narrator
        db = self.coordinator.db
        self.change("lane/twelve", "COMPLETED", 4, plan="P-1")
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "lane/twelve", sha="a" * 40)
        self.step(run["id"], "2026-11-21T23:13:00+00:00", "queued", "review", "failed",
                  error="commit 0a3561ae adds nothing relative to main")
        db.execute("UPDATE scenario_runs SET state = 'BLOCKED' WHERE id = ?", (run["id"],))
        db.commit()
        rows = task_board.rows(self.coordinator, "default")["tasks"]
        self.assertEqual([(r["state"], r["status"]) for r in rows], [(
            "attention", "stopped at queued: commit 0a3561ae adds nothing relative to main; "
                         "ask the Chief of Staff to retry it")])

        self.change("lane/twelve", "RUNNING", 4, plan="P-2", key="P-2")   # the owner's continue
        db.commit()
        rows = task_board.rows(self.coordinator, "default")["tasks"]
        self.assertEqual([(r["branch"], r["state"]) for r in rows], [("lane/twelve", "active")], "one row per branch")
        runs = [dict(r) for r in db.execute("SELECT * FROM scenario_runs")]
        for r in runs:
            r["context"], r["adapter"] = {}, "gpt_bridge"
        card = narrator.loop_board(self.coordinator, runs)[0]
        self.assertEqual(card["tone"], "active")
        self.assertIn("is continuing the change", card["line"])

    def test_a_cancelled_task_is_not_a_stop_that_needs_the_owner(self):
        # 3 Dec 2026: 74 cancelled tasks each showed under Needs you as "stopped before pushing"
        db = self.coordinator.db
        task = self.change("lane/dropped", "QUEUED", 1)
        task_ledger.change(db, task["id"], state="CANCELLED", actor="test")
        failed = self.change("lane/broken", "RUNNING", 2)
        task_ledger.change(db, failed["id"], state="FAILED", blocker="the fixer stopped", actor="test")
        db.commit()
        rows = {r["branch"]: r for r in task_board.rows(self.coordinator, "default")["tasks"]}
        self.assertEqual(rows["lane/dropped"]["stages"]["make"]["state"], "cancelled")
        self.assertEqual(rows["lane/broken"]["stages"]["make"]["state"], "failed", "a failed task still shows")
