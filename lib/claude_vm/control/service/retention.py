"""The service store's retention (card L24c, §16.11): a sweep the scheduler runs each day, which keeps the store to a
size bounded by its ages, the audit trail folded and never cut."""

from __future__ import annotations

import functools
import json
import os
import re
import shutil
import sqlite3
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Final

from claude_vm.control.service import api, attention, audit, jobs, passkeys, saves, schedule, signins

if TYPE_CHECKING:
    from claude_vm.control.service.audit import Trail
    from claude_vm.control.service.schedule import Scheduler
    from claude_vm.control.service.store import Store

SWEEP: Final = "store.sweep"
ROW: Final = SWEEP
DAY: Final = 86400
PERIOD: Final = DAY
JOBS_KEPT: Final = 30 * DAY
AUDIT_KEPT: Final = 365 * DAY
JOBS_MOST: Final = 5000
FOLD_MOST: Final = 200_000
VACUUM_PART: Final = 4
JOB: Final = re.compile(r"[0-9a-f]{16}")
_ENDED: Final = f"({', '.join('?' * len(jobs.ENDED))})"
_OPEN: Final = f"({', '.join('?' * len(signins.OPEN))})"
_REVOKED: Final = "SELECT id FROM devices WHERE revoked_at IS NOT NULL"


def _now() -> int:
    return int(time.time())


class Retention:
    """The sweep of store's rows past their ages: ended jobs but of the kinds lasting() names (Jobs.lasting) and their
    folders under folder, sessions, links, approvals and revoked devices' rows, and the trail's rows folded; each sweep
    an audit row of trail's."""

    def __init__(
        self,
        store: Store,
        lasting: Callable[[], frozenset[str]],
        trail: Trail,
        folder: Path | str,
        clock: Callable[[], int] = _now,
    ) -> None:
        self.store = store
        self.lasting = lasting
        self.trail = trail
        self.folder = Path(folder)
        self.clock = clock

    def operation(self) -> api.Operation:
        """store.sweep, which the scheduler's row alone starts: the sweep, its counts answered."""
        return api.Operation(SWEEP, None, self._swept)

    async def record(self) -> dict[str, object] | None:
        """The last sweep's record as the store keeps it, for health: when, what it removed and folded, the newest
        fold's seq, the break the fold stopped at, the store's size after; None before one ran."""
        return await self.store.read(_recorded)

    async def sweep(self) -> dict[str, object]:
        """One sweep: each ended job past JOBS_KEPT that nothing reads again (sweepable) whose folder holds no save
        waiting removed with its folder, JOBS_MOST at most; the rows _cleared clears; the trail folded past AUDIT_KEPT;
        VACUUM where a VACUUM_PART of the file is free pages. Its record, kept in the store."""
        import asyncio

        now = self.clock()
        found = await self.store.read(functools.partial(sweepable, self.lasting(), now - JOBS_KEPT, JOBS_MOST))
        gone = await asyncio.to_thread(_unfoldered, self.folder, found)
        counts, folds = await self.store.write(functools.partial(self._cleared, gone, now))
        await self.trail.flush()
        free, pages, size = await self.store.read(_pages)
        vacuumed = free > 0 and free * VACUUM_PART >= pages
        if vacuumed:
            await self.store.vacuum()
            size = (await self.store.read(_pages))[2]
        record: dict[str, object] = {"at": now, **counts, **folds, "size": size, "vacuumed": vacuumed}
        await self.store.write(functools.partial(_kept, record))
        return record

    def _cleared(
        self, gone: Sequence[str], now: int, connection: sqlite3.Connection
    ) -> tuple[dict[str, int], dict[str, int | None]]:
        counts = cleared(gone, now, connection)
        held = attention.copied_from(connection)
        counts["folded"], stopped = audit.fold(connection, now - AUDIT_KEPT, now, FOLD_MOST, held)
        first = audit.anchor(connection)[1]
        folds = {"fold": first - 1 if first > 1 else None, "stopped": stopped}
        detail = ", ".join(f"{name} {count}" for name, count in counts.items())
        subject = None if folds["fold"] is None else f"fold {folds['fold']}"
        self.trail.job(connection, jobs.Act(None, None, SWEEP, None, audit.ADMITTED, subject=subject, detail=detail))
        return counts, folds

    async def _swept(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        return await self.sweep()


async def put(scheduler: Scheduler, now: int, period: int = PERIOD) -> bool:
    """The sweep's row, of no arguments, put through the scheduler's keep where it is missing or its period changed,
    due now; else left as it is: whether it was put."""
    return await scheduler.keep(ROW, SWEEP, {}, due_at=now, period=period)


def sweepable(lasting: frozenset[str], before: int, most: int, connection: sqlite3.Connection) -> list[str]:
    """The ended jobs, oldest first, most at most, that ended before before and that nothing reads again: none of
    lasting's kinds, which the cap reads; never the newest of its kind and state, nor of its scheduler's row and state;
    never one a row of the schedules, a lock or an open sign-in names."""
    rows = connection.execute(
        f"SELECT id, kind, state, request_id, coalesce(ended_at, created_at) FROM jobs WHERE state IN {_ENDED} "
        "ORDER BY coalesce(ended_at, created_at) DESC, id DESC",
        jobs.ENDED,
    ).fetchall()
    seen: set[tuple[str | None, str | None, str]] = set()
    kept = set(schedule.holding(connection))
    kept |= {job for (job,) in connection.execute("SELECT job FROM job_locks")}
    kept |= {job for (job,) in connection.execute(f"SELECT job FROM signins WHERE state IN {_OPEN}", signins.OPEN)}
    for job, kind, state, request, _ in rows:
        for key in ((kind, None, state), (None, schedule.row_of(request), state)):
            if key[:2] != (None, None) and key not in seen:
                seen.add(key)
                kept.add(job)
    found = [job for job, kind, _, _, at in reversed(rows) if at < before and kind not in lasting and job not in kept]
    return found[:most]


def _unfoldered(folder: Path, found: Sequence[str]) -> list[str]:
    """Of found, the jobs whose folder under folder is gone or now removed: never one whose name is no job's, that
    holds a save waiting, or that cannot be removed whole."""
    return [job for job in found if JOB.fullmatch(job) and _removed(folder / job)]


def _removed(place: Path) -> bool:
    try:
        held = os.listdir(place)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    if any(saves.SEALED.fullmatch(name) or saves.RECORD.fullmatch(name) for name in held):
        return False
    try:
        shutil.rmtree(place)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True


def cleared(gone: Sequence[str], now: int, connection: sqlite3.Connection) -> dict[str, int]:
    """In the transaction connection is in: gone's rows of the jobs, each still ended and named by no row of the
    schedules, with their ended sign-ins; approvals consumed past JOBS_KEPT no job names, and those expired; sessions
    expired; links spent or expired; and the sessions, pushes and editors' machines of revoked devices. How many of
    each."""
    held = schedule.holding(connection)
    ended = [(job, *jobs.ENDED) for job in gone if job not in held]
    connection.executemany(
        f"DELETE FROM signins WHERE job = ? AND state NOT IN {_OPEN}", [(job[0], *signins.OPEN) for job in ended]
    )
    removed = 0
    for given in ended:
        removed += connection.execute(
            f"DELETE FROM jobs WHERE id = ? AND state IN {_ENDED} AND NOT EXISTS "
            "(SELECT 1 FROM signins WHERE signins.job = jobs.id)",
            given,
        ).rowcount
    approvals = connection.execute(
        "DELETE FROM approvals WHERE (state = 'consumed' AND coalesce(consumed_at, expires_at) < ? "
        "AND id NOT IN (SELECT approval FROM jobs WHERE approval IS NOT NULL)) "
        "OR (state IN ('pending', 'approved') AND expires_at <= ?)",
        (now - JOBS_KEPT, now),
    ).rowcount
    expired = f"DELETE FROM sessions WHERE expires_at <= ? OR device IN ({_REVOKED})"
    sessions = connection.execute(expired, (now,)).rowcount
    links = connection.execute(
        "DELETE FROM enrolments WHERE (expires_at <= ? OR attempts >= ?) AND handle IS NULL", (now, passkeys.ATTEMPTS)
    ).rowcount
    devices = connection.execute(f"DELETE FROM push_subscriptions WHERE device IN ({_REVOKED})").rowcount
    devices += connection.execute(f"DELETE FROM editor_machines WHERE device IN ({_REVOKED})").rowcount
    return {"jobs": removed, "approvals": approvals, "sessions": sessions, "links": links, "devices": devices}


def _kept(record: Mapping[str, object], connection: sqlite3.Connection) -> None:
    connection.execute(
        "INSERT INTO store_swept (one, record) VALUES (1, ?) ON CONFLICT (one) DO UPDATE SET record = excluded.record",
        (json.dumps(record),),
    )


def _recorded(connection: sqlite3.Connection) -> dict[str, object] | None:
    found = connection.execute("SELECT record FROM store_swept").fetchone()
    return None if found is None else json.loads(found[0])


def _pages(connection: sqlite3.Connection) -> tuple[int, int, int]:
    free = int(connection.execute("PRAGMA freelist_count").fetchone()[0])
    pages = int(connection.execute("PRAGMA page_count").fetchone()[0])
    return free, pages, pages * int(connection.execute("PRAGMA page_size").fetchone()[0])
