#!/usr/bin/env python3
"""Seed the sample project's WORKDAY scenario (data), not an executing workplan.

Default is an inspect-only preview. --apply saves a validated scenario, tool
references and any missing Bot profiles; --activate separately opts into the
background loop. No Git branch is created and no work is queued without an
explicit --enqueue of a real pushed branch.
"""
from __future__ import annotations

import argparse
import copy
import os
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Any

# Allow invocation from the repository root: python automation/scripts/seed_sample_workday.py
AUTOMATION = Path(__file__).resolve().parents[1]
if str(AUTOMATION) not in sys.path:
    sys.path.insert(0, str(AUTOMATION))

from tessallite_bot import config_store, loop_enrol, task_ledger  # noqa: E402
from tessallite_bot.config import Config, load_config, load_env_file  # noqa: E402
from tessallite_bot.coordinator import Coordinator  # noqa: E402
from tessallite_bot.models import ConfigError  # noqa: E402
from tessallite_bot.scenario_defs import IDENTIFIER  # noqa: E402

RECIPE = AUTOMATION / "tessallite_bot/data/seeds/sample_workday.toml"
DEFAULT_PROJECT = "sample"
DEFAULT_SCENARIO = "workday_loop"
PREPARATION_OWNER = "Project owner"


def recipe_data(path: Path = RECIPE) -> dict[str, Any]:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def eligible_machine(config: Config, project: str, preferred: str | None) -> tuple[str, str]:
    """Choose an *existing* enabled checkout/harness; never invent a machine."""
    if preferred and preferred not in config.machines:
        raise ConfigError(f"machine {preferred!r} is not configured")
    choices = ([config.machines[preferred]] if preferred else
               sorted(config.machines.values(),
                      key=lambda m: (m.name != "sample", not m.local, m.name)))
    for machine in choices:
        if not machine.enabled or not config.checkout(machine, project):
            continue
        harnesses = [name for name in machine.agents
                     if name in config.agents and name.lower() != "gpt"]
        if not harnesses:
            continue
        for wanted in ("claude", "codex", "pi", "opencode"):
            if wanted in harnesses:
                return machine.name, wanted
        return machine.name, harnesses[0]
    raise ConfigError(
        f"no enabled machine with a checkout and coding harness for project {project!r}. "
        "Configure its checkout, or use --without-bots to seed the scenario alone."
    )


def build_seed(
    config: Config,
    *, project: str = DEFAULT_PROJECT,
    scenario_name: str = DEFAULT_SCENARIO,
    integration_branch: str | None = None,
    machine: str | None = None,
    activate: bool = False,
    seed_bots: bool = True,
    replace_scenario: bool = False,
    source_text: str | None = None,
    recipe: dict[str, Any] | None = None,
) -> tuple[str, list[str]]:
    """Render a safe config change, preserving unrelated settings and tool adapters.

    No database, network, Git or target-file writes occur in this function.
    """
    if not IDENTIFIER.fullmatch(scenario_name):
        raise ConfigError("scenario id must use letters, digits, '_' or '-'")
    if project not in config.repositories:
        raise ConfigError(
            f"project {project!r} is not configured. Available: "
            f"{', '.join(sorted(config.repositories)) or 'none'}. "
            "Configure [repositories.sample] and a machine checkout first."
        )
    source_text = (config.source.read_text(encoding="utf-8")
                   if source_text is None else source_text)
    template = copy.deepcopy(recipe if recipe is not None else recipe_data())
    seed = template["seed"]
    desired = template["scenarios"][seed["scenario"]]
    desired["projects"] = [project]
    desired["integration_branch"] = integration_branch or seed["integration_branch"]
    desired["enabled"] = bool(activate)
    changes: list[str] = []
    updated = source_text

    # External adapters are referenced only. Existing tool definitions, even
    # disabled ones, are never overwritten or silently re-enabled.
    for tool_id, specification in template["tools"].items():
        existing = config_store.read_table(updated, ("tools", tool_id))
        if existing is not None:
            if existing.get("adapter") != specification["adapter"]:
                raise ConfigError(
                    f"tool {tool_id!r} already uses adapter {existing.get('adapter')!r}; "
                    f"expected {specification['adapter']!r}. Nothing was overwritten."
                )
            if activate and existing.get("enabled") is not True:
                raise ConfigError(
                    f"tool {tool_id!r} is disabled. Enable it explicitly in Automation "
                    "before activating the seeded scenario."
                )
            continue
        updated = config_store.replace_table(
            updated, ("tools", tool_id), specification
        )
        changes.append(f"register tool {tool_id} ({specification['adapter']})")

    # Seed *profiles*, not machines or agent binaries. Existing team members,
    # uploaded PNGs, personalities and harness preferences remain untouched.
    if seed_bots:
        profiles = template["seed"].get("bots") or {}
        missing = {
            key: entry for key, entry in profiles.items()
            if config.find_operator(key) is None and
            config.find_operator(entry["display_name"]) is None
        }
        if missing:
            name, harness = eligible_machine(config, project, machine)
            for bot_id, profile in missing.items():
                configured = {
                    **profile,
                    "machine": name,
                    "allowed_harnesses": [harness],
                    "preferred_harness": harness,
                    "instructions": (
                        "Self-review every change; record test evidence and blocker "
                        "reasons. Only modify the assigned branch and follow its "
                        "project's governing rules."
                    ),
                }
                updated = config_store.replace_table(
                    updated, ("operators", bot_id), configured
                )
                changes.append(f"add fixer Bot {profile['display_name']} on {name} ({harness})")

    prior = config_store.read_table(updated, ("scenarios", scenario_name))
    if prior is None:
        updated = config_store.replace_table(
            updated, ("scenarios", scenario_name), desired
        )
        changes.append(
            f"create {'ACTIVE' if activate else 'disabled'} {scenario_name} "
            f"scenario for {project}"
        )
    else:
        comparable = copy.deepcopy(prior)
        comparable.pop("enabled", None)
        new_comparable = copy.deepcopy(desired)
        new_comparable.pop("enabled", None)
        if comparable != new_comparable and not replace_scenario:
            raise ConfigError(
                f"scenario {scenario_name!r} already contains different steps or "
                "policies. Refusing to overwrite it; choose --scenario-id with "
                "another name, or explicitly use --replace-scenario."
            )
        if comparable != new_comparable and replace_scenario:
            # Replacing the config only; never mutates existing run snapshots.
            if prior.get("enabled") and not activate:
                desired["enabled"] = True
            updated = config_store.replace_table(
                updated, ("scenarios", scenario_name), desired
            )
            changes.append(f"replace scenario {scenario_name} with the sample recipe")
        elif activate and not prior.get("enabled"):
            comparable["enabled"] = True
            updated = config_store.replace_table(
                updated, ("scenarios", scenario_name), comparable
            )
            changes.append(f"activate scenario {scenario_name}")
        else:
            changes.append(f"preserve existing scenario {scenario_name} unchanged")

    # The complete TOML and cross-section constraints are checked again by
    # load_config in a *scratch* directory; no target file is modified.
    with tempfile.TemporaryDirectory(prefix="bot-sample-seed-") as folder:
        check_file = Path(folder) / "config.toml"
        check_file.write_text(updated, encoding="utf-8")
        validated = load_config(check_file)
        if project not in validated.scenarios[scenario_name].projects:
            raise ConfigError("seeded scenario did not retain the selected project")
        if activate and not validated.scenarios[scenario_name].enabled:
            raise ConfigError("seeded scenario was not activated")
    return updated, changes


def preparation_task(coordinator: Coordinator, project: str, scenario_name: str) -> dict[str, Any]:
    """One truthful queued action for the owner, not a fake review or execution."""
    return task_ledger.create(
        coordinator.db,
        source_type="manual",
        source_key=f"seed:sample-workday:{project}:{scenario_name}:prepare",
        title=f"Prepare and push the first {project} task branch",
        project=project,
        owner=PREPARATION_OWNER,
        trigger_type="manual",
        trigger_ref=f"{scenario_name}:setup",
        next_action=(
            "Push a small sample change branch, then ask the Chief of Staff "
            f"to add that pushed branch to scenario {scenario_name}."
        ),
        actor="sample seed",
    )


def apply_seed(
    config: Config,
    *, project: str, scenario_name: str,
    text: str, seed_prep_task: bool,
    enqueue: str | None = None,
    replace_scenario: bool = False,
) -> dict[str, Any]:
    """Persist validated config with a backup, then optionally enqueue real work."""
    if enqueue and not (config_store.read_table(text, ("scenarios", scenario_name)) or {}).get("enabled"):
        raise ConfigError("enqueuing requires the scenario to be activated (--activate)")
    coordinator = Coordinator(config)
    try:
        with coordinator._lock:
            existing = config.source.read_text(encoding="utf-8")
            if existing != text:
                # Validate again against live config before mutation, and keep
                # the existing config_store backup / atomic replacement behavior.
                if replace_scenario:
                    row = coordinator.db.execute(
                        "SELECT COUNT(*) AS n FROM scenario_runs WHERE "
                        "scenario=? AND project=? AND state IN ('QUEUED','RUNNING','PAUSED')",
                        (scenario_name, project),
                    ).fetchone()
                    if row["n"]:
                        raise ConfigError(
                            "cannot replace the scenario while it has active work"
                        )
                config_store.save_text(
                    coordinator, text, "sample-workday-seed"
                )
            task = None
            if seed_prep_task:
                task = preparation_task(coordinator, project, scenario_name)
            coordinator.db.commit()
        started = None
        if enqueue:
            # The owner explicitly supplied an existing, pushed branch. The
            # existing enrolment adapter verifies its real remote SHA.
            started = loop_enrol.enrol(coordinator, scenario_name, project, enqueue)
            if task and task["state"] not in ("COMPLETED", "CANCELLED"):
                with coordinator._lock:
                    task = task_ledger.change(
                        coordinator.db, task["id"], state="COMPLETED",
                        outcome="branch_enqueued",
                        completion="Sample branch was verified and queued",
                        evidence={
                            "branch": started["subject"],
                            "sha": started["context"]["submitted_sha"],
                            "run_id": started["id"],
                        },
                        next_action="Monitor the recorded review/fix/integration work",
                        actor="sample seed",
                    )
                    coordinator.db.commit()
        return {"scenario": scenario_name, "project": project, "preparation_task": task,
                "enqueued": started}
    finally:
        coordinator.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Preview or seed the sample review/fix/integration workflow."
    )
    parser.add_argument("--config", default=None, help="current Tessallite Bot config TOML")
    parser.add_argument("--project", default=DEFAULT_PROJECT, help="configured project (default: sample)")
    parser.add_argument("--scenario-id", default=DEFAULT_SCENARIO,
                        help="scenario identifier (default: workday_loop)")
    parser.add_argument("--integration-branch", default=None,
                        help="override the integration branch from the seed recipe")
    parser.add_argument("--machine", default=None,
                        help="existing enabled machine with sample checkout for missing Bot profiles")
    parser.add_argument("--apply", action="store_true", help="write the validated seed and backup config")
    parser.add_argument("--activate", action="store_true",
                        help="enable the scenario after seeding (requires --apply)")
    parser.add_argument("--without-bots", action="store_true",
                        help="do not create missing Atlas/Mira/Juno profiles")
    parser.add_argument("--without-prep-task", action="store_true",
                        help="do not seed the initial project-owner task")
    parser.add_argument("--replace-scenario", action="store_true",
                        help="explicitly replace a different existing scenario (no active runs)")
    parser.add_argument("--enqueue", default=None, metavar="PUSHED_BRANCH",
                        help="explicitly verify and queue an already-pushed branch (requires --apply --activate)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if (args.activate or args.replace_scenario or args.enqueue) and not args.apply:
        parser.error("--activate, --replace-scenario and --enqueue require --apply")
    if args.enqueue and not args.activate:
        parser.error("--enqueue requires --activate to be explicitly requested")
    try:
        load_env_file()
        config = load_config(args.config)
        original = config.source.read_text(encoding="utf-8")
        updated, changes = build_seed(
            config, project=args.project, scenario_name=args.scenario_id,
            integration_branch=args.integration_branch, machine=args.machine,
            activate=args.activate, seed_bots=not args.without_bots,
            replace_scenario=args.replace_scenario, source_text=original,
        )
        print(f"Project: {args.project} · scenario: {args.scenario_id}")
        print(f"Config: {config.source}")
        for change in changes:
            print(f"  - {change}")
        print("  - one QUEUED preparation task (no review or merge claimed)"
              if not args.without_prep_task else "  - no preparation task requested")
        if not args.apply:
            print("DRY RUN. No config, database, Git branch, task or tool was changed.")
            print("Run again with --apply to seed; add --activate to enable the loop.")
            return 0
        if config.source.read_text(encoding="utf-8") != original:
            raise ConfigError("config changed during preview; re-run rather than overwrite newer settings")
        outcome = apply_seed(
            config, project=args.project, scenario_name=args.scenario_id,
            text=updated, seed_prep_task=not args.without_prep_task,
            enqueue=args.enqueue, replace_scenario=args.replace_scenario,
        )
        print("APPLIED: saved scenario and any missing profiles/tools.")
        if outcome["preparation_task"]:
            print("Preparation task: " + outcome["preparation_task"]["title"])
        if outcome["enqueued"]:
            print(f"ENQUEUED: {outcome['enqueued']['subject']} at exact remote SHA "
                  f"{outcome['enqueued']['context']['submitted_sha']}")
        else:
            print("No branch was enqueued or created; no review, fix, merge, or deploy was started.")
        print("Reload/restart the Tessallite Bot web service before checking Automation.")
        print("Open Automation to see the scenario; open the task briefing for the preparation task.")
        if not args.activate:
            print("The scenario is disabled. Re-run with --apply --activate when ready.")
        return 0
    except (ConfigError, OSError, KeyError, ValueError) as exc:
        print(f"NOT APPLIED: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
