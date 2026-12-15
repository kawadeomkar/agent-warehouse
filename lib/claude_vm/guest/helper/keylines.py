"""The helper's verbs keylines-connection, keylines-files, keylines-list and keylines-remove: the account's connection;
the files sshd reads its keys from for it, as root by sshd -T; each key line of them by its fingerprint, as the account
(keylines_read.py); the lines of some keys taken out, each file replaced whole under a lock on its folder (§16.10).
Each prints one JSON line and exits DONE, or BAD; LATE, with no line, once DEADLINE has passed. Python 3.10.
"""

from __future__ import annotations

import errno
import fcntl
import ipaddress
import json
import os
import re
import signal
import stat
import sys
from collections.abc import Callable, Mapping

from ansible.module_utils.keylines_read import (  # pyrefly: ignore[missing-import]
    KINDS,
    OTHER,
    fingerprint,
    lines_of,
    listed,
    opened,
    parsed,
    read,
)

SSHD = "/usr/sbin/sshd"
SSHD_PATH = "/usr/sbin:/usr/bin:/sbin:/bin"
LOOPBACK = "127.0.0.1"
FILES_MOST = 16
NAME_MOST = 1024
KEYS_MOST = 1024
DEADLINE = 5.0
SSHD_SECONDS = 4.0
DONE, BAD, LATE = 0, 6, 9
WRITING = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
NOT_THE_ACCOUNTS = "not-the-account-s"
REASONS = (*KINDS.values(), OTHER, "hard-links", "too-big", "permission", "io-error", "changed", "token")
ACCOUNT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,63}")
FINGERPRINT = re.compile(r"SHA256:[A-Za-z0-9+/]{43}")
FILE = re.compile(rf"[!-~]{{1,{NAME_MOST}}}")
ADDRESS = re.compile(r"[0-9A-Fa-f:.]{2,45}")
PORT = re.compile(r"[1-9][0-9]{0,4}")
# §16.10
PENDING: list[tuple[int, str]] = []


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


def _locked(folder: int) -> None:
    fcntl.flock(folder, fcntl.LOCK_EX)


def rewritten(
    word: str, home: str, account: str, edit: Callable[[list[bytes]], list[bytes] | None]
) -> dict[str, object]:
    """The file a word of AuthorizedKeysFile names, its lines given to edit under a lock on its folder held from the
    read to the rename, and replaced whole by what edit gives where it gives any: absent; refused, and why; failed,
    and the errno's name; unchanged; or written."""

    def replace(folder: int, base: str) -> dict[str, object]:
        found = read(folder, base)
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

    return opened(word, home, account, replace, hold=_locked)


def removed(word: str, home: str, account: str, remove: frozenset[str], keep: frozenset[str]) -> dict[str, object]:
    """The lines whose key's fingerprint is one of remove, and none of keep, taken out of the file a word names (as
    rewritten): its answer, with how many lines were taken out, or, where it was read and not replaced, are left."""
    taken = [0]

    def edit(lines: list[bytes]) -> list[bytes] | None:
        kept = []
        for line in lines:
            key = parsed(line.decode("utf-8", "surrogateescape"))
            printed = fingerprint(key[0]) if key is not None else None
            if printed in remove and printed not in keep:
                taken[0] += 1
            else:
                kept.append(line)
        return kept if taken[0] else None

    answer = rewritten(word, home, account, edit)
    if answer.get("state") == "written":
        return {"file": word, "state": "removed", "removed": taken[0]}
    return {**answer, "left": taken[0]} if taken[0] else answer


def address(given: object) -> str | None:
    """given where it is an IPv4 or IPv6 address, written as such and nothing else."""
    if not isinstance(given, str) or not ADDRESS.fullmatch(given):
        return None
    try:
        ipaddress.ip_address(given)
    except ValueError:
        return None
    return given


def port(given: object) -> str | None:
    """given where it is a port number, 1 to 65535, in digits alone."""
    return given if isinstance(given, str) and PORT.fullmatch(given) and int(given) <= 65535 else None


def held_connection(given: object) -> dict[str, str] | None:
    """given where it is a connection's addr, laddr and lport, each held to its form."""
    if not isinstance(given, dict) or set(given) != {"addr", "laddr", "lport"}:
        return None
    held = {"addr": address(given["addr"]), "laddr": address(given["laddr"]), "lport": port(given["lport"])}
    return {name: value for name, value in held.items() if value is not None} if all(held.values()) else None


def connection(value: str | None) -> dict[str, object]:
    """The connection SSH_CONNECTION's value names, run as the account: its client's address (addr), and the address
    and port it reached (laddr, lport); None where there is none or it is not four such words."""
    words = (value or "").split(" ")
    if len(words) != 4 or port(words[1]) is None:
        return {"connection": None}
    return {"connection": held_connection({"addr": words[0], "laddr": words[2], "lport": words[3]})}


def spec_for(account: str, given: Mapping[str, str] | None) -> str:
    """sshd -T -C's words for the account's sessions over the connection given, held; the loopback where none."""
    if given is None:
        return f"user={account},host={LOOPBACK},addr={LOOPBACK}"
    addr, laddr, lport = given["addr"], given["laddr"], given["lport"]
    return f"user={account},host={addr},addr={addr},laddr={laddr},lport={lport}"


def files(account: str, sshd: str = SSHD, given: Mapping[str, str] | None = None) -> dict[str, object]:
    """AuthorizedKeysFile's words as sshd -T says them for the account's sessions over the connection given, run as
    root: an empty list for none, and command true where it names an AuthorizedKeysCommand; an error where sshd did
    not say them."""
    import subprocess

    spec = spec_for(account, given)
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
    said: dict[str, list[str]] = {}
    for line in ran.stdout.decode("utf-8", "replace").splitlines():
        name, _, value = line.partition(" ")
        said.setdefault(name.lower(), value.split())
    words = said.get("authorizedkeysfile")
    if words is None:
        return {"error": "sshd"}
    command = said.get("authorizedkeyscommand", ["none"]) not in (["none"], [])
    return {"files": [] if words == ["none"] else words, **({"command": True} if command else {})}


def _held(given: object, pattern: re.Pattern[str], most: int) -> list[str] | None:
    if not isinstance(given, list) or len(given) > most:
        return None
    return given if all(isinstance(each, str) and pattern.fullmatch(each) for each in given) else None


def where(
    verb: str, asked: object
) -> tuple[str, str, list[str], frozenset[str], frozenset[str], dict[str, str] | None] | None:
    """What verb was asked, held to its shape: the account; files' sshd (a test's alone) and connection (held, None
    where none was given); list's and remove's files; remove's fingerprints to remove and to keep. None for anything
    else."""
    if not isinstance(asked, dict) or not isinstance(asked.get("account"), str):
        return None
    account, sshd = asked["account"], asked.get("sshd", SSHD)
    if not ACCOUNT.fullmatch(account):
        return None
    if verb == "files":
        given = held_connection(asked["connection"]) if "connection" in asked else None
        shape = {"account"} | {name for name in ("sshd", "connection") if name in asked}
        if set(asked) != shape or not isinstance(sshd, str) or not sshd.startswith("/"):
            return None
        if "connection" in asked and given is None:
            return None
        return account, sshd, [], frozenset(), frozenset(), given
    shape = {"account", "files"} if verb == "list" else {"account", "files", "remove", "keep"}
    if verb not in ("list", "remove") or set(asked) != shape:
        return None
    words = _held(asked["files"], FILE, FILES_MOST)
    remove = _held(asked.get("remove", []), FINGERPRINT, KEYS_MOST)
    keep = _held(asked.get("keep", []), FINGERPRINT, KEYS_MOST)
    if words is None or remove is None or keep is None:
        return None
    return account, SSHD, words, frozenset(remove), frozenset(keep), None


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
    """verb, connection, files, list or remove, run under DEADLINE with what it was asked (where), home the account's
    own (HOME where None): its exit status, after its one line."""
    signal.signal(signal.SIGALRM, _late)
    signal.setitimer(signal.ITIMER_REAL, DEADLINE)
    if verb == "connection":
        if asked != {}:
            return _answered(BAD, {"error": "bad-request"})
        return _answered(DONE, connection(os.environ.get("SSH_CONNECTION")))
    found = where(verb, asked)
    if found is None:
        return _answered(BAD, {"error": "bad-request"})
    account, sshd, words, remove, keep, given = found
    if verb == "files":
        return _answered(DONE, files(account, sshd, given))
    home = home or os.path.expanduser("~")
    if verb == "list":
        return _answered(DONE, {"files": [listed(word, home, account) for word in words]})
    return _answered(DONE, {"files": [removed(word, home, account, remove, keep) for word in words]})
