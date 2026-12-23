"""init --import --take-over at the person's computer (card L25d, §16.11): refused while the controller answers, taken
on the control VM's ID typed (X76), then as a run under the fleet's lock: the last export imported by the store's
passphrase, the VMs listed as each host's administrator, the record, every pool's mark, each host's token made again
and this computer's key put on each VM through Proxmox (engine/rekey.py), each kept as done in retire.json; control
--retire then finishes it as a retire past its record."""

from __future__ import annotations

import dataclasses
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Protocol

from ..fleet import record as records
from ..schema import printer
from ..schema.words import EXITS, Line
from ..text import one_line
from . import retire, retire_run

if TYPE_CHECKING:
    from ..fleet.paths import Home
    from ..runs.attached import Context
    from ..secret import Secret

PROGRAM_ROOT = Path(__file__).resolve().parents[3]
TAKING: Final = "taking_over"
ALONE: Final = (
    "error: --take-over asks for the control VM's ID typed at a terminal, so it takes no --confirm, --list or"
    " --no-prompt: nothing was asked"
)
AGENT: Final = "error: a take-over is a person's, at their own computer, never an agent's: nothing was asked"
NO_TERMINAL: Final = (
    "error: init --import --take-over asks you to type the control VM's ID at a terminal, and standard input is none:"
    " nothing was asked of any machine"
)
UNRECORDED: Final = "error: {file} is not there: there is no fleet's record here, so no controller to take it back from"
HANDING: Final = (
    "error: {file} is handing the fleet over to the control VM {controller}, which never took it: control run again"
    " finishes the hand-over, and nothing was asked of any machine"
)
NOTHING: Final = (
    "error: {file} names no control VM and no take-over under way: there is no controller to take the fleet back from"
)
NO_KEY: Final = (
    "error: this computer has no public key at {file} to put on the VMs: make one with ssh-keygen -t ed25519, then run"
    " {line} again; nothing was asked of any machine"
)
UNENROLLED: Final = "error: this computer holds no client folder for the controller {controller} ({why})"
ANSWERS: Final = (
    "error: the controller {controller} still answers at {address}: a controller that answers is retired, never taken"
    " over, so {retire} gives the fleet back with its hand-back; nothing was asked of any machine"
)
UNASKED: Final = (
    "error: whether the controller {controller} answers at {address} is not known ({why}): the fleet is taken back"
    " only from a controller that answers no more; nothing was asked of any machine"
)
PROMPT: Final = "The controller's store passphrase, the one its export opens with: "
NO_PASSPHRASE: Final = (
    "error: the take-over opens the export's store with the controller's passphrase, and none was typed: nothing was"
    " asked of any machine"
)
UNSHOWN: Final = "error: the fleet's hosts are not read ({why}): nothing was asked of any machine"
PLAN: Final = (
    "The take-over gives the fleet {fleet} back to this computer from the control VM {controller}, which does not"
    " answer, with its export {file}. Say yes only where that control VM is dead, or its machine's owner stopped it for"
    " good, and never start it, or a copy of it, again. Its hosts, as this computer's files have them:"
)
STEPS: Final = (
    "In order: the export's secrets and every VM's host key into this computer's vault; the fleet's record names no"
    " control VM, and keeps {controller} as retired; as each host's administrator, every pool's mark names none and the"
    " token the fleet runs on is made again, so the control VM's copies open nothing; then this computer's key goes on"
    " each VM through Proxmox's cloud-init keys, each that runs restarted once, once you type their names. Lost:"
    " whatever the control VM changed since the export, its devices, passkeys, approvals, schedule, audit trail and"
    " jobs' history."
)
PLAN_AGAIN: Final = (
    "The take-over from the control VM {controller} is past its record: the fleet {fleet} is this computer's, and what"
    " is left of the pools' marks, the tokens and this computer's key on {vms} goes on."
)
NONE_LISTED: Final = "no VM"
ASKED: Final = (
    "Type the control VM's ID, {controller}, to say it is dead or stopped for good (anything else stops here)"
)
DECLINED: Final = "Nothing was taken over: what was typed is not the control VM's ID, {controller}."
RECORDED: Final = (
    "{file} names no control VM now, and keeps {controller} as retired and not told, with {count} VM(s) of the fleet"
    " on the retire's list."
)
UNKEYED: Final = (
    "Your key is not on every VM yet: {line} puts it on the VMs named, and {again} run again goes on from here."
)
FINISHED: Final = (
    "The fleet is this computer's again. Once each VM has booted with your key, {retire} takes the dead control VM's"
    " key out of each, deletes the control VM and its tailnet device, and makes this computer standalone; never start"
    " that control VM again."
)


@dataclasses.dataclass
class Made:
    """The take-over's parties for one run, and what closes what they opened."""

    admin: retire.Admin
    over: Taken
    close: Callable[[], None]


class Taken(Protocol):
    """This computer's acts: the export imported, the VMs the pools hold listed as each host's administrator, and
    this computer's key put on VMs through Proxmox (engine/rekey.py): each refusal a retire.Refused."""

    async def taken_in(self, export: Path, passphrase: Secret, again: Line) -> retire.Imported: ...

    async def planned(self) -> tuple[str, ...]: ...

    async def rekeyed(self, vms: Sequence[str], key: str) -> int: ...


Parts = Callable[["Context", "Home", retire.Plan, Mapping[str, str], Callable[[str], None]], Made]


class Here(retire_run.Here):
    """retire_run.Here with the take-over's import (handback.imported by the passphrase) and the rekey on each host,
    opened by the token the tokens step sealed."""

    async def taken_in(self, export: Path, passphrase: Secret, again: Line) -> retire.Imported:
        import asyncio
        import functools

        from .client import handback

        taken = functools.partial(handback.imported, passphrase=passphrase, again=again)
        return await asyncio.to_thread(taken, self.home, self.plan.controller, export, self.environ)

    async def rekeyed(self, vms: Sequence[str], key: str) -> int:
        """key put on each of vms through Proxmox's cloud-init keys at the host whose pool holds it (rekey.planned and
        put, their names typed), one host after another: the worst exit status."""
        import asyncio

        from ..engine import fleet, rekey
        from ..pve.client import ProxmoxError
        from ..vendors.transport import TransportError

        hosts = await self._opened()
        several = len(hosts) > 1
        statuses = [EXITS["done"]]
        for host in hosts:
            here = {name.casefold() for name in await asyncio.to_thread(retire_run._listed, host)}
            mine = [name for name in vms if name.casefold() in here]
            if not mine:
                continue
            flag = host.name if several else ""
            again = Line("init", {"rekey": ",".join(mine), **({"host": flag} if flag else {})})
            try:
                planned = await asyncio.to_thread(rekey.planned, host, mine, key)
            except (fleet.Refused, ValueError, ProxmoxError, TransportError) as error:
                raise retire.Refused(f"error: {one_line(str(error), 300).removeprefix('error: ')}") from None
            statuses.append(await rekey.put(self.ctx, host, planned, key, again, host.name if several else "", flag))
        return max(statuses)


def _made(ctx: Context, home: Home, plan: retire.Plan, environ: Mapping[str, str], say: Callable[[str], None]) -> Made:
    """The real parties: retire_hosts.Admin over every host of the fleet (bootstrap.places), signed in at the run's
    terminal, and Here. retire.Refused where the fleet's hosts are not read."""
    from functools import partial

    from ..engine import release
    from ..fleet import opened
    from . import bootstrap, retire_hosts

    try:
        every = bootstrap.places(environ)
    except (opened.Refused, ValueError) as error:
        raise retire.Refused(retire_run._sentence(error), EXITS["refused"]) from None
    here: list[Here] = []
    key = partial(bootstrap.vault_key, every[0], environ)
    waits = bootstrap._Waits(stop=ctx.stopping)
    admin = retire_hosts.Admin(
        home, every, retire_hosts.signing_in(ctx), key, lambda: release.api_of(here[0].first()), waits=waits, say=say
    )
    here.append(Here(ctx, home, plan, every, admin, environ))

    def close() -> None:
        here[0].close()
        admin.close()

    return Made(admin, here[0], close)


PARTS: Parts = _made


def planned(home: Home) -> retire.Plan:
    """The take-over's plan from home's record: FRESH where it names a control VM, LISTED or CLOSING where a take-over
    is past its record (kept as TAKING in retire.json), with the VMs still on its list. retire.Refused (exit 1) where
    there is no record, a hand-over or an earlier retire's list is under way, no key line is kept for the controller,
    or there is nothing to take over."""
    found = records.read(home)
    file = records.path(home)
    refused = EXITS["refused"]
    if found is None:
        raise retire.Refused(UNRECORDED.format(file=file), refused)
    if found.handing_over is not None:
        raise retire.Refused(HANDING.format(file=file, controller=found.handing_over.controller), refused)
    keyed = {each.controller: each.key for each in found.controllers}
    if found.controller != records.NONE:
        earlier = found.retiring
        if earlier is not None:
            filled = {"file": file, "names": ", ".join(earlier.machines), "earlier": earlier.controller}
            raise retire.Refused(printer.said(retire.EARLIER, {**filled, "retire": retire.RETIRE}), refused)
        if found.controller not in keyed:
            raise retire.Refused(retire.UNKEYED.format(file=file, controller=found.controller), refused)
        return retire.Plan(found.fleet, found.controller, keyed[found.controller], (), retire.FRESH)
    listing = found.retiring
    gone = listing.controller if listing is not None else getattr(retire._closing(home, found), "controller", None)
    if gone is None or gone not in keyed or not retire._kept(home, gone).get(TAKING):
        raise retire.Refused(NOTHING.format(file=file), refused)
    vms = listing.machines if listing is not None else ()
    return retire.Plan(found.fleet, gone, keyed[gone], vms, retire.LISTED if listing is not None else retire.CLOSING)


def answers(home: Home, controller: str, environ: Mapping[str, str]) -> None:
    """Nothing where the controller this computer's client folder reaches answers no hello (rebuilt.answering);
    retire.Refused (exit 1) where it answers, whether it does is not known, or no client folder holds it."""
    from ..fleet import paths
    from . import rebuilt
    from .client import state

    refused = EXITS["refused"]
    try:
        found = state.read(state.folder(home), controller)
    except state.Unenrolled as unenrolled:
        why = unenrolled.why or str(unenrolled)
        raise retire.Refused(UNENROLLED.format(controller=controller, why=why), refused) from None
    named = {"controller": controller, "address": found.address}
    try:
        answered = rebuilt.answering(found, paths.control_dir(environ))
    except rebuilt.Refused as unknown:
        why = getattr(unknown.__cause__, "why", "") or "the connection was lost"
        raise retire.Refused(UNASKED.format(**named, why=one_line(str(why), 300)), refused) from None
    if answered:
        raise retire.Refused(printer.said(ANSWERS, {**named, "retire": retire.RETIRE}), refused)


def shown(home: Home, environ: Mapping[str, str]) -> list[str]:
    """Each host of home's fleet with its address and the certificate its API is pinned to (importing.pinned), as an
    import shows them before its yes; retire.Refused where they are not read."""
    from ..fleet import hosts, importing, overrides, paths
    from ..hosts import model

    layout = hosts.Layout(home, environ)
    lines = []
    try:
        for name in layout.folders():
            reached = hosts.reach(layout, model.Request(host=name, lenient=True))
            fields = reached.fields
            pinned = importing.pinned(name, fields, reached.anchor)
            lines.append(f"  host {name} at {fields.address}:{fields.api_port}, {pinned}")
    except (hosts.Refused, importing.Refused, overrides.Refused, paths.Refused) as error:
        why = one_line(str(error), 300).removeprefix("error: ")
        raise retire.Refused(UNSHOWN.format(why=why), EXITS["refused"]) from None
    return lines


def _passphrase() -> str | None:
    from .client import control as later

    return later._hidden(PROMPT)


def take_over(run: Any, **values: Any) -> int:
    """init --import --take-over's handler: the words, the terminal and this computer's key held, the plan read from the
    record, the controller found not to answer and the passphrase read hidden, each refusal said with nothing asked of
    any machine; then the run (taken): its exit status."""
    from ..engine import rekey
    from ..fleet import paths, registry
    from ..guest.keys import parsed
    from ..runs import ask
    from .client import state

    environ = dict(os.environ)
    given = str(values.get("import_") or "")
    again = Line("init", {"import_": given, "take_over": True})
    if environ.get(state.AGENT_DEVICE):
        return _said(AGENT)
    if any(values.get(name) for name in ("confirm", "list", "no_prompt")):
        return _said(ALONE)
    if ask.terminal() is None:
        return _said(NO_TERMINAL)
    try:
        home = paths.home(PROGRAM_ROOT, environ)
        mine = registry.this_computers_key(user_home=paths.user_home(environ))
        file = paths.user_home(environ) / ".ssh" / "id_ed25519.pub"
        if not mine:
            return _said(printer.said(NO_KEY, {"file": one_line(str(file), None), "line": again}))
        if parsed(mine[0]) is None:
            return _said(rekey.NOT_A_KEY.format(file=one_line(str(file), None)))
        plan = planned(home)
        answers(home, plan.controller, environ)
    except ValueError as error:
        return _said(f"error: {one_line(str(error), 300).removeprefix('error: ')}")
    except retire.Refused as refused:
        return _said(refused.sentence, refused.status)
    typed = (_passphrase() or "") if plan.stage == retire.FRESH else ""
    if plan.stage == retire.FRESH and not typed:
        return _said(NO_PASSPHRASE)
    from ..secret import Secret

    export = Path(os.path.abspath(os.path.expanduser(given)))

    async def work(ctx: Context, say: Callable[[str], None]) -> int:
        return await _taken(ctx, home, plan, (export, Secret(typed), again), mine[0], environ, say)

    return retire_run._run(run, home, environ, {"import_": given, "take_over": True}, work, verb="init")


async def _taken(
    ctx: Context,
    home: Home,
    plan: retire.Plan,
    given: tuple[Path, Secret, Line],
    key: str,
    environ: Mapping[str, str],
    say: Callable[[str], None],
) -> int:
    """The plan said with the hosts, the control VM's ID typed, then taken over the real or stood-in parties: the exit
    status."""
    import asyncio

    from ..runs import ask

    export, _, again = given
    try:
        lines = await asyncio.to_thread(shown, home, environ)
    except retire.Refused as refused:
        say(refused.sentence)
        return refused.status
    if plan.stage == retire.FRESH:
        filled = {"fleet": plan.fleet, "controller": plan.controller, "file": export}
        say("\n".join([PLAN.format(**filled), *lines, STEPS.format(**filled)]))
    else:
        vms = ", ".join(plan.vms) or NONE_LISTED
        say(PLAN_AGAIN.format(controller=plan.controller, fleet=plan.fleet, vms=vms))
    typed = await ask.ask(ctx, ASKED.format(controller=plan.controller), "")
    if str(typed).strip() != plan.controller:
        said = DECLINED.format(controller=plan.controller)
        ctx.decline(said)
        return EXITS["refused"]
    try:
        made = PARTS(ctx, home, plan, environ, say)
    except retire.Refused as refused:
        say(refused.sentence)
        return refused.status
    try:
        return await taken(home, plan, made, given, key, say=say)
    finally:
        made.close()


async def taken(
    home: Home,
    plan: retire.Plan,
    made: Made,
    given: tuple[Path, Secret, Line],
    key: str,
    *,
    say: Callable[[str], None],
) -> int:
    """The take-over from plan's stage, each step kept as done: at FRESH the export imported (EXPORTED), the VMs listed
    and the record written (retire._recorded, the record first: point 17); then unless kept the pools' marks
    (retire.unmarked) and the tokens (Admin.tokens, H-8: after the mark); then this computer's key on the VMs still on
    the retire's list (Taken.rekeyed). The exit status: 0 once all ran, the rekey's where it did not, 2 where a step
    refused, what was done staying for a run again."""
    import asyncio

    export, passphrase, again = given
    file = records.path(home)
    try:
        kept = await asyncio.to_thread(retire._kept, home, plan.controller)
        if plan.stage == retire.FRESH:
            await asyncio.to_thread(retire._keep, home, plan.controller, **{TAKING: True})
            if retire.EXPORTED not in kept:
                imported = await made.over.taken_in(export, passphrase, again)
                say(imported.said)
                await asyncio.to_thread(retire._keep, home, plan.controller, **{retire.EXPORTED: imported.digest})
            plan = dataclasses.replace(plan, vms=await made.over.planned())
            await asyncio.to_thread(retire._recorded, home, plan)
            say(RECORDED.format(file=file, controller=plan.controller, count=len(plan.vms)))
        if not kept.get(retire.MARKED):
            for line in await retire.unmarked(home, plan, made.admin, say):
                say(line)
        if not kept.get(retire.TOKENS):
            say(await made.admin.tokens())
            await asyncio.to_thread(retire._keep, home, plan.controller, **{retire.TOKENS: True})
        status = await made.over.rekeyed(plan.vms, key) if plan.vms else EXITS["done"]
    except retire.Refused as refused:
        say(refused.sentence)
        return refused.status
    except (ValueError, OSError) as error:
        why = one_line(str(error) if isinstance(error, ValueError) else error.strerror or str(error), 300)
        say(printer.said(retire.UNWRITTEN, {"file": file, "why": why.removeprefix("error: "), "retire": again}))
        return EXITS["failed"]
    if status != EXITS["done"]:
        line = Line("init", {"rekey": ",".join(plan.vms)})
        say(printer.said(UNKEYED, {"line": line, "again": again}))
        return status
    say(printer.said(FINISHED, {"retire": retire.RETIRE}))
    return EXITS["done"]


def _said(sentence: str, status: int = EXITS["refused"]) -> int:
    print(f"error: {one_line(sentence, None).removeprefix('error: ')}", file=sys.stderr)
    return status
