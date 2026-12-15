"""Compare local worker inventories without executing deployment files or contacting hosts."""
from __future__ import annotations

import argparse
import json
import re
import shlex
import tomllib
from pathlib import Path


def inventory(path: Path) -> dict:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    workers = {}
    for name, bot in data["operators"].items():
        key = bot["machine"]
        machine = data["machines"].get(key)
        if not machine or machine.get("local") or machine.get("ssh") != key:
            raise ValueError(f"{name} needs a team machine with a matching SSH alias")
        if data["aliases"].get(key) != key:
            raise ValueError(f"Check the machine alias for {key}")
        if not machine.get("checkouts") or set(machine["checkouts"]) - data["repositories"].keys():
            raise ValueError(f"Check project references for {key}")
        if set(bot.get("allowed_harnesses", [])) - set(machine["agents"]):
            raise ValueError(f"Check allowed harnesses for {name}")
        worker = workers.setdefault(key, {"machine": machine, "operators": {}})
        worker["operators"][name] = bot
    roots = [worker["machine"].get("worktree_root") for worker in workers.values()]
    if not all(roots) or len(set(roots)) != len(roots):
        raise ValueError("Each team machine needs its own worktree root")
    if not workers:
        raise ValueError("The inventory has no team workers")
    return workers


def preview(folder: Path, candidate: Path | None = None) -> dict:
    template = folder / "config.template.toml"
    current = inventory(template)
    desired = inventory(candidate) if candidate else current
    setup = (folder / "setup.sh").read_text(encoding="utf-8")
    ssh = (folder / "ssh-team.conf").read_text(encoding="utf-8")
    team, = re.findall(r"^TEAM=\(([^)]*)\)$", setup, re.M)
    hosts, = re.findall(r"^Host\s+(.+)$", ssh, re.M)
    references = {"setup.sh": [n.lower() for n in shlex.split(team)], "ssh-team.conf": shlex.split(hosts)}
    changes = {}
    for source, names in references.items():
        if len(names) != len(set(names)):
            raise ValueError(f"Duplicate team member in {source}")
        if set(names) != desired.keys():
            changes[source] = {"add": sorted(desired.keys() - set(names)), "remove": sorted(set(names) - desired.keys())}
    return {
        "workers": sorted(desired),
        "provision": sorted(desired.keys() - current.keys()),
        "update": sorted(k for k in current.keys() & desired.keys() if current[k] != desired[k]),
        "absent_from_candidate": sorted(current.keys() - desired.keys()),
        "reference_changes": changes,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="Local folder with the template, setup script and SSH team list")
    parser.add_argument("--candidate", type=Path, help="Proposed configuration TOML")
    args = parser.parse_args()
    try:
        report = preview(args.folder, args.candidate)
    except (ValueError, KeyError, OSError, TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
