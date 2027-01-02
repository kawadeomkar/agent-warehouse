"""The controller's fleet opened, as the service reads it (docs/architecture/engine/11-control.md §16.11): its hosts
and settings from the fleet's home on the controller (the service's state folder, names.SERVICE_STATE) by the base's
readers, and its machines, each by its identity, with their addresses, from the newest status read that landed each
host; nothing of the vault."""

from __future__ import annotations

import dataclasses
import os
import sys
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.service import api

if TYPE_CHECKING:
    from claude_vm.control.job.github import Facts
    from claude_vm.control.job.status_read import Documents
    from claude_vm.control.service import approvals
    from claude_vm.control.service.approvals import Machine
    from claude_vm.control.service.store import Store
    from claude_vm.fleet import paths

POLL: Final = 5.0
APP: Final = "github_app"
GITHUB_AUTH: Final = "github_auth"
CAP: Final = "agents_vm_cap"
CODE_SECONDS: Final = "claude_signin_code_seconds"
ROUTE: Final = "proxmox_template_route"
SEED: Final = "api"
NAMES: Final = "names"
DEPLOY: Final = "deploy"
DEFAULT_NAME: Final = "vm_default_name"
LISTED: Final = "machine"
UNREAD: Final = "unread"
VMID: Final = "VMID {vmid}"
HOST: Final = "host"
NAME: Final = "name"
ADDRESS: Final = "address"
VMID_KEY: Final = "vmid"
HOP_ADDRESS: Final = "hop_address"
HOP_ACCOUNT: Final = "hop_account"
HOP_PORT: Final = "hop_port"
HOP_KEYS: Final = "hop_keys"
AUTOMATION: Final = "automation"
REPOSITORIES: Final = "repositories"
PUSH: Final = "push"
OWN_REPOS: Final = "own_repos"
SWITCHED_OFF: Final = "switched_off"
MADE_BY_AGENT: Final = "made_by_agent"
# §16.11
OWN_ROWS: Final = ("vm_ssh_route", "vm_ssh_options", "network_proxy", "tls_ca_file")


@dataclass(frozen=True)
class Found:
    """A machine as the newest read that landed its host found it: its host, name, identity (agent-warehouse-<its
    SMBIOS UUID>, the engine's fleet.Target.identity), VMID, state, address, and its record's automation account, each
    "" where it gave none; its record's own repositories (None for none) and push, which its GitHub App token is minted
    by as configure.settings_of's vm_repos and vm_push; what its record keeps switched off, which code at a client
    applies (switched_off); and whether its record says an agent made it (by_agent)."""

    host: str
    name: str
    identity: str
    vmid: int
    state: str
    address: str
    automation: str = ""
    repositories: tuple[str, ...] | None = None
    push: bool = False
    switched_off: tuple[str, ...] = ()
    by_agent: bool = False


def found(host: str, report: Mapping[str, object]) -> tuple[Found, ...] | None:
    """The VMs host's report lists, each with a name, an SMBIOS UUID and a VMID, its automation account where its row
    names one of an account's form, its own repositories where its row lists names (own_repos), push where its row
    says true, each of the switch-off list its row says switched off, and an agent's where its row says so
    (made_by_agent); None where it lists none it read (its Proxmox unread, or no list)."""
    from claude_vm import proxmox
    from claude_vm.pve import ownership
    from claude_vm.schema import patterns, switches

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
        address, automation = vm.get("address"), vm.get(AUTOMATION)
        account = automation if isinstance(automation, str) and patterns.full("account", automation) else ""
        identity, at = f"{ownership.IDENTITY}{uuid}", address if isinstance(address, str) else ""
        own = vm.get(OWN_REPOS)
        listed = tuple(own) if isinstance(own, list) and all(isinstance(each, str) for each in own) else None
        off = vm.get(SWITCHED_OFF)
        named = [each for each in off if isinstance(each, str)] if isinstance(off, list) else []
        switched = tuple(each for each in named if each in switches.OFF)
        kept = (account, listed, vm.get(PUSH) is True, switched, vm.get(MADE_BY_AGENT) is True)
        made.append(Found(host, name, identity, vmid, state, at, *kept))
    return tuple(made)


def unread(report: Mapping[str, object]) -> frozenset[str]:
    """The VMs report says it could not read, each by its unread line's subject: its name, or VMID's form (a member on
    a node that is down, or whose configuration was not read: cli/status_pool.py)."""
    items = report.get("attention")
    if not isinstance(items, list):
        return frozenset()
    return frozenset(
        item["vm"]
        for item in items
        if isinstance(item, dict) and item.get("level") == UNREAD and isinstance(item.get("vm"), str)
    )


def kept(
    before: Mapping[str, tuple[Found, ...]],
    landed: Mapping[str, tuple[Found, ...] | None],
    hosts: Collection[str],
    unsaid: Mapping[str, Collection[str]] | None = None,
) -> dict[str, tuple[Found, ...]]:
    """Each of hosts' machines: landed's where a read landed its host, before's where none did, and one of before's
    that read said unread (unsaid, by host) kept with no state (""), so a machine is gone only where a read that landed
    its host lists it no more, or its host is gone, and is never running by an older read; one that landed with no
    address keeps the address before gave its identity."""
    made: dict[str, tuple[Found, ...]] = {}
    for host in hosts:
        now = landed.get(host)
        if now is None:
            if host in before:
                made[host] = before[host]
            continue
        earlier = before.get(host, ())
        made[host] = (*_addressed(now, earlier), *_unread(now, earlier, (unsaid or {}).get(host, ())))
    return made


def _addressed(now: Sequence[Found], before: Sequence[Found]) -> tuple[Found, ...]:
    earlier = {one.identity: one.address for one in before if one.address}
    return tuple(
        dataclasses.replace(one, address=earlier[one.identity]) if not one.address and one.identity in earlier else one
        for one in now
    )


def _unread(now: Sequence[Found], before: Sequence[Found], said: Collection[str]) -> tuple[Found, ...]:
    listed = {one.identity for one in now}
    unlisted = [one for one in before if one.identity not in listed]
    kept = (one for one in unlisted if one.name in said or VMID.format(vmid=one.vmid) in said)
    return tuple(dataclasses.replace(one, state="") for one in kept)


def _missed(said: Collection[str], held: Sequence[Found]) -> bool:
    """Whether a read said a VM unread (unread) that none of held is, by its name or its VMID's form."""
    known = {each for one in held for each in (one.name, VMID.format(vmid=one.vmid))}
    return bool(set(said) - known)


def folded(
    held: Mapping[str, tuple[Found, ...]], landed: Mapping[str, Sequence[Mapping[str, object]]], hosts: Collection[str]
) -> dict[str, tuple[Found, ...]]:
    """held carried through each host's reports in landed (newest first), the oldest first, as kept takes each."""
    made = dict(held)
    for depth in reversed(range(max(map(len, landed.values()), default=1))):
        now = {host: found(host, each[depth]) for host, each in landed.items() if depth < len(each)}
        said = {host: unread(each[depth]) for host, each in landed.items() if depth < len(each)}
        made = kept(made, now, hosts, said)
    return made


def home(root: Path | str = names.SERVICE_STATE) -> paths.Home:
    """The fleet's home at root, as the controller keeps it, its fleet's files in root's fleet folder."""
    from claude_vm.fleet import paths

    return paths.held(root)


async def at(
    store: Store,
    documents: Documents,
    root: Path | str = names.SERVICE_STATE,
    environ: Mapping[str, str] = os.environ,
    poll: float = POLL,
) -> Opened:
    """The fleet at root opened, its machines held from the reads that landed and its changes counted from here."""
    made = Opened(home(root), store, documents, environ, poll)
    await made.changed()
    return made


def _own(value: object) -> object:
    """A row's value as a job's arguments carry it: a mapping's each key and value a str, a path or None a str."""
    if isinstance(value, Mapping):
        return {str(key): str(each) for key, each in value.items()}
    return "" if value is None else str(value)


def _run_default(words: object, environ: Mapping[str, str]) -> str | None:
    """The default VM's name a deploy's --set words give for its run (vm_default_name), as the job reads them
    (verbs._chosen): None where they give none, or are refused, which the job then says."""
    from claude_vm.fleet import overrides

    try:
        given = overrides.run_values(words if isinstance(words, list) else (), secrets=(), environ=environ)
    except overrides.Refused:
        return None
    named = given.get(DEFAULT_NAME)
    return named if isinstance(named, str) and named else None


class Opened:
    """The service's Fleet (main.Fleet) over the fleet at home and the status reads store keeps, whose documents
    documents reads, answering as main.Unopened while home holds no fleet's record this program reads: each host's
    settings for a status read, worked out with no vault (card L46j); the approvals list given the opt-in, the machines
    unread and each one's state; a machine's address None only where it is gone; a change of the home's files or a new
    read that succeeded seen at each poll."""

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
        self.missed: dict[str, bool] = {}
        self.kept: Mapping[str, object] = {}
        self._seen: tuple[object, ...] | None = None
        self.open, self._seeded, self._refused = False, False, ""

    async def hosts(self) -> Sequence[str] | None:
        import asyncio

        return await asyncio.to_thread(self._hosts)

    def _hosts(self) -> tuple[str, ...] | None:
        from claude_vm.fleet import hosts
        from claude_vm.hosts import model

        if not self._opened():
            return None
        try:
            folders = hosts.Layout(self.home, self.environ).folders()
        except hosts.Refused:
            return None
        return tuple(name for name in folders if not model.name_refusal(name))

    async def fresh(self) -> Mapping[str, Mapping[str, object]]:
        """Each host's settings for a status read, by the host, as status_given.settings works them out with no vault
        (card L46j), the listed machines' too where machines.yml lists one, each with the run's options and the names
        of its VMs another host holds too as held last (twins); a host whose cannot be worked out handed its refusal,
        which its read says as its one line; main.UNOPENED while home holds no fleet's record."""
        import asyncio

        from claude_vm.control.service import main

        found = await asyncio.to_thread(self._fresh)
        if found is None:
            raise api.Refused(main.UNOPENED)
        return found

    def _fresh(self) -> dict[str, Mapping[str, object]] | None:
        from claude_vm.cli import status_given, status_inputs
        from claude_vm.control.job import status_read
        from claude_vm.fleet import hosts as layout
        from claude_vm.fleet import overrides, paths

        hosts = self._hosts()
        if hosts is None:
            return None
        listed = (status_inputs.LISTED,) if status_inputs.lists(self.home) else ()
        named = [name for each in self.held.values() for name in {one.name for one in each}]
        found: dict[str, Mapping[str, object]] = {}
        for host in (*hosts, *listed):
            twins = {one.name for one in self.held.get(host, ()) if named.count(one.name) > 1}
            try:
                settings = status_given.settings(self.home, host, environ=self.environ, twins=twins)
            except (status_inputs.Refused, layout.Refused, overrides.Refused, paths.Refused) as refused:
                settings = status_given.refused(str(refused))
            found[host] = {**settings, status_read.OPTS: status_given.opts("")}
        return found

    async def layer(self, kept: Mapping[str, object]) -> Mapping[str, object]:
        import asyncio

        from claude_vm.control import layer

        opened = await asyncio.to_thread(self._opened)
        return await asyncio.to_thread(layer.of, self.home if opened else None, kept, self.environ)

    async def own(self) -> Mapping[str, object]:
        import asyncio

        from claude_vm.control import layer

        opened = await asyncio.to_thread(self._opened)
        return await asyncio.to_thread(layer.own, self.home if opened else None, self.environ)

    async def files(self) -> Mapping[str, object]:
        """layer.files at the home where a fleet is opened, with the names of each host's VMs its newest read that
        landed found (refresh), a host none landed, or whose newest read said a VM unread none holds (missed), left
        out, as every host where the store cannot be read (card L46r; review 713's M-a)."""
        import asyncio

        from claude_vm.control import layer

        opened = await asyncio.to_thread(self._opened)
        held: Mapping[str, tuple[Found, ...]]
        try:
            held = await self.refresh() if opened else {}
        except OSError:
            held = {}
        vms = {host: [one.name for one in found] for host, found in held.items() if not self.missed.get(host)}
        return await asyncio.to_thread(layer.files, self.home if opened else None, self.environ, vms)

    async def folder(self) -> Mapping[str, str]:
        import asyncio

        from claude_vm.control import layer

        opened = await asyncio.to_thread(self._opened)
        if not opened and (self._refused or await asyncio.to_thread(self._held)):
            why = self._refused.removeprefix("error: ") or "it holds no fleet.json"
            raise layer.Unread(f"the fleet's record cannot be read ({why})")
        return await asyncio.to_thread(layer.folder, self.home if opened else None)

    async def handed(self) -> int | None:
        """When home's fleet's record, naming a controller with no hand-over under way, was written: its fleet.json's
        time, the whole second after; None where it names none or is not read."""
        import asyncio

        return await asyncio.to_thread(self._handed)

    def _handed(self) -> int | None:
        import math

        from claude_vm.fleet import record

        try:
            held = record.read(self.home)
            written = record.path(self.home).stat().st_mtime
        except (record.Refused, OSError):
            return None
        if held is None or held.controller == record.NONE or held.handing_over is not None:
            return None
        return math.floor(written) + 1

    def _held(self) -> bool:
        from claude_vm.fleet import paths

        return paths.fleet_dir(self.home).exists()

    async def machines(self, verb: str, arguments: Mapping[str, object]) -> Sequence[Machine]:
        """The machines a request of verb names, each whole, in its order, of the host the service named for its run
        (HOSTED) where it named one: a whole deploy's every machine there, and a nameless deploy's the default VM
        (vm_default_name, its run's --set over the host's, as the job reads it: verbs._chosen), which it acts on."""
        from claude_vm.control.job.verbs import HOSTED
        from claude_vm.control.service import approvals

        held = await self.refresh()
        hosted = arguments.get(HOSTED)
        named = arguments.get(NAMES)
        every = [one for host in sorted(held) if hosted in (None, host) for one in held[host]]
        if approvals.whole(verb, arguments):
            return [approvals.Machine(one.name, one.identity, one.vmid) for one in every]
        if verb == DEPLOY and not named:
            default = _run_default(arguments.get("set"), self.environ)
            if default is None:
                default = await self._setting(DEFAULT_NAME, hosted if isinstance(hosted, str) else None)
            named = [default] if isinstance(default, str) and default else None
        if not isinstance(named, list):
            return ()
        return [
            approvals.Machine(one.name, one.identity, one.vmid) for name in named for one in every if one.name == name
        ]

    async def whereabouts(self, arguments: Mapping[str, object]) -> approvals.Placed:
        """Where a destroy's names its machines lack may be (approvals.Placed), from the machines as machines() last
        held them and the fleet's machines.yml, one it cannot read listing none (card L88, review 728's M1)."""
        from claude_vm.control.job.verbs import HOSTED
        from claude_vm.control.service import approvals
        from claude_vm.fleet import machines

        hosted = arguments.get(HOSTED)
        host = hosted if isinstance(hosted, str) else ", ".join(sorted(self.held))
        others = [self.held[name] for name in sorted(self.held) if isinstance(hosted, str) and name != hosted]
        vms = [one.name for name in sorted(self.held) for one in self.held[name]]
        try:
            listed = frozenset(one.name for one in machines.load(self.home, vms=vms))
        except (ValueError, OSError):
            listed = frozenset()
        return approvals.Placed(host, frozenset(one.name for each in others for one in each), listed)

    async def approving(self) -> approvals.Fleet:
        import asyncio

        from claude_vm.control.service import approvals

        if not await asyncio.to_thread(self._opened):
            return approvals.UNREAD
        app = await self._setting(APP)
        if not isinstance(app, bool):
            return approvals.UNREAD
        held = await self.refresh()
        states: dict[str, str] = {}
        for one in (one for host in sorted(held) for one in held[host]):
            states[one.name] = one.state if states.get(one.name, one.state) == one.state else ""
        return approvals.Fleet(app, None, states)

    async def agents_cap(self) -> int:
        return await self._whole(CAP)

    async def code_seconds(self) -> int:
        return await self._whole(CODE_SECONDS)

    async def minted(self) -> Sequence[str] | None:
        if await self.hosts() is None:
            return None
        held = await self.refresh()
        app = await self._setting(APP)
        if app is not True:
            return None if app is None else ()
        return sorted({one.identity for host in held for one in held[host]})

    async def renewing(self) -> Facts:
        """What a renewal reads of the fleet beyond its layer: each machine found running, by its name and identity,
        with its place (place, None where it has none), and each an agent made, running or not; none while no fleet is
        opened."""
        from claude_vm.control.job import github
        from claude_vm.control.service import approvals

        if await self.hosts() is None:
            return github.UNREAD
        held = await self.refresh()
        every = [one for host in sorted(held) for one in held[host]]
        running = [one for one in every if one.state == approvals.RUNNING]
        listed = tuple((one.name, one.identity, self.place(one.identity)) for one in running)
        return github.Facts(listed, tuple(one.identity for one in every if one.by_agent))

    async def github_auth(self) -> bool:
        """Whether the fleet signs gh in on its VMs (github_auth), so that a renewal of the controller's GitHub login
        has a use: so too where it cannot be read."""
        return await self._setting(GITHUB_AUTH) is not False

    def seeded(self, host: str) -> bool:
        """Whether host takes the seed route; so too where its settings cannot be read, the base template then held
        exclusively; none while no fleet is opened."""
        return self._opened() and self._read(ROUTE, host, self.kept) in (SEED, None)

    def address(self, machine: str) -> str | None:
        found = [one.address for host in sorted(self.held) for one in self.held[host] if one.name == machine]
        return found[0] if len(found) == 1 and found[0] else None

    def place(self, identity: str) -> dict[str, object] | None:
        """identity's machine where it was found, its record's automation account ("" for none), own repositories (None
        for none) and push, its host's hop from the host's host.yml (its address, its account, vm_ssh_jump else the
        host's own, and port) and the hop's key lines the fleet's folder keeps (fleet/hopkeys.py), never a path, and the
        controller's own OWN_ROWS for it; None where the machine has no address, or the host's host.yml or the
        controller's values cannot be read."""
        from claude_vm.fleet import hopkeys, hosts, overrides, paths

        found = [one for host in sorted(self.held) for one in self.held[host] if one.identity == identity]
        if len(found) != 1 or not found[0].address:
            return None
        one = found[0]
        try:
            fields = hosts.Layout(self.home, self.environ).fields(one.host)
            values = overrides.resolve(self.home, one.host, machine=one.name, environ=self.environ)
        except (hosts.Refused, paths.Refused, ValueError):
            return None
        hop: dict[str, object] = {HOP_ADDRESS: fields.address, HOP_ACCOUNT: fields.jump or fields.ssh_user}
        hop |= {HOP_PORT: fields.ssh_port, HOP_KEYS: list(hopkeys.read(self.home, one.host))}
        own = {row: _own(values[row].value) for row in OWN_ROWS}
        found = {HOST: one.host, NAME: one.name, ADDRESS: one.address, VMID_KEY: one.vmid, AUTOMATION: one.automation}
        recorded = {REPOSITORIES: None if one.repositories is None else list(one.repositories), PUSH: one.push}
        return {**found, **recorded, **hop, **own}

    def listed(self, identity: str) -> dict[str, object] | None:
        """identity's machine as the fleet's machines.yml lists it (card L20f): its name, address, the account a proof
        logs in as (its automation account where it opts in, else its user), port (the SSH port where it gives none),
        and the person's account and vm_projects_dir, the read job's line's words (card L84), or, where the machine's
        settings cannot be read, why (unresolved) in its place; None where it lists none of that identity."""
        from claude_vm.control.job.reach import SSH_PORT
        from claude_vm.fleet import machines, overrides, paths
        from claude_vm.ssh import runner
        from claude_vm.text import one_line

        vms = [one.name for host in sorted(self.held) for one in self.held[host]]
        try:
            every = machines.load(self.home, vms=vms)
        except (ValueError, OSError):
            return None
        found = [one for one in every if runner.listed_identity(one.name) == identity]
        if len(found) != 1:
            return None
        one = found[0]
        user = machines.AUTOMATION if one.automation else one.user
        place = {"name": one.name, "address": one.address, "user": user, "port": one.port or SSH_PORT}
        place["person"] = one.user
        try:
            values = overrides.resolve(self.home, overrides.ADOPTED, machine=one.name, environ=self.environ)
        except (overrides.Refused, paths.Refused, ValueError, OSError) as error:
            return {**place, "unresolved": one_line(str(error) or type(error).__name__, 300)}
        return {**place, "projects": str(values["vm_projects_dir"].value or "")}

    async def relist(self, text: str) -> str:
        """text, a computer's machines.yml (card L69), made the fleet's copy here: _relist's."""
        import asyncio

        return await asyncio.to_thread(self._relist, text)

    async def listed_digest(self) -> str:
        """The SHA-256 of the fleet's machines.yml as an export carries it (export.listed_digest), "" where there is
        none or it is not read: what the retire's hold answers beside the hand-back's digest (review 746's L5)."""
        import asyncio

        from claude_vm.fleet import export

        try:
            return await asyncio.to_thread(export.listed_digest, self.home)
        except (ValueError, OSError):
            return ""

    async def widens(self, text: str) -> tuple[str, ...]:
        """The machines text, a computer's machines.yml, would give a party the fleet's copy does not (controls.widened,
        card L44c): none where no fleet is opened or the reader takes text not, which relist refuses."""
        import asyncio

        return await asyncio.to_thread(self._widens, text)

    def _widens(self, text: str) -> tuple[str, ...]:
        import functools

        from claude_vm.control.service import controls
        from claude_vm.fleet import machines, overrides, paths

        if not self._opened():
            return ()
        vms = [one.name for host in sorted(self.held) for one in self.held[host]]
        layers = functools.partial(overrides.read, self.home, environ=self.environ)
        given = dataclasses.replace(self.home, handed=paths.Handed(text, "", "", layers))
        try:
            new = machines.load(given, vms=vms)
        except (ValueError, OSError):
            return ()
        try:
            old = machines.load(self.home, vms=vms)
        except (ValueError, OSError):
            old = ()
        return controls.widened(old, new)

    def _relist(self, text: str) -> str:
        """text written as the fleet's machines.yml where the reader takes it, held apart from the VMs the reads hold as
        listed() holds it: its SHA-256 in hex. Refused where no fleet is opened (controls.UNOPENED), the reader refuses
        it or it is past what a job is handed (controls.UNLISTED, the reason said), or the copy is a link
        (controls.LINKED), the copy then as it was."""
        import functools
        import hashlib

        from claude_vm import store as atomic
        from claude_vm.control import layer
        from claude_vm.control.service import controls
        from claude_vm.fleet import machines, overrides, paths
        from claude_vm.text import one_line

        if not self._opened():
            raise api.Refused(controls.UNOPENED)
        path = paths.fleet_dir(self.home) / machines.FILE
        if len(text.encode()) > layer.EACH_MOST:
            raise api.Refused(controls.UNLISTED, said=f"{machines.FILE} holds more than a job is handed")
        vms = [one.name for host in sorted(self.held) for one in self.held[host]]
        layers = functools.partial(overrides.read, self.home, environ=self.environ)
        given = dataclasses.replace(self.home, handed=paths.Handed(text, "", "", layers))
        try:
            machines.load(given, vms=vms)
        except (ValueError, OSError) as refusal:
            why = str(refusal).removeprefix("error: ")
            said = one_line(machines.FILE.join(why.split(str(path))), 400)
            raise api.Refused(controls.UNLISTED, said=said) from None
        if path.is_symlink():
            raise api.Refused(controls.LINKED)
        atomic.replace(path, text, paths.FILE_MODE, encoding="utf-8")
        return hashlib.sha256(text.encode()).hexdigest()

    def holds(self, identity: str) -> bool | None:
        """Whether identity's machine is the fleet's: True where a read that landed its host lists it, False where a
        read landed every host the home holds, none lists it and none said a VM unread that is not held (missed), None
        where that is not known."""
        if any(one.identity == identity for each in self.held.values() for one in each):
            return True
        hosts = self._hosts()
        known = hosts and set(hosts) <= set(self.held) and not any(self.missed.get(host) for host in hosts)
        return False if known else None

    def took(self, identity: str) -> None:
        """identity kept as taken in the fleet's folder (fleet/taken.py)."""
        from claude_vm.fleet import taken

        taken.keep(self.home, identity)

    def untook(self, identity: str) -> None:
        """identity kept no more as taken in the fleet's folder (fleet/taken.py): a destroy's deleted VM (card L46r)."""
        from claude_vm.fleet import taken

        taken.drop(self.home, identity)

    def taken_kept(self, identity: str) -> bool:
        """Whether identity is kept as taken in the fleet's folder, read from it now (fleet/taken.py)."""
        from claude_vm.fleet import taken

        return identity in taken.read(self.home)

    def road(self, machine: str) -> dict[str, object] | None:
        """machine, by its name, where the newest read found it once: its name, identity, address ("" where it had
        none), state, the account it is reached as (vm_user for its host and it), and what its record keeps switched
        off; None where not, or where that account cannot be read."""
        from claude_vm.fleet import overrides

        found = [one for host in sorted(self.held) for one in self.held[host] if one.name == machine]
        if len(found) != 1:
            return None
        one = found[0]
        try:
            user = overrides.resolve(self.home, one.host, machine=one.name, environ=self.environ)["vm_user"].value
        except ValueError:
            return None
        road = {NAME: one.name, "identity": one.identity, ADDRESS: one.address, "state": one.state, "user": str(user)}
        return {**road, SWITCHED_OFF: list(one.switched_off)}

    async def changed(self) -> None:
        import asyncio

        while True:
            seen = await self._stamp()
            if seen != self._seen:
                await self.refresh()
                self._seen = seen
                return
            await asyncio.sleep(self.poll)

    async def refresh(self) -> dict[str, tuple[Found, ...]]:
        """The machines held again from the newest read that landed each host the home holds, the first time from each
        of the LOOKBACK newest reads that landed it (folded), so each keeps the last address any of them gave, and one
        none of them landed is gone; none where no fleet is opened, kept where the home's hosts cannot be read."""
        from claude_vm.control.job import status_read
        from claude_vm.control.service import settings

        self.kept = await self.store.read(settings.kept)
        hosts = await self.hosts()
        if hosts is None and not self.open:
            self.held.clear()
            self.missed.clear()
            self._seeded = False
            return self.held
        reads = await self.store.read(status_read.reads)
        landed = await self.documents.landed(reads, every=not self._seeded)
        if hosts is not None:
            self.held, self._seeded = folded(self.held, landed, hosts), True
            newest = {host: unread(each[0]) for host, each in landed.items() if each}
            self.missed.update({host: _missed(said, self.held.get(host, ())) for host, said in newest.items()})
        return self.held

    def _opened(self) -> bool:
        """Whether home holds a fleet's record this program reads (fleet/record.py's read), a refusal said once on the
        service's log."""
        from claude_vm.fleet import record

        try:
            self.open, self._refused = record.read(self.home) is not None, ""
        except record.Refused as refused:
            if str(refused) != self._refused:
                print(f"{names.SERVICE}: fleet: {refused}", file=sys.stderr)
            self.open, self._refused = False, str(refused)
        return self.open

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

        from claude_vm.control.service import settings

        self.kept = await self.store.read(settings.kept)
        return await asyncio.to_thread(self._read, name, host, self.kept)

    def _read(self, name: str, host: str | None, kept: Mapping[str, object]) -> object:
        """name's value for host from the fleet's layer (control/layer.py), kept over the home's files, host's alone
        read; None where it cannot be read."""
        from claude_vm.control import layer

        try:
            given = layer.of(self.home, kept, self.environ, () if host is None else (host,))
            return layer.resolved(given, host, environ=self.environ)[name].value
        except (layer.Unread, KeyError):
            return None

    async def _whole(self, name: str) -> int:
        from claude_vm.fleet import registry

        value = await self._setting(name)
        if type(value) is int:
            return value
        default = registry.row(name).default
        return default if isinstance(default, int) else 0
