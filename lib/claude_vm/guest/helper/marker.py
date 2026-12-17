"""The helper's verbs marker-read, marker-write and marker-remove, the adoption marker read by its own name as the
account (marker_read.py's read), written and removed as root through a temporary file and a rename, and base-read,
what layer 1's raw base check reads of the machine (docs/architecture/engine/10-guest.md §16.10). Each prints one JSON
line and is its exit status: DONE, IN_THE_WAY, FAILED or BAD; LATE, with no line, once DEADLINE has passed. Python
3.10 and the standard library alone."""

from __future__ import annotations

import errno
import json
import os
import signal
import stat
import struct
import sys
from collections.abc import Mapping

from ansible.module_utils.marker_read import (  # pyrefly: ignore[missing-import]
    FOLDER,
    KINDS,
    MOST,
    NAME,
    OTHER,
    READING,
    contents,
    read,
)

DEADLINE = 5.0
DONE, IN_THE_WAY, FAILED, BAD, LATE = 0, 4, 5, 6, 9
WRITING = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
OPENING = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FOLDER_KINDS = {errno.ELOOP: "link", errno.ENOTDIR: "not-a-directory"}
PRINTABLE = frozenset(b"\n" + bytes(range(0x20, 0x7F)))
MARKER_MODE = 0o644
FOLDER_MODE = 0o755
STAND_IN = ("root", "owner")
ROOT = ("/", (0, 0))
# §16.10
PENDING: list[tuple[int, str]] = []


def _named(error: OSError) -> str:
    return errno.errorcode.get(error.errno or errno.EIO, "EIO")


def _folder(root: str, owner: tuple[int, int], make: bool) -> int | tuple[int, dict[str, object]]:
    """The marker's folder under root, opened: made owner's at FOLDER_MODE where missing and make; or what to answer."""
    path = os.path.join(root, *FOLDER)
    made = False
    if make:
        try:
            os.mkdir(path, FOLDER_MODE)
            made = True
        except FileExistsError:
            pass
        except OSError as error:
            return FAILED, {"error": _named(error)}
    try:
        descriptor = os.open(path, OPENING)
    except FileNotFoundError:
        return (FAILED, {"error": "ENOENT"}) if make else (DONE, {"changed": False})
    except OSError as error:
        if error.errno in FOLDER_KINDS:
            return IN_THE_WAY, {"error": "link" if os.path.islink(path) else FOLDER_KINDS[error.errno]}
        return FAILED, {"error": _named(error)}
    if made:
        try:
            os.fchown(descriptor, *owner)
            os.fchmod(descriptor, FOLDER_MODE)
        except OSError as error:
            os.close(descriptor)
            return FAILED, {"error": _named(error)}
    return descriptor


def _same(folder: int, content: bytes, owner: tuple[int, int]) -> bool:
    """Whether the marker in folder is content already, owner's at MARKER_MODE."""
    try:
        seen = os.stat(NAME, dir_fd=folder, follow_symlinks=False)
        if not stat.S_ISREG(seen.st_mode) or seen.st_size != len(content):
            return False
        if (seen.st_uid, seen.st_gid, stat.S_IMODE(seen.st_mode)) != (*owner, MARKER_MODE):
            return False
        descriptor = os.open(NAME, READING, dir_fd=folder)
    except OSError:
        return False
    try:
        now = os.fstat(descriptor)
        return (now.st_dev, now.st_ino) == (seen.st_dev, seen.st_ino) and contents(descriptor) == content
    except OSError:
        return False
    finally:
        os.close(descriptor)


def write(content: bytes, root: str = "/", owner: tuple[int, int] = (0, 0)) -> tuple[int, dict[str, object]]:
    """content made the marker under root, whole, owner's at MARKER_MODE, through a temporary file renamed over the
    name, never through a link: the status and the line to answer."""
    if not content.endswith(b"\n") or len(content) > MOST or not set(content) <= PRINTABLE:
        return BAD, {"error": "bad-request"}
    folder = _folder(root, owner, make=True)
    if isinstance(folder, tuple):
        return folder
    temporary = None
    try:
        try:
            seen = os.stat(NAME, dir_fd=folder, follow_symlinks=False)
        except FileNotFoundError:
            seen = None
        if seen is not None and stat.S_ISDIR(seen.st_mode):
            return IN_THE_WAY, {"error": "directory"}
        if seen is not None and _same(folder, content, owner):
            return DONE, {"changed": False}
        temporary = f".{NAME}.{os.getpid()}.{os.urandom(8).hex()}"
        PENDING.append((folder, temporary))
        descriptor = os.open(temporary, WRITING, 0o600, dir_fd=folder)
        try:
            os.fchown(descriptor, *owner)
            os.fchmod(descriptor, MARKER_MODE)
            view = memoryview(content)
            while view:
                view = view[os.write(descriptor, view) :]
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        os.rename(temporary, NAME, src_dir_fd=folder, dst_dir_fd=folder)
        temporary = None
        PENDING.clear()
        os.fsync(folder)
        return DONE, {"changed": True}
    except OSError as error:
        return FAILED, {"error": _named(error)}
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary, dir_fd=folder)
            except OSError:
                pass
        PENDING.clear()
        os.close(folder)


def remove(root: str = "/", owner: tuple[int, int] = (0, 0)) -> tuple[int, dict[str, object]]:
    """The marker under root unlinked where it is a regular file, and nothing else: the status and the line."""
    folder = _folder(root, owner, make=False)
    if isinstance(folder, tuple):
        return folder
    try:
        try:
            seen = os.stat(NAME, dir_fd=folder, follow_symlinks=False)
        except FileNotFoundError:
            return DONE, {"changed": False}
        if not stat.S_ISREG(seen.st_mode):
            return IN_THE_WAY, {"error": KINDS.get(stat.S_IFMT(seen.st_mode), OTHER)}
        os.unlink(NAME, dir_fd=folder)
        os.fsync(folder)
        return DONE, {"changed": True}
    except OSError as error:
        return FAILED, {"error": _named(error)}
    finally:
        os.close(folder)


def base(root: str = "/") -> dict[str, object]:
    """The ID and ID_LIKE words of the first of os-release's two files under root that is there, uname's machine, and
    the bits of this Python's userland."""
    release: dict[str, str] = {}
    for path in (("etc", "os-release"), ("usr", "lib", "os-release")):
        try:
            with open(os.path.join(root, *path), "rb") as handle:
                text = handle.read(MOST * 4).decode("utf-8", "replace")
        except OSError:
            continue
        for line in text.splitlines():
            key, sep, value = line.partition("=")
            if sep and key in ("ID", "ID_LIKE"):
                release[key] = value.strip().strip("\"'")
        break
    family = [release.get("ID", ""), *release.get("ID_LIKE", "").split()]
    return {
        "family": [word for word in family if word],
        "machine": os.uname().machine,
        "bits": struct.calcsize("P") * 8,
    }


def where(asked: object) -> tuple[str, tuple[int, int]] | None:
    """The folder that stands for / and the owner's uid and gid, from what the verb was asked: ROOT for {}, a test's
    own for STAND_IN's two keys; None for anything else."""
    if asked == {}:
        return ROOT
    if not isinstance(asked, dict) or sorted(asked) != sorted(STAND_IN):
        return None
    root, owner = asked["root"], asked["owner"]
    if not isinstance(root, str) or not root.startswith("/") or not isinstance(owner, list) or len(owner) != 2:
        return None
    if not all(type(each) is int and each >= 0 for each in owner):
        return None
    return root, (owner[0], owner[1])


def _late(signum: int, frame: object) -> None:
    """The verb ended at once, its temporary file, where one may stand (PENDING), unlinked first."""
    for folder, temporary in PENDING:
        try:
            os.unlink(temporary, dir_fd=folder)
        except OSError:
            pass
    os._exit(LATE)


def _answered(status: int, line: Mapping[str, object]) -> int:
    sys.stdout.write(json.dumps(line, sort_keys=True) + "\n")
    sys.stdout.flush()
    return status


def main(verb: str, asked: object) -> int:
    """verb, read, write, remove or base, run under DEADLINE, asked {} (or a test's STAND_IN); write's content its
    standard input: its exit status, after its one line."""
    signal.signal(signal.SIGALRM, _late)
    signal.setitimer(signal.ITIMER_REAL, DEADLINE)
    found = where(asked)
    if found is None or verb not in ("read", "write", "remove", "base"):
        return _answered(BAD, {"error": "bad-request"})
    root, owner = found
    if verb == "read":
        return _answered(DONE, read(root, owner))
    if verb == "base":
        return _answered(DONE, base(root))
    if verb == "remove":
        return _answered(*remove(root, owner))
    return _answered(*write(sys.stdin.buffer.read(MOST + 1), root, owner))
