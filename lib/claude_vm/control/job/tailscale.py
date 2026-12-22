"""The kinds names.START_TAILSCALE and names.CHECK_TAILSCALE, Tailscale's web login at a client (card L21m,
docs/architecture/engine/11-control.md §16.11): a start job runs one keyless tailscale up on the machine, reads the page
tailscaled keeps, held to Tailscale's own or tailscale_login_server's, marks the sign-in pending and ends; a check job
reads the node's state once and, signed in, marks its node key as a computer's run does. Neither waits on a person:
the client opens the page and asks again."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.job import take
from claude_vm.control.service import jobs

if TYPE_CHECKING:
    from claude_vm.control.job.main import Context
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


def grant(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """The grant a start's or check's job is opened with (starter.Grants): its kind, for the machine it names."""
    return (method, take.asked(arguments)) if method in KINDS else None


PLAN: Final = jobs.Plan(take._locks, lambda arguments: ["tailscale"])


@dataclass(frozen=True)
class Web:
    """The work of either kind (start where starts, else check): machine reaches the machine the job names
    (main.Reach.machine)."""

    machine: Callable[[Context, str], Awaitable[Step]]
    starts: bool

    async def __call__(self, ctx: Context) -> str:
        from claude_vm.control.job.main import Refused
        from claude_vm.guest.layer2 import tailscale as layer
        from claude_vm.guest.signin import tailscale as web

        identity = take.asked(ctx.arguments)
        step = await self.machine(ctx, identity)
        if step.target.identity != identity:
            raise Refused(take.ELSEWHERE)
        ctx.register(step.job)
        want = layer.wanted(step, keyless=True)
        timeout, _ = web.held(step)
        found = await layer.read(step, want)
        if not want.chosen or not found.installed:
            ctx.emit(EVENT, identity, web.nothing(want)[0], state=NONE)
            return "succeeded"
        if found.signed_in or not self.starts:
            return await _checked(ctx, step, identity, want, found)
        if not web.possible(found, want):
            ctx.emit(EVENT, identity, layer.reported(found, want, layer.Joined())[0], state=NONE)
            return "succeeded"
        page = await web._start(step, want)
        if not page:
            return await _checked(ctx, step, identity, want, await layer.read(step, want))
        if not web.trusted(page, want.server):
            whose = "your control server" if want.server else "Tailscale"
            ctx.emit(EVENT, identity, UNTRUSTED.format(machine=want.name, whose=whose), state=NONE)
            return "failed"
        await layer.mark(step, want, layer.PENDING)
        said = web.page_said(want, page, opens=False, timeout=timeout)
        ctx.emit(EVENT, identity, said, state=WAITING, page=page, timeout=timeout)
        return "succeeded"


async def _checked(ctx: Context, step: Step, identity: str, want: layer.Wanted, found: layer.Found) -> str:
    """found's node said once: signed in, settled and its node key marked as a computer's run marks it; else not yet."""
    from claude_vm.guest.layer2 import tailscale as layer

    if found.backend not in layer.SIGNED_IN:
        ctx.emit(EVENT, identity, NOT_YET.format(machine=want.name, state=found.backend or "?"), state=WAITING)
        return "succeeded"
    found = await layer.settle(step, want, found)
    if found.signed_in:
        await layer.mark(step, want, found.node_key)
    said = layer.reported(found, want, layer.Joined(changed=True))[0]
    ctx.emit(EVENT, identity, said, state=SIGNED if found.signed_in else WAITING)
    return "succeeded"
