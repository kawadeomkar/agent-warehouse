"""The prune: run logs and ended jobs older than LOG_RETENTION_DAYS deleted when a run that writes a log starts
(docs/architecture/engine/8-runs.md §16.8).

`prune(log_dir, jobs_dir, retention)` deletes three kinds of thing and nothing else, each older than the retention as
`find -mtime +<days>` counts it (whole days past, so 0 keeps a day):

- a log file in LOG_DIR named as runs/textlog.py and tools/run-logged name one (`LOG_NAME`, today's `[0-9]*-*.log`),
  at its top, a file and never a link, as tools/run-logged prunes them, and only where LOG_DIR is itself a folder,
  never a link: a LOG_DIR that is a link is said and nothing in it is pruned;
- a job's folder in the jobs folder, named by a job's ID, a directory and never a link, whose lock is free (job.py's
  lock_held): a job whose lock is held is a run that lives, and is never pruned, whatever its age. Its age is its end
  where the record has one, else the record's last change (a run killed outright), else the folder's own (a folder a
  drop could not empty, which has no record and no end of its own). The age is read first, and the lock only of a job
  old enough: a folder another run's `create` is making is never that old, so its LOCK_EX|LOCK_NB never meets the
  prune's shared lock;
- that job's short-lived directory (runs/rundir.py), which a killed run leaves and nothing else removes: only where
  the record names one of its form, `aw-run-<that job's ID>-…`, a directory and never a link, this account's own.

`clean(program_root, command)` is `just clean`'s part of the state folder: under the fleet's lock, held exclusively for
its command (locks.exclusive), every job whose lock is free and whose folder last changed FLOOR seconds ago or more,
whatever its end, with its run's directory, and the status cache; `locks/` and the rest of the state folder kept, and
nothing at all where a run holds the fleet's lock. The floor is the prune's age guard for a clean that reads no age
of days: a folder another run's `create` is making has just changed, and is never asked for its lock. So a run that
starts meanwhile keeps its folder: one that locks is refused at the fleet's lock, and a `deploy --check`, which takes
none, is kept by its own job's lock once the floor is past.

Each path is held, before it goes, to be what it is said to be: a log read and removed through a descriptor of
LOG_DIR's folder, never by its path, the jobs folder, the status cache and a job's folder each a folder of its own,
never a link, inside its parent by its real path (`_inside`: nothing is walked or removed through a link), and a run's
directory by its job's name and this account's ownership. So the vault's key file, client.yml and the fleet's folder,
which lie outside every one of them, are never reached, whatever a record says. A job whose lock cannot be read (a
descriptor limit, a folder's mode, a disk's error) is said, by its ID, and kept: never read as free, never as lost.
Nothing is ever raised: what cannot be read or removed is left as it is.

Standard library only, with the job's reader and the run directory's name.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from claude_vm.runs import job as jobs
from claude_vm.runs import rundir
from claude_vm.text import plain_text

# A day, as find's -mtime counts one.
DAY = 86400
# A run log's name, as tools/run-logged's prune takes one (find -name '[0-9]*-*.log'): a digit first, a hyphen, .log.
LOG_NAME = re.compile(r"[0-9][^/]*-[^/]*\.log")
# A run's directory's name for one job: the prefix, the job's ID, a hyphen and mkdtemp's own letters.
RUN_DIRECTORY = re.compile(r"[A-Za-z0-9_]+")
# §16.8
HOLDING = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
# clean's floor, in seconds: a job's folder that changed later than this is never asked for its lock (§16.8).
FLOOR = 60


@dataclass
class Pruned:
    """What a prune deleted, and what it said: logs by path, jobs by ID, run directories by path."""

    logs: list[Path] = field(default_factory=list)
    jobs: list[str] = field(default_factory=list)
    directories: list[Path] = field(default_factory=list)
    said: list[str] = field(default_factory=list)


def days_of(retention: str) -> int | None:
    """LOG_RETENTION_DAYS as a whole number of days, None where it is none: then nothing is pruned, and the run says
    so, as tools/run-logged does."""
    return int(retention) if isinstance(retention, str) and retention.isascii() and retention.isdigit() else None


def _older(when: float, days: int, now: float) -> bool:
    """Whether when is more than days whole days ago, as find -mtime +days reads a file's time."""
    return (now - when) // DAY > days


def _inside(path: Path, folder: Path) -> bool:
    """Whether path is a folder of its own at the top of folder's real path: by lstat a directory, never a link, and by
    its real path an entry of folder's. A link, a file, or a path a link above it leads elsewhere, is not."""
    return stat.S_ISDIR(_mode(path)) and os.path.dirname(os.path.realpath(path)) == os.path.realpath(folder)


def _entries(folder: Path | int) -> list[os.DirEntry[str]]:
    try:
        with os.scandir(folder) as found:
            return list(found)
    except OSError:
        return []


def _logs(log_dir: Path, days: int, now: float, pruned: Pruned) -> None:
    try:
        held = os.lstat(log_dir)
    except OSError:
        return
    if stat.S_ISLNK(held.st_mode):
        pruned.said.append(f"warning: LOG_DIR {plain_text(str(log_dir))} is a link: no log is pruned through it")
        return
    if not stat.S_ISDIR(held.st_mode):
        return
    try:
        fd = os.open(log_dir, HOLDING)
    except OSError:
        return
    try:
        _held_logs(log_dir, fd, days, now, pruned)
    finally:
        os.close(fd)


def _held_logs(log_dir: Path, fd: int, days: int, now: float, pruned: Pruned) -> None:
    """The old logs at the top of the folder fd holds, each read and removed through fd, never by a path: log_dir is
    the folder's path, for what is said alone."""
    for entry in _entries(fd):
        if not LOG_NAME.fullmatch(entry.name):
            continue
        try:
            found = os.lstat(entry.name, dir_fd=fd)
        except OSError:
            continue
        if not stat.S_ISREG(found.st_mode) or not _older(found.st_mtime, days, now):
            continue
        try:
            os.unlink(entry.name, dir_fd=fd)
        except OSError:
            continue
        pruned.logs.append(log_dir / entry.name)


def _age(job: jobs.Job, record: jobs.Record, folder: os.stat_result) -> float:
    """When the job last did anything: its end, else its record's last change, else its folder's."""
    ended = record.get("ended")
    if isinstance(ended, (int, float)) and not isinstance(ended, bool):
        return float(ended)
    try:
        return os.lstat(job.record).st_mtime
    except OSError:
        return folder.st_mtime


def _run_directory(job: jobs.Job, named: object) -> Path | None:
    """The run's directory the record names, where it is one of the job's form, a directory and no link, this
    account's: None for anything else, which is never touched."""
    if not isinstance(named, str) or not os.path.isabs(named):
        return None
    path = Path(named)
    start = f"{rundir.PREFIX}{job.id}-"
    if not path.name.startswith(start) or not RUN_DIRECTORY.fullmatch(path.name[len(start) :]):
        return None
    try:
        found = os.lstat(path)
    except OSError:
        return None
    if not stat.S_ISDIR(found.st_mode) or found.st_uid != os.getuid():
        return None
    return path


def _jobs(jobs_dir: Path, days: int | None, now: float, pruned: Pruned, floor: float = 0) -> None:
    """The free jobs of jobs_dir older than days (None: of any age), each only where its folder last changed floor
    seconds ago or more, deleted with their runs' directories. The ages first, which need no lock: a job too young is
    never asked for its lock. Nothing where jobs_dir is not a folder of its own inside its parent (`_inside`)."""
    if not _inside(jobs_dir, jobs_dir.parent):
        if os.path.lexists(jobs_dir):
            said = plain_text(str(jobs_dir))
            pruned.said.append(f"warning: the jobs folder {said} is a link or no folder: no job is removed through it")
        return
    for entry in _entries(jobs_dir):
        if not jobs._is_id(entry.name):
            continue
        path = jobs_dir / entry.name
        if not _inside(path, jobs_dir):
            continue
        try:
            folder = os.lstat(path)
        except OSError:
            continue
        job = jobs.Job(path)
        record = job.read()
        if days is not None and not _older(_age(job, record, folder), days, now):
            continue
        if now - folder.st_mtime < floor:
            continue
        try:
            if jobs.lock_held(job):
                continue
        except OSError as error:
            why = plain_text(error.strerror or str(error))
            pruned.said.append(f"warning: job {job.id}'s lock cannot be read ({why}): it is not pruned")
            continue
        directory = _run_directory(job, record.get("directory"))
        if directory is not None:
            shutil.rmtree(directory, ignore_errors=True)
            if not os.path.lexists(directory):
                pruned.directories.append(directory)
        shutil.rmtree(path, ignore_errors=True)
        if not os.path.lexists(path):
            pruned.jobs.append(job.id)


def prune(
    log_dir: Path | None, jobs_dir: Path, retention: str, *, now: float | None = None, held: int | None = None
) -> Pruned:
    """The logs of log_dir (None: none) and the jobs of jobs_dir older than retention days deleted, with the
    directories their runs left; a retention that is no whole number prunes nothing and says so. held: a descriptor of
    log_dir's folder as the run held it (textlog's `_kept`), the logs then read and removed through it alone."""
    pruned = Pruned()
    days = days_of(retention)
    if days is None:
        pruned.said.append("warning: LOG_RETENTION_DAYS must be a number of days; nothing pruned")
        return pruned
    when = time.time() if now is None else now
    if log_dir is not None and held is not None:
        _held_logs(Path(log_dir), held, days, when, pruned)
    elif log_dir is not None:
        _logs(Path(log_dir), days, when, pruned)
    _jobs(Path(jobs_dir), days, when, pruned)
    return pruned


def clean(program_root: str | os.PathLike[str], command: str, environ: Mapping[str, str] | None = None) -> Pruned:
    """The state folder of the fleet's home for the program at program_root, under the fleet's lock held for command:
    every job whose lock is free and whose folder last changed FLOOR seconds ago or more deleted, with its run's
    directory, and the status cache; nothing where the state folder is not a folder of its own, or not there. Raises
    paths.Refused where the home is not known, locks.Held where the fleet's lock is held, and fleet.files.Unsafe where
    the locks' folder is a link or no folder."""
    from claude_vm.fleet import paths
    from claude_vm.runs import locks

    where = paths.home(program_root, os.environ if environ is None else environ)
    pruned = Pruned()
    state = paths.state(where)
    if not stat.S_ISDIR(_mode(state)):
        if os.path.lexists(state):
            said = plain_text(str(state))
            pruned.said.append(f"warning: the state folder {said} is a link or no folder: nothing in it is removed")
        return pruned
    with locks.exclusive(state, command):
        _jobs(paths.jobs_dir(where), None, time.time(), pruned, FLOOR)
        status = paths.status_cache(where)
        if _inside(status, state):
            shutil.rmtree(status, ignore_errors=True)
            if not os.path.lexists(status):
                pruned.directories.append(status)
        elif os.path.lexists(status):
            said = plain_text(str(status))
            pruned.said.append(f"warning: the status cache {said} is a link or no folder: it is not removed")
    return pruned


def _mode(path: Path) -> int:
    """path's own mode, a link's and not its target's: 0 where nothing is there."""
    try:
        return os.lstat(path).st_mode
    except OSError:
        return 0
