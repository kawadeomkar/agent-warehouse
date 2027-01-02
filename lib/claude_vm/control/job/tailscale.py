"""The kinds names.START_TAILSCALE and names.CHECK_TAILSCALE, Tailscale's web login at a client (card L21m,
docs/architecture/engine/11-control.md §16.11): each reads the VM by a changing read of its host first; a start runs
one keyless tailscale up where web.possible holds and ends with the page, the sign-in marked pending; a check reads the
node once and adopts a sign-in of the role's signed in, any other login reported and left; each writes the record's
joined once a login is seen or a sign-in is under way. Neither waits on a person."""

from __future__ import annotations

import dataclasses
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.job import take
from claude_vm.control.service import jobs
from claude_vm.control.service.signins import PLACE
from claude_vm.schema import printer
from claude_vm.schema.words import Line

if TYPE_CHECKING:
    from claude_vm.control.job.images import Opened
    from claude_vm.control.job.main import Context
    from claude_vm.engine import fleet
    from claude_vm.engine.record import Record
    from claude_vm.guest.layer2 import tailscale as layer
    from claude_vm.guest.layer2.step import Context as Step

START: Final = names.START_TAILSCALE
CHECK: Final = names.CHECK_TAILSCALE
KINDS: Final = (START, CHECK)
EVENT: Final = "tailscale"
WAITING: Final = "waiting"
SIGNED: Final = "signed_in"
NONE: Final = "none"
UNTRUSTED: Final = (
    "tailscale on {machine} gave a page that is not {whose}'s sign-in page, so it is not shown: journalctl -u"
    " tailscaled on {machine} says where it came from"
)
NOT_YET: Final = "{machine}: Tailscale is not signed in yet ({state})"
ELSEWHERE: Final = "the machine reached is not the one the job names, so its Tailscale was not read"
UNRECORDED: Final = "{machine} has had a Tailscale login, but its record could not say so: {why} {deploy} records it."


def grant(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """The grant a start's or check's job is opened with (starter.Grants): its kind, for the machine it names."""
    return (method, take.asked(arguments)) if method in KINDS else None


def hosted(asked: Mapping[str, object]) -> tuple[str, ...]:
    """The host whose change token the job's grant is opened with (Allowed.hosted): its place's, as the service gave
    it; none where it gave none, which the job's reach then refuses."""
    arguments = asked.get("arguments")
    place = arguments.get(PLACE) if isinstance(arguments, Mapping) else None
    host = place.get("host") if isinstance(place, Mapping) else None
    return (host,) if isinstance(host, str) and host else ()


PLAN: Final = jobs.Plan(take._locks, lambda arguments: ["tailscale"], reached=hosted)
Opener = Callable[["Context", str, Sequence[str]], Awaitable["Opened"]]


@dataclass(frozen=True)
class Web:
    """The work of either kind (start where starts, else check): machine reaches the machine the job names
    (main.Reach.machine), opened opens its host (main.Reach.opened) for the VM's record."""

    machine: Callable[[Context, str], Awaitable[Step]]
    opened: Opener
    starts: bool

    async def __call__(self, ctx: Context) -> str:
        from claude_vm.control.job import reach
        from claude_vm.control.job.main import Refused
        from claude_vm.engine import configure
        from claude_vm.fleet.opened import Refused as Unopened
        from claude_vm.fleet.opened import sentence

        identity = take.asked(ctx.arguments)
        place = reach.placed(ctx.arguments.get(PLACE))
        try:
            opened = await self.opened(ctx, place.host, ())
        except Unopened as refused:
            raise Refused(sentence(refused)) from None
        try:
            vm = await _read(opened, place.name, identity)
            step = await self.machine(ctx, identity)
            if step.target.identity != identity:
                raise Refused(ELSEWHERE)
            ctx.register(step.job)
            settings = {**step.settings, **_kept(vm.record), **configure.tailscale_of(vm)}
            held = _Held(opened, vm, dataclasses.replace(step, settings=settings), identity)
            return await _worked(ctx, held, self.starts)
        finally:
            opened.host.close()


@dataclass(frozen=True)
class _Held:
    """What a job works on: its host opened, the VM as its changing read found it, its step context (ctx, with what
    configure.tailscale_of gives of the VM) and the identity the job names."""

    opened: Opened
    vm: fleet.Target
    ctx: Step
    identity: str


def _kept(held: Record | None) -> dict[str, str]:
    """The VPN setting a VM's record (held) keeps off, as an agent's deploy that made it with vpn=none left it."""
    from claude_vm.engine import configure
    from claude_vm.schema import switches

    return {name: switches.CREATES[name] for name in configure.kept_off(held) if name in switches.CREATES}


async def _read(opened: Opened, name: str, identity: str) -> fleet.Target:
    """name's VM on opened's host by a changing read (fleet.requested), as a computer's login reads it: Refused, in
    the read's words, where it is not the fleet's to change, or is another machine than identity's."""
    import asyncio

    from claude_vm.control.job.main import Refused
    from claude_vm.engine import fleet
    from claude_vm.fleet.opened import sentence

    try:
        found = await asyncio.to_thread(fleet.requested, opened.host, (name,), change=True, addresses=False)
    except fleet.Refused as refused:
        raise Refused(sentence(refused)) from None
    vm = found.targets[0] if len(found.targets) == 1 else None
    if vm is None or vm.identity != identity:
        raise Refused(ELSEWHERE)
    return vm


async def _worked(ctx: Context, held: _Held, starts: bool) -> str:
    """A start's or a check's work on held, its event emitted: how the job ends."""
    from claude_vm.guest.layer2 import tailscale as layer
    from claude_vm.guest.signin import tailscale as web

    step, identity = held.ctx, held.identity
    want = layer.wanted(step, keyless=True)
    timeout, _ = web.held(step)
    found = await layer.read(step, want)
    if not want.chosen or not found.installed:
        said, left = web.nothing(want)
        ctx.emit(EVENT, identity, said, state=NONE, **_left(left))
        return "succeeded"
    if found.signed_in or not starts:
        return await _checked(ctx, held, want, found)
    if not web.possible(found, want):
        return await _reported(ctx, held, want, found)
    page = await web._start(step, want)
    if not page:
        return await _checked(ctx, held, want, await layer.read(step, want))
    if not web.trusted(page, want.server):
        whose = "your control server" if want.server else "Tailscale"
        ctx.emit(EVENT, identity, UNTRUSTED.format(machine=want.name, whose=whose), state=NONE)
        return "failed"
    await layer.mark(step, want, layer.PENDING)
    if not await _recorded(ctx, held, True):
        return "failed"
    said = web.page_said(want, page, opens=False, timeout=timeout)
    ctx.emit(EVENT, identity, said, state=WAITING, page=page, timeout=timeout)
    return "succeeded"


async def _checked(ctx: Context, held: _Held, want: layer.Wanted, found: layer.Found) -> str:
    """found's node said once: a sign-in of the role's signed in (decide's adopt) settled and its node key marked as a
    computer's run marks it, the role's own login said signed in, any other reported and left; else not yet."""
    from claude_vm.guest.layer2 import tailscale as layer

    if found.backend not in layer.SIGNED_IN:
        if not await _recorded(ctx, held, found.login_seen):
            return "failed"
        ctx.emit(EVENT, held.identity, NOT_YET.format(machine=want.name, state=found.backend or "?"), state=WAITING)
        return "succeeded"
    if not layer.decide(found, want).adopt:
        return await _reported(ctx, held, want, found)
    found = await layer.settle(held.ctx, want, found)
    if found.signed_in:
        await layer.mark(held.ctx, want, found.node_key)
        found = dataclasses.replace(found, joined_text=found.node_key)
    if not await _recorded(ctx, held, found.login_seen):
        return "failed"
    said, left = layer.reported(found, want, layer.Joined(changed=True))
    ctx.emit(EVENT, held.identity, said, state=SIGNED if found.signed_in else WAITING, **_left(left))
    return "succeeded"


async def _reported(ctx: Context, held: _Held, want: layer.Wanted, found: layer.Found) -> str:
    """A node the job neither starts nor adopts a sign-in on, said as a computer's run reports it and left: signed in
    where the login is the role's own, else none, with what is left to do."""
    from claude_vm.guest.layer2 import tailscale as layer

    if not await _recorded(ctx, held, found.login_seen):
        return "failed"
    said, left = layer.reported(found, want, layer.Joined())
    state = SIGNED if found.signed_in and found.login_ours else NONE
    ctx.emit(EVENT, held.identity, said, state=state, **_left(left))
    return "succeeded"


def _left(left: str) -> dict[str, str]:
    """An event's line for NEXT STEPS, where the report leaves one (layer.reported's second part)."""
    return {"left": left} if left else {}


async def _recorded(ctx: Context, held: _Held, seen: bool) -> bool:
    """held's VM's record naming Tailscale, as configure's plan of members has it, written where seen (a login seen
    or a sign-in under way) and the record lacks it, as a computer's run writes it (signin_tailscale._record):
    whether it holds; where the write failed, UNRECORDED said, with the deploy line that records it."""
    import asyncio

    from claude_vm.engine import configure
    from claude_vm.guest.layer2 import tailscale as layer
    from claude_vm.text import one_line

    vm = held.vm
    if not seen or held.ctx.settings.get(layer.ALLOWED) is False or vm.owned is None:
        return True
    vpns = configure.joined(vm, True)
    if vm.record is not None and tuple(vm.record.joined) == vpns:
        return True
    try:
        await asyncio.to_thread(configure.record_joined, held.opened.host.client, vm.owned, vpns)
    except Exception as error:
        why = one_line(str(error), None) or type(error).__name__
        made = Line("deploy", {"names": [vm.name], "tags": EVENT}, host_flag="")
        deploy = printer.line(made.verb, made.values, refused=False, host_flag=made.host_flag)
        said = printer.said(UNRECORDED, {"machine": vm.name, "why": f"{why.rstrip('.')}.", "deploy": made})
        ctx.emit(EVENT, held.identity, said, state=NONE, left=deploy)
        return False
    return True
