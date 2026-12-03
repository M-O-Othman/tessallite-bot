"""Deferred checks that run only after the owner confirms them (owner, 28 Nov 2026).

A fixer lists checks it could not run on the DEFERRED-CHECKS line of its final message.  Those
naming a source in ``owner_confirmed_checks`` (data/loop_prompts.toml; Redshift) become a question
card for the owner: the card shows in the conversation, on the bell and under Needs you, and the
check runs only when the owner presses **Run it** (the Chief of Staff then plans it).  Other
deferred checks stay on the line and in the issue record, as before.

One card per project and source: the owner's answer covers that source's checks in the project,
on every branch, however a fixer words them (owner, 2 Dec 2026: "recorded decisions are project
level (loop level) not branch level"; after the owner kept the Redshift check deferred (#172),
integration-work's fixers reworded it and each wording raised a new card, #175, #176, #178, #179).
A check the owner said to run but no runner can reach stays on the DEFERRED-CHECKS line; it is
not asked again.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import TYPE_CHECKING

from . import conversation

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["confirmable", "raise_cards"]

LINE = re.compile(r"^\W*DEFERRED-CHECKS:\W*(.+)$", re.IGNORECASE | re.MULTILINE)
SEEN_KEY = "deferred_check_cards"


def confirmable(message: str) -> list[str]:
    """The checks on the message's DEFERRED-CHECKS lines that need the owner's confirmation."""
    from . import loop_adapters   # loop_adapters calls this module
    words = [w.lower() for w in loop_adapters.settings().get("owner_confirmed_checks", [])]
    found: list[str] = []
    for line in LINE.findall(message or ""):
        for item in re.split(r";|,(?![^()]*\))|\band\b", line):
            item = item.strip(" .")
            if item and any(w in item.lower() for w in words) and item not in found:
                found.append(item[:400])
    return found


def raise_cards(coordinator: "Coordinator", project: str | None, branch: str, message: str) -> int:
    """One card per new confirmable check of ``branch``; returns how many were raised."""
    from . import loop_adapters
    checks = confirmable(message)
    if not checks:
        return 0
    words = [w.lower() for w in loop_adapters.settings().get("owner_confirmed_checks", [])]
    raised = 0
    with coordinator._lock:
        seen = set(json.loads(conversation.state_get(coordinator.db, SEEN_KEY) or "[]"))
        for check in checks:
            source = next(w for w in words if w in check.lower())
            key = hashlib.sha1(f"{project}|source:{source}".encode()).hexdigest()[:16]
            if key in seen:
                continue
            seen.add(key)
            conversation.append(
                coordinator.db, project, "decision",
                f"**{branch}** left a check that runs only after you confirm it: {check}\n\n"
                "It needs a source the loop does not use on its own. Run it now?",
                decision={"work": branch, "earlier": [], "options": [
                    {"id": "o1", "label": "Run it", "action": {
                        "type": "owner_says",
                        "text": f"Run the deferred check on {branch} now: {check}"}},
                    {"id": "o2", "label": "Keep it deferred", "action": {
                        "type": "owner_says",
                        "text": f"Keep the deferred check on {branch} deferred for now: {check}"}},
                ]})
            raised += 1
        conversation.state_set(coordinator.db, SEEN_KEY, json.dumps(sorted(seen)))
        coordinator.db.commit()
    return raised
