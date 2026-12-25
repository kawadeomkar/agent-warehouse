"""The retire's hold at the controller (§16.11): retire.hold keeps the asking computer as the holder (jobs.HOLD) in the
transaction that reads the open jobs and cancels the sign-ins waiting; retire.drained reads the same; retire.lift, an
approved act, lifts a hold (card L62); retire.told keeps the controller retired (card L68b). A hand-back's release owes
a re-key (rule 5, card L74): retire.given_up, a revoke or a rebuild while it stands hold the controller for it
(jobs.REKEY), and store.rekey, an approved act, lets a computer's bridge re-key the key holder's store once."""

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

    from claude_vm.control.service.holder import Owed
    from claude_vm.control.service.saves import Saves
    from claude_vm.control.service.store import Store

HOLD: Final = "retire.hold"
DRAINED: Final = "retire.drained"
TOLD: Final = "retire.told"
LIFT: Final = "retire.lift"
GIVEN_UP: Final = "retire.given_up"
REKEY: Final = "store.rekey"
OWED: Final = "rekey"
UNTOLD: Final = "rekey.untold"
FINISHED: Final = "retire.finished"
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
GIVING_UP: Final = MappingProxyType(
    {FINISHED: api.Error(api.LIVE, "the controller was told it is retired: its retire is finished, not given up")}
)
REKEYED: Final = MappingProxyType(
    {UNTOLD: api.Error(api.LIVE, "the key holder was not told of the re-key's approval: nothing was re-keyed")}
)
DRAINING: Final = MappingProxyType(
    {
        UNHELD: api.Error(api.LIVE, "no retire holds the controller: retire.hold holds it"),
        UNREAD: api.Error(api.LIVE, _UNREAD),
    }
)

Act = Callable[[api.Caller, str, str, str | None], Awaitable[None]]
Digest = Callable[[], Awaitable[str]]
Reads = Callable[[], Awaitable["Owed"]]
Approved = Callable[[str], Awaitable[None]]


async def _handed_back(saves: Saves | None) -> list[str]:
    """Each hand-back save waiting in saves removed, a retire given up collecting none: their names."""
    import asyncio

    from claude_vm.control.service import saves as kinds

    if saves is None:
        return []
    waiting = await saves.waiting()
    handed = [str(each["save"]) for each in waiting if each.get(kinds.KIND) == kinds.HANDBACK]
    for save in handed:
        await asyncio.to_thread(saves.removed, save)
    return handed


def owing(found: Owed | None, release: tuple[str, str | None] | None) -> bool:
    """Whether the re-key a hand-back's release owes stands (§16.11's rule 5): the key holder says its store's identity
    was released, or the service's own record of a release names that identity or none yet; where the key holder was
    not read or names no identity, wherever a release is recorded."""
    if found is None or found.identity is None:
        return release is not None or (found is not None and found.rekey)
    if found.rekey:
        return True
    return release is not None and release[1] in (None, found.identity)


async def _owed(owed: Reads | None) -> Owed | None:
    if owed is None:
        return None
    try:
        return await owed()
    except Exception:
        return None


def _named(
    device: str | None, found: Owed | None, now: int, connection: sqlite3.Connection
) -> tuple[str, str | None] | None:
    """The release recorded, named by the identity the key holder holds where it names none yet, or recorded for
    device where only the key holder says it released (jobs.released): the release, None where none stands."""
    release = jobs.release(connection)
    if found is None or found.identity is None:
        return release
    if (release is None and found.rekey) or (release is not None and release[1] is None):
        jobs.released(connection, device if release is None else release[0], now, found.identity)
        return jobs.release(connection)
    return release


def held_for_rekey(connection: sqlite3.Connection, device: str, now: int, identity: str | None = None) -> None:
    """The controller held for the re-key (jobs.REKEY) in connection's transaction, by device's word, its hold kept
    for device where none stands and a release to device of identity recorded where none is, so no job but an export
    starts and no secret is taken until a re-key (§16.11's rule 5)."""
    upsert = (
        "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, ?)"
        " ON CONFLICT (name) DO UPDATE SET value = excluded.value, changed_at = excluded.changed_at"
    )
    connection.execute(upsert, (jobs.REKEY, device, now))
    if jobs.release(connection) is None:
        jobs.released(connection, device, now, identity)
    if jobs.holder(connection) is None:
        connection.execute("INSERT INTO settings (name, value, changed_at) VALUES (?, ?, ?)", (jobs.HOLD, device, now))


def _unowed(connection: sqlite3.Connection, device: str | None) -> None:
    """The re-key's hold and the release's record taken out, and device's hold where it holds: the store re-keyed or
    nothing released."""
    connection.execute("DELETE FROM settings WHERE name IN (?, ?)", (jobs.REKEY, jobs.RELEASED))
    if device is not None and jobs.holder(connection) == device:
        connection.execute("DELETE FROM settings WHERE name = ?", (jobs.HOLD,))


def operations(
    store: Store,
    act: Act,
    digest: Digest,
    clock: Callable[[], float] = time.time,
    audit: jobs.Audit | None = None,
    owed: Reads | None = None,
    saves: Saves | None = None,
    listed: Digest | None = None,
) -> tuple[api.Operation, ...]:
    """retire.hold, retire.drained, retire.told and retire.given_up over store, each hold audited by act and each
    sign-in it cancels by audit, the hand-back's digest read by digest and the fleet's machines.yml's by listed (review
    746's L5), what the key holder says is owed by owed, and each hand-back save a give-up leaves removed from saves,
    audited (review 690's M2)."""

    async def answered(held: Mapping[str, object], code: str) -> Mapping[str, object]:
        try:
            found = await digest()
            more = {} if listed is None else {"listed": await listed()}
        except Exception:
            raise api.Refused(code) from None
        return {**held, "digest": found, **more}

    async def hold(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        found = await _owed(owed)
        held = await store.write(functools.partial(_hold, str(caller.device), int(clock()), audit, found))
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

    async def given_up(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        found = await _owed(owed)
        word = given.get(OWED) is True
        rekey = await store.write(functools.partial(_given_up, str(caller.device), word, int(clock()), found))
        await act(caller, GIVEN_UP, ADMITTED, "controller")
        for save in await _handed_back(saves):
            await act(caller, GIVEN_UP, ADMITTED, save)
        return {OWED: rekey}

    return (
        api.Operation(HOLD, None, hold, HOLDING),
        api.Operation(DRAINED, None, drained, DRAINING),
        api.Operation(TOLD, None, told),
        api.Operation(GIVEN_UP, None, given_up, GIVING_UP, {OWED: api.Own("flag")}),
    )


def rekey(
    approving: approvals.Approvals,
    store: Store,
    owed: Reads,
    approved: Approved,
    clock: Callable[[], float] = time.time,
) -> api.Operation:
    """store.rekey, an approved act its asker's repeat runs, a computer's (§16.11's rule 5): the release recorded named
    by the identity it released, then the key holder told a person approved this computer's re-key, which its bridge
    then sends with the passphrase once (UNTOLD where it was not told)."""

    async def told(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        found = await _owed(owed)
        if found is None:
            raise api.Refused(UNTOLD)
        await store.write(functools.partial(_named, str(caller.device), found, int(clock())))
        try:
            await approved(str(caller.device))
        except (OSError, api.Refused):
            raise api.Refused(UNTOLD) from None
        return {OWED: True}

    return approving.act(REKEY, approvals.Act(_free, told, approvals.Reason.SECRET), {}, REKEYED)


def lift(
    approving: approvals.Approvals, store: Store, owed: Reads | None = None, clock: Callable[[], float] = time.time
) -> api.Operation:
    """retire.lift, an approved act its asker's repeat runs (review 673's M4), needing no word of the holding
    computer's: the hold of the holder it names (review 681's L3) lifted, that holder answered, None where it holds
    none; refused api.REKEYING while the re-key a hand-back's release owes stands (§16.11's rule 5), its records taken
    out once it does not."""

    async def lifted(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        found = await _owed(owed)
        return {HOLDER: await store.write(functools.partial(_lifted, str(given[HOLDER]), found, int(clock())))}

    held = {HOLDER: api.Own("value", DEVICE.fullmatch, True)}
    return approving.act(LIFT, approvals.Act(_free, lifted, approvals.Reason.CONTROLLER, subject=HOLDER), held, {})


def _lifted(device: str, found: Owed | None, now: int, connection: sqlite3.Connection) -> str | None:
    if owing(found, _named(None, found, now, connection)):
        raise api.Refused(api.REKEYING)
    _unowed(connection, None)
    return lifted_hold(connection, device)


def revoked_hold(connection: sqlite3.Connection, device: str, now: int, audit: jobs.Audit | None, why: str) -> None:
    """A revoke's word on the hold, in its transaction (review 681's L6): where a release is recorded that went to
    device or whose hold device has, the controller held for the re-key it owes, with audit's row (§16.11's rule 5);
    else device's hold lifted, with audit's row naming why."""
    release = jobs.release(connection)
    if release is not None and device in (jobs.holder(connection), release[0]) and not jobs.retired(connection):
        held_for_rekey(connection, device, now)
        if audit is not None:
            audit(connection, jobs.Act(None, None, GIVEN_UP, None, ADMITTED, subject=device, detail=why))
        return
    lifted_hold(connection, device, audit, why)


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
    holder, None where none holds it; api.REKEYING where its retire was given up."""
    if jobs.rekeying(connection) is not None:
        raise api.Refused(api.REKEYING)
    holder = jobs.holder(connection)
    if holder == device:
        insert = "INSERT OR IGNORE INTO settings (name, value, changed_at) VALUES (?, ?, ?)"
        connection.execute(insert, (jobs.RETIRED, device, now))
    return holder


def _given_up(device: str, word: bool, now: int, found: Owed | None, connection: sqlite3.Connection) -> bool:
    """device's retire given up, in connection's transaction: where a re-key is owed (by device's word, the key
    holder's or the release recorded), the controller held for it; else device's hold and every record of a release
    taken out. Whether it is owed; refused where another holds or the controller was told it is retired."""
    if jobs.retired(connection):
        raise api.Refused(FINISHED)
    holder = jobs.holder(connection)
    if holder is not None and holder != device:
        raise api.Refused(ELSEWHERE, holder=holder)
    if word or owing(found, _named(device, found, now, connection)):
        held_for_rekey(connection, device, now, None if found is None else found.identity)
        return True
    _unowed(connection, device)
    return False


def _free(given: Mapping[str, object], connection: sqlite3.Connection) -> str | None:
    return None


def _hold(
    device: str, now: int, audit: jobs.Audit | None, found: Owed | None, connection: sqlite3.Connection
) -> Mapping[str, object] | str:
    if jobs.rekeying(connection) is not None:
        raise api.Refused(api.REKEYING)
    _named(device, found, now, connection)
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
