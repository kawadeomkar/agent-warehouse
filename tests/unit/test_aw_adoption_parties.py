"""The decision for every party (lib/claude_vm/engine/adoption.py's decide_party and party_of, card J6a;
docs/architecture/engine.md §16.4): a computer, a client of a controller and the controller, with who carries each
answer out and the token of the read it was made on, beside J6's decide, which it calls unchanged for a computer.

- The table: experiment M-3's 26 rows by its four ways of asking and a fifth, yes, carried as data with the corrections
  N-23 section 13 and the trims make (today's one line, M-3's legacy row, and a malformed marker are J5's unreadable,
  which --adopt never covers; the controller adopts nothing, point 11); every cell's outcome, actor, question, token and
  sentence, a computer's cells J6's own.
- fleet.json's record gives the kind of party; a record of any other shape is a fault in the party's own files; the
  add-on's format, CONTROLLED, names the controller and reads back as written, and this program refuses it by name.
- The token is L20's: the SHA-256 of the bytes J5's read kept, or the reason where none were read, so a marker changed
  between a question and its answer never matches it; any only by the rule, held here, never read from the product.
- The seams the add-on takes up: the format that names a controller waits for every decision to go through decide_party,
  and a way out by control is the printer's line, unwritten until the add-on adds its row (a stand-in row here).
- The exhaustive checks over the three kinds of party, a computer handing the fleet over among them (J15's row), every
  class of marker by every way of asking, runs of three machines and 20,000 fuzzed markers; and the mutants of M-3's
  attack.py and of this card, each caught by the check meant for it.
All in this process: the function is pure.
"""

from __future__ import annotations

import ast
import base64
import dataclasses
import hashlib
import json
import re
from collections.abc import Callable, Iterator
from itertools import product

import pytest
from harness import REPO
from test_aw_adoption import (
    A_Y,
    AGENT,
    ASKS,
    CLASSES,
    FROM_IT,
    IN_THE_WAY,
    LINE,
    NEWER,
    NOT,
    PRINTABLE,
    SCRIPT,
    TO_TAKE,
    C,
    F,
    G,
    M,
    Z,
    _fuzzed,
    _up,
)

from claude_vm.engine import adoption
from claude_vm.engine.adoption import ANY, SELF, Asked, Fault, Kind, Outcome, Party, PartyDecision, Question, Relation
from claude_vm.fleet import paths, record
from claude_vm.guest import marker, remote
from claude_vm.schema import printer, words

NONE = marker.NONE
R, A, CH = Outcome.REFUSE, Outcome.ADOPT, Outcome.CHANGE
DONE, REFUSED, LEFT = 0, 3, 4
ABSENT = marker.Absent()
PERMISSION = marker.Unreadable("permission")
DAY = "2026-12-07"
# The add-on's verb as the printer writes it once its row is in the table: a stand-in row here (the autouse fixture).
CONTROLLING = f"{LINE.split()[0]} control"
CONTROL_ROW = words.Verb(
    "control", "use", "Hand the fleet to a control VM", None, (), (), None, "L20", "fleet", True, "the add-on's"
)
# The rule for any, held here and never read from the product (review 381's high 1).
ROOT = frozenset({"permission", "not-root-only"})


def _marker(fleet: str, controller: str, day: str = DAY) -> bytes:
    return f"adopted as {M} on {day}\nfleet={fleet}\ncontroller={controller}\n".encode()


def _fields(fleet: str, controller: str) -> marker.Fields:
    read = marker.parse(_marker(fleet, controller))
    assert isinstance(read, marker.Fields)
    return read


# Today's one line (M-3's legacy row), a malformed marker, and a newer release's that this one cannot parse.
ONE_LINE = b"adopted by agent-warehouse\n"
MALFORMED = _marker(F, C).replace(b"controller=", b"controller ")
NEWER_BYTES = _marker(F, C) + b"version=2\n"
CONTENT = marker.parse(ONE_LINE)
COMPUTER = Party(Kind.COMPUTER, F, NONE)
HANDING = Party(Kind.COMPUTER, F, NONE, handing_over=C)
CLIENT = Party(Kind.CLIENT, F, C)
CONTROLLER = Party(Kind.CONTROLLER, F, C)
PARTIES = {"a computer": COMPUTER, "a computer handing over": HANDING, "a client": CLIENT, "the controller": CONTROLLER}
PartyDecide = Callable[..., PartyDecision]
Read = marker.Absent | marker.Fields | marker.Unreadable

# M-3's rows, by kind: the marker each stands for, and its outcome by typed, yes, adopt, plain and agent.
ROWS = {
    Kind.COMPUTER: {
        "equal": (_fields(F, NONE), "CCCCC"),
        "absent": (ABSENT, "AAARR"),
        "unreadable": (PERMISSION, "ARRRR"),
        "legacy": (ONE_LINE, "ARRRR"),
        "malformed": (MALFORMED, "ARRRR"),
        "names-controller": (marker.Fields(F, C), "ARRRR"),
        "other-fleet": (marker.Fields(G, NONE), "ARARR"),
        "other-fleet-controller": (marker.Fields(G, C), "ARRRR"),
    },
    Kind.CLIENT: {
        "equal": (marker.Fields(F, C), "CCCCC"),
        "absent": (ABSENT, "AAARR"),
        "unreadable": (PERMISSION, "ARRRR"),
        "legacy": (ONE_LINE, "ARRRR"),
        "malformed": (MALFORMED, "ARRRR"),
        "names-none": (marker.Fields(F, NONE), "ARRRR"),
        "names-other": (marker.Fields(F, Z), "ARRRR"),
        "other-fleet": (marker.Fields(G, NONE), "ARARR"),
        "other-fleet-controller": (marker.Fields(G, Z), "ARRRR"),
    },
}
ROWS[Kind.CONTROLLER] = {
    row: (read, "CCCCC" if row == "equal" else "RRRRR") for row, (read, _) in ROWS[Kind.CLIENT].items()
}
OUTCOMES = {"C": CH, "A": A, "R": R}


def _read(entry: Read | bytes) -> Read:
    """entry as marker.py reads it: bytes parsed, and a read made by hand given the bytes this file makes for it."""
    if isinstance(entry, bytes):
        return marker.parse(entry)
    if isinstance(entry, marker.Fields) and entry.digest is None:
        return _fields(entry.fleet, entry.controller)
    if entry == CONTENT and entry.digest is None:
        return CONTENT
    return entry


def _token(entry: Read | bytes) -> str:
    """The token of a read of entry, from the bytes this file made for it: L20's, a SHA-256 of the bytes read."""
    if isinstance(entry, bytes):
        return f"sha256:{hashlib.sha256(entry).hexdigest()}"
    if isinstance(entry, marker.Fields):
        return _token(_marker(entry.fleet, entry.controller))
    if entry == CONTENT:
        return _token(ONE_LINE)
    return "absent" if isinstance(entry, marker.Absent) else f"unreadable:{entry.reason}"


# Every class of J6's markers, as marker.py reads them (with the bytes' digest), and this fleet with another controller.
KINDS = {name: _read(read) for name, read in CLASSES.items()} | {"this fleet, another controller": _fields(F, Z)}


@pytest.fixture(autouse=True)
def _control_s_row(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(words.VERBS, "control", CONTROL_ROW)


DRIVEN = f"which control VM {C} drives"
HERE = f"which this control VM, {C}, drives"
ENROLLED = "at a terminal of a computer enrolled at this control VM"
HANDOVER = (
    f" Then it is handed over to control VM {C}: your key adds its key line, the control VM proves a login, and only"
    " then is its marker written."
)
WRITES_NONE = "This control VM writes no marker: "
WHY_NOT = {
    Kind.CLIENT: {Asked.YES: A_Y, Asked.ADOPT: SCRIPT, Asked.PLAIN: "", Asked.AGENT: AGENT},
    Kind.CONTROLLER: {
        Asked.TYPED: WRITES_NONE,
        Asked.YES: WRITES_NONE,
        Asked.ADOPT: WRITES_NONE,
        Asked.PLAIN: "",
        Asked.AGENT: AGENT,
    },
}


def _held(drives: str, to: str) -> dict[str, str]:
    return {
        "absent": f"pi: it carries no marker, so it is not adopted into this fleet, {F}, {drives}.",
        "unreadable": f"pi: its marker cannot be read (permission); this fleet is {F}, {drives}.",
        "legacy": f"pi: its marker cannot be read (content); this fleet is {F}, {drives}.",
        "malformed": f"pi: its marker cannot be read (content); this fleet is {F}, {drives}.",
        "names-none": f"pi: its marker says fleet {F}, controller none: it was not handed over to {to}.",
        "names-other": f"pi: its marker says fleet {F}, controller {Z}: another control VM holds it; this fleet is {F},"
        f" {drives}.",
        "other-fleet": f"pi: its marker says fleet {G}, controller none, another fleet's; this fleet is {F}, {drives}.",
        "other-fleet-controller": f"pi: its marker says fleet {G}, controller {Z}: another fleet's control VM holds it;"
        f" this fleet is {F}, {drives}.",
    }


def _ways(at: str, to: str) -> dict[str, str]:
    return {
        "absent": f"to adopt it, run {LINE} {at} and answer y.",
        "unreadable": f"only a person replaces it: run {LINE} {at} and type pi when it asks.",
        "legacy": NEWER.replace("at a terminal", at),
        "malformed": NEWER.replace("at a terminal", at),
        "names-none": f"if it was off during control, run {CONTROLLING} again; to hand this one machine over, run"
        f" {LINE} {at} and type pi when it asks.",
        "names-other": f"to move it to {to}, run {LINE} {at} and type pi when it asks.",
        "other-fleet": TO_TAKE.replace("at a terminal", at),
        "other-fleet-controller": FROM_IT.replace("at a terminal", at),
    }


HELD = {
    Kind.CLIENT: _held(DRIVEN, f"this fleet's control VM, {C}"),
    Kind.CONTROLLER: _held(HERE, f"this control VM, {C}"),
}
WAYS = {
    Kind.CLIENT: _ways("at a terminal", f"this fleet's control VM, {C}"),
    Kind.CONTROLLER: {
        **_ways(ENROLLED, f"this control VM, {C}"),
        "names-none": f"if it was off during control, run {CONTROLLING} again at a computer that holds your key; if the"
        " fleet retired this control VM, this copy is out of date and should not run.",
    },
}
TAKEN = {
    "absent": f"pi: adopted into this fleet, {F}, and handed over to control VM {C}: it carried no marker.",
    "unreadable": f"pi: taken into this fleet, {F}, and handed over to control VM {C}: its marker could not be read"
    " (permission).",
    "legacy": f"pi: taken into this fleet, {F}, and handed over to control VM {C}: its marker could not be read"
    " (content).",
    "malformed": f"pi: taken into this fleet, {F}, and handed over to control VM {C}: its marker could not be read"
    " (content).",
    "names-none": f"pi: handed over to control VM {C}: its marker said fleet {F}, controller none.",
    "names-other": f"pi: handed over to control VM {C}: its marker said fleet {F}, controller {Z}.",
    "other-fleet": f"pi: taken into this fleet, {F}, and handed over to control VM {C}: its marker said fleet {G},"
    " controller none.",
    "other-fleet-controller": f"pi: taken into this fleet, {F}, and handed over to control VM {C}: its marker said"
    f" fleet {G}, controller {Z}.",
}


def _expected(kind: Kind, row: str, asked: Asked, outcome: Outcome) -> tuple[Question, str, str, int]:
    """A cell's question, token, sentence and exit status, as the rows above and the rule say them."""
    entry = ROWS[kind][row][0]
    read, shown = _read(entry), _token(entry)
    if kind is Kind.COMPUTER:
        j6 = adoption.decide(F, read, asked, machine=M)
        token = ANY if outcome is A and read == PERMISSION and asked is Asked.TYPED else shown
        return j6.question, token, j6.sentence, j6.exit
    if row == "equal":
        return Question.NONE, shown, "", DONE
    question = Question.YES if row == "absent" else Question.NAME
    if kind is Kind.CONTROLLER:
        question = Question.REFUSED
    if outcome is A:
        return question, ANY if read == PERMISSION and asked is Asked.TYPED else shown, TAKEN[row], DONE
    after = HANDOVER if kind is Kind.CLIENT else ""
    sentence = HELD[kind][row] + NOT + _up(WHY_NOT[kind][asked] + WAYS[kind][row]) + after
    return question, shown, sentence, REFUSED


def test_the_table_cell_by_cell() -> None:
    # M-3's 104 cells and the column yes: 26 rows by five ways of asking, named; a computer's cells are J6's, cell for
    # cell, and carried out by itself, a client's and the controller's by the controller.
    cells = 0
    for kind, rows in ROWS.items():
        party = {Kind.COMPUTER: COMPUTER, Kind.CLIENT: CLIENT, Kind.CONTROLLER: CONTROLLER}[kind]
        for row, (read, outcomes) in rows.items():
            for asked, letter in zip(Asked, outcomes, strict=True):
                cells += 1
                outcome = OUTCOMES[letter]
                found = adoption.decide_party(party, _read(read), asked, machine=M)
                actor = SELF if kind is Kind.COMPUTER else C
                said = (found.outcome, found.actor, found.question, found.token, found.sentence, found.exit)
                assert said == (outcome, actor, *_expected(kind, row, asked, outcome)), (kind, row, asked)
    assert cells == 130 and [len(rows) for rows in ROWS.values()] == [8, 9, 9]


def test_the_rows_carry_m3_s_relations_and_j6_s_rule_for_a_client() -> None:
    # Each row is M-3's relation, legacy and malformed J5's unreadable; a client's rule is J6's for the same state.
    for kind, rows in ROWS.items():
        party = {Kind.COMPUTER: COMPUTER, Kind.CLIENT: CLIENT, Kind.CONTROLLER: CONTROLLER}[kind]
        for row, (read, _) in rows.items():
            want = "unreadable" if row in ("legacy", "malformed") else row
            assert adoption.relation_of(party, _read(read)) == Relation(want), (kind, row)
    assert adoption.COVERS == {
        asked: frozenset(
            relation
            for relation in Relation
            if relation not in (Relation.EQUAL, Relation.HANDED_OVER) and _state(relation) in covered
        )
        for asked, covered in adoption.COVERED.items()
    }


def _state(relation: Relation) -> adoption.State:
    return {
        Relation.ABSENT: adoption.State.ABSENT,
        Relation.UNREADABLE: adoption.State.UNREADABLE,
        Relation.OTHER_FLEET: adoption.State.OTHER,
    }.get(relation, adoption.State.CONTROLLER)


def test_a_marker_naming_the_controller_a_computer_hands_the_fleet_to_is_refused_whatever_was_asked() -> None:
    # J15's row: the way out is control run again, never the typed name, which would undo that machine's hand-over;
    # every other marker is decided for that computer as J6 decides.
    held = f"pi: its marker says fleet {F}, controller {C}: it was handed over to control VM {C}, to which this"
    why = {Asked.TYPED: "A typed name does not take it back: ", Asked.YES: A_Y, Asked.ADOPT: SCRIPT}
    for asked, named in ASKS:
        found = adoption.decide_party(HANDING, _fields(F, C), asked, machine=M, named=named)
        again = f"run {CONTROLLING} again to finish the hand-over."
        way = _up(why.get(asked, AGENT if asked is Asked.AGENT else "") + again)
        sentence = held + " computer is handing the fleet." + NOT + way
        assert (found.relation, found.outcome, found.actor, found.question) == (
            Relation.HANDED_OVER,
            R,
            SELF,
            Question.REFUSED,
        )
        assert (found.token, found.sentence, found.exit) == (_token(_marker(F, C)), sentence, REFUSED), asked
    for (name, read), (asked, named) in product(KINDS.items(), ASKS):
        if read != marker.Fields(F, C):
            found = adoption.decide_party(HANDING, read, asked, machine=M, named=named)
            j6 = adoption.decide(F, read, asked, machine=M, named=named)
            assert (found.outcome, found.question, found.sentence, found.exit) == (
                j6.outcome,
                j6.question,
                j6.sentence,
                j6.exit,
            ), name


def test_what_stands_in_the_marker_s_way_is_refused_at_every_party_and_a_run_with_no_names_leaves_out_alone() -> None:
    where = "/var/lib/agent-warehouse/adopted"
    held = {
        IN_THE_WAY[0]: f"pi: a directory stands where its marker goes, {where}; this fleet is {F}.",
        IN_THE_WAY[1]: f"pi: something that is not a folder stands on the way to its marker, {where}; this fleet is"
        f" {F}.",
    }
    for (party, at), (read, asked, named) in product(
        ((CLIENT, "at a terminal"), (CONTROLLER, ENROLLED)), product(IN_THE_WAY, Asked, (True,))
    ):
        found = adoption.decide_party(party, read, asked, machine=M, named=named)
        sentence = held[read] + NOT + f"Remove that by hand, then run {LINE} {at} and answer y."
        assert (found.outcome, found.question, found.sentence, found.exit) == (R, Question.REFUSED, sentence, REFUSED)
    for party, (name, read), asked in product((CLIENT, CONTROLLER), KINDS.items(), (Asked.PLAIN, Asked.AGENT)):
        found = adoption.decide_party(party, read, asked, machine=M, named=False)
        named = adoption.decide_party(party, read, asked, machine=M)
        if read == ABSENT:
            left = named.sentence.replace(NOT, " Left out of this run: nothing was changed on it. ")
            assert (found.outcome, found.sentence, found.exit) == (R, left, LEFT), name
        else:
            assert found == named, (name, asked)
    for party, asked in product(PARTIES.values(), (Asked.TYPED, Asked.YES, Asked.ADOPT)):
        with pytest.raises(ValueError):
            adoption.decide_party(party, ABSENT, asked, machine=M, named=False)


# ---------------------------------------------------------------- the party's record ----


@dataclasses.dataclass(frozen=True)
class Recorded:
    format: object
    fleet: str
    controller: str


def test_the_record_gives_the_kind_of_party_and_any_other_shape_is_a_fault_of_the_party_s_own() -> None:
    first = record.first(F)
    named = record.FleetRecord(record.CONTROLLED, F, record.KNOWN, C)
    assert (first.controller, record.FORMAT, record.CONTROLLED) == (NONE, 1, 2)
    assert adoption.party_of(first) == COMPUTER
    assert adoption.party_of(named) == CLIENT
    assert adoption.party_of(named, own=C) == CONTROLLER
    for given, own in ((first, C), (named, Z), (named, C.upper()), (first, NONE)):
        with pytest.raises(Fault, match=r"\Aerror: fleet\.json is no record of a party of the fleet \("):
            adoption.party_of(given, own=own)
    for kind, fleet, controller, handing_over in (
        ("client", F, C, NONE),
        (Kind.COMPUTER, F.upper(), NONE, NONE),
        (Kind.COMPUTER, F, C, NONE),
        (Kind.CLIENT, F, NONE, NONE),
        (Kind.CONTROLLER, F, NONE, NONE),
        (Kind.CLIENT, F, "None", NONE),
        (Kind.CLIENT, F, C, C),
        (Kind.CONTROLLER, F, C, Z),
        (Kind.COMPUTER, F, NONE, "none "),
    ):
        with pytest.raises(Fault, match="a fault in this party's own files"):
            Party(kind, fleet, controller, handing_over)  # type: ignore[arg-type]
    for fields in ((1, F, record.KNOWN, C), (2, F, record.KNOWN, "None"), (2, F, record.KNOWN, C.upper())):
        with pytest.raises(ValueError):
            record.FleetRecord(*fields)  # type: ignore[arg-type]
    for given in (
        Recorded(3, F, NONE),
        Recorded(0, F, NONE),
        Recorded("1", F, NONE),
        Recorded(True, F, NONE),
        Recorded(1, F, C),
    ):
        with pytest.raises(Fault, match="a fault in this party's own files"):
            adoption.party_of(given)  # type: ignore[arg-type]
    assert (adoption.party_of(Recorded(1, F, NONE)), adoption.party_of(Recorded(2, F, C))) == (COMPUTER, CLIENT)
    assert adoption.FORMATS == {1, record.CONTROLLED} and (adoption.CONTROLLED, record.FORMAT) == (record.CONTROLLED, 1)
    for given in (named, {"fleet": F, "controller": C}):
        with pytest.raises(TypeError):
            adoption.decide_party(given, ABSENT, Asked.PLAIN, machine=M)  # type: ignore[arg-type]


def test_the_add_on_s_format_names_the_controller_reads_back_as_written_and_is_refused_here_by_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The add-on raises FORMAT to CONTROLLED, and nothing else changes: the record is written with its controller, read
    # back equal, and raised with it kept. This program, at FORMAT 1, refuses that record by name.
    where = paths.home(REPO)
    found = record.path(where)
    with monkeypatch.context() as patched:
        patched.setattr(record, "FORMAT", record.CONTROLLED)
        lower = record.FleetRecord(record.CONTROLLED, F, {**record.KNOWN, "vault": 1}, C)
        record.write(where, lower)
        assert json.loads(found.read_text())["controller"] == C and record.read(where) == lower
        assert record.raised(where) == dataclasses.replace(lower, stores=record.KNOWN) == record.read(where)
        found.write_text(json.dumps({"format": 1, "fleet": F, "stores": dict(record.KNOWN), "controller": NONE}))
        with pytest.raises(record.Unreadable, match="record of format 1: it holds a field that one has not"):
            record.read(where)
        found.write_text(json.dumps({"format": 2, "fleet": F, "stores": dict(record.KNOWN)}))
        with pytest.raises(record.Unreadable, match="it names no controller"):
            record.read(where)
    with pytest.raises(record.Newer, match=r"its record \(fleet\.json\) in format 2, where this program reads 1"):
        record.read(where)
    found.write_text(json.dumps({"format": 1, "fleet": F, "stores": dict(record.KNOWN), "controller": NONE}))
    with pytest.raises(record.Unreadable, match="it holds a field that one has not"):
        record.read(where)
    found.unlink()
    record.write(where, record.first(F))
    assert "controller" not in json.loads(found.read_text()) and record.read(where) == record.first(F)


# ---------------------------------------------------------------- the exhaustive checks ----


def _cells(decide: PartyDecide) -> Iterator[tuple[str, Party, Read, Asked, PartyDecision]]:
    for (pname, party), (name, read), (asked, named) in product(PARTIES.items(), KINDS.items(), ASKS):
        decision = decide(party, read, asked, machine=M, named=named)
        yield f"{pname} / {name} / {asked} / {named}", party, read, asked, decision


def _admitted(decide: PartyDecide) -> list[str]:
    """Each cell that lets a run further than the rule: a change but on an exact match of the party's two values, an
    adoption by an agent or a plain run, --adopt or a y past what it covers, an adoption at the controller itself."""
    found = []
    for where, party, read, asked, decision in _cells(decide):
        exact = isinstance(read, marker.Fields) and (read.fleet, read.controller) == (party.fleet, party.controller)
        covered = read == ABSENT or (
            isinstance(read, marker.Fields) and read.fleet != party.fleet and read.controller == NONE
        )
        for fault, broken in (
            ("a change but on an exact match", (decision.outcome is CH) != exact),
            ("an adoption with no one and no --adopt", decision.outcome is A and asked in (Asked.AGENT, Asked.PLAIN)),
            ("--adopt past what it covers", decision.outcome is A and asked is Asked.ADOPT and not covered),
            ("a y past an absent marker", decision.outcome is A and asked is Asked.YES and read != ABSENT),
            ("an adoption at the controller itself", decision.outcome is A and party.kind is Kind.CONTROLLER),
        ):
            if broken:
                found.append(f"{fault}: {where}")
    return found


def _past_a_controller(decide: PartyDecide) -> list[str]:
    """Each cell where a run with no person or an agent's tool is not refused at an unreadable marker or one naming a
    controller the party's record does not."""
    return [
        where
        for where, party, read, asked, decision in _cells(decide)
        if asked in (Asked.PLAIN, Asked.ADOPT, Asked.AGENT)
        and (
            isinstance(read, marker.Unreadable)
            or (
                isinstance(read, marker.Fields)
                and read.controller != NONE
                and (read.fleet, read.controller) != (party.fleet, party.controller)
            )
        )
        and decision.outcome is not R
    ]


def _carried(decide: PartyDecide) -> list[str]:
    """Each cell whose actor is not its kind's (itself for a computer, its controller for a client and the controller),
    or whose token is not the read's (any, for a typed name's adoption after a read root sees otherwise, alone)."""
    found = []
    for where, party, read, asked, decision in _cells(decide):
        actor = SELF if party.kind is Kind.COMPUTER else party.controller
        root = isinstance(read, marker.Unreadable) and read.reason in ROOT
        token = ANY if decision.outcome is A and asked is Asked.TYPED and root else _token(read)
        if decision.actor != actor:
            found.append(f"an actor not the kind's: {where}")
        if decision.token != token:
            found.append(f"a token not the read's: {where}")
    return found


def test_only_an_exact_match_changes_only_a_person_or_adopt_adopts_and_the_controller_adopts_nothing() -> None:
    assert _admitted(adoption.decide_party) == []


def test_no_unattended_run_and_no_agent_gets_past_another_controller_s_marker_or_an_unreadable_one() -> None:
    assert _past_a_controller(adoption.decide_party) == []


def test_the_kind_of_party_decides_who_carries_an_answer_out_and_the_token_is_the_read_s() -> None:
    assert _carried(adoption.decide_party) == []
    assert adoption.decide_party(COMPUTER, PERMISSION, Asked.TYPED, machine=M).token == ANY
    assert adoption.decide_party(CLIENT, marker.Unreadable("not-root-only"), Asked.TYPED, machine=M).token == ANY
    for party, reason in product((COMPUTER, CLIENT), sorted(marker.REASONS)):
        found = adoption.decide_party(party, marker.Unreadable(reason), Asked.TYPED, machine=M)
        assert (found.token == ANY) is (reason in ROOT and found.outcome is A), (party.kind, reason)


def test_the_token_is_the_sha_256_of_the_bytes_read_and_the_reason_only_where_none_were_read() -> None:
    for data in (_marker(F, NONE), _marker(F, C), ONE_LINE, MALFORMED, NEWER_BYTES):
        line = {"state": "present", "data": base64.b64encode(data).decode("ascii")}
        read = marker.read_outcome(remote.Answer(0, (line,), ""))
        assert isinstance(read, marker.Fields | marker.Unreadable), data
        assert read.digest == marker.parse(data).digest == hashlib.sha256(data).hexdigest(), data
        assert adoption.token_of(read) == _token(data), data
    assert adoption.token_of(marker.read_outcome(remote.Answer(0, ({"state": "absent"},), ""))) == "absent"
    for reason in sorted(marker.REASONS):
        read = marker.read_outcome(remote.Answer(0, ({"state": "unreadable", "reason": reason},), ""))
        assert adoption.token_of(read) == f"unreadable:{reason}", reason
    for made in (
        marker.Fields(F, NONE),
        marker.Unreadable(marker.CONTENT),
        marker.Fields(F, NONE, "f" * 63),
        marker.Fields(F, NONE, "F" * 64),
        marker.Unreadable("link", "f" * 64),
    ):
        with pytest.raises(ValueError, match="carries their SHA-256"):
            adoption.token_of(made)


# What stands at the marker's name when it is read, by the bytes this file makes, or a read of none.
STANDS: dict[str, Read | bytes] = {
    "absent": ABSENT,
    "this fleet's": _marker(F, NONE),
    "this fleet's, another day": _marker(F, NONE, "2026-12-08"),
    "a controller's": _marker(F, C),
    "another fleet's": _marker(G, NONE),
    "today's one line": ONE_LINE,
    "a malformed one": MALFORMED,
    "a newer release's": NEWER_BYTES,
    "unreadable (permission)": PERMISSION,
    "unreadable (link)": marker.Unreadable("link"),
}


def test_a_marker_changed_between_its_question_and_the_answer_never_matches_the_decision_s_token() -> None:
    # L20's compare-and-write sends the decision's token and writes only where its own read then gives the same: in
    # each reading, a marker changed after the question gives another; any alone, a typed name's after a read root sees
    # otherwise, compares nothing (the writer's to say).
    for party, (asked, named) in product(PARTIES.values(), ASKS):
        for (before, shown), (after, now) in product(STANDS.items(), repeat=2):
            decision = adoption.decide_party(party, _read(shown), asked, machine=M, named=named)
            if decision.token == ANY:
                assert isinstance(shown, marker.Unreadable) and shown.reason in ROOT and asked is Asked.TYPED, before
                continue
            matches = decision.token == adoption.token_of(_read(now))
            assert matches is (before == after), (party.kind, asked, before, after)


def test_every_refusal_has_a_way_out_for_a_person_and_the_question_is_the_party_s() -> None:
    # A command the printer writes, with the answer at a terminal; control run again where a hand-over is under way or a
    # client's machine was not handed over. A typed name is refused only at the controller itself, which has no
    # terminal, on J15's row, and where something stands in the marker's way.
    for where, party, read, asked, decision in _cells(adoption.decide_party):
        exact = isinstance(read, marker.Fields) and (read.fleet, read.controller) == (party.fleet, party.controller)
        handed = party.handing_over != NONE and read == marker.Fields(F, party.handing_over)
        refused = read in IN_THE_WAY or handed or (party.kind is Kind.CONTROLLER and not exact)
        want = Question.NONE if exact else Question.REFUSED if refused else adoption.PARTY_QUESTIONS[decision.relation]
        assert decision.question is want and (want is not Question.YES or read == ABSENT), where
        if decision.outcome is not R:
            continue
        assert asked is not Asked.TYPED or refused, where
        way = decision.sentence.partition(" on it. ")[2]
        assert (LINE in way and " and " in way) or f"run {CONTROLLING} again" in way.lower(), where


def test_a_computer_s_cells_are_j6_s_cell_for_cell() -> None:
    for (name, read), (asked, named) in product(KINDS.items(), ASKS):
        found = adoption.decide_party(COMPUTER, read, asked, machine=M, named=named)
        j6 = adoption.decide(F, read, asked, machine=M, named=named)
        assert (found.outcome, found.question, found.sentence, found.exit) == (
            j6.outcome,
            j6.question,
            j6.sentence,
            j6.exit,
        ), (name, asked, named)


def _runs(make: Callable[[], PartyDecide]) -> list[str]:
    """Each run of three machines where a machine is decided otherwise than alone, or the party changed."""
    reads = [ABSENT, _fields(F, NONE), _fields(F, C), _fields(F, Z), _fields(G, NONE)]
    reads += [marker.Unreadable("fifo"), IN_THE_WAY[0]]
    sets = [((asked,) * 3, True) for asked in Asked] + [((Asked.PLAIN,) * 3, False)]
    sets += [((Asked.PLAIN, Asked.ADOPT, Asked.AGENT), True), ((Asked.TYPED, Asked.PLAIN, Asked.ADOPT), True)]
    found = []
    for party, triple, (asks, named) in product(PARTIES.values(), product(reads, repeat=3), sets):
        held, decide = dataclasses.replace(party), make()
        each = list(enumerate(zip(triple, asks, strict=True)))
        run = [decide(held, read, asked, machine=f"m{i}", named=named) for i, (read, asked) in each]
        alone = [adoption.decide_party(party, read, asked, machine=f"m{i}", named=named) for i, (read, asked) in each]
        if run != alone or held != party:
            found.append(f"{party.kind} / {triple} / {asks}")
    return found


def test_a_marker_decides_only_the_machine_that_holds_it_and_never_the_party() -> None:
    assert _runs(lambda: adoption.decide_party) == []


def test_a_marker_of_any_bytes_yields_one_outcome_at_every_party_and_no_sentence_holds_a_byte_of_it() -> None:
    # The decision is a function of the read alone, so each read the 20,000 fuzzed markers parse to is decided once.
    reads: dict[Read, bytes] = {}
    for data in _fuzzed():
        reads.setdefault(marker.parse(data), data)
    assert sum(isinstance(read, marker.Fields) for read in reads) >= 8
    for (read, data), party, (asked, named) in product(reads.items(), PARTIES.values(), ASKS):
        found = adoption.decide_party(party, read, asked, machine=M, named=named)
        assert found.outcome in Outcome and set(found.sentence) <= PRINTABLE and found.token == _token(data), read
        if isinstance(read, marker.Fields):
            ids = {F, C, *vars(read).values()}
            assert set(re.findall(r"[0-9A-Za-z]+(?:-[0-9A-Za-z]+){4}", found.sentence)) <= ids, read
            continue
        same = adoption.decide_party(party, CONTENT, asked, machine=M, named=named)
        assert dataclasses.replace(found, token=same.token) == same, read


# ---------------------------------------------------------------- the seams the add-on takes up ----

# The workflows that decide a listed machine, by module under lib/claude_vm and function.
DECIDERS = {"engine/deploy.py": "adopting", "engine/adoption.py": "kept"}
ROUTED = (
    "from the format that names a controller (record.CONTROLLED), every decision of a listed machine goes through"
    " party_of and decide_party, never J6's decide, which reads a client's record as a computer's: raise record.FORMAT"
    " in the change that routes deploy's adopting and adoption.kept so (review 381's finding 2)"
)


def _called(where: str, function: str) -> set[str]:
    tree = ast.parse((REPO / "lib" / "claude_vm" / where).read_text())
    found = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == function
    ]
    assert len(found) == 1, (where, function)
    return {
        node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id
        for node in ast.walk(found[0])
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute | ast.Name)
    }


def test_the_format_that_names_a_controller_waits_for_every_decision_to_go_through_decide_party() -> None:
    calls = {f"{where}:{function}": _called(where, function) for where, function in DECIDERS.items()}
    unrouted = sorted(
        name for name, called in calls.items() if "decide" in called or not {"party_of", "decide_party"} <= called
    )
    assert record.FORMAT < record.CONTROLLED or unrouted == [], f"{ROUTED}: {unrouted}"


def test_a_way_out_by_control_is_the_printer_s_line_and_unwritten_until_the_add_on_adds_its_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    found = adoption.decide_party(HANDING, _fields(F, C), Asked.TYPED, machine=M)
    assert f": run {CONTROLLING} again to finish the hand-over." in found.sentence
    source = (REPO / "lib" / "claude_vm" / "engine" / "adoption.py").read_text()
    assert re.findall(r"\brun control\b", source, re.IGNORECASE) == []
    monkeypatch.delitem(words.VERBS, "control")
    with pytest.raises(printer.Unwritten):
        adoption.decide_party(HANDING, _fields(F, C), Asked.TYPED, machine=M)
    assert adoption.decide_party(CLIENT, ABSENT, Asked.PLAIN, machine=M).outcome is R


# ---------------------------------------------------------------- the mutants ----


def _when(change: Callable[[Party, Read, Asked, PartyDecision], PartyDecision | None]) -> PartyDecide:
    def mutant(party: Party, read: Read, asked: Asked, **given: object) -> PartyDecision:
        found = adoption.decide_party(party, read, asked, **given)  # type: ignore[arg-type]
        return change(party, read, Asked(asked), found) or found

    return mutant


MUTANTS = {
    "a typed name at a client that rewrites the marker alone": (
        _when(
            lambda party, read, asked, found: (
                dataclasses.replace(found, actor=SELF) if party.kind is Kind.CLIENT and found.outcome is A else None
            )
        ),
        _carried,
    ),
    "a typed name's decision carrying any after a readable read": (
        _when(
            lambda party, read, asked, found: (
                dataclasses.replace(found, token=ANY) if asked is Asked.TYPED and found.outcome is A else None
            )
        ),
        _carried,
    ),
    "an adopt at the controller itself carried out there": (
        lambda party, read, asked, **given: adoption.decide_party(
            Party(Kind.CLIENT, party.fleet, party.controller) if party.kind is Kind.CONTROLLER else party,
            read,
            asked,
            **given,
        ),
        _admitted,
    ),
}


@pytest.mark.parametrize("name", list(MUTANTS))
def test_each_mutant_is_caught_by_the_check_meant_for_it(name: str) -> None:
    mutant, check = MUTANTS[name]
    assert check(adoption.decide_party) == []
    assert check(mutant) != []


def test_a_decision_that_copies_a_marker_s_values_into_the_record_is_caught_by_the_run_of_three() -> None:
    # M-3's runner that learns: a marker of this fleet naming a controller is copied into the party's record, and the
    # machines after it are decided by the copy.
    def learning() -> PartyDecide:
        def decide(party: Party, read: Read, asked: Asked, **given: object) -> PartyDecision:
            if isinstance(read, marker.Fields) and read.fleet == party.fleet and read.controller != party.controller:
                kind = Kind.COMPUTER if read.controller == NONE else Kind.CLIENT
                object.__setattr__(party, "kind", kind)
                object.__setattr__(party, "controller", read.controller)
            return adoption.decide_party(party, read, asked, **given)  # type: ignore[arg-type]

        return decide

    assert _runs(learning) != []
