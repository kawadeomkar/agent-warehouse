"""The retire's hold at the controller (card L25a, §16.11): retire.hold keeps the computer's device that asks as the
holder (jobs.HOLD) in the transaction that reads the jobs still open, from which every job's admission but an export's
is refused controller.held (jobs._admit); retire.drained reads the same and writes nothing. Each answers at once, never
waiting on a job: the jobs open, each with what it locks, and the digest of the key holder's store as an export would
carry it. Admitted to a computer's bridge alone (admission.py), no passkey asked: the retire is the person's own."""

from __future__ import annotations

import functools
import time
from collections.abc import Awaitable, Callable, Mapping
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from claude_vm.control.service import api, jobs
from claude_vm.control.service.audit import ADMITTED

if TYPE_CHECKING:
    import sqlite3

    from claude_vm.control.service.store import Store

HOLD: Final = "retire.hold"
DRAINED: Final = "retire.drained"
ELSEWHERE: Final = "retire.elsewhere"
UNHELD: Final = "retire.unheld"
UNDIGESTED: Final = "retire.undigested"
UNREAD: Final = "retire.unread"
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
    store: Store, act: Act, digest: Digest, clock: Callable[[], float] = time.time
) -> tuple[api.Operation, ...]:
    """retire.hold and retire.drained over store, each hold audited by act, the store's digest read by digest."""

    async def answered(held: Mapping[str, object], code: str) -> Mapping[str, object]:
        try:
            found = await digest()
        except Exception:
            raise api.Refused(code) from None
        return {**held, "digest": found}

    async def hold(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        held = await store.write(functools.partial(_hold, str(caller.device), int(clock())))
        if isinstance(held, str):
            raise api.Refused(ELSEWHERE, holder=held)
        await act(caller, HOLD, ADMITTED, "controller")
        return await answered(held, UNDIGESTED)

    async def drained(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        held = await store.read(_open)
        if held["holder"] is None:
            raise api.Refused(UNHELD)
        return await answered(held, UNREAD)

    return (api.Operation(HOLD, None, hold, HOLDING), api.Operation(DRAINED, None, drained, DRAINING))


def _hold(device: str, now: int, connection: sqlite3.Connection) -> Mapping[str, object] | str:
    holder = jobs.holder(connection)
    if holder is None:
        connection.execute("INSERT INTO settings (name, value, changed_at) VALUES (?, ?, ?)", (jobs.HOLD, device, now))
    elif holder != device:
        return holder
    return _open(connection)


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
