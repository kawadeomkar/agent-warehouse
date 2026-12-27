"""The updater (cards L15 to L18j, §16.11): handed over, each start closes the bootstrap account first (closed); a JSON
line on names.UPDATER_SOCKET's connection asks root to update, reboot, restart the service, report, or write sshd's key
files, and one answers; PATCH patches the release's Python, FIRST installs control's first release. Run as `python3 -I
-S` by the distribution's Python, it imports the standard library alone and reads names.py by its path; for the key
files, their check by its path, from the tree above it."""

from __future__ import annotations

import contextlib
import dataclasses
import fcntl
import hashlib
import importlib.util
import io
import json
import os
import pwd
import re
import shutil
import socket
import stat
import struct
import sys
import time
import tomllib
import zipfile
from collections.abc import Callable, Generator, Mapping
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

CONTROL = Path(__file__).resolve().parent.parent
NO_CACHE = f"{os.devnull}/pycache"


def _read(path: Path, name: str) -> ModuleType:
    """The module at path, read by its path as no package's module from source alone, with what it imports: no
    bytecode read or written (sys.pycache_prefix at NO_CACHE, which cannot exist), sys.path and both settings put
    back."""
    held = (list(sys.path), sys.dont_write_bytecode, sys.pycache_prefix)
    sys.dont_write_bytecode, sys.pycache_prefix = True, NO_CACHE
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            raise ImportError(f"{path} is no module")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path[:], sys.dont_write_bytecode, sys.pycache_prefix = held
    return module


names = _read(CONTROL / "names.py", "updater_names")
if TYPE_CHECKING:
    from claude_vm.control import names

RELEASE = re.compile(r"v?[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}(-[0-9a-z]+(\.[0-9a-z]+)*)?\Z")
KEYS = "keyfiles"
REQUESTS = ("update", "reboot", "restart", "report", KEYS)
TAKES = {"update": ("version", "wait"), "reboot": ("wait",), "restart": ("wait",), "report": (), KEYS: ("files",)}
LINE = 4096
KEYS_LINE = 1 << 20
KEY_FILES = {names.JUMP_AUTHORIZED_KEYS: names.JUMP, names.AUTHORIZED_KEYS: names.BRIDGE}
KEY_MODE = 0o640
CHECK = CONTROL / "service/keyfiles.py"
CHECK_IN_TREE = Path("claude_vm/control/service/keyfiles.py")
CHECK_IMPORTS = ("claude_vm/__init__.py", "claude_vm/control/__init__.py", "claude_vm/control/names.py")
LOCK = ".updater.lock"
RECORD = "release.json"
ENVIRONMENT = ".venv"
LIB_PATH = "claude_vm.pth"
SYSTEM_UNITS = "/etc/systemd/system"
INSTALLED = 0o644
TREE_FILE = re.compile(r"claude_vm(/[a-z0-9_]+)+\.py\Z")
SYSTEMD = re.compile(r"systemd ([0-9]{1,9})\b")
UV = ".uv"
UV_LOCK = ".lock"
PYTHON = "3.14"
GROUP = "control"
PENDING = ".switching"
LISTING = ("list-units", "--all", "--type=service", "--plain", "--no-legend")
SETTLED = ("inactive", "failed")
# §16.11
JOB_TYPES = ("start", "verify-active", "stop", "reload", "reload-or-start", "restart", "try-restart", "try-reload")
REBOOT_REQUIRED = "/run/reboot-required"
PATH = "/usr/sbin:/usr/bin:/sbin:/bin"
ENV = {
    "PATH": PATH,
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "LC_ALL": "C.UTF-8",
    "UV_PYTHON_INSTALL_BIN": "0",
}
PATCH = "patch"
PATCH_TAG = re.compile(r"python-[0-9]{8}\Z")
DOWNLOADS = "python-downloads.json"
DOWNLOADS_MOST = 1 << 20
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
NO_FIREWALL = "none"
HELD_BACK = "NEEDRESTART-SVC:"
REFUSING = "/usr/bin/false"
SSH_ARMOUR = b"-----BEGIN SSH SIGNATURE-----"
ARMOUR = b"-----BEGIN "
SCHEMES = ("https",)
STEP = 60.0
SYNC = 1800.0
FETCH = 300.0
MOST = 1 << 28
WAIT = 3600.0
POLL = 5.0
SAID = 600
CHUNK = 1 << 20
CREDENTIALS = "3i"
READS = (
    "import json, sys\nsys.path.insert(0, sys.argv[1])\nfrom claude_vm.control.service import store\n"
    "print(json.dumps({'store': str(store.PATH), 'format': len(store.MIGRATIONS)}))"
)
LOADED = ("show", "--property=NeedDaemonReload", "--value")
STARTED = ("--timestamp=unix", "--property=ActiveState", "--property=ExecMainStartTimestamp")
PLANS = (
    "import json, sys, sysconfig\nsys.path.insert(0, sys.argv[1])\nfrom claude_vm.control import install\n"
    "whole = install.plan(sys.argv[2], systemd=int(sys.argv[4]), run=sys.argv[5], **json.loads(sys.argv[3]))\n"
    "print(json.dumps({'whole': whole, 'purelib': sysconfig.get_path('purelib')}))"
)
APPLIED = ("units", "tree", "restarted")
RUN = "/run"
FIRST = "first"
GIT = "git"
APT = "apt-get"
APT_LOCK = 600.0
FIRST_TAKES = ("version", "repository", "signers", "name", "agents", "address")
OWN = "own"
TAILNET = "tailscale0"
TAILNET_RANGES = ("100.64.0.0/10", "fd7a:115c:a1e0::/48")
HELD_FROM = re.compile(r'from="[^"]*",')
ROLE = "controller"
SYSTEM_PYTHON = "/usr/bin/python3"
PLAY = (
    "- name: Install the control VM from its release\n  hosts: localhost\n  gather_facts: true\n  roles:\n"
    f"    - role: {ROLE}\n"
)
ROLE_CONFIG = (
    "[defaults]\nroles_path = {roles}\nhome = {scratch}/home\nlocal_tmp = {scratch}/tmp\nretry_files_enabled = false\n"
    f"interpreter_python = {SYSTEM_PYTHON}\ncollections_path = {{scratch}}/none\ninject_facts_as_vars = false\n"
    "[inventory]\nenable_plugins = host_list\n"
)
RECAP = re.compile(r"^localhost\s+:.*?\bchanged=([0-9]+)", re.M)
SSHD = frozenset(
    {
        "/usr/sbin/sshd",
        "/usr/lib/openssh/sshd-session",
        "/usr/libexec/openssh/sshd-session",
        "/usr/libexec/sshd-session",
    }
)
DELETED = " (deleted)"
ACCEPTED = re.compile(r"Accepted publickey for (\S+) from \S+ port [0-9]+ ssh2: \S+ (SHA256:[A-Za-z0-9+/]{43})")
JOURNAL = ("journalctl", "--boot", "--output=json", "--output-fields=MESSAGE,_PID", "--no-pager", "--quiet", "_UID=0")
LOGGED = "__MONOTONIC_TIMESTAMP"
SETTLE = 1.0
LOOKS = 10
READ_WAIT = 645.0
NAMING = 20.0
ASK_AGAIN = "ask again with wait, or once it has ended."
UNINSTALLED = "nothing is installed; run control again once it has ended."
JOB_UNIT_FILE = "unit.json"
JOB_INPUTS = "inputs.json"


class Refused(Exception):
    """A request the updater does not carry out, said in one sentence that copies nothing of the request."""


class Busy(Refused):
    """A request refused since another holds the lock it takes: asked again once that one ends, it is carried out."""


def _call(argv: list[str], cwd: Path | str, env: dict[str, str] | None = None, seconds: float = STEP):
    """argv's exit status, output and error, run in cwd with env (ENV by default) within seconds; Refused where it did
    not start or end in time."""
    import subprocess

    try:
        done = subprocess.run(
            argv, cwd=cwd, env=env or ENV, stdin=subprocess.DEVNULL, capture_output=True, timeout=seconds, check=False
        )
    except OSError as error:
        raise Refused(f"{_plain(argv[0])} did not start ({error.strerror}).") from None
    except subprocess.TimeoutExpired:
        raise Refused(f"{_plain(' '.join(argv[:2]))} took longer than {seconds:g} s.") from None
    return done.returncode, done.stdout, done.stderr


def _out(argv: list[str], cwd: Path | str, step: str, env: dict[str, str] | None = None, seconds: float = STEP) -> str:
    status, out, err = _call(argv, cwd, env, seconds)
    if status != 0:
        raise Refused(f"{step} ended with exit {status}: {_plain(err.decode(errors='replace')) or 'it said nothing'}.")
    return out.decode(errors="replace")


def _systemctl(*words: str) -> tuple[int, str]:
    status, out, err = _call(["systemctl", *words], "/")
    return status, (out if status == 0 else err).decode(errors="replace")


def _journal(pids: list[int], out: Callable[[list[str], str, str], str] = _out) -> str:
    """journald's entries of this boot of root's processes pids, oldest first, one JSON object a line with MESSAGE,
    _PID and LOGGED; Refused where journalctl, run by out, fails."""
    return out([*JOURNAL, *(f"_PID={pid}" for pid in pids)], "/", "journalctl")


def _slept() -> int:
    """The microseconds this boot has been suspended: proc's start times count them, journald's LOGGED does not."""
    return (time.clock_gettime_ns(time.CLOCK_BOOTTIME) - time.clock_gettime_ns(time.CLOCK_MONOTONIC)) // 1000


def _end(pid: int, still: Callable[[], bool]) -> bool:
    """Whether process pid was sent SIGTERM: held by a pidfd first, then signalled only where still() says it is the
    process meant, so that a pid used again is never signalled."""
    import signal

    try:
        handle = os.pidfd_open(pid)
    except ProcessLookupError:
        return False
    try:
        if not still():
            return False
        signal.pidfd_send_signal(handle, signal.SIGTERM)
    except ProcessLookupError:
        return False
    finally:
        os.close(handle)
    return True


@dataclasses.dataclass(frozen=True)
class Place:
    """Where the updater acts, names.py's paths on a controller; systemctl, its words to its status and output; nft,
    needrestart, proc and firewall, what the report reads, proc the jump's too; keys, check and groups, the key files'
    folder, check's module and each file's group; jump, journal, end, settle and looks, the jump's account, a login's
    key read, a session's end, the waits; units, tree and inputs, where a plan is applied and for what; mounts, /run's
    table; owner and group, root's; bootstrap, shadow and usermod, what closed reads and runs; apt, git's installer."""

    releases: Path = Path(names.RELEASES)
    current: Path = Path(names.CURRENT)
    signers: Path = Path(names.SIGNERS)
    pythons: Path = Path(names.PYTHONS)
    cache: Path = Path(names.UV_CACHE)
    reboot: Path = Path(REBOOT_REQUIRED)
    systemctl: Callable[..., tuple[int, str]] = _systemctl
    nft: str = "nft"
    needrestart: str = "needrestart"
    proc: Path = Path("/proc")
    firewall: Path = Path(names.FIREWALL)
    owner: int = dataclasses.field(default_factory=os.geteuid)
    service: int = dataclasses.field(default_factory=lambda: _uid(names.SERVICE))
    keys: Path = Path(names.CONFIG)
    check: Path = CHECK
    groups: Mapping[str, int] = dataclasses.field(
        default_factory=lambda: {path: _gid(account) for path, account in KEY_FILES.items()}
    )
    units: Path = Path(SYSTEM_UNITS)
    tree: Path = Path(names.TREE)
    inputs: Path = Path(names.INPUTS)
    mounts: Path = Path("/proc/self/mountinfo")
    group: int = dataclasses.field(default_factory=os.getegid)
    ip: str = "ip"
    apt: str = APT
    handed: Path = Path(names.HANDED)
    jobs: Path = Path(names.JOBS_STATE)
    bootstrap: Path = dataclasses.field(default_factory=lambda: _authorized(names.BOOTSTRAP))
    shadow: Path = Path("/etc/shadow")
    usermod: str = "usermod"
    jump: int = dataclasses.field(default_factory=lambda: _uid(names.JUMP))
    journal: Callable[[list[int]], str] = _journal
    end: Callable[[int, Callable[[], bool]], bool] = _end
    settle: float = SETTLE
    looks: int = LOOKS


@dataclasses.dataclass(frozen=True)
class Plan:
    """What the updater applies after its switch, read from a release's install.plan, whole: each unit's text by its
    name, the tree's files as paths under the release's lib/, the units it restarts in their order, and its
    environment's purelib, where the .pth goes."""

    units: Mapping[str, str]
    tree: tuple[str, ...]
    restarted: tuple[str, ...]
    purelib: Path
    whole: Mapping[str, Any]


def _uid(account: str) -> int:
    """account's uid; -1, which owns no file, where there is no such account."""
    try:
        return pwd.getpwnam(account).pw_uid
    except KeyError:
        return -1


def _authorized(account: str) -> Path:
    """account's authorized_keys; a path under os.devnull, which cannot exist, where there is no such account."""
    try:
        return Path(pwd.getpwnam(account).pw_dir) / ".ssh" / "authorized_keys"
    except KeyError:
        return Path(os.devnull) / ".ssh" / "authorized_keys"


def _gid(account: str) -> int:
    """account's own group; -1, which owns no file, where there is no such account."""
    try:
        return pwd.getpwnam(account).pw_gid
    except KeyError:
        return -1


def closed(place: Place) -> list[str]:
    """Where the controller is marked handed over (place.handed), the bootstrap account's key file removed and the
    account expired, each where it is not yet, whatever the last step's run did (card L18j, §16.11): what was done.
    Refused where usermod fails."""
    if not os.path.lexists(place.handed):
        return []
    done = []
    if os.path.lexists(place.bootstrap):
        os.unlink(place.bootstrap)
        done.append(f"{place.bootstrap} removed")
    if not _expired(place.shadow, names.BOOTSTRAP):
        _out([place.usermod, "--expiredate", "1", names.BOOTSTRAP], "/", "usermod")
        done.append(f"{names.BOOTSTRAP} expired")
    return done


def _expired(shadow: Path, account: str) -> bool:
    """Whether shadow's line for account names an expiry day that has come; True where it holds no line for account,
    so that no account is made."""
    for each in shadow.read_text(encoding="utf-8").splitlines():
        fields = each.split(":")
        if fields[0] == account and len(fields) > 7:
            return fields[7].isdigit() and int(fields[7]) <= time.time() // 86400
    return True


def main(argv: list[str] | None = None) -> int:
    place = Place()
    try:
        for each in closed(place):
            sys.stderr.write(f"The hand-over's close: {each}.\n")
    except (Refused, OSError) as failed:
        sys.stderr.write(f"The hand-over's close: {_plain(str(failed))}\n")
    if (sys.argv[1:] if argv is None else argv) == [PATCH]:
        try:
            said = patch(place)
        except (Refused, OSError) as failed:
            sys.stderr.write(f"{_plain(str(failed))}\n")
            return 1
        sys.stdout.write(f"{said}\n")
        return 0
    if (sys.argv[1:] if argv is None else argv) == [FIRST]:
        os.umask(0o022)
        sys.stdout.write(json.dumps(installing(sys.stdin.buffer.read(KEYS_LINE + 1), place)) + "\n")
        return 0
    try:
        peer(sys.stdin.fileno(), names.SERVICE)
    except Refused as refused:
        said = {"ok": False, "said": str(refused)}
    else:
        said = answer(sys.stdin.buffer.readline(KEYS_LINE + 1), place)
    _flushed(json.dumps(said) + "\n")
    return 0


def _flushed(text: str) -> None:
    """text written on stdout and flushed; a reader gone by then (BrokenPipeError), as the old updater's is once the
    request is handed on at a switch (card L15a), is expected: stdout is then /dev/null, so no later flush fails."""
    try:
        sys.stdout.write(text)
        sys.stdout.flush()
    except BrokenPipeError:
        null = os.open(os.devnull, os.O_WRONLY)
        os.dup2(null, sys.stdout.fileno(), inheritable=False)
        os.close(null)


def peer(handle: int, account: str) -> None:
    """Nothing where handle is a connection whose peer runs as account, by the kernel's word (SO_PEERCRED); Refused
    otherwise."""
    if sys.platform != "linux":
        raise Refused("The updater runs on Linux alone.")
    copy = os.dup(handle)
    try:
        connection = socket.socket(fileno=copy)
    except OSError:
        os.close(copy)
        raise Refused("The updater answers a connection to its socket alone.") from None
    with connection:
        try:
            said = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize(CREDENTIALS))
        except OSError:
            raise Refused("The updater answers a connection to its socket alone.") from None
    allowed = _uid(account)
    if allowed < 0:
        raise Refused(f"There is no account {account} for the updater to answer.")
    if credited(said) != allowed:
        raise Refused(f"The updater answers {account} alone.")


def credited(said: bytes) -> int:
    """The uid of SO_PEERCRED's answer, its pid, uid and gid in that order."""
    return struct.unpack(CREDENTIALS, said)[1]


def answer(line: bytes, place: Place) -> dict[str, Any]:
    """The answer to one request's line: ok and what was done, or not ok and why, in words of the updater's own."""
    try:
        return serve(decode(line), place)
    except Refused as refused:
        return {"ok": False, "said": str(refused)}
    except OSError as error:
        return {"ok": False, "said": f"The updater failed: {_plain(str(error))}."}


def decode(line: bytes) -> dict[str, Any]:
    """The request line holds, held to its one form: a JSON object, its request one of REQUESTS with what TAKES lists,
    no member twice, KEYS_LINE bytes at most for KEYS and LINE for the rest; Refused otherwise, in words that never copy
    the line."""
    if len(line) > KEYS_LINE:
        raise Refused(f"A request is one line of {KEYS_LINE} bytes at most.")
    try:
        request = json.loads(line, object_pairs_hook=_once)
    except ValueError:
        raise Refused("A request is one JSON object on one line, with no member twice.") from None
    if not isinstance(request, dict) or request.get("request") not in REQUESTS:
        raise Refused(f"A request names one of {', '.join(REQUESTS)}.")
    kind = request["request"]
    if kind != KEYS and len(line) > LINE:
        raise Refused(f"A request is one line of {LINE} bytes at most.")
    if set(request) - {"request", *TAKES[kind]}:
        raise Refused(f"{kind} takes {' and '.join(TAKES[kind]) or 'nothing more'}.")
    if not isinstance(request.get("wait", False), bool):
        raise Refused("wait is true or false.")
    if kind == "update" and not (isinstance(request.get("version"), str) and RELEASE.match(request["version"])):
        raise Refused("update names a release by its tag: three numbers joined by dots, with or without a v first.")
    if kind == KEYS and not _files(request.get("files")):
        raise Refused(f"{KEYS} takes files: a list of lines for each of {' and '.join(KEY_FILES)}, no other.")
    return request


def _files(files: object) -> bool:
    if not isinstance(files, dict) or set(files) != set(KEY_FILES):
        return False
    return all(isinstance(lines, list) and all(isinstance(line, str) for line in lines) for lines in files.values())


def _once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    found = dict(pairs)
    if len(found) != len(pairs):
        raise ValueError("a member twice")
    return found


def serve(request: dict[str, Any], place: Place) -> dict[str, Any]:
    if request["request"] == "report":
        return report(place)
    if request["request"] == KEYS:
        return keys(place, request["files"])
    with _held(place):
        _listening(place)
        wait = request.get("wait", False)
        waited = _idle(place, wait)
        head = f"{said} " if (said := _waited(waited)) else ""
        if request["request"] == "update":
            return {"ok": True, "said": update(place, request["version"], wait, waited)}
        if request["request"] == "reboot":
            _act(place, "reboot")
            return {"ok": True, "said": f"{head}The controller reboots."}
        _act(place, "restart", names.SERVICE_UNIT)
        return {"ok": True, "said": f"{head}{names.SERVICE_UNIT} is restarted."}


def report(place: Place) -> dict[str, Any]:
    """The release that runs, the releases kept, how many jobs run, whether the system asks for a reboot, whether an
    update a crash cut short is pending (PENDING), which the next update finishes, whether the firewall's table is
    loaded (NO_FIREWALL where no firewall is installed, None where nft did not answer), and the units to restart."""
    running = _record(place.current)
    kept = sorted(each.name for each in _listed(place.releases) if _record(each) is not None)
    return {
        "ok": True,
        "current": running["version"] if running else None,
        "kept": kept,
        "jobs": len(_jobs(place)),
        "reboot": place.reboot.exists(),
        "pending": _pending(place) is not None,
        "firewall": _firewall(place),
        "restart": _restarts(place),
    }


def _firewall(place: Place) -> bool | str | None:
    if not os.path.lexists(place.firewall):
        return NO_FIREWALL
    try:
        status, _, _ = _call([place.nft, "list", "table", "inet", names.TABLE], "/")
    except Refused:
        return None
    return status == 0


def _restarts(place: Place) -> list[str]:
    """The product's units but a job's that run what an update replaced: a main process on a patch of PYTHON under
    place.pythons that its minor link no longer points to, or a library needrestart's batch mode names. A job runs its
    patch until it ends."""
    found = [*_patched(place), *_held_back(place)]
    return list(dict.fromkeys(found))


def _restartable(unit: str) -> bool:
    return _template(unit) in names.UNITS and _template(unit) != names.JOB_UNIT


def _held_back(place: Place) -> list[str]:
    """The product's units needrestart's batch mode, listing alone, says run a replaced library (HELD_BACK); none
    where it does not run."""
    try:
        status, out, _ = _call([place.needrestart, "-b", "-r", "l"], "/")
    except Refused:
        return []
    lines = out.decode(errors="replace").splitlines() if status == 0 else []
    held = [line.removeprefix(HELD_BACK).strip() for line in lines if line.startswith(HELD_BACK)]
    return [unit for unit in held if _restartable(unit)]


def _patched(place: Place) -> list[str]:
    target = _minor(place)
    if target is None:
        return []
    status, said = place.systemctl(*LISTING)
    if status != 0:
        raise Refused(f"systemctl list-units ended with exit {status}, so what a patch left to restart is unknown.")
    found = []
    for line in said.splitlines():
        words = line.split()
        if words and words[0] == "\u25cf":
            words = words[1:]
        if len(words) < 3 or not _restartable(words[0]) or words[2] != "active":
            continue
        status, pid = place.systemctl("show", "--property=MainPID", "--value", words[0])
        if status != 0 or not pid.strip().isdigit() or pid.strip() == "0":
            continue
        try:
            running = Path(os.readlink(place.proc / pid.strip() / "exe"))
        except OSError:
            continue
        if running.is_relative_to(place.pythons.resolve()) and not running.is_relative_to(target):
            found.append(words[0])
    return found


def _minor(place: Place) -> Path | None:
    """The folder PYTHON's minor link under place.pythons points to, which a patch moves; None where there is none."""
    for each in sorted(place.pythons.glob(f"cpython-{PYTHON}-*")):
        if each.is_symlink():
            return each.resolve()
    return None


def patch(place: Place) -> str:
    """The newest patch of PYTHON the running release's uv installs under place.pythons, once no job runs: first of the
    builds that uv knows, then of the downloads file of the newest PATCH_TAG of the release's repository, its tag
    checked as a release's is, where one is published. uv never moves down. Refused where a check fails."""
    running = _record(place.current)
    if running is None:
        raise Refused(f"{place.current} names no release the updater installed: nothing is patched.")
    folder = place.current.resolve()
    _alone(place, place.releases)
    _alone(place, folder)
    uv = folder / UV
    try:
        found = os.lstat(uv)
    except OSError as error:
        raise Refused(f"{uv} cannot be read ({error.strerror}).") from None
    if not stat.S_ISREG(found.st_mode) or found.st_uid != place.owner or found.st_mode & 0o022:
        raise Refused(f"{uv} is not a program root's alone, writable by no other: nothing is patched.")
    _idle(place, True)
    with _held(place):
        _idle(place, False)
        _made(place, place.pythons)
        _made(place, place.cache)
        before = _minor(place)
        argv = [str(uv), "python", "upgrade", PYTHON]
        _out(argv, place.pythons, "uv python upgrade", _uv(place), SYNC)
        with _manifest(place, running["repository"]) as listed:
            if listed is not None:
                argv += ["--python-downloads-json-url", str(listed)]
                _out(argv, place.pythons, "uv python upgrade", _uv(place), SYNC)
        after = _minor(place)
    now = after.name if after else "nothing"
    if before == after:
        return f"Python {PYTHON} runs from {now}: no newer patch."
    return f"Python {PYTHON} runs from {now}; a unit runs the patch it started with until it is restarted."


@contextlib.contextmanager
def _manifest(place: Place, repository: str) -> Generator[Path | None]:
    """The downloads file of repository's newest PATCH_TAG, from a fresh clone of that tag checked as a release is and
    held to `downloads`, written in the clone for uv; None where no such tag is published. Nothing of it is left."""
    said = _out(_git(place.signers, "ls-remote", "--tags", "--refs", repository), place.releases, "git ls-remote")
    tags = sorted(
        tag for line in said.splitlines() if PATCH_TAG.match(tag := line.rpartition("\t")[2].removeprefix("refs/tags/"))
    )
    if not tags:
        yield None
        return
    tag = tags[-1]
    staging = place.releases / f".{tag}.{os.getpid()}"
    _removed(staging)
    try:
        clone = ["clone", "--no-local", "--no-checkout", "--depth", "1", "--branch", tag, "--", repository]
        _out(_git(place.signers, *clone, str(staging)), place.releases, f"git clone of {tag}")
        head = _checked(place, staging, tag)
        status, body, _ = _call(_git(place.signers, "cat-file", "blob", f"{head}:{DOWNLOADS}"), staging)
        if status != 0:
            raise Refused(f"The tag {tag} holds no {DOWNLOADS}.")
        if len(body) > DOWNLOADS_MOST:
            raise Refused(f"The tag {tag}'s {DOWNLOADS} is over {DOWNLOADS_MOST} bytes.")
        downloads(body)
        listed = staging / DOWNLOADS
        listed.write_bytes(body)
        yield listed
    finally:
        _removed(staging)


def downloads(body: bytes) -> dict[str, Any]:
    """body held to uv's downloads file: one JSON object of builds, each fetched over SCHEMES and held to a SHA-256 of
    64 hex digits, since uv installs a build with none unchecked; Refused otherwise, whole."""
    try:
        found = json.loads(body, object_pairs_hook=_once)
    except ValueError:
        raise Refused(f"{DOWNLOADS} is no JSON object with no member twice.") from None
    if not isinstance(found, dict) or not found:
        raise Refused(f"{DOWNLOADS} names no build of Python.")
    for build in found.values():
        url = build.get("url") if isinstance(build, dict) else None
        if not isinstance(url, str) or urlsplit(url).scheme not in SCHEMES:
            raise Refused(f"A build {DOWNLOADS} names is not fetched over {' or '.join(SCHEMES)}.")
        digest = build.get("sha256")
        if not isinstance(digest, str) or not SHA256.match(digest):
            raise Refused(f"A build {DOWNLOADS} names has no SHA-256 of 64 hex digits: uv would install it unchecked.")
    return found


def _uv(place: Place) -> dict[str, str]:
    """uv's environment as root runs it: its Pythons under place.pythons, its cache place.cache, no link outside them
    (ENV's UV_PYTHON_INSTALL_BIN) and no configuration file read."""
    return {
        **ENV,
        "UV_PYTHON_INSTALL_DIR": str(place.pythons),
        "UV_CACHE_DIR": str(place.cache),
        "UV_PYTHON_DOWNLOADS": "automatic",
        "UV_NO_CONFIG": "1",
    }


def _held(place: Place) -> contextlib.AbstractContextManager[int]:
    """The releases' folder locked for one request at a time; Refused where another holds it."""
    busy = "Another request to the updater is under way: ask again when it has ended."
    return _locked(place, place.releases, "no release is installed", busy)


@contextlib.contextmanager
def _locked(place: Place, folder: Path, gone: str, busy: str) -> Generator[int]:
    """folder's descriptor, held for one request at a time by a flock on its LOCK, a file only place.owner may open;
    Refused, saying gone or busy, where either cannot be opened, LOCK is not so, or another request holds it."""
    try:
        handle = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError as error:
        raise Refused(f"{folder} cannot be opened ({error.strerror}): {gone}.") from None
    try:
        lock = _lock(place, handle, folder / LOCK, gone)
        try:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Busy(busy) from None
            yield handle
        finally:
            os.close(lock)
    finally:
        os.close(handle)


def _lock(place: Place, folder: int, path: Path, gone: str) -> int:
    """A descriptor of path, LOCK in folder, made 0600 where it is missing; Refused, saying gone, where it cannot be
    opened or is not a file of place.owner's that no other may open."""
    try:
        lock = os.open(
            path.name, os.O_RDONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o600, dir_fd=folder
        )
    except OSError as error:
        raise Refused(f"{path} cannot be opened ({error.strerror}): {gone}.") from None
    found = os.fstat(lock)
    if not stat.S_ISREG(found.st_mode) or found.st_uid != place.owner or found.st_mode & 0o077:
        os.close(lock)
        raise Refused(f"{path} is not root's alone, opened by no other: the updater uses nothing of it.")
    return lock


def keys(place: Place, files: dict[str, list[str]]) -> dict[str, Any]:
    """Each key file whose text is not files' lines, or which is not root's, its account's group's and KEY_MODE,
    written whole by one rename, the jump's first, once every line passes the check read from place.check, then the
    jump's sessions of each key its rewrite took an address from ended (_ends); Refused, nothing written, where a line,
    the check's tree, the folder or an account is not as it must be, or another request writes them; not ok, naming
    the files written, where a write fails."""
    check = _checks(place)
    for path in KEY_FILES:
        if not all(check.check(path, line) for line in files[path]):
            raise Refused(f"A line for {path} is not in its one form: nothing is written.")
    held = _held_from(place)

    def text(lines: list[str]) -> str:
        return check.text([f"{held}{line}" for line in lines])

    for path, account in KEY_FILES.items():
        if place.groups.get(path, -1) < 0:
            raise Refused(f"There is no account {account} to read {path}: nothing is written.")
    _alone(place, place.keys)
    busy = "Another request writes the key files: ask again when it has ended."
    written: list[str] = []
    with _locked(place, place.keys, "no key file is written", busy) as folder:
        present = [HELD_FROM.sub("", line, count=1) for line in _present(folder, names.JUMP_AUTHORIZED_KEYS_NAME)]
        lost = check.lost(present, files[names.JUMP_AUTHORIZED_KEYS])
        try:
            _each(place, folder, files, text, written)
        except OSError as error:
            written = _renamed(place, folder, text(files[names.JUMP_AUTHORIZED_KEYS]), lost, written)
            before = ", ".join(written) or "none"
            said = f"The updater failed: {_plain(str(error))}. Key files written before it: {before}."
            return {"ok": False, "said": said, "written": written, **_ends(place, lost, written)}
        ended = _ends(place, lost, written)
    said = f"Key files written: {', '.join(written) or 'none, each as asked'}."
    if ended:
        said += f" Sessions of the jump ended: {sum(ended['ended'].values())}."
    if ended.get("missed"):
        said += f" Sessions of the jump whose end failed: {ended['missed']}."
    return {"ok": True, "said": said, "written": written, **ended}


def _held_from(place: Place) -> str:
    """The option each key line takes first on a machine of the person's own (OWN, review 692's M2): from= the
    tailnet's ranges and the networks of the owner's interface the inputs name; "" elsewhere. Refused, nothing
    written, where ip cannot read that interface."""
    try:
        given = _inputs(place)
    except Refused:
        return ""
    if given.get(OWN) is not True:
        return ""
    held = list(TAILNET_RANGES)
    owner = given.get("owner")
    if isinstance(owner, str) and owner:
        said = _out([place.ip, "-o", "address", "show", "dev", owner], "/", "ip address show")
        try:
            held += _networks(said)
        except ValueError:
            raise Refused(f"ip says an address of {owner} out of its form: nothing is written.") from None
    return f'from="{",".join(dict.fromkeys(held))}",'


def _networks(said: str) -> list[str]:
    """The network of each address ip -o address says; ValueError where one is out of its form."""
    import ipaddress

    rows = [line.split() for line in said.splitlines()]
    held = [words[3] for words in rows if len(words) > 3 and words[2] in ("inet", "inet6")]
    return [str(ipaddress.ip_interface(each).network) for each in held]


def _present(folder: int, name: str) -> list[str]:
    """The lines of name's file in folder; none where it cannot be read."""
    try:
        handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=folder)
    except OSError:
        return []
    with open(handle, encoding="utf-8", errors="replace") as present:
        return present.read(KEYS_LINE + 1).splitlines()


def _renamed(place: Place, folder: int, text: str, lost: frozenset[str], written: list[str]) -> list[str]:
    """written, the jump's file first where a step after its rename failed: it holds text, which took from lost."""
    path = names.JUMP_AUTHORIZED_KEYS
    if not lost or path in written:
        return written
    kept = (place.owner, place.groups[path], KEY_MODE)
    return [path, *written] if _holds(folder, names.JUMP_AUTHORIZED_KEYS_NAME, text.encode(), kept) else written


def _ends(place: Place, lost: frozenset[str], written: list[str]) -> dict[str, Any]:
    """Where the jump's file was written and took an address from a key of lost: the jump's sessions ended by each
    key's fingerprint, and how many sessions' keys were unread and ends failed (tried again at each look). Looked at
    place.settle apart, twice, then while a login of a key of lost has no process of its own, place.looks at most."""
    if not lost or names.JUMP_AUTHORIZED_KEYS not in written:
        return {}
    ended: dict[str, int] = {}
    if place.jump < 0:
        return {"ended": ended, "unread": 0, "missed": 0}
    done: set[int] = set()
    had: set[int] = set()
    unread: set[int] = set()
    missed: set[int] = set()
    for look in range(max(place.looks, 2)):
        if look:
            time.sleep(place.settle)
        found, waiting = _scan(place)
        sessions = {child: monitor for child, monitor in found.items() if child not in done}
        had |= set(found.values())
        keys: dict[int, str] = {}
        with contextlib.suppress(Refused):
            asked = sorted({*sessions.values(), *waiting})
            keys = _keys(place, asked) if asked else keys
        unread = {child for child, monitor in sessions.items() if monitor not in keys}
        for child, monitor in sessions.items():
            key = keys.get(monitor)
            if key in lost and _ended(place, child, monitor, missed):
                ended[key] = ended.get(key, 0) + 1
                done.add(child)
        if look and not any(keys.get(monitor) in lost for monitor in waiting - had):
            break
    return {"ended": ended, "unread": len(unread), "missed": len(missed)}


def _ended(place: Place, child: int, monitor: int, missed: set[int]) -> bool:
    """Whether the session child of monitor was ended by place.end; where its end failed, it is held in missed."""
    try:
        ended = place.end(child, lambda: _session(place, child) == monitor)
    except OSError:
        missed.add(child)
        return False
    missed.discard(child)
    return ended


def _scan(place: Place) -> tuple[dict[int, int], set[int]]:
    """The jump's sessions now, each one's process with its parent's pid (_session); and root's logins with no process
    of their own yet: a process of root's alone running a program of SSHD, under another, that is no one's parent."""
    found: dict[int, int] = {}
    logins: set[int] = set()
    parents: set[int] = set()
    for entry in place.proc.iterdir():
        held = _status(place.proc, int(entry.name)) if entry.name.isdigit() else None
        if held is None:
            continue
        parents.add(held[1])
        if (monitor := _session(place, int(entry.name))) is not None:
            found[int(entry.name)] = monitor
        elif _root(place, int(entry.name), held) and _root(place, held[1], _status(place.proc, held[1])):
            logins.add(int(entry.name))
    return found, logins - parents


def _root(place: Place, pid: int, held: tuple[tuple[int, ...], int] | None) -> bool:
    return held is not None and set(held[0]) == {place.owner} and _program(place.proc, pid) in SSHD


def _session(place: Place, pid: int) -> int | None:
    """The parent's pid where pid is a session of the jump's: every uid of it place.jump, its parent's place.owner, and
    both running the same OpenSSH server program of SSHD; None otherwise."""
    held = _status(place.proc, pid)
    if held is None or set(held[0]) != {place.jump}:
        return None
    parent = _status(place.proc, held[1])
    program = _program(place.proc, pid)
    if parent is None or set(parent[0]) != {place.owner} or program not in SSHD:
        return None
    return held[1] if _program(place.proc, held[1]) == program else None


def _status(proc: Path, pid: int) -> tuple[tuple[int, ...], int] | None:
    """Process pid's uids and its parent's pid, by proc's status; None where it cannot be read."""
    try:
        text = (proc / str(pid) / "status").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    fields: dict[str, str] = {}
    for line in text.splitlines():
        key, _, value = line.partition(":")
        fields[key] = value
    try:
        return tuple(int(uid) for uid in fields["Uid"].split()), int(fields["PPid"])
    except (KeyError, ValueError):
        return None


def _program(proc: Path, pid: int) -> str | None:
    try:
        return os.readlink(proc / str(pid) / "exe").removesuffix(DELETED)
    except OSError:
        return None


def _started(proc: Path, pid: int) -> int | None:
    """When process pid started, in microseconds of journald's LOGGED clock, by proc's stat; None where unread."""
    try:
        text = (proc / str(pid) / "stat").read_text(encoding="utf-8")
        ticks = int(text[text.rindex(")") + 2 :].split()[19])
    except (OSError, UnicodeDecodeError, ValueError, IndexError):
        return None
    return ticks * 1_000_000 // os.sysconf("SC_CLK_TCK") - _slept()


def _keys(place: Place, monitors: list[int]) -> dict[int, str]:
    """The fingerprint of the key each of monitors logged in with, by journald's newest ACCEPTED line of it logged
    since it started, where that login is the jump's account's; Refused where the journal cannot be read."""
    started = {pid: _started(place.proc, pid) for pid in monitors}
    newest: dict[int, tuple[str, str]] = {}
    for line in place.journal(monitors).splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        held = entry if isinstance(entry, dict) else {}
        pid, message, at = held.get("_PID"), held.get("MESSAGE"), held.get(LOGGED)
        if not (isinstance(pid, str) and pid.isdigit() and isinstance(at, str) and at.isdigit()):
            continue
        found = ACCEPTED.fullmatch(message) if isinstance(message, str) else None
        since = started.get(int(pid))
        if found is not None and since is not None and int(at) >= since:
            newest[int(pid)] = (found[1], found[2])
    return {pid: key for pid, (account, key) in newest.items() if account == names.JUMP}


def _each(
    place: Place, folder: int, files: dict[str, list[str]], text: Callable[[list[str]], str], written: list[str]
) -> None:
    for path in KEY_FILES:
        if _rewritten(place, folder, path, text(files[path]).encode()):
            written.append(path)


def _checks(place: Place) -> ModuleType:
    """The check's module, read from its real path once its tree, each folder from the one four above it down and each
    file it imports, is root's alone; Refused, nothing written, otherwise or where it cannot be read."""
    real = Path(os.path.realpath(place.check))
    tree = real.parents[len(CHECK_IN_TREE.parts) - 1] if len(real.parts) > len(CHECK_IN_TREE.parts) else real
    if tree / CHECK_IN_TREE != real:
        raise Refused(f"{place.check} is not {CHECK_IN_TREE} in a tree of its own: nothing is written.")
    for folder in reversed(CHECK_IN_TREE.parents):
        _alone(place, tree / folder)
    for each in (*CHECK_IMPORTS, CHECK_IN_TREE):
        _file(place, tree / each, "nothing is written")
    try:
        return _read(real, "updater_keyfiles")
    except (OSError, ImportError, SyntaxError):
        raise Refused(f"{place.check} cannot be read as the key files' check: nothing is written.") from None


def _rewritten(place: Place, folder: int, path: str, body: bytes) -> bool:
    """Whether path's key file in folder was written: root's, its account's group's and KEY_MODE, as `_replaced`."""
    return _replaced(folder, Path(path).name, body, (place.owner, place.groups[path], KEY_MODE))


def _replaced(folder: int, name: str, body: bytes, kept: tuple[int, int, int]) -> bool:
    """Whether name's file in folder was written: made beside it, kept's owner, group and mode set before one rename,
    unless it holds body so already."""
    if _holds(folder, name, body, kept):
        return False
    staged = f".{name}.{os.getpid()}"
    with contextlib.suppress(FileNotFoundError):
        os.unlink(staged, dir_fd=folder)
    handle = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=folder)
    try:
        os.fchown(handle, kept[0], kept[1])
        os.fchmod(handle, kept[2])
        _put(handle, memoryview(body))
        os.fsync(handle)
        os.replace(staged, name, src_dir_fd=folder, dst_dir_fd=folder)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(staged, dir_fd=folder)
        raise
    finally:
        os.close(handle)
    os.fsync(folder)
    return True


# §16.8
def _put(handle: int, view: memoryview) -> None:
    """view written to handle whole."""
    while view:
        view = view[os.write(handle, view) :]


def _holds(folder: int, name: str, body: bytes, kept: tuple[int, int, int]) -> bool:
    try:
        handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=folder)
    except OSError:
        return False
    with open(handle, "rb") as present:
        found = os.fstat(handle)
        owned = (found.st_uid, found.st_gid, stat.S_IMODE(found.st_mode)) == kept
        return stat.S_ISREG(found.st_mode) and owned and present.read(len(body) + 1) == body


def _jobs(place: Place) -> list[str]:
    """The instances of names.JOB_UNIT in any state but SETTLED, starting, running, reloading or stopping, and each
    SETTLED one with a job pending (JOB_TYPES): a start systemd queued at the job socket's accept that has not begun.
    One listing, so a unit's state and its job are read together."""
    status, said = place.systemctl(*LISTING)
    if status != 0:
        raise Refused(f"systemctl list-units ended with exit {status}, so whether a job runs is not known.")
    found = []
    for line in said.splitlines():
        words = line.split()
        if words and words[0] == "\u25cf":
            words = words[1:]
        if len(words) >= 3 and _template(words[0]) == names.JOB_UNIT:
            if words[2] not in SETTLED or (len(words) >= 5 and words[4] in JOB_TYPES):
                found.append(words[0])
    return found


def _methods(place: Place, running: list[str]) -> tuple[dict[str, set[str | None]], bool]:
    """Each unit of running and the methods of the jobs whose folder under place.jobs names it in its unit file, as
    their inputs say them (None: unsaid), none where no folder names it yet ({None} each where the folders are not
    read); and whether a folder names no unit yet but a status read whose inputs are younger than NAMING (the starter
    writes the unit file once the unit has answered). Every file the service's account's."""
    methods: dict[str, set[str | None]] = {unit: set() for unit in running}
    try:
        entries = list(os.scandir(place.jobs))
    except OSError:
        return dict.fromkeys(running, {None}), False
    starting = False
    for folder in (Path(each.path) for each in entries if each.is_dir(follow_symlinks=False)):
        unit = _owned(place, folder / JOB_UNIT_FILE).get("unit")
        if unit is None or (isinstance(unit, str) and unit in methods):
            said = _owned(place, folder / JOB_INPUTS).get("method")
            method = said if isinstance(said, str) else None
            if unit is None:
                starting = starting or (method == names.READ_STATUS and _young(folder / JOB_INPUTS))
            else:
                methods[unit].add(method)
    return methods, starting


def _young(path: Path) -> bool:
    """Whether path was written less than NAMING seconds ago."""
    try:
        return time.time() - os.lstat(path).st_mtime < NAMING
    except OSError:
        return False


def _owned(place: Place, path: Path) -> dict[str, Any]:
    """path's JSON object where it is a regular file of the service's account's, KEYS_LINE bytes at most; else {}."""
    try:
        handle = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return {}
    try:
        found = os.fstat(handle)
        if not stat.S_ISREG(found.st_mode) or found.st_uid != place.service or found.st_size > KEYS_LINE:
            return {}
        said = json.loads(os.read(handle, KEYS_LINE + 1))
    except (OSError, ValueError, RecursionError):
        return {}
    finally:
        os.close(handle)
    return said if isinstance(said, dict) else {}


def _template(unit: str) -> str:
    head, at, rest = unit.partition("@")
    return f"{head}@.{rest.rpartition('.')[2]}" if at else unit


def _idle(place: Place, wait: bool, deadline: float | None = None, tail: str = ASK_AGAIN) -> float | None:
    """Once no job runs, the seconds waited for the service's own status read (_waits) where wait is false and one ran,
    else None; Refused, naming the jobs with tail, where one runs that _waits refuses, or still runs at deadline: WAIT
    seconds from now where wait is true and none is given, READ_WAIT where it is false."""
    started, seen, waited = time.monotonic(), dict[str, float](), False
    deadline = started + (WAIT if wait else READ_WAIT) if deadline is None else deadline
    while running := _jobs(place):
        _waits(place, running, (wait, deadline), seen, tail)
        waited = True
        time.sleep(POLL)
    return None if wait or not waited else time.monotonic() - started


def _waited(*seconds: float | None) -> str:
    """The one sentence that says how long the updater waited for the service's own status read, seconds added up; an
    empty one where it waited for none."""
    waits = [each for each in seconds if each is not None]
    return f"Waited {sum(waits):.0f} s for the controller's status read to end." if waits else ""


def _waits(
    place: Place, running: list[str], waiting: tuple[bool, float], seen: dict[str, float], tail: str = ASK_AGAIN
) -> None:
    """Nothing where the updater may wait for running within waiting's deadline: any job where its wait is true; else
    only status reads the service started (_methods), and a unit no folder names yet while a read is being started,
    NAMING seconds from when it was first seen. Refused, naming running with tail, otherwise."""
    wait, deadline = waiting
    if wait:
        if time.monotonic() >= deadline:
            raise Refused(f"A job still runs after {WAIT:g} s of waiting: nothing was done.")
        return
    named, now, (methods, starting) = _plain(", ".join(running)), time.monotonic(), _methods(place, running)
    unnamed = [seen.setdefault(unit, now) for unit, found in methods.items() if not found]
    late = any(now - at >= NAMING for at in unnamed)
    if any(found - {names.READ_STATUS} for found in methods.values()) or (unnamed and not starting) or late:
        raise Refused(f"A job runs ({named}): {tail}")
    if now >= deadline:
        raise Refused(f"A job runs ({named}, the controller's status read, still after {READ_WAIT:g} s): {tail}")


def _drained(place: Place, wait: bool) -> float | None:
    """Once a listing made with the job socket stopped finds no job, the socket left stopped, the seconds _idle waited,
    added up; while one runs that _waits allows, the socket started again and the jobs waited for with it open, then
    stopped and listed again, all within WAIT (READ_WAIT where wait is false). Refused otherwise, the socket started."""
    deadline, stopped, seen = time.monotonic() + (WAIT if wait else READ_WAIT), True, dict[str, float]()
    said: float | None = None
    try:
        _act(place, "stop", names.JOB_SOCKET_UNIT)
        while running := _jobs(place):
            _waits(place, running, (wait, deadline), seen)
            stopped = False
            _act(place, "start", names.JOB_SOCKET_UNIT)
            if (waited := _idle(place, wait, deadline)) is not None:
                said = waited + (said or 0.0)
            stopped = True
            _act(place, "stop", names.JOB_SOCKET_UNIT)
    except Exception as error:
        if stopped and (told := _reopened(place, error)) is not None:
            raise told from error
        raise
    return said


def _listening(place: Place) -> str | None:
    """The job socket started; None where it is, else the sentence that says it is not."""
    try:
        _act(place, "start", names.JOB_SOCKET_UNIT)
    except (Refused, OSError) as failed:
        return f"{_plain(str(failed))} No job starts until the updater's next request starts it first."
    return None


def _reopened(place: Place, error: Exception) -> Refused | None:
    """The job socket started again after error; None where it started or error is none the updater answers, else
    error's sentence with the start's after it, never in its place."""
    unopened = _listening(place)
    if unopened is None or not isinstance(error, (Refused, OSError)):
        return None
    said = str(error) if isinstance(error, Refused) else f"The updater failed: {_plain(str(error))}."
    return Refused(f"{said} {unopened}")


def _act(place: Place, *words: str) -> None:
    status, said = place.systemctl(*words)
    if status != 0:
        raise Refused(f"systemctl {' '.join(words)} ended with exit {status}: {_plain(said) or 'it said nothing'}.")


def update(place: Place, version: str, wait: bool = False, waited: float | None = None) -> str:
    """version switched to, from the release kept or a fresh clone of its tag, its plan applied and its units restarted
    onto it, the store put back where it reads an earlier format, and no release a unit runs from pruned, said after
    the seconds waited for reads here and before (waited); Refused where older than the release that runs and not kept,
    or failing a check, a release it fetched removed where its plan is refused. The job socket is stopped for the last
    job check (_drained) until the units' reload, and started however it ends. A cut-short update is PENDING."""
    running = _record(place.current)
    if running is None:
        raise Refused(f"{place.current} names no release the updater installed: nothing is changed.")
    pending, before = _pending(place), running["version"]
    if version == before:
        if pending is None:
            return f"{version} is the release that runs: nothing to do."
        before = pending
    _alone(place, place.releases)
    folder = place.releases / version
    kept = _record(folder) is not None
    if kept:
        _kept(place, folder, version)
    elif _newer(version, running["version"]):
        _fetched(place, version, running["repository"], folder)
    else:
        raise Refused(f"{version} is not newer than {running['version']}, which runs, and is not kept: nothing to do.")
    target = _record(folder)
    if target is None:
        raise Refused(f"{folder} holds no whole release.")
    restoring, forward = _restoring(target), _newer(version, before)
    try:
        plan = _planned(place, folder, version, running["version"])
    except Refused:
        if not kept:
            _removed(folder)
        raise
    _marked(place, before, version)
    try:
        drained = _drained(place, wait)
    except Exception:
        if pending is None:
            (place.releases / PENDING).unlink(missing_ok=True)
        raise
    try:
        if restoring or pending is not None:
            _stopped_through(place, version, target, plan, (restoring, forward, pending is not None))
        else:
            switch(place, version)
            _applied(place, folder, plan, forward)
            _restarted(place, plan)
    except Exception as error:
        if (told := _reopened(place, error)) is not None:
            raise told from error
        raise
    (place.releases / PENDING).unlink(missing_ok=True)
    unopened, said = _listening(place), f"{version} runs."
    if before != version:
        running = {version, before, LOCK, *_run_from(place)}
        for each in _listed(place.releases):
            if each.name not in running:
                _removed(each)
        said = f"{version} runs; {before} is kept to go back to."
    said = f"{told} {said}" if (told := _waited(waited, drained)) else said
    return said if unopened is None else f"{said} {unopened}"


def _stopped_through(
    place: Place, version: str, target: dict[str, Any], plan: Plan, road: tuple[bool, bool, bool]
) -> None:
    """The service and both its sockets stopped, the store put back at target's format where restoring (else what a
    crash left swept), version switched to and its plan applied, then all started and the rest restarted; road is
    restoring, forward and pending. Where a step before the switch fails, all are started and the mark removed unless a
    crash's; where the plan fails, all are started and the mark kept, for the next update to finish."""
    units = (names.API_SOCKET_UNIT, names.PAGE_SOCKET_UNIT, names.SERVICE_UNIT)
    store, (restoring, forward, pending) = Path(target["store"]), road
    try:
        _act(place, "stop", *units)
        if restoring:
            _restore(store, target["format"], place.service)
        else:
            _left_swept(store)
        switch(place, version)
    except (Refused, OSError):
        _act(place, "start", *units)
        if not pending:
            (place.releases / PENDING).unlink(missing_ok=True)
        raise
    folder = place.releases / version
    try:
        _applied(place, folder, plan, forward)
    except (Refused, OSError):
        _act(place, "start", *units)
        raise
    _act(place, "start", *units)
    _restarted(place, plan)


def installing(line: bytes, place: Place) -> dict[str, Any]:
    """The answer to control's FIRST request, line read whole from standard input: ok, what was done, the release
    installed and how many of its role's tasks changed something; or not ok and why."""
    try:
        return first(place, _first_request(line))
    except Busy as busy:
        return {"ok": False, "said": str(busy), "busy": True}
    except Refused as refused:
        return {"ok": False, "said": str(refused)}
    except OSError as error:
        return {"ok": False, "said": f"The updater failed: {_plain(str(error))}."}


def renamed(place: Place, name: str, agents: str, address: str) -> dict[str, Any]:
    """The release current names installed again by first under the control VM's full name on the tailnet, name, with
    agents and address as first takes them (card L18i): the answer as installing's, not ok where none is installed."""
    return _again(place, {"name": name, "agents": agents, "address": address}, handing=False)


def bridged(place: Place, name: str, address: str) -> dict[str, Any]:
    """The hand-over's install (card L18i): first's under name, the interface holding address the agents' bridge and
    no owner's interface, then the controller marked handed over; the answer as installing's."""
    return _again(place, {"name": name, "agents": "", "address": address}, handing=True)


def _again(place: Place, given: Mapping[str, str], handing: bool) -> dict[str, Any]:
    running = _record(place.current)
    try:
        signers = place.signers.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        signers = ""
    if running is None or not signers.strip():
        return {"ok": False, "said": "No release of control's is installed here: control installs one first."}
    request = {"version": running["version"], "repository": running["repository"], "signers": signers, **given}
    if (agents := _own(place)) is not None:
        request |= {OWN: "yes", "agents": given["agents"] or agents}
    try:
        return first(place, request, handing)
    except Busy as busy:
        return {"ok": False, "said": str(busy), "busy": True}
    except Refused as refused:
        return {"ok": False, "said": str(refused)}
    except OSError as error:
        return {"ok": False, "said": f"The updater failed: {_plain(str(error))}."}


def _own(place: Place) -> str | None:
    """The agents' bridge the inputs name where the role last ran for a machine of the person's own (control --on);
    None where it did not, or no inputs are kept."""
    try:
        given = _inputs(place)
    except Refused:
        return None
    return str(given["agents"]) if given.get(OWN) is True and isinstance(given.get("agents"), str) else None


def _first_request(line: bytes) -> dict[str, str]:
    """line held to FIRST's one form: a JSON object of FIRST_TAKES' strings alone, no member twice, its version a
    release's tag and its address an IPv4 address; Refused otherwise, in words that never copy the line."""
    import ipaddress

    if len(line) > KEYS_LINE:
        raise Refused(f"A request is one line of {KEYS_LINE} bytes at most.")
    try:
        request = json.loads(line, object_pairs_hook=_once)
    except ValueError:
        raise Refused("A request is one JSON object on one line, with no member twice.") from None
    if not (isinstance(request, dict) and set(request) - {OWN} == set(FIRST_TAKES)) or not all(
        isinstance(request[key], str) for key in FIRST_TAKES
    ):
        raise Refused(f"{FIRST} takes {', '.join(FIRST_TAKES)}, each a string, {OWN} or not, and nothing more.")
    if request.get(OWN, "yes") != "yes":
        raise Refused(f"{FIRST}'s {OWN}, where it is given, is yes: the machine is the person's own (control --on).")
    if not RELEASE.match(request["version"]):
        raise Refused(f"{FIRST} names a release by its tag: three numbers joined by dots, with or without a v first.")
    try:
        ipaddress.IPv4Address(request["address"])
    except ValueError:
        raise Refused(f"{FIRST} names the control VM's address, an IPv4 address.") from None
    return request


def first(place: Place, request: Mapping[str, str], handing: bool = False) -> dict[str, Any]:
    """control's install before the hand-over (§16.11): request's version, or current's where newer, kept and checked
    again or fetched, checked against request's signers; its role run by its own ansible-playbook, which makes current
    where none is; else current switched to it by one rename; where handing, bridged's, but on a machine of the
    person's own (OWN, control --on), whose interfaces stay as they were. Refused once handed over
    (place.handed), while an update cut short is pending, or while a job runs, the service's status read waited for."""
    import tempfile

    _made(place, place.releases)
    with _held(place), tempfile.TemporaryDirectory(prefix="first-") as scratch:
        if os.path.lexists(place.handed):
            raise Refused(
                f"This controller was handed over: control --update {request['version']} asks it for a release;"
                " nothing is installed."
            )
        running = _record(place.current)
        if _pending(place) is not None:
            raise Refused(
                "An update was cut short here, which only the controller's own update finishes once the hand-over"
                " opens it: nothing is installed."
            )
        waited = _waited(_idle(place, False, tail=UNINSTALLED)) if running is not None else ""
        version, here = request["version"], Path(scratch)
        if running is not None and running["version"] != version and not _newer(version, running["version"]):
            version = running["version"]
        repository = request["repository"]
        signers = here / names.SIGNERS_NAME
        signers.write_text(request["signers"], encoding="utf-8")
        checking, folder = dataclasses.replace(place, signers=signers), place.releases / version
        _with_git(place)
        if _record(folder) is not None:
            _kept(checking, folder, version)
        else:
            _fetched(checking, version, repository, folder)
        variables: dict[str, Any] = {
            "controller_release": version,
            "controller_name": request["name"],
            "controller_bridge": request["agents"],
            "controller_owner_interface": _interface(place, request["address"]),
            "controller_listen": [],
            "controller_own": request.get(OWN) == "yes",
        }
        if variables["controller_own"] and variables["controller_owner_interface"] == TAILNET:
            variables |= {"controller_owner_interface": ""}
        if handing and not variables["controller_own"]:
            variables |= {"controller_bridge": variables["controller_owner_interface"]}
            variables |= {"controller_owner_interface": ""}
        before = os.path.realpath(place.current) == os.path.realpath(folder)
        changed = _role(folder, version, variables, here)
        if os.path.realpath(place.current) != os.path.realpath(folder):
            switch(place, version)
        if handing:
            _installed(place, place.handed, (json.dumps({"name": request["name"]}) + "\n").encode())
        moved = not before
    if not (changed or moved):
        said = f"{version} runs, installed as its role has it: nothing changed."
    else:
        said = f"{version} is installed: {changed} of its role's tasks changed something{'; it runs now' * moved}."
    if waited:
        return {"ok": True, "said": f"{waited} {said}", "release": version, "changed": changed, "waited": waited}
    return {"ok": True, "said": said, "release": version, "changed": changed}


def _with_git(place: Place) -> None:
    """git, which a release is fetched and checked with, installed by apt where this machine has none (Ubuntu's minimal
    cloud image): the lists updated, then GIT alone installed, noninteractive, each waiting up to APT_LOCK for dpkg's
    lock; Refused, naming GIT, in apt's own words where either fails."""
    if shutil.which(GIT, path=ENV["PATH"]) is not None:
        return
    held, env = ("-o", f"DPkg::Lock::Timeout={APT_LOCK:g}", "-q"), {**ENV, "DEBIAN_FRONTEND": "noninteractive"}
    installing = ("install", "--yes", "--no-install-recommends", GIT)
    for words, step in ((("update",), f"{APT} update"), (installing, f"{APT} install {GIT}")):
        try:
            _out([place.apt, *held, *words], "/", step, env, APT_LOCK + FETCH)
        except Refused as refused:
            said = f"This machine has no {GIT} to fetch a release with, and it was not installed: {refused}"
            raise Refused(said) from None


def _interface(place: Place, address: str) -> str:
    """The one interface that holds address, as ip says it; Refused where none does."""
    said = _out([place.ip, "-o", "-4", "address", "show", "to", f"{address}/32"], "/", "ip address show")
    found = {
        words[1].partition("@")[0]
        for words in (line.split() for line in said.splitlines())
        if len(words) > 3 and words[3].partition("/")[0] == address
    }
    if len(found) != 1:
        raise Refused(f"No one interface of this machine holds {address}, which control's connection comes in on.")
    return found.pop()


def _role(folder: Path, tag: str, variables: Mapping[str, Any], scratch: Path) -> int:
    """The role of tag's release run on this machine by the release's own ansible-playbook, from its roles/ and lib/
    alone, with variables and a play and configuration of scratch's: how many tasks changed something; Refused, with
    its last words, where it fails."""
    config, play, given = scratch / "ansible.cfg", scratch / "controller.yml", scratch / "variables.json"
    (scratch / "none").mkdir()
    config.write_text(ROLE_CONFIG.format(roles=folder / "roles", scratch=scratch), encoding="utf-8")
    play.write_text(PLAY, encoding="utf-8")
    given.write_text(json.dumps(variables), encoding="utf-8")
    env = {**ENV, "HOME": str(scratch), "ANSIBLE_CONFIG": str(config), "PYTHONDONTWRITEBYTECODE": "1"}
    playbook = str(folder / ENVIRONMENT / "bin" / "ansible-playbook")
    argv = [playbook, "-i", "localhost,", "-c", "local", "-e", f"@{given}", str(play)]
    status, out, err = _call(argv, scratch, env, SYNC)
    said = out.decode(errors="replace")
    found = RECAP.search(said)
    if status != 0 or found is None:
        last = _plain(f"{said} {err.decode(errors='replace')}"[-SAID:])
        raise Refused(f"{tag}'s role ended with exit {status}: {last or 'it said nothing'}")
    return int(found.group(1))


def _planned(place: Place, folder: Path, version: str, running: str) -> Plan:
    """version's plan, as its own Python answers PLANS from its install.py, for the inputs place.inputs holds, systemd's
    version and /run's file system; Refused, nothing changed, where one cannot be read, the plan is not in its form, or
    the running release's own Python, walked root's alone first, makes for version from the same another plan in any
    part but the units' texts, the tree's files and the restarts, which an update applies (differs)."""
    given, systemd, run = _inputs(place), _systemd(place), _run(place)
    plan = _plan(folder, version, version, (given, systemd, run))
    if running != version:
        installed = place.releases / running
        _whole(place, installed)
        parts = differs(_plan(installed, running, version, (given, systemd, run)).whole, plan.whole)
        if parts:
            told = f"{', '.join(parts[:-1])} and {parts[-1]}" if len(parts) > 1 else parts[0]
            raise Refused(
                f"{version}'s install differs from {running}'s in {_plain(told)}, which an update does not apply: "
                f"nothing is changed, and {running} runs on."
            )
    return plan


def _plan(folder: Path, tag: str, version: str, read: tuple[dict[str, Any], int, str]) -> Plan:
    """The plan tag's Python, in folder, makes for version from read: the inputs, systemd's version and /run's."""
    python, (given, systemd, run) = folder / ENVIRONMENT / "bin" / "python", read
    argv = [str(python), "-I", "-B", "-c", PLANS, str(folder / "lib"), version, json.dumps(given), str(systemd), run]
    return plan_of(_out(argv, folder, f"{tag}'s plan"), folder, version)


def differs(installed: Mapping[str, Any], planned: Mapping[str, Any]) -> list[str]:
    """The parts of planned, a release's whole plan, that differ from installed, the running release's for the same
    release, but what an update applies (APPLIED), each by its name; then the units or the tree where their files'
    forms differ (_forms), and the units planned drops."""
    parts = [key for key in sorted({*installed, *planned} - set(APPLIED)) if installed.get(key) != planned.get(key)]
    parts += [f"the forms of its {key}" for key in ("units", "tree") if _forms(installed, key) != _forms(planned, key)]
    dropped = sorted(_units(installed) - _units(planned))
    return [*parts, *([f"the units it drops ({', '.join(dropped)})"] if dropped else [])]


def _forms(whole: Mapping[str, Any], key: str) -> set[str]:
    """Each file of whole[key] but what an update applies, a unit's text and its own name, a tree file's own path: each
    other attribute, its own name cut from its end."""
    found = set()
    for each in whole[key]:
        own = each["name"] if key == "units" else str(each["path"]).removeprefix(f"{names.TREE}/")
        kept = {name: str(value).removesuffix(own) for name, value in each.items() if name not in ("name", "content")}
        found.add(json.dumps(kept, sort_keys=True))
    return found


def _units(whole: Mapping[str, Any]) -> set[str]:
    return {each["name"] for each in whole["units"]}


def plan_of(said: str, folder: Path, version: str) -> Plan:
    """The plan PLANS printed for version in folder, read from its whole plan; Refused where a unit's name, a tree's
    path or a unit restarted is not of its form, or its purelib is not in folder's environment."""
    try:
        plan = _parsed(json.loads(said))
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Refused(f"{version}'s plan is not one JSON object of its form: nothing is installed.") from None
    environment = os.path.realpath(folder / ENVIRONMENT)
    formed = all(
        isinstance(unit, str) and names.is_unit(unit) and isinstance(text, str) for unit, text in plan.units.items()
    )
    formed &= all(isinstance(each, str) and TREE_FILE.fullmatch(each) for each in plan.tree)
    formed &= all(isinstance(each, str) and each in plan.units and "@." not in each for each in plan.restarted)
    if not formed or not os.path.realpath(plan.purelib).startswith(environment + os.sep):
        raise Refused(f"{version}'s plan names a unit, a file or a folder out of its form: nothing is installed.")
    return plan


def _parsed(found: Any) -> Plan:
    """The Plan of PLANS' answer found; KeyError, TypeError or AttributeError where it is not of its shape."""
    whole = found["whole"]
    units = {each["name"]: each["content"] for each in whole["units"]}
    tree = tuple(str(each["path"]).removeprefix(f"{names.TREE}/") for each in whole["tree"])
    return Plan(units, tree, tuple(whole["restarted"]), Path(found["purelib"]), whole)


def _run(place: Place) -> str:
    """The file system /run lies on, by the kernel's table of mounts, as the role reads it with findmnt; Refused where
    the table cannot be read or names none."""
    found: dict[str, str] = {}
    try:
        lines = place.mounts.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise Refused(f"{place.mounts} cannot be read ({error.strerror}), so where /run lies is unknown.") from None
    for line in lines:
        mount, _, filesystem = line.partition(" - ")
        fields = mount.split()
        if len(fields) > 4 and fields[4] in ("/", RUN) and filesystem.split():
            found[fields[4]] = filesystem.split()[0]
    if not found:
        raise Refused(f"{place.mounts} names no file system /run lies on.")
    return found.get(RUN) or found["/"]


def _inputs(place: Place) -> dict[str, Any]:
    """Every input of a release's plan but its release, systemd's version and the file system /run lies on, which the
    updater reads itself, as the role last wrote them into place.inputs by their names; Refused where that file is not
    root's alone or names no control VM."""
    _file(place, place.inputs, "no release's plan is applied")
    try:
        given = json.loads(place.inputs.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        given = None
    if not isinstance(given, dict) or not isinstance(given.get("name"), str):
        raise Refused(f"{place.inputs} names no control VM: nothing is changed.")
    return given


def _systemd(place: Place) -> int:
    status, said = place.systemctl("--version")
    found = SYSTEMD.match(said) if status == 0 else None
    if found is None:
        raise Refused("systemctl --version did not say which systemd runs, for which a release's units are written.")
    return int(found.group(1))


def _applied(place: Place, folder: Path, plan: Plan, forward: bool) -> None:
    """plan applied for the release in folder, each file root's and INSTALLED where it differs, by one rename, once
    every source and folder is root's alone: the tree's files from its lib/, the .pth that puts its lib/ on its path,
    its signers file where forward (a step back trusts no key the newer release retired), then each unit, systemd
    reloaded where it holds an older text of one (a template's instances load its file as it is then)."""
    _alone(place, place.tree)
    for relative in plan.tree:
        for parent in reversed(Path(relative).parents[:-1]):
            _made(place, place.tree / parent)
    writes = [(place.tree / each, _source(place, folder / "lib" / each)) for each in plan.tree]
    writes.append((plan.purelib / LIB_PATH, f"{folder}/lib\n".encode()))
    if forward:
        writes.append((place.signers, _source(place, folder / names.SIGNERS_NAME)))
    writes += [(place.units / unit, text.encode()) for unit, text in plan.units.items()]
    for parent in dict.fromkeys(path.parent for path, _ in writes):
        _alone(place, parent)
    for path, body in writes:
        _installed(place, path, body)
    status, said = place.systemctl(*LOADED, *(unit for unit in plan.units if "@." not in unit))
    if status:
        raise Refused(f"systemctl show ended with exit {status}, so whether systemd holds an older unit is unknown.")
    if "yes" in said.split():
        _act(place, "daemon-reload")


def _source(place: Place, path: Path) -> bytes:
    _file(place, path, "nothing is installed")
    with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC), "rb") as source:
        return source.read()


def _installed(place: Place, path: Path, body: bytes) -> bool:
    """Whether path was written with body, root's and INSTALLED, in its folder, opened without following a link."""
    folder = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        return _replaced(folder, path.name, body, (place.owner, place.group, INSTALLED))
    finally:
        os.close(folder)


def _restarted(place: Place, plan: Plan) -> None:
    """Each unit plan restarts that runs a process started before its unit was written, in plan's order, by one
    try-restart, as the role does: none is stopped and started, which would empty the key holder's descriptors."""
    stale = []
    for unit in plan.restarted:
        status, said = place.systemctl("show", unit, *STARTED)
        if status:
            raise Refused(f"systemctl show {unit} ended with exit {status}, so whether it runs its unit is unknown.")
        shown = {key: value for key, _, value in (line.partition("=") for line in said.splitlines())}
        started = shown.get("ExecMainStartTimestamp", "")
        at = int(started[1:]) if re.fullmatch(r"@[0-9]{1,12}", started) else 0
        if shown.get("ActiveState") == "active" and int(os.lstat(place.units / unit).st_mtime) > at:
            stale.append(unit)
    if stale:
        _act(place, "try-restart", *stale)


def _run_from(place: Place) -> set[str]:
    """The releases a unit of the product's under place.units names a folder of, which the prune keeps."""
    named = re.compile(rf"{re.escape(str(place.releases))}/([^/\s]+)/")
    found: set[str] = set()
    for each in _listed(place.units):
        if names.is_unit(each.name) and each.is_file():
            with contextlib.suppress(OSError, UnicodeDecodeError):
                found.update(named.findall(each.read_text(encoding="utf-8")))
    return found


def _marked(place: Place, before: str, version: str) -> None:
    staged = place.releases / f"{PENDING}.{os.getpid()}"
    staged.write_text(json.dumps({"from": before, "to": version}) + "\n", encoding="utf-8")
    os.replace(staged, place.releases / PENDING)


def _pending(place: Place) -> str | None:
    """The release an update a crash cut short was made from, which it keeps; None where none was cut short."""
    try:
        found = json.loads((place.releases / PENDING).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    before = found.get("from") if isinstance(found, dict) else None
    return before if isinstance(before, str) and RELEASE.match(before) else None


def _git(signers: Path, *words: str) -> list[str]:
    """git with words, no hook run, its verifiers pinned: SSH's to ssh-keygen and the file signers, every other to one
    that refuses."""
    pinned = [f"gpg.ssh.allowedSignersFile={signers}", "gpg.format=ssh", "gpg.ssh.program=ssh-keygen"]
    pinned += [f"{each}={REFUSING}" for each in ("gpg.program", "gpg.openpgp.program", "gpg.x509.program")]
    pinned += ["core.hooksPath=/dev/null", "core.fsmonitor=false"]
    return ["git", *[word for each in pinned for word in ("-c", each)], *words]


def _fetched(place: Place, tag: str, repository: str, folder: Path) -> None:
    """folder made whole from a fresh clone of tag: checked before anything is checked out, renamed into place, its
    environment synced there, and its record written last; nothing of it left where a step fails."""
    for left in [*place.releases.glob(f".{tag}.*"), folder]:
        _removed(left)
    staging = place.releases / f".{tag}.{os.getpid()}"
    try:
        clone = ["clone", "--no-local", "--no-checkout", "--depth", "1", "--branch", tag, "--", repository]
        _out(_git(place.signers, *clone, str(staging)), place.releases, f"git clone of {tag}")
        head = _checked(place, staging, tag)
        _out(_git(place.signers, "checkout", "--quiet", "--force", "--detach", head), staging, "git checkout")
        os.rename(staging, folder)
        _synced(place, folder, tag, repository)
    except BaseException:
        _removed(staging)
        _removed(folder)
        raise


def _kept(place: Place, folder: Path, tag: str) -> None:
    """A kept release checked again: everything in it root's alone, its tag, its HEAD and its tracked files as the tag
    has them."""
    _whole(place, folder)
    _checked(place, folder, tag)
    changed = _out(_git(place.signers, "status", "--porcelain", "--untracked-files=no"), folder, "git status")
    if changed.strip():
        raise Refused(f"{folder} has files changed from its tag {tag}: {_plain(changed)}")


def _whole(place: Place, folder: Path) -> None:
    """Nothing where folder, no link, and everything in it are root's alone, and its Python's real path lies in it or
    in place.pythons, each folder down to it root's alone too, before root runs anything of it."""
    if folder.is_symlink():
        raise Refused(f"{folder} is a link, which the updater does not follow.")
    _alone(place, folder)
    for top, folders, files in os.walk(folder):
        for name in (*folders, *files):
            _alone(place, Path(top) / name, link=True)
    python, pythons = (folder / ENVIRONMENT / "bin" / "python").resolve(), place.pythons.resolve()
    if python.is_relative_to(folder.resolve()):
        return
    if not python.is_relative_to(pythons):
        raise Refused(f"{folder}'s Python lies outside it and {place.pythons}: the updater runs nothing of it.")
    _alone(place, python, link=True)
    for each in python.parents[: len(python.relative_to(pythons).parts)]:
        _alone(place, each)


def _checked(place: Place, tree: Path, tag: str) -> str:
    """The commit tree's HEAD is at, where it is tag's and tag passes `verified`; Refused otherwise."""
    head = _out(["git", "rev-parse", "--verify", "HEAD"], tree, "git rev-parse HEAD").strip()
    tagged = _out(["git", "rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}"], tree, f"git rev-parse {tag}")
    if head != tagged.strip():
        raise Refused(f"{tree} is not at the tag {tag}.")
    verified(place, tree, tag)
    return head


def verified(place: Place, tree: Path, tag: str) -> None:
    """Nothing where tree's annotated tag `tag` carries that name in its own object and an SSH signature by a key the
    signers file allows under git's namespace, by `git verify-tag`; Refused otherwise, or where the file is not root's
    alone. The refusals of the base's check (lib/claude_vm/cli/release.py)."""
    _file(place, place.signers, "no release is checked")
    ref = f"refs/tags/{tag}"
    status, payload, err = _call(_git(place.signers, "cat-file", "tag", ref), tree)
    if status != 0:
        raise Refused(f"The tag {tag} is no annotated tag: git cat-file said {_said(err, status)}.")
    if _block(payload) != SSH_ARMOUR:
        raise Refused(f"The tag {tag} carries no SSH signature: a release is signed with an SSH key.")
    status, out, err = _call(_git(place.signers, "verify-tag", "-v", ref), tree)
    if status != 0:
        allowed = f"a key {place.signers} allows"
        raise Refused(f"The tag {tag} is no release signed by {allowed}: git verify-tag said {_said(err, status)}.")
    named = _named(out.decode(errors="replace"))
    if named != tag:
        signed = _plain(named) or "nothing"
        raise Refused(f"The tag {tag} is a signed tag named {signed}: a release is checked by its name.")


def _file(place: Place, path: Path, nothing: str) -> None:
    """Nothing where path is a file, no link, place.owner's and writable by no group or other; Refused, saying nothing,
    otherwise."""
    try:
        found = os.lstat(path)
    except OSError as error:
        raise Refused(f"{path} cannot be read ({error.strerror}): {nothing}.") from None
    if not stat.S_ISREG(found.st_mode) or found.st_uid != place.owner or found.st_mode & 0o022:
        raise Refused(f"{path} is not a file of the updater's own that no other may write: {nothing}.")


def _alone(place: Place, path: Path, link: bool = False) -> None:
    """Nothing where path is place.owner's and writable by no group or other, a folder unless link allows a link;
    Refused otherwise, before anything of it is used."""
    try:
        found = os.lstat(path)
    except OSError as error:
        raise Refused(f"{path} cannot be read ({error.strerror}).") from None
    linked = stat.S_ISLNK(found.st_mode)
    if found.st_uid != place.owner or (not linked and found.st_mode & 0o022) or (linked and not link):
        raise Refused(f"{path} is not root's alone, writable by no other: the updater uses nothing of it.")
    if not link and not stat.S_ISDIR(found.st_mode):
        raise Refused(f"{path} is no folder.")


def _made(place: Place, path: Path) -> None:
    if not os.path.lexists(path):
        path.mkdir(mode=0o755, parents=True)
    _alone(place, path)


def _block(payload: bytes) -> bytes:
    opened = [each for each in payload.split(b"\n") if each.startswith(ARMOUR)]
    return opened[-1] if opened else b""


def _named(payload: str) -> str:
    for each in payload.split("\n"):
        if not each:
            break
        if each.startswith("tag "):
            return each.removeprefix("tag ")
    return ""


def _synced(place: Place, folder: Path, tag: str, repository: str) -> None:
    """folder's environment built by the uv its lock holds, from its lock, uv's UV_LOCK of it removed and folder then
    whole by _whole before root runs anything of it for its record, written last: its version, its repository, and its
    store's path and format as its own Python answers READS."""
    _made(place, place.pythons)
    _made(place, place.cache)
    uv = fetched_uv(folder)
    env = {**_uv(place), "UV_PROJECT_ENVIRONMENT": str(folder / ENVIRONMENT)}
    argv = [str(uv), "sync", "--locked", "--no-default-groups", "--group", GROUP, "--compile-bytecode"]
    _out([*argv, "--managed-python", "--python", PYTHON, "--project", str(folder)], folder, "uv sync", env, SYNC)
    (folder / ENVIRONMENT / UV_LOCK).unlink(missing_ok=True)
    _whole(place, folder)
    python = folder / ENVIRONMENT / "bin" / "python"
    said = _out([str(python), "-I", "-c", READS, str(folder / "lib")], folder, f"What {tag} keeps")
    try:
        reads = json.loads(said)
        if not (isinstance(reads, dict) and isinstance(reads.get("store"), str) and _number(reads.get("format"))):
            raise ValueError
    except ValueError:
        raise Refused(f"{tag}'s Python did not say where its store is and at which format.") from None
    record = {"version": tag, "repository": repository, "store": reads["store"], "format": reads["format"]}
    written = folder / f".{RECORD}.{os.getpid()}"
    written.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    os.replace(written, folder / RECORD)


def fetched_uv(folder: Path) -> Path:
    """The uv of folder's uv.lock for this machine, fetched over SCHEMES and held to the lock's SHA-256, made folder's
    UV; Refused where the lock names none or the bytes differ."""
    try:
        lock = tomllib.loads((folder / "uv.lock").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        raise Refused(f"{folder}'s uv.lock cannot be read.") from None
    url, digest = _wheel(lock, os.uname().machine)
    if urlsplit(url).scheme not in SCHEMES:
        raise Refused(f"uv.lock names uv at {_plain(url)}, which is not fetched over {' or '.join(SCHEMES)}.")
    import urllib.request

    try:
        with urllib.request.urlopen(url, timeout=FETCH) as response:
            body = response.read(MOST + 1)
    except OSError as error:
        raise Refused(f"uv was not fetched from {_plain(url)}: {_plain(str(error))}.") from None
    if len(body) > MOST or hashlib.sha256(body).hexdigest() != digest:
        raise Refused(f"uv from {_plain(url)} is not the one uv.lock holds by its SHA-256.")
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as wheel:
            member = next(each for each in wheel.namelist() if re.fullmatch(r"[^/]+\.data/scripts/uv", each))
            program = wheel.read(member)
    except (zipfile.BadZipFile, StopIteration):
        raise Refused(f"uv from {_plain(url)} holds no uv program.") from None
    target = folder / UV
    target.write_bytes(program)
    target.chmod(0o755)
    return target


def _wheel(lock: dict[str, Any], machine: str) -> tuple[str, str]:
    for package in lock.get("package", []):
        if not isinstance(package, dict) or package.get("name") != "uv":
            continue
        for wheel in package.get("wheels", []):
            url, hashed = str(wheel.get("url", "")), str(wheel.get("hash", ""))
            tags = url.rpartition("/")[2].removesuffix(".whl").rpartition("-")[2].split(".")
            if hashed.startswith("sha256:") and any(
                each.startswith("manylinux") and each.endswith(f"_{machine}") for each in tags
            ):
                return url, hashed.removeprefix("sha256:")
    raise Refused(f"uv.lock names no uv for Linux on {_plain(machine)} with its SHA-256.")


def aside(store: Path, number: int) -> Path:
    """The copy of store at format number, as the store makes it before a migration (control/service/store.py)."""
    return store.with_name(f"{store.stem}.v{number}{store.suffix}")


def _restoring(target: dict[str, Any]) -> bool:
    """Whether the store is at a later format than target's, so its copy at target's format is put back; Refused where
    it is and no such copy is kept."""
    store, reads = Path(target["store"]), target["format"]
    found = store_format(store)
    if found is None or found <= reads:
        return False
    if store_format(aside(store, reads)) != reads:
        raise Refused(
            f"{store} is at format {found}, which {target['version']} does not read, and no copy at its format {reads}"
            " is kept: the way back is forward."
        )
    return True


def store_format(path: Path) -> int | None:
    """The user_version of the SQLite file at path, read from its header by descriptor; None where there is no file."""
    with _folder(path.parent) as folder:
        handle = None if folder is None else _opened(folder, path.name)
        if handle is None:
            return None
        try:
            return _header(handle, path)
        finally:
            os.close(handle)


@contextlib.contextmanager
def _folder(path: Path) -> Generator[int | None]:
    """path's folder as a descriptor, never opened through a link at its name; None where there is none."""
    try:
        handle = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        handle = None
    except OSError as error:
        raise Refused(f"{path} is no folder the updater opens ({error.strerror}).") from None
    try:
        yield handle
    finally:
        if handle is not None:
            os.close(handle)


def _opened(folder: int, name: str) -> int | None:
    """name in folder opened to read, never through a link and held to a regular file; None where there is none."""
    try:
        handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=folder)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise Refused(f"{name} is no file the updater reads ({error.strerror}).") from None
    if not stat.S_ISREG(os.fstat(handle).st_mode):
        os.close(handle)
        raise Refused(f"{name} is no regular file.")
    return handle


def _header(handle: int, path: Path) -> int:
    head = os.pread(handle, 100, 0)
    if len(head) < 100 or not head.startswith(b"SQLite format 3\x00"):
        raise Refused(f"{path} is no SQLite file.")
    return int.from_bytes(head[60:64], "big")


def _restore(store: Path, number: int, service: int) -> None:
    """store replaced by its copy at format number within its folder, by descriptors alone and never through a link:
    refused while store's journal stands, a write cut short; what a crash left removed, a new file made 0600, given
    store's owner and mode, filled and synced, then one rename."""
    with _folder(store.parent) as folder:
        if folder is None:
            raise Refused(f"{store.parent} is gone: nothing was put back.")
        journal = f"{store.name}-journal"
        if _stands(folder, journal):
            raise Refused(f"{journal} stands beside {store}, a write cut short: nothing was put back.")
        _swept(folder, store.name)
        staged = f".{store.name}.{os.getpid()}"
        _staged(folder, store, number, staged, service)
        try:
            os.rename(staged, store.name, src_dir_fd=folder, dst_dir_fd=folder)
        except OSError:
            os.unlink(staged, dir_fd=folder)
            raise
        with contextlib.suppress(OSError):
            os.fsync(folder)


def _stands(folder: int, name: str) -> bool:
    try:
        os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return True


def _left_swept(store: Path) -> None:
    with _folder(store.parent) as folder:
        if folder is not None:
            _swept(folder, store.name)


def _swept(folder: int, name: str) -> None:
    """The copies of name a crash left in folder removed, each a regular file of that form."""
    left = re.compile(rf"\.{re.escape(name)}\.[0-9]+\Z")
    for each in os.listdir(folder):
        if left.match(each) and stat.S_ISREG(os.stat(each, dir_fd=folder, follow_symlinks=False).st_mode):
            os.unlink(each, dir_fd=folder)


def _staged(folder: int, store: Path, number: int, staged: str, service: int) -> None:
    live = kept = None
    try:
        live = _opened(folder, store.name)
        kept = _opened(folder, aside(store, number).name)
        if live is None or kept is None:
            raise Refused(f"{store} or its copy at format {number} is gone: nothing was put back.")
        owner, copy = os.fstat(live), os.fstat(kept)
        if {owner.st_uid, copy.st_uid} != {service} or {owner.st_nlink, copy.st_nlink} != {1}:
            raise Refused(f"{store} and its copy are not the service's own, one link each: nothing was put back.")
        if _header(kept, store) != number:
            raise Refused(f"The copy of {store} is not at format {number}: nothing was put back.")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
        try:
            made = os.open(staged, flags, 0o600, dir_fd=folder)
        except FileExistsError:
            raise Refused(f"Something is at {staged} beside {store}: nothing was put back.") from None
        try:
            os.fchown(made, owner.st_uid, owner.st_gid)
            os.fchmod(made, stat.S_IMODE(owner.st_mode) & 0o777)
            _copied(kept, made)
            os.fsync(made)
        except BaseException:
            os.unlink(staged, dir_fd=folder)
            raise
        finally:
            os.close(made)
    finally:
        for handle in (live, kept):
            if handle is not None:
                os.close(handle)


def _copied(source: int, target: int) -> None:
    offset = 0
    while chunk := os.pread(source, CHUNK, offset):
        offset += len(chunk)
        view = memoryview(chunk)
        while view:
            view = view[os.write(target, view) :]


def switch(place: Place, tag: str) -> None:
    """place.current made a link to tag's folder by one rename of a link made beside the releases."""
    staged = place.releases / f".link.{os.getpid()}"
    staged.unlink(missing_ok=True)
    os.symlink(place.releases / tag, staged)
    os.replace(staged, place.current)


def _record(folder: Path) -> dict[str, Any] | None:
    """folder's release record where it is whole and names folder's own release; None otherwise."""
    try:
        found = json.loads((folder / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(found, dict) or not all(isinstance(found.get(key), str) for key in ("version", "repository")):
        return None
    if not isinstance(found.get("store"), str) or not _number(found.get("format")):
        return None
    return found if Path(os.path.realpath(folder)).name == found["version"] else None


def _number(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _listed(folder: Path) -> list[Path]:
    try:
        return list(folder.iterdir())
    except OSError:
        return []


def _removed(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def order(tag: str) -> tuple[tuple[int, ...], int, tuple[tuple[int, int | str], ...]]:
    """tag's place among releases as semver orders them, as the base's install orders them (cli/install.py)."""
    pre = tag.partition("-")[2]
    named = tuple((0, int(each)) if each.isdigit() else (1, each) for each in pre.split(".")) if pre else ()
    numbers = tuple(int(part) for part in tag.removeprefix("v").split("-", 1)[0].split("."))
    return numbers, 0 if pre else 1, named


def _newer(tag: str, running: str) -> bool:
    """Whether tag is newer than running; Refused where either is no release tag, which no order places."""
    for each in (tag, running):
        if not RELEASE.match(each):
            raise Refused(f"{_plain(each)} is no release tag the updater can order: ask for one by its tag, as v1.2.3.")
    return order(tag) > order(running)


def _said(err: bytes, status: int) -> str:
    return _plain(err.decode(errors="replace")) or f"nothing, and ended with exit {status}"


def _plain(text: str) -> str:
    flat = " ".join("".join(each if each.isprintable() else " " for each in text).split())
    return flat if len(flat) <= SAID else flat[: SAID - 3] + "..."


if __name__ == "__main__":
    sys.exit(main())
