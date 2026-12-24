"""The computer's own record of a fleet, `fleet/fleet.json`: the fleet's ID and the format number of every store
(docs/architecture/engine/9-fleet.md §16.9).

`FleetRecord(format, fleet, stores)` is the record: `format`, the format of `fleet.json` itself; `fleet`, the fleet's
ID, a UUID in its lowercase canonical form held to `schema/patterns.py`'s `fleet_id`, the one pattern the pool's mark
and an adopted machine's marker share; and `stores`, the format number of each store this computer keeps of the fleet
(`STORES`: the vault, the settings, the hosts, and the jobs, whose `job.json` carries no number of its own). `KNOWN`
is the format of each that this program reads and writes, and `FORMAT` that of `fleet.json`. From the add-on's format,
`CONTROLLED`, it names the fleet's controller too (`controller`, none or an ID: card J6a), a hand-over to one under
way (`handing_over`: card J15), each controller it has named with its key line's key and its state (`controllers`:
card J13a), and a retire under way (`retiring`: card J16); below it, none of them.

**A newer format is refused by name.** An older program reads no store whose number is above what it reads:
`refuse_newer(record, known)` returns the one sentence it says, naming each such store, for the stores a caller reads
with the number it reads of each, and None where every one is one it reads. `read` refuses a `fleet.json` whose own
format is newer (`Newer`), so a field a later release adds, with a raise of `FORMAT`, is never read as something else.
That is how the add-on adds what it needs later: every store has its number from the start.

`read(where)` returns the record of the fleet whose home is `where` (a `paths.Home`), or None where `fleet.json` is not
there yet, before `init`; anything there that is no record is `Unreadable`, said by its path and what is wrong, never by
what it holds. `write(where, record)` writes it through `files.write` under its short lock, and reads what is there
under the same lock first, so that of two writers neither undoes the other: it is refused where `fleet.json` names
another fleet, since a fleet's ID never changes; where it cannot be read, or is newer, since nothing is written over
what this program cannot read; and where the record would lower or drop the number of a store `fleet.json` holds, since
an older program never undoes a newer one's. `new_id()` makes a fleet's ID, `uuid.uuid4()` in its canonical form, and
`first(fleet)` is the record a new fleet starts with. `raised(where)` writes this program's numbers over a lower record
of a fleet that exists, under the same lock, and nothing where any number is above them: the dispatch's, before every
verb but help, --version and install, so a newer program's first run against a fleet locks every older form out of it;
a raise that cannot be written is Refused, naming `fleet.json`. `held(where, store)` is each writer's look again, under
its own short lock, at the one store it writes, refused in `refuse_newer`'s sentence where a raise came in between.

Standard library only, with `files`, `paths`, the patterns, runs/locks.py's short lock, the printer of a command
for the refusal's way out, machines.py's rule of a machine's name, and guest/keys.py's reading of a public key.
Nothing here reads Proxmox: the pool's mark is mark.py's, and its copy into a record mode.py's.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from types import MappingProxyType
from typing import Any, TypeGuard

from claude_vm.fleet import files, paths
from claude_vm.schema import patterns
from claude_vm.schema.printer import said
from claude_vm.schema.words import PLACEHOLDER, Line
from claude_vm.text import plain_text

# The record's file, in the fleet's folder, which a person copies to a second computer.
FILE = "fleet.json"
# §16.11
HANDED = "the fleet's record the job was handed"
# The format of fleet.json that this program reads and writes.
FORMAT = 2
# The stores this computer keeps of a fleet, each with a format number in the record, in the order a sentence names
# them: the vault (vault.age), the settings (settings.yml and each host's), the hosts (hosts/<name>/), and the jobs
# (the state folder's jobs/, whose job.json carries no number of its own).
STORES = ("vault", "settings", "hosts", "jobs")
# A release that changes a store raises its number; the vault's needs sealed._contents to read the older shape too.
KNOWN: Mapping[str, int] = MappingProxyType({"vault": 3, "settings": 1, "hosts": 1, "jobs": 1})
# §16.9
CONTROLLED = 2
NONE = "none"
ACTIVE, RETIRED = "active", "retired"
# A store's name, as the record keeps it: a later release's store, which this program reads nothing of, among them.
STORE_NAME = r"[a-z][a-z0-9_]{0,31}"
# The most of fleet.json that is read: a record is a few lines.
MOST = 64 * 1024
BACK = "; restore it from your copy of the fleet's folder"
UNRAISED = (
    "error: {file} numbers this fleet's stores below this program's, and could not be raised to them ({why}), so"
    " this program runs nothing here: what it wrote would sit under the older numbers, which an older program reads"
    " as its own; let this user write {folder}, then run it again, or run the release of agent-warehouse that wrote"
    " the record"
)
UNREAD = (
    "error: {file} cannot be read ({why}): let this user read it, or restore it from your copy of the fleet's folder"
)
# §16.9
PROGRAM_ROOT = Path(__file__).resolve().parents[3]


class Refused(ValueError):
    """The record cannot be read or written as asked: the sentence says why, and never what the file holds."""


class Unreadable(Refused):
    """fleet.json is there and is no record this program can read: nothing is written over it."""


class Newer(Unreadable):
    """fleet.json, or a store it numbers, is in a format newer than this program reads."""


def _number(value: object) -> bool:
    """Whether value is a format number: a whole number from 1, never a bool."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


@dataclass(frozen=True)
class HandingOver:
    """A hand-over to a controller under way (card J15): the controller's ID and the machines still to hand over, by
    their names as machines.yml holds one, each once in any case. ValueError for any other shape."""

    controller: str
    machines: tuple[str, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.controller, str) or not patterns.full("fleet_id", self.controller):
            raise ValueError("a hand-over names the controller's ID, a lowercase UUID")
        names = self.machines
        if not isinstance(names, tuple) or not all(isinstance(name, str) for name in names):
            raise ValueError("a hand-over lists the machines still to hand over, by their names")
        from claude_vm.fleet import machines

        if len({name.lower() for name in names}) != len(names) or any(map(machines.name_refusal, names)):
            raise ValueError("a hand-over lists each machine once, by a machine's name")


@dataclass(frozen=True)
class Retiring:
    """A retire under way (card J16): the retired controller's ID and the machines still to finish, by name, a VM's
    among them (the add-on's), each once in any case, at least one. ValueError for any other shape."""

    controller: str
    machines: tuple[str, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.controller, str) or not patterns.full("fleet_id", self.controller):
            raise ValueError("a retire names the retired controller's ID, a lowercase UUID")
        from claude_vm.fleet import machines

        if not isinstance(self.machines, tuple) or not self.machines or not machines.finishing(self.machines):
            raise ValueError("a retire lists the machines still to finish by their names, each once, at least one")

    def finished(self, name: str) -> Retiring | None:
        """This retire with name, in any case, off its list (§16.9): None once none is left to finish."""
        left = tuple(each for each in self.machines if each.casefold() != name.casefold())
        return Retiring(self.controller, left) if left else None


@dataclass(frozen=True)
class Controller:
    """A controller the record has named (card J13a): its ID, the public key of the key line L20 wrote for it ("<type>
    <base64>", the line's key alone), its state, ACTIVE or RETIRED, kept after a retire so that a later release or
    typed name still removes its lines, and its probe key's public key where known (reader, card L84). ValueError for
    any other shape."""

    controller: str
    key: str
    state: str = ACTIVE
    reader: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.controller, str) or not patterns.full("fleet_id", self.controller):
            raise ValueError("a controller the record names is a controller's ID, a lowercase UUID")
        if self.state not in (ACTIVE, RETIRED):
            raise ValueError(f"a controller the record names is {ACTIVE} or {RETIRED}")
        from claude_vm.guest import keys

        found = keys.parsed(self.key) if isinstance(self.key, str) else None
        if found is None or f"{found.type} {found.data}" != self.key:
            raise ValueError("a controller the record names keeps its key line's public key, its type and base64 alone")
        probe = keys.parsed(self.reader) if isinstance(self.reader, str) and self.reader else None
        if self.reader != "" and (probe is None or f"{probe.type} {probe.data}" != self.reader):
            raise ValueError("a controller the record names keeps its probe key's public key: its type and base64")


@dataclass(frozen=True)
class FleetRecord:
    """The record of one fleet: the format of fleet.json, the fleet's ID, each store's format number, its controller,
    a hand-over under way, each controller it has named and a retire under way, none of them below CONTROLLED. Every
    field is held as it is made: a ValueError says which."""

    format: int
    fleet: str
    stores: Mapping[str, int]
    controller: str = NONE
    handing_over: HandingOver | None = None
    controllers: tuple[Controller, ...] = ()
    retiring: Retiring | None = None

    def __post_init__(self) -> None:
        if not _number(self.format):
            raise ValueError("a fleet's record has a format number: a whole number from 1")
        if not isinstance(self.fleet, str) or not patterns.full("fleet_id", self.fleet):
            raise ValueError("a fleet's ID is a UUID in its lowercase canonical form")
        named = isinstance(self.controller, str) and patterns.full("fleet_id", self.controller)
        if self.controller != NONE and not named:
            raise ValueError("a fleet's controller is none or a controller's ID, a lowercase UUID")
        if self.controller != NONE and self.format < CONTROLLED:
            raise ValueError(f"a fleet's record names a controller from format {CONTROLLED}")
        _held_over(self)
        _named(self)
        _retired(self)
        if not isinstance(self.stores, Mapping):
            raise ValueError("a fleet's record maps each store to its format number")
        stores = dict(self.stores)
        lacking = [name for name in STORES if name not in stores]
        if lacking:
            raise ValueError(f"a fleet's record numbers every store: it lacks {', '.join(lacking)}")
        for name, number in stores.items():
            if not isinstance(name, str) or not _store_name(name) or not _number(number):
                raise ValueError("a fleet's record numbers a store by its name, with a whole number from 1")
        object.__setattr__(self, "stores", MappingProxyType(stores))


def _held_over(record: FleetRecord) -> None:
    """ValueError where record's hand-over is not one: none below CONTROLLED; to the controller it names, where it
    names one, with a machine still to hand over (§16.9)."""
    handing = record.handing_over
    if handing is None:
        return
    if not isinstance(handing, HandingOver):
        raise ValueError("a fleet's hand-over under way is a HandingOver")
    if record.format < CONTROLLED:
        raise ValueError(f"a fleet's record carries a hand-over from format {CONTROLLED}")
    if record.controller != NONE and (handing.controller != record.controller or not handing.machines):
        raise ValueError("a record that names its controller keeps a hand-over to it with a machine still to hand over")


def _named(record: FleetRecord) -> None:
    """ValueError where record's controllers are not each a Controller, once by its ID, none below CONTROLLED
    (§16.9)."""
    named = record.controllers
    if not isinstance(named, tuple) or not all(isinstance(each, Controller) for each in named):
        raise ValueError("a fleet's record lists each controller it has named as a Controller")
    if named and record.format < CONTROLLED:
        raise ValueError(f"a fleet's record lists the controllers it has named from format {CONTROLLED}")
    if len({each.controller for each in named}) != len(named):
        raise ValueError("a fleet's record lists each controller it has named once")
    retired = {each.key for each in named if each.state == RETIRED}
    if any(each.key in retired for each in named if each.state == ACTIVE):
        raise ValueError("a fleet's record keeps no key under a retired controller and an active one")


def _retired(record: FleetRecord) -> None:
    """ValueError where record's retire is not one: none below CONTROLLED; of a controller the record keeps as retired,
    with its key line, neither its controller nor the one a hand-over goes to (§16.9)."""
    retiring = record.retiring
    if retiring is None:
        return
    if not isinstance(retiring, Retiring):
        raise ValueError("a fleet's retire under way is a Retiring")
    if record.format < CONTROLLED:
        raise ValueError(f"a fleet's record carries a retire from format {CONTROLLED}")
    if not any((each.controller, each.state) == (retiring.controller, RETIRED) for each in record.controllers):
        raise ValueError("a retire names a controller the record keeps as retired, with its key line")
    if retiring.controller == record.controller:
        raise ValueError("a retire names a controller other than the record's own")
    if record.handing_over is not None and record.handing_over.controller == retiring.controller:
        raise ValueError("a retire names a controller other than the one a hand-over goes to")


def _store_name(name: str) -> bool:
    return re.fullmatch(STORE_NAME, name) is not None


def new_id() -> str:
    """A new fleet's ID: a random UUID in its lowercase canonical form, held to the pattern fleet_id."""
    import uuid

    made = str(uuid.uuid4())
    if not patterns.full("fleet_id", made):
        raise RuntimeError("uuid made an ID that is not in its lowercase canonical form")
    return made


def first(fleet: str) -> FleetRecord:
    """The record a new fleet starts with: its ID, fleet.json's format, and this program's format of every store."""
    return FleetRecord(FORMAT, fleet, KNOWN)


def path(where: paths.Home) -> Path:
    """fleet.json's place: the top of the fleet's folder."""
    return paths.fleet_dir(where) / FILE


def _newer(found: list[tuple[str, int, int]]) -> str:
    """The sentence of an older program: each (what, its number, the most this program reads), and the way out of the
    program that runs (paths.kind): a checkout's pull, the installed program's install, else the release's."""
    each = [f"{what} in format {number}, where this program reads {most} at most" for what, number, most in found]
    them = "it" if len(each) == 1 else "them"
    return f"error: this fleet keeps {_joined(each)}: {way_out(them)}"


def way_out(them: str) -> str:
    """What an older program's reader can do, by what the program running is."""
    found = paths.kind(PROGRAM_ROOT)
    if found == "checkout":
        return f"pull this checkout (git pull) to the commit that wrote {them}, or a later one"
    if found != "installed":
        return f"run the release of agent-warehouse that wrote {them}, or a newer one"
    filled = {"install": Line("install", {}), "version": Line("install", {"version": PLACEHOLDER}), "them": them}
    return said("run {install} for the newest release, or {version} for the one that wrote {them}", filled)


def _joined(each: list[str]) -> str:
    """Parts of a sentence joined as a person writes a list: a, b and c."""
    return each[0] if len(each) == 1 else ", ".join(each[:-1]) + " and " + each[-1]


def refuse_newer(record: FleetRecord, known: Mapping[str, int]) -> str | None:
    """The sentence an older program says where a store it reads is in a format newer than it reads, naming each such
    store; None where every store known names is one it reads. known maps each store the caller reads, a name of
    STORES, to the most it reads of it (KNOWN, or the part of it the caller reads)."""
    found = []
    for name, most in known.items():
        if name not in STORES or not _number(most):
            raise ValueError(f"{name!r} is no store of a fleet's record, with the most a program reads of it")
        if record.stores[name] > most:
            found.append((f"its {name}", record.stores[name], most))
    return _newer(found) if found else None


def text(record: FleetRecord) -> str:
    """record as fleet.json holds it: what a controller's service hands each job beside the fleet's layer
    (control/layer.py's files)."""
    return _text(record)


# §16.11
SELF_FILE = "controller-id"


def own_id(home: paths.Home) -> str:
    """A control VM's own ID, as the hand-over's import keeps it at home's top (SELF_FILE, beside the fleet's folder,
    never in it): "" where none is kept or it is no ID (card L66, review 684's D1)."""
    try:
        kept = (home.root / SELF_FILE).read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError):
        return ""
    return kept if patterns.full("fleet_id", kept) else ""


def handed(given: str) -> FleetRecord:
    """given, the fleet.json a controller's job was handed, as a record; Unreadable or Newer as read refuses one."""
    return _parsed(Path(HANDED), given)


def _parsed(where: Path, text: str) -> FleetRecord:
    """text, fleet.json's, as a record; Unreadable or Newer where it is none this program reads."""
    said = plain_text(str(where))
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        raise Unreadable(f"error: {said} is not a fleet's record: it does not read as JSON{BACK}") from None
    if not isinstance(data, dict):
        raise Unreadable(f"error: {said} is not a fleet's record: it is not a mapping{BACK}")
    if not _number(data.get("format")):
        raise Unreadable(f"error: {said} is not a fleet's record: it has no format number{BACK}")
    if data["format"] > FORMAT:
        raise Newer(_newer([(f"its record ({FILE})", data["format"], FORMAT)]))
    later = ["controller", "handing_over", "controllers", "retiring"] if data["format"] >= CONTROLLED else []
    fields = {"format", "fleet", "stores", *later}
    extra = sorted(set(data) - fields)
    if extra:
        raise Unreadable(
            f"error: {said} is not a fleet's record of format {data['format']}: it holds a field that one has not{BACK}"
        )
    fleet, stores = data.get("fleet"), data.get("stores")
    if not isinstance(fleet, str) or not patterns.full("fleet_id", fleet):
        raise Unreadable(f"error: {said} is not a fleet's record: its fleet is no fleet's ID, a lowercase UUID{BACK}")
    if not isinstance(stores, dict):
        raise Unreadable(f"error: {said} is not a fleet's record: it numbers no store{BACK}")
    controller = data.get("controller", NONE)
    if data["format"] >= CONTROLLED and not isinstance(data.get("controller"), str):
        raise Unreadable(f"error: {said} is not a fleet's record: it names no controller, none or an ID{BACK}")
    handing = data.get("handing_over")
    if "handing_over" in data and not (_shaped(handing) and isinstance(handing["machines"], list)):
        raise Unreadable(f"error: {said} is not a fleet's record: its hand-over names no controller and machines{BACK}")
    named = data.get("controllers")
    fields = ("controller", "key", "state", "reader")
    shapes = (set(fields), set(fields[:3]))
    listed = isinstance(named, list) and all(isinstance(one, dict) and set(one) in shapes for one in named)
    if "controllers" in data and not (listed and named):
        why = "its controllers are no list of each one's ID, key, state and probe key where known"
        raise Unreadable(f"error: {said} is not a fleet's record: {why}{BACK}")
    retiring = data.get("retiring")
    if "retiring" in data and not (_shaped(retiring) and isinstance(retiring["machines"], list)):
        raise Unreadable(f"error: {said} is not a fleet's record: its retire names no controller and machines{BACK}")
    try:
        over = None if handing is None else HandingOver(handing["controller"], tuple(handing["machines"]))
        each = tuple(Controller(*(one.get(field, "") for field in fields)) for one in named or ())
        retire = None if retiring is None else Retiring(retiring["controller"], tuple(retiring["machines"]))
        return FleetRecord(data["format"], fleet, stores, controller, over, each, retire)
    except ValueError as error:
        raise Unreadable(f"error: {said} is not a fleet's record: {error}{BACK}") from None


def _shaped(given: object) -> TypeGuard[dict[str, Any]]:
    return isinstance(given, dict) and set(given) == {"controller", "machines"}


def _unfollowed(found: str, flags: int) -> int:
    return os.open(found, flags | os.O_NOFOLLOW)


def read(where: paths.Home) -> FleetRecord | None:
    """The record of the fleet whose home is where; None where fleet.json is not there. Unreadable where what is there
    is no record or is a link, never followed, or cannot be read at all; Newer where its format is newer than this
    program reads."""
    found = path(where)
    try:
        with open(found, encoding="utf-8", opener=_unfollowed) as stream:
            text = stream.read(MOST + 1)
    except FileNotFoundError:
        return None
    except (IsADirectoryError, UnicodeDecodeError) as error:
        why = "it is a folder" if isinstance(error, IsADirectoryError) else "it is not text"
        raise Unreadable(f"error: {plain_text(str(found))} is not a fleet's record: {why}{BACK}") from None
    except OSError as error:
        if not os.path.islink(found):
            why = plain_text(error.strerror or type(error).__name__)
            raise Unreadable(UNREAD.format_map({"file": plain_text(str(found)), "why": why})) from None
        raise Unreadable(
            f"error: {plain_text(str(found))} is a link, which is never followed: put the fleet's record itself there"
        ) from None
    if len(text) > MOST:
        raise Unreadable(f"error: {plain_text(str(found))} is not a fleet's record: it is larger than one is{BACK}")
    return _parsed(found, text)


def _text(record: FleetRecord) -> str:
    named: dict[str, object] = {"controller": record.controller} if record.format >= CONTROLLED else {}
    if record.handing_over is not None:
        over = record.handing_over
        named["handing_over"] = {"controller": over.controller, "machines": list(over.machines)}
    if record.controllers:
        named["controllers"] = [_controller(each) for each in record.controllers]
    if record.retiring is not None:
        named["retiring"] = {"controller": record.retiring.controller, "machines": list(record.retiring.machines)}
    fields = {"format": record.format, "fleet": record.fleet, "stores": dict(record.stores), **named}
    return json.dumps(fields, indent=2) + "\n"


def _controller(each: Controller) -> dict[str, str]:
    return {name: value for name, value in asdict(each).items() if name != "reader" or value}


def _lowered(there: FleetRecord, record: FleetRecord) -> list[str]:
    """Each store there numbers that record would lower or drop, as write's refusal names it."""
    return [
        f"its {name} in format {number}" for name, number in there.stores.items() if record.stores.get(name, 0) < number
    ]


def write(where: paths.Home, record: FleetRecord) -> None:
    """record written as fleet.json, under its short lock, read there first: refused where what is there names
    another fleet, cannot be read or is newer, or numbers a store that record would lower or drop. The folder is made
    at DIR_MODE where it is missing, the file at FILE_MODE (files.py)."""
    if not isinstance(record, FleetRecord):
        raise TypeError(f"a fleet's record is a FleetRecord, not a {type(record).__name__}")
    found = path(where)
    files.folder(found.parent)
    from claude_vm.runs import locks

    with locks.short(paths.state(where), found):
        there = read(where)
        if there is not None:
            if there.fleet != record.fleet:
                raise Refused(
                    f"error: {plain_text(str(found))} is the record of the fleet {there.fleet}, and a fleet's ID never"
                    f" changes: the record of {record.fleet} is not written over it"
                )
            # test: tests/unit/test_aw_back_edges.py::test_no_back_edge_out_of_the_exception_table_skips_a_cleanup
            lowered = _lowered(there, record)
            if lowered:
                raise Refused(
                    f"error: {plain_text(str(found))} keeps {_joined(lowered)}, which the record to be written would"
                    " lower or drop: nothing is written, since no program undoes the format a newer one wrote"
                )
        files.write(found, _text(record))


def raised(where: paths.Home, known: Mapping[str, int] | None = None) -> FleetRecord | None:
    """The record of the fleet at where raised to this program's numbers (known, KNOWN where None, and FORMAT) and
    written, read again under fleet.json's short lock; None, with nothing written or locked, where there is no
    fleet.json, nothing is lower, or any number is above them. Unreadable or Newer as read says them; Refused, naming
    fleet.json and why, where the raise cannot be written."""
    most = KNOWN if known is None else known
    if _raising(read(where), most) is None:
        return None
    found = path(where)
    from claude_vm.runs import locks

    folder = paths.state(where)
    try:
        with locks.short(paths.state(where), found):
            folder = found.parent
            record = _raising(read(where), most)
            if record is not None:
                files.write(found, _text(record))
            return record
    except (OSError, files.Unsafe) as error:
        named = getattr(error, "filename", None)
        folder = Path(os.fsdecode(named)).parent if isinstance(named, (str, bytes)) and named else folder
        why = plain_text(getattr(error, "strerror", None) or str(error).removeprefix("error: "))
        filled = {"file": plain_text(str(found)), "why": why, "folder": plain_text(str(folder))}
        raise Refused(UNRAISED.format_map(filled)) from None


def held(where: paths.Home, store: str) -> None:
    """Newer, in refuse_newer's sentence, where fleet.json, read now, numbers store above what this program reads;
    Unreadable as read says it. Each writer of a store calls it under its own short lock, since a newer program may
    have raised the record after the dispatch's check: the write is refused, and a run under way ends as it
    started for every other store (§16.9)."""
    found = read(where)
    refusal = None if found is None else refuse_newer(found, {store: KNOWN[store]})
    if refusal is not None:
        raise Newer(refusal)


def _raising(there: FleetRecord | None, most: Mapping[str, int]) -> FleetRecord | None:
    """there with each store most names at its number there or most's, the higher, and fleet.json's at FORMAT; None
    where there is none, it is all that already, or a store is above most's number. A later release's store is kept."""
    if there is None or any(there.stores[name] > number for name, number in most.items()):
        return None
    stores = {**there.stores, **{name: max(there.stores[name], number) for name, number in most.items()}}
    if there.format == FORMAT and stores == dict(there.stores):
        return None
    return replace(there, format=FORMAT, stores=stores)
