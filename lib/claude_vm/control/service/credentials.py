"""A fleet secret replaced or removed by a person, at the page or a computer's vault <name>: REPLACE asks the passkey's
approval for its entry alone, never its value, and its asker's repeat spends that approval, its audit row naming the
entry; the page then hands the value to the key holder's secret.put, and for a computer's bridge the key holder is told
to take that entry from its device once. REMOVE asks it for a name the key holder takes out, then has it taken out.
And the machines a person signed in to GitHub, by identity (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import dataclasses
import functools
import sqlite3
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Final

from claude_vm.control.names import Role
from claude_vm.control.service import api, approvals, jobs, lists
from claude_vm.control.service.audit import ADMITTED
from claude_vm.fleet import secrets

REPLACE: Final = "secret.replace"
REMOVE: Final = "secret.remove"
NAME: Final = "name"
UNTOLD: Final = "secret.untold"
KEPT: Final = "secret.kept"
UNSET: Final = "secret.unset"
UNREMOVED: Final = "secret.unremoved"
SIGNED: Final = "github.signed."
PAGE: Final = "page"
COMPUTER: Final = "computer"
REFUSALS: Final = {
    UNTOLD: api.Error(
        api.LIVE, "the approval is spent, but the controller's key holder was not told of it, so nothing can be put"
    ),
}
REMOVALS: Final = {
    KEPT: api.Error(
        api.LIVE,
        "the controller's key holder never takes that secret out, and puts a new one over the one it keeps: no approval"
        " was asked",
    ),
    UNSET: api.Error(api.LIVE, "the approval is spent, but that secret is not set, so nothing was removed"),
    UNREMOVED: api.Error(
        api.LIVE, "the approval is spent, but the controller's key holder did not take the secret out: ask again"
    ),
}

Approved = Callable[[str, str], Awaitable[None]]
Remove = Callable[[str], Awaitable[None]]
Ready = Callable[[api.Caller, str, str], Awaitable[bool]]


def entries() -> frozenset[str]:
    """The entries a person may replace: each secret of the vault's list kept for the whole fleet."""
    return frozenset(row.name for row in secrets.ROWS if row.scope != "host")


def fits(entry: str, value: str) -> bool:
    """Whether value, whole, is of the kind of entry, one of entries()."""
    return any(row.name == entry and row.scope != "host" and secrets.held(row, value) for row in secrets.ROWS)


def signed(connection: sqlite3.Connection) -> frozenset[str]:
    """The identity of each machine a person signed in to GitHub (sign)."""
    found = connection.execute("SELECT name FROM settings WHERE name GLOB ?", (f"{SIGNED}*",))
    return frozenset(str(name).removeprefix(SIGNED) for (name,) in found)


def sign(identities: Sequence[str], now: int, connection: sqlite3.Connection) -> None:
    """A person's sign-in to GitHub of each machine of identities kept, one kept already left as it is."""
    connection.executemany(
        "INSERT INTO settings (name, value, changed_at) VALUES (?, 'true', ?) ON CONFLICT DO NOTHING",
        [(f"{SIGNED}{identity}", now) for identity in identities],
    )


def unsign(identities: Sequence[str], connection: sqlite3.Connection) -> None:
    """The sign-ins of identities dropped, machines the fleet holds no more."""
    gone = [(f"{SIGNED}{identity}",) for identity in identities]
    connection.executemany("DELETE FROM settings WHERE name = ?", gone)


def ready(approving: approvals.Approvals) -> Ready:
    """Whether a caller's REPLACE of an entry under a request ID waits approved, so that its repeat spends it."""

    async def approved(caller: api.Caller, entry: str, request: str) -> bool:
        return await approving.ready(REPLACE, {NAME: entry}, request, caller)

    return approved


def _free(given: Mapping[str, object], connection: sqlite3.Connection) -> str | None:
    return None


def operation(approving: approvals.Approvals, approved: Approved) -> api.Operation:
    """REPLACE, the page's and a computer's: its entry, one of entries(), with a request_id; answered
    approval.required until a passkey approves it, then, at the asker's repeat of that request_id, the entry it named,
    approved told for a bridge's device and the entry first (UNTOLD where the key holder was not told); api.HELD,
    nothing told, while a retire holds the controller, whose store's digest it has taken (review 673's M5)."""

    async def named(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        entry = str(given[NAME])
        if await approving.store.read(jobs.holder) is not None:
            raise api.Refused(api.HELD)
        if caller.role is Role.BRIDGE and caller.device is not None:
            try:
                await approved(caller.device, entry)
            except (OSError, api.Refused):
                raise api.Refused(UNTOLD) from None
        return {NAME: entry}

    act = approvals.Act(_free, named, approvals.Reason.SECRET, subject=NAME)
    return approving.act(REPLACE, act, {NAME: api.Own("value", entries().__contains__, True)}, REFUSALS)


def removal(approving: approvals.Approvals, remove: Remove) -> api.Operation:
    """REMOVE, the service's API method, the page's and a computer's: a name of the vault's list, with a request_id;
    KEPT before any approval is asked where the key holder's REMOVABLE has it not; else approval.required until a
    passkey approves it, then at the asker's repeat taken out through remove (the key holder's own method of that
    name, the service's alone), one audit row saying the road (PAGE or COMPUTER) and outcome; api.HELD under a hold."""

    async def removed(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        entry, approval = str(given[NAME]), str(given[approvals.APPROVAL])
        outcome = ADMITTED
        if await approving.store.read(jobs.holder) is not None:
            outcome = api.HELD
        else:
            try:
                await remove(entry)
            except api.Refused as refused:
                outcome = UNSET if refused.code == UNSET else UNREMOVED
            except OSError:
                outcome = UNREMOVED
        road = PAGE if caller.role is Role.SERVICE else COMPUTER
        said = functools.partial(_said, approving.audit, caller, approval, entry, outcome, road)
        await approving.store.write(said)
        if outcome != ADMITTED:
            raise api.Refused(outcome)
        return {NAME: entry, "removed": True}

    act = approvals.Act(_free, removed, approvals.Reason.SECRET, named=True, subject=NAME)
    asked = approving.act(REMOVE, act, {NAME: api.Own("value", lists.listed, True)}, REMOVALS)

    async def removable(given: Mapping[str, object], caller: api.Caller) -> object:
        from claude_vm.control.keys.service import REMOVABLE

        if str(given.get(NAME)) not in REMOVABLE:
            raise api.Refused(KEPT)
        return await asked.handler(given, caller)

    return dataclasses.replace(asked, handler=removable)


def _said(
    audit: jobs.Audit,
    caller: api.Caller,
    approval: str,
    entry: str,
    outcome: str,
    road: str,
    connection: sqlite3.Connection,
) -> None:
    found = connection.execute("SELECT id FROM devices WHERE name = ?", (caller.device,)).fetchone()
    device = None if found is None else int(found[0])
    role = None if caller.role is None else str(caller.role)
    audit(connection, jobs.Act(device, role, REMOVE, None, outcome, approval, entry, road))
