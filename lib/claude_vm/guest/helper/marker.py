"""The helper's marker verbs: marker-read, -write and -remove, the marker read by its name as the account, written and
removed as root through a temporary file and a rename; the add-on's marker-look, -swap and -drop, root's token of it,
its compare-and-write and compare-and-remove under the folder's lock; base-read (docs/architecture/engine/10-guest.md
§16.10). Each prints one JSON line and is its exit status, DONE, DIFFERS, IN_THE_WAY, FAILED or BAD, or LATE with no
line once DEADLINE has passed. Python 3.10 and the standard library alone."""

from __future__ import annotations

import errno
import fcntl
import hashlib
import json
import os
import re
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
    REASONS,
    contents,
    read,
    refusal,
)

DEADLINE = 5.0
DONE, DIFFERS, IN_THE_WAY, FAILED, BAD, LATE = 0, 3, 4, 5, 6, 9
WRITING = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
OPENING = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
PRINTABLE = frozenset(b"\n" + bytes(range(0x20, 0x7F)))
MARKER_MODE = 0o644
FOLDER_MODE = 0o755
STAND_IN = ("root", "owner")
ROOT = ("/", (0, 0))
EXPECT = "expect"
ABSENT, DIGEST, UNREADABLE = "absent", "sha256:", "unreadable:"
UNSAFE = "unsafe-path"
LINKED_FOLDER = "linked-folder"
WALK_KINDS = {errno.ELOOP: "link", errno.ENOTDIR: "not-a-directory"}
TOKEN_REASONS = frozenset({*REASONS, "not-a-directory", UNSAFE, LINKED_FOLDER})
LOOKS = 3
# §16.10
LITTER = re.compile(r"\.adopted\.([0-9]{1,10})\.[0-9a-f]{16}\Z")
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
        if error.errno in WALK_KINDS:
            return IN_THE_WAY, {"error": "link" if os.path.islink(path) else WALK_KINDS[error.errno]}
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
    try:
        return _put(folder, content, owner)
    finally:
        os.close(folder)


def _put(folder: int, content: bytes, owner: tuple[int, int]) -> tuple[int, dict[str, object]]:
    """content made the marker in the opened folder, as write says: the status and the line to answer."""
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
        _synced(folder)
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
        _synced(folder)
        return DONE, {"changed": True}
    except OSError as error:
        return FAILED, {"error": _named(error)}
    finally:
        os.close(folder)


def _synced(folder: int) -> None:
    """folder's entries made durable where its fsync can: the change it follows is made whatever it says."""
    try:
        os.fsync(folder)
    except OSError:
        pass


def _safe(descriptor: int, owner: tuple[int, int]) -> bool:
    seen = os.fstat(descriptor)
    return seen.st_uid == owner[0] and not seen.st_mode & 0o022


def _in_the_way(parent: int, name: str, error: OSError) -> tuple[int, dict[str, object]]:
    try:
        linked = stat.S_ISLNK(os.stat(name, dir_fd=parent, follow_symlinks=False).st_mode)
    except OSError:
        linked = False
    return IN_THE_WAY, {"error": LINKED_FOLDER if linked else WALK_KINDS[error.errno or errno.ENOTDIR]}


def _walked(root: str, owner: tuple[int, int], make: bool) -> int | tuple[int, dict[str, object]] | None:
    """The marker's folder opened from root a folder at a time, each owner's that no group or other may write, the
    last made owner's at FOLDER_MODE where missing and make, one another made first taken as found: its descriptor;
    None where a folder is missing and not make; otherwise what to answer."""
    try:
        here = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError as error:
        return FAILED, {"error": _named(error)}
    made = False
    for name in FOLDER:
        try:
            if not _safe(here, owner):
                return IN_THE_WAY, {"error": UNSAFE}
            if make and name == FOLDER[-1]:
                try:
                    os.mkdir(name, FOLDER_MODE, dir_fd=here)
                    made = True
                except FileExistsError:
                    pass
            following = os.open(name, OPENING, dir_fd=here)
        except FileNotFoundError:
            return (FAILED, {"error": "ENOENT"}) if make else None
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


def _locked(root: str, owner: tuple[int, int], make: bool) -> int | tuple[int, dict[str, object]] | None:
    """_walked's folder under its flock, held until the descriptor closes, or what _walked gives."""
    folder = _walked(root, owner, make)
    if folder is None or isinstance(folder, tuple):
        return folder
    try:
        fcntl.flock(folder, fcntl.LOCK_EX)
    except OSError as error:
        os.close(folder)
        return FAILED, {"error": _named(error)}
    return folder


def _token(folder: int, owner: tuple[int, int]) -> str:
    """What stands at the marker's name in folder, as root sees it: ABSENT, sha256:<digest> of its bytes, or
    unreadable:<why>, the name looked at again where an honest replace lands between the look and the open."""
    for _ in range(LOOKS):
        try:
            seen = os.stat(NAME, dir_fd=folder, follow_symlinks=False)
        except FileNotFoundError:
            return ABSENT
        except PermissionError:
            return UNREADABLE + "permission"
        except OSError:
            return UNREADABLE + "io-error"
        why = refusal(seen.st_mode, seen.st_uid, seen.st_size, owner[0])
        if why:
            return UNREADABLE + why
        try:
            descriptor = os.open(NAME, READING, dir_fd=folder)
        except FileNotFoundError:
            continue
        except PermissionError:
            return UNREADABLE + "permission"
        except OSError as error:
            if error.errno in (errno.ELOOP, errno.ENXIO):
                continue
            return UNREADABLE + "io-error"
        try:
            now = os.fstat(descriptor)
            if (now.st_dev, now.st_ino) != (seen.st_dev, seen.st_ino):
                continue
            why = refusal(now.st_mode, now.st_uid, now.st_size, owner[0])
            data = b"" if why else contents(descriptor)
        except OSError:
            return UNREADABLE + "io-error"
        finally:
            os.close(descriptor)
        if why or len(data) > MOST:
            return UNREADABLE + (why or "too-big")
        return DIGEST + hashlib.sha256(data).hexdigest()
    return UNREADABLE + "changed"


def _swept(folder: int) -> None:
    """Each temporary file of a marker's write in folder whose writer's process is gone, unlinked."""
    for name in os.listdir(folder):
        found = LITTER.fullmatch(name)
        if found is None or int(found.group(1)) in (0, os.getpid()):
            continue
        try:
            os.kill(int(found.group(1)), 0)
            continue
        except ProcessLookupError:
            pass
        except (OSError, OverflowError):
            continue
        try:
            if stat.S_ISREG(os.stat(name, dir_fd=folder, follow_symlinks=False).st_mode):
                os.unlink(name, dir_fd=folder)
        except OSError:
            pass


def valid(expect: object) -> bool:
    """Whether expect is a token: ABSENT, sha256:<64 hex digits>, or unreadable:<one of TOKEN_REASONS>."""
    if not isinstance(expect, str):
        return False
    if expect.startswith(DIGEST):
        digest = expect[len(DIGEST) :]
        return len(digest) == 64 and set(digest) <= set("0123456789abcdef")
    return expect == ABSENT or (expect.startswith(UNREADABLE) and expect[len(UNREADABLE) :] in TOKEN_REASONS)


def look(root: str = "/", owner: tuple[int, int] = (0, 0)) -> tuple[int, dict[str, object]]:
    """What stands at the marker's name as root sees it, its token, read through _walked under the folder's lock; a
    folder in the way on the walk is unreadable:<why>."""
    folder = _locked(root, owner, make=False)
    if folder is None:
        return DONE, {"now": ABSENT}
    if isinstance(folder, tuple):
        status, line = folder
        return (DONE, {"now": UNREADABLE + str(line["error"])}) if status == IN_THE_WAY else folder
    try:
        return DONE, {"now": _token(folder, owner)}
    finally:
        os.close(folder)


def swap(
    content: bytes, expect: object, root: str = "/", owner: tuple[int, int] = (0, 0)
) -> tuple[int, dict[str, object]]:
    """content made the marker as write makes it, only where what stands there now is expect, compared and changed
    under the folder's lock, a dead writer's temporary file swept first: DIFFERS with the token now there otherwise."""
    if not content.endswith(b"\n") or len(content) > MOST or not set(content) <= PRINTABLE or not valid(expect):
        return BAD, {"error": "bad-request"}
    folder = _locked(root, owner, make=True)
    if folder is None or isinstance(folder, tuple):
        return folder or (FAILED, {"error": "ENOENT"})
    try:
        _swept(folder)
        now = _token(folder, owner)
        return (DIFFERS, {"error": "differs", "now": now}) if now != expect else _put(folder, content, owner)
    except OSError as error:
        return FAILED, {"error": _named(error)}
    finally:
        os.close(folder)


def drop(expect: object, root: str = "/", owner: tuple[int, int] = (0, 0)) -> tuple[int, dict[str, object]]:
    """The marker unlinked as remove does, only where what stands there now is expect, under the folder's lock:
    DIFFERS with the token now there otherwise."""
    if not valid(expect):
        return BAD, {"error": "bad-request"}
    folder = _locked(root, owner, make=False)
    if folder is None:
        return (DONE, {"changed": False}) if expect == ABSENT else (DIFFERS, {"error": "differs", "now": ABSENT})
    if isinstance(folder, tuple):
        return folder
    try:
        _swept(folder)
        now = _token(folder, owner)
        if now != expect:
            return DIFFERS, {"error": "differs", "now": now}
        if now == ABSENT:
            return DONE, {"changed": False}
        seen = os.stat(NAME, dir_fd=folder, follow_symlinks=False)
        if not stat.S_ISREG(seen.st_mode):
            return IN_THE_WAY, {"error": KINDS.get(stat.S_IFMT(seen.st_mode), OTHER)}
        os.unlink(NAME, dir_fd=folder)
        _synced(folder)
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
    """verb, read, write, remove, look, swap, drop or base, run under DEADLINE, asked {} (or a test's STAND_IN), swap's
    and drop's with the token they expect; write's and swap's content their standard input: its exit status, after its
    one line."""
    signal.signal(signal.SIGALRM, _late)
    signal.setitimer(signal.ITIMER_REAL, DEADLINE)
    expect: object = None
    if verb in ("swap", "drop") and isinstance(asked, dict) and EXPECT in asked:
        asked = dict(asked)
        expect = asked.pop(EXPECT)
    elif verb in ("swap", "drop"):
        asked = None
    found = where(asked)
    if found is None or verb not in ("read", "write", "remove", "look", "swap", "drop", "base"):
        return _answered(BAD, {"error": "bad-request"})
    root, owner = found
    if verb == "read":
        return _answered(DONE, read(root, owner))
    if verb == "base":
        return _answered(DONE, base(root))
    if verb == "remove":
        return _answered(*remove(root, owner))
    if verb == "look":
        return _answered(*look(root, owner))
    if verb == "drop":
        return _answered(*drop(expect, root, owner))
    content = sys.stdin.buffer.read(MOST + 1)
    return _answered(*(swap(content, expect, root, owner) if verb == "swap" else write(content, root, owner)))
