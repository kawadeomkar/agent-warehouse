"""The adopted machines' hand-over driven from the computer (card L20f, docs/architecture/engine/12-handover.md §16.12):
the controller's scan and proof of each machine as jobs over its API (Relayed, adopted.Controller's real acts), and
each machine as this computer reaches it by the person's key from machines.yml (reaches, an adopted.Over each)."""

from __future__ import annotations

import secrets
import sys
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import IO, TYPE_CHECKING, Final

from claude_vm.control import adopted, names
from claude_vm.control.client import state, transport
from claude_vm.control.service import api

if TYPE_CHECKING:
    from claude_vm.engine import routes
    from claude_vm.fleet.paths import Home
    from claude_vm.guest import keys as ssh_keys
    from claude_vm.secret import Secret

UNHELD: Final = "this computer holds none of the host keys the controller's scan showed"
UNSAID: Final = "the job ended {state}, and said no more"
REFUSED: Final = "the controller refused {kind}: {why}"
UNANSWERED: Final = "the controller did not answer {kind} ({why})"


def ran(
    kind: str,
    params: Mapping[str, object],
    controller: state.Controller,
    control_dir: Path,
    connect: Callable[[state.Controller, Path], transport.Session] = transport.connect,
    err: IO[str] = sys.stderr,
) -> tuple[Mapping[str, object], ...] | str:
    """A job of kind started with params and followed to its end: its events where it succeeded, else why, the job's
    own last word or the controller's. Reviewing where the controller admits no job until a rebuild's review ends (card
    L99a); KeyboardInterrupt where a second Ctrl-C stops its following."""
    from functools import partial

    from claude_vm.control.client import follow, remote

    sessions: list[transport.Session] = []

    def reopen() -> transport.Session:
        sessions.append(connect(controller, control_dir))
        return sessions[-1]

    events: list[Mapping[str, object]] = []
    try:
        asked = {**params, remote.REQUEST_ID: secrets.token_hex(16)}
        job, session, cancel = remote._start(kind, asked, reopen(), reopen)
        ended = follow.follow(job, events.append, reopen, session, cancel=cancel, say=partial(print, file=err))
    except transport.Answered as answered:
        if answered.code == api.REVIEW:
            raise Reviewing(transport.told(answered)) from None
        return REFUSED.format(kind=kind, why=answered.message)
    except transport.Skewed as skewed:
        return str(skewed).removeprefix("error: ")
    except (transport.Lost, remote.Unasked, remote.Unknown) as error:
        return UNANSWERED.format(kind=kind, why=error)
    finally:
        for each in sessions:
            each.close()
    if ended.stopped:
        raise KeyboardInterrupt
    if ended.state == "succeeded":
        return tuple(events)
    if ended.skewed or ended.lost:
        return ended.skewed or ended.lost
    ends = [str(each.get("text")) for each in events if each.get("kind") == "end" and not each.get("machine")]
    return (ends[-1] if ends else "").removeprefix("Refused: ") or UNSAID.format(state=ended.state)


@dataclass
class Relayed:
    """The controller id's two acts on a machine, each a job this computer starts as client (adopted.Controller): the
    scan (names.SCAN_MACHINE) and the proof (names.PROVE_MACHINE) of a host key held, by name, one the scan showed, a
    machine not scanned yet scanned first (review 663's M1)."""

    id: str
    client: state.Controller
    control_dir: Path
    held: Mapping[str, tuple[str, ...]]
    connect: Callable[[state.Controller, Path], transport.Session] = transport.connect
    err: IO[str] = sys.stderr
    seen: dict[str, tuple[str, ...]] = field(default_factory=dict)

    async def _ran(self, kind: str, params: Mapping[str, object]) -> tuple[Mapping[str, object], ...] | str:
        import asyncio

        return await asyncio.to_thread(ran, kind, params, self.client, self.control_dir, self.connect, self.err)

    async def scanned(self, name: str) -> tuple[str, ...] | adopted.Unseen:
        from claude_vm.control.job import prove
        from claude_vm.ssh import runner

        ended = await self._ran(names.SCAN_MACHINE, {prove.MACHINE: runner.listed_identity(name)})
        if isinstance(ended, str):
            return adopted.Unseen(ended)
        data = [each.get("data") for each in ended if each.get("kind") == prove.SCANNED]
        keys = [held.get(prove.KEYS) for held in data if isinstance(held, Mapping)]
        found = tuple(str(key) for listed in keys if isinstance(listed, list) for key in listed)
        self.seen[name] = found
        return found

    async def proved(self, name: str) -> adopted.Proof:
        try:
            return await self._proved(name)
        except Reviewing as reviewing:
            return adopted.Proof(False, str(reviewing))

    async def _proved(self, name: str) -> adopted.Proof:
        from claude_vm.control.job import prove
        from claude_vm.ssh import runner

        if name not in self.seen:
            scanned = await self.scanned(name)
            if isinstance(scanned, adopted.Unseen):
                return adopted.Proof(False, scanned.why)
        keys = [each for each in self.held.get(name, ()) if each in self.seen[name]]
        if not keys:
            return adopted.Proof(False, UNHELD)
        params = {prove.MACHINE: runner.listed_identity(name), prove.KEY: keys[0]}
        ended = await self._ran(names.PROVE_MACHINE, params)
        if isinstance(ended, str):
            return adopted.Proof(False, ended)
        return adopted.Proof(True)


class Reviewing(Exception):
    """The controller admits no job of this computer's until the review its rebuild owes is ended: the sentence, which
    names control reviewed (transport.told, card L99a)."""


class Unreached(Exception):
    """The machines listed could not be reached from this computer at all: the sentence, routes' or the fleet's."""


@asynccontextmanager
async def reaches(
    run: routes.Run,
    home: Home,
    listed: Sequence[str],
    *,
    key: ssh_keys.Key,
    fleet: str,
    controller: str,
    vault_key: Secret,
    environ: Mapping[str, str],
) -> AsyncGenerator[list[adopted.Over]]:
    """Each machine listed as this computer reaches it by the person's key (init_machines' way: the fleet opened with
    no Proxmox host), an adopted.Over handing key over for fleet to controller, sudo's password the vault's; one that
    opts in reached as its automation account, whose sudo asks none (card L20d). Unreached where none can be reached."""
    import asyncio

    from claude_vm.engine import fleet as fleets
    from claude_vm.engine import init_machines
    from claude_vm.engine import routes as roads
    from claude_vm.guest import remote
    from claude_vm.text import one_line

    try:
        host = await asyncio.to_thread(fleets.open_machines, home, (), environ, key=vault_key)
    except init_machines.OPENING as error:
        raise Unreached(one_line(str(error), None)) from None
    with host:
        try:
            found = await asyncio.to_thread(fleets.requested, host, list(listed), change=False, addresses=False)
            route = await roads.settle(run, host, vms=False)
            accounts = [replace(each, user=each.automation or each.user) for each in found.targets]
            reached = await route.targets(accounts)
        except (fleets.Refused, roads.Refused) as error:
            raise Unreached(one_line(str(error), None)) from None
        made: list[adopted.Over] = []
        for target, at in zip(found.targets, reached, strict=True):
            held = None if target.automation else init_machines.password_of(host, target.name)
            password = None if held is None else remote.Password(lambda held=held: held)
            env = dict(host.environ)
            made.append(adopted.Over(target.name, run.job, at, key, fleet, controller, env, password, target.user))
        yield made
