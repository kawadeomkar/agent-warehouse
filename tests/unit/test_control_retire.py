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
import json
import os
import shutil
import struct
import threading
from collections.abc import Callable, Iterator, Sequence
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_machine import also_takes, filed, machine, planted, ssh_stand_in
from fleet_fixture import Template
from harness import REPO
from pki import proxmox_pki
from test_aw_destroy import ALPHA, BETA, _fleet, _record
from test_aw_status_pool import FLEET as STATUS_FLEET
from test_aw_status_pool import _given as _status_given

from claude_vm.cli import status_pool
from claude_vm.control import machines, retire
from claude_vm.control.client import state
from claude_vm.engine import fleet
from claude_vm.fleet import hosts, mark, mode, paths
from claude_vm.fleet import record as records
from claude_vm.guest import keys
from claude_vm.hosts.model import Request
from claude_vm.pve import outside
from claude_vm.runs import job as jobs
from claude_vm.runs import rundir
from claude_vm.schema.words import EXITS

FLEET = "7c9e6679-7425-40de-944c-e07fc1f90ae7"
OTHER = "0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0"
CONTROLLER = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
SECOND = "2b3c4d5e-6f7a-4b8c-9d0e-1f2a3b4c5d6e"
EACH_WORKER = {"worker_fleet"}


def _line(seed: int, comment: str = "") -> str:
    blob = struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", 32) + bytes(range(seed, seed + 32))
    return f"ssh-ed25519 {base64.b64encode(blob).decode()}" + (f" {comment}" if comment else "")


FLEET_KEY, PERSON = _line(64), _line(128, "me@laptop")
PRODUCT = f"{FLEET_KEY} agent-warehouse:fleet={FLEET}:controller={CONTROLLER}"


def _controlled(**more: object) -> records.FleetRecord:
    named = (records.Controller(CONTROLLER, FLEET_KEY),)
    return records.FleetRecord(records.CONTROLLED, FLEET, records.KNOWN, CONTROLLER, controllers=named, **more)


def _retiring(*names: str) -> records.FleetRecord:
    named = (records.Controller(CONTROLLER, FLEET_KEY, records.RETIRED),)
    listing = records.Retiring(CONTROLLER, names) if names else None
    return records.FleetRecord(records.CONTROLLED, FLEET, records.KNOWN, controllers=named, retiring=listing)


# ---------------------------------------------------------------- the mark, the copy and the gate ----


@pytest.mark.parametrize(
    ("comment", "after"),
    [
        (
            f"ours agent-warehouse fleet={FLEET} controller={CONTROLLER}\nkept",
            f"ours {mark.Mark(FLEET, 'none').line}\nkept",
        ),
        (mark.Mark(FLEET, mark.NONE).line, mark.Mark(FLEET, mark.NONE).line),
        ("no mark here", "carries no mark of a fleet"),
        (mark.Mark(OTHER, CONTROLLER).line, f"names another fleet, {OTHER}"),
        (mark.Mark(FLEET, SECOND).line, f"this fleet has a control VM ({SECOND})"),
        ("agent-warehouse fleet=x controller=none", "does not read as one"),
    ],
)
def test_the_mark_is_rewritten_to_none_from_the_retired_control_vm_alone(comment: str, after: str) -> None:
    """unnamed writes the retire's mark, the rest of the comment byte for byte, as it is where it says none, and
    refuses a comment with no mark, another fleet's, another control VM's or one it cannot read."""
    try:
        assert mark.unnamed(mark.Mark(FLEET, CONTROLLER), comment) == after
    except mark.Refused as refused:
        assert after in str(refused)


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
        " nothing changes it but aw control --retire run again at this computer, which finishes it"
    )
    assert fleet.retire_refusal(held, ["beta"]) is None


def test_status_says_a_retire_still_to_finish_beside_the_mark_s_sentence(tmp_path) -> None:
    """Between the record and the mark both lines stand in one item; once the mark says none, the retire's line alone;
    with no retire under way, nothing."""
    held = dataclasses.replace(_retiring("alpha"), fleet=STATUS_FLEET)
    for found, ours, said in (
        (mark.Mark(STATUS_FLEET, CONTROLLER), held, (mark.RETIRING.format(controller=CONTROLLER)[7:], mode.left(held))),
        (mark.Mark(STATUS_FLEET, mark.NONE), held, (mode.left(held),)),
        (mark.Mark(STATUS_FLEET, mark.NONE), dataclasses.replace(held, retiring=None), ()),
    ):
        reader = status_pool.Pool({**_status_given(tmp_path), "fleet": ours})
        answer = {"status": 200, "json": {"data": [{"comment": found.line, "members": []}]}}
        api = SimpleNamespace(later=lambda asked, answer=answer: answer)
        assert reader.members(None, api, [], lambda future: future) == []
        assert [item["level"] for item in reader.said] == (["problem"] if said else []), reader.said
        assert all(str(part) in reader.said[0]["text"] for part in said), reader.said


# ---------------------------------------------------------------- the plan ----


def _home(tmp_path: Path, held: records.FleetRecord | None = None) -> paths.Home:
    home = paths.Home(tmp_path, tmp_path / "state", tmp_path / "key", "variable")
    if held is not None:
        records.write(home, held)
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
    handing = dataclasses.replace(_controlled(), handing_over=records.HandingOver(CONTROLLER, ("pi",)))
    keyless = records.FleetRecord(records.CONTROLLED, FLEET, records.KNOWN, CONTROLLER)
    for held, said in (
        (handing, "control run again finishes the hand-over first"),
        (keyless, f"keeps no key line for the control VM {CONTROLLER}"),
        (records.first(FLEET), "no controller to retire"),
        (_retiring(), "no controller to retire"),
    ):
        with pytest.raises(retire.Refused) as refused:
            retire.planned(_home(tmp_path / str(len(said)), held), listed)
        assert refused.value.status == EXITS["refused"] and said in refused.value.sentence, refused.value.sentence
    assert retire.planned(_home(tmp_path / "fresh", _controlled()), listed) == retire.Plan(
        FLEET, CONTROLLER, FLEET_KEY, ("alpha", "beta"), retire.FRESH
    )
    assert retire.planned(_home(tmp_path / "listed", _retiring("beta")), listed).stage == retire.LISTED
    closing = _home(tmp_path / "closing", _retiring())
    _client(closing)
    assert retire.planned(closing, listed) == retire.Plan(FLEET, CONTROLLER, FLEET_KEY, (), retire.CLOSING)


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
    digest: str = "d1"
    calls: list[str] = dataclasses.field(default_factory=list)
    stop: str = ""

    def step(self, name: str) -> None:
        self.calls.append(name)
        if self.stop == name:
            raise Killed(name)


class Ctl:
    def __init__(self, world: World) -> None:
        self.world = world

    async def handed_back(self) -> retire.Export:
        self.world.step("export")
        return retire.Export(Path("/nonexistent/export.age"), self.world.digest)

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
        self.world.held = True
        self.world.step("hold")
        return retire.Hold("The controller is held, its jobs drained.", self.world.digest)

    async def synced(self) -> str:
        self.world.step("synced")
        return "Nothing waits on the controller."

    async def told(self) -> str:
        self.world.told = True
        self.world.step("told")
        return "The controller was told it is retired."


class Admin:
    def __init__(self, world: World) -> None:
        self.world = world

    def pool(self, _pool: str) -> SimpleNamespace:
        return SimpleNamespace(comment=self.world.comment)

    def pool_comment(self, _pool: str, comment: str) -> None:
        self.world.comment = comment

    async def unnamed(self, found: mark.Mark) -> str:
        outside.pool_marked(self, "agent-warehouse", partial(mark.unnamed, found))  # type: ignore[arg-type]
        self.world.step("mark")
        return "The pool's mark names no control VM."

    async def tokens(self) -> str:
        self.world.step("tokens")
        return "Both tokens' secrets were made again."

    async def removed(self) -> str:
        self.world.step("removed")
        return "The control VM was deleted."


class Over:
    def __init__(self, world: World) -> None:
        self.world = world

    async def imported(self, export: Path) -> str:
        self.world.step("import")
        return f"Imported {export.name}."

    async def proved(self, vms: Sequence[str]) -> tuple[tuple[str, str], ...]:
        self.world.step("proved again" if "proved" in self.world.calls else "proved")
        return tuple((vm, "" if PERSON in self.world.vms[vm] else "Permission denied (publickey)") for vm in vms)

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
    "keyed b": (NONE, EVERY),
    "proved": (NONE, EVERY),
    "hold": (NONE, NONE),
    "synced": (NONE, NONE),
    "proved again": (NONE, NONE),
    "record": (NONE, NONE),
    "mark": (NONE, NONE),
    "told": (NONE, NONE),
    "unkeyed a": ({"a"}, NONE),
    "unkeyed b": (EVERY, NONE),
    "tokens": (EVERY, NONE),
    "removed": (EVERY, NONE),
    "standalone": (EVERY, NONE),
}


@pytest.mark.parametrize("stop", list(STOPS))
def test_a_stop_after_each_step_leaves_each_vm_to_one_party_and_the_retire_again_finishes(tmp_path, monkeypatch, stop):
    """The computer changes a VM only from the mark on, once its key is out; the controller none from its hold; between
    the hold and the record nobody; each VM a party may change holds that party's key; the retire run again finishes
    from where the record stands, the tokens made once where their stop came after them."""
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
    assert world.calls[-1] == "proved" and world.comment == mark.Mark(FLEET, CONTROLLER).line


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


# ---------------------------------------------------------------- against the fake and stand-in machines ----


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet whole_fleet copies for this module's tests on this worker (fleet_fixture.Template)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@pytest.fixture
def job(home) -> Iterator[jobs.Job]:
    made = jobs.create(paths.jobs_dir(paths.home(REPO)), "control", "control", "pve", [], {"kind": "terminal"}, True)
    rundir.make(made)
    yield made
    rundir.remove(made)
    jobs.drop(made)


def test_this_computer_proves_its_login_and_takes_the_fleet_key_out_of_every_file_sshd_reads(
    home, tmp_path: Path, pki, worker_fleet, job, monkeypatch, engine_guard
) -> None:
    """alpha's record names the automation account aw, beta's none; alpha holds a copy of the fleet's line in
    authorized_keys2. Both are proved by your key, ghost (no VM of the pool) is gone; a changing run is refused either
    while the record's retire lists it; the fleet key comes out of every file, your line kept, each off the list."""
    monkeypatch.setattr(machines, "PYTHON", "python3")
    monkeypatch.setattr(machines, "SUDO", "sudo")
    root = tmp_path / "machines"
    for fake, _ in _fleet(home, tmp_path, pki, template=worker_fleet):
        made = {}
        for vmid, name, automation in ((ALPHA, "alpha", "aw"), (BETA, "beta", "")):
            made[name] = machine(root, name)
            planted(fake.base, vmid, made[name])
            _record(fake, vmid, name=name, automation=automation)
            filed(made[name], Path(os.environ["HOME"]) / ".ssh" / "agent-warehouse.known_hosts")
            (made[name].home / ".ssh").mkdir(mode=0o700, exist_ok=True)
            (made[name].home / ".ssh" / "authorized_keys").write_text(f"{PERSON}\n{PRODUCT}\n")
        (made["alpha"].home / ".ssh" / "authorized_keys2").write_text(f"{FLEET_KEY} copied\n")
        also_takes(root, made["alpha"], "aw")
        engine_guard.first_on_path(ssh_stand_in(root, list(made.values())))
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
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as host:
            with pytest.raises(fleet.Refused) as refused:
                fleet.requested(host, ("beta",), change=True)
            assert str(refused.value).startswith("error: beta: this computer's retire of the control VM"), refused.value
            assert asyncio.run(machines.proved(ctx, host, ("alpha", "beta", "ghost"))) == (
                ("alpha", ""),
                ("beta", ""),
                ("ghost", machines.RETIRE_GONE.format(name="ghost", pool=host.pool, host=host.name)),
            )
            said = asyncio.run(machines.unkeyed(ctx, host, ("alpha", "beta"), (key,), done.append))
        assert done == ["alpha", "beta"], said
        assert said[0].startswith(machines.REMOVED.format(name="alpha", account="aw")), said
        assert said[1].startswith(machines.REMOVED.format(name="beta", account="dev")), said
        for name in ("alpha", "beta"):
            assert (made[name].home / ".ssh" / "authorized_keys").read_text() == f"{PERSON}\n", name
        assert FLEET_KEY.split()[1] not in (made["alpha"].home / ".ssh" / "authorized_keys2").read_text()
