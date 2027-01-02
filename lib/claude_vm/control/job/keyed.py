"""The kind names.RETIRE_KEYED, the retire's step 6 at the held controller (card L68b, §16.12 of
docs/architecture/engine/12-handover.md): one VM the retire names, read by a changing read of its host, its cloud-init
keys in Proxmox given the person's (vm_ssh_public_keys) beside every other key they held, the fleet key's line out by
its key; where it runs, each of the person's keys put on the account its fleet key is on, as that account through the
relay; a stopped one is not started, and is left to a start in Proxmox itself."""

from __future__ import annotations

import dataclasses
import urllib.parse
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.job import take
from claude_vm.control.service import jobs
from claude_vm.control.service.signins import PLACE
from claude_vm.schema.printer import said
from claude_vm.schema.words import PLACEHOLDER, Line

if TYPE_CHECKING:
    from claude_vm.control.job.images import Opened
    from claude_vm.control.job.main import Context
    from claude_vm.engine import fleet
    from claude_vm.guest import keys as ssh_keys
    from claude_vm.guest.layer2.step import Context as Step
    from claude_vm.pve.answers import VmConfig

    Opener = Callable[[Context, str, Sequence[str]], Awaitable[Opened]]

KEYS: Final = "vm_ssh_public_keys"
KEYED: Final = "keys.put"
UNREACHED: Final = "keys.unreached"
UNKEYED: Final = (
    "{name}: vm_ssh_public_keys lists no key of the person's an account takes, the fleet key's aside, so no key was put"
    " on it: {line} lists yours"
)
ELSEWHERE: Final = "the VM read is not the one the job names, so no key was put on it"
UNWRITTEN: Final = "{name}'s cloud-init keys in Proxmox were not written ({why}), so no key was put on it"
NOT_PUT: Final = "{name}: your keys were not put on {account} ({why}); its cloud-init keys in Proxmox are yours now"
SAID: Final = (
    "{name}: {account} holds your keys beside the fleet's ({file}), and Proxmox's cloud-init keys for it are yours."
)
STOPPED: Final = (
    "{name} is stopped, so your keys were not put on {account}: Proxmox's cloud-init keys for it are yours now; no aw"
    " run starts a VM on the retire's list, so start it in Proxmox itself, and the retire's run again puts them there"
)


def grant(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """The grant a key job is opened with (starter.Grants): its kind, for the machine it names."""
    return (method, take.asked(arguments)) if method == names.RETIRE_KEYED else None


def _hosted(asked: Mapping[str, object]) -> tuple[str, ...]:
    from claude_vm.control.job import tailscale

    return tailscale.hosted(asked)


PLAN: Final = jobs.Plan(take._locks, lambda arguments: ["keyed"], reached=_hosted)


def persons(values: Mapping[str, object], fleet_key: ssh_keys.Key) -> tuple[str, ...]:
    """The person's key lines vm_ssh_public_keys lists (keylines.person_line each), each key once, in its order, the
    fleet key under any comment left out (review 697 M2)."""
    from claude_vm.guest import keylines
    from claude_vm.guest import keys as ssh_keys

    found = values.get(KEYS)
    listed = getattr(found, "value", found)
    lines: list[str] = []
    seen = {fleet_key.fingerprint}
    for each in listed if isinstance(listed, (list, tuple)) else ():
        line = keylines.person_line(each)
        key = ssh_keys.parsed(line) if line is not None else None
        if line is not None and key is not None and key.fingerprint not in seen:
            seen.add(key.fingerprint)
            lines.append(line)
    return tuple(lines)


def cloud_keys(held: str, lines: Sequence[str], fleet_key: ssh_keys.Key) -> str:
    """The cloud-init keys a VM keeps after step 6 (review 656: the fleet's line out by its key, never its text):
    held's lines (sshkeys as Proxmox gives them, percent-encoded) of a key neither the fleet's nor listed, then
    lines but the fleet key's."""
    from claude_vm.guest import keys as ssh_keys

    lines = [each for each in lines if getattr(ssh_keys.parsed(each), "fingerprint", None) != fleet_key.fingerprint]
    listed = {key.fingerprint for key in map(ssh_keys.parsed, lines) if key is not None}
    kept = []
    for each in urllib.parse.unquote(held).splitlines():
        key = ssh_keys.parsed(each)
        if key is not None and key.fingerprint != fleet_key.fingerprint and key.fingerprint not in listed:
            kept.append(each.strip())
    return "\n".join([*kept, *lines])


@dataclasses.dataclass(frozen=True)
class Keyed:
    """The work: machine reaches the machine the job names (main.Reach.machine), opened opens its host
    (main.Reach.opened), key gives the fleet key the relay offers."""

    machine: Callable[[Context, str], Awaitable[Step]]
    opened: Opener
    key: Callable[[Context], Awaitable[ssh_keys.Key]] = take.relayed

    async def __call__(self, ctx: Context) -> str:
        import asyncio

        from claude_vm.control.job import reach
        from claude_vm.control.job.main import Refused
        from claude_vm.control.machines import fleet_account
        from claude_vm.fleet.opened import Refused as Unopened
        from claude_vm.fleet.opened import sentence

        identity = take.asked(ctx.arguments)
        place = reach.placed(ctx.arguments.get(PLACE))
        fleet_key = await self.key(ctx)
        lines = persons(ctx.values(place.host, place.name), fleet_key)
        if not lines:
            line = Line("settings", {"name": KEYS, "value": PLACEHOLDER}, host_flag="")
            raise Refused(said(UNKEYED, {"name": place.name, "line": line}))
        try:
            opened = await self.opened(ctx, place.host, ())
        except Unopened as refused:
            raise Refused(sentence(refused)) from None
        try:
            vm = await _read(opened, place.name, identity)
            await asyncio.to_thread(_written, opened, vm, place.name, lines, fleet_key)
        finally:
            opened.host.close()
        if not vm.running:
            account = fleet_account(vm.record.automation if vm.record is not None else "", vm.user)
            ctx.emit(UNREACHED, identity, STOPPED.format(name=place.name, account=account))
            return "succeeded"
        step = await self.machine(ctx, identity)
        if step.target.identity != identity:
            raise Refused(ELSEWHERE)
        file = await _put(step, place.name, lines)
        account = step.target.account
        ctx.emit(KEYED, identity, SAID.format(name=place.name, account=account, file=file), account=account)
        return "succeeded"


async def _read(opened: Opened, name: str, identity: str) -> fleet.Target:
    """name's VM on opened's host by a changing read (fleet.requested): Refused, in the read's words, where it is not
    the fleet's to change, or is another machine than identity's (ELSEWHERE)."""
    import asyncio

    from claude_vm.control.job.main import Refused
    from claude_vm.engine import fleet
    from claude_vm.fleet.opened import sentence

    try:
        found = await asyncio.to_thread(fleet.requested, opened.host, (name,), change=True, addresses=False)
    except fleet.Refused as refused:
        raise Refused(sentence(refused)) from None
    vm = found.targets[0] if len(found.targets) == 1 else None
    if vm is None or vm.identity != identity or vm.owned is None:
        raise Refused(ELSEWHERE)
    return vm


def _written(opened: Opened, vm: fleet.Target, name: str, lines: Sequence[str], fleet_key: ssh_keys.Key) -> None:
    """vm's cloud-init keys made cloud_keys' by an edit held to its read (client.edit_config); Refused where the write
    fails."""
    from claude_vm.control.job.main import Refused
    from claude_vm.pve.answers import ProxmoxError
    from claude_vm.text import one_line
    from claude_vm.vendors.transport import TransportError

    def edit(config: VmConfig) -> dict[str, str] | None:
        held = str(config.values.get("sshkeys") or "")
        wanted = cloud_keys(held, lines, fleet_key)
        return None if urllib.parse.unquote(held).strip() == wanted else {"sshkeys": wanted}

    assert vm.owned is not None
    try:
        opened.host.client.edit_config(vm.owned, edit)
    except (ProxmoxError, TransportError) as error:
        raise Refused(UNWRITTEN.format(name=name, why=one_line(str(error), 300))) from None


async def _put(step: Step, name: str, lines: Sequence[str]) -> str:
    """Each of lines put on step's account (keylines.add_person) in turn: the file the last holds; Refused, naming the
    account and why, where one is not."""
    from claude_vm.control.job.main import Refused
    from claude_vm.control.machines import FILE_SAID
    from claude_vm.guest import keylines

    file = ""
    on = {"env": step.env, "password": step.password, "become_exe": step.become_exe}
    for line in lines:
        added = await keylines.add_person(step.job, step.target, line, **on)
        if isinstance(added, keylines.NotReached):
            why = added.why
        elif isinstance(added, keylines.File):
            said = FILE_SAID[added.state].format(file=added.file, why=added.why)
            why = keylines.unadded(added) if added.state == "refused" else said
        else:
            file = added.file
            continue
        raise Refused(NOT_PUT.format(name=name, account=step.target.account, why=why))
    return file
