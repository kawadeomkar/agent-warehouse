"""The health record, one call that says what would otherwise be found too late: the release, the schema's and the
store's versions, SQLite's, uptime, the jobs by state and the oldest open one, the scheduler's held flag and last tick,
the last backup, the newest status read, the seal, free disk, the addresses sshd listens on, and a restart pending
(docs/architecture/engine.md §16.11)."""

from __future__ import annotations

import contextlib
import ipaddress
import os
import sqlite3
import sys
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.service import api, jobs
from claude_vm.control.service.attention import newest_read

if TYPE_CHECKING:
    from claude_vm.control.service.schedule import Scheduler, Sealed
    from claude_vm.control.service.store import Store

HEALTH: Final = "health"
SSH_PORT: Final = 22
TABLES: Final = ("/proc/net/tcp", "/proc/net/tcp6")
LISTEN: Final = "0A"
REBOOT_REQUIRED: Final = "/run/reboot-required"
TABLE_MOST: Final = 1 << 20
_IN_OPEN: Final = f"({', '.join('?' * len(jobs.OPEN))})"

Backup = Callable[[], Awaitable[Mapping[str, object] | None]]


def listening(tables: Sequence[str | Path] = TABLES, port: int = SSH_PORT) -> list[str]:
    """The addresses a socket listens on at port, by the kernel's tables of TCP sockets, each once and in order; a table
    that cannot be read, or a line out of its form, is passed over."""
    lines = [line for table in tables for line in _table(table).splitlines()[1:]]
    return list(dict.fromkeys(address for line in lines if (address := _listens(line, port)) is not None))


def _table(table: str | Path) -> bytes:
    try:
        with open(table, "rb") as handle:
            return handle.read(TABLE_MOST)
    except OSError:
        return b""


def _listens(line: bytes, port: int) -> str | None:
    fields = line.split()
    if len(fields) < 4 or fields[3].decode(errors="replace") != LISTEN:
        return None
    address, _, number = fields[1].decode(errors="replace").partition(":")
    try:
        if int(number, 16) != port or len(address) not in (8, 32):
            return None
        packed = bytes.fromhex(address)
    except ValueError:
        return None
    if sys.byteorder == "little":
        packed = b"".join(packed[at : at + 4][::-1] for at in range(0, len(packed), 4))
    return str(ipaddress.ip_address(packed))


def _free(folder: str | Path) -> int | None:
    try:
        said = os.statvfs(folder)
    except OSError:
        return None
    return said.f_bavail * said.f_frsize


class Health:
    """The record of the service whose store, scheduler and release are given; sealed is the seal's state, backup the
    last backup's record ({"at", "check"}, or None); the free disk is folder's, the addresses sshd's port's in tables,
    and a restart pending is reboot's existence; uptime is a monotonic clock read once at the start."""

    def __init__(
        self,
        store: Store,
        scheduler: Scheduler,
        sealed: Sealed,
        release: str,
        backup: Backup,
        *,
        folder: str | Path = names.SERVICE_STATE,
        tables: Sequence[str | Path] = TABLES,
        reboot: str | Path = REBOOT_REQUIRED,
        uptime: Callable[[], float] = time.monotonic,
    ) -> None:
        self.store = store
        self.scheduler = scheduler
        self.sealed = sealed
        self.release = release
        self.backup = backup
        self.folder = folder
        self.tables = tuple(tables)
        self.reboot = Path(reboot)
        self.uptime = uptime
        self.started = uptime()

    def operation(self) -> api.Operation:
        """health: the record."""
        return api.Operation(HEALTH, None, self._asked)

    async def record(self) -> dict[str, object]:
        """The record now; a part that cannot be read is null."""
        import asyncio

        version, states, oldest, newest = await self.store.read(_stored)
        sealed: bool | None = None
        with contextlib.suppress(Exception):
            sealed = bool(await self.sealed())
        return {
            "release": self.release,
            "schema": api.SCHEMA,
            "store": version,
            "sqlite": sqlite3.sqlite_version,
            "uptime": int(self.uptime() - self.started),
            "jobs": states,
            "oldest_open": oldest,
            "scheduler": {"held": self.scheduler.held, "ticked_at": self.scheduler.ticked_at},
            "backup": await self.backup(),
            "status_read": None if newest is None else newest[1],
            "sealed": sealed,
            "disk_free": await asyncio.to_thread(_free, self.folder),
            "listening": await asyncio.to_thread(listening, self.tables),
            "restart_pending": await asyncio.to_thread(self.reboot.exists),
        }

    async def _asked(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        return await self.record()


def _stored(
    connection: sqlite3.Connection,
) -> tuple[int, dict[str, int], dict[str, object] | None, tuple[str, int] | None]:
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    states = dict(connection.execute("SELECT state, count(*) FROM jobs GROUP BY state ORDER BY state").fetchall())
    row = connection.execute(
        f"SELECT id, kind, created_at FROM jobs WHERE state IN {_IN_OPEN} ORDER BY created_at, id LIMIT 1", jobs.OPEN
    ).fetchone()
    oldest = None if row is None else {"id": row[0], "kind": row[1], "since": row[2]}
    return version, states, oldest, newest_read(connection)
