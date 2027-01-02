"""The adopted machines' hand-over at the person's computer (card L20b): control/adopted.py's planned, handed and one
(docs/architecture/engine/11-control.md §16.11; experiment M-4, N-23 section 13's points 8, 11 to 14 and 16).

The machines stand in this process where a table holds the cases: J17's keylines and J5's and L20's marker functions are
replaced, by the target's identity, with a machine of the test's own (`Box`), so the real `Over` and the hand-over's
order run with no process; the controller is one of the test's own (`Ctl`). A step's SIGKILL is an exception no code
of the hand-over catches, raised right after the step's own act. Twice through F2's helper on F30's stand-in machines,
where J17's add and undo and L20's swap meet real files: an owner's edited line and a linked authorized_keys, and a
proof that fails.

- The whole hand-over of two machines with one off: named before the yes, untouched, finished by a run again on a
  record that already names the controller; a stale computer then refused on a handed-over machine with both values.
- A stop after the export, after each of the three steps on each machine, and before the record (M-4's eight stops,
  sixteen there with the controller as a second writer, which point 11 took out), and as each swap begins (review
  617): each finished by a run again with the line once on each machine and no finished marker rewritten, at every
  stop each machine changeable by exactly one party, the computer (a stale one alike) or the controller (M-4's table,
  carried as data), and the record's list the machines whose marker still says none.
- Named before the yes and changed by nobody: a controller that cannot reach a machine, an address that reaches
  another machine (the host key under the machine's name), a machine this computer holds no host key of, a marker
  naming another controller; a record naming another controller refused before anything; a machine off after a
  finished hand-over not put back on the list.
- After the yes: a proof that fails (AuthorizedKeysFile elsewhere, an owner's from=) takes the hand-over's own line out,
  the file as before, and keeps a line the owner edited; a checked machine's proof that fails keeps its line; a line
  edited with options in front found and left; a copy commented out the owner's no, left, said and off the list, so
  the hand-over finishes; a marker changed after the plan left unwritten, the line added taken out unless it names the
  controller now; a hand-over that handed nothing over dropped.
- A typed name at a client meeting a machine on the record's list: that machine's hand-over in this card's order, its
  marker written once by the computer (any after a read root alone may make, root's token said first), with the days
  of this fleet's marker alone.
- A mixed fleet: the pool's mark named first, then the record's copy by J18's mark_copied, and no other write names
  the controller in the record. The exit statuses are J6's for the same meanings.
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import datetime
import os
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_machine import Machine, also_takes, filed, machine, offered, ssh_stand_in, target
from test_aw_marker import OWNER
from test_aw_marker import job as job
from test_aw_run_lock import FreeLease, stood_lock

from claude_vm.control import adopted
from claude_vm.engine import adoption
from claude_vm.engine import init as engine_init
from claude_vm.fleet import paths
from claude_vm.fleet import record as records
from claude_vm.guest import keylines, marker, reader, runlock
from claude_vm.guest import keys as ssh_keys
from claude_vm.schema.words import EXITS
from claude_vm.ssh import runner

FLEET = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
CONTROLLER = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
OTHER = "2b3c4d5e-6f70-4b8c-9d0e-1f2a3b4c5d6e"
OTHER_FLEET = "3c4d5e6f-7081-4c9d-8e0f-1a2b3c4d5e6f"
DAY = datetime.date(2026, 11, 19)
WORD = ".ssh/authorized_keys"
PRODUCT = keylines.PRODUCT.format(fleet=FLEET, controller=CONTROLLER)


def _string(data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + data


def _line(seed: int, comment: str = "", options: str = "") -> str:
    blob = _string(b"ssh-ed25519") + _string(bytes((seed * 7 + at) % 256 for at in range(32)))
    line = f"ssh-ed25519 {base64.b64encode(blob).decode()}"
    return (f"{options} " if options else "") + line + (f" {comment}" if comment else "")


def _key(seed: int) -> ssh_keys.Key:
    found = ssh_keys.parsed(_line(seed))
    assert found is not None
    return found


KEY = _key(1)
PERSON = _line(2, "me@laptop")
OURS = _line(1, PRODUCT)
HOST = _line(3)
ELSE = _line(4)


def _marked(name: str, controller: str = marker.NONE, fleet: str = FLEET) -> bytes:
    return marker.render(name, DAY, fleet, controller=controller)


class Killed(BaseException):
    """A SIGKILL at a step: nothing of the hand-over catches it."""


@dataclasses.dataclass
class Box:
    """A machine of the test's own: its account's key lines, its marker, whether this computer and the controller
    reach it, the host key the controller sees at its address, why the controller's login fails, the step after which
    the run is killed, its marker's writes, the acts on it in order, and whether this computer holds its host key."""

    name: str
    lines: list[str]
    data: bytes | None
    on: bool = True
    seen: bool = True
    host: str = HOST
    shut: str = ""
    stop: str = ""
    writes: int = 0
    acts: list[str] = dataclasses.field(default_factory=list)
    filed: bool = True
    command: bool = False

    def after(self, step: str) -> None:
        self.acts.append(step)
        if self.stop == step:
            self.stop = ""
            raise Killed(f"{self.name} {step}")

    def holding(self) -> list[str]:
        return [each for each in self.lines if KEY.data in each]

    def read(self) -> marker.Absent | marker.Fields | marker.Unreadable:
        return marker.Absent() if self.data is None else marker.parse(self.data)


def _box(name: str, **given) -> Box:
    return Box(name, given.pop("lines", [PERSON]), given.pop("data", _marked(name)), **given)


def _boxes(*made: Box) -> dict[str, Box]:
    return {runner.listed_identity(each.name): each for each in made}


def _form(text: str) -> tuple[bool, str | None, str | None]:
    words = text.split()
    named = words[-1].startswith("agent-warehouse:fleet=") if len(words) > 2 else False
    fleet, controller = (words[-1].split(":")[1][6:], words[-1].split(":")[2][11:]) if named else (None, None)
    return words[0] == "ssh-ed25519" and named, fleet, controller


def _stand_in(monkeypatch, boxes: dict[str, Box]) -> None:
    """J17's add, list and remove and J5's read and L20's swap answered by boxes, by the target's identity."""

    async def add(job, at, key, *, fleet, controller, **_):
        box = boxes[at.identity]
        if not box.on:
            return keylines.NotReached("ssh: connect to host: Connection timed out")
        found = box.holding()
        if any(each.lstrip().startswith("#") for each in found):
            return keylines.File(WORD, "declined")
        if not found:
            box.lines.append(f"{key.type} {key.data} {keylines.PRODUCT.format(fleet=fleet, controller=controller)}")
        box.after("add")
        return keylines.Added(WORD, "held" if found else "added", keylines.SSHD, box.command)

    async def listed(job, at, **_):
        box = boxes[at.identity]
        lines = []
        for number, each in enumerate(box.lines, 1):
            parsed = ssh_keys.parsed(each)
            if parsed is not None:
                form, fleet, controller = _form(each)
                lines.append(keylines.KeyLine(WORD, number, parsed.fingerprint, form, fleet, controller, False))
        return keylines.Listed((keylines.File(WORD, "read", account=True),), tuple(lines), keylines.SSHD, ())

    async def remove(job, at, keys, *, name, listed, **_):
        box = boxes[at.identity]
        gone = [each for each in box.holding() if not each.lstrip().startswith("#")]
        box.lines = [each for each in box.lines if each not in gone]
        box.acts.append("undo")
        return keylines.Removed((keylines.File(WORD, "removed", count=len(gone)),), keylines.SSHD)

    async def read(job, at, **_):
        box = boxes[at.identity]
        return box.read() if box.on else marker.NotReached("ssh: connect to host: Connection timed out")

    async def swap(job, at, data, expect, *, shown, said=None, **_):
        box = boxes[at.identity]
        if box.stop == "swapping":
            box.stop = ""
            raise Killed(f"{box.name} swapping")
        now = marker.token(box.read())
        if expect == marker.ANY:
            assert said is not None
            said(now)
            expect = now
        if now != expect:
            return marker.Differs(now)
        box.data, box.writes = data, box.writes + 1
        box.after("swap")
        return marker.Done(True)

    for module, name, function in (
        (keylines, "add", add),
        (keylines, "list", listed),
        (keylines, "remove", remove),
        (marker, "read", read),
        (marker, "swap", swap),
    ):
        monkeypatch.setattr(module, name, function)

    async def take(over, lost):
        return FreeLease(runlock.Holder(FLEET, "hand-over", 0))

    monkeypatch.setattr(adopted.Over, "take", take)


@dataclasses.dataclass
class Ctl:
    """The controller of the test's own: its scan, the host key a box shows; its proof, a line of its key there not
    commented out and its login let in."""

    boxes: dict[str, Box]
    id: str = CONTROLLER

    def _box(self, name: str) -> Box:
        return self.boxes[runner.listed_identity(name)]

    async def scanned(self, name: str) -> tuple[str, ...] | adopted.Unseen:
        box = self._box(name)
        if not box.seen:
            return adopted.Unseen(f"getaddrinfo {name}: Temporary failure in name resolution")
        return (box.host,)

    async def proved(self, name: str) -> adopted.Proof:
        box = self._box(name)
        if box.shut:
            return adopted.Proof(False, box.shut)
        if not [each for each in box.holding() if not each.lstrip().startswith("#")]:
            return adopted.Proof(False, "Permission denied (publickey).")
        box.after("prove")
        return adopted.Proof(True)


def _home(tmp_path: Path, record: records.FleetRecord | None = None) -> paths.Home:
    home = paths.Home(tmp_path, tmp_path / "state", tmp_path / "key", "variable")
    records.write(home, record or records.first(FLEET))
    return home


def _overs(tmp_path: Path, boxes: dict[str, Box]) -> list[adopted.Over]:
    known = tmp_path / "known_hosts"
    known.write_text("".join(f"{identity} {HOST}\n" for identity, box in boxes.items() if box.filed))
    return [
        adopted.Over(
            box.name,
            None,  # type: ignore[arg-type]
            runner.machine(identity, "192.0.2.1", "dev", Path("/nonexistent"), known_hosts=known),
            KEY,
            FLEET,
            CONTROLLER,
            {},
            None,
        )
        for identity, box in boxes.items()
    ]


def _run(home: paths.Home, ctl: Ctl, overs: list[adopted.Over], **given) -> tuple[adopted.Plan, adopted.Ended]:
    plan = asyncio.run(adopted.planned(home, ctl, overs))
    said: list[str] = []
    ended = asyncio.run(adopted.handed(home, plan, KEY, ctl, overs, say=said.append, **given))
    assert list(ended.said[: len(said)]) == said
    return plan, ended


def _record(home: paths.Home) -> records.FleetRecord:
    found = records.read(home)
    assert found is not None
    return found


def _ways(plan: adopted.Plan) -> dict[str, str]:
    return {each.name: each.way for each in plan.judged}


# ---------------------------------------------------------------- the whole hand-over, and a run again ----


def test_two_machines_one_off_named_before_the_yes_untouched_and_finished_by_a_run_again(tmp_path, monkeypatch):
    a, b = _box("a"), _box("b", on=False, seen=False)
    boxes = _boxes(a, b)
    _stand_in(monkeypatch, boxes)
    home, ctl, overs = _home(tmp_path), Ctl(boxes), _overs(tmp_path, boxes)
    plan, ended = _run(home, ctl, overs)
    assert _ways(plan) == {"a": adopted.HAND, "b": adopted.UNREACHED}
    assert plan.judged[1].said.startswith("b: it cannot be reached now from this computer"), plan.lines()
    assert ended.status == EXITS["failed"] and ended.said[-1].startswith("Still to hand over, on this computer's")
    assert a.acts == ["add", "prove", "swap"] and a.read() == marker.Fields(FLEET, CONTROLLER)
    assert (b.lines, b.data, b.writes, b.acts) == ([PERSON], _marked("b"), 0, [])
    found = _record(home)
    assert found.controller == CONTROLLER and found.handing_over == records.HandingOver(CONTROLLER, ("b",))
    assert [(each.controller, each.key) for each in found.controllers] == [(CONTROLLER, f"{KEY.type} {KEY.data}")]
    b.on = b.seen = True
    plan, ended = _run(home, ctl, overs)
    assert _ways(plan) == {"a": adopted.CHECK, "b": adopted.HAND}
    assert ended.status == EXITS["done"], ended
    assert (a.writes, b.writes, a.acts[3:], b.acts) == (1, 1, ["add", "prove"], ["add", "prove", "swap"])
    assert [a.holding(), b.holding()] == [[OURS], [OURS]]
    found = _record(home)
    assert (found.controller, found.handing_over) == (CONTROLLER, None)
    stale = adoption.decide_party(adoption.party_of(records.first(FLEET)), a.read(), adoption.Asked.PLAIN, machine="a")
    assert stale.outcome is adoption.Outcome.REFUSE and FLEET in stale.sentence and CONTROLLER in stale.sentence


# ---------------------------------------------------------------- the run lock (card L20e) ----


def test_a_machine_whose_run_lock_another_run_holds_is_not_handed_over_and_the_next_one_is(tmp_path, monkeypatch):
    """§16.11 under L20a's lock: each machine's lock taken before its first change, never waited for; a held at once by
    another run is left untouched, said naming whose run, and refused (3), and b is handed over."""
    a, b = _box("a"), _box("b")
    boxes = _boxes(a, b)
    _stand_in(monkeypatch, boxes)
    asked: list[tuple[str, bool]] = []

    async def take(over, lost):
        asked.append((over.name, callable(lost)))
        if over.name == "a":
            return runlock.Busy(runlock.Holder(FLEET, "deploy-9", 0))
        return FreeLease(runlock.Holder(FLEET, "hand-over", 0))

    monkeypatch.setattr(adopted.Over, "take", take)
    home, ctl, overs = _home(tmp_path), Ctl(boxes), _overs(tmp_path, boxes)
    _plan, ended = _run(home, ctl, overs)
    held = adopted.LOCK_HELD.format(name="a", whose=runlock.whose(runlock.Holder(FLEET, "deploy-9", 0)), control="\0")
    before, after = held.split("\0")
    assert asked == [("a", True), ("b", True)] and ended.status == EXITS["machine_refused"], ended
    assert any(each.startswith(before) and each.endswith(after) for each in ended.said), ended.said
    assert (a.acts, a.writes, b.acts) == ([], 0, ["add", "prove", "swap"]), (a.acts, b.acts)


def test_a_lease_lost_during_a_machine_s_hand_over_stops_that_machine_alone(tmp_path, monkeypatch):
    """The coordinator's ruling on L20e's Q5: a's lease lost as its key line is added (its session ended) stops a's
    hand-over there, its failure said and recorded as a's, its lease given up; b is handed over whole."""
    a, b = _box("a"), _box("b")
    boxes = _boxes(a, b)
    _stand_in(monkeypatch, boxes)
    leases: dict[str, FreeLease] = {}
    losing: dict[str, object] = {}

    async def take(over, lost):
        leases[over.name], losing[over.name] = FreeLease(runlock.Holder(FLEET, "hand-over", 0)), lost
        return leases[over.name]

    adding = keylines.add

    async def add(job, at, key, **more):
        found = await adding(job, at, key, **more)
        if boxes[at.identity] is a:
            losing["a"]("its session ended")  # type: ignore[operator]
            await asyncio.sleep(0)
        return found

    monkeypatch.setattr(adopted.Over, "take", take)
    monkeypatch.setattr(keylines, "add", add)
    home, ctl, overs = _home(tmp_path), Ctl(boxes), _overs(tmp_path, boxes)
    _plan, ended = _run(home, ctl, overs)
    lost = adopted.LOCK_LOST.format(name="a", why="its session ended", control="\0").split("\0")[0]
    assert ended.status == EXITS["failed"] and any(each.startswith(lost) for each in ended.said), ended.said
    assert (a.acts, a.writes, b.acts, b.writes) == (["add"], 0, ["add", "prove", "swap"], 1), (a.acts, b.acts)
    assert leases["a"].released and leases["b"].released


def test_a_typed_name_s_one_machine_takes_its_lock_never_waiting_and_a_held_one_is_left(tmp_path, monkeypatch):
    """M5 and L1 of review 634 (FB, FH): one(), a typed name's one machine, takes its lock by Over.take, which asks
    runlock for this fleet's run never waiting (a held machine never hangs a hand-over); a take not reached leaves the
    machine untouched and refused (3), saying why."""
    taking = adopted.Over.take
    listed = _box("listed")
    boxes = _boxes(listed)
    _stand_in(monkeypatch, boxes)
    monkeypatch.setattr(adopted.Over, "take", taking)
    asked: list[dict] = []

    async def take(job, target, **more):
        asked.append({"identity": target.identity, **more})
        return runlock.NotReached("sudo: a password is required")

    monkeypatch.setattr(runlock, "take", take)
    client = dataclasses.replace(
        records.first(FLEET), controller=CONTROLLER, handing_over=records.HandingOver(CONTROLLER, ("listed",))
    )
    home, ctl, overs = _home(tmp_path, client), Ctl(boxes), _overs(tmp_path, boxes)
    decision = adoption.decide_party(adoption.party_of(client), listed.read(), adoption.Asked.TYPED, machine="listed")
    over = dataclasses.replace(overs[0], job=SimpleNamespace(id="hand-over-1"))
    ended = asyncio.run(adopted.one(home, decision, listed.read(), ctl, over, say=lambda _: None))
    [one] = asked
    assert (one["identity"], one["wait"], one["run"]) == (over.target.identity, False, "hand-over-1"), one
    assert one["fleet"] == FLEET, one
    untaken = adopted._said(adopted.LOCK_UNTAKEN, name="listed", why="sudo: a password is required")
    assert ended.status == EXITS["machine_refused"] and ended.said[0] == untaken, ended
    assert (listed.acts, listed.writes) == ([], 0), (listed.acts, listed.writes)


# ---------------------------------------------------------------- the eight stops ----

# M-4's table, "The state after each stop": a's marker and lines, b's, what the computer (and a stale one) may change,
# what the controller may change; and a stop as each swap begins, the state of the proof's (review 617's M2). The
# record's list is the machines whose marker says none, and the one a stop after its swap left before it is taken off.
STOPS = {
    "export": ("none", 0, "none", 0, {"a", "b"}, set()),
    "a add": ("none", 1, "none", 0, {"a", "b"}, set()),
    "a prove": ("none", 1, "none", 0, {"a", "b"}, set()),
    "a swapping": ("none", 1, "none", 0, {"a", "b"}, set()),
    "a swap": ("C", 1, "none", 0, {"b"}, {"a"}),
    "b add": ("C", 1, "none", 1, {"b"}, {"a"}),
    "b prove": ("C", 1, "none", 1, {"b"}, {"a"}),
    "b swapping": ("C", 1, "none", 1, {"b"}, {"a"}),
    "b swap": ("C", 1, "C", 1, set(), {"a", "b"}),
    "record": ("C", 1, "C", 1, set(), {"a", "b"}),
}


def _may(record: records.FleetRecord, boxes: list[Box], own: str | None = None) -> set[str]:
    party = adoption.party_of(record, own=own)
    found = set()
    for box in boxes:
        decision = adoption.decide_party(party, box.read(), adoption.Asked.PLAIN, machine=box.name)
        if decision.outcome is adoption.Outcome.CHANGE and (own is not None or decision.actor == adoption.SELF):
            found.add(box.name)
    return found


@pytest.mark.parametrize("stop", list(STOPS))
def test_a_stop_anywhere_leaves_each_machine_to_one_party_and_a_run_again_finishes(tmp_path, monkeypatch, stop):
    a, b = _box("a"), _box("b")
    boxes = _boxes(a, b)
    _stand_in(monkeypatch, boxes)
    home, ctl, overs = _home(tmp_path), Ctl(boxes), _overs(tmp_path, boxes)
    if stop == "record":

        def killed(home, mark, *_):
            raise Killed("record")

        monkeypatch.setattr(engine_init, "mark_copied", killed)
    elif stop != "export":
        name, step = stop.split()
        {"a": a, "b": b}[name].stop = step
    if stop != "export":
        with pytest.raises(Killed):
            _run(home, ctl, overs)
    held = _record(home)
    said = lambda box: "C" if box.read() == marker.Fields(FLEET, CONTROLLER) else "none"  # noqa: E731
    state = (said(a), len(a.holding()), said(b), len(b.holding()))
    computer, controller = STOPS[stop][4:]
    assert state == STOPS[stop][:4], state
    assert held.controller == records.NONE
    listed = set(held.handing_over.machines) if held.handing_over is not None else set()
    swapped = {stop.split()[0]} if stop.endswith(" swap") else set()
    unnamed = {box.name for box in (a, b) if said(box) == "none"}
    assert listed == (set() if stop == "export" else unnamed | swapped), held
    assert _may(held, [a, b]) == computer == _may(records.first(FLEET), [a, b])
    controller_s = dataclasses.replace(records.first(FLEET), controller=CONTROLLER)
    assert _may(controller_s, [a, b], own=CONTROLLER) == controller
    assert computer | controller == {"a", "b"} and not computer & controller
    monkeypatch.undo()
    _stand_in(monkeypatch, boxes)
    plan, ended = _run(home, ctl, overs)
    assert ended.status == EXITS["done"], ended
    assert (a.holding(), b.holding(), a.writes, b.writes) == ([OURS], [OURS], 1, 1)
    assert (a.read(), b.read()) == (marker.Fields(FLEET, CONTROLLER),) * 2
    assert (_record(home).controller, _record(home).handing_over) == (CONTROLLER, None)


# ---------------------------------------------------------------- named before the yes ----


def test_what_the_plan_names_before_the_yes_is_changed_by_nobody(tmp_path, monkeypatch) -> None:
    unseen, elsewhere = _box("unseen", seen=False), _box("elsewhere", host=ELSE)
    unfiled = _box("unfiled", filed=False)
    held = _box("held", data=_marked("held", OTHER))
    fine = _box("fine")
    boxes = _boxes(unseen, elsewhere, unfiled, held, fine)
    _stand_in(monkeypatch, boxes)
    home, ctl, overs = _home(tmp_path), Ctl(boxes), _overs(tmp_path, boxes)
    plan, ended = _run(home, ctl, overs)
    assert _ways(plan) == {
        "unseen": adopted.UNREACHED,
        "elsewhere": adopted.UNREACHED,
        "unfiled": adopted.UNREACHED,
        "held": adopted.LEFT,
        "fine": adopted.HAND,
    }
    lines = dict(zip(_ways(plan), plan.lines(), strict=True))
    assert "the controller cannot reach it" in lines["unseen"] and "Temporary failure" in lines["unseen"]
    assert "another host key" in lines["elsewhere"] and ssh_keys.parsed(ELSE).fingerprint in lines["elsewhere"]
    assert "holds no host key under its name" in lines["unfiled"] and "aw deploy unfiled files" in lines["unfiled"]
    assert OTHER in lines["held"]
    for box in (unseen, elsewhere, unfiled, held):
        assert (box.acts, box.writes, box.lines) == ([], 0, [PERSON]), box
    assert fine.acts == ["add", "prove", "swap"] and ended.status == EXITS["failed"]
    assert _record(home).handing_over == records.HandingOver(CONTROLLER, ("unseen", "elsewhere", "unfiled"))


def test_a_machine_off_after_a_finished_hand_over_is_not_put_back_on_the_list(tmp_path, monkeypatch) -> None:
    a, b = _box("a"), _box("b")
    boxes = _boxes(a, b)
    _stand_in(monkeypatch, boxes)
    home, ctl, overs = _home(tmp_path), Ctl(boxes), _overs(tmp_path, boxes)
    plan, ended = _run(home, ctl, overs)
    assert ended.status == EXITS["done"] and _record(home).handing_over is None
    b.on = b.seen = False
    plan, again = _run(home, ctl, overs)
    assert _ways(plan)["b"] == adopted.UNREACHED and "is not put back on the hand-over's list" in plan.lines()[1]
    assert again.status == EXITS["failed"] and b.read() == marker.Fields(FLEET, CONTROLLER)
    assert (_record(home).controller, _record(home).handing_over) == (CONTROLLER, None)
    assert not [each for each in again.said if each.startswith("Still to hand over")]


def test_a_record_naming_another_controller_is_refused_before_anything(tmp_path, monkeypatch) -> None:
    a = _box("a")
    boxes = _boxes(a)
    _stand_in(monkeypatch, boxes)
    other = dataclasses.replace(records.first(FLEET), controller=OTHER)
    home, ctl, overs = _home(tmp_path, other), Ctl(boxes), _overs(tmp_path, boxes)
    with pytest.raises(adopted.Refused, match=f"names the controller {OTHER}, not {CONTROLLER}") as refused:
        asyncio.run(adopted.planned(home, ctl, overs))
    assert refused.value.status == EXITS["refused"] == 1
    plan = adopted.Plan(FLEET, CONTROLLER, (adopted.Judged("a", adopted.HAND, a.read(), ""),))
    with pytest.raises(adopted.Refused):
        asyncio.run(adopted.handed(home, plan, KEY, ctl, overs, say=print))
    assert (a.acts, _record(home)) == ([], other)


# ---------------------------------------------------------------- after the yes ----


def test_a_failed_proof_takes_out_the_hand_over_s_own_line_and_keeps_an_owner_s_and_their_no(tmp_path, monkeypatch):
    elsewhere = _box("elsewhere", shut="Permission denied (publickey): AuthorizedKeysFile /etc/ssh/keys/%u")
    edited_line = _line(1, "the controller", 'restrict,from="192.0.2.99",no-pty')
    shut = _box("shut", lines=[PERSON, edited_line], shut="Permission denied (publickey).")
    no = _box("no", lines=[PERSON, f"# {OURS}"])
    edited = _box("edited", lines=[PERSON, _line(1, "renamed by the owner", "no-pty")])
    boxes = _boxes(elsewhere, shut, no, edited)
    _stand_in(monkeypatch, boxes)
    home, ctl, overs = _home(tmp_path), Ctl(boxes), _overs(tmp_path, boxes)
    plan, ended = _run(home, ctl, overs)
    said = dict(zip(_ways(plan), ended.said, strict=False))
    assert elsewhere.lines == [PERSON] and elsewhere.acts == ["add", "undo"] and adopted.UNDONE in said["elsewhere"]
    assert shut.lines == [PERSON, edited_line] and adopted.EDITED in said["shut"]
    assert no.lines == [PERSON, f"# {OURS}"] and "the owner's no" in said["no"] and no.acts == []
    assert edited.acts == ["add", "prove", "swap"] and "found as it stands" in said["edited"]
    assert edited.lines == [PERSON, _line(1, "renamed by the owner", "no-pty")]
    assert [box.writes for box in (elsewhere, shut, no)] == [0, 0, 0] and ended.status == EXITS["failed"]
    assert _record(home).handing_over == records.HandingOver(CONTROLLER, ("elsewhere", "shut"))


def test_a_machine_whose_sshd_names_an_authorized_keys_command_is_refused_before_the_proof(tmp_path, monkeypatch):
    """X77a's dry run, case (b) (L25 against L20b/L20c): a machine the retire's proof refuses (its sshd takes keys from
    an AuthorizedKeysCommand) is refused by the hand-over too, before the controller's proof: the line it added taken
    out again, no marker written, and it stays on the list, said with its way."""
    commanded, plain = _box("commanded", command=True), _box("plain")
    boxes = _boxes(commanded, plain)
    _stand_in(monkeypatch, boxes)
    home, ctl, overs = _home(tmp_path), Ctl(boxes), _overs(tmp_path, boxes)
    plan, ended = _run(home, ctl, overs)
    said = dict(zip(_ways(plan), ended.said, strict=False))
    assert commanded.acts == ["add", "undo"] and commanded.lines == [PERSON] and commanded.writes == 0, commanded
    assert said["commanded"].startswith("commanded: its sshd takes keys from an AuthorizedKeysCommand"), said
    assert adopted.UNDONE in said["commanded"] and plain.acts == ["add", "prove", "swap"], said
    assert ended.status == EXITS["failed"], ended
    assert _record(home).handing_over == records.HandingOver(CONTROLLER, ("commanded",))


def test_a_file_the_account_does_not_own_is_said_in_words_wherever_an_add_left_it() -> None:
    """X77a's dry run, case (a) (L20b): an AuthorizedKeysFile the account does not own is said as UNOWNED, never its
    raw reason, by the hand-over's, the VMs' and a job's sentence alike; any other reason keeps its word."""
    from claude_vm.control import machines

    unowned = keylines.File("/etc/ssh/authorized_keys/%u", "refused", keylines.NOT_THE_ACCOUNTS)
    said = keylines.UNOWNED.format(file=unowned.file)
    assert keylines.unadded(unowned) == adopted._file_said(unowned) == machines._file_said(unowned) == said
    assert keylines.NOT_THE_ACCOUNTS not in said and "give it to the account" in said
    linked = dataclasses.replace(unowned, why="hard-links")
    assert adopted._file_said(linked) == "/etc/ssh/authorized_keys/%u was not changed (hard-links)"


def test_the_owner_s_no_is_left_off_the_list_so_the_hand_over_finishes(tmp_path, monkeypatch) -> None:
    a, no = _box("a"), _box("no", lines=[PERSON, f"# {OURS}"])
    alone = _box("alone", lines=[PERSON, f"# {OURS}"])
    boxes = _boxes(a, no, alone)
    _stand_in(monkeypatch, boxes)
    ctl = Ctl(boxes)
    (tmp_path / "two").mkdir()
    home, overs = _home(tmp_path / "two"), _overs(tmp_path / "two", _boxes(a, no))
    for _ in range(2):
        plan, ended = _run(home, ctl, overs)
        said = dict(zip(_ways(plan), ended.said, strict=False))
        assert ended.status == EXITS["machine_refused"], ended
        assert "the owner's no, so it is left" in said["no"] and "it is off the hand-over's list" in said["no"]
        assert (_record(home).controller, _record(home).handing_over) == (CONTROLLER, None)
        assert not [each for each in ended.said if each.startswith("Still to hand over")]
    assert (no.lines, no.writes, no.acts) == ([PERSON, f"# {OURS}"], 0, [])
    client = adoption.decide_party(adoption.party_of(_record(home)), no.read(), adoption.Asked.PLAIN, machine="no")
    assert "finish the hand-over" not in client.sentence, client
    (tmp_path / "one").mkdir()
    home = _home(tmp_path / "one")
    plan, ended = _run(home, ctl, _overs(tmp_path / "one", _boxes(alone)))
    assert ended.status == EXITS["machine_refused"]
    assert (_record(home).controller, _record(home).handing_over) == (records.NONE, None)


def test_a_checked_machine_s_failed_proof_keeps_its_line_and_the_record_names_the_controller_with_its_key(
    tmp_path, monkeypatch
) -> None:
    kept = _box("kept", lines=[PERSON, OURS], data=_marked("kept", CONTROLLER), shut="Permission denied (publickey).")
    proved = _box("proved", lines=[PERSON, OURS], data=_marked("proved", CONTROLLER))
    boxes = _boxes(kept, proved)
    _stand_in(monkeypatch, boxes)
    home = _home(tmp_path)
    plan, ended = _run(home, Ctl(boxes), _overs(tmp_path, boxes))
    assert _ways(plan) == {"kept": adopted.CHECK, "proved": adopted.CHECK}
    assert ended.status == EXITS["failed"] and adopted.KEPT in ended.said[0]
    assert (kept.lines, kept.acts, kept.writes, proved.writes) == ([PERSON, OURS], ["add"], 0, 0)
    found = _record(home)
    assert (found.controller, found.handing_over) == (CONTROLLER, records.HandingOver(CONTROLLER, ("kept",)))
    assert [(each.controller, each.key) for each in found.controllers] == [(CONTROLLER, f"{KEY.type} {KEY.data}")]
    assert ended.said[-2].endswith(f"(its controller, {CONTROLLER}, {adopted.WHENCE})"), ended.said
    assert ended.said[-1] == adopted._still(("kept",)), "card L99a: it stays on the list until proved, as UNPROVED says"


def test_a_machine_the_list_holds_while_the_record_names_the_controller_comes_off_only_once_proved_again(
    tmp_path, monkeypatch
) -> None:
    """Card L99a: after a rebuild the record names the controller and lists each adopted machine, whose marker and key
    line name it already: one proved comes off the list, nothing rewritten; one whose proof fails and one the
    controller cannot scan stay on it, and one handed already whose proof fails goes back on it (review 745's L1,
    probe PB), the run naming them with control run again; a run again that reaches them empties the list."""
    names = ("proved", "shut", "unseen")
    proved, shut, unseen, back = (
        _box(name, lines=[PERSON, OURS], data=_marked(name, CONTROLLER)) for name in (*names, "back")
    )
    shut.shut, unseen.seen, back.shut = "Permission denied (publickey).", False, "Permission denied (publickey)."
    boxes = _boxes(proved, shut, unseen, back)
    _stand_in(monkeypatch, boxes)
    rebuilt = dataclasses.replace(
        records.first(FLEET), controller=CONTROLLER, handing_over=records.HandingOver(CONTROLLER, names)
    )
    home, overs = _home(tmp_path, rebuilt), _overs(tmp_path, boxes)
    plan, ended = _run(home, Ctl(boxes), overs)
    checked = {"proved": adopted.CHECK, "shut": adopted.CHECK, "back": adopted.CHECK}
    assert _ways(plan) == {**checked, "unseen": adopted.UNREACHED}
    listed = _record(home).handing_over
    assert ended.status == EXITS["failed"] and listed is not None, ended.said
    assert set(listed.machines) == {"shut", "unseen", "back"}, listed
    assert ended.said[-1] == adopted._still(listed.machines) and "aw control run again" in ended.said[-1], ended.said
    told = [each for each in ended.said if each.startswith("back: the controller's login was not proved")]
    assert len(told) == 1 and told[0].endswith("it is on the hand-over's list until it is proved."), ended.said
    assert any(adopted.KEPT in each for each in ended.said), ended.said
    assert [(box.acts, box.writes, box.lines) for box in (proved, shut)] == [
        (["add", "prove"], 0, [PERSON, OURS]),
        (["add"], 0, [PERSON, OURS]),
    ]
    shut.shut, unseen.seen, back.shut = "", True, ""
    plan, ended = _run(home, Ctl(boxes), overs)
    assert ended.status == EXITS["done"], ended.said
    assert (_record(home).controller, _record(home).handing_over) == (CONTROLLER, None)
    assert [(box.writes, box.data) for box in boxes.values()] == [
        (0, _marked(name, CONTROLLER)) for name in (*names, "back")
    ]


def test_a_machine_checked_at_a_first_run_leaves_the_list_only_once_proved_and_the_hand_over_then_finishes(
    tmp_path, monkeypatch
) -> None:
    """Card L99a (review 743's L1, L20f's): at a first run, the record naming no controller, a machine whose marker
    names it already goes on, or stays on, the record's list until its proof, as one handed over does, so one whose
    proof fails stays there, as UNPROVED says; a run again that proves each finishes the hand-over."""
    held, loose = (_box(name, lines=[PERSON, OURS], data=_marked(name, CONTROLLER)) for name in ("held", "loose"))
    fresh = _box("fresh")
    held.shut = loose.shut = "Permission denied (publickey)."
    boxes = _boxes(held, loose, fresh)
    _stand_in(monkeypatch, boxes)
    first = dataclasses.replace(records.first(FLEET), handing_over=records.HandingOver(CONTROLLER, ("held",)))
    home, overs = _home(tmp_path, first), _overs(tmp_path, boxes)
    plan, ended = _run(home, Ctl(boxes), overs)
    assert _ways(plan) == {"held": adopted.CHECK, "loose": adopted.CHECK, "fresh": adopted.HAND}
    assert ended.status == EXITS["failed"] and _record(home).handing_over == records.HandingOver(
        CONTROLLER, ("held", "loose")
    ), ended.said
    assert [each.endswith("it is on the hand-over's list until it is proved.") for each in ended.said[:2]] == [True] * 2
    assert ended.said[-1] == adopted._still(("held", "loose")) and fresh.writes == 1
    held.shut = loose.shut = ""
    plan, ended = _run(home, Ctl(boxes), overs)
    assert ended.status == EXITS["done"], ended.said
    assert (_record(home).controller, _record(home).handing_over) == (CONTROLLER, None)
    assert [box.data for box in (held, loose)] == [_marked(name, CONTROLLER) for name in ("held", "loose")]


def test_a_marker_changed_after_the_plan_is_left_unwritten_and_the_line_added_taken_out(tmp_path, monkeypatch):
    moved, raced = _box("moved"), _box("raced")
    boxes = _boxes(moved, raced)
    _stand_in(monkeypatch, boxes)
    ctl = Ctl(boxes)
    for box in (moved, raced):
        (tmp_path / box.name).mkdir()
        home, overs = _home(tmp_path / box.name), _overs(tmp_path / box.name, _boxes(box))
        plan = asyncio.run(adopted.planned(home, ctl, overs))
        box.data = _marked(box.name, fleet=OTHER_FLEET) if box is moved else _marked(box.name, CONTROLLER)
        said: list[str] = []
        ended = asyncio.run(adopted.handed(home, plan, KEY, ctl, overs, say=said.append))
        assert ended.status == EXITS["machine_refused"] and "its marker changed since it was read" in said[0]
        assert box.writes == 0 and _record(home).handing_over == records.HandingOver(CONTROLLER, (box.name,))
        if box is moved:
            assert (moved.lines, moved.acts, adopted.UNDONE in said[0]) == ([PERSON], ["add", "prove", "undo"], True)
            plan, ended = _run(home, ctl, overs)
            assert _ways(plan) == {"moved": adopted.LEFT} and ended.status == EXITS["machine_refused"]
            assert (_record(home).controller, _record(home).handing_over) == (records.NONE, None)
            assert moved.read().fleet == OTHER_FLEET
        else:
            assert raced.holding() == [OURS] and adopted.NAMED_NOW in said[0]


# ---------------------------------------------------------------- a typed name at a client ----


def test_a_typed_name_at_a_client_hands_that_machine_over_in_order_and_writes_its_marker_once(tmp_path, monkeypatch):
    listed, hidden = _box("listed"), _box("hidden", data=b"\x00")
    boxes = _boxes(listed, hidden)
    _stand_in(monkeypatch, boxes)
    on = records.HandingOver(CONTROLLER, ("listed",))
    client = dataclasses.replace(records.first(FLEET), controller=CONTROLLER, handing_over=on)
    home, ctl, overs = _home(tmp_path, client), Ctl(boxes), _overs(tmp_path, boxes)
    party = adoption.party_of(client)
    said: list[str] = []
    for box, over, read in ((listed, overs[0], listed.read()), (hidden, overs[1], marker.Unreadable("permission"))):
        decision = adoption.decide_party(party, read, adoption.Asked.TYPED, machine=box.name)
        assert (decision.outcome, decision.actor) == (adoption.Outcome.ADOPT, CONTROLLER)
        ended = asyncio.run(adopted.one(home, decision, read, ctl, over, say=said.append))
        assert ended.status == EXITS["done"] and box.acts == ["add", "prove", "swap"] and box.writes == 1
        assert box.read() == marker.Fields(FLEET, CONTROLLER)
    assert said[1].startswith("hidden: root sees ") and said[1].endswith(", which this computer's typed name replaces.")
    assert (_record(home).controller, _record(home).handing_over) == (CONTROLLER, None)
    plain = adoption.decide_party(party, listed.read(), adoption.Asked.PLAIN, machine="listed")
    with pytest.raises(adopted.Refused):
        asyncio.run(adopted.one(home, plain, listed.read(), ctl, overs[0], say=said.append))


def test_a_typed_name_writes_the_days_of_this_fleet_s_marker_alone(tmp_path, monkeypatch) -> None:
    days = (datetime.date(2020, 1, 2), datetime.date(2020, 1, 3))
    other = _box("other", data=marker.render("other", days[0], OTHER_FLEET, days[1]))
    ours = _box("ours", data=marker.render("ours", days[0], FLEET, days[1]))
    boxes = _boxes(other, ours)
    _stand_in(monkeypatch, boxes)
    client = dataclasses.replace(records.first(FLEET), controller=CONTROLLER)
    home, ctl, overs = _home(tmp_path, client), Ctl(boxes), _overs(tmp_path, boxes)
    for box, over in zip((other, ours), overs, strict=True):
        read = box.read()
        decision = adoption.decide_party(adoption.party_of(client), read, adoption.Asked.TYPED, machine=box.name)
        assert asyncio.run(adopted.one(home, decision, read, ctl, over, say=print)).status == EXITS["done"]
    written = [marker.parse(box.data or b"") for box in (other, ours)]
    assert [(each.fleet, each.controller) for each in written] == [(FLEET, CONTROLLER)] * 2
    assert [(each.adopted, each.configured) for each in written] == [(datetime.date.today(), None), days]


# ---------------------------------------------------------------- a mixed fleet ----


def test_a_mixed_fleet_s_record_names_the_controller_by_j18_s_copy_after_the_pool_s_mark_alone(tmp_path, monkeypatch):
    a, b = _box("a"), _box("b", shut="Permission denied (publickey).")
    boxes = _boxes(a, b)
    _stand_in(monkeypatch, boxes)
    home, ctl, overs = _home(tmp_path), Ctl(boxes), _overs(tmp_path, boxes)
    order: list[str] = []
    copying = []
    real_copied, real_write = engine_init.mark_copied, records.write

    def copied(where, mark, *more):
        order.append("record")
        copying.append(True)
        try:
            return real_copied(where, mark, *more)
        finally:
            copying.pop()

    def write(where, record):
        before = records.read(where)
        if before is not None and before.controller != record.controller:
            assert copying, "the record's controller is written by mark_copied alone"
        real_write(where, record)

    async def pool():
        order.append("pool")

    monkeypatch.setattr(engine_init, "mark_copied", copied)
    monkeypatch.setattr(records, "write", write)
    plan, ended = _run(home, ctl, overs, pool=pool)
    assert order == ["pool", "record"] and ended.status == EXITS["failed"]
    assert _record(home).controller == CONTROLLER
    assert _record(home).handing_over == records.HandingOver(CONTROLLER, ("b",))
    order.clear()
    b.shut, a.stop = "", ""
    plan, ended = _run(home, ctl, overs, pool=pool)
    assert order == ["pool", "record"] and ended.status == EXITS["done"]
    assert (_record(home).controller, _record(home).handing_over) == (CONTROLLER, None)


def test_with_no_pool_and_nothing_handed_over_the_record_names_no_controller(tmp_path, monkeypatch) -> None:
    a = _box("a", shut="Permission denied (publickey).")
    boxes = _boxes(a)
    _stand_in(monkeypatch, boxes)
    home = _home(tmp_path)
    plan, ended = _run(home, Ctl(boxes), _overs(tmp_path, boxes))
    assert ended.status == EXITS["failed"]
    found = _record(home)
    assert (found.controller, found.handing_over) == (records.NONE, records.HandingOver(CONTROLLER, ("a",)))


# ---------------------------------------------------------------- the exit statuses ----


def test_the_exit_statuses_are_j6_s_for_the_same_meanings() -> None:
    done, left, failed = EXITS["done"], EXITS["machine_refused"], EXITS["failed"]
    for statuses in ([], [done], [left], [failed], [done, left], [left, failed], [done, failed, left]):
        decisions = [SimpleNamespace(exit=each) for each in statuses if each != failed]
        assert adopted._status(statuses) == adoption.run_exit(decisions, failed=failed in statuses)
    assert adopted.Refused.status == EXITS["refused"]


# ---------------------------------------------------------------- through the helper, on stand-in machines ----


def _reached(tmp_path: Path, engine_guard, *names: str) -> dict[str, Machine]:
    root = tmp_path / "machines"
    made = {name: dataclasses.replace(machine(root, name), identity=runner.listed_identity(name)) for name in names}
    for each in made.values():
        filed(each)
        (each.directory / "slash" / "var" / "lib").mkdir(parents=True)
        for folder in ("slash", "slash/var", "slash/var/lib"):
            (each.directory / folder).chmod(0o755)
    engine_guard.first_on_path(ssh_stand_in(root, made.values()))
    return made


@dataclasses.dataclass
class Stood:
    """The controller on stand-in machines: its scan, a machine's own host key; its proof, a line of its key in the
    account's file, not commented out, and refused where shut names the machine."""

    made: dict[str, Machine]
    shut: frozenset[str] = frozenset()
    id: str = CONTROLLER

    async def scanned(self, name: str) -> tuple[str, ...] | adopted.Unseen:
        return (self.made[name].key,)

    async def proved(self, name: str) -> adopted.Proof:
        text = (self.made[name].home / WORD).read_text()
        lines = [each for each in text.splitlines() if KEY.data in each and not each.startswith("#")]
        return adopted.Proof(bool(lines) and name not in self.shut, "Permission denied (publickey).")


def _on_stand_ins(monkeypatch, made: dict[str, Machine]) -> None:
    roots = {each.identity: (str(each.directory / "slash"), *OWNER) for each in made.values()}
    for verb in ("read", "swap"):
        real = getattr(marker, verb)

        async def stood(job, at, *args, _real=real, **more):
            more.update(stand_in=roots[at.identity], python="python3")
            return await _real(job, at, *args, **more)

        monkeypatch.setattr(marker, verb, stood)
    stood_lock(monkeypatch, roots)
    monkeypatch.setattr(adopted, "PYTHON", "python3")
    monkeypatch.setattr(adopted, "SUDO", "sudo")


def _keys(one: Machine, text: str) -> Path:
    path = one.home / WORD
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.write_text(text)
    path.chmod(0o600)
    return path


def _over(one: Machine, job) -> adopted.Over:
    env = {name: value for name, value in os.environ.items() if name != "SSH_AUTH_SOCK"}
    return adopted.Over(one.name, job, target(one), KEY, FLEET, CONTROLLER, env, None)


def _slashed(one: Machine, data: bytes) -> Path:
    name = one.directory / "slash" / marker.PATH.lstrip("/")
    name.parent.mkdir(mode=0o755, exist_ok=True)
    name.parent.chmod(0o755)
    name.write_bytes(data)
    name.chmod(0o644)
    return name


def test_handed_over_through_the_helper_an_edited_line_left_and_a_linked_file_kept_a_link(
    tmp_path, monkeypatch, engine_guard, job
) -> None:
    made = _reached(tmp_path, engine_guard, "edited", "linked")
    edited_line = _line(1, "the owner's", "no-pty")
    edited = _keys(made["edited"], f"{PERSON}\n{edited_line}\n")
    dotfiles = made["linked"].home / "dotfiles"
    dotfiles.mkdir()
    linked_to = dotfiles / "authorized_keys"
    linked_to.write_text(f"{PERSON}\n")
    linked_to.chmod(0o600)
    (made["linked"].home / ".ssh").mkdir(mode=0o700)
    (made["linked"].home / WORD).symlink_to(linked_to)
    names = {name: _slashed(one, _marked(name)) for name, one in made.items()}
    _on_stand_ins(monkeypatch, made)
    home, ctl = _home(tmp_path), Stood(made)
    overs = [_over(one, job) for one in made.values()]
    plan, ended = _run(home, ctl, overs)
    assert ended.status == EXITS["done"], ended
    assert _ways(plan) == {"edited": adopted.HAND, "linked": adopted.HAND}
    assert edited.read_text() == f"{PERSON}\n{edited_line}\n"
    assert (made["linked"].home / WORD).is_symlink() and linked_to.read_text() == f"{PERSON}\n{OURS}\n"
    for name, path in names.items():
        assert marker.parse(path.read_bytes()) == marker.Fields(FLEET, CONTROLLER), name
    assert (_record(home).controller, _record(home).handing_over) == (CONTROLLER, None)


@dataclasses.dataclass
class Lining(Stood):
    """The controller's proof that put the read job's line on (card L84) and then failed, as a job stopped after it."""

    async def proved(self, name: str) -> adopted.Proof:
        one = self.made[name]
        line = reader.adopted_line(_line(6), one.account, f"{one.home}/projects", comment=PRODUCT)
        (one.home / WORD).write_text((one.home / WORD).read_text() + line + "\n")
        return adopted.Proof(False, "the job was stopped")


def test_a_hand_over_undone_after_its_proof_takes_the_read_job_s_line_out_with_the_key_s(
    tmp_path, monkeypatch, engine_guard, job
) -> None:
    """Review 718's M3: a hand-over undone after its proof put the read job's line on takes that line out with the
    fleet key's, so the file is as it was (UNDONE); another fleet's read job's line stays."""
    made = _reached(tmp_path, engine_guard, "shut")
    one = made["shut"]
    other = keylines.PRODUCT.format(fleet=OTHER_FLEET, controller=OTHER)
    before = f"{PERSON}\n{reader.adopted_line(_line(7), one.account, f'{one.home}/projects', comment=other)}\n"
    path = _keys(one, before)
    _slashed(one, _marked("shut"))
    _on_stand_ins(monkeypatch, made)
    home, ctl = _home(tmp_path), Lining(made)
    plan, ended = _run(home, ctl, [_over(one, job)])
    assert ended.status == EXITS["failed"] and adopted.UNDONE in ended.said[0], ended
    assert "read job" not in ended.said[0] and path.read_text() == before, ended


@pytest.mark.parametrize("refused", [False, True])
def test_a_hand_over_undone_as_aw_auto_takes_the_read_job_s_line_off_the_person_by_its_sudo_or_says_why_not(
    tmp_path, monkeypatch, engine_guard, job, refused
) -> None:
    """Review 727's M1: a machine that opts in is reached as aw-auto, and its hand-over undone after the proof lists
    the person's account through aw-auto's sudo (keylines' person) and takes the read job's line off it there, the
    file as it was; where that listing is refused, the line stays and is said (NOT_UNREAD), the fleet key's taken."""
    made = _reached(tmp_path, engine_guard, "shut")
    one = made["shut"]
    also_takes(tmp_path / "machines", one, "aw-auto", line=PERSON)
    offered(one, PERSON)
    path = _keys(one, f"{PERSON}\n")
    _slashed(one, _marked("shut"))
    _on_stand_ins(monkeypatch, made)
    persons: list[str] = []
    listing = keylines.list

    async def listed(*given, person: str = "", **more) -> keylines.Listed | keylines.NotReached:
        persons.append(person)
        if person and refused:
            return keylines.NotReached("sudo: a password is required")
        return await listing(*given, person=person, **more)

    monkeypatch.setattr(keylines, "list", listed)
    over = dataclasses.replace(_over(one, job), target=target(dataclasses.replace(one, account="aw-auto")))
    home, ctl = _home(tmp_path), Lining(made)
    plan, ended = _run(home, ctl, [dataclasses.replace(over, person=one.account)])
    assert ended.status == EXITS["failed"] and adopted.UNDONE in ended.said[0], ended
    assert one.account in persons, persons
    line = reader.adopted_line(_line(6), one.account, f"{one.home}/projects", comment=PRODUCT)
    unread = adopted.NOT_UNREAD.format(person=one.account, why="sudo: a password is required")
    assert (unread in ended.said[0]) is refused, ended
    assert path.read_text() == f"{PERSON}\n" + (f"{line}\n" if refused else ""), ended


@pytest.mark.parametrize("ending", ["\n", ""], ids=["a last newline", "none"])
def test_a_failed_proof_through_the_helper_leaves_the_file_byte_for_byte_and_the_marker(
    tmp_path, monkeypatch, engine_guard, job, ending
) -> None:
    """Card L89: newline or none at the file's end, the add's newline taken out with its line (M-4's C5)."""
    made = _reached(tmp_path, engine_guard, "shut")
    before = f"# the owner's\n{PERSON}\n\n{_line(5, 'a laptop', 'no-pty')}{ending}"
    path = _keys(made["shut"], before)
    name = _slashed(made["shut"], _marked("shut"))
    _on_stand_ins(monkeypatch, made)
    home, ctl = _home(tmp_path), Stood(made, frozenset({"shut"}))
    plan, ended = _run(home, ctl, [_over(made["shut"], job)])
    assert ended.status == EXITS["failed"] and adopted.UNDONE in ended.said[0], ended
    assert path.read_text() == before and name.read_bytes() == _marked("shut")
    assert _record(home).handing_over == records.HandingOver(CONTROLLER, ("shut",))
