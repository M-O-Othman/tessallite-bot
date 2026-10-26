"""Keep a machine awake while it has work: one open SSH session per machine that needs it.

WSL on Windows stops a distro it considers idle, and it counts only sessions attached from the
Windows side, not services running inside; a job started there as a background service is
stopped with the distro.  For a machine with ``keep_awake``, the coordinator therefore holds a
session open (a long ``sleep`` run through the machine's shell) while at least one job runs
there, and closes it when the last one ends, so the machine may idle as before.  Jobs do not
depend on this session: they run as their own processes, so a dropped session only has to be
reopened on the next scheduler pass, well within WSL's idle window.
"""
from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from .config import Config, MachineConfig

__all__ = ["KeepAwake"]

# how long one session lasts before it is opened again (it is reopened on the next pass)
SESSION_SECONDS = 3600


class KeepAwake:
    def __init__(self, ssh_argv: Callable[["MachineConfig", str], list[str]]) -> None:
        self._ssh_argv = ssh_argv
        self._sessions: dict[str, subprocess.Popen] = {}

    def update(self, config: "Config", busy_machines: set[str]) -> None:
        """Hold a session open on every keep-awake machine with work; close the others."""
        wanted = {name for name in busy_machines
                  if (m := config.machines.get(name)) is not None and m.keep_awake and not m.local and m.enabled}
        for name in list(self._sessions):
            if name not in wanted:
                self._close(name)
        for name in wanted:
            session = self._sessions.get(name)
            if session is None or session.poll() is not None:
                self._sessions[name] = subprocess.Popen(
                    self._ssh_argv(config.machines[name], f"sleep {SESSION_SECONDS}"),
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def awake(self) -> list[str]:
        """Machines a session is holding open now."""
        return sorted(n for n, s in self._sessions.items() if s.poll() is None)

    def close(self) -> None:
        for name in list(self._sessions):
            self._close(name)

    def _close(self, name: str) -> None:
        session = self._sessions.pop(name)
        if session.poll() is None:
            session.terminate()
            try:
                session.wait(timeout=5)
            except subprocess.TimeoutExpired:
                session.kill()
