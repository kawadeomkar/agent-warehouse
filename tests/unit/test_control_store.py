"""The service's store, lib/claude_vm/control/service/store.py (docs/architecture/engine.md §16.11).

One SQLite file in the service's state directory, on one connection that one worker thread owns, with a rollback
journal and synchronous=EXTRA: with one connection WAL would buy nothing and add two files that must travel with the
database. Every table is STRICT, which needs SQLite 3.37.0, so a library below that is refused at open. The file
carries the service's application_id and its schema's version in user_version: a file of another program's, or one
newer than the code, is refused and left as it was, so that an older release never writes over what a newer one made.
Each migration runs in a transaction of its own, after a backup of the file as it was. Every write is one transaction
of BEGIN IMMEDIATE, all of it or none; a backup is the connection's own copy, synced, checked by quick_check and only
then renamed over the last one, its folder synced after.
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
    "approvals",
    "jobs",
    "job_locks",
    "audit",
    "schedules",
    "attention_marks",
}
LATER = "CREATE TABLE later (id INTEGER PRIMARY KEY) STRICT;"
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
                await opened.write(lambda c: c.execute("INSERT INTO sessions VALUES (x'00', 7, 0, 0)"))
            return listed, pragmas

    listed, pragmas = asyncio.run(look())
    ours = {row[1]: row[5] for row in listed if row[2] == "table" and not row[1].startswith("sqlite_")}
    assert ours == dict.fromkeys(TABLES, 1)
    assert pragmas == (1, 0, "delete", 3)
    assert _header(path) == (store.APPLICATION_ID, len(store.MIGRATIONS), "ok")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert [child.name for child in state.iterdir()] == ["store.sqlite"]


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
    backup = state / "store.v1.sqlite"
    assert sorted(child.name for child in state.iterdir()) == ["store.sqlite", "store.v1.sqlite"]
    assert _header(backup) == (store.APPLICATION_ID, 1, "ok")
    assert _header(path) == (store.APPLICATION_ID, 2, "ok")
    copy = sqlite3.connect(backup)
    try:
        assert _setting(copy, "kept") == '"yes"'
        assert copy.execute("SELECT count(*) FROM sqlite_schema WHERE name = 'later'").fetchone()[0] == 0
    finally:
        copy.close()


def test_a_migration_that_fails_leaves_the_version_before(tmp_path) -> None:
    state = _state(tmp_path)
    path = state / "store.sqlite"
    asyncio.run(_opened(path))
    with pytest.raises(sqlite3.OperationalError, match="no such table"):
        asyncio.run(_opened(path, (*store.MIGRATIONS, LATER + "INSERT INTO nowhere VALUES (1);")))
    assert _header(path) == (store.APPLICATION_ID, 1, "ok")
    copy = sqlite3.connect(path)
    try:
        assert copy.execute("SELECT count(*) FROM sqlite_schema WHERE name = 'later'").fetchone()[0] == 0
    finally:
        copy.close()


def test_a_newer_file_is_refused_and_left_unchanged(tmp_path) -> None:
    state = _state(tmp_path)
    """An older release never writes over a store a newer one migrated: it refuses it before any write."""
    path = state / "store.sqlite"
    asyncio.run(_opened(path, (*store.MIGRATIONS, LATER)))
    before = _folder(path)
    with pytest.raises(store.Unusable, match="at version 2, newer than this release's 1"):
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


@pytest.mark.parametrize(
    ("make", "said"),
    [
        (_foreign_id, "its application_id is 1234"),
        (_foreign_schema, "its application_id is 0"),
        (_foreign_wal, "its application_id is 1234"),
        (_no_sqlite, "is not an SQLite file"),
    ],
)
def test_a_file_of_another_program_s_is_refused_and_left_unchanged(tmp_path, make, said) -> None:
    """The application_id tells the service's file from any other SQLite file: an empty file is taken as new, and any
    other is refused before a pragma that could write it (a WAL file's journal mode among them)."""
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
    assert _header(path) == (store.APPLICATION_ID, 1, "ok")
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
            writes = [opened.write(_put(f"n{number}", "x" * 4096)) for number in range(200)]
            await asyncio.gather(*writes[:120], opened.backup(target), *writes[120:])
            return await opened.read(lambda c: c.execute("SELECT count(*) FROM settings").fetchone()[0])

    assert asyncio.run(run()) == 200
    assert _header(target) == (store.APPLICATION_ID, 1, "ok")
    copy = sqlite3.connect(target)
    try:
        assert {row[0] for row in copy.execute("SELECT name FROM settings")} == {f"n{n}" for n in range(120)}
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


def test_a_copy_that_fails_its_check_leaves_the_last_backup(tmp_path, monkeypatch) -> None:
    state = _state(tmp_path)
    path = state / "store.sqlite"
    target = state / "copy.sqlite"
    copy = store._copy

    def broken(connection: sqlite3.Connection, scratch: str) -> None:
        copy(connection, scratch)
        with open(scratch, "r+b") as stream:
            stream.seek(4096)
            stream.write(b"\xff" * 4096)

    async def run() -> None:
        async with await store.Store.open(path) as opened:
            await opened.backup(target)
            last = target.read_bytes()
            monkeypatch.setattr(store, "_copy", broken)
            with pytest.raises(store.Unusable, match="failed its check"):
                await opened.backup(target)
            assert target.read_bytes() == last

    asyncio.run(run())
    assert sorted(child.name for child in state.iterdir()) == ["copy.sqlite", "store.sqlite"]
