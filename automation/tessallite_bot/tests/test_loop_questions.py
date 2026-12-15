"""Valid reviews are kept; a fixer's question is answered; branches already in the loop go first."""
from __future__ import annotations

import json
from unittest import mock

from tessallite_bot import conversation, harness_limits, issue_hub, loop_adapters, loop_questions, qa_ledger, scenario_runs
from tessallite_bot.agents import AgentRun
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.loop_driver import LoopDriver
from tessallite_bot.tests.test_loop import LoopCase
from tessallite_bot.web import chief_actions

SHA = "a" * 40
QUESTION = "Fixed F1-F4 and committed locally. Tests fail on base too. Should I widen the scope?"


class TestVerdict(LoopCase):
    def test_a_verdict_joined_to_the_last_finding_is_read(self):
        report = (f"- [MEDIUM] F1: a.py:1 - Title. Explanation ends here. "
                  f"REVIEW_SEVERITIES: CRITICAL=0 HIGH=0 MEDIUM=1 LOW=0 REVIEW_SHA: {SHA}")
        counts, problem = loop_adapters.read_verdict(report, SHA)
        self.assertEqual((counts, problem), ({"CRITICAL": 0, "HIGH": 0, "MEDIUM": 1, "LOW": 0}, ""))


class QuestionCase(LoopCase):
    def setUp(self):
        super().setUp()
        self.driver = LoopDriver(self.coordinator)
        scenario_runs.enqueue(self.coordinator, "loop", "default", "demo", sha=SHA, start_event="fix")
        self.task = scenario_runs.claim(self.coordinator, "fixer")

    def answer(self, verdict, question=QUESTION):
        with mock.patch.object(loop_questions, "ask_chief", return_value=verdict):
            self.driver._answer_question(self.task, {"question": question, "bot": "ada", "plan_id": "P-1",
                                                     "wip": {"patch": "/x/wip.patch", "base_sha": SHA}})
        return scenario_runs.get(self.coordinator, self.task["run_id"])


class TestFixerQuestions(QuestionCase):
    def test_a_confident_answer_requeues_the_fix_with_the_answer_and_the_work(self):
        run = self.answer({"answer": "Push: the failures are on base.", "confidence": "high",
                           "change": "none", "options": [], "reason": "CLAUDE.md", "needs_owner": False})
        self.assertEqual(run["state"], "QUEUED")
        self.assertEqual(run["context"]["fixer_answer"]["answer"], "Push: the failures are on base.")
        self.assertEqual(run["context"]["resume_from"]["patch"], "/x/wip.patch")
        self.assertNotIn("attempts:fix", run["context"])          # an answered question is not a failure
        (row,) = qa_ledger.rows(self.coordinator.db)               # the question ledger (22 Nov 2026)
        self.assertEqual((row["asked_by"], row["branch"], row["question"], row["answered_by"], row["answer"]),
                         ("ada", "demo", QUESTION, "chief", "Push: the failures are on base."))

    def test_the_chief_knows_the_attempt_and_past_the_limit_the_owner_decides(self):
        confident = {"answer": "Push.", "confidence": "high", "change": "none", "options": [],
                     "reason": "CLAUDE.md", "needs_owner": False}
        with self.coordinator._lock:
            self.coordinator.db.execute("UPDATE scenario_runs SET context_json = ? WHERE id = ?",
                                        (json.dumps({"questions:fix": 3}), self.task["run_id"]))
            self.coordinator.db.commit()
        self.task = {**self.task, "context": {"questions:fix": 3}}
        with mock.patch.object(loop_questions, "ask_chief", return_value=confident) as chief:
            self.driver._answer_question(self.task, {"question": QUESTION, "bot": "ada", "plan_id": "P-1"})
        self.assertEqual(chief.call_args.kwargs["attempt"], 4)
        run = scenario_runs.get(self.coordinator, self.task["run_id"])
        self.assertEqual((run["state"], run["context"]["questions:fix"]), ("PAUSED", 4),
                         "a fourth question in one pass goes to the owner even when the Chief is sure")

    def test_outage_and_owner_question_survive_restarts_without_a_browser(self):
        def restart():
            config = self.coordinator.config
            self.coordinator.close()
            self.coordinator = Coordinator(config)
            self.addCleanup(self.coordinator.close)
            self.driver = LoopDriver(self.coordinator)
            self.driver._recover()

        config = self.coordinator.config
        machine = config.operators["ada"].machine
        line = "You have hit your usage limit"
        until = harness_limits.note(config, machine, "fakeagent", line)
        self.driver._retry_transient(self.task, line, {"transient": line, "harness": "fakeagent",
                                                       "retry_at": until.isoformat()})
        restart()
        accept = self.driver._acceptor("fixer_bot")
        self.assertIsNone(scenario_runs.claim(self.coordinator, "fixer", accept=accept))
        self.assertFalse(conversation.open_run_cards(self.coordinator.db))
        with mock.patch.object(loop_adapters, "settings", return_value={"limit_challenge_seconds": 0}):
            self.driver._challenge_limits()
        self.task = scenario_runs.claim(self.coordinator, "fixer", accept=accept)
        self.assertIsNone(harness_limits.reserve(config, machine, "fakeagent"))
        harness_limits.lift(config, machine, "fakeagent")
        run = self.answer({"answer": "", "confidence": "low", "change": "process",
                           "options": ["Widen the scope", "Keep the scope"], "reason": "No rule covers it.",
                           "needs_owner": True})
        restart()
        card, = [e for e in conversation.entries(self.coordinator.db, "default") if e["kind"] == "decision"]
        self.assertEqual(conversation.open_run_cards(self.coordinator.db), {run["id"]: card["id"]})
        chief_actions.carry_out(self.coordinator, "default", card["decision"]["options"][1]["action"])
        self.assertFalse(conversation.open_run_cards(self.coordinator.db))
        self.assertEqual(scenario_runs.get(self.coordinator, run["id"])["state"], "QUEUED")
        row, = qa_ledger.rows(self.coordinator.db)
        self.assertEqual(row["answer"], "Keep the scope")

    def test_an_unsure_answer_asks_the_owner_and_the_owners_choice_continues_the_run(self):
        run = self.answer({"answer": "Widen the scope", "confidence": "low", "change": "process",
                           "options": ["Widen the scope", "Keep the scope"], "reason": "No rule covers it.",
                           "needs_owner": True})
        self.assertEqual(run["state"], "PAUSED")
        card = [e for e in conversation.entries(self.coordinator.db, "default") if e["kind"] == "decision"][-1]
        self.assertEqual([o["label"] for o in card["decision"]["options"]], ["Widen the scope", "Keep the scope"])
        kinds = [r[0] for r in self.coordinator.db.execute("SELECT kind FROM events ORDER BY id")]
        self.assertIn("fixer_question", kinds)
        self.assertIn("scenario_paused", kinds)
        chief_actions.carry_out(self.coordinator, "default", card["decision"]["options"][1]["action"])
        self.assertEqual(self.coordinator.db.execute(
            "SELECT kind FROM events ORDER BY id DESC LIMIT 1").fetchone()[0], "fixer_answered")
        run = scenario_runs.get(self.coordinator, self.task["run_id"])
        self.assertEqual(run["state"], "QUEUED")
        self.assertEqual(run["context"]["fixer_answer"], {"question": QUESTION, "answer": "Keep the scope",
                                                          "by": "the owner"})
        # one ledger entry: the Bot's question, why the Chief sent it on, the owner's answer
        (row,) = qa_ledger.rows(self.coordinator.db)
        self.assertEqual((row["asked_by"], row["entry_id"], row["options"], row["answered_by"], row["answer"]),
                         ("ada", card["id"], ["Widen the scope", "Keep the scope"], "owner", "Keep the scope"))
        self.assertEqual(row["question"], card["text"])   # what the owner was asked
        self.assertEqual([(t["by"], t["text"]) for t in row["thread"]],
                         [("ada", QUESTION), ("chief", "No rule covers it.")])

    def test_the_owner_reads_a_plain_stand_alone_card_not_the_bots_notes(self):
        # owner 30 Oct: "plain stand alone question with so what and user impact"
        card = loop_questions.owner_card_from({
            "question": "How should Excel users sign in with Windows?",
            "what": "Windows sign-in fails through the web address.",
            "details": "Excel users cannot sign in. Excel users must type a password today.",
            "recommended": "Gateway address: no new software.",
            "options": [{"label": "Use the gateway address", "impact": "Excel uses a second address.",
                         "answer": "Publish the gateway endpoint for Excel."},
                        {"label": "Keep the web address", "impact": "Needs a new proxy.",
                         "answer": "Add a sign-in aware proxy."}]})
        run = self.answer({"answer": "", "confidence": "low", "change": "product", "card": card,
                           "options": [o["answer"] for o in card["options"]], "reason": "", "needs_owner": True})
        self.assertEqual(run["state"], "PAUSED")
        entry = [e for e in conversation.entries(self.coordinator.db, "default") if e["kind"] == "decision"][-1]
        for part in ("How should Excel users sign in with Windows?", "Excel users cannot sign in.",
                     "Excel users must type a password today.", "Excel uses a second address."):
            self.assertIn(part, entry["text"])
        self.assertNotIn("Fixed F1-F4", entry["text"])   # the Bot's own message is not the card
        options = entry["decision"]["options"]
        self.assertEqual([o["label"] for o in options], ["Use the gateway address", "Keep the web address"])
        self.assertEqual(options[0]["action"]["answer"], "Publish the gateway endpoint for Excel.")

    def test_the_chief_reads_the_owners_earlier_answers_before_it_asks_and_the_card_names_them(self):
        # owner, 22 Nov 2026: the same release-check question reached the owner five times
        db = self.coordinator.db
        earlier = conversation.append(db, "default", "decision", "**demo: Run four release checks at once?**",
                                      decision={"options": [{"id": "a", "label": "Service checks only",
                                                             "action": {"type": "owner_says", "text": "Four service checks."}},
                                                            {"id": "b", "label": "All checks", "action": {"type": "none"}}]})
        conversation.resolve(db, earlier, "a")
        db.commit()
        number = qa_ledger.rows(db)[0]["id"]
        seen = {}

        def chief(config, context_for, cwd, env=None):
            context = context_for(mock.Mock(sandbox_by_mode={}))
            seen["prompt"] = open(context.prompt_file, encoding="utf-8").read()
            return None, AgentRun([], 0, "", "", json.dumps({"answer": "Follow #%d." % number, "confidence": "high",
                                                             "change": "none", "reason": "#%d settles it." % number}), False)
        with mock.patch.object(harness_limits, "run_chief", chief), \
                mock.patch.object(loop_questions.loop_git, "local_checkout", lambda config, project: str(self.tmp)):
            verdict = loop_questions.ask_chief(self.coordinator, self.task, "ada", "Run four checks at once?",
                                               attempt=2)
        self.assertIn(f'#{number} (', seen["prompt"])
        self.assertIn("question number 2 in this pass", seen["prompt"])
        self.assertIn('Run four release checks at once? -> the owner chose "Service checks only": Four service checks.',
                      seen["prompt"])
        self.assertFalse(verdict["needs_owner"], "an earlier owner answer settles it")
        card = loop_questions.owner_card_from({
            "question": "Run more checks?", "what": "w", "details": "d", "recommended": "r",
            "earlier": [f"#{number}", number, "x"],
            "options": [{"label": "A", "impact": "i", "answer": "a"}, {"label": "B", "impact": "i", "answer": "b"}]})
        self.assertEqual(card["earlier"], [number])
        # the card stands on its own (owner, 24 Nov 2026): no earlier-answer numbers or pointers
        shown = loop_questions.render_card("demo", card)
        self.assertNotIn(f"#{number}", shown)
        self.assertNotIn("history", shown)

    def test_an_incomplete_card_falls_back_to_the_old_one(self):
        self.assertIsNone(loop_questions.owner_card_from({"question": "Which?", "options": []}))

    def test_a_software_card_is_rewritten_plainly_with_the_same_choices(self):
        options = [{"id": "accept", "label": "Commit the merge as it is", "action": {"type": "merge_accept", "run_id": 7}},
                   {"id": "change", "label": "Send the branch back", "action": {"type": "merge_change", "run_id": 7}}]
        written = {"question": "Should the merge go in as it is?", "what": "Nine test files changed too.",
                   "details": "Nine test files changed outside the conflicts.", "recommended": "Commit it.",
                   "options": [{"id": "accept", "label": "Commit it", "impact": "Merges continue."},
                               {"id": "change", "label": "Send it back", "impact": "A fixer explains the files."}]}

        def chief(config, context_for, cwd, env=None):
            context_for(mock.Mock(sandbox_by_mode={}))
            return None, AgentRun([], 0, "", "", json.dumps(written), False)
        with mock.patch.object(harness_limits, "run_chief", chief), \
                mock.patch.object(loop_questions.loop_git, "local_checkout", lambda config, project: str(self.tmp)):
            text, relabelled = loop_questions.plain_card(self.coordinator, "default", "demo",
                                                         "files outside the conflicts changed: a.py", options)
            self.assertIn("Should the merge go in as it is?", text)
            self.assertNotIn("a.py", text)
            self.assertEqual([(o["label"], o["action"]) for o in relabelled],
                             [("Commit it", options[0]["action"]), ("Send it back", options[1]["action"])])
            written["options"] = written["options"][:1]   # a choice left off: the software's own card
            self.assertIsNone(loop_questions.plain_card(self.coordinator, "default", "demo", "x", options))

    def test_the_owners_own_words_reach_the_fixer_at_once_and_are_quoted_back(self):
        """Owner, 21 Nov 2026: asking to send the owner's answer to the Bot "is a waste of time"."""
        self.answer({"answer": "", "options": ["A", "B"], "reason": "No rule covers it.", "needs_owner": True})
        cards = len([e for e in conversation.entries(self.coordinator.db, "default") if e["kind"] == "decision"])
        with mock.patch("tessallite_bot.web.chief_front.respond") as again:
            chief_actions.apply(self.coordinator, "default", [{"type": "answer_fixer_question", "branch": "demo",
                                                               "answer": "Union the candidates up to the row limit."}],
                                "union them")
        entries = conversation.entries(self.coordinator.db, "default")
        self.assertEqual(len([e for e in entries if e["kind"] == "decision"]), cards, "no confirmation card")
        self.assertIn("> Union the candidates", entries[-1]["text"])
        again.assert_not_called()   # the Chief is already replying to the owner's message
        run = scenario_runs.get(self.coordinator, self.task["run_id"])
        self.assertEqual((run["state"], run["context"]["fixer_answer"]["answer"]),
                         ("QUEUED", "Union the candidates up to the row limit."))
        (row,) = qa_ledger.rows(self.coordinator.db)   # answered in words, without the card's buttons
        self.assertEqual((row["state"], row["answered_by"], row["answer"], row["choice"]),
                         ("answered", "owner", "Union the candidates up to the row limit.", None))

    def test_the_owner_and_the_chief_see_the_question_not_the_step_lines_after_it(self):
        from tessallite_bot.web import chief_front
        steps = "".join(f"\nSTEP fix F{i}: done - moved the validator before the early return" for i in range(40))
        self.answer({"answer": "", "options": ["Keep the scope"], "reason": "No rule covers it.",
                     "needs_owner": True}, question=QUESTION + steps)
        card = [e for e in conversation.entries(self.coordinator.db, "default") if e["kind"] == "decision"][-1]
        self.assertIn("Should I widen the scope?", card["text"])
        self.assertNotIn("STEP fix", card["text"])
        waiting = chief_front._facts(self.coordinator, "default")["fixer_questions"]
        self.assertEqual((waiting[0]["question"], waiting[0]["options"]), (QUESTION, ["Keep the scope"]))

    def test_the_next_fix_prompt_carries_the_question_and_the_answer(self):
        report = self.tmp / "report.md"
        report.write_text("- [HIGH] F1: a.py:1 - T. E.\nREVIEW_SEVERITIES: CRITICAL=0 HIGH=1 MEDIUM=0 LOW=0")
        task = {**self.task, "context": {"report_path": str(report),
                                         "fixer_answer": {"question": QUESTION, "answer": "Keep the scope", "by": "the owner"}}}
        with mock.patch.object(loop_adapters, "_integration_tip", return_value="a" * 40), \
                mock.patch.object(loop_adapters, "_start_plan", return_value="P-2") as start:
            loop_adapters.start_fix(self.coordinator, task, "ada")
        text = start.call_args.args[2]
        self.assertIn(QUESTION, text)
        self.assertIn("Answer from the owner: Keep the scope", text)



class TestParkedIntegrationQuestion(LoopCase):
    """Owner, 21 Nov 2026 (Q11): a question on the integration branch parks its findings, so
    converged branches keep merging; the owner's answer starts the fix."""
    UNSURE = {"answer": "", "confidence": "low", "change": "product", "needs_owner": True,
              "options": ["End older sessions first", "Stage the transition"], "reason": "A product choice."}
    RECORD = {"issue_id": "Bug-1", "severity": "HIGH", "refs": "a.py:1", "title": "Sessions renew", "branch":
              "loop-integration", "own": True}

    def setUp(self):
        super().setUp()
        self.driver = LoopDriver(self.coordinator)
        self.report = self.tmp / "report.md"
        self.report.write_text("- [HIGH] F1: a.py:1 - Sessions renew. Why.")
        self.tip = SHA
        self.closing = []
        self.patches = [mock.patch.object(issue_hub, "carried", lambda *a, **k: [dict(self.RECORD)]),
                        mock.patch.object(issue_hub, "close_fixed_later",
                                          lambda coordinator, project, branch, evidence, **options:
                                          self.closing.append((project, branch, evidence))),
                        mock.patch.object(LoopDriver, "_integration_tip", lambda d, p, b: self.tip),
                        mock.patch.object(loop_questions.loop_git, "local_checkout", lambda *a: str(self.tmp)),
                        mock.patch.object(loop_questions.loop_git, "fetch", lambda *a: None),
                        mock.patch.object(loop_questions.loop_git, "remote_sha", lambda *a: self.tip)]
        for patcher in self.patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        scenario_runs.enqueue(self.coordinator, "loop", "default", "loop-integration", sha=SHA,
                              start_event="integration_fix",
                              context={"head_sha": SHA, "report_path": str(self.report), "hub_records": {"F1": "Bug-1"}})
        self.task = scenario_runs.claim(self.coordinator, "fixer")

    def ask(self):
        with mock.patch.object(loop_questions, "ask_chief", return_value=dict(self.UNSURE)):
            self.driver._answer_question(self.task, {"question": QUESTION, "bot": "ada", "plan_id": "P-1",
                                                     "wip": {"patch": "/x/wip.patch", "base_sha": SHA}})
        return scenario_runs.get(self.coordinator, self.task["run_id"])

    def card(self):
        return [e for e in conversation.entries(self.coordinator.db, "default") if e["kind"] == "decision"][-1]

    def test_merges_go_on_while_the_question_waits_and_the_answer_starts_the_fix(self):
        run = self.ask()
        self.assertEqual(run["state"], "DONE")
        trust = scenario_runs.trust(self.coordinator, "loop", "default", "loop-integration")
        self.assertEqual((bool(trust["trusted"]), trust["sha"]), (True, SHA))
        # converged but for the parked record: the branch's fixed records close (owner, 22 Nov 2026)
        self.assertEqual([(p, b, SHA in e) for p, b, e in self.closing], [("default", "loop-integration", True)])
        self.assertTrue(self.driver._merge_allowed({"scenario": "loop", "project": "default"}))
        self.assertEqual(loop_adapters.carried_records(self.coordinator, self.task), [])   # parked
        waiting = loop_questions.waiting(self.coordinator, "default")
        self.assertEqual([(w["branch"], w["parked"]) for w in waiting], [("loop-integration", ["Bug-1"])])
        self.tip = "b" * 40                                    # a converged branch merged meanwhile
        chief_actions.carry_out(self.coordinator, "default", self.card()["decision"]["options"][0]["action"])
        fix = next(r for r in scenario_runs.list_runs(self.coordinator, "default") if r["state"] == "QUEUED")
        self.assertEqual((fix["subject"], fix["event"], fix["context"]["head_sha"]),
                         ("loop-integration", "integration_fix", "b" * 40))
        self.assertEqual(fix["context"]["fixer_answer"]["answer"], "End older sessions first")
        self.assertEqual(fix["context"]["report_path"], str(self.report))
        self.assertIsNone(fix["context"]["resume_from"], "the saved work was for the older tip")
        self.assertFalse(scenario_runs.trust(self.coordinator, "loop", "default", "loop-integration")["trusted"])
        self.assertEqual([r["issue_id"] for r in loop_adapters.carried_records(self.coordinator, self.task)], ["Bug-1"])
        self.assertEqual(loop_questions.waiting(self.coordinator, "default"), [])

    def test_an_answer_in_the_owners_words_reaches_the_card_named_not_an_older_parked_question(self):
        # 24 Nov 2026: a parked question and an owner decision waited on the same branch; the
        # owner's answer to the decision, named by branch, went to the parked question
        self.ask()
        decision_run = scenario_runs.enqueue(self.coordinator, "loop", "default", "loop-integration", sha=SHA,
                                             start_event="integration_review")
        with self.coordinator._lock:
            self.coordinator.db.execute("UPDATE scenario_runs SET state = 'PAUSED' WHERE id = ?", (decision_run["id"],))
            self.coordinator.db.commit()
        card = {"question": "How should the rules describe the check?", "what": "w", "details": "d",
                "recommended": "r", "options": [{"label": "Coordinator", "impact": "i", "answer": "a"},
                                                {"label": "Both", "impact": "i", "answer": "b"}]}
        loop_questions.ask_decision(self.coordinator, {"run_id": decision_run["id"], "project": "default",
                                                       "branch": "loop-integration", "scenario": "loop",
                                                       "event": "integration_review"}, card, None)
        decision_card = self.card()
        cards = loop_questions.lane_cards(self.coordinator, "default")
        self.assertEqual(sorted(c["kind"] for c in cards), ["fixer question", "owner decision"])
        words = "Classify the cloud check as coordinator-run."
        # named by branch alone: two questions wait there, so the Chief asks which
        chief_actions.apply(self.coordinator, "default", [{"type": "answer_fixer_question",
                                                           "branch": "loop-integration", "answer": words}], "")
        self.assertEqual(scenario_runs.get(self.coordinator, decision_run["id"])["state"], "PAUSED")
        self.assertEqual([w["parked"] for w in loop_questions.waiting(self.coordinator, "default")], [["Bug-1"]])
        # named by card: the decision runs again with the owner's words; the parked question still waits
        chief_actions.apply(self.coordinator, "default", [{"type": "answer_fixer_question", "card_id": decision_card["id"],
                                                           "branch": "loop-integration", "answer": words}], "")
        run = scenario_runs.get(self.coordinator, decision_run["id"])
        self.assertEqual((run["state"], run["context"]["owner_answer"]["answer"]), ("QUEUED", words))
        self.assertEqual([w["parked"] for w in loop_questions.waiting(self.coordinator, "default")], [["Bug-1"]])
        self.assertTrue(conversation.get(self.coordinator.db, decision_card["id"])["decision"]["resolved"])

    def test_an_answer_while_the_branch_is_in_review_reaches_its_next_fix_once(self):
        self.ask()
        scenario_runs.enqueue(self.coordinator, "loop", "default", "loop-integration", sha=SHA,
                              start_event="integration_review")          # a merge queued its review
        chief_actions.carry_out(self.coordinator, "default", self.card()["decision"]["options"][1]["action"])
        self.assertEqual([r["issue_id"] for r in loop_adapters.carried_records(self.coordinator, self.task)], ["Bug-1"])
        fix_task = {**self.task, "context": {"report_path": str(self.report)}}
        with mock.patch.object(loop_adapters, "_start_plan", return_value="P-2") as start:
            loop_adapters.start_fix(self.coordinator, fix_task, "ada")
            loop_adapters.start_fix(self.coordinator, fix_task, "ada")
        # the reply to the stopped attempt is given once; the answer itself stays among the
        # project's decisions in every later prompt (owner, 2 Dec 2026)
        reply = "Your previous attempt stopped before pushing and asked"
        self.assertIn(reply, start.call_args_list[0].args[2])
        self.assertNotIn(reply, start.call_args_list[1].args[2])
        # the decisions reach the fix as the file the worker writes into its worktree
        seed = json.loads((self.coordinator.plan_dir("P-2") / "J1" / "seed.json").read_text())
        self.assertIn("Stage the transition", seed[loop_adapters.decisions_path()])
        self.assertIn(loop_adapters.decisions_path(), start.call_args_list[1].args[2])

    def test_an_answer_during_a_merge_waits_for_the_fix_after_it(self):
        self.ask()
        scenario_runs.enqueue(self.coordinator, "loop", "default", "task-merging", sha=SHA, start_event="merge")
        scenario_runs.claim(self.coordinator, "merger")                   # the merge is running
        chief_actions.carry_out(self.coordinator, "default", self.card()["decision"]["options"][0]["action"])
        said = [e["text"] for e in conversation.entries(self.coordinator.db, "default") if e["kind"] == "chief"]
        thanks = [s for s in said if s.startswith("Thank you.")]   # the Chief's own reply may follow
        self.assertIn("**loop-integration** continues", thanks[-1], "the answer is confirmed for its own branch")
        runs = [r for r in scenario_runs.list_runs(self.coordinator, "default") if r["subject"] == "loop-integration"]
        self.assertEqual([r["state"] for r in runs], ["DONE"], "no fix starts against the moving branch")
        self.assertEqual([r["issue_id"] for r in loop_adapters.carried_records(self.coordinator, self.task)], ["Bug-1"])
        with mock.patch.object(loop_adapters, "_start_plan", return_value="P-2") as start:
            loop_adapters.start_fix(self.coordinator, {**self.task, "context": {"report_path": str(self.report)}}, "ada")
        self.assertIn("End older sessions first", start.call_args.args[2])

    def test_the_run_waits_as_before_when_the_branch_moved_or_no_record_carries_it(self):
        self.tip = "c" * 40
        self.assertEqual(self.ask()["state"], "PAUSED")
        self.assertTrue(loop_questions.waiting(self.coordinator, "default"))


class TestChiefRule(LoopCase):
    def verdict(self, answer):
        message = json.dumps(answer)
        run = AgentRun(argv=[], exit_code=0, stdout=message, stderr="", message=message, timed_out=False)
        task = {"project": "default", "branch": "demo", "context": {}}
        with mock.patch.object(loop_questions.loop_git, "local_checkout", return_value=str(self.tmp)), \
                mock.patch.object(harness_limits, "run_agent", return_value=run):
            return loop_questions.ask_chief(self.coordinator, task, "Ada", QUESTION)

    def test_a_confident_answer_that_changes_nothing_needs_no_owner(self):
        self.assertFalse(self.verdict({"answer": "Push.", "confidence": "high", "change": "none"})["needs_owner"])

    def test_a_change_of_product_architecture_or_process_always_goes_to_the_owner(self):
        understood = {"asks": "Whether totals round per row.", "facts": "The total sums rounded rows.", "clear": True}
        self.assertTrue(self.verdict({"understood": understood, "answer": "Push.", "confidence": "high",
                                      "change": "process"})["needs_owner"])
        self.assertTrue(self.verdict({"understood": understood, "answer": "Push.", "confidence": "low",
                                      "change": "none"})["needs_owner"])

    def test_a_question_the_chief_did_not_understand_goes_back_to_the_fixer_not_to_the_owner(self):
        # owner, 5 Dec 2026: "make the chief of staff stop passing questions without understanding what it is"
        for understood in ({"asks": "Something about rules.", "facts": "", "clear": True},
                           {"asks": "Something about rules.", "facts": "Read the rules.", "clear": False}, None):
            verdict = self.verdict({"understood": understood, "answer": "", "confidence": "low", "change": "process"})
            self.assertFalse(verdict["needs_owner"])
            self.assertIn("ask it again in your final message with: what you found", verdict["answer"])


class TestPriority(LoopCase):
    def test_branches_with_more_cycles_go_first_until_the_priority_restarts(self):
        driver = LoopDriver(self.coordinator)
        for branch, cycles in (("new", 0), ("busy", 2), ("long", 5)):
            run = scenario_runs.enqueue(self.coordinator, "loop", "default", branch, sha=SHA)
            with self.coordinator._lock:
                self.coordinator.db.execute("UPDATE scenario_runs SET context_json = ? WHERE id = ?",
                                            (json.dumps({"cycles": cycles}), run["id"]))
                self.coordinator.db.commit()
        order = [scenario_runs.claim(self.coordinator, "review", priority=driver._priority)["branch"]
                 for _ in range(3)]
        self.assertEqual(order, ["busy", "new", "long"])   # 5 cycles: back to the start, then the oldest


class TestBranchHistory(QuestionCase):
    def test_the_history_shows_reviews_with_findings_and_the_questions_asked(self):
        from starlette.testclient import TestClient
        from tessallite_bot.web.app import create_app
        self.answer({"answer": "Push.", "confidence": "high", "change": "none", "options": [],
                     "reason": "CLAUDE.md", "needs_owner": False})
        report = self.tmp / "report.md"
        report.write_text("- [HIGH] F1: a.py:3 - Lost filter. Why.\n- [LOW] F2: b.py:9 - Typo. Why.\n"
                          f"REVIEW_SEVERITIES: CRITICAL=0 HIGH=1 MEDIUM=0 LOW=1 REVIEW_SHA: {SHA}")
        review = scenario_runs.claim(self.coordinator, "fixer")   # the requeued fix step
        scenario_runs.complete(self.coordinator, review["run_id"], review["claim_token"], "pushed",
                               {"pushed_sha": "b" * 40, "previous_sha": SHA})
        review = scenario_runs.claim(self.coordinator, "review")
        scenario_runs.complete(self.coordinator, review["run_id"], review["claim_token"], "reported",
                               {"plan_id": "P-3", "report": str(report),
                                "counts": {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 0, "LOW": 1}})
        client = TestClient(create_app(self.coordinator.config, self.coordinator))
        h = client.get("/api/loop/history", params={"project": "default", "routine": "loop", "branch": "demo"}).json()
        self.assertEqual(h["summary"]["reviews"], 1)
        self.assertEqual(h["summary"]["findings"]["HIGH"], 1)
        self.assertEqual((h["summary"]["questions"], h["summary"]["fixes_pushed"]), (1, 1))
        reviewed = next(e for e in h["entries"] if e.get("outcome") == "reported")
        self.assertEqual([f["id"] for f in reviewed["findings"]], ["F1", "F2"])
        board = client.get("/api/operations", params={"project": "default"}).json()["loop"]
        self.assertEqual(board[0]["series"], [{"CRITICAL": 0, "HIGH": 1, "MEDIUM": 0, "LOW": 1}])
