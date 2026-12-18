"""The health record, one call that says what would otherwise be found too late: the release, the schema's and the
store's versions, SQLite's, uptime, the jobs by state and the oldest open one, the scheduler's held flag and last tick,
the last backup, the newest status read, the seal and the key the machine slot rests on, free disk, the addresses sshd
listens on, a restart pending, and from the updater's report whether the firewall's table is loaded ("none" by
design), the product's units left to restart and whether an update was cut short (§16.11)."""

from __future__ import annotations

import functools
import ipaddress
import json
import os
import sqlite3
import sys
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.keys import slots
from claude_vm.control.service import api, jobs
from claude_vm.control.service.attention import newest_read

if TYPE_CHECKING:
    import asyncio

    from claude_vm.control.service.schedule import Scheduler, Sealed
    from claude_vm.control.service.store import Store

HEALTH: Final = "health"
SSH_PORT: Final = 22
TABLES: Final = ("/proc/net/tcp", "/proc/net/tcp6")
LISTEN: Final = "0A"
REBOOT_REQUIRED: Final = "/run/reboot-required"
NO_FIREWALL: Final = "none"
TABLE_MOST: Final = 1 << 20
REPORT: Final = b'{"request": "report"}\n'
REPORT_MOST: Final = 1 << 16
ASKED: Final = 30.0
REPORT_FOR: Final = 15.0
_IN_OPEN: Final = f"({', '.join('?' * len(jobs.OPEN))})"

Backup = Callable[[], Awaitable[Mapping[str, object] | None]]
Report = Callable[[], Awaitable[Mapping[str, object] | None]]


def listening(tables: Sequence[str | Path] = TABLES, port: int = SSH_PORT) -> list[str] | None:
    """The addresses a socket listens on at port, by the kernel's tables of TCP sockets, each once and in order; a table
    that cannot be read, or a line out of its form, is passed over, and None where no table can be read."""
    read = [said for table in tables if (said := _table(table)) is not None]
    lines = [line for said in read for line in said.splitlines()[1:]]
    found = list(dict.fromkeys(address for line in lines if (address := _listens(line, port)) is not None))
    return found if read else None


def _table(table: str | Path) -> bytes | None:
    try:
        with open(table, "rb") as handle:
            return handle.read(TABLE_MOST)
    except OSError:
        return None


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


async def reported(path: str | Path = names.UPDATER_SOCKET, seconds: float = ASKED) -> Mapping[str, object] | None:
    """The updater's report, asked on its socket at path within seconds; None where it answers no."""
    import asyncio

    reader, writer = await asyncio.wait_for(asyncio.open_unix_connection(str(path), limit=REPORT_MOST), seconds)
    try:
        writer.write(REPORT)
        await writer.drain()
        line = await asyncio.wait_for(reader.readline(), seconds)
    finally:
        writer.close()
    said = json.loads(line)
    return said if isinstance(said, dict) and said.get("ok") is True else None


def _free(folder: str | Path) -> int | None:
    try:
        said = os.statvfs(folder)
    except OSError:
        return None
    return said.f_bavail * said.f_frsize


class Cached:
    """report's answer, or None where it failed, kept for seconds by clock: the calls meanwhile answered from it, and
    one asked at a time, so that no number of health calls starts root's updater more than once in seconds
    (reviews 465 and 467)."""

    def __init__(self, report: Report, seconds: float, clock: Callable[[], float]) -> None:
        self.report = report
        self.seconds = seconds
        self.clock = clock
        self._said: Mapping[str, object] | None = None
        self._at: float | None = None
        self._lock: asyncio.Lock | None = None

    async def __call__(self) -> Mapping[str, object] | None:
        import asyncio

        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            if self._at is None or self.clock() - self._at >= self.seconds:
                self._said = await _part(self.report)
                self._at = self.clock()
            return self._said


class Health:
    """The record of the service whose store, scheduler and release are given; sealed is the seal's state, backup the
    last backup's record ({"at", "check"}, or None), swept the store's last sweep's (L24c); the machine slot's key is
    slot's record, the free disk folder's, the addresses sshd's port's in tables, a restart pending is reboot's
    existence, and report the updater's, asked once in report_for seconds by clock (Cached); uptime is a monotonic
    clock read once at the start."""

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
        report: Report = reported,
        slot: str | Path = names.SLOT_KEY,
        uptime: Callable[[], float] = time.monotonic,
        report_for: float = REPORT_FOR,
        clock: Callable[[], float] = time.monotonic,
        swept: Backup | None = None,
    ) -> None:
        self.store = store
        self.scheduler = scheduler
        self.sealed = sealed
        self.release = release
        self.backup = backup
        self.swept = swept
        self.folder = folder
        self.tables = tuple(tables)
        self.reboot = Path(reboot)
        self.report = Cached(report, report_for, clock)
        self.slot = slot
        self.uptime = uptime
        self.started = uptime()

    def operation(self) -> api.Operation:
        """health: the record; an agent's device, or one the store does not know, is not told the oldest open job,
        which may be another device's."""
        return api.Operation(HEALTH, None, self._asked)

    async def record(self) -> dict[str, object]:
        """The record now; a part that raises or cannot be read is null."""
        import asyncio

        stored = await _part(functools.partial(self.store.read, _stored))
        version, states, oldest, newest = stored or (None, None, None, None)
        sealed = await _part(self.sealed)
        report = await _part(self.report) or {}
        restart, firewall, pending = report.get("restart"), report.get("firewall"), report.get("pending")
        return {
            "release": self.release,
            "schema": api.SCHEMA,
            "store": version,
            "sqlite": sqlite3.sqlite_version,
            "uptime": int(self.uptime() - self.started),
            "jobs": states,
            "oldest_open": oldest,
            "scheduler": {"held": self.scheduler.held, "ticked_at": self.scheduler.ticked_at},
            "backup": await _part(self.backup),
            "swept": None if self.swept is None else await _part(self.swept),
            "status_read": None if newest is None else newest[1],
            "sealed": None if sealed is None else bool(sealed),
            "slot": await _part(functools.partial(asyncio.to_thread, slots.recorded, self.slot)),
            "disk_free": await _part(functools.partial(asyncio.to_thread, _free, self.folder)),
            "listening": await _part(functools.partial(asyncio.to_thread, listening, self.tables)),
            "restart_pending": await _part(functools.partial(asyncio.to_thread, self.reboot.exists)),
            "firewall": firewall if isinstance(firewall, bool) or firewall == NO_FIREWALL else None,
            "restart": restart if isinstance(restart, list) and all(isinstance(at, str) for at in restart) else None,
            "update_pending": pending if isinstance(pending, bool) else None,
        }

    async def _asked(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        said = await self.record()
        if caller.device is not None and await self.store.read(functools.partial(_agent, caller.device)):
            del said["oldest_open"]
        return said


async def _part[T](read: Callable[[], Awaitable[T]]) -> T | None:
    try:
        return await read()
    except Exception:
        return None


def _agent(device: str, connection: sqlite3.Connection) -> bool:
    row = connection.execute("SELECT kind = 'agent' FROM devices WHERE name = ?", (device,)).fetchone()
    return row is None or bool(row[0])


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
