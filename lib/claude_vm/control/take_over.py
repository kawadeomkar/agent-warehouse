"""init --import --take-over at the person's computer (card L25d, §16.11): refused while the controller answers, taken
on the control VM's ID typed (X76), then under the fleet's lock: each host signed in (a dead one left behind), the
control VM refused while it runs and set not to start at boot, the last export imported by the passphrase, the VMs
listed with the adopted machines (card L25e), the record, every pool's mark, each token made again and this computer's
key put on each VM (engine/rekey.py), each kept as done in retire.json; control --retire then finishes it."""

from __future__ import annotations

import dataclasses
import os
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Protocol

from ..engine.rekey import TAKING
from ..fleet import record as records
from ..schema import printer
from ..schema.words import EXITS, PLACEHOLDER, Line
from ..text import one_line
from . import retire, retire_run

if TYPE_CHECKING:
    from ..fleet.paths import Home
    from ..runs.attached import Context
    from ..secret import Secret
    from . import retire_machines

PROGRAM_ROOT = Path(__file__).resolve().parents[3]
RUN: Final = "take-over"
ALONE: Final = (
    "error: --take-over asks for the control VM's ID typed at a terminal, so it takes no --confirm, --list or"
    " --no-prompt: nothing was asked"
)
AGENT: Final = "error: a take-over is a person's, at their own computer, never an agent's: nothing was asked"
NO_TERMINAL: Final = (
    "error: init --import --take-over asks you to type the control VM's ID at a terminal, and standard input is none:"
    " nothing was asked of any machine"
)
UNRECORDED: Final = "error: {file} is not there: there is no fleet's record here, so no controller to take it back from"
HANDING: Final = (
    "error: {file} is handing the fleet over to the control VM {controller}, which never took it: control run again"
    " finishes the hand-over, and nothing was asked of any machine"
)
NOTHING: Final = (
    "error: {file} names no control VM and no take-over under way: there is no controller to take the fleet back from"
)
NO_KEY: Final = (
    "error: this computer has no public key at {file} to put on the VMs: make one with ssh-keygen -t ed25519, then run"
    " {line} again; nothing was asked of any machine"
)
UNENROLLED: Final = "error: this computer holds no client folder for the controller {controller} ({why})"
ANSWERS: Final = (
    "error: the controller {controller} still answers at {address}: a controller that answers is retired, never taken"
    " over, so {retire} gives the fleet back with its hand-back; nothing was asked of any machine"
)
ANSWERS_PAST: Final = (
    "error: the controller {controller} answers at {address} again, and the take-over is past its record: stop that"
    " control VM for good, then {again} run again goes on; nothing was asked of any machine"
)
UNASKED: Final = (
    "error: whether the controller {controller} answers at {address} is not known ({why}): the fleet is taken back"
    " only from a controller that answers no more; nothing was asked of any machine"
)
PROMPT: Final = "The controller's store passphrase, the one its export opens with: "
NO_PASSPHRASE: Final = (
    "error: the take-over opens the export's store with the controller's passphrase, and none was typed: nothing was"
    " asked of any machine"
)
UNSHOWN: Final = "error: the fleet's hosts are not read ({why}): nothing was asked of any machine"
PLAN: Final = (
    "The take-over gives the fleet {fleet} back to this computer from the controller {controller}, which does not"
    " answer, with its export {file}. Say yes only where that controller is dead, or its machine's owner stopped it for"
    " good, and never start it, or a copy of it, again. Its hosts, as this computer's files have them:"
)
STEPS: Final = (
    "In order: each host's administrator signed in, and the control VM, where this run reaches its host, refused while"
    " it runs and set not to start at boot; the export's secrets and every VM's host key into this computer's vault;"
    " the fleet's record names no controller, and keeps {controller} as retired; every pool's mark names none and the"
    " token the fleet runs on is made again, so the controller's copies open nothing; then this computer's key goes on"
    " each VM through Proxmox's cloud-init keys, each that runs restarted once, once you type their names. Lost:"
    " whatever the controller changed since the export, its devices, passkeys, approvals, schedule, audit trail and"
    " jobs' history."
)
OLD_CHECKED: Final = (
    "The control VM {name} (VMID {vmid}) is on the host {host}: read there as its administrator, the take-over is"
    " refused while it runs, and sets it not to start at boot before anything else."
)
OLD_UNCHECKED: Final = (
    "The control VM {name} (VMID {vmid}) is on the host {host}, which this run does not reach: nothing checks that it"
    " is down but the ID you type, so stop it there for good, or delete it, first."
)
OLD_UNKEPT: Final = (
    "This computer keeps no record of the control VM ({record}): nothing checks that it is down but the ID you type."
)
OLD_UNKEPT_ALONE: Final = (
    "This computer keeps no record of the controller ({record}): nothing checks that it is down but the ID you type."
)
OLD_ON: Final = (
    "The controller {name} runs on the machine {address}, not on a Proxmox host: nothing checks that it is down but the"
    " ID you type, so stop it there for good first."
)
OLD_ON_LEFT: Final = (
    "The controller {name} on the machine {address} is neither read nor changed: the ID you typed is your word that it"
    " is stopped for good, and {retire} says what is left there once the take-over is done."
)
OLD_STEP: Final = "check that the control VM is down"
OLD_RUNS: Final = (
    "error: the control VM (VMID {vmid}) runs on {node} of the host {host}: a fleet is taken back only from a control"
    " VM stopped for good, so stop it and keep it stopped, then {again} run again; nothing was taken over"
)
OLD_UNREAD: Final = (
    "error: the control VM (VMID {vmid}) is not read on the host {host} ({why}): nothing was taken over, and {again}"
    " run again reads it anew"
)
OLD_UNWRITTEN: Final = (
    "error: the control VM (VMID {vmid}) on the host {host} was not set not to start at boot ({why}): nothing was taken"
    " over, and {again} run again sets it"
)
OLD_DOWN: Final = (
    "The control VM {name} (VMID {vmid}) on the host {host} is stopped and set not to start at boot; {retire} deletes"
    " it once the take-over is done."
)
OLD_UNBOOTED: Final = (
    "The control VM {name} (VMID {vmid}) on the host {host} is stopped and was set not to start at boot already, so"
    " nothing of it is changed; {retire} deletes it once the take-over is done."
)
OLD_GONE: Final = "The control VM {name} (VMID {vmid}) is not on the host {host} any more: nothing of it is changed."
OLD_OTHER: Final = "VMID {vmid} on the host {host} holds a VM the record did not make: nothing of it is changed."
UNANSWERED: Final = (
    "The host {host} does not answer ({why}). The take-over can go on without it: nothing is asked of it, so its pool's"
    " mark and its token stay as they are, and the control VM's copy of that token still opens it."
)
KEPT_BACK: Final = (
    "error: the host {host} does not answer ({why}), and it was not left behind: what was done stays, and {again} run"
    " again goes on once it answers, or type its name to leave it behind"
)
BEHIND: Final = (
    "The hosts {hosts} are left behind, as you typed: nothing is asked of them now or in a run again, their pools'"
    " marks and tokens stay as they are, and none of their VMs is on the retire's list; take each out of the fleet"
    " with {remove}, and delete its token there once it answers."
)
PLAN_AGAIN: Final = (
    "The take-over from the controller {controller} is past its record: the fleet {fleet} is this computer's, and what"
    " is left of the pools' marks, the tokens and this computer's key on {vms} goes on."
)
MACHINES_LEFT: Final = (
    "The adopted machines {names} stay on the retire's list, and {retire} takes them back from that controller."
)
NONE_LISTED: Final = "no VM"
ASKED: Final = (
    "Type the controller's ID, {controller}, to say it is dead or stopped for good (anything else stops here)"
)
DECLINED: Final = "Nothing was taken over: what was typed is not the controller's ID, {controller}."
RECORDED: Final = (
    "{file} names no controller now, and keeps {controller} as retired and not told, with {vms} VM(s) and {machines}"
    " adopted machine(s) of the fleet on the retire's list."
)
UNKEYED: Final = (
    "Your key is not on every VM yet: {line} puts it on the VMs it names, and {again} run again goes on from here."
)
FINISHED: Final = (
    "The fleet is this computer's again. Once each VM has booted with your key, {retire} takes the dead controller's"
    " key out of each, deletes its tailnet device and, where it is a control VM, the VM (where it runs on a machine, it"
    " says what is left there), and makes this computer standalone; never start that controller again."
)
FINISHED_MACHINES: Final = (
    "{retire} also takes back the adopted machines {names} on its list before it deletes anything of the controller:"
    " each marker rewritten to none and that controller's key lines out of every file sshd reads."
)
PLAN_ALONE: Final = (
    "The take-over gives the fleet {fleet}, of machines alone, back to this computer from the controller {controller},"
    " which does not answer, with its export {file}. Say yes only where that controller is dead, or its machine's owner"
    " stopped it for good, and never start it, or a copy of it, again. The fleet has no Proxmox host, so no host is"
    " signed in to or changed."
)
STEPS_ALONE: Final = (
    "In order: the export's secrets into this computer's vault; each adopted machine machines.yml lists judged by its"
    " marker, read with no vault; the fleet's record names no controller, and keeps {controller} as retired, with each"
    " machine whose marker names it on the retire's list. No pool's mark or host's token is changed and no key is put"
    " on a machine: {retire} then takes the controller's key out of each machine on its list. Lost: whatever the"
    " controller changed since the export, its devices, passkeys, approvals, schedule, audit trail and jobs' history."
)
RECORDED_ALONE: Final = (
    "{file} names no controller now, and keeps {controller} as retired and not told, with {machines} adopted"
    " machine(s) of the fleet on the retire's list."
)
FINISHED_ALONE: Final = (
    "The fleet is this computer's again. {retire} takes back the adopted machines on its list, deletes the dead"
    " controller's tailnet device, says what is left where it ran, and makes this computer standalone; never start"
    " that controller again. Where this computer keeps no record of the controller's machine, or that record no ID of"
    " its tailnet node, the retire deletes no device and says what to remove yourself."
)
FINISHED_MACHINES_ALONE: Final = (
    "On its list: {names}, each marker to be rewritten to none and that controller's key lines taken out of every file"
    " sshd reads."
)
PLAN_AGAIN_ALONE: Final = (
    "The take-over from the controller {controller} is past its record: the fleet {fleet}, of machines alone, is this"
    " computer's, and what is left of it goes on."
)


@dataclasses.dataclass(frozen=True)
class Words:
    """The take-over's sentences, a hosted fleet's or a fleet of machines alone's (card L95a): the plan, its steps, the
    record, the end and its machines, the plan past the record. The question, its decline and the machines left are
    one sentence each, of a controller (review 744's L1)."""

    plan: str
    steps: str
    recorded: str
    finished: str
    machines: str
    again: str


WORDS: Final = {
    False: Words(PLAN, STEPS, RECORDED, FINISHED, FINISHED_MACHINES, PLAN_AGAIN),
    True: Words(PLAN_ALONE, STEPS_ALONE, RECORDED_ALONE, FINISHED_ALONE, FINISHED_MACHINES_ALONE, PLAN_AGAIN_ALONE),
}


@dataclasses.dataclass
class Made:
    """The take-over's parties for one run: rekeyed(vms, key), this computer's key put on vms (_rekeyed: the worst exit
    status and each host's init --rekey line for the VMs left), what closes what they opened, and whether the fleet is
    of machines alone (card L95a)."""

    admin: retire.Admin
    over: Taken
    rekeyed: Callable[[Sequence[str], str], Awaitable[tuple[int, tuple[Line, ...]]]]
    close: Callable[[], None]
    alone: bool = False


class Taken(Protocol):
    """This computer's acts: each host signed in, the control VM kept down, the export imported, the VMs the pools
    hold listed as each host's administrator and the adopted machines judged, each refusal a retire.Refused."""

    async def reached(self) -> list[str]: ...

    async def kept_down(self) -> str: ...

    async def taken_in(self, export: Path, passphrase: Secret, again: Line) -> retire.Imported: ...

    async def planned(self) -> tuple[str, ...]: ...

    async def adopted(self, taking: bool = False) -> tuple[retire_machines.Judged, ...]: ...

    async def joined(self, taking: bool = False, *, vms: Sequence[str] | None = None) -> retire.Joined: ...


Parts = Callable[["Context", "Home", retire.Plan, Mapping[str, str], Callable[[str], None], Line], Made]


class Here(retire_run.Here):
    """retire_run.Here with the take-over's acts: each host signed in, one that does not answer left behind where its
    name is typed (reached); the control VM kept down (kept_down); the import by the passphrase (taken_in)."""

    async def reached(self) -> list[str]:
        """Each host's administrator signed in (Admin.client), the current host's first; another that does not answer
        left behind, and out of this run, where its name is typed (LEAVE, the rebuild's; review 726's M3): the hosts
        left behind. retire.Refused, KEPT_BACK, where it is not, or the current host's refusal."""
        from ..runs import ask
        from . import bootstrap, retire_hosts

        left: list[str] = []
        for place in self.places:
            try:
                await self.admin.client(place, retire_run.LIST_STEP)
            except retire_hosts.Unanswered as unanswered:
                if place is self.places[0]:
                    raise
                filled = {"host": place.host, "why": unanswered.why}
                typed = await ask.ask(self.ctx, f"{UNANSWERED.format(**filled)}\n{bootstrap.LEAVE}", "")
                if str(typed).strip() != place.host:
                    said = printer.said(KEPT_BACK, {**filled, "again": self.again})
                    raise retire.Refused(said, EXITS["refused"]) from None
                left.append(place.host)
        self.places = tuple(each for each in self.places if each.host not in left)
        self.admin.places = self.places
        return left

    async def kept_down(self) -> str:
        """The control VM bootstrap.json keeps read as its host's administrator, refused while it runs, then set not to
        start at boot where it does (rebuilt.standing and unbooted, in the take-over's words; review 726's M4; OLD_DOWN,
        else OLD_UNBOOTED), a controller it keeps on a machine left as it is (OLD_ON_LEFT, card L95a): what is said of
        it. retire.Refused where it runs, is not read or written, or its record is not read."""
        import asyncio

        from . import bootstrap, rebuilt
        from .client import state

        folder = state.folder(self.home)
        try:
            kept = await asyncio.to_thread(bootstrap.recorded, folder)
        except bootstrap.Refused as refusal:
            raise retire.Refused(str(refusal), EXITS["refused"]) from None
        if kept is None:
            return (OLD_UNKEPT if self.places else OLD_UNKEPT_ALONE).format(record=folder / bootstrap.RECORD)
        if not kept["host"]:
            on = {"name": kept["name"], "address": str(kept["address"]).partition("/")[0], "retire": retire.RETIRE}
            return printer.said(OLD_ON_LEFT, on)
        old = rebuilt.Old(int(kept["vmid"]), str(kept["mark"]), str(kept["host"]))
        filled = {"name": kept["name"], "vmid": old.vmid, "host": old.host}
        place = next((each for each in self.places if each.host == old.host), None)
        if place is None:
            return OLD_UNCHECKED.format(**filled)
        admins = {old.host: await self.admin._admin(place, OLD_STEP, bootstrap.OLD_WRITE)}
        words = rebuilt.Words(OLD_RUNS, OLD_UNREAD, OLD_UNWRITTEN, {"again": self.again})
        try:
            found = await asyncio.to_thread(rebuilt.standing, admins, old, words)
            written = await asyncio.to_thread(rebuilt.unbooted, admins, old, found, words)
        except rebuilt.Refused as refused:
            raise retire.Refused(str(refused), EXITS["refused"]) from None
        if found is None:
            return OLD_GONE.format(**filled)
        said = OLD_OTHER if not found.marked else OLD_DOWN if written else OLD_UNBOOTED
        return printer.said(said, {**filled, "retire": retire.RETIRE})

    async def taken_in(self, export: Path, passphrase: Secret, again: Line) -> retire.Imported:
        import asyncio
        import functools

        from .client import handback

        taken = functools.partial(handback.imported, passphrase=passphrase, again=again)
        return await asyncio.to_thread(taken, self.home, self.plan.controller, export, self.environ)


async def _rekeyed(ctx: Context, here: Here, vms: Sequence[str], key: str) -> tuple[int, tuple[Line, ...]]:
    """key put on each of vms through Proxmox's cloud-init keys at the host whose pool holds it, each host opened by
    here with the token made again (rekey.planned and put, their names typed): the worst exit status, and the init
    --rekey line of each host where VMs are left (review 726's L4). retire.Refused naming the take-over's line."""
    import asyncio

    from ..engine import fleet, rekey
    from ..pve.client import ProxmoxError
    from ..vendors.transport import TransportError
    from . import retire_hosts

    hosts = await here._opened()
    several = len(hosts) > 1
    statuses, lines = [EXITS["done"]], list[Line]()
    for host in hosts:
        held = {name.casefold() for name in await asyncio.to_thread(retire_run._listed, host, here.again)}
        mine = [name for name in vms if name.casefold() in held]
        if not mine:
            continue
        flag = {"host": host.name} if several else {}
        try:
            planned = await asyncio.to_thread(rekey.planned, host, mine, key)
        except (fleet.Refused, ValueError, ProxmoxError, TransportError) as error:
            why = one_line(str(error), 300).removeprefix("error: ").rstrip(".")
            raise retire.Refused(printer.said(retire_hosts.STOPPED, {"why": why, "retire": here.again})) from None
        left: list[str] = []
        again = Line("init", {"rekey": ",".join(mine), **flag})
        on = flag.get("host", "")
        statuses.append(await rekey.put(ctx, host, planned, key, again, on, on, left))
        if left:
            lines.append(Line("init", {"rekey": ",".join(left), **flag}))
    return max(statuses), tuple(lines)


def _alone(
    ctx: Context, home: Home, plan: retire.Plan, environ: Mapping[str, str], say: Callable[[str], None], again: Line
) -> Made:
    """A fleet of machines alone's parties (card L95a): retire_run.Alone for the administrators and Here over no host
    (retire_run._alone_parts), each refusal naming again, and no VM to key (_keyless). retire.Refused where its
    settings are not read."""
    key, alone, none = retire_run._alone_parts(ctx, home, environ, say, again)
    here = Here(ctx, home, plan, (), none, environ, again, key)
    return Made(alone, here, _keyless, here.close, alone=True)


async def _keyless(_vms: Sequence[str], _key: str) -> tuple[int, tuple[Line, ...]]:
    """Made's rekeyed where the fleet has no Proxmox host to key a VM through: done, no line."""
    return EXITS["done"], ()


def _made(
    ctx: Context, home: Home, plan: retire.Plan, environ: Mapping[str, str], say: Callable[[str], None], again: Line
) -> Made:
    """The real parties: retire_hosts.Admin over every host of the fleet (bootstrap.places) not left behind
    (retire.behind), signed in at the run's terminal, and Here, each refusal naming again; a fleet of machines alone's
    (_alone). retire.Refused where the fleet's hosts are not read."""
    from functools import partial

    from ..engine import release
    from ..fleet import hosts, opened, overrides, paths
    from . import bootstrap, retire_hosts

    try:
        found = bootstrap.places(environ, alone=True)
    except (paths.Refused, hosts.Refused, overrides.Refused, opened.Refused, ValueError) as error:
        raise retire.Refused(retire_run._sentence(error), EXITS["refused"]) from None
    if not found:
        return _alone(ctx, home, plan, environ, say, again)
    left = retire.behind(home, plan.controller)
    every = tuple(each for each in found if each.host not in left)
    here: list[Here] = []
    key = partial(bootstrap.vault_key, every[0], environ)
    waits = bootstrap._Waits(stop=ctx.stopping)
    admin = retire_hosts.Admin(
        home,
        every,
        retire_hosts.signing_in(ctx),
        key,
        lambda: release.api_of(here[0].first()),
        waits=waits,
        say=say,
        again=again,
        run=RUN,
    )
    here.append(Here(ctx, home, plan, every, admin, environ, again, key))

    def close() -> None:
        here[0].close()
        admin.close()

    keyed = partial(_rekeyed, ctx, here[0])
    return Made(admin, here[0], keyed, close)


PARTS: Parts = _made


def planned(home: Home) -> retire.Plan:
    """The take-over's plan from home's record: FRESH where it names a control VM, LISTED or CLOSING where a take-over
    is past its record (kept as TAKING in retire.json), with the VMs still on its list. retire.Refused (exit 1) where
    there is no record, a hand-over to a controller it does not name (card L99a) or an earlier retire's list is under
    way, no key line is kept for the controller, or there is nothing to take over."""
    found = records.read(home)
    file = records.path(home)
    refused = EXITS["refused"]
    if found is None:
        raise retire.Refused(UNRECORDED.format(file=file), refused)
    if found.handing_over is not None and found.handing_over.controller != found.controller:
        raise retire.Refused(HANDING.format(file=file, controller=found.handing_over.controller), refused)
    keyed = {each.controller: each.key for each in found.controllers}
    if found.controller != records.NONE:
        earlier = found.retiring
        if earlier is not None:
            filled = {"file": file, "names": ", ".join(earlier.machines), "earlier": earlier.controller}
            raise retire.Refused(printer.said(retire.EARLIER, {**filled, "retire": retire.RETIRE}), refused)
        if found.controller not in keyed:
            raise retire.Refused(retire.UNKEYED.format(file=file, controller=found.controller), refused)
        return retire.Plan(found.fleet, found.controller, keyed[found.controller], (), retire.FRESH)
    listing = found.retiring
    gone = listing.controller if listing is not None else getattr(retire._closing(home, found), "controller", None)
    if gone is None or gone not in keyed or not retire._kept(home, gone).get(TAKING):
        raise retire.Refused(NOTHING.format(file=file), refused)
    vms = listing.machines if listing is not None else ()
    return retire.Plan(found.fleet, gone, keyed[gone], vms, retire.LISTED if listing is not None else retire.CLOSING)


def answers(home: Home, controller: str, environ: Mapping[str, str], again: Line | None = None) -> None:
    """Nothing where the controller this computer's client folder reaches answers no hello (rebuilt.answering);
    retire.Refused (exit 1) where it answers, past the record naming again (review 726's L3), where whether it does is
    not known, or where no client folder holds it."""
    from ..fleet import paths
    from . import rebuilt
    from .client import state

    refused = EXITS["refused"]
    try:
        found = state.read(state.folder(home), controller)
    except state.Unenrolled as unenrolled:
        why = unenrolled.why or str(unenrolled)
        raise retire.Refused(UNENROLLED.format(controller=controller, why=why), refused) from None
    named = {"controller": controller, "address": found.address}
    try:
        answered = rebuilt.answering(found, paths.control_dir(environ))
    except rebuilt.Refused as unknown:
        why = getattr(unknown.__cause__, "why", "") or "the connection was lost"
        raise retire.Refused(UNASKED.format(**named, why=one_line(str(why), 300)), refused) from None
    if answered and again is not None:
        raise retire.Refused(printer.said(ANSWERS_PAST, {**named, "again": again}), refused)
    if answered:
        raise retire.Refused(printer.said(ANSWERS, {**named, "retire": retire.RETIRE}), refused)


def shown(home: Home, environ: Mapping[str, str]) -> list[str]:
    """Each host of home's fleet with its address and the certificate its API is pinned to (importing.pinned), as an
    import shows them before its yes; retire.Refused where they are not read."""
    from ..fleet import hosts, importing, overrides, paths
    from ..hosts import model

    layout = hosts.Layout(home, environ)
    lines = []
    try:
        for name in layout.folders():
            reached = hosts.reach(layout, model.Request(host=name, lenient=True))
            fields = reached.fields
            pinned = importing.pinned(name, fields, reached.anchor)
            lines.append(f"  host {name} at {fields.address}:{fields.api_port}, {pinned}")
    except (hosts.Refused, importing.Refused, overrides.Refused, paths.Refused) as error:
        why = one_line(str(error), 300).removeprefix("error: ")
        raise retire.Refused(UNSHOWN.format(why=why), EXITS["refused"]) from None
    return lines


def old_planned(home: Home, environ: Mapping[str, str], controller: str, alone: bool = False) -> str:
    """What the plan says of the control VM bootstrap.json keeps: read on its host where the run reaches that host,
    else that the ID typed is the only check that it is down (review 726's M4), a controller it keeps on a machine said
    as one, and a fleet of machines alone's in its words (card L95a). retire.Refused where its record or the hosts are
    not read."""
    from ..fleet import hosts
    from . import bootstrap
    from .client import state

    folder = state.folder(home)
    try:
        kept = bootstrap.recorded(folder)
        names = hosts.Layout(home, environ).folders()
    except (bootstrap.Refused, hosts.Refused) as error:
        raise retire.Refused(retire_run._sentence(error), EXITS["refused"]) from None
    if kept is None:
        return (OLD_UNKEPT_ALONE if alone else OLD_UNKEPT).format(record=folder / bootstrap.RECORD)
    if not kept["host"]:
        return OLD_ON.format(name=kept["name"], address=str(kept["address"]).partition("/")[0])
    filled = {"name": kept["name"], "vmid": kept["vmid"], "host": kept["host"]}
    reached = kept["host"] in names and kept["host"] not in retire.behind(home, controller)
    return (OLD_CHECKED if reached else OLD_UNCHECKED).format(**filled)


def _passphrase() -> str | int:
    from .client import control as later

    return later.passphrase(lambda: later._hidden(PROMPT), sys.stderr, NO_PASSPHRASE)


def take_over(run: Any, **values: Any) -> int:
    """init --import --take-over's handler: the words, the terminal and this computer's key held, the plan read from the
    record, the controller found not to answer and the passphrase read hidden, each refusal said with nothing asked of
    any machine; then the run (taken): its exit status."""
    from ..engine import rekey
    from ..fleet import paths, registry
    from ..guest.keys import parsed
    from ..runs import ask
    from .client import state

    environ = dict(os.environ)
    given = str(values.get("import_") or "")
    again = Line("init", {"import_": given, "take_over": True})
    if environ.get(state.AGENT_DEVICE):
        return _said(AGENT)
    if any(values.get(name) for name in ("confirm", "list", "no_prompt")):
        return _said(ALONE)
    if ask.terminal() is None:
        return _said(NO_TERMINAL)
    try:
        home = paths.home(PROGRAM_ROOT, environ)
        mine = registry.this_computers_key(user_home=paths.user_home(environ))
        file = paths.user_home(environ) / ".ssh" / "id_ed25519.pub"
        if not mine:
            return _said(printer.said(NO_KEY, {"file": one_line(str(file), None), "line": again}))
        if parsed(mine[0]) is None:
            return _said(rekey.NOT_A_KEY.format(file=one_line(str(file), None)))
        plan = planned(home)
        answers(home, plan.controller, environ, None if plan.stage == retire.FRESH else again)
    except ValueError as error:
        return _said(f"error: {one_line(str(error), 300).removeprefix('error: ')}")
    except retire.Refused as refused:
        return _said(refused.sentence, refused.status)
    typed = _passphrase() if plan.stage == retire.FRESH else ""
    if isinstance(typed, int):
        return typed
    from ..secret import Secret

    export = Path(os.path.abspath(os.path.expanduser(given)))

    async def work(ctx: Context, say: Callable[[str], None]) -> int:
        return await _taken(ctx, home, plan, (export, Secret(typed), again), mine[0], environ, say)

    return retire_run._run(run, home, environ, {"import_": given, "take_over": True}, work, verb="init")


async def _taken(
    ctx: Context,
    home: Home,
    plan: retire.Plan,
    given: tuple[Path, Secret, Line],
    key: str,
    environ: Mapping[str, str],
    say: Callable[[str], None],
) -> int:
    """The real or stood-in parties made, then the plan said in their fleet's words with the hosts, the controller's ID
    typed, and taken over by them: the exit status."""
    import asyncio

    from ..runs import ask

    export, _, again = given
    try:
        made = PARTS(ctx, home, plan, environ, say, again)
    except retire.Refused as refused:
        say(refused.sentence)
        return refused.status
    try:
        words = WORDS[made.alone]
        try:
            lines = await asyncio.to_thread(shown, home, environ)
            old = await asyncio.to_thread(old_planned, home, environ, plan.controller, made.alone)
        except retire.Refused as refused:
            say(refused.sentence)
            return refused.status
        if plan.stage == retire.FRESH:
            filled = {"fleet": plan.fleet, "controller": plan.controller, "file": export, "retire": retire.RETIRE}
            say("\n".join([words.plan.format(**filled), *lines, old, printer.said(words.steps, filled)]))
        else:
            for line in again_planned(home, plan, made.alone):
                say(line)
        typed = await ask.ask(ctx, ASKED.format(controller=plan.controller), "")
        if str(typed).strip() != plan.controller:
            ctx.decline(DECLINED.format(controller=plan.controller))
            return EXITS["refused"]
        return await taken(home, plan, made, given, key, say=say)
    finally:
        made.close()


async def taken(
    home: Home,
    plan: retire.Plan,
    made: Made,
    given: tuple[Path, Secret, Line],
    key: str,
    *,
    say: Callable[[str], None],
) -> int:
    """The take-over from plan's stage, each step kept as done: the hosts signed in where a step asks them (reached,
    those left behind kept: BEHIND); at FRESH the control VM kept down, the export imported, the VMs listed and the
    record written (retire._recorded: point 17); then unless kept the marks and the tokens (H-8: after the mark); then
    this computer's key on the VMs on the list (Made.rekeyed). The exit status: 0 once all ran, the rekey's where it
    did not, 2 or 1 where a step refused, what was done staying for a run again."""
    import asyncio

    export, passphrase, again = given
    file = records.path(home)
    words = WORDS[made.alone]
    try:
        kept = await asyncio.to_thread(retire._kept, home, plan.controller)
        if plan.stage == retire.FRESH or not (kept.get(retire.MARKED) and kept.get(retire.TOKENS)):
            left = await made.over.reached()
            if left:
                behind = [*retire.behind(home, plan.controller), *left]
                await asyncio.to_thread(retire._keep, home, plan.controller, **{retire.BEHIND: behind})
                remove = Line("host", {"name": PLACEHOLDER, "remove": True})
                say(printer.said(BEHIND, {"hosts": ", ".join(left), "remove": remove}))
        if plan.stage == retire.FRESH:
            say(await made.over.kept_down())
            await asyncio.to_thread(retire._keep, home, plan.controller, **{TAKING: True})
            if retire.EXPORTED not in kept:
                imported = await made.over.taken_in(export, passphrase, again)
                say(imported.said)
                exported = {retire.EXPORTED: imported.digest, retire.JOINED: imported.machines}
                await asyncio.to_thread(retire._keep, home, plan.controller, **exported)
            plan = dataclasses.replace(plan, vms=await made.over.planned())
            adopted = await made.over.adopted(taking=True)
            if adopted:
                say("\n".join((retire_run.MACHINES, *(each.said for each in adopted))))
            joined = await made.over.joined(taking=True, vms=plan.vms)
            if joined.said:
                say("\n".join(joined.said))
            machines = (*(each.name for each in adopted if each.on_list), *joined.listed)
            passed = (*(each.name for each in adopted if not each.on_list), *joined.passed)
            plan = dataclasses.replace(plan, machines=machines, passed=passed)
            await asyncio.to_thread(retire._recorded, home, plan)
            counted = {"vms": len(plan.vms), "machines": len(plan.machines)}
            say(words.recorded.format(file=file, controller=plan.controller, **counted))
        if not kept.get(retire.MARKED):
            for line in await retire.unmarked(home, plan, made.admin, say, again):
                say(line)
        if not kept.get(retire.TOKENS):
            say(await made.admin.tokens())
            await asyncio.to_thread(retire._keep, home, plan.controller, **{retire.TOKENS: True})
        status, lines = await made.rekeyed(plan.vms, key) if plan.vms else (EXITS["done"], ())
    except retire.Refused as refused:
        say(refused.sentence)
        return refused.status
    except (ValueError, OSError) as error:
        why = one_line(str(error) if isinstance(error, ValueError) else error.strerror or str(error), 300)
        say(printer.said(retire.UNWRITTEN, {"file": file, "why": why.removeprefix("error: "), "retire": again}))
        return EXITS["failed"]
    if status != EXITS["done"]:
        for line in lines or (Line("init", {"rekey": ",".join(plan.vms)}),):
            say(printer.said(UNKEYED, {"line": line, "again": again}))
        return status
    machines, _ = await asyncio.to_thread(_split, home, (*plan.vms, *plan.machines), plan.controller)
    names = {"retire": retire.RETIRE, "names": ", ".join(machines)}
    say(printer.said(words.finished, names))
    if machines:
        say(printer.said(words.machines, names))
    return EXITS["done"]


def _split(home: Home, names: Sequence[str], controller: str) -> tuple[list[str], list[str]]:
    """names split into the adopted machines machines.yml lists, or the export of controller's that retire.json keeps
    does (review 729's M2), and the VMs (retire_machines.among); all VMs where machines.yml is not read."""
    from ..fleet import machines
    from . import retire_machines

    text = retire._kept(home, controller).get(retire.JOINED)
    try:
        listed = retire_machines.listed_names(home)
        listed += retire_machines.joined_names(home, text if isinstance(text, str) else "")
    except machines.Refused:
        listed = ()
    return retire_machines.among(names, listed)


def again_planned(home: Home, plan: retire.Plan, alone: bool = False) -> tuple[str, ...]:
    """The plan said again past the take-over's record, a line each: the VMs left to key, and the adopted machines on
    the list, which control --retire takes back (review 729's L3); a fleet of machines alone's in its words (L95a)."""
    words = WORDS[alone]
    machines, vms = _split(home, plan.vms, plan.controller)
    filled = {"controller": plan.controller, "fleet": plan.fleet, "vms": ", ".join(vms) or NONE_LISTED}
    named = {"names": ", ".join(machines), "retire": retire.RETIRE}
    again = (printer.said(MACHINES_LEFT, named),) if machines else ()
    return (words.again.format(**filled), *again)


def _said(sentence: str, status: int = EXITS["refused"]) -> int:
    print(f"error: {one_line(sentence, None).removeprefix('error: ')}", file=sys.stderr)
    return status
