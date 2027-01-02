"""The kinds names.SCAN_MACHINE and names.PROVE_MACHINE, the controller's two acts on an adopted machine in its
hand-over (card L20f, docs/architecture/engine/12-handover.md §16.12): the scan of its host keys at the address the
controller's machines.yml gives, and the proof, its host key filed for the fleet key, a login as the account listed
signing through the relay, J5's read of its marker and sudo -n true, then the read job's line put on the person's
account (card L84), nothing else."""

from __future__ import annotations

import contextlib
import os
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.service import jobs
from claude_vm.control.service.signins import PLACE
from claude_vm.schema import printer
from claude_vm.schema.printer import Line

if TYPE_CHECKING:
    from claude_vm.control.job.main import Context
    from claude_vm.runs.job import Job
    from claude_vm.ssh import runner

MACHINE: Final = "machine"
KEY: Final = "key"
SCAN_ASKED: Final = (MACHINE, PLACE)
PROVE_ASKED: Final = (MACHINE, KEY, PLACE)
PLACE_FIELDS: Final = ("name", "address", "user", "port")
SCANNED: Final = "adopted.scanned"
PROVED: Final = "adopted.proved"
KEYS: Final = "host_keys"
SCAN_MOST: Final = 15.0
SCAN_WAIT: Final = 5
SUDO_MOST: Final = 30.0
SSH_KEYSCAN: Final = "ssh-keyscan"
UNASKED: Final = "{kind} takes machine, a listed machine's identity{key}, and its place alone"
UNPLACED: Final = "The job was given no place for its machine: the controller's machines.yml lists none of it."
UNSCANNED: Final = "ssh-keyscan answered no host key of {name} at {address} port {port}"
SCAN_SAID: Final = "{name} answers at {address} port {port} with {count} host keys"
UNRELAYED: Final = "The job's unit names no relay for the fleet key (SSH_AUTH_SOCK)."
OTHER_FILED: Final = (
    "the controller files another host key for {name} than this computer holds, and a machine's key is never replaced"
    " there: {release} gives the machine up, the key filed with it, and {deploy} at the person's computer then adopts"
    " it again and hands it over"
)
ELSEWHERE_FILED: Final = (
    "the controller files the host key {name} shows for another machine already, and a key is filed for one machine"
    " alone: {name} needs a host key of its own (one made from another's image shares it)"
)
FILED: Final = {"host.differs": OTHER_FILED, "host.elsewhere": ELSEWHERE_FILED}
UNFILED: Final = "the controller could not file {name}'s host key ({code})"
UNREACHED: Final = "{name} was not reached as {user} with the fleet key ({why})"
UNSUDO: Final = "{user} on {name} may not run sudo -n true ({why})"
SAID: Final = "{name} answered to the fleet key as {user}, its marker read and sudo -n true run"
LINED: Final = "; the read job's line {state} in {file} of {person}"
DECLINED: Final = (
    "; {file} of {person} holds a copy of the read job's line commented out, which is taken as the owner's no, so the"
    " controller's status does not read it"
)
UNREAD: Final = "; the controller's status does not read {person} on {name}, so no read job's line is put on: {why}"
NARROWED: Final = (
    "; {count} other line(s) of its key there, not as the read job writes it (an owner's change), taken out"
)
UNRESOLVED: Final = "the controller could not read {name}'s settings, so its proof was not begun: {why}"
UNLINED: Final = "the read job's line was not put on {person} on {name} ({why})"
UNHANDED: Final = "the job was handed no record of the fleet or no own ID"
NO_HOME: Final = "getent gave no home of {person}"
READ_STATES: Final = {"added": "added", "held": "found as it stands"}


@dataclass(frozen=True)
class Listed:
    """A listed machine as the controller's machines.yml gives it (opened.Opened.listed): name, address, user, port,
    and the person's account and vm_projects_dir ("" where none given), the read job's line's words; why the
    machine's settings could not be read, where they could not (unresolved)."""

    name: str
    address: str
    user: str
    port: int
    person: str = ""
    projects: str = ""
    unresolved: str = ""


def asked(arguments: Mapping[str, object], fields: tuple[str, ...] = SCAN_ASKED) -> str:
    """The listed machine's identity a scan or a proof names (with its key, a proof's); Refused for any other
    arguments."""
    from claude_vm.control.job.main import Refused
    from claude_vm.ssh import runner

    identity, proving = arguments.get(MACHINE), KEY in fields
    shaped = {MACHINE, KEY} & set(fields) <= set(arguments) <= set(fields) and isinstance(identity, str)
    if not shaped or not runner.LISTED_IDENTITY.fullmatch(str(identity)):
        kind = names.PROVE_MACHINE if proving else names.SCAN_MACHINE
        raise Refused(UNASKED.format(kind=kind, key=", its host key" if proving else ""))
    return str(identity)


def keyed(arguments: Mapping[str, object]) -> str:
    """The host key a proof files, "<type> <base64>"; Refused where it is none of that form."""
    from claude_vm.control.job.main import Refused
    from claude_vm.ssh import hostkeys

    given = arguments.get(KEY)
    unasked = Refused(UNASKED.format(kind=names.PROVE_MACHINE, key=", its host key"))
    if not isinstance(given, str):
        raise unasked
    try:
        return hostkeys.parse(given).text
    except ValueError:
        raise unasked from None


def placed(given: object) -> Listed:
    """The place given, the job's PLACE argument; Refused where it is none of its form."""
    from claude_vm.control.job.main import Refused

    held = given if isinstance(given, Mapping) else {}
    words = [held.get(each) for each in PLACE_FIELDS[:3]]
    port, person, projects = held.get("port"), held.get("person"), held.get("projects", "")
    if not all(isinstance(each, str) and each for each in [*words, person]) or type(port) is not int:
        raise Refused(UNPLACED)
    unresolved = held.get("unresolved", "")
    if not isinstance(projects, str) or not isinstance(unresolved, str):
        raise Refused(UNPLACED)
    name, address, user = map(str, words)
    return Listed(name, address, user, int(str(port)), str(person), projects, unresolved)


def _locks(arguments: Mapping[str, object]) -> jobs.Locks:
    identity = arguments.get(MACHINE)
    return {jobs.machine(str(identity)): jobs.Mode.EXCLUSIVE}


SCAN_PLAN: Final = jobs.Plan(_locks, lambda arguments: ["scan"])
PROVE_PLAN: Final = jobs.Plan(_locks, lambda arguments: ["prove"])


def grant(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """The grant a scan's or a proof's job is opened with (starter.Grants): its kind, for the machine it names."""
    if method == names.SCAN_MACHINE:
        return method, asked(arguments)
    if method == names.PROVE_MACHINE:
        return method, asked(arguments, PROVE_ASKED)
    return None


async def scan(ctx: Context) -> str:
    """The work of a scan: ssh-keyscan of the machine's address and port as the controller's machines.yml gives them,
    the keys said in the event SCANNED ("<type> <base64>" each); Refused where none answered in SCAN_MOST."""
    import asyncio

    from claude_vm.control.job.main import Refused
    from claude_vm.ssh import hostkeys

    identity, place = asked(ctx.arguments), placed(ctx.arguments.get(PLACE))
    words = [SSH_KEYSCAN, "-T", str(SCAN_WAIT), "-p", str(place.port), "--", place.address]
    scanning = await ctx.start(words, piped=True)
    try:
        out, _ = await asyncio.wait_for(scanning.communicate(b""), SCAN_MOST)
    except TimeoutError:
        scanning.kill()
        await scanning.wait()
        out = b""
    found: dict[str, None] = {}
    for line in out.decode("utf-8", "replace").splitlines():
        fields = line.split()
        if len(fields) >= 3 and not fields[0].startswith("#"):
            try:
                found[hostkeys.parse(" ".join(fields[1:3])).text] = None
            except ValueError:
                continue
    filled = {"name": place.name, "address": place.address, "port": place.port}
    if not found:
        raise Refused(UNSCANNED.format(**filled))
    ctx.emit(SCANNED, identity, SCAN_SAID.format(**filled, count=len(found)), **{KEYS: list(found)})
    return "succeeded"


async def reached(ctx: Context, identity: str, place: Listed, key: str) -> tuple[Job, runner.Target, Mapping[str, str]]:
    """The listed machine as a job reaches it: straight to its address as its user, its key checked strictly against
    key under its identity, the fleet key signing through the relay alone; Refused where the job names no relay."""
    from pathlib import Path

    from claude_vm.control.job import reach, status_read
    from claude_vm.control.job.main import Refused
    from claude_vm.engine import routes
    from claude_vm.fleet import overrides
    from claude_vm.ssh import runner

    relay = os.environ.get(reach.RELAY, "")
    if not relay:
        raise Refused(UNRELAYED)
    known = os.path.join(ctx.home, reach.KNOWN.format(identity=identity))
    Path(known).write_text(f"{identity} {key}\n")
    control = os.path.dirname(ctx.control(place.user, place.port))
    env = {**os.environ, "SHELL": status_read.SHELL}
    run = reach.run_of(ctx, identity, place.name, overrides.ADOPTED)
    target = await routes.controller_target(
        run, identity, place.address, place.user, control, port=place.port, known_hosts=known,
        ssh=runner.SSH_PROGRAM, settled={"route": "direct", "hop": {}, "policy": "yes"},
        given={reach.AGENT_OPTION: relay}, environ=env,
    )  # fmt: skip
    return run, target, env


async def lined(ctx: Context, run: Job, target: runner.Target, env: Mapping[str, str], place: Listed) -> str:
    """The read job's line (keylines.add_reader, the probe key's) put on place's person's account, through the account
    proved's sudo where it is another (card L84), its folder vm_projects_dir else ~/projects of the person's home:
    what the proof says of it; UNREAD where the gate cannot take the person or folder as its words (root among them);
    Refused, UNLINED, where it was not put on, but the owner's no (DECLINED)."""
    from claude_vm import sessions
    from claude_vm.control import layer
    from claude_vm.control.job.main import Refused
    from claude_vm.control.keys import store
    from claude_vm.control.service.api import Refused as Answered
    from claude_vm.engine import configure
    from claude_vm.fleet import record
    from claude_vm.guest import keylines, reader
    from claude_vm.guest import keys as ssh_keys
    from claude_vm.ssh import runner
    from claude_vm.text import one_line

    person = place.person
    if not person:
        raise Refused(UNPLACED)
    files = ctx.files or {}
    own, text = files.get(layer.SELF), files.get(layer.RECORD)
    try:
        fleet = record.handed(text).fleet if isinstance(text, str) else ""
    except record.Refused:
        fleet = ""
    if not (isinstance(own, str) and own and fleet):
        raise Refused(UNLINED.format(person=person, name=place.name, why=UNHANDED))
    try:
        key = ssh_keys.parsed(await ctx.public(store.PROBE_KEY))
    except Answered as refused:
        raise Refused(UNLINED.format(person=person, name=place.name, why=refused.code)) from None
    if key is None:
        raise Refused(UNLINED.format(person=person, name=place.name, why="the key holder answered no public key"))
    asked = ["getent", "passwd", person]
    found = await runner.run(run, target, asked, b"", runner.Limits(seconds=SUDO_MOST), dict(env))
    try:
        home = configure.home_of(found.lines if isinstance(found, runner.Done) and found.status == 0 else (), person)
    except ValueError:
        raise Refused(UNLINED.format(person=person, name=place.name, why=NO_HOME.format(person=person))) from None
    folder = sessions.projects_dir(place.projects, home)
    why = reader.unreadable(person, folder)
    if why:
        return UNREAD.format(person=person, name=place.name, why=why)
    other = "" if person == place.user else person
    try:
        added = await keylines.add_reader(
            run, target, key, fleet=fleet, controller=own, folder=folder, env=env, person=other
        )
    except keylines.Refused as refused:
        raise Refused(UNLINED.format(person=person, name=place.name, why=one_line(str(refused), 300))) from None
    if isinstance(added, keylines.Added):
        said = LINED.format(state=READ_STATES[added.state], file=added.file, person=person)
        return said + (NARROWED.format(count=added.narrowed) if added.narrowed else "")
    if isinstance(added, keylines.File) and added.state == "declined":
        return DECLINED.format(file=added.file, person=person)
    why = added.why if isinstance(added, keylines.NotReached) else keylines.unadded(added)
    raise Refused(UNLINED.format(person=person, name=place.name, why=one_line(why, 300)))


@dataclass(frozen=True)
class Prove:
    """The work of a proof: reach gives the machine as the job reaches it (reached), line puts the read job's line on
    (lined); the key it filed is taken out again where the proof fails (review 663's M3)."""

    reach: Callable[[Context, str, Listed, str], Awaitable[tuple[Job, runner.Target, Mapping[str, str]]]] = reached
    line: Callable[[Context, Job, runner.Target, Mapping[str, str], Listed], Awaitable[str]] = lined

    async def __call__(self, ctx: Context) -> str:
        import asyncio

        from claude_vm.control.job.main import Refused
        from claude_vm.control.service.api import Refused as Answered

        identity, key = asked(ctx.arguments, PROVE_ASKED), keyed(ctx.arguments)
        place = placed(ctx.arguments.get(PLACE))
        if place.unresolved:
            raise Refused(UNRESOLVED.format(name=place.name, why=place.unresolved))
        try:
            filed = await ctx.file(identity, key)
        except Answered as refused:
            raise Refused(filed_said(place.name, refused.code)) from None
        try:
            said = await self._proved(ctx, identity, place, key)
        except BaseException:
            if filed:
                with contextlib.suppress(Answered, OSError):
                    await asyncio.shield(ctx.unfile(identity))
            raise
        ctx.emit(PROVED, identity, SAID.format(name=place.name, user=place.user) + said)
        return "succeeded"

    async def _proved(self, ctx: Context, identity: str, place: Listed, key: str) -> str:
        from claude_vm.control.job.main import Refused
        from claude_vm.guest import marker, remote
        from claude_vm.ssh import runner
        from claude_vm.text import one_line

        run, target, env = await self.reach(ctx, identity, place, key)
        read = await marker.read(run, target, env=env)
        if isinstance(read, marker.NotReached):
            raise Refused(UNREACHED.format(name=place.name, user=place.user, why=one_line(read.why, 300)))
        words = [remote.SUDO, "-n", "true"]
        found = await runner.run(run, target, words, b"", runner.Limits(seconds=SUDO_MOST), dict(env))
        if not (isinstance(found, runner.Done) and found.status == 0):
            why = one_line(getattr(found, "said", "") or getattr(found, "why", "") or type(found).__name__, 300)
            raise Refused(UNSUDO.format(name=place.name, user=place.user, why=why))
        return await self.line(ctx, run, target, env, place)


def filed_said(name: str, code: str) -> str:
    """Why the proof of name did not file its host key, the key holder's refusal code said (FILED, else UNFILED)."""

    sentence = FILED.get(code, UNFILED)
    release = Line("release", {"name": name}, host_flag="")
    deploy = Line("deploy", {"names": [name]}, host_flag="")
    return printer.said(sentence, {"name": name, "code": code, "release": release, "deploy": deploy})
