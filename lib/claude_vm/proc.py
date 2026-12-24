"""The processes under one, and their end: what a kill must reach beyond the process group it was sent to.

A playbook's task runs in a worker ansible-core forks and detaches - `WorkerProcess._detach` (2.22): `setsid`, its stdio
on `/dev/null` - a session and process group of its own. ansible-core sends that worker a SIGINT or SIGTERM of its own
on (`TaskQueueManager._signal_handler`), but a SIGKILL, or a SIGHUP, which it does not handle, ends the playbook and
leaves the task in flight behind, reparented and idle for good; a part's child (`tools/live`) runs in a session of its
own for the same reason, and what it starts may again. `descendants` reads the table `ps` prints, which macOS and Linux
both have, and must be read before anything is signalled: a dead parent's children move to PID 1, or to a subreaper,
where nothing leads to them. `snapshot` keeps a tree with each process's start, for an `end` after part of it has gone:
a pid remembered is signalled only while the process of that start is still at it, never once another has it. `carrying`
finds a tree's processes by a mark their environment carries, where this system shows environments (Linux's /proc,
macOS's ps -E), for a worker that left its tree before any snapshot could see it. `end` signals a process, every process
under it and each of their groups but this process's own and, where the table was read, those of the processes above it
(`_above`), so a child started in this group, or in the group of one above it, is ended alone, never this process or one
above it with it; the root's group is signalled whether or not it can still be looked up, since both callers start it as
a group leader, a child that has exited, a zombie, no longer answers for its group on macOS, and its children moved on
the moment it exited, found under it no more. `end_under` signals what is under a process and never the process, its
group or this one's: the new engine's run ends what it started, and goes on to say how it ended. An end that kills
(SIGKILL) stops what its read found first (SIGSTOP), and reads the table again for what they forked or left meanwhile,
stopping that too, until a read finds nothing new or one cannot be made, then kills it and their groups: a stopped
process forks nothing and exits no parent, and a worker forked between a read and a kill into a session of its own was
PID 1's by the kill, out of reach. The stop goes to each pid a read named, never to a group: a group's stop reaches what
no read named, which can leave the group as the stop reaches it (a `setsid`) and, where no later read names it, is named
by no kill: it stayed stopped for good (`test_processes.py`'s group-leaving case). So each read names every member of a
group the kill signals, by the group ps lists beside each process, with what is under it (`_named`): each is stopped
and killed by its own pid, even where it leaves the group after the read, where unnamed it would run through the rounds
and could `setsid` out of the kill, or fork a worker that does - the children of a root that exited above all, found
under it no more. They are not among the pids an end returns, which its parentage and starts named. After `ROUNDS`
reads, what the last found is killed unstopped. Nothing stopped is continued: SIGKILL ends it stopped. The stop, the
reads and the kill run on a thread of their own, started before anything is stopped, which runs no handler: a
handler's raise in the caller cuts none of it short. Whichever of the two claims the end first ends it, and the other
leaves it: where that thread cannot start (a task limit a fork storm reaches), or a raise in the caller comes before
the thread has claimed it, nothing is stopped and the kill goes out from the caller, once. What the thread raises is
raised in the caller after the kill, which waits for it even where its wait is cut short by a raise. SIGQUIT is held
off in both meanwhile, since its default (a Ctrl-\\) would end the process between the stop and the kill and leave the
tree stopped. A SIGTERM or SIGHUP end stops nothing, since a stopped process could take no grace; what outlives it is
killed by a later end. `end_under` also ends each process carrying a mark it is given (`carrying`'s), with what is
under it, as layer1's end does: a worker whose parent exited before the end is under no process the end reads. On
macOS a word of a process's arguments that is the mark reads as carrying it too (ps -E prints the environment after
them): the value is the job's own, random, so a process whose arguments name it was handed it by the run. The
environments are read once an end, at its first read, and on macOS in the same ps as the table. The interrupts are held
off while the table is read and the tree signalled, since a second one - a hangup moments after a kill - would otherwise
end the end itself. `_held_off` holds them around a call: blocked and put back by `_signal`'s own call, which changes
the mask before it runs a handler due, the block inside the `try` that puts it back and that `try`'s body one call, so
that a handler that raises anywhere in the hold leaves none of them blocked in the thread, for every program it starts
after. A loop stays out of the `try` itself: CPython 3.14's exception table leaves out the backward jump an `if` with no
`else` ends a loop's body with, where a handler's raise passes the `finally` by.

On Linux a process in its exec reads its environment empty while the kernel lays it out (§16.10), so `carrying`
reads again each process that reads it empty while it has a program, every ENVIRON_STEP for ENVIRON_WAIT at most a
read: a zombie and a kernel thread, which have none, are read once, and a read that finds no empty one waits for
nothing.

A mask is a thread's own: a signal sent to the process goes to any thread that does not block it, and Python then runs
its handler in the main thread wherever that is, inside the hold too. So in a process whose main thread takes this hold
every thread starts with HELD blocked and keeps it - a pool's by its initializer (`held`), any other started inside the
hold, since a thread takes its maker's mask - and a signal sent meanwhile waits for the hold's end: `aw status`'s
pools and its hosts' readers, what a probe's thread starts, the parts' engine's poller and the live region's spinner.
A child takes its thread's mask through exec, so a program such a thread starts unblocks them before its exec
(`unheld`, its preexec_fn) and takes a Ctrl-C, a hangup or a kill as any other. The new engine's run holds by its
ladder's own as well (runs/attached.py's `_held`), whose handler only takes note whatever thread is handed the signal,
and its threads, which start the programs of its calls, block nothing.

Imported as claude_vm.proc, by the parts' engine, the new engine's runs/attached.py and tests/unit/harness.py
(docs/architecture/custom-code.md §7.10).
"""

from __future__ import annotations

import _signal as c_signal  # pyrefly: ignore[missing-import]
import contextlib
import os
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Iterable

# Held off while a tree is read and signalled: one of them arriving then would abandon the end half way.
HELD = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
# The table as ps lists it, after the pid ps runs as, which the shell's exec keeps: the one line _table leaves out.
# Each start in C's locale, five words (lstart), so that one read with a command after it splits as one without.
OWN_PS = 'echo "$$" && LC_ALL=C exec ps -axo pid=,ppid=,pgid=,lstart='
ENVIRON = "/proc/{pid}/environ"
# The most an end waits, once, for a running process whose environment reads empty to read it, and how often it reads
# again meanwhile: one in its exec reads it empty while the kernel lays out its new environment (§16.10).
ENVIRON_WAIT = 0.1
ENVIRON_STEP = 0.002
SHOWN_PS = "exec ps -axEww -o pid=,command="
# The table and, after each start, the command with its environment (macOS's ps -E): an end's one read of both.
SHOWN_TABLE_PS = 'echo "$$" && LC_ALL=C exec ps -axEww -o pid=,ppid=,pgid=,lstart=,command='
# The most reads of the table an end that kills makes after its first, each for what the tree it stopped forked or left
# meanwhile.
ROUNDS = 8

Table = dict[int, tuple[int, str, int]]
Find = Callable[[Table, Iterable[int]], list[int]]


class Blind(OSError):
    """The process table could not be read: ps is missing, or failed."""


def _table() -> Table:
    """Every process by pid, with its parent's, its start and its group, as ps lists them now; never the ps that read
    them, which has ended by then and whose pid another process may take."""
    return _listed(_ps(OWN_PS))[0]


def _shown_table(mark: str) -> tuple[Table, list[int]]:
    """The table (_table) and the pids whose command, the environment after it (ps -E), holds mark as a whole word, in
    one ps; Blind when ps cannot be read so."""
    return _listed(_ps(SHOWN_TABLE_PS), mark)


def _ps(command: str) -> str:
    try:
        return subprocess.run(
            ["sh", "-c", command], capture_output=True, text=True, errors="replace", check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError) as error:
        raise Blind(f"the process table could not be read ({error}): the group ended, what left it not") from error


def _listed(out: str, mark: str | None = None) -> tuple[Table, list[int]]:
    """ps's lines after the pid it ran as, which they leave out: each process's parent, start (its five words, one space
    between) and group, and the pids whose words after the start hold mark as a whole word, of the environment or of
    the arguments before it (the module's docstring)."""
    own, _, out = out.partition("\n")
    table: Table = {}
    marked: list[int] = []
    for line in out.splitlines():
        fields = line.split(None, 8)
        if len(fields) >= 8 and all(each.isdigit() for each in fields[:3]):
            table[int(fields[0])] = (int(fields[1]), " ".join(fields[3:8]), int(fields[2]))
            if mark is not None and mark in "".join(fields[8:]).split():
                marked.append(int(fields[0]))
    if own.strip().isdigit():
        table.pop(int(own), None)
    return table, [each for each in marked if each in table]


def descendants(pid: int, table: Table | None = None) -> list[int]:
    """Every process under pid as ps lists them now, each before its own children; Blind when ps cannot be read."""
    table = _table() if table is None else table
    children: dict[int, list[int]] = {}
    for child, (parent, _, _) in table.items():
        children.setdefault(parent, []).append(child)
    found: list[int] = []
    queue = [pid]
    while queue:
        for child in children.get(queue.pop(0), []):
            if child not in found and child != pid:
                found.append(child)
                queue.append(child)
    return found


def _left_out(leaving: Iterable[int], table: Table) -> set[int]:
    """Each of leaving and everything under it, as the table lists them."""
    left: set[int] = set()
    for each in leaving:
        left |= {each, *descendants(each, table)}
    return left


def snapshot(pid: int, *, leaving: Iterable[int] = ()) -> dict[int, str]:
    """Every process under pid with its start, to remember a tree by before part of it ends; never one of leaving, nor
    anything under one, read from the same table (the new engine's run leaves a shared master's open out, and a child
    meant to outlive it)."""
    table = _table()
    left = _left_out(leaving, table)
    return {each: table[each][1] for each in descendants(pid, table) if each not in left}


def carrying(name: str, value: str) -> dict[int, str] | None:
    """Every process whose environment, as at its exec, holds name=value, with its start as snapshot keeps it: what a
    child left behind, found by the mark it carries, for end_left. Read from /proc/<pid>/environ (Linux), one in its
    exec read again a moment (_carry), else from ps -E (macOS); None where neither shows it (a ps that takes no -E);
    Blind when ps cannot be read."""
    found = _carrying(name, value)
    if found is None:
        return None
    table = _table()
    return {each: table[each][1] for each in found if each in table}


def _carrying(name: str, value: str) -> list[int] | None:
    """The pids whose environment holds name=value (carrying), None where this system shows no environment."""
    if os.path.isfile(ENVIRON.format(pid="self")):
        return _carry([int(each) for each in os.listdir("/proc") if each.isdigit()], f"{name}={value}".encode())
    return _shown(f"{name}={value}")


def _shown(mark: str) -> list[int] | None:
    """The pids whose command, as ps -E shows it with the environment after it, word by word and unquoted, holds mark as
    a whole word; None where ps takes no -E."""
    try:
        out = subprocess.run(
            ["sh", "-c", SHOWN_PS], capture_output=True, text=True, errors="replace", check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    found: list[int] = []
    for line in out.splitlines():
        pid, _, shown = line.strip().partition(" ")
        if pid.isdigit() and mark in shown.split():
            found.append(int(pid))
    return found


def _carry(pids: list[int], mark: bytes) -> list[int]:
    """Of pids, those whose environment holds mark as a whole variable; one that reads empty while it runs a program
    (_runs), in its exec, read again every ENVIRON_STEP till it reads one, ENVIRON_WAIT at most after the first read
    of them all; a zombie's or a kernel thread's, empty for good, never read again."""
    found: list[int] = []
    deadline: float | None = None
    while True:
        empty: list[int] = []
        for each in pids:
            environment = _environ(each)
            if environment == b"":
                if _runs(each):
                    empty.append(each)
            elif environment is not None and mark in environment.split(b"\0"):
                found.append(each)
        if not empty:
            return found
        deadline = time.monotonic() + ENVIRON_WAIT if deadline is None else deadline
        if time.monotonic() >= deadline:
            return found
        time.sleep(ENVIRON_STEP)
        pids = empty


def _environ(pid: int) -> bytes | None:
    """/proc/<pid>/environ as it reads now; None where it cannot be read (gone, or another's)."""
    try:
        with open(ENVIRON.format(pid=pid), "rb") as environ:
            return environ.read()
    except OSError:
        return None


def _runs(pid: int) -> bool:
    """Whether pid has a program (/proc/<pid>/exe), which a zombie and a kernel thread have not."""
    try:
        os.readlink(f"/proc/{pid}/exe")
    except OSError:
        return False
    return True


def _signal(pids: list[int], groups: set[int], signum: int, spared: frozenset[int] = frozenset()) -> None:
    """Signal each of pids, and but for SIGSTOP their groups and groups, but this process's own group and the groups
    spared; each pid's group added to groups, for the kill after a stop."""
    own = os.getpgrp()
    for each in pids:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            groups.add(os.getpgid(each))
    if signum != signal.SIGSTOP:
        for group in groups - {own, *spared}:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(group, signum)
    for each in pids:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(each, signum)


def _read(marked: tuple[str, str] | None) -> tuple[Table, dict[int, str]]:
    """The table and each process of it carrying marked (carrying's) with its start, read once for an end: from /proc
    before the table (Linux), as carrying reads them, so one found on a second read, just forked, is in it; else in
    the ps that reads it (_shown_table), else none carrying it."""
    if marked is None:
        return _table(), {}
    found: Iterable[int]
    if os.path.isfile(ENVIRON.format(pid="self")):
        found = _carrying(*marked) or ()
        table = _table()
    else:
        try:
            table, found = _shown_table("=".join(marked))
        except Blind:
            table, found = _table(), ()
    return table, {each: table[each][1] for each in found if each in table}


def _above(table: Table) -> frozenset[int]:
    """This process's group and the group of each process above it, as table lists their parents: groups an end never
    signals, nor names a member of (_named), so that it never stops or kills itself or what started it."""
    above, seen, each = {os.getpgrp()}, set[int](), os.getppid()
    while each in table and each not in seen:
        seen.add(each)
        above.add(table[each][2])
        each = table[each][0]
    return frozenset(above)


def _named(find: Find, table: Table, named: list[int], groups: set[int], spared: frozenset[int]) -> list[int]:
    """What find takes under each process of table in a group the kill signals (groups, and each named or found pid's
    group as table lists it, but none, this process's and spared), that named lacks, until no group is new: the
    members no parentage names, each stopped and killed by its own pid (the module's docstring)."""
    unsignalled = {0, os.getpgrp(), *spared}
    found: list[int] = []
    while True:
        signalled = {*groups, *(table[each][2] for each in (*named, *found) if each in table)} - unsignalled
        members = [each for each, (_, _, group) in table.items() if group in signalled]
        more = [each for each in find(table, members) if each not in named and each not in found]
        if not more:
            return found
        found.extend(more)


def _ended(
    find: Find,
    table: Table | None,
    groups: set[int],
    signum: int,
    spared: frozenset[int] = frozenset(),
) -> list[int]:
    """find(table)'s pids, their groups and groups signalled with signum, but the groups of this process and of those
    above it where table was read (_above), and spared; for SIGKILL, where the table was read and found something, the
    pids and every member of those groups (_named) stopped first, each alone, then they and the groups killed
    (_killing), SIGQUIT held off in this thread and so in the end's own, since its default would end this process
    between the stop and the kill. The pids signalled, the members aside."""
    pids = find(table or {}, ())
    spared = spared if table is None else spared | _above(table)
    if signum != signal.SIGKILL or table is None or not (pids or groups):
        _signal(pids, groups, signum, spared)
        return pids
    members = _named(find, table, pids, groups, spared)
    _held_off(lambda: _killing(find, pids, members, groups, spared), (signal.SIGQUIT,))
    return pids


def _killing(
    find: Find,
    pids: list[int],
    members: list[int],
    groups: set[int],
    spared: frozenset[int],
) -> None:
    """pids and members stopped and killed on a thread of their own (_killed), started before anything is stopped, by
    whichever side claims the end first: where the thread cannot start, or a raise here comes before it has claimed it,
    nothing is stopped and the kill goes out from here; a second raise before that kill leaves the tree running,
    unstopped. A raise in the join waits for the thread too: what the thread raised is raised here once it has ended."""
    claim, raised = threading.Lock(), list[BaseException]()
    try:
        thread = threading.Thread(
            target=_killed, args=(claim, raised, find, pids, members, groups, spared), name="proc-end"
        )
        _held_off(thread.start)
    except BaseException as error:
        if claim.acquire(blocking=False):
            _signal([*pids, *members], groups, signal.SIGKILL, spared)
        if isinstance(error, RuntimeError) and "start new thread" in str(error):
            return
        raise
    try:
        thread.join()
    except BaseException as error:
        thread.join()
        if raised:
            raise error from raised[0]
        raise
    if raised:
        raise raised[0]


def _killed(
    claim: threading.Lock,
    raised: list[BaseException],
    find: Find,
    pids: list[int],
    members: list[int],
    groups: set[int],
    spared: frozenset[int],
) -> None:
    """On the end's own thread, which runs no signal's handler, where it claims the end: pids and members stopped
    (_stopped), then killed whatever came between, a raise kept in raised for the caller."""
    if not claim.acquire(blocking=False):
        return
    try:
        _stopped(find, pids, members, groups, spared)
    except BaseException as error:
        raised.append(error)
    finally:
        _signal([*pids, *members], groups, signal.SIGKILL, spared)


def _stopped(
    find: Find,
    pids: list[int],
    members: list[int],
    groups: set[int],
    spared: frozenset[int],
) -> None:
    """pids and members stopped, each alone (_signal), their groups kept for the kill, and the table read again, what
    find finds in it that neither holds added to pids and the members it names (_named) to members, stopped too, until
    a read finds nothing new or one cannot be made; once ROUNDS reads have, what the last found is added unstopped, for
    the kill."""
    for _ in range(ROUNDS):
        _signal([*pids, *members], groups, signal.SIGSTOP, spared)
        try:
            table = _table()
        except Blind:
            return
        more = [each for each in find(table, ()) if each not in pids and each not in members]
        pids.extend(more)
        named = _named(find, table, [*pids, *members], groups, spared)
        members.extend(named)
        if not (more or named):
            return


def _held_off[T](call: Callable[[], T], signals: Iterable[int] = HELD) -> T:
    """call() with signals (HELD) held off in this thread, and what it returns (the module's docstring says how)."""
    held = c_signal.pthread_sigmask(signal.SIG_BLOCK, ())
    try:
        c_signal.pthread_sigmask(signal.SIG_BLOCK, signals)
        return call()
    finally:
        c_signal.pthread_sigmask(signal.SIG_SETMASK, held)


def held() -> None:
    """HELD blocked in this thread for good: a pool's initializer, in a process whose main thread takes the hold (the
    module's docstring)."""
    c_signal.pthread_sigmask(signal.SIG_BLOCK, HELD)


def unheld() -> None:
    """HELD unblocked: the preexec_fn of a program started from a thread that holds them (held), in the child before its
    exec, which keeps the mask. One call that takes no lock, as is safe in a child forked beside other threads."""
    c_signal.pthread_sigmask(signal.SIG_UNBLOCK, HELD)


def end(
    pid: int,
    *,
    remembered: dict[int, str] | None = None,
    signum: int = signal.SIGKILL,
    blind: Callable[[str], None] | None = None,
) -> list[int]:
    """Signal a process, every process under it and their groups other than this one's; the pids signalled, but the
    members of their groups a kill names (the module's docstring).

    remembered, a snapshot from before part of the tree ended: each pid in it is signalled, with what is under it,
    only while a process of that start is still at it. blind, called with the message, is how a table that cannot be
    read is said: the process and its group are then ended as before, and what left the group is not.
    """
    return _held_off(lambda: _end(pid, remembered, signum, blind))


def _end(pid: int, remembered: dict[int, str] | None, signum: int, blind: Callable[[str], None] | None) -> list[int]:
    table: Table | None
    try:
        table = _table()
    except Blind as error:
        table = None
        if blind is not None:
            blind(str(error))

    def find(table: Table, also: Iterable[int]) -> list[int]:
        pids = [pid, *descendants(pid, table)]
        found = [each for each, started in (remembered or {}).items() if table.get(each, (None, None))[1] == started]
        for each in (*found, *also):
            if each not in pids:
                pids.extend(under for under in (each, *descendants(each, table)) if under not in pids)
        return pids

    return _ended(find, table, {pid}, signum)


def end_under(
    pid: int,
    remembered: dict[int, str] | None = None,
    signum: int = signal.SIGKILL,
    *,
    blind: Callable[[str], None] | None = None,
    leaving: Iterable[int] = (),
    marked: tuple[str, str] | None = None,
) -> list[int]:
    """Signal every process under pid and their groups, and never pid itself, its group or this process's: the new
    engine's run ending what it started (§16.8), where end would signal the run itself.

    remembered, a snapshot from before part of the tree ended: each pid in it is signalled, with what is under it,
    only while a process of that start is still at it, and never pid. A process under pid in pid's own group is
    signalled alone, as end signals a child of this group. leaving, processes never signalled, nor anything under one,
    read from the same table: the new engine's children meant to outlive their run. blind, called with the message, is
    how a table that cannot be read is said: nothing is signalled then, since only the table leads to what is under
    pid. marked, a name and a value: each process whose environment holds name=value (carrying), read once at the
    end's first read, is signalled too, with what is under it, as layer1's end signals what carries its mark, but one
    of leaving: the new engine's run's children carry its job's mark. The pids signalled.
    """
    return _held_off(lambda: _end_under(pid, remembered, signum, blind, leaving, marked))


def _end_under(
    pid: int,
    remembered: dict[int, str] | None,
    signum: int,
    blind: Callable[[str], None] | None,
    leaving: Iterable[int],
    marked: tuple[str, str] | None,
) -> list[int]:
    try:
        table, carried = _read(marked)
    except Blind as error:
        if blind is not None:
            blind(str(error))
        return []
    leaving = list(leaving)
    sought = {**(remembered or {}), **carried}

    def find(table: Table, also: Iterable[int]) -> list[int]:
        left = _left_out(leaving, table) | {pid, os.getpid()}
        pids = [each for each in descendants(pid, table) if each not in left]
        found = [each for each, started in sought.items() if table.get(each, (None, None))[1] == started]
        for each in (*found, *also):
            if each not in pids and each not in left:
                pids.extend(
                    under for under in (each, *descendants(each, table)) if under not in pids and under not in left
                )
        return pids

    spared = {pid}
    with contextlib.suppress(ProcessLookupError, PermissionError):
        spared.add(os.getpgid(pid))
    return _ended(find, table, set(), signum, frozenset(spared))


def end_left(remembered: dict[int, str], *, signum: int = signal.SIGKILL) -> list[int]:
    """Signal what a snapshot remembered of a tree whose root has gone, a while after: each pid still at the start
    remembered, every process under it and their groups other than this one's - never the root's pid or group, which
    another process may have by then. The pids signalled; none when the table cannot be read."""
    return _held_off(lambda: _end_left(remembered, signum))


def _end_left(remembered: dict[int, str], signum: int) -> list[int]:
    try:
        table = _table()
    except Blind:
        return []

    def find(table: Table, also: Iterable[int]) -> list[int]:
        pids: list[int] = []
        found = [each for each, started in remembered.items() if table.get(each, (None, None))[1] == started]
        for each in (*found, *also):
            if each not in pids:
                pids.extend(under for under in (each, *descendants(each, table)) if under not in pids)
        return pids

    return _ended(find, table, set(), signum)
