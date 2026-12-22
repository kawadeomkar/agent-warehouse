"""The retire's hold at the controller (card L25a, §16.11): retire.hold keeps the asking computer's device as the
holder (jobs.HOLD) in the transaction that reads the open jobs and cancels the sign-ins waiting, then only an export and
the holder's hand-back and key job are admitted; retire.drained reads the same, writing nothing; each answers at once
with the jobs open and the hand-back's digest. retire.lift, an approved act, lifts the named holder's hold (card L62);
retire.told, the holder's, keeps the controller retired: no job admitted, no hold lifted (card L68b)."""

from __future__ import annotations

import functools
import re
import time
from collections.abc import Awaitable, Callable, Mapping
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.service import api, approvals, jobs
from claude_vm.control.service.audit import ADMITTED

if TYPE_CHECKING:
    import sqlite3

    from claude_vm.control.service.store import Store

HOLD: Final = "retire.hold"
DRAINED: Final = "retire.drained"
TOLD: Final = "retire.told"
LIFT: Final = "retire.lift"
HOLDER: Final = "holder"
DEVICE: Final = re.compile(r"[a-z0-9_]{1,40}")
ELSEWHERE: Final = "retire.elsewhere"
UNHELD: Final = "retire.unheld"
UNDIGESTED: Final = "retire.undigested"
UNREAD: Final = "retire.unread"
CANCELLED: Final = "cancelled"
_UNREAD: Final = "the key holder gave no digest of its store: the hold stands, and asked again it answers again"
HOLDING: Final = MappingProxyType(
    {
        ELSEWHERE: api.Error(api.LIVE, "another computer's retire holds the controller", ("holder",)),
        UNDIGESTED: api.Error(api.LIVE, _UNREAD),
    }
)
DRAINING: Final = MappingProxyType(
    {
        UNHELD: api.Error(api.LIVE, "no retire holds the controller: retire.hold holds it"),
        UNREAD: api.Error(api.LIVE, _UNREAD),
    }
)

Act = Callable[[api.Caller, str, str, str | None], Awaitable[None]]
Digest = Callable[[], Awaitable[str]]


def operations(
    store: Store, act: Act, digest: Digest, clock: Callable[[], float] = time.time, audit: jobs.Audit | None = None
) -> tuple[api.Operation, ...]:
    """retire.hold and retire.drained over store, each hold audited by act and each sign-in it cancels by audit, the
    hand-back's digest read by digest."""

    async def answered(held: Mapping[str, object], code: str) -> Mapping[str, object]:
        try:
            found = await digest()
        except Exception:
            raise api.Refused(code) from None
        return {**held, "digest": found}

    async def hold(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        held = await store.write(functools.partial(_hold, str(caller.device), int(clock()), audit))
        if isinstance(held, str):
            raise api.Refused(ELSEWHERE, holder=held)
        await act(caller, HOLD, ADMITTED, "controller")
        return await answered(held, UNDIGESTED)

    async def drained(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        held = await store.read(_open)
        if held["holder"] is None:
            raise api.Refused(UNHELD)
        if held["holder"] != caller.device:
            raise api.Refused(ELSEWHERE, holder=str(held["holder"]))
        return await answered(held, UNREAD)

    async def told(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        held = await store.write(functools.partial(_told, str(caller.device), int(clock())))
        if held is None:
            raise api.Refused(UNHELD)
        if held != caller.device:
            raise api.Refused(ELSEWHERE, holder=held)
        await act(caller, TOLD, ADMITTED, "controller")
        return {"retired": True}

    return (
        api.Operation(HOLD, None, hold, HOLDING),
        api.Operation(DRAINED, None, drained, DRAINING),
        api.Operation(TOLD, None, told),
    )


def lift(approving: approvals.Approvals, store: Store) -> api.Operation:
    """retire.lift, an approved act its asker's repeat runs (review 673's M4), needing no word of the holding
    computer's: the hold of the holder it names (review 681's L3) lifted, that holder answered, None where it holds
    none."""

    async def lifted(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        return {HOLDER: await store.write(functools.partial(lifted_hold, device=str(given[HOLDER])))}

    held = {HOLDER: api.Own("value", DEVICE.fullmatch, True)}
    return approving.act(LIFT, approvals.Act(_free, lifted, approvals.Reason.CONTROLLER, subject=HOLDER), held, {})


def lifted_hold(
    connection: sqlite3.Connection, device: str, audit: jobs.Audit | None = None, why: str | None = None
) -> str | None:
    """The hold lifted where device holds it, in connection's transaction, with audit's row of LIFT naming it and why
    where audit is given (a revoke's, review 681's L6): the holder it lifted, None where it holds none."""
    if jobs.holder(connection) != device or jobs.retired(connection):
        return None
    connection.execute("DELETE FROM settings WHERE name = ?", (jobs.HOLD,))
    if audit is not None:
        audit(connection, jobs.Act(None, None, LIFT, None, ADMITTED, subject=device, detail=why))
    return device


def _told(device: str, now: int, connection: sqlite3.Connection) -> str | None:
    """The controller kept as retired (jobs.RETIRED) where device holds it, in connection's transaction, once: the
    holder, None where none holds it."""
    holder = jobs.holder(connection)
    if holder == device:
        insert = "INSERT OR IGNORE INTO settings (name, value, changed_at) VALUES (?, ?, ?)"
        connection.execute(insert, (jobs.RETIRED, device, now))
    return holder


def _free(given: Mapping[str, object], connection: sqlite3.Connection) -> str | None:
    return None


def _hold(
    device: str, now: int, audit: jobs.Audit | None, connection: sqlite3.Connection
) -> Mapping[str, object] | str:
    holder = jobs.holder(connection)
    if holder is None:
        connection.execute("INSERT INTO settings (name, value, changed_at) VALUES (?, ?, ?)", (jobs.HOLD, device, now))
    elif holder != device:
        return holder
    return {**_open(connection), "cancelled": _cancelled(now, audit, connection)}


def _cancelled(now: int, audit: jobs.Audit | None, connection: sqlite3.Connection) -> list[str]:
    """Each sign-in waiting for a code, not expired and under no open job (a cancel's), cancelled, with audit's row
    naming its machine (review 681's L6): its machine, in the order they began (L25's step 2, review 673's L6)."""
    states = ", ".join("?" * len(jobs.OPEN))
    rows = connection.execute(
        "SELECT id, machine FROM signins WHERE state = 'waiting' AND (expires_at IS NULL OR expires_at > ?)"
        f" AND job NOT IN (SELECT id FROM jobs WHERE state IN ({states})) ORDER BY created_at, id",
        (now, *jobs.OPEN),
    ).fetchall()
    ending = "UPDATE signins SET state = 'cancelled', ended_at = ? WHERE id = ?"
    connection.executemany(ending, [(now, attempt) for attempt, _ in rows])
    if audit is not None:
        for _, machine in rows:
            ended = jobs.Act(None, None, names.CANCEL_SIGNIN, None, CANCELLED, subject=str(machine), detail=HOLD)
            audit(connection, ended)
    return [str(machine) for _, machine in rows]


def _open(connection: sqlite3.Connection) -> dict[str, object]:
    states = f"({', '.join('?' * len(jobs.OPEN))})"
    rows = connection.execute(
        f"SELECT id, kind, state FROM jobs WHERE state IN {states} ORDER BY created_at, id", jobs.OPEN
    ).fetchall()
    held = connection.execute("SELECT changed_at FROM settings WHERE name = ?", (jobs.HOLD,)).fetchone()
    open_jobs = [
        {
            "id": job,
            "kind": kind,
            "state": state,
            "holds": [
                resource
                for (resource,) in connection.execute(
                    "SELECT resource FROM job_locks WHERE job = ? ORDER BY resource", (job,)
                )
            ],
        }
        for job, kind, state in rows
    ]
    return {"holder": jobs.holder(connection), "held_at": None if held is None else held[0], "jobs": open_jobs}
