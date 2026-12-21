"""The service's store, lib/claude_vm/control/service/store.py (docs/architecture/engine/11-control.md §16.11).

One SQLite file in the service's state directory, on one connection that one worker thread owns, with a rollback
journal and synchronous=EXTRA: with one connection WAL would buy nothing and add two files that must travel with the
database. Every table is STRICT, which needs SQLite 3.37.0, so a library below that is refused at open. The file
carries the service's application_id and its schema's version in user_version: a file of another program's, or one
newer than the code, is refused from its first 100 bytes, before SQLite opens it, so that neither it nor a journal or
WAL beside it is written, not even by SQLite's own recovery, and an older release never writes over what a newer one
made. Each migration runs in a transaction of its own, after a backup of the file as it was. Every write is one
transaction of BEGIN IMMEDIATE, all of it or none; a backup is the connection's own copy, synced, checked by
quick_check and only then renamed over the last one, its folder synced after. Two details no test here can see, with
one connection: that a write's transaction is IMMEDIATE rather than deferred, and that the check opens its copy
read-only; both are what the design says (N-13), kept for a second connection, which the design forbids.
"""

from __future__ import annotations

import asyncio
import os
import sqlite3
import stat
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

import pytest

from claude_vm.control import names
from claude_vm.control.service import store

TABLES = {
    "devices",
    "sessions",
    "settings",
    "passkeys",
    "approvals",
    "jobs",
    "job_locks",
    "audit",
    "audit_folds",
    "audit_sent",
    "store_swept",
    "settings_handed",
    "schedules",
    "attention_marks",
    "editor_machines",
    "signins",
    "enrolments",
    "push_subscriptions",
}
LATER = "CREATE TABLE later (id INTEGER PRIMARY KEY) STRICT;"
VERSION = len(store.MIGRATIONS)
LIB = Path(__file__).resolve().parents[2] / "lib"


async def _opened(path: Path, migrations: tuple[str, ...] = store.MIGRATIONS) -> None:
    async with await store.Store.open(path, migrations):
        pass


def _put(name: str, value: str) -> Callable[[sqlite3.Connection], None]:
    def work(connection: sqlite3.Connection) -> None:
        connection.execute(
            "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, 0) "
            "ON CONFLICT (name) DO UPDATE SET value = excluded.value",
            (name, value),
        )

    return work


def _setting(connection: sqlite3.Connection, name: str) -> str | None:
    row = connection.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
    return row[0] if row else None


def _state(tmp_path: Path) -> Path:
    state = tmp_path / "state"
    state.mkdir()
    return state


def _folder(path: Path) -> dict[str, bytes]:
    return {child.name: child.read_bytes() for child in sorted(path.parent.iterdir())}


def _header(path: Path) -> tuple[int, int, str]:
    copy = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return (
            copy.execute("PRAGMA application_id").fetchone()[0],
            copy.execute("PRAGMA user_version").fetchone()[0],
            copy.execute("PRAGMA quick_check").fetchone()[0],
        )
    finally:
        copy.close()


def test_the_minimum_sqlite_is_3_37_0_and_one_below_is_refused_at_open(tmp_path, monkeypatch) -> None:
    """STRICT tables came with SQLite 3.37.0, and the library is the interpreter's own, whose version no one chose: it
    is read at open, before the file is made."""
    state = _state(tmp_path)
    assert store.MINIMUM == (3, 37, 0)
    assert sqlite3.sqlite_version_info >= store.MINIMUM
    store.check_version((3, 37, 0))
    with pytest.raises(store.Unusable, match=r"3\.36\.9 is older than 3\.37\.0"):
        store.check_version((3, 36, 9))
    monkeypatch.setattr(sqlite3, "sqlite_version_info", (3, 36, 9))
    with pytest.raises(store.Unusable):
        asyncio.run(_opened(state / "store.sqlite"))
    assert list(state.iterdir()) == []


def test_the_store_is_one_file_in_the_service_s_state_directory() -> None:
    assert store.PATH.parent == Path(names.SERVICE_STATE)


def test_a_new_store_has_every_table_strict_its_pragmas_and_its_marks(tmp_path) -> None:
    """Every table is STRICT, so a value of the wrong type is refused, not stored; foreign keys are enforced, which
    SQLite leaves off unless a connection asks; the file is the service's alone, mode 0600."""
    state = _state(tmp_path)
    path = state / "store.sqlite"

    async def look() -> tuple[object, ...]:
        async with await store.Store.open(path) as opened:

            def read(connection: sqlite3.Connection) -> tuple[object, ...]:
                listed = connection.execute("PRAGMA main.table_list").fetchall()
                pragmas = tuple(
                    connection.execute(f"PRAGMA {name}").fetchone()[0]
                    for name in ("foreign_keys", "trusted_schema", "journal_mode", "synchronous")
                )
                return listed, pragmas

            listed, pragmas = await opened.read(read)
            with pytest.raises(sqlite3.IntegrityError, match="cannot store TEXT value in INTEGER column"):
                await opened.write(
                    lambda c: c.execute("INSERT INTO settings (name, value, changed_at) VALUES ('a', '1', 'now')")
                )
            with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
                await opened.write(lambda c: c.execute("INSERT INTO sessions VALUES (x'00', 7, 'n1', 0, 0)"))
            return listed, pragmas

    listed, pragmas = asyncio.run(look())
    ours = {row[1]: row[5] for row in listed if row[2] == "table" and not row[1].startswith("sqlite_")}
    assert ours == dict.fromkeys(TABLES, 1)
    assert pragmas == (1, 0, "delete", 3)
    assert _header(path) == (store.APPLICATION_ID, len(store.MIGRATIONS), "ok")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert [child.name for child in state.iterdir()] == ["store.sqlite"]


DEVICE = "INSERT INTO devices (name, kind, public_key, fingerprint, node, added_at, revoked_at) VALUES "
ROWS = {
    "a key with no fingerprint": DEVICE + "('k1', 'computer', 'ssh-ed25519 k', NULL, NULL, 0, NULL)",
    "neither a key nor a node": DEVICE + "('k2', 'computer', NULL, NULL, NULL, 0, NULL)",
    "an editor's node": DEVICE + "('e1', 'editor', 'ssh-ed25519 e', 'SHA256:e', 'nEDITOR1', 0, NULL)",
    "an agent's node": DEVICE + "('a1', 'agent', 'ssh-ed25519 a', 'SHA256:a', 'nAGENT1', 0, NULL)",
    "a live device's node": DEVICE + "('p2', 'computer', NULL, NULL, 'nPHONE1', 0, NULL)",
    "a revoked device's node": DEVICE + "('p3', 'computer', NULL, NULL, 'nGONE1', 0, NULL)",
    "a session of no node": "INSERT INTO sessions VALUES (x'01', 1, NULL, 0, 1)",
}


def test_a_node_is_a_computer_s_one_among_live_devices_and_a_device_needs_a_key_or_a_node(tmp_path) -> None:
    """A node is a person's computer's (a phone is one), so an editor or an agent never gets a session; a node is
    unique among the devices not revoked alone, so a revoked phone can be enrolled again; a key comes with its
    fingerprint, and a device with neither key nor node is none; a session names the node it was made from (review
    495's M1, M3 and M5: each row breaks one rule, or none)."""

    def put(connection: sqlite3.Connection) -> None:
        connection.execute(DEVICE + "('phone1', 'computer', NULL, NULL, 'nPHONE1', 0, NULL)")
        connection.execute(DEVICE + "('gone1', 'computer', NULL, NULL, 'nGONE1', 0, 5)")

    async def tried() -> dict[str, str]:
        said = {}
        async with await store.Store.open(tmp_path / "store.sqlite") as opened:
            await opened.write(put)
            for why, row in ROWS.items():
                try:
                    await opened.write(lambda c, row=row: c.execute(row))
                    said[why] = "stored"
                except sqlite3.IntegrityError as error:
                    said[why] = str(error).split(":")[0] if str(error).startswith("CHECK") else str(error)
        return said

    assert asyncio.run(tried()) == {
        "a key with no fingerprint": "CHECK constraint failed",
        "neither a key nor a node": "CHECK constraint failed",
        "an editor's node": "CHECK constraint failed",
        "an agent's node": "CHECK constraint failed",
        "a live device's node": "UNIQUE constraint failed: devices.node",
        "a revoked device's node": "stored",
        "a session of no node": "NOT NULL constraint failed: sessions.node",
    }


def test_a_second_open_of_a_migrated_file_changes_nothing(tmp_path) -> None:
    state = _state(tmp_path)
    path = state / "store.sqlite"
    asyncio.run(_opened(path))
    before = _folder(path)
    asyncio.run(_opened(path))
    assert _folder(path) == before


def test_a_start_backs_up_the_file_before_its_first_migration(tmp_path) -> None:
    """The backup is the file as the last release left it, beside it, named for its version, so that a migration that
    goes wrong in a way its transaction cannot undo can be taken back by hand."""
    state = _state(tmp_path)
    path = state / "store.sqlite"

    async def older() -> None:
        async with await store.Store.open(path) as opened:
            await opened.write(_put("kept", '"yes"'))

    asyncio.run(older())
    asyncio.run(_opened(path, (*store.MIGRATIONS, LATER)))
    backup = state / f"store.v{VERSION}.sqlite"
    assert sorted(child.name for child in state.iterdir()) == ["store.sqlite", backup.name]
    assert _header(backup) == (store.APPLICATION_ID, VERSION, "ok")
    assert _header(path) == (store.APPLICATION_ID, VERSION + 1, "ok")
    copy = sqlite3.connect(backup)
    try:
        assert _setting(copy, "kept") == '"yes"'
        assert copy.execute("SELECT count(*) FROM sqlite_schema WHERE name = 'later'").fetchone()[0] == 0
    finally:
        copy.close()


def test_the_second_schema_holds_each_editor_enrolled_before_it_to_no_computer_and_keeps_the_rest(tmp_path) -> None:
    """Card L21n: SCHEMA_2 adds the computer that enrolled an agent's or an editor's device; on a store of SCHEMA_1 an
    editor already there is held to none, its row and machines kept, after the backup of the first version."""
    state = _state(tmp_path)
    path = state / "store.sqlite"
    editor = "INSERT INTO devices (name, kind, public_key, fingerprint, added_at) VALUES ('ed1', 'editor', 'k', 'f', 0)"

    def first(connection: sqlite3.Connection) -> None:
        connection.execute("INSERT INTO devices (name, kind, node, added_at) VALUES ('laptop1', 'computer', 'n1', 0)")
        connection.execute(editor)
        connection.execute("INSERT INTO editor_machines (device, machine) VALUES (2, 'alpha')")

    def computer(connection: sqlite3.Connection) -> None:
        connection.execute("UPDATE devices SET enrolled_by = 1 WHERE name = 'laptop1'")

    async def run() -> list[tuple[object, ...]]:
        async with await store.Store.open(path, (store.SCHEMA_1,)) as opened:
            await opened.write(first)
        async with await store.Store.open(path) as opened:
            rows = await opened.read(
                lambda c: c.execute(
                    "SELECT name, enrolled_by, (SELECT count(*) FROM editor_machines WHERE device = devices.id) "
                    "FROM devices ORDER BY id"
                ).fetchall()
            )
            with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
                await opened.write(computer)
        return rows

    rows = asyncio.run(run())
    assert store.MIGRATIONS[:2] == (store.SCHEMA_1, store.SCHEMA_2)
    assert rows == [("laptop1", None, 0), ("ed1", None, 1)]
    assert _header(state / "store.v1.sqlite") == (store.APPLICATION_ID, 1, "ok")
    assert _header(path) == (store.APPLICATION_ID, VERSION, "ok")


def test_a_migration_that_fails_leaves_the_version_before(tmp_path) -> None:
    state = _state(tmp_path)
    path = state / "store.sqlite"
    asyncio.run(_opened(path))
    with pytest.raises(sqlite3.OperationalError, match="no such table"):
        asyncio.run(_opened(path, (*store.MIGRATIONS, LATER + "INSERT INTO nowhere VALUES (1);")))
    assert _header(path) == (store.APPLICATION_ID, VERSION, "ok")
    copy = sqlite3.connect(path)
    try:
        assert copy.execute("SELECT count(*) FROM sqlite_schema WHERE name = 'later'").fetchone()[0] == 0
    finally:
        copy.close()


def test_a_newer_file_is_refused_and_left_unchanged(tmp_path) -> None:
    """An older release never writes over a store a newer one migrated: it refuses it before any write."""
    state = _state(tmp_path)
    path = state / "store.sqlite"
    asyncio.run(_opened(path, (*store.MIGRATIONS, LATER)))
    before = _folder(path)
    with pytest.raises(store.Unusable, match=f"at version {VERSION + 1}, newer than this release's {VERSION}"):
        asyncio.run(_opened(path))
    assert _folder(path) == before


def _foreign_id(path: Path) -> None:
    made = sqlite3.connect(path, autocommit=True)
    made.execute("PRAGMA application_id = 1234")
    made.execute("CREATE TABLE theirs (a)")
    made.close()


def _foreign_schema(path: Path) -> None:
    made = sqlite3.connect(path, autocommit=True)
    made.execute("CREATE TABLE theirs (a)")
    made.close()


def _foreign_wal(path: Path) -> None:
    made = sqlite3.connect(path, autocommit=True)
    made.execute("PRAGMA journal_mode = WAL")
    made.execute("PRAGMA application_id = 1234")
    made.execute("CREATE TABLE theirs (a)")
    made.close()


def _no_sqlite(path: Path) -> None:
    path.write_bytes(b"not a database, " * 256)


def _left(path: Path, application: int, version: int, mode: str) -> None:
    """A file whose writer died: with a hot rollback journal beside it (its transaction's pages spilled into the file)
    or a WAL with frames never checkpointed, copied as they stood while that writer's connection was still open."""
    source = path.parent.parent / "source"
    source.mkdir()
    made = sqlite3.connect(source / path.name, autocommit=True)
    made.execute(f"PRAGMA journal_mode = {mode}")
    made.execute("PRAGMA wal_autocheckpoint = 0")
    made.execute(f"PRAGMA application_id = {application}")
    made.execute(f"PRAGMA user_version = {version}")
    made.execute("CREATE TABLE theirs (a TEXT)")
    if mode == "DELETE":
        made.execute("BEGIN")
        made.execute("INSERT INTO theirs VALUES (?)", ("x" * (8 << 20),))
    else:
        made.execute("INSERT INTO theirs VALUES ('committed')")
    for child in source.iterdir():
        (path.parent / child.name).write_bytes(child.read_bytes())
    if made.in_transaction:
        made.execute("ROLLBACK")
    made.close()
    left = {child.name for child in path.parent.iterdir()}
    assert ({f"{path.name}-journal"} if mode == "DELETE" else {f"{path.name}-wal", f"{path.name}-shm"}) <= left
    assert (path.parent / f"{path.name}-{'journal' if mode == 'DELETE' else 'wal'}").stat().st_size > 0


def _id_with_journal(path: Path) -> None:
    _left(path, 1234, 0, "DELETE")


def _id0_with_journal(path: Path) -> None:
    _left(path, 0, 0, "DELETE")


def _id_with_wal(path: Path) -> None:
    _left(path, 1234, 0, "WAL")


def _newer_with_journal(path: Path) -> None:
    _left(path, store.APPLICATION_ID, VERSION + 1, "DELETE")


def _newer_with_wal(path: Path) -> None:
    _left(path, store.APPLICATION_ID, VERSION + 1, "WAL")


def _zeros_with_journal(path: Path) -> None:
    path.write_bytes(bytes(4096))
    Path(f"{path}-journal").write_bytes(store.JOURNAL_MAGIC + bytes(8) + (5).to_bytes(4) + bytes(492))


def _zeros_with_another_journal(path: Path) -> None:
    path.write_bytes(bytes(4096))
    Path(f"{path}-journal").write_bytes(b"\x01" + bytes(511))


def _short(path: Path) -> None:
    path.write_bytes(b"SQLite format 3\x00")


@pytest.mark.parametrize(
    ("make", "said"),
    [
        (_foreign_id, "its application_id is 1234"),
        (_foreign_schema, "its application_id is 0"),
        (_foreign_wal, "keeps a write-ahead log"),
        (_no_sqlite, "is not an SQLite file"),
        (_short, "is not an SQLite file"),
        (_zeros_with_journal, "is not an SQLite file"),
        (_zeros_with_another_journal, "is not an SQLite file"),
        (_id0_with_journal, "its application_id is 0"),
        (_id_with_journal, "its application_id is 1234"),
        (_id_with_wal, "keeps a write-ahead log"),
        (_newer_with_journal, f"at version {VERSION + 1}, newer than this release's {VERSION}"),
        (_newer_with_wal, "keeps a write-ahead log"),
    ],
)
def test_a_file_of_another_program_s_is_refused_and_left_unchanged(tmp_path, make, said) -> None:
    """The application_id tells the service's file from any other SQLite file: an empty file is taken as new, and any
    other is refused from its header, read before SQLite opens it. Opened read-write, SQLite would first recover a file
    whose writer died, rolling a hot journal back into it or checkpointing a WAL's frames, and only then could a pragma
    refuse it; so the file, its journal, its WAL and its shared memory are each left byte for byte (review 333, H1)."""
    state = _state(tmp_path)
    path = state / "store.sqlite"
    make(path)
    before = _folder(path)
    with pytest.raises(store.Unusable, match=said):
        asyncio.run(_opened(path))
    assert _folder(path) == before


KILLED = """
import asyncio, os, signal, sys
sys.path.insert(0, sys.argv[2])
from claude_vm.control.service import store

def work(connection):
    connection.execute("UPDATE settings SET value = '2' WHERE name = 'kept'")
    connection.execute("INSERT INTO settings VALUES ('big', ?, 0)", ("x" * (8 << 20),))
    os.kill(os.getpid(), signal.SIGKILL)
    connection.execute("UPDATE settings SET value = '3' WHERE name = 'kept'")

async def main():
    opened = await store.Store.open(sys.argv[1])
    await opened.write(work)

asyncio.run(main())
"""


def test_a_kill_between_two_statements_of_a_transaction_leaves_the_earlier_state(tmp_path) -> None:
    """The process is killed after the transaction's first statements wrote pages of the file itself (its change is
    larger than SQLite's cache), so the file on disk holds half a transaction: the rollback journal left beside it is
    what the next open rolls back from, and the earlier state is what it finds."""
    state = _state(tmp_path)
    path = state / "store.sqlite"

    async def before() -> None:
        async with await store.Store.open(path) as opened:
            await opened.write(_put("kept", "1"))

    asyncio.run(before())
    committed = path.read_bytes()
    child = subprocess.run([sys.executable, "-I", "-c", KILLED, str(path), str(LIB)], capture_output=True, check=False)
    assert child.returncode == -9, child.stderr.decode()[-2000:]
    assert path.read_bytes() != committed
    assert (state / "store.sqlite-journal").stat().st_size > 0

    async def after() -> tuple[str | None, str | None]:
        async with await store.Store.open(path) as opened:
            return await opened.read(lambda c: (_setting(c, "kept"), _setting(c, "big")))

    assert asyncio.run(after()) == ("1", None)
    assert _header(path) == (store.APPLICATION_ID, VERSION, "ok")
    assert not (state / "store.sqlite-journal").exists()


def test_a_write_that_raises_leaves_nothing_and_a_read_writes_nothing(tmp_path) -> None:
    state = _state(tmp_path)
    path = state / "store.sqlite"

    def half(connection: sqlite3.Connection) -> None:
        _put("half", "1")(connection)
        raise RuntimeError("stopped")

    async def run() -> tuple[str | None, str | None, str | None]:
        async with await store.Store.open(path) as opened:
            with pytest.raises(RuntimeError, match="stopped"):
                await opened.write(half)
            with pytest.raises(sqlite3.OperationalError, match="readonly"):
                await opened.read(_put("read", "1"))
            await opened.write(_put("after", "1"))
            return await opened.read(lambda c: (_setting(c, "half"), _setting(c, "read"), _setting(c, "after")))

    assert asyncio.run(run()) == (None, None, "1")


def test_one_thread_owns_the_connection(tmp_path) -> None:
    """The loop never touches the connection: each call runs on the store's one thread, so its fsyncs never stall the
    loop and its calls are serial, and the connection refuses any other thread."""
    state = _state(tmp_path)

    async def run() -> tuple[int, int, sqlite3.Connection]:
        async with await store.Store.open(state / "store.sqlite") as opened:
            first = await opened.write(lambda c: threading.get_ident())
            second = await opened.read(lambda c: threading.get_ident())
            connection = await opened.read(lambda c: c)
            with pytest.raises(sqlite3.ProgrammingError, match="thread"):
                connection.execute("SELECT 1")
            return first, second, connection

    first, second, _ = asyncio.run(run())
    assert first == second != threading.get_ident()


def test_the_backup_of_a_store_under_write_passes_quick_check(tmp_path) -> None:
    """Writes and a backup asked for at once are served in the order made, on the one connection: the copy holds every
    write before it and none after, passes quick_check, and is the service's alone, mode 0600, no scratch file left."""
    state = _state(tmp_path)
    path = state / "store.sqlite"
    target = state / "store.backup.sqlite"

    async def run() -> int:
        async with await store.Store.open(path) as opened:
            writes = [opened.write(_put(f"n{number}", "x" * 4096)) for number in range(20)]
            await asyncio.gather(*writes[:12], opened.backup(target), *writes[12:])
            return await opened.read(lambda c: c.execute("SELECT count(*) FROM settings").fetchone()[0])

    assert asyncio.run(run()) == 20
    assert _header(target) == (store.APPLICATION_ID, VERSION, "ok")
    copy = sqlite3.connect(target)
    try:
        assert {row[0] for row in copy.execute("SELECT name FROM settings")} == {f"n{n}" for n in range(12)}
    finally:
        copy.close()
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert sorted(child.name for child in state.iterdir()) == ["store.backup.sqlite", "store.sqlite"]


def test_a_backup_is_synced_and_its_folder_after_the_rename(tmp_path, monkeypatch) -> None:
    state = _state(tmp_path)
    synced: list[tuple[bool, str]] = []
    fsync = os.fsync

    def recorded(handle: int) -> None:
        mode = os.fstat(handle).st_mode
        synced.append((stat.S_ISDIR(mode), "renamed" if (state / "copy.sqlite").exists() else "scratch"))
        fsync(handle)

    monkeypatch.setattr(os, "fsync", recorded)

    async def run() -> None:
        async with await store.Store.open(state / "store.sqlite") as opened:
            await opened.backup(state / "copy.sqlite")

    asyncio.run(run())
    assert synced == [(False, "scratch"), (True, "renamed")]


def _unreadable(monkeypatch: pytest.MonkeyPatch) -> None:
    copy = store._copy

    def broken(connection: sqlite3.Connection, scratch: str) -> None:
        copy(connection, scratch)
        with open(scratch, "r+b") as stream:
            stream.seek(4096)
            stream.write(b"\xff" * 4096)

    monkeypatch.setattr(store, "_copy", broken)


class _Reported(sqlite3.Connection):
    def execute(self, sql: str, *arguments: object) -> sqlite3.Cursor:
        if sql == "PRAGMA quick_check":
            return self.cursor().execute("SELECT 'row 1 missing from index i'")
        return super().execute(sql, *arguments)


def _reported(monkeypatch: pytest.MonkeyPatch) -> None:
    connect = sqlite3.connect

    def checked(*arguments: object, **options: object) -> sqlite3.Connection:
        if options.get("uri"):
            options["factory"] = _Reported
        return connect(*arguments, **options)  # type: ignore[arg-type]

    monkeypatch.setattr(sqlite3, "connect", checked)


@pytest.mark.parametrize(("damage", "said"), [(_unreadable, "SQLITE_CORRUPT"), (_reported, "row 1 missing")])
def test_a_copy_that_fails_its_check_leaves_the_last_backup(tmp_path, monkeypatch, damage, said) -> None:
    """quick_check says damage two ways: an error where it cannot read a page, and a row for each fault it finds where
    it can (review 333, M3); either keeps the last backup."""
    state = _state(tmp_path)
    path = state / "store.sqlite"
    target = state / "copy.sqlite"

    async def run() -> None:
        async with await store.Store.open(path) as opened:
            await opened.backup(target)
            last = target.read_bytes()
            damage(monkeypatch)
            with pytest.raises(store.Unusable, match=f"failed its check: {said}"):
                await opened.backup(target)
            assert target.read_bytes() == last

    asyncio.run(run())
    assert sorted(child.name for child in state.iterdir()) == ["copy.sqlite", "store.sqlite"]


def test_a_backup_before_a_migration_that_fails_stops_the_migration(tmp_path, monkeypatch) -> None:
    """No migration runs without its backup (review 333, L1)."""
    state = _state(tmp_path)
    path = state / "store.sqlite"
    asyncio.run(_opened(path))
    _unreadable(monkeypatch)
    with pytest.raises(store.Unusable, match="failed its check"):
        asyncio.run(_opened(path, (*store.MIGRATIONS, LATER)))
    assert _header(path) == (store.APPLICATION_ID, VERSION, "ok")
    assert [child.name for child in state.iterdir()] == ["store.sqlite"]


def test_a_backup_removes_the_scratch_copy_a_killed_backup_left(tmp_path) -> None:
    """A process killed between the copy and its rename leaves a full-size scratch file; the next backup to that
    target removes it, and nothing of another target's (review 333, L2)."""
    state = _state(tmp_path)
    (state / ".copy.sqlite.k1lled.tmp").write_bytes(b"x" * 4096)
    (state / ".copy.sqlite.k1lled.tmp-journal").write_bytes(b"x" * 512)
    (state / ".other.sqlite.k1lled.tmp").write_bytes(b"x")

    async def run() -> None:
        async with await store.Store.open(state / "store.sqlite") as opened:
            await opened.backup(state / "copy.sqlite")

    asyncio.run(run())
    left = sorted(child.name for child in state.iterdir())
    assert left == [".other.sqlite.k1lled.tmp", "copy.sqlite", "store.sqlite"]


def test_a_damaged_store_is_unusable(tmp_path) -> None:
    """A store whose schema SQLite cannot read is refused as the one kind of refusal the service's entry catches
    (review 333, L3)."""
    state = _state(tmp_path)
    path = state / "store.sqlite"
    asyncio.run(_opened(path))
    made = sqlite3.connect(path, autocommit=True)
    made.execute("PRAGMA writable_schema = ON")
    made.execute("UPDATE sqlite_schema SET sql = 'CREATE TABLE settings (' WHERE name = 'settings'")
    made.close()
    with pytest.raises(store.Unusable, match="is damaged: SQLITE_CORRUPT"):
        asyncio.run(_opened(path))


def test_a_store_whose_first_migration_was_killed_opens_from_its_journal(tmp_path, monkeypatch) -> None:
    """The file and its journal are taken as they stood in the middle of a new store's first migration, past SQLite's
    cache: the file's first page has not reached it, so it holds no header, and its journal says it was empty before;
    so it is taken as new, as an empty file is, and SQLite rolls the journal back before the migration runs again."""
    state = _state(tmp_path)
    work = tmp_path / "work"
    work.mkdir()
    connect = sqlite3.connect

    def snap() -> int:
        for child in work.iterdir():
            (state / child.name).write_bytes(child.read_bytes())
        return 0

    def snapped(*arguments: object, **options: object) -> sqlite3.Connection:
        made = connect(*arguments, **options)  # type: ignore[arg-type]
        made.create_function("snap", 0, snap)
        return made

    monkeypatch.setattr(sqlite3, "connect", snapped)
    killed = (
        "INSERT INTO settings VALUES ('big', replace(hex(zeroblob(4194304)), '0', 'x'), 0);"
        " SELECT snap(); SELECT * FROM nowhere;"
    )
    with pytest.raises(sqlite3.OperationalError, match="no such table: nowhere"):
        asyncio.run(_opened(work / "store.sqlite", (store.SCHEMA_1 + killed,)))
    monkeypatch.undo()
    assert not (state / "store.sqlite").read_bytes().startswith(store.MAGIC)
    assert (state / "store.sqlite-journal").stat().st_size > 0

    async def after() -> str | None:
        async with await store.Store.open(state / "store.sqlite") as opened:
            return await opened.read(lambda c: _setting(c, "big"))

    assert asyncio.run(after()) is None
    assert _header(state / "store.sqlite") == (store.APPLICATION_ID, VERSION, "ok")
    assert sorted(child.name for child in state.iterdir()) == ["store.sqlite"]


def test_a_cancelled_open_neither_holds_the_loop_nor_leaves_its_connection_open(tmp_path, monkeypatch) -> None:
    """A service stopped, or a wait_for given up, in the middle of an open (a long migration): the task ends at once,
    and the connection the open then makes is closed on the store's thread (review 333, M2)."""
    state = _state(tmp_path)
    gate, closed, finished, entered = threading.Event(), threading.Event(), threading.Event(), threading.Event()
    connect = sqlite3.connect

    class Recorded(sqlite3.Connection):
        def close(self) -> None:
            closed.set()
            super().close()

    monkeypatch.setattr(sqlite3, "connect", lambda *a, **o: connect(*a, factory=Recorded, **o))
    real = store._open

    def held(*arguments: object) -> sqlite3.Connection:
        entered.set()
        gate.wait(5)
        made = real(*arguments)  # type: ignore[arg-type]
        finished.set()
        return made

    monkeypatch.setattr(store, "_open", held)

    async def run() -> bool:
        task = asyncio.create_task(store.Store.open(state / "store.sqlite"))
        assert await asyncio.to_thread(entered.wait, 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return finished.is_set()

    assert asyncio.run(run()) is False
    gate.set()
    assert closed.wait(5)
    assert finished.is_set()


def test_a_cancelled_close_still_closes_the_connection(tmp_path, monkeypatch) -> None:
    """A close cancelled while a write ahead of it holds the store's thread stays queued, so the write ends and the
    connection is closed after it (review 334, L1)."""
    state = _state(tmp_path)
    gate, entered, closed = threading.Event(), threading.Event(), threading.Event()
    connect = sqlite3.connect

    class Recorded(sqlite3.Connection):
        def close(self) -> None:
            closed.set()
            super().close()

    monkeypatch.setattr(sqlite3, "connect", lambda *a, **o: connect(*a, factory=Recorded, **o))

    def held(connection: sqlite3.Connection) -> None:
        entered.set()
        gate.wait(5)
        _put("held", "1")(connection)

    async def run() -> None:
        opened = await store.Store.open(state / "store.sqlite")
        writing = asyncio.ensure_future(opened.write(held))
        assert await asyncio.to_thread(entered.wait, 5)
        closing = asyncio.ensure_future(opened.close())
        await asyncio.sleep(0)
        closing.cancel()
        with pytest.raises(asyncio.CancelledError):
            await closing
        gate.set()
        await writing

    asyncio.run(run())
    assert closed.wait(5)
    copy = connect(state / "store.sqlite")
    try:
        assert _setting(copy, "held") == "1"
    finally:
        copy.close()
