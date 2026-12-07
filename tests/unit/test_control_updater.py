"""The updater (lib/claude_vm/control/updater/updater.py; docs/architecture/engine.md §16.11).

Against releases that are tags of a bare repository the test makes, signed with an Ed25519 key the test makes, and
folders of the test's own in place of /opt, /etc and systemd: a newer signed release is cloned afresh, checked, built by
the uv its lock holds to a SHA-256, and switched to by one link with the release before kept, two at most; going back
switches to the kept release with nothing fetched, and puts back the store's copy at the format that release reads where
the store's format changed since, the service stopped first. A tag signed by another key, an older signed tag under a
newer name, an older release not kept, a running job (unless told to wait), a second request at once, a signers file
another may write, a uv whose bytes are not the lock's and a store changed with no copy kept are each refused, nothing
switched. A request is held to its one form and never said back. The updater runs on the distribution's python3 -I -S
with the standard library alone, reads names.py by its path, and names a release and orders releases as the base's
install does.
"""

from __future__ import annotations

import ast
import asyncio
import dataclasses
import fcntl
import hashlib
import json
import os
import platform
import shlex
import shutil
import subprocess
import sys
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest
from harness import GIT_ENV, REPO

from claude_vm.cli import install
from claude_vm.control import names
from claude_vm.control.service import store as service_store
from claude_vm.control.updater import updater
from claude_vm.schema import patterns

UPDATER = REPO / "lib" / "claude_vm" / "control" / "updater" / "updater.py"
PRINCIPAL = "releases@agent-warehouse"
LATER = "CREATE TABLE later (id INTEGER PRIMARY KEY) STRICT;"
JOB = names.JOB_UNIT.replace("@", "@a1b2")
STILL = "A job still runs after 0.05 s of waiting: nothing was done."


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
    listed: list[list[str]]

    def ask(self, **request: object) -> dict[str, object]:
        return updater.answer(_line(**request), self.place)

    def made(self, tag: str, store: Path, number: int) -> Path:
        """A release folder with a whole record and nothing else, which no git checks: for refusals made before."""
        folder = self.place.releases / tag
        folder.mkdir()
        record = {"version": tag, "repository": str(self.root / "nowhere"), "store": str(store), "format": number}
        (folder / updater.RECORD).write_text(json.dumps(record))
        return folder


@pytest.fixture
def host(tmp_path: Path) -> Host:
    for folder in ("opt/releases", "systemd", "etc"):
        (tmp_path / folder).mkdir(parents=True)
    calls: list[tuple[str, ...]] = []
    listed: list[list[str]] = []

    def systemctl(*words: str) -> tuple[int, str]:
        calls.append(words)
        if words[0] != "list-units":
            return 0, ""
        units = listed.pop(0) if len(listed) > 1 else listed[0] if listed else []
        return 0, "".join(f"{unit} loaded active running a unit\n" for unit in units)

    place = updater.Place(
        releases=tmp_path / "opt" / "releases",
        current=tmp_path / "opt" / "current",
        signers=tmp_path / "etc" / "release_signers",
        pythons=tmp_path / "opt" / "python",
        cache=tmp_path / "cache",
        units=tmp_path / "systemd",
        reboot=tmp_path / "reboot-required",
        systemctl=systemctl,
    )
    return Host(tmp_path, place, calls, listed)


@dataclasses.dataclass
class Forge:
    """A release's repository: its work tree, its bare origin, the key that signs, and the uv wheel its lock holds."""

    host: Host
    key: Path
    work: Path
    bare: Path
    wheel: Path
    store: Path

    def release(self, tag: str, formats: int, key: Path | None = None) -> None:
        """tag made in the work tree, signed by key (the forge's own by default), and pushed to the bare origin."""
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
            "/".join([*updater.UNIT_FILES, names.SERVICE_UNIT]): f"[Service]\nDescription={tag}\n",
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


@pytest.fixture
def forge(host: Host, monkeypatch: pytest.MonkeyPatch) -> Forge:
    monkeypatch.setattr(updater, "SCHEMES", ("https", "file"))
    key = _key(host.root, "release")
    public = (key.parent / f"{key.name}.pub").read_text().split()
    host.place.signers.write_text(f'{PRINCIPAL} namespaces="git" {public[0]} {public[1]}\n')
    host.place.signers.chmod(0o644)
    uv = (
        '#!/bin/sh\nset -eu\nmkdir -p "$UV_PROJECT_ENVIRONMENT/bin"\n'
        f'ln -sf {shlex.quote(sys.executable)} "$UV_PROJECT_ENVIRONMENT/bin/python"\n'
        'printf \'%s\\n\' "$*" > "$UV_PROJECT_ENVIRONMENT/synced"\n'
    )
    wheel = host.root / f"uv-0.0.0-py3-none-manylinux_2_17_{platform.machine()}.whl"
    with zipfile.ZipFile(wheel, "w") as packed:
        packed.writestr("uv-0.0.0.data/scripts/uv", uv)
    bare, work = host.root / "origin.git", host.root / "work"
    _run(["git", "init", "-q", "--bare", str(bare)])
    _run(["git", "init", "-q", "-b", "main", str(work)])
    return Forge(host, key, work, bare, wheel, host.root / "state" / "store.sqlite")


def _migrated(path: Path, formats: int) -> None:
    """path, the service's store, opened by the store's own code at formats: it copies the file aside to migrate."""

    async def opened() -> None:
        store = await service_store.Store.open(path, (*service_store.MIGRATIONS, LATER)[:formats])
        await store.close()

    path.parent.mkdir(exist_ok=True)
    asyncio.run(opened())


def test_a_release_is_installed_beside_the_last_switched_to_by_its_link_and_gone_back_from(forge: Forge) -> None:
    """The road whole: an update fetches, checks, builds and switches; going back fetches nothing, and puts back the
    store's copy at the format the release kept reads, the service stopped first; two releases are kept."""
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
    assert sorted(each.name for each in releases.iterdir()) == ["v1.0.0", "v1.1.0"]
    synced = (releases / "v1.1.0" / updater.ENVIRONMENT / "synced").read_text().split()
    assert synced == [
        *("sync", "--locked", "--no-default-groups", "--group", "control", "--compile-bytecode", "--managed-python"),
        *("--python", "3.14", "--project", str(releases / "v1.1.0")),
    ]
    record = json.loads((releases / "v1.1.0" / updater.RECORD).read_text())
    assert record == {"version": "v1.1.0", "repository": str(forge.bare), "store": str(forge.store), "format": 2}
    assert (host.place.units / names.SERVICE_UNIT).read_text() == "[Service]\nDescription=v1.1.0\n"
    assert host.calls[1:] == [("daemon-reload",), ("restart", names.SERVICE_UNIT)]

    _migrated(forge.store, 2)
    assert updater.aside(forge.store, 1).is_file()
    kept = (releases / "v1.0.0").stat().st_ino
    host.calls.clear()
    assert host.ask(request="update", version="v1.0.0")["ok"] is True
    assert host.place.current.resolve() == (releases / "v1.0.0").resolve()
    assert (releases / "v1.0.0").stat().st_ino == kept
    assert updater.store_format(forge.store) == 1
    assert host.calls[1:] == [("daemon-reload",), ("stop", names.SERVICE_UNIT), ("restart", names.SERVICE_UNIT)]

    assert host.ask(request="update", version="v1.2.0")["ok"] is True
    assert sorted(each.name for each in releases.iterdir()) == ["v1.0.0", "v1.2.0"]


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
    assert [each.name for each in forge.host.place.releases.iterdir()] == ["v1.0.0"]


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
    """A job resolves the link once at its start, but a reboot ends it and the card holds every request to it."""
    monkeypatch.setattr(updater, "POLL", 0.01)
    host.listed[:] = [[names.SERVICE_UNIT, JOB, "ssh.service"]]
    for request in ({"request": "update", "version": "v9.0.0"}, {"request": "reboot"}, {"request": "restart"}):
        assert host.ask(**request) == {
            "ok": False,
            "said": f"A job runs ({JOB}): ask again with wait, or once it has ended.",
        }
    assert {call[0] for call in host.calls} == {"list-units"}
    host.listed[:] = [[JOB], [JOB], [names.SERVICE_UNIT]]
    assert host.ask(request="reboot", wait=True) == {"ok": True, "said": "The controller reboots."}
    assert host.calls[-1] == ("reboot",) and len(host.calls) == 3 + 4
    monkeypatch.setattr(updater, "WAIT", 0.05)
    host.listed[:] = [[JOB]]
    assert host.ask(request="restart", wait=True)["said"] == STILL


def test_a_second_request_while_one_is_under_way_is_refused(host: Host) -> None:
    handle = os.open(host.place.releases, os.O_RDONLY)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        assert host.ask(request="restart")["said"] == (
            "Another request to the updater is under way: ask again when it has ended."
        )
    finally:
        os.close(handle)
    assert host.ask(request="restart") == {"ok": True, "said": f"{names.SERVICE_UNIT} is restarted."}


@pytest.mark.parametrize("mode", [0o664, 0o646])
def test_a_signers_file_another_may_write_checks_no_release(host: Host, mode: int) -> None:
    host.place.signers.write_text("")
    host.place.signers.chmod(mode)
    with pytest.raises(updater.Refused, match="is not a file of the updater's own that no other may write"):
        updater.verified(host.place, host.root, "v1.0.0")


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
    assert updater._restoring({**target, "format": 2}) is None


ONE_FORM = "A request is one JSON object on one line, with no member twice."
NAMED = "update names a release by its tag: three numbers joined by dots, with or without a v first."
LONG = b'{"request": "update", "version": "' + b"9" * 5000 + b'"}\n'


@pytest.mark.parametrize(
    ("line", "said"),
    [
        (b"hunter2\n", ONE_FORM),
        (b"\xff\n", ONE_FORM),
        (b'{"request": "report", "request": "reboot"}\n', ONE_FORM),
        (b'["hunter2"]\n', "A request names one of update, reboot, restart, report."),
        (b'{"request": "hunter2"}\n', "A request names one of update, reboot, restart, report."),
        (b'{"request": "report", "wait": true}\n', "report takes nothing more."),
        (b'{"request": "update", "version": "v1.0.0", "hunter2": 1}\n', "update takes version and wait."),
        (b'{"request": "reboot", "wait": "hunter2"}\n', "wait is true or false."),
        (b'{"request": "update", "version": "hunter2"}\n', NAMED),
        (b'{"request": "update", "version": "v1.0.0\\n"}\n', NAMED),
        pytest.param(LONG, "A request is one line of 4096 bytes at most.", id="a-line-past-4096-bytes"),
    ],
)
def test_a_request_is_held_to_its_one_form_and_never_said_back(line: bytes, said: str) -> None:
    with pytest.raises(updater.Refused) as refused:
        updater.decode(line)
    assert str(refused.value) == said
    assert "hunter2" not in said


def test_the_updater_runs_on_the_distribution_s_python_alone_and_answers_one_line(tmp_path: Path) -> None:
    """As the updater's unit runs it, on the system's own python3 where there is one: names.py read by its path, the
    standard library alone, and an answer of one JSON line to the request read from its standard input."""
    python = shutil.which("python3", path="/usr/bin") or sys.executable
    done = subprocess.run(
        [python, "-I", "-S", str(UPDATER)],
        input=b'{"request": "hunter2"}\n',
        capture_output=True,
        cwd=tmp_path,
        env={"PATH": "/usr/bin:/bin"},
        timeout=60,
        check=False,
    )
    assert (done.returncode, done.stderr) == (0, b"")
    assert done.stdout.count(b"\n") == 1
    assert json.loads(done.stdout) == {"ok": False, "said": "A request names one of update, reboot, restart, report."}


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
