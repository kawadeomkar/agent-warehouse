"""Claude's callback forwarded from this computer to a machine for a sign-in (docs/architecture/engine.md §16.10): B3's
forward, a connection of its own, one -L for each loopback family to the port claude's full page names, held by the
run until the sign-in ends, its far end `timeout <deadline> cat` on a pipe the run holds; and login_desktop, whether a
browser here takes the page at all."""

from __future__ import annotations

from collections.abc import Mapping

from claude_vm.guest.layer2.step import Context, Failed
from claude_vm.ssh import runner

# §16.10
ROWS = ("login_desktop",)
FAMILIES = ("127.0.0.1", "[::1]")
LOWEST = 1024
SETTLE = 3.0
POLL = 0.1
END_SECONDS = 5.0


def opens(settings: Mapping[str, object]) -> bool:
    """login_desktop: whether a page opens here and the browser may come back over a forward; Failed where it is not
    true or false."""
    value = settings.get(ROWS[0])
    if not isinstance(value, bool):
        raise Failed("login_desktop is true or false")
    return value


def specs(port: int) -> list[str]:
    """One -L for each loopback family here, to port on the machine's own 127.0.0.1, where claude's callback listens;
    Refused for a port outside LOWEST to 65535."""
    if isinstance(port, bool) or not isinstance(port, int) or not LOWEST <= port <= 65535:
        raise runner.Refused(f"a callback's port is a number from {LOWEST} to 65535")
    return [f"{family}:{port}:127.0.0.1:{port}" for family in FAMILIES]


def ended(held: runner.Forwarded) -> bool:
    return held.process.returncode is not None


async def hold(ctx: Context, port: int, seconds: float) -> tuple[runner.Forwarded | None, runner.Result | None]:
    """port forwarded to ctx's machine for seconds at most (a day at the most), held: the Forwarded once SETTLE seconds
    have passed with its ssh still up; else None and how its ssh ended (a port held here on either family: 255 at
    once), or None and None where the run stopped first."""
    import asyncio

    deadline = min(seconds, runner.FORWARD_MOST)
    held = await runner.forward(ctx.job, ctx.target, specs(port), dict(ctx.env), deadline=deadline)
    loop = asyncio.get_running_loop()
    ends = loop.time() + SETTLE
    while not ended(held) and not ctx.cancelled.is_set() and loop.time() < ends:
        await asyncio.sleep(POLL)
    if not ended(held) and not ctx.cancelled.is_set():
        return held, None
    result = await close(held)
    return None, None if ctx.cancelled.is_set() else result


async def close(held: runner.Forwarded) -> runner.Result:
    """The forward ended: its pipe closed, which its far end's cat reads as its end, a few seconds for its ssh to end
    by itself, then its group ended (B3's end); how it ended."""
    import asyncio

    await held.close()
    loop = asyncio.get_running_loop()
    ends = loop.time() + END_SECONDS
    while not ended(held) and loop.time() < ends:
        await asyncio.sleep(POLL)
    await held.end()
    return await held.result()
