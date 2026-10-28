"""Dispose barrier-blocked test dispatches using process births and pidfds."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import select
import signal
import sqlite3

import pytest

from tessallite_bot.launch import _birth, _live, _roots


class DispatchCleanup(ExitStack):
    def __init__(self, co, plan_id):
        super().__init__()
        self.co, self.plan_id = co, plan_id
        self.processes = {}
        self.descriptors = []
        self.controllers = []

    def descriptor(self, fd):
        self.descriptors.append(fd)
        self.callback(os.close, fd)
        return fd

    def controller(self, controller):
        self.controllers.append(controller)
        self.callback(controller.close)
        return controller

    def watch(self, pid):
        return self._watch_birth(_birth(pid))

    def _watch_birth(self, birth):
        previous = self.processes.get(birth["pid"])
        if previous and previous[0] == birth:
            return previous[1]
        try:
            fd = os.pidfd_open(birth["pid"])
        except ProcessLookupError:
            return None
        if not _live(birth):
            os.close(fd)
            return None
        self.descriptor(fd)
        self.processes[birth["pid"]] = (birth, fd)
        return fd

    def _terminate(self):
        job = self.co.plan(self.plan_id).jobs[0]
        guardian = None
        if job.dispatch_dir:
            path = Path(job.dispatch_dir) / "launch.json"
            if path.exists():
                receipt = json.loads(path.read_text())
                expected = {"plan_id": self.plan_id, "job_id": job.short_id, "machine": job.machine,
                            "attempt": job.attempt, "dispatch_id": Path(job.dispatch_dir).name}
                assert all(receipt.get(key) == value for key, value in expected.items())
                for birth in _roots(receipt):
                    self._watch_birth(birth)
                guardian = receipt.get("guardian")
                if guardian:
                    self._watch_birth(guardian)
        # These tests block at a readiness barrier. Capture ancestry while the
        # worker/supervisor roots still exist, including detached descendants.
        parents = {}
        for entry in Path("/proc").iterdir():
            if entry.name.isdigit():
                try:
                    birth = _birth(int(entry.name))
                    parent = int((entry / "stat").read_text().rsplit(")", 1)[1].split()[1])
                    if _live(birth):
                        parents[birth["pid"]] = (parent, birth)
                except (FileNotFoundError, ProcessLookupError):
                    pass
        while True:
            added = False
            for pid, (parent, birth) in parents.items():
                if pid not in self.processes and parent in self.processes and _live(self.processes[parent][0]):
                    added |= self._watch_birth(birth) is not None
            if not added:
                break
        children = [(birth, fd) for birth, fd in self.processes.values() if birth != guardian]
        for birth, fd in reversed(children):
            try:
                signal.pidfd_send_signal(fd, signal.SIGKILL)
            except ProcessLookupError:
                pass
        for birth, fd in children:
            assert select.select([fd], [], [], 15)[0], f"child did not exit: {birth}"
        if guardian and guardian["pid"] in self.processes:
            fd = self.processes[guardian["pid"]][1]
            if not select.select([fd], [], [], 15)[0]:
                signal.pidfd_send_signal(fd, signal.SIGKILL)
                assert select.select([fd], [], [], 15)[0], "supervisor did not exit"

    def __exit__(self, exc_type, exc, traceback):
        errors = []
        try:
            self._terminate()
        except Exception as error:
            errors.append(error)
        try:
            super().__exit__(None, None, None)
        except Exception as error:
            errors.append(error)
        if errors:
            if exc is not None:
                exc.add_note(f"Dispatch cleanup also failed: {errors!r}")
            else:
                raise ExceptionGroup("dispatch cleanup failed", errors)
        return False

    def assert_released(self, minimum_processes):
        assert len(self.processes) >= minimum_processes, "cleanup must account for every launched process"
        assert all(not _live(birth) for birth, _ in self.processes.values())
        for fd in self.descriptors:
            with pytest.raises(OSError):
                os.fstat(fd)
        for controller in self.controllers:
            with pytest.raises(sqlite3.ProgrammingError, match="closed"):
                controller.db.execute("SELECT 1")
