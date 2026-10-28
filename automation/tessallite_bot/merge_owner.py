"""The owner's decisions around a merge into the integration branch (owner, 28 Oct 2026).

* A deep conflict: one decision card per file.  The owner keeps the branch's version or the
  integration branch's, or sends the branch back for a change they describe.  The run waits at
  its merge step; when every file is decided it is queued again and the Chief of Staff completes
  the merge with those sides.  A change sends it on the merge step's ``change_requested`` outcome
  (a fixer makes only that change; then only the change is reviewed).
* The integration branch that has not converged in ``max_integration_cycles`` fix rounds: the
  owner trusts it as it is, or gives it another round.

Texts: data/loop_prompts.toml [merge_owner].
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from . import conversation, events, loop_adapters, scenario_runs

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["ask_files", "choose", "request_change", "change_pending", "waiting", "ask_not_converged",
           "another_round", "trust_as_is"]

CHANGE_OUTCOME = "change_requested"


def _texts() -> dict[str, str]:
    return loop_adapters.settings()["merge_owner"]


def _say(coordinator: "Coordinator", project: str, kind: str, text: str, **extra: Any) -> None:
    with coordinator._lock:
        conversation.append(coordinator.db, project, kind, text, **extra)
        coordinator.db.commit()


def ask_files(coordinator: "Coordinator", task: dict[str, Any], evidence: dict[str, Any]) -> None:
    """Record the open question on the claimed run, post one card per deep file, then wait."""
    texts = _texts()
    target, branch = evidence["target"], task["branch"]
    files = evidence["files"]
    scenario_runs.attach(coordinator, task["run_id"], task["claim_token"], {"merge_question": {
        "files": [f["file"] for f in files], "reason": evidence.get("reason", ""),
        "source_sha": evidence.get("source_sha"), "target_sha": evidence.get("start_sha")}})
    names = {"branch": branch, "target": target}
    for item in files:
        _say(coordinator, task["project"], "decision", texts["deep_file"].strip().format(
            branch=branch, target=target, file=item["file"], why=item.get("why") or evidence.get("reason", ""),
            branch_side=item.get("branch_side", ""), integration_side=item.get("integration_side", "")),
            decision={"options": [
                {"id": "branch", "label": texts["keep_branch"].format(**names)[:200], "action": {
                    "type": "merge_side", "run_id": task["run_id"], "file": item["file"], "side": "branch"}},
                {"id": "integration", "label": texts["keep_integration"].format(**names)[:200], "action": {
                    "type": "merge_side", "run_id": task["run_id"], "file": item["file"], "side": "integration"}},
                {"id": "change", "label": texts["send_back"].format(**names)[:200], "action": {
                    "type": "merge_change", "run_id": task["run_id"]}},
            ]}, details={"branch": branch, "file": item["file"], "run_id": task["run_id"]})
    scenario_runs.pause(coordinator, task["run_id"], task["claim_token"],
                        "waiting for the owner to decide the merge conflict")
    with coordinator._lock:
        events.record(coordinator.db, "merge_owner_asked", repository=task["project"], branch=branch,
                      scenario=task["scenario"], run_id=task["run_id"], files=[f["file"] for f in files])
        coordinator.db.commit()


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
        "owner_change": change[:4000], "merge_question": None, "merge_resolutions": None},
        event=target, outcome=CHANGE_OUTCOME)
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
        found.append({"run_id": run["id"], "branch": run["subject"],
                      "files_waiting": [f for f in question["files"] if f not in decided],
                      "reason": question.get("reason", "")})
    return found


def ask_not_converged(coordinator: "Coordinator", task: dict[str, Any], rounds: int, still_open: int) -> None:
    """The integration branch did not converge: the owner trusts it as it is or gives another round."""
    texts = _texts()
    _say(coordinator, task["project"], "decision", texts["not_converged"].strip().format(
        branch=task["branch"], rounds=rounds, open=still_open),
        decision={"options": [
            {"id": "round", "label": texts["another_round"], "action": {"type": "integration_round",
                                                                        "run_id": task["run_id"]}},
            {"id": "trust", "label": texts["trust_as_is"], "action": {"type": "integration_trust_as_is",
                                                                      "run_id": task["run_id"]}},
        ]}, details={"branch": task["branch"], "run_id": task["run_id"]})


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
