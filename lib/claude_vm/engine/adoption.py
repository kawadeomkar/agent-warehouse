"""A listed machine's one decision before any change (cards J6, J6a, J7, J9, J13a, J16; §16.4): `decide` of this
fleet's ID, its marker as guest/marker.py read it and how the run was asked gives change, adopt or refuse, the question
and the sentence; `decide_party` the same for a party `party_of` gives, with who carries it out and the read's token;
`finishing` a machine a retire has still to finish; `kept` a changing read's targets; `run_exit` a run's exit status;
`status_line` the marker's line of init --check, a take's question and release; `strangers` a take's key lines."""

from __future__ import annotations

import dataclasses
import enum
from collections.abc import Iterable, Mapping, Sequence
from typing import Protocol

from ..guest import marker
from ..schema import patterns
from ..schema.printer import said
from ..schema.words import EXITS, Line

__all__ = [
    "ANY",
    "SELF",
    "Asked",
    "Decided",
    "Decision",
    "Fault",
    "Kind",
    "Outcome",
    "Party",
    "PartyDecision",
    "Question",
    "Relation",
    "State",
    "decide",
    "decide_party",
    "finishing",
    "kept",
    "party_of",
    "relation_of",
    "run_exit",
    "state_of",
    "status_line",
    "token_of",
]


class Asked(enum.StrEnum):
    """How a run was asked of a machine: a name or a y counts only at a terminal, a piped one is PLAIN."""

    TYPED = "typed"
    YES = "yes"
    ADOPT = "adopt"
    PLAIN = "plain"
    AGENT = "agent"


class Outcome(enum.StrEnum):
    CHANGE = "change"
    ADOPT = "adopt"
    REFUSE = "refuse"


class Question(enum.StrEnum):
    """What a terminal asks before the run goes on: nothing, a y, the machine's typed name, or nothing it may answer."""

    NONE = "none"
    YES = "y"
    NAME = "name"
    REFUSED = "refused"


class State(enum.StrEnum):
    ABSENT = marker.ABSENT
    THIS = marker.THIS
    OTHER = marker.OTHER
    CONTROLLER = marker.CONTROLLER
    UNREADABLE = marker.UNREADABLE


@dataclasses.dataclass(frozen=True)
class Decision:
    """One machine's decision: its row, the outcome, the question, the sentence ("" for a change) and the exit status
    it gives its run, EXITS' done, machine_refused or left_out."""

    state: State
    outcome: Outcome
    question: Question
    sentence: str
    exit: int


IN_THE_WAY = ("directory", "not-a-regular-file")
KIND = "machine"


def _first_up(text: str) -> str:
    return text[:1].upper() + text[1:]


COVERED = {
    Asked.TYPED: frozenset(State) - {State.THIS},
    Asked.YES: frozenset({State.ABSENT}),
    Asked.ADOPT: frozenset({State.ABSENT, State.OTHER}),
    Asked.PLAIN: frozenset(),
    Asked.AGENT: frozenset(),
}
QUESTIONS = {
    State.ABSENT: Question.YES,
    State.THIS: Question.NONE,
    State.OTHER: Question.NAME,
    State.CONTROLLER: Question.NAME,
    State.UNREADABLE: Question.NAME,
}
HELD = {
    State.ABSENT: "{m}: it carries no marker, so it is not adopted into this fleet, {rf}.",
    State.THIS: "{m}: its marker says this fleet, {rf}, with no control VM.",
    State.OTHER: "{m}: its marker says fleet {mf}, controller none, another fleet's; this fleet is {rf}.",
    State.CONTROLLER: "{m}: its marker says fleet {mf}, controller {mc}: a control VM holds it; this fleet is {rf},"
    " with no control VM.",
    State.UNREADABLE: "{m}: its marker cannot be read ({why}); this fleet is {rf}.",
}
IN_THE_WAY_HELD = {
    "directory": "{m}: a directory stands where its marker goes, {path}; this fleet is {rf}.",
    "not-a-regular-file": "{m}: something that is not a folder stands on the way to its marker, {path}; this fleet is"
    " {rf}.",
}
TAKEN = {
    State.ABSENT: "{m}: adopted into this fleet, {rf}: it carried no marker.",
    State.OTHER: "{m}: taken from fleet {mf}, no controller{by}, into this fleet, {rf}.",
    State.CONTROLLER: "{m}: taken from fleet {mf}, controller {mc}{by}, into this fleet, {rf}, controller none.",
    State.UNREADABLE: "{m}: taken into this fleet, {rf}{by}, from a marker that could not be read ({why}).",
}
BY = {Asked.TYPED: " (its name typed)", Asked.YES: "", Asked.ADOPT: " (--adopt)"}
NOT_CHANGED = " Nothing was changed on it."
LEFT_OUT = " Left out of this run: nothing was changed on it."
WHY_NOT = {
    Asked.YES: "A y does not take it: ",
    Asked.ADOPT: "--adopt does not take it: ",
    Asked.PLAIN: "",
    Asked.AGENT: "An agent's tool never adopts or takes a machine: ",
}
WAY = {
    State.ABSENT: "to adopt it, run {line} at a terminal and answer y.",
    State.OTHER: "a machine is in one fleet at a time, so taking it takes it from fleet {mf}: to take it into this"
    " fleet, run {line} at a terminal and type {m} when it asks.",
    State.CONTROLLER: "to take it from that control VM, run {line} at a terminal and type {m} when it asks.",
    State.UNREADABLE: "only a person replaces it: run {line} at a terminal and type {m} when it asks.",
    marker.CONTENT: "a newer release may have written it, so only a person replaces it: run {line} at a terminal"
    " and type {m} when it asks.",
}
IN_THE_WAY_WAY = "Remove that by hand, then run {line} at a terminal and answer y."
REFUSED = {
    (way, asked, left): f"{HELD[state]}{LEFT_OUT if left else NOT_CHANGED} {_first_up(WHY_NOT[asked] + WAY[way])}"
    for way, state in [*((each, each) for each in State if each in WAY), (marker.CONTENT, State.UNREADABLE)]
    for asked in WHY_NOT
    for left in (False, True)
}
IN_THE_WAY_REFUSED = {why: f"{held}{NOT_CHANGED} {IN_THE_WAY_WAY}" for why, held in IN_THE_WAY_HELD.items()}
IN_THE_WAY_STATUS = {why: f"{held} {IN_THE_WAY_WAY}" for why, held in IN_THE_WAY_HELD.items()}


def state_of(fleet: str, read: marker.Absent | marker.Fields | marker.Unreadable) -> State:
    """The row a marker read is in for this fleet. ValueError for a value off its pattern or the reader's words,
    TypeError for anything but the three outcomes a decision takes (NotReached is named and skipped first)."""
    if not isinstance(fleet, str) or not patterns.full("fleet_id", fleet):
        raise ValueError("a fleet's ID is a UUID in its lowercase canonical form")
    if isinstance(read, marker.Absent):
        return State.ABSENT
    if isinstance(read, marker.Unreadable):
        if read.reason not in marker.REASONS and read.reason != marker.CONTENT:
            raise ValueError("an unreadable marker's reason is one of the reader's fixed words")
        return State.UNREADABLE
    if not isinstance(read, marker.Fields):
        raise TypeError("a decision takes a marker read Absent, Fields or Unreadable")
    held = isinstance(read.fleet, str) and patterns.full("fleet_id", read.fleet)
    if not held or not isinstance(read.controller, str):
        raise ValueError("a marker's fields are IDs held to their pattern")
    if read.controller != marker.NONE and not patterns.full("fleet_id", read.controller):
        raise ValueError("a marker's fields are IDs held to their pattern")
    return State(marker.state(fleet, read))


def _values(fleet: str, read: object, machine: str) -> dict[str, object]:
    if not isinstance(machine, str) or not patterns.full("vm_name", machine):
        raise ValueError("a listed machine's name is held to its pattern")
    return {
        "m": machine,
        "rf": fleet,
        "mf": getattr(read, "fleet", ""),
        "mc": getattr(read, "controller", ""),
        "why": getattr(read, "reason", ""),
        "path": marker.PATH,
        "line": Line("deploy", {"names": [machine]}, host_flag=""),
    }


def _in_the_way(read: object) -> str:
    return read.reason if isinstance(read, marker.Unreadable) and read.reason in IN_THE_WAY else ""


def _way(state: State, read: object) -> str:
    return marker.CONTENT if isinstance(read, marker.Unreadable) and read.reason == marker.CONTENT else state


def decide(
    fleet: str,
    read: marker.Absent | marker.Fields | marker.Unreadable,
    asked: Asked,
    *,
    machine: str,
    named: bool = True,
) -> Decision:
    """What happens on machine: fleet this fleet's ID, read its marker, asked how the run was; named false for a run
    that names no machine, which asks nothing and leaves out a machine with no marker. ValueError or TypeError as
    state_of, and for a name off its pattern or a run with no names asked otherwise than plain or by an agent."""
    state, asked = state_of(fleet, read), Asked(asked)
    if not named and asked not in (Asked.PLAIN, Asked.AGENT):
        raise ValueError("only a named run asks a question or adopts")
    values = _values(fleet, read, machine)
    if state is State.THIS:
        return Decision(state, Outcome.CHANGE, Question.NONE, "", EXITS["done"])
    if why := _in_the_way(read):
        sentence = said(IN_THE_WAY_REFUSED[why], values)
        return Decision(state, Outcome.REFUSE, Question.REFUSED, sentence, EXITS["machine_refused"])
    if state in COVERED[asked]:
        sentence = said(TAKEN[state], {**values, "by": BY[asked]})
        return Decision(state, Outcome.ADOPT, QUESTIONS[state], sentence, EXITS["done"])
    left = state is State.ABSENT and not named
    sentence = said(REFUSED[_way(state, read), asked, left], values)
    return Decision(state, Outcome.REFUSE, QUESTIONS[state], sentence, EXITS["left_out" if left else "machine_refused"])


def status_line(fleet: str, read: marker.Absent | marker.Fields | marker.Unreadable, *, machine: str) -> str | None:
    """The marker's line for machine that init --check, a take's question and release say: the refusal's sentence up to
    its way out at a terminal; a directory in the way with its way out, which needs none; None where the marker is this
    fleet's. Raises as decide."""
    state, values = state_of(fleet, read), _values(fleet, read, machine)
    if state is State.THIS:
        return None
    if why := _in_the_way(read):
        return said(IN_THE_WAY_STATUS[why], values)
    return said(HELD[state], values)


def run_exit(decisions: Iterable[Decision | PartyDecision], *, failed: int = 0) -> int:
    """A run's exit status: EXITS' failed where a machine failed (not reached, or its change failed after its
    decision), else machine_refused where one was refused, else left_out where a run with no names left one out, else
    done."""
    found = {decision.exit for decision in decisions}
    for status in ("failed", "machine_refused", "left_out"):
        if (status == "failed" and failed) or EXITS[status] in found:
            return EXITS[status]
    return EXITS["done"]


class Listed(Protocol):
    @property
    def kind(self) -> str: ...

    @property
    def name(self) -> str: ...


@dataclasses.dataclass(frozen=True)
class Decided:
    """What a run decided at its start (§16.4): this fleet's record, each listed machine's marker as read then, by the
    name machines.yml gives it (none for a machine not reached), how the run was asked of each, and whether it named
    any."""

    record: Recorded
    reads: Mapping[str, marker.Absent | marker.Fields | marker.Unreadable]
    asked: Mapping[str, Asked]
    named: bool = True

    @property
    def fleet(self) -> str:
        return self.record.fleet


def kept[T: Listed](decided: Decided | None, targets: Sequence[T]) -> tuple[T, ...]:
    """targets but each listed machine (kind KIND) the run's start did not decide to change or adopt, every one where
    decided is None (a run that decided none); a VM is kept. Raises as party_of and decide_party."""
    going: set[str] = set()
    party = None if decided is None else party_of(decided.record)
    for target in targets:
        if decided is not None and party is not None and target.kind == KIND and target.name in decided.reads:
            read, asked = decided.reads[target.name], decided.asked[target.name]
            decision = decide_party(party, read, asked, machine=target.name, named=decided.named)
            if decision.outcome is not Outcome.REFUSE:
                going.add(target.name)
    return tuple(target for target in targets if target.kind != KIND or target.name in going)


class Keyed(Protocol):
    @property
    def form(self) -> bool: ...

    @property
    def controller(self) -> str | None: ...

    @property
    def own(self) -> bool: ...

    @property
    def fingerprint(self) -> str: ...


def strangers[T: Keyed](named: Iterable[str], lines: Iterable[T], kept: Iterable[str] = ()) -> tuple[T, ...]:
    """Each of lines (guest/keylines.py's KeyLine) in the product's form whose controller is none of named, the
    controllers this fleet's record names, and whose key is neither this computer's nor of kept's fingerprints (those
    vm_ssh_public_keys lists and named's): whose keys a take by typed name of a marker that named a controller offers
    to remove, default no (point 22; review 530's M1)."""
    ours, keep = frozenset(named), frozenset(kept)
    return tuple(
        line
        for line in lines
        if line.form and line.controller not in (None, *ours) and not line.own and line.fingerprint not in keep
    )


class Kind(enum.StrEnum):
    """The kind of party fleet.json's record gives (party_of): a computer, a client of a controller, the controller."""

    COMPUTER = "computer"
    CLIENT = "client"
    CONTROLLER = "controller"


class Relation(enum.StrEnum):
    """A marker read's row for a party: its record's two values, absent, unreadable, or what differs."""

    EQUAL = "equal"
    ABSENT = "absent"
    UNREADABLE = "unreadable"
    NAMES_CONTROLLER = "names-controller"
    NAMES_NONE = "names-none"
    NAMES_OTHER = "names-other"
    OTHER_FLEET = "other-fleet"
    OTHER_FLEET_CONTROLLER = "other-fleet-controller"
    HANDED_OVER = "handed-over"


SELF = "self"
ANY = "any"
ROOT_SEES = frozenset({"permission", "not-root-only"})
# §16.9
FORMATS = frozenset({1, 2})
CONTROLLED = 2
CONTROL = Line("control", host_flag="")
HEX = frozenset("0123456789abcdef")
FAULT = (
    "error: fleet.json is no record of a party of the fleet ({why}): a fault in this party's own files, which no"
    " machine's marker makes; restore it from your copy of the fleet's folder"
)


class Fault(ValueError):
    """A party's record of a shape no party has, said by FAULT: a fault in its own files, never a machine's."""


class Handing(Protocol):
    @property
    def controller(self) -> str: ...

    @property
    def machines(self) -> tuple[str, ...]: ...


class Recorded(Protocol):
    @property
    def format(self) -> int: ...

    @property
    def fleet(self) -> str: ...

    @property
    def controller(self) -> str: ...

    @property
    def handing_over(self) -> Handing | None: ...

    @property
    def retiring(self) -> Handing | None: ...


def _id(value: object) -> bool:
    return isinstance(value, str) and bool(patterns.full("fleet_id", value))


def _named(listed: object) -> bool:
    from ..fleet import machines

    if not isinstance(listed, frozenset) or not all(isinstance(name, str) for name in listed):
        return False
    return len({name.lower() for name in listed}) == len(listed) and not any(map(machines.name_refusal, listed))


def _finishing(listed: object) -> bool:
    from ..fleet import machines

    return isinstance(listed, frozenset) and machines.finishing(listed)


@dataclasses.dataclass(frozen=True)
class Party:
    """A party of the fleet: its kind, the fleet's ID, its record's controller (none or an ID), during a hand-over
    (card J15) the controller it goes to and the machines still to hand over, at least one once the record names that
    controller, and during a retire (card J16) the retired controller and the machines still to finish, at least one, a
    VM's among them. Fault for any other shape."""

    kind: Kind
    fleet: str
    controller: str
    handing_over: str = marker.NONE
    to_hand_over: frozenset[str] = frozenset()
    retiring: str = marker.NONE
    to_finish: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        why = ""
        if not isinstance(self.kind, Kind):
            why = "a party is a computer, a client or the controller"
        elif not _id(self.fleet):
            why = "its fleet is no fleet's ID, a lowercase UUID"
        elif self.controller != marker.NONE and not _id(self.controller):
            why = "its controller is neither none nor a controller's ID"
        elif (self.kind is Kind.COMPUTER) != (self.controller == marker.NONE):
            why = "a computer's names no controller, and a client's and the controller's name one"
        elif self.handing_over != marker.NONE and not (
            _id(self.handing_over) and self.controller in (marker.NONE, self.handing_over)
        ):
            why = "a computer hands the fleet over to a controller's ID, and a client goes on handing it to its own"
        elif self.handing_over != marker.NONE and self.kind is Kind.CONTROLLER:
            why = "the controller hands no fleet over"
        elif not _named(self.to_hand_over):
            why = "a hand-over lists the machines still to hand over, by their names"
        elif self.handing_over == marker.NONE and self.to_hand_over:
            why = "machines are still to hand over only during a hand-over"
        elif self.kind is Kind.CLIENT and self.handing_over != marker.NONE and not self.to_hand_over:
            why = "a client keeps a hand-over only with a machine still to hand over"
        elif self.retiring != marker.NONE and not (
            _id(self.retiring) and self.retiring not in (self.controller, self.handing_over)
        ):
            why = "a retire names a controller's ID, never the party's own controller or the one it hands over to"
        elif not _finishing(self.to_finish) or (self.retiring == marker.NONE) != (not self.to_finish):
            why = "a retire lists the machines still to finish by their names, at least one, and only a retire does"
        if why:
            raise Fault(FAULT.format_map({"why": why}))


def party_of(record: Recorded, *, own: str | None = None) -> Party:
    """The party fleet.json's record gives: a computer where it names no controller, else a client of the one it
    names, or that controller where own, this program's ID where it runs as the controller, is it. Fault for a record
    of a format not in FORMATS, one below CONTROLLED naming a controller, or where the two give no party."""
    form = record.format
    if type(form) is not int or form not in FORMATS:
        raise Fault(FAULT.format_map({"why": "its format is none this program knows"}))
    if form < CONTROLLED and record.controller != marker.NONE:
        raise Fault(FAULT.format_map({"why": f"a record names a controller from format {CONTROLLED}"}))
    handing = record.handing_over
    if handing is not None and form < CONTROLLED:
        raise Fault(FAULT.format_map({"why": f"a record carries a hand-over from format {CONTROLLED}"}))
    over = (marker.NONE, frozenset()) if handing is None else (handing.controller, frozenset(handing.machines))
    retire = record.retiring
    if retire is not None and form < CONTROLLED:
        raise Fault(FAULT.format_map({"why": f"a record carries a retire from format {CONTROLLED}"}))
    left = (marker.NONE, frozenset()) if retire is None else (retire.controller, frozenset(retire.machines))
    if own is None:
        kind = Kind.COMPUTER if record.controller == marker.NONE else Kind.CLIENT
    elif _id(own) and record.controller == own:
        kind = Kind.CONTROLLER
    else:
        raise Fault(FAULT.format_map({"why": "a controller's record names that controller"}))
    return Party(kind, record.fleet, record.controller, *over, *left)


@dataclasses.dataclass(frozen=True)
class PartyDecision:
    """One machine's decision for a party: its row, the outcome, who carries it out (SELF or the controller's ID), the
    question, the token of the read it was made on (ANY: a typed name where root sees otherwise), the sentence, the
    exit status it gives its run."""

    relation: Relation
    outcome: Outcome
    actor: str
    question: Question
    token: str
    sentence: str
    exit: int


def token_of(read: marker.Absent | marker.Fields | marker.Unreadable) -> str:
    """What a read saw, as L20's compare-and-write names it: absent; sha256:<digest> of the bytes read, a marker's
    fields or Unreadable(content); unreadable:<reason> where no byte was read. ValueError for a read of bytes without
    their digest, or a digest on a read of none."""
    if isinstance(read, marker.Absent):
        return "absent"
    reason = read.reason if isinstance(read, marker.Unreadable) else None
    read_bytes, digest = reason in (None, marker.CONTENT), read.digest
    if read_bytes != (isinstance(digest, str) and len(digest) == 64 and set(digest) <= HEX):
        raise ValueError("a read of a marker's bytes carries their SHA-256, and only such a read")
    return f"sha256:{digest}" if read_bytes else f"unreadable:{reason}"


def relation_of(party: Party, read: marker.Absent | marker.Fields | marker.Unreadable) -> Relation:
    """The row read is in for party. Raises as state_of."""
    state_of(party.fleet, read)
    if isinstance(read, marker.Absent):
        return Relation.ABSENT
    if isinstance(read, marker.Unreadable):
        return Relation.UNREADABLE
    if (read.fleet, read.controller) == (party.fleet, party.controller):
        return Relation.EQUAL
    if read.fleet != party.fleet:
        return Relation.OTHER_FLEET if read.controller == marker.NONE else Relation.OTHER_FLEET_CONTROLLER
    if party.controller == marker.NONE:
        return Relation.HANDED_OVER if read.controller == party.handing_over else Relation.NAMES_CONTROLLER
    return Relation.NAMES_NONE if read.controller == marker.NONE else Relation.NAMES_OTHER


COVERS = {
    Asked.TYPED: frozenset(Relation) - {Relation.EQUAL, Relation.HANDED_OVER},
    Asked.YES: frozenset({Relation.ABSENT}),
    Asked.ADOPT: frozenset({Relation.ABSENT, Relation.OTHER_FLEET}),
    Asked.PLAIN: frozenset(),
    Asked.AGENT: frozenset(),
}
PARTY_QUESTIONS = {relation: Question.NAME for relation in Relation} | {
    Relation.EQUAL: Question.NONE,
    Relation.ABSENT: Question.YES,
    Relation.HANDED_OVER: Question.REFUSED,
}
DRIVES = {Kind.CLIENT: "which control VM {rc} drives", Kind.CONTROLLER: "which this control VM, {rc}, drives"}
TO = {Kind.CLIENT: "this fleet's control VM, {rc}", Kind.CONTROLLER: "this control VM, {rc}"}
AT = {Kind.CLIENT: "at a terminal", Kind.CONTROLLER: "at a terminal of a computer enrolled at this control VM"}
PARTY_HELD = {
    Relation.ABSENT: "{m}: it carries no marker, so it is not adopted into this fleet, {rf}, {drives}.",
    Relation.UNREADABLE: "{m}: its marker cannot be read ({why}); this fleet is {rf}, {drives}.",
    Relation.NAMES_NONE: "{m}: its marker says fleet {mf}, controller none: it was not handed over to {to}.",
    Relation.NAMES_OTHER: "{m}: its marker says fleet {mf}, controller {mc}: another control VM holds it; this fleet is"
    " {rf}, {drives}.",
    Relation.OTHER_FLEET: "{m}: its marker says fleet {mf}, controller none, another fleet's; this fleet is {rf},"
    " {drives}.",
    Relation.OTHER_FLEET_CONTROLLER: "{m}: its marker says fleet {mf}, controller {mc}: another fleet's control VM"
    " holds it; this fleet is {rf}, {drives}.",
}
PARTY_WAY = {
    Relation.ABSENT: "to adopt it, run {line} {at} and answer y.",
    Relation.UNREADABLE: "only a person replaces it: run {line} {at} and type {m} when it asks.",
    marker.CONTENT: "a newer release may have written it, so only a person replaces it: run {line} {at} and type {m}"
    " when it asks.",
    Relation.NAMES_NONE: "if it was off during control, run {control} again; to hand this one machine over, run {line}"
    " {at} and type {m} when it asks.",
    Relation.NAMES_OTHER: "to move it to {to}, run {line} {at} and type {m} when it asks.",
    Relation.OTHER_FLEET: "a machine is in one fleet at a time, so taking it takes it from fleet {mf}: to take it into"
    " this fleet, run {line} {at} and type {m} when it asks.",
    Relation.OTHER_FLEET_CONTROLLER: "to take it from that control VM, run {line} {at} and type {m} when it asks.",
}
RETIRED = (
    "if it was off during control, run {control} again at a computer that holds your key; if the fleet retired this"
    " control VM, this copy is out of date and should not run."
)
HANDOVER = (
    " Then it is handed over to control VM {rc}: your key adds its key line, the control VM proves a login, and only"
    " then is its marker written."
)
WRITES_NONE = "This control VM writes no marker: "
PARTY_WHY_NOT = {
    Kind.CLIENT: WHY_NOT,
    Kind.CONTROLLER: {
        Asked.TYPED: WRITES_NONE,
        Asked.YES: WRITES_NONE,
        Asked.ADOPT: WRITES_NONE,
        Asked.PLAIN: "",
        Asked.AGENT: WHY_NOT[Asked.AGENT],
    },
    Kind.COMPUTER: {Asked.TYPED: "A typed name does not take it back: ", **WHY_NOT},
}
HANDED_OVER_HELD = (
    "{m}: its marker says fleet {mf}, controller {mc}: it was handed over to control VM {mc}, to which this computer is"
    " handing the fleet."
)
HANDED_OVER_WAY = "run {control} again to finish the hand-over."
STILL_HELD = "{m}: its marker says fleet {mf}, controller none: it is still to be handed over to {to}."
HANDED = {
    Relation.ABSENT: "{m}: adopted into this fleet, {rf}, and handed over to control VM {rc}: it carried no marker.",
    Relation.UNREADABLE: "{m}: taken into this fleet, {rf}, and handed over to control VM {rc}: its marker could not be"
    " read ({why}).",
    Relation.NAMES_NONE: "{m}: handed over to control VM {rc}: its marker said fleet {mf}, controller none.",
    Relation.NAMES_OTHER: "{m}: handed over to control VM {rc}: its marker said fleet {mf}, controller {mc}.",
    Relation.OTHER_FLEET: "{m}: taken into this fleet, {rf}, and handed over to control VM {rc}: its marker said fleet"
    " {mf}, controller none.",
    Relation.OTHER_FLEET_CONTROLLER: "{m}: taken into this fleet, {rf}, and handed over to control VM {rc}: its marker"
    " said fleet {mf}, controller {mc}.",
}


def _at(text: str, kind: Kind) -> str:
    return text.replace("{drives}", DRIVES[kind]).replace("{to}", TO[kind]).replace("{at}", AT[kind])


def _refusal(held: str, way: str, why_not: str, left: bool, after: str) -> str:
    return f"{held}{LEFT_OUT if left else NOT_CHANGED} {_first_up(why_not + way)}{after}"


PARTY_REFUSED = {
    (kind, way, asked, left): _refusal(
        _at(PARTY_HELD[Relation.UNREADABLE if way == marker.CONTENT else Relation(way)], kind),
        _at(RETIRED if (kind, way) == (Kind.CONTROLLER, Relation.NAMES_NONE) else text, kind),
        PARTY_WHY_NOT[kind][asked],
        left,
        HANDOVER if kind is Kind.CLIENT else "",
    )
    for kind in (Kind.CLIENT, Kind.CONTROLLER)
    for way, text in PARTY_WAY.items()
    for asked in PARTY_WHY_NOT[kind]
    for left in (False, True)
} | {
    (Kind.COMPUTER, Relation.HANDED_OVER, asked, False): _refusal(HANDED_OVER_HELD, HANDED_OVER_WAY, why_not, False, "")
    for asked, why_not in PARTY_WHY_NOT[Kind.COMPUTER].items()
}
STILL_REFUSED = {
    asked: _refusal(_at(STILL_HELD, Kind.CLIENT), HANDED_OVER_WAY, why_not, False, "")
    for asked, why_not in PARTY_WHY_NOT[Kind.CLIENT].items()
}
PARTY_IN_THE_WAY = {
    (kind, why): f"{held}{NOT_CHANGED} " + _at("Remove that by hand, then run {line} {at} and answer y.", kind)
    for kind in (Kind.CLIENT, Kind.CONTROLLER)
    for why, held in IN_THE_WAY_HELD.items()
}


RETIRE = Line("control", {"retire": True}, host_flag="")
RETIRING_HELD = (
    "{m}: its marker says fleet {mf}, controller {mc}, the control VM this fleet retired, and its retire has not"
    " finished it: this computer's record says controller none."
)
RETIRING_WAY = "run {retire} again to finish it, or run {line} at a terminal and type {m} when it asks."
RETIRING_REFUSED = {
    asked: _refusal(RETIRING_HELD, RETIRING_WAY, why_not, False, "")
    for asked, why_not in PARTY_WHY_NOT[Kind.COMPUTER].items()
    if asked is not Asked.TYPED
}
FINISHED = (
    "{m}: taken back from control VM {mc}, which this fleet retired (its name typed), into this fleet, {rf}, controller"
    " none: that control VM's key lines are taken out of it. Run {retire} again to close the retire."
)


def finishing(party: Party, read: marker.Absent | marker.Fields | marker.Unreadable, *, machine: str) -> bool:
    """Whether machine is one a computer's retire under way has still to finish (card J16): on its list, its marker
    this fleet's naming the controller it retires. Raises as state_of."""
    state_of(party.fleet, read)
    retired = party.retiring != marker.NONE and read == marker.Fields(party.fleet, party.retiring)
    listed = machine.casefold() in {name.casefold() for name in party.to_finish}
    return party.kind is Kind.COMPUTER and retired and listed


def _token(outcome: Outcome, read: marker.Absent | marker.Fields | marker.Unreadable, asked: Asked) -> str:
    seen = isinstance(read, marker.Unreadable) and read.reason in ROOT_SEES
    return ANY if outcome is Outcome.ADOPT and asked is Asked.TYPED and seen else token_of(read)


def decide_party(
    party: Party,
    read: marker.Absent | marker.Fields | marker.Unreadable,
    asked: Asked,
    *,
    machine: str,
    named: bool = True,
) -> PartyDecision:
    """decide for party: decide's answer for a computer, but a marker naming the controller it hands the fleet to and a
    machine its retire has still to finish (the typed name alone); a client's carried out by its controller, an adopt
    as that machine's hand-over, control again where it is still to hand over; the controller adopts nothing. Raises as
    decide and token_of, TypeError where party is no Party, Unwritten for a way out by control while the verbs' table
    has no row of it, the add-on's."""
    if not isinstance(party, Party):
        raise TypeError("a party's decision takes the Party party_of gives")
    relation, asked, token = relation_of(party, read), Asked(asked), token_of(read)
    retired = finishing(party, read, machine=machine)
    if party.kind is Kind.COMPUTER and relation is not Relation.HANDED_OVER and not retired:
        found = decide(party.fleet, read, asked, machine=machine, named=named)
        token = _token(found.outcome, read, asked)
        return PartyDecision(relation, found.outcome, SELF, found.question, token, found.sentence, found.exit)
    if not named and asked not in (Asked.PLAIN, Asked.AGENT):
        raise ValueError("only a named run asks a question or adopts")
    actor = SELF if party.kind is Kind.COMPUTER else party.controller
    values = {**_values(party.fleet, read, machine), "rc": party.controller, "control": CONTROL, "retire": RETIRE}
    if retired and asked is Asked.TYPED:
        sentence = said(FINISHED, values)
        return PartyDecision(relation, Outcome.ADOPT, actor, Question.NAME, token, sentence, EXITS["done"])
    if retired:
        sentence = said(RETIRING_REFUSED[asked], values)
        status = EXITS["machine_refused"]
        return PartyDecision(relation, Outcome.REFUSE, actor, Question.NAME, token, sentence, status)
    if relation is Relation.EQUAL:
        return PartyDecision(relation, Outcome.CHANGE, actor, Question.NONE, token, "", EXITS["done"])
    if why := _in_the_way(read):
        sentence = said(PARTY_IN_THE_WAY[party.kind, why], values)
        return PartyDecision(
            relation, Outcome.REFUSE, actor, Question.REFUSED, token, sentence, EXITS["machine_refused"]
        )
    if party.kind is Kind.CLIENT and relation in COVERS[asked]:
        token, sentence = _token(Outcome.ADOPT, read, asked), said(HANDED[relation], values)
        return PartyDecision(relation, Outcome.ADOPT, actor, PARTY_QUESTIONS[relation], token, sentence, EXITS["done"])
    left = relation is Relation.ABSENT and not named
    question = PARTY_QUESTIONS[relation] if party.kind is Kind.CLIENT else Question.REFUSED
    way = marker.CONTENT if isinstance(read, marker.Unreadable) and read.reason == marker.CONTENT else relation
    still = party.kind is Kind.CLIENT and relation is Relation.NAMES_NONE and machine in party.to_hand_over
    sentence = said(STILL_REFUSED[asked] if still else PARTY_REFUSED[party.kind, way, asked, left], values)
    status = EXITS["left_out" if left else "machine_refused"]
    return PartyDecision(relation, Outcome.REFUSE, actor, question, token, sentence, status)
