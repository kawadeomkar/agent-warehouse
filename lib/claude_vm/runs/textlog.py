"""A run's plain-text log: each event of the run as the lines a person reads, with a time, one file a run
(docs/architecture/engine/8-runs.md §16.8).

`start(job, logs, verb, attached)` opens the run's log and makes it a listener of the job's events (job.py's `emit`):
`<folder>/<stamp>-<verb>[-<part>].log`, the stamp the run's start (`YYYYMMDD-HHMMSS`, as tools/run-logged's), the verb a
row of the table whose run is a job, and the part a word its pattern has checked (`PARTS`), never a machine's name, so
nothing a person typed as a name becomes a file's. The folder is made where it is missing and kept at mode 0700, the
file made new at 0600, never through a link; a second run of the same verb in the same second takes the next free name
(`-2.log`, `-3.log`). Each line is written whole with one `os.write`, so it is on disk as soon as it is said, through
any end of the process, `os._exit` and a kill among them; the descriptor is non-inheritable, as Python opens every
one, so no child holds it. The record's `log` names the file.

Where the folder is (`logs`): LOG_DIR as the environment gives it, a relative one from the folder the run started in;
LOG_DIR empty, no text log for a run at a terminal, and its job's folder for a detached one, which nobody could follow
otherwise; LOG_DIR not set, a checkout's `.logs/` where the fleet's home is the checkout's own (as the justfile has
it), and else the state folder's `logs/` (fleet/paths.py's logs_dir). LOG_RETENTION_DAYS is the prune's
(runs/prune.py), 14 where it is not set.

A machine is said by its name: the record's `names` and `making`, a machine's first event's `name`, and a join's, never
its identity or a stand-in where a name is known. Every string the log is handed is plain already (`emit`), and is made
so again. The listener never raises: a log that cannot be written is said once on standard error, and the run goes on
without it. `note(job, text)` writes a line of the program's own, for what the run keeps off the person's terminal
(runs/attached.py's loop's own reports).

Standard library only, with the patterns, the table and the fleet's paths.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from claude_vm.fleet import files, paths
from claude_vm.runs import job as jobs
from claude_vm.runs import prune
from claude_vm.runs.whole import HOLD
from claude_vm.schema import patterns
from claude_vm.text import one_line, plain_text

# A checkout's own folder of run logs, at its top, as the justfile's LOG_DIR: git-ignored, and refused by
# tests/check_no_local_files.sh.
CHECKOUT_LOGS = ".logs"
# How many days logs and ended jobs are kept where LOG_RETENTION_DAYS is not set, as the justfile keeps them.
RETENTION_DAYS = "14"
# The patterns a log's part is held to: deploy's --only and login's --only; and the one flag that names a part, deploy's
# --check. Never a pattern a machine's name is held to.
PARTS = ("stage", "sign_in")
FLAG_PARTS = ("check",)
# The stamp of a run's start in its log's name, and the time on each line.
STAMP = "%Y%m%d-%H%M%S"
CLOCK = "%Y-%m-%d %H:%M:%S"
# How many names a log tries in one second for one verb and part before it gives up.
TRIES = 100
# The opening of a log's file: made new, appended to, never through a link, never inherited.
OPENING = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND | os.O_NOFOLLOW | os.O_CLOEXEC

# The log each run of this process writes, by its job's folder's real path: what note() writes into.
_OPEN: dict[str, TextLog] = {}


@dataclass(frozen=True)
class Logs:
    """Where a run's text log goes and how long logs are kept, as the run is given them: folder None where LOG_DIR is
    empty (a run at a terminal writes none, a detached one writes into its job's folder); retention LOG_RETENTION_DAYS
    as given, the prune's to read; part the part of the log's name, or None; home the fleet's home a LOG_DIR given is
    held against where it is used (`_kept`), or None."""

    folder: Path | None
    retention: str = RETENTION_DAYS
    part: str | None = None
    home: paths.Home | None = None


def logs(home: paths.Home, run: object, *, part: str | None = None, cwd: str | None = None) -> Logs:
    """The run's Logs, from its own words (cli/before.py's RunWords: log_dir and log_retention_days, None where the
    environment does not set them) and the fleet's home: LOG_DIR as given, from cwd (the folder the run started in)
    where it is relative, with the home it is held against where it is used (`_kept`); else a checkout's `.logs/` where
    the home is the checkout's own, and the state folder's `logs/` for any other."""
    given = getattr(run, "log_dir", None)
    kept = getattr(run, "log_retention_days", None)
    retention = kept if isinstance(kept, str) else RETENTION_DAYS
    if isinstance(given, str):
        if not given:
            return Logs(None, retention, part)
        return Logs(Path(os.path.join(cwd or os.getcwd(), given)), retention, part, home)
    return Logs(default_folder(home), retention, part)


def default_folder(home: paths.Home) -> Path:
    """Where the run logs go where LOG_DIR is not set: a checkout's `.logs/`, where the home is the checkout's own (its
    `.aw/`, or the home its client.yml points at); the state folder's `logs/` for the installed program and for a home
    the variable names."""
    if home.how == "checkout":
        own = home.pointer.parent if home.pointer is not None else home.root
        return own.parent / CHECKOUT_LOGS
    return paths.logs_dir(home)


def name(started: float, verb: str, part: str | None = None, again: int = 1) -> str:
    """The log's file name: the run's start, the verb and the part, and from the second try in one second its number.
    A verb whose run is no job, and a part that none of PARTS holds and FLAG_PARTS lacks, are refused: no name is ever
    made from a word a person typed as a machine's."""
    from claude_vm.schema.words import VERBS

    row = VERBS.get(verb)
    if row is None or not row.changes:
        raise ValueError(f"{verb!r} is no verb whose run is a job: it has no text log")
    if part is not None and not (
        part in FLAG_PARTS or (part and any(patterns.full(pattern, part) for pattern in PARTS))
    ):
        raise ValueError(f"{part!r} is no part of a log's name: one of {', '.join(PARTS)}'s values, or check")
    if not isinstance(again, int) or isinstance(again, bool) or again < 1:
        raise ValueError("a log's number in its second is a whole number from 1")
    stamp = time.strftime(STAMP, time.localtime(started))
    return f"{stamp}-{verb}{f'-{part}' if part else ''}{f'-{again}' if again > 1 else ''}.log"


@dataclass(frozen=True)
class Held:
    """A folder a run's log goes in, held from its check on: its real path then, and a descriptor of the folder itself,
    which the prune and the log go through (§16.8). Its holder closes the descriptor."""

    path: Path
    fd: int


def _refused(folder: Path, home: paths.Home, path: Path) -> None:
    other = paths.another_home(path, home)
    if other is not None:
        own = plain_text(str(default_folder(home)))
        raise paths.Refused(
            f"LOG_DIR {plain_text(str(folder))} is inside {plain_text(str(other))}, another fleet's: nothing is written"
            f" or pruned there, and this fleet's own logs go to {own} where LOG_DIR is unset"
        )


def _kept(folder: Path, home: paths.Home | None = None) -> Held:
    """folder made where it is missing (fleet/files.py's folder) and held by a descriptor, never through a link, kept at
    0700 as tools/run-logged keeps LOG_DIR. paths.Refused where folder, or the real path it is held at, lies in another
    home's places than home's (paths.another_home); files.Unsafe where that real path is not the folder held; any other
    error raised. The caller closes the descriptor."""
    if home is not None:
        _refused(folder, home, folder)
    files.folder(folder)
    try:
        fd = os.open(folder, prune.HOLDING)
    except OSError as error:
        raise files.Unsafe(
            f"error: LOG_DIR {plain_text(str(folder))} cannot be held as a folder of its own ({_why(error)}): nothing"
            " is written or pruned there"
        ) from None
    try:
        real = Path(os.path.realpath(folder))
        if home is not None:
            _refused(folder, home, real)
        _still(Held(real, fd), folder)
        os.fchmod(fd, paths.DIR_MODE)
    except BaseException:
        os.close(fd)
        raise
    return Held(real, fd)


def _why(error: OSError) -> str:
    return plain_text(error.strerror or str(error))


def _still(held: Held, folder: Path) -> None:
    try:
        same = os.path.samestat(os.fstat(held.fd), os.stat(held.path))
    except OSError:
        same = False
    if not same:
        raise files.Unsafe(
            f"error: LOG_DIR {plain_text(str(folder))} was moved or replaced while the run held it: nothing is written"
            " or pruned there"
        )


def _open(held: Held, started: float, verb: str, part: str | None, folder: Path) -> tuple[Path, int]:
    """A new log's file opened in the folder held, through its descriptor, and the folder then held to be still at its
    real path (files.Unsafe, the file taken out again), so that the record never names a file elsewhere."""
    for again in range(1, TRIES + 1):
        named = name(started, verb, part, again)
        try:
            fd = os.open(named, OPENING, paths.FILE_MODE, dir_fd=held.fd)
        except FileExistsError:
            continue
        try:
            os.fchmod(fd, paths.FILE_MODE)
            _still(held, folder)
        except BaseException:
            os.close(fd)
            with contextlib.suppress(OSError):
                os.unlink(named, dir_fd=held.fd)
            raise
        return held.path / named, fd
    raise FileExistsError(f"no free name for a log in {folder}: {TRIES} runs of {verb} in one second")


def _warn(sentence: str) -> None:
    with contextlib.suppress(Exception):
        print(f"warning: {sentence}", file=sys.stderr, flush=True)


def _whole(fd: int, view: memoryview) -> None:
    """view written to fd whole. A loop of its own, never in TextLog._write's with, whose back edge CPython 3.13 leaves
    outside the exception table: a raise there would leave the lock held (tests/unit/test_aw_back_edges.py)."""
    while view:
        view = view[os.write(fd, view) :]


class TextLog:
    """One run's text log: a listener of its job's events, and the one descriptor it writes through."""

    def __init__(
        self, path: Path, held: int, names: Mapping[str, str] | None = None, folder: int | None = None
    ) -> None:
        self.path = path
        self._held: int | None = held
        self._folder = folder
        self._lock = threading.Lock()
        # Each machine's name by the key its events name it by, a stand-in's before its join, then its identity's.
        self.names: dict[str, str] = dict(names or {})

    @property
    def fd(self) -> int | None:
        """The descriptor the log is written through, None once it is closed: what a detached run points its standard
        output and error at (C13)."""
        return self._held

    def __call__(self, event: jobs.Event) -> None:
        try:
            self._write(self.lines(event))
        except Exception as error:  # the listener never raises: the run goes on without its log
            self._broken(error)

    def lines(self, event: jobs.Event) -> list[str]:
        """The lines a person reads of one event: its time, its kind, its machine by name, its text a line each, and
        what it carries on the first, each value on one line; none for a NEXT STEPS line taken away (its text empty)."""
        machine = event.machine
        if machine is not None:
            given = event.data.get("name")
            if event.kind == "join":
                known = self.names.pop(event.text, None)
                if known is not None:
                    self.names[machine] = known
            elif isinstance(given, str) and given and machine not in self.names:
                self.names[machine] = given
        if event.kind == "next" and not event.text:
            return []
        said = self.names.get(machine, machine) if machine is not None else None
        head = f"{_clock(event.time)} {event.kind}{f' {one_line(said, None)}' if said is not None else ''}"
        # A join's text is the stand-in it joins, never said: its identity is.
        text = (machine or "") if event.kind == "join" else plain_text(event.text)
        rest = []
        for field, value in event.data.items():
            if event.kind != "join" and field == "name":
                continue
            shown = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
            rest.append(f"{field}={one_line(shown, None)}")
        each = text.split("\n") if text else [""]
        first = " · ".join([each[0], *rest]) if each[0] or rest else ""
        found = [f"{head}: {first}" if first else head]
        found.extend(f"{head}: {line}" for line in each[1:])
        return found

    def note(self, text: str) -> None:
        """One line of the program's own, never raising."""
        try:
            self._write([f"{_clock(time.time())} aw: {one_line(text, None)}"])
        except Exception as error:
            self._broken(error)

    def _write(self, lines: list[str]) -> None:
        data = "".join(f"{line}\n" for line in lines).encode("utf-8", "replace")
        with HOLD, self._lock:  # §16.8
            if self._held is None:
                return
            _whole(self._held, memoryview(data))

    def _broken(self, error: Exception) -> None:
        with HOLD, self._lock:  # §16.8
            if self._held is None:
                return
            with contextlib.suppress(OSError):
                os.close(self._held)
            self._held = None
        _warn(f"the run's text log {self.path} could not be written ({error}): the run goes on without it")

    def close(self, drop: bool = False) -> None:
        """The descriptor closed; anything heard after is not written. drop: the file taken out too, through its
        folder's descriptor (§16.8), which is closed with it."""
        with HOLD, self._lock:  # §16.8
            if self._held is not None:
                with contextlib.suppress(OSError):
                    os.close(self._held)
                self._held = None
            folder, self._folder = self._folder, None
        if folder is not None:
            with contextlib.suppress(OSError):
                if drop:
                    os.unlink(self.path.name, dir_fd=folder)
            with contextlib.suppress(OSError):
                os.close(folder)


def _clock(when: float) -> str:
    return time.strftime(CLOCK, time.localtime(when))


def start(job: jobs.Job, given: Logs, verb: str, attached: bool, held: Held | None = None) -> TextLog | None:
    """The run's text log opened, listening to its job's events, its first line the job and its command, and its path
    written into the record's `log`; None where the run writes none (LOG_DIR empty at a terminal) or it cannot be made,
    which is said on standard error, and for a LOG_DIR given in the record's `unlogged`, the run going on. held:
    given.folder as runs.run held it (`_kept`), the log opened through it alone; held here where it is not given."""
    folder = given.folder
    if folder is None:
        if attached:
            return None
        folder = job.folder
    record = job.read()
    started = record.get("started")
    when = started if isinstance(started, (int, float)) and not isinstance(started, bool) else time.time()
    try:
        mine = _holding(job, folder) if held is None else Held(held.path, os.dup(held.fd))
    except (OSError, ValueError) as error:
        return _gave_up(job, given, plain_text(str(error)), error)
    try:
        path, fd = _open(mine, when, verb, given.part, folder)
    except (OSError, ValueError) as error:
        os.close(mine.fd)
        return _gave_up(job, given, plain_text(str(error)), error)
    names = {**_mapping(record.get("making")), **_mapping(record.get("names"))}
    log = TextLog(path, fd, names, mine.fd)
    try:
        job.update(log=str(path))
    except (OSError, jobs.Gone) as error:
        log.close()
        return _gave_up(job, given, f"its record cannot name it ({plain_text(str(error))})", error)
    log.note(f"job {job.id}: {record.get('command') or verb}")
    job.listen(log)
    _OPEN[jobs._key(job.folder)] = log
    return log


def _holding(job: jobs.Job, folder: Path) -> Held:
    if folder != job.folder:
        return _kept(folder)
    return Held(folder, os.open(folder, prune.HOLDING))


def _gave_up(job: jobs.Job, given: Logs, said: str, error: BaseException) -> None:
    _warn(f"no text log for this run: {said}")
    if given.folder is not None:
        unlogged(job, error)


def unlogged(job: jobs.Job, error: BaseException) -> None:
    """Why a run given a LOG_DIR keeps no log, into its record's `unlogged` (§16.8); never raising."""
    with contextlib.suppress(Exception):
        job.update(unlogged=plain_text(str(error)).removeprefix("error: "))


def _mapping(value: object) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    return {key: str(name) for key, name in value.items() if isinstance(key, str) and isinstance(name, str)}


def of(job: jobs.Job) -> TextLog | None:
    """The text log this process writes for job's run, or None."""
    return _OPEN.get(jobs._key(job.folder))


def note(job: jobs.Job, text: str) -> None:
    """A line of the program's own in job's text log, where this process writes one; nothing where it writes none."""
    log = of(job)
    if log is not None:
        log.note(text)


def after(job: jobs.Job, text: str) -> None:
    """A line of the program's own appended to the text log job's record names once its run has ended (a client's
    deploy whose rest the controller's job ran after it, card L21), never through a link; nothing where it names none
    or the file is not there, and never raising."""
    path = job.read().get("log")
    if not isinstance(path, str):
        return
    data = f"{_clock(time.time())} {plain_text(one_line(text, None))}\n".encode("utf-8", "replace")
    try:
        fd = os.open(path, os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return
    try:
        with contextlib.suppress(OSError):
            _whole(fd, memoryview(data))
    finally:
        os.close(fd)


def finish(job: jobs.Job) -> None:
    """The run's log closed once the run has ended; removed where its job is gone (a run whose ladder never began, so
    dropped, leaves no log of nothing)."""
    log = _OPEN.pop(jobs._key(job.folder), None)
    if log is None:
        return
    log.close(drop=log.path.parent != job.folder and not os.path.lexists(job.record))
