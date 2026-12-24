"""Card J16, the base's side of a retire: lib/claude_vm/fleet/record.py's `retiring`, engine/adoption.py's `finishing`
and its row in `decide_party`, engine/release.py's `letting`, and engine/deploy.py's `_retired`;
docs/architecture/engine/4-engine.md §16.4 and 9-fleet.md §16.9.

- In this process: the record carries a retire under way from the add-on's format, the retired control VM (kept in its
  `controllers` as retired, with its key line) and the machines still to finish, a VM's name among them, written,
  exported and read back equal; any other shape refused; a machine leaves the list, the field gone with the last.
- In this process: a machine still to finish is taken by its typed name alone, and every other way of asking refuses
  it, saying both values and the retire run again; every other cell is J6's, and nothing is decided for a VM's name;
  a marker changed after its question never matches the decision's token; a stale export, imported, is refused on a
  handed-over machine.
- In this process, against F30's stand-in machines listed in machines.yml: at a terminal, a deploy finishes a machine
  by its typed name (its marker this fleet's with controller none, the retired control VM's lines gone, every other
  line as it was), refuses one answered y, and refuses and keeps one whose marker another party changed while asked;
  a release refuses one at a terminal asking nothing and changing nothing, and unattended takes out the record's own
  lines alone (card J13a), its marker kept.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import threading
from itertools import product
from types import SimpleNamespace

import pytest
from aw_machine import SSH_FOLDER
from fleet_fixture import Template
from harness import REPO
from pyrage import x25519
from test_aw_adopt import _fleet_id, _marker, _planted, _three, job, made, pki
from test_aw_adopt import _listed as _adopt_listed
from test_aw_adopt import _stood as _adopt_stood
from test_aw_adoption import ASKS, LINE, C, F, G, M, Z, _up
from test_aw_adoption_parties import KINDS, RETIRING, _fields
from test_aw_controller_lines import SSHD, _files, _product, _without
from test_aw_create import _open
from test_aw_fleet_export import _made, _no_ask
from test_aw_keylines import _key, _sshd
from test_aw_keys import _stood as _keylines_stood
from test_aw_release_machine import _changed, _listed, _reports, _seams, _stood, _tree

from claude_vm.engine import adoption, configure, create, deploy, fleet, release
from claude_vm.engine.adoption import Asked, Kind, Outcome, Party, Question, Relation
from claude_vm.fleet import export, files, hosts, overrides, paths, record
from claude_vm.fleet import machines as machines_yml
from claude_vm.guest import marker
from claude_vm.hosts.model import Request
from claude_vm.runs import ask
from claude_vm.runs import job as jobs
from claude_vm.schema.words import EXITS
from claude_vm.secret import Secret
from claude_vm.ssh import runner

__all__ = ["job", "made", "pki"]
EACH_WORKER = {"worker_fleet"}
NONE = marker.NONE
# The retired control VM's key, the owner's two, Z's (an active control VM's), and the stand-in VM's name a listed
# machine can never carry.
GONE, OWNERS, OWNERS_TOO, ACTIVE = 31, 32, 33, 34
VM = "dev.lab"
RETIRE = f"{LINE.split()[0]} control --retire"
WAY = f"run {RETIRE} again to finish it, or run {LINE} at a terminal and type {M} when it asks."
HELD = (
    f"{M}: its marker says fleet {F}, controller {C}, the control VM this fleet retired, and its retire has not"
    " finished it: this computer's record says controller none."
)
WHY_NOT = {
    Asked.YES: "A y does not take it: ",
    Asked.ADOPT: "--adopt does not take it: ",
    Asked.PLAIN: "",
    Asked.AGENT: "An agent's tool never adopts or takes a machine: ",
}
FINISHED = (
    f"{M}: taken back from control VM {C}, which this fleet retired (its name typed), into this fleet, {F}, controller"
    f" none: that control VM's key lines are taken out of it. Run {RETIRE} again to close the retire."
)


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet made copies for this module's tests on this worker, made again on each worker (EACH_WORKER)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


def _retired(fleet_id: str, *names: str) -> record.FleetRecord:
    """The record a retire of C writes first (L26): controller none, C kept as retired with its key, names to finish,
    and Z, another control VM, kept active with its own."""
    named = (record.Controller(C, _key(GONE), record.RETIRED), record.Controller(Z, _key(ACTIVE)))
    retiring = record.Retiring(C, names)
    return record.FleetRecord(record.CONTROLLED, fleet_id, record.KNOWN, NONE, None, named, retiring)


# ---------------------------------------------------------------- the record ----


def test_a_raise_lifts_a_record_to_this_format_and_keeps_the_controller_and_the_hand_over() -> None:
    # Card L18j (review 605's F12 and F14): a raise writes FORMAT and the stores, and nothing else of the record.
    where, _ = _made()
    fleet_id, older = _fleet_id(), {**record.KNOWN, "vault": 1}
    record.path(where).unlink()
    record.write(where, record.FleetRecord(1, fleet_id, record.KNOWN))
    assert record.raised(where) == record.FleetRecord(record.FORMAT, fleet_id, record.KNOWN) == record.read(where)
    over = record.HandingOver(C, ())
    for controller, handing in ((record.NONE, over), (C, None)):
        written = record.FleetRecord(record.CONTROLLED, fleet_id, older, controller, handing)
        record.path(where).unlink()
        record.write(where, written)
        raised = dataclasses.replace(written, stores=record.KNOWN)
        assert record.raised(where) == raised == record.read(where), controller


def test_the_record_carries_a_retire_written_exported_and_read_back_equal_and_no_other_shape(monkeypatch, tmp_path):
    # The add-on's format alone: the retired control VM and the machines still to finish, a VM's name among them
    # (L25's), carried whole by an export and kept by a raise; a machine leaves the list, the field gone with the last.
    monkeypatch.setattr(record, "FORMAT", record.CONTROLLED)
    where, key = _made()
    found = record.path(where)
    fleet_id = _fleet_id()
    written = _retired(fleet_id, "pi", VM)
    record.write(where, written)
    assert json.loads(found.read_text())["retiring"] == {"controller": C, "machines": ["pi", VM]}
    assert record.read(where) == written and record.raised(where) is None
    found.unlink()
    record.write(where, dataclasses.replace(written, stores={**record.KNOWN, "vault": 1}))
    assert record.raised(where) == written == record.read(where)
    mine = x25519.Identity.generate()
    export.write(where, key, tmp_path / "fleet.age", recipient=str(mine.to_public()))
    carried = export.read((tmp_path / "fleet.age").read_bytes(), [Secret(str(mine))], _no_ask)[record.FILE]
    assert carried == found.read_bytes()
    found.unlink()
    files.write(found, carried.decode("utf-8"))
    assert record.read(where) == written
    party = adoption.party_of(written)
    assert (party.kind, party.retiring, party.to_finish) == (Kind.COMPUTER, C, frozenset({"pi", VM}))
    assert written.retiring is not None and written.retiring.finished("pi") == record.Retiring(C, (VM,))
    assert record.Retiring(C, (VM,)).finished(VM) is None and record.Retiring(C, ("Pi",)).finished("pi") is None
    base = {"format": 2, "fleet": fleet_id, "stores": dict(record.KNOWN), "controller": NONE,
            "controllers": [{"controller": C, "key": _key(GONE), "state": "retired"}]}  # fmt: skip
    for given in (
        None,
        [],
        {"controller": C},
        {"controller": C, "machines": "pi"},
        {"controller": C, "machines": []},
        {"controller": C, "machines": ["pi"], "done": True},
        {"controller": C, "machines": ["pi", "Pi"]},
        {"controller": C, "machines": ["pi,nas"]},
        {"controller": C, "machines": ["no name"]},
        {"controller": C.upper(), "machines": ["pi"]},
        {"controller": Z, "machines": ["pi"]},
    ):
        found.write_text(json.dumps({**base, "retiring": given}))
        with pytest.raises(record.Unreadable, match="is not a fleet's record"):
            record.read(where)
    active = {**base, "controllers": [{"controller": C, "key": _key(GONE), "state": "active"}]}
    shared = {**base, "controllers": [*base["controllers"], {"controller": Z, "key": _key(GONE), "state": "active"}]}
    handing = {**base, "handing_over": {"controller": C, "machines": ["nas"]}}
    for held in (active, {**base, "controller": C}, shared, handing):
        found.write_text(json.dumps({**held, "retiring": {"controller": C, "machines": ["pi"]}}))
        with pytest.raises(record.Unreadable, match="is not a fleet's record"):
            record.read(where)
    found.write_text(json.dumps({"format": 1, "fleet": fleet_id, "stores": dict(record.KNOWN), "retiring": None}))
    with pytest.raises(record.Unreadable, match="record of format 1: it holds a field that one has not"):
        record.read(where)
    with pytest.raises(ValueError, match="a fleet's record carries a retire from format 2"):
        record.FleetRecord(1, fleet_id, record.KNOWN, NONE, None, (), record.Retiring(C, ("pi",)))
    for retiring in ({"controller": C, "machines": ("pi",)}, record.Retiring(Z, ("pi",))):
        with pytest.raises(ValueError):
            dataclasses.replace(written, retiring=retiring)
    for kind, retiring, to_finish in (
        (Kind.COMPUTER, C, frozenset()),
        (Kind.COMPUTER, NONE, frozenset({"pi"})),
        (Kind.COMPUTER, C.upper(), frozenset({"pi"})),
        (Kind.CLIENT, C, frozenset({"pi"})),
        (Kind.COMPUTER, C, frozenset({"pi", "Pi"})),
        (Kind.COMPUTER, C, frozenset({"pi,nas"})),
        (Kind.COMPUTER, C, {"pi"}),
    ):
        controller = NONE if kind is Kind.COMPUTER else C
        with pytest.raises(adoption.Fault, match="a fault in this party's own files"):
            Party(kind, F, controller, retiring=retiring, to_finish=to_finish)  # type: ignore[arg-type]
    with pytest.raises(adoption.Fault, match="a fault in this party's own files"):
        Party(Kind.COMPUTER, F, NONE, C, frozenset({"nas"}), retiring=C, to_finish=frozenset({"pi"}))


# ---------------------------------------------------------------- the rows ----


def test_a_machine_still_to_finish_is_taken_by_its_typed_name_alone_and_refused_otherwise_naming_the_retire() -> None:
    # On the list, its marker this fleet's naming the retired control VM: the typed name finishes it (an adopt, the
    # computer the actor, the read's token); a y, --adopt, a plain run and an agent's tool refuse it with both values
    # and the retire run again or the typed name, a run with no names too. Every other cell is J6's: another marker on
    # pi, C's marker on a machine off the list (the stale computer's typed name), and the VM's name, no machine's.
    read = _fields(F, C)
    for asked, named in ASKS:
        found = adoption.decide_party(RETIRING, read, asked, machine=M, named=named)
        assert adoption.finishing(RETIRING, read, machine=M)
        row = (Relation.NAMES_CONTROLLER, adoption.SELF, Question.NAME)
        assert (found.relation, found.actor, found.question) == row
        assert found.token == adoption.token_of(read), asked
        if asked is Asked.TYPED:
            assert (found.outcome, found.sentence, found.exit) == (Outcome.ADOPT, FINISHED, EXITS["done"])
            continue
        sentence = f"{HELD} Nothing was changed on it. {_up(WHY_NOT[asked] + WAY)}"
        assert (found.outcome, found.sentence, found.exit) == (Outcome.REFUSE, sentence, EXITS["machine_refused"])
    for machine, (name, other), (asked, named) in product((M, "nas", VM), KINDS.items(), ASKS):
        if machine in (M, VM) and other == read:
            continue
        found = adoption.decide_party(RETIRING, other, asked, machine=machine, named=named)
        j6 = adoption.decide(F, other, asked, machine=machine, named=named)
        want = (j6.outcome, j6.question, j6.sentence, j6.exit)
        assert (found.outcome, found.question, found.sentence, found.exit) == want, (machine, name, asked, named)
    # Only a listed machine is decided, and none carries the VM's name; a run keeps the VM whatever it decided.
    targets = [SimpleNamespace(kind="vm", name=VM), SimpleNamespace(kind=adoption.KIND, name="nas")]
    decided = adoption.Decided(record.first(F), {"nas": read}, {"nas": Asked.PLAIN})
    assert machines_yml.name_refusal(VM) and adoption.kept(decided, targets) == (targets[0],)
    # The list's names are compared in any case, as the runs take them.
    assert adoption.finishing(dataclasses.replace(RETIRING, to_finish=frozenset({"Pi"})), read, machine=M)
    client = Party(Kind.CLIENT, F, Z, retiring=C, to_finish=frozenset({M}))
    assert not adoption.finishing(client, read, machine=M)
    assert adoption.decide_party(client, read, Asked.TYPED, machine=M).relation is Relation.NAMES_OTHER


def test_a_marker_changed_after_its_question_never_matches_and_a_stale_export_is_refused_on_a_handed_over_machine(
    monkeypatch, tmp_path
) -> None:
    # The typed name's write names the read the person was shown (the token); a marker another party wrote since, a
    # restored copy of the control VM or another fleet, gives another, and is decided again as it reads. An export
    # made while the fleet was handed over to C, imported once the retire finished pi, is C's client, which refuses pi
    # (it was not handed over to C), and one made before the hand-over is the stale computer's, J6's row for C's marker.
    shown = adoption.decide_party(RETIRING, _fields(F, C), Asked.TYPED, machine=M)
    for now in (_fields(F, Z), _fields(G, NONE), marker.parse(b"adopted as pi on 2026-12-08\nfleet=" + F.encode()
                + b"\ncontroller=" + C.encode() + b"\n")):  # fmt: skip
        assert adoption.token_of(now) != shown.token, now
        again = adoption.decide_party(RETIRING, now, Asked.PLAIN, machine=M)
        assert again.outcome is Outcome.REFUSE, now
    monkeypatch.setattr(record, "FORMAT", record.CONTROLLED)
    where, key = _made()
    found, fleet_id = record.path(where), _fleet_id()
    handed = record.FleetRecord(record.CONTROLLED, fleet_id, record.KNOWN, C, None, (record.Controller(C, _key(GONE)),))
    for made_then, read, relation, outcome in (
        (handed, _fields(fleet_id, NONE), Relation.NAMES_NONE, Outcome.REFUSE),
        (record.first(fleet_id), _fields(fleet_id, C), Relation.NAMES_CONTROLLER, Outcome.REFUSE),
    ):
        record.write(where, made_then)
        mine = x25519.Identity.generate()
        stale = tmp_path / f"stale-{relation.value}.age"
        export.write(where, key, stale, recipient=str(mine.to_public()))
        record.write(where, dataclasses.replace(_retired(fleet_id, "pi"), stores=made_then.stores))
        carried = export.read(stale.read_bytes(), [Secret(str(mine))], _no_ask)[record.FILE]
        found.unlink()
        files.write(found, carried.decode("utf-8"))
        imported = record.read(where)
        assert imported == made_then
        party = adoption.party_of(imported)
        found_ = adoption.decide_party(party, read, Asked.PLAIN, machine="pi")
        assert (found_.relation, found_.outcome, found_.exit) == (relation, outcome, EXITS["machine_refused"])
        found.unlink()


# ---------------------------------------------------------------- through deploy and release ----


def _finishing_files(fleet_id: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """authorized_keys with the owner's line, a comment, the retired control VM's line and the active one's in the
    product's form, and a blank line; authorized_keys2 with a copy of the retired one's under options and another
    comment, and the owner's other, last with no newline."""
    first = (
        _key(OWNERS, "owner@laptop") + "\n",
        "# kept\n",
        _key(GONE, _product(fleet_id, C)) + "\n",
        _key(ACTIVE, _product(fleet_id, Z)) + "\n",
        "\n",
    )
    return first, (_key(GONE, "a copy", 'from="10.0.0.0/8"') + "\n", _key(OWNERS_TOO, "last, no newline"))


def _naming(name: str, fleet_id: str, controller: str = C) -> bytes:
    return f"adopted as {name} on 2026-12-01\nfleet={fleet_id}\ncontroller={controller}\n".encode()


@dataclasses.dataclass(frozen=True)
class Taken:
    started: deploy.Adopting | None
    said: str
    machines: dict
    files: dict[str, tuple[str, str]]
    first: tuple[str, ...]
    second: tuple[str, ...]


def _taking(made, job, engine_guard, monkeypatch, tmp_path, markers, listed, *, linked=()) -> Taken:
    """deploy.adopting in this process at a terminal for markers' machines, each with its marker and _finishing_files,
    the record retiring C with listed still to finish (Z active); answered gives a y, moved has its marker rewritten
    to another fleet's while asked, every other its name typed; linked's authorized_keys2 a hard link (J17 refuses)."""
    machines = _adopt_listed(made, *markers)
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _adopt_stood(monkeypatch, machines)
    _keylines_stood(monkeypatch, _sshd(tmp_path, SSHD)[0])
    fleet_id, where = _fleet_id(), paths.home(REPO)
    _planted(machines, **{name: data(fleet_id) for name, data in markers.items()})
    first, second = _finishing_files(fleet_id)
    kept = {name: _files(one, first, second) for name, one in machines.items()}
    for name in linked:
        os.link(kept[name][1], kept[name][1].with_name("authorized_keys2.linked"))
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    names = {runner.listed_identity(name): name for name in machines}

    async def answered(ctx, question, default, *_, machine=None, **__):
        name = names[machine]
        if name == "moved":
            _marker(machines["moved"]).write_bytes(_naming("moved", G, NONE))
        return "y" if name == "answered" else name

    monkeypatch.setattr(ask, "ask", answered)

    async def body() -> deploy.Adopting | None:
        ctx = SimpleNamespace(job=job, cancelled=asyncio.Event(), stopping=threading.Event(), emit=job.emit,
                              shield=_open)  # fmt: skip
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            ours = dataclasses.replace(_retired(fleet_id, *listed), stores=opened.fleet.stores)
            plan = deploy.Asked(None, tuple(machines), create.Plan(), configure.Plan(), machines=tuple(machines),
                                terminal=True)  # fmt: skip
            started = await deploy.adopting(ctx, dataclasses.replace(opened, fleet=ours), plan)
            if started is not None:
                await started.held.ended()
            return started

    started = asyncio.run(body())
    files_now = {name: (keys.read_text(), keys2.read_text()) for name, (keys, keys2) in kept.items()}
    return Taken(started, _reports(heard), machines, files_now, first, second)


def test_at_a_terminal_a_deploy_finishes_a_machine_by_its_typed_name_alone(
    made, job, engine_guard, monkeypatch, tmp_path
) -> None:
    """typed (its name typed): its marker this fleet's with controller none, the retired control VM's lines gone from
    both files, every other line as it was, the active one's among them; answered (a y): refused, nothing changed;
    moved (its marker rewritten by another party while it was asked): refused, that marker kept, nothing else changed;
    held (off the list, its marker naming Z, the active control VM): taken by its name typed, every line kept."""
    naming = {name: (lambda fleet_id, name=name: _naming(name, fleet_id)) for name in ("typed", "answered", "moved")}
    markers = {**naming, "held": lambda fleet_id: _naming("held", fleet_id, Z)}
    run = _taking(made, job, engine_guard, monkeypatch, tmp_path, markers, ("typed", "answered", "moved"))
    fleet_id, first, second = _fleet_id(), run.first, run.second
    assert run.started is not None and run.started.failed == 0, run.said[-3000:]
    outcomes = [each.outcome for each in run.started.decisions]
    assert outcomes == [Outcome.ADOPT, Outcome.REFUSE, Outcome.REFUSE, Outcome.ADOPT], run.said
    taken = {name: _marker(run.machines[name]).read_bytes() for name in run.machines}
    assert taken == {"typed": _three("typed", fleet_id), "answered": _naming("answered", fleet_id),
                     "moved": _naming("moved", G, NONE), "held": _three("held", fleet_id)}  # fmt: skip
    assert run.files["typed"] == (_without(first, 2), _without(second, 0)), run.files["typed"]
    # held alone catches _retired without its state filter (review 537's H1): Z's lines would go with it.
    assert run.files["answered"] == run.files["moved"] == run.files["held"] == (_without(first), _without(second))
    assert f"typed: the key line(s) of control VM {C} taken out" in run.said, run.said
    assert "moved: its marker changed while the question was asked" in run.said, run.said
    assert "held: the key line(s)" not in run.said, run.said


def test_a_typed_take_of_a_machine_on_the_list_takes_the_retired_lines_out_whatever_its_marker_and_a_line_left_fails(
    made, job, engine_guard, monkeypatch, tmp_path
) -> None:
    """foreign (on the list, its marker another fleet's, experiment M-5's case 1c): taken by its name typed, the
    retired control VM's lines gone from both files and said, Z's kept; linked (on the list, its marker naming C, its
    authorized_keys2 a hard link): taken, its authorized_keys' line out, the other left and said with --remove-key's
    line, and the run failed."""
    markers = {"foreign": lambda _: _naming("foreign", G, NONE), "linked": lambda fleet_id: _naming("linked", fleet_id)}
    run = _taking(made, job, engine_guard, monkeypatch, tmp_path, markers, tuple(markers), linked=("linked",))
    fleet_id, first, second = _fleet_id(), run.first, run.second
    assert run.started is not None and run.started.failed == 1, run.said[-3000:]
    assert [each.outcome for each in run.started.decisions] == [Outcome.ADOPT, Outcome.ADOPT], run.said
    assert all(_marker(one).read_bytes() == _three(name, fleet_id) for name, one in run.machines.items())
    assert run.files == {"foreign": (_without(first, 2), _without(second, 0)),
                         "linked": (_without(first, 2), _without(second))}, run.files  # fmt: skip
    assert f"foreign: the key line(s) of control VM {C} taken out (1 of ~/.ssh/authorized_keys" in run.said, run.said
    left = f"linked: the key line(s) of control VM {C} were not taken out ("
    assert left in run.said and "--remove-key" in run.said.split(left)[1].split("\n")[0], run.said


def _releasing(job: jobs.Job, name: str, fleet_id: str, *, terminal: bool) -> int:
    """run_machine in this process for name, --confirm given unless at a terminal, this fleet's record retiring C with
    name still to finish, at the add-on's format: its exit status."""

    async def body() -> int:
        ctx = SimpleNamespace(job=job, cancelled=asyncio.Event(), stopping=threading.Event(), emit=job.emit,
                              shield=_open, decline=lambda _: None)  # fmt: skip
        where = paths.home(REPO)
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            npm = overrides.Value("claude_code_install_method", "npm", overrides.RUN)
            ours = dataclasses.replace(_retired(fleet_id, name), stores=opened.fleet.stores)
            host = dataclasses.replace(opened, fleet=ours, values={**opened.values, npm.name: npm})
            return await release.run_machine(ctx, host, release.Asking(name, not terminal, terminal, False))

    return asyncio.run(body())


def test_a_release_refuses_a_machine_still_to_finish_and_takes_out_only_the_record_s_own_lines_unattended(
    made, job, engine_guard, monkeypatch, tmp_path
) -> None:
    """left (at a terminal): nothing asked, refused with both values and the retire's ways, nothing of it changed;
    plain (--confirm, no terminal): refused, the record's controllers' lines alone taken out (J13a's), its marker
    kept naming the retired control VM, its logins left, exit 3."""
    machines = _listed(made, left={}, plain={"login": True})
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    _keylines_stood(monkeypatch, _sshd(tmp_path, SSHD)[0])
    fleet_id = _fleet_id()
    _planted(machines, **{name: _naming(name, fleet_id) for name in machines})
    first, second = _finishing_files(fleet_id)
    kept = {name: _files(one, first, second) for name, one in machines.items()}
    before = {name: _tree(one) for name, one in machines.items()}
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    asked: list[str] = []

    async def entered(ctx, question, default, *_, machine=None, **__):
        asked.append(question)
        return ""

    monkeypatch.setattr(ask, "ask", entered)
    outcomes = {}
    for name, one in machines.items():
        _seams(monkeypatch, one)
        outcomes[name] = _releasing(job, name, fleet_id, terminal=name == "left")
    said = _reports(heard)
    assert outcomes == {"left": EXITS["machine_refused"], "plain": EXITS["machine_refused"]}, said[-3000:]
    assert asked == [], asked
    changed = {name: _changed(before[name], _tree(one)) for name, one in machines.items()}
    assert changed == {"left": set(), "plain": {"home/.ssh/authorized_keys", "home/.ssh/authorized_keys2"}}, changed
    assert (kept["plain"][0].read_text(), kept["plain"][1].read_text()) == (_without(first, 2, 3), _without(second, 0))
    assert all(_marker(one).read_bytes() == _naming(name, fleet_id) for name, one in machines.items())
    refusal = (
        f"left: its marker says fleet {fleet_id}, controller {C}, the control VM this fleet retired, and its retire has"
        f" not finished it: this computer's record says controller none. Nothing was released. A release never"
        f" finishes it: run {RETIRE} again to finish it, or run {LINE.replace(M, 'left')} at a terminal and type left"
        " when it asks."
    )
    assert refusal in said, said
