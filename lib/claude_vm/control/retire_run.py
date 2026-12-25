"""aw control --retire at the person's computer (card L25c, §16.11), from a client (client/remote.py) and from a record
at none (bootstrap.py): the plan said, the fleet's ID typed, then retire.py's retired over the held controller
(client/bridged.py's Bridged), each host's administrator (retire_hosts.Admin) and this computer (Here, the adopted
machines by retire_machines.py's acts: card L25e); --give-up and rekey, retire.py's given_up and rekeyed over Bridged;
each a run with its record and text log."""

from __future__ import annotations

import dataclasses
import functools
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from ..fleet import record as records
from ..guest import keys as ssh_keys
from ..schema import printer
from ..schema.words import EXITS, Line
from ..text import one_line
from . import retire

if TYPE_CHECKING:
    from ..fleet import mark as marks
    from ..fleet.opened import Host
    from ..fleet.paths import Home
    from ..runs.attached import Context
    from ..secret import Secret
    from . import retire_machines
    from .client import bridged, state
    from .retire_hosts import Admin

MATTER: Final = "vm"
GIVE_UP: Final = "give_up"
ALONE: Final = "error: --retire takes no other option but --give-up: nothing was asked"
GIVE_UP_ALONE: Final = "error: --give-up gives up a retire, so it goes with --retire alone: nothing was asked"
NO_TERMINAL: Final = (
    "error: control --retire asks you to type the fleet's ID at a terminal, and standard input is none: nothing was"
    " asked of any machine"
)
LIST_STEP: Final = "listing of the fleet's VMs"
PLAN: Final = (
    "The retire gives the fleet {fleet} back to this computer from the control VM {controller}. To this computer: the"
    " fleet's secrets and every VM's host key, in a hand-back sealed to this computer's key, which waits for a person's"
    " approval at the controller's page, or at this terminal where its approvals_cli names this computer. Each VM gets"
    " your keys from vm_ssh_public_keys back, proved by your login, before the control VM's key is taken out: {vms}."
    " Lost: the controller's devices, passkeys and page sessions, the approvals waiting, its GitHub login, its"
    " schedule, its audit trail and its jobs' history. Deleted: the control VM and its tailnet device, and each host's"
    " token made again, so that no copy of the control VM opens anything."
)
PLAN_LISTED: Final = (
    "The retire of the control VM {controller} is past its record: the fleet {fleet} is this computer's, and the"
    " control VM's key is still to be taken out of {vms}; then each host's token is made again and the control VM"
    " deleted."
)
PLAN_CLOSING: Final = (
    "The retire of the control VM {controller} has taken its key out of every VM of the fleet {fleet}: each host's"
    " token is still to be made again and the control VM deleted, with its tailnet device."
)
NONE_LISTED: Final = "none, as the fleet's pools hold no VM"
PLAN_ALONE: Final = (
    "The retire gives the fleet {fleet}, of machines alone, back to this computer from the controller {controller}. To"
    " this computer: the fleet's secrets, in a hand-back sealed to this computer's key, which waits for a person's"
    " approval at the controller's page, or at this terminal where its approvals_cli names this computer. Each machine"
    " named below whose marker names the controller has your login to it proved, then its marker set to none and the"
    " controller's key taken out. Lost: the controller's devices, passkeys and page sessions, the approvals waiting,"
    " its GitHub login, its schedule, its audit trail and its jobs' history. Deleted: the controller's tailnet device"
    " alone. The fleet has no Proxmox host, so no pool's mark or host's token is changed, and nothing of the machine"
    " the controller runs on is deleted: the retire says last what is left there for you to remove."
)
PLAN_LISTED_ALONE: Final = (
    "The retire of the controller {controller} is past its record: the fleet {fleet}, of machines alone, is this"
    " computer's, and the controller's key is still to be taken out of {vms}; then its tailnet device is deleted, and"
    " what is left on its machine said."
)
PLAN_CLOSING_ALONE: Final = (
    "The retire of the controller {controller} has taken its key out of every machine of the fleet {fleet}, of machines"
    " alone: its tailnet device is still to be deleted, and what is left on its machine said."
)
UNMARKED_ALONE: Final = (
    "The fleet has no Proxmox host, so no pool's mark named the controller {controller}: its record alone did, and"
    " names none now."
)
TOKENS_ALONE: Final = (
    "No host's token is made again: the fleet has no Proxmox host, so the retired controller held no token of one."
)
ON_PLAN: Final = (
    "The controller {controller} runs on your machine, not on a Proxmox host: nothing of that machine is deleted but"
    " its tailnet device, whatever this plan says of a control VM, and the retire says last what is left there for you"
    " to remove."
)
UNRECORDED_ALONE: Final = (
    "No record of the controller's machine is kept here ({record}), so the retire cannot name it: remove the controller"
    " yourself where it runs, and its device from your tailnet."
)
MACHINES: Final = "The fleet's adopted machines, as machines.yml lists them:"
TWICE_ONE: Final = (
    "error: the fleet's pool on {host} lists two VMs named {name}, in any case, and a retire takes each VM once by its"
    " name: rename or remove one, then run {retire} again; nothing was handed back or changed"
)
TWICE: Final = (
    "error: a VM named {name} is in the fleet's pool on {first} and on {host}, and a retire takes each VM once by its"
    " name: rename or remove one, then run {retire} again; nothing was handed back or changed"
)
ASKED: Final = "Type the fleet's ID, {fleet}, to retire the controller {controller} (anything else stops here)"
DECLINED: Final = "Nothing was retired: what was typed is not the fleet's ID, {fleet}."
NO_FOLDER: Final = "this computer holds no client folder for the controller {controller} ({why})"
PROMPT: Final = "The controller's passphrase: "
AGENT: Final = (
    "error: control --retire and rekey are a person's, at their own computer, never an agent's: nothing was asked"
)
NO_PASSPHRASE: Final = (
    "error: control rekey reads the controller's passphrase at a terminal, and standard input is none: nothing was sent"
)


@dataclasses.dataclass
class Made:
    """The retire's parties for one run, and what closes what they opened."""

    held: retire.Held
    admin: retire.Admin
    over: Here
    close: Callable[[], None]
    alone: bool = False


Parts = Callable[["Context", "Home", retire.Plan, Mapping[str, str], Callable[[str], None]], Made]


class _Unreached:
    """retire.Held where this computer holds no client folder for the retired controller: each act refused, said."""

    def __init__(self, why: str) -> None:
        self.why = why

    def _refused(self) -> retire.Refused:
        return retire.Refused(f"error: {self.why}")

    async def hold(self) -> retire.Hold:
        raise self._refused()

    async def still(self) -> None:
        raise self._refused()

    async def synced(self) -> str:
        raise self._refused()

    async def handed_back(self) -> Path:
        raise self._refused()

    async def keyed(self, vm: str) -> retire.Keyed:
        raise self._refused()

    async def told(self) -> str:
        raise self._refused()

    async def given_up(self, rekey: bool) -> bool:
        raise self._refused()


class Here:
    """retire.Over at this computer over places, each host of the fleet: the plan's VMs listed as each host's
    administrator before the import (planned), each host opened as a run opens it after it (the import's vault), and
    machines.proved, listed and unkeyed across them, each machines.Refused a retire.Refused (review 665's M3), naming
    again as the run that goes on (the take-over's, card L25d); the adopted machines machines.yml or the export's copy
    lists, by retire_machines.py's acts, the vault opened by vault_key once imported (cards L25e, L98)."""

    def __init__(
        self,
        ctx: Context,
        home: Home,
        plan: retire.Plan,
        places: Sequence[Any],
        admin: Admin,
        environ: Mapping[str, str],
        again: Line = retire.RETIRE,
        vault_key: Callable[[], Secret] | None = None,
    ) -> None:
        import contextlib

        self.ctx, self.home, self.plan, self.places, self.admin = ctx, home, plan, tuple(places), admin
        self.again, self.vault_key = again, vault_key
        self.left_whole: list[str] = []
        self.environ = dict(environ)
        self.stack = contextlib.ExitStack()
        self.hosts: list[Host] = []

    def close(self) -> None:
        self.stack.close()
        self.hosts.clear()

    async def planned(self) -> tuple[str, ...]:
        """Every VM the fleet's pools own now, read as each host's administrator: what the plan retires. Refused,
        TWICE, where two hosts' pools list one name, TWICE_ONE where one pool does twice (record.Retiring takes each
        once)."""
        import asyncio

        names: list[str] = []
        first: dict[str, str] = {}
        for place in self.places:
            client = await self.admin.client(place, LIST_STEP)
            for name in await asyncio.to_thread(self._listed_as, place, client):
                if name.casefold() in first:
                    named = {"name": name, "first": first[name.casefold()], "host": place.host}
                    shown = TWICE_ONE if named["first"] == place.host else TWICE
                    said = printer.said(shown, {**named, "retire": self.again})
                    raise retire.Refused(said, EXITS["refused"])
                first[name.casefold()] = place.host
                names.append(name)
        return tuple(names)

    def _listed_as(self, place: Any, client: Any) -> tuple[str, ...]:
        from ..fleet import opened, secrets
        from ..secret import Secret

        entry = secrets.entry("token", host=place.host)
        try:
            host = opened.connect(
                place.home, place.reached, place.values, environ=self.environ, vault={entry: Secret("-")}
            )
        except (opened.Refused, ValueError) as refused:
            raise retire.Refused(_sentence(refused)) from None
        host.client.close()
        return _listed(dataclasses.replace(host, client=client), self.again)

    async def _opened(self) -> list[Host]:
        import asyncio

        if not self.hosts:
            for place in self.places:
                self.hosts.append(self.stack.enter_context(await asyncio.to_thread(self._open, place)))
        return self.hosts

    def _open(self, place: Any) -> Any:
        """place's host opened as a run opens it (engine/fleet.py's open_for_run): retire.Refused where it is not."""
        import contextlib

        from ..engine import fleet
        from ..fleet import sealed

        try:
            return fleet.open_for_run(self.home, place.reached, (), self.environ, aside=contextlib.nullcontext)
        except (fleet.Refused, sealed.Refused, ValueError) as refused:
            raise retire.Refused(_sentence(refused)) from None

    def first(self) -> Host:
        """The current host, for the tailnet's API (release.api_of), opened here where no step of this run opened the
        hosts, as a run begun with the list empty (review 742's H1): the import's vault holds its keys."""
        if not self.hosts:
            for place in self.places:
                self.hosts.append(self.stack.enter_context(self._open(place)))
        if not self.hosts:
            raise retire.Refused("error: the fleet's hosts are opened after the hand-back's import alone")
        return self.hosts[0]

    async def imported(self, export: Path) -> retire.Imported:
        import asyncio

        from .client import handback

        return await asyncio.to_thread(handback.imported, self.home, self.plan.controller, export, self.environ)

    async def listed(self) -> tuple[str, ...]:
        import asyncio

        names: list[str] = []
        for host in await self._opened():
            names.extend(await asyncio.to_thread(_listed, host, self.again))
        return tuple(names)

    def _own_machines(self) -> tuple[str, ...]:
        from ..fleet import machines as listed_machines
        from . import retire_machines

        try:
            return retire_machines.listed_names(self.home)
        except listed_machines.Refused as refused:
            raise retire.Refused(_sentence(refused)) from None

    def _joined_text(self) -> str:
        """The controller's machines.yml the import kept in retire.json (retire.JOINED), "" where none."""
        text = retire._kept(self.home, self.plan.controller).get(retire.JOINED)
        return text if isinstance(text, str) else ""

    def _joined(self, vms: Sequence[str] | None = None) -> tuple[str, ...]:
        """The machines only the imported export's machines.yml lists (review 729's M2), read with the plan's VMs before
        the record, or vms (the take-over's: review 748's L1), the record's list holding machines too (review 746's L6),
        but those this computer's has listed since (retire.MINE: review 746's H2); retire.Refused, JOINED_UNREAD."""
        from ..fleet import machines as listed_machines
        from . import retire_machines

        try:
            vms = vms if vms is not None else self.plan.vms if self.plan.stage == retire.FRESH else ()
            found = retire_machines.export_names(self.home, self._joined_text(), vms)
        except listed_machines.Refused as refused:
            filled = {"why": one_line(str(refused), 300).removeprefix("error: ").rstrip("."), "retire": self.again}
            filled |= {"give_up": Line("control", {"retire": True, GIVE_UP: True}, host_flag="")}
            filled |= {"control": Line("control", {}, host_flag="")}
            raise retire.Refused(printer.said(retire_machines.JOINED_UNREAD, filled)) from None
        kept = retire._kept(self.home, self.plan.controller).get(retire.MINE)
        mine = {each.casefold() for each in kept if isinstance(each, str)} if isinstance(kept, list) else set()
        own = {each.casefold() for each in self._own_machines()}
        listed = [name for name in found if name.casefold() in own and name.casefold() not in mine]
        if listed:
            retire._keep(self.home, self.plan.controller, **{retire.MINE: [*sorted(mine), *listed]})
        held = own | mine | {name.casefold() for name in listed}
        return tuple(name for name in found if name.casefold() not in held)

    def _listed_machines(self) -> tuple[str, ...]:
        return (*self._own_machines(), *self._joined())

    async def adopted(self, taking: bool = False) -> tuple[retire_machines.Judged, ...]:
        """Each machine machines.yml lists judged before the yes by its marker, read as the person with no vault
        (retire_machines.judged, the take-over's words where taking)."""
        import asyncio

        from . import retire_machines

        names = await asyncio.to_thread(self._own_machines)
        async with retire_machines.reached(self.ctx, self.home, names, self.environ, None) as found:
            return await retire_machines.judged(found, self.plan.fleet, self.plan.controller, taking=taking)

    async def joined(
        self, taking: bool = False, held: bool = False, *, vms: Sequence[str] | None = None
    ) -> retire.Joined:
        """Each machine only the export's machines.yml lists judged after the import (review 729's M2): one not reached
        goes on a take-over's list, its way off said (review 746's H3); a retire is refused, UNJOINED (UNJOINED_HELD
        once held), nothing recorded; one this computer last sent and removed since is left, said (review 748's H2). A
        take-over whose export's list is not read goes on without it (_unread, review 748's L2)."""
        import asyncio

        from . import retire_machines

        try:
            names = await asyncio.to_thread(self._joined, vms)
        except retire.Refused as refused:
            if not taking:
                raise
            return await asyncio.to_thread(self._unread, refused)
        if not names:
            return retire.Joined()
        text = await asyncio.to_thread(self._joined_text)
        removed = await asyncio.to_thread(self._removed, names)
        async with retire_machines.reached(self.ctx, self.home, names, self.environ, None, text) as found:
            judged = await retire_machines.judged(found, self.plan.fleet, self.plan.controller, taking=taking)
        off = retire_machines.UNREACHED
        gone = {each.name for each in judged if each.way == off and each.name.casefold() in removed}
        judged = tuple(each for each in judged if each.name not in gone)
        unreached = [each for each in judged if each.way == retire_machines.UNREACHED]
        if unreached and not taking:
            one = len(unreached) == 1
            why = "; ".join(f"{each.name}: {each.why}" for each in unreached)
            filled = {"names": ", ".join(each.name for each in unreached), "why": why, "retire": self.again}
            filled |= {"them": "it" if one else "them", "their": "its" if one else "their"}
            deploy = Line("deploy", {"names": [each.name for each in unreached]}, host_flag="")
            filled |= {"give_up": Line("control", {"retire": True, GIVE_UP: True}, host_flag=""), "deploy": deploy}
            sentence = retire_machines.UNJOINED_HELD if held else retire_machines.UNJOINED
            raise retire.Refused(printer.said(sentence, filled))
        way = {each.name: retire_machines.way_off(each.name) for each in unreached}
        said = tuple(" ".join(filter(None, (each.said, way.get(each.name, "")))) for each in judged)
        left = tuple(printer.said(retire_machines.REMOVED_HERE, {"name": name}) for name in sorted(gone))
        listed = tuple(each.name for each in judged if each.on_list)
        passed = tuple(each.name for each in judged if not each.on_list)
        return retire.Joined((retire_machines.JOINED, *said, *left), listed, passed)

    def _unread(self, refused: retire.Refused) -> retire.Joined:
        """The take-over's way past an export's machines.yml it does not read, which no run imports again: JOINED kept
        empty, so no later step reads it, and TAKEN_UNREAD said (review 748's L2)."""
        from . import retire_machines

        retire._keep(self.home, self.plan.controller, **{retire.JOINED: ""})
        why = one_line(refused.sentence, 300).removeprefix("error: ")
        return retire.Joined((printer.said(retire_machines.TAKEN_UNREAD, {"why": why}),))

    def _removed(self, names: Sequence[str]) -> set[str]:
        """Those of names (the export's alone) that the machines.yml this computer last sent the controller listed
        (bootstrap.sent_last), in any case: this computer's own removals since (review 748's H2); none where unread."""
        from ..fleet import machines as listed_machines
        from . import bootstrap, retire_machines

        try:
            sent = retire_machines.export_names(self.home, bootstrap.sent_last(self.home))
        except listed_machines.Refused:
            return set()
        return {each.casefold() for each in names} & {each.casefold() for each in sent}

    def _key(self) -> Secret | None:
        """The vault's key once imported; retire.Refused where it is not opened (review 729's L2)."""
        from ..fleet import sealed

        try:
            return self.vault_key() if self.vault_key is not None else None
        except (sealed.Refused, ValueError) as refused:
            raise retire.Refused(_sentence(refused)) from None

    async def proved(self, vms: Sequence[str]) -> tuple[retire.Proof, ...]:
        import asyncio

        from . import machines, retire_machines

        adopted, vms = retire_machines.among(vms, await asyncio.to_thread(self._listed_machines))
        key = await asyncio.to_thread(self._key) if adopted else None
        text = await asyncio.to_thread(self._joined_text)
        async with retire_machines.reached(self.ctx, self.home, adopted, self.environ, key, text) as reached:
            found: dict[str, retire.Proof] = {each.name: each for each in await retire_machines.proved(reached)}
        for host in await self._opened():
            pending = [name for name in vms if name not in found]
            proofs = await machines.proved(self.ctx, host, pending) if pending else ()
            found |= {each.name: each for each in proofs if not each.gone}
        return tuple(found.get(name, retire.Proof(name, gone=True)) for name in (*adopted, *vms))

    async def unkeyed(
        self, vms: Sequence[str], keys: Sequence[ssh_keys.Key], done: Callable[[str], None]
    ) -> tuple[str, ...]:
        import asyncio

        from . import retire_machines

        adopted, pending = retire_machines.among(vms, await asyncio.to_thread(self._listed_machines))
        passed = await asyncio.to_thread(self._passed)
        told = list(await self._finished(adopted, keys, done) if adopted or passed else ())
        was = await asyncio.to_thread(self._machines_kept)
        for name in [name for name in pending if name.casefold() in was]:
            await asyncio.to_thread(done, name)
            told.append(retire_machines.GONE.format(name=name))
        pending = [name for name in pending if name.casefold() not in was]
        hosts = await self._opened() if pending else []
        for host in hosts:
            here = {name.casefold() for name in await asyncio.to_thread(_listed, host, self.again)}
            mine = [name for name in pending if name.casefold() in here]
            pending = [name for name in pending if name not in mine]
            told.extend(await self._unkeyed(host, mine, keys, done))
        if pending and not hosts:
            for name in pending:
                await asyncio.to_thread(done, name)
                told.append(retire_machines.GONE.format(name=name))
        elif pending:
            told.extend(await self._unkeyed(hosts[0], pending, keys, done))
        return tuple(told)

    async def _finished(
        self, names: Sequence[str], keys: Sequence[ssh_keys.Key], done: Callable[[str], None]
    ) -> tuple[str, ...]:
        """Step 8 for the adopted machines names (retire_machines.finished), those left whole kept for refused, a joined
        one's way off said (review 746's H2), and the machines the plan left (_passed) read, each dropped once read or
        said unread (review 737's M1)."""
        import asyncio

        from . import retire_machines

        key = await asyncio.to_thread(self._key)
        readers = await asyncio.to_thread(self._readers)
        named = {"fleet": self.plan.fleet, "controller": self.plan.controller, "key": keys[0], "done": done}
        mine = {name.casefold() for name in names}
        passed = [name for name in await asyncio.to_thread(self._passed) if name.casefold() not in mine]
        text = await asyncio.to_thread(self._joined_text)
        joined = {name.casefold() for name in await asyncio.to_thread(self._joined)}
        async with retire_machines.reached(self.ctx, self.home, [*names, *passed], self.environ, key, text) as reached:
            listed = list(filter(lambda each: each.name.casefold() in mine, reached))
            left = list(filter(lambda each: each.name.casefold() not in mine, reached))
            stopping = self.ctx.stopping.is_set
            more = {"readers": readers, "stopping": stopping, "passed": left, "seen": self._seen, "joined": joined}
            found = await retire_machines.finished(listed, **named, **more)
        self.left_whole[:] = found.refused
        return found.said

    def _passed(self) -> list[str]:
        """The machines the plan left that retire.json keeps (retire.PASSED, review 737's M1) and a machines.yml still
        lists; one listed no more is dropped unread."""
        kept = retire._kept(self.home, self.plan.controller).get(retire.PASSED)
        names = [each for each in kept if isinstance(each, str)] if isinstance(kept, list) else []
        listed = {each.casefold() for each in self._listed_machines()} if names else set()
        for name in [name for name in names if name.casefold() not in listed]:
            self._seen(name)
        return [name for name in names if name.casefold() in listed]

    def _seen(self, name: str) -> None:
        """name, a machine the plan left, dropped from retire.json's PASSED once read."""
        kept = retire._kept(self.home, self.plan.controller).get(retire.PASSED)
        if isinstance(kept, list):
            left = [each for each in kept if isinstance(each, str) and each.casefold() != name.casefold()]
            retire._keep(self.home, self.plan.controller, **{retire.PASSED: left})

    def _machines_kept(self) -> set[str]:
        """The machines the record's list took (retire.ADOPTED in retire.json), each in any case."""
        kept = retire._kept(self.home, self.plan.controller).get(retire.ADOPTED)
        return {each.casefold() for each in kept if isinstance(each, str)} if isinstance(kept, list) else set()

    def refused(self) -> tuple[str, ...]:
        return tuple(self.left_whole)

    def _readers(self) -> tuple[str, ...]:
        """The retired controllers the record names, whose read job's lines step 8 takes out (review 718's M1), never
        an active one's (review 729's L8); none where it is not read."""
        try:
            found = records.read(self.home)
        except records.Refused:
            return ()
        named = found.controllers if found is not None else ()
        return tuple(each.controller for each in named if each.state == records.RETIRED)

    async def _unkeyed(
        self, host: Host, names: Sequence[str], keys: Sequence[ssh_keys.Key], done: Callable[[str], None]
    ) -> tuple[str, ...]:
        from . import machines

        named = {"fleet": self.plan.fleet, "controller": self.plan.controller}
        try:
            return await machines.unkeyed(self.ctx, host, names, keys, done, **named)
        except machines.Refused as refused:
            raise retire.Refused(str(refused)) from None

    async def standalone(self) -> str:
        import asyncio

        from .client import handback

        return await asyncio.to_thread(handback.standalone, self.home)


def _sentence(refused: Exception) -> str:
    return f"error: {one_line(str(refused), 300).removeprefix('error: ')}"


def _listed(host: Host, again: Line = retire.RETIRE) -> tuple[str, ...]:
    from . import machines

    try:
        return machines.listed(host, again)
    except machines.Refused as refused:
        raise retire.Refused(str(refused)) from None


def _found(home: Home, controller: str) -> state.Controller | _Unreached:
    """The client folder this computer holds of controller, or _Unreached where it holds none."""
    from .client import state

    try:
        return state.read(state.folder(home), controller)
    except state.Unenrolled as unenrolled:
        return _Unreached(NO_FOLDER.format(controller=controller, why=unenrolled.why or unenrolled))


def _held(
    home: Home, controller: str, environ: Mapping[str, str], say: Callable[[str], None]
) -> bridged.Bridged | _Unreached:
    """Bridged over the client folder this computer holds of controller (_found), or _Unreached where it holds none."""
    from ..fleet import paths
    from .client import bridged

    found = _found(home, controller)
    if isinstance(found, _Unreached):
        return found
    return bridged.Bridged(found, paths.control_dir(environ), err=sys.stderr, say=say, environ=environ)


class Alone:
    """retire.Admin of a fleet of machines alone (card L95): no pool's mark and no host's token to change, and the
    controller's machine named with what is left there for the person to remove (ON_MACHINE), never deleted, its
    tailnet device deleted by its node's ID through api as retire_hosts.Admin deletes it."""

    def __init__(self, home: Home, api: Callable[[], Any]) -> None:
        self.home, self.api = home, api

    async def unnamed(self, mark: marks.Mark) -> tuple[str, marks.Mark]:
        from ..fleet import mark as marks

        return UNMARKED_ALONE.format(controller=mark.controller), marks.Mark(mark.fleet, marks.NONE)

    async def tokens(self) -> str:
        return TOKENS_ALONE

    async def removed(self) -> str:
        import asyncio

        from . import bootstrap, retire_hosts
        from .client import state

        folder = state.folder(self.home)
        record = folder / bootstrap.RECORD
        try:
            kept = await asyncio.to_thread(bootstrap.recorded, folder)
        except bootstrap.Refused as refusal:
            raise retire.Refused(str(refusal)) from None
        if kept is None:
            return UNRECORDED_ALONE.format(record=record)
        if not kept["host"]:
            return await asyncio.to_thread(retire_hosts.on_machine, self.home, kept, record, self.api)
        vm = retire_hosts.HOSTLESS_VM.format(name=kept["name"], vmid=kept["vmid"], host=kept["host"])
        return f"{vm} {await asyncio.to_thread(retire_hosts._device, kept, record, self.api)}"


def _alone_parts(
    ctx: Context, home: Home, environ: Mapping[str, str], say: Callable[[str], None], again: Line = retire.RETIRE
) -> tuple[Callable[[], Secret], Alone, Admin]:
    """A fleet of machines alone's (card L95): the vault's key by the listed machines' settings (engine/fleet.py's
    alone_key), Alone over the tailnet's API by the fleet opened with no Proxmox host (open_machines), and an
    administrator of no host, each naming again. retire.Refused where those settings are not read."""
    from functools import partial

    from ..engine import fleet as fleets
    from ..engine import release
    from ..fleet import overrides
    from . import retire_hosts

    try:
        values = overrides.resolve(home, overrides.ADOPTED, {}, environ=environ)
    except (overrides.Refused, ValueError) as error:
        raise retire.Refused(_sentence(error), EXITS["refused"]) from None
    key = partial(fleets.alone_key, home, environ, values, terminal=False)

    def api() -> Any:
        from ..fleet import opened, sealed

        try:
            return release.api_of(fleets.open_machines(home, (), environ, key=key()))
        except (opened.Refused, sealed.Refused, ValueError) as error:
            raise retire.Refused(_sentence(error)) from None

    none = retire_hosts.Admin(home, (), retire_hosts.signing_in(ctx), key, api, say=say, again=again)
    return key, Alone(home, api), none


def _alone(ctx: Context, home: Home, plan: retire.Plan, environ: Mapping[str, str], say: Callable[[str], None]) -> Made:
    """The parties of a fleet of machines alone (card L95): Bridged, Alone, and Here over no host (_alone_parts).
    retire.Refused where its settings are not read."""
    key, alone, none = _alone_parts(ctx, home, environ, say)
    here = Here(ctx, home, plan, (), none, environ, vault_key=key)
    return Made(_held(home, plan.controller, environ, say), alone, here, here.close, alone=True)


def _made(ctx: Context, home: Home, plan: retire.Plan, environ: Mapping[str, str], say: Callable[[str], None]) -> Made:
    """The real parties: Bridged, retire_hosts.Admin over every host of the fleet (bootstrap.places) a take-over did not
    leave behind (retire.behind), signed in at the run's terminal, and Here; a fleet of machines alone's (_alone).
    retire.Refused where they are not read."""
    from functools import partial

    from ..engine import release
    from ..fleet import hosts, opened, overrides, paths
    from . import bootstrap, retire_hosts

    try:
        found = bootstrap.places(environ, alone=True)
    except (paths.Refused, hosts.Refused, overrides.Refused, opened.Refused, ValueError) as error:
        raise retire.Refused(_sentence(error), EXITS["refused"]) from None
    if not found:
        return _alone(ctx, home, plan, environ, say)
    left = retire.behind(home, plan.controller)
    every = tuple(each for each in found if each.host not in left)
    here: list[Here] = []

    def api() -> Any:
        return release.api_of(here[0].first())

    key = partial(bootstrap.vault_key, every[0], environ)
    waits = bootstrap._Waits(stop=ctx.stopping)
    admin = retire_hosts.Admin(home, every, retire_hosts.signing_in(ctx), key, api, waits=waits, say=say)
    here.append(Here(ctx, home, plan, every, admin, environ, vault_key=key))

    def close() -> None:
        here[0].close()
        admin.close()

    return Made(_held(home, plan.controller, environ, say), admin, here[0], close)


PARTS: Parts = _made


def control(run: Any, home: Home, values: Mapping[str, object], environ: Mapping[str, str]) -> int:
    """control --retire's handler, from a client or a record at none: --give-up's (given_up) where given; else the
    plan read from the record (retire.planned), a refusal said with nothing asked, and the run: its exit status."""
    from ..runs import ask
    from .client import state

    others = [name for name, value in values.items() if name not in ("retire", GIVE_UP) and value not in (None, False)]
    if environ.get(state.AGENT_DEVICE):
        return _said(AGENT, EXITS["refused"])
    if values.get("retire") is not True:
        return _said(GIVE_UP_ALONE, EXITS["refused"])
    if others:
        return _said(ALONE, EXITS["refused"])
    if values.get(GIVE_UP) is True:
        return given_up(run, home, environ)
    try:
        plan = retire.planned(home, tuple, environ=environ, held=functools.partial(_their_settings, home, environ))
    except retire.Refused as refused:
        return _said(refused.sentence, refused.status)
    except records.Refused as refused:
        return _said(_sentence(refused), EXITS["refused"])
    if ask.terminal() is None:
        return _said(NO_TERMINAL, EXITS["refused"])

    async def work(ctx: Context, say: Callable[[str], None]) -> int:
        return await _retired(ctx, home, plan, environ, say)

    return _run(run, home, environ, {"retire": True}, work)


async def _retired(
    ctx: Context, home: Home, plan: retire.Plan, environ: Mapping[str, str], say: Callable[[str], None]
) -> int:
    import asyncio

    from ..runs import ask

    try:
        made = PARTS(ctx, home, plan, environ, say)
    except retire.Refused as refused:
        say(refused.sentence)
        return refused.status
    try:
        adopted: tuple[retire_machines.Judged, ...] = ()
        if plan.stage == retire.FRESH:
            plan = dataclasses.replace(plan, vms=await made.over.planned())
            made.over.plan = plan
            adopted = await made.over.adopted()
            machines = tuple(each.name for each in adopted if each.on_list)
            passed = tuple(each.name for each in adopted if not each.on_list)
            plan = dataclasses.replace(plan, machines=machines, passed=passed)
            made.over.plan = plan
        on = not made.alone and await asyncio.to_thread(_on_machine, home)
        hosted_on = f" {ON_PLAN.format(controller=plan.controller)}" if on else ""
        say(_planned(plan, made.alone) + hosted_on)
        if adopted:
            say("\n".join((MACHINES, *(each.said for each in adopted))))
        typed = await ask.ask(ctx, ASKED.format(fleet=plan.fleet, controller=plan.controller), "")
        if str(typed).strip() != plan.fleet:
            said = DECLINED.format(fleet=plan.fleet)
            ctx.decline(said)
            return EXITS["refused"]

        async def word(question: str) -> str:
            return str(await ask.ask(ctx, question, ""))

        parties = (made.held, made.admin, made.over)
        ended = await retire.retired(home, plan, *parties, say=say, removes=not (on or made.alone), word=word)
    except retire.Refused as refused:
        say(refused.sentence)
        return refused.status
    finally:
        made.close()
    return ended.status


def _their_settings(home: Home, environ: Mapping[str, str], controller: str) -> Mapping[str, object] | str:
    """The fleet's settings controller keeps, as aw settings reads them at its client (client/settings.py), or why
    they are not read: no client folder here, or what its asking said."""
    import io

    from ..fleet import paths
    from .client import settings, transport

    found = _found(home, controller)
    if isinstance(found, _Unreached):
        return found.why
    said = io.StringIO()
    command = Line(settings.SHOWN, {"name": "vm_ssh_public_keys"}, host_flag="")
    answer = settings._answered(found, paths.control_dir(environ), command, transport.connect, said, {})
    if isinstance(answer, dict):
        return answer["settings"]
    return one_line(said.getvalue() or str(answer), 300).removeprefix("error: ").rstrip(".") or "it said nothing"


def _on_machine(home: Home) -> bool:
    """Whether bootstrap.json keeps the controller on a machine, with no host (control --on's), in a fleet with a host:
    the retire deletes nothing of it, so its tell is owed (retired's removes; review 740's H1). False where it is not
    read, which step 10 refuses as L25e did (review 742's L3)."""
    from . import bootstrap
    from .client import state

    try:
        kept = bootstrap.recorded(state.folder(home))
    except bootstrap.Refused:
        return False
    return kept is not None and not kept["host"]


def _planned(plan: retire.Plan, alone: bool = False) -> str:
    """What the plan says at its stage: what moves to this computer, what is lost and what is deleted (FRESH); a
    fleet of machines alone's in its own words (card L95)."""
    vms = ", ".join(plan.vms) or NONE_LISTED
    filled = {"fleet": plan.fleet, "controller": plan.controller, "vms": vms}
    shown = (
        {retire.FRESH: PLAN_ALONE, retire.LISTED: PLAN_LISTED_ALONE, retire.CLOSING: PLAN_CLOSING_ALONE}
        if alone
        else {retire.FRESH: PLAN, retire.LISTED: PLAN_LISTED, retire.CLOSING: PLAN_CLOSING}
    )[plan.stage]
    return printer.said(shown, filled)


def given_up(run: Any, home: Home, environ: Mapping[str, str]) -> int:
    """control --retire --give-up: retire.py's given_up over Bridged, said, once the record names the controller and
    this computer holds its client folder (_ready), else refused before the run; its exit status."""
    values = {"retire": True, GIVE_UP: True}
    ready = _ready(home)
    if isinstance(ready, int):
        return ready
    controller: str = ready

    async def work(_ctx: Context, say: Callable[[str], None]) -> int:
        return await _given_up(home, environ, controller, say)

    return _run(run, home, environ, values, work)


async def _given_up(home: Home, environ: Mapping[str, str], controller: str, say: Callable[[str], None]) -> int:
    ended = await retire.given_up(home, _held(home, controller, environ, say), say=say)
    for each in ended.said if ended.status else ():
        say(each)
    return ended.status


def rekey(run: Any, home: Home, environ: Mapping[str, str], read: Callable[[], str | None] | None = None) -> int:
    """control rekey: the record and client folder read (_ready), then the controller's passphrase read hidden at this
    terminal as unlock reads it (client/control.py's passphrase), then retire.py's rekeyed over Bridged (the store
    re-keyed at a person's approval, the retire given up); its exit status."""
    from ..secret import Secret
    from .client import control as later
    from .client import state

    if environ.get(state.AGENT_DEVICE):
        return _said(AGENT, EXITS["refused"])
    ready = _ready(home)
    if isinstance(ready, int):
        return ready
    controller: str = ready
    typed = later.passphrase(read or (lambda: later._hidden(PROMPT)), sys.stderr, NO_PASSPHRASE)
    if isinstance(typed, int):
        return typed
    secret = Secret(typed)

    async def work(_ctx: Context, say: Callable[[str], None]) -> int:
        return await _rekeyed(home, environ, controller, secret, say)

    return _run(run, home, environ, {"word": "rekey"}, work)


async def _rekeyed(
    home: Home, environ: Mapping[str, str], controller: str, secret: Secret, say: Callable[[str], None]
) -> int:
    held = _held(home, controller, environ, say)
    if isinstance(held, _Unreached):
        say(f"error: {held.why}")
        return EXITS["refused"]
    ended = await retire.rekeyed(home, held, secret, say=say)
    for each in ended.said if ended.status else ():
        say(each)
    return ended.status


def _ready(home: Home) -> str | int:
    """The controller the record names (_controller) and the client folder this computer holds of it (_found), read
    before a run's record and log are made: the exit status, said, where either is not."""
    try:
        controller = _controller(home)
    except retire.Refused as refused:
        return _said(refused.sentence, refused.status)
    found = _found(home, controller)
    if isinstance(found, _Unreached):
        return _said(found.why, EXITS["refused"])
    return controller


def _controller(home: Home) -> str:
    """The controller whose retire is given up (retire.py's _giving_up), a record not read a retire.Refused."""
    try:
        return retire._giving_up(home)
    except records.Refused as refused:
        raise retire.Refused(_sentence(refused), EXITS["refused"]) from None


def _said(sentence: str, status: int) -> int:
    print(f"error: {one_line(sentence, None).removeprefix('error: ')}", file=sys.stderr)
    return status


def shown(text: str) -> None:
    """text, a line the run says, printed at the terminal as control --on prints its own: an error on standard error,
    any other line on standard output."""
    print(text, file=sys.stderr if text.startswith("error: ") else sys.stdout, flush=True)


def _run(
    run: Any,
    home: Home,
    environ: Mapping[str, str],
    values: Mapping[str, object],
    work: Callable[[Context, Callable[[str], None]], Awaitable[int]],
    verb: str = "control",
) -> int:
    """work(ctx, say) as a run of verb's (control's, or init's for the take-over, card L25d) with values, its record and
    text log under the fleet's jobs, under the fleet's lock: its exit status. Each line said is reported and printed
    at once (shown), so the plan stands above the question it asks and the last report ends the run."""
    from .. import runs
    from ..fleet import paths
    from ..runs import textlog

    async def body(ctx: Context) -> int:
        import asyncio
        import threading

        from ..engine import report

        loop, own = asyncio.get_running_loop(), threading.get_ident()

        def told(text: str) -> None:
            report.say(ctx, None, MATTER, text, "")
            shown(text)

        def say(text: str) -> None:
            if threading.get_ident() == own:
                told(text)
            else:
                loop.call_soon_threadsafe(told, text)

        return await work(ctx, say)

    command = printer.line(verb, values, refused=True, host_flag="")
    draft = runs.Draft(
        paths.jobs_dir(home),
        verb,
        command,
        None,
        [],
        {"kind": "terminal"},
        True,
        values=dict(values),
        logs=textlog.logs(home, run),
    )
    return runs.run(draft, body)
