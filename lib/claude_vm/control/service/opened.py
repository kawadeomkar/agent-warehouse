"""The controller's fleet opened, as the service reads it (docs/architecture/engine/11-control.md §16.11): its hosts
and settings from the fleet's home on the controller (the service's state folder, names.SERVICE_STATE) by the base's
readers, and its machines, each by its identity, with their addresses, from the newest status read that landed each
host; nothing of the vault."""

from __future__ import annotations

import dataclasses
import os
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.service import api

if TYPE_CHECKING:
    from claude_vm.control.job.status_read import Documents
    from claude_vm.control.service import approvals
    from claude_vm.control.service.approvals import Machine
    from claude_vm.control.service.store import Store
    from claude_vm.fleet import paths

POLL: Final = 5.0
UNVAULTED: Final = "status.unvaulted"
UNVAULTED_ERROR: Final = api.Error(
    api.LIVE, "the controller's fleet is opened, but no vault is on the service's side, so no host's settings are read"
)
APP: Final = "github_app"
CAP: Final = "agents_vm_cap"
CODE_SECONDS: Final = "claude_signin_code_seconds"
ROUTE: Final = "proxmox_template_route"
SEED: Final = "api"
NAMES: Final = "names"
LISTED: Final = "machine"


@dataclass(frozen=True)
class Found:
    """A machine as the newest read that landed its host found it: its host, name, identity (agent-warehouse-<its
    SMBIOS UUID>, the engine's fleet.Target.identity), VMID, state, and address, "" where it gave none."""

    host: str
    name: str
    identity: str
    vmid: int
    state: str
    address: str


def found(host: str, report: Mapping[str, object]) -> tuple[Found, ...] | None:
    """The VMs host's report lists, each with a name, an SMBIOS UUID and a VMID; None where it lists none it read (its
    Proxmox unread, or no list)."""
    from claude_vm import proxmox
    from claude_vm.pve import ownership

    said, vms = report.get("proxmox"), report.get("vms")
    if not isinstance(vms, list) or (isinstance(said, Mapping) and said.get("unread")):
        return None
    made: list[Found] = []
    for vm in vms:
        if not isinstance(vm, dict) or vm.get("kind") == LISTED:
            continue
        name, vmid, config = vm.get("name"), vm.get("vmid"), vm.get("config")
        uuid = proxmox.smbios_uuid(config) if isinstance(config, dict) else ""
        if not (isinstance(name, str) and name and type(vmid) is int and uuid):
            continue
        state = next((one for one in (vm.get("state"), vm.get("status")) if isinstance(one, str)), "")
        address = vm.get("address")
        made.append(
            Found(host, name, f"{ownership.IDENTITY}{uuid}", vmid, state, address if isinstance(address, str) else "")
        )
    return tuple(made)


def kept(
    before: Mapping[str, tuple[Found, ...]],
    landed: Mapping[str, tuple[Found, ...] | None],
    hosts: Collection[str],
) -> dict[str, tuple[Found, ...]]:
    """Each of hosts' machines: landed's where a read landed its host, before's where none did, so a machine is gone
    only where a read that landed its host lists it no more, or its host is gone; one that landed with no address keeps
    the address before gave its identity."""
    made: dict[str, tuple[Found, ...]] = {}
    for host in hosts:
        now = landed.get(host)
        if now is None:
            if host in before:
                made[host] = before[host]
            continue
        earlier = {one.identity: one.address for one in before.get(host, ()) if one.address}
        made[host] = tuple(
            dataclasses.replace(one, address=earlier[one.identity])
            if not one.address and one.identity in earlier
            else one
            for one in now
        )
    return made


def home(root: Path | str = names.SERVICE_STATE) -> paths.Home:
    """The fleet's home at root, as the controller keeps it, its fleet's files in root's fleet folder."""
    from claude_vm.fleet import paths

    return paths.held(root)


def at(
    store: Store,
    documents: Documents,
    root: Path | str = names.SERVICE_STATE,
    environ: Mapping[str, str] = os.environ,
) -> Opened | None:
    """The fleet at root opened, where root holds a fleet's record; None where it holds none."""
    from claude_vm.fleet import record

    where = home(root)
    return Opened(where, store, documents, environ) if record.path(where).is_file() else None


class Opened:
    """The service's Fleet (main.Fleet) over the fleet at home and the status reads store keeps, whose documents
    documents reads: a status read refused (UNVAULTED); the approvals list given the opt-in and the fleet's machines
    unread; a machine's address None only where it is gone; a change of the home's files or a new read that succeeded
    seen at each poll."""

    def __init__(
        self,
        home: paths.Home,
        store: Store,
        documents: Documents,
        environ: Mapping[str, str] = os.environ,
        poll: float = POLL,
    ) -> None:
        self.home, self.store, self.documents, self.environ, self.poll = home, store, documents, environ, poll
        self.held: dict[str, tuple[Found, ...]] = {}
        self._seen: tuple[object, ...] = (self._files(), None)

    async def hosts(self) -> Sequence[str] | None:
        import asyncio

        return await asyncio.to_thread(self._hosts)

    def _hosts(self) -> tuple[str, ...] | None:
        from claude_vm.fleet import hosts
        from claude_vm.hosts import model

        try:
            folders = hosts.Layout(self.home, self.environ).folders()
        except hosts.Refused:
            return None
        return tuple(name for name in folders if not model.name_refusal(name))

    async def fresh(self) -> Mapping[str, Mapping[str, object]]:
        raise api.Refused(UNVAULTED)

    async def machines(self, verb: str, arguments: Mapping[str, object]) -> Sequence[Machine]:
        from claude_vm.control.service.approvals import Machine

        held = await self.refresh()
        named = arguments.get(NAMES)
        every = [one for host in sorted(held) for one in held[host]]
        if not isinstance(named, list):
            return ()
        return [Machine(one.name, one.identity, one.vmid) for name in named for one in every if one.name == name]

    async def approving(self) -> approvals.Fleet:
        from claude_vm.control.service import approvals

        app = await self._setting(APP)
        return approvals.UNREAD if not isinstance(app, bool) else approvals.Fleet(app, None)

    async def agents_cap(self) -> int:
        return await self._whole(CAP)

    async def code_seconds(self) -> int:
        return await self._whole(CODE_SECONDS)

    async def minted(self) -> Sequence[str] | None:
        if await self.hosts() is None:
            return None
        held = await self.refresh()
        if await self._setting(APP) is not True:
            return ()
        return sorted({one.identity for host in held for one in held[host]})

    def seeded(self, host: str) -> bool:
        """Whether host takes the seed route; so too where its settings cannot be read, the base template then held
        exclusively."""
        return self._read(ROUTE, host) in (SEED, None)

    def address(self, machine: str) -> str | None:
        found = [one.address for host in sorted(self.held) for one in self.held[host] if one.name == machine]
        return found[0] if len(found) == 1 and found[0] else None

    async def changed(self) -> None:
        import asyncio

        while True:
            seen = await self._stamp()
            if seen != self._seen:
                self._seen = seen
                await self.refresh()
                return
            await asyncio.sleep(self.poll)

    async def refresh(self) -> dict[str, tuple[Found, ...]]:
        """The machines held again from the newest read that landed each host the home holds; kept as they were where
        the home's hosts cannot be read."""
        from claude_vm.control.job import status_read

        hosts = await self.hosts()
        reads = await self.store.read(status_read.reads)
        landed = await self.documents.landed(reads)
        if hosts is not None:
            now = {host: found(host, report) for host, report in landed.items()}
            self.held = kept(self.held, now, hosts)
        return self.held

    async def _stamp(self) -> tuple[object, ...]:
        import asyncio

        from claude_vm.control.service import attention

        return (await asyncio.to_thread(self._files), await self.store.read(attention.newest_read))

    def _files(self) -> tuple[tuple[str, int, int], ...]:
        from claude_vm.fleet import paths

        made: list[tuple[str, int, int]] = []
        for folder, _, files in os.walk(paths.fleet_dir(self.home)):
            for name in files:
                path = os.path.join(folder, name)
                try:
                    held = os.lstat(path)
                except OSError:
                    continue
                made.append((path, held.st_mtime_ns, held.st_size))
        return tuple(sorted(made))

    async def _setting(self, name: str, host: str | None = None) -> object:
        import asyncio

        return await asyncio.to_thread(self._read, name, host)

    def _read(self, name: str, host: str | None = None) -> object:
        from claude_vm.fleet import overrides

        try:
            return overrides.resolve(self.home, host, {}, environ=self.environ)[name].value
        except (overrides.Refused, OSError, KeyError):
            return None

    async def _whole(self, name: str) -> int:
        from claude_vm.fleet import registry

        value = await self._setting(name)
        if type(value) is int:
            return value
        default = registry.row(name).default
        return default if isinstance(default, int) else 0
