"""Move a routine's progress from one bot to another (for example to a new host).

``export_state`` reads the waiting runs of one routine and project: the step each branch is
at, its context, the text of the review report and decision it carries, and the integration
branch's trust.  ``import_state`` queues the same runs on the receiving bot at the same step,
writes the reports to its own state folder and records the trust, so nothing is reviewed
again.  Both refuse while the routine is switched on there, and the export refuses while a
step is running: switch the routine off and let the running step finish first.

Bots are per machine: which Bot worked on a branch is not carried; the receiving bot hands
the next step to its own free Bots.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import routines, scenario_runs
from .models import ConfigError

if TYPE_CHECKING:
    from .coordinator import Coordinator

__all__ = ["export_state", "import_state", "FORMAT"]

FORMAT = "tessallite-bot-loop-handover/1"
# facts that only mean something on the bot that wrote them
_LOCAL_KEYS = ("loop_plan", "loop_bot", "report_path")


def _switched_off(coordinator: "Coordinator", scenario: str) -> None:
    if routines.is_on(coordinator.db, scenario):
        raise ConfigError(f"switch routine {scenario!r} off here first")


def export_state(coordinator: "Coordinator", scenario: str, project: str) -> dict[str, Any]:
    _switched_off(coordinator, scenario)
    with coordinator._lock:
        busy = coordinator.db.execute(
            "SELECT subject FROM scenario_runs WHERE scenario = ? AND project = ? "
            "AND (state = 'RUNNING' OR claim_token IS NOT NULL)", (scenario, project)).fetchall()
        if busy:
            names = ", ".join(row["subject"] for row in busy)
            raise ConfigError(f"a step is still running for {names}; wait until it finishes")
        rows = coordinator.db.execute(
            "SELECT subject, state, event, context_json FROM scenario_runs WHERE scenario = ? "
            "AND project = ? AND state IN ('QUEUED','PAUSED') ORDER BY id", (scenario, project)).fetchall()
        trust = coordinator.db.execute(
            "SELECT branch, trusted, sha, reason FROM integration_trust WHERE scenario = ? AND project = ?",
            (scenario, project)).fetchall()
    runs = []
    for row in rows:
        context = json.loads(row["context_json"])
        report = context.get("report_path")
        decision = context.get("decision") or {}
        record = decision.get("record") if isinstance(decision, dict) else None
        runs.append({
            "branch": row["subject"], "state": row["state"], "event": row["event"],
            "context": {k: v for k, v in context.items() if k not in _LOCAL_KEYS},
            "report": Path(report).read_text(encoding="utf-8", errors="replace")
            if report and Path(report).is_file() else None,
            "decision_record": Path(record).read_text(encoding="utf-8", errors="replace")
            if record and Path(record).is_file() else None,
        })
    return {"format": FORMAT, "scenario": scenario, "project": project,
            "exported_utc": datetime.now(timezone.utc).isoformat(), "runs": runs,
            "trust": [dict(row) for row in trust]}


def import_state(coordinator: "Coordinator", bundle: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(bundle, dict) or bundle.get("format") != FORMAT:
        raise ConfigError(f"not a loop handover file (expected format {FORMAT})")
    scenario, project = bundle["scenario"], bundle["project"]
    _switched_off(coordinator, scenario)
    active = scenario_runs.active_subjects(coordinator, scenario, project)
    clash = sorted(active & {run["branch"] for run in bundle["runs"]})
    if clash:
        raise ConfigError(f"already in routine {scenario!r} here: {', '.join(clash)}")
    # check every step before queuing any, so a bad file imports nothing
    definition = coordinator.config.scenarios.get(scenario)
    if definition is None or project not in definition.projects:
        raise ConfigError(f"routine {scenario!r} does not run project {project!r} here")
    unknown = sorted({run["event"] for run in bundle["runs"]} - set(definition.steps))
    if unknown:
        raise ConfigError(f"routine {scenario!r} here has no step {', '.join(unknown)}")
    folder = coordinator.config.paths.state_root / "handover" / scenario
    imported = []
    for run in bundle["runs"]:
        context = dict(run["context"])
        place = folder / re.sub(r"[^A-Za-z0-9._-]+", "_", run["branch"])
        if run.get("report") is not None:
            place.mkdir(parents=True, exist_ok=True)
            (place / "review-report.md").write_text(run["report"], encoding="utf-8")
            context["report_path"] = str(place / "review-report.md")
        if run.get("decision_record") is not None and isinstance(context.get("decision"), dict):
            place.mkdir(parents=True, exist_ok=True)
            (place / "decision.json").write_text(run["decision_record"], encoding="utf-8")
            context["decision"] = {**context["decision"], "record": str(place / "decision.json")}
        sha = context.pop("submitted_sha", None)
        context.pop("integration", None)   # enqueue sets it from this bot's routine
        context["enrolled_by"] = f"handover from another bot ({bundle.get('exported_utc', '')})"
        row = scenario_runs.enqueue(coordinator, scenario, project, run["branch"], sha=sha,
                                    context=context, start_event=run["event"])
        if run["state"] == "PAUSED":
            with coordinator._lock:
                coordinator.db.execute("UPDATE scenario_runs SET state = 'PAUSED' WHERE id = ?", (row["id"],))
                coordinator.db.commit()
        imported.append({"branch": run["branch"], "event": run["event"], "state": run["state"]})
    for item in bundle["trust"]:
        scenario_runs.set_trust(coordinator, scenario, project, item["branch"],
                                trusted=bool(item["trusted"]), sha=item["sha"],
                                reason=f"handover: {item['reason']}")
    return {"scenario": scenario, "project": project, "runs": imported, "trust": len(bundle["trust"])}
