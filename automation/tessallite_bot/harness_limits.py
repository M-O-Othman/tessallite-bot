"""Another harness when a provider limit hits.

A harness refused for a provider reason (a usage, rate or capacity limit) is remembered as
limited on that machine until the time the provider named ("try again at ..."), or for
``provider_limit_hold_seconds`` when it named none.  Until then:

* the Chief of Staff's model calls go to the next harness of ``[planner] agent`` and
  ``[planner] fallback_agents`` (``run_chief``), and the refused call is tried again on it;
* a fix goes to the Bot's next allowed harness (``bot_harness``); only the harnesses the Bot
  lists in ``allowed_harnesses`` are used, so a Bot without that list keeps its one harness.

When every harness is limited the first can still be tried until scheduled rechecks begin.
Each recheck admits one call per machine and harness. A successful call proves its
limit has ended, so its record is forgotten (``lift``; 2 Dec 2026: Codex worked again from
17:34, its records said "until 3 Dec 21:31", and no queued lane could start, since the queue
starts a lane only for a Bot with a harness free of limits).  The record is a small file in the
state folder.
"""
from __future__ import annotations

import json
import os
import threading
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from dataclasses import replace

from .agents import args_with_model, run_agent
from .roles import agent_rules

if TYPE_CHECKING:
    from .agents import AgentRun
    from .config import AgentConfig, Config, OperatorConfig
    from .models import AgentContext

__all__ = ["CONTROLLER", "note", "lift", "challenge", "reserve", "retry_schedule", "challenge_interval", "limited", "chief_agents", "bot_harnesses", "bot_harness", "has_free_harness",
           "run_chief"]

CONTROLLER = "controller"   # the machine name the Chief of Staff's own calls are recorded under
_LOCK = threading.RLock()
_ACTIVE: Counter[tuple[Path, str]] = Counter()


def _file(config: "Config") -> Path:
    return config.paths.state_root / "harness-limits.json"


def _load(config: "Config") -> dict[str, Any]:
    try:
        data = json.loads(_file(config).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _key(machine: str, harness: str) -> str:
    return f"{machine}/{harness}"


def _settings() -> dict[str, Any]:
    from .loop_adapters import settings   # data/loop_prompts.toml

    return settings()


def _save(config: "Config", data: dict[str, Any]) -> None:
    path = _file(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(temp, path)


def note(config: "Config", machine: str, harness: str, line: str,
         until: datetime | None = None) -> datetime:
    """``harness`` on ``machine`` refused for a provider reason; limited until ``until``."""
    now = datetime.now(timezone.utc)
    if until is None or until <= now:
        until = now + timedelta(seconds=float(_settings().get("provider_limit_hold_seconds", 1800)))
    with _LOCK:
        data = {k: v for k, v in _load(config).items()
                if datetime.fromisoformat(v["until"]) > now}   # forget the ended ones
        key = _key(machine, harness)
        entry = {"until": until.isoformat(), "line": line[:300], "noted": now.isoformat()}
        if data.get(key, {}).get("probe"):
            entry["probe"] = "spent"
        data[key] = entry
        _save(config, data)
    return until


def lift(config: "Config", machine: str, harness: str) -> bool:
    """``harness`` on ``machine`` just completed a call: forget its limit.  True when one was
    in force."""
    key = _key(machine, harness)
    with _LOCK:
        data = _load(config)
        if key not in data:
            return False
        del data[key]
        _save(config, data)
    return True


def challenge_interval() -> float:
    return float(_settings()["limit_challenge_seconds"])


def retry_schedule(config: "Config", project: str, adapter: str) -> datetime | None:
    """Earliest eligibility for an automatic retry. Capacity may still delay dispatch."""
    from .roles import can_fix

    if adapter in ("chief_of_staff", "chief_merge"):
        keys = {_key(CONTROLLER, name) for name in (config.planner.agent, *config.planner.fallback_agents)}
    elif adapter == "fixer_bot":
        keys = {_key(bot.machine, name) for bot in config.operators.values()
                if can_fix(config, bot) and bot.machine in config.machines and config.machines[bot.machine].enabled
                and config.checkout(config.machines[bot.machine], project) for name in bot_harnesses(config, bot)}
    else:
        return None
    entries = _load(config)
    now = datetime.now(timezone.utc)
    interval = timedelta(seconds=challenge_interval())
    dates = []
    for key in keys:
        entry = entries.get(key)
        if not entry or entry.get("probe") == "ready":
            return now
        dates.extend((datetime.fromisoformat(entry["until"]), datetime.fromisoformat(entry["noted"]) + interval))
    return min(dates, default=None)


def challenge(config: "Config", every_seconds: float, busy: tuple[tuple[str, str], ...] = ()) -> list[str]:
    """Offer one retry per overdue resource without forgetting the provider deadline."""
    now = datetime.now(timezone.utc)
    with _LOCK:
        data = _load(config)
        running = {_key(machine, agent) for machine, agent in busy}
        due = [k for k, v in data.items() if datetime.fromisoformat(v["until"]) > now
               and k not in running and not _ACTIVE[(_file(config), k)]
               and v.get("probe") != "ready"
               and (now - datetime.fromisoformat(v["noted"])).total_seconds() >= every_seconds]
        if due:
            for key in due:
                data[key]["probe"] = "ready"
            _save(config, data)
    return due


def reserve(config: "Config", machine: str, harness: str) -> str | None:
    """Consume a pending retry at launch. Return the refusal if a retry was already taken.

    Persist the time before launch so a controller restart cannot reopen the same retry.
    A crashed launch becomes eligible at the next challenge or provider reset.
    """
    key = _key(machine, harness)
    with _LOCK:
        now = datetime.now(timezone.utc)
        data = _load(config)
        entry = data.get(key)
        if not entry or not entry.get("probe") or datetime.fromisoformat(entry["until"]) <= now:
            return None
        if entry["probe"] != "ready":
            return entry["line"]
        entry.update(probe="spent", noted=now.isoformat())
        _save(config, data)
    return None


def in_force(config: "Config") -> list[str]:
    """The machine/harness pairs whose limit is still in force."""
    now = datetime.now(timezone.utc)
    return [k for k, v in _load(config).items() if datetime.fromisoformat(v["until"]) > now]


def clear(config: "Config") -> list[str]:
    """The owner says the provider limit has ended: forget every limit in force; returns the
    machine/harness pairs that were limited (23 Nov 2026: the owner reset the Codex limit, and
    the limits noted until 27 Nov stayed)."""
    with _LOCK:
        lifted = in_force(config)
        path = _file(config)
        if path.exists():
            path.unlink()
    return lifted


def limited(config: "Config", machine: str, harness: str) -> dict[str, Any] | None:
    """The limit still in force for ``harness`` on ``machine`` ({"until", "line"}), or None."""
    entry = _load(config).get(_key(machine, harness))
    if entry and entry.get("probe") != "ready" and datetime.fromisoformat(entry["until"]) > datetime.now(timezone.utc):
        return entry
    return None


def chief_agents(config: "Config") -> list[str]:
    """The Chief of Staff's harnesses in order, the limited ones last."""
    names = list(dict.fromkeys((config.planner.agent, *config.planner.fallback_agents)))
    return sorted(names, key=lambda name: limited(config, CONTROLLER, name) is not None)


def bot_harnesses(config: "Config", operator: "OperatorConfig") -> list[str]:
    """The harnesses a fix may use: the Bot's own, then the others it explicitly allows."""
    first = config.operator_harness(operator)
    return list(dict.fromkeys((first, *operator.allowed_harnesses)))


def bot_harness(config: "Config", operator: "OperatorConfig") -> str:
    """The Bot's first harness that is not limited on its machine (its own one when all are)."""
    names = bot_harnesses(config, operator)
    return next((name for name in names if not limited(config, operator.machine, name)), names[0])


def has_free_harness(config: "Config", operator: "OperatorConfig") -> bool:
    return any(not limited(config, operator.machine, name) for name in bot_harnesses(config, operator))


def with_rules(prompt_file: str) -> None:
    """Add the rules every agent call is given to a Chief call's prompt, once."""
    rules = agent_rules()
    path = Path(prompt_file)
    if not rules or not path.is_file():
        return
    text = path.read_text(encoding="utf-8")
    if rules not in text:
        path.write_text(text.rstrip() + "\n\n" + rules + "\n", encoding="utf-8")


def run_chief(config: "Config", context_for: Callable[["AgentConfig"], "AgentContext"],
              cwd: str, env: dict[str, str] | None = None) -> tuple["AgentConfig", "AgentRun"]:
    """Run one Chief of Staff call; a provider refusal moves it to the next harness.

    ``context_for`` builds the call's context for a harness (its sandbox differs).  Returns the
    harness used and its result; the caller reads the result as before.
    """
    from .loop_adapters import ProviderError, _provider_line, retry_at

    names = chief_agents(config)
    for index, name in enumerate(names):
        resource = (_file(config), _key(CONTROLLER, name))
        with _LOCK:
            refusal = reserve(config, CONTROLLER, name)
            if refusal is None:
                _ACTIVE[resource] += 1
        if refusal is not None:
            if any(not limited(config, CONTROLLER, other) for other in names[index + 1:]):
                continue
            raise ProviderError(refusal)
        try:
            agent = config.agent(name)
            context = context_for(agent)
            if context.mode != "read":
                # the working rules (work alone, here, in one session) are for calls that change
                # files; given to the read-only chat they made it refuse to act (owner, 30 Oct)
                with_rules(context.prompt_file)
            model, effort = config.chief_model(name)
            asked = agent if not (model or effort) else replace(   # the Chief's own model and effort
                agent, args=tuple(args_with_model(agent, context.mode, model, effort)), extra_args_by_mode={})
            run = run_agent(asked, context, cwd=cwd, env=env, grace_seconds=config.worker.job_process_grace_seconds)
            if run.exit_code == 0 and not run.timed_out:
                lift(config, CONTROLLER, name)
                return agent, run
            # The live log spans attempts. Only this process's output can justify its limit.
            line = _provider_line(run.stderr) or _provider_line(run.stdout)
            run.provider_line = line
            if not line:
                return agent, run   # not a provider refusal: the caller handles the failure
            note(config, CONTROLLER, name, line, retry_at(line))
        finally:
            with _LOCK:
                _ACTIVE[resource] -= 1
                if not _ACTIVE[resource]:
                    del _ACTIVE[resource]
        if index + 1 < len(names) and limited(config, CONTROLLER, names[index + 1]):
            return agent, run   # the next harness is limited too: report this refusal
    return agent, run
