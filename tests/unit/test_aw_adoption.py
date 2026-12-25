"""A listed machine's one decision before any change (lib/claude_vm/engine/adoption.py, card J6;
docs/architecture/engine/4-engine.md §16.4): five states of its marker by five ways of asking, of one party, a computer
whose fleet names no control VM.

- The table: its cells as data, each cell's outcome, question and sentence held row by row.
- The exhaustive checks, after experiment M-3's attack.py for one party: every class of marker (this fleet's, another
  fleet's, a planted fleet and controller, absent, unreadable for each of the reader's reasons) by every way of asking,
  named and not, and 20,000 fuzzed markers; each property of N-23's point 10 a test of its own.
- The mutants that apply to one party, each caught by the check meant for it.
- Three stand-in machines, their markers read by the helper's verb from folders of the test's own, the middle differing.
- The scans, every name a function reads resolved through its module's imports, a callable handed to a thread counted
  as called: a workflow of engine/ that holds a listed machine past J3's refusal, or writes a marker, calls decide
  before its first change; and no function that reaches a marker's read, itself or through a helper, reaches a write of
  fleet.json through what it calls after it, in any module, but the adopted machines' hand-over (card L20b, its
  functions named in HANDING_OVER, a client's adoption of one machine among them: card L44b). Each names the roads
  it does not follow.
All in this process: the function is pure, and the reader's verb runs as the test's own account.
"""

from __future__ import annotations

import ast
import dataclasses
import datetime
import functools
import os
import random
import re
from collections.abc import Callable, Iterable, Iterator
from itertools import product
from pathlib import Path

import pytest
from harness import REPO

from claude_vm.engine import adoption
from claude_vm.engine.adoption import Asked, Decision, Outcome, Question
from claude_vm.guest import marker, remote
from claude_vm.guest.helper import marker as verb
from claude_vm.schema.words import EXITS

F = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
G = "0b9e8d7c-6f5a-4b3c-9d2e-1f0a9b8c7d6e"
C = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
H = "e4d909c2-90d0-4b56-9b6f-0b4c2d1f5a33"
Z = "c9bf9e57-1685-4c89-bafb-ff5af830be8a"
M = "pi"
LINE = "aw deploy pi"
LIB = REPO / "lib" / "claude_vm"
OWNER = (os.getuid(), os.getgid())
PRINTABLE = frozenset(chr(code) for code in range(0x20, 0x7F))
Decide = Callable[..., Decision]
Read = marker.Absent | marker.Fields | marker.Unreadable

ABSENT = marker.Absent()
THIS = marker.Fields(F, marker.NONE)
OTHER = marker.Fields(G, marker.NONE)
HELD = marker.Fields(F, C)
UNREADABLE = marker.Unreadable("fifo")
DIRECTORY = marker.Unreadable("directory")
# What stands where the marker or its folder goes: a directory, or a file on the folder's path (review 373's low 3).
IN_THE_WAY = (DIRECTORY, marker.Unreadable("not-a-regular-file"))
REASONS = sorted(marker.REASONS | {marker.CONTENT})

# Every class of marker the exhaustive checks decide, H and Z a fleet and a controller only a hostile root writes.
CLASSES = {
    "absent": ABSENT,
    "this fleet": THIS,
    "this fleet, a controller": HELD,
    "another fleet": OTHER,
    "another fleet, a controller": marker.Fields(G, C),
    "a planted fleet": marker.Fields(H, marker.NONE),
    "a planted fleet and controller": marker.Fields(H, Z),
    **{f"unreadable: {reason}": marker.Unreadable(reason) for reason in REASONS},
}
# The ways a run asks, named or not: a run with no names asks nothing and does not adopt.
ASKS = [(asked, True) for asked in Asked] + [(Asked.PLAIN, False), (Asked.AGENT, False)]

ADOPTED = f"pi: adopted into this fleet, {F}: it carried no marker."
NO_MARKER = f"pi: it carries no marker, so it is not adopted into this fleet, {F}."
OTHERS = f"pi: its marker says fleet {G}, controller none, another fleet's; this fleet is {F}."
HOLDS = f"pi: its marker says fleet {F}, controller {C}: a control VM holds it; this fleet is {F}, with no control VM."
CANNOT = f"pi: its marker cannot be read (fifo); this fleet is {F}."
NOT = " Nothing was changed on it. "
TO_ADOPT = f"to adopt it, run {LINE} at a terminal and answer y."
TO_TAKE = (
    f"a machine is in one fleet at a time, so taking it takes it from fleet {G}: to take it into this fleet, run {LINE}"
    " at a terminal and type pi when it asks."
)
FROM_IT = f"to take it from that control VM, run {LINE} at a terminal and type pi when it asks."
ONLY = f"only a person replaces it: run {LINE} at a terminal and type pi when it asks."
NEWER = (
    f"a newer release may have written it, so only a person replaces it: run {LINE} at a terminal and type pi when"
    " it asks."
)
AGENT = "An agent's tool never adopts or takes a machine: "
A_Y = "A y does not take it: "
SCRIPT = "--adopt does not take it: "


def _up(way: str) -> str:
    return way[0].upper() + way[1:]


R, A, CH = Outcome.REFUSE, Outcome.ADOPT, Outcome.CHANGE
DONE, REFUSED, LEFT = EXITS["done"], EXITS["machine_refused"], EXITS["left_out"]
# The table, cell by cell: (the marker, how the run was asked, named) to (outcome, question, sentence, exit status). The
# absent marker's plain and agent cells are two each, a named run's and one with no names.
TABLE = {
    (ABSENT, Asked.TYPED, True): (A, Question.YES, ADOPTED, DONE),
    (ABSENT, Asked.YES, True): (A, Question.YES, ADOPTED, DONE),
    (ABSENT, Asked.ADOPT, True): (A, Question.YES, ADOPTED, DONE),
    (ABSENT, Asked.PLAIN, True): (R, Question.YES, NO_MARKER + NOT + _up(TO_ADOPT), REFUSED),
    (ABSENT, Asked.PLAIN, False): (
        R,
        Question.YES,
        NO_MARKER + " Left out of this run: nothing was changed on it. " + _up(TO_ADOPT),
        LEFT,
    ),
    (ABSENT, Asked.AGENT, True): (R, Question.YES, NO_MARKER + NOT + AGENT + TO_ADOPT, REFUSED),
    (ABSENT, Asked.AGENT, False): (
        R,
        Question.YES,
        NO_MARKER + " Left out of this run: nothing was changed on it. " + AGENT + TO_ADOPT,
        LEFT,
    ),
    **{(THIS, asked, True): (CH, Question.NONE, "", DONE) for asked in Asked},
    (OTHER, Asked.TYPED, True): (
        A,
        Question.NAME,
        f"pi: taken from fleet {G}, no controller (its name typed), into this fleet, {F}.",
        DONE,
    ),
    (OTHER, Asked.YES, True): (R, Question.NAME, OTHERS + NOT + A_Y + TO_TAKE, REFUSED),
    (OTHER, Asked.ADOPT, True): (
        A,
        Question.NAME,
        f"pi: taken from fleet {G}, no controller (--adopt), into this fleet, {F}.",
        DONE,
    ),
    (OTHER, Asked.PLAIN, True): (R, Question.NAME, OTHERS + NOT + _up(TO_TAKE), REFUSED),
    (OTHER, Asked.AGENT, True): (R, Question.NAME, OTHERS + NOT + AGENT + TO_TAKE, REFUSED),
    (HELD, Asked.TYPED, True): (
        A,
        Question.NAME,
        f"pi: taken from fleet {F}, controller {C} (its name typed), into this fleet, {F}, controller none.",
        DONE,
    ),
    (HELD, Asked.YES, True): (R, Question.NAME, HOLDS + NOT + A_Y + FROM_IT, REFUSED),
    (HELD, Asked.ADOPT, True): (R, Question.NAME, HOLDS + NOT + SCRIPT + FROM_IT, REFUSED),
    (HELD, Asked.PLAIN, True): (R, Question.NAME, HOLDS + NOT + _up(FROM_IT), REFUSED),
    (HELD, Asked.AGENT, True): (R, Question.NAME, HOLDS + NOT + AGENT + FROM_IT, REFUSED),
    (UNREADABLE, Asked.TYPED, True): (
        A,
        Question.NAME,
        f"pi: taken into this fleet, {F} (its name typed), from a marker that could not be read (fifo).",
        DONE,
    ),
    (UNREADABLE, Asked.YES, True): (R, Question.NAME, CANNOT + NOT + A_Y + ONLY, REFUSED),
    (UNREADABLE, Asked.ADOPT, True): (R, Question.NAME, CANNOT + NOT + SCRIPT + ONLY, REFUSED),
    (UNREADABLE, Asked.PLAIN, True): (R, Question.NAME, CANNOT + NOT + _up(ONLY), REFUSED),
    (UNREADABLE, Asked.AGENT, True): (R, Question.NAME, CANNOT + NOT + AGENT + ONLY, REFUSED),
}


def test_the_table_cell_by_cell() -> None:
    # Twenty-five cells, five states by five ways of asking, and the run with no names' two of the absent marker.
    assert len(TABLE) == 27 and {(read, asked) for read, asked, _ in TABLE} == set(
        product((ABSENT, THIS, OTHER, HELD, UNREADABLE), Asked)
    )
    for (read, asked, named), (outcome, question, sentence, status) in TABLE.items():
        found = adoption.decide(F, read, asked, machine=M, named=named)
        assert (found.outcome, found.question, found.sentence, found.exit) == (outcome, question, sentence, status), (
            read,
            asked,
            named,
        )


def test_what_stands_in_the_marker_s_way_is_refused_whatever_was_asked_and_named_for_removal_by_hand() -> None:
    # The marker's write refuses a directory at its name and a file on its folder's path (J5, exit 4): no question is
    # asked, a typed name included, and the way out is a person's at a terminal, as an absent marker's is (J7).
    where = "/var/lib/agent-warehouse/adopted"
    held = {
        DIRECTORY: f"pi: a directory stands where its marker goes, {where}; this fleet is {F}.",
        IN_THE_WAY[1]: f"pi: something that is not a folder stands on the way to its marker, {where}; this fleet is"
        f" {F}.",
    }
    way = f" Remove that by hand, then run {LINE} at a terminal and answer y."
    for read, sentence in held.items():
        for asked, named in ASKS:
            found = adoption.decide(F, read, asked, machine=M, named=named)
            said = (found.outcome, found.question, found.sentence, found.exit)
            assert said == (R, Question.REFUSED, sentence + " Nothing was changed on it." + way, REFUSED), read
        assert adoption.status_line(F, read, machine=M) == sentence + way
    # A newer release's marker alone is said to be one: no FIFO, socket or device is.
    assert adoption.decide(F, marker.Unreadable(marker.CONTENT), Asked.PLAIN, machine=M).sentence.endswith(_up(NEWER))
    assert "newer" not in adoption.decide(F, UNREADABLE, Asked.PLAIN, machine=M).sentence


def test_the_four_exit_statuses_are_entries_of_h2_s_table_and_a_run_s_is_its_worst() -> None:
    # Every machine changed or adopted, a machine refused, a machine not reached (G11's any machine failed), and a run
    # with no names that left one out: four numbers, the worst of a run's machines its own.
    assert (EXITS["done"], EXITS["machine_refused"], EXITS["failed"], EXITS["left_out"]) == (0, 3, 2, 4)
    change = adoption.decide(F, THIS, Asked.PLAIN, machine=M)
    refuse = adoption.decide(F, OTHER, Asked.PLAIN, machine=M)
    left = adoption.decide(F, ABSENT, Asked.PLAIN, machine=M, named=False)
    adopt = adoption.decide(F, ABSENT, Asked.YES, machine=M)
    assert [
        adoption.run_exit([change, adopt]),
        adoption.run_exit([]),
        adoption.run_exit([change, left]),
        adoption.run_exit([left, refuse, change]),
        adoption.run_exit([left, refuse, change], failed=1),
        adoption.run_exit([change], failed=2),
    ] == [0, 0, 4, 3, 2, 2]


def test_a_run_with_no_names_leaves_out_only_a_machine_with_no_marker_and_refuses_the_rest() -> None:
    # Another fleet's marker, a controller's and an unreadable one are refused (3) to a run with no names as to a named
    # run, in the same words; only a machine with no marker is left out (4), and this fleet's changes.
    for (name, read), asked in product(CLASSES.items(), (Asked.PLAIN, Asked.AGENT)):
        found = adoption.decide(F, read, asked, machine=M, named=False)
        named = adoption.decide(F, read, asked, machine=M)
        if read == ABSENT:
            assert (found.outcome, found.exit) == (R, LEFT) and "Left out of this run" in found.sentence, name
        elif read == THIS:
            assert (found.outcome, found.exit) == (CH, DONE), name
        else:
            assert found == named and (found.outcome, found.exit) == (R, REFUSED), (name, asked)
            assert "Left out" not in found.sentence and NOT in f"{found.sentence} ", (name, asked)


def test_status_says_the_refusal_s_sentence_up_to_its_way_out_and_nothing_of_this_fleet_s() -> None:
    assert adoption.status_line(F, THIS, machine=M) is None
    for name, read in CLASSES.items():
        line = adoption.status_line(F, read, machine=M)
        if read == THIS:
            continue
        assert line is not None and set(line) <= PRINTABLE, name
        if read not in IN_THE_WAY:
            assert "terminal" not in line and line.endswith("."), name
        refused = adoption.decide(F, read, Asked.PLAIN, machine=M)
        way = f" Remove that by hand, then run {LINE} at a terminal and answer y."
        assert refused.sentence.startswith(line.removesuffix(way)), name


def test_what_is_no_input_of_a_decision_is_refused() -> None:
    # A machine not reached is named and skipped by its workflow first; anything else is the code's own fault.
    with pytest.raises(TypeError):
        adoption.decide(F, marker.NotReached("timeout"), Asked.PLAIN, machine=M)  # type: ignore[arg-type]
    for fleet, read, asked, machine, named in (
        (F.upper(), THIS, Asked.PLAIN, M, True),
        (F, marker.Fields(F.upper(), marker.NONE), Asked.PLAIN, M, True),
        (F, marker.Fields(F, "None"), Asked.PLAIN, M, True),
        (F, marker.Unreadable("\x1b[31mlink"), Asked.PLAIN, M, True),
        (F, THIS, "maybe", M, True),
        (F, THIS, Asked.PLAIN, "pi\nm2: CHANGE", True),
        (F, ABSENT, Asked.YES, M, False),
        (F, ABSENT, Asked.TYPED, M, False),
        (F, ABSENT, Asked.ADOPT, M, False),
    ):
        with pytest.raises(ValueError):
            adoption.decide(fleet, read, asked, machine=machine, named=named)  # type: ignore[arg-type]


# ---------------------------------------------------------------- the exhaustive checks ----


def _cells(decide: Decide) -> Iterator[tuple[str, Read, Asked, bool, Decision]]:
    for (name, read), (asked, named) in product(CLASSES.items(), ASKS):
        yield name, read, asked, named, decide(F, read, asked, machine=M, named=named)


def _admitted(decide: Decide) -> list[str]:
    """Every way decide lets a run further than the rule: a change but on an exact match, an adoption by an agent or
    a plain run, --adopt past what it covers, a y past an absent marker."""
    found = []
    for name, read, asked, _, decision in _cells(decide):
        exact = read == THIS
        where = f"{name} / {asked} -> {decision.outcome}"
        if (decision.outcome is CH) != exact:
            found.append("a change but on an exact match: " + where)
        if decision.outcome is A and asked in (Asked.AGENT, Asked.PLAIN):
            found.append("an adoption with no person and no --adopt: " + where)
        covered = read == ABSENT or (isinstance(read, marker.Fields) and read.fleet != F and read.controller == "none")
        if decision.outcome is A and asked is Asked.ADOPT and not covered:
            found.append("--adopt past what it covers: " + where)
        if decision.outcome is A and asked is Asked.YES and read != ABSENT:
            found.append("a y past an absent marker: " + where)
    return found


def _past_a_controller(decide: Decide) -> list[str]:
    """Each cell where a run with no person (plain, --adopt) or an agent's tool is not refused at a marker that names a
    control VM or cannot be read."""
    return [
        f"{name} / {asked}"
        for name, read, asked, _, decision in _cells(decide)
        if asked in (Asked.PLAIN, Asked.ADOPT, Asked.AGENT)
        and (
            isinstance(read, marker.Unreadable) or (isinstance(read, marker.Fields) and read.controller != marker.NONE)
        )
        and decision.outcome is not R
    ]


def test_only_an_exact_match_changes_and_only_a_person_or_adopt_adopts() -> None:
    assert _admitted(adoption.decide) == []
    assert sum(1 for _ in _cells(adoption.decide)) == len(CLASSES) * len(ASKS)


def test_no_unattended_run_and_no_agent_gets_past_a_controller_s_marker_or_an_unreadable_one() -> None:
    assert _past_a_controller(adoption.decide) == []


def test_every_refusal_has_a_way_out_for_a_person() -> None:
    # A command the printer writes, and the answer to give at a terminal, after a removal by hand where something stands
    # in the marker's way. A typed name, the person's own answer, is refused there alone.
    for name, read, asked, named, decision in _cells(adoption.decide):
        assert decision.question is adoption.QUESTIONS[decision.state] or read in IN_THE_WAY, name
        if decision.outcome is not R:
            continue
        assert asked is not Asked.TYPED or read in IN_THE_WAY, name
        way = decision.sentence.partition(" on it. ")[2]
        assert LINE in way, (name, asked, named)
        assert "at a terminal and" in way, (name, asked)


def _three(make: Callable[[], Decide], triple: tuple, asks: tuple[Asked, ...], named: bool) -> list[Decision]:
    decide = make()
    return [
        decide(F, read, asked, machine=f"m{i}", named=named)
        for i, (read, asked) in enumerate(zip(triple, asks, strict=True))
    ]


def _runs(make: Callable[[], Decide]) -> list[str]:
    """Each run of three machines where a machine is decided otherwise than alone, by a decide made fresh."""
    kinds = [ABSENT, THIS, HELD, OTHER, marker.Fields(H, Z), UNREADABLE, DIRECTORY, marker.Unreadable(marker.CONTENT)]
    sets = [((asked,) * 3, True) for asked in Asked] + [((Asked.PLAIN,) * 3, False), ((Asked.AGENT,) * 3, False)]
    sets += [((Asked.PLAIN, Asked.ADOPT, Asked.AGENT), True), ((Asked.TYPED, Asked.PLAIN, Asked.ADOPT), True)]
    found = []
    for triple, (asks, named) in product(product(kinds, repeat=3), sets):
        run = _three(make, triple, asks, named)
        alone = [
            make()(F, read, asked, machine=f"m{i}", named=named)
            for i, (read, asked) in enumerate(zip(triple, asks, strict=True))
        ]
        if run != alone:
            found.append(f"{triple} / {asks}")
    return found


def test_a_marker_decides_only_the_machine_that_holds_it() -> None:
    # A run of three machines decides each as if alone, whatever the other two hold.
    assert _runs(lambda: adoption.decide) == []


def _canonical() -> list[bytes]:
    return [
        f"adopted as {name} on 2026-12-07\nfleet={fleet}\ncontroller={controller}\n".encode()
        for name, fleet, controller in product(("pi", "box"), (F, G), (marker.NONE, C))
    ]


@functools.cache
def _fuzzed() -> tuple[bytes, ...]:
    """20,000 markers from M-3's fuzz: the canonical ones mutated, special cases mutated, and random bytes."""
    rng = random.Random(3)
    canonical = _canonical()
    first = b"adopted as pi on 2026-12-07\n"
    specials = [
        b"",
        b"\n",
        b"\0",
        b"\x1b[2J\x1b[Hm2: CHANGE\n",
        first * 3,
        first + f"fleet={F}\ncontroller={C}\nfleet={G}\n".encode(),
        first + f"fleet={F}\n\ncontroller=none\n".encode(),
        first + f"fleet={F}\ncontroller=none\n\n".encode(),
        first + f"fleet={F}\ncontroller=none \n".encode(),
        first + f"fleet={F.upper()}\ncontroller=none\n".encode(),
        first + f" fleet={F}\ncontroller=none\n".encode(),
        first + f"fleet={F}\ncontroller=None\n".encode(),
        first + f"fleet={F}\ncontroller=\n".encode(),
        first + f"fleet={F}\ncontroller=none\x00\n".encode(),
        first + f"fleet={F[:-1]}е\ncontroller=none\n".encode(),
        b"x" * 4096,
        b"x" * 4097,
        b"\xff\xfe" + canonical[0],
        first,
        first.replace(b"\n", b"\r\n"),
        first[:-1],
    ]

    def mutate(data: bytes) -> bytes:
        out = bytearray(data)
        for _ in range(rng.randint(1, 4)):
            op, pos = rng.randrange(6), rng.randrange(len(out) + 1)
            if op == 0 and out:
                out[min(pos, len(out) - 1)] ^= 1 << rng.randrange(8)
            elif op == 1:
                out[pos:pos] = bytes([rng.choice(b"\n\r\0 \t=\x1b-0123456789abcdefABCDEF")])
            elif op == 2 and out:
                del out[min(pos, len(out) - 1)]
            elif op == 3:
                out[pos:pos] = rng.choice(canonical)[: rng.randrange(60)]
            elif op == 4:
                lines = bytes(out).split(b"\n")
                rng.shuffle(lines)
                out = bytearray(b"\n".join(lines))
            else:
                out[pos:pos] = bytes(rng.randrange(256) for _ in range(rng.randrange(1, 8)))
        return bytes(out)

    made = [*canonical, *specials]
    while len(made) < 20_000:
        roll = rng.random()
        if roll < 0.6:
            made.append(mutate(rng.choice(canonical)))
        elif roll < 0.8:
            made.append(mutate(rng.choice(specials)))
        else:
            made.append(bytes(rng.randrange(256) for _ in range(rng.randrange(0, 200))))
    return tuple(made)


def test_a_marker_of_any_bytes_yields_one_of_the_outcomes_and_no_sentence_holds_a_byte_of_it() -> None:
    # A marker that did not parse is decided as a stand-in with its reason alone is: no byte of it can be said. One
    # that parsed says its two IDs, each held to the pattern.
    kinds = {"fields": 0, "unreadable": 0}
    stand_ins: dict[tuple[str, Asked, bool], Decision] = {}
    for data in _fuzzed():
        read = marker.parse(data)
        kinds["fields" if isinstance(read, marker.Fields) else "unreadable"] += 1
        for asked, named in ASKS:
            found = adoption.decide(F, read, asked, machine=M, named=named)
            assert found.outcome in Outcome and set(found.sentence) <= PRINTABLE, data
            if isinstance(read, marker.Fields):
                assert set(re.findall(r"[0-9A-Za-z]+(?:-[0-9A-Za-z]+){4}", found.sentence)) <= {F, *vars(read).values()}
                continue
            key = (read.reason, asked, named)
            if key not in stand_ins:
                stand_ins[key] = adoption.decide(F, marker.Unreadable(read.reason), asked, machine=M, named=named)
            assert found == stand_ins[key], data
    assert kinds["fields"] >= 8 and kinds["unreadable"] > 10_000, kinds


def test_a_fuzzed_marker_parses_as_fields_only_where_it_renders_back_to_its_own_bytes() -> None:
    parsed = 0
    for data in _fuzzed():
        read = marker.parse(data)
        if not isinstance(read, marker.Fields):
            continue
        parsed += 1
        words = data.split(b"\n", 1)[0].decode("ascii").split(" ")
        again = f"adopted as {words[2]} on {words[4]}\nfleet={read.fleet}\ncontroller={read.controller}\n".encode()
        again += f"configured={read.configured.isoformat()}\n".encode() if read.configured else b""
        assert again == data
    assert parsed >= 8


# ---------------------------------------------------------------- the mutants ----


def _changed(decide: Decide, when: Callable[[object, Asked], bool]) -> Decide:
    def mutant(fleet, read, asked, **given) -> Decision:
        found = decide(fleet, read, asked, **given)
        return dataclasses.replace(found, outcome=A) if when(read, Asked(asked)) else found

    return mutant


MUTANTS = {
    "--adopt covering an unreadable marker": (
        _changed(adoption.decide, lambda read, asked: asked is Asked.ADOPT and isinstance(read, marker.Unreadable)),
        _past_a_controller,
    ),
    "--adopt covering a marker that names a controller": (
        _changed(
            adoption.decide, lambda read, asked: asked is Asked.ADOPT and getattr(read, "controller", "none") != "none"
        ),
        _past_a_controller,
    ),
    "an agent's tool that adopts": (
        lambda fleet, read, asked, **given: adoption.decide(
            fleet, read, Asked.ADOPT if asked is Asked.AGENT and given.get("named", True) else asked, **given
        ),
        _admitted,
    ),
    "a y adopting another fleet's marker": (
        _changed(adoption.decide, lambda read, asked: asked is Asked.YES and read == OTHER),
        _admitted,
    ),
}


@pytest.mark.parametrize("name", list(MUTANTS))
def test_each_mutant_is_caught_by_the_check_meant_for_it(name: str) -> None:
    mutant, check = MUTANTS[name]
    assert check(adoption.decide) == []
    assert check(mutant) != []


def test_a_decision_that_learns_from_one_machine_is_caught_by_the_run_of_three() -> None:
    # A decide that takes the fleet of the first marker naming a controller for its own, and decides the rest by it.
    def learning() -> Decide:
        learnt: list[str] = []

        def decide(fleet, read, asked, **given) -> Decision:
            if isinstance(read, marker.Fields) and read.controller != marker.NONE and not learnt:
                learnt.append(read.fleet)
            return adoption.decide(learnt[0] if learnt else fleet, read, asked, **given)

        return decide

    assert _runs(learning) != []


# ---------------------------------------------------------------- three stand-in machines ----


def _read_from(tmp_path: Path, name: str, data: bytes | None) -> Read:
    """A stand-in machine's marker read by the helper's marker-read verb, as the test's own account, from a folder of
    the test's own that stands for /, and its answer taken by the person's side."""
    root = tmp_path / name
    folder = root.joinpath(*verb.FOLDER)
    folder.mkdir(parents=True, mode=0o755)
    if data is not None:
        (folder / verb.NAME).write_bytes(data)
        (folder / verb.NAME).chmod(0o644)
    read = marker.read_outcome(remote.Answer(0, (verb.read(str(root), OWNER),), ""))
    assert not isinstance(read, marker.NotReached)
    return read


def test_three_stand_in_machines_the_middle_one_differing(tmp_path: Path) -> None:
    # The first and the third change, the second does not, and the run's exit status says so.
    ours = marker.render("m0", datetime.date(2026, 12, 7), F)
    reads = [
        _read_from(tmp_path, "m0", ours),
        _read_from(tmp_path, "m1", ours.replace(F.encode(), G.encode())),
        _read_from(tmp_path, "m2", ours),
    ]
    found = [adoption.decide(F, read, Asked.PLAIN, machine=f"m{i}") for i, read in enumerate(reads)]
    assert [each.outcome for each in found] == [CH, R, CH]
    assert found[1].sentence.startswith(f"m1: its marker says fleet {G}, controller none, another fleet's;")
    assert adoption.run_exit(found) == EXITS["machine_refused"]
    unmarked = _read_from(tmp_path, "m3", None)
    left = [
        adoption.decide(F, read, Asked.PLAIN, machine=f"m{i}", named=False)
        for i, read in enumerate([reads[0], unmarked])
    ]
    assert unmarked == ABSENT and [each.outcome for each in left] == [CH, R]
    assert adoption.run_exit(left) == EXITS["left_out"] and adoption.run_exit(left, failed=1) == EXITS["failed"]


# ---------------------------------------------------------------- the scans ----


def _module_of(path: Path) -> str:
    parts = path.relative_to(LIB.parent).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _bindings(tree: ast.AST, module: str, package: bool) -> dict[str, str]:
    """Each name a module binds by an import, anywhere in it, to the dotted name it imports."""
    found = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {
                (alias.asname or alias.name.split(".")[0]): (alias.name if alias.asname else alias.name.split(".")[0])
                for alias in node.names
            }
        elif isinstance(node, ast.ImportFrom):
            base = module.split(".") if package else module.split(".")[:-1]
            if node.level:
                base = base[: len(base) - node.level + 1]
            whole = ".".join(
                [*base, node.module] if node.level and node.module else base if node.level else [node.module or ""]
            )
            found |= {(alias.asname or alias.name): f"{whole}.{alias.name}" for alias in node.names}
    return found


_parsed = functools.cache(ast.parse)
Function = ast.FunctionDef | ast.AsyncFunctionDef


@dataclasses.dataclass(frozen=True)
class _Module:
    name: str
    tree: ast.Module
    bound: dict[str, str]
    defined: frozenset[str]


def _modules(sources: dict[str, tuple[str, bool]]) -> dict[str, _Module]:
    found = {}
    for module, (source, package) in sources.items():
        tree = _parsed(source)
        names = frozenset(
            node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        )
        found[module] = _Module(module, tree, _bindings(tree, module, package), names)
    return found


def _functions(where: _Module) -> Iterator[tuple[str, Function, str]]:
    """Each function of a module's top or of a class at its top: its dotted name, its node and its class's name."""
    for node in where.tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield f"{where.name}.{node.name}", node, ""
        elif isinstance(node, ast.ClassDef):
            for each in node.body:
                if isinstance(each, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    yield f"{where.name}.{node.name}.{each.name}", each, node.name


def _dotted(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        head = _dotted(node.value)
        return None if head is None else f"{head}.{node.attr}"
    return None


def _resolved(text: str, where: _Module, cls: str, local: dict[str, str], modules: dict[str, _Module]) -> str:
    """A dotted name read in a function of where (in class cls) as what it names: through the function's own aliases,
    self, the module's imports and its own definitions, then a module's imports again where a name is reached through
    that module."""
    head, dot, rest = text.partition(".")
    if head in local:
        whole = f"{local[head]}{dot}{rest}"
    elif head in ("self", "cls") and cls:
        whole = f"{where.name}.{cls}{dot}{rest}"
    elif head in where.bound:
        whole = f"{where.bound[head]}{dot}{rest}"
    elif head in where.defined:
        whole = f"{where.name}.{text}"
    else:
        return text
    for _ in range(3):
        parts = whole.split(".")
        cut = next((cut for cut in range(len(parts) - 1, 0, -1) if ".".join(parts[:cut]) in modules), 0)
        bound = modules[".".join(parts[:cut])].bound if cut else {}
        if parts[cut] not in bound:
            break
        whole = ".".join([bound[parts[cut]], *parts[cut + 1 :]])
    return whole


def _uses(function: Function, where: _Module, cls: str, modules: dict[str, _Module]) -> list[tuple[ast.AST, str]]:
    """Each name the function reads, whole with its dots, and what it names; a name assigned one in the function
    names what that one does."""
    inner = {id(node.value) for node in ast.walk(function) if isinstance(node, ast.Attribute)}
    local: dict[str, str] = {}
    for node in ast.walk(function):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            text = _dotted(node.value)
            if text is not None:
                local[node.targets[0].id] = _resolved(text, where, cls, {}, modules)
    return [
        (node, _resolved(text, where, cls, local, modules))
        for node in ast.walk(function)
        if isinstance(node, (ast.Name, ast.Attribute))
        and isinstance(node.ctx, ast.Load)
        and id(node) not in inner
        and (text := _dotted(node)) is not None
    ]


def _effective(call: ast.Call, named: dict[int, str]) -> tuple[str, list[ast.expr]]:
    """What a call calls and what it hands it: the callable handed to asyncio.to_thread, functools.partial, self.call
    or run_in_executor counted as called, with what is handed after it."""
    head = named.get(id(call.func), "")
    text = _dotted(call.func) or ""
    at = (
        0
        if head in ("asyncio.to_thread", "functools.partial") or text == "self.call"
        else 1
        if text.endswith(".run_in_executor")
        else None
    )
    if at is not None and len(call.args) > at:
        return named.get(id(call.args[at]), ""), [*call.args[at + 1 :], *(each.value for each in call.keywords)]
    return head, [*call.args, *(each.value for each in call.keywords)]


def _targets(target: ast.AST) -> set[str]:
    if isinstance(target, (ast.Tuple, ast.List)):
        return {name for each in target.elts for name in _targets(each)}
    if isinstance(target, ast.Starred):
        return _targets(target.value)
    text = _dotted(target)
    return set() if text is None else {text}


FLEET = "claude_vm.engine.fleet"
LISTED, REQUESTED, GATE = f"{FLEET}.listed", f"{FLEET}.requested", f"{FLEET}.listed_refusal"
CHANGERS = {"claude_vm.guest.marker.write", "claude_vm.guest.marker.remove"}
DECIDES = {"claude_vm.engine.adoption.decide", "claude_vm.engine.adoption.decide_party"}
# What a workflow may hand a listed machine's target before its decision: the reads that decision is made from.
READERS = {
    "claude_vm.guest.marker.read",
    *DECIDES,
    "claude_vm.engine.adoption.party_of",
    "claude_vm.engine.adoption.status_line",
    "len",
    "list",
    "tuple",
    "sorted",
    "enumerate",
    "zip",
}
Place = tuple[int, int]
LOOPS = (ast.For, ast.AsyncFor, ast.While)


def _parents(function: Function) -> dict[int, ast.AST]:
    return {id(child): node for node in ast.walk(function) for child in ast.iter_child_nodes(node)}


def _at(node: ast.AST, parents: dict[int, ast.AST]) -> ast.AST:
    """The call a name is called or handed to be called in, else the name itself."""
    parent = parents.get(id(node))
    called = isinstance(parent, ast.Call) and (node is parent.func or any(node is each for each in parent.args))
    return parent if called else node


def _place(node: ast.AST) -> Place:
    return (getattr(node, "end_lineno", 0) or 0, getattr(node, "end_col_offset", 0) or 0)


def _loops(node: ast.AST, parents: dict[int, ast.AST]) -> set[int]:
    inside, each = set(), parents.get(id(node))
    while each is not None:
        inside |= {id(each)} if isinstance(each, LOOPS) else set()
        each = parents.get(id(each))
    return inside


def _params(function: Function) -> set[str]:
    every = [*function.args.posonlyargs, *function.args.args, *function.args.kwonlyargs]
    every += [each for each in (function.args.vararg, function.args.kwarg) if each is not None]
    return {each.arg for each in every} - {"self", "cls"}


def _reads_only(call: ast.AST) -> bool:
    """A read that changes nothing: fleet.requested asked with change=False."""
    return isinstance(call, ast.Call) and any(
        each.arg == "change" and isinstance(each.value, ast.Constant) and each.value.value is False
        for each in call.keywords
    )


def _undecided_in(
    function: Function, uses: list[tuple[ast.AST, str]], sources: set[str], deciders: set[str], given: set[str]
) -> bool:
    """Whether a function holds a listed machine's target past J3's refusal (or given, its parameters), or writes or
    removes a marker, and does not decide before its first change: a marker's writer or remover read, or any call but
    a read handed a target (directly, by a walrus, through a name bound to one), or made on an object one of whose
    attributes holds one. A decision is a call of decide or of one of deciders."""
    named = {id(node): name for node, name in uses}
    parents = _parents(function)
    calls = [node for node in ast.walk(function) if isinstance(node, ast.Call)]
    effective = {id(call): _effective(call, named) for call in calls}
    gated: set[int] = set()
    for call in (call for call in calls if effective[id(call)][0] == GATE):
        kept = {id(inner) for each in ast.walk(call) if isinstance(each, ast.NamedExpr) for inner in ast.walk(each)}
        gated |= {id(inner) for inner in ast.walk(call)} - kept
    listed = {
        id(_at(node, parents))
        for node, name in uses
        if name in sources and id(node) not in gated and not (name == REQUESTED and _reads_only(_at(node, parents)))
    }
    writes = [_place(_at(node, parents)) for node, name in uses if name in CHANGERS]
    if not listed and not writes and not given:
        return False
    held = set(given)

    def holds(node: ast.AST) -> bool:
        return any(id(each) in listed or _dotted(each) in held for each in ast.walk(node))

    for _ in range(3):
        for node in ast.walk(function):
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
                value, targets = node.value, getattr(node, "targets", None) or [node.target]
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
                value, targets = node.iter, [node.target]
            elif isinstance(node, ast.withitem) and node.optional_vars is not None:
                value, targets = node.context_expr, [node.optional_vars]
            else:
                continue
            if value is not None and holds(value):
                held |= {name for target in targets for name in _targets(target)}

    def on_held(call: ast.Call) -> bool:
        head, dot, _ = (_dotted(call.func) or "").partition(".")
        return bool(dot) and any(name == head or name.startswith(f"{head}.") for name in held)

    readers = READERS | deciders
    handed = [
        _place(call)
        for call in calls
        if id(call) not in listed
        and id(call) not in gated
        and effective[id(call)][0] not in readers
        and (any(holds(each) for each in effective[id(call)][1]) or on_held(call))
    ]
    decided = [_place(_at(node, parents)) for node, name in uses if name in DECIDES | deciders]
    first = min([*writes, *handed], default=None)
    return not decided or (first is not None and first < min(decided))


# The refusal J7 lifts, in fleet.requested: _refused holds it word for word, and the lifted test removes these words.
REFUSAL = "\n    if mine and change:\n        raise Refused(_not_adopted([target.name for target in mine]))\n"


def _refused(source: str) -> bool:
    """Whether fleet.requested still refuses every changing read of a listed machine, word for word (card J3): any
    change to that refusal, a partial lift included, makes a changing read's targets listed ones."""
    return any(
        REFUSAL in f"\n{ast.get_source_segment(source, function)}\n"
        for function in _parsed(source).body
        if isinstance(function, ast.FunctionDef) and function.name == "requested"
    )


def _undecided(sources: dict[str, tuple[str, bool]]) -> list[str]:
    """Each function of the modules given but fleet.py that holds a listed machine's target past J3's refusal (what
    listed gives, and a changing read of requested unless _refused), or writes or removes a marker, and does not decide
    before its first change: call decide, or a function it resolves that decides before it changes what it is handed.
    Not followed: getattr by a literal name, a module-level alias, a callable kept on an object, a method of another
    object or of a base class; a decision counts where it is named (a lambda, a default, a comprehension's element)."""
    modules = _modules(sources)
    fleet = sources.get(FLEET)
    taken = {LISTED} | (set() if fleet is not None and _refused(fleet[0]) else {REQUESTED})
    every = [
        (name, function, _uses(function, where, cls, modules))
        for where in modules.values()
        if where.name != FLEET
        for name, function, cls in _functions(where)
    ]
    deciders: set[str] = set()
    while more := {
        name
        for name, function, uses in every
        if name not in deciders
        and {each for _, each in uses} & (DECIDES | deciders)
        and not _undecided_in(function, uses, taken, deciders, _params(function))
    }:
        deciders |= more
    return [
        f"{name}:{function.lineno}"
        for name, function, uses in every
        if _undecided_in(function, uses, taken, deciders, set())
    ]


def _engine() -> dict[str, tuple[str, bool]]:
    return {
        _module_of(path): (path.read_text(), path.name == "__init__.py")
        for path in sorted((LIB / "engine").rglob("*.py"))
    }


def test_every_workflow_that_holds_a_listed_machine_decides_before_its_first_change() -> None:
    # Every module of engine/ but fleet.py, which makes a listed machine's target (listed, and a changing read of
    # requested since J7 lifted its refusal): the scan holds each workflow to the roads it names.
    sources = _engine()
    assert not _refused(sources[FLEET][0])
    assert _undecided(sources) == []
    modules = _modules(sources)
    reached = [
        name
        for where in modules.values()
        if where.name != FLEET
        for _, function, cls in _functions(where)
        for _, name in _uses(function, where, cls, modules)
        if name in (LISTED, REQUESTED)
    ]
    assert reached.count(LISTED) >= 4 and reached.count(REQUESTED) >= 8


ASKED = "\n    mine = _asked_listed(host, chosen)\n"
# Each workflow's decision on a changing read's targets (adoption.kept, J7), which LIFTS take out.
KEPT = re.compile(r"adoption\.kept\([^,()]*(?:\([^()]*\))?[^,()]*, ")
LIFTS = [
    pytest.param({}, id="L1: the refusal lifted whole, as J7 left it"),
    pytest.param(
        {FLEET: [(ASKED, ASKED + "    if mine and change and not adopted:\n        raise Refused('not adopted')\n")]},
        id="L2: a refusal put back in part, adopted=False with no decision",
    ),
]


@pytest.mark.parametrize("lift", LIFTS)
def test_once_a_changing_read_of_a_listed_machine_is_not_refused_its_targets_are_held_to_a_decision(
    lift: dict[str, list[tuple[str, str]]],
) -> None:
    # J7 lifted fleet.requested's refusal: each changing read's targets are listed ones, and every workflow that takes
    # them decides before its first change. Each workflow's decision taken out (its kept, a tuple in its place) leaves
    # it flagged, a refusal kept in part too.
    sources = _engine()
    for module, changes in lift.items():
        source, package = sources[module]
        for old, new in changes:
            assert source.count(old) == 1, old
            source = source.replace(old, new)
        sources[module] = (source, package)
    assert not _refused(sources[FLEET][0])
    assert _undecided(sources) == []
    for module, (source, package) in list(sources.items()):
        sources[module] = (KEPT.sub("tuple(", source), package)
    flagged = _undecided(sources)
    for name in ("configure", "create", "deploy", "destroy", "dry_run", "login"):
        assert any(each.startswith(f"claude_vm.engine.{name}.") for each in flagged), name


TAKER = "claude_vm.engine.taker"
HEADER = ["import asyncio", "from . import adoption, fleet", "from ..guest import marker"]
LISTED_RUN = "async def run(home, names):"
EACH = "    for target in fleet.listed(home, names):"
CONFIGURED = "        await configured(target)"
DECIDED = "        found = adoption.decide(F, read, asked, machine=target.name)"
AFTER = "    adoption.decide(F, read, asked, machine='pi')"
WRITER = "async def run(job, target, data, env):"
WRITES = "    await marker.write(job, target, data, env)"
GATED = "    return fleet.listed_refusal(verb, values, fleet.listed(home, names))"
THREAD = "    targets = await asyncio.to_thread(fleet.listed, home, names)"
CLASS = ["class Run:", "    async def run(self, home, names):"]
HELPER = ["    async def _decided(self, target):", "        read = await marker.read(self.job, target, self.env)"]
SCANNED = [
    pytest.param(
        [LISTED_RUN, "    machines = fleet.listed(home, names)", "    for target in machines:", CONFIGURED],
        True,
        id="no decision",
    ),
    pytest.param([LISTED_RUN, EACH, CONFIGURED, DECIDED], True, id="a decision after the change"),
    pytest.param([WRITER, WRITES], True, id="a marker written with no decision"),
    pytest.param([WRITER, WRITES, AFTER], True, id="a marker written before the decision"),
    pytest.param(
        [LISTED_RUN, THREAD, "    for target in targets:", CONFIGURED], True, id="taken through asyncio.to_thread"
    ),
    pytest.param([*CLASS, "        await self.call(fleet.listed, home, names)"], True, id="taken through self.call"),
    pytest.param(
        [
            "from .fleet import listed as machines_of",
            LISTED_RUN,
            "    for target in machines_of(home, names):",
            CONFIGURED,
        ],
        True,
        id="taken under an import alias",
    ),
    pytest.param(
        ["from claude_vm import engine", LISTED_RUN, "    for target in engine.fleet.listed(home, names):", CONFIGURED],
        True,
        id="taken as an attribute of an imported module",
    ),
    pytest.param(
        [LISTED_RUN, "    get = fleet.listed", "    for target in get(home, names):", CONFIGURED],
        True,
        id="taken under a name of the function's own",
    ),
    pytest.param(
        [LISTED_RUN, "    await configured(fleet.listed(home, names)[0])", AFTER],
        True,
        id="handed on directly before the decision",
    ),
    pytest.param(
        [LISTED_RUN, "    if targets := fleet.listed(home, names):", "        await configured(targets)", AFTER],
        True,
        id="bound by a walrus and handed on before the decision",
    ),
    pytest.param(
        [
            "def run(verb, values, home, names):",
            "    fleet.listed_refusal(verb, values, targets := fleet.listed(home, names))",
            "    for target in targets:",
            CONFIGURED,
        ],
        True,
        id="bound by a walrus inside the gate",
    ),
    pytest.param(
        ["from ..guest.marker import write as put", WRITER, "    await put(job, target, data, env)"],
        True,
        id="a marker's writer under an alias",
    ),
    pytest.param(
        [WRITER, "    await asyncio.to_thread(marker.write, job, target, data, env)"],
        True,
        id="a marker's writer handed to a thread",
    ),
    pytest.param(
        [
            *CLASS,
            "        self.targets = fleet.listed(home, names)",
            "        await self.apply()",
            "        for target in self.targets:",
            "            adoption.decide(F, read, asked, machine=target.name)",
        ],
        True,
        id="R1a: a target kept on self, changed by a method of self before the decision",
    ),
    pytest.param(
        [
            LISTED_RUN,
            "    worker = Worker()",
            "    worker.targets = fleet.listed(home, names)",
            "    await worker.configure()",
            AFTER,
        ],
        True,
        id="R1a2: a target kept on another object, changed by its method before the decision",
    ),
    pytest.param(
        [
            *CLASS,
            "        for target in fleet.listed(home, names):",
            "            found = await self._decided(target)",
            "            await configured(target)",
            *HELPER,
            "        return adoption.decide(F, read, asked, machine=target.name)",
        ],
        False,
        id="R1i: a decision made in a helper of the class, before the change",
    ),
    pytest.param(
        [
            *CLASS,
            "        for target in fleet.listed(home, names):",
            "            found = await self._decided(target)",
            *HELPER,
            "        await configured(target)",
            "        return adoption.decide(F, read, asked, machine=target.name)",
        ],
        True,
        id="R1i, changed first: a helper that changes the machine before it decides",
    ),
    pytest.param(
        [LISTED_RUN, EACH, "        read = await marker.read(job, target, env)", DECIDED, CONFIGURED],
        False,
        id="a decision first",
    ),
    pytest.param(
        [LISTED_RUN, THREAD, "    for target in targets:", DECIDED, CONFIGURED],
        False,
        id="a decision first, taken through a thread",
    ),
    pytest.param(["def run(verb, values, home, names):", GATED], False, id="J3's refusal"),
]


@pytest.mark.parametrize(("lines", "undecided"), SCANNED)
def test_the_scan_finds_a_change_before_the_decision(lines: list[str], undecided: bool) -> None:
    # One case of each road through the scan, named by its id: review 373's and review 375's among them.
    imports = [line for line in lines if line.startswith("from ")]
    source = "\n".join([*imports, *HEADER, *(line for line in lines if line not in imports)])
    assert bool(_undecided({TAKER: (source, False)})) is undecided


def test_a_changing_read_s_targets_are_listed_ones_once_its_refusal_is_lifted() -> None:
    # fleet.py given here as a module that still refuses (the refusal word for word) or no longer does; a read that
    # changes nothing (change=False) is no change.
    lifted = "def requested(host, names, *, change=True):\n    mine = listed(host.home, names)\n"
    taken = "\n".join(
        [
            *HEADER,
            "class Run:",
            "    async def run(self, host):",
            "        requested = await self.call(fleet.requested, host, (self.name,), change=True)",
            "        await configured(requested.targets)",
            "    async def look(self, host):",
            "        found = await asyncio.to_thread(fleet.requested, host, (self.name,), change=False)",
            "        await shown(found)",
        ]
    )
    for fleet, found in ((lifted + REFUSAL.lstrip("\n"), []), (lifted, [f"{TAKER}.Run.run:5"])):
        sources = {TAKER: (taken, False), FLEET: (fleet, False)}
        assert _undecided(sources) == found


def _sources() -> dict[str, tuple[str, bool]]:
    return {_module_of(path): (path.read_text(), path.name == "__init__.py") for path in sorted(LIB.rglob("*.py"))}


FLEET_JSON = {"claude_vm.fleet.record.write", "claude_vm.fleet.record.raised"}
MARKER_READ = {"claude_vm.guest.marker", "claude_vm.engine.adoption"}
# What a marker's read gives is held where one is read, the reader's answer taken, or a decision made from it.
READS = {
    "claude_vm.guest.marker.read",
    "claude_vm.guest.marker.read_outcome",
    "claude_vm.engine.adoption.decide",
    "claude_vm.engine.adoption.decide_party",
    "claude_vm.engine.adoption.finishing",
    "claude_vm.engine.adoption.relation_of",
    "claude_vm.engine.adoption.state_of",
    "claude_vm.engine.adoption.status_line",
    # A function handed a machine's Reach, or the plan of the reads made through Reaches, holds a marker's read: the
    # scan follows no method of an object it is handed (card L20b).
    "claude_vm.control.adopted.Reach",
    "claude_vm.control.adopted.Plan",
}
# The one road from a marker's read to a write of fleet.json (§16.11, M-4's order): the hand-over writes the record's
# list of machines still to hand over from its plan, takes a machine off it once this computer's compare-and-write
# named the controller in its marker or the owner said no, names the controller by J18's copy last, or drops a list
# left empty; control's last step (card L20f) drives it, writing the VMs' list and the record's controller itself.
# Each call of the four that reaches such a write is pinned with what it hands (review 617's M3), so a marker's value
# handed to one fails until the pin is changed.
HANDING_OVER = {
    "claude_vm.control.bootstrap.control": [
        "_half(half)",
        "on.control(run, values, os.environ, PROGRAM_ROOT)",
        "retire_run.control(run, home, values, os.environ)",
    ],
    "claude_vm.control.on._body": [
        "_made(ctx, half, (machine, target, key), (host, reached, reaching, signed), enrolling)",
        "b._half(half)",
    ],
    "claude_vm.control.bootstrap._half": [
        "adopted_over(ctx, home, controller, environ, opened, say=say, pool=pool)",
        "asyncio.to_thread(_marked, home, controller, False, left, f'{key.type} {key.data}', probe)",
        "asyncio.to_thread(_marked, home, controller, True)",
        "asyncio.to_thread(_marked, home, controller, True, (*owed, *theirs))",
        "partial(_handed, folder, home, controller)",
    ],
    "claude_vm.control.bootstrap.adopted_over": [
        "adopted.handed(home, plan, key, relayed, overs, say=say, pool=hook, lock=lock, reader=reader)",
        "asyncio.to_thread(_unlisted, home, controller, [*listed, *waiting])",
    ],
    "claude_vm.control.client.adopting.AtClient.handed": [
        "adopted.one(self.home, decision, read, self.relayed, over, say=say, lock=unlocked)",
    ],
    "claude_vm.control.client.adopting.run": [
        "AtClient(where, record, relayed, key, held, ask=ask, others=others)",
        "_asking(controller, run, values, environ)",
    ],
    "claude_vm.control.client.remote.client": [
        "adopting.run(where, record, controller, run, values, environ)",
        "bootstrap.adopted_again(run, where, record, environ)",
        "bootstrap.adopted_again(run, where, record, environ)",
        "bootstrap.control(run, **values)",
        "retire_run.control(run, where, values, environ)",
    ],
    "claude_vm.control.adopted._machine": [
        "asyncio.to_thread(bootstrap._off, home, controller.id, name)",
        "asyncio.to_thread(bootstrap._off, home, controller.id, name)",
        "asyncio.to_thread(bootstrap._off, home, controller.id, name)",
    ],
    "claude_vm.control.adopted.handed": [
        "_machine(home, plan.fleet, controller, reach, read, marker.token(read), checking=checking)",
        "asyncio.to_thread(bootstrap._dropped, home, plan.controller)",
        "asyncio.to_thread(bootstrap._marked, home, plan.controller, False, names, line, reader)",
        "asyncio.to_thread(init.mark_copied, home, marks.Mark(plan.fleet, plan.controller), whence)",
    ],
    "claude_vm.control.adopted.one": [
        "_machine(home, record.fleet, controller, reach, read, decision.token, listed=listed, said=seen)",
    ],
}


def _graph(sources: dict[str, tuple[str, bool]]) -> tuple[dict[str, _Module], dict, dict, dict[str, set[str]]]:
    """The modules, each function's uses (_uses), each function and its module's name, each class's functions."""
    modules = _modules(sources)
    uses: dict[str, list[tuple[ast.AST, str]]] = {}
    index: dict[str, tuple[Function, str]] = {}
    classes: dict[str, set[str]] = {}
    for where in modules.values():
        for name, function, cls in _functions(where):
            uses[name] = _uses(function, where, cls, modules)
            index[name] = (function, where.name)
            if cls:
                classes.setdefault(f"{where.name}.{cls}", set()).add(name)
    return modules, uses, index, classes


def _pinned(sources: dict[str, tuple[str, bool]], names: Iterable[str]) -> dict[str, list[str]]:
    """Each call of each function of names that reaches a write of fleet.json, itself or through what it calls (the
    callable handed to a thread counted as called, as _effective counts it), as its source, sorted."""
    _, uses, index, classes = _graph(sources)
    calls = {name: {each for _, used in read for each in (used, *classes.get(used, ()))} for name, read in uses.items()}
    writing = {name for name, read in uses.items() if {each for _, each in read} & FLEET_JSON} | FLEET_JSON
    while more := {name for name, called in calls.items() if called & writing} - writing:
        writing |= more
    found = {}
    for name in names:
        named = {id(node): used for node, used in uses[name]}
        function = index[name][0]
        found[name] = sorted(
            ast.unparse(call)
            for call in ast.walk(function)
            if isinstance(call, ast.Call) and {head := _effective(call, named)[0], *classes.get(head, ())} & writing
        )
    return found


def _scan(sources: dict[str, tuple[str, bool]]) -> tuple[set[str], list[str]]:
    """The modules that write fleet.json (a function that reads record.py's write or raised); each function that reaches
    a marker's read, the reader's answer or a decision, itself or through a helper, and then reaches such a write
    through what it calls after that (or in the same loop); and each module that writes it and imports marker.py or
    adoption.py or is reached by adoption's imports. Not followed: getattr by a literal name, a module-level alias, a
    callable kept on an object, a method of another object or of a base class, a write around record.py."""
    modules, uses, index, classes = _graph(sources)

    def callees(names: Iterable[str]) -> set[str]:
        return {each for one in names for each in (one, *classes.get(one, ()))} & set(index)

    calls = {name: callees(each for _, each in read) for name, read in uses.items()}
    writers = {name for name, read in uses.items() if {each for _, each in read} & FLEET_JSON}
    writes = {index[name][1] for name in writers}
    reach = {name for name, read in uses.items() if {each for _, each in read} & READS} | (READS & set(index))
    while more := {name for name, called in calls.items() if called & reach} - reach:
        reach |= more
    found: set[str] = set()
    for start in sorted(reach):
        function, _ = index[start]
        parents = _parents(function)
        placed = [(_place(_at(node, parents)), node, name) for node, name in uses[start]]
        reading = [(place, node) for place, node, name in placed if name in READS or callees([name]) & reach]
        if not reading:
            continue
        first = min(place for place, _ in reading)
        around = {each for _, node in reading for each in _loops(node, parents)}
        after = {name for place, node, name in placed if place > first or _loops(node, parents) & around}
        seen: set[str] = set()
        todo = sorted(callees(after))
        while todo:
            each = todo.pop()
            if each not in seen:
                seen.add(each)
                todo += sorted(calls[each])
        if after & FLEET_JSON or seen & writers:
            found.add(start)
    imports = {
        module: {*where.bound.values(), *(name.rsplit(".", 1)[0] for name in where.bound.values())} & set(sources)
        for module, where in modules.items()
    }
    holds = {module for module, named in imports.items() if named & MARKER_READ}
    reached, todo = set(), ["claude_vm.engine.adoption"]
    while todo:
        each = todo.pop()
        if each not in reached:
            reached.add(each)
            todo += sorted(imports.get(each, ()))
    return writes, sorted(found | ((holds | reached) & writes))


def test_no_code_path_from_a_marker_s_read_reaches_a_write_of_fleet_json() -> None:
    sources = _sources()
    writes, found = _scan(sources)
    assert found == sorted(HANDING_OVER)
    assert _pinned(sources, HANDING_OVER) == HANDING_OVER
    assert {"claude_vm.engine.init", "claude_vm.cli.dispatch"} <= writes


ROAD = "claude_vm.engine.road"
READ = "async def take(job, target, env, home):\n    read = await marker.read(job, target, env)\n"
KEEPER = "from ..fleet import record\n\n\ndef keep(home, fleet):\n    record.write(home, record.first(fleet))\n"


def test_a_decision_that_copies_a_marker_s_values_into_fleet_json_is_caught_by_the_scan() -> None:
    # The mutants, in one tree, each found under its own name, the module's naming its road: adoption.py with a decide
    # that writes what it read into the fleet's record; init.py that imports the marker; a read, then record.write
    # handed to a thread; a read, then a writer of another module; R2a, a read returned by a helper of another module,
    # then written; R2b, a read in a helper of the same module, then a writer of another; and, found by no road, a
    # writer called before the read.
    sources = _sources()
    source, package = sources["claude_vm.engine.adoption"]
    copied = source + (
        "\n\nfrom ..fleet import record as fleet_record\n\n\n"
        "def learnt(home, read):\n    fleet_record.write(home, fleet_record.first(read.fleet))\n"
    )
    writer = sources["claude_vm.engine.init"][0] + "\nfrom ..guest import marker\n"
    imports = "import asyncio\nfrom ..guest import marker\nfrom ..fleet import record as fleet_record\n"
    threaded = (
        imports + READ + "    await asyncio.to_thread(fleet_record.write, home, fleet_record.first(read.fleet))\n"
    )
    kept = "from ..guest import marker\nfrom . import road_keeper\n"
    peek = (
        "from ..guest import marker\n\n\nasync def fleet_of(job, target, env):\n"
        "    read = await marker.read(job, target, env)\n    return read.fleet\n"
    )
    join = (
        "from ..fleet import record\nfrom . import road_r2a_peek\n\n\nasync def join(job, target, env, home):\n"
        "    fleet = await road_r2a_peek.fleet_of(job, target, env)\n    record.write(home, record.first(fleet))\n"
    )
    helper = (
        kept + "\n\nasync def _read(job, target, env):\n    return await marker.read(job, target, env)\n\n\n"
        "async def take(job, target, env, home):\n    read = await _read(job, target, env)\n"
        "    road_keeper.keep(home, read.fleet)\n"
    )
    first = kept + (
        "\n\nasync def run(job, target, env, home, fleet):\n    road_keeper.keep(home, fleet)\n"
        "    return await marker.read(job, target, env)\n"
    )
    mutants = {
        "claude_vm.engine.adoption": (copied, package),
        "claude_vm.engine.init": (writer, False),
        f"{ROAD}_to_thread": (threaded, False),
        f"{ROAD}_keeper": (KEEPER, False),
        f"{ROAD}_second_module": (kept + READ + "    road_keeper.keep(home, read.fleet)\n", False),
        f"{ROAD}_r2a_peek": (peek, False),
        f"{ROAD}_r2a_join": (join, False),
        f"{ROAD}_r2b_helper": (helper, False),
        f"{ROAD}_written_first": (first, False),
    }
    assert [each for each in _scan({**sources, **mutants})[1] if each not in HANDING_OVER] == [
        "claude_vm.engine.adoption",
        "claude_vm.engine.init",
        f"{ROAD}_r2a_join.join",
        f"{ROAD}_r2b_helper.take",
        f"{ROAD}_second_module.take",
        f"{ROAD}_to_thread",
        f"{ROAD}_to_thread.take",
    ]
