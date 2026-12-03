"""Deferred checks that wait for the owner's confirmation (owner, 28 Nov 2026: Redshift only)."""

from __future__ import annotations

from tessallite_bot import conversation, deferred_checks
from tessallite_bot.tests.test_loop import LoopCase

MESSAGE = ("Done.\nDEFERRED-CHECKS: native Excel KPI refresh, Redshift-backed PostgreSQL compatibility "
           "under #96 and the combined merge gate under #63\nSTEP push: done - pushed")


class TestOwnerConfirmedChecks(LoopCase):
    def test_a_redshift_check_becomes_one_card_and_others_stay_on_the_line(self):
        self.assertEqual(deferred_checks.confirmable(MESSAGE),
                         ["Redshift-backed PostgreSQL compatibility under #96"])
        self.assertEqual(deferred_checks.raise_cards(self.coordinator, "default", "lane/L1-x", MESSAGE), 1)
        cards = [e for e in conversation.entries(self.coordinator.db, "default") if e["kind"] == "decision"]
        self.assertEqual(len(cards), 1)
        self.assertIn("Redshift-backed PostgreSQL compatibility", cards[0]["text"])
        labels = [o["label"] for o in cards[0]["decision"]["options"]]
        self.assertEqual(labels, ["Run it", "Keep it deferred"])
        self.assertIsNone(cards[0]["decision"]["resolved"])   # nothing runs before the owner confirms
        # the same check on a later round of the branch asks nothing again
        self.assertEqual(deferred_checks.raise_cards(self.coordinator, "default", "lane/L1-x", MESSAGE), 0)
        # nor does the same source's check worded differently (#175 and #176 repeated #172)
        reworded = "DEFERRED-CHECKS: owner-deferred Redshift-backed PostgreSQL compatibility under #172\n"
        self.assertEqual(deferred_checks.raise_cards(self.coordinator, "default", "lane/L1-x", reworded), 0)
        # nor on another branch: the owner's decisions are project level
        self.assertEqual(deferred_checks.raise_cards(self.coordinator, "default", "lane/L2-y", reworded), 0)
        # another project asks its own
        self.assertEqual(deferred_checks.raise_cards(self.coordinator, "other", "lane/L2-y", reworded), 1)

    def test_no_card_without_a_redshift_check(self):
        quiet = "DEFERRED-CHECKS: native Excel KPI refresh and Power BI\n"
        self.assertEqual(deferred_checks.raise_cards(self.coordinator, "default", "lane/L1-x", quiet), 0)
        self.assertEqual(deferred_checks.raise_cards(self.coordinator, "default", "lane/L1-x", "no line"), 0)
