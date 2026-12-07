"""The helper's verbs keylines-files, keylines-list and keylines-remove: the files sshd reads an account's keys from,
as root by sshd -T; each key line of them by its fingerprint, as the account; and the lines of some keys taken out,
each file replaced whole under a lock on its folder (docs/architecture/engine.md §16.10). Each prints one JSON line and
exits DONE, or BAD; LATE, with no line, once DEADLINE has passed. Python 3.10 and the standard library alone.
"""

from __future__ import annotations

import base64
import binascii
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
from collections.abc import Callable, Mapping

SSHD = "/usr/sbin/sshd"
SSHD_PATH = "/usr/sbin:/usr/bin:/sbin:/bin"
LOOPBACK = "127.0.0.1"
MOST = 1 << 20
FILES_MOST = 16
NAME_MOST = 1024
KEYS_MOST = 1024
DEADLINE = 5.0
SSHD_SECONDS = 4.0
DONE, BAD, LATE = 0, 6, 9
READING = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC
WRITING = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
OPENING = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
KINDS = {
    stat.S_IFLNK: "link",
    stat.S_IFIFO: "fifo",
    stat.S_IFDIR: "directory",
    stat.S_IFCHR: "char-device",
    stat.S_IFBLK: "block-device",
    stat.S_IFSOCK: "socket",
}
OTHER = "not-a-regular-file"
NOT_THE_ACCOUNTS = "not-the-account-s"
REASONS = (*KINDS.values(), OTHER, "hard-links", "too-big", "permission", "io-error", "changed", "token")
ACCOUNT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,63}")
FINGERPRINT = re.compile(r"SHA256:[A-Za-z0-9+/]{43}")
FILE = re.compile(rf"[!-~]{{1,{NAME_MOST}}}")
UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
COMMENT = re.compile(f"agent-warehouse:fleet=({UUID}):controller=({UUID})")
TOKENS = re.compile(r"%(.?)", re.S)
# §16.10
RSA_SHA2 = frozenset({"rsa-sha2-256", "rsa-sha2-512"})
_TYPE = r"(?:ssh|ecdsa|sk)-[!-~]+|rsa-sha2-(?:256|512)"
_DATA = r"AAAA[0-9A-Za-z+/]+={0,2}"
_OPTIONS = r'(?:\\"|\\(?!")|[^ \t"\n\\]|"(?:\\"|\\(?!")|[^"\n\\])*")+'
_BARE = re.compile(rf"(?P<type>{_TYPE})[ \t]+(?P<data>{_DATA})(?:[ \t]|\Z)")
_OPTIONED = re.compile(rf"{_OPTIONS}[ \t]+(?P<type>{_TYPE})[ \t]+(?P<data>{_DATA})(?:[ \t]|\Z)")
# §16.10
PENDING: list[tuple[int, str]] = []


def _blob(kind: str, data: str) -> bytes | None:
    try:
        blob = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        return None
    if len(blob) < 4:
        return None
    (size,) = struct.unpack(">I", blob[:4])
    named = blob[4 : 4 + size]
    if named == kind.encode("ascii") or (kind in RSA_SHA2 and named == b"ssh-rsa"):
        return blob
    return None


def parsed(line: str) -> tuple[bytes, bool, str] | None:
    """The blob of the key a line of authorized_keys authorises, whether options stand before it, and its comment;
    None for a blank line, one commented out, or one with no key: read as sshd reads a line."""
    text = line.rstrip("\r\n").lstrip(" \t")
    if not text or text.startswith("#"):
        return None
    for found, options in ((_BARE.match(text), False), (_OPTIONED.match(text), True)):
        blob = _blob(found["type"], found["data"]) if found is not None else None
        if found is not None and blob is not None:
            return blob, options, text[found.end() :].strip(" \t")
    return None


def fingerprint(blob: bytes) -> str:
    """A key's SHA256 fingerprint, as ssh-keygen -l prints it, from its blob."""
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode("ascii").rstrip("=")


def lines_of(data: bytes) -> list[bytes]:
    """data cut after each newline, as sshd reads its lines: every byte kept, the last without one where it has none."""
    parts = data.split(b"\n")
    cut = [part + b"\n" for part in parts[:-1]]
    return [*cut, parts[-1]] if parts[-1] else cut


def expanded(word: str, home: str, account: str, uid: int) -> str | None:
    """A word of AuthorizedKeysFile as sshd expands it for the account: its tokens %%, %h, %u and %U, then the home
    before it where it is not absolute; None for any other token."""
    values = {"%": "%", "h": home, "u": account, "U": str(uid)}
    if any(found.group(1) not in values for found in TOKENS.finditer(word)):
        return None
    path = TOKENS.sub(lambda found: values[found.group(1)], word)
    return path if path.startswith("/") else os.path.join(home, path)


def _refusal(seen: os.stat_result) -> str | None:
    if not stat.S_ISREG(seen.st_mode):
        return KINDS.get(stat.S_IFMT(seen.st_mode), OTHER)
    if seen.st_size > MOST:
        return "too-big"
    return None


def _why(error: OSError, missing: str) -> str:
    if isinstance(error, (FileNotFoundError, NotADirectoryError)):
        return missing
    if isinstance(error, PermissionError):
        return "permission"
    if error.errno in (errno.ELOOP, errno.ENXIO):
        return "changed"
    return "io-error"


def _read(folder: int, base: str) -> tuple[os.stat_result, bytes] | str:
    """The file base in folder, read whole where it is a regular file of at most MOST bytes, the same as lstat saw it:
    its stat and its bytes, or why not (REASONS). FileNotFoundError where nothing is at the name."""
    seen = os.stat(base, dir_fd=folder, follow_symlinks=False)
    why = _refusal(seen)
    if why:
        return why
    try:
        descriptor = os.open(base, READING, dir_fd=folder)
    except OSError as error:
        return _why(error, "changed")
    try:
        now = os.fstat(descriptor)
        if (now.st_dev, now.st_ino) != (seen.st_dev, seen.st_ino):
            return "changed"
        why = _refusal(now)
        if why:
            return why
        data = b""
        while len(data) <= MOST:
            chunk = os.read(descriptor, MOST + 1 - len(data))
            if not chunk:
                break
            data += chunk
    except OSError as error:
        return _why(error, "changed")
    finally:
        os.close(descriptor)
    if len(data) > MOST:
        return "too-big"
    return now, data


def _opened(
    word: str, home: str, account: str, then: Callable[[int, str], dict[str, object]], lock: bool
) -> dict[str, object]:
    """then(folder, name) for the file a word of AuthorizedKeysFile names, its links followed: its folder opened, and
    locked where lock is; the answer for the word."""
    path = expanded(word, home, account, os.getuid())
    if path is None:
        return {"file": word, "state": "refused", "why": "token"}
    folder_path, base = os.path.split(os.path.realpath(path))
    try:
        folder = os.open(folder_path, OPENING)
    except OSError as error:
        why = _why(error, "absent")
        return {"file": word, "state": "absent"} if why == "absent" else {"file": word, "state": "refused", "why": why}
    try:
        if lock:
            fcntl.flock(folder, fcntl.LOCK_EX)
        return {"file": word, **then(folder, base)}
    except FileNotFoundError:
        return {"file": word, "state": "absent"}
    except OSError as error:
        return {"file": word, "state": "refused", "why": _why(error, "changed")}
    finally:
        os.close(folder)


def _keys(data: bytes) -> list[tuple[int, str, bool, str] | None]:
    """Each line of data: its key's fingerprint, whether options stand before it, and its comment; None for a line
    that holds no key."""
    found: list[tuple[int, str, bool, str] | None] = []
    for number, line in enumerate(lines_of(data), 1):
        key = parsed(line.decode("utf-8", "surrogateescape"))
        found.append(None if key is None else (number, fingerprint(key[0]), key[1], key[2]))
    return found


def listed(word: str, home: str, account: str) -> dict[str, object]:
    """The file a word of AuthorizedKeysFile names: absent; refused, and why; or read, whether it is the account's
    own, and each key line by its number, fingerprint, options and the IDs its comment names in the product's form."""

    def read(folder: int, base: str) -> dict[str, object]:
        found = _read(folder, base)
        if isinstance(found, str):
            return {"state": "refused", "why": found}
        seen, data = found
        lines = []
        for each in _keys(data):
            if each is not None:
                number, printed, options, comment = each
                named = COMMENT.fullmatch(comment)
                fleet, controller = named.groups() if named else (None, None)
                lines.append(
                    {
                        "line": number,
                        "fingerprint": printed,
                        "options": options,
                        "fleet": fleet,
                        "controller": controller,
                    }
                )
        return {"state": "read", "account": seen.st_uid == os.getuid(), "lines": lines}

    return _opened(word, home, account, read, lock=False)


def _written(folder: int, base: str, seen: os.stat_result, data: bytes) -> dict[str, object]:
    """data made the file base in folder through a temporary file beside it, with seen's mode and group, renamed over
    it where it is still the file seen; what to answer."""
    made = f".{base}.{os.getpid()}.{os.urandom(8).hex()}"
    temporary: str | None = made
    try:
        PENDING.append((folder, made))
        descriptor = os.open(made, WRITING, 0o600, dir_fd=folder)
        try:
            if os.fstat(descriptor).st_gid != seen.st_gid:
                os.fchown(descriptor, -1, seen.st_gid)
            os.fchmod(descriptor, stat.S_IMODE(seen.st_mode))
            view = memoryview(data)
            while view:
                view = view[os.write(descriptor, view) :]
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        now = os.stat(base, dir_fd=folder, follow_symlinks=False)
        if (now.st_dev, now.st_ino, now.st_size, now.st_mtime_ns) != (
            seen.st_dev,
            seen.st_ino,
            seen.st_size,
            seen.st_mtime_ns,
        ):
            return {"state": "refused", "why": "changed"}
        os.rename(made, base, src_dir_fd=folder, dst_dir_fd=folder)
        temporary = None
        os.fsync(folder)
        return {}
    except OSError as error:
        return {"state": "failed", "error": errno.errorcode.get(error.errno or errno.EIO, "EIO")}
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary, dir_fd=folder)
            except OSError:
                pass
        PENDING.clear()


def rewritten(
    word: str, home: str, account: str, edit: Callable[[list[bytes]], list[bytes] | None]
) -> dict[str, object]:
    """The file a word of AuthorizedKeysFile names, its lines given to edit under a lock on its folder held from the
    read to the rename, and replaced whole by what edit gives where it gives any: absent; refused, and why; failed,
    and the errno's name; unchanged; or written."""

    def replace(folder: int, base: str) -> dict[str, object]:
        found = _read(folder, base)
        if isinstance(found, str):
            return {"state": "refused", "why": found}
        seen, data = found
        lines = edit(lines_of(data))
        if lines is None:
            return {"state": "unchanged"}
        if seen.st_uid != os.getuid():
            return {"state": "refused", "why": NOT_THE_ACCOUNTS}
        if seen.st_nlink > 1:
            return {"state": "refused", "why": "hard-links"}
        return _written(folder, base, seen, b"".join(lines)) or {"state": "written"}

    return _opened(word, home, account, replace, lock=True)


def removed(word: str, home: str, account: str, remove: frozenset[str], keep: frozenset[str]) -> dict[str, object]:
    """The lines whose key's fingerprint is one of remove, and none of keep, taken out of the file a word names (as
    rewritten): its answer, with how many lines were taken out, or, where it was read and not replaced, are left."""
    taken = 0

    def edit(lines: list[bytes]) -> list[bytes] | None:
        nonlocal taken
        kept = []
        for line in lines:
            key = parsed(line.decode("utf-8", "surrogateescape"))
            printed = fingerprint(key[0]) if key is not None else None
            if printed in remove and printed not in keep:
                taken += 1
            else:
                kept.append(line)
        return kept if taken else None

    answer = rewritten(word, home, account, edit)
    if answer.get("state") == "written":
        return {"file": word, "state": "removed", "removed": taken}
    return {**answer, "left": taken} if taken else answer


def files(account: str, sshd: str = SSHD) -> dict[str, object]:
    """AuthorizedKeysFile's words as sshd -T says them for the account's sessions, run as root: an empty list for
    none; an error where sshd did not say them."""
    import subprocess

    spec = f"user={account},host={LOOPBACK},addr={LOOPBACK}"
    try:
        ran = subprocess.run(
            [sshd, "-T", "-C", spec],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=SSHD_SECONDS,
            env={"PATH": SSHD_PATH, "LC_ALL": "C"},
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return {"error": "sshd"}
    if ran.returncode != 0:
        return {"error": "sshd"}
    for line in ran.stdout.decode("utf-8", "replace").splitlines():
        name, _, value = line.partition(" ")
        if name.lower() == "authorizedkeysfile":
            words = value.split()
            return {"files": [] if words == ["none"] else words}
    return {"error": "sshd"}


def _held(given: object, pattern: re.Pattern[str], most: int) -> list[str] | None:
    if not isinstance(given, list) or len(given) > most:
        return None
    return given if all(isinstance(each, str) and pattern.fullmatch(each) for each in given) else None


def where(verb: str, asked: object) -> tuple[str, str, list[str], frozenset[str], frozenset[str]] | None:
    """What verb was asked, held to its shape: the account; files' sshd (a test's alone); list's and remove's files;
    remove's fingerprints to remove and to keep. None for anything else."""
    if not isinstance(asked, dict) or not isinstance(asked.get("account"), str):
        return None
    account, sshd = asked["account"], asked.get("sshd", SSHD)
    if not ACCOUNT.fullmatch(account):
        return None
    if verb == "files":
        shape = {"account", "sshd"} if "sshd" in asked else {"account"}
        if set(asked) != shape or not isinstance(sshd, str) or not sshd.startswith("/"):
            return None
        return account, sshd, [], frozenset(), frozenset()
    shape = {"account", "files"} if verb == "list" else {"account", "files", "remove", "keep"}
    if verb not in ("list", "remove") or set(asked) != shape:
        return None
    words = _held(asked["files"], FILE, FILES_MOST)
    remove = _held(asked.get("remove", []), FINGERPRINT, KEYS_MOST)
    keep = _held(asked.get("keep", []), FINGERPRINT, KEYS_MOST)
    if words is None or remove is None or keep is None:
        return None
    return account, SSHD, words, frozenset(remove), frozenset(keep)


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


def main(verb: str, asked: object, home: str | None = None) -> int:
    """verb, files, list or remove, run under DEADLINE with what it was asked (where), home the account's own
    (HOME where None): its exit status, after its one line."""
    signal.signal(signal.SIGALRM, _late)
    signal.setitimer(signal.ITIMER_REAL, DEADLINE)
    found = where(verb, asked)
    if found is None:
        return _answered(BAD, {"error": "bad-request"})
    account, sshd, words, remove, keep = found
    if verb == "files":
        return _answered(DONE, files(account, sshd))
    home = home or os.path.expanduser("~")
    if verb == "list":
        return _answered(DONE, {"files": [listed(word, home, account) for word in words]})
    return _answered(DONE, {"files": [removed(word, home, account, remove, keep) for word in words]})
