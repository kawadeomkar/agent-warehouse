"""The adopted machines' share of control --retire and of a take-over (cards L25e, L98, §16.11): each one machines.yml
or the export's copy lists judged by its marker before the yes (`judged`), the person's login proved before the record
(`proved`), and after it, one by one, its marker rewritten to none, the retired controller's lines out of every file
sshd reads, its sessions ended (the owner's, and the automation account's where it is there: card L96) and all read
back (`finished`), each through the owner's account and its sudo (`Reached`, `reached`)."""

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
from .retire import RETIRE, Proof, Refused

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
        "{name}: its marker names the controller {controller}: after the record, its marker is rewritten to none, the"
        " controller's key lines go from every file sshd reads, the sessions of each key taken out end (on your"
        " account, through its sudo, and on the automation account {account} where the machine has that account), and"
        " all is read back."
    ),
    UNREACHED: (
        "{name}: it cannot be reached now from this computer ({why}): it goes on the retire's list unchanged, open to"
        " the controller {controller} until a run finishes it, and {retire} run again finishes it."
    ),
    LEFT: (
        "{name}: its marker says {seen}, no machine of the controller {controller}'s: the retire changes nothing on it,"
        " and after the record says where a line of that controller's key still stands on it."
    ),
}
TAKING: Final = {
    LISTED: (
        "{name}: its marker names the controller {controller}: it goes on the record's list as it is, and {retire} then"
        " rewrites its marker to none and takes that controller's key lines out."
    ),
    UNREACHED: (
        "{name}: it cannot be reached now from this computer ({why}): it goes on the record's list as it is, open to"
        " the controller {controller} until {retire} finishes it."
    ),
    LEFT: (
        "{name}: its marker says {seen}, no machine of the controller {controller}'s: the take-over changes nothing on"
        " it, and {retire} after it says where a line of that controller's key still stands on it."
    ),
}
JOINED: Final = (
    "The adopted machines the controller's machines.yml lists and yours does not, adopted at another computer of the"
    " fleet:"
)
ENTRY: Final = "copying {their} entry from machines.yml in the fleet's folder at the computer that adopted {them}"
UNJOINED: Final = (
    "error: the controller's machines.yml lists {names}, which yours does not, and this computer cannot reach {them}"
    " now ({why}): nothing was recorded, and the controller was not held; list {them} in machines.yml here, "
    + ENTRY
    + ", and {retire} run again takes {them} as yours ({deploy} files {their} host key here where this computer holds"
    " none)"
)
UNJOINED_HELD: Final = (
    "error: the controller's machines.yml lists {names}, which yours does not, and this computer cannot reach {them}"
    " now ({why}): nothing was recorded, but the controller stays held, which refuses {deploy}: {give_up} lifts the"
    " hold; then list {them} in machines.yml here, "
    + ENTRY
    + ", and {retire} run again takes {them} as yours ({deploy} files {their} host key here where this computer holds"
    " none)"
)
JOINED_WAY: Final = (
    "{name} is listed by the controller's machines.yml alone, not by yours: list it in machines.yml here, copying its"
    " entry from machines.yml in the fleet's folder at the computer that adopted it, and run {retire} again, and it is"
    " yours from then on; taking it out of machines.yml then takes it off the retire's list, a line of the retired"
    " controller's key it may still hold left there."
)
JOINED_UNREAD: Final = (
    "error: the controller's machines.yml the export carries is not read ({why}): nothing was recorded, and no run"
    " imports that export again: put the copy right at the computer whose machines.yml it is ({control} there sends"
    " it), then {give_up} drops this retire's import and {retire} run again takes a new export"
)
TAKEN_UNREAD: Final = (
    "The controller's machines.yml the export carries is not read ({why}), and no run imports that export again: the"
    " take-over goes on with the machines this computer's machines.yml lists alone, so one adopted at another computer"
    " only is not taken back; its marker and a line of the lost controller's key stay on it until the computer that"
    " adopted it releases it, or they are taken out by hand."
)
REMOVED_HERE: Final = (
    "{name}: the controller's machines.yml lists it and the machines.yml this computer last sent it did, but this"
    " computer's lists it no more, so it is this computer's removal: it is not reached now, so it is left off the"
    " retire's list as it is, its marker and a line of the retired controller's key it may hold left there."
)
NOT_REACHED: Final = (
    "{name} was not reached ({why}): it stays on the retire's list, open to the retired controller until a run finishes"
    " it, and {retire} run again finishes it."
)
UNSHOWN: Final = (
    "this computer logged in to it with your key, but {unshown} (its sudo must let sshd -T say them, with no"
    " AuthorizedKeysCommand)"
)
ANOTHER: Final = (
    "{name}: its marker says {seen}, where the retire takes back a machine of the fleet {fleet} from the controller"
    " {controller}: it is left whole and stays on the retire's list; where it is this fleet's no more, take it out of"
    " machines.yml, and {retire} run again takes it off the list."
)
UNREAD: Final = (
    "{name}: what stands at its marker's name reads as no marker ({why}), so the retire cannot tell whose it is: it"
    " is left as it is and stays on the retire's list, and {retire} run again goes on once the marker reads."
)
STANDING: Final = (
    "A line of the retired controller's key stands on it at {lines}, which the retire leaves: take it out by hand."
)
LEFT_STANDING: Final = (
    "{name}: the retire changed nothing on it, as its marker names no machine of the retired controller {controller}'s,"
    " though a line of that controller's key stands on it at {lines}: take it out by hand."
)
UNLISTED: Final = (
    "{name}: its key lines were not read ({why}), so whether a line of the retired controller {controller}'s key stands"
    " on it is not known."
)
LEFT_UNLISTED: Final = (
    "{name}: its key lines were not read ({why}), so whether a line of the retired controller {controller}'s key stands"
    " on it is not known; the retire reads it no more, so look there by hand (review 746's L1)."
)
GONE: Final = (
    "{name} is no machine machines.yml lists now, so it is taken off the retire's list; nothing was read on it, so a"
    " line of the retired controller's key it may still hold stays there."
)
DIFFERS: Final = (
    "{name}: its marker changed since it was read (root sees {now}), so it was not written; it stays on the retire's"
    " list, and {retire} run again reads it again."
)
UNWRITTEN: Final = (
    "{name}: its marker was not written ({why}); it stays on the retire's list, and {retire} run again goes on."
)
UNREMOVED: Final = (
    "{name}: the retired controller's key was not taken out ({why}); it stays on the retire's list, and {retire} run"
    " again goes on from it."
)
UNEXACT: Final = (
    "{name}: the automation account {account}'s keys were not made yours alone ({why}); it stays on the retire's list,"
    " and {retire} run again goes on from it."
)
UNENDED: Final = (
    "{name}: the retired controller's sessions on {account} were not ended ({why}); it stays on the retire's list, and"
    " {retire} run again goes on from it."
)
UNCLOSED: Final = (
    "{name}: the retired controller's sessions on {account} were not ended ({why}); it stays on the retire's list, and"
    " every run of {retire} stops there until those logins are closed: close them first, then {retire} run again"
    " finishes it."
)
UNOWNED: Final = (
    "{name}: the retired controller's sessions on {account} were not ended ({why}); it stays on the retire's list, and"
    " no run of {retire} finishes it while its logins carry no loginuid (pam_loginuid in sshd's PAM stack)."
)
REPEATED: Final = {"unlogged": UNCLOSED, "unowned": UNOWNED}
LANDED: Final = (
    "{name}: its marker says {seen} again once the retired controller's sessions ended, a step of its in flight landing"
    " after the rewrite: it stays on the retire's list, and {retire} run again finishes it."
)
AUTO_LANDED: Final = (
    "{name}: the automation account {account}'s keys changed again once its sessions of the retired controller's key"
    " ended, a step of that controller's in flight landing: they are yours alone again, it stays on the retire's list,"
    " and {retire} run again ends those sessions and finishes it."
)
AUTO_MADE: Final = (
    "{name}: the automation account {account} was made there once its lines were read, a step of the retired control"
    " VM's in flight landing: it stays on the retire's list, and {retire} run again makes its keys yours and ends its"
    " sessions of that controller's key."
)
STANDS: Final = (
    "{name}: a line of the retired controller's key still stands at {lines} once taken out; it stays on the retire's"
    " list, and {retire} run again goes on from it."
)
FINISHED: Final = (
    "{name}: taken back from the controller {controller}: its marker names none, and its key lines are out of every"
    " file sshd reads for {account}, read back so."
)
OWNER: Final = "the owner's account"
BOTH: Final = f"the owner's account and the automation account {account.ACCOUNT}"
ENDED: Final = "{count} session(s) of its keys on {account} ended."
UNOPENED: Final = (
    "error: the machines machines.yml or the controller's copy lists are not read ({why}): nothing was changed on any"
    " of them"
)


class Machine(Protocol):
    """One adopted machine as this computer reaches it, by the person's key at the owner's account, each act as that
    account and, where it asks, its sudo: the key lines listed by a login of its own (J17), its marker read (J5) and
    compared and written (L20), lines taken out (J17), the automation account's key lines read through that sudo
    (listed_auto), its keys made the person's and its sessions of some keys ended (L20d), where the product's automation
    account is there (made); and the owner's account's sessions of some keys ended (close, card L96)."""

    @property
    def name(self) -> str: ...

    async def made(self) -> bool: ...

    async def listed(self) -> keylines.Listed | keylines.NotReached: ...

    async def listed_auto(self) -> keylines.Listed | keylines.NotReached: ...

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

    async def close(self, fingerprints: Sequence[str]) -> account.Outcome: ...


@dataclasses.dataclass(frozen=True)
class Judged:
    """One machine before the yes: its name, its way (WAYS: on the retire's list, on it unreached, or left), what the
    plan says of it, and why it was not reached, "" where it was."""

    name: str
    way: str
    said: str
    why: str = ""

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


def way_off(name: str) -> str:
    """The way off the retire's list of name, a machine the controller's machines.yml alone lists (JOINED_WAY, review
    746's H2)."""
    return _filled(JOINED_WAY, name=name)


async def judged(
    machines: Sequence[Machine], fleet: str, controller: str, *, taking: bool = False
) -> tuple[Judged, ...]:
    """Each machine before the yes, by its marker read as the person (J5): this fleet's naming controller, on the
    list; not reached, on the list unchanged; any other, left; said as the take-over's (TAKING) where taking. Nothing
    is changed on any machine."""
    planned = TAKING if taking else PLANNED
    found: list[Judged] = []
    for each in machines:
        read = await each.read()
        values = {"name": each.name, "controller": controller, "account": account.ACCOUNT}
        if isinstance(read, marker.NotReached):
            way, values = UNREACHED, {**values, "why": one_line(read.why, 300).rstrip(".")}
        elif read == marker.Fields(fleet, controller):
            way = LISTED
        else:
            way, values = LEFT, {**values, "seen": seen(read)}
        found.append(Judged(each.name, way, _filled(planned[way], **values), str(values.get("why", ""))))
    return tuple(found)


async def _login(each: Machine) -> keylines.Listed | Proof:
    """each's key lines by a login of its own with a line of this computer's key standing; else its Proof, unreached
    where it gave no answer, not proved where no line of the key stands."""
    from . import machines

    listed = await each.listed()
    if isinstance(listed, keylines.NotReached):
        return Proof(each.name, one_line(listed.why, 300).rstrip("."), unreached=True)
    why = machines._kept_line(listed, OWNER)
    if why == machines.UNSHOWN:
        return Proof(each.name, UNSHOWN.format(unshown=why))
    return Proof(each.name, machines.UNPROVED.format(why=why)) if why else listed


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


def _at(listed: keylines.Listed, prints: Collection[str]) -> list[str]:
    return [f"{line.file}:{line.line}" for line in listed.lines if line.fingerprint in prints]


async def _standing(
    each: Machine, fleet: str, controller: str, key: ssh_keys.Key, readers: Collection[str]
) -> tuple[list[str], str]:
    """Where a line of the retired controller's key (_ours') stands in each's files, read with nothing changed: the
    file:line of each on the owner's account, then on the automation account where passwd shows it there (review 737's
    M1); and why those of one were not read, "" where both were."""
    listed = await each.listed()
    if isinstance(listed, keylines.NotReached):
        return [], one_line(listed.why, 300).rstrip(".")
    taking, read, _ = _ours(listed, fleet, controller, key, readers)
    lines = _at(listed, taking | set(read.fingerprints))
    if not await each.made():
        return lines, ""
    auto = await each.listed_auto()
    if isinstance(auto, keylines.NotReached):
        return lines, f"{account.ACCOUNT}'s: {one_line(auto.why, 300).rstrip('.')}"
    taking, read, _ = _ours(auto, fleet, controller, key, readers)
    return [*lines, *(f"{at} ({account.ACCOUNT})" for at in _at(auto, taking | set(read.fingerprints)))], ""


def _stands(
    name: str, controller: str, standing: tuple[list[str], str], sentence: str = STANDING, unlisted: str = UNLISTED
) -> str:
    """sentence filled with where a line of the retired controller's key stands on name, then why lines were not read
    (unlisted); "" where neither."""
    lines, why = standing
    stands = sentence.format(name=name, controller=controller, lines=", ".join(lines)) if lines else ""
    return " ".join(filter(None, (stands, unlisted.format(name=name, controller=controller, why=why) if why else "")))


def _passed(each: Machine, controller: str, standing: tuple[list[str], str]) -> str:
    """What is said after the record of a machine the plan left (its marker another's): where a line of the retired
    controller's key stands on it, and that lines were not read, which it is not again (LEFT_UNLISTED); "" where none
    stands."""
    return _stands(each.name, controller, standing, LEFT_STANDING, LEFT_UNLISTED)


def _unremoved(name: str, why: str) -> str:
    return _filled(UNREMOVED, name=name, why=one_line(why, 300).rstrip("."))


async def _taken(
    each: Machine, fleet: str, controller: str, key: ssh_keys.Key, readers: Collection[str]
) -> tuple[list[str], bool] | str:
    """The retired controller's lines taken out of each's files, then, where the product's automation account is
    there (made, whatever machines.yml says now: review 729's H1), its keys made the person's and its sessions of each
    key taken out ended, and the owner's account's too (card L96): what is said of it and whether that account is
    there, or the sentence it stopped with."""
    from . import machines

    login = await _login(each)
    if isinstance(login, Proof):
        return _unremoved(each.name, login.why)
    made = await each.made()
    taking, read, mixed = _ours(login, fleet, controller, key, readers)
    told: list[str] = []
    prints = (key.fingerprint, *sorted((taking | set(read.fingerprints)) - {key.fingerprint}))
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
        told.extend(removed.said(each.name))
    if mixed:
        told.append(machines.MIXED.format(name=each.name, lines=", ".join(mixed)))
    if made:
        keyed = await _exact(each)
        if isinstance(keyed, str):
            return keyed
        told.extend(_outside(each.name, keyed.left))
        ended = await each.end(prints)
        if not isinstance(ended, account.Ended):
            return _unended(each.name, account.ACCOUNT, ended)
        told.append(ENDED.format(count=ended.ended, account=account.ACCOUNT))
    closed = await each.close(prints)
    if not isinstance(closed, account.Ended):
        return _unended(each.name, OWNER, closed)
    told = [line for line in told if line != keylines.STILL_OPEN]
    return [*told, ENDED.format(count=closed.ended, account=OWNER)], made


def _unended(name: str, held: str, found: account.Outcome) -> str:
    """What is said where held's sessions were not ended: UNCLOSED or UNOWNED for a refusal every run repeats."""
    assert isinstance(found, (account.Refused, account.SudoRefused, account.NotReached))
    sentence = REPEATED.get(found.reason, UNENDED) if isinstance(found, account.Refused) else UNENDED
    return _filled(sentence, name=name, account=held, why=account.sentence(found).rstrip("."))


async def _exact(each: Machine) -> account.Keyed | str:
    """The automation account's keys made the person's on each: the account's Keyed, or the sentence it stopped with."""
    keyed = await each.exact()
    if isinstance(keyed, account.Keyed):
        return keyed
    assert isinstance(keyed, (account.Refused, account.SudoRefused, account.NotReached))
    return _filled(UNEXACT, name=each.name, account=account.ACCOUNT, why=account.sentence(keyed).rstrip("."))


def _outside(name: str, left: int) -> tuple[str, ...]:
    """deploy's words for the files outside the automation account's home its sshd also reads keys from (L1)."""
    from ..engine import deploy

    return (deploy.KEYS_OUTSIDE.format(name=name, outside=deploy.OUTSIDE.format(left=left)),) if left else ()


async def _one(
    each: Machine, fleet: str, controller: str, key: ssh_keys.Key, readers: Collection[str]
) -> tuple[str, bool, bool]:
    """One machine of step 8 in order: its marker compared and rewritten to none where it names the retired
    controller, the lines out and their keys' sessions ended, the owner's and the automation account's where it is
    there (_taken), then all read back: what is said, whether it leaves the list, and whether it stays for a marker
    another party wrote."""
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
        if isinstance(read, marker.Unreadable):
            first, other = _filled(UNREAD, name=name, why=read.reason), False
        else:
            filled = {"name": name, "seen": seen(read), "fleet": fleet, "controller": controller}
            first, other = _filled(ANOTHER, **filled), True
        stands = _stands(name, controller, await _standing(each, fleet, controller, key, readers))
        return " ".join(filter(None, (first, stands))), False, other
    taken = await _taken(each, fleet, controller, key, readers)
    if isinstance(taken, str):
        return taken, False, False
    return await _read_back(each, fleet, controller, key, readers, *taken)


async def _read_back(
    each: Machine,
    fleet: str,
    controller: str,
    key: ssh_keys.Key,
    readers: Collection[str],
    told: list[str],
    made: bool,
) -> tuple[str, bool, bool]:
    """each read again after its sessions ended (X76: a step in flight may land after the rewrite): its marker naming
    none of the retired controller, no line of its key standing for the owner's account, no automation account made
    since the first read (review 737's L1) and, where it is (made), its keys the person's alone (account.exact again
    changing nothing: review 729's L1), it leaves the list."""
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
    standing = _at(login, taking | set(read.fingerprints))
    if standing:
        return _filled(STANDS, name=name, lines=", ".join(standing)), False, False
    if not made and await each.made():
        return _filled(AUTO_MADE, name=name, account=account.ACCOUNT), False, False
    if made:
        keyed = await _exact(each)
        if isinstance(keyed, str):
            return keyed, False, False
        if keyed.changed or keyed.removed:
            return _filled(AUTO_LANDED, name=name, account=account.ACCOUNT), False, False
    done = FINISHED.format(name=name, controller=controller, account=BOTH if made else OWNER)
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
    passed: Sequence[Machine] = (),
    seen: Callable[[str], None] = lambda _: None,
    joined: Collection[str] = (),
) -> Finished:
    """Step 8 for each machine, in turn (_one): done(name) once it is finished, so it leaves the retire's list; the
    read job's lines of controller and readers taken out with the key's. One not reached, not written or with a line
    left keeps its place, said, with its way off where joined (casefold) names it; one another party marked is left
    whole, among refused. Then each of passed, the plan's left, read alone and said, read or not, then seen(name)
    (review 737's M1). Refused, machines.RETIRE_STOPPED, once stopping (review 729's L9)."""
    import asyncio

    from . import machines as vms

    said: list[str] = []
    refused: list[str] = []
    for each in machines:
        if stopping():
            raise Refused(vms.RETIRE_STOPPED)
        line, off, other = await _one(each, fleet, controller, key, readers)
        said.append(line if off or each.name.casefold() not in joined else f"{line} {way_off(each.name)}")
        if other:
            refused.append(each.name)
        if off:
            await asyncio.to_thread(done, each.name)
    for each in passed:
        if stopping():
            raise Refused(vms.RETIRE_STOPPED)
        said.append(_passed(each, controller, await _standing(each, fleet, controller, key, readers)))
        await asyncio.to_thread(seen, each.name)
    return Finished(tuple(filter(None, said)), tuple(refused))


def listed_names(home: Home) -> tuple[str, ...]:
    """The machines home's machines.yml lists, by name, in its order: none where it is not there. machines.Refused
    (fleet/machines.py's) where it is refused."""
    from ..fleet import machines as listed_machines

    return tuple(each.name for each in listed_machines.load(home, vms=()))


def _handed(home: Home, text: str) -> Home:
    """home whose machines.yml reads as text, the export's (bootstrap._wider's way)."""
    from ..fleet import overrides
    from ..fleet import paths as fleet_paths

    return dataclasses.replace(home, handed=fleet_paths.Handed(text, "", "", lambda host: overrides.read(home, host)))


def export_names(home: Home, text: str, vms: Sequence[str] = ()) -> tuple[str, ...]:
    """The machines text, the imported export's machines.yml (retire.JOINED), lists, read with the fleet's VMs vms, by
    name in its order: none where text is "" (review 746's L6). machines.Refused (fleet/machines.py's) where refused."""
    from ..fleet import machines as listed_machines

    return tuple(each.name for each in listed_machines.load(_handed(home, text), vms=list(vms))) if text else ()


def joined_names(home: Home, text: str, vms: Sequence[str] = ()) -> tuple[str, ...]:
    """The machines text lists (export_names) that home's does not, by name in text's order (review 729's M2).
    machines.Refused (fleet/machines.py's) where either is refused."""
    own = {each.casefold() for each in listed_names(home)}
    return tuple(name for name in export_names(home, text, vms) if name.casefold() not in own)


def among(names: Collection[str], listed: Collection[str]) -> tuple[list[str], list[str]]:
    """names split, each in any case, into those listed (the machines') and the rest (the VMs'), in names' order."""
    held = {each.casefold() for each in listed}
    return [each for each in names if each.casefold() in held], [each for each in names if each.casefold() not in held]


def _strings(value: object) -> tuple[str, ...]:
    return tuple(each for each in value if isinstance(each, str)) if isinstance(value, (list, tuple)) else ()


@dataclasses.dataclass(frozen=True)
class Reached:
    """Machine's acts on one adopted machine over target, the owner's account on a login of its own, its sudo's
    password where the vault holds one; keys, the person's, which the automation account is made to hold."""

    name: str
    job: Job
    target: runner.Target
    env: Mapping[str, str]
    password: remote.Password | None
    keys: tuple[str, ...] = ()

    async def made(self) -> bool:
        from ..engine import release

        return await release.account_made(self.job, self.target, self.env)

    async def listed(self) -> keylines.Listed | keylines.NotReached:
        on = {"env": self.env, "password": self.password, "python": PYTHON, "become_exe": SUDO}
        try:
            return await keylines.list(self.job, self.target, **on)
        except keylines.Refused as refused:
            return keylines.NotReached(one_line(str(refused), 300))

    async def listed_auto(self) -> keylines.Listed | keylines.NotReached:
        on = {"env": self.env, "password": self.password, "python": PYTHON, "become_exe": SUDO}
        try:
            return await keylines.list(self.job, self.target, person=account.ACCOUNT, **on)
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

    async def close(self, fingerprints: Sequence[str]) -> account.Outcome:
        on = {"env": self.env, "password": self.password, "python": PYTHON, "become_exe": SUDO}
        return await account.sessions(self.job, self.target, fingerprints, **on)


def _split(home: Home, names: Sequence[str], joined: str) -> tuple[list[str], list[str]]:
    """names split: those this computer's machines.yml lists, and those only joined (the export's) lists."""
    theirs = {each.casefold() for each in joined_names(home, joined)}
    return [one for one in names if one.casefold() not in theirs], [one for one in names if one.casefold() in theirs]


@asynccontextmanager
async def reached(
    ctx: Context, home: Home, names: Sequence[str], environ: Mapping[str, str], key: Secret | None, joined: str = ""
) -> AsyncGenerator[list[Reached]]:
    """Each machine of names machines.yml lists, or only joined does (the export's: review 729's M2), as this computer
    reaches it at the owner's account by the person's key on a login of its own (init_machines' way: the fleet opened
    with no Proxmox host), the vault opened by key where given (after the import), else read only where its key is
    there (a client's); the automation account's keys, the listed vm_ssh_public_keys. retire.Refused, UNOPENED, where
    they are not read."""
    import asyncio
    from functools import partial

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
            mine, others = _split(home, names, joined)
            asked = partial(fleets.requested, host, mine, change=False, addresses=False)
            targets = list((await asyncio.to_thread(asked)).targets) if mine else []
            targets += fleets.listed(_handed(home, joined), others) if others else ()
            route = await roads.settle(ctx, host, vms=False)
            at = await route.targets(targets)
            keys = [configure.listed_settings(host, each)["vm_ssh_public_keys"].value or () for each in targets]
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
            )
            for target, one, listed in zip(targets, at, keys, strict=True)
        ]
        yield made
