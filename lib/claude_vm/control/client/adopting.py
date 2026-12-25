"""aw deploy at a client naming a listed machine (card L44b, §16.11): machines.yml sent to the controller first by
remote.client's one send (remote.relisted, card L44c), then engine/deploy.py's own adopting of the listed machines
named, each adopt the controller's hand-over of that machine (AtClient: the controller's scan before the question,
then adopted.one's key line, proof and marker once); the configure of the rest is the controller's job."""

from __future__ import annotations

import contextlib
import sys
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final

from claude_vm.control import adopted
from claude_vm.control.client import handing, state
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS, Line
from claude_vm.text import one_line

if TYPE_CHECKING:
    from claude_vm.engine import adoption
    from claude_vm.engine import fleet as fleets
    from claude_vm.fleet.opened import Host
    from claude_vm.fleet.paths import Home
    from claude_vm.fleet.record import FleetRecord
    from claude_vm.guest import keys as ssh_keys
    from claude_vm.guest import marker
    from claude_vm.runs.attached import Context
    from claude_vm.ssh import hostkeys, runner

ENDED: Final = "the controller's job of {names} ended with exit {there}, so this command's exit is {status}"
UNASKED_REST: Final = (
    "The adoption was stopped, so {command} was not asked of the controller (machines.yml sent where it changed, and"
    " the controller's scans asked): {command} asks it"
)
UNSEEN: Final = (
    "{name}: the controller {controller} cannot reach it at the address its copy of machines.yml gives ({why}), so"
    " nothing is changed on it: {deploy} run again adopts it once the controller reaches it."
)
OTHER_SEEN: Final = (
    "{name}: the controller {controller} reaches another host key at the address its copy of machines.yml gives than"
    " this computer sees ({seen}), so nothing is changed on it: that address is no way to {name}."
)
UNHELD: Final = (
    "{name}: this computer holds no host key under its name, so the controller's scan has nothing to be compared with"
    " and nothing is changed on it: {deploy} at a terminal shows its key and files it."
)
UNKEYED: Final = (
    "error: this computer's record names the controller {controller} but keeps no key of it, which a machine's key line"
    " needs: nothing was changed on any machine"
)


def _fingerprints(texts: tuple[str, ...]) -> str:
    from claude_vm.ssh import hostkeys

    shown = []
    for text in texts:
        try:
            shown.append(hostkeys.parse(text).fingerprint)
        except hostkeys.Refused:
            shown.append("a key unread")
    return ", ".join(shown) or "no key"


@dataclass
class AtClient:
    """engine/deploy.py's Handing at a client: the controller relayed's scan compared with the host key this computer
    sees (seen), then the machine handed over by adopted.one under the run's own run lock (handed); the names the walk
    did not stop on (going: handed over, or the controller's already), whose configure is the controller's, asked
    inside the run by ask where it is given, a detached run's (finished; review 716's M2, card L44d)."""

    home: Home
    record: FleetRecord
    relayed: handing.Relayed
    key: ssh_keys.Key
    held: dict[str, tuple[str, ...]]
    went: list[str] = field(default_factory=list)
    ask: Callable[[list[str], threading.Event], int] | None = None
    others: list[str] = field(default_factory=list)
    asked: bool = False
    job: Any = None

    def going(self, names: tuple[str, ...]) -> None:
        self.went[:] = names

    async def finished(self, ctx: Context, status: int) -> int:
        import asyncio

        from claude_vm.control.client import remote

        self.job = ctx.job
        if self.ask is None:
            return status
        self.asked = True
        rest = [*self.others, *self.went]
        if not rest:
            return status
        if status == EXITS["cancelled"]:
            command = Line("deploy", {"names": rest}, host_flag="")
            print(printer.said(UNASKED_REST, {"command": command}), file=sys.stderr)
            return status
        return remote._worse(status, await asyncio.to_thread(self.ask, rest, ctx.stopping))

    async def seen(self, target: fleets.Target, at: runner.Target, key: hostkeys.Key | None) -> str:
        import asyncio

        from claude_vm.ssh import hostkeys

        filled: dict[str, object] = {"name": target.name, "controller": self.record.controller}
        filled["deploy"] = Line("deploy", {"names": [target.name]}, host_flag="")
        known, identity = at.known_hosts, at.identity
        held: tuple[str, ...] = (key.text,) if key is not None else ()
        if not held and known is not None and identity is not None:
            with contextlib.suppress(hostkeys.Refused):
                held = tuple(each.text for each in await asyncio.to_thread(hostkeys.kept, known, identity))
        if not held:
            return printer.said(UNHELD, filled)
        self.held[target.name] = held
        try:
            found = await self.relayed.scanned(target.name)
        except handing.Reviewing as reviewing:
            return str(reviewing)
        if isinstance(found, adopted.Unseen):
            return printer.said(UNSEEN, {**filled, "why": one_line(found.why, 300).rstrip(".")})
        if not set(found) & set(held):
            return printer.said(OTHER_SEEN, {**filled, "seen": _fingerprints(tuple(found))})
        return ""

    async def handed(
        self,
        ctx: Context,
        host: Host,
        target: fleets.Target,
        at: runner.Target,
        read: marker.Absent | marker.Fields | marker.Unreadable,
        decision: adoption.PartyDecision,
    ) -> int:
        from claude_vm.engine import report
        from claude_vm.guest import remote

        password = None if target.automation else remote.Password(lambda: host.password)
        fleet, controller = self.record.fleet, self.record.controller
        env = dict(host.environ)
        over = adopted.Over(target.name, ctx.job, at, self.key, fleet, controller, env, password, target.user)

        def say(sentence: str) -> None:
            report.say(ctx, target.identity, "vm", sentence, "")

        def unlocked(_name: str) -> contextlib.AbstractAsyncContextManager[object]:
            return contextlib.nullcontext()

        try:
            ended = await adopted.one(self.home, decision, read, self.relayed, over, say=say, lock=unlocked)
        except adopted.Refused as refused:
            say(str(refused))
            return refused.status
        return ended.status


def _key_of(record: FleetRecord) -> ssh_keys.Key | None:
    from claude_vm.fleet import record as records
    from claude_vm.guest import keys

    for each in record.controllers:
        if each.controller == record.controller and each.state == records.ACTIVE:
            return keys.parsed(each.key)
    return None


def adopts(where: Home, controller: state.Controller, values: Mapping[str, object]) -> bool:
    """Whether a deploy with values adopts a listed machine here (run): it names one, and is no agents' device's run;
    a run --detach then starts detached as a computer's (remote.client, review 700's L7)."""
    from claude_vm.control.client import remote
    from claude_vm.engine import fleet as fleets

    given = values.get("names")
    names = [str(each) for each in given] if isinstance(given, (list, tuple)) else []
    if not names or remote.agents_device(controller):
        return False
    try:
        return bool(fleets.listed_names(where, tuple(names)))
    except fleets.Refused:
        return False


def run(
    where: Home,
    record: FleetRecord,
    controller: state.Controller,
    run: Any,
    values: Mapping[str, object],
    environ: Mapping[str, str],
) -> tuple[int, dict[str, object] | None, Any] | None:
    """A deploy's listed machines adopted here, as the module says: None where it names none (or is an agents' device's
    run, which the controller's job refuses); else its exit status, the values the controller's job is asked with after
    it (the rest of the names, with those the walk did not stop on), None where nothing is left to ask (after a cancel,
    UNASKED; a detached run asks it inside its job, AtClient.finished: review 720's M1), and the run's job (ended)."""
    from claude_vm.control.client import remote
    from claude_vm.engine import deploy
    from claude_vm.engine import fleet as fleets
    from claude_vm.fleet import paths

    given = values.get("names")
    names = [str(each) for each in given] if isinstance(given, (list, tuple)) else []
    if not names or remote.agents_device(controller):
        return None
    try:
        listed = fleets.listed_names(where, tuple(names))
    except fleets.Refused as refused:
        print(f"error: {refused.sentence.removeprefix('error: ')}", file=sys.stderr)
        return EXITS["refused"], None, None
    if not listed:
        return None
    key = _key_of(record)
    if key is None:
        print(printer.said(UNKEYED, {"controller": record.controller}), file=sys.stderr)
        return EXITS["refused"], None, None
    held: dict[str, tuple[str, ...]] = {}
    relayed = handing.Relayed(record.controller, controller, paths.control_dir(environ), held)
    spelled = {each.casefold() for each in listed}
    others = [each for each in names if each.casefold() not in spelled]
    ask = _asking(controller, run, values, environ) if run.detached_run else None
    at_client = AtClient(where, record, relayed, key, held, ask=ask, others=others)
    status = deploy.deploy(run, handing=at_client, **{**values, "names": list(listed)})
    rest = others + at_client.went
    if not rest or at_client.asked:
        return status, None, at_client.job
    there = {**values, "names": rest, "adopt": None}
    if status == EXITS["cancelled"] or run.detached_run:
        print(printer.said(UNASKED_REST, {"command": Line("deploy", there, host_flag="")}), file=sys.stderr)
        return status, None, at_client.job
    return status, there, at_client.job


def ended(job: Any, names: object, there: int, status: int, here: int) -> None:
    """Where the controller's job of names, asked after the run here ended with here, ended there and makes the
    command's status worse, that status into the run's record and a line of it into its text log (card L21)."""
    from claude_vm.runs import job as jobs
    from claude_vm.runs import textlog

    if job is None or status == here:
        return
    shown = ", ".join(str(each) for each in names) if isinstance(names, (list, tuple)) else ""
    why = ENDED.format(names=shown, there=there, status=status)
    outcome = "cancelled" if status == EXITS["cancelled"] else "failed"
    with contextlib.suppress(OSError, ValueError, jobs.Gone):
        job.update(outcome=outcome, exit=status, why=why)
    textlog.after(job, f"end: {why} · outcome={outcome} · exit={status}")


def _asking(
    controller: state.Controller, run: Any, values: Mapping[str, object], environ: Mapping[str, str]
) -> Callable[[list[str], threading.Event], int]:
    """A detached run's ask of the controller's deploy job of rest, its approval's page opened only where the run is
    attended (review 716's M2), its approval's wait stopped once stopping is set (review 720's L1)."""
    from claude_vm.control.client import control, remote
    from claude_vm.fleet import paths
    from claude_vm.schema.words import VERBS

    browse = control.browse if run.attended else None

    def ask(rest: list[str], stopping: threading.Event) -> int:
        there = {**values, "names": rest, "adopt": None}
        at = paths.control_dir(environ)
        return remote.asked(controller, at, VERBS["deploy"], run, there, browse=browse, stopping=stopping)

    return ask


def refused(
    where: Home, controller: state.Controller, values: Mapping[str, object], environ: Mapping[str, str]
) -> int | None:
    """A deploy at a client naming a listed machine refused whole, said, before anything is sent or asked, where a
    computer refuses it before its run (deploy.refusal, fleet.listed_refusal): its exit status; None to go on (review
    706's M1)."""
    from claude_vm.control.client import remote
    from claude_vm.engine import deploy
    from claude_vm.engine import fleet as fleets
    from claude_vm.fleet import hosts

    given = values.get("names")
    names = [str(each) for each in given] if isinstance(given, (list, tuple)) else []
    if not names or remote.agents_device(controller):
        return None
    try:
        every = fleets.listed(where, names)
    except fleets.Refused as refusal:
        print(f"error: {refusal.sentence.removeprefix('error: ')}", file=sys.stderr)
        return EXITS["refused"]
    proxmox = bool(hosts.Layout(where, environ).folders())
    sentence = deploy.refusal(values) or fleets.listed_refusal("deploy", values, every, proxmox=proxmox)
    if not every or sentence is None:
        return None
    print(sentence, file=sys.stderr)
    return EXITS["refused"]
