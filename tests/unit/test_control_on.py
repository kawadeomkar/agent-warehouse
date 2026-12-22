"""control --on <machine> refused before anything, and what every plan of control's says plainly (card L20c,
lib/claude_vm/control/on.py; docs/architecture/engine/11-control.md §16.11; N-23 section 13's points 10, 21 and 23).

Every case runs in this process against a fleet in the test's own home (conftest.py's aw_home): one host, nuc, at a
made-up name of its own, and machines.yml written by the test.

- By name: this computer (localhost, a loopback or unspecified address, its own host name), a machine machines.yml
  lists (its name or its address, in any case and with a trailing dot) and the fleet's Proxmox host (its folder's name
  or its address); a machine none of them names is refused as not built, nothing asked or changed; a control VM's
  option (--rebuild too) given with --on; machines.yml that cannot be read.
- The plan: the second copy (never beside one that runs; a rebuild's plan says its own words) and the person (a
  passkey no agent gives) always, and, where the fleet has adopted machines, what is weaker on them, never pointing a
  computer that never learnt of the controller at control (review 628); L19's plan says them after its VMs.
"""

from __future__ import annotations

import socket

import pytest
import yaml
from harness import REPO

from claude_vm.control import bootstrap, names, on
from claude_vm.fleet import machines, paths
from claude_vm.guest import account
from claude_vm.schema import check as checks

HOST_ADDRESS = "pve-lab.example.net"
LISTED = "pi:\n  address: 192.0.2.40\n  user: me\nbuild-box:\n  address: build.example.net\n  user: dev\n"


@pytest.fixture
def home() -> paths.Home:
    where = paths.home(REPO)
    folder = paths.fleet_dir(where) / "hosts" / "nuc"
    folder.mkdir(parents=True)
    fields = {"address": HOST_ADDRESS, "token_user": "aw@pve", "token_id": "aw"}
    (folder / "host.yml").write_text(yaml.safe_dump(fields))
    (paths.fleet_dir(where) / machines.FILE).write_text(LISTED)
    return where


@pytest.mark.parametrize(
    ("given", "sentence"),
    [
        ("localhost", on.HERE.format(machine="localhost")),
        ("127.0.0.1", on.HERE.format(machine="127.0.0.1")),
        ("127.0.0.2", on.HERE.format(machine="127.0.0.2")),
        ("127.1", on.HERE.format(machine="127.1")),
        ("0.0.0.0", on.HERE.format(machine="0.0.0.0")),
        ("LocalHost.LocalDomain.", on.HERE.format(machine="LocalHost.LocalDomain.")),
        (socket.gethostname(), on.HERE.format(machine=socket.gethostname())),
        ("PI", on.MEMBER.format(machine="PI", how="the name of", name="pi")),
        ("build.example.net.", on.MEMBER.format(machine="build.example.net.", how="the address of", name="build-box")),
        ("192.0.2.40", on.MEMBER.format(machine="192.0.2.40", how="the address of", name="pi")),
        ("nuc", on.HOST.format(machine="nuc", how="the name of", host="nuc")),
        ("Pve-Lab.example.net", on.HOST.format(machine="Pve-Lab.example.net", how="the address of", host="nuc")),
        ("ctl.example.net", ""),
        ("pi.example.net", ""),
    ],
)
def test_a_controller_never_goes_on_this_computer_a_fleet_member_or_its_proxmox_host_by_name(home, given, sentence):
    assert on.refusal(home, given) == sentence


def test_control_on_is_refused_before_anything_and_says_why_first(home, capsys) -> None:
    assert checks.check("control", {"on": "ctl.example.net"}) is None
    cases = [
        ({"on": "pi"}, on.MEMBER.format(machine="pi", how="the name of", name="pi")),
        ({"on": "ctl.example.net"}, on.UNBUILT),
        ({"on": "pi", "address": "192.0.2.20/24", "no_tpm": True}, on.ALONE.format(flags="--address and --no-tpm")),
        ({"on": "ctl.example.net", "rebuild": "~/controller.age"}, on.ALONE.format(flags="--rebuild")),
    ]
    for values, sentence in cases:
        assert bootstrap.control(None, **values) == bootstrap.EXITS["refused"]
        assert capsys.readouterr().err.strip() == sentence
    (paths.fleet_dir(home) / machines.FILE).write_text("pi: [\n")
    assert bootstrap.control(None, on="ctl.example.net") == bootstrap.EXITS["refused"]
    err = capsys.readouterr().err.strip()
    assert err.startswith("error: ") and err.endswith(": nothing was asked") and machines.FILE in err


def test_every_plan_says_the_second_copy_and_the_person_and_what_is_weaker_on_adopted_machines() -> None:
    assert on.said_plainly() == [on.SECOND, on.PERSON]
    weaker = [on.WEAKER.format(names="pi, build-box"), on.UNREACHED]
    assert on.said_plainly(["pi", "build-box"]) == [on.SECOND, on.PERSON, *weaker]
    assert "control VM on Proxmox" in on.SECOND and "at a terminal" in on.PERSON and "never learnt" in on.UNREACHED
    assert "beside one that runs" in on.SECOND and "control --rebuild" in on.SECOND and "take-over" not in on.SECOND
    assert "passkey it cannot give" in on.PERSON and "control" not in on.UNREACHED.replace("controller", "")
    assert on.said_plainly(["pi"], rebuilding=True) == [on.PERSON, on.WEAKER.format(names="pi"), weaker[1]]
    at = ("192.0.2.20/24", "192.0.2.1", "192.0.2.1")
    plan = bootstrap.Plan("nuc", "pve", 9000, "agents", "local-lvm", "scsi0", "aw-control", *at, False)
    told = bootstrap.lines(plan, 120, vms=("alpha",), adopted=("pi",))
    assert told[-5:] == [bootstrap.HANDING_VMS.format(names="alpha"), *on.said_plainly(["pi"])]
    assert bootstrap.lines(plan, 120)[-2:] == on.said_plainly()
    assert on.SECOND not in bootstrap.lines(plan, 120, rebuilding=True)


def test_the_bootstrap_account_the_helper_makes_is_the_one_the_hand_over_expires() -> None:
    """Card L20g: bootstrap-make's account (guest/account.py's) is names.BOOTSTRAP, which handover.py expires."""
    assert account.BOOTSTRAP == names.BOOTSTRAP
