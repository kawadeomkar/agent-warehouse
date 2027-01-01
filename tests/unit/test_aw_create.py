"""A VM made by the new engine: lib/claude_vm/engine/create.py, and deploy's handler, lib/claude_vm/engine/deploy.py
(card G3; docs/architecture/engine/4-engine.md §16.4).

Without the fake: the one decision, need_configuration, by its cases and reading no ownership; the settings call's keys,
2.x's "Apply hardware and cloud-init settings" (the proxmox_vm role's present.yml), with ciupgrade only under its
opt-in, the console password only where the vault holds one, the memory's minimum by today's rule and the parts a sized
VM keeps on a repair; the one reader of a size, so that 16g and 16G are one value and a refusal says no value typed; a
new VM's cores and memory, the run's or the settings', held to its node's CPU threads and memory and its disk not, and a
node whose status cannot be read said; the first-use mode named in engine/ by step 8 alone; a lock another run holds
refused by cli/main.py in Held's sentence, with exit status 1; the route's and the host's repr holding nothing of the
run's values; the console password read from the vault; a clone whose answer was lost settled, with a stand-in client,
before anything is cloned again, and its VM failed where the token cannot read its VMID.

On a whole fleet folder (tests/unit/fleet_fixture.py) against the fake Proxmox (tests/molecule/fake_pve_api.py), the
engine's token held to its table of privileges, the fake's template given this engine's record and made a member of the
pool, and each VM a run makes a stand-in machine (tests/unit/aw_machine.py): its SMBIOS UUID queued for the next clone
and its guest agent reporting the machine's address, so the run reaches the stand-in and takes its key at first use. Two
VMs made in one run, each cloned in full onto the fleet's storage into the pool, recorded, labelled, set, resized,
started, its key filed under its identity; then a second run that sends nothing but GETs. A VM no key and no console
password would reach, and a template with no cloud-init drive, refused before anything is sent; a VMID another's guest
took asked for again, the guest left as it was; a clone whose answer was lost sent once, the token reading every VM or
the pool's alone; a start that failed, a resize or a start refused at its call, each resumed by the next run, and a
running VM resumed never started again; a clone left in its first form refused to every later run, saying to delete it;
a Ctrl-C during the clone held until it lands and is recorded; a Ctrl-C during the agent's wait ending the VM stopped in
the job's record, and one while the settings call's answer is held (the fake's hold) sending nothing after it, the next
run resizing the VM (the first checkpoint's findings 1 and 2); a Ctrl-C during the resize's own read, and during the
read before the start, sending neither, and a second Ctrl-C or a SIGTERM at the agent's wait ending the VM stopped all
the same, by the ladder's end (review 83's findings 1 and 2); a VM with a console password and no key made; a stopped VM
left stopped, and started with --start; a label Proxmox refused at the create given by a later run, said where refused
again; a new VM larger than the fake's node refused before anything is sent, and one made where the node's status could
not be read, said; a size given at the create recorded in capital form, refused for the VM once it exists and kept on a
repair, which never resizes and refuses a larger disk; --repos given, added to, and refused for a VM that follows the
setting; --push on kept in the record at the create, alone or beside --repos, and --push off alone taking it back
on the VM once it exists.

A clone a run that was lost sent (card G24, experiment 6's T-9): the clone's VMID in the job's record before its call is
sent, its UPID once it answers; a run killed with SIGKILL before its clone's call answered, and after, its clone slowed
so that it still runs, under either scope, and one whose clone ended before the next run: the next deploy of the name
waits for it where it runs, adopts it in its first form and goes on, never sending a second clone nor taking it for a
VM outside the pool, Proxmox's placeholder never read as a record; one whose clone ended failed lets the create go on as
new; a lost job older than the clone's deadline, of another name or another host, and a job that runs or has ended,
passed over; a copy (a clone sent with no description, carrying the template's record) refused, a lost job naming it or
not, and changed in nothing; a first form past 8192 characters refused before anything is sent; every clone the engine
sends carrying the first form (a scan of the fake's calls.log).
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import dataclasses
import functools
import json
import os
import signal
import subprocess
import threading
import time
import urllib.parse
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from aw_kit import aw_at_a_terminal, run_aw
from aw_machine import SSH_FOLDER, Machine, interfaces, machine, ssh_stand_in
from fleet_fixture import STORAGE, Template, pinned, whole_fleet
from harness import ENGINE_POOL, ENGINE_TOKEN, REPO, _pve, _pve_requests, engine_grant, fake_fleet
from pki import proxmox_pki

from claude_vm import proxmox
from claude_vm.cli import dispatch
from claude_vm.cli.main import main
from claude_vm.engine import create, fleet, routes, template
from claude_vm.engine.record import Record
from claude_vm.fleet import hosts, opened, overrides, paths, sealed, secrets, vaultkey
from claude_vm.guest import wiring
from claude_vm.hosts.model import Request
from claude_vm.pve import answers, pin
from claude_vm.pve import record as block
from claude_vm.pve.client import DEADLINES, Denied, Exists, Proxmox
from claude_vm.pve.client import Refused as Answered
from claude_vm.runs import detached, locks
from claude_vm.runs import job as jobs
from claude_vm.schema.words import EXITS, Line
from claude_vm.secret import Secret
from claude_vm.ssh import connections, runner
from claude_vm.vendors.transport import Unknown

CREATE = REPO / "lib" / "claude_vm" / "engine" / "create.py"
# The fake's template, and the VMIDs its next clones take: the lowest free from its floor (9003 is a container).
TEMPLATE = 9000
FIRST, SECOND = 9001, 9002
# fake_fleet's VM alpha, a VM of today's outside the pool, and the fake's container: VMIDs a clone is refused.
ALPHA, CONTAINER = 9010, 9003
# The image's digest a build records, which a comparison never reads.
DIGEST = "3f9a0c1e7b2d4a58" * 4
# The key this computer offers, as ~/.ssh/id_ed25519.pub holds it: vm_ssh_public_keys' default.
KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGtlc3Qta2V5LW9mLXRoZS10ZXN0cy1vd24tbWFkZS11cA test@aw"
PASSWORD = "console-password-of-the-test"
# A digest of a configuration, as Proxmox gives one.
CONFIG_DIGEST = "0123456789abcdef0123456789abcdef01234567"


def _settings(**changes: object) -> dict[str, object]:
    """Every setting's value for a run against the host lab in this test's own home, its route pinned first, with
    changes over them."""
    pinned("lab")
    resolved = overrides.resolve(paths.home(REPO), "lab")
    return {**{name: found.value for name, found in resolved.items()}, **changes}


def _config(**values: object) -> answers.VmConfig:
    """A VM's configuration as the client reads one."""
    return answers.config({"digest": CONFIG_DIGEST, **values}, "pve", FIRST, "net0")


def _record(**fields: object) -> Record:
    made = {"kind": "vm", "uuid": "9a0e1c2d-3b4f-4a5b-8c6d-7e8f90a1b2c4", "name": "delta", "stage": "unfinished"}
    return Record(**{**made, **fields})


# ---------------------------------------------------------------- the one decision ----


def test_need_configuration_is_today_s_rule_from_the_record_and_the_configuration() -> None:
    finished = _record(stage="unfinished", provisioned=True)
    set_up = _config(ciuser="dev")
    assert create.need_configuration(finished, set_up) is False
    # Each road on which it is needed: no cloud-init user, no record, the first form, not provisioned, a repair.
    assert create.need_configuration(finished, _config()) is True
    assert create.need_configuration(None, set_up) is True
    assert create.need_configuration(_record(uuid="", stage="cloning", job="0123456789abcdef"), set_up) is True
    assert create.need_configuration(_record(stage="unfinished"), set_up) is True
    assert create.need_configuration(finished, set_up, True) is True
    # Only True repairs; a stage past unfinished is no reason by itself.
    assert create.need_configuration(finished, set_up, "yes") is False
    assert create.need_configuration(_record(stage="finished", provisioned=True), set_up) is False
    with pytest.raises(TypeError):
        create.need_configuration(finished, {"ciuser": "dev"})
    with pytest.raises(TypeError):
        create.need_configuration({"provisioned": "yes"}, set_up)


class _States:
    """A client whose VM reads as each of states says, read after read, the last again after them."""

    def __init__(self, *states: str) -> None:
        self.states, self.reads = states, 0

    def current(self, node: str, vmid: int) -> SimpleNamespace:
        self.reads += 1
        return SimpleNamespace(status=self.states[min(self.reads, len(self.states)) - 1])


class _Addressed(Exception):
    """The address's read, which comes once the VM was started."""


@pytest.mark.parametrize(
    ("found", "force", "states", "created", "kept", "reads", "done", "ends"),
    [
        (None, False, ("stopped",), False, True, 1, [], create.Failed),
        (_record(provisioned=True), True, ("stopped",), False, True, 1, [], create.Failed),
        (None, False, ("running", "stopped"), False, True, 2, ["settings"], create.Failed),
        (None, False, ("stopped",), True, True, 1, ["settings", "start"], _Addressed),
        (None, False, ("stopped",), False, False, 1, ["settings", "start"], _Addressed),
        (_record(provisioned=True), False, ("stopped",), False, True, 1, [], None),
    ],
)
def test_a_run_that_keeps_stopped_vms_stopped_starts_none_it_did_not_create_a_repair_or_one_not_provisioned_either(
    monkeypatch, found, force, states, created, kept, reads, done, ends
) -> None:
    """Review 685's H1 and M1 (§16.11): a controller's run no person approved (Plan.kept_stopped) fails a stopped VM
    its provision would start (not provisioned, or a repair), read before the settings call and again before the start
    (stopped between them), naming deploy --start; a VM the run created, or a run that keeps none, starts it; one with
    nothing to configure is left stopped and said (LEFT_STOPPED, review 688's L3)."""
    from claude_vm.schema.words import Line

    reported: list[str] = []
    monkeypatch.setattr(create.report, "say", lambda run, key, matter, text, line: reported.append(text))
    monkeypatch.setattr(create, "configuration", lambda host, target: _config(ciuser="dev"))
    client = _States(*states)
    values = {"proxmox_vm_force_update": force, "vm_label": "aw", "vm_automation_user": ""}
    host = SimpleNamespace(client=client, host_flag="", values={k: SimpleNamespace(value=v) for k, v in values.items()})
    target = SimpleNamespace(record=found, node="pve", vmid=FIRST, owned=SimpleNamespace(identity="id-delta"))
    asked = {"names": ["delta"], "set": ["proxmox_vm_force_update=true"]} if force else {}
    plan = create.Plan(asked=asked, kept_stopped=kept)
    ctx = SimpleNamespace(emit=lambda *_, **__: None)
    making = create.Making(ctx, host, UNSTOPPED, plan, None, "delta", "delta")  # type: ignore[arg-type]
    making.target, making.created, making.label_asked = target, created, True  # type: ignore[assignment]
    ran: list[str] = []

    async def did(name: str, *_: object) -> None:
        ran.append(name)

    async def addressed() -> None:
        raise _Addressed

    making._room = functools.partial(did, "room")  # type: ignore[method-assign]
    making._fits = lambda *_: None  # type: ignore[method-assign]
    making._claim = functools.partial(did, "claim")  # type: ignore[method-assign]
    making._configure = functools.partial(did, "settings")  # type: ignore[method-assign]
    making._start = functools.partial(did, "start")  # type: ignore[method-assign]
    making._address = addressed  # type: ignore[method-assign]
    if ends is None:
        asyncio.run(making._converge())
        assert making.ended_as == "left stopped" and len(reported) == 1
        assert reported[0].startswith(f'VM "delta" (VMID {FIRST}) already exists and is stopped')
        assert ran == [] and client.reads == reads
        return
    with pytest.raises(ends) as failed:
        asyncio.run(making._converge())
    assert [name for name in ran if name in ("settings", "start")] == done and client.reads == reads
    if ends is create.Failed:
        line = Line("deploy", {"names": ["delta"], "start": True}, host_flag="")
        sentence = create.said(create.KEPT_STOPPED, {"name": "delta", "vmid": FIRST, "line": line})
        assert str(failed.value.sentence).startswith(sentence)
        assert ("proxmox_vm_force_update" in failed.value.sentence) == force


def test_need_configuration_reads_no_ownership() -> None:
    [function] = [
        node
        for node in ast.walk(ast.parse(CREATE.read_text()))
        if isinstance(node, ast.FunctionDef) and node.name == "need_configuration"
    ]
    names = {node.id for node in ast.walk(function) if isinstance(node, ast.Name)}
    names |= {node.attr for node in ast.walk(function) if isinstance(node, ast.Attribute)}
    assert {"owned", "Owned", "ownership", "refusal", "owner", "Refused"} & names == set(), names


def test_no_runner_call_of_the_engine_but_step_8_s_takes_the_first_use_mode() -> None:
    """The first-use mode (a Target taken through first_use, or one whose first_use is read) is named in engine/ only
    by create.py's step 8, the Route's method that hands it out, golden.py's bake, whose build VM's key is taken into
    the run's scratch file and never filed (card E18), deploy.py's _first, a listed machine's key shown (J8), and
    routes.Filing's take, a controller's job's, whose first use's key its key holder files (card L59)."""
    allowed = {("create.py", "_key"), ("routes.py", "first_use"), ("golden.py", "bake"), ("deploy.py", "_first")}
    allowed.add(("routes.py", "take"))
    found = set()
    for path in sorted((REPO / "lib" / "claude_vm" / "engine").glob("*.py")):
        tree = ast.parse(path.read_text())
        for function in [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]:
            for node in ast.walk(function):
                named = (
                    (isinstance(node, ast.Attribute) and node.attr == "first_use")
                    or (isinstance(node, ast.Name) and node.id == "first_use")
                    or (isinstance(node, ast.keyword) and node.arg == "first_use")
                )
                if named:
                    found.add((path.name, function.name))
    assert found - allowed == set(), found
    assert ("create.py", "_key") in found


# ---------------------------------------------------------------- a clone whose answer was lost ----

JOB = "0123456789abcdef"


class _Reads:
    """A client that answers the token's privileges on /vms, the cluster's listing and one VM's configuration, read
    after read, as a lost clone's VMID reads: VM.Audit held there or not, listed or not, its configuration's lock and
    its notes, or the error its read raises."""

    def __init__(
        self, listed: bool, configs: list[tuple[str | None, str]], audit: bool = True, refused: Exception | None = None
    ) -> None:
        self.listed, self.configs, self.audit, self.refused = listed, configs, audit, refused
        self.read = self.lists = 0

    def permissions(self, path: str) -> SimpleNamespace:
        assert path == fleet.EVERY_VM
        return SimpleNamespace(privileges={fleet.AUDIT: 1} if self.audit else {})

    def resources(self, kind: str) -> list:
        self.lists += 1
        return [SimpleNamespace(vmid=FIRST, node="pve")] if self.listed else []

    def config(self, node: str, vmid: int, nic: str) -> SimpleNamespace:
        if self.refused is not None:
            raise self.refused
        lock, notes = self.configs[min(self.read, len(self.configs) - 1)]
        self.read += 1
        return SimpleNamespace(lock=lock, description=notes)


# A route that kept no stop, for a VM's steps that reach no machine.
UNSTOPPED = SimpleNamespace(stopped="")


def _settling(client: _Reads) -> create.Making:
    ctx = SimpleNamespace(job=SimpleNamespace(id=JOB), cancelled=threading.Event())
    host = SimpleNamespace(client=client, nic="net0", pool=ENGINE_POOL)
    return create.Making(ctx, host, None, create.Plan(), None, "delta", "stand-in")


def _first_form(job: str) -> str:
    return block.render("", Record(kind=fleet.KIND, name="delta", stage="cloning", job=job).fields())


def test_a_clone_whose_answer_was_lost_is_settled_before_anything_is_cloned_again(monkeypatch) -> None:
    monkeypatch.setattr(create, "PAUSE", 0.0)
    # Nothing at the VMID once the listing's lag is past: nothing of this run's is there, and a VMID is asked again.
    monkeypatch.setattr(create, "LISTING_LAG", -1.0)
    assert asyncio.run(_settling(_Reads(False, [(None, "")]))._settle(FIRST)) is None
    # Read while its clone's lock holds it, with no notes yet; then this run's first form: landed, with no task to own
    # it by, so the VM fails with the way out, and nothing is cloned again.
    landed = _Reads(True, [(fleet.CLONING, ""), (fleet.CLONING, ""), (None, _first_form(JOB))])
    with pytest.raises(create.Failed) as failed:
        asyncio.run(_settling(landed)._settle(FIRST))
    assert f"VMID {FIRST}" in failed.value.sentence and "delete that VM in Proxmox" in failed.value.sentence
    assert landed.read == 3
    # Another run's clone, or another guest: not this run's, and a VMID is asked again.
    assert asyncio.run(_settling(_Reads(True, [(None, _first_form("fedcba9876543210"))]))._settle(FIRST)) is None
    # A lock that holds past the settling time: failed, saying so.
    monkeypatch.setattr(create, "SETTLING", -1.0)
    with pytest.raises(create.Failed) as failed:
        asyncio.run(_settling(_Reads(True, [(fleet.CLONING, "")]))._settle(FIRST))
    assert "still being cloned" in failed.value.sentence


def test_a_lost_clone_the_token_cannot_read_fails_its_vm_and_is_never_cloned_again(monkeypatch) -> None:
    # A clone joins the pool only once its task ends: a token that may read no VM outside the pool never sees it while
    # it runs, so nothing there would be taken for nothing, and the VM fails at once, the listing never read (review
    # 66's finding 1).
    monkeypatch.setattr(create, "PAUSE", 0.0)
    unseen = _Reads(False, [(None, "")], audit=False)
    with pytest.raises(create.Failed) as failed:
        asyncio.run(_settling(unseen)._settle(FIRST))
    said = failed.value.sentence
    assert said.startswith(f"delta: Proxmox's answer to its clone at VMID {FIRST} was lost, and the token may not read")
    assert "VM.Audit on /vms, proxmox_audit_scope: pool" in said and "nothing more is cloned" in said
    assert "delete that VM in Proxmox where it is delta, then run this again" in said
    assert (unseen.lists, unseen.read) == (0, 0)
    # Listed, but its configuration refused: failed the same way, naming why.
    refused = _Reads(True, [(None, "")], refused=Denied(403, f"GET nodes/pve/qemu/{FIRST}/config"))
    with pytest.raises(create.Failed) as failed:
        asyncio.run(_settling(refused)._settle(FIRST))
    assert "its configuration could not be read (Proxmox refused the token" in failed.value.sentence
    assert "nothing more is cloned" in failed.value.sentence


# ---------------------------------------------------------------- the settings call ----


# The keys 2.x's settings call sent Proxmox, as the proxmox_vm role's "Apply hardware and cloud-init settings" gave them
# (gone with card K25): its parameters but the module's own (where and as which VM, update) and the notes and tags,
# which the record and the label write in calls of their own; ipconfig's keys, and the module's plural names as the API
# names them.
TODAY_S_KEYS = {
    *("cores", "memory", "balloon", "onboot", "agent", "ciuser", "cipassword", "sshkeys", "ipconfig0", "nameserver"),
    "searchdomain",
}


def test_the_settings_call_sends_today_s_keys_and_ciupgrade_only_under_its_opt_in(home) -> None:
    every = _settings(
        vm_ssh_public_keys=[KEY, KEY.replace("test@aw", "other@aw")],
        vm_nameservers=["192.0.2.53", "192.0.2.54"],
        vm_searchdomain="lab.example",
        vm_first_boot_upgrade=False,
    )
    sent = create.settings_call(every, create.Size(), Secret(PASSWORD))
    assert set(sent) == TODAY_S_KEYS | {"ciupgrade"}
    assert sent["ciupgrade"] == 0 and sent["nameserver"] == "192.0.2.53 192.0.2.54"
    assert sent["searchdomain"] == "lab.example" and sent["sshkeys"].splitlines() == every["vm_ssh_public_keys"]
    assert (sent["onboot"], sent["agent"], sent["ciuser"], sent["ipconfig0"]) == (1, "enabled=1", "dev", "ip=dhcp")
    assert isinstance(sent["cipassword"], Secret) and sent["cipassword"].reveal() == PASSWORD
    # The defaults: no password, no nameserver or search domain, the first boot's upgrade as cloud-init has it.
    plain = create.settings_call(_settings(vm_ssh_public_keys=[KEY]), create.Size(), None)
    assert set(plain) == {"onboot", "agent", "ciuser", "ipconfig0", "sshkeys", "cores", "memory", "balloon"}
    # A password and no key: made, as today.
    assert "sshkeys" not in create.settings_call(_settings(vm_ssh_public_keys=[]), create.Size(), Secret(PASSWORD))
    with pytest.raises(TypeError):
        create.settings_call(_settings(), create.Size(), PASSWORD)


def test_a_vm_made_at_a_controller_takes_the_host_s_own_keys_beside_vm_ssh_public_keys_and_is_reached_by_them(
    home,
) -> None:
    """Card L81: the settings call puts the host's own keys (fleet.Host.keys, the fleet key's line at a controller)
    after vm_ssh_public_keys' in a new VM's first boot's keys, each once, a key already listed under another comment
    skipped by fingerprint (review 711's L2); create.reachable counts them, so a host with no key of
    vm_ssh_public_keys' and no console password is refused only where it has none of its own either."""
    body = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEw4MTogdGhlIGZsZWV0IGtleSBvZiBhIHRlc3QuLi4u"
    fleet_line = f"{body} agent-warehouse:fleet=f1ee7:controller=c0c0"
    alone = create.settings_call(_settings(vm_ssh_public_keys=[]), create.Size(), None, keys=(fleet_line,))
    assert alone["sshkeys"].splitlines() == [fleet_line] and "cipassword" not in alone
    both = create.settings_call(_settings(vm_ssh_public_keys=[KEY]), create.Size(), None, keys=(fleet_line, KEY))
    assert both["sshkeys"].splitlines() == [KEY, fleet_line]
    mine = create.settings_call(_settings(vm_ssh_public_keys=[f"{body} mine"]), create.Size(), None, keys=(fleet_line,))
    assert mine["sshkeys"].splitlines() == [f"{body} mine"]
    settings = {name: overrides.Value(name, value, overrides.DEFAULT) for name, value in _settings().items()}
    settings["vm_ssh_public_keys"] = overrides.Value("vm_ssh_public_keys", [], overrides.DEFAULT)
    bare = SimpleNamespace(values=settings, password=None, keys=())
    with pytest.raises(fleet.Refused, match="^The VM would be unreachable"):
        create.reachable(cast("fleet.Host", bare))
    create.reachable(cast("fleet.Host", SimpleNamespace(values=settings, password=None, keys=(fleet_line,))))


def test_the_memory_s_minimum_is_today_s_and_a_sized_vm_keeps_its_size_on_a_repair(home) -> None:
    fixed = _settings(vm_memory_mb=4096, vm_memory_min_mb=4096, vm_cores=2)
    assert {key: create.settings_call(fixed, create.Size(), None)[key] for key in ("cores", "memory", "balloon")} == {
        "cores": 2,
        "memory": 4096,
        "balloon": 4096,
    }
    # A ballooning minimum below the setting's memory: kept under a size given, never above it.
    ballooning = _settings(vm_memory_mb=4096, vm_memory_min_mb=1024)
    given = create.settings_call(ballooning, create.Size.read(4, "8g"), None)
    assert (given["cores"], given["memory"], given["balloon"]) == (4, 8192, 1024)
    assert create.settings_call(fixed, create.Size.read(None, "8G"), None)["balloon"] == 8192
    # The parts a VM created with a size of its own keeps, each the run does not give; none for one never sized.
    sized = _record(provisioned=True, cores=4, memory="8G", disk="64G")
    assert create.kept_size(sized, create.Size()) == ("cores", "memory", "disk")
    assert create.kept_size(sized, create.Size.read(6)) == ("memory", "disk")
    assert create.kept_size(_record(provisioned=True), create.Size()) == ()
    assert create.kept_size(None, create.Size()) == ()
    kept = create.settings_call(fixed, create.Size(), None, create.kept_size(sized, create.Size()))
    assert {"cores", "memory", "balloon"} & set(kept) == set()


# ---------------------------------------------------------------- the one reader of a size ----


def test_a_size_is_read_by_one_reader_into_its_capital_form(home) -> None:
    assert overrides.capital("memory", "16g") == overrides.capital("memory", "16G") == "16G"
    assert overrides.capital("memory", "4096") == "4096" and overrides.capital("disk", "1t") == "1T"
    assert (overrides.mebibytes("16g"), overrides.mebibytes("512M"), overrides.mebibytes("512")) == (16384, 512, 512)
    assert create.Size.read("4", "8g", "64g") == create.Size.read(4, "8G", "64G") == create.Size(4, "8G", "64G")
    assert create.Size.read().given is False and create.Size.read(None, None, "40G").given is True
    # A refusal says the pattern's words, never the value typed.
    for kind, typed in (("memory", "16 GB"), ("disk", "0G"), ("disk", "-4G"), ("memory", "lots")):
        with pytest.raises(ValueError) as refused:
            overrides.capital(kind, typed)
        assert typed not in str(refused.value)
    for cores in ("0", "x", True, 1000):
        with pytest.raises(ValueError):
            create.Size.read(cores)
    # A size setting is read by the same reader: given as 40g, it is 40G.
    pinned("lab")
    given = overrides.run_values(("vm_disk_size=40g",), secrets=(), environ=os.environ)
    assert overrides.resolve(paths.home(REPO), "lab", given)["vm_disk_size"].value == "40G"


# ---------------------------------------------------------------- a new VM held to its node ----

GIB = 1024**3
# The fake's node (fake_pve_api.py's NODE_STATS): 16 CPU threads and 64 GiB of memory.
NODE = answers.node_status({"cpuinfo": {"cpus": 16}, "memory": {"total": 64 * GIB, "used": 24 * GIB}}, "pve")
CAPACITY = Line("status", {"only": "capacity"}, host_flag="")
HAS = "64.0 GiB of memory: a VM of"
SETTINGS = {"vm_cores": 2, "vm_memory_mb": 4096}


@pytest.mark.parametrize(
    ("size", "settings", "vm"),
    [
        (create.Size(), {}, ""),
        (create.Size.read(16, "64g"), {}, ""),
        (create.Size.read(2, None, "9T"), {}, ""),
        (create.Size.read(17), {}, f"{HAS} 17 cores and 4.0 GiB"),
        (create.Size.read(None, "65g"), {}, f"{HAS} 2 cores and 65.0 GiB"),
        (create.Size(), {"vm_cores": 32}, f"{HAS} 32 cores and 4.0 GiB"),
        (create.Size(), {"vm_memory_mb": 64 * 1024 + 1}, "65536 MiB of memory: a VM of 2 cores and 65537 MiB"),
    ],
)
def test_a_new_vm_s_cores_and_memory_are_held_to_its_node_s_and_its_disk_is_not(size, settings, vm) -> None:
    """Review 403, L8: the two memories in MiB where in GiB they would read the same."""
    refused = create.too_large("delta", size, {**SETTINGS, **settings}, NODE, CAPACITY)
    if not vm:
        assert refused == ""
        return
    assert refused.startswith(f"delta: pve has 16 CPU threads and {vm} could never start"), refused
    assert refused.endswith("none was created. aw status --only capacity says what it holds and what is free."), refused


def test_a_part_a_repair_keeps_is_never_held_to_the_node_and_is_said_as_the_vm_has_it() -> None:
    has = {"cores": 64, "memory": 2048}
    assert create.too_large("delta", create.Size(), SETTINGS, NODE, CAPACITY, kept=("cores",), has=has) == ""
    larger = create.Size.read(None, "65g")
    refused = create.too_large("delta", larger, SETTINGS, NODE, CAPACITY, kept=("cores",), has=has)
    assert f"{HAS} 64 cores and 65.0 GiB could never start" in refused, refused


def test_a_node_whose_status_cannot_be_read_or_gives_no_figures_is_said_and_held_to_nothing() -> None:
    def host(answer: object) -> SimpleNamespace:
        def node_status(node: str) -> answers.NodeStatus:
            if isinstance(answer, Exception):
                raise answer
            assert isinstance(answer, answers.NodeStatus) and node == "pve"
            return answer

        return SimpleNamespace(client=SimpleNamespace(node_status=node_status))

    assert create.node_room(host(NODE), "pve") == (NODE, "")
    unread = "pve's CPU threads and memory could not be read, so no size this run gives a VM is held to them: "
    for answer in (Denied(403, "GET /nodes/pve/status"), Unknown("the node's status went unanswered")):
        found, why = create.node_room(host(answer), "pve")
        assert found is None and why.startswith(unread), why
    blank = answers.node_status({"cpuinfo": {}, "memory": {"total": 64 * GIB}}, "pve")
    assert create.node_room(host(blank), "pve") == (None, unread + create.NODE_UNSAID)


def test_a_node_two_vms_ask_for_at_once_is_read_once_and_said_unread_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fault FC, Rooms.of's lock taken out: two VMs of one node, each asking as its size is decided, read it twice,
    and a refused first read lets the second VM's size through unheld."""
    reads: list[str] = []
    said: list[str] = []

    def node_room(host: object, node: str) -> tuple[None, str]:
        reads.append(node)
        time.sleep(0.05)
        return None, f"{node} unread"

    monkeypatch.setattr(create, "node_room", node_room)
    monkeypatch.setattr(create.report, "say", lambda run, machine, matter, text, line: said.append(text))

    async def both() -> list[answers.NodeStatus | None]:
        rooms = create.Rooms(SimpleNamespace(), SimpleNamespace())  # type: ignore[arg-type]
        return await asyncio.gather(rooms.of("pve"), rooms.of("pve"))

    assert asyncio.run(both()) == [None, None]
    assert (reads, said) == (["pve"], ["pve unread"])


# ---------------------------------------------------------------- a lock another run holds ----


def test_a_lock_another_run_holds_is_refused_by_main_in_its_own_sentence(monkeypatch, capsys) -> None:
    from claude_vm.runs import locks

    sentence = "error: delta is held by job 0123456789abcdef (aw deploy delta), since 10:00: aw cancel 0123456789abcdef"

    def holding(*args, **kwargs):
        raise locks.Held(sentence, "machine", "0123456789abcdef")

    monkeypatch.setattr(dispatch, "dispatch", holding)
    assert main([str(REPO / "tools" / "aw"), "deploy", "delta", "--only", "provision"]) == EXITS["refused"] == 1
    said = capsys.readouterr()
    assert (said.out, said.err) == ("", sentence + "\n")

    # Any other error is raised as it is.
    def failing(*args, **kwargs):
        raise RuntimeError("not a lock")

    monkeypatch.setattr(dispatch, "dispatch", failing)
    with pytest.raises(RuntimeError):
        main([str(REPO / "tools" / "aw"), "deploy", "delta", "--only", "provision"])


# ---------------------------------------------------------------- what a repr may hold ----


def test_the_route_and_the_host_keep_the_run_s_values_and_environment_out_of_their_repr() -> None:
    hidden = {field.name for field in dataclasses.fields(routes.Route) if not field.repr}
    assert {"values", "environ"} <= hidden
    held = {field.name for field in dataclasses.fields(opened.Host) if not field.repr}
    assert {"values", "tokens", "password"} <= held


# ---------------------------------------------------------------- against the fake ----


def _mac(vmid: int) -> str:
    """The MAC the fake gives a VM it makes at vmid (tests/molecule/fake_pve_api.py's mac_for)."""
    return f"BC:24:11:{vmid // 65536 % 256:02X}:{vmid // 256 % 256:02X}:{vmid % 256:02X}"


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


@dataclasses.dataclass
class Made:
    """The fake at base, its state in directory, the fleet's home, and the stand-in machines under root, at which each
    VM a run creates is reached."""

    base: str
    directory: Path
    home: Path
    root: Path
    machines: list[Machine] = dataclasses.field(default_factory=list)

    def stand_in(self, name: str, vmid: int) -> Machine:
        """A stand-in machine that the VM the next clone makes, at vmid, is: its SMBIOS UUID queued for that clone and
        its guest agent reporting the machine's address on the card the fake gives vmid. Clones take the queue in the
        order of their VMIDs, which the runs ask for under one section."""
        made_machine = machine(self.root, name)
        _pve(self.base, "PUT", "fake/clone-uuid", uuid=made_machine.uuid)
        result = json.dumps(interfaces(_mac(vmid), made_machine.address))
        _pve(self.base, "PUT", "fake/agent-answer", vmid=vmid, result=result)
        self.machines.append(made_machine)
        ssh_stand_in(self.root, self.machines)
        return made_machine

    def deploy(self, *words: str) -> subprocess.CompletedProcess[str]:
        """aw deploy <words> --only provision, as a person runs it, the stand-in ssh first on its PATH."""
        folder = self.root / SSH_FOLDER
        folder.mkdir(parents=True, exist_ok=True)
        return run_aw("deploy", *words, "--only", "provision", home=self.home, first_on_path=(folder,), timeout=180)

    def config(self, vmid: int) -> dict:
        return _pve(self.base, "GET", f"nodes/pve/qemu/{vmid}/config")["data"]

    def record(self, vmid: int) -> Record:
        return Record.of(block.parse(self.config(vmid).get("description", "")) or {})

    def status(self, vmid: int) -> str:
        return _pve(self.base, "GET", f"nodes/pve/qemu/{vmid}/status/current")["data"]["status"]

    def sent(self) -> list[dict]:
        """Every request the engine's client sent the fake, in order: a line the fake is still writing, read torn while
        a run goes on (card G39), is not one yet."""
        return [entry for entry in _pve_requests(self.directory) if entry["agent"] == pin.USER_AGENT]

    def writes(self, since: int = 0) -> list[dict]:
        return [entry for entry in self.sent()[since:] if entry["method"] != "GET"]

    def filed(self) -> list[str]:
        """The lines of the product's known-hosts file in the fleet's home."""
        path = self.home / ".ssh" / "agent-warehouse.known_hosts"
        return path.read_text().splitlines() if path.exists() else []

    def listed(self) -> dict[int, dict]:
        """The cluster's listing of guests, by VMID, as the fake's own token reads it."""
        return {int(entry["vmid"]): entry for entry in _pve(self.base, "GET", "cluster/resources", type="vm")["data"]}

    def members(self) -> set[int]:
        return {vmid for vmid, entry in self.listed().items() if entry.get("pool") == ENGINE_POOL}


def _built(base: str) -> None:
    """The fake's template given this engine's record, as its build writes it, and made a member of the pool: the
    template this version builds, which a VM is cloned from."""
    settings = {name: found.value for name, found in overrides.resolve(paths.home(REPO), "pve").items()}
    wanted = template.wanted(settings)
    config = _pve(base, "GET", f"nodes/pve/qemu/{TEMPLATE}/config")["data"]
    made = Record(
        kind="template",
        uuid=proxmox.smbios_uuid(config),
        build=template.BUILD,
        image=DIGEST,
        image_url=str(wanted["image"]),
        packages=tuple(str(wanted["packages"]).split(",")),
    )
    notes = block.render(config.get("description", ""), made.fields())
    _pve(base, "PUT", f"nodes/pve/qemu/{TEMPLATE}/config", description=notes)
    _pve(base, "PUT", "pools", poolid=ENGINE_POOL, vms=str(TEMPLATE))


# Made again on each worker that needs it, joining no group: the folder of the fleet whole_fleet copies.
EACH_WORKER = {"worker_fleet"}


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet whole_fleet copies for this module's tests on this worker: a folder of its own, empty until the first
    test that asks makes the fleet there (fleet_fixture.Template)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


def _making(home: Path, tmp_path: Path, pki: dict, every_vm: bool, template: Template | None) -> Iterator[Made]:
    directory = tmp_path / "fake"
    directory.mkdir()
    for base in fake_fleet(directory, engine=True, certificate=(pki["cert"], pki["key"]), enforce=True):
        _pve(base, "PUT", "fake/agent-ready-after", polls=0)
        whole_fleet(home, base, directory, pki, template=template)
        if every_vm:
            engine_grant(base, "/vms", "VM.Audit")
        else:
            _pve(base, "PUT", "fake/pool-scope", token=ENGINE_TOKEN, pool=ENGINE_POOL)
        engine_grant(base, f"/storage/{STORAGE}", "Datastore.AllocateSpace,Datastore.Audit")
        engine_grant(base, "/sdn/zones/localnetwork/vmbr0", "SDN.Use")
        engine_grant(base, "/nodes/pve", "Sys.Audit")
        _built(base)
        (home / ".ssh").mkdir(exist_ok=True)
        (home / ".ssh" / "id_ed25519.pub").write_text(KEY + "\n")
        yield Made(base, directory, home, tmp_path / "machines")


@pytest.fixture
def made(home, tmp_path, pki, worker_fleet):
    """A whole fleet against the fake, the engine's token held to its table: VM.Audit on /vms and the storage's
    privileges granted as init grants them, the template this version builds in the pool, this computer's key in its
    home, and the guests' agents answering at once."""
    yield from _making(home, tmp_path, pki, True, worker_fleet)


@pytest.fixture
def pooled(home, tmp_path, pki, worker_fleet):
    """The same fleet under proxmox_audit_scope: pool: the token granted nothing on /vms, so that it sees the pool's
    members alone, its listing too."""
    yield from _making(home, tmp_path, pki, False, worker_fleet)


def _ok(ran: subprocess.CompletedProcess[str], status: int = 0) -> None:
    assert ran.returncode == status, f"exit {ran.returncode}\n--- stdout\n{ran.stdout}\n--- stderr\n{ran.stderr}"


def _an_agent_s(made: Made, name: str, *words: str) -> tuple[dict, str]:
    """aw deploy <name> --only provision, a --set for each of words, as the agents' server starts it, run to its end:
    its job's record and its log."""
    folder = made.root / SSH_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    server = "0123456789abcdef"
    line = ("deploy", name, "--only", "provision", "--detach", *(part for word in words for part in ("--set", word)))
    ran = run_aw(*line, home=made.home, env={detached.SERVER: server}, first_on_path=(folder,), timeout=180)
    _ok(ran)
    job = jobs.find(paths.jobs_dir(paths.home(REPO)), ran.stdout.splitlines()[0])
    assert job is not None, ran.stdout
    end = time.monotonic() + 180
    while jobs.lock_held(job) and time.monotonic() < end:
        time.sleep(0.2)
    record = job.read()
    assert record["starter"] == {"kind": "mcp", "server": server}, record
    assert record["inputs"] == {"names": [name]}, record
    return record, Path(record["log"]).read_text()


def _by_an_agent(made: Made, *words: str) -> None:
    record, log = _an_agent_s(made, "delta", "deploy_sign_in=false", *words)
    assert record.get("outcome") == "succeeded", (record, log[-3000:])


def test_a_vm_the_agents_server_s_detached_run_makes_carries_the_agent_s_mark(made) -> None:
    # Card I3: the mark is the job's starter's, mcp only where the agents' server named itself to the detached run.
    # Review L6-1's H2: a VM an agent's run makes keeps what that run switched off.
    # Card L13: vpn=none among them, for the VM it makes alone: on one that is there, whoever made it, the run is
    # refused before anything changes, but where the VM keeps it already, as a deploy run again finds its own.
    made.stand_in("one", FIRST)
    _by_an_agent(made, "vpn=none")
    assert (made.record(FIRST).made_by_agent, made.record(FIRST).switched_off) == (True, ("deploy_sign_in", "vpn"))
    _by_an_agent(made, "vpn=none")
    made.stand_in("two", SECOND)
    _ok(made.deploy("echo"))
    sent = len(made.writes())
    record, log = _an_agent_s(made, "echo", "vpn=none")
    assert record.get("outcome") != "succeeded" and len(made.writes()) == sent, record
    assert "echo: already there, and set vpn=none is for a VM the run creates alone" in " ".join(log.split()), log


def test_a_detached_run_whose_key_file_others_can_read_is_refused_by_its_starter_and_makes_no_job(made) -> None:
    # Experiment 44's P1 (card C18): the key's place and mode held before the run says it is under way, so that the
    # starter says the refusal, exit 1, and no job is made.
    key, jobs_dir = paths.key_file(paths.home(REPO)), paths.jobs_dir(paths.home(REPO))
    assert key.is_file()
    before = [each.id for each in jobs.listed(jobs_dir)]
    key.chmod(0o644)
    ran = run_aw("deploy", "delta", "--only", "provision", "--detach", home=made.home, timeout=180)
    assert (ran.returncode, ran.stdout) == (EXITS["refused"], ""), ran
    assert f"error: the key file {key} is open to other accounts (its mode is 0644)" in ran.stderr, ran.stderr
    assert [each.id for each in jobs.listed(jobs_dir)] == before
    # Review 310's low: init opens the vault in its run, as deploy does, and is checked as it is.
    ran = run_aw("init", "--no-prompt", "--detach", home=made.home, timeout=180)
    assert (ran.returncode, ran.stdout) == (EXITS["refused"], ""), ran
    assert f"error: the key file {key} is open to other accounts (its mode is 0644)" in ran.stderr, ran.stderr
    assert [each.id for each in jobs.listed(jobs_dir)] == before


def test_two_vms_are_made_in_one_run_and_a_second_run_sends_nothing_but_gets(made) -> None:
    first, second = made.stand_in("one", FIRST), made.stand_in("two", SECOND)
    _ok(made.deploy("delta", "echo"))
    names = {}
    for vmid, stand_in in ((FIRST, first), (SECOND, second)):
        config, found = made.config(vmid), made.record(vmid)
        names[found.name] = vmid
        # Its record: the run's, its identity's UUID, provisioned, no size of its own, no list of its own, no push,
        # its GitHub App token reading alone (L29d), and no agent's mark, which only an agent's run writes (card I).
        assert (found.kind, found.uuid, found.stage, found.provisioned) == ("vm", stand_in.uuid, "unfinished", True)
        assert (found.cores, found.memory, found.disk, found.repositories, found.push, found.made_by_agent) == (
            None,
            "",
            "",
            None,
            False,
            False,
        )
        assert found.switched_off == ()
        # The run's line on it, cleared at its end (card G22: tests/unit/test_aw_claims.py).
        assert found.job == ""
        # Its label, and today's settings: the cloud-init user, this computer's key, DHCP, the start at boot, the
        # agent, the settings' cores and memory; the disk grown to vm_disk_size; no password, which the vault lacks.
        assert "agent-warehouse" in proxmox.proxmox_tags(config.get("tags", ""))
        assert (config["ciuser"], urllib.parse.unquote(config["sshkeys"]).strip()) == ("dev", KEY)
        assert (config["ipconfig0"], str(config["onboot"]), config["agent"]) == ("ip=dhcp", "1", "enabled=1")
        assert (int(config["cores"]), int(config["memory"]), int(config["balloon"])) == (2, 4096, 4096)
        assert "size=32G" in config["scsi0"] and "cipassword" not in config and "ciupgrade" not in config
        assert made.status(vmid) == "running"
        # Its key taken at first use and filed under its identity.
        assert stand_in.line in made.filed()
    assert sorted(names) == ["delta", "echo"] and made.members() >= {FIRST, SECOND}
    # Each a full clone of the template onto the fleet's storage, into the pool, with the record's first form.
    clones = [entry for entry in made.sent() if entry["path"].endswith(f"/qemu/{TEMPLATE}/clone")]
    assert sorted(int(entry["params"]["newid"]) for entry in clones) == [FIRST, SECOND]
    for entry in clones:
        params = entry["params"]
        assert (str(params["full"]), params["storage"], params["pool"]) == ("1", STORAGE, ENGINE_POOL)
        fields = block.parse(params["description"]) or {}
        assert (fields.get("kind"), fields.get("stage"), fields.get("uuid")) == ("vm", "cloning", None)
    sent = len(made.sent())
    filed = made.filed()
    _ok(made.deploy("delta", "echo"))
    assert made.writes(sent) == [] and len(made.sent()) > sent
    assert made.filed() == filed


def test_a_person_s_capital_tag_its_template_passes_on_is_sent_back_as_it_was_beside_the_label(made) -> None:
    """Review 186's medium 2: a person's tag with a capital, which a case-sensitive tag style keeps and a clone takes
    from its template, is sent back as it was beside the label, never a ValueError; the label alone is the engine's
    lowercase tag."""
    _pve(made.base, "PUT", f"nodes/pve/qemu/{TEMPLATE}/config", tags="Prod", **{"fake-verbatim-tags": 1})
    made.stand_in("one", FIRST)
    _ok(made.deploy("delta"))
    tags = [
        entry["params"]["tags"]
        for entry in made.sent()
        if entry["path"].endswith(f"/qemu/{FIRST}/config") and "tags" in entry["params"]
    ]
    assert tags == ["Prod,agent-warehouse"], tags


def test_a_label_proxmox_refused_at_the_create_is_given_by_a_later_run_and_said_where_refused_again(made) -> None:
    """Review 396: only the create wrote the label, so a VM whose label Proxmox refused (no User Tag Access) was
    finished by the next run and never labelled. A later run labels a VM that lacks it, nothing else of its tags
    changed. Review 403, M4: refused at the create, it is said and the VM made, the label asked once a run."""
    _pve(made.base, "PUT", f"nodes/pve/qemu/{TEMPLATE}/config", tags="Prod", **{"fake-verbatim-tags": 1})
    made.stand_in("one", FIRST)
    refused = {"suffix": f"qemu/{FIRST}/config", "methods": "PUT", "param": "tags"}
    for _ in range(2):
        _pve(made.base, "PUT", "fake/refuse", **refused)
        ran = made.deploy("delta")
        _ok(ran)
        assert "delta is not labelled agent-warehouse in Proxmox" in _said(ran)
        assert "Each later bare deploy or --only provision asks for the label again." in _said(ran)
        assert made.record(FIRST).provisioned and made.config(FIRST)["tags"] == "Prod"
    sent = len(made.sent())
    _ok(made.deploy("delta"))
    tags = [entry["params"]["tags"] for entry in made.writes(sent) if "tags" in entry["params"]]
    assert tags == ["Prod,agent-warehouse"], tags


def test_a_vm_no_key_and_no_password_would_reach_is_refused_before_anything_is_sent(made) -> None:
    (made.home / ".ssh" / "id_ed25519.pub").unlink()
    sent = len(made.sent())
    ran = made.deploy("delta")
    _ok(ran, 1)
    assert "The VM would be unreachable: set vm_ssh_public_keys" in ran.stderr
    assert made.writes(sent) == []


async def _nothing(*_: object) -> None:
    return None


class _FirstUse:
    """A route of the test's own for step 8: the VM's one Target, a first use of it, and no master; and the answers its
    first use's runs are given, in turn, the last again and again, with the time each was asked."""

    def __init__(self, answers: list[runner.Result]) -> None:
        self.asked: list[float] = []
        self.answers = answers

    async def take(self, first: object) -> connections.Master:
        self.asked.append(time.monotonic())
        answer = self.answers[min(len(self.asked), len(self.answers)) - 1]
        return connections.Master(isinstance(answer, runner.Done), False, getattr(answer, "said", ""))

    async def targets(self, machines: list) -> list:
        return [SimpleNamespace(known_hosts=Path("/nonexistent/known_hosts"))]

    async def first_use(self, base: object) -> SimpleNamespace:
        return SimpleNamespace(first_use=True, known_hosts=Path("/nonexistent/first"))

    async def ensure(self, base: object) -> None:
        return None


def _first_use(route: _FirstUse) -> create.Making:
    ctx = SimpleNamespace(job=SimpleNamespace(id=JOB), emit=lambda *_, **__: None)
    state = SimpleNamespace(state=Path("/nonexistent"))
    host = SimpleNamespace(environ={}, home=state, host_flag="", vault_key=None, unvaulted="", values={}, held=None)
    making = create.Making(ctx, host, route, create.Plan(), None, "delta", "stand-in")  # type: ignore[arg-type]
    making.target = SimpleNamespace(record=None, identity="agent-warehouse-b38")  # type: ignore[assignment]
    return making


REFUSED = runner.Unreachable("dev@192.0.2.38: Permission denied (publickey).")


def test_a_first_use_refused_while_the_vm_writes_its_keys_is_tried_again_for_its_grace_then_said(monkeypatch) -> None:
    """Review 275's finding 3: a base whose sshd answers before cloud-init has written the account's keys refuses a key
    it takes seconds later, so step 8 alone tries again for GRACE from the first refusal, then says KEY_NOT_TAKEN, long
    before SSHD; configure's and destroy's reaches fail at the first."""
    monkeypatch.setattr(create, "PAUSE", 0.01)
    monkeypatch.setattr(create, "GRACE", 0.3)
    monkeypatch.setattr(create, "SSHD", 30.0)
    monkeypatch.setattr(create.hostkeys, "taken", lambda *_: None)
    monkeypatch.setattr(create.hostkeys, "file", lambda *_: None)
    monkeypatch.setattr(create.Making, "_keyed", _nothing)
    taken = _FirstUse([REFUSED, REFUSED, runner.Done(0, (), "")])
    asyncio.run(_first_use(taken)._key("192.0.2.38"))
    assert len(taken.asked) == 3
    never = _FirstUse([runner.TimedOut((), ""), REFUSED])
    with pytest.raises(create.Failed) as failed:
        asyncio.run(_first_use(never)._key("192.0.2.38"))
    assert failed.value.sentence == runner.KEY_NOT_TAKEN.format(name="delta", address="192.0.2.38") + "."
    assert 0.3 <= never.asked[-1] - never.asked[1] < 5, never.asked


def test_a_template_with_no_cloud_init_drive_is_never_cloned(made) -> None:
    # A template converted by hand from a half-built VM, its cloud-init drive gone: its clones would boot without
    # their user and their keys (review 63, E12's L4).
    _pve(made.base, "PUT", f"nodes/pve/qemu/{TEMPLATE}/config", delete="ide2")
    sent = len(made.sent())
    ran = made.deploy("delta")
    _ok(ran, EXITS["refused"])
    assert f"({TEMPLATE}) has no cloud-init drive, so a VM cloned from it would boot without its user" in ran.stderr
    assert f"(qm destroy {TEMPLATE}) and run aw deploy --only template, which builds it again." in ran.stderr
    assert made.writes(sent) == []


def test_a_vmid_another_guest_took_is_asked_for_again_and_that_guest_left_as_it_was(made) -> None:
    alpha, container = made.config(ALPHA), made.listed()[CONTAINER]
    for taken in (ALPHA, CONTAINER):
        _pve(made.base, "PUT", "fake/nextid-taken", vmid=taken)
    stand_in = made.stand_in("one", FIRST)
    # --push on alone, with no --repos, is kept in the record of the VM the run creates (L29d).
    _ok(made.deploy("delta", "--push", "on"))
    assert (made.record(FIRST).push, made.record(FIRST).repositories) == (True, None)
    clones = [entry for entry in made.sent() if entry["path"].endswith(f"/qemu/{TEMPLATE}/clone")]
    assert [int(entry["params"]["newid"]) for entry in clones] == [ALPHA, CONTAINER, FIRST]
    assert made.config(ALPHA) == alpha
    assert made.listed()[CONTAINER] == container
    assert made.record(FIRST).name == "delta" and made.record(FIRST).provisioned
    assert stand_in.line in made.filed()


@contextlib.asynccontextmanager
async def _open(*_: object, **__: object) -> AsyncIterator[None]:
    """A short section or a shield that holds nothing: a run of _clone in this process, with no job of its own."""
    yield


class _Recorder:
    """A run's job in this process, as _clone writes it: its ID, each clone recorded (runs/job.py's cloning) and each
    taken out (uncloned) and each name kept as sent; fails, the error each write raises once, its VMID's ("vmid") or
    its UPID's ("upid")."""

    def __init__(self, job_id: str, **fails: Exception) -> None:
        self.id = job_id
        self.entries: list[tuple[str, int, str, str]] = []
        self.removed: list[tuple[str, int]] = []
        self.sent: list[str] = []
        self.fails = fails

    def cloning(self, name: str, *, vmid: int, node: str, source: int, upid: str = "") -> None:
        failure = self.fails.pop("upid" if upid else "vmid", None)
        if failure is not None:
            raise failure
        self.entries.append((name, vmid, node, upid))

    def uncloned(self, name: str, vmid: int, *, sent: bool = False) -> None:
        self.removed.append((name, vmid))
        self.sent += [name] if sent else []


@pytest.mark.parametrize("fixture", ["made", "pooled"])
def test_a_clone_whose_answer_was_lost_is_sent_once_under_either_scope(request, monkeypatch, fixture) -> None:
    # The clone sent and its answer lost (the client's Unknown) while its task runs on. A token that may read every VM
    # reads its VMID until the clone lands there in this run's first form, and fails the VM with the way out; one that
    # may read the pool alone, which a clone joins only at its task's end, fails it at once. Never a second clone
    # (review 66's findings 1 and 2).
    fake = request.getfixturevalue(fixture)
    monkeypatch.setattr(create, "PAUSE", 0.05)
    monkeypatch.setattr(create, "LISTING_LAG", 1.0)
    monkeypatch.setattr(locks, "section", _open)
    sent = Proxmox.clone
    recorded = _Recorder(JOB)

    def lost(self: Proxmox, *args: object, **kwargs: object) -> None:
        # The new VMID recorded in the job before the clone is sent, its UPID never, as no answer came.
        assert recorded.entries == [("delta", args[2], args[0], "")], recorded.entries
        sent(self, *args, **kwargs)
        raise Unknown("no answer came")

    monkeypatch.setattr(Proxmox, "clone", lost)
    _pve(fake.base, "PUT", "fake/task-polls", polls=10**6)
    # Under the node's scope the clone lands while its VMID is read; under the pool's it lands once the VM has failed.
    ending = threading.Timer(2.0, _pve, (fake.base, "PUT", "fake/task-end"))
    where = paths.home(REPO)
    try:
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as host:
            values = {name: value.value for name, value in host.values.items()}
            source = template.compare(host.client, values, pool=host.pool, host_flag=host.host_flag)
            ctx = SimpleNamespace(
                job=recorded,
                cancelled=threading.Event(),
                stopping=threading.Event(),
                emit=lambda *_, **__: None,
                shield=_open,
            )
            mine = block.Claim(JOB)
            making = create.Making(ctx, host, UNSTOPPED, create.Plan(), source, "delta", "stand-in", mine=mine)
            if fixture == "made":
                ending.start()
            with pytest.raises(create.Failed) as failed:
                asyncio.run(making._clone())
    finally:
        if ending.is_alive():
            ending.join()
        _pve(fake.base, "PUT", "fake/task-end")
    clones = [entry for entry in fake.sent() if entry["path"].endswith(f"/qemu/{TEMPLATE}/clone")]
    assert [int(entry["params"]["newid"]) for entry in clones] == [FIRST]
    assert recorded.entries == [("delta", FIRST, "pve", "")]
    if fixture == "made":
        assert failed.value.sentence == (
            f"delta's clone landed at VMID {FIRST}, but Proxmox's answer to it was lost, so this run has no task to"
            " own it by: delete that VM in Proxmox, then run this again"
        )
    else:
        assert failed.value.sentence.startswith(f"delta: Proxmox's answer to its clone at VMID {FIRST} was lost")
        assert f"may not read a VM outside the pool {ENGINE_POOL}" in failed.value.sentence
    # The clone landed, in this run's first form, which no later run may own.
    assert fake.record(FIRST).stage == "cloning" and fake.record(FIRST).job == JOB


def test_a_start_that_failed_is_resumed_by_the_next_run(made) -> None:
    stand_in = made.stand_in("one", FIRST)
    _pve(made.base, "PUT", "fake/task-fail", error="start failed: the node is out of memory", type="qmstart")
    ran = made.deploy("delta")
    _ok(ran, EXITS["failed"])
    assert "out of memory" in ran.stdout + ran.stderr
    # A member with its record and its settings, not provisioned, never started, its key not taken.
    found = made.record(FIRST)
    assert (found.name, found.stage, found.provisioned) == ("delta", "unfinished", False)
    assert made.config(FIRST)["ciuser"] == "dev" and made.status(FIRST) == "stopped"
    assert stand_in.line not in made.filed()
    _ok(made.deploy("delta"))
    assert made.record(FIRST).provisioned and made.status(FIRST) == "running"
    assert stand_in.line in made.filed()
    # Resumed, never cloned again.
    assert len([entry for entry in made.sent() if entry["path"].endswith("/clone")]) == 1


@pytest.mark.parametrize(("suffix", "method"), [("resize", "PUT"), ("status/start", "POST")])
def test_a_run_that_failed_at_a_step_is_resumed_from_there_by_the_next(made, suffix, method) -> None:
    stand_in = made.stand_in("one", FIRST)
    _pve(made.base, "PUT", "fake/refuse", suffix=suffix, methods=method)
    _ok(made.deploy("delta"), EXITS["failed"])
    found = made.record(FIRST)
    assert (found.stage, found.provisioned) == ("unfinished", False)
    assert made.config(FIRST)["ciuser"] == "dev" and stand_in.line not in made.filed()
    _ok(made.deploy("delta"))
    assert made.record(FIRST).provisioned and made.status(FIRST) == "running" and stand_in.line in made.filed()
    assert made.config(FIRST)["scsi0"].endswith("size=32G")
    assert len([entry for entry in made.sent() if entry["path"].endswith("/clone")]) == 1


def test_a_running_vm_resumed_before_it_was_provisioned_is_never_started_again(made) -> None:
    # A run that stopped after the start, at the address or the record write after it, leaves a running VM without
    # provisioned: the next run configures it again and starts nothing, which Proxmox would accept and then fail in
    # its task (review 66's finding 6).
    stand_in = made.stand_in("one", FIRST)
    _ok(made.deploy("delta"))
    found, config = made.record(FIRST), made.config(FIRST)
    unprovisioned = dataclasses.replace(found, provisioned=False)
    notes = block.render(config["description"], unprovisioned.fields())
    _pve(made.base, "PUT", f"nodes/pve/qemu/{FIRST}/config", description=notes)
    assert made.record(FIRST).provisioned is False and made.status(FIRST) == "running"
    sent = len(made.sent())
    _ok(made.deploy("delta"))
    writes = made.writes(sent)
    assert [entry for entry in writes if "ciuser" in entry["params"]]
    assert not [entry for entry in writes if entry["path"].endswith("/status/start")]
    assert made.record(FIRST).provisioned and stand_in.line in made.filed()


def test_a_clone_a_run_left_in_its_first_form_is_refused_to_every_later_run(made) -> None:
    made.stand_in("one", FIRST)
    # The record's write after the clone fails: the member keeps the first form, which only that run's job and its
    # clone's task own.
    _pve(made.base, "PUT", "fake/refuse", suffix=f"qemu/{FIRST}/config", methods="PUT")
    _ok(made.deploy("delta"), EXITS["failed"])
    assert (made.record(FIRST).stage, made.record(FIRST).uuid) == ("cloning", "")
    sent = len(made.sent())
    ran = made.deploy("delta")
    _ok(ran, EXITS["refused"])
    assert "delta" in ran.stderr and made.writes(sent) == []
    # Its run has ended, so nothing will write the rest: the refusal says to delete it (review 66's finding 3).
    assert f"Once that run has ended, nothing will: delete VMID {FIRST} in Proxmox, then run this again" in ran.stderr


# ---------------------------------------------------------------- a clone a lost run sent (card G24) ----

PLACEHOLDER = " qmclone temporary file"
UPID = "UPID:pve:00000001:00000000:00000000:qmclone:9000:root@pam:"


def _clones(made: Made) -> list[dict]:
    """Every clone the engine sent the fake, each carrying the record's first form of the VM it names, kind vm at the
    stage cloning, naming no UUID: no clone is ever sent without one, as it would carry its source's notes."""
    clones = [entry for entry in made.sent() if entry["path"].endswith("/clone")]
    for entry in clones:
        params = entry["params"]
        fields = block.parse(params.get("description", "")) or {}
        assert block.first_form(fields) and (fields.get("name"), fields.get("uuid")) == (params["name"], None), entry
    return clones


def _newest() -> jobs.Job | None:
    found = jobs.listed(paths.jobs_dir(paths.home(REPO)))
    return found[0] if found else None


def _clone_entry() -> dict:
    """The newest job's record of its clone of delta ({} for none yet)."""
    newest = _newest()
    entry = (newest.read().get("cloning") or {}).get("delta") if newest is not None else None
    return entry if isinstance(entry, dict) else {}


def _held(state: Path) -> str:
    try:
        return (state / "held").read_text()
    except FileNotFoundError:
        return ""


def _killed(made: Made, reached) -> tuple[jobs.Job, dict]:
    """aw deploy delta --only provision at a terminal, killed with SIGKILL once reached() says so, as a run lost: its
    job, whose state is then lost, and its record of the clone at the kill."""
    folder = made.root / SSH_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    seen: dict[str, dict] = {}

    def act(chunk: bytes, output: bytes, master: int, process: subprocess.Popen) -> None:
        if "entry" not in seen and reached():
            seen["entry"] = _clone_entry()
            os.kill(process.pid, signal.SIGKILL)

    rc, output = aw_at_a_terminal(
        "deploy", "delta", "--only", "provision", home=made.home, first_on_path=(folder,), act=act, poll=0.05
    )
    assert rc == -signal.SIGKILL and "entry" in seen, output.decode(errors="replace")
    job = _newest()
    assert job is not None and jobs.state(job) == "lost"
    return job, seen["entry"]


def _deployed(made: Made, waits: bool) -> tuple[int, str]:
    """aw deploy delta --only provision at a terminal, the lost clone's task ended once the run says, in its text log,
    that it waits for it (waits), else left as it is: its status, and every line of its text log then its output."""
    folder = made.root / SSH_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    ended: list[bool] = []

    def logged() -> str:
        newest = _newest()
        log = newest.read().get("log") if newest is not None else None
        return Path(log).read_text() if isinstance(log, str) and Path(log).exists() else ""

    def act(chunk: bytes, output: bytes, master: int, process: subprocess.Popen) -> None:
        if waits and not ended and "waiting for the clone job" in logged():
            ended.append(True)
            _pve(made.base, "PUT", "fake/task-end")

    rc, output = aw_at_a_terminal(
        "deploy", "delta", "--only", "provision", home=made.home, first_on_path=(folder,), act=act, poll=0.05
    )
    assert bool(ended) == waits, logged()
    return rc, logged() + output.decode(errors="replace")


@pytest.mark.parametrize(
    ("fixture", "kill", "ended"),
    [
        ("made", "after its answer", True),
        ("made", "after its answer", False),
        ("pooled", "after its answer", False),
        ("made", "before its answer", False),
        ("pooled", "before its answer", False),
    ],
)
def test_a_clone_a_lost_run_sent_is_adopted_by_the_next_deploy_and_never_sent_twice(request, fixture, kill, ended):
    """Experiment 6's T-9: a run killed straight after its clone's call answered, the clone's task going on to its end,
    leaves a member that carries its record as sent; the next deploy of the name adopts it (stage unfinished, the VM's
    UUID) and goes on. Killed while the clone still runs - after its call answered, or before, while the fake holds its
    answer - under the node's scope and the pool's: the next deploy waits for that clone, by its UPID or its VMID, as
    the lost job's record names them, adopts it, and never sends a second clone nor refuses it as a VM outside the pool;
    Proxmox's placeholder, the description of a clone in flight, is never read as a record."""
    fake = request.getfixturevalue(fixture)
    stand_in = fake.stand_in("one", FIRST)
    state = fake.directory / "pve"
    _pve(fake.base, "PUT", "fake/task-polls", polls=10**6)
    if kill == "before its answer":
        _pve(fake.base, "PUT", "fake/hold", suffix=f"qemu/{TEMPLATE}/clone", methods="POST")
        try:
            job, entry = _killed(fake, lambda: _held(state).startswith("POST "))
        finally:
            (state / "release").touch()
    else:
        job, entry = _killed(fake, lambda: bool(_clone_entry().get("upid")))
    # The VMID recorded before the call was sent; its UPID only once the call answered.
    assert (entry["vmid"], entry["node"], bool(entry["upid"])) == (FIRST, "pve", kill == "after its answer"), entry
    _pve(fake.base, "PUT", "fake/task-polls", polls=0)
    if kill == "before its answer" and fixture == "made":
        config = fake.config(FIRST)
        assert (config["description"].strip(), config["lock"]) == (PLACEHOLDER.strip(), "clone"), config
        assert block.parse(config["description"]) is None
    if ended:
        _pve(fake.base, "PUT", "fake/task-end")
        found = fake.record(FIRST)
        assert (found.kind, found.stage, found.name, found.uuid) == ("vm", "cloning", "delta", "")
        assert block.job_of(found.job) == job.id and "lock" not in fake.config(FIRST) and FIRST in fake.members()
        # Review 408, L2: a size past its node is refused before the first form is taken up, nothing written on it.
        sent = len(fake.sent())
        ran = fake.deploy("delta", "--cores", "64")
        _ok(ran, EXITS["failed"])
        assert "64 cores and 4.0 GiB could never start there, and it was not given that size" in _said(ran), _said(ran)
        assert fake.writes(sent) == [] and fake.record(FIRST).stage == "cloning"
    else:
        assert FIRST not in fake.members()
    rc, said = _deployed(fake, waits=not ended)
    assert rc == 0, said
    assert f"delta (VMID {FIRST}) was left in its first form by a run that was lost" in said, said
    assert "already exists" not in said and "being cloned" not in said, said
    found = fake.record(FIRST)
    assert (found.uuid, found.stage, found.provisioned) == (stand_in.uuid, "unfinished", True)
    assert stand_in.line in fake.filed()
    assert [int(entry["params"]["newid"]) for entry in _clones(fake)] == [FIRST]


def _started_by(job: jobs.Job, kind: str | None) -> None:
    """job's record as a run of starter kind leaves it, None for one whose record names no starter."""
    kept = json.loads(job.record.read_text())
    kept["starter"] = {} if kind is None else {"kind": kind}
    job.record.write_text(json.dumps(kept))


@pytest.mark.parametrize(
    ("lost", "agent", "then"),
    [
        ("terminal", True, (False, ())),
        (None, True, (False, ())),
        ("mcp", True, (True, ("deploy_sign_in",))),
        ("mcp", False, (False, ())),
    ],
)
def test_a_lost_run_s_clone_is_an_agent_s_vm_only_where_both_runs_were_an_agent_s(made, lost, agent, then) -> None:
    # Review L6-2's L5: an agent's deploy that took up the clone a person's killed run left marked the VM made by an
    # agent and kept the agent's switches on it.
    made.stand_in("one", FIRST)
    _pve(made.base, "PUT", "fake/task-polls", polls=10**6)
    job, _ = _killed(made, lambda: bool(_clone_entry().get("upid")))
    _started_by(job, lost)
    _pve(made.base, "PUT", "fake/task-polls", polls=0)
    _pve(made.base, "PUT", "fake/task-end")
    if agent:
        _by_an_agent(made)
    else:
        _ok(made.deploy("delta"))
    found = made.record(FIRST)
    assert (found.stage, found.provisioned) == ("unfinished", True)
    assert (found.made_by_agent, found.switched_off) == then, found


def test_a_lost_run_s_clone_that_ended_failed_lets_the_create_go_on_as_new(pooled) -> None:
    pooled.stand_in("one", FIRST)
    _pve(pooled.base, "PUT", "fake/task-polls", polls=10**6)
    _pve(pooled.base, "PUT", "fake/task-fail", error="clone failed: the storage is full", type="qmclone")
    job, entry = _killed(pooled, lambda: bool(_clone_entry().get("upid")))
    assert entry["vmid"] == FIRST and entry["upid"]
    _pve(pooled.base, "PUT", "fake/task-polls", polls=0)
    # The second clone takes the VMID the failed one left free, as another stand-in.
    again = pooled.stand_in("two", FIRST)
    rc, said = _deployed(pooled, waits=True)
    assert rc == 0, said
    assert (pooled.record(FIRST).uuid, pooled.record(FIRST).provisioned) == (again.uuid, True)
    assert [int(entry["params"]["newid"]) for entry in _clones(pooled)] == [FIRST, FIRST]
    assert "left in its first form" not in said


def _lost_job(host: str = "pve", age: float = 0.0, outcome: str | None = None, **cloning: dict) -> str:
    """A job of this computer's whose process is gone (no lock held), written by hand as a killed run leaves its
    folder, its record naming host and each clone of cloning by name, recorded age seconds ago: its ID."""
    job_id = os.urandom(8).hex()
    folder = paths.jobs_dir(paths.home(REPO)) / job_id
    folder.mkdir(parents=True)
    at = time.time() - age
    kept = {"upid": "", "node": "pve", "source": TEMPLATE, "at": at}
    entries = {name: {**kept, **entry} for name, entry in cloning.items()}
    record = {"id": job_id, "verb": "deploy", "host": host, "started": time.time() - age, "cloning": entries}
    (folder / "job.json").write_text(json.dumps({**record, **({"outcome": outcome} if outcome else {})}))
    return job_id


def test_only_a_recent_clone_of_the_name_by_a_job_of_this_host_that_no_longer_runs_is_waited_for(made) -> None:
    """A job lost, or ended failed or cancelled, may have left its clone in flight: each is read, and its clone of a
    name to create waited for, within the deadline, or read once past it. One that succeeded or was declined, one that
    runs, one of another name or host, and an entry of no clone's form, a time to come or none among them, or no
    source, are passed over."""
    deadline = DEADLINES["clone"]
    recent = _lost_job(delta={"vmid": FIRST})
    old = _lost_job(age=deadline + 60, delta={"vmid": SECOND})
    _lost_job(echo={"vmid": 9005})
    _lost_job(host="nuc", delta={"vmid": 9006})
    failed = _lost_job(outcome="failed", delta={"vmid": 9007})
    cancelled = _lost_job(outcome="cancelled", delta={"vmid": 9012})
    _lost_job(outcome="succeeded", delta={"vmid": 9013})
    _lost_job(outcome="declined", delta={"vmid": 9014})
    _lost_job(delta={"vmid": "9008"})
    _lost_job(delta={"vmid": 9009, "upid": "no task"})
    _lost_job(delta={"vmid": 9015, "at": time.time() + fleet.SKEW + 600})
    _lost_job(delta={"vmid": 9016, "at": float("inf")})
    _lost_job(delta={"vmid": 9017, "at": float("nan")})
    _lost_job(delta={"vmid": 9019, "source": None})
    stale = _lost_job(age=deadline + 60, delta={"vmid": 9018, "upid": UPID})
    running = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "deploy", "aw deploy delta", "pve", [], {"kind": "terminal"}, True
    )
    running.cloning("delta", vmid=9010, node="pve", source=TEMPLATE)
    where = paths.home(REPO)
    try:
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as host:
            found = fleet.lost_clones(host, ("delta",))
            assert sorted((each.job, each.vmid, each.state) for each in found) == sorted(
                [
                    (recent, FIRST, "lost"),
                    (old, SECOND, "lost"),
                    (failed, 9007, "failed"),
                    (cancelled, 9012, "cancelled"),
                    (stale, 9018, "lost"),
                ]
            )
            asked = fleet.requested(host, ("delta",), create=True, change=True)
            assert asked.new == ("delta",)
            assert sorted((each.job, each.name, each.node, each.vmid, each.upid) for each in asked.lost) == sorted(
                [
                    (recent, "delta", "pve", FIRST, ""),
                    (old, "delta", "pve", SECOND, ""),
                    (failed, "delta", "pve", 9007, ""),
                    (cancelled, "delta", "pve", 9012, ""),
                    (stale, "delta", "pve", 9018, UPID),
                ]
            )
            assert fleet.requested(host, ("echo",), create=True, change=True).lost[0].vmid == 9005
            assert fleet.requested(host, (), change=True).lost == ()
    finally:
        jobs.drop(running)


def _ended_in_flight(pooled: Made, end: str) -> tuple[jobs.Job, dict]:
    """aw deploy delta --only provision ended while its clone still runs: failed, a poll of the clone's task refused, or
    cancelled, a Ctrl-C once the clone's UPID is recorded and a second once the run says it stops. Its job, whose
    state is then end, and its record of the clone."""
    if end == "failed":
        # The node's status is read first, then the clone's task polled (both end /status): the second refused.
        _pve(pooled.base, "PUT", "fake/refuse", suffix="nodes/pve/status", methods="GET")
        _pve(pooled.base, "PUT", "fake/refuse", suffix="/status", methods="GET")
        _ok(pooled.deploy("delta"), EXITS["failed"])
    else:
        folder = pooled.root / SSH_FOLDER
        folder.mkdir(parents=True, exist_ok=True)
        sent: list[int] = []

        def act(chunk: bytes, output: bytes, master: int, process: subprocess.Popen) -> None:
            if not sent and _clone_entry().get("upid"):
                sent.append(1)
                os.kill(process.pid, signal.SIGINT)
            elif len(sent) == 1 and b"aw: stopping" in output:
                sent.append(2)
                os.kill(process.pid, signal.SIGINT)

        rc, output = aw_at_a_terminal(
            "deploy", "delta", "--only", "provision", home=pooled.home, first_on_path=(folder,), act=act, poll=0.05
        )
        assert rc == EXITS["cancelled"] and len(sent) == 2, output.decode(errors="replace")
    job = _newest()
    assert job is not None and jobs.state(job) == end
    return job, _clone_entry()


@pytest.mark.parametrize("end", ["failed", "cancelled"])
def test_a_clone_in_flight_when_its_run_failed_or_was_cancelled_is_waited_for_and_never_sent_twice(pooled, end):
    """Review 182's finding 1: a run that ends failed or cancelled while its clone still runs leaves it in flight,
    which a token of the pool's scope cannot see. The next deploy of the name waits for it by the UPID the ended job
    recorded, never sending a second clone; the clone lands in that job's first form, which no later run may own, and
    is refused with the way out, as one left by a run that failed after its clone is."""
    pooled.stand_in("one", FIRST)
    _pve(pooled.base, "PUT", "fake/task-polls", polls=10**6)
    job, entry = _ended_in_flight(pooled, end)
    assert (entry["vmid"], bool(entry["upid"])) == (FIRST, True) and FIRST not in pooled.members()
    _pve(pooled.base, "PUT", "fake/task-polls", polls=0)
    rc, said = _deployed(pooled, waits=True)
    assert rc == EXITS["refused"], said
    assert f"waiting for the clone job {job.id} sent, whose run {create.ENDED[end]}" in said, said
    assert f"Once that run has ended, nothing will: delete VMID {FIRST} in Proxmox, then run this again" in said, said
    assert [int(each["params"]["newid"]) for each in _clones(pooled)] == [FIRST]
    found = pooled.record(FIRST)
    assert FIRST in pooled.members() and (found.stage, block.job_of(found.job)) == ("cloning", job.id)


@pytest.mark.parametrize("by", ["its VMID", "its UPID"])
def test_a_lost_clone_s_wait_ends_at_its_deadline_and_the_run_is_refused(pooled, by) -> None:
    """The wait for a clone a run that no longer runs recorded ends at its deadline, counted from its recording: with
    no member at its VMID, read until then, or with its task, followed until then and still running, the run is
    refused with the way out, and nothing is sent or written. Set back by hand to 5 seconds from the deadline."""
    near = DEADLINES["clone"] - 5
    if by == "its VMID":
        job_id = _lost_job(age=near, outcome="failed", delta={"vmid": FIRST})
    else:
        pooled.stand_in("one", FIRST)
        _pve(pooled.base, "PUT", "fake/task-polls", polls=10**6)
        job, _ = _killed(pooled, lambda: bool(_clone_entry().get("upid")))
        job_id = job.id
        kept = json.loads((job.folder / "job.json").read_text())
        kept["cloning"]["delta"]["at"] = time.time() - near
        (job.folder / "job.json").write_text(json.dumps(kept))
    sent = len(pooled.sent())
    began = time.monotonic()
    ran = pooled.deploy("delta")
    _ok(ran, EXITS["refused"])
    assert 3.0 < time.monotonic() - began, ran.stderr
    ended = "failed" if by == "its VMID" else "was lost"
    left = f"a run of this computer's, job {job_id}, {ended} while it cloned delta at VMID {FIRST}, and no VM joined"
    assert left in ran.stderr and "within its clone's deadline: nothing was changed" in ran.stderr, ran.stderr
    # Where the run failed with no UPID, as a 5xx refusal leaves it, the sentence says that where none began, nothing is
    # there; a lost run's clone is the next run's to take up (review 187's finding 4).
    if by == "its VMID":
        assert "where no clone began there (one Proxmox refused with a 5xx), nothing is there to delete" in ran.stderr
    else:
        assert "has ended, run this again: the VM it made there, in that run's first form, is taken up" in ran.stderr
        assert "delete" not in ran.stderr.split("deadline: nothing was changed")[1], ran.stderr
    assert pooled.writes(sent) == [] and len(_clones(pooled)) == (0 if by == "its VMID" else 1)
    _pve(pooled.base, "PUT", "fake/task-polls", polls=0)
    _pve(pooled.base, "PUT", "fake/task-end")


def _held_and_killed(fake: Made) -> jobs.Job:
    """A deploy killed while the fake holds its clone's answer, the clone then let go to run on: its job, lost, whose
    record names the clone with no UPID, set back by hand past its deadline."""
    state = fake.directory / "pve"
    _pve(fake.base, "PUT", "fake/task-polls", polls=10**6)
    _pve(fake.base, "PUT", "fake/hold", suffix=f"qemu/{TEMPLATE}/clone", methods="POST")
    try:
        job, entry = _killed(fake, lambda: _held(state).startswith("POST "))
    finally:
        (state / "release").touch()
    assert (entry["vmid"], entry["upid"], entry["source"]) == (FIRST, "", TEMPLATE), entry
    kept = json.loads((job.folder / "job.json").read_text())
    kept["cloning"]["delta"]["at"] = time.time() - DEADLINES["clone"] - 5
    (job.folder / "job.json").write_text(json.dumps(kept))
    return job


@pytest.mark.parametrize("fixture", ["pooled", "made"])
def test_a_clone_with_no_upid_still_running_past_its_deadline_is_never_cloned_over(request, fixture) -> None:
    """Review 187's finding 1: a run killed between its clone's send and its answer leaves no UPID, and its clone may
    outlive the deadline. Past it, the node's running tasks are listed once: this token's own clone of the template,
    begun since the record was written, refuses the run, nothing sent, under the pool's scope as under the node's
    (where the clone under lock is refused as in flight first); once it has ended, the lost run's VM is taken up."""
    fake = request.getfixturevalue(fixture)
    stand_in = fake.stand_in("one", FIRST)
    job = _held_and_killed(fake)
    assert jobs.state(job) == "lost" and FIRST not in fake.members()
    sent = len(fake.sent())
    ran = fake.deploy("delta")
    _ok(ran, EXITS["refused"])
    if fixture == "pooled":
        assert f"job {job.id}, was lost while it cloned delta at VMID {FIRST}" in ran.stderr, ran.stderr
        assert "run this again: the VM it made there, in that run's first form, is taken up" in ran.stderr
        listed = [each for each in fake.sent()[sent:] if each["path"].endswith("/nodes/pve/tasks")]
        assert [each["params"] for each in listed] == [
            {"source": "active", "typefilter": "qmclone", "vmid": str(TEMPLATE)}
        ], listed
    else:
        assert f'A VM named "delta" (VMID {FIRST}) is being cloned' in ran.stderr, ran.stderr
    assert fake.writes(sent) == [] and [int(each["params"]["newid"]) for each in _clones(fake)] == [FIRST]
    _pve(fake.base, "PUT", "fake/task-polls", polls=0)
    _pve(fake.base, "PUT", "fake/task-end")
    _ok(fake.deploy("delta"))
    assert (fake.record(FIRST).uuid, fake.record(FIRST).provisioned) == (stand_in.uuid, True)
    assert [int(each["params"]["newid"]) for each in _clones(fake)] == [FIRST]


@pytest.mark.parametrize("listing", ["none running", "another token's", "refused"])
def test_a_no_upid_entry_past_its_deadline_with_no_clone_of_this_token_s_running_is_passed_over(pooled, listing):
    """Past the deadline, an entry with no UPID whose listing shows no clone of the template by this token - none
    running, or only another token's - is passed over, and the VM made; a listing that fails refuses the run, saying
    why, nothing sent."""
    if listing == "another token's":
        # Before the stand-in, whose UUID the next clone takes.
        _pve(pooled.base, "PUT", "fake/task-polls", polls=10**6)
        _pve(pooled.base, "POST", f"nodes/pve/qemu/{TEMPLATE}/clone", newid=9005, name="other", full=1)
        _pve(pooled.base, "PUT", "fake/task-polls", polls=0)
    stand_in = pooled.stand_in("one", FIRST)
    _lost_job(age=DEADLINES["clone"] + 60, delta={"vmid": SECOND})
    if listing == "refused":
        _pve(pooled.base, "PUT", "fake/refuse", suffix="nodes/pve/tasks", methods="GET")
    sent = len(pooled.sent())
    ran = pooled.deploy("delta")
    if listing == "refused":
        _ok(ran, EXITS["refused"])
        assert f"delta (VMID {SECOND}): the clones running on pve could not be listed" in ran.stderr, ran.stderr
        assert pooled.writes(sent) == []
        return
    _ok(ran)
    assert (pooled.record(FIRST).uuid, pooled.record(FIRST).provisioned) == (stand_in.uuid, True)
    assert [int(each["params"]["newid"]) for each in _clones(pooled) if each["params"]["name"] == "delta"] == [FIRST]


def test_only_a_clone_begun_since_the_record_less_the_skew_refuses_the_run(made, monkeypatch) -> None:
    """The token's own clones of the source the listing gives refuse the run only where one began no earlier than the
    record's time less SKEW: one begun before was another run's."""
    at = time.time() - DEADLINES["clone"] - 60
    lost = fleet.Lost(JOB, "delta", "pve", FIRST, "", at, "failed", TEMPLATE)
    ctx = SimpleNamespace(emit=lambda *_, **__: None, cancelled=threading.Event(), stopping=threading.Event())
    where = paths.home(REPO)
    for start, refused in ((at - fleet.SKEW - 5, False), (at - fleet.SKEW + 5, True), (time.time(), True)):
        running = answers.Running("pve", UPID, "qmclone", str(TEMPLATE), "root@pam", "", int(start))
        monkeypatch.setattr(Proxmox, "clones_running", lambda *_, running=running: (running,))
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as host:
            if refused:
                with pytest.raises(fleet.Refused, match=f"VMID {FIRST}, and no VM joined the pool"):
                    asyncio.run(create._waited(ctx, host, lost))
            else:
                asyncio.run(create._waited(ctx, host, lost))


def test_the_token_s_running_clones_are_its_own_alone(made) -> None:
    # Another token's clone of the template runs; the engine's token lists its own alone, as Proxmox lists them, and
    # leaves out every other one where it holds Sys.Audit on the node, which lists them all.
    engine_grant(made.base, "/nodes/pve", "Sys.Audit")
    _pve(made.base, "PUT", "fake/task-polls", polls=10**6)
    _pve(made.base, "POST", f"nodes/pve/qemu/{TEMPLATE}/clone", newid=9005, name="other", full=1)
    where = paths.home(REPO)
    try:
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as host:
            listed = _pve(made.base, "GET", "nodes/pve/tasks", source="active")["data"]
            assert [each["id"] for each in listed] == [str(TEMPLATE)], listed
            assert host.client.clones_running("pve", TEMPLATE) == ()
            mine = host.client.clone("pve", TEMPLATE, 9006, "echo", ENGINE_POOL, description=_first_form(JOB))
            [found] = host.client.clones_running("pve", TEMPLATE)
            assert (found.upid, found.type, found.id) == (mine.upid, "qmclone", str(TEMPLATE))
            assert host.client.clones_running("pve", 9006) == ()
    finally:
        _pve(made.base, "PUT", "fake/task-polls", polls=0)
        _pve(made.base, "PUT", "fake/task-end")


def test_a_clone_in_flight_at_a_vmid_a_record_past_its_deadline_names_is_refused_as_one(made) -> None:
    """Review 187's finding 2: _outside lets a clone under lock pass only at a VMID a record within its deadline names.
    Past it, another clone of the name in flight there, under the node's scope, is refused as one, nothing sent, though
    the record's own task has long ended."""
    _pve(made.base, "PUT", "fake/task-polls", polls=10**6)
    _pve(made.base, "POST", f"nodes/pve/qemu/{TEMPLATE}/clone", newid=FIRST, name="delta", pool=ENGINE_POOL, full=1)
    _lost_job(age=DEADLINES["clone"] + 60, delta={"vmid": FIRST, "upid": UPID})
    sent = len(made.sent())
    ran = made.deploy("delta")
    _ok(ran, EXITS["refused"])
    assert f'A VM named "delta" (VMID {FIRST}) is being cloned' in ran.stderr, ran.stderr
    assert made.writes(sent) == []
    _pve(made.base, "PUT", "fake/task-polls", polls=0)
    _pve(made.base, "PUT", "fake/task-end")


@contextlib.contextmanager
def _in_process(recorded: _Recorder) -> Iterator[tuple[create.Making, list[tuple]]]:
    """A Making of delta in this process, its job recorded: it and every event it emits."""
    emitted: list[tuple] = []
    where = paths.home(REPO)
    with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as host:
        values = {name: value.value for name, value in host.values.items()}
        source = template.compare(host.client, values, pool=host.pool, host_flag=host.host_flag)
        ctx = SimpleNamespace(
            job=recorded,
            cancelled=threading.Event(),
            stopping=threading.Event(),
            emit=lambda *args, **_: emitted.append(args),
            shield=_open,
        )
        making = create.Making(ctx, host, UNSTOPPED, create.Plan(), source, "delta", "stand-in", mine=block.Claim(JOB))
        yield making, emitted


def test_a_clone_whose_task_found_its_vmid_taken_keeps_its_name_as_sent(made, monkeypatch) -> None:
    """Review 600's L1: a clone sent whose task then found its VMID taken (Exists at the follow) is taken out of the
    job's record with its name kept as one a clone was sent for, as is the next clone's once its end is seen."""
    monkeypatch.setattr(locks, "section", _open)
    made.stand_in("one", FIRST)
    made.stand_in("two", FIRST + 1)
    followed = Proxmox.follow
    seen: list[int] = []

    def taken(
        self: Proxmox, task: answers.Task, deadline: float | None = None, stop: threading.Event | None = None
    ) -> object:
        seen.append(task.vmid)
        ended = followed(self, task, deadline, stop)
        if len(seen) == 1:
            # Another's guest at that VMID, as Proxmox's task would find it.
            _pve(made.base, "PUT", f"nodes/pve/qemu/{task.vmid}/config", name="another")
            raise Exists(task.vmid)
        return ended

    monkeypatch.setattr(Proxmox, "follow", taken)
    recorded = _Recorder(JOB)
    with _in_process(recorded) as (making, _):
        asyncio.run(making._clone())
    assert seen[0] == FIRST and len(seen) == 2 and recorded.removed == [("delta", FIRST), ("delta", seen[1])]
    assert recorded.sent == ["delta", "delta"]


def test_a_clone_whose_vmid_cannot_be_recorded_is_never_sent(made, monkeypatch) -> None:
    # Review 182's finding 6: the run's job record cannot be written: a sentence, never a traceback, nothing sent.
    monkeypatch.setattr(locks, "section", _open)
    made.stand_in("one", FIRST)
    recorded = _Recorder(JOB, vmid=OSError(28, "No space left on device"))
    with _in_process(recorded) as (making, _), pytest.raises(create.Failed) as failed:
        asyncio.run(making._made())
    assert failed.value.sentence == (
        "delta: this run's job record could not be written ([Errno 28] No space left on device), and a clone it does"
        " not record could not be found by the next run were this one to end before it: nothing was cloned."
    )
    assert _clones(made) == [] and recorded.entries == []


def test_a_clone_the_job_holding_the_run_cannot_record_is_never_sent_nor_kept_in_the_run_s_record(
    made, monkeypatch, tmp_path
) -> None:
    """Review 735's M2 and L1: the record of the job that holds the run (a controller job's, which heeds each clone's
    write) cannot be written. The run's cloning raises it, nothing is sent, the run's record no longer holds the clone,
    and the sentence names the record that failed."""
    monkeypatch.setattr(locks, "section", _open)
    made.stand_in("one", FIRST)
    job = jobs.create(tmp_path / "jobs", "deploy", "deploy delta", "pve", ["delta"], {"kind": "detach"}, False)

    def unwritten() -> None:
        raise OSError(28, "No space left on device")

    job.heed(unwritten)
    try:
        with pytest.raises(OSError, match="No space left"):
            job.cloning("echo", vmid=FIRST + 50, node="pve", source=9000)
        with _in_process(job) as (making, _), pytest.raises(create.Failed) as failed:  # type: ignore[arg-type]
            asyncio.run(making._made())
        left = job.read()
    finally:
        jobs.drop(job)
    assert failed.value.sentence == (
        "delta: the record of the job that holds this run could not be written ([Errno 28] No space left on device),"
        " and a clone it does not record could not be found by the next run were this one to end before it: nothing"
        " was cloned."
    )
    assert _clones(made) == [] and set(left.get("cloning") or {}) == {"echo"}


@pytest.mark.parametrize("error", ["OSError", "Gone"])
def test_a_clone_whose_upid_cannot_be_recorded_is_followed_and_recorded_on_the_vm(made, monkeypatch, error) -> None:
    """Review 182's finding 6: the clone is sent; its UPID's write is said, and the run goes on as ever. Where the
    record is there, the VMID written before is what a later run finds the clone by; where it is gone, none can
    (review 185's finding 4). The clone's end seen and its VM recorded, the entry is taken out."""
    monkeypatch.setattr(locks, "section", _open)
    stand_in = made.stand_in("one", FIRST)
    if error == "OSError":
        failure: Exception = OSError(28, "No space left on device")
        expected = f"the clone at VMID {FIRST} was sent, and its task could not be written into this run's job record"
    else:
        failure = jobs.Gone("job 0123456789abcdef has no folder: it was dropped")
        expected = f"the clone at VMID {FIRST} was sent, and this run's job record is gone"
    recorded = _Recorder(JOB, upid=failure)
    with _in_process(recorded) as (making, emitted):
        asyncio.run(making._clone())
    assert recorded.entries == [("delta", FIRST, "pve", "")] and recorded.removed == [("delta", FIRST)]
    assert recorded.sent == ["delta"]
    found = made.record(FIRST)
    assert (found.stage, found.uuid) == ("unfinished", stand_in.uuid)
    reports = [args[2] for args in emitted if args[0] == "report"]
    assert [each for each in reports if expected in each], reports
    assert error == "OSError" or not [each for each in reports if "the record keeps its VMID" in each], reports


@pytest.mark.parametrize("ends", ["well", "failed"])
def test_a_clone_whose_end_the_run_saw_is_taken_out_of_its_job_record(made, ends) -> None:
    """Review 185's finding 1: only a clone whose end no run saw is left in a record, to be read past its deadline.
    Review 598's H1 (P2): its name is kept as one a clone was sent for (`sent`), whatever its end, which a controller's
    job record of the run counts on the agents' cap (test_control_verbs.py)."""
    stand_in = made.stand_in("one", FIRST)
    if ends == "failed":
        _pve(made.base, "PUT", "fake/task-fail", error="clone failed: the storage is full", type="qmclone")
    _ok(made.deploy("delta"), EXITS["failed"] if ends == "failed" else 0)
    record = _last_job()
    assert (record["cloning"], record["sent"]) == ({}, ["delta"])
    if ends == "well":
        assert made.record(FIRST).uuid == stand_in.uuid


@pytest.mark.parametrize("end", ["lost", "failed"])
def test_a_clone_still_running_past_its_deadline_is_never_cloned_over(pooled, end) -> None:
    """Review 185's finding 1: a run whose follow of its clone timed out at the deadline ends failed with the clone
    still running, as a lost run's long clone outlives it. Past the deadline, the clone's task, as the record keeps
    it, is read once: while it runs, the next deploy under the pool's scope is refused and sends nothing; once it has
    ended, the VM it made is adopted where the run was lost, or refused with the way out where it failed."""
    stand_in = pooled.stand_in("one", FIRST)
    _pve(pooled.base, "PUT", "fake/task-polls", polls=10**6)
    job, _ = _killed(pooled, lambda: bool(_clone_entry().get("upid")))
    kept = json.loads((job.folder / "job.json").read_text())
    kept["cloning"]["delta"]["at"] = time.time() - DEADLINES["clone"] - 5
    if end == "failed":
        kept |= {"outcome": "failed", "exit": EXITS["failed"], "ended": time.time()}
    (job.folder / "job.json").write_text(json.dumps(kept))
    assert jobs.state(job) == end
    sent = len(pooled.sent())
    ran = pooled.deploy("delta")
    _ok(ran, EXITS["refused"])
    assert f"VMID {FIRST}, and no VM joined the pool {ENGINE_POOL} there within its clone's deadline" in ran.stderr
    way = "run this again: the VM it made there" if end == "lost" else "delete that VM in Proxmox where it is delta"
    assert way in ran.stderr and "5xx" not in ran.stderr, ran.stderr
    assert pooled.writes(sent) == [] and [int(each["params"]["newid"]) for each in _clones(pooled)] == [FIRST]
    _pve(pooled.base, "PUT", "fake/task-polls", polls=0)
    _pve(pooled.base, "PUT", "fake/task-end")
    ran = pooled.deploy("delta")
    if end == "lost":
        _ok(ran)
        assert (pooled.record(FIRST).uuid, pooled.record(FIRST).provisioned) == (stand_in.uuid, True)
    else:
        _ok(ran, EXITS["refused"])
        assert f"Once that run has ended, nothing will: delete VMID {FIRST} in Proxmox" in ran.stderr, ran.stderr
    assert [int(each["params"]["newid"]) for each in _clones(pooled)] == [FIRST]


@pytest.mark.parametrize(("answer", "kept"), [("Exists", False), ("403", False), ("400", False), ("500", True)])
def test_a_clone_proxmox_refused_is_taken_out_of_the_job_record_but_where_its_answer_may_hide_one(
    made, monkeypatch, answer, kept
) -> None:
    """A clone Proxmox refused - its VMID taken, or a refusal of the request - made nothing, so it is taken out of
    the job's record, and no later run waits for it; a 5xx, which may come once a clone has begun, is kept."""
    monkeypatch.setattr(locks, "section", _open)
    made.stand_in("one", FIRST)
    sent = Proxmox.clone
    asked: list[int] = []

    def refused(self: Proxmox, *args: object, **kwargs: object) -> object:
        asked.append(1)
        if len(asked) > 1:
            return sent(self, *args, **kwargs)
        if answer == "Exists":
            raise Exists(f"VMID {args[2]} is taken")
        if answer == "403":
            raise Denied(403, "the clone")
        raise Answered(int(answer), "the node is busy", "the clone")

    monkeypatch.setattr(Proxmox, "clone", refused)
    recorded = _Recorder(JOB)
    with _in_process(recorded) as (making, _):
        if answer == "Exists":
            asyncio.run(making._clone())
        else:
            with pytest.raises(create.Failed):
                asyncio.run(making._made())
    # Review 600's L1: a refusal keeps no name as sent, the second clone's seen end does; a 5xx's entry stays.
    assert recorded.sent == (["delta"] if answer == "Exists" else [])
    if answer == "Exists":
        # Taken out once refused, and again once the second clone's end was seen and its VM recorded.
        assert recorded.entries[0] == ("delta", FIRST, "pve", "") and recorded.removed == [("delta", FIRST)] * 2
    else:
        assert recorded.entries == [("delta", FIRST, "pve", "")]
        assert recorded.removed == ([] if kept else [("delta", FIRST)])


@pytest.mark.parametrize("named", [False, True])
def test_a_copy_of_the_template_s_record_is_refused_and_never_adopted(made, named) -> None:
    """A clone sent with no description carries its source's notes, the template's record with its kind and UUID: a
    copy by the ownership rule, refused and changed in nothing, a lost job of this computer's naming its VMID or not."""
    _pve(made.base, "POST", f"nodes/pve/qemu/{TEMPLATE}/clone", newid=FIRST, name="delta", pool=ENGINE_POOL, full=1)
    assert made.record(FIRST).kind == "template" and FIRST in made.members()
    if named:
        _lost_job(delta={"vmid": FIRST})
    sent = len(made.sent())
    ran = made.deploy("delta")
    _ok(ran, EXITS["refused"])
    assert "was written for another VM, whose UUID it names, as a clone carries its source's notes" in ran.stderr
    assert made.writes(sent) == [] and made.record(FIRST).kind == "template"


def test_a_first_form_past_8192_characters_is_refused_before_anything_is_sent(made, monkeypatch) -> None:
    # The bound a later write of the notes takes, which a clone does not: a first form no later write could carry is
    # never sent. No name or job line reaches it, so the bound is lowered here.
    assert block.MOST == 8192
    monkeypatch.setattr(block, "MOST", 40)
    monkeypatch.setattr(locks, "section", _open)
    recorded = _Recorder(JOB)
    where = paths.home(REPO)
    with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as host:
        values = {name: value.value for name, value in host.values.items()}
        source = template.compare(host.client, values, pool=host.pool, host_flag=host.host_flag)
        ctx = SimpleNamespace(
            job=recorded,
            cancelled=threading.Event(),
            stopping=threading.Event(),
            emit=lambda *_, **__: None,
            shield=_open,
        )
        making = create.Making(ctx, host, UNSTOPPED, create.Plan(), source, "delta", "stand-in", mine=block.Claim(JOB))
        with pytest.raises(create.Failed) as failed:
            asyncio.run(making._made())
    assert "past the 40 Proxmox takes: nothing was sent" in failed.value.sentence, failed.value.sentence
    assert recorded.entries == [] and _clones(made) == []


def test_a_stop_during_the_clone_waits_for_its_end_and_its_record(made) -> None:
    # A clone cannot be undone: a Ctrl-C while its task runs lets it land and its record be written, so that the next
    # run resumes the VM, never left in its first form; nothing after the record is sent (review 66's finding 3).
    stand_in = made.stand_in("one", FIRST)
    _pve(made.base, "PUT", "fake/task-polls", polls=10**6)
    folder = made.root / SSH_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    seen: dict[str, object] = {}

    def act(chunk: bytes, output: bytes, master: int, process: subprocess.Popen) -> None:
        if "stopped" not in seen:
            if [entry for entry in made.sent() if entry["path"].endswith(f"/qemu/{TEMPLATE}/clone")]:
                os.kill(process.pid, signal.SIGINT)
                seen["stopped"] = time.monotonic()
        elif "alive" not in seen and time.monotonic() - float(seen["stopped"]) > 1.5:
            # Held by the clone's shield while its task runs; then the task ends.
            seen["alive"] = process.poll() is None
            _pve(made.base, "PUT", "fake/task-polls", polls=0)
            _pve(made.base, "PUT", "fake/task-end")

    rc, output = aw_at_a_terminal(
        "deploy", "delta", "--only", "provision", home=made.home, first_on_path=(folder,), act=act, timeout=180
    )
    said = output.decode(errors="replace")
    assert seen.get("alive") is True, said
    assert rc == EXITS["cancelled"] and "aw: stopping once the clone of delta is finished" in said, said
    found = made.record(FIRST)
    assert (found.stage, found.uuid, found.provisioned) == ("unfinished", stand_in.uuid, False)
    assert not [entry for entry in made.writes() if "ciuser" in entry["params"]]
    _ok(made.deploy("delta"))
    assert made.record(FIRST).provisioned and stand_in.line in made.filed()
    assert len([entry for entry in made.sent() if entry["path"].endswith("/clone")]) == 1


def _last_job() -> dict:
    """The record of the newest job of the fleet's home."""
    [newest, *_] = jobs.listed(paths.jobs_dir(paths.home(REPO)))
    return newest.read()


def _stopped_at(
    made: Made,
    reached,
    after=None,
    words: tuple[str, ...] = ("--only", "provision"),
    signum: int = signal.SIGINT,
):
    """aw deploy delta <words> at a terminal, sent a Ctrl-C (SIGINT, as the terminal sends its group one), or signum,
    once reached() says its phase is reached; after(output, process), where given, is asked at each read once it was
    sent. Its exit status, what it said, and how many requests the fake had had when the signal was sent."""
    folder = made.root / SSH_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    seen: dict[str, int] = {}

    def act(chunk: bytes, output: bytes, master: int, process: subprocess.Popen) -> None:
        if "sent" not in seen and reached():
            seen["sent"] = len(made.sent())
            os.kill(process.pid, signum)
        elif "sent" in seen and after is not None:
            after(output, process)

    rc, output = aw_at_a_terminal(
        "deploy", "delta", *words, home=made.home, first_on_path=(folder,), act=act, poll=0.05, timeout=180
    )
    said = output.decode(errors="replace")
    assert "sent" in seen, said
    return rc, said, seen["sent"]


def _ends() -> list[tuple[str, str]]:
    """Each machine's end in the newest job's record: its outcome and the stage it reached."""
    return [(end["outcome"], end["stage"]) for end in (_last_job().get("machine_outcomes") or {}).values()]


def test_a_stop_during_the_agent_s_wait_ends_the_vm_stopped_in_the_job_s_record(made) -> None:
    # The first checkpoint's finding 1: the agent's wait ends on a stop by raising asyncio.CancelledError, which passed
    # the VM's run by, so the job's record held no end for it.
    stand_in = made.stand_in("one", FIRST)
    _pve(made.base, "PUT", "fake/agent-ready-after", polls=10**6)

    def polled() -> bool:
        return any(entry["path"].endswith("/agent/network-get-interfaces") for entry in made.sent())

    rc, said, _ = _stopped_at(made, polled)
    assert rc == EXITS["cancelled"] and _last_job()["outcome"] == "cancelled", said
    assert _ends() == [("cancelled", "provision")], _last_job()
    # The VM's own end, never the ladder's for a machine left without one (runs/attached.py's UNENDED).
    assert [end["why"] for end in _last_job()["machine_outcomes"].values()] == ["stopped"], _last_job()
    assert made.record(FIRST).stage == "unfinished" and not made.record(FIRST).provisioned
    _pve(made.base, "PUT", "fake/agent-ready-after", polls=0)
    _ok(made.deploy("delta"))
    assert made.record(FIRST).provisioned and stand_in.line in made.filed()


def test_a_stop_while_the_settings_call_s_answer_is_outstanding_sends_nothing_after_it(made) -> None:
    # The first checkpoint's finding 2: the settings call's answer held by the fake, a Ctrl-C meanwhile, the answer let
    # through once the run says it stops. Nothing is written after it, the resize least of all; the next run resumes
    # the VM from its settings.
    stand_in = made.stand_in("one", FIRST)
    state = made.directory / "pve"
    _pve(made.base, "PUT", "fake/hold", suffix=f"qemu/{FIRST}/config", param="ciuser")

    def released(output: bytes, _process: subprocess.Popen) -> None:
        if b"aw: stopping" in output and not (state / "release").exists():
            (state / "release").touch()

    rc, said, at = _stopped_at(made, (state / "held").exists, released)
    assert rc == EXITS["cancelled"], said
    [settings] = [entry for entry in made.writes() if "ciuser" in entry["params"]]
    assert made.sent().index(settings) < at, said
    assert made.writes(at) == [], made.writes(at)
    assert _ends() == [("cancelled", "provision")], _last_job()
    assert not made.record(FIRST).provisioned
    sent = len(made.sent())
    _ok(made.deploy("delta"))
    resent = [entry["path"].rsplit("/", 1)[-1] for entry in made.writes(sent)]
    assert "resize" in resent and made.record(FIRST).provisioned and stand_in.line in made.filed(), resent


def _holding(state: Path, let_through: str, hold: str):
    """reached for _stopped_at: the request held first, of method let_through, answered at once; true once the one held
    after it, of method hold, is held. The fake removes held as it lets an answer through, so it is read once, a file
    gone read as nothing held: a look for it first can find it there and the read after it find it gone (card G38, CI's
    macOS engine job)."""

    let: list[str] = []

    def reached() -> bool:
        try:
            now = (state / "held").read_text()
        except FileNotFoundError:
            now = ""
        if now.startswith(f"{let_through} ") and not let:
            # Once: a release made again after the fake took the first would answer the next hold at once.
            let.append(now)
            (state / "release").touch()
        return now.startswith(f"{hold} ")

    return reached


def _released(state: Path):
    """after for _stopped_at: the answer held let through once the run says it stops."""

    let: list[bool] = []

    def after(output: bytes, _process: subprocess.Popen) -> None:
        if b"aw: stopping" in output and not let:
            let.append(True)
            (state / "release").touch()

    return after


@pytest.mark.parametrize(
    ("before", "suffix", "write"),
    [
        ("the resize's read", f"qemu/{FIRST}/config", "resize"),
        ("the read before the start", f"qemu/{FIRST}/status/current", "status/start"),
    ],
    ids=["resize", "start"],
)
def test_a_stop_during_a_write_s_own_read_sends_nothing_after_it(made, before, suffix, write) -> None:
    # Review 83's finding 1: the resize and the start each read the VM first, and a Ctrl-C during that read was followed
    # by the write. The settings call let through, then the read held by the fake while the run is stopped: the read's
    # answer let through once the run says it stops, nothing is written after it.
    made.stand_in("one", FIRST)
    state = made.directory / "pve"
    # The settings call's held and let through at once, so that the read held is the first after it of its path: the
    # resize's own, or, the resize sent and followed, the read of whether the VM runs, then the start's own read.
    _pve(made.base, "PUT", "fake/hold", suffix=f"qemu/{FIRST}/config", param="ciuser")
    _pve(made.base, "PUT", "fake/hold", suffix=suffix, methods="GET")
    rc, said, at = _stopped_at(made, _holding(state, "PUT", "GET"), _released(state))
    assert rc == EXITS["cancelled"], said
    [settings] = [entry for entry in made.writes() if "ciuser" in entry["params"]]
    assert made.sent().index(settings) < at, said
    resized = [entry for entry in made.writes() if entry["path"].endswith("/resize")]
    assert (write == "status/start") == bool(resized and made.sent().index(resized[0]) < at), (before, resized)
    assert made.writes(at) == [], (before, made.writes(at))
    assert not [entry for entry in made.writes() if entry["path"].endswith(f"/{write}")], before
    assert _ends() == [("cancelled", "provision")], _last_job()
    assert not made.record(FIRST).provisioned


@pytest.mark.parametrize("end", ["a second Ctrl-C", "a SIGTERM"])
def test_an_end_at_once_at_the_agent_s_wait_still_ends_the_vm_stopped(made, end) -> None:
    """Review 83's finding 2: a second Ctrl-C right after the run says it stops, or a SIGTERM, raises the ladder's
    Abandoned wherever the loop's thread is, so the VM's own handler may never run: the ladder's end ends it. The stop
    ends the agent's wait at once, so a second Ctrl-C sent on `aw: stopping` may come once the body has ended, and the
    record keeps `Ctrl-C` and the VM's own end (§16.8): a lost race, run again on the same VM (which runs, so the
    fleet's read asks its agent once before the wait does), five tries at most, one of which must end `Ctrl-C twice`,
    so that a second Ctrl-C that ends nothing fails it (card G39, reviews 123 and 123b). One that ends the tree only
    some of the time can pass here; test_aw_attached.py's
    test_ctrl_c_twice_ends_the_tree_from_the_handler_itself_while_the_loop_is_held holds it every time."""
    made.stand_in("one", FIRST)
    _pve(made.base, "PUT", "fake/agent-ready-after", polls=10**6)
    seconds: list[int] = []

    def polled(since: int, many: int = 1) -> bool:
        return sum(entry["path"].endswith("/agent/network-get-interfaces") for entry in made.sent()[since:]) >= many

    def again(output: bytes, process: subprocess.Popen) -> None:
        if b"aw: stopping" in output and not seconds:
            seconds.append(process.pid)
            os.kill(process.pid, signal.SIGINT)

    if end == "a SIGTERM":
        rc, said, _ = _stopped_at(made, functools.partial(polled, 0), signum=signal.SIGTERM)
        assert rc == -signal.SIGTERM, said
        assert (_last_job()["outcome"], _last_job()["why"]) == ("cancelled", "SIGTERM"), said
    else:
        whys: list[str] = []
        for _ in range(5):
            seconds.clear()
            _pve(made.base, "PUT", "fake/agent-ready-after", polls=10**6)
            rc, said, _ = _stopped_at(made, functools.partial(polled, len(made.sent()), 2 if whys else 1), again)
            assert seconds and rc == EXITS["cancelled"] and _last_job()["outcome"] == "cancelled", said
            assert _ends() == [("cancelled", "provision")], _last_job()
            whys.append(_last_job()["why"])
            if whys[-1] != "Ctrl-C":
                break
            assert [each["why"] for each in _last_job()["machine_outcomes"].values()] == ["stopped"], _last_job()
        assert whys[-1] == "Ctrl-C twice", whys
    assert _ends() == [("cancelled", "provision")], _last_job()
    assert not made.record(FIRST).provisioned


def test_a_stopped_vm_is_left_stopped_unless_start_is_given(made) -> None:
    made.stand_in("one", FIRST)
    _ok(made.deploy("delta"))
    _pve(made.base, "POST", f"nodes/pve/qemu/{FIRST}/status/stop")
    assert made.status(FIRST) == "stopped"
    sent = len(made.sent())
    ran = made.deploy("delta")
    _ok(ran)
    assert made.status(FIRST) == "stopped" and made.writes(sent) == []
    assert "already exists and is stopped" in ran.stdout + ran.stderr
    sent = len(made.sent())
    _ok(made.deploy("delta", "--start"))
    assert made.status(FIRST) == "running"
    # The start, between the run's line written on the VM and cleared (card G22: tests/unit/test_aw_claims.py).
    written = [entry["path"].rsplit("/", 2)[-2:] for entry in made.writes(sent)]
    assert written == [[f"{FIRST}", "config"], ["status", "start"], [f"{FIRST}", "config"]], written


# --repos is refused at the deploy's start while github_username names no account (F53): these runs name one.
NAMED = ("--set", "github_username=octocat")


def test_a_size_is_given_at_the_create_refused_once_the_vm_exists_and_kept_on_a_repair(made) -> None:
    made.stand_in("one", FIRST)
    made_with = ("--repos", "one,two", "--push", "on", *NAMED, "--set", "deploy_code=false", "--set", "vpn=none")
    _ok(made.deploy("delta", "--cores", "4", "--memory", "8g", "--disk", "64g", *made_with))
    found, config = made.record(FIRST), made.config(FIRST)
    # What the run switched off, which the VM's later runs keep (test_aw_configure_parts.py), in its first record.
    assert found.switched_off == ("deploy_code", "vpn")
    # Recorded in capital form, whatever was typed; --push on kept in its record (L29d).
    assert (found.cores, found.memory, found.disk, found.repositories) == (4, "8G", "64G", ("one", "two"))
    assert found.push is True
    assert (int(config["cores"]), int(config["memory"]), int(config["balloon"])) == (4, 8192, 8192)
    assert "size=64G" in config["scsi0"]
    # Another size for the VM that exists: refused, that VM failed, nothing written.
    sent = len(made.sent())
    ran = made.deploy("delta", "--cores", "8")
    _ok(ran, EXITS["failed"])
    assert "delta exists, with 4 cores, 8192 MiB of memory and a 64 GiB disk" in ran.stdout + ran.stderr
    assert made.writes(sent) == []
    # The size it has is no other.
    _ok(made.deploy("delta", "--cores", "4", "--memory", "8G"))
    # --repos adds to its own list and keeps push; --push off alone takes push back, on the VM that exists.
    _ok(made.deploy("delta", "--repos", "three,one", *NAMED))
    assert (made.record(FIRST).repositories, made.record(FIRST).push) == (("one", "two", "three"), True)
    _ok(made.deploy("delta", "--push", "off"))
    assert (made.record(FIRST).repositories, made.record(FIRST).push) == (("one", "two", "three"), False)
    # A repair sends no part of its size it is not given, and never resizes.
    sent = len(made.sent())
    _ok(made.deploy("delta", "--set", "proxmox_vm_force_update=true"))
    settings = [entry for entry in made.writes(sent) if "ciuser" in entry["params"]]
    assert len(settings) == 1 and {"cores", "memory", "balloon"} & set(settings[0]["params"]) == set()
    assert not [entry for entry in made.writes(sent) if entry["path"].endswith("/resize")]
    config = made.config(FIRST)
    assert (int(config["cores"]), int(config["memory"]), "size=64G" in config["scsi0"]) == (4, 8192, True)
    assert made.record(FIRST).cores == 4 and made.record(FIRST).memory == "8G"
    # Faults P3a (a forced repair's node read up front) and FD (the late read not asking sends_size): a repair that
    # sends no cores or memory reads no node, forced or for a cloud-init user taken out.
    _pve(made.base, "PUT", f"nodes/pve/qemu/{FIRST}/config", delete="ciuser")
    _ok(made.deploy("delta"))
    assert made.config(FIRST).get("ciuser") and int(made.config(FIRST)["cores"]) == 4
    assert [each for each in made.sent()[sent:] if each["path"].endswith("nodes/pve/status")] == []


def _said(ran: subprocess.CompletedProcess[str]) -> str:
    return " ".join((ran.stdout + ran.stderr).split())


def test_a_size_past_its_node_is_refused_before_anything_is_sent_one_that_fits_made_and_an_unread_node_held_to_none(
    made,
) -> None:
    """K14a; review 403, H3: the token holds Sys.Audit on the node, as init grants it, so each create reads the node."""
    sent = len(made.sent())
    ran = made.deploy("delta", "--cores", "64")
    _ok(ran, EXITS["failed"])
    assert f"delta: pve has 16 CPU threads and {HAS} 64 cores and 4.0 GiB could never" in _said(ran), _said(ran)
    assert made.writes(sent) == [] and FIRST not in made.listed()
    # The node the in-process table holds each size to is the fake's, as the run read it.
    _pve(made.base, "PUT", "fake/privileges", token="ansible", path="/nodes/pve", privs="Sys.Audit")
    node = answers.node_status(_pve(made.base, "GET", "nodes/pve/status")["data"], "pve")
    assert (node.cpus, node.memory_total) == (NODE.cpus, NODE.memory_total)
    # The node's whole size, read: made.
    made.stand_in("one", FIRST)
    ran = made.deploy("delta", "--cores", "16", "--memory", "64G")
    _ok(ran)
    assert "CPU threads and memory could not be read" not in _said(ran), _said(ran)
    assert (int(made.config(FIRST)["cores"]), int(made.config(FIRST)["memory"])) == (16, 64 * 1024)
    # The node's status unread: said, and the VM made all the same.
    made.stand_in("two", SECOND)
    _pve(made.base, "PUT", "fake/refuse", suffix="nodes/pve/status", methods="GET")
    ran = made.deploy("echo", "--cores", "64")
    _ok(ran)
    assert "pve's CPU threads and memory could not be read, so no size this run gives a VM is held" in _said(ran)
    assert made.record(SECOND).provisioned and int(made.config(SECOND)["cores"]) == 64


def test_a_create_resumed_is_held_to_its_node_and_never_given_a_size_past_it(made) -> None:
    """Review 403, H2: a VM whose settings call never went through is sized by the run that resumes it, so that size
    is held to the node as a new VM's is, before its label too (review 408, L3), and --check says so (review 408,
    H1)."""
    made.stand_in("one", FIRST)
    for param in ("tags", "ciuser"):
        _pve(made.base, "PUT", "fake/refuse", suffix=f"qemu/{FIRST}/config", methods="PUT", param=param)
    _ok(made.deploy("delta"), EXITS["failed"])
    assert made.record(FIRST).stage == "unfinished" and "agent-warehouse" not in made.config(FIRST).get("tags", "")
    sent = len(made.sent())
    ran = made.deploy("delta", "--cores", "64")
    _ok(ran, EXITS["failed"])
    sized = "a VM of 64 cores and 4.0 GiB could never start there, and it was not given that size: it stays unfinished"
    assert sized in _said(ran), _said(ran)
    assert made.writes(sent) == [] and not made.record(FIRST).provisioned
    checked = run_aw(
        "deploy", "delta", "--check", "--set", "vm_cores=32", home=made.home, first_on_path=(made.root / SSH_FOLDER,)
    )
    _ok(checked)
    unfinished = "a VM of 32 cores and 4.0 GiB could never start there, and a deploy would leave it unfinished, not"
    assert unfinished in _said(checked) and "finishes it" not in _said(checked), _said(checked)
    assert made.writes(sent) == []


def test_a_provisioned_vm_s_size_is_held_to_its_node_only_where_a_repair_sends_it(made) -> None:
    """Review 408, H2 and H3, and review 414: a run that sends a provisioned VM no size never reads its node nor holds
    it to it, a new VM beside it refused; a repair sends one, and the parts it sends are held, nothing sent where they
    do not fit, a repair the configuration decides (no cloud-init user) among them, in the run and in --check."""
    made.stand_in("one", FIRST)
    _ok(made.deploy("delta"))
    cores, sent = made.config(FIRST)["cores"], len(made.sent())
    # Fault FG (_room asked where nothing needs configuring), alone, so that no new VM's read stands in for delta's.
    _ok(made.deploy("delta", "--set", "vm_cores=32"))
    assert [each for each in made.sent()[sent:] if each["path"].endswith("nodes/pve/status")] == []
    # Fault R-F1 (every target held to its node): delta, sent no size, is not held, echo beside it is, one node read.
    ran = made.deploy("delta", "echo", "--set", "vm_cores=32")
    _ok(ran, EXITS["failed"])
    assert f"echo: pve has 16 CPU threads and {HAS} 32 cores and 4.0 GiB could never start" in _said(ran), _said(ran)
    assert "delta: pve has" not in _said(ran)
    assert len([each for each in made.sent()[sent:] if each["path"].endswith("nodes/pve/status")]) == 1
    # Fault K1 (a repair not held), alone, so that no new VM's read stands in for the repair's own.
    ran = made.deploy("delta", "--cores", "64", "--set", "proxmox_vm_force_update=true")
    _ok(ran, EXITS["failed"])
    repaired = f"delta: pve has 16 CPU threads and {HAS} 64 cores and 4.0 GiB could never start there, and it was not"
    assert repaired in _said(ran) and "given that size, and is left as it was" in _said(ran), _said(ran)
    assert made.writes(sent) == [] and made.config(FIRST)["cores"] == cores
    folder = made.root / SSH_FOLDER
    would = "a VM of {} cores and 4.0 GiB could never start there, and a deploy would not give it that size"
    # Fault FE (--check ignoring proxmox_vm_force_update): --check of that repair says the run's refusal.
    forced = ("--set", "proxmox_vm_force_update=true", "--set", "vm_cores=64")
    checked = run_aw("deploy", "delta", "--check", *forced, home=made.home, first_on_path=(folder,))
    _ok(checked)
    assert would.format(64) in _said(checked), _said(checked)
    # Its cloud-init user taken out, which the run repairs unasked. Fault K9 (--check not reading its configuration):
    # --check says the refusal.
    _pve(made.base, "PUT", f"nodes/pve/qemu/{FIRST}/config", delete="ciuser")
    checked = run_aw("deploy", "delta", "--check", "--set", "vm_cores=32", home=made.home, first_on_path=(folder,))
    _ok(checked)
    assert would.format(32) in _said(checked), _said(checked)
    # Fault K8 (the late read left out): the run refuses it, nothing sent.
    ran = made.deploy("delta", "--cores", "64")
    _ok(ran, EXITS["failed"])
    assert repaired in _said(ran) and "given that size, and is left as it was" in _said(ran), _said(ran)
    assert made.writes(sent) == []
    # A repair refused whatever its size, or sent without it: one that fits goes on, cores and cloud-init user sent.
    _ok(made.deploy("delta", "--cores", "4"))
    assert int(made.config(FIRST)["cores"]) == 4 and made.config(FIRST).get("ciuser")


def test_a_repair_never_resizes_and_refuses_a_disk_larger_than_the_vm_s(made) -> None:
    made.stand_in("one", FIRST)
    _ok(made.deploy("delta"))
    assert made.config(FIRST)["scsi0"].endswith("size=32G")
    sent = len(made.sent())
    _ok(made.deploy("delta", "--set", "vm_disk_size=40G", "--set", "proxmox_vm_force_update=true"))
    assert [entry for entry in made.writes(sent) if "ciuser" in entry["params"]]
    assert not [entry for entry in made.writes(sent) if entry["path"].endswith("/resize")]
    assert made.config(FIRST)["scsi0"].endswith("size=32G")
    # --disk larger than its disk, on a repair: refused as another size for a VM that exists is, nothing written, so
    # that its record never holds a disk it does not have (review 66's finding 4). Its own disk is no other size.
    sent = len(made.sent())
    ran = made.deploy("delta", "--disk", "64g", "--set", "proxmox_vm_force_update=true")
    _ok(ran, EXITS["failed"])
    assert "delta exists, with 2 cores, 4096 MiB of memory and a 32 GiB disk" in ran.stdout + ran.stderr
    assert made.writes(sent) == [] and made.record(FIRST).disk == ""
    _ok(made.deploy("delta", "--disk", "32g", "--set", "proxmox_vm_force_update=true"))
    assert made.record(FIRST).disk == "32G" and made.config(FIRST)["scsi0"].endswith("size=32G")


def test_repos_are_refused_for_a_vm_that_follows_the_setting(made) -> None:
    made.stand_in("one", FIRST)
    _ok(made.deploy("delta"))
    sent = len(made.sent())
    ran = made.deploy("delta", "--repos", "one", *NAMED)
    _ok(ran, EXITS["failed"])
    assert "delta exists and follows the github_projects setting" in ran.stdout + ran.stderr
    assert made.writes(sent) == [] and made.record(FIRST).repositories is None


def test_the_console_password_is_the_vault_s_and_never_in_the_host_s_repr(made) -> None:
    where = paths.home(REPO)
    reached = hosts.reach(hosts.Layout(where), Request())
    with fleet.connect(where, reached) as host:
        assert host.password is None
    values = overrides.resolve(where, "pve")
    key = vaultkey.open(
        where,
        key_file=values["vault_key_file"].value,
        key_command=values["vault_key_command"].value,
        environ=os.environ,
    )
    vault = dict(sealed.read(where, key) or {})
    vault[secrets.entry("vm_password")] = Secret(PASSWORD)
    with fleet.connect(where, reached, vault=vault) as host:
        assert host.password is not None and host.password.reveal() == PASSWORD
        assert PASSWORD not in repr(host)


def test_passwordless_sudo_off_with_no_vm_password_is_refused_before_anything_is_sent(made) -> None:
    """A VM whose sudo would ask the password the vault does not hold could never be configured: neither layer 1 nor a
    root step of layer 2 could become root on it (card F24a; review 145, F24.md's fourth low), so it is not made."""
    sent = len(made.sent())
    ran = made.deploy("delta", "--set", "common_user_passwordless_sudo=false")
    _ok(ran, 1)
    assert (
        "common_user_passwordless_sudo is false, so sudo asks the VM user's password, and the fleet's vault holds none"
        " to become root with: set vm_password there" in " ".join(ran.stderr.split())
    )
    assert made.writes(sent) == [] and not [entry for entry in made.sent()[sent:] if entry["path"].endswith("/clone")]


@pytest.mark.parametrize(
    ("given", "said"),
    [
        (("vm_automation_user=aw", "common_user_passwordless_sudo=false"), wiring.SUDO_OFF),
        (("vm_automation_user=dev",), wiring.SAME),
    ],
    ids=["beside-sudo-off", "vm-user-s-own"],
)
def test_an_automation_account_the_create_cannot_make_is_refused_before_any_clone(made, given, said) -> None:
    """Card F23 (review 367's H-2): beside sudo that asks a password, with the vault's password there so that the sudo
    check itself passes, or named as vm_user, the account is refused by the create's checks before anything is sent:
    cloud-init would make it root without a password, which only configure would refuse, after."""
    where = paths.home(REPO)
    values = overrides.resolve(where, "pve")
    key = vaultkey.open(
        where,
        key_file=values["vault_key_file"].value,
        key_command=values["vault_key_command"].value,
        environ=os.environ,
    )
    before = dict(sealed.read(where, key) or {})
    sealed.write(where, key, {**before, secrets.entry("vm_password"): Secret(PASSWORD)}, expect=before)
    sent = len(made.sent())
    ran = made.deploy("delta", *(word for value in given for word in ("--set", value)))
    _ok(ran, 1)
    assert " ".join(said.split()) in " ".join(ran.stderr.split()), ran.stderr
    assert made.writes(sent) == [] and not [entry for entry in made.sent()[sent:] if entry["path"].endswith("/clone")]


def test_a_vm_with_a_console_password_and_no_key_is_made(made) -> None:
    where = paths.home(REPO)
    values = overrides.resolve(where, "pve")
    key = vaultkey.open(
        where,
        key_file=values["vault_key_file"].value,
        key_command=values["vault_key_command"].value,
        environ=os.environ,
    )
    before = dict(sealed.read(where, key) or {})
    sealed.write(where, key, {**before, secrets.entry("vm_password"): Secret(PASSWORD)}, expect=before)
    (made.home / ".ssh" / "id_ed25519.pub").unlink()
    stand_in = made.stand_in("one", FIRST)
    ran = made.deploy("delta")
    _ok(ran)
    config = made.config(FIRST)
    assert "cipassword" in config and "sshkeys" not in config and made.record(FIRST).provisioned
    assert stand_in.line in made.filed() and PASSWORD not in ran.stdout + ran.stderr
