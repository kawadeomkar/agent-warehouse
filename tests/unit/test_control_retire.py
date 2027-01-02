"""control --retire at the person's computer (lib/claude_vm/control/retire.py, card L25; §16.11).

In this process: the mark's rewrite to none (mark.unnamed) and the rule's sentence while a retire is under way
(mark.may_change's RETIRING), the copy's refusal and behind's line for a retire stopped between the record and the mark
(review 537's M1), mode.left's line and the gate on a VM still on the list (fleet.retire_refusal); the plan's stage read
from the record and its refusals; the order against a stand-in controller, administrator and VMs, a stop after each
step leaving each VM to one party at most, with a key that party holds, and finished by a run again; a VM not reached
at step 6 left on the list until it is, the tokens and the control VM waiting on it; a login not proved stopping before
the record; the import again where the held store changed. Against the fake Proxmox and F30's stand-in machines: this
computer's proof and the fleet key taken out of every file sshd reads (machines.proved, machines.unkeyed), and a
changing run refused a VM on the list."""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import hashlib
import json
import os
import shutil
import struct
import threading
from collections.abc import Callable, Sequence
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_machine import also_takes, filed, machine, offered, planted, ssh_stand_in
from harness import REPO
from hypothesis import example, given
from hypothesis import strategies as st
from test_aw_destroy import ALPHA, BETA, _fleet, _record
from test_aw_status_pool import FLEET as STATUS_FLEET
from test_aw_status_pool import _given as _status_given
from test_control_machines import job as job
from test_control_machines import pki as pki
from test_control_machines import worker_fleet as worker_fleet

from claude_vm.cli import status_pool
from claude_vm.control import machines, retire
from claude_vm.control.client import handback, state
from claude_vm.engine import fleet
from claude_vm.fleet import hosts, mark, mode, paths
from claude_vm.fleet import record as records
from claude_vm.guest import keylines, keys
from claude_vm.hosts.model import Request
from claude_vm.pve import outside
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS, PLACEHOLDER, Line

FLEET = "7c9e6679-7425-40de-944c-e07fc1f90ae7"
OTHER = "0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0"
CONTROLLER = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
DELIVERED = "ghu_delivered0000000000000000000000000"
DELIVERED_DIGEST = hashlib.sha256(DELIVERED.encode()).hexdigest()
GH_OTHER = "ghe.example.com:\n    oauth_token: kept\n    user: someone\n"
GH_HOSTS = (
    f"github.com:\n    users:\n        octocat:\n            oauth_token: {DELIVERED}\n    git_protocol: https\n"
    f"    oauth_token: {DELIVERED}\n    user: octocat\n{GH_OTHER}"
)
SECOND = "2b3c4d5e-6f7a-4b8c-9d0e-1f2a3b4c5d6e"


def _line(seed: int, comment: str = "") -> str:
    blob = struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", 32) + bytes(range(seed, seed + 32))
    return f"ssh-ed25519 {base64.b64encode(blob).decode()}" + (f" {comment}" if comment else "")


FLEET_KEY, PERSON = _line(64), _line(128, "me@laptop")
PRODUCT = f"{FLEET_KEY} agent-warehouse:fleet={FLEET}:controller={CONTROLLER}"
PROBE = f"{_line(160)} agent-warehouse:fleet={FLEET}:controller={CONTROLLER}"
ANOTHER = f"{_line(176)} agent-warehouse:fleet={FLEET}:controller={SECOND}"
MIXED, PLAIN = f"{_line(208)} agent-warehouse:fleet={FLEET}:controller={CONTROLLER}", f"{_line(208)} me@other"


def _controlled(**more: object) -> records.FleetRecord:
    named = (records.Controller(CONTROLLER, FLEET_KEY),)
    return records.FleetRecord(records.CONTROLLED, FLEET, records.KNOWN, CONTROLLER, controllers=named, **more)


def _retiring(*names: str) -> records.FleetRecord:
    named = (records.Controller(CONTROLLER, FLEET_KEY, records.RETIRED),)
    listing = records.Retiring(CONTROLLER, names) if names else None
    return records.FleetRecord(records.CONTROLLED, FLEET, records.KNOWN, controllers=named, retiring=listing)


# ---------------------------------------------------------------- the mark, the copy and the gate ----


TEXT = st.text(alphabet=" \nab=x-", max_size=8)
UUIDS = st.uuids(version=4).map(str)
UNREADABLE = "does not read as one"


def _marked(fleet: str, controller: str) -> str:
    return f"agent-warehouse fleet={fleet} controller={controller}"


@st.composite
def _comments(draw: st.DrawFn) -> tuple[str, tuple[str, ...]]:
    """A pool's comment, drawn text either side of a mark (this fleet's or another's, naming the retired control VM,
    none or another; one that does not read as one, or two; or none at all) set apart by white space, and what unnamed
    gives: ("=", the comment it returns) or ("!", the words one of which its refusal says)."""
    before, after = draw(TEXT), draw(TEXT)
    before += " " if before and not before[-1].isspace() else ""
    after = (" " if after and not after[0].isspace() else "") + after
    fleet = draw(st.just(FLEET) | UUIDS)
    controller = draw(st.sampled_from([CONTROLLER, "none"]) | UUIDS)
    line = _marked(fleet, controller)
    how = draw(st.sampled_from(["mark", "mark", "none", "upper", "unreadable", "twice"]))
    marked = {"mark": line, "none": "", "upper": line.upper(), "unreadable": _marked("x", "none"), "twice": line + line}
    comment = before + marked[how] + after
    if how == "twice":
        return comment, ("!", "holds the fleet's mark more than once")
    if how in ("upper", "unreadable"):
        return comment, ("!", UNREADABLE, "carries no mark of a fleet")
    if how == "none":
        return comment, ("!", "carries no mark of a fleet")
    if fleet != FLEET:
        return comment, ("!", f"names another fleet, {fleet}")
    if controller == "none":
        return comment, ("=", comment)
    if controller != CONTROLLER:
        return comment, ("!", f"this fleet has a control VM ({controller})")
    return comment, ("=", before + _marked(FLEET, "none") + after)


@given(drawn=_comments())
@example(drawn=(f"ours {_marked(FLEET, CONTROLLER)}\nkept", ("=", f"ours {_marked(FLEET, 'none')}\nkept")))
@example(drawn=(_marked(FLEET, "none"), ("=", _marked(FLEET, "none"))))
@example(drawn=("no mark here", ("!", "carries no mark of a fleet")))
@example(drawn=(_marked(OTHER, CONTROLLER), ("!", f"names another fleet, {OTHER}")))
@example(drawn=(_marked(FLEET, SECOND), ("!", f"this fleet has a control VM ({SECOND})")))
@example(drawn=(_marked("x", "none"), ("!", UNREADABLE)))
def test_the_mark_is_rewritten_to_none_from_the_retired_control_vm_alone(drawn: tuple[str, tuple[str, ...]]) -> None:
    """P10: unnamed rewrites this fleet's mark naming the retired control VM to name none, the rest of the comment byte
    for byte; leaves one naming none as it is; and refuses a comment with no mark, another fleet's, another control
    VM's or one it cannot read, saying which."""
    comment, (kind, *wanted) = drawn
    if kind == "=":
        assert mark.unnamed(mark.Mark(FLEET, CONTROLLER), comment) == wanted[0]
        return
    with pytest.raises(mark.Refused) as refused:
        mark.unnamed(mark.Mark(FLEET, CONTROLLER), comment)
    assert any(words in str(refused.value) for words in wanted), str(refused.value)


def test_a_retire_between_its_record_and_its_mark_is_said_refused_and_left_alone_by_the_copy() -> None:
    """Review 537's M1: a mark naming a control VM over a record retiring one is no copy (RETIRING, naming both), behind
    reads the retired one's as the mark behind, the rule's sentence names the retire run again, and mode.left and the
    gate name each VM still on the list."""
    held = _retiring("alpha", "pi")
    for named in (CONTROLLER, SECOND):
        with pytest.raises(mode.Refused) as refused:
            mode.copy_mark(held, mark.Mark(FLEET, named))
        filled = {"mark": named, "file": records.FILE, "retiring": CONTROLLER}
        assert str(refused.value) == mode.RETIRING.format(**filled)
    assert mode.copy_mark(held, mark.Mark(FLEET, mark.NONE)) is held
    behind = mode.behind(held, mark.Mark(FLEET, CONTROLLER))
    assert behind is not None and behind.endswith("control --retire run again at this computer finishes it"), behind
    assert "add it again" not in behind
    assert mark.may_change(mark.Mark(FLEET, CONTROLLER), held) == mark.RETIRING.format(controller=CONTROLLER)
    assert (
        mark.may_change(mark.Mark(FLEET, SECOND), held)
        == f"error: this fleet has a control VM ({SECOND}): change it there, or retire it"
    )
    assert mark.may_change(mark.Mark(FLEET, mark.NONE), held) is None
    assert mode.left(held) == mode.LEFT.format(controller=CONTROLLER, names="alpha, pi")
    assert mode.left(_controlled()) is None and fleet.retire_refusal(_controlled(), ["alpha"]) is None
    assert fleet.retire_refusal(held, ["beta", "Alpha"]) == (
        f"error: Alpha: this computer's retire of the control VM {CONTROLLER} has still to take its key out there, so"
        " nothing changes it but aw control --retire run again at this computer, which finishes it (and, where a"
        " take-over made the list, aw init --rekey Alpha, which puts this computer's key on it first)"
    )
    assert fleet.retire_refusal(held, ["beta"]) is None


def test_status_says_a_retire_still_to_finish_beside_the_mark_s_sentence(tmp_path) -> None:
    """Between the record and the mark both lines stand in one item; once the mark says none, the retire's line alone;
    with no retire under way, nothing; and a host whose pool holds no VM on the list says no retire's line, so a fleet
    of several hosts says each VM once."""
    held = dataclasses.replace(_retiring("alpha"), fleet=STATUS_FLEET)
    alpha = [{"vmid": 101, "name": "alpha", "type": "qemu", "node": "pve"}]
    for found, ours, members, said in (
        (
            mark.Mark(STATUS_FLEET, CONTROLLER),
            held,
            alpha,
            (mark.RETIRING.format(controller=CONTROLLER)[7:], mode.left(held)),
        ),
        (mark.Mark(STATUS_FLEET, mark.NONE), held, alpha, (mode.left(held),)),
        (mark.Mark(STATUS_FLEET, mark.NONE), held, [], ()),
        (mark.Mark(STATUS_FLEET, mark.NONE), dataclasses.replace(held, retiring=None), alpha, ()),
    ):
        reader = status_pool.Pool({**_status_given(tmp_path), "fleet": ours})
        answer = {"status": 200, "json": {"data": [{"comment": found.line, "members": members}]}}
        api = SimpleNamespace(later=lambda asked, answer=answer: answer)
        reader.members(None, api, [], lambda future: future)
        problems = [item for item in reader.said if item["level"] == "problem"]
        assert len(problems) == (1 if said else 0), reader.said
        assert all(str(part) in problems[0]["text"] for part in said), reader.said


# ---------------------------------------------------------------- the plan ----


def _earlier() -> records.FleetRecord:
    """SECOND controls the fleet, while the retire of CONTROLLER still lists old (J16-537 M3's shape)."""
    held = _retiring("old")
    named = (*held.controllers, records.Controller(SECOND, _line(32)))
    return dataclasses.replace(held, controller=SECOND, controllers=named)


def _home(tmp_path: Path, held: records.FleetRecord | None = None, *, keys: bool = True) -> paths.Home:
    """A home of held's record, its fleet's settings.yml listing a key of the person's in vm_ssh_public_keys where keys
    (retire.KEYLESS refuses a fresh retire else)."""
    home = paths.Home(tmp_path, tmp_path / "state", tmp_path / "key", "variable")
    if held is not None:
        records.write(home, held)
    if keys:
        paths.fleet_dir(home).mkdir(parents=True, exist_ok=True)
        (paths.fleet_dir(home) / "settings.yml").write_text(f"vm_ssh_public_keys: [{_line(9, 'me@desk')!r}]\n")
    return home


def _client(home: paths.Home, controller: str = CONTROLLER) -> Path:
    """The client's folder control's hand-over made (client/state.py's form)."""
    folder = state.folder(home)
    folder.mkdir(parents=True, mode=0o700)
    said = {"format": state.FORMAT, "controller": controller, "address": "control.example.ts.net", "device": "laptop"}
    (folder / state.FILE).write_text(json.dumps(said))
    for name in (state.KEY, state.KNOWN_HOSTS):
        (folder / name).write_text("x\n")
    for name in (state.FILE, state.KEY, state.KNOWN_HOSTS):
        (folder / name).chmod(0o600)
    return folder


def test_the_plan_s_stage_is_the_record_s_and_a_retire_with_nothing_to_retire_is_refused(tmp_path) -> None:
    def listed() -> tuple[str, ...]:
        return ("alpha", "beta")

    with pytest.raises(retire.Refused) as refused:
        retire.planned(_home(tmp_path / "none"), listed)
    assert refused.value.status == EXITS["refused"] and "no fleet's record here" in refused.value.sentence
    over = records.HandingOver(CONTROLLER, ("pi",))
    handing = dataclasses.replace(_controlled(), controller=records.NONE, handing_over=over)
    keyless = records.FleetRecord(records.CONTROLLED, FLEET, records.KNOWN, CONTROLLER)
    for held, said in (
        (handing, "control run again finishes the hand-over first"),
        (keyless, f"keeps no key line for the controller {CONTROLLER}"),
        (records.first(FLEET), "no controller to retire"),
        (_retiring(), "no controller to retire"),
        (_earlier(), "still lists old for the retire of the controller"),
    ):
        with pytest.raises(retire.Refused) as refused:
            retire.planned(_home(tmp_path / str(len(said)), held), listed)
        assert refused.value.status == EXITS["refused"] and said in refused.value.sentence, refused.value.sentence
    assert retire.planned(_home(tmp_path / "fresh", _controlled()), listed) == retire.Plan(
        FLEET, CONTROLLER, FLEET_KEY, ("alpha", "beta"), retire.FRESH
    )
    owed = _home(tmp_path / "owed", dataclasses.replace(_controlled(), handing_over=over))
    assert retire.planned(owed, listed).stage == retire.FRESH, "card L99a: machines owed to it shut no retire"
    written = retire._recorded(owed, retire.planned(owed, listed))
    assert written.handing_over is None and written.retiring == records.Retiring(CONTROLLER, ("alpha", "beta"))
    assert retire.planned(_home(tmp_path / "listed", _retiring("beta")), listed).stage == retire.LISTED
    closing = _home(tmp_path / "closing", _retiring())
    _client(closing)
    assert retire.planned(closing, listed) == retire.Plan(FLEET, CONTROLLER, FLEET_KEY, (), retire.CLOSING)


def test_a_fresh_retire_whose_fleet_files_leave_vm_ssh_public_keys_at_its_default_is_refused_naming_its_line(
    tmp_path,
) -> None:
    """Review 697's M1 (its probe P5): the setting's default is this computer's ~/.ssh/id_ed25519.pub, which the key
    job at the controller cannot read, so where neither the fleet's settings.yml nor the controller's settings set
    vm_ssh_public_keys a fresh retire is refused, exit 1, before the VMs are listed, naming the line that lists the
    person's keys, even with that file here; so is one that lists none, or the fleet key alone under a person's
    comment; a fleet settings.yml it cannot read is refused in the reader's words; set, it plans. L43's sitting: a fleet
    of machines alone (no host's folder) has no VM to key and plans; the controller's own value, set at its approval as
    the refusal says, plans; one not read is refused naming the take-over."""
    user = tmp_path / "user"
    (user / ".ssh").mkdir(parents=True)
    (user / ".ssh" / "id_ed25519.pub").write_text(_line(9, "me@desk") + "\n")
    environ = {"HOME": str(user)}
    asked: list[str] = []

    def listed() -> tuple[str, ...]:
        asked.append("listed")
        return ("alpha",)

    def refused(home: paths.Home) -> str:
        with pytest.raises(retire.Refused) as stopped:
            retire.planned(home, listed, environ=environ)
        assert stopped.value.status == EXITS["refused"] and asked == []
        return stopped.value.sentence

    home = _home(tmp_path / "home", _controlled(), keys=False)
    assert retire.planned(home, listed, environ=environ).vms == ("alpha",) and asked == ["listed"]
    asked.clear()
    (paths.fleet_dir(home) / "hosts" / "pve").mkdir(parents=True)
    line = Line("settings", {"name": "vm_ssh_public_keys", "value": PLACEHOLDER}, host_flag="")
    assert refused(home) == printer.said(retire.KEYLESS, {"line": line})
    theirs = {"vm_ssh_public_keys": [_line(9, "me@desk")]}
    assert retire.planned(home, listed, environ=environ, held=lambda _: theirs).vms == ("alpha",)
    asked.clear()
    with pytest.raises(retire.Refused) as stopped:
        retire.planned(home, listed, environ=environ, held=lambda _: "ssh: connect to host ctl: No route to host")
    assert "(ssh: connect to host ctl: No route to host)" in stopped.value.sentence and asked == []
    assert "--take-over" in stopped.value.sentence and "control sync" in stopped.value.sentence, stopped.value.sentence
    settings = paths.fleet_dir(home) / "settings.yml"
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text("vm_ssh_public_keys: [\n")
    assert refused(home).startswith(f"error: {settings}")
    for listed_ in ("[]", f"[{_line(64, 'me@laptop')!r}]"):
        settings.write_text(f"vm_ssh_public_keys: {listed_}\n")
        assert refused(home) == printer.said(retire.KEYLESS, {"line": line}), listed_
    settings.write_text(f"vm_ssh_public_keys: [{_line(9)!r}]\n")
    assert retire.planned(home, listed, environ=environ).vms == ("alpha",) and asked == ["listed"]


# ---------------------------------------------------------------- the order, with stand-ins ----


class Killed(Exception):
    """The run stopped here, as a lost connection or a Ctrl-C stops it."""


@dataclasses.dataclass
class World:
    """The fleet as the stand-ins hold it: this computer's home, the pool's comment, each VM's key lines and sshkeys,
    whether the controller is held and told, the VMs not reached, the store's digest, the steps run, where to stop."""

    home: paths.Home
    comment: str = mark.Mark(FLEET, CONTROLLER).line
    vms: dict[str, set[str]] = dataclasses.field(default_factory=lambda: {"a": {FLEET_KEY}, "b": {FLEET_KEY}})
    sshkeys: dict[str, str] = dataclasses.field(default_factory=lambda: {"a": FLEET_KEY, "b": FLEET_KEY})
    held: bool = False
    told: bool = False
    off: set[str] = dataclasses.field(default_factory=set)
    unkeyable: set[str] = dataclasses.field(default_factory=set)
    gone: set[str] = dataclasses.field(default_factory=set)
    drains: bool = False
    digest: str = "d1"
    calls: list[str] = dataclasses.field(default_factory=list)
    stop: str = ""
    lift: str = ""

    def step(self, name: str) -> None:
        self.calls.append(name)
        if self.lift == name:
            self.held = False
        if self.stop == name:
            raise Killed(name)


class Ctl:
    def __init__(self, world: World) -> None:
        self.world = world

    async def handed_back(self) -> Path:
        self.world.step("export")
        return Path("/nonexistent/export.age")

    async def keyed(self, vm: str) -> retire.Keyed:
        self.world.sshkeys[vm] = PERSON
        if vm in self.world.off:
            self.world.step(f"keyed {vm}")
            return retire.Keyed(f"{vm} is stopped and did not start.", reached=False)
        if vm not in self.world.unkeyable:
            self.world.vms[vm].add(PERSON)
        self.world.step(f"keyed {vm}")
        return retire.Keyed(f"{vm} holds your keys again.")

    async def hold(self) -> retire.Hold:
        if self.world.drains and "c" not in self.world.vms:
            # A job admitted before the hold, drained by it, made c with the fleet's key alone.
            self.world.vms["c"], self.world.sshkeys["c"] = {FLEET_KEY}, FLEET_KEY
        self.world.held = True
        self.world.step("hold")
        return retire.Hold("The controller is held, its jobs drained.", self.world.digest)

    async def still(self) -> None:
        if not self.world.held:
            raise retire.Refused("error: the controller is no longer held by this computer for the retire")

    async def synced(self) -> str:
        self.world.step("synced")
        return "Nothing waits on the controller."

    async def told(self) -> str:
        self.world.told = True
        self.world.step("told")
        return "The controller was told it is retired."

    async def given_up(self, rekey: bool) -> bool:
        self.world.held = rekey
        self.world.step("given up")
        return rekey


class Admin:
    def __init__(self, world: World) -> None:
        self.world = world

    def pool(self, _pool: str) -> SimpleNamespace:
        return SimpleNamespace(comment=self.world.comment)

    def pool_comment(self, _pool: str, comment: str) -> None:
        self.world.comment = comment

    async def unnamed(self, found: mark.Mark) -> tuple[str, mark.Mark]:
        outside.pool_marked(self, "agent-warehouse", partial(mark.unnamed, found))  # type: ignore[arg-type]
        self.world.step("mark")
        written = mark.parse(self.world.comment)
        assert written is not None
        return "The pool's mark names no control VM.", written

    async def tokens(self) -> str:
        self.world.step("tokens")
        return "Both tokens' secrets were made again."

    async def removed(self) -> str:
        self.world.step("removed")
        return "The control VM was deleted."


class Over:
    def __init__(self, world: World) -> None:
        self.world = world

    async def imported(self, export: Path) -> retire.Imported:
        self.world.step("import")
        return retire.Imported(f"Imported {export.name}.", self.world.digest)

    async def proved(self, vms: Sequence[str]) -> tuple[retire.Proof, ...]:
        again = self.world.calls[-1:] == ["listed"]
        self.world.step("proved again" if again else f"proved {' '.join(vms)}")
        return tuple(
            retire.Proof(vm, gone=True)
            if vm in self.world.gone
            else retire.Proof(vm, "" if PERSON in self.world.vms[vm] else "Permission denied (publickey)")
            for vm in vms
        )

    async def listed(self) -> tuple[str, ...]:
        self.world.step("listed")
        return tuple(vm for vm in self.world.vms if vm not in self.world.gone)

    async def joined(self, held: bool = False) -> retire.Joined:
        return retire.Joined()

    async def unkeyed(
        self, vms: Sequence[str], found: Sequence[keys.Key], done: Callable[[str], None]
    ) -> tuple[str, ...]:
        told = []
        for vm in vms:
            if vm in self.world.off:
                told.append(f"{vm} was not reached.")
                continue
            self.world.vms[vm] = {line for line in self.world.vms[vm] if line.split()[1] != found[0].data}
            done(vm)
            told.append(f"{vm}: the retired controller's key is out.")
            self.world.step(f"unkeyed {vm}")
        return tuple(told)

    async def standalone(self) -> str:
        shutil.rmtree(state.folder(self.world.home))
        self.world.step("standalone")
        return "This computer is standalone; aw mcp registers the server again."

    def refused(self) -> tuple[str, ...]:
        return ()


def _run(world: World) -> retire.Ended:
    plan = retire.planned(world.home, lambda: tuple(world.vms))
    run = retire.retired(world.home, plan, Ctl(world), Admin(world), Over(world), say=lambda _: None)
    return asyncio.run(run)


def _parties(world: World) -> tuple[set[str], set[str]]:
    """The VMs this computer's changing runs may change (the mark's rule and the retire's gate) and those the controller
    may (unheld, under a mark that names it)."""
    held = records.read(world.home)
    found = mark.parse(world.comment)
    assert held is not None and found is not None
    computer = {vm for vm in world.vms if mark.may_change(found, held) is None and not fleet.retire_refusal(held, [vm])}
    controller = set(world.vms) if not world.held and found.controller == CONTROLLER else set()
    return computer, controller


EVERY, NONE = {"a", "b"}, set()
STOPS = {
    "export": (NONE, EVERY),
    "import": (NONE, EVERY),
    "keyed a": (NONE, EVERY),
    "proved a": (NONE, EVERY),
    "keyed b": (NONE, EVERY),
    "proved b": (NONE, EVERY),
    "hold": (NONE, NONE),
    "synced": (NONE, NONE),
    "listed": (NONE, NONE),
    "proved again": (NONE, NONE),
    "record": (NONE, NONE),
    "mark": (NONE, NONE),
    "unkeyed a": ({"a"}, NONE),
    "unkeyed b": (EVERY, NONE),
    "told": (EVERY, NONE),
    "tokens": (EVERY, NONE),
    "removed": (EVERY, NONE),
    "standalone": (EVERY, NONE),
}


@pytest.mark.parametrize("stop", list(STOPS))
def test_a_stop_after_each_step_leaves_each_vm_to_one_party_and_the_retire_again_finishes(tmp_path, monkeypatch, stop):
    """The computer changes a VM only from the mark on, once its key is out; the controller none from its hold; between
    the hold and the record nobody; each VM a party may change holds that party's key; the retire run again finishes
    from where it stands, no job of the held controller's run again, the tokens made again only where they stopped."""
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    world.stop = stop
    if stop == "record":
        written = retire._recorded

        def killed(home: paths.Home, plan: retire.Plan) -> records.FleetRecord:
            written(home, plan)
            raise Killed("record")

        monkeypatch.setattr(retire, "_recorded", killed)
    with pytest.raises(Killed):
        _run(world)
    computer, controller = _parties(world)
    assert (computer, controller) == STOPS[stop], (computer, controller)
    assert all(PERSON in world.vms[vm] for vm in computer) and all(FLEET_KEY in world.vms[vm] for vm in controller)
    held = records.read(world.home)
    assert held is not None
    recorded = list(STOPS).index(stop) >= list(STOPS).index("record")
    assert held.controller == (records.NONE if recorded else CONTROLLER), held
    monkeypatch.undo()
    world.stop, ran = "", len(world.calls)
    if stop == "standalone":
        with pytest.raises(retire.Refused) as refused:
            _run(world)
        assert refused.value.sentence == retire.NOTHING.format(file=records.path(world.home))
    else:
        assert _run(world).status == EXITS["done"]
    assert world.vms == {"a": {PERSON}, "b": {PERSON}} and world.sshkeys == {"a": PERSON, "b": PERSON}
    assert world.comment == mark.Mark(FLEET, mark.NONE).line
    assert records.read(world.home) == _retiring()
    assert not state.folder(world.home).exists()
    assert ("hold" in world.calls[ran:]) == (not recorded), world.calls
    held_once = list(STOPS).index(stop) >= list(STOPS).index("hold")
    assert not held_once or not any(each.startswith(("export", "keyed")) for each in world.calls[ran:]), world.calls
    assert world.calls.index("told") > world.calls.index("unkeyed b") and world.told, world.calls
    assert world.calls.count("tokens") == (2 if stop == "tokens" else 1), world.calls
    assert world.calls[-1] == "standalone", world.calls


def test_a_vm_off_at_step_6_is_named_listed_and_finished_once_it_is_reached(tmp_path) -> None:
    """b is stopped and does not start: its sshkeys are set, it is named, it goes on the list unproved, and step 8
    leaves it there, so neither the tokens nor the control VM go (exit 2, the list said); once it has started with your
    keys, the retire again finishes it."""
    world = World(_home(tmp_path, _controlled()), off={"b"})
    _client(world.home)
    ended = _run(world)
    assert ended.status == EXITS["failed"], ended
    assert any(line.startswith("b was not reached: b is stopped") for line in ended.said), ended.said
    assert (
        ended.said[-1] == "Still to finish, on the retire's list: b. aw control --retire run again goes on from them."
    )
    assert world.sshkeys["b"] == PERSON and world.vms == {"a": {PERSON}, "b": {FLEET_KEY}}
    assert records.read(world.home) == _retiring("b") and "tokens" not in world.calls
    assert _parties(world) == ({"a"}, NONE)
    world.off.clear()
    world.vms["b"].add(PERSON)
    assert _run(world).status == EXITS["done"]
    assert world.vms == {"a": {PERSON}, "b": {PERSON}} and records.read(world.home) == _retiring()


def test_a_login_not_proved_stops_before_the_hold_and_the_record(tmp_path) -> None:
    world = World(_home(tmp_path, _controlled()), unkeyable={"b"})
    _client(world.home)
    ended = _run(world)
    assert ended.status == EXITS["failed"], ended
    assert ended.said[-1].startswith("error: b: Permission denied (publickey), so its fleet key stays"), ended.said
    assert records.read(world.home) == _controlled() and not world.held and FLEET_KEY in world.vms["b"]
    assert world.calls[-1] == "proved b" and world.comment == mark.Mark(FLEET, CONTROLLER).line


def test_a_store_changed_before_the_hold_is_exported_and_imported_again(tmp_path, monkeypatch) -> None:
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    hold = Ctl.hold

    async def changed(self: Ctl) -> retire.Hold:
        self.world.digest = "d2"
        return await hold(self)

    monkeypatch.setattr(Ctl, "hold", changed)
    assert _run(world).status == EXITS["done"]
    assert world.calls[: world.calls.index("synced")].count("import") == 2, world.calls
    assert world.calls.index("export", 1) > world.calls.index("hold"), world.calls


def test_a_job_a_lift_let_in_while_the_hand_back_is_asked_again_is_drained_before_the_proof(
    tmp_path, monkeypatch
) -> None:
    """Formal #3's finding 1: the store changed since the hand-back imported, so the retire asks for it again inside
    the window; a lift lands while it waits, a deploy is admitted, and the hand-back's admission holds the controller
    again (jobs._admit). The retire holds again after the import, so that deploy ends before any login is proved."""
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    hold, handed_back = Ctl.hold, Ctl.handed_back
    admitted: list[str] = []

    async def drained(self: Ctl) -> retire.Hold:
        if "hold" not in self.world.calls:
            self.world.digest = "d2"
        if admitted:
            self.world.step(f"drained {admitted.pop()}")
        return await hold(self)

    async def lifted(self: Ctl) -> Path:
        path = await handed_back(self)
        if "hold" in self.world.calls:
            self.world.held = False
            admitted.append("deploy")
            self.world.held = True
        return path

    monkeypatch.setattr(Ctl, "hold", drained)
    monkeypatch.setattr(Ctl, "handed_back", lifted)
    assert _run(world).status == EXITS["done"]
    assert "drained deploy" in world.calls[: world.calls.index("proved again")], world.calls


def test_a_store_that_changes_under_every_hold_stops_the_retire_after_again_most_hand_backs(
    tmp_path, monkeypatch
) -> None:
    """Review of Formal #3's finding 1 (H1): a store whose digest the hold answers differs each time is taken back
    AGAIN_MOST times at most, then the retire stops before any proof, nothing recorded, saying a run again goes on."""
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    hold = Ctl.hold

    async def moving(self: Ctl) -> retire.Hold:
        if self.world.calls.count("hold") > retire.AGAIN_MOST + 1:
            raise Killed("the hold asked past the cap")
        self.world.digest = f"d{self.world.calls.count('hold') + 2}"
        return await hold(self)

    monkeypatch.setattr(Ctl, "hold", moving)
    ended = _run(world)
    assert ended.status == EXITS["failed"] and world.calls.count("import") == 1 + retire.AGAIN_MOST, world.calls
    filled = {"controller": CONTROLLER, "times": retire.AGAIN_MOST, "retire": retire.RETIRE}
    assert ended.said[-1] == printer.said(retire.UNSETTLED, filled), ended.said
    assert "proved again" not in world.calls and records.read(world.home) == _controlled()


def test_the_digest_kept_is_what_the_import_opened_never_another_s_word(tmp_path, monkeypatch) -> None:
    """Ruling 694 (card L68b): the hand-back's digest kept is the one the import gives over what it opened, so an
    import that opened another store than the hold's digest says is imported again, and the last one kept."""
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    opened = iter(["d0", "d1"])

    async def imported(self: Over, export: Path) -> retire.Imported:
        self.world.step("import")
        return retire.Imported(f"Imported {export.name}.", next(opened))

    monkeypatch.setattr(Over, "imported", imported)
    stops = World(_home(tmp_path / "stops", _controlled()), stop="synced")
    _client(stops.home)
    opened_once = iter(["d1"])

    async def once(self: Over, export: Path) -> retire.Imported:
        self.world.step("import")
        return retire.Imported(f"Imported {export.name}.", next(opened_once))

    assert _run(world).status == EXITS["done"]
    assert world.calls[: world.calls.index("synced")].count("import") == 2, world.calls
    monkeypatch.setattr(Over, "imported", once)
    with pytest.raises(Killed):
        _run(stops)
    assert stops.calls.count("import") == 1 and retire._kept(stops.home, CONTROLLER)[retire.EXPORTED] == "d1"


def test_a_key_taken_off_after_its_proof_stops_before_the_record(tmp_path, monkeypatch) -> None:
    """Your line comes off b between its proof and the hold: the proof again stops the run, nothing recorded or
    marked."""
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    hold = Ctl.hold

    async def taken(self: Ctl) -> retire.Hold:
        self.world.vms["b"].discard(PERSON)
        return await hold(self)

    monkeypatch.setattr(Ctl, "hold", taken)
    ended = _run(world)
    assert ended.said[-1].startswith("error: b: Permission denied (publickey), so its fleet key stays"), ended.said
    assert world.calls[-1] == "proved again" and records.read(world.home) == _controlled()
    assert world.comment == mark.Mark(FLEET, CONTROLLER).line and FLEET_KEY in world.vms["b"]


def _keyed_after_the_hold(world: World, ran: int) -> None:
    """The run again from ran on kept c to the held controller until it was keyed, after the hold, as the retire's own
    job, and proved before the mark; c holds your keys and none of the fleet's, and no VM is left to nobody."""
    again = world.calls[ran:]
    assert again.index("hold") < again.index("keyed c") < again.index("proved c") < again.index("mark"), again
    assert not any(each in again for each in ("export", "keyed a", "keyed b")), again
    assert world.vms == {"a": {PERSON}, "b": {PERSON}, "c": {PERSON}} and world.sshkeys["c"] == PERSON
    assert records.read(world.home) == _retiring() and world.comment == mark.Mark(FLEET, mark.NONE).line


def test_a_vm_a_drained_job_made_stops_before_the_record_and_is_keyed_through_the_hold_run_again(tmp_path) -> None:
    """c appears in the pool while the controller drains its jobs: listed again, it stops the run before the record,
    since it holds no key of yours, nothing recorded or marked; run again, the held controller keys it as the retire's
    own job and this computer proves it before the record, which lists it, and the retire finishes."""
    world = World(_home(tmp_path, _controlled()), drains=True)
    _client(world.home)
    ended = _run(world)
    assert ended.status == EXITS["failed"] and ended.said[-1].startswith("error: c appeared in the fleet's pools")
    assert "has the held controller put your keys on them" in ended.said[-1], ended.said
    assert world.calls[-1] == "listed" and records.read(world.home) == _controlled()
    assert world.comment == mark.Mark(FLEET, CONTROLLER).line
    assert _parties(world) == (NONE, NONE)
    ran = len(world.calls)
    assert _run(world).status == EXITS["done"]
    _keyed_after_the_hold(world, ran)


def test_a_stop_at_the_saves_with_a_vm_a_drained_job_made_keys_it_before_the_record(tmp_path) -> None:
    """The run stops at the saves, after the hold drained a job that made c: run again, c is planned, keyed through
    the held controller and proved before the record, never recorded with the fleet's key alone."""
    world = World(_home(tmp_path, _controlled()), drains=True, stop="synced")
    _client(world.home)
    with pytest.raises(Killed):
        _run(world)
    world.stop, ran = "", len(world.calls)
    assert _run(world).status == EXITS["done"]
    _keyed_after_the_hold(world, ran)


def test_a_vm_gone_since_the_plan_is_said_and_left_out(tmp_path) -> None:
    """b is no VM of the pools by its proof: said so, left off the record's list, and the retire finishes with a."""
    world = World(_home(tmp_path, _controlled()), gone={"b"})
    _client(world.home)
    ended = _run(world)
    assert ended.status == EXITS["done"], ended
    assert retire.GONE.format(name="b") in ended.said and "unkeyed b" not in world.calls, ended.said
    assert not any("error" in line for line in ended.said), ended.said


def test_a_fleet_with_no_vm_stopped_before_the_mark_finishes_it_before_the_tokens(tmp_path, monkeypatch) -> None:
    """No VM: the record names none and keeps the controller retired with no list; stopped before the mark, the mark
    still naming it refuses this computer's changes and the copy; run again, the mark is rewritten, then the tokens."""
    world = World(_home(tmp_path, _controlled()), vms={}, sshkeys={})
    _client(world.home)
    world.stop = "mark"
    unnamed = Admin.unnamed

    async def stopped(self: Admin, found: mark.Mark) -> tuple[str, mark.Mark]:
        raise Killed("mark")

    monkeypatch.setattr(Admin, "unnamed", stopped)
    with pytest.raises(Killed):
        _run(world)
    held, found = records.read(world.home), mark.parse(world.comment)
    assert held == _retiring() and found == mark.Mark(FLEET, CONTROLLER), held
    assert mark.may_change(found, held) == mark.RETIRED_MARK.format(controller=CONTROLLER)
    with pytest.raises(mode.Refused) as refused:
        mode.copy_mark(held, found)
    assert str(refused.value) == mode.RETIRED_COPY.format(mark=CONTROLLER, file=records.FILE)
    behind = mode.behind(held, found)
    assert behind is not None and behind.endswith("the mark was set back by hand and is to name none again"), behind
    monkeypatch.setattr(Admin, "unnamed", unnamed)
    world.stop, ran = "", len(world.calls)
    assert _run(world).status == EXITS["done"]
    assert world.comment == mark.Mark(FLEET, mark.NONE).line
    assert world.calls[ran:] == ["listed", "mark", "told", "tokens", "removed", "standalone"], world.calls


def test_after_the_mark_a_controller_that_no_longer_answers_holds_no_vm(tmp_path, monkeypatch) -> None:
    """Stopped after the mark, the controller then gone: the run again asks nothing of it before step 8, takes the
    fleet key out of each VM, says the tell that failed, and finishes; told is kept once it is said."""
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    world.stop = "mark"
    with pytest.raises(Killed):
        _run(world)

    async def gone(self: Ctl, *_: object) -> str:
        raise retire.Refused("error: the controller did not answer")

    for name in ("hold", "synced", "handed_back", "keyed", "told"):
        monkeypatch.setattr(Ctl, name, gone)
    world.stop = ""
    ended = _run(world)
    assert ended.status == EXITS["done"], ended
    assert world.vms == {"a": {PERSON}, "b": {PERSON}} and records.read(world.home) == _retiring()
    untold = {"controller": CONTROLLER, "why": "the controller did not answer"}
    assert retire.UNTOLD_REMOVED.format(**untold) in ended.said, ended.said


def test_a_kept_mark_is_not_asked_again_so_a_host_that_no_longer_answers_stops_no_vm(tmp_path, monkeypatch) -> None:
    """Review 665's M2: stopped inside step 8 once the mark is kept as done, the run again asks no host for the mark,
    so one that refuses now (a Proxmox host that does not answer) leaves step 8 to empty the list, and it finishes."""
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    world.stop = "unkeyed a"
    with pytest.raises(Killed):
        _run(world)

    async def unanswered(self: Admin, found: mark.Mark) -> tuple[str, mark.Mark]:
        raise retire.Refused("error: the host pve did not answer")

    monkeypatch.setattr(Admin, "unnamed", unanswered)
    world.stop = ""
    ended = _run(world)
    assert ended.status == EXITS["done"], ended
    assert world.vms == {"a": {PERSON}, "b": {PERSON}} and records.read(world.home) == _retiring(), ended.said


def test_a_tell_that_fails_says_what_follows_and_one_said_is_never_asked_again(tmp_path, monkeypatch) -> None:
    """Review 665's L1: where a VM is left on the list, a failed tell says the run again tells it, and the run again
    does; once a tell is said (kept as told), a run again stopped after it does not ask it again."""
    world = World(_home(tmp_path, _controlled()), off={"b"})
    _client(world.home)
    told = Ctl.told

    async def unanswered(self: Ctl) -> str:
        raise retire.Refused("error: the controller did not answer")

    monkeypatch.setattr(Ctl, "told", unanswered)
    ended = _run(world)
    untold = {"controller": CONTROLLER, "why": "the controller did not answer", "retire": retire.RETIRE}
    assert ended.status == EXITS["failed"] and printer.said(retire.UNTOLD, untold) in ended.said, ended.said
    monkeypatch.setattr(Ctl, "told", told)
    world.off.clear()
    ran = len(world.calls)
    assert _run(world).status == EXITS["done"] and "told" in world.calls[ran:], world.calls[ran:]
    again = World(_home(tmp_path / "again", _controlled()))
    _client(again.home)
    again.stop = "tokens"
    with pytest.raises(Killed):
        _run(again)
    again.stop, ran = "", len(again.calls)
    assert _run(again).status == EXITS["done"] and "told" not in again.calls[ran:], again.calls[ran:]


def test_a_failed_write_of_the_record_ends_the_run_with_its_sentence(tmp_path, monkeypatch) -> None:
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)

    def refused(home: paths.Home, plan: retire.Plan) -> records.FleetRecord:
        raise records.Refused("error: the record is another account's")

    monkeypatch.setattr(retire, "_recorded", refused)
    ended = _run(world)
    assert ended.status == EXITS["failed"] and "the record is another account's" in ended.said[-1], ended.said
    assert ended.said[-1].startswith(f"error: {records.path(world.home)} or the retire's own file was not written")


# ---------------------------------------------------------------- against the fake and stand-in machines ----


def _stood(monkeypatch, sshd: Path) -> list[bool]:
    """keylines' listing and removal given an sshd -T of the test's (keylines' stand_in, the test's alone), which names
    both files, as test_aw_keys gives J19's: whether each Target they were given logs in alone, in order."""
    alone: list[bool] = []
    for verb in ("list", "remove"):
        real = getattr(keylines, verb)

        async def stood(job, target, *args, _real=real, **more):
            alone.append(target.alone)
            return await _real(job, target, *args, **{**more, "stand_in": str(sshd)})

        monkeypatch.setattr(keylines, verb, stood)
    return alone


def test_this_computer_proves_its_login_and_takes_the_fleet_key_out_of_every_file_sshd_reads(
    home,
    tmp_path: Path,
    pki,
    worker_fleet,
    job,
    monkeypatch,
    engine_guard,
) -> None:
    """alpha's record names the automation account aw, beta's none; alpha holds a copy of the fleet's line in
    authorized_keys2. alpha is proved by your key on a login of its own; beta, which holds no line of it, is not, and
    step 8 takes nothing from it; nor where its line stands but the login is refused (no master rides it); ghost is
    gone. Once beta holds your line, the fleet key comes out of every file, your line kept, each off the list; a file
    left as it was (a hard link) keeps beta on the list, said. A changing run is refused beta while it is listed.
    Review 665's M1: where sshd names an AuthorizedKeysCommand, or does not say its files, beta is not proved
    (UNSHOWN) and keeps the key and its place on the list. Card L25c: a probe key's line in the product's form naming
    this fleet and the retired controller goes too, found by the record's IDs; another controller's stays, and so
    does a key with a plain line beside one naming them, said as MIXED (review 723's L2).
    L25b's check: a VM whose host key this computer never filed (one the controller made after the hand-over) is not
    proved, its key not taken at first use; L63's: once the hand-back that carries its key is imported, it is. Card
    L93: step 8 then removes aw-reader through the same login, after the keys (none here: its verb, root's, stood in;
    its removal is test_control_reader_account.py's)."""
    from harness import _executable
    from test_aw_keylines import _sshd
    from test_control_retire_admin import _saves_key, handed_back

    monkeypatch.setattr(machines, "PYTHON", "python3")
    monkeypatch.setattr(machines, "SUDO", "sudo")
    person = keys.parsed(PERSON)
    assert person is not None

    async def own(*_: object) -> keys.Offered:
        return keys.Offered(frozenset({person.fingerprint}))

    monkeypatch.setattr(keylines, "_offered", own)
    from claude_vm.guest import account as accounts

    unread: list[str] = []

    async def reader_drop(_job: object, target: object, **_: object) -> accounts.Dropped:
        unread.append(getattr(target, "account", ""))
        return accounts.Dropped(False)

    monkeypatch.setattr(accounts, "reader_drop", reader_drop)
    root = tmp_path / "machines"
    for fake, _ in _fleet(home, tmp_path, pki, template=worker_fleet):
        made = {}
        for vmid, name, automation in ((ALPHA, "alpha", "aw"), (BETA, "beta", "")):
            made[name] = machine(root, name)
            planted(fake.base, vmid, made[name])
            _record(fake, vmid, name=name, automation=automation)
            filed(made[name], Path(os.environ["HOME"]) / ".ssh" / "agent-warehouse.known_hosts")
            (made[name].home / ".ssh").mkdir(mode=0o700, exist_ok=True)
        alpha_keys = f"{PERSON}\n{PRODUCT}\n{PROBE}\n{ANOTHER}\n{MIXED}\n{PLAIN}\n"
        (made["alpha"].home / ".ssh" / "authorized_keys").write_text(alpha_keys)
        (made["beta"].home / ".ssh" / "authorized_keys").write_text(f"{PRODUCT}\n")
        (made["alpha"].home / ".ssh" / "authorized_keys2").write_text(f"{FLEET_KEY} copied\n")
        offered(made["alpha"], PERSON)
        also_takes(root, made["alpha"], "aw", line=PERSON)
        engine_guard.first_on_path(ssh_stand_in(root, list(made.values())))
        sshd = _sshd(tmp_path, "authorizedkeysfile .ssh/authorized_keys .ssh/authorized_keys2")[0]
        alone = _stood(monkeypatch, sshd)
        where = paths.home(REPO)
        found = records.read(where)
        assert found is not None
        named = (records.Controller(CONTROLLER, FLEET_KEY, records.RETIRED),)
        listing = records.Retiring(CONTROLLER, ("alpha", "beta"))
        records.write(where, dataclasses.replace(found, format=records.CONTROLLED, controllers=named, retiring=listing))
        ctx = SimpleNamespace(job=job, emit=job.emit, stopping=threading.Event())
        key = keys.parsed(FLEET_KEY)
        assert key is not None
        done: list[str] = []
        beta = made["beta"].home / ".ssh"
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as host:
            with pytest.raises(fleet.Refused) as refused:
                fleet.requested(host, ("beta",), change=True)
            assert str(refused.value).startswith("error: beta: this computer's retire of the control VM"), refused.value
            unowned = machines.UNOWNED.format(account="dev")
            assert asyncio.run(machines.proved(ctx, host, ("alpha", "beta", "ghost"))) == (
                retire.Proof("alpha"),
                retire.Proof("beta", machines.UNPROVED.format(why=unowned)),
                retire.Proof("ghost", gone=True),
            )
            said = asyncio.run(machines.unkeyed(ctx, host, ("beta",), (key,), done.append))
            assert said == (machines.UNREMOVED.format(name="beta", why=unowned),) and not done, said
            assert (beta / "authorized_keys").read_text() == f"{PRODUCT}\n"
            (beta / "authorized_keys").write_text(f"{PERSON}\n{PRODUCT}\n")
            offered(made["beta"], _line(192))
            [refused_login] = asyncio.run(machines.proved(ctx, host, ("beta",)))
            assert "Permission denied (publickey)" in refused_login.why, refused_login
            offered(made["beta"], PERSON)
            named = {"fleet": FLEET, "controller": CONTROLLER}
            # test: finding 35 of card L43: the gh login the controller delivered goes, never by gh auth logout
            for each in made.values():
                (each.home / ".config" / "gh").mkdir(parents=True, exist_ok=True)
                (each.home / ".config" / "gh" / "fake-token").write_text(f"{DELIVERED}\n")
                (each.home / ".config" / "gh" / "hosts.yml").write_text(GH_HOSTS)
                (each.home / ".config" / "agent-warehouse").mkdir(parents=True, exist_ok=True)
                (each.home / ".config" / "agent-warehouse" / "gh-login").write_text(f"{DELIVERED_DIGEST}\n")
            said = asyncio.run(machines.unkeyed(ctx, host, ("alpha", "beta"), (key,), done.append, **named))
            assert done == ["alpha", "beta"] and unread == ["aw", "dev"], (said, unread)
            assert said[0].startswith(machines.REMOVED.format(name="alpha", account="aw")), said
            assert said[1].startswith(machines.REMOVED.format(name="beta", account="dev")), said
            for name, each in made.items():
                gh = each.home / ".config" / "gh"
                assert (gh / "hosts.yml").read_text() == GH_OTHER and not (gh / "fake-token").exists(), name
                assert not (each.home / ".config" / "agent-warehouse" / "gh-login").exists(), name
                assert "auth logout" not in (gh / "calls.log").read_text(), name
                again = Line("login", {"names": [name], "only": "github"}, host_flag="")
                marker = ".config/agent-warehouse/gh-login"
                gone = printer.said(machines.GH_GONE, {"person": "dev", "marker": marker, "line": again, "name": name})
                assert gone in said[list(made).index(name)], said
            kept = f"{PERSON}\n{ANOTHER}\n{MIXED}\n{PLAIN}\n"
            assert (made["alpha"].home / ".ssh" / "authorized_keys").read_text() == kept
            assert machines.MIXED.format(name="alpha", lines=".ssh/authorized_keys:5") in said[0], said
            assert (made["beta"].home / ".ssh" / "authorized_keys").read_text() == f"{PERSON}\n"
            assert FLEET_KEY.split()[1] not in (made["alpha"].home / ".ssh" / "authorized_keys2").read_text()
            (beta / "linked").write_text(f"{FLEET_KEY} linked\n")
            os.link(beta / "linked", beta / "authorized_keys2")
            [left] = asyncio.run(machines.unkeyed(ctx, host, ("beta",), (key,), done.append))
            product = Path(os.environ["HOME"]) / ".ssh" / "agent-warehouse.known_hosts"
            unfiled = [each for each in product.read_text().splitlines() if each != made["alpha"].line]
            product.write_text("".join(f"{each}\n" for each in unfiled))
            [unpinned] = asyncio.run(machines.proved(ctx, host, ("alpha",)))
            assert "Host key verification failed" in unpinned.why, unpinned
            assert product.read_text().splitlines() == unfiled
            identity, _, carried = made["alpha"].line.partition(" ")
            handed = handed_back(tmp_path / "handed.age", _saves_key(where), {identity: carried})
            assert "1 VM(s)' host keys filed" in handback.imported(where, CONTROLLER, handed, os.environ).said
            assert asyncio.run(machines.proved(ctx, host, ("alpha",))) == (retire.Proof("alpha"),)
            unshown = machines.UNPROVED.format(why=machines.UNSHOWN)
            for said in ("authorizedkeysfile .ssh/authorized_keys\\nauthorizedkeyscommand /usr/bin/keys %%u", None):
                if said is None:
                    _executable(sshd, "#!/bin/sh\nexit 1\n")
                else:
                    _sshd(tmp_path, said)
                assert asyncio.run(machines.proved(ctx, host, ("beta",))) == (retire.Proof("beta", unshown),), said
                kept = asyncio.run(machines.unkeyed(ctx, host, ("beta",), (key,), done.append))
                assert kept == (machines.UNREMOVED.format(name="beta", why=machines.UNSHOWN),), kept
                assert done == ["alpha", "beta"] and FLEET_KEY in (beta / "linked").read_text(), said
        assert left.startswith("beta: the retired controller's key was not taken out (") and "hard-links" in left, left
        assert done == ["alpha", "beta"] and FLEET_KEY in (beta / "linked").read_text()
        assert alone and all(alone), alone


@pytest.mark.parametrize("lift", ["listed", "proved again", "record"])
def test_a_hold_lifted_mid_run_stops_the_retire_before_the_record_or_the_mark(tmp_path, monkeypatch, lift) -> None:
    """Review 681's M2: the retire reads its hold again before the record and before the mark, and stops, exit 2, with
    nothing more changed, where it was lifted (a lift, the holding computer revoked, a rebuild): after the VMs are
    listed or proved, nothing recorded; after the record, the mark still naming the controller. Run again, it holds
    the controller again before a record, and lists the VMs again before a mark."""
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    recording = retire._recorded

    def recorded(home: paths.Home, plan: retire.Plan) -> None:
        recording(home, plan)
        world.step("record")

    monkeypatch.setattr(retire, "_recorded", recorded)
    world.lift = lift
    ended = _run(world)
    assert ended.status == EXITS["failed"] and "no longer held" in ended.said[-1], ended.said
    assert "mark" not in world.calls and world.comment == mark.Mark(FLEET, CONTROLLER).line
    held = records.read(world.home)
    assert held is not None and (held.retiring is not None) is (lift == "record"), held
    world.lift, ran = "", len(world.calls)
    assert _run(world).status == EXITS["done"]
    again = world.calls[ran:]
    assert again[0] == ("listed" if lift == "record" else "hold") and "mark" in again, again
