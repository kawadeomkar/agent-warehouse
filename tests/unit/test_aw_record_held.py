"""Every store is held to the fleet's record, and a newer program raises it on its first run (lib/claude_vm/cli/
dispatch.py, fleet/record.py's `raised`; docs/architecture/engine/9-fleet.md §16.9).

X48b found an older program, or a checkout one version behind, writing a run's job, the fleet's lock and the settings
of a fleet a newer program had raised, since only the vault and the list of jobs read `fleet.json`'s numbers, and
nothing raising the record of a fleet that exists. So the dispatch, before any handler reads a fleet's file or makes a
job or a lock, refuses every verb but `help` (and `--version`, which `main` answers first) where a store is above what
this program reads, in `refuse_newer`'s one sentence, the fleet's files, jobs and locks left byte for byte: a store at
a time, each verb in this process with `KNOWN` patched, and once through tools/aw. `install` neither checks nor raises,
the way to a newer program and back (its roads are test_aw_install*.py's). Where nothing is above, a lower record is
raised to the
program's numbers: once in this process, the older program then refused, and once through tools/aw as a newer program
(aw_kit's `run_aw_knowing`). `help`, `--version`, a refused run and a computer with no record raise nothing, and the
refusal says the way out of the program that runs: a checkout's pull, the installed program's install, else the release.

The test's fleet keeps a vault an older program wrote, in format 1, so every raise here meets one: X48b's second run
found the raise locking the newer program out of it (F1). The raise converts nothing (D26): the newer program lists
the vault, and its first write of it puts it at the record's number; a vault above its record is refused in the vault's
own sentence, with the way out (§16.9).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from types import MappingProxyType

import pyrage
import pytest
from aw_kit import run_aw, run_aw_knowing
from harness import REPO
from pyrage import x25519

from claude_vm.cli import install, main
from claude_vm.fleet import host_verb, hosts, overrides, paths, record, sealed, vaultkey
from claude_vm.fleet.record import FleetRecord
from claude_vm.schema.words import EXITS

FLEET = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
HOST_FIELDS = {"address": "192.0.2.20", "token_user": "aw@pve", "token_id": "aw"}
AW = str(REPO / "tools" / "aw")
JOB = "0123456789abcdef"
# Made-up secrets, one in the older program's vault and one the newer program puts.
API_KEY = "made-up-api-key-0000"
GITHUB = "made-up-github-token-0000"
# One verb of each road a store is read or written by, and a changing verb: each refused before its handler.
REFUSED = (
    ("settings", "vm_cores", "--json"),
    ("settings", "vm_cores", "--value", "5"),
    ("settings", "vm_cores", "--reset"),
    ("host",),
    ("logs",),
    ("vault", "--list"),
    ("init", "--print-commands", "--address", "127.0.0.1"),
    ("login", "alpha"),
)


def _known(number: int, **stores: int) -> MappingProxyType:
    return MappingProxyType({**dict.fromkeys(record.STORES, number), **stores})


@pytest.fixture(autouse=True)
def older(monkeypatch) -> None:
    """This process's program reads every store in format 1 alone, whatever the tree's record.KNOWN is, until a test
    makes it a newer one."""
    monkeypatch.setattr(record, "KNOWN", _known(1))


def _fleet(stores: dict[str, int]) -> paths.Home:
    """The test's fleet, as a fleet keeps it: fleet.json at this program's format numbering stores, the vault an older
    program wrote (format 1, whatever fleet.json says) with its key, a setting, a job and the fleet's lock."""
    where = paths.home(REPO)
    folder = paths.fleet_dir(where)
    folder.mkdir(parents=True)
    held = {"format": record.FORMAT, "fleet": FLEET, "stores": stores, "controller": record.NONE}
    record.path(where).write_text(json.dumps(held))
    recipient = x25519.Identity.from_str(vaultkey.make_key(paths.key_file(where)).reveal()).to_public()
    document = json.dumps({"format": 1, "secrets": {"anthropic_api_key": API_KEY}}).encode()
    sealed.path(where).write_bytes(pyrage.encrypt(document, [recipient], armored=True))
    (folder / "settings.yml").write_text("vm_cores: 7\n")
    (paths.jobs_dir(where) / JOB).mkdir(parents=True)
    (paths.jobs_dir(where) / JOB / "job.json").write_text(json.dumps({"verb": "deploy"}))
    paths.locks_dir(where).mkdir(parents=True)
    (paths.locks_dir(where) / "fleet").write_text(json.dumps({"job": JOB}) + "\n")
    return where


def _plaintext(where: paths.Home) -> dict:
    """The vault's plaintext, opened here in memory with pyrage alone."""
    identity = x25519.Identity.from_str(paths.key_file(where).read_text().strip())
    return json.loads(pyrage.decrypt(sealed.path(where).read_bytes(), [identity]))


def _sums(root: Path) -> dict[str, tuple[int, str]]:
    """Every file and folder under root by its path: its mode, and its content's SHA-256 (a link's text)."""
    found = {}
    for folder, names, files in os.walk(root):
        for name in [*names, *files]:
            path = Path(folder) / name
            mode = path.lstat().st_mode
            if path.is_symlink():
                data = os.readlink(path).encode()
            else:
                data = path.read_bytes() if path.is_file() else b""
            found[str(path.relative_to(root))] = (mode, hashlib.sha256(data).hexdigest())
    return found


def _aw(capsys, *words: str) -> tuple[int, list[str]]:
    """aw with words in this process: its status, and what it said on standard error but the line of which fleet it
    drives (the test's own home, by the variable)."""
    status = main.main([AW, *words])
    err = capsys.readouterr().err.splitlines()
    return status, [line for line in err if not line.startswith("aw drives the fleet in ")]


def _neither(monkeypatch, tmp_path) -> Path:
    """The program as neither a checkout nor a release, which says the release's way out."""
    folder = tmp_path / "neither"
    folder.mkdir()
    monkeypatch.setattr(record, "PROGRAM_ROOT", folder)
    return folder


# ---------------------------------------------------------------- the check ----


@pytest.mark.parametrize("store", record.STORES)
def test_each_road_s_verb_is_refused_before_its_handler_where_one_store_is_above_what_it_reads(
    monkeypatch, capsys, home, tmp_path, store
) -> None:
    _neither(monkeypatch, tmp_path)
    monkeypatch.setattr(record, "KNOWN", _known(2))
    where = _fleet(dict(_known(2, **{store: 3})))
    before = _sums(where.root)
    said = (
        f"error: this fleet keeps its {store} in format 3, where this program reads 2 at most: run the release of"
        " agent-warehouse that wrote it, or a newer one"
    )
    for words in REFUSED:
        assert _aw(capsys, *words) == (EXITS["refused"], [said]), words
        assert _sums(where.root) == before, words
    # install passes the check, the way to a newer program and back: here refused by its own handler, of no kind.
    monkeypatch.setattr(install, "PROGRAM_ROOT", tmp_path / "neither")
    status, err = _aw(capsys, "install")
    assert status == EXITS["refused"] and err[0].startswith(f"error: {tmp_path / 'neither'} is neither"), err
    assert _sums(where.root) == before


def test_a_fleet_at_the_program_s_own_numbers_runs_as_before_and_its_record_is_kept(monkeypatch, capsys, home) -> None:
    monkeypatch.setattr(record, "KNOWN", _known(2))
    where = _fleet(dict(_known(2)))
    kept = record.path(where).read_bytes()
    status, err = _aw(capsys, "settings", "vm_cores", "--json")
    assert (status, err) == (EXITS["done"], [])
    assert record.path(where).read_bytes() == kept


def test_an_unreadable_record_refuses_each_road_s_verb_with_the_way_back_and_install_and_help_still_run(
    monkeypatch, capsys, home, tmp_path
) -> None:
    """Review 282, 7: install and help are the two roads a person has left with a record that cannot be read."""
    where = _fleet(dict(record.KNOWN))
    record.path(where).write_text('{"format": 1}\n')
    before = _sums(where.root)
    said = (
        f"error: {record.path(where)} is not a fleet's record: its fleet is no fleet's ID, a lowercase UUID; restore it"
        " from your copy of the fleet's folder"
    )
    for words in REFUSED:
        assert _aw(capsys, *words) == (EXITS["refused"], [said]), words
    assert _aw(capsys, "help")[0] == EXITS["done"]
    monkeypatch.setattr(install, "PROGRAM_ROOT", _neither(monkeypatch, tmp_path))
    status, err = _aw(capsys, "install")
    assert status == EXITS["refused"] and err[0].startswith(f"error: {tmp_path / 'neither'} is neither"), err
    assert _sums(where.root) == before


# ---------------------------------------------------------------- the raise ----


def test_a_newer_program_s_first_run_raises_the_record_and_the_older_is_then_refused(
    monkeypatch, capsys, home, tmp_path
) -> None:
    _neither(monkeypatch, tmp_path)
    older = record.KNOWN
    where = _fleet({**dict(older), "control": 4})
    monkeypatch.setattr(record, "KNOWN", _known(2))
    # A read, the newer program's first run against the fleet.
    assert _aw(capsys, "settings", "vm_cores", "--json")[0] == EXITS["done"]
    # Every store raised, and a later release's store kept.
    assert record.read(where) == FleetRecord(2, FLEET, {**_known(2), "control": 4})
    monkeypatch.setattr(record, "KNOWN", older)
    said = (
        "error: this fleet keeps its vault in format 2, where this program reads 1 at most, its settings in format 2,"
        " where this program reads 1 at most, its hosts in format 2, where this program reads 1 at most and its jobs"
        " in format 2, where this program reads 1 at most: run the release of agent-warehouse that wrote them, or a"
        " newer one"
    )
    assert _aw(capsys, "logs") == (EXITS["refused"], [said])


def test_a_newer_program_s_first_run_over_an_older_vault_lists_it_and_its_first_write_puts_it_at_the_record_s_number(
    monkeypatch, capsys, home, tmp_path
) -> None:
    """D26, from X48b's second run (F1): the raise converts nothing, so the vault keeps its own number below the
    record's; the newer program reads it, a write lifts it, and the older is refused by the record. A vault above its
    record is refused in the vault's own sentence, with the way out of the program that runs."""
    _neither(monkeypatch, tmp_path)
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    older = record.KNOWN
    where = _fleet(dict(older))
    monkeypatch.setattr(record, "KNOWN", _known(2))
    status = main.main([AW, "vault", "--list"])
    listed = dict(line.split(None, 1) for line in capsys.readouterr().out.splitlines())
    assert (status, listed["anthropic_api_key"], listed["github_token"]) == (EXITS["done"], "set", "not set")
    assert record.read(where) == FleetRecord(2, FLEET, _known(2))
    assert _plaintext(where)["format"] == 1
    given = tmp_path / "token"
    given.write_text(GITHUB + "\n")
    given.chmod(0o600)
    assert _aw(capsys, "vault", "github_token", "--file", str(given)) == (EXITS["done"], [])
    held = {"anthropic_api_key": API_KEY, "github_token": GITHUB}
    assert _plaintext(where) == {"format": 2, "secrets": held, "host_keys": {}}
    monkeypatch.setattr(record, "KNOWN", older)
    assert _aw(capsys, "vault", "--list") == (EXITS["refused"], [record.refuse_newer(record.read(where), older)])
    # fleet.json put back at the older numbers by hand, the vault left at 2: above its record.
    record.path(where).write_text(json.dumps({"format": 1, "fleet": FLEET, "stores": dict(older)}))
    said = (
        f"error: {sealed.path(where)} holds the vault in format 2, where fleet.json numbers it 1 at most, so nothing is"
        " read or written: run the release of agent-warehouse that wrote it, or a newer one"
    )
    assert _aw(capsys, "vault", "--list") == (EXITS["refused"], [said])


def test_help_version_install_a_refused_run_and_a_computer_with_no_record_raise_nothing(
    monkeypatch, capsys, home, tmp_path
) -> None:
    where = _fleet(dict(record.KNOWN))
    monkeypatch.setattr(record, "KNOWN", _known(1, vault=2))
    before = _sums(where.root)
    for words in (("help",), ("--version",), ()):
        assert _aw(capsys, *words) == (EXITS["done"], []), words
    # install raises nothing either: here refused by its own handler, a program of no kind, after the dispatch.
    monkeypatch.setattr(install, "PROGRAM_ROOT", tmp_path)
    assert _aw(capsys, "install")[0] == EXITS["refused"]
    assert _sums(where.root) == before
    # A store above what the program reads beside one below: refused, and the lower one not raised.
    record.path(where).write_text(json.dumps({"format": 1, "fleet": FLEET, "stores": dict(_known(1, settings=2))}))
    before = _sums(where.root)
    assert _aw(capsys, "settings", "vm_cores", "--json")[0] == EXITS["refused"]
    assert record.raised(where) is None
    assert _sums(where.root) == before
    shutil.rmtree(paths.fleet_dir(where))
    before = _sums(where.root)
    assert _aw(capsys, "settings", "vm_cores", "--json")[0] == EXITS["done"]
    assert _sums(where.root) == before


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes a folder of mode 0555")
def test_a_raise_that_cannot_be_written_refuses_a_read_in_one_sentence_naming_the_folder_that_failed(
    monkeypatch, capsys, home
) -> None:
    """Review 282, 4, and 283, 1: the state's locks/ alone, then the fleet's folder, this user cannot write; the read is
    refused, never run under older numbers, naming the folder that failed."""
    monkeypatch.setattr(record, "KNOWN", _known(2))
    where = _fleet(dict(_known(1)))
    for folder in (paths.locks_dir(where), paths.fleet_dir(where)):
        before = _sums(paths.fleet_dir(where))
        folder.chmod(0o555)
        try:
            status, err = _aw(capsys, "settings", "vm_cores", "--json")
        finally:
            folder.chmod(0o755)
        filled = {"file": record.path(where), "why": "Permission denied", "folder": folder}
        assert (status, err) == (EXITS["refused"], [record.UNRAISED.format_map(filled)]), folder
        assert _sums(paths.fleet_dir(where)) == before


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a file of mode 000")
def test_a_record_this_user_cannot_read_refuses_each_road_s_verb_in_one_sentence(capsys, home) -> None:
    """Review 283, 2: a fleet.json of mode 000 is said, never a PermissionError's traceback."""
    where = _fleet(dict(record.KNOWN))
    record.path(where).chmod(0)
    said = record.UNREAD.format_map({"file": record.path(where), "why": "Permission denied"})
    try:
        for words in REFUSED:
            assert _aw(capsys, *words) == (EXITS["refused"], [said]), words
    finally:
        record.path(where).chmod(0o600)


def test_a_raise_between_the_check_and_the_write_refuses_the_write_of_the_settings_and_of_the_hosts(
    monkeypatch, capsys, home, tmp_path
) -> None:
    """Review 282, 3: a newer program raises the record after an older one's dispatch checked it; each writer of the
    settings and the hosts reads it again under its own short lock, and writes nothing (§16.9)."""
    _neither(monkeypatch, tmp_path)
    where = _fleet(dict(record.KNOWN))
    settings = paths.fleet_dir(where) / "settings.yml"
    setting = overrides.set

    def raised_first(*args, **values):
        record.raised(where, _known(1, settings=2))
        return setting(*args, **values)

    monkeypatch.setattr(overrides, "set", raised_first)
    said = "error: this fleet keeps its {} in format 2, where this program reads 1 at most: run the release of"
    said += " agent-warehouse that wrote it, or a newer one"
    assert _aw(capsys, "settings", "vm_cores", "--value", "5") == (EXITS["refused"], [said.format("settings")])
    assert settings.read_text() == "vm_cores: 7\n"
    assert record.read(where).stores["settings"] == 2
    record.path(where).write_text(json.dumps({"format": 1, "fleet": FLEET, "stores": dict(record.KNOWN)}))
    layout = hosts.Layout(where)
    for name in ("lab", "lab2"):
        hosts.write(layout, name, hosts.MISSING, change=lambda raw: raw.update(HOST_FIELDS))
    # Review 283, 6: a host's own settings file.
    record.raised(where, _known(1, settings=2))
    with pytest.raises(overrides.Refused, match="its settings in format 2"):
        setting(where, "proxmox_storage", "after", "lab", overrides.MISSING)
    assert not (layout.hosts_dir / "lab" / "settings.yml").exists()
    record.path(where).write_text(json.dumps({"format": 1, "fleet": FLEET, "stores": dict(record.KNOWN)}))
    record.raised(where, _known(1, hosts=2))
    # Review 283, 3: a host not set up yet gets no folder.
    with pytest.raises(hosts.Refused, match="its hosts in format 2"):
        hosts.write(layout, "lab3", hosts.MISSING, change=lambda raw: raw.update(HOST_FIELDS))
    assert not (layout.hosts_dir / "lab3").exists()
    lab = layout.hosts_dir / "lab"
    kept = {path.name: path.read_bytes() for path in lab.iterdir()}
    with pytest.raises(hosts.Refused, match="its hosts in format 2"):
        hosts.write(layout, "lab", layout.state("lab").digest, change=lambda raw: raw.update(api_port=8443))
    assert {path.name: path.read_bytes() for path in lab.iterdir()} == kept
    assert host_verb.removal(layout, "lab2") == EXITS["refused"]
    assert capsys.readouterr().err.splitlines() == [said.format("hosts")]
    assert (layout.hosts_dir / "lab2" / hosts.HOST_FILE).exists()


# ---------------------------------------------------------------- the way out ----


def test_the_refusal_says_the_way_out_of_the_program_that_runs(monkeypatch, tmp_path) -> None:
    found = FleetRecord(1, FLEET, _known(1, settings=2))
    checkout = tmp_path / "checkout"
    (checkout / ".git").mkdir(parents=True)
    (checkout / "justfile").write_text("")
    release = tmp_path / paths.NAME / "releases" / "v3.0.1"
    release.mkdir(parents=True)
    (release / "release.json").write_text("{}")
    head = "error: this fleet keeps its settings in format 2, where this program reads 1 at most: "
    ways = {
        checkout: "pull this checkout (git pull) to the commit that wrote it, or a later one",
        release: "run aw install for the newest release, or aw install --version <version> for the one that wrote it",
        tmp_path: "run the release of agent-warehouse that wrote it, or a newer one",
    }
    for program, way in ways.items():
        monkeypatch.setattr(record, "PROGRAM_ROOT", program)
        assert record.refuse_newer(found, record.KNOWN) == head + way, program


# ---------------------------------------------------------------- through tools/aw ----


def test_tools_aw_refuses_an_older_program_and_leaves_every_file_of_the_fleet(home) -> None:
    where = _fleet(dict(_known(1, settings=2)))
    before = _sums(where.root)
    result = run_aw("settings", "vm_cores", "--reset", home=home)
    sentence = record.refuse_newer(record.read(where), record.KNOWN)
    assert (result.returncode, result.stdout) == (EXITS["refused"], ""), result.stderr
    assert sentence in result.stderr.splitlines(), result.stderr
    assert _sums(where.root) == before


def test_tools_aw_as_a_newer_program_raises_the_record_on_a_read_and_lists_the_older_vault(home) -> None:
    where = _fleet(dict(record.KNOWN))
    result = run_aw_knowing(_known(2), "vault", "--list", home=home)
    assert result.returncode == EXITS["done"], result.stderr
    assert dict(line.split(None, 1) for line in result.stdout.splitlines())["anthropic_api_key"] == "set"
    assert record.read(where) == FleetRecord(2, FLEET, _known(2))
    assert _plaintext(where)["format"] == 1
