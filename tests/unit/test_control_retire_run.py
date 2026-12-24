"""control --retire at the command line (lib/claude_vm/control/retire_run.py, card L25c; §16.11).

In this process, the run as tools/aw starts it, its parties stood in: the plan said and the fleet's ID typed, from a
client and from a record at none, to each of its exits; --give-up and rekey; review 665's M3 (machines.Refused from
the listing a retire.Refused); review 689's ruling on review 673's M2 (a VM a drained job made, its host key in the
second hand-back alone, the import run again); the release's item by state (review 710's L3); --lift and the page's
Lift (review 681's M3). Against F30's stand-in machines: step 8 takes out the lines the record names. Through tools/aw:
the refusal with nothing to retire. Review 717's round: a refusal inside retired said (H1); rekey's passphrase read as
unlock reads it (M3); --lift's form the table's (M4); one retire over a whole fleet at the fake Proxmox, the controller
alone stood in (M5); the hosts' refusal said (L1); --give-up's and rekey's refusals before their run (L2); a revoked
re-key's item (L3); the page's Lift by the hold's state (L4); a name two pools list (L5); step 8's fleet filter and a
key with a line of another form (L6, L8). Card L95: a fleet of machines alone (no host's folder) retires its controller,
its plan in its own words, the controller's machine said with what is left there, a tell refused owed, a stop at each
point and the retire again."""

from __future__ import annotations

import asyncio
import dataclasses
import datetime
import functools
import hashlib
import os
import sqlite3
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aw_kit import run_aw
from fleet_fixture import Template
from pki import proxmox_pki
from test_control_bootstrap import _reports
from test_control_retire import (
    CONTROLLER,
    FLEET,
    FLEET_KEY,
    OTHER,
    PERSON,
    PRODUCT,
    SECOND,
    Admin,
    Ctl,
    Killed,
    Over,
    World,
    _client,
    _controlled,
    _home,
    _line,
    _retiring,
)

from claude_vm.control import bootstrap, machines, retire, retire_run
from claude_vm.control.client import control as later
from claude_vm.control.client import remote, state
from claude_vm.control.service import api, attention, holder, jobs, retiring
from claude_vm.fleet import paths
from claude_vm.fleet import record as records
from claude_vm.guest import keylines, marker
from claude_vm.runs import ask, locks
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS, VERBS
from claude_vm.secret import Secret
from claude_vm.ssh import hostkeys, runner

EACH_WORKER = {"worker_fleet"}


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet whole_fleet copies for this module's tests on this worker (fleet_fixture.Template)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


class Planned(Over):
    """Over with the plan's listing (Here.planned), and VMs step 8 does not reach while unreached holds them."""

    def __init__(self, world: World) -> None:
        super().__init__(world)
        self.unreached: set[str] = set()
        self.plan: retire.Plan | None = None

    async def planned(self) -> tuple[str, ...]:
        self.world.step("planned")
        return tuple(self.world.vms)

    async def adopted(self) -> tuple:
        return ()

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
    tmp_path, monkeypatch, capfd
) -> None:
    """At a client the record names the controller: the plan names the VMs each host's administrator lists, what is
    lost and deleted, and the approval; an answer that is not the fleet's ID declines, exit 1, nothing asked of any
    machine. Typed, the retire runs; b not reached at step 8 ends it at 2, past its record. At the record at none
    (LISTED) it says what is left, asks again, and finishes: exit 0, the client folder gone. L43's sitting: the plan and
    the report that ends a failed run are printed at the terminal, not in the run's log alone."""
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
    assert said[0] in capfd.readouterr().out
    over.unreached = {"b"}
    left = remote.client(world.home, found, VERBS["control"], None, {"retire": True}, environ=dict(os.environ))
    assert left == EXITS["failed"] and records.read(world.home) == _retiring("b"), said
    printed = capfd.readouterr()
    assert said[-1] in printed.out + printed.err, (said[-1], printed)
    assert world.calls[1:3] == ["planned", "export"] and "tokens" not in world.calls
    _ended()
    over.unreached = set()
    said.clear()
    done = retire_run.control(None, world.home, {"retire": True}, dict(os.environ))
    out = " ".join(said)
    assert done == EXITS["done"] and world.calls[-1] == "standalone" and not state.folder(world.home).exists()
    assert retire_run.PLAN_LISTED.format(controller=CONTROLLER, fleet=FLEET, vms="b") in out, out
    assert asked == [retire_run.ASKED.format(fleet=FLEET, controller=CONTROLLER)] * 3


def test_the_controller_s_own_keys_are_read_for_the_retire_or_why_not_said(tmp_path, monkeypatch) -> None:
    """L43's sitting: where the fleet's settings.yml lists no key of the person's, the retire reads the controller's own
    settings as aw settings reads them at its client; no client folder here, or a controller that does not answer, is
    why, said, a dead one's after one dial (the transport's ConnectTimeout, 10 s measured), never a reconnect's wait."""
    from claude_vm.control.client import settings

    home, real = _home(tmp_path, _controlled()), settings._answered
    environ = dict(os.environ)
    assert "holds no client folder" in str(retire_run._their_settings(home, environ, CONTROLLER))
    _client(home)

    def answered(_controller, _dir, command, _connect, _err, given) -> object:
        assert command.values == {"name": "vm_ssh_public_keys"} and given == {}, (command, given)
        return {"settings": {"vm_ssh_public_keys": [PERSON]}}

    def lost(_controller, _dir, _command, _connect, err, _given) -> object:
        print("error: the controller could not be reached (No route to host).", file=err)
        return EXITS["failed"]

    monkeypatch.setattr(settings, "_answered", answered)
    assert retire_run._their_settings(home, environ, CONTROLLER) == {"vm_ssh_public_keys": [PERSON]}
    monkeypatch.setattr(settings, "_answered", lost)
    why = retire_run._their_settings(home, environ, CONTROLLER)
    assert why == "the controller could not be reached (No route to host)", why
    # test: L43's second round (item 3), a dead controller is dialled once, never through _Acting's RECONNECT
    from claude_vm.control.client import transport

    monkeypatch.setattr(settings, "_answered", real)
    dialled: list[object] = []

    def dead(controller, _dir, *_):
        dialled.append(controller.controller)
        raise transport.Lost("ssh: connect to host 192.0.2.9 port 22: Connection timed out")

    monkeypatch.setattr(transport, "connect", dead)
    monkeypatch.setattr(time, "sleep", lambda _: pytest.fail("the read of a dead controller's keys waited"))
    why = retire_run._their_settings(home, environ, CONTROLLER)
    assert dialled == [CONTROLLER] and "Connection timed out" in str(why), (dialled, why)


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
    from claude_vm.fleet import vaultkey

    monkeypatch.setattr(vaultkey, "undumpable", lambda: None)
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
    assert capfd.readouterr().err.strip() == later.EMPTY and given == []
    assert retire_run.rekey(None, world.home, environ, read=lambda: "the passphrase") == EXITS["done"]
    assert said[-1] == "The store is re-keyed." and given == ["the passphrase"]
    _ended()
    records.write(world.home, _retiring("a"))
    assert retire_run.control(None, world.home, {"retire": True, "give_up": True}, environ) == EXITS["refused"]
    assert "is past its record" in capfd.readouterr().err


def _jobs(home: paths.Home) -> list[str]:
    folder = paths.jobs_dir(home)
    return sorted(os.listdir(folder)) if folder.is_dir() else []


def test_give_up_and_rekey_refuse_before_their_run_and_rekey_reads_as_unlock_reads(
    tmp_path, monkeypatch, capfd
) -> None:
    """Review 717's L2: a record past its record, and no client folder of the controller, refuse --give-up and rekey
    before a job record or log is made, and before the passphrase is asked. Its M3: rekey's read is unlock's (no core
    dump first; a Ctrl-C, text not UTF-8, no terminal and nothing typed each said), never a traceback, no run made."""
    import shutil

    from claude_vm.fleet import vaultkey

    home = _home(tmp_path, _retiring("a"))
    _client(home)
    environ = dict(os.environ)
    order: list[str] = []

    def typed() -> str:
        order.append("read")
        return "the passphrase"

    def interrupted() -> str:
        order.append("read")
        raise KeyboardInterrupt

    def undecoded() -> str:
        raise UnicodeDecodeError("utf-8", b"", 0, 1, "not text")

    monkeypatch.setattr(vaultkey, "undumpable", lambda: order.append("undumpable"))
    for refused, why in ((_retiring("a"), "is past its record"), (_controlled(), "holds no client folder")):
        records.write(home, refused)
        if refused == _controlled():
            shutil.rmtree(state.folder(home))
        assert retire_run.rekey(None, home, environ, read=typed) == EXITS["refused"]
        assert retire_run.control(None, home, {"retire": True, "give_up": True}, environ) == EXITS["refused"]
        err = capfd.readouterr().err
        assert err.count(why) == 2 and order == [] and _jobs(home) == [], (err, order)
    _client(home)
    for read, status, said in (
        (interrupted, EXITS["cancelled"], later.UNASKED),
        (undecoded, EXITS["refused"], later.NOT_TEXT),
        (lambda: None, EXITS["refused"], retire_run.NO_PASSPHRASE),
        (lambda: "", EXITS["refused"], later.EMPTY),
    ):
        order.clear()
        assert retire_run.rekey(None, home, environ, read=read) == status, said
        assert capfd.readouterr().err.strip() == said and order[0] == "undumpable", order
    assert _jobs(home) == []


def test_a_listing_refused_is_a_retire_refusal_never_a_traceback(tmp_path, monkeypatch) -> None:
    """Review 665's M3: machines.listed's and unkeyed's machines.Refused leave Here as retire.Refused, so retired
    ends with exit 2 and the sentence, the record unwritten."""
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    plan = retire.planned(world.home, lambda: tuple(world.vms))
    here = retire_run.Here(SimpleNamespace(), world.home, plan, (), None, {})  # type: ignore[arg-type]
    here.hosts = [SimpleNamespace(name="pve")]  # type: ignore[list-item]

    def refused(_host, _again) -> tuple[str, ...]:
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
    monkeypatch.setattr(machines, "listed", lambda _host, _again: ("a",))
    monkeypatch.setattr(machines, "unkeyed", stopped)
    with pytest.raises(retire.Refused) as unkeyed:
        asyncio.run(here.unkeyed(("a",), (), lambda _: None))
    assert unkeyed.value.sentence == machines.RETIRE_STOPPED


def test_a_refusal_inside_the_retire_is_said_at_the_terminal_and_in_the_log(tmp_path, monkeypatch) -> None:
    """Review 717's H1: b's login with your keys not proved stops the retire after the hand-back, exit 2; the command
    says UNPROVED's sentence, as every refusal retired ends with, the record unwritten. Review 723's L1: a record the
    retire cannot write (a ValueError) is said as UNWRITTEN, at the terminal too, exit 2."""
    world = World(_home(tmp_path, _controlled()), unkeyable={"b"})
    _client(world.home)
    _parties(monkeypatch, world, Planned(world), [FLEET])
    said = _reports(monkeypatch)
    status = retire_run.control(None, world.home, {"retire": True}, dict(os.environ))
    _ended()
    assert status == EXITS["failed"] and "export" in world.calls, world.calls
    assert said[-1].startswith("error: b: Permission denied (publickey)"), said
    assert records.read(world.home) == _controlled()

    def unwritten(*_: object) -> None:
        raise ValueError("error: the record is not of its form (a probe's own)")

    world = World(_home(tmp_path / "unwritten", _controlled()))
    _client(world.home)
    _parties(monkeypatch, world, Planned(world), [FLEET])
    monkeypatch.setattr(retire, "_recorded", unwritten)
    said.clear()
    status = retire_run.control(None, world.home, {"retire": True}, dict(os.environ))
    _ended()
    head, _, _ = retire.UNWRITTEN.partition(" ({why})")
    assert status == EXITS["failed"] and "export" in world.calls, world.calls
    sentence = " ".join(said[-1].split())
    assert sentence.startswith(head.format(file=retire._file(world.home))), said
    assert "(the record is not of its form (a probe's own))" in sentence, said


def test_the_fleet_s_hosts_not_read_and_a_name_two_pools_list_are_said_before_the_hand_back(
    tmp_path, monkeypatch
) -> None:
    """Review 717's L1: bootstrap.places' hosts.Refused (not a ValueError) is said, exit 1, never a traceback. Its L5:
    a VM name two hosts' pools list, in any case, is refused in Here.planned, before the plan and the typed ID."""
    from claude_vm.control import bootstrap
    from claude_vm.hosts import model

    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    said = _reports(monkeypatch)
    asked: list[str] = []

    def unread(_environ, **_: object) -> tuple[object, ...]:
        raise model.Refused("error: the fleet has no host's folder")

    async def answer(_ctx, question: str, *_: object, **__: object) -> str:
        asked.append(question)
        return FLEET

    monkeypatch.setattr(bootstrap, "places", unread)
    monkeypatch.setattr(ask, "terminal", lambda: 0)
    monkeypatch.setattr(ask, "ask", answer)
    assert retire_run.control(None, world.home, {"retire": True}, dict(os.environ)) == EXITS["refused"]
    _ended()
    assert said == ["error: the fleet has no host's folder"] and asked == [], said
    pools = {"pve": ("alpha", "beta"), "pve2": ("Beta",)}

    class Admitted:
        async def client(self, place: Any, _step: str) -> str:
            return place.host

    places = [SimpleNamespace(host=name) for name in pools]
    plan = retire.planned(world.home, tuple)
    here = retire_run.Here(SimpleNamespace(), world.home, plan, places, Admitted(), {})  # type: ignore[arg-type]
    monkeypatch.setattr(here, "_listed_as", lambda place, client: pools[client])
    with pytest.raises(retire.Refused) as twice:
        asyncio.run(here.planned())
    sentence = " ".join(twice.value.sentence.split())
    assert twice.value.status == EXITS["refused"] and "named Beta is in the fleet's pool on pve and on pve2" in sentence
    pools["pve2"] = ("gamma", "Gamma")
    with pytest.raises(retire.Refused) as once:
        asyncio.run(here.planned())
    sentence = " ".join(once.value.sentence.split())
    assert "the fleet's pool on pve2 lists two VMs named Gamma" in sentence and " and on " not in sentence, sentence
    pools["pve2"] = ("gamma",)
    assert asyncio.run(here.planned()) == ("alpha", "beta", "gamma")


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

    monkeypatch.setattr(machines, "listed", lambda host, _again: pools[host.name])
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
    """by_record: each key whose every line has no options and names this fleet and the retired controller in the
    product's form, never another controller's, another fleet's of its ID (review 717's L6), a line of no form, a
    reader's line with options (M1), or one this computer's ssh offers; a key with a plain line beside one naming them
    keeps both, its named line said as left (L8), but the retired controller's own key, which is taken whole."""

    def line(fingerprint: str, form: bool, fleet: str | None, controller: str | None, own: bool = False, at: int = 1):
        return keylines.KeyLine("authorized_keys", at, fingerprint, form, fleet, controller, own)

    listed = SimpleNamespace(
        lines=(
            line("SHA256:named", True, FLEET, CONTROLLER),
            line("SHA256:again", True, FLEET, CONTROLLER),
            line("SHA256:other", True, FLEET, SECOND),
            line("SHA256:elsewhere", True, OTHER, CONTROLLER),
            line("SHA256:plain", False, None, None),
            line("SHA256:reader", False, FLEET, CONTROLLER),
            line("SHA256:mine", True, FLEET, CONTROLLER, own=True),
            line("SHA256:edited", True, FLEET, CONTROLLER, at=7),
            line("SHA256:edited", False, None, None, at=8),
            line("SHA256:fleet", True, FLEET, CONTROLLER, at=9),
            line("SHA256:fleet", False, None, None, at=10),
        )
    )
    taken = ("SHA256:again", "SHA256:named")
    found = machines.by_record(listed, FLEET, CONTROLLER, {"SHA256:fleet"})  # type: ignore[arg-type]
    assert found == (taken, ("authorized_keys:7",)), found
    assert machines.by_record(listed, "", CONTROLLER) == ((), ())  # type: ignore[arg-type]


def test_the_release_s_item_says_the_hold_by_its_state() -> None:
    """Review 710's L3: a retire under way names its holder and what it starts; a re-key owed names the computer, its
    rekey and its give-up, the retire's own jobs refused, and a rebuilt controller's give-up; never only "until the
    store is re-keyed"; one owed by a computer since revoked says so, that another computer re-keys it (review 717's
    L3) and that the lift then lifts its hold (723's L4). api.HELD names the lift (review 681's M3)."""
    under_way, owed, unheld, revoked = (
        attention.stored(False, [], released=each)[0].line["text"]
        for each in (
            ("laptop1", "laptop1", None, False),
            ("laptop1", None, "laptop1", False),
            ("laptop1", None, None, False),
            ("laptop1", "laptop1", "laptop1", True),
        )
    )
    assert "laptop1, which held it for the re-key the release owes, was revoked" in revoked, revoked
    assert "until another computer of the fleet runs aw control rekey" in revoked and "give-up" not in revoked
    assert "and then aw control --lift laptop1 lifts the hold" in " ".join(revoked.split()), revoked
    assert "laptop1's retire, which is under way" in under_way and "control --retire --give-up" in under_way
    assert "control rekey" in owed and "rebuilt from an export" in owed
    assert "retire's own jobs among those refused" in owed
    assert "no computer holds it now" in unheld
    for said in (under_way, owed, unheld):
        assert not said.endswith("until the store is re-keyed at a person's approval"), said
    assert "control --lift" in api.ERRORS[api.HELD].message and "control rekey" in api.ERRORS[api.REKEYING].message


def test_lift_asks_retire_lift_at_a_person_s_approval_and_says_what_it_lifted(tmp_path) -> None:
    """--lift names the holder to retire.lift, asked with a request_id at its approval; a name of no device's form is
    refused by the words' table (device_name, review 717's M4), before anything is asked."""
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
    from test_aw_cli_parse import _refused

    for bad in ("Laptop2", "laptop-2", "a" * 41):
        sentence = " ".join(_refused(["control", "--lift", bad]).split())
        assert "--lift" in sentence and "a device's name: 1 to 40 lower-case letters" in sentence, sentence


@pytest.mark.anyio
async def test_the_page_shows_the_hold_and_its_lift(tmp_path: Path) -> None:
    """Review 681's M3: the Controller screen names the computer holding the controller for its retire, with Lift
    (retire.lift, the holder hidden in its form) and the command's line; none where nothing holds it, nor while a re-key
    is owed or once the controller is told it is retired (review 717's L4). The re-key's item reads its computer as
    revoked once it is (L3). Review 723's L4: a revoked holder's re-key, run at another computer, leaves Lift on the
    page for that holder and the item naming it, a lift the service then takes, though not before the re-key."""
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
        shown = []
        for name, value in ((jobs.REKEY, "laptop2"), (jobs.RETIRED, "laptop2")):

            def setting(connection: sqlite3.Connection, name: str = name, value: str = value) -> None:
                connection.execute("DELETE FROM settings WHERE name IN (?, ?)", (jobs.REKEY, jobs.RETIRED))
                connection.execute(
                    "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, ?)", (name, value, NOW)
                )

            await page.store.write(setting)
            shown.append(" ".join((await page.get("/control")).text.split()))
        device = await page.store.read(lambda connection: connection.execute("SELECT name FROM devices").fetchone()[0])

        def owed(connection: sqlite3.Connection) -> None:
            connection.execute("DELETE FROM settings WHERE name = ?", (jobs.RETIRED,))
            connection.execute(
                "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, ?)", (jobs.REKEY, device, NOW)
            )

        def revoked(connection: sqlite3.Connection) -> None:
            connection.execute("UPDATE devices SET revoked_at = ? WHERE name = ?", (NOW, device))

        await page.store.write(owed)
        before = await page.store.read(attention._holds)
        await page.store.write(revoked)
        after = await page.store.read(attention._holds)

        def handed(connection: sqlite3.Connection) -> None:
            connection.execute("DELETE FROM settings WHERE name IN (?, ?)", (jobs.HOLD, jobs.REKEY))
            jobs.released(connection, device, NOW, "before")
            connection.execute(
                "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, ?)", (jobs.HOLD, device, NOW)
            )
            retiring.revoked_hold(connection, device, NOW, None, "revoked")

        await page.store.write(handed)
        rekeyed = " ".join((await page.get("/control")).text.split())
        item = attention.stored(False, [], released=await page.store.read(attention._holds))[0].line["text"]
        with pytest.raises(api.Refused):
            await page.store.write(functools.partial(retiring._lifted, device, holder.Owed("before", False), NOW))
        lifted = await page.store.write(functools.partial(retiring._lifted, device, holder.Owed("after", False), NOW))
        left = await page.store.read(attention._holds)
    assert 'data-method="retire.lift"' not in unheld and 'id="hold"' not in unheld
    assert 'data-method="retire.lift"><input type="hidden" name="holder" value="laptop2">' in held
    assert "aw control --lift laptop2" in held and "The controller is held for the retire of laptop2" in held
    for drawn in shown:
        assert 'data-method="retire.lift"' not in drawn and 'id="hold"' not in drawn
    assert before[1:] == ("laptop2", device, False) and after[1:] == ("laptop2", device, True), (before, after)
    assert f'data-method="retire.lift"><input type="hidden" name="holder" value="{device}">' in rekeyed
    assert f"aw control --lift {device} lifts the hold" in " ".join(item.split()), item
    assert lifted == device and left == (None, None, None, False), left


LISTING = "m:\n  address: 192.0.2.10\n  user: dev\n"


def _adopted(monkeypatch, where: Path, fleet: str) -> dict[str, Any]:
    """Machine m listed in where's machines.yml, its marker naming fleet and CONTROLLER, reached as its stand-in: the
    product line and the read job's lines of CONTROLLER and of SECOND, retired before it (review 718's M1)."""
    import contextlib

    from test_control_retire_machines import Box

    from claude_vm.control import retire_machines

    (paths.fleet_dir(where) / "machines.yml").write_text(LISTING)
    data = marker.render("m", datetime.date(2026, 11, 19), fleet, controller=CONTROLLER)
    product = f"{FLEET_KEY} agent-warehouse:fleet={fleet}:controller={CONTROLLER}"
    reads = [
        f'restrict,command="aw-read" {_line(seed)} agent-warehouse:fleet={fleet}:controller={controller}'
        for seed, controller in ((160, CONTROLLER), (176, SECOND))
    ]
    boxes = {"m": Box("m", [PERSON, product, *reads], data)}

    @contextlib.asynccontextmanager
    async def reached(_ctx, _home, names, _environ, _key, _joined=""):
        yield [boxes[name] for name in names]

    monkeypatch.setattr(retire_machines, "reached", reached)
    return boxes


@pytest.mark.parametrize("adopted", [False, True], ids=["VMs alone", "an adopted machine"])
def test_a_retire_runs_over_a_whole_fleet_at_the_fake_proxmox_with_the_controller_alone_stood_in(
    home, tmp_path: Path, pki, worker_fleet, engine_guard, monkeypatch, adopted: bool
) -> None:
    """Review 717's M5: control --retire over its own parties (_made) but the controller (Bridged, stood in), at a
    whole fleet whose pool at the fake Proxmox holds no VM: the host read, its administrator signed in and the pool
    listed (Here.planned), the hand-back imported, the host opened and listed again, the pool's mark rewritten to none,
    the token made again, the client folder taken: exit 0. With a machine machines.yml lists (card L25e, its acts stood
    in): named before the yes, on the one list, finished at step 8, the read lines of the record's controllers out."""
    from fleet_fixture import mark_pool, whole_fleet
    from harness import ENGINE_POOL, ENGINE_USER, REPO, _pve, fake_fleet
    from test_control_machines import ADMIN, PASSWORD
    from test_control_retire_admin import HANDED, Handing, _saves_key, handed_back

    from claude_vm.control import retire_hosts
    from claude_vm.engine import init_api
    from claude_vm.fleet import mark
    from claude_vm.pve import access, outside, pin
    from claude_vm.secret import Secret

    directory = tmp_path / "fake"
    directory.mkdir()
    for base in fake_fleet(directory, engine=True, certificate=(pki["cert"], pki["key"])):
        _pve(base, "PUT", "fake/administrator", userid=ADMIN, password=PASSWORD)
        made = whole_fleet(home, base, directory, pki, template=worker_fleet)
        where = paths.home(REPO)
        earlier = (records.Controller(SECOND, " ".join(_line(12).split()[:2]), records.RETIRED),) if adopted else ()
        named = (*earlier, *_controlled().controllers)
        records.write(where, dataclasses.replace(_controlled(), fleet=made.fleet, controllers=named))
        mark_pool(base, made.fleet, controller=CONTROLLER)
        settings = paths.fleet_dir(where) / "settings.yml"
        kept = settings.read_text() if settings.exists() else ""
        assert "vm_ssh_public_keys" not in kept
        settings.write_text(f"{kept}vm_ssh_public_keys: [{_line(9, 'me@desk')!r}]\n")
        boxes = _adopted(monkeypatch, where, made.fleet) if adopted else {}
        handed = handed_back(tmp_path / "handed.age", _saves_key(where), {}, token=made.secret)
        if adopted:
            # The controller holds this machines.yml already, so the retire sends none (review 746's M2).
            bootstrap._listed_taken(state.folder(where), hashlib.sha256(LISTING.encode()).hexdigest())
        world = World(where, vms={}, sshkeys={}, digest=HANDED[handed])
        logins: list[str] = []

        async def sign_in(place: Any, base: str = base, logins: list[str] = logins) -> init_api.Login:
            logins.append(place.host)
            admin = access.login(base, pin.kept(pki["ca"]), ADMIN, Secret(PASSWORD), None)
            return init_api.Login(admin, ADMIN, None)

        async def answer(_ctx, _question: str, *_: object, made: Any = made, **__: object) -> str:
            return made.fleet

        monkeypatch.setattr(retire_hosts, "signing_in", lambda _ctx: sign_in)
        monkeypatch.setattr(retire_run, "_held", lambda *_, world=world, handed=handed: Handing(world, handed))
        monkeypatch.setattr(ask, "terminal", lambda: 0)
        monkeypatch.setattr(ask, "ask", answer)
        said = _reports(monkeypatch)
        status = retire_run.control(None, where, {"retire": True}, dict(os.environ))
        _ended()
        with access.login(base, pin.kept(pki["ca"]), ADMIN, Secret(PASSWORD), None) as reading:
            comment = reading.pool(ENGINE_POOL).comment
    text = "\n".join(said)
    assert status == EXITS["done"], text
    assert any(retire_run.NONE_LISTED in each for each in said) and logins[0] == made.host, said
    assert world.calls == ["export", "hold", "synced", "told"], world.calls
    assert f"{ENGINE_USER}!{outside.AUDIT} gone already" in text and retire.DONE.format(controller=CONTROLLER) in text
    found = records.read(where)
    assert found is not None and found.controller == records.NONE and found.retiring is None
    assert mark.parse(comment) == mark.Mark(made.fleet, mark.NONE), comment
    assert not state.folder(where).exists()
    for box in boxes.values():
        assert retire_run.MACHINES in text and f"{box.name}: taken back from the controller" in text, text
        assert marker.parse(box.data) == marker.Fields(made.fleet, marker.NONE) and box.lines == [PERSON], box.lines


# ---------------------------------------------------------------- a fleet of machines alone (card L95) ----

AT, NODE = "192.0.2.9", "nRetireNode1CNTRL"


def _alone(monkeypatch) -> tuple[World, dict[str, Any], list[tuple[object, ...]], list[object]]:
    """A fleet of machines alone (no host's folder) whose record names CONTROLLER, on control --on's machine ctl: the
    client folder with the bootstrap's record of the machine and its tailnet node, the vault and its key; machines m
    and n (n with aw-auto and a session of the retired key) at retire_machines' seam; the controller (Ctl), the
    hand-back's import and Tailscale's API stood in: the world, the boxes, the devices deleted with the host the API
    was read from, and the vault's key each reach of the machines was given."""
    import contextlib
    import json

    from harness import REPO
    from test_control_retire_machines import KEY, _box, _boxes

    from claude_vm.control import bootstrap, retire_machines
    from claude_vm.control.client import handback
    from claude_vm.engine import release
    from claude_vm.fleet import sealed, vaultkey

    where = paths.home(REPO, os.environ)
    records.write(where, _controlled())
    paths.fleet_dir(where).mkdir(parents=True, exist_ok=True)
    (paths.fleet_dir(where) / "settings.yml").write_text(f"vm_ssh_public_keys: [{_line(9, 'me@desk')!r}]\n")
    sealed.create(where, vaultkey.make_key(paths.key_file(where)))
    folder = _client(where)
    bootstrap._record(folder, bootstrap.Plan("", "", 0, "", "", "", "ctl", f"{AT}/32", "", "", False), 0)
    kept = json.loads((folder / bootstrap.RECORD).read_text())
    tailnet = {"node": NODE, "name": "ctl.example.ts.net"}
    (folder / bootstrap.RECORD).write_text(json.dumps({**kept, bootstrap.TAILNET: tailnet}))
    world = World(where, vms={}, sshkeys={})
    boxes = _boxes(_box("m"), _box("n", auto=[PERSON, PRODUCT], sessions={KEY.fingerprint}))
    deleted: list[tuple[object, ...]] = []
    keyed: list[object] = []

    @contextlib.asynccontextmanager
    async def reached(_ctx, _home, names, _environ, key, _joined=""):
        keyed.append(key)
        yield [boxes[name] for name in names]

    def imported(_home, _controller, export: Path, _environ) -> retire.Imported:
        world.step("import")
        return retire.Imported(f"Imported {export.name}.", world.digest)

    def device(api: Any, node: object, name: str, _siblings, kind: str) -> tuple[str, bool]:
        deleted.append((api.host, node, name, kind))
        world.step("device")
        return "deleted from your tailnet", False

    monkeypatch.setattr(retire_machines, "reached", reached)
    monkeypatch.setattr(retire_machines, "listed_names", lambda _home: tuple(boxes))
    monkeypatch.setattr(retire_run, "_held", lambda *_: Ctl(world))
    monkeypatch.setattr(handback, "imported", imported)
    monkeypatch.setattr(release, "api_of", lambda host: SimpleNamespace(host=host.name))
    monkeypatch.setattr(release, "device", device)
    return world, boxes, deleted, keyed


def _on_machine(told: str) -> str:
    """ON_MACHINE as step 10 says it of _alone's controller ctl, told as told says."""
    from claude_vm.control import names, retire_hosts

    filled = {"accounts": ", ".join(names.ACCOUNTS), "store": names.KEYS_STATE, "bootstrap": names.BOOTSTRAP}
    return retire_hosts.ON_MACHINE.format(name="ctl", address=AT, told=told, **filled)


def _ends_alone(
    world: World, boxes: dict[str, Any], deleted: list[tuple[object, ...]], said: str, told: str = ""
) -> None:
    """The fleet of machines alone retired whole: no list, both markers none, no line of the retired key and n's session
    ended, the controller's machine named with what is left there (as on.py's plan names it: review 740's L4), told
    unless on the person's word, and its device deleted as a controller's through the API of the fleet opened with no
    Proxmox host, this computer standalone."""
    from claude_vm.control import names, retire_hosts

    assert records.read(world.home) == _retiring(), said
    assert all(marker.parse(box.data) == marker.Fields(FLEET, marker.NONE) for box in boxes.values())
    assert not any(box.holding() for box in boxes.values()) and boxes["n"].sessions == set()
    assert _on_machine(told or retire_hosts.ON_TOLD) in said, said
    assert "The controller's tailnet device ctl.example.ts.net: deleted from your tailnet" in said, said
    for made in ("packages", "Tailscale's and GitHub CLI's apt sources", "sshd's settings", names.BOOTSTRAP):
        assert made in _on_machine(retire_hosts.ON_TOLD), made
    assert deleted[-1] == ("machines", NODE, "ctl", "controller") and not state.folder(world.home).exists()
    assert retire_run.UNMARKED_ALONE.format(controller=CONTROLLER) in said and retire_run.TOKENS_ALONE in said, said
    assert retire.DONE.format(controller=CONTROLLER) in said and "The control VM" not in said, said
    assert "names no control VM" not in said and "to retire the control VM" not in said, said


def test_a_fleet_of_machines_alone_says_its_plan_and_retires_its_controller_where_no_proxmox_host_is(
    monkeypatch,
) -> None:
    """Card L95 (review 729's M3): with no host's folder, control --retire is no longer refused at bootstrap.places.
    The plan says the fleet's words (no pool's mark, host's token or control VM to delete; the machines named before the
    yes); an answer not the fleet's ID declines, nothing asked of a machine. A tell refused is said as owed, the
    person's word asked and not given, which stops the run before the controller's end and this computer's
    standalone (exit 2); the retire again tells it and finishes: the machines' lines out and read back, the controller's
    machine said with what is left there, its tailnet device deleted. A name no host and no machines.yml holds leaves
    the list as nothing read on it (review 740's L2), where the fleet has no host to ask."""
    from claude_vm.control import retire_machines

    world, boxes, deleted, keyed = _alone(monkeypatch)
    asked = _parties(monkeypatch, world, Over(world), ["7c9e", FLEET, "nope", FLEET])
    monkeypatch.setattr(retire_run, "PARTS", retire_run._made)
    said = _reports(monkeypatch)
    refusing = Ctl.told

    async def untold(_self: Ctl) -> str:
        raise retire.Refused("error: the bridge did not answer")

    assert retire_run.control(None, world.home, {"retire": True}, dict(os.environ)) == EXITS["refused"]
    _ended()
    plan = said[0]
    assert "of machines alone" in plan and "Deleted: the controller's tailnet device alone." in plan, plan
    assert "token made again" not in plan and "control VM" not in plan and said[1].startswith(retire_run.MACHINES)
    assert world.calls == [] and all(box.acts == [] for box in boxes.values()), world.calls
    monkeypatch.setattr(Ctl, "told", untold)
    assert retire_run.control(None, world.home, {"retire": True}, dict(os.environ)) == EXITS["failed"]
    _ended()
    out = "\n".join(said)
    untold = {"controller": CONTROLLER, "why": "the bridge did not answer", "retire": retire.RETIRE}
    assert printer.said(retire.UNTOLD_OWED, untold) in out and printer.said(retire.UNTOLD_KEPT, untold) in out, out
    assert asked[2] == retire.UNTOLD_ASKED.format(controller=CONTROLLER) and "removed next" not in out, asked
    assert deleted == [] and state.folder(world.home).exists() and records.read(world.home) == _retiring(), out
    monkeypatch.setattr(Ctl, "told", refusing)
    start = len(said)
    assert retire_run.control(None, world.home, {"retire": True}, dict(os.environ)) == EXITS["done"]
    _ended()
    out = "\n".join(said)
    closing = said[start]
    assert closing.startswith("The retire of the controller") and "its tailnet device is still to be deleted" in closing
    _ends_alone(world, boxes, deleted, out)
    assert len(asked) == 4 and world.calls.count("told") == 1, world.calls
    assert keyed[0] is None and isinstance(keyed[-1], Secret), keyed
    plan = retire.Plan(FLEET, CONTROLLER, FLEET_KEY, (), retire.LISTED)
    here = retire_run.Here(SimpleNamespace(), world.home, plan, (), None, {})  # type: ignore[arg-type]
    gone: list[str] = []
    found = asyncio.run(here.unkeyed(["old"], (), gone.append))
    assert found == (retire_machines.GONE.format(name="old"),) and gone == ["old"], found


STOPS_ALONE = ("export", "hold", "record", "m remove", "n end", "told", "device", "standalone")


@pytest.mark.parametrize("stop", STOPS_ALONE)
def test_a_fleet_of_machines_alone_s_retire_stopped_anywhere_leaves_no_machine_off_the_list_and_runs_again(
    monkeypatch, stop
) -> None:
    """Card L95: the retire of a fleet with no Proxmox host stopped at each point (before the hand-back and at the
    hold, the record naming the controller still and no machine touched; after the record, inside step 8 on m and on
    n, after the tell, at the device's deletion, before standalone) leaves no machine open to the retired controller
    off the record's list, and the retire again finishes it whole."""
    from test_control_retire_machines import Killed as Stopped
    from test_control_retire_machines import _open

    from claude_vm.control.client import handback

    world, boxes, deleted, _keyed = _alone(monkeypatch)
    written, forgets = retire._recorded, handback.standalone
    if stop == "record":

        def killed(home, plan) -> records.FleetRecord:
            written(home, plan)
            raise Killed("record")

        monkeypatch.setattr(retire, "_recorded", killed)
    elif stop == "standalone":

        def forgot(home) -> str:
            raise Killed("standalone")

        monkeypatch.setattr(handback, "standalone", forgot)
    elif " " in stop:
        name, act = stop.split()
        boxes[name].stop = act
    else:
        world.stop = stop
    said: list[str] = []

    def again() -> int:
        plan = retire.planned(world.home, tuple, environ=dict(os.environ))
        ctx = SimpleNamespace(stopping=threading.Event(), job=None)
        return asyncio.run(retire_run._retired(ctx, world.home, plan, dict(os.environ), said.append))

    monkeypatch.setattr(ask, "ask", lambda *_, **__: asyncio.sleep(0, FLEET))
    with pytest.raises((Killed, Stopped)):
        again()
    if stop in ("export", "hold"):
        assert records.read(world.home) == _controlled() and all(box.acts == [] for box in boxes.values()), stop
    else:
        assert _open(world, boxes) == [], (stop, records.read(world.home))
    world.stop = ""
    monkeypatch.setattr(retire, "_recorded", written)
    monkeypatch.setattr(handback, "standalone", forgets)
    assert again() == EXITS["done"], said
    _ends_alone(world, boxes, deleted, "\n".join(said))
    assert all(box.acts.count("swap") == 1 for box in boxes.values()), [box.acts for box in boxes.values()]


def test_a_controller_never_told_is_given_up_on_the_person_s_word_its_id_typed_and_run_again_asks_no_more(
    monkeypatch,
) -> None:
    """Review 740's M1: a tell that can never succeed (here every one refused) no longer stops each run at 2. The run
    asks for the controller's ID typed as the person's word that it is gone or stopped for good: anything else ends it
    at 2, the client folder kept; typed, it is kept in retire.json and the run goes on, and a run again stopped at the
    device's deletion neither tells nor asks again, and finishes with ON_MACHINE saying it was not told."""
    from claude_vm.control import retire_hosts

    world, boxes, deleted, _keyed = _alone(monkeypatch)
    tells: list[str] = []

    async def untold(_self: Ctl) -> str:
        tells.append("told")
        raise retire.Refused("error: the controller's machine does not answer")

    monkeypatch.setattr(Ctl, "told", untold)
    typed: list[str] = [FLEET, "nope"]
    said: list[str] = []

    async def answer(_ctx, _question: str, _default: str, *_: object, **__: object) -> str:
        return typed.pop(0)

    def again() -> int:
        plan = retire.planned(world.home, tuple, environ=dict(os.environ))
        ctx = SimpleNamespace(stopping=threading.Event(), job=None)
        return asyncio.run(retire_run._retired(ctx, world.home, plan, dict(os.environ), said.append))

    monkeypatch.setattr(ask, "ask", answer)
    assert again() == EXITS["failed"] and typed == [] and deleted == [] and state.folder(world.home).exists(), said
    kept = printer.said(retire.UNTOLD_KEPT, {"controller": CONTROLLER, "retire": retire.RETIRE})
    assert not retire.untold(world.home) and said[-1] == kept, said
    typed.extend([FLEET, CONTROLLER])
    world.stop = "device"
    with pytest.raises(Killed):
        again()
    assert retire.untold(world.home) and retire.UNTOLD_TAKEN.format(controller=CONTROLLER) in said, said
    world.stop = ""
    typed.append(FLEET)
    assert again() == EXITS["done"] and typed == [] and tells == ["told", "told"], (said, tells)
    _ends_alone(world, boxes, deleted, "\n".join(said), retire_hosts.ON_UNTOLD)


def test_the_controller_s_end_follows_where_bootstrap_json_keeps_it_in_a_fleet_with_or_without_a_host(
    tmp_path, monkeypatch
) -> None:
    """Review 740's H1 and L3: removes and ON_MACHINE follow bootstrap.json's empty host, never the fleet's folders.
    A fleet with a Proxmox host whose controller control --on put on a machine: its plan says nothing of that machine
    is deleted, a failed tell is owed and the person's word asked, never UNTOLD_REMOVED; its administrator says
    ON_MACHINE there, as the reviewer's P2 found it did not. A control VM's record keeps removes true (UNTOLD_REMOVED,
    no word asked), and so does none kept (review 742's F2); one not read stops nothing before step 10 (its L3). The
    word is asked only once no VM is left on the list (its L1). For a fleet alone, Alone says UNRECORDED_ALONE where
    nothing is kept and HOSTLESS_VM for a VM's record; the plan's later stages are said in the fleet's words."""
    import json

    from claude_vm.control import bootstrap, retire_hosts

    world = World(_home(tmp_path, _controlled()))
    folder = _client(world.home)
    on = bootstrap.Plan("", "", 0, "", "", "", "ctl", f"{AT}/32", "", "", False)
    bootstrap._record(folder, on, 0)
    over = Planned(world)
    over.unreached = {"b"}
    typed = [FLEET]
    asked = _parties(monkeypatch, world, over, typed)
    said = _reports(monkeypatch)

    async def unanswered(_self: Ctl) -> str:
        raise retire.Refused("error: the controller did not answer")

    monkeypatch.setattr(Ctl, "told", unanswered)
    assert retire_run.control(None, world.home, {"retire": True}, dict(os.environ)) == EXITS["failed"], said
    _ended()
    owed = {"controller": CONTROLLER, "why": "the controller did not answer", "retire": retire.RETIRE}
    assert printer.said(retire.UNTOLD_OWED, owed) in said and len(asked) == 1 and typed == [], (said, asked)
    over.unreached = set()
    typed.extend([FLEET, CONTROLLER])
    assert retire_run.control(None, world.home, {"retire": True}, dict(os.environ)) == EXITS["done"], said
    _ended()
    out = "\n".join(said)
    assert said[0].endswith(retire_run.ON_PLAN.format(controller=CONTROLLER)) and "removed next" not in out, said[0]
    assert asked[2] == retire.UNTOLD_ASKED.format(controller=CONTROLLER), asked
    assert retire.UNTOLD_TAKEN.format(controller=CONTROLLER) in out and world.calls[-1] == "standalone", out
    (tmp_path / "hosted").mkdir()
    hosted = World(_home(tmp_path / "hosted", _controlled()))
    bootstrap._record(_client(hosted.home), dataclasses.replace(on, host="pve"), 9001)
    asked = _parties(monkeypatch, hosted, Planned(hosted), [FLEET])
    said.clear()
    assert retire_run.control(None, hosted.home, {"retire": True}, dict(os.environ)) == EXITS["done"], said
    _ended()
    untold = {"controller": CONTROLLER, "why": "the controller did not answer"}
    assert retire.UNTOLD_REMOVED.format(**untold) in said and len(asked) == 1, said
    assert not any(retire_run.ON_PLAN.format(controller=CONTROLLER) in each for each in said), said
    for name, record in (("unkept", None), ("damaged", "{")):
        (tmp_path / name).mkdir()
        other = World(_home(tmp_path / name, _controlled()))
        kept_in = _client(other.home)
        if record is not None:
            (kept_in / bootstrap.RECORD).write_text(record)
        asked = _parties(monkeypatch, other, Planned(other), [FLEET])
        said.clear()
        assert retire_run.control(None, other.home, {"retire": True}, dict(os.environ)) == EXITS["done"], (name, said)
        _ended()
        assert retire.UNTOLD_REMOVED.format(**untold) in said and len(asked) == 1, (name, said)
        assert f"The control VM {CONTROLLER}" not in "\n".join(said), said

    alone, _boxes, deleted, _keyed = _alone(monkeypatch)
    kept_folder = state.folder(alone.home)
    record = kept_folder / bootstrap.RECORD
    host = SimpleNamespace(host="machines")
    pve = [SimpleNamespace(host="pve")]
    admin = retire_hosts.Admin(alone.home, pve, None, lambda: None, lambda: host)  # type: ignore[arg-type]
    told = asyncio.run(admin.removed())
    assert told.startswith(_on_machine(retire_hosts.ON_TOLD)) and "(VMID 0)" not in told, told
    retire._keep(alone.home, CONTROLLER, **{retire.WORD: True})
    assert asyncio.run(admin.removed()).startswith(_on_machine(retire_hosts.ON_UNTOLD))
    assert deleted == [("machines", NODE, "ctl", "controller")] * 2, deleted
    kept = json.loads(record.read_text())
    record.write_text(json.dumps({**kept, "host": "pve", "vmid": 9001}))
    vm = asyncio.run(retire_run.Alone(alone.home, lambda: host).removed())
    filled = {"name": "ctl", "vmid": 9001, "host": "pve"}
    assert vm.startswith(retire_hosts.HOSTLESS_VM.format(**filled)) and "The control VM's tailnet device" in vm, vm
    assert deleted[-1] == ("machines", NODE, "ctl", "control VM"), deleted
    record.unlink()
    unkept = asyncio.run(retire_run.Alone(alone.home, lambda: host).removed())
    assert unkept == retire_run.UNRECORDED_ALONE.format(record=record) and len(deleted) == 3, unkept
    filled = {"fleet": FLEET, "controller": CONTROLLER, "vms": "m"}
    stages = ((retire.LISTED, retire_run.PLAN_LISTED_ALONE), (retire.CLOSING, retire_run.PLAN_CLOSING_ALONE))
    for stage, words in stages:
        plan = retire.Plan(FLEET, CONTROLLER, FLEET_KEY, ("m",), stage)
        assert retire_run._planned(plan, alone=True) == printer.said(words, filled), stage


def test_a_fleet_of_machines_alone_retired_from_a_folder_with_no_bootstrap_json_owes_its_tell_until_the_word(
    monkeypatch,
) -> None:
    """Review 742's M1 (its probe P3): a fleet of machines alone whose client folder keeps no bootstrap.json (a computer
    that joined the controller) owes a failed tell as any fleet alone does, never "removed next": a word not given ends
    the run at 2, the folder kept; the ID typed, the retire goes on and says no record of the machine is kept."""
    from claude_vm.control import bootstrap

    world, _boxes, deleted, _keyed = _alone(monkeypatch)
    (state.folder(world.home) / bootstrap.RECORD).unlink()
    typed = [FLEET, "nope"]
    asked = _parties(monkeypatch, world, Over(world), typed)
    monkeypatch.setattr(retire_run, "PARTS", retire_run._made)
    said = _reports(monkeypatch)

    async def untold(_self: Ctl) -> str:
        raise retire.Refused("error: the bridge did not answer")

    monkeypatch.setattr(Ctl, "told", untold)
    assert retire_run.control(None, world.home, {"retire": True}, dict(os.environ)) == EXITS["failed"], said
    _ended()
    out = "\n".join(said)
    assert "removed next" not in out and asked[-1] == retire.UNTOLD_ASKED.format(controller=CONTROLLER), out
    assert state.folder(world.home).exists() and deleted == [], out
    typed.extend([FLEET, CONTROLLER])
    assert retire_run.control(None, world.home, {"retire": True}, dict(os.environ)) == EXITS["done"], said
    _ended()
    record = state.folder(world.home) / bootstrap.RECORD
    out = "\n".join(said)
    assert retire_run.UNRECORDED_ALONE.format(record=record) in out and not state.folder(world.home).exists(), out
    assert retire.UNTOLD_TAKEN.format(controller=CONTROLLER) in out and deleted == [], out


@pytest.mark.parametrize("on", [False, True], ids=["a control VM", "an --on controller"])
def test_a_hosted_retire_stopped_once_its_list_is_empty_opens_the_hosts_at_step_10_on_the_run_again(
    home, tmp_path: Path, pki, worker_fleet, engine_guard, monkeypatch, on: bool
) -> None:
    """Review 742's H1, over M5's whole fleet at the fake Proxmox with the real parties: a run begun with the list empty
    (CLOSING) opens no host before step 10, whose tailnet API then opens them (Here.first). A control VM's record on a
    host no longer the fleet's, the tokens refused once; an --on controller's, the tell refused and the word declined
    once: each run again finishes, its device deleted by its node's ID."""
    import json

    from fleet_fixture import mark_pool, whole_fleet
    from harness import REPO, _pve, fake_fleet
    from test_control_machines import ADMIN, PASSWORD
    from test_control_retire_admin import HANDED, Handing, _saves_key, handed_back

    from claude_vm.control import bootstrap, retire_hosts
    from claude_vm.engine import init_api, release
    from claude_vm.pve import access, pin

    directory = tmp_path / "fake"
    directory.mkdir()
    statuses: list[int] = []
    deleted: list[tuple[object, ...]] = []
    for base in fake_fleet(directory, engine=True, certificate=(pki["cert"], pki["key"])):
        _pve(base, "PUT", "fake/administrator", userid=ADMIN, password=PASSWORD)
        made = whole_fleet(home, base, directory, pki, template=worker_fleet)
        where = paths.home(REPO)
        records.write(where, dataclasses.replace(_controlled(), fleet=made.fleet))
        mark_pool(base, made.fleet, controller=CONTROLLER)
        settings = paths.fleet_dir(where) / "settings.yml"
        kept = settings.read_text() if settings.exists() else ""
        settings.write_text(f"{kept}vm_ssh_public_keys: [{_line(9, 'me@desk')!r}]\n")
        handed = handed_back(tmp_path / "handed.age", _saves_key(where), {}, token=made.secret)
        world = World(where, vms={}, sshkeys={}, digest=HANDED[handed])
        folder = state.folder(where)
        plan = bootstrap.Plan("" if on else "gone", "", 0, "", "", "", "ctl", f"{AT}/32", "", "", False)
        bootstrap._record(folder, plan, 0 if on else 9001)
        record = json.loads((folder / bootstrap.RECORD).read_text())
        tailnet = {"node": NODE, "name": "ctl.example.ts.net"}
        (folder / bootstrap.RECORD).write_text(json.dumps({**record, bootstrap.TAILNET: tailnet}))

        async def sign_in(_place: Any, base: str = base) -> init_api.Login:
            admin = access.login(base, pin.kept(pki["ca"]), ADMIN, Secret(PASSWORD), None)
            return init_api.Login(admin, ADMIN, None)

        typed = [made.fleet, "nope", made.fleet, CONTROLLER] if on else [made.fleet, made.fleet]

        async def answer(_ctx, _question: str, *_: object, typed: list[str] = typed, **__: object) -> str:
            return typed.pop(0)

        def device(_api: Any, node: object, _name: str, _siblings: object, kind: str) -> tuple[str, bool]:
            deleted.append((node, kind))
            return "deleted from your tailnet", False

        tokens, refusals = retire_hosts.Admin.tokens, [] if on else ["once"]

        async def refused_once(self: retire_hosts.Admin, refusals: list[str] = refusals, tokens: Any = tokens) -> str:
            if refusals:
                refusals.pop()
                raise retire.Refused("error: the host's token was not made again (stood in)")
            return await tokens(self)

        async def untold(_self: Ctl) -> str:
            raise retire.Refused("error: the controller did not answer")

        monkeypatch.setattr(retire_hosts, "signing_in", lambda _ctx: sign_in)
        monkeypatch.setattr(retire_hosts.Admin, "tokens", refused_once)
        monkeypatch.setattr(retire_run, "_held", lambda *_, world=world, handed=handed: Handing(world, handed))
        monkeypatch.setattr(release, "device", device)
        monkeypatch.setattr(ask, "terminal", lambda: 0)
        monkeypatch.setattr(ask, "ask", answer)
        if on:
            monkeypatch.setattr(Ctl, "told", untold)
        said = _reports(monkeypatch)
        for _ in range(2):
            statuses.append(retire_run.control(None, where, {"retire": True}, dict(os.environ)))
            _ended()
    text = "\n".join(said)
    assert statuses == [EXITS["failed"], EXITS["done"]] and typed == [], (statuses, text)
    assert deleted == [(NODE, "controller" if on else "control VM")] and not state.folder(where).exists(), text
    assert "are opened after the hand-back's import alone" not in text, text
    if on:
        assert retire_hosts.ON_UNTOLD in text and retire.UNTOLD_TAKEN.format(controller=CONTROLLER) in text, text
    else:
        assert retire_hosts.HOSTLESS_VM.format(name="ctl", vmid=9001, host="gone") in text, text


@pytest.mark.parametrize("taking", [False, True], ids=["the retire", "the take-over"])
def test_here_first_opens_the_fleet_s_hosts_where_no_step_of_the_run_opened_them(tmp_path, monkeypatch, taking) -> None:
    """Review 742's H1: Here.first, the tailnet API's host at step 10 (the retire's _made, the take-over's identical
    api), opens every host where none is open yet, once, and is refused where the fleet has none."""
    import contextlib

    from claude_vm.control import take_over
    from claude_vm.engine import fleet

    opened: list[str] = []

    def open_for_run(_home, reached, *_: object, **__: object) -> contextlib.AbstractContextManager[str]:
        opened.append(reached)
        return contextlib.nullcontext(reached)

    monkeypatch.setattr(fleet, "open_for_run", open_for_run)
    kind = take_over.Here if taking else retire_run.Here
    plan = retire.Plan(FLEET, CONTROLLER, FLEET_KEY, (), retire.CLOSING)
    places = [SimpleNamespace(host=name, reached=name) for name in ("pve", "pve2")]
    here = kind(SimpleNamespace(), _home(tmp_path), plan, places, None, {})  # type: ignore[arg-type]
    assert here.first() == "pve" and here.first() == "pve" and opened == ["pve", "pve2"], opened
    here.close()
    none = kind(SimpleNamespace(), _home(tmp_path), plan, (), None, {})  # type: ignore[arg-type]
    with pytest.raises(retire.Refused):
        none.first()
