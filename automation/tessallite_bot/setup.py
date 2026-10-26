"""The Setup Wizard's back end: turn the wizard's draft into the configuration file.

Two modes:

* **bootstrap** - there is no valid configuration yet.  The web server starts
  in setup-only mode: it listens on the loopback interface only, starts no
  coordinator and no scheduler, and dispatches nothing.  Saving writes the
  first configuration (built on the shipped example for the sections the
  wizard does not ask about), creates the web token in the protected env file
  and restarts the server in normal mode.
* **configured** - the wizard edits an existing configuration.  It only adds
  or updates entries; it never deletes one, and it never touches plans, logs,
  saved plans or secrets.  Running jobs keep what they were dispatched with.

The draft is plain data: projects, machines, operators and tools.  Machine
tests are light: SSH reachability, Python, the checkout's origin, and which
harness commands exist.  Nothing is deployed, built, reviewed or run.
"""

from __future__ import annotations

import ipaddress
import os
import re
import secrets
import shlex
import subprocess
import tempfile
import tomllib
from pathlib import Path
from typing import Any

from .config import ConfigError, load_config
from .config_sections import AVATARS
from .config_store import read_table, replace_table

__all__ = [
    "EXAMPLE_FILE",
    "TOKEN_ENV",
    "is_loopback",
    "bootstrap_host",
    "draft_from_config",
    "harness_templates",
    "build_text",
    "check",
    "test_machine",
    "ensure_token",
]

EXAMPLE_FILE = Path(__file__).resolve().parent / "config.example.toml"
TOKEN_ENV = "TESSALLITE_BOT_WEB_TOKEN"
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
# the example's sample estate is never copied into a new configuration
_EXAMPLE_ONLY = ("machines", "aliases", "repositories", "git", "operators", "plans", "schedules")


def is_loopback(host: str | None) -> bool:
    if not host or host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def bootstrap_host(requested: str | None) -> str:
    """Setup-only mode is never reachable from the network."""
    return requested if requested and is_loopback(requested) else "127.0.0.1"


def harness_templates() -> dict[str, dict[str, Any]]:
    """The harness definitions shipped in the example (codex, claude, pi, opencode, gpt)."""
    return tomllib.loads(EXAMPLE_FILE.read_text(encoding="utf-8")).get("agents") or {}


def _list(value: Any) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, str):
        return [v.strip() for v in re.split(r"[\n,]", value) if v.strip()]
    return [str(v).strip() for v in value if str(v).strip()]


def draft_from_config(text: str) -> dict[str, Any]:
    """The wizard's fields, filled from an existing configuration text."""
    data = tomllib.loads(text) if text.strip() else {}
    machines = data.get("machines") or {}
    web = data.get("web") or {}
    return {
        "projects": [
            {
                "id": name,
                "display_name": body.get("display_name", ""),
                "remote_url": body.get("remote_url", ""),
                "base_branch": body.get("base_branch", ""),
                "protected_branches": body.get("protected_branches", ["main"]),
                "default": bool(body.get("default", False)),
                "ci_command": body.get("ci_command", ""),
                "deploy_command": body.get("deploy_command", ""),
            }
            for name, body in (data.get("repositories") or {}).items()
        ],
        "machines": [
            {
                "id": name,
                "local": bool(body.get("local", False)),
                "ssh": body.get("ssh", ""),
                "ssh_user": body.get("ssh_user", ""),
                "python": body.get("python", "python3"),
                "agents": body.get("agents", []),
                "checkouts": body.get("checkouts", {}),
                "repo": body.get("repo", ""),
                "worktree_root": body.get("worktree_root", ""),
                "create_worktree": bool(body.get("create_worktree", False)),
                "max_jobs": body.get("max_jobs"),
                "enabled": bool(body.get("enabled", True)),
            }
            for name, body in machines.items()
        ],
        "operators": [
            {"id": name, **{k: body.get(k) for k in ("display_name", "avatar", "machine", "allowed_harnesses",
                                                     "preferred_harness", "description", "instructions", "personality")}}
            for name, body in (data.get("operators") or {}).items()
        ],
        "tools": {
            "planner_agent": (data.get("planner") or {}).get("agent", ""),
            "gpt_command": (data.get("gpt") or {}).get("command", ""),
            "background_tick": bool(web.get("background_tick", True)),
            "web_host": web.get("host", "127.0.0.1"),
            "web_port": web.get("port", 8123),
            "token_env": web.get("token_env", ""),
            "token_inline": bool(web.get("token")),
        },
    }


def _clean_id(value: Any, what: str) -> str:
    text = str(value or "").strip()
    if not _ID.match(text):
        raise ConfigError(f"{what} {text!r}: use letters, digits, hyphens and underscores")
    return text


def _merge(existing: dict[str, Any] | None, updates: dict[str, Any]) -> dict[str, Any]:
    merged = dict(existing or {})
    for key, value in updates.items():
        if value is None or value == "":
            merged.pop(key, None)
        else:
            merged[key] = value
    return merged


def build_text(current: str | None, draft: dict[str, Any], bootstrap: bool) -> str:
    """The configuration text after applying the draft (nothing is written)."""
    if bootstrap or not (current or "").strip():
        text = EXAMPLE_FILE.read_text(encoding="utf-8")
        for table in _EXAMPLE_ONLY:
            text = replace_table(text, (table,), None)
    else:
        text = current or ""
    templates = harness_templates()

    projects = draft.get("projects") or []
    for project in projects:
        pid = _clean_id(project.get("id"), "project id")
        existing = read_table(text, ("repositories", pid))
        remote = str(project.get("remote_url") or "").strip()
        body = _merge(existing, {
            "display_name": project.get("display_name"),
            "remote_url": remote,
            "allowed_remotes": _list(project.get("allowed_remotes")) or ([remote] if remote else None),
            "base_branch": project.get("base_branch"),
            "protected_branches": _list(project.get("protected_branches")) or ["main"],
            "default": bool(project.get("default")) or len(projects) == 1,
            "ci_command": project.get("ci_command"),
            "deploy_command": project.get("deploy_command"),
        })
        body.setdefault("branch_pattern", "bot/{plan_id}-{task}")
        text = replace_table(text, ("repositories", pid), body)

    used_harnesses: set[str] = set()
    for machine in draft.get("machines") or []:
        mid = _clean_id(machine.get("id"), "machine name")
        agents = _list(machine.get("agents"))
        used_harnesses.update(agents)
        local = bool(machine.get("local"))
        body = _merge(read_table(text, ("machines", mid)), {
            "enabled": bool(machine.get("enabled", True)),
            "local": local,
            "ssh": None if local else (machine.get("ssh") or mid),
            "ssh_user": machine.get("ssh_user"),
            "python": machine.get("python") or "python3",
            "agents": agents,
            "worktree_root": machine.get("worktree_root"),
            "create_worktree": bool(machine.get("create_worktree")),
            "max_jobs": int(machine["max_jobs"]) if machine.get("max_jobs") not in (None, "") else None,
            "remote_state_dir": "~/.local/share/tessallite-bot",
        })
        checkouts = {str(k): str(v) for k, v in (machine.get("checkouts") or {}).items() if str(v).strip()}
        if checkouts:
            body["checkouts"] = checkouts
        text = replace_table(text, ("machines", mid), body)

    for operator in draft.get("operators") or []:
        oid = _clean_id(operator.get("id") or operator.get("display_name"), "operator id")
        avatar = operator.get("avatar") or AVATARS[0]
        used_harnesses.update(_list(operator.get("allowed_harnesses")))
        body = _merge(read_table(text, ("operators", oid)), {
            "display_name": operator.get("display_name") or oid,
            "avatar": avatar,
            "machine": operator.get("machine"),
            "allowed_harnesses": _list(operator.get("allowed_harnesses")),
            "preferred_harness": operator.get("preferred_harness"),
            "description": operator.get("description"),
            "instructions": operator.get("instructions"),
            "personality": operator.get("personality"),
        })
        text = replace_table(text, ("operators", oid), body)

    tools = draft.get("tools") or {}
    planner = tools.get("planner_agent")
    if planner:
        used_harnesses.add(planner)
    existing_agents = set((tomllib.loads(text).get("agents") or {}).keys())
    for harness in sorted(used_harnesses - existing_agents):
        if harness in templates:
            text = replace_table(text, ("agents", harness), templates[harness])
    if bootstrap:
        # only the harnesses this estate uses are kept from the example
        for harness in sorted(existing_agents - used_harnesses):
            text = replace_table(text, ("agents", harness), None)
    if planner:
        body = read_table(text, ("planner",)) or {}
        body["agent"] = planner
        text = replace_table(text, ("planner",), body)
    if tools.get("gpt_command"):
        body = read_table(text, ("gpt",)) or {}
        body["command"] = tools["gpt_command"]
        text = replace_table(text, ("gpt",), body)
        if read_table(text, ("agents", "gpt")):
            agent = read_table(text, ("agents", "gpt"))
            agent["command"] = tools["gpt_command"]
            text = replace_table(text, ("agents", "gpt"), agent)

    web = read_table(text, ("web",)) or {}
    host = str(tools.get("web_host") or web.get("host") or "127.0.0.1")
    web.update(host=host, port=int(tools.get("web_port") or web.get("port") or 8123),
               background_tick=bool(tools.get("background_tick", True)))
    if not is_loopback(host) and not web.get("token"):
        # a network address always needs a token, kept outside the file
        web["token_env"] = web.get("token_env") or TOKEN_ENV
    text = replace_table(text, ("web",), web)
    return text


def check(text: str, config_dir: Path) -> dict[str, Any]:
    """Validate a configuration text with the real loader; summarise it in plain words."""
    with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False, encoding="utf-8", dir=str(config_dir)) as handle:
        handle.write(text)
        path = Path(handle.name)
    env_name = (tomllib.loads(text).get("web") or {}).get("token_env")
    added = False
    if env_name and not os.environ.get(env_name):
        os.environ[env_name] = "validation-placeholder"  # the real token is created on save
        added = True
    try:
        config = load_config(path)
    except ConfigError as exc:
        return {"ok": False, "error": str(exc), "summary": "", "warnings": []}
    finally:
        path.unlink(missing_ok=True)
        if added:
            os.environ.pop(env_name, None)
    warnings = []
    for machine in config.enabled_machines():
        if not any(config.checkout(machine, r) for r in config.repositories):
            warnings.append(f"Machine {machine.name} has no checkout of any project; it cannot run project work.")
    for operator in config.operators.values():
        if not config.machines[operator.machine].enabled:
            warnings.append(f"Operator {operator.display_name} works on {operator.machine}, which is disabled.")
    if not is_loopback(config.web.host) and not config.web.token_env and not config.web.token:
        warnings.append("The web server would listen on the network without a token.")
    summary = (
        f"{len(config.repositories)} project(s) · {len(config.machines)} machine(s) · "
        f"{len(config.operators)} Bot(s) · {len(config.agents)} harness(es)"
    )
    return {"ok": True, "error": "", "summary": summary, "warnings": warnings}


def test_machine(machine: dict[str, Any], harness_commands: dict[str, str], timeout: int = 15) -> dict[str, Any]:
    """Light connection test: reachability, Python, checkout origins, harness commands."""
    python = shlex.quote(str(machine.get("python") or "python3"))
    lines = [f"echo python: $({python} --version 2>&1)"]
    for project, path in (machine.get("checkouts") or {}).items():
        quoted = shlex.quote(str(path))
        lines.append(
            f"echo checkout {shlex.quote(project)}: $(git -C {quoted} remote get-url origin 2>&1 | head -1)"
        )
    for name, command in harness_commands.items():
        cmd = shlex.quote(command)
        lines.append(f"if command -v {cmd} >/dev/null 2>&1 || test -x {cmd}; then echo harness {name}: yes; "
                     f"else echo harness {name}: no; fi")
    script = "; ".join(lines)
    if machine.get("local"):
        argv = ["/bin/sh", "-c", script]
    else:
        target = str(machine.get("ssh") or machine.get("id") or "")
        if not target or not re.match(r"^[A-Za-z0-9._-]+$", target):
            return {"ok": False, "output": "", "error": "give the machine's host name"}
        if machine.get("ssh_user"):
            target = f"{machine['ssh_user']}@{target}"
        from .coordinator import remote_command_for
        argv = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "--", target,
                remote_command_for(str(machine.get("remote_shell") or "posix"), script)]
    try:
        completed = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "output": "", "error": f"{type(exc).__name__}: {exc}"}
    found = {
        m.group(1): m.group(2) == "yes"
        for m in re.finditer(r"^harness (\S+): (yes|no)$", completed.stdout, re.M)
    }
    return {
        "ok": completed.returncode == 0,
        "output": completed.stdout.strip()[-2000:],
        "error": completed.stderr.strip()[-500:],
        "harnesses": found,
    }


def ensure_token(env_name: str, env_file: Path) -> bool:
    """Create the web token in the protected env file if it is not there yet."""
    existing = env_file.read_text(encoding="utf-8").splitlines() if env_file.is_file() else []
    if any(line.split("=", 1)[0].strip() == env_name for line in existing if "=" in line):
        return False
    env_file.parent.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(24)
    old = os.umask(0o077)
    try:
        with env_file.open("a", encoding="utf-8") as handle:
            if existing and existing[-1].strip():
                handle.write("\n")
            handle.write(f"{env_name}={token}\n")
    finally:
        os.umask(old)
    os.chmod(env_file, 0o600)
    os.environ.setdefault(env_name, token)
    return True
