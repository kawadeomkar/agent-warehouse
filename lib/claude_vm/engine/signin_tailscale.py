"""Tailscale, the sign-in queue's last provider (cards G12b, G12c; docs/architecture/engine.md §16.4): its state read
as the join reads it (guest/layer2/tailscale.py), on a Context without the store's key, its web login wanted by that
machine's facts and attended through guest/signin/tailscale.py (card F19), and a login seen, by the state or there, or a
sign-in under way, written to the VM's record by configure's plan of members and writer (configure.joined and
record_joined), never read back from the machine."""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from typing import cast

from ..guest.layer2 import step, tailscale
from ..guest.signin import tailscale as web
from ..schema import printer
from ..schema.printer import said
from ..schema.words import Line
from ..secret import Secret
from ..text import one_line
from . import configure, fleet, login, report, routes, signin_claude

NAME = tailscale.CHOSEN
AUTO_START = "tailscale_login_auto_start"
HELD = "{name}: Tailscale's sign-in was not started, since {why}: {login} starts it."
CLAUDE_SKIPPED = "its Claude sign-in was skipped"
NO_TERMINAL = "this run has no terminal to ask at"
ASK_HERE = (
    "{name}: Tailscale is not signed in. Enter signs it in now (a page opens, and this run waits up to {wait} for the"
    " approval); type n and Enter to skip it:"
)
ASK = (
    "{name}: Tailscale is not signed in. Type y and Enter to sign it in now (a page opens, and this run waits up to"
    " {wait} for the approval), or Enter alone to skip:"
)
GOES = {True: ("", "y", "yes"), False: ("y", "yes")}
UNRECORDED = "{name} has had a Tailscale login, but its record could not say so: {why} {deploy} records it."


def _line(line: Line) -> str:
    return printer.line(line.verb, dict(line.values), refused=False, host_flag=line.host_flag)


@dataclasses.dataclass(frozen=True)
class Read:
    """What state() read of one machine that attend() and wanted() say from: whether it is merely signed out (no page
    waiting, no login expired), and the state's NEXT STEPS line."""

    signed_out: bool
    left: str


class Tailscale:
    """Tailscale's provider (login.Provider), made with the run's host, whose client writes the record, and route."""

    name = NAME

    def __init__(self, host: fleet.Host | None = None, route: routes.Route | None = None) -> None:
        self.host, self.route = host, route
        self.read: dict[str, Read] = {}
        self.asks: dict[str, bool] = {}

    def context(self, target: login.Target) -> step.Context:
        """target's step Context without the store's Tailscale key, which a sign-in never sends, told whether one is
        filed (tailscale.FILED) and whether it is an OAuth client's (tailscale.FILED_CLIENT), its kind alone; on a
        machine the key may not reach (tailscale.ALLOWED false), neither, the key never read (§16.10)."""
        held = target.ctx.settings.get(tailscale.SECRET)
        allowed = target.ctx.settings.get(tailscale.ALLOWED) is not False
        settings = {name: value for name, value in target.ctx.settings.items() if name != tailscale.SECRET}
        settings[tailscale.FILED] = allowed and isinstance(held, Secret)
        settings[tailscale.FILED_CLIENT] = allowed and tailscale.client_filed(target.ctx.settings)
        return dataclasses.replace(target.ctx, settings=settings)

    async def state(self, target: login.Target) -> login.State:
        """How target is on Tailscale, as the join reports it, nothing changed on it and nothing read where Tailscale is
        not chosen: wanted where the web login would sign it in (guest/signin/tailscale.py's possible). A login it finds
        is written to the record where the run's read gave an Owned (a named run); login.Failing, UNRECORDED said,
        where that failed."""
        ctx = self.context(target)
        want = tailscale.wanted(ctx, keyless=True)
        if not want.chosen:
            return login.State(False, *web.nothing(want))
        found = await tailscale.read(ctx, want)
        if not found.installed:
            return login.State(False, *web.nothing(want))
        said_, left = tailscale.reported(found, want, tailscale.Joined())
        if found.login_seen and target.vm.owned is not None:
            why = await self._record(target)
            if why:
                raise login.Failing(self._unrecorded(target, why))
        self.read[target.key] = Read(found.no_login and not found.auth_url, left)
        return login.State(web.possible(found, want), said_, left)

    def wanted(self, target: login.Target, facts: login.Facts) -> bool:
        """Whether target's web login starts, from its facts: where its state wants one, and Claude's sign-in, asked
        this run, was not skipped there (said); asked first where tailscale_login_auto_start is off."""
        state = facts.states.get(NAME)
        self.asks.pop(target.key, None)
        if state is None or not state.wanted:
            return False
        claude = facts.ended.get(signin_claude.NAME)
        if claude is None:
            return True
        if claude == login.SKIPPED:
            self._held(target, CLAUDE_SKIPPED)
            return False
        if target.ctx.settings.get(AUTO_START) is False:
            self.asks[target.key] = claude == login.SIGNED_IN
        return True

    def _held(self, target: login.Target, why: str) -> None:
        signs_in = Line("login", {"names": [target.name], "only": NAME}, host_flag=target.host_flag)
        sentence = said(HELD, {"name": target.name, "why": why, "login": signs_in})
        read = self.read.get(target.key, Read(False, ""))
        report.say(target.ctx.job, target.key, NAME, sentence, sentence if read.signed_out else read.left)

    async def attend(self, target: login.Target) -> login.Ended:
        """Asked first where wanted() said so, then one attempt at the web login on target (guest/signin/tailscale.py),
        a login seen or a sign-in under way written to its record: signed in where one was seen, skipped where the
        answer, or no terminal to ask at, held it back, stopped with the run, failed where its record was not
        written (a listed machine, no VM, has none: its join is the marker's alone)."""
        from ..runs import ask

        ctx = self.context(target)
        if target.key in self.asks:
            timeout, _ = web.held(ctx)
            if ask.terminal() is None:
                self._held(target, NO_TERMINAL)
                return login.Ended(login.SKIPPED)
            here = self.asks[target.key]
            question = (ASK_HERE if here else ASK).format(name=target.name, wait=web.wait_said(timeout))
            answer = cast("str", await ask.ask(target.run, question, "", machine=target.key))
            if answer.strip().lower() not in GOES[here]:
                return login.Ended(login.SKIPPED)
        seen = await web.attend(ctx)
        why = await self._record(target) if seen and target.ctx.settings.get(tailscale.ALLOWED) is not False else ""
        if why:
            return login.Ended(login.FAILED, self._unrecorded(target, why))
        if ctx.cancelled.is_set():
            return login.Ended(login.STOPPED)
        return login.Ended(login.SIGNED_IN if seen else login.NOT_WANTED)

    async def _record(self, target: login.Target) -> str:
        """target's record naming Tailscale, as configure's plan of members has it once a login was seen, written by
        configure's writer under its Owned where the record read lacks it: why the write failed, "" otherwise."""
        import asyncio

        vm, host = target.vm, self.host
        assert host is not None and vm.owned is not None, "a record is written with the run's host, under its Owned"
        vpns = configure.joined(vm, True)
        if vm.record is not None and tuple(vm.record.joined) == vpns:
            return ""
        try:
            await asyncio.to_thread(configure.record_joined, host.client, vm.owned, vpns)
        except Exception as error:
            return login.full_stop(one_line(str(error), None) or type(error).__name__)
        return ""

    def _unrecorded(self, target: login.Target, why: str) -> str:
        """UNRECORDED, said with the deploy line that records the login: its sentence."""
        deploy = Line("deploy", {"names": [target.name], "tags": NAME}, host_flag=target.host_flag)
        sentence = said(UNRECORDED, {"name": target.name, "why": why, "deploy": deploy})
        report.say(target.ctx.job, target.key, NAME, sentence, _line(deploy))
        return sentence

    async def after(self, targets: Sequence[login.Target]) -> dict[str, str]:
        """No work follows a Tailscale sign-in: no failure, by key."""
        return {}
