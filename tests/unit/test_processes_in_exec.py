"""lib/claude_vm/proc.py's carrying, for a process in its exec: what an end that sweeps by a mark must still find.

Between execve's begin_new_exec and create_elf_tables a running process reads /proc/<pid>/environ empty, so a sweep at
that moment took a leftover of a run for one carrying nothing and left it running: 3 of 2000 sweeps made the moment a
child that inherits a marked worker's mark was started, under load, and none with the second read (card A63). One that
reads empty while it has a program is read again.
"""

from __future__ import annotations

import collections
import os
import subprocess
import sys
import time

import pytest
from harness import _processes
from test_processes import _until

processes = _processes()

pytestmark = pytest.mark.skipif(
    not os.path.isfile("/proc/self/environ"), reason="Linux's /proc alone shows a process in its exec"
)


def _state(pid: int) -> str:
    with open(f"/proc/{pid}/stat") as stat:
        return stat.read().rpartition(")")[2].split()[0]


class Clock:
    """time, as proc calls it, each call counted."""

    def __init__(self) -> None:
        self.calls = collections.Counter[str]()

    def monotonic(self) -> float:
        self.calls["monotonic"] += 1
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        self.calls["sleep"] += 1
        time.sleep(seconds)


def test_carrying_reads_again_a_running_process_read_empty_within_its_bound_and_a_zombie_once(monkeypatch):
    """A running process whose environment reads empty once, as one in its exec does, is found by its mark when read
    again; one that reads empty for good is not, its reads ended by ENVIRON_WAIT; a zombie, whose environment reads
    empty for good to root (unreadable to its own user) and which has no program, is read once; and a sweep where no
    environment reads empty reads no clock and sleeps for nothing."""
    name, value = "AGENT_WAREHOUSE_LAYER1", os.urandom(8).hex()
    monkeypatch.setattr(processes, "ENVIRON_WAIT", 0.02)
    monkeypatch.setattr(processes, "ENVIRON_STEP", 0.001)
    sleeping = [sys.executable, "-c", "import time; time.sleep(120)"]
    in_exec, empty_for_good = (subprocess.Popen(sleeping, env={**os.environ, name: value}) for _ in range(2))
    zombie = subprocess.Popen(["true"])
    try:
        _until(lambda: _state(zombie.pid) == "Z", "the zombie not reaped")
        real, reads = processes._environ, collections.Counter[int]()

        def environ(pid: int) -> bytes | None:
            reads[pid] += 1
            assert reads[pid] < 1000, f"{pid} read past its bound"
            if pid in (empty_for_good.pid, zombie.pid) or (pid == in_exec.pid and reads[pid] == 1):
                return b""
            return real(pid)

        monkeypatch.setattr(processes, "_environ", environ)
        found = processes.carrying(name, value)
        table = processes._table()
        assert found == {in_exec.pid: table[in_exec.pid][1]}, found
        bound = 2 + processes.ENVIRON_WAIT / processes.ENVIRON_STEP
        assert 1 < reads[empty_for_good.pid] <= bound, reads[empty_for_good.pid]
        assert reads[zombie.pid] == 1, reads[zombie.pid]

        clock = Clock()
        monkeypatch.setattr(processes, "time", clock)
        monkeypatch.setattr(processes, "_environ", lambda pid: real(pid) or None)
        assert set(processes.carrying(name, value) or ()) == {in_exec.pid, empty_for_good.pid}
        assert clock.calls == {}, clock.calls
    finally:
        for each in (in_exec, empty_for_good, zombie):
            each.kill()
            each.wait()


def test_an_end_reads_the_environments_before_the_table_so_one_found_on_a_second_read_is_in_it(monkeypatch):
    """end_under(marked=)'s read (_read) keeps only what its table lists: a process its second read finds was just
    forked, so a table read before the environments lacks it and the end would leave it running (review 506's M1)."""
    name, value = "AGENT_WAREHOUSE_JOB", os.urandom(8).hex()
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], env={**os.environ, name: value})
    try:
        real_environ, real_table, reads = processes._environ, processes._table, collections.Counter[int]()

        def environ(pid: int) -> bytes | None:
            reads[pid] += 1
            return b"" if pid == child.pid and reads[pid] == 1 else real_environ(pid)

        def table() -> dict[int, tuple[int, str, int]]:
            listed = real_table()
            if reads[child.pid] < 2:
                listed.pop(child.pid, None)
            return listed

        monkeypatch.setattr(processes, "_environ", environ)
        monkeypatch.setattr(processes, "_table", table)
        listed, carried = processes._read((name, value))
        assert child.pid in carried, "the child the second read found is dropped by a table older than it"
        assert carried == {child.pid: listed[child.pid][1]}, carried
    finally:
        child.kill()
        child.wait()
