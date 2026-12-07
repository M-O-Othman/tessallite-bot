"""Review findings go to the project's issue tracker (the Issue Hub) as soon as a review is read.

A project that names its Hub project (``issue_hub_project`` on the repository) gets every
finding of every loop review registered by the loop itself, whether the branch then goes to
a fixer or is approved with minor findings.  The fixer is given the record IDs, so it updates
those records instead of registering the same findings again.

A finding seen again in a later review keeps its record: the loop remembers which record it
made for each finding (file and title) on each branch, and the Hub is searched by title before
anything is created.  The Hub is reached through its own command-line client, which keeps its
address and token in its own configuration; nothing here reads or prints them.
"""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
import textwrap
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import events
from .content import load_toml
from .models import ConfigError

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["HUB_SCHEMA", "Finding", "parse", "register", "register_report", "sync_open_runs", "open_records", "carried",
           "close_fixed", "close_fixed_later"]

PROMPTS_FILE = Path(__file__).parent / "data" / "loop_prompts.toml"

HUB_SCHEMA = """
CREATE TABLE IF NOT EXISTS hub_findings (
  project TEXT NOT NULL,
  branch TEXT NOT NULL,
  finding_key TEXT NOT NULL,
  issue_id TEXT NOT NULL,
  first_plan TEXT,
  created_utc TEXT NOT NULL,
  PRIMARY KEY (project, branch, finding_key)
);
"""

# '- [HIGH] F1: path/to/file.py:12 - Title. One-sentence explanation.'
FINDING = re.compile(
    r"^\s*(?:[-*]\s*)?\[\s*(CRITICAL|HIGH|MEDIUM|LOW)\s*\]\s*(F\d+)\s*:\s*(\S+)\s+[-–—]\s+(.+?)\s*$",
    re.IGNORECASE | re.MULTILINE)
# '- ADJACENT [HIGH] A1: path/to/file.py:12 - Title. What goes wrong.': a defect the reviewer found
# next to the change that the change did not cause (owner, 22 Nov 2026).  It never counts toward
# the branch's severities; it is registered without the loop-review tag, so it is neither the
# lane's work nor carried to the integration branch.
ADJACENT = re.compile(
    r"^\s*(?:[-*]\s*)?ADJACENT\s*\[\s*(CRITICAL|HIGH|MEDIUM|LOW)\s*\]\s*(A\d+)\s*:\s*(\S+)\s+[-–—]\s+(.+?)\s*$",
    re.IGNORECASE | re.MULTILINE)
# a section heading ('## 4. Tests') or the report's closing lines end a finding's detail
SECTION_END = re.compile(r"^\s{0,3}#{1,6}\s|^\s*REVIEW_(?:SEVERITIES|SHA)\s*:", re.MULTILINE)


@dataclass(frozen=True)
class Finding:
    severity: str
    number: str
    location: str
    title: str
    explanation: str

    @property
    def key(self) -> str:
        """The same finding in a later review: same file (any line), same title."""
        path = self.location.split(":", 1)[0].strip("`")
        return f"{path}|{_words(self.title)}"


def _words(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def parse(report: str, *, adjacent: bool = False) -> list[Finding]:
    """The report's findings of this change; with ``adjacent``, its ADJACENT defects instead."""
    found = []
    # every finding heading, of either kind, and every section heading or closing line ends the
    # detail of the finding before it
    ends = sorted({m.start() for m in FINDING.finditer(report)} | {m.start() for m in ADJACENT.finditer(report)}
                  | {m.start() for m in SECTION_END.finditer(report)})
    limit = int(_settings().get("detail_max_chars", 0) or 0)
    for match in (ADJACENT if adjacent else FINDING).finditer(report):
        severity, number, location, rest = match.groups()
        title, _, explanation = rest.partition(". ")
        # the whole detail under the heading (where, reproduction, evidence, cause, fix, proof) goes
        # into the record with it (owner, 5 Dec 2026: the full deep review, not a summary).  It runs
        # to the next heading, across blank lines and unindented paragraphs: reports write it that
        # way, and taking only the indented lines left every record with its title alone (7 Dec 2026)
        stop = next((e for e in ends if e > match.end()), len(report))
        detail = textwrap.dedent(report[match.end():stop]).strip()
        if limit and len(detail) > limit:
            detail = detail[:limit].rstrip() + "\n\n(The rest is in the review report.)"
        found.append(Finding(severity.upper(), number.upper(), location.strip("`"),
                             title.strip().rstrip(".")[:200], "\n\n".join(x for x in (explanation.strip(), detail) if x)))
    return found


class HubError(RuntimeError):
    pass


def _settings() -> dict[str, Any]:
    return load_toml(PROMPTS_FILE)["issue_hub"]


def _run(argv: list[str], timeout: int) -> dict[str, Any]:
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, cwd=tempfile.gettempdir())
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise HubError(f"the Issue Hub client did not run: {exc.__class__.__name__}") from None
    try:
        answer = json.loads(done.stdout or "{}")
    except json.JSONDecodeError:
        answer = {}
    if done.returncode != 0 or not answer.get("ok", False):
        detail = (answer.get("message") or answer.get("error") or done.stderr or "no answer").strip()
        raise HubError(f"the Issue Hub refused the request: {str(detail)[:300]}")
    return answer


def register(coordinator: "Coordinator", project: str, branch: str, report: str, *,
             plan_id: str | None, head_sha: str | None) -> dict[str, str]:
    """Register every finding of one review report; {F-number: record ID}.  Its ADJACENT
    defects are registered too, as records outside the branch's work, and not returned.

    Raises HubError when the Hub cannot be reached; what was registered before the
    error is kept, and the next registration of the same report continues from there.
    """
    repository = coordinator.config.repository(project)
    if not repository.issue_hub_project:
        return {}
    cfg = _settings()
    timeout = int(cfg.get("timeout_seconds", 60))
    # the client wants its project, repository and branch both before and after a find
    selectors = ["--project", repository.issue_hub_project,
                 "--repository", repository.issue_hub_repository or repository.issue_hub_project,
                 "--branch", branch]
    scope = [*repository.issue_hub_command, *selectors]
    records: dict[str, str] = {}
    # adjacent defects are looked up across the project: other lanes' reviews may have found them
    wide = selectors[:4]
    for finding, near in [(f, False) for f in parse(report)] + [(f, True) for f in parse(report, adjacent=True)]:
        key = ("adjacent|" if near else "") + finding.key
        with coordinator._lock:
            row = coordinator.db.execute(
                "SELECT issue_id FROM hub_findings WHERE project = ? AND branch = ? AND finding_key = ?",
                (project, branch, key)).fetchone()
        issue_id = row[0] if row else _existing(scope, wide if near else selectors, finding, timeout) or _create(
            scope, finding, cfg, branch=branch, plan_id=plan_id, head_sha=head_sha, timeout=timeout, adjacent=near)
        if not near:   # the branch's own records: the fixer's list and the trust check
            records[finding.number] = issue_id
        if not row:
            with coordinator._lock:
                coordinator.db.execute(
                    "INSERT OR IGNORE INTO hub_findings (project, branch, finding_key, issue_id, first_plan, "
                    "created_utc) VALUES (?,?,?,?,?,?)",
                    (project, branch, key, issue_id, plan_id,
                     datetime.now(timezone.utc).isoformat()))
                coordinator.db.commit()
    return records


def _existing(scope: list[str], selectors: list[str], finding: Finding, timeout: int) -> str | None:
    """A record on this branch with the same title (registered earlier, by anyone)."""
    answer = _run([*scope, "find", finding.title, *selectors, "--limit", "5"], timeout)
    for item in answer.get("items") or []:
        if _words(str(item.get("title", ""))) == _words(finding.title):
            return str(item["issue_id"])
    return None


def _create(scope: list[str], finding: Finding, cfg: dict[str, Any], *, branch: str,
            plan_id: str | None, head_sha: str | None, timeout: int, adjacent: bool = False) -> str:
    body = cfg["adjacent_description" if adjacent else "description"].strip().format_map({
        "explanation": finding.explanation or finding.title, "severity": finding.severity,
        "number": finding.number, "location": finding.location, "title": finding.title,
        "branch": branch, "plan_id": plan_id or "unknown", "head_sha": head_sha or "unknown"})
    with tempfile.NamedTemporaryFile("w", suffix=".md", encoding="utf-8", delete=False) as handle:
        handle.write(body + "\n")
        path = handle.name
    try:
        argv = [*scope, "create", "--severity", finding.severity, "--title", finding.title,
                "--description-file", path, "--refs", finding.location]
        for tag in (branch, *cfg.get("adjacent_tags" if adjacent else "tags", [])):
            argv += ["--tag", tag]
        answer = _run(argv, timeout)
    finally:
        Path(path).unlink(missing_ok=True)
    issue_id = (answer.get("issue") or {}).get("issue_id")
    if not issue_id:
        raise HubError("the Issue Hub created a record but did not return its ID")
    return str(issue_id)


def register_report(coordinator: "Coordinator", project: str, branch: str, report_path: str, *,
                    plan_id: str | None, head_sha: str | None) -> tuple[dict[str, str], str]:
    """register() for a saved report; ({F-number: ID}, error text or '').  Never raises."""
    try:
        report = Path(report_path).read_text(encoding="utf-8", errors="replace")
        records = register(coordinator, project, branch, report, plan_id=plan_id, head_sha=head_sha)
    except (HubError, ConfigError, OSError) as exc:
        with coordinator._lock:
            events.record(coordinator.db, "hub_registration_failed", plan_id=plan_id, repository=project,
                          branch=branch, error=str(exc), report=report_path)
            coordinator.db.commit()
        return {}, str(exc)
    if records:
        with coordinator._lock:
            events.record(coordinator.db, "hub_findings_registered", plan_id=plan_id, repository=project,
                          branch=branch, records=records)
            coordinator.db.commit()
    return records, ""


def sync_open_runs(coordinator: "Coordinator", project: str | None = None) -> list[str]:
    """Register the latest review report of every open routine run; one line per run.

    For findings read while the tracker was unreachable, and for reviews read before a project
    named its tracker.  Records already made are found again, so running it twice is harmless.
    """
    with coordinator._lock:
        rows = coordinator.db.execute(
            "SELECT id, project, subject, context_json FROM scenario_runs "
            "WHERE state IN ('QUEUED','RUNNING','PAUSED') ORDER BY id").fetchall()
    lines = []
    for run_id, run_project, branch, context_json in rows:
        if project and run_project != project:
            continue
        context = json.loads(context_json or "{}")
        report = context.get("report_path")
        if not report or not Path(report).is_file():
            continue
        plan_id = Path(report).parents[2].name if len(Path(report).parents) > 2 else None
        records, problem = register_report(coordinator, run_project, branch, report,
                                           plan_id=plan_id, head_sha=context.get("head_sha"))
        if records and not problem:
            with coordinator._lock:
                current = coordinator.db.execute("SELECT context_json FROM scenario_runs WHERE id = ?",
                                                 (run_id,)).fetchone()
                merged = {**json.loads(current[0] or "{}"), "hub_records": records}
                coordinator.db.execute("UPDATE scenario_runs SET context_json = ? WHERE id = ?",
                                       (json.dumps(merged), run_id))
                coordinator.db.commit()
        lines.append(f"{branch}: " + (problem or (", ".join(f"{k} {v}" for k, v in records.items())
                                                  or "no findings")))
    return lines


def _open_items(coordinator: "Coordinator", project: str) -> list[dict[str, Any]]:
    """Every open loop-review record of the project (raises HubError)."""
    repository = coordinator.config.repository(project)
    cfg = _settings()
    selectors = ["--project", repository.issue_hub_project,
                 "--repository", repository.issue_hub_repository or repository.issue_hub_project]
    answer = _run([*repository.issue_hub_command, *selectors, "find", *selectors, "--status", "OPEN",
                   "--tag", "loop-review", "--limit", str(int(cfg.get("open_records_scan", 500)))],
                  int(cfg.get("timeout_seconds", 60)))
    return list(answer.get("items") or [])


def close_fixed(coordinator: "Coordinator", project: str, branch: str, evidence: str, *,
                open_too: bool = False, keep: frozenset[str] = frozenset()) -> tuple[list[str], str | None]:
    """Close ``branch``'s records a fixer marked pending verification, with ``evidence`` appended
    (owner, 22 Nov 2026: 108 fixed records waited for a verification no step performed).

    ``open_too`` closes its OPEN records as well, except ``keep`` and deferred checks: a lane that
    converged and merged keeps open only the findings of its last review (owner, 6 Dec 2026: "only
    the remaining (M / L) issues from the last review stay open, anything else is closed
    irrespective of its current status").

    Returns the closed IDs and the problem, if the tracker could not be read or refused one."""
    repository = coordinator.config.repository(project)
    if not repository.issue_hub_project:
        return [], None
    cfg = _settings()
    timeout = int(cfg.get("timeout_seconds", 60))
    selectors = ["--project", repository.issue_hub_project,
                 "--repository", repository.issue_hub_repository or repository.issue_hub_project]
    items: list[dict[str, Any]] = []
    for status in [cfg["pending_status"], *(["OPEN"] if open_too else [])]:
        try:
            items += _run([*repository.issue_hub_command, *selectors, "find", *selectors,
                           "--status", status, "--branch", branch,
                           "--limit", str(int(cfg.get("open_records_scan", 500)))], timeout).get("items") or []
        except HubError as exc:
            return [], str(exc)
    deferred = cfg.get("deferred_check_tag")
    items = [i for i in items if str(i.get("issue_id") or "") not in keep
             and not (deferred and deferred in (i.get("tags") or []))]
    note = cfg["closed_note"].strip().format(branch=branch, evidence=evidence)
    closed, problem = [], None
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "closed.md"
        path.write_text(note + "\n", encoding="utf-8")
        for item in items:
            issue_id = str(item.get("issue_id") or "")
            if not issue_id or item.get("branch") != branch:
                continue
            try:
                _run([*repository.issue_hub_command, *selectors, "update", issue_id,
                      "--set", f"status={cfg['closed_status']}", "--append-file", str(path)], timeout)
                closed.append(issue_id)
            except HubError as exc:
                problem = f"{issue_id}: {exc}"
    return closed, problem


def close_fixed_later(coordinator: "Coordinator", project: str, branch: str, evidence: str,
                      **options: Any) -> threading.Thread:
    """``close_fixed`` off the caller's thread (the loop and the web requests do not wait for the
    tracker); the closing is recorded as a ``hub_records_closed`` event."""
    def close() -> None:
        closed, problem = close_fixed(coordinator, project, branch, evidence, **options)
        if closed or problem:
            with coordinator._lock:
                events.record(coordinator.db, "hub_records_closed", repository=project, branch=branch,
                              closed=closed, problem=problem)
                coordinator.db.commit()

    thread = threading.Thread(target=close, name=f"hub-close-{branch}", daemon=True)
    thread.start()
    return thread


def _record(item: dict[str, Any], branch: str) -> dict[str, Any]:
    return {"issue_id": str(item.get("issue_id", "")), "severity": str(item.get("severity", "")),
            "title": str(item.get("title", "")), "refs": str(item.get("refs") or ""),
            "branch": str(item.get("branch") or ""), "own": item.get("branch") == branch}


def carried(coordinator: "Coordinator", project: str, *, integration: str, merged: list[str],
            severities: tuple[str, ...]) -> list[dict[str, Any]] | None:
    """The open records the integration branch carries after a merge (owner, 28 Oct 2026): every
    open record of the integration branch, and the merged branches' open records of ``severities``
    (every severity since 5 Dec 2026: earlier rounds' records left open), less the deferred checks (records
    tagged ``deferred_check_tag``; owner, 3 Dec 2026).  [] without a tracker; None when the
    tracker cannot be read, so the integration branch is not taken as converged."""
    if not coordinator.config.repository(project).issue_hub_project:
        return []
    try:
        items = _open_items(coordinator, project)
    except HubError:
        return None
    wanted = {s.upper() for s in severities}
    deferred = str(_settings().get("deferred_check_tag") or "")
    found = [_record(item, integration) for item in items
             if item.get("issue_id") and deferred not in (item.get("tags") or []) and (
                 item.get("branch") == integration or (
                     item.get("branch") in merged and str(item.get("severity", "")).upper() in wanted))]
    order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    return sorted(found, key=lambda r: (order.get(r["severity"], 4), r["issue_id"]))


def open_records(coordinator: "Coordinator", project: str, branch: str, report: str,
                 *, skip: set[str] = frozenset()) -> list[dict[str, Any]]:
    """Open loop-review records near a fix: this branch's, and other branches' (merged ones and the
    integration branch) whose file is in a folder this branch's findings touch.

    The fixer addresses those within its task, the way it would an issue it finds while working.
    ``skip``: records already named elsewhere in the prompt.  Never raises: a tracker that cannot
    be reached leaves the list empty, and the fix starts anyway.
    """
    if not coordinator.config.repository(project).issue_hub_project:
        return []
    cfg = _settings()
    try:
        items = _open_items(coordinator, project)
    except HubError:
        return []
    folders = {_folder(f.location) for f in parse(report)}
    folders.discard("")
    near = []
    for item in items:
        issue_id = str(item.get("issue_id", ""))
        if not issue_id or issue_id in skip:
            continue
        record = _record(item, branch)
        if record["own"] or _folder(record["refs"]) in folders:
            near.append(record)
    order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    near.sort(key=lambda r: (not r["own"], order.get(r["severity"], 4), r["issue_id"]))
    return near[:int(cfg.get("max_nearby_records", 20))]


def _folder(location: str) -> str:
    path = location.split(":", 1)[0].strip("`").strip()
    return path.rsplit("/", 1)[0] if "/" in path else ""
