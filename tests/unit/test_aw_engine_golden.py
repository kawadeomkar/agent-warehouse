"""The golden image as the new engine builds it: lib/claude_vm/engine/golden.py (card E18;
docs/architecture/engine/4-engine.md §16.4), against the fake Proxmox, the engine's token held to its table of
privileges.

The cases of 2.x's test_golden_play.py carried (gone with card K25): a new VM with none of its key gets one built, the
build VM never left and never carrying the label, the golden holding nothing a clone would take as its own; a second VM
of the key clones it; a VM that exists, or is too small, gets none; a base with a larger disk keeps it; a build of the
key another run has under way leaves the VM on the base, one of another key is left alone, and one a run cut short is
deleted, stopped first where it runs, as no other image is (card E18a); a template step or a write that fails, or a bake
that fails, deletes what the build made and says so, never raising; a node with no room builds none; an image option
holding a secret names the option alone; goldens past the collection age are deleted, never the base or a VM. And the
card's own: a golden and a build VM with no record of this engine's, older than every limit, are left with nothing but
GETs sent for them; the roads of pve/ownership.py a build takes. The bake itself, which reaches the build VM over SSH,
is a stand-in here, as today's claude_vm_golden_image false skips it; tests/unit/test_aw_person_key.py runs it against a
real sshd (card E18b).
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import dataclasses
import json
import os
import threading
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_machine import filed, interfaces, machine, ssh_stand_in, target
from harness import ENGINE_POOL, REPO, _pve, _pve_requests, engine_grant, engine_token, fake_fleet
from pki import proxmox_pki
from test_aw_deploy import Links, _ended
from test_aw_deploy import Run as ChainRun

from claude_vm import proxmox
from claude_vm.engine import configure, create, deploy, fleet, golden
from claude_vm.engine import record as engine_record
from claude_vm.fleet import overrides, paths, registry
from claude_vm.fleet.overrides import Value
from claude_vm.guest import events, image, layer1, system, wiring
from claude_vm.pve import ownership, pin, privileges
from claude_vm.pve import record as block
from claude_vm.pve import template as judging
from claude_vm.pve.client import FILE, Changed, Locked, Proxmox, TaskFailed, TaskTimedOut, Token
from claude_vm.runs import job as jobs
from claude_vm.runs import locks, model, rundir, stages
from claude_vm.secret import Secret
from claude_vm.ssh import connections, runner

EACH_WORKER = {"pki"}
JOB = "2026112812000001"
ANOTHER_JOB = "2026112811590002"
NOW = "2026-11-28T12:00:00Z"
JUST_NOW = "2026-11-28T11:59:00Z"
LONG_AGO = "2026-11-01T00:00:00Z"
DIGEST = "d" * 64
PREFIX = "agent-warehouse-golden-"
BUILD_PREFIX = "agent-warehouse-build-"
THIS_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIF7GoldenTestKeyDoNotUse0000000000000000000 person@computer"


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    return proxmox_pki(tmp_path_factory.mktemp("pki"), key_usage=True)


@dataclasses.dataclass
class Lab:
    """The fake at base, its state in directory, and the host a build is given, its client the engine's token's."""

    base: str
    directory: Path
    host: SimpleNamespace
    sections: list[tuple[str, bool, int, int]] = dataclasses.field(default_factory=list)

    def asked(self) -> list[dict]:
        return [entry for entry in _pve_requests(self.directory) if entry["agent"] == pin.USER_AGENT]

    def writes(self) -> list[tuple[str, str]]:
        return [
            (each["method"], each["path"].removeprefix("/api2/json/"))
            for each in self.asked()
            if each["method"] != "GET"
        ]

    def vms(self) -> dict[int, dict]:
        return {vm["vmid"]: vm for vm in _pve(self.base, "GET", "cluster/resources", type="vm")["data"]}

    def config(self, vmid: int) -> dict:
        return _pve(self.base, "GET", f"nodes/pve/qemu/{vmid}/config")["data"]

    def named(self, *prefixes: str) -> list[dict]:
        return [vm for vm in self.vms().values() if str(vm.get("name", "")).startswith(prefixes)]

    @contextlib.asynccontextmanager
    async def section(self, ctx, name: str, *, shared: bool = False):
        def cloned() -> int:
            return len([path for _, path in self.writes() if path.endswith("/clone")])

        before = cloned()
        yield
        self.sections.append((name, shared, before, cloned()))

    def plant(self, vmid: int, name: str, notes: str | dict = "", *, template: bool = False, **config: str) -> str:
        """A clone of the template at vmid, a member of the pool, its notes notes or the record of notes' fields (its
        UUID put in for "{uuid}"): its SMBIOS UUID."""
        _pve(self.base, "POST", "nodes/pve/qemu/9000/clone", newid=vmid, name=name)
        uuid = self.config(vmid)["smbios1"].removeprefix("uuid=")
        if isinstance(notes, dict):
            notes = block.render("", {field: uuid if value == "{uuid}" else value for field, value in notes.items()})
        _pve(self.base, "PUT", f"nodes/pve/qemu/{vmid}/config", description=notes, **config)
        _pve(self.base, "PUT", "pools", poolid=ENGINE_POOL, vms=str(vmid))
        if template:
            _pve(self.base, "POST", f"nodes/pve/qemu/{vmid}/template")
        return uuid


@pytest.fixture
def where(home) -> paths.Home:
    (home / ".ssh").mkdir(parents=True, exist_ok=True)
    (home / ".ssh" / "id_ed25519.pub").write_text(THIS_KEY + "\n")
    return paths.home(REPO)


@pytest.fixture
def lab(tmp_path, pki, where, monkeypatch):
    """The fake, the template and alpha the pool's members, with what init grants beside the role on the pool; each
    section a build takes kept in the Lab's sections: its name, whether shared, and the clones sent before and after."""
    for base in fake_fleet(tmp_path, engine=True, certificate=(pki["cert"], pki["key"]), enforce=True):
        _pve(base, "PUT", "pools", poolid=ENGINE_POOL, vms="9000,9010")
        _pve(base, "PUT", "fake/agent-ready-after", polls=0)
        engine_grant(base, "/vms", "VM.Audit")
        engine_grant(base, "/storage/local-lvm", ",".join(sorted(privileges.needed("storage"))))
        engine_grant(base, "/sdn/zones/localnetwork/vmbr0", ",".join(sorted(privileges.needed("bridge"))))
        token_id, secret = engine_token(tmp_path)
        values = overrides.resolve(where, None, overrides.run_values((), secrets=()))
        with Proxmox(base, pin.kept(pki["ca"]), Token(token_id, Secret(secret))) as client:
            host = SimpleNamespace(
                name="lab",
                client=client,
                pool=ENGINE_POOL,
                nic="net0",
                user=values["vm_user"].value,
                values=dict(values),
                secrets={},
                tokens={},
                password=None,
                environ={},
                host_flag="",
                keys=(),
                home=SimpleNamespace(handed=None),
            )
            made = Lab(base, tmp_path, host)
            monkeypatch.setattr(locks, "section", made.section)
            yield made


class _Run:
    """What a build reads of its run: its job, its stop and its shield."""

    def __init__(self) -> None:
        self.job = SimpleNamespace(id=JOB)
        self.cancelled = asyncio.Event()
        self.stopping = threading.Event()

    @contextlib.asynccontextmanager
    async def shield(self, reason: str):
        yield


BASE = SimpleNamespace(template_id=9000, node="pve", name="ubuntu-template")


def _set(lab: Lab, **given: object) -> None:
    for name, value in given.items():
        lab.host.values[name] = Value(name, value, "fleet")


def _select(lab: Lab, name: str = "alpha-two", disk: str = "32G") -> golden.Choice:
    return golden.select(lab.host, name, disk, BASE, key_digest=DIGEST, at=NOW)


def _build(lab: Lab, monkeypatch, choice: golden.Choice, bake=None) -> golden.Built:
    baked: list[int] = []

    async def stand_in(ctx, host, route, machine, key):
        baked.append(machine.vmid)
        assert machine.address and key == choice.key
        if bake is not None:
            await bake()

    monkeypatch.setattr(golden, "bake", stand_in)
    want = golden.wanted([choice])
    assert want is not None
    return asyncio.run(golden.build(_Run(), lab.host, None, want, at=lambda: NOW))


def _built(lab: Lab, monkeypatch) -> tuple[golden.Choice, golden.Built]:
    choice = _select(lab)
    return choice, _build(lab, monkeypatch, choice)


def test_a_deploy_s_own_build_vm_takes_its_host_s_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    """Card L81: the chain's golden link builds its image with the host's own keys (fleet.Host.keys: the fleet key's
    line at a controller, none at a computer), so a deploy job's build VM is reached as an image build's is; held in
    the test's own process, golden's build stood in."""
    given: list[tuple[str, ...]] = []

    async def build(ctx: object, host: object, route: object, want: object, **named: object) -> SimpleNamespace:
        keys = named.get("keys", ())
        assert isinstance(keys, tuple)
        given.append(keys)
        return SimpleNamespace(said=["Built."], made=None)

    monkeypatch.setattr(golden, "wanted", lambda choices: object())
    monkeypatch.setattr(golden, "build", build)
    monkeypatch.setattr(golden, "collect", lambda host: SimpleNamespace(said=[]))
    ctx = SimpleNamespace(emit=lambda *args, **named: 0, stopping=threading.Event(), job=None)
    monkeypatch.setattr(deploy.report, "say", lambda *args: None)
    for keys in ((), ("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFleetL81 fleet",)):
        host = SimpleNamespace(keys=keys)
        asyncio.run(deploy._golden(ctx, host, SimpleNamespace(stopped=""), []))  # type: ignore[arg-type]
    assert given == [(), ("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFleetL81 fleet",)]


def test_the_ages_the_build_number_and_what_is_stripped_are_2x_s_and_the_options_the_rows_defaults() -> None:
    # As 2.x's role held them (its vars/main.yml, gone with card K25): a golden used for a week and deleted at two.
    assert golden.BUILD_NUMBER == 1
    assert (golden.MAX_AGE, golden.COLLECT_AGE, golden.FRESH) == (604800, 2 * golden.MAX_AGE, 1800)
    assert golden.STRIPPED == ("ciuser", "cipassword", "sshkeys", "nameserver", "searchdomain", "tags")
    assert {name: registry.plain(registry.row(name).default) for name in golden.OPTIONS} == dict(golden.OPTIONS)
    assert registry.row(golden.SETTING).default is False


def test_a_new_vm_with_none_of_its_key_gets_a_golden_built_and_no_build_vm_is_left(lab, monkeypatch) -> None:
    choice, built = _built(lab, monkeypatch)
    assert choice.wanted and choice.golden is None and choice.base == 9000 and choice.disk == "12G"
    assert built.made is not None and built.name == PREFIX + choice.key[:12], built.said
    made = lab.vms()[built.made]
    assert made["template"] == 1 and made["name"] == built.name
    config = lab.config(built.made)
    assert not {"ciuser", "cipassword", "sshkeys", "tags", "nameserver", "searchdomain"} & set(config)
    fields = block.parse(config["description"])
    uuid = config["smbios1"].removeprefix("uuid=")
    assert fields == {
        "kind": "golden",
        "uuid": uuid,
        "disk": "12G",
        "build": "1",
        "key": choice.key,
        "built": NOW,
        "job": JOB,
    }
    assert config["description"] == block.render("", fields)
    assert proxmox._template_record(config) is None
    assert not lab.named(BUILD_PREFIX)
    assert ("PUT", f"nodes/pve/qemu/{built.made}/resize") in lab.writes()


def test_the_build_vm_never_carries_the_label_and_no_password_reaches_it(lab, monkeypatch) -> None:
    _built(lab, monkeypatch)
    tagged = [call for call in lab.asked() if call["method"] == "PUT" and "tags" in call["params"]]
    assert tagged and all(call["params"]["tags"] == "agent-warehouse-build" for call in tagged), tagged
    assert not [call for call in lab.asked() if "cipassword" in call["params"]]
    clones = [call for call in lab.asked() if call["path"].endswith("/clone")]
    assert [call["params"]["description"] for call in clones] == [ownership.build_notes(JOB)]
    assert [(call["params"]["full"], call["params"]["pool"]) for call in clones] == [("1", ENGINE_POOL)]
    assert block.parse(ownership.build_notes(JOB)) is None
    noted = [block.parse(call["params"].get("description", "")) for call in lab.asked() if call["method"] == "PUT"]
    assert [fields["kind"] for fields in noted if fields] == ["build", "golden"]
    # A rebuild of the base, which holds the host's template section alone, waits for the build VM's clone.
    assert lab.sections == [("template-lab", True, 0, 1)]


def test_a_second_vm_of_the_key_clones_the_golden_and_nothing_is_built(lab, monkeypatch) -> None:
    _, built = _built(lab, monkeypatch)
    again = _select(lab, "beta-two")
    assert again.golden == built.made and again.golden_name == built.name and not again.wanted
    assert golden.wanted([again]) is None


def test_a_vm_that_exists_gets_none(lab) -> None:
    choice = _select(lab, "alpha")
    assert choice.exists and not choice.wanted and choice.golden is None


def test_a_vm_too_small_for_a_golden_clones_the_base_and_none_is_wanted(lab) -> None:
    choice = _select(lab, disk="8G")
    assert not choice.wanted and "smaller" in choice.said


def test_a_base_with_a_larger_disk_keeps_it_and_is_never_shrunk(lab, monkeypatch) -> None:
    _pve(lab.base, "PUT", "nodes/pve/qemu/9000/config", scsi0="local-lvm:base-9000-disk-0,discard=on,size=40G")
    choice = _select(lab, disk="64G")
    built = _build(lab, monkeypatch, choice)
    assert choice.disk == "40G" and block.parse(lab.config(built.made)["description"])["disk"] == "40G"
    assert not [path for _, path in lab.writes() if path.endswith("/resize")]


def test_a_build_of_the_key_another_run_has_under_way_leaves_the_vm_on_the_base(lab, monkeypatch) -> None:
    choice = _select(lab)
    theirs = {"kind": "build", "uuid": "{uuid}", "job": ANOTHER_JOB, "key": choice.key, "built": JUST_NOW}
    lab.plant(9200, BUILD_PREFIX + choice.key[:12], theirs, tags="agent-warehouse-build")
    built = _build(lab, monkeypatch, choice)
    said = f"of key {choice.key[:12]}, or one was cut short in the last 30 minutes: alpha-two cloned the base template."
    assert built.made is None and built.said == (f"Another run is building a golden template {said}",)
    assert [vm["vmid"] for vm in lab.named(BUILD_PREFIX)] == [9200] and not lab.named(PREFIX)
    assert lab.writes() == []


def test_a_base_changed_or_a_build_begun_while_a_build_waits_for_the_template_section_leaves_none_built(
    lab, monkeypatch
) -> None:
    """Review 272, 1: two deploys of one key wait there for another run's rebuild of the base, and a third for a build
    of its key: a golden of either would be one no VM selects, or a second of its key."""
    choice, section, entered = _select(lab), locks.section, []
    want = golden.wanted([choice])
    assert want is not None

    @contextlib.asynccontextmanager
    async def rebuilt(ctx, name, *, shared=False):
        entered.append(name)
        while len(entered) < 2:
            await asyncio.sleep(0.01)
        _pve(lab.base, "PUT", "nodes/pve/qemu/9000/config", cpu="x86-64-v3")
        async with section(ctx, name, shared=shared):
            yield

    async def both() -> list[golden.Built]:
        return await asyncio.gather(*(golden.build(_Run(), lab.host, None, want, at=lambda: NOW) for _ in range(2)))

    monkeypatch.setattr(locks, "section", rebuilt)
    for built in asyncio.run(both()):
        assert built.made is None and "the base template changed after alpha-two cloned it" in built.said[-1], built
    again = _select(lab)
    assert again.wanted and again.key != choice.key

    @contextlib.asynccontextmanager
    async def begun(ctx, name, *, shared=False):
        theirs = {"kind": "build", "uuid": "{uuid}", "job": ANOTHER_JOB, "key": again.key, "built": JUST_NOW}
        lab.plant(9200, BUILD_PREFIX + again.key[:12], theirs, tags="agent-warehouse-build")
        async with section(ctx, name, shared=shared):
            yield

    monkeypatch.setattr(locks, "section", begun)
    built = _build(lab, monkeypatch, again)
    assert built.made is None and "Another run is building" in built.said[-1], built
    assert lab.writes() == []


def test_a_build_vm_a_run_cut_short_left_is_deleted_and_nothing_else(lab, monkeypatch) -> None:
    left = {"kind": "build", "uuid": "{uuid}", "job": ANOTHER_JOB, "key": "0" * 64, "built": LONG_AGO}
    lab.plant(9201, BUILD_PREFIX + "0" * 12, left, tags="agent-warehouse-build")
    lab.plant(9202, BUILD_PREFIX + "1" * 12)
    found = golden.leftovers(lab.host, "", at=NOW)
    assert found.deleted == (9201,) and not found.busy
    assert 9201 not in lab.vms() and 9202 in lab.vms()


def _left_running(lab: Lab, vmid: int = 9201, notes: str | dict | None = None) -> None:
    left = {"kind": "build", "uuid": "{uuid}", "job": ANOTHER_JOB, "key": "0" * 64, "built": LONG_AGO}
    lab.plant(vmid, BUILD_PREFIX + str(vmid)[-1] * 12, left if notes is None else notes, tags="agent-warehouse-build")
    _pve(lab.base, "POST", f"nodes/pve/qemu/{vmid}/status/start")


def test_a_build_vm_a_run_cut_short_left_running_is_stopped_then_deleted(lab, monkeypatch) -> None:
    """Proxmox refuses to delete a running VM (experiment 6, power/start-then-shutdown), as today's golden_collect
    stops each stale build VM first: an aged() Owned of a build VM is stopped on the way to its deletion, nothing else
    sent."""
    _left_running(lab)
    before = len(lab.writes())
    found = golden.leftovers(lab.host, "", at=NOW)
    assert found.deleted == (9201,) and 9201 not in lab.vms(), found.said
    sent = lab.writes()[before:]
    assert [method for method, _ in sent] == ["POST", "DELETE"] and sent[0][1].endswith("/9201/status/stop"), sent


def test_a_stale_build_vm_whose_stop_changed_its_configuration_is_aged_again_and_deleted(lab, monkeypatch) -> None:
    """A stop applies a VM's pending changes, so the digest its age was judged on is gone: aged() again from a read
    after the stop, it is deleted, where the first Owned would be refused as changed."""
    sent = Proxmox.stop

    def stopping(self: Proxmox, vm: fleet.Owned) -> object:
        task = sent(self, vm)
        _pve(lab.base, "PUT", f"nodes/pve/qemu/{vm.vmid}/config", cores=3)
        return task

    _left_running(lab)
    monkeypatch.setattr(Proxmox, "stop", stopping)
    found = golden.leftovers(lab.host, "", at=NOW)
    assert found.deleted == (9201,) and 9201 not in lab.vms(), found.said


def test_a_stale_build_vm_whose_record_changed_once_stopped_is_left_and_said(lab, monkeypatch) -> None:
    """Judged again whole after its stop: a build VM whose record is no longer the one its age was judged by (a run
    that took it up since) is not deleted, and the run says so."""
    sent = Proxmox.stop

    def taken(self: Proxmox, vm: fleet.Owned) -> object:
        task = sent(self, vm)
        uuid = lab.config(vm.vmid)["smbios1"].removeprefix("uuid=")
        fresh = {"kind": "build", "uuid": uuid, "job": JOB, "key": "0" * 64, "built": NOW}
        _pve(lab.base, "PUT", f"nodes/pve/qemu/{vm.vmid}/config", description=block.render("", fresh))
        return task

    _left_running(lab)
    monkeypatch.setattr(Proxmox, "stop", taken)
    found = golden.leftovers(lab.host, "", at=NOW)
    assert found.deleted == () and 9201 in lab.vms()
    assert any("was not deleted: it changed, or left the pool, once stopped" in line for line in found.said), found.said


def test_a_stale_build_vm_renamed_once_stopped_is_left_and_said(lab, monkeypatch) -> None:
    """The name build_leftovers chose it by is judged again after its stop, as its record is: a person who renamed it
    while it stopped, to keep it, keeps it, and the run says so."""
    sent = Proxmox.stop

    def renamed(self: Proxmox, vm: fleet.Owned) -> object:
        task = sent(self, vm)
        _pve(lab.base, "PUT", f"nodes/pve/qemu/{vm.vmid}/config", name="keep-me")
        return task

    _left_running(lab)
    monkeypatch.setattr(Proxmox, "stop", renamed)
    found = golden.leftovers(lab.host, "", at=NOW)
    assert found.deleted == () and 9201 in lab.vms()
    assert any("was not deleted: it changed, or left the pool, once stopped" in line for line in found.said), found.said


def test_a_build_past_its_bound_gives_itself_up_before_another_run_would_take_it_for_left_over(
    lab, monkeypatch
) -> None:
    """A build VM older than FRESH is another run's to take for left over, stopped and deleted, so a build is bounded
    to BAKING seconds from its record's stamp, its stop's bound beside it within FRESH: past it the build gives itself
    up, deletes its build VM and says so, and none older than FRESH is a live one."""
    assert golden.BAKING + golden.STOPPING < golden.FRESH

    async def slow():
        await asyncio.sleep(30)

    monkeypatch.setattr(golden, "BAKING", 1.0)
    built = _build(lab, monkeypatch, _select(lab), bake=slow)
    assert built.made is None and any("was not made a template within" in line for line in built.said), built.said
    assert any(line.endswith("is deleted.") for line in built.said), built.said
    assert not lab.named(PREFIX, BUILD_PREFIX)


def test_a_running_vm_that_is_no_build_vm_of_this_engine_s_is_never_stopped(lab, monkeypatch) -> None:
    """Only an aged() Owned of a build VM is stopped: a running VM named for a build whose record is a fleet VM's,
    today's build record or none, past every age, is left with nothing but GETs sent for it."""
    _left_running(lab, 9211, {"kind": "vm", "uuid": "{uuid}", "stage": "finished", "job": ANOTHER_JOB})
    _left_running(lab, 9212, proxmox.build_record({"key": DIGEST, "started": "2020-01-01T00:00:00Z"}))
    _left_running(lab, 9213, "")
    found = golden.leftovers(lab.host, "", at=NOW)
    assert found == golden.Collected() and lab.writes() == []
    assert all(lab.vms()[vmid]["status"] == "running" for vmid in (9211, 9212, 9213))


def test_a_build_of_another_key_another_run_has_under_way_is_left_alone(lab, monkeypatch) -> None:
    other = {"kind": "build", "uuid": "{uuid}", "job": ANOTHER_JOB, "key": "a" * 64, "built": JUST_NOW}
    lab.plant(9203, BUILD_PREFIX + "a" * 12, other, tags="agent-warehouse-build")
    choice, built = _built(lab, monkeypatch)
    assert 9203 in lab.vms() and built.name == PREFIX + choice.key[:12]


def test_a_template_step_that_fails_deletes_the_build_vm_and_says_so(lab, monkeypatch) -> None:
    _pve(lab.base, "PUT", "fake/refuse", suffix="/template")
    built = _build(lab, monkeypatch, _select(lab))
    assert built.made is None and any("could not be built" in line for line in built.said), built.said
    assert any(line.endswith("is deleted.") for line in built.said), built.said
    assert not lab.named(PREFIX, BUILD_PREFIX)


def test_a_build_whose_first_write_fails_deletes_its_vm(lab, monkeypatch) -> None:
    _pve(lab.base, "PUT", "fake/refuse", suffix="/config")
    built = _build(lab, monkeypatch, _select(lab))
    assert built.made is None and any("could not be built" in line for line in built.said), built.said
    assert not lab.named(PREFIX, BUILD_PREFIX)


@pytest.mark.parametrize("raised", [golden.Failed("its install did not go well"), RuntimeError("anything at all")])
def test_a_bake_that_fails_never_raises_leaves_the_vms_on_the_base_and_deletes_what_it_made(
    lab, monkeypatch, raised
) -> None:
    """The build VM runs when its bake fails: stopped, then deleted, as Proxmox refuses to delete a running VM
    (experiment 6)."""

    async def failing():
        raise raised

    built = _build(lab, monkeypatch, _select(lab), bake=failing)
    assert built.made is None and any(str(raised) in line for line in built.said), built.said
    assert any("cloned the base template" in line for line in built.said)
    assert not lab.named(PREFIX, BUILD_PREFIX)


def test_a_build_vm_whose_stop_changed_its_configuration_is_owned_again_and_deleted(lab, monkeypatch) -> None:
    """A stop applies a VM's pending changes, so its digest is not the one it was owned on: owned again from a read
    after the stop, it is deleted, where the first Owned would be refused as changed."""
    sent = Proxmox.stop

    def stopping(self: Proxmox, vm: fleet.Owned) -> object:
        task = sent(self, vm)
        _pve(lab.base, "PUT", f"nodes/pve/qemu/{vm.vmid}/config", cores=3)
        return task

    async def failing():
        raise golden.Failed("its install did not go well")

    monkeypatch.setattr(Proxmox, "stop", stopping)
    built = _build(lab, monkeypatch, _select(lab), bake=failing)
    assert any(line.endswith("is deleted.") for line in built.said), built.said
    assert not lab.named(PREFIX, BUILD_PREFIX)


def test_a_build_vm_s_stop_the_file_lock_refused_is_sent_once_more(lab, monkeypatch) -> None:
    """A stop sent seconds after a start may meet the VM's file lock (experiment 6): sent once more, then deleted."""
    sent, refused = Proxmox.stop, []

    def locked_once(self: Proxmox, vm: fleet.Owned) -> object:
        if not refused:
            refused.append(vm.vmid)
            raise Locked(vm.vmid, FILE, "a stop")
        return sent(self, vm)

    async def failing():
        raise golden.Failed("its install did not go well")

    monkeypatch.setattr(Proxmox, "stop", locked_once)
    built = _build(lab, monkeypatch, _select(lab), bake=failing)
    assert refused and any(line.endswith("is deleted.") for line in built.said), built.said
    assert not lab.named(PREFIX, BUILD_PREFIX)


def test_a_build_vm_whose_stop_outlasts_its_bound_is_left_undeleted_and_said(lab, monkeypatch) -> None:
    """The stop's task is followed for golden.STOPPING alone, not the client's own bound for a stop: one still running
    then leaves the build VM, no deletion sent, and the run says so."""
    sent, following, bounds = Proxmox.stop, Proxmox.follow, []

    def bounded(self: Proxmox, task, deadline=None, stop=None):
        if task.kind == "stop":
            bounds.append(deadline)
            deadline = min(deadline or 5.0, 5.0)
        return following(self, task, deadline, stop)

    def held(self: Proxmox, vm: fleet.Owned) -> object:
        _pve(lab.base, "PUT", "fake/task-polls", polls=10**6)
        try:
            return sent(self, vm)
        finally:
            _pve(lab.base, "PUT", "fake/task-polls", polls=0)

    async def failing():
        raise golden.Failed("its install did not go well")

    monkeypatch.setattr(Proxmox, "stop", held)
    monkeypatch.setattr(Proxmox, "follow", bounded)
    monkeypatch.setattr(golden, "STOPPING", 0.5)
    built = _build(lab, monkeypatch, _select(lab), bake=failing)
    assert bounds == [0.5] and golden.STOPPING == 0.5
    assert any("(VMID 9001) was not deleted" in line and "still ran" in line for line in built.said), built.said
    assert lab.named(PREFIX, BUILD_PREFIX)


def test_a_cleanup_that_cannot_read_the_vm_says_so(lab, monkeypatch) -> None:
    _pve(lab.base, "PUT", "fake/refuse", suffix="/template")
    _pve(lab.base, "PUT", "fake/refuse", suffix="qemu/9001/config", methods="GET")
    built = _build(lab, monkeypatch, _select(lab))
    assert built.made is None and any("(VMID 9001) was not deleted" in line for line in built.said), built.said


def test_a_node_with_no_room_for_the_build_vm_builds_none_and_says_so(lab, monkeypatch) -> None:
    engine_grant(lab.base, "/nodes/pve", "Sys.Audit")
    _set(lab, proxmox_template_golden_memory_mb=99999999)
    built = _build(lab, monkeypatch, _select(lab))
    assert built.made is None and any("GiB free" in line for line in built.said), built.said
    assert not lab.named(PREFIX, BUILD_PREFIX)


def test_an_image_option_holding_a_secret_makes_no_key_and_says_the_option_not_the_value(lab) -> None:
    secret = "pkg-golden-s3cret-value"
    _set(lab, vm_extra_packages=["vim", secret])
    lab.host.secrets = {"a_secret": Secret(secret)}
    with pytest.raises(image.Refused, match=r"^common\.common_extra_packages holds a secret") as refused:
        golden.digest(lab.host)
    assert secret not in str(refused.value)


def test_goldens_past_the_collection_age_are_deleted_but_never_the_base_or_a_vm(lab) -> None:
    old = {"kind": "golden", "uuid": "{uuid}", "job": ANOTHER_JOB, "key": "e" * 64, "built": LONG_AGO, "build": "1"}
    fresh = {**old, "key": "f" * 64, "built": JUST_NOW}
    lab.plant(9300, PREFIX + "e" * 12, old, template=True)
    lab.plant(9301, PREFIX + "f" * 12, fresh, template=True)
    lab.plant(9302, PREFIX + "c" * 12, "mine")
    found = golden.collect(lab.host, at=NOW)
    assert found.deleted == (9300,)
    assert 9300 not in lab.vms() and {9000, 9010, 9301, 9302} <= set(lab.vms())


def test_a_golden_already_gone_when_it_is_deleted_fails_nothing(lab, monkeypatch) -> None:
    old = {"kind": "golden", "uuid": "{uuid}", "job": ANOTHER_JOB, "key": "e" * 64, "built": LONG_AGO, "build": "1"}
    lab.plant(9300, PREFIX + "e" * 12, old, template=True)
    deleting = golden._delete

    def gone_first(host, owned, running, again=None):
        _pve(lab.base, "DELETE", f"nodes/pve/qemu/{owned.vmid}")
        deleting(host, owned, running, again)

    monkeypatch.setattr(golden, "_delete", gone_first)
    found = golden.collect(lab.host, at=NOW)
    assert found.deleted == () and 9300 not in lab.vms()
    assert any("was not deleted" in line for line in found.said), found.said


def test_a_golden_of_the_key_with_no_record_of_this_engine_s_is_never_selected(lab) -> None:
    """Of the goldens of the very key a new VM asks for, fresh and of the golden's size, today's record, none, and a
    copy of the engine's record naming another UUID are never selected: the engine's own golden of that key alone is."""
    choice = _select(lab)
    name = PREFIX + choice.key[:12]
    today = {"key": choice.key, "build": 1, "base": "x", "node": "pve", "built": JUST_NOW, "disk": "12G"}
    lab.plant(9310, name, proxmox.golden_record(today), template=True)
    lab.plant(9311, name, "", template=True)
    mine = {"kind": "golden", "uuid": "{uuid}", "job": ANOTHER_JOB, "key": choice.key, "built": JUST_NOW, "build": "1"}
    copy = {**mine, "uuid": "0f0e0d0c-0b0a-4908-8706-050403020100", "disk": "12G"}
    lab.plant(9312, name, copy, template=True)
    assert _select(lab).golden is None
    lab.plant(9313, name, {**mine, "disk": "12G"}, template=True)
    assert _select(lab).golden == 9313


def test_a_pool_that_cannot_be_read_is_a_line_and_never_a_raise(lab, monkeypatch) -> None:
    choice = _select(lab)
    _pve(lab.base, "PUT", "fake/refuse", suffix="pools", methods="GET")
    built = _build(lab, monkeypatch, choice)
    assert built.made is None and any("could not be read" in line for line in built.said), built.said
    assert any("could not be built" in line for line in built.said) and not lab.named(PREFIX, BUILD_PREFIX)


def _lose_the_clone(lab: Lab, monkeypatch, *, always: bool = False, then=None, again=None) -> None:
    """The clone's follow made to fail once its clone has ended, the first time or every time, then run first; again
    makes the error each later follow raises."""
    following = Proxmox.follow
    lost: list[int] = []

    def losing(self, task, *args, **kwargs):
        ended = following(self, task, *args, **kwargs)
        if task.kind == "clone" and lost and again is not None:
            raise again(task)
        if task.kind == "clone" and (always or not lost):
            lost.append(task.vmid)
            if then is not None:
                then(task.vmid)
            raise TaskTimedOut(task, 1.0)
        return ended

    monkeypatch.setattr(Proxmox, "follow", losing)


def test_a_clone_whose_task_is_lost_is_deleted_all_the_same(lab, monkeypatch) -> None:
    _lose_the_clone(lab, monkeypatch)
    built = _build(lab, monkeypatch, _select(lab))
    assert built.made is None and any(line.endswith("is deleted.") for line in built.said), built.said
    assert not lab.named(PREFIX, BUILD_PREFIX)


def test_a_clone_never_seen_to_end_is_left_named_and_nothing_is_deleted(lab, monkeypatch) -> None:
    """A clone whose task is followed again and still not seen to end OK is no VM the run knows it made: it is left,
    its VMID named for a person to look at."""
    _lose_the_clone(lab, monkeypatch, always=True)
    built = _build(lab, monkeypatch, _select(lab))
    assert built.made is None and [vm["vmid"] for vm in lab.named(BUILD_PREFIX)] == [9001], built.said
    assert any("VMID 9001" in line and "nothing is deleted" in line for line in built.said), built.said
    assert not [path for method, path in lab.writes() if method == "DELETE"]


@pytest.mark.parametrize(
    "again",
    [lambda task: TaskFailed(task, "clone failed", ()), lambda task: Locked(task.vmid, "clone", "its clone task")],
    ids=["failed", "locked"],
)
def test_a_lost_clone_seen_to_fail_says_so_and_nothing_is_deleted(lab, monkeypatch, again) -> None:
    """Review 118c's L6: a lost clone whose second follow sees it end but not OK failed, and is never said to be not
    seen to end; nothing is deleted at its VMID, which may hold no VM."""
    _lose_the_clone(lab, monkeypatch, again=again)
    built = _build(lab, monkeypatch, _select(lab))
    assert built.made is None and [vm["vmid"] for vm in lab.named(BUILD_PREFIX)] == [9001], built.said
    assert any("clone failed" in line and line.endswith("nothing is deleted at VMID 9001.") for line in built.said)
    assert not [line for line in built.said if "not seen to end" in line], built.said
    assert not [path for method, path in lab.writes() if method == "DELETE"]


def test_a_person_s_vm_at_the_lost_clone_s_vmid_is_never_deleted(lab, monkeypatch) -> None:
    """Review 118b's p9: the VM at the lost clone's VMID is a person's, with no record and not the line the run's clone
    carries: built() never owns it, so it is left."""

    def a_person_s(vmid: int) -> None:
        _pve(lab.base, "DELETE", f"nodes/pve/qemu/{vmid}")
        lab.plant(vmid, "persons-vm")

    _lose_the_clone(lab, monkeypatch, then=a_person_s)
    built = _build(lab, monkeypatch, _select(lab))
    assert built.made is None and lab.vms()[9001]["name"] == "persons-vm", built.said
    assert any("(VMID 9001) was not deleted" in line for line in built.said), built.said


def _writes(client: Proxmox, owned: fleet.Owned) -> tuple[Callable[[], object], ...]:
    return (
        lambda: client.write_config(owned, {"cores": 7}),
        lambda: client.edit_config(owned, lambda _: {"cores": 7}),
        lambda: client.resize(owned, "scsi0", "+1G"),
        lambda: client.start(owned),
        lambda: client.shutdown(owned),
        lambda: engine_record.write(client, owned, lambda found: found),
        lambda: engine_record.label(client, owned, "agent-warehouse"),
    )


def test_an_aged_owned_is_deleted_or_a_build_vm_s_stopped_and_a_built_one_never_writes_a_fleet_s_record(lab) -> None:
    """aged()'s Owned is taken by the client's delete, and by its stop where it is no template, a build VM a run left,
    whose stop holds the digest its age was judged on as the deletion does: no old golden is stopped or changed through
    it, and no build VM written. built()'s by engine/record.py's image alone, never its write or its label, so no build
    VM is made a VM of the fleet's."""
    old = {"kind": "golden", "uuid": "{uuid}", "job": ANOTHER_JOB, "key": "e" * 64, "built": LONG_AGO, "build": "1"}
    lab.plant(9300, PREFIX + "e" * 12, old, template=True)
    _left_running(lab)
    client = lab.host.client
    members = {each.vmid: each for each in fleet.members(lab.host)}
    aged, stale = fleet.aged(members[9300]), fleet.aged(members[9201])
    before = lab.writes()
    for write in (*_writes(client, aged), *_writes(client, stale)):
        with pytest.raises(TypeError):
            write()
    with pytest.raises(TypeError, match="stopped first only where it is a build VM"):
        client.stop(aged)
    assert aged.template and not stale.template and lab.writes() == before
    _pve(lab.base, "PUT", "nodes/pve/qemu/9201/config", cores=5)
    with pytest.raises(Changed, match="stop takes no digest"):
        client.stop(stale)
    assert lab.writes() == before and lab.vms()[9201]["status"] == "running"
    stale = fleet.aged(next(each for each in fleet.members(lab.host) if each.vmid == 9201))
    client.follow(client.stop(stale))
    assert lab.vms()[9201]["status"] == "stopped"
    clone = client.clone(
        "pve", 9000, 9401, BUILD_PREFIX + "b" * 12, ENGINE_POOL, description=ownership.build_notes(JOB)
    )
    client.follow(clone)
    built = fleet.built(next(each for each in fleet.members(lab.host) if each.vmid == 9401), job=JOB, clone=clone)
    since = lab.writes()
    vm = engine_record.Record(kind="vm", uuid=built.uuid, stage="finished", job=JOB)
    with pytest.raises(TypeError, match="ownership.built"):
        engine_record.write(client, built, lambda found: vm)
    with pytest.raises(TypeError, match="ownership.built"):
        engine_record.label(client, built, "agent-warehouse")
    assert lab.writes() == since and lab.config(9300).get("cores") != 7
    client.follow(client.delete(aged))
    assert 9300 not in lab.vms()


def test_a_build_another_computer_stamped_ahead_of_this_clock_is_fresh(lab) -> None:
    ahead, far = "2026-11-28T12:00:05Z", "2026-11-28T13:00:00Z"
    build = {"kind": "build", "uuid": "{uuid}", "job": ANOTHER_JOB, "built": ahead}
    lab.plant(9320, BUILD_PREFIX + "a" * 12, {**build, "key": "a" * 64}, tags="agent-warehouse-build")
    lab.plant(9321, BUILD_PREFIX + "b" * 12, {**build, "key": "b" * 64}, tags="agent-warehouse-build")
    lab.plant(9322, BUILD_PREFIX + "c" * 12, {**build, "key": "c" * 64, "built": far}, tags="agent-warehouse-build")
    found = golden.leftovers(lab.host, "b" * 64, at=NOW)
    assert found.busy and found.deleted == (9322,), found
    assert {9320, 9321} <= set(lab.vms()) and 9322 not in lab.vms()


def test_a_golden_template_built_an_hour_ago_is_never_a_build_left_over(lab) -> None:
    """Each config leftovers hands build_leftovers says template 0, so a golden older than FRESH, which golden_pick
    still picks up to MAX_AGE, is kept out of the sweep by engine/golden.py's filter and engine/fleet.py's read of no
    template's record, each the other's backstop. Review 422's M1."""
    built = "2026-11-28T11:00:00Z"
    mine = {"kind": "golden", "uuid": "{uuid}", "job": ANOTHER_JOB, "key": DIGEST, "built": built, "build": "1"}
    lab.plant(9330, PREFIX + "d" * 12, {**mine, "disk": "12G"}, template=True)
    assert [target.vmid for target, _ in golden._images(lab.host) if target.template] == [9330]
    assert golden.leftovers(lab.host, "", at=NOW) == golden.Collected()
    assert 9330 in lab.vms() and lab.writes() == []


def test_a_fresh_golden_of_the_key_on_another_node_of_the_pool_is_never_selected(lab, monkeypatch) -> None:
    """select reads a golden's config on its own node and says that node in what golden_pick is given, so the filter
    on the node alone keeps out a golden of another node, which a clone through this node's path would fail on.
    Review 422's L2."""
    choice = _select(lab)
    mine = {"kind": "golden", "uuid": "{uuid}", "job": ANOTHER_JOB, "key": choice.key, "built": JUST_NOW, "build": "1"}
    lab.plant(9313, PREFIX + choice.key[:12], {**mine, "disk": "12G"}, template=True)
    assert _select(lab).golden == 9313
    client = lab.host.client
    reading = client.pool

    def elsewhere(poolid: str):
        pool = reading(poolid)
        members = tuple(dataclasses.replace(each, node="pve2") if each.vmid == 9313 else each for each in pool.members)
        return dataclasses.replace(pool, members=members)

    monkeypatch.setattr(client, "pool", elsewhere)
    assert _select(lab).golden is None


def test_each_deletion_of_an_old_golden_reads_the_pool_again(lab, monkeypatch) -> None:
    old = {"kind": "golden", "uuid": "{uuid}", "job": ANOTHER_JOB, "built": LONG_AGO, "build": "1"}
    lab.plant(9300, PREFIX + "e" * 12, {**old, "key": "e" * 64}, template=True)
    lab.plant(9301, PREFIX + "f" * 12, {**old, "key": "f" * 64}, template=True)
    deleting = golden._delete

    def then_leaves(host, owned, running, again=None):
        deleting(host, owned, running, again)
        _pve(lab.base, "PUT", "pools", poolid=ENGINE_POOL, vms="9301", delete=1)

    monkeypatch.setattr(golden, "_delete", then_leaves)
    found = golden.collect(lab.host, at=NOW)
    assert found.deleted == (9300,) and 9301 in lab.vms(), found
    assert any("left the pool" in line for line in found.said), found.said


def test_images_with_no_record_of_this_engine_s_older_than_every_limit_are_left_with_nothing_but_gets(lab) -> None:
    """A golden or a build VM is this engine's by its record alone (the clean slate's decision 4): today's records, no
    record, and a copy of an engine golden's record on a VM it was cloned to are never selected, collected or deleted,
    whatever their age, and nothing but a GET is sent for them."""
    todays_golden = proxmox.golden_record(
        {"key": DIGEST, "build": 1, "base": "x", "node": "pve", "built": "2020-01-01T00:00:00Z", "disk": "12G"}
    )
    lab.plant(9300, PREFIX + "e" * 12, todays_golden, template=True)
    todays_build = proxmox.build_record({"key": DIGEST, "started": "2020-01-01T00:00:00Z"})
    lab.plant(9301, BUILD_PREFIX + "e" * 12, todays_build, tags="agent-warehouse-build")
    lab.plant(9302, BUILD_PREFIX + "f" * 12, "", tags="agent-warehouse-build")
    lab.plant(9303, PREFIX + "f" * 12, "", template=True)
    copy = {"kind": "golden", "uuid": "0f0e0d0c-0b0a-4908-8706-050403020100", "built": LONG_AGO, "build": "1"}
    lab.plant(9304, PREFIX + "c" * 12, {**copy, "key": "c" * 64})
    lab.plant(9305, PREFIX + "d" * 12, {**copy, "key": "d" * 64}, template=True)
    assert golden.collect(lab.host, at=NOW).deleted == ()
    assert golden.leftovers(lab.host, DIGEST, at=NOW) == golden.Collected()
    assert _select(lab).golden is None
    assert {9300, 9301, 9302, 9303, 9304, 9305} <= set(lab.vms())
    assert lab.writes() == []


def test_the_roads_a_build_takes_are_ownership_s_and_owned_still_refuses_a_build_vm(lab, monkeypatch) -> None:
    """The build VM is written through built(), its age's deletion through aged(), its conversion through building(),
    each judged of what was read: owned() still refuses a build VM and a golden, and none of the three takes a VM of the
    fleet, another run's build VM where its own is asked for, or a copy."""
    client = lab.host.client
    clone = client.clone(
        "pve", 9000, 9401, BUILD_PREFIX + "b" * 12, ENGINE_POOL, description=ownership.build_notes(JOB)
    )
    client.follow(clone)
    another = client.clone("pve", 9000, 9402, "another", ENGINE_POOL, description=ownership.build_notes(ANOTHER_JOB))
    client.follow(another)
    words = client.clone("pve", 9000, 9403, "words", ENGINE_POOL, description="a person's words")
    client.follow(words)
    fresh = {member.vmid: member for member in _members(lab)}
    assert ownership.built(fresh[9401], job=JOB, clone=clone).vmid == 9401
    for vmid, task in ((9402, another), (9403, words), (9401, clone)):
        with pytest.raises(ownership.NotOwned, match="nor the one line the asking run's clone gave"):
            ownership.built(fresh[vmid], job=JOB if vmid != 9401 else ANOTHER_JOB, clone=task)
    with pytest.raises(ownership.NotOwned, match="no record of a golden's or a build's"):
        ownership.aged(fresh[9401])
    uuid = lab.config(9401)["smbios1"].removeprefix("uuid=")
    build = {"kind": "build", "uuid": uuid, "job": JOB, "key": DIGEST, "built": NOW}
    _pve(lab.base, "PUT", "nodes/pve/qemu/9401/config", description=block.render("", build))
    vm = {"kind": "vm", "uuid": "{uuid}", "stage": "finished", "job": JOB}
    lab.plant(9400, "alpha-vm", vm)
    members = {member.vmid: member for member in _members(lab)}
    assert ownership.built(members[9401], job=JOB, clone=clone).vmid == 9401
    with pytest.raises(ownership.NotOwned, match="the build VM of another run's job"):
        ownership.built(members[9401], job=ANOTHER_JOB, clone=clone)
    with pytest.raises(ownership.NotOwned, match="not the VM the asking run's own clone made"):
        ownership.built(members[9400], job=JOB, clone=clone)
    with pytest.raises(ownership.NotOwned, match="holds a build's record and is no template"):
        ownership.owned(members[9401])
    with pytest.raises(ownership.NotOwned, match="no record of a golden's or a build's"):
        ownership.aged(members[9400])
    with pytest.raises(ownership.NotOwned, match="no record of a golden's or a build's"):
        ownership.aged(members[9000])
    assert ownership.aged(members[9401]).vmid == 9401
    with pytest.raises(TypeError):
        ownership.aged(dataclasses.replace(members[9401]))


def _members(lab: Lab) -> list[ownership.Member]:
    return [target.member for target in fleet.members(lab.host)]


def test_the_image_writer_writes_a_build_s_or_a_golden_s_record_alone(lab) -> None:
    """engine/record.py's image writes a build's or a golden's record naming the VM's own UUID as its whole notes: a
    VM's record, or one naming another UUID, is refused with nothing sent."""
    client = lab.host.client
    clone = client.clone(
        "pve", 9000, 9401, BUILD_PREFIX + "b" * 12, ENGINE_POOL, description=ownership.build_notes(JOB)
    )
    client.follow(clone)
    target = next(each for each in fleet.members(lab.host) if each.vmid == 9401)
    owned = fleet.built(target, job=JOB, clone=clone)
    vm = engine_record.Record(kind="vm", uuid=owned.uuid, stage="finished", job=JOB)
    other = "0f0e0d0c-0b0a-4908-8706-050403020100"
    made = engine_record.Record(kind="build", uuid=other, job=JOB, key=DIGEST, built=NOW)
    before = len(lab.writes())
    for each in (vm, made):
        with pytest.raises(ValueError):
            engine_record.image(client, owned, each)
    assert len(lab.writes()) == before
    engine_record.image(client, owned, dataclasses.replace(made, uuid=owned.uuid))
    assert lab.config(9401)["description"] == block.render("", dataclasses.replace(made, uuid=owned.uuid).fields())


def test_the_golden_on_setting_is_off_by_default(lab) -> None:
    assert golden.on(lab.host) is False
    _set(lab, **{golden.SETTING: True})
    assert golden.on(lab.host) is True


class _Chain(ChainRun):
    """The chain's run with what a golden's build reads of it beside: its job's ID, its stop and its shield."""

    def __init__(self) -> None:
        super().__init__()
        self.id = JOB
        self.cancelled = asyncio.Event()  # type: ignore[assignment]
        self.stopping = threading.Event()

    shield = _Run.shield


def _deploy(lab: Lab, monkeypatch, name: str, bake=None, configures=None) -> tuple[int, _Chain, list[int]]:
    """A bare deploy of name, and of each VM configures names, over the fake, each link a stand-in but the template its
    clone takes (create.py's) and the last, its golden's bake a stand-in, each configure ending as configures says: the
    exit status, the run, and the VMIDs cloned."""
    link, run, cloned = deploy._golden, _Chain(), []
    source = judging.Compared("same", "ubuntu-template", 9000, "pve", ENGINE_POOL)

    async def provisioned(ctx, host, names, plan, *, route=None, choices=None):
        for each in names:
            making = create.Making(ctx, host, route, plan, source, each, each, image=DIGEST)
            cloned.append(await making._chosen(source))
            choices.extend([making.choice] if making.choice is not None else [])
        return dict.fromkeys(names, create.PROVISIONED)

    async def baked(ctx, host, route, machine, key):
        if bake is not None:
            bake(run)

    Links(monkeypatch, configures=configures)
    monkeypatch.setattr(deploy, "_golden", link)
    monkeypatch.setattr(create, "provisioned", provisioned)
    monkeypatch.setattr(golden, "bake", baked)
    names = tuple(dict.fromkeys((name, *(configures or {}))))
    asked = deploy.Asked(None, names, create.Plan(), configure.Plan())
    return asyncio.run(deploy.walk(run, lab.host, asked)), run, cloned


def test_a_second_deploy_clones_the_image_the_first_built(lab, monkeypatch) -> None:
    status, run, cloned = _deploy(lab, monkeypatch, "alpha-two")
    [image_made] = lab.named(PREFIX)
    assert (status, run.status, cloned) == (0, 0, [9000]), run.events
    status, run, cloned = _deploy(lab, monkeypatch, "alpha-three")
    assert (status, cloned) == (0, [image_made["vmid"]]) and len(lab.named(PREFIX)) == 1, run.events


def test_a_golden_with_no_cloud_init_drive_is_passed_over_and_another_built_in_its_place(lab, monkeypatch) -> None:
    """Review 66: a clone takes its user and keys from that drive, so a golden passes the base's own guard."""
    _deploy(lab, monkeypatch, "alpha-two")
    [bare] = lab.named(PREFIX)
    _pve(lab.base, "PUT", f"nodes/pve/qemu/{bare['vmid']}/config", delete="ide2")
    status, run, cloned = _deploy(lab, monkeypatch, "alpha-three")
    assert (status, cloned) == (0, [9000]), run.events
    said = create.NO_DRIVE.format(name=bare["name"])
    assert any(said in text for kind, _, text, _ in run.events if kind == "report"), run.events
    [another] = [each for each in lab.named(PREFIX) if each["vmid"] != bare["vmid"]]
    assert "ide2" in lab.config(another["vmid"])


def test_no_golden_is_built_for_a_vm_whose_configure_failed_or_where_the_goldens_cannot_be_read(
    lab, monkeypatch
) -> None:
    failed = {"alpha-two": _ended("alpha-two", "failed")}
    status, _, cloned = _deploy(lab, monkeypatch, "alpha-two", configures=failed)
    assert (status, cloned, lab.named(PREFIX)) == (2, [9000], [])

    def unread(*given, **more):
        raise fleet.Refused("the pool could not be read")

    monkeypatch.setattr(golden, "select", unread)
    status, run, cloned = _deploy(lab, monkeypatch, "alpha-two")
    assert (status, cloned, lab.named(PREFIX)) == (0, [9000], []), run.events
    said = create.UNCHOSEN.format(name="alpha-two", why="the pool could not be read")
    assert [text for kind, _, text, _ in run.events if kind == "report" and text == said], run.events


OPEN = connections.Master(True, True, "")


class _Route:
    """The run's route to a build VM reached as the stand-in machine at build: a master that opened or did not, and each
    Target let go."""

    def __init__(self, build: runner.Target, master: connections.Master | None = OPEN) -> None:
        self.build, self.master = build, master
        self.gone: list[runner.Target] = []

    def shares(self, account):
        return True

    async def targets(self, found):
        return [self.build]

    async def first_use(self, reached):
        return reached

    async def take(self, first):
        return OPEN

    def checked(self, first):
        return first

    def riding(self, reached):
        return reached

    async def ensure(self, reached, persist):
        return self.master

    async def let_go(self, reached):
        self.gone.append(reached)


@contextlib.contextmanager
def _job(where):
    job = jobs.create(paths.jobs_dir(where), "deploy", "deploy alpha", "pve", [], {"kind": "terminal"}, True)
    rundir.make(job)
    try:
        yield job
    finally:
        rundir.remove(job)
        jobs.drop(job)


@pytest.mark.parametrize(("shown", "why"), [("another's", golden.ANOTHER), ("unreadable", golden.UNSHOWN)])
def test_a_machine_that_is_not_the_build_vm_has_nothing_done_to_it(
    shown, why, lab, where, tmp_path, monkeypatch, engine_guard
) -> None:
    """Review 293, 1: the real bake, at an address where a person's machine answers: its UUID is asked, by its own
    stand-in sudo, and nothing else, and the build VM is deleted."""
    root, stepped = tmp_path / "machines", []
    theirs = machine(root, "theirs", login=True)
    filed(theirs)
    engine_guard.first_on_path(ssh_stand_in(root, [theirs]))
    if shown == "another's":
        (tmp_path / "product_uuid").write_text(theirs.uuid + "\n")
    monkeypatch.setattr(golden, "PRODUCT_UUID", str(tmp_path / "product_uuid"))
    monkeypatch.setattr(golden, "SUDO", "sudo")

    async def steps(*given):
        stepped.append(given)

    monkeypatch.setattr(golden, "_steps", steps)
    monkeypatch.setattr(golden, "_scrub", steps)
    before = sorted(path.relative_to(theirs.home) for path in theirs.home.rglob("*"))
    lab.host.environ = dict(os.environ)
    want = golden.wanted([_select(lab)])
    assert want is not None and before
    with _job(where) as job:
        run, route = _Run(), _Route(target(theirs))
        run.job = job
        built = asyncio.run(golden.build(run, lab.host, route, want, at=lambda: NOW))  # type: ignore[arg-type]
    assert stepped == [] and built.made is None and why in built.said[0], built.said
    assert theirs.address not in str(built.said) and "is deleted" in built.said[1]
    assert lab.named(PREFIX, BUILD_PREFIX) == [] and route.gone == [target(theirs)]
    assert len(theirs.calls()) == len(theirs.sudo_calls()) == 1 and "product_uuid" in str(theirs.calls())
    assert sorted(path.relative_to(theirs.home) for path in theirs.home.rglob("*")) == before


def test_a_build_vm_that_reports_a_running_vm_s_address_is_never_reached(lab, monkeypatch) -> None:
    """Review 293, 1: alpha's, held against it before any login."""
    start, reached, alpha = Proxmox.start, [], "192.0.2.60"

    def started(client, owned, *given):
        mac = proxmox.net_mac(lab.config(owned.vmid)["net0"])
        _pve(lab.base, "PUT", "fake/agent-answer", vmid=owned.vmid, result=json.dumps(interfaces(mac, alpha)))
        return start(client, owned, *given)

    async def bake():
        reached.append(alpha)

    theirs = engine_record.Record(kind="vm", uuid=proxmox.smbios_uuid(lab.config(9010)), stage="finished")
    _pve(lab.base, "PUT", "nodes/pve/qemu/9010/config", description=block.render("", theirs.fields()))
    monkeypatch.setattr(Proxmox, "start", started)
    built = _build(lab, monkeypatch, _select(lab), bake)
    assert reached == [] and "report one address" in built.said[0] and ".." not in built.said[0], built.said
    assert lab.named(PREFIX, BUILD_PREFIX) == []


def test_a_build_vm_whose_agent_restarts_as_it_is_asked_again_is_waited_for(lab, monkeypatch) -> None:
    answers, address = [None], fleet.address
    monkeypatch.setattr(fleet, "address", lambda host, at: answers.pop() if answers else address(host, at))
    assert _build(lab, monkeypatch, _select(lab)).made is not None and answers == []


def test_a_computer_whose_build_vm_could_take_no_shared_connection_clones_none(lab) -> None:
    want, route = golden.wanted([_select(lab)]), SimpleNamespace(shares=lambda account: False)
    assert want is not None
    built = asyncio.run(golden.build(_Run(), lab.host, route, want, at=lambda: NOW))  # type: ignore[arg-type]
    assert golden.UNSHARED in built.said[0] and lab.writes() == []


@pytest.mark.parametrize(
    ("master", "unreachable", "why"),
    [
        (OPEN, 0, "Scrub: a login is left"),
        (OPEN, 1, "its system layer did not run whole: the build VM stopped answering"),
        (None, 0, "can take no shared connection"),
        (connections.Master(False, False, "no answer within 45 s"), 0, "could not be reached: no answer within 45 s"),
    ],
)
def test_a_bake_s_events_are_the_run_s_and_add_no_machine_to_the_deploy_s_summary(
    master, unreachable, why, where, tmp_path, monkeypatch
) -> None:
    """Review 271, 2: the real bake, its connection, its plays and Claude Code's install stand-ins, heard by the live
    view's model, which refuses a step its stage does not declare. A failing task of the scrub is still why it fails,
    and a build VM that stopped answering, or takes no shared connection, is said so (card E18b)."""
    build = target(machine(tmp_path / "machines", "build"))
    job = jobs.create(paths.jobs_dir(where), "deploy", "deploy alpha", "pve", [], {"kind": "terminal"}, True)
    rundir.make(job)
    seen = model.Run(stages.DEPLOY, 0.0)
    job.listen(lambda event: seen.feed(event, event.time))

    class Install:
        name, part = "claude-install", "claude_code"

        async def probe(self, ctx):
            return None

        async def apply(self, ctx, state):
            return True

    async def proved(*given):
        pass

    route = _Route(build, master)
    monkeypatch.setattr(golden, "_proved", proved)

    async def played(job, at, play, variables_file=None, *, name, **more):
        scrubs = play == image.GENERALIZE
        if unreachable:
            return layer1.Ended(4, "", events.Counts(0, 1, 0, True))
        task = {"event": "failed" if scrubs else "task", "task": "Scrub", "msg": "a login is left"}
        events.Heard(job, at.identity, name).hand(json.dumps(task))
        return layer1.Ended(2 if scrubs else 0, "", events.Counts(int(scrubs), 0, 1, True))

    monkeypatch.setattr(layer1, "run", played)
    steps = SimpleNamespace(play=system.PLAY, tags=("image",), layer2=(Install(),))
    monkeypatch.setattr(image, "build_steps", lambda: steps)
    values = overrides.resolve(where, None, overrides.run_values((), secrets=()))
    host = SimpleNamespace(values=dict(values), secrets={}, tokens={}, password=None, environ={}, host_flag="")
    ctx = SimpleNamespace(job=job, cancelled=threading.Event())
    vm = SimpleNamespace(name="agent-warehouse-build-dddddddddddd", identity=build.identity)
    try:
        job.emit("stage", "agent-warehouse-00000000-0000-4000-8000-00000000000a", "provision", name="alpha")
        job.emit("stage", None, deploy.GOLDEN)
        with pytest.raises(golden.Failed, match=why):
            asyncio.run(golden.bake(ctx, host, route, vm, DIGEST))  # type: ignore[arg-type]
    finally:
        rundir.remove(job)
        jobs.drop(job)
    assert [seen.name(each) for each in seen.machines] == ["alpha"] and not seen.failures
    assert route.gone == [build]


def test_a_build_cut_again_as_its_vm_is_deleted_names_the_vm_it_may_have_left(lab, monkeypatch) -> None:
    """Experiment 64, case 3: the second of two Ctrl-Cs cancels the deletion the first began; the build's own failure is
    still said."""

    async def cut(building):
        task = asyncio.current_task()
        assert task is not None
        task.cancel()
        await asyncio.sleep(0)

    async def failing():
        raise golden.Failed("its system layer did not run whole")

    monkeypatch.setattr(golden._Building, "_discard", cut)
    built = _build(lab, monkeypatch, _select(lab), failing)
    [left] = lab.named(BUILD_PREFIX)
    failed, named = built.said
    assert "its system layer did not run whole" in failed and named == golden.LEFT.format(name=left["name"])


def test_a_cancelled_build_names_its_vm_before_the_deletion_it_may_not_end(lab, monkeypatch) -> None:
    """Review 293, 3: the run waits a few seconds for the deletion, and then ends."""
    said: list[str] = []

    async def discard(building):
        said.extend(text for kind, _, text, _ in building.ctx.events if kind == "report")
        raise asyncio.CancelledError

    monkeypatch.setattr(golden._Building, "_discard", discard)
    _, run, _ = _deploy(lab, monkeypatch, "alpha-two", _stopped)
    [left] = lab.named(BUILD_PREFIX)
    assert said[-1:] == [golden.CUT.format(name=left["name"])], run.events
    assert [text for kind, _, text, _ in run.events if kind == "report"][-1] == golden.STOPPED


def test_a_deploy_stopped_by_a_signal_collects_no_image(lab, monkeypatch) -> None:
    """Review 293, 2: a SIGTERM, a SIGHUP and a run's limit set the run's stop, never its Ctrl-C."""
    collected: list[object] = []

    def stopped(run) -> None:
        run.stopping.set()
        raise golden.Failed("its system layer did not run whole")

    monkeypatch.setattr(golden, "collect", collected.append)
    _, run, _ = _deploy(lab, monkeypatch, "alpha-two", stopped)
    assert collected == [], run.events


def _fails(run) -> None:
    raise golden.Failed("its install did not go well")


def _stopped(run) -> None:
    run.cancelled.set()
    raise asyncio.CancelledError


def _cut(run) -> None:
    """A Ctrl-C that ends layer 1's child: the bake fails of it, and nothing is cancelled (review 271, 6)."""
    run.cancelled.set()
    run.stopping.set()
    raise golden.Failed("its system layer did not run whole")


@pytest.mark.parametrize(
    ("bake", "said", "failed"),
    [
        (_fails, "its install did not go well", False),
        (_stopped, golden.STOPPED, False),
        (_cut, golden.STOPPED, True),
    ],
)
def test_a_build_that_fails_or_is_stopped_is_one_line_and_never_the_deploy_s_status(
    bake, said, failed, lab, monkeypatch
) -> None:
    """With a VM of the deploy that failed, no line says that its VMs are done (review 272, 3)."""
    configures = {"beta-two": _ended("beta-two", "failed")} if failed else None
    status, run, _ = _deploy(lab, monkeypatch, "alpha-two", bake, configures)
    lines = [text for kind, _, text, _ in run.events if kind == "report"]
    assert (status, run.status) == ((2, 2) if failed else (0, 0))
    assert len([line for line in lines if "golden" in line.lower()]) == 1, lines
    assert said in lines[-1] and "done" not in lines[-1] and lab.named(PREFIX, BUILD_PREFIX) == [], lines
    stages = [data.get("outcome") for kind, _, text, data in run.events if (kind, text) == ("stage", deploy.GOLDEN)]
    assert stages == [None, "skipped"]


def test_a_vm_is_configured_with_the_very_options_its_image_was_built_with(lab) -> None:
    """Today's refusal of a clone whose own image options differ has no case here: every option of a golden's key is
    what the same run's configure gives the VM, since no setting is one VM's own."""
    served = wiring.role_variables(lab.host.values, "alpha", image.PARTS)
    made = image.options(lab.host.values)
    both = {name: value for role in image.PARTS for name, value in made[role].items() if name in served}
    assert both and both == {name: served[name] for name in both}
    assert system.PASSWORDLESS not in both


def test_the_chain_alone_builds_and_collects_and_golden_images_are_on_in_these_tests_alone() -> None:
    """No --only form and no create reaches a build: of the engine's modules, deploy.py's _golden alone calls build,
    collect and leftovers, and the chain alone calls it; beside deploy, only the controller's jobs of
    lib/claude_vm/control/job/images.py call them, which this scan of engine/ does not read. And no other test turns
    golden images on by golden.SETTING, as tests/unit/test_golden.py holds of the setting's own name."""
    engine = REPO / "lib" / "claude_vm" / "engine"
    trees = {path.name: ast.parse(path.read_text()) for path in sorted(engine.glob("*.py")) if path.name != "golden.py"}
    calling = set()
    for name, tree in trees.items():
        for function in ast.walk(tree):
            if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for node in ast.walk(function):
                if isinstance(node, ast.Attribute) and ast.unparse(node) in (
                    "golden.build",
                    "golden.collect",
                    "golden.leftovers",
                ):
                    calling.add((name, function.name, node.attr))
                if isinstance(node, ast.Name) and node.id == "_golden":
                    calling.add((name, function.name, node.id))
    links = {("deploy.py", "_golden", called) for called in ("build", "collect", "leftovers")}
    assert calling == {*links, ("deploy.py", "chain", "_golden")}
    on = {path.name for path in (REPO / "tests").rglob("*.py") if "golden.SETTING" in path.read_text()}
    assert on == {
        "test_aw_engine_golden.py",
        "test_aw_deploy.py",
        "test_aw_fleet_deploy.py",
        "test_control_images.py",
        "test_control_opening.py",
        "test_control_verbs.py",
    }


def test_an_aged_owned_is_stopped_only_on_the_way_to_its_deletion() -> None:
    """aged() is reached from engine/fleet.py, which passes it through, and golden.py alone, whose one stop is
    _delete's, which deletes after it, in whichever form a client's method is reached (called, or handed to
    _Building.call): no other road stops an image its age judged. And no sentence golden.py fails with names a module
    (review 150's 5)."""
    lib = REPO / "lib" / "claude_vm"

    def named(tree: ast.AST, name: str) -> bool:
        return any(
            getattr(node, "attr", getattr(node, "id", None)) == name
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute | ast.Name)
        )

    trees = {str(path.relative_to(lib)): ast.parse(path.read_text()) for path in sorted(lib.rglob("*.py"))}
    assert [name for name, tree in trees.items() if named(tree, "aged")] == ["engine/fleet.py", "engine/golden.py"]
    kinds = (ast.FunctionDef, ast.AsyncFunctionDef)
    functions = [each for each in ast.walk(trees["engine/golden.py"]) if isinstance(each, kinds)]
    stopping = [function.name for function in functions if named(function, "stop")]
    assert stopping == ["_delete"] and named(next(f for f in functions if f.name == "_delete"), "delete")
    failing = [
        node
        for node in ast.walk(trees["engine/golden.py"])
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Failed"
    ]
    said = [each.value for node in failing for each in ast.walk(node) if isinstance(each, ast.Constant)]
    assert failing and [each for each in said if ".py" in str(each)] == []
