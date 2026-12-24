"""The work of a Claude sign-in's three jobs (cards L27, L21e): its start leaves claude waiting on its machine by the
keeper, its complete takes the attempt's code (or where a client's browser came back to, card L21k) from the key
holder, once, and hands it on, and its cancel ends the
waiting claude; each says the attempt in `signin` events, never its code
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import dataclasses
import functools
import math
from collections.abc import Awaitable, Callable, Mapping
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from claude_vm.control.service.signins import (
    ATTEMPT,
    CANCEL,
    CODE,
    COMPLETE,
    EVENT,
    HELD,
    IDENTITY,
    MACHINE,
    START,
)
from claude_vm.guest.layer2.step import Failed
from claude_vm.guest.signin import claude, keeper

if TYPE_CHECKING:
    from claude_vm.control.job import main
    from claude_vm.guest.layer2.step import Context as Step

Reach = Callable[["main.Context", str, str], Awaitable["Step"]]
KEPT: Final = ("waiting", "signed_in")


def works(reach: Reach) -> Mapping[str, main.Work]:
    """The three kinds' work, each reaching its machine through reach, by the identity the service resolved at
    admission and the name asked, which gives that machine's step context for the job and its base run; refused where
    the machine reached is another."""
    return MappingProxyType(
        {
            START: functools.partial(_start, reach),
            COMPLETE: functools.partial(_complete, reach),
            CANCEL: functools.partial(_cancel, reach),
        }
    )


async def _start(reach: Reach, ctx: main.Context) -> str:
    attempt = str(ctx.arguments[ATTEMPT])
    on = await _reached(reach, ctx)
    try:
        lasts = math.floor(claude.bounds(on.settings).deadline)
    except Failed:
        lasts = 0
    signin = await keeper.start(on, told=functools.partial(_told, ctx, attempt, lasts))
    return "succeeded" if signin.state == "waiting" else "failed"


async def _complete(reach: Reach, ctx: main.Context) -> str:
    attempt = str(ctx.arguments[ATTEMPT])
    held = held_of(ctx.arguments.get(HELD))
    code = await ctx.take(CODE)
    returning = keeper.returning(code)
    if returning and keeper.callback(held, code) is None:
        from claude_vm.control.job import main

        raise main.Refused("The address given is not the attempt's own callback.")
    on = await _reached(reach, ctx)
    told = functools.partial(_told, ctx, attempt, 0)
    if not returning:
        signin = await keeper.complete(on, held, code, told=told)
        return "succeeded" if signin.state in KEPT else "failed"
    signin = await keeper.returned(on, held, code, told=told)
    return "succeeded" if signin.state == "signed_in" else "failed"


async def _cancel(reach: Reach, ctx: main.Context) -> str:
    attempt = str(ctx.arguments[ATTEMPT])
    held = held_of(ctx.arguments.get(HELD))
    on = await _reached(reach, ctx)
    signin = await keeper.end(on, held, told=functools.partial(_told, ctx, attempt, 0))
    return "succeeded" if signin.state == "cancelled" else "failed"


async def _reached(reach: Reach, ctx: main.Context) -> Step:
    from claude_vm.control.job import main

    identity, machine = str(ctx.arguments[IDENTITY]), str(ctx.arguments[MACHINE])
    on = await reach(ctx, identity, machine)
    if on.machine != identity:
        raise main.Refused("The machine reached is not the one the attempt names.")
    ctx.register(on.job)
    return on


def held_of(said: object) -> keeper.Held:
    """The attempt as the service's record holds it, a waiting one, as the keeper's Held; main.Refused where it is
    not one."""
    from claude_vm.control.job import main

    if not isinstance(said, Mapping) or said.get("state") != "waiting":
        raise main.Refused("The job was handed no waiting attempt.")
    port, began, login = said.get("port"), said.get("began"), said.get("login")
    return keeper.Held(
        id=str(said.get("id", "")),
        identity=str(said.get("identity", "")),
        machine=str(said.get("machine", "")),
        state="waiting",
        page=str(said.get("page", "")),
        full_page=str(said.get("full_page", "")),
        port=port if isinstance(port, int) else None,
        again=said.get("again") is True,
        unit=str(said.get("unit", "")),
        invocation=str(said.get("invocation", "")),
        began=float(began) if isinstance(began, (int, float)) else 0.0,
        login=tuple(int(one) for one in login) if isinstance(login, list) else None,
    )


def _told(ctx: main.Context, attempt: str, lasts: int, signin: claude.Signin) -> None:
    held = dataclasses.asdict(signin)
    held.pop("said", None)
    ctx.emit(EVENT, signin.machine, signin.said, attempt=attempt, lasts=lasts, held=held)
