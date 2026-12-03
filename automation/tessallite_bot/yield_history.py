"""The history a looping lane takes to the end of the queue (owner, 3 Dec 2026: "shipped to the end
of the queue with proper history, what worked, what tried, what failed, alert that this lane
exceeded the max rounds of review").

Built only from what the run recorded: each review's findings (from its report file, or its
finding ids when the file is gone), the Chief of Staff's note for each fix and each fixer's push.
A finding id the reviewer keeps across rounds (F5 in round 2 is F5 in round 4) makes the three
lists: findings that appeared and are gone (worked), the notes and pushes of each round (tried),
and the findings of the last review with how many reviews they appeared in (failed).
"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

__all__ = ["build"]

FINDING = re.compile(r"^\s*-\s*\[(CRITICAL|HIGH|MEDIUM|LOW)\]\s*(F\d+):\s*(.+)$", re.M)
LIMIT = 6000   # characters: the history rides in the run context (64 KB) and in the fix prompt


def _findings(evidence: dict[str, Any]) -> dict[str, tuple[str, str]]:
    """{finding id: (severity, first sentence)} of one review."""
    path = Path(str(evidence.get("report") or ""))
    try:
        text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    except OSError:
        text = ""
    found = {fid: (sev, re.split(r"(?<=[.!?])\s", rest.strip(), maxsplit=1)[0][:220])
             for sev, fid, rest in FINDING.findall(text)}
    for fid in (evidence.get("hub_records") or {}):
        found.setdefault(fid, ("?", f"record {evidence['hub_records'][fid]}"))
    return found


def _counts(counts: dict[str, Any] | None) -> str:
    counts = counts or {}
    return " ".join(f"{k}={counts.get(k, 0)}" for k in ("CRITICAL", "HIGH", "MEDIUM", "LOW"))


def build(db: sqlite3.Connection, run_id: int, rounds: int, limit: int) -> str:
    """The lane's history as plain Markdown lines; '' when the run recorded no review."""
    rows = db.execute("SELECT utc, outcome, evidence_json FROM scenario_history WHERE run_id = ? ORDER BY id",
                      (run_id,)).fetchall()
    reviews: list[tuple[str, dict[str, tuple[str, str]], dict[str, Any]]] = []
    tried: list[str] = []
    for utc, outcome, evidence_json in rows:
        evidence = json.loads(evidence_json or "{}")
        if isinstance(evidence.get("counts"), dict) and evidence.get("report") and outcome == "reported":
            reviews.append((utc, _findings(evidence), evidence["counts"]))
        elif evidence.get("decision") == "needs_fix" and evidence.get("note"):
            tried.append(f"- Round {len(reviews)} ({utc[5:16]} UTC), review {_counts(reviews[-1][2]) if reviews else ''}: "
                         f"the Chief asked: {' '.join(str(evidence['note']).split())[:400]}")
        elif outcome == "pushed" and evidence.get("pushed_sha"):
            tried.append(f"  - {evidence.get('bot') or 'a fixer'} pushed {str(evidence['pushed_sha'])[:10]}")
    if not reviews:
        return ""
    seen: dict[str, list[int]] = {}
    title: dict[str, tuple[str, str]] = {}
    for index, (_, found, _) in enumerate(reviews, 1):
        for fid, facts in found.items():
            seen.setdefault(fid, []).append(index)
            title[fid] = facts
    last = set(reviews[-1][1])
    worked = [f"- {fid} [{title[fid][0]}] closed after review {max(seen[fid])}: {title[fid][1]}"
              for fid in sorted(seen, key=lambda f: int(f[1:])) if fid not in last]
    failed = [f"- {fid} [{title[fid][0]}] in {len(seen[fid])} of {len(reviews)} reviews: {title[fid][1]}"
              for fid in sorted(last, key=lambda f: (-len(seen[f]), int(f[1:])))]
    head = [f"ALERT: this lane exceeded the maximum review rounds: {rounds} fix rounds without converging "
             f"(the limit is {limit}). It went to the end of its queue group.",
             f"Reviews: {len(reviews)}; first {_counts(reviews[0][2])}, last {_counts(reviews[-1][2])}.",
             "", "What worked (findings closed):", *(worked or ["- none"]),
             "", "What failed (findings still open, most recurring first):", *(failed or ["- none"]),
             "", "What was tried (each round):"]
    room = LIMIT - len("\n".join(head)) - 40
    kept: list[str] = []
    for line in reversed(tried):   # the newest rounds are kept when the history is long
        if room - len(line) - 1 < 0:
            kept.insert(0, "- (earlier rounds cut)")
            break
        kept.insert(0, line)
        room -= len(line) + 1
    return "\n".join(head + kept)[:LIMIT]
