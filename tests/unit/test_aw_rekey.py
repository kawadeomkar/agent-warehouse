"""init --rekey: this computer's public key put on VMs through Proxmox's cloud-init keys (lib/claude_vm/engine/rekey.py;
docs/architecture/engine/4-engine.md §16.4; card D16, built on base-next, experiment 43).

In-process: a key's line read as ssh reads one; the keys Proxmox keeps decoded from its percent-encoding, the key
added as a line, and a key whose base64 is there already, under any comment, never added twice; the plan's words.

On a whole fleet folder against the fake Proxmox (tests/molecule/fake_pve_api.py), the engine's token held to its
table, alpha running and gamma stopped: at a terminal, the names typed, alpha's keys written with the digest and alpha
restarted by Proxmox, gamma's written and gamma left stopped; with no terminal, nothing read or changed; names typed
that are not the VMs' change nothing; a configuration changed between the read and the write (Proxmox's 500 checksum
mismatch) refuses that VM alone and the run goes on to the next; a VM that holds the key already is neither written
nor restarted; a machine machines.yml lists refuses the run by name, the VMs named with it untouched and nothing asked
of Proxmox.
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import os
import struct
import subprocess
import threading
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_kit import aw_at_a_terminal, run_aw
from fleet_fixture import Template, whole_fleet
from harness import ENGINE_POOL, REPO, _pve, _pve_requests, fake_fleet
from pki import proxmox_pki

from claude_vm import proxmox
from claude_vm.engine import fleet, rekey
from claude_vm.engine.record import Record
from claude_vm.fleet import hosts, paths
from claude_vm.hosts.model import Request
from claude_vm.pve import pin
from claude_vm.pve import record as block
from claude_vm.runs import ask
from claude_vm.schema.words import EXITS, Line

ALPHA, BETA, GAMMA = 9010, 9011, 9012
BLOB = struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", 32) + bytes(range(32))
KEY = f"ssh-ed25519 {base64.b64encode(BLOB).decode()} me@new-laptop"
OTHER = "ssh-ed25519 " + base64.b64encode(struct.pack(">I", 11) + b"ssh-ed25519" + bytes(36)).decode() + " old"
AGAIN = Line("init", {"rekey": "alpha,gamma"})
WINDOW = (160, 50)


# ---------------------------------------------------------------- the keys ----


def test_a_key_s_line_is_read_as_ssh_reads_one() -> None:
    assert rekey.key_of(KEY) == ("ssh-ed25519", BLOB, "me@new-laptop")
    assert rekey.key_of(KEY.rsplit(" ", 1)[0])[2] == ""
    for text in ("", "ssh-ed25519", "ssh-ed25519 not*base64", "ssh-ed25519 ===="):
        with pytest.raises(ValueError):
            rekey.key_of(text)
    assert rekey.shown(KEY).startswith("ssh-ed25519 SHA256:") and rekey.shown(KEY).endswith(" (me@new-laptop)")


def test_the_key_is_added_as_a_line_to_the_keys_proxmox_keeps_and_never_twice() -> None:
    kept = urllib.parse.quote(OTHER + "\n\n", safe="")
    assert rekey.keys_with(kept, KEY) == f"{OTHER}\n{KEY}"
    assert rekey.keys_with("", KEY) == KEY
    # Proxmox may hold a key without its comment (experiment 42): its base64 is what names it.
    there = urllib.parse.quote(f"{OTHER}\n{KEY.rsplit(' ', 1)[0]}", safe="")
    assert rekey.keys_with(there, KEY) == ""


def test_the_plan_says_the_restart_the_new_instance_and_the_host_keys() -> None:
    def named(name: str) -> fleet.Target:
        return fleet.Target("vm", name, "", "pve", "pve", ALPHA, "dev")

    planned = [
        rekey.Planned(named("alpha"), "k", True),
        rekey.Planned(named("gamma"), "k", False),
        rekey.Planned(named("beta"), "", True),
        rekey.Planned(named("delta"), "k", False, "its state could not be read"),
    ]
    said = " ".join(rekey.question(planned, KEY, "nuc").split())
    assert "## CONFIRM KEY" in said and "to the cloud-init keys Proxmox gives alpha, gamma, delta on nuc:" in said
    assert "alpha runs: Proxmox restarts it, which ends whatever runs there now, Claude Code's work among it." in said
    assert "gamma is stopped: it takes the key at its next start." in said and "beta" not in said
    assert "delta: whether it runs could not be read (its state could not be read)" in said
    assert "a new cloud-init instance, which runs cloud-init's user, password and package steps again" in said
    assert "the SSH host keys are kept by the drop-in layer 1 writes at configure" in said
    assert said.endswith("Type their names to continue:")


# ---------------------------------------------------------------- against the fake ----


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


@dataclasses.dataclass(frozen=True)
class Fake:
    """The fake Proxmox at base, its state in directory, and the fleet's home a whole fleet folder made against it."""

    base: str
    directory: Path
    home: Path

    def calls(self) -> list[dict]:
        return [entry for entry in _pve_requests(self.directory) if entry["agent"] == pin.USER_AGENT]

    def writes(self) -> list[tuple[str, str]]:
        return [(entry["method"], entry["path"]) for entry in self.calls() if entry["method"] != "GET"]

    def keys(self, vmid: int) -> str:
        return urllib.parse.unquote(_pve(self.base, "GET", f"nodes/pve/qemu/{vmid}/config")["data"].get("sshkeys", ""))

    def status(self, vmid: int) -> str:
        return _pve(self.base, "GET", f"nodes/pve/qemu/{vmid}/status/current")["data"]["status"]


EACH_WORKER = {"worker_fleet"}


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet whole_fleet copies for this module's tests on this worker (fleet_fixture.Template)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@pytest.fixture
def fake(home, tmp_path, pki, worker_fleet):
    """A whole fleet against the fake: alpha and beta running and gamma stopped, each a member of the pool with a record
    of its own, and this computer's key at ~/.ssh/id_ed25519.pub."""
    directory = tmp_path / "fake"
    directory.mkdir()
    for base in fake_fleet(directory, engine=True, certificate=(pki["cert"], pki["key"]), enforce=True):
        _pve(base, "PUT", "fake/agent-ready-after", polls=0)
        whole_fleet(home, base, directory, pki, template=worker_fleet)
        for vmid, name in ((ALPHA, "alpha"), (BETA, "beta"), (GAMMA, "gamma")):
            _pve(base, "PUT", "fake/pool-member", vmid=vmid, pool=ENGINE_POOL)
            config = _pve(base, "GET", f"nodes/pve/qemu/{vmid}/config")["data"]
            made = Record(kind="vm", uuid=proxmox.smbios_uuid(config), stage="finished", name=name)
            notes = block.render(config.get("description", ""), made.fields())
            _pve(base, "PUT", f"nodes/pve/qemu/{vmid}/config", description=notes)
        (home / ".ssh").mkdir(exist_ok=True)
        (home / ".ssh" / "id_ed25519.pub").write_text(KEY + "\n")
        yield Fake(base, directory, home)


def _flat(text: str) -> str:
    return " ".join(text.split())


def _context(events: list) -> SimpleNamespace:
    return SimpleNamespace(
        job=SimpleNamespace(id="0123456789abcdef"),
        cancelled=threading.Event(),
        stopping=threading.Event(),
        emit=lambda *args, **data: events.append((args, data)),
        decline=lambda why: events.append((("declined", why), {})),
    )


def _put(monkeypatch, names: list[str], typed: str, *, then=None) -> tuple[int, list]:
    """rekey.put in this process for names, with typed as the answer to its question (then() run as it is asked)."""
    asked: list[str] = []

    async def answer(ctx: object, question: str, default: str, *_: object, **__: object) -> str:
        asked.append(question)
        if then is not None:
            then()
        return typed

    monkeypatch.setattr(ask, "ask", answer)
    events: list = []
    where = paths.home(REPO)
    with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as host:
        planned = rekey.planned(host, names, KEY)
        status = asyncio.run(rekey.put(_context(events), host, planned, KEY, AGAIN))
    return status, [*asked, *(" ".join(str(part) for part in args) for args, _ in events)]


def test_at_a_terminal_the_names_typed_put_the_key_on_a_running_and_a_stopped_vm(fake) -> None:
    done: dict[str, bool] = {}

    def act(chunk: bytes, output: bytes, master: int, process: subprocess.Popen) -> None:
        if "typed" not in done and b"to continue:" in output:
            os.write(master, b"alpha,gamma\n")
            done["typed"] = True

    rc, output = aw_at_a_terminal("init", "--rekey", "alpha,gamma", home=fake.home, act=act, size=WINDOW, timeout=120)
    said = _flat(output.decode(errors="replace"))
    assert rc == EXITS["done"], said
    assert "alpha runs: Proxmox restarts it" in said and "gamma is stopped: it takes the key at its next start." in said
    assert "alpha: the key is written and Proxmox restarted it" in said, said
    assert "gamma: the key is written: it takes it at its next start." in said, said
    # Each VM's keys written once, with the digest of its read, and only the running one restarted, after its write.
    assert fake.writes() == [
        ("PUT", f"/api2/json/nodes/pve/qemu/{ALPHA}/config"),
        ("POST", f"/api2/json/nodes/pve/qemu/{ALPHA}/status/reboot"),
        ("PUT", f"/api2/json/nodes/pve/qemu/{GAMMA}/config"),
    ]
    puts = [entry["params"] for entry in fake.calls() if entry["method"] == "PUT"]
    assert all(set(params) == {"sshkeys", "digest"} for params in puts), puts
    assert KEY in fake.keys(ALPHA).splitlines() and KEY in fake.keys(GAMMA).splitlines()
    assert (fake.status(ALPHA), fake.status(GAMMA)) == ("running", "stopped")


def test_with_no_terminal_nothing_is_read_or_changed(fake) -> None:
    before = len(fake.calls())
    ran = run_aw("init", "--rekey", "alpha,gamma", home=fake.home, timeout=120)
    assert ran.returncode == EXITS["refused"], ran.stderr
    assert "error: nothing was changed: aw init --rekey alpha,gamma says what it does" in _flat(ran.stderr), ran.stderr
    assert len(fake.calls()) == before and KEY not in fake.keys(ALPHA)


@pytest.mark.parametrize("typed", ["", "alpha", "alpha,beta,gamma"])
def test_names_typed_that_are_not_the_vms_change_nothing(fake, monkeypatch, typed) -> None:
    status, said = _put(monkeypatch, ["alpha", "gamma"], typed)
    assert status == EXITS["refused"], said
    assert any(line.startswith("declined Nothing was changed: the names typed are not the VMs'") for line in said), said
    assert fake.writes() == [] and KEY not in fake.keys(ALPHA) + fake.keys(GAMMA)


def test_a_configuration_changed_since_its_read_refuses_that_vm_and_the_run_goes_on(fake, monkeypatch) -> None:
    # Proxmox answers the stale digest with its 500 checksum mismatch (experiment 43): alpha is not written nor
    # restarted, gamma is written.
    def changed() -> None:
        _pve(fake.base, "PUT", f"nodes/pve/qemu/{ALPHA}/config", cores=3)

    status, said = _put(monkeypatch, ["alpha", "gamma"], "gamma, alpha", then=changed)
    assert status == EXITS["failed"], said
    assert any("alpha: not written - its configuration changed since it was read" in line for line in said), said
    assert any("gamma: the key is written: it takes it at its next start." in line for line in said), said
    assert KEY not in fake.keys(ALPHA) and KEY in fake.keys(GAMMA)
    assert fake.writes() == [
        ("PUT", f"/api2/json/nodes/pve/qemu/{ALPHA}/config"),
        ("PUT", f"/api2/json/nodes/pve/qemu/{GAMMA}/config"),
    ]


def test_a_vm_that_holds_the_key_already_is_neither_written_nor_restarted(fake, monkeypatch) -> None:
    there = urllib.parse.quote(f"{OTHER}\n{KEY.rsplit(' ', 1)[0]} another-comment", safe="")
    _pve(fake.base, "PUT", f"nodes/pve/qemu/{ALPHA}/config", sshkeys=there)
    held = fake.keys(ALPHA)
    status, said = _put(monkeypatch, ["alpha"], "alpha")
    assert status == EXITS["done"], said
    assert said == [f"step None {rekey.THERE.format(name='alpha')}"], said
    assert fake.writes() == [] and fake.keys(ALPHA) == held


def test_a_machine_machines_yml_lists_refuses_the_run_by_name_before_anything_else(fake, capsys) -> None:
    (paths.fleet_dir(paths.home(REPO)) / "machines.yml").write_text("pi:\n  address: 192.0.2.10\n  user: dev\n")
    before = len(fake.calls())
    assert rekey.rekey(SimpleNamespace(set=(), verbosity=0), rekey="pi,alpha") == EXITS["refused"]
    out, err = capsys.readouterr()
    assert _flat(err) == (
        "error: pi is a machine machines.yml lists, which Proxmox does not start: put this computer's key in its"
        " account's ~/.ssh/authorized_keys by your own means, then run aw init --rekey alpha. Nothing was done."
    ), err
    assert out == "" and len(fake.calls()) == before and KEY not in fake.keys(ALPHA)
