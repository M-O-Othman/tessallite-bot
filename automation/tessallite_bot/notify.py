"""Notifications: tell the owner when a plan starts, ends or waits for approval.

Channels are configuration (``[notifications.*]``):

* ``file``    — append one JSON line per event to ``path``;
* ``command`` — run ``command`` with the event as JSON on stdin;
* ``webhook`` — POST the event as JSON to the URL held in the environment
  variable named by ``url_env`` (the URL is a secret; it is never logged).

Which channels hear a plan: a saved plan names its channels in ``notify``
(``none`` = no channel); a plan typed in the chat is heard by every enabled
channel.  A channel hears only the events it lists.  A failing channel never
breaks the scheduler; the failure is written to ``notifications.log`` in the
state directory.
"""

from __future__ import annotations

import json
import os
import subprocess
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import Config
from .config_sections import NotificationConfig

__all__ = ["channels_for", "notify"]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def channels_for(config: Config, event: str, notify: list[str] | None) -> list[NotificationConfig]:
    if notify is not None and len(notify) > 0:
        names = [n for n in notify if n != "none"]
        pool = [config.notifications[n] for n in names if n in config.notifications]
    else:
        pool = list(config.notifications.values())
    return [c for c in pool if c.enabled and event in c.events]


def _deliver(channel: NotificationConfig, event: dict[str, Any]) -> None:
    body = json.dumps(event, sort_keys=True)
    if channel.kind == "file":
        path = Path(os.path.expandvars(os.path.expanduser(channel.path or "")))
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(body + "\n")
        return
    if channel.kind == "command":
        completed = subprocess.run(
            list(channel.command),
            input=body.encode("utf-8"),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=30,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(
                f"command exited with code {completed.returncode}: "
                + completed.stderr.decode("utf-8", "replace")[-300:]
            )
        return
    if channel.kind == "webhook":
        url = os.environ.get(channel.url_env or "")
        if not url:
            raise RuntimeError(f"environment variable {channel.url_env!r} is not set")
        request = urllib.request.Request(
            url,
            data=body.encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310 - configured URL
            if response.status >= 400:
                raise RuntimeError(f"webhook answered HTTP {response.status}")
        return
    raise RuntimeError(f"unknown channel kind {channel.kind!r}")


def notify(
    config: Config,
    event: str,
    plan_id: str,
    message: str,
    notify_list: list[str] | None = None,
    saved_plan: str | None = None,
    extra: dict[str, Any] | None = None,
) -> list[str]:
    """Send ``event`` to every channel that hears it; return the channels reached."""
    payload: dict[str, Any] = {
        "utc": _now(),
        "event": event,
        "plan_id": plan_id,
        "saved_plan": saved_plan,
        "message": message,
    }
    if extra:
        payload.update(extra)
    reached: list[str] = []
    for channel in channels_for(config, event, notify_list):
        try:
            _deliver(channel, payload)
            reached.append(channel.name)
        except Exception as exc:  # a channel failure must never stop the scheduler
            log = config.paths.state_root / "notifications.log"
            try:
                with log.open("a", encoding="utf-8") as handle:
                    handle.write(
                        f"{_now()} channel={channel.name} event={event} plan={plan_id} "
                        f"error={type(exc).__name__}: {str(exc)[:300]}\n"
                    )
            except OSError:
                pass
    return reached
