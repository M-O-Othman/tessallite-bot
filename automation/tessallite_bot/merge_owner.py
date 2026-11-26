"""The owner's decisions around a merge into the integration branch (owner, 28 Oct 2026).

* A deep conflict: one decision card per branch, naming every deep file (28 Oct: a card per
  file put 28 cards in the chat for five merges).  The owner lets the Chief of Staff reconcile
  both sides in the merge, keeps the branch's or the integration branch's version of every
  file, or sends the branch back for a change they describe.  The run waits at its merge step;
  once decided it is queued again and the Chief of Staff completes the merge.  ``choose``
  still settles one file (the cards posted before the change).  A change sends it on the merge step's ``change_requested`` outcome
  (a fixer makes only that change; then only the change is reviewed).
* A branch that changes one of the owner's documents (``owner_documents`` of the repository:
  the constitution, the rules of engagement, the agent instructions, recorded decisions, plans):
  nothing merges until the owner allows the change, has a fixer undo it, or sends the branch back
  for a change they describe (owner, 22 Nov 2026).
* The integration branch that has not converged in ``max_integration_cycles`` fix rounds: the
  owner trusts it as it is, or gives it another round.

Texts: data/loop_prompts.toml [merge_owner].
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from . import conversation, events, loop_adapters, loop_questions, qa_ledger, scenario_runs

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["accept", "allow_owner_documents", "ask_files", "undo_owner_documents", "choose", "choose_all", "reconcile", "request_change", "change_pending", "waiting", "ask_not_converged",
           "another_round", "trust_as_is"]

CHANGE_OUTCOME = "change_requested"


def _texts() -> dict[str, str]:
    return loop_adapters.settings()["merge_owner"]


def _say(coordinator: "Coordinator", project: str, kind: str, text: str, **extra: Any) -> None:
    with coordinator._lock:
        conversation.append(coordinator.db, project, kind, text, **extra)
        coordinator.db.commit()


def _decide(coordinator: "Coordinator", project: str, branch: str, text: str,
            options: list[dict[str, Any]], details: dict[str, Any]) -> None:
    """Post a decision card as a plain stand-alone question the Chief writes from the software's
    text, with the same choices; the software's own card when the Chief cannot (owner, 30 Oct)."""
    plain = loop_questions.plain_card(coordinator, project, branch, text, options)
    if plain:
        text, options = plain
    _say(coordinator, project, "decision", text, decision={"options": options}, details=details)


def _note(item: dict[str, Any], chars: int) -> dict[str, str]:
    return {key: str(item.get(key) or "")[:chars] for key in ("why", "branch_side", "integration_side")}


def ask_files(coordinator: "Coordinator", task: dict[str, Any], evidence: dict[str, Any]) -> None:
    """Record the open question on the claimed run, post one card for all its deep files, then wait."""
    if evidence.get("owner_documents"):
        _ask_owner_documents(coordinator, task, evidence)
        return
    texts = _texts()
    target, branch = evidence["target"], task["branch"]
    files = evidence["files"]
    chars = int(texts["note_chars"])
    scenario_runs.attach(coordinator, task["run_id"], task["claim_token"], {"merge_question": {
        "files": [f["file"] for f in files], "reason": evidence.get("reason", ""),
        "notes": {f["file"]: _note(f, chars) for f in files}, "confirm": bool(evidence.get("confirm")),
        "source_sha": evidence.get("source_sha"), "target_sha": evidence.get("start_sha")}, "merge_reconcile": None,
        # what the Chief resolved stays resolved while the owner decides the rest
        "merge_saved": evidence.get("saved"),
        "merge_flag": {"problem": evidence.get("reason", ""), "also_changed": evidence.get("also_changed") or [],
                       "source_sha": evidence.get("source_sha")} if evidence.get("confirm") else None})
    names = {"branch": branch, "target": target, "chief": coordinator.config.chief.display_name}
    shown = int(texts["files_shown"])
    lines = [texts["deep_line"].strip().format(file=f["file"], **_note(f, chars), **names) for f in files[:shown]]
    if len(files) > shown:
        lines.append(texts["deep_more"].strip().format(count=len(files) - shown))
    run_id = task["run_id"]
    if evidence.get("confirm"):
        _ask_confirmation(coordinator, task, evidence, names, texts)
        return
    card = texts["unfinished"] if evidence.get("unfinished") else texts["deep_files"]
    _decide(coordinator, task["project"], branch, card.strip().format(
        count=len(files), files="\n".join(lines), reason=evidence.get("reason") or "", **names),
        [
            {"id": "reconcile", "label": texts["reconcile"].format(**names)[:200],
             "action": {"type": "merge_reconcile", "run_id": run_id}},
            {"id": "branch", "label": texts["keep_branch_all"].format(**names)[:200],
             "action": {"type": "merge_side_all", "run_id": run_id, "side": "branch"}},
            {"id": "integration", "label": texts["keep_integration_all"].format(**names)[:200],
             "action": {"type": "merge_side_all", "run_id": run_id, "side": "integration"}},
            {"id": "change", "label": texts["send_back"].format(**names)[:200],
             "action": {"type": "merge_change", "run_id": run_id}},
        ], {"branch": branch, "files": [f["file"] for f in files], "run_id": run_id})
    scenario_runs.pause(coordinator, task["run_id"], task["claim_token"],
                        "waiting for the owner to decide the merge conflict")
    with coordinator._lock:
        events.record(coordinator.db, "merge_owner_asked", repository=task["project"], branch=branch,
                      scenario=task["scenario"], run_id=task["run_id"], files=[f["file"] for f in files])
        coordinator.db.commit()


def _ask_owner_documents(coordinator: "Coordinator", task: dict[str, Any], evidence: dict[str, Any]) -> None:
    """The branch changes the owner's documents: one card, and the run waits at its merge step."""
    texts = _texts()
    run_id, branch, documents = task["run_id"], task["branch"], evidence["owner_documents"]
    scenario_runs.attach(coordinator, run_id, task["claim_token"], {"merge_question": {
        "files": documents, "reason": texts["owner_documents_reason"], "notes": {}, "confirm": False,
        "owner_documents": True, "source_sha": evidence.get("source_sha"), "target_sha": evidence.get("start_sha")}})
    names = {"branch": branch, "target": evidence["target"], "chief": coordinator.config.chief.display_name}
    shown = int(texts["files_shown"])
    lines = [f"- `{path}`" for path in documents[:shown]]
    if len(documents) > shown:
        lines.append(texts["deep_more"].strip().format(count=len(documents) - shown))
    _decide(coordinator, task["project"], branch, texts["owner_documents"].strip().format(
        count=len(documents), files="\n".join(lines), **names),
        [
            {"id": "undo", "label": texts["owner_documents_undo"].format(**names)[:200],
             "action": {"type": "merge_owner_documents_undo", "run_id": run_id}},
            {"id": "allow", "label": texts["owner_documents_allow"].format(**names)[:200],
             "action": {"type": "merge_owner_documents_allow", "run_id": run_id}},
            {"id": "change", "label": texts["send_back"].format(**names)[:200],
             "action": {"type": "merge_change", "run_id": run_id}},
        ], {"branch": branch, "files": documents, "run_id": run_id})
    scenario_runs.pause(coordinator, run_id, task["claim_token"],
                        "waiting for the owner to decide the change to their documents")
    with coordinator._lock:
        events.record(coordinator.db, "merge_owner_asked", repository=task["project"], branch=branch,
                      scenario=task["scenario"], run_id=run_id, files=documents, owner_documents=True)
        coordinator.db.commit()


def _owner_documents_run(coordinator: "Coordinator", run_id: int) -> tuple[dict[str, Any], dict[str, Any]]:
    run = _waiting_run(coordinator, run_id)
    question = run["context"]["merge_question"]
    if not question.get("owner_documents"):
        raise ValueError(f"{run['subject']} is not waiting for a decision on the owner's documents")
    return run, question


def allow_owner_documents(coordinator: "Coordinator", run_id: int) -> str:
    """The owner allowed this commit's changes to their documents: the merge goes ahead.  A later
    commit on the branch is a new state and is asked about again."""
    run, question = _owner_documents_run(coordinator, run_id)
    scenario_runs.requeue(coordinator, run_id, {"owner_documents_allowed": question.get("source_sha"),
                                                "merge_question": None})
    _answered(coordinator, run_id, _texts()["owner_documents_allow"].format(branch=run["subject"]))
    return _texts()["owner_documents_allowed"].format(branch=run["subject"])


def undo_owner_documents(coordinator: "Coordinator", run_id: int) -> str:
    """The owner refused the changes to their documents: a fixer restores them and keeps the rest."""
    _run, question = _owner_documents_run(coordinator, run_id)
    files = "\n".join(f"- {path}" for path in question["files"])
    return request_change(coordinator, run_id, _texts()["owner_documents_change"].strip().format(files=files))


def _ask_confirmation(coordinator: "Coordinator", task: dict[str, Any], evidence: dict[str, Any],
                      names: dict[str, str], texts: dict[str, str]) -> None:
    """A judgement call on a finished merge: the owner confirms it as it is, has the Chief change
    it, or sends the branch back.  Nothing is merged until they choose."""
    run_id = task["run_id"]
    _decide(coordinator, task["project"], task["branch"], texts["confirm"].strip().format(
        flag=evidence.get("reason") or "", view=evidence.get("chief_view") or "", **names),
        [
            {"id": "accept", "label": texts["confirm_accept"].format(**names)[:200],
             "action": {"type": "merge_accept", "run_id": run_id}},
            {"id": "reconcile", "label": texts["confirm_fix"].format(**names)[:200],
             "action": {"type": "merge_reconcile", "run_id": run_id}},
            {"id": "change", "label": texts["send_back"].format(**names)[:200],
             "action": {"type": "merge_change", "run_id": run_id}},
        ], {"branch": task["branch"], "run_id": run_id})
    scenario_runs.pause(coordinator, run_id, task["claim_token"], "waiting for the owner to confirm the merge")
    with coordinator._lock:
        events.record(coordinator.db, "merge_owner_asked", repository=task["project"], branch=task["branch"],
                      scenario=task["scenario"], run_id=run_id, files=[], confirm=True)
        coordinator.db.commit()


def accept(coordinator: "Coordinator", run_id: int) -> str:
    """The owner confirmed the flagged merge as the Chief left it: it is committed as it is."""
    run = _waiting_run(coordinator, run_id)
    flag = run["context"].get("merge_flag")
    if not flag:
        raise ValueError(f"{run['subject']} has no merge waiting for a confirmation")
    scenario_runs.requeue(coordinator, run_id, {"merge_accepted": flag, "merge_question": None, "merge_flag": None})
    return _texts()["confirmed"].format(branch=run["subject"], chief=coordinator.config.chief.display_name)


def _waiting_run(coordinator: "Coordinator", run_id: int) -> dict[str, Any]:
    run = scenario_runs.get(coordinator, run_id)
    if run["state"] != "PAUSED" or not run["context"].get("merge_question"):
        raise ValueError(f"{run['subject']} is not waiting for a merge decision")
    return run


def choose(coordinator: "Coordinator", run_id: int, path: str, side: str) -> str:
    """The owner kept one side of a file; returns what to tell them."""
    if side not in ("branch", "integration"):
        raise ValueError("a side is the branch's or the integration branch's")
    run = _waiting_run(coordinator, run_id)
    question = run["context"]["merge_question"]
    if path not in question["files"]:
        raise ValueError(f"{path} is not one of the files waiting for a decision")
    chosen = {**(run["context"].get("merge_resolutions") or {}), path: side}
    left = [f for f in question["files"] if f not in chosen]
    texts = _texts()
    if left:
        scenario_runs.update_paused(coordinator, run_id, {"merge_resolutions": chosen})
        rest = texts["left_some"].format(count=len(left), branch=run["subject"])
    else:
        scenario_runs.requeue(coordinator, run_id, {"merge_resolutions": chosen, "merge_question": None})
        rest = texts["left_none"].format(branch=run["subject"])
    return texts["recorded"].format(file=path, left=rest)


def choose_all(coordinator: "Coordinator", run_id: int, side: str) -> str:
    """The owner kept one side of every file still open; the merge goes ahead with them."""
    if side not in ("branch", "integration"):
        raise ValueError("a side is the branch's or the integration branch's")
    run = _waiting_run(coordinator, run_id)
    chosen = {**{f: side for f in run["context"]["merge_question"]["files"]},
              **(run["context"].get("merge_resolutions") or {})}
    scenario_runs.requeue(coordinator, run_id, {"merge_resolutions": chosen, "merge_question": None})
    return _texts()["left_none"].format(branch=run["subject"])


def reconcile(coordinator: "Coordinator", run_id: int, guidance: str = "") -> str:
    """The owner let the Chief of Staff reconcile the deep files in the merge, keeping both intents;
    the integration branch's review after the merge checks the result.  ``guidance`` is the owner's
    decision for the merge in their words, which the merge follows (owner, 30 Oct)."""
    run = _waiting_run(coordinator, run_id)
    question = run["context"]["merge_question"]
    open_files = [f for f in question["files"] if f not in (run["context"].get("merge_resolutions") or {})]
    flag = run["context"].get("merge_flag") or {}
    # after a confirmation card, "fix it" hands Elkabeer the flagged problem with its saved work
    scenario_runs.requeue(coordinator, run_id, {"merge_reconcile": open_files, "merge_question": None,
                                                "merge_flag": None, "merge_accepted": None,
                                                "merge_fix": flag.get("problem") or None,
                                                "merge_guidance": guidance.strip()[:4000] or None})
    _answered(coordinator, run_id, guidance.strip() or "Reconcile the files, keeping both intents.")
    return _texts()["reconciling"].format(branch=run["subject"], chief=coordinator.config.chief.display_name)


def _answered(coordinator: "Coordinator", run_id: int, words: str) -> None:
    """The owner's words for a waiting merge answer its open question in the ledger."""
    with coordinator._lock:
        if conversation.answer_run(coordinator.db, run_id, qa_ledger.OWNER, words):
            coordinator.db.commit()


def change_pending(coordinator: "Coordinator", run_id: int) -> str:
    """The owner pressed "Send back": they describe the change in the chat next."""
    run = _waiting_run(coordinator, run_id)
    return _texts()["ask_change"].format(branch=run["subject"])


def request_change(coordinator: "Coordinator", run_id: int, change: str) -> str:
    """The owner's change for a branch waiting at its merge: a fixer makes it."""
    change = change.strip()
    if not change:
        raise ValueError("the change needs a description")
    run = _waiting_run(coordinator, run_id)
    step = next((s for s in run["snapshot"]["steps"] if s["event"] == run["event"]), None)
    target = (step or {}).get("outcomes", {}).get(CHANGE_OUTCOME)
    if not target or target.startswith("$"):
        raise ValueError(f"the merge step of this routine has no {CHANGE_OUTCOME} outcome leading to a fixer")
    scenario_runs.requeue(coordinator, run_id, {
        "owner_change": change[:4000], "merge_question": None, "merge_resolutions": None, "merge_saved": None,
        "merge_flag": None, "merge_accepted": None, "merge_fix": None,
        "merge_guidance": None},
        event=target, outcome=CHANGE_OUTCOME)
    _answered(coordinator, run_id, change)
    return _texts()["change_sent"].format(branch=run["subject"])


def waiting(coordinator: "Coordinator", project: str | None) -> list[dict[str, Any]]:
    """Branches waiting for the owner's merge decision (facts for the Chief of Staff)."""
    with coordinator._lock:
        rows = coordinator.db.execute(
            "SELECT id FROM scenario_runs WHERE state = 'PAUSED' "
            "AND json_extract(context_json, '$.merge_question') IS NOT NULL"
            + (" AND project = ?" if project else ""), (project,) if project else ()).fetchall()
    found = []
    for row in rows:
        run = scenario_runs.get(coordinator, row["id"])
        question = run["context"]["merge_question"]
        decided = run["context"].get("merge_resolutions") or {}
        notes = question.get("notes") or {}
        found.append({"run_id": run["id"], "branch": run["subject"],
                      "files_waiting": [f for f in question["files"] if f not in decided],
                      "notes": {f: notes[f] for f in question["files"] if f in notes and f not in decided},
                      "reason": question.get("reason", "")})
    return found


def ask_not_converged(coordinator: "Coordinator", task: dict[str, Any], rounds: int, still_open: int) -> None:
    """The integration branch did not converge: the owner trusts it as it is or gives another round."""
    texts = _texts()
    _decide(coordinator, task["project"], task["branch"], texts["not_converged"].strip().format(
        branch=task["branch"], rounds=rounds, open=still_open),
        [
            {"id": "round", "label": texts["another_round"], "action": {"type": "integration_round",
                                                                        "run_id": task["run_id"]}},
            {"id": "trust", "label": texts["trust_as_is"], "action": {"type": "integration_trust_as_is",
                                                                      "run_id": task["run_id"]}},
        ], {"branch": task["branch"], "run_id": task["run_id"]})


def another_round(coordinator: "Coordinator", run_id: int) -> dict[str, Any]:
    """Another fix round for a paused, not converged integration branch."""
    run = scenario_runs.get(coordinator, run_id)
    outcome = loop_adapters.settings().get("converging_outcome", "converging")
    step = next((s for s in run["snapshot"]["steps"] if s["event"] == run["event"]), None)
    target = (step or {}).get("outcomes", {}).get(outcome)
    if run["state"] != "PAUSED" or not target or target.startswith("$"):
        raise ValueError(f"{run['subject']} is not waiting for another fix round")
    return scenario_runs.requeue(coordinator, run_id, {"integration_fix_rounds": 0}, event=target, outcome=outcome)


def trust_as_is(coordinator: "Coordinator", run_id: int, tip: str) -> dict[str, Any]:
    """The owner trusts the paused integration branch at ``tip``; its run ends."""
    run = scenario_runs.get(coordinator, run_id)
    if run["state"] != "PAUSED":
        raise ValueError(f"{run['subject']} is not waiting for a decision")
    scenario_runs.set_trust(coordinator, run["scenario"], run["project"], run["subject"], trusted=True, sha=tip,
                            reason="the owner trusted it as it is after the fix rounds")
    return scenario_runs.finish_paused(coordinator, run_id, "trusted by the owner as it is")
