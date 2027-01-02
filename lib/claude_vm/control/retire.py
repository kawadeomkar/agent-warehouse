"""control --retire at the person's computer (card L25, §16.12): where this computer's record stands (`planned`), then
in order the hand-back and the import, each VM's keys put back and proved, the controller held, its saves collected, the
record then the pool's mark, each VM's fleet key taken out, the tokens and the control VM (`retired`), a stop finished
by a run again, adopted machines on the one list (card L25e); before the record, the retire given up (`given_up`, L74).
The controller's (`Held`), the administrator's (`Admin`) and this computer's acts (`Over`) are handed in."""

from __future__ import annotations

import dataclasses
import functools
import json
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Final, Protocol

from ..fleet import mark as marks
from ..fleet import mode
from ..fleet import record as records
from ..guest import keys as ssh_keys
from ..schema import printer
from ..schema.words import EXITS, PLACEHOLDER, Line
from ..text import one_line
from .client import state

if TYPE_CHECKING:
    from ..fleet.paths import Home
    from ..secret import Secret

FRESH: Final = "fresh"
LISTED: Final = "listed"
CLOSING: Final = "closing"
STAGES: Final = (FRESH, LISTED, CLOSING)
FILE: Final = "retire.json"
BEHIND: Final = "behind"
TOKENS: Final = "tokens"
REMOVED: Final = "removed"
MARKED: Final = "marked"
TOLD: Final = "told"
EXPORTED: Final = "exported"
REKEY: Final = "rekey"
KEYED: Final = "keyed"
HELD: Final = "held"
PROVED: Final = "proved"
GONE_: Final = "gone"
UNREACHED_: Final = "unreached"
ADOPTED: Final = "machines"
JOINED: Final = mode.JOINED
MINE: Final = mode.MINE
PASSED: Final = "passed"
WORD: Final = "untold"
RETIRE: Final = mode.RETIRE
REKEY_LINE: Final = Line("control", {"word": "rekey"}, host_flag="")
GIVE_UP_LINE: Final = Line("control", {"retire": True, "give_up": True}, host_flag="")
LIFT_LINE: Final = Line("control", {"lift": PLACEHOLDER}, host_flag="")
UNRECORDED: Final = "error: {file} is not there: there is no fleet's record here, so no controller to retire"
HANDING: Final = (
    "error: {file} is handing the fleet over to the controller {controller}: control run again finishes the hand-over"
    " first, and the retire after it; nothing was asked of any machine"
)
NOTHING: Final = "error: {file} names no controller and no retire under way: there is no controller to retire"
UNKEYED: Final = (
    "error: {file} keeps no key line for the controller {controller}, so this computer would not know which key to take"
    " out of the fleet's VMs: nothing was asked of any machine"
)
KEYLESS: Final = (
    "error: neither the fleet's settings.yml nor the controller lists a key of yours in vm_ssh_public_keys (unset, it"
    " is this computer's ~/.ssh/id_ed25519.pub, which the controller cannot read), so the controller has none to put"
    " on the VMs in place of the fleet key: {line} lists yours, through its approval; nothing was asked of any machine"
)
KEYLESS_UNREAD: Final = (
    "error: the fleet's settings.yml lists no key of yours in vm_ssh_public_keys, and the controller's own was not read"
    " ({why}), so no key of yours is known to put on the VMs in place of the fleet key: where the controller is dead,"
    " {take_over} with the last export {sync} collected takes the fleet back instead; nothing was asked of any machine"
)
MOVED: Final = (
    "error: {file} names the controller {found} now, where this retire retires {controller}: nothing more was changed"
)
UNPROVED: Final = (
    "error: {name}: {why}, so its fleet key stays and neither the record nor the pool's mark was changed; {retire} run"
    " again goes on from here"
)
UNREACHED: Final = (
    "{name} was not reached: {said} It stays on the retire's list, and no aw run starts it: start it in Proxmox itself,"
    " and {retire} run again then finishes it."
)
OFF: Final = (
    "{name} was not reached ({why}): it goes on the retire's list unchanged, open to the controller until a run"
    " finishes it, and {retire} run again finishes it."
)
RECORDED: Final = (
    "{file} names no controller now, and keeps {controller} as retired, with {vms} VM(s) and {machines} adopted"
    " machine(s) of the fleet on its list."
)
MARK_LEFT: Final = (
    "error: the pool's mark was not rewritten ({why}): it still names the controller {controller}, which {file} keeps"
    " as retired, so every changing run here is refused until {retire} run again rewrites it"
)
UNTOLD: Final = (
    "The controller {controller} was not told it is retired ({why}): nothing waits on it, and {retire} run again tells"
    " it."
)
UNTOLD_REMOVED: Final = (
    "The controller {controller} was not told it is retired ({why}): nothing waits on it, and it is removed next, so"
    " nothing needs to tell it."
)
UNTOLD_OWED: Final = (
    "The controller {controller} was not told it is retired ({why}), and the retire deletes nothing of it, so it waits"
    " on the tell: {retire} run again tells it, or, once no machine is left on its list, takes your word that the"
    " controller is gone or stopped for good, its ID typed, and goes on with it untold."
)
UNTOLD_ASKED: Final = (
    "Type the controller's ID, {controller}, as your word that it is gone or stopped for good, and the retire goes on"
    " with it untold (anything else stops here)"
)
UNTOLD_TAKEN: Final = (
    "Taken as your word that the controller {controller} is gone or stopped for good: it stays untold."
)
UNTOLD_TAKEN_OVER: Final = (
    "The controller {controller} was not told it is retired ({why}): you typed its ID at the take-over as your word"
    " that it is dead or stopped for good, so it stays untold."
)
UNTOLD_KEPT: Final = (
    "The controller {controller} is still to be told: what was typed is not its ID, and {retire} run again tells it, or"
    " asks for your word again."
)
APPEARED: Final = (
    "error: {names} appeared in the fleet's pools while the controller drained its jobs, so they hold no key of yours:"
    " neither the record nor the pool's mark was changed; {retire} run again lists them, has the held controller put"
    " your keys on them as the retire's own job and proves your login to each before the record"
)
UNSETTLED: Final = (
    "error: the controller {controller}'s store changed again under the retire each of the {times} times its hand-back"
    " was taken back while it was held, so nothing is proved on a store that keeps moving: neither the record nor the"
    " pool's mark was changed; {retire} run again goes on from the hold, once no other device's work changes the store"
)
AGAIN_MOST: Final = 3
UNWRITTEN: Final = "error: {file} or the retire's own file was not written ({why}): {retire} run again goes on"
GONE: Final = "{name} is no VM of the fleet's pools now, so the retire leaves it out."
EARLIER: Final = (
    "error: {file} still lists {names} for the retire of the controller {earlier}: {retire} finishes that retire first,"
    " once the record names no controller; nothing was asked of any machine"
)
LEFT: Final = "Still to finish, on the retire's list: {names}. {retire} run again goes on from them."
DONE: Final = "The controller {controller} is retired: this computer is the fleet's again, its every verb its own."
GIVEN_UP: Final = (
    "The retire of the controller {controller} is given up, and nothing of its store was released: its hold is lifted,"
    " and it starts jobs again."
)
GIVEN_UP_OWED: Final = (
    "The retire of the controller {controller} is given up, but its hand-back released every secret of its store to"
    " this computer: the controller stays held, starting no job but its export and taking no secret, until {rekey}"
    " re-keys its store at a person's approval."
)
REKEY_OWED: Final = (
    "error: the controller {controller} is held for the re-key a retire's hand-back owes ({why}), which refuses the"
    " retire: nothing of the record or the pool's mark was changed, and {retire} run again is refused the same until"
    " that hold is lifted: {rekey} re-keys the store at a person's approval at the computer the re-key is held for,"
    " or, where that computer was revoked, at another of the fleet's, followed there by {lift}; and for a controller"
    " rebuilt after the release, re-keyed already, {give_up} at that computer lifts it"
)
PAST: Final = (
    "error: {file} names no controller now: the retire of {controller} is past its record, so it is finished, not given"
    " up; {retire} run again goes on"
)


class Refused(Exception):
    """The retire stops, in one sentence, with the exit status said: what was written stays, and a run again goes on."""

    def __init__(self, sentence: str, status: int = EXITS["failed"]) -> None:
        super().__init__(sentence)
        self.sentence, self.status = sentence, status


@dataclasses.dataclass(frozen=True)
class Plan:
    """Where the retire stands: the fleet's and the retired controller's IDs, the public key of its key line (J13a), the
    VMs to finish (the listing's, else the record's whole list), the stage: FRESH, LISTED (the record written) or
    CLOSING (the list empty, the tokens and the control VM left), and at FRESH the adopted machines to finish and those
    the plan left (passed), read after the record."""

    fleet: str
    controller: str
    key: str
    vms: tuple[str, ...]
    stage: str
    machines: tuple[str, ...] = ()
    passed: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class Imported:
    """What the import of the hand-back said, the digest of what it opened (its store's document and the VMs' host
    keys, keys/store.py's handed; ruling 694): the one the hold's is compared with; and the controller's machines.yml it
    carries, "" where none (review 729's M2)."""

    said: str
    digest: str
    machines: str = ""


@dataclasses.dataclass(frozen=True)
class Joined:
    """The machines only the imported export's machines.yml lists, judged after the import (review 729's M2): what is
    said of them, those on the retire's list and those the plan left."""

    said: tuple[str, ...] = ()
    listed: tuple[str, ...] = ()
    passed: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class Rekeyed:
    """The store re-keyed at a person's approval (§16.12's rule 5): what was said, and whether the retire was then
    given up at the controller."""

    said: str
    given_up: bool


@dataclasses.dataclass(frozen=True)
class Hold:
    """The controller held, its jobs drained, read again: what it said, the digest of its store as it holds it, and
    that of its machines.yml (export.listed_digest), None where its answer gives none (review 746's L5)."""

    said: str
    digest: str
    listed: str | None = None


@dataclasses.dataclass(frozen=True)
class Keyed:
    """What the held controller's job said of a VM at step 6, and whether it reached it (one not reached keeps its new
    sshkeys and takes the keys at its next start)."""

    said: str
    reached: bool = True


@dataclasses.dataclass(frozen=True)
class Proof:
    """This computer's login to a VM or machine proved (why ""), not proved (why said), the VM gone from the pools
    (gone), or the machine not reached (unreached, why said: card L25e)."""

    name: str
    why: str = ""
    gone: bool = False
    unreached: bool = False


@dataclasses.dataclass(frozen=True)
class Ended:
    """How a run ended: its exit status (J6's EXITS) and what it said, in order."""

    status: int
    said: tuple[str, ...]


class Held(Protocol):
    """The controller's acts over the bridge, each Refused in its own sentence, each reading before it acts."""

    async def hold(self) -> Hold: ...

    async def still(self) -> None:
        """Nothing where this computer still holds the controller; else Refused, the hold lifted (hold.py's still)."""
        ...

    async def synced(self) -> str: ...

    async def handed_back(self) -> Path:
        """The hand-back asked, approved and collected, never opened: its file, sealed to this computer's key."""
        ...

    async def keyed(self, vm: str) -> Keyed: ...

    async def told(self) -> str: ...

    async def given_up(self, rekey: bool) -> bool:
        """The retire given up at the controller, rekey this computer's word that its hand-back was asked: whether the
        controller is held for the re-key (retiring.GIVEN_UP)."""
        ...


class Rekeying(Protocol):
    async def rekeyed(self, secret: Secret) -> Rekeyed:
        """The controller's store re-keyed with the passphrase, secret, then the retire given up; Refused where it was
        not re-keyed."""
        ...


class Admin(Protocol):
    """Each host's administrator's acts, each Refused in its own sentence, each reading before it acts."""

    async def unnamed(self, mark: marks.Mark) -> tuple[str, marks.Mark]: ...

    async def tokens(self) -> str: ...

    async def removed(self) -> str: ...


class Over(Protocol):
    """This computer's acts on its own folders and on the fleet's VMs and machines (machines.py's and
    retire_machines.py's; at the command line retire_run.py's Here): each refusal a Refused, machines.Refused never
    escaping (review 665's M3); refused, the machines step 8 left for a marker another party wrote."""

    async def imported(self, export: Path) -> Imported: ...

    async def proved(self, vms: Sequence[str]) -> tuple[Proof, ...]: ...

    async def listed(self) -> tuple[str, ...]: ...

    async def joined(self, *, held: bool = False) -> Joined: ...

    async def unkeyed(
        self, vms: Sequence[str], keys: Sequence[ssh_keys.Key], done: Callable[[str], None]
    ) -> tuple[str, ...]: ...

    async def standalone(self) -> str: ...

    def refused(self) -> tuple[str, ...]: ...


def _file(home: Home) -> Path:
    return records.path(home)


def _kept(home: Home, controller: str) -> dict[str, object]:
    """What the client's folder keeps of controller's retire, each step done: {} where nothing, or another's."""
    try:
        said = json.loads((state.folder(home) / FILE).read_text())
    except (OSError, ValueError):
        return {}
    return said if isinstance(said, dict) and said.get("controller") == controller else {}


def untold(home: Home) -> bool:
    """Whether retire.json keeps the person's word that its controller is gone, untold (WORD, card L95's M1)."""
    try:
        said = json.loads((state.folder(home) / FILE).read_text())
    except (OSError, ValueError):
        return False
    return isinstance(said, dict) and said.get(WORD) is True


def _keep(home: Home, controller: str, **done: object) -> None:
    from .. import store as atomic

    kept = {**_kept(home, controller), "controller": controller, **done}
    atomic.replace(state.folder(home) / FILE, json.dumps(kept, indent=2) + "\n", 0o600)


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


def planned(
    home: Home,
    listed: Callable[[], Sequence[str]],
    *,
    environ: Mapping[str, str] | None = None,
    held: Callable[[str], Mapping[str, object] | str] | None = None,
) -> Plan:
    """The retire's plan from home's record: FRESH where it names a control VM (its VMs those listed gives), LISTED
    where its retire is under way, CLOSING where a retired controller's client folder is left. Refused (exit 1) where
    there is no record, a hand-over to a controller it does not name (card L99a) or an earlier retire's list is under
    way, no key is kept for it, a fresh one's keys are not listed (_listed_keys, held the controller's settings or why
    they are not read), or there is none."""
    found = records.read(home)
    file = _file(home)
    if found is None:
        raise Refused(UNRECORDED.format(file=file), EXITS["refused"])
    if found.handing_over is not None and found.handing_over.controller != found.controller:
        raise Refused(HANDING.format(file=file, controller=found.handing_over.controller), EXITS["refused"])
    keyed = {each.controller: each.key for each in found.controllers}
    if found.controller != records.NONE:
        earlier = found.retiring
        if earlier is not None:
            names = ", ".join(earlier.machines)
            filled = {"file": file, "names": names, "earlier": earlier.controller, "retire": RETIRE}
            raise Refused(printer.said(EARLIER, filled), EXITS["refused"])
        if found.controller not in keyed:
            raise Refused(UNKEYED.format(file=file, controller=found.controller), EXITS["refused"])
        theirs = functools.partial(held, found.controller) if held else None
        _listed_keys(home, keyed[found.controller], environ, theirs)
        names = tuple(listed())
        return Plan(found.fleet, found.controller, keyed[found.controller], names, FRESH)
    retire = found.retiring
    if retire is not None:
        return Plan(found.fleet, retire.controller, keyed[retire.controller], retire.machines, LISTED)
    closing = _closing(home, found)
    if closing is None:
        raise Refused(NOTHING.format(file=file), EXITS["refused"])
    return Plan(found.fleet, closing.controller, closing.key, (), CLOSING)


def _listed_keys(
    home: Home, fleet_key: str, environ: Mapping[str, str] | None, held: Callable[[], Mapping[str, object] | str] | None
) -> None:
    """Nothing for a fleet with no Proxmox host, which has no VM to key; else refused, KEYLESS, where neither the
    fleet's settings.yml (left at its default, as importing.key_said reads it) nor the controller's settings held gives
    lists a person's key but fleet_key's line (keyed.persons; review 697 M1); KEYLESS_UNREAD where held says why it
    read none."""
    from ..fleet import hosts, overrides
    from ..schema.words import PLACEHOLDER
    from .job import keyed

    try:
        if not hosts.Layout(home, environ).folders():
            return
        found = overrides.resolve(home, None, environ=environ)["vm_ssh_public_keys"]
    except (overrides.Refused, hosts.Refused) as refused:
        raise Refused(f"error: {one_line(str(refused), 300)}", EXITS["refused"]) from None
    key = ssh_keys.parsed(fleet_key)
    if key is not None and found.layer != overrides.DEFAULT and keyed.persons({keyed.KEYS: found}, key):
        return
    theirs = held() if held is not None and key is not None else {}
    if isinstance(theirs, str):
        lines = {"take_over": Line("init", {"import_": PLACEHOLDER, "take_over": True}, host_flag="")}
        lines["sync"] = Line("control", {"word": "sync"}, host_flag="")
        raise Refused(printer.said(KEYLESS_UNREAD, {**lines, "why": theirs}), EXITS["refused"])
    if key is not None and keyed.persons(theirs, key):
        return
    line = Line("settings", {"name": "vm_ssh_public_keys", "value": PLACEHOLDER}, host_flag="")
    raise Refused(printer.said(KEYLESS, {"line": line}), EXITS["refused"])


def _recorded(home: Home, plan: Plan) -> records.FleetRecord:
    """Step 7's record: controller none, the controller kept as retired with its key line (J13a), the VMs and
    machines on the retire's list (J16), the machines kept in retire.json too (ADOPTED) beside those the plan left
    (PASSED, review 737's M1), and no hand-over list left to it (card L99a), written once; as it is where that retire is
    under way. Refused where it names another."""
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
    names = (*plan.vms, *plan.machines)
    if plan.machines or plan.passed:
        _keep(home, plan.controller, **{ADOPTED: list(plan.machines), PASSED: list(plan.passed)})
    listing = records.Retiring(plan.controller, names) if names else None
    changed = dataclasses.replace(
        found, controller=records.NONE, controllers=named, retiring=listing, handing_over=None
    )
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


async def _proved(over: Over, vms: Sequence[str], say: Callable[[str], None]) -> tuple[str, ...]:
    """vms each proved (Over.proved), a VM gone from the pools said and left out, a machine not reached said and kept:
    those left; Refused, UNPROVED, at the first not proved."""
    kept: list[str] = []
    for proof in await over.proved(vms):
        if proof.gone:
            say(GONE.format(name=proof.name))
        elif proof.unreached:
            say(printer.said(OFF, {"name": proof.name, "why": proof.why, "retire": RETIRE}))
            kept.append(proof.name)
        elif proof.why:
            raise Refused(printer.said(UNPROVED, {"name": proof.name, "why": proof.why, "retire": RETIRE}))
        else:
            kept.append(proof.name)
    return tuple(kept)


async def _imported(home: Home, plan: Plan, held: Held, over: Over, say: Callable[[str], None]) -> None:
    """The hand-back asked and imported, the re-key its release owes kept before it is asked (§16.12's rule 5), with
    any take-over's word voided, since the controller answers (review 744's M1); the digest of what the import opened
    kept once imported (ruling 694)."""
    import asyncio

    from ..engine.rekey import TAKING

    await asyncio.to_thread(_keep, home, plan.controller, **{REKEY: True, TAKING: False})
    imported = await over.imported(await held.handed_back())
    say(imported.said)
    await asyncio.to_thread(_keep, home, plan.controller, **{EXPORTED: imported.digest, JOINED: imported.machines})


async def _keyed(
    home: Home, plan: Plan, held: Held, over: Over, done: dict[str, str], say: Callable[[str], None]
) -> None:
    """Step 6 for each VM of plan that done does not hold yet: its keys put back by the controller's job, then this
    computer's login proved; each kept in done (PROVED, UNREACHED_, or GONE_ where no VM of the pools is it now)."""
    import asyncio

    for vm in plan.vms:
        if vm in done:
            continue
        keyed = await held.keyed(vm)
        if keyed.reached:
            say(keyed.said)
            done[vm] = PROVED if await _proved(over, (vm,), say) else GONE_
        else:
            say(printer.said(UNREACHED, {"name": vm, "said": keyed.said, "retire": RETIRE}))
            done[vm] = UNREACHED_
        await asyncio.to_thread(_keep, home, plan.controller, **{KEYED: done})


async def _before(home: Home, plan: Plan, held: Held, over: Over, say: Callable[[str], None]) -> Plan:
    """Steps 4 to 6 before the hold (X76's order; nothing sent before the first export, review 748's H2, its machines
    judged right after it: review 746's M1), none again once held; then the hold, and while the hand-back it names
    changed (_changed) the import and the hold again, which drains a job a lift let in (AGAIN_MOST at most); the saves,
    step 6 for a VM a drained job made, the VMs and machines proved again and the export's judged again (Over.joined):
    the plan the record takes, every VM of it keyed. Refused where a login is not proved or a VM appeared."""
    import asyncio

    kept = await asyncio.to_thread(_kept, home, plan.controller)
    found = kept.get(KEYED)
    done: dict[str, str] = {**found} if isinstance(found, dict) else {}
    if not kept.get(HELD):
        if EXPORTED not in kept:
            await _imported(home, plan, held, over, say)
        await over.joined()
        await _keyed(home, plan, held, over, done, say)
        if plan.machines:
            await _proved(over, plan.machines, lambda _: None)
    hold = await held.hold()
    say(hold.said)
    await asyncio.to_thread(_keep, home, plan.controller, **{HELD: True})
    again = 0
    while _changed(hold, await asyncio.to_thread(_kept, home, plan.controller)):
        if again == AGAIN_MOST:
            raise Refused(printer.said(UNSETTLED, {"controller": plan.controller, "times": again, "retire": RETIRE}))
        again += 1
        await _imported(home, plan, held, over, say)
        hold = await held.hold()
        say(hold.said)
    say(await held.synced())
    await _keyed(home, plan, held, over, done, say)
    await _unappeared(plan, over)
    joined = await over.joined(held=True)
    for line in joined.said:
        say(line)
    plan = dataclasses.replace(plan, machines=(*plan.machines, *joined.listed), passed=(*plan.passed, *joined.passed))
    proved = set(await _proved(over, [vm for vm in plan.vms if done.get(vm) == PROVED], say))
    kept_vms = [vm for vm in plan.vms if vm in proved or done.get(vm) == UNREACHED_]
    machines = await _proved(over, plan.machines, say) if plan.machines else ()
    return dataclasses.replace(plan, vms=tuple(kept_vms), machines=machines)


def _changed(hold: Hold, kept: Mapping[str, object]) -> bool:
    """Whether the hand-back hold names is not the one imported: its store's digest, or its machines.yml's where the
    hold gives one (review 746's L5); an empty machines.yml and none are one, as the import reads both as ""."""
    import hashlib

    text = kept.get(JOINED)
    listed = hashlib.sha256(text.encode()).hexdigest() if isinstance(text, str) and text else ""
    empty = {"", hashlib.sha256(b"").hexdigest()}
    same = hold.listed is None or hold.listed == listed or (not listed and hold.listed in empty)
    return hold.digest != kept.get(EXPORTED) or not same


async def _unappeared(plan: Plan, over: Over) -> None:
    planned_ = {name.casefold() for name in plan.vms}
    appeared = [name for name in await over.listed() if name.casefold() not in planned_]
    if appeared:
        raise Refused(printer.said(APPEARED, {"names": ", ".join(appeared), "retire": RETIRE}))


async def given_up(home: Home, held: Held, *, say: Callable[[str], None]) -> Ended:
    """The retire under way given up before its record (§16.12's rule 5): the controller told, with this computer's
    word from retire.json that a hand-back was asked, and held for the re-key where one is owed; then retire.json
    taken out, the retire to begin afresh. Ended, exit 0, or 1 where the record no longer names the controller (PAST)
    or none is to retire, 2 where the controller did not answer."""
    import asyncio

    try:
        controller = await asyncio.to_thread(_giving_up, home)
        kept = await asyncio.to_thread(_kept, home, controller)
        owed = await held.given_up(kept.get(REKEY) is True)
        await asyncio.to_thread((state.folder(home) / FILE).unlink, missing_ok=True)
    except Refused as refused:
        return Ended(refused.status, (refused.sentence,))
    except OSError as error:
        why = one_line(error.strerror or str(error), 300)
        return Ended(EXITS["failed"], (printer.said(UNWRITTEN, {"file": _file(home), "why": why, "retire": RETIRE}),))
    line = printer.said(GIVEN_UP_OWED if owed else GIVEN_UP, {"controller": controller, "rekey": REKEY_LINE})
    say(line)
    return Ended(EXITS["done"], (line,))


def _giving_up(home: Home) -> str:
    """The control VM home's record names, whose retire is given up; Refused (exit 1) where there is no record, or it
    names none (PAST where its retire is past the record, as planned says where nothing is to retire)."""
    found = records.read(home)
    file = _file(home)
    if found is None:
        raise Refused(UNRECORDED.format(file=file), EXITS["refused"])
    if found.controller != records.NONE:
        return found.controller
    gone = found.retiring or _closing(home, found)
    if gone is None:
        raise Refused(NOTHING.format(file=file), EXITS["refused"])
    raise Refused(printer.said(PAST, {"file": file, "controller": gone.controller, "retire": RETIRE}), EXITS["refused"])


async def rekeyed(home: Home, held: Rekeying, secret: Secret, *, say: Callable[[str], None]) -> Ended:
    """The controller's store re-keyed (§16.12's rule 5), then its retire given up: retire.json taken out where it
    was, its word that a re-key is owed set false where another's retire holds, the re-key made. Ended, exit 0 once
    re-keyed, 1 where the record names no controller, else the refusal's."""
    import asyncio

    try:
        controller = await asyncio.to_thread(_giving_up, home)
        done = await held.rekeyed(secret)
        file = state.folder(home) / FILE
        if done.given_up:
            await asyncio.to_thread(file.unlink, missing_ok=True)
        elif await asyncio.to_thread(file.exists):
            await asyncio.to_thread(functools.partial(_keep, home, controller, **{REKEY: False}))
    except Refused as refused:
        return Ended(refused.status, (refused.sentence,))
    except OSError as error:
        why = one_line(error.strerror or str(error), 300)
        return Ended(EXITS["failed"], (printer.said(UNWRITTEN, {"file": _file(home), "why": why, "retire": RETIRE}),))
    say(done.said)
    return Ended(EXITS["done"], (done.said,))


def behind(home: Home, controller: str) -> tuple[str, ...]:
    """The hosts a take-over of controller left behind, as retire.json keeps them (BEHIND, card L25d): no run of the
    retire's or the take-over's asks anything of them."""
    left = _kept(home, controller).get(BEHIND, [])
    return tuple(each for each in left if isinstance(each, str)) if isinstance(left, list) else ()


async def unmarked(
    home: Home, plan: Plan, admin: Admin, told: Callable[[str], None], again: Line = RETIRE
) -> list[str]:
    """Step 7's mark: every pool's mark rewritten to name no control VM (Admin.unnamed), what it says told, then the
    mark written copied into the record (J18's mark_copied) and kept as done (MARKED): the copy's lines. Refused,
    MARK_LEFT naming again (the take-over's line, card L25d), where the mark was not rewritten."""
    import asyncio

    from ..engine import init

    try:
        line, written = await admin.unnamed(marks.Mark(plan.fleet, plan.controller))
    except Refused as refused:
        why = one_line(refused.sentence, 300).removeprefix("error: ")
        filled = {"why": why, "file": _file(home), "controller": plan.controller, "retire": again}
        raise Refused(printer.said(MARK_LEFT, filled)) from None
    told(line)
    copied = await asyncio.to_thread(init.mark_copied, home, written, "retire's")  # noqa: TID251
    await asyncio.to_thread(_keep, home, plan.controller, **{MARKED: True})
    return copied


async def _taken(
    home: Home, controller: str, word: Callable[[str], Awaitable[str]] | None, told: Callable[[str], None]
) -> bool:
    """The person's word that the untold controller is gone or stopped for good, its ID typed (UNTOLD_ASKED, as the
    take-over's X76), kept in retire.json (WORD) and said: whether it was given."""
    import asyncio

    if word is None:
        return False
    if str(await word(UNTOLD_ASKED.format(controller=controller))).strip() != controller:
        told(printer.said(UNTOLD_KEPT, {"controller": controller, "retire": RETIRE}))
        return False
    await asyncio.to_thread(_keep, home, controller, **{WORD: True})
    told(UNTOLD_TAKEN.format(controller=controller))
    return True


async def retired(
    home: Home,
    plan: Plan,
    held: Held,
    admin: Admin,
    over: Over,
    *,
    say: Callable[[str], None],
    removes: bool = True,
    word: Callable[[str], Awaitable[str]] | None = None,
) -> Ended:
    """The retire from plan's stage (§16.12): FRESH runs steps 2 to 6 (_before) and the record; then the mark and its
    copy (J18) unless kept, or run again the VMs listed; step 8 on the list and the plan's left (PASSED), the tell
    (failed: settled by a take-over's typed ID, TAKING; else owed where removes is false, until word gives it, _taken),
    the tokens (9), the controller's end (10) and standalone. Ended, J6's status: 0 once all ran, 3 where only machines
    another party's marker holds are left (Over.refused), 2 where a VM or machine is left, the tell owed, or refused."""
    import asyncio

    from ..engine.rekey import TAKING

    said: list[str] = []

    def told(line: str) -> None:
        said.append(line)
        say(line)

    file = _file(home)
    try:
        fresh = plan.stage == FRESH
        if fresh:
            plan = await _before(home, plan, held, over, told)
            await held.still()
            await asyncio.to_thread(_recorded, home, plan)
            counted = {"vms": len(plan.vms), "machines": len(plan.machines)}
            told(RECORDED.format(file=file, controller=plan.controller, **counted))
        kept = await asyncio.to_thread(_kept, home, plan.controller)
        if not kept.get(MARKED):
            await (held.still() if fresh else _unappeared(plan, over))
            said.extend(await unmarked(home, plan, admin, told))
        key = ssh_keys.parsed(plan.key)
        if key is None:
            raise Refused(UNKEYED.format(file=file, controller=plan.controller))

        def done(name: str) -> None:
            _off(home, plan.controller, name)

        left = await asyncio.to_thread(_left, home, plan.controller)
        if left or kept.get(PASSED):
            for line in await over.unkeyed(left, (key,), done):
                told(line)
        left = await asyncio.to_thread(_left, home, plan.controller)
        owed = False
        if not kept.get(TOLD) and not kept.get(WORD):
            try:
                told(await held.told())
                await asyncio.to_thread(_keep, home, plan.controller, **{TOLD: True})
            except Refused as refused:
                why = one_line(refused.sentence, 300).removeprefix("error: ").rstrip(".")
                filled = {"controller": plan.controller, "why": why, "retire": RETIRE}
                if kept.get(TAKING) is True:
                    told(UNTOLD_TAKEN_OVER.format(**filled))
                    await asyncio.to_thread(_keep, home, plan.controller, **{WORD: True})
                elif removes:
                    told(printer.said(UNTOLD, filled) if left else UNTOLD_REMOVED.format(**filled))
                else:
                    told(printer.said(UNTOLD_OWED, filled))
                    owed = bool(left) or not await _taken(home, plan.controller, word, told)
        if left:
            told(printer.said(LEFT, {"names": ", ".join(left), "retire": RETIRE}))
            whole = set(map(str.casefold, left)) <= set(map(str.casefold, over.refused()))
            return Ended(EXITS["machine_refused" if whole else "failed"], tuple(said))
        if owed:
            return Ended(EXITS["failed"], tuple(said))
        if not kept.get(TOKENS):
            told(await admin.tokens())
            await asyncio.to_thread(_keep, home, plan.controller, **{TOKENS: True})
        if not kept.get(REMOVED):
            told(await admin.removed())
            await asyncio.to_thread(_keep, home, plan.controller, **{REMOVED: True})
        told(await over.standalone())
    except Refused as refused:
        told(refused.sentence)
        return Ended(refused.status, tuple(said))
    except (ValueError, OSError) as error:
        why = one_line(str(error) if isinstance(error, ValueError) else error.strerror or str(error), 300)
        told(printer.said(UNWRITTEN, {"file": file, "why": why.removeprefix("error: "), "retire": RETIRE}))
        return Ended(EXITS["failed"], tuple(said))
    told(DONE.format(controller=plan.controller))
    return Ended(EXITS["done"], tuple(said))
