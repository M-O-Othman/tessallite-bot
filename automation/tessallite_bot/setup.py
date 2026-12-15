"""The guided setup's back end: turn its draft into the configuration file.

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

The steps and their fields are the Setup page's own forms (data/settings_pages.toml, page
"setup"); the draft is their values by table, saved together at the end.  Machine
tests are light: SSH reachability, Python, the checkout's origin, and which
harness commands exist.  Nothing is deployed, built, reviewed or run.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import tempfile
import tomllib
from pathlib import Path
from typing import Any

from . import settings_schema, setup_rehearsal
from .config import ConfigError, load_config
from .config_sections import AVATARS
from .config_store import read_table, replace_table
from .roles import parse_roles

__all__ = [
    "EXAMPLE_FILE",
    "TOKEN_ENV",
    "is_loopback",
    "bootstrap_host",
    "draft_from_config",
    "outdated",
    "harness_templates",
    "options",
    "steps",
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


def steps() -> list[dict[str, Any]]:
    """The guided setup's steps (data/settings_pages.toml, page "setup"), each with the sections of
    the page it shows; a section carries the fields of every page that shows its table, as the
    Setup page's own saves do."""
    shown = settings_schema.pages()
    by_id = {page["id"]: page for page in shown}
    setup_page = by_id["setup"]
    out = []
    for step in setup_page["steps"]:
        tables = step.get("tables")
        out.append({**step, "sections": [s for s in by_id[step["page"]].get("sections", [])
                                         if s.get("table") and (not tables or s["table"] in tables)]})
    return out


def _tables() -> dict[str, dict[str, Any]]:
    """The tables the guided setup writes, each with all its fields."""
    union = settings_schema.sections()
    return {s["table"]: union[s["table"]] for step in steps() for s in step["sections"]}


def draft_from_config(text: str) -> dict[str, Any]:
    """The guided setup's values, read from a configuration text: only the fields its forms show
    (other keys are kept by the save), secrets left out."""
    data = tomllib.loads(text) if text.strip() else {}
    draft: dict[str, Any] = {}
    for table, section in _tables().items():
        keys = {spec["key"] for spec in section["fields"]}

        def shown(body: dict[str, Any]) -> dict[str, Any]:
            return settings_schema.redact(section, {k: v for k, v in body.items() if k in keys})

        node = data.get(table) or {}
        if section["kind"] == "collection":
            draft[table] = {name: shown(body) for name, body in node.items() if isinstance(body, dict)}
        else:
            draft[table] = shown(node)
    return draft


def outdated(current: str, base: dict[str, Any] | None) -> str | None:
    """Why a draft made from ``base`` (the draft the page started from) must not be saved over
    the configuration text ``current``; None when ``base`` is still what the file holds.

    The guided setup sends every value its forms show, so a draft made from settings that changed
    afterwards puts the older values back (12 Dec 2026: a draft kept in the browser for three weeks
    reverted the machines' harnesses, the project instructions and the owner documents)."""
    try:
        now = draft_from_config(current)
    except Exception:  # as GET /api/setup/state: an unreadable file starts from the empty draft
        now = draft_from_config("")
    if base is not None and json.loads(json.dumps(now)) == base:
        return None
    return ("the settings have changed since this guided setup was opened, so saving it would put "
            "older values back. Press \"Start over from the current configuration\" and make the "
            "change again")


def options(text: str) -> dict[str, list[str]]:
    """The choices the steps' forms offer that do not come from the draft itself: harnesses (the
    shipped templates and those already configured), avatar symbols and roles."""
    data = tomllib.loads(text) if text.strip() else {}
    planner = data.get("planner") or {}
    _, roles = parse_roles(data.get("actions"), data.get("roles"))
    agents = {**harness_templates(), **(data.get("agents") or {})}
    return {
        "agents": sorted(agents),
        "local_agents": sorted(name for name, body in agents.items() if shutil.which(body.get("command") or name)),
        "chief_agents": [a for a in dict.fromkeys((planner.get("agent"), *(planner.get("fallback_agents") or []))) if a],
        "avatars": list(AVATARS),
        "roles": sorted(name for name, role in roles.items() if not role.pinned),
    }


def _clean_id(value: Any, what: str) -> str:
    text = str(value or "").strip()
    if not _ID.match(text):
        raise ConfigError(f"{what} {text!r}: use letters, digits, hyphens and underscores")
    return text


def _entry_defaults(table: str, name: str, body: dict[str, Any], index: int) -> dict[str, Any]:
    """What a new configuration needs that its forms may leave empty."""
    if table == "repositories":
        remote = body.get("remote_url")
        if remote and not body.get("allowed_remotes"):
            body["allowed_remotes"] = [remote]
        body.setdefault("branch_pattern", "bot/{plan_id}-{task}")
    elif table == "machines":
        if body.get("local"):
            body.pop("ssh", None)
        else:
            body.setdefault("ssh", name)
        body.setdefault("python", "python3")
        body.setdefault("remote_state_dir", "~/.local/share/tessallite-bot")
    elif table == "operators":
        body.setdefault("display_name", name)
        body.setdefault("avatar", AVATARS[index % len(AVATARS)])
    return body


def build_text(current: str | None, draft: dict[str, Any], bootstrap: bool) -> str:
    """The configuration text after applying the draft (nothing is written).  Each step's values
    are checked and coerced like a save on the Setup page; entries the draft does not mention
    are kept."""
    if bootstrap or not (current or "").strip():
        text = EXAMPLE_FILE.read_text(encoding="utf-8")
        # The example's fallback is not a provider the owner selected.
        planner = read_table(text, ("planner",)) or {}
        planner.pop("fallback_agents", None)
        text = replace_table(text, ("planner",), planner)
        for table in _EXAMPLE_ONLY:
            text = replace_table(text, (table,), None)
    else:
        text = current or ""
    tables = _tables()
    for table, incoming in draft.items():
        section = tables.get(table)
        if section is None:
            raise ConfigError(f"the guided setup does not set [{table}]")
        if section["kind"] != "collection":
            body = settings_schema.merge(section, read_table(text, (table,)) or {}, incoming or {})
            text = replace_table(text, (table,), body)
            continue
        for index, (raw_name, values) in enumerate((incoming or {}).items()):
            name = _clean_id(raw_name, f"{section['title']}: name")
            body = settings_schema.merge(section, read_table(text, (table, name)) or {}, values or {})
            text = replace_table(text, (table, name), _entry_defaults(table, name, body, index))

    data = tomllib.loads(text)
    repositories = data.get("repositories") or {}
    if len(repositories) == 1 and not any(body.get("default") for body in repositories.values()):
        (name, body), = repositories.items()
        text = replace_table(text, ("repositories", name), {**body, "default": True})
    used = {str(data.get("planner", {}).get("agent") or "")}
    used.update(data.get("planner", {}).get("fallback_agents") or [])
    for machine in (data.get("machines") or {}).values():
        used.update(machine.get("agents") or [])
    for operator in (data.get("operators") or {}).values():
        used.update(operator.get("allowed_harnesses") or [])
        used.add(str(operator.get("preferred_harness") or ""))
    used.discard("")
    existing = set(data.get("agents") or {})
    templates = harness_templates()
    for harness in sorted(used - existing):
        if harness in templates:
            text = replace_table(text, ("agents", harness), templates[harness])
    if bootstrap:
        # only the harnesses this estate uses are kept from the example
        for harness in sorted(existing - used):
            text = replace_table(text, ("agents", harness), None)

    web = read_table(text, ("web",)) or {}
    if not is_loopback(str(web.get("host") or "127.0.0.1")) and not web.get("token"):
        # a network address always needs a token, kept outside the file
        web["token_env"] = web.get("token_env") or TOKEN_ENV
        text = replace_table(text, ("web",), web)
    return text


def check(text: str, config_dir: Path, *, project: str = "", routine: str = "") -> dict[str, Any]:
    """Validate a configuration text with the real loader; summarise it in plain words."""
    web = read_table(text, ("web",)) or {}
    env_name = web.get("token_env")
    # The real token is created on save. Avoid publishing a temporary placeholder to
    # other requests or overwriting a token created by a concurrent save.
    if env_name and not os.environ.get(env_name):
        del web["token_env"]
        text = replace_table(text, ("web",), web)
    with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False, encoding="utf-8", dir=str(config_dir)) as handle:
        handle.write(text)
        path = Path(handle.name)
    try:
        config = load_config(path)
    except ConfigError as exc:
        return {"ok": False, "error": str(exc), "summary": "", "warnings": []}
    finally:
        path.unlink(missing_ok=True)
    warnings = []
    for machine in config.enabled_machines():
        if not any(config.checkout(machine, r) for r in config.repositories):
            warnings.append(f"Machine {machine.name} has no checkout of any project; it cannot run project work.")
    for project in config.repositories:
        assigned = False
        for machine in config.enabled_machines():
            checkout = config.checkout(machine, project)
            if not checkout:
                continue
            assigned = True
            if machine.local and not (Path(checkout).expanduser() / ".git").exists():
                warnings.append(f"{machine.name}: set the checkout for {project} to a local Git working tree. "
                                f"No .git entry found in {checkout}.")
        if not assigned:
            warnings.append(f"Add a checkout for {project} on an enabled machine under Machines.")
    for operator in config.operators.values():
        if not config.machines[operator.machine].enabled:
            warnings.append(f"Operator {operator.display_name} works on {operator.machine}, which is disabled.")
    if not is_loopback(config.web.host) and not env_name and not config.web.token:
        warnings.append("The web server would listen on the network without a token.")
    summary = (
        f"{len(config.repositories)} project(s) · {len(config.machines)} machine(s) · "
        f"{len(config.operators)} Bot(s) · {len(config.agents)} harness(es)"
    )
    result = {"ok": True, "error": "", "summary": summary, "warnings": warnings,
              "projects": setup_rehearsal.choices(config)}
    if project:
        result["rehearsal"] = setup_rehearsal.rehearse(config, project, routine)
    return result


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
