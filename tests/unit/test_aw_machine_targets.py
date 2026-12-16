"""A machine machines.yml lists as a target of the engine (lib/claude_vm/engine/fleet.py's `listed_refusal`, card J3;
docs/architecture/engine/4-engine.md §16.4). All in this process, nothing started: each refusal's sentence by name,
before anything else of a run, for what only a VM takes (--cores, --memory, --disk, --start, --repos with the line to
write, --host beside a listed machine), a deletion of one, a deploy of one that configures nothing (--only provision;
card J7 lifted the rest, J12 --only ssh-config, J8a --check, the dry run of an adoption), a release of a VM (J13's
verb), and a deploy that names nothing in a fleet with no Proxmox host but its aliases; and nothing refused of a VM,
nor login's and code's run of one (cards J10, J12). The one check
(fleet.refusal, owned) says a listed machine is never the fleet's. The word a listed machine's host is (`fleet.LISTED`)
is the one its lock and its settings are named under and no host may take. The reads with a Proxmox that refuses every
request, and `aw deploy pi --cores 4` and `aw destroy pi`, are tests/unit/test_aw_fleet.py's, on a whole fleet.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from claude_vm.engine import fleet
from claude_vm.fleet import opened, overrides
from claude_vm.hosts import model
from claude_vm.runs import locks
from claude_vm.ssh import runner


def _listed(name: str) -> fleet.Target:
    return fleet.Target(
        kind=fleet.MACHINE,
        name=name,
        identity=runner.listed_identity(name),
        host=fleet.LISTED,
        node="",
        vmid=0,
        user="pi",
        address="192.0.2.50",
    )


EVERY = (_listed("pi"), _listed("nas"))
NOT_CONFIGURED = "error: --only provision makes and starts the fleet's VMs, and pi is a machine machines.yml lists,"


@pytest.mark.parametrize(
    ("verb", "values", "proxmox", "said"),
    [
        ("deploy", {"names": ["pi"], "cores": 4}, True, "error: --cores sizes a new VM, and pi is a machine"),
        ("deploy", {"names": ["pi"], "memory": 4096}, True, "error: --memory sizes a new VM"),
        ("deploy", {"names": ["pi"], "disk": 40}, True, "error: --disk sizes a new VM"),
        ("deploy", {"names": ["Pi"], "start": True}, True, "error: --start starts a VM Proxmox holds, and pi is"),
        (
            "deploy",
            {"names": ["pi", "alpha"], "repos": "a/b,c/d"},
            True,
            "error: --repos gives a new VM its repositories, and pi is a machine machines.yml lists: a listed"
            " machine's are its repos line in machines.yml, so write\n  pi:\n    repos: [a/b, c/d]",
        ),
        ("deploy", {"names": ["pi"], "push": "off"}, True, "error: --push is kept in a VM's record in Proxmox, and pi"),
        ("deploy", {"names": ["pi"], "host": "pve"}, True, "error: --host names the Proxmox host"),
        ("deploy", {"names": ["pi"], "only": "provision"}, True, NOT_CONFIGURED),
        ("deploy", {"names": ["pi"], "only": "ssh-config"}, True, None),
        ("deploy", {"names": [], "only": "ssh-config"}, False, None),
        ("deploy", {"names": ["pi"], "check": True}, True, None),
        ("deploy", {"names": ["pi"]}, True, None),
        ("deploy", {"names": ["pi"], "only": "configure", "adopt": True}, True, None),
        ("deploy", {"names": []}, False, "error: this fleet has no Proxmox host, so a deploy that names no machine"),
        ("destroy", {"names": ["pi", "nas"]}, True, "error: pi, nas are machines machines.yml lists, which the"),
        ("release", {"names": ["alpha"]}, True, "error: alpha is no machine machines.yml lists, and release lets"),
        ("deploy", {"names": ["alpha"], "cores": 4}, True, None),
        ("deploy", {"names": []}, True, None),
        ("destroy", {"names": ["alpha"]}, True, None),
        ("release", {"names": ["pi"]}, True, None),
        ("code", {"name": "pi"}, True, None),
        ("code", {"name": "pi", "host": "pve"}, True, "error: --host names the Proxmox host"),
        ("login", {"names": ["nas"]}, True, None),
        ("login", {"names": ["nas"], "host": "pve"}, True, "error: --host names the Proxmox host"),
        ("deploy", {"names": ["alpha"], "adopt": True}, True, "error: --adopt adopts a machine machines.yml lists"),
        ("deploy", {"names": ["alpha", "pi"], "adopt": True}, True, None),
        ("code", {"name": "alpha"}, True, None),
    ],
)
def test_what_only_a_vm_takes_is_refused_of_a_listed_machine_by_name(verb, values, proxmox, said) -> None:
    sentence = fleet.listed_refusal(verb, values, EVERY, proxmox=proxmox)
    if said is None:
        assert sentence is None
        return
    assert sentence is not None and sentence.startswith(said), sentence
    assert "\n" not in sentence or verb == "deploy" and "repos" in values
    # A command a sentence names is a Line the printer writes: the run's own, less the option refused.
    if "cores" in values or "host" in values:
        line = f" {verb} {(values.get('name') or values['names'][0]).lower()}"
        assert sentence.endswith((f"{line} without it", line)), sentence
    if verb == "release":
        assert sentence.endswith(" destroy alpha"), sentence
    if values.get("adopt"):
        # Review 379's low 4: --adopt beside no listed name is refused, never dropped unsaid.
        assert sentence.endswith(" deploy alpha does"), sentence
    if verb == "deploy" and not values["names"]:
        assert " deploy pi " in sentence and "(pi, nas are listed)" in sentence, sentence


def test_a_listed_machine_s_host_is_the_word_its_lock_and_settings_are_named_under_and_no_host_takes() -> None:
    assert fleet.LISTED == overrides.ADOPTED == locks.ADOPTED and fleet.LISTED in model.RESERVED
    assert locks.machine_lock(*EVERY[0].lock) == "machine-machines@pi"
    assert EVERY[0].said == "the machine pi"


def test_a_listed_machine_is_never_the_fleet_s_and_is_judged_without_a_traceback() -> None:
    # Review 326's high 2: the one check says so of a listed machine, where a target no read made raises.
    assert fleet.refusal(EVERY[0]) == "pi is a machine machines.yml lists, which the fleet never owns"
    with pytest.raises(fleet.NotOwned, match="which the fleet never owns"):
        fleet.owned(EVERY[0])


def test_a_line_naming_a_listed_machine_carries_no_host_flag_where_no_proxmox_host_was_opened() -> None:
    # Card J12, review 505's medium 4 (F3): the fleet opened with no Proxmox host names no host, however many it has.
    many = SimpleNamespace(many=lambda: True)
    flag = opened.Host.host_flag.fget
    assert flag(SimpleNamespace(name=fleet.LISTED, proxmox=False, layout=many)) == ""
    assert flag(SimpleNamespace(name="pve", proxmox=True, layout=many)) == "pve"
