"""The adopted machines in control --retire and in a take-over (lib/claude_vm/control/retire_machines.py, card L25e;
§16.11; L26's Build, folded into L25 and cut out again; N-23 section 13's points 17 to 21; X73; X76).

In this process, each machine one of the test's own (`Box`, retire_machines.Machine's acts on a list of key lines and a
marker): the judgement before the yes; the person's login proved; step 8 machine by machine (the marker rewritten to
none by the compare-and-write, the retired controller's lines out, aw-auto's keys made the person's and its sessions of
the key ended where the machine opts in, all read back), and what keeps a machine on the list: unreached, a marker
another party wrote (left whole), changed since read, a step in flight landing after the rewrite, a file left. A mixed
fleet through retire_run.py's Here, its VMs stood in at machines.py's seam: the plan names each machine before the yes,
the one record lists both, step 8 empties it, and a stop at each step leaves each machine to one party at most, the
retire again finishing. J16's open point: a machine a typed name finished, and one machines.yml no longer lists, leave
the list; status says the machines left. A take-over's record lists the machines, which control --retire finishes."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import datetime
import os
import threading
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_aw_marker import job as job
from test_control_retire import (
    CONTROLLER,
    FLEET,
    FLEET_KEY,
    OTHER,
    PERSON,
    PROBE,
    PRODUCT,
    SECOND,
    Admin,
    Ctl,
    Over,
    World,
    _client,
    _controlled,
    _home,
    _line,
    _retiring,
)

from claude_vm.cli import status_pool
from claude_vm.control import machines, retire, retire_machines, retire_run
from claude_vm.fleet import mode, paths
from claude_vm.fleet import record as records
from claude_vm.guest import account, keylines, keys, marker, reader
from claude_vm.schema.words import EXITS

WORD = ".ssh/authorized_keys"
DAY = datetime.date(2026, 11, 19)
OWN = keys.parsed(PERSON)
KEY = keys.parsed(FLEET_KEY)
assert OWN is not None and KEY is not None
STRANGER = _line(96, "the owner's laptop")


def _marked(name: str, controller: str = CONTROLLER, fleet: str = FLEET) -> bytes:
    return marker.render(name, DAY, fleet, controller=controller)


class Killed(Exception):
    """The run stopped here, as a lost connection or a Ctrl-C stops it."""


def _form(text: str) -> tuple[bool, str | None, str | None]:
    """As keylines-list reads a line: the product's form where no options stand before it; a read job's line (options
    first, L84's) names its fleet and controller out of that form."""
    words = text.split()
    optioned = len(words) == 4 and not words[0].startswith("ssh-")
    words = words[1:] if optioned else words
    named = len(words) == 3 and words[0].startswith("ssh-") and words[2].startswith("agent-warehouse:fleet=")
    if not named:
        return False, None, None
    _, fleet, controller = words[2].split(":")
    return not optioned, fleet.removeprefix("fleet="), controller.removeprefix("controller=")


def _read_line(seed: int, fleet: str = FLEET, controller: str = CONTROLLER) -> str:
    """A read job's line (L84's add_reader) of key seed naming fleet and controller: restrict, its command forced."""
    return f'restrict,command="aw-read" {_line(seed)} agent-warehouse:fleet={fleet}:controller={controller}'


@dataclasses.dataclass
class Box:
    """A machine of the test's own: the owner's account's key lines, its marker, whether it opts in (aw-auto's lines and
    the sessions of each key open there), whether it is reached, what happens to it (a marker changed under the swap, a
    step in flight landing after the removal, a file or a read line left, aw-auto's keys refused) and its acts in
    order."""

    name: str
    lines: list[str]
    data: bytes | None
    opted: bool = False
    auto: list[str] = dataclasses.field(default_factory=list)
    sessions: set[str] = dataclasses.field(default_factory=set)
    on: bool = True
    differs: bool = False
    lands: bool = False
    stuck: bool = False
    unread: bool = False
    shut: bool = False
    stop: str = ""
    acts: list[str] = dataclasses.field(default_factory=list)

    def step(self, name: str) -> None:
        self.acts.append(name)
        if self.stop == name:
            self.stop = ""
            raise Killed(f"{self.name} {name}")

    def _read(self) -> marker.Absent | marker.Fields | marker.Unreadable:
        return marker.Absent() if self.data is None else marker.parse(self.data)

    def holding(self) -> bool:
        """Whether a line of the retired controller's key stands for an account the machine lets it in by."""
        return any(KEY.data in each for each in (*self.lines, *self.auto))

    async def listed(self) -> keylines.Listed | keylines.NotReached:
        if not self.on:
            return keylines.NotReached("ssh: connect to host: Connection timed out")
        found = []
        for number, each in enumerate(self.lines, 1):
            key = keys.parsed(each)
            if key is not None:
                form, fleet, controller = _form(each)
                own = key.fingerprint == OWN.fingerprint
                found.append(keylines.KeyLine(WORD, number, key.fingerprint, form, fleet, controller, own))
        return keylines.Listed((keylines.File(WORD, "read", account=True),), tuple(found), keylines.SSHD, ())

    async def read(self) -> marker.Read:
        if not self.on:
            return marker.NotReached("ssh: connect to host: Connection timed out")
        return self._read()

    async def swap(self, data: bytes, expect: str, shown: object) -> marker.Swapped:
        if self.differs:
            self.data = _marked(self.name, SECOND)
        now = marker.token(self._read())
        if now != expect:
            return marker.Differs(now)
        self.data = data
        self.step("swap")
        return marker.Done(True)

    async def remove(
        self,
        found: Sequence[keys.Key],
        given: keylines.Given | None,
        read: keylines.Read | None,
        listed: keylines.Listed,
    ) -> keylines.Removed:
        if self.stuck:
            return keylines.Removed((keylines.File(WORD, "refused", why="EACCES"),), keylines.SSHD)
        prints = {each.fingerprint for each in found} | set(given.fingerprints if given else ())
        prints |= set(read.fingerprints if read and not self.unread else ())
        kept = [each for each in self.lines if (key := keys.parsed(each)) is None or key.fingerprint not in prints]
        count, self.lines = len(self.lines) - len(kept), kept
        if self.lands:
            self.data, self.lands = _marked(self.name), False
        self.step("remove")
        return keylines.Removed((keylines.File(WORD, "removed", count=count),), keylines.SSHD)

    async def exact(self) -> account.Outcome:
        if self.shut:
            return account.Refused(5, "sshd")
        self.auto = [PERSON]
        self.step("exact")
        return account.Keyed(True, 0, 0)

    async def end(self, fingerprints: Sequence[str]) -> account.Outcome:
        ended = len(self.sessions & set(fingerprints))
        self.sessions -= set(fingerprints)
        self.step("end")
        return account.Ended(ended)


def _box(name: str, **given) -> Box:
    return Box(name, given.pop("lines", [PERSON, PRODUCT]), given.pop("data", _marked(name)), **given)


def _boxes(*made: Box) -> dict[str, Box]:
    return {each.name: each for each in made}


def _finish(boxes: dict[str, Box], readers: Sequence[str] = ()) -> tuple[retire_machines.Finished, list[str]]:
    done: list[str] = []
    found = retire_machines.finished(
        list(boxes.values()), fleet=FLEET, controller=CONTROLLER, key=KEY, done=done.append, readers=readers
    )
    return asyncio.run(found), done


# ---------------------------------------------------------------- before the yes, and the proof ----


def test_each_machine_is_judged_by_its_marker_before_the_yes_and_nothing_is_changed() -> None:
    """Named for the retired controller: on the list; not reached: on the list, said open to the controller until a
    run finishes it; another fleet's, none, no marker: left. Nothing written on any of them."""
    boxes = _boxes(
        _box("ours"),
        _box("off", on=False),
        _box("theirs", data=_marked("theirs", CONTROLLER, OTHER)),
        _box("free", data=_marked("free", marker.NONE)),
        _box("bare", data=None),
    )
    judged = asyncio.run(retire_machines.judged(list(boxes.values()), FLEET, CONTROLLER))
    ways = {each.name: each.way for each in judged}
    assert ways == {"ours": "listed", "off": "unreached", "theirs": "left", "free": "left", "bare": "left"}, ways
    assert [each.name for each in judged if each.on_list] == ["ours", "off"]
    said = {each.name: each.said for each in judged}
    assert "Connection timed out" in said["off"] and "control --retire run again finishes it" in said["off"], said
    assert f"fleet {OTHER}, controller {CONTROLLER}" in said["theirs"] and "changes nothing" in said["theirs"]
    assert all(not each.acts for each in boxes.values())


def test_the_person_s_login_is_proved_and_a_machine_off_is_told_apart_from_one_that_refuses() -> None:
    """Proved where a line of this computer's key stands on a login of its own; unreached where it gives no answer;
    not proved where no line of the key stands there."""
    boxes = _boxes(_box("a"), _box("off", on=False), _box("keyless", lines=[PRODUCT]))
    found = {each.name: each for each in asyncio.run(retire_machines.proved(list(boxes.values())))}
    assert found["a"] == retire.Proof("a")
    assert found["off"].unreached and "Connection timed out" in found["off"].why
    assert not found["keyless"].unreached and found["keyless"].why.startswith("this computer did not log in"), found


# ---------------------------------------------------------------- step 8, machine by machine ----


def test_step_8_rewrites_the_marker_takes_the_lines_out_ends_aw_auto_s_sessions_and_reads_back() -> None:
    """plain keeps your line, the owner's and another fleet's product line, and loses the retired controller's and
    another key's naming the record's IDs in the product's form; opted's aw-auto holds your keys alone, the controller's
    session there ended and yours kept; both markers name none, written once, keeping the adopted day; each leaves."""
    theirs = f"{_line(140)} agent-warehouse:fleet={OTHER}:controller={CONTROLLER}"
    plain = _box("plain", lines=[PERSON, STRANGER, PRODUCT, PROBE, theirs])
    opted = _box("opted", opted=True, auto=[PERSON, PRODUCT], sessions={KEY.fingerprint, OWN.fingerprint})
    found, done = _finish(_boxes(plain, opted))
    assert done == ["plain", "opted"] and found.refused == (), found
    for each in (plain, opted):
        assert marker.parse(each.data) == marker.Fields(FLEET, marker.NONE), each.name
        assert marker.parse(each.data).adopted == DAY and each.acts.count("swap") == 1
        assert not each.holding()
    assert plain.lines == [PERSON, STRANGER, theirs]
    assert opted.auto == [PERSON] and opted.sessions == {OWN.fingerprint}
    assert plain.acts == ["swap", "remove"] and opted.acts == ["swap", "remove", "exact", "end"], opted.acts
    assert found.said[0].startswith("plain: taken back from the control VM") and keylines.STILL_OPEN in found.said[0]
    assert f"1 session(s) of its key on {account.ACCOUNT} ended" in found.said[1], found.said


def test_a_machine_whose_marker_another_party_wrote_is_left_whole_both_values_said_the_others_finished() -> None:
    """Root wrote another fleet into theirs: nothing taken from it, both values said, refused and on the list; the
    others finish. Off: not reached, said, on the list."""
    theirs = _box("theirs", data=_marked("theirs", marker.NONE, OTHER))
    found, done = _finish(_boxes(_box("a"), theirs, _box("off", on=False)))
    assert done == ["a"] and found.refused == ("theirs",)
    assert theirs.acts == [] and theirs.lines == [PERSON, PRODUCT]
    said = dict(zip(("a", "theirs", "off"), found.said, strict=True))
    assert f"fleet {OTHER}, controller none" in said["theirs"] and f"fleet {FLEET}" in said["theirs"], said
    assert "machines.yml" in said["theirs"] and "Connection timed out" in said["off"]


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ({"differs": True}, "its marker changed since it was read"),
        ({"lands": True}, "a step of its in flight landing after the rewrite"),
        ({"stuck": True}, "was not changed (EACCES)"),
        ({"opted": True, "shut": True}, "keys were not made yours alone"),
        ({"unread": True, "lines": [PERSON, PRODUCT, _read_line(144)]}, "still stands at .ssh/authorized_keys:2"),
    ],
    ids=["changed under the swap", "landed after the rewrite", "a file left", "aw-auto refused", "a read line left"],
)
def test_what_keeps_a_machine_on_the_list_is_said_and_the_retire_again_goes_on(given, expected) -> None:
    """Each case said, the machine kept on the list (done not called), and where nothing more stands in the way the
    retire run again finishes it."""
    box = _box("m", **given)
    found, done = _finish(_boxes(box))
    assert done == [] and expected in found.said[0], found.said
    box.stuck = box.shut = box.differs = box.unread = False
    if given.get("differs"):
        box.data = _marked("m")
    _, again = _finish(_boxes(box))
    assert again == ["m"] and not box.holding() and marker.parse(box.data) == marker.Fields(FLEET, marker.NONE)
    assert box.lines == [PERSON], box.lines


def test_a_machine_a_typed_name_finished_leaves_the_list_and_a_mixed_key_is_said() -> None:
    """J16's open point: a machine whose marker names none and whose files hold no line of the retired controller
    leaves the list with nothing written; a key with the product's line and a plain line of another key's form stays,
    said MIXED."""
    typed = _box("typed", lines=[PERSON], data=_marked("typed", marker.NONE))
    mixed_line = f"{_line(208)} agent-warehouse:fleet={FLEET}:controller={CONTROLLER}"
    mixed = _box("mixed", lines=[PERSON, mixed_line, f"{_line(208)} me@other"])
    found, done = _finish(_boxes(typed, mixed))
    assert done == ["typed", "mixed"] and typed.acts == [] and typed.data == _marked("typed", marker.NONE)
    assert "a line naming the retired control VM was left at .ssh/authorized_keys:2" in found.said[1], found.said


def test_step_8_takes_the_read_job_s_line_out_with_the_product_line_of_the_record_s_controllers_alone() -> None:
    """Review 718's M1: one machine holding the product line and the read job's line of the retired controller, and
    one of a controller the record names before it, loses all three; a read job's line of another fleet, or of a
    controller the record does not name, stays; read back, the machine leaves the list."""
    stays = [_read_line(150, OTHER), _read_line(152, FLEET, OTHER)]
    both = _box("both", lines=[PERSON, PRODUCT, _read_line(144), _read_line(146, FLEET, SECOND), *stays])
    found, done = _finish(_boxes(both), readers=(SECOND,))
    assert done == ["both"] and found.refused == (), found
    assert both.lines == [PERSON, *stays] and both.acts == ["swap", "remove"], both.lines
    assert found.said[0].startswith("both: taken back from the control VM"), found.said


# ---------------------------------------------------------------- a mixed fleet, through Here ----


class Mixed(retire_run.Here):
    """retire_run.Here over world's VMs, stood in at machines.py's seam on one host, and boxes for the machines
    machines.yml lists (retire_machines.reached and listed_names stood in): its routing is the real one."""

    def __init__(self, world: World, boxes: dict[str, Box]) -> None:
        plan = retire.planned(world.home, lambda: tuple(world.vms))
        ctx = SimpleNamespace(stopping=threading.Event(), job=None)
        super().__init__(ctx, world.home, plan, (), None, {})  # type: ignore[arg-type]
        self.hosts = [SimpleNamespace(name="pve")]  # type: ignore[list-item]
        self.stood, self.world, self.boxes = Over(world), world, boxes

    async def planned(self) -> tuple[str, ...]:
        return tuple(self.world.vms)

    async def imported(self, export: Path) -> retire.Imported:
        return await self.stood.imported(export)

    async def standalone(self) -> str:
        return await self.stood.standalone()


def _seam(monkeypatch, world: World, boxes: dict[str, Box]) -> None:
    """machines.py's acts on world's VMs, and the machines' reach yielding boxes by name."""

    async def proved(_ctx, _host, names) -> tuple[retire.Proof, ...]:
        return await Over(world).proved(names)

    async def unkeyed(_ctx, _host, names, found, done, *, fleet: str, controller: str) -> tuple[str, ...]:
        gone = [name for name in names if name not in world.vms]
        for name in gone:
            done(name)
        kept = [name for name in names if name in world.vms]
        return (
            *(f"{name} is no VM of the fleet's pools now." for name in gone),
            *await Over(world).unkeyed(kept, found, done),
        )

    @contextlib.asynccontextmanager
    async def reached(_ctx, _home, names, _environ, _key):
        yield [boxes[name] for name in names]

    monkeypatch.setattr(machines, "listed", lambda _host, _again: tuple(world.vms))
    monkeypatch.setattr(machines, "proved", proved)
    monkeypatch.setattr(machines, "unkeyed", unkeyed)
    monkeypatch.setattr(retire_machines, "reached", reached)
    monkeypatch.setattr(retire_machines, "listed_names", lambda _home: tuple(boxes))


def _retired(world: World, here: Mixed) -> retire.Ended:
    plan = retire.planned(world.home, lambda: tuple(world.vms))
    if plan.stage == retire.FRESH:
        judged = asyncio.run(here.adopted())
        plan = dataclasses.replace(plan, machines=tuple(each.name for each in judged if each.on_list))
    here.plan = plan
    return asyncio.run(retire.retired(world.home, plan, Ctl(world), Admin(world), here, say=lambda _: None))


def _open(world: World, boxes: dict[str, Box]) -> list[str]:
    """The machines left open to the retired controller (its marker naming it, or a line of its key standing) that the
    record's retire list does not name: none, where a stop loses no machine."""
    held = records.read(world.home)
    listed = {name.casefold() for name in (held.retiring.machines if held and held.retiring else ())}
    named = [name for name, box in boxes.items() if box.holding() or box._read() == marker.Fields(FLEET, CONTROLLER)]
    return [name for name in named if name.casefold() not in listed]


STOPS = ("record", "m swap", "m remove", "n swap", "n remove", "n exact", "n end")


@pytest.mark.parametrize("stop", STOPS)
def test_a_mixed_fleet_s_retire_stopped_anywhere_leaves_each_machine_to_one_party_and_the_retire_again_finishes(
    tmp_path, monkeypatch, stop
) -> None:
    """VMs a and b with machines m and n (n opts in) under one controller: one record lists all four, step 8 empties
    it, both markers name none, no line of the retired key stands anywhere. At each stop no machine is left open to the
    retired controller off the record's list, and the retire again finishes from where it stands, each marker written
    once."""
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    boxes = _boxes(_box("m"), _box("n", opted=True, auto=[PERSON, PRODUCT], sessions={KEY.fingerprint}))
    _seam(monkeypatch, world, boxes)
    written = retire._recorded
    if stop == "record":

        def killed(home, plan) -> records.FleetRecord:
            found = written(home, plan)
            assert found.retiring == records.Retiring(CONTROLLER, ("a", "b", "m", "n")), found
            raise Killed("record")

        monkeypatch.setattr(retire, "_recorded", killed)
    else:
        name, act = stop.split()
        boxes[name].stop = act
    with pytest.raises(Killed):
        _retired(world, Mixed(world, boxes))
    assert _open(world, boxes) == [], (stop, records.read(world.home))
    monkeypatch.setattr(retire, "_recorded", written)
    ended = _retired(world, Mixed(world, boxes))
    assert ended.status == EXITS["done"], ended
    assert records.read(world.home) == _retiring()
    assert all(marker.parse(box.data) == marker.Fields(FLEET, marker.NONE) for box in boxes.values())
    assert not any(box.holding() for box in boxes.values()) and boxes["n"].sessions == set()
    assert all(box.acts.count("swap") == 1 for box in boxes.values()), [box.acts for box in boxes.values()]


def test_a_machine_off_is_named_before_the_yes_listed_and_finished_by_the_retire_again(tmp_path, monkeypatch) -> None:
    """Through the command line's run from a client: the plan names m and n, off; n goes on the one list unchanged;
    the run ends 2 with n left, the tokens waiting; status says n still to finish; once on, the retire again at the
    record at none finishes it, exit 0."""
    from test_control_bootstrap import _reports
    from test_control_retire_run import _ended
    from test_control_retire_run import _parties as typed_in

    from claude_vm.control.client import remote
    from claude_vm.schema.words import VERBS

    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    boxes = _boxes(_box("m"), _box("n", on=False))
    _seam(monkeypatch, world, boxes)
    here = Mixed(world, boxes)
    typed_in(monkeypatch, world, here, [FLEET, FLEET])  # type: ignore[arg-type]
    said = _reports(monkeypatch)
    held = records.read(world.home)
    first = remote.client(world.home, held, VERBS["control"], None, {"retire": True}, environ=dict(os.environ))
    _ended()
    out = "\n".join(said)
    assert first == EXITS["failed"] and records.read(world.home) == _retiring("n"), out
    assert retire_run.MACHINES in out and "n: it cannot be reached now" in out and "m: its marker names" in out
    assert "tokens" not in world.calls and "m: taken back from the control VM" in out
    _status_says(world, "n")
    boxes["n"].on = True
    here = Mixed(world, boxes)
    typed_in(monkeypatch, world, here, [FLEET])  # type: ignore[arg-type]
    assert retire_run.control(None, world.home, {"retire": True}, dict(os.environ)) == EXITS["done"]
    assert world.calls[-1] == "standalone" and marker.parse(boxes["n"].data) == marker.Fields(FLEET, marker.NONE)


def test_a_machine_left_whole_ends_the_retire_at_j6_s_refusal_until_machines_yml_no_longer_lists_it(
    tmp_path, monkeypatch
) -> None:
    """theirs's root wrote another fleet's marker after the plan: the retire ends 3 with theirs alone left, whole; once
    machines.yml no longer lists it, the retire again takes it off the list (the pools hold no VM of its name) and
    finishes, exit 0, nothing asked of it."""
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    theirs = _box("theirs")
    boxes = _boxes(_box("m"), theirs)
    _seam(monkeypatch, world, boxes)
    here = Mixed(world, boxes)
    judged = asyncio.run(here.adopted())
    plan = dataclasses.replace(retire.planned(world.home, lambda: tuple(world.vms)), machines=("m", "theirs"))
    assert [each.name for each in judged if each.on_list] == ["m", "theirs"]
    theirs.data = _marked("theirs", marker.NONE, OTHER)
    here.plan = plan
    ended = asyncio.run(retire.retired(world.home, plan, Ctl(world), Admin(world), here, say=lambda _: None))
    assert ended.status == EXITS["machine_refused"] and records.read(world.home) == _retiring("theirs"), ended
    assert theirs.acts == [] and theirs.lines == [PERSON, PRODUCT]
    del boxes["theirs"]
    again = _retired(world, Mixed(world, boxes))
    assert again.status == EXITS["done"] and records.read(world.home) == _retiring(), again
    assert theirs.acts == []


def _status_says(world: World, names: str) -> None:
    """status_inputs.listed's left for the machines machines.yml lists, said as the machines' one line."""
    from claude_vm.cli import status_inputs

    (paths.fleet_dir(world.home) / "machines.yml").write_text(
        "m:\n  address: 192.0.2.10\n  user: dev\nn:\n  address: 192.0.2.11\n  user: dev\n"
    )
    held = records.read(world.home)
    given = status_inputs.listed(world.home, {}, ("none-asked",), environ=dict(os.environ), ours=held)
    assert given["left"] == mode.left(held, ["m", "n"]), given["left"]
    said = status_pool.Listed({**given, "machines": []}).said()
    assert [each["text"] for each in said] == [mode.LEFT.format(controller=CONTROLLER, names=names)], said


# ---------------------------------------------------------------- the take-over ----


def test_a_take_over_s_record_lists_the_machines_and_control_retire_finishes_them(tmp_path, monkeypatch) -> None:
    """A dead controller's mixed fleet: the take-over's record lists a, b and m (n, its marker another fleet's, left,
    said), its rekey asks nothing of m; control --retire past the record then finishes m with no Proxmox call: its
    marker none and its lines out, the failed tell said and gone on from."""
    from test_control_take_over import GIVEN, Dead, Taking

    from claude_vm.control import take_over

    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    boxes = _boxes(_box("m"), _box("n", data=_marked("n", marker.NONE, OTHER)))
    _seam(monkeypatch, world, boxes)
    here = Mixed(world, boxes)

    class Adopting(Taking):
        async def adopted(self) -> tuple[retire_machines.Judged, ...]:
            return await here.adopted()

    taking = Adopting(world)
    made = take_over.Made(Admin(world), taking, taking.rekeyed, lambda: None)  # type: ignore[arg-type]
    plan = take_over.planned(world.home)
    said: list[str] = []
    status = asyncio.run(take_over.taken(world.home, plan, made, GIVEN, PERSON, say=said.append))
    assert status == EXITS["done"], said
    assert records.read(world.home) == _retiring("a", "b", "m")
    assert "rekey a b" in world.calls and boxes["m"].acts == [] and boxes["n"].acts == []
    assert any("n: its marker says fleet" in line for line in said), said
    plan = retire.planned(world.home, lambda: ())
    here = Mixed(world, boxes)
    here.plan = plan
    ended = asyncio.run(retire.retired(world.home, plan, Dead(world), Admin(world), here, say=lambda _: None))
    assert ended.status == EXITS["done"] and records.read(world.home) == _retiring(), ended
    assert marker.parse(boxes["m"].data) == marker.Fields(FLEET, marker.NONE) and not boxes["m"].holding()
    assert boxes["n"].acts == [] and any("was not told it is retired" in line for line in ended.said)


# ---------------------------------------------------------------- through the helper ----


def test_step_8_through_the_helper_on_a_stand_in_machine_rewrites_the_marker_and_takes_the_line_out(
    tmp_path, monkeypatch, engine_guard, job
) -> None:
    """Reached's acts as the helper runs them on F30's stand-in machine (keylines and the marker's compare-and-write;
    this computer's offered key stood in for ssh -G, sshd -T for a stand-in's): the product's line and the read job's
    out (review 718's M1), your line and another fleet's read job's kept byte for byte, the marker none with its
    adopted day, the machine off the list; run again, nothing left to take."""
    import test_control_adopted as adopted_tests
    from aw_machine import target
    from test_aw_keylines import _sshd

    made = adopted_tests._reached(tmp_path, engine_guard, "m")
    one = made["m"]
    folder = f"{one.home}/projects"
    other = keylines.PRODUCT.format(fleet=adopted_tests.OTHER_FLEET, controller=adopted_tests.OTHER)
    read_line = reader.adopted_line(adopted_tests._line(6), one.account, folder, comment=adopted_tests.PRODUCT)
    theirs = reader.adopted_line(adopted_tests._line(7), one.account, folder, comment=other)
    lines = (adopted_tests.PERSON, adopted_tests.OURS, read_line, theirs)
    path = adopted_tests._keys(one, "".join(f"{each}\n" for each in lines))
    name = adopted_tests._slashed(one, adopted_tests._marked("m", CONTROLLER))
    adopted_tests._on_stand_ins(monkeypatch, made)
    monkeypatch.setattr(retire_machines, "PYTHON", "python3")
    monkeypatch.setattr(retire_machines, "SUDO", "sudo")
    person = keys.parsed(adopted_tests.PERSON)
    assert person is not None
    offered = keys.Offered(frozenset({person.fingerprint}))

    async def ours(*_: object) -> keys.Offered:
        return offered

    monkeypatch.setattr(keylines, "_offered", ours)
    sshd, _ = _sshd(tmp_path, "authorizedkeysfile .ssh/authorized_keys")
    for verb in ("list", "remove"):
        real = getattr(keylines, verb)

        async def stood(*args, _real=real, **more):
            return await _real(*args, **more, stand_in=str(sshd))

        monkeypatch.setattr(keylines, verb, stood)
    env = {key: value for key, value in os.environ.items() if key != "SSH_AUTH_SOCK"}
    reached = retire_machines.Reached("m", job, target(one), env, None)
    fleet = adopted_tests.FLEET
    listed = asyncio.run(reached.listed())
    assert isinstance(listed, keylines.Listed) and (listed.source, listed.command) == (keylines.SSHD, False), listed
    for _ in range(2):
        done: list[str] = []
        named = {"fleet": fleet, "controller": CONTROLLER, "key": adopted_tests.KEY, "done": done.append}
        found = asyncio.run(retire_machines.finished([reached], **named))
        assert done == ["m"] and found.refused == (), found
    assert path.read_text() == f"{adopted_tests.PERSON}\n{theirs}\n"
    assert marker.parse(name.read_bytes()) == marker.Fields(fleet, marker.NONE)
    assert marker.parse(name.read_bytes()).adopted == marker.parse(adopted_tests._marked("m")).adopted
