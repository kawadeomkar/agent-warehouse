"""control's hand-over of the fleet's VMs on its one host (card L19, §16.11): every VM of the pool the fleet owns
listed (engine/fleet.py's members and refusal), then, one at a time, the fleet's key put on the account a run logs in
as beside the person's, over this computer's SSH, and the VM's cloud-init keys in Proxmox (sshkeys) set to the fleet's
key as the administrator. Each step reads what is there before it acts, so a run again finishes the list."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Sequence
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

PYTHON: Final = bundle.PYTHON
SUDO: Final = remote.SUDO
UNLISTED: Final = "error: {why}; control hands every VM of the fleet over, so it lists them all first: {tail}"
STAYS: Final = "what was made stays, and control run again goes on"
UNROUTED: Final = "error: {why}: no VM was handed over, what was made stays, and control run again goes on"
GONE: Final = "{name} is no VM of the pool {pool} now, so it is taken off the hand-over's list."
UNADDRESSED: Final = (
    "error: {name} has no address, as it is stopped or its guest agent does not answer: start it and run control"
    " again; it keeps your key, and the hand-over's list keeps it"
)
UNKEYED: Final = (
    "error: {name} did not take the fleet's key ({why}): it keeps your key, the hand-over's list keeps it, and control"
    " run again goes on from it"
)
STOPPED: Final = "error: the run stopped: the hand-over's list keeps the VMs left, and control run again goes on"
KEYED: Final = (
    "{name}: {account} holds the fleet's key beside yours ({file}), and Proxmox's cloud-init keys for it are the"
    " fleet's key."
)
FILE_SAID: Final = {
    "absent": "{file}'s folder is not there",
    "declined": "{file} holds a copy of its line commented out, which is taken as your no: take that line out first",
    "refused": "{file} was not changed ({why})",
    "failed": "{file} was not written ({why})",
}


class Refused(Exception):
    """The hand-over of the VMs stops, in one sentence: the VMs left stay on the record's list."""


def _owned(found: Sequence[fleet.Target]) -> tuple[str, ...]:
    return tuple(each.name for each in found if not fleet.refusal(each))


def listed(host: Host, tail: str = STAYS) -> tuple[str, ...]:
    """The names of the VMs of host's pool the fleet owns, in the pool's order (fleet.members, fleet.refusal): Refused,
    ending in tail, where the pool, or a member of it, which may be one of them, could not be read."""
    try:
        found = fleet.members(host)
    except fleet.Refused as refused:
        why = one_line(str(refused), 300).removeprefix("error: ")
        raise Refused(UNLISTED.format(why=why, tail=tail)) from None
    unread = [each.unread for each in found if each.unread]
    if unread:
        raise Refused(UNLISTED.format(why=one_line(unread[0], 300), tail=tail))
    return _owned(found)


def _file_said(found: keylines.File) -> str:
    return FILE_SAID[found.state].format(file=found.file, why=found.why)


async def _one(
    ctx: Context,
    host: Host,
    route: routes.Route,
    admin: Administrator,
    name: str,
    key: ssh_keys.Key,
    ids: tuple[str, str],
) -> str:
    """name handed over: the fleet's key put on its account (the record's automation account, else vm_user's) over its
    master, then its cloud-init keys set to it as the administrator; GONE where no VM of the pool is name now."""
    import asyncio

    try:
        found = await asyncio.to_thread(fleet.requested, host, (name,), change=True)
    except fleet.Missing:
        return GONE.format(name=name, pool=host.pool)
    except fleet.Refused as refused:
        raise Refused(UNKEYED.format(name=name, why=one_line(str(refused), 300).removeprefix("error: "))) from None
    [target] = found.targets
    if not target.address:
        raise Refused(UNADDRESSED.format(name=name))
    account = target.record.automation if target.record is not None and target.record.automation else target.user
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
        await asyncio.to_thread(outside.machine_keys, admin, target.owned, f"{key.type} {key.data}")
    except (ProxmoxError, TransportError) as error:
        why = f"its cloud-init keys in Proxmox were not written: {one_line(str(error), 300)}"
        raise Refused(UNKEYED.format(name=name, why=why)) from None
    return KEYED.format(name=name, account=reached.account, file=added.file)


async def handed(
    ctx: Context,
    host: Host,
    admin: Administrator,
    names: Sequence[str],
    key: ssh_keys.Key,
    *,
    fleet_id: str,
    controller: str,
    done: Callable[[str], None],
) -> tuple[str, ...]:
    """Each VM of names handed over in turn, its line in the product's form naming fleet_id and controller, done(name)
    called once it is: what each says. Refused, in one sentence, at the first VM refused or once the run stops, the
    rest left."""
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
        told.append(await _one(ctx, host, route, admin, name, key, (fleet_id, controller)))
        await asyncio.to_thread(done, name)
    return tuple(told)
