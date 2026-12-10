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
its command (locks.exclusive), every job whose lock is free, whatever its age, with its run's directory, and the status
cache; `locks/` and the rest of the state folder kept, and nothing at all where a run holds the fleet's lock.

Each path is held, before it goes, to be what it is said to be: a log read and removed through a descriptor of
LOG_DIR's folder, never by its path, a job's folder inside the jobs folder by its real path (`_inside`), and a run's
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
    """Whether path, by its own real path, is an entry at the top of folder's real path: a link, or a path a link above
    it leads elsewhere, is not."""
    return os.path.dirname(os.path.realpath(path)) == os.path.realpath(folder)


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


def _jobs(jobs_dir: Path, days: int | None, now: float, pruned: Pruned) -> None:
    for entry in _entries(jobs_dir):
        if not jobs._is_id(entry.name):
            continue
        path = jobs_dir / entry.name
        try:
            folder = os.lstat(path)
        except OSError:
            continue
        if not stat.S_ISDIR(folder.st_mode) or not _inside(path, jobs_dir):
            continue
        job = jobs.Job(path)
        # The age first, which needs no lock: a job too young is never asked for its lock.
        record = job.read()
        if days is not None and not _older(_age(job, record, folder), days, now):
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
    every job whose lock is free deleted, with its run's directory, and the status cache; nothing where the state
    folder is not there. Raises paths.Refused where the home is not known, locks.Held where the fleet's lock is held."""
    from claude_vm.fleet import paths
    from claude_vm.runs import locks

    where = paths.home(program_root, os.environ if environ is None else environ)
    pruned = Pruned()
    state = paths.state(where)
    if not stat.S_ISDIR(_mode(state)):
        return pruned
    with locks.exclusive(state, command):
        _jobs(paths.jobs_dir(where), None, time.time(), pruned)
        status = paths.status_cache(where)
        if stat.S_ISDIR(_mode(status)) and _inside(status, state):
            shutil.rmtree(status, ignore_errors=True)
            if not os.path.lexists(status):
                pruned.directories.append(status)
    return pruned


def _mode(path: Path) -> int:
    """path's own mode, a link's and not its target's: 0 where nothing is there."""
    try:
        return os.lstat(path).st_mode
    except OSError:
        return 0
