"""Every loop instruction points to the project's governing documents (owner, 2 Dec 2026).

The documents are named from the configuration ([worker] governing_files), never copied, so a
change to them binds the next job.  From 22 Nov the review prompt treated them as one item among
four, and the Chief's decision never had them; these tests keep them from being dropped again.
"""
from __future__ import annotations

import dataclasses
import unittest
import string
from pathlib import Path

from tessallite_bot import loop_adapters
from tessallite_bot.tests.test_chief_case import HIGH, ChiefCase

# every prompt an agent works from: reviewer, Chief of Staff, fixer, change and merge
AGENT_PROMPTS = ("review", "review_repository", "decision", "fix", "fix_owner_change", "change_request",
                 "change_continue", "chief_merge", "fixer_question")
DOCUMENTS = ("docs/architecture/rules-of-engagement.md", "docs/architecture/architecture_tessallite-constitution.md",
             "CLAUDE.md", "docs/decisions/")


class TestGoverningDocuments(ChiefCase):
    def setUp(self):
        super().setUp()
        config = self.coordinator.config
        self.coordinator.config = dataclasses.replace(
            config, worker=dataclasses.replace(config.worker, governing_files=DOCUMENTS))

    def test_every_agent_prompt_names_the_configured_documents(self):
        pointer = loop_adapters.governing(self.coordinator.config)
        for name in AGENT_PROMPTS:
            with self.subTest(prompt=name):
                template = loop_adapters.settings()["prompts"][name]
                fields = {f for _, f, _, _ in string.Formatter().parse(template) if f} - {"governing"}
                rendered = loop_adapters._render(name, **{f: "" for f in fields}, **{"governing": pointer})
                for document in DOCUMENTS:
                    self.assertIn(document, rendered)

    def test_a_prompt_rendered_without_the_documents_fails(self):
        template = loop_adapters.settings()["prompts"]["fix"]
        fields = {f for _, f, _, _ in string.Formatter().parse(template) if f} - {"governing"}
        with self.assertRaises(KeyError):
            loop_adapters._render("fix", **{f: "" for f in fields})

    def test_the_review_judges_by_the_documents_and_a_focus_never_narrows_them(self):
        for name in ("review", "review_repository"):
            with self.subTest(prompt=name):
                template = loop_adapters.settings()["prompts"][name]
                self.assertIn("they are the standard for every finding", template)
                self.assertIn("it never narrows the governing documents", template)

    def test_the_chief_decides_in_a_checkout_and_its_prompt_names_the_documents(self):
        latest = self.reviewed(HIGH, counts={"HIGH": 1})
        seen = {}

        def chief(config, context_for, cwd, env=None):
            from types import SimpleNamespace
            import json
            context = context_for(SimpleNamespace(sandbox_by_mode={}))
            seen.update(prompt=Path(context.prompt_file).read_text(encoding="utf-8"), cwd=cwd, repo=context.repo)
            return None, SimpleNamespace(exit_code=0, timed_out=False,
                                         message=json.dumps({"outcome": "needs_fix", "reason": "r", "note": "n"}))

        from unittest import mock
        from tessallite_bot import harness_limits
        with mock.patch.object(harness_limits, "run_chief", chief):
            loop_adapters.decide(self.coordinator, self.at_assess(latest, {"HIGH": 1}))
        for document in DOCUMENTS:
            self.assertIn(document, seen["prompt"])
        # not the empty decision folder: a checkout where the documents can be read
        self.assertNotIn("decisions", Path(seen["cwd"]).parts)
        self.assertEqual(seen["cwd"], seen["repo"])


class TestWorkingRulesInEveryContainer(unittest.TestCase):
    """The owner's working rules are every agent tool's global instructions on VM 1 (from 29 Oct the
    containers had only the owner-documents rule: no root cause, anti-descoping or test discipline)."""
    DEPLOY = Path(__file__).resolve().parents[3] / "deploy" / "oracle-vm1"

    def test_setup_installs_the_rules_for_every_agent_tool(self):
        rules = (self.DEPLOY / "agent-global-rules.md").read_text(encoding="utf-8")
        for section in ("## Root Cause Discipline", "## Anti-Descoping Protocol", "## Test Discipline",
                        "## Owner documents"):
            self.assertIn(section, rules)
        setup = (self.DEPLOY / "setup.sh").read_text(encoding="utf-8")
        self.assertRegex(setup, r"for f in [^\n]*agent-global-rules\.md")   # copied to the VM
        for target in ("/root/.codex/AGENTS.md", "/root/.claude/CLAUDE.md", "/root/.gemini/GEMINI.md"):
            self.assertIn(target, setup)
