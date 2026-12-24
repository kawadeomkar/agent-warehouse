"""The helper's verbs account-make, -keys, -end and -drop, as root: aw-auto of an adopted machine made (bootstrap-make:
aw-bootstrap alike, L20g; reader-make, -drop: a VM's aw-reader, L93), password field `*`, sudo rule checked by visudo;
its keys exact over every file sshd -T names; other keys' logins ended by audit session id, read back (sessions-end: the
caller's own of some keys, L96); removed whole, rule and keys first (L20d, X73; §16.10). Each prints one JSON line and
exits DONE, IN_THE_WAY, FAILED or BAD; LATE past DEADLINE. Python 3.10."""

from __future__ import annotations

import errno
import json
import os
import pwd
import re
import shutil
import signal
import stat
import sys
import time
from collections.abc import Callable, Iterable, Mapping
from typing import NamedTuple

from ansible.module_utils.keylines_read import (  # pyrefly: ignore[missing-import]
    SSHD,
    SSHD_PATH,
    SSHD_SECONDS,
    expanded,
    fingerprint,
    parsed,
    said_files,
    spec_for,
)

ACCOUNT = "aw-auto"
COMMENT = "agent-warehouse automation"
SUDOERS = "/etc/sudoers.d"
RULE = "90-aw-auto"
RULE_LINE = b"aw-auto ALL=(ALL:ALL) NOPASSWD: ALL\n"
PASSWORD = "*"
SHADOW = "/etc/shadow"
EXPIRES = 7
DAY = 86400
CLOSED = "1"
BOOTSTRAP_DAYS = 2
SWEPT = ("/tmp", "/var/tmp", "/dev/shm")
SESSIONS = ("sshd", "sshd-session", "sshd-auth")
DEADLINE = 40.0
SETTLE = 5.0
DONE, IN_THE_WAY, FAILED, BAD, LATE = 0, 4, 5, 6, 9
KEYS_MOST = 64
LOGINS_MOST = 8
LINE_MOST = 16384
LOG_MOST = 1 << 24
SECONDS = 15.0
OPENING = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
WRITING = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
FINGERPRINT = re.compile(r"SHA256:[A-Za-z0-9+/]{43}")
ACCEPTED = re.compile(r"Accepted publickey for (\S+) from (\S+) port ([0-9]{1,5}) ssh2: \S+ (SHA256:[A-Za-z0-9+/]{43})")
UNKEYED = re.compile(
    r"Accepted (?:password|keyboard-interactive(?:/[a-z]+)?) for (\S+) from (\S+) port ([0-9]{1,5}) ssh2"
)
SSHD_SERVICE = "sshd"
MAPPED = "::ffff:"
JOURNAL = "/run/systemd/journal"
JOURNALS = ("/usr/bin/journalctl", "/bin/journalctl")
AUTH_LOG = "/var/log/auth.log"
LOGGED = re.compile(r" (?:sshd|sshd-session)\[([0-9]+)\]: (.*)\Z")
Endpoint = tuple[str, str]
Connection = tuple[Endpoint, Endpoint]
Login = int | Connection | str
SYSTEMD = "/run/systemd/system"
LOGIND = "/run/systemd/sessions"
RUNTIME = "/run/user"
UNSET = 4294967295
USER = "user"
PTRACE = 19


class Named(NamedTuple):
    """An account make makes: its name, its passwd comment, its sudo rule's file under SUDOERS, and whether its rule is
    rule_line's (wide), else one its caller gives, the only grant sudo -l may list for it."""

    account: str
    comment: str
    rule: str
    wide: bool = True


AUTOMATION = Named(ACCOUNT, COMMENT, RULE)
BOOTSTRAP = Named("aw-bootstrap", "agent-warehouse bootstrap", "90-aw-bootstrap")
READER = Named("aw-reader", "agent-warehouse status reader", "90-aw-reader", wide=False)
# test: tests/unit/test_aw_made_vm_read.py::test_the_helper_s_reader_rule_and_line_are_guest_reader_s_word_for_word
PYTHON = "/usr/bin/python3"
INSTALLED = "/usr/local/lib/agent-warehouse/helper"
WORD = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
FOLDER = re.compile(r"/[A-Za-z0-9._/-]{0,255}")
KEY = re.compile(r"[a-z0-9@.-]{1,64} [A-Za-z0-9+/]{16,8192}={0,2}")
SHELL_CHECK = (
    '[ -z "${SSH_ORIGINAL_COMMAND+x}" ] || '
    '{ echo "aw-gate: refused: a command was given after the host" >&2; exit 3; }; '
)


def rule_line(named: Named) -> bytes:
    """named's sudo rule, root with no password: RULE_LINE for the automation account."""
    return f"{named.account} ALL=(ALL:ALL) NOPASSWD: ALL\n".encode("ascii")


def reader_words(asked: object) -> tuple[str, str, str] | None:
    """reader-make's {"key", "account", "folder"}: a public key's type and base64, and the held probe's two words, an
    account never root and an absolute folder of plain words; None for any other."""
    if not isinstance(asked, dict) or set(asked) != {"key", "account", "folder"}:
        return None
    key, account, folder = asked["key"], asked["account"], asked["folder"]
    if not all(isinstance(each, str) for each in (key, account, folder)) or not KEY.fullmatch(key):
        return None
    if not WORD.fullmatch(account) or account == "root" or not FOLDER.fullmatch(folder):
        return None
    return (key, account, folder) if ".." not in folder.split("/") else None


def reader_run(account: str, folder: str) -> str:
    """What the reader's rule lets it run as root: the installed helper's held probe of account and folder."""
    return f"{PYTHON} -I -B {INSTALLED} probe {account} {folder}"


def reader_rule(account: str, folder: str) -> bytes:
    """READER's sudo rule: reader_run alone, as root, with no password, in plain words."""
    return f"{READER.account} ALL=(root) NOPASSWD: {reader_run(account, folder)}\n".encode("ascii")


def reader_line(key: str, account: str, folder: str) -> str:
    """READER's one key line: restrict, a command after the host refused by its shell, then reader_run by sudo -n."""
    command = (SHELL_CHECK + f"exec /usr/bin/sudo -n {reader_run(account, folder)}").replace('"', '\\"')
    return f'restrict,command="{command}" {key}'


def granted(listed: bytes) -> list[str]:
    """The grants sudo -l -U lists, each line after "may run the following commands" in its words, spaces made one."""
    lines = listed.decode("utf-8", "replace").splitlines()
    at = next((n for n, line in enumerate(lines) if "may run the following commands" in line), None)
    return [] if at is None else [" ".join(line.split()) for line in lines[at + 1 :] if line.strip()]


class Stop(Exception):
    """The verb stops here with its status and its one line."""

    def __init__(self, status: int, line: Mapping[str, object]) -> None:
        super().__init__(status)
        self.status, self.line = status, dict(line)


def _named(error: OSError) -> str:
    return errno.errorcode.get(error.errno or errno.EIO, "EIO")


def _run(argv: Iterable[str], seconds: float = SECONDS) -> tuple[int, bytes]:
    """argv run with the fixed PATH and C's locale, no input: its status and its output, -1 where it did not run."""
    import subprocess

    try:
        ran = subprocess.run(
            list(argv),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=seconds,
            env={"PATH": SSHD_PATH, "LC_ALL": "C"},
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return -1, b""
    return ran.returncode, ran.stdout


def product_s(entry: object, named: Named = AUTOMATION) -> bool:
    """Whether a passwd entry is the account this product makes: its comment the product's, word for word."""
    return getattr(entry, "pw_gecos", None) == named.comment


def _entry(named: Named = AUTOMATION) -> pwd.struct_passwd | None:
    try:
        return pwd.getpwnam(named.account)
    except KeyError:
        return None


def _owned() -> pwd.struct_passwd:
    """The account's entry where it is the product's; Stop otherwise (absent, or not-the-product-s)."""
    entry = _entry()
    if entry is None:
        raise Stop(IN_THE_WAY, {"error": "absent"})
    if not product_s(entry):
        raise Stop(IN_THE_WAY, {"error": "not-the-product-s"})
    return entry


def password_field(text: str, account: str = ACCOUNT, at: int = 1) -> str | None:
    """The account's field at, its password field by default, in a shadow file's text ("" where the line is short);
    None where no line is the account's."""
    for line in text.splitlines():
        fields = line.split(":")
        if len(fields) > 1 and fields[0] == account:
            return fields[at] if len(fields) > at else ""
    return None


def held_keys(given: object) -> list[str] | None:
    """given where it is one to KEYS_MOST key lines, each one line sshd reads as a key's, every key once."""
    if not isinstance(given, list) or not 0 < len(given) <= KEYS_MOST:
        return None
    seen: set[str] = set()
    for line in given:
        if not isinstance(line, str) or len(line) > LINE_MOST or "\n" in line or "\r" in line or "\0" in line:
            return None
        found = parsed(line)
        if found is None or fingerprint(found[0]) in seen:
            return None
        seen.add(fingerprint(found[0]))
    return list(given)


def _folder(home: int, parts: list[str], uid: int, gid: int, make: bool) -> int | None:
    """The folder of parts under home, each opened with no link followed; made 0700 the account's where make and it is
    missing, None where not; the account's 0700 kept where make."""
    at = os.dup(home)
    try:
        for part in parts:
            at = _below(at, part, uid, gid, make)
        found, at = at, -1
        return found
    except FileNotFoundError:
        if make:
            raise
        return None
    finally:
        if at >= 0:
            os.close(at)


def _below(at: int, part: str, uid: int, gid: int, make: bool) -> int:
    """part in the folder at, opened with no link followed, at closed once it is; made 0700 the account's where make
    and it is missing, FileNotFoundError where not; the account's 0700 kept where make."""
    try:
        below = os.open(part, OPENING, dir_fd=at)
    except FileNotFoundError:
        if not make:
            raise
        os.mkdir(part, 0o700, dir_fd=at)
        below = os.open(part, OPENING, dir_fd=at)
    kept = not make
    try:
        if make:
            seen = os.fstat(below)
            if (seen.st_uid, seen.st_gid) != (uid, gid):
                os.fchown(below, uid, gid)
            if stat.S_IMODE(seen.st_mode) != 0o700:
                os.fchmod(below, 0o700)
        kept = True
    finally:
        if not kept:
            os.close(below)
    os.close(at)
    return below


def _replaced(folder: int, base: str, data: bytes, mode: int, owner: tuple[int, int]) -> bool:
    """base in folder made to hold data alone at mode and owner, through a temporary file renamed over it: whether it
    changed (False where it held them already)."""
    try:
        seen = os.stat(base, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        seen = None
    if seen is not None and stat.S_ISREG(seen.st_mode) and seen.st_nlink == 1:
        same = (stat.S_IMODE(seen.st_mode), seen.st_uid, seen.st_gid) == (mode, *owner)
        if same and seen.st_size == len(data) and _read(folder, base) == data:
            return False
    made, renamed = f".{base}.{os.getpid()}.{os.urandom(8).hex()}", False
    descriptor = os.open(made, WRITING, 0o600, dir_fd=folder)
    try:
        try:
            os.fchown(descriptor, *owner)
            os.fchmod(descriptor, mode)
            _write_all(descriptor, data)
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        os.rename(made, base, src_dir_fd=folder, dst_dir_fd=folder)
        renamed = True
        os.fsync(folder)
    finally:
        if not renamed:
            try:
                os.unlink(made, dir_fd=folder)
            except OSError:
                pass
    return True


def _write_all(descriptor: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[os.write(descriptor, view) :]


def _read_all(descriptor: int, most: int) -> bytes:
    """descriptor read to its end, or just past most bytes."""
    data = b""
    while len(data) <= most:
        chunk = os.read(descriptor, 65536)
        if not chunk:
            break
        data += chunk
    return data


def _read(folder: int, base: str) -> bytes | None:
    try:
        descriptor = os.open(base, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=folder)
    except OSError:
        return None
    try:
        return os.read(descriptor, LINE_MOST * KEYS_MOST + 1)
    finally:
        os.close(descriptor)


def key_files(entry: pwd.struct_passwd, sshd: str = SSHD) -> list[str]:
    """Each path sshd -T names for the account's keys, expanded as sshd expands them, once each in its order; Stop
    where sshd says none, an AuthorizedKeysCommand, a token it cannot expand, or nothing."""
    status, out = _run([sshd, "-T", "-C", spec_for(entry.pw_name, None)], SSHD_SECONDS)
    said = said_files(out.decode("utf-8", "replace")) if status == 0 else {"error": "sshd"}
    if "error" in said:
        raise Stop(FAILED, {"error": "sshd"})
    if said.get("command"):
        raise Stop(IN_THE_WAY, {"error": "command"})
    words = said.get("files")
    if not isinstance(words, list) or not words:
        raise Stop(IN_THE_WAY, {"error": "no-file"})
    paths: list[str] = []
    for word in words:
        path = expanded(str(word), entry.pw_dir, entry.pw_name, entry.pw_uid)
        if path is None:
            raise Stop(IN_THE_WAY, {"error": "token"})
        path = os.path.normpath(path)
        if path not in paths:
            paths.append(path)
    return paths


def _inside(path: str, home: str) -> list[str] | None:
    """path's parts below home where it lies in it, None where not."""
    home = os.path.normpath(home)
    if home == "/" or not path.startswith(home + "/"):
        return None
    parts = path[len(home) + 1 :].split("/")
    return parts if all(part not in ("", ".", "..") for part in parts) else None


def exact(entry: pwd.struct_passwd, keys: list[str], sshd: str = SSHD) -> dict[str, object]:
    """The account's keys made exactly keys: the first file sshd -T names holds them, 0600 in a 0700 folder, the
    account's; every other it names in the account's home removed; one outside it named and left (Stop where the
    first lies outside). What changed, removed and left, by their count."""
    paths = key_files(entry, sshd)
    first = _inside(paths[0], entry.pw_dir)
    if first is None:
        raise Stop(IN_THE_WAY, {"error": "first-outside-home"})
    owner = (entry.pw_uid, entry.pw_gid)
    data = "".join(f"{line}\n" for line in keys).encode("utf-8")
    home = os.open(entry.pw_dir, OPENING)
    removed = left = 0
    try:
        folder = _folder(home, first[:-1], *owner, make=True)
        assert folder is not None
        try:
            changed = _replaced(folder, first[-1], data, 0o600, owner)
        finally:
            os.close(folder)
        for path in paths[1:]:
            parts = _inside(path, entry.pw_dir)
            if parts is None:
                left += os.path.lexists(path)
                continue
            folder = _folder(home, parts[:-1], *owner, make=False)
            if folder is None:
                continue
            try:
                seen = os.stat(parts[-1], dir_fd=folder, follow_symlinks=False)
                if stat.S_ISDIR(seen.st_mode):
                    left += 1
                else:
                    os.unlink(parts[-1], dir_fd=folder)
                    removed += 1
            except FileNotFoundError:
                pass
            finally:
                os.close(folder)
    finally:
        os.close(home)
    return {"changed": changed, "removed": removed, "left": left}


def _rule(named: Named = AUTOMATION, given: bytes = b"") -> bool:
    """The account's sudo rule, given or its rule_line alone, 0440 root's, made through a temporary file visudo -cf
    passed: whether it changed. Stop where visudo refused it."""
    rule, line = named.rule, given or rule_line(named)
    folder = os.open(SUDOERS, OPENING)
    try:
        try:
            seen = os.stat(rule, dir_fd=folder, follow_symlinks=False)
        except FileNotFoundError:
            seen = None
        if seen is not None and stat.S_ISREG(seen.st_mode) and seen.st_nlink == 1:
            same = (stat.S_IMODE(seen.st_mode), seen.st_uid, seen.st_gid) == (0o440, 0, 0)
            if same and _read(folder, rule) == line:
                return False
        made, renamed = f".{rule}.{os.getpid()}.{os.urandom(8).hex()}", False
        descriptor = os.open(made, WRITING, 0o440, dir_fd=folder)
        try:
            try:
                os.fchown(descriptor, 0, 0)
                os.fchmod(descriptor, 0o440)
                os.write(descriptor, line)
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            status, _ = _run(["visudo", "-cf", f"{SUDOERS}/{made}"])
            if status != 0:
                raise Stop(FAILED, {"error": "visudo"})
            os.rename(made, rule, src_dir_fd=folder, dst_dir_fd=folder)
            renamed = True
            os.fsync(folder)
        finally:
            if not renamed:
                try:
                    os.unlink(made, dir_fd=folder)
                except OSError:
                    pass
        return True
    finally:
        os.close(folder)


def _shadow_field(at: int = 1, named: Named = AUTOMATION) -> str | None:
    descriptor = os.open(SHADOW, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        data = _read_all(descriptor, LOG_MOST)
    finally:
        os.close(descriptor)
    return password_field(data.decode("utf-8", "replace"), named.account, at)


def make(keys: list[str], sshd: str = SSHD, named: Named = AUTOMATION, rule: bytes = b"") -> dict[str, object]:
    """The account made where missing (useradd), refused where one of its name is not the product's; its password field
    `*`, no expiry (a drop that stopped sets one), but BOOTSTRAP's a day away, and refused where it passed (a hand-over
    closed it: card L20g), its sudo rule, rule or rule_line's (and sudo reading it), its keys exactly keys: what was
    made and changed. named the account, the automation account's by default."""
    account = named.account
    if bool(rule) == named.wide:
        raise Stop(BAD, {"error": "bad-request"})
    entry = _entry(named)
    made = entry is None
    if entry is not None and not product_s(entry, named):
        raise Stop(IN_THE_WAY, {"error": "not-the-product-s"})
    epoch_day = int(time.time() // DAY)
    closes = _shadow_field(EXPIRES, named) if entry is not None and named == BOOTSTRAP else None
    if closes and closes.isdigit() and int(closes) <= epoch_day:
        raise Stop(IN_THE_WAY, {"error": "closed" if closes == CLOSED else "expired"})
    if entry is None:
        status, _ = _run(
            ["useradd", "--create-home", "--user-group", "--shell", "/bin/bash", "--comment", named.comment, account]
        )
        entry = _entry(named)
        if status != 0 or entry is None:
            raise Stop(FAILED, {"error": "useradd"})
    changed = ["account"] if made else []
    if _shadow_field(1, named) != PASSWORD:
        status, _ = _run(["usermod", "--password", PASSWORD, account])
        if status != 0 or _shadow_field(1, named) != PASSWORD:
            raise Stop(FAILED, {"error": "password"})
        changed.append("password")
    expiry = str(epoch_day + BOOTSTRAP_DAYS) if named == BOOTSTRAP else ""
    if (_shadow_field(EXPIRES, named) or "") != expiry:
        status, _ = _run(["usermod", "--expiredate", expiry, account])
        if status != 0 or (_shadow_field(EXPIRES, named) or "") != expiry:
            raise Stop(FAILED, {"error": "expiry"})
        changed.append("expiry")
    if _rule(named, rule):
        changed.append("rule")
    status, out = _run(["sudo", "-n", "-l", "-U", account])
    run = rule.decode("ascii", "replace").partition(" NOPASSWD: ")[2].strip()
    read = granted(out) == [f"(root) NOPASSWD: {run}"] if rule else b"NOPASSWD: ALL" in out
    if status != 0 or not read:
        raise Stop(FAILED, {"error": "rule-unread"})
    keyed = exact(entry, keys, sshd)
    if keyed["changed"]:
        changed.append("keys")
    return {**keyed, "made": made, "changed": changed}


def _json(line: str) -> object:
    try:
        return json.loads(line)
    except ValueError:
        return None


def journal_lines(text: str) -> list[tuple[int, str]]:
    """Each (pid, message) of journalctl -o json's text whose trusted _UID is root's, odd lines left out."""
    found = []
    for line in text.splitlines():
        entry = _json(line)
        if not isinstance(entry, dict) or entry.get("_UID") != "0":
            continue
        pid, message = entry.get("_PID"), entry.get("MESSAGE")
        if isinstance(pid, str) and pid.isdigit() and isinstance(message, str):
            found.append((int(pid), message))
    return found


def auth_lines(text: str) -> list[tuple[int, str]]:
    """Each (pid, message) of AUTH_LOG's text that sshd's processes logged by their tag."""
    found = []
    for line in text.splitlines():
        hit = LOGGED.search(line)
        if hit is not None:
            found.append((int(hit.group(1)), hit.group(2)))
    return found


def accepted(message: str, account: str = ACCOUNT, unkeyed: bool = False) -> tuple[Endpoint, str] | None:
    """sshd's whole line of account's login: its peer and its key's fingerprint, "" for a password's or
    keyboard-interactive's where unkeyed (card L96); None for any other line."""
    hit = ACCEPTED.fullmatch(message.rstrip())
    if hit is not None and hit.group(1) == account:
        return (_address(hit.group(2)), hit.group(3)), hit.group(4)
    hit = UNKEYED.fullmatch(message.rstrip()) if unkeyed else None
    if hit is not None and hit.group(1) == account:
        return (_address(hit.group(2)), hit.group(3)), ""
    return None


def prints_of(
    lines: Iterable[tuple[int, str]],
    held: Mapping[Connection, set[int]],
    account: str = ACCOUNT,
    unkeyed: bool = False,
) -> dict[Connection, str]:
    """Each held connection's key, by (local, peer): the fingerprint of the latest whole line of account's login from
    its peer that one of its own sshd processes logged (accepted)."""
    found: dict[Connection, str] = {}
    for pid, message in lines:
        hit = accepted(message, account, unkeyed)
        if hit is None:
            continue
        for connection, pids in held.items():
            if connection[1] == hit[0] and pid in pids:
                found[connection] = hit[1]
    return found


def _address(text: str) -> str:
    text = text.partition("%")[0].strip("[]")
    return text[len(MAPPED) :] if text.startswith(MAPPED) and "." in text else text


def established(text: str) -> dict[Connection, set[int]]:
    """Each established TCP connection in ss -Htnp's text, by (local, peer), each an (address, port), to the pids of
    sshd's processes that hold it (none where ss shows none)."""
    found: dict[Connection, set[int]] = {}
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 5 or fields[0] != "ESTAB":
            continue
        connection = (_endpoint(fields[3]), _endpoint(fields[4]))
        pids = found.setdefault(connection, set())
        for name, pid in re.findall(r'\("([^"]*)",pid=([0-9]+)', " ".join(fields[5:])):
            if name in SESSIONS:
                pids.add(int(pid))
    return found


def _endpoint(text: str) -> Endpoint:
    host, _, port = text.rpartition(":")
    return _address(host), port


def _log(pids: set[int]) -> list[tuple[int, str]]:
    """The lines pids logged: this boot's journal's, as root, where journald runs, else the end of AUTH_LOG's; Stop
    where neither was read."""
    if os.path.isdir(JOURNAL):
        matches = ["_UID=0", *(f"_PID={pid}" for pid in sorted(pids))]
        for path in JOURNALS:
            if not os.path.exists(path):
                continue
            status, out = _run([path, "-b", "--no-pager", "-q", "-o", "json", *matches])
            if status == 0:
                return journal_lines(out[-LOG_MOST:].decode("utf-8", "replace"))
        raise Stop(FAILED, {"error": "log"})
    try:
        descriptor = os.open(AUTH_LOG, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        raise Stop(FAILED, {"error": "log"}) from None
    try:
        size = os.fstat(descriptor).st_size
        os.lseek(descriptor, max(0, size - LOG_MOST), os.SEEK_SET)
        data = _read_all(descriptor, LOG_MOST)
    finally:
        os.close(descriptor)
    return [(pid, line) for pid, line in auth_lines(data.decode("utf-8", "replace")) if pid in pids]


def _connections() -> dict[Connection, set[int]]:
    status, out = _run(["ss", "-Htnp"])
    if status != 0:
        raise Stop(FAILED, {"error": "ss"})
    return established(out.decode("utf-8", "replace"))


def ancestors(pid: int, proc: str = "/proc") -> set[int]:
    """pid and every process above it, read from proc's stat files."""
    found: set[int] = set()
    while pid > 0 and pid not in found:
        found.add(pid)
        try:
            with open(f"{proc}/{pid}/stat", "rb") as file:
                text = file.read(4096).decode("utf-8", "replace")
            pid = int(text.rpartition(")")[2].split()[1])
        except (OSError, ValueError, IndexError):
            break
    return found


def theirs(
    open_now: Mapping[Connection, set[int]],
    own: set[int],
    uid: int,
    uid_of: Callable[[int], int | None] | None = None,
) -> dict[Connection, set[int]]:
    """Of open_now's connections, the account's logins: an sshd process running as uid and its monitor, root's, hold
    each; none of the caller's, and no channel its child holds alone (a forward), which ends with its login."""
    of = uid_of or _uid_of
    return {
        connection: pids
        for connection, pids in open_now.items()
        if not pids & own and {of(pid) for pid in pids} >= {uid, 0}
    }


def leader_prints(
    lines: Iterable[tuple[int, str]], leaders: set[int], account: str = ACCOUNT, unkeyed: bool = False
) -> dict[int, str]:
    """Each leader's key: the fingerprint of the latest whole line of account's login that it logged (accepted)."""
    found: dict[int, str] = {}
    for pid, message in lines:
        hit = accepted(message, account, unkeyed)
        if hit is not None and pid in leaders:
            found[pid] = hit[1]
    return found


def logins_of(
    held: Mapping[Connection, set[int]],
    keys: Mapping[Connection, str],
    led: Iterable[tuple[Login, int]],
    leader_keys: Mapping[int, str],
    audits: Mapping[int, int],
) -> dict[Login, tuple[set[str | None], set[Connection]]]:
    """The account's logins, each by its audit session id (its connection where its sshd's carry none), to the keys of
    its connections and of its logind session's leader (None where untold), and its connections."""
    found: dict[Login, tuple[set[str | None], set[Connection]]] = {}
    for connection, pids in held.items():
        aids = {audits[pid] for pid in pids if pid in audits}
        login: Login = aids.pop() if len(aids) == 1 else connection
        told, links = found.get(login, (set(), set()))
        found[login] = (told | {keys.get(connection)}, links | {connection})
    for login, leader in led:
        told, links = found.get(login, (set(), set()))
        found[login] = (told | {leader_keys.get(leader)}, links)
    return found


def chosen(logins: Mapping[Login, set[str | None]], prints: frozenset[str], keeping: bool) -> set[Login]:
    """The logins to end by their keys: one prints names where not keeping, one it does not name where keeping. Stop,
    FAILED: unlogged where a key is untold; shared where one login holds keys to end and to keep (its id kept)."""
    unlogged = [login for login, told in logins.items() if None in told]
    if unlogged:
        raise Stop(FAILED, {"error": "unlogged", "left": len(unlogged)})
    ends = {login: {(key in prints) != keeping for key in told} for login, told in logins.items()}
    mixed = [login for login, each in ends.items() if len(each) > 1]
    if mixed:
        raise Stop(FAILED, {"error": "shared", "left": len(mixed)})
    return {login for login, each in ends.items() if True in each}


def audit_of(text: str) -> int | None:
    """A /proc/<pid>/sessionid's audit session id; None where it is unset or not one."""
    text = text.strip()
    return int(text) if text.isdigit() and int(text) != UNSET else None


def _audits(proc: str = "/proc") -> dict[int, int]:
    """Each pid of proc to its audit session id, those with none left out."""
    found = {}
    for name in filter(str.isdigit, os.listdir(proc)):
        try:
            with open(f"{proc}/{name}/sessionid", "rb") as file:
                aid = audit_of(file.read(32).decode("ascii", "replace"))
        except OSError:
            continue
        if aid is not None:
            found[int(name)] = aid
    return found


def session_fields(text: str, every: bool = False, service: str | None = None) -> tuple[int, int, str] | None:
    """A logind session file's (UID, LEADER, SCOPE) where its CLASS is user, or every is; None for another class (a
    user manager's is manager), for another SERVICE than service where it is given, or where UID or LEADER is not a
    number."""
    fields = {key: value for key, _, value in (line.partition("=") for line in text.splitlines())}
    uid, leader = fields.get("UID", ""), fields.get("LEADER", "")
    if (fields.get("CLASS") != USER and not every) or not (uid.isdigit() and leader.isdigit()):
        return None
    if service is not None and fields.get("SERVICE") != service:
        return None
    return int(uid), int(leader), fields.get("SCOPE", "")


def _logind(folder: str = LOGIND, every: bool = False, service: str | None = None) -> list[tuple[int, int, str]]:
    """Each logind session of the user class (of any, every; of service alone where given), closing ones too, whatever
    its name (a number or c<N>): (its UID, its LEADER, its SCOPE); its file alone read, never a FIFO beside it
    (<name>.ref), which would wait."""
    found = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return found
    for name in names:
        fields = _session_file(f"{folder}/{name}", every, service)
        if fields is not None:
            found.append(fields)
    return found


def _session_file(path: str, every: bool = False, service: str | None = None) -> tuple[int, int, str] | None:
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            return None
        return session_fields(_read_all(descriptor, 65536).decode("utf-8", "replace"), every, service)
    except OSError:
        return None
    finally:
        os.close(descriptor)


def scopes_of(text: str) -> set[str]:
    """A /proc/<pid>/cgroup text's units: the last part of each hierarchy's path (session-c1.scope)."""
    paths = (line.split(":", 2)[2] for line in text.splitlines() if line.count(":") >= 2)
    return {path.rstrip("/").rpartition("/")[2] for path in paths} - {""}


def _scoped(proc: str = "/proc") -> dict[int, set[str]]:
    """Each pid of proc to the units its cgroups name."""
    found = {}
    for name in filter(str.isdigit, os.listdir(proc)):
        try:
            with open(f"{proc}/{name}/cgroup", "rb") as file:
                text = file.read(8192).decode("utf-8", "replace")
        except OSError:
            continue
        found[int(name)] = scopes_of(text)
    return found


def _loginuids(proc: str = "/proc") -> dict[int, int]:
    """Each pid of proc to its loginuid, the uid pam_loginuid wrote at its login; those with none left out."""
    found = {}
    for name in filter(str.isdigit, os.listdir(proc)):
        try:
            with open(f"{proc}/{name}/loginuid", "rb") as file:
                uid = audit_of(file.read(32).decode("ascii", "replace"))
        except OSError:
            continue
        if uid is not None:
            found[int(name)] = uid
    return found


def sessions_of(
    sessions: Iterable[tuple[int, int, str]],
    scoped: Mapping[int, set[str]],
    audits: Mapping[int, int],
    loginuids: Mapping[int, int],
    uid: int,
) -> list[tuple[Login, int]]:
    """uid's logind sessions a process of no other loginuid is left in, to their leaders: each audit session id its
    scope's processes of loginuid uid carry (not another's login an sshd of it serves), else its scope's name."""
    found: list[tuple[Login, int]] = []
    for owner, leader, scope in sessions:
        members = {pid for pid, units in scoped.items() if scope and scope in units and loginuids.get(pid, uid) == uid}
        aids = sorted({audits[pid] for pid in members if pid in audits and loginuids.get(pid) == uid})
        if owner == uid and members:
            found += [(aid, leader) for aid in aids] or [(scope, leader)]
    return found


def capable(text: str) -> bool:
    """Whether a /proc/<pid>/status text's effective set holds CAP_SYS_PTRACE, which ss -p needs to name sshd's."""
    for line in text.splitlines():
        words = line.split()
        if words[:1] == ["CapEff:"] and len(words) == 2:
            try:
                return bool(int(words[1], 16) >> PTRACE & 1)
            except ValueError:
                return False
    return False


def _capable() -> bool:
    try:
        with open("/proc/self/status", "rb") as file:
            return capable(file.read(8192).decode("utf-8", "replace"))
    except OSError:
        return False


def _over_ssh(own: set[int]) -> bool:
    """Whether one of own is an sshd process: the caller came over ssh."""
    for pid in own:
        try:
            with open(f"/proc/{pid}/comm", "rb") as file:
                if file.read(64).decode("utf-8", "replace").strip() in SESSIONS:
                    return True
        except OSError:
            continue
    return False


def _signal(pid: int, number: int) -> None:
    try:
        os.kill(pid, number)
    except ProcessLookupError:
        pass


def end(prints: frozenset[str], keeping: bool) -> dict[str, object]:
    """The account's logins of the keys prints names (all but those where keeping) ended, never the caller's: each by
    its audit session id, from its connection's sshd (uid, (local, peer)) or its logind session's leader, closing too;
    its key by the line that sshd logged. Every process of each sent SIGTERM, then read back (_over). Stop, FAILED,
    where sshd's processes cannot be seen, a key or an id cannot be told, a login shares, or one stays."""
    return _end(prints, keeping, _owned().pw_uid, ACCOUNT)


def _caller(proc: str = "/proc") -> tuple[int, str]:
    """The caller's own account, its uid and name: its login's loginuid, which sudo keeps; Stop, FAILED (unowned),
    where its login carries none or no account has it."""
    try:
        with open(f"{proc}/self/loginuid", "rb") as file:
            uid = audit_of(file.read(32).decode("ascii", "replace"))
        if uid is not None:
            return uid, pwd.getpwuid(uid).pw_name
    except (OSError, KeyError):
        pass
    raise Stop(FAILED, {"error": "unowned"})


def sessions(prints: frozenset[str]) -> dict[str, object]:
    """The caller's own account's logins of the keys prints names ended as end ends aw-auto's (card L96): a login by a
    password or keyboard-interactive told as no key's, and a logind session of another service than sshd's (a
    console's, a desktop's) none to end; never another key's."""
    uid, account = _caller()
    return _end(prints, False, uid, account, unkeyed=True, service=SSHD_SERVICE)


def _end(
    prints: frozenset[str],
    keeping: bool,
    uid: int,
    account: str,
    unkeyed: bool = False,
    service: str | None = None,
) -> dict[str, object]:
    own = ancestors(os.getpid())
    open_now = _connections()
    if not _capable() or (_over_ssh(own) and not any(pids & own for pids in open_now.values())):
        raise Stop(FAILED, {"error": "unseen"})
    audits = _audits()
    held = theirs(open_now, own, uid)
    logind = _logind(service=service)
    opened = sessions_of(logind, _scoped(), audits, _loginuids(), uid)
    led = [(login, leader) for login, leader in opened if leader not in own]
    leaders = {leader for _, leader in led}
    lines = _log({pid for pids in held.values() for pid in pids} | leaders) if held or led else []
    keys = prints_of(lines, held, account, unkeyed)
    found = logins_of(held, keys, led, leader_prints(lines, leaders, account, unkeyed), audits)
    scopes = {leader: scope for _, leader, scope in logind}
    untold = sorted(said_login(login, links, led, scopes) for login, (told, links) in found.items() if None in told)
    if untold:
        raise Stop(FAILED, {"error": "unlogged", "left": len(untold), "logins": untold[:LOGINS_MOST]})
    named = chosen({login: told for login, (told, _) in found.items()}, prints, keeping)
    bare = [login for login in named if not isinstance(login, int)]
    if bare:
        raise Stop(FAILED, {"error": "unaudited", "left": len(bare)})
    links = {login: found[login][1] for login in named if isinstance(login, int)}
    shared = [aid for aid in links if _shares(aid, links, audits, open_now, own, uid)]
    if shared:
        raise Stop(FAILED, {"error": "shared", "left": len(shared)})
    for pid in sorted({pid for pid, aid in audits.items() if aid in links} - own - {1}):
        _signal(pid, signal.SIGTERM)
    return _over(links, own, uid)


def said_login(
    login: Login, links: Iterable[Connection], led: Iterable[tuple[Login, int]], scopes: Mapping[int, str]
) -> str:
    """A login named for the person: its first connection's peer (address port N), else its logind session's scope,
    else its audit session id."""
    peers = [f"{peer[0]} port {peer[1]}" for _, peer in sorted(links)]
    named = [scopes.get(leader, "") for each, leader in led if each == login]
    if isinstance(login, str):
        named.append(login)
    return next(iter([*peers, *filter(None, named)]), f"audit session {login}")


def _shares(
    aid: int,
    links: Mapping[int, set[Connection]],
    audits: Mapping[int, int],
    open_now: Mapping[Connection, set[int]],
    own: set[int],
    uid: int,
) -> bool:
    """Whether the login aid shares its processes: one is the caller's, one's real uid is neither uid nor root's, or
    one, root's, an sshd, holds a connection not ended (another's login it serves, which kept its id)."""
    pids = {pid for pid, each in audits.items() if each == aid}
    ending = {connection for each in links.values() for connection in each}
    serving = [held & pids for connection, held in open_now.items() if connection not in ending]
    others = {_uid_of(pid) for pid in pids} - {uid, 0, None}
    return bool(pids & own or others) or any(_uid_of(pid) == 0 for each in serving for pid in each)


def _over(links: Mapping[int, set[Connection]], own: set[int], uid: int) -> dict[str, object]:
    """Each ended login read again until its connections are closed and no process carries its id; past half of
    SETTLE what stays is sent SIGKILL, unless a login now shares (Stop, FAILED: shared), and past SETTLE, once that is
    sent, Stop, FAILED (left)."""
    start, killed = time.monotonic(), False
    while True:
        open_now, audits = _connections(), _audits()
        staying = {pid for pid, aid in audits.items() if aid in links} - own - {1}
        alive = {audits[pid] for pid in staying}
        left = [aid for aid in links if aid in alive or links[aid] & open_now.keys()]
        if not left:
            return {"ended": len(links)}
        waited = time.monotonic() - start
        if waited > SETTLE and killed:
            raise Stop(FAILED, {"error": "left", "left": len(left), "ended": len(links) - len(left)})
        if waited > SETTLE / 2:
            shared = [aid for aid in left if _shares(aid, links, audits, open_now, own, uid)]
            if shared:
                raise Stop(FAILED, {"error": "shared", "left": len(shared)})
            for pid in sorted(staying):
                _signal(pid, signal.SIGKILL)
            killed = True
        time.sleep(0.1)


def processes(uid: int, proc: str = "/proc") -> list[int]:
    """The pids of proc whose real, effective, saved or file-system uid is uid."""
    found = []
    for name in os.listdir(proc):
        if not name.isdigit():
            continue
        try:
            with open(f"{proc}/{name}/status", "rb") as file:
                text = file.read(8192).decode("utf-8", "replace")
        except OSError:
            continue
        for line in text.splitlines():
            if line.startswith("Uid:"):
                if str(uid) in line.split()[1:]:
                    found.append(int(name))
                break
    return found


def owned_files(top: str, uid: int, gid: int) -> list[str]:
    """Each path under top, on top's own file system, whose owner is uid or whose group is gid, a folder's below it
    left out; no link followed."""
    found: list[str] = []
    try:
        device = os.lstat(top).st_dev
    except OSError:
        return found
    folders = [top]
    while folders:
        folder = folders.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for each in entries:
            try:
                seen = each.stat(follow_symlinks=False)
            except OSError:
                continue
            if seen.st_uid == uid or seen.st_gid == gid:
                found.append(each.path)
            elif stat.S_ISDIR(seen.st_mode) and seen.st_dev == device:
                folders.append(each.path)
    return sorted(found)


def swept(paths: list[str]) -> None:
    for path in paths:
        try:
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path)
            else:
                os.unlink(path)
        except FileNotFoundError:
            pass
        except OSError:
            pass


def _audit_ids(uid: int) -> set[int]:
    """The audit session ids of uid's logins, a closing logind session's too: each one a process of loginuid uid
    carries; never the caller's own, nor another's login that holds a process of uid's (sudo -u, su -)."""
    audits, loginuids = _audits(), _loginuids()
    found = {aid for pid, aid in audits.items() if loginuids.get(pid) == uid}
    return found - {audits[pid] for pid in ancestors(os.getpid()) if pid in audits}


def _theirs(pid: int, loginuids: Mapping[int, int], uid: int) -> bool:
    """Whether pid is of a login of uid's: its loginuid uid and its real uid uid's or root's (sudo), never another's
    through an sshd without PAM."""
    return loginuids.get(pid) == uid and _uid_of(pid) in (uid, 0)


def foreign(scopes: set[str], scoped: Mapping[int, set[str]], mine: set[int]) -> bool:
    """Whether one of scopes holds a process not in mine, the account's: another's login an sshd of the account's
    serves, which stopping the scope would end."""
    return any(units & scopes and pid not in mine for pid, units in scoped.items())


def _logged_out(uid: int, named: Named = AUTOMATION) -> None:
    """uid's logind sessions stopped (terminate-user named.account, uid's) where their scopes hold its processes
    alone; else its user manager stopped and its runtime folder unmounted and removed (stopping user-runtime-dir@
    would stop every scope of it, systemd 259's requiring it), its logins left to _ended, another's in their scopes
    whole."""
    scopes = {scope for owner, _, scope in _logind(every=True) if owner == uid and scope}
    loginuids = _loginuids()
    mine = set(processes(uid)) | {pid for pid in loginuids if _theirs(pid, loginuids, uid)}
    if not foreign(scopes, _scoped(), mine):
        _run(["loginctl", "terminate-user", named.account])
        return
    _run(["systemctl", "stop", f"user@{uid}.service"])
    _run(["umount", "--lazy", f"{RUNTIME}/{uid}"])
    swept([f"{RUNTIME}/{uid}"])


def _ended(uid: int, aids: set[int]) -> bool:
    """Every process of uid, and of its logins (aids) whose loginuid is uid and real uid uid's or root's (sudo), sent
    SIGKILL until none is left or SETTLE has passed: whether none is."""
    until, own = time.monotonic() + SETTLE, ancestors(os.getpid())
    while True:
        audits, loginuids = _audits(), _loginuids()
        theirs_now = {pid for pid, aid in audits.items() if aid in aids and _theirs(pid, loginuids, uid)}
        left = sorted(set(processes(uid)) | (theirs_now - own - {1}))
        if not left:
            return True
        if time.monotonic() > until:
            return False
        for pid in left:
            _signal(pid, signal.SIGKILL)
        time.sleep(0.1)


def drop(named: Named = AUTOMATION) -> dict[str, object]:
    """The account removed whole, never from its own session: its rule removed, itself expired and its keys emptied
    first, then its sessions (_logged_out) and processes ended, its logins' root ones too, every file of its uid or
    group in SWEPT swept, userdel --remove; then read back. Absent: its rule alone. named the automation account's."""
    entry = _entry(named)
    if entry is None:
        _unruled(named)
        return {"dropped": False}
    if not product_s(entry, named):
        raise Stop(IN_THE_WAY, {"error": "not-the-product-s"})
    uid, gid, home = entry.pw_uid, entry.pw_gid, entry.pw_dir
    if any(_uid_of(pid) == uid for pid in ancestors(os.getpid())):
        raise Stop(IN_THE_WAY, {"error": "own-session"})
    _unruled(named)
    status, _ = _run(["usermod", "--expiredate", "1", named.account])
    if status != 0:
        raise Stop(FAILED, {"error": "expire"})
    _emptied(entry)
    aids = _audit_ids(uid)
    if os.path.isdir(SYSTEMD):
        _logged_out(uid, named)
    if not _ended(uid, aids):
        raise Stop(FAILED, {"error": "processes", "left": len(processes(uid))})
    found = [path for top in SWEPT for path in owned_files(top, uid, gid)]
    swept(found)
    status, _ = _run(["userdel", "--remove", named.account], 30.0)
    if status not in (0, 12) and processes(uid):
        raise Stop(FAILED, {"error": "processes", "left": len(processes(uid))})
    if status not in (0, 12):
        raise Stop(FAILED, {"error": "userdel"})
    left = []
    if _entry(named) is not None:
        left.append("account")
    if _group_of(gid, named):
        left.append("group")
    if os.path.lexists(home):
        left.append("home")
    if os.path.lexists(f"{SUDOERS}/{named.rule}"):
        left.append("rule")
    if processes(uid):
        left.append("processes")
    if any(owned_files(top, uid, gid) for top in SWEPT):
        left.append("files")
    if left:
        raise Stop(FAILED, {"error": "left", "kinds": left})
    return {"dropped": True, "swept": len(found)}


def _emptied(entry: pwd.struct_passwd) -> None:
    """The account's keys made none where sshd -T names their files; the expiry already shuts every key out."""
    try:
        exact(entry, [])
    except (Stop, OSError):
        pass


def _group_of(gid: int, named: Named = AUTOMATION) -> bool:
    import grp

    try:
        return grp.getgrgid(gid).gr_name == named.account
    except KeyError:
        return False


def _uid_of(pid: int) -> int | None:
    try:
        with open(f"/proc/{pid}/status", "rb") as file:
            text = file.read(8192).decode("utf-8", "replace")
    except OSError:
        return None
    return _real_uid(text)


def _real_uid(text: str) -> int | None:
    for line in text.splitlines():
        words = line.split()
        if words[:1] == ["Uid:"] and len(words) > 1 and words[1].isdigit():
            return int(words[1])
    return None


def _unruled(named: Named = AUTOMATION) -> None:
    try:
        os.unlink(f"{SUDOERS}/{named.rule}")
    except FileNotFoundError:
        pass


def _prints(given: object) -> frozenset[str] | None:
    if not isinstance(given, list) or len(given) > KEYS_MOST:
        return None
    if not all(isinstance(each, str) and FINGERPRINT.fullmatch(each) for each in given):
        return None
    return frozenset(given)


def _late(signum: int, frame: object) -> None:
    os._exit(LATE)


def _answered(status: int, line: Mapping[str, object]) -> int:
    sys.stdout.write(json.dumps(line, sort_keys=True) + "\n")
    sys.stdout.flush()
    return status


def main(verb: str, asked: object) -> int:
    """verb, make, bootstrap (make of BOOTSTRAP), reader (make of READER), keys, end, drop, reader-drop (drop of
    READER) or sessions, run as root under DEADLINE with what it was asked: make's, bootstrap's and keys' {"keys":
    [lines]}, reader's reader_words', end's {"keep": [fingerprints]} or {"end": [...]}, the drops' {}, sessions'
    {"keys": [fingerprints]}: its exit status, after its one line."""
    signal.signal(signal.SIGALRM, _late)
    signal.setitimer(signal.ITIMER_REAL, DEADLINE)
    if not isinstance(asked, dict):
        return _answered(BAD, {"error": "bad-request"})
    if os.geteuid() != 0:
        return _answered(BAD, {"error": "not-root"})
    try:
        if verb in ("make", "bootstrap", "keys"):
            keys = held_keys(asked.get("keys")) if set(asked) == {"keys"} else None
            if keys is None:
                return _answered(BAD, {"error": "bad-request"})
            if verb == "keys":
                return _answered(DONE, exact(_owned(), keys))
            return _answered(DONE, make(keys, named=BOOTSTRAP if verb == "bootstrap" else AUTOMATION))
        if verb == "reader":
            words = reader_words(asked)
            if words is None:
                return _answered(BAD, {"error": "bad-request"})
            line, rule = reader_line(*words), reader_rule(*words[1:])
            return _answered(DONE, make([line], named=READER, rule=rule))
        if verb == "end" and len(asked) == 1 and set(asked) <= {"keep", "end"}:
            prints = _prints(next(iter(asked.values())))
            if prints is None:
                return _answered(BAD, {"error": "bad-request"})
            return _answered(DONE, end(prints, "keep" in asked))
        if verb in ("drop", "reader-drop") and asked == {}:
            return _answered(DONE, drop(READER if verb == "reader-drop" else AUTOMATION))
        prints = _prints(asked.get("keys")) if verb == "sessions" and set(asked) == {"keys"} else None
        if prints:
            return _answered(DONE, sessions(prints))
    except Stop as stop:
        return _answered(stop.status, stop.line)
    except OSError as error:
        return _answered(FAILED, {"error": _named(error)})
    return _answered(BAD, {"error": "bad-request"})
