"""The scheduler: what is due is a row of the store's schedules, and a tick each minute starts each due row as the
operation it names, through the one dispatch as the service's own request, and records it; the tick is held while the
store is sealed, a row whose job is still open is not started again, and scheduler.kick wakes it at once
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import contextlib
import functools
import json
import re
import sqlite3
import time
from collections.abc import Awaitable, Callable, Collection, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from claude_vm.control.names import Role
from claude_vm.control.service import api, jobs

if TYPE_CHECKING:
    import asyncio

    from claude_vm.control.service.store import Store

KICK: Final = "scheduler.kick"
STEP: Final = 60.0
DEADLINE: Final = 60.0
YEAR: Final = 365 * 86400
LATEST: Final = (1 << 63) - 1
REQUEST: Final = "schedule."
SUCCEEDED: Final = "succeeded"
_NAME: Final = re.compile(r"[a-z][a-z0-9_.-]{0,31}")
_IN_OPEN: Final = f"({', '.join('?' * len(jobs.OPEN))})"
_SETTLED: Final = (
    "UPDATE schedules SET ended_at = (SELECT ended_at FROM jobs WHERE jobs.id = schedules.job), "
    "outcome = (SELECT state FROM jobs WHERE jobs.id = schedules.job) "
    "WHERE job IS NOT NULL AND outcome IS NULL "
    f"AND (SELECT state FROM jobs WHERE jobs.id = schedules.job) NOT IN {_IN_OPEN}"
)
_DUE: Final = (
    "SELECT s.name, s.operation, s.arguments, s.due_at, s.period "
    "FROM schedules AS s LEFT JOIN jobs AS j ON j.id = s.job "
    "WHERE s.due_at IS NOT NULL AND (s.due_at <= ? OR s.period IS NOT NULL AND s.due_at > ? + s.period) "
    f"AND (j.state IS NULL OR j.state NOT IN {_IN_OPEN}) "
    "ORDER BY s.due_at, s.name"
)
_MADE: Final = "SELECT id FROM jobs WHERE coalesce(device, 0) = 0 AND request_id = ?"
_CUT: Final = (
    "SELECT s.name, j.id, j.created_at FROM schedules AS s "
    "JOIN jobs AS j ON coalesce(j.device, 0) = 0 AND j.request_id = ? || s.name || ':' || s.due_at "
    "WHERE j.state = 'admitted'"
)

Sealed = Callable[[], Awaitable[bool]]


@dataclass(frozen=True)
class Due:
    """A row due: its name, the operation it names with its arguments, when it was due, and its period, if any."""

    name: str
    operation: str
    arguments: Mapping[str, object]
    due_at: int
    period: int | None


def _now() -> int:
    return int(time.time())


def request_id(name: str, due_at: int) -> str:
    """The request_id a row's start sends for the time it was due, schedule.<name>:<due_at>: a start made again after a
    tick that failed sends the same, and is answered with the job the first one made."""
    return f"{REQUEST}{name}:{due_at}"


def row_of(request: str) -> str | None:
    """The row whose start sent request, a request_id of the service's own; None for one no row sent."""
    name, colon, due_at = request.removeprefix(REQUEST).rpartition(":")
    return name if request.startswith(REQUEST) and colon and _NAME.fullmatch(name) and due_at.isdigit() else None


def named(connection: sqlite3.Connection) -> frozenset[str]:
    """The names of the rows the schedules hold now."""
    return frozenset(name for (name,) in connection.execute("SELECT name FROM schedules"))


def holding(connection: sqlite3.Connection) -> frozenset[str]:
    """The jobs the rows name as their last start's, which the store keeps while a row names them (card L24c)."""
    return frozenset(job for (job,) in connection.execute("SELECT job FROM schedules WHERE job IS NOT NULL"))


def due_at(name: str, connection: sqlite3.Connection) -> int | None:
    """When the row name is next due, None where the schedules hold none or it is due at no time."""
    found = connection.execute("SELECT due_at FROM schedules WHERE name = ?", (name,)).fetchone()
    return None if found is None or found[0] is None else int(found[0])


def next_due(due_at: int, period: int | None, now: int) -> int | None:
    """When a row started at now is due again: due_at and a whole number of periods, the first past now, so a row
    overdue by many periods runs once; None for a row of no period."""
    return None if period is None else due_at + period * ((now - due_at) // period + 1)


class Scheduler:
    """The rows of store's schedules, each started when due through the dispatch of the API a tick is given; sealed
    says whether the store is sealed, which holds the tick (a sealed that raises holds it too); step is how long the
    loop waits between ticks unless kicked, deadline how long one start may take; fault is given each exception a tick
    goes on past, with the row's name or "", and one fault raises is passed over."""

    def __init__(
        self,
        store: Store,
        sealed: Sealed,
        clock: Callable[[], int] = _now,
        step: float = STEP,
        fault: Callable[[str, BaseException], None] | None = None,
        deadline: float = DEADLINE,
    ) -> None:
        import asyncio

        self.store = store
        self.sealed = sealed
        self.clock = clock
        self.step = step
        self.fault = fault
        self.deadline = deadline
        self.held = True
        self.ticked_at: int | None = None
        self._lock = asyncio.Lock()
        self._woken = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def operation(self) -> api.Operation:
        """scheduler.kick: the loop woken to tick at once; it answers whether the tick is held and when it last ran."""
        return api.Operation(KICK, None, self._kick)

    async def put(
        self,
        name: str,
        operation: str,
        arguments: Mapping[str, object] | None = None,
        *,
        due_at: int,
        period: int | None = None,
    ) -> None:
        """The row name made, or made again: operation, a method of the API's but the kick, started with arguments once
        due_at comes, and each period after where one is given; it waits for a tick that runs. ValueError for a name or
        an operation out of its form, a due time SQLite cannot hold, a period past a year, or arguments JSON cannot
        hold."""
        said = _checked(name, operation, arguments, due_at, period)
        async with self._lock:
            await self.store.write(functools.partial(_put, name, operation, said, due_at, period))

    async def keep(
        self,
        name: str,
        operation: str,
        arguments: Mapping[str, object] | None = None,
        *,
        due_at: int,
        period: int | None = None,
    ) -> bool:
        """The row put as put puts it, and the loop woken, where the schedules hold none of its name, or one of another
        operation, arguments or period; else left as it is, its due time kept, since a put makes it due again: whether
        it was put. ValueError as put's. Never called from an operation a tick starts: it waits for the lock that tick
        holds (§16.11)."""
        said = _checked(name, operation, arguments, due_at, period)
        async with self._lock:
            put = await self.store.write(functools.partial(_kept, name, operation, said, due_at, period))
        if put:
            self._woken.set()
        return put

    async def due(self, name: str, at: int, *, idle: bool = False) -> bool:
        """The row name, where the schedules hold it due after at, and where idle also its last start's job is not
        open, made due at at, its operation, arguments and period kept, and the loop woken: whether it was; a row
        missing is never made. ValueError for a name or a time out of put's form."""
        if not _NAME.fullmatch(name) or not 0 <= at <= LATEST:
            raise ValueError(f"no row of the schedules due at a time SQLite holds: {name!r} at {at!r}")
        async with self._lock:
            moved = await self.store.write(functools.partial(_hastened, name, at, idle))
        if moved:
            self._woken.set()
        return moved

    async def remake(self) -> list[str]:
        """Each row whose due start the service's last run left part way, its job admitted and never said to run, given
        that job as its last start's and made due anew by the clock, so that a tick starts it again once that job has
        closed and is not answered with it: the names. Called before the jobs' recover, which says each to run."""
        async with self._lock:
            return await self.store.write(functools.partial(_remade, self.clock()))

    async def drop(self, prefix: str, kept: Collection[str]) -> list[str]:
        """Each row whose name starts with prefix and is none of kept deleted: the names deleted, in order. ValueError
        for a prefix that is not a row's name up to a dot, which would reach another kind's rows, or a str for kept."""
        if not prefix.endswith("."):
            raise ValueError(f"a prefix is a row's name up to a dot, which reaches no other kind's rows: {prefix!r}")
        if isinstance(kept, str):
            raise ValueError(f"kept is a collection of the rows' names, never one name: {kept!r}")
        async with self._lock:
            return await self.store.write(functools.partial(_dropped, prefix, frozenset(kept)))

    async def remove(self, name: str) -> bool:
        """The row name deleted: whether the schedules held it."""
        async with self._lock:
            return await self.store.write(functools.partial(_removed, name))

    async def tick(self, served: api.Api) -> list[str]:
        """One pass over served's operations: the ends of the jobs the rows started recorded; then, unless a retire
        holds the controller (jobs.holder), each row due but one whose job is open started and recorded, the seal read
        before each and the rest held once sealed. A start that raises or passes the deadline goes to fault, its row
        left due, as does one refused api.BUSY with no job made; one answered with another error is recorded with the
        job the service's request_id made, or else with its code. The names started."""
        async with self._lock:
            now = self.clock()
            self.held = await self._sealed()
            await self.store.write(_settled)
            self.ticked_at = now
            if self.held or await self.store.read(jobs.holder) is not None:
                return []
            return await self._rows(served, now)

    def start(self, served: api.Api) -> None:
        """The loop started over served's operations: a tick at once, then one each step, or at once when kicked."""
        import asyncio

        if self._task is None:
            self._task = asyncio.create_task(self._run(served))

    async def aclose(self) -> None:
        """The loop ended; the rows stay as they are, for the next start."""
        import asyncio

        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    async def _kick(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        self._woken.set()
        return {"held": self.held, "ticked_at": self.ticked_at}

    async def _sealed(self) -> bool:
        try:
            return bool(await self.sealed())
        except Exception as error:
            self._said("", error)
            return True

    async def _rows(self, served: api.Api, now: int) -> list[str]:
        started: list[str] = []
        for row in await self.store.read(functools.partial(_due, now)):
            if await self._sealed():
                self.held = True
                break
            try:
                if not await self._start(served, row, now):
                    continue
            except Exception as error:
                self._said(row.name, error)
                continue
            started.append(row.name)
        return started

    async def _start(self, served: api.Api, row: Due, now: int) -> bool:
        import asyncio

        operation = served.operations.get(row.operation)
        params = dict(row.arguments)
        if operation is not None and jobs.REQUEST_ID in operation.own:
            params[jobs.REQUEST_ID] = request_id(row.name, row.due_at)
        caller = api.Caller(frozenset({row.operation}), role=Role.SERVICE)
        async with asyncio.timeout(self.deadline):
            reply = await served.dispatch(api.Request(row.operation, params), caller)
        return await self.store.write(functools.partial(_started, row, reply, now))

    async def _run(self, served: api.Api) -> None:
        while True:
            await self._once(served)
            await self._wait()

    async def _once(self, served: api.Api) -> None:
        try:
            await self.tick(served)
        except Exception as error:
            self._said("", error)

    async def _wait(self) -> None:
        import asyncio

        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._woken.wait(), self.step)
        self._woken.clear()

    def _said(self, name: str, error: BaseException) -> None:
        if self.fault is not None:
            with contextlib.suppress(Exception):
                self.fault(name, error)


def _checked(name: str, operation: str, arguments: Mapping[str, object] | None, due_at: int, period: int | None) -> str:
    if not _NAME.fullmatch(name) or not api._METHOD.fullmatch(operation) or operation == KICK:
        raise ValueError(f"no row of the schedules: {name!r} for {operation!r}")
    if period is not None and not 0 < period <= YEAR:
        raise ValueError(f"a period is a positive number of seconds, a year at most: {period!r}")
    if not 0 <= due_at <= LATEST:
        raise ValueError(f"a due time is a number of seconds SQLite holds: {due_at!r}")
    try:
        return json.dumps(dict(arguments or {}), sort_keys=True, separators=(",", ":"), allow_nan=False)
    except TypeError as error:
        raise ValueError(f"arguments JSON cannot hold: {error}") from error


def _kept(
    name: str, operation: str, arguments: str, due_at: int, period: int | None, connection: sqlite3.Connection
) -> bool:
    found = connection.execute("SELECT operation, arguments, period FROM schedules WHERE name = ?", (name,)).fetchone()
    if found == (operation, arguments, period):
        return False
    _put(name, operation, arguments, due_at, period, connection)
    return True


def _hastened(name: str, at: int, idle: bool, connection: sqlite3.Connection) -> bool:
    query = "UPDATE schedules SET due_at = ? WHERE name = ? AND due_at > ?"
    if not idle:
        return connection.execute(query, (at, name, at)).rowcount == 1
    query += f" AND (job IS NULL OR job NOT IN (SELECT id FROM jobs WHERE state IN {_IN_OPEN}))"
    return connection.execute(query, (at, name, at, *jobs.OPEN)).rowcount == 1


def _remade(now: int, connection: sqlite3.Connection) -> list[str]:
    cut = connection.execute(_CUT, (REQUEST,)).fetchall()
    for name, job, began in cut:
        at = now
        while connection.execute(_MADE, (request_id(name, at),)).fetchone() is not None:
            at -= 1
        connection.execute(
            "UPDATE schedules SET job = ?, started_at = ?, ended_at = NULL, outcome = NULL, due_at = ? WHERE name = ?",
            (job, began, at, name),
        )
    return [name for name, _, _ in cut]


def _dropped(prefix: str, kept: frozenset[str], connection: sqlite3.Connection) -> list[str]:
    gone = sorted(name for name in named(connection) if name.startswith(prefix) and name not in kept)
    connection.executemany("DELETE FROM schedules WHERE name = ?", [(name,) for name in gone])
    return gone


def _removed(name: str, connection: sqlite3.Connection) -> bool:
    return connection.execute("DELETE FROM schedules WHERE name = ?", (name,)).rowcount > 0


def _put(
    name: str, operation: str, arguments: str, due_at: int, period: int | None, connection: sqlite3.Connection
) -> None:
    connection.execute(
        "INSERT INTO schedules (name, operation, arguments, period, due_at) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT (name) DO UPDATE SET operation = excluded.operation, arguments = excluded.arguments, "
        "period = excluded.period, due_at = excluded.due_at",
        (name, operation, arguments, period, due_at),
    )


def _settled(connection: sqlite3.Connection) -> None:
    connection.execute(_SETTLED, jobs.OPEN)


def _due(now: int, connection: sqlite3.Connection) -> list[Due]:
    rows = connection.execute(_DUE, (now, now, *jobs.OPEN)).fetchall()
    return [Due(name, operation, json.loads(said), due_at, period) for name, operation, said, due_at, period in rows]


def _started(row: Due, reply: Mapping[str, object], now: int, connection: sqlite3.Connection) -> bool:
    job, ended, outcome = None, now, SUCCEEDED
    made, error = connection.execute(_MADE, (request_id(row.name, row.due_at),)).fetchone(), reply.get("error")
    if made is not None:
        job, ended, outcome = made[0], None, None
    elif isinstance(error, dict):
        data = error.get("data")
        outcome = str(data.get("code")) if isinstance(data, dict) else "internal"
        if outcome in (api.BUSY, api.HELD, api.REKEYING):
            return False
    connection.execute(
        "UPDATE schedules SET job = ?, started_at = ?, ended_at = ?, outcome = ?, due_at = ? "
        "WHERE name = ? AND due_at = ?",
        (job, now, ended, outcome, next_due(row.due_at, row.period, now), row.name, row.due_at),
    )
    _settled(connection)
    return True
