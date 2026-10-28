"""Verified dispatch fencing and recovery, also shipped as a standalone probe.

The lock fences delayed launches. Process birth receipts and inherited markers
retain ownership of Git, hooks and detached agents even after the worker dies.
Legacy recovery fences the original entry point before inspecting processes.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import signal
import sys
import time

try:
    from . import job_sweep
except ImportError:
    import job_sweep

KEYS = ("plan_id", "job_id", "machine", "attempt", "dispatch_id")
MARKER = "TESSALLITE_BOT_DISPATCH"


def identity(payload: dict) -> dict:
    return {key: payload.get(key, 0 if key == "attempt" else Path.cwd().name if key == "dispatch_id" else None)
            for key in KEYS}


def _save(value: dict) -> None:
    path = Path("launch.json")
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(value), encoding="utf-8")
    os.replace(temporary, path)


def _birth(pid: int) -> dict:
    return job_sweep.process_birth(pid)


def _live(birth: dict) -> bool:
    try:
        return (_birth(int(birth["pid"])) == {k: birth[k] for k in ("pid", "start", "boot")}
                and Path(f"/proc/{birth['pid']}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z")
    except (FileNotFoundError, ProcessLookupError):
        return False


def _signal(birth: dict, sig: int) -> None:
    try:
        fd = os.pidfd_open(int(birth["pid"]))
    except ProcessLookupError:
        return
    try:
        if _live(birth):
            signal.pidfd_send_signal(fd, sig)
    finally:
        os.close(fd)


def _roots(receipt: dict) -> list[dict]:
    roots = [receipt] if receipt.get("pid") else receipt.get("roots", [])
    return [{key: root[key] for key in ("pid", "start", "boot")} for root in roots]


def _processes(expected: dict, receipt: dict, *, legacy: bool) -> tuple[list[dict], list[dict]]:
    # The old agent marker is needed for pre-upgrade workers. The new marker
    # covers the entire dispatch, including Git before the agent is invoked.
    marked = job_sweep.marked_process_evidence(f"{expected['plan_id']}:{expected['job_id']}", strict=True)
    marked += job_sweep.marked_process_evidence(str(Path.cwd()), marker=MARKER, strict=True)
    proof = {birth["pid"]: birth for birth in marked}
    roots = [root for root in _roots(receipt) if _live(root)]
    proof.update({root["pid"]: root for root in roots})
    parents = {}
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue
        try:
            if entry.stat().st_uid != os.geteuid():
                continue
            stat = (entry / "stat").read_text().rsplit(")", 1)[1].split()
            if stat[0] == "Z":
                continue
            pid = int(entry.name)
            birth = {"pid": pid, "start": stat[19],
                     "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip()}
            parents[pid] = (int(stat[1]), birth)
            if legacy:
                argv = [os.fsdecode(arg) for arg in (entry / "cmdline").read_bytes().rstrip(b"\0").split(b"\0")]
                if (len(argv) >= 4 and Path(argv[1]).name == "worker.py" and argv[2] == "--payload"
                        and Path(os.readlink(entry / "cwd")).resolve() == Path.cwd()
                        and Path(argv[1]).resolve() == Path.cwd() / "worker.py"
                        and Path(argv[3]).resolve() == Path.cwd() / "payload.json"):
                    # Configuration may have changed the interpreter during
                    # upgrade. That ambiguity retains ownership rather than
                    # silently overlooking an already loaded legacy worker.
                    if Path(os.readlink(entry / "exe")).resolve() != Path(sys.executable).resolve():
                        raise ValueError("legacy worker interpreter cannot be verified")
                    if _live(birth):
                        proof[pid] = birth
                    if _live(birth) and birth not in roots:
                        roots.append(birth)
        except (FileNotFoundError, ProcessLookupError):
            continue
    # Include Git and hooks of a verified live worker even on the old protocol.
    while True:
        children = {pid: birth for pid, (parent, birth) in parents.items()
                    if pid not in proof and parent in proof and _live(proof[parent]) and _live(birth)}
        if not children:
            break
        proof.update(children)
    for birth in receipt.get("members", []):
        if _live(birth):
            proof[birth["pid"]] = birth
    return [birth for birth in proof.values() if _live(birth)], roots


def run() -> None:
    expected = identity(json.loads(Path("payload.json").read_text()))
    with open("launch.lock", "a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if Path("launch.json").exists():
            raise SystemExit(1)
        _save({**expected, "state": "running", **_birth(os.getpid())})
        os.set_inheritable(lock.fileno(), True)
        env = {**os.environ, MARKER: str(Path.cwd())}
        os.execve(sys.executable, [sys.executable, "worker.py", "--payload", "payload.json"], env)


def probe(expected: dict, *, stop: bool = False, contract: dict | None = None) -> dict:
    payload = json.loads(Path("payload.json").read_text())
    if identity(payload) != expected or contract and any(payload.get(k) != v for k, v in contract.items()):
        return {**expected, "state": "unknown"}
    legacy = contract is not None
    # Serialize probes and their receipt updates, including on legacy dispatches.
    with open("recovery.lock", "a+") as recovery, open("launch.lock", "a+") as lock:
        fcntl.flock(recovery, fcntl.LOCK_EX)
        receipt = json.loads(Path("launch.json").read_text()) if Path("launch.json").exists() else {}
        if receipt and identity(receipt) != expected:
            return {**expected, "state": "unknown"}
        if legacy:
            # An already loaded worker remains visible in /proc. Every future
            # Python launch reads this refusal, including a delayed SSH command.
            entry = Path("worker.py")
            if not Path("legacy-fenced").exists():
                temporary = Path("worker-fence.tmp")
                temporary.write_text("raise SystemExit('dispatch fenced by recovery')\n", encoding="utf-8")
                os.replace(temporary, entry)
                Path("legacy-fenced").touch()
        owned = False
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            owned = True
        if owned and (receipt.get("state") != "running" or not receipt.get("pid") or not _live(receipt)):
            return {**expected, "state": "unknown"}
        members, roots = _processes(expected, receipt, legacy=legacy)
        if not members and not owned:
            # Recheck after the process-table traversal. In particular, a
            # baseline agent may have forked and exited during the first scan.
            members, roots = _processes(expected, receipt, legacy=legacy)
        if members or owned:
            # Persist birth evidence before signalling so subsequent probes can
            # finish terminating the same hooks without interrupting cleanup Git.
            receipt = {**receipt, **expected, "state": "running", "members": members, "roots": roots}
            root_pids = {root["pid"] for root in roots}
            if stop and not receipt.get("stop_sent"):
                receipt["stop_sent"] = time.time()
                receipt["stopping"] = members
                _save(receipt)
                for birth in sorted(members, key=lambda b: b["pid"] in root_pids):
                    _signal(birth, signal.SIGTERM)
            elif receipt.get("stop_sent"):
                grace = float((payload.get("worker") or {}).get("job_process_grace_seconds", 10))
                if time.time() - receipt["stop_sent"] >= grace:
                    for birth in receipt.get("stopping", []):
                        if birth["pid"] not in root_pids:
                            _signal(birth, signal.SIGKILL)
                # A worker killed after Stop can leave newly detached agents.
                if not roots:
                    for birth in members:
                        _signal(birth, signal.SIGKILL if time.time() - receipt["stop_sent"] >= grace else signal.SIGTERM)
            _save(receipt)
            return {**expected, "state": "alive", "pid": receipt.get("pid")}
        # Lock ownership alone cannot exclude orphaned agents. Only an empty
        # verified process set permits the permanent fence and ownership release.
        _save({**expected, "state": "terminated"})
        return {**expected, "state": "dead"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("run", "probe", "stop"))
    parser.add_argument("--identity")
    parser.add_argument("--contract")
    args = parser.parse_args()
    if args.action == "run":
        run()
    else:
        expected = json.loads(args.identity)
        try:
            result = probe(expected, stop=args.action == "stop",
                           contract=json.loads(args.contract) if args.contract else None)
        except (OSError, ValueError, KeyError):
            result = {**expected, "state": "unknown"}
        print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
