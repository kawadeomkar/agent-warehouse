"""The updater (lib/claude_vm/control/updater/updater.py; docs/architecture/engine/11-control.md §16.11).

Against releases that are tags of a bare repository the test makes, signed with an Ed25519 key the test makes, and
folders of the test's own in place of /opt, /etc and systemd: a newer signed release is cloned afresh, checked, built by
the uv its lock holds to a SHA-256, whole by its own walk once uv's lock of its environment is gone, and switched to by
one link with the release before kept, two at most; going back switches to the kept release with nothing fetched, and
puts back the store's copy at the format that release reads where the store's format changed since, by descriptor and
never through a link, the service and its sockets stopped first. A tag signed by another key, an older signed tag under
a newer name, an older release not kept, a kept release changed or not root's alone, a job starting, running or stopping
(unless told to wait, and asked again before the switch, with the job socket stopped until the units' reload, so a job
started at the switch is refused as a busy controller), a second request at once, a signers file another may write, a uv
whose bytes are not the lock's and a store changed with no copy kept are each refused, nothing switched; an update a
crash cut short is finished by the next. A request is held to its one form and never said back, and taken from the
service's account alone. The updater runs on the distribution's python3 -I -S with the standard library alone, reads
names.py by its path, and names a release and orders releases as the base's install does. The key files sshd reads are
written from the service's lines, each line held to its one form by the check read by its path first from a tree root's
alone and from its source alone, each file root's, its account's group's and 0640 before one rename, the jump's first,
an equal file left; a second such request at once is refused, and an update under way holds none. Each lock is a file
only root may open, never a folder another may read. control's first install (card L18b) takes the computer's release
by its tag, checked and synced as an update's, runs the release's own role by its own ansible-playbook and switches
once; run again it changes nothing, finishes a stop at each step, takes the newer of the computer's and current's, and
refuses an update cut short, another's tag, a failed role and a request out of its form. And review 560's: the tag
checked against the computer's signers whatever the machine's file holds, a kept release changed refused, the lock, a
job, two interfaces, the role making current, and no first install once the hand-over's mark stands. And X74a's: each
release carries every package the add-on imports, a function's own import too.
"""

from __future__ import annotations

import ast
import asyncio
import base64
import contextlib
import dataclasses
import errno
import fcntl
import functools
import hashlib
import importlib.machinery
import importlib.metadata
import importlib.util
import io
import json
import marshal
import os
import platform
import pwd
import re
import shlex
import shutil
import signal
import socket
import stat
import string
import struct
import subprocess
import sys
import sysconfig
import tempfile
import time
import types
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType

import pytest
import tomllib
from harness import GIT_ENV, REPO, load_module
from hypothesis import example, given, settings
from hypothesis import strategies as st

from claude_vm.cli import install
from claude_vm.control import handover, names
from claude_vm.control.job import status_read, units
from claude_vm.control.service import admission, api, keyfiles, starter
from claude_vm.control.service import jobs as service_jobs
from claude_vm.control.service import store as service_store
from claude_vm.control.updater import updater
from claude_vm.fleet import record
from claude_vm.schema import patterns

UPDATER = REPO / "lib" / "claude_vm" / "control" / "updater" / "updater.py"
PRINCIPAL = "releases@agent-warehouse"
LATER = "CREATE TABLE later (id INTEGER PRIMARY KEY) STRICT;"
JOB = names.JOB_UNIT.replace("@", "@a1b2")
LISTING = ("list-units", "--all", "--type=service", "--plain", "--no-legend")
UNITS = (names.API_SOCKET_UNIT, names.PAGE_SOCKET_UNIT, names.SERVICE_UNIT)
VERSION, RELOAD = ("--version",), ("daemon-reload",)
STILL = "A job still runs after 0.05 s of waiting: nothing was done."
NAME = "control.tailnet.ts.net"
SYSTEMD = "systemd 255 (255.4-1ubuntu8)\n+PAM +AUDIT\n"
RESTARTED = (names.SSH_AGENT_UNIT, names.SERVICE_UNIT, names.KEYS_UNIT)
PYTHON = f"python{sys.version_info.major}.{sys.version_info.minor}"
RUN_FROM = "ExecStart={run} -I -m claude_vm.control.service.main --name {name} --release {release} {systemd}\n"
PLANNED = {
    names.SSH_AGENT_UNIT: "ExecStart=/usr/bin/ssh-agent -D\n",
    names.SERVICE_UNIT: RUN_FROM,
    names.KEYS_UNIT: "ExecStart={run} -I -m claude_vm.control.keys.main\n",
    names.JOB_UNIT: "ExecStart={run} -I -m claude_vm.control.job.main\n",
}
LOADED = (*updater.LOADED, *(unit for unit in PLANNED if "@." not in unit))
SHOWN = tuple(("show", unit, *updater.STARTED) for unit in RESTARTED)
STARTED = ("start", *UNITS)
CLOSED, OPENED = ("stop", names.JOB_SOCKET_UNIT), ("start", names.JOB_SOCKET_UNIT)
TREE = ("claude_vm/__init__.py", "claude_vm/control/__init__.py", "claude_vm/control/updater/updater.py")
INSTALL = (
    "from pathlib import Path\n"
    f"UNITS, TREE, RESTARTED = {PLANNED!r}, {list(TREE)!r}, {list(RESTARTED)!r}\n"
    f"ROOT, SYSTEM = {names.TREE!r}, {updater.SYSTEM_UNITS!r}\n"
    "FILES, STARTED, DROPPED, MODE = [], [], [], '0644'\n"
    "def plan(release, systemd, **given):\n"
    "    folder = f'{Path(__file__).parents[4]}/{release}'\n"
    "    told = {'run': f'{folder}/.venv/bin/python', 'name': given['name'], 'release': release, 'systemd': systemd}\n"
    "    units = [(unit, text.format(**told)) for unit, text in UNITS.items() if unit not in DROPPED]\n"
    "    made = [{'name': unit, 'path': f'{SYSTEM}/{unit}', 'content': text} for unit, text in units]\n"
    "    tree = [{'src': f'{folder}/lib/{each}', 'path': f'{ROOT}/{each}', 'mode': MODE} for each in TREE]\n"
    "    restarted = [unit for unit in RESTARTED if unit not in DROPPED]\n"
    "    whole = {'units': made, 'tree': tree, 'restarted': restarted, 'release': folder, 'inputs': given}\n"
    "    return {**whole, 'files': FILES, 'started': STARTED}\n"
)
PLAYBOOK = "ansible-playbook"
# A release's ansible-playbook as the first install runs it: what it was given, put in played beside it, and the recap
# of a run whose count of changes and exit status are those files' beside it; where role-links names current, current
# made a link to the release where none is, as the real role's task does.
PLAY = (
    "import json, os, sys\n"
    "from pathlib import Path\n"
    "here = Path(__file__).parent\n"
    "given = json.loads(Path(sys.argv[sys.argv.index('-e') + 1][1:]).read_text())\n"
    "config = next(Path(sys.argv[-1]).parent.glob('*.cfg')).read_text()\n"
    "seen = {'argv': sys.argv[1:], 'cwd': os.getcwd(), 'config': config, 'given': given, 'home': os.environ['HOME']}\n"
    "with open(here / 'played', 'a') as played:\n"
    "    played.write(json.dumps(seen) + '\\n')\n"
    "if (here / 'role-links').exists() and not os.path.lexists((here / 'role-links').read_text()):\n"
    "    os.symlink(Path(sys.argv[1]).parents[2], (here / 'role-links').read_text())\n"
    "status = int((here / 'role-exit').read_text()) if (here / 'role-exit').exists() else 0\n"
    "changed = (here / 'role-changed').read_text() if (here / 'role-changed').exists() else '0'\n"
    "print('TASK [controller : a task] ***\\nPLAY RECAP ***')\n"
    "print(f'localhost : ok=5 changed={changed} unreachable=0 failed={int(status != 0)} skipped=0')\n"
    "sys.exit(status)\n"
)
ADDRESS = "192.0.2.30"
MOUNTS = "22 1 0:21 / / rw,relatime - ext4 /dev/sda1 rw\n25 22 0:23 / /run rw,nosuid,nodev - tmpfs tmpfs rw\n"
BRIDGE, JUMP = names.AUTHORIZED_KEYS, names.JUMP_AUTHORIZED_KEYS
WRITING = "Another request writes the key files: ask again when it has ended."


def _public(seed: int) -> str:
    blob = struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", 32) + bytes([seed]) * 32
    return f"ssh-ed25519 {base64.b64encode(blob).decode()}"


DEVICES = (
    keyfiles.Key("laptop1", "computer", _public(1)),
    keyfiles.Key("editor1", "editor", _public(2), ("alpha",)),
    keyfiles.Key("phone1", "computer", _public(3)),
)
FILES = {path: list(lines) for path, lines in keyfiles.files(DEVICES, {"alpha": "192.0.2.3"}.get).files.items()}


def _run(argv: list[str], cwd: Path | None = None) -> str:
    env = {**os.environ, **GIT_ENV}
    return subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=60, check=True).stdout


def _key(where: Path, name: str) -> Path:
    key = where / name
    _run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", str(key)])
    return key


def _line(**request: object) -> bytes:
    return json.dumps(request).encode() + b"\n"


@dataclasses.dataclass
class Host:
    """A controller's folders under the test's own, and the systemctl calls the updater made."""

    root: Path
    place: updater.Place
    calls: list[tuple[str, ...]]
    listed: list[list[tuple[str, str]]]
    failing: list[tuple[str, ...]]
    killing: list[tuple[str, ...]]

    def ask(self, **request: object) -> dict[str, object]:
        return updater.answer(_line(**request), self.place)

    def made(self, tag: str, store: Path, number: int) -> Path:
        """A release folder with a whole record and nothing else, which no git checks: for refusals made before."""
        folder = self.place.releases / tag
        folder.mkdir()
        record = {"version": tag, "repository": str(self.root / "nowhere"), "store": str(store), "format": number}
        (folder / updater.RECORD).write_text(json.dumps(record))
        return folder


def _unasked(*given: object) -> bool:
    raise AssertionError("the jump's sessions are read only where a test stands them in")


@pytest.fixture
def host(tmp_path: Path) -> Iterator[Host]:
    """A controller's folders made as root makes them, writable by no other, and a systemctl that answers list-units in
    its one form with listed, each unit and its state (the last repeats), fails the calls failing names once, and is
    killed once at each call killing names, once done; the jump's account is none, and its proc, journal and end are
    stand-ins, never the machine's own."""
    umask = os.umask(0o022)
    for folder in ("opt/releases", "etc", "keys", "units", "jobs"):
        (tmp_path / folder).mkdir(parents=True)
    (tmp_path / "etc" / names.INPUTS_NAME).write_text(json.dumps({"name": NAME}))
    (tmp_path / "mountinfo").write_text(MOUNTS)
    for each in (*updater.CHECK_IMPORTS, updater.CHECK_IN_TREE):
        (tmp_path / "tree" / each).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / "lib" / each, tmp_path / "tree" / each)
    calls: list[tuple[str, ...]] = []
    listed: list[list[tuple[str, str]]] = []
    failing: list[tuple[str, ...]] = []
    killing: list[tuple[str, ...]] = []
    started, loaded = dict.fromkeys(RESTARTED, 0.0), [0.0]

    def written(unit: str) -> float:
        return (tmp_path / "units" / unit).stat().st_mtime if (tmp_path / "units" / unit).exists() else 0.0

    def shown(unit: str) -> str:
        at = int(written(unit)) - 1 if started[unit] < written(unit) else int(started[unit])
        return f"ActiveState={'active' if started[unit] >= 0 else 'inactive'}\nExecMainStartTimestamp=@{at}\n"

    def systemctl(*words: str) -> tuple[int, str]:
        calls.append(words)
        if words in killing:
            killing.remove(words)
            raise Killed(words[0])
        if words in failing:
            failing.remove(words)
            return 1, "it failed"
        if words == ("--version",):
            return 0, SYSTEMD
        if words[:3] == updater.LOADED:
            return 0, "".join("yes\n" if written(unit) > loaded[0] else "no\n" for unit in words[3:])
        if words[0] == "show":
            return 0, shown(words[1])
        if words[0] == "daemon-reload":
            loaded[0] = time.time()
        for unit in set(words[1:]) & set(started):
            if words[0] == "start" or (words[0] == "try-restart" and started[unit] >= 0):
                started[unit] = time.time()
            elif words[0] == "stop":
                started[unit] = -1.0
        if words[0] != "list-units":
            return 0, ""
        assert words == LISTING
        units = listed.pop(0) if len(listed) > 1 else listed[0] if listed else []
        return 0, "".join(f"{unit} loaded {state} running a unit\n" for unit, state in units)

    place = updater.Place(
        releases=tmp_path / "opt" / "releases",
        current=tmp_path / "opt" / "current",
        signers=tmp_path / "etc" / "release_signers",
        pythons=tmp_path / "opt" / "python",
        cache=tmp_path / "cache" / "uv",
        reboot=tmp_path / "reboot-required",
        systemctl=systemctl,
        nft=updater.REFUSING,
        needrestart=updater.REFUSING,
        firewall=tmp_path / "etc" / "firewall.nft",
        service=os.geteuid(),
        keys=tmp_path / "keys",
        check=tmp_path / "tree" / updater.CHECK_IN_TREE,
        groups=dict.fromkeys(updater.KEY_FILES, os.getegid()),
        units=tmp_path / "units",
        tree=tmp_path / "tree",
        inputs=tmp_path / "etc" / names.INPUTS_NAME,
        mounts=tmp_path / "mountinfo",
        handed=tmp_path / "etc" / names.HANDED_NAME,
        jobs=tmp_path / "jobs",
        group=os.getegid(),
        proc=tmp_path / "proc",
        jump=-1,
        journal=_unasked,
        end=_unasked,
    )
    try:
        yield Host(tmp_path, place, calls, listed, failing, killing)
    finally:
        os.umask(umask)


@dataclasses.dataclass
class Forge:
    """A release's repository: its work tree, its bare origin, the key that signs, and the uv wheel its lock holds."""

    host: Host
    key: Path
    work: Path
    bare: Path
    wheel: Path
    store: Path
    signers: str

    def release(self, tag: str, formats: int, key: Path | None = None, parts: str = "") -> None:
        """tag made in the work tree, signed by key (the forge's own by default), and pushed to the bare origin: its uv
        lock, a store's code of formats, an install.py whose plan names its own folder and ends with parts, and a file
        of the tree and its signers file, each naming the tag."""
        digest = hashlib.sha256(self.wheel.read_bytes()).hexdigest()
        lock = (
            f'version = 1\n\n[[package]]\nname = "uv"\nversion = "0.0.0"\n'
            f'wheels = [{{ url = "{self.wheel.as_uri()}", hash = "sha256:{digest}" }}]\n'
        )
        files = {
            "uv.lock": lock,
            "lib/claude_vm/__init__.py": "",
            "lib/claude_vm/control/__init__.py": "",
            "lib/claude_vm/control/service/__init__.py": "",
            "lib/claude_vm/control/service/store.py": (
                f"from pathlib import Path\nPATH = Path({str(self.store)!r})\nMIGRATIONS = {('x',) * formats!r}\n"
            ),
            "lib/claude_vm/control/install.py": INSTALL + parts,
            "lib/claude_vm/control/updater/updater.py": f"TAG = {tag!r}\n",
            names.SIGNERS_NAME: f"{self.signers}# {tag}\n",
        }
        for path, text in files.items():
            (self.work / path).parent.mkdir(parents=True, exist_ok=True)
            (self.work / path).write_text(text)
        _run(["git", "add", "-A"], self.work)
        _run(["git", "commit", "-q", "--allow-empty", "-m", tag], self.work)
        signing = ["-c", "gpg.format=ssh", "-c", f"user.signingkey={key or self.key}"]
        _run(["git", *signing, "tag", "-s", "-m", f"release {tag}", tag], self.work)
        _run(["git", "push", "-q", str(self.bare), "HEAD:refs/heads/main", f"refs/tags/{tag}"], self.work)

    def install(self, tag: str) -> None:
        """tag installed as a controller's first release is, by the updater's own fetch and switch."""
        updater._fetched(self.host.place, tag, str(self.bare), self.host.place.releases / tag)
        updater.switch(self.host.place, tag)

    def downloads(self, tag: str, body: bytes, key: Path | None = None) -> None:
        """A patch's downloads file committed, tagged tag, signed by key (the forge's own by default) and pushed."""
        (self.work / updater.DOWNLOADS).write_bytes(body)
        _run(["git", "add", "-A"], self.work)
        _run(["git", "commit", "-q", "--allow-empty", "-m", tag], self.work)
        signing = ["-c", "gpg.format=ssh", "-c", f"user.signingkey={key or self.key}"]
        _run(["git", *signing, "tag", "-s", "-m", f"python {tag}", tag], self.work)
        _run(["git", "push", "-q", str(self.bare), f"refs/tags/{tag}"], self.work)


@pytest.fixture(autouse=True)
def suspended(monkeypatch: pytest.MonkeyPatch) -> None:
    """The microseconds this boot has been suspended, held at one second for every test: proc's start times and the
    updater's read of them agree, and CLOCK_BOOTTIME, which updater._slept reads, is Linux's alone."""
    monkeypatch.setattr(updater, "_slept", lambda: 1_000_000)


def _system_python() -> str:
    """The system's own python3 where the updater runs, Linux's; elsewhere the test's own (macOS's /usr/bin/python3 is
    3.9, older than the updater's tomllib). Run with -S, either has the standard library alone."""
    found = shutil.which("python3", path="/usr/bin")
    return found if found and sys.platform == "linux" else sys.executable


@pytest.fixture
def forge(host: Host, monkeypatch: pytest.MonkeyPatch) -> Forge:
    monkeypatch.setattr(updater, "SCHEMES", ("https", "file"))
    key = _key(host.root, "release")
    public = (key.parent / f"{key.name}.pub").read_text().split()
    signers = f'{PRINCIPAL} namespaces="git" {public[0]} {public[1]}\n'
    host.place.signers.write_text(signers)
    host.place.signers.chmod(0o644)
    interpreter = host.place.pythons / "forge" / "bin" / "python"
    interpreter.parent.mkdir(parents=True)
    # The test's Python started by a link beside the path it was run by: a framework build's (macOS's python.org
    # Python, CI's) takes its environment from the path it was started by, never from its argv[0].
    interpreter.write_text('#!/bin/bash\nexec -a "$0" "$(dirname "$0")/base-python" "$@"\n')
    interpreter.chmod(0o755)
    (interpreter.parent / "base-python").symlink_to(sys.executable)
    uv = (
        f'#!/bin/sh\nset -eu\nE="$UV_PROJECT_ENVIRONMENT"\nmkdir -p "$E/bin" "$E/lib/{PYTHON}/site-packages"\n'
        f'ln -sf "$UV_PYTHON_INSTALL_DIR/forge/bin/python" "$E/bin/python"\n'
        f'ln -sf {shlex.quote(sys.executable)} "$E/bin/base-python"\n'
        f'printf "home = %s\\n" {shlex.quote(os.path.dirname(os.path.realpath(sys.executable)))} > "$E/pyvenv.cfg"\n'
        'printf \'%s\\n\' "$*" > "$UV_PROJECT_ENVIRONMENT/synced"\n'
        f'cp {shlex.quote(str(host.root / PLAYBOOK))} "$E/bin/{PLAYBOOK}"\n'
        ': > "$E/.lock"\nchmod 666 "$E/.lock"\n'
    )
    standing = f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -I {host.root / "play.py"} "$0" "$@"\n'
    (host.root / PLAYBOOK).write_text(standing)
    (host.root / PLAYBOOK).chmod(0o755)
    (host.root / "play.py").write_text(PLAY)
    wheel = host.root / f"uv-0.0.0-py3-none-manylinux_2_17_{platform.machine()}.whl"
    with zipfile.ZipFile(wheel, "w") as packed:
        packed.writestr("uv-0.0.0.data/scripts/uv", uv)
    bare, work = host.root / "origin.git", host.root / "work"
    _run(["git", "init", "-q", "--bare", str(bare)])
    _run(["git", "init", "-q", "-b", "main", str(work)])
    return Forge(host, key, work, bare, wheel, host.root / "state" / "store.sqlite", signers)


def _on(host: Host, tag: str, signed: str = "") -> None:
    """Every unit of tag's plan runs from tag's folder, the tree's files are tag's, its environment's .pth puts its lib/
    on its path, and the signers file is signed's (tag's by default), each root's and 0644, and the prune left it."""
    folder = host.place.releases / tag
    given = {"run": f"{folder}/.venv/bin/python", "name": NAME, "release": tag, "systemd": 255}
    units = {each.name: each.read_text() for each in host.place.units.iterdir()}
    assert units == {unit: text.format(**given) for unit, text in PLANNED.items()}, tag
    purelib = folder / updater.ENVIRONMENT / "lib" / PYTHON / "site-packages"
    pairs = [(host.place.tree / each, folder / "lib" / each) for each in TREE]
    pairs.append((host.place.signers, host.place.releases / (signed or tag) / names.SIGNERS_NAME))
    assert all(made.read_bytes() == source.read_bytes() for made, source in pairs), tag
    assert (purelib / updater.LIB_PATH).read_text() == f"{folder}/lib\n"
    made = [*(made for made, _ in pairs), purelib / updater.LIB_PATH, *host.place.units.iterdir()]
    assert {stat.S_IMODE(each.stat().st_mode) for each in made} == {0o644}
    assert host.place.current.resolve() == folder.resolve()


def _held_closed(calls: list[tuple[str, ...]], until: tuple[str, ...]) -> None:
    """The host's calls in the switch's order: the job socket stopped before the last listing that found no job
    running, stopped still until until, and open at the end."""
    end = calls.index(until)
    closed = max(at for at, call in enumerate(calls[:end]) if call == CLOSED)
    listing = max(at for at, call in enumerate(calls[:end]) if call == LISTING)
    assert closed < listing and OPENED not in calls[closed:end] and calls[-1] == OPENED, calls


def _unswitched(calls: list[tuple[str, ...]]) -> None:
    """Nothing switched: no reload and no stop among the host's calls."""
    assert RELOAD not in calls and not [call for call in calls if call[0] == "stop"], calls


def _migrated(path: Path, formats: int) -> None:
    """path, the service's store, opened by the store's own code at formats: it copies the file aside to migrate."""

    async def opened() -> None:
        store = await service_store.Store.open(path, (*service_store.MIGRATIONS, LATER)[:formats])
        await store.close()

    path.parent.mkdir(exist_ok=True)
    asyncio.run(opened())


def test_a_release_is_installed_beside_the_last_switched_to_by_its_link_and_gone_back_from(
    forge: Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The road whole: an update fetches, checks, builds, switches and applies the release's plan, restarting each unit
    that runs from it; going back fetches nothing, checks the kept release again, and puts back the store's copy at the
    format it reads, the service and its sockets stopped first, the switch and the plan made before; two are kept."""
    host, releases = forge.host, forge.host.place.releases
    for tag, formats in (("v1.0.0", 1), ("v1.1.0", 2), ("v1.2.0", 2)):
        forge.release(tag, formats)
    forge.install("v1.0.0")
    _migrated(forge.store, 1)
    host.calls.clear()

    assert host.ask(request="update", version="v1.1.0") == {
        "ok": True,
        "said": "v1.1.0 runs; v1.0.0 is kept to go back to.",
    }
    assert host.place.current.resolve() == (releases / "v1.1.0").resolve()
    assert sorted(each.name for each in releases.iterdir()) == [updater.LOCK, "v1.0.0", "v1.1.0"]
    synced = (releases / "v1.1.0" / updater.ENVIRONMENT / "synced").read_text().split()
    assert synced == [
        *("sync", "--locked", "--no-default-groups", "--group", "control", "--compile-bytecode", "--managed-python"),
        *("--python", "3.14", "--project", str(releases / "v1.1.0")),
    ]
    record = json.loads((releases / "v1.1.0" / updater.RECORD).read_text())
    assert record == {"version": "v1.1.0", "repository": str(forge.bare), "store": str(forge.store), "format": 2}
    _held_closed(host.calls, RELOAD)
    assert ("try-restart", *RESTARTED) in host.calls
    _on(host, "v1.1.0")

    _migrated(forge.store, 2)
    assert updater.aside(forge.store, 1).is_file()
    kept, lock = (releases / "v1.0.0").stat().st_ino, releases / "v1.0.0" / "uv.lock"
    lock.chmod(0o664)
    assert "is not root's alone, writable by no other" in str(host.ask(request="update", version="v1.0.0")["said"])
    lock.chmod(0o644)
    text = lock.read_text()
    lock.write_text(text + "\n")
    assert "has files changed from its tag v1.0.0" in str(host.ask(request="update", version="v1.0.0")["said"])
    lock.write_text(text)
    host.calls.clear()
    switched: list[str] = []
    restore = updater._restore

    def restored(store: Path, number: int, service: int) -> None:
        switched.append(host.place.current.resolve().name)
        restore(store, number, service)

    monkeypatch.setattr(updater, "_restore", restored)
    assert host.ask(request="update", version="v1.0.0")["ok"] is True
    assert switched == ["v1.1.0"]
    assert host.place.current.resolve() == (releases / "v1.0.0").resolve()
    assert (releases / "v1.0.0").stat().st_ino == kept
    assert updater.store_format(forge.store) == 1
    _held_closed(host.calls, RELOAD)
    assert host.calls.index(("stop", *UNITS)) < host.calls.index(RELOAD) < host.calls.index(STARTED)
    _on(host, "v1.0.0", signed="v1.1.0")

    assert host.ask(request="update", version="v1.2.0")["ok"] is True
    assert sorted(each.name for each in releases.iterdir()) == [updater.LOCK, "v1.0.0", "v1.2.0"]
    _on(host, "v1.2.0")


def test_a_job_started_at_the_switch_is_refused_as_a_busy_controller_and_the_job_socket_is_open_after(
    forge: Forge, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """X21's finding 2: a job the service starts between the last job check and the units' reload would run the older
    release and then the newer one's ExecStopPost. The job socket is stopped across that window, so the service's own
    start, asked the moment the link moves, finds no socket and is refused controller.busy, its job alive no longer;
    the socket listens again once the update has ended."""
    host = forge.host
    forge.release("v1.0.0", 1)
    forge.release("v1.1.0", 1)
    forge.install("v1.0.0")
    path, jobs = short / "job.sock", short / "jobs"
    (jobs / "j1").mkdir(parents=True)
    jobs.chmod(starter.JOBS_MODE)
    listening: list[socket.socket] = []

    def listen() -> None:
        if listening:
            return
        listener = socket.socket(socket.AF_UNIX)
        listener.bind(str(path))
        listener.listen()
        listening.append(listener)

    def closed() -> None:
        listening.pop().close()
        path.unlink()

    told = host.place.systemctl

    def systemctl(*words: str) -> tuple[int, str]:
        {CLOSED: closed, OPENED: listen}.get(words, lambda: None)()
        return told(*words)

    units = starter.Units(folder=jobs, path=path, keys=short / "keys.sock", wait=0.05)
    switch, said = updater.switch, []

    def switched(*words: object) -> None:
        switch(*words)
        try:
            asyncio.run(units.start("j1", jobs / "j1", "status", {}))
        except (api.Refused, starter.NotStarted) as refused:
            said.append(str(refused))
        said.append(str(asyncio.run(units.alive("j1"))))

    listen()
    host.place = dataclasses.replace(host.place, systemctl=systemctl)
    monkeypatch.setattr(updater, "switch", switched)
    assert host.ask(request="update", version="v1.1.0")["ok"] is True
    assert said == [api.BUSY, "False"]
    assert len(listening) == 1 and path.is_socket()
    listening.pop().close()


def test_a_job_that_runs_at_the_last_listing_is_waited_for_with_the_job_socket_open_a_start_meanwhile_admitted(
    forge: Forge, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 551's M2: the job socket is stopped for the last listing alone. Where a job still runs then, the socket
    is started again and the jobs waited for with it open, so a start the service asks meanwhile reaches it, busy never
    (admitted, its unit's answer the test's to stand in for), then stopped and listed again: the switch follows a
    listing made with it stopped that finds none."""
    host = forge.host
    forge.release("v1.0.0", 1)
    forge.release("v1.1.0", 1)
    forge.install("v1.0.0")
    monkeypatch.setattr(updater, "POLL", 0.0)
    path, jobs = short / "job.sock", short / "jobs"
    (jobs / "j1").mkdir(parents=True)
    jobs.chmod(starter.JOBS_MODE)
    units = starter.Units(folder=jobs, path=path, keys=short / "keys.sock", wait=0.05)
    listening: list[socket.socket] = []
    busy: list[bool] = []
    asked: list[str] = []

    def listen() -> None:
        if listening:
            return
        listener = socket.socket(socket.AF_UNIX)
        listener.bind(str(path))
        listener.listen()
        listening.append(listener)

    def closed() -> None:
        listening.pop().close()
        path.unlink()

    def started() -> None:
        try:
            asyncio.run(units.start("j1", jobs / "j1", "status", {}))
        except (api.Refused, starter.NotStarted) as refused:
            asked.append(type(refused).__name__)

    told = host.place.systemctl

    def systemctl(*words: str) -> tuple[int, str]:
        {CLOSED: closed, OPENED: listen}.get(words, lambda: None)()
        if words == LISTING:
            busy.append(units.busy())
            if len(busy) == 3:
                started()
        return told(*words)

    listen()
    host.place = dataclasses.replace(host.place, systemctl=systemctl)
    host.listed[:] = [[], [(JOB, "active")], [(JOB, "active")], []]
    host.calls.clear()
    assert host.ask(request="update", version="v1.1.0", wait=True)["ok"] is True
    waited = (CLOSED, LISTING, OPENED, LISTING, LISTING, CLOSED, LISTING)
    restarted = ("try-restart", *RESTARTED)
    assert host.calls == [OPENED, LISTING, VERSION, *waited, LOADED, RELOAD, *SHOWN, restarted, OPENED]
    assert busy == [False, True, False, False, True] and asked == ["NotStarted"]
    assert len(listening) == 1 and path.is_socket()
    listening.pop().close()


def test_a_job_still_running_at_wait_s_end_refuses_the_update_with_the_job_socket_open_and_nothing_marked(
    forge: Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 551's M2, all within WAIT: a job found at each listing made with the socket stopped, though none at the
    waits between, refuses the update once WAIT has passed, the socket started again and the mark removed, nothing
    switched; never a wait past WAIT that goes on for as long as jobs come and go."""
    host = forge.host
    forge.release("v1.0.0", 1)
    forge.release("v1.1.0", 1)
    forge.install("v1.0.0")
    monkeypatch.setattr(updater, "WAIT", 0.0)
    monkeypatch.setattr(updater, "POLL", 0.0)
    host.listed[:] = [[], *([[(JOB, "active")], []] * 50)]
    host.calls.clear()
    said = host.ask(request="update", version="v1.1.0", wait=True)
    assert said == {"ok": False, "said": "A job still runs after 0 s of waiting: nothing was done."}
    assert host.calls == [OPENED, LISTING, VERSION, CLOSED, LISTING, OPENED]
    assert host.place.current.resolve().name == "v1.0.0" and not (host.place.releases / updater.PENDING).exists()


def test_a_job_socket_that_does_not_start_again_is_said_beside_the_update_s_own_failure_and_after_its_success(
    forge: Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 551's L6: where the job socket does not start again, a failed update says its own failure first and the
    socket's after it, never in its place; a switch that succeeded says the socket's alone after it, its mark removed,
    never a failed update; and the updater's next request starts the socket first (review 551's L2)."""
    host = forge.host
    forge.release("v1.0.0", 1)
    forge.release("v1.1.0", 1)
    forge.install("v1.0.0")
    unstarted = (
        f"systemctl start {names.JOB_SOCKET_UNIT} ended with exit 1: it failed. No job starts until the updater's next "
        "request starts it first."
    )
    switch = updater.switch

    def full(*_: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(updater, "switch", full)
    host.failing[:] = [OPENED, OPENED]
    said = host.ask(request="update", version="v1.1.0")
    assert said == {"ok": False, "said": f"The updater failed: [Errno 28] No space left on device. {unstarted}"}
    monkeypatch.setattr(updater, "switch", switch)
    host.failing[:] = [OPENED, OPENED]
    host.calls.clear()
    said = host.ask(request="update", version="v1.1.0")
    assert said == {"ok": True, "said": f"v1.1.0 runs; v1.0.0 is kept to go back to. {unstarted}"}
    assert host.calls[-1] == OPENED and updater.report(host.place)["pending"] is False
    host.calls.clear()
    assert host.ask(request="restart")["ok"] is True and host.calls[0] == OPENED


def test_a_job_that_starts_a_crash_and_a_put_back_that_fails_each_leave_a_release_that_reads_its_store(
    forge: Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The windows between steps: a job started during the fetch holds the switch; an update cut short after its switch
    is finished by the next, never "nothing to do"; a stop that fails, a put-back refused at a link planted where its
    copy is made, and a switch that fails, each start again the release that reads the store, which keeps its format,
    and the job socket last."""
    host, releases = forge.host, forge.host.place.releases
    forge.release("v1.0.0", 1)
    forge.release("v1.1.0", 2)
    forge.install("v1.0.0")
    _migrated(forge.store, 1)
    host.calls.clear()
    host.listed[:] = [[], [(JOB, "activating")]]
    assert str(host.ask(request="update", version="v1.1.0")["said"]).startswith(f"A job runs ({JOB})")
    assert host.place.current.resolve().name == "v1.0.0" and not (releases / updater.PENDING).exists()
    assert RELOAD not in host.calls and ("stop", *UNITS) not in host.calls and host.calls[-1] == OPENED

    host.listed[:] = [[]]
    host.failing.append(("try-restart", *RESTARTED))
    assert host.ask(request="update", version="v1.1.0")["ok"] is False
    assert host.place.current.resolve().name == "v1.1.0"
    host.calls.clear()
    assert host.ask(request="update", version="v1.1.0") == {
        "ok": True,
        "said": "v1.1.0 runs; v1.0.0 is kept to go back to.",
    }
    _held_closed(host.calls, STARTED)
    assert host.calls.index(("stop", *UNITS)) < host.calls.index(STARTED)
    assert host.ask(request="update", version="v1.1.0")["said"] == "v1.1.0 is the release that runs: nothing to do."

    _migrated(forge.store, 2)
    host.failing.append(("stop", *UNITS))
    host.calls.clear()
    assert str(host.ask(request="update", version="v1.0.0")["said"]).startswith("systemctl stop")
    assert host.place.current.resolve().name == "v1.1.0" and updater.store_format(forge.store) == 2
    _held_closed(host.calls, ("start", *UNITS))
    assert host.calls.index(("stop", *UNITS)) < host.calls.index(("start", *UNITS))
    planted = forge.store.with_name(f".{forge.store.name}.{os.getpid()}")
    planted.symlink_to(host.root / "made-by-the-updater")
    host.calls.clear()
    answered = host.ask(request="update", version="v1.0.0")
    assert answered == {
        "ok": False,
        "said": f"Something is at {planted.name} beside {forge.store}: nothing was put back.",
    }
    assert host.place.current.resolve().name == "v1.1.0"
    assert updater.store_format(forge.store) == 2 and not (host.root / "made-by-the-updater").exists()
    _held_closed(host.calls, ("start", *UNITS))
    assert host.calls.index(("stop", *UNITS)) < host.calls.index(("start", *UNITS))
    assert not (releases / updater.PENDING).exists()

    planted.unlink()

    def full(*_: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(updater, "switch", full)
    host.calls.clear()
    assert host.ask(request="update", version="v1.0.0")["ok"] is False
    _held_closed(host.calls, ("start", *UNITS))
    assert host.calls.index(("stop", *UNITS)) < host.calls.index(("start", *UNITS))


class Killed(BaseException):
    """The updater killed at a step: no handler of its runs, as none runs under SIGKILL."""


def test_a_crash_at_any_step_of_the_way_back_leaves_a_release_on_a_store_it_takes_and_the_next_update_finishes(
    forge: Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Killed at each step of going back from v1.1.0 (format 2) to v1.0.0 (format 1): the release current names opens
    the store left, its own or an older one, as its service does at its start; report says an update is pending; and
    the next update of v1.0.0, which that service can ask for, finishes it, as one of v1.1.0 does by staying, the copy
    a crash left swept either way."""
    host, formats = forge.host, {"v1.0.0": 1, "v1.1.0": 2}
    forge.release("v1.0.0", 1)
    forge.release("v1.1.0", 2)
    forge.install("v1.0.0")
    _migrated(forge.store, 1)
    assert host.ask(request="update", version="v1.1.0")["ok"] is True

    def after(name: str) -> Callable[[pytest.MonkeyPatch], None]:
        done = getattr(updater, name)

        def killed(*words: object) -> None:
            done(*words)
            raise Killed(name)

        return lambda patched: patched.setattr(updater, name, killed)

    steps: list[tuple[str, Callable[[pytest.MonkeyPatch], None]]] = [
        ("marked", after("_marked")),
        ("stopped", lambda _: host.killing.append(("stop", *UNITS))),
        ("staged", after("_staged")),
        ("put back", after("_restore")),
        ("switched", after("switch")),
        ("applied", after("_applied")),
        ("started", lambda _: host.killing.append(("start", *UNITS))),
    ]
    for step, kill in steps:
        _migrated(forge.store, 2)
        with monkeypatch.context() as patched:
            kill(patched)
            with pytest.raises(Killed):
                host.ask(request="update", version="v1.0.0")
        assert host.calls[-1] != OPENED, step
        current = host.place.current.resolve().name
        assert updater.store_format(forge.store) <= formats[current], step
        _migrated(forge.store, formats[current])
        assert updater.report(host.place)["pending"] is True, step
        host.calls.clear()
        assert host.ask(request="update", version="v1.0.0")["ok"] is True, step
        assert host.calls[0] == host.calls[-1] == OPENED, step
        assert host.place.current.resolve().name == "v1.0.0" and updater.store_format(forge.store) == 1, step
        assert updater.report(host.place)["pending"] is False, step
        assert sorted(each.name for each in forge.store.parent.iterdir()) == ["store.sqlite", "store.v1.sqlite"], step
        assert host.ask(request="update", version="v1.1.0")["ok"] is True, step

    _migrated(forge.store, 2)
    with monkeypatch.context() as patched:
        after("_staged")(patched)
        with pytest.raises(Killed):
            host.ask(request="update", version="v1.0.0")
    assert host.ask(request="update", version="v1.1.0") == {"ok": True, "said": "v1.1.0 runs."}
    assert sorted(each.name for each in forge.store.parent.iterdir()) == ["store.sqlite", "store.v1.sqlite"]


def test_the_prune_keeps_a_release_a_unit_still_runs_from_and_a_plan_unread_switches_nothing(forge: Forge) -> None:
    """A unit file of the product's the plan no longer writes (one a later release renamed) still names the first
    release, which the prune after the second update keeps beside the two; with no control VM's name to read the plan
    for, going back is refused before the switch, nothing marked."""
    host, releases = forge.host, forge.host.place.releases
    for tag in ("v1.0.0", "v1.1.0", "v1.2.0"):
        forge.release(tag, 1)
    forge.install("v1.0.0")
    renamed = host.place.units / names.SERVICE_UNIT.replace(".", "-renamed.")
    renamed.write_text(f"[Service]\nExecStart={releases}/v1.0.0/{updater.ENVIRONMENT}/bin/python -I -m x\n")
    for tag in ("v1.1.0", "v1.2.0"):
        assert host.ask(request="update", version=tag)["ok"] is True
    assert sorted(each.name for each in releases.iterdir()) == [updater.LOCK, "v1.0.0", "v1.1.0", "v1.2.0"]
    host.place.inputs.unlink()
    host.calls.clear()
    said = f"{host.place.inputs} cannot be read (No such file or directory): no release's plan is applied."
    assert host.ask(request="update", version="v1.1.0") == {"ok": False, "said": said}
    assert host.place.current.resolve().name == "v1.2.0" and not (releases / updater.PENDING).exists()
    _unswitched(host.calls)


def _unit(name: object, content: object = "") -> dict[str, object]:
    return {"name": name, "path": f"{updater.SYSTEM_UNITS}/{name}", "content": content}


def _plan(purelib: str = "{environment}/lib/python3.14/site-packages", **changed: object) -> str:
    tree = [{"src": f"/x/lib/{TREE[0]}", "path": f"{names.TREE}/{TREE[0]}", "mode": "0644"}]
    whole = {"units": [_unit(names.SERVICE_UNIT)], "tree": tree, "restarted": [names.SERVICE_UNIT], "files": []}
    return json.dumps({"whole": {**whole, **changed}, "purelib": purelib})


@pytest.mark.parametrize(
    "said",
    [
        _plan(units=[_unit("../../tmp/aw-x.service")]),
        _plan(units=[_unit("ssh.service")]),
        _plan(purelib="/usr/lib/python3/dist-packages"),
    ],
)
def test_a_plan_out_of_its_form_is_refused_before_anything_is_installed(tmp_path: Path, said: str) -> None:
    """The updater writes as root where the plan says: a unit by a name of the product's form alone, a file of the tree
    under claude_vm/ alone, a restart of a unit the plan writes, and the .pth inside the release's environment; each
    read from the whole plan, the one answer of the release's install.plan."""
    environment = tmp_path / updater.ENVIRONMENT
    good = updater.plan_of(_plan().replace("{environment}", str(environment)), tmp_path, "v1.0.0")
    assert good.purelib == environment / "lib" / "python3.14" / "site-packages"
    assert (good.units, good.tree, good.restarted) == ({names.SERVICE_UNIT: ""}, (TREE[0],), (names.SERVICE_UNIT,))
    with pytest.raises(updater.Refused, match="v1.0.0's plan"):
        updater.plan_of(said.replace("{environment}", str(environment)), tmp_path, "v1.0.0")


UNIT_TYPES = ("service", "socket", "timer", "slice")
# A unit, a tree path and a purelib of their form, and each drawn out of it.
PLAN_UNITS = st.builds(
    lambda word, at, kind: f"{names.PREFIX}{word}{at}.{kind}",
    st.from_regex(r"[a-z0-9]{1,4}(-[a-z0-9]{1,4}){0,2}", fullmatch=True),
    st.sampled_from(["", "@"]),
    st.sampled_from(UNIT_TYPES),
)
# The forms a plan's unit and tree file are of, written out here.
UNIT_FORM = rf"{re.escape(names.PREFIX)}[a-z0-9]+(-[a-z0-9]+)*@?\.(service|socket|timer|slice)"
TREE_FORM = r"claude_vm(/[a-z0-9_]+)+\.py"
OFF_UNITS = st.builds(
    lambda head, word, at, kind: f"{head}{word}{at}{kind}",
    st.sampled_from([names.PREFIX, "", "../", "../../tmp/aw-", f"x/{names.PREFIX}", "ssh"]),
    st.text(alphabet="az09-./", min_size=1, max_size=10),
    st.sampled_from(["", "@"]),
    st.sampled_from([f".{kind}" for kind in UNIT_TYPES] + [".conf", "", ".service/x"]),
).filter(lambda unit: not re.fullmatch(UNIT_FORM, unit))
TREE_PATHS = st.lists(st.from_regex(r"[a-z_]{1,6}", fullmatch=True), min_size=1, max_size=3).map(
    lambda parts: "/".join(["claude_vm", *parts]) + ".py"
)
OFF_TREE_PATHS = st.builds(
    lambda head, parts, kind: "/".join([head, *parts]) + kind,
    st.sampled_from(["claude_vm", "", "/etc", "..", "lib"]),
    st.lists(st.sampled_from(["control", "x_1", "..", ".", "", "Up"]), min_size=1, max_size=3),
    st.sampled_from([".py", ".pyc", ""]),
).filter(lambda path: not re.fullmatch(TREE_FORM, path))
PURELIBS = st.sampled_from(["{environment}/lib/python3.14/site-packages", "{environment}/lib"])
OFF_PURELIBS = st.sampled_from(
    ["{environment}", "{environment}x/lib", "{environment}/../lib", "{environment}/./lib/../..",
     "/usr/lib/python3/dist-packages", "lib"]
)  # fmt: skip


@st.composite
def _plans(draw: st.DrawFn, part: str | None) -> str:
    """A whole plan as install.plan answers it, of its form but for part: a unit, a tree file, a restart or the
    purelib drawn out of its form, a restart a template or a unit the plan does not write."""
    units = draw(st.lists(PLAN_UNITS, min_size=1, max_size=3, unique=True))
    tree = draw(st.lists(TREE_PATHS, max_size=3))
    restarted = [each for each in draw(st.lists(st.sampled_from(units), max_size=2, unique=True)) if "@." not in each]
    purelib = draw(OFF_PURELIBS if part == "purelib" else PURELIBS)
    if part == "units":
        units.insert(draw(st.integers(0, len(units))), draw(OFF_UNITS))
    elif part == "tree":
        tree.insert(draw(st.integers(0, len(tree))), draw(OFF_TREE_PATHS))
    elif part == "restarted":
        templates = [each for each in units if "@." in each]
        unwritten = st.sampled_from([names.KEYS_UNIT, names.JOB_UNIT]).filter(lambda unit: unit not in units)
        restarted.append(draw(st.sampled_from(templates) | unwritten if templates else unwritten))
    files = [{"src": "/x/lib/a.py", "path": f"{names.TREE}/{path}", "mode": "0644"} for path in tree]
    whole = {"units": [_unit(name) for name in units], "tree": files, "restarted": restarted, "files": []}
    return json.dumps({"whole": whole, "purelib": purelib})


PARTS = st.sampled_from([None, "units", "tree", "restarted", "purelib"])


@settings(max_examples=500)
@given(drawn=PARTS.flatmap(lambda part: _plans(part).map(lambda said: (part, said))))
@example(drawn=("row", _plan(units=[_unit(names.SERVICE_UNIT, 1)])))
@example(drawn=("row", _plan(units=[_unit(1)], restarted=[])))
@example(drawn=("row", _plan(tree=[{"path": f"{names.TREE}/claude_vm/../../etc/passwd.py"}])))
@example(drawn=("row", _plan(tree=[{"path": "/etc/passwd.py"}])))
@example(drawn=("row", _plan(tree=[TREE[0]])))
@example(drawn=("row", _plan(restarted=[names.KEYS_UNIT])))
@example(drawn=("row", _plan(units=[_unit(names.JOB_UNIT)], restarted=[names.JOB_UNIT])))
@example(drawn=("row", _plan(purelib="{environment}/../lib")))
@example(drawn=("row", _plan(units={names.SERVICE_UNIT: ""})))
@example(drawn=("row", _plan(units=[[names.SERVICE_UNIT, ""]], restarted=[])))
@example(drawn=("row", _plan(units=[{"path": names.SERVICE_UNIT, "content": ""}])))
@example(drawn=("row", json.dumps({"whole": [["units", []]], "purelib": ""})))
@example(drawn=("row", json.dumps({"purelib": ""})))
@example(drawn=("row", "[]"))
@example(drawn=("row", "not JSON"))
@example(drawn=(None, _plan()))
def test_a_plan_writes_as_root_only_the_product_s_units_files_under_claude_vm_and_the_environment_s_pth(
    drawn: tuple[str | None, str],
) -> None:
    """P10: the updater writes as root where the plan says, so a plan it reads names each unit a file of the units'
    folder of the product's prefix and a unit's type, each tree file a .py under claude_vm/, a restart of a unit the
    plan writes and no template, and a purelib inside the release's environment: a plan of that form is taken, and
    one with a part (or a row) out of it refused. Five hundred examples: a hundred for each part, as each part's
    drawing needs."""
    part, said = drawn
    with tempfile.TemporaryDirectory() as folder:
        environment = os.path.realpath(Path(folder) / updater.ENVIRONMENT)
        if part is not None:
            with pytest.raises(updater.Refused, match="v1.0.0's plan"):
                updater.plan_of(said.replace("{environment}", environment), Path(folder), "v1.0.0")
            return
        plan = updater.plan_of(said.replace("{environment}", environment), Path(folder), "v1.0.0")
        assert all(re.fullmatch(UNIT_FORM, unit) for unit in plan.units), plan.units
        assert all(re.fullmatch(TREE_FORM, path) for path in plan.tree), plan.tree
        assert all(unit in plan.units and "@." not in unit for unit in plan.restarted), plan.restarted
        assert os.path.realpath(plan.purelib).startswith(environment + os.sep), plan.purelib


def _crashed_after_the_switch(forge: Forge, monkeypatch: pytest.MonkeyPatch) -> Host:
    """v1.0.0 installed, then an update to v1.1.0 killed after its switch: current names v1.1.0, the units v1.0.0."""
    for tag in ("v1.0.0", "v1.1.0"):
        forge.release(tag, 1)
    forge.install("v1.0.0")
    switch: Callable[..., None] = updater.switch

    def killed(*words: object) -> None:
        switch(*words)
        raise Killed("switch")

    with monkeypatch.context() as patched:
        patched.setattr(updater, "switch", killed)
        with pytest.raises(Killed):
            forge.host.ask(request="update", version="v1.1.0")
    return forge.host


def test_a_finishing_run_whose_stop_fails_keeps_the_crash_s_mark_for_the_next_to_apply_the_plan(
    forge: Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 532's M2 (P1): the mark a crash after the switch left means the plan is not yet applied, so a run that
    finishes it and fails at its stop starts the units again and keeps the mark; the next update applies the plan."""
    host = _crashed_after_the_switch(forge, monkeypatch)
    host.failing.append(("stop", *UNITS))
    host.calls.clear()
    assert str(host.ask(request="update", version="v1.1.0")["said"]).startswith("systemctl stop")
    assert host.calls[-2:] == [STARTED, OPENED] and updater.report(host.place)["pending"] is True
    assert host.ask(request="update", version="v1.1.0") == {
        "ok": True,
        "said": "v1.1.0 runs; v1.0.0 is kept to go back to.",
    }
    _on(host, "v1.1.0")
    assert updater.report(host.place)["pending"] is False


def test_a_plan_that_fails_on_the_stopped_road_starts_every_unit_and_keeps_the_mark(
    forge: Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 532's M2 (F1, F2): where the plan fails after the stopped road's switch, the service and its sockets are
    started again and the mark stands, for the next update to finish."""
    host = _crashed_after_the_switch(forge, monkeypatch)

    def full(*_: object) -> None:
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patched:
        patched.setattr(updater, "_applied", full)
        host.calls.clear()
        assert host.ask(request="update", version="v1.1.0")["ok"] is False
    assert host.calls[-2:] == [STARTED, OPENED] and updater.report(host.place)["pending"] is True
    assert host.ask(request="update", version="v1.1.0")["ok"] is True
    _on(host, "v1.1.0")


@pytest.mark.parametrize(
    "spoiled",
    ["units' folder", "tree's folder", "environment's site-packages", "tree a link", "release's file"],
)
def test_the_plan_is_applied_only_where_every_folder_and_source_is_root_s_alone(host: Host, spoiled: str) -> None:
    """Review 532's L3: a folder written into, the tree's top, or a file read from the release that its group can write
    or that is a link refuses the plan before its first write."""
    folder = host.root / "release"
    purelib = folder / updater.ENVIRONMENT / "lib" / PYTHON / "site-packages"
    for each in TREE:
        (folder / "lib" / each).parent.mkdir(parents=True, exist_ok=True)
        (folder / "lib" / each).write_text("# the release's\n")
    purelib.mkdir(parents=True)
    (folder / names.SIGNERS_NAME).write_text("# the release's\n")
    plan = updater.Plan({names.SERVICE_UNIT: "[Service]\n"}, TREE, (names.SERVICE_UNIT,), purelib, {})
    spoil = {
        "units' folder": host.place.units,
        "tree's folder": host.place.tree / "claude_vm",
        "environment's site-packages": purelib,
        "release's file": folder / "lib" / TREE[1],
    }
    if spoiled == "tree a link":
        host.place.tree.rename(host.root / "elsewhere")
        host.place.tree.symlink_to(host.root / "elsewhere")
    else:
        spoil[spoiled].chmod(spoil[spoiled].stat().st_mode | 0o020)
    with pytest.raises(updater.Refused, match="root's alone|no other may write"):
        updater._applied(host.place, folder, plan, True)
    written = [*host.place.units.iterdir(), *purelib.iterdir(), *host.place.signers.parent.glob(names.SIGNERS_NAME)]
    assert written == [] and host.calls == []
    assert [each for each in host.place.tree.rglob("*.py") if each.read_text() == "# the release's\n"] == []


@pytest.mark.parametrize(
    ("inputs", "mode", "said"),
    [
        ('{"name": "control.tailnet.ts.net"}', 0o664, "is not a file of the updater's own that no other may write"),
        ('{"other": 1}', 0o644, "names no control VM: nothing is changed."),
        ("[]", 0o644, "names no control VM"),
    ],
)
def test_the_control_vm_s_name_is_read_from_root_s_file_alone(host: Host, inputs: str, mode: int, said: str) -> None:
    host.place.inputs.write_text(inputs)
    host.place.inputs.chmod(mode)
    with pytest.raises(updater.Refused, match=re.escape(said)):
        updater._inputs(host.place)
    host.place.inputs.write_text(json.dumps({"name": NAME}))
    host.place.inputs.chmod(0o644)
    assert updater._inputs(host.place) == {"name": NAME}
    assert updater._systemd(host.place) == 255
    with pytest.raises(updater.Refused, match="did not say which systemd runs"):
        updater._systemd(dataclasses.replace(host.place, systemctl=lambda *_: (0, "255\n")))


def _renamed(forge: Forge) -> None:
    signed = _run(["git", "rev-parse", "refs/tags/v1.0.0"], forge.work).strip()
    _run(["git", "push", "-q", str(forge.bare), f"{signed}:refs/tags/v1.1.0"], forge.work)


@pytest.mark.parametrize(
    ("made", "said"),
    [
        # A key the signers file does not name.
        (lambda forge: forge.release("v1.1.0", 1, _key(forge.host.root, "other")), "No principal matched"),
        # v1.0.0's signed object offered under a newer tag's name.
        (_renamed, "The tag v1.1.0 is a signed tag named v1.0.0: a release is checked by its name."),
    ],
)
def test_a_release_its_tag_does_not_vouch_for_is_refused_and_nothing_is_switched(
    forge: Forge, made: Callable[[Forge], object], said: str
) -> None:
    forge.release("v1.0.0", 1)
    forge.install("v1.0.0")
    made(forge)
    answered = forge.host.ask(request="update", version="v1.1.0")
    assert answered["ok"] is False and said in str(answered["said"]), answered
    assert forge.host.place.current.resolve().name == "v1.0.0"
    assert sorted(each.name for each in forge.host.place.releases.iterdir()) == [updater.LOCK, "v1.0.0"]


def test_a_release_whose_install_differs_beyond_what_an_update_applies_is_refused_before_its_mark(forge: Forge) -> None:
    """L17b: v1.1.0's plan, beside the one the running release's Python makes for it from the same inputs, adds a file,
    starts a unit and drops one, and v1.2.0's tree files are 0600: an update would leave each as it is, so each is
    refused before the mark, naming it and control, nothing switched, written or stopped, and the release it fetched
    removed; so is any release while the running one is not root's alone, before root runs any of it (538's M3: its
    install.py marks its import); v1.3.0's, equal outside what an update applies, is applied."""
    host, releases, imported = forge.host, forge.host.place.releases, forge.host.root / "imported"
    forge.release("v1.0.0", 1, parts=f"Path({str(imported)!r}).touch()\n")
    forge.release("v1.1.0", 1, parts=f"FILES, STARTED, DROPPED = ['x'], ['aw-later.socket'], [{names.KEYS_UNIT!r}]\n")
    forge.release("v1.2.0", 1, parts="MODE = '0600'\n")
    forge.release("v1.3.0", 1)
    forge.install("v1.0.0")
    host.calls.clear()
    told = (
        f"v1.1.0's install differs from v1.0.0's in files, started and the units it drops ({names.KEYS_UNIT}), which "
        "an update does not apply: nothing is changed, and v1.0.0 runs on."
    )
    assert host.ask(request="update", version="v1.1.0") == {"ok": False, "said": told}
    assert host.place.current.resolve().name == "v1.0.0" and not (releases / updater.PENDING).exists()
    assert host.calls.index(VERSION) == len(host.calls) - 1 and list(host.place.units.iterdir()) == []
    assert sorted(each.name for each in releases.iterdir()) == [updater.LOCK, "v1.0.0"]
    said = host.ask(request="update", version="v1.2.0")["said"]
    tree = "v1.2.0's install differs from v1.0.0's in the forms of its tree, which an update does not apply: nothing"
    assert said == f"{tree} is changed, and v1.0.0 runs on."
    spoiled = releases / "v1.0.0" / "lib" / "claude_vm" / "control" / "install.py"
    spoiled.chmod(0o664)
    imported.unlink()
    assert "is not root's alone" in str(host.ask(request="update", version="v1.3.0")["said"])
    assert not imported.exists() and list(host.place.units.iterdir()) == []
    assert sorted(each.name for each in releases.iterdir()) == [updater.LOCK, "v1.0.0"]
    spoiled.chmod(0o644)
    assert host.ask(request="update", version="v1.3.0")["ok"] is True
    _on(host, "v1.3.0")


def test_a_release_s_python_is_run_where_it_and_its_folders_are_root_s_alone(host: Host) -> None:
    """538's L2: the walk holds where a release's Python leads, never followed by the check of its link alone: into the
    release itself, or into place.pythons with each folder down to the interpreter root's alone; anywhere else, or
    through a folder another may write, it is refused before root runs it."""
    folder = host.made("v1.0.0", host.root / "store.sqlite", 1)
    (folder / updater.ENVIRONMENT / "bin").mkdir(parents=True)
    python = folder / updater.ENVIRONMENT / "bin" / "python"
    interpreter = host.place.pythons / "cpython-3.14.11" / "bin" / "python3.14"
    interpreter.parent.mkdir(parents=True)
    (host.root / "python3").write_text("")
    for each in (interpreter, python.with_name("python3")):
        each.write_text("")
    for target, said in [
        ("python3", None),
        (interpreter, None),
        (host.root / "python3", "Python lies outside it and"),
        (host.place.pythons / ".." / "python3", "Python lies outside it and"),
    ]:
        python.unlink(missing_ok=True)
        python.symlink_to(target)
        with pytest.raises(updater.Refused, match=said) if said else contextlib.nullcontext():
            updater._whole(host.place, folder)
    python.unlink()
    python.symlink_to(interpreter)
    for spoiled in (interpreter, interpreter.parent.parent, host.place.pythons):
        spoiled.chmod(spoiled.stat().st_mode | 0o020)
        with pytest.raises(updater.Refused, match=f"{re.escape(str(spoiled.resolve()))} is not root's alone"):
            updater._whole(host.place, folder)
        spoiled.chmod(spoiled.stat().st_mode & ~0o020)


@pytest.mark.parametrize(
    ("table", "found"),
    [
        (MOUNTS, "tmpfs"),
        ("22 1 0:21 / / rw - ext4 /dev/sda1 rw\n", "ext4"),
        (f"{MOUNTS}30 25 0:40 / /run rw - ext4 /dev/sdb1 rw\n", "ext4"),
        ("25 22 0:23 / /run/user rw - tmpfs tmpfs rw\n", None),
        ("", None),
        ("22 1 0:21 / / rw\n", None),
    ],
)
def test_run_s_file_system_is_read_from_the_kernel_s_table_as_findmnt_reads_it(
    host: Host, table: str, found: str | None
) -> None:
    """538's H1: /run's file system, which the role reads with findmnt --target, is read by the updater for both plans:
    the last mount on /run, else the root's; refused where the table names neither or cannot be read."""
    host.place.mounts.write_text(table)
    if found is not None:
        assert updater._run(host.place) == found
        return
    with pytest.raises(updater.Refused, match="names no file system /run lies on"):
        updater._run(host.place)
    host.place.mounts.unlink()
    with pytest.raises(updater.Refused, match="cannot be read"):
        updater._run(host.place)


def test_a_release_uv_builds_with_a_file_another_may_write_is_refused_before_root_runs_it_for_its_record(
    forge: Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
    """X21's finding 1, beyond uv's own lock: the release the updater builds is walked as a kept one is before root runs
    anything of it for its record (uv's --compile-bytecode has run its interpreter, review 551's L4), so one its sync
    left a file of another's in is refused at its fetch and removed, never at the next update."""
    host = forge.host
    forge.release("v1.0.0", 1)
    out, steps = updater._out, []

    def synced(argv: list[str], cwd: Path | str, step: str, *rest: object) -> str:
        steps.append(step)
        said = out(argv, cwd, step, *rest)  # type: ignore[arg-type]
        if step == "uv sync":
            left = Path(cwd) / updater.ENVIRONMENT / "left"
            left.write_text("")
            left.chmod(0o666)
        return said

    monkeypatch.setattr(updater, "_out", synced)
    with pytest.raises(updater.Refused, match="is not root's alone, writable by no other"):
        forge.install("v1.0.0")
    assert steps[-1] == "uv sync" and not (host.place.releases / "v1.0.0").exists()


@pytest.mark.skipif(sys.platform != "linux" or not shutil.which("uv"), reason="the scenario's Python is Linux's")
def test_the_controller_scenario_lays_its_python_under_the_key_uv_finds_a_managed_one_by(tmp_path: Path) -> None:
    """Review 551's M3: uv takes a Python it manages by its folder's name alone, uv's key for it, so the controller
    scenario lays uv's own CPython of this checkout's version among the Pythons under its folder's name, which uv
    finds there (its entries linked: uv passes over a folder that is itself a link). Run where this interpreter is uv's
    own, a checkout's own environment, as the driver's is (L48)."""
    own = Path(sys.base_prefix).resolve()
    if not own.name.startswith(f"{sys.implementation.name}-{platform.python_version()}-"):
        pytest.skip("this interpreter is not uv's own, and a unit test downloads none")
    laid = tmp_path / own.name
    laid.mkdir()
    for each in own.iterdir():
        (laid / each.name).symlink_to(each)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "UV_PYTHON_INSTALL_DIR": str(tmp_path)}
    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    argv = ["uv", "python", "find", "--no-config", "--managed-python", "--no-python-downloads", version]
    found = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=60, check=False)
    assert found.returncode == 0, found


def _driver() -> ModuleType:
    return load_module(REPO / "molecule" / "controller" / "driver.py", "controller_driver", register=False)


def _reached(roots: list[str]) -> dict[str, str]:
    """Each import of a module outside claude_vm and the standard library, as the source writes it, by that module,
    in a module of lib/ reached from roots, at its top or in a function, each claude_vm import followed."""
    seen: set[str] = set()
    found: dict[str, str] = {}
    todo = list(roots)
    while todo:
        name = todo.pop()
        path = REPO / "lib" / Path(*name.split("."))
        file = path / "__init__.py" if path.is_dir() else path.with_suffix(".py")
        if name in seen or not file.is_file():
            continue
        seen.add(name)
        package = name if file.name == "__init__.py" else name.rpartition(".")[0]
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                named = [each.name for each in node.names]
                written = {each.name: f"import {each.name}" for each in node.names}
            elif isinstance(node, ast.ImportFrom):
                base = package.rsplit(".", node.level - 1)[0] if node.level else ""
                module = ".".join(part for part in (base, node.module) if part)
                inner = module.startswith("claude_vm.")
                named = [module, *(f"{module}.{each.name}" for each in node.names if inner)]
                written = {module: ast.unparse(node)}
            else:
                continue
            for each in named:
                top = each.partition(".")[0]
                if top == "claude_vm":
                    todo.append(each)
                elif top not in sys.stdlib_module_names and top != "__future__":
                    found[written[each]] = each
    return found


CARRIED = """
import json, sys
sys.path[:0] = [{site!r}, {lib!r}]
failed = {{}}
for written in {statements!r}:
    try:
        exec(written, {{}})
    except Exception as error:
        failed[written] = repr(error)
print(json.dumps(failed))
"""


@pytest.mark.skipif(sys.platform != "linux", reason="the scenario's release is a Linux site-packages")
def test_each_release_carries_every_package_the_add_on_imports_where_a_function_runs_too(tmp_path: Path) -> None:
    """X74a's and X30's finding: each import outside the standard library that the add-on's programs reach, at a
    module's top or in a function, is of a package the updater's sync installs (uv.lock, tools/stale_scripts.py),
    and runs as the source writes it in a child given only the site-packages entries the scenario's release carries."""
    driver = _driver()
    found = _reached([name for name in driver.IMPORTED if name.startswith("claude_vm.")])
    modules = set(found.values())
    assert {"segno", "yaml", "fido2.server", "fido2.webauthn", "certifi"} <= modules, sorted(modules)
    stale_scripts = load_module(REPO / "tools" / "stale_scripts.py", register=False)
    entries = tomllib.loads((REPO / "uv.lock").read_text(encoding="utf-8"))["package"]
    root = next(package for package in entries if package["name"] == "agent-warehouse")
    roots = [*root["dependencies"], *root["dev-dependencies"][updater.GROUP]]
    synced = stale_scripts.reached({package["name"]: package for package in entries}, roots)
    owners = importlib.metadata.packages_distributions()
    unsynced = sorted(
        name
        for name in modules
        if not any(stale_scripts.normalized(owner) in synced for owner in owners.get(name.partition(".")[0], ()))
    )
    site, carried = Path(sysconfig.get_path("purelib")), tmp_path / "site"
    carried.mkdir()
    for entry in driver._site_entries():
        (carried / entry).symlink_to(site / entry)
    script = CARRIED.format(site=str(carried), lib=str(REPO / "lib"), statements=sorted(found))
    result = subprocess.run([sys.executable, "-I", "-S", "-c", script], capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr[-2000:]
    assert unsynced == [] and json.loads(result.stdout) == {}


PROGRAM = re.compile(r'-m(?:", "| )(claude_vm(?:\.\w+)+)')


def test_every_program_lib_starts_by_its_module_is_a_root_of_the_release_and_its_guard() -> None:
    """Review 608's M1: each program lib/ starts by `-m claude_vm.…` (a unit's ExecStart, the status read's child, the
    hand-over) is named in the driver's IMPORTED, so the scenario's release carries what it imports and the guard
    above walks it."""
    started: set[str] = set()
    for path in sorted((REPO / "lib").rglob("*.py")):
        started |= set(PROGRAM.findall(path.read_text(encoding="utf-8")))
    assert {"claude_vm.cli.status_given", "claude_vm.control.handover", "claude_vm.control.keys.main"} <= started
    assert sorted(started - set(_driver().IMPORTED)) == []


def test_the_controller_scenario_s_import_asks_what_the_control_vm_s_import_takes() -> None:
    """Card L66 and N224's verify: the driver's import request is one handover's import takes (IMPORT_FIELDS, the
    control VM's ID a fleet ID), as control's own is, so the scenario imports, never stops at UNIMPORTED."""
    data, controller = b"an export", record.new_id()
    asked = _driver().import_asked(data, controller)
    assert handover._import_request(asked, data) == (asked["digest"], None, controller)


def test_the_controller_scenario_s_rebuild_asks_what_the_control_vm_s_restore_takes() -> None:
    """Card L72: the driver's restore request is one handover's restore takes (RESTORE_FIELDS, the control VM's own ID
    a fleet ID, card L73's computer an age recipient, card L78's fleet's folder, its record naming that ID, and card
    L90's VM host keys), as control's own is, so the scenario's rebuild restores, never stops at UNRESTORED."""
    from claude_vm.control import restore
    from claude_vm.fleet import sealed

    driver, controller = _driver(), record.new_id()
    held = record.FleetRecord(record.CONTROLLED, record.new_id(), record.KNOWN, controller=controller)
    folder = {record.FILE: record.text(held).encode()}
    vm = "agent-warehouse-4567abcd-0123-4567-89ab-0123456789ab"
    hosts = {vm: "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMadeUpL78HopKeyOfTheLabHostAAAAAAAAAAAA"}
    found = restore.Restored(b"", b"packed", b"{}", 0, "a" * 64, None, 0, None, "b" * 64, folder, hosts)
    computer = str(sealed.age().x25519.Identity.generate().to_public())
    asked, tail = driver.restore_asked(found, controller, computer)
    stored = asked["document"] + asked["store"]
    said = handover._restore_request(asked, tail[: asked["document"]], tail[asked["document"] : stored], tail[stored:])
    assert said == (found.digest, (0, found.hashed), driver.REBUILDER, controller, computer, hosts, folder)


def test_a_running_release_no_order_places_is_refused_before_anything_is_fetched(host: Host) -> None:
    """The coordinator's word on L17a: a release whose version is no tag cannot be told older or newer, so an update
    from it is refused, never taken for newer, nothing fetched or switched."""
    host.made("dev", host.root / "store.sqlite", 1)
    updater.switch(host.place, "dev")
    said = "dev is no release tag the updater can order: ask for one by its tag, as v1.2.3."
    assert host.ask(request="update", version="v1.0.0") == {"ok": False, "said": said}
    assert sorted(each.name for each in host.place.releases.iterdir()) == [updater.LOCK, "dev"]
    assert host.place.current.resolve().name == "dev"


def test_an_older_release_not_kept_is_refused_before_anything_is_fetched(host: Host) -> None:
    host.made("v2.0.0", host.root / "store.sqlite", 1)
    updater.switch(host.place, "v2.0.0")
    assert host.ask(request="update", version="v1.9.9") == {
        "ok": False,
        "said": "v1.9.9 is not newer than v2.0.0, which runs, and is not kept: nothing to do.",
    }
    assert host.ask(request="update", version="v2.0.0") == {
        "ok": True,
        "said": "v2.0.0 is the release that runs: nothing to do.",
    }


def test_a_running_job_refuses_a_request_unless_told_to_wait(host: Host, monkeypatch: pytest.MonkeyPatch) -> None:
    """A job resolves the link once at its start, but a reboot ends it and the card holds every request to it: a job's
    unit in any state but inactive or failed, so one starting or stopping too."""
    monkeypatch.setattr(updater, "POLL", 0.01)
    states = ("activating", "active", "reloading", "deactivating", "inactive", "failed")
    host.listed[:] = [[(names.SERVICE_UNIT, "active"), *((JOB.replace("a1b2", state), state) for state in states)]]
    assert updater._jobs(host.place) == [JOB.replace("a1b2", state) for state in states[:4]]
    host.calls.clear()
    host.listed[:] = [[(names.SERVICE_UNIT, "active"), (JOB, "deactivating"), ("ssh.service", "active")]]
    for request in ({"request": "update", "version": "v9.0.0"}, {"request": "reboot"}, {"request": "restart"}):
        assert host.ask(**request) == {
            "ok": False,
            "said": f"A job runs ({JOB}): ask again with wait, or once it has ended.",
        }
    assert host.calls == [OPENED, LISTING] * 3
    host.listed[:] = [[(JOB, "active")], [(JOB, "deactivating")], [(names.SERVICE_UNIT, "active")]]
    assert host.ask(request="reboot", wait=True) == {"ok": True, "said": "The controller reboots."}
    assert host.calls[-1] == ("reboot",) and len(host.calls) == 6 + 5
    monkeypatch.setattr(updater, "WAIT", 0.05)
    host.listed[:] = [[(JOB, "activating")]]
    assert host.ask(request="restart", wait=True)["said"] == STILL


def test_a_job_unit_whose_queued_start_has_not_begun_counts_as_running(host: Host) -> None:
    """systemd queues an accepted connection's unit's start, and until it begins the unit lists inactive with the job
    in list-units' JOB column, a column shown only where a listed unit has a job: such a unit is counted, one settled
    with no job is not (F1 of the update's model, §16.11), and a description never reads as a job."""
    queued, ended, failed = (JOB.replace("a1b2", each) for each in ("c3d4", "e5f6", "a7b8"))
    said = (
        f"{names.SERVICE_UNIT} loaded active running  agent-warehouse: the service\n"
        f"{queued} loaded inactive dead start agent-warehouse job c3d4\n"
        f"{ended} loaded inactive dead  agent-warehouse job e5f6\n"
        f"\u25cf {failed} loaded failed failed  agent-warehouse job a7b8\n"
    )
    place = dataclasses.replace(host.place, systemctl=lambda *words: (0, said if words == LISTING else ""))
    assert updater._jobs(place) == [queued]
    described = re.search(r"^Description=(\S+)", units.units("/usr/bin/python3")[names.JOB_UNIT], re.M)
    assert described is not None and described.group(1) not in updater.JOB_TYPES


def test_a_second_request_while_one_is_under_way_is_refused_and_no_reader_of_the_folder_holds_one_off(
    host: Host,
) -> None:
    """One request at a time by a flock on LOCK, a file of the releases' folder only root may open (0600, root's): held,
    a request is refused; a lock on the folder itself, which any account that may read it can take (review 504's P2),
    holds none back; a LOCK another may open, or a link, is refused."""
    restarted = {"ok": True, "said": f"{names.SERVICE_UNIT} is restarted."}
    folder = os.open(host.place.releases, os.O_RDONLY)
    try:
        fcntl.flock(folder, fcntl.LOCK_SH)
        assert host.ask(request="restart") == restarted
    finally:
        os.close(folder)
    assert host.calls[-1] == ("restart", names.SERVICE_UNIT)
    lock = host.place.releases / updater.LOCK
    assert (lock.stat().st_uid, stat.S_IMODE(lock.stat().st_mode)) == (os.geteuid(), 0o600)
    with updater._held(host.place):
        busy = "Another request to the updater is under way: ask again when it has ended."
        assert host.ask(request="restart")["said"] == busy
    lock.chmod(0o640)
    alone = f"{lock} is not root's alone, opened by no other: the updater uses nothing of it."
    assert host.ask(request="restart")["said"] == alone
    lock.unlink()
    (host.root / "own").touch(mode=0o600)
    lock.symlink_to(host.root / "own")
    assert f"{lock} cannot be opened (" in str(host.ask(request="restart")["said"])


@pytest.mark.parametrize(("mode", "owner"), [(0o664, 0), (0o646, 0), (0o644, 1)])
def test_a_signers_file_another_may_write_checks_no_release(host: Host, mode: int, owner: int) -> None:
    host.place.signers.write_text("")
    host.place.signers.chmod(mode)
    place = dataclasses.replace(host.place, owner=os.geteuid() + owner)
    with pytest.raises(updater.Refused, match="is not a file of the updater's own that no other may write"):
        updater.verified(place, host.root, "v1.0.0")


def test_a_folder_the_updater_uses_is_root_s_alone(host: Host) -> None:
    """releases/, a kept release, and uv's Pythons and cache are refused unless root's alone, before any is used: a
    missing one is made so; one another owns, a group or other may write, or a link is refused."""
    host.made("v2.0.0", host.root / "store.sqlite", 1)
    updater.switch(host.place, "v2.0.0")
    host.place.releases.chmod(0o775)
    assert "is not root's alone" in str(host.ask(request="update", version="v3.0.0")["said"])
    host.place.releases.chmod(0o755)
    updater._made(host.place, host.place.cache)
    assert stat.S_IMODE(host.place.cache.stat().st_mode) == 0o755
    host.place.cache.chmod(0o777)
    host.place.pythons.symlink_to(host.place.cache)
    for path in (host.place.cache, host.place.pythons):
        with pytest.raises(updater.Refused, match="is not root's alone"):
            updater._made(host.place, path)
    host.place.cache.chmod(0o755)
    with pytest.raises(updater.Refused, match="is not root's alone"):
        updater._made(dataclasses.replace(host.place, owner=os.geteuid() + 1), host.place.cache)


@pytest.mark.parametrize(
    ("url", "said"),
    [
        ("{wheel}", "is not the one uv.lock holds by its SHA-256"),
        ("http://127.0.0.1:9/{name}", "which is not fetched over https or file"),
    ],
)
def test_a_uv_that_is_not_the_lock_s_is_refused(host: Host, monkeypatch, url: str, said: str) -> None:
    monkeypatch.setattr(updater, "SCHEMES", ("https", "file"))
    wheel = host.root / f"uv-0.0.0-py3-none-manylinux_2_17_{platform.machine()}.whl"
    with zipfile.ZipFile(wheel, "w") as packed:
        packed.writestr("uv-0.0.0.data/scripts/uv", "#!/bin/sh\n")
    listed = url.format(wheel=wheel.as_uri(), name=wheel.name)
    lock = f'[[package]]\nname = "uv"\nwheels = [{{ url = "{listed}", hash = "sha256:{"0" * 64}" }}]\n'
    (host.root / "uv.lock").write_text(lock)
    with pytest.raises(updater.Refused, match=said):
        updater.fetched_uv(host.root)
    assert not (host.root / updater.UV).exists()


def test_a_store_changed_with_no_copy_at_the_kept_release_s_format_is_refused(host: Host) -> None:
    """Writes under a newer format are lost going back, so going back is honest only while the copy is kept."""
    path = host.root / "state" / "store.sqlite"
    _migrated(path, 2)
    target = {"version": "v1.0.0", "store": str(path), "format": 1}
    with pytest.raises(updater.Refused, match="at format 2, which v1.0.0 does not read, .* the way back is forward"):
        updater._restoring(target)
    assert updater._restoring({**target, "format": 2}) is False


def _sqlite(path: Path, number: int) -> None:
    """An SQLite file's header at format number, all the updater reads of one."""
    path.write_bytes(b"SQLite format 3\x00" + bytes(44) + number.to_bytes(4, "big") + bytes(36))


PLANTED = ["staged", "staged-dangling", "copy", "copy-fifo", "copy-linked-twice", "store", "folder", "another-s"]


@pytest.mark.parametrize("planted", PLANTED)
def test_the_store_is_put_back_by_descriptor_never_through_a_link(tmp_path: Path, planted: str) -> None:
    """The service's account writes the store's folder: a link it plants where the copy is made, at the copy or at the
    store, the folder made a link, a copy with a second name, or files that are not the service's, are never followed
    or copied by root, and nothing outside the folder is written."""
    state, outside = tmp_path / "state", tmp_path / "outside"
    state.mkdir()
    outside.mkdir()
    store, victim = state / "store.sqlite", outside / "victim.sqlite"
    _sqlite(store, 2)
    _sqlite(updater.aside(store, 1), 1)
    _sqlite(victim, 1)
    staged = state / f".{store.name}.{os.getpid()}"
    if planted == "staged":
        staged.symlink_to(victim)
    elif planted == "staged-dangling":
        staged.symlink_to(outside / "made")
    elif planted == "copy":
        updater.aside(store, 1).unlink()
        updater.aside(store, 1).symlink_to(victim)
    elif planted == "copy-fifo":
        updater.aside(store, 1).unlink()
        os.mkfifo(updater.aside(store, 1))
    elif planted == "copy-linked-twice":
        os.link(updater.aside(store, 1), outside / "second.sqlite")
    elif planted == "store":
        store.rename(outside / "store.sqlite")
        store.symlink_to(outside / "store.sqlite")
    elif planted == "folder":
        state.rename(outside / "state")
        state.symlink_to(outside / "state")
    before = {path: path.read_bytes() for path in outside.rglob("*") if path.is_file() and not path.is_fifo()}
    with pytest.raises(updater.Refused):
        updater._restore(store, 1, os.geteuid() + (planted == "another-s"))
    assert {path: path.read_bytes() for path in outside.rglob("*") if path.is_file() and not path.is_fifo()} == before
    assert not (outside / "made").exists()


def test_the_store_put_back_keeps_its_owner_and_mode_and_is_refused_while_its_journal_stands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A journal beside the store is a write cut short, which only the store's own release rolls back: the put-back is
    refused while it stands, and never sets it aside; then what a crash left is swept, links left alone."""
    store = tmp_path / "state" / "store.sqlite"
    store.parent.mkdir()
    _sqlite(store, 2)
    _sqlite(updater.aside(store, 1), 1)
    store.chmod(0o640)
    journal = store.with_name(f"{store.name}-journal")
    journal.write_bytes(b"the later format's journal")
    store.with_name(f".{store.name}.12345").write_bytes(b"what a crash left")
    store.with_name(f".{store.name}.999").symlink_to(tmp_path / "kept")
    (tmp_path / "kept").write_bytes(b"outside")
    with pytest.raises(updater.Refused, match="stands beside .*, a write cut short: nothing was put back"):
        updater._restore(store, 1, os.geteuid())
    assert updater.store_format(store) == 2 and journal.read_bytes() == b"the later format's journal"
    assert store.with_name(f".{store.name}.12345").exists()
    journal.unlink()
    given: list[tuple[int, int]] = []
    fchown = os.fchown

    def recorded(handle: int, uid: int, gid: int) -> None:
        given.append((uid, gid))
        fchown(handle, uid, gid)

    monkeypatch.setattr(updater.os, "fchown", recorded)
    updater._restore(store, 1, os.geteuid())
    found = store.stat()
    assert updater.store_format(store) == 1 and stat.S_IMODE(found.st_mode) == 0o640
    assert given == [(found.st_uid, found.st_gid)]
    names_left = sorted(each.name for each in store.parent.iterdir())
    assert names_left == [f".{store.name}.999", store.name, updater.aside(store, 1).name]
    assert (tmp_path / "kept").read_bytes() == b"outside"


def test_a_put_back_whose_rename_fails_leaves_the_store_whole(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = tmp_path / "state" / "store.sqlite"
    store.parent.mkdir()
    _sqlite(store, 2)
    _sqlite(updater.aside(store, 1), 1)

    def refused(*_: object, **__: object) -> None:
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(updater.os, "rename", refused)
    with pytest.raises(PermissionError):
        updater._restore(store, 1, os.geteuid())
    assert updater.store_format(store) == 2
    assert sorted(each.name for each in store.parent.iterdir()) == [store.name, updater.aside(store, 1).name]


def _written(host: Host) -> dict[str, tuple[str, int, int, int, int]]:
    """Each file in the key files' folder: its text, owner, group, mode and inode."""
    found = {}
    for each in sorted(host.place.keys.iterdir()):
        if each.name == updater.LOCK:
            continue
        held = each.stat()
        found[each.name] = (each.read_text(), held.st_uid, held.st_gid, stat.S_IMODE(held.st_mode), held.st_ino)
    return found


def test_the_key_files_are_written_root_s_from_the_service_s_lines_once_and_an_equal_file_is_left(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """keyfiles writes each file whole beside it, the jump's first, root's, its account's group's and 0640 before one
    rename (sshd's StrictModes, and never a temporary file's 0600), so a rewrite is a file of its own, never one written
    in place; a file that holds its lines so already is not written again, and the check read by its path leaves
    sys.path as it was."""
    renamed: list[tuple[str, int, int, int]] = []
    replace = os.replace

    def spied(source: str, target: str, *, src_dir_fd: int | None = None, dst_dir_fd: int | None = None) -> None:
        held = os.stat(source, dir_fd=src_dir_fd, follow_symlinks=False)
        renamed.append((target, held.st_uid, held.st_gid, stat.S_IMODE(held.st_mode)))
        replace(source, target, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)

    monkeypatch.setattr(updater.os, "replace", spied)
    path = list(sys.path)
    said = host.ask(request="keyfiles", files=FILES)
    assert said == {"ok": True, "said": f"Key files written: {JUMP}, {BRIDGE}.", "written": [JUMP, BRIDGE]}
    assert sys.path == path
    owned = (os.geteuid(), os.getegid(), 0o640)
    assert renamed == [(Path(JUMP).name, *owned), (Path(BRIDGE).name, *owned)]
    made = _written(host)
    assert {name: held[:4] for name, held in made.items()} == {
        Path(each).name: (keyfiles.text(lines), *owned) for each, lines in FILES.items()
    }
    again = host.ask(request="keyfiles", files=FILES)
    assert again == {"ok": True, "said": "Key files written: none, each as asked.", "written": []}
    assert _written(host) == made
    (host.place.keys / Path(JUMP).name).chmod(0o644)
    fewer = {**FILES, BRIDGE: FILES[BRIDGE][1:]}
    assert host.ask(request="keyfiles", files=fewer)["written"] == [JUMP, BRIDGE]
    after = _written(host)
    assert after[Path(BRIDGE).name][0] == keyfiles.text(FILES[BRIDGE][1:])
    assert {name: held[1:4] for name, held in after.items()} == dict.fromkeys(made, owned)
    assert all(after[name][4] != made[name][4] for name in made)


def test_a_key_file_of_another_group_of_its_account_is_written_again(host: Host) -> None:
    others = sorted(set(os.getgroups()) - {os.getegid()})
    if not others:
        pytest.skip("the account here has no second group: a lane's has")
    other = dataclasses.replace(host.place, groups=dict.fromkeys(updater.KEY_FILES, others[0]))
    assert updater.answer(_line(request="keyfiles", files=FILES), other)["written"] == [JUMP, BRIDGE]
    assert host.ask(request="keyfiles", files=FILES)["written"] == [JUMP, BRIDGE]
    assert {held[2] for held in _written(host).values()} == {os.getegid()}


def test_a_write_that_fails_between_the_two_leaves_the_bridge_s_file_and_names_the_one_written(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 504's P3: an editor revoked, the second write failing; the jump's file, whose line has no second gate, is
    written first, and the answer names it."""
    host.ask(request="keyfiles", files=FILES)
    made = _written(host)
    rewritten, tried = updater._rewritten, []

    def failing(place: updater.Place, folder: int, path: str, body: bytes) -> bool:
        tried.append(path)
        if len(tried) == 2:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        return rewritten(place, folder, path, body)

    monkeypatch.setattr(updater, "_rewritten", failing)
    revoked = {JUMP: [], BRIDGE: FILES[BRIDGE][:1]}
    said = host.ask(request="keyfiles", files=revoked)
    failed = f"[Errno {errno.ENOSPC}] {os.strerror(errno.ENOSPC)}"
    assert said == {
        "ok": False,
        "said": f"The updater failed: {failed}. Key files written before it: {JUMP}.",
        "written": [JUMP],
        "ended": {},
        "unread": 0,
        "missed": 0,
    }
    after = _written(host)
    assert (after[Path(JUMP).name][0], after[Path(BRIDGE).name]) == ("", made[Path(BRIDGE).name])


@pytest.mark.parametrize(
    ("files", "bad"),
    [
        pytest.param({JUMP: [], BRIDGE: [FILES[JUMP][0]]}, BRIDGE, id="the-jump-s-line-in-the-bridge-s-file"),
        pytest.param(
            {JUMP: [], BRIDGE: [FILES[BRIDGE][0].replace("restrict,", "restrict,agent-forwarding,")]},
            BRIDGE,
            id="an-option-more",
        ),
        pytest.param({JUMP: [], BRIDGE: [f"{FILES[BRIDGE][0]}\nhunter2"]}, BRIDGE, id="a-second-line-in-one"),
        pytest.param({JUMP: [FILES[BRIDGE][0]], BRIDGE: FILES[BRIDGE][1:]}, JUMP, id="the-bridge-s-line-in-the-jump-s"),
    ],
)
def test_a_key_line_out_of_its_one_form_writes_neither_file(host: Host, files: dict[str, list[str]], bad: str) -> None:
    """A bad line in either file, the other's lines changed, is refused before either is written."""
    host.ask(request="keyfiles", files=FILES)
    made = _written(host)
    said = host.ask(request="keyfiles", files=files)
    assert said == {"ok": False, "said": f"A line for {bad} is not in its one form: nothing is written."}
    assert _written(host) == made


def test_a_second_key_files_request_while_one_writes_is_said_and_neither_an_update_nor_a_reader_holds_it(
    host: Host,
) -> None:
    """One write at a time by a flock on LOCK in the key files' folder, 0600 and root's: held, a request is said and
    writes nothing; a lock on the folder itself, which any account that may read it can take (review 504's P2), and the
    releases' lock of an update under way hold none back."""
    folder = os.open(host.place.keys, os.O_RDONLY)
    try:
        fcntl.flock(folder, fcntl.LOCK_SH)
        assert host.ask(request="keyfiles", files=FILES)["written"] == [JUMP, BRIDGE]
    finally:
        os.close(folder)
    lock = (host.place.keys / updater.LOCK).stat()
    assert (lock.st_uid, stat.S_IMODE(lock.st_mode)) == (os.geteuid(), 0o600)
    made, fewer = _written(host), {**FILES, BRIDGE: FILES[BRIDGE][1:]}
    with updater._locked(host.place, host.place.keys, "", ""):
        assert host.ask(request="keyfiles", files=fewer)["said"] == WRITING
    assert _written(host) == made
    with updater._held(host.place):
        assert host.ask(request="keyfiles", files=fewer)["written"] == [BRIDGE]


@pytest.mark.parametrize(
    ("part", "mode"),
    [
        ("", 0o777),
        ("claude_vm", 0o775),
        ("claude_vm/control", 0o757),
        ("claude_vm/control/service", 0o777),
        ("claude_vm/__init__.py", 0o664),
        ("claude_vm/control/__init__.py", 0o646),
        ("claude_vm/control/names.py", 0o664),
        ("claude_vm/control/service/keyfiles.py", 0o666),
    ],
)
def test_the_check_s_tree_another_may_write_is_refused_before_root_reads_it(host: Host, part: str, mode: int) -> None:
    """Review 504's P1b: root reads the check only once each folder from its tree's top, four above it, down to its
    own, and the check and each file it imports, are root's alone; refused otherwise, nothing written."""
    where = Path(os.path.realpath(host.place.check)).parents[3] / part
    where.chmod(mode)
    said = host.ask(request="keyfiles", files=FILES)["said"]
    alone = f"{where} is not root's alone, writable by no other: the updater uses nothing of it."
    owned = f"{where} is not a file of the updater's own that no other may write: nothing is written."
    assert said == (alone if where.is_dir() else owned)
    assert _written(host) == {}


def test_a_check_out_of_its_tree_is_refused(host: Host) -> None:
    moved = host.root / "keyfiles.py"
    shutil.copyfile(host.place.check, moved)
    said = updater.answer(_line(request="keyfiles", files=FILES), dataclasses.replace(host.place, check=moved))
    assert said["said"] == f"{moved} is not {updater.CHECK_IN_TREE} in a tree of its own: nothing is written."


def test_the_check_is_read_from_its_source_alone_and_no_bytecode_beside_it_is_run_or_written(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 504's P1c and P1a: a .pyc planted beside the unchanged check, at its source's time and size, which passes
    any line and is run by a plain import, is not run by root's read: a line out of form is refused. The read writes
    no bytecode, nor tries to, and puts both settings back."""
    check = Path(os.path.realpath(host.place.check))
    passing = compile(f"{check.read_text()}\ncheck = lambda path, line: True\n", str(check), "exec")
    source = check.stat()
    cached = Path(importlib.util.cache_from_source(str(check)))
    cached.parent.mkdir(parents=True)
    header = struct.pack("<III", 0, int(source.st_mtime) & 0xFFFFFFFF, source.st_size & 0xFFFFFFFF)
    cached.write_bytes(importlib.util.MAGIC_NUMBER + header + marshal.dumps(passing))
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec = importlib.util.spec_from_file_location("planted", check)
    assert spec is not None and spec.loader is not None
    planted = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(planted)
    assert planted.check(BRIDGE, "hunter2") is True
    tried: list[str] = []
    loader = importlib.machinery.SourceFileLoader
    monkeypatch.setattr(loader, "set_data", lambda _, path, data, **__: tried.append(path))
    settings = (sys.dont_write_bytecode, sys.pycache_prefix)
    said = host.ask(request="keyfiles", files={JUMP: [], BRIDGE: ["hunter2"]})
    assert said == {"ok": False, "said": f"A line for {BRIDGE} is not in its one form: nothing is written."}
    assert (tried, (sys.dont_write_bytecode, sys.pycache_prefix)) == ([], settings)
    assert sorted(check.parents[3].rglob("*.pyc")) == [cached]


def test_key_files_are_refused_where_an_account_is_missing_or_another_may_write_their_folder(host: Host) -> None:
    missing = dataclasses.replace(host.place, groups={BRIDGE: os.getegid(), JUMP: -1})
    assert updater.answer(_line(request="keyfiles", files=FILES), missing) == {
        "ok": False,
        "said": f"There is no account {names.JUMP} to read {JUMP}: nothing is written.",
    }
    host.place.keys.chmod(0o775)
    assert host.ask(request="keyfiles", files=FILES)["said"] == (
        f"{host.place.keys} is not root's alone, writable by no other: the updater uses nothing of it."
    )
    assert _written(host) == {}


def test_a_keys_request_alone_is_read_whole_past_4096_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    many = tuple(keyfiles.Key(f"laptop{seed}", "computer", _public(seed)) for seed in range(40))
    files = {path: list(lines) for path, lines in keyfiles.files(many, lambda _: None).files.items()}
    asked = tmp_path / "asked"
    asked.write_bytes(_line(request="keyfiles", files=files))
    assert asked.stat().st_size > updater.LINE
    monkeypatch.setattr(updater, "peer", lambda *_: None)
    monkeypatch.setattr(updater, "keys", lambda _, given: {"ok": given == files})
    with asked.open() as read:
        monkeypatch.setattr(sys, "stdin", read)
        assert updater.main([]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True}


JUMPER = 4242
HOLDERS = (
    keyfiles.Key("editor1", "editor", _public(2), ("alpha",)),
    keyfiles.Key("editor2", "editor", _public(4), ("alpha", "beta")),
    keyfiles.Key("editor3", "editor", _public(5), ("beta",)),
)
HELD = {"alpha": "192.0.2.3", "beta": "192.0.2.4"}
ONE, TWO, THREE = (keyfiles.fingerprint(holder.public_key) for holder in HOLDERS)
SSHD = "/usr/sbin/sshd"
SESSION = "/usr/lib/openssh/sshd-session"
LISTENER = 10
BOOT, EARLIER = "b" * 32, "a" * 32
START = 5_000_000
AFTER, BEFORE = START + 1_000_000, START - 1_000_000


def _holding(*held: keyfiles.Key) -> dict[str, list[str]]:
    return {path: list(lines) for path, lines in keyfiles.files(held, HELD.get).files.items()}


def _process(proc: Path, pid: int, uid: int, parent: int, program: str, uids: tuple[int, ...] = ()) -> None:
    folder = proc / str(pid)
    folder.mkdir(parents=True, exist_ok=True)
    each = "\t".join(str(one) for one in uids or (uid,) * 4)
    (folder / "status").write_text(f"Name:\tsshd\nPPid:\t{parent}\nUid:\t{each}\n")
    ticks = (START + updater._slept()) * os.sysconf("SC_CLK_TCK") // 1_000_000
    (folder / "stat").write_text(f"{pid} (sshd: a) [priv]) S {parent} {'0 ' * 17}{ticks} 0\n")
    with contextlib.suppress(FileExistsError):
        (folder / "exe").symlink_to(program)


def _login(proc: Path, monitor: int, program: str = SSHD, child: int = JUMPER) -> None:
    _process(proc, monitor, os.geteuid(), LISTENER, program)
    if child:
        _process(proc, monitor + 1, child, monitor, program)


def _accepted(pid: int, key: str, account: str = names.JUMP, **given: object) -> dict[str, object]:
    held = {"uid": 0, "at": AFTER, "boot": BOOT, "tail": ""} | given
    message = f"Accepted publickey for {account} from 192.0.2.1 port 50022 ssh2: ED25519 {key}{held['tail']}"
    return {
        "_PID": str(pid),
        "_UID": str(held["uid"]),
        "_BOOT_ID": held["boot"],
        updater.LOGGED: str(held["at"]),
        "MESSAGE": message,
    }


def _journalctl(
    entries: list[dict[str, object]], asked: list[list[str]], made: Callable[[int], None]
) -> Callable[[list[str], str, str], str]:
    """journalctl as the updater runs it: each entry of the _PID, _UID and boot (--boot) its words name, the fields
    --output-fields names with those it always prints; made is told each call's number before it answers."""

    def out(argv: list[str], cwd: str, step: str) -> str:
        assert (argv[0], "--output=json" in argv, cwd, step) == ("journalctl", True, "/", "journalctl")
        made(len(asked))
        asked.append(argv)
        words: dict[str, set[str]] = {}
        for word in argv:
            if word.startswith("_"):
                words.setdefault(word.partition("=")[0], set()).add(word.partition("=")[2])
        fields = next(word for word in argv if word.startswith("--output-fields=")).partition("=")[2].split(",")
        shown = {"_BOOT_ID", updater.LOGGED, *fields}
        kept = [entry for entry in entries if all(str(entry.get(field)) in values for field, values in words.items())]
        kept = [entry for entry in kept if "--boot" not in argv or entry["_BOOT_ID"] == BOOT]
        lines = (json.dumps({field: value for field, value in entry.items() if field in shown}) for entry in kept)
        return "\n".join(["not json", *lines])

    return out


def test_a_rewrite_ends_the_jump_s_sessions_of_each_key_it_takes_an_address_from_by_their_own_pids(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A session's permitopen is the line its login read: once the jump's file is written, each session of the jump (a
    process all of whose uids are the jump's, its parent root's alone, both one OpenSSH program) of a key whose line
    lost an address is ended by its own pid, its key the newest whole root line of this boot since its parent started;
    looked at again while such a login has no process, a bounded number of times. Never another's, nor an unread key,
    nor a pid used again; those unread and an end that fails are counted, the end tried again at each look, and one
    ended (101 outlives its signal a while) is not ended again."""
    proc, root = host.root / "proc", os.geteuid()
    monkeypatch.setattr(updater, "_slept", lambda: 3 * 1_000_000)
    _process(proc, LISTENER, root, 1, SSHD)
    for monitor, program in ((100, SSHD + updater.DELETED), (200, SESSION), (210, SESSION), (300, SSHD), (400, SSHD)):
        _login(proc, monitor, program)
    _login(proc, 500, "/usr/bin/python3")
    _login(proc, 600, child=root + 1)
    _process(proc, 800, JUMPER, 1, SSHD)
    _process(proc, 801, JUMPER, 800, SSHD)
    _login(proc, 900, child=0)
    _process(proc, 901, JUMPER, 900, SESSION)
    _login(proc, 1000)
    _process(proc, 1001, JUMPER, 1000, SSHD, (JUMPER, JUMPER, JUMPER, 0))
    for monitor in (1200, 1300, 1700):
        _login(proc, monitor)
    for monitor in (1400, 1500, 1600):
        _login(proc, monitor, child=0)
    entries = [_accepted(pid, ONE) for pid in (100, 500, 600, 700, 800, 900, 1000, 1400, 1600, 1700)]
    entries += [_accepted(200, TWO), _accepted(210, TWO), _accepted(400, ONE, names.BRIDGE), _accepted(1500, THREE)]
    entries += [_accepted(300, ONE, at=START), _accepted(300, THREE), {**_accepted(300, THREE), "MESSAGE": "x"}]
    entries += [_accepted(300, ONE, uid=JUMPER, at=AFTER + 1), _accepted(300, ONE, at=AFTER + 2, tail=" [preauth]")]
    entries += [_accepted(1200, ONE, boot=EARLIER), _accepted(1300, ONE, at=BEFORE)]
    asked: list[list[str]] = []
    ended: list[tuple[int, bool | None]] = []

    def made(call: int) -> None:
        if call == 0:
            _login(proc, 700)
        if call == 2:
            _process(proc, 1401, JUMPER, 1400, SSHD)

    def end(pid: int, still: Callable[[], bool]) -> bool:
        if pid == 211:
            _process(proc, 211, root, 210, SESSION)
        if pid == 1701 or (pid == 201 and (201, None) not in ended):
            ended.append((pid, None))
            raise OSError(errno.EMFILE, os.strerror(errno.EMFILE))
        ended.append((pid, still()))
        if ended[-1][1] and pid != 101:
            shutil.rmtree(proc / str(pid))
        return bool(ended[-1][1])

    journal = functools.partial(updater._journal, out=_journalctl(entries, asked, made))
    host.place = dataclasses.replace(host.place, jump=JUMPER, journal=journal, end=end, settle=0, looks=6)
    assert host.ask(request="keyfiles", files=_holding(*HOLDERS))["written"] == [JUMP, BRIDGE]
    assert (asked, ended) == ([], [])
    narrowed = _holding(HOLDERS[1]._replace(machines=("beta",)), HOLDERS[2])
    assert host.ask(request="keyfiles", files=narrowed) == {
        "ok": True,
        "said": f"Key files written: {JUMP}, {BRIDGE}. Sessions of the jump ended: 4. Sessions of the jump whose end"
        " failed: 1.",
        "written": [JUMP, BRIDGE],
        "ended": {ONE: 3, TWO: 1},
        "unread": 3,
        "missed": 1,
    }
    assert [word for word in asked[0] if word.startswith("_PID=")] == [
        f"_PID={pid}" for pid in (100, 200, 210, 300, 400, 1200, 1300, 1400, 1500, 1600, 1700)
    ]
    assert (len(asked), ended.count((1701, None))) == (6, 6)
    assert sorted(set(ended), key=str) == sorted(
        {(101, True), (201, None), (201, True), (211, False), (701, True), (1401, True), (1701, None)}, key=str
    )

    def unread(argv: list[str], cwd: str, step: str) -> str:
        raise updater.Refused("journalctl ended with exit 1: it said nothing.")

    ended.clear()
    host.place = dataclasses.replace(host.place, journal=functools.partial(updater._journal, out=unread))
    said = host.ask(request="keyfiles", files=_holding(HOLDERS[2]))
    assert (said["ended"], said["unread"], said["missed"], ended) == ({}, 6, 0, [])


def test_a_machine_of_the_person_s_own_holds_each_key_to_the_tailnet_and_the_owner_s_networks(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 692's M2: under the inputs' OWN each line of both key files takes from= the tailnet's ranges and the
    networks of the owner's interface first, a file so written is equal at the next ask, and the jump's lines read
    back are read without it, so a rewrite still ends the sessions of a key it takes an address from."""
    ip = host.root / "ip"
    said = "2: eth0    inet 192.0.2.9/24 brd 192.0.2.255 scope global eth0\\n2: eth0    inet6 2001:db8::9/64 scope"
    ip.write_text(f"#!/bin/sh\n[ \"$*\" = '-o address show dev eth0' ] && printf '{said}\\n'\n")
    ip.chmod(0o755)
    host.place.inputs.write_text(json.dumps({"name": NAME, "owner": "eth0", "own": True}))
    lost: list[frozenset[str]] = []
    monkeypatch.setattr(updater, "_ends", lambda _place, taken, _written: lost.append(taken) or {})
    host.place = dataclasses.replace(host.place, ip=str(ip))
    files = _holding(*HOLDERS)
    assert host.ask(request="keyfiles", files=files)["written"] == [JUMP, BRIDGE]
    held = 'from="100.64.0.0/10,fd7a:115c:a1e0::/48,192.0.2.0/24,2001:db8::/64",'
    for path, lines in files.items():
        assert (host.place.keys / Path(path).name).read_text() == "".join(f"{held}{line}\n" for line in lines)
    assert host.ask(request="keyfiles", files=files)["written"] == []
    narrowed = _holding(HOLDERS[1]._replace(machines=("beta",)), HOLDERS[2])
    assert host.ask(request="keyfiles", files=narrowed)["written"] == [JUMP, BRIDGE]
    assert lost[-1] == keyfiles.lost(files[JUMP], narrowed[JUMP]) and lost[-1]
    host.place.inputs.write_text(json.dumps({"name": NAME, "own": True}))
    assert host.ask(request="keyfiles", files=files)["written"] == [JUMP, BRIDGE]
    assert (host.place.keys / Path(JUMP).name).read_text().startswith('from="100.64.0.0/10,fd7a:115c:a1e0::/48",')


def test_a_machine_of_the_person_s_own_whose_address_is_the_tailnet_s_names_no_owner_interface(forge: Forge) -> None:
    """Review 692's M1: under OWN, an address tailscale0 holds names no owner's interface, which the role would take
    for the person's own network."""
    ip = forge.host.root / "ip"
    ip.write_text(f"#!/bin/sh\necho '5: tailscale0    inet {ADDRESS}/32 scope global tailscale0'\n")
    ip.chmod(0o755)
    forge.release("v1.0.0", 1)
    request = {"version": "v1.0.0", "repository": str(forge.bare), "signers": forge.signers, "name": NAME}
    request |= {"agents": "agents0", "address": ADDRESS, updater.OWN: "yes"}
    answered = updater.installing(json.dumps(request).encode(), dataclasses.replace(forge.host.place, ip=str(ip)))
    assert answered["ok"] is True, answered
    assert _played(forge)[-1]["given"]["controller_owner_interface"] == ""


def test_a_jump_s_file_renamed_before_a_later_step_fails_is_named_written_and_its_sessions_ended(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 579's L1: a step after the jump's file's rename failing (its folder's fsync), the file holds the new
    lines all the same, so the not-ok answer names it written and ends the sessions of the keys it took from."""
    proc = host.root / "proc"
    _process(proc, LISTENER, os.geteuid(), 1, SSHD)
    _login(proc, 100)
    journal = functools.partial(updater._journal, out=_journalctl([_accepted(100, ONE)], [], lambda call: None))
    host.place = dataclasses.replace(host.place, jump=JUMPER, journal=journal, end=lambda pid, still: still(), settle=0)
    host.ask(request="keyfiles", files=_holding(*HOLDERS))
    rewritten = updater._rewritten

    def failing(place: updater.Place, folder: int, path: str, body: bytes) -> bool:
        rewritten(place, folder, path, body)
        raise OSError(errno.EIO, os.strerror(errno.EIO))

    monkeypatch.setattr(updater, "_rewritten", failing)
    said = host.ask(request="keyfiles", files=_holding(HOLDERS[2]))
    assert (said["ok"], said["written"], said["ended"], said["unread"]) == (False, [JUMP], {ONE: 1}, 0)


@pytest.mark.skipif(not hasattr(os, "pidfd_open"), reason="pidfds are Linux's")
def test_a_session_is_signalled_through_its_pidfd_only_while_it_is_still_the_process_meant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The process is held by a pidfd before it is checked again, and signalled through that pidfd alone, so that a
    pid used again in between is never signalled."""
    calls: list[tuple[object, ...]] = []
    opening, sending = os.pidfd_open, signal.pidfd_send_signal

    def opened(pid: int, *flags: int) -> int:
        calls.append(("open", pid))
        calls.append(("held", opening(pid, *flags)))
        return int(calls[-1][1])

    def sent(handle: int, number: int, *rest: object) -> None:
        calls.append(("sent", handle, number))
        sending(handle, number, *rest)

    def still(answer: bool) -> Callable[[], bool]:
        return lambda: calls.append(("still", answer)) or answer

    monkeypatch.setattr(os, "pidfd_open", opened)
    monkeypatch.setattr(signal, "pidfd_send_signal", sent)
    sleeping = subprocess.Popen(["sleep", "30"])
    try:
        assert updater._end(sleeping.pid, still(False)) is False
        assert sleeping.poll() is None
        assert updater._end(sleeping.pid, still(True)) is True
        assert sleeping.wait(timeout=10) == -signal.SIGTERM
    finally:
        sleeping.kill()
        sleeping.wait()
    first, second = calls[1][1], calls[4][1]
    assert calls == [
        ("open", sleeping.pid),
        ("held", first),
        ("still", False),
        ("open", sleeping.pid),
        ("held", second),
        ("still", True),
        ("sent", second, signal.SIGTERM),
    ]


@pytest.fixture
def short() -> Iterator[Path]:
    """A folder short enough for a Unix socket's path."""
    folder = Path(tempfile.mkdtemp(prefix="l34a-", dir="/tmp"))
    # The test's own group, as a folder made on Linux has: macOS's /tmp gives its own (wheel), whose setgid bit, the
    # jobs' folder's (starter.JOBS_MODE), chmod clears for an account not of that group.
    os.chown(folder, -1, os.getegid())
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


@pytest.mark.anyio
async def test_the_service_s_call_is_the_request_the_updater_takes_and_raises_what_it_refuses(
    host: Host, short: Path
) -> None:
    """keyfiles.written, the service's side: its line is the one form the updater takes, which writes both files; a
    refusal is raised in the updater's own words, and an answer out of form, one past ANSWER_MOST too, as such."""
    stood_in: list[bytes] = []

    async def answering(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        line = await reader.readline()
        writer.write(stood_in.pop() if stood_in else json.dumps(updater.answer(line, host.place)).encode() + b"\n")
        await writer.drain()
        writer.close()

    path = str(short / "updater.sock")
    server = await asyncio.start_unix_server(answering, path)
    async with server:
        await keyfiles.written(FILES, path, seconds=10)
        assert {name: held[0] for name, held in _written(host).items()} == {
            Path(each).name: keyfiles.text(lines) for each, lines in FILES.items()
        }
        refused = f"A line for {BRIDGE} is not in its one form: nothing is written."
        with pytest.raises(keyfiles.Unwritten, match=f"^{re.escape(refused)}$"):
            await keyfiles.written({BRIDGE: [FILES[JUMP][0]], JUMP: []}, path, seconds=10)
        for answer in (b'{"ok": "hunter2"}\n', b'{"ok": true, "said": "' + b"9" * keyfiles.ANSWER_MOST + b'"}\n'):
            stood_in.append(answer)
            with pytest.raises(keyfiles.Unwritten, match=f"^{re.escape(keyfiles.OUT_OF_FORM)}$"):
                await keyfiles.written(FILES, path, seconds=10)


ONE_FORM = "A request is one JSON object on one line, with no member twice."
NAMED = "update names a release by its tag: three numbers joined by dots, with or without a v first."
LONG = b'{"request": "update", "version": "' + b"9" * 5000 + b'"}\n'
NAMES_ONE = "A request names one of update, reboot, restart, report, keyfiles."
KEYS_FORM = f"keyfiles takes files: a list of lines for each of {JUMP} and {BRIDGE}, no other."
LONGEST = _line(request="keyfiles", files={BRIDGE: ["9" * updater.KEYS_LINE], JUMP: []})


@pytest.mark.parametrize(
    ("line", "said"),
    [
        (b"hunter2\n", ONE_FORM),
        (b'{"request": "hunter2"}\n', NAMES_ONE),
        (b'{"request": "update", "version": "hunter2"}\n', NAMED),
    ],
)
def test_a_request_is_held_to_its_one_form_and_never_said_back(line: bytes, said: str) -> None:
    with pytest.raises(updater.Refused) as refused:
        updater.decode(line)
    assert str(refused.value) == said
    assert "hunter2" not in said


# Capitals alone: no refusal of the updater's holds eight in a row, so eight of them in one are copied.
DRAWN_SECRET = st.text(alphabet=string.ascii_uppercase, min_size=8, max_size=24)


@st.composite
def _malformed(draw: st.DrawFn) -> tuple[str, bytes, str | None]:
    """A drawn secret, a request line and what decode says of it: a line of the one form, taken (""), or one out of
    it that holds the secret (None: refused in any words): no JSON, no object, an unknown request, a member more, wait
    or version or files out of form, a member twice, or a line past its most."""
    secret = draw(DRAWN_SECRET)
    files = {BRIDGE: [], JUMP: []}
    how = draw(
        st.sampled_from(["taken", "text", "list", "request", "more", "wait", "version", "files", "twice", "long"])
    )
    if how == "taken":
        wait = draw(st.none() | st.booleans())
        version = draw(st.from_regex(r"v?[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}", fullmatch=True))
        lines = st.lists(st.text(max_size=20), max_size=3)
        taken = draw(st.sampled_from([
            {"request": "update", "version": version}, {"request": "reboot"}, {"request": "restart"},
            {"request": "report"}, {"request": "keyfiles", "files": {BRIDGE: draw(lines), JUMP: draw(lines)}},
        ]))  # fmt: skip
        if wait is not None and taken["request"] in ("update", "reboot", "restart"):
            taken["wait"] = wait
        return "", json.dumps(taken).encode() + b"\n", ""
    request = draw(st.sampled_from(["update", "reboot", "restart", "report", "keyfiles"]))
    given = {"update": {"version": "v1.0.0"}, "keyfiles": {"files": files}}.get(request, {})
    if how == "text":
        return secret, draw(st.binary(max_size=4)) + secret.encode() + b"\n", None
    if how == "twice":
        return secret, f'{{"request": "report", "request": "{secret}"}}\n'.encode(), None
    held = draw(st.sampled_from(["{}", "v1.0.0-{}", "{}\n", "1.2.{}"])).format(secret)
    changed: object = {
        "list": [secret],
        "request": {"request": held},
        "more": {"request": request, **given, secret: draw(st.sampled_from([1, held, None]))},
        "wait": {"request": "update", "version": "v1.0.0", "wait": held},
        "version": {"request": "update", "version": held},
        "files": {"request": "keyfiles", "files": draw(st.sampled_from([
            {**files, secret: []}, {BRIDGE: [], JUMP: held}, {BRIDGE: [held, 5], JUMP: []}, held,
        ]))},
        "long": {"request": "update", "version": "9" * updater.LINE + held},
    }[how]  # fmt: skip
    return secret, json.dumps(changed).encode() + b"\n", None


@given(drawn=_malformed())
@example(drawn=("", b"\xff\n", ONE_FORM))
@example(drawn=("", b'{"request": "report", "request": "reboot"}\n', ONE_FORM))
@example(drawn=("hunter2", b'["hunter2"]\n', NAMES_ONE))
@example(drawn=("", b'{"request": "report", "wait": true}\n', "report takes nothing more."))
@example(drawn=("hunter2", _line(request="update", version="v1.0.0", hunter2=1), "update takes version and wait."))
@example(drawn=("hunter2", b'{"request": "reboot", "wait": "hunter2"}\n', "wait is true or false."))
@example(drawn=("", b'{"request": "update", "version": "v1.0.0\\n"}\n', NAMED))
@example(drawn=("", LONG, "A request is one line of 4096 bytes at most."))
@example(drawn=("", b'{"request": "keyfiles"}\n', KEYS_FORM))
@example(drawn=("hunter2", _line(request="keyfiles", files={BRIDGE: [], JUMP: [], "hunter2": []}), KEYS_FORM))
@example(drawn=("", _line(request="keyfiles", files={BRIDGE: [5], JUMP: []}), KEYS_FORM))
@example(drawn=("hunter2", _line(request="keyfiles", files={BRIDGE: [], JUMP: "hunter2"}), KEYS_FORM))
@example(drawn=("", _line(request="keyfiles", files={BRIDGE: [], JUMP: []}, wait=True), "keyfiles takes files."))
@example(drawn=("", LONGEST, "A request is one line of 1048576 bytes at most."))
@example(drawn=("", _line(request="update", version="v1.0.0", wait=False), ""))
def test_every_request_out_of_its_one_form_is_refused_in_words_that_never_say_it_back(
    drawn: tuple[str, bytes, str | None],
) -> None:
    """P10: the updater's request line of its one form is taken; one out of it is refused (in said's words where they
    are given), and the refusal holds neither the secret the line was given nor eight bytes in a row of it."""
    secret, line, said = drawn
    if said == "":
        assert updater.decode(line) == json.loads(line)
        return
    with pytest.raises(updater.Refused) as refused:
        updater.decode(line)
    told = str(refused.value)
    assert said is None or told == said, told
    assert not secret or secret not in told, told
    assert not [secret[at : at + 8] for at in range(len(secret) - 7) if secret[at : at + 8] in told], told


def _refused_peer() -> str:
    if sys.platform != "linux":
        return "The updater runs on Linux alone."
    try:
        pwd.getpwnam(names.SERVICE)
    except KeyError:
        return f"There is no account {names.SERVICE} for the updater to answer."
    return f"The updater answers {names.SERVICE} alone."


def test_the_updater_runs_on_the_distribution_s_python_alone_and_answers_one_line(tmp_path: Path) -> None:
    """As the updater's unit runs it, on the system's own python3 where there is one, a connection its standard input:
    names.py read by its path, the standard library alone, and an answer of one JSON line, to a peer that is not the
    service's account a refusal before its request is read."""
    python = _system_python()
    ours, theirs = socket.socketpair()
    with ours, theirs:
        ours.sendall(b'{"request": "report"}\n')
        done = subprocess.run(
            [python, "-I", "-S", str(UPDATER)],
            stdin=theirs,
            capture_output=True,
            cwd=tmp_path,
            env={"PATH": "/usr/bin:/bin"},
            timeout=60,
            check=False,
        )
    assert (done.returncode, done.stderr) == (0, b"")
    assert done.stdout.count(b"\n") == 1
    assert json.loads(done.stdout) == {"ok": False, "said": _refused_peer()}


READS_A_REQUEST = """import importlib.util, json, os, pwd, sys
spec = importlib.util.spec_from_file_location("updater", sys.argv[1])
updater = importlib.util.module_from_spec(spec)
sys.modules["updater"] = updater
spec.loader.exec_module(updater)
updater.peer(0, pwd.getpwuid(os.getuid()).pw_name)
releases, current, keys, check = (updater.Path(each) for each in sys.argv[2:6])
place = updater.Place(releases=releases, current=current, systemctl=lambda *_: (0, ""), nft="/usr/bin/false",
                      needrestart="/usr/bin/false", firewall=updater.Path(sys.argv[1]), keys=keys, check=check,
                      groups=dict.fromkeys(updater.KEY_FILES, os.getegid()))
said = updater.answer(sys.stdin.buffer.readline(), place)
tree = os.path.realpath(sys.argv[6])
files = [getattr(each, "__file__", None) or "" for each in list(sys.modules.values())]
print(json.dumps([said, sorted(os.path.relpath(each, tree) for each in files if each.startswith(tree + os.sep))]))
"""


@pytest.mark.skipif(sys.platform != "linux", reason="SO_PEERCRED is Linux's, where the updater runs")
@pytest.mark.parametrize("request_", ["report", "keyfiles"])
def test_the_updater_answers_a_request_on_the_distribution_s_python(host: Host, request_: str) -> None:
    """The updater loaded by its path on the system's own python3 -I -S, the peer's account the test's own: a report,
    and the key files written with their check read by its path, each read from the connection and answered; of the
    check's tree the read loads the three files it held besides the check, and writes no bytecode there (review 504's
    P1a)."""
    host.made("v2.0.0", host.root / "store.sqlite", 1)
    updater.switch(host.place, "v2.0.0")
    python = _system_python()
    ours, theirs = socket.socketpair()
    with ours, theirs:
        ours.sendall(_line(request="report") if request_ == "report" else _line(request="keyfiles", files=FILES))
        tree = host.root / "tree"
        places = [str(each) for each in (host.place.releases, host.place.current, host.place.keys, host.place.check)]
        places.append(str(tree))
        argv = [python, "-I", "-S", "-c", READS_A_REQUEST, str(UPDATER), *places]
        done = subprocess.run(argv, stdin=theirs, capture_output=True, timeout=60, check=False)
    assert (done.returncode, done.stderr) == (0, b"")
    reported = {
        "ok": True,
        "current": "v2.0.0",
        "kept": ["v2.0.0"],
        "jobs": 0,
        "reboot": updater.Path(updater.REBOOT_REQUIRED).exists(),
        "pending": False,
        "firewall": False,
        "restart": [],
    }
    keys = {"ok": True, "said": f"Key files written: {JUMP}, {BRIDGE}.", "written": [JUMP, BRIDGE]}
    loaded = ["claude_vm/__init__.py", "claude_vm/control/__init__.py", "claude_vm/control/names.py"]
    assert json.loads(done.stdout) == ([reported, []] if request_ == "report" else [keys, loaded])
    assert list(tree.rglob("__pycache__")) == []


def test_the_peer_is_held_by_its_uid() -> None:
    assert updater.credited(struct.pack("3i", 10, 20, 30)) == 20


@pytest.mark.skipif(sys.platform != "linux", reason="SO_PEERCRED is Linux's, where the updater runs")
def test_the_updater_answers_the_service_s_account_alone_by_the_kernel_s_word(tmp_path: Path) -> None:
    ours, theirs = socket.socketpair()
    with ours, theirs:
        updater.peer(theirs.fileno(), pwd.getpwuid(os.getuid()).pw_name)
        with pytest.raises(updater.Refused, match="The updater answers root alone."):
            updater.peer(theirs.fileno(), "root")
    with (tmp_path / "a-file").open("wb") as handle, pytest.raises(updater.Refused, match="to its socket alone"):
        updater.peer(handle.fileno(), "root")


def _imported(tree: ast.Module) -> set[str]:
    """The top-level modules tree imports at run time: all but those under `if TYPE_CHECKING:`."""
    checking = [
        node for node in ast.walk(tree) if isinstance(node, ast.If) and ast.unparse(node.test) == "TYPE_CHECKING"
    ]
    skipped = {id(each) for node in checking for each in ast.walk(ast.Module(body=node.body, type_ignores=[]))}
    found = set()
    for node in ast.walk(tree):
        if id(node) in skipped:
            continue
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and not node.level:
            found.add((node.module or "").split(".")[0])
    return found


def test_the_updater_imports_the_standard_library_alone_and_reads_names_py_by_its_path() -> None:
    imported = _imported(ast.parse(UPDATER.read_text()))
    assert "subprocess" in imported and imported - {"__future__"} <= sys.stdlib_module_names
    assert updater.names is not names and Path(updater.names.__file__) == Path(names.__file__)
    kept = {key: value for key, value in vars(names).items() if key.isupper() and isinstance(value, str | tuple)}
    read = {
        key: value for key, value in vars(updater.names).items() if key.isupper() and isinstance(value, str | tuple)
    }
    assert read == kept


SPELLINGS = [
    "v3.0.0",
    "3.0.0",
    "v3.0.0-rc.1",
    "3.10.2-beta.11",
    "v3.0",
    "V3.0.0",
    "v3.0.0-RC",
    "v3.0.0-",
    "1234567890.0.0",
    "",
]
ORDERED = [
    "v3.0.0-alpha",
    "v3.0.0-alpha.2",
    "v3.0.0-alpha.10",
    "v3.0.0-beta",
    "v3.0.0-rc.1",
    "v3.0.0",
    "v3.0.1",
    "v3.1.0",
    "v10.0.0",
]


def test_a_release_is_named_and_ordered_as_the_base_s_install_names_and_orders_one() -> None:
    for each in SPELLINGS:
        assert bool(updater.RELEASE.match(each)) == (bool(each) and patterns.full("release", each)), each
    for older in ORDERED:
        for newer in ORDERED:
            assert updater._newer(newer, older) == install._newer(newer, older), (newer, older)
    assert all(updater._newer(b, a) for a, b in zip(ORDERED, ORDERED[1:], strict=False))
    for each in ("dev", "v3.0", "3.0.0+local"):
        for pair in ((each, "v3.0.0"), ("v3.0.0", each)):
            with pytest.raises(updater.Refused, match=f"{re.escape(each)} is no release tag"):
                updater._newer(*pair)


# The weekly patch (card L16; X20): the release's own uv, a stand-in that says how it was run and moves the minor link
# up, never down, as `uv python upgrade` does: to the patch in `knows` by its own list, to 3.14.11 by a downloads file.
PATCHING = """#!/bin/sh
set -eu
d="$UV_PYTHON_INSTALL_DIR"
printf '%s\\n' "$*" >> "$d/../patched"
env | grep '^UV_' | sort > "$d/../patched-env"
if [ "$#" -ge 5 ]; then cp "$5" "$d/../listed"; patch=11; else patch=$(cat "$d/../knows"); fi
now=$(readlink "$d/cpython-3.14-linux-x86_64-gnu" | sed 's/^cpython-3[.]14[.]\\([0-9]*\\)-.*/\\1/') || now=0
if [ "${now:-0}" -ge "$patch" ]; then exit 0; fi
mkdir -p "$d/cpython-3.14.$patch-linux-x86_64-gnu/bin"
ln -sfn "cpython-3.14.$patch-linux-x86_64-gnu" "$d/cpython-3.14-linux-x86_64-gnu"
"""
BUILD = {
    "name": "cpython",
    "major": 3,
    "minor": 14,
    "patch": 11,
    "url": "https://github.com/astral-sh/python-build-standalone/releases/download/20261211/cpython-3.14.11.tar.gz",
    "sha256": "a" * 64,
}
LISTED = json.dumps({"cpython-3.14.11-linux-x86_64-gnu": BUILD}).encode()


def _patching(forge: Forge, knows: int = 11) -> Path:
    """The forge's first release installed, its uv the stand-in that knows 3.14.<knows>; where it says how it ran."""
    forge.release("v1.0.0", 1)
    forge.install("v1.0.0")
    uv = forge.host.place.releases / "v1.0.0" / updater.UV
    uv.write_text(PATCHING)
    uv.chmod(0o755)
    (forge.host.place.pythons.parent / "knows").write_text(f"{knows}\n")
    return forge.host.place.pythons.parent


def test_the_weekly_patch_takes_the_newest_signed_downloads_file_and_writes_no_link_outside_its_folder(
    forge: Forge,
) -> None:
    """With no patch tag published, uv's own list; then that list first and the newest python- tag of the release's
    repository after it, checked as a release is, its downloads file handed to the release's uv and nothing of the
    clone left; each run with uv's Pythons and cache under root's folders, and UV_PYTHON_INSTALL_BIN=0 (X20's F)."""
    host, said = forge.host, _patching(forge)
    host.calls.clear()
    assert updater.patch(host.place) == (
        "Python 3.14 runs from cpython-3.14.11-linux-x86_64-gnu; a unit runs the patch it started with until it is "
        "restarted."
    )
    assert (said / "patched").read_text() == "python upgrade 3.14\n"
    assert (said / "patched-env").read_text().splitlines() == [
        f"UV_CACHE_DIR={host.place.cache}",
        "UV_NO_CONFIG=1",
        "UV_PYTHON_DOWNLOADS=automatic",
        "UV_PYTHON_INSTALL_BIN=0",
        f"UV_PYTHON_INSTALL_DIR={host.place.pythons}",
    ]
    assert set(host.calls) == {LISTING}

    forge.downloads("python-20261201", json.dumps({"old": dict(BUILD, patch=10)}).encode())
    forge.downloads("python-20261211", LISTED)
    (said / "patched").unlink()
    assert updater.patch(host.place) == "Python 3.14 runs from cpython-3.14.11-linux-x86_64-gnu: no newer patch."
    plain, *listed = (said / "patched").read_text().splitlines()
    words = listed[0].split() if len(listed) == 1 else []
    assert (plain, words[:4]) == ("python upgrade 3.14", ["python", "upgrade", "3.14", "--python-downloads-json-url"])
    assert Path(words[4]).parent.name.startswith(".python-20261211.")
    assert (said / "listed").read_bytes() == LISTED
    assert sorted(each.name for each in host.place.releases.iterdir()) == [updater.LOCK, "v1.0.0"]


def test_a_stale_patch_tag_stops_no_patch_the_release_s_uv_knows(forge: Forge) -> None:
    """A tag whose file lists 3.14.11 and a release's uv that knows 3.14.13: the plain upgrade takes 3.14.13 first, and
    the tag's, run after it, moves nothing down."""
    host, said = forge.host, _patching(forge, 13)
    forge.downloads("python-20261211", LISTED)
    assert updater.patch(host.place) == (
        "Python 3.14 runs from cpython-3.14.13-linux-x86_64-gnu; a unit runs the patch it started with until it is "
        "restarted."
    )
    assert (said / "listed").read_bytes() == LISTED
    assert len((said / "patched").read_text().splitlines()) == 2


def test_a_downloads_file_its_tag_does_not_vouch_for_or_a_job_that_runs_patches_nothing(
    forge: Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A build with no SHA-256 (uv installs one unchecked), a file over DOWNLOADS_MOST, a tag signed by a key the
    signers file does not allow, and a job that still runs after the wait: each refused before uv is given a file,
    the job's before uv runs at all, nothing of a clone left."""
    host, said = forge.host, _patching(forge)
    unchecked = {key: value for key, value in BUILD.items() if key != "sha256"}
    forge.downloads("python-20261211", json.dumps({"cpython-3.14.11": unchecked}).encode())
    with pytest.raises(updater.Refused, match="has no SHA-256 of 64 hex digits: uv would install it unchecked"):
        updater.patch(host.place)
    forge.downloads("python-20261212", b" " * updater.DOWNLOADS_MOST + LISTED)
    over = f"The tag python-20261212's {updater.DOWNLOADS} is over {updater.DOWNLOADS_MOST} bytes."
    with pytest.raises(updater.Refused, match=re.escape(over)):
        updater.patch(host.place)
    forge.downloads("python-20261213", LISTED, _key(host.root, "stranger"))
    with pytest.raises(updater.Refused, match="The tag python-20261213 is no release signed by"):
        updater.patch(host.place)
    monkeypatch.setattr(updater, "WAIT", 0.05)
    monkeypatch.setattr(updater, "POLL", 0.01)
    host.listed[:] = [[(JOB, "active")]]
    host.calls.clear()
    with pytest.raises(updater.Refused, match=STILL):
        updater.patch(host.place)
    assert {call[0] for call in host.calls} == {"list-units"}
    assert (said / "patched").read_text().splitlines() == ["python upgrade 3.14"] * 3
    assert not (said / "listed").exists()
    assert sorted(each.name for each in host.place.releases.iterdir()) == [updater.LOCK, "v1.0.0"]


@pytest.mark.parametrize(
    ("body", "said"),
    [
        (b"[]", "python-downloads.json names no build of Python."),
        (b"{}", "python-downloads.json names no build of Python."),
        (b'{"a": {}, "a": {}}', "python-downloads.json is no JSON object with no member twice."),
        (b"\xff", "python-downloads.json is no JSON object with no member twice."),
        (b'{"a": 1}', "A build python-downloads.json names is not fetched over https."),
        (json.dumps({"a": dict(BUILD, url="http://example.org/x")}).encode(), "is not fetched over https."),
        (json.dumps({"a": dict(BUILD, sha256="A" * 64)}).encode(), "has no SHA-256 of 64 hex digits"),
        (json.dumps({"a": dict(BUILD, sha256="a" * 63)}).encode(), "has no SHA-256 of 64 hex digits"),
        (json.dumps({"a": BUILD, "b": dict(BUILD, sha256=None)}).encode(), "has no SHA-256 of 64 hex digits"),
    ],
)
def test_a_downloads_file_is_held_whole_to_builds_each_with_its_sha_256(body: bytes, said: str) -> None:
    with pytest.raises(updater.Refused) as refused:
        updater.downloads(body)
    assert said in str(refused.value)
    assert updater.downloads(LISTED) == {"cpython-3.14.11-linux-x86_64-gnu": BUILD}


def test_the_report_names_the_units_an_update_left_to_restart_and_whether_the_firewall_s_table_is_loaded(
    host: Host,
) -> None:
    """A unit of the product whose main process runs a patch the minor link no longer points to, read from
    /proc/<pid>/exe (needrestart sees no patch: X20's C), and one needrestart's batch mode says runs a replaced library
    (X20's H); never a job's, which runs its patch until it ends, nor a unit on the current patch, one not the
    product's or one stopped. The table is nft's word, NO_FIREWALL where no firewall is installed."""
    pythons = host.place.pythons
    for patch in ("3.14.10", "3.14.11"):
        (pythons / f"cpython-{patch}-linux-x86_64-gnu" / "bin").mkdir(parents=True)
    (pythons / "cpython-3.14-linux-x86_64-gnu").symlink_to("cpython-3.14.11-linux-x86_64-gnu")
    older = pythons.resolve() / "cpython-3.14.10-linux-x86_64-gnu" / "bin" / "python3.14"
    newer = pythons.resolve() / "cpython-3.14.11-linux-x86_64-gnu" / "bin" / "python3.14"
    running = {
        names.SERVICE_UNIT: ("active", "101", older),
        names.KEYS_UNIT: ("active", "102", newer),
        names.SSH_AGENT_UNIT: ("active", "103", Path("/usr/bin/ssh-agent")),
        JOB: ("active", "104", older),
        "other.service": ("active", "105", older),
        names.KICK_UNIT: ("inactive", "0", older),
    }
    for _, pid, exe in running.values():
        (host.root / "proc" / pid).mkdir(parents=True, exist_ok=True)
        (host.root / "proc" / pid / "exe").unlink(missing_ok=True)
        (host.root / "proc" / pid / "exe").symlink_to(exe)

    def systemctl(*words: str) -> tuple[int, str]:
        if words == LISTING:
            return 0, "".join(f"{unit} loaded {state} running a unit\n" for unit, (state, _, _) in running.items())
        assert words[:3] == ("show", "--property=MainPID", "--value")
        return 0, running[words[3]][1] + "\n"

    answering = host.root / "nft"
    answering.write_text("#!/bin/sh\nexit 0\n")
    answering.chmod(0o755)
    held = [names.SSH_AGENT_UNIT, JOB, "cron.service", names.SERVICE_UNIT]
    needrestart = host.root / "needrestart"
    lines = "".join(f"{updater.HELD_BACK} {unit}\\n" for unit in held)
    needrestart.write_text(f'#!/bin/sh\n[ "$*" = "-b -r l" ] || exit 2\nprintf "NEEDRESTART-VER: 3.6\\n{lines}"\n')
    needrestart.chmod(0o755)
    host.place.firewall.parent.mkdir(parents=True, exist_ok=True)
    host.place.firewall.write_text("")
    place = dataclasses.replace(
        host.place, systemctl=systemctl, proc=host.root / "proc", nft=str(answering), needrestart=str(needrestart)
    )
    said = updater.report(place)
    assert (said["restart"], said["firewall"], said["jobs"]) == ([names.SERVICE_UNIT, names.SSH_AGENT_UNIT], True, 1)
    refused = updater.report(dataclasses.replace(place, nft=updater.REFUSING, needrestart=updater.REFUSING))
    assert (refused["firewall"], refused["restart"]) == (False, [names.SERVICE_UNIT])
    assert updater.report(dataclasses.replace(place, nft=str(host.root / "no-nft")))["firewall"] is None
    host.place.firewall.unlink()
    assert updater.report(place)["firewall"] == updater.NO_FIREWALL


def test_the_patch_unit_runs_the_updater_with_patch_and_a_refusal_ends_it_with_exit_1(tmp_path: Path) -> None:
    """As the patch's unit runs it: no release installed here, so it says why on its standard error and ends with 1."""
    python = _system_python()
    done = subprocess.run(
        [python, "-I", "-S", str(UPDATER), updater.PATCH],
        capture_output=True,
        cwd=tmp_path,
        env={"PATH": "/usr/bin:/bin"},
        timeout=60,
        check=False,
    )
    said = f"{names.CURRENT} names no release the updater installed: nothing is patched.\n"
    assert (done.returncode, done.stdout, done.stderr.decode()) == (1, b"", said)


def _first(forge: Forge, version: str, **changed: str) -> dict[str, object]:
    """control's FIRST request for version, as the bootstrap sends it, on a machine whose ip says the control VM's
    address is eth0's."""
    ip = forge.host.root / "ip"
    ip.write_text(f"#!/bin/sh\necho '2: eth0    inet {ADDRESS}/24 brd 192.0.2.255 scope global eth0'\n")
    ip.chmod(0o755)
    request = {"version": version, "repository": str(forge.bare), "signers": forge.signers, "name": NAME}
    request |= {"agents": "agents0", "address": ADDRESS, **changed}
    place = dataclasses.replace(forge.host.place, ip=str(ip))
    return updater.installing(json.dumps(request).encode(), place)


def _played(forge: Forge) -> list[dict[str, object]]:
    played = forge.host.root / "played"
    return [json.loads(line) for line in played.read_text().splitlines()] if played.exists() else []


def _alone(folder: Path) -> None:
    """Every file and folder of folder root's, as the updater's own, and writable by no other."""
    for each in [folder, *folder.rglob("*")]:
        found = each.lstat()
        assert found.st_uid == os.geteuid() and (stat.S_ISLNK(found.st_mode) or not found.st_mode & 0o022), each


def test_the_first_install_takes_the_release_by_its_tag_checked_and_synced_runs_its_own_role_and_switches_once(
    forge: Forge,
) -> None:
    """control's install of the computer's release on a machine with none (card L18b): fetched by its signed tag and
    synced as an update's is, root's alone, its role run by the release's own ansible-playbook from its own roles/ with
    the control VM's values, the owner's interface the one ip says holds its address, its role making current; run
    again, the kept release is checked again, its role run again and nothing switched."""
    host, releases = forge.host, forge.host.place.releases
    forge.release("v1.0.0", 1)
    (host.root / "role-changed").write_text("7")
    # The real role makes current where none is, so the answer says it runs now with no switch (review 560's L2).
    (host.root / "role-links").write_text(str(host.place.current))
    assert _first(forge, "v1.0.0") == {
        "ok": True,
        "said": "v1.0.0 is installed: 7 of its role's tasks changed something; it runs now.",
        "release": "v1.0.0",
        "changed": 7,
    }
    folder = releases / "v1.0.0"
    assert host.place.current.resolve() == folder.resolve()
    assert json.loads((folder / updater.RECORD).read_text())["repository"] == str(forge.bare)
    assert not (folder / updater.ENVIRONMENT / ".lock").exists()
    _alone(folder)
    [played] = _played(forge)
    playbook = str(folder / updater.ENVIRONMENT / "bin" / PLAYBOOK)
    assert played["argv"][:5] == [playbook, "-i", "localhost,", "-c", "local"]
    assert f"roles_path = {folder / 'roles'}\n" in str(played["config"])
    assert f"interpreter_python = {updater.SYSTEM_PYTHON}\n" in str(played["config"])
    assert played["given"] == {
        "controller_release": "v1.0.0",
        "controller_name": NAME,
        "controller_bridge": "agents0",
        "controller_owner_interface": "eth0",
        "controller_listen": [],
        "controller_own": False,
    }
    assert played["cwd"] == os.path.realpath(str(played["home"])) and not Path(str(played["cwd"])).exists()
    kept = folder.stat().st_ino
    (host.root / "role-changed").write_text("0")
    answered = _first(forge, "v1.0.0")
    assert answered["said"] == "v1.0.0 runs, installed as its role has it: nothing changed."
    assert folder.stat().st_ino == kept and len(_played(forge)) == 2
    assert sorted(each.name for each in releases.iterdir()) == [updater.LOCK, "v1.0.0"]


def _without_git(root: Path) -> Path:
    """A folder of links to every program in the updater's PATH but git, as Ubuntu's minimal cloud image has none."""
    folder = root / "no-git"
    folder.mkdir()
    for each in updater.PATH.split(os.pathsep):
        for found in sorted(Path(each).iterdir()) if Path(each).is_dir() else ():
            if found.name != updater.GIT and not (folder / found.name).exists() and os.access(found, os.X_OK):
                (folder / found.name).symlink_to(found)
    return folder


def test_the_first_install_installs_git_by_apt_where_the_machine_has_none_and_then_fetches_with_it(
    forge: Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no git on the updater's PATH (Ubuntu's minimal cloud image, X19), apt's lists updated and then git alone
    installed, noninteractive and waiting for dpkg's lock, before the fetch, which runs the git installed; where git
    is there, apt is never asked; an install that fails is refused naming git, in apt's words, nothing fetched."""
    host = forge.host
    forge.release("v1.0.0", 1)
    farm, record = _without_git(host.root), host.root / "apt-and-git"
    git = host.root / "git"
    git.write_text(f'#!/bin/sh\necho git >> {record}\nexec {shutil.which("git", path=updater.PATH)} "$@"\n')
    git.chmod(0o755)
    apt = host.root / "apt-get"
    apt.write_text(
        f'#!/bin/sh\nprintf "%s %s\\n" "$DEBIAN_FRONTEND" "$*" >> {record}\n[ "$4" = install ] || exit 0\n'
        f'[ ! -e {host.root}/apt-fails ] || {{ echo "E: Unable to locate package git" >&2; exit 100; }}\n'
        f"ln -s {git} {farm}/git\n"
    )
    apt.chmod(0o755)
    host.place = dataclasses.replace(host.place, apt=str(apt))
    (host.root / "role-links").write_text(str(host.place.current))
    assert _first(forge, "v1.0.0")["ok"] is True and not record.exists(), "where git is there, apt is never asked"
    host.place.current.unlink()
    shutil.rmtree(host.place.releases / "v1.0.0")
    monkeypatch.setitem(updater.ENV, "PATH", str(farm))
    (host.root / "apt-fails").write_text("")
    lock = f"-o DPkg::Lock::Timeout={updater.APT_LOCK:g} -q"
    answered = _first(forge, "v1.0.0")
    assert answered == {
        "ok": False,
        "said": "This machine has no git to fetch a release with, and it was not installed: apt-get install git ended"
        " with exit 100: E: Unable to locate package git.",
    }
    assert not (host.place.releases / "v1.0.0").exists() and not host.place.current.exists()
    record.unlink()
    (host.root / "apt-fails").unlink()
    assert _first(forge, "v1.0.0")["ok"] is True
    said = record.read_text().splitlines()
    assert said[:2] == [
        f"noninteractive {lock} update",
        f"noninteractive {lock} install --yes --no-install-recommends git",
    ]
    assert said[2:] and set(said[2:]) == {"git"}, "the fetch runs the git apt installed, after it"
    assert host.place.current.resolve() == (host.place.releases / "v1.0.0").resolve()


def test_a_stop_at_each_step_of_the_first_install_is_finished_by_running_it_again(
    forge: Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Killed in the sync, with no handler run, after the role and after the switch: the next run fetches again what
    has no record, and otherwise checks the kept release again, runs its role again and switches where current does
    not name it."""
    forge.release("v1.0.0", 1)
    host = forge.host
    role, switch = updater._role, updater.switch

    def in_sync(*words: object) -> None:
        raise Killed("_synced")

    def after(done: Callable[..., object], name: str) -> Callable[..., object]:
        def killed(*words: object) -> object:
            done(*words)
            raise Killed(name)

        return killed

    steps = {"_synced": in_sync, "_role": after(role, "_role"), "switch": after(switch, "switch")}
    for step, kill in steps.items():
        shutil.rmtree(host.place.releases)
        host.place.current.unlink(missing_ok=True)
        with monkeypatch.context() as patched:
            patched.setattr(updater, step, kill)
            if step == "_synced":
                patched.setattr(updater, "_removed", lambda _path: None)
            with pytest.raises(Killed):
                _first(forge, "v1.0.0")
        assert (host.place.releases / "v1.0.0").is_dir(), step
        answered = _first(forge, "v1.0.0")
        assert answered["ok"] is True and answered["release"] == "v1.0.0", step
        assert host.place.current.resolve().name == "v1.0.0", step
        _alone(host.place.releases / "v1.0.0")


def test_a_run_again_takes_the_newer_of_the_computer_s_release_and_the_one_current_names(forge: Forge) -> None:
    """Review 538's road: the computer's newer release, which an update refuses, is fetched, its whole role run and
    current switched to it by one rename; an older one leaves current's release, checked again and its role run."""
    host = forge.host
    forge.release("v1.0.0", 1)
    forge.release("v1.1.0", 1)
    forge.install("v1.0.0")
    said = "v1.1.0 is installed: 0 of its role's tasks changed something; it runs now."
    assert _first(forge, "v1.1.0")["said"] == said
    assert host.place.current.resolve().name == "v1.1.0"
    answered = _first(forge, "v1.0.0")
    assert (answered["release"], host.place.current.resolve().name) == ("v1.1.0", "v1.1.0")
    assert [each["given"]["controller_release"] for each in _played(forge)] == ["v1.1.0", "v1.1.0"]


def test_the_first_install_refuses_an_update_cut_short_a_tag_its_signers_do_not_vouch_for_and_a_failed_role(
    forge: Forge,
) -> None:
    """Each refused in the updater's words, current left as it was: an update a crash cut short names what finishes
    it; a tag another key signed is never checked out; a role that fails says its last words."""
    host = forge.host
    forge.release("v1.0.0", 1)
    forge.release("v1.1.0", 1, key=_key(host.root, "another"))
    (host.place.releases / updater.PENDING).write_text(json.dumps({"from": "v0.9.0", "to": "v1.0.0"}))
    answered = _first(forge, "v1.0.0")
    assert answered["ok"] is False and "only the controller's own update finishes" in str(answered["said"])
    assert not (host.place.releases / "v1.0.0").exists() and not host.place.current.exists()
    (host.place.releases / updater.PENDING).unlink()
    answered = _first(forge, "v1.1.0")
    assert answered["ok"] is False and not (host.place.releases / "v1.1.0").exists(), answered
    (host.root / "role-exit").write_text("2")
    answered = _first(forge, "v1.0.0")
    assert answered == {"ok": False, "said": answered["said"]} and "v1.0.0's role ended with exit 2" in answered["said"]
    assert not host.place.current.exists()


@pytest.mark.parametrize(
    ("changed", "said"),
    [
        ({"version": "main"}, "first names a release by its tag"),
        ({"address": "192.0.2.300"}, "first names the control VM's address"),
        ({"name": 3}, "first takes version, repository, signers, name, agents, address"),
        ({"bridge": "agents0"}, "first takes version, repository, signers, name, agents, address"),
        ({"agents": None}, "first takes version, repository, signers, name, agents, address"),
    ],
)
def test_a_first_request_out_of_its_form_is_refused_before_anything_is_fetched(
    host: Host, changed: dict[str, object], said: str
) -> None:
    request = {"version": "v1.0.0", "repository": "r", "signers": "s", "name": NAME, "agents": "b", "address": ADDRESS}
    given = {key: value for key, value in {**request, **changed}.items() if value is not None}
    answered = updater.installing(json.dumps(given).encode(), host.place)
    assert answered["ok"] is False and str(answered["said"]).startswith(said), answered
    assert list(host.place.releases.iterdir()) == []


def test_the_first_install_checks_the_tag_against_the_computer_s_signers_whatever_the_machine_s_file_holds(
    forge: Forge,
) -> None:
    """A fresh control VM has no signers file of its own, its role writes it, and one that holds another key decides
    nothing: the request's signers vouch for the tag (review 560's H2, P1 and P1b)."""
    host = forge.host
    forge.release("v1.0.0", 1)
    host.place.signers.unlink()
    assert _first(forge, "v1.0.0")["ok"] is True
    shutil.rmtree(host.place.releases)
    host.place.current.unlink()
    another = _key(host.root, "another")
    public = (another.parent / f"{another.name}.pub").read_text().split()
    host.place.signers.write_text(f'{PRINCIPAL} namespaces="git" {public[0]} {public[1]}\n')
    assert _first(forge, "v1.0.0")["ok"] is True


def test_a_kept_release_whose_tracked_file_changed_is_refused_and_its_role_not_run(forge: Forge) -> None:
    """A kept release is checked again before its own role runs as root: one changed from its tag is refused (review
    560's H2, P2)."""
    forge.release("v1.0.0", 1)
    assert _first(forge, "v1.0.0")["ok"] is True
    tracked = forge.host.place.releases / "v1.0.0" / "lib" / "claude_vm" / "control" / "install.py"
    with tracked.open("a") as changed:
        changed.write("# changed\n")
    answered = _first(forge, "v1.0.0")
    assert answered["ok"] is False and "changed from its tag" in str(answered["said"]), answered
    assert len(_played(forge)) == 1


def test_the_first_install_holds_the_updater_s_lock_refuses_while_a_job_runs_and_takes_one_interface(
    forge: Forge,
) -> None:
    """Another request holding the lock is said as busy, nothing fetched; a job that runs leaves current as it was; an
    address two interfaces hold is refused (review 560's M2, P3, P4 and P5)."""
    host = forge.host
    forge.release("v1.0.0", 1)
    forge.release("v1.1.0", 1)
    updater._made(host.place, host.place.releases)
    with updater._held(host.place):
        answered = _first(forge, "v1.0.0")
    assert answered == {"ok": False, "said": answered["said"], "busy": True} and "under way" in str(answered["said"])
    assert not (host.place.releases / "v1.0.0").exists()
    forge.install("v1.0.0")
    host.listed[:] = [[(JOB, "active")]]
    answered = _first(forge, "v1.1.0")
    assert answered["ok"] is False and str(answered["said"]).startswith("A job runs"), answered
    assert host.place.current.resolve().name == "v1.0.0" and not (host.place.releases / "v1.1.0").exists()
    host.listed[:] = []
    ip = host.root / "ip"
    two = f"2: eth0    inet {ADDRESS}/24 scope global eth0\n3: eth1    inet {ADDRESS}/24 scope global eth1\n"
    ip.write_text(f"#!/bin/sh\nprintf '{two}'\n")
    place = dataclasses.replace(host.place, ip=str(ip))
    request = {"version": "v1.1.0", "repository": str(forge.bare), "signers": forge.signers, "name": NAME}
    request |= {"agents": "agents0", "address": ADDRESS}
    answered = updater.installing(json.dumps(request).encode(), place)
    assert answered["ok"] is False and str(answered["said"]).startswith("No one interface"), answered


READ = names.JOB_UNIT.replace("@", "@r1")
DEPLOY = names.JOB_UNIT.replace("@", "@d1")


def _job(host: Host, job: str, unit: str, method: str) -> Path:
    """A job's folder as the service's starter leaves it under the jobs' folder: its unit file and its inputs."""
    folder = host.place.jobs / job
    folder.mkdir()
    (folder / starter.UNIT).write_text(json.dumps({"unit": unit, "invocation": "0" * 32}))
    (folder / service_jobs.INPUTS).write_text(json.dumps({"method": method, "arguments": {}}))
    return folder


def _installing(place: updater.Place) -> str:
    """first's look at the jobs (card L88a): what _idle waited, without wait, in an install's words."""
    return updater._waited(updater._idle(place, False, tail=updater.UNINSTALLED))


def test_only_the_service_s_own_status_read_is_waited_for_and_any_other_job_refuses_at_once(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card L88a, in process (_idle without wait, as first, serve and patch call it): a unit whose job's folder says
    names.READ_STATUS is waited for, its end said, and so is one no folder names yet while a read's folder names no
    unit yet and is younger than NAMING, until it is named; any other job, a unit unnamed with no read starting, or
    one still unnamed NAMING after its first sighting, a unit a second folder names for another method, or files not
    the service's account's refuse; a read past READ_WAIT is refused naming it. The copies of the starter's names, the
    bounds, the service's record bound and no seat of admission.table admitting anyone to the read's method held."""
    assert updater.READ_WAIT == status_read.DEADLINE_MOST + units.STOP and updater.NAMING == units.START
    assert (updater.JOB_UNIT_FILE, updater.JOB_INPUTS) == (starter.UNIT, service_jobs.INPUTS)
    assert updater.KEYS_LINE >= service_jobs.RECORD_MOST
    made = types.SimpleNamespace(operation=lambda method, verb, _: api.Operation(method, verb, _noop_handler))
    read = status_read.operation(made, _noop_handler)  # type: ignore[arg-type]
    seats = admission.table({read.method: read})
    assert read.method == names.READ_STATUS and not any(names.READ_STATUS in methods for methods in seats.values())
    monkeypatch.setattr(updater, "POLL", 0.0)
    monkeypatch.setattr(updater, "READ_WAIT", 1.0)
    monkeypatch.setattr(updater, "NAMING", 1.0)
    _job(host, "r1", READ, names.READ_STATUS)
    _job(host, "d1", DEPLOY, names.DEPLOY)
    refused = updater.UNINSTALLED
    rows = [
        ([[]], {}, ""),
        ([[(READ, "active")], [(READ, "deactivating")], []], {}, "Waited 0 s for the controller's status read to end."),
        ([[(READ, "active"), (DEPLOY, "active")]], {}, f"A job runs ({READ}, {DEPLOY}): {refused}"),
        ([[(JOB, "activating")]], {}, f"A job runs ({JOB}): {refused}"),
        ([[(READ, "active")]], {"service": os.geteuid() + 1}, f"A job runs ({READ}): {refused}"),
        ([[(READ, "active")]], {"jobs": host.root / "nowhere"}, f"A job runs ({READ}): {refused}"),
    ]
    said = []
    for listed, changed, _ in rows:
        host.listed[:] = listed
        host.calls.clear()
        try:
            said.append(_installing(dataclasses.replace(host.place, **changed)))
        except updater.Refused as refusal:
            said.append(str(refusal))
            assert host.calls.count(updater.LISTING) == 1, listed
    assert said == [row[2] for row in rows]
    _job(host, "r0", READ, names.DESTROY)
    host.listed[:] = [[(READ, "active")]]
    with pytest.raises(updater.Refused, match=re.escape(f"A job runs ({READ}): {refused}")):
        _installing(host.place)
    shutil.rmtree(host.place.jobs / "r0")
    starting = (_job(host, "r2", JOB, names.READ_STATUS) / starter.UNIT).read_bytes()
    (host.place.jobs / "r2" / starter.UNIT).unlink()
    monkeypatch.setattr(updater, "NAMING", 0.0)
    host.listed[:] = [[(JOB, "activating")]]
    with pytest.raises(updater.Refused, match=re.escape(f"A job runs ({JOB}): {refused}")):
        _installing(host.place)
    monkeypatch.setattr(updater, "NAMING", 0.2)
    monkeypatch.setattr(updater, "POLL", 0.02)
    monkeypatch.setattr(updater, "READ_WAIT", 5.0)
    host.calls.clear()

    def young(*words: str) -> tuple[int, str]:
        os.utime(host.place.jobs / "r2" / service_jobs.INPUTS)
        return host.place.systemctl(*words)

    with pytest.raises(updater.Refused) as unnamed:
        _installing(dataclasses.replace(host.place, systemctl=young))
    assert str(unnamed.value) == f"A job runs ({JOB}): {refused}" and host.calls.count(updater.LISTING) > 1
    monkeypatch.setattr(updater, "POLL", 0.0)
    monkeypatch.setattr(updater, "READ_WAIT", 1.0)
    monkeypatch.setattr(updater, "NAMING", 1.0)
    os.utime(host.place.jobs / "r2" / service_jobs.INPUTS, (0, 0))
    host.listed[:] = [[(JOB, "activating")], []]
    host.calls.clear()
    with pytest.raises(updater.Refused, match=re.escape(f"A job runs ({JOB}): {refused}")):
        _installing(host.place)
    assert host.calls.count(updater.LISTING) == 1
    os.utime(host.place.jobs / "r2" / service_jobs.INPUTS)
    listings = [0]

    def answered(*words: str) -> tuple[int, str]:
        listings[0] += words == updater.LISTING
        if listings[0] == 2:
            (host.place.jobs / "r2" / starter.UNIT).write_bytes(starting)
        return host.place.systemctl(*words)

    host.listed[:] = [[(JOB, "activating")], [(JOB, "active")], []]
    assert _installing(dataclasses.replace(host.place, systemctl=answered)).startswith("Waited 0 s")
    assert listings == [3]
    host.listed[:] = [[(READ, "active")]]
    monkeypatch.setattr(updater, "READ_WAIT", 0.05)
    with pytest.raises(updater.Refused) as outlasted:
        _installing(host.place)
    assert str(outlasted.value) == f"A job runs ({READ}, the controller's status read, still after 0.05 s): {refused}"
    assert host.calls.count(updater.LISTING) > 1


def _noop_handler(*_: object) -> None:
    """A handler that is never called."""


def test_an_update_without_wait_says_in_one_sentence_first_that_it_waited_for_the_service_s_status_read(
    forge: Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card L88a: an update asked without wait while the service's own status read runs at its first look, then at its
    drain's alone, then at both, answers with one waited sentence first, then the update's own words; the controller
    scenario's driver takes off every waited sentence an answer begins with."""
    host = forge.host
    for tag in ("v1.0.0", "v1.1.0", "v1.2.0", "v1.3.0"):
        forge.release(tag, 1)
    forge.install("v1.0.0")
    monkeypatch.setattr(updater, "POLL", 0.0)
    _job(host, "r1", READ, names.READ_STATUS)
    waited = "Waited 0 s for the controller's status read to end."
    host.listed[:] = [[(READ, "active")], [], []]
    first = host.ask(request="update", version="v1.1.0")
    host.listed[:] = [[], [(READ, "active")], [(READ, "active")], [], []]
    drained = host.ask(request="update", version="v1.2.0")
    host.listed[:] = [[(READ, "active")], [], [(READ, "active")], [(READ, "active")], [], []]
    both = host.ask(request="update", version="v1.3.0")
    assert first == {"ok": True, "said": f"{waited} v1.1.0 runs; v1.0.0 is kept to go back to."}
    assert drained == {"ok": True, "said": f"{waited} v1.2.0 runs; v1.1.0 is kept to go back to."}
    assert both == {"ok": True, "said": f"{waited} v1.3.0 runs; v1.2.0 is kept to go back to."}
    twice = {"ok": True, "said": f"{waited} {waited} v1.2.0 runs.", "waited": waited}
    unwaited = _driver()._unwaited
    assert unwaited(first)["said"] == "v1.1.0 runs; v1.0.0 is kept to go back to."
    assert unwaited(twice) == {"ok": True, "said": "v1.2.0 runs."}


def test_a_request_and_an_update_s_drain_without_wait_wait_for_the_service_s_status_read_alone(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card L88a: a request without wait (here a restart) asked while the service's own status read runs waits for
    it and says so, and is refused at once, in its own words, for a deploy's job; an update's last look (_drained),
    the job socket stopped, waits for a read with the socket open again, then stops it, says so and goes on, and is
    refused for a deploy's job with the socket started again."""
    monkeypatch.setattr(updater, "POLL", 0.0)
    monkeypatch.setattr(updater, "READ_WAIT", 1.0)
    _job(host, "r1", READ, names.READ_STATUS)
    _job(host, "d1", DEPLOY, names.DEPLOY)
    waited = "Waited 0 s for the controller's status read to end."
    host.listed[:] = [[(READ, "active")], []]
    restarted = host.ask(request="restart")
    host.listed[:] = [[(DEPLOY, "active")]]
    deploying = host.ask(request="restart")
    assert restarted == {"ok": True, "said": f"{waited} {names.SERVICE_UNIT} is restarted."}
    assert deploying == {"ok": False, "said": f"A job runs ({DEPLOY}): {updater.ASK_AGAIN}"}
    socket = names.JOB_SOCKET_UNIT
    host.listed[:] = [[(READ, "active")], [(READ, "active")], [], [(READ, "active")], [(READ, "active")], [], []]
    host.calls.clear()
    monkeypatch.setattr(updater, "POLL", 0.2)
    drained = updater._drained(host.place, False)
    monkeypatch.setattr(updater, "POLL", 0.0)
    assert drained is not None and drained >= 0.4
    acts = [words for words in host.calls if words[-1:] == (socket,)]
    assert [words[0] for words in acts] == ["stop", "start", "stop", "start", "stop"]
    assert (updater._waited(None, None), updater._waited(0.4, None, 0.3)) == ("", waited.replace("0 s", "1 s"))
    host.listed[:] = [[(DEPLOY, "active")]]
    host.calls.clear()
    with pytest.raises(updater.Refused, match=re.escape(f"A job runs ({DEPLOY}): {updater.ASK_AGAIN}")):
        updater._drained(host.place, False)
    assert [words[0] for words in host.calls if words[-1:] == (socket,)] == ["stop", "start"]


def test_a_hand_over_asked_while_the_service_s_status_read_runs_waits_for_it_and_a_stop_meanwhile_changes_nothing(
    forge: Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card L88a: bridged, the hand-over's install, asked while the service's own status read runs, waits and goes on
    once it has ended, its answer saying it waited; stopped while it waits (Killed at a listing, as the step's ssh
    lost), nothing is played, switched or marked, and the lock is free again."""
    host = forge.host
    monkeypatch.setattr(updater, "POLL", 0.0)
    ip = host.root / "ip"
    ip.write_text(f"#!/bin/sh\necho '2: eth0    inet {ADDRESS}/24 brd 192.0.2.255 scope global eth0'\n")
    ip.chmod(0o755)
    place = dataclasses.replace(host.place, ip=str(ip))
    forge.release("v1.0.0", 1)
    forge.install("v1.0.0")
    played = len(_played(forge))
    _job(host, "r1", READ, names.READ_STATUS)
    named = "control.tail0123.ts.net"
    reading = [(READ, "active")]
    host.listed[:] = [reading]
    listings = [0]

    def stopping(*words: str) -> tuple[int, str]:
        listings[0] += words == updater.LISTING
        if listings[0] == 2:
            raise Killed(words[0])
        return host.place.systemctl(*words)

    with pytest.raises(Killed):
        updater.bridged(dataclasses.replace(place, systemctl=stopping), named, ADDRESS)
    assert len(_played(forge)) == played and not os.path.lexists(host.place.handed)
    assert host.place.current.resolve().name == "v1.0.0" and listings == [2]
    host.listed[:] = [reading, reading, []]
    (host.root / "role-changed").write_text("1")
    bridged = updater.bridged(place, named, ADDRESS)
    waited = "Waited 0 s for the controller's status read to end."
    assert bridged == {
        "ok": True,
        "said": f"{waited} v1.0.0 is installed: 1 of its role's tasks changed something.",
        "release": "v1.0.0",
        "changed": 1,
        "waited": waited,
    }
    assert json.loads(host.place.handed.read_text()) == {"name": named}


def test_the_installed_release_is_installed_again_under_the_tailnet_s_name_and_handed_over_once(forge: Forge) -> None:
    """renamed and bridged (card L18i): with no release installed, refused, nothing run; with one, current's release
    checked against the machine's signers file and its role run again under the name given, nothing switched; bridged
    names the address's interface the agents' bridge and none the owner's, then marks the controller, which a role
    that fails leaves unmarked, and is refused once it is marked."""
    host = forge.host
    ip = host.root / "ip"
    ip.write_text(f"#!/bin/sh\necho '2: eth0    inet {ADDRESS}/24 brd 192.0.2.255 scope global eth0'\n")
    ip.chmod(0o755)
    place = dataclasses.replace(host.place, ip=str(ip))
    named = "control.tail0123.ts.net"
    refused = updater.renamed(place, named, "agents0", ADDRESS)
    forge.release("v1.0.0", 1)
    forge.install("v1.0.0")
    (host.root / "role-changed").write_text("2")
    kept = (host.place.releases / "v1.0.0").stat().st_ino
    answered = updater.renamed(place, named, "agents0", ADDRESS)
    assert refused == {"ok": False, "said": "No release of control's is installed here: control installs one first."}
    said = "v1.0.0 is installed: 2 of its role's tasks changed something."
    assert answered == {"ok": True, "said": said, "release": "v1.0.0", "changed": 2}
    [played] = _played(forge)
    assert played["given"] == {
        "controller_release": "v1.0.0",
        "controller_name": named,
        "controller_bridge": "agents0",
        "controller_owner_interface": "eth0",
        "controller_listen": [],
        "controller_own": False,
    }
    assert (host.place.releases / "v1.0.0").stat().st_ino == kept
    (host.root / "role-exit").write_text("2")
    failed = updater.bridged(place, named, ADDRESS)
    assert failed["ok"] is False and not os.path.lexists(host.place.handed), failed
    (host.root / "role-exit").unlink()
    (host.root / "role-changed").write_text("1")
    bridged = updater.bridged(place, named, ADDRESS)
    assert bridged["ok"] is True and _played(forge)[2]["given"] == {
        "controller_release": "v1.0.0",
        "controller_name": named,
        "controller_bridge": "eth0",
        "controller_owner_interface": "",
        "controller_listen": [],
        "controller_own": False,
    }
    assert json.loads(host.place.handed.read_text()) == {"name": named}
    assert updater.bridged(place, named, ADDRESS)["said"].startswith("This controller was handed over")
    assert len(_played(forge)) == 3


def test_a_machine_of_the_person_s_own_keeps_its_interfaces_at_the_hand_over(forge: Forge) -> None:
    """Review 687's H6: where the role last ran for a machine of the person's own (the inputs' OWN, control --on),
    renamed and bridged run it again for one, the interface holding the address the owner's before the hand-over and
    after it, the agents' bridge the placeholder still; FIRST takes OWN as yes alone."""
    host = forge.host
    ip = host.root / "ip"
    ip.write_text(f"#!/bin/sh\necho '2: eth0    inet {ADDRESS}/24 brd 192.0.2.255 scope global eth0'\n")
    ip.chmod(0o755)
    place = dataclasses.replace(host.place, ip=str(ip))
    host.place.inputs.parent.mkdir(parents=True, exist_ok=True)
    host.place.inputs.write_text(json.dumps({"name": NAME, "agents": "agents0", "own": True}))
    host.place.inputs.chmod(0o644)
    forge.release("v1.0.0", 1)
    forge.install("v1.0.0")
    (host.root / "role-changed").write_text("1")
    named = "control.tail0123.ts.net"
    assert updater.renamed(place, named, "agents0", ADDRESS)["ok"] is True
    assert updater.bridged(place, named, ADDRESS)["ok"] is True
    own = {"controller_release": "v1.0.0", "controller_name": named, "controller_bridge": "agents0"}
    own |= {"controller_owner_interface": "eth0", "controller_listen": [], "controller_own": True}
    assert [each["given"] for each in _played(forge)] == [own, own]
    request = {"version": "v1.0.0", "repository": "r", "signers": "s", "name": NAME, "agents": "b", "address": ADDRESS}
    answered = updater.installing(json.dumps({**request, updater.OWN: "no"}).encode(), host.place)
    assert answered["ok"] is False and "own, where it is given, is yes" in str(answered["said"]), answered


def test_the_first_install_runs_only_before_the_hand_over_and_names_control_update_after_it(forge: Forge) -> None:
    """Once the hand-over marks the controller (place.handed, card L18c), the first install refuses, nothing fetched
    and current as it was, naming the road that is open then (review 560's M1)."""
    host = forge.host
    forge.release("v1.0.0", 1)
    forge.release("v1.1.0", 1)
    forge.install("v1.0.0")
    host.place.handed.write_text("{}\n")
    answered = _first(forge, "v1.1.0")
    said = "This controller was handed over: control --update v1.1.0 asks it for a release; nothing is installed."
    assert answered == {"ok": False, "said": said}
    assert host.place.current.resolve().name == "v1.0.0" and not (host.place.releases / "v1.1.0").exists()


def test_the_updater_whose_reader_went_once_the_request_was_handed_on_exits_0_with_no_traceback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Card L15a, found live at L43's sitting three times: at each switch the old updater's request process died at its
    last flush with BrokenPipeError, its reader gone once the request was handed on, and exited 120, so its unit read
    failed though the update went on. A broken pipe there is expected: main ends 0, nothing raised, and its stdout is
    /dev/null after, so the interpreter's own flush at exit fails not either."""
    monkeypatch.setattr(updater, "Place", lambda: None)
    monkeypatch.setattr(updater, "closed", lambda _place: [])
    monkeypatch.setattr(updater, "peer", lambda _handle, _account: None)
    monkeypatch.setattr(updater, "answer", lambda line, _given: {"ok": True, "said": line.decode().strip()})
    monkeypatch.setattr(sys, "stdin", types.SimpleNamespace(fileno=lambda: 0, buffer=io.BytesIO(b"asked\n")))
    reader, writer = os.pipe()
    os.close(reader)
    with open(writer, "w", encoding="utf-8") as out:
        monkeypatch.setattr(sys, "stdout", out)
        assert updater.main([]) == 0
        out.write("after\n")
        out.flush()
        assert os.path.samestat(os.fstat(out.fileno()), os.stat(os.devnull))


def test_a_handed_over_controller_closes_the_bootstrap_account_at_each_start_of_the_updater(
    host: Host, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Card L18j (review 605's M1): unmarked, closed does nothing; marked handed over, the bootstrap account's key file
    removed and usermod run where shadow names no expiry come, nothing where both are done, a usermod that fails
    refused; main closes before its road, the weekly patch's and a request's (review 606's L2), a refusal said in the
    journal and the road still taken."""
    logged, usermod = tmp_path / "usermod.log", tmp_path / "usermod"
    usermod.write_text(f'#!/bin/sh\necho "$@" >> {shlex.quote(str(logged))}\n')
    usermod.chmod(0o755)
    keys, shadow = tmp_path / "bootstrap" / "authorized_keys", tmp_path / "shadow"
    keys.parent.mkdir()
    keys.write_text("ssh-ed25519 AAAA aw-bootstrap\n")
    shadow.write_text(f"root:*:20000:0:99999:7:::\n{names.BOOTSTRAP}:!:20000:0:99999:7:::\n")
    place = dataclasses.replace(host.place, bootstrap=keys, shadow=shadow, usermod=str(usermod))
    assert updater.closed(place) == [] and keys.exists() and not logged.exists()
    place.handed.write_text("{}\n")
    assert updater.closed(place) == [f"{keys} removed", f"{names.BOOTSTRAP} expired"]
    assert not keys.exists() and logged.read_text() == f"--expiredate 1 {names.BOOTSTRAP}\n"
    shadow.write_text(f"{names.BOOTSTRAP}:!:20000:0:99999:7::1:\n")
    assert updater.closed(place) == []
    shadow.write_text(f"{names.BOOTSTRAP}:!:20000:0:99999:7:::\n")
    refusing = dataclasses.replace(place, usermod=updater.REFUSING)
    with pytest.raises(updater.Refused, match="usermod ended with exit 1"):
        updater.closed(refusing)
    monkeypatch.setattr(updater, "Place", lambda: refusing)
    monkeypatch.setattr(updater, "patch", lambda given: f"patched {given is refusing}")
    assert updater.main([updater.PATCH]) == 0
    said = capsys.readouterr()
    assert said.out == "patched True\n" and "The hand-over's close: usermod ended with exit 1" in said.err
    keys.write_text("ssh-ed25519 AAAA aw-bootstrap\n")
    monkeypatch.setattr(updater, "Place", lambda: place)
    monkeypatch.setattr(updater, "peer", lambda _handle, _account: None)
    monkeypatch.setattr(updater, "answer", lambda line, given: {"ok": given is place, "said": line.decode().strip()})
    monkeypatch.setattr(sys, "stdin", types.SimpleNamespace(fileno=lambda: 0, buffer=io.BytesIO(b"asked\n")))
    assert updater.main([]) == 0
    said = capsys.readouterr()
    assert json.loads(said.out) == {"ok": True, "said": "asked"} and not keys.exists()
    assert said.err == f"The hand-over's close: {keys} removed.\nThe hand-over's close: {names.BOOTSTRAP} expired.\n"
