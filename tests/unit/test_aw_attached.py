"""A run in the command's own process, and its stated end (lib/claude_vm/runs/attached.py and runs/__init__.py's run,
lib/claude_vm/proc.py's end_under; docs/architecture/engine/8-runs.md §16.8).

Each run here is a child process of the test's, made by runs.run as a verb makes one, whose body starts four stand-in
Ansible children through runs/children.py, each in a session of its own: one that ends on SIGINT, one that ignores it,
one that puts a grandchild in a session of its own, as ansible-core's task worker is (tests/unit/test_processes.py's
HOLDS), and one that records each SIGINT, SIGTERM and SIGHUP it gets, with when, and ends on none. Each way it ends is
held to its exit record, its process's status, the signals the recorder got, and the process table after it, read once
the run has ended and before anything of the test's own ends what is left. The rule with a test of its own: every way
out of a run but SIGKILL writes an exit record, and the ways walk every signal whose handler is the ladder's while a
body runs, and every outcome. SIGKILL writes none, and the job reads lost. Ctrl-C twice ends the tree from the handler
while the loop is held; SIGHUP and SIGTERM reach each child as themselves, SIGQUIT (a Ctrl-\\) as SIGTERM, the run dying
of it; a call still in a thread holds the process no longer than the ladder takes, on a daemon thread of the ladder's
own that blocks no signal, whatever its maker held, a program it starts none either (as the program says its own mask),
and the interrupts stay held off while the table is read all the same, each signal noted handled in the order it came
and only once the outermost hold is done; a call in a thread handed the run's stop has it at a first Ctrl-C, a SIGTERM
and the close; the close runs the body's generators unheld and for SETTLE at most; an Ansible child started inside a
shield has the Ctrl-C's SIGINT once the shield is done; a stop a cancel recorded is kept; a SIGTERM after a Ctrl-C is
what the record says, within SETTLE; a machine begun and not ended when Ctrl-C twice or a SIGTERM ends the run is ended
`cancelled` at its stage by the ladder, and one ended keeps its one end; one Ctrl-C at a question ends the run there, a
question where nothing can be typed is refused before it waits, and one descriptor is read for one question at a time; a
ladder that cannot be built leaves no job; Python's and asyncio's own reports stay off the terminal, an error of the
ladder's own callbacks said in aw's own words, and Python's unraisable hook is back once the run has returned. A
shielded phase finishes before the stop; at a pseudo-terminal the echo is back after each end; a signal ignored on the
way in stays ignored; a child meant to outlive the run, as a page's opener is, lives on unmarked after every end; a
child the terminal stopped for asking a question there - reading it or changing it first, or route.py's ssh - is said
within a second, named, given ssh's remedies only where it is ssh, and ended, and its run ends, and a run at a terminal
whose child in a group of its own asks nothing starts no ps; a run started in the background reads no settings to put
back; and end_under ends what is under a process, never the process, nor what it is told to leave.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import types
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import NamedTuple

import harness
import pytest
from aw_kit import environment
from harness import REPO
from test_processes import HOLDS, _by_argv, _until

from claude_vm import proc
from claude_vm.fleet import paths
from claude_vm.runs import attached, children, rundir
from claude_vm.runs import job as jobs
from claude_vm.schema.words import EXITS

LIB = REPO / "lib"

# A run, in a child process, as a verb makes one: argv is the lib folder, the jobs folder, the body's way, the grace in
# seconds, the test's folder, whether the body turns the terminal's echo off, the stand-in of HOLDS's shape, and the
# ladder's settle in seconds (SETTLE). Its body starts the four stand-ins, says what it started as one line of JSON, and
# then ends its way: waits (and is ended from outside), stops at the Ctrl-C, raises, returns a status, holds a shield
# across the Ctrl-C, waits on a call in a thread, holds the loop, or asks a question.
RUN = r"""
import asyncio, concurrent.futures, json, os, shutil, signal, subprocess, sys, termios, threading, time
lib, jobs_dir, way, grace, folder, quiet, holds, settle = sys.argv[1:9]
sys.path.insert(0, lib)
from pathlib import Path
from claude_vm import proc, route, runs
from claude_vm.runs import attached, children

attached.STOP_GRACE = float(grace)
attached.SETTLE = int(settle)
folder = Path(folder)
ENDS = "import time\nprint('ready', flush=True)\ntime.sleep(120)\n"
IGNORES = (
    "import signal, time\nsignal.signal(signal.SIGINT, signal.SIG_IGN)\nprint('ready', flush=True)\ntime.sleep(120)\n"
)
# Each SIGINT, SIGTERM and SIGHUP it gets written to the file it is given, with when, and none of them ends it.
RECORDS = (
    "import signal, sys, time\n"
    "out = open(sys.argv[1], 'a')\n"
    "def got(signum, frame):\n"
    "    out.write(signal.Signals(signum).name + ' ' + repr(time.time()) + '\\n')\n"
    "    out.flush()\n"
    "for each in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):\n"
    "    signal.signal(each, got)\n"
    "print('ready', flush=True)\n"
    "while True:\n"
    "    time.sleep(1)\n"
)
# An Ansible child that finishes its task at a SIGINT, as a playbook does: two seconds on, it writes when it ended into
# the file it is given, with .ended added, and exits.
FINISHES = (
    "import os, signal, sys, time\n"
    "def finish(signum, frame):\n"
    "    time.sleep(2)\n"
    "    open(sys.argv[1] + '.part', 'w').write(repr(time.time()))\n"
    "    os.rename(sys.argv[1] + '.part', sys.argv[1] + '.ended')\n"
    "    sys.exit(0)\n"
    "signal.signal(signal.SIGINT, finish)\n"
    "print('ready', flush=True)\n"
    "time.sleep(120)\n"
)
PIPE, DEVNULL = asyncio.subprocess.PIPE, asyncio.subprocess.DEVNULL
# A page's opener, meant to outlive the run: it writes its pid, its session and the job's marker it carries into the
# file its environment names - never its command line, which the test's look for what a run left reads - then waits.
OPENS = (
    "import json, os, time\n"
    "out = os.environ['OPENED']\n"
    "said = {'pid': os.getpid(), 'session': os.getsid(0), 'marker': os.environ.get('AGENT_WAREHOUSE_JOB')}\n"
    "open(out + '.part', 'w').write(json.dumps(said))\n"
    "os.rename(out + '.part', out)\n"
    "time.sleep(120)\n"
)
# A child that asks a question at the terminal, as the ssh of a person's own ProxyJump asks a passphrase: it writes
# when it asks into the file named, then reads the terminal, which stops it there (SIGTTIN).
ASKS = (
    "import sys, time\n"
    "open(sys.argv[1], 'w').write(repr(time.time()))\n"
    "with open('/dev/tty') as tty:\n"
    "    tty.readline()\n"
)
# The same question as OpenSSH's readpassphrase asks it: the echo turned off first, and only then the read, so that the
# terminal stops it as it changes the terminal (SIGTTOU), before any read.
ASKS_QUIETLY = (
    "import os, sys, termios, time\n"
    "open(sys.argv[1], 'w').write(repr(time.time()))\n"
    "tty = os.open('/dev/tty', os.O_RDWR)\n"
    "settings = termios.tcgetattr(tty)\n"
    "settings[3] &= ~termios.ECHO\n"
    "termios.tcsetattr(tty, termios.TCSAFLUSH, settings)\n"
    "os.read(tty, 100)\n"
)
ASKERS = {"asks": ASKS, "asks-quietly": ASKS_QUIETLY}
# A child that asks nothing at the terminal, as an ssh let in by a key held in an agent: it waits a while, then ends.
QUIET = "import time\ntime.sleep(3)\n"
# How long a body waits on a child that asks: far past the second it is said within, and short of the test's limit.
ASKING_LIMIT = 20
# A program a call in a thread starts, as route.py starts the hop's ssh: it writes its pid and the signals it has
# blocked, as Python reads its own mask on any system, into the file named, then waits.
STARTED = (
    "import json, os, signal, sys, time\n"
    "blocked = sorted(int(each) for each in signal.pthread_sigmask(signal.SIG_BLOCK, []))\n"
    "open(sys.argv[1] + '.part', 'w').write(json.dumps({'pid': os.getpid(), 'blocked': blocked}))\n"
    "os.rename(sys.argv[1] + '.part', sys.argv[1])\n"
    "time.sleep(60)\n"
)
# The same, for a program that says its mask and ends at once: one a body's generator starts as the run closes.
MASK = (
    "import json, os, signal, sys\n"
    "blocked = sorted(int(each) for each in signal.pthread_sigmask(signal.SIG_BLOCK, []))\n"
    "open(sys.argv[1] + '.part', 'w').write(json.dumps(blocked))\n"
    "os.rename(sys.argv[1] + '.part', sys.argv[1])\n"
)


def mark(path, text):
    # A mark the test reads as soon as it is there, or once the run has ended: written beside and renamed into place,
    # so that it is read whole or not at all.
    part = path.with_name(path.name + ".part")
    part.write_text(text)
    os.rename(part, path)


# Set once the mark of a call handed the run's stop is whole, which the run's end waits for (the stopping ways).
MARKED = threading.Event()

if way.startswith("stopping"):
    # The ladder never joins a call still in a thread: once the record is written the process ends at once (os._exit),
    # or of the signal it dies of. A call the run's stop has just woken may be cut there writing its mark, which then
    # reads empty (CI's unit shard 6, 2026-11-23), and nothing writes it once the process has gone, so no wait of the
    # test's can. For these ways alone the end waits for the mark first, SETTLE seconds at most: a stop the ladder never
    # set leaves the wait to run out, and no mark.
    end_now, die_of = attached._end_now, attached.die_of

    def marked_then_end_now(status, error):
        MARKED.wait(attached.SETTLE)
        end_now(status, error)

    def marked_then_die_of(signum):
        MARKED.wait(attached.SETTLE)
        die_of(signum)

    attached._end_now, attached.die_of = marked_then_end_now, marked_then_die_of
if way == "stopping-close":
    # Whether the run's stop is set as the close begins, written on the run's thread: set there, a call in a thread has
    # the whole close to stop in; set later, it is always cut.
    close_loop = attached._Ladder._close_loop

    def seen_then_close_loop(self):
        mark(folder / "close-began", repr(self.ctx.stopping.is_set()))
        close_loop(self)

    attached._Ladder._close_loop = seen_then_close_loop
if way == "slow-table":
    # The process table read slowly once, when the test asks, with a mark where a read begins inside another; slept in
    # short steps, so that the handler of a signal the kernel hands the call's thread runs at once, between two. Each
    # end of the tree is logged with its signal, in order.
    depth, end_under = [0], proc.end_under

    def slowed(read):
        def slow(*given):
            depth[0] += 1
            try:
                if depth[0] > 1:
                    (folder / "nested").write_text("a read inside a read")
                if (folder / "slow").exists():
                    (folder / "slow").unlink()
                    (folder / "reading").write_text("reading")
                    for _ in range(30):
                        time.sleep(0.05)
                return read(*given)
            finally:
                depth[0] -= 1

        return slow

    def logged(pid, remembered=None, signum=signal.SIGKILL, **given):
        with open(folder / "ends", "a") as ends:
            ends.write(f"{int(signum)}\n")
        return end_under(pid, remembered, signum, **given)

    # macOS reads an end's first table with the environments, in one ps of its own (proc._shown_table).
    proc._table, proc._shown_table, proc.end_under = slowed(proc._table), slowed(proc._shown_table), logged
if way == "slow-close":
    # The run's outcome taken slowly, inside the hold of its record, with a mark where it begins.
    outcome = attached._Ladder.outcome

    def slow_outcome(self):
        (folder / "closing").write_text("closing")
        time.sleep(1.5)
        return outcome(self)

    attached._Ladder.outcome = slow_outcome
if way == "ladder-callback":
    # One of the ladder's own callbacks failing as the loop runs it: a Ctrl-C's stop, once it has done its work.
    stop = attached._Ladder.stop

    def failing_stop(self):
        stop(self)
        raise RuntimeError("the ladder's own callback failed")

    attached._Ladder.stop = failing_stop
if way == "ladder-grace":
    # The grace's end, one of the ladder's own callbacks, run by the loop at its deadline, failing once it has done its
    # work (review/code/C26.md 3).
    grace_over = attached._Ladder.grace_over

    def failing_grace_over(self):
        grace_over(self)
        raise RuntimeError("the grace's end failed")

    attached._Ladder.grace_over = failing_grace_over
if way == "imports":
    # Every module the ladder's handler asks for, by name, and those of them not yet imported when the ladder set the
    # handler, written to the file imported once each handler returns.
    import builtins

    import claude_vm

    # Imported again by whatever asks for them first: the ladder, or its handler.
    for name in ("route", "proc"):
        sys.modules.pop("claude_vm." + name)
        delattr(claude_vm, name)
    installed, asked, inside = set(), [], [0]
    real_signal, real_import, handled = signal.signal, builtins.__import__, attached._Ladder.signalled

    def installing(signum, handler):
        if isinstance(getattr(handler, "__self__", None), attached._Ladder) and not installed:
            installed.update(sys.modules)
        return real_signal(signum, handler)

    def importing(name, globals=None, locals=None, fromlist=(), level=0):
        asked.extend([name, *(f"{name}.{each}" for each in fromlist or ())])
        return real_import(name, globals, locals, fromlist, level)

    def watched_handler(self, signum, frame):
        inside[0] += 1
        builtins.__import__ = importing
        try:
            return handled(self, signum, frame)
        finally:
            inside[0] -= 1
            if not inside[0]:
                builtins.__import__ = real_import
                late = sorted({name for name in asked if name in sys.modules and name not in installed})
                mark(folder / "imported", json.dumps(late))

    setattr(watched_handler, attached.live_region.DISCARDS, True)
    signal.signal, attached._Ladder.signalled = installing, watched_handler
if way == "unendable":
    # The tree cannot be ended: what the handler of an end at once calls fails.
    def unendable(*given, **named):
        raise RuntimeError("no tree")

    proc.end_under = unendable
if way == "signal-in-import":
    # route.py imported again, and a SIGTERM sent to the run itself as its module begins to run: the handler then runs
    # inside that import, as C16's trials met it when the run's watch first imported route.py.
    import importlib.abc, importlib.util

    import claude_vm

    sys.modules.pop("claude_vm.route")
    del claude_vm.route

    class Signalling(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path, target=None):
            if name != "claude_vm.route":
                return None
            sys.meta_path.remove(self)
            spec = importlib.util.find_spec(name)
            loader = spec.loader

            class Loader(importlib.abc.Loader):
                def create_module(self, spec):
                    return loader.create_module(spec)

                def exec_module(self, module):
                    mark(folder / "importing", repr(time.time()))
                    os.kill(os.getpid(), signal.SIGTERM)
                    loader.exec_module(module)

            spec.loader = Loader()
            return spec

    sys.meta_path.insert(0, Signalling())
if way.startswith("uncleaned"):
    # asyncio's run_forever as CPython 3.14 runs it when a handler raises at its loop's back edge: its close skipped,
    # the loop left marked running (C45).
    from asyncio import base_events

    def uncleaned(self):
        self._run_forever_setup()
        while True:
            self._run_once()
            if self._stopping:
                break
        self._run_forever_cleanup()

    base_events.BaseEventLoop.run_forever = uncleaned
if way == "uncleaned-twice":
    # A SIGTERM at the first point of the drive's own cleanup of the stale mark, after a Ctrl-C twice left it: a second
    # end at once that raises out of the drive before the cleanup (review/code/C45.md 2).
    unmark = attached._Ladder._unmark

    def term_then_unmark(self):
        stale = self.loop.is_running() and sys._getframe(1).f_code.co_name == "_drive"
        if stale and not (folder / "termed").exists():
            mark(folder / "termed", repr(time.time()))
            signal.raise_signal(signal.SIGTERM)
        unmark(self)

    attached._Ladder._unmark = term_then_unmark
if way == "stale-close":
    # The loop marked running as C45's skipped cleanup leaves it, found by the close whatever left it there.
    close_loop = attached._Ladder._close_loop

    def stale_then_close(self):
        self.loop._run_forever_setup()
        mark(folder / "late", repr(time.time()))
        close_loop(self)

    attached._Ladder._close_loop = stale_then_close
if way in ("late-unwatch", "late-close"):
    # An end at once raised out of a step of the run's close before its record, as a hold's kept Abandoned raises at
    # the hold's end: the step done, then the raise.
    step = {"late-unwatch": "_unwatch", "late-close": "_close_loop"}[way]
    done = getattr(attached._Ladder, step)

    def late(self):
        done(self)
        mark(folder / "late", repr(time.time()))
        raise attached.Abandoned(signal.SIGINT)

    setattr(attached._Ladder, step, late)
if way.startswith("entry"):
    # A lock whose entry, once armed, takes the lock and then runs the ladder's handler of a second Ctrl-C there, as
    # CPython 3.14 runs a pending signal's after a C __enter__ returns and before the with's exit is armed
    # (review/code/C45.md 1, review/code/C20.md 1). For a section, its descriptor's open does the same.
    from claude_vm.runs import locks, textlog

    ARMED = threading.Event()

    def second_ctrl_c():
        if ARMED.is_set():
            ARMED.clear()
            mark(folder / "entered", repr(time.time()))
            signal.raise_signal(signal.SIGINT)

    class Entered:
        def __init__(self, lock):
            self.lock = lock

        def __enter__(self):
            self.lock.acquire()
            second_ctrl_c()

        def __exit__(self, *raised):
            self.lock.release()

        def acquire(self, *given, **named):
            return self.lock.acquire(*given, **named)

        def release(self):
            self.lock.release()

        def locked(self):
            return self.lock.locked()

    if way == "entry-section":
        open_lock = locks._open

        def opened_then_ctrl_c(path, **named):
            held = open_lock(path, **named)
            second_ctrl_c()
            return held

        locks._open = opened_then_ctrl_c
if way == "no-loop":

    def failing():
        raise OSError(24, "Too many open files")

    asyncio.new_event_loop = failing


async def stand_in(ctx, code, name, stdout):
    argv = [sys.executable, "-I", "-c", code, str(folder / name)]
    return await children.start(
        ctx.job, argv, children.SESSION, dict(os.environ), DEVNULL, stdout, DEVNULL, children.ANSIBLE
    )


async def ready(ctx, code, name):
    process = await stand_in(ctx, code, name, PIPE)
    await asyncio.wait_for(process.stdout.readline(), 60)
    return process.pid


def blocked():
    (folder / "calling").write_text("in a call")
    time.sleep(600)


def probe():
    mask = signal.pthread_sigmask(signal.SIG_BLOCK, [])
    return threading.current_thread().daemon, sorted(int(each) for each in mask)


def say(said):
    print(json.dumps(said), flush=True)


async def prompted(ctx, said):
    if way in ("prompt-null", "prompt-file"):
        # Standard input /dev/null, as a detached run's is, or a regular file, as under `< answers`: refused before
        # anything waits, in a sentence of aw's own.
        fd = 0 if way == "prompt-null" else os.open(folder / "answers", os.O_RDWR | os.O_CREAT, 0o600)
        said["fd"] = fd
        say(said)
        try:
            got = await asyncio.wait_for(ctx.typed(fd), 5)
        except ValueError as error:
            (folder / "refused").write_text(str(error))
            return 0
        except BaseException as error:
            (folder / "refused").write_text(f"not refused: {error!r}")
            return 1
        (folder / "refused").write_text(f"not refused: read {got!r}")
        return 1
    if way == "prompt-twice":
        # Two questions at once on one descriptor, a pipe: the second refused, the first left to its answer.
        read, write = os.pipe()
        said["fd"] = read
        say(said)
        first = asyncio.ensure_future(ctx.typed(read))
        await asyncio.sleep(0.1)
        try:
            await asyncio.wait_for(ctx.typed(read), 2)
        except RuntimeError as error:
            (folder / "second").write_text(str(error))
        except BaseException as error:
            (folder / "second").write_text(f"not refused: {error!r}")
        os.write(write, b"the first's answer\n")
        (folder / "first").write_bytes(await asyncio.wait_for(first, 5))
        return 0
    if way == "prompt-late":
        say(said)
        await ctx.cancelled.wait()
        try:
            await ctx.typed(0)
        except asyncio.CancelledError:
            (folder / "asked").write_text("not asked")
            raise
        (folder / "asked").write_text("asked")
        return 0
    if way == "prompt-raw":
        settings = termios.tcgetattr(0)
        settings[3] &= ~(termios.ICANON | termios.ECHO | termios.ISIG)
        termios.tcsetattr(0, termios.TCSANOW, settings)
    say(said)
    got = await ctx.typed(0)
    (folder / "answer").write_bytes(got)
    if way == "prompt-raw" and got == b"\x03":
        # Ctrl-C read as a byte: the prompt sends the run its SIGINT, and asks nothing more.
        os.kill(os.getpid(), signal.SIGINT)
        await ctx.typed(0)
    return 0


async def outlives(ctx, said):
    env = {**os.environ, children.MARKER: ctx.job.id, "OPENED": str(folder / "opened")}
    said["opener"] = children.outlive(ctx.job, [sys.executable, "-I", "-c", OPENS], env).pid
    while not (folder / "opened").exists():
        await asyncio.sleep(0.02)
    say(said)
    if way == "outlive-error":
        raise RuntimeError("the body's own error")
    if way == "outlive-waits":
        await asyncio.sleep(600)
    return 0


async def asks(ctx, said):
    if way == "asks-route":
        # route.py's ssh, in a process group of its own as the new engine starts it, off the loop.
        say(said)
        argv = [sys.executable, "-I", "-c", ASKS, str(folder / "asking")]
        ended = await asyncio.to_thread(route._run, argv, ASKING_LIMIT, process_group=0)
        # -9 once said and ended; None where it waited out route.py's limit.
        (folder / "asked").write_text(str(ended["rc"]))
        return 1
    if way == "asks-nothing":
        # A child of kind ssh in a process group, not a session, of its own, so in the run's session at its terminal,
        # which nothing stops, waited on to its end; and where this run would find a ps.
        argv = [sys.executable, "-I", "-c", QUIET, str(folder / "quiet")]
        quiet = await children.start(
            ctx.job, argv, children.GROUP, dict(os.environ), DEVNULL, DEVNULL, DEVNULL, children.SSH
        )
        said["quiet"], said["ps"] = quiet.pid, shutil.which("ps")
        # The two conditions the process-table look once ran under: the child in the run's session, and the run at a
        # controlling terminal (/dev/tty opened and closed, never read).
        said["same_session"] = os.getsid(quiet.pid) == os.getsid(0)
        try:
            os.close(os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY))
        except OSError:
            said["terminal"] = False
        else:
            said["terminal"] = True
        say(said)
        (folder / "began").write_text(repr(time.time()))
        status = await quiet.wait()
        (folder / "ended").write_text(repr(time.time()))
        return 0 if status == 0 else 1
    program = sys.executable
    if way == "asks-quietly":
        # As OpenSSH's own ssh asks: a link named ssh to this Python, the one program the line gives ssh's remedies.
        program = str(folder / "ssh")
        os.symlink(os.path.realpath(sys.executable), program)
    argv = [program, "-I", "-c", ASKERS[way], str(folder / "asking")]
    asking = await children.start(
        ctx.job, argv, children.GROUP, dict(os.environ), DEVNULL, DEVNULL, DEVNULL, children.SSH
    )
    said["asks"] = asking.pid
    say(said)
    try:
        status = await asyncio.wait_for(asking.wait(), ASKING_LIMIT)
    except TimeoutError:
        asking.kill()
        status = "the limit"
    (folder / "asked").write_text(str(status))
    return 0 if status == 0 else 1


KEPT = []


def waits_for_the_stop(ctx):
    (folder / "waiting").write_text("waiting")
    ctx.stopping.wait(600)
    mark(folder / "stopping", repr(time.time()))
    MARKED.set()


async def stopping(ctx, said):
    # A call in a thread handed the run's stop, as the Proxmox client's follow is: when its wait returns.
    KEPT.append(asyncio.ensure_future(asyncio.to_thread(waits_for_the_stop, ctx)))
    while not (folder / "waiting").exists():
        await asyncio.sleep(0.02)
    say(said)
    if way == "stopping-ctrl-c":
        # The body goes on a while after the Ctrl-C, so that only the Ctrl-C's own setting is within a moment of it.
        await ctx.cancelled.wait()
        await asyncio.sleep(3)
        return 0
    if way == "stopping-sigterm":
        try:
            await asyncio.sleep(600)
        except asyncio.CancelledError:
            await asyncio.sleep(3)
            raise
    # The body returns with its call still waiting: the close is what stops it.
    (folder / "returned").write_text(repr(time.time()))
    return 0


async def thread_child(ctx, said):
    say(said)
    argv = [sys.executable, "-I", "-c", STARTED, str(folder / "started")]
    # The call's thread made while the run's thread holds the three signals off: born with that mask, which the call
    # clears before anything of it runs.
    held = signal.pthread_sigmask(signal.SIG_BLOCK, attached.TAKEN) if way == "thread-child-held" else None
    try:
        ended = await asyncio.to_thread(route._run, argv, 30, process_group=0)
    finally:
        if held is not None:
            signal.pthread_sigmask(signal.SIG_SETMASK, held)
    (folder / "ended").write_text(json.dumps(ended))
    return 0


async def suspended(ctx):
    # An asynchronous generator the body leaves suspended, closed at the run's close: its finally starts a program
    # from the run's thread, which says its mask, and then does not return.
    try:
        yield
    finally:
        subprocess.run([sys.executable, "-I", "-c", MASK, str(folder / "closed-mask")], check=True, timeout=30)
        # Read by the test as soon as it is there, while the run still closes.
        mark(folder / "closing-generator", repr(time.time()))
        await asyncio.sleep(600)


async def raising(ctx):
    # An asynchronous generator the body leaves suspended, whose finally, at the run's close, raises the body's own
    # KeyboardInterrupt or SystemExit (review/code/C46-D23.md 2), or cancels every task and then awaits, the close's own
    # wait among them (review/code/C48-C49.md 2), with a mark once it has begun.
    try:
        yield
    finally:
        mark(folder / "late", repr(time.time()))
        if way == "late-cancel":
            for task in asyncio.all_tasks():
                task.cancel()
            await asyncio.sleep(0)
        elif way in ("late-interrupt", "late-both"):
            raise KeyboardInterrupt
        else:
            raise SystemExit(0 if way == "late-exit-after-2" else 3)


async def leftover(ctx):
    # A task the body leaves behind, which at the loop's first turn once the close has set stopping, as the close's end
    # of the watch runs the loop, raises the body's own SystemExit(4), before the generator's KeyboardInterrupt at the
    # loop's close (review/code/C48-C49.md 3), or cancels every task, that end's wait among them (its 2).
    while not ctx.stopping.is_set():
        await asyncio.sleep(0)
    mark(folder / "leftover", repr(time.time()))
    if way == "late-both":
        raise SystemExit(4)
    for task in asyncio.all_tasks():
        task.cancel()
    await asyncio.sleep(0)


async def held_open(ctx):
    # An asynchronous generator the body leaves suspended, whose finally, at the run's close, waits while the file hold
    # is there, with a mark once it has begun.
    try:
        yield
    finally:
        mark(folder / "closing-generator", repr(time.time()))
        while (folder / "hold").exists():
            await asyncio.sleep(0.05)


async def swallows_and_holds(ctx, said):
    # A body that swallows its cancel, leaving a generator suspended for the close.
    generator = held_open(ctx)
    await generator.__anext__()
    KEPT.append(generator)
    say(said)
    while True:
        try:
            await asyncio.sleep(600)
        except asyncio.CancelledError:
            (folder / "swallowed").write_text("again")


async def closes(ctx, said):
    generator = raising(ctx) if way.startswith("late-") else suspended(ctx)
    await generator.__anext__()
    KEPT.append(generator)
    if way in ("late-cancel", "late-both"):
        KEPT.append(asyncio.ensure_future(leftover(ctx)))
    say(said)
    return 2 if way == "late-exit-after-2" else 0


def staged(ctx):
    # alpha begun and never ended by the body, beta ended by its own end: each machine's end the run emits, the
    # ladder's among them, written to the file ends as it is heard.
    def heard(event):
        if event.kind == "end" and event.machine is not None:
            with open(folder / "ends", "a") as ends:
                ends.write(json.dumps([event.machine, event.data.get("outcome"), event.text]) + "\n")

    ctx.job.listen(heard)
    ctx.emit("stage", "alpha", "provision")
    ctx.emit("stage", "beta", "provision")
    ctx.emit("end", "beta", "made", outcome="succeeded")


ENTERED = []


def stopping_entered(ctx):
    # The lock under the run's stopping event's Condition made a stand-in, and armed.
    ctx.stopping._cond = threading.Condition(Entered(threading.Lock()))
    ENTERED.append(ctx.stopping._cond._lock)
    ARMED.set()


async def entering(ctx):
    # Once the first Ctrl-C is taken, the way's lock is made a stand-in, armed and entered: the text log's, a write of
    # the record's short lock's, a section's, or the executor's guard as a call is handed to its thread. The stopping
    # event's is armed before, for the first Ctrl-C's stop to enter, or after, for the grace's end at once to.
    if way == "entry-stopping":
        stopping_entered(ctx)
    await ctx.cancelled.wait()
    if way == "entry-wake":
        stopping_entered(ctx)
    if way == "entry-log":
        log = textlog.of(ctx.job)
        log._lock = Entered(log._lock)
        ENTERED.append(log._lock)
    if way == "entry-short":
        key = os.path.realpath(locks._short_path(ctx.job.folder.parent.parent, ctx.job.record))
        locks._INSIDE[key] = Entered(locks._INSIDE.get(key) or threading.Lock())
        ENTERED.append(locks._INSIDE[key])
    if way == "entry-call":
        threads = asyncio.get_running_loop()._default_executor
        threads._guard = Entered(threads._guard)
        ENTERED.append(threads._guard)
    ARMED.set()
    if way in ("entry-log", "entry-short"):
        ctx.emit("waiting", None, "")
    if way == "entry-section":
        async with locks.section(ctx, "nextid-pve"):
            pass
    if way == "entry-call":
        await asyncio.to_thread(time.sleep, 0)
    await asyncio.sleep(600)


def left_held():
    # What the run left held once it has returned: a stand-in's lock, an in-process lock or entry, a descriptor
    # open on a short lock's file or a section's, or one still known as a lock's.
    left = [f"the stand-in {at}" for at, each in enumerate(ENTERED) if each.locked()]
    left += [f"the in-process lock of {name}" for name, each in locks._INSIDE.items() if each.locked()]
    left += [f"the entry of {name}" for name in locks._ENTERED]
    left += [f"the descriptor of {name}" for name in locks._IN_BLOCKS.values()]
    folder_of_locks = Path(jobs_dir).parent / "locks"
    files = {}
    for each in folder_of_locks.iterdir() if folder_of_locks.is_dir() else ():
        if each.name.startswith(("short-", "nextid-")):
            found = each.stat()
            files[(found.st_dev, found.st_ino)] = each.name
    for name in os.listdir("/dev/fd"):
        try:
            found = os.fstat(int(name))
        except (OSError, ValueError):
            continue
        if (found.st_dev, found.st_ino) in files:
            left.append(f"a descriptor open on {files[(found.st_dev, found.st_ino)]}")
    return left


async def body(ctx):
    said = {"job": ctx.job.id, "pid": os.getpid(), "directory": str(ctx.directory)}
    if way.startswith("prompt"):
        return await prompted(ctx, said)
    if way.startswith("outlive"):
        return await outlives(ctx, said)
    if way.startswith("asks"):
        return await asks(ctx, said)
    if way.startswith("stopping"):
        return await stopping(ctx, said)
    if way.startswith("thread-child"):
        return await thread_child(ctx, said)
    if way in ("close-generator", "late-interrupt", "late-exit", "late-exit-after-2", "late-cancel", "late-both"):
        return await closes(ctx, said)
    if way == "close-held":
        return await swallows_and_holds(ctx, said)
    if way == "stops-cancelled":
        # A stop a cancel recorded first, as `aw cancel` records one before it signals: kept over the Ctrl-C's.
        ctx.job.update(stop={"by": "cancel", "at": time.time()})
        say(said)
        await ctx.cancelled.wait()
        return 0
    if way == "ladder-callback":
        say(said)
        await ctx.cancelled.wait()
        return 0
    if way == "ladder-grace":
        # Past its Ctrl-C, left to the grace's end.
        say(said)
        await ctx.cancelled.wait()
        await asyncio.sleep(600)
    if way == "slow-close":
        # A call left in a thread, which blocks no signal, so the kernel hands it what the run's thread holds off.
        KEPT.append(asyncio.ensure_future(asyncio.to_thread(blocked)))
        while not (folder / "calling").exists():
            await asyncio.sleep(0.02)
        say(said)
        await ctx.cancelled.wait()
        return 0
    if way in ("unendable", "signal-in-import"):
        say(said)
        await asyncio.to_thread(blocked)
    if way == "after-ansible":
        # An Ansible child that finishes its task at the Ctrl-C, beside an ssh step that would wait out the grace.
        started = []
        for name, code, own, kind in (
            ("finishes", FINISHES, children.SESSION, children.ANSIBLE),
            ("step", IGNORES, children.GROUP, children.SSH),
        ):
            argv = [sys.executable, "-I", "-c", code, str(folder / name)]
            process = await children.start(ctx.job, argv, own, dict(os.environ), DEVNULL, PIPE, DEVNULL, kind)
            await asyncio.wait_for(process.stdout.readline(), 60)
            said[name] = process.pid
            started.append(process)
        say(said)
        await asyncio.gather(*(process.wait() for process in started))
        return 130 if ctx.cancelled.is_set() else 0
    if way == "lost-lock":
        # A run lock lost while an Ansible child's task is under way (card L20e): the run stops itself, as a Ctrl-C.
        argv = [sys.executable, "-I", "-c", FINISHES, str(folder / "finishes")]
        process = await children.start(ctx.job, argv, children.SESSION, dict(os.environ), DEVNULL, PIPE, DEVNULL,
                                       children.ANSIBLE)  # fmt: skip
        await asyncio.wait_for(process.stdout.readline(), 60)
        said["finishes"] = process.pid
        say(said)
        ctx.stop("the run lock on alpha was lost: its session ended")
        ctx.stop("a second stop takes nothing")
        await process.wait()
        return 0
    for name, code in (("ends", ENDS), ("ignores", IGNORES)):
        said[name] = await ready(ctx, code, name)
    process = await stand_in(ctx, holds, "holds", DEVNULL)
    pids = folder / "holds"
    while len(pids.read_text().split() if pids.is_file() else ()) != 2:
        await asyncio.sleep(0.05)
    said["holds"], said["grandchild"] = process.pid, int(pids.read_text().split()[1])
    if way != "shield-ansible":
        said["records"] = await ready(ctx, RECORDS, "records")
    if quiet:
        settings = termios.tcgetattr(0)
        settings[3] &= ~termios.ECHO
        termios.tcsetattr(0, termios.TCSANOW, settings)
    if way == "handlers":
        said["taken"] = sorted(
            int(each)
            for each in signal.valid_signals()
            if isinstance(getattr(signal.getsignal(each), "__self__", None), attached._Ladder)
        )
        said["unraisable"] = getattr(sys.unraisablehook, "__qualname__", "")
        say(said)
        return 0
    if way in ("thread", "thread-error", "slow-table"):
        said["daemon"], said["blocked"] = await asyncio.to_thread(probe)
    if way == "shield":
        async with ctx.shield("the deletion already sent"):
            say(said)
            await asyncio.sleep(6 * float(grace))
            (folder / "shielded").write_text("finished")
        try:
            async with ctx.shield("another deletion"):
                (folder / "another").write_text("begun")
        except asyncio.CancelledError:
            (folder / "another").write_text("not begun")
            raise
        await asyncio.sleep(600)
    if way == "shield-ansible":
        async with ctx.shield("the deletion already sent"):
            said["records"] = await ready(ctx, RECORDS, "records")
            # Held until the test removes the file: the test decides when the phase ends, never a sleep.
            (folder / "shield").write_text("held until the test removes it")
            say(said)
            while (folder / "shield").exists():
                await asyncio.sleep(0.02)
            (folder / "shielded").write_text(repr(time.time()))
        return 0
    if way in ("stuck", "staged"):
        staged(ctx)
    say(said)
    if way.startswith("entry"):
        return await entering(ctx)
    if way == "error":
        raise RuntimeError("the body's own error")
    if way == "keyboard":
        raise KeyboardInterrupt
    if way == "exit4":
        raise SystemExit(4)
    if way == "cancel":
        raise asyncio.CancelledError
    if way.startswith("declined"):
        # The person's answer, said by the body: exit 1 as destroy's no, or 0 where the body went on.
        ctx.decline("the person said no")
        return int(way[len("declined"):])
    if way == "unwritable":
        os.chmod(ctx.job.folder, 0o500)
        return 0
    if way == "callback":
        asyncio.get_running_loop().call_soon(lambda: 1 / 0)
        await asyncio.sleep(0.5)
        return 0
    if way == "stops":
        await ctx.cancelled.wait()
        (folder / "stopped").write_text("saw the stop")
        return 0
    if way == "done":
        ctx.done(0)
        (folder / "said-done").write_text("the work is done")
        await ctx.cancelled.wait()
        return 2
    if way == "stuck":
        # The loop held by the body once it has seen the stop, through the second Ctrl-C's end and for a while after.
        await ctx.cancelled.wait()
        (folder / "stuck").write_text("holding the loop")
        try:
            time.sleep(30)
        except KeyboardInterrupt:
            (folder / "abandoned").write_text(repr(time.time()))
            time.sleep(8)
        return 0
    if way == "swallows":
        while True:
            try:
                await asyncio.sleep(600)
            except asyncio.CancelledError:
                (folder / "swallowed").write_text("again")
    if way in ("thread", "slow-table"):
        await asyncio.to_thread(blocked)
    if way == "own-pool":
        # A pool of the body's own, whose thread Python waits for at its exit: only the ladder's end at once ends it.
        await asyncio.get_running_loop().run_in_executor(concurrent.futures.ThreadPoolExecutor(1), blocked)
    if way == "thread-error":
        calling = asyncio.ensure_future(asyncio.to_thread(blocked))
        while not (folder / "calling").exists():
            await asyncio.sleep(0.05)
        raise RuntimeError("the body's own error")
    if way.isdigit():
        return int(way)
    await asyncio.sleep(600)


draft = runs.Draft(
    Path(jobs_dir),
    "deploy",
    "aw deploy alpha",
    "pve",
    ["alpha"],
    {"kind": "terminal"},
    True,
    values={"names": ["alpha"]},
    lock_machines=[("pve", "alpha")],
    logs=textlog.Logs(folder / "logs") if way == "entry-log" else None,
)
status = runs.run(draft, body)
if way.startswith("entry"):
    print(json.dumps({"held": left_held()}), flush=True)
print(json.dumps({"returned": status, "hook": sys.unraisablehook is sys.__unraisablehook__}), flush=True)
sys.exit(status)
"""

# At a pseudo-terminal: the run as a child in the terminal's foreground group, and once it has ended, whether the
# terminal echoes and how the run ended, as one line of JSON. A Ctrl-C typed reaches both: this one takes it with a
# handler that does nothing, never SIG_IGN, which the run would inherit.
WATCHES = r"""
import json, select, signal, subprocess, sys, termios
signal.signal(signal.SIGINT, lambda *_: None)
run = subprocess.Popen(sys.argv[1:])
status = run.wait()
print(json.dumps({"echo": bool(termios.tcgetattr(0)[3] & termios.ECHO), "status": status}), flush=True)
print(json.dumps({"left typed": bool(select.select([0], [], [], 0)[0])}), flush=True)
"""
REPORT = re.compile(rb'\{"job": "[0-9a-f]{16}"[^}]*\}')
# What the run's process says once runs.run has returned: its status, and whether Python's own unraisable hook is back.
RETURNED = re.compile(rb'\{"returned": -?\d+, "hook": (?:true|false)\}')
WATCHED = re.compile(rb'\{"echo": (true|false), "status": (-?\d+)\}')
# What a run whose lock's entry ran the ladder's handler left held once it returned (the entry ways).
LEFT_HELD = re.compile(rb'\{"held": \[[^\]]*\]\}')
STOPPING = b"aw: stopping"
# How long what a run started may take to be gone once the run has ended: a kill's own end, and its reaping.
GONE = 3
# The ladder's settle in every run of RUN, which the tests' bounds read: short, as the grace is given (A45); the
# product's own is attached.SETTLE.
SETTLE = 2
# How far apart a closed window's two hangups come, the kernel's and the shell's (X37, section 5 item 3).
HANGUPS_APART = 0.008


class Way(NamedTuple):
    """One way out of a run: the body's way, the signals sent (each once the run took the one before), the grace, and
    what it leaves: the record's outcome, its exit status and why, the process's status (negative: its death by that
    signal), and the signals the recorder got, by name."""

    body: str
    sent: tuple[int, ...]
    grace: float
    outcome: str
    exit: int
    why: str
    status: int
    recorded: frozenset[str] = frozenset()


UNHANDLED = "an error the run did not handle: RuntimeError: the body's own error"
INT, TERM, HUP = frozenset({"SIGINT"}), frozenset({"SIGTERM"}), frozenset({"SIGHUP"})
# Every way out of a run but SIGKILL.
WAYS = {
    "Ctrl-C once": Way("waits", (signal.SIGINT,), 2, "cancelled", 130, "Ctrl-C", 130, INT),
    "Ctrl-C once the work is done": Way("done", (signal.SIGINT,), 2, "succeeded", 0, "done", 0, INT),
    "SIGHUP once the work is done": Way("done", (signal.SIGHUP,), 60, "succeeded", 0, "done", -signal.SIGHUP, HUP),
    "Ctrl-C twice": Way("waits", (signal.SIGINT, signal.SIGINT), 60, "cancelled", 130, "Ctrl-C twice", 130, INT),
    "SIGHUP": Way("waits", (signal.SIGHUP,), 60, "cancelled", 129, "SIGHUP", -signal.SIGHUP, HUP),
    # A closed window: the kernel's hangup and the shell's, 8 ms apart, as zsh passes its own on (X37); bash 3.2 sends
    # the one above.
    "SIGHUP twice": Way("waits", (signal.SIGHUP, signal.SIGHUP), 60, "cancelled", 129, "SIGHUP", -signal.SIGHUP, HUP),
    "SIGTERM": Way("waits", (signal.SIGTERM,), 60, "cancelled", 143, "SIGTERM", -signal.SIGTERM, TERM),
    # A Ctrl-\ is taken as a SIGTERM is: the tree ended with SIGTERM, never SIGQUIT, whose default writes a core.
    "SIGQUIT": Way("waits", (signal.SIGQUIT,), 60, "cancelled", 131, "SIGQUIT", -signal.SIGQUIT, TERM),
    # Each end at once that raises, out of a loop its raise left marked running, its own close skipped (C45).
    "Ctrl-C twice, the loop left running": Way(
        "uncleaned", (signal.SIGINT, signal.SIGINT), 60, "cancelled", 130, "Ctrl-C twice", 130, INT
    ),
    "SIGHUP, the loop left running": Way(
        "uncleaned", (signal.SIGHUP,), 60, "cancelled", 129, "SIGHUP", -signal.SIGHUP, HUP
    ),
    "SIGTERM, the loop left running": Way(
        "uncleaned", (signal.SIGTERM,), 60, "cancelled", 143, "SIGTERM", -signal.SIGTERM, TERM
    ),
    "SIGQUIT, the loop left running": Way(
        "uncleaned", (signal.SIGQUIT,), 60, "cancelled", 131, "SIGQUIT", -signal.SIGQUIT, TERM
    ),
    "an error": Way("error", (), 60, "failed", 1, UNHANDLED, 1),
    "returns 0": Way("0", (), 60, "succeeded", 0, "done", 0),
    "returns 3": Way("3", (), 60, "failed", 3, "exit 3", 3),
    # A body that fails with exit 1 is failed: an exit status alone never makes a run declined (C38).
    "returns 1": Way("1", (), 60, "failed", 1, "exit 1", 1),
    # One that said the person's answer ended it, and returned 1, is declined, its why the body's (C38); one that said
    # it and went on to return 0 succeeded.
    "declined": Way("declined1", (), 60, "declined", 1, "the person said no", 1),
    "declined, then 0": Way("declined0", (), 60, "succeeded", 0, "done", 0),
    "returns 130": Way("130", (), 60, "cancelled", 130, "Ctrl-C", 130),
    "a KeyboardInterrupt of the body's own": Way("keyboard", (), 60, "cancelled", 130, "Ctrl-C", 130),
    "a SystemExit of the body's own": Way("exit4", (), 60, "failed", 4, "exit 4", 4),
    "a CancelledError of the body's own": Way("cancel", (), 60, "failed", 1, "the run's work ended unfinished", 1),
    "Ctrl-C once, the body in a thread": Way("thread", (signal.SIGINT,), 2, "cancelled", 130, "Ctrl-C", 130, INT),
    "Ctrl-C twice, the body in a thread": Way(
        "thread", (signal.SIGINT, signal.SIGINT), 60, "cancelled", 130, "Ctrl-C twice", 130, INT
    ),
    "an error, a thread in a call": Way("thread-error", (), 60, "failed", 1, UNHANDLED, 1),
    "Ctrl-C twice, a call on a pool of the body's own": Way(
        "own-pool", (signal.SIGINT, signal.SIGINT), 60, "cancelled", 130, "Ctrl-C twice", 130, INT
    ),
}


@pytest.fixture
def jobs_dir(home: Path) -> Path:
    """The jobs folder of the test's own fleet home, as fleet/paths.py names it."""
    return paths.jobs_dir(paths.home(REPO))


def _ended(pid: int) -> bool:
    """Whether pid has ended: no such process, or one dead whose parent has not reaped it yet."""
    found = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return not found or found.startswith("Z")


def _tree(said: dict) -> list[int]:
    """What the run's body started, its grandchild among it."""
    return [said[name] for name in ("ends", "ignores", "holds", "grandchild", "records") if name in said]


def _report(out: Path) -> dict | None:
    """What the run said it started, once it has said it."""
    found = REPORT.search(out.read_bytes()) if out.is_file() else None
    return json.loads(found.group(0)) if found else None


def _returned(out: Path) -> dict | None:
    """What the run's process said once runs.run returned, where it did."""
    found = RETURNED.search(out.read_bytes()) if out.is_file() else None
    return json.loads(found.group(0)) if found else None


def _argv(folder: Path, jobs_dir: Path, way: str, grace: float, quiet: bool = False, settle: int = SETTLE) -> list[str]:
    given = [str(LIB), str(jobs_dir), way, str(grace), str(folder), "1" * quiet, HOLDS, str(settle)]
    return [sys.executable, "-I", "-c", RUN, *given]


def _env(home: Path, folder: Path, first_on_path: tuple[Path, ...] = ()) -> dict[str, str]:
    """The run's environment, its per-user temporary directory a folder of the test's own, and first_on_path's folders,
    each of the test's own, first on its PATH."""
    temporary = folder / "tmp"
    temporary.mkdir(exist_ok=True)
    return environment(home, {"TMPDIR": str(temporary)}, first_on_path)


def _signals(folder: Path) -> list[tuple[str, float]]:
    """Each signal the recorder got, by name, with when, in order."""
    found = folder / "records"
    lines = harness._lines(found)
    return [(name, float(at)) for name, at in (line.split() for line in lines if line)]


def _running(folder: Path) -> list[int]:
    """What the run started that still runs: every process that names the test's folder, and the grandchild."""
    found = [pid for pid in _by_argv(str(folder)) if not _ended(pid)]
    holds = folder / "holds"
    if holds.is_file() and len(holds.read_text().split()) == 2:
        grandchild = int(holds.read_text().split()[1])
        command = subprocess.run(["ps", "-o", "command=", "-p", str(grandchild)], capture_output=True, text=True)
        if "time.sleep(120)" in command.stdout and not _ended(grandchild):
            found.append(grandchild)
    return found


def _left(folder: Path) -> list[int]:
    """What a run that has ended left running, once GONE seconds have let what it ended be gone."""
    deadline = time.monotonic() + GONE
    while (found := _running(folder)) and time.monotonic() < deadline:
        time.sleep(0.1)
    return found


def _end_left(folder: Path) -> None:
    """Whatever a run left, ended: every process that names the test's folder, and the grandchild."""
    for pid in _running(folder):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, signal.SIGKILL)


def _ignoring_hangups() -> None:
    """In the run, before it starts: the interrupts at their defaults, then SIGHUP ignored, as nohup leaves it."""
    harness._default_signals()
    signal.signal(signal.SIGHUP, signal.SIG_IGN)


@contextlib.contextmanager
def _run(
    home: Path,
    folder: Path,
    jobs_dir: Path,
    way: str,
    grace: float,
    preexec: Callable[[], None] = harness._default_signals,
    settle: int = SETTLE,
) -> Iterator[tuple[subprocess.Popen, dict]]:
    """A run in a child process, its standard output and error in the test's folder, and what it said it started.
    Where the run has ended by the block's end, nothing it started may still run: that is read before anything of the
    test's own ends what is left, and fails the test. Where it still runs, or the block failed, it is ended whole, and
    anything it left ended."""
    with open(folder / "out", "wb") as stdout, open(folder / "err", "wb") as stderr:
        process = subprocess.Popen(
            _argv(folder, jobs_dir, way, grace, settle=settle),
            stdin=subprocess.DEVNULL,
            stdout=stdout,
            stderr=stderr,
            env=_env(home, folder),
            preexec_fn=preexec,  # only signal, safe beside xdist's thread
        )
    try:
        _until(lambda: _report(folder / "out") is not None or process.poll() is not None, "the run's report", 60)
        said = _report(folder / "out")
        if said is None:
            pytest.fail(f"the run said nothing it started:\n{(folder / 'err').read_text()}")
        yield process, said
    except BaseException:
        if process.poll() is None:
            harness._end(process)
        _end_left(folder)
        raise
    if process.poll() is None:
        harness._end(process)
        _end_left(folder)
        return
    left = _left(folder)
    _end_left(folder)
    assert left == [], f"the run left {left} running:\n{(folder / 'err').read_text()}"


def _send(process: subprocess.Popen, sent: tuple[int, ...], err: Path) -> None:
    """Each signal to the run, the next once the run has taken the one before: a second Ctrl-C once it says it is
    stopping, a second hangup HANGUPS_APART after the first, as a closed window sends it. Each lands while the run waits
    and nothing forks."""
    for at, signum in enumerate(sent):
        if at and sent[at - 1] == signal.SIGINT:
            _until(lambda: STOPPING in err.read_bytes(), "the run's first Ctrl-C taken")
        elif at:
            time.sleep(HANGUPS_APART)
        os.kill(process.pid, signum)


def _record(jobs_dir: Path, said: dict) -> dict:
    job = jobs.find(jobs_dir, said["job"])
    assert job is not None, said
    return job.read()


def _ended_as(jobs_dir: Path, said: dict) -> tuple[str, int, str]:
    record = _record(jobs_dir, said)
    return record["outcome"], record["exit"], record["why"]


# ---------------------------------------------------------------- every way out ----


# The ways a process of its own walks: each a signal ends, and one that ends by itself, so that settle, which signals
# all under the process, and the run folder's removal are held where no signal comes.
IN_A_PROCESS = [way for way, given in WAYS.items() if given.sent] + ["an error"]


@pytest.mark.parametrize("way", IN_A_PROCESS)
def test_every_way_out_of_a_run_but_sigkill_writes_its_exit_record_and_leaves_nothing_running(
    way, home, jobs_dir, tmp_path
) -> None:
    given = WAYS[way]
    with _run(home, tmp_path, jobs_dir, given.body, given.grace) as (process, said):
        if given.sent:
            # A body that waits holds all of it until the signals come; one that returns or raises may have ended.
            assert all(not _ended(pid) for pid in _tree(said)), said
        if given.body == "done":
            # A signal before the body's ctx.done(0) cancels the run, as it should: send it once the work is done.
            _until((tmp_path / "said-done").is_file, "the body's ctx.done(0)")
        _send(process, given.sent, tmp_path / "err")
        process.wait(timeout=90)
    assert process.returncode == given.status, (tmp_path / "err").read_text()
    assert _ended_as(jobs_dir, said) == (given.outcome, given.exit, given.why)
    job = jobs.find(jobs_dir, said["job"])
    assert job is not None and jobs.state(job) == given.outcome
    assert not Path(said["directory"]).exists()
    said_on_err = (tmp_path / "err").read_bytes()
    assert (STOPPING in said_on_err) is (signal.SIGINT in given.sent)
    # A hangup and a kill reach each child as themselves, from the handler, a quit as a kill; a Ctrl-C as SIGINT; any
    # other end only as the SIGKILL nothing records.
    assert {name for name, _ in _signals(tmp_path)} == given.recorded


def _ends_by_itself(way: str, release: threading.Event) -> attached.Body:
    """The body of a way that no signal ends, as RUN's: it returns, raises or declines at once; release lets a call
    it left in a thread end."""

    async def body(ctx: attached.Context) -> int | None:
        if way == "error":
            raise RuntimeError("the body's own error")
        if way == "keyboard":
            raise KeyboardInterrupt
        if way == "exit4":
            raise SystemExit(4)
        if way == "cancel":
            raise asyncio.CancelledError
        if way.startswith("declined"):
            ctx.decline("the person said no")
            return int(way[len("declined") :])
        if way == "thread-error":
            # A call still in a thread of the run's as the body raises, which the run neither waits for nor joins.
            started = threading.Event()
            asyncio.ensure_future(asyncio.to_thread(lambda: (started.set(), release.wait())))
            while not started.is_set():
                await asyncio.sleep(0.01)
            raise RuntimeError("the body's own error")
        return int(way)

    return body


@pytest.mark.parametrize("way", [way for way, given in WAYS.items() if not given.sent])
def test_every_way_a_run_ends_by_itself_is_recorded_as_its_outcome_status_and_why(way, jobs_dir) -> None:
    # The ladder's own steps from the body to the record, as run() takes them, in this process: how a body ends by
    # itself is the record's end, its exit and its why, and an error it did not handle is raised again. A signal's
    # ways, and what each leaves running, are the test above's: settle, which signals all under the process, is not
    # taken here, where the process is pytest's.
    given = WAYS[way]
    release = threading.Event()
    job = jobs.create(jobs_dir, "deploy", "deploy alpha", "pve", ["alpha"], {"kind": "terminal"}, True)
    try:
        ladder = attached._Ladder(job)
        try:
            ladder.task = ladder.loop.create_task(ladder._body(_ends_by_itself(given.body, release)))
            ladder._drive(ladder.until_done)
            ladder.ctx.stopping.set()
            ladder._closed(ladder._unwatch)
            ladder._closed(ladder._close_loop)
            outcome, status, why, error = ladder.outcome()
            ladder._end(outcome, status, why)
        finally:
            release.set()
            if not ladder.loop.is_closed():
                ladder.loop.close()
            rundir.remove(job)
        record = job.read()
        assert (record["outcome"], record["exit"], record["why"]) == (given.outcome, given.exit, given.why)
        assert (outcome, status) == (given.outcome, given.exit)
        assert isinstance(error, RuntimeError) if given.why == UNHANDLED else error is None, error
    finally:
        jobs.drop(job)


def test_the_ladder_takes_exactly_the_signals_the_ways_walk_and_the_ways_walk_every_outcome(
    home, jobs_dir, tmp_path
) -> None:
    # The handlers as a running body finds them, whatever TAKEN says: one the ladder takes that no way walks fails here.
    with _run(home, tmp_path, jobs_dir, "handlers", 60) as (process, said):
        process.wait(timeout=60)
    assert process.returncode == 0
    assert set(said["taken"]) == {signum for given in WAYS.values() for signum in given.sent}
    assert {given.outcome for given in WAYS.values()} == set(jobs.OUTCOMES)
    # Python's report of an end it dropped is the ladder's while it runs, and Python's own once runs.run has returned.
    assert said["unraisable"] == attached._dropping.__qualname__ + ".<locals>.hook"
    assert _returned(tmp_path / "out") == {"returned": 0, "hook": True}


def test_a_record_that_cannot_be_written_is_said_and_the_job_reads_lost(home, jobs_dir, tmp_path) -> None:
    try:
        with _run(home, tmp_path, jobs_dir, "unwritable", 60) as (process, said):
            process.wait(timeout=60)
        assert process.returncode == 0
        assert (
            f"aw: the end of the run could not be written into job {said['job']}'s record"
            in (tmp_path / "err").read_text()
        )
        job = jobs.find(jobs_dir, said["job"])
        assert job is not None and jobs.state(job) == "lost"
    finally:
        for folder in Path(jobs_dir).iterdir() if Path(jobs_dir).is_dir() else ():
            os.chmod(folder, 0o700)


def test_sigkill_writes_no_exit_record_and_the_job_reads_lost(home, jobs_dir, tmp_path) -> None:
    with _run(home, tmp_path, jobs_dir, "waits", 60) as (process, said):
        remembered = proc.snapshot(process.pid)
        try:
            os.kill(process.pid, signal.SIGKILL)
            process.wait(timeout=60)
            assert process.returncode == -signal.SIGKILL
            record = _record(jobs_dir, said)
            assert record.get("outcome") is None and record.get("exit") is None
            job = jobs.find(jobs_dir, said["job"])
            assert job is not None and jobs.state(job) == "lost"
            # What it started is left, for the next command to find: X39's question (card C5); and so is its
            # directory, which no other process's rundir.remove takes (review/code/C3.md 1).
            assert not _ended(said["ignores"])
            assert Path(said["directory"]).is_dir()
            with pytest.raises(RuntimeError, match="not this process's"):
                rundir.remove(job)
            assert Path(said["directory"]).is_dir()
        finally:
            proc.end_left(remembered)
            shutil.rmtree(said["directory"], ignore_errors=True)


# ---------------------------------------------------------------- Ctrl-C ----


def test_ctrl_c_once_lets_the_body_stop_and_gives_what_ignores_it_the_grace(home, jobs_dir, tmp_path) -> None:
    grace = 6
    with _run(home, tmp_path, jobs_dir, "stops", grace) as (process, said):
        sent = time.monotonic()
        os.kill(process.pid, signal.SIGINT)
        # The body saw the stop and returned; the child that ends on SIGINT ended, and the child of HOLDS's shape.
        _until(lambda: (tmp_path / "stopped").is_file(), "the body's stop")
        _until(lambda: _ended(said["ends"]) and _ended(said["holds"]), "the children that end on SIGINT gone")
        # The stop is recorded: whoever reads the job through the grace reads it cancelling.
        job = jobs.find(jobs_dir, said["job"])
        assert job is not None and jobs.state(job) == "cancelling"
        stop = job.read()["stop"]
        assert stop["by"] == attached.BY_TERMINAL and isinstance(stop["at"], float), stop
        # What ignores SIGINT, and what left the group, live until the grace's end, and then no longer.
        time.sleep(1)
        assert time.monotonic() - sent < grace
        assert not _ended(said["ignores"]) and not _ended(said["grandchild"])
        process.wait(timeout=60)
        assert time.monotonic() - sent >= grace
    assert process.returncode == 130
    assert _ended_as(jobs_dir, said) == ("cancelled", 130, "Ctrl-C")
    err = (tmp_path / "err").read_text()
    assert "aw: stopping: what the run started has 6.0 s to end" in err, err
    # The task in flight on a machine is not ended by a stop here, and the line says it may finish there (X37).
    assert "a step under way on a machine may still finish there" in err, err


def test_ctrl_c_once_ends_the_rest_of_the_tree_soon_after_its_last_ansible_child(home, jobs_dir, tmp_path) -> None:
    """X37: the grace is Ansible's, to finish its task; an ssh step or a forward holds nothing a graceful end would
    save, so once no Ansible child lives the rest of the tree is ended, never held to the whole grace. Soon is under the
    product's SETTLE: a loaded macOS runner took 1.02 s and 1.15 s to the run's end (A54), and a tree held a SETTLE or
    the grace fails."""
    with _run(home, tmp_path, jobs_dir, "after-ansible", attached.STOP_GRACE) as (process, said):
        os.kill(process.pid, signal.SIGINT)
        _until(lambda: STOPPING in (tmp_path / "err").read_bytes(), "the run's first Ctrl-C taken")
        time.sleep(1)
        # The Ansible child still finishes its task: the ssh step is not ended before it.
        assert not (tmp_path / "finishes.ended").exists()
        assert not _ended(said["step"])
        process.wait(timeout=attached.STOP_GRACE / 2)
    finished = float((tmp_path / "finishes.ended").read_text())
    record = _record(jobs_dir, said)
    assert (record["outcome"], record["exit"], record["why"]) == ("cancelled", 130, "Ctrl-C")
    assert record["ended"] - finished < 3 < attached.SETTLE, (record["ended"], finished)
    assert process.returncode == 130


def test_a_kill_stops_then_kills_and_a_sigterm_end_remembers_first(jobs_dir, monkeypatch) -> None:
    """A54 and A55: an end's time is its reads of ps, slow on a loaded macOS runner. An end with SIGKILL remembers
    nothing, since nothing it signals lives on for a later end to find: it stops the tree, reads again for what was
    forked meanwhile, then kills (proc.py). The job's mark finds a worker whose parent has gone (runs/children.py's
    MARKER), its environments read once an end: from /proc beside the table, or in the table's own ps (macOS). An end
    with a signal the tree may outlive remembers it first, and stops nothing."""
    child, orphan = 2**22 + 1, 2**22 + 2
    table = {child: (os.getpid(), "a start", child), orphan: (1, "a start", orphan)}
    reads: list[str] = []
    marks: list[tuple[str, ...]] = []
    sent: list[tuple[list[int], int]] = []
    monkeypatch.setattr(proc, "_table", lambda: reads.append("ps") or dict(table))
    monkeypatch.setattr(proc, "_carrying", lambda *mark: marks.append(mark) or [orphan])

    def shown(mark: str) -> tuple[dict[int, tuple[int, str, int]], list[int]]:
        reads.append("ps")
        marks.append(tuple(mark.split("=", 1)))
        return dict(table), [orphan]

    monkeypatch.setattr(proc, "_shown_table", shown)
    monkeypatch.setattr(proc, "_signal", lambda pids, _groups, signum, *_: sent.append((list(pids), signum)))
    job = jobs.create(jobs_dir, "deploy", "deploy alpha", "pve", ["alpha"], {"kind": "terminal"}, True)
    try:
        ladder = attached._Ladder(job)
        try:
            ladder.end_tree(signal.SIGKILL)
            assert (len(reads), marks) == (2, [(children.MARKER, job.id)]), (reads, marks)
            assert sent == [([child, orphan], signal.SIGSTOP), ([child, orphan], signal.SIGKILL)], sent
            reads.clear()
            sent.clear()
            ladder.end_tree(signal.SIGTERM)
            assert len(reads) == 2 and sent == [([child, orphan], signal.SIGTERM)], (reads, sent)
        finally:
            ladder.loop.close()
            rundir.remove(job)
    finally:
        jobs.drop(job)


def test_the_close_gives_a_call_a_poll_to_end() -> None:
    """review/code/A55-386.md M1: a call the end at once's handler began just before the run's close is waited for up
    to POLL, as it ends on a computer not loaded, before the close ends the process at once (_end_now): woken by the
    call's end, never the whole wait."""
    threads = attached._Threads()
    go = threading.Event()
    threads.submit(go.wait, 30)
    assert threads.calling(0.01) == 1
    started = time.monotonic()
    go.set()
    assert threads.calling(5) == 0
    assert time.monotonic() - started < 1


def test_a_stop_already_recorded_is_kept_over_the_ctrl_c_s(home, jobs_dir, tmp_path) -> None:
    # A cancel records its stop before it signals the run (cards C13 and C14): the Ctrl-C's stop never writes over it
    # (review/code/C22.md 3), and the why is the cancel's (review 310).
    with _run(home, tmp_path, jobs_dir, "stops-cancelled", 60) as (process, said):
        stop = _record(jobs_dir, said)["stop"]
        assert stop["by"] == "cancel", stop
        os.kill(process.pid, signal.SIGINT)
        process.wait(timeout=60)
    assert process.returncode == 130
    record = _record(jobs_dir, said)
    assert record["stop"] == stop and record["outcome"] == "cancelled", record
    assert re.fullmatch(r"stopped by \S*aw cancel", record["why"]), record


def test_ctrl_c_twice_ends_the_tree_at_once(home, jobs_dir, tmp_path) -> None:
    with _run(home, tmp_path, jobs_dir, "waits", 60) as (process, said):
        _send(process, (signal.SIGINT,), tmp_path / "err")
        _until(lambda: STOPPING in (tmp_path / "err").read_bytes(), "the first Ctrl-C taken")
        assert not _ended(said["ignores"])
        second = time.monotonic()
        os.kill(process.pid, signal.SIGINT)
        process.wait(timeout=60)
        # Long before the grace's 60 s.
        assert time.monotonic() - second < 30
    assert process.returncode == 130


def test_ctrl_c_twice_ends_the_tree_from_the_handler_itself_while_the_loop_is_held(home, jobs_dir, tmp_path) -> None:
    with _run(home, tmp_path, jobs_dir, "stuck", 60) as (process, said):
        os.kill(process.pid, signal.SIGINT)
        _until(lambda: (tmp_path / "stuck").is_file(), "the body holding the loop after the first Ctrl-C")
        os.kill(process.pid, signal.SIGINT)
        _until(lambda: (tmp_path / "abandoned").is_file(), "the second Ctrl-C's end raised where the body was")
        # The body holds the loop for seconds more, so nothing but the handler can have ended the tree by now.
        _until(lambda: all(_ended(pid) for pid in _tree(said)), "the tree ended from the handler", timeout=3)
        assert process.poll() is None
        process.wait(timeout=60)
    assert process.returncode == 130
    assert _ended_as(jobs_dir, said) == ("cancelled", 130, "Ctrl-C twice")
    _hold_unended(jobs_dir, tmp_path, said)


def _hold_unended(jobs_dir: Path, folder: Path, said: dict) -> None:
    """The body's machines at an end at once that no handler of theirs saw (card G31, review 83's finding 2): alpha,
    begun and never ended, is ended `cancelled` at the stage it reached by the ladder; beta keeps its own end, never
    given a second, as every end heard says."""
    heard = harness._json_lines(folder / "ends")
    assert heard == [["beta", "succeeded", "made"], ["alpha", "cancelled", attached.UNENDED]], heard
    assert _record(jobs_dir, said)["machine_outcomes"] == {
        "alpha": {"outcome": "cancelled", "stage": "provision", "why": attached.UNENDED},
        "beta": {"outcome": "succeeded", "stage": "provision", "why": "made"},
    }


def test_a_sigterm_ends_each_machine_begun_and_unended_stopped_at_its_stage(home, jobs_dir, tmp_path) -> None:
    with _run(home, tmp_path, jobs_dir, "staged", 60) as (process, said):
        os.kill(process.pid, signal.SIGTERM)
        process.wait(timeout=60)
    assert process.returncode == -signal.SIGTERM
    assert _ended_as(jobs_dir, said) == ("cancelled", 143, "SIGTERM")
    _hold_unended(jobs_dir, tmp_path, said)


def test_a_sigterm_after_a_ctrl_c_whose_body_has_returned_ends_the_run_as_that_signal_within_settle(
    home, jobs_dir, tmp_path
) -> None:
    grace = 20
    with _run(home, tmp_path, jobs_dir, "stops", grace) as (process, said):
        os.kill(process.pid, signal.SIGINT)
        _until(lambda: (tmp_path / "stopped").is_file(), "the body's stop")
        time.sleep(0.5)
        sent = time.monotonic()
        os.kill(process.pid, signal.SIGTERM)
        process.wait(timeout=60)
        took = time.monotonic() - sent
    # The recorder, which ends on neither, was killed SETTLE seconds after the SIGTERM, not at the Ctrl-C's grace.
    assert took < SETTLE + 2 < grace, took
    assert process.returncode == -signal.SIGTERM
    assert _ended_as(jobs_dir, said) == ("cancelled", 143, "SIGTERM")
    assert {name for name, _ in _signals(tmp_path)} == {"SIGINT", "SIGTERM"}


def test_a_shielded_phase_finishes_before_the_stop_and_none_begins_after_it(home, jobs_dir, tmp_path) -> None:
    grace = 1
    with _run(home, tmp_path, jobs_dir, "shield", grace) as (process, said):
        sent = time.monotonic()
        os.kill(process.pid, signal.SIGINT)
        finishing = b"aw: stopping once the deletion already sent is finished"
        _until(lambda: finishing in (tmp_path / "err").read_bytes(), "the run's line that the phase finishes first")
        # Past the grace, inside the shield: nothing of the tree is ended while the phase runs.
        time.sleep(max(0.0, sent + 2 * grace - time.monotonic()))
        assert not (tmp_path / "shielded").exists()
        assert not _ended(said["ignores"]) and not _ended(said["grandchild"])
        process.wait(timeout=60)
    assert (tmp_path / "shielded").read_text() == "finished"
    assert (tmp_path / "another").read_text() == "not begun"
    assert process.returncode == 130
    assert _ended_as(jobs_dir, said) == ("cancelled", 130, "Ctrl-C")


def test_an_ansible_child_started_inside_a_shield_has_the_ctrl_c_s_sigint_once_the_shield_is_done(
    home, jobs_dir, tmp_path
) -> None:
    # The phase lasts until the test removes its file, so nothing here races a sleep (review/code/C22.md 7); the grace
    # only has to outlast the checks before the removal, and the recorder's SIGINT after it.
    with _run(home, tmp_path, jobs_dir, "shield-ansible", 6) as (process, said):
        os.kill(process.pid, signal.SIGINT)
        # The Ansible child started before the shield has its SIGINT at once, and ends of it, inside the phase.
        _until(lambda: _ended(said["ends"]), "the child started outside the shield ended by its SIGINT")
        time.sleep(0.5)
        assert not (tmp_path / "shielded").exists()
        assert _signals(tmp_path) == []
        (tmp_path / "shield").unlink()
        process.wait(timeout=60)
    shielded = float((tmp_path / "shielded").read_text())
    got = _signals(tmp_path)
    assert {name for name, _ in got} == {"SIGINT"}, got
    assert min(at for _, at in got) >= shielded, (got, shielded)
    assert process.returncode == 130
    assert _ended_as(jobs_dir, said) == ("cancelled", 130, "Ctrl-C")


def test_a_signal_ignored_on_the_way_in_stays_ignored(home, jobs_dir, tmp_path) -> None:
    # nohup's SIGHUP: the run goes on through a hangup, and still stops at a Ctrl-C.
    with _run(home, tmp_path, jobs_dir, "waits", 1, preexec=_ignoring_hangups) as (process, said):
        os.kill(process.pid, signal.SIGHUP)
        time.sleep(1)
        assert process.poll() is None and not _ended(said["ignores"])
        os.kill(process.pid, signal.SIGINT)
        process.wait(timeout=60)
    assert process.returncode == 130
    assert _record(jobs_dir, said)["why"] == "Ctrl-C"


def test_once_the_work_is_done_only_a_sigterm_or_a_sigquit_changes_what_the_run_ended_as() -> None:
    """Context.done (a deploy's golden template, §16.4): a Ctrl-C once or twice, a closed window and a detached run's
    limit end the run as its status says; a SIGTERM or a SIGQUIT is what is recorded, after a Ctrl-C or the limit too. A
    body that goes on past the grace, cancelled there (install's step 6, §16.3), changes nothing of it. After a SIGHUP
    neither is taken (_Ladder.signalled): the first signal from outside is the run's."""
    at_the_grace = types.SimpleNamespace(done=lambda: True, cancelled=lambda: True)

    def ended(
        cut: int | None,
        *,
        status: int | None = 0,
        stop: bool = True,
        limited: bool = False,
        dies_of: int | None = None,
        task: object = None,
    ) -> tuple[str, int]:
        ladder = types.SimpleNamespace(
            done=status, cut=cut, limited=limited, dies_of=dies_of, limit=60, declined=None, task=task, late_end=None
        )
        ladder.ctx = types.SimpleNamespace(cancelled=types.SimpleNamespace(is_set=lambda: stop))
        ladder._raised = lambda: None
        ladder._returned = lambda status: attached._Ladder._returned(ladder, status)
        return attached._Ladder._outcome(ladder)[:2]

    hup, term, leave = signal.SIGHUP, signal.SIGTERM, signal.SIGQUIT
    assert ended(None) == ended(signal.SIGINT) == ended(None, task=at_the_grace) == ("succeeded", 0)
    assert ended(hup, dies_of=hup, stop=False) == ended(None, dies_of=hup) == ("succeeded", 0)
    assert ended(term, limited=True, stop=False) == ended(term, limited=True, dies_of=hup) == ("succeeded", 0)
    assert ended(None, status=2) == ended(term, status=2, limited=True, stop=False) == ("failed", 2)
    assert ended(term, dies_of=term, stop=False) == ended(term, limited=True, dies_of=term) == ("cancelled", 143)
    assert ended(term, limited=True, dies_of=leave) == ended(leave, dies_of=leave, stop=False) == ("cancelled", 131)
    assert ended(term, status=None, limited=True, dies_of=term) == ("failed", 2)


def test_the_grace_is_2x_s_stop_grace() -> None:
    assert attached.STOP_GRACE == 30 and attached.SETTLE == 5


# ---------------------------------------------------------------- a call in a thread ----

THREADED = (
    "Ctrl-C once, the body in a thread",
    "Ctrl-C twice, the body in a thread",
    "an error, a thread in a call",
    "Ctrl-C twice, a call on a pool of the body's own",
)


# The settle of the runs a call in a thread could hold, and the most their end may take past the grace: one waited out
# is told from a run that only ends late, which on a loaded machine took 4.4 s, 2 of them its grace.
HELD_SETTLE = 30


@pytest.mark.parametrize("way", THREADED)
def test_a_call_still_in_a_thread_holds_the_process_no_longer_than_the_ladder_takes(
    way, home, jobs_dir, tmp_path
) -> None:
    given, began = WAYS[way], time.monotonic()
    with _run(home, tmp_path, jobs_dir, given.body, given.grace, settle=HELD_SETTLE) as (process, said):
        up = time.monotonic() - began
        _until(lambda: (tmp_path / "calling").is_file(), "the body's call in a thread")
        _send(process, given.sent, tmp_path / "err")
        last = time.monotonic()
        process.wait(timeout=90)
        took = time.monotonic() - last
    # The call sleeps for ten minutes: the process waits for the grace where a Ctrl-C once is all, and for no settle or
    # time of its own. Its end is given ten times what its start took on this machine as busy as it is, 4 s at least.
    bound = (given.grace if given.sent == (signal.SIGINT,) else 0) + min(HELD_SETTLE, max(4, 10 * up))
    err = (tmp_path / "err").read_text()
    assert took < bound, (took, bound, err)
    assert process.returncode == given.status, err
    assert _ended_as(jobs_dir, said) == (given.outcome, given.exit, given.why), err
    # The call ran on a daemon thread of the ladder's own, which blocks no signal: a program it started would inherit
    # the mask (review/code/C22.md 1).
    if given.body != "own-pool":
        assert said["daemon"] is True
        assert said["blocked"] == [], said["blocked"]
    if given.body == "thread-error":
        # Said as Python says an error it ends on, though the process ended at once.
        assert "RuntimeError: the body's own error" in (tmp_path / "err").read_text()


def test_what_the_handler_runs_is_imported_before_it_is_set(home, jobs_dir, tmp_path) -> None:
    """C16's defect, found by its trials and kept by C17 (8 of 60 ends on a lane; 39 of 200 and 16 of 100 in C17's
    probe): a SIGTERM or SIGHUP that came while the run's watch first imported route.py ran the handler inside that
    import, the handler's read of the tree imported route.py again, found it half made, and failed before it took
    note of the end, so a run whose body waited never ended. What the handler runs is imported before it is set."""
    with _run(home, tmp_path, jobs_dir, "imports", 60) as (process, said):
        os.kill(process.pid, signal.SIGTERM)
        process.wait(timeout=90)
    assert json.loads((tmp_path / "imported").read_text()) == []
    assert process.returncode == -signal.SIGTERM
    assert _ended_as(jobs_dir, said) == ("cancelled", 143, "SIGTERM")


def test_a_sigterm_inside_an_import_of_what_the_handler_runs_ends_the_run(home, jobs_dir, tmp_path) -> None:
    """The same defect met on purpose: the run sends itself a SIGTERM as route.py's module begins to run, the body
    waiting on a call in a thread. The run ends of it within the ladder's settle, its record cancelled."""
    with open(tmp_path / "out", "wb") as out, open(tmp_path / "err", "wb") as err:
        process = subprocess.Popen(
            _argv(tmp_path, jobs_dir, "signal-in-import", 60),
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=err,
            env=_env(home, tmp_path),
            preexec_fn=harness._default_signals,  # only signal, safe beside xdist's thread
        )
    try:
        # The settle counted from the SIGTERM, not from the run's start, which a loaded worker may take seconds over.
        _until(lambda: (tmp_path / "importing").is_file() or process.poll() is not None, "the run's own SIGTERM", 60)
        process.wait(timeout=2 * SETTLE)
    except (subprocess.TimeoutExpired, pytest.fail.Exception):
        harness._end(process)
        pytest.fail(f"the run never ended:\n{(tmp_path / 'err').read_text()}")
    finally:
        _end_left(tmp_path)
    assert (tmp_path / "importing").is_file()
    assert process.returncode == -signal.SIGTERM, (tmp_path / "err").read_text()
    [job] = [found for found in (jobs.find(jobs_dir, each.name) for each in jobs_dir.iterdir()) if found]
    record = job.read()
    assert (record["outcome"], record["exit"], record["why"]) == ("cancelled", 143, "SIGTERM")


def test_an_end_at_once_whose_tree_cannot_be_ended_still_ends_the_run(home, jobs_dir, tmp_path) -> None:
    """An end at once takes note of itself before it ends the tree, and a tree that cannot be read or ended is said at
    the run's end: the handler that failed there half way never woke the run (C16's defect)."""
    with _run(home, tmp_path, jobs_dir, "unendable", 60) as (process, said):
        _until(lambda: (tmp_path / "calling").is_file(), "the body's call in a thread")
        os.kill(process.pid, signal.SIGTERM)
        process.wait(timeout=2 * SETTLE)
    assert process.returncode == -signal.SIGTERM
    assert _ended_as(jobs_dir, said) == ("cancelled", 143, "SIGTERM")
    assert "aw: the run's tree could not be ended: RuntimeError: no tree" in (tmp_path / "err").read_text()


# The signals sent while the first Ctrl-C's read of the table is slow, each once the one before has had its handler,
# and the one the run is recorded as and dies of: the first of them, since each is handled as it came.
HELD_OFF = {
    "a SIGTERM": ((signal.SIGTERM,), signal.SIGTERM),
    "a SIGTERM, then a SIGHUP": ((signal.SIGTERM, signal.SIGHUP), signal.SIGTERM),
}


@pytest.mark.parametrize("way", HELD_OFF)
def test_with_a_call_in_a_thread_the_interrupts_stay_held_off_while_the_table_is_read(
    way, home, jobs_dir, tmp_path
) -> None:
    # The run's thread blocks them while it reads, and the call's thread blocks none, so the kernel hands each signal
    # to the call's: its handler still runs in the run's thread, inside the read, where it only takes note; once the
    # read is done, each noted is handled in the order it came (review/code/C25.md 3).
    sent, first = HELD_OFF[way]
    with _run(home, tmp_path, jobs_dir, "slow-table", 60) as (process, said):
        _until(lambda: (tmp_path / "calling").is_file(), "the body's call in a thread")
        (tmp_path / "slow").write_text("the next read of the table is slow")
        os.kill(process.pid, signal.SIGINT)
        _until(lambda: (tmp_path / "reading").is_file(), "the first Ctrl-C's read of the table begun")
        for signum in sent:
            time.sleep(0.3)
            os.kill(process.pid, signum)
        process.wait(timeout=90)
    # Each waited for the read's end: its handler read the table after it, never inside it.
    assert not (tmp_path / "nested").exists()
    assert process.returncode == -first
    assert _ended_as(jobs_dir, said) == ("cancelled", 128 + first, signal.Signals(first).name)


def test_a_signal_noted_inside_a_hold_within_a_hold_waits_for_the_outer_one(home, jobs_dir, tmp_path) -> None:
    # A second Ctrl-C ends the tree from the handler, in a hold whose remember holds again inside it: a SIGTERM noted
    # while that inner read is slow is handled only once the outer hold has ended the tree, never between the two, which
    # would begin an end inside another (review/code/C25.md 3).
    with _run(home, tmp_path, jobs_dir, "slow-table", 60) as (process, said):
        _until(lambda: (tmp_path / "calling").is_file(), "the body's call in a thread")
        _send(process, (signal.SIGINT,), tmp_path / "err")
        _until(lambda: STOPPING in (tmp_path / "err").read_bytes(), "the first Ctrl-C taken")
        (tmp_path / "slow").write_text("the next read of the table is slow")
        os.kill(process.pid, signal.SIGINT)
        _until(lambda: (tmp_path / "reading").is_file(), "the second Ctrl-C's read of the table begun")
        time.sleep(0.3)
        os.kill(process.pid, signal.SIGTERM)
        process.wait(timeout=90)
    # The second Ctrl-C's end of the tree first, whole, and only then the SIGTERM's.
    ends = [int(each) for each in (tmp_path / "ends").read_text().split()]
    assert ends[:2] == [signal.SIGKILL, signal.SIGTERM], ends
    assert not (tmp_path / "nested").exists()
    assert process.returncode == -signal.SIGTERM


# The ways a call in a thread starts a program: as the run's thread is, and with that thread holding the three signals
# off, as it does while it reads the table, so that the call's thread is born with them blocked.
THREAD_CHILDREN = {
    "a call in a thread": "thread-child",
    "a call in a thread made while the run's thread holds the signals off": "thread-child-held",
}


@pytest.mark.parametrize("way", THREAD_CHILDREN)
def test_a_program_a_call_in_a_thread_starts_has_no_signal_blocked_and_ends_on_a_sigterm(
    way, home, jobs_dir, tmp_path
) -> None:
    # route.py's ssh, started by subprocess in the thread asyncio.to_thread gives it, as the new engine runs the hop's:
    # a child takes its thread's mask through exec, and one with SIGTERM blocked would take no kill, logout or shutdown
    # (review/code/C22.md 1). The program says its own mask, as Python reads it on Linux and macOS alike, and on Linux
    # the kernel's SigBlk says it too (review/code/C25.md 3, 4).
    with _run(home, tmp_path, jobs_dir, THREAD_CHILDREN[way], 60) as (process, said):
        _until(lambda: (tmp_path / "started").is_file(), "the program a call in a thread started")
        started = json.loads((tmp_path / "started").read_text())
        pid = started["pid"]
        assert started["blocked"] == [], started
        if Path(f"/proc/{pid}/status").is_file():
            status = Path(f"/proc/{pid}/status").read_text()
            found = re.search(r"^SigBlk:\s*([0-9a-f]+)$", status, re.M)
            assert found is not None and int(found.group(1), 16) == 0, status
        os.kill(pid, signal.SIGTERM)
        process.wait(timeout=60)
    ended = json.loads((tmp_path / "ended").read_text())
    assert ended["rc"] == -signal.SIGTERM and not ended["killed"], ended
    assert process.returncode == 0
    assert _ended_as(jobs_dir, said) == ("succeeded", 0, "done")


def test_a_signal_during_the_close_is_noted_whatever_thread_takes_it_and_changes_only_what_the_run_dies_of(
    home, jobs_dir, tmp_path
) -> None:
    # A SIGTERM while a Ctrl-C's run takes its outcome and writes its record, with a call still in a thread: the kernel
    # hands it that thread, since the run's thread holds it off, and its handler runs in the run's thread inside the
    # hold, where it only takes note.
    with _run(home, tmp_path, jobs_dir, "slow-close", 60) as (process, said):
        os.kill(process.pid, signal.SIGINT)
        _until(lambda: (tmp_path / "closing").is_file(), "the run's close begun")
        time.sleep(0.3)
        os.kill(process.pid, signal.SIGTERM)
        process.wait(timeout=60)
    assert process.returncode == -signal.SIGTERM
    assert _ended_as(jobs_dir, said) == ("cancelled", 130, "Ctrl-C")


def test_the_close_runs_the_body_s_generators_unheld_and_for_settle_seconds_at_most(home, jobs_dir, tmp_path) -> None:
    # The close's loop closes the body's asynchronous generators still suspended: their code runs there with no signal
    # blocked, so a program one starts from the run's thread takes a Ctrl-C, a hangup and a kill (review/code/C25.md 2);
    # and one whose finally does not return holds the run no longer than SETTLE.
    with _run(home, tmp_path, jobs_dir, "close-generator", 60) as (process, said):
        _until(lambda: (tmp_path / "closing-generator").is_file(), "the generator's close begun")
        began = float((tmp_path / "closing-generator").read_text())
        process.wait(timeout=60)
        took = time.time() - began
    assert json.loads((tmp_path / "closed-mask").read_text()) == []
    assert took < SETTLE + 2, took
    assert process.returncode == 0
    assert _ended_as(jobs_dir, said) == ("succeeded", 0, "done")
    err = (tmp_path / "err").read_text()
    assert "Traceback" not in err and "Task was destroyed" not in err, err


# Each way the run's stop reaches a call in a thread: the body's way, the signal sent, and the run's status.
STOPS = {
    "a first Ctrl-C": ("stopping-ctrl-c", (signal.SIGINT,), 130),
    "a SIGTERM": ("stopping-sigterm", (signal.SIGTERM,), -signal.SIGTERM),
    "the close of a body that returns": ("stopping-close", (), 0),
}


@pytest.mark.parametrize("way", STOPS)
def test_a_call_in_a_thread_handed_the_run_s_stop_is_stopped_by_the_ladder(way, home, jobs_dir, tmp_path) -> None:
    # Context.stopping, which G3 and G5 hand to the Proxmox client's follow in a thread: set by a first Ctrl-C and a
    # SIGTERM within a moment, never left to the body's end three seconds on or the grace's, and at the close of a body
    # that returned with the call still waiting (review/code/C22.md 2). The call's mark is read once the run has ended,
    # which the ladder rightly does with the call still in its thread: so the mark is written whole or not at all, and
    # the run's end waits SETTLE seconds at most for it (RUN's stopping ways), where nothing here could wait for it.
    body, sent, status = STOPS[way]
    with _run(home, tmp_path, jobs_dir, body, 20) as (process, said):
        at = time.time()
        for signum in sent:
            os.kill(process.pid, signum)
        process.wait(timeout=60)
    assert process.returncode == status, (tmp_path / "err").read_text()
    stopping = tmp_path / "stopping"
    assert stopping.is_file(), "the call's wait on the run's stop never returned"
    stopped = float(stopping.read_text())
    if sent:
        assert stopped - at < 1.0, stopped - at
    else:
        assert stopped >= float((tmp_path / "returned").read_text())
        # Set as the close begins, before the body's generators are closed and the record written (review/code/C29.md
        # 2): held by no clock.
        assert (tmp_path / "close-began").read_text() == "True", "the close began with the run's stop not yet set"


# ---------------------------------------------------------------- a question ----

# A question at a pseudo-terminal: the body's way, the keys typed once it asks, its status, its outcome, and what the
# question read (None: nothing, the run ended at it).
ASKED = {
    "an answer": ("prompt", b"yes\n", 0, "succeeded", b"yes\n"),
    "Ctrl-C": ("prompt", b"\x03", 130, "cancelled", None),
    "Ctrl-C read raw": ("prompt-raw", b"\x03", 130, "cancelled", b"\x03"),
}


@pytest.mark.parametrize("way", ASKED)
def test_at_a_terminal_a_question_is_read_on_the_loop_and_one_ctrl_c_there_ends_the_run(
    way, home, jobs_dir, tmp_path
) -> None:
    body, keys, status, outcome, answer = ASKED[way]
    state: dict = {"said": None, "typed": None}

    def act(chunk: bytes, output: bytes, master: int, process: subprocess.Popen) -> None:
        if state["said"] is None:
            found = REPORT.search(output)
            if found is None:
                return
            state["said"] = json.loads(found.group(0))
            state["typed"] = time.monotonic()
            os.write(master, keys)

    # A grace of a minute: a Ctrl-C at a question ends the run there, never left waiting for an answer.
    argv = [sys.executable, "-I", "-c", WATCHES, *_argv(tmp_path, jobs_dir, body, 60)]
    try:
        rc, output = harness._at_a_pseudo_terminal(argv, tmp_path, _env(home, tmp_path), act=act, timeout=90)
        took = time.monotonic() - state["typed"]
    finally:
        _end_left(tmp_path)
    watched = WATCHED.search(output)
    assert rc == 0 and watched is not None, output.decode(errors="replace")
    assert (watched.group(1), int(watched.group(2))) == (b"true", status)
    assert took < 10, took
    assert _record(jobs_dir, state["said"])["outcome"] == outcome
    answered = tmp_path / "answer"
    assert (answered.read_bytes() if answered.is_file() else None) == answer
    # The line that the run is stopping begins below the question, never after what the terminal echoed.
    assert b"^Caw:" not in output


# A question asked where nothing can be typed: the body's way, and what its descriptor is said to be.
UNASKABLE = {"/dev/null": ("prompt-null", os.devnull), "a regular file": ("prompt-file", "a regular file")}


@pytest.mark.parametrize("way", UNASKABLE)
def test_a_question_where_nothing_can_be_typed_is_refused_in_aw_s_own_words_before_it_waits(
    way, home, jobs_dir, tmp_path
) -> None:
    # Standard input /dev/null, as a detached run's and an agent's job's is, or a file given with <: Linux's epoll
    # refuses both with a bare PermissionError, and macOS's kqueue would end the read at once (review/code/C22.md 4).
    body, what = UNASKABLE[way]
    with _run(home, tmp_path, jobs_dir, body, 60) as (process, said):
        process.wait(timeout=60)
    assert (tmp_path / "refused").read_text() == attached.UNASKABLE.format(fd=said["fd"], what=what)
    assert process.returncode == 0


def test_one_descriptor_is_read_for_one_question_at_a_time(home, jobs_dir, tmp_path) -> None:
    # A second question on a descriptor while the first waits is refused, and the first keeps its answer
    # (review/code/C22.md 3).
    with _run(home, tmp_path, jobs_dir, "prompt-twice", 60) as (process, said):
        process.wait(timeout=60)
    refused = f"descriptor {said['fd']} is already read for a question: one question at a time"
    assert (tmp_path / "second").read_text() == refused
    assert (tmp_path / "first").read_bytes() == b"the first's answer\n"
    assert process.returncode == 0


def test_a_question_is_never_begun_once_the_run_is_stopping(home, jobs_dir, tmp_path) -> None:
    with _run(home, tmp_path, jobs_dir, "prompt-late", 60) as (process, said):
        os.kill(process.pid, signal.SIGINT)
        process.wait(timeout=60)
    assert (tmp_path / "asked").read_text() == "not asked"
    assert process.returncode == 130
    assert _ended_as(jobs_dir, said) == ("cancelled", 130, "Ctrl-C")


# ---------------------------------------------------------------- the ladder's own ----


def test_a_ladder_that_cannot_be_built_leaves_no_job_and_no_directory(home, jobs_dir, tmp_path) -> None:
    ended = subprocess.run(
        _argv(tmp_path, jobs_dir, "no-loop", 60),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        env=_env(home, tmp_path),
        timeout=60,
        preexec_fn=harness._default_signals,  # only signal, safe beside xdist's thread
    )
    assert ended.returncode == 1, ended.stderr
    assert b"Too many open files" in ended.stderr
    assert jobs.listed(jobs_dir) == []
    assert list((tmp_path / "tmp").glob("aw-run-*")) == []


def test_an_error_of_the_ladder_s_own_callbacks_is_said_in_aw_s_own_words(home, jobs_dir, tmp_path) -> None:
    # The loop's handler says nothing it is handed, so a fault of the ladder's own - a Ctrl-C's stop, the grace's end,
    # the wake, run by the loop - would be said nowhere: each says its own (review/code/C22.md 6).
    with _run(home, tmp_path, jobs_dir, "ladder-callback", 60) as (process, said):
        os.kill(process.pid, signal.SIGINT)
        process.wait(timeout=60)
    err = (tmp_path / "err").read_text()
    said_line = attached.OWN_ERROR.format(
        what="stop at a Ctrl-C", error="RuntimeError: the ladder's own callback failed"
    )
    assert said_line in err, err
    assert "Traceback" not in err and "Exception in callback" not in err, err
    assert process.returncode == 130


def test_an_error_of_the_grace_s_end_is_said_in_aw_s_own_words(home, jobs_dir, tmp_path) -> None:
    # The grace's end, run by the loop at its deadline through call_at, says its own error too (review/code/C26.md 3).
    with _run(home, tmp_path, jobs_dir, "ladder-grace", 1) as (process, said):
        os.kill(process.pid, signal.SIGINT)
        process.wait(timeout=60)
    err = (tmp_path / "err").read_text()
    said_line = attached.OWN_ERROR.format(what="end of the grace", error="RuntimeError: the grace's end failed")
    assert said_line in err, err
    assert "Traceback" not in err and "Exception in callback" not in err, err
    assert process.returncode == 130
    assert _ended_as(jobs_dir, said)[:2] == ("cancelled", 130)


def test_the_ladder_s_handler_does_nothing_in_a_process_that_is_not_the_run_s(jobs_dir, monkeypatch) -> None:
    # A child the run forks, before its exec, is a copy of the run with the ladder's handler still set until its
    # preexec_fn puts the default back: a signal that reaches it first runs the handler there, which must begin no end
    # of the run's (review/code/C26.md 1). Only what is safe to begin in the test's own process is sent: a first Ctrl-C,
    # and a hangup and a SIGTERM while the interrupts are held, which the handler only notes.
    job = jobs.create(jobs_dir, "deploy", "deploy alpha", "pve", ["alpha"], {"kind": "terminal"}, True)
    try:
        ladder = attached._Ladder(job)
        try:
            assert ladder.pid == os.getpid()
            monkeypatch.setattr(os, "getpid", lambda: ladder.pid + 1)
            ladder.signalled(signal.SIGINT, None)
            ladder.holding = 1
            ladder.signalled(signal.SIGHUP, None)
            ladder.signalled(signal.SIGTERM, None)
            monkeypatch.undo()
            assert (ladder.interrupts, ladder.noted, ladder.dies_of, ladder.cut) == (0, [], None, None)
            # The control: the same in the run's own process is noted.
            ladder.signalled(signal.SIGTERM, None)
            assert ladder.noted == [signal.SIGTERM]
        finally:
            ladder.loop.close()
            rundir.remove(job)
    finally:
        jobs.drop(job)


def test_a_sigterm_while_the_close_closes_the_body_s_generators_is_what_the_run_dies_of(
    home, jobs_dir, tmp_path
) -> None:
    # The close's loop runs unheld, closing what the body left (its generators), with `closing` its one guard: a
    # SIGTERM there, after a Ctrl-C twice, raises nothing out of it, and the run writes its record, puts everything back
    # and dies of the signal (review/code/C26.md 5).
    (tmp_path / "hold").write_text("hold")
    try:
        with _run(home, tmp_path, jobs_dir, "close-held", 60) as (process, said):
            _send(process, (signal.SIGINT, signal.SIGINT), tmp_path / "err")
            _until(lambda: (tmp_path / "closing-generator").is_file(), "the generator's close begun")
            os.kill(process.pid, signal.SIGTERM)
            process.wait(timeout=60)
    finally:
        (tmp_path / "hold").unlink(missing_ok=True)
    assert process.returncode == -signal.SIGTERM, (tmp_path / "err").read_text()
    assert _ended_as(jobs_dir, said) == ("cancelled", 143, "SIGTERM")
    assert list((tmp_path / "tmp").glob("aw-run-*")) == []


def test_asyncio_s_own_reports_stay_off_the_terminal(home, jobs_dir, tmp_path) -> None:
    with _run(home, tmp_path, jobs_dir, "callback", 60) as (process, said):
        process.wait(timeout=60)
    assert process.returncode == 0
    err = (tmp_path / "err").read_text()
    assert "ZeroDivisionError" not in err and "Exception in callback" not in err, err


def test_work_that_will_not_take_its_cancel_gets_one_line_of_aw_s_own_and_no_report_of_python_s(
    home, jobs_dir, tmp_path
) -> None:
    with _run(home, tmp_path, jobs_dir, "swallows", 60) as (process, said):
        _send(process, (signal.SIGINT, signal.SIGINT), tmp_path / "err")
        process.wait(timeout=60)
    assert (tmp_path / "swallowed").is_file()
    assert process.returncode == 130
    assert _ended_as(jobs_dir, said) == ("cancelled", 130, "Ctrl-C twice")
    err = (tmp_path / "err").read_text()
    assert attached.LEFT.format(settle=SETTLE) in err, err
    assert "Task was destroyed" not in err, err


def test_python_s_report_of_an_end_it_dropped_is_dropped_and_no_other() -> None:
    class Unraisable(NamedTuple):
        exc_value: BaseException

    seen: list[Unraisable] = []
    hook = attached._dropping(seen.append)
    hook(Unraisable(attached.Abandoned(signal.SIGTERM)))
    hook(Unraisable(ValueError("another")))
    assert [type(each.exc_value) for each in seen] == [ValueError]


# ---------------------------------------------------------------- at a terminal ----

# The last alone has a run recorded done throw away what was typed: a hangup sent to it, its terminal still there.
LAST = "SIGHUP once the work is done"
AT_A_TERMINAL = ("Ctrl-C once", "Ctrl-C twice", "SIGHUP", "SIGTERM", "SIGQUIT", "an error", LAST)


@pytest.mark.parametrize("way", AT_A_TERMINAL)
def test_at_a_terminal_the_echo_is_back_after_each_end(way, home, jobs_dir, tmp_path) -> None:
    given = WAYS[way]
    state: dict = {"said": None, "sent": 0}

    def act(chunk: bytes, output: bytes, master: int, process: subprocess.Popen) -> None:
        if state["said"] is None:
            found = REPORT.search(output)
            if found is None:
                return
            state["said"] = json.loads(found.group(0))
        if state["sent"] == len(given.sent) or (state["sent"] and STOPPING not in output):
            return
        if given.body == "done" and not state["sent"]:
            _until((tmp_path / "said-done").is_file, "the body's ctx.done(0)")
        signum = given.sent[state["sent"]]
        state["sent"] += 1
        if signum == signal.SIGINT:
            os.write(master, b"\x03")
        else:
            os.write(master, b"typed\n")
            os.kill(state["said"]["pid"], signum)

    argv = [sys.executable, "-I", "-c", WATCHES, *_argv(tmp_path, jobs_dir, given.body, given.grace, quiet=True)]
    try:
        rc, output = harness._at_a_pseudo_terminal(argv, tmp_path, _env(home, tmp_path), act=act, timeout=90)
        left = _left(tmp_path)
    finally:
        _end_left(tmp_path)
    watched = WATCHED.search(output)
    said = output.decode(errors="replace")
    assert rc == 0 and watched is not None, said
    assert (watched.group(1), int(watched.group(2))) == (b"true", given.status), said
    assert state["said"] is not None and _record(jobs_dir, state["said"])["outcome"] == given.outcome, said
    assert b'{"left typed": false}' in output, said
    assert left == []


# Each lock the run's thread takes while the ladder can raise, by the way that makes it a stand-in whose entry takes it
# and then runs the ladder's handler of the second Ctrl-C, as CPython 3.14 runs a pending signal's there.
ENTRIES = {
    "the text log's lock": "entry-log",
    "a record write's short lock": "entry-short",
    "a section's descriptor": "entry-section",
    "the executor's guard": "entry-call",
    "the stopping event's lock, at the first Ctrl-C's stop": "entry-stopping",
    # The only way whose lock is entered at an end at once's wake (the grace's end, made short), not at the stop.
    "the stopping event's lock, at an end at once's wake": "entry-wake",
}


@pytest.mark.parametrize("place", ENTRIES)
def test_an_end_at_once_at_a_lock_s_entry_ends_the_run_and_leaves_nothing_held(place, home, jobs_dir, tmp_path) -> None:
    # Review 224's high and review 228's: on 3.14 the raise left the text log's lock, or the record's short lock, held,
    # and the run's end then waited on it for good with its signals held off: no end in the record, the terminal not
    # put back; or the guard, and the loop's close waited; or a section's descriptor open.
    state: dict = {"said": None, "sent": False}

    def act(chunk: bytes, output: bytes, master: int, process: subprocess.Popen) -> None:
        if state["said"] is None:
            found = REPORT.search(output)
            if found is None:
                return
            state["said"] = json.loads(found.group(0))
        if not state["sent"]:
            state["sent"] = True
            os.write(master, b"\x03")

    grace = 0.2 if ENTRIES[place] == "entry-wake" else 60
    argv = [sys.executable, "-I", "-c", WATCHES, *_argv(tmp_path, jobs_dir, ENTRIES[place], grace, quiet=True)]
    try:
        rc, output = harness._at_a_pseudo_terminal(argv, tmp_path, _env(home, tmp_path), act=act, timeout=90)
        left = _left(tmp_path)
    finally:
        _end_left(tmp_path)
    watched, held = WATCHED.search(output), LEFT_HELD.search(output)
    assert rc == 0 and watched is not None and held is not None, output.decode(errors="replace")
    assert (tmp_path / "entered").is_file()
    assert (watched.group(1), int(watched.group(2))) == (b"true", 130)
    assert _ended_as(jobs_dir, state["said"]) == ("cancelled", 130, "Ctrl-C twice")
    assert json.loads(held.group(0)) == {"held": []}
    assert left == []


def test_a_second_end_at_once_in_the_drive_still_ends_the_run(home, jobs_dir, tmp_path) -> None:
    # Review 224's 2: a Ctrl-C twice leaves the loop marked running (C45's stand-in), and a SIGTERM taken at the first
    # point of the drive's cleanup raises out of the drive before it; the run's close still cleans the mark, so its
    # loop closes, its record says the SIGTERM it dies of, and nothing is left.
    with _run(home, tmp_path, jobs_dir, "uncleaned-twice", 60) as (process, said):
        _send(process, (signal.SIGINT, signal.SIGINT), tmp_path / "err")
        process.wait(timeout=90)
    assert (tmp_path / "termed").is_file()
    assert process.returncode == -signal.SIGTERM, (tmp_path / "err").read_text()
    assert _ended_as(jobs_dir, said) == ("cancelled", 143, "SIGTERM")


@pytest.mark.parametrize("way", ["late-unwatch", "late-close"])
def test_an_end_at_once_in_the_close_still_records_the_run(way, home, jobs_dir, tmp_path) -> None:
    # An Abandoned out of the close's end of the watch or of the loop's close, before the record: the other step still
    # runs, and the run still records its end and exits with the status its outcome gives (Ctrl-C twice, 130).
    with _run(home, tmp_path, jobs_dir, way, 60) as (process, said):
        _send(process, (signal.SIGINT, signal.SIGINT), tmp_path / "err")
        process.wait(timeout=90)
    assert (tmp_path / "late").is_file()
    assert process.returncode == 130, (tmp_path / "err").read_text()
    assert _ended_as(jobs_dir, said) == ("cancelled", 130, "Ctrl-C twice")


# A body's own end at the loop's close, by way: the record's outcome, exit and why, the exit the process's status too.
LATE = [
    ("late-interrupt", ("cancelled", 130, "Ctrl-C")),
    ("late-exit", ("failed", 3, "exit 3")),
    # Only this one catches either wait of the close cancelled by a body: CancelledError not suppressed, the job lost.
    ("late-cancel", ("succeeded", 0, "done")),
    # Only this one catches the last of two late ends kept over the first, or a late end out of the watch's end.
    ("late-both", ("failed", 4, "exit 4")),
    # Only this one catches a late end read over a failure the body returned: SystemExit(0) recorded succeeded, exit 0.
    ("late-exit-after-2", ("failed", 2, "exit 2")),
]


@pytest.mark.parametrize(("way", "ended"), LATE)
def test_a_body_s_own_end_at_the_loop_s_close_still_records_the_run(way, ended, home, jobs_dir, tmp_path) -> None:
    """Reviews 232's 2, 237's 1 to 3 and 245's 1: a body's own KeyboardInterrupt or SystemExit raised as the loop
    closes (a generator's finally, a task left behind), or its cancel of the close's wait, skipped the record; then the
    record and the process read two ends; then a late end hid a failure the body returned. The record is written, the
    first late end read as the body's own raise only over a body that returned 0, the other step still run, and the
    process ends with the record's exit, as `aw job` and the shell both read it."""
    with _run(home, tmp_path, jobs_dir, way, 60) as (process, said):
        process.wait(timeout=90)
    assert (tmp_path / "late").is_file()
    assert (tmp_path / "leftover").is_file() == (way in ("late-cancel", "late-both"))
    job = jobs.find(jobs_dir, said["job"])
    assert job is not None and jobs.state(job) == ended[0]
    assert (_ended_as(jobs_dir, said), process.returncode) == (ended, ended[1]), (tmp_path / "err").read_text()


def test_a_watch_whose_look_failed_still_wakes_the_loop_every_poll(monkeypatch) -> None:
    """Review 247's low 5: a run's question hears a Ctrl-C due as the loop's wait begins at the loop's next wake, the
    watch's every ASKING_POLL; a look that failed ended the watch, and with it that bound. It is said once and not
    made again, and the watch goes on sleeping ASKING_POLL at a time, each wake counted (review 253's 2)."""
    looks: list[object] = []
    polls: list[float] = []
    real_sleep = asyncio.sleep

    def failing(job: object) -> list:
        looks.append(job)
        raise OSError("no process table")

    async def sleeping(delay: float, *args: object) -> object:
        if delay == attached.ASKING_POLL:
            polls.append(delay)
        return await real_sleep(delay, *args)

    monkeypatch.setattr(attached.children, "asking", failing)
    monkeypatch.setattr(attached, "ASKING_POLL", 0.01)
    monkeypatch.setattr(asyncio, "sleep", sleeping)
    ladder = types.SimpleNamespace(job="the job", asked=set(), blind=[])

    async def watched() -> bool:
        watching = asyncio.ensure_future(attached._Ladder.watch(ladder))
        await real_sleep(0.1)
        ended = watching.done()
        watching.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await watching
        return ended

    assert asyncio.run(watched()) is False
    assert looks == ["the job"] and len(polls) >= 4, polls
    assert ladder.blind == ["a child stopped at the terminal could not be looked for: no process table"]


def test_a_loop_left_marked_running_at_the_close_is_still_closed(home, jobs_dir, tmp_path) -> None:
    # Review 224's 2, in the close: a loop still marked running there is closed as its run_forever would have, so its
    # close is not refused and the run still records its end.
    with _run(home, tmp_path, jobs_dir, "stale-close", 60) as (process, said):
        _send(process, (signal.SIGINT, signal.SIGINT), tmp_path / "err")
        process.wait(timeout=90)
    assert (tmp_path / "late").is_file()
    assert process.returncode == 130, (tmp_path / "err").read_text()
    assert _ended_as(jobs_dir, said) == ("cancelled", 130, "Ctrl-C twice")


# ---------------------------------------------------------------- a child meant to outlive the run ----

# Each way a run ends with an opener meant to outlive it: the body's way, the signals sent, the grace, the run's status
# and its record's outcome. Each but the return ends the tree under the run, which leaves the opener out.
OUTLIVES = {
    "returns 0": ("outlive-0", (), 60, 0, "succeeded"),
    "an error": ("outlive-error", (), 60, 1, "failed"),
    "Ctrl-C once": ("outlive-waits", (signal.SIGINT,), 2, 130, "cancelled"),
    "Ctrl-C twice": ("outlive-waits", (signal.SIGINT, signal.SIGINT), 60, 130, "cancelled"),
    "SIGTERM": ("outlive-waits", (signal.SIGTERM,), 60, -signal.SIGTERM, "cancelled"),
}


@pytest.mark.parametrize("way", OUTLIVES)
def test_a_child_meant_to_outlive_the_run_lives_on_unmarked_after_each_end(way, home, jobs_dir, tmp_path) -> None:
    # The editor and a page's opener: before, a program child, marked and ended with its run (review/code/C2.md 1).
    body, sent, grace, status, outcome = OUTLIVES[way]
    opener = None
    try:
        with _run(home, tmp_path, jobs_dir, body, grace) as (process, said):
            opener = said["opener"]
            _send(process, sent, tmp_path / "err")
            assert process.wait(timeout=90) == status, (tmp_path / "err").read_text()
        # Time for a kill the ladder sent to have ended it: it lives on, carrying no job's marker, in its own session.
        time.sleep(1)
        assert not _ended(opener)
        opened = json.loads((tmp_path / "opened").read_text())
        assert (opened["pid"], opened["session"], opened["marker"]) == (opener, opener, None)
        assert _record(jobs_dir, said)["outcome"] == outcome
    finally:
        if opener is not None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(opener, signal.SIGKILL)


# ---------------------------------------------------------------- a child the terminal stopped ----

ASKED_LINE = re.compile(rb"aw: (\S+) stopped at the terminal to ask a question there")
PYTHON = os.path.basename(sys.executable)
# Each child that asks a question at a pseudo-terminal, and is stopped there: the body's way, the program the line
# names, and what the step that waited on it saw. A child of the run's is killed; route.py's ssh is killed, its rc -9
# where its limit would say None. Only ssh is given ssh's remedies; the quiet one runs as ssh, through a link of that
# name (review/code/C23.md 6).
ASKING = {
    "a child that reads the terminal (SIGTTIN)": ("asks", PYTHON, str(-signal.SIGKILL)),
    "an ssh that turns the echo off first, as OpenSSH's readpassphrase does (SIGTTOU)": (
        "asks-quietly",
        "ssh",
        str(-signal.SIGKILL),
    ),
    "route.py's ssh, in a process group of its own": ("asks-route", PYTHON, str(-signal.SIGKILL)),
}


@pytest.mark.parametrize("way", ASKING)
def test_a_child_stopped_asking_at_the_terminal_is_said_within_a_second_and_ended_and_its_run_ends(
    way, home, jobs_dir, tmp_path
) -> None:
    # A group child that reads the terminal is stopped by it (SIGTTIN), or by changing it first (SIGTTOU), and would
    # wait for an answer no run gives, silent, until the run's end (the owner's 8, review/code/SUMMARY-5.md; C2.md, "the
    # terminal"); so would route.py's ssh (review/code/C23.md 1, 2).
    body, program, waited = ASKING[way]
    state: dict = {"said": None, "seen": None}

    def act(chunk: bytes, output: bytes, master: int, process: subprocess.Popen) -> None:
        if state["said"] is None and (found := REPORT.search(output)) is not None:
            state["said"] = json.loads(found.group(0))
        if state["seen"] is None and ASKED_LINE.search(output):
            state["seen"] = time.time()

    argv = [sys.executable, "-I", "-c", WATCHES, *_argv(tmp_path, jobs_dir, body, 60)]
    try:
        rc, output = harness._at_a_pseudo_terminal(argv, tmp_path, _env(home, tmp_path), act=act, timeout=90, poll=0.05)
        left = _left(tmp_path)
    finally:
        _end_left(tmp_path)
    watched = WATCHED.search(output)
    assert rc == 0 and watched is not None, output.decode(errors="replace")
    asked = ASKED_LINE.search(output)
    assert asked is not None, output.decode(errors="replace")
    assert asked.group(1) == program.encode(), output.decode(errors="replace")
    # The question said generically, and what to do only for ssh, whose questions are a person's keys and jumps.
    assert (attached.ASKED_BY_SSH.encode() in output) is (program == "ssh"), output.decode(errors="replace")
    assert attached.asked_line(program).encode() in output, output.decode(errors="replace")
    # Said within a second of asking, never left to a limit.
    assert state["seen"] is not None and state["seen"] - float((tmp_path / "asking").read_text()) < 1.0
    # Ended: killed, so the step that waited on it failed, and the run ended with the body's own status.
    assert (tmp_path / "asked").read_text() == waited
    assert int(watched.group(2)) == 1
    assert _record(jobs_dir, state["said"])["outcome"] == "failed"
    assert left == []


# A ps that writes each run of it, with its words, into the file named, then is this machine's own.
COUNTS_PS = '#!/bin/sh\nprintf "%s\\n" "$*" >> {record}\nexec {ps} "$@"\n'
# How often the watch once read the process table, while a child of the run's lived in its session at a terminal.
TABLE_LOOKED = 0.8


def test_a_run_at_a_terminal_whose_child_in_a_group_of_its_own_asks_nothing_starts_no_ps(
    home, jobs_dir, tmp_path
) -> None:
    # The watch reads the run's own children and route.py's ssh by children.stopped_by alone, never the process table
    # (the owner's word of 2026-11-22, C27): the look it once took there, every TABLE_LOOKED seconds while a child of
    # the run's lived in its session and the run had a terminal, read every process there was, and took a person's
    # SIGSTOP for a terminal's stop. At a pseudo-terminal, with a child of kind ssh in a process group, not a session,
    # of its own that nothing stops, for three such periods, and no Ctrl-C, nothing of the run runs ps.
    real = shutil.which("ps")
    assert real is not None
    folder, record = tmp_path / "bin", tmp_path / "ps-runs"
    folder.mkdir()
    (folder / "ps").write_text(COUNTS_PS.format(record=shlex.quote(str(record)), ps=shlex.quote(real)))
    (folder / "ps").chmod(0o755)
    argv = [sys.executable, "-I", "-c", WATCHES, *_argv(tmp_path, jobs_dir, "asks-nothing", 60)]
    env = _env(home, tmp_path, (folder,))
    try:
        rc, output = harness._at_a_pseudo_terminal(argv, tmp_path, env, timeout=90, poll=0.05)
        left = _left(tmp_path)
    finally:
        _end_left(tmp_path)
    watched, reported = WATCHED.search(output), REPORT.search(output)
    assert rc == 0 and watched is not None and reported is not None, output.decode(errors="replace")
    said = json.loads(reported.group(0))
    # The controls: the ps the run would start is the one that counts, and the run has a controlling terminal and its
    # child is in the run's session, the look's other two conditions (review/code/C27.md 2).
    assert said["ps"] == str(folder / "ps")
    assert said["terminal"] is True and said["same_session"] is True, said
    # The child lived through three of the old look's periods, and the run ended as its body did.
    assert float((tmp_path / "ended").read_text()) - float((tmp_path / "began").read_text()) > 3 * TABLE_LOOKED
    assert int(watched.group(2)) == 0
    assert _record(jobs_dir, said)["outcome"] == "succeeded"
    assert not record.exists(), f"the run ran ps:\n{record.read_text()}"
    assert left == []


# ---------------------------------------------------------------- end_under ----

# A child with one grandchild in a session of its own and one in the child's own group, both pids to the file named.
TWO = (
    "import subprocess, sys, time\n"
    "away = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'], start_new_session=True)\n"
    "kept = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
    "open(sys.argv[1], 'w').write(f'{away.pid} {kept.pid}')\n"
    "time.sleep(120)\n"
)


def test_a_run_started_in_the_background_reads_no_settings_to_put_back_at_its_end(monkeypatch) -> None:
    # Started with a shell's & (or put there before it began), the run finds the shell's own settings of the moment, a
    # line editor's maybe: none are the run's to put back at its end, once it may be the foreground again.
    import pty
    import termios

    master, slave = pty.openpty()
    given = os.fdopen(slave, "r")
    monkeypatch.setattr(sys, "stdin", given)
    try:
        monkeypatch.setattr(os, "tcgetpgrp", lambda fd: os.getpgrp() + 1)
        assert attached._terminal() is None
        monkeypatch.setattr(os, "tcgetpgrp", lambda fd: os.getpgrp())
        assert attached._terminal() == (slave, termios.tcgetattr(slave))
    finally:
        given.close()
        os.close(master)


# A child that starts HOLDS's shape under it, which writes its own pid and its grandchild's to the file named.
NESTS = "import subprocess, sys, time\nsubprocess.Popen([sys.executable, '-I', '-c', sys.argv[1], sys.argv[2]])\n"
NESTS += "time.sleep(120)\n"


def test_end_under_ends_what_is_under_a_process_and_never_the_process(tmp_path) -> None:
    pids = tmp_path / "pids"
    child = subprocess.Popen([sys.executable, "-I", "-c", TWO, str(pids)], process_group=0)
    try:
        _until(lambda: pids.is_file() and len(pids.read_text().split()) == 2, "the grandchildren's pids written")
        away, kept = map(int, pids.read_text().split())
        assert os.getpgid(kept) == child.pid != os.getpgid(away)
        assert sorted(proc.end_under(child.pid)) == sorted([away, kept])
        _until(lambda: _ended(away) and _ended(kept), "both grandchildren ended")
        # The child itself, and its group, which the grandchild in it shares, are never signalled.
        time.sleep(0.3)
        assert child.poll() is None
    finally:
        harness._end(child)


def test_end_under_ends_what_was_remembered_by_its_start_and_never_another_at_its_pid(tmp_path) -> None:
    pids = tmp_path / "pids"
    root = subprocess.Popen([sys.executable, "-I", "-c", NESTS, HOLDS, str(pids)], process_group=0)
    bystander = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], process_group=0)
    try:
        _until(lambda: pids.is_file() and len(pids.read_text().split()) == 2, "the pids written")
        middle, grandchild = map(int, pids.read_text().split())
        remembered = proc.snapshot(root.pid)
        assert {middle, grandchild} <= set(remembered)
        # The middle of the tree killed alone: its grandchild, in a session of its own, leaves the tree for PID 1.
        os.kill(middle, signal.SIGKILL)
        _until(lambda: grandchild not in proc.descendants(root.pid), "the grandchild out of the tree")
        remembered[bystander.pid] = "Thu Jan  1 00:00:00 1970"
        signalled = proc.end_under(root.pid, remembered)
        assert grandchild in signalled and bystander.pid not in signalled and root.pid not in signalled
        _until(lambda: _ended(grandchild), "the remembered grandchild ended")
        assert root.poll() is None and bystander.poll() is None
    finally:
        harness._end(root)
        bystander.kill()
        bystander.wait()


def test_end_under_with_nothing_remembered_reads_the_table_before_it_signals_anything(tmp_path) -> None:
    # Review 248, 2: the middle of the tree ended first would send its grandchild, in a session of its own, to PID 1,
    # where a table read after it finds it under nothing. Read first, the whole tree is ended with no snapshot.
    pids = tmp_path / "pids"
    root = subprocess.Popen([sys.executable, "-I", "-c", NESTS, HOLDS, str(pids)], process_group=0)
    found: list[int] = []
    try:
        _until(lambda: pids.is_file() and len(pids.read_text().split()) == 2, "the pids written")
        found = [int(each) for each in pids.read_text().split()]
        middle, grandchild = found
        assert os.getsid(grandchild) == grandchild != os.getsid(middle)
        assert sorted(proc.end_under(root.pid)) == sorted(found)
        _until(lambda: _ended(middle) and _ended(grandchild), "the middle and its grandchild ended")
        found = []
        assert root.poll() is None
    finally:
        for each in found:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(each, signal.SIGKILL)
        harness._end(root)


# A child that starts two of its own: one in a session of its own that starts NESTS's shape under it, as a child meant
# to outlive its run may start its own, and a sleeper in its group; their two pids to the last file named.
SPLITS = (
    "import subprocess, sys, time\n"
    "left = subprocess.Popen([sys.executable, '-I', '-c', *sys.argv[1:4]], start_new_session=True)\n"
    "other = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
    "open(sys.argv[4], 'w').write(f'{left.pid} {other.pid}')\n"
    "time.sleep(120)\n"
)


def test_end_under_never_signals_what_it_is_told_to_leave_nor_what_is_under_it(tmp_path) -> None:
    # A child meant to outlive the run, as the run's end leaves it (children.outliving), and what it started with it.
    nested, split = tmp_path / "nested", tmp_path / "split"
    root = subprocess.Popen(
        [sys.executable, "-I", "-c", SPLITS, NESTS, HOLDS, str(nested), str(split)], process_group=0
    )
    found: list[int] = []
    try:
        _until(
            lambda: all(each.is_file() and len(each.read_text().split()) == 2 for each in (nested, split)),
            "the pids written",
        )
        left, other = map(int, split.read_text().split())
        middle, grandchild = map(int, nested.read_text().split())
        found = [left, middle, grandchild]
        remembered = proc.snapshot(root.pid)
        assert {left, middle, other} <= set(remembered)
        signalled = proc.end_under(root.pid, remembered, leaving=[left])
        assert other in signalled and not set(found) & set(signalled)
        _until(lambda: _ended(other), "the other child ended")
        time.sleep(0.3)
        assert not any(_ended(each) for each in found) and root.poll() is None
        # And a snapshot told to leave it remembers nothing of it.
        assert not {left, middle} & set(proc.snapshot(root.pid, leaving=[left]))
    finally:
        for each in found:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(each, signal.SIGKILL)
        harness._end(root)


def test_end_under_with_a_table_it_cannot_read_says_so_and_signals_nothing(tmp_path, monkeypatch) -> None:
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], process_group=0)
    said: list[str] = []
    try:
        monkeypatch.setattr(proc.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError("no ps")))
        assert proc.end_under(child.pid, blind=said.append) == []
        monkeypatch.undo()
        assert len(said) == 1 and "no ps" in said[0], said
        assert child.poll() is None
    finally:
        harness._end(child)


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT])
def test_an_end_that_raises_nothing_still_tells_the_terminals_hold_it_waits_no_more(signum, monkeypatch) -> None:
    # The handler raises no end at once where the run is already closing; a question's hold still hears of the end
    # (live_region.ending), so that one stopped in the background stops no more after the shell's SIGCONT (review 68's
    # F1). Where the handler raises, the end unwinds the stop by itself; here nothing would.
    told: list[bool] = []
    monkeypatch.setattr(attached.live_region, "ending", lambda: told.append(True))
    monkeypatch.setattr(attached.live_region, "discard_typed", lambda: None)
    ended: list[int] = []
    ladder = object.__new__(attached._Ladder)
    ladder.pid, ladder.holding, ladder.noted, ladder.interrupts = os.getpid(), 0, [], 0
    ladder.closing, ladder.task, ladder.dies_of, ladder.dies_at = True, None, None, None
    ladder.loop = type("Loop", (), {"time": staticmethod(lambda: 1.0)})()
    ladder.end_tree = ended.append
    ladder.signalled(signum, None)
    assert told == [True], told
    assert ended == [signal.SIGTERM if signum == signal.SIGQUIT else signum] and ladder.dies_of == signum


def test_a_first_stop_says_who_stopped_the_run_from_where_and_what_ends_it_now(jobs_dir, monkeypatch) -> None:
    # Experiment 63's W3 and W8: a cancel's stop is said as one, from its terminal or else its pid; a detached run,
    # which has no Ctrl-C to type, is ended now by a second cancel.
    from claude_vm.runs import stop
    from claude_vm.schema import printer

    monkeypatch.setattr(printer, "_program", printer.PROGRAM)
    assert attached.BY_CANCEL == stop.BY
    job = jobs.create(jobs_dir, "deploy", "deploy alpha", "pve", ["alpha"], {"kind": "terminal"}, True)
    try:
        ladder = attached._Ladder(job)
        try:
            here = attached.STOPPING.format(grace=attached.STOP_GRACE, again="Ctrl-C")
            assert ladder.stopping_line({"by": attached.BY_TERMINAL}) == f"aw: {here}"
            by_cancel = {"by": stop.BY, "terminal": "/dev/pts/4", "pid": 4242}
            assert ladder.stopping_line(by_cancel) == f"aw: stopped by aw cancel from /dev/pts/4: {here}"
            by_cancel["terminal"] = None
            assert ladder.stopping_line(by_cancel) == f"aw: stopped by aw cancel from pid 4242: {here}"
            ladder.away = True
            away = attached.STOPPING.format(grace=attached.STOP_GRACE, again=f"aw cancel {job.id}")
            assert ladder.stopping_line(None) == f"aw: {away}" and "Ctrl-C" not in away
        finally:
            ladder.loop.close()
            rundir.remove(job)
    finally:
        jobs.drop(job)


def test_a_run_that_stops_itself_does_as_a_first_ctrl_c_and_fails_with_why(home, jobs_dir, tmp_path) -> None:
    """Card L20e (§16.10): Context.stop, a run lock lost, is the ladder's first Ctrl-C - the Ansible child has its
    SIGINT and finishes the task under way, X75's known gap - and the run fails, its exit failed's, never cancelled; its
    record's stop the run's own, a second stop taking nothing."""
    why = "the run lock on alpha was lost: its session ended"
    with _run(home, tmp_path, jobs_dir, "lost-lock", 5) as (process, said):
        process.wait(timeout=60)
    err = (tmp_path / "err").read_text()
    assert process.returncode == EXITS["failed"], err
    assert (tmp_path / "finishes.ended").is_file(), "the task under way finished after the stop"
    assert _ended_as(jobs_dir, said) == ("failed", EXITS["failed"], why)
    assert _record(jobs_dir, said)["stop"]["by"] == attached.BY_RUN
    assert f"aw: {why}\naw: stopping: " in err and "a second stop" not in err, err


def test_a_stop_a_cancel_recorded_is_said_as_the_cancel_s(jobs_dir, monkeypatch) -> None:
    # Review 310's low: a run a cancel stopped took no Ctrl-C; one a terminal stopped did.
    from claude_vm.runs import stop
    from claude_vm.schema import printer

    monkeypatch.setattr(printer, "_program", printer.PROGRAM)
    job = jobs.create(jobs_dir, "deploy", "deploy alpha", "pve", ["alpha"], {"kind": "detach"}, False)
    try:
        ladder = attached._Ladder(job)
        try:
            said = {}
            for by in ("terminal", stop.BY):
                job._change(lambda record, by=by: {**record, "stop": {"by": by, "at": 1.0}})
                for why in (attached.BY_CTRL_C, attached.BY_CTRL_C_TWICE):
                    monkeypatch.setattr(ladder, "_outcome", lambda why=why: ("cancelled", 130, why, None))
                    said[by, why] = ladder.outcome()[2]
            assert said == {
                ("terminal", attached.BY_CTRL_C): attached.BY_CTRL_C,
                ("terminal", attached.BY_CTRL_C_TWICE): attached.BY_CTRL_C_TWICE,
                (stop.BY, attached.BY_CTRL_C): "stopped by aw cancel",
                (stop.BY, attached.BY_CTRL_C_TWICE): "stopped by aw cancel, then ended at once by a second",
            }
        finally:
            ladder.loop.close()
            rundir.remove(job)
    finally:
        jobs.drop(job)
