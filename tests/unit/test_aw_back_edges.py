"""No cleanup of the product's sits on a loop's back edge that CPython leaves out of the exception table (card C56,
review 248). CPython 3.14 compiles the backward jump that ends a loop's body after an `if` with no `else` (`while True`
with an `if ...: break`, a comprehension's filter, an inlined any() or all()) with no entry of the table, so a signal
handler's raise there (a Ctrl-C's KeyboardInterrupt, the ladder's end at once) leaves the frame past the try's except
and finally and the with's __exit__: a lock left held, a child left running, a line not said. Such a loop is a function
of its own, which the try calls: a raise in it comes out at the call, which the table covers
(docs/architecture/engine/8-runs.md §16.8). And a hold of proc.py's holds whatever thread is alive: every thread the
product starts where one is taken blocks the interrupts from its start, and what it starts unblocks them (review
257)."""

from __future__ import annotations

import _signal
import ast
import dis
import io
import itertools
import signal
import subprocess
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
from claude_vm.status import engine, hosts, reach
from claude_vm.status import settings as status_settings

LIB = REPO / "lib" / "claude_vm"
# The Pythons the lists below were read on, by major and minor, each a column of their counts: another is held to the
# last. On any Python a place more fails, a place fewer is said (_held_to).
READ_ON = ((3, 13), (3, 14))
COLUMN = READ_ON.index(sys.version_info[:2]) if sys.version_info[:2] in READ_ON else len(READ_ON) - 1
HELD = {int(each) for each in proc.HELD}
JUMP = dis.opmap["JUMP_BACKWARD"]

# Each place the scan finds that can leave nothing behind, by file and code, with how many on 3.13 and on 3.14 and why.
# A try whose handlers catch no KeyboardInterrupt and that has no finally does nothing a raise there skips. 3.13 leaves
# out a `while <cond>:` loop's back edge, 3.14 the one an if with no else ends a loop's body with (review 261): a
# descriptor a finally closes, which the process's end closes too, is nothing left behind; a lock, a child, a thread, a
# terminal's mode or a line is, and such a loop is a function of its own on either.
CLOSES = "its finally closes a descriptor, which the process's end closes; its except catches OSError alone"
HARMLESS = {
    ("cli/mcp_runs.py", "follow"): (1, 1, "its try catches asyncio.CancelledError alone"),
    ("engine/aliases.py", "forget"): (1, 1, "its try catches Refused and OSError alone"),
    ("engine/create.py", "_waited"): (0, 2, "its try catches ProxmoxError and TransportError alone"),
    ("engine/deploy.py", "walk"): (0, 1, "its try catches the verbs' Refused and a group, never a raise of its own"),
    ("engine/fleet.py", "lost_clones"): (1, 1, "its try catches OSError alone"),
    ("engine/fleet.py", "requested"): (4, 4, "its try catches ProxmoxError and TransportError alone"),
    ("engine/init.py", "_further"): (0, 1, "its try catches hosts.Refused alone"),
    ("engine/init.py", "_host_name"): (1, 1, "its try catches the Refused of hosts, paths and overrides alone"),
    ("engine/init.py", "_offer"): (5, 6, "its try catches _NotOffered alone; the y's phase holds none (_ran_of)"),
    ("engine/init.py", "_write"): (3, 3, "its try catches the writers' refusals and OSError alone"),
    ("engine/init_checks.py", "_keep"): (1, 1, "its try catches overrides' and paths' Refused, and OSError, alone"),
    ("engine/login.py", "signed_in"): (1, 1, "its try catches asyncio.CancelledError alone"),
    ("fleet/overrides.py", "_bytes"): (1, 0, CLOSES),
    ("fleet/vault_verb.py", "_from_file"): (1, 0, CLOSES),
    ("fleet/vaultkey.py", "_read"): (1, 0, CLOSES),
    ("fleet/vaultkey.py", "make_key"): (1, 0, CLOSES + ", a key written in part left as an OSError leaves it"),
    ("guest/ansible/lookup_plugins/aw_secret.py", "ask"): (1, 0, "its with closes a socket, in a worker a Ctrl-C ends"),
    ("guest/export.py", "_made"): (1, 1, "its try catches OSError alone"),
    ("guest/export.py", "_write"): (1, 0, "a thread of its own (asyncio.to_thread), where no signal's handler runs"),
    ("guest/helper/export.py", "summarize"): (2, 2, "the machine's helper, where no handler raises; its file closes"),
    ("guest/states.py", "document"): (1, 1, "its try catches OSError alone"),
    ("mcp/cancels.py", "tee_stdin.<locals>.pump"): (2, 1, "a thread of its own, where no signal's handler runs"),
    ("runs/attached.py", "_Ladder.run"): (1, 1, "inside runs.run's hold of TAKEN, before any of its handlers is set"),
    ("runs/detached.py", "handed.<locals>.show"): (1, 0, "its try catches OSError alone"),
    ("runs/detached.py", "under_way"): (1, 0, "its with suppresses OSError alone"),
    ("runs/job.py", "listed"): (1, 1, "its try catches OSError alone"),
    ("runs/listing.py", "_followed"): (1, 0, "its with closes a file, which the frame's end closes too"),
    ("runs/listing.py", "_printed"): (1, 0, "its with closes a file the frame's end closes; OSError alone caught"),
    ("runs/locks.py", "take"): (1, 1, "inside runs.run's hold of TAKEN, before any of its handlers is set"),
    ("ssh/hostkeys.py", "_append"): (1, 0, "its finally closes a descriptor, which the process's end closes"),
}

# Each shape the scan reads, as a function's source, and whether 3.13 and 3.14 leave its back edge out inside the try
# or with.
SHAPES = {
    "an if with no else ends a for's body, in a try with a finally": (
        "def f(each, done):\n    try:\n        for one in each:\n            if one:\n                done()\n"
        "    finally:\n        done()\n",
        1,
        1,
    ),
    "a comprehension's filter, in a with": (
        "def f(each, held):\n    with held:\n        return [one for one in each if one]\n",
        1,
        1,
    ),
    "a while with a condition, in a try with a finally": (
        "def f(each, done):\n    try:\n        while each:\n            done(each.pop())\n"
        "    finally:\n        done()\n",
        1,
        0,
    ),
    "the same for with an else": (
        "def f(each, done):\n    try:\n        for one in each:\n            if one:\n                done()\n"
        "            else:\n                done(one)\n    finally:\n        done()\n",
        0,
        0,
    ),
    "the same for in a function the try calls": (
        "def g(each, done):\n    for one in each:\n        if one:\n            done()\n\n"
        "def f(each, done):\n    try:\n        g(each, done)\n    finally:\n        done()\n",
        0,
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
    """How found differs from expected, and on which Python, beside the one they were read on."""
    more = {key: found[key] for key in found if found[key] > expected.get(key, 0)}
    fewer = {key: expected[key] for key in expected if found.get(key, 0) < expected[key]}
    held = ".".join(map(str, READ_ON[COLUMN]))
    read = f"read on {held}" if sys.version_info[:2] in READ_ON else f"held to {held}'s"
    said = f"leaves out {more or 'nothing more'} and covers {fewer or 'all'}"
    return f"Python {sys.version.split()[0]}'s bytecode ({read}) {said}"


def _held_to(found: dict, expected: dict) -> None:
    """A place more than expected fails, on any Python: a hole a Python of CI's has that the list does not name. A place
    fewer is a skip that says so: a Python that covers an edge the lanes' leaves out (a later 3.14) needs no entry,
    while the lanes' still do."""
    assert all(found[key] <= expected.get(key, 0) for key in found), _differs(found, expected)
    if found != expected:
        pytest.skip(_differs(found, expected))


def test_the_scan_finds_each_shape_whose_back_edge_the_table_leaves_out() -> None:
    """The scan below reads each road a back edge takes: one a try's handler covers, one a comprehension's handler
    hands on to a with's, one an else covers, and one in a function of its own, which the try calls."""
    found = {shape: places(source, shape)["f"] for shape, (source, *_) in SHAPES.items()}
    expected = {shape: counts[COLUMN] for shape, (_, *counts) in SHAPES.items()}
    _held_to(found, expected)


def test_no_back_edge_out_of_the_exception_table_skips_a_cleanup() -> None:
    """Every place in lib/claude_vm/ where a raise at a loop's back edge would pass a try's handlers or a with's exit by
    is one HARMLESS names, as often as it says: a loop that a cleanup holds is a function of its own (status/reach.py's
    _killed, status/hosts.py's _ran, engine/init.py's _ran_of and the others C56 made). A place gone is taken off the
    list. A place more fails on any Python; a place fewer is said (_held_to)."""
    found: Counter[tuple[str, str]] = Counter()
    for path in sorted(LIB.rglob("*.py")):
        name = path.relative_to(LIB).as_posix()
        for code, count in places(path.read_text(encoding="utf-8"), str(path)).items():
            found[name, code] = count
    expected = {key: counts[COLUMN] for key, (*counts, _) in HARMLESS.items() if counts[COLUMN]}
    _held_to(dict(found), expected)


def _unblocked() -> set[int]:
    """The mask found, proc.HELD unblocked in this thread meanwhile."""
    return set(_signal.pthread_sigmask(signal.SIG_UNBLOCK, HELD))


def test_a_raise_anywhere_in_status_s_end_of_its_connections_leaves_its_lock_free(monkeypatch) -> None:
    """A second Ctrl-C at any point of reach.end_all where Python runs a handler (tests/unit/raises.py), the interrupts
    not held off there, leaves _children_lock free: the end after it (status/engine.py's) waits for it. The lock's take
    and the loop's back edge, where 3.14 would skip the try's finally, are each inside proc's hold; one connection has
    ended (poll() answers 0), so the loop's if takes its false road too."""
    lock = threading.Lock()
    monkeypatch.setattr(reach, "_children_lock", lock)
    monkeypatch.setattr(reach, "_over", threading.Event())
    killed: list[int] = []
    answers = {7: None, 8: 0, 9: None}
    connections = [
        SimpleNamespace(pid=each, poll=lambda each=each: answers[each], kill=lambda each=each: killed.append(each))
        for each in answers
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
    assert left == [] and killed and 8 not in killed, left


# A process of its own, with no thread but the ones it makes: a process-directed signal goes to a thread that does not
# block it, which in pytest's own process may be one of its own. argv: lib/, then what to run.
ALONE = """
import os, signal, sys, threading, time, types
sys.path.insert(0, sys.argv[1])
from claude_vm import proc
from claude_vm.status import engine, reach
from claude_vm.tui import live_region
"""

# Probe C1 of review 257: SIGINT sent inside proc's hold with one other thread alive, made as the product makes it.
WITH_A_THREAD = """
go = threading.Event()
way = sys.argv[2]
if way == "a thread of status's pools":
    engine._pool(1).submit(go.wait)
elif way == "the live region's spinner":
    live_region.LiveRegion.spin(types.SimpleNamespace(_frame=True, _started=True, _thread=None, _spin=go.wait))
elif way == "a thread started inside the hold":
    proc._held_off(threading.Thread(target=go.wait, daemon=True).start)
else:
    threading.Thread(target=go.wait, daemon=True).start()
said = []

def call():
    os.kill(os.getpid(), signal.SIGINT)
    time.sleep(0.2)
    said.append("the call ended")

try:
    proc._held_off(call)
except KeyboardInterrupt:
    print("after the hold" if said else "inside the hold")
go.set()
"""

# Probe C2 of review 257: a thread of the probes' pool holds the lock, as _attempt does around a connection's start,
# and the Ctrl-C comes once end_all waits for it inside its hold.
WHILE_A_START_HOLDS_THE_LOCK = """
real, waiting, taken = reach._children_lock, threading.Event(), threading.Event()

class Lock:
    def acquire(self, *args, **kwargs):
        waiting.set()
        return real.acquire(*args, **kwargs)

    def release(self):
        real.release()

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *_):
        self.release()

def start():
    with real:
        taken.set()
        waiting.wait(5)
        time.sleep(0.05)
        os.kill(os.getpid(), signal.SIGINT)
        time.sleep(0.2)

reach._children_lock = Lock()
engine._pool(1).submit(start)
taken.wait(5)
try:
    reach.end_all()
except KeyboardInterrupt:
    print("raised; the lock left held:", real.locked())
"""


def _alone(script: str, *words: str) -> str:
    """What script, run after ALONE in a Python process of its own, printed."""
    argv = [sys.executable, "-c", ALONE + script, str(LIB.parent), *words]
    return subprocess.run(argv, capture_output=True, text=True, timeout=60, check=True).stdout.strip()


# A48: four processes. A pool's thread fails on an initializer dropped (status/engine.py's _pool), the spinner on its
# start outside the hold (tui/live_region.py), a thread started inside the hold on that way itself, which the hosts'
# readers and the parts' poller take; the plain thread is the control, which alone shows that the probe sees a
# Ctrl-C land inside the hold at all.
@pytest.mark.parametrize(
    ("way", "lands"),
    [
        ("a thread of status's pools", "after the hold"),
        ("the live region's spinner", "after the hold"),
        ("a thread started inside the hold", "after the hold"),
        ("a thread started as any other", "inside the hold"),
    ],
)
def test_a_ctrl_c_sent_inside_proc_s_hold_waits_for_its_end_whatever_thread_the_product_started(way, lands) -> None:
    """A mask is a thread's own: a signal sent to the process goes to a thread that does not block it, and Python runs
    its handler in the main thread, inside the hold. Every thread the product starts in a process that takes the hold
    blocks the interrupts from its start (proc.py), so the Ctrl-C waits for the hold's end; one started as any other
    takes it, and the KeyboardInterrupt lands inside (review 257, probe C1)."""
    assert _alone(WITH_A_THREAD, way) == lands


def test_a_second_ctrl_c_while_a_probe_s_start_holds_the_lock_leaves_it_free_for_the_end_after_it() -> None:
    """end_all waits inside its hold for the lock a pool's thread holds while it starts a connection, and the Ctrl-C
    comes meanwhile: the pool's thread blocks it, so it lands once the hold has ended, the lock let go. Taken by the
    pool's thread, it would land as the lock was taken, before the end's try, and leave it held for good: status's end
    after it would wait on it with the interrupts blocked (review 257, probe C2)."""
    assert _alone(WHILE_A_START_HOLDS_THE_LOCK) == "raised; the lock left held: False"


def test_a_lock_an_earlier_raise_left_held_never_hangs_status_s_end(monkeypatch) -> None:
    """end_all waits TAKE_SECONDS for its lock at most, then ends a copy of the connections all the same."""
    lock = threading.Lock()
    lock.acquire()
    monkeypatch.setattr(reach, "_children_lock", lock)
    monkeypatch.setattr(reach, "_over", threading.Event())
    monkeypatch.setattr(reach, "TAKE_SECONDS", 0.1)
    killed: list[int] = []
    monkeypatch.setattr(reach, "_children", [SimpleNamespace(pid=7, poll=lambda: None, kill=lambda: killed.append(7))])
    ending = threading.Thread(target=reach.end_all, daemon=True)
    ending.start()
    ending.join(10)
    assert not ending.is_alive() and killed == [7] and reach._over.is_set() and lock.locked()


def test_a_probe_s_connection_started_on_a_thread_of_the_pool_takes_the_interrupts(monkeypatch) -> None:
    """The pool's thread holds the interrupts off from its start; the connection it starts unblocks them before its exec
    (proc.unheld), so that ssh takes a Ctrl-C, a hangup or a kill as any program does."""
    monkeypatch.setattr(reach, "_over", threading.Event())
    monkeypatch.setattr(reach, "_children", set())
    says = "import json, signal; print(json.dumps({'blocked': sorted(signal.pthread_sigmask(signal.SIG_BLOCK, []))}))"
    pool = engine._pool(1)
    try:
        held = pool.submit(lambda: set(_signal.pthread_sigmask(signal.SIG_BLOCK, ()))).result(30)
        done = pool.submit(reach._attempt, [sys.executable, "-c", says], "", lambda _early: None).result(60)
    finally:
        pool.shutdown()
    assert HELD <= {int(each) for each in held}, held
    assert done["final"] is not None and HELD.isdisjoint(done["final"]["blocked"]), done


# Every thread lib/claude_vm/ starts, by file and code, and how it keeps the rule of proc.py: in a process whose main
# thread takes proc's hold, it blocks the interrupts from its start. "hold": started inside it (proc._held_off of its
# start); "pool": proc.held its pool's initializer; "maker": a thread it is made on blocks them; "none": no hold is
# taken in its process, or the new engine's ladder holds whatever thread takes the signal (runs/attached.py's _held).
# asyncio.to_thread runs on a loop's own executor: the new engine's (_Threads) or the agents' server's.
THREADS = {
    ("ansible/parts.py", "Part.work"): (1, "hold", "the poller"),
    ("cli/mcp_runs.py", "stop"): (1, "none", "the agents' server's, which takes no hold"),
    ("guest/helper/clones.py", "run"): (1, "none", "the machine's helper, which takes no hold"),
    ("mcp/cancels.py", "tee_stdin"): (1, "none", "the agents' server's, which takes no hold"),
    ("route.py", "addresses_of"): (1, "maker", "a lookup: on status's pools, or the new engine's _Threads"),
    ("runs/attached.py", "_Threads.submit"): (1, "none", "the new engine's, whose programs take every signal"),
    ("runs/children.py", "StopTakingWatcher.add_child_handler"): (1, "none", "the new engine's, as _Threads"),
    ("status/engine.py", "_pool"): (1, "pool", "the probes' pool and the reads'"),
    ("status/hosts.py", "_started"): (1, "maker", "a host's reader, made inside the hold _ran takes"),
    ("status/reach.py", "_attempt"): (4, "maker", "a connection's timers and pipes, made on the probes' pool"),
    ("tui/live_region.py", "LiveRegion.spin"): (1, "hold", "the spinner"),
}


class _Starts(ast.NodeVisitor):
    """Each call of Thread, Timer or ThreadPoolExecutor, by the qualified name of the code it is in, and how each code
    keeps the interrupts off: a call of _held_off given a thread's start, a pool given proc.held as its initializer."""

    def __init__(self) -> None:
        self.names: list[str] = []
        self.found: Counter[str] = Counter()
        self.ways: dict[str, set[str]] = {}

    def _named(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> None:
        self.names.append(node.name)
        self.generic_visit(node)
        self.names.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = _named

    def visit_Call(self, node: ast.Call) -> None:
        code = ".".join(self.names)
        called = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        if called in ("Thread", "Timer", "ThreadPoolExecutor"):
            self.found[code] += 1
        given = node.args[0] if node.args else None
        if called == "_held_off" and isinstance(given, ast.Attribute) and given.attr == "start":
            self.ways.setdefault(code, set()).add("hold")
        if any(each.arg == "initializer" and ast.unparse(each.value) == "proc.held" for each in node.keywords):
            self.ways.setdefault(code, set()).add("pool")
        self.generic_visit(node)


# How each "maker" row of THREADS is reached, by file and code, as often as said: every road ends on a thread that
# holds the interrupts off from its start - a pool's (its submit, _off_main) or one inside _held_off - or on the new
# engine's own (route.py's lookup from ssh/connections.py, on asyncio.to_thread). A new road is named here once so.
MADE_ON = {
    ("status/reach.py", "_attempt"): {("status/reach.py", "read"): 3},
    ("status/reach.py", "read"): {("status/engine.py", "Run.probe"): 1},
    ("status/engine.py", "Run.probe"): {
        ("status/engine.py", "Run.from_inventory"): 1,
        ("status/engine.py", "Run.reach_vm"): 1,
        ("status/engine.py", "Run.recheck"): 1,
    },
    ("status/engine.py", "Run.reach_vm"): {("status/engine.py", "Run.reach_each"): 1},
    ("status/hosts.py", "_started"): {("status/hosts.py", "_ran"): 1},
    ("route.py", "addresses_of"): {
        ("route.py", "route_settle"): 1,
        ("ssh/connections.py", "Connections._settle"): 1,
        ("status/engine.py", "Run.settle_route"): 1,
    },
    ("route.py", "route_settle"): {
        ("ssh/connections.py", "Connections._settle"): 1,
        ("status/engine.py", "Run.settle_route"): 1,
    },
    ("status/engine.py", "Run.settle_route"): {("status/engine.py", "Run.reach_each"): 1},
}
# What another module calls a module by, beside its own name.
ALIASES = {"route.py": ("route", "routes")}


def _references(tree: ast.AST, spellings: set[str]) -> Counter[str]:
    """Each read of a name spelt as one of spellings, by the qualified name of the code it is in."""
    found: Counter[str] = Counter()

    def walk(node: ast.AST, names: tuple[str, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                walk(child, (*names, child.name))
                continue
            if isinstance(child, ast.Name | ast.Attribute) and ast.unparse(child) in spellings:
                found[".".join(names)] += 1
            walk(child, names)

    walk(tree, ())
    return found


def test_every_thread_the_product_starts_is_named_with_how_it_keeps_the_interrupts_off() -> None:
    """A thread started where proc's hold is taken blocks the interrupts from its start, or a Ctrl-C it is handed runs
    its handler inside the hold (proc.py): a new one is named here with how, once that is so; one started inside the
    hold is started through _held_off, a pool's has proc.held for its initializer, and one made on its maker's mask is
    reached by the roads MADE_ON names alone (review 261)."""
    found: Counter[tuple[str, str]] = Counter()
    ways: dict[tuple[str, str], set[str]] = {}
    trees = {
        path.relative_to(LIB).as_posix(): ast.parse(path.read_text(encoding="utf-8")) for path in LIB.rglob("*.py")
    }
    for name, tree in sorted(trees.items()):
        starts = _Starts()
        starts.visit(tree)
        found.update({(name, code): count for code, count in starts.found.items()})
        ways.update({(name, code): way for code, way in starts.ways.items()})
    assert dict(found) == {key: count for key, (count, _, _) in THREADS.items()}
    unkept = [key for key, (_, how, _) in THREADS.items() if how in ("hold", "pool") and how not in ways.get(key, ())]
    assert unkept == [], unkept
    assert {key for key, (_, how, _) in THREADS.items() if how == "maker"} <= set(MADE_ON)
    for (where, code), expected in MADE_ON.items():
        named = code.rsplit(".", 1)[-1]
        reached: Counter[tuple[str, str]] = Counter()
        for name, tree in trees.items():
            if name == where:
                spellings = {f"self.{named}"} if "." in code else {named}
            elif "." in code:
                continue
            else:
                spellings = {f"{alias}.{named}" for alias in ALIASES.get(where, (where.rsplit("/", 1)[-1][:-3],))}
            reached.update({(name, by): count for by, count in _references(tree, spellings).items()})
        assert dict(reached) == expected, (where, code)


def test_what_a_child_runs_before_its_exec_for_status_is_one_call_of_signal_s() -> None:
    """proc.unheld is the preexec_fn of each program status starts from a thread that holds the interrupts off: Python
    runs it in a child forked beside status's threads, where a lock another thread held at the fork stays held for
    good, so it is one call of _signal's, which takes none - no import, no log, no file - as
    tests/unit/test_aw_children.py holds children._default_signals (review 261)."""
    tree = ast.parse((LIB / "proc.py").read_text(encoding="utf-8"))
    [function] = [each for each in tree.body if isinstance(each, ast.FunctionDef) and each.name == proc.unheld.__name__]
    calls = [ast.unparse(each.func) for each in ast.walk(function) if isinstance(each, ast.Call)]
    assert calls == ["c_signal.pthread_sigmask"] and len(function.body) == 2, calls
    kinds = (ast.Import, ast.ImportFrom, ast.With, ast.Global, ast.Try)
    assert not [each for each in ast.walk(function) if isinstance(each, kinds)]


def test_every_program_status_asks_route_py_for_takes_the_interrupts_unblocked() -> None:
    """status/ asks route.py's ssh on a thread of its pools, which hold the interrupts off: each call of a function of
    route.py's that starts one (it takes a preexec_fn), or that hands one to _off_main, gives proc.unheld as its
    preexec_fn, so that the ssh, the hop's shared master among them, takes a Ctrl-C, a hangup or a kill."""
    route = ast.parse((LIB / "route.py").read_text(encoding="utf-8"))
    starting = {
        each.name
        for each in route.body
        if isinstance(each, ast.FunctionDef) and any(arg.arg == "preexec_fn" for arg in each.args.kwonlyargs)
    }
    unheld = []
    for path in sorted((LIB / "status").glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            named = {ast.unparse(each) for each in [node.func, *node.args]}
            if any(f"routes.{each}" in named for each in starting):
                given = {each.arg: ast.unparse(each.value) for each in node.keywords}
                unheld += [] if given.get("preexec_fn") == "proc.unheld" else [f"{path.name}:{node.lineno}"]
    assert starting and unheld == [], unheld


def test_a_raise_anywhere_in_status_s_reads_of_its_hosts_ends_every_child_it_started(monkeypatch, capsys) -> None:
    """A Ctrl-C at any point of hosts.run where Python runs a handler, the interrupts not held off there, ends each
    child it started that has not ended (run's except KeyboardInterrupt, _ended): none is left reading on in its own
    session, one started and not yet stored among them, since each is started and stored inside proc's hold (_started).
    Each child takes the interrupts unblocked (proc.unheld); its reader, started inside the hold, keeps its mask."""
    pids = itertools.count(100)
    ended: list[int] = []
    seen: list[list[hosts.Child]] = []
    made: list[Process] = []
    masks: list[set[int]] = []
    unheld: list[bool] = []

    class Process:
        def __init__(self, *_args: object, **kwargs: object) -> None:
            self.pid, self.returncode = next(pids), None
            self.stdout, self.stderr = iter(()), io.StringIO("")
            unheld.append(kwargs.get("preexec_fn") is proc.unheld)
            made.append(self)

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
    started = lambda: masks.append({int(each) for each in _signal.pthread_sigmask(signal.SIG_BLOCK, ())})  # noqa: E731
    reader = SimpleNamespace(start=started, join=int)
    monkeypatch.setattr(hosts, "threading", SimpleNamespace(Thread=lambda **_kwargs: reader))
    monkeypatch.setattr(hosts, "HostsScreen", Screen)
    monkeypatch.setattr(hosts, "command", lambda _opts, _host: ["status"])
    monkeypatch.setattr(hosts, "_environment", dict)
    monkeypatch.setattr(hosts.proc, "end", lambda pid, **_kwargs: ended.append(pid))
    monkeypatch.setattr(status_settings, "sections", lambda _only: ["vms"])
    monkeypatch.setattr(status_settings, "may_ask", lambda _opts: False)
    opts = SimpleNamespace(inventory=None, only=None, taken=True, json=False, names="")

    def raise_() -> None:
        if signal.SIGINT not in _signal.pthread_sigmask(signal.SIG_BLOCK, ()):
            raise raises.Raised()

    left = []
    run = lambda: hosts.run(opts, [{"name": "pve"}, {"name": "nuc"}])  # noqa: E731
    found = _unblocked()
    try:
        codes = raises.codes(hosts.run, hosts._ran, hosts._started, proc._held_off)
        for call in raises.raising(run, codes, raise_):
            left += [(call.where, each.pid) for each in made if each.returncode is None and each.pid not in ended]
            made.clear()
            _signal.pthread_sigmask(signal.SIG_SETMASK, found - HELD)
    finally:
        _signal.pthread_sigmask(signal.SIG_SETMASK, found)
    capsys.readouterr()
    assert left == [] and ended and all(unheld), (left, unheld)
    assert masks and all(HELD <= mask for mask in masks), masks
