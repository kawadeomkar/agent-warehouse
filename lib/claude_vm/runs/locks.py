"""The kernel's file locks a run holds: the fleet's, each machine's by its host and its name, and the short sections it
waits for (docs/architecture/engine/8-runs.md §16.8).

Every lock is `fcntl.flock` on a file of the state folder's `locks/` (fleet/paths.py's `locks_dir`), but a folder's
(`FOLDER_LOCK`, in the folder it holds: init --import's staging folder, or a controller's client folder for `aw mcp`),
opened here alone at mode 0600, never through a link, and kept open for as long as it is held. As Python opens every
descriptor, no child inherits one, and the one way a run starts a child refuses one (runs/children.py's HOLDERS reads
`locks_held`). The kernel lets a lock go when the process that holds it ends, however it ends: nothing is ever released
by hand, nothing is left to clear, and no pid or process's start is read to decide a lock. That rests on one rule: a
lock file is never removed, nor `locks/`, nor the state folder that holds it, and every cleanup keeps `locks/` (a few
empty files). A flock is held on the file, not its name: once a file is unlinked under its holder, the next run makes a
new one of the same name and takes the same lock beside the first. Nothing here removes one; a folder's goes with its
folder, removed by its holder alone (the import's own removal, or the ladder's of the run's `own_dir`), and a client
folder's is never removed. The files of `locks/`:

- `fleet`: shared by a run that names machines, exclusive for one that names none, and for `exclusive`.
- `machine-<host>@<name>`, one for each machine, exclusive: `<host>` is the Proxmox host's name, or for an adopted
  machine the word `machines`, which hosts/model.py's RESERVED keeps from every host, and `@` is in neither name's
  pattern. A host and a name exist before the VM does, so a run that makes alpha and one that configures it take one
  lock, from before the VM exists to its deletion. The name is folded to lower case, so that Alpha and alpha are one
  lock on every disk, as they are on macOS's: it only ever refuses more.
- A short section, `<word>-<host>`, its word one that runs/lock_sets.py names (`nextid` and `template`, in the order
  they nest).

`take(job, kind, machines, policy)` takes a run's locks once, after its job is made and before its body starts
(runs.run, which works the kind out with lock_sets.locks_for): for the kind `machines`, the fleet's lock shared where
machines are named and exclusive where none are, then each machine's exclusive; for `fleet`, the fleet's exclusive
whatever is named; for `none`, nothing. The policy is the setting run_lock's, `machine` or `fleet`, under which every
run that takes a lock takes the fleet's exclusively. Nothing waits: each lock is tried without
waiting, and all or none: on the first refused, every lock taken is let go and `Held` is raised with its sentence. They
are tried in the order of the files' names, whatever order the machines were given in, so that of two runs over
overlapping machines one always goes on: the run refused at a lock was refused by one that is past it, so a chain of
refusals ends in a run that went on, where two runs taking `a, b` and `b, a` each in its own order would each take its
first and both be refused at their second. A run writes its job's ID into each lock file it holds exclusively, one line
at offset 0 by one pwrite, never truncated (on NFS a truncate costs about 3 ms a lock): a reader takes the first line,
and believes it only for a job that still runs by its own lock (job.py's `state`) and names the lock in its record. So a
refusal names the holder's job, its command, its start and the line that cancels it, printed by the one printer of a
command; and where it cannot tell (the holder's record unread, its job starting or ending, a start no clock can say,
an error reading its job's folder or lock), it says so and never fails on what it reads. A fleet's lock held shared
names no one holder: runs on machines of this fleet are under way. The names of the locks a run holds go into its
record.

`exclusive(state, command)` holds the fleet's lock exclusively for one write of a verb that is no run (`host <name>`,
`vault --rotate`), for `just clean`'s part of the state folder (prune.py's `clean`), or for the whole of an `install`
whose job goes outside the fleet (cli/install.py): its command, as typed, is written as the holder's record for a
person who reads the file, and the lock is let go at the block's end. A refusal never names that command: the record
stays when the write ends, and the fleet's lock is also held, for microseconds, by a holder that writes no record of
its own (a run in the moment before it writes its job's ID), so a refused run is told that the fleet is held for one
write or by a run that is starting or ending, and no line to cancel it, since there may be no job.

`section(ctx, name)` takes a short section's lock and waits for it, with a `waiting` event that names it, and ends its
wait once the run is stopping; once it is taken it clears that wait alone, never another's. A section is entered
outside any shield (attached.Context.shield): a Ctrl-C sets the run's stop inside a shield too, and ends the wait the
shield was there to outlast. It waits by trying again every POLL seconds, since a thread blocked in flock cannot be
cancelled: so the sections keep no queue, and a stream of clones can keep a template's build waiting, which the
sections' shortness makes acceptable. A process enters a section by one entry of its own first, so the file's lock
only ever stands between processes: its shared entries share one descriptor and one hold, counted, and an exclusive
entry waits for the count to reach 0, as shared ones wait for it. Both are taken whole (runs/whole.py), and let go with
no point where an end at once can be raised before the descriptor's close.

`short(state, target)` is the short lock of one read and write of a file (the settings, the hosts' files, the fleet's
record, client.yml, the SSH config, the known-hosts file, a job's record): a lock file of its own in locks/, named from
the target's real path, waited for, this process's other threads first, all of it whole (runs/whole.py). Never a file
beside the target, and never a folder's flock, which macOS's NFS takes and keeps nothing by.

A process never opens a lock file it holds a second time (on macOS's NFS the second open is granted and its close lets
the first go): the files it holds are kept by their identity, a probe of one answers from what it holds, a second take
of one is refused, and its holder's record is read through the descriptor that holds it.

Standard library only, with job.py, lock_sets.py, fleet/paths.py, the patterns, text.py and the printer of a command
(schema/printer.py); asyncio is imported inside `section`.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import stat
import threading
import time
from collections.abc import AsyncGenerator, Generator, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from claude_vm.fleet import files, paths
from claude_vm.runs import job as jobs
from claude_vm.runs import lock_sets
from claude_vm.runs.whole import HOLD
from claude_vm.schema import patterns, printer
from claude_vm.text import plain_text

if TYPE_CHECKING:
    from claude_vm.runs.attached import Context

# The kinds of lock a run takes, as lock_sets.locks_for works one out from the table's column `locks` and the run's
# words: the fleet's shared and each machine's (with none named, the fleet's exclusive); the fleet's exclusive; none.
KINDS = lock_sets.KINDS
MACHINES, FLEET_KIND, NONE = KINDS
# The policies a run takes its locks under: the setting run_lock's two values, machine (the default) and fleet (every
# run that takes a lock takes the fleet's exclusively).
POLICIES = ("machine", "fleet")
# The fleet's lock file, and the start of a machine's.
FLEET = "fleet"
RELEASES_LOCK = ".lock"
FOLDER_LOCK = ".held"
MACHINE = "machine-"
# The host of an adopted machine, which no Proxmox host may be named (hosts/model.py's RESERVED).
ADOPTED = "machines"
# A short section's lock file: a word lock_sets.py names, a dash and the host's name (lock_sets.section_name).
SECTION = re.compile(rf"(?:{'|'.join(lock_sets.SECTIONS)})-(?:{patterns.PATTERNS['current_host'].text})")
SHORT = "short-"
SHORT_DIGEST = 32
# How each lock is held, as the record names it.
HOW = {fcntl.LOCK_SH: "shared", fcntl.LOCK_EX: "exclusive"}
# How often a section that waits tries again.
POLL = 0.02
# The most of a holder's record that is read: its one line.
RECORD_MOST = 4096
# The states of a job that still runs by its own lock.
RUNNING = ("running", "cancelling")

# The locks each job of this process took, by the job's folder's real path: each lock's file name, the descriptor that
# holds it and how. Kept open as long as this process lives: nothing lets a run's locks go but take's all or none.
_TAKEN: dict[str, list[tuple[str, int, int]]] = {}
# The descriptors of the fleet's lock `exclusive` holds and of the sections this process is in, each with the lock's
# name, for as long as each block lasts.
_IN_BLOCKS: dict[int, str] = {}
_HOLDING: dict[tuple[int, int], tuple[int, int]] = {}  # §16.8
_INSIDE: dict[str, threading.Lock] = {}  # §16.8
_ENTERED: dict[str, _Entered] = {}  # §16.8
_SHORT_BY: dict[str, int] = {}  # §16.8
_KNOWN: dict[int, tuple[int, int]] = {}  # §16.8


class _Entered:
    """A section this process is in, by its file's real path: its entries, the descriptor they share once the first has
    opened it, and how its lock is held and by which identity once the first has taken it."""

    __slots__ = ("count", "held", "how", "known")
    count: int
    held: int | None
    how: int
    known: tuple[int, int] | None

    def __init__(self) -> None:
        self.count, self.held, self.how, self.known = 1, None, 0, None


class Held(Exception):
    """A lock that another run, or a verb's one write, holds: refused at once, and nothing of this run's is held. The
    sentence says who holds it: its job, its command, its start and the line that cancels it, where that can be told."""

    def __init__(self, sentence: str, lock: str, job: str | None = None) -> None:
        super().__init__(sentence)
        self.sentence = sentence
        self.lock = lock
        # The holder's job, where the sentence names one.
        self.job = job

    def leaving(self, line: str) -> Held:
        """The same refusal, saying too what this run's dropped job left (job.py's drop)."""
        return Held(f"{self.sentence}; this run's {plain_text(line)}", self.lock, self.job)


def policy_of(run_lock: str) -> str:
    """The policy a run takes its locks under: the setting run_lock's value, held to POLICIES."""
    if run_lock not in POLICIES:
        raise ValueError(f"run_lock is one of {', '.join(POLICIES)}, not {run_lock!r}")
    return run_lock


def machine_lock(host: str, name: str) -> str:
    """A machine's lock file's name, from its host and its name in the fleet alone: never from what Proxmox or the
    machine says of it. The host is a host's name or ADOPTED, and the name one name of the command line's, taken as the
    VM it names (patterns.named_vm) so that the lock is the same on every disk and for every spelling of one VM."""
    if not isinstance(host, str) or not (host == ADOPTED or patterns.full("current_host", host)):
        raise ValueError(f"{host!r} is no host's name, nor {ADOPTED!r} for an adopted machine")
    if not isinstance(name, str) or "," in name or not patterns.full("vm_name", name):
        raise ValueError(f"{name!r} is not one machine's name")
    return f"{MACHINE}{host}@{patterns.named_vm(name)}"


def described(name: str) -> str:
    """A lock file's name as a sentence says it."""
    if name == FLEET:
        return "the fleet"
    if name.startswith(MACHINE) and "@" in name:
        host, machine = name.removeprefix(MACHINE).split("@", 1)
        return f"the adopted machine {machine}" if host == ADOPTED else f"{machine} on {host}"
    return f"the section {name}"


def _one_line(value: str) -> str:
    """value made plain and kept to one line, as a sentence quotes it."""
    return " ".join(plain_text(value).split())


def _key(job: jobs.Job) -> str:
    """The key of a job this process made; refused for any other."""
    if job._held_here() is None:
        raise RuntimeError(f"job {job.id} is not this process's: only the run that made a job takes its locks")
    return jobs._key(job.folder)


def _state_of(job: jobs.Job) -> Path:
    """The state folder a job is in: its folder is jobs/<id> there, beside locks/."""
    if job.folder.parent.name != paths.JOBS:
        raise ValueError(f"job {job.id} is not in a state folder's {paths.JOBS}/: its locks are beside it there")
    return job.folder.parent.parent


def _folder(state: str | os.PathLike[str]) -> Path:
    """The state folder's locks/, made as every folder of the fleet's is (fleet/files.py's folder): at DIR_MODE where
    it is missing, and refused where a link stands in its place."""
    return files.folder(Path(state) / paths.LOCKS)


def _inode(found: os.stat_result) -> tuple[int, int]:
    return found.st_dev, found.st_ino


def _holding(path: Path) -> tuple[int, int] | None:
    """The descriptor by which this process holds path's lock, and how, found by the file's identity, which a stat
    reads without opening it; None where it holds none."""
    try:
        key = _inode(os.stat(path, follow_symlinks=False))
    except OSError:
        return None
    holding = _HOLDING.get(key)
    with contextlib.suppress(OSError):
        if holding is None or _inode(os.fstat(holding[0])) == key:
            return holding
    _HOLDING.pop(key, None)
    return None


def _hold(held: int, how: int) -> tuple[int, int]:
    key = _inode(os.fstat(held))
    _HOLDING[key] = (held, how)
    return key


def _close(held: int) -> None:
    """A lock file's descriptor closed, and forgotten as held where it held one."""
    with contextlib.suppress(OSError):
        key = _inode(os.fstat(held))
        if _HOLDING.get(key, (None,))[0] == held:
            del _HOLDING[key]
    os.close(held)


def _inside(path: Path) -> threading.Lock:
    """The in-process lock of a short lock's file, by its real path: what this process's threads take before it."""
    return _INSIDE.setdefault(os.path.realpath(path), threading.Lock())


def _open(path: Path, *, make: bool = True) -> int:
    """A lock file opened for writing, as an exclusive lock needs on NFS: made at 0600 where it is missing (but for
    make=False: FileNotFoundError), put back to 0600 where it is not, and refused where it is a link or this process
    holds its lock already. Non-inheritable."""
    if _holding(path) is not None:
        raise RuntimeError(f"this process holds {described(path.name)} already: it never opens that lock file again")
    made = os.O_CREAT if make else 0
    held = os.open(path, os.O_RDWR | made | os.O_NOFOLLOW | os.O_CLOEXEC, paths.FILE_MODE)
    try:
        found = os.fstat(held)
        _KNOWN[held] = _inode(found)
        if stat.S_IMODE(found.st_mode) != paths.FILE_MODE:
            os.fchmod(held, paths.FILE_MODE)
    except BaseException:
        os.close(held)
        raise
    return held


def _try(held: int, how: int) -> bool:
    """Whether the lock was taken, tried without waiting."""
    try:
        fcntl.flock(held, how | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def _write(held: int, record: Mapping[str, object]) -> None:
    """The holder's record: one line at offset 0, never truncated, so that a reader that takes the first line never
    reads what a longer record before it left after it."""
    line = (json.dumps(record, sort_keys=True) + "\n").encode()
    written = 0
    while written < len(line):
        written += os.pwrite(held, line[written:], written)


def _record(path: Path) -> dict[str, object]:
    """The first line of a lock file, as its holder wrote it, through the descriptor that holds it where this process
    does; {} where it cannot be read or is no record."""
    holding = _holding(path)
    try:
        reading = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC) if holding is None else holding[0]
    except OSError:
        return {}
    try:
        first = os.pread(reading, RECORD_MOST, 0).split(b"\n", 1)[0]
    except OSError:
        return {}
    finally:
        if holding is None:
            os.close(reading)
    try:
        record = json.loads(first)
    except ValueError:
        return {}
    return record if isinstance(record, dict) else {}


def _held_exclusively(path: Path) -> bool:
    """Whether path's lock is held exclusively: by this process, as it holds it, or by another, where a shared lock
    tried without waiting is refused, and let go at once where it is taken."""
    holding = _holding(path)
    if holding is not None:
        return holding[1] == fcntl.LOCK_EX
    try:
        probe = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return False
    try:
        return not _try(probe, fcntl.LOCK_SH)
    finally:
        os.close(probe)


def _when(started: float) -> str:
    """When a run started, as a run lock says it: in UTC, its spaces collapsed."""
    moment = time.gmtime(started)
    return f"{time.strftime('%a %b', moment)} {moment.tm_mday} {time.strftime('%H:%M:%S %Y', moment)} UTC"


def _running(state: Path, name: str, record: Mapping[str, object]) -> tuple[str, str, str] | None:
    """The job a lock's record names, its command and its start as a sentence says it, where that job still runs by its
    own lock and its record names the lock; None for anything else: no job, one that is starting or ending, a record
    that vanished while it was read, or a start that is no time a clock can say. An error reading the job, its folder
    (job.py's find) or its lock (lock_held), is raised as itself, for the refusal to say."""
    job_id = record.get("job")
    if not isinstance(job_id, str) or not patterns.full("job_id", job_id):
        return None
    found = jobs.find(state / paths.JOBS, job_id)
    if found is None or jobs.state(found) not in RUNNING:
        return None
    read = found.read()
    command, started, held = read.get("command"), read.get("started"), read.get("locks")
    if not isinstance(command, str) or not command.strip():
        return None
    if not isinstance(started, (int, float)) or isinstance(started, bool):
        return None
    if not isinstance(held, list) or not any(isinstance(each, str) and each.split(":")[0] == name for each in held):
        return None
    try:
        when = _when(started)
    except (OverflowError, OSError, ValueError):
        # Not finite, or out of the platform's range: a record someone edited.
        return None
    return job_id, command, when


def _refusal(state: Path, name: str, how: int, who: str) -> Held:
    """The sentence of a lock refused: who holds it, as far as can be told, read now and never failing on what it
    reads. who is what was refused: this run, or an exclusive's command."""
    what = described(name)
    path = state / paths.LOCKS / name
    if name == FLEET and how == fcntl.LOCK_EX and not _held_exclusively(path):
        listing = printer.line("logs", {}, refused=False)
        return Held(
            f"error: runs on machines of this fleet are under way, and {who} needs the whole fleet: `{listing}` lists"
            " them",
            name,
        )
    try:
        running = _running(state, name, _record(path))
    except OSError as error:
        # The holder's job could not be read (a descriptor limit, a folder's mode, a disk's error): said, never a
        # traceback, and never taken for a holder that has gone.
        why = _one_line(error.strerror or str(error)) or type(error).__name__
        return Held(f"error: {what} is held, and the run that holds it could not be read ({why}): try again", name)
    if running is None and name == FLEET:
        return Held(f"error: {what} is held for one write, or by a run that is starting or ending: try again", name)
    if running is None:
        return Held(f"error: {what} is held by a run that is starting or ending: try again", name)
    job_id, command, when = running
    cancel = printer.line("cancel", {"job": job_id}, refused=False)
    return Held(
        f"error: {what} is held by job {job_id}, `{_one_line(command)}`, started {when}: `{cancel}` stops it",
        name,
        job_id,
    )


def _wanted(kind: str, names: Sequence[str], policy: str) -> list[tuple[str, int]]:
    """The locks a run takes, each with how, in the order of their files' names (the module's docstring says why), a
    machine named twice taken once."""
    if kind == NONE:
        return []
    if policy == "fleet" or kind == FLEET_KIND or not names:
        return [(FLEET, fcntl.LOCK_EX)]
    return sorted([(FLEET, fcntl.LOCK_SH), *((name, fcntl.LOCK_EX) for name in set(names))])


def _let_go(key: str) -> None:
    for _, held, _ in reversed(_TAKEN.pop(key, [])):
        _close(held)


def take(job: jobs.Job, kind: str, machines: Sequence[tuple[str, str]], policy: str) -> list[str]:
    """A run's locks, taken once for the job this process made, without waiting and all or none: the names of those
    taken, each with how (`fleet:shared`), also written into the job's record. Held where one is refused, naming its
    holder, with nothing of this run's held. kind is one of KINDS, machines the (host, name) pairs the run names, and
    policy one of POLICIES."""
    key = _key(job)
    if kind not in KINDS:
        raise ValueError(f"{kind!r} is no kind of lock: one of {', '.join(KINDS)}")
    if policy not in POLICIES:
        raise ValueError(f"{policy!r} is no policy of the locks: one of {', '.join(POLICIES)}")
    if isinstance(machines, (str, bytes)) or not all(
        isinstance(pair, (tuple, list)) and len(pair) == 2 for pair in machines
    ):
        raise TypeError("the machines a run locks are (host, name) pairs")
    names = [machine_lock(host, name) for host, name in machines]
    if key in _TAKEN:
        raise RuntimeError(f"job {job.id} has taken its locks already: a run takes them once")
    state = _state_of(job)
    wanted = _wanted(kind, names, policy)
    taken: list[tuple[str, int, int]] = []
    _TAKEN[key] = taken
    refused: tuple[str, int] | None = None
    try:
        folder = _folder(state) if wanted else None
        for name, how in wanted:
            assert folder is not None
            if _holding(folder / name) is not None:
                refused = (name, how)
                break
            held = _open(folder / name)
            try:
                got = _try(held, how)
            except BaseException:
                os.close(held)
                raise
            if not got:
                os.close(held)
                refused = (name, how)
                break
            _hold(held, how)
            taken.append((name, held, how))
            if how == fcntl.LOCK_EX:
                _write(held, {"job": job.id})
        if refused is None:
            listed = [f"{name}:{HOW[how]}" for name, _, how in taken]
            if listed:
                job.update(locks=listed)
            return listed
    except BaseException:
        _let_go(key)
        raise
    # All or none: what was taken is let go before the holder is read, so that a run beside this one is not refused
    # for a lock this one no longer wants.
    _let_go(key)
    assert refused is not None
    raise _refusal(state, *refused, "this run")


@contextlib.contextmanager
def exclusive(state: str | os.PathLike[str], command: str) -> Generator[None]:
    """The fleet's lock, exclusively, for one write of a verb that is no run (host <name>, vault --rotate), for just
    clean's part of the state folder (prune.py's clean), or for the whole of an install whose job goes outside the fleet
    (cli/install.py's _ran): command, as typed, written as the holder's record (no job, no pid) for a person who reads
    the file, and the lock let go at the block's end. Held where any run, or another such write, holds the fleet's
    lock."""
    if not isinstance(command, str) or not command.strip():
        raise ValueError("an exclusive write names its command, as typed")
    where = Path(state)
    path = _folder(where) / FLEET
    if _holding(path) is not None:
        raise _refusal(where, FLEET, fcntl.LOCK_EX, f"`{_one_line(command)}`")
    held = _open(path)
    _IN_BLOCKS[held] = described(FLEET)
    try:
        if not _try(held, fcntl.LOCK_EX):
            raise _refusal(where, FLEET, fcntl.LOCK_EX, f"`{_one_line(command)}`")
        _hold(held, fcntl.LOCK_EX)
        _write(held, {"command": _one_line(command)})
        yield
    finally:
        del _IN_BLOCKS[held]
        _close(held)


@contextlib.contextmanager
def releases(folder: str | os.PathLike[str]) -> Generator[bool]:
    """The lock of the installed program's releases, folder's RELEASES_LOCK, which are the computer's and no fleet's
    (cli/install.py), a folder that is there: taken exclusively without waiting, True, or False where another holds
    it; let go at the block's end, and never handed to a child."""
    path = Path(folder) / RELEASES_LOCK
    if _holding(path) is not None:
        yield False
        return
    held = _open(path)
    _IN_BLOCKS[held] = "the installed program's releases"
    try:
        got = _try(held, fcntl.LOCK_EX)
        if got:
            _hold(held, fcntl.LOCK_EX)
        yield got
    finally:
        del _IN_BLOCKS[held]
        _close(held)


def folder_held(folder: str | os.PathLike[str]) -> int | None:
    """folder held by a lock file made in it (FOLDER_LOCK: a file's, as a folder's flock holds nothing on macOS's NFS),
    taken exclusively without waiting and kept until folder_let_go: init --import's staging folder, which its sweep
    takes out only where none holds it, and a controller's client folder, one aw mcp at a time (control/client/agents).
    The descriptor, None where another, or this process, holds it; never handed to a child. OSError as opening or
    locking it raises (a folder gone, a link at the folder or its file, no locks)."""
    where = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        if _holding(Path(folder) / FOLDER_LOCK) is not None:
            return None
        made = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC
        held = os.open(FOLDER_LOCK, made, paths.FILE_MODE, dir_fd=where)
    finally:
        os.close(where)
    try:
        found = os.fstat(held)
        _KNOWN[held] = _inode(found)
        if stat.S_IMODE(found.st_mode) != paths.FILE_MODE:
            os.fchmod(held, paths.FILE_MODE)
        if not _try(held, fcntl.LOCK_EX):
            _close(held)
            return None
    except BaseException:
        _close(held)
        raise
    _hold(held, fcntl.LOCK_EX)
    _IN_BLOCKS[held] = f"the folder {plain_text(str(folder))}"
    return held


def folder_let_go(held: int) -> None:
    """A folder's lock folder_held took, let go."""
    _IN_BLOCKS.pop(held, None)
    _close(held)


@contextlib.asynccontextmanager
async def section(ctx: Context, name: str, *, shared: bool = False, machine: str | None = None) -> AsyncGenerator[None]:
    """One short section of the run ctx gives, by its lock file's name (lock_sets.section_name, `<word>-<host>`): its
    lock taken, shared or exclusively, waiting for it where another run holds it, with a `waiting` event that names it
    (about machine, by the key its events name: its identity, or a VM's stand-in until its join, runs/job.py; or the
    whole run), and that wait alone cleared once it is taken, before the block begins, or once the wait ends otherwise.
    A wait ends once the run is stopping: asyncio.CancelledError. Entered outside any shield, since a Ctrl-C ends the
    wait inside one too; and `nextid` outside `template`, never inside it. Let go when the block ends, however it
    ends."""
    if not isinstance(name, str) or not SECTION.fullmatch(name):
        words = ", ".join(lock_sets.SECTIONS)
        raise ValueError(f"{name!r} is no short section's name: one of {words}, a dash and a host's name")
    _key(ctx.job)
    path = _folder(_state_of(ctx.job)) / name
    inside = os.path.realpath(path)
    how = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
    entry: _Entered | None = None

    def taken() -> bool:
        nonlocal entry
        with HOLD:
            if entry is None:
                found = _ENTERED.get(inside)
                if found is None:
                    found = _ENTERED[inside] = _Entered()
                elif shared and found.how == fcntl.LOCK_SH:
                    found.count += 1
                else:
                    return False
                entry = found
            held = entry.held
            if held is None:
                held = entry.held = _open(path)
                _IN_BLOCKS[held] = described(name)
            if not entry.how and _try(held, how):
                entry.known = _hold(held, how)
                entry.how = how
            return bool(entry.how)

    try:
        if not taken():
            import asyncio

            who = "another run" if entry is not None else "this run"
            ctx.emit("waiting", machine, f"waiting for {who} to leave {described(name)}", section=name)
            try:
                while True:
                    if taken():
                        break
                    if ctx.cancelled.is_set():
                        raise asyncio.CancelledError(f"the run is stopping: it no longer waits for {described(name)}")
                    await asyncio.sleep(POLL)
            finally:
                # Its own wait cleared however the wait ends, the run's stop among them: never left in the record
                # through the stop's grace, on a run of several machines whose others go on.
                ctx.emit("waiting", machine, "", section=name)
        yield
    finally:
        # test: tests/unit/test_aw_whole.py::test_a_raise_at_any_point_of_a_section_leaves_nothing_held
        if entry is not None:
            entry.count -= 1
            if not entry.count:
                del _ENTERED[inside]
                if entry.known in _HOLDING:
                    del _HOLDING[entry.known]
                if entry.held is not None:
                    del _IN_BLOCKS[entry.held]
                    os.close(entry.held)


def locks_held() -> dict[int, str]:
    """The descriptors by which this process holds a run's lock, an exclusive write's or a section's, each with the
    lock's name: what a child of the run is never handed (runs/children.py)."""
    held = {each: f"the lock of {described(name)}" for taken in _TAKEN.values() for name, each, _ in taken}
    held.update({each: f"the lock of {name}" for each, name in _IN_BLOCKS.items()})
    return held


def held_files() -> dict[tuple[int, int], str]:
    """locks_held's locks by each file's identity, as it was opened, read by copies alone: what another thread lets go
    meanwhile is neither read again nor taken for the file a number names after it."""
    # test: tests/unit/test_aw_locks.py::test_a_lock_closed_on_another_thread_never_fails_a_child_s_check
    blocks, taken = dict(_IN_BLOCKS), [tuple(each) for each in list(_TAKEN.values())]
    known = dict(_KNOWN)
    held = {known[each]: f"the lock of {described(name)}" for one in taken for name, each, _ in one if each in known}
    held.update({known[each]: f"the lock of {name}" for each, name in blocks.items() if each in known})
    return held


def _short_path(state: str | os.PathLike[str], target: str | os.PathLike[str], *, make: bool = True) -> Path:
    """target's short lock file in state's locks/, named from target's real path; locks/ made unless make is False."""
    digest = hashlib.sha256(os.fsencode(os.path.realpath(target))).hexdigest()[:SHORT_DIGEST]
    return (_folder(state) if make else Path(state) / paths.LOCKS) / f"{SHORT}{digest}"


@contextlib.contextmanager
def short(state: str | os.PathLike[str], target: str | os.PathLike[str], *, reading: bool = False) -> Generator[None]:
    """target's short lock, for one read and write of it: a lock file of its own in state's locks/, named from target's
    real path, taken exclusively and waited for, this process's other threads before it; let go at the block's end.
    reading makes nothing: where no write has made the lock file, the block runs without it. Refused, never waited
    for, where this thread holds it already."""
    path = _short_path(state, target, make=not reading)
    key = os.path.realpath(path)
    if _SHORT_BY.get(key) == threading.get_ident():
        raise RuntimeError(f"this thread holds the short lock of {plain_text(str(target))} already")
    inside = _inside(path)
    # test: tests/unit/test_aw_whole.py::test_a_raise_at_any_point_of_a_short_lock_leaves_nothing_held
    with HOLD, inside:
        _SHORT_BY[key] = threading.get_ident()
        try:
            try:
                held = _open(path, make=not reading)
            except FileNotFoundError:
                if not reading:
                    raise
                yield
                return
            _IN_BLOCKS[held] = f"the short lock of {plain_text(str(target))}"
            try:
                fcntl.flock(held, fcntl.LOCK_EX)
                _hold(held, fcntl.LOCK_EX)
                yield
            finally:
                del _IN_BLOCKS[held]
                _close(held)
        finally:
            del _SHORT_BY[key]
