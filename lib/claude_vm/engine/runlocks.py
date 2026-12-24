"""The run locks a run holds on the machines it changes (card L20e, docs/architecture/engine/10-guest.md §16.10): each
taken at the run's decision to change a machine, in one order (ordered), waiting only at a terminal, the marker read
again under it; held to the run's end; a lock lost stops the run as its first Ctrl-C does (Context.stop), and fails
it; at the run's end each machine's marker is read once more, a check only (X75's second comparison), and every lock
given up."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any, Final

from claude_vm.guest import marker, remote, runlock
from claude_vm.schema.printer import said
from claude_vm.text import one_line

from . import adoption, report

if TYPE_CHECKING:
    from claude_vm.schema.words import Line
    from claude_vm.ssh import runner

    from . import fleet

WAITING: Final = "{name}: waiting for its run lock, which {whose} holds."
BUSY: Final = (
    "{name}: {whose} holds its run lock, so this run changes nothing there. Run {line} again once that run ends."
)
UNTAKEN: Final = "{name}: its run lock was not taken ({why}), so this run changes nothing there."
MOVED: Final = (
    "{name}: its marker changed before this run held its run lock, so this run changes nothing there. Run {line}"
    " again to decide it anew."
)
UNREAD: Final = (
    "{name}: its marker was not read again under its run lock ({why}), so this run changes nothing there. Run {line}"
    " again once it answers."
)
LOST: Final = "the run lock on {name} was lost: {why}"
LISTED_ASKS: Final = (
    "{name}: sudo on it asks {account} a password, and a control VM sends none to a machine machines.yml lists, so"
    " this run changes nothing there: give {account} sudo with no password there, then run {line} again"
)
TAKEN_DURING: Final = (
    "{name}: its marker names fleet {other} now, not this run's: another fleet took the machine during this run, and"
    " what this run changed there stands under that fleet's marker."
)


def ordered[T](pairs: Iterable[tuple[T, runner.Target]]) -> list[tuple[T, runner.Target]]:
    """pairs in the one order every run takes its run locks in (§16.10): by the machine's own host key filed here,
    which every fleet that reaches it reads alike; one with none filed after them, by its identity, an order within
    one fleet alone. Reads the product's known-hosts file: a thread's to call."""
    return sorted(pairs, key=lambda pair: _place(pair[1]))


def _place(at: runner.Target) -> tuple[int, str]:
    from claude_vm.ssh import hostkeys

    if at.known_hosts is not None and at.identity is not None:
        try:
            keys = hostkeys.kept(at.known_hosts, at.identity)
        except hostkeys.Refused:
            keys = ()
        if keys:
            return 0, min(f"{key.type} {key.body}" for key in keys)
    return 1, at.identity or ""


def unsent(host: fleet.Host, identity: str | None) -> bool:
    """Whether the machine of identity is sent no sudo password in host's run: a listed machine (its listed identity)
    in a controller's job (host.held), as §16.11 says (review 703's M2)."""
    from claude_vm.ssh import runner

    return bool(runner.LISTED_IDENTITY.fullmatch(identity or "")) and host.held is not None


@dataclasses.dataclass(frozen=True)
class _Kept:
    name: str
    at: runner.Target
    lease: runlock.Lease


class Held:
    """The run locks one run holds, by machine identity: take at a decision to change a machine, ended at the run's
    end; lost, the sentences of each lock lost (LOST), which fail the run."""

    def __init__(self, ctx: Any, host: fleet.Host) -> None:
        self.ctx = ctx
        self.fleet = host.fleet.fleet
        self.env = dict(host.environ)
        self.password = remote.Password(lambda: host.password)
        self.host = host
        self.kept: dict[str, _Kept] = {}
        self.lost: list[str] = []

    async def take(
        self,
        identity: str,
        name: str,
        at: runner.Target,
        read: marker.Absent | marker.Fields | marker.Unreadable,
        *,
        wait: bool,
        line: Line,
    ) -> str | None:
        """name's run lock taken for this run: None once held (or held already); else the sentence that leaves the
        machine unchanged - BUSY naming whose run where it does not wait, UNTAKEN, MOVED where the marker, read again
        under the lock whether it waited or not, is no longer read's (X75's E2), or UNREAD where that read failed."""
        if identity in self.kept:
            return None

        def waiting(whose: str) -> None:
            report.say(self.ctx, identity, "vm", WAITING.format(name=name, whose=whose), "")

        def lost(why: str) -> None:
            sentence = LOST.format(name=name, why=why)
            self.lost.append(sentence)
            report.say(self.ctx, identity, "vm", sentence, "")
            self.ctx.stop(sentence)

        listed = unsent(self.host, identity)
        got = await runlock.take(
            self.ctx.job,
            at,
            fleet=self.fleet,
            run=self.ctx.job.id,
            wait=wait,
            env=self.env,
            password=remote.Password(lambda: None) if listed else self.password,
            said=waiting,
            lost=lost,
        )
        if isinstance(got, runlock.Busy):
            return said(BUSY, {"name": name, "whose": runlock.whose(got.holder), "line": line})
        if isinstance(got, runlock.NotReached) and got.asked and listed:
            return said(LISTED_ASKS, {"name": name, "account": at.account, "line": line})
        if isinstance(got, runlock.NotReached):
            return UNTAKEN.format(name=name, why=got.why.rstrip("."))
        self.kept[identity] = _Kept(name, at, got)
        now = await marker.read(self.ctx.job, at, env=self.env)
        if isinstance(now, marker.NotReached):
            await self.give_up(identity)
            return said(UNREAD, {"name": name, "why": one_line(now.why, 300).rstrip("."), "line": line})
        if adoption.token_of(now) != adoption.token_of(read):
            await self.give_up(identity)
            return said(MOVED, {"name": name, "line": line})
        return None

    async def give_up(self, identity: str) -> None:
        """identity's lock given up, where this run holds it."""
        kept = self.kept.pop(identity, None)
        if kept is not None:
            await kept.lease.release()

    async def ended(self) -> None:
        """The run's end: each machine's marker read once more where the run was not stopped, and said where another
        fleet's names it now (a check only: what was changed stays), then every lock given up."""
        try:
            await self._compared()
        finally:
            await self._given_up()

    async def _compared(self) -> None:
        for identity, kept in list(self.kept.items()):
            if self.ctx.cancelled.is_set() or kept.lease.ended.is_set():
                continue
            now = await marker.read(self.ctx.job, kept.at, env=self.env)
            if isinstance(now, marker.Fields) and now.fleet != self.fleet:
                report.say(self.ctx, identity, "vm", TAKEN_DURING.format(name=kept.name, other=now.fleet), "")

    async def _given_up(self) -> None:
        for identity in list(self.kept):
            await self.give_up(identity)
