"""The reading half of the key lines' verbs (keylines.py), which aw status's probe carries too: a line of
authorized_keys read as sshd reads it, its key's fingerprint, the words of AuthorizedKeysFile in what sshd -T says and
each expanded as sshd expands it, and a file's key lines listed by their fingerprints, opened read-only and never
written (§16.10). Python 3.10.
"""

from __future__ import annotations

import base64
import binascii
import errno
import hashlib
import os
import re
import stat
import struct
from collections.abc import Callable, Mapping

MOST = 1 << 20
NAME_MOST = 1024
SSHD = "/usr/sbin/sshd"
SSHD_PATH = "/usr/sbin:/usr/bin:/sbin:/bin"
SSHD_SECONDS = 4.0
LOOPBACK = "127.0.0.1"
READING = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC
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
UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
COMMENT = re.compile(f"agent-warehouse:fleet=({UUID}):controller=({UUID})")
TOKENS = re.compile(r"%(.?)", re.S)
READER = re.compile(
    r'restrict,command="exec /usr/bin/python3 -I -B -c \'([^\'\n]{1,8192})\''
    r' ([a-z_][a-z0-9_-]{0,31}) (/[A-Za-z0-9._/-]{0,255})"'
)
PINS = re.compile(r'\[\\"[0-9a-f]{64}\\"(?:,\\"[0-9a-f]{64}\\")?\]')
GATE = "f83e51b0c15af78d7d07696a43fbe4ce9859f617d3567efe8e0d9b467ee74d28"

# §16.10
RSA_SHA2 = frozenset({"rsa-sha2-256", "rsa-sha2-512"})
_TYPE = r"(?:ssh|ecdsa|sk)-[!-~]+|rsa-sha2-(?:256|512)"
_DATA = r"AAAA[0-9A-Za-z+/]+={0,2}"
_OPTIONS = r'(?:\\"|\\(?!")|[^ \t"\n\\]|"(?:\\"|\\(?!")|[^"\n\\])*")+'
_BARE = re.compile(rf"(?P<type>{_TYPE})[ \t]+(?P<data>{_DATA})(?:[ \t]|\Z)")
_OPTIONED = re.compile(rf"{_OPTIONS}[ \t]+(?P<type>{_TYPE})[ \t]+(?P<data>{_DATA})(?:[ \t]|\Z)")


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


def read_line(line: str, account: str, key: tuple[bytes, bool, str] | None) -> bool:
    """Whether line is the read job's on account (card L84): restrict and the gate forced (READER), its text
    guest/reader.py's own (GATE, its digest with its one or two pins, PINS, taken out), with account and an absolute
    folder as its words, then one key and the product's comment, spaced as guest/reader.py writes it."""
    parts = line.split(" ")
    if len(parts) < 4:
        return False
    head, kind, data, comment = " ".join(parts[:-3]), *parts[-3:]
    found = READER.fullmatch(head)
    bare = parsed(f"{kind} {data}") if found is not None else None
    if found is None or bare is None or key is None or not key[1] or bare[0] != key[0]:
        return False
    gate, words = found.group(1), (found.group(2), found.group(3))
    if len(PINS.findall(gate)) != 1 or hashlib.sha256(PINS.sub("[]", gate).encode()).hexdigest() != GATE:
        return False
    return words[0] == account and ".." not in words[1].split("/") and bool(COMMENT.fullmatch(comment))


def fingerprint(blob: bytes) -> str:
    """A key's SHA256 fingerprint, as ssh-keygen -l prints it, from its blob."""
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode("ascii").rstrip("=")


def lines_of(data: bytes) -> list[bytes]:
    """data cut after each newline, as sshd reads its lines: every byte kept, the last without one where it has none."""
    parts = data.split(b"\n")
    cut = [part + b"\n" for part in parts[:-1]]
    return [*cut, parts[-1]] if parts[-1] else cut


def spec_for(account: str, given: Mapping[str, str] | None) -> str:
    """sshd -T -C's words for the account's sessions over the connection given, held; the loopback where none."""
    if given is None:
        return f"user={account},host={LOOPBACK},addr={LOOPBACK}"
    addr, laddr, lport = given["addr"], given["laddr"], given["lport"]
    return f"user={account},host={addr},addr={addr},laddr={laddr},lport={lport}"


def file_word(word: object) -> bool:
    """Whether word is one word of AuthorizedKeysFile as said_files gives one: printable, no blank, NAME_MOST at most;
    guest/keys.py's file_word, the engine's, is the same (tests/unit/test_aw_keylines.py)."""
    return isinstance(word, str) and 0 < len(word) <= NAME_MOST and word.isprintable() and " " not in word


def said_files(text: str) -> dict[str, object]:
    """AuthorizedKeysFile's words in what sshd -T printed: an empty list for none, and command true where it names an
    AuthorizedKeysCommand; an error where it names no AuthorizedKeysFile."""
    said: dict[str, list[str]] = {}
    for line in text.splitlines():
        name, _, value = line.partition(" ")
        said.setdefault(name.lower(), value.split())
    words = said.get("authorizedkeysfile")
    if words is None:
        return {"error": "sshd"}
    command = said.get("authorizedkeyscommand", ["none"]) not in (["none"], [])
    return {"files": [] if words == ["none"] else words, **({"command": True} if command else {})}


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


def read(folder: int, base: str) -> tuple[os.stat_result, bytes] | str:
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


def opened(
    word: str,
    home: str,
    account: str,
    then: Callable[[int, str], dict[str, object]],
    hold: Callable[[int], object] | None = None,
) -> dict[str, object]:
    """then(folder, name) for the file a word of AuthorizedKeysFile names, its links followed: its folder opened, and
    held by hold where given (keylines.py's lock); the answer for the word."""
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
        if hold is not None:
            hold(folder)
        return {"file": word, **then(folder, base)}
    except FileNotFoundError:
        return {"file": word, "state": "absent"}
    except OSError as error:
        return {"file": word, "state": "refused", "why": _why(error, "changed")}
    finally:
        os.close(folder)


def _keys(data: bytes, account: str) -> list[tuple[int, str, bool, str, bool] | None]:
    """Each line of data: its key's fingerprint, whether options stand before it, its comment and whether it is the
    read job's line on account (read_line); None for a line that holds no key."""
    found: list[tuple[int, str, bool, str, bool] | None] = []
    for number, line in enumerate(lines_of(data), 1):
        text = line.decode("utf-8", "surrogateescape")
        key = parsed(text)
        reads = key is not None and read_line(text.rstrip("\r\n"), account, key)
        found.append(None if key is None else (number, fingerprint(key[0]), key[1], key[2], reads))
    return found


def listed(word: str, home: str, account: str, reads: bool = False) -> dict[str, object]:
    """The file a word of AuthorizedKeysFile names: absent; refused, and why; or read, whether it is the account's
    own, and each key line by its number, fingerprint, options, the IDs its comment names in the product's form and,
    with reads (status's), whether it is the read job's line on account (read_line)."""

    def listing(folder: int, base: str) -> dict[str, object]:
        found = read(folder, base)
        if isinstance(found, str):
            return {"state": "refused", "why": found}
        seen, data = found
        lines = []
        for each in _keys(data, account):
            if each is not None:
                number, printed, options, comment, read_job = each
                named = COMMENT.fullmatch(comment)
                fleet, controller = named.groups() if named else (None, None)
                lines.append(
                    {
                        "line": number,
                        "fingerprint": printed,
                        "options": options,
                        "fleet": fleet,
                        "controller": controller,
                        **({"read": read_job} if reads else {}),
                    }
                )
        return {"state": "read", "account": seen.st_uid == os.getuid(), "lines": lines}

    return opened(word, home, account, listing)
