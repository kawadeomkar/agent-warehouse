"""Tailscale's web login on one machine, today's roles/tailscale/tasks/web_login.yml (docs/architecture/engine.md
§16.10): one keyless tailscale up an attempt, the page read once and opened here only where it is Tailscale's own or
under tailscale_login_server, the wait for Running or NeedsMachineAuth, and whether a login was seen, for the record."""

from __future__ import annotations

import contextlib
import dataclasses
import json
import math
import re
import shutil
from collections.abc import Mapping

from claude_vm import desktop, text
from claude_vm.guest.layer2 import tailscale
from claude_vm.guest.layer2.step import Context, Failed
from claude_vm.runs import children
from claude_vm.ssh import runner

# §16.10
ROWS = ("tailscale_login_timeout", "login_desktop")
UP_SECONDS = 5
PAGE_READS = 30
POLL = 5.0
OURS = re.compile(r"https://login[.]tailscale[.]com/a/[0-9a-f]+\Z")
UNDER = r"/[A-Za-z0-9/_:.?=&%-]+\Z"
GUIDE = '"Keeping an agent VM off your other devices" in docs/guides/tailscale.md'


def _held(ctx: Context) -> tuple[int, bool]:
    timeout, opens = ctx.settings.get("tailscale_login_timeout"), ctx.settings.get("login_desktop")
    if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout < 1:
        raise Failed("tailscale_login_timeout is a whole number of seconds, 1 or more")
    if not isinstance(opens, bool):
        raise Failed("login_desktop is true or false")
    return timeout, opens


def possible(found: tailscale.Found, want: tailscale.Wanted) -> bool:
    """Whether the web login would sign the machine in, today's tailscale_login_possible: the role's Tailscale settled
    in NeedsLogin, a method that is not key, and no expired login made by hand."""
    return (
        want.chosen
        and found.package
        and found.marker
        and found.backend == "NeedsLogin"
        and want.method != "key"
        and not found.expired_elsewhere
    )


def trusted(page: str, server: str) -> bool:
    """Whether page is Tailscale's own sign-in page, or, with a control server of the person's own, a path on it."""
    if not server:
        return bool(OURS.match(page))
    return bool(re.match(re.escape(server.rstrip("/")) + UNDER, page))


def wait_said(timeout: int) -> str:
    return f"{timeout // 60} minutes" if timeout % 60 == 0 and timeout >= 120 else f"{timeout} seconds"


def page_said(want: tailscale.Wanted, page: str, *, opens: bool, timeout: int) -> str:
    """Where to sign in, as today's "Say where to sign in": the page, whether it opens here, the wait and the tag."""
    if trusted(page, want.server):
        how = "(the page opens in your browser, if this machine allows it). " if opens else ""
    else:
        whose = "your control server" if want.server else "Tailscale"
        how = f"- not {whose}'s sign-in page, so it is not opened here: check where it leads before you follow it. "
    untagged = (
        f" Joined this way, {want.name} is your own device, which your tailnet's policy lets reach the devices your"
        f" other ones can: {GUIDE} says how to tag it."
    )
    return (
        f"{want.name}: sign in to Tailscale at {text.plain_text(page)} {how}This run waits up to {wait_said(timeout)};"
        " Ctrl-C ends the whole run, and the page stays valid for 7 days either way." + ("" if want.tags else untagged)
    )


def nothing(want: tailscale.Wanted) -> tuple[str, str]:
    """What is said of a machine with nothing to sign in, Tailscale not chosen or not installed, and its NEXT STEPS."""
    if not want.chosen:
        return f"{want.name}: Tailscale is off (vpn is not {tailscale.CHOSEN}), so there is nothing to sign in.", ""
    said = (
        f"{want.name}: Tailscale is not installed; {want.configure_command} installs it, and {want.login_command}"
        " then signs it in."
    )
    return said, said


def _say(ctx: Context, said: str, left: str) -> None:
    # §16.10
    from claude_vm.engine import report

    report.say(ctx.job, ctx.machine, tailscale.CHOSEN, said, left)


async def _state(ctx: Context, want: tailscale.Wanted) -> tuple[Mapping[str, object] | None, str]:
    result = await tailscale.run(ctx, tailscale.STATUS)
    if isinstance(result, runner.Unreachable):
        raise Failed(f"{want.name} was not reached while its Tailscale sign-in was read: {tailscale.failure(result)}")
    if isinstance(result, runner.Done) and result.status == 0:
        with contextlib.suppress(ValueError):
            state = json.loads("\n".join(result.lines))
            if isinstance(state, Mapping):
                return state, text.one_line(str(state.get("BackendState") or "?"), 40)
        return None, "tailscale status said no JSON"
    return None, tailscale.failure(result)


async def _start(ctx: Context, want: tailscale.Wanted) -> str:
    import asyncio

    words = ["tailscale", "up", f"--timeout={UP_SECONDS}s", *want.up_flags]
    result = await tailscale.run(ctx, words, runner.Limits(seconds=UP_SECONDS + 60.0, silent=None))
    if isinstance(result, runner.Unreachable):
        raise Failed(
            f"{want.name} was not reached while its Tailscale sign-in was started, so whether a page was made is not"
            f" known: {want.login_command} gives a fresh one."
        )
    said = text.plain_text(getattr(result, "said", "") or "")
    if not (isinstance(result, runner.Done) and (result.status == 0 or tailscale.TIMED_OUT in said)):
        why = text.one_line(said, 300) if isinstance(result, runner.Done) and said else tailscale.failure(result)
        raise Failed(f"tailscale would not start the sign-in on {want.name}: {why}")
    for attempt in range(PAGE_READS):
        state, said = await _state(ctx, want)
        if state is not None and (state.get("AuthURL") or state.get("BackendState") in tailscale.SIGNED_IN):
            return str(state.get("AuthURL") or "")
        if attempt + 1 < PAGE_READS:
            await asyncio.sleep(tailscale.PAUSE)
    raise Failed(
        f"tailscale on {want.name} gave no sign-in page within {PAGE_READS} seconds ({said}); journalctl -u tailscaled"
        f" on {want.name} says why."
    )


def _open(ctx: Context, page: str) -> None:
    found = [where for name in desktop.OPENERS if (where := shutil.which(name, path=ctx.env.get("PATH")))]
    argv = desktop.page_opener(page, ctx.env.get("BROWSER"), found)
    if argv:
        # §16.10
        with contextlib.suppress(OSError):
            children.outlive(ctx.job, argv, ctx.env)


async def _wait(ctx: Context, want: tailscale.Wanted, timeout: int) -> None:
    import asyncio

    reads = math.ceil(timeout / POLL) + 1
    for attempt in range(reads):
        if ctx.cancelled.is_set():
            return
        state, _ = await _state(ctx, want)
        if state is not None and state.get("BackendState") in tailscale.SIGNED_IN:
            return
        if attempt + 1 < reads:
            await asyncio.sleep(POLL)


async def attend(ctx: Context) -> bool:
    """One attempt at Tailscale's web login on ctx's machine, where possible() holds, its report said: see the module's
    docstring. Returns whether the machine's Tailscale has had a login or has a sign-in under way, for the record.
    Failed where the settings are not held, or tailscale starts no sign-in or gives no page."""
    want = tailscale.wanted(ctx, keyless=True)
    timeout, opens = _held(ctx)
    found = await tailscale.read(ctx, want)
    if not want.chosen or not found.installed:
        _say(ctx, *nothing(want))
        return False
    if not possible(found, want):
        _say(ctx, *tailscale.reported(found, want, tailscale.Joined()))
        return found.login_seen
    if ctx.cancelled.is_set():
        return found.login_seen
    page = await _start(ctx, want)
    if page:
        await tailscale.mark(ctx, want, tailscale.PENDING)
        found = dataclasses.replace(found, joined_text=tailscale.PENDING)
    if ctx.cancelled.is_set():
        return found.login_seen
    if page:
        ctx.emit("waiting", page_said(want, page, opens=opens, timeout=timeout), page=page)
        if opens and trusted(page, want.server):
            _open(ctx, page)
    try:
        await _wait(ctx, want, timeout)
    finally:
        if page:
            ctx.emit("waiting", "")
    if ctx.cancelled.is_set():
        return found.login_seen
    found = await tailscale.settle(ctx, want, found)
    if found.signed_in:
        await tailscale.mark(ctx, want, found.node_key)
        found = dataclasses.replace(found, joined_text=found.node_key)
    _say(ctx, *tailscale.reported(found, want, tailscale.Joined(changed=True)))
    return found.login_seen
