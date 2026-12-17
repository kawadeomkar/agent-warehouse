"""aw vault's and aw host's lists at a controller (§16.11): VAULT, the entries of the vault's closed list the key
holder's store keeps, by name only and never a value, with the fleet's hosts (null while it reads none, NO_FLEET),
refused while the store is sealed or its key holder does not say; HOST, the fleet's hosts, refused while the controller
reads none. Neither starts or writes anything, and neither takes an argument."""

from __future__ import annotations

import functools
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Final

from claude_vm.control.service import api
from claude_vm.fleet import secrets

if TYPE_CHECKING:
    from claude_vm.control.service.holder import Names

VAULT: Final = "vault"
HOST: Final = "host"
SEALED: Final = "vault.sealed"
UNREACHED: Final = "vault.unreached"
UNREAD: Final = "host.unread"
NO_FLEET: Final = "the controller has opened no fleet, so it reads no host"
VAULT_REFUSALS: Final[Mapping[str, api.Error]] = {
    SEALED: api.Error(api.LIVE, "the controller's store is sealed: which secrets are set is said once it is unlocked"),
    UNREACHED: api.Error(api.LIVE, "the controller's key holder did not say which secrets it keeps"),
}
HOST_REFUSALS: Final[Mapping[str, api.Error]] = {
    UNREAD: api.Error(api.LIVE, NO_FLEET),
}

Held = Callable[[], Awaitable["Names | None"]]
Hosts = Callable[[], Awaitable[Sequence[str] | None]]


def operations(held: Held, hosts: Hosts) -> tuple[api.Operation, api.Operation]:
    """VAULT over held, the names the key holder's store keeps (holder.Holder.held), and HOST over hosts, the fleet's
    (main.Fleet.hosts)."""
    return (
        api.Operation(VAULT, None, functools.partial(_vault, held, hosts), VAULT_REFUSALS),
        api.Operation(HOST, None, functools.partial(_hosts, hosts), HOST_REFUSALS),
    )


def listed(entry: str) -> bool:
    """Whether entry is one of the vault's closed list, a host's own or the fleet's: never the key holder's own."""
    try:
        secrets.parsed(entry)
    except secrets.Refused:
        return False
    return True


async def _vault(held: Held, hosts: Hosts, given: Mapping[str, object], caller: api.Caller) -> object:
    try:
        names = await held()
    except (OSError, ValueError, api.Refused):
        raise api.Refused(UNREACHED) from None
    if names is None:
        raise api.Refused(SEALED)
    found = await hosts()
    return {
        "secrets": sorted(entry for entry in names.kept if listed(entry)),
        "hosts": None if found is None else sorted(found),
    }


async def _hosts(hosts: Hosts, given: Mapping[str, object], caller: api.Caller) -> object:
    found = await hosts()
    if found is None:
        raise api.Refused(UNREAD)
    return {"hosts": sorted(found)}
