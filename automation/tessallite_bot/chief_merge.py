"""The Chief of Staff attends every merge into the integration branch (owner, 28 Oct 2026).

Software starts the merge of the converged commit in a worktree of its own and does not commit
it.  The Chief of Staff, in code mode in that worktree, classifies every conflicted file (and
every file both sides changed): a straightforward conflict it resolves, tests and stages; a deep
one (contradicting work) goes to the owner, who keeps one side per file or sends the branch back
for a change (merge_owner.py).  The branch is not reviewed again: its findings follow it to the
integration branch, whose review runs after the merge.

Software then checks the Chief's work before it commits and pushes: no unmerged path and no
conflict marker is left, no file outside the conflicted and owner-decided ones changed unless
the Chief names it in ``also_changed`` with why (a migration joining two heads, a regenerated
file: the Chief does the merge as an engineer would, owner 29 Oct 2026), an owner-decided file
is exactly the chosen side, and the files the Chief changed passed their focused tests.  A
problem goes back to the Chief in the same worktree for up to ``merge_repair_rounds`` repairs;
only a problem left after them reaches the owner, named as the problem, not as contradicting
files.  Prompts: data/loop_prompts.toml [prompts] chief_merge, chief_merge_repair.

A branch that changes one of the owner's documents (``owner_documents`` of the repository) is
not merged and the Chief is not asked: the owner decides first (merge_owner, 22 Nov 2026).  The
files counted are the ones the branch itself changed since its merge base, never the
integration branch's own commits.

Deep files the Chief reconciles too, keeping both intents (owner, 29 Oct 2026;
``chief_reconciles_deep``), and the files the owner asks it to reconcile (``merge_reconcile``):
it may change them even where git merged them without a conflict; the same checks then apply,
and the integration branch's review follows.  Only files where both intents cannot hold go
to the owner.
"""
from __future__ import annotations

import dataclasses
import fnmatch
import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import batch_branch, harness_limits, issue_hub, job_sweep, loop_adapters, loop_git, scenario_runs, task_ledger
from .agents import run_agent
from .models import AgentContext, ConfigError
from .planner import _extract_json

if TYPE_CHECKING:
    from collections.abc import Callable

    from .coordinator import Coordinator

__all__ = ["attend", "attend_stage", "in_progress", "owner_documents"]

MARKER = re.compile(r"^(<{7}|>{7})( |$)", re.MULTILINE)
# problems that need judgement, not a mechanical fix: the owner confirms or refuses them
# (owner, 29 Oct: "request confirmation instead of block where an intelligent decision is needed")
JUDGEMENT = ("files outside the conflicts changed", "the focused tests", "is not the")


def _needs_judgement(problem: str) -> bool:
    return problem.startswith(JUDGEMENT) or " is not the " in problem
SIDES = ("branch", "integration")


def attend(coordinator: "Coordinator", task: dict[str, Any]) -> dict[str, Any]:
    """Merge the run's converged commit; evidence of the merge, or ``owner_decision`` with the
    deep files.  Raises ConfigError for a merge that cannot be done now (retried), and
    loop_adapters.ProviderError when the Chief's model is refused."""
    config = coordinator.config
    scenario = config.scenarios[task["scenario"]]
    if not scenario.integration_branch:
        raise ConfigError(f"scenario {scenario.name!r} has no integration_branch to merge into")
    # the branch as the run last recorded it: what its review read or its fix pushed, or, in a
    # routine without either, the state it was enrolled at
    sha = task["context"].get("head_sha") or task["context"].get("submitted_sha")
    if not sha:
        raise ConfigError("the run has not recorded which state of the branch to merge")
    repo = loop_git.local_checkout(config, task["project"])
    # merge_in_batches: a lane merges into the batch branch; the batch's landing run merges it into
    # the integration branch (owner, 24 Nov 2026, batch_branch.py)
    target, start_from, landing = batch_branch.merge_target(scenario, task["branch"])
    if landing:
        landed = _fast_forward(repo, task["branch"], sha, target)
        if landed:
            return landed
    work = config.paths.merges / f"{task['run_id']}-{uuid.uuid4().hex[:8]}"
    merge = None
    try:
        merge = loop_git.open_merge(config, task["project"], repo, work, source_branch=task["branch"],
                                    source_sha=sha, target=target, start_from=start_from)
        _refresh_decisions(coordinator, task["project"], merge)
        return _resolve(coordinator, task, merge, sha, landing, loop_git.commit_and_push)
    finally:
        loop_git.close_merge(repo, merge, work)


def _refresh_decisions(coordinator: "Coordinator", project: str, merge: "loop_git.OpenMerge") -> None:
    """The owner's decisions file is the bot's own (loop_adapters.decisions_file): every merge
    writes it fresh from the records, so its copies on two branches never conflict and the Chief
    never sees it (owner, 6 Dec 2026)."""
    if merge.already_merged:
        return
    path = loop_adapters.decisions_path()
    target = merge.work / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(loop_adapters.decisions_file(coordinator, project), encoding="utf-8")
    loop_git.stage(merge, path)
    merge.conflicted = [p for p in merge.conflicted if p != path]
    merge.overlap = [p for p in merge.overlap if p != path]
    merge.changed = tuple(p for p in merge.changed if p != path)


def _resolve(coordinator: "Coordinator", task: dict[str, Any], merge: "loop_git.OpenMerge", sha: str,
             landing: bool, commit, stage_note: str = "") -> dict[str, Any]:
    """The Chief's resolution of one opened merge, committed with ``commit`` (pushed, or kept in
    the worktree for a merge stage); evidence, or ``owner_decision`` with the files."""
    config = coordinator.config
    scenario = config.scenarios[task["scenario"]]
    decided = {f: side for f, side in (task["context"].get("merge_resolutions") or {}).items() if side in SIDES}
    asked = task["context"].get("merge_reconcile") or []
    saved = task["context"].get("merge_saved") or {}
    accepted = task["context"].get("merge_accepted") or {}
    facts = {"target": merge.target, "source_sha": sha, "start_sha": merge.start, "created": merge.created,
             "conflicts": merge.conflicted, "overlap": merge.overlap, "decided": decided}
    if merge.already_merged:
        return {**facts, "merged_sha": merge.start, "note": "the integration branch already has this commit"}
    # a batch's lanes passed the owner-documents check when each merged into the batch
    documents = [] if landing else owner_documents(config.repository(task["project"]).owner_documents,
                                                   merge.changed)
    # only a merge that changes an owner's document on the target asks (owner, 10 Dec 2026: lanes
    # carrying the owner's own 9 Dec rules commit, already word for word on integration-work, asked)
    documents = loop_git.merge_changes(merge, documents)
    if documents and task["context"].get("owner_documents_allowed") != sha:
        # the owner's documents change only with the owner's say (owner, 22 Nov 2026: a fixer
        # rewrote a lane's acceptance in the plan and it merged); nothing merges until they choose
        # the change itself goes on the card (owner, 5 Dec 2026: a card asked to approve a rules
        # change without saying what it was): the branch's diff of them since it left the target
        changes = loop_git.document_diff(str(merge.work), merge.start, sha, documents)
        return {**facts, "owner_decision": True, "owner_documents": documents, "files": [],
                "owner_documents_diff": changes}
    for path, side in decided.items():
        loop_git.take_side(merge, path, side)
    # what an earlier attempt of this same merge resolved before the owner was asked
    same_merge = saved.get("source_sha") == sha and saved.get("start_sha") == merge.start
    kept = _restore(merge, _still_valid(merge, saved, sha))
    # the owner confirmed this merge's flagged state as it was: commit it without asking Elkabeer again
    confirmed = bool(accepted) and same_merge and accepted.get("source_sha") == sha
    facts["kept_from_earlier"] = kept
    every = merge.conflicted + merge.overlap if loop_adapters.settings()["chief_reconciles_deep"] else []
    reconcile = [f for f in dict.fromkeys(list(asked) + every) if f not in decided and f not in kept]
    facts["reconciled"] = reconcile
    before = loop_git.index_entries(merge)
    guarded = {p: e for p, e in before.items()
               if p not in merge.conflicted and p not in decided and p not in reconcile and p not in kept}
    if confirmed:
        problem = _check(merge, guarded, decided, _confirmed_verdict(accepted), False, reconcile + kept)
        if problem and not _needs_judgement(problem):
            return {**facts, "owner_decision": True, "unfinished": True, "reason": problem,
                    "files": [_unclassified(p, problem) for p in merge.conflicted if p not in decided]
                    or [_unclassified(p, problem) for p in merge.overlap]}
        message = f"Merge {task['branch']} ({sha[:12]}) into {merge.target} [{scenario.name}]"
        return {**facts, "confirmed_by_owner": accepted.get("problem", ""),
                "merged_sha": commit(merge, message), "resolved_by": "chief"}
    try:
        verdict = _ask_chief(coordinator, task, merge, decided, reconcile, kept=kept,
                             problem=task["context"].get("merge_fix") or "", stage_note=stage_note)
    except ConfigError:   # ProviderError included
        _keep_on_failure(coordinator, task, merge, kept, before)
        raise
    rounds = int(loop_adapters.settings()["merge_repair_rounds"])
    while True:
        facts.update(record=verdict["record"], tests=verdict["tests"], reason=verdict["reason"],
                     also_changed=verdict["also_changed"])
        if reconcile:
            # only what the project's rules do not settle goes to the owner; the rest stays resolved
            deep = [f for f in verdict["files"] if f["kind"] == "contradiction" and f["file"] not in decided]
            if not deep and verdict["outcome"] != "merged":
                deep = _deep_files(verdict, [p for p in merge.conflicted if p not in kept], decided)
        else:
            # a file restored from an earlier attempt is settled, like an owner-decided one
            deep = _deep_files(verdict, [p for p in merge.conflicted if p not in kept], decided)
        if deep:
            return {**facts, "owner_decision": True, "files": deep,
                    "saved": _save(config, task, merge, {f["file"] for f in deep}, kept)}
        # a file git merged that the Chief rewrote needs its tests as much as a conflicted one
        rewritten = any(loop_git.index_entries(merge).get(p) != before.get(p)
                        for p in reconcile if p not in merge.conflicted)
        problem = _check(merge, guarded, decided, verdict, rewritten, reconcile + kept)
        if not problem or rounds <= 0:
            break
        # as an engineer would: the Chief fixes what the check found, in the same worktree
        rounds -= 1
        facts.setdefault("repaired", []).append(problem)
        try:
            verdict = _ask_chief(coordinator, task, merge, decided, reconcile, problem=problem, kept=kept,
                                     stage_note=stage_note)
        except ConfigError:
            _keep_on_failure(coordinator, task, merge, kept, before)
            raise
    if problem and _needs_judgement(problem):
        # still flagged after the repairs, and a judgement call: the owner confirms the merge
        # as Elkabeer left it, or refuses it; never a silent block
        return {**facts, "owner_decision": True, "confirm": True, "reason": problem,
                "chief_view": verdict["reason"], "files": [],
                "saved": _save(config, task, merge, set(), kept, since=before),
                "also_changed": verdict["also_changed"]}
    if problem:
        # the Chief could not settle it cleanly even after its repair rounds: the owner decides,
        # nothing is merged
        return {**facts, "owner_decision": True, "unfinished": True, "reason": problem,
                "files": [_unclassified(p, problem) for p in merge.conflicted if p not in decided]
                or [_unclassified(p, problem) for p in merge.overlap]}
    message = f"Merge {task['branch']} ({sha[:12]}) into {merge.target} [{scenario.name}]"
    return {**facts, "merged_sha": commit(merge, message),
            "resolved_by": "chief" if set(merge.conflicted) - set(decided) else
                           "owner" if decided else "none"}


def _fast_forward(repo: str, batch: str, sha: str, target: str) -> dict[str, Any] | None:
    """The batch lands without a merge job when the integration branch did not move since the
    batch was cut from it: the batch's tip then contains the integration tip."""
    loop_git.fetch(repo)
    current = loop_git.remote_sha(repo, batch)
    if current != sha:
        raise loop_git.BranchMoved(f"branch {batch} moved since the landing was queued "
                                   f"({sha[:12]} recorded, {(current or 'missing')[:12]} now)")
    tip = loop_git.remote_sha(repo, target)
    if tip is None or not loop_git.is_ancestor(repo, tip, sha):
        return None
    if tip == sha:
        return {"target": target, "source_sha": sha, "start_sha": tip, "merged_sha": tip,
                "note": "the integration branch already has this commit"}
    return {"target": target, "source_sha": sha, "start_sha": tip, "conflicts": [], "overlap": [],
            "merged_sha": loop_git.fast_forward(repo, target, tip, sha), "fast_forward": True,
            "resolved_by": "none"}


def owner_documents(patterns: tuple[str, ...], changed: tuple[str, ...] | list[str]) -> list[str]:
    """The changed files that are the owner's documents (``owner_documents`` of the repository)."""
    return [path for path in changed if any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns)]


def _confirmed_verdict(accepted: dict[str, Any]) -> dict[str, Any]:
    """The verdict the owner confirmed: its named files and tests as Elkabeer reported them."""
    return {"also_changed": accepted.get("also_changed") or [],
            "tests": {"passed": True, "run": "", "summary": "confirmed by the owner"}}


def _save(config: Any, task: dict[str, Any], merge: "loop_git.OpenMerge", open_files: set[str],
          kept: list[str], *, since: dict[str, Any] | None = None) -> dict[str, Any]:
    """Before the owner is asked, keep what the Chief resolved: every staged conflicted or
    both-sides file except the ones waiting for the owner, so the next attempt starts from it."""
    folder = config.paths.local_work_dir / "merge-saved" / f"{task['run_id']}-{uuid.uuid4().hex[:8]}"
    entries = loop_git.index_entries(merge)
    files: dict[str, str] = {}
    # with ``since`` (the index right after git's own merge) every change the Chief made is kept,
    # for a merge the owner may confirm as it is
    changed = sorted(p for p in set(entries) | set(since or {}) if since is not None
                     and entries.get(p) != since.get(p))
    for path in dict.fromkeys(merge.conflicted + merge.overlap + kept + changed):
        if path in open_files or (entries.get(path) or ("", "", "0"))[2] != "0":
            continue
        source = merge.work / path
        if path in entries and source.is_file():
            target = folder / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes())
            files[path] = str(target)
        elif path not in entries:
            files[path] = ""   # resolved as deleted
    return {"source_sha": merge.source_sha, "start_sha": merge.start, "files": files}


def _keep_on_failure(coordinator: "Coordinator", task: dict[str, Any], merge: "loop_git.OpenMerge",
                     kept: list[str], before: dict[str, Any]) -> None:
    """A merge call that failed (a provider refusal, a timeout, an unreadable answer) keeps what
    the Chief had resolved and staged, so the next attempt starts from it (owner, 30 Oct: a
    capacity refusal 45 minutes into a merge lost all its resolutions)."""
    if not task.get("claim_token"):
        return
    saved = _save(coordinator.config, task, merge, set(), kept, since=before)
    if not saved["files"]:
        return
    try:
        scenario_runs.attach(coordinator, task["run_id"], task["claim_token"], {"merge_saved": saved})
    except ConfigError:
        pass   # the run is no longer ours: nothing to keep it for


def _still_valid(merge: "loop_git.OpenMerge", saved: dict[str, Any], sha: str) -> dict[str, Any]:
    """The saved resolutions that still hold for this merge: the same state of the branch, and a
    file the target has not changed since they were saved.  The target moves under a waiting lane
    (a merge stage pushes after every lane): requiring the same target tip threw away every saved
    file of a lane merged after another (15 Dec 2026: lane M11-03's 66 resolved files)."""
    if saved.get("source_sha") != sha:
        return {}
    files = saved.get("files") or {}
    keep = set(loop_git.unchanged_since(merge, saved.get("start_sha") or "", list(files)))
    return {**saved, "files": {path: copy for path, copy in files.items() if path in keep}}


def _restore(merge: "loop_git.OpenMerge", saved: dict[str, Any]) -> list[str]:
    """Put an earlier attempt's resolutions back and stage them; the paths restored."""
    restored = []
    for path, copy in (saved.get("files") or {}).items():
        target = merge.work / path
        if copy:
            if not Path(copy).is_file():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(Path(copy).read_bytes())
            loop_git.stage(merge, path)
        else:
            loop_git.stage(merge, path, removed=True)
        restored.append(path)
    return restored


def _ask_chief(coordinator: "Coordinator", task: dict[str, Any], merge: "loop_git.OpenMerge",
               decided: dict[str, str], reconcile: list[str], problem: str = "",
               kept: list[str] = (), stage_note: str = "") -> dict[str, Any]:
    config = coordinator.config

    def listed(paths) -> str:
        return "\n".join(f"- {p}" for p in paths) or "- none"

    folder = config.paths.local_work_dir / "merge-decisions" / uuid.uuid4().hex
    folder.mkdir(parents=True, mode=0o700)
    # the merge is followed as a task: the Chief writes its steps here as it finishes them
    progress = folder / "steps.txt"
    prompt = loop_adapters._render(
        "chief_merge", progress_file=str(progress), branch=task["branch"], source_sha=merge.source_sha, target=merge.target,
        target_sha=merge.start, conflicted=listed(merge.conflicted), overlap=listed(merge.overlap),
        decided=listed([f"{p} ({side})" for p, side in sorted(decided.items())]
                       + [f"{p} (resolved in an earlier attempt)" for p in kept]),
        project_rules=loop_adapters.project_rules(config, task["project"]),
        governing=loop_adapters.governing(config),
        governing_files=", ".join(config.worker.governing_files) or "the repository's governing files",
        deep_rule=loop_adapters._render("chief_merge_reconcile" if reconcile else "chief_merge_deep_owner",
                                        files=", ".join(reconcile), branch=task["branch"], target=merge.target,
                                        governing_files=", ".join(config.worker.governing_files)
                                        or "the repository's governing files"))
    if problem:
        prompt += loop_adapters._render("chief_merge_repair", problem=problem, branch=task["branch"],
                                        target=merge.target)
    prompt += stage_note
    guidance = str(task["context"].get("merge_guidance") or "").strip()
    if guidance:   # the owner's decision for this merge, given in the conversation (owner, 30 Oct)
        prompt += loop_adapters._render("chief_merge_owner_guidance", guidance=guidance,
                                        branch=task["branch"], target=merge.target)
    answer = _call_chief(coordinator, task, merge.work, folder, prompt)
    tests = answer.get("tests") if isinstance(answer.get("tests"), dict) else {}
    files = [f for f in answer.get("files") or [] if isinstance(f, dict) and str(f.get("file") or "").strip()]
    also = [f for f in answer.get("also_changed") or [] if isinstance(f, dict) and str(f.get("file") or "").strip()]
    return {
        "outcome": str(answer.get("outcome") or ""),
        "files": [{key: str(f.get(key) or "").strip()[:600]
                   for key in ("file", "kind", "why", "branch_side", "integration_side")} for f in files],
        "also_changed": [{"file": str(f["file"]).strip(), "why": str(f.get("why") or "").strip()[:600]}
                         for f in also],
        "tests": {"run": str(tests.get("run") or "")[:400], "passed": tests.get("passed") is True,
                  "summary": str(tests.get("summary") or "")[:600]},
        "reason": str(answer.get("reason") or "")[:1500],
        "record": str(folder / "verdict.json"),
    }


def _call_chief(coordinator: "Coordinator", task: dict[str, Any], work_dir: Path, folder: Path,
                prompt: str) -> dict[str, Any]:
    """Run the Chief of Staff on ``prompt`` in ``work_dir``; its JSON answer (kept in ``folder``)."""
    config = coordinator.config
    progress = folder / "steps.txt"
    (folder / "prompt.txt").write_text(prompt, encoding="utf-8")
    if task.get("claim_token"):
        # where the merge's own log is, so the Chief in the chat can say what it is doing
        scenario_runs.attach(coordinator, task["run_id"], task["claim_token"],
                             {"merge_log": str(folder / "agent.log"), "merge_progress": str(progress)})
    work = str(work_dir)
    # the merge's own temporary folder, removed when the call ends, as a job's scratch is
    # (owner, 30 Oct: merge test copies, databases and logs left in the service's temporary
    # folder filled the disk; nothing removed them)
    scratch = loop_git.merge_scratch_root(config) / f"merge-scratch-{folder.name}"
    temp = scratch / "tmp"
    temp.mkdir(parents=True, exist_ok=True)
    try:
        _, run = harness_limits.run_chief(config, lambda agent: AgentContext(
            repo=work, mode="code", plan_id="merge", job_id=task["branch"],
            prompt_file=str(folder / "prompt.txt"), message_file=str(folder / "message.txt"),
            log_file=str(folder / "agent.log"), plan_file=str(folder / "prompt.txt"),
            sandbox=agent.sandbox_by_mode.get("code", ""),
        ), cwd=work, env={"TMPDIR": str(temp), "TMP": str(temp), "TEMP": str(temp),
                          "TESSALLITE_BOT_SCRATCH": str(scratch)})
    finally:
        job_sweep.remove_scratch(str(scratch), config.worker.leftover_cleanup_image)
    _record_steps(coordinator, task, progress)
    if run.exit_code != 0 or run.timed_out:
        line = run.provider_line
        if line:
            raise loop_adapters.ProviderError(line)
        raise ConfigError(f"the Chief of Staff could not attend the merge (exit {run.exit_code})")
    try:
        answer = _extract_json(run.message)
    except (ValueError, json.JSONDecodeError):
        raise ConfigError("the Chief of Staff did not answer the merge with a JSON object") from None
    (folder / "verdict.json").write_text(json.dumps(answer, indent=2), encoding="utf-8")
    return answer


def _deep_files(verdict: dict[str, Any], conflicted: list[str], decided: dict[str, str]) -> list[dict[str, str]]:
    """The files the owner must decide: every one the Chief called deep, and every conflicted
    file it did not classify; all open conflicted files when it asked for the owner without naming one."""
    named = {f["file"]: f for f in verdict["files"]}
    deep = [f for f in verdict["files"] if f["kind"] != "straightforward" and f["file"] not in decided]
    deep += [_unclassified(p, "the Chief of Staff did not classify this file")
             for p in conflicted if p not in named and p not in decided]
    if not deep and verdict["outcome"] != "merged":
        deep = [_unclassified(p, verdict["reason"] or "the Chief of Staff asked for the owner's decision")
                for p in conflicted if p not in decided]
    return deep


def _unclassified(path: str, why: str) -> dict[str, str]:
    return {"file": path, "kind": "deep", "why": why, "branch_side": "see the branch", "integration_side":
            "see the integration branch"}


def _check(merge: "loop_git.OpenMerge", guarded: dict[str, tuple[str, str, str]], decided: dict[str, str],
           verdict: dict[str, Any], rewritten: bool = False, reconciled: list[str] = ()) -> str:
    """What is wrong with the Chief's resolution, or '' when software may commit it."""
    entries = loop_git.index_entries(merge)
    open_paths = sorted(p for p, (_, _, stage) in entries.items() if stage != "0")
    if open_paths:
        return f"unmerged files are left: {', '.join(open_paths[:10])}"
    # a file the merge needs (a migration joining two heads, a regenerated file) is allowed when
    # the Chief names it with why; an unnamed change is not
    declared = {f["file"] for f in verdict.get("also_changed", []) if f.get("why")}
    changed = sorted(p for p, e in guarded.items() if entries.get(p) != e and p not in declared)
    # files the Chief was asked to reconcile are neither guarded nor new
    added = sorted(set(entries) - set(guarded) - set(merge.conflicted) - set(decided) - set(reconciled)
                   - declared)
    if changed or added:
        return (f"files outside the conflicts changed without being listed in also_changed: "
                f"{', '.join((changed + added)[:10])}")
    left = loop_git.unstaged(merge)
    if left:
        return f"changes were left unstaged: {', '.join(left[:10])}"
    for path in merge.conflicted:
        file = merge.work / path
        if path in entries and file.is_file() and MARKER.search(file.read_text(encoding="utf-8", errors="replace")):
            return f"conflict markers are left in {path}"
    for path, side in decided.items():
        if (entries.get(path) or (None, None))[1] != loop_git.blob(merge, side, path):
            return f"{path} is not the {side} version the owner chose"
    if (rewritten or declared or set(merge.conflicted) - set(decided)) and not verdict["tests"]["passed"]:
        return "the focused tests of the resolved files did not pass" + (
            f": {verdict['tests']['summary']}" if verdict["tests"]["summary"] else "")
    return ""


def _steps(progress: Path) -> list[dict[str, str]]:
    """The steps the merging Chief reported in its progress file (STEP <step>: <state> - <note>)."""
    if not progress.is_file():
        return []
    text = progress.read_text(encoding="utf-8", errors="replace")
    return [{"step": m.group(1).strip()[:120], "state": m.group(2).lower(), "note": m.group(3).strip()[:300]}
            for m in loop_adapters.STEP_LINE.finditer(text)]


def _record_steps(coordinator: "Coordinator", task: dict[str, Any], progress: Path) -> None:
    """The merge is followed as a task: its reported steps go on the merge step's task, as a
    review's or a fix's do."""
    steps = _steps(progress)
    work = task.get("work_task")
    if not steps or not work:
        return
    with coordinator._lock:
        task_ledger.record_steps(coordinator.db, work, steps)
        coordinator.db.commit()


def in_progress(coordinator: "Coordinator", project: str | None) -> list[dict[str, Any]]:
    """Merges the Chief is attending now: since when, and the last lines of its log (facts for
    the Chief in the chat, which otherwise sees only "running")."""
    limits = loop_adapters.settings()["merge_activity"]
    with coordinator._lock:
        rows = coordinator.db.execute(
            "SELECT id FROM scenario_runs WHERE state = 'RUNNING' "
            "AND json_extract(context_json, '$.merge_log') IS NOT NULL"
            + (" AND project = ?" if project else ""), (project,) if project else ()).fetchall()
    found = []
    for row in rows:
        run = scenario_runs.get(coordinator, row["id"])
        log = Path(run["context"]["merge_log"])
        lines: list[str] = []
        if log.is_file():
            with log.open("rb") as handle:
                handle.seek(max(0, log.stat().st_size - int(limits["tail_bytes"])))
                tail = handle.read().decode("utf-8", errors="replace")
            noise = [re.compile(p) for p in limits["noise"]]
            for line in tail.splitlines()[1:]:
                line = re.sub(r"^\[std(?:out|err)\]\s*", "", line).strip()
                if line and not any(n.search(line) for n in noise):
                    lines.append(line[:300])
        progress = run["context"].get("merge_progress")
        steps = _steps(Path(progress))[-int(limits["steps"]):] if progress else []
        found.append({"branch": run["subject"], "run_id": run["id"], "since_utc": run["claimed_utc"],
                      "steps": steps,
                      "log_updated_utc": datetime.fromtimestamp(log.stat().st_mtime, timezone.utc).isoformat()
                      if log.is_file() else None,
                      "latest_activity": lines[-int(limits["lines"]):]})
    return found


def attend_stage(coordinator: "Coordinator", tasks: list[dict[str, Any]],
                 on_decided: "Callable[[dict[str, Any], Any], None] | None" = None) -> dict[int, Any]:
    """Merge every lane waiting at the merge step together into the batch branch, in one worktree,
    pushing after each lane (owner, 8 Dec 2026), with one gate at the end (owner, 6 Dec 2026: "when the chief of staff starts a merge, it
    looks at all available candidates at that point of time, merges them together, then merges
    the resulting branch into integration work").  {run_id: evidence or the exception} per lane:
    a lane that needs the owner or whose branch moved drops out alone, the others go on.

    ``on_decided(task, outcome)`` is called as soon as a lane leaves the stage unpushed, so it
    moves on (to a fixer, the owner or a retry) while the stage goes on; its outcome is in the
    returned results too.  A pushed lane waits for the stage's gate.  21 Dec 2026: lanes whose
    suites failed in the first hour of a 25-lane stage waited all day for the stage to end."""
    config = coordinator.config
    scenario = config.scenarios[tasks[0]["scenario"]]
    project = tasks[0]["project"]
    repo = loop_git.local_checkout(config, project)
    # test-slot puts a test run started in this folder ahead of the others (owner, 15 Dec 2026:
    # "merges first"); it knows the folder by this name (deploy/oracle-vm1/test-slot)
    work = config.paths.merges / f"stage-{uuid.uuid4().hex[:8]}"
    results: dict[int, Any] = {}
    merged: list[dict[str, Any]] = []
    merge = None
    note = loop_adapters._render("chief_merge_stage_lane", lanes=", ".join(t["branch"] for t in tasks))

    def drop_out(task: dict[str, Any], outcome: Any) -> None:
        results[task["run_id"]] = outcome
        if on_decided is not None:
            on_decided(task, outcome)
    try:
        for task in tasks:
            sha = task["context"].get("head_sha") or task["context"].get("submitted_sha")
            if not sha:
                drop_out(task, ConfigError("the run has not recorded which state of the branch to merge"))
                continue
            target, start_from, _ = batch_branch.merge_target(scenario, task["branch"])
            try:
                if merge is None:
                    loop_git.close_merge(repo, None, work)   # a first lane that failed to open
                    merge = loop_git.open_merge(config, project, repo, work, source_branch=task["branch"],
                                                source_sha=sha, target=target, start_from=start_from)
                else:
                    loop_git.merge_next(repo, merge, source_branch=task["branch"], source_sha=sha,
                                        start_from=start_from)
                _refresh_decisions(coordinator, project, merge)
                evidence = _resolve(coordinator, task, merge, sha, False, loop_git.commit_local, stage_note=note)
            except loop_adapters.ProviderError:
                raise
            except ConfigError as exc:   # BranchMoved included: this lane alone starts again
                if merge is not None:
                    loop_git.drop_merge(merge)
                drop_out(task, exc)
                continue
            if evidence.get("owner_decision"):
                loop_git.drop_merge(merge)
                drop_out(task, evidence)
                continue
            try:
                failed = _merge_suites(coordinator, task, merge)
            except ConfigError as exc:   # the suites could not run: the lane waits, unmerged
                loop_git.drop_merge(merge)
                drop_out(task, exc)
                continue
            if failed:
                # never pushed: its local merge commit is no merged_sha, which would move the trusted tip
                loop_git.drop_merge(merge)
                drop_out(task, {**{k: v for k, v in evidence.items() if k != "merged_sha"},
                                **failed, "unpushed_sha": evidence.get("merged_sha")})
                continue
            # pushed lane by lane (owner, 8 Dec 2026): the stage's progress shows on the batch
            # branch, and a provider limit later in the stage no longer discards merged lanes
            try:
                merge.opened_at, merge.created = loop_git.push_stage(merge), False   # the next push leases this tip
            except ConfigError as exc:   # the batch branch moved under the stage: stop here
                drop_out(task, exc)
                break
            merged.append(task)
            results[task["run_id"]] = evidence
        if merged and merge is not None:
            problem = _stage_gate(coordinator, merged, merge)
            if problem:
                # the lanes are in the batch already: they stay merged, and the combined failure
                # becomes a record of the integration branch, which its next fix round carries
                note = _register_gate_failure(coordinator, scenario, merged, merge, problem)
                for t in merged:
                    results[t["run_id"]] = {**results[t["run_id"]], "stage_gate_problem": problem, "note": note}
            else:
                loop_git.push_stage(merge)   # the gate's repairs, when it made any
    except (loop_adapters.ProviderError, ConfigError) as exc:
        # a provider limit, or a Chief call that failed (a lane's own failures are caught above):
        # every lane decided so far keeps its outcome, the rest wait.  16 Dec 2026: the gate's
        # Chief call failed and all 14 lanes of a 7-hour stage went back to the merge step, the
        # one already pushed and the two whose suites had failed included
        pushed = {t["run_id"] for t in merged}
        unfinished = f"the merge stage's gate did not complete: {exc}"
        return {t["run_id"]: {**results[t["run_id"]], "stage_gate_problem": unfinished} if t["run_id"] in pushed
                else results.get(t["run_id"], exc) for t in tasks}
    finally:
        loop_git.close_merge(repo, merge, work)
    return results


def _merge_suites(coordinator: "Coordinator", task: dict[str, Any], merge: "loop_git.OpenMerge"
                  ) -> dict[str, Any] | None:
    """The whole suite of every service the lane's merge changes, run on the merged commit before
    it is pushed (owner, 15 Dec 2026, merge_suite_paths in data/loop_prompts.toml).  None when they
    pass or the merge changes no such service; the evidence of a failure otherwise, with the facts
    that send the lane to a fixer (``merge_tests_failed``).  Raises ConfigError when they could not
    run, so the lane is not merged untested."""
    config = coordinator.config
    cfg = loop_adapters.settings()
    work = str(merge.work)
    head = loop_git._must(work, "rev-parse", "HEAD")
    changed = loop_git._must(work, "diff", "--name-only", merge.start, head).splitlines()
    jobs = loop_adapters.merge_suites(changed)
    if not jobs or not cfg.get("lane_tests_agent"):
        return None
    agent = config.agent(cfg["lane_tests_agent"])
    # each suite gets the agent's own time limit: the run holds them one after another
    if agent.timeout_seconds:
        agent = dataclasses.replace(agent, timeout_seconds=agent.timeout_seconds * len(jobs))
    folder = config.paths.local_work_dir / "merge-suites" / f"{task['run_id']}-{head[:12]}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "spec.txt").write_text("\n".join([*(f"SUITE {job}" for job in jobs), f"BASE {merge.start}"]) + "\n",
                                     encoding="utf-8")
    # the run's own temporary folder, removed when it ends, as a merge call's is (_call_chief)
    scratch = loop_git.merge_scratch_root(config) / f"merge-scratch-suites-{uuid.uuid4().hex[:8]}"
    temp = scratch / "tmp"
    temp.mkdir(parents=True, exist_ok=True)
    if task.get("claim_token"):
        scenario_runs.attach(coordinator, task["run_id"], task["claim_token"],
                             {"merge_log": str(folder / "agent.log"), "merge_suites": jobs})
    try:
        run = run_agent(agent, AgentContext(
            repo=work, mode="code", plan_id="merge", job_id=task["branch"],
            prompt_file=str(folder / "spec.txt"), message_file=str(folder / "message.txt"),
            log_file=str(folder / "agent.log"), plan_file=str(folder / "spec.txt"), sandbox=""),
            cwd=work, env={"TMPDIR": str(temp), "TMP": str(temp), "TEMP": str(temp),
                           "TESSALLITE_BOT_SCRATCH": str(scratch)},
            grace_seconds=config.worker.job_process_grace_seconds)
    finally:
        job_sweep.remove_scratch(str(scratch), config.worker.leftover_cleanup_image)
    message = run.message
    verdict = loop_adapters.TESTS_VERDICT.search(message)
    if run.timed_out or not verdict:
        raise ConfigError(f"the whole suites of {', '.join(jobs)} could not run on the merge "
                          f"(exit {run.exit_code}): {message.strip()[-300:]}")
    if verdict.group(1).lower() == "passed":
        return None
    found, facts = loop_adapters.tests_failure(coordinator, task, message, head, folder / "merge-suites.md",
                                               "merge_suites_finding", target=merge.target)
    return {**found, "merge_tests_failed": True, "merge_suites": jobs, "tests_base": merge.start,
            "fix_facts": facts}


def _register_gate_failure(coordinator: "Coordinator", scenario: Any, merged: list[dict[str, Any]],
                           merge: "loop_git.OpenMerge", problem: str) -> str:
    """Register a failed stage gate as a HIGH record of the integration branch (its fix rounds
    carry its open records); the note for the lanes' evidence."""
    head = merge.opened_at   # the last pushed tip: every lane of the stage
    report = loop_adapters._render("stage_gate_finding", target=merge.target, sha=head[:12], problem=problem,
                                   lanes=", ".join(t["branch"] for t in merged))
    report = report.strip() + f"\n\nREVIEW_SEVERITIES: CRITICAL=0 HIGH=1 MEDIUM=0 LOW=0\nREVIEW_SHA: {head}\n"
    try:
        records = issue_hub.register(coordinator, merged[-1]["project"], scenario.integration_branch, report,
                                     plan_id=None, head_sha=head)
    except issue_hub.HubError as exc:
        return f"the merge stage's gate failed and the tracker could not record it: {exc}"
    return f"the merge stage's gate failed; recorded as {', '.join(records.values()) or 'no record'}"


def _stage_gate(coordinator: "Coordinator", merged: list[dict[str, Any]], merge: "loop_git.OpenMerge") -> str:
    """One Chief call on the stage's combined result: the focused tests of what the lanes share
    (never the full gate; owner, 11 Dec 2026), with the repairs the combination needs; '' when it
    may be pushed."""
    config = coordinator.config
    task = merged[-1]
    lanes = "\n".join(f"- {t['branch']}" for t in merged)
    problem = ""
    rounds = int(loop_adapters.settings()["merge_repair_rounds"])
    while True:
        before = loop_git.index_entries(merge)
        folder = config.paths.local_work_dir / "merge-decisions" / uuid.uuid4().hex
        folder.mkdir(parents=True, mode=0o700)
        prompt = loop_adapters._render(
            "chief_merge_stage_gate", lanes=lanes, target=merge.target, start_sha=merge.stage_start,
            progress_file=str(folder / "steps.txt"), project_rules=loop_adapters.project_rules(config, task["project"]),
            governing=loop_adapters.governing(config),
            governing_files=", ".join(config.worker.governing_files) or "the repository's governing files")
        if problem:
            prompt += loop_adapters._render("chief_merge_repair", problem=problem, branch="the merge stage",
                                            target=merge.target)
        answer = _call_chief(coordinator, task, merge.work, folder, prompt)
        tests = answer.get("tests") if isinstance(answer.get("tests"), dict) else {}
        declared = {str(f.get("file") or "").strip() for f in answer.get("also_changed") or []
                    if isinstance(f, dict) and str(f.get("why") or "").strip()}
        entries = loop_git.index_entries(merge)
        changed = sorted(p for p in set(entries) | set(before) if entries.get(p) != before.get(p))
        problem = ""
        if loop_git.unstaged(merge):
            problem = f"changes were left unstaged: {', '.join(loop_git.unstaged(merge)[:10])}"
        elif undeclared := [p for p in changed if p not in declared]:
            problem = f"files changed without being listed in also_changed: {', '.join(undeclared[:10])}"
        elif tests.get("passed") is not True:
            problem = "the gate did not pass" + (f": {tests.get('summary')}" if tests.get("summary") else "")
        if not problem:
            if changed:
                loop_git.commit_repair(merge, "Merge stage repair: what the combined lanes need")
            return ""
        if rounds <= 0:
            return problem
        rounds -= 1
