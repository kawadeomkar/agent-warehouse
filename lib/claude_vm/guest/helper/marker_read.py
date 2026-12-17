"""The adoption marker's read, the reading half of the helper's marker verbs (marker.py), which aw status's probe
carries too: what stands at the marker's name, looked at with lstat and opened only as a regular file that its owner
alone may write, never written (docs/architecture/engine/10-guest.md §16.10). Python 3.10 and the standard library
alone."""

from __future__ import annotations

import base64
import errno
import os
import stat

FOLDER = ("var", "lib", "agent-warehouse")
NAME = "adopted"
MOST = 4096
READING = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC
KINDS = {
    stat.S_IFLNK: "link",
    stat.S_IFIFO: "fifo",
    stat.S_IFDIR: "directory",
    stat.S_IFCHR: "char-device",
    stat.S_IFBLK: "block-device",
    stat.S_IFSOCK: "socket",
}
OTHER = "not-a-regular-file"
REASONS = (*KINDS.values(), OTHER, "not-root-only", "permission", "too-big", "changed", "io-error")


def _unreadable(reason: str) -> dict[str, str]:
    return {"state": "unreadable", "reason": reason}


def refusal(mode: int, uid: int, size: int, owner: int) -> str | None:
    """Why what stat found at the name is no marker to read, from REASONS; None for a regular file of owner's that
    owner alone may write, at most MOST bytes."""
    if not stat.S_ISREG(mode):
        return KINDS.get(stat.S_IFMT(mode), OTHER)
    if uid != owner or mode & 0o022:
        return "not-root-only"
    if size > MOST:
        return "too-big"
    return None


def contents(descriptor: int) -> bytes:
    """What descriptor holds, at most MOST + 1 bytes: one more than a marker may be, so that a longer one is seen."""
    data = b""
    while len(data) <= MOST:
        chunk = os.read(descriptor, MOST + 1 - len(data))
        if not chunk:
            break
        data += chunk
    return data


def at(path: str, owner: int) -> dict[str, str]:
    """What stands at path, the marker's name, for the owner's uid owner: absent; unreadable, and why (REASONS); or
    present, its bytes in base64. The name alone is looked at with lstat, then opened only as a regular file and
    confirmed the same."""
    try:
        seen = os.lstat(path)
    except FileNotFoundError:
        return {"state": "absent"}
    except NotADirectoryError:
        return _unreadable(OTHER)
    except PermissionError:
        return _unreadable("permission")
    except OSError:
        return _unreadable("io-error")
    why = refusal(seen.st_mode, seen.st_uid, seen.st_size, owner)
    if why:
        return _unreadable(why)
    try:
        descriptor = os.open(path, READING)
    except PermissionError:
        return _unreadable("permission")
    except (FileNotFoundError, NotADirectoryError):
        return _unreadable("changed")
    except OSError as error:
        return _unreadable("changed" if error.errno in (errno.ELOOP, errno.ENXIO) else "io-error")
    try:
        now = os.fstat(descriptor)
        if (now.st_dev, now.st_ino) != (seen.st_dev, seen.st_ino):
            return _unreadable("changed")
        why = refusal(now.st_mode, now.st_uid, now.st_size, owner)
        if why:
            return _unreadable(why)
        data = contents(descriptor)
    except OSError:
        return _unreadable("io-error")
    finally:
        os.close(descriptor)
    if len(data) > MOST:
        return _unreadable("too-big")
    return {"state": "present", "data": base64.b64encode(data).decode("ascii")}


def read(root: str = "/", owner: tuple[int, int] = (0, 0)) -> dict[str, str]:
    """at() of the marker's name under root, for owner's uid: marker-read's answer."""
    return at(os.path.join(root, *FOLDER, NAME), owner[0])
