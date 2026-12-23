"""The adopted machines' share of control --retire and of a take-over (card L25e, §16.11): each machine machines.yml
lists judged by its marker before the yes (`judged`), the person's login proved before the record (`proved`), and after
it, machine by machine, its marker rewritten to none, the retired controller's lines out of every file sshd reads, its
sessions ended and all read back (`finished`), each through the owner's account and its sudo (`Reached`, `reached`)."""

from __future__ import annotations

import dataclasses
from collections.abc import AsyncGenerator, Callable, Collection, Mapping, Sequence
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Final, Protocol

from ..guest import account, bundle, keylines, marker, remote
from ..guest import keys as ssh_keys
from ..schema import printer
from ..ssh import runner
from ..text import one_line
from .retire import RETIRE, Proof

if TYPE_CHECKING:
    from ..fleet.paths import Home
    from ..runs.attached import Context
    from ..runs.job import Job
    from ..secret import Secret

PYTHON: Final = bundle.PYTHON
SUDO: Final = remote.SUDO
LISTED: Final = "listed"
UNREACHED: Final = "unreached"
LEFT: Final = "left"
WAYS: Final = (LISTED, UNREACHED, LEFT)
PLANNED: Final = {
    LISTED: (
        "{name}: its marker names the control VM {controller}: after the record, its marker is rewritten to none, the"
        " control VM's key lines go from every file sshd reads, its sessions end, and all is read back."
    ),
    UNREACHED: (
        "{name}: it cannot be reached now from this computer ({why}): it goes on the retire's list unchanged, open to"
        " the control VM {controller} until a run finishes it, and {retire} run again finishes it."
    ),
    LEFT: (
        "{name}: its marker says {seen}, no machine of the control VM {controller}'s: the retire changes nothing on it."
    ),
}
NOT_REACHED: Final = (
    "{name} was not reached ({why}): it stays on the retire's list, open to the retired control VM until a run finishes"
    " it, and {retire} run again finishes it."
)
NOT_PROVED: Final = "this computer did not log in to it with your key ({why})"
UNOWNED: Final = "no line of a key this computer's ssh offers stands in a file sshd reads for {account}"
UNSHOWN: Final = (
    "its sshd did not say which files it reads, or names an AuthorizedKeysCommand, so no file shows your key's line"
)
ANOTHER: Final = (
    "{name}: its marker says {seen}, where the retire takes back a machine of the fleet {fleet} from the control VM"
    " {controller}: it is left whole and stays on the retire's list; where it is this fleet's no more, take it out of"
    " machines.yml, and {retire} run again takes it off the list."
)
DIFFERS: Final = (
    "{name}: its marker changed since it was read (root sees {now}), so it was not written; it stays on the retire's"
    " list, and {retire} run again reads it again."
)
UNWRITTEN: Final = (
    "{name}: its marker was not written ({why}); it stays on the retire's list, and {retire} run again goes on."
)
UNREMOVED: Final = (
    "{name}: the retired control VM's key was not taken out ({why}); it stays on the retire's list, and {retire} run"
    " again goes on from it."
)
UNEXACT: Final = (
    "{name}: the automation account {account}'s keys were not made yours alone ({why}); it stays on the retire's list,"
    " and {retire} run again goes on from it."
)
UNENDED: Final = (
    "{name}: the retired control VM's sessions on {account} were not ended ({why}); it stays on the retire's list, and"
    " {retire} run again goes on from it."
)
LANDED: Final = (
    "{name}: its marker says {seen} again once the retired control VM's sessions ended, a step of its in flight landing"
    " after the rewrite: it stays on the retire's list, and {retire} run again finishes it."
)
STANDS: Final = (
    "{name}: a line of the retired control VM's key still stands at {lines} once taken out; it stays on the retire's"
    " list, and {retire} run again goes on from it."
)
FINISHED: Final = (
    "{name}: taken back from the control VM {controller}: its marker names none, and its key lines are out of every"
    " file sshd reads for {account}, read back so."
)
ENDED: Final = "{count} session(s) of its key on {account} ended."
MIXED: Final = (
    "{name}: a line naming the retired control VM was left at {lines}, as its key has a line of another form there too,"
    " which may be a person's: take it out by hand where it is not."
)
UNOPENED: Final = "error: the machines machines.yml lists are not read ({why}): nothing was changed on any of them"


class Machine(Protocol):
    """One adopted machine as this computer reaches it, by the person's key at the owner's account, each act as that
    account and, where it asks, its sudo: the key lines listed by a login of its own (J17), its marker read (J5) and
    compared and written (L20), lines taken out (J17), and where it opts in the automation account's keys made the
    person's and its sessions of some keys ended (L20d)."""

    @property
    def name(self) -> str: ...

    @property
    def opted(self) -> bool: ...

    async def listed(self) -> keylines.Listed | keylines.NotReached: ...

    async def read(self) -> marker.Read: ...

    async def swap(
        self, data: bytes, expect: str, shown: marker.Absent | marker.Fields | marker.Unreadable
    ) -> marker.Swapped: ...

    async def remove(
        self,
        keys: Sequence[ssh_keys.Key],
        given: keylines.Given | None,
        read: keylines.Read | None,
        listed: keylines.Listed,
    ) -> keylines.Removed | keylines.NotReached: ...

    async def exact(self) -> account.Outcome: ...

    async def end(self, fingerprints: Sequence[str]) -> account.Outcome: ...


@dataclasses.dataclass(frozen=True)
class Judged:
    """One machine before the yes: its name, its way (WAYS: on the retire's list, on it unreached, or left), and what
    the plan says of it."""

    name: str
    way: str
    said: str

    @property
    def on_list(self) -> bool:
        return self.way != LEFT


@dataclasses.dataclass(frozen=True)
class Finished:
    """What step 8 said of the machines, a line each, and the names left on the list by a marker another party wrote
    (J6's refusal)."""

    said: tuple[str, ...]
    refused: tuple[str, ...]


def seen(read: marker.Absent | marker.Fields | marker.Unreadable) -> str:
    """What a marker read shows, in plain words: both its values, or that there is none to read."""
    if isinstance(read, marker.Fields):
        return f"fleet {read.fleet}, controller {read.controller}"
    if isinstance(read, marker.Absent):
        return "nothing, as it has no marker"
    return f"nothing that reads as a marker ({read.reason})"


def _filled(sentence: str, **values: object) -> str:
    return printer.said(sentence, {"retire": RETIRE, **values})


async def judged(machines: Sequence[Machine], fleet: str, controller: str) -> tuple[Judged, ...]:
    """Each machine before the yes, by its marker read as the person (J5): this fleet's naming controller, on the
    list; not reached, on the list unchanged; any other, left. Nothing is changed on any machine."""
    found: list[Judged] = []
    for each in machines:
        read = await each.read()
        values = {"name": each.name, "controller": controller}
        if isinstance(read, marker.NotReached):
            way, values = UNREACHED, {**values, "why": one_line(read.why, 300).rstrip(".")}
        elif read == marker.Fields(fleet, controller):
            way = LISTED
        else:
            way, values = LEFT, {**values, "seen": seen(read)}
        found.append(Judged(each.name, way, _filled(PLANNED[way], **values)))
    return tuple(found)


def _unkept(listed: keylines.Listed, name: str) -> str:
    """Why no line of a key this computer's ssh offers stands for the account listed, as machines' _kept_line asks
    before a line is taken out; "" where one does."""
    if listed.source != keylines.SSHD or listed.command:
        return UNSHOWN
    if not any(line.own for line in listed.lines):
        unread = f" (and it could not read {'; '.join(listed.unread)})" if listed.unread else ""
        return UNOWNED.format(account=name) + unread
    return ""


async def _login(each: Machine) -> keylines.Listed | Proof:
    """each's key lines by a login of its own with a line of this computer's key standing; else its Proof, unreached
    where it gave no answer, not proved where no line of the key stands."""
    listed = await each.listed()
    if isinstance(listed, keylines.NotReached):
        return Proof(each.name, one_line(listed.why, 300).rstrip("."), unreached=True)
    why = _unkept(listed, "the owner's account")
    return Proof(each.name, NOT_PROVED.format(why=why)) if why else listed


async def proved(machines: Sequence[Machine]) -> tuple[Proof, ...]:
    """Each machine's Proof, in turn: proved (why "") where this computer logs in by the person's key on a login of its
    own and a line of that key stands, unreached where it gave no answer, not proved otherwise."""
    found: list[Proof] = []
    for each in machines:
        login = await _login(each)
        found.append(Proof(each.name) if isinstance(login, keylines.Listed) else login)
    return tuple(found)


def _ours(
    listed: keylines.Listed, fleet: str, controller: str, key: ssh_keys.Key, readers: Collection[str]
) -> tuple[set[str], keylines.Read, tuple[str, ...]]:
    """The fingerprints to take out, the key's own and every one whose lines all name fleet and controller in the
    product's form (machines.by_record); the read job's lines naming fleet and controller or one of readers (L84's
    read_lines: review 718's M1); and the file:line of each such line left beside a line of another form."""
    from . import machines

    recorded, mixed = machines.by_record(listed, fleet, controller, {key.fingerprint})
    held = {line.fingerprint for line in listed.lines}
    return {key.fingerprint, *recorded} & held, keylines.read_lines(listed, fleet, {controller, *readers}), mixed


def _unremoved(name: str, why: str) -> str:
    return _filled(UNREMOVED, name=name, why=one_line(why, 300).rstrip("."))


async def _taken(
    each: Machine, fleet: str, controller: str, key: ssh_keys.Key, readers: Collection[str]
) -> list[str] | str:
    """The retired controller's lines taken out of each's files, then, where it opts in, the automation account's keys
    made the person's and its sessions of the key ended: what is said of it, or the sentence it stopped with."""
    login = await _login(each)
    if isinstance(login, Proof):
        return _unremoved(each.name, login.why)
    taking, read, mixed = _ours(login, fleet, controller, key, readers)
    told: list[str] = []
    if taking or read.fingerprints:
        recorded = tuple(sorted(taking - {key.fingerprint}))
        given = keylines.Given(recorded) if recorded else None
        try:
            removed = await each.remove((key,), given, read if read.fingerprints else None, login)
        except keylines.Refused as refused:
            return _unremoved(each.name, str(refused))
        if isinstance(removed, keylines.NotReached):
            return _unremoved(each.name, removed.why)
        unchanged = [file.said(each.name) for file in removed.files if file.state in ("refused", "failed")]
        if unchanged:
            return _unremoved(each.name, "; ".join(unchanged))
        told.extend(removed.said(each.name) if not each.opted else ())
    if mixed:
        told.append(MIXED.format(name=each.name, lines=", ".join(mixed)))
    if each.opted:
        made = await each.exact()
        if not isinstance(made, account.Keyed):
            assert isinstance(made, (account.Refused, account.SudoRefused, account.NotReached))
            return _filled(UNEXACT, name=each.name, account=account.ACCOUNT, why=account.sentence(made).rstrip("."))
        ended = await each.end((key.fingerprint,))
        if not isinstance(ended, account.Ended):
            assert isinstance(ended, (account.Refused, account.SudoRefused, account.NotReached))
            return _filled(UNENDED, name=each.name, account=account.ACCOUNT, why=account.sentence(ended).rstrip("."))
        told.append(ENDED.format(count=ended.ended, account=account.ACCOUNT))
    return told


async def _one(
    each: Machine, fleet: str, controller: str, key: ssh_keys.Key, readers: Collection[str]
) -> tuple[str, bool, bool]:
    """One machine of step 8 in order: its marker compared and rewritten to none where it names the retired
    controller, the lines out and the sessions ended (_taken), then the marker and the lines read back: what is said,
    whether it leaves the list, and whether it stays for a marker another party wrote."""
    import datetime

    name = each.name
    read = await each.read()
    if isinstance(read, marker.NotReached):
        return _filled(NOT_REACHED, name=name, why=one_line(read.why, 300).rstrip(".")), False, False
    if isinstance(read, marker.Fields) and read == marker.Fields(fleet, controller):
        data = marker.render(name, read.adopted or datetime.datetime.now().date(), fleet, read.configured)
        swapped = await each.swap(data, marker.token(read), read)
        if isinstance(swapped, marker.Differs):
            return _filled(DIFFERS, name=name, now=marker.described(swapped.now)), False, False
        if not isinstance(swapped, marker.Done):
            why = getattr(swapped, "reason", "") or getattr(swapped, "said", "") or getattr(swapped, "why", "")
            return _filled(UNWRITTEN, name=name, why=one_line(str(why), 300).rstrip(".")), False, False
    elif read != marker.Fields(fleet, marker.NONE):
        filled = {"name": name, "seen": seen(read), "fleet": fleet, "controller": controller}
        return _filled(ANOTHER, **filled), False, True
    taken = await _taken(each, fleet, controller, key, readers)
    if isinstance(taken, str):
        return taken, False, False
    return await _read_back(each, fleet, controller, key, readers, taken)


async def _read_back(
    each: Machine, fleet: str, controller: str, key: ssh_keys.Key, readers: Collection[str], told: list[str]
) -> tuple[str, bool, bool]:
    """each read again after its sessions ended (X76: a step in flight may land after the rewrite): its marker naming
    none of the retired controller and no line of its key standing, it leaves the list."""
    name = each.name
    again = await each.read()
    if isinstance(again, marker.NotReached):
        return _filled(NOT_REACHED, name=name, why=one_line(again.why, 300).rstrip(".")), False, False
    if again == marker.Fields(fleet, controller):
        return _filled(LANDED, name=name, seen=seen(again)), False, False
    login = await _login(each)
    if isinstance(login, Proof):
        return _unremoved(name, login.why), False, False
    taking, read, _ = _ours(login, fleet, controller, key, readers)
    taking |= set(read.fingerprints)
    standing = [f"{line.file}:{line.line}" for line in login.lines if line.fingerprint in taking]
    if standing:
        return _filled(STANDS, name=name, lines=", ".join(standing)), False, False
    done = FINISHED.format(name=name, controller=controller, account="the owner's account")
    return " ".join((done, *told)), True, False


async def finished(
    machines: Sequence[Machine],
    *,
    fleet: str,
    controller: str,
    key: ssh_keys.Key,
    done: Callable[[str], None],
    readers: Collection[str] = (),
    stopping: Callable[[], bool] = lambda: False,
) -> Finished:
    """Step 8 for each machine, in turn (_one): done(name) once it is finished, so it leaves the retire's list; the
    read job's lines of controller and readers (the record's controllers) taken out with the key's. A machine not
    reached, a marker not written or a line left keeps its place, said; one whose marker another party wrote is left
    whole and named among refused. Nothing is asked of a machine once stopping."""
    import asyncio

    said: list[str] = []
    refused: list[str] = []
    for each in machines:
        if stopping():
            break
        line, off, other = await _one(each, fleet, controller, key, readers)
        said.append(line)
        if other:
            refused.append(each.name)
        if off:
            await asyncio.to_thread(done, each.name)
    return Finished(tuple(said), tuple(refused))


def listed_names(home: Home) -> tuple[str, ...]:
    """The machines home's machines.yml lists, by name, in its order: none where it is not there. machines.Refused
    (fleet/machines.py's) where it is refused."""
    from ..fleet import machines as listed_machines

    return tuple(each.name for each in listed_machines.load(home, vms=()))


def among(names: Collection[str], listed: Collection[str]) -> tuple[list[str], list[str]]:
    """names split, each in any case, into those listed (the machines') and the rest (the VMs'), in names' order."""
    held = {each.casefold() for each in listed}
    return [each for each in names if each.casefold() in held], [each for each in names if each.casefold() not in held]


def _strings(value: object) -> tuple[str, ...]:
    return tuple(each for each in value if isinstance(each, str)) if isinstance(value, (list, tuple)) else ()


@dataclasses.dataclass(frozen=True)
class Reached:
    """Machine's acts on one adopted machine over target, the owner's account on a login of its own, its sudo's
    password where the vault holds one; keys, the person's, which the automation account is made to hold (opted)."""

    name: str
    job: Job
    target: runner.Target
    env: Mapping[str, str]
    password: remote.Password | None
    keys: tuple[str, ...] = ()
    automation: bool = False

    @property
    def opted(self) -> bool:
        return self.automation

    async def listed(self) -> keylines.Listed | keylines.NotReached:
        on = {"env": self.env, "password": self.password, "python": PYTHON, "become_exe": SUDO}
        try:
            return await keylines.list(self.job, self.target, **on)
        except keylines.Refused as refused:
            return keylines.NotReached(one_line(str(refused), 300))

    async def read(self) -> marker.Read:
        return await marker.read(self.job, self.target, env=self.env, python=PYTHON)

    async def swap(
        self, data: bytes, expect: str, shown: marker.Absent | marker.Fields | marker.Unreadable
    ) -> marker.Swapped:
        on = {"env": self.env, "password": self.password, "python": PYTHON, "become_exe": SUDO}
        return await marker.swap(self.job, self.target, data, expect, shown=shown, **on)

    async def remove(
        self,
        keys: Sequence[ssh_keys.Key],
        given: keylines.Given | None,
        read: keylines.Read | None,
        listed: keylines.Listed,
    ) -> keylines.Removed | keylines.NotReached:
        on = {"env": self.env, "password": self.password, "python": PYTHON, "become_exe": SUDO}
        return await keylines.remove(
            self.job,
            self.target,
            keys,
            name=self.name,
            given=given,
            read=read,
            listed=listed,
            **on,
        )

    async def exact(self) -> account.Outcome:
        try:
            held = account.held_keys(self.keys)
        except runner.Refused as refused:
            return account.NotReached(one_line(str(refused), 300))
        on = {"env": self.env, "password": self.password, "python": PYTHON, "become_exe": SUDO}
        return await account.exact(self.job, self.target, held, **on)

    async def end(self, fingerprints: Sequence[str]) -> account.Outcome:
        on = {"env": self.env, "password": self.password, "python": PYTHON, "become_exe": SUDO}
        return await account.end(self.job, self.target, ending=fingerprints, **on)


@asynccontextmanager
async def reached(
    ctx: Context, home: Home, names: Sequence[str], environ: Mapping[str, str], key: Secret | None
) -> AsyncGenerator[list[Reached]]:
    """Each machine of names machines.yml lists, as this computer reaches it at the owner's account by the person's
    key on a login of its own (init_machines' way: the fleet opened with no Proxmox host), the vault opened by key where
    given (after the import), else read only where its key is there (a client's); the automation account's keys, the
    listed vm_ssh_public_keys. retire.Refused, UNOPENED, where they are not read."""
    import asyncio

    from ..engine import configure, init_machines
    from ..engine import fleet as fleets
    from ..engine import routes as roads
    from ..fleet import overrides, paths
    from .retire import Refused

    if not names:
        yield []
        return
    try:
        host = await asyncio.to_thread(fleets.open_machines, home, (), environ, key=key, client=key is None)
    except init_machines.OPENING as error:
        raise Refused(UNOPENED.format(why=one_line(str(error), 300).removeprefix("error: ").rstrip("."))) from None
    with host:
        try:
            found = await asyncio.to_thread(fleets.requested, host, list(names), change=False, addresses=False)
            route = await roads.settle(ctx, host, vms=False)
            at = await route.targets(list(found.targets))
            keys = [configure.listed_settings(host, each)["vm_ssh_public_keys"].value or () for each in found.targets]
        except (fleets.Refused, roads.Refused, overrides.Refused, paths.Refused, ValueError) as error:
            why = getattr(error, "sentence", "") or str(error)
            raise Refused(UNOPENED.format(why=one_line(why, 300).removeprefix("error: ").rstrip("."))) from None
        held = init_machines.password_of(host, "")
        password = None if held is None else remote.Password(lambda: held)
        env = dict(host.environ)
        made = [
            Reached(
                target.name,
                ctx.job,
                dataclasses.replace(one, alone=True),
                env,
                password,
                _strings(listed),
                bool(target.automation),
            )
            for target, one, listed in zip(found.targets, at, keys, strict=True)
        ]
        yield made
