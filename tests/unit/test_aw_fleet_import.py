"""init --import: this computer's folder of a fleet written from an export (lib/claude_vm/fleet/importing.py and
lib/claude_vm/engine/init_import.py; docs/architecture/engine/9-fleet.md §16.9; card D15, built on base-next).

- The export is opened with this computer's own key, or the passphrase typed at a terminal; its hosts' addresses with
  the SHA-256 fingerprint of the certificate each pins, and its machines' addresses, are shown, and nothing is sent to a
  host before the yes: y at a terminal, or `--confirm <fleet ID>`, which `--list` prints.
- Each host is read over TLS pinned to the export's anchor, the fake's own of the test, every certificate of it shown as
  its context loads it; a host the export gives no anchor is read over this computer's own authorities, as every run
  reads it (the coordinator's ruling, 2026-12-06). A mark of another fleet, a mark that names a controller, a token the
  host made again, a --confirm of another fleet, a home holding another fleet, a newer format, a manifest that names
  another fleet, a control VM's scheduled export (card L24), a missing yes with no terminal, a reseal that fails on
  either key road, and a SIGQUIT, a SIGHUP or a SIGTERM at the question are each refused, and leave the home byte for
  byte as it was, a refusal at the write but for the home's fleet lock (HOME_S_OWN, the coordinator's ruling): the
  invariant with its own test. A signal in the run, at its checks, its write or after it, or as the staging folder is
  made or removed, leaves no staging folder, and one after this import's write says the fleet is imported, one after
  another run made a fleet folder that nothing is; an end at once as the key is made or the fleet renamed leaves the key
  only beside the fleet folder sealed to it. A staging folder no live import holds is swept at the next import, before a
  fleet folder there refuses it; one a live import holds is kept.
- A good import opens its vault with this computer's key and never the exporter's, pins the file's certificates, makes
  client.yml fresh, and says the key and the aliases' lines; at a terminal with no key, one is made.

The card's tests cost about 35 worker-seconds by the lane's load: the fleet copied from the worker's template, ten
runs of tools/aw and five at a pseudo-terminal, and one passphrase sealed and opened (scrypt).
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import stat
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pyrage
import pytest
import yaml
from aw_kit import aw_at_a_terminal, run_aw, run_aw_signalled
from fleet_fixture import Fleet, Template, mark_pool, refusing_ssh, whole_fleet
from harness import ENGINE_POOL, ENGINE_TOKEN, ENGINE_USER, REPO, _pve, _pve_requests, fake_fleet
from pki import proxmox_pki
from pyrage import x25519

from claude_vm import trust
from claude_vm.engine import init_import
from claude_vm.fleet import export, hosts, importing, paths, record, sealed, vaultkey
from claude_vm.pve import pin
from claude_vm.runs import locks
from claude_vm.schema.words import EXITS
from claude_vm.secret import Secret

OTHER = "0d15aaaa-4d5e-4f60-8a7b-9c0d1e2f3a4b"
ANOTHER = "0d15bbbb-4d5e-4f60-8a7b-9c0d1e2f3a4b"
PASSPHRASE = "made up passphrase d15"
# The home's fleet lock and the folders that hold it, which a refusal at the write may leave: the home's own, another
# run may hold or wait on it (the coordinator's ruling on review 347's finding 4, 2026-12-06).
HOME_S_OWN = ("state", "state/locks", "state/locks/fleet")
QUESTION = b"before you answer y [y/N]"


@dataclass
class Lab:
    """A fleet made against the fake and exported to this computer's key (mine), then the home emptied but for that
    key: a second computer about to import it."""

    home: Path
    directory: Path
    made: Fleet
    mine: x25519.Identity
    exporter: Secret
    file: Path

    def requests(self) -> int:
        return len(_pve_requests(self.directory))


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet whole_fleet copies for this module's tests on this worker (fleet_fixture.Template)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


def _emptied(home: Path) -> None:
    for each in home.iterdir():
        shutil.rmtree(each) if each.is_dir() and not each.is_symlink() else each.unlink()


@pytest.fixture
def lab(home, tmp_path, pki, worker_fleet) -> Iterator[Lab]:
    directory = tmp_path / "fake"
    directory.mkdir()
    for base in fake_fleet(directory, engine=True, certificate=(pki["cert"], pki["key"])):
        made = whole_fleet(home, base, directory, pki, template=worker_fleet)
        where = paths.home(REPO)
        exporter = Secret(paths.key_file(where).read_text().strip())
        mine, file = x25519.Identity.generate(), tmp_path / "fleet.age"
        export.write(where, exporter, file, recipient=str(mine.to_public()))
        _emptied(home)
        _key_written(paths.key_file(where), str(mine))
        yield Lab(home, directory, made, mine, exporter, file)


def _key_written(path: Path, text: str) -> None:
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(handle, "w") as stream:
        stream.write(text + "\n")


def _snapshot(home: Path, but: tuple[str, ...] = ()) -> dict[str, tuple[int, bytes | None]]:
    """Every path under home with its mode, and a file's bytes, but those of but (HOME_S_OWN for a refusal at the
    write): what a refused import must leave as it was."""
    found: dict[str, tuple[int, bytes | None]] = {".": (os.lstat(home).st_mode, None)}
    for path in sorted(home.rglob("*")):
        mode, relative = os.lstat(path).st_mode, str(path.relative_to(home))
        if relative not in but:
            found[relative] = (mode, path.read_bytes() if stat.S_ISREG(mode) else None)
    return found


def _imported(**values: object) -> int:
    return init_import.init_import(None, **values)


def test_every_refused_import_leaves_the_home_byte_for_byte_and_none_sends_a_request_before_the_yes(
    lab, capsys, monkeypatch
) -> None:
    monkeypatch.setattr(vaultkey, "undumpable", lambda: None)
    given, fleet = str(lab.file), lab.made.fleet
    base = lab.made.base

    def refused(expected: str, before: object = None, **values: object) -> str:
        before = before or _snapshot(lab.home)
        assert _imported(import_=given, **values) == EXITS["refused"]
        out, err = capsys.readouterr()
        assert expected in err, err
        assert _snapshot(lab.home) == before
        return out

    sent = lab.requests()
    # Before the yes: no terminal and no --confirm; a --confirm of another fleet; a home holding another fleet.
    refused("nobody is at a terminal to say yes")
    shown = refused(init_import.OTHER_ID.format(given=OTHER, fleet=fleet, nothing=importing.NOTHING), confirm=OTHER)
    assert lab.requests() == sent
    pem = export.read(lab.file.read_bytes(), [Secret(str(lab.mine))], lambda: None)[f"hosts/pve/{hosts.ANCHOR}"]
    [fingerprint] = pin.anchor_fingerprints(pem.decode())
    assert fingerprint == lab.made.fingerprint.upper() == trust.pem_fingerprint(pem.decode())
    assert f"host pve at 127.0.0.1:{lab.made.port}, its anchor (its node's certificate) pinned" in shown
    assert f"verified against 1 certificate: SHA-256 {fingerprint}; the certificate it presents" in shown
    # A staging folder a killed import left is swept before the fleet folder there refuses the import.
    record.write(paths.home(REPO), record.first(OTHER))
    before = _snapshot(lab.home)
    (lab.home / f"{paths.STAGED_PREFIX}killed" / "fleet").mkdir(parents=True)
    refused(f"holds the fleet {OTHER} already, and the export is the fleet {fleet}'s", before, confirm=fleet)
    shutil.rmtree(paths.fleet_dir(paths.home(REPO)))
    assert lab.requests() == sent
    # After the yes, each host's first reads: its mark of another fleet, its mark naming a controller, its token made
    # again since the export.
    mark_pool(base, OTHER)
    refused(f"the host pve's pool {ENGINE_POOL}: the pool's mark names another fleet, {OTHER}", confirm=fleet)
    mark_pool(base, fleet, controller=OTHER)
    refused(f"this fleet has a control VM ({OTHER})", confirm=fleet)
    mark_pool(base, fleet)
    _pve(base, "PUT", f"access/users/{ENGINE_USER}/token/{ENGINE_TOKEN}", regenerate=1)
    refused("its administrator is needed to give this computer one", confirm=fleet)


def test_list_prints_the_fleet_s_id_and_writes_nothing(lab, capsys, monkeypatch) -> None:
    monkeypatch.setattr(vaultkey, "undumpable", lambda: None)
    before, sent = _snapshot(lab.home), lab.requests()
    assert _imported(import_=str(lab.file), list=True) == EXITS["done"]
    out = capsys.readouterr().out
    assert f"fleet {lab.made.fleet}\n" in out and f"--confirm {lab.made.fleet}   imports" in out
    assert (_snapshot(lab.home), lab.requests()) == (before, sent)


def test_a_control_vm_s_export_is_refused_by_name_as_it_is_opened() -> None:
    mine = x25519.Identity.generate()
    members = {
        export.MANIFEST: export.manifest(None, 0.0, export.CONTROLLER),
        export.SERVICE_STORE: export.packed(b"s"),
        export.KEYS_STORE: b"{}",
        export.AUDIT_HEAD: b"{}",
    }
    source = pyrage.encrypt(export.archive(members, 0.0), [mine.to_public()])
    with pytest.raises(importing.Refused) as refused:
        importing.opened(source, [Secret(str(mine))], lambda: None)
    assert str(refused.value) == importing.CONTROLLERS.format(nothing=importing.NOTHING)


def test_a_file_past_a_fleet_s_export_is_refused_by_its_size_before_a_byte_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """init --import reads a fleet's export, 2 * MOST_TOTAL at most, never a control VM's larger bound: a file one byte
    past it is refused by its size, and one at it is read whole."""
    assert importing.MOST_IMPORTED == 2 * export.MOST_TOTAL < export.MOST_SOURCE
    monkeypatch.setattr(importing, "MOST_IMPORTED", 10)
    given = tmp_path / "export.age"
    given.write_bytes(b"x" * 10)
    assert importing.source(given) == b"x" * 10
    given.write_bytes(b"x" * 11)
    with pytest.raises(importing.Refused, match="is larger than a fleet's export, 10 bytes"):
        importing.source(given)


def _found(fleet: str, named: str, stores: dict[str, int] | None = None) -> importing.Export:
    """An export of fleet whose fleet.json names named, at stores."""
    held = dict(stores or record.first(named).stores)
    document = {"format": record.FORMAT, "fleet": named, "stores": held, "controller": record.NONE}
    return importing.Export(fleet, "now", None, {record.FILE: json.dumps(document).encode()}, Secret("unused"))


def test_a_newer_format_or_another_fleet_s_record_is_refused_and_its_staging_leaves_the_home_as_it_was(home) -> None:
    where = paths.home(REPO)
    newer = {**record.first(OTHER).stores, "vault": record.KNOWN["vault"] + 1}
    home.mkdir(exist_ok=True)
    before = _snapshot(home)
    for found, said in (
        (_found(OTHER, OTHER, newer), f"where this program reads {record.KNOWN['vault']} at most"),
        (_found(OTHER, ANOTHER), f"names the fleet {OTHER}, and its {record.FILE} the fleet {ANOTHER}"),
    ):
        with pytest.raises(importing.Refused) as refused, importing.staged(where, found) as staged:
            importing.held(staged, found)
        assert said in str(refused.value)
        assert _snapshot(home) == before


def test_a_staging_folder_no_live_import_holds_is_swept_a_held_one_kept_and_one_never_locked_never_left(
    home, monkeypatch
) -> None:
    import errno
    import fcntl

    where = paths.home(REPO)
    stale, live, other = (home / f"{paths.STAGED_PREFIX}{name}" for name in ("stale", "live", "x"))
    for folder in (stale / "fleet", live):
        folder.mkdir(parents=True)
    (stale / "fleet" / record.FILE).write_text("{}")
    other.write_text("a file of the prefix is never a staging folder")
    (home / "kept").mkdir()
    handle = locks.folder_held(live)
    try:
        importing.swept(where.root)
        assert sorted(each.name for each in home.iterdir()) == sorted([live.name, other.name, "kept"])

        def unlockable(*_args: object) -> None:
            raise OSError(errno.ENOLCK, "no locks here")

        # Review 355's finding 4: a link at the folder is never followed, nor anything made where it leads.
        link = home.parent / "linked"
        link.symlink_to(home / "kept")
        with pytest.raises(OSError):
            locks.folder_held(link)
        assert list((home / "kept").iterdir()) == []
        # Review 350's finding 3: where no folder can be locked, none made is left.
        monkeypatch.setattr(fcntl, "flock", unlockable)
        with (
            pytest.raises(importing.Refused, match="could not be locked"),
            importing.staged(where, _found(OTHER, OTHER)),
        ):
            pass
    finally:
        locks.folder_let_go(handle)
    assert sorted(each.name for each in home.iterdir()) == sorted([live.name, other.name, "kept"])


def _staging(home: Path) -> list[str]:
    return [each.name for each in home.iterdir() if each.name.startswith(paths.STAGED_PREFIX)]


def test_the_first_signal_is_a_ctrl_c_those_after_it_none_an_ignored_one_stays_and_the_removal_ends_whole(home) -> None:
    # Review 350's findings 1 and 4, in-process: a SIGTERM that comes as the staging folder is being removed is held off
    # until it is gone; a second is none; a SIGHUP ignored on the way in stays ignored. Review 355's finding 1: the
    # handler is set once, and staging swaps none.
    where, removing, setting = paths.home(REPO), shutil.rmtree, signal.signal
    home.mkdir(exist_ok=True)
    swapped: list[int] = []

    def counted(number: int, handler: object) -> object:
        swapped.append(number)
        return setting(number, handler)

    def signalled(path: object, *args: object, **kwargs: object) -> None:
        os.kill(os.getpid(), signal.SIGTERM)
        removing(path, *args, **kwargs)

    found = signal.signal(signal.SIGHUP, signal.SIG_IGN), signal.getsignal(signal.SIGTERM)
    try:
        with importing.INTERRUPTS.taken():
            assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN
            with pytest.raises(KeyboardInterrupt), pytest.MonkeyPatch.context() as patch:
                patch.setattr(signal, "signal", counted)
                with importing.staged(where, _found(OTHER, OTHER)):
                    patch.setattr(shutil, "rmtree", signalled)
            assert swapped == []
            assert _staging(home) == []
            os.kill(os.getpid(), signal.SIGTERM)
            assert _staging(home) == []
        assert signal.getsignal(signal.SIGTERM) is found[1]
    finally:
        signal.signal(signal.SIGHUP, found[0])


def test_a_ctrl_c_as_the_handlers_are_set_puts_back_each_set() -> None:
    # Review 360's low 3: a SIGINT as the first handler is set raises out of taken(), and each handler set is put back.
    numbers = [getattr(signal, name) for name in importing.Interrupts.SIGNALS]
    before, setting = [signal.getsignal(number) for number in numbers], signal.signal

    def set_and_signalled(number: int, handler: object) -> object:
        previous = setting(number, handler)
        if number == signal.SIGINT and handler == importing.INTERRUPTS._handled:
            os.kill(os.getpid(), signal.SIGINT)
        return previous

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(signal, "signal", set_and_signalled)
        with pytest.raises(KeyboardInterrupt), importing.INTERRUPTS.taken():
            pytest.fail("taken() gave its block a run after a Ctrl-C as its handlers were set")
    assert [signal.getsignal(number) for number in numbers] == before


def _exported(lab: Lab, target: Path, change=None, passphrase: str | None = None) -> None:
    """The fleet of lab's file exported again, its members changed by change where given, sealed with passphrase or
    to this computer's key: written into a folder of the test's own outside the home, then exported from there."""
    keep = target.with_suffix(".members")
    keep.mkdir()
    members = export.read(lab.file.read_bytes(), [Secret(str(lab.mine))], lambda: None)
    staged = {name: data for name, data in members.items() if name not in importing.NOT_STAGED}
    if change is not None:
        change(staged)
    staging = paths.staging(paths.home(REPO), keep)
    importing._members_written(staging, staged)
    key = Secret(members[export.KEY].decode().strip())
    if passphrase is not None:
        export.write(staging, key, target, passphrase=Secret(passphrase))
    else:
        export.write(staging, key, target, recipient=str(lab.mine.to_public()))


def _host(staged: dict[str, bytes], anchor: str | None, **fields: object) -> None:
    """pve's host.yml given fields (None takes one out), and its anchor replaced, or taken out with None."""
    host = yaml.safe_load(staged[f"hosts/pve/{hosts.HOST_FILE}"])
    for name, value in fields.items():
        host.pop(name, None) if value is None else host.update({name: value})
    staged[f"hosts/pve/{hosts.HOST_FILE}"] = yaml.safe_dump(host).encode()
    staged.pop(f"hosts/pve/{hosts.STAGED}", None)
    staged.pop(f"hosts/pve/{hosts.ANCHOR}")
    if anchor is not None:
        staged[f"hosts/pve/{hosts.ANCHOR}"] = anchor.encode()


def test_every_certificate_of_an_anchor_is_shown_as_its_context_loads_it(lab, tmp_path, pki, capsys, monkeypatch):
    # Review 347's probe: a CA of another's before the fake's own in a ca anchor, its line ends CRLF.
    monkeypatch.setattr(vaultkey, "undumpable", lambda: None)
    other = proxmox_pki(tmp_path / "other", key_usage=True)
    both = (other["ca"] + pki["ca"]).replace("\n", "\r\n")
    target = tmp_path / "two-cas.age"
    _exported(lab, target, lambda staged: _host(staged, both, trust_kind="ca", fingerprint=None))
    assert _imported(import_=str(target), list=True) == EXITS["done"]
    out = capsys.readouterr().out
    shown = [trust.pem_fingerprint(each) for each in (other["ca"], pki["ca"])]
    pinned = f"its anchor (its CA) pinned, verified against 2 certificates: SHA-256 {shown[0]}, SHA-256 {shown[1]}"
    assert pinned + "\n" in out, out
    assert pin.anchor_fingerprints(both) == tuple(shown)


def test_a_host_with_no_anchor_is_read_over_this_computer_s_authorities_its_name_checked(
    lab, tmp_path, pki, capsys, monkeypatch
) -> None:
    monkeypatch.setattr(vaultkey, "undumpable", lambda: None)
    target, fleet, where = tmp_path / "no-anchor.age", lab.made.fleet, paths.home(REPO)
    _exported(lab, target, lambda staged: _host(staged, None, trust_kind=None, fingerprint=None))
    mark_pool(lab.made.base, OTHER)
    for client, said in (
        (None, "does not verify against the computer's certificates"),
        (pki["ca"], f"the host pve's pool {ENGINE_POOL}: the pool's mark names another fleet, {OTHER}"),
    ):
        if client is not None:
            (tmp_path / "ca.pem").write_text(client)
            paths.client_file(where).write_text(f"tls_ca_file: {tmp_path / 'ca.pem'}\n")
        before = _snapshot(lab.home)
        assert _imported(import_=str(target), confirm=fleet) == EXITS["refused"]
        out, err = capsys.readouterr()
        assert said in err and "no anchor in the export" in out, (out, err)
        assert _snapshot(lab.home) == before


def test_a_refused_write_leaves_the_home_but_its_fleet_lock_on_both_key_roads(lab, monkeypatch) -> None:
    where = paths.home(REPO)
    members = export.read(lab.file.read_bytes(), [Secret(str(lab.mine))], lambda: None)
    staged = {name: data for name, data in members.items() if name not in importing.NOT_STAGED}
    found = importing.Export(lab.made.fleet, "now", None, staged, Secret(members[export.KEY].decode().strip()))

    def fails(*_args: object, **_kwargs: object) -> None:
        raise sealed.Refused("error: the reseal failed here")

    monkeypatch.setattr(sealed, "reseal", fails)
    for own in (Secret(str(lab.mine)), None):
        if own is None:
            paths.key_file(where).unlink()
        before = _snapshot(lab.home, HOME_S_OWN)
        with importing.staged(where, found) as staging, pytest.raises(importing.Refused, match="the reseal failed"):
            importing.written(where, staging, found, own, paths.key_file(where), "aw init --import x", os.environ)
        assert _snapshot(lab.home, HOME_S_OWN) == before
    # A fleet folder that came while the import was asking: refused again under the lock.
    record.write(where, record.first(OTHER))
    before = _snapshot(lab.home, HOME_S_OWN)
    with importing.staged(where, found) as staging, pytest.raises(importing.Refused, match=f"the fleet {OTHER}"):
        importing.written(where, staging, found, None, paths.key_file(where), "aw init --import x", os.environ)
    assert _snapshot(lab.home, HOME_S_OWN) == before


def test_aw_init_import_writes_the_folder_sealed_to_this_computer_s_key_with_the_file_s_certificates(lab) -> None:
    ssh = refusing_ssh(lab.home)
    ran = run_aw("init", "--import", str(lab.file), home=lab.home, first_on_path=[ssh])
    assert ran.returncode == EXITS["refused"] and "nobody is at a terminal" in ran.stderr, ran.stderr
    ran = run_aw("init", "--import", str(lab.file), "--confirm", lab.made.fleet, home=lab.home, first_on_path=[ssh])
    assert ran.returncode == EXITS["done"], ran.stderr
    where = paths.home(REPO)
    members = export.read(lab.file.read_bytes(), [Secret(str(lab.mine))], lambda: None)
    for name in (record.FILE, f"hosts/pve/{hosts.HOST_FILE}", f"hosts/pve/{hosts.ANCHOR}"):
        assert (paths.fleet_dir(where) / name).read_bytes() == members[name], name
    assert sealed.read(where, Secret(str(lab.mine)))
    with pytest.raises(pyrage.DecryptError):
        pyrage.decrypt(sealed.path(where).read_bytes(), [x25519.Identity.from_str(lab.exporter.reveal())])
    assert paths.client_file(where).read_text() == "current_host: pve\n"
    assert [each.name for each in lab.home.iterdir() if each.name.startswith(paths.STAGED_PREFIX)] == []
    assert "aw deploy --only ssh-config   writes the aliases" in ran.stdout, ran.stdout
    assert "vm_ssh_public_keys" in ran.stdout, ran.stdout


def test_at_a_terminal_the_passphrase_and_the_yes_are_typed_and_a_key_is_made(lab) -> None:
    where = paths.home(REPO)
    passphrase_file = lab.file.with_name("passphrase.age")
    ask = (export.ASK.encode(), b"before you answer y [y/N]")
    typed: list[int] = []
    sent = lab.requests()
    _exported(lab, passphrase_file, passphrase=PASSPHRASE)
    paths.key_file(where).unlink()

    def act(_chunk: bytes, output: bytes, master: int, _process) -> None:
        if len(typed) < 2 and ask[len(typed)] in output:
            typed.append(lab.requests())
            os.write(master, (PASSPHRASE if len(typed) == 1 else "y").encode() + b"\n")

    ssh = refusing_ssh(lab.home)
    status, output = aw_at_a_terminal(
        "init", "--import", str(passphrase_file), home=lab.home, act=act, timeout=60, first_on_path=[ssh]
    )
    assert status == EXITS["done"], output
    assert typed == [sent, sent] and PASSPHRASE.encode() not in output
    made = Secret(paths.key_file(where).read_text().strip())
    assert made.reveal() != str(lab.mine) and sealed.read(where, made)
    assert stat.S_IMODE(os.stat(paths.key_file(where)).st_mode) == 0o600


@pytest.mark.parametrize("stop", ["ctrl-backslash", "SIGHUP", "SIGTERM"])
def test_a_quit_a_hang_up_or_a_terminate_at_the_question_is_a_ctrl_c_and_leaves_nothing(lab, stop) -> None:
    # Review 347's finding 1: each of the three signals before the run, at the [y/N] question.
    before, sent, stopped = _snapshot(lab.home), lab.requests(), []

    def act(_chunk: bytes, output: bytes, master: int, process) -> None:
        if not stopped and QUESTION in output:
            stopped.append(stop)
            if stop == "ctrl-backslash":
                os.write(master, b"\x1c")
            else:
                process.send_signal(getattr(signal, stop))

    status, output = aw_at_a_terminal("init", "--import", str(lab.file), home=lab.home, act=act, timeout=60)
    assert (status, stopped) == (EXITS["cancelled"], [stop]), output
    assert b"Nothing is imported." in output
    assert (_snapshot(lab.home), lab.requests()) == (before, sent)


def _signalled(lab: Lab, at: str, stop: str, *given: str) -> subprocess.CompletedProcess[str]:
    """tools/aw init --import of lab's file, given added, with the function at wrapped to send its own process stop."""
    words = ("init", "--import", str(lab.file), *given)
    return run_aw_signalled(at, stop, *words, home=lab.home, first_on_path=[refusing_ssh(lab.home)])


@pytest.mark.parametrize(
    ("at", "given", "said"),
    [
        ("claude_vm.runs.locks:folder_held:after", ("--list",), "Nothing is imported."),
        ("claude_vm.fleet.importing:_taken_out", ("--list",), "Nothing is imported."),
        ("claude_vm.fleet.importing:Interrupts.held:call=2", ("--list",), ""),
        ("claude_vm.fleet.importing:shown:mkdir", ("--list",), "Nothing is imported."),
        ("claude_vm.engine.init_import:_ran:after", ("--confirm",), "Interrupted once the fleet was written: it is"),
    ],
)
def test_a_signal_as_the_staging_folder_is_made_or_removed_or_after_the_write_leaves_nothing_and_says_so(
    lab, at, given, said
) -> None:
    # Review 355's P1, P2 and P3, review 360's P5 and P7: SIGTERM as the folder's lock is taken, as its removal begins,
    # as another run makes a fleet folder, and once the run wrote the fleet; held to the hold's end, then a Ctrl-C,
    # which says what is so: this import's own write, and (P6) no line of it unsaid where each was said. P5 signals as
    # a second hold is entered by a call: the removal takes its count up with none (review 360's finding 1), so none is.
    fleet = paths.fleet_dir(paths.home(REPO))
    at = f"{at}={fleet}" if at.endswith(":mkdir") else at
    ran = _signalled(lab, at, "SIGTERM", *given, *([lab.made.fleet] if given == ("--confirm",) else []))
    status = EXITS["cancelled"] if said else EXITS["done"]
    assert ran.returncode == status and said in ran.stderr, (ran.returncode, ran.stderr)
    assert _staging(lab.home) == []
    written, another = at.endswith("_ran:after"), ":mkdir=" in at
    assert fleet.exists() == (written or another)
    assert ("Nothing is imported." in ran.stderr) == (bool(said) and not written)
    if written:
        assert "deploy --only ssh-config" in ran.stdout and "not all said" not in ran.stderr, ran.stderr
    if another:
        assert list(fleet.iterdir()) == []


@pytest.mark.parametrize(
    ("at", "stop"),
    [
        ("claude_vm.engine.init_checks:run", "SIGTERM"),
        ("claude_vm.fleet.importing:written", "SIGQUIT"),
        ("claude_vm.fleet.importing:key_said", "SIGHUP"),
    ],
)
def test_a_signal_in_the_run_its_checks_its_write_or_after_it_leaves_no_staging_folder(lab, at, stop) -> None:
    # Review 350's finding 1: the run's ladder ends the process by the signal, and the staging folder is the run's own.
    ran = _signalled(lab, at, stop, "--confirm", lab.made.fleet)
    assert ran.returncode == -getattr(signal, stop), (ran.returncode, ran.stderr)
    assert _staging(lab.home) == []
    if at.endswith("key_said"):
        assert record.read(paths.home(REPO)).fleet == lab.made.fleet


def test_a_second_import_s_sweep_keeps_the_folder_a_live_import_holds(lab, capsys, monkeypatch) -> None:
    # Review 350's finding 2: an import waiting at its question holds its staging folder against another's sweep.
    monkeypatch.setattr(vaultkey, "undumpable", lambda: None)
    seen: list[tuple[list[str], int, list[str]]] = []

    def act(_chunk: bytes, output: bytes, master: int, _process) -> None:
        if not seen and QUESTION in output:
            first = _staging(lab.home)
            listed = _imported(import_=str(lab.file), list=True)
            seen.append((first, listed, _staging(lab.home)))
            os.write(master, b"n\n")

    status, output = aw_at_a_terminal("init", "--import", str(lab.file), home=lab.home, act=act, timeout=60)
    [(first, listed, after)] = seen
    assert len(first) == 1 and (listed, after) == (EXITS["done"], first), (seen, output)
    assert status == EXITS["cancelled"] and _staging(lab.home) == []


def test_an_end_at_once_as_the_key_is_made_or_the_fleet_renamed_keeps_the_key_beside_a_fleet_folder(
    lab, monkeypatch
) -> None:
    # Review 355's P4 and review 347's finding 7: the run's end at once (Abandoned) as make_key returns takes the made
    # key out, there being no fleet folder; one as the rename returns keeps it, the fleet folder being sealed to it.
    from claude_vm.runs.attached import Abandoned
    from claude_vm.runs.whole import HOLD

    where, making, renaming = paths.home(REPO), vaultkey.make_key, os.rename
    members = export.read(lab.file.read_bytes(), [Secret(str(lab.mine))], lambda: None)
    staged = {name: data for name, data in members.items() if name not in importing.NOT_STAGED}
    found = importing.Export(lab.made.fleet, "now", None, staged, Secret(members[export.KEY].decode().strip()))
    paths.key_file(where).unlink()

    def made(*args: object, **kwargs: object) -> Secret:
        key = making(*args, **kwargs)
        HOLD.end_at_once(Abandoned(signal.SIGTERM))
        return key

    def renamed(source: object, target: object) -> None:
        renaming(source, target)
        if Path(str(target)) == paths.fleet_dir(where):
            raise Abandoned(signal.SIGTERM)

    for name, there in (("make_key", False), ("rename", True)):
        with pytest.MonkeyPatch.context() as patch:
            if name == "make_key":
                patch.setattr(vaultkey, "make_key", made)
            else:
                patch.setattr(os, "rename", renamed)
            with importing.staged(where, found) as staging, pytest.raises(Abandoned):
                importing.written(where, staging, found, None, paths.key_file(where), "aw init --import x", os.environ)
        assert (paths.fleet_dir(where).exists(), paths.key_file(where).exists()) == (there, there), name
    assert sealed.read(where, Secret(paths.key_file(where).read_text().strip()))
