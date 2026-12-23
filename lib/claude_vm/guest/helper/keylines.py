"""The helper's verbs keylines-connection, -files, -list, -remove, -add and -only: the account's connection; the files
sshd reads its keys from for it, as root by sshd -T; each key line of them by its fingerprint, as the account
(keylines_read.py); some keys' lines taken out, one's put on, or every one's but one's taken out, each file replaced
whole under a lock on its folder (§16.10). Each prints one JSON line and exits DONE, or BAD; LATE, with no line, past
DEADLINE. Python 3.10."""

from __future__ import annotations

import errno
import fcntl
import hashlib
import ipaddress
import json
import os
import re
import signal
import stat
import sys
from collections.abc import Callable, Mapping

from ansible.module_utils.keylines_read import (  # pyrefly: ignore[missing-import]
    COMMENT,
    KINDS,
    OTHER,
    SSHD,
    SSHD_PATH,
    SSHD_SECONDS,
    expanded,
    file_word,
    fingerprint,
    lines_of,
    listed,
    opened,
    parsed,
    read,
    said_files,
    spec_for,
)

FILES_MOST = 16
KEYS_MOST = 1024
DEADLINE = 5.0
DONE, BAD, LATE = 0, 6, 9
WRITING = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
NOT_THE_ACCOUNTS = "not-the-account-s"
REASONS = (*KINDS.values(), OTHER, "hard-links", "too-big", "permission", "io-error", "changed", "token")
ACCOUNT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,63}")
FINGERPRINT = re.compile(r"SHA256:[A-Za-z0-9+/]{43}")
LINE_MOST = 16384
READER = re.compile(
    r'restrict,command="exec /usr/bin/python3 -I -B -c \'([^\'\n]{1,8192})\''
    r' ([a-z_][a-z0-9_-]{0,31}) (/[A-Za-z0-9._/-]{0,255})"'
)
PINS = re.compile(r'\[\\"[0-9a-f]{64}\\"(?:,\\"[0-9a-f]{64}\\")?\]')
GATE = "f83e51b0c15af78d7d07696a43fbe4ce9859f617d3567efe8e0d9b467ee74d28"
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


def removed(
    word: str, home: str, account: str, remove: frozenset[str], keep: frozenset[str], newline: bool = False
) -> dict[str, object]:
    """The lines whose key's fingerprint is one of remove, and none of keep, taken out of the file a word names (as
    rewritten; newline, the newline the add gave its last line taken out again where the line taken is the last): its
    answer, with how many lines were taken out, or, where it was read and not replaced, are left."""
    return _taken_out(word, home, account, lambda printed: printed in remove and printed not in keep, newline)


def _taken_out(
    word: str, home: str, account: str, taking: Callable[[str], bool], newline: bool = False
) -> dict[str, object]:
    """The key lines whose fingerprint taking takes taken out of the file a word names, as removed answers."""
    taken = [0]

    def edit(lines: list[bytes]) -> list[bytes] | None:
        kept: list[bytes] = []
        last = False
        for line in lines:
            key = parsed(line.decode("utf-8", "surrogateescape"))
            printed = fingerprint(key[0]) if key is not None else None
            last = printed is not None and taking(printed)
            if last:
                taken[0] += 1
            else:
                kept.append(line)
        if newline and last and kept and kept[-1].endswith(b"\n"):
            kept[-1] = kept[-1][:-1]
        return kept if taken[0] else None

    answer = rewritten(word, home, account, edit)
    if answer.get("state") == "written":
        return {"file": word, "state": "removed", "removed": taken[0]}
    return {**answer, "left": taken[0]} if taken[0] else answer


def _holds(line: bytes, printed: str, exact: str | None = None) -> str | None:
    """held where line authorises the key of printed (as exact, where given; stale where another line of it), declined
    where a copy of such a line commented out does (its owner's no), None otherwise."""
    text = line.decode("utf-8", "surrogateescape")
    key = parsed(text)
    if key is not None and fingerprint(key[0]) == printed:
        return "held" if exact is None or text.rstrip("\r\n") == exact else "stale"
    if key is not None:
        return None
    bare = text.lstrip(" \t")
    if not bare.startswith("#"):
        return None
    key = parsed(bare.lstrip("# \t"))
    return "declined" if key is not None and fingerprint(key[0]) == printed else None


def _found(word: str, home: str, account: str, printed: str, exact: str | None = None) -> str | None:
    """held or declined where a line of the file a word names is (_holds), stale where the first of its key's lines
    there sshd would read is another than exact, None where none is or it is not read."""

    def scan(folder: int, base: str) -> dict[str, object]:
        found = read(folder, base)
        if isinstance(found, str):
            return {}
        return {"held": _first([_holds(line, printed, exact) for line in lines_of(found[1])])}

    held = opened(word, home, account, scan).get("held")
    return held if isinstance(held, str) else None


def _first(states: list[str | None]) -> str | None:
    """Of a file's lines' states (_holds), what it holds as sshd reads it: held where the first of the key's lines is
    the one asked, else declined where a copy commented out stands, else stale where another line of the key does."""
    keyed = [each for each in states if each in ("held", "stale")]
    if keyed and keyed[0] == "held":
        return "held"
    return "declined" if "declined" in states else keyed[0] if keyed else None


def _made(folder: int, base: str, data: bytes) -> dict[str, object]:
    """The file base made in folder, 0600, holding data alone; what to answer."""
    try:
        descriptor = os.open(base, WRITING, 0o600, dir_fd=folder)
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(descriptor, view) :]
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        os.fsync(folder)
    except OSError as error:
        return {"state": "failed", "error": errno.errorcode.get(error.errno or errno.EIO, "EIO")}
    return {"state": "added"}


def added(words: list[str], home: str, account: str, line: str, reader: bool = False) -> dict[str, object]:
    """line, a key's line as adding takes it, put on the account: held, or declined (its owner's no), where a file a
    word names holds a line of its key, or a copy commented out; else added at the end of the first word's file under a
    lock on its folder, a newline given its last line first (newline), the file 0600, ~/.ssh 0700 where missing; reader,
    held where sshd reads it first, else its key's other lines out, those no read job's line counted (narrowed, §16.10).
    The answer: the file and its state (absent where its folder is missing), refused and why, or failed and errno's."""
    blob = parsed(line)
    assert blob is not None
    printed, data, exact = fingerprint(blob[0]), line.encode("utf-8") + b"\n", line if reader else None
    stale = False
    for word in words:
        held = _found(word, home, account, printed, exact)
        if held == "declined" or (held == "held" and not stale):
            return {"file": word, "state": held}
        stale = stale or held == "stale"
    first = words[0]
    path = expanded(first, home, account, os.getuid())
    if path is not None and os.path.dirname(path) == os.path.join(home, ".ssh"):
        try:
            os.mkdir(os.path.dirname(path), 0o700)
        except FileExistsError:
            pass
        except OSError as error:
            return {"file": first, "state": "failed", "error": errno.errorcode.get(error.errno or errno.EIO, "EIO")}

    def put(folder: int, base: str) -> dict[str, object]:
        try:
            found = read(folder, base)
        except FileNotFoundError:
            return _made(folder, base, data)
        if isinstance(found, str):
            return {"state": "refused", "why": found}
        seen, now = found
        lines = lines_of(now)
        states = [_holds(each, printed, exact) for each in lines]
        first = _first(states)
        if first in ("held", "declined"):
            return {"state": first}
        texts = (each.decode("utf-8", "surrogateescape").rstrip("\r\n") for each in lines)
        stale = [text for text, state in zip(texts, states, strict=True) if state == "stale"]
        narrowed = sum(not _read_line(each, account, parsed(each)) for each in stale)
        now = b"".join(each for each, state in zip(lines, states, strict=True) if state != "stale")
        if seen.st_uid != os.getuid():
            return {"state": "refused", "why": NOT_THE_ACCOUNTS}
        if seen.st_nlink > 1:
            return {"state": "refused", "why": "hard-links"}
        ending = b"\n" if now and not now.endswith(b"\n") else b""
        adding = data if "held" not in states else b""
        given = {"newline": True} if ending and adding else {}
        given |= {"narrowed": narrowed} if narrowed else {}
        return _written(folder, base, seen, now + (ending if adding else b"") + adding) or {"state": "added", **given}

    return opened(first, home, account, put, hold=_locked)


def only(words: list[str], home: str, account: str, keep: str) -> dict[str, object]:
    """Every key line but those of the key of keep taken out of each file a word names (as removed), once a file of
    them holds a line of that key (held); unkept, nothing changed, where none does, so the account is never left
    with no key."""
    if not any(_found(word, home, account, keep) == "held" for word in words):
        return {"unkept": True}
    return {"files": [_taken_out(word, home, account, lambda printed: printed != keep) for word in words]}


def keeping(asked: object) -> tuple[str, list[str], str] | None:
    """What keylines-only was asked, held to its shape: the account, the files (one at least) and the one fingerprint
    to keep; None for anything else."""
    if not isinstance(asked, dict) or set(asked) != {"account", "files", "keep"}:
        return None
    account, keep = asked["account"], asked["keep"]
    words = _held(asked["files"], file_word, FILES_MOST)
    if not isinstance(account, str) or not ACCOUNT.fullmatch(account) or not words:
        return None
    return (account, words, keep) if isinstance(keep, str) and FINGERPRINT.fullmatch(keep) else None


def adding(asked: object) -> tuple[str, list[str], str] | None:
    """What keylines-add was asked, held to its shape: the account, the files (one at least) and the line, one key's
    with no options and the product's comment, or with person true a person's key with a comment of its own that is
    never the product's, every character printable or a tab, or with reader true the read job's line (_read_line);
    None for anything else."""
    shape, flags = {"account", "files", "line"}, ({"person"}, {"reader"}, set())
    if not isinstance(asked, dict) or not shape <= set(asked) or set(asked) - shape not in flags:
        return None
    account, line, person = asked["account"], asked["line"], asked.get("person", False)
    words = _held(asked["files"], file_word, FILES_MOST)
    if not isinstance(account, str) or not ACCOUNT.fullmatch(account) or not words or not isinstance(person, bool):
        return None
    if not isinstance(line, str) or len(line) > LINE_MOST or not line.replace("\t", " ").isprintable():
        return None
    key = parsed(line)
    if "reader" in asked:
        return (account, words, line) if asked["reader"] is True and _read_line(line, account, key) else None
    if key is None or key[1] or line != line.strip(" \t") or "person" in asked and not person:
        return None
    return (account, words, line) if bool(COMMENT.fullmatch(key[2])) is not person else None


def _read_line(line: str, account: str, key: tuple[bytes, bool, str] | None) -> bool:
    """Whether line is the read job's on account (card L84): restrict and the gate forced (READER), its text
    guest/reader.py's own (GATE, its digest with its one or two pins, PINS, taken out), with account and an absolute
    folder as its words, then one key and the product's comment, spaced as guest/reader.py writes it."""
    parts = line.split(" ")
    head, kind, data, comment = " ".join(parts[:-3]), *parts[-3:]
    found = READER.fullmatch(head) if len(parts) > 3 else None
    bare = parsed(f"{kind} {data}") if found is not None else None
    if found is None or bare is None or key is None or not key[1] or bare[0] != key[0]:
        return False
    gate, words = found.group(1), (found.group(2), found.group(3))
    if len(PINS.findall(gate)) != 1 or hashlib.sha256(PINS.sub("[]", gate).encode()).hexdigest() != GATE:
        return False
    return words[0] == account and ".." not in words[1].split("/") and bool(COMMENT.fullmatch(comment))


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
    return said_files(ran.stdout.decode("utf-8", "replace"))


def _held(given: object, holds: Callable[[str], object], most: int) -> list[str] | None:
    if not isinstance(given, list) or len(given) > most:
        return None
    return given if all(isinstance(each, str) and holds(each) for each in given) else None


def where(
    verb: str, asked: object
) -> tuple[str, str, list[str], frozenset[str], frozenset[str], dict[str, str] | None] | None:
    """What verb was asked, held to its shape: the account; files' sshd (a test's alone) and connection (held, None
    where none was given); list's and remove's files; remove's fingerprints to remove and to keep. None for anything
    else; remove's newline, where asked, one of its files."""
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
    if verb not in ("list", "remove") or set(asked) - {"newline"} != shape or ("newline" in asked and verb == "list"):
        return None
    words = _held(asked["files"], file_word, FILES_MOST)
    if "newline" in asked and (words is None or asked["newline"] not in words):
        return None
    remove = _held(asked.get("remove", []), FINGERPRINT.fullmatch, KEYS_MOST)
    keep = _held(asked.get("keep", []), FINGERPRINT.fullmatch, KEYS_MOST)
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
    """verb, connection, files, list, remove, add or only, run under DEADLINE with what it was asked (where, adding,
    keeping), home the account's own (HOME where None): its exit status, after its one line."""
    signal.signal(signal.SIGALRM, _late)
    signal.setitimer(signal.ITIMER_REAL, DEADLINE)
    if verb == "connection":
        if asked != {}:
            return _answered(BAD, {"error": "bad-request"})
        return _answered(DONE, connection(os.environ.get("SSH_CONNECTION")))
    if verb == "add":
        given = adding(asked)
        if given is None:
            return _answered(BAD, {"error": "bad-request"})
        reader = isinstance(asked, dict) and asked.get("reader") is True
        return _answered(DONE, added(given[1], home or os.path.expanduser("~"), given[0], given[2], reader))
    if verb == "only":
        kept = keeping(asked)
        if kept is None:
            return _answered(BAD, {"error": "bad-request"})
        return _answered(DONE, only(kept[1], home or os.path.expanduser("~"), kept[0], kept[2]))
    found = where(verb, asked)
    if found is None:
        return _answered(BAD, {"error": "bad-request"})
    account, sshd, words, remove, keep, given = found
    if verb == "files":
        return _answered(DONE, files(account, sshd, given))
    home = home or os.path.expanduser("~")
    if verb == "list":
        return _answered(DONE, {"files": [listed(word, home, account) for word in words]})
    newline = isinstance(asked, dict) and asked.get("newline")
    return _answered(DONE, {"files": [removed(word, home, account, remove, keep, word == newline) for word in words]})
