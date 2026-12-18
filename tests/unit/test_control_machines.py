"""control's hand-over of the fleet's VMs (lib/claude_vm/control/machines.py, card L19; §16.11), against the fake
Proxmox (tests/molecule/fake_pve_api.py) with a whole fleet folder and F30's stand-in machines: the VMs the fleet owns
listed, a member with no record left out; each VM given the fleet's key in the product's form beside the person's, on
its automation account where its record names one and vm_user's otherwise, and its cloud-init keys in Proxmox set to
the fleet's key alone as the administrator; a VM with no address refused, the VMs before it done; a run again held."""

from __future__ import annotations

import asyncio
import base64
import os
import struct
import threading
import urllib.parse
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_machine import also_takes, filed, machine, planted, ssh_stand_in
from fleet_fixture import Template
from harness import REPO, _pve
from pki import proxmox_pki
from test_aw_destroy import ALPHA, BETA, GAMMA, _fleet, _record, _vm

from claude_vm.control import machines
from claude_vm.engine import fleet
from claude_vm.fleet import hosts, paths
from claude_vm.guest import keys
from claude_vm.hosts.model import Request
from claude_vm.pve import access, pin
from claude_vm.runs import job as jobs
from claude_vm.runs import rundir
from claude_vm.secret import Secret

ADMIN = "admin@pve"
# Low in entropy, so that gitleaks takes it for no key.
PASSWORD = "unit-test-administrator-password"
FLEET_ID = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
CONTROLLER = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
DELTA = 9013


def _line(seed: int, comment: str = "") -> str:
    blob = struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", 32) + bytes(range(seed, seed + 32))
    return f"ssh-ed25519 {base64.b64encode(blob).decode()}" + (f" {comment}" if comment else "")


FLEET_KEY, PERSON = _line(64), _line(128, "me@laptop")
PRODUCT = f"{FLEET_KEY} agent-warehouse:fleet={FLEET_ID}:controller={CONTROLLER}"
EACH_WORKER = {"worker_fleet"}


def _login(argv: list[str]) -> str:
    """The account an ssh line logs in as (runner's -l)."""
    return argv[argv.index("-l") + 1] if "-l" in argv else ""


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


def test_each_vm_takes_the_fleet_s_key_beside_the_person_s_and_proxmox_s_keys_are_the_fleet_s_alone(
    home, tmp_path: Path, pki, worker_fleet, job, monkeypatch, engine_guard
) -> None:
    """alpha's record names the automation account aw, beta's none; gamma is stopped; delta is a member of the pool
    with no record. The list is alpha, beta and gamma; alpha takes the line as aw and beta as vm_user, each keeping the
    person's line, and Proxmox's keys of each, the person's, become the fleet's alone; gamma, with no address, is
    refused, the two before it done. A run again finds alpha's line held and writes nothing."""
    monkeypatch.setattr(machines, "PYTHON", "python3")
    monkeypatch.setattr(machines, "SUDO", "sudo")
    root = tmp_path / "machines"
    for fake, _ in _fleet(home, tmp_path, pki, template=worker_fleet):
        _vm(fake, DELTA, "delta")
        _pve(fake.base, "PUT", "fake/administrator", userid=ADMIN, password=PASSWORD)
        made = {}
        for vmid, name, automation in ((ALPHA, "alpha", "aw"), (BETA, "beta", "")):
            made[name] = machine(root, name)
            planted(fake.base, vmid, made[name])
            _record(fake, vmid, name=name, automation=automation)
            _pve(fake.base, "PUT", f"nodes/pve/qemu/{vmid}/config", sshkeys=urllib.parse.quote(f"{PERSON}\n", safe=""))
            filed(made[name], Path(os.environ["HOME"]) / ".ssh" / "agent-warehouse.known_hosts")
            (made[name].home / ".ssh").mkdir(mode=0o700, exist_ok=True)
            (made[name].home / ".ssh" / "authorized_keys").write_text(f"{PERSON}\n")
        also_takes(root, made["alpha"], "aw")
        engine_guard.first_on_path(ssh_stand_in(root, list(made.values())))
        done: list[str] = []
        ctx = SimpleNamespace(job=job, emit=job.emit, stopping=threading.Event())
        key = keys.parsed(FLEET_KEY)
        assert key is not None
        where, gamma = paths.home(REPO), fake.config(GAMMA).get("sshkeys")
        with (
            fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as host,
            access.login(fake.base, pin.kept(pki["ca"]), ADMIN, Secret(PASSWORD)) as admin,
        ):
            names = machines.listed(host)
            assert names == ("alpha", "beta", "gamma")
            ids = {"fleet_id": FLEET_ID, "controller": CONTROLLER, "done": done.append}
            with pytest.raises(machines.Refused) as refused:
                asyncio.run(machines.handed(ctx, host, admin, names, key, **ids))
            assert str(refused.value) == machines.UNADDRESSED.format(name="gamma")
            assert done == ["alpha", "beta"]
            for name in ("alpha", "beta"):
                assert (made[name].home / ".ssh" / "authorized_keys").read_text() == f"{PERSON}\n{PRODUCT}\n"
            for name, account in (("alpha", "aw"), ("beta", "dev")):
                logins = {_login(each["argv"]) for each in made[name].calls()} - {""}
                assert logins == {account}, (name, logins)
            for vmid in (ALPHA, BETA):
                assert urllib.parse.unquote(fake.config(vmid)["sshkeys"]).strip() == FLEET_KEY
            assert fake.config(GAMMA).get("sshkeys") == gamma
            written = len(fake.writes())
            again = asyncio.run(machines.handed(ctx, host, admin, ("alpha",), key, **ids))
            assert again == (machines.KEYED.format(name="alpha", account="aw", file=".ssh/authorized_keys"),)
            assert len(fake.writes()) == written and done == ["alpha", "beta", "alpha"]
            assert (made["alpha"].home / ".ssh" / "authorized_keys").read_text() == f"{PERSON}\n{PRODUCT}\n"
