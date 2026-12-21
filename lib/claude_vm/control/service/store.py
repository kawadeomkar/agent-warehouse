"""The service's store: one SQLite file on one connection that one worker thread owns, migrated by its user_version,
every write one transaction of its own, and a backup made by the connection's own copy and checked before it replaces
the last (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import functools
import os
import sqlite3
import tempfile
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Final

from claude_vm.control import names

PATH: Final = Path(names.SERVICE_STATE) / "store.sqlite"
APPLICATION_ID: Final = int.from_bytes(b"awsv", "big")
MINIMUM: Final = (3, 37, 0)
MAGIC: Final = b"SQLite format 3\x00"
JOURNAL_MAGIC: Final = bytes.fromhex("d9d505f920a163d7")
DAMAGED: Final = frozenset({"SQLITE_NOTADB", "SQLITE_CORRUPT"})
CONNECTION_PRAGMAS: Final = (("foreign_keys", "ON", 1), ("trusted_schema", "OFF", 0), ("synchronous", "EXTRA", 3))
JOURNAL: Final = ("journal_mode", "DELETE", "delete")

SCHEMA_1: Final = """
CREATE TABLE devices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('computer', 'agent', 'editor')),
    public_key TEXT,
    fingerprint TEXT UNIQUE,
    node TEXT,
    added_at INTEGER NOT NULL,
    revoked_at INTEGER,
    approve TEXT NOT NULL DEFAULT 'destructive_only' CHECK (approve IN ('destructive_only', 'every_change')),
    CHECK (approve = 'destructive_only' OR kind = 'agent'),
    CHECK ((public_key IS NULL) = (fingerprint IS NULL)),
    CHECK (public_key IS NOT NULL OR node IS NOT NULL),
    CHECK (node IS NULL OR kind = 'computer')
) STRICT;
CREATE UNIQUE INDEX devices_node ON devices (node) WHERE revoked_at IS NULL;
CREATE TABLE sessions (
    digest BLOB PRIMARY KEY,
    device INTEGER NOT NULL REFERENCES devices (id),
    node TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
) STRICT;
CREATE TABLE settings (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    changed_at INTEGER NOT NULL
) STRICT;
CREATE TABLE settings_handed (
    kind TEXT PRIMARY KEY,
    fleet TEXT NOT NULL,
    handed_at INTEGER NOT NULL
) STRICT;
CREATE TABLE passkeys (
    id BLOB PRIMARY KEY,
    device INTEGER NOT NULL REFERENCES devices (id),
    credential BLOB NOT NULL,
    counter INTEGER NOT NULL CHECK (counter >= 0),
    backup_eligible INTEGER NOT NULL CHECK (backup_eligible IN (0, 1)),
    backed_up INTEGER NOT NULL CHECK (backed_up IN (0, 1)),
    added_at INTEGER NOT NULL,
    revoked_at INTEGER
) STRICT;
CREATE TABLE enrolments (
    digest BLOB PRIMARY KEY,
    device INTEGER NOT NULL REFERENCES devices (id),
    code TEXT NOT NULL,
    attempts INTEGER NOT NULL CHECK (attempts >= 0),
    made_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    kind TEXT NOT NULL DEFAULT 'passkey' CHECK (kind IN ('passkey', 'phone', 'computer', 'agent', 'editor')),
    name TEXT,
    approve TEXT NOT NULL DEFAULT 'destructive_only' CHECK (approve IN ('destructive_only', 'every_change')),
    handle TEXT UNIQUE,
    CHECK (approve = 'destructive_only' OR kind = 'agent'),
    CHECK ((kind = 'passkey') = (name IS NULL)),
    CHECK ((kind IN ('phone', 'computer')) = (handle IS NOT NULL))
) STRICT;
CREATE TABLE approvals (
    id TEXT PRIMARY KEY,
    device INTEGER NOT NULL REFERENCES devices (id),
    role TEXT NOT NULL,
    request_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    digest BLOB NOT NULL,
    nonce BLOB NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('pending', 'approved', 'consumed')),
    expires_at INTEGER NOT NULL,
    consumed_at INTEGER,
    passkey BLOB REFERENCES passkeys (id)
) STRICT;
CREATE UNIQUE INDEX approvals_request ON approvals (device, request_id);
CREATE TABLE jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    state TEXT NOT NULL CHECK (
        state IN ('admitted', 'running', 'cancelling', 'succeeded', 'failed', 'cancelled', 'declined', 'lost')
    ),
    device INTEGER REFERENCES devices (id),
    request_id TEXT NOT NULL,
    arguments TEXT NOT NULL,
    approval TEXT REFERENCES approvals (id),
    creates TEXT,
    freed TEXT,
    created_at INTEGER NOT NULL,
    ended_at INTEGER
) STRICT;
CREATE TABLE job_locks (
    job TEXT NOT NULL REFERENCES jobs (id),
    resource TEXT NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN ('shared', 'exclusive')),
    PRIMARY KEY (job, resource)
) STRICT;
CREATE UNIQUE INDEX jobs_request ON jobs (coalesce(device, 0), request_id);
CREATE UNIQUE INDEX job_locks_exclusive ON job_locks (resource) WHERE mode = 'exclusive';
CREATE TABLE audit (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    at INTEGER NOT NULL,
    device INTEGER,
    account TEXT NOT NULL,
    operation TEXT NOT NULL,
    subject TEXT,
    job TEXT,
    approval TEXT,
    outcome TEXT NOT NULL,
    detail TEXT,
    prev_hash BLOB NOT NULL,
    hash BLOB NOT NULL
) STRICT;
CREATE TRIGGER audit_not_updated BEFORE UPDATE ON audit
BEGIN SELECT RAISE(ABORT, 'the audit trail is append-only'); END;
CREATE TABLE audit_folds (
    seq INTEGER PRIMARY KEY,
    hash BLOB NOT NULL,
    at INTEGER NOT NULL
) STRICT;
CREATE TABLE audit_sent (
    one INTEGER PRIMARY KEY CHECK (one = 1),
    seq INTEGER NOT NULL CHECK (seq >= 0)
) STRICT;
CREATE TABLE store_swept (
    one INTEGER PRIMARY KEY CHECK (one = 1),
    record TEXT NOT NULL
) STRICT;
CREATE TRIGGER audit_not_deleted BEFORE DELETE ON audit
WHEN OLD.seq > (SELECT coalesce(max(seq), 0) FROM audit_folds)
BEGIN SELECT RAISE(ABORT, 'the audit trail is append-only'); END;
CREATE TRIGGER audit_not_replaced BEFORE INSERT ON audit
WHEN EXISTS (SELECT 1 FROM audit WHERE seq = NEW.seq)
OR NEW.seq BETWEEN 1 AND (SELECT coalesce(max(seq), 0) FROM audit_folds)
BEGIN SELECT RAISE(ABORT, 'the audit trail is append-only'); END;
CREATE TRIGGER audit_folds_not_updated BEFORE UPDATE ON audit_folds
BEGIN SELECT RAISE(ABORT, 'the folds of the audit trail are append-only'); END;
CREATE TRIGGER audit_folds_not_deleted BEFORE DELETE ON audit_folds
BEGIN SELECT RAISE(ABORT, 'the folds of the audit trail are append-only'); END;
CREATE TRIGGER audit_folds_held BEFORE INSERT ON audit_folds
WHEN NEW.seq <= (SELECT coalesce(max(seq), 0) FROM audit_folds)
OR NOT EXISTS (SELECT 1 FROM audit WHERE seq = NEW.seq AND hash = NEW.hash)
OR NOT EXISTS (SELECT 1 FROM audit WHERE seq > NEW.seq)
OR NEW.seq > (SELECT coalesce(max(seq), 0) FROM audit_sent)
BEGIN SELECT RAISE(ABORT, 'a fold is of a row the trail holds and sent, past the last fold and before the last row');
END;
CREATE TABLE schedules (
    name TEXT PRIMARY KEY,
    operation TEXT NOT NULL,
    arguments TEXT NOT NULL,
    period INTEGER CHECK (period > 0),
    due_at INTEGER,
    job TEXT REFERENCES jobs (id),
    started_at INTEGER,
    ended_at INTEGER,
    outcome TEXT
) STRICT;
CREATE TABLE signins (
    id TEXT PRIMARY KEY,
    machine TEXT NOT NULL,
    identity TEXT NOT NULL,
    state TEXT NOT NULL CHECK (
        state IN ('starting', 'waiting', 'completing', 'signed_in', 'failed', 'expired', 'cancelled')
    ),
    job TEXT NOT NULL REFERENCES jobs (id),
    held TEXT NOT NULL,
    said TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER,
    ended_at INTEGER
) STRICT;
CREATE UNIQUE INDEX signins_open ON signins (identity) WHERE state IN ('starting', 'waiting', 'completing');
CREATE TABLE editor_machines (
    device INTEGER NOT NULL REFERENCES devices (id),
    machine TEXT NOT NULL,
    PRIMARY KEY (device, machine)
) STRICT;
CREATE TABLE attention_marks (
    kind TEXT NOT NULL,
    machine TEXT NOT NULL,
    dismissed_at INTEGER NOT NULL,
    PRIMARY KEY (kind, machine)
) STRICT;
CREATE TABLE push_subscriptions (
    device INTEGER PRIMARY KEY REFERENCES devices (id),
    endpoint TEXT NOT NULL,
    key BLOB NOT NULL CHECK (length(key) = 65),
    auth BLOB NOT NULL CHECK (length(auth) = 16),
    added_at INTEGER NOT NULL
) STRICT;
"""
SCHEMA_2: Final = """
ALTER TABLE devices ADD COLUMN enrolled_by INTEGER REFERENCES devices (id)
    CHECK (enrolled_by IS NULL OR kind IN ('agent', 'editor'));
"""
MIGRATIONS: Final = (SCHEMA_1, SCHEMA_2)


class Unusable(Exception):
    """A library, a file or a copy this code may not use as the service's store. A file of another program's or one
    newer than the code is refused from its header, before SQLite opens it, so it and its journal are left as they were.
    """


def check_version(version: tuple[int, int, int]) -> None:
    if version < MINIMUM:
        raise Unusable(
            f"SQLite {'.'.join(map(str, version))} is older than {'.'.join(map(str, MINIMUM))}, the first whose "
            "tables can be STRICT"
        )


class Store:
    """The open store. Every call runs on its one thread, in the order made; write is the one way to change it."""

    def __init__(self, path: Path, executor: ThreadPoolExecutor, connection: sqlite3.Connection) -> None:
        self.path = path
        self.sqlite_version = sqlite3.sqlite_version
        self._executor = executor
        self._connection = connection

    @classmethod
    async def open(cls, path: Path | str = PATH, migrations: Sequence[str] = MIGRATIONS) -> Store:
        """The store at path, migrated to the last of migrations, made 0600 where it does not exist; Unusable when
        the library is too old, or the file is damaged, no store of this service's, or newer than migrations. Where
        the open is cancelled, what it opened is closed on the store's thread, the loop never waiting for it."""
        import asyncio

        where = Path(path)
        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="store")
        opening = executor.submit(_open, where, tuple(migrations))
        try:
            connection = await asyncio.wrap_future(opening)
        except BaseException:
            executor.submit(_discard, opening)
            executor.shutdown(wait=False)
            raise
        return cls(where, executor, connection)

    async def write[T](self, work: Callable[[sqlite3.Connection], T]) -> T:
        """work's result, its statements committed together in one BEGIN IMMEDIATE, or none of them where it raises."""
        return await _on(self._executor, _transaction, self._connection, work)

    async def read[T](self, work: Callable[[sqlite3.Connection], T]) -> T:
        """work's result, read in one transaction in which any write is refused."""
        return await _on(self._executor, _read, self._connection, work)

    async def vacuum(self) -> None:
        """The file rebuilt by SQLite's VACUUM, outside any transaction, its free pages given back."""
        await _on(self._executor, _vacuum, self._connection)

    async def backup(self, target: Path | str) -> None:
        """target replaced by a copy of the store that passed quick_check, synced with its folder, after removing
        any scratch copy or its journal that a killed backup left beside it; Unusable, and target as it was, where
        the copy fails its check."""
        await _on(self._executor, _backup, self._connection, Path(target))

    async def close(self) -> None:
        """The connection closed on the store's thread after every call made before; a cancelled close still is."""
        import asyncio

        closing = self._executor.submit(self._connection.close)
        try:
            await asyncio.shield(asyncio.wrap_future(closing))
        finally:
            self._executor.shutdown(wait=False)

    async def __aenter__(self) -> Store:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()


async def _on[T](executor: ThreadPoolExecutor, function: Callable[..., T], *arguments: object) -> T:
    import asyncio

    return await asyncio.wrap_future(executor.submit(function, *arguments))


def _discard(opening: Future[sqlite3.Connection]) -> None:
    if not opening.cancelled() and opening.exception() is None:
        opening.result().close()


def _open(path: Path, migrations: tuple[str, ...]) -> sqlite3.Connection:
    check_version(sqlite3.sqlite_version_info)
    _header(path, len(migrations))
    connection = sqlite3.connect(path, autocommit=True)
    try:
        try:
            for pragma in CONNECTION_PRAGMAS:
                _pragma(connection, *pragma)
            version = _owned(connection, path, len(migrations))
        except sqlite3.DatabaseError as error:
            if error.sqlite_errorname in DAMAGED:
                raise Unusable(f"{path} is damaged: {error.sqlite_errorname}") from error
            raise
        _pragma(connection, *JOURNAL)
        _migrate(connection, path, migrations, version)
    except BaseException:
        connection.close()
        raise
    return connection


def _pragma(connection: sqlite3.Connection, name: str, value: str, taken: object) -> None:
    connection.execute(f"PRAGMA {name} = {value}")
    if connection.execute(f"PRAGMA {name}").fetchone()[0] != taken:
        raise Unusable(f"SQLite did not take PRAGMA {name} = {value}")


def _header(path: Path, known: int) -> None:
    handle = os.open(path, os.O_RDONLY | os.O_CREAT, 0o600)
    try:
        head = os.read(handle, 100)
    finally:
        os.close(handle)
    if not head or (not head.startswith(MAGIC) and _was_empty(path)):
        return
    if len(head) < 100 or not head.startswith(MAGIC):
        raise Unusable(f"{path} is not an SQLite file")
    if 2 in head[18:20]:
        raise Unusable(f"{path} is not the service's store: it keeps a write-ahead log")
    _refused(path, int.from_bytes(head[68:72]), int.from_bytes(head[60:64]), int.from_bytes(head[40:44]), known)


def _was_empty(path: Path) -> bool:
    try:
        handle = os.open(f"{path}-journal", os.O_RDONLY)
    except FileNotFoundError:
        return False
    try:
        head = os.read(handle, 20)
    finally:
        os.close(handle)
    return head.startswith(JOURNAL_MAGIC) and head[16:20] == bytes(4)


def _owned(connection: sqlite3.Connection, path: Path, known: int) -> int:
    application = connection.execute("PRAGMA application_id").fetchone()[0]
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    objects = connection.execute("SELECT count(*) FROM sqlite_schema").fetchone()[0]
    _refused(path, application, version, objects, known)
    return version


def _refused(path: Path, application: int, version: int, schema: int, known: int) -> None:
    if application != APPLICATION_ID and (application, version, schema) != (0, 0, 0):
        raise Unusable(f"{path} is not the service's store: its application_id is {application}")
    if version > known:
        raise Unusable(f"{path} is at version {version}, newer than this release's {known}")


def _migrate(connection: sqlite3.Connection, path: Path, migrations: tuple[str, ...], version: int) -> None:
    if 0 < version < len(migrations):
        _backup(connection, path.with_name(f"{path.stem}.v{version}{path.suffix}"))
    for number, script in enumerate(migrations[version:], start=version + 1):
        _transaction(connection, functools.partial(_step, script, number))


def _step(script: str, number: int, connection: sqlite3.Connection) -> None:
    connection.executescript(script)
    connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
    connection.execute(f"PRAGMA user_version = {number}")


def _transaction[T](connection: sqlite3.Connection, work: Callable[[sqlite3.Connection], T]) -> T:
    connection.execute("BEGIN IMMEDIATE")
    try:
        result = work(connection)
        connection.execute("COMMIT")
    except BaseException:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise
    return result


def _vacuum(connection: sqlite3.Connection) -> None:
    connection.execute("VACUUM")


def _read[T](connection: sqlite3.Connection, work: Callable[[sqlite3.Connection], T]) -> T:
    connection.execute("PRAGMA query_only = ON")
    try:
        connection.execute("BEGIN")
        try:
            return work(connection)
        finally:
            connection.execute("ROLLBACK")
    finally:
        connection.execute("PRAGMA query_only = OFF")


def _backup(connection: sqlite3.Connection, target: Path) -> None:
    for pattern in (f".{target.name}.*.tmp", f".{target.name}.*.tmp-journal"):
        for stale in target.parent.glob(pattern):
            stale.unlink(missing_ok=True)
    handle, scratch = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    os.close(handle)
    try:
        _copy(connection, scratch)
        _sync(scratch)
        _check(scratch)
        os.replace(scratch, target)
    except BaseException:
        Path(scratch).unlink(missing_ok=True)
        raise
    _sync(target.parent)


def _copy(connection: sqlite3.Connection, scratch: str) -> None:
    copy = sqlite3.connect(scratch, autocommit=True)
    try:
        connection.backup(copy)
    finally:
        copy.close()


def _sync(path: Path | str) -> None:
    handle = os.open(path, os.O_RDONLY)
    try:
        os.fsync(handle)
    finally:
        os.close(handle)


def _check(scratch: str) -> None:
    copy = sqlite3.connect(f"{Path(scratch).resolve().as_uri()}?mode=ro", uri=True, autocommit=True)
    try:
        found = copy.execute("PRAGMA quick_check").fetchall()
    except sqlite3.DatabaseError as error:
        raise Unusable(f"the store's copy failed its check: {error.sqlite_errorname}") from error
    finally:
        copy.close()
    if found != [("ok",)]:
        raise Unusable(f"the store's copy failed its check: {found[0][0]}")
