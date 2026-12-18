"""The helper's run-hold (card L20a, docs/architecture/engine/10-guest.md §16.10): the run lock on a machine,
/run/agent-warehouse/run.lock, walked to from / as the marker's folder is and taken by flock as root, its holder written
in it; held while a line comes on standard input within each lease, given up at the input's end or a lease with none.
Each event is one JSON line; its exit status HELD, BUSY, IN_THE_WAY, FAILED, BAD or LAPSED. Python 3.10, standard
library alone."""

from __future__ import annotations

import errno
import fcntl
import json
import os
import select
import stat
import sys
import time
from collections.abc import Callable, Mapping

FOLDER = ("run", "agent-warehouse")
NAME = "run.lock"
HELD, BUSY, IN_THE_WAY, FAILED, BAD, LAPSED = 0, 3, 4, 5, 6, 7
FOLDER_MODE = 0o755
LOCK_MODE = 0o600
OPENING = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
LOCKING = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC
WALK_KINDS = {errno.ELOOP: "link", errno.ENOTDIR: "not-a-directory"}
UNSAFE = "unsafe-path"
HOLDER_MOST = 4096
WORD_MOST = 128
LEASE_LEAST, LEASE_MOST = 0.05, 600.0
ASKED = ("fleet", "run", "lease", "wait")
STAND_IN = ("root", "owner")
ROOT = ("/", (0, 0))
READ_MOST = 4096


def _named(error: OSError) -> str:
    return errno.errorcode.get(error.errno or errno.EIO, "EIO")


def _safe(descriptor: int, owner: tuple[int, int]) -> bool:
    seen = os.fstat(descriptor)
    return seen.st_uid == owner[0] and not seen.st_mode & 0o022


def _in_the_way(parent: int, name: str, error: OSError) -> tuple[int, dict[str, object]]:
    try:
        linked = stat.S_ISLNK(os.stat(name, dir_fd=parent, follow_symlinks=False).st_mode)
    except OSError:
        linked = False
    return IN_THE_WAY, {"error": "link" if linked else WALK_KINDS[error.errno or errno.ENOTDIR]}


def _walked(root: str, owner: tuple[int, int]) -> int | tuple[int, dict[str, object]]:
    """The lock's folder opened from root a folder at a time, each owner's that no group or other may write, the last
    made owner's at FOLDER_MODE where missing, one another made first taken as found; or what to answer."""
    try:
        here = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError as error:
        return FAILED, {"error": _named(error)}
    made = False
    for name in FOLDER:
        try:
            if not _safe(here, owner):
                return IN_THE_WAY, {"error": UNSAFE}
            if name == FOLDER[-1]:
                try:
                    os.mkdir(name, FOLDER_MODE, dir_fd=here)
                    made = True
                except FileExistsError:
                    pass
            following = os.open(name, OPENING, dir_fd=here)
        except OSError as error:
            return _in_the_way(here, name, error) if error.errno in WALK_KINDS else (FAILED, {"error": _named(error)})
        finally:
            os.close(here)
        here = following
    try:
        if made:
            os.fchown(here, *owner)
            os.fchmod(here, FOLDER_MODE)
        if not _safe(here, owner):
            os.close(here)
            return IN_THE_WAY, {"error": UNSAFE}
    except OSError as error:
        os.close(here)
        return FAILED, {"error": _named(error)}
    return here


def opened(root: str, owner: tuple[int, int]) -> int | tuple[int, dict[str, object]]:
    """The lock's file, opened to read and write, made owner's at LOCK_MODE where missing, never through a link: a
    regular file owner's that no group or other may write; or what to answer."""
    folder = _walked(root, owner)
    if isinstance(folder, tuple):
        return folder
    try:
        try:
            descriptor = os.open(NAME, LOCKING, LOCK_MODE, dir_fd=folder)
        except IsADirectoryError:
            return IN_THE_WAY, {"error": "directory"}
        except OSError as error:
            return _in_the_way(folder, NAME, error) if error.errno in WALK_KINDS else (FAILED, {"error": _named(error)})
    finally:
        os.close(folder)
    try:
        seen = os.fstat(descriptor)
    except OSError as error:
        os.close(descriptor)
        return FAILED, {"error": _named(error)}
    if not stat.S_ISREG(seen.st_mode) or seen.st_uid != owner[0] or seen.st_mode & 0o022:
        os.close(descriptor)
        return IN_THE_WAY, {"error": UNSAFE}
    return descriptor


def holder(descriptor: int) -> dict[str, object] | None:
    """Whose run the lock's file names: its fleet, run and since, each of its shape; None where it names none."""
    try:
        found = json.loads(os.pread(descriptor, HOLDER_MOST, 0).decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        return None
    if not isinstance(found, dict):
        return None
    fleet, run, since = found.get("fleet"), found.get("run"), found.get("since")
    if not (_word(fleet) and _word(run) and type(since) is int and since >= 0):
        return None
    return {"fleet": fleet, "run": run, "since": since}


def _word(value: object) -> bool:
    return isinstance(value, str) and 0 < len(value) <= WORD_MOST and value.isprintable()


def taken(
    descriptor: int, wait: bool, said: Callable[[Mapping[str, object]], None]
) -> tuple[int, dict[str, object]] | None:
    """The lock taken on descriptor: at once, or where wait, once free, whose run holds it said first; None where it is
    taken, or what to answer: BUSY naming whose run where it is not and not wait."""
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return None
    except BlockingIOError:
        pass
    except OSError as error:
        return FAILED, {"error": _named(error)}
    by = holder(descriptor)
    if not wait:
        return BUSY, {"error": "held", "by": by}
    said({"waiting": by})
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
    except OSError as error:
        return FAILED, {"error": _named(error)}
    return None


def lasted(lease: float, given: int, clock: Callable[[], float] = time.monotonic) -> int:
    """The lock kept while given, a descriptor, has a line, or any bytes, within each lease seconds: HELD at its end,
    LAPSED where a lease passed with none."""
    until = clock() + lease
    while True:
        left = until - clock()
        if left <= 0:
            return LAPSED
        ready, _, _ = select.select([given], (), (), left)
        if not ready:
            continue
        try:
            data = os.read(given, READ_MOST)
        except OSError:
            return HELD
        if not data:
            return HELD
        until = clock() + lease


def _valid(asked: Mapping[str, object]) -> bool:
    lease = asked.get("lease")
    return (
        _word(asked.get("fleet"))
        and _word(asked.get("run"))
        and type(asked.get("wait")) is bool
        and isinstance(lease, (int, float))
        and not isinstance(lease, bool)
        and LEASE_LEAST <= lease <= LEASE_MOST
    )


def where(asked: object) -> tuple[Mapping[str, object], str, tuple[int, int]] | None:
    """What run-hold was asked, the folder that stands for / and the owner's uid and gid: ROOT, or a test's own
    STAND_IN beside ASKED; None where it is not that."""
    if not isinstance(asked, dict) or not set(ASKED) <= set(asked) or not _valid(asked):
        return None
    rest = {key: value for key, value in asked.items() if key not in ASKED}
    if not rest:
        return asked, *ROOT
    if sorted(rest) != sorted(STAND_IN):
        return None
    root, owner = rest["root"], rest["owner"]
    if not isinstance(root, str) or not root.startswith("/") or not isinstance(owner, list) or len(owner) != 2:
        return None
    if not all(type(each) is int and each >= 0 for each in owner):
        return None
    return asked, root, (owner[0], owner[1])


def _said(line: Mapping[str, object]) -> None:
    try:
        sys.stdout.write(json.dumps(line, sort_keys=True) + "\n")
        sys.stdout.flush()
    except (BrokenPipeError, ValueError):
        pass


def hold(
    asked: Mapping[str, object],
    root: str,
    owner: tuple[int, int],
    given: int = 0,
    said: Callable[[Mapping[str, object]], None] | None = None,
) -> int:
    """The lock under root taken as asked and its holder written, {"held": ...} said (by said, or on standard output),
    then kept (lasted) on given; its holder cleared at the end. The exit status, after a line where it was not taken."""
    say = _said if said is None else said
    descriptor = opened(root, owner)
    if isinstance(descriptor, tuple):
        status, line = descriptor
        say(line)
        return status
    try:
        refused = taken(descriptor, bool(asked["wait"]), say)
        if refused is not None:
            say(refused[1])
            return refused[0]
        mine = {"fleet": asked["fleet"], "run": asked["run"], "since": int(time.time()), "pid": os.getpid()}
        try:
            os.ftruncate(descriptor, 0)
            os.pwrite(descriptor, json.dumps(mine, sort_keys=True).encode("utf-8"), 0)
        except OSError as error:
            say({"error": _named(error)})
            return FAILED
        say({"held": mine})
        lease = asked["lease"]
        assert isinstance(lease, (int, float))
        status = lasted(float(lease), given)
        say({"ended": "lease" if status == LAPSED else "input"})
        try:
            os.ftruncate(descriptor, 0)
        except OSError:
            pass
        return status
    finally:
        os.close(descriptor)


def main(verb: str, asked: object) -> int:
    """verb, hold, asked ASKED (and a test's STAND_IN): its exit status, after its lines."""
    found = where(asked) if verb == "hold" else None
    if found is None:
        _said({"error": "bad-request"})
        return BAD
    return hold(*found)
