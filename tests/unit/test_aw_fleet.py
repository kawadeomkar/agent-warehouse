"""The fleet as the engine reads it (lib/claude_vm/engine/fleet.py; docs/architecture/engine/4-engine.md §16.4).

On a whole fleet folder (tests/unit/fleet_fixture.py, made by `aw init` with nobody there) against the fake Proxmox
(tests/molecule/fake_pve_api.py), the engine's token held to its table of privileges: the pool's members are the fleet's
VMs, each with its identity, record, state from its own endpoint and address from its guest agent on its own network
card. Carried from 2.x's test_vm_names.py, gone with card K25: a VM named after a host of the fleet is left out
of a fleet-wide read and said, and refused when named before Proxmox is asked anything; so are a name ssh reads as an
address, one this computer reaches a host by, and, for a deploy that would create, one another host's alias records;
and a name with a dot given passes. And from tests/unit/test_filters.py's guest_addresses: a sibling's address, and an
address with a newline. Then what the pool makes of today's tag: an unrecorded member, whatever tags it carries, a
template, a copy, two VMs with one UUID and a member the token may not read are never changed; a name two members carry
is refused; the listing's lag is never read; a VM of the name outside the pool is refused where /vms is readable and
said where it is not; another host's VM of the name is refused with today's sentence and a host that does not answer is
said and passed; a token refused the guest agent ends the read at once; the pool's mark naming a control VM refuses a
changing run. The rules with a test of their own: every target requested returns for a change passed owned(), the one
check, which raises for one it refuses; nothing here reads a label for a decision, or the listing's status; and the
reads send nothing but GETs.

Review 38's fixes (card G28): a changing read gives each target its Owned, which pve/ownership.py alone makes, and a
read that changes nothing gives none; every writer of the client's and engine/record.py's refuses a target and sends
nothing; a deletion of an owned VM that changed between the read and the DELETE is refused, and the VM stays; a VM
asked alone, and one a run just started, that reports the address of another running member the fleet owns is left
out; a file of certificates tls_ca_file names that cannot be used is said on each road, never a traceback; repr(Host)
holds nothing of the environment, nor the run's values; the opened host keeps what card G7's route is settled from,
its values read-only; a creating read that changes nothing is refused, and so is a name Proxmox takes for
no VM, before any host is asked; a pool's listing lags as the cluster's does, and neither is read for a VM's state; an
entry the listing gives with no name is read by its configuration; and the first form of a clone is owned only by the
run that cloned it, by its own job and its own clone's task, never by the job its record names. And review 51's: what
is judged is the Member a target's read made, so a target changed after its read (a record given to it by
dataclasses.replace above all) and a Member made by hand of a VM outside the pool are refused, nothing sent.
And card J3's: a machine machines.yml lists is a target of its own kind, read with a Proxmox that refuses every
request, refused to a changing run, and refused where a VM of the pool carries its name; and `aw deploy pi --cores 4`
and `aw destroy pi` are refused with their sentences, nothing sent.
"""

from __future__ import annotations

import ast
import copy
import dataclasses
import itertools
import json
import os
import socket
from pathlib import Path

import pytest
from aw_kit import run_aw
from fleet_fixture import Template, mark_pool, whole_fleet, with_port
from harness import (
    ENGINE_POOL,
    ENGINE_ROLE,
    ENGINE_TOKEN,
    ENGINE_USER,
    REPO,
    _pve,
    _pve_requests,
    _pve_vm,
    engine_grant,
    fake_fleet,
)
from pki import proxmox_pki
from pyrage import x25519

from claude_vm import proxmox
from claude_vm.engine import fleet
from claude_vm.engine import record as engine_record
from claude_vm.engine.record import Record
from claude_vm.fleet import hosts, machines, opened, overrides, paths
from claude_vm.hosts.model import Request
from claude_vm.pve import answers, ownership, pin, privileges
from claude_vm.pve import record as block
from claude_vm.pve.client import Changed
from claude_vm.runs import locks
from claude_vm.secret import Secret
from claude_vm.ssh import runner

FLEET = REPO / "lib" / "claude_vm" / "engine" / "fleet.py"
OWNERSHIP = REPO / "lib" / "claude_vm" / "pve" / "ownership.py"
TOKEN = f"{ENGINE_USER}!{ENGINE_TOKEN}"
ALPHA, BETA, GAMMA = 9010, 9011, 9012
# A run's job, as a record names one.
JOB = "2b3c4d5e6f708192"
# A clone's task, as Proxmox names one.
UPID = "UPID:pve:00000001:00000000:00000000:qmclone:9000:root@pam:"


@dataclasses.dataclass(frozen=True)
class Fake:
    """The fake Proxmox at base, its state in directory, and the fleet folder whole_fleet made against it."""

    base: str
    directory: Path
    made: object

    def calls(self) -> list[dict]:
        return _pve_requests(self.directory)

    def sent(self) -> int:
        return len(self.calls())


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


# Made again on each worker that needs it, joining no group: the folder of the fleet whole_fleet copies.
EACH_WORKER = {"worker_fleet"}


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet whole_fleet copies for this module's tests on this worker: a folder of its own, empty until the first
    test that asks makes the fleet there (fleet_fixture.Template)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@pytest.fixture
def fake(home, tmp_path, pki, worker_fleet):
    """A whole fleet against the fake: alpha and beta running and gamma stopped, each a member of the pool with a
    record of its own, its tags today's label and nothing more."""
    directory = tmp_path / "fake"
    directory.mkdir()
    for base in fake_fleet(directory, engine=True, certificate=(pki["cert"], pki["key"]), enforce=True):
        _pve(base, "PUT", "fake/agent-ready-after", polls=0)
        made = whole_fleet(home, base, directory, pki, template=worker_fleet)
        found = Fake(base, directory, made)
        for vmid, name in ((ALPHA, "alpha"), (BETA, "beta"), (GAMMA, "gamma")):
            _join(found, vmid)
            _record(found, vmid, name=name)
        yield found


def _config(fake: Fake, vmid: int) -> dict:
    return _pve(fake.base, "GET", f"nodes/pve/qemu/{vmid}/config")["data"]


def _uuid(fake: Fake, vmid: int) -> str:
    return proxmox.smbios_uuid(_config(fake, vmid))


def _mac(fake: Fake, vmid: int) -> str:
    return proxmox.net_mac(_config(fake, vmid)["net0"]).lower()


def _join(fake: Fake, vmid: int) -> None:
    """The VM made a member of the pool, as root makes one on the host."""
    _pve(fake.base, "PUT", "fake/pool-member", vmid=vmid, pool=ENGINE_POOL)


def _record(fake: Fake, vmid: int, **fields) -> None:
    """A record of this engine's written into the VM's notes, as a person's own text beside it stays: kind vm, the VM's
    own UUID and stage finished unless fields say otherwise."""
    made = {"kind": "vm", "uuid": _uuid(fake, vmid), "stage": "finished", **fields}
    notes = block.render(_config(fake, vmid).get("description", ""), Record(**made).fields())
    _pve(fake.base, "PUT", f"nodes/pve/qemu/{vmid}/config", description=notes)


def _vm(fake: Fake, vmid: int, name: str, *, running: bool = True, **config) -> None:
    """Another VM in the fake, a member of the pool, with no record yet."""
    _pve_vm(fake.base, vmid, name, running=running, **({"tags": "agent-warehouse"} | config))
    _join(fake, vmid)


def _host() -> fleet.Host:
    """The run's host, as a run reaches it and opens it."""
    where = paths.home(REPO)
    return fleet.connect(where, hosts.reach(hosts.Layout(where), Request()))


def _requested(*names: str, **how) -> fleet.Requested:
    with _host() as host:
        return fleet.requested(host, names, **how)


def _refused(*names: str, **how) -> str:
    with pytest.raises(fleet.Refused) as refused:
        _requested(*names, **how)
    return refused.value.sentence


def test_a_read_says_the_fleet_s_keys_were_not_taken_where_its_vault_does_not_open(fake) -> None:
    with _host() as host:
        shut = dataclasses.replace(host, vault_key=Secret(str(x25519.Identity.generate())))
        found = fleet.requested(shut, change=False)
    assert [line for line in found.said if line.startswith("The fleet's SSH host keys were not taken")], found.said


def _by_name(found: fleet.Requested) -> dict[str, fleet.Target]:
    return {target.name: target for target in found.targets}


def _answer(fake: Fake, vmid: int, card: str, address: str) -> None:
    """What the VM's agent reports, as its root makes it say: one card, of that MAC, with that address."""
    given = {"ip-address": address, "ip-address-type": "ipv4", "prefix": 24}
    result = [{"name": "eth0", "hardware-address": card, "ip-addresses": [given]}]
    _pve(fake.base, "PUT", "fake/agent-answer", vmid=vmid, result=json.dumps(result))


# ------------------------------------------------------------------------------------- the fleet read whole ----


def test_a_fleet_wide_read_takes_every_recorded_member_with_its_identity_state_and_address(fake) -> None:
    found = _requested()
    by = _by_name(found)
    assert sorted(by) == ["alpha", "beta", "gamma"] and found.said == () and found.new == ()
    alpha = by["alpha"]
    assert (alpha.kind, alpha.host, alpha.node, alpha.vmid, alpha.user) == ("vm", "pve", "pve", ALPHA, "dev")
    assert alpha.identity == f"agent-warehouse-{_uuid(fake, ALPHA)}" and alpha.record.uuid == _uuid(fake, ALPHA)
    assert alpha.record.name == "alpha" and alpha.record.stage == "finished"
    # Its address on its own card, never docker0's or the loopback's.
    assert alpha.running and alpha.address == "192.0.2.60" and by["beta"].address == "192.0.2.61"
    assert not by["gamma"].running and by["gamma"].address == ""
    assert all(fleet.refusal(target) == "" for target in found.targets)
    # Each owned, with the identity and the digest of the configuration it was owned on.
    assert alpha.owned.identity == alpha.identity
    assert alpha.owned.digest == alpha.digest == _config(fake, ALPHA)["digest"]
    owning = [(target.owned.node, target.owned.vmid) for target in found.targets]
    assert owning == [("pve", ALPHA), ("pve", BETA), ("pve", GAMMA)]
    # The same members, for reading: no address read, and none owned; nor is a read that changes nothing.
    with _host() as host:
        assert [target.vmid for target in fleet.members(host)] == [ALPHA, BETA, GAMMA]
        assert {(target.address, target.owned) for target in fleet.members(host)} == {("", None)}
    assert {target.owned for target in _requested(change=False).targets} == {None}


def test_a_golden_s_build_vm_is_never_a_target_nor_said_and_is_refused_by_name(fake) -> None:
    """login and destroy find their VMs by this read (card G21): a build VM running beside them is none."""
    _vm(fake, 9020, "agent-warehouse-build-dddddddddddd")
    build = {"kind": "build", "uuid": _uuid(fake, 9020), "job": "2026112812000001", "key": "d" * 64}
    notes = block.render("", {**build, "built": "2026-11-28T12:00:00Z"})
    _pve(fake.base, "PUT", "nodes/pve/qemu/9020/config", description=notes)
    for change in (False, True):
        found = _requested(change=change)
        assert sorted(_by_name(found)) == ["alpha", "beta", "gamma"] and found.said == (), found.said
        with pytest.raises(fleet.NotOwned, match="holds a build's record"):
            _requested("agent-warehouse-build-dddddddddddd", change=change)


def test_the_reads_send_nothing_but_gets(fake) -> None:
    engine_grant(fake.base, "/vms", "VM.Audit")
    _requested()
    _requested("alpha", "newvm", create=True)
    with _host() as host:
        fleet.count_made_by_agent(host)
    sent = [call for call in fake.calls() if call["agent"] == pin.USER_AGENT]
    assert sent and {call["method"] for call in sent} == {"GET"}


# ----------------------------------------------------------------------------------- names, carried from today ----


def test_a_vm_named_after_a_host_is_left_out_of_a_fleet_wide_read_and_said(fake) -> None:
    for vmid, name in ((9013, "pve"), (9014, "localhost")):
        _vm(fake, vmid, name)
        _record(fake, vmid, name=name)
    found = _requested()
    assert sorted(_by_name(found)) == ["alpha", "beta", "gamma"]
    assert len(found.said) == 1 and found.said[0].startswith("Left out: pve, localhost, members of the pool aw-fleet")
    assert [(target.said, line) for target, line in found.left] == [
        ("pve (VMID 9013)", found.said[0]),
        ("localhost (VMID 9014)", found.said[0]),
    ]


@pytest.mark.parametrize(
    ("name", "says"),
    [
        ("pve", "pve is the name of a host of the fleet's (localhost, pve), which no VM may take"),
        ("localhost", "localhost is the name of a host of the fleet's"),
        # Read as an address by ssh, as 3232235777 is 192.168.1.1.
        ("3232235777", "ssh reads it as an address"),
        ("al,pha", "a name given is no VM's name"),
    ],
)
def test_a_name_no_vm_may_have_is_refused_before_proxmox_is_asked(fake, name, says) -> None:
    before = fake.sent()
    assert says in _refused("alpha", name, create=True)
    assert fake.sent() == before


def test_a_name_this_computer_reaches_a_host_by_is_refused_before_proxmox_is_asked(fake) -> None:
    # A host of the fleet reached by a name: an alias of that name would take this computer's connections there.
    with_port(8006, "lab", "lab.example")
    before = fake.sent()
    sentence = _refused("alpha", "lab.example", create=True)
    assert "lab.example" in sentence and "it names a host of the inventory" in sentence
    assert fake.sent() == before


@pytest.mark.parametrize("name", ["my_vm", "a" * 64, "alpha-", "alpha."])
def test_a_name_to_create_that_proxmox_takes_for_no_vm_is_refused_before_any_host_is_asked(fake, name) -> None:
    before = fake.sent()
    sentence = _refused("alpha", name, create=True)
    assert sentence == fleet.NOT_PROXMOX_S and name not in sentence
    assert fake.sent() == before


def test_a_deploy_that_would_create_is_a_changing_run(fake) -> None:
    before = fake.sent()
    with pytest.raises(ValueError, match="create is asked with change"):
        _requested("newvm", create=True, change=False)
    assert fake.sent() == before


def test_a_name_with_a_dot_given_passes_the_names_checks(fake) -> None:
    found = _requested("alpha.lab", create=True)
    assert found.new == ("alpha.lab",)


def test_with_the_aliases_off_a_name_ssh_would_take_is_no_refusal(fake) -> None:
    from claude_vm.fleet import overrides

    where = paths.home(REPO)
    overrides.set(where, "claude_ssh_config", False, None, overrides.read(where, None).client.digest)
    assert _requested("3232235777", create=True).new == ("3232235777",)


def test_a_deploy_that_creates_with_no_names_asks_for_the_default_vm_and_any_other_run_for_every_member(fake) -> None:
    assert _requested(create=True).new == ("agent-warehouse-default",)
    assert sorted(_by_name(_requested(change=False))) == ["alpha", "beta", "gamma"]


def test_a_name_given_that_no_member_carries_is_missing_but_for_a_deploy_that_creates(fake) -> None:
    with pytest.raises(fleet.Missing) as missing:
        _requested("alpha", "delta")
    assert missing.value.names == ("delta",)
    assert missing.value.sentence.startswith("delta is no VM of the pool aw-fleet on pve:")
    found = _requested("alpha", "delta", create=True)
    assert [target.name for target in found.targets] == ["alpha"] and found.new == ("delta",)


def _spellings(name: str) -> list[str]:
    """Every spelling of name that names its VM (patterns.named_vm): each letter in either case, each - as _ too."""
    each = [sorted({char.lower(), char.upper()} | ({"_"} if char == "-" else set())) for char in name]
    return ["".join(chars) for chars in itertools.product(*each)]


def test_two_names_of_one_vm_under_its_identity_are_one_vm_or_refused_before_anything_is_made(fake) -> None:
    """Card L37 and finding 17, found live at L43's sitting: a deploy named L43-m1 from the page, with l43-m1 in the
    fleet, made a second VM, which host names, SSH aliases and tailnet names take for the same. A property over every
    spelling of one VM's name, each pair, at fleet.requested, a computer's run and a controller's job alike: a name a
    member carries exactly is that member; another spelling of it is refused (CASED); two spellings of a VM no member
    carries, given in one command, are refused (TWICE) unless they are one name; two VMs' names are each made."""
    unmade = "a name to create is no name Proxmox gives a VM"

    def refused(names: list[str], how: dict[str, object], said: str) -> None:
        with pytest.raises(fleet.Refused) as raised:
            fleet.requested(host, names, **how)
        sentence = raised.value.sentence
        assert sentence.startswith(said) or (any("_" in name for name in names) and unmade in sentence), sentence

    with _host() as host:
        for how in ({"create": True}, {}):
            for spelling in _spellings("alpha"):
                if spelling == "alpha":
                    assert [target.name for target in fleet.requested(host, [spelling], **how).targets] == ["alpha"]
                else:
                    refused([spelling], how, f"{spelling} is no VM of the pool aw-fleet on pve, but the VM alpha")
        for first, second in itertools.product(_spellings("c-d"), repeat=2):
            if first == second and "_" not in first:
                assert fleet.requested(host, [first, second], create=True).new == (first,)
            else:
                refused([first, second], {"create": True}, f"{first} and {second} name one VM")
        assert fleet.requested(host, ["c-d", "c-e"], create=True).new == ("c-d", "c-e")


def test_a_name_two_members_carry_is_refused_named_and_left_out_fleet_wide(fake) -> None:
    for vmid in (9013, 9014):
        _vm(fake, vmid, "delta")
        _record(fake, vmid, name="delta")
    sentence = _refused("delta")
    assert sentence.startswith("More than one VM of the pool aw-fleet on pve is named delta (VMID 9013, 9014)")
    found = _requested()
    assert sorted(_by_name(found)) == ["alpha", "beta", "gamma"]
    assert found.said == (
        "Left out: delta, each the name of more than one VM of the pool aw-fleet, and a VM is found by its name. Rename"
        " one of each in Proxmox.",
    )
    assert [(target.said, line) for target, line in found.left] == [
        ("delta (VMID 9013)", found.said[0]),
        ("delta (VMID 9014)", found.said[0]),
    ]


# ------------------------------------------------------------------------------------------ what is owned ----


def test_a_member_with_no_record_is_never_changed_whatever_tags_it_carries(fake) -> None:
    # Today's ownership tag, and the label, are only tags: no record, no target for a change.
    _vm(fake, 9013, "delta", tags="agent-warehouse;agent-warehouse-sized")
    with pytest.raises(fleet.NotOwned) as refused:
        _requested("delta")
    assert "delta (VMID 9013) is a member of the pool with no record of this engine's" in refused.value.sentence
    found = _requested()
    assert "delta" not in _by_name(found)
    assert found.said[0].startswith("Left out: delta (VMID 9013) is a member of the pool with no record")
    # A run that changes nothing reads it, with why it is not the fleet's to change.
    target = _by_name(_requested("delta", change=False))["delta"]
    assert target.record is None and "no record of this engine's" in fleet.refusal(target)
    # And a deploy that would create it is refused: it is a VM of the name, which the fleet did not make.
    with pytest.raises(fleet.NotOwned):
        _requested("delta", create=True)


def test_a_template_is_never_a_target(fake) -> None:
    _vm(fake, 9013, "tmpl", running=False)
    _record(fake, 9013, kind="template", name="tmpl")
    _pve(fake.base, "POST", "nodes/pve/qemu/9013/template")
    # No target of any read, and nothing to say of it: the fleet's templates are its own, and no VM.
    found = _requested()
    assert "tmpl" not in _by_name(found) and found.said == ()
    assert "tmpl" not in _by_name(_requested(change=False))
    with pytest.raises(fleet.NotOwned) as refused:
        _requested("tmpl")
    assert refused.value.sentence == "tmpl (VMID 9013) is a template, which is never a target"


@pytest.mark.parametrize(
    ("fields", "says"),
    [
        # Another VM's record, as a clone sent without a description carries its source's: refused here, and by the
        # record's own reader once it refuses a copy (card E11's Copy).
        ({"uuid": "alpha"}, "another VM"),
        # A template's record on a VM that is none: a copy, whatever its UUID.
        ({"kind": "template"}, "beta (VMID 9011) holds a template's record and is no template, so it is a copy"),
        ({"kind": "golden"}, "holds a golden's record and is no template"),
        # The first form a clone carries, which names no UUID.
        ({"uuid": "", "stage": "cloning"}, "beta (VMID 9011)'s record is still the first form its clone carries"),
    ],
)
def test_a_copy_of_a_record_and_a_first_form_are_never_changed(fake, fields, says) -> None:
    if fields.get("uuid") == "alpha":
        fields = {**fields, "uuid": _uuid(fake, ALPHA), "name": "alpha"}
    _record(fake, BETA, **fields)
    with pytest.raises(fleet.NotOwned) as refused:
        _requested("beta")
    assert says in refused.value.sentence and "9011" in refused.value.sentence
    found = _requested()
    assert sorted(_by_name(found)) == ["alpha", "gamma"] and says in found.said[0]


def test_two_vms_with_one_uuid_are_both_refused(fake) -> None:
    # A restore without unique keeps its source's SMBIOS UUID: neither can be told from the other.
    _pve(fake.base, "PUT", f"nodes/pve/qemu/{BETA}/config", smbios1=_config(fake, ALPHA)["smbios1"])
    _record(fake, BETA, name="beta")
    found = _requested()
    assert sorted(_by_name(found)) == ["gamma"]
    for name, other in (("alpha", BETA), ("beta", ALPHA)):
        with pytest.raises(fleet.NotOwned) as refused:
            _requested(name)
        assert f"carries one UUID with VMID {other}" in refused.value.sentence
    # Review 51b's M-A: the road a workflow might take to own one again, the client's read of its one configuration,
    # knows nothing of the pool beside it, and owned beta and stopped it. It is no Member until a reader says the
    # twins it read there (pve/ownership.py's Member.read, which only the fleet's reader of the pool calls in lib/).
    with _host() as host:
        config = host.client.config("pve", BETA, host.nic)
        before = fake.sent()
        with pytest.raises(TypeError, match="twins"):
            host.client.stop(ownership.owned(ownership.Member.read(config)))
    assert fake.sent() == before


def test_a_member_the_token_may_not_read_is_said_and_never_changed(fake) -> None:
    # The pool's listing names every member, one the token holds NoAccess on too, whose configuration is then a 403.
    _pve(fake.base, "PUT", "access/acl", path=f"/vms/{BETA}", roles="NoAccess", tokens=TOKEN)
    found = _requested()
    assert sorted(_by_name(found)) == ["alpha", "gamma"]
    assert found.said[0].startswith("Left out: the token may not read the configuration of beta (VMID 9011)")
    assert [(target.said, line) for target, line in found.left] == [("beta (VMID 9011)", found.said[0])]
    with pytest.raises(fleet.NotOwned) as refused:
        _requested("beta")
    assert "never changed or deleted" in refused.value.sentence
    # Nothing takes it for gone: a run that changes nothing still has it, unread.
    target = _by_name(_requested(change=False))["beta"]
    assert target.unread and target.record is None and target.runs_unread == target.unread


def test_a_member_whose_state_cannot_be_read_reads_as_not_running_and_says_why(fake) -> None:
    _pve(fake.base, "PUT", "fake/refuse", suffix=f"qemu/{BETA}/status/current", methods="GET")
    beta = _by_name(_requested(change=False))["beta"]
    assert not beta.running and not beta.unread
    assert beta.state_unread.startswith("whether beta runs could not be read ("), beta.state_unread
    assert beta.runs_unread == beta.state_unread
    assert _by_name(_requested(change=False))["beta"].state_unread == ""


def test_an_unreadable_record_is_never_changed(fake) -> None:
    notes = "\n".join(["agent-warehouse record (format 9)", "kind: vm", block.END])
    _pve(fake.base, "PUT", f"nodes/pve/qemu/{BETA}/config", description=notes)
    with pytest.raises(fleet.NotOwned) as refused:
        _requested("beta")
    assert "VM 9011's" in refused.value.sentence and "never changed or deleted" in refused.value.sentence
    beta = _by_name(_requested(change=False))["beta"]
    assert beta.unread and beta.digest and beta.runs_unread == ""


def test_owned_is_the_one_check_and_raises_for_a_target_it_refuses(fake, monkeypatch) -> None:
    passed = []
    check = fleet.owned

    def recorded(target):
        passed.append(target.vmid)
        return check(target)

    monkeypatch.setattr(fleet, "owned", recorded)
    found = _requested()
    assert sorted(passed) == sorted(target.vmid for target in found.targets) == [ALPHA, BETA, GAMMA]
    # A target changed after its read carries no member its read made: owned() refuses it, whatever it says.
    with pytest.raises(TypeError, match="as a read made it"):
        check(dataclasses.replace(found.targets[0], record=None))
    # What it gives is an Owned, of the same VM as the one the read gave the target.
    made = check(found.targets[0])
    assert isinstance(made, ownership.Owned) and made == found.targets[0].owned


def test_an_owned_is_made_by_owned_alone_and_never_by_hand_or_a_copy_s_change(fake) -> None:
    alpha = _by_name(_requested("alpha"))["alpha"]
    for made in (
        lambda: ownership.Owned("alpha", "pve", ALPHA, "", ""),
        lambda: ownership.Owned(alpha.member),
        lambda: ownership.Owned(alpha.member, object()),
        lambda: dataclasses.replace(alpha.owned, vmid=BETA),
        lambda: copy.replace(alpha.owned, vmid=BETA),
    ):
        with pytest.raises(TypeError, match="made by ownership.owned, built, aged or replaced alone"):
            made()
    with pytest.raises(dataclasses.FrozenInstanceError):
        alpha.owned.vmid = BETA
    # A target changed by hand owns nothing: what is judged is what its read read, which a change leaves it none of.
    with pytest.raises(TypeError, match="as a read made it"):
        fleet.owned(dataclasses.replace(alpha, record=None))
    with pytest.raises(TypeError, match="as a read made it"):
        fleet.refusal(copy.replace(alpha, name="alpha"))


def test_a_target_or_member_no_read_made_is_never_owned_and_nothing_reaches_its_vm(fake) -> None:
    """Review 51's P1: a target read for reading, of a member with no record, given a record by dataclasses.replace,
    and a Member made by hand of a VM outside the pool, each passed the one check and was owned, and a stop of it was
    sent. What is judged is the Member its reader made from what it read: each is a TypeError, nothing sent."""
    _vm(fake, 9013, "delta")
    _pve_vm(fake.base, 9014, "epsilon", running=True)
    delta = _by_name(_requested("delta", change=False))["delta"]
    assert delta.record is None and delta.owned is None
    with pytest.raises(fleet.NotOwned, match="no record of this engine's"):
        fleet.owned(delta)
    given = dataclasses.replace(delta, record=Record(kind="vm", uuid=_uuid(fake, 9013), stage="finished"))
    epsilon = ownership.Member(
        "epsilon",
        "pve",
        9014,
        uuid=_uuid(fake, 9014),
        digest=_config(fake, 9014)["digest"],
        recorded="vm",
        record_uuid=_uuid(fake, 9014),
        stage="finished",
    )
    assert ownership.refusal(epsilon) == ""
    before = fake.sent()
    with pytest.raises(TypeError, match="as a read made it"):
        fleet.owned(given)
    with pytest.raises(TypeError, match="made it from what it read"):
        ownership.owned(epsilon)
    assert fake.sent() == before


def test_every_writer_refuses_a_target_and_sends_nothing(fake) -> None:
    found = _requested("alpha")
    alpha = found.targets[0]
    # The client's refusal, and the record's writer's, each its own: the writer refuses before it reaches the client.
    client, writer = "is written to only as an Owned", "record and label are written only to an Owned"
    with _host() as host:
        before = fake.sent()
        writes = (
            (lambda vm: host.client.write_config(vm, {"cores": 2}), client),
            (lambda vm: host.client.edit_config(vm, lambda config: {"cores": 2}), client),
            (lambda vm: host.client.resize(vm, "scsi0", "+1G"), client),
            (lambda vm: host.client.start(vm), client),
            (lambda vm: host.client.shutdown(vm), client),
            (lambda vm: host.client.stop(vm), client),
            (lambda vm: host.client.delete(vm), client),
            (lambda vm: engine_record.write(host.client, vm, lambda current: current), writer),
            (lambda vm: engine_record.label(host.client, vm, "agent-warehouse"), writer),
        )
        for write, says in writes:
            for given in (alpha, dataclasses.replace(alpha, owned=None), alpha.member):
                with pytest.raises(TypeError, match=says):
                    write(given)
        assert fake.sent() == before
        # The target's Owned, the one way to change it.
        engine_record.write(host.client, alpha.owned, lambda current: dataclasses.replace(current, job=JOB))
    assert block.parse(_config(fake, ALPHA)["description"])["job"] == JOB


def test_a_deletion_of_an_owned_vm_that_changed_since_the_read_is_refused_and_it_stays(fake) -> None:
    alpha = _by_name(_requested("alpha"))["alpha"]
    # A person's change between the read and the deletion: Proxmox's DELETE takes no digest, so it is read again.
    _pve(fake.base, "PUT", f"nodes/pve/qemu/{ALPHA}/config", cores=3)
    with _host() as host, pytest.raises(Changed) as changed:
        host.client.delete(alpha.owned)
    assert "changed since the read it was owned on" in str(changed.value)
    assert _config(fake, ALPHA)["name"] == "alpha"
    assert [call for call in fake.calls() if call["method"] == "DELETE"] == []
    # Read again, it is owned again, by the read made now.
    again = _by_name(_requested("alpha"))["alpha"]
    assert again.owned.digest != alpha.owned.digest and again.owned.digest == _config(fake, ALPHA)["digest"]


def test_the_first_form_of_a_clone_is_owned_only_by_the_run_that_cloned_it(fake) -> None:
    """The job a first form names is written in its notes, which any reader reads: the run that cloned it owns it by its
    own job and its own clone's task, whose VMID is the member's, never by the job the record names (review 51's P5:
    `fleet.owned(delta, job=delta.record.job)` owned any first form)."""
    first = {"uuid": "", "stage": "cloning", "name": "delta", "job": JOB}
    _vm(fake, 9013, "delta")
    _record(fake, 9013, **first)
    delta = _by_name(_requested("delta", change=False))["delta"]
    # The run's clone of delta, as its clone call answered it; and one of another VMID.
    clone = answers.task(UPID, "pve", "clone", 9013, 9000)
    elsewhere = answers.task(UPID, "pve", "clone", 9014, 9000)
    for job, task in (("", clone), ("0123456789abcdef", clone), (delta.record.job, None), (JOB, elsewhere)):
        with pytest.raises(fleet.NotOwned) as refused:
            fleet.owned(delta, job=job, clone=task)
        assert "still the first form its clone carries" in refused.value.sentence
    made = fleet.owned(delta, job=JOB, clone=clone)
    assert (made.vmid, made.identity) == (9013, delta.identity)
    # The run writes the rest through it, and the VM is then owned by any run.
    with _host() as host:
        engine_record.write(
            host.client, made, lambda current: dataclasses.replace(current, uuid=_uuid(fake, 9013), stage="unfinished")
        )
    assert _by_name(_requested("delta"))["delta"].owned is not None


# --------------------------------------------------------------------------------------------- addresses ----


def test_two_vms_that_report_one_address_are_both_left_out(fake) -> None:
    # beta's agent reports alpha's address, on beta's own card: nothing tells which is telling the truth.
    _answer(fake, BETA, _mac(fake, BETA), "192.0.2.60")
    found = _requested()
    by = _by_name(found)
    assert by["alpha"].address == by["beta"].address == ""
    assert by["alpha"].shared == by["beta"].shared == "192.0.2.60"
    said = (
        "alpha (VMID 9010), beta (VMID 9011) report one address (192.0.2.60), so none of them is reached: nothing here"
        " can tell which is telling the truth. Look at each one's address in Proxmox's console."
    )
    assert found.said == (said,)
    # Named alone, each is left out all the same, and said with its sibling: its address is held against every running
    # member's the fleet owns, a target of the read or not.
    for name in ("alpha", "beta"):
        alone = _requested(name)
        assert (alone.targets[0].address, alone.targets[0].shared, alone.said) == ("", "192.0.2.60", (said,))
    # gamma, which reports its own, keeps it.
    assert _by_name(_requested("gamma"))["gamma"].address == ""
    _pve(fake.base, "POST", f"nodes/pve/qemu/{GAMMA}/status/start")
    assert _by_name(_requested("gamma"))["gamma"].address == "192.0.2.62"


def test_a_vm_a_run_just_started_that_reports_a_sibling_s_address_is_not_given_it(fake) -> None:
    # gamma, started by the run, its agent reporting alpha's address on its own card: whatever answers there would be
    # taken for gamma, its host key filed under gamma's identity at its first use.
    gamma = _by_name(_requested("gamma"))["gamma"]
    _pve(fake.base, "POST", f"nodes/pve/qemu/{GAMMA}/status/start")
    _answer(fake, GAMMA, _mac(fake, GAMMA), "192.0.2.60")
    with _host() as host:
        with pytest.raises(fleet.Shared) as shared:
            fleet.address(host, gamma)
        assert shared.value.address == "192.0.2.60"
        assert shared.value.sentence.startswith("gamma (VMID 9012), alpha (VMID 9010) report one address (192.0.2.60)")
        # Its own address, once it reports it, is its.
        _answer(fake, GAMMA, _mac(fake, GAMMA), "192.0.2.70")
        assert fleet.address(host, gamma) == "192.0.2.70"
        # A stopped sibling's agent says nothing: beta stopped, gamma may report what beta did.
        _pve(fake.base, "POST", f"nodes/pve/qemu/{BETA}/status/stop")
        _answer(fake, GAMMA, _mac(fake, GAMMA), "192.0.2.61")
        assert fleet.address(host, gamma) == "192.0.2.61"


@pytest.mark.parametrize("given", ["192.0.2.7\nProxyCommand nc 203.0.113.9 22", "0.0.0.0", "224.0.0.1", "240.0.0.1"])
def test_an_address_that_is_not_one_ipv4_address_a_card_answers_at_is_none(fake, given) -> None:
    _answer(fake, ALPHA, _mac(fake, ALPHA), given)
    assert _by_name(_requested("alpha"))["alpha"].address == ""


def test_an_address_on_another_card_is_never_taken(fake) -> None:
    _answer(fake, ALPHA, "02:42:9a:11:22:33", "192.0.2.77")
    assert _by_name(_requested("alpha"))["alpha"].address == ""


def test_the_listing_s_lag_is_never_read_for_what_a_run_just_changed(fake) -> None:
    # The pool's listing lags as the cluster's does: Proxmox fills both from the status pvestatd last polled.
    _pve(fake.base, "PUT", "fake/listing-lag", listings=5)
    _pve(fake.base, "POST", f"nodes/pve/qemu/{GAMMA}/status/start")
    gamma = _by_name(_requested("gamma"))["gamma"]
    assert gamma.running and gamma.address == "192.0.2.62"
    # Both listings still say it is stopped.
    with _host() as host:
        listed = {entry.vmid: entry.status for entry in host.client.resources("vm")}
        pooled = {entry.vmid: entry.status for entry in host.client.pool(ENGINE_POOL).members}
    assert listed[GAMMA] == pooled[GAMMA] == "stopped"


def test_a_token_refused_the_guest_agent_ends_the_read_at_once(fake) -> None:
    # The token's role on the pool without the agent's privilege: Proxmox's 403, never "no address yet".
    held = privileges.needed("pool") - {fleet.AGENT_PRIVILEGE}
    _pve(fake.base, "POST", "access/roles", roleid="NoAgent", privs=",".join(sorted(held)))
    pool = f"/pool/{ENGINE_POOL}"
    _pve(fake.base, "PUT", "access/acl", path=pool, roles=ENGINE_ROLE, tokens=TOKEN, delete=1)
    _pve(fake.base, "PUT", "access/acl", path=pool, roles="NoAgent", tokens=TOKEN)
    before = fake.sent()
    sentence = _refused()
    assert "refused the token the privilege it needs (403)" in sentence and fleet.AGENT_PRIVILEGE in sentence
    # The first VM's refusal ended it: beta's agent was never asked.
    asked = [call["path"] for call in fake.calls()[before:] if call["path"].endswith("network-get-interfaces")]
    assert len(asked) == 1


def test_a_token_refused_or_not_taken_is_said_at_the_pool_s_read_with_what_each_needs(fake) -> None:
    """The pool's read by its poolid asks Pool.Audit on the pool from Proxmox VE 9.2.27 (experiment 6a; card B39): its
    403 names that and the role on the pool, or a pool not there, which the fake answers the same (review 462, 2), never
    the secret; a token not taken (401) sends the person to the token's secret, its expiry and its user, never a grant.
    The privilege said is the table's pool row's (review 462, 3)."""
    assert [call.privileges for call, _ in privileges.for_request("GET", "/pools")] == [(fleet.POOL_PRIVILEGE,)]
    _pve(fake.base, "PUT", "access/acl", path=f"/pool/{ENGINE_POOL}", roles=ENGINE_ROLE, tokens=TOKEN, delete=1)
    sentence = _refused()
    assert sentence.startswith("Proxmox refused the token the privilege it needs (403) to GET "), sentence
    assert f": reading the pool {ENGINE_POOL} on " in sentence and "secret" not in sentence
    assert f"needs {fleet.POOL_PRIVILEGE} on it, which the role on the pool gives, or the pool is not there" in sentence
    assert sentence.endswith("makes it and grants the role on it") and " aw init " in sentence, sentence
    _pve(fake.base, "PUT", f"access/users/{ENGINE_USER}", enable=0)
    sentence = _refused()
    assert sentence.startswith("Proxmox did not take the token (401) to GET "), sentence
    assert f": the token was not taken for the pool {ENGINE_POOL} on " in sentence
    assert sentence.endswith("Check the token's secret, its expiry and its user's") and "grant" not in sentence


# -------------------------------------------------------------------------------- a deploy that would create ----


def test_a_vm_of_the_name_outside_the_pool_is_refused_where_the_token_reads_every_vm(fake) -> None:
    _pve_vm(fake.base, 9013, "delta", running=False)
    engine_grant(fake.base, "/vms", "VM.Audit")
    sentence = _refused("delta", create=True)
    assert sentence.startswith('A VM named "delta" already exists (VMID 9013) and is no member of the pool aw-fleet')
    # The template outside the pool too, by its own sentence.
    assert _refused("ubuntu-24.04-cloudinit", create=True).startswith(
        '"ubuntu-24.04-cloudinit" is the name of a template (VMID 9000) outside the pool aw-fleet'
    )
    # A run that creates nothing never looks outside the pool.
    with pytest.raises(fleet.Missing):
        _requested("delta")


def test_a_vm_of_the_name_outside_the_pool_is_not_looked_for_where_the_token_reads_the_pool_alone(fake) -> None:
    _pve_vm(fake.base, 9013, "delta", running=False)
    found = _requested("delta", create=True)
    assert found.new == ("delta",) and found.outside is False
    assert found.said == (
        "The token may not read every VM of pve (VM.Audit on /vms, proxmox_audit_scope: pool), so no VM named delta"
        " outside the pool aw-fleet was looked for: one there would carry the name a second time.",
    )


def test_a_clone_in_flight_outside_the_pool_is_said_as_one(fake) -> None:
    engine_grant(fake.base, "/vms", "VM.Audit")
    _pve(fake.base, "PUT", "fake/task-polls", polls=1000)
    _pve(fake.base, "POST", "nodes/pve/qemu/9000/clone", newid=9020, name="delta", pool=ENGINE_POOL)
    try:
        sentence = _refused("delta", create=True)
    finally:
        _pve(fake.base, "PUT", "fake/task-end")
    assert sentence.startswith('A VM named "delta" (VMID 9020) is being cloned, its configuration under lock: clone')
    assert "already exists" not in sentence


def test_an_entry_listed_with_no_name_is_read_by_its_configuration_before_a_creating_read_passes_it(fake) -> None:
    # The cluster lists a guest its node has not reported yet with no name: a VM made seconds ago, a clone in flight.
    engine_grant(fake.base, "/vms", "VM.Audit")
    _pve_vm(fake.base, 9013, "delta", running=False)
    _pve(fake.base, "PUT", "fake/unnamed", vmid=9013)
    with _host() as host:
        assert {entry.vmid: entry.name for entry in host.client.resources("vm")}[9013] == ""
    assert _refused("delta", create=True).startswith('A VM named "delta" already exists (VMID 9013)')
    # One of another name is passed; one whose node is down, said, as one not looked at.
    found = _requested("echo", create=True)
    assert found.new == ("echo",) and found.outside is True
    unread = [line for line in found.said if "listed with no name" in line]
    assert [line.split(",")[0] for line in unread] == [f"VMID {v} on pve2 is listed with no name" for v in (8000, 8001)]
    assert all("595" in line and line.endswith("whether it is a VM named echo is not known.") for line in unread)


def test_a_clone_in_flight_listed_with_no_name_is_refused_though_its_name_cannot_be_read(fake) -> None:
    engine_grant(fake.base, "/vms", "VM.Audit")
    _pve(fake.base, "PUT", "fake/task-polls", polls=1000)
    upid = _pve(fake.base, "POST", "nodes/pve/qemu/9000/clone", newid=9020, name="delta", pool=ENGINE_POOL)["data"]
    _pve(fake.base, "PUT", "fake/unnamed", vmid=9020)
    try:
        # By its task's first poll its worker has written the configuration sent over Proxmox's placeholder
        # (experiment 6), which names it: said as the clone in flight of that name.
        _pve(fake.base, "GET", f"nodes/pve/tasks/{upid}/status")
        assert _refused("delta", create=True).startswith('A VM named "delta" (VMID 9020) is being cloned')
        # Proxmox's own holds its lock and no name yet, until the worker writes the rest: it may be any name's.
        _pve(fake.base, "PUT", "fake/unnamed", vmid=9020, configuration=1)
        sentence = _refused("echo", create=True)
    finally:
        _pve(fake.base, "PUT", "fake/task-end")
    assert sentence.startswith("VMID 9020 is being cloned, its configuration under lock: clone and naming no VM yet")
    assert "it may be one named echo" in sentence


def test_the_count_of_vms_an_agent_made_counts_the_fleet_s_own(fake) -> None:
    _record(fake, ALPHA, name="alpha", made_by_agent=True)
    _record(fake, BETA, name="beta", made_by_agent=True)
    # A copy of beta's record in another member's notes is not the fleet's, and counts nothing.
    _vm(fake, 9013, "copy")
    _record(fake, 9013, name="beta", uuid=_uuid(fake, BETA), made_by_agent=True)
    with _host() as host:
        assert fleet.count_made_by_agent(host) == 2


# ------------------------------------------------------------------------------ another host of the fleet ----


@pytest.fixture
def nuc(home, tmp_path, fake, pki):
    """A second host of the fleet, nuc, its own fake Proxmox with delta a member of its pool: its address."""
    directory = tmp_path / "nuc"
    directory.mkdir()
    for base in fake_fleet(directory, engine=True, certificate=(pki["cert"], pki["key"]), enforce=True):
        whole_fleet(home, base, directory, pki, host="nuc", fleet=fake.made.fleet)
        _pve_vm(base, 9020, "delta")
        _pve(base, "PUT", "fake/pool-member", vmid=9020, pool=ENGINE_POOL)
        yield base


def _free_port() -> int:
    """A port of the loopback's that nothing listens at."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _aliases(*blocks: tuple[str, str]) -> None:
    """The managed SSH config under this test's home, each block an alias recording its host."""
    folder = paths.user_home(os.environ) / ".ssh"
    folder.mkdir(exist_ok=True)
    text = "".join(
        f"# BEGIN agent-warehouse: {name}\n# origin: {origin}\nHost {name}\n    HostName 192.0.2.99\n"
        f"# END agent-warehouse: {name}\n"
        for name, origin in blocks
    )
    (folder / "agent-warehouse.conf").write_text(text)


def test_a_name_another_host_s_alias_records_is_refused_before_proxmox_is_asked(fake, nuc) -> None:
    _aliases(("delta", "nuc"))
    before = fake.sent()
    sentence = _refused("alpha", "delta", create=True)
    assert sentence.startswith("delta is a VM of nuc, as the SSH alias of the name records in")
    assert fake.sent() == before


def test_a_name_another_host_has_is_refused_with_today_s_sentence(fake, nuc) -> None:
    assert _refused("delta", create=True) == (
        "delta is a VM of nuc already, and a VM name belongs to one host: aw deploy delta --host nuc runs it there, or"
        " give this one another name"
    )
    # A name nuc does not have is one to make here.
    assert _requested("echo", create=True).new == ("echo",)


def _anchorless(host: str) -> None:
    """host keeps no anchor, so that its client verifies against the computer's certificates, with the file tls_ca_file
    names added: the setting names a file that is not there."""
    where = paths.home(REPO)
    layout = hosts.Layout(where)
    hosts.write(layout, host, layout.state(host).digest, anchor=None)
    assert layout.anchor(host, layout.fields(host)) is None
    missing = str(where.root / "no-such-ca.pem")
    overrides.set(where, "tls_ca_file", missing, None, overrides.read(where, None).client.digest)


def test_a_file_of_certificates_that_cannot_be_used_is_said_on_each_road_never_a_traceback(fake, nuc) -> None:
    # Another host's, while it asks whether that host has a VM of the name: said, and passed.
    _anchorless("nuc")
    found = _requested("delta", create=True)
    assert found.new == ("delta",) and found.said[-1].startswith("nuc could not be read")
    # The run's host's, as it opens it: one sentence, which names the setting.
    where = paths.home(REPO)
    reached = hosts.reach(hosts.Layout(where), Request())
    anchorless = dataclasses.replace(
        reached, anchor=None, fields=dataclasses.replace(reached.fields, trust_kind=None, fingerprint="")
    )
    with pytest.raises(fleet.Refused) as refused:
        fleet.connect(where, anchorless)
    assert refused.value.sentence.startswith("pve's API cannot be reached as its files say:")
    assert "tls_ca_file" in refused.value.sentence


def test_the_other_hosts_give_their_machines_not_stopped_and_a_host_not_read_with_why(fake, nuc) -> None:
    """GitHub's count of the fleet's other hosts (card G12d): each pool listed once with its host's own token, a
    stopped VM left out; a host whose listing is refused, or that cannot be opened, named with why, nothing of it
    counted. Each VM by its name and VMID, so that two of one name are two (review 250, 1 and 3)."""
    for vmid in (9021, 9022, 9023):
        _pve_vm(nuc, vmid, "echo", running=True, agent_polls=0)
        _pve(nuc, "PUT", "fake/pool-member", vmid=vmid, pool=ENGINE_POOL)
    _pve(nuc, "PUT", "fake/unnamed", vmid=9023)
    running = (("nuc", "echo (VMID 9021)"), ("nuc", "echo (VMID 9022)"), ("nuc", "the VM with no name (VMID 9023)"))
    with _host() as host:
        assert fleet.elsewhere(host) == fleet.Elsewhere(running)
        # Its own token refused its pool (experiment 6a; card B39): that host unread, as any refusal leaves it.
        grant = {"path": f"/pool/{ENGINE_POOL}", "roles": ENGINE_ROLE, "tokens": TOKEN}
        _pve(nuc, "PUT", "access/acl", **grant, delete=1)
        [(other, why)] = fleet.elsewhere(host).unread
        assert other == "nuc" and "(403)" in why, why
        _pve(nuc, "PUT", "access/acl", **grant)
        _pve(nuc, "PUT", "fake/refuse", suffix="pools", methods="GET")
        [(other, why)] = fleet.elsewhere(host).unread
        assert other == "nuc" and "refused by the fixture" in why, why
    _anchorless("nuc")
    with _host() as host:
        found = fleet.elsewhere(host)
    assert found.running == () and [other for other, _ in found.unread] == ["nuc"] and found.unread[0][1], found


def test_an_opened_host_s_repr_holds_nothing_of_the_environment(fake, monkeypatch) -> None:
    # A proxy that needs a password is given in HTTPS_PROXY, as every secret a person exported is in the environment.
    mark = "pw-g28-repr-mark"
    monkeypatch.setenv("HTTPS_PROXY", f"http://someone:{mark}@proxy.example:3128")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("G28_EXPORTED", f"{mark}-exported")
    where = paths.home(REPO)
    with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as host:
        shown = repr(host)
    assert mark not in shown and "HTTPS_PROXY" not in shown and "G28_EXPORTED" not in shown
    # Nor the run's values (card G7's), a path among them made from HOME and vm_ssh_options what a person wrote.
    assert "vm_ssh_route" not in shown and "values=" not in shown
    assert shown.startswith("Host(name='pve'")


def test_an_opened_host_keeps_what_its_route_is_settled_from(fake) -> None:
    # Card G7's fields, which engine/routes.py settles a route from, carried with the opening of a host into
    # fleet/opened.py (card G28): the fleet's home, host.yml as it was read, and the run's values, read-only.
    where = paths.home(REPO)
    reached = hosts.reach(hosts.Layout(where), Request())
    with opened.connect(where, reached) as host:
        assert host.home == where and host.fields == reached.fields
        assert host.values["vm_ssh_route"] == overrides.resolve(where, reached.host.name)["vm_ssh_route"]
        assert host.values["vm_ssh_route"].value == "direct"
        with pytest.raises(TypeError):
            host.values["vm_ssh_route"] = overrides.Value("vm_ssh_route", "host", overrides.RUN)


def test_the_engine_opens_a_host_and_judges_a_member_by_what_status_may_import() -> None:
    # One way to open a host and one ownership rule, which status reads by too (card G16): the engine's are those.
    assert (fleet.connect, fleet.Host, fleet.Refused) == (opened.connect, opened.Host, opened.Refused)
    assert issubclass(fleet.NotOwned, opened.Refused) and fleet.Owned is ownership.Owned
    assert fleet.IDENTITY == ownership.IDENTITY and fleet.KIND == ownership.KIND


def test_a_host_that_does_not_answer_is_said_and_passed(fake, nuc) -> None:
    said = (
        "nuc could not be read, so whether it has a VM of these names is not known: its alias, once written, records it"
    )
    # Its own token refused its pool (experiment 6a; card B39), as one that does not answer at all (review 462, 7).
    _pve(nuc, "PUT", "access/acl", path=f"/pool/{ENGINE_POOL}", roles=ENGINE_ROLE, tokens=TOKEN, delete=1)
    found = _requested("delta", create=True)
    assert found.new == ("delta",) and found.said[-1] == said
    with_port(_free_port(), "nuc")
    found = _requested("delta", create=True)
    assert found.new == ("delta",)
    assert found.said[-1] == said


# --------------------------------------------------------------------------------------- the pool's mark ----


def test_a_pool_whose_mark_names_a_control_vm_refuses_a_changing_run_before_anything_else(fake) -> None:
    controller = "11111111-1111-4111-8111-111111111111"
    mark_pool(fake.base, fake.made.fleet, controller=controller)
    before = fake.sent()
    assert _refused() == f"this fleet has a control VM ({controller}): change it there, or retire it"
    asked = [call["path"] for call in fake.calls()[before:]]
    assert all("/qemu/" not in path for path in asked), asked
    # A run that changes nothing reads it.
    assert sorted(_by_name(_requested(change=False))) == ["alpha", "beta", "gamma"]


def test_a_pool_with_no_mark_or_another_fleet_s_refuses_a_changing_run(fake) -> None:
    _pve(fake.base, "PUT", "pools", poolid=ENGINE_POOL, comment="a note of the person's own")
    assert "carries no mark of a fleet" in _refused("alpha")
    mark_pool(fake.base, "22222222-2222-4222-8222-222222222222")
    assert "the pool's mark names another fleet" in _refused("alpha")
    # A run that changes nothing reads it.
    assert [target.name for target in _requested("alpha", change=False).targets] == ["alpha"]


# -------------------------------------------------------------------------------------- the rules by scans ----


def _functions(path: Path = FLEET) -> dict[str, ast.FunctionDef]:
    tree = ast.parse(path.read_text())
    return {node.name: node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}


def _reading(attribute: str, path: Path = FLEET, caught: bool = True) -> set[str]:
    """The functions of the module at path, engine/fleet.py unless told, that read attribute of anything; without
    caught, of anything but the name an except clause of that function binds."""
    found = set()
    for name, function in _functions(path).items():
        bound = set() if caught else {h.name for h in ast.walk(function) if isinstance(h, ast.ExceptHandler) and h.name}
        if any(
            isinstance(node, ast.Attribute)
            and node.attr == attribute
            and not (isinstance(node.value, ast.Name) and node.value.id in bound)
            for node in ast.walk(function)
        ):
            found.add(name)
    return found


def test_requested_returns_a_target_for_a_change_through_owned_and_the_one_rule_alone_decides() -> None:
    called = {
        node.func.id
        for node in ast.walk(_functions()["requested"])
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert "owned" in called
    # The one check is pve/ownership.py's refusal, which owned raises: nothing here holds a record to the VM it is in,
    # and there no function but refusal reads the UUID a record names (and build_refusal, built_refusal and
    # aged_refusal, which judge a build VM and an image by the same rule, and replaced_refusal, card E17's), nor makes
    # an Owned but owned, built, aged (card E18) and replaced, nor a Building but building, each through its own type's
    # constructor alone.
    assert _reading("uuid") == set() and _reading("record_uuid", OWNERSHIP) == {
        "refusal",
        "build_refusal",
        "built_refusal",
        "aged_refusal",
        "replaced_refusal",
    }
    tree = ast.parse(OWNERSHIP.read_text())
    scopes = [("", tree.body), *((node.name, node.body) for node in tree.body if isinstance(node, ast.ClassDef))]
    minted = ("owned", "built", "aged", "replaced")
    for key, makers, made in (("_MINT", minted, "Owned"), ("_BUILDING", ("building",), "Building")):
        making = {
            (scope, function.name)
            for scope, body in scopes
            for function in body
            if isinstance(function, ast.FunctionDef)
            and any(isinstance(node, ast.Name) and node.id == key for node in ast.walk(function))
        }
        assert making == {(made, "__init__"), *(("", maker) for maker in makers)}, (key, making)


def test_nothing_here_reads_a_label_or_the_listing_s_status_for_a_decision() -> None:
    tree = ast.parse(FLEET.read_text())
    labels = [node.lineno for node in ast.walk(tree) if isinstance(node, ast.Attribute) and node.attr == "tags"]
    named = [
        node.lineno for node in ast.walk(tree) if isinstance(node, ast.Constant) and node.value in ("vm_label", "tags")
    ]
    assert labels == [] and named == []
    # A VM's state is read from its own endpoint, in _running; another host's, which no run here changes, its listing's.
    # A refusal's HTTP status, read on the name an except clause binds (_pool's 401 or 403), is no VM's (review 462, 4).
    assert _reading("status", caught=False) == {"_running", "elsewhere"}


# ------------------------------------------------------------ the machines machines.yml lists ----

LISTED = "nas:\n  address: nas.example.net\n  user: admin\npi:\n  address: 192.0.2.50\n  user: pi\n  port: 2222\n"


class _Refusing:
    """A Proxmox client that refuses every request: anything asked of it fails the test."""

    def __getattr__(self, name: str) -> object:
        raise AssertionError(f"Proxmox was asked for {name}")


def _listing(text: str) -> None:
    (paths.fleet_dir(paths.home(REPO)) / machines.FILE).write_text(text)


def test_a_listed_machine_is_a_target_of_its_own_read_with_no_proxmox_call_changing_or_not(fake) -> None:
    _listing(LISTED)
    before = fake.sent()
    with _host() as host:
        refusing = dataclasses.replace(host, client=_Refusing())
        found = fleet.requested(refusing, ["pi", "NAS"], change=False)
        # A changing read gives the machine too: its workflow holds it to the run's decision (adoption.kept, J7).
        changing = fleet.requested(refusing, ["pi"])
        assert fake.sent() == before
        mixed = fleet.requested(host, ["alpha", "pi"], change=False)
    pi, nas = found.targets
    assert changing.targets == (pi,)
    assert (pi.kind, pi.identity, pi.host, pi.address, pi.user, pi.port, pi.vmid) == (
        fleet.MACHINE,
        runner.listed_identity("pi"),
        fleet.LISTED,
        "192.0.2.50",
        "pi",
        2222,
        0,
    )
    assert (nas.identity, nas.address, nas.port) == ("agent-warehouse-machine-nas", "nas.example.net", 22)
    assert pi.member is None and pi.owned is None and locks.machine_lock(*pi.lock) == "machine-machines@pi"
    assert [(each.name, each.kind) for each in mixed.targets] == [("alpha", fleet.KIND), ("pi", fleet.MACHINE)]


def test_a_listed_machine_that_carries_a_vm_s_name_is_refused(fake) -> None:
    # As a VM's alias records it, in any letters' case (review 326's low 6), Proxmox asked nothing; as the pool lists
    # it, where the pool is read for the request's other names.
    _listing(LISTED)
    _aliases(("pi", "pve"))
    before = fake.sent()
    with pytest.raises(fleet.Refused, match="pi is the name of a VM of the fleet's"):
        _requested("PI", change=False)
    assert fake.sent() == before
    _listing(LISTED + "beta:\n  address: 192.0.2.51\n  user: pi\n")
    with pytest.raises(fleet.Refused, match="beta is the name of a VM of the fleet's"):
        _requested("alpha", "nas", change=False)


def _left(where: paths.Home) -> list[Path]:
    """The run's jobs and locks under the fleet's state: none made by a run refused before its lock."""
    folders = [folder for folder in (paths.jobs_dir(where), paths.locks_dir(where)) if folder.exists()]
    return sorted(path for folder in folders for path in folder.iterdir())


def test_a_bare_deploy_in_a_fleet_with_no_proxmox_host_is_refused_before_its_lock(fake, home) -> None:
    # Review 326's high 2 and low 8, review 328's low 5: refused in one sentence before the fleet's hosts are read
    # (none here), nothing made, naming the machines listed (code opens one since card J12, login signs one in, J10).
    _listing(LISTED)
    where = paths.home(REPO)
    hosts_dir = paths.fleet_dir(where) / "hosts"
    hosts_dir.rename(hosts_dir.with_name("hosts-aside"))
    before = _left(where)
    bare = run_aw("deploy", home=home)
    assert _left(where) == before
    assert bare.returncode == 1 and "error: this fleet has no Proxmox host, so a deploy" in bare.stderr, bare
    assert "(nas, pi are listed)" in bare.stderr, bare


def test_a_default_name_or_a_name_with_an_underscore_never_reaches_a_listed_machine_s_lock(fake, home) -> None:
    # Review 328's highs: a default VM's name that machines.yml lists is refused by deploy and destroy before their
    # lock, their job and the host's store; and machines.yml refuses a name with _, which the command line reads as -.
    _listing(LISTED)
    where = paths.home(REPO)
    before, sent = _left(where), fake.sent()
    deployed = run_aw("deploy", "--set", "vm_default_name=pi", home=home)
    deleted = run_aw("destroy", "--set", "vm_default_name=pi", home=home)
    _listing(LISTED + "my_box:\n  address: 192.0.2.52\n  user: pi\n")
    underscore = run_aw("code", "my_box", home=home)
    assert _left(where) == before and fake.sent() == sent
    assert "\nerror: vm_default_name is pi, a machine machines.yml lists, and a deploy reaches" in deployed.stderr
    assert "\nerror: pi is a machine machines.yml lists, which the product never owns" in deleted.stderr, deleted
    assert underscore.returncode == 1 and "a machine's name has no underscore" in underscore.stderr, underscore


def test_a_hypervisor_s_option_and_a_deletion_of_a_listed_machine_are_refused_and_nothing_is_sent(fake, home) -> None:
    _listing(LISTED)
    before = fake.sent()
    sized = run_aw("deploy", "pi", "--cores", "4", home=home)
    deleted = run_aw("destroy", "pi", home=home)
    assert fake.sent() == before
    assert sized.returncode == deleted.returncode != 0, (sized, deleted)
    assert "\nerror: --cores sizes a new VM, and pi is a machine machines.yml lists" in sized.stderr, sized
    assert sized.stderr.endswith(" deploy pi without it\n"), sized
    assert "\nerror: pi is a machine machines.yml lists, which the product never owns" in deleted.stderr, deleted


def test_a_hostless_fleet_s_vault_key_is_opened_one_way_by_the_listed_machines_settings(monkeypatch, tmp_path) -> None:
    """Review 692's L4: fleet.alone_key, the opener of open_machines and the hand-over of machines alone, resolves the
    listed machines' settings where it is given none, and opens the key they name with the terminal it is given."""
    resolved: list[tuple[object, ...]] = []
    opened_with: list[dict[str, object]] = []
    named = {
        "vault_key_file": overrides.Value("vault_key_file", "/k", "default"),
        "vault_key_command": overrides.Value("vault_key_command", [], "default"),
    }

    def resolve(home, scope, *_a, **_k):
        resolved.append((home, scope))
        return named

    def open_(home, **given):
        opened_with.append(given)
        return "the key"

    monkeypatch.setattr(fleet.overrides, "resolve", resolve)
    monkeypatch.setattr(fleet.vaultkey, "open", open_)
    assert fleet.alone_key(tmp_path, {}, terminal=False) == "the key" and resolved == [(tmp_path, overrides.ADOPTED)]
    assert opened_with[-1] == {"key_file": "/k", "key_command": [], "environ": {}, "aside": None, "terminal": False}
    assert fleet.alone_key(tmp_path, {}, named) == "the key" and len(resolved) == 1 and opened_with[-1]["terminal"]
