"""aw status through the Proxmox host (lib/claude_vm/route.py, status/engine.py's route), on E4's fleet folder against
the fake Proxmox, the host a stand-in hop (tests/unit/aw_machine.py's hop) at the fake's own address.

Under vm_ssh_route: host, a VM is read through the hop: the hop's own ssh checks its master and logs in before the
probes, asking nothing, holding the host's key to what this computer knows, with the key given for the host, on a socket
in the person's control directory, and the VM's ssh goes through it by a forward of the hop's; a hop that refuses the
login is one line, and no VM is reached; a VM the hop refuses to forward to gets the hop's words, and no connection is
stopped; a run with nothing to read over ssh logs in nowhere. Every run here has the ssh stand-in of its machines first
on PATH.
"""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from aw_kit import run_aw
from aw_machine import LOOPBACK, Machine, filed, hop, hop_modes, machine, planted, ssh_stand_in
from fleet_fixture import Template, recorded
from harness import REPO, _pve
from pki import proxmox_pki
from test_aw_status_inputs import _put
from test_aw_status_pool import _made, _report

from claude_vm.cli import status_inputs
from claude_vm.fleet import hosts, paths


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


# Made again on each worker that needs it, joining no group: the folder of the fleet whole_fleet copies.
EACH_WORKER = {"worker_fleet"}


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet whole_fleet copies for this module's tests on this worker (fleet_fixture.Template)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@pytest.fixture
def made(home, tmp_path, pki, engine_guard, worker_fleet):
    """E4's whole fleet against the fake, its pool's members with their records; a refusing ssh first on PATH."""
    yield from _made(home, tmp_path, pki, engine_guard, worker_fleet)


@pytest.fixture
def short() -> Iterator[Path]:
    """A folder whose path is short enough for the hop's socket in a home's .ansible/cp (paths.control_dir)."""
    folder = Path(tempfile.mkdtemp(prefix="aw-", dir="/tmp"))
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


def _through(made, home, tmp_path, short) -> tuple[Machine, Machine, Path]:
    """The hop, pve, at the fake's address with its key filed here, and alpha, a machine its VM reports with its own
    key filed; the home then copied to short, where the hop's socket fits: (pve, alpha, that home)."""
    _pve(made.base, "PUT", "fake/agent-ready-after", polls=0)
    pve = hop(tmp_path / "machines", address=LOOPBACK)
    alpha = machine(tmp_path / "machines", "alpha")
    planted(made.base, 9010, alpha)
    recorded(made.base, (9010,))
    filed(alpha, home.joinpath(*hosts.ALIASES).parent / status_inputs.KNOWN_HOSTS)
    key = tmp_path / "id_hop"
    key.write_text("not a key: never read by the stand-in\n")
    _put(paths.home(REPO), "ssh_identity_file", str(key))
    with (home / ".ssh" / "known_hosts").open("a") as file:
        file.write(f"{LOOPBACK} {pve.key}\n")
    shutil.copytree(home, short / "h", symlinks=True)
    return pve, alpha, short / "h"


def _status(home: Path, short: Path, *machines: Machine):
    """aw status through the hop from home, the stand-ins' ssh first on its PATH."""
    first = (ssh_stand_in(short / "ssh", list(machines)),)
    return run_aw("status", *ROUTED, home=home, first_on_path=first, timeout=180)


ROUTED = ("alpha", "--json", "--only", "sign-ins,system", "--set", "vm_ssh_route=host")


def _outcomes(made_machine: Machine) -> list[str]:
    return [call["outcome"] for call in made_machine.calls()]


def test_through_the_proxmox_host_a_vm_is_read_by_the_hop_s_forward_and_no_key_is_taken(made, home, tmp_path, short):
    pve, alpha, second = _through(made, home, tmp_path, short)
    ran = _status(second, short, pve, alpha)
    report = _report(ran)
    [vm] = report["vms"]
    said = [(it["text"], it["command"]) for it in report["attention"] if it["vm"] == "proxmox"]
    assert vm["ssh"]["reached"], (said, vm["ssh"], _outcomes(pve), _outcomes(alpha), ran.stderr[-2000:])
    # The login, before the probes: the hop's own ssh holds the host's key to what this computer knows.
    assert _outcomes(pve)[:3] == ["-O check", "a master, opened", "-O check"], _outcomes(pve)
    # Its own ssh asks nothing, takes the key given for the host, and shares one connection on a socket in the
    # control directory of the person's home.
    control = second / ".ansible" / "cp"
    for call in pve.calls():
        argv = call["argv"]
        options = [argv[at + 1] for at, word in enumerate(argv) if word == "-o"]
        assert "StrictHostKeyChecking=yes" in options and "BatchMode=yes" in options, argv
        assert argv[argv.index("-i") + 1] == str(tmp_path / "id_hop"), argv
        assert any(option.startswith(f"ControlPath={control}/") for option in options), argv
    assert f"forward {alpha.address}:22" in _outcomes(pve), _outcomes(pve)
    assert "ran" in _outcomes(alpha), _outcomes(alpha)


@pytest.mark.parametrize(
    ("login", "forward", "said"),
    [
        # The fault each case catches: a VM read with no hop to read it by, and one whose hop refused it said in the
        # VM's own words.
        ("refused", "answer", "which could not be used as the hop"),
        ("open", "prohibited", "refused to forward to"),
    ],
    ids=["login-refused", "forward-prohibited"],
)
def test_a_hop_that_refuses_is_said_in_its_own_words_and_no_vm_is_reached(
    made, home, tmp_path, short, login, forward, said
):
    pve, alpha, second = _through(made, home, tmp_path, short)
    hop_modes(pve, login=login, forward=forward)
    report = _report(_status(second, short, pve, alpha))
    unread = [it["text"] for it in report["attention"] if it["vm"] == "alpha" and it["level"] == "unread"]
    assert unread and all(said in text for text in unread), report["attention"]
    if login == "refused":
        [line] = [it for it in report["attention"] if it["vm"] == "proxmox" and "could not log in" in it["text"]]
        assert line["level"] == "problem" and "the VMs' hop" in line["text"], line
    assert "-O stop" not in _outcomes(pve) and "ran" not in _outcomes(alpha), (_outcomes(pve), _outcomes(alpha))


@pytest.mark.parametrize(
    "words",
    [("--only", "vms"), ("gamma", "--only", "sign-ins")],
    ids=["the-api-sections-alone", "no-vm-running"],
)
def test_a_run_with_no_vm_to_read_over_ssh_makes_no_login_and_checks_no_hop(made, home, tmp_path, short, words):
    # Only the API's sections, or gamma, stopped, alone: nothing to read over ssh, so neither the hop nor a VM is asked.
    pve, alpha, second = _through(made, home, tmp_path, short)
    first = (ssh_stand_in(short / "ssh", [pve, alpha]),)
    ran = run_aw("status", *words, "--json", "--set", "vm_ssh_route=host", home=second, first_on_path=first)
    _report(ran)
    assert pve.calls() == [] and alpha.calls() == []
