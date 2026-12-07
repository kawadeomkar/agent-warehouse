"""init --import: this computer's folder of a fleet written from an export (lib/claude_vm/fleet/importing.py and
lib/claude_vm/engine/init_import.py; docs/architecture/engine.md §16.9; card D15, built on base-next).

- The export is opened with this computer's own key, or the passphrase typed at a terminal; its hosts' addresses with
  the SHA-256 fingerprint of the certificate each pins, and its machines' addresses, are shown, and nothing is sent to a
  host before the yes: y at a terminal, or `--confirm <fleet ID>`, which `--list` prints.
- Each host is read over TLS pinned to the export's certificate, the fake's own of the test: a mark of another fleet, a
  mark that names a controller, a token the host made again, a --confirm of another fleet, a home holding another
  fleet, a newer format and a missing yes with no terminal are each refused, and leave the home byte for byte as it
  was, which is the invariant with its own test.
- A good import opens its vault with this computer's key and never the exporter's, pins the file's certificates, makes
  client.yml fresh, and says the key and the aliases' lines; at a terminal with no key, one is made.

The card's tests cost about 10 worker-seconds by the lane's load: the fleet copied from the worker's template, two runs
of tools/aw and one at a pseudo-terminal, and one passphrase sealed and opened (scrypt).
"""

from __future__ import annotations

import json
import os
import shutil
import stat
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pyrage
import pytest
from aw_kit import aw_at_a_terminal, run_aw
from fleet_fixture import Fleet, Template, mark_pool, refusing_ssh, whole_fleet
from harness import ENGINE_POOL, ENGINE_TOKEN, ENGINE_USER, REPO, _pve, _pve_requests, fake_fleet
from pki import proxmox_pki
from pyrage import x25519

from claude_vm import trust
from claude_vm.engine import init_import
from claude_vm.fleet import export, hosts, importing, paths, record, sealed, vaultkey
from claude_vm.schema.words import EXITS
from claude_vm.secret import Secret

OTHER = "0d15aaaa-4d5e-4f60-8a7b-9c0d1e2f3a4b"
PASSPHRASE = "made up passphrase d15"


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


def _snapshot(home: Path) -> dict[str, tuple[int, bytes | None]]:
    """Every path under home with its mode, and a file's bytes: what a refused import must leave as it was."""
    found: dict[str, tuple[int, bytes | None]] = {".": (os.lstat(home).st_mode, None)}
    for path in sorted(home.rglob("*")):
        mode = os.lstat(path).st_mode
        found[str(path.relative_to(home))] = (mode, path.read_bytes() if stat.S_ISREG(mode) else None)
    return found


def _imported(**values: object) -> int:
    return init_import.init_import(None, **values)


def test_every_refused_import_leaves_the_home_byte_for_byte_and_none_sends_a_request_before_the_yes(
    lab, capsys, monkeypatch
) -> None:
    monkeypatch.setattr(vaultkey, "undumpable", lambda: None)
    given, fleet = str(lab.file), lab.made.fleet
    base = lab.made.base

    def refused(expected: str, **values: object) -> str:
        before = _snapshot(lab.home)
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
    fingerprint = importing.fingerprint_of(pem.decode())
    assert fingerprint == lab.made.fingerprint.upper()
    assert f"host pve at 127.0.0.1:{lab.made.port}, its certificate pinned, SHA-256 {fingerprint}" in shown
    record.write(paths.home(REPO), record.first(OTHER))
    refused(f"holds the fleet {OTHER} already, and the export is the fleet {fleet}'s", confirm=fleet)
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


def test_a_newer_format_is_refused_and_its_staging_leaves_the_home_as_it_was(home) -> None:
    where = paths.home(REPO)
    newer = {**record.first(OTHER).stores, "vault": record.KNOWN["vault"] + 1}
    document = {"format": record.FORMAT, "fleet": OTHER, "stores": newer}
    found = importing.Export(OTHER, "now", None, {record.FILE: json.dumps(document).encode()}, Secret("unused"))
    home.mkdir(exist_ok=True)
    before = _snapshot(home)
    with pytest.raises(importing.Refused) as refused, importing.staged(where, found) as staged:
        importing.held(staged, found)
    assert f"where this program reads {record.KNOWN['vault']} at most" in str(refused.value)
    assert _snapshot(home) == before


def test_the_fingerprint_shown_is_trust_s_for_the_same_certificate(pki) -> None:
    pem = Path(pki["cert"]).read_text()
    assert importing.fingerprint_of(pem) == trust.pem_fingerprint(pem)
    assert importing.fingerprint_of("no certificate") == ""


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
    _exported_with_passphrase(lab, passphrase_file)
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


def _exported_with_passphrase(lab: Lab, target: Path) -> None:
    """The fleet of lab's file exported again, sealed with the passphrase: its members written into a folder of the
    test's own outside the home, then exported from there."""
    keep = lab.home.parent / "first"
    keep.mkdir()
    members = export.read(lab.file.read_bytes(), [Secret(str(lab.mine))], lambda: None)
    staging = paths.staging(paths.home(REPO), keep)
    importing._members_written(staging, members)
    export.write(staging, Secret(members[export.KEY].decode().strip()), target, passphrase=Secret(PASSPHRASE))
