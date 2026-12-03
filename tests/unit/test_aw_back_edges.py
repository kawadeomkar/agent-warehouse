"""No cleanup of the product's sits on a loop's back edge that CPython leaves out of the exception table (card C56,
review 248). CPython 3.14 compiles the backward jump that ends a loop's body after an `if` with no `else` (`while True`
with an `if ...: break`, a comprehension's filter, an inlined any() or all()) with no entry of the table, so a signal
handler's raise there (a Ctrl-C's KeyboardInterrupt, the ladder's end at once) leaves the frame past the try's except
and finally and the with's __exit__: a lock left held, a child left running, a line not said. Such a loop is a function
of its own, which the try calls: a raise in it comes out at the call, which the table covers
(docs/architecture/engine/8-runs.md §16.8)."""

from __future__ import annotations

import _signal
import dis
import io
import itertools
import signal
import sys
import threading
import types
from collections import Counter
from types import SimpleNamespace
from typing import Any

import pytest
import raises
from harness import REPO

from claude_vm import proc
from claude_vm.status import hosts, reach
from claude_vm.status import settings as status_settings

LIB = REPO / "lib" / "claude_vm"
# The Python the list below was read on: on another, a list that differs is said, never failed on.
HELD_ON = (3, 14)
HELD = {int(each) for each in proc.HELD}
JUMP = dis.opmap["JUMP_BACKWARD"]

# Each place the scan finds that can leave nothing behind, by file and code, with how many and why. A try whose
# handlers catch no KeyboardInterrupt and that has no finally does nothing a raise there skips.
HARMLESS = {
    ("cli/mcp_runs.py", "follow"): (1, "its try catches asyncio.CancelledError alone"),
    ("engine/aliases.py", "forget"): (1, "its try catches Refused and OSError alone"),
    ("engine/create.py", "_waited"): (2, "its try catches ProxmoxError and TransportError alone"),
    ("engine/deploy.py", "walk"): (1, "its try catches the verbs' Refused and a group, never a raise of its own frame"),
    ("engine/fleet.py", "lost_clones"): (1, "its try catches OSError alone"),
    ("engine/fleet.py", "requested"): (4, "its try catches ProxmoxError and TransportError alone"),
    ("engine/init.py", "_further"): (1, "its try catches hosts.Refused alone"),
    ("engine/init.py", "_host_name"): (1, "its try catches the Refused of hosts, paths and overrides alone"),
    ("engine/init.py", "_offer"): (6, "its try catches _NotOffered alone; the y's phase holds none (_ran_of)"),
    ("engine/init.py", "_write"): (3, "its try catches the writers' refusals and OSError alone"),
    ("engine/init_checks.py", "_keep"): (1, "its try catches the Refused of overrides and paths, and OSError, alone"),
    ("engine/login.py", "signed_in"): (1, "its try catches asyncio.CancelledError alone"),
    ("guest/export.py", "_made"): (1, "its try catches OSError alone"),
    ("guest/helper/export.py", "summarize"): (2, "the machine's helper, which no handler raises in; its file closes"),
    ("guest/states.py", "document"): (1, "its try catches OSError alone"),
    ("mcp/cancels.py", "tee_stdin.<locals>.pump"): (1, "a thread of its own, where no signal's handler runs"),
    ("runs/attached.py", "_Ladder.run"): (1, "inside runs.run's hold of TAKEN, before any of its handlers is set"),
    ("runs/job.py", "listed"): (1, "its try catches OSError alone"),
    ("runs/locks.py", "take"): (1, "inside runs.run's hold of TAKEN, before any of its handlers is set"),
}

# Each shape the scan reads, as a function's source, and whether 3.14 leaves its back edge out inside the try or with.
SHAPES = {
    "an if with no else ends a for's body, in a try with a finally": (
        "def f(each, done):\n    try:\n        for one in each:\n            if one:\n                done()\n"
        "    finally:\n        done()\n",
        1,
    ),
    "a comprehension's filter, in a with": (
        "def f(each, held):\n    with held:\n        return [one for one in each if one]\n",
        1,
    ),
    "the same for with an else": (
        "def f(each, done):\n    try:\n        for one in each:\n            if one:\n                done()\n"
        "            else:\n                done(one)\n    finally:\n        done()\n",
        0,
    ),
    "the same for in a function the try calls": (
        "def g(each, done):\n    for one in each:\n        if one:\n            done()\n\n"
        "def f(each, done):\n    try:\n        g(each, done)\n    finally:\n        done()\n",
        0,
    ),
}


def _codes(code: types.CodeType) -> list[types.CodeType]:
    nested = (each for each in code.co_consts if isinstance(each, types.CodeType))
    return [code, *itertools.chain.from_iterable(_codes(each) for each in nested)]


def places(source: str, filename: str) -> Counter[str]:
    """Each backward jump of source's code that no entry of its exception table covers, whose loop's head a handler
    covers that begins with PUSH_EXC_INFO (a try's except or finally, a with's exit), directly or through the handlers
    that hand a raise on (a comprehension's own): how many, by the code's qualified name."""
    found: Counter[str] = Counter()
    for code in _codes(compile(source, filename, "exec", dont_inherit=True)):
        if not code.co_exceptiontable or JUMP not in code.co_code[::2]:
            continue
        listed = dis.Bytecode(code)
        by = {each.offset: each for each in listed}

        def covering(offset: int, entries: list = listed.exception_entries) -> Any:
            return next((each for each in entries if each.start <= offset < each.end), None)

        for each in listed:
            if each.opname != "JUMP_BACKWARD" or covering(each.offset) is not None:
                continue
            handler = covering(each.argval)
            for _ in range(len(listed.exception_entries)):
                if handler is None or by[handler.target].opname == "PUSH_EXC_INFO":
                    break
                handler = covering(handler.target)
            if handler is not None and by[handler.target].opname == "PUSH_EXC_INFO":
                found[code.co_qualname] += 1
    return found


def _differs(found: dict, expected: dict) -> str:
    """How found differs from expected, said for a Python they were not read on."""
    more = {key: found[key] for key in found if found[key] > expected.get(key, 0)}
    fewer = {key: expected[key] for key in expected if found.get(key, 0) < expected[key]}
    return f"Python {sys.version.split()[0]}'s bytecode leaves out {more or 'nothing more'} and covers {fewer or 'all'}"


def test_the_scan_finds_each_shape_whose_back_edge_the_table_leaves_out() -> None:
    """The scan below reads each road a back edge takes: one a try's handler covers, one a comprehension's handler
    hands on to a with's, one an else covers, and one in a function of its own, which the try calls."""
    found = {shape: places(source, shape)["f"] for shape, (source, _) in SHAPES.items()}
    expected = {shape: count for shape, (_, count) in SHAPES.items()}
    if sys.version_info[:2] != HELD_ON and found != expected:
        pytest.skip(_differs(found, expected))
    assert found == expected


def test_no_back_edge_out_of_the_exception_table_skips_a_cleanup() -> None:
    """Every place in lib/claude_vm/ where a raise at a loop's back edge would pass a try's handlers or a with's exit by
    is one HARMLESS names, as often as it says: a loop that a cleanup holds is a function of its own (status/reach.py's
    _killed, status/hosts.py's _ran, engine/init.py's _ran_of and the others C56 made). A place gone is taken off the
    list. On a Python but 3.14 the list may differ: said, never failed on."""
    found: Counter[tuple[str, str]] = Counter()
    for path in sorted(LIB.rglob("*.py")):
        name = path.relative_to(LIB).as_posix()
        for code, count in places(path.read_text(encoding="utf-8"), str(path)).items():
            found[name, code] = count
    expected = {key: count for key, (count, _) in HARMLESS.items()}
    if sys.version_info[:2] != HELD_ON and dict(found) != expected:
        pytest.skip(_differs(dict(found), expected))
    assert dict(found) == expected


def _unblocked() -> set[int]:
    """The mask found, proc.HELD unblocked in this thread meanwhile."""
    return set(_signal.pthread_sigmask(signal.SIG_UNBLOCK, HELD))


def test_a_raise_anywhere_in_status_s_end_of_its_connections_leaves_its_lock_free(monkeypatch) -> None:
    """A second Ctrl-C at any point of reach.end_all where Python runs a handler (tests/unit/raises.py), the interrupts
    not held off there, leaves _children_lock free: the end after it (status/engine.py's) waits for it. The with's
    __enter__ and the loop's back edge, where 3.14 would skip the with's exit, are each inside proc's hold."""
    lock = threading.Lock()
    monkeypatch.setattr(reach, "_children_lock", lock)
    monkeypatch.setattr(reach, "_over", threading.Event())
    killed: list[int] = []
    connections = [
        SimpleNamespace(pid=each, poll=lambda: None, kill=lambda each=each: killed.append(each)) for each in (7, 8)
    ]
    monkeypatch.setattr(reach, "_children", connections)
    found = _unblocked()

    def raise_() -> None:
        if signal.SIGINT not in _signal.pthread_sigmask(signal.SIG_BLOCK, ()):
            raise raises.Raised()

    left = []
    try:
        calls = raises.raising(reach.end_all, raises.codes(reach, proc._held_off), raise_)
        for call in calls:
            if lock.locked():
                left.append(call)
                lock.release()
            _signal.pthread_sigmask(signal.SIG_SETMASK, found - HELD)
    finally:
        _signal.pthread_sigmask(signal.SIG_SETMASK, found)
    assert left == [] and killed, left


def test_a_raise_anywhere_in_status_s_reads_of_its_hosts_ends_every_child_it_started(monkeypatch, capsys) -> None:
    """A Ctrl-C at any point of hosts.run where Python runs a handler, the hosts' reads started, ends each child it
    started that has not ended (run's except KeyboardInterrupt, _ended): none is left reading on in its own session."""
    pids = itertools.count(100)
    ended: list[int] = []
    seen: list[list[hosts.Child]] = []

    class Process:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            self.pid, self.returncode = next(pids), None
            self.stdout, self.stderr = iter(()), io.StringIO("")

        def poll(self) -> int | None:
            return self.returncode

        def wait(self) -> int:
            self.returncode = 0
            return 0

    class Screen:
        def __init__(self, children: list[hosts.Child], *_args: object, **_kwargs: object) -> None:
            seen.append(children)
            self.out = SimpleNamespace(finish=lambda: None)

        def child(self, name: str) -> hosts.Child | None:
            return next((each for each in seen[-1] if each.name == name), None)

    monkeypatch.setattr(hosts, "subprocess", SimpleNamespace(Popen=Process, PIPE=-1, DEVNULL=-3))
    reader = SimpleNamespace(start=int, join=int)
    monkeypatch.setattr(hosts, "threading", SimpleNamespace(Thread=lambda **_kwargs: reader))
    monkeypatch.setattr(hosts, "HostsScreen", Screen)
    monkeypatch.setattr(hosts, "command", lambda _opts, _host: ["status"])
    monkeypatch.setattr(hosts, "_environment", dict)
    monkeypatch.setattr(hosts.proc, "end", lambda pid, **_kwargs: ended.append(pid))
    monkeypatch.setattr(status_settings, "sections", lambda _only: ["vms"])
    monkeypatch.setattr(status_settings, "may_ask", lambda _opts: False)
    opts = SimpleNamespace(inventory=None, only=None, taken=True, json=False, names="")

    def raise_() -> None:
        raise raises.Raised()

    left = []
    run = lambda: hosts.run(opts, [{"name": "pve"}, {"name": "nuc"}])  # noqa: E731
    for call in raises.raising(run, raises.codes(hosts.run, hosts._ran), raise_):
        started = [each.process for each in seen[-1] if each.process is not None] if seen else []
        left += [(call.where, each.pid) for each in started if each.returncode is None and each.pid not in ended]
    capsys.readouterr()
    assert left == [] and ended, left
