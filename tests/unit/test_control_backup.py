"""The scheduled export (card L24, docs/architecture/engine/11-control.md §16.11): the service hands a job of the kind
backup.export its store's checked backup and the keys the saves are sealed to; the job seals the store, the key
holder's document and the trail's head into one file of the base's export format (fleet/export.py, mode controller),
written as a save, the store gzip packed; the base's reader opens it with either key, and nothing but ciphertext is
written to the job's folder, the handed copy removed at its settling (test_control_saves.py) and at a start cancelled.
The newest seven of the export jobs' saves wait; control sync collects one into control_export_dir, kept whole under a
name of its own. A break of the trail is one attention item by its row; the store's size is health's and, past half
the bound, the list's. In this process, against stores of the service's own.
"""

from __future__ import annotations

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

from claude_vm.control import names
from claude_vm.control.client import saves as collecting
from claude_vm.control.client import state
from claude_vm.control.job import backup as exporting
from claude_vm.control.job import main as job_main
from claude_vm.control.job import verbs
from claude_vm.control.names import Role
from claude_vm.control.service import api, attention, audit, backup, jobs, schedule, store
from claude_vm.control.service import saves as waiting
from claude_vm.control.service.audit import ADMITTED
from claude_vm.engine import destroy
from claude_vm.fleet import export, paths, record, sealed
from claude_vm.schema.words import EXITS
from claude_vm.secret import Secret

JOB = "5e1d0c2b3a4f6e7d"
SAVE = f"{JOB}-1"
DOCUMENT = '{"format": 1, "slots": {}, "secrets": {}}\n'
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
        self._job = SimpleNamespace(folder=self.handle, account=os.getuid() + 1)

    created = job_main.Context.created
    write = job_main.Context.write
    handed = job_main.Context.handed

    async def exported(self) -> str:
        return DOCUMENT

    def emit(self, kind: str, machine: str | None = None, text: str = "", **data: object) -> int:
        self.events.append((kind, text))
        return len(self.events)


async def _acted(opened: store.Store, count: int, journal: Path) -> audit.Trail:
    trail = await audit.Trail.open(opened, path=str(journal))
    for each in range(count):
        await trail.act(SERVICE, "test.act", ADMITTED, f"row {each}")
    return trail


def _broken(path: Path) -> None:
    """The store at path with its trail's first row changed by hand, its triggers dropped first."""
    with sqlite3.connect(path, autocommit=True) as connection:
        triggers = connection.execute("SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'audit'")
        for (name,) in triggers.fetchall():
            connection.execute(f'DROP TRIGGER "{name}"')
        connection.execute("UPDATE audit SET subject = 'changed' WHERE seq = 1")
    connection.close()


@pytest.mark.anyio
async def test_the_job_seals_the_checked_store_the_document_and_the_trail_s_head_and_writes_nothing_else(
    tmp_path: Path, keys
) -> None:
    """The service's backup is handed into the folder (0640) and its check kept for health; the job's one save opens
    by the base's reader with either key to the four members of a control VM's export, the trail's head the store's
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
    assert again == opened_by[0] and list(members) == list(export.CONTROLLER_TOP)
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
    assert broken.events[-1] == (exporting.BROKEN, exporting.BREAKS.format(seq=1))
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


class Handing(StandIn):
    """The unit stood in, each start noting whether the job's folder held the handed copy as it started."""

    def __init__(self) -> None:
        super().__init__()
        self.handed: list[bool] = []

    async def start(self, job: str, folder: Path, method: str, arguments: Mapping[str, object]) -> None:
        self.handed.append((folder / jobs.HANDED_IN).exists())
        await super().start(job, folder, method, arguments)


def _exports(jobs_made: list[str], at: int = 0) -> Callable[[sqlite3.Connection], None]:
    def written(connection: sqlite3.Connection) -> None:
        for job in jobs_made:
            connection.execute(
                "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at) "
                "VALUES (?, ?, 'succeeded', ?, '{}', ?, ?)",
                (job, names.EXPORT_BACKUP, f"export-{job}", at, at),
            )

    return written


@pytest.mark.anyio
async def test_the_service_asks_with_the_kept_keys_hands_the_backup_and_keeps_the_newest_seven(
    tmp_path: Path, keys
) -> None:
    """backup.export refused while no key is kept, nothing started; then the job started with the keys the store
    keeps, whatever the caller sent, the backup in its folder before it starts and gone at its settling; the export
    jobs' saves waiting past the newest six removed oldest first, so seven wait with the new one, each an audit row,
    a destroy's save and one whose record alone says export left and listed as no export. The row is put once and
    kept as it is after, and made due now as keys are kept. A backup that fails its check is health's; the last
    export's end is health's last backup."""
    _, _, both = keys
    rows: list[tuple[object, ...]] = []
    unit = Handing()
    async with jobs_service(tmp_path, unit) as service:
        kept = waiting.Saves(service.store, _trail(rows), service.folder)
        made = backup.Backups(service.store, kept.recipients, kept, _trail(rows))
        served = api.Api("3.1.0", (made.operation(service.jobs),))
        caller = api.Caller(frozenset({names.EXPORT_BACKUP}), role=Role.SERVICE)
        refused = await served.dispatch(api.Request(names.EXPORT_BACKUP, {jobs.REQUEST_ID: "r0"}), caller)
        assert refused["error"]["data"]["code"] == backup.UNSEALED and service.unit.started == []  # type: ignore[index]
        await kept.keep(both.split())
        older = [f"{n:016x}-1" for n in range(1, 10)]
        await service.store.write(_exports([save.split("-")[0] for save in older]))
        for at, save in enumerate(older):
            _waiting(service.folder, b"x", b"x", save=save, at=float(at), kind=waiting.EXPORT)
        _waiting(service.folder, b"d", b"d", save=f"{0xA:016x}-1", at=0.5)
        _waiting(service.folder, b"f", b"f", save=f"{0xB:016x}-1", at=0.7, kind=waiting.EXPORT)
        asked = {jobs.REQUEST_ID: "r1"}
        reply = await served.dispatch(api.Request(names.EXPORT_BACKUP, asked), caller)
        job = str(reply["result"]["id"])  # type: ignore[index]
        inputs = json.loads((service.folder / job / jobs.INPUTS).read_text())
        assert inputs["arguments"][verbs.SEALED] == both and (service.folder / job / jobs.HANDED_IN).exists()
        service.unit.end(job, "failed")
        await service.until(job, "failed")
        assert not (service.folder / job / jobs.HANDED_IN).exists()
        left = await kept.waiting()
        recorded = await made.record()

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
    assert "error" in failing and made.last is not None and made.last["check"] == "the backup fails quick_check"
    assert schedules == [True, False, 500]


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
async def test_a_break_of_the_trail_is_one_item_by_its_row_and_a_large_store_one_of_its_own(tmp_path: Path) -> None:
    """The newest export that said the trail breaks is one item by the row, whose dismissal holds for the exports
    after that find the same break, and is forgotten once one finds none; a store of half the bound an export carries
    is an item of its own, one a byte smaller none."""
    events: dict[str, list[Mapping[str, object]]] = {}
    breaks = [{"kind": exporting.BROKEN, "machine": None, "text": "", "data": {"seq": 1}}]

    async def said(job: str) -> list[Mapping[str, object]]:
        return events.get(job, [])

    async def unsealed() -> bool:
        return False

    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        listed = attention.Attention(opened, Read(), unsealed, lambda: 50, said=said)
        for number, at, told in ((1, 10, breaks), (2, 20, breaks), (3, 30, [])):
            await opened.write(_exports([f"{number:016x}"], at))
            events[f"{number:016x}"] = told
            if number == 1:
                first = await listed.items()
                assert await listed.dismiss(attention.BROKEN, "1")
            elif number == 2:
                second = [(item.machine, item.dismissed_at) for item in await listed.items()]
        assert await listed.items() == [] and await listed.forget() == 1
    assert [(item.kind, item.machine, item.line["text"]) for item in first] == [
        (attention.BROKEN, "1", attention.BROKEN_SAID.format(seq=1))
    ]
    assert second == [("1", 50)]
    large = attention.stored(False, [], (), export.MOST_STORE // 2)
    said_large = attention.LARGE_SAID.format(size=256, most=512)
    assert [(item.kind, item.line["text"]) for item in large] == [(attention.LARGE, said_large)]
    assert attention.stored(False, [], (), export.MOST_STORE // 2 - 1) == []


@pytest.fixture
def enrolled(tmp_path: Path, keys) -> Iterator[state.Controller]:
    laptop, _, _ = keys
    folder = tmp_path / "controller"
    folder.mkdir(mode=0o700)
    (folder / collecting.KEY).write_text(str(laptop) + "\n")
    (folder / collecting.KEY).chmod(0o600)
    yield state.Controller("ctl", "100.64.0.9", "laptop1", folder)


def _sealed_export(both: str) -> tuple[bytes, bytes]:
    plain = exporting.archive(export.packed(b"store"), DOCUMENT, {"seq": 0, "hash": "0" * 64, "broken": None}, 0.0)
    return exporting.sealed(plain, tuple(both.split())), plain


def test_sync_keeps_an_export_whole_in_the_folder_named_and_one_waits_where_none_is(
    tmp_path: Path, keys, enrolled: state.Controller, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no control_export_dir an export is said to wait and nothing is fetched; with one, it is fetched, opened
    by the base's reader as a control VM's, kept whole as export-<time>-<save>.age at 0600, and removed by the digest
    of what it seals; one that does not open here fails sync, nothing kept; a second collection of the same save
    never writes over the first."""
    laptop, _, both = keys
    data, plain = _sealed_export(both)
    told: list[tuple[str, object]] = []

    class Session:
        def call(self, method: str, params: dict[str, object]) -> object:
            told.append((method, dict(params)))
            listed = [{"save": SAVE, "kind": waiting.EXPORT}]
            return {"saves": listed} if method == collecting.LIST else {"removed": params["save"]}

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
    assert said[1] == collecting.EXPORT_COLLECTED.format(save=SAVE, path=kept)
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
