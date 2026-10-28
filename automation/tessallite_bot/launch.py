"""Verified dispatch fencing and recovery, also shipped as a standalone probe.

The lock fences delayed launches. Process birth receipts and inherited markers
retain ownership of Git, hooks and detached agents even after the worker dies.
Legacy recovery fences the original entry point before inspecting processes.
"""
from __future__ import annotations

import argparse
import ctypes
import fcntl
import json
import os
from pathlib import Path
import re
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
    # Establish candidates from public process metadata before requiring access
    # to environments. A nondumpable unrelated process must not stall recovery.
    proof = {birth["pid"]: birth for birth in receipt.get("members", []) if _live(birth)}
    roots = [root for root in _roots(receipt) if _live(root)]
    proof.update({root["pid"]: root for root in roots})
    guardian = receipt.get("guardian")
    if guardian and _live(guardian):
        proof[guardian["pid"]] = guardian
    parents = {}
    sessions = {}
    payload = json.loads(Path("payload.json").read_text())
    worktree = Path(payload.get("worktree_root") or ".").expanduser()
    bot = payload.get("bot_id")
    if isinstance(bot, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", bot):
        worktree = worktree / "bots" / bot
    worktree /= f"{expected['plan_id']}_{expected['job_id']}"
    if expected["attempt"]:
        worktree = Path(f"{worktree}-attempt-{expected['attempt']}")
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue
        allocation = False
        try:
            stat = (entry / "stat").read_text().rsplit(")", 1)[1].split()
            if stat[0] == "Z":
                continue
            pid = int(entry.name)
            birth = {"pid": pid, "start": stat[19],
                     "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip()}
            parents[pid] = (int(stat[1]), birth)
            sessions[pid] = int(stat[3])
            # Nondumpable processes can expose root-owned /proc directories even
            # to their launching user. Keep public ancestry before UID filtering.
            if entry.stat().st_uid != os.geteuid():
                continue
            argv = [os.fsdecode(arg) for arg in (entry / "cmdline").read_bytes().rstrip(b"\0").split(b"\0")]
            if (legacy and len(argv) >= 4 and Path(argv[1]).name == "worker.py" and argv[2] == "--payload"
                    and Path(argv[1]).resolve() == Path.cwd() / "worker.py"
                    and Path(argv[3]).resolve() == Path.cwd() / "payload.json"
                    and Path(os.readlink(entry / "cwd")).resolve() == Path.cwd()):
                # Configuration may have changed the interpreter during
                # upgrade. That ambiguity retains ownership rather than
                # silently overlooking an already loaded legacy worker.
                if Path(os.readlink(entry / "exe")).resolve() != Path(sys.executable).resolve():
                    raise ValueError("legacy worker interpreter cannot be verified")
                if _live(birth):
                    proof[pid] = birth
                if _live(birth) and birth not in roots:
                    roots.append(birth)
            if len(argv) >= 3 and Path(argv[0]).name == "git" and argv[1:3] == ["-C", payload.get("repo")]:
                allocation = bool(payload.get("create_worktree") and payload.get("worktree_root")
                                  and argv[3:5] == ["worktree", "add"] and str(worktree) in argv[5:])
                if allocation or Path(os.readlink(entry / "cwd")).resolve() == Path.cwd():
                    if Path(os.readlink(entry / "exe")).name != "git":
                        raise ValueError("historical Git executable cannot be verified")
                    # The exact allocation target remains identifiable after
                    # Git applies -C, even without the original birth receipt.
                    if _live(birth):
                        proof[pid] = birth
        except (FileNotFoundError, ProcessLookupError):
            continue
        except PermissionError:
            if int(entry.name) in proof or allocation:
                raise
            continue
    # The original launcher already recorded the session leader's birth. Its
    # session survives SIGKILL and identifies checkout Git/hooks before any job
    # marker exists. Reject a recycled session leader instead of adopting it.
    historical = _roots(receipt)
    historical_candidates = {}
    for root in historical:
        leader = parents.get(root["pid"])
        if leader and leader[1] != root:
            continue
        if root["boot"] != Path("/proc/sys/kernel/random/boot_id").read_text().strip():
            continue
        session = {pid: birth for pid, (_, birth) in parents.items()
                   if sessions[pid] == root["pid"] and int(birth["start"]) >= int(root["start"])}
        # A live leader proves its session generation. After it dies, session
        # numbers alone could have been reused: require independent membership.
        if _live(root):
            proof.update(session)
        else:
            historical_candidates.update(session)

    def descendants() -> None:
        while True:
            children = {pid: birth for pid, (parent, birth) in parents.items()
                        if pid not in proof and parent in proof and _live(proof[parent]) and _live(birth)}
            if not children:
                break
            proof.update(children)

    descendants()
    for _ in range(2):
        candidates = tuple({**historical_candidates, **proof}.values())
        for token, marker in ((f"{expected['plan_id']}:{expected['job_id']}", job_sweep.MARKER),
                              (str(Path.cwd()), MARKER)):
            try:
                marked = job_sweep.marked_process_evidence(token, marker=marker,
                    strict=not bool(guardian and _live(guardian)), candidates=candidates)
            except OSError:
                # Preserve already verified ancestry before returning unknown.
                # A later worker crash must not hide an unreadable detached child.
                _save({**receipt, **expected, "state": "running", "members": list(proof.values()), "roots": roots})
                raise
            proof.update({birth["pid"]: birth for birth in marked})
        descendants()
    if any(pid not in proof and _live(birth) for pid, birth in historical_candidates.items()):
        raise ValueError("historical session membership cannot be verified")
    return [birth for birth in proof.values() if _live(birth) and birth != guardian], roots


def _historical_empty(receipt: dict) -> bool:
    """Only a boot boundary certifies cleanup without historical supervision.

    Detached children can shed markers, parents, sessions and readable metadata.
    No later process scan can reconstruct that missing membership history.
    """
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    births = _roots(receipt)
    previous = receipt.get("recovery_boot")
    return bool((births and all(birth["boot"] != boot for birth in births))
                or (previous and previous != boot))


def _capturing(root: dict) -> bool:
    """Worker acknowledgement: further children are needed for saved-work capture."""
    try:
        phase = json.loads(Path("worker-phase.json").read_text())
        if (all(phase.get(key) == root[key] for key in ("pid", "start", "boot"))
                and phase.get("phase") == "capture"):
            return True
    except FileNotFoundError:
        pass
    # Older workers acknowledge Stop by ignoring TERM in their handler/finally.
    status = Path(f"/proc/{root['pid']}/status").read_text()
    ignored = next(line.split()[1] for line in status.splitlines() if line.startswith("SigIgn:"))
    return bool(int(ignored, 16) & (1 << (signal.SIGTERM - 1)))


def run(ready: int | None = None) -> int:
    expected = identity(json.loads(Path("payload.json").read_text()))
    with open("launch.lock", "a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if Path("launch.json").exists():
            raise SystemExit(1)
        # Kernel reparenting retains detached and nondumpable grandchildren even
        # when both worker and agent die before the first recovery probe.
        if ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0) != 0:  # PR_SET_CHILD_SUBREAPER
            raise OSError(ctypes.get_errno(), "cannot supervise dispatch children")
        guardian = _birth(os.getpid())
        reader, writer = os.pipe()
        pid = os.fork()
        if pid == 0:
            os.close(writer)
            if ready is not None:
                os.close(ready)
            if os.read(reader, 1) != b"x":
                os._exit(1)
            os.close(reader)
            os.set_inheritable(lock.fileno(), True)
            env = {**os.environ, MARKER: str(Path.cwd())}
            os.execve(sys.executable, [sys.executable, "worker.py", "--payload", "payload.json"], env)
        os.close(reader)
        receipt = {**expected, "state": "running", **_birth(pid), "guardian": guardian}
        _save(receipt)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        try:
            os.write(writer, b"x")
        except BrokenPipeError:
            pass  # A worker killed at the gate still needs reaping below.
        finally:
            os.close(writer)
        if ready is not None:
            try:
                os.write(ready, str(pid).encode())
            except BrokenPipeError:
                pass  # Losing the SSH acknowledgement must not end supervision.
            finally:
                os.close(ready)
        status = 0
        while True:
            try:
                child, code = os.waitpid(-1, 0)
                if child == pid:
                    status = os.waitstatus_to_exitcode(code)
            except ChildProcessError:
                break
        # Serialize the completion certificate with probes. ECHILD is kernel
        # evidence that no descendant remains, irrespective of markers/sessions.
        with open("recovery.lock", "a+") as recovery:
            fcntl.flock(recovery, fcntl.LOCK_EX)
            current = json.loads(Path("launch.json").read_text())
            _save({**current, "children_reaped": True})
        return status if status >= 0 else 128 - status


def start() -> int:
    """Detach the supervisor, acknowledging the actual worker only after fencing."""
    reader, writer = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(reader)
        with open("agent.log", "ab", buffering=0) as log:
            os.dup2(log.fileno(), 1)
            os.dup2(log.fileno(), 2)
            code = run(writer)
        os._exit(code)
    os.close(writer)
    with os.fdopen(reader, "rb") as reply:
        worker = reply.read()
    if not worker:
        os.waitpid(pid, 0)
        return 1
    print(worker.decode())
    return 0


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
        if legacy or receipt:
            receipt.setdefault("recovery_boot", Path("/proc/sys/kernel/random/boot_id").read_text().strip())
        owned = False
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            owned = True
        guardian = receipt.get("guardian")
        guardian_live = bool(guardian and _live(guardian))
        if owned and not guardian_live and (receipt.get("state") != "running" or not receipt.get("pid") or not _live(receipt)):
            return {**expected, "state": "unknown"}
        members, roots = _processes(expected, receipt, legacy=legacy)
        if not members and not owned:
            # Recheck after the process-table traversal. In particular, a
            # baseline agent may have forked and exited during the first scan.
            members, roots = _processes(expected, receipt, legacy=legacy)
        if members or owned or guardian_live:
            # Persist birth evidence before signalling so subsequent probes can
            # finish terminating the same hooks without interrupting cleanup Git.
            receipt = {**receipt, **expected, "state": "running", "members": members, "roots": roots}
            root_pids = {root["pid"] for root in roots}
            capturing = bool(roots) and all(_capturing(root) for root in roots)
            if stop and not receipt.get("stop_sent"):
                receipt["stop_sent"] = time.time()
                receipt["stopping"] = roots if capturing else members
                _save(receipt)
                for birth in sorted(receipt["stopping"], key=lambda b: b["pid"] in root_pids):
                    _signal(birth, signal.SIGTERM)
            elif receipt.get("stop_sent"):
                grace = float((payload.get("worker") or {}).get("job_process_grace_seconds", 10))
                if not capturing:
                    stopping = {birth["pid"]: birth for birth in receipt.get("stopping", [])}
                    added = []
                    for birth in members:
                        if stopping.get(birth["pid"]) != birth:
                            stopping[birth["pid"]] = birth
                            added.append(birth)
                    receipt["stopping"] = list(stopping.values())
                    _save(receipt)
                    for birth in added:
                        _signal(birth, signal.SIGTERM)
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
        complete = receipt.get("children_reaped") is True or (not guardian and _historical_empty(receipt))
        if guardian and guardian["boot"] != Path("/proc/sys/kernel/random/boot_id").read_text().strip():
            complete = True
        if not complete and (receipt or legacy):
            _save({**receipt, **expected, "state": "running", "members": [], "roots": roots})
            return {**expected, "state": "unknown"}
        # Lock ownership alone cannot exclude orphaned agents. Only an empty
        # verified process set permits the permanent fence and ownership release.
        _save({**receipt, **expected, "state": "terminated", "members": [], "roots": roots,
               "children_reaped": True})
        return {**expected, "state": "dead"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("run", "start", "probe", "stop"))
    parser.add_argument("--identity")
    parser.add_argument("--contract")
    args = parser.parse_args()
    if args.action == "run":
        return run()
    elif args.action == "start":
        return start()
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
