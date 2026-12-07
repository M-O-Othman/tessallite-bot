"""Loop review findings are registered in the project's issue tracker as soon as a review is read."""
from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path

from tessallite_bot import events, issue_hub, loop_adapters, scenario_runs
from tessallite_bot.tests.test_loop import LoopCase
from tessallite_bot.tests.test_orchestrator import write_executable

REPORT = """Summary of the review.

- [HIGH] F1: deploy/fast-deploy.sh:656 - Tenant selection is enforced after migrations. The allowlist runs too late.
    Reproduction: deploy with TENANTS=acme; actual: every tenant is migrated; expected: only acme.
    Fix: move the allowlist check before the migration loop.
- [MEDIUM] F2: shared/impact.py:319 - New names shadow old bindings. Old workloads change meaning.

REVIEW_SEVERITIES: CRITICAL=0 HIGH=1 MEDIUM=1 LOW=0
REVIEW_SHA: {sha}
"""

# A stand-in for the Issue Hub client: keeps its records in a JSON file next to it.
FAKE_HUB = """#!{python}
import fcntl, json, sys
from pathlib import Path
store = Path(__file__).with_suffix(".json")
# one call at a time, like the Hub server: two threads closing records each read and rewrote the
# whole file, and the later write lost the earlier update
lock = open(Path(__file__).with_suffix(".lock"), "w")
fcntl.flock(lock, fcntl.LOCK_EX)
records = json.loads(store.read_text()) if store.exists() else []
args = sys.argv[1:]
if Path(__file__).with_suffix(".down").exists():
    print(json.dumps({{"ok": False, "message": "hub down"}})); sys.exit(1)
branch = args[args.index("--branch") + 1] if "--branch" in args else None
if "find" in args and "--status" in args:   # a listing by status (and branch, when given)
    status = args[args.index("--status") + 1]
    print(json.dumps({{"ok": True, "items": [r for r in records if r.get("status", "OPEN") == status
                                           and (branch is None or r["branch"] == branch)]}}))
elif "update" in args:
    record = next(r for r in records if r["issue_id"] == args[args.index("update") + 1])
    record["status"] = args[args.index("--set") + 1].split("=", 1)[1]
    record["body"] = record.get("body", "") + Path(args[args.index("--append-file") + 1]).read_text()
    store.write_text(json.dumps(records))
    print(json.dumps({{"ok": True, "issue": record}}))
elif "find" in args:
    query = args[args.index("find") + 1]
    hits = [r for r in records if r["branch"] == branch and r["title"] == query]
    print(json.dumps({{"ok": True, "items": hits}}))
elif "create" in args:
    body = Path(args[args.index("--description-file") + 1]).read_text()
    record = {{"issue_id": f"Bug-{{len(records) + 1}}", "branch": branch, "title": args[args.index("--title") + 1],
              "severity": args[args.index("--severity") + 1], "body": body,
              "refs": args[args.index("--refs") + 1] if "--refs" in args else None,
              "tags": [args[i + 1] for i, a in enumerate(args) if a == "--tag"]}}
    records.append(record)
    store.write_text(json.dumps(records))
    print(json.dumps({{"ok": True, "issue": record}}))
"""

SHA = "b" * 40


class HubCase(LoopCase):
    def setUp(self):
        super().setUp()
        self.hub = write_executable(self.tmp / "fake-issue", FAKE_HUB.format(python=sys.executable))
        config = self.coordinator.config
        repo = dataclasses.replace(config.repository("default"), issue_hub_project="workspace",
                                   issue_hub_command=(str(self.hub),))
        self.coordinator.config = dataclasses.replace(config, repositories={**config.repositories, "default": repo})

    def records(self) -> list[dict]:
        store = self.hub.with_suffix(".json")
        return json.loads(store.read_text()) if store.exists() else []

    def report(self, name: str = "report.md") -> Path:
        path = self.tmp / "plans" / "P-1" / "reviews" / "J1" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(REPORT.format(sha=SHA), encoding="utf-8")
        return path


class TestRegistration(HubCase):
    def test_every_finding_is_registered_once_with_a_plain_explanation(self):
        found, problem = issue_hub.register_report(self.coordinator, "default", "integration-work",
                                                   str(self.report()), plan_id="P-1", head_sha=SHA)
        self.assertEqual(problem, "")
        self.assertEqual(found, {"F1": "Bug-1", "F2": "Bug-2"})
        first = self.records()[0]
        self.assertEqual((first["severity"], first["branch"]), ("HIGH", "integration-work"))
        self.assertIn("## Issue explanation\n\nThe allowlist runs too late.", first["body"])
        # the review's detail under the heading reaches the record (owner, 5 Dec 2026)
        self.assertIn("Reproduction: deploy with TENANTS=acme", first["body"])
        self.assertIn("Fix: move the allowlist check before the migration loop.", first["body"])
        self.assertIn("integration-work", first["tags"])

        # the next review reports the same findings under other numbers and lines: no new records
        again = REPORT.format(sha=SHA).replace("F1:", "F7:").replace(":656", ":700")
        self.assertEqual(issue_hub.register(self.coordinator, "default", "integration-work", again,
                                            plan_id="P-2", head_sha=SHA)["F7"], "Bug-1")
        self.assertEqual(len(self.records()), 2)

    def test_the_whole_detail_of_a_deep_review_finding_reaches_the_record(self):
        # deep reviews put a blank line after the heading and write the detail as plain paragraphs;
        # only the indented lines used to be taken, so records carried their title alone (7 Dec 2026)
        report = (
            "## 3. Findings\n\n"
            "- [CRITICAL] F1: shared/functions.py:747 - LN discards decimal digits. Totals change.\n\n"
            "Affected locations:\n    shared/functions.py:747 - the cast.\n\n"
            "Reproduction:\n    LN(1.000000000000000001) gives 0.\n\n"
            "Required proof:\n    a native check of the three values.\n\n"
            "- [HIGH] F2: help/functions.md:227 - The help omits the limitation. Modellers cannot avoid it.\n\n"
            "Fixing procedure: describe when the refusal appears.\n\n"
            "## 4. Tests\n\nNot part of a finding.\n\n"
            "REVIEW_SEVERITIES: CRITICAL=1 HIGH=1 MEDIUM=0 LOW=0\n")
        first, second = issue_hub.parse(report)
        self.assertTrue(first.explanation.startswith("Totals change."))
        for part in ("Affected locations:", "shared/functions.py:747 - the cast.", "Reproduction:",
                     "LN(1.000000000000000001) gives 0.", "Required proof:"):
            self.assertIn(part, first.explanation)
        self.assertNotIn("The help omits", first.explanation, "a finding's detail stops at the next finding")
        self.assertIn("Fixing procedure: describe when the refusal appears.", second.explanation)
        self.assertNotIn("Not part of a finding", second.explanation, "and at the next section")

    def test_an_adjacent_defect_is_registered_outside_the_branchs_work_and_never_counted(self):
        # owner, 22 Nov 2026: the review is wide enough to find defects next to the change; they
        # are recorded, but neither block the branch nor become its fixer's or integration's work
        report = REPORT.format(sha=SHA).replace(
            "\nREVIEW_SEVERITIES", "- ADJACENT [HIGH] A1: shared/auth.py:40 - Token expiry is never checked. "
                                   "Expired tokens still sign in.\n\nREVIEW_SEVERITIES")
        self.assertEqual(loop_adapters.severity_counts(report), {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 1, "LOW": 0})
        records = issue_hub.register(self.coordinator, "default", "lane/x", report, plan_id="P-1", head_sha=SHA)
        self.assertEqual(sorted(records), ["F1", "F2"], "the branch's own records only")
        adjacent = next(r for r in self.records() if r["title"] == "Token expiry is never checked")
        self.assertEqual(adjacent["tags"], ["lane/x", "review-adjacent"])
        self.assertNotIn("loop-review", adjacent["tags"], "not carried to the integration branch")
        self.assertIn("did not cause it", adjacent["body"])
        again = issue_hub.register(self.coordinator, "default", "lane/x", report, plan_id="P-2", head_sha=SHA)
        self.assertEqual((again, len(self.records())), (records, 3), "registered once")

    def test_a_finding_someone_already_registered_is_found_not_duplicated(self):
        issue_hub.register(self.coordinator, "default", "demo", REPORT.format(sha=SHA), plan_id="P-1", head_sha=SHA)
        with self.coordinator._lock:   # the loop forgot, the tracker still has them
            self.coordinator.db.execute("DELETE FROM hub_findings")
        issue_hub.register(self.coordinator, "default", "demo", REPORT.format(sha=SHA), plan_id="P-2", head_sha=SHA)
        self.assertEqual(len(self.records()), 2)

    def test_an_unreachable_tracker_does_not_stop_the_review_and_is_recorded(self):
        self.hub.with_suffix(".down").write_text("")
        found, problem = issue_hub.register_report(self.coordinator, "default", "demo", str(self.report()),
                                                   plan_id="P-1", head_sha=SHA)
        self.assertEqual(found, {})
        self.assertIn("hub down", problem)
        kinds = [e["kind"] for e in events.recent(self.coordinator.db, limit=5)]
        self.assertIn("hub_registration_failed", kinds)

    def test_a_project_without_a_tracker_registers_nothing(self):
        config = self.coordinator.config
        repo = dataclasses.replace(config.repository("default"), issue_hub_project="")
        self.coordinator.config = dataclasses.replace(config, repositories={**config.repositories, "default": repo})
        self.assertEqual(issue_hub.register(self.coordinator, "default", "demo", REPORT.format(sha=SHA),
                                            plan_id="P-1", head_sha=SHA), {})
        self.assertEqual(self.records(), [])


class TestFixerAndSync(HubCase):
    def test_the_fixer_is_given_the_record_ids_and_marks_what_it_fixed(self):
        # owner, 22 Nov 2026: a merge closes only records marked pending verification, so the
        # fixer must be told to mark them, with or without the review's records
        task = {"project": "default", "branch": "task-a", "context": {"hub_records": {"F2": "Bug-9", "F10": "Bug-12"}}}
        note = loop_adapters._records_note(self.coordinator, task)
        self.assertIn("- F2: Bug-9\n- F10: Bug-12", note)
        self.assertIn("--set status=FIXED-PENDING-VERIFICATION", note)
        bare = loop_adapters._records_note(self.coordinator, {**task, "context": {}})
        self.assertIn("--set status=FIXED-PENDING-VERIFICATION", bare)

    def test_sync_registers_the_reports_of_open_runs(self):
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha=SHA)
        report = self.report()
        with self.coordinator._lock:
            self.coordinator.db.execute("UPDATE scenario_runs SET context_json = ? WHERE id = ?",
                                        (json.dumps({"report_path": str(report), "head_sha": SHA}), run["id"]))
            self.coordinator.db.commit()
        lines = issue_hub.sync_open_runs(self.coordinator)
        self.assertEqual(lines, ["demo: F1 Bug-1, F2 Bug-2"])
        self.assertEqual(scenario_runs.get(self.coordinator, run["id"])["context"]["hub_records"],
                         {"F1": "Bug-1", "F2": "Bug-2"})
        self.assertEqual(issue_hub.sync_open_runs(self.coordinator), lines)   # twice is harmless
        self.assertEqual(len(self.records()), 2)


class TestNearbyRecords(HubCase):
    def test_a_fix_is_told_of_open_records_of_its_branch_and_nearby_merged_ones(self):
        issue_hub.register(self.coordinator, "default", "merged-branch",
                           "- [MEDIUM] F1: shared/impact.py:9 - Left over. Why.\n"
                           "- [LOW] F2: elsewhere/x.py:1 - Far away. Why.\n", plan_id="P-1", head_sha=SHA)
        own = issue_hub.register(self.coordinator, "default", "task-a", REPORT.format(sha=SHA),
                                 plan_id="P-2", head_sha=SHA)
        near = issue_hub.open_records(self.coordinator, "default", "task-a", REPORT.format(sha=SHA),
                                      skip={own["F1"]})
        listed = {(r["issue_id"], r["own"]) for r in near}
        self.assertIn((own["F2"], True), listed)            # its own open record, not in this report's list
        self.assertNotIn(own["F1"], {r["issue_id"] for r in near})
        nearby = [r for r in near if not r["own"]]
        self.assertEqual([(r["refs"], r["branch"]) for r in nearby], [("shared/impact.py:9", "merged-branch")])

    def test_an_unreachable_tracker_lists_nothing(self):
        self.hub.with_suffix(".down").write_text("")
        self.assertEqual(issue_hub.open_records(self.coordinator, "default", "task-a", REPORT.format(sha=SHA)), [])


class TestCarriedRecords(HubCase):
    def test_the_integration_branch_carries_its_own_records_and_the_merged_branches_minor_ones(self):
        merged = issue_hub.register(self.coordinator, "default", "merged-branch",
                                    "- [MEDIUM] F1: shared/impact.py:9 - Left over. Why.\n"
                                    "- [HIGH] F2: shared/other.py:1 - Blocking one. Why.\n", plan_id="P-1", head_sha=SHA)
        other = issue_hub.register(self.coordinator, "default", "not-merged",
                                   "- [LOW] F1: x/y.py:1 - Elsewhere. Why.\n", plan_id="P-2", head_sha=SHA)
        own = issue_hub.register(self.coordinator, "default", "loop-integration",
                                 "- [LOW] F1: a/b.py:1 - Integration one. Why.\n", plan_id="P-3", head_sha=SHA)
        carried = issue_hub.carried(self.coordinator, "default", integration="loop-integration",
                                    merged=["merged-branch"], severities=("MEDIUM", "LOW"))
        ids = {r["issue_id"] for r in carried}
        self.assertEqual(ids, {merged["F1"], own["F1"]})
        self.assertNotIn(other["F1"], ids)
        task = {"project": "default", "scenario": "loop", "branch": "loop-integration",
                "context": {"hub_records": {}, "batch_branches": ["merged-branch"]}}
        note = loop_adapters._records_note(self.coordinator, task)
        self.assertIn(merged["F1"], note)
        # a record only a test machine or the owner can verify is a deferred check: it no longer
        # holds the integration branch (owner, 3 Dec 2026)
        store = self.hub.with_suffix(".json")
        rows = json.loads(store.read_text())
        next(r for r in rows if r["issue_id"] == own["F1"])["tags"].append("deferred-check")
        store.write_text(json.dumps(rows))
        carried = issue_hub.carried(self.coordinator, "default", integration="loop-integration",
                                    merged=["merged-branch"], severities=("MEDIUM", "LOW"))
        self.assertEqual({r["issue_id"] for r in carried}, {merged["F1"]})
        self.hub.with_suffix(".down").write_text("")
        self.assertIsNone(issue_hub.carried(self.coordinator, "default", integration="loop-integration",
                                            merged=["merged-branch"], severities=("MEDIUM", "LOW")))


class TestClosingVerifiedFixes(HubCase):
    """Owner, 22 Nov 2026: fixed records are closed on the evidence that verifies them, a lane's
    at its merge and the integration branch's when it is trusted; none waits for a step that
    never comes."""

    def seed(self, *records):
        self.hub.with_suffix(".json").write_text(json.dumps([
            {"issue_id": i, "branch": b, "title": i, "severity": "MEDIUM", "status": s, "body": ""}
            for i, b, s in records]))

    def test_only_the_branchs_pending_records_are_closed_with_the_evidence(self):
        self.seed(("Bug-1", "lane/a", "FIXED-PENDING-VERIFICATION"), ("Bug-2", "lane/a", "OPEN"),
                  ("Bug-3", "lane/b", "FIXED-PENDING-VERIFICATION"))
        closed, problem = issue_hub.close_fixed(self.coordinator, "default", "lane/a", "merged at abc")
        self.assertEqual((closed, problem), (["Bug-1"], None))
        status = {r["issue_id"]: r["status"] for r in self.records()}
        self.assertEqual(status, {"Bug-1": "CLOSED", "Bug-2": "OPEN", "Bug-3": "FIXED-PENDING-VERIFICATION"})
        self.assertIn("merged at abc", self.records()[0]["body"])

    def test_a_merge_closes_the_lanes_records_and_a_trusted_review_the_integration_branchs(self):
        import threading
        from tessallite_bot import loop_driver
        from tessallite_bot import scenario_runs
        self.seed(("Bug-1", "lane/a", "FIXED-PENDING-VERIFICATION"),
                  ("Bug-2", "loop-integration", "FIXED-PENDING-VERIFICATION"),
                  ("Bug-4", "lane/a", "OPEN"), ("Bug-5", "lane/a", "OPEN"), ("Bug-6", "loop-integration", "OPEN"))
        # owner, 6 Dec 2026: a converged lane's merge leaves open only its last review's findings
        run = scenario_runs.enqueue(self.coordinator, "loop", "default", "lane/a", sha="a" * 40, context={})
        with self.coordinator._lock:
            for records in ({"F1": "Bug-4"}, {"F1": "Bug-5"}):   # an earlier round, then the last review
                self.coordinator.db.execute(
                    "INSERT INTO scenario_history (run_id, utc, event, tool, outcome, next_event, evidence_json) "
                    "VALUES (?, '2026-12-06', 'branch_queued', 'reviewer', 'reported', 'chief_assesses_branch', ?)",
                    (run["id"], json.dumps({"report": "r.md", "counts": {"MEDIUM": 1}, "hub_records": records})))
            self.coordinator.db.commit()
        driver = loop_driver.LoopDriver(self.coordinator)
        merge = {"scenario": "loop", "project": "default", "branch": "lane/a", "tool": "merger", "context": {}}
        driver._after_outcome(merge, "merged", {"merged_sha": "c" * 40}, {})
        trust = {"scenario": "loop", "project": "default", "branch": "loop-integration", "tool": "chief",
                 "context": {"head_sha": "d" * 40}}
        driver._after_outcome(trust, "trusted", {}, {})
        for thread in threading.enumerate():
            if thread.name.startswith("hub-close-"):
                thread.join(10)
        bodies = {r["issue_id"]: (r["status"], r["body"]) for r in self.records()}
        self.assertEqual(bodies["Bug-1"][0], "CLOSED")
        self.assertIn("merged into loop-integration at " + "c" * 40, bodies["Bug-1"][1])
        self.assertEqual(bodies["Bug-4"][0], "CLOSED", "an earlier round's record closes at the merge")
        self.assertEqual(bodies["Bug-5"][0], "OPEN", "the last review's finding stays open")
        self.assertEqual(bodies["Bug-6"][0], "OPEN", "a trusted review leaves the integration branch's open records")
        self.assertEqual(bodies["Bug-2"][0], "CLOSED")
        self.assertIn("review of loop-integration at " + "d" * 40, bodies["Bug-2"][1])
        kinds = [r["kind"] for r in self.coordinator.db.execute("SELECT kind FROM events")]
        self.assertEqual(kinds.count("hub_records_closed"), 2)

