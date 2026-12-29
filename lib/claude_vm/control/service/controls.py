"""The controller's page's own calls: the devices, their passkeys, the machines each editor device holds and the names
the agents' cap counts; the audit trail's sign-ins and changes; the jobs open now; and three acts on the approvals'
list, each run at its approval: a passkey removed, the machines an editor device holds set, which L8's writer puts in
the jump's key file, and a name the agents' cap counts freed; and a listed machine's release a computer made and the
machines.yml it sent, each recorded (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import functools
import re
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final

from claude_vm.control import restore
from claude_vm.control.service import api, approvals, audit, controller, jobs, keyfiles, passkeys, retiring, saves
from claude_vm.control.service.audit import ADMITTED
from claude_vm.control.service.page import guard
from claude_vm.schema import patterns

if TYPE_CHECKING:
    import sqlite3

    from claude_vm.control.service.store import Store

DEVICES: Final = "device.list"
MACHINES: Final = "device.machines"
REMOVE: Final = "passkey.remove"
TRAIL: Final = "audit.list"
RUNNING: Final = "job.list"
FREE: Final = jobs.FREE
REVIEWED: Final = "devices.reviewed"
RELEASED: Final = "machine.released"
LISTED: Final = "machines.listed"
TRAIL_MOST: Final = 50
DAY: Final = 86400
RUNNING_MOST: Final = 20
HELD_MOST: Final = 64
NAME_MOST: Final = 63
PASSKEY: Final = re.compile(r"(?:[0-9a-f]{2}){1,1023}")
USED: Final = (ADMITTED, approvals.APPROVED)
SIGNED: Final = (passkeys.SIGNIN, approvals.APPROVE)
UNWRITTEN: Final = "machines.unwritten"
DONE_UNWRITTEN: Final = (passkeys.UNWRITTEN, UNWRITTEN, controller.UNWRITTEN)
UNREFUSED: Final = (*USED, approvals.REQUIRED, *DONE_UNWRITTEN, api.NOT_ADMITTED)
ASKERS_MOST: Final = 5
SHOWN: Final = (
    passkeys.SIGNIN,
    passkeys.UNLOCK,
    passkeys.ENROL,
    passkeys.ENDED,
    passkeys.LINK,
    passkeys.REVOKE,
    approvals.APPROVE,
    approvals.REFUSE,
    controller.ADD,
    controller.ENROL,
    controller.JOIN_LINK,
    controller.JOIN,
    controller.JOIN_EXPIRED,
    controller.JOIN_REPLACED,
    controller.REBOOT,
    controller.UPDATE,
    retiring.LIFT,
    retiring.REKEY,
    retiring.GIVEN_UP,
    MACHINES,
    REMOVE,
    FREE,
    saves.UNKEEP,
    REVIEWED,
    RELEASED,
    LISTED,
)
HOLDING: Final = MappingProxyType(
    {
        "machines.device": api.Error(api.LIVE, "no editor device of that name that is not revoked"),
        UNWRITTEN: api.Error(
            api.LIVE, "the machines are the editor's, but its key files were not written: the next rewrite writes them"
        ),
    }
)
FREEING: Final = MappingProxyType(
    {
        jobs.UNCOUNTED: api.Error(api.LIVE, "the agents' cap counts no VM of that name"),
        jobs.RUNNING: api.Error(api.LIVE, "an agent's create of that name still runs: it counts until it ends"),
    }
)
NONE_OWED: Final = "review.none"
ELSEWHERE: Final = "review.elsewhere"
REVIEWING: Final = MappingProxyType(
    {
        NONE_OWED: api.Error(api.LIVE, "no review of the devices is owed"),
        ELSEWHERE: api.Error(api.LIVE, "the review is ended only by the computer that rebuilt the controller"),
    }
)
UNIDENTIFIED: Final = "machine.identity"
UNFILED: Final = "machine.unfiled"
RELEASING: Final = MappingProxyType(
    {
        UNIDENTIFIED: api.Error(api.LIVE, "that identity is not the listed machine's of that name"),
        UNFILED: api.Error(
            api.LIVE,
            "the key holder did not answer, or did not give its agent the fleet key again, so the release was not "
            "recorded",
        ),
    }
)
UNOPENED: Final = "machines.unopened"
UNLISTED: Final = "machines.refused"
LINKED: Final = "machines.linked"
UNCOPIED: Final = "machines.uncopied"
LISTING: Final = MappingProxyType(
    {
        UNOPENED: api.Error(api.LIVE, "the controller holds no fleet, so it keeps no machines.yml"),
        UNLISTED: api.Error(
            api.LIVE, "its reader refuses that machines.yml at the controller: its copy stays", ("said",)
        ),
        LINKED: api.Error(api.LIVE, "the controller's machines.yml is a link, never written through: its copy stays"),
        UNCOPIED: api.Error(api.LIVE, "the controller could not write its machines.yml: its copy stays"),
    }
)
REMOVING: Final = MappingProxyType(
    {
        "passkey.unknown": api.Error(api.LIVE, "no passkey of that ID, of a device not revoked, that is not removed"),
        "passkey.last": api.Error(api.LIVE, "the last passkey that approves: enrol another before"),
    }
)

Act = Callable[[api.Caller, str, str, str | None], Awaitable[None]]
Counted = Callable[[], Awaitable[Mapping[str, object]]]
Freeing = Callable[[Mapping[str, object], "sqlite3.Connection"], str | None]
Unfile = Callable[[str], Awaitable[bool]]
Relist = Callable[[str], Awaitable[str]]
Widens = Callable[[str], Awaitable[tuple[str, ...]]]


def _now() -> int:
    return int(time.time())


def _machine(value: str) -> bool:
    from claude_vm.fleet import machines

    return not machines.name_refusal(value)


def released(act: Act, unfile: Unfile | None) -> api.Operation:
    """machine.released (card L44): a listed machine a computer released, by its name and identity, its host key taken
    out at the key holder (unfile, where given), then recorded; the same again answers the same. Admitted to a
    computer's bridge alone (admission.py), no passkey asked: the release was the person's own sudo."""
    from claude_vm.ssh import runner

    async def recorded(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        machine, identity = str(given["machine"]), str(given["identity"])
        if runner.listed_identity(machine) != identity:
            raise api.Refused(UNIDENTIFIED)
        try:
            if unfile is not None:
                await unfile(identity)
        except Exception:
            await act(caller, RELEASED, UNFILED, f"machine:{machine}")
            raise api.Refused(UNFILED) from None
        await act(caller, RELEASED, ADMITTED, f"machine:{machine}")
        return {"machine": machine, "identity": identity, "released": True}

    own = {
        "machine": api.Own("value", _machine, True),
        "identity": api.Own("value", runner.LISTED_IDENTITY.fullmatch, True),
    }
    return api.Operation(RELEASED, None, recorded, RELEASING, own)


def widened(old: Sequence[Any], new: Sequence[Any]) -> tuple[str, ...]:
    """The names of new's machines (fleet/machines.py's Machine) that give a party what old did not (card L44c, review
    693's M2): one old lists none of (by name, in any case), one whose user is another, whose automation is newly on, or
    whose repos reach one old's did not (None, the fleet's own, widened to a list or a list to None); in new's order.
    A machine taken out or narrowed is none of them."""
    held = {each.name.casefold(): each for each in old}
    found: list[str] = []
    for each in new:
        was = held.get(each.name.casefold())
        repos = None if was is None else (was.repos, each.repos)
        wider = repos is not None and repos[0] != repos[1] and (None in repos or not set(repos[1]) <= set(repos[0]))
        if was is None or each.user != was.user or (each.automation and not was.automation) or wider:
            found.append(each.name)
    return tuple(found)


def listed(act: Act, relist: Relist, approving: approvals.Approvals, widens: Widens) -> api.Operation:
    """machines.listed (card L69): a computer's machines.yml made the controller's copy by relist where its reader
    takes it (UNLISTED, LINKED, UNOPENED otherwise; UNCOPIED where the write fails), its digest answered, recorded
    either way; one that widens a machine (widens) waits for a person's approval as settings.set of vm_user does,
    run at its asker's repeat once approved (card L44c). Admitted to a computer's bridge alone."""

    async def recorded(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        try:
            digest = await relist(str(given["text"]))
        except api.Refused as refused:
            await act(caller, LISTED, refused.code, None)
            raise
        except Exception:
            await act(caller, LISTED, UNCOPIED, None)
            raise api.Refused(UNCOPIED) from None
        await act(caller, LISTED, ADMITTED, f"machines:{digest}")
        return {"digest": digest, "listed": True}

    text = {"text": api.Own("value", None, True)}
    own = {**text, jobs.REQUEST_ID: api.Own("value", api._ID.fullmatch)}
    held = approving.act(LISTED, approvals.Act(_unrelisted, recorded, approvals.Reason.SETTING), text, LISTING)

    async def checked(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        if not await widens(str(given["text"])):
            return await recorded({"text": given["text"]}, caller)
        if not isinstance(given.get(jobs.REQUEST_ID), str):
            raise api.Refused(f"{LISTED}.{jobs.REQUEST_ID}:type")
        answer = await held.handler(given, caller)
        kept = answer if isinstance(answer, Mapping) else {}
        return {key: value for key, value in kept.items() if key != approvals.APPROVAL}

    return api.Operation(LISTED, None, checked, held.refusals, own)


def _unrelisted(given: Mapping[str, object], connection: sqlite3.Connection) -> str | None:
    return None


def names(value: str) -> tuple[str, ...] | None:
    """The machines value names, comma-separated, each a VM's name, once each and in order; None for a value of no such
    form or of more than HELD_MOST machines. "" names none."""
    given = [part for part in value.split(",") if part] if value else []
    if len(given) > HELD_MOST or any(len(part) > NAME_MOST or not patterns.full("vm_name", part) for part in given):
        return None
    return tuple(sorted(set(given)))


class Controls:
    """The page's calls on store: approving's act gates the acts, act writes an act's row after its approval's
    transaction, write is L8's writer, both key files whole from the store, and address its machines' addresses;
    counted reads the agents' cap and freeing frees a name it counts (jobs.Jobs's), and unfile takes a released
    machine's host key out at the key holder, where given."""

    def __init__(
        self,
        store: Store,
        approving: approvals.Approvals,
        act: Act,
        write: Callable[[], Awaitable[None]],
        address: keyfiles.Address,
        clock: Callable[[], int] = _now,
        counted: Counted | None = None,
        freeing: Freeing | None = None,
        unfile: Unfile | None = None,
    ) -> None:
        self.store = store
        self.counted = counted
        self.freeing = freeing
        self.unfile = unfile
        self.approving = approving
        self.act = act
        self.write = write
        self.address = address
        self.clock = clock

    def operations(self) -> tuple[api.Operation, ...]:
        """device.list, audit.list and job.list, the page's reads; device.machines, passkey.remove and, with freeing,
        agents.free, acts the approval runs; devices.reviewed, the review a rebuild owes ended by the computer that
        rebuilt it (card L24b); machine.released, a computer's release recorded (card L44)."""
        device = {"device": api.Own("value", keyfiles.DEVICE.fullmatch, True)}
        held = {**device, "machines": api.Own("value", lambda value: names(value) is not None, True)}
        removed = {"passkey": api.Own("value", PASSKEY.fullmatch, True)}
        named = {
            "name": api.Own("value", lambda value: len(value) <= NAME_MOST and patterns.full("vm_name", value), True)
        }
        freeing = () if self.freeing is None else (approvals.Act(self.freeing, self._freed),)
        return (
            api.Operation(DEVICES, None, self._devices),
            api.Operation(TRAIL, None, self._trail),
            api.Operation(RUNNING, None, self._running),
            self.approving.act(MACHINES, approvals.Act(_holding, self._held), held, HOLDING),
            self.approving.act(REMOVE, approvals.Act(self._removable, self._removed), removed, REMOVING),
            api.Operation(REVIEWED, None, self._reviewed, REVIEWING),
            released(self.act, self.unfile),
            *(self.approving.act(FREE, act, named, FREEING) for act in freeing),
        )

    async def _devices(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        devices, held, keys = await self.store.read(_listed)
        review = await self.store.read(restore.reviewing) is not None
        holder = await self.store.read(_liftable)
        shown = [
            {**one, **({"machines": list(held.get(str(one["name"]), ()))} if one["kind"] == "editor" else {})}
            for one in devices
        ]
        counted = {} if self.counted is None else {"agents": await self.counted()}
        listed = {"device": caller.device, "devices": shown, "passkeys": keys, "review": review, "holder": holder}
        return {**listed, **counted}

    async def _trail(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        trail = await self.store.read(functools.partial(_trail, self.clock() - DAY))
        left = keyfiles.files(await self.store.read(keyfiles.kept), self.address).left
        return {**trail, "left": len(left)}

    async def _running(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        return {"jobs": await self.store.read(_open)}

    async def _held(self, given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        device = str(given["device"])
        await self.act(caller, MACHINES, ADMITTED, device)
        try:
            await self.write()
        except Exception:
            await self.act(caller, MACHINES, UNWRITTEN, device)
            raise api.Refused(UNWRITTEN) from None
        return {"device": device, "machines": list(names(str(given["machines"])) or ())}

    async def _freed(self, given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        name = str(given["name"])
        await self.act(caller, FREE, ADMITTED, f"name:{name}")
        return {"name": name, "freed": True}

    def _removable(self, given: Mapping[str, object], connection: sqlite3.Connection) -> str | None:
        passkey = bytes.fromhex(str(given["passkey"]))
        signing = [one for one, _, _, _ in approvals.usable(connection)]
        if passkey not in signing:
            return "passkey.unknown"
        if signing == [passkey]:
            return "passkey.last"
        connection.execute("UPDATE passkeys SET revoked_at = ? WHERE id = ?", (self.clock(), passkey))
        return None

    async def _reviewed(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        refused = await self.store.write(functools.partial(_ended, caller.device))
        if refused is not None:
            raise api.Refused(refused)
        await self.act(caller, REVIEWED, ADMITTED, None)
        return {"reviewed": True}

    async def _removed(self, given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        passkey = str(given["passkey"])
        await self.act(caller, REMOVE, ADMITTED, approvals.subject(bytes.fromhex(passkey)))
        return {"passkey": passkey, "removed": True}


def _ended(device: str | None, connection: sqlite3.Connection) -> str | None:
    owed = restore.reviewing(connection)
    if owed is None:
        return NONE_OWED
    if owed != device:
        return ELSEWHERE
    connection.execute("DELETE FROM settings WHERE name = ?", (restore.REVIEW,))
    return None


def _holding(given: Mapping[str, object], connection: sqlite3.Connection) -> str | None:
    row = connection.execute(
        "SELECT id FROM devices WHERE name = ? AND kind = ? AND revoked_at IS NULL", (given["device"], keyfiles.EDITOR)
    ).fetchone()
    if row is None:
        return "machines.device"
    connection.execute("DELETE FROM editor_machines WHERE device = ?", (row[0],))
    connection.executemany(
        "INSERT INTO editor_machines (device, machine) VALUES (?, ?)",
        [(row[0], machine) for machine in names(str(given["machines"])) or ()],
    )
    return None


def _liftable(connection: sqlite3.Connection) -> str | None:
    """The computer whose retire holds the controller while a person may lift that hold (retire.lift): None while a
    re-key is owed by a computer not revoked, or once the controller was told it is retired, when no lift is asked
    (card L25c); a revoked one's re-key, done elsewhere, leaves the lift (review 723's L4)."""
    rekey = jobs.rekeying(connection)
    if (rekey is not None and not jobs.revoked(connection, rekey)) or jobs.retired(connection):
        return None
    return jobs.holder(connection)


def _listed(
    connection: sqlite3.Connection,
) -> tuple[list[dict[str, object]], Mapping[str, tuple[str, ...]], list[dict[str, object]]]:
    columns = ("name", "kind", "fingerprint", "page", "added_at", "seen_at")
    devices = [
        {**dict(zip(columns, row, strict=True)), "page": bool(row[3])}
        for row in connection.execute(
            "SELECT name, kind, fingerprint, node IS NOT NULL, added_at, (SELECT max(created_at) FROM sessions "
            "WHERE sessions.device = devices.id) FROM devices WHERE revoked_at IS NULL ORDER BY name"
        )
    ]
    used, signed = (f"({', '.join('?' * len(each))})" for each in (USED, SIGNED))
    said = ("passkey", "device", "added_at", "synced", "used_at")
    keys = [
        {**dict(zip(said, row, strict=True)), "passkey": bytes(row[0]).hex(), "synced": bool(row[3])}
        for row in connection.execute(
            "SELECT passkeys.id, devices.name, passkeys.added_at, passkeys.backed_up, (SELECT max(at) FROM audit "
            f"WHERE audit.subject = ? || lower(hex(passkeys.id)) AND audit.outcome IN {used} "
            f"AND audit.operation IN {signed}) "
            "FROM passkeys JOIN devices ON devices.id = passkeys.device "
            "WHERE passkeys.revoked_at IS NULL AND devices.revoked_at IS NULL ORDER BY passkeys.added_at, devices.name",
            (approvals.PASSKEY, *USED, *SIGNED),
        )
    ]
    return devices, keyfiles.held(connection), keys


def _trail(since: int, connection: sqlite3.Connection) -> dict[str, object]:
    shown, unrefused = (f"({', '.join('?' * len(each))})" for each in (SHOWN, UNREFUSED))
    rows = connection.execute(
        "SELECT audit.at, devices.name, audit.operation, audit.outcome, audit.subject FROM audit "
        f"LEFT JOIN devices ON devices.id = audit.device WHERE audit.operation IN {shown} AND audit.outcome != ? "
        "ORDER BY audit.seq DESC LIMIT ?",
        (*SHOWN, api.NOT_ADMITTED, TRAIL_MOST),
    )
    entries = [dict(zip(("at", "device", "operation", "outcome", "subject"), row, strict=True)) for row in rows]
    acted = ", ".join("(?, ?)" for _ in audit.ACTED)
    refused = connection.execute(
        f"SELECT count(*) FROM audit WHERE at >= ? AND operation IN {shown} AND outcome NOT IN {unrefused} "
        f"AND (operation, outcome) NOT IN (VALUES {acted})",
        (since, *SHOWN, *UNREFUSED, *(each for pair in sorted(audit.ACTED) for each in pair)),
    ).fetchone()[0]
    guarded, guarded_at = connection.execute(
        "SELECT count(*), max(at) FROM audit WHERE at >= ? AND operation = ?", (since, guard.GUARDED)
    ).fetchone()
    askers = connection.execute(
        "SELECT devices.name, count(*) FROM audit LEFT JOIN devices ON devices.id = audit.device "
        "WHERE audit.at >= ? AND audit.outcome = ? GROUP BY devices.name ORDER BY count(*) DESC, devices.name LIMIT ?",
        (since, api.NOT_ADMITTED, ASKERS_MOST),
    ).fetchall()
    unadmitted = [{"device": name, "count": count} for name, count in askers]
    said = {"entries": entries, "refused": refused, "guarded": guarded, "guarded_at": guarded_at}
    return {**said, "unadmitted": unadmitted}


def _open(connection: sqlite3.Connection) -> list[dict[str, object]]:
    states = f"({', '.join('?' * len(jobs.OPEN))})"
    rows = connection.execute(
        "SELECT jobs.id, jobs.kind, jobs.state, devices.name, jobs.created_at FROM jobs "
        f"LEFT JOIN devices ON devices.id = jobs.device WHERE jobs.state IN {states} "
        "ORDER BY jobs.created_at DESC, jobs.id LIMIT ?",
        (*jobs.OPEN, RUNNING_MOST),
    )
    return [dict(zip(("id", "kind", "state", "device", "created_at"), row, strict=True)) for row in rows]
