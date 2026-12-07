"""A listed machine's one decision before any change (lib/claude_vm/engine/adoption.py, card J6;
docs/architecture/engine.md §16.4): five states of its marker by five ways of asking, of one party, a computer whose
fleet names no control VM.

- The table: its cells as data, each cell's outcome, question and sentence held row by row.
- The exhaustive checks, after experiment M-3's attack.py for one party: every class of marker (this fleet's, another
  fleet's, a planted fleet and controller, absent, unreadable for each of the reader's reasons) by every way of asking,
  named and not, and 20,000 fuzzed markers; each property of N-23's point 10 a test of its own.
- The mutants that apply to one party, each caught by the check meant for it.
- Three stand-in machines, their markers read by the helper's verb from folders of the test's own, the middle differing.
- The scans: a workflow of engine/ that holds a listed machine past J3's refusal, or writes a marker, calls decide
  before its first change; and no module that holds what a marker read gave writes fleet.json.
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
from collections.abc import Callable, Iterator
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
TO_TAKE = f"to take it into this fleet, run {LINE} at a terminal and type pi when it asks."
FROM_IT = f"to take it from that control VM, run {LINE} at a terminal and type pi when it asks."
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
        f"pi: taken into this fleet, {F}: its marker said fleet {G}, controller none.",
        DONE,
    ),
    (OTHER, Asked.YES, True): (R, Question.NAME, OTHERS + NOT + A_Y + TO_TAKE, REFUSED),
    (OTHER, Asked.ADOPT, True): (
        A,
        Question.NAME,
        f"pi: taken into this fleet, {F}: its marker said fleet {G}, controller none.",
        DONE,
    ),
    (OTHER, Asked.PLAIN, True): (R, Question.NAME, OTHERS + NOT + _up(TO_TAKE), REFUSED),
    (OTHER, Asked.AGENT, True): (R, Question.NAME, OTHERS + NOT + AGENT + TO_TAKE, REFUSED),
    (HELD, Asked.TYPED, True): (
        A,
        Question.NAME,
        f"pi: taken into this fleet, {F}: its marker said fleet {F}, controller {C}.",
        DONE,
    ),
    (HELD, Asked.YES, True): (R, Question.NAME, HOLDS + NOT + A_Y + FROM_IT, REFUSED),
    (HELD, Asked.ADOPT, True): (R, Question.NAME, HOLDS + NOT + SCRIPT + FROM_IT, REFUSED),
    (HELD, Asked.PLAIN, True): (R, Question.NAME, HOLDS + NOT + _up(FROM_IT), REFUSED),
    (HELD, Asked.AGENT, True): (R, Question.NAME, HOLDS + NOT + AGENT + FROM_IT, REFUSED),
    (UNREADABLE, Asked.TYPED, True): (
        A,
        Question.NAME,
        f"pi: taken into this fleet, {F}: its marker could not be read (fifo).",
        DONE,
    ),
    (UNREADABLE, Asked.YES, True): (R, Question.NAME, CANNOT + NOT + A_Y + NEWER, REFUSED),
    (UNREADABLE, Asked.ADOPT, True): (R, Question.NAME, CANNOT + NOT + SCRIPT + NEWER, REFUSED),
    (UNREADABLE, Asked.PLAIN, True): (R, Question.NAME, CANNOT + NOT + _up(NEWER), REFUSED),
    (UNREADABLE, Asked.AGENT, True): (R, Question.NAME, CANNOT + NOT + AGENT + NEWER, REFUSED),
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


def test_a_directory_at_the_marker_s_name_is_refused_whatever_was_asked_and_named_for_removal_by_hand() -> None:
    # The marker's write refuses a directory at its name (J5, exit 4): no question is asked, a typed name included.
    sentence = (
        f"pi: a directory stands where its marker goes, /var/lib/agent-warehouse/adopted; this fleet is {F}."
        f" Nothing was changed on it. Remove that directory by hand, then run {LINE}."
    )
    for asked, named in ASKS:
        found = adoption.decide(F, DIRECTORY, asked, machine=M, named=named)
        assert (found.outcome, found.question, found.sentence, found.exit) == (R, Question.REFUSED, sentence, REFUSED)
    assert adoption.status_line(F, DIRECTORY, machine=M) == sentence.replace(" Nothing was changed on it.", "")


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
        adoption.run_exit([left, refuse, change], not_reached=1),
        adoption.run_exit([change], not_reached=2),
    ] == [0, 0, 4, 3, 2, 2]


def test_status_says_the_refusal_s_sentence_up_to_its_way_out_and_nothing_of_this_fleet_s() -> None:
    assert adoption.status_line(F, THIS, machine=M) is None
    for name, read in CLASSES.items():
        line = adoption.status_line(F, read, machine=M)
        if read == THIS:
            continue
        assert line is not None and set(line) <= PRINTABLE, name
        if read != DIRECTORY:
            assert "terminal" not in line and line.endswith("."), name
        refused = adoption.decide(F, read, Asked.PLAIN, machine=M)
        assert refused.sentence.startswith(line.removesuffix(f" Remove that directory by hand, then run {LINE}.")), name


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
    # A command the printer writes, and the answer to give at a terminal; a directory's way, its removal by hand. A
    # typed name, the person's own answer, is refused at a directory alone.
    for name, read, asked, named, decision in _cells(adoption.decide):
        assert decision.question is adoption.QUESTIONS[decision.state] or read == DIRECTORY, name
        if decision.outcome is not R:
            continue
        assert asked is not Asked.TYPED or read == DIRECTORY, name
        way = decision.sentence.partition(" on it. ")[2]
        assert LINE in way, (name, asked, named)
        assert read == DIRECTORY or "at a terminal and" in way, (name, asked)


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
    assert adoption.run_exit(left) == EXITS["left_out"] and adoption.run_exit(left, not_reached=1) == EXITS["failed"]


# ---------------------------------------------------------------- the scans ----

CHANGERS = {"marker.write", "marker.remove"}
DECIDES = {"adoption.decide", "decide"}
# What a workflow may hand a listed machine's target before its decision: the reads that decision is made from.
READERS = {
    "marker.read",
    "adoption.decide",
    "decide",
    "adoption.status_line",
    "len",
    "list",
    "tuple",
    "sorted",
    "enumerate",
    "zip",
}


def _called(node: ast.Call) -> str:
    return ast.unparse(node.func)


def _undecided(tree: ast.AST) -> list[str]:
    """Each function that holds a listed machine's target past J3's refusal (fleet.listed's targets not handed to
    fleet.listed_refusal), or writes or removes a marker, and does not call decide before its first change: a call of
    marker.write or marker.remove, or any call but a read handed a name bound to those targets."""
    found = []
    for function in ast.walk(tree):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        calls = [node for node in ast.walk(function) if isinstance(node, ast.Call)]
        gated = {
            id(inner)
            for node in calls
            if _called(node) in ("fleet.listed_refusal", "listed_refusal")
            for inner in ast.walk(node)
        }
        listed = [node for node in calls if _called(node) == "fleet.listed" and id(node) not in gated]
        writes = [node for node in calls if _called(node) in CHANGERS]
        if not listed and not writes:
            continue
        held: set[str] = set()
        for _ in range(3):
            for node in ast.walk(function):
                value = (
                    node.value
                    if isinstance(node, (ast.Assign, ast.AnnAssign))
                    else node.iter
                    if isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension))
                    else None
                )
                if value is None or not any(
                    (isinstance(each, ast.Call) and each in listed) or (isinstance(each, ast.Name) and each.id in held)
                    for each in ast.walk(value)
                ):
                    continue
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                held |= {each.id for target in targets for each in ast.walk(target) if isinstance(each, ast.Name)}
        handed = [
            node
            for node in calls
            if _called(node) not in READERS
            and node not in listed
            and any(
                isinstance(each, ast.Name) and each.id in held
                for arg in [*node.args, *node.keywords]
                for each in ast.walk(arg)
            )
        ]
        decided = [node.lineno for node in calls if _called(node) in DECIDES]
        first = min((node.lineno for node in [*writes, *handed]), default=None)
        if not decided or (first is not None and first < min(decided)):
            found.append(f"{function.name}:{function.lineno}")
    return found


def _engine() -> dict[str, ast.AST]:
    return {
        str(path.relative_to(REPO)): ast.parse(path.read_text())
        for path in sorted((LIB / "engine").rglob("*.py"))
        if path.name != "fleet.py"
    }


def test_every_workflow_that_holds_a_listed_machine_decides_before_its_first_change() -> None:
    # fleet.py makes a listed machine's target (listed) and refuses a changing read of one (requested), which
    # tests/unit/test_aw_machine_targets.py holds; every other module of engine/ is scanned here.
    trees = _engine()
    assert {path: _undecided(tree) for path, tree in trees.items() if _undecided(tree)} == {}
    reached = [
        node
        for tree in trees.values()
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and _called(node) == "fleet.listed"
    ]
    assert len(reached) >= 4


LISTED = "async def run(home, names):"
EACH = "    for target in fleet.listed(home, names):"
CONFIGURED = "        await configured(target)"
DECIDED = "        found = adoption.decide(F, read, asked, machine=target.name)"
WRITER = "async def run(job, target, data, env):"
WRITES = "    await marker.write(job, target, data, env)"
GATED = "    return fleet.listed_refusal(verb, values, fleet.listed(home, names))"
SCANNED = [
    ([LISTED, "    machines = fleet.listed(home, names)", "    for target in machines:", CONFIGURED], True),
    ([LISTED, EACH, CONFIGURED, DECIDED], True),
    ([WRITER, WRITES], True),
    ([WRITER, WRITES, "    adoption.decide(F, read, asked, machine='pi')"], True),
    ([LISTED, EACH, "        read = await marker.read(job, target, env)", DECIDED, CONFIGURED], False),
    (["def run(verb, values, home, names):", GATED], False),
]


@pytest.mark.parametrize(("lines", "undecided"), SCANNED)
def test_the_scan_finds_a_change_before_the_decision(lines: list[str], undecided: bool) -> None:
    # One case of each road through the scan: no decision, a decision after the change, a marker written with none
    # and before one, a decision first, and J3's refusal.
    assert bool(_undecided(ast.parse("\n".join(lines)))) is undecided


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


FLEET_JSON = {"claude_vm.fleet.record.write", "claude_vm.fleet.record.raised"}
MARKER_READ = {"claude_vm.guest.marker", "claude_vm.engine.adoption"}


_parsed = functools.cache(ast.parse)


def _sources() -> dict[str, tuple[str, bool]]:
    return {_module_of(path): (path.read_text(), path.name == "__init__.py") for path in sorted(LIB.rglob("*.py"))}


def _scan(sources: dict[str, tuple[str, bool]]) -> tuple[set[str], list[str]]:
    """The modules that call fleet.json's writer (fleet/record.py's write or raised); and of them each that holds what
    a marker's read gives (it imports guest/marker.py or engine/adoption.py) or that adoption.py's imports reach."""
    writes, holds, imports = set(), set(), {}
    for module, (source, package) in sources.items():
        tree = _parsed(source)
        bound = _bindings(tree, module, package)
        named = {*bound.values(), *(name.rsplit(".", 1)[0] for name in bound.values())}
        imports[module] = named & set(sources)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                head, dot, tail = ast.unparse(node.func).partition(".")
                if f"{bound.get(head, head)}{dot}{tail}" in FLEET_JSON:
                    writes.add(module)
        if MARKER_READ & imports[module]:
            holds.add(module)
    reached, todo = set(), ["claude_vm.engine.adoption"]
    while todo:
        each = todo.pop()
        if each not in reached:
            reached.add(each)
            todo += sorted(imports.get(each, ()))
    return writes, sorted((holds | reached) & writes)


def test_no_code_path_from_a_marker_s_read_reaches_a_write_of_fleet_json() -> None:
    writes, found = _scan(_sources())
    assert found == []
    assert {"claude_vm.engine.init", "claude_vm.cli.dispatch"} <= writes


def test_a_decision_that_copies_a_marker_s_values_into_fleet_json_is_caught_by_the_scan() -> None:
    # The mutant: adoption.py with a decide that writes the fields it read into the fleet's record.
    sources = _sources()
    source, package = sources["claude_vm.engine.adoption"]
    copied = source + (
        "\n\nfrom ..fleet import record as fleet_record\n\n\n"
        "def learnt(home, read):\n    fleet_record.write(home, fleet_record.first(read.fleet))\n"
    )
    assert _scan({**sources, "claude_vm.engine.adoption": (copied, package)})[1] == ["claude_vm.engine.adoption"]
    writer = sources["claude_vm.engine.init"][0] + "\nfrom ..guest import marker\n"
    assert _scan({**sources, "claude_vm.engine.init": (writer, False)})[1] == ["claude_vm.engine.init"]
