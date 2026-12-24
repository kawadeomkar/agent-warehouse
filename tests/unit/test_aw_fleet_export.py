"""init --export: one sealed file that carries a fleet, and its one reader (lib/claude_vm/fleet/export.py;
docs/architecture/engine/9-fleet.md §16.9; card D14, built on base-next).

- The members are exactly the list: the manifest, the key made for this export alone, `fleet.json`, the vault sealed to
  that key, the fleet's `settings.yml` and `machines.yml`, and each host's `host.yml`, `settings.yml` and anchor, each
  carried as it lies but the vault; `client.yml`, the key file and nothing of the state folder ever.
- The manifest holds no address: the test's hosts and machines have marked addresses, and it is searched for them.
- The exporting computer's own key opens nothing in the file: neither the file nor the vault in it, which is sealed to
  the export's own key, whose document is the vault's own.
- An export to a recipient is made through tools/aw with standard input from /dev/null; with none named and no terminal
  it is refused, nothing written. At a terminal the passphrase is asked twice (`_asked`, its terminal's hidden line
  vault_verb's, which test_aw_vault_verb.py holds).
- A wrong passphrase is one sentence; an archive with a member outside the list, a link, a folder, a pax header, a size
  or a count past a bound, a member twice or none of the four every export holds, padding or bytes past its end that
  are no zero, or a newer manifest, is refused and nothing is returned. A target that is there, in the fleet's folder
  or in a git work tree, a fleet past read's bounds, and a write that fails part way are refused, and nothing is left.
  A fleet with no host's folder is exported as one with hosts and opened by its passphrase (card L71).
- A control VM's scheduled export (mode controller, card L24) holds its four members alone, its store gzip packed and
  outside the total, and neither mode's file holds the other's, a crossed member named; its store unpacks within
  MOST_STORE or is refused. A passphrase past this computer's work factor is tried again, then is a sentence of its
  own.
- At a pseudo-terminal the passphrase is asked twice, never echoed, and only once the target is one an export may go to.
- The add-on's record with a hand-over under way (card J15) is carried as it lies and read back equal.

The invariant with its own test: every file of a whole fleet's home, made by aw init, is either carried by the export or
named here as one computer's (ONE_COMPUTERS): a card that adds a file to the fleet's folder places it in export.py, or
here with why. The card's tests cost 6 to 14 worker-seconds by the lane's load, most of it scrypt's, a second or more
for each passphrase sealed or opened, then aw init's fleet and the two runs at a pseudo-terminal.
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import shutil
import stat
import subprocess
import tarfile
from collections.abc import Iterator
from types import SimpleNamespace

import pyrage
import pytest
from aw_kit import aw_at_a_terminal, run_aw
from fleet_fixture import whole_fleet
from harness import REPO, fake_fleet
from pki import proxmox_pki
from pyrage import x25519

from claude_vm.fleet import export, files, hosts, machines, overrides, paths, record, sealed, vaultkey
from claude_vm.schema.printer import said
from claude_vm.schema.words import EXITS, PLACEHOLDER, Line
from claude_vm.secret import Secret

FLEET = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
# Marked addresses: a host's and a listed machine's, which the manifest never holds.
ADDRESS = "marked-host-d14.example"
MACHINE_ADDRESS = "198.51.100.214"
API_KEY = "made-up-api-key-d14"
TOKEN = "00000000-0000-4000-8000-0000000000d1"
PASSPHRASE = "made up passphrase d14"
CONTROLLER = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
ANCHOR = "-----BEGIN CERTIFICATE-----\nMIIBmadeupd14\n-----END CERTIFICATE-----\n"
CARRIED = (
    record.FILE,
    overrides.SETTINGS,
    machines.FILE,
    f"hosts/pve/{hosts.HOST_FILE}",
    f"hosts/pve/{overrides.SETTINGS}",
    f"hosts/pve/{hosts.ANCHOR}",
    f"hosts/pve/{hosts.STAGED}",
)
# Every file of a fleet's home that is this computer's alone and never goes into an export, with why.
ONE_COMPUTERS = {
    r"client\.yml": "this computer's own settings and its current host",
    r"vault-key(\.old|\.new)?": "the vault's key, and a rotation's old and new key beside it",
    r"state/.+": "the jobs, the locks, the logs, the status cache and this computer's ID",
    r"fleet/(.+/)?\.[^/]+\.[a-z0-9_]{8}\.tmp": "a scratch file a write killed before its rename left (files.SCRATCH)",
}


def _no_ask() -> Secret | None:
    raise AssertionError("a passphrase was asked for an export sealed to a key")


def _made() -> tuple[paths.Home, Secret]:
    """A fleet in the test's own home, through each file's writer: two secrets, the fleet's and a host's settings, a
    listed machine, one host with its anchor and one staged beside it, and this computer's client.yml and key."""
    where = paths.home(REPO)
    record.write(where, record.first(FLEET))
    key = vaultkey.make_key(paths.key_file(where))
    sealed.create(where, key)
    sealed.put(where, key, "anthropic_api_key", Secret(API_KEY))
    sealed.put(where, key, "token", Secret(TOKEN), host="pve")
    folder = paths.fleet_dir(where)
    files.write(folder / overrides.SETTINGS, "vm_cores: 4\n")
    files.write(folder / machines.FILE, f"pi:\n  address: {MACHINE_ADDRESS}\n  user: pi\n")
    host = f"address: {ADDRESS}\napi_port: 8006\ntoken_user: aw@pve\ntoken_id: aw\n"
    files.write(folder / "hosts" / "pve" / hosts.HOST_FILE, host)
    settings = "proxmox_node: pve\nproxmox_storage: local-lvm\nproxmox_bridge: vmbr0\n"
    files.write(folder / "hosts" / "pve" / overrides.SETTINGS, settings)
    files.write(folder / "hosts" / "pve" / hosts.ANCHOR, ANCHOR)
    files.write(folder / "hosts" / "pve" / hosts.STAGED, ANCHOR.replace("d14", "d14new"))
    files.write(paths.client_file(where), "current_host: pve\n")
    return where, key


def _opened_vault(members: dict[str, bytes]) -> dict[str, object]:
    """The document of the export's vault, opened with the export's own key."""
    own = x25519.Identity.from_str(members[export.KEY].decode("ascii").strip())
    return json.loads(pyrage.decrypt(members[sealed.FILE], [own]))


def test_the_members_are_the_list_as_they_lie_and_the_computer_s_own_key_opens_nothing(tmp_path) -> None:
    where, key = _made()
    target, mine = tmp_path / "fleet.age", x25519.Identity.generate()
    previous = os.umask(0)
    try:
        unkeyed = export.write(where, key, target, recipient=str(mine.to_public()), environ={"HOME": str(tmp_path)})
        assert unkeyed == (export.UNKEYED.format(host="pve"),)
    finally:
        os.umask(previous)
    data = target.read_bytes()
    assert stat.S_IMODE(os.stat(target).st_mode) == 0o600 and sealed.opens(where, key)
    members = export.read(data, [Secret(str(mine))], _no_ask)
    assert sorted(members) == sorted((export.MANIFEST, export.KEY, sealed.FILE, *CARRIED))
    folder = paths.fleet_dir(where)
    assert {name: members[name] for name in CARRIED} == {name: (folder / name).read_bytes() for name in CARRIED}
    plain = pyrage.decrypt(data, [mine])
    for own in (paths.client_file(where).read_bytes().strip(), key.reveal().encode()):
        assert own not in plain
    computer = x25519.Identity.from_str(key.reveal())
    for sealed_here in (data, members[sealed.FILE]):
        with pytest.raises(pyrage.DecryptError):
            pyrage.decrypt(sealed_here, [computer])
    vault = _opened_vault(members)
    assert vault["secrets"] == {"anthropic_api_key": API_KEY, "token@pve": TOKEN}
    assert vault["format"] == record.KNOWN["vault"] and vault["host_keys"] == {}
    manifest = json.loads(members[export.MANIFEST])
    assert set(manifest) == {"format", "fleet", "mode", "version", "made"}
    assert (manifest["format"], manifest["fleet"], manifest["mode"]) == (1, FLEET, "standalone")
    for address in (ADDRESS, MACHINE_ADDRESS):
        assert address not in members[export.MANIFEST].decode()


def test_a_record_with_a_hand_over_under_way_is_exported_and_read_back_equal(monkeypatch, tmp_path) -> None:
    # Card J15: fleet.json travels whole, so the add-on's record with the machines still to hand over comes back as it
    # was written, at the add-on's format.
    monkeypatch.setattr(record, "FORMAT", record.CONTROLLED)
    where, key = _made()
    handing = record.HandingOver(CONTROLLER, ("pi", "nas"))
    written = record.FleetRecord(record.CONTROLLED, FLEET, record.KNOWN, record.NONE, handing)
    record.write(where, written)
    target, mine = tmp_path / "fleet.age", x25519.Identity.generate()
    export.write(where, key, target, recipient=str(mine.to_public()))
    carried = export.read(target.read_bytes(), [Secret(str(mine))], _no_ask)[record.FILE]
    found = record.path(where)
    assert carried == found.read_bytes()
    assert json.loads(carried)["handing_over"] == {"controller": CONTROLLER, "machines": ["pi", "nas"]}
    found.unlink()
    files.write(found, carried.decode("utf-8"))
    assert record.read(where) == written


def test_a_passphrase_opens_the_export_and_a_wrong_one_is_one_sentence(tmp_path, monkeypatch) -> None:
    """age refuses at once a work factor past what it measures this computer opens at that moment, which load brings
    about: a first try refused so is tried again and opens, and one past every try's, forced by a factor no computer
    opens (2^40), never by load, is said as busy or slower (review 686's L-2)."""
    monkeypatch.setattr(sealed, "PAUSE", 0)
    where, key = _made()
    target = tmp_path / "fleet.age"
    export.write(where, key, target, passphrase=Secret(PASSPHRASE))
    data, asked, tried = target.read_bytes(), [], []
    real = sealed.age()

    def decrypt(source: bytes, passphrase: str) -> bytes:
        tried.append(1)
        if len(tried) == 1:
            raise pyrage.DecryptError("Excessive work parameter for passphrase.")
        return real.passphrase.decrypt(source, passphrase)

    stand_in = SimpleNamespace(passphrase=SimpleNamespace(decrypt=decrypt), DecryptError=pyrage.DecryptError)
    monkeypatch.setattr(sealed, "age", lambda: stand_in)
    other = Secret(str(x25519.Identity.generate()))
    members = export.read(data, [other], lambda: asked.append(1) or Secret(PASSPHRASE))
    monkeypatch.setattr(sealed, "age", lambda: real)
    assert asked == [1] and tried == [1, 1] and _opened_vault(members)["secrets"]["anthropic_api_key"] == API_KEY
    wrong = (lambda: Secret("not the passphrase"), export.NOT_OPENED)
    head, stanza, rest = data.split(b"\n", 2)
    slower = b"\n".join((head, stanza.rpartition(b" ")[0] + b" 40", rest))
    for ask, sentence, source in (
        (*wrong, data),
        (lambda: None, export.NO_PASSPHRASE, data),
        (lambda: Secret(PASSPHRASE), export.NOT_OPENED_HERE.format(factor=40), slower),
    ):
        with pytest.raises(export.Refused) as refused:
            export.read(source, [], ask)
        assert str(refused.value) == sentence


def _archive(entries: list[tarfile.TarInfo | tuple[str, bytes]], form: int = tarfile.USTAR_FORMAT) -> bytes:
    """entries as a tar: a (name, data) a plain file's, a TarInfo as it is given."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w", format=form) as made:
        for entry in entries:
            if isinstance(entry, tarfile.TarInfo):
                made.addfile(entry)
            else:
                info = tarfile.TarInfo(entry[0])
                info.size = len(entry[1])
                made.addfile(info, io.BytesIO(entry[1]))
    return out.getvalue()


MANIFEST = (export.MANIFEST, json.dumps({"format": 1, "fleet": FLEET}).encode())
WHOLE = [MANIFEST, (export.KEY, b"k\n"), (record.FILE, b"{}"), (sealed.FILE, b"v")]
BIG = b"x" * (export.MOST_MEMBER + 1)
ALMOST = b"x" * export.MOST_MEMBER
KEPT = WHOLE[1:]
OWN_MANIFEST = (export.MANIFEST, export.manifest(None, 0.0, export.CONTROLLER))
STORE = (export.SERVICE_STORE, export.packed(b"s"))
CONTROLLERS = [OWN_MANIFEST, STORE, (export.KEYS_STORE, b"{}"), (export.AUDIT_HEAD, b"{}")]


def _link(name: str, kind: bytes) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type, info.linkname = kind, "../../vault-key"
    return info


def _folder(name: str) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type = tarfile.DIRTYPE
    return info


def _bad_checksum() -> bytes:
    made = bytearray(_archive(WHOLE))
    made[0] ^= 1
    return bytes(made)


NEVER = "which an export never carries: nothing is read"
CROSSED = "which an export of its mode never carries: nothing is read"
PAST = "the export holds what follows its archive's end, or no whole end: nothing is read"


def _entries(entries: list[tarfile.TarInfo | tuple[str, bytes]]) -> bytes:
    """entries' headers and data as _archive writes them, with no end: each member's data here ends in no zero."""
    made = _archive(entries).rstrip(b"\x00")
    return made + bytes(-len(made) % export.BLOCK)


def _sized(name: str, size: int) -> bytes:
    """A plain file's ustar header naming size, with none of its data."""
    info = tarfile.TarInfo(name)
    info.size = size
    return info.tobuf(tarfile.USTAR_FORMAT)


def _padded() -> bytes:
    made = bytearray(_archive(WHOLE))
    made[export.BLOCK + len(MANIFEST[1])] = 1
    return bytes(made)


HOSTILE = {
    "client.yml": (lambda: _archive([*WHOLE, ("client.yml", b"current_host: pve\n")]), f"client.yml, {NEVER}"),
    "the key file": (lambda: _archive([*WHOLE, ("vault-key", b"AGE-SECRET-KEY-1")]), f"vault-key, {NEVER}"),
    "up and out": (
        lambda: _archive([*WHOLE, ("hosts/pve/../../vault-key", b"k")]),
        f"hosts/pve/../../vault-key, {NEVER}",
    ),
    "from the top": (lambda: _archive([*WHOLE, ("/fleet.json", b"{}")]), f"/fleet.json, {NEVER}"),
    "a host's other file": (lambda: _archive([*WHOLE, ("hosts/pve/notes.txt", b"n")]), f"hosts/pve/notes.txt, {NEVER}"),
    "a host's bad name": (lambda: _archive([*WHOLE, ("hosts/Pve/host.yml", b"n")]), f"hosts/Pve/host.yml, {NEVER}"),
    "a symbolic link": (
        lambda: _archive([*WHOLE, _link("settings.yml", tarfile.SYMTYPE)]),
        "settings.yml, a link, which an export never holds: nothing is read",
    ),
    "a hard link": (
        lambda: _archive([*WHOLE, _link("settings.yml", tarfile.LNKTYPE)]),
        "settings.yml, a link, which an export never holds: nothing is read",
    ),
    "a folder": (lambda: _archive([*WHOLE, _folder("hosts")]), "hosts/, which is no plain file: nothing is read"),
    "a pax header": (
        lambda: _archive([*WHOLE, ("hosts/pve/" + "a" * 120, b"n")], tarfile.PAX_FORMAT),
        "././@PaxHeader, which is no plain file: nothing is read",
    ),
    "a member past its bound": (
        lambda: _archive([*WHOLE, (overrides.SETTINGS, BIG)]),
        "settings.yml, larger than an export carries: nothing is read",
    ),
    "the whole past its bound": (
        lambda: _archive([*WHOLE, *((f"hosts/h{n}/{hosts.HOST_FILE}", ALMOST) for n in range(8))]),
        "hosts/h7/host.yml twice, cut short, or past its bound: nothing is read",
    ),
    "a member twice": (
        lambda: _archive([*WHOLE, (record.FILE, b"{}")]),
        "fleet.json twice, cut short, or past its bound",
    ),
    "cut short": (lambda: _archive(WHOLE)[: 3 * export.BLOCK + 10], "the export ends before its archive does"),
    "no key": (lambda: _archive([WHOLE[0], *WHOLE[2:]]), "the export lacks export.key, which every export holds"),
    "a newer manifest": (
        lambda: _archive([(export.MANIFEST, json.dumps({"format": 2, "fleet": FLEET}).encode()), *WHOLE[1:]]),
        "the export is in format 2, where this program reads 1 at most",
    ),
    "no fleet's ID": (
        lambda: _archive([(export.MANIFEST, b'{"format": 1, "fleet": "pve.lan"}'), *WHOLE[1:]]),
        "the export's manifest.json names no fleet's ID",
    ),
    "a bad checksum": (_bad_checksum, "the export holds what is no archive's entry this program writes"),
    "a name of two lines": (
        lambda: _archive([*WHOLE, ("x\nWrote /tmp/fake: done", b"n")]),
        f"x Wrote /tmp/fake: done, {NEVER}",
    ),
    "an entry past the end": (
        lambda: _entries(WHOLE) + bytes(export.BLOCK) + _entries([("client.yml", b"x")]) + bytes(2 * export.BLOCK),
        PAST,
    ),
    "junk past the end": (lambda: _archive(WHOLE) + b"junk that is no archive", PAST),
    "one zero block alone": (lambda: _entries(WHOLE) + bytes(export.BLOCK), PAST),
    "padding not zero": (_padded, "the export pads manifest.json with what is no zero"),
    "a control VM's member in a fleet's": (
        lambda: _archive([*WHOLE, STORE]),
        f"the export holds {export.SERVICE_STORE}, {CROSSED}",
    ),
    "a fleet's export key in a control VM's": (
        lambda: _archive([*CONTROLLERS, (record.FILE, b"{}"), (export.KEY, b"k\n")]),
        f"the export holds {export.KEY}, {CROSSED}",
    ),
    "a fleet's vault in a control VM's": (
        lambda: _archive([*CONTROLLERS, (f"hosts/pve/{hosts.HOST_FILE}", b"h"), (sealed.FILE, b"v")]),
        f"the export holds {sealed.FILE}, {CROSSED}",
    ),
    "the VMs a controller took in a fleet's": (
        lambda: _archive([*WHOLE, (export.TAKEN, b"")]),
        f"the export holds {export.TAKEN}, {CROSSED}",
    ),
    "a control VM's store not packed": (
        lambda: _archive([CONTROLLERS[0], (export.SERVICE_STORE, b"s"), *CONTROLLERS[2:]]),
        f"the export's {export.SERVICE_STORE} is no store gzip packed",
    ),
    "a newer control VM's store packed otherwise": (
        lambda: _archive(
            [
                (export.MANIFEST, json.dumps({"format": 2, "mode": export.CONTROLLER}).encode()),
                (export.SERVICE_STORE, b"s"),
                *CONTROLLERS[2:],
            ]
        ),
        "the export is in format 2, where this program reads 1 at most",
    ),
    "a mode this program never writes": (
        lambda: _archive([(export.MANIFEST, json.dumps({"format": 1, "fleet": FLEET, "mode": "x"}).encode()), *KEPT]),
        "the export's manifest.json is no manifest this program reads",
    ),
    "a control VM's without its keys": (
        lambda: _archive([*CONTROLLERS[:2], CONTROLLERS[3]]),
        "the export lacks keys.json, which every export holds",
    ),
    "a control VM's store past its bound": (
        lambda: _entries(CONTROLLERS[:1]) + _sized(export.SERVICE_STORE, export.MOST_PACKED + 1) + bytes(1024),
        f"{export.SERVICE_STORE}, larger than an export carries",
    ),
}


def test_a_control_vm_s_store_is_read_outside_the_total_and_unpacked_within_its_own_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A packed store past MOST_TOTAL is read; it unpacks to what was packed, and one that is no gzip, is cut short,
    is followed by more, or unpacks past MOST_STORE is refused."""
    mine = x25519.Identity.generate()
    store = export.GZIP + bytes(export.MOST_TOTAL)
    made = _archive([CONTROLLERS[0], (export.SERVICE_STORE, store), *CONTROLLERS[2:]])
    source = pyrage.encrypt(made, [mine.to_public()])
    assert export.read(source, [Secret(str(mine))], _no_ask)[export.SERVICE_STORE] == store
    data = b"a store" * 100
    assert export.store_of({export.SERVICE_STORE: export.packed(data)}) == data
    whole = export.packed(data)
    for given, says in (
        (b"no gzip at all", "does not unpack"),
        (whole[:-9], "cut short"),
        (whole + b"more", "followed by more"),
        (whole, "unpacks past"),
    ):
        if says == "unpacks past":
            monkeypatch.setattr(export, "MOST_STORE", len(data) - 1)
        with pytest.raises(export.Refused, match=says):
            export.store_of({export.SERVICE_STORE: given})


@pytest.mark.parametrize("case", HOSTILE)
def test_an_archive_an_export_never_is_refused_and_nothing_is_returned(case: str) -> None:
    made, says = HOSTILE[case]
    mine = x25519.Identity.generate()
    source = pyrage.encrypt(made(), [mine.to_public()])
    with pytest.raises(export.Refused) as refused:
        export.read(source, [Secret(str(mine))], _no_ask)
    sentence = str(refused.value)
    assert sentence.startswith("error: ") and says in sentence and "\n" not in sentence, sentence


def test_a_control_vm_s_export_carries_its_fleet_s_folder_whose_archive_holds_nothing_else(tmp_path) -> None:
    """Card L78: a controller's fleet's folder (folder) is the files a fleet's export carries, with its hops' keys and
    the VMs it took, by those names, each as it lies; a control VM's export holds them beside its own, and a folder's
    archive (folder_read) holds them alone, a manifest or a store in it refused."""
    where = paths.held(tmp_path)
    fleet = paths.fleet_dir(where)
    (fleet / "hosts" / "pve").mkdir(parents=True)
    (fleet / "hosts" / ".dot").mkdir()
    lying = {name: f"{name} as it lies\n".encode() for name in (*CARRIED, export.HOP_KEYS, export.TAKEN)}
    for name, data in lying.items():
        (fleet / name).write_bytes(data)
    (fleet / sealed.FILE).write_bytes(b"the vault, never a controller's")
    assert export.folder(where) == lying and export.folder(paths.held(tmp_path / "none")) == {}
    mine = x25519.Identity.generate()
    held = [*CONTROLLERS, *lying.items()]
    assert export.read(pyrage.encrypt(_archive(held), [mine.to_public()]), [Secret(str(mine))], _no_ask) == dict(held)
    assert export.folder_read(export.archive(lying, 0.0)) == lying
    for other in (OWN_MANIFEST, STORE):
        with pytest.raises(export.Refused, match=f"the fleet's folder holds {other[0]}, which a folder never carries"):
            export.folder_read(export.archive({**lying, other[0]: other[1]}, 0.0))


def test_a_file_that_is_no_export_or_sealed_to_another_key_opens_nothing(tmp_path) -> None:
    mine, other = x25519.Identity.generate(), x25519.Identity.generate()
    source = pyrage.encrypt(_archive(WHOLE), [mine.to_public()])
    for given, keys, sentence in (
        (source, [Secret(str(other))], export.NOT_YOURS),
        (source, [], export.NOT_YOURS),
        (pyrage.encrypt(b"", [mine.to_public()], armored=True), [Secret(str(mine))], "error: the file is no export"),
        (source, [Secret("AGE-SECRET-KEY-1NOTAKEY")], "error: a key given to open the export is not an age key"),
    ):
        with pytest.raises(export.Refused) as refused:
            export.read(given, keys, _no_ask)
        assert str(refused.value).startswith(sentence), refused.value
    assert sorted(export.read(source, [Secret(str(other)), Secret(str(mine))], _no_ask)) == sorted(dict(WHOLE))


def test_a_target_there_in_the_fleet_s_folder_or_in_a_work_tree_is_refused_and_nothing_is_left(tmp_path) -> None:
    where, key = _made()
    recipient = str(x25519.Identity.generate().to_public())
    there = tmp_path / "there.age"
    there.write_bytes(b"a person's file")
    inside = paths.fleet_dir(where) / "fleet.age"
    checkout = tmp_path / "checkout"
    subprocess.run(["git", "init", "-q", str(checkout)], check=True, capture_output=True)
    (checkout / "deep").mkdir()
    in_tree = checkout / "deep" / "fleet.age"
    for target, says in (
        (there, f"error: {there} is there already, and an export never writes over a file"),
        (inside, f"error: {inside} is in the fleet's folder, which a person copies and may publish: write the export"),
        (in_tree, f"error: {in_tree} is in the git work tree {checkout.resolve()}, which a commit may publish:"),
    ):
        with pytest.raises(export.Refused) as refused:
            export.write(where, key, target, recipient=recipient)
        sentence = str(refused.value)
        assert sentence.startswith(says) and ("outside it, such as" in sentence) is (target != there), sentence
    assert there.read_bytes() == b"a person's file" and not inside.exists() and not in_tree.exists()
    with pytest.raises(export.Refused, match="not an age public key"):
        export.write(where, key, tmp_path / "bad.age", recipient="age1" + "q" * 58)
    assert not (tmp_path / "bad.age").exists()


def test_a_fleet_of_machines_alone_exports_and_its_passphrase_opens_it(tmp_path) -> None:
    """Card L71 (review 687's C1): a fleet with no host's folder is exported as one with hosts, its machines.yml, its
    settings and its vault sealed with the passphrase, nothing of a host in it and no hop's key asked."""
    where, key = _made()
    shutil.rmtree(paths.fleet_dir(where) / overrides.HOSTS)
    sealed.write(where, key, {"anthropic_api_key": Secret(API_KEY)}, expect=sealed.read(where, key) or {})
    target = tmp_path / "hostless.age"
    assert export.write(where, key, target, passphrase=Secret(PASSPHRASE), environ={"HOME": str(tmp_path)}) == ()
    members = export.read(target.read_bytes(), [], lambda: Secret(PASSPHRASE))
    kept = (record.FILE, overrides.SETTINGS, machines.FILE)
    assert sorted(members) == sorted((export.MANIFEST, export.KEY, sealed.FILE, *kept))
    folder = paths.fleet_dir(where)
    assert {name: members[name] for name in kept} == {name: (folder / name).read_bytes() for name in kept}
    assert _opened_vault(members)["secrets"] == {"anthropic_api_key": API_KEY}
    assert json.loads(members[export.MANIFEST])["fleet"] == FLEET


def test_a_fleet_past_read_s_bounds_and_a_write_that_fails_part_way_leave_nothing(monkeypatch, tmp_path) -> None:
    where, key = _made()
    recipient, target = str(x25519.Identity.generate().to_public()), tmp_path / "fleet.age"
    mine = x25519.Identity.generate()
    monkeypatch.setattr(export, "MOST_ENTRIES", len(WHOLE) + 1)
    hosts_two = [(f"hosts/h{n}/{hosts.HOST_FILE}", b"h") for n in range(2)]
    many = pyrage.encrypt(_archive([*WHOLE, *hosts_two]), [mine.to_public()])
    with pytest.raises(export.Refused, match="holds more than an export does"):
        export.read(many, [Secret(str(mine))], _no_ask)
    for bound, most in (("MOST_ENTRIES", len(CARRIED)), ("MOST_TOTAL", 100)):
        monkeypatch.setattr(export, bound, most)
        with pytest.raises(export.Refused, match="come to more than an export carries"):
            export.write(where, key, target, recipient=recipient)
        assert not target.exists()
        monkeypatch.undo()

    def failed(handle: int) -> None:
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(export.os, "fsync", failed)
    with pytest.raises(export.Refused) as refused:
        export.write(where, key, target, recipient=recipient)
    assert str(refused.value) == f"error: {target} could not be written (Input/output error): nothing is left there"
    assert not target.exists()


def test_no_prompt_with_no_recipient_is_refused_before_anything_is_read(tmp_path, capsys) -> None:
    target = tmp_path / "fleet.age"
    assert export.export(None, export=str(target), recipient=None, no_prompt=True) == EXITS["refused"]
    filled = {
        "export": Line("init", {"export": PLACEHOLDER}),
        "recipient": Line("init", {"export": PLACEHOLDER, "recipient": PLACEHOLDER}),
    }
    assert capsys.readouterr().err == said(export.NO_PROMPT, filled) + "\n" and not target.exists()


def test_an_export_sealed_to_this_computer_s_own_key_is_kept_in_the_bootstrap_s_record(tmp_path, monkeypatch) -> None:
    """Review 645's M6: init --export --recipient naming this computer's vault key's own public key keeps that it did,
    never the export's path, in the bootstrap's record (export.keyed; test_control_take.py holds that control reads
    the same file), which the take's end reads to keep the key; one sealed to another key keeps nothing."""
    from claude_vm.fleet import vault_verb

    where, key = _made()
    monkeypatch.setattr(vault_verb, "open_vault", lambda given: SimpleNamespace(home=where, key=key))
    other = str(x25519.Identity.generate().to_public())
    target = tmp_path / "other.age"
    assert export.export(None, export=str(target), recipient=other, no_prompt=True) == EXITS["done"]
    assert target.is_file() and not paths.bootstrap_record(where).exists()
    assert not export.opens_with(target, key)
    own, target = str(x25519.Identity.from_str(key.reveal()).to_public()), tmp_path / "own.age"
    assert export.export(None, export=str(target), recipient=own, no_prompt=True) == EXITS["done"]
    kept = paths.bootstrap_record(where).read_text()
    assert json.loads(kept) == {export.KEYED: True} and str(target) not in kept and export.opens_with(target, key)


def test_the_export_carries_each_hop_s_host_keys_from_the_person_s_known_hosts_and_names_a_host_with_none(
    tmp_path, monkeypatch, capsys
) -> None:
    """Review 646's ruling on L46d: a controller's hop is never trusted at first use, so the export carries each host's
    keys as the person's own known-hosts files hold them under the name ssh dials (`[address]:port` off port 22), in
    a member of its own (HOP_KEYS) that no import writes as it lies; a host with none there is said, by its name."""
    from claude_vm.fleet import importing, vault_verb

    where, key = _made()
    lab = f"address: {MACHINE_ADDRESS}\napi_port: 8006\nssh_port: 2222\ntoken_user: aw@pve\ntoken_id: aw\n"
    files.write(paths.fleet_dir(where) / "hosts" / "lab" / hosts.HOST_FILE, lab)
    body = base64.b64encode(b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + b"k" * 32).decode()
    known = tmp_path / ".ssh" / "known_hosts"
    known.parent.mkdir()
    known.write_text(f"{ADDRESS} ssh-ed25519 {body}\n{MACHINE_ADDRESS} ssh-ed25519 {body}\n")
    environ = {**os.environ, "HOME": str(tmp_path)}
    unkeyed, vouched = (export.UNKEYED.format(host=host) for host in ("lab", "pve"))
    assert export.hop_keys(where, environ) == (f"pve ssh-ed25519 {body}\n".encode(), (unkeyed,))
    # test: review 649's L1, a key an @revoked line names is never carried, and a CA alone is said as such
    other = base64.b64encode(b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + b"o" * 32).decode()
    revoked = f"{ADDRESS} ssh-ed25519 {body}\n@revoked * ssh-ed25519 {body}\n"
    known.write_text(f"{revoked}@cert-authority * ssh-ed25519 {other}\n")
    authority = export.AUTHORITY_ALONE.format(host="pve")
    assert export.hop_keys(where, environ) == (b"", (export.AUTHORITY_ALONE.format(host="lab"), authority))
    known.write_text(revoked)
    assert export.hop_keys(where, environ) == (b"", (unkeyed, vouched))
    known.write_text(f"[{MACHINE_ADDRESS}]:2222 ssh-ed25519 {body}\n")
    assert export.hop_keys(where, environ) == (f"lab ssh-ed25519 {body}\n".encode(), (vouched,))
    mine, target = x25519.Identity.generate(), tmp_path / "fleet.age"
    assert export.write(where, key, target, recipient=str(mine.to_public()), environ=environ) == (vouched,)
    members = export.read(target.read_bytes(), [Secret(str(mine))], _no_ask)
    assert members[export.HOP_KEYS] == f"lab ssh-ed25519 {body}\n".encode()
    root = tmp_path / "other"
    other = paths.Home(root, root / "state", root / "key", "variable")
    importing._members_written(other, members)
    assert not (paths.fleet_dir(other) / export.HOP_KEYS).exists() and (paths.fleet_dir(other) / record.FILE).exists()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(vault_verb, "open_vault", lambda given: SimpleNamespace(home=where, key=key))
    capsys.readouterr()
    again = str(tmp_path / "again.age")
    assert export.export(None, export=again, recipient=str(mine.to_public()), no_prompt=True) == EXITS["done"]
    assert capsys.readouterr().err == f"warning: {export.UNKEYED.format(host='pve')}\n"
    # test: card L67 (X25a's F3) and review 684's D5, a host whose VMs this computer reaches direct is still said, as
    # mattering only where the control VM, which goes by its own route, reaches them through the hop
    overrides.set(where, "vm_ssh_route", "direct", "pve", overrides.read(where, None).client.digest)
    direct = export.UNKEYED.format(host="pve") + export.DIRECT.format(host="pve")
    assert export.hop_keys(where, environ) == (f"lab ssh-ed25519 {body}\n".encode(), (direct,))


def _typing(answers: list[str]):
    """An act that types each answer once the question before it shows: the passphrase, then the same again."""
    typed: list[str] = []
    asked = (export.ASK.encode(), export.AGAIN.encode())

    def act(_chunk: bytes, output: bytes, master: int, _process) -> None:
        if len(typed) < len(answers) and asked[len(typed)] in output:
            typed.append(answers[len(typed)])
            os.write(master, typed[-1].encode() + b"\n")

    return act


def test_at_a_terminal_the_passphrase_is_asked_hidden_and_after_the_target_is_checked(home, tmp_path) -> None:
    where, _key = _made()
    for anchor in (hosts.ANCHOR, hosts.STAGED):
        (paths.fleet_dir(where) / "hosts" / "pve" / anchor).unlink()
    there = tmp_path / "there.age"
    there.write_bytes(b"a person's file")
    act = _typing([PASSPHRASE, PASSPHRASE])
    status, output = aw_at_a_terminal("init", "--export", str(there), home=home, act=act, timeout=60)
    assert status == EXITS["refused"] and b"is there already" in output and export.ASK.encode() not in output, output
    target = tmp_path / "fleet.age"
    act = _typing([PASSPHRASE, PASSPHRASE])
    status, output = aw_at_a_terminal("init", "--export", str(target), home=home, act=act, timeout=60)
    assert status == EXITS["done"], output
    assert export.AGAIN.encode() in output and PASSPHRASE.encode() not in output, output
    assert record.FILE in export.read(target.read_bytes(), [], lambda: Secret(PASSPHRASE))


def test_the_passphrase_is_typed_twice_and_neither_empty_nor_two() -> None:
    def typed(answers: list[str]):
        asked: list[str] = []
        return asked, lambda fd, prompt: asked.append(prompt) or answers[len(asked) - 1]

    asked, given = typed([PASSPHRASE, PASSPHRASE])
    assert export._asked(0, given).reveal() == PASSPHRASE and asked == [export.ASK, export.AGAIN]
    for answers, sentence in (([""], export.EMPTY), ([PASSPHRASE, PASSPHRASE + " "], export.DIFFER)):
        with pytest.raises(export.Refused) as refused:
            export._asked(0, typed(answers)[1])
        assert str(refused.value) == sentence


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


@pytest.fixture
def made_fleet(home, tmp_path, pki) -> Iterator[None]:
    """A whole fleet in the test's home, made by aw init against the fake (fleet_fixture.whole_fleet)."""
    directory = tmp_path / "fake"
    directory.mkdir()
    for base in fake_fleet(directory, engine=True, certificate=(pki["cert"], pki["key"])):
        whole_fleet(home, base, directory, pki)
        yield


def _placed(relative: str, members: dict[str, bytes]) -> bool:
    """Whether a file of the home, by its path from the home's top, is carried or named as one computer's."""
    carried = relative.startswith("fleet/") and relative.removeprefix("fleet/") in members
    return carried or any(re.fullmatch(pattern, relative) for pattern in ONE_COMPUTERS)


def test_aw_init_export_carries_every_file_of_a_fleet_but_one_computer_s(home, made_fleet, tmp_path) -> None:
    target, mine = tmp_path / "fleet.age", x25519.Identity.generate()
    ran = run_aw("init", "--export", str(target), home=home)
    no_terminal = said(
        export.NO_TERMINAL,
        {
            "export": Line("init", {"export": PLACEHOLDER}),
            "recipient": Line("init", {"export": PLACEHOLDER, "recipient": PLACEHOLDER}),
        },
    )
    drives = f"aw drives the fleet in {home}, which {paths.VARIABLE} names\n"
    assert (ran.returncode, ran.stdout, ran.stderr) == (EXITS["refused"], "", drives + no_terminal + "\n")
    assert not target.exists()
    ran = run_aw("init", "--export", str(target), "--recipient", str(mine.to_public()), home=home)
    assert ran.returncode == EXITS["done"], ran.stderr
    assert ran.stdout == export.WRITTEN.format(target=target, how=f"to {mine.to_public()}") + "\n"
    members = export.read(target.read_bytes(), [Secret(str(mine))], _no_ask)
    found = sorted(str(path.relative_to(home)) for path in home.rglob("*") if path.is_file() or path.is_symlink())
    assert [relative for relative in found if not _placed(relative, members)] == [], (
        "a file of the fleet's folder the export neither carries nor names as one computer's: carry it in"
        " fleet/export.py, or name it in ONE_COMPUTERS with why"
    )
    assert {"fleet/" + name for name in members} - set(found) == {"fleet/" + export.MANIFEST, "fleet/" + export.KEY}
    key = (home / "vault-key").read_text().strip()
    with pytest.raises(pyrage.DecryptError):
        pyrage.decrypt(members[sealed.FILE], [x25519.Identity.from_str(key)])
    assert "token@pve" in _opened_vault(members)["secrets"]
