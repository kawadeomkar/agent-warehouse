"""control's hand-over of the fleet's VMs on every host (cards L19, L19b, §16.11): every VM of each host's pool the
fleet owns listed (engine/fleet.py's members and refusal), each running and of a name the record can list, then, one at
a time, the fleet's key put on the account a run logs in as beside the person's, over this computer's SSH, and the VM's
sshkeys set to that same line as its host's administrator; and control --retire's acts on a VM (card L25): the
person's login proved (proved) and the retired controller's keys taken out of every file sshd reads (unkeyed)."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Collection, Sequence
from typing import TYPE_CHECKING, Final

from ..engine import fleet, routes
from ..guest import bundle, keylines, remote
from ..guest import keys as ssh_keys
from ..pve import outside
from ..pve.answers import ProxmoxError
from ..text import one_line
from ..vendors.transport import TransportError

if TYPE_CHECKING:
    from ..fleet.opened import Host
    from ..pve.access import Administrator
    from ..runs.attached import Context
    from ..ssh import runner

PYTHON: Final = bundle.PYTHON
SUDO: Final = remote.SUDO
UNLISTED: Final = "error: {why}; control hands every VM of the fleet over, so it lists them all first: {tail}"
UNNAMED: Final = (
    "error: the fleet's VM {name} cannot be on the hand-over's list, since {why}: rename it in Proxmox and run control"
    " again: {tail}"
)
TWICE: Final = "error: two of the fleet's VMs are named {name}, which the hand-over's list holds once: {tail}"
STILL: Final = (
    "error: not running: {names}; control logs in to each of the fleet's VMs to hand it over, so start each and run"
    " control again: {tail}"
)
STAYS: Final = "what was made stays, and control run again goes on"
UNROUTED: Final = "error: {why}: no VM was handed over, what was made stays, and control run again goes on"
GONE: Final = (
    "{name} is no VM of the fleet's pools now (the pool {pool} on the host {host} read last), so it is taken off the"
    " hand-over's list."
)
UNADDRESSED: Final = (
    "error: {name} has no address, as it is stopped or its guest agent does not answer: start it and run control"
    " again; it keeps your key, and the hand-over's list keeps it"
)
UNKEYED: Final = (
    "error: {name} did not take the fleet's key ({why}): it keeps your key, the hand-over's list keeps it, and control"
    " run again goes on from it"
)
STOPPED: Final = "error: the run stopped: the hand-over's list keeps the VMs left, and control run again goes on"
RETIRE_GONE: Final = (
    "{name} is no VM of the fleet's pools now (the pool {pool} on the host {host} read last), so it is taken off the"
    " retire's list."
)
UNPROVED: Final = "this computer did not log in to it with your key ({why})"
UNREMOVED: Final = (
    "{name}: the retired controller's key was not taken out ({why}); it stays on the retire's list, and control"
    " --retire run again goes on from it."
)
REMOVED: Final = "{name}: the retired controller's key is out of every file sshd reads for {account}, read back so."
RETIRE_STOPPED: Final = (
    "error: the run stopped: the retire's list keeps the VMs left, and control --retire run again goes on"
)
KEYED: Final = (
    "{name}: {account} holds the fleet's key beside yours ({file}), and Proxmox's cloud-init keys for it are the"
    " fleet's key."
)
ELSEWHERE: Final = "{keyed} But {sources}."
UNSAID: Final = (
    "{name}'s sshd did not say which files it reads, so the fleet's line is in {file}, which sshd reads unless its"
    " sshd_config names other files"
)
FILE_SAID: Final = {
    "absent": "{file}'s folder is not there",
    "declined": "{file} holds a copy of its line commented out, which is taken as your no: take that line out first",
    "refused": "{file} was not changed ({why})",
    "failed": "{file} was not written ({why})",
}


class Refused(Exception):
    """The hand-over of the VMs stops, in one sentence: the VMs left stay on the record's list."""


def owned(host: Host, tail: str = STAYS, handed: Collection[str] = ()) -> tuple[fleet.Target, ...]:
    """The VMs of host's pool the fleet owns, in the pool's order (fleet.members, fleet.refusal): Refused, ending in
    tail, where the pool, or a member of it, which may be one of them, could not be read, or where one of them has a
    name the record's list cannot hold (machines.name_refusal), shares its name, or, not handed over yet (its identity
    not in handed), is not running."""
    from ..fleet import machines as names

    try:
        found = fleet.members(host)
    except fleet.Refused as refused:
        why = one_line(str(refused), 300).removeprefix("error: ")
        raise Refused(UNLISTED.format(why=why, tail=tail)) from None
    unread = [each.unread for each in found if each.unread]
    if unread:
        raise Refused(UNLISTED.format(why=one_line(unread[0], 300), tail=tail))
    ours = tuple(each for each in found if not fleet.refusal(each))
    seen: set[str] = set()
    for each in ours:
        why = names.name_refusal(each.name)
        if why:
            raise Refused(UNNAMED.format(name=each.name or f"VMID {each.vmid}", why=why, tail=tail))
        if each.name.casefold() in seen:
            raise Refused(TWICE.format(name=each.name, tail=tail))
        seen.add(each.name.casefold())
    still = [each.name for each in ours if not each.running and each.identity not in handed]
    if still:
        raise Refused(STILL.format(names=", ".join(still), tail=tail))
    return ours


def every(
    hosts: Sequence[Host], tail: str = STAYS, handed: Collection[str] = ()
) -> tuple[tuple[fleet.Target, ...], ...]:
    """owned(host, tail, handed) for each of the fleet's hosts, in their order: Refused, saying TWICE, where two VMs of
    them, on one host or two, share a name, which the record's list holds once."""
    found = tuple(owned(host, tail, handed) for host in hosts)
    seen: set[str] = set()
    for each in (target for one in found for target in one):
        if each.name.casefold() in seen:
            raise Refused(TWICE.format(name=each.name, tail=tail))
        seen.add(each.name.casefold())
    return found


def split(found: Sequence[Sequence[fleet.Target]], names: Sequence[str]) -> tuple[tuple[str, ...], ...]:
    """names, a list of VMs to hand over, split by the host each is on as found (every's) gives them: a name on no host
    goes with the first, whose read says it is gone."""
    on = [{each.name.casefold() for each in one} for one in found]
    anywhere = set().union(*on)
    return tuple(
        tuple(name for name in names if name.casefold() in mine or (at == 0 and name.casefold() not in anywhere))
        for at, mine in enumerate(on)
    )


def missing(found: Sequence[fleet.Target], handed: Collection[str], left: Sequence[str]) -> tuple[str, ...]:
    """The names of found, VMs the fleet owns, neither on the list left nor handed over (their identity in handed)."""
    on = {name.casefold() for name in left}
    return tuple(each.name for each in found if each.identity not in handed and each.name.casefold() not in on)


def _file_said(found: keylines.File) -> str:
    return FILE_SAID[found.state].format(file=found.file, why=found.why)


def fleet_account(automation: str, user: str) -> str:
    """The account a VM's fleet key is put on, and a controller's reach logs in as (control/job/reach.py): the
    automation account its record names, else vm_user's (user)."""
    return automation or user


async def _one(
    ctx: Context,
    host: Host,
    route: routes.Route,
    admin: Administrator,
    name: str,
    key: ssh_keys.Key,
    ids: tuple[str, str],
) -> tuple[str, str]:
    """name handed over: the fleet's key put on its account (the record's automation account, else vm_user's) over its
    master, then its cloud-init keys set to it as the administrator; what it says, and the VM's identity ("" where no
    VM of the pool is name now, GONE)."""
    import asyncio

    try:
        found = await asyncio.to_thread(fleet.requested, host, (name,), change=True)
    except fleet.Missing:
        return GONE.format(name=name, pool=host.pool, host=host.name), ""
    except fleet.Refused as refused:
        raise Refused(UNKEYED.format(name=name, why=one_line(str(refused), 300).removeprefix("error: "))) from None
    [target] = found.targets
    if not target.address:
        raise Refused(UNADDRESSED.format(name=name))
    account = fleet_account(target.record.automation if target.record is not None else "", target.user)
    try:
        [reached] = await route.targets([dataclasses.replace(target, user=account)])
        master = await route.ensure(reached)
    except routes.Refused as refused:
        raise Refused(UNKEYED.format(name=name, why=refused.sentence.removeprefix("error: ").rstrip("."))) from None
    if master is not None and not master.ok:
        raise Refused(UNKEYED.format(name=name, why=one_line(master.said, 300)))
    password = remote.Password(lambda: host.password)
    added = await keylines.add(
        ctx.job,
        reached,
        key,
        fleet=ids[0],
        controller=ids[1],
        env=dict(host.environ),
        password=password,
        python=PYTHON,
        become_exe=SUDO,
    )
    if isinstance(added, keylines.NotReached):
        raise Refused(UNKEYED.format(name=name, why=one_line(added.why, 300)))
    if isinstance(added, keylines.File):
        raise Refused(UNKEYED.format(name=name, why=_file_said(added)))
    assert target.owned is not None
    try:
        await asyncio.to_thread(outside.machine_keys, admin, target.owned, keylines.product_line(key, *ids))
    except (ProxmoxError, TransportError) as error:
        why = f"its cloud-init keys in Proxmox were not written: {one_line(str(error), 300)}"
        raise Refused(UNKEYED.format(name=name, why=why)) from None
    keyed = KEYED.format(name=name, account=reached.account, file=added.file)
    unsaid = (UNSAID.format(name=name, file=added.file),) if added.source == keylines.DEFAULTED else ()
    sources = (*unsaid, *((keylines.COMMAND.format(name=name),) if added.command else ()))
    return (ELSEWHERE.format(keyed=keyed, sources="; ".join(sources)) if sources else keyed), target.identity


async def handed(
    ctx: Context,
    host: Host,
    admin: Administrator,
    names: Sequence[str],
    key: ssh_keys.Key,
    *,
    fleet_id: str,
    controller: str,
    done: Callable[[str, str], None],
) -> tuple[str, ...]:
    """Each VM of names handed over in turn, its line in the product's form naming fleet_id and controller, done(name,
    its identity) called once it is: what each says. Refused, in one sentence, at the first VM refused or where the run
    stops before a VM or after the last, the rest left."""
    import asyncio

    if not names:
        return ()
    try:
        route = await routes.settle(ctx, host)
    except routes.Refused as refused:
        raise Refused(UNROUTED.format(why=refused.sentence.removeprefix("error: ").rstrip("."))) from None
    told: list[str] = []
    for name in names:
        if ctx.stopping.is_set():
            raise Refused(STOPPED)
        said, identity = await _one(ctx, host, route, admin, name, key, (fleet_id, controller))
        told.append(said)
        await asyncio.to_thread(done, name, identity)
    if ctx.stopping.is_set():
        raise Refused(STOPPED)
    return tuple(told)


async def _logged_in(
    ctx: Context, host: Host, route: routes.Route, name: str
) -> tuple[fleet.Target, runner.Target] | str | None:
    """name as a VM of the fleet's, read for reading alone, and this computer logged in to the account its fleet key
    is on, by the person's key over its master: the two, why not, or None where no VM of the pool is name now."""
    import asyncio

    try:
        found = await asyncio.to_thread(fleet.requested, host, (name,), change=False)
    except fleet.Missing:
        return None
    except fleet.Refused as refused:
        return one_line(str(refused), 300).removeprefix("error: ")
    [target] = found.targets
    refused = fleet.refusal(target)
    if refused:
        return one_line(refused, 300).removeprefix("error: ")
    if not target.address:
        return "it has no address, as it is stopped or its guest agent does not answer"
    account = fleet_account(target.record.automation if target.record is not None else "", target.user)
    try:
        [reached] = await route.targets([dataclasses.replace(target, user=account)])
        master = await route.ensure(reached)
    except routes.Refused as refused:
        return refused.sentence.removeprefix("error: ").rstrip(".")
    if master is not None and not master.ok:
        return one_line(master.said, 300)
    return target, reached


async def proved(ctx: Context, host: Host, names: Sequence[str]) -> tuple[tuple[str, str], ...]:
    """Each VM of names, in turn, logged in to by this computer with the person's key as the account its fleet key is
    on (control --retire's step 6): each name with "" where it was proved, UNPROVED's why where not, and RETIRE_GONE
    where no VM of the pool is that name now."""
    if not names:
        return ()
    try:
        route = await routes.settle(ctx, host)
    except routes.Refused as refused:
        why = refused.sentence.removeprefix("error: ").rstrip(".")
        return tuple((name, UNPROVED.format(why=why)) for name in names)
    told: list[tuple[str, str]] = []
    for name in names:
        found = await _logged_in(ctx, host, route, name)
        if found is None:
            told.append((name, RETIRE_GONE.format(name=name, pool=host.pool, host=host.name)))
        else:
            told.append((name, UNPROVED.format(why=found) if isinstance(found, str) else ""))
    return tuple(told)


async def unkeyed(
    ctx: Context, host: Host, names: Sequence[str], keys: Sequence[ssh_keys.Key], done: Callable[[str], None]
) -> tuple[str, ...]:
    """Each VM of names, in turn, its keys taken out of every file sshd reads for the account its fleet key is on, by
    this computer over the person's login (keylines.remove, J17's writer), done(name) called once its files read back
    without them or no VM of the pool is name now (control --retire's step 8): what each says. Refused, RETIRE_STOPPED,
    where the run stops before a VM; a VM not reached or a file left keeps its place on the list, said."""
    import asyncio

    if not names:
        return ()
    try:
        route = await routes.settle(ctx, host)
    except routes.Refused as refused:
        why = refused.sentence.removeprefix("error: ").rstrip(".")
        return tuple(UNREMOVED.format(name=name, why=why) for name in names)
    told: list[str] = []
    for name in names:
        if ctx.stopping.is_set():
            raise Refused(RETIRE_STOPPED)
        found = await _logged_in(ctx, host, route, name)
        if found is None:
            told.append(RETIRE_GONE.format(name=name, pool=host.pool, host=host.name))
            await asyncio.to_thread(done, name)
            continue
        if isinstance(found, str):
            told.append(UNREMOVED.format(name=name, why=found))
            continue
        try:
            removed = await keylines.remove(
                ctx.job,
                found[1],
                keys,
                name=name,
                env=dict(host.environ),
                password=remote.Password(lambda: host.password),
                python=PYTHON,
                become_exe=SUDO,
            )
        except keylines.Refused as refused:
            told.append(UNREMOVED.format(name=name, why=one_line(str(refused), 300)))
            continue
        if isinstance(removed, keylines.NotReached):
            told.append(UNREMOVED.format(name=name, why=one_line(removed.why, 300)))
            continue
        left = [each.said(name) for each in removed.files if each.state in ("refused", "failed")]
        if left:
            told.append(UNREMOVED.format(name=name, why="; ".join(left)))
            continue
        told.append(" ".join((REMOVED.format(name=name, account=found[1].account), *removed.said(name))))
        await asyncio.to_thread(done, name)
    return tuple(told)
