"""control --retire at the person's computer (card L25, §16.11): where this computer's record stands (`planned`), then
in order the hand-back and the import, each VM's keys put back and proved, the controller held, its saves collected, the
record then the pool's mark, each VM's fleet key taken out by this computer, the tokens and the control VM (`retired`);
a stop anywhere is finished by a run again. The controller's acts (`Held`), the administrator's (`Admin`) and this
computer's (`Over`) are handed in; nothing here reads the terminal, and nothing reads a machine's marker."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Final, Protocol

from ..fleet import mark as marks
from ..fleet import record as records
from ..guest import keys as ssh_keys
from ..schema import printer
from ..schema.words import EXITS, Line
from ..text import one_line
from .client import state

if TYPE_CHECKING:
    from ..fleet.paths import Home

FRESH: Final = "fresh"
LISTED: Final = "listed"
CLOSING: Final = "closing"
STAGES: Final = (FRESH, LISTED, CLOSING)
FILE: Final = "retire.json"
TOKENS: Final = "tokens"
REMOVED: Final = "removed"
RETIRE: Final = Line("control", {"retire": True}, host_flag="")
UNRECORDED: Final = "error: {file} is not there: there is no fleet's record here, so no controller to retire"
HANDING: Final = (
    "error: {file} is handing the fleet over to the control VM {controller}: control run again finishes the hand-over"
    " first, and the retire after it; nothing was asked of any machine"
)
NOTHING: Final = "error: {file} names no control VM and no retire under way: there is no controller to retire"
UNKEYED: Final = (
    "error: {file} keeps no key line for the control VM {controller}, so this computer would not know which key to take"
    " out of the fleet's VMs: nothing was asked of any machine"
)
MOVED: Final = (
    "error: {file} names the control VM {found} now, where this retire retires {controller}: nothing more was changed"
)
UNPROVED: Final = (
    "error: {name}: {why}, so its fleet key stays and neither the record nor the pool's mark was changed; {retire} run"
    " again goes on from here"
)
UNREACHED: Final = (
    "{name} was not reached: {said} It stays on the retire's list and takes your keys at its next start; {retire} run"
    " again then finishes it."
)
RECORDED: Final = (
    "{file} names no control VM now, and keeps {controller} as retired, with {count} VM(s) of the fleet on its list."
)
MARK_LEFT: Final = (
    "error: the pool's mark was not rewritten ({why}): {file} says the retire is under way, so every changing run here"
    " says to run {retire} again, which rewrites it"
)
LEFT: Final = "Still to finish, on the retire's list: {names}. {retire} run again goes on from them."
DONE: Final = "The control VM {controller} is retired: this computer is the fleet's again, its every verb its own."


class Refused(Exception):
    """The retire stops, in one sentence, with the exit status said: what was written stays, and a run again goes on."""

    def __init__(self, sentence: str, status: int = EXITS["failed"]) -> None:
        super().__init__(sentence)
        self.sentence, self.status = sentence, status


@dataclasses.dataclass(frozen=True)
class Plan:
    """Where the retire stands: the fleet's and the retired controller's IDs, the public key of its key line (J13a), the
    VMs to finish (the listing's, else the record's list) and the stage: FRESH, LISTED (the record written) or CLOSING
    (the list empty, the tokens and the control VM left)."""

    fleet: str
    controller: str
    key: str
    vms: tuple[str, ...]
    stage: str


@dataclasses.dataclass(frozen=True)
class Export:
    """The fleet's export the hand-back wrote, sealed to this computer's key, and the digest of the store it holds."""

    path: Path
    digest: str


@dataclasses.dataclass(frozen=True)
class Hold:
    """The controller held, its jobs drained, read again: what it said and the digest of its store as it holds it."""

    said: str
    digest: str


@dataclasses.dataclass(frozen=True)
class Keyed:
    """What the held controller's job said of a VM at step 6, and whether it reached it (one not reached keeps its new
    sshkeys and takes the keys at its next start)."""

    said: str
    reached: bool = True


@dataclasses.dataclass(frozen=True)
class Ended:
    """How a run ended: its exit status (J6's EXITS) and what it said, in order."""

    status: int
    said: tuple[str, ...]


class Held(Protocol):
    """The controller's acts over the bridge, each Refused in its own sentence, each reading before it acts."""

    async def hold(self) -> Hold: ...

    async def synced(self) -> str: ...

    async def handed_back(self) -> Export: ...

    async def keyed(self, vm: str) -> Keyed: ...

    async def told(self) -> str: ...


class Admin(Protocol):
    """Each host's administrator's acts, each Refused in its own sentence, each reading before it acts."""

    async def unnamed(self, mark: marks.Mark) -> str: ...

    async def tokens(self) -> str: ...

    async def removed(self) -> str: ...


class Over(Protocol):
    """This computer's acts on its own folders and on the fleet's VMs (machines.proved and machines.unkeyed)."""

    async def imported(self, export: Path) -> str: ...

    async def proved(self, vms: Sequence[str]) -> tuple[tuple[str, str], ...]: ...

    async def unkeyed(
        self, vms: Sequence[str], keys: Sequence[ssh_keys.Key], done: Callable[[str], None]
    ) -> tuple[str, ...]: ...

    async def standalone(self) -> str: ...


def _file(home: Home) -> Path:
    return records.path(home)


def _kept(home: Home) -> dict[str, object]:
    """What the client's folder keeps of the retire's last steps: {} where nothing."""
    try:
        said = json.loads((state.folder(home) / FILE).read_text())
    except (OSError, ValueError):
        return {}
    return said if isinstance(said, dict) else {}


def _keep(home: Home, controller: str, step: str) -> None:
    from .. import store as atomic

    kept = _kept(home)
    held = kept if kept.get("controller") == controller else {"controller": controller}
    atomic.replace(state.folder(home) / FILE, json.dumps({**held, step: True}, indent=2) + "\n", 0o600)


def _closing(home: Home, found: records.FleetRecord) -> records.Controller | None:
    """The retired controller whose client folder this computer still holds, the last steps left; None where none."""
    for each in found.controllers:
        if each.state != records.RETIRED:
            continue
        try:
            state.read(state.folder(home), each.controller)
        except state.Unenrolled:
            continue
        return each
    return None


def planned(home: Home, listed: Callable[[], Sequence[str]]) -> Plan:
    """The retire's plan from home's record: FRESH where it names a control VM (its VMs those listed gives), LISTED
    where its retire is under way, CLOSING where a retired controller's client folder is left. Refused (exit 1) where
    there is no record, a hand-over is under way, the record keeps no key for the controller or there is none."""
    found = records.read(home)
    file = _file(home)
    if found is None:
        raise Refused(UNRECORDED.format(file=file), EXITS["refused"])
    if found.handing_over is not None:
        raise Refused(HANDING.format(file=file, controller=found.handing_over.controller), EXITS["refused"])
    keyed = {each.controller: each.key for each in found.controllers}
    if found.controller != records.NONE:
        if found.controller not in keyed:
            raise Refused(UNKEYED.format(file=file, controller=found.controller), EXITS["refused"])
        names = tuple(listed())
        return Plan(found.fleet, found.controller, keyed[found.controller], names, FRESH)
    retire = found.retiring
    if retire is not None:
        return Plan(found.fleet, retire.controller, keyed[retire.controller], retire.machines, LISTED)
    closing = _closing(home, found)
    if closing is None:
        raise Refused(NOTHING.format(file=file), EXITS["refused"])
    return Plan(found.fleet, closing.controller, closing.key, (), CLOSING)


def _recorded(home: Home, plan: Plan) -> records.FleetRecord:
    """Step 7's record: controller none, the controller kept as retired with its key line (J13a) and the VMs on the
    retire's list (J16), written once; as it is where that retire is under way. Refused where it names another."""
    found = records.read(home)
    file = _file(home)
    if found is None:
        raise Refused(UNRECORDED.format(file=file))
    retire = found.retiring
    if found.controller == records.NONE and retire is not None and retire.controller == plan.controller:
        return found
    if found.controller != plan.controller:
        raise Refused(MOVED.format(file=file, found=found.controller, controller=plan.controller))
    named = tuple(
        dataclasses.replace(each, state=records.RETIRED) if each.controller == plan.controller else each
        for each in found.controllers
    )
    listing = records.Retiring(plan.controller, plan.vms) if plan.vms else None
    changed = dataclasses.replace(found, controller=records.NONE, controllers=named, retiring=listing)
    records.write(home, changed)
    return changed


def _off(home: Home, controller: str, name: str) -> None:
    """name taken off the list of the record's retire of controller (Retiring.finished), where it stands there."""
    found = records.read(home)
    retire = found.retiring if found is not None else None
    if found is None or retire is None or retire.controller != controller:
        return
    left = retire.finished(name)
    if left != retire:
        records.write(home, dataclasses.replace(found, retiring=left))


def _left(home: Home, controller: str) -> tuple[str, ...]:
    found = records.read(home)
    retire = found.retiring if found is not None else None
    return retire.machines if retire is not None and retire.controller == controller else ()


async def _proved(over: Over, vms: Sequence[str]) -> None:
    for name, why in await over.proved(vms):
        if why:
            raise Refused(printer.said(UNPROVED, {"name": name, "why": why, "retire": RETIRE}))


async def _before(plan: Plan, held: Held, over: Over, say: Callable[[str], None]) -> None:
    """Steps 4 to 6 before the hold (X76's order), then the hold, the import again where the store changed since, the
    saves and each login proved again: no machine is written once the controller is held, and nothing of the record or
    the mark; a VM whose login is not proved stops the run before the record."""
    export = await held.handed_back()
    say(await over.imported(export.path))
    reached: list[str] = []
    for vm in plan.vms:
        keyed = await held.keyed(vm)
        if keyed.reached:
            reached.append(vm)
            say(keyed.said)
        else:
            say(printer.said(UNREACHED, {"name": vm, "said": keyed.said, "retire": RETIRE}))
    await _proved(over, reached)
    hold = await held.hold()
    say(hold.said)
    if hold.digest != export.digest:
        say(await over.imported((await held.handed_back()).path))
    say(await held.synced())
    await _proved(over, reached)


async def retired(home: Home, plan: Plan, held: Held, admin: Admin, over: Over, *, say: Callable[[str], None]) -> Ended:
    """The retire from plan's stage (§16.11): FRESH runs steps 2 to 6 (_before), the record, the mark, its copy (J18)
    and the controller told; LISTED from the mark; then step 8 for each VM on the list, and only once it is empty the
    tokens (9) and the control VM (10). Ended, its status J6's: 0 once all ran, 2 where a VM is left or a step was
    Refused, which says it, what was written staying."""
    import asyncio

    from ..engine import init

    said: list[str] = []

    def told(line: str) -> None:
        said.append(line)
        say(line)

    file = _file(home)
    try:
        if plan.stage == FRESH:
            await _before(plan, held, over, told)
            await asyncio.to_thread(_recorded, home, plan)
            told(RECORDED.format(file=file, controller=plan.controller, count=len(plan.vms)))
        if plan.stage in (FRESH, LISTED):
            try:
                told(await admin.unnamed(marks.Mark(plan.fleet, plan.controller)))
            except Refused as refused:
                why = one_line(refused.sentence, 300).removeprefix("error: ")
                raise Refused(printer.said(MARK_LEFT, {"why": why, "file": file, "retire": RETIRE})) from None
            said.extend(await asyncio.to_thread(init.mark_copied, home, marks.Mark(plan.fleet, marks.NONE), "retire's"))
            told(await held.told())
            key = ssh_keys.parsed(plan.key)
            if key is None:
                raise Refused(UNKEYED.format(file=file, controller=plan.controller))

            def done(name: str) -> None:
                _off(home, plan.controller, name)

            left = await asyncio.to_thread(_left, home, plan.controller)
            for line in await over.unkeyed(left, (key,), done):
                told(line)
            left = await asyncio.to_thread(_left, home, plan.controller)
            if left:
                told(printer.said(LEFT, {"names": ", ".join(left), "retire": RETIRE}))
                return Ended(EXITS["failed"], tuple(said))
        kept = await asyncio.to_thread(_kept, home)
        if kept.get("controller") != plan.controller or not kept.get(TOKENS):
            told(await admin.tokens())
            await asyncio.to_thread(_keep, home, plan.controller, TOKENS)
        if not kept.get(REMOVED) or kept.get("controller") != plan.controller:
            told(await admin.removed())
            await asyncio.to_thread(_keep, home, plan.controller, REMOVED)
        told(await over.standalone())
    except Refused as refused:
        said.append(refused.sentence)
        return Ended(refused.status, tuple(said))
    told(DONE.format(controller=plan.controller))
    return Ended(EXITS["done"], tuple(said))
