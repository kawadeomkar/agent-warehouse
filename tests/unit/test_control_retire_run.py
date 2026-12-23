"""control --retire at the command line (lib/claude_vm/control/retire_run.py, card L25c; §16.11).

In this process, the run as tools/aw starts it, its parties stood in: the plan said and the fleet's ID typed, from a
client and from a record at none, to each of its exits; --give-up and rekey; review 665's M3 (machines.Refused from
the listing a retire.Refused); review 689's ruling on review 673's M2 (a VM a drained job made, its host key in the
second hand-back alone, the import run again); the release's item by state (review 710's L3); --lift and the page's
Lift (review 681's M3). Against F30's stand-in machines: step 8 takes out the lines the record names. Through tools/aw:
the refusal with nothing to retire."""

from __future__ import annotations

import asyncio
import dataclasses
import os
import sqlite3
from collections.abc import Callable, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aw_kit import run_aw
from test_control_bootstrap import _reports
from test_control_retire import (
    CONTROLLER,
    FLEET,
    PERSON,
    SECOND,
    Admin,
    Ctl,
    Over,
    World,
    _client,
    _controlled,
    _home,
    _retiring,
)

from claude_vm.control import machines, retire, retire_run
from claude_vm.control.client import control as later
from claude_vm.control.client import remote, state
from claude_vm.control.service import api, attention, jobs
from claude_vm.fleet import paths
from claude_vm.fleet import record as records
from claude_vm.guest import keylines
from claude_vm.runs import ask, locks
from claude_vm.schema.words import EXITS, VERBS
from claude_vm.ssh import hostkeys, runner


class Planned(Over):
    """Over with the plan's listing (Here.planned), and VMs step 8 does not reach while unreached holds them."""

    def __init__(self, world: World) -> None:
        super().__init__(world)
        self.unreached: set[str] = set()
        self.plan: retire.Plan | None = None

    async def planned(self) -> tuple[str, ...]:
        self.world.step("planned")
        return tuple(self.world.vms)

    async def unkeyed(self, vms: Sequence[str], found: Sequence[Any], done: Callable[[str], None]) -> tuple[str, ...]:
        told = tuple(f"{vm} was not reached." for vm in vms if vm in self.unreached)
        return told + await super().unkeyed([vm for vm in vms if vm not in self.unreached], found, done)


def _ended() -> None:
    """The locks this process's runs took let go, as each run's process ending lets them go."""
    for key in list(locks._TAKEN):
        locks._let_go(key)


def _parties(monkeypatch, world: World, over: Over, typed: list[str]) -> list[str]:
    """retire_run's parties stood in for world, the terminal one, each answer typed the next of typed: the questions."""
    asked: list[str] = []
    closed: list[bool] = []

    def made(_ctx, _home, _plan, _environ, _say) -> retire_run.Made:
        return retire_run.Made(Ctl(world), Admin(world), over, lambda: closed.append(True))  # type: ignore[arg-type]

    async def answer(_ctx, question: str, _default: str, *_: object, **__: object) -> str:
        asked.append(question)
        return typed.pop(0)

    monkeypatch.setattr(retire_run, "PARTS", made)
    monkeypatch.setattr(ask, "terminal", lambda: 0)
    monkeypatch.setattr(ask, "ask", answer)
    return asked


def test_a_retire_says_its_plan_has_the_fleet_s_id_typed_and_runs_from_a_client_then_from_a_record_at_none(
    tmp_path, monkeypatch
) -> None:
    """At a client the record names the controller: the plan names the VMs each host's administrator lists, what is
    lost and deleted, and the approval; an answer that is not the fleet's ID declines, exit 1, nothing asked of any
    machine. Typed, the retire runs; b not reached at step 8 ends it at 2, past its record. At the record at none
    (LISTED) it says what is left, asks again, and finishes: exit 0, the client folder gone."""
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    over = Planned(world)
    asked = _parties(monkeypatch, world, over, ["7c9e", FLEET, FLEET])
    said = _reports(monkeypatch)
    found = records.read(world.home)
    assert found is not None
    declined = remote.client(world.home, found, VERBS["control"], None, {"retire": True}, environ=dict(os.environ))
    assert declined == EXITS["refused"] and world.calls == ["planned"], world.calls
    assert records.read(world.home) == _controlled() and len(said) == 1, said
    _ended()
    for part in ("a, b", "approvals_cli", "Lost:", "Deleted:", FLEET, CONTROLLER):
        assert part in said[0], part
    over.unreached = {"b"}
    left = remote.client(world.home, found, VERBS["control"], None, {"retire": True}, environ=dict(os.environ))
    assert left == EXITS["failed"] and records.read(world.home) == _retiring("b"), said
    assert world.calls[1:3] == ["planned", "export"] and "tokens" not in world.calls
    _ended()
    over.unreached = set()
    said.clear()
    done = retire_run.control(None, world.home, {"retire": True}, dict(os.environ))
    out = " ".join(said)
    assert done == EXITS["done"] and world.calls[-1] == "standalone" and not state.folder(world.home).exists()
    assert retire_run.PLAN_LISTED.format(controller=CONTROLLER, fleet=FLEET, vms="b") in out, out
    assert asked == [retire_run.ASKED.format(fleet=FLEET, controller=CONTROLLER)] * 3


def test_the_command_refuses_before_its_run_and_without_a_terminal(tmp_path, monkeypatch, capfd) -> None:
    """--give-up alone, another option beside --retire, an agent device, nothing to retire and no terminal: each
    refused, exit 1, said on standard error, nothing asked."""
    home = _home(tmp_path, _controlled())
    _client(home)
    environ = dict(os.environ)
    cases = (
        ({"give_up": True}, environ, retire_run.GIVE_UP_ALONE),
        ({"retire": True, "reboot": True}, environ, retire_run.ALONE),
        ({"retire": True}, {**environ, state.AGENT_DEVICE: "agent1"}, retire_run.AGENT),
        ({"retire": True}, environ, retire_run.NO_TERMINAL),
    )
    monkeypatch.setattr(ask, "terminal", lambda: None)
    for values, given, said in cases:
        assert retire_run.control(None, home, values, given) == EXITS["refused"], values
        assert capfd.readouterr().err.strip() == said, values
    records.write(home, dataclasses.replace(_controlled(), controller=records.NONE))
    assert retire_run.control(None, home, {"retire": True}, environ) == EXITS["refused"]
    assert capfd.readouterr().err.strip() == retire.NOTHING.format(file=retire._file(home))


def test_the_retire_refused_through_tools_aw_with_nothing_to_retire(home) -> None:
    """The words reach the handler: control --retire at a fleet with no controller, exit 1, its one sentence."""
    from harness import REPO

    where = paths.home(REPO)
    paths.fleet_dir(where).mkdir(parents=True, exist_ok=True)
    records.write(where, dataclasses.replace(_controlled(), controller=records.NONE))
    ran = run_aw("control", "--retire", home=home)
    assert ran.returncode == EXITS["refused"] and "there is no controller to retire" in ran.stderr, ran
    assert "Traceback" not in ran.stderr


def test_give_up_and_rekey_run_over_the_held_controller(tmp_path, monkeypatch, capfd) -> None:
    """--retire --give-up gives the retire under way up through Bridged (stood in), said; at a record past the record,
    PAST. rekey reads the passphrase hidden, refuses an empty one before anything, and re-keys through Bridged."""
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    given: list[object] = []

    class Held(Ctl):
        async def rekeyed(self, secret) -> retire.Rekeyed:
            given.append(secret.reveal())
            return retire.Rekeyed("The store is re-keyed.", True)

    monkeypatch.setattr(retire_run, "_held", lambda *_: Held(world))
    said = _reports(monkeypatch)
    environ = dict(os.environ)
    assert retire_run.control(None, world.home, {"retire": True, "give_up": True}, environ) == EXITS["done"]
    assert said == [retire.GIVEN_UP.format(controller=CONTROLLER)] and world.calls == ["given up"]
    _ended()
    assert retire_run.rekey(None, world.home, environ, read=lambda: "") == EXITS["refused"]
    assert capfd.readouterr().err.strip() == retire_run.NO_PASSPHRASE and given == []
    assert retire_run.rekey(None, world.home, environ, read=lambda: "the passphrase") == EXITS["done"]
    assert said[-1] == "The store is re-keyed." and given == ["the passphrase"]
    _ended()
    records.write(world.home, _retiring("a"))
    assert retire_run.control(None, world.home, {"retire": True, "give_up": True}, environ) == EXITS["refused"]
    assert "is past its record" in said[-1], said


def test_a_listing_refused_is_a_retire_refusal_never_a_traceback(tmp_path, monkeypatch) -> None:
    """Review 665's M3: machines.listed's and unkeyed's machines.Refused leave Here as retire.Refused, so retired
    ends with exit 2 and the sentence, the record unwritten."""
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    plan = retire.planned(world.home, lambda: tuple(world.vms))
    here = retire_run.Here(SimpleNamespace(), world.home, plan, (), None, {})  # type: ignore[arg-type]
    here.hosts = [SimpleNamespace(name="pve")]  # type: ignore[list-item]

    def refused(_host) -> tuple[str, ...]:
        raise machines.Refused(machines.RELISTED.format(why="the pool could not be read"))

    async def stopped(*_: object, **__: object) -> tuple[str, ...]:
        raise machines.Refused(machines.RETIRE_STOPPED)

    monkeypatch.setattr(machines, "listed", refused)
    with pytest.raises(retire.Refused) as listing:
        asyncio.run(here.listed())
    assert listing.value.sentence == machines.RELISTED.format(why="the pool could not be read")

    class Listing(Over):
        async def listed(self) -> tuple[str, ...]:
            return await here.listed()

    ended = asyncio.run(retire.retired(world.home, plan, Ctl(world), Admin(world), Listing(world), say=lambda _: None))
    assert ended.status == EXITS["failed"] and ended.said[-1] == listing.value.sentence, ended
    assert records.read(world.home) == _controlled()
    monkeypatch.setattr(machines, "listed", lambda _host: ("a",))
    monkeypatch.setattr(machines, "unkeyed", stopped)
    with pytest.raises(retire.Refused) as unkeyed:
        asyncio.run(here.unkeyed(("a",), (), lambda _: None))
    assert unkeyed.value.sentence == machines.RETIRE_STOPPED


def test_the_proofs_and_step_8_go_to_the_host_whose_pool_owns_each_vm(tmp_path, monkeypatch) -> None:
    """Over several hosts each VM is proved and unkeyed at the host whose pool lists it, with the record's IDs; one no
    pool lists goes to the first, which says it gone and takes it off the list."""
    world = World(_home(tmp_path, _controlled()))
    plan = retire.planned(world.home, lambda: ("a", "b"))
    here = retire_run.Here(SimpleNamespace(), world.home, plan, (), None, {})  # type: ignore[arg-type]
    here.hosts = [SimpleNamespace(name="pve"), SimpleNamespace(name="pve2")]  # type: ignore[list-item]
    pools = {"pve": ("a",), "pve2": ("b",)}
    calls: list[tuple[object, ...]] = []

    async def proved(_ctx, host, names) -> tuple[retire.Proof, ...]:
        calls.append(("proved", host.name, tuple(names)))
        return tuple(retire.Proof(name, gone=name not in pools[host.name]) for name in names)

    async def unkeyed(_ctx, host, names, _keys, _done, *, fleet: str, controller: str) -> tuple[str, ...]:
        calls.append(("unkeyed", host.name, tuple(names), fleet, controller))
        return tuple(names)

    monkeypatch.setattr(machines, "listed", lambda host: pools[host.name])
    monkeypatch.setattr(machines, "proved", proved)
    monkeypatch.setattr(machines, "unkeyed", unkeyed)
    assert asyncio.run(here.proved(("a", "b", "ghost"))) == (
        retire.Proof("a"),
        retire.Proof("b"),
        retire.Proof("ghost", gone=True),
    )
    assert asyncio.run(here.unkeyed(("a", "b", "ghost"), (), lambda _: None)) == ("a", "b", "ghost")
    assert calls == [
        ("proved", "pve", ("a", "b", "ghost")),
        ("proved", "pve2", ("b", "ghost")),
        ("unkeyed", "pve", ("a",), FLEET, CONTROLLER),
        ("unkeyed", "pve2", ("b",), FLEET, CONTROLLER),
        ("unkeyed", "pve", ("ghost",), FLEET, CONTROLLER),
    ]


def test_a_vm_a_drained_job_made_has_its_host_key_from_the_import_run_again(tmp_path, aw_home, monkeypatch) -> None:
    """Review 689's ruling on 673's M2: the retire's import through Here (handback.imported). The hold drains a job
    that made c, so its digest differs: exported and imported again, the second hand-back files c's host key, which
    the first did not carry; c stops the run before the record, and run again it is keyed, proved and retired."""
    from test_control_retire_admin import ALPHA, ALPHA_KEY, HANDED, _host_key, _saves_key, handed_back

    aw_home.mkdir()
    world = World(_home(tmp_path, _controlled()), drains=True)
    key = _saves_key(world.home)
    third, third_key = "agent-warehouse-0c0c0c0c-1d1d-4e2e-8f3f-404040404040", _host_key(5)
    first = handed_back(tmp_path / "first.age", key, {ALPHA: ALPHA_KEY})
    second = handed_back(tmp_path / "second.age", key, {ALPHA: ALPHA_KEY, third: third_key})
    world.digest = HANDED[first]
    handed: list[Path] = []

    class Draining(Ctl):
        async def handed_back(self) -> Path:
            self.world.step("export")
            handed.append(second if "c" in self.world.vms else first)
            return handed[-1]

        async def hold(self) -> retire.Hold:
            held = await super().hold()
            self.world.digest = HANDED[second]
            return dataclasses.replace(held, digest=HANDED[second])

    class Driven(retire_run.Here):
        def __init__(self) -> None:
            super().__init__(SimpleNamespace(), world.home, plan, (), None, os.environ)  # type: ignore[arg-type]
            self.stood = Over(world)

        async def imported(self, export: Path) -> retire.Imported:
            world.step("import")
            return await super().imported(export)

        async def proved(self, vms):
            return await self.stood.proved(vms)

        async def listed(self):
            return await self.stood.listed()

        async def unkeyed(self, vms, found, done):
            return await self.stood.unkeyed(vms, found, done)

        async def standalone(self) -> str:
            return await self.stood.standalone()

    plan = retire.planned(world.home, lambda: tuple(world.vms))
    first_run = asyncio.run(retire.retired(world.home, plan, Draining(world), Admin(world), Driven(), say=print))
    assert first_run.status == EXITS["failed"] and first_run.said[-1].startswith("error: c appeared"), first_run
    assert handed == [first, second] and world.calls.count("import") == 2, world.calls
    assert hostkeys.kept(runner.KNOWN_HOSTS, third) == (hostkeys.parse(third_key),)
    plan = retire.planned(world.home, lambda: tuple(world.vms))
    again = asyncio.run(retire.retired(world.home, plan, Draining(world), Admin(world), Driven(), say=print))
    assert again.status == EXITS["done"], again
    assert world.vms["c"] == {PERSON} and records.read(world.home) == _retiring()


def test_step_8_takes_out_the_lines_the_record_names_and_no_other_controller_s(monkeypatch) -> None:
    """by_record: every line in the product's form naming this fleet and the retired controller (a probe or hop key
    of its), never another controller's, a line of no form, or one this computer's ssh offers."""

    def line(fingerprint: str, form: bool, fleet: str | None, controller: str | None, own: bool = False):
        return keylines.KeyLine("authorized_keys", 1, fingerprint, form, fleet, controller, own)

    listed = SimpleNamespace(
        lines=(
            line("SHA256:probe", True, FLEET, CONTROLLER),
            line("SHA256:hop", True, FLEET, CONTROLLER),
            line("SHA256:other", True, FLEET, SECOND),
            line("SHA256:plain", False, None, None),
            line("SHA256:mine", True, FLEET, CONTROLLER, own=True),
        )
    )
    assert machines.by_record(listed, FLEET, CONTROLLER) == ("SHA256:hop", "SHA256:probe")  # type: ignore[arg-type]
    assert machines.by_record(listed, "", CONTROLLER) == ()  # type: ignore[arg-type]


def test_the_release_s_item_says_the_hold_by_its_state() -> None:
    """Review 710's L3: a retire under way names its holder and what it starts; a re-key owed names the computer, its
    rekey and its give-up, the retire's own jobs refused, and a rebuilt controller's give-up; never only "until the
    store is re-keyed". api.HELD names the lift (review 681's M3)."""
    under_way, owed, unheld = (
        attention.stored(False, [], released=each)[0].line["text"]
        for each in (("laptop1", "laptop1", None), ("laptop1", None, "laptop1"), ("laptop1", None, None))
    )
    assert "laptop1's retire, which is under way" in under_way and "control --retire --give-up" in under_way
    assert "control rekey" in owed and "rebuilt from an export" in owed
    assert "retire's own jobs among those refused" in owed
    assert "no computer holds it now" in unheld
    for said in (under_way, owed, unheld):
        assert not said.endswith("until the store is re-keyed at a person's approval"), said
    assert "control --lift" in api.ERRORS[api.HELD].message and "control rekey" in api.ERRORS[api.REKEYING].message


def test_lift_asks_retire_lift_at_a_person_s_approval_and_says_what_it_lifted(tmp_path) -> None:
    """--lift names the holder to retire.lift, asked with a request_id at its approval; a name of no device's form is
    refused before anything is asked."""
    from test_control_words import APPROVAL, REQUIRED, SIGNED, Fake, _ask, _keyed
    from test_control_words import CONTROLLER as KEYED

    controller = _keyed(tmp_path / "controller")
    lifted = Fake({"retire.lift": [REQUIRED, {"holder": "laptop2"}], "approval.read": [SIGNED]})
    status, out, err, opened = _ask(controller, {"lift": "laptop2"}, lifted)
    assert status == EXITS["done"] and out == later.LIFTED.format(controller=KEYED, holder="laptop2") + "\n"
    assert APPROVAL in err and [method for method, _ in lifted.calls] == ["retire.lift", "approval.read", "retire.lift"]
    assert {params["holder"] for method, params in lifted.calls if method == "retire.lift"} == {"laptop2"}
    unheld = _ask(controller, {"lift": "laptop2"}, Fake({"retire.lift": [{"holder": None}]}))
    assert unheld[1] == later.UNLIFTED.format(controller=KEYED, holder="laptop2") + "\n"
    bad = _ask(controller, {"lift": "Laptop 2"}, Fake({}))
    assert bad[0] == EXITS["refused"] and bad[3] == 0 and bad[2].startswith("error: --lift names a computer")


@pytest.mark.anyio
async def test_the_page_shows_the_hold_and_its_lift(tmp_path: Path) -> None:
    """Review 681's M3: the Controller screen names the computer holding the controller for its retire, with Lift
    (retire.lift, the holder hidden in its form) and the command's line; none where nothing holds it."""
    from test_control_approvals import Soft
    from test_control_controller_page import NOW, _control

    async with _control(tmp_path) as (page, _more):
        await page.enrol(Soft())
        unheld = " ".join((await page.get("/control")).text.split())

        def hold(connection: sqlite3.Connection) -> None:
            connection.execute(
                "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, ?)", (jobs.HOLD, "laptop2", NOW)
            )

        await page.store.write(hold)
        held = " ".join((await page.get("/control")).text.split())
    assert 'data-method="retire.lift"' not in unheld and 'id="hold"' not in unheld
    assert 'data-method="retire.lift"><input type="hidden" name="holder" value="laptop2">' in held
    assert "aw control --lift laptop2" in held and "The controller is held for the retire of laptop2" in held
