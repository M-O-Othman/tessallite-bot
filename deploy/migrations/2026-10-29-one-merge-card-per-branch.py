"""Replace the open one-card-per-file merge decisions with one card per branch (29 Oct 2026).

For every run paused at its merge with an open merge question: the notes of each file are read
back from its old card, kept on the run (the Chief of Staff's facts), the old cards are marked
replaced, and one new card for the branch is posted (merge_owner.ask_files' card).
Stop the service first.  Usage, in the bot's environment:
    python 2026-10-29-one-merge-card-per-branch.py STATE.sqlite3
Running it twice changes nothing: a run whose question already has notes is left alone.
"""
import json, re, sqlite3, sys
from datetime import datetime, timezone

from tessallite_bot import conversation, loop_adapters
from tessallite_bot.config import load_config

OLD = re.compile(r"change `(?P<file>[^`]+)` in ways that contradict each other: (?P<why>.*?)\n\n"
                 r"- [^:\n]+: (?P<branch_side>.*?)\n- [^:\n]+: (?P<integration_side>.*?)\n", re.S)


def main(path: str) -> None:
    texts = loop_adapters.settings()["merge_owner"]
    chief = load_config().chief.display_name
    chars = int(texts["note_chars"])
    db = sqlite3.connect(path)
    now = datetime.now(timezone.utc).isoformat()
    runs = db.execute("SELECT id, project, subject, context_json FROM scenario_runs WHERE state = 'PAUSED' "
                      "AND json_extract(context_json, '$.merge_question') IS NOT NULL").fetchall()
    for run_id, project, branch, context_json in runs:
        context = json.loads(context_json)
        question = context["merge_question"]
        if question.get("notes"):
            continue
        decided = context.get("merge_resolutions") or {}
        notes, cards, target = {}, [], "the integration branch"
        for entry_id, text, details, decision in db.execute(
                "SELECT id, text, details_json, decision_json FROM conversation_entries WHERE kind = 'decision'"):
            details, decision = json.loads(details or "{}"), json.loads(decision or "{}")
            if details.get("run_id") != run_id or "file" not in details or decision.get("resolved"):
                continue
            found = OLD.search(text + "\n")
            if found:
                notes[found["file"]] = {k: found[k].strip()[:chars] for k in ("why", "branch_side", "integration_side")}
                target = re.search(r"\*\*[^*]+\*\* and \*\*(?P<t>[^*]+)\*\*", text)["t"]
            cards.append((entry_id, decision))
        files = [f for f in question["files"] if f not in decided]
        if not files:
            continue
        for entry_id, decision in cards:
            decision["resolved"] = {"choice": "regrouped", "utc": now,
                                    "note": "Replaced by one card for the branch"}
            db.execute("UPDATE conversation_entries SET decision_json = ? WHERE id = ?",
                       (json.dumps(decision, sort_keys=True), entry_id))
        question["notes"] = notes
        db.execute("UPDATE scenario_runs SET context_json = ? WHERE id = ?",
                   (json.dumps({**context, "merge_question": question}), run_id))
        names = {"branch": branch, "target": target, "chief": chief}
        empty = {"why": "", "branch_side": "", "integration_side": ""}
        shown = int(texts["files_shown"])
        lines = [texts["deep_line"].strip().format(file=f, **(notes.get(f) or empty), **names) for f in files[:shown]]
        if len(files) > shown:
            lines.append(texts["deep_more"].strip().format(count=len(files) - shown))
        options = [
            {"id": "reconcile", "label": texts["reconcile"].format(**names)[:200],
             "action": {"type": "merge_reconcile", "run_id": run_id}},
            {"id": "branch", "label": texts["keep_branch_all"].format(**names)[:200],
             "action": {"type": "merge_side_all", "run_id": run_id, "side": "branch"}},
            {"id": "integration", "label": texts["keep_integration_all"].format(**names)[:200],
             "action": {"type": "merge_side_all", "run_id": run_id, "side": "integration"}},
            {"id": "change", "label": texts["send_back"].format(**names)[:200],
             "action": {"type": "merge_change", "run_id": run_id}},
        ]
        text = texts["deep_files"].strip().format(count=len(files), files="\n".join(lines),
                                                  reason=question.get("reason") or "", **names)
        conversation.append(db, project, "decision", text, decision={"options": options},
                            details={"branch": branch, "files": files, "run_id": run_id})
        print(f"{branch}: {len(cards)} card(s) replaced by one for {len(files)} file(s)")
    db.commit()


if __name__ == "__main__":
    main(sys.argv[1])
