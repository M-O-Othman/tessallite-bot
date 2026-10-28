"""Dispatch-specific launch fencing and process evidence (also shipped standalone).

The worker inherits the launch lock across exec. An unlocked dispatch can be
fenced permanently, including when SSH never reached the launch command. A late
launch then refuses to execute. Process birth evidence prevents PID reuse from
authorizing Stop. No connectivity or malformed evidence ever proves termination.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import signal
import sys

KEYS = ("plan_id", "job_id", "machine", "attempt", "dispatch_id")


def identity(payload: dict) -> dict:
    return {key: payload[key] for key in KEYS}


def _save(value: dict) -> None:
    path = Path("launch.json")
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(value), encoding="utf-8")
    os.replace(temporary, path)


def _birth(pid: int) -> dict:
    stat = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return {"pid": pid, "start": stat[19],
            "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip()}


def run() -> None:
    expected = identity(json.loads(Path("payload.json").read_text()))
    with open("launch.lock", "a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if Path("launch.json").exists():
            # A probe fenced this dispatch, or it has already been launched.
            raise SystemExit(1)
        _save({**expected, "state": "running", **_birth(os.getpid())})
        os.set_inheritable(lock.fileno(), True)
        os.execv(sys.executable, [sys.executable, "worker.py", "--payload", "payload.json"])


def probe(expected: dict, *, stop: bool = False) -> dict:
    if identity(json.loads(Path("payload.json").read_text())) != expected:
        return {**expected, "state": "unknown"}
    with open("launch.lock", "a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            receipt = json.loads(Path("launch.json").read_text())
            if identity(receipt) != expected or receipt.get("state") != "running":
                return {**expected, "state": "unknown"}
            pid = int(receipt["pid"])
            if {key: receipt[key] for key in ("pid", "start", "boot")} != _birth(pid):
                return {**expected, "state": "unknown"}
            if stop:
                # Open a stable process handle, then recheck birth before signalling.
                fd = os.pidfd_open(pid)
                try:
                    if {key: receipt[key] for key in ("pid", "start", "boot")} != _birth(pid):
                        return {**expected, "state": "unknown"}
                    signal.pidfd_send_signal(fd, signal.SIGTERM)
                finally:
                    os.close(fd)
            return {**expected, "state": "alive", "pid": pid}
        # Holding the same lock as run proves no worker owns this dispatch.
        # Publish the fence before replying so a delayed start cannot race recovery.
        _save({**expected, "state": "terminated"})
        return {**expected, "state": "dead"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("run", "probe", "stop"))
    parser.add_argument("--identity")
    args = parser.parse_args()
    if args.action == "run":
        run()
    else:
        expected = json.loads(args.identity)
        try:
            result = probe(expected, stop=args.action == "stop")
        except (OSError, ValueError, KeyError):
            result = {**expected, "state": "unknown"}
        print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
