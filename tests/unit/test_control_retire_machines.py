"""The adopted machines in control --retire and in a take-over (lib/claude_vm/control/retire_machines.py, card L25e;
§16.11; L26's Build, folded into L25 and cut out again; N-23 section 13's points 17 to 21; X73; X76).

In this process, each machine one of the test's own (`Box`, retire_machines.Machine's acts on a list of key lines and a
marker): the judgement before the yes; the person's login proved; step 8 machine by machine (the marker rewritten to
none by the compare-and-write, the retired controller's lines out, aw-auto's keys made the person's and its sessions of
each key taken out ended where the product's aw-auto is there, and the owner's account's through its sudo (card L96),
all read back), and what keeps a machine on the list: unreached, a marker another party wrote (left whole, a line of
the key there said), changed since read, a step in flight landing after the rewrite, a file left, a sudo refused or a
login it cannot tell apart, named and said to be closed first (review 741's L4). A mixed fleet through retire_run.py's
Here, its VMs stood in at machines.py's seam: the plan names each machine before the yes, the one record lists both,
step 8 empties it, and a stop at each step leaves each machine to one party at most, the retire again finishing. J16's
open point: a machine a typed name finished, and one machines.yml no longer lists, leave the list; status says the
machines left. A take-over's record lists the machines, which control --retire finishes."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import datetime
import hashlib
import json
import os
import threading
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_aw_marker import job as job
from test_control_retire import (
    CONTROLLER,
    DELIVERED,
    DELIVERED_DIGEST,
    FLEET,
    FLEET_KEY,
    GH_HOSTS,
    GH_OTHER,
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
from claude_vm.control import bootstrap, machines, retire, retire_machines, retire_run, take_over
from claude_vm.engine import release
from claude_vm.fleet import mode, paths
from claude_vm.fleet import record as records
from claude_vm.guest import account, keylines, keys, marker, reader, remote
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS
from claude_vm.secret import Secret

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
    """A machine of the test's own: the owner's account's key lines, its marker, the product's aw-auto where there (its
    lines, None where there is none, the files outside its home its sshd reads, and the sessions of each key open
    there), the sessions of each key open on the owner's account (owned), whether it is reached and its lines read,
    what happens to it (a marker changed under the swap, a step in flight landing after the removal, on aw-auto after
    its sessions ended or making aw-auto after the removal, a file or a read line left, aw-auto's keys refused or a file
    of them removed at each exact (strays), the owner's sessions-end refused, an sshd naming an AuthorizedKeysCommand),
    a gh login a controller delivered (gh) or one not taken out (gh_kept) and its acts in order."""

    name: str
    lines: list[str]
    data: bytes | None
    auto: list[str] | None = None
    outside: int = 0
    sessions: set[str] = dataclasses.field(default_factory=set)
    owned: set[str] = dataclasses.field(default_factory=set)
    refused: account.Outcome | None = None
    strays: list[int] = dataclasses.field(default_factory=list)
    unlisted: bool = False
    auto_unread: bool = False
    auto_made: bool = False
    on: bool = True
    auto_lands: bool = False
    command: bool = False
    differs: bool = False
    lands: bool = False
    stuck: bool = False
    unread: bool = False
    shut: bool = False
    gh: bool = False
    gh_kept: bool = False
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
        return any(KEY.data in each for each in (*self.lines, *(self.auto or ())))

    async def made(self) -> bool:
        return self.auto is not None

    async def listed(self) -> keylines.Listed | keylines.NotReached:
        if not self.on or self.unlisted:
            return keylines.NotReached("ssh: connect to host: Connection timed out")
        return _listing(self.lines, self.command)

    async def listed_auto(self) -> keylines.Listed | keylines.NotReached:
        if self.auto_unread:
            return keylines.NotReached("sudo: a password is required")
        return _listing(self.auto or [])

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
        if self.auto_made:
            self.auto, self.auto_made = [PERSON, PRODUCT], False
            self.sessions.add(KEY.fingerprint)
        self.step("remove")
        return keylines.Removed((keylines.File(WORD, "removed", count=count),), keylines.SSHD)

    async def exact(self) -> account.Outcome:
        if self.shut:
            return account.Refused(5, "sshd")
        changed, self.auto = self.auto != [PERSON], [PERSON]
        self.step("exact")
        return account.Keyed(changed, self.strays.pop(0) if self.strays else 0, self.outside)

    async def end(self, fingerprints: Sequence[str]) -> account.Outcome:
        ended = len(self.sessions & set(fingerprints))
        self.sessions -= set(fingerprints)
        if self.auto_lands:
            self.auto, self.auto_lands = [*(self.auto or ()), PRODUCT], False
            self.sessions.add(KEY.fingerprint)
        self.step("end")
        return account.Ended(ended)

    async def close(self, fingerprints: Sequence[str]) -> account.Outcome:
        if self.refused:
            return self.refused
        ended = len(self.owned & set(fingerprints))
        self.owned -= set(fingerprints)
        self.step("close")
        return account.Ended(ended)

    async def gh_dropped(self) -> tuple[str, tuple[str, ...]]:
        if self.gh_kept:
            return machines.GH_KEPT.format(name=self.name, why="hosts.yml was not written"), ()
        if not self.gh:
            return "", ()
        self.gh = False
        self.step("gh")
        return "", (f"The gh login on {self.name} is taken out.",)


def _listing(lines: Sequence[str], command: bool = False) -> keylines.Listed:
    """lines as keylines-list lists one account's file of them."""
    found = []
    for number, each in enumerate(lines, 1):
        key = keys.parsed(each)
        if key is not None:
            own = key.fingerprint == OWN.fingerprint
            found.append(keylines.KeyLine(WORD, number, key.fingerprint, *_form(each), own))
    return keylines.Listed((keylines.File(WORD, "read", account=True),), tuple(found), keylines.SSHD, (), command)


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
    ending = f"taken out end (on your account, through its sudo, and on the automation account {account.ACCOUNT}"
    assert ending in said["ours"], said
    assert all(not each.acts for each in boxes.values())


def test_the_person_s_login_is_proved_and_a_machine_off_is_told_apart_from_one_that_refuses() -> None:
    """Proved where a line of this computer's key stands on a login of its own; unreached where it gives no answer;
    not proved where no line of the key stands there, or, logged in, where its sshd names an AuthorizedKeysCommand
    (review 729's L6)."""
    boxes = _boxes(_box("a"), _box("off", on=False), _box("keyless", lines=[PRODUCT]), _box("commanded", command=True))
    found = {each.name: each for each in asyncio.run(retire_machines.proved(list(boxes.values())))}
    assert found["a"] == retire.Proof("a")
    assert found["off"].unreached and "Connection timed out" in found["off"].why
    assert not found["keyless"].unreached and found["keyless"].why.startswith("this computer did not log in"), found
    assert found["commanded"].why.startswith("this computer logged in to it with your key, but its sshd"), found


# ---------------------------------------------------------------- step 8, machine by machine ----


def test_step_8_rewrites_the_marker_takes_the_lines_out_ends_aw_auto_s_sessions_and_reads_back() -> None:
    """plain keeps your line, the owner's and another fleet's product line, and loses the retired controller's and
    another key's naming the record's IDs in the product's form; with no aw-auto, the sessions on your account of
    both keys taken out are ended (review 741's L1) and yours kept, and no session is said to last (card L96); opted's
    aw-auto holds your keys alone, the sessions there of both keys taken out ended and yours kept, and those on your
    account too (review 741's L2); both markers name none, written once, keeping the adopted day; each leaves."""
    theirs = f"{_line(140)} agent-warehouse:fleet={OTHER}:controller={CONTROLLER}"
    probe = keys.parsed(PROBE)
    assert probe is not None
    owned = {KEY.fingerprint, OWN.fingerprint, probe.fingerprint}
    plain = _box("plain", lines=[PERSON, STRANGER, PRODUCT, PROBE, theirs], owned=owned)
    opted = _box("opted", lines=[PERSON, PRODUCT, PROBE], auto=[PERSON, PRODUCT], sessions=set(owned), owned=set(owned))
    found, done = _finish(_boxes(plain, opted))
    assert done == ["plain", "opted"] and found.refused == (), found
    for each in (plain, opted):
        assert marker.parse(each.data) == marker.Fields(FLEET, marker.NONE), each.name
        assert marker.parse(each.data).adopted == DAY and each.acts.count("swap") == 1
        assert not each.holding()
    assert plain.lines == [PERSON, STRANGER, theirs]
    assert opted.auto == [PERSON] and opted.sessions == {OWN.fingerprint} and plain.owned == {OWN.fingerprint}
    assert opted.owned == {OWN.fingerprint}, opted.owned
    assert plain.acts == ["swap", "remove", "close"], plain.acts
    assert opted.acts == ["swap", "remove", "exact", "end", "close", "exact"], opted.acts
    plain_said, opted_said = found.said
    assert plain_said.startswith("plain: taken back from the controller") and keylines.STILL_OPEN not in plain_said
    assert "2 session(s) of its keys on the owner's account ended" in plain_said, found.said
    assert f"2 session(s) of its keys on {account.ACCOUNT} ended" in opted_said, found.said
    assert "2 session(s) of its keys on the owner's account ended" in opted_said, found.said
    assert keylines.STILL_OPEN not in opted_said, found.said


def test_aw_auto_keeps_a_machine_listed_until_it_holds_no_line_of_the_key_whatever_machines_yml_says() -> None:
    """Review 729's H1 and L1: the account step is taken where the product's aw-auto is there (made), never by
    machines.yml's automation now, which the Box has not: m, handed over with aw-auto and the controller's line on it,
    stays on the list while aw-auto's keys are not made yours, and while a line lands on aw-auto after its sessions
    ended (read back by account.exact again); then finished, aw-auto yours alone, its session of the key ended and the
    file outside its home said as deploy says it. bare, with no aw-auto, is asked nothing of it."""
    box = _box("m", auto=[PERSON, PRODUCT], sessions={KEY.fingerprint}, shut=True, auto_lands=True, outside=1)
    bare = _box("bare")
    found, done = _finish(_boxes(box, bare))
    assert done == ["bare"] and "keys were not made yours alone" in found.said[0] and box.holding(), found.said
    assert bare.acts == ["swap", "remove", "close"] and "and the automation account" not in found.said[1], found.said
    box.shut = False
    found, done = _finish(_boxes(box))
    assert done == [] and "keys changed again once its sessions of the retired controller's key ended" in found.said[0]
    found, done = _finish(_boxes(box))
    assert done == ["m"] and box.auto == [PERSON] and box.sessions == set() and not box.holding(), found.said
    assert "every file sshd reads for the owner's account and the automation account aw-auto" in found.said[0]
    assert "by any key in the 1 file(s) its sshd also reads keys from for aw-auto outside its home" in found.said[0]


def test_a_machine_whose_marker_another_party_wrote_is_left_whole_both_values_said_the_others_finished() -> None:
    """Root wrote another fleet into theirs: nothing taken from it, both values said with where the retired
    controller's line stands (review 729's M1), refused and on the list, and into hidden, whose lines are not read: that
    said; the others finish. Off: not reached, said, on the list. A run stopping stops at machines.py's RETIRE_STOPPED
    (review 729's L9). A machine the plan left whose lines are not read is said so (review 737's L2)."""
    theirs = _box("theirs", data=_marked("theirs", marker.NONE, OTHER))
    hidden = _box("hidden", data=_marked("hidden", marker.NONE, OTHER), unlisted=True)
    found, done = _finish(_boxes(_box("a"), theirs, _box("off", on=False), hidden))
    assert done == ["a"] and found.refused == ("theirs", "hidden")
    assert theirs.acts == [] and theirs.lines == [PERSON, PRODUCT]
    said = dict(zip(("a", "theirs", "off", "hidden"), found.said, strict=True))
    assert "hidden: its key lines were not read (ssh: connect to host: Connection timed out)" in said["hidden"], said
    assert f"fleet {OTHER}, controller none" in said["theirs"] and f"fleet {FLEET}" in said["theirs"], said
    assert "machines.yml" in said["theirs"] and "Connection timed out" in said["off"]
    assert "the retired controller's key stands on it at .ssh/authorized_keys:2" in said["theirs"], said
    named = {"fleet": FLEET, "controller": CONTROLLER, "key": KEY, "done": done.append}
    with pytest.raises(retire.Refused) as stopped:
        asyncio.run(retire_machines.finished([_box("late")], **named, stopping=lambda: True))
    assert stopped.value.sentence == machines.RETIRE_STOPPED
    away = _box("away", data=_marked("away", CONTROLLER, OTHER), unlisted=True)
    passed = asyncio.run(retire_machines.finished([], **named, passed=[away])).said
    why = "ssh: connect to host: Connection timed out"
    assert passed == (retire_machines.LEFT_UNLISTED.format(name="away", controller=CONTROLLER, why=why),), passed


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ({"differs": True}, "its marker changed since it was read"),
        ({"lands": True}, "a step of its in flight landing after the rewrite"),
        ({"stuck": True}, "was not changed (EACCES)"),
        ({"auto": [PERSON, PRODUCT], "shut": True}, "keys were not made yours alone"),
        ({"unread": True, "lines": [PERSON, PRODUCT, _read_line(144)]}, "still stands at .ssh/authorized_keys:2"),
        ({"data": b"not a marker\n"}, "reads as no marker (content)"),
        (
            {"refused": account.SudoRefused("a password is required")},
            "sessions on the owner's account were not ended (sudo did not run it as root: a password is required); it"
            " stays on the retire's list, and aw control --retire run again goes on from it",
        ),
        (
            {"refused": account.Refused(5, "unlogged", 1, (), ("192.0.2.9 port 40010",))},
            "journal no longer holds): 192.0.2.9 port 40010); it stays on the retire's list, and every run of aw"
            " control --retire stops there until those logins are closed: close them first",
        ),
        (
            {"refused": account.Refused(5, "unowned")},
            "no run of aw control --retire finishes it while its logins carry no loginuid",
        ),
        ({"auto": [PERSON], "strays": [0, 1]}, "keys changed again once its sessions of the retired controller's key"),
        ({"auto_made": True}, "the automation account aw-auto was made there once its lines were read"),
        ({"gh_kept": True}, "the gh login the retired controller delivered was not taken out (hosts.yml"),
    ],
    ids=[
        "changed under the swap",
        "landed after the rewrite",
        "a file left",
        "aw-auto refused",
        "a read line left",
        "a marker unreadable",
        "the owner's sudo refused",
        "a login the owner's sessions-end cannot tell",
        "no loginuid",
        "a file of aw-auto's removed at the read-back",
        "aw-auto made in flight",
        "a gh login kept",
    ],
)
def test_what_keeps_a_machine_on_the_list_is_said_and_the_retire_again_goes_on(given, expected) -> None:
    """Each case said, the machine kept on the list (done not called) and none counted as another party's (an
    unreadable marker no other party's: review 729's L5), and where nothing more stands in the way the retire run again
    finishes it."""
    box = _box("m", **given)
    found, done = _finish(_boxes(box))
    assert done == [] and expected in found.said[0] and found.refused == (), found.said
    assert not isinstance(given.get("refused"), account.Refused) or "goes on from it" not in found.said[0]
    box.stuck = box.shut = box.differs = box.unread = box.gh_kept = False
    box.refused = None
    if given.get("differs") or "data" in given:
        box.data = _marked("m")
    _, again = _finish(_boxes(box))
    assert again == ["m"] and not box.holding() and marker.parse(box.data) == marker.Fields(FLEET, marker.NONE)
    assert box.lines == [PERSON], box.lines


def test_a_machine_a_typed_name_finished_leaves_the_list_and_a_mixed_key_is_said() -> None:
    """J16's open point: a machine whose marker names none and whose files hold no line of the retired controller
    leaves the list with nothing written, its sessions of the key on your account ended all the same (card L96); a key
    with the product's line and a plain line of another key's form stays, said MIXED."""
    typed = _box("typed", lines=[PERSON], data=_marked("typed", marker.NONE), owned={KEY.fingerprint})
    mixed_line = f"{_line(208)} agent-warehouse:fleet={FLEET}:controller={CONTROLLER}"
    mixed = _box("mixed", lines=[PERSON, mixed_line, f"{_line(208)} me@other"])
    found, done = _finish(_boxes(typed, mixed))
    assert done == ["typed", "mixed"] and typed.acts == ["close"] and typed.data == _marked("typed", marker.NONE)
    assert typed.owned == set() and "1 session(s) of its keys on the owner's account ended" in found.said[0], found.said
    assert "a line naming the retired controller was left at .ssh/authorized_keys:2" in found.said[1], found.said


def test_step_8_takes_the_read_job_s_line_out_with_the_product_line_of_the_record_s_controllers_alone() -> None:
    """Review 718's M1: one machine holding the product line and the read job's line of the retired controller, and
    one of a controller the record names before it, loses all three; a read job's line of another fleet, or of a
    controller the record does not name, stays; read back, the machine leaves the list, the sessions of each key
    taken out on your account ended, of a key kept not (review 741's L1)."""
    stays = [_read_line(150, OTHER), _read_line(152, FLEET, OTHER)]
    owned = {each.fingerprint for seed in (144, 146, 150) if (each := keys.parsed(_line(seed))) is not None}
    both = _box("both", lines=[PERSON, PRODUCT, _read_line(144), _read_line(146, FLEET, SECOND), *stays], owned=owned)
    found, done = _finish(_boxes(both), readers=(SECOND,))
    assert done == ["both"] and found.refused == (), found
    assert both.lines == [PERSON, *stays] and both.acts == ["swap", "remove", "close"], both.lines
    kept = keys.parsed(_line(150))
    assert kept is not None and both.owned == {kept.fingerprint}, both.owned
    assert found.said[0].startswith("both: taken back from the controller"), found.said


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
    async def reached(_ctx, _home, names, _environ, _key, _joined=""):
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
        machines, passed = ([each.name for each in judged if each.on_list is on] for on in (True, False))
        plan = dataclasses.replace(plan, machines=tuple(machines), passed=tuple(passed))
    here.plan = plan
    return asyncio.run(retire.retired(world.home, plan, Ctl(world), Admin(world), here, say=lambda _: None))


def _open(world: World, boxes: dict[str, Box]) -> list[str]:
    """The machines left open to the retired controller (its marker naming it, or a line of its key standing) that the
    record's retire list does not name: none, where a stop loses no machine."""
    held = records.read(world.home)
    listed = {name.casefold() for name in (held.retiring.machines if held and held.retiring else ())}
    named = [name for name, box in boxes.items() if box.holding() or box._read() == marker.Fields(FLEET, CONTROLLER)]
    return [name for name in named if name.casefold() not in listed]


STOPS = ("record", "m swap", "m remove", "m close", "n swap", "n remove", "n exact", "n end")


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
    boxes = _boxes(_box("m", owned={KEY.fingerprint}), _box("n", auto=[PERSON, PRODUCT], sessions={KEY.fingerprint}))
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
    assert not any(box.holding() for box in boxes.values()) and boxes["n"].sessions == boxes["m"].owned == set()
    assert all(box.acts.count("swap") == 1 for box in boxes.values()), [box.acts for box in boxes.values()]


def test_a_machine_off_is_named_before_the_yes_listed_and_finished_by_the_retire_again(tmp_path, monkeypatch) -> None:
    """Through the command line's run from a client: the plan names m and n, off, and other, another fleet's; n goes on
    the one list unchanged, counted apart from the VMs (review 729's L3); the run ends 2 with n left, the tokens
    waiting, other's line of the retired key said and nothing changed on it (review 729's M1); status says n still to
    finish; once on, the retire again at the record at none finishes it, exit 0."""
    from test_control_bootstrap import _reports
    from test_control_retire_run import _ended
    from test_control_retire_run import _parties as typed_in

    from claude_vm.control.client import remote
    from claude_vm.schema.words import VERBS

    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    boxes = _boxes(_box("m"), _box("n", on=False), _box("other", data=_marked("other", CONTROLLER, OTHER)))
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
    assert "tokens" not in world.calls and "m: taken back from the controller" in out
    assert "with 2 VM(s) and 2 adopted machine(s) of the fleet on its list" in out, out
    assert "other: the retire changed nothing on it" in out and "stands on it at .ssh/authorized_keys:2" in out, out
    assert boxes["other"].acts == [] and boxes["other"].lines == [PERSON, PRODUCT]
    _status_says(world, "n")
    boxes["n"].on = True
    here = Mixed(world, boxes)
    typed_in(monkeypatch, world, here, [FLEET])  # type: ignore[arg-type]
    assert retire_run.control(None, world.home, {"retire": True}, dict(os.environ)) == EXITS["done"]
    assert world.calls[-1] == "standalone" and marker.parse(boxes["n"].data) == marker.Fields(FLEET, marker.NONE)


def test_a_machine_left_whole_ends_the_retire_at_j6_s_refusal_until_machines_yml_no_longer_lists_it(
    tmp_path, monkeypatch
) -> None:
    """theirs's root wrote another fleet's marker after the plan: the retire ends 3 with theirs alone left, whole, where
    the retired key's line stands on it said; once machines.yml no longer lists it, the retire again takes it off the
    list as a machine gone from machines.yml, not a VM gone from the pools (review 729's M1), and finishes, exit 0,
    nothing asked of it."""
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
    assert any("theirs: its marker says" in line and "authorized_keys:2" in line for line in ended.said), ended.said
    del boxes["theirs"]
    again = _retired(world, Mixed(world, boxes))
    assert again.status == EXITS["done"] and records.read(world.home) == _retiring(), again
    assert theirs.acts == [] and retire_machines.GONE.format(name="theirs") in again.said, again.said
    assert not any("theirs is no VM" in line for line in again.said), again.said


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


def test_status_names_a_machine_only_the_export_lists_while_the_retire_holds_it_with_its_way_off(tmp_path) -> None:
    """Card L98b (review 746's L2): while the record's retire holds j, which the export's machines.yml alone lists
    (retire.JOINED), status names it with m in the retire's line and says its way off (JOINED_WAY); listed here, or this
    computer's since (retire.MINE), it is named once with no way off; the retire.json of another controller's retire,
    or no retire, names it not."""
    from claude_vm.cli import status_inputs

    world = World(_home(tmp_path, _retiring("m", "j")))
    _client(world.home)
    retire._keep(world.home, CONTROLLER, **{retire.JOINED: JOINED_LIST})
    listing = paths.fleet_dir(world.home) / "machines.yml"

    def said(text: str) -> list[str]:
        listing.write_text(text)
        ours = records.read(world.home)
        given = status_inputs.listed(world.home, {}, ("none-asked",), environ=dict(os.environ), ours=ours)
        return [each["text"] for each in status_pool.Listed({**given, "machines": []}).said()]

    m, j = "m:\n  address: 192.0.2.10\n  user: dev\n", "J:\n  address: 192.0.2.12\n  user: dev\n"
    both = mode.LEFT.format(controller=CONTROLLER, names="m, j")
    assert said(m) == [both, retire_machines.way_off("j")]
    assert "j is listed by the controller's machines.yml alone" in said(m)[1]
    assert said(m + j) == [both]
    retire._keep(world.home, CONTROLLER, **{retire.MINE: ["j"]})
    assert said(m) == [both]
    kept = paths.retire_record(world.home)
    kept.write_text(kept.read_text().replace(f'"{CONTROLLER}"', '"another"'))
    assert said(m) == [mode.LEFT.format(controller=CONTROLLER, names="m")]
    retire._keep(world.home, CONTROLLER, **{retire.JOINED: JOINED_LIST})
    records.write(world.home, _controlled())
    assert said(m) == []


def test_the_vault_refused_at_the_proof_is_said_as_itself_and_only_retired_controllers_read_lines_go(
    tmp_path, monkeypatch
) -> None:
    """Review 729's L2: a vault key refused while the machines are proved stops the retire with the vault's own
    sentence, never as a file not written. L8: the read job's lines step 8 takes are the record's retired controllers'
    alone, never an active one's."""
    from claude_vm.fleet import sealed

    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    boxes = _boxes(_box("m"))
    _seam(monkeypatch, world, boxes)
    here = Mixed(world, boxes)

    def refused() -> None:
        raise sealed.Refused("error: no vault key opens the fleet's vault here")

    here.vault_key = refused  # type: ignore[assignment]
    ended = _retired(world, here)
    assert ended.said[-1] == "error: no vault key opens the fleet's vault here", ended.said
    found = records.read(world.home)
    assert found is not None and boxes["m"].acts == []
    key, active = (" ".join(_line(seed).split()[:2]) for seed in (150, 152))
    named = (records.Controller(SECOND, key, records.RETIRED), records.Controller(OTHER, active))
    records.write(world.home, dataclasses.replace(found, controllers=(*found.controllers, *named)))
    assert here._readers() == (SECOND,), records.read(world.home)


# ---------------------------------------------------------------- the take-over ----


def test_a_take_over_s_record_lists_the_machines_and_control_retire_finishes_them(tmp_path, monkeypatch) -> None:
    """A dead controller's mixed fleet: the take-over's record lists a, b and m (n, its marker another fleet's, left,
    said), its rekey asks nothing of m, and its words count, plan and finish m as a machine control --retire takes
    back, never a VM to rekey (review 729's L3); control --retire past the record then finishes m with no Proxmox call:
    its marker none and its lines out, the failed tell said and gone on from."""
    from test_control_take_over import GIVEN, Dead, Taking

    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    boxes = _boxes(_box("m"), _box("n", data=_marked("n", marker.NONE, OTHER)))
    _seam(monkeypatch, world, boxes)
    here = Mixed(world, boxes)

    class Adopting(Taking):
        async def adopted(self, taking: bool = False) -> tuple[retire_machines.Judged, ...]:
            return await here.adopted(taking)

    taking = Adopting(world)
    made = take_over.Made(Admin(world), taking, taking.rekeyed, lambda: None)  # type: ignore[arg-type]
    plan = take_over.planned(world.home)
    said: list[str] = []
    status = asyncio.run(take_over.taken(world.home, plan, made, GIVEN, PERSON, say=said.append))
    assert status == EXITS["done"], said
    assert records.read(world.home) == _retiring("a", "b", "m")
    assert "rekey a b" in world.calls and boxes["m"].acts == [] and boxes["n"].acts == []
    assert any("n: its marker says fleet" in line for line in said), said
    out = "\n".join(said)
    assert "with 2 VM(s) and 1 adopted machine(s)" in out and "m: its marker names the controller" in out, out
    assert "it goes on the record's list as it is" in out and "after the record, its marker is rewritten" not in out
    finish = "also takes back the adopted machines m on its list before it deletes anything of the controller: each"
    assert said[-1].startswith("aw control --retire") and finish in said[-1], said[-1]
    again = take_over.again_planned(world.home, take_over.planned(world.home))
    assert again[0].endswith("this computer's key on a, b goes on.") and len(again) == 2, again
    assert again[1].startswith("The adopted machines m stay on the retire's list, and aw control --retire"), again
    plan = retire.planned(world.home, lambda: ())
    here = Mixed(world, boxes)
    here.plan = plan
    ended = asyncio.run(retire.retired(world.home, plan, Dead(world), Admin(world), here, say=lambda _: None))
    assert ended.status == EXITS["done"] and records.read(world.home) == _retiring(), ended
    assert marker.parse(boxes["m"].data) == marker.Fields(FLEET, marker.NONE) and not boxes["m"].holding()
    assert boxes["n"].acts == [] and any("was not told it is retired" in line for line in ended.said)


# ---------------------------------------------------------------- a joined computer's, and the plan's left ----


JOINED_LIST = (
    "m:\n  address: 192.0.2.10\n  user: dev\nj:\n  address: 192.0.2.12\n  user: dev\n  port: 2222\n"
    "k:\n  address: 192.0.2.13\n  user: dev\n"
)


def _exported(target: Path, to: object, folder: dict[str, bytes], passphrase: str = "") -> Path:
    """A controller's export at target as its export job writes it (job/backup.py's archive), sealed to to: its store
    holding a fleet token, its identity wrapped for to (a hand-back) or behind passphrase's slot (the scheduled export a
    take-over imports), and folder, the fleet's folder by member name."""
    from test_control_retire_admin import TOKEN

    from claude_vm.control.job import backup as exporting
    from claude_vm.control.keys import store
    from claude_vm.fleet import export

    (target.parent / f"{target.name}.store").mkdir()
    slots = {store.PASSPHRASE: Secret(passphrase)} if passphrase else {}
    kept = store.Store.create(target.parent / f"{target.name}.store", slots)
    kept.put("token@pve", Secret(TOKEN))
    public = str(to.to_public())  # type: ignore[attr-defined]
    wrap = None if passphrase else kept.wrapped(public)
    plain = exporting.archive(export.packed(b"s"), kept.exported(), {}, 0.0, {}, wrap, folder)
    target.write_bytes(exporting.sealed(plain, (public,)))
    return target


class Joining(Mixed):
    """Mixed whose import is the real one (client/handback.py) of export, a hand-back or, by passphrase, a take-over's
    export; the stand-in controller's hold then answers the digest that import opened, as the real one's would."""

    def __init__(self, world: World, boxes: dict[str, Box], export: Path, passphrase: str = "") -> None:
        super().__init__(world, boxes)
        self.export, self.passphrase = export, passphrase

    async def imported(self, export: Path) -> retire.Imported:
        from claude_vm.control.client import handback

        given = {"passphrase": Secret(self.passphrase)} if self.passphrase else {}
        imported = handback.imported(self.world.home, CONTROLLER, self.export, os.environ, **given)
        self.world.digest = imported.digest
        return imported


def _joined(tmp_path: Path, monkeypatch, **j: object) -> tuple[World, dict[str, Box], object]:
    """A computer joined to the fleet whose machines.yml lists m alone, where the controller's lists m, j (adopted at
    another computer, its marker naming the controller) and k (another fleet's marker, the retired key's line on the
    owner's account); its key to the controller's saves."""
    from test_control_retire_admin import _saves_key

    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    boxes = _boxes(_box("m"), _box("j", **j), _box("k", data=_marked("k", CONTROLLER, OTHER)))
    _seam(monkeypatch, world, boxes)
    monkeypatch.setattr(retire_machines, "listed_names", lambda _home: ("m",))
    return world, boxes, _saves_key(world.home)


def test_a_joined_computer_s_retire_refuses_a_machine_only_the_export_lists_it_cannot_reach_then_finishes_it(
    tmp_path, aw_home, engine_guard, monkeypatch
) -> None:
    """Review 729's M2, through a real hand-back carrying the controller's machines.yml: j, which only it lists, not
    reached, refuses the retire before the record, nothing changed on any machine; reached, it is judged after the
    import, said, put on the one record beside m and finished as m is, and k, left by its marker, is read after the
    record and the retired key's line standing there said. Judged before the hold, nothing is held (review 746's
    M1)."""
    from claude_vm.fleet import machines as listed_machines

    aw_home.mkdir()
    world, boxes, key = _joined(tmp_path, monkeypatch, on=False)
    folder = {records.FILE: records.path(world.home).read_bytes(), listed_machines.FILE: JOINED_LIST.encode()}
    export = _exported(tmp_path / "handed.age", key, folder)
    first = _retired(world, Joining(world, boxes, export))
    assert first.status == EXITS["failed"] and records.read(world.home) == _controlled(), first.said
    assert first.said[-1].startswith("error: the controller's machines.yml lists j, which yours does not"), first.said
    assert "cannot reach it now (j: ssh: connect to host" in first.said[-1], first.said[-1]
    assert "the controller was not held" in first.said[-1] and "hold" not in world.calls, world.calls
    assert all(box.acts == [] for box in boxes.values()), [box.acts for box in boxes.values()]
    boxes["j"].on = True
    again = _retired(world, Joining(world, boxes, export))
    out = "\n".join(again.said)
    assert again.status == EXITS["done"] and records.read(world.home) == _retiring(), out
    assert retire_machines.JOINED in out and "j: its marker names the controller" in out, out
    assert "k: its marker says fleet" in out and "with 2 VM(s) and 2 adopted machine(s)" in out, out
    assert "j: taken back from the controller" in out and not boxes["j"].holding(), out
    assert marker.parse(boxes["j"].data) == marker.Fields(FLEET, marker.NONE)
    assert "k: the retire changed nothing on it" in out and "stands on it at .ssh/authorized_keys:2" in out, out
    assert boxes["k"].acts == [] and boxes["m"].acts.count("swap") == 1


def test_a_joined_computer_s_take_over_lists_a_machine_only_the_export_lists_and_control_retire_finishes_it(
    tmp_path, aw_home, engine_guard, monkeypatch
) -> None:
    """Through a real scheduled export opened by the passphrase: the take-over judges j, which only the export's
    machines.yml lists, lists it on its record beside m, names both as machines control --retire takes back, never VMs
    to key; control --retire past the record finishes j and reads k, the plan's left, after the take-over (review
    737's P1)."""
    from test_control_take_over import GIVEN, PASSPHRASE, Dead, Taking, _scrypt

    from claude_vm.fleet import machines as listed_machines

    aw_home.mkdir()
    _scrypt(monkeypatch)
    world, boxes, key = _joined(tmp_path, monkeypatch)
    folder = {records.FILE: records.path(world.home).read_bytes(), listed_machines.FILE: JOINED_LIST.encode()}
    here = Joining(world, boxes, _exported(tmp_path / "last.age", key, folder, PASSPHRASE), PASSPHRASE)

    class Adopting(Taking):
        async def taken_in(self, export: Path, passphrase: Secret, again: object) -> retire.Imported:
            return await here.imported(export)

        async def adopted(self, taking: bool = False) -> tuple[retire_machines.Judged, ...]:
            return await here.adopted(taking)

        async def joined(self, taking: bool = False, vms: Sequence[str] | None = None) -> retire.Joined:
            return await here.joined(taking, vms=vms)

    taking = Adopting(world)
    made = take_over.Made(Admin(world), taking, taking.rekeyed, lambda: None)  # type: ignore[arg-type]
    said: list[str] = []
    plan = take_over.planned(world.home)
    status = asyncio.run(take_over.taken(world.home, plan, made, GIVEN, PERSON, say=said.append))
    out = "\n".join(said)
    assert status == EXITS["done"] and records.read(world.home) == _retiring("a", "b", "m", "j"), out
    assert "j: its marker names the controller" in out and "it goes on the record's list as it is" in out, out
    assert "rekey a b" in world.calls and boxes["j"].acts == [] and "adopted machines m, j on its list" in out, out
    again = take_over.again_planned(world.home, take_over.planned(world.home))
    assert again[0].endswith("key on a, b goes on.") and again[1].startswith("The adopted machines m, j stay"), again
    plan = retire.planned(world.home, lambda: ())
    here.plan = plan
    ended = asyncio.run(retire.retired(world.home, plan, Dead(world), Admin(world), here, say=lambda _: None))
    assert ended.status == EXITS["done"] and records.read(world.home) == _retiring(), ended.said
    assert marker.parse(boxes["j"].data) == marker.Fields(FLEET, marker.NONE) and not boxes["j"].holding()
    assert any(line.startswith("k: the retire changed nothing on it") for line in ended.said), ended.said


def test_a_machine_only_the_export_lists_is_reached_at_the_export_s_entry(tmp_path, monkeypatch) -> None:
    """retire_machines.reached takes a machine only joined (the export's machines.yml) lists from that entry, its
    address, user and port, and this computer's own through requested from machines.yml, in names' order."""
    home = _home(tmp_path, _controlled())
    (paths.fleet_dir(home) / "machines.yml").write_text("m:\n  address: 192.0.2.10\n  user: dev\n")
    _reaching(monkeypatch, home)

    async def found() -> list[tuple[str, str, int, tuple[str, ...]]]:
        ctx = SimpleNamespace(job=None)
        reaching = retire_machines.reached(ctx, home, ["m", "j"], {}, None, JOINED_LIST)  # type: ignore[arg-type]
        async with reaching as reached:
            return [(each.name, each.target.address, each.target.port, each.keys) for each in reached]

    assert asyncio.run(found()) == [("m", "dev@192.0.2.10", 22, (PERSON,)), ("j", "dev@192.0.2.12", 2222, (PERSON,))]


def _reaching(monkeypatch, home: paths.Home) -> None:
    """retire_machines.reached's own road stood in below it: the fleet's machines opened at no host, each target its
    entry's address, port and user, and the person's key the settings' alone."""
    from claude_vm.engine import configure, init_machines, routes
    from claude_vm.engine import fleet as fleets

    class Host(contextlib.nullcontext):
        environ: dict[str, str] = {}

    @dataclasses.dataclass(frozen=True)
    class At:
        name: str
        address: str
        port: int
        alone: bool = False

    class Route:
        async def targets(self, given):
            return tuple(At(each.name, f"{each.user}@{each.address}", each.port) for each in given)

    async def settle(*_: object, **__: object) -> Route:
        return Route()

    monkeypatch.setattr(fleets, "open_machines", lambda *_, **__: Host())
    monkeypatch.setattr(fleets, "requested", lambda _, names, **__: SimpleNamespace(targets=fleets.listed(home, names)))
    monkeypatch.setattr(routes, "settle", settle)
    keyed = {"vm_ssh_public_keys": SimpleNamespace(value=[PERSON])}
    monkeypatch.setattr(configure, "listed_settings", lambda *_: keyed)
    monkeypatch.setattr(init_machines, "password_of", lambda *_: None)


def test_the_proof_before_the_record_reaches_a_machine_only_the_export_lists_through_the_real_reach(
    tmp_path, monkeypatch
) -> None:
    """Review 746's H1: Here.proved hands reached the export's machines.yml that retire.json keeps, so j, which only it
    lists, is proved at that entry beside m, never refused UNOPENED (retire_machines.reached's own road, not _seam)."""
    home = _home(tmp_path, _controlled())
    _client(home)
    (paths.fleet_dir(home) / "machines.yml").write_text("m:\n  address: 192.0.2.10\n  user: dev\n")
    _reaching(monkeypatch, home)
    retire._keep(home, CONTROLLER, **{retire.JOINED: JOINED_LIST})
    seen: list[tuple[str, str, int]] = []

    async def proved(found: Sequence[retire_machines.Machine]) -> tuple[retire.Proof, ...]:
        seen.extend((each.name, each.target.address, each.target.port) for each in found)  # type: ignore[attr-defined]
        return tuple(retire.Proof(each.name) for each in found)

    monkeypatch.setattr(retire_machines, "proved", proved)
    plan = retire.planned(home, lambda: ())
    here = retire_run.Here(SimpleNamespace(job=None), home, plan, (), None, {})  # type: ignore[arg-type]
    assert asyncio.run(here.proved(["m", "j"])) == (retire.Proof("m"), retire.Proof("j"))
    assert seen == [("m", "dev@192.0.2.10", 22), ("j", "dev@192.0.2.12", 2222)]


def test_the_machines_the_plan_left_are_read_in_whichever_run_s_step_8_on_both_accounts(tmp_path, monkeypatch) -> None:
    """Review 737's M1: the machines the plan left are kept in retire.json beside the record's machines and read in the
    step 8 of the run that reaches it, here the run again after a stop between the record and step 8 (P2), with no VM
    and no machine on the record's list: a line of the retired key on the owner's account and on aw-auto, where passwd
    shows it (P4), said; aw-auto's lines unread, said; nothing changed on any."""
    world = World(_home(tmp_path, _controlled()), vms={}, sshkeys={})
    _client(world.home)
    boxes = _boxes(
        _box("other", data=_marked("other", CONTROLLER, OTHER)),
        _box("auto", lines=[PERSON], data=_marked("auto", CONTROLLER, OTHER), auto=[PERSON, PRODUCT]),
        _box("hidden", lines=[PERSON], data=None, auto=[PRODUCT], auto_unread=True),
    )
    _seam(monkeypatch, world, boxes)
    written = retire._recorded

    def killed(home, plan) -> records.FleetRecord:
        written(home, plan)
        raise Killed("record")

    monkeypatch.setattr(retire, "_recorded", killed)
    with pytest.raises(Killed):
        _retired(world, Mixed(world, boxes))
    kept = retire._kept(world.home, CONTROLLER)
    assert kept[retire.PASSED] == ["other", "auto", "hidden"] and records.read(world.home) == _retiring(), kept
    monkeypatch.setattr(retire, "_recorded", written)
    ended = _retired(world, Mixed(world, boxes))
    said = {line.split(":")[0]: line for line in ended.said}
    assert ended.status == EXITS["done"], ended.said
    assert said["other"].startswith("other: the retire changed nothing"), said
    assert said["other"].endswith("at .ssh/authorized_keys:2: take it out by hand."), said["other"]
    assert f"stands on it at .ssh/authorized_keys:2 ({account.ACCOUNT}): take it out" in said["auto"], said["auto"]
    unread = f"hidden: its key lines were not read ({account.ACCOUNT}'s: sudo: a password is required)"
    assert said["hidden"].startswith(unread) and all(box.acts == [] for box in boxes.values()), said
    assert said["hidden"].endswith("the retire reads it no more, so look there by hand (review 746's L1)."), said


def test_a_machine_the_plan_left_is_read_once_and_dropped_from_retire_json(tmp_path, monkeypatch) -> None:
    """A run whose step 8 read other, the plan's left, drops it from retire.json, so the run again that finishes n, off
    at the first, says nothing of other again (review 737's M1: dropping each once read)."""
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    boxes = _boxes(_box("n", on=False), _box("other", data=_marked("other", CONTROLLER, OTHER)))
    _seam(monkeypatch, world, boxes)
    first = _retired(world, Mixed(world, boxes))
    assert first.status == EXITS["failed"] and retire._kept(world.home, CONTROLLER)[retire.PASSED] == [], first.said
    assert any(line.startswith("other: the retire changed nothing") for line in first.said), first.said
    boxes["n"].on = True
    again = _retired(world, Mixed(world, boxes))
    assert again.status == EXITS["done"] and records.read(world.home) == _retiring(), again.said
    assert not any(line.startswith("other") for line in again.said), again.said


def test_a_joined_machine_s_judging_after_the_hold_names_give_up_and_the_hold(
    tmp_path, aw_home, engine_guard, monkeypatch
) -> None:
    """Review 746's M1: j, reached at the judging before the hold and lost by the one after it, refuses the retire
    before the record with the hold named and --give-up, which lifts it."""
    from claude_vm.fleet import machines as listed_machines

    aw_home.mkdir()
    world, boxes, key = _joined(tmp_path, monkeypatch)
    folder = {records.FILE: records.path(world.home).read_bytes(), listed_machines.FILE: JOINED_LIST.encode()}
    here = Joining(world, boxes, _exported(tmp_path / "handed.age", key, folder))

    class Lost(Ctl):
        async def hold(self) -> retire.Hold:
            boxes["j"].on = False
            return await super().hold()

    plan = retire.planned(world.home, lambda: tuple(world.vms))
    judged = asyncio.run(here.adopted())
    here.plan = plan = dataclasses.replace(plan, machines=tuple(each.name for each in judged if each.on_list))
    ended = asyncio.run(retire.retired(world.home, plan, Lost(world), Admin(world), here, say=lambda _: None))
    assert ended.status == EXITS["failed"] and records.read(world.home) == _controlled(), ended.said
    assert "but the controller stays held" in ended.said[-1] and "aw control --retire --give-up" in ended.said[-1]
    assert "aw deploy j" in ended.said[-1] and all(box.acts == [] for box in boxes.values()), ended.said[-1]


def test_a_joined_machine_on_the_record_another_s_then_dead_leaves_the_list_by_machines_yml_and_the_retire_finishes(
    tmp_path, aw_home, engine_guard, monkeypatch
) -> None:
    """Review 746's H2: j, which only the export lists, on the record, its marker another's after it and then off,
    keeps the retire at exit 3 and 2, each line naming its way off (JOINED_WAY); listed here, it is this computer's for
    good (retire.MINE), and taken out again it leaves the list as GONE, so the retire reaches steps 9 and 10."""
    from claude_vm.fleet import machines as listed_machines

    aw_home.mkdir()
    world, boxes, key = _joined(tmp_path, monkeypatch)
    folder = {records.FILE: records.path(world.home).read_bytes(), listed_machines.FILE: JOINED_LIST.encode()}
    export = _exported(tmp_path / "handed.age", key, folder)
    written = retire._recorded

    def turned(home: paths.Home, plan: retire.Plan) -> None:
        written(home, plan)
        boxes["j"].data = _marked("j", CONTROLLER, OTHER)

    monkeypatch.setattr(retire, "_recorded", turned)
    way = "j is listed by the controller's machines.yml alone, not by yours: list it in machines.yml here"
    first = _retired(world, Joining(world, boxes, export))
    said = {line.split(":")[0]: line for line in first.said}
    assert first.status == EXITS["machine_refused"] and records.read(world.home) == _retiring("j"), first.said
    assert said["j"].startswith("j: its marker says fleet") and way in said["j"], said["j"]
    boxes["j"].on = False
    second = _retired(world, Joining(world, boxes, export))
    lost = [line for line in second.said if line.startswith("j was not reached")]
    assert second.status == EXITS["failed"] and len(lost) == 1 and way in lost[0], second.said
    monkeypatch.setattr(retire_machines, "listed_names", lambda _home: ("m", "j"))
    third = _retired(world, Joining(world, boxes, export))
    assert third.status == EXITS["failed"] and not any(way in line for line in third.said), third.said
    assert retire._kept(world.home, CONTROLLER)[retire.MINE] == ["m", "j"]
    monkeypatch.setattr(retire_machines, "listed_names", lambda _home: ("m",))
    fourth = _retired(world, Joining(world, boxes, export))
    assert fourth.status == EXITS["done"] and records.read(world.home) == _retiring(), fourth.said
    assert retire_machines.GONE.format(name="j") in fourth.said and {"tokens", "removed"} <= set(world.calls)


def test_a_joined_computer_s_take_over_lists_a_machine_only_the_export_lists_it_cannot_reach_with_its_way_off(
    tmp_path, aw_home, engine_guard, monkeypatch
) -> None:
    """Review 746's H3: the take-over never refuses j, which only the export lists and this computer cannot reach (off,
    or its host key not pinned here): it goes on the record's list as it is, its way off said, the take-over finishes,
    and control --retire after it keeps j, that way named again. The export's list is read with the VMs the take-over
    found (review 748's L1)."""
    from test_control_take_over import GIVEN, PASSPHRASE, Dead, _scrypt

    from claude_vm.fleet import machines as listed_machines

    aw_home.mkdir()
    _scrypt(monkeypatch)
    world, boxes, key = _joined(tmp_path, monkeypatch, on=False)
    folder = {records.FILE: records.path(world.home).read_bytes(), listed_machines.FILE: JOINED_LIST.encode()}
    here = Joining(world, boxes, _exported(tmp_path / "last.age", key, folder, PASSPHRASE), PASSPHRASE)
    taking = _adopting(world, here)
    read_with: list[object] = []
    joining = taking.joined

    async def joined(taking: bool = False, vms: Sequence[str] | None = None) -> retire.Joined:
        read_with.append(vms)
        return await joining(taking, vms=vms)

    taking.joined = joined
    made = take_over.Made(Admin(world), taking, taking.rekeyed, lambda: None)  # type: ignore[arg-type]
    said: list[str] = []
    plan = take_over.planned(world.home)
    status = asyncio.run(take_over.taken(world.home, plan, made, GIVEN, PERSON, say=said.append))
    out = "\n".join(said)
    assert read_with == [("a", "b")], read_with
    way = "j is listed by the controller's machines.yml alone, not by yours: list it in machines.yml here"
    assert status == EXITS["done"] and records.read(world.home) == _retiring("a", "b", "m", "j"), out
    assert "j: it cannot be reached now from this computer (ssh: connect to host" in out and way in out, out
    plan = retire.planned(world.home, lambda: ())
    here.plan = plan
    ended = asyncio.run(retire.retired(world.home, plan, Dead(world), Admin(world), here, say=lambda _: None))
    lost = [line for line in ended.said if line.startswith("j was not reached")]
    assert ended.status == EXITS["failed"] and records.read(world.home) == _retiring("j"), ended.said
    assert len(lost) == 1 and way in lost[0] and boxes["j"].acts == [], ended.said


def test_a_joined_computer_whose_machines_yml_changed_sends_none_before_the_export_and_finishes_one_adopted_elsewhere(
    tmp_path, aw_home, engine_guard, monkeypatch
) -> None:
    """Review 748's H2 (P2's shape): at a joined computer whose machines.yml (m alone) changed since it last sent
    (m and x), the retire sends nothing before its export, so j, adopted at another computer, is judged, recorded and
    finished; x, which this computer sent and took out since, not reached, is said as its removal, never UNJOINED.
    The stand-in controller makes a sent text its copy and its export's list, as Opened._relist does."""
    from claude_vm.control.client import state as client_state
    from claude_vm.control.client import transport
    from claude_vm.fleet import machines as listed_machines

    aw_home.mkdir()
    world, boxes, key = _joined(tmp_path, monkeypatch)
    boxes["x"] = _box("x", on=False)
    (paths.fleet_dir(world.home) / "machines.yml").write_text("m:\n  address: 192.0.2.10\n  user: dev\n")
    old = "m:\n  address: 192.0.2.10\n  user: dev\nx:\n  address: 192.0.2.14\n  user: dev\n"
    kept = {"sent": old, bootstrap.LISTING_TAKEN: hashlib.sha256(old.encode()).hexdigest()}
    (client_state.folder(world.home) / bootstrap.LISTING).write_text(json.dumps(kept))
    record = records.path(world.home).read_bytes()
    folder = {records.FILE: record, listed_machines.FILE: (JOINED_LIST + old.split("dev\n", 1)[1]).encode()}
    here = Joining(world, boxes, _exported(tmp_path / "handed.age", key, folder))
    sends: list[str] = []

    class Session:
        def call(self, method: str, params: dict[str, object]) -> object:
            text = str(params["text"])
            sends.append(text)
            copy = {records.FILE: record, listed_machines.FILE: text.encode()}
            here.export = _exported(tmp_path / f"sent{len(sends)}.age", key, copy)
            return {"digest": hashlib.sha256(text.encode()).hexdigest(), "listed": True}

        def end(self) -> None:
            pass

        def close(self) -> None:
            pass

    monkeypatch.setattr(transport, "connect", lambda *_: Session())
    ended = _retired(world, here)
    out = "\n".join(ended.said)
    assert ended.status == EXITS["done"] and sends == [] and records.read(world.home) == _retiring(), out
    assert "j: its marker names the controller" in out and "j: taken back from the controller" in out, out
    assert marker.parse(boxes["j"].data) == marker.Fields(FLEET, marker.NONE) and not boxes["j"].holding()
    assert printer.said(retire_machines.REMOVED_HERE, {"name": "x"}) in ended.said and boxes["x"].acts == [], out


@pytest.mark.parametrize(
    ("listed", "imports"), [(None, 1), ("", 1), ("f" * 64, 2), (hashlib.sha256(b"").hexdigest(), 1)]
)
def test_a_change_to_the_controller_s_machines_yml_alone_before_the_hold_takes_the_import_again(
    tmp_path, monkeypatch, listed: str | None, imports: int
) -> None:
    """Review 746's L5: the hold's digest of the controller's machines.yml, where it answers one, is compared with the
    one imported (retire.JOINED, here none): another takes the import again, the hand-back's digest unchanged. The
    review of Formal #3's finding 1 (H1): an empty machines.yml's digest is the none the import kept."""
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    boxes = _boxes(_box("m"))
    _seam(monkeypatch, world, boxes)

    class Listing(Ctl):
        async def hold(self) -> retire.Hold:
            held = await super().hold()
            return dataclasses.replace(held, listed=listed if self.world.calls.count("hold") == 1 else None)

    here = Mixed(world, boxes)
    plan = retire.planned(world.home, lambda: tuple(world.vms))
    here.plan = plan = dataclasses.replace(plan, machines=("m",))
    ended = asyncio.run(retire.retired(world.home, plan, Listing(world), Admin(world), here, say=lambda _: None))
    assert ended.status == EXITS["done"] and world.calls.count("import") == imports, (ended.said, world.calls)


def test_aw_auto_is_read_only_where_passwd_shows_it() -> None:
    """Review 746's L3 (F1): a machine with no aw-auto in passwd has only the owner's lines read; its listed_auto,
    which would fail, is never asked."""
    box = _box("other", data=_marked("other", CONTROLLER, OTHER), auto=None, auto_unread=True)
    standing = asyncio.run(retire_machines._standing(box, FLEET, CONTROLLER, KEY, ()))  # type: ignore[arg-type]
    assert standing == ([".ssh/authorized_keys:2"], ""), standing


def test_a_machine_the_plan_left_that_no_machines_yml_lists_now_is_dropped_unread(tmp_path, monkeypatch) -> None:
    """Review 746's L4 (F2): retire.PASSED's names that neither machines.yml lists now leave retire.json unread, and
    the one listed is kept to be read."""
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    boxes = _boxes(_box("other"))
    _seam(monkeypatch, world, boxes)
    retire._keep(world.home, CONTROLLER, **{retire.PASSED: ["gone", "other"]})
    here = Mixed(world, boxes)
    assert here._passed() == ["other"] and retire._kept(world.home, CONTROLLER)[retire.PASSED] == ["other"]


def test_the_export_s_machines_yml_is_read_with_the_fleet_s_vms(tmp_path, monkeypatch) -> None:
    """Review 746's L6: a name the export's machines.yml gives a machine that is also a VM of the plan refuses the
    retire's reading of it (JOINED_UNREAD, naming --give-up: review 748's L2), never a machine beside the VM; a
    take-over reads it with the VMs it found (its L1) and, unread, goes on without it, JOINED kept empty (its L2)."""
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    _seam(monkeypatch, world, _boxes(_box("m")))
    retire._keep(world.home, CONTROLLER, **{retire.JOINED: "a:\n  address: 192.0.2.14\n  user: dev\n"})
    here = Mixed(world, _boxes(_box("m")))
    with pytest.raises(retire.Refused, match="the controller's machines.yml") as refused:
        here._joined()
    assert "a" in refused.value.sentence and "aw control --retire --give-up drops" in refused.value.sentence, refused
    here.plan = dataclasses.replace(here.plan, vms=())
    taken = asyncio.run(here.joined(taking=True, vms=("a", "b")))
    assert taken.said[0].startswith("The controller's machines.yml the export carries is not read") and not taken.listed
    assert retire._kept(world.home, CONTROLLER)[retire.JOINED] == "" and here._joined() == ()


def _adopting(world: World, here: Joining) -> Any:
    """The take-over's acts at world (test_control_take_over's Taking), its import, judging and joined machines
    here's."""
    from test_control_take_over import Taking

    class Adopting(Taking):
        async def taken_in(self, export: Path, passphrase: Secret, again: object) -> retire.Imported:
            return await here.imported(export)

        async def adopted(self, taking: bool = False) -> tuple[retire_machines.Judged, ...]:
            return await here.adopted(taking)

        async def joined(self, taking: bool = False, vms: Sequence[str] | None = None) -> retire.Joined:
            return await here.joined(taking, vms=vms)

    return Adopting(world)


# ---------------------------------------------------------------- through the helper ----


def test_step_8_through_the_helper_on_a_stand_in_machine_rewrites_the_marker_and_takes_the_line_out(
    tmp_path, monkeypatch, engine_guard, job
) -> None:
    """Reached's acts as the helper runs them on F30's stand-in machine (keylines and the marker's compare-and-write;
    this computer's offered key stood in for ssh -G, sshd -T for a stand-in's): the product's line and the read job's
    out (review 718's M1), your line and another fleet's read job's kept byte for byte, the marker none with its
    adopted day, the machine off the list; run again, nothing left to take. Whether the product's aw-auto is there is
    read from its passwd, as release reads it, never from machines.yml (review 729's H1); with none, the retired key's
    sessions on your account, the read job's key's too, are asked to end through your sudo and its password
    (account.sessions stood in: its verb is held in test_aw_automation_account.py, card L96; review 741's L1, K7).
    Formal #3's finding 2 (round 9): the gh login a controller delivered goes too, as a VM's, never by a sign-out."""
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
    passwd = tmp_path / "passwd"
    passwd.write_text("root:x:0:0:root:/root:/bin/sh\n")
    monkeypatch.setattr(release, "PASSWD", str(passwd))
    closes: list[tuple[tuple[str, ...], object, object]] = []

    async def closing(_job: object, _at: object, fingerprints: Sequence[str], **more: object) -> account.Outcome:
        closes.append((tuple(fingerprints), more["password"], more["become_exe"]))
        return account.Ended(0)

    monkeypatch.setattr(account, "sessions", closing)
    password = remote.Password(lambda: Secret("sudo"))
    reached = retire_machines.Reached("m", job, target(one), env, password)
    fleet = adopted_tests.FLEET
    gh = one.home / ".config" / "gh"
    gh.mkdir(parents=True, exist_ok=True)
    (gh / "fake-token").write_text(f"{DELIVERED}\n")
    (gh / "hosts.yml").write_text(GH_HOSTS)
    (one.home / ".config" / "agent-warehouse").mkdir(parents=True, exist_ok=True)
    (one.home / ".config" / "agent-warehouse" / "gh-login").write_text(f"{DELIVERED_DIGEST}\n")
    listed = asyncio.run(reached.listed())
    assert isinstance(listed, keylines.Listed) and (listed.source, listed.command) == (keylines.SSHD, False), listed
    for _ in range(2):
        done: list[str] = []
        named = {"fleet": fleet, "controller": CONTROLLER, "key": adopted_tests.KEY, "done": done.append}
        found = asyncio.run(retire_machines.finished([reached], **named))
        assert done == ["m"] and found.refused == (), found
    assert path.read_text() == f"{adopted_tests.PERSON}\n{theirs}\n"
    assert (gh / "hosts.yml").read_text() == GH_OTHER and not (gh / "fake-token").exists()
    assert not (one.home / ".config" / "agent-warehouse" / "gh-login").exists()
    assert "auth logout" not in (gh / "calls.log").read_text()
    reading = keys.parsed(adopted_tests._line(6))
    assert reading is not None
    retired = adopted_tests.KEY.fingerprint
    assert closes == [((retired, reading.fingerprint), password, "sudo"), ((retired,), password, "sudo")], closes
    assert marker.parse(name.read_bytes()) == marker.Fields(fleet, marker.NONE)
    assert marker.parse(name.read_bytes()).adopted == marker.parse(adopted_tests._marked("m")).adopted
    passwd.write_text(f"aw-auto:x:998:998:{account.COMMENT}:/home/aw-auto:/bin/sh\n")
    assert asyncio.run(reached.made()), passwd
