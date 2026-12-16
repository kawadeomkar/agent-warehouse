"""lib/claude_vm/proc.py's carrying, for a process in its exec: what an end that sweeps by a mark must still find.

Between execve's begin_new_exec and create_elf_tables a running process reads /proc/<pid>/environ empty, so a sweep at
that moment took a leftover of a run for one carrying nothing and left it running: 152 of 2000 sweeps made the moment a
marked child's Popen returned, under load (card A63). One that reads empty while it has a program is read again.
"""

from __future__ import annotations

import collections
import os
import subprocess
import sys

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


def test_carrying_reads_again_a_running_process_read_empty_within_its_bound_and_a_zombie_once(monkeypatch):
    """A running process whose environment reads empty once, as one in its exec does, is found by its mark when read
    again; one that reads empty for good is not, its reads ended by ENVIRON_WAIT; a zombie, whose environment reads
    empty for good to root (unreadable to its own user) and which has no program, is read once, so an end that finds
    nothing waits for nothing."""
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
    finally:
        for each in (in_exec, empty_for_good, zombie):
            each.kill()
            each.wait()
