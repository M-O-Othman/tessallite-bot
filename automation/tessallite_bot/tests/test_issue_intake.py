"""Open CRITICAL and HIGH records no work owns are queued as fixes ahead of the waiting lanes
(owner, 2 Dec 2026: 70 CRITICAL and 212 HIGH records were open with nothing working on them)."""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest import mock

from tessallite_bot import change_requests, conversation, issue_intake, loop_git, scenario_runs
from tessallite_bot.tests.test_loop import LoopCase


def record(issue_id: str, severity: str, branch: str, refs: str) -> dict:
    return {"issue_id": issue_id, "severity": severity, "branch": branch, "refs": refs,
            "title": f"{issue_id} title", "is_retired": False}


class TestIssueIntake(LoopCase):
    def setUp(self):
        super().setUp()
        self.rules = self.tmp / "rules"
        (self.rules / "work").mkdir(parents=True)
        (self.rules / "work" / "x-lanes.json").write_text(json.dumps(
            {"lanes": [{"id": "L5", "issues": ["Bug-2"]}, {"id": "L6", "issues": ["Bug-9"]}]}), encoding="utf-8")

    def tasks(self) -> dict[str, dict]:
        return {t["branch"]: t for t in change_requests._change_tasks(self.coordinator, "default")}

    def test_records_no_work_owns_are_queued_by_folder_ahead_of_the_waiting_lanes(self):
        change_requests.queue(self.coordinator, "default", [
            {"branch": "lane/L5-planned", "change": "Implement lane L5 of work/x-plan.md. The lane entry in "
                                                    "work/x-lanes.json is the task.", "track": "A"},
            {"branch": "lane/other", "change": "Fix Bug-4 in the gateway", "track": "B"},
        ], routine="loop")
        scenario_runs.enqueue(self.coordinator, "loop", "default", "lane/working", sha="a" * 40)
        records = [
            record("Bug-1", "HIGH", "lane/merged", "svc/model/api/calendar.py:10"),        # dropped
            record("Bug-2", "HIGH", "main", "svc/model/api/kpi.py:3"),                     # lane L5 lists it
            record("Bug-3", "CRITICAL", "lane/working", "svc/router/a.py:1"),              # its lane works on it
            record("Bug-4", "CRITICAL", "main", "svc/gateway/b.py:2"),                     # a change names it
            record("Bug-5", "CRITICAL", "lane/merged", "svc/router/routing/router.py:7"),  # dropped
            record("Bug-6", "HIGH", "integration-work", "svc/model/api/calendar.py:99"),   # dropped
            record("Bug-9", "HIGH", "main", "svc/x.py:1"),   # L6 is in the file but nothing queued it
        ]
        scenario = self.coordinator.config.scenarios["loop"]
        with mock.patch.object(issue_intake, "_open_records", lambda coordinator, project: records), \
                mock.patch.object(loop_git, "rules_checkout", lambda config, project, scenario=None: str(self.rules)):
            issue_intake._intake(self.coordinator, "default", scenario)

        intake = {b: t for b, t in self.tasks().items() if b.startswith("intake/")}
        named = {b: [i for i in ("Bug-1", "Bug-2", "Bug-3", "Bug-4", "Bug-5", "Bug-6", "Bug-9")
                     if f"{i} [" in t["instruction"]] for b, t in intake.items()}
        self.assertEqual(sorted(sum(named.values(), [])), ["Bug-1", "Bug-5", "Bug-6", "Bug-9"])
        # one change per code folder, the CRITICAL one first
        order = sorted(intake.values(), key=lambda t: t["context"]["queue"]["order"])
        self.assertEqual(named[order[0]["branch"]], ["Bug-5"])
        self.assertIn(["Bug-1", "Bug-6"], named.values())
        # ahead of the lanes already waiting, in the stage now open
        waiting = self.tasks()["lane/L5-planned"]["context"]["queue"]
        for task in intake.values():
            facts = task["context"]["queue"]
            self.assertLess(facts["order"], waiting["order"])
            self.assertEqual(facts["stage"], waiting["stage"])
        self.assertIn("FIXED-PENDING-VERIFICATION", order[0]["instruction"])
        said = [e["text"] for e in conversation.entries(self.coordinator.db, "default") if e["kind"] == "chief"]
        self.assertTrue(any("4 open CRITICAL/HIGH records" in s for s in said))

        # the next intake finds them owned by the queued fixes and queues nothing more
        before = len(self.tasks())
        with mock.patch.object(issue_intake, "_open_records", lambda coordinator, project: records), \
                mock.patch.object(loop_git, "rules_checkout", lambda config, project, scenario=None: str(self.rules)):
            issue_intake._intake(self.coordinator, "default", scenario)
        self.assertEqual(len(self.tasks()), before)

    def test_groups_split_a_large_folder_and_put_critical_first(self):
        rows = [record(f"Bug-{n}", "HIGH", "main", "a/b/c.py:1") for n in range(1, 8)] + \
               [record("Bug-20", "CRITICAL", "main", "z/y.py:1")]
        out = issue_intake.groups(rows, 3)
        self.assertEqual([(folder, [r["issue_id"] for r in g]) for folder, g in out][0], ("z", ["Bug-20"]))
        self.assertEqual([len(g) for folder, g in out if folder == "a/b"], [3, 3, 1])
