"""A listed machine's one decision before any change (cards J6 and J7; docs/architecture/engine.md §16.4): `decide` of
this fleet's ID, the machine's marker as guest/marker.py read it and how the run was asked gives change, adopt or
refuse, the question a terminal asks and the sentence, held to IDs that matched their pattern and the reader's fixed
words; `kept` a changing read's targets by what the run decided at its start (`Decided`); `run_exit` a run's exit
status (words.py's EXITS) of its decisions; `status_line` what status says of the marker."""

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
    "Asked",
    "Decided",
    "Decision",
    "Outcome",
    "Question",
    "State",
    "decide",
    "kept",
    "run_exit",
    "state_of",
    "status_line",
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
    ABSENT = "absent"
    THIS = "this-fleet"
    OTHER = "other-fleet"
    CONTROLLER = "controller"
    UNREADABLE = "unreadable"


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
    State.OTHER: "{m}: taken into this fleet, {rf}: its marker said fleet {mf}, controller none.",
    State.CONTROLLER: "{m}: taken into this fleet, {rf}: its marker said fleet {mf}, controller {mc}.",
    State.UNREADABLE: "{m}: taken into this fleet, {rf}: its marker could not be read ({why}).",
}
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
    State.OTHER: "to take it into this fleet, run {line} at a terminal and type {m} when it asks.",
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
    if read.controller != marker.NONE:
        return State.CONTROLLER
    return State.THIS if read.fleet == fleet else State.OTHER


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
        return Decision(state, Outcome.ADOPT, QUESTIONS[state], said(TAKEN[state], values), EXITS["done"])
    left = state is State.ABSENT and not named
    sentence = said(REFUSED[_way(state, read), asked, left], values)
    return Decision(state, Outcome.REFUSE, QUESTIONS[state], sentence, EXITS["left_out" if left else "machine_refused"])


def status_line(fleet: str, read: marker.Absent | marker.Fields | marker.Unreadable, *, machine: str) -> str | None:
    """status's line for machine: the refusal's sentence up to its way out at a terminal; a directory in the way with
    its way out, which needs none; None where the marker is this fleet's. Raises as decide."""
    state, values = state_of(fleet, read), _values(fleet, read, machine)
    if state is State.THIS:
        return None
    if why := _in_the_way(read):
        return said(IN_THE_WAY_STATUS[why], values)
    return said(HELD[state], values)


def run_exit(decisions: Iterable[Decision], *, failed: int = 0) -> int:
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
    """What a run decided at its start (§16.4): this fleet's ID, each listed machine's marker as read then, by the name
    machines.yml gives it (none for a machine not reached), how the run was asked of each, and whether it named any."""

    fleet: str
    reads: Mapping[str, marker.Absent | marker.Fields | marker.Unreadable]
    asked: Mapping[str, Asked]
    named: bool = True


def kept[T: Listed](decided: Decided | None, targets: Sequence[T]) -> tuple[T, ...]:
    """targets but each listed machine (kind KIND) the run's start did not decide to change or adopt, every one where
    decided is None (a run that decided none); a VM is kept. Raises as decide."""
    going: set[str] = set()
    for target in targets:
        if decided is not None and target.kind == KIND and target.name in decided.reads:
            read, asked = decided.reads[target.name], decided.asked[target.name]
            decision = decide(decided.fleet, read, asked, machine=target.name, named=decided.named)
            if decision.outcome is not Outcome.REFUSE:
                going.add(target.name)
    return tuple(target for target in targets if target.kind != KIND or target.name in going)
