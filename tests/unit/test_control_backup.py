"""The scheduled export (card L24, docs/architecture/engine/11-control.md §16.11): the service hands a job of the kind
backup.export its store's checked backup and the keys the saves are sealed to; the job seals the store, the key
holder's document, the trail's head and the fleet's folder the service holds (card L78) into one file of the base's
export format (fleet/export.py, mode controller), written as a save, the store gzip packed; the base's reader opens it
with either key, and nothing but ciphertext is written to the job's folder, the handed copy removed at its settling
(test_control_saves.py) and at a start cancelled. The newest seven of the export jobs' saves wait; control sync
collects one into control_export_dir, kept whole under a name of its own. A break of the trail is one attention item by
its row; the store's size is health's and, past half the bound, the list's. In this process, against stores of the
service's own.
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import gzip
import hashlib
import io
import json
import os
import sqlite3
import subprocess
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_control_jobs import StandIn
from test_control_jobs import _service as jobs_service
from test_control_saves import _channel, _header, _trail, _waiting
from test_control_schedule import Read

from claude_vm.control import layer, names, restore
from claude_vm.control.client import bridged, state
from claude_vm.control.client import saves as collecting
from claude_vm.control.job import backup as exporting
from claude_vm.control.job import main as job_main
from claude_vm.control.job import verbs
from claude_vm.control.names import Role
from claude_vm.control.service import api, attention, audit, backup, jobs, schedule, store
from claude_vm.control.service import opened as fleet_opened
from claude_vm.control.service import saves as waiting
from claude_vm.control.service.audit import ADMITTED
from claude_vm.engine import destroy
from claude_vm.fleet import export, paths, record, sealed
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS
from claude_vm.secret import Secret

JOB = "5e1d0c2b3a4f6e7d"
SAVE = f"{JOB}-1"
DOCUMENT = '{"format": 1, "slots": {}, "secrets": {}}\n'
FOLDER = {
    record.FILE: '{"format": 2, "fleet": "a made up fleet l78"}\n',
    "machines.yml": "machines: {}\n",
    "hosts/lab/host.yml": "api_url: https://lab.invalid:8006\n",
    export.TAKEN: "",
}
VM_A = "agent-warehouse-3f2a1b4c-5d6e-4f70-8a9b-0c1d2e3f4a5b"
VM_B = "agent-warehouse-0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"


def host_key(seed: int) -> str:
    """An Ed25519 public host key's "<type> <base64>", its 32 bytes seed's alone: of the form ssh files, never one."""
    blob = b"".join(len(part).to_bytes(4, "big") + part for part in (b"ssh-ed25519", bytes([seed]) * 32))
    return f"ssh-ed25519 {base64.b64encode(blob).decode()}"


HOSTS = {VM_A: host_key(1), VM_B: host_key(2)}
CONTROLLER = "6f1c2d3e-4a5b-4c6d-8e7f-0a1b2c3d4e5f"
SERVICE = api.Caller(frozenset(), None, Role.SERVICE)


@pytest.fixture
def keys() -> tuple[object, object, str]:
    """The computer's key and the recovery key, and both recipients as the service keeps them."""
    age = sealed.age()
    laptop, recovery = age.x25519.Identity.generate(), age.x25519.Identity.generate()
    return laptop, recovery, f"{laptop.to_public()} {recovery.to_public()}"


class Ctx:
    """A backup.export job's Context as its work reads it, its folder a real one and its account another's."""

    def __init__(self, folder: Path, sealed_to: str | None) -> None:
        self.id, self.arguments, self.events = folder.name, {verbs.SEALED: sealed_to}, list[tuple[str, str]]()
        self.handle = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        self._job = SimpleNamespace(folder=self.handle, account=os.getuid() + 1, inputs={layer.FOLDER: dict(FOLDER)})

    created = job_main.Context.created
    input = job_main.Context.input
    write = job_main.Context.write
    handed = job_main.Context.handed

    async def exported(self) -> tuple[str, dict[str, str]]:
        return DOCUMENT, dict(HOSTS)

    def emit(self, kind: str, machine: str | None = None, text: str = "", **data: object) -> int:
        self.events.append((kind, text))
        return len(self.events)


async def _acted(opened: store.Store, count: int, journal: Path) -> audit.Trail:
    trail = await audit.Trail.open(opened, path=str(journal))
    for each in range(count):
        await trail.act(SERVICE, "test.act", ADMITTED, f"row {each}")
    return trail


def _broken(path: Path, seq: int = 1) -> None:
    """The store at path with its trail's row seq changed by hand, its triggers dropped first."""
    with sqlite3.connect(path, autocommit=True) as connection:
        triggers = connection.execute("SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'audit'")
        for (name,) in triggers.fetchall():
            connection.execute(f'DROP TRIGGER "{name}"')
        connection.execute("UPDATE audit SET subject = 'changed' WHERE seq = ?", (seq,))
    connection.close()


@pytest.mark.anyio
async def test_the_job_seals_the_checked_store_the_document_and_the_trail_s_head_and_writes_nothing_else(
    tmp_path: Path, keys
) -> None:
    """The service's backup is handed into the folder (0640) and its check kept for health; the job's one save opens
    by the base's reader with either key to the members of a control VM's export, the VMs' public host keys the key
    holder files and the fleet's folder the service handed among them (cards L62, L78), the trail's head the store's
    last row, its record kind export with the digest of what it seals; the job wrote nothing but that save and its
    record; health's record says no export ended yet, the copy's check and the store's size against the bound. A
    trail changed by hand is exported as it is, the row it breaks at said in an event."""
    laptop, recovery, both = keys
    (tmp_path / "state").mkdir()
    folders = [tmp_path / "jobs" / name for name in (JOB, "0123456789abcdef")]
    for folder in folders:
        folder.mkdir(parents=True)
    async with await store.Store.open(tmp_path / "state" / "store.sqlite") as opened:
        trail = await _acted(opened, 3, tmp_path / "no-journal")
        made = backup.Backups(opened, lambda: None, None, trail.act, clock=lambda: 7)  # type: ignore[arg-type]
        await made.handed(folders[0])
        last = await opened.read(lambda connection: connection.execute("SELECT max(seq) FROM audit").fetchone())
        recorded = await made.record()
        await trail.aclose()
    size = (tmp_path / "state" / backup.BACKUP).stat().st_size
    assert recorded == {
        "id": None, "state": None, "at": None, "copy": {"at": 7, "check": "ok"}, "size": size,
        "most": export.MOST_STORE,
    }  # fmt: skip
    assert (folders[0] / jobs.HANDED_IN).stat().st_mode & 0o777 == 0o640
    assert await exporting.work(Ctx(folders[0], both)) == "succeeded"  # type: ignore[arg-type]
    assert sorted(path.name for path in folders[0].iterdir()) == [jobs.HANDED_IN, exporting.SEALED, exporting.RECORD]
    data = (folders[0] / exporting.SEALED).read_bytes()
    record = json.loads((folders[0] / exporting.RECORD).read_text())
    opened_by = [export.read_digested(data, [Secret(str(key))], lambda: None) for key in (laptop, recovery)]
    (members, digest), again = opened_by
    assert again == opened_by[0] and list(members) == [*export.CONTROLLER_KEPT[:-1], *sorted(FOLDER)]
    assert {name: members[name].decode() for name in FOLDER} == FOLDER
    assert export.vm_host_keys(members) == HOSTS
    assert {key: record[key] for key in ("save", "kind", "opened", "size")} == {
        "save": SAVE, "kind": waiting.EXPORT, "opened": digest, "size": len(data)
    }  # fmt: skip
    manifest = export.manifest_of(members)
    assert (manifest["mode"], manifest["fleet"]) == (export.CONTROLLER, None)
    assert export.store_of(members) == (folders[0] / jobs.HANDED_IN).read_bytes()
    assert members[export.KEYS_STORE].decode() == DOCUMENT
    head = json.loads(members[export.AUDIT_HEAD])
    assert (head["seq"], head["broken"]) == (last[0], None) and len(head["hash"]) == 64
    for plain in (export.store_of(members)[:64], b"test.act", DOCUMENT.encode()):
        assert plain not in data and plain not in (folders[0] / exporting.RECORD).read_bytes()

    _broken(tmp_path / "state" / backup.BACKUP)
    (folders[1] / jobs.HANDED_IN).write_bytes((tmp_path / "state" / backup.BACKUP).read_bytes())
    (folders[1] / jobs.HANDED_IN).chmod(0o640)
    broken = Ctx(folders[1], both)
    assert await exporting.work(broken) == "succeeded"  # type: ignore[arg-type]
    assert broken.events[-1] == (exporting.BROKEN, exporting.BREAKS.format(count=1, seq=1))
    assert (folders[1] / exporting.SEALED).exists()


def _unchecked(path: Path) -> bytes:
    """A SQLite file with a trail whose free pages its header no longer names: quick_check says each never used."""
    with sqlite3.connect(path, autocommit=True) as connection:
        connection.execute("CREATE TABLE audit (seq INTEGER PRIMARY KEY, hash BLOB)")
        connection.execute("INSERT INTO audit VALUES (1, x'00')")
        connection.execute("CREATE TABLE filler (x BLOB)")
        connection.executemany("INSERT INTO filler VALUES (?)", [(bytes(3000),)] * 4)
        connection.execute("DROP TABLE filler")
    connection.close()
    data = bytearray(path.read_bytes())
    data[32:40] = bytes(8)
    return bytes(data)


@pytest.mark.anyio
async def test_no_export_is_written_without_a_key_or_from_a_copy_that_fails_its_check(
    tmp_path: Path, keys, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No key given, nothing handed, a handed file of the job's own account, a copy that is no SQLite file, one
    quick_check finds pages of never used, and one past the bound an export carries: each a sentence of its own, and
    nothing written."""
    _, _, both = keys
    folder = tmp_path / JOB
    folder.mkdir()
    with pytest.raises(exporting.Failed, match=exporting.UNSEALED):
        await exporting.work(Ctx(folder, None))  # type: ignore[arg-type]
    unfolded = "the fleet's folder holds a file that is no UTF-8 text"
    for given, why in (
        ({layer.UNFOLDED: unfolded}, unfolded),
        ({}, "what it handed is no folder's"),
        ({layer.FOLDER: {export.KEY: "k"}}, "what it handed is no folder's"),
        ({layer.FOLDER: {record.FILE: 2}}, "what it handed is no folder's"),
    ):
        handed = Ctx(folder, both)
        handed._job.inputs = given
        with pytest.raises(exporting.Failed) as failed:
            await exporting.work(handed)  # type: ignore[arg-type]
        assert str(failed.value) == exporting.UNFOLDED.format(why=why)
    with pytest.raises(job_main.Refused, match="handed the job nothing"):
        await exporting.work(Ctx(folder, both))  # type: ignore[arg-type]
    (folder / jobs.HANDED_IN).write_bytes(b"no store of the service's" * 100)
    own = Ctx(folder, both)
    own._job.account = os.getuid()
    with pytest.raises(job_main.Refused, match="no file of the service's"):
        await exporting.work(own)  # type: ignore[arg-type]
    with pytest.raises(exporting.Failed, match="fails its check"):
        await exporting.work(Ctx(folder, both))  # type: ignore[arg-type]
    (folder / jobs.HANDED_IN).write_bytes(_unchecked(tmp_path / "unchecked.sqlite"))
    with pytest.raises(exporting.Failed, match="fails its check .*never used"):
        await exporting.work(Ctx(folder, both))  # type: ignore[arg-type]
    monkeypatch.setattr(export, "MOST_STORE", 1024)
    with pytest.raises(exporting.Failed) as large:
        await exporting.work(Ctx(folder, both))  # type: ignore[arg-type]
    assert str(large.value) == exporting.LARGE.format(most=0)
    assert [path.name for path in folder.iterdir()] == [jobs.HANDED_IN]


@pytest.mark.anyio
async def test_the_service_hands_an_export_its_fleet_s_folder_whole_or_why_it_is_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card L78: the export's inputs carry the fleet's folder as the controller holds it, each file's text by its
    member's name (layer.folder over export.folder), none where no fleet is open; a file that is no UTF-8 text, one
    holding a value with a secret's shape (review 714's M3, probe P1: named by file and setting, never its value), or a
    folder past what a job is handed, is said (layer.UNFOLDED), never handed in part. The folder handed before the
    hand-over's record names the controller fails the take-over's check, the one after passes, and the record's time
    (Opened.handed, which re-arms the export) is said only once it names one (card L43's finding 29)."""
    where = paths.held(tmp_path)
    fleet = paths.fleet_dir(where)
    (fleet / "hosts" / "lab").mkdir(parents=True)
    for name, text in FOLDER.items():
        (fleet / name).write_text(text)
    assert layer.folder(where) == FOLDER and layer.folder(None) == {}

    async def held() -> Mapping[str, str]:
        return await asyncio.to_thread(layer.folder, where)

    made = backup.Backups(None, None, None, None, folder=held)  # type: ignore[arg-type]
    assert await made.inputs({}) == {layer.FOLDER: FOLDER}
    assert await backup.Backups(None, None, None, None).inputs({}) == {layer.FOLDER: {}}  # type: ignore[arg-type]
    (fleet / export.TAKEN).write_bytes(b"\xff")
    assert await made.inputs({}) == {layer.UNFOLDED: "the fleet's folder holds a file that is no UTF-8 text"}
    (fleet / export.TAKEN).write_text("")
    token = "ghp_" + "a" * 36
    shaped = "the fleet's folder's {} holds a value with a secret's shape{}, which no job is handed"
    for name, text, setting in (
        ("settings.yml", f"git_user_name: {token}\n", ", in its setting git_user_name"),
        ("hosts/lab/settings.yml", f"machines:\n  pi:\n    vm_user: {token}\n", ", in its setting machines"),
        ("machines.yml", f"pi:\n  user: {token}\n", ""),
    ):
        kept = (fleet / name).read_text() if (fleet / name).exists() else None
        (fleet / name).write_text(text)
        said = await made.inputs({})
        assert said == {layer.UNFOLDED: shaped.format(name, setting)} and token not in json.dumps(said), name
        (fleet / name).unlink() if kept is None else (fleet / name).write_text(kept)
    reading, controller = fleet_opened.Opened(where, None, None), record.new_id()  # type: ignore[arg-type]
    unnamed = record.first(record.new_id())
    times: list[int | None] = []
    for held in (unnamed, dataclasses.replace(unnamed, controller=controller)):
        (fleet / record.FILE).write_text(record.text(held))
        handed = await made.inputs({})
        folder = {name: text.encode() for name, text in handed[layer.FOLDER].items()}  # type: ignore[attr-defined]
        if held.controller == record.NONE:
            with pytest.raises(restore.Refused, match="carries no fleet's record"):
                restore.fleet_of(folder, controller)
        else:
            assert restore.fleet_of(folder, controller) == held
        times.append(await reading.handed())
    assert times == [None, int((fleet / record.FILE).stat().st_mtime) + 1]
    monkeypatch.setattr(layer, "MOST", 64)
    assert await made.inputs({}) == {layer.UNFOLDED: "the fleet's folder is past 64 bytes, more than a job is handed"}


@pytest.mark.anyio
async def test_a_controller_whose_fleet_s_record_cannot_be_read_hands_its_export_why_never_no_folder(
    tmp_path: Path,
) -> None:
    """Review 714's L1, probe P2: the service's fleet hands the folder where its record reads, none where it holds no
    fleet's folder at all, and why (layer.Unread, so the export fails UNFOLDED) where its record is refused or its
    folder holds none."""
    from claude_vm.control.service import opened

    where = paths.held(tmp_path)
    fleet = opened.Opened(where, None, None)  # type: ignore[arg-type]
    made = backup.Backups(None, None, None, None, folder=fleet.folder)  # type: ignore[arg-type]
    assert await made.inputs({}) == {layer.FOLDER: {}}
    record.write(where, record.first("f1ee7000-0000-4000-8000-0000000000f1"))
    assert list(await fleet.folder()) == [record.FILE]
    record.path(where).write_text("{")
    said = (await made.inputs({}))[layer.UNFOLDED]
    assert said.startswith("the fleet's record cannot be read (") and "does not read as JSON" in said
    record.path(where).unlink()
    assert await made.inputs({}) == {layer.UNFOLDED: "the fleet's record cannot be read (it holds no fleet.json)"}


class Handing(StandIn):
    """The unit stood in, each start noting whether the job's folder held the handed copy as it started."""

    def __init__(self) -> None:
        super().__init__()
        self.handed: list[bool] = []

    async def start(
        self, job: str, folder: Path, method: str, arguments: Mapping[str, object], hosts: tuple[str, ...] = ()
    ) -> None:
        self.handed.append((folder / jobs.HANDED_IN).exists())
        await super().start(job, folder, method, arguments)


def _exports(
    jobs_made: list[str], at: int = 0, state: str = "succeeded", kind: str = names.EXPORT_BACKUP
) -> Callable[[sqlite3.Connection], None]:
    def written(connection: sqlite3.Connection) -> None:
        for job in jobs_made:
            connection.execute(
                "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at) "
                "VALUES (?, ?, ?, ?, '{}', ?, ?)",
                (job, kind, state, f"{kind}-{job}", at, at),
            )

    return written


@pytest.mark.anyio
async def test_the_service_asks_with_the_kept_keys_hands_the_backup_and_keeps_the_newest_seven(
    tmp_path: Path, keys
) -> None:
    """backup.export refused while no key is kept, nothing started; then the job started with the keys the store
    keeps, whatever the caller sent, the backup in its folder before it starts and gone at its settling; the export
    jobs' saves waiting past the newest six removed oldest first, so seven wait with the new one, each an audit row,
    a save with no row and a destroy job's whose record says export left and listed as no export. The row is put once
    and kept as it is after, and made due now as keys are kept. A backup that fails its check is health's; the last
    export's end is health's last backup, a running one newer never."""
    _, _, both = keys
    rows: list[tuple[object, ...]] = []
    unit = Handing()
    async with jobs_service(tmp_path, unit) as service:
        kept = waiting.Saves(service.store, _trail(rows), service.folder)

        async def folder() -> Mapping[str, str]:
            return FOLDER

        made = backup.Backups(service.store, kept.recipients, kept, _trail(rows), folder=folder)
        served = api.Api("3.1.0", (made.operation(service.jobs),))
        caller = api.Caller(frozenset({names.EXPORT_BACKUP}), role=Role.SERVICE)
        refused = await served.dispatch(api.Request(names.EXPORT_BACKUP, {jobs.REQUEST_ID: "r0"}), caller)
        assert refused["error"]["data"]["code"] == backup.UNSEALED and service.unit.started == []  # type: ignore[index]
        await kept.keep(both.split())
        older = [f"{n:016x}-1" for n in range(1, 10)]
        await service.store.write(_exports([save.split("-")[0] for save in older]))
        await service.store.write(_exports([f"{0xB:016x}"], kind=names.DESTROY))
        for at, save in enumerate(older):
            _waiting(service.folder, b"x", b"x", save=save, at=float(at), kind=waiting.EXPORT)
        _waiting(service.folder, b"d", b"d", save=f"{0xA:016x}-1", at=0.5)
        _waiting(service.folder, b"f", b"f", save=f"{0xB:016x}-1", at=0.7, kind=waiting.EXPORT)
        asked = {jobs.REQUEST_ID: "r1"}
        reply = await served.dispatch(api.Request(names.EXPORT_BACKUP, asked), caller)
        job = str(reply["result"]["id"])  # type: ignore[index]
        inputs = json.loads((service.folder / job / jobs.INPUTS).read_text())
        assert inputs["arguments"][verbs.SEALED] == both and (service.folder / job / jobs.HANDED_IN).exists()
        assert inputs[layer.FOLDER] == FOLDER
        service.unit.end(job, "failed")
        await service.until(job, "failed")
        assert not (service.folder / job / jobs.HANDED_IN).exists()
        left = await kept.waiting()
        recorded = await made.record()
        await service.store.write(_exports([f"{0xC:016x}"], 1 << 40, "running"))
        running = await made.record()

        async def unusable(target: Path) -> None:
            raise store.Unusable("the backup fails quick_check")

        made.store.backup = unusable  # type: ignore[method-assign]
        failing = await served.dispatch(api.Request(names.EXPORT_BACKUP, {jobs.REQUEST_ID: "r2"}), caller)
        schedules = await _put_twice(service.store)
    assert [each["save"] for each in left] == [f"{0xA:016x}-1", f"{0xB:016x}-1", *older[3:]]
    assert [each.get(waiting.KIND) for each in left[:3]] == [None, None, waiting.EXPORT]
    assert [row for row in rows if row[1] == backup.PRUNED] == [(None, backup.PRUNED, ADMITTED, s) for s in older[:3]]
    assert unit.handed == [True]
    copied = {"at": recorded["copy"]["at"], "check": "ok"}  # type: ignore[index]
    assert (recorded["id"], recorded["state"], recorded["copy"]) == (job, "failed", copied)
    assert (running["id"], running["state"]) == (job, "failed")
    assert "error" in failing and made.last is not None and made.last["check"] == "the backup fails quick_check"
    assert schedules == [True, False, 500]


class _Spied:
    """A file opened, each read's size kept in sizes."""

    def __init__(self, stream: io.BufferedIOBase, sizes: list[int | None]) -> None:
        self.stream, self.sizes = stream, sizes

    def __enter__(self) -> _Spied:
        return self

    def __exit__(self, *raised: object) -> None:
        self.stream.close()

    def read(self, size: int | None = -1) -> bytes:
        self.sizes.append(size)
        return self.stream.read(size)


def test_the_copy_is_handed_and_taken_a_bounded_part_at_a_time_and_refused_by_its_size_unread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The service copies the backup READ_MOST bytes at a time, never whole; the job refuses a copy longer than it
    takes by its size, before a byte is read, and reads one that fits once, one byte past its bound at most."""
    copied: list[int | None] = []
    taken: list[int | None] = []
    opening, fdopening = open, os.fdopen
    monkeypatch.setattr(jobs, "READ_MOST", 4)
    monkeypatch.setattr(jobs, "open", lambda *given: _Spied(opening(*given), copied), raising=False)
    source, folder = tmp_path / "backup.sqlite", tmp_path / "job"
    source.write_bytes(b"0123456789")
    folder.mkdir()
    jobs.handed(folder, source)
    monkeypatch.setattr(os, "fdopen", lambda *given: _Spied(fdopening(*given), taken))
    handle = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        context = job_main.Context(SimpleNamespace(folder=handle, account=os.getuid() + 1))  # type: ignore[arg-type]
        with pytest.raises(job_main.Longer):
            context.handed(9)
        refused = list(taken)
        handed = context.handed(10)
    finally:
        os.close(handle)
    assert (folder / jobs.HANDED_IN).read_bytes() == handed == b"0123456789"
    assert (copied, refused, taken) == ([4, 4, 4, 4], [], [11])


AGE_GREASE = 4096


def test_the_reader_takes_the_largest_export_the_job_writes() -> None:
    """The reader's bounds hold what the job writes at the store's bound: deflate's stored blocks and gzip's frame
    within MOST_PACKED; the archive's headers, padding and end with the other members, then age's header to the most
    recipients, with room for the random stanza rage adds (AGE_GREASE), and a tag a chunk, within MOST_SOURCE; each
    overhead held to what packed, archive and age make."""
    import tarfile

    keys = [str(sealed.age().x25519.Identity.generate().to_public()) for _ in range(verbs.RECIPIENTS_MOST)]
    empty = len(exporting.sealed(b"", tuple(keys)))

    def packed_most(size: int) -> int:
        return size + (size >> 12) + (size >> 14) + (size >> 25) + 7 + 18

    def archived_most(store_size: int, rest: int) -> int:
        return store_size + rest + 2 * export.BLOCK * len(export.CONTROLLER_TOP) + tarfile.RECORDSIZE

    def sealed_most(size: int) -> int:
        return empty + AGE_GREASE + size + 16 * -(-size // (64 << 10))

    sample = os.urandom(export.CHUNK + 1)
    store_packed = export.packed(sample)
    members = {name: b"m" * 700 for name in export.CONTROLLER_TOP} | {export.SERVICE_STORE: store_packed}
    plain = export.archive(members, 0.0)
    assert len(store_packed) <= packed_most(len(sample))
    assert len(plain) <= archived_most(len(store_packed), 3 * 700)
    assert len(exporting.sealed(plain, tuple(keys))) <= sealed_most(len(plain))
    assert export.MOST_PACKED >= packed_most(export.MOST_STORE)
    assert export.MOST_SOURCE >= sealed_most(archived_most(export.MOST_PACKED, export.MOST_TOTAL))


async def _put_twice(opened: store.Store) -> list[object]:
    async def unsealed() -> bool:
        return False

    scheduler = schedule.Scheduler(opened, unsealed, clock=lambda: 100)
    put = [await backup.put(scheduler, 100), await backup.put(scheduler, 200)]
    await backup.due(scheduler, 500)
    query = "SELECT due_at FROM schedules WHERE name = ?"
    (due,) = await opened.read(lambda connection: connection.execute(query, (backup.ROW,)).fetchone())
    return [*put, due]


@pytest.mark.anyio
async def test_a_start_cancelled_as_its_copy_is_handed_is_settled_and_its_copy_removed(tmp_path: Path) -> None:
    """A start the scheduler's deadline cancels while the copy is handed leaves no job open: it is watched, settled
    lost, its copy removed, and nothing started."""
    import asyncio

    held = asyncio.Event()

    async def handing(folder: Path) -> None:
        (folder / jobs.HANDED_IN).write_bytes(b"copy")
        held.set()
        await asyncio.Event().wait()

    async with jobs_service(tmp_path) as service:
        plan = jobs.Plan(lambda arguments: {}, lambda arguments: ["export"], handing)
        served = api.Api("3.1.0", (service.jobs.operation(names.EXPORT_BACKUP, None, plan),))
        caller = api.Caller(frozenset({names.EXPORT_BACKUP}), role=Role.SERVICE)
        task = asyncio.create_task(served.dispatch(api.Request(names.EXPORT_BACKUP, {jobs.REQUEST_ID: "r1"}), caller))
        await held.wait()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        [(job,)] = await service.rows("SELECT id FROM jobs")
        await service.until(str(job), jobs.LOST)
        assert not (service.folder / str(job) / jobs.HANDED_IN).exists() and service.unit.started == []


@pytest.mark.anyio
async def test_a_break_of_the_trail_is_one_item_by_its_last_row_and_a_large_store_one_of_its_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The job's check goes on past a break: row 2 changed, then row 5, says 2 and then 5, with how many. The newest
    succeeded export's break is one item by that row, whose dismissal holds for the exports after that find the same
    one, a failed export newer still included; a row changed after it is an item of its own, undismissed; it is
    forgotten once an export finds none. A store of half the bound an export carries is an item, said by the list."""
    path = tmp_path / "trail.sqlite"
    async with await store.Store.open(path) as kept:
        trail = await _acted(kept, 6, tmp_path / "no-journal")
        await trail.aclose()
    heads = []
    for seq in (2, 5):
        _broken(path, seq)
        heads.append(exporting.head(path.read_bytes()))
    assert [(head["broken"], head["breaks"]) for head in heads] == [(2, 1), (5, 2)]
    told = [[{"kind": exporting.BROKEN, "data": {"seq": each["broken"]}}] for each in heads]
    events: dict[str, list[Mapping[str, object]]] = {}

    async def said(job: str) -> list[Mapping[str, object]]:
        return events.get(job, [])

    async def unsealed() -> bool:
        return False

    def breaks(items: list[attention.Item]) -> list[tuple[str, int | None]]:
        return [(item.machine, item.dismissed_at) for item in items if item.kind == attention.BROKEN]

    seen = []
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        listed = attention.Attention(opened, Read(), unsealed, lambda: 50, said=said)
        for number, at, state, given in ((1, 10, "succeeded", told[0]), (2, 20, "succeeded", told[0])):
            await opened.write(_exports([f"{number:016x}"], at, state))
            events[f"{number:016x}"] = given
            seen.append(await listed.items())
            if number == 1:
                assert await listed.dismiss(attention.BROKEN, "2")
        await opened.write(_exports([f"{3:016x}"], 25, "failed"))
        seen.append(await listed.items())
        await opened.write(_exports([f"{4:016x}"], 30))
        events[f"{4:016x}"] = told[1]
        seen.append(await listed.items())
        await opened.write(_exports([f"{5:016x}"], 40))
        gone = await listed.items()
        forgot = await listed.forget()
        monkeypatch.setattr(export, "MOST_STORE", 1024)
        large = await listed.items()
    assert [(item.kind, item.machine, item.line["text"]) for item in seen[0]] == [
        (attention.BROKEN, "2", attention.BROKEN_SAID.format(seq=2))
    ]
    assert [breaks(items) for items in seen[1:]] == [[("2", 50)], [("2", 50)], [("5", None)]]
    assert breaks(gone) == [] and forgot == 1
    assert attention.LARGE in [item.kind for item in large] and attention.LARGE not in [item.kind for item in gone]
    monkeypatch.undo()
    stored = attention.stored(False, [], (), export.MOST_STORE // 2)
    said_large = attention.LARGE_SAID.format(size=256, most=512)
    assert [(item.kind, item.line["text"]) for item in stored] == [(attention.LARGE, said_large)]
    assert attention.stored(False, [], (), export.MOST_STORE // 2 - 1) == []


@pytest.fixture
def enrolled(tmp_path: Path, keys) -> Iterator[state.Controller]:
    laptop, _, _ = keys
    folder = tmp_path / "controller"
    folder.mkdir(mode=0o700)
    (folder / collecting.KEY).write_text(str(laptop) + "\n")
    (folder / collecting.KEY).chmod(0o600)
    yield state.Controller(CONTROLLER, "100.64.0.9", "laptop1", folder)


def _sealed_export(both: str, folder: Mapping[str, bytes] | None = None) -> tuple[bytes, bytes]:
    head = {"seq": 0, "hash": "0" * 64, "broken": None}
    plain = exporting.archive(export.packed(b"store"), DOCUMENT, head, 0.0, folder=folder)
    return exporting.sealed(plain, tuple(both.split())), plain


def test_sync_keeps_an_export_whole_in_the_folder_named_and_one_waits_where_none_is(
    tmp_path: Path, keys, enrolled: state.Controller, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no control_export_dir an export is said to wait and nothing is fetched; with one, it is fetched, opened
    by the base's reader as a control VM's, kept whole as export-<time>-<save>.age at 0600, and removed by the digest
    of what it seals; one that does not open here fails sync, nothing kept; a second collection of the same save
    never writes over the first. One made before the hand-over is said so, with when the next is due; one whose
    folder carries the record naming the controller is not (card L43's finding 29)."""
    laptop, _, both = keys
    data, plain = _sealed_export(both)
    told: list[tuple[str, object]] = []
    listing = [SAVE]

    class Session:
        def call(self, method: str, params: dict[str, object]) -> object:
            told.append((method, dict(params)))
            listed = [{"save": save, "kind": waiting.EXPORT} for save in listing]
            answer = {"saves": listed, waiting.NEXT_EXPORT: 1798761600}
            return answer if method == collecting.LIST else {"removed": params["save"]}

        def close(self) -> None:
            pass

    def connect(controller: object, control_dir: object) -> Session:
        return Session()

    def unfetched(save: str) -> object:
        raise AssertionError("fetched")

    root, said = tmp_path / "exports", list[str]()
    for named, bulk in ((None, unfetched), (root, _channel(_header(data, save=SAVE), tmp_path))):
        monkeypatch.setattr(collecting, "exports_root", lambda named=named: named)
        err = io.StringIO()
        status = collecting.sync(enrolled, tmp_path, tmp_path / "sessions", err=err, bulk=bulk, connect=connect)
        said.append(err.getvalue().strip())
        assert status == EXITS["done"], said
    [kept] = root.iterdir()
    assert said[0] == collecting.EXPORT_WAITS.format(save=SAVE)
    unfleeted = {**bridged.DEAD, "save": SAVE, "due": "2027-01-01 00:00:00 UTC"}
    collected_line = collecting.EXPORT_COLLECTED.format(save=SAVE, path=kept)
    assert said[1].splitlines() == [collected_line, printer.said(collecting.EXPORT_UNFLEETED, unfleeted)]
    assert kept.name.startswith("export-") and kept.name.endswith(f"-{SAVE}.age") and kept.read_bytes() == data
    assert kept.stat().st_mode & 0o777 == 0o600
    opened = hashlib.sha256(plain).hexdigest()
    collected = (collecting.COLLECTED, {"save": SAVE, "opened": opened})
    assert told == [(collecting.LIST, {}), (collecting.LIST, {}), collected]
    other = sealed.age().x25519.Identity.generate()
    foreign = exporting.sealed(plain, (str(other.to_public()),))
    bulk = _channel(_header(foreign, save=SAVE), tmp_path)
    failed = collecting.sync(enrolled, tmp_path, tmp_path / "sessions", err=io.StringIO(), bulk=bulk, connect=connect)
    assert failed == EXITS["failed"] and list(root.iterdir()) == [kept]
    named = record.text(dataclasses.replace(record.first(record.new_id()), controller=CONTROLLER))
    fleeted, _ = _sealed_export(both, {record.FILE: named.encode()})
    listing[:] = [f"{JOB}-2"]
    err = io.StringIO()
    bulk = _channel(_header(fleeted, save=listing[0]), tmp_path)
    status = collecting.sync(enrolled, tmp_path, tmp_path / "sessions", err=err, bulk=bulk, connect=connect)
    [handed] = set(root.iterdir()) - {kept}
    assert status == EXITS["done"]
    assert err.getvalue().splitlines() == [collecting.EXPORT_COLLECTED.format(save=listing[0], path=handed)]
    handed.unlink()
    monkeypatch.setattr(collecting.time, "strftime", lambda *args: kept.name.split("-")[1])
    with pytest.raises(collecting.Failed, match="could not be made"):
        collecting.exported(SAVE, root, laptop, _channel(_header(data, save=SAVE), tmp_path))
    assert list(root.iterdir()) == [kept]


def test_the_export_folder_is_refused_in_the_fleet_s_folder_and_in_a_work_tree(tmp_path: Path) -> None:
    """control_export_dir: empty, none; in the fleet's folder or a git work tree, refused by name; else the folder."""
    home = tmp_path / "fleet"
    home.mkdir()
    environ = {**os.environ, paths.VARIABLE: str(home), "HOME": str(tmp_path / "me")}
    checkout = tmp_path / "checkout"
    subprocess.run(["git", "init", "-q", str(checkout)], check=True, capture_output=True)
    fleet = paths.fleet_dir(paths.home(destroy.PROGRAM_ROOT, environ)) / "exports"
    found: list[object] = []
    for given in ("", str(fleet), str(checkout / "deep" / "exports"), str(tmp_path / "kept")):
        (home / paths.CLIENT).write_text(f"control_export_dir: {given!r}\n" if given else "")
        try:
            found.append(collecting.exports_root(environ))
        except collecting.Failed as failed:
            found.append(str(failed))
    assert found[0] is None and found[3] == tmp_path / "kept"
    assert "in the fleet's folder" in str(found[1]) and f"git work tree {checkout.resolve()}" in str(found[2])


def test_an_export_that_opens_to_no_control_vm_s_is_refused_and_nothing_is_kept(tmp_path: Path, keys) -> None:
    """A save that opens to a fleet's export, or one sealed to another key, is refused, the fetched file removed."""
    laptop, _, both = keys
    members = {
        export.MANIFEST: export.manifest("6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b", 0.0),
        export.KEY: b"k\n",
        record.FILE: b"{}",
        sealed.FILE: b"v",
    }
    fleet = export.archive(members, 0.0)
    other = sealed.age().x25519.Identity.generate()
    for data, why in (
        (exporting.sealed(fleet, tuple(both.split())), "it opens to no control VM's export"),
        (exporting.sealed(_sealed_export(both)[1], (str(other.to_public()),)), "none of the keys here opens it"),
    ):
        with pytest.raises(collecting.Failed, match=why):
            collecting.exported(SAVE, tmp_path / "exports", laptop, _channel(_header(data, save=SAVE), tmp_path))
        assert list((tmp_path / "exports").iterdir()) == []


def test_a_controller_s_export_carries_the_vms_host_keys_alone_and_reads_none_where_it_holds_none() -> None:
    """Card L62: the export's VM_HOST_KEYS holds one known-hosts line per VM, read back by identity, so that a computer
    taking the fleet back checks a VM the controller made after the hand-over; an export written before it held none
    reads as none; a line that is no VM's host key, an identity twice, or the member in a standalone export, refuses
    the export whole."""
    made = 1_700_000_000.0
    plain = exporting.archive(gzip.compress(b"s" * 64), DOCUMENT, {"seq": 0}, made, HOSTS)
    members = export._members(plain)
    export._held(members)
    assert members[export.VM_HOST_KEYS] == f"{VM_B} {HOSTS[VM_B]}\n{VM_A} {HOSTS[VM_A]}\n".encode()
    assert export.vm_host_keys(members) == HOSTS
    older = export._members(exporting.archive(gzip.compress(b"s" * 64), DOCUMENT, {"seq": 0}, made))
    assert export.VM_HOST_KEYS not in older and export.vm_host_keys(older) == {}
    for held in (f"{VM_A} ssh-ed25519 AAAA\n", f"lab {HOSTS[VM_A]}\n", f"{VM_A} {HOSTS[VM_A]}\n" * 2):
        with pytest.raises(export.Refused, match=export.VM_HOST_KEYS):
            export.vm_host_keys({export.VM_HOST_KEYS: held.encode()})
    with pytest.raises(ValueError, match="identity alone"):
        export.vm_host_keys_member({"lab": HOSTS[VM_A]})
    standalone = {name: b"" for name in export.NEEDED} | {export.VM_HOST_KEYS: b""}
    standalone[export.MANIFEST] = json.dumps({"format": 1, "mode": export.MODE}).encode()
    with pytest.raises(export.Refused, match="never carries"):
        export._held(standalone)
