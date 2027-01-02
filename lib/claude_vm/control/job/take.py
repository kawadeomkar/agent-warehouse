"""The kind names.TAKE_MACHINE, the hand-over's end (card L19c, docs/architecture/engine/12-handover.md §16.12): one
machine the fleet's record hands over, reached by its identity (reach.Machines) as its automation account, proving the
fleet key through the relay, and in the same reach every other key's line taken off that account (keylines' only). A
machine refused, or holding no line of the fleet key, keeps every key; one reached as vm_user's own account is settled
as kept (UNACCOUNTED), nothing asked of it."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.service import jobs
from claude_vm.control.service.signins import PLACE

if TYPE_CHECKING:
    from claude_vm.control.job.main import Context
    from claude_vm.guest import keys as ssh_keys
    from claude_vm.guest.layer2.step import Context as Step

MACHINE: Final = "machine"
ASKED: Final = (MACHINE, PLACE)
TAKEN: Final = "keys.taken"
UNACCOUNTED: Final = "keys.unaccounted"
GONE: Final = "machine.gone"
REMOVED: Final = "removed"
LIST_MOST: Final = 5.0
UNASKED: Final = f"{names.TAKE_MACHINE} takes machine, a machine's identity, and its place alone"
ELSEWHERE: Final = "the machine reached is not the one the job names, so nothing was taken off it"
UNKEYED: Final = "the relay offers no fleet key to keep, so nothing was taken off {machine}"
UNKEPT: Final = (
    "no file {machine}'s sshd reads for {account} holds a line of the fleet key, so nothing was taken off it: the"
    " person's key stays"
)
UNREACHED: Final = "{machine}'s key lines were not read or changed ({why}): the person's key stays"
UNPROVEN: Final = "nothing was taken off {machine}, since {why}: the person's key stays"
UNACCOUNTED_SAID: Final = (
    "the fleet reaches {machine} as {account}, vm_user's own account, so nothing was taken off it and the person's key"
    " stays: a fleet is taken where vm_automation_user names an account of its own"
)
SAID: Final = "{machine} answered to the fleet key, and its automation account {account} keeps that key alone"


def asked(arguments: Mapping[str, object]) -> str:
    """The identity of the machine a take names, its place beside it; Refused for any other arguments."""
    from claude_vm import checks
    from claude_vm.control.job.main import Refused

    identity = arguments.get(MACHINE)
    if not {MACHINE} <= set(arguments) <= set(ASKED) or not isinstance(identity, str):
        raise Refused(UNASKED)
    if not checks.HOST_KEY_ALIAS_RE.fullmatch(identity):
        raise Refused(UNASKED)
    return identity


def _locks(arguments: Mapping[str, object]) -> jobs.Locks:
    from claude_vm.control.job import verbs

    return verbs.placed(arguments.get(PLACE))


PLAN: Final = jobs.Plan(_locks, lambda arguments: ["take"])


def grant(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """The grant a take's job is opened with (starter.Grants): its kind, for the machine it names."""
    return (names.TAKE_MACHINE, asked(arguments)) if method == names.TAKE_MACHINE else None


async def relayed(ctx: Context) -> ssh_keys.Key:
    """The fleet key's public half, the one key the relay (SSH_AUTH_SOCK) offers this job: ssh-add -L's one line."""
    import asyncio

    from claude_vm.control.job.main import Refused
    from claude_vm.control.job.reach import SSH_ADD
    from claude_vm.guest import keys as ssh_keys

    listing = await ctx.start([SSH_ADD, "-L"], piped=True)
    try:
        out, _ = await asyncio.wait_for(listing.communicate(b""), LIST_MOST)
    except TimeoutError:
        listing.kill()
        await listing.wait()
        out = b""
    lines = [line for line in out.decode("utf-8", "replace").splitlines() if line.strip()]
    found = ssh_keys.parsed(lines[0]) if listing.returncode == 0 and len(lines) == 1 else None
    if found is None:
        raise Refused(UNKEYED.format(machine=ctx.arguments.get(MACHINE)))
    return found


@dataclass(frozen=True)
class Take:
    """The work: machine reaches the machine the job names (main.Reach.machine), key gives the key to keep."""

    machine: Callable[[Context, str], Awaitable[Step]]
    key: Callable[[Context], Awaitable[ssh_keys.Key]] = relayed

    async def __call__(self, ctx: Context) -> str:
        from claude_vm.control.job.main import Refused
        from claude_vm.guest import keylines

        identity = asked(ctx.arguments)
        key = await self.key(ctx)
        step = await self.machine(ctx, identity)
        if step.target.identity != identity:
            raise Refused(ELSEWHERE)
        account, person = step.target.account, str(step.settings.get("vm_user", ""))
        if not person:
            raise Refused(keylines.UNPERSONED)
        if account == person:
            ctx.emit(UNACCOUNTED, identity, UNACCOUNTED_SAID.format(machine=step.machine, account=account))
            return "succeeded"
        on = {"env": step.env, "password": step.password, "become_exe": step.become_exe}
        try:
            found = await keylines.only(step.job, step.target, key, person=person, **on)
        except keylines.Refused as refused:
            raise Refused(str(refused)) from None
        if isinstance(found, keylines.NotReached):
            raise Refused(UNREACHED.format(machine=step.machine, why=found.why))
        if isinstance(found, keylines.Unkept):
            raise Refused(UNKEPT.format(machine=step.machine, account=account))
        if isinstance(found, keylines.Unproven) or found.source != keylines.SSHD or found.command:
            why = "; ".join(keylines.Unproven(found.source, found.command).said(step.machine))
            raise Refused(UNPROVEN.format(machine=step.machine, why=why))
        left = [each.said(step.machine) for each in found.files if each.state in ("refused", "failed")]
        if left:
            raise Refused("; ".join(left))
        removed = sum(each.count for each in found.files if each.state == "removed")
        said = SAID.format(machine=step.machine, account=account)
        ctx.emit(TAKEN, identity, said, account=account, **{REMOVED: removed})
        return "succeeded"
