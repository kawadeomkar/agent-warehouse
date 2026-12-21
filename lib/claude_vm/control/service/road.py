"""`aw code`'s road at a client (card L21g, docs/architecture/engine/11-control.md §16.11): ROAD answers a computer for
one machine the editor device whose key it gives holds (keyfiles.held), that hold checked before anything is read: its
identity, address, account and state as the newest status read found it (main.Fleet.road), its host key as the key
holder files it (host.key, which the service asks for that machine alone), and every machine that device holds. A
machine it does not hold is answered as one the controller does not know (UNKNOWN), so a device learns of no other."""

from __future__ import annotations

import functools
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Final

from claude_vm.control.service import api, keyfiles

if TYPE_CHECKING:
    import sqlite3

    from claude_vm.control.service.store import Store

ROAD: Final = "machine.road"
UNKNOWN: Final = "road.unknown"
NAME: Final = "name"
KEY: Final = "key"
PUBLIC: Final = re.compile(r"(?:ssh-ed25519|ecdsa-sha2-nistp(?:256|384|521)|ssh-rsa) [A-Za-z0-9+/]{1,2048}={0,2}")
MACHINE: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,62}")
REFUSALS: Final[Mapping[str, api.Error]] = {
    UNKNOWN: api.Error(
        api.LIVE, "the controller knows no machine of that name that this editor device holds, or has not read it yet"
    ),
}

Found = Callable[[str], "Mapping[str, object] | None"]
HostKey = Callable[[str], Awaitable[str]]


def operation(store: Store, found: Found, host_key: HostKey) -> api.Operation:
    """ROAD over store's devices, the fleet's machines found by name (main.Fleet.road) and the key holder's host keys
    (holder.Holder.host_key, "" where none is filed)."""
    own = {NAME: api.Own("value", MACHINE.fullmatch, True), KEY: api.Own("value", PUBLIC.fullmatch, True)}
    return api.Operation(ROAD, None, functools.partial(_road, store, found, host_key), REFUSALS, own)


def _held(key: str, connection: sqlite3.Connection) -> Sequence[str] | None:
    """The machines the editor device of key holds, not revoked; None where no such device is."""
    row = connection.execute(
        "SELECT name FROM devices WHERE fingerprint = ? AND kind = ? AND revoked_at IS NULL",
        (keyfiles.fingerprint(key), keyfiles.EDITOR),
    ).fetchone()
    return None if row is None else keyfiles.held(connection).get(row[0], ())


async def _road(
    store: Store, found: Found, host_key: HostKey, given: Mapping[str, object], caller: api.Caller
) -> object:
    name, key = str(given[NAME]), str(given[KEY])
    held = await store.read(functools.partial(_held, key))
    if held is None or name not in held:
        raise api.Refused(UNKNOWN)
    machine = found(name)
    if machine is None:
        raise api.Refused(UNKNOWN)
    identity = str(machine["identity"])
    return {**machine, "host_key": await host_key(identity), "held": list(held)}
