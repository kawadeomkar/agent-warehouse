"""What aw status reads inside a VM, every read at once, in one run, changing nothing (§7.7): sent with what it imports
and run by the machine's Python as root, a child that becomes the VM user making the user's reads while the parent
makes root's, each read a thread with a limit of its own; every program one of ALLOWED's reads, every file opened to
read. One JSON document a line: {"started": true}, then {"early": ...} while apt's simulation alone is left, the whole.
"""

from __future__ import annotations

import base64
import binascii
import errno
import hashlib
import json
import os
import pwd
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any, NoReturn, TextIO

from ansible.module_utils.agent_warehouse import (  # pyrefly: ignore[missing-import]
    folders,
    is_claude,
    own_processes,
    version_key,
)
from ansible.module_utils.git_checkouts import read as read_checkout  # pyrefly: ignore[missing-import]
from ansible.module_utils.keylines_read import (  # pyrefly: ignore[missing-import]
    SSHD,
    SSHD_SECONDS,
    said_files,
    spec_for,
)
from ansible.module_utils.keylines_read import listed as key_lines  # pyrefly: ignore[missing-import]

APT_GET = "/usr/bin/apt-get"
# §16.10
KEY_FILES = (".ssh/authorized_keys", ".ssh/authorized_keys2")
UNLISTED_MOST = 64
# §16.10
MARKER_MOST = 4096
MARKER_READING = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC
MARKER_OWNER = 0
MARKER_KINDS = {
    stat.S_IFLNK: "link",
    stat.S_IFIFO: "fifo",
    stat.S_IFDIR: "directory",
    stat.S_IFCHR: "char-device",
    stat.S_IFBLK: "block-device",
    stat.S_IFSOCK: "socket",
}
SAID_MOST = 512
INST = re.compile(r"^Inst (\S+) .*\(([^)]*)\)")
# §7.7
SECURE_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/snap/bin"
# §7.7
EDITOR = {"argv0_contains": "", "argv0_name_prefix": "", "argv1": "", "argv_has": ()}
NPM_PACKAGE = "/node_modules/@anthropic-ai/claude-code/"
UNIT_KEYS = ("LoadState", "ActiveState", "SubState", "NRestarts", "Result", "StateChangeTimestamp")
# §7.7
ALLOWED = (
    (APT_GET, "-s", "-q", "-o", "Debug::NoLocking=1", "dist-upgrade"),
    ("systemctl", "show", None, "-p", ",".join(UNIT_KEYS)),
    ("gh", "auth", "status", "--hostname", "github.com", "--json", "hosts"),
    ("gh", "auth", "token", "--hostname", "github.com"),
    ("dpkg-query", "--show", "--showformat=${db:Status-Status}", "tailscale"),
    ("tailscale", "status", "--json"),
    ("tailscale", "debug", "prefs"),
    ("cloud-init", "status", "--format", "json"),
    (SSHD, "-T", "-C", None),
)


class Commands:
    """What git_checkouts.py asks of AnsibleModule: run_command, and fail_json as an exception."""

    def run_command(
        self, args: list[str], environ_update: dict[str, str] | None = None, expand_user_and_vars: bool = False
    ) -> tuple[int, str, str]:
        done = subprocess.run(
            args,
            capture_output=True,
            text=True,
            errors="replace",
            env={**os.environ, **(environ_update or {})},
            check=False,
        )
        return done.returncode, done.stdout, done.stderr

    def fail_json(self, msg: str = "", **_: Any) -> NoReturn:
        raise RuntimeError(msg)


def run(argv: list[str], env: dict[str, str] | None = None, timeout: float = 20) -> dict[str, Any]:
    """A command's result: rc, stdout and stderr, a program that is not there rc 127, one that ran out of time -1."""
    try:
        done = subprocess.run(
            argv, capture_output=True, text=True, errors="replace", env=env, timeout=timeout, check=False
        )
    except FileNotFoundError as error:
        return {"rc": 127, "stdout": "", "stderr": str(error)}
    except subprocess.TimeoutExpired:
        return {"rc": -1, "stdout": "", "stderr": f"it took longer than {timeout} s"}
    return {"rc": done.returncode, "stdout": done.stdout.strip(), "stderr": done.stderr.strip()}


def _file(path: str) -> str | None:
    """A file's first 64 KiB as text, or None: gone, or unreadable."""
    try:
        with open(os.path.expanduser(path), "rb") as handle:
            return handle.read(1 << 16).decode("utf-8", "replace").strip()
    except OSError:
        return None


def _unadopted(reason: str) -> dict[str, str]:
    return {"state": "unreadable", "reason": reason}


def _marker_refusal(found: os.stat_result) -> str | None:
    """Why what stat found at the marker's name is no marker to read, in J5's words; None for a regular file of
    MARKER_OWNER's that it alone may write, at most MARKER_MOST bytes."""
    if not stat.S_ISREG(found.st_mode):
        return MARKER_KINDS.get(stat.S_IFMT(found.st_mode), "not-a-regular-file")
    if found.st_uid != MARKER_OWNER or found.st_mode & 0o022:
        return "not-root-only"
    return "too-big" if found.st_size > MARKER_MOST else None


def adopted(path: str) -> dict[str, str]:
    """J5's read of the adoption marker at path, as the account, in its answer's words (guest/helper/marker.py's read):
    absent; unreadable and why; or present, its bytes in base64. The name alone is looked at with lstat, then opened
    only as a regular file (MARKER_READING) and confirmed the same by fstat."""
    try:
        seen = os.lstat(path)
    except FileNotFoundError:
        return {"state": "absent"}
    except NotADirectoryError:
        return _unadopted("not-a-regular-file")
    except PermissionError:
        return _unadopted("permission")
    except OSError:
        return _unadopted("io-error")
    if why := _marker_refusal(seen):
        return _unadopted(why)
    try:
        descriptor = os.open(path, MARKER_READING)
    except PermissionError:
        return _unadopted("permission")
    except (FileNotFoundError, NotADirectoryError):
        return _unadopted("changed")
    except OSError as error:
        return _unadopted("changed" if error.errno in (errno.ELOOP, errno.ENXIO) else "io-error")
    try:
        now = os.fstat(descriptor)
        if (now.st_dev, now.st_ino) != (seen.st_dev, seen.st_ino):
            return _unadopted("changed")
        if why := _marker_refusal(now):
            return _unadopted(why)
        data = b""
        while len(data) <= MARKER_MOST and (more := os.read(descriptor, MARKER_MOST + 1 - len(data))):
            data += more
    except OSError:
        return _unadopted("io-error")
    finally:
        os.close(descriptor)
    if len(data) > MARKER_MOST:
        return _unadopted("too-big")
    return {"state": "present", "data": base64.b64encode(data).decode("ascii")}


def _exists(path: str) -> bool:
    """Whether a file is there, not following a link: a link to nothing is there."""
    return os.path.lexists(os.path.expanduser(path))


def _at_once(reads: dict[str, Callable[[], Any]], limit: float) -> dict[str, Any]:
    """{name: read} each in a thread of its own, joined for the limit: {name: its answer}, one that hung or failed as
    {"failed": true, "msg": why}. Daemon threads, so one that hangs leaves nothing to wait for at exit."""
    boxes: dict[str, dict[str, Any]] = {}
    started = time.monotonic()

    def work(read: Callable[[], Any], box: dict[str, Any]) -> None:
        try:
            box["value"] = read()
        except Exception as error:
            box["value"] = {"failed": True, "msg": str(error) or type(error).__name__}

    threads: list[tuple[str, threading.Thread]] = []
    for name, read in reads.items():
        boxes[name] = {}
        thread = threading.Thread(target=work, args=(read, boxes[name]), daemon=True)
        thread.start()
        threads.append((name, thread))
    for name, thread in threads:
        thread.join(max(0.1, limit - (time.monotonic() - started)))
        if thread.is_alive() or "value" not in boxes[name]:
            boxes[name]["value"] = {"failed": True, "msg": f"it took longer than {limit} s"}
    return {name: box["value"] for name, box in boxes.items()}


def _read(root: str, path: str) -> str:
    with open(os.path.join(root, path.lstrip("/")), encoding="utf-8", errors="replace") as handle:
        return handle.read()


def os_release(root: str) -> str:
    for name in ("etc/os-release", "usr/lib/os-release"):
        try:
            text = _read(root, name)
        except OSError:
            continue
        for line in text.splitlines():
            if line.startswith("PRETTY_NAME="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def kernels(root: str) -> dict[str, str]:
    running = _read(root, "proc/sys/kernel/osrelease").strip()
    try:
        names = os.listdir(os.path.join(root, "boot"))
    except OSError:
        names = list[str]()
    installed = [name[len("vmlinuz-") :] for name in names if name.startswith("vmlinuz-")]
    newest = max(installed, key=version_key) if installed else ""
    return {"kernel": running, "kernel_newest": newest}


def reboot(root: str) -> dict[str, Any]:
    required = os.path.exists(os.path.join(root, "run/reboot-required"))
    packages: list[str] = []
    try:
        for line in _read(root, "run/reboot-required.pkgs").splitlines():
            if line.strip() and line.strip() not in packages:
                packages.append(line.strip())
    except OSError:
        pass
    return {"reboot_required": required, "reboot_packages": packages}


def load_memory_uptime(root: str) -> dict[str, Any]:
    load = [float(value) for value in _read(root, "proc/loadavg").split()[:3]]
    memory: dict[str, int] = {}
    for line in _read(root, "proc/meminfo").splitlines():
        key, _, value = line.partition(":")
        if key in ("MemTotal", "MemAvailable"):
            memory["total" if key == "MemTotal" else "available"] = int(value.split()[0]) * 1024
    uptime = int(float(_read(root, "proc/uptime").split()[0]))
    return {"load": load, "memory": memory, "uptime": uptime}


def upgrades(timeout: float) -> dict[str, int]:
    """What `apt-get -s dist-upgrade` would install: a simulation, which takes no lock and changes nothing."""
    result = subprocess.run(
        [APT_GET, "-s", "-q", "-o", "Debug::NoLocking=1", "dist-upgrade"],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=timeout,
        env={"LC_ALL": "C", "PATH": "/usr/sbin:/usr/bin:/sbin:/bin"},
        check=False,
    )
    if result.returncode != 0:
        raise OSError(result.stderr.strip().splitlines()[-1] if result.stderr.strip() else f"exit {result.returncode}")
    found = [match.group(2) for match in map(INST.match, result.stdout.splitlines()) if match]
    return {"upgrades": len(found), "security": sum(1 for pocket in found if "-security" in pocket)}


def apt_key() -> str:
    """What the simulation's answer depends on, as a digest of names, sizes and times: dpkg's status, the package lists
    and apt's own configuration. Metadata only, a few milliseconds where the simulation takes seconds, so an answer
    known for this key need not be worked out again."""
    digest = hashlib.sha256()
    try:
        info = os.stat("/var/lib/dpkg/status")
        digest.update(f"dpkg {info.st_size} {info.st_mtime_ns}\n".encode())
    except OSError:
        digest.update(b"dpkg -\n")
    for top in ("/var/lib/apt/lists", "/etc/apt"):
        for folder, names, files in os.walk(top):
            names.sort()
            for name in sorted(files):
                path = os.path.join(folder, name)
                try:
                    info = os.lstat(path)
                except OSError:
                    continue
                digest.update(f"{path} {info.st_size} {info.st_mtime_ns}\n".encode())
    return digest.hexdigest()


def window(argv: list[str], match: dict[str, Any]) -> bool:
    """Whether argv is one of an editor's windows, as its entry of the editors says: every field given holds, and the
    program is named, since a match on the arguments alone would count any of the user's programs."""
    program = argv[0]
    return bool(match["argv0_contains"] or match["argv0_name_prefix"]) and (
        match["argv0_contains"] in program
        and os.path.basename(program).startswith(match["argv0_name_prefix"])
        and (not match["argv1"] or argv[1:2] == [match["argv1"]])
        and all(arg in argv for arg in match["argv_has"])
    )


def processes(root: str, editors: Sequence[dict[str, Any]] = ()) -> dict[str, Any]:
    """This user's claude processes, and each editor's windows as the editors know them, from /proc, by the editor's
    key in the editors list (claude_editors); editor_windows is every editor's together, and vscode_windows stays as
    1.0 has it."""
    claude = 0
    by = {match["key"]: 0 for match in editors}
    for _, argv, _ in own_processes(os.path.join(root, "proc")):
        if is_claude(argv):
            claude += 1
        else:
            key = next((match["key"] for match in editors if window(argv, match)), None)
            if key is not None:
                by[key] += 1
    return {
        "claude": claude,
        "vscode_windows": by.get("vscode", 0),
        "editor_windows": sum(by.values()),
        "editor_windows_by": by,
    }


def run_all(
    reads: dict[str, tuple[Callable[[], dict[str, Any]], float | None]], timeout: float
) -> tuple[dict[str, Any], dict[str, str]]:
    """{name: (read, its limit or None)}, each a thread of its own, joined for its own limit: what they found merged,
    and what each that hung or failed said."""
    results: dict[str, Any] = {}
    unread: dict[str, str] = {}
    threads: list[tuple[str, threading.Thread, dict[str, Any], float]] = []
    for name, (read, limit) in reads.items():
        box: dict[str, Any] = {}

        def work(read: Callable[[], dict[str, Any]] = read, box: dict[str, Any] = box) -> None:
            try:
                box["value"] = read()
            except Exception as error:
                box["error"] = str(error) or type(error).__name__

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        threads.append((name, thread, box, limit or timeout))
    for name, thread, box, limit in threads:
        thread.join(limit)
        if thread.is_alive():
            unread[name] = f"it took longer than {limit} s"
        elif "error" in box:
            unread[name] = box["error"]
        else:
            results.update(box["value"])
    return results, unread


def system(asked: dict[str, Any], with_upgrades: bool = True) -> dict[str, Any]:
    """The OS, the kernels, a reboot waiting, the load, memory and uptime, and the user's own processes; apt's upgrades
    with ``with_upgrades``."""
    root, timeout = asked.get("root", "/"), int(asked.get("timeout", 5))
    editors = [{**EDITOR, **one} for one in asked.get("editors") or []]
    reads: dict[str, tuple[Callable[[], dict[str, Any]], float | None]] = {
        "os": (lambda: {"os": os_release(root)}, None),
        "kernel": (lambda: kernels(root), None),
        "reboot": (lambda: reboot(root), None),
        "load": (lambda: load_memory_uptime(root), None),
        "processes": (lambda: processes(root, editors), None),
    }
    if with_upgrades and asked.get("upgrades", True):
        reads["upgrades"] = (lambda: upgrades(timeout * 4), timeout * 4 + 1)
    found: dict[str, Any] = {
        "os": "",
        "kernel": "",
        "kernel_newest": "",
        "reboot_required": False,
        "reboot_packages": [],
        "load": [],
        "memory": {},
        "uptime": 0,
        "upgrades": None,
        "security": None,
        "claude": 0,
        "vscode_windows": 0,
        "editor_windows": 0,
        "editor_windows_by": {},
    }
    results, unread = run_all(reads, timeout)
    return {**found, **results, "unread": unread}


def _unit(name: str) -> dict[str, str]:
    """systemd's word on a unit: the properties the report reads, those with a value; {} where systemctl failed."""
    said = run(["systemctl", "show", name, "-p", ",".join(UNIT_KEYS)])
    if said["rc"] != 0:
        return {}
    lines = (line.partition("=") for line in said["stdout"].splitlines())
    return {key: value for key, _, value in lines if key in UNIT_KEYS and value}


def npm_claude() -> str | None:
    """The version of the npm package a claude on the PATH is the bin of, None where none is: by its files, npm
    never run."""
    for folder in os.get_exec_path():
        root, package, _ = os.path.realpath(os.path.join(folder, "claude")).partition(NPM_PACKAGE)
        if package:
            try:
                return str(json.loads(_file(f"{root}{package}package.json") or "").get("version") or "")
            except (AttributeError, ValueError):
                return ""
    return None


def claude(asked: dict[str, Any], home: str) -> dict[str, Any]:
    """What Claude Code is on this VM: where the installer's link points, read and never followed into, or, asked for
    npm's, the version of its package; whether a login is stored, and Remote Control's two units."""
    binary = os.path.join(home, ".local/bin/claude")
    if asked.get("npm"):
        version = npm_claude()
        installed, target = version is not None, version or ""
    else:
        installed = _exists(binary)
        try:
            target = os.readlink(binary)
        except OSError:
            target = ""
    return {
        "installed": installed,
        "target": target,
        "login": _exists(os.path.join(home, ".claude/.credentials.json")),
        "service": _unit(f"{asked['unit']}.service"),
        "path": _unit(f"{asked['unit']}.path"),
    }


def github(asked: dict[str, Any], home: str, env: dict[str, str] | None) -> dict[str, Any]:
    """gh's login, as gh says it: never its token, only the kind of token it holds and whether the role's marker holds
    its digest."""
    if not shutil.which("gh", path=(env or os.environ).get("PATH")):
        return {"found": False}
    status = run(["gh", "auth", "status", "--hostname", "github.com", "--json", "hosts"], env=env)
    found: dict[str, Any] = {"found": True, "status": status, "kind": "", "marked": False}
    try:
        hosts = json.loads(status["stdout"]).get("hosts", {}) if status["rc"] == 0 else {}
    except (AttributeError, ValueError):
        hosts = dict[str, Any]()
    active = next(
        (one for one in hosts.get("github.com", []) if isinstance(one, dict) and one.get("active")), dict[str, Any]()
    )
    if active.get("state") == "success":
        said = run(["gh", "auth", "token", "--hostname", "github.com"], env=env)
        token = said["stdout"].strip() if said["rc"] == 0 else ""
        digest = _file(os.path.join(home, asked["marker"]))
        found["kind"] = (
            "pat" if token.startswith(("ghp_", "github_pat_")) else "oauth" if token.startswith("gho_") else "other"
        )
        found["marked"] = bool(token and digest and hashlib.sha256(token.encode()).hexdigest() == digest)
    return found


def work(asked: dict[str, Any], home: str) -> dict[str, Any]:
    """Every checkout directly in the projects directory, and what of its work is on no remote or not committed."""
    under = (str(asked.get("dir") or "") or f"{home.rstrip('/')}/projects").rstrip("/") or "/"
    commands = Commands()
    paths = [folder.path for folder in folders(under)]

    def one(path: str) -> dict[str, Any]:
        return read_checkout(commands, path, False, "", None, "", True)

    with ThreadPoolExecutor(max_workers=8) as pool:
        found = list(pool.map(one, paths))
    return {
        "checkouts": [
            item
            for item in found
            if item["git"] and os.path.realpath(item["toplevel"]) == os.path.realpath(item["path"])
        ]
    }


def cloud_init() -> dict[str, Any]:
    """cloud-init's own word on its last run, as JSON: read once, never waited on. Only the new engine's configure asks
    it, after its play waited for cloud-init."""
    return run(["cloud-init", "status", "--format", "json"])


# §7.7
KEY_TYPES = frozenset(
    (
        "ssh-ed25519",
        "ssh-rsa",
        "ecdsa-sha2-nistp256",
        "ecdsa-sha2-nistp384",
        "ecdsa-sha2-nistp521",
        "sk-ssh-ed25519@openssh.com",
        "sk-ecdsa-sha2-nistp256@openssh.com",
    )
)


def _split_outside_quotes(text: str, marks: str) -> list[str]:
    """text cut at each character of marks outside double quotes, a quote escaped by a backslash kept, as sshd reads an
    authorized_keys line's options."""
    parts: list[str] = []
    start, quoted, at = 0, False, 0
    while at < len(text):
        char = text[at]
        if char == "\\" and quoted and text[at + 1 : at + 2] == '"':
            at += 2
            continue
        if char == '"':
            quoted = not quoted
        elif char in marks and not quoted:
            parts.append(text[start:at])
            start = at + 1
        at += 1
    parts.append(text[start:])
    return parts


# §7.7
NEGATED = (
    "port-forwarding",
    "agent-forwarding",
    "x11-forwarding",
    "touch-required",
    "verify-required",
    "pty",
    "user-rc",
)
OPTIONS = frozenset(("restrict", "cert-authority", *NEGATED, *(f"no-{flag}" for flag in NEGATED)))
VALUED = frozenset(("command", "from", "expiry-time", "environment", "permitopen", "permitlisten", "tunnel"))


def _expired(spec: str) -> bool:
    """Whether an expiry-time option's time, YYYYMMDD[HHMM[SS]] in local time or UTC with a Z, has passed; one sshd
    cannot read counts as passed, since sshd refuses the line."""
    utc = spec.endswith(("Z", "z"))
    digits = spec[:-1] if utc else spec
    if not (digits.isascii() and digits.isdigit()) or len(digits) not in (8, 12, 14):
        return True
    now = time.strftime("%Y%m%d%H%M%S", time.gmtime() if utc else time.localtime())
    return now >= digits.ljust(14, "0")


def _key_of(line: str) -> tuple[str, str] | None:
    """The key, (type, base64), that sshd lets in by an authorized_keys line, or None: a blank line, a comment, a line
    of no key, a certificate authority's, one with principals or an option sshd does not read, or one whose
    expiry-time has passed."""
    text = line.strip()
    if not text or text.startswith("#"):
        return None
    options, rest = "", text.split()
    if rest[0] not in KEY_TYPES:
        options = _split_outside_quotes(text, " \t")[0]
        rest = text[len(options) :].split()
    if len(rest) < 2 or rest[0] not in KEY_TYPES:
        return None
    for option in _split_outside_quotes(options, ",") if options else ():
        name, valued, value = option.partition("=")
        name = name.strip().lower()
        if name in ("cert-authority", "principals") or (name not in VALUED if valued else name not in OPTIONS):
            return None
        if name == "expiry-time" and _expired(value.strip().strip('"')):
            return None
    return rest[0], rest[1]


def key_files(account: str, root: bool) -> dict[str, Any]:
    """The words of AuthorizedKeysFile sshd -T says for the account's sessions from the loopback, asked as whoever
    the probe is, since sshd tells root alone; where sshd did not answer, KEY_FILES, with defaults true, and, where
    root asked, sshd_said, why in whole words: sshd's last line, its reason, after any warning."""
    said = run([SSHD, "-T", "-C", spec_for(account, None)], timeout=SSHD_SECONDS)
    words = said_files(said["stdout"]).get("files") if said["rc"] == 0 else None
    if isinstance(words, list):
        return {"files": list(words)}
    lines = [line for line in said["stderr"].splitlines() if line.strip()]
    known = {0: "sshd -T named no file", -1: f"sshd -T took longer than {SSHD_SECONDS:g} s", 127: f"there is no {SSHD}"}
    why = known.get(said["rc"]) or (f"sshd -T said: {lines[-1][:SAID_MOST]}" if lines else "")
    why = why or f"sshd -T ended with exit {said['rc']} and said nothing"
    return {"files": list(KEY_FILES), "defaults": True, **({"sshd_said": why} if root else {})}


def _fingerprint(key: object) -> str | None:
    """The SHA256 fingerprint of a key given as "<type> <base64>", or None where its base64 is none."""
    words = str(key).split()
    try:
        blob = base64.b64decode(words[1], validate=True) if len(words) >= 2 else None
    except (binascii.Error, ValueError):
        return None
    return None if blob is None else "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


def authorized(asked: dict[str, Any], home: str) -> dict[str, Any]:
    """The keys of asked's list, "<type> <base64>" each, that no line of the user's authorized_keys lets in as sshd
    reads it (_key_of), by their SHA256 fingerprints, compared by type and base64 alone: a file that is not there holds
    none; and each key line of the files asked's sshd names (key_files') whose key neither the list nor asked's
    controllers (card J13a) hold, by file and fingerprint, UNLISTED_MOST at most, with how many more (unlisted_more),
    and defaults and sshd_said as key_files gives them where sshd did not answer. Only aw status asks it."""
    try:
        with open(os.path.join(home, ".ssh", "authorized_keys"), "rb") as handle:
            text = handle.read(1 << 20).decode("utf-8", "replace")
    except FileNotFoundError:
        text = ""
    # §7.7
    held = {key for key in (_key_of(line) for line in text.split("\n")) if key is not None}
    missing: list[str] = []
    named: set[str] = set()
    for key in asked.get("listed") or ():
        printed = _fingerprint(key)
        if printed is None:
            continue
        named.add(printed)
        if tuple(str(key).split()[:2]) not in held:
            missing.append(printed)
    named.update(printed for printed in map(_fingerprint, asked.get("controllers") or ()) if printed)
    account = pwd.getpwuid(os.getuid()).pw_name
    sshd = asked.get("sshd") or {"files": list(KEY_FILES), "defaults": True}
    unlisted: dict[tuple[str, str], None] = {}
    for word in sshd["files"]:
        found = key_lines(word, home, account)
        for line in found.get("lines", []) if found.get("state") == "read" else []:
            if line["fingerprint"] not in named:
                unlisted[(word, line["fingerprint"])] = None
    entries = [{"file": word, "fingerprint": printed} for word, printed in unlisted]
    more = len(entries) - UNLISTED_MOST
    return {
        "missing": missing,
        "unlisted": entries[:UNLISTED_MOST],
        **({"unlisted_more": more} if more > 0 else {}),
        **({"defaults": True} if sshd.get("defaults") else {}),
        **({"sshd_said": sshd["sshd_said"]} if "sshd_said" in sshd else {}),
    }


def user_reads(
    asked: dict[str, Any], home: str, early: Callable[[dict[str, Any]], None] | None = None
) -> dict[str, Any]:
    """The user's reads, each at once. Apt's simulation goes beside the rest: skipped where the package state's key is
    the one its answer is known for, and ``early`` told everything else as soon as only it is left."""
    env = None
    if os.environ.get("STATUS_PROBE_DROPPED"):
        env = {**os.environ, "PATH": f"{home}/.local/bin:{SECURE_PATH}"}
    asked_system: Any = asked.get("system")
    apart = bool(asked_system and asked_system.get("upgrades", True))
    reads: dict[str, Callable[[], Any]] = {}
    if asked_system:
        reads["system"] = lambda: system(asked_system, with_upgrades=not apart)
    if "claude" in asked:
        reads["claude"] = lambda: claude(asked["claude"], home)
    if "github" in asked:
        reads["github"] = lambda: github(asked["github"], home, env)
    if "work" in asked:
        reads["work"] = lambda: work(asked["work"], home)
    if "cloud_init" in asked:
        reads["cloud_init"] = cloud_init
    if "keys" in asked:
        reads["keys"] = lambda: authorized(asked["keys"], home)
    if "adopted" in asked:
        reads["adopted"] = lambda: adopted(str(asked["adopted"]))
    box: dict[str, Any] = {}
    simulation: threading.Thread | None = None
    key, known = "", False
    if apart:
        key = apt_key()
        hit = asked_system.get("known") or {}
        known = bool(hit.get("key") == key)
        if known:
            box["value"] = {"upgrades": hit.get("upgrades"), "security": hit.get("security")}
        else:
            limit = int(asked_system.get("timeout", 5)) * 4

            def simulate() -> None:
                try:
                    box["value"] = upgrades(limit)
                except Exception as error:
                    box["error"] = str(error) or type(error).__name__

            simulation = threading.Thread(target=simulate, daemon=True)
            simulation.start()
    found = _at_once(reads, int(asked.get("limit", 25)))
    read_system = found.get("system")
    if apart and isinstance(read_system, dict) and not read_system.get("failed"):
        if simulation is not None:
            if early:
                early({**found, "system": {**read_system, "upgrades_pending": True}})
            limit = int(asked_system.get("timeout", 5)) * 4 + 1
            simulation.join(limit)
            if simulation.is_alive():
                read_system["unread"]["upgrades"] = f"it took longer than {limit} s"
            elif "error" in box:
                read_system["unread"]["upgrades"] = box["error"]
        read_system.update(box.get("value") or {})
        read_system["upgrades_key"] = key
    return found


def tailscale(asked: dict[str, Any]) -> dict[str, Any]:
    """What is on the VM and whose, and, where the report says anything of it, its state: read once, never waited on.
    Root's: the role's markers are."""
    package = run(["dpkg-query", "--show", "--showformat=${db:Status-Status}", "tailscale"])["stdout"]
    found: dict[str, Any] = {
        "package": package,
        "foreign": any(_exists(path) for path in asked["foreign"]),
        "marker": _exists(asked["marker"]),
    }
    joined = _file(asked["joined"])
    found["joined"] = joined or ""
    if package == "installed" and (asked["wanted"] or found["marker"]):
        status = run(["tailscale", "status", "--json"])
        found["status"] = status
        try:
            backend = json.loads(status["stdout"]).get("BackendState") if status["rc"] == 0 else ""
        except (AttributeError, ValueError):
            backend = ""
        if backend == "Running":
            found["prefs"] = run(["tailscale", "debug", "prefs"])
    return found


def root_reads(asked: dict[str, Any]) -> dict[str, Any]:
    return _at_once(
        {"tailscale": lambda: tailscale(asked["tailscale"])} if "tailscale" in asked else {},
        int(asked.get("limit", 25)),
    )


def _line(stream: TextIO, value: object) -> None:
    stream.write(json.dumps(value) + "\n")
    stream.flush()


def _as_the_user(entry: pwd.struct_passwd, write_end: int, asked: dict[str, Any]) -> None:
    """In the child: become the VM user, make the user's reads, one line each to the parent, and end."""
    out = os.fdopen(write_end, "w")
    try:
        os.setgroups(os.getgrouplist(entry.pw_name, entry.pw_gid))
        os.setgid(entry.pw_gid)
        os.setuid(entry.pw_uid)
        os.environ.update(HOME=entry.pw_dir, USER=entry.pw_name, LOGNAME=entry.pw_name, STATUS_PROBE_DROPPED="1")
        try:
            os.chdir(entry.pw_dir)
        except OSError:
            pass
        _line(out, user_reads(asked, entry.pw_dir, early=lambda part: _line(out, {"early": part})))
    except Exception as error:
        _line(out, {"failed": True, "msg": str(error) or type(error).__name__})
    out.close()


def probe(asked: dict[str, Any], say: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    """Every read asked for, the user's as the user and root's as root, at once. ``say``, given, is handed the reads in
    the moment only apt's simulation is still running."""
    root = os.geteuid() == 0
    entry = pwd.getpwnam(asked["user"]) if root else None
    if "keys" in asked:
        account = entry.pw_name if entry is not None else pwd.getpwuid(os.getuid()).pw_name
        asked = {**asked, "keys": {**asked["keys"], "sshd": key_files(account, root)}}
    if entry is not None and entry.pw_uid != 0:
        read_end, write_end = os.pipe()
        pid = os.fork()
        if pid == 0:
            os.close(read_end)
            _as_the_user(entry, write_end, asked)
            os._exit(0)
        os.close(write_end)
        box: dict[str, Any] = {}
        thread = threading.Thread(target=lambda: box.update(root=root_reads(asked)), daemon=True)
        thread.start()
        user = {"failed": True, "msg": "the user's reads said nothing"}
        with os.fdopen(read_end) as lines:
            for text in lines:
                said = json.loads(text)
                if "early" in said:
                    thread.join()
                    if say:
                        say({"user": said["early"], "root": box.get("root", {})})
                else:
                    user = said
        os.waitpid(pid, 0)
        thread.join()
        return {"user": user, "root": box.get("root", {"failed": True, "msg": "root's reads did not end"})}
    home = entry.pw_dir if entry else os.path.expanduser("~")
    box = {}
    thread = threading.Thread(target=lambda: box.update(root=root_reads(asked)), daemon=True)
    thread.start()

    def early(part: dict[str, Any]) -> None:
        thread.join()
        if say:
            say({"user": part, "root": box.get("root", {})})

    user = user_reads(asked, home, early=early)
    thread.join()
    return {"user": user, "root": box.get("root", {"failed": True, "msg": "root's reads did not end"})}


def main(asked: dict[str, Any]) -> None:
    """The probe as the engine runs it: a JSON document a line on standard output."""
    _line(sys.stdout, {"started": True})
    _line(sys.stdout, probe(asked, say=lambda part: _line(sys.stdout, {"early": part})))
