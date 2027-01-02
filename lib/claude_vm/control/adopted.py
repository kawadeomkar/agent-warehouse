"""The adopted machines' hand-over at the person's computer (card L20b, §16.12): the plan before the yes (`planned`),
then each machine's key line, the controller's proved login and its marker, and the record last (`handed`), in an order
safe to stop anywhere; at a client, a machine's typed name as that one machine's hand-over (`one`). The controller's
two acts (`Controller`) and this computer's on a machine (`Reach`, `Over` the real one) are handed in; nothing here
reads the terminal, and only this computer writes a marker, by the compare-and-write."""

from __future__ import annotations

import contextlib
import dataclasses
import datetime
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from typing import TYPE_CHECKING, Final, Protocol

from ..guest import bundle, keylines, marker, remote, runlock
from ..guest import keys as ssh_keys
from ..schema import printer
from ..schema.words import EXITS, Line
from ..text import one_line

if TYPE_CHECKING:
    from ..engine import adoption
    from ..fleet.paths import Home
    from ..fleet.record import FleetRecord
    from ..runs.job import Job
    from ..ssh import runner

PYTHON: Final = bundle.PYTHON
SUDO: Final = remote.SUDO
CONTROL: Final = Line("control", host_flag="")
HAND: Final = "hand"
CHECK: Final = "check"
LEFT: Final = "left"
UNREACHED: Final = "unreached"
WAYS: Final = (HAND, CHECK, LEFT, UNREACHED)
ELSEWHERE: Final = (
    "error: this computer's record ({file}) {named}, not {controller}: a fleet is handed over to one controller, so"
    " nothing was changed on any machine or in any record"
)
UNRECORDED: Final = "error: {file} is not there: nothing was changed on any machine or in any record"
NOT_READ: Final = (
    "{name}: it cannot be reached now from this computer ({why}), so nothing is changed on it; it stays on the"
    " hand-over's list, and {control} run again hands it over."
)
NOT_RELISTED: Final = (
    "{name}: it cannot be reached now from this computer ({why}), so nothing is changed on it; this computer's record"
    " names the controller and does not list it, so it is not put back on the hand-over's list."
)
UNSCANNED: Final = (
    "{name}: the controller cannot reach it at the address it will use ({why}), so nothing is changed on it; it stays"
    " on the hand-over's list, and {control} run again hands it over."
)
OTHER_KEY: Final = (
    "{name}: the controller reaches another host key at the address it will use than this computer holds under its"
    " name ({seen}), so nothing is changed on it: that address is no way to {name}."
)
UNFILED: Final = (
    "{name}: this computer holds no host key under its name, so the controller's scan of its address has nothing to be"
    " compared with and nothing is changed on it: {deploy} files its key, and {control} run again hands it over."
)
PLANNED: Final = {
    HAND: "{name}: its marker says this fleet, controller none: it is handed over to {controller}: your key adds the"
    " controller's key line, the controller proves a login, then this computer writes its marker.",
    CHECK: "{name}: its marker names {controller} already: its key line is found and its login proved, nothing"
    " rewritten.",
}
HANDED: Final = (
    "{name}: handed over to the controller {controller}: its key line {state} in {file}, its login proved, then its"
    " marker written by this computer."
)
CHECKED: Final = (
    "{name}: its marker names the controller {controller} already: its key line {state} in {file} and its login"
    " proved; nothing rewritten."
)
STATES: Final = {"added": "added", "held": "found as it stands"}
UNKEYED: Final = (
    "{name}: the controller's key line was not added ({why}), so nothing was changed on it; it stays on the"
    " hand-over's list."
)
DECLINED: Final = (
    "{name}: {file} holds a copy of the controller's line commented out, which is taken as the owner's no, so it is"
    " left: nothing was changed on it, it is off the hand-over's list, and {control} run again leaves it alike while"
    " that copy stands."
)
FILE_SAID: Final = {
    "absent": "{file}'s folder is not there",
    "refused": "{file} was not changed ({why})",
    "failed": "{file} was not written ({why})",
}
UNPROVED: Final = (
    "{name}: the controller's login was not proved ({why}), so its marker was not written: {undone}; it is on the"
    " hand-over's list until it is proved."
)
COMMANDED: Final = (
    "{name}: its sshd takes keys from an AuthorizedKeysCommand, which no retire can prove gives the controller's key no"
    " more, so it is not handed over: {undone}; it stays on the hand-over's list until that AuthorizedKeysCommand is"
    " out of its sshd, and {control} run again hands it over then."
)
COMMANDED_HERE: Final = (
    "{name}: its sshd takes keys from an AuthorizedKeysCommand, which no retire can prove gives the controller's key no"
    " more, so nothing of the hand-over stays on it: {undone}; take that AuthorizedKeysCommand out of its sshd, and"
    " {deploy} run again hands it over."
)
UNDONE: Final = "the key line this hand-over added was taken out again, the file as it was"
EDITED: Final = "a line of the controller's key the owner edited was kept as it is"
UNLINED: Final = "no line of the controller's key stands there"
NOT_UNDONE: Final = "the controller's key line could not be taken out again ({why})"
NOT_UNREAD: Final = "; the read job's line its proof put on {person} could not be taken out again ({why})"
KEPT: Final = "its key line stays, as its marker names the controller already"
DIFFERS: Final = (
    "{name}: its marker changed since it was read (root sees {now}), so it was not written: {undone}; {control} run"
    " again reads it again."
)
NAMED_NOW: Final = "its key line stays, as its marker names the controller now"
UNREAD_NOW: Final = "its key line stays, as its marker could not be read again ({why})"
UNWRITTEN: Final = (
    "{name}: its marker was not written ({why}); it stays on the hand-over's list, and {control} run again finishes it."
)
UNKEYED_HERE: Final = (
    "{name}: the controller's key line was not added ({why}), so nothing of the hand-over was changed on it: {deploy}"
    " run again hands it over."
)
DECLINED_HERE: Final = (
    "{name}: {file} holds a copy of the controller's line commented out, which is taken as the owner's no, so it is"
    " left: nothing of the hand-over was changed on it, and {deploy} run again leaves it alike while that copy stands."
)
UNPROVED_HERE: Final = (
    "{name}: the controller's login was not proved ({why}), so its marker was not written: {undone}; it stays on the"
    " controller's copy of machines.yml, unproved, and {deploy} run again hands it over."
)
DIFFERS_HERE: Final = (
    "{name}: its marker changed since it was read (root sees {now}), so it was not written: {undone}; {deploy} run"
    " again reads it again."
)
UNWRITTEN_HERE: Final = "{name}: its marker was not written ({why}); {deploy} run again finishes it."
STILL: Final = "Still to hand over, on this computer's record's list: {names}. {control} run again goes on from them."
STILL_ONE: Final = "Still to hand over, on this computer's record's list: {names}. {control} run again goes on from it."
ROOT_SEES: Final = "{name}: root sees {now} at its marker's name, which this computer's typed name replaces."
UNTYPED: Final = "a machine's typed name at a client is handed over when its decision is an adopt by that controller"
WHENCE: Final = "the adopted machines' hand-over's"
LOCK_HELD: Final = (
    "{name}: {whose} holds its run lock, so it is not handed over now. {control} run again goes on from it."
)
LOCK_UNTAKEN: Final = "{name}: its run lock was not taken ({why}), so it is not handed over now."
LOCK_LOST: Final = (
    "{name}: the run lock on it was lost ({why}), so its hand-over stopped where it was. {control} run again goes on"
    " from it."
)


class Refused(Exception):
    """The hand-over refused before it changed anything on any machine or in any record: the sentence."""

    status: Final = EXITS["refused"]


@dataclasses.dataclass(frozen=True)
class Unseen:
    """The controller did not reach a machine at the address it will use: why, one line."""

    why: str


@dataclasses.dataclass(frozen=True)
class Proof:
    """The controller's login to a machine (card L20b's step b): proved where it logged in, read the marker by J5's read
    and ran sudo -n true; why not otherwise, one line."""

    proved: bool
    why: str = ""


class Controller(Protocol):
    """The controller's two acts on a machine, the scan before the yes and the proof after its key line."""

    @property
    def id(self) -> str: ...

    async def scanned(self, name: str) -> tuple[str, ...] | Unseen: ...

    async def proved(self, name: str) -> Proof: ...


class Reach(Protocol):
    """This computer's acts on one machine, by the person's key: its marker read (J5), the controller's key line added
    (J17), that line taken out again where the hand-over's own, its marker compared and written (L20)."""

    @property
    def name(self) -> str: ...

    @property
    def held(self) -> tuple[str, ...]: ...

    async def read(self) -> marker.Read: ...

    async def add(self) -> keylines.Added | keylines.File | keylines.NotReached: ...

    async def undo(self, added: keylines.Added) -> str: ...

    async def swap(
        self,
        data: bytes,
        expect: str,
        shown: marker.Absent | marker.Fields | marker.Unreadable,
        said: Callable[[str], None] | None = None,
    ) -> marker.Swapped: ...

    async def take(self, lost: Callable[[str], None]) -> runlock.Lease | runlock.Busy | runlock.NotReached: ...


type Read = marker.Absent | marker.Fields | marker.Unreadable
type Lock = Callable[[str], AbstractAsyncContextManager[object]]


class NotLocked(Exception):
    """A machine's run lock not taken (Busy, NotReached), or lost while it was handed over: the sentence said of it, and
    its status (J6's)."""

    def __init__(self, sentence: str, status: int) -> None:
        super().__init__(sentence)
        self.status = status


def locked(reaches: Sequence[Reach]) -> Lock:
    """Each machine's run lock (card L20e, §16.10) by its Reach's take, never waited for: NotLocked naming whose run
    holds it, or why it was not taken; a lease lost while held stops that machine alone, its steps cancelled and
    NotLocked raised in their place, so the next machine goes on (the coordinator's ruling on L20e's Q5)."""
    import asyncio

    by_name = {each.name: each for each in reaches}

    @contextlib.asynccontextmanager
    async def lock(name: str):
        task = asyncio.current_task()
        assert task is not None
        lost: list[str] = []

        def gone(why: str) -> None:
            lost.append(why)
            task.cancel()

        got = await by_name[name].take(gone)
        if isinstance(got, runlock.Busy):
            whose = runlock.whose(got.holder)
            raise NotLocked(_said(LOCK_HELD, name=name, whose=whose), EXITS["machine_refused"])
        if isinstance(got, runlock.NotReached):
            raise NotLocked(_said(LOCK_UNTAKEN, name=name, why=got.why.rstrip(".")), EXITS["machine_refused"])
        try:
            yield got
        except asyncio.CancelledError:
            if lost and task.uncancel() == 0:
                raise NotLocked(_said(LOCK_LOST, name=name, why=lost[0]), EXITS["failed"]) from None
            raise
        finally:
            await got.release()

    return lock


@dataclasses.dataclass(frozen=True)
class Judged:
    """One machine as the plan found it: its name, its way (WAYS), the marker read (None where none was), what the
    plan says of it, whether one unread may go on the record's list (listing), and whether that list holds it already
    (owed: at any run, a first one's or a run again's, as after a rebuild; it comes off once proved, card L99a)."""

    name: str
    way: str
    read: Read | None
    said: str
    listing: bool = True
    owed: bool = False

    @property
    def listed(self) -> bool:
        """Whether it goes on, or stays on, the record's list of machines still to hand over."""
        unread = self.read is None and self.listing
        unread = unread or (isinstance(self.read, marker.Fields) and self.read.controller == marker.NONE)
        return self.way in (HAND, CHECK) or (self.way == UNREACHED and unread) or (self.owed and self.way != LEFT)


@dataclasses.dataclass(frozen=True)
class Plan:
    """The plan before the yes: the fleet, the controller, and each machine judged, in the order given."""

    fleet: str
    controller: str
    judged: tuple[Judged, ...]

    def lines(self) -> tuple[str, ...]:
        """What the plan says, a line a machine."""
        return tuple(each.said for each in self.judged)


@dataclasses.dataclass(frozen=True)
class Ended:
    """A hand-over's end: its exit status (EXITS', by J6's meanings) and what it said, a line a machine."""

    status: int
    said: tuple[str, ...]


def _owned(record: FleetRecord | None, controller: str, file: object) -> FleetRecord:
    """record, where it names no controller or controller, and hands over to none or to controller; Refused else."""
    from ..fleet import record as records

    if record is None:
        raise Refused(UNRECORDED.format(file=file))
    handing = record.handing_over
    if record.controller not in (records.NONE, controller):
        named = f"names the controller {record.controller}"
        raise Refused(ELSEWHERE.format(file=file, named=named, controller=controller))
    if handing is not None and handing.controller != controller:
        named = f"is handing the fleet over to the controller {handing.controller}"
        raise Refused(ELSEWHERE.format(file=file, named=named, controller=controller))
    return record


async def _recorded(home: Home, controller: str) -> FleetRecord:
    import asyncio

    from ..fleet import record as records

    try:
        found = await asyncio.to_thread(records.read, home)
    except records.Refused as refused:
        raise Refused(one_line(str(refused), None)) from None
    return _owned(found, controller, records.path(home))


def _said(sentence: str, **filled: object) -> str:
    return printer.said(sentence, {"control": CONTROL, **filled})


def _still(left: Sequence[str]) -> str:
    """STILL of the machines left, STILL_ONE where one is."""
    return _said(STILL if len(left) > 1 else STILL_ONE, names=", ".join(left))


async def _judged(party: adoption.Party, controller: Controller, reach: Reach, listing: bool) -> Judged:
    from ..engine import adoption

    name = reach.name
    read = await reach.read()
    if isinstance(read, marker.NotReached):
        said = _said(NOT_READ if listing else NOT_RELISTED, name=name, why=one_line(read.why, 300))
        return Judged(name, UNREACHED, None, said, listing)
    ours = isinstance(read, marker.Fields) and read.fleet == party.fleet
    if not (ours and isinstance(read, marker.Fields) and read.controller in (marker.NONE, controller.id)):
        sentence = adoption.decide_party(party, read, adoption.Asked.PLAIN, machine=name).sentence
        return Judged(name, LEFT, read, sentence)
    seen = await controller.scanned(name)
    if isinstance(seen, Unseen):
        return Judged(name, UNREACHED, read, _said(UNSCANNED, name=name, why=one_line(seen.why, 300)))
    if not reach.held:
        deploy = Line("deploy", {"names": [name]}, host_flag="")
        return Judged(name, UNREACHED, read, _said(UNFILED, name=name, deploy=deploy))
    if not set(seen) & set(reach.held):
        shown = ", ".join(ssh_keys.fingerprint_of(blob) if (blob := _blob(each)) else "a key unread" for each in seen)
        shown = shown or "no key"
        return Judged(name, UNREACHED, read, _said(OTHER_KEY, name=name, seen=shown))
    way = HAND if read.controller == marker.NONE else CHECK
    return Judged(name, way, read, PLANNED[way].format(name=name, controller=controller.id))


def _blob(line: str) -> bytes:
    import base64
    import binascii

    try:
        return base64.b64decode(line.split(" ")[1], validate=True)
    except (IndexError, binascii.Error):
        return b""


async def planned(
    home: Home, controller: Controller, reaches: Sequence[Reach], stop: Callable[[str], str | None] | None = None
) -> Plan:
    """The plan before the yes (points 12, 13 and 16): each machine's marker read here and, where this fleet's naming
    none or controller, the controller's scan compared with the host key held; a machine unreached, showing another
    key, of another marker, or after a stop (stop's sentence for it, review 663's L3) reached no further. Refused,
    nothing asked of any machine, where the record names, or hands the fleet over to, another controller."""
    from ..engine import adoption
    from ..fleet import record as records

    record = await _recorded(home, controller.id)
    try:
        party = adoption.party_of(record)
    except adoption.Fault as fault:
        raise Refused(str(fault)) from None
    held = {each.casefold() for each in (record.handing_over.machines if record.handing_over is not None else ())}
    unnamed = record.controller == records.NONE
    judged: list[Judged] = []
    for each in reaches:
        listing = unnamed or each.name.casefold() in held
        stopped = stop(each.name) if stop is not None else None
        found = Judged(each.name, UNREACHED, None, stopped, listing) if stopped else None
        found = found or await _judged(party, controller, each, listing)
        judged.append(dataclasses.replace(found, owed=each.name.casefold() in held))
    return Plan(record.fleet, controller.id, tuple(judged))


@dataclasses.dataclass(frozen=True)
class _Outcome:
    name: str
    status: int
    said: str
    named: bool


def _file_said(found: keylines.File) -> str:
    if found.state == "refused":
        return keylines.unadded(found)
    return FILE_SAID[found.state].format(file=found.file, why=found.why)


def _rendered(name: str, fleet: str, controller: str, read: Read) -> bytes:
    if isinstance(read, marker.Fields) and read.fleet == fleet and read.adopted is not None:
        return marker.render(name, read.adopted, fleet, read.configured, controller=controller)
    return marker.render(name, datetime.datetime.now().date(), fleet, controller=controller)


async def _machine(
    home: Home,
    fleet: str,
    controller: Controller,
    reach: Reach,
    read: Read,
    expect: str,
    *,
    checking: bool = False,
    listed: bool = True,
    said: Callable[[str], None] | None = None,
) -> _Outcome:
    """One machine handed over: (a) the controller's key line by this computer (the owner's no left, taken off the
    list), (b) the controller's proof, (c) the marker compared and written by this computer (said: root's token, where
    expect is any), then, where listed, taken off the record's list; checking, (a) and (b) alone, then taken off it
    alike, so a machine leaves the list only once proved (card L99a)."""
    import asyncio

    from . import bootstrap

    name, failed, left = reach.name, EXITS["failed"], EXITS["machine_refused"]
    deploy = Line("deploy", {"names": [name]}, host_flag="")

    def told(on_list: str, here: str, **filled: object) -> str:
        return _said(on_list if listed else here, name=name, deploy=deploy, **filled)

    added = await reach.add()
    if isinstance(added, keylines.NotReached):
        return _Outcome(name, failed, told(UNKEYED, UNKEYED_HERE, why=one_line(added.why, 300)), False)
    if isinstance(added, keylines.File) and added.state != "declined":
        return _Outcome(name, failed, told(UNKEYED, UNKEYED_HERE, why=_file_said(added)), False)
    if isinstance(added, keylines.File):
        try:
            if listed:
                await asyncio.to_thread(bootstrap._off, home, controller.id, name)
        except bootstrap.Refused as refusal:
            return _Outcome(name, failed, str(refusal), False)
        return _Outcome(name, left, told(DECLINED, DECLINED_HERE, file=added.file), False)
    state = STATES[added.state]
    if keylines.commanded(added) and not checking:
        undone = await reach.undo(added)
        return _Outcome(name, failed, told(COMMANDED, COMMANDED_HERE, undone=undone), False)
    proof = await controller.proved(name)
    if not proof.proved:
        undone = KEPT if checking else await reach.undo(added)
        return _Outcome(name, failed, told(UNPROVED, UNPROVED_HERE, why=one_line(proof.why, 300), undone=undone), False)
    if checking:
        try:
            if listed:
                await asyncio.to_thread(bootstrap._off, home, controller.id, name)
        except bootstrap.Refused as refusal:
            return _Outcome(name, failed, str(refusal), True)
        checked = CHECKED.format(name=name, controller=controller.id, state=state, file=added.file)
        return _Outcome(name, EXITS["done"], checked, True)
    data = _rendered(name, fleet, controller.id, read)
    swapped = await reach.swap(data, expect, read, said)
    if isinstance(swapped, marker.Differs):
        now = await reach.read()
        if isinstance(now, marker.NotReached | marker.Unreadable):
            undone = UNREAD_NOW.format(why=one_line(getattr(now, "why", "") or getattr(now, "reason", ""), 300))
        elif isinstance(now, marker.Fields) and now.controller == controller.id:
            undone = NAMED_NOW
        else:
            undone = await reach.undo(added)
        return _Outcome(
            name, left, told(DIFFERS, DIFFERS_HERE, now=marker.described(swapped.now), undone=undone), False
        )
    if not isinstance(swapped, marker.Done):
        why = getattr(swapped, "reason", "") or getattr(swapped, "said", "") or getattr(swapped, "why", "")
        return _Outcome(name, failed, told(UNWRITTEN, UNWRITTEN_HERE, why=one_line(str(why), 300)), False)
    try:
        if listed:
            await asyncio.to_thread(bootstrap._off, home, controller.id, name)
    except bootstrap.Refused as refusal:
        return _Outcome(name, failed, str(refusal), True)
    told = HANDED.format(name=name, controller=controller.id, state=state, file=added.file)
    return _Outcome(name, EXITS["done"], told, True)


def _listed(record: FleetRecord, plan: Plan) -> tuple[str, ...]:
    """The record's list for the hand-over: what it lists, but a machine the plan left or found handed over already,
    then each the plan lists, each once in any case."""
    gone = {each.name.casefold() for each in plan.judged if not each.listed}
    held = record.handing_over.machines if record.handing_over is not None else ()
    names = [each for each in held if each.casefold() not in gone]
    for each in plan.judged:
        if each.listed and each.name.casefold() not in {name.casefold() for name in names}:
            names.append(each.name)
    return tuple(names)


def _status(statuses: Sequence[int]) -> int:
    for meaning in ("failed", "machine_refused"):
        if EXITS[meaning] in statuses:
            return EXITS[meaning]
    return EXITS["done"]


async def handed(
    home: Home,
    plan: Plan,
    key: ssh_keys.Key,
    controller: Controller,
    reaches: Sequence[Reach],
    *,
    say: Callable[[str], None],
    pool: Callable[[], Awaitable[object]] | None = None,
    lock: Lock | None = None,
    reader: str = "",
) -> Ended:
    """After the yes (points 11, 12 and 14): the record listing every machine still to hand over and the controller's
    key (its probe key's, reader, L84), then each machine handed over (or checked) under its run lock (lock, locked by
    default), then, where one names the controller or the record does, or the pool's mark was named (pool, a mixed
    fleet's, run first), the record naming it by J18's copy alone, and else a hand-over left with no list dropped. Each
    machine said as it ends; the status J6's, done only once the list is empty. Refused as planned."""
    import asyncio

    from ..engine import init
    from ..fleet import mark as marks
    from ..fleet import record as records
    from . import bootstrap

    record = await _recorded(home, plan.controller)
    by_name = {each.name: each for each in reaches}
    lock = lock or locked(reaches)
    names = _listed(record, plan)
    touched = any(each.way in (HAND, CHECK) for each in plan.judged)
    if names or touched or pool is not None or record.controller == plan.controller or record.handing_over is not None:
        try:
            line = f"{key.type} {key.data}"
            await asyncio.to_thread(bootstrap._marked, home, plan.controller, False, names, line, reader)
        except bootstrap.Refused as refusal:
            raise Refused(str(refusal)) from None
    outcomes: list[_Outcome] = []
    for judged in plan.judged:
        if judged.way in (HAND, CHECK) and judged.read is not None:
            reach, read, checking = by_name[judged.name], judged.read, judged.way == CHECK
            try:
                async with lock(judged.name):
                    found = await _machine(
                        home, plan.fleet, controller, reach, read, marker.token(read), checking=checking
                    )
            except NotLocked as refused:
                found = _Outcome(judged.name, refused.status, str(refused), False)
        else:
            failed = EXITS["failed" if judged.way == UNREACHED else "machine_refused"]
            found = _Outcome(judged.name, failed, judged.said, False)
        say(found.said)
        outcomes.append(found)
    said = [each.said for each in outcomes]
    statuses = [each.status for each in outcomes]
    if pool is not None or record.controller == plan.controller or any(each.named for each in outcomes):
        if pool is not None:
            await pool()
        whence = init.POOL_S if pool is not None else WHENCE
        try:
            said += await asyncio.to_thread(init.mark_copied, home, marks.Mark(plan.fleet, plan.controller), whence)  # noqa: TID251
        except (records.Refused, ValueError) as refusal:
            said.append(one_line(str(refusal), None))
            statuses.append(EXITS["failed"])
    else:
        try:
            await asyncio.to_thread(bootstrap._dropped, home, plan.controller)
        except bootstrap.Refused as refusal:
            said.append(str(refusal))
            statuses.append(EXITS["failed"])
    held = await asyncio.to_thread(records.read, home)
    left = held.handing_over.machines if held is not None and held.handing_over is not None else ()
    if left:
        said.append(_still(left))
        if _status(statuses) == EXITS["done"]:
            statuses.append(EXITS["failed"])
    return Ended(_status(statuses), tuple(said))


async def one(
    home: Home,
    decision: adoption.PartyDecision,
    read: Read,
    controller: Controller,
    reach: Reach,
    *,
    say: Callable[[str], None],
    lock: Lock | None = None,
) -> Ended:
    """At a client, a machine's typed name (decide_party's adopt, the controller its actor; point 8): that one machine
    handed over in this card's order, its marker written once by this computer with the decision's token (any: root's
    token said first), and taken off the record's list where it stands there. Refused before anything where the
    decision is no such adopt, or the record names another controller."""
    import asyncio

    from ..engine import adoption
    from ..fleet import record as records

    if not (decision.outcome is adoption.Outcome.ADOPT and decision.actor == controller.id):
        raise Refused(UNTYPED)
    record = await _recorded(home, controller.id)
    if record.controller != controller.id:
        raise Refused(ELSEWHERE.format(file=records.path(home), named="names no controller", controller=controller.id))
    held = record.handing_over.machines if record.handing_over is not None else ()
    listed = reach.name.casefold() in {each.casefold() for each in held}

    def seen(now: str) -> None:
        say(ROOT_SEES.format(name=reach.name, now=marker.described(now)))

    try:
        async with (lock or locked((reach,)))(reach.name):
            found = await _machine(
                home, record.fleet, controller, reach, read, decision.token, listed=listed, said=seen
            )
    except NotLocked as refused:
        found = _Outcome(reach.name, refused.status, str(refused), False)
    say(found.said)
    left = await asyncio.to_thread(records.read, home)
    still = left.handing_over.machines if left is not None and left.handing_over is not None else ()
    said = [found.said, *((_still(still),) if still else ())]
    return Ended(found.status, tuple(said))


@dataclasses.dataclass(frozen=True)
class Over:
    """One adopted machine as this computer reaches it by the person's key (target), Reach's acts: its marker read by
    J5's read and compared and written as root by L20's swap (password, the run's for sudo); the controller's key line,
    key in the product's form naming fleet and controller, added by J17's keylines-add and taken out again only where
    every line of the key stands in that form, the read job's line its proof put on person's account with it."""

    name: str
    job: Job
    target: runner.Target
    key: ssh_keys.Key
    fleet: str
    controller: str
    env: Mapping[str, str]
    password: remote.Password | None
    person: str = ""

    @property
    def held(self) -> tuple[str, ...]:
        """The host keys this computer holds under the machine's name, "<type> <base64>"; none where it holds none."""
        from ..ssh import hostkeys

        known, identity = self.target.known_hosts, self.target.identity
        if known is None or identity is None:
            return ()
        try:
            return tuple(f"{each.type} {each.body}" for each in hostkeys.kept(known, identity))
        except hostkeys.Refused:
            return ()

    async def read(self) -> marker.Read:
        return await marker.read(self.job, self.target, env=self.env, python=PYTHON)

    async def add(self) -> keylines.Added | keylines.File | keylines.NotReached:
        return await keylines.add(
            self.job,
            self.target,
            self.key,
            fleet=self.fleet,
            controller=self.controller,
            env=self.env,
            password=self.password,
            python=PYTHON,
            become_exe=SUDO,
        )

    async def undo(self, added: keylines.Added) -> str:
        env, password = self.env, self.password
        listed = await keylines.list(self.job, self.target, env=env, password=password, python=PYTHON, become_exe=SUDO)
        if isinstance(listed, keylines.NotReached):
            return NOT_UNDONE.format(why=one_line(listed.why, 300))
        unread = await self._unread(listed)
        said = await self._unkeyed(listed, added)
        person = self.person or self.target.account
        return said + (NOT_UNREAD.format(person=person, why=unread) if unread else "")

    async def _unread(self, listed: keylines.Listed) -> str:
        """The read job's lines of this fleet and controller (card L84) taken out of the person's account, through the
        target's sudo where it is another: why not, where they were not; "" where none stood or they were."""
        env, password = self.env, self.password
        person = self.person if self.person not in ("", self.target.account) else ""
        if person:
            theirs = await keylines.list(
                self.job, self.target, env=env, password=password, python=PYTHON, become_exe=SUDO, person=person
            )
            if isinstance(theirs, keylines.NotReached):
                return one_line(theirs.why, 300)
            listed = theirs
        read = keylines.read_lines(listed, self.fleet, [self.controller])
        if not read.fingerprints:
            return ""
        try:
            removed = await keylines.remove(
                self.job, self.target, name=self.name, read=read, listed=listed, env=env, password=password,
                python=PYTHON, become_exe=SUDO, person=person,
            )  # fmt: skip
        except keylines.Refused as refused:
            return one_line(str(refused), 300)
        if isinstance(removed, keylines.NotReached):
            return one_line(removed.why, 300)
        return "; ".join(each.said(self.name) for each in removed.files if each.state in ("refused", "failed"))

    async def _unkeyed(self, listed: keylines.Listed, added: keylines.Added) -> str:
        env, password = self.env, self.password
        lines = [each for each in listed.lines if each.fingerprint == self.key.fingerprint]
        if not lines:
            return UNLINED
        if not all(each.form and (each.fleet, each.controller) == (self.fleet, self.controller) for each in lines):
            return EDITED
        try:
            removed = await keylines.remove(
                self.job,
                self.target,
                [self.key],
                name=self.name,
                listed=listed,
                env=env,
                password=password,
                python=PYTHON,
                become_exe=SUDO,
                newline=added.file if added.newline else "",
            )
        except keylines.Refused as refused:
            return NOT_UNDONE.format(why=one_line(str(refused), 300))
        if isinstance(removed, keylines.NotReached):
            return NOT_UNDONE.format(why=one_line(removed.why, 300))
        unchanged = [each.said(self.name) for each in removed.files if each.state in ("refused", "failed")]
        return NOT_UNDONE.format(why="; ".join(unchanged)) if unchanged else UNDONE

    async def swap(
        self,
        data: bytes,
        expect: str,
        shown: marker.Absent | marker.Fields | marker.Unreadable,
        said: Callable[[str], None] | None = None,
    ) -> marker.Swapped:
        return await marker.swap(
            self.job,
            self.target,
            data,
            expect,
            shown=shown,
            env=self.env,
            password=self.password,
            said=said,
            python=PYTHON,
            become_exe=SUDO,
        )

    async def take(self, lost: Callable[[str], None]) -> runlock.Lease | runlock.Busy | runlock.NotReached:
        """The machine's run lock for this computer's run, its job's, never waited for (§16.10); lost called once
        where it is lost before it is given up."""
        return await runlock.take(
            self.job,
            self.target,
            fleet=self.fleet,
            run=self.job.id,
            wait=False,
            env=self.env,
            password=self.password,
            lost=lost,
            python=PYTHON,
            become_exe=SUDO,
        )
