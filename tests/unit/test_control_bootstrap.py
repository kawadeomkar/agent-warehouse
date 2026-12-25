"""control's bootstrap at a computer (lib/claude_vm/control/bootstrap.py, cards L18 and L18b; §16.11): the values
to their forms, the configuration the control VM lacks, the record, the plan it keeps and the bootstrap key kept across
runs, the host key pinned once, the privileges checked; against the fake Proxmox (tests/molecule/fake_pve_api.py) as an
administrator, the control VM cloned into no pool, configured, grown, started and, once its first boot is done, its host
key read through its agent; a run again changing nothing, a stop at each step and a clone under way finished by running
again, a VMID that holds another's guest given up and one named as the plan but not it refused, the waits' bounds and
the run's stop, and no credential of the administrator's reaching the control VM; and its handler, in this process: the
login, its refusal, the yes, the template and the record before the clone, and a run again after a lost answer. Step 4,
against a stand-in ssh: a checkout refused first, the one ssh call's options, what it sends and the answer said, a
refusal said as what was made stays and a busy updater and a lost answer as what a run again goes on from, and the
stub the control VM runs as root, its folder gone however it ends. And review 560's: step 4 after the login is closed,
by the route's words (routes.way), and a release of a repository the control VM cannot clone refused first. And review
563's: the route settled before the yes, its words on step 4's line, which takes ssh_executable and names its port.
And card L19's: the fleet's VMs said in the plan, listed in the record before the first changes, each taken off once
handed, a VM refused or the last ssh lost keeping the list and the mark unnamed, and a run again finishing it. And card
L20h's: control --on at a fleet with a Proxmox host, driving its host as control does but for the VM's making."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import dataclasses
import datetime
import fcntl
import hashlib
import inspect
import io
import json
import os
import pty
import re
import shlex
import shutil
import socket
import struct
import subprocess
import sys
import termios
import threading
import types
import urllib.parse
from pathlib import Path

import pyrage
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa as rsa_keys
from fleet_fixture import with_port
from harness import (
    ENGINE_POOL,
    ENGINE_TOKEN,
    ENGINE_USER,
    REPO,
    _pve,
    _pve_requests,
    engine_grant,
    engine_token,
    fake_fleet,
)
from pki import proxmox_pki

from claude_vm.cli import before, dispatch
from claude_vm.control import bootstrap as control
from claude_vm.control import handover, machines, names, on, rebuilt, restore
from claude_vm.control.client import control as later
from claude_vm.control.client import saves as client_saves
from claude_vm.control.client import state as client_state
from claude_vm.control.client import taken
from claude_vm.control.job import backup as exporting
from claude_vm.control.updater import updater
from claude_vm.engine import fleet, init_api, report, routes, template
from claude_vm.engine import init as engine_init
from claude_vm.fleet import export, hosts, mark, overrides, paths, record, registry, sealed, vaultkey
from claude_vm.fleet import machines as fleet_machines
from claude_vm.guest import keylines, signin
from claude_vm.hosts import model
from claude_vm.pve import access, client, outside, ownership, pin, privileges
from claude_vm.pve import record as pve_record
from claude_vm.pve.answers import Malformed, ProxmoxError
from claude_vm.pve.client import Token
from claude_vm.pve.storage import Files
from claude_vm.runs import ask
from claude_vm.runs import job as jobs
from claude_vm.schema import check
from claude_vm.schema.words import VERBS
from claude_vm.secret import Secret
from claude_vm.ssh import runner
from claude_vm.vendors.transport import TimedOut, Unreachable, Untrusted

EACH_WORKER = {"pki", "host", "two"}
ADMIN = "admin@pve"
# Low in entropy, so that gitleaks takes it for no key.
PASSWORD = "unit-test-administrator-password"
ORIGIN = "https://releases.invalid/agent-warehouse.git"
SIGNERS = 'releases@agent-warehouse namespaces="git" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAISignersOfTheUnitTestsOnly\n'
INSTALLED = {
    "ok": True,
    "said": "v1.0.0 is installed: 3 of its role's tasks changed something; it runs now.",
    "release": "v1.0.0",
    "changed": 3,
}
# A stand-in ssh: each call's words and what it read added to calls.jsonl, the stub's also put in argv.json and stdin;
# then the first left of its step's answers (the stub's, or a hand-over step's), the last kept.
STAND_IN = (
    "import json, sys\n"
    "from pathlib import Path\n"
    "here = Path(__file__).parent\n"
    "if sys.argv[1:2] == ['-G']:\n"
    "    sys.exit(0)\n"
    "given = sys.stdin.buffer.read()\n"
    "words = ('store', 'restore', 'tailnet', 'computer', 'name', 'passkey', 'approvers', 'saves', 'hand', 'import')\n"
    "step = next((w for w in words if w in sys.argv[-1].split()), 'stub')\n"
    "text = given.decode(errors='replace')\n"
    "with open(here / 'calls.jsonl', 'a') as calls:\n"
    "    calls.write(json.dumps({'step': step, 'argv': sys.argv[1:], 'stdin': text}) + '\\n')\n"
    "if step == 'restore':\n"
    "    (here / 'restore.bin').write_bytes(given)\n"
    "if step == 'stub':\n"
    "    (here / 'argv.json').write_text(json.dumps(sys.argv[1:]))\n"
    "    (here / 'stdin').write_bytes(given)\n"
    "answers = json.loads((here / 'answers.json').read_text())\n"
    "answer = answers[step][0]\n"
    "if len(answers[step]) > 1:\n"
    "    answers[step].pop(0)\n"
    "    (here / 'answers.json').write_text(json.dumps(answers))\n"
    "if answer['out'] is not None:\n"
    "    print('a line before', json.dumps(answer['out']), sep='\\n')\n"
    "sys.stderr.write(answer['err'])\n"
    "sys.exit(answer['status'])\n"
)
# The fleet key's public line the store step answers: a key no one holds the private half of.
FLEET_KEY = "ssh-ed25519 " + base64.b64encode(
    struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", 32) + bytes(range(64, 96))
).decode("ascii")
# The probe key's (card L84), which the record keeps with the controller beside the fleet key's.
PROBE_KEY = "ssh-ed25519 " + base64.b64encode(
    struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", 32) + bytes(range(96, 128))
).decode("ascii")
STORED = {
    "ok": True,
    "said": "The key holder's store is made with its passphrase, with no machine slot.",
    "made": True,
    "public": {"probe_key": PROBE_KEY, "fleet_ssh_key": FLEET_KEY},
}
TAILNET_IP = "100.64.0.9"
JOINED = {
    "ok": True,
    "joined": True,
    "served": True,
    "said": "The control VM is on the tailnet, the page served.",
    "name": "aw-control.tail0000.ts.net",
    "node": "nCONTROL",
    "addresses": ["fd7a:115c:a1e0::9", TAILNET_IP],
    "tags": ["tag:aw-control"],
}
COMPUTED = {
    "ok": True,
    "said": "This computer is the controller's device laptop, from its tailnet node nLAPTOP.",
    "device": "laptop",
    "node": "nLAPTOP",
    "fingerprint": "SHA256:laptop",
}
RENAMED = {"ok": True, "said": "The controller answers as aw-control.tail0000.ts.net: v1.0.0 is installed."}
HANDED_OVER = {"ok": True, "handed": True, "said": "The controller aw-control.tail0000.ts.net is handed over."}
IMPORTED = {"ok": True, "imported": True, "said": "The controller imported the fleet."}
SIGNED = {"ok": True, "signed": True, "said": "The passkey of laptop is enrolled: it approves."}
LINKED = {
    "ok": True,
    "signed": False,
    "said": "A one-time link for the first passkey of laptop is made.",
    "link": "https://aw-control.tail0000.ts.net/enrol#" + "T" * 22,
    "code": "ACD EFG",
    "expires_at": 1_800_000_600,
}
APPROVED = {"ok": True, "done": True, "signers": 2, "said": "2 devices approve."}
ONE = {"ok": True, "done": True, "signers": 1, "said": "1 device approves."}
UNAPPROVED = {"ok": True, "done": False, "signers": 1, "said": "1 device approves."}
KEPT = {
    "ok": True,
    "kept": True,
    "changed": False,
    "said": "The saves are sealed to this computer's key and the recovery key.",
}
UNKEPT = {"ok": True, "kept": False, "said": "This computer's key to the saves is not kept yet."}
UNJOINED = {"ok": True, "joined": False, "said": "The control VM is not on the tailnet yet."}
STORE_PASSPHRASE = "made up store passphrase l18c"
HOST_UUID = "01234567-89ab-cdef-0123-456789abcdef"
TAILNET_KEY = "tskey-auth-unitTestsOnlyNotAKey-000000000000"
SEALED_WITH = "made up export passphrase l19a"
# A run's export sealed to this key unless _control's sealing: scrypt takes 256 MiB a seal (review 607's round).
KEPT_BY, SCRYPT = pyrage.x25519.Identity.generate(), export._sealed
HANDING = {
    "sealed with:": Secret(SEALED_WITH),
    "export's passphrase again:": Secret(SEALED_WITH),
    "opens it:": Secret(STORE_PASSPHRASE),
    "passphrase again:": Secret(STORE_PASSPHRASE),
    "shown):": Secret(TAILNET_KEY),
}
NODE, TEMPLATE, POOL, STORAGE = "pve", 9000, "aw-fleet", "local-lvm"
# The fleet's second host's name, a fake of its own whose pool is named POOL too (card L19b).
TWO = "pve-two"
PUBLIC = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIBootstrapKeyOfTheUnitTestsOnly000000000000 aw-bootstrap"
WAITS = control._Waits(sleep=lambda _: None)
# The host's host.yml and the settings the route to its VMs is settled from: direct, as every harness pins it.
FIELDS = hosts.HostFile(address="127.0.0.1", token_user="aw@pve", token_id="aw")
ROUTED = {"vm_ssh_route": "direct", "vm_ssh_options": {}, "ssh_executable": None, "ssh_identity_file": None}
VALUES = {name: overrides.Value(name, value, overrides.CLIENT) for name, value in ROUTED.items()}
SETTINGS = {
    "proxmox_node": NODE,
    "proxmox_template_vmid": TEMPLATE,
    "proxmox_pool": POOL,
    "proxmox_storage": STORAGE,
    "proxmox_vm_disk": "scsi0",
}


YES = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}


def _plan(name: str, tpm: bool = True, address: str = "192.0.2.20/24") -> control.Plan:
    return control.Plan("pve", NODE, TEMPLATE, POOL, STORAGE, "scsi0", name, address, "192.0.2.1", "192.0.2.1", tpm)


def _filed(folder: Path, plan: control.Plan, admin: access.Administrator) -> int:
    """A free VMID filed for plan, as a run files it after its yes."""
    assert control.prepared(folder, plan) is None
    vmid = admin.next_id()
    control._record(folder, plan, vmid)
    return vmid


def _made(admin: access.Administrator, plan: control.Plan, folder: Path, vmid: int, **kwargs) -> control.Made:
    """made as control's handler calls it, with the mark folder's record keeps."""
    kwargs.setdefault("waits", WAITS)
    return control.made(admin, plan, folder, vmid, public=PUBLIC, mark=control.recorded(folder)["mark"], **kwargs)


def _lagging(monkeypatch, admin, reads: int) -> None:
    """admin's listing names no guest for its next reads reads, as a listing behind a clone's lock names none."""
    listed, lagging = admin.resources, [()] * reads
    monkeypatch.setattr(admin, "resources", lambda kind: lagging.pop() if lagging else listed(kind))


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    return proxmox_pki(tmp_path_factory.mktemp("pki"), key_usage=True)


def _fake(directory: Path, pki):
    for base in fake_fleet(directory, certificate=(pki["cert"], pki["key"])):
        _pve(base, "PUT", "fake/administrator", userid=ADMIN, password=PASSWORD)
        _pve(base, "PUT", "fake/agent-ready-after", polls=0)
        _pve(base, "POST", "access/users", userid=FIELDS.token_user)
        yield base, directory


@pytest.fixture(scope="module")
def host(tmp_path_factory, pki):
    yield from _fake(tmp_path_factory.mktemp("pve"), pki)


@pytest.fixture(scope="module")
def two(tmp_path_factory, pki):
    """The fleet's second host TWO, a fake of its own beside host's (card L19b)."""
    yield from _fake(tmp_path_factory.mktemp("pve-two"), pki)


def _admin(host, pki) -> access.Administrator:
    return access.login(host[0], pin.kept(pki["ca"]), ADMIN, Secret(PASSWORD), None)


def _config(base: str, vmid: int) -> dict:
    return _pve(base, "GET", f"nodes/{NODE}/qemu/{vmid}/config")["data"]


@pytest.mark.parametrize(
    ("values", "said"),
    [
        ({}, "give --address and --gateway"),
        ({"address": "192.0.2.20/24"}, "give --gateway"),
        ({"address": "192.0.2.20", "gateway": "192.0.2.1"}, "no IPv4 address with its prefix's length"),
        ({"address": "192.0.2.20/32", "gateway": "192.0.2.1"}, "no IPv4 address with its prefix's length"),
        ({"address": "2001:db8::20/64", "gateway": "2001:db8::1"}, "no IPv4 address with its prefix's length"),
        ({"address": "192.0.2.20/24", "gateway": "198.51.100.1"}, "is outside 192.0.2.0/24"),
        ({"address": "192.0.2.20/24", "gateway": "gw.lan"}, "--gateway gw.lan is no IPv4 address"),
        ({"address": "192.0.2.20/24", "gateway": "192.0.2.1", "nameserver": "dns"}, "--nameserver dns is no IPv4"),
        ({"address": "192.0.2.20/24", "gateway": "192.0.2.1", "name": "aw_control"}, "no name Proxmox gives a VM"),
        ({"address": "192.0.2.20/24", "gateway": "192.0.2.1", "name": "aw-control-"}, "no name Proxmox gives a VM"),
    ],
)
def test_the_values_are_held_to_their_forms_before_anything_is_asked(values, said) -> None:
    with pytest.raises(control.Refused, match=said.replace("(", r"\(")):
        control.given(values)


def test_the_values_given_and_their_defaults() -> None:
    assert control.given({"address": "192.0.2.20/24", "gateway": "192.0.2.1"}) == (
        "192.0.2.20/24",
        "192.0.2.1",
        "192.0.2.1",
        control.NAME,
        True,
    )
    given = {
        "address": "192.0.2.20/24",
        "gateway": "192.0.2.1",
        "nameserver": "192.0.2.53",
        "name": "c",
        "no_tpm": True,
    }
    assert control.given(given) == ("192.0.2.20/24", "192.0.2.1", "192.0.2.53", "c", False)


def test_what_the_configuration_lacks_is_written_and_nothing_it_holds() -> None:
    plan = _plan("c")
    bare = {
        "cores": 1,
        "memory": 2048,
        "scsi0": "local-lvm:vm-200-disk-0,size=8G,backup=1",
        "virtio1": "local-lvm:vm-200-disk-2,size=1G",
        "ide2": "local-lvm:vm-200-cloudinit,media=cdrom",
    }
    changes = control.wanted(plan, bare, PUBLIC)
    assert changes == {
        "ipconfig0": "ip=192.0.2.20/24,gw=192.0.2.1",
        "nameserver": "192.0.2.1",
        "ciuser": names.BOOTSTRAP,
        "onboot": "1",
        "protection": "1",
        "agent": "1",
        "sshkeys": urllib.parse.quote(PUBLIC + "\n", safe=""),
        "cores": "2",
        "memory": "4096",
        "scsi0": "local-lvm:vm-200-disk-0,size=8G,backup=0",
        "virtio1": "local-lvm:vm-200-disk-2,size=1G,backup=0",
        "tpmstate0": "local-lvm:1,version=v2.0",
    }
    held = {**bare, **changes, "cores": 4, "memory": 8192, "tpmstate0": "local-lvm:vm-200-disk-1,size=4M,version=v2.0"}
    assert control.wanted(plan, held, PUBLIC) == {}
    assert "tpmstate0" not in control.wanted(_plan("c", tpm=False), bare, PUBLIC)
    with pytest.raises(control.Refused, match="has no disk scsi0, which proxmox_vm_disk names"):
        control.wanted(plan, {"virtio0": "local-lvm:vm-200-disk-0,size=8G"}, PUBLIC)


def test_the_record_keeps_the_plan_and_the_bootstrap_key_is_kept_across_runs(tmp_path: Path) -> None:
    folder = tmp_path / "controller"
    folder.mkdir(mode=0o755)
    folder.chmod(0o755)
    plan = _plan("c", tpm=False)
    assert control.prepared(folder, plan) is None and not (folder / control.RECORD).exists()
    assert folder.stat().st_mode & 0o777 == 0o700
    folder.chmod(0o755)
    kept = control._record(folder, plan, 201)
    assert control.prepared(folder, plan) == kept and kept["vmid"] == 201 and kept["mark"].isalnum()
    assert (folder.stat().st_mode & 0o777, (folder / control.RECORD).stat().st_mode & 0o777) == (0o700, 0o600)
    assert control._record(tmp_path, plan, 201)["mark"] != kept["mark"]
    before = (folder / control.RECORD).read_text()
    others = (
        _plan("other", tpm=False),
        _plan("c"),
        _plan("c", tpm=False, address="192.0.2.21/24"),
        dataclasses.replace(plan, node="pve2"),
        dataclasses.replace(plan, host="another-host"),
    )
    for other in others:
        with pytest.raises(control.Refused, match="keeps control's plan for VMID 201") as refused:
            control.prepared(folder, other)
        said = str(refused.value)
        assert "c on pve of the host pve at 192.0.2.20/24" in said and "with no virtual TPM" in said
        assert said.endswith("aw control --address 192.0.2.20/24 --gateway 192.0.2.1 --name c --no-tpm")
    assert (folder / control.RECORD).read_text() == before
    public = control.bootstrap_key(folder)
    assert public == control.bootstrap_key(folder) and public.startswith("ssh-ed25519 ")
    assert public.endswith(f" {names.BOOTSTRAP}") and (folder / control.KEY).stat().st_mode & 0o777 == 0o600
    kept = serialization.load_ssh_private_key((folder / control.KEY).read_bytes(), None).public_key()
    assert kept.public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode() in public
    (folder / f"{control.KEY}.pub").unlink()
    assert control.bootstrap_key(folder) != public


def test_the_privileges_the_calls_ask_are_checked_on_the_root() -> None:
    every = {privilege for call in privileges.CONTROL_CALLS for privilege in call.privileges}
    assert "Datastore.AllocateSpace" in every and "VM.Config.Disk" in every
    assert {"User.Modify", "Permissions.Modify"} <= every

    def admin(held: set[str]):
        found = types.SimpleNamespace(privileges=dict.fromkeys(held, 1))
        return types.SimpleNamespace(permissions=lambda path: found if path == "/" else None)

    assert control.lacking(admin(every)) == []
    assert control.lacking(admin(every - {"VM.PowerMgmt", "Datastore.AllocateSpace"})) == [
        "Datastore.AllocateSpace",
        "VM.PowerMgmt",
    ]
    assert control.lacking(admin(every - {"VM.Config.Network"})) == []
    assert control.lacking(admin(every - {"VM.GuestAgent.FileRead"})) == []
    unread = every - {"VM.GuestAgent.FileRead", "VM.GuestAgent.Unrestricted", "SDN.Use"}
    assert control.lacking(admin(unread)) == ["SDN.Use", "VM.GuestAgent.FileRead"]


def test_the_host_key_is_pinned_once_another_refused_and_the_controller_s_line_beside_it_never_read(
    tmp_path: Path,
) -> None:
    import base64

    blob = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + bytes(range(32))
    key = f"ssh-ed25519 {base64.b64encode(blob).decode()} root@control\n"
    other = f"ssh-ed25519 {base64.b64encode(blob[:-1] + b'x').decode()}\n"
    fingerprint = control.pinned(tmp_path, "192.0.2.20", key)
    line = " ".join(key.split()[:2])
    assert (tmp_path / "known_hosts").read_text() == f"192.0.2.20 {line}\n"
    # Review 552's L6: the controller's own line beside the VM's, which alone is read.
    control.named(tmp_path, "192.0.2.20", HOST_UUID)
    control.named(tmp_path, "192.0.2.20", HOST_UUID)
    assert (tmp_path / "known_hosts").read_text() == f"192.0.2.20 {line}\n{HOST_UUID} {line}\n"
    assert control.pinned(tmp_path, "192.0.2.20", key) == fingerprint
    with pytest.raises(control.Refused, match="is not the one"):
        control.pinned(tmp_path, "192.0.2.20", other)
    with pytest.raises(control.Refused, match="pins no one host key for 192.0.2.21"):
        control.named(tmp_path, "192.0.2.21", HOST_UUID)
    for said in ("", "ssh-rsa AAAAB3NzaC1yc2E= x", f"{key}{key}"):
        with pytest.raises(control.Refused, match="no ed25519 host key"):
            control.pinned(tmp_path / "none", "192.0.2.20", said)


def _ed25519(fill: int) -> str:
    blob = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + bytes([fill]) * 32
    return f"ssh-ed25519 {base64.b64encode(blob).decode()}"


def test_a_control_vm_cloned_again_at_its_address_is_pinned_afresh_and_every_other_line_kept(
    host, pki, tmp_path: Path
) -> None:
    """Card L46t (X19): a kept plan whose VM was deleted clones it again in a run again (review 664's M3: no fresh
    plan); its address's old pin, the deleted VM's, is dropped and the new key pinned, the old controller's line under
    its ID and another address's kept as they were."""
    plan, folder = _plan("control-recloned", address="192.0.2.24/24"), tmp_path / "controller"
    kept = [f"192.0.2.9 {_ed25519(1)}", f"{HOST_UUID} {_ed25519(1)}"]
    with _admin(host, pki) as admin:
        vmid = _filed(folder, plan, admin)
        assert _made(admin, plan, folder, vmid, fresh=True).did[0] == "cloned"
        filed = [kept[0], f"192.0.2.24 {_ed25519(2)}", kept[1]]
        (folder / "known_hosts").write_text("".join(f"{row}\n" for row in filed))
        _pve(host[0], "PUT", f"nodes/{NODE}/qemu/{vmid}/config", protection="0")
        _pve(host[0], "POST", f"nodes/{NODE}/qemu/{vmid}/status/stop")
        _pve(host[0], "DELETE", f"nodes/{NODE}/qemu/{vmid}")
        done = _made(admin, plan, folder, vmid)
    rows = (folder / "known_hosts").read_text().splitlines()
    assert done.did[0] == "cloned" and rows[:2] == kept and len(rows) == 3, rows
    assert rows[2].startswith("192.0.2.24 ssh-ed25519 ") and rows[2] != f"192.0.2.24 {_ed25519(2)}"


def test_a_pin_refused_names_one_line_whose_removal_keeps_the_folder(host, pki, tmp_path: Path, monkeypatch) -> None:
    """Card L46t (X19): a VM this run did not clone whose key is not the one pinned for its address is refused, nothing
    changed, the sentence naming that line's removal alone, where the clone sent found it too (review 664's L1); the
    command it names, run, keeps the controller's line, so that the client's folder still reads (a remedy that removes
    the file locks every later run out), and a run again pins afresh."""
    plan, folder = _plan("control-repinned", address="192.0.2.25/24"), tmp_path / "controller"
    with _admin(host, pki) as admin:
        vmid = _filed(folder, plan, admin)
        _made(admin, plan, folder, vmid, fresh=True)
        control.named(folder, plan.ip, HOST_UUID)
        control.client_written(folder, HOST_UUID, "192.0.2.25", "computer")
        (folder / client_state.KEY).write_text("a key\n")
        (folder / client_state.KEY).chmod(0o600)
        rows = (folder / "known_hosts").read_text().splitlines()
        stale = [f"192.0.2.25 {_ed25519(3)}" if row.startswith("192.0.2.25 ") else row for row in rows]
        (folder / "known_hosts").write_text("".join(f"{row}\n" for row in stale))
        with pytest.raises(control.Refused) as refused:
            _made(admin, plan, folder, vmid)
        unpin = control.UNPIN.format(ip="192.0.2.25", file=shlex.quote(str(folder / "known_hosts")))
        assert str(refused.value).endswith(control.PIN_DIFFERS.split("{unpin}")[1]) and f"({unpin})" in str(
            refused.value
        )
        assert (folder / "known_hosts").read_text().splitlines() == stale
        _lagging(monkeypatch, admin, 1)
        with pytest.raises(control.Refused) as lagged:
            _made(admin, plan, folder, vmid)
        assert f"({unpin})" in str(lagged.value) and (folder / "known_hosts").read_text().splitlines() == stale
        subprocess.run(shlex.split(unpin), check=True, capture_output=True, timeout=60)
        assert client_state.read(folder, HOST_UUID).known_hosts == folder / "known_hosts"
        assert (folder / "known_hosts").read_text().splitlines() == [stale[1]]
        assert _made(admin, plan, folder, vmid).did == ()
    assert (folder / "known_hosts").read_text().splitlines() == [stale[1], rows[0]]


def test_the_control_vm_is_made_outside_the_pool_and_a_run_again_changes_nothing(host, pki, tmp_path: Path) -> None:
    """Cloned from the base template into no pool with notes of its own and the record's mark, its configuration
    written, its disk grown, both with the digest read, started, each task followed with the run's stop, its host key
    read through its agent once its first boot is done, and pinned; each step said; a second run does nothing."""
    base, directory = host
    plan, folder, said, stop = _plan("control-whole"), tmp_path / "controller", [], threading.Event()
    with _admin(host, pki) as admin:
        vmid = _filed(folder, plan, admin)
        followed, follow = [], admin.follow

        def heeded(task, deadline=None, stop=None):
            followed.append(stop)
            return follow(task, deadline, stop)

        admin.follow = heeded
        first = _made(
            admin, plan, folder, vmid, fresh=True, say=said.append, waits=dataclasses.replace(WAITS, stop=stop)
        )
        again = _made(admin, plan, folder, vmid)
        [entry] = [entry for entry in admin.resources("vm") if entry.vmid == vmid]
    assert first.did == ("cloned", "configured", "resized", "started") and again.did == ()
    assert followed == [stop, stop, stop]
    assert [line.split()[0] for line in said] == ["Cloning", "Writing", "Growing", "Starting", "Waiting", "Its"]
    assert first.fingerprint == again.fingerprint and entry.pool == "" and entry.status == "running"
    config = _config(base, vmid)
    assert config["ipconfig0"] == "ip=192.0.2.20/24,gw=192.0.2.1" and config["ciuser"] == names.BOOTSTRAP
    assert str(config["protection"]) == str(config["onboot"]) == "1" and "backup=0" in config["scsi0"].split(",")
    assert (int(config["cores"]), int(config["memory"]), "size=16G" in config["scsi0"].split(",")) == (2, 4096, True)
    assert config["tpmstate0"].startswith(f"{STORAGE}:") and "version=v2.0" in config["tpmstate0"]
    assert config["description"] == outside.notes(control.recorded(folder)["mark"])
    sent = [call for call in _pve_requests(directory) if call.get("path", "").endswith(f"/qemu/{vmid}/resize")]
    assert len(sent) == 1 and len(sent[0]["params"].get("digest") or "") >= 40
    assert (folder / "known_hosts").read_text().startswith("192.0.2.20 ssh-ed25519 ")


@pytest.mark.parametrize("step", ["clone", "configure", "resize", "start", "read_file"])
def test_a_stop_at_each_step_is_finished_by_running_again(host, pki, tmp_path: Path, monkeypatch, step) -> None:
    """The step fails once, after the ones before it were sent; the next run does what is left alone."""
    plan, folder = _plan(f"control-stop-{step.replace('_', '-')}"), tmp_path / "controller"
    kept = getattr(outside, step)

    def stops(*args, **kwargs):
        monkeypatch.setattr(outside, step, kept)
        raise ProxmoxError(f"the run stopped at {step}")

    monkeypatch.setattr(outside, step, stops)
    with _admin(host, pki) as admin:
        vmid = _filed(folder, plan, admin)
        with pytest.raises(ProxmoxError, match=f"stopped at {step}"):
            _made(admin, plan, folder, vmid, fresh=True)
        done = _made(admin, plan, folder, vmid)
    steps = ("cloned", "configured", "resized", "started")
    before = {"clone": 0, "configure": 1, "resize": 2, "start": 3}.get(step, 4)
    assert done.did == steps[before:] and (folder / "known_hosts").is_file()


@pytest.mark.parametrize("road", ["its-task-still-runs", "the-listing-lags"])
def test_a_clone_under_way_is_waited_out_and_never_cloned_again(host, pki, tmp_path: Path, monkeypatch, road) -> None:
    """The first run's clone was sent and its run stopped while its task ran: a run again finds the clone's lock at the
    VMID it filed, waits it out, and goes on from it; or, its listing not yet naming the VM, is told Exists by its clone
    and waits for the listing. Nothing tells the person to remove the record."""
    base, _ = host
    plan, folder, said = _plan(f"control-{road}"), tmp_path / "controller", []
    with _admin(host, pki) as admin:
        vmid = _filed(folder, plan, admin)
        if road == "its-task-still-runs":
            tasks = []

            def stopped(task, **_kwargs):
                tasks.append(task)
                raise ProxmoxError("the run stopped while its clone ran")

            _pve(base, "PUT", "fake/task-polls", polls=2)
            with monkeypatch.context() as patched:
                patched.setattr(admin, "follow", stopped)
                with pytest.raises(ProxmoxError, match="stopped while its clone ran"):
                    _made(admin, plan, folder, vmid, fresh=True)
            _pve(base, "PUT", "fake/task-polls", polls=0)
            assert _config(base, vmid).get("lock") == "clone"

            def polled(_seconds):
                _pve(base, "GET", f"nodes/{NODE}/tasks/{tasks[0].upid}/status")

            waits = dataclasses.replace(WAITS, sleep=polled)
        else:
            admin.follow(outside.clone(admin, NODE, TEMPLATE, vmid, plan.name, control.recorded(folder)["mark"]))
            _lagging(monkeypatch, admin, 2)
            waits = WAITS
        done = _made(admin, plan, folder, vmid, say=said.append, waits=waits)
    assert done.did == ("configured", "resized", "started") and (folder / control.RECORD).is_file()
    assert ("under way" in said[0]) is (road == "its-task-still-runs") and not [
        line for line in said if "remove" in line
    ]


def test_a_vmid_taken_after_the_yes_is_given_up_and_the_record_with_it(host, pki, tmp_path: Path, monkeypatch) -> None:
    base, _ = host
    plan, folder = _plan("control-taken"), tmp_path / "controller"
    before = _config(base, 9010)
    with _admin(host, pki) as admin:
        folder.mkdir(mode=0o700)
        control._record(folder, plan, 9010)
        listed, lagging = admin.resources, [()]
        monkeypatch.setattr(admin, "resources", lambda kind: lagging.pop() if lagging else listed(kind))
        with pytest.raises(control.Refused, match="VMID 9010 was taken by another VM after the plan was said"):
            _made(admin, plan, folder, 9010, fresh=True)
        assert not (folder / control.RECORD).exists() and _config(base, 9010) == before
        control._record(folder, plan, 9010)
        with pytest.raises(control.Refused, match="VMID 9010 was taken by another VM after the plan was said"):
            _made(admin, plan, folder, 9010, fresh=True)
    assert not (folder / control.RECORD).exists() and _config(base, 9010) == before


def test_its_host_key_is_read_only_once_its_first_boot_is_done(host, pki, tmp_path: Path) -> None:
    """Cloud-init's boot-finished is waited for through the agent, an agent that never answers and a file not there
    yet alike; the host key is read only after it."""
    base, _ = host
    plan, folder = _plan("control-booting"), tmp_path / "controller"
    with _admin(host, pki) as admin:
        vmid = _filed(folder, plan, admin)
        for knob, undo in (
            (("fake/agent-ready-after", {"polls": 100}), ("fake/agent-ready-after", {"polls": 0})),
            (
                ("fake/agent-file", {"vmid": vmid, "file": control.BOOT_FINISHED, "gone": 1}),
                ("fake/agent-file", {"vmid": vmid, "file": control.BOOT_FINISHED, "content": "1.0\n"}),
            ),
        ):
            waits = dataclasses.replace(WAITS, clock=iter(range(100)).__next__, most=3)
            _pve(base, "PUT", knob[0], **knob[1])
            try:
                with pytest.raises(control.Refused, match="did not finish its first boot within 3 s"):
                    _made(admin, plan, folder, vmid, waits=waits)
            finally:
                _pve(base, "PUT", undo[0], **undo[1])
            assert not (folder / "known_hosts").exists()
        _made(admin, plan, folder, vmid)
    assert (folder / "known_hosts").is_file()


def test_a_guest_at_the_vmid_that_is_another_s_gives_the_record_up_and_one_named_as_the_plan_is_refused(
    host, pki, tmp_path: Path
) -> None:
    """Judged by the record's mark in the VM's notes, its name, node and pool: a guest with neither the mark nor the
    plan's name, a container among them, gives the record up; one named as the plan but on another node, in a pool, a
    template or unmarked is refused with the record kept. Nothing of either is changed, and no sentence says remove."""
    base, _ = host
    _pve(base, "POST", "pools", poolid="control-pool", comment="a pool the control VM is never in")
    _pve(base, "POST", f"nodes/{NODE}/qemu/{TEMPLATE}/clone", newid=9051, name="control-pooled", pool="control-pool")
    _pve(base, "POST", f"nodes/{NODE}/qemu/{TEMPLATE}/clone", newid=9053, name="control-unmarked")
    template, down = _config(base, TEMPLATE)["name"], "on-a-node-that-is-down"
    cases = [
        ("control-other", 9010, "VMID 9010 holds alpha on pve, not the control VM this computer planned", True, False),
        (
            "control-other",
            TEMPLATE,
            f"VMID {TEMPLATE} holds the template {template} on pve, not the control",
            True,
            False,
        ),
        ("control-other", 9003, "VMID 9003 holds the container ours-container, not the control VM", True, False),
        ("control-other", 8000, f"VMID 8000 holds {down} on pve2, not the control VM", True, True),
        (template, TEMPLATE, f"holds the template {template}, never the control VM", False, False),
        (
            "control-pooled",
            9051,
            "holds control-pooled in the pool control-pool, and the control VM is in none",
            False,
            False,
        ),
        (down, 8000, f"holds {down} on pve2, not on pve", False, True),
        (
            "control-other",
            8000,
            "holds a guest with no name on pve2, whose configuration that node does not give",
            False,
            False,
        ),
        (
            "control-unmarked",
            9053,
            "holds control-unmarked, whose notes carry none of that record's mark",
            False,
            False,
        ),
    ]
    with _admin(host, pki) as admin:
        for index, (name, vmid, said, given_up, online) in enumerate(cases):
            folder, plan = tmp_path / str(index), _plan(name)
            folder.mkdir(mode=0o700)
            control._record(folder, plan, vmid)
            _pve(base, "PUT", "fake/nodes/pve2", status="online" if online else "offline")
            try:
                before = _pve(base, "GET", "cluster/resources", type="vm")["data"]
                with pytest.raises(control.Refused, match=said) as refusal:
                    _made(admin, plan, folder, vmid)
                assert _pve(base, "GET", "cluster/resources", type="vm")["data"] == before
            finally:
                _pve(base, "PUT", "fake/nodes/pve2", status="offline")
            assert "remove" not in str(refusal.value).lower() and (folder / control.RECORD).exists() is not given_up
            assert str(refusal.value).endswith("control run again plans the next free VMID") is given_up
        with pytest.raises(control.Refused, match="is no template"):
            _made(admin, dataclasses.replace(_plan("control-other"), template=9011), folder, 9010)


def test_the_control_vm_is_found_by_its_mark_whatever_its_name(host, pki, tmp_path: Path) -> None:
    base, _ = host
    plan, folder = _plan("control-renamed"), tmp_path / "controller"
    with _admin(host, pki) as admin:
        vmid = _filed(folder, plan, admin)
        _made(admin, plan, folder, vmid, fresh=True)
        _pve(base, "PUT", f"nodes/{NODE}/qemu/{vmid}/config", name="renamed-by-hand")
        assert _made(admin, plan, folder, vmid).did == ()
    assert control.recorded(folder)["vmid"] == vmid


def test_a_clone_s_lock_is_waited_for_at_most_clone_most_and_the_run_s_stop_ends_the_wait(host, pki, tmp_path) -> None:
    """A clone under way is waited for CLONE_MOST at most, and no longer once the run stops (its stop set after the
    first wait's sleeps); a wait that passes both is ended by its sleeps, so no fault leaves the test waiting."""
    base, _ = host
    plan, folder = _plan("control-locked"), tmp_path / "controller"
    with _admin(host, pki) as admin:
        vmid = _filed(folder, plan, admin)
        _pve(base, "PUT", "fake/task-polls", polls=3)
        try:
            task = outside.clone(admin, NODE, TEMPLATE, vmid, plan.name, control.recorded(folder)["mark"])
        finally:
            _pve(base, "PUT", "fake/task-polls", polls=0)
        stop, slept = threading.Event(), []

        def sleep(_seconds: float) -> None:
            slept.append(_seconds)
            assert len(slept) < 50, "the clone's lock waited past every bound"
            if len(slept) > 20:
                stop.set()

        bounds = (
            (dataclasses.replace(WAITS, clock=iter(range(0, 1500, 60)).__next__, sleep=sleep), "still under way"),
            (dataclasses.replace(WAITS, stop=stop, sleep=sleep), "the run stopped: what was made stays"),
        )
        for waits, said in bounds:
            with pytest.raises(control.Refused, match=said):
                _made(admin, plan, folder, vmid, waits=waits)
            assert _config(base, vmid).get("lock") == "clone" and control.recorded(folder)["vmid"] == vmid
        while _pve(base, "GET", f"nodes/{NODE}/tasks/{task.upid}/status")["data"]["status"] == "running":
            pass


def test_a_disk_larger_than_the_size_is_left_as_it_is(host, pki, tmp_path: Path, monkeypatch) -> None:
    plan, folder = _plan("control-large"), tmp_path / "controller"
    kept = outside.configure
    with _admin(host, pki) as admin:
        vmid = _filed(folder, plan, admin)

        def stops(*args, **kwargs):
            monkeypatch.setattr(outside, "configure", kept)
            raise ProxmoxError("the run stopped at configure")

        monkeypatch.setattr(outside, "configure", stops)
        with pytest.raises(ProxmoxError, match="stopped at configure"):
            _made(admin, plan, folder, vmid, fresh=True)
        admin.follow(outside.resize(admin, NODE, vmid, "scsi0", "32G", admin.config(NODE, vmid).digest))
        assert _made(admin, plan, folder, vmid).did == ("configured", "started")
    assert "size=32G" in _config(host[0], vmid)["scsi0"].split(",")


def test_the_first_boot_is_waited_out_as_the_agent_s_reads_are_and_a_vm_not_running_is_not(monkeypatch) -> None:
    """Proxmox's refusal (500), a read out of time and a connection refused or reset are "not yet", each read bound by
    the client's agent_call_most; another refusal and a VM not running end the wait at once."""
    admin, plan, asked = types.SimpleNamespace(agent_call_most=7.0), _plan("c"), []

    def reads(*met):
        def read(_admin, node, vmid, path, deadline=None):
            asked.append(deadline)
            if met[len(asked) - 1] is not None:
                raise met[len(asked) - 1]
            return "1.0\n"

        monkeypatch.setattr(outside, "read_file", read)

    reads(client.Refused(500, "QEMU guest agent is not running", "a"), TimedOut("cut"), Unreachable("reset"), None)
    control._booted(admin, plan, 9001, WAITS)
    assert asked == [7.0] * 4
    for met in (client.Refused(403, "Permission check failed", "a"), client.NotRunning(9001)):
        asked.clear()
        reads(met, None)
        with pytest.raises(type(met)):
            control._booted(admin, plan, 9001, WAITS)
        assert len(asked) == 1


def test_no_credential_reaches_the_vm(host, pki, tmp_path: Path) -> None:
    """What the control VM is given - its configuration, which cloud-init hands it, and the files kept here for it -
    holds no password, ticket or CSRF value of the administrator's; the session went to Proxmox's API alone."""
    base, directory = host
    plan, folder = _plan("control-secret"), tmp_path / "controller"
    with _admin(host, pki) as admin:
        session = admin._token
        vmid = _filed(folder, plan, admin)
        _made(admin, plan, folder, vmid, fresh=True)
    secrets = [PASSWORD, session.ticket.reveal(), session.csrf.reveal()]
    given = [repr(_config(base, vmid)), *(path.read_text() for path in folder.iterdir())]
    sent = [repr(call) for call in _pve_requests(directory) if f"/qemu/{vmid}/" in call.get("path", "")]
    assert sent and not [secret for secret in secrets for text in (*given, *sent) if secret in text]


def test_the_row_and_its_calls() -> None:
    row = VERBS["control"]
    assert (row.handler, row.locks, row.changes, row.detach, row.card) == (
        "control.bootstrap:control",
        "fleet",
        True,
        False,
        "L22",
    )
    making = {"address", "gateway", "nameserver", "name", "no_tpm", "replan", "export", "on"}
    hidden = {option.field: option.until for option in check.options_of(row) if option.until is not None}
    assert hidden == {}, "review 628's M2: --on is in help once its run in containers passes (L20i), --retire (L25c)"
    assert {option.field for option in check.options_of(row) if option.until is None} == {
        *making,
        "add_device",
        "approve",
        "join",
        "update",
        "reboot",
        "replace",
        "approval",
        "rebuild",
        "retire",
        "give_up",
        "lift",
    }
    assert set(later.MAKING) == making
    functions = {
        name
        for name, value in vars(outside).items()
        if isinstance(value, types.FunctionType) and value.__module__ == outside.__name__
    }
    assert {call.name for call in privileges.CONTROL_CALLS} == functions - {"notes", "marked"}


def test_a_file_is_read_on_the_agent_s_transport_and_only_whole() -> None:
    asked = []

    def admin(answer):
        def get(path, query, *, deadline=None, agent=False):
            asked.append((path, query, deadline, agent))
            if isinstance(answer, Exception):
                raise answer
            return answer

        return types.SimpleNamespace(_get=get)

    assert outside.read_file(admin({"content": "boot\n"}), NODE, 9001, control.BOOT_FINISHED, 5.0) == "boot\n"
    assert asked == [(f"nodes/{NODE}/qemu/9001/agent/file-read", {"file": control.BOOT_FINISHED}, 5.0, True)]
    for said, met in (
        ("VM 9001 is not running", client.NotRunning),
        ("No QEMU guest agent configured", client.NoAgent),
    ):
        with pytest.raises(met):
            outside.read_file(admin(client.Refused(500, said, "a")), NODE, 9001, control.BOOT_FINISHED)
    for answer in ({"content": "cut", "truncated": True}, {"content": "x" * (outside.FILE_MOST + 1)}, {}):
        with pytest.raises(Malformed, match="no whole file"):
            outside.read_file(admin(answer), NODE, 9001, control.HOST_KEY)


def test_the_controller_s_later_words_at_a_computer_and_the_bootstrap_s_options_at_a_client_are_refused(capsys) -> None:
    """One row, two roads: at a computer whose fleet names no controller, unlock, sync, app and --replace (card L46h),
    --add-device, --approve (card L30c), --update and --reboot are refused as L22 refuses them, nothing asked; at a
    controller's client, the bootstrap's options and --retire are refused before anything is asked of the
    controller."""
    approval = {"approval": "0123456789abcdef0123456789abcdef"}
    words = ({"word": "unlock"}, {"word": "sync"}, {"word": "app"}, {"replace": True}, {"add_device": "agent"})
    words += ({"approve": "every_change"},)
    for values in (*words, {"update": "v3.0.0"}, {"reboot": True}, approval):
        status = control.control(None, address="192.0.2.20/24", gateway="192.0.2.1", **values)
        assert (status, capsys.readouterr().err.strip()) == (1, later.AT_A_COMPUTER)
    controller, asked = types.SimpleNamespace(controller="c"), []

    def connect(*_args):
        asked.append(_args)
        raise AssertionError("the controller was asked")

    for values, said in (
        ({"address": "192.0.2.20/24", "gateway": "192.0.2.1"}, later.MADE.format(controller="c")),
        ({"no_tpm": True, "word": "unlock"}, later.MADE.format(controller="c")),
    ):
        status = later.asked(controller, Path("/nonexistent"), values, connect=connect, opened=connect, read=connect)
        assert (status, capsys.readouterr().err.strip(), asked) == (1, said, [])


def test_any_verb_at_a_client_first_removes_a_bootstrap_key_a_hand_over_left_and_says_one_it_cannot(
    tmp_path: Path, capsys
) -> None:
    """Card L18j: a hand-over cut short between the fleet's record naming the controller and the key's removal leaves
    both halves in the client's folder; any verb at the client removes them first and says so, then goes on (here to
    the unenrolled refusal), every other file of the folder kept; a key that cannot be removed is said, and the verb
    goes on alike."""
    from claude_vm.control.client import remote

    home = types.SimpleNamespace(state=tmp_path / "state")
    folder, named = client_state.folder(home), types.SimpleNamespace(controller=record.new_id())
    folder.mkdir(parents=True)
    others = [client_state.KEY, client_saves.KEY, "known_hosts"]
    for half in (*HALVES, *others):
        (folder / half).write_text("left by a hand-over cut short\n")
    status = remote.client(home, named, VERBS["status"], None, {}, environ={})  # type: ignore[arg-type]
    err = capsys.readouterr().err.strip().splitlines()
    assert status == control.EXITS["refused"] and _halves(folder / control.RECORD) == []
    assert all((folder / each).is_file() for each in others)
    assert err[0] == later.UNBOOTSTRAPPED.format(folder=folder, controller=named.controller)
    assert "does not say how this computer reaches it" in err[1]
    (folder / control.KEY).mkdir()
    status = remote.client(home, named, VERBS["status"], None, {}, environ={})  # type: ignore[arg-type]
    err = capsys.readouterr().err.strip().splitlines()
    assert status == control.EXITS["refused"] and (folder / control.KEY).is_dir()
    assert err[0].startswith(f"error: the bootstrap key a hand-over left in {folder} could not be removed (")


def test_with_no_terminal_control_asks_nothing_and_retire_goes_to_its_run(capsys, monkeypatch) -> None:
    from claude_vm.control import retire_run

    status = control.control(None, address="192.0.2.20/24", gateway="192.0.2.1")
    assert (status, capsys.readouterr().err.strip()) == (1, control.NO_TERMINAL)
    routed: list[object] = []
    monkeypatch.setattr(retire_run, "control", lambda run, home, values, environ: routed.append(values) or 7)
    assert control.control(None, retire=True) == 7 and routed == [{"retire": True}]


def _released(root: Path) -> Path:
    """root made a release of this program as aw install leaves one: its record, its signers file, and the two files of
    its tree step 4 sends."""
    for name in control.SENT:
        (root / "lib" / "claude_vm" / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / "lib" / "claude_vm" / name, root / "lib" / "claude_vm" / name)
    (root / control.RELEASE_FILE).write_text(json.dumps({"version": "v1.0.0", "repository": ORIGIN}))
    (root / control.SIGNERS).write_text(SIGNERS)
    return root


HANDED = {"name": [RENAMED], "passkey": [SIGNED], "approvers": [APPROVED], "saves": [KEPT], "hand": [HANDED_OVER]}
HANDED |= {"import": [IMPORTED]}


def _ssh(folder: Path, guard, answer: object, status: int = 0, said: str = "", **steps: list[object]) -> Path:
    """A stand-in ssh first on PATH: the words it is given and what it reads put in folder, then, for the stub, answer
    said as one line on its output, said on its error, and status its exit; for each hand-over step, its answers in
    turn (STORED, JOINED, COMPUTED, RENAMED, SIGNED, APPROVED, KEPT and HANDED_OVER unless given), each a line on its
    output, or, where it is one, an answer's own {"raw": {"out", "err", "status"}}."""
    (folder / "bin").mkdir(parents=True, exist_ok=True)
    (folder / "ssh.py").write_text(STAND_IN)
    answers = {"stub": [answer], "store": [STORED], "tailnet": [JOINED], "computer": [COMPUTED], **HANDED, **steps}
    told = {
        step: [
            each["raw"]
            if isinstance(each, dict) and "raw" in each
            else {"out": each, "err": said if step == "stub" else "", "status": status if step == "stub" else 0}
            for each in listed
        ]
        for step, listed in answers.items()
    }
    (folder / "answers.json").write_text(json.dumps(told))
    (folder / "bin" / "ssh").write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -I {folder / "ssh.py"} "$@"\n')
    (folder / "bin" / "ssh").chmod(0o755)
    guard.first_on_path(folder / "bin")
    return folder


def _calls(folder: Path, step: str) -> list[dict]:
    """The stand-in ssh's calls for step, in turn."""
    if not (folder / "calls.jsonl").exists():
        return []
    return [each for each in map(json.loads, (folder / "calls.jsonl").read_text().splitlines()) if each["step"] == step]


def _comment(base: str) -> str:
    """The pool POOL's comment on the fake at base; empty where there is no such pool."""
    listed = {each["poolid"]: each.get("comment", "") for each in _pve(base, "GET", "pools")["data"]}
    return listed.get(POOL, "")


def _pooled(base: str, fleet: str) -> None:
    """The pool POOL made where missing, its comment fleet's mark of none where it holds no mark of fleet's."""
    listed = {each["poolid"] for each in _pve(base, "GET", "pools")["data"]}
    if f"fleet={fleet}" not in _comment(base):
        _pve(base, "PUT" if POOL in listed else "POST", "pools", poolid=POOL, comment=mark.Mark(fleet, mark.NONE).line)


def _kept_by(plain: bytes, _passphrase: Secret | None, _recipient: str | None) -> bytes:
    """export's _sealed stood in: plain sealed to KEPT_BY, whatever the passphrase."""
    return pyrage.encrypt(plain, [KEPT_BY.to_public()])


def _closed_port() -> int:
    """A local port nothing listens on: one the system gave, then closed."""
    with socket.socket() as bound:
        bound.bind(("127.0.0.1", 0))
        return bound.getsockname()[1]


def _control(
    host,
    pki,
    tmp_path: Path,
    monkeypatch,
    answers: dict,
    guard,
    release=True,
    steps=None,
    fields=FIELDS,
    stage: bool = False,
    piped: bool = False,
    fleet: bool = True,
    reached=None,
    sealing: bool = False,
    vms: tuple[str, ...] = (),
    two=None,
    vms_two: tuple[str, ...] = (),
    fields_two=FIELDS,
    vault_tokens=None,
    current_two: bool = False,
    unanswered: str = "",
    node: tuple[str, ...] = (),
    **values,
) -> tuple[int, list[str]]:
    """control's handler run in this process with the real run, at a terminal stood in, against the fake, in a home of
    its own at tmp_path (a run's locks are its process's for as long as it lives): the current host's place given, its
    vault's token HOST_UUID, each question answered by the first of answers, then the login and HANDING, else
    its default; this program a release (or not), its host's fields those given, the control VM a stand-in ssh that
    answers INSTALLED, then each hand-over step's answers of steps (STORED and JOINED unless given), and, unless stage,
    the template stage's judgement stood in as the base template SETTINGS name found usable; a terminal unless piped,
    the fleet's record made where missing and the pool marked (_pooled) unless fleet is false, an answer that is an
    exception raised, the place's reached host (its others) reached, the export sealed to KEPT_BY unless sealing, and
    vms the names of the fleet's VMs its pool lists (machines.owned), each of identity id-<name>; with two, the fleet's
    second host TWO the fake two (its pool marked too), whose pool lists vms_two and whose host.yml is fields_two, and
    with current_two TWO the current host, the first its other, and the host named unanswered reached through a proxy
    at a closed port (card L24d); and each host's token in the vault vault_tokens' by its name, HOST_UUID where it
    names none, an exception raised (card L19b); this computer's tailscale node's program none unless given (L18f)."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    root = _released(tmp_path / "release") if release else tmp_path
    monkeypatch.setattr(control, "PROGRAM_ROOT", root)
    monkeypatch.setattr(control, "HERE_TAILSCALE", node or (str(tmp_path / "no-tailscale"),))
    _ssh(tmp_path / "ssh", guard, INSTALLED, **(steps or {}))
    home = paths.Home(tmp_path, tmp_path / "state", tmp_path / "key", "variable")
    if fleet and record.read(home) is None:
        record.write(home, record.first(record.new_id()))
    held, key = record.read(home), None
    if fleet and held is not None:
        for each in (host, *([two] if two else [])):
            _pooled(each[0], held.fleet)
        key = _vault(home)
    (tmp_path / "person").mkdir(exist_ok=True)
    monkeypatch.setenv("HOME", str(tmp_path / "person"))
    monkeypatch.setattr(control, "vault_key", lambda _place, _environ: key)
    monkeypatch.setattr(export, "_sealed", SCRYPT if sealing else _kept_by)
    if two and reached is None:
        reached = types.SimpleNamespace(others=(model.OtherHost(name=TWO, address="192.0.2.250"),))
    place = control._Place(home, "pve", "pve", host[0], pin.kept(pki["ca"]), None, SETTINGS, fields, VALUES, reached)
    places = {"": place}
    if two:
        kept = pin.kept(pki["ca"])
        places[TWO] = control._Place(home, TWO, TWO, two[0], kept, None, SETTINGS, fields_two, VALUES, None)
    if two and current_two:
        first = types.SimpleNamespace(others=(model.OtherHost(name="pve", address="192.0.2.251"),))
        places = {"": dataclasses.replace(places[TWO], reached=first), "pve": dataclasses.replace(place, reached=None)}
    if unanswered:
        closed = f"http://127.0.0.1:{_closed_port()}"
        places = {k: dataclasses.replace(v, through=closed) if v.host == unanswered else v for k, v in places.items()}
    monkeypatch.setattr(control, "_place", lambda _environ, name="": places[name])
    tokens = vault_tokens or {}

    def token_of(at, _key):
        found = tokens.get(at.host, HOST_UUID)
        if isinstance(found, Exception):
            raise found
        return Secret(found)

    monkeypatch.setattr(control, "fleet_token", token_of)
    monkeypatch.setattr(ask, "terminal", lambda: 0)
    monkeypatch.setattr(ask, "shows", lambda: not piped)
    found, found_two = (
        tuple(types.SimpleNamespace(name=name, identity=f"id-{name}") for name in each) for each in (vms, vms_two)
    )

    def owned(on, _tail=machines.STAYS, _handed=()):
        return found_two if getattr(on, "name", "") == TWO else found

    monkeypatch.setattr(machines, "owned", owned)
    if not stage:

        async def usable(_ctx, _host, _settings, **_kwargs):
            return types.SimpleNamespace(template_id=SETTINGS["proxmox_template_vmid"]), None

        bases = {"pve": host[0], TWO: two[0] if two else ""}

        def pool(at: str) -> types.SimpleNamespace:
            return types.SimpleNamespace(pool=lambda _pool: types.SimpleNamespace(comment=_comment(bases[at])))

        opened = {name: types.SimpleNamespace(name=name, values={}, pool=POOL, client=pool(name)) for name in bases}
        monkeypatch.setattr(control, "engine_host", lambda at, _environ: contextlib.nullcontext(opened[at.host]))
        monkeypatch.setattr(template, "foreseen", usable)
    asked: list[str] = []
    handing = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), **HANDING}
    labels = {**answers, **{label: answer for label, answer in handing.items() if label not in answers}}

    async def answered(_running, text, default, choices=(), hidden=False, shown=None, **_kwargs):
        asked.append(text if shown is None else f"{shown.reveal()}\n{text}")
        found = next((answer for label, answer in labels.items() if text.endswith(label)), default)
        if isinstance(found, Exception):
            raise found
        return found

    monkeypatch.setattr(ask, "ask", answered)
    return control.control(None, **values), asked


def test_control_asks_the_yes_after_the_login_and_files_the_vmid_before_the_clone(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """The route settled before the yes; a no makes and files nothing; a yes files the VMID and the plan before the
    clone's call, makes the control VM, installs over the route's words, and ends with the
    fleet's record naming the controller controller.json names, which its last line says (card L18j). The plan says
    plainly what is weaker on the machines machines.yml lists (card L20c)."""
    base, _ = host
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD)}
    given = {"address": "192.0.2.30/24", "gateway": "192.0.2.1", "nameserver": "192.0.2.53", "name": "control-asked"}
    order: list[object] = []
    closing, own = access.Administrator.close, routes.Way(("-o", "ProxyJump=jump.invalid"), own=True)

    def close(admin) -> None:
        order.append("closed")
        closing(admin)

    async def way(run, name, fields, values, environ, home, machine) -> routes.Way:
        order.append((name, fields, values, machine))
        return own

    def listed(home, *, vms):
        assert tuple(vms) == ()
        return [fleet_machines.Machine("pi", "192.0.2.40", "me")]

    monkeypatch.setattr(access.Administrator, "close", close)
    monkeypatch.setattr(routes, "way", way)
    monkeypatch.setattr(fleet_machines, "load", listed)
    status, asked = _control(
        host, pki, tmp_path / "no", monkeypatch, {**login, "(yes/no)": "no"}, engine_guard, **given, no_tpm=True
    )
    question = asked[-1].splitlines()
    at = question.index(on.SECOND)
    assert question[at : at + 4] == on.said_plainly(["pi"])
    assert (status, capsys.readouterr().err.strip()) == (1, control.LEFT)
    # The route is settled before the yes, as a run settles it before anything else (review 563's L3).
    machine = ("the control VM control-asked", "192.0.2.30", names.BOOTSTRAP, control.SSH, control.PORT)
    assert order == [("pve", FIELDS, VALUES, machine), "closed"]
    folder = tmp_path / "no" / "state" / "controller"
    assert asked[-1].startswith("control makes the control VM control-asked, VMID ") and len(asked) == 3
    assert not (folder / control.RECORD).exists() and not (folder / control.KEY).exists()
    seen, folder = [], tmp_path / "yes" / "state" / "controller"
    cloned = outside.clone

    def clone(admin, node, source, newid, name, mark):
        seen.append(control.recorded(folder))
        return cloned(admin, node, source, newid, name, mark)

    monkeypatch.setattr(outside, "clone", clone)
    monkeypatch.setattr(fleet_machines, "load", lambda home, *, vms: [])
    order.clear()
    status, asked = _control(
        host, pki, tmp_path / "yes", monkeypatch, {**login, "(yes/no)": "yes"}, engine_guard, **given, no_tpm=True
    )
    # The login kept through step 4 for the last step (card L46v, in place of review 560's L3), and closed once the
    # pool's mark names the controller.
    assert order == [("pve", FIELDS, VALUES, machine), "closed"]
    out = capsys.readouterr().out.strip().splitlines()[-1]
    assert status == 0 and [each["address"] for each in seen] == ["192.0.2.30/24"]
    vmid = seen[0]["vmid"]
    assert out.startswith(f"The control VM control-asked (VMID {vmid}) runs at 192.0.2.30")
    imported = _calls(tmp_path / "yes" / "ssh", "import")
    assert [json.loads(each["stdin"].partition("\n")[0])["passphrase"] for each in imported] == [SEALED_WITH]
    handed = [INSTALLED, STORED, JOINED, COMPUTED, RENAMED, SIGNED, APPROVED, KEPT, IMPORTED, HANDED_OVER]
    # test: card L19c, the export imported before the last ssh, and with no VM to take the vault gone at once, said
    # naming no VM (card L86)
    unvaulted = taken.UNVAULTED_ALONE.split("{")[0].rstrip()
    assert f"{' '.join(each['said'] for each in handed)} {control.FORGOTTEN} {unvaulted}" in out
    # Step 4's ssh takes the words way gave, a jump of the person's own read with their
    # configuration (review 563's M1).
    sent = json.loads((tmp_path / "yes" / "ssh" / "argv.json").read_text())
    stub = shlex.join([*control.SUDO, control.STUB])
    assert sent[-6:] == [*own.words, "-p", "22", f"{names.BOOTSTRAP}@192.0.2.30", stub] and "-F" not in sent
    assert PASSWORD not in (tmp_path / "yes" / "ssh" / "stdin").read_text()
    named = json.loads((folder / client_state.FILE).read_text())["controller"]
    found = record.read(_home(tmp_path / "yes"))
    assert found is not None and (found.format, found.controller, found.handing_over) == (2, named, None)
    # test: card L66, the import names the controller, which the control VM's own record names (X25a's F8)
    framed = [each["stdin"].partition("\n")[0] for each in _calls(tmp_path / "yes" / "ssh", "import")]
    assert [json.loads(each)["controller"] for each in framed] == [named]
    assert mark.parse(_comment(host[0])) == mark.Mark(found.fleet, named)
    last = f"names the controller {named}: from this computer every verb is asked of it, and aw control sync collects"
    assert out.endswith(f"{last} the sessions a destroy saves there.")
    assert "tpmstate0" not in _config(base, vmid) and _config(base, vmid)["nameserver"] == "192.0.2.53"


def test_a_computer_that_never_learnt_of_the_controller_and_machines_yml_unread_are_refused_before_any_question(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Review 628: a computer whose record names no controller where the pool's mark names one is refused (UNLEARNT)
    before the login or the yes is asked, as is machines.yml that cannot be read (L5); a machine named as a VM of the
    pool is refused before the yes, nothing made."""
    base, _ = host
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD)}
    given = {"address": "192.0.2.72/24", "gateway": "192.0.2.1", "name": "control-unlearnt"}
    stale, held, another = tmp_path / "stale", record.first(record.new_id()), record.new_id()
    stale.mkdir()
    record.write(_home(stale), held)
    pools = {each["poolid"] for each in _pve(base, "GET", "pools")["data"]}
    _pve(base, "PUT" if POOL in pools else "POST", "pools", poolid=POOL, comment=mark.Mark(held.fleet, another).line)
    guests = _guests(base)
    status, asked = _control(host, pki, stale, monkeypatch, login, engine_guard, **given)
    err = capsys.readouterr().err.strip()
    filled = {"pool": POOL, "host": "pve", "controller": another, "file": record.path(_home(stale))}
    unlearnt = control.printer.said(control.UNLEARNT, {**filled, "init": control.Line("init", {}, host_flag="")})
    assert (status, asked, err) == (control.EXITS["refused"], [], unlearnt)
    assert _guests(base) == guests and _fleet(stale) == (record.NONE, None)
    comment = types.SimpleNamespace(comment=mark.Mark(held.fleet, another).line)
    engine = types.SimpleNamespace(pool=POOL, client=types.SimpleNamespace(pool=lambda _pool: comment))
    where = types.SimpleNamespace(settings={"proxmox_pool": POOL}, host="pve", home=_home(stale))
    named = dataclasses.replace(held, format=record.CONTROLLED, controller=another)
    assert control._unlearnt([engine], [where], held, stale / "state") == unlearnt
    assert control._unlearnt([engine], [where], named, stale / "state") == "", "a record naming it has learnt of it"
    unread = tmp_path / "unread"
    (paths.fleet_dir(_home(unread)) / fleet_machines.FILE).parent.mkdir(parents=True)
    (paths.fleet_dir(_home(unread)) / fleet_machines.FILE).write_text("pi: [\n")
    status, asked = _control(host, pki, unread, monkeypatch, login, engine_guard, **given)
    err = capsys.readouterr().err.strip()
    assert (status, asked) == (control.EXITS["refused"], [])
    assert err.startswith("error: ") and fleet_machines.FILE in err
    twin = tmp_path / "twin"
    (paths.fleet_dir(_home(twin)) / fleet_machines.FILE).parent.mkdir(parents=True)
    (paths.fleet_dir(_home(twin)) / fleet_machines.FILE).write_text("pi:\n  address: 192.0.2.40\n  user: me\n")
    status, asked = _control(host, pki, twin, monkeypatch, login, engine_guard, vms=("pi",), **given)
    err = capsys.readouterr().err.strip()
    assert status == control.EXITS["refused"] and not any(text.endswith("Make it? (yes/no)") for text in asked)
    assert err.startswith("error: ") and "pi is the name of a VM of the fleet's" in err and _guests(base) == guests


def test_a_refused_login_another_plan_a_privilege_lacking_and_an_unusable_route_are_said_and_nothing_is_asked_after(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    given = {"address": "192.0.2.40/24", "gateway": "192.0.2.1", "name": "control-said"}
    wrong = {"Administrator:": ADMIN, "Password:": Secret("not-the-password")}
    status, asked = _control(host, pki, tmp_path / "wrong", monkeypatch, wrong, engine_guard, **given)
    err = capsys.readouterr().err
    assert status == 1 and err.startswith("error: Proxmox refused the administrator's login") and "Traceback" not in err
    assert len(asked) == 2 and not (tmp_path / "wrong" / "state" / "controller").exists()
    folder = tmp_path / "planned" / "state" / "controller"
    folder.mkdir(parents=True, mode=0o700)
    control._record(folder, _plan("control-said", address="192.0.2.41/24"), 9052)
    right = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD)}
    status, asked = _control(host, pki, tmp_path / "planned", monkeypatch, right, engine_guard, **given)
    err = capsys.readouterr().err
    assert status == 1 and "keeps control's plan for VMID 9052" in err and "--address 192.0.2.41/24" in err
    assert len(asked) == 3 and asked[-1].endswith("as this run gives it? (yes/no)") and "--replan" in err
    monkeypatch.setattr(control, "lacking", lambda _admin: ["VM.PowerMgmt"])
    status, asked = _control(host, pki, tmp_path / "unheld", monkeypatch, right, engine_guard, **given)
    err = capsys.readouterr().err
    lacks = f"error: the administrator {ADMIN} lacks VM.PowerMgmt on the host pve's /"
    assert status == 1 and err.startswith(lacks) and len(asked) == 2
    # A route that cannot be used, a host that refuses to forward, is the route's sentence before the yes (review 563's
    # M2 and L3), never step 4's lost answer.
    monkeypatch.setattr(control, "lacking", lambda _admin: [])
    refused = "error: pve (root@127.0.0.1) refused to forward to the control VM control-said at 192.0.2.40."

    async def unusable(*_args) -> routes.Way:
        raise routes.Unusable(refused)

    monkeypatch.setattr(routes, "way", unusable)
    status, asked = _control(host, pki, tmp_path / "unrouted", monkeypatch, right, engine_guard, **given)
    err = capsys.readouterr().err.strip()
    why = "pve (root@127.0.0.1) refused to forward to the control VM control-said at 192.0.2.40"
    assert (status, err, len(asked)) == (1, control.UNSETTLED.format(why=why), 2)
    assert not (tmp_path / "unrouted" / "state" / "controller" / control.RECORD).exists()


def test_a_run_again_after_the_clone_s_answer_was_lost_goes_on_from_its_clone(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """The first run's clone was sent and its answer lost; the second run, its listing lagging past its own clone's
    Exists, waits for the listing and goes on from the VM its record's mark names: the record kept, one control VM."""
    base, directory = host
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.50/24", "gateway": "192.0.2.1", "name": "control-lost"}
    cloned = outside.clone

    def lost(*args):
        cloned(*args)
        raise ProxmoxError("the clone's answer was lost")

    monkeypatch.setattr(outside, "clone", lost)
    monkeypatch.setattr(control, "EVERY", 0.0)
    status, _ = _control(host, pki, tmp_path / "first", monkeypatch, login, engine_guard, **given)
    assert status == control.EXITS["failed"] and "the clone's answer was lost" in capsys.readouterr().err
    monkeypatch.setattr(outside, "clone", cloned)
    folder = tmp_path / "again" / "state" / "controller"
    shutil.copytree(tmp_path / "first" / "state" / "controller", folder)
    kept = control.recorded(folder)
    listed, lagging = access.Administrator.resources, [(), ()]
    monkeypatch.setattr(
        access.Administrator, "resources", lambda self, kind: lagging.pop() if lagging else listed(self, kind)
    )
    digest = "d" * 64
    monkeypatch.setattr(control, "_listed_digest", lambda where: digest)
    status, _ = _control(host, pki, tmp_path / "again", monkeypatch, login, engine_guard, **given)
    out, err = capsys.readouterr()
    said = control.recorded(folder) or {}
    imported, vault = said.get("imported"), said.get("export_vault")
    # test: review 645's H1, the export kept is of another vault than this home's, so the last step writes it again
    renewed = {"export": said.get("export"), "export_vault": vault, "imported": imported, "imported_vault": vault}
    # test: review 682's L6, the export written again records machines.yml's digest as it is, and the import its own
    renewed["export_machines"] = renewed["imported_machines"] = digest
    assert isinstance(vault, str) and len(vault) == 64 and vault != kept.get("export_vault")
    again = {**kept, "fleet_key": FLEET_KEY, control.PROBE_LINE: PROBE_KEY, **renewed, "export_hosts": kept["hosts"]}
    again["storing"] = True
    again[control.TAILNET] = {"node": JOINED["node"], "name": JOINED["name"]}
    assert (status, lagging) == (0, [])
    assert {key: (said.get(key), again.get(key)) for key in {*said, *again} if said.get(key) != again.get(key)} == {}
    assert isinstance(imported, str) and len(imported) == 64 and said.get("export") != kept["export"]
    assert control.EXPORT_VAULT_CHANGED in out and Path(str(said.get("export"))).is_file()
    left = _next_steps(out)
    assert str(said.get("export")) in left and str(kept["export"]) not in left, out
    # test: review 646, the host's hop has no key in the person's known-hosts files, so the export says it carries none
    assert export.UNKEYED.format(host="pve") in " ".join((out + err).split())
    named = [
        entry
        for entry in _pve(base, "GET", "cluster/resources", type="vm")["data"]
        if entry.get("name") == "control-lost"
    ]
    assert [entry["vmid"] for entry in named] == [kept["vmid"]]
    assert outside.marked(_config(base, kept["vmid"])["description"], kept["mark"])
    capsys.readouterr()


def _store_requests(folder: Path) -> list[dict]:
    return [json.loads(each["stdin"]) for each in _calls(folder, "store")]


def _home(at: Path) -> paths.Home:
    return paths.Home(at, at / "state", at / "key", "variable")


def _fleet(at: Path) -> tuple[str, str | None]:
    """The controller the fleet's record at at names, and the one its hand-over goes to."""
    found = record.read(_home(at))
    assert found is not None
    return found.controller, found.handing_over.controller if found.handing_over else None


def _vault(home: paths.Home) -> Secret:
    """home's vault key, the vault made holding the host's token where there is no key, with the host's folder the
    token is of (card L19a's export)."""
    if home.key_file.exists():
        return Secret(home.key_file.read_text(encoding="ascii").strip())
    (paths.fleet_dir(home) / overrides.HOSTS / "pve").mkdir(parents=True, exist_ok=True)
    key = vaultkey.make_key(home.key_file)
    sealed.create(home, key)
    sealed.put(home, key, "token", Secret(HOST_UUID), host="pve")
    return key


def _keyed(keyed: list[bool], at: Path):
    """bootstrap_key, saying into keyed whether the person's home folder at/person held a file as it was called."""
    making = control.bootstrap_key

    def key(folder: Path) -> str:
        keyed.append(bool(_person(at)))
        return making(folder)

    return key


def _copied(first: Path, into: Path) -> Path:
    """first's state folder, fleet and vault key copied into into: its bootstrap record."""
    shutil.copytree(first / "state", into / "state")
    shutil.copytree(first / "fleet", into / "fleet")
    shutil.copy2(first / "key", into / "key")
    [kept] = (into / "state").rglob(control.RECORD)
    return kept


def _before_the_last_step(first: Path, into: Path, handing: bool = True) -> Path:
    """first's state folder and fleet copied into into, its fleet's record handing the fleet over to the controller
    controller.json names (or, handing false, naming none and handing nothing over, as before step 4) and a bootstrap
    key made where the last step removed it: its bootstrap record."""
    kept = _copied(first, into)
    named = json.loads((kept.parent / client_state.FILE).read_text())["controller"]
    found = record.read(_home(into))
    assert found is not None
    over = record.HandingOver(named, ()) if handing else None
    record.write(_home(into), dataclasses.replace(found, controller=record.NONE, handing_over=over))
    control.bootstrap_key(kept.parent)
    return kept


def _unhanded(first: Path, into: Path) -> Path:
    return _before_the_last_step(first, into, handing=False)


def _handing(
    monkeypatch,
    base: str,
    at: Path,
    refused: dict[str, str],
    urls: dict | None = None,
    readers: list | None = None,
    identities: dict[str, str] | None = None,
) -> list[tuple]:
    """Each VM's hand-over (machines._one) stood in, its route too: each one met, with the list of the record at at
    and the controller it and the pool POOL's mark at base name then, what it was given, its host's name and the URL
    its administrator signed in at (urls', _signing), the probe line it was given in readers; refused["name"]'s
    refused, and the run stopped (ctx.stopping) once refused["after"]'s is handed over; its identity identities'."""
    met: list[tuple] = []

    async def settle(_ctx, _host) -> object:
        return types.SimpleNamespace()

    async def one(_ctx, _host, _route, _admin, name, key, ids, reader="") -> tuple[str, str]:
        (readers if readers is not None else []).append(reader)
        found = record.read(_home(at))
        assert found is not None and found.handing_over is not None
        named = mark.parse(_comment(base)).controller
        said_key = f"{key.type} {key.data}"
        url = (urls or {}).get(id(_admin), "")
        met.append((name, found.handing_over.machines, found.controller, named, said_key, ids, _host.name, url))
        if name == refused.get("name"):
            raise machines.Refused(machines.UNKEYED.format(name=name, why="refused here"))
        if name == refused.get("after"):
            _ctx.stopping.set()
        return f"{name} is handed over.", (identities or {}).get(name, f"id-{name}")

    monkeypatch.setattr(routes, "settle", settle)
    monkeypatch.setattr(machines, "_one", one)
    return met


LOST = {"raw": {"out": None, "err": "Connection to 192.0.2.60 closed by remote host.\n", "status": 255}}
GAMMA = "agent-warehouse-89abcdef-0123-4567-89ab-0123456789ab"


# A refusal at alpha, a stop after alpha, a stop after beta (the last VM), and the last ssh lost after the VMs.
STOPS = {
    "refused": ({"name": "alpha"}, ("alpha", "beta"), ()),
    "alpha": ({"after": "alpha"}, ("beta",), ("alpha",)),
    "beta": ({"after": "beta"}, (), ("alpha", "beta")),
    "hand": ({}, (), ("alpha", "beta")),
}


@pytest.mark.parametrize("stop", STOPS)
def test_the_vms_are_handed_over_before_the_mark_and_the_record_name_the_controller_and_a_run_again_finishes(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys, stop
) -> None:
    """The plan names the fleet's VMs and their next start; the record lists them, the controller's key kept, before
    the first is met; each is taken off once handed over, its identity kept. A VM refused, a stop after a VM, or the
    last ssh lost ends the run with the VMs left listed, the mark and the record naming no controller; a run again,
    gamma made between the runs, hands over the VMs left and gamma alone, then names it in both (card L19, H1)."""
    base, _ = host
    refused, left, handed = STOPS[stop]
    first, again = tmp_path / "first", tmp_path / "again"
    readers: list[str] = []
    met = _handing(monkeypatch, base, first, dict(refused), readers=readers)
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.60/24", "gateway": "192.0.2.1"}
    steps = {"hand": [LOST]} if stop == "hand" else {}
    vms = ("alpha", "beta")
    status, asked = _control(host, pki, first, monkeypatch, login, engine_guard, steps=steps, vms=vms, **given)
    err = capsys.readouterr().err.strip()
    assert control.HANDING_VMS.format(names="alpha, beta") in _yes(asked)
    folder = first / "state" / "controller"
    named = json.loads((folder / client_state.FILE).read_text())["controller"]
    fleet_id = record.read(_home(first)).fleet
    lists = [("alpha", ("alpha", "beta")), ("beta", ("beta",))][: 1 if stop in ("refused", "alpha") else 2]
    assert [(name, listed) for name, listed, *_ in met] == lists
    assert {(each[2], each[3], each[4], each[5]) for each in met} == {
        (record.NONE, mark.NONE, FLEET_KEY, (fleet_id, named))
    }
    assert status == control.EXITS["failed"] and err.startswith("error: "), err
    assert (stop == "hand") is (len(_calls(first / "ssh", "hand")) == 1)
    assert (stop in ("alpha", "beta")) is (machines.STOPPED in err), err
    found = record.read(_home(first))
    assert found is not None and found.handing_over == record.HandingOver(named, left)
    probed = record.Controller(named, FLEET_KEY, reader=PROBE_KEY)
    assert (found.controller, found.controllers) == (record.NONE, (probed,))
    assert mark.parse(_comment(base)).controller == mark.NONE
    kept = control.recorded(folder)
    assert (kept["fleet_key"], kept.get("handed", [])) == (FLEET_KEY, [f"id-{name}" for name in handed])
    assert control.probe_line(kept) == PROBE_KEY  # test: review 727's H1, the probe key kept for the record
    assert readers == [PROBE_KEY] * len(met)  # test: review 730's M1, each VM's hand-over given the probe key's line
    # test: card L67, each VM's name kept beside its identity, which the take says (X25a's F5)
    assert kept.get(control.HANDED_NAMES, {}) == {f"id-{name}": name for name in handed}
    _copied(first, again)
    met = _handing(monkeypatch, base, again, {}, identities={"gamma": GAMMA})
    # test: finding 32 of card L43, gamma's take gives up with no address landed: named as left to take, exit 2
    from claude_vm.control.client import remote, transport
    from claude_vm.control.service.signins import UNPLACED

    unplaced = transport.Answered(UNPLACED, "no status read that landed gave this machine an address", {})
    monkeypatch.setattr(taken, "PLACED_MOST", 0.0)
    monkeypatch.setattr(remote, "_start", lambda *given: (_ for _ in ()).throw(unplaced))
    monkeypatch.setitem(taken.take.__kwdefaults__, "connect", lambda *given: types.SimpleNamespace(close=lambda: None))
    status, _ = _control(host, pki, again, monkeypatch, {}, engine_guard, vms=("alpha", "beta", "gamma"), **given)
    out, err = capsys.readouterr()
    assert status == control.EXITS["failed"] and [name for name, *_ in met] == [*left, "gamma"], err
    assert all(f"{name} is handed over." in err for name in (*left, "gamma")), err
    goes_on = taken.goes_on([f"gamma ({GAMMA})"])
    # the run's end and its NEXT STEPS each say it
    assert "aw control take" in goes_on and " ".join((out + err).split()).count(goes_on) == 2, out + err
    found = record.read(_home(again))
    assert found is not None and (found.controller, found.handing_over) == (named, None)
    assert found.controllers == (record.Controller(named, FLEET_KEY, reader=PROBE_KEY),)
    assert mark.parse(_comment(base)) == mark.Mark(fleet_id, named)


# card L20f: the adopted machines' hand-over at control's last step.
MACHINE_HOST = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIDiN4f9MRQK2rmbAW1oyWLUf6tfX5oTqwuPykg0QlybF"


@dataclasses.dataclass
class _Adopted:
    """An adopted machine of the test's own (adopted.Reach) and the controller's two acts on it: its marker, its
    account's key lines, the controller's key handed in (key), whether the controller's login is shut out, and whether
    it answers at all (gone: off for good, review 748's H1)."""

    name: str
    data: bytes
    lines: list[str]
    shut: bool = False
    stops: bool = False
    key: object = None
    held: tuple[str, ...] = (MACHINE_HOST,)
    gone: bool = False

    def keyed(self) -> list[str]:
        return [each for each in self.lines if getattr(self.key, "data", "") in each]

    async def read(self) -> object:
        from claude_vm.guest import marker

        return marker.NotReached("ssh: connect to host: Connection timed out") if self.gone else _read_mark(self.data)

    async def add(self) -> object:
        from claude_vm.guest import keylines

        state = "held" if self.keyed() else "added"
        if not self.keyed():
            self.lines.append(f"{self.key.type} {self.key.data} agent-warehouse")  # type: ignore[attr-defined]
        return keylines.Added(".ssh/authorized_keys", state, keylines.SSHD)

    async def undo(self, added: object) -> str:
        from claude_vm.control import adopted

        self.lines = [each for each in self.lines if each not in self.keyed()]
        return adopted.UNDONE

    async def swap(self, data: bytes, expect: str, shown: object, said: object = None) -> object:
        from claude_vm.guest import marker

        now = marker.token(_read_mark(self.data))
        if now != expect:
            return marker.Differs(now)
        self.data = data
        return marker.Done(True)

    async def take(self, lost: object) -> object:
        from test_aw_run_lock import FreeLease

        from claude_vm.guest import runlock

        return FreeLease(runlock.Holder("fleet", "hand-over", 0))


def _read_mark(data: bytes) -> object:
    from claude_vm.guest import marker

    return marker.parse(data)


def _unsent(*_: object) -> None:
    """The connect of a run that must send no machines.yml (card L69; review 693's M3)."""
    raise AssertionError("machines.yml was sent where the controller's copy is the file's")


def _adopting(monkeypatch, made: dict[str, _Adopted]) -> list[tuple[str, str]]:
    """This computer's reach of made (handing.reaches) and the controller's jobs on them (handing.ran) stood in: the
    scan shows MACHINE_HOST, the proof logs in where its key's line stands and the login is not shut, the run stopped
    once the proof of one that stops ends; each job asked."""
    from claude_vm.control.client import handing
    from claude_vm.control.job import prove
    from claude_vm.ssh import runner

    asked: list[tuple[str, str]] = []
    by_identity = {runner.listed_identity(name): each for name, each in made.items()}
    runs: list[object] = []

    @contextlib.asynccontextmanager
    async def reaches(run, home, listed, *, key, fleet, controller, vault_key, environ):
        runs.append(run)
        for each in made.values():
            each.key = key
        yield [made[name] for name in listed]

    def ran(kind, params, *_):
        machine = by_identity[str(params[prove.MACHINE])]
        asked.append((kind, machine.name))
        if kind == names.SCAN_MACHINE:
            return ({"kind": prove.SCANNED, "data": {prove.KEYS: [MACHINE_HOST]}},)
        if machine.stops:
            runs[-1].stopping.set()  # type: ignore[attr-defined]
        return "Permission denied (publickey)." if machine.shut or not machine.keyed() else ()

    monkeypatch.setattr(handing, "reaches", reaches)
    monkeypatch.setattr(handing, "ran", ran)
    monkeypatch.setattr(client_state, "read", lambda at, controller: types.SimpleNamespace(folder=at))
    monkeypatch.setattr(control, "_relisted", lambda *_: "")
    return asked


def test_the_adopted_machines_are_handed_over_at_the_last_step_and_one_whose_proof_fails_or_a_stop_by_a_run_again(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Card L20f: a fleet with adopted machines is handed over whole by control: at the last step, after the VMs and
    the bootstrap key, each machine scanned and proved by the controller's jobs and its marker written here, the pools'
    marks then the record naming the controller. A machine whose proof fails keeps its line as it was and stays on the
    record's list, the run failing (J6's 2), as does one a stop left untouched; a run again sends no last step and hands
    both over, the list then empty."""
    base, _ = host
    first = tmp_path / "first"
    home = _home(first)
    fleet_id = record.new_id()
    record.write(home, record.first(fleet_id))
    (paths.fleet_dir(home) / fleet_machines.FILE).write_text(
        "".join(f"{name}:\n  address: 192.0.2.4{at}\n  user: me\n" for at, name in enumerate(("pi", "box", "cat")))
    )
    day = datetime.date(2026, 12, 1)
    made = {
        name: _Adopted(name, _rendered(name, day, fleet_id), ["ssh-ed25519 AAAAperson me@laptop"])
        for name in ("pi", "box", "cat")
    }
    made["box"].shut = made["box"].stops = True
    relisted = control._relisted
    asked = _adopting(monkeypatch, made)
    monkeypatch.setattr(control, "_relisted", lambda *given: relisted(*given, connect=_unsent))
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.60/24", "gateway": "192.0.2.1"}
    status, questions = _control(host, pki, first, monkeypatch, login, engine_guard, **given)
    out, err = capsys.readouterr()
    assert any(on.UNREACHED in each for each in questions)
    named = json.loads((first / "state" / "controller" / client_state.FILE).read_text())["controller"]
    assert status == control.EXITS["failed"] and "Still to hand over" in err, err
    every = ("pi", "box", "cat")
    proved = [(names.PROVE_MACHINE, "pi"), (names.PROVE_MACHINE, "box")]
    assert asked == [(names.SCAN_MACHINE, name) for name in every] + proved
    assert [_read_mark(made[name].data).controller for name in every] == [named, mark.NONE, mark.NONE]
    assert [len(made[name].lines) for name in every] == [2, 1, 1] and control.ADOPTED_STOPPED.format(name="cat") in err
    # test: review 682's L6, the first run's export records machines.yml's digest as it is, so it is written once
    [kept] = (first / "state").rglob(control.RECORD)
    assert json.loads(kept.read_text())["export_machines"] == control._listed_digest(home) != ""
    assert "Writing the fleet's export again" not in out + err
    found = record.read(home)
    left = record.HandingOver(named, ("box", "cat"))
    assert found is not None and (found.controller, found.handing_over) == (named, left)
    assert mark.parse(_comment(base)) == mark.Mark(fleet_id, named)
    # test: card L86, at a fleet with a host the record's controller is said as the pool's mark's
    assert f"(its controller, {named}, {engine_init.POOL_S})" in err, err
    # Review 663's H2: the vault and its key stay while machines are left, said.
    assert sealed.path(home).exists() and "box, cat are still to hand over" in err
    made["box"].shut = made["box"].stops = False
    again = tmp_path / "again"
    _copied(first, again)
    # Review 663's H1: the run again is the person's bare control, at this computer, now the controller's client.
    monkeypatch.setattr(dispatch, "_home", lambda *_: _home(again))
    status = dispatch.dispatch(REPO, VERBS["control"], before.RunWords(), {}, environ=dict(os.environ))
    out, err = capsys.readouterr()
    assert status == 0 and not _calls(again / "ssh", "hand"), err
    assert [_read_mark(made[name].data).controller for name in every] == [named] * 3
    assert asked[5:] == [(kind, name) for kind in (names.SCAN_MACHINE, names.PROVE_MACHINE) for name in every]
    found = record.read(_home(again))
    assert found is not None and (found.controller, found.handing_over) == (named, None)
    assert not sealed.path(_home(again)).exists() and taken.UNVAULTED_ALONE.split(":")[0] in out, out
    # test: review 671's L2, the list emptied finishes the take and says so
    assert control.HANDED_WHOLE in out, out


def test_the_vms_a_run_again_hands_over_leave_out_each_adopted_name_in_any_case() -> None:
    """Review 663's L2: the VMs' list on a run again leaves out the adopted machines' names compared by casefold, as
    the record's list and adopted.py compare them."""
    assert control._vms_left(("alpha", "Pi", "BOX"), ["pi", "box"]) == ("alpha",)


def test_a_run_again_s_hand_over_drops_a_name_gone_from_machines_yml_says_one_unshaped_and_scans_none_after_a_stop(
    tmp_path, monkeypatch
) -> None:
    """Review 671's L1 and L2 and 663's L3, at adopted_over itself: a name the record still hands over that
    machines.yml lists no longer is taken off the list with a sentence (the list left empty dropped); a machines.yml
    that no longer holds its shape is said, never raised; and once a stop comes, no machine after it is scanned."""
    home, fleet_id, named = _home(tmp_path), record.new_id(), record.new_id()
    every = ("pi", "box", "cat")
    listing = paths.fleet_dir(home) / fleet_machines.FILE

    def held(*machines: str) -> None:
        first = record.first(fleet_id)
        over = record.HandingOver(named, machines)
        record.write(home, dataclasses.replace(first, format=record.CONTROLLED, controller=named, handing_over=over))

    def over(ctx: types.SimpleNamespace) -> tuple[int, str]:
        given = (ctx, home, named, {"HOME": str(tmp_path)}, lambda: Secret("key"))
        return asyncio.run(control.adopted_over(*given, say=lambda text: None))  # type: ignore[arg-type]

    held(*every, "gone")
    listing.write_text("".join(f"{name}:\n  address: 192.0.2.4{at}\n  user: me\n" for at, name in enumerate(every)))
    day = datetime.date(2026, 12, 1)
    made = {name: _Adopted(name, _rendered(name, day, fleet_id), ["ssh-ed25519 AAAAperson me@x"]) for name in every}
    asked = _adopting(monkeypatch, made)
    monkeypatch.setattr(control, "recorded", lambda folder: {"fleet_key": FLEET_KEY})
    from claude_vm.control.client import handing

    scanning, ctx = handing.ran, types.SimpleNamespace(stopping=asyncio.Event())

    def stopped(kind, params, *rest):
        ctx.stopping.set()
        return scanning(kind, params, *rest)

    monkeypatch.setattr(handing, "ran", stopped)
    status, said = over(ctx)
    release = control.Line("release", {"name": "gone"}, host_flag="")
    gone = control.printer.said(control.UNLISTED_NOW, {"name": "gone", "release": release})
    assert status == control.EXITS["failed"] and said.startswith(gone), said
    assert asked == [(names.SCAN_MACHINE, "pi")] and control.ADOPTED_STOPPED.format(name="cat") in said
    found = record.read(home)
    assert found is not None and found.handing_over == record.HandingOver(named, every)
    listing.write_text("pi: [\n")
    status, said = over(types.SimpleNamespace(stopping=asyncio.Event()))
    unread = f"The adopted machines {control.UNREAD_NAMES} were not handed over"
    assert status == control.EXITS["failed"] and said.startswith(unread), said
    held("gone")
    listing.write_text("")
    assert over(types.SimpleNamespace(stopping=asyncio.Event())) == (control.EXITS["done"], gone)
    found = record.read(home)
    assert found is not None and (found.controller, found.handing_over) == (named, None)


@pytest.mark.parametrize("listed", [("pi",), ("pi", "box")])
def test_the_adopted_machines_hand_over_says_one_machine_as_one_and_two_as_two(tmp_path, monkeypatch, listed) -> None:
    """Card L86 (review 724's L3): adopted_over's handing and its not handed over name one machine as one and two as
    two, each sentence chosen by the count machines.yml lists."""
    home = _home(tmp_path)
    paths.fleet_dir(home).mkdir(parents=True, exist_ok=True)
    listing = paths.fleet_dir(home) / fleet_machines.FILE
    listing.write_text("".join(f"{name}:\n  address: 192.0.2.4{at}\n  user: me\n" for at, name in enumerate(listed)))
    monkeypatch.setattr(control, "recorded", lambda folder: {"fleet_key": FLEET_KEY})
    monkeypatch.setattr(control, "_relisted", lambda *_: "")
    monkeypatch.setattr(control, "_unlisted", lambda *_: [])

    def unenrolled(*_: object) -> None:
        raise client_state.Unenrolled("no state folder")

    monkeypatch.setattr(client_state, "read", unenrolled)
    spoken: list[str] = []
    given = (types.SimpleNamespace(stopping=asyncio.Event()), home, record.new_id(), {}, lambda: Secret("key"))
    status, said = asyncio.run(control.adopted_over(*given, say=spoken.append))  # type: ignore[arg-type]
    one = len(listed) == 1
    handing = control.HANDING_ADOPTED_ONE if one else control.HANDING_ADOPTED
    unhanded = control.ADOPTED_UNHANDED_ONE if one else control.ADOPTED_UNHANDED
    names_said = ", ".join(listed)
    filled = {"names": names_said, "why": "no state folder", "control": control.Line("control", {}, host_flag="")}
    assert spoken == [handing.format(names=names_said)]
    assert (status, said) == (control.EXITS["failed"], control.printer.said(unhanded, filled))


def test_a_run_again_sends_a_machines_yml_changed_since_the_import_before_any_scan_and_an_unchanged_one_sends_none(
    tmp_path, monkeypatch
) -> None:
    """Card L69 (review 682's M1): at a run again, a machines.yml other than the one the controller took last (the
    bootstrap record's imported_machines) is sent by machines.listed over the client's session before any machine is
    scanned, the controller's copy then the new one and its digest kept, and the run says so; one unchanged sends
    nothing; an answer lost or in another form, or a file past what a job is handed, keeps no digest, so the next run
    sends again, and the digest kept is of the text sent (review 693's M3, L1, L3); one the controller's reader refuses
    (one of its hosts' names) is said, with its reason, as not handed over, the list and the digest as they were."""
    from test_control_opened import LAB, Passing, unwidened

    from claude_vm.control import layer
    from claude_vm.control.client import transport
    from claude_vm.control.job import status_read
    from claude_vm.control.service import admission, api, approvals, controls
    from claude_vm.control.service import opened as service_opened
    from claude_vm.control.service.admission import Kind

    home, fleet_id, named = _home(tmp_path / "computer"), record.new_id(), record.new_id()
    over = record.HandingOver(named, ("pi",))
    handing = dataclasses.replace(record.first(fleet_id), format=record.CONTROLLED, controller=named, handing_over=over)
    record.write(home, handing)
    old, new = (f"pi:\n  address: 192.0.2.4{at}\n  user: me\n" for at in (0, 1))
    listing = paths.fleet_dir(home) / fleet_machines.FILE
    listing.write_text(new)
    folder = client_state.folder(home)
    folder.mkdir(parents=True)
    digest = hashlib.sha256(old.encode()).hexdigest()
    (folder / control.RECORD).write_text(json.dumps({"fleet_key": FLEET_KEY, "imported_machines": digest}))
    monkeypatch.setattr(control, "recorded", lambda at: json.loads((at / control.RECORD).read_text()))
    where = service_opened.home(tmp_path / "controller")
    (paths.fleet_dir(where) / paths.HOSTS / "lab").mkdir(parents=True)
    (paths.fleet_dir(where) / paths.HOSTS / "lab" / hosts.HOST_FILE).write_text(LAB)
    record.write(where, record.first(fleet_id))
    copy = paths.fleet_dir(where) / fleet_machines.FILE
    copy.write_text(old)
    relisted = control._relisted
    rendered = _rendered("pi", datetime.date(2026, 12, 1), fleet_id)
    made = {"pi": _Adopted("pi", rendered, ["ssh-ed25519 AAAAperson me@x"])}
    asked = _adopting(monkeypatch, made)
    acts: list[tuple[str, str]] = []

    async def act(caller: api.Caller, method: str, outcome: str, subject: str | None) -> None:
        acts.append((method, outcome))

    fleet_read = service_opened.Opened(where, None, status_read.Documents(tmp_path / "jobs"))  # type: ignore[arg-type]
    relisting = controls.listed(act, fleet_read.relist, Passing(), unwidened)  # type: ignore[arg-type]
    served = api.Api("3.1.0", (relisting,))
    seat = (names.Role.BRIDGE, Kind.COMPUTER)
    caller = api.Caller(admission.table(served.operations)[seat], 0, names.Role.BRIDGE, "laptop1")

    class Session:
        def call(self, method: str, params: dict[str, object]) -> object:
            asked.append((method, ""))
            said = asyncio.run(served.dispatch(api.Request(method, dict(params)), caller))
            refused = transport._answered(said)
            if refused is not None:
                raise refused
            return said["result"]

        def end(self) -> None:
            pass

        def close(self) -> None:
            pass

    class Lost(Session):
        def call(self, method: str, params: dict[str, object]) -> object:
            super().call(method, params)
            raise transport.Lost("the controller's answer was lost")

    class Other(Session):
        def call(self, method: str, params: dict[str, object]) -> object:
            return {"digest": "0" * 64, "listed": True}

    class Held(Session):
        def call(self, method: str, params: dict[str, object]) -> object:
            sent.append(params)
            raise transport.Answered(approvals.REQUIRED, "waits", {"approval": "a" * 32})

    sent: list[dict[str, object]] = []

    environ = {"HOME": str(tmp_path)}
    monkeypatch.setattr(control, "_relisted", lambda *given: relisted(*given, connect=lambda *_: Session()))

    def over_again() -> tuple[int, str]:
        given = (types.SimpleNamespace(stopping=asyncio.Event()), home, named, environ, lambda: Secret("key"))
        return asyncio.run(control.adopted_over(*given, say=lambda text: None))  # type: ignore[arg-type]

    status, said = over_again()
    assert status == control.EXITS["done"] and said.startswith(control.LISTED_SENT), said
    assert copy.read_text() == new and asked[:2] == [(controls.LISTED, ""), (names.SCAN_MACHINE, "pi")], asked
    taken_now = hashlib.sha256(new.encode()).hexdigest()
    assert control.recorded(folder)["imported_machines"] == taken_now and acts == [(controls.LISTED, "admitted")]

    def unsent(*_: object) -> None:
        raise AssertionError("an unchanged machines.yml was sent")

    assert relisted(home, named, environ, connect=unsent) == ""
    third = new.replace("me", "you")
    # test: review 709's L1, the real reader of what a held text widens (bootstrap._wider): a user, a machine added
    added = new + "nas:\n  address: 192.0.2.60\n  user: me\n"
    assert control._wider(home, new, third) == ("pi",) and control._wider(home, new, added) == ("nas",)
    assert control._wider(home, "", third) == () == control._wider(home, added, new)
    listing.write_text(third + "#" * layer.EACH_MOST + "\n")
    with pytest.raises(control.Refused, match="hands a job"):
        relisted(home, named, environ, connect=unsent)
    listing.write_text(third)
    for session, why in ((Lost, "was lost"), (Other, control.LISTED_UNREAD), (Held, r"approval \(a{32}\)")):
        with pytest.raises(control.Refused, match=why):
            relisted(home, named, environ, connect=lambda *_, made=session: made())
        assert control.recorded(folder)["imported_machines"] == taken_now
    assert copy.read_text() == third
    [one] = sent
    kept = json.loads((folder / control.LISTING).read_text())
    assert one["text"] == third and kept["request"] == one["request_id"] and len(str(one["request_id"])) == 32, kept
    listed_digest = control._listed_digest
    monkeypatch.setattr(control, "_listed_digest", lambda where: "e" * 64)
    assert relisted(home, named, environ, connect=lambda *_: Session()) == control.LISTED_SENT
    taken_now = hashlib.sha256(third.encode()).hexdigest()
    assert control.recorded(folder)["imported_machines"] == taken_now
    monkeypatch.setattr(control, "_listed_digest", listed_digest)
    record.write(home, handing)
    asked.clear()
    listing.write_text("lab:\n  address: 192.0.2.50\n  user: me\n")
    status, said = over_again()
    unread = f"The adopted machines {control.UNREAD_NAMES} were not handed over (machines.yml changed since"
    assert status == control.EXITS["failed"] and said.startswith(unread) and controls.UNLISTED in said, said
    assert "lab" in said.split(controls.UNLISTED, 1)[1] and str(tmp_path) not in said, said
    assert asked == [(controls.LISTED, "")] and copy.read_text() == third, asked
    assert control.recorded(folder)["imported_machines"] == taken_now
    found = record.read(home)
    assert found is not None and found.handing_over == over


def test_a_joined_computer_sends_machines_yml_only_where_it_changed_since_the_controller_took_it(
    tmp_path, monkeypatch
) -> None:
    """Card L44d: a computer joined to the controller keeps no bootstrap record, so the digest of what the controller
    took last is kept in LISTING (taken), through a held or a lost send, and machines.yml sent only where it
    differs."""
    from claude_vm.control.client import transport

    home, named = _home(tmp_path), record.new_id()
    listing = paths.fleet_dir(home) / fleet_machines.FILE
    listing.parent.mkdir(parents=True, exist_ok=True)
    whole = "pi:\n  address: 192.0.2.40\n  user: me\nnas:\n  address: 192.0.2.60\n  user: me\n  port: 2222\n"
    listing.write_text(whole + "  repos: [a, b]\n  automation: true\n")
    folder = client_state.folder(home)
    folder.mkdir(parents=True)
    monkeypatch.setattr(client_state, "read", lambda at, controller: controller)
    sent: list[str] = []

    class Session:
        def call(self, method: str, params: dict[str, object]) -> object:
            sent.append(str(params["text"]))
            return {"digest": hashlib.sha256(str(params["text"]).encode()).hexdigest(), "listed": True}

        def end(self) -> None:
            pass

        def close(self) -> None:
            pass

    class Lost(Session):
        def call(self, method: str, params: dict[str, object]) -> object:
            raise transport.Lost("the controller did not answer")

    environ = {"HOME": str(tmp_path)}
    assert control.recorded(folder) is None
    assert control._relisted(home, named, environ, connect=lambda *_: Session()) == control.LISTED_SENT
    assert control._relisted(home, named, environ, connect=lambda *_: Lost()) == "" and len(sent) == 1
    file = listing.read_text()
    assert sent == [file] and json.loads((folder / control.LISTING).read_text())["sent"] == file
    digest = hashlib.sha256(file.encode()).hexdigest()
    assert json.loads((folder / control.LISTING).read_text())[control.LISTING_TAKEN] == digest
    listing.write_text(file + "box:\n  address: 192.0.2.70\n  user: me\n")
    with pytest.raises(control.Refused, match="did not answer"):
        control._relisted(home, named, environ, connect=lambda *_: Lost())

    class Reviewing(Session):
        def call(self, method: str, params: dict[str, object]) -> object:
            raise transport.Answered("devices.review", "a device is answered only for that review", {})

    with pytest.raises(control.Refused, match="only for that review; that computer ends it with aw control reviewed$"):
        control._relisted(home, named, environ, connect=lambda *_: Reviewing())
    assert json.loads((folder / control.LISTING).read_text())[control.LISTING_TAKEN] == digest
    assert control._relisted(home, named, environ, connect=lambda *_: Session()) == control.LISTED_SENT
    assert sent == [file, listing.read_text()]
    assert control._relisted(home, named, environ, connect=lambda *_: Lost()) == ""


def test_a_run_again_goes_to_the_adopted_hand_over_with_no_option_but_the_bootstrap_s(tmp_path, monkeypatch, capsys):
    """Review 671's M1: control at a client whose record hands adopted machines over goes to adopted_again bare or with
    the bootstrap's own options alone; a later word, --retire, --replace or --approve goes on as it would."""
    from claude_vm.control.client import remote

    home = types.SimpleNamespace(state=tmp_path / "state")
    named = record.new_id()
    held = types.SimpleNamespace(controller=named, handing_over=record.HandingOver(named, ("pi",)))
    again: list[object] = []
    monkeypatch.setattr(control, "adopted_again", lambda run, where, found, environ: again.append(found) or 0)
    from claude_vm.control import retire_run

    monkeypatch.setattr(retire_run, "control", lambda *_: 1)
    making = {"address": "192.0.2.9/24", "name": "ctl", "no_tpm": True, "retire": False}
    for values in ({}, making, {"retire": True}, {"word": "sync"}, {"replace": "phone"}, {"approve": True}):
        status = remote.client(home, held, VERBS["control"], None, values, environ={})  # type: ignore[arg-type]
        assert (status == 0) == (values in ({}, making)), values
    assert again == [held, held]
    capsys.readouterr()


def test_adopted_again_opens_a_fleet_of_machines_alone_by_the_listed_machines_settings(monkeypatch, capsys) -> None:
    """Card L71 (review 687's H4, its second half): control at the computer of a fleet with no host's folder, whose
    record names its controller and still hands pi over, opens the vault by the listed machines' settings, never
    refused as a fleet with no host yet, and goes on to the adopted machines' hand-over (stood in)."""
    monkeypatch.setattr(record, "FORMAT", record.CONTROLLED)
    where, named = paths.home(REPO), record.new_id()
    handing = record.HandingOver(named, ("pi",))
    held = record.FleetRecord(record.CONTROLLED, record.new_id(), record.KNOWN, named, handing)
    record.write(where, held)
    key = vaultkey.make_key(paths.key_file(where))
    sealed.create(where, key)
    met: list[object] = []

    async def over(_ctx, home, controller, _environ, opened, *, say, pool=None):
        met.append((home, controller, opened().reveal(), pool))
        return control.EXITS["done"], "handed"

    monkeypatch.setattr(control, "adopted_over", over)
    monkeypatch.setattr(client_state, "switch", lambda *_: None)
    status = control.adopted_again(None, where, held, dict(os.environ))
    out = capsys.readouterr()
    assert (status, out.out, out.err) == (control.EXITS["done"], "handed\n", ""), out
    assert met == [(where, named, key.reveal(), None)]


def _rendered(name: str, day: datetime.date, fleet_id: str) -> bytes:
    from claude_vm.guest import marker

    return marker.render(name, day, fleet_id)


BUSY = {"ok": False, "busy": True, "said": "A request is under way: nothing is installed."}
# The last step's own login, which a run again asks alone.
SIGNED_IN = ("Administrator:", "Password:")


def _signed(asked: list[str]) -> bool:
    """Whether asked is the last step's login alone."""
    pairs = zip(asked, SIGNED_IN, strict=False)
    return len(asked) == len(SIGNED_IN) and all(text.endswith(label) for text, label in pairs)


DENIED = {"raw": {"out": None, "err": "aw-bootstrap@x: Permission denied (publickey).\n", "status": 255}}
HALVES = [control.KEY, f"{control.KEY}.pub"]


def _halves(kept: Path) -> list[str]:
    return sorted(each.name for each in kept.parent.glob(f"{control.KEY}*"))


def test_a_run_again_after_the_last_step_was_sent_goes_to_it_alone_and_takes_the_key_refused_as_removed(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """The name step's request, then the last step (cards L18i, L18j) over the tailnet with the controller's name and
    the control VM's address, the fleet's record handing the fleet over before it is sent and naming the controller
    once it answers, this computer's bootstrap key then removed; a run again once it was sent asks nothing and sends it
    alone, at the name controller.json keeps, a refusal of the bootstrap key there taken as the key removed by an
    earlier run, the controller named and the key removed (review 602's P8); sudo's want of a password there taken as
    the rule removed by an earlier run that stopped before the key (review 721's L1, card L83)."""
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.65/24", "gateway": "192.0.2.1", "name": "control-last"}
    status, _ = _control(host, pki, tmp_path / "first", monkeypatch, login, engine_guard, **given)
    first = capsys.readouterr().out
    [sent] = _calls(tmp_path / "first" / "ssh", "hand")
    [name] = _calls(tmp_path / "first" / "ssh", "name")
    [kept] = (tmp_path / "first" / "state").rglob(control.RECORD)
    named = json.loads((kept.parent / client_state.FILE).read_text())["controller"]
    record_sent = _before_the_last_step(tmp_path / "first", tmp_path / "sent")
    handing = _fleet(tmp_path / "sent")
    steps = {"hand": [DENIED]}
    spoken = _reports(monkeypatch)
    sent_again = _control(host, pki, tmp_path / "sent", monkeypatch, {}, engine_guard, steps=steps, **given)
    out_sent, err_sent = capsys.readouterr()
    # test: card L86, a run again at a fleet with a host signs in there, said; with none it is never said
    assert [each for each in spoken if each.startswith("Signing in as the host's administrator")], spoken
    record_ruled = _before_the_last_step(tmp_path / "first", tmp_path / "ruled")
    sudo = {"hand": [{"raw": {"out": None, "err": "sudo: a password is required\n", "status": 1}}]}
    ruled = _control(host, pki, tmp_path / "ruled", monkeypatch, {}, engine_guard, steps=sudo, **given)
    out_ruled, err_ruled = capsys.readouterr()
    assert status == 0 and HANDED_OVER["said"] in first and _fleet(tmp_path / "first") == (named, None)
    assert f"{HANDED_OVER['said']} {control.FORGOTTEN}" in first and _halves(kept) == []
    assert json.loads(kept.read_text())[control.TAILNET] == {"node": JOINED["node"], "name": JOINED["name"]}
    assert json.loads(name["stdin"]) == {"name": JOINED["name"], "agents": control.BRIDGE, "address": "192.0.2.65"}
    assert json.loads(sent["stdin"]) == {"name": JOINED["name"], "address": "192.0.2.65"}
    assert f"{names.BOOTSTRAP}@{TAILNET_IP}" in sent["argv"]
    assert sent_again[0] == 0 and _signed(sent_again[1]), err_sent
    [again] = [json.loads(each) for each in (tmp_path / "sent" / "ssh" / "calls.jsonl").read_text().splitlines()]
    assert again["step"] == "hand" and f"{names.BOOTSTRAP}@{JOINED['name']}" in again["argv"]
    assert control.KEY_GONE in out_sent and _own(out_sent).startswith("The control VM control-last (VMID ")
    assert "by an earlier run of control" in out_sent and _halves(record_sent) == []
    assert handing == (record.NONE, named) and _fleet(tmp_path / "sent") == (named, None)
    assert ruled[0] == 0 and control.RULE_GONE in out_ruled and "by an earlier run of control" in out_ruled, err_ruled
    assert _fleet(tmp_path / "ruled") == (named, None) and _halves(record_ruled) == []


def test_a_refused_last_step_keeps_the_hand_over_under_way_and_a_run_again_refused_alike_is_no_key_gone(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """The last step refused (review 601's H1, P5; review 602's P9): a first run's ssh refusing the bootstrap key
    failed, no KEY_GONE (review 605's M2), the fleet's record handing the fleet over from before it and naming no
    controller, the pool's mark none, both halves of the key kept; a run again refused alike the same; a run again it
    answers hands over by this run's own words, names the controller in the mark and the record, removes the key."""
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.66/24", "gateway": "192.0.2.1", "name": "control-busy"}
    steps = {"hand": [DENIED]}
    refused = _control(host, pki, tmp_path / "first", monkeypatch, login, engine_guard, steps=steps, **given)
    out_first, err_first = capsys.readouterr()
    unnamed = mark.parse(_comment(host[0]))
    [kept] = (tmp_path / "first" / "state").rglob(control.RECORD)
    named = json.loads((kept.parent / client_state.FILE).read_text())["controller"]
    first = (_fleet(tmp_path / "first"), _halves(kept))
    record_busy = _copied(tmp_path / "first", tmp_path / "busy")
    busy = _control(host, pki, tmp_path / "busy", monkeypatch, {}, engine_guard, steps={"hand": [BUSY]}, **given)
    out_busy, err_busy = capsys.readouterr()
    record_done = _copied(tmp_path / "first", tmp_path / "done")
    done = _control(host, pki, tmp_path / "done", monkeypatch, {}, engine_guard, **given)
    out_done = capsys.readouterr().out
    failed = control.HANDOVER_REFUSED.format(said=BUSY["said"])
    assert refused[0] == control.EXITS["failed"] and control.DENIED in err_first and control.KEY_GONE not in out_first
    assert first == ((record.NONE, named), HALVES) and unnamed is not None and unnamed.controller == mark.NONE
    assert busy[0] == control.EXITS["failed"] and _signed(busy[1]) and err_busy.strip() == failed
    assert control.KEY_GONE not in out_busy
    assert (_fleet(tmp_path / "busy"), _halves(record_busy)) == first
    assert [each["step"] for each in map(json.loads, (tmp_path / "busy" / "ssh" / "calls.jsonl").open())] == ["hand"]
    assert done[0] == 0 and _signed(done[1]) and _own(out_done).startswith("The control VM control-busy (VMID ")
    assert [(" – template " in each, "not run" in each) for each in (out_busy, out_done)] == [(True, False)] * 2
    assert mark.parse(_comment(host[0])) == mark.Mark(unnamed.fleet, named)
    assert "by this run of control" in out_done and f"{HANDED_OVER['said']} {control.FORGOTTEN}" in out_done
    assert _fleet(tmp_path / "done") == (named, None) and _halves(record_done) == []


def _person(at: Path) -> list[str]:
    return sorted(each.name for each in (at / "person").iterdir())


def _cloning(monkeypatch, at: Path) -> list[list[str]]:
    """What the person's home folder at/person holds at each clone of the control VM, as the clone is sent."""
    seen: list[list[str]] = []
    cloned = outside.clone

    def clone(admin, node, source, newid, name, mark):
        seen.append(_person(at))
        return cloned(admin, node, source, newid, name, mark)

    monkeypatch.setattr(outside, "clone", clone)
    return seen


def test_every_hand_over_is_exported_before_anything_changes_and_a_run_again_never_writes_it_twice(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Card L19a: the yes names the export, its passphrase is asked twice after it, and the export is in the home folder
    before the bootstrap key and the clone, read back by the base's reader as the fleet was; a run again before the
    last step names it and writes none, and one with the hand-over under way asks nothing of it and names it."""
    given = {"address": "192.0.2.67/24", "gateway": "192.0.2.1", "name": "control-export"}
    first = tmp_path / "first"
    seen = _cloning(monkeypatch, first)
    keyed: list[bool] = []
    monkeypatch.setattr(control, "bootstrap_key", _keyed(keyed, first))
    refused = _control(
        host, pki, first, monkeypatch, YES, engine_guard, steps={"hand": [DENIED]}, sealing=True, **given
    )
    capsys.readouterr()
    [name] = _person(first)
    written = first / "person" / name
    kept = _unhanded(first, tmp_path / "unhanded")
    _copied(first, tmp_path / "again")
    again = _control(host, pki, tmp_path / "again", monkeypatch, {}, engine_guard, **given)
    out_again = capsys.readouterr().out
    unhanded = _control(host, pki, tmp_path / "unhanded", monkeypatch, YES, engine_guard, **given)
    out_unhanded = capsys.readouterr().out
    assert refused[0] == control.EXITS["failed"] and seen[0] == [name] and keyed[0]
    assert re.fullmatch(rf"{names.EXPORT}-\w{{8}}-\w+\.age", name)
    [question] = [each for each in refused[1] if each.endswith("Make it? (yes/no)")]
    assert control.EXPORTING.format(target=written) in question
    at = refused[1].index(question)
    assert refused[1][at + 1 : at + 3] == [control.EXPORT_ASK, control.EXPORT_AGAIN]
    members = export.read(written.read_bytes(), [], lambda: Secret(SEALED_WITH))
    carried, found = json.loads(members[record.FILE]), record.read(_home(first))
    assert found is not None and carried["fleet"] == found.fleet
    assert (carried["controller"], carried.get("handing_over")) == (record.NONE, None)
    assert json.loads(kept.read_text())["export"] == str(written)
    own = pyrage.x25519.Identity.from_str(members[export.KEY].decode("ascii").strip())
    assert json.loads(pyrage.decrypt(members[sealed.FILE], [own]))["secrets"] == {"token@pve": HOST_UUID}
    # With the hand-over under way (L19's machines listed from here), a run again writes none, asks nothing of it and
    # says where it is (review 607's L6).
    kept_said = control.EXPORT_KEPT.format(target=written)
    assert again[0] == 0 and _signed(again[1]) and _person(first) == [name] and kept_said in out_again
    assert " ".join(kept_said.split()) in _next_steps(out_again), out_again
    assert unhanded[0] == 0 and _person(first) == [name] and kept_said in out_unhanded
    assert not any(each.endswith((control.EXPORT_ASK, control.EXPORT_AGAIN)) for each in unhanded[1])


def test_a_moved_export_is_written_again_and_export_names_the_place_where_the_home_folder_is_a_work_tree(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Card L19a, review 607's L2 and the builder's finding 1: with the home folder a git work tree, --export writes
    the export where it says, and bootstrap.json keeps that place; once moved away, a run again before the last step
    asks its passphrase again and writes a new one where its --export says."""
    given = {"address": "192.0.2.69/24", "gateway": "192.0.2.1", "name": "control-moved"}
    first, place = tmp_path / "first", tmp_path / "kept" / "fleet.age"
    (first / "person").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(first / "person")], check=True)
    place.parent.mkdir()
    steps = {"hand": [DENIED]}
    made = _control(host, pki, first, monkeypatch, YES, engine_guard, steps=steps, export=str(place), **given)
    capsys.readouterr()
    kept = _unhanded(first, tmp_path / "unhanded")
    assert made[0] == control.EXITS["failed"] and place.exists()
    assert json.loads(kept.read_text())["export"] == str(place)
    place.rename(tmp_path / "kept" / "moved.age")
    again = tmp_path / "kept" / "again.age"
    rerun = _control(
        host, pki, tmp_path / "unhanded", monkeypatch, YES, engine_guard, export=str(again), sealing=True, **given
    )
    out = capsys.readouterr().out
    assert rerun[0] == 0 and control.EXPORTED.format(target=again) in out
    # test: review 646, the line the export ends with names the host whose hop has no key carried
    assert export.UNKEYED.format(host="pve") in " ".join(out.split())
    left = _next_steps(out)
    assert " ".join(control.EXPORTED.format(target=again).split()) in left, out
    assert export.UNKEYED.format(host="pve") in left, out
    assert [each for each in rerun[1] if each.endswith((control.EXPORT_ASK, control.EXPORT_AGAIN))] == [
        control.EXPORT_ASK,
        control.EXPORT_AGAIN,
    ]
    assert sorted(each.name for each in place.parent.iterdir()) == ["again.age", "moved.age"]
    assert export.read(again.read_bytes(), [], lambda: Secret(SEALED_WITH))[export.MANIFEST]


# The second host at the first run and at the run again before the last step: added, or gone.
BEFORE_THE_LAST = {"added": (False, True), "gone": (True, False)}


@pytest.mark.parametrize("case", BEFORE_THE_LAST)
def test_hosts_changed_before_the_hand_over_write_the_export_again_and_are_kept_anew(
    host, two, pki, tmp_path: Path, monkeypatch, engine_guard, capsys, case
) -> None:
    """Review 618's M3, M1 and L1: a run again before the last step whose fleet's hosts are not those the first run's
    plan named says the export kept is of other hosts, asks its passphrase again and writes it again, names a host gone
    in the plan as left behind (LEFT_BEHIND), and keeps the hosts anew in the bootstrap's record with the export's
    place."""
    at_first, at_again = BEFORE_THE_LAST[case]
    given = {"address": "192.0.2.95/24", "gateway": "192.0.2.1", "name": f"control-{case}"}
    first, again = tmp_path / "first", tmp_path / "again"
    refused = {"steps": {"hand": [DENIED]}, "two": two if at_first else None}
    made = _control(host, pki, first, monkeypatch, YES, engine_guard, **refused, **given)
    capsys.readouterr()
    [name] = _person(first)
    kept = _unhanded(first, again)
    rerun = _control(host, pki, again, monkeypatch, YES, engine_guard, two=two if at_again else None, **given)
    out = capsys.readouterr().out
    [written] = _person(again)
    [question] = [each for each in rerun[1] if each.endswith("Make it? (yes/no)")]
    how = control.HOST_ADDED if at_again else control.HOST_GONE
    stale = control.EXPORT_STALE.format(earlier=first / "person" / name, changed=f"{TWO} {how}")
    said = json.loads(kept.read_text())
    assert made[0] == control.EXITS["failed"] and rerun[0] == 0, out
    assert f"{stale} {control.EXPORTING.format(target=again / 'person' / written)}" in question
    assert (f"  {control.LEFT_BEHIND.format(hosts=TWO)}" in question.splitlines()) is at_first
    assert [each for each in rerun[1] if each.endswith((control.EXPORT_ASK, control.EXPORT_AGAIN))] == [
        control.EXPORT_ASK,
        control.EXPORT_AGAIN,
    ]
    assert said["export"] == str(again / "person" / written)
    assert [each["name"] for each in said["hosts"]] == ["pve", *([TWO] if at_again else [])]


@pytest.mark.parametrize("road", ["differ", "work tree", "unwritten"])
def test_an_export_refused_stops_before_anything_changes_and_writes_nothing(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys, road: str
) -> None:
    """Card L19a: two passphrases that differ, a home folder in a git work tree (before the yes, naming --export) and a
    write the export refuses (a stray folder among the hosts', which only the write reads: review 607's M2), each
    refused with nothing in the home folder, no bootstrap key, no record and no clone."""
    login = dict(YES)
    given = {"address": "192.0.2.68/24", "gateway": "192.0.2.1", "name": "control-unexported"}
    if road == "differ":
        login["export's passphrase again:"] = Secret("another passphrase")
    (tmp_path / "person").mkdir(parents=True)
    if road == "work tree":
        subprocess.run(["git", "init", "-q", str(tmp_path / "person")], check=True)
    if road == "unwritten":
        (tmp_path / "fleet" / "hosts" / "Not-A-Host").mkdir(parents=True)
    seen = _cloning(monkeypatch, tmp_path)
    status, asked = _control(host, pki, tmp_path, monkeypatch, login, engine_guard, **given)
    err = capsys.readouterr().err.strip()
    folder = tmp_path / "state" / "controller"
    left = [".git"] if road == "work tree" else []
    assert status == control.EXITS["refused"] and seen == [] and _person(tmp_path) == left
    assert not (folder / control.KEY).exists() and not (folder / control.RECORD).exists()
    if road == "differ":
        assert err == control.EXPORT_UNMATCHED and asked[-1].endswith(control.EXPORT_AGAIN)
    elif road == "work tree":
        assert "git work tree" in err and err.endswith(control.UNEXPORTED.format(why="").removeprefix("error: "))
        assert not any(each.endswith("(yes/no)") for each in asked)
    else:
        why = err.removeprefix("error: ").removesuffix(control.EXPORT_REFUSED.format(why="").removeprefix("error: "))
        assert err == control.EXPORT_REFUSED.format(why=why) and "Not-A-Host" in why


def test_a_run_again_whose_bootstrap_key_is_gone_or_another_or_whose_hand_over_is_another_s_is_refused_before_its_ssh(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Review 601's M1 (P2): with the hand-over under way, a `bootstrap_key` missing, or not the key its `.pub` names,
    refused UNHELD before any ssh, the hand-over kept and no controller named, though the step would answer with ssh's
    refusal of a key; a hand-over to another controller than controller.json's refused ELSEWHERE alike."""
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.67/24", "gateway": "192.0.2.1", "name": "control-unheld"}
    _control(host, pki, tmp_path / "first", monkeypatch, login, engine_guard, steps={"hand": [BUSY]}, **given)
    other, another = tmp_path / "other", record.new_id()
    other.mkdir()
    control.bootstrap_key(other)
    found = []
    for case in ("missing", "another", "elsewhere"):
        kept = _copied(tmp_path / "first", tmp_path / case)
        named = json.loads((kept.parent / client_state.FILE).read_text())["controller"]
        refusal = control.UNHELD.format(key=kept.parent / control.KEY)
        if case == "missing":
            (kept.parent / control.KEY).unlink()
        elif case == "another":
            shutil.copyfile(other / f"{control.KEY}.pub", kept.parent / f"{control.KEY}.pub")
        else:
            held = record.read(_home(tmp_path / case))
            assert held is not None and held.handing_over is not None
            over = record.HandingOver(another, ())
            record.write(_home(tmp_path / case), dataclasses.replace(held, handing_over=over))
            file, folder = record.path(_home(tmp_path / case)), kept.parent / client_state.FILE
            refusal = control.ELSEWHERE.format(file=file, handing=another, folder=folder, kept=named)
        capsys.readouterr()
        status = _control(host, pki, tmp_path / case, monkeypatch, {}, engine_guard, steps={"hand": [DENIED]}, **given)
        said = capsys.readouterr().err.strip() == refusal
        found.append((status, said, _fleet(tmp_path / case)[0], _calls(tmp_path / case / "ssh", "hand")))
    unsent = ((control.EXITS["failed"], []), True, record.NONE, [])
    assert found == [unsent, unsent, unsent]


def test_the_record_unwritten_keeps_the_key_and_an_answered_refusal_in_ssh_s_words_is_no_key_gone(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Review 602's H1 (P6) and L3 (P10): the fleet's record failing to be written as naming the controller fails the
    run with the hand-over under way and both halves of the key kept; a run again whose last step the controller
    answers refused, its words holding ssh's refusal of a key, or whose ssh is lost with other words, keeps the
    hand-over and the key: only ssh's own refusal of the key, where no answer came, is KEY_GONE."""
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.69/24", "gateway": "192.0.2.1", "name": "control-unmarked"}
    marked = control._marked

    def unwritten(where: paths.Home, controller: str, handed: bool, *rest) -> None:
        if handed:
            raise OSError(28, "No space left on device", str(record.path(where)))
        marked(where, controller, handed, *rest)

    monkeypatch.setattr(control, "_marked", unwritten)
    status = _control(host, pki, tmp_path / "first", monkeypatch, login, engine_guard, **given)[0]
    monkeypatch.setattr(control, "_marked", marked)
    capsys.readouterr()
    [kept] = (tmp_path / "first" / "state").rglob(control.RECORD)
    first = (_fleet(tmp_path / "first"), _halves(kept))
    record_answered = _copied(tmp_path / "first", tmp_path / "answered")
    words = {"ok": False, "said": "aw-bootstrap@x: Permission denied (publickey)."}
    again = _control(host, pki, tmp_path / "answered", monkeypatch, {}, engine_guard, steps={"hand": [words]}, **given)
    out, err = capsys.readouterr()
    record_lost = _copied(tmp_path / "first", tmp_path / "lost")
    lost = {"raw": {"out": None, "err": "ssh: connect to host x port 22: Connection timed out\n", "status": 255}}
    unreached = _control(host, pki, tmp_path / "lost", monkeypatch, {}, engine_guard, steps={"hand": [lost]}, **given)
    out_lost = capsys.readouterr().out
    named = json.loads((kept.parent / client_state.FILE).read_text())["controller"]
    assert status == control.EXITS["failed"] and first == ((record.NONE, named), HALVES)
    assert again[0] == control.EXITS["failed"] and _signed(again[1]) and control.KEY_GONE not in out + err
    assert err.strip() == control.HANDOVER_REFUSED.format(said=words["said"])
    assert (_fleet(tmp_path / "answered"), _halves(record_answered)) == first
    assert unreached[0] == control.EXITS["failed"] and _signed(unreached[1]) and control.KEY_GONE not in out_lost
    assert (_fleet(tmp_path / "lost"), _halves(record_lost)) == first


def test_a_run_stopped_between_the_pool_s_mark_and_the_record_is_finished_and_another_controller_s_mark_refused(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Review 605's H1: the last step names the controller in the pool's mark before the record, so a run stopped
    between leaves the mark named and the record handing over, and a run again finishes it (KEY_GONE), the mark kept;
    a mark naming another controller is refused (MARK_REFUSED) before the last step is sent, the hand-over kept."""
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.71/24", "gateway": "192.0.2.1", "name": "control-marked"}
    marked = control._marked

    def stopped(where: paths.Home, controller: str, handed: bool, *rest) -> None:
        if handed:
            raise control.Refused("error: the run stopped")
        marked(where, controller, handed, *rest)

    monkeypatch.setattr(control, "_marked", stopped)
    status = _control(host, pki, tmp_path / "first", monkeypatch, login, engine_guard, **given)[0]
    monkeypatch.setattr(control, "_marked", marked)
    capsys.readouterr()
    [kept] = (tmp_path / "first" / "state").rglob(control.RECORD)
    named = json.loads((kept.parent / client_state.FILE).read_text())["controller"]
    found, another = record.read(_home(tmp_path / "first")), record.new_id()
    assert found is not None
    stopped_at = (_fleet(tmp_path / "first"), mark.parse(_comment(host[0])))
    finishing = mark.may_change(stopped_at[1], found) == mark.FINISHING.format(controller=named)
    _copied(tmp_path / "first", tmp_path / "another")
    _pve(host[0], "PUT", "pools", poolid=POOL, comment=mark.Mark(found.fleet, another).line)
    steps = {"hand": [DENIED]}
    refused = _control(host, pki, tmp_path / "another", monkeypatch, {}, engine_guard, steps=steps, **given)
    err = capsys.readouterr().err.strip()
    _pve(host[0], "PUT", "pools", poolid=POOL, comment=mark.Mark(found.fleet, named).line)
    record_again = _copied(tmp_path / "first", tmp_path / "again")
    again = _control(host, pki, tmp_path / "again", monkeypatch, {}, engine_guard, steps=steps, **given)
    out = capsys.readouterr().out
    assert status == control.EXITS["failed"] and stopped_at == ((record.NONE, named), mark.Mark(found.fleet, named))
    assert finishing, "review 606's M1: the computer is told that control run again finishes the hand-over"
    why = f"this fleet has a control VM ({another}): change it there, or retire it"
    assert refused[0] == control.EXITS["failed"] and err == control.MARK_REFUSED.format(
        pool=POOL, host="pve", controller=named, why=why
    )
    assert _calls(tmp_path / "another" / "ssh", "hand") == [] and _fleet(tmp_path / "another") == (record.NONE, named)
    assert again[0] == 0 and control.KEY_GONE in out and _fleet(tmp_path / "again") == (named, None)
    assert _halves(record_again) == [] and mark.parse(_comment(host[0])) == mark.Mark(found.fleet, named)


def _logins(monkeypatch) -> tuple[list[access.Administrator], list[access.Administrator]]:
    """Each administrator's login signed_in gives, in turn, and each one closed."""
    logins: list[access.Administrator] = []
    closed: list[access.Administrator] = []
    signed, close = init_api.signed_in, access.Administrator.close

    async def signing(*args, **kwargs):
        login = await signed(*args, **kwargs)
        if login is not None:
            logins.append(login.admin)
        return login

    def closing(admin: access.Administrator) -> None:
        closed.append(admin)
        close(admin)

    monkeypatch.setattr(init_api, "signed_in", signing)
    monkeypatch.setattr(access.Administrator, "close", closing)
    return logins, closed


def _all_closed(logins: list[access.Administrator], closed: list[access.Administrator]) -> bool:
    return bool(logins) and all(any(each is admin for each in closed) for admin in logins)


def test_a_refused_mark_write_after_the_step_is_finished_by_a_run_again_and_each_login_closed(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Review 606's P4 (M2): the step answered and the pool's mark write refused, MARK_LOST, the record handing over,
    the mark none, both halves kept; a run again (KEY_GONE meeting a mark of none) names the mark and the record and
    removes the key; each administrator's login closed on both roads."""
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.83/24", "gateway": "192.0.2.1", "name": "control-lost"}
    real = outside.pool_marked

    def failing(admin, pool, named, write=True):
        if write:
            raise ProxmoxError("the pool's comment was not written")
        return real(admin, pool, named, write)

    monkeypatch.setattr(outside, "pool_marked", failing)
    logins, closed = _logins(monkeypatch)
    status = _control(host, pki, tmp_path / "first", monkeypatch, login, engine_guard, **given)[0]
    first_closed = (len(logins), _all_closed(logins, closed))
    monkeypatch.setattr(outside, "pool_marked", real)
    err = capsys.readouterr().err.strip()
    [kept] = (tmp_path / "first" / "state").rglob(control.RECORD)
    named = json.loads((kept.parent / client_state.FILE).read_text())["controller"]
    found = record.read(_home(tmp_path / "first"))
    assert found is not None
    lost = (status, _fleet(tmp_path / "first"), mark.parse(_comment(host[0])), _halves(kept))
    record_again = _copied(tmp_path / "first", tmp_path / "again")
    logins.clear()
    again = _control(host, pki, tmp_path / "again", monkeypatch, {}, engine_guard, steps={"hand": [DENIED]}, **given)
    out = capsys.readouterr().out
    finished = (again[0], _fleet(tmp_path / "again"), mark.parse(_comment(host[0])), _halves(record_again))
    assert lost == (control.EXITS["failed"], (record.NONE, named), mark.Mark(found.fleet, mark.NONE), HALVES)
    assert err == control.MARK_LOST.format(why="the pool's comment was not written") and first_closed == (1, True)
    assert finished == (0, (named, None), mark.Mark(found.fleet, named), []) and control.KEY_GONE in out
    assert len(logins) == 1 and _all_closed(logins, closed)


@pytest.mark.parametrize("case", ["refused", "left", "lacking"])
def test_the_last_step_s_login_refused_left_or_lacking_keeps_what_was_made_and_says_a_run_again_finishes(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys, case
) -> None:
    """Review 606's M2 and L1: the last step's own login, asked again as the run's ticket ran out (card L46v), refused
    by Proxmox (LOGIN_LOST, the control VM named) or left (UNMARKED), or the run's login lacking a privilege of
    CONTROL_CALLS there (LACKING_MARK): nothing sent, the record and the mark naming none, both halves kept, and every
    login closed."""
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.86/24", "gateway": "192.0.2.1", "name": f"control-{case}"}
    tried, checked = [], []
    logged, lacking = init_api._logged_in, control.lacking

    async def logged_in(*args):
        tried.append(1)
        if len(tried) == 2 and case == "refused":
            raise ProxmoxError("authentication failure (test)")
        return await logged(*args)

    def lacks(admin: access.Administrator, calls=None) -> list[str]:
        checked.append(1)
        return ["Pool.Allocate"] if len(checked) == 2 and case == "lacking" else lacking(admin, calls)

    monkeypatch.setattr(init_api, "_logged_in", logged_in)
    monkeypatch.setattr(control, "lacking", lacks)
    logins, closed = _logins(monkeypatch)
    if case != "lacking":
        _ran_out(monkeypatch, host[0])
    if case == "left":
        signing, count = init_api.signed_in, []

        async def leaving(*args, **kwargs):
            count.append(1)
            return None if len(count) == 2 else await signing(*args, **kwargs)

        monkeypatch.setattr(init_api, "signed_in", leaving)
    status = _control(host, pki, tmp_path / case, monkeypatch, login, engine_guard, **given)[0]
    err = capsys.readouterr().err.strip()
    [kept] = (tmp_path / case / "state").rglob(control.RECORD)
    fleet_id = record.read(_home(tmp_path / case))
    assert fleet_id is not None
    said = {
        "refused": control.LOGIN_LOST.format(host="pve", why="authentication failure (test)", name=given["name"]),
        "left": control.UNMARKED.format(host="pve"),
        "lacking": control.LACKING_MARK.format(
            who=ADMIN, privileges="Pool.Allocate", host="pve", calls=control.CALLS_HERE
        ),
    }[case]
    assert (status, err) == (control.EXITS["failed"], said)
    assert _fleet(tmp_path / case) == (record.NONE, None) and _halves(kept) == HALVES
    assert mark.parse(_comment(host[0])) == mark.Mark(fleet_id.fleet, mark.NONE)
    assert _calls(tmp_path / case / "ssh", "hand") == [] and _all_closed(logins, closed)
    assert len(checked) == (1 if case in ("refused", "left") else 2)
    if case == "refused":
        monkeypatch.setattr(init_api, "_logged_in", logged)
        _copied(tmp_path / case, tmp_path / "again")
        again, _ = _control(host, pki, tmp_path / "again", monkeypatch, login, engine_guard, **given)
        out = capsys.readouterr().out
        # test: review 649's L4, the first run imported this vault's export of these hosts, so none is written again
        assert again == 0 and control.IMPORTED_ALREADY in " ".join(out.split()), out


def test_a_kept_plan_a_run_again_contradicts_is_asked_and_dropped_only_where_nothing_of_it_is_made(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Card L46y (X19): a plan kept with a TPM and a run again with --no-tpm: asked with both said, a no refused naming
    --replan, the record kept; a yes drops it and makes the control VM with no TPM, at a VMID of its own; --replan,
    asking nothing, once the kept plan's control VM is given its store (card L54) refused (MADE_FROM), nothing
    changed."""
    given = {"address": "192.0.2.93/24", "gateway": "192.0.2.1", "name": "control-replanned", "no_tpm": True}
    kept_plan, records = _plan("control-replanned", address="192.0.2.93/24"), {}
    for case in ("no", "replan", "made"):
        folder = tmp_path / case / "state" / "controller"
        if case == "made":
            with _admin(host, pki) as admin:
                _made(admin, kept_plan, folder, _filed(folder, kept_plan, admin), fresh=True)
            control._storing(folder)
        else:
            assert control.prepared(folder, kept_plan) is None
            control._record(folder, kept_plan, 9093)
        records[case] = (folder / control.RECORD).read_text()
    answers = {"as this run gives it? (yes/no)": "no", **YES}
    refused, asked = _control(host, pki, tmp_path / "no", monkeypatch, answers, engine_guard, **given)
    err = capsys.readouterr().err.strip()
    assert refused == control.EXITS["refused"] and "and this run gives control-replanned" in asked[-1], asked
    assert "with a virtual TPM, and this run gives" in asked[-1] and asked[-1].endswith(
        "with no virtual TPM. Drop the kept plan (a control VM it made removed only once you confirm that too), and"
        " make the control VM as this run gives it? (yes/no)"
    )
    assert err.startswith("error: ") and err.endswith(" --name control-replanned --no-tpm --replan"), err
    assert "keeps control's plan for VMID 9093" in err
    status, asked = _control(host, pki, tmp_path / "replan", monkeypatch, YES, engine_guard, **given)
    kept = control.recorded(tmp_path / "replan" / "state" / "controller")
    assert status == 0 and kept is not None and (kept["tpm"], kept["vmid"] != 9093) == (False, True)
    assert (
        "tpmstate0" not in _config(host[0], kept["vmid"]) and len([each for each in asked if "Drop the" in each]) == 1
    )
    made, asked = _control(host, pki, tmp_path / "made", monkeypatch, YES, engine_guard, **given, replan=True)
    err = capsys.readouterr().err.strip()
    assert made == control.EXITS["refused"] and "the hand-over gave the control VM control-replanned" in err, err
    assert not [each for each in asked if "Drop the" in each]
    assert [(tmp_path / case / "state" / "controller" / control.RECORD).read_text() for case in ("no", "made")] == [
        records["no"],
        records["made"],
    ]


def test_a_kept_plan_whose_hand_over_began_is_never_dropped(tmp_path: Path) -> None:
    """Card L46y: a record keeping a store, a VM handed or a hand-over under way is refused (UNDROPPED) before
    Proxmox is read, in this process, the record kept."""
    plan = _plan("control-handed", address="192.0.2.95/24")
    for field in ("fleet_key", "handed", "handing"):
        folder = tmp_path / field
        assert control.prepared(folder, plan) is None
        control._record(folder, plan, 9095)
        kept = {**(control.recorded(folder) or {}), field: "given"}
        with pytest.raises(control.Refused) as refused:
            control.replanned(None, folder, kept, control._Waits())  # pyrefly: ignore[bad-argument-type]
        assert "the hand-over it began is under way" in str(refused.value) and (folder / control.RECORD).exists()


def test_a_record_let_go_is_kept_whole_till_the_run_s_record_replaces_it_carrying_its_marks(
    host, pki, tmp_path: Path
) -> None:
    """Review 664's H1 and M1 (probe P2): replanned deletes nothing, and the record a run's yes writes over a kept one
    carries its keyed_export mark and a rebuild's digest and old control VM, with a plan, VMID and mark of its own."""
    plan, folder = _plan("control-carried", address="192.0.2.96/24"), tmp_path / "controller"
    old = {"vmid": 9001, "mark": "0123abcd", "host": "pve"}
    assert control.prepared(folder, plan) is None
    control._record(folder, plan, 9096, rebuild="ab" * 32, old=old)
    marked = {**json.loads((folder / control.RECORD).read_text()), control.KEYED: True}
    (folder / control.RECORD).write_text(json.dumps(marked))
    kept = control.recorded(folder)
    assert kept is not None
    with _admin(host, pki) as admin:
        control.replanned(admin, folder, kept, control._Waits())
    assert control.recorded(folder) == kept
    now = control._record(folder, _plan("control-carried", tpm=False, address="192.0.2.96/24"), 9097)
    carried = (now[control.KEYED], now["rebuild"], now["old"], now["tpm"], now["vmid"])
    assert carried == (True, "ab" * 32, old, False, 9097)
    assert now["mark"] != kept["mark"] and control.recorded(folder) == now


REMOVE = "so that this run makes it as it gives it? (yes/no)"


def test_replan_after_the_clone_removes_the_control_vm_once_confirmed_and_makes_it_again(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Card L54: --replan over a TPM plan whose control VM is made, nothing of the fleet's on it: the removal's no (as
    no terminal answers it) refused (UNREMOVED), the VM and the record kept, as where its yes is followed by a no to the
    plan, which says the removal (REMOVES); a yes to both removes it (protection off, stopped, deleted) and makes the
    control VM again with no TPM, the record marked storing once its store step is sent."""
    given = {"address": "192.0.2.96/24", "gateway": "192.0.2.1", "name": "control-removed", "no_tpm": True}
    kept_plan, folder = _plan("control-removed", address="192.0.2.96/24"), tmp_path / "no" / "state" / "controller"
    with _admin(host, pki) as admin:
        vmid = _filed(folder, kept_plan, admin)
        _made(admin, kept_plan, folder, vmid, fresh=True)
    record, before = (folder / control.RECORD).read_text(), _config(host[0], vmid)
    listed = [entry for entry in _pve(host[0], "GET", "cluster/resources", type="vm")["data"] if entry["vmid"] == vmid]
    assert str(before["protection"]) == "1" and "tpmstate0" in before and listed[0]["status"] == "running"
    no = {REMOVE: "no", **YES}
    refused, asked = _control(host, pki, tmp_path / "no", monkeypatch, no, engine_guard, **given, replan=True)
    err = capsys.readouterr().err.strip()
    assert refused == control.EXITS["refused"] and asked[-1].endswith(REMOVE) and f"VMID {vmid}" in err
    assert "--replan removes it only once you confirm that at a terminal" in err, err
    assert (folder / control.RECORD).read_text() == record and _config(host[0], vmid)["digest"] == before["digest"]
    folder = _copied(tmp_path / "no", tmp_path / "later").parent
    later = {REMOVE: "yes", "Make it? (yes/no)": "no", **YES}
    left, asked = _control(host, pki, tmp_path / "later", monkeypatch, later, engine_guard, **given, replan=True)
    capsys.readouterr()
    removes = control.REMOVES.format(name="control-removed", vmid=vmid, host="pve")
    assert left == control.EXITS["refused"] and removes in asked[-1] and asked[-1].endswith("Make it? (yes/no)")
    assert (folder / control.RECORD).read_text() == record and _config(host[0], vmid)["digest"] == before["digest"]
    folder = _copied(tmp_path / "later", tmp_path / "yes").parent
    status, asked = _control(host, pki, tmp_path / "yes", monkeypatch, YES, engine_guard, **given, replan=True)
    kept, out = control.recorded(folder), capsys.readouterr().out
    assert status == 0 and kept is not None and len([each for each in asked if each.endswith(REMOVE)]) == 1, out
    assert (kept["tpm"], kept["mark"] != json.loads(record)["mark"], kept.get("storing")) == (False, True, True)
    named = [
        each["vmid"]
        for each in _pve(host[0], "GET", "cluster/resources", type="vm")["data"]
        if each.get("name") == "control-removed"
    ]
    assert named == [kept["vmid"]] and "tpmstate0" not in _config(host[0], kept["vmid"])
    files = [path.read_text(errors="replace") for path in (tmp_path / "yes").rglob("*") if path.is_file()]
    removing = control.REMOVING.format(name="control-removed", vmid=vmid, host="pve")
    log = next(text for text in files if removing in text)
    assert log.index("Writing the fleet's export to ") < log.index(removing), "the export first (review 675's L3)"


def test_a_guest_at_the_kept_vmid_is_removed_only_where_it_is_the_record_s_control_vm(
    host, pki, tmp_path, monkeypatch
) -> None:
    """Card L54, in this process: the record's control VM is offered for removal; renamed, listed on another node, a
    template or in a pool (review 675's M1, each as _judged says it: L5) before removed() or replanned() reads it,
    refused (UNPROVEN) and never touched; with no administrator of its host, UNPROVEN, read nowhere (review 675's H1);
    its store step sent (storing) refused (MADE_FROM) before any read, with an administrator or none; without the
    plan's mark, another's, never touched, nor the record (review 664's H1); a stop or a deletion sent at a stale read
    refused (Changed), nothing sent."""
    plan, folder = _plan("control-guarded", address="192.0.2.97/24"), tmp_path / "state" / "controller"
    found = control._found
    with _admin(host, pki) as admin:
        vmid = _filed(folder, plan, admin)
        _made(admin, plan, folder, vmid, fresh=True)
        kept, route = control.recorded(folder) or {}, f"nodes/{NODE}/qemu/{vmid}/config"
        assert control.replanned(admin, folder, kept, WAITS).name == "control-guarded"
        before = _config(host[0], vmid)
        _pve(host[0], "PUT", route, name="renamed-by-hand")
        unlike = {
            "renamed-by-hand, not named control-guarded as planned": ({}, {}),
            f"control-guarded on pve2, not on {NODE}": ({"node": "pve2"}, {}),
            "the template control-guarded, never the control VM": ({}, {"template": True}),
            f"control-guarded in the pool {POOL}, and the control VM is in none": ({"pool": POOL}, {}),
        }
        for what, (listed, configured) in unlike.items():

            def finding(*args, listed=listed, configured=configured):
                entry, config = found(*args)
                return dataclasses.replace(entry, **listed), dataclasses.replace(config, **configured)

            monkeypatch.setattr(control, "_found", finding)
            for call in (control.removed, control.replanned):
                with pytest.raises(control.Refused) as refused:
                    call(admin, folder, kept, WAITS)
                assert f"the guest there is {what}: control removes only" in str(refused.value)
            monkeypatch.setattr(control, "_found", found)
            _pve(host[0], "PUT", route, name="control-guarded")
        assert {**_config(host[0], vmid), "digest": ""} == {**before, "digest": ""}
        with pytest.raises(control.Refused) as refused:
            control.replanned(None, folder, kept, WAITS)
        assert "this run signs in to no administrator of its host pve" in str(refused.value)
        for admin_or_none in (admin, None):
            with pytest.raises(control.Refused) as refused:
                control.replanned(admin_or_none, folder, {**kept, "storing": True}, WAITS)
            assert "the hand-over gave the control VM control-guarded" in str(refused.value)
        for call in (outside.stop, outside.delete):
            with pytest.raises(client.Changed):
                call(admin, NODE, vmid, "0" * 40)
        _pve(host[0], "PUT", route, description="another's VM")
        before = _config(host[0], vmid)
        assert control.replanned(admin, folder, kept, WAITS) is None and control.recorded(folder) == kept
        assert _config(host[0], vmid) == before


def test_removed_reads_the_vm_s_own_status_and_says_what_it_did_where_a_later_read_refuses(
    host, pki, tmp_path, monkeypatch
) -> None:
    """Review 675's L3 and L4: a read after the protection's write that shows the VM renamed refuses saying what was
    done (HALF_REMOVED), the VM left there, its protection off and running; a listing behind that says it stopped while
    it runs does not keep the stop from being sent (admin.current), so the deletion finds it stopped."""
    plan, folder = _plan("control-halved", address="192.0.2.98/24"), tmp_path / "state" / "controller"
    configure, found = outside.configure, control._found
    with _admin(host, pki) as admin:
        vmid = _filed(folder, plan, admin)
        _made(admin, plan, folder, vmid, fresh=True)
        kept, route = control.recorded(folder) or {}, f"nodes/{NODE}/qemu/{vmid}/config"

        def renaming(*args, **kwargs):
            configure(*args, **kwargs)
            _pve(host[0], "PUT", route, name="renamed-meanwhile")

        monkeypatch.setattr(outside, "configure", renaming)
        with pytest.raises(control.Refused) as refused:
            control.removed(admin, folder, kept, WAITS)
        assert "after control turned its protection off the guest there is renamed-meanwhile" in str(refused.value)
        assert "what was done stays" in str(refused.value) and "nothing was changed" not in str(refused.value)
        config = _config(host[0], vmid)
        assert (str(config["protection"]), admin.current(NODE, vmid).status) == ("0", "running")
        monkeypatch.setattr(outside, "configure", configure)
        _pve(host[0], "PUT", route, name="control-halved")

        def behind(*args):
            entry, config = found(*args)
            return dataclasses.replace(entry, status="stopped"), config

        monkeypatch.setattr(control, "_found", behind)
        control.removed(admin, folder, kept, WAITS)
    assert vmid not in _guests(host[0])


def test_a_replan_of_a_plan_made_on_another_host_removes_its_control_vm_there_through_its_own_administrator(
    host, two, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Review 675's H1: a plan made on pve, run again with --replan and TWO current: its control VM is read through
    pve's administrator, signed in before kept_plan; that one lacking VM.Allocate, VM.PowerMgmt or VM.Config.Options,
    which the deletion, the stop and the protection's write ask there (CALLS_REMOVE, review 678's M1), refused before
    anything is asked of the removal, the VM and the record kept; a yes to the removal
    and a no to the plan, which says the removal, the same; a yes to both removes it on pve and makes the control VM on
    TWO."""
    given = {"address": "192.0.2.93/24", "gateway": "192.0.2.1", "name": "control-crossed", "two": two}
    plan, folder = _plan("control-crossed", address="192.0.2.93/24"), tmp_path / "lacking" / "state" / "controller"
    with _admin(host, pki) as admin:
        vmid = _filed(folder, plan, admin)
        _made(admin, plan, folder, vmid, fresh=True)
    record, before = (folder / control.RECORD).read_text(), _config(host[0], vmid)
    permissions, urls = access.Administrator.permissions, _signing(monkeypatch)
    again = {**given, "current_two": True, "replan": True}
    for privilege in ("VM.Allocate", "VM.PowerMgmt", "VM.Config.Options"):
        home = tmp_path / "lacking"
        if privilege != "VM.Allocate":
            home = _copied(home, tmp_path / privilege).parents[2]
        _held_back(monkeypatch, urls, host[0], privilege)
        status, asked = _control(host, pki, home, monkeypatch, YES, engine_guard, **again)
        lacked = {"who": ADMIN, "privileges": privilege, "host": "pve", "calls": control.CALLS_REMOVE}
        said = (status, capsys.readouterr().err.strip())
        assert said == (control.EXITS["refused"], control.LACKING.format(**lacked))
        assert not any(text.endswith(REMOVE) for text in asked)
        assert (home / "state" / "controller" / control.RECORD).read_text() == record
        assert _config(host[0], vmid)["digest"] == before["digest"]
        monkeypatch.setattr(access.Administrator, "permissions", permissions)
    folder = _copied(tmp_path / "lacking", tmp_path / "later").parent
    later = {REMOVE: "yes", "Make it? (yes/no)": "no", **YES}
    left, asked = _control(host, pki, tmp_path / "later", monkeypatch, later, engine_guard, **again)
    capsys.readouterr()
    removes = control.REMOVES.format(name="control-crossed", vmid=vmid, host="pve")
    assert left == control.EXITS["refused"] and removes in asked[-1] and asked[-1].endswith("Make it? (yes/no)")
    assert any("is on the host pve, made from the kept plan" in text for text in asked)
    assert (folder / control.RECORD).read_text() == record and _config(host[0], vmid)["digest"] == before["digest"]
    folder = _copied(tmp_path / "later", tmp_path / "yes").parent
    status, asked = _control(host, pki, tmp_path / "yes", monkeypatch, YES, engine_guard, **again)
    kept, err = control.recorded(folder), capsys.readouterr().err
    assert status == 0 and kept is not None and len([each for each in asked if each.endswith(REMOVE)]) == 1, err
    assert vmid not in _guests(host[0]) and kept["host"] == TWO and kept["vmid"] in _guests(two[0])


def test_a_replan_after_the_store_or_the_restore_step_was_sent_and_not_answered_removes_nothing(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Review 675's M1 (its probe P2): a run whose store step is sent and its answer lost leaves the record storing,
    as does a rebuild's restore step; --replan --no-tpm then refuses it (MADE_FROM), nothing asked of the removal, the
    VM the step was sent to kept."""
    given = {"address": "192.0.2.92/24", "gateway": "192.0.2.1", "name": "control-stored"}
    first = _control(host, pki, tmp_path / "first", monkeypatch, YES, engine_guard, steps={"store": [LOST]}, **given)
    capsys.readouterr()
    folder = tmp_path / "first" / "state" / "controller"
    kept = control.recorded(folder) or {}
    assert first[0] != 0 and kept.get("storing") is True and not kept.get("fleet_key")
    before, replan = _config(host[0], kept["vmid"]), {"replan": True, "no_tpm": True}
    _copied(tmp_path / "first", tmp_path / "again")
    status, asked = _control(host, pki, tmp_path / "again", monkeypatch, YES, engine_guard, **replan, **given)
    err = capsys.readouterr().err.strip()
    assert status == control.EXITS["refused"] and "the hand-over gave the control VM control-stored" in err, err
    assert not any(text.endswith(REMOVE) for text in asked) and _config(host[0], kept["vmid"]) == before
    lost, made, _ = _lost(host, pki, tmp_path / "rebuild", monkeypatch, engine_guard)
    capsys.readouterr()
    monkeypatch.setattr(rebuilt, "answering", lambda _client, _dir: False)
    rebuild = {"rebuild": str(made), **REBUILT_AT}
    home = tmp_path / "rebuild" / "again"
    status, _ = _control(host, pki, home, monkeypatch, LOGIN, engine_guard, steps={"restore": [LOST]}, **rebuild)
    capsys.readouterr()
    kept = control.recorded(lost) or {}
    assert status != 0 and kept.get("storing") is True and "old" in kept
    before, home = _config(host[0], kept["vmid"]), _copied(home, tmp_path / "rebuild" / "third").parents[2]
    status, asked = _control(host, pki, home, monkeypatch, LOGIN, engine_guard, **replan, **rebuild)
    err = capsys.readouterr().err.strip()
    assert status == control.EXITS["refused"] and "the hand-over gave the control VM" in err, err
    assert not any(text.endswith(REMOVE) for text in asked) and _config(host[0], kept["vmid"]) == before


def _ran_out(monkeypatch, base: str, out: bool = True) -> list[str]:
    """Card L46v: the run's ticket taken no more by the fake at the last step's renewal, unless out is false (its
    lifetime 0 for that call alone, as Proxmox's two hours past), so the last step asks again; each renewal's word."""
    renewed, said = control.renewed, []

    def renewing(login) -> str:
        _pve(base, "PUT", "fake/ticket-lifetime", seconds="0" if out else "7200")
        try:
            said.append(renewed(login))
        finally:
            _pve(base, "PUT", "fake/ticket-lifetime", seconds="7200")
        return said[-1]

    monkeypatch.setattr(control, "renewed", renewing)
    return said


@pytest.mark.parametrize("out", [False, True], ids=["renewed", "ran-out"])
def test_the_last_step_asks_the_administrator_again_only_where_the_ticket_ran_out_and_keeps_no_ticket(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys, out
) -> None:
    """Card L46v (X19): a run whose ticket its last step renews asks once; one whose ticket Proxmox no longer takes
    says why and asks the administrator again, then goes on; no ticket of the run's logins, the renewed one's among
    them (review 664's L3), reaches a file of the fleet's home, the run's record or its text log."""
    tickets, hold = [], access.Administrator.hold

    def holding(admin: access.Administrator, session: client.Session) -> None:
        tickets.append(session.ticket.reveal())
        hold(admin, session)

    monkeypatch.setattr(access.Administrator, "hold", holding)
    said = _ran_out(monkeypatch, host[0], out)
    given = {"address": "192.0.2.89/24", "gateway": "192.0.2.1", "name": "control-ran-out"}
    status, asked = _control(host, pki, tmp_path, monkeypatch, YES, engine_guard, **given)
    printed = capsys.readouterr().out
    files = [path.read_text(errors="replace") for path in tmp_path.rglob("*") if path.is_file()]
    assert status == 0 and said == [control.RUN_OUT if out else ""], printed
    signed = [text.split()[-1] for text in asked if text.endswith(SIGNED_IN)]
    assert signed == [*SIGNED_IN] * (2 if out else 1)
    assert any(control.EXPIRED.format(host="pve", why=control.RUN_OUT) in text for text in files) is out
    assert len(tickets) == 2 and not [ticket for ticket in tickets for text in [printed, *files] if ticket in text]


def test_a_renewal_that_fails_other_than_by_the_ticket_s_end_closes_the_login_it_took(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Review 664's L2: the last step's renewal refused by Proxmox other than by the ticket's end (a 5xx) ends the run
    (MARK_LOST), what was made kept, and every login of the run closed, the one it took to renew among them."""
    given = {"address": "192.0.2.97/24", "gateway": "192.0.2.1", "name": "control-unrenewed"}

    def failing(_login) -> str:
        raise ProxmoxError("the renewal failed (test)")

    monkeypatch.setattr(control, "renewed", failing)
    logins, closed = _logins(monkeypatch)
    status, _ = _control(host, pki, tmp_path, monkeypatch, YES, engine_guard, **given)
    err = capsys.readouterr().err.strip()
    assert (status, err) == (control.EXITS["failed"], control.MARK_LOST.format(why="the renewal failed (test)"))
    assert len(logins) == 1 and _all_closed(logins, closed)


def _marks(host, two) -> tuple[str, str]:
    """The controller each host's pool mark names, host's first."""
    return mark.parse(_comment(host[0])).controller, mark.parse(_comment(two[0])).controller


def _signing(monkeypatch) -> dict[int, str]:
    """The URL each administrator's login signed_in gives was signed in at, by the login's id (review 614's probes)."""
    urls: dict[int, str] = {}
    signed = init_api.signed_in

    async def signing(asking, url, *rest, **kwargs):
        login = await signed(asking, url, *rest, **kwargs)
        if login is not None:
            urls[id(login.admin)] = url
        return login

    monkeypatch.setattr(init_api, "signed_in", signing)
    return urls


def _held_back(monkeypatch, urls: dict[int, str], base: str, privilege: str) -> None:
    """Each administrator signed in at base holding every privilege on / but privilege."""
    real = access.Administrator.permissions

    def permissions(admin, path):
        got = real(admin, path)
        if urls.get(id(admin)) != base:
            return got
        return dataclasses.replace(got, privileges={k: v for k, v in got.privileges.items() if k != privilege})

    monkeypatch.setattr(access.Administrator, "permissions", permissions)


# The second host's VM whose cloud-init keys the hand-over writes through its own administrator (review 614's L2).
KEYED_ON_TWO = 9011


def _keying(monkeypatch, two) -> None:
    """machines._one as stood in already, then, for a VM of TWO's, the fleet key written as its cloud-init keys by
    outside.machine_keys, with the administrator the hand-over gave, on the fake two's VM KEYED_ON_TWO, held to its
    SMBIOS UUID: its notes first given a record of its own, so that ownership owns it."""
    config = _pve(two[0], "GET", f"nodes/{NODE}/qemu/{KEYED_ON_TWO}/config")["data"]
    uuid = config["smbios1"].split("uuid=")[1].split(",")[0]
    notes = pve_record.render("", {"kind": "vm", "uuid": uuid, "stage": "finished"})
    _pve(two[0], "PUT", f"nodes/{NODE}/qemu/{KEYED_ON_TWO}/config", description=notes)
    stood = machines._one

    async def one(ctx, on, route, admin, name, key, ids, reader=""):
        said = await stood(ctx, on, route, admin, name, key, ids, reader=reader)
        if on.name == TWO:
            member = ownership.Member.read(admin.config(NODE, KEYED_ON_TWO), twins=())
            outside.machine_keys(admin, ownership.owned(member), keylines.product_line(key, *ids))
        return said

    monkeypatch.setattr(machines, "_one", one)


def _sshkeys(base: str) -> str:
    return urllib.parse.unquote(str(_config(base, KEYED_ON_TWO).get("sshkeys", ""))).strip()


def test_a_fleet_of_two_hosts_is_handed_over_whole_each_host_s_tokens_its_own_and_both_marks_named(
    host, two, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Card L19b (review 606's M3, review 614's P2 and L2): both administrators signed in before the yes, the second
    held to ELSEWHERE_CALLS alone (VM.Clone not held there, passed); the plan naming the other host; each host's
    read-only token made by its own administrator, one held there already; the store given each host's own two
    tokens; each host's VMs handed over by its own administrator, the second's cloud-init keys written on the second
    fake; both marks then the record naming the controller; every login, two, kept for the last step (card L46v) and
    closed."""
    token = f"{FIELDS.token_user}!{outside.AUDIT}"
    with _admin(two, pki) as admin:
        if token not in {each.id for user in admin.users() for each in user.tokens}:
            admin.token_make(FIELDS.token_user, outside.AUDIT, "an earlier run's", True)
    urls = _signing(monkeypatch)
    _held_back(monkeypatch, urls, two[0], "VM.Clone")
    met = _handing(monkeypatch, host[0], tmp_path, {}, urls)
    _keying(monkeypatch, two)
    logins, closed = _logins(monkeypatch)
    made, audit = [], outside.audit_token

    def auditing(admin, user, fleet_id):
        secret = audit(admin, user, fleet_id)
        made.append((urls.get(id(admin)), secret.reveal()))
        return secret

    monkeypatch.setattr(outside, "audit_token", auditing)
    vault = {"pve": HOST_UUID, TWO: "fedcba98-7654-3210-fedc-ba9876543210"}
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.87/24", "gateway": "192.0.2.1", "name": "control-two"}
    sent = {"two": two, "vms": ("alpha",), "vms_two": ("beta",), "vault_tokens": vault}
    status, asked = _control(host, pki, tmp_path, monkeypatch, login, engine_guard, **sent, **given)
    out = capsys.readouterr().out
    named = json.loads((tmp_path / "state" / "controller" / client_state.FILE).read_text())["controller"]
    found = record.read(_home(tmp_path))
    assert status == 0 and found is not None and (found.controller, found.handing_over) == (named, None), out
    assert _marks(host, two) == (named, named)
    yes = asked.index(next(text for text in asked if text.startswith("control makes")))
    assert [text.split()[-1] for text in asked[:yes]] == ["Administrator:", "Password:"] * 2
    assert control.OTHER_HOSTS.format(hosts=TWO) in asked[yes] and "alpha, beta" in asked[yes]
    [request] = _store_requests(tmp_path / "ssh")
    by_url = dict(made)
    assert len(made) == 2 and request["secrets"] == {
        "token@pve": vault["pve"],
        "audit_token@pve": by_url[host[0]],
        f"token@{TWO}": vault[TWO],
        f"audit_token@{TWO}": by_url[two[0]],
    }
    for each in (host, two):
        with _admin(each, pki) as admin:
            [user] = [one for one in admin.users() if one.userid == FIELDS.token_user]
            assert [one.id for one in user.tokens] == [token]
    assert [(name, on, url) for name, *_, on, url in met] == [("alpha", "pve", host[0]), ("beta", TWO, two[0])]
    assert _sshkeys(two[0]) == f"{FLEET_KEY} agent-warehouse:fleet={found.fleet}:controller={named}"
    assert FLEET_KEY.split()[1] not in _sshkeys(host[0])
    assert len(logins) == 2 and _all_closed(logins, closed)


def test_a_run_stopped_in_the_first_host_s_hand_over_lists_every_host_again(
    host, two, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Review 614's P1 (review 611's H1 on every host): a stop after the first host's VM leaves the second's listed;
    a run again lists every host again, so a VM made on the second host meanwhile is handed over too, each of the
    second's by its own administrator, before either mark names the controller."""
    first, again = tmp_path / "first", tmp_path / "again"
    urls = _signing(monkeypatch)
    met = _handing(monkeypatch, host[0], first, {"after": "alpha"}, urls)
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.91/24", "gateway": "192.0.2.1", "name": "control-listed"}
    sent = {"two": two, "vms": ("alpha",), "vms_two": ("delta",)}
    status = _control(host, pki, first, monkeypatch, login, engine_guard, **sent, **given)[0]
    err = capsys.readouterr().err.strip()
    named = _fleet(first)[1]
    stopped = (status, [(name, on) for name, *_, on, _url in met], record.read(_home(first)).handing_over.machines)
    _copied(first, again)
    met = _handing(monkeypatch, host[0], again, {}, urls)
    sent["vms_two"] = ("delta", "echo")
    status = _control(host, pki, again, monkeypatch, {}, engine_guard, **sent, **given)[0]
    out = capsys.readouterr().out
    assert stopped == (control.EXITS["failed"], [("alpha", "pve")], ("delta",)) and machines.STOPPED in err, err
    assert status == 0 and _fleet(again) == (named, None) and _marks(host, two) == (named, named), out
    assert [(name, on, url, controller) for name, _, _, controller, *_, on, url in met] == [
        ("delta", TWO, two[0], mark.NONE),
        ("echo", TWO, two[0], mark.NONE),
    ]


def test_a_run_stopped_between_two_hosts_marks_is_finished_by_a_run_again(
    host, two, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Card L19b and review 614's P1b and M1: a stop after the first host's mark is named leaves the second's none and
    the record handing over: the first host refuses a change at this computer (FINISHING), the second still takes one;
    a run again (KEY_GONE) hands over a VM made on the second host meanwhile, by its administrator, takes the first
    mark as named, names the second's, then the record."""
    urls = _signing(monkeypatch)
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.88/24", "gateway": "192.0.2.1", "name": "control-stopped"}
    real, written = outside.pool_marked, []

    def stopping(admin, pool, named, write=True):
        written.append(write)
        if write and written.count(True) == 2:
            raise control.Refused("error: the run stopped")
        return real(admin, pool, named, write)

    monkeypatch.setattr(outside, "pool_marked", stopping)
    status = _control(host, pki, tmp_path / "first", monkeypatch, login, engine_guard, two=two, **given)[0]
    monkeypatch.setattr(outside, "pool_marked", real)
    err = capsys.readouterr().err.strip()
    named = _fleet(tmp_path / "first")[1]
    held = record.read(_home(tmp_path / "first"))
    stopped = (status, err, _fleet(tmp_path / "first"), _marks(host, two))
    changes = [mark.may_change(mark.parse(_comment(each[0])), held) for each in (host, two)]
    kept = _copied(tmp_path / "first", tmp_path / "again")
    met = _handing(monkeypatch, host[0], tmp_path / "again", {}, urls)
    sent = {"steps": {"hand": [DENIED]}, "two": two, "vms_two": ("echo",)}
    status, asked = _control(host, pki, tmp_path / "again", monkeypatch, {}, engine_guard, **sent, **given)
    out = capsys.readouterr().out
    assert stopped == (control.EXITS["failed"], "error: the run stopped", (record.NONE, named), (named, mark.NONE))
    assert changes == [mark.FINISHING.format(controller=named), None]
    assert status == 0 and control.KEY_GONE in out and _fleet(tmp_path / "again") == (named, None)
    assert _marks(host, two) == (named, named) and _halves(kept) == []
    assert [(name, on, url) for name, *_, on, url in met] == [("echo", TWO, two[0])]
    assert [text.split()[-1] for text in asked] == ["Administrator:", "Password:"] * 2


# The fleet's hosts at the run again, after a stop in the last step: the second host added, under its name at another
# Proxmox (its certificate's fingerprint another), or gone; each case's second host at the first run and at the run
# again, by the fingerprint its folder records.
PROXMOX_A, PROXMOX_B = ":".join(["A1"] * 32), ":".join(["B2"] * 32)
CHANGED = {"added": (None, PROXMOX_A), "changed": (PROXMOX_A, PROXMOX_B), "gone": (PROXMOX_A, None)}


@pytest.mark.parametrize("case", CHANGED)
def test_the_last_step_refuses_a_host_added_or_changed_and_leaves_one_gone_behind(
    host, two, pki, tmp_path: Path, monkeypatch, engine_guard, capsys, case
) -> None:
    """Review 614's H1, review 618's M1 and M2: the hosts the yes named are kept in the bootstrap's record, each with
    which Proxmox it is; a run again of the last step with a host added, or one under its name at another Proxmox, is
    refused HOSTS_CHANGED, naming it, before any login, VM or mark, and with the same hosts again it finishes; one with
    a host gone finishes without it, its mark as it was, saying so (LEFT_BEHIND)."""
    at_first, at_again = CHANGED[case]
    first, again, back = tmp_path / "first", tmp_path / "again", tmp_path / "back"
    _handing(monkeypatch, host[0], first, {"after": "alpha"})
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.94/24", "gateway": "192.0.2.1", "name": f"control-{case}"}

    def hosts(fingerprint: str | None) -> dict:
        fields = dataclasses.replace(FIELDS, fingerprint=fingerprint or "")
        return {"two": two if fingerprint else None, "fields_two": fields, "vms": ("alpha", "beta")}

    status = _control(host, pki, first, monkeypatch, login, engine_guard, **hosts(at_first), **given)[0]
    err = capsys.readouterr().err.strip()
    named = _fleet(first)[1]
    kept = control.recorded(first / "state" / "controller")
    assert status == control.EXITS["failed"] and machines.STOPPED in err, err
    assert kept["hosts"] == [{"name": "pve", "at": host[0]}, *([{"name": TWO, "at": at_first}] if at_first else [])]
    _copied(first, again)
    met = _handing(monkeypatch, host[0], again, {})
    status, asked = _control(host, pki, again, monkeypatch, {}, engine_guard, **hosts(at_again), **given)
    out, err = capsys.readouterr()
    if case == "gone":
        left = control.LEFT_BEHIND.format(hosts=TWO)
        assert status == 0 and left in out and [name for name, *_ in met] == ["beta"], out
        assert _fleet(again) == (named, None) and _marks(host, two) == (named, mark.NONE)
        return
    how = control.HOST_ADDED if case == "added" else control.HOST_MOVED
    names_kept = ", ".join(each["name"] for each in kept["hosts"])
    changed = control.HOSTS_CHANGED.format(kept=names_kept, changed=f"{TWO} {how}")
    assert (status, err.strip(), asked, met) == (control.EXITS["failed"], changed, [], [])
    assert _marks(host, two) == (mark.NONE, mark.NONE) and _fleet(again) == (record.NONE, named)
    assert _calls(again / "ssh", "hand") == []
    _copied(first, back)
    met = _handing(monkeypatch, host[0], back, {})
    status = _control(host, pki, back, monkeypatch, {}, engine_guard, **hosts(at_first), **given)[0]
    out = capsys.readouterr().out
    assert status == 0 and _fleet(back) == (named, None) and [name for name, *_ in met] == ["beta"], out
    assert _marks(host, two) == ((named, named) if at_first else (named, mark.NONE))


# The second host refusing at the last step: its mark naming another controller at the check, or its login refused.
LAST_REFUSALS = ("mark", "login")


@pytest.mark.parametrize("case", LAST_REFUSALS)
def test_one_host_refusing_at_the_last_step_leaves_every_mark_unnamed(
    host, two, pki, tmp_path: Path, monkeypatch, engine_guard, capsys, case
) -> None:
    """Card L19b: the second host refusing at the last step leaves both pools' marks naming none and the step unsent
    (MARK_REFUSED, LOGIN_LOST once its ticket ran out: card L46v, each naming that host), every login closed; the
    other controller's mark put there once the yes is given, as a mark there before it is refused before any question
    (UNLEARNT, review 628)."""
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.89/24", "gateway": "192.0.2.1", "name": f"control-{case}"}
    fleet_id, another = record.new_id(), record.new_id()
    record.write(_home(tmp_path), record.first(fleet_id))
    pools = {each["poolid"] for each in _pve(two[0], "GET", "pools")["data"]}
    _pve(two[0], "PUT" if POOL in pools else "POST", "pools", poolid=POOL, comment=mark.Mark(fleet_id, mark.NONE).line)
    cloned = outside.clone

    def clone(*args, **kwargs):
        if case == "mark":
            _pve(two[0], "PUT", "pools", poolid=POOL, comment=mark.Mark(fleet_id, another).line)
        return cloned(*args, **kwargs)

    monkeypatch.setattr(outside, "clone", clone)
    logged, tried = init_api._logged_in, []

    async def logged_in(url, *rest):
        tried.append(url)
        if case == "login" and tried.count(two[0]) == 2:
            raise ProxmoxError("authentication failure (test)")
        return await logged(url, *rest)

    monkeypatch.setattr(init_api, "_logged_in", logged_in)
    if case == "login":
        _ran_out(monkeypatch, two[0])
    logins, closed = _logins(monkeypatch)
    status, _ = _control(host, pki, tmp_path, monkeypatch, login, engine_guard, two=two, **given)
    err = capsys.readouterr().err.strip()
    folder = tmp_path / "state" / "controller"
    named = json.loads((folder / client_state.FILE).read_text())["controller"]
    why = f"this fleet has a control VM ({another}): change it there, or retire it"
    said = {
        "mark": control.MARK_REFUSED.format(pool=POOL, host=TWO, controller=named, why=why),
        "login": control.LOGIN_LOST.format(host=TWO, why="authentication failure (test)", name=given["name"]),
    }[case]
    assert (status, err) == (control.EXITS["failed"], said)
    assert _marks(host, two) == (mark.NONE, another if case == "mark" else mark.NONE)
    assert _calls(tmp_path / "ssh", "hand") == [] and _all_closed(logins, closed)
    assert _fleet(tmp_path) == (record.NONE, None)


# The second host refused before the yes: its administrator lacking a privilege of ELSEWHERE_CALLS, its login left,
# and its token named as the read-only one (AUDIT_TAKEN).
FIRST_REFUSALS = ("lacking", "left", "audit")


@pytest.mark.parametrize("case", FIRST_REFUSALS)
def test_another_host_refused_before_the_yes_makes_nothing(
    host, two, pki, tmp_path: Path, monkeypatch, engine_guard, capsys, case
) -> None:
    """Review 614's H2: the second host's administrator lacking Pool.Allocate, which ELSEWHERE_CALLS asks (LACKING,
    naming that host and those calls), its login left (LEFT), or its token's ID the read-only token's (AUDIT_TAKEN,
    nothing asked): nothing made, both marks as they were, every login closed."""
    urls = _signing(monkeypatch)
    _held_back(monkeypatch, urls, two[0], "Pool.Allocate")
    if case == "left":
        signing = init_api.signed_in

        async def leaving(asking, url, *rest, **kwargs):
            return None if url == two[0] else await signing(asking, url, *rest, **kwargs)

        monkeypatch.setattr(init_api, "signed_in", leaving)
    logins, closed = _logins(monkeypatch)
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.95/24", "gateway": "192.0.2.1", "name": f"control-{case}"}
    fields_two = dataclasses.replace(FIELDS, token_id=outside.AUDIT) if case == "audit" else FIELDS
    sent = {"two": two, "fields_two": fields_two}
    status, asked = _control(host, pki, tmp_path, monkeypatch, login, engine_guard, **sent, **given)
    err = capsys.readouterr().err.strip()
    said = {
        "lacking": control.LACKING.format(
            who=ADMIN, privileges="Pool.Allocate", host=TWO, calls=control.CALLS_ELSEWHERE
        ),
        "left": control.LEFT,
        "audit": control.AUDIT_TAKEN.format(host=TWO, token=f"{FIELDS.token_user}!{outside.AUDIT}"),
    }[case]
    prompts = {"lacking": 2, "left": 1, "audit": 0}[case]
    assert (status, err) == (control.EXITS["refused"], said)
    assert case == "audit" or _ended(tmp_path) == ("declined" if case == "left" else "failed", 1)
    assert not (tmp_path / "state" / "controller" / control.RECORD).exists()
    assert [text.split()[-1] for text in asked] == ["Administrator:", "Password:"] * prompts
    assert _marks(host, two) == (mark.NONE, mark.NONE)
    assert _all_closed(logins, closed) if case != "audit" else logins == []


def test_the_name_the_last_step_dials_again_is_a_full_tailnet_name_alone(tmp_path: Path) -> None:
    """client_name (card L18i, review 601's L1): controller.json's address where it is a full tailnet name, else
    UNHANDED; held_key holds a key bootstrap_key made and refuses an RSA pair that matches itself and a private half
    that is no key (review 602's L1)."""
    kept = tmp_path / control.state.FILE
    said = []
    for address in ("aw-control.tail0000.ts.net", "aw-control", None):
        kept.write_text(json.dumps({"address": address}))
        try:
            said.append(control.client_name(tmp_path))
        except control.Refused as refusal:
            said.append(str(refusal))
    control.bootstrap_key(tmp_path)
    control.held_key(tmp_path)
    rsa = rsa_keys.generate_private_key(65537, 1024)
    other = rsa.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption()
    )
    line = rsa.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
    refused = []
    for private, public in ((other, line + b" aw-bootstrap\n"), (b"no key\n", None)):
        (tmp_path / control.KEY).write_bytes(private)
        if public is not None:
            (tmp_path / f"{control.KEY}.pub").write_bytes(public)
        with pytest.raises(control.Refused) as unkeyed:
            control.held_key(tmp_path)
        refused.append(str(unkeyed.value))
    unhanded = control.UNHANDED.format(folder=kept)
    assert said == ["aw-control.tail0000.ts.net", unhanded, unhanded]
    assert refused == [control.UNHELD.format(key=tmp_path / control.KEY)] * 2 and "no ed25519 key" in refused[0]


def test_a_tailnet_answer_with_no_full_name_is_refused_before_the_name_step_and_what_was_made_stays(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Step 6 answering a bare name (MagicDNS off): UNNAMED said after step 7, and nothing more sent (card L18i)."""
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.68/24", "gateway": "192.0.2.1", "name": "control-unnamed"}
    steps = {"tailnet": [{**JOINED, "name": "aw-control"}]}
    status, _ = _control(host, pki, tmp_path, monkeypatch, login, engine_guard, steps=steps, **given)
    sent = [json.loads(each)["step"] for each in (tmp_path / "ssh" / "calls.jsonl").read_text().splitlines()]
    assert (status, capsys.readouterr().err.strip()) == (control.EXITS["failed"], control.UNNAMED)
    assert sent == ["stub", "store", "tailnet", "computer"]


def test_the_hand_over_sends_its_secrets_on_standard_input_alone_and_a_run_again_goes_on(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Steps 5 and 6 (card L18c) after step 4, each the hand-over as root over the bootstrap account's SSH: the
    passphrase asked hidden twice, the host's token and the status reads' token, made as the administrator, read-only,
    on standard input with it; the HTTPS yes, then the tailnet's key asked only where it is not joined, and no
    administrator after (card L46v: the run's login kept for its last step). A run again finds the token there and
    gives it a new secret, and asks no key once joined."""
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.64/24", "gateway": "192.0.2.1", "name": "control-handed"}
    status, asked = _control(
        host, pki, tmp_path / "first", monkeypatch, login, engine_guard, steps={"tailnet": [UNJOINED, JOINED]}, **given
    )
    out = capsys.readouterr().out
    assert status == 0 and f"{STORED['said']} {JOINED['said']}" in out
    after = asked[asked.index(next(text for text in asked if text.startswith("control makes"))) + 1 :]
    assert after[:6] == [
        control.EXPORT_ASK,
        control.EXPORT_AGAIN,
        control.PASSPHRASE,
        control.AGAIN,
        control.HTTPS_ASKED.format(name="control-handed"),
        control.TAILNET_KEY,
    ]
    assert after[6:] == []
    ssh = tmp_path / "first" / "ssh"
    [request] = _store_requests(ssh)
    audit = request["secrets"].pop("audit_token@pve")
    assert request == {"passphrase": STORE_PASSPHRASE, "machine": True, "secrets": {"token@pve": HOST_UUID}}
    assert len(audit) == 36 and audit != HOST_UUID
    tailnet = _calls(ssh, "tailnet")
    assert [json.loads(each["stdin"])["key"] for each in tailnet] == [None, TAILNET_KEY]
    assert [each["argv"][-1] for each in tailnet] == [shlex.join([*control.HANDOVER, "tailnet"])] * 2
    every = json.loads(json.dumps([each["argv"] for each in _calls(ssh, "store") + tailnet]))
    assert not [secret for secret in (STORE_PASSPHRASE, TAILNET_KEY, HOST_UUID, audit) if secret in repr(every)]
    with _admin(host, pki) as admin:
        [user] = [each for each in admin.users() if each.userid == FIELDS.token_user]
        token = f"{FIELDS.token_user}!{outside.AUDIT}"
        assert [(each.id, each.privsep) for each in user.tokens] == [(token, True)]
        assert [(each.path, each.role) for each in admin.acl() if each.subject == token] == [("/", outside.AUDITOR)]
    _unhanded(tmp_path / "first", tmp_path / "again")
    status, asked = _control(host, pki, tmp_path / "again", monkeypatch, login, engine_guard, **given)
    [again] = _store_requests(tmp_path / "again" / "ssh")
    assert status == 0 and control.TAILNET_KEY not in asked and again["secrets"]["audit_token@pve"] != audit
    capsys.readouterr()


def test_this_computer_is_enrolled_over_the_tailnet_from_its_own_node_and_its_client_folder_is_whole(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Step 7 (card L18f; review 553's M1, 582's item 5): after the tailnet, the hand-over's computer step over the
    bootstrap account's SSH to the control VM's tailnet address, its host key checked as pinned, given the address the
    connection came from and, on standard input, this computer's device and its key's public half; the client's folder
    whole before it: controller.json naming a new controller's ID at its tailnet name, the key, and the host key under
    that ID; dialled directly under a route through the host (review 588's M2). A run again keeps the ID, the device
    and the key, and a tailnet that does not answer is said as this computer's (588's L4)."""
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.68/24", "gateway": "192.0.2.1", "name": "control-enrolled"}
    hop = routes.Way(("-o", "ProxyCommand=ssh -W %h:%p pve.invalid"))

    async def way(*_args) -> routes.Way:
        return hop

    monkeypatch.setattr(routes, "way", way)
    monkeypatch.setattr(control, "device_name", lambda: "laptop")
    status, _ = _control(host, pki, tmp_path / "first", monkeypatch, login, engine_guard, **given)
    assert status == 0 and COMPUTED["said"] in capsys.readouterr().out
    folder = tmp_path / "first" / "state" / "controller"
    said = json.loads((folder / "controller.json").read_text())
    controller = said["controller"]
    assert said == {"format": 1, "controller": controller, "address": JOINED["name"], "device": "laptop"}
    held = client_state.read(folder, controller)
    filed = (folder / "known_hosts").read_text().splitlines()
    assert [each.split(" ", 1)[0] for each in filed] == ["192.0.2.68", controller]
    assert filed[0].split(" ", 1)[1] == filed[1].split(" ", 1)[1]
    private = serialization.load_ssh_private_key(held.key.read_bytes(), None)
    public = private.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
    [call] = _calls(tmp_path / "first" / "ssh", "computer")
    assert json.loads(call["stdin"]) == {"device": "laptop", "key": public.decode()}
    options = dict(each.split("=", 1) for each in call["argv"][4:-4:2])
    assert (options["HostKeyAlias"], call["argv"][-2]) == ("192.0.2.68", f"{names.BOOTSTRAP}@{TAILNET_IP}")
    assert call["argv"][:2] == ["-F", "none"] and options["UserKnownHostsFile"] == f'"{folder / "known_hosts"}"'
    assert call["argv"][-1] == f"{shlex.join([*control.HANDOVER, 'computer'])} {handover.PEER}"
    [stored] = _calls(tmp_path / "first" / "ssh", "store")
    assert hop.words[1] in stored["argv"] and hop.words[1] not in call["argv"]
    _unhanded(tmp_path / "first", tmp_path / "again")
    monkeypatch.setattr(control, "device_name", lambda: "another")
    steps = {"computer": [None]}
    status, _ = _control(host, pki, tmp_path / "again", monkeypatch, login, engine_guard, steps=steps, **given)
    [again] = _calls(tmp_path / "again" / "ssh", "computer")
    kept = json.loads((tmp_path / "again" / "state" / "controller" / "controller.json").read_text())
    assert (
        status == control.EXITS["failed"] and json.loads(again["stdin"]) == json.loads(call["stdin"]) and kept == said
    )
    head, tail = control.UNTAILED.replace("{at}", TAILNET_IP).split("{why}")
    err = capsys.readouterr().err.strip()
    assert err.startswith(head) and err.endswith(tail)


def _sent(folder: Path, step: str) -> list[dict]:
    return [json.loads(each["stdin"]) for each in _calls(folder, step)]


def _ended(tmp_path: Path) -> tuple[str, int]:
    """The outcome and the exit status the last run in _control's home at tmp_path recorded."""
    home = paths.Home(tmp_path, tmp_path / "state", tmp_path / "key", "variable")
    record = jobs.listed(paths.jobs_dir(home))[0].read()
    return record["outcome"], record["exit"]


def _next_steps(out: str) -> str:
    """NEXT STEPS' block of what control printed on standard output, up to its own words after it, made one line."""
    return " ".join(out[out.index("NEXT STEPS") : out.index("The control", out.index("NEXT STEPS"))].split())


def _own(out: str) -> str:
    """What control says on standard output once its run's view has ended: after the summary, whose last line is its
    log's (runs/view.py), and after NEXT STEPS' block where there is one."""
    rest = out[out.rindex("\nlog ") + 1 :].partition("\n")[2]
    block, _, after = rest.partition("\n\n")
    return after if "NEXT STEPS" in block else rest


def _reports(monkeypatch) -> list[str]:
    """The texts the runs from here on report, as the view shows them at the terminal."""
    said: list[str] = []
    saying = report.say

    def say(run, machine, matter, text, line, **more) -> None:
        said.append(text)
        saying(run, machine, matter, text, line, **more)

    monkeypatch.setattr(report, "say", say)
    return said


class _Terminal(io.TextIOWrapper):
    """Standard output at a pseudo-terminal of the test's own: what is written kept, its size the terminal's."""

    def __init__(self, fd: int) -> None:
        super().__init__(io.BytesIO(), encoding="utf-8", write_through=True)
        self.fd = fd

    def fileno(self) -> int:
        return self.fd

    def isatty(self) -> bool:
        return True


FRAMES = re.compile(r"\x1b\[\?2026h.*?\x1b\[\?2026l", re.DOTALL)
ESCAPES = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07")


def _drawn(host, pki, tmp_path: Path, monkeypatch, answers: dict, guard, **more) -> tuple[int, str, str]:
    """control run as _control runs it, its standard output and error one pseudo-terminal's of the test's own: the
    status, all it wrote there outside its frames, made plain, and what its frames drew."""
    monkeypatch.setenv("TERM", "xterm-256color")
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 0, 0))
    terminal = _Terminal(slave)
    try:
        with monkeypatch.context() as at:
            at.setattr(sys, "stdout", terminal)
            at.setattr(sys, "stderr", terminal)
            status, _ = _control(host, pki, tmp_path, monkeypatch, answers, guard, **more)
    finally:
        os.close(master)
        os.close(slave)
    raw = terminal.buffer.getvalue().decode()
    return status, ESCAPES.sub("", FRAMES.sub("", raw)), ESCAPES.sub("", "".join(FRAMES.findall(raw)))


def test_every_report_reaches_the_terminal_in_its_order_through_the_run_s_view_the_second_approver_s_way_among_them(
    host, pki, tmp_path: Path, monkeypatch, engine_guard
) -> None:
    """Card L53 (review 659's M2 and P4, review 667's L3): at a terminal, control's view says each report above its
    region as it comes, in the order reported, SECOND among them before the second approver is waited for, where the
    log alone had them; its own words after the run's summary; its frame the template's stage."""
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.77/24", "gateway": "192.0.2.1", "name": "control-drawn"}
    monkeypatch.setattr(control, "device_name", lambda: "laptop")
    reported, sent = _reports(monkeypatch), []
    saying = report.say

    def say(run, machine, matter, text, line, **more) -> None:
        sent.extend([len(_sent(tmp_path / "ssh", "approvers"))] if text == control.SECOND else [])
        saying(run, machine, matter, text, line, **more)

    monkeypatch.setattr(report, "say", say)
    steps = {"approvers": [UNAPPROVED, APPROVED]}
    status, drawn, frames = _drawn(host, pki, tmp_path, monkeypatch, login, engine_guard, steps=steps, **given)
    text = " ".join(drawn.split())
    at = [text.find(" ".join(each.split())[:40]) for each in reported]
    assert status == 0 and sent == [1] and " ".join(control.SECOND.split()) in text, (sent, drawn)
    assert -1 not in at and at == sorted(at) and text.rindex(HANDED_OVER["said"]) > text.rindex(" log "), drawn
    assert " template" in frames, frames


def test_a_no_is_said_as_the_person_s_answer_and_a_run_that_ends_short_says_why_before_its_summary(
    host, pki, tmp_path: Path, monkeypatch, engine_guard
) -> None:
    """Card L53 (review 667's H1 and M1, review 672's M1): at a terminal, the login left or a no to the plan declines
    the run, its sentence above the summary's head and no failure drawn; a run that ends short says its sentence above
    that head too; and the template found usable is passed over, never a stage not run."""
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.78/24", "gateway": "192.0.2.1", "name": "control-ended"}
    monkeypatch.setattr(control, "device_name", lambda: "laptop")
    monkeypatch.setattr(control, "SECOND_WAITS", 1)
    runs = (
        ("login", login, None, control.LEFT),
        ("no", {"Make it? (yes/no)": "no", **login}, None, control.LEFT),
        ("short", login, {"approvers": [UNAPPROVED, UNAPPROVED]}, control.UNAPPROVED),
    )
    seen = []

    async def leaving(*_given, **_kwargs) -> None:
        return None

    for run, answers, steps, sentence in runs:
        with monkeypatch.context() as at:
            if run == "login":
                at.setattr(init_api, "signed_in", leaving)
            ran = _drawn(host, pki, tmp_path / run, monkeypatch, answers, engine_guard, steps=steps, **given)
        text, said = " ".join(ran[1].split()), " ".join(sentence.split())
        before = said in text and text.index(said) < text.index("agent-warehouse control · ")
        [log] = (tmp_path / run / "state" / "logs").glob("*-control.log")
        drawn = ("declined ·" in text, " failed" in text, "not run" in text, said in " ".join(log.read_text().split()))
        seen.append((ran[0], before, *drawn, _ended(tmp_path / run)))
    declined, failed = ("declined", 1), ("failed", 2)
    assert seen == [
        (1, True, True, False, False, True, declined),
        (1, True, True, False, False, True, declined),
        (2, True, False, True, False, True, failed),
    ], seen


def test_the_first_passkey_and_the_second_approver_are_waited_for_and_each_stop_is_gone_on_from(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Steps 8 and 9 (card L18h) after step 7, each over the tailnet as step 7: the first passkey's link and code shown
    with a question alone, never reported or filed, and waited for; then the second approver's way said and waited
    for, each wait a hand-over call of WAIT_STEP at most; a run that waited in vain says what stays, and a run again
    makes a new link where no passkey signs yet, and asks the second approver only where one is still missing. A no
    at the link's question waits for nothing, and says so (review 597's L3)."""
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.76/24", "gateway": "192.0.2.1", "name": "control-passkeyed"}
    monkeypatch.setattr(control, "device_name", lambda: "laptop")
    monkeypatch.setattr(control, "SECOND_WAITS", 1)
    linked = control.LINKED.format(code=LINKED["code"], link=LINKED["link"])
    reported = _reports(monkeypatch)
    unpasskeyed = control.UNPASSKEYED.format(device="laptop")
    runs = (
        ("first", {"passkey": [LINKED]}, control.UNLINKED),
        ("waited", {"passkey": [LINKED], "approvers": [UNAPPROVED]}, unpasskeyed),
        ("again", {"passkey": [LINKED], "approvers": [ONE, UNAPPROVED]}, control.UNAPPROVED),
        ("last", {"passkey": [LINKED], "approvers": [ONE, UNAPPROVED, APPROVED]}, ""),
    )
    seen = []
    road = control.headless(LINKED["link"], "laptop", "control-passkeyed")
    for run, steps, _ in runs:
        found = [] if run in ("first", "last") else ["open", LINKED["link"]]
        monkeypatch.setattr(signin, "opener", lambda page, env, found=found: found)
        if run != "first":
            shutil.copytree(tmp_path / "first" / "state", tmp_path / run / "state")
        answers = {"enrolled there? (yes/no)": "no", **login} if run == "first" else login
        status, asked = _control(host, pki, tmp_path / run, monkeypatch, answers, engine_guard, steps=steps, **given)
        out, err = capsys.readouterr()
        ssh = tmp_path / run / "ssh"
        waits = [(each["approvers"], each["seconds"]) for each in _sent(ssh, "approvers")]
        said, reported[:] = reported[:], []
        shown = any(each.endswith(f"{linked}\n{control.LINK_ASKED}") for each in asked)
        before = f"{road}\n{linked}\n{control.LINK_ASKED}" in asked and road not in said
        seen.append((status, err.strip(), shown, control.SECOND in said, waits, len(_sent(ssh, "saves")), before))
        handed = f"{COMPUTED['said']} {RENAMED['said']} {ONE['said']} {APPROVED['said']} {KEPT['said']}" in out
        files = [path for path in (tmp_path / run).rglob("*") if path.is_file() and ssh not in path.parents]
        token = LINKED["link"].split("#")[1]
        every = b"".join(path.read_bytes() for path in files)
        assert token.encode() not in every and not [each for each in [*said, out, err] if token in each]
        assert _sent(ssh, "passkey") == [{"device": "laptop", "node": COMPUTED["node"]}]
        assert [each["argv"][-1] for each in _calls(ssh, "passkey")] == [shlex.join([*control.HANDOVER, "passkey"])]
    failed, most = control.EXITS["failed"], control.WAIT_STEP
    assert seen == [
        (control.EXITS["refused"], control.UNLINKED, True, False, [], 0, True),
        (failed, unpasskeyed, True, False, [(1, most)] * control.PASSKEY_WAITS, 0, False),
        (failed, runs[2][2], True, True, [(1, most), (2, 0), (2, most)], 0, False),
        (0, "", True, True, [(1, most), (2, 0), (2, most)], 1, True),
    ]
    assert handed and LINKED["said"] not in out
    assert [_ended(tmp_path / run)[0] for run, _, _ in runs] == ["declined", "failed", "failed", "succeeded"]


def test_a_computer_with_no_browser_is_told_a_port_forward_and_a_chrome_of_its_own_with_this_run_s_names() -> None:
    """Card L46x: the page's port forwarded to the person's loopback through this computer, never a SOCKS proxy, and a
    Chrome that takes the page's name to it; each command parses, its names this run's, the SSH end this computer by
    its own host name (card L67, X25a's F2), the placeholder where that is no host name; a device the hand-over
    answers not of a device's form is refused before it reaches a line (review 659). Chrome's folder is the device's
    and the controller's, with a line to quit a Chrome open on it first: a Chrome left open on another controller's
    folder took the link with its old rules (L43's finding 28)."""
    said = control.headless(LINKED["link"], "laptop", "x25a-ctl", "worktop-7.lan")
    page = "aw-control.tail0000.ts.net"
    forward, browser = (line.strip() for line in said.splitlines() if line.startswith("    "))
    through = ["-o", "ExitOnForwardFailure=yes", "-L", f"127.0.0.1:{control.FORWARD}:{page}:443"]
    assert shlex.split(forward) == ["ssh", "-N", *through, "worktop-7.lan"]
    assert "worktop-7.lan by its own name" in " ".join(said.split()) and control.COMPUTER not in said
    for odd in ("x$(echo INJECTED)y", "-oProxyCommand=x", ""):
        lines = control.headless(LINKED["link"], "laptop", "x25a-ctl", odd).splitlines()
        assert shlex.split(next(line for line in lines if line.startswith("    ")))[-1] == control.COMPUTER, odd
    words = shlex.split(browser)
    assert words[:5] == ["open", "-na", "Google Chrome", "--args", "--user-data-dir=$HOME/.chrome-laptop-x25a-ctl-page"]
    assert words[5:] == [f"--host-resolver-rules=MAP {page} 127.0.0.1:{control.FORWARD}"]
    folders = set()
    for controller in ("x25a-ctl", "l43-ctl"):
        road = control.headless(LINKED["link"], "laptop", controller, "worktop-7.lan")
        folders.add(shlex.split([line for line in road.splitlines() if line.startswith("    ")][1])[4])
        assert "Quit any Chrome already open on that folder first" in " ".join(road.split()), controller
    assert len(folders) == 2
    assert "-D" not in shlex.split(forward) and "SOCKS" not in said and LINKED["link"].split("#")[1] not in said
    assert "enrolled as laptop" in said and said.count("laptop") == 4 and "keep the folder" in said
    assert control.computer_device(COMPUTED) == ("laptop", COMPUTED["node"])
    for device in ("x$(echo INJECTED)y", "a`b`", "Laptop", None):
        with pytest.raises(control.Refused, match="named no device"):
            control.computer_device({**COMPUTED, "device": device})


def test_the_recovery_key_is_shown_once_and_kept_only_once_it_is_written_down(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Step 10 (card L18h): this computer's key to the saves made at 0600 in the client's folder and its recipient
    sent; where the controller keeps none yet, a recovery key minted, shown once with the question alone, and its
    recipient sent beside the computer's only on a yes. A no keeps nothing and says so, as does a keep the controller
    refuses (review 596's L3); a run again keeps the computer's key and shows a new recovery key; no secret reaches a
    file, a call or the output."""
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.77/24", "gateway": "192.0.2.1", "name": "control-recovered"}
    monkeypatch.setattr(control, "device_name", lambda: "laptop")
    written = "written down? (yes/no)"
    steps = {"saves": [UNKEPT, {**KEPT, "changed": True}]}
    status, asked = _control(
        host, pki, tmp_path / "first", monkeypatch, {written: "no", **login}, engine_guard, steps=steps, **given
    )
    assert (status, capsys.readouterr().err.strip()) == (control.EXITS["refused"], control.UNRECOVERED)
    assert _ended(tmp_path / "first") == ("declined", control.EXITS["refused"])
    key = tmp_path / "first" / "state" / "controller" / client_saves.KEY
    computer = str(client_saves.key_of(key.read_bytes()).to_public())  # type: ignore[attr-defined]
    assert key.stat().st_mode & 0o777 == 0o600
    assert _sent(tmp_path / "first" / "ssh", "saves") == [{"computer": computer, "recovery": None, "device": "laptop"}]
    shutil.copytree(tmp_path / "first" / "state", tmp_path / "refused" / "state")
    refused = {"saves": [UNKEPT, UNKEPT]}
    status, kept = _control(host, pki, tmp_path / "refused", monkeypatch, login, engine_guard, steps=refused, **given)
    unkept = control.UNKEPT.format(said=UNKEPT["said"])
    assert (status, capsys.readouterr().err.strip()) == (control.EXITS["failed"], unkept)
    shutil.copytree(tmp_path / "first" / "state", tmp_path / "again" / "state")
    status, again = _control(host, pki, tmp_path / "again", monkeypatch, login, engine_guard, steps=steps, **given)
    out, err = capsys.readouterr()
    sent = _sent(tmp_path / "again" / "ssh", "saves")
    shown = [re.findall(r"AGE-SECRET-KEY-1\S+", each) for each in (*asked, *kept, *again)]
    [first], [second], [last] = [each for each in shown if each]
    recovery = str(client_saves.key_of(last.encode()).to_public())  # type: ignore[attr-defined]
    assert status == 0 and KEPT["said"] in out and len({first, second, last}) == 3 and recovery != computer
    assert sent == [
        {"computer": computer, "recovery": None, "device": "laptop"},
        {"computer": computer, "recovery": recovery, "device": "laptop"},
    ]
    assert [_fleet(tmp_path / each) for each in ("first", "again")][0] == (record.NONE, None)
    assert _fleet(tmp_path / "again")[0] == json.loads((key.parent / client_state.FILE).read_text())["controller"]
    files = [path for path in tmp_path.rglob("*") if path.is_file() and path.name != client_saves.KEY]
    every = b"".join(path.read_bytes() for path in files) + (out + err).encode()
    held = [line for line in key.read_text().splitlines() if line.startswith(client_saves.KEY_LINE)]
    assert len(held) == 1 and not [secret for secret in (first, second, last, *held) if secret.encode() in every]


def test_what_the_hand_over_cannot_show_or_keep_is_refused_before_a_key_is_made_or_a_wait_begun(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Review 597's M1 and L2: a kept set too full for a new pair refused at step 10's first call, no recovery key
    made; ask's Unshown at the link's question or the recovery key's refused UNSHOWN, nothing waited for or kept."""
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.78/24", "gateway": "192.0.2.1", "name": "control-unshown"}
    monkeypatch.setattr(control, "device_name", lambda: "laptop")
    unshown = ask.Unshown(ask.UNSHOWN)
    full = {"ok": False, "said": "The controller's service refused saves.keep: no room (saves.keep.full)."}
    runs = (
        ("full", {"saves": [full]}, login, "(saves.keep.full)"),
        ("link", {"passkey": [LINKED]}, {"enrolled there? (yes/no)": unshown, **login}, "the passkey's link"),
        ("key", {"saves": [UNKEPT]}, {"written down? (yes/no)": unshown, **login}, "the recovery key"),
    )
    seen = []
    for run, steps, answers, what in runs:
        if run != "full":
            shutil.copytree(tmp_path / "full" / "state", tmp_path / run / "state")
        status, asked = _control(host, pki, tmp_path / run, monkeypatch, answers, engine_guard, steps=steps, **given)
        err, ssh = capsys.readouterr().err.strip(), tmp_path / run / "ssh"
        refused = err if run == "full" else control.UNSHOWN.format(what=what, why=ask.UNSHOWN)
        minted = [each for each in asked if "AGE-SECRET-KEY-1" in each]
        sent = [len(_sent(ssh, step)) for step in ("approvers", "saves")]
        seen.append((status, what in err and err == refused, len(minted), *sent))
    failed = control.EXITS["failed"]
    assert seen == [(failed, True, 0, 1, 1), (failed, True, 0, 0, 0), (failed, True, 1, 1, 1)]


def test_a_fleet_with_no_record_is_refused_before_anything_is_asked_or_made(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Card L18j: the hand-over hands over the fleet init made, so where fleet.json is not there control is refused
    UNRECORDED, nothing asked, filed or sent."""
    given = {"address": "192.0.2.80/24", "gateway": "192.0.2.1", "name": "control-bare"}
    status, asked = _control(host, pki, tmp_path, monkeypatch, {}, engine_guard, fleet=False, **given)
    said = control.UNRECORDED.format(file=record.path(_home(tmp_path)), init="aw init")
    assert (status, asked, capsys.readouterr().err.strip()) == (control.EXITS["refused"], [], said)
    assert not (tmp_path / "state" / "controller").exists() and not (tmp_path / "ssh" / "calls.jsonl").exists()


TAILNET_STATUS = {"BackendState": "Running", "Self": {"ID": "n1", "UserID": 7}, "User": {"7": {"LoginName": "me@x"}}}


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        ((0, TAILNET_STATUS), ""),
        ((0, {**TAILNET_STATUS, "Self": {"ID": "n1", "UserID": 7, "Tags": ["tag:aw"]}}), "by a tagged key"),
        ((0, {**TAILNET_STATUS, "User": {"7": {"LoginName": "tagged-devices"}}}), "names no person's login"),
        ((0, {**TAILNET_STATUS, "User": {}}), "names no person's login"),
        ((0, {**TAILNET_STATUS, "BackendState": "NeedsLogin"}), "is not running (NeedsLogin)"),
        ((0, b"not json"), "said no status this program reads"),
        ((1, b""), "did not say its state (exit 1)"),
        (FileNotFoundError("tailscale"), ""),
        (subprocess.TimeoutExpired("tailscale", 1), "did not say its state (TimeoutExpired)"),
    ],
)
def test_the_plan_reads_this_computer_s_own_tailnet_node_a_person_s_or_refuses_it(answer, why) -> None:
    """Card L18f (the sitting's finding 1): control's plan reads this computer's node by tailscale status, Running,
    untagged and of a person's login (guard.own), refused UNNODED_HERE where it is not; a computer with no tailscale
    to ask goes on, the enrolment's whois then the rule's one judge."""

    def run(words, **given):
        if isinstance(answer, BaseException):
            raise answer
        out = answer[1] if isinstance(answer[1], bytes) else json.dumps(answer[1]).encode()
        assert words == ["ts", "status", "--json"] and given["stdin"] == subprocess.DEVNULL
        return subprocess.CompletedProcess(words, answer[0], out, b"")

    said, head, tail = control.noded(("ts",), run), *handover.UNNODED_HERE.split("{why}")
    assert why in said and (said == "") == (why == "")
    assert not said or (said.startswith(head) and said.endswith(tail))


def test_a_computer_on_the_tailnet_by_a_tagged_key_is_refused_at_the_plan_before_anything_is_made(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Card L18f (the sitting's finding 1, 12 min 35 s lost): a computer whose own node is tagged is refused at the
    plan with UNNODED_HERE, before any question, login or step, not at the enrolment after the control VM is made."""
    status_file = tmp_path / "status.json"
    status_file.write_text(json.dumps({**TAILNET_STATUS, "Self": {"ID": "n1", "UserID": 7, "Tags": ["tag:aw"]}}))
    tailscale = tmp_path / "tailscale"
    tailscale.write_text(f"#!/bin/sh\nexec cat {shlex.quote(str(status_file))}\n")
    tailscale.chmod(0o755)
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.78/24", "gateway": "192.0.2.1", "name": "control-tagged"}
    node = (str(tailscale),)
    status, asked = _control(host, pki, tmp_path / "run", monkeypatch, login, engine_guard, node=node, **given)
    why = "joined the tailnet by a tagged key, so its node is the tag's"
    said = f"error: {handover.UNNODED_HERE.format(why=why)}"
    assert (status, asked, capsys.readouterr().err.strip()) == (control.EXITS["refused"], [], said)
    assert not (tmp_path / "run" / "state" / "controller").exists()
    assert not (tmp_path / "run" / "ssh" / "calls.jsonl").exists()


def test_a_first_run_whose_output_is_no_terminal_is_refused_before_anything_is_made(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Review 597's L4: where standard output is no terminal, control is refused NO_SCREEN with nothing made, until a
    run at the terminal has sent the last step and the fleet's record hands the fleet over (card L18j); a run again then
    goes on as at the terminal."""
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.79/24", "gateway": "192.0.2.1", "name": "control-piped"}
    monkeypatch.setattr(control, "device_name", lambda: "laptop")
    status, asked = _control(host, pki, tmp_path / "piped", monkeypatch, login, engine_guard, piped=True, **given)
    assert (status, capsys.readouterr().err.strip(), asked) == (control.EXITS["refused"], control.NO_SCREEN, [])
    controller = tmp_path / "piped" / "state" / "controller"
    assert not controller.exists() and not (tmp_path / "piped" / "ssh" / "calls.jsonl").exists()
    steps = {"hand": [BUSY]}
    status, _ = _control(host, pki, tmp_path / "made", monkeypatch, login, engine_guard, steps=steps, **given)
    _copied(tmp_path / "made", tmp_path / "again")
    again, _ = _control(host, pki, tmp_path / "again", monkeypatch, login, engine_guard, piped=True, **given)
    assert (status, again) == (control.EXITS["failed"], 0) and HANDED_OVER["said"] in capsys.readouterr().out


def test_each_wait_ends_inside_the_hand_over_s_bound_and_the_ssh_s() -> None:
    """Review 596's L4: a wait the step refuses past WAIT_MOST, or that ssh kills past HANDOVER_MOST with one last
    enrol.signers call of API_MOST begun, never ends a hand-over."""
    assert control.WAIT_STEP <= handover.WAIT_MOST
    assert control.WAIT_STEP + handover.API_MOST < control.HANDOVER_MOST


@pytest.mark.parametrize(
    ("answers", "steps", "said", "sent"),
    [
        ({"The passphrase again:": Secret("another passphrase")}, {}, control.UNMATCHED, ([], [])),
        ({"Serve the page? (yes/no)": "no"}, {}, control.UNSERVED, ([STORE_PASSPHRASE], [])),
        (
            {"shown):": Secret("tskey-api-notAKeyOfAnyKind")},
            {"tailnet": [UNJOINED]},
            control.UNKEYED,
            (
                [STORE_PASSPHRASE],
                [None],
            ),
        ),
    ],
    ids=["passphrases-differ", "https-refused", "no-auth-key"],
)
def test_an_answer_the_hand_over_cannot_take_is_said_and_nothing_after_it_is_sent(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys, answers, steps, said, sent
) -> None:
    """Passphrases that differ are said before the audit token's secret is made again: the key holder's stays good."""
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": "192.0.2.65/24", "gateway": "192.0.2.1", "name": "control-unhanded"}
    before = len(_minted(host))
    status, _ = _control(host, pki, tmp_path, monkeypatch, {**answers, **login}, engine_guard, steps=steps, **given)
    assert (status, capsys.readouterr().err.strip()) == (control.EXITS["refused"], said)
    assert _ended(tmp_path) == ("declined" if said == control.UNSERVED else "failed", 1)
    stored = [each["passphrase"] for each in _store_requests(tmp_path / "ssh")]
    assert (stored, [json.loads(each["stdin"])["key"] for each in _calls(tmp_path / "ssh", "tailnet")]) == sent
    assert bool(len(_minted(host)) - before) is bool(stored)


def test_a_refused_secret_s_shape_says_its_length_prefix_and_refused_characters_never_its_text() -> None:
    """Card L46u (X19): a refused hidden answer's shape, in this process, for each road through control.shape."""
    size = len(TAILNET_KEY) + 1
    none = "beginning with none of tskey-auth-, tskey-client-, tskey-api-"
    nul = [f"at {at} a control character U+0000" for at in range(1, 9)]
    rows = [
        (
            f"{TAILNET_KEY}\x03",
            "auth_key",
            f"{size} characters, beginning with tskey-auth-, at {size} a control character U+0003",
        ),
        (f" {TAILNET_KEY}", "auth_key", f"{size} characters, {none}, at 1 a space U+0020"),
        ("tskey-api-notAKeyOfAnyKind", "auth_key", "26 characters, beginning with tskey-api-, no character refused"),
        ("pass\tword\x7f\u00e9", "password", "at 5 a tab U+0009, at 10 a control character U+007F"),
        ("x" * 1025, "password", "no character refused"),
        (
            f"{TAILNET_KEY[:20]}\u00e9",
            "auth_key",
            "21 characters, beginning with tskey-auth-, at 21 a character outside ASCII U+00E9",
        ),
        ("a#b", "auth_key", f"3 characters, {none}, at 2 a sign U+0023"),
        ("\x00" * 10, "password", ", ".join([*nul, "and 2 more refused"])),
    ]
    assert [control.shape(plain, kind) for plain, kind, _ in rows] == [said for _, _, said in rows]
    assert not [plain for plain, kind, _ in rows if len(plain) > 3 and plain.strip() in control.shape(plain, kind)]


def test_a_hidden_answer_holding_keys_alone_is_said_and_asked_again_taking_no_try_away(monkeypatch) -> None:
    """Card L43's third round (the sitting's step 6, L46u's _hidden): arrow keys typed at the store's passphrase (Esc
    sequences, Tab) are said and asked again however often, never one of the ASKS tries, so they end no run; a refusal
    of any other shape still takes one, and ASKS of those end the asking with nothing taken (in this process)."""
    from claude_vm.runs import ask

    asked: list[str] = []

    def typing(*answers: str):
        async def stood(ctx, question, default, *given, **more):
            asked.append(question)
            return Secret(answers[len(asked) - 1]) if len(asked) <= len(answers) else default

        return stood

    monkeypatch.setattr(ask, "shows", lambda: False)
    keyed = ("\x1b[A", "pass\x1b[Dword", "pass\tword\x1b[B", "\x1b[A\x1b[A")
    for answers, wanted, count in (
        ((*keyed, "a good passphrase"), "a good passphrase", 5),
        (("x" * 1025, "\x1b[A", "y" * 1025, "z" * 1025, "never asked"), "", 4),
        (("pass\u2028word\x1b[A", "x" * 1025, "x" * 1025), "", 3),
    ):
        del asked[:]
        monkeypatch.setattr(ask, "ask", typing(*answers))
        found = asyncio.run(control._hidden(None, control.PASSPHRASE, "password", control.PASSPHRASE_REFUSED))
        assert (found, len(asked)) == (wanted, count), asked
    rekeyed = f"{control.REKEYED.format(refused=control.PASSPHRASE_REFUSED)} {control.PASSPHRASE}"
    assert asked[0] == control.PASSPHRASE and rekeyed not in asked
    del asked[:]
    monkeypatch.setattr(ask, "ask", typing(*keyed, ""))
    asyncio.run(control._hidden(None, control.PASSPHRASE, "password", control.PASSPHRASE_REFUSED))
    assert asked[1:] == [rekeyed] * len(keyed), asked


class _Typed:
    """A hidden answer typed again each time it is asked: each of answers in turn, the last kept."""

    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)

    def reveal(self) -> str:
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


def test_a_refused_tailnet_key_is_asked_again_with_its_shape_and_never_its_text(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Card L46u (X19): a key refused by its shape (a space before it and a control character after) is asked again in
    the same run, its shape shown at the terminal alone (ask's shown, review 664's M2), the question's words saying
    none of it, and the right key then taken; no question, output or file of the fleet's home holds the key's text."""
    given = {"address": "192.0.2.94/24", "gateway": "192.0.2.1", "name": "control-reasked"}
    refused = f" {TAILNET_KEY}\x03"
    answers = {"shown):": _Typed(refused, TAILNET_KEY), **YES}
    steps = {"tailnet": [UNJOINED, JOINED]}
    status, asked = _control(host, pki, tmp_path, monkeypatch, answers, engine_guard, steps=steps, **given)
    out, err = capsys.readouterr()
    keyed = [text for text in asked if text.endswith(control.TAILNET_KEY)]
    shaped = control.shape(refused, "auth_key")
    shown = control.SHAPED.format(shape=shaped)
    again = control.REASKED.format(refused=control.KEY_REFUSED, left=2, times="times")
    assert status == 0 and keyed == [control.TAILNET_KEY, f"{shown}\n{again} {control.TAILNET_KEY}"], (out, err)
    [_, sent] = [json.loads(each["stdin"])["key"] for each in _calls(tmp_path / "ssh", "tailnet")]
    files = [path.read_text(errors="replace") for path in (tmp_path / "state").rglob("*") if path.is_file()]
    assert sent == TAILNET_KEY and not [text for text in (*asked, out, err, *files) if TAILNET_KEY in text]
    assert not [text for text in (out, err, *files) if shaped in text]


def _minted(host) -> list[dict]:
    """The fake's requests that make, change or delete the audit token."""
    token = f"access/users/{FIELDS.token_user}/token/{outside.AUDIT}"
    requests = _pve_requests(host[1])
    return [each for each in requests if each["method"] != "GET" and urllib.parse.unquote(each["path"]).endswith(token)]


def test_a_held_audit_token_is_deleted_and_made_again_with_separation_and_its_one_grant(host, pki) -> None:
    """M2 of review 574: a token named so, made without separation and granted more, is never taken as it is; each
    method the call sends is a row of CONTROL_CALLS, whose privileges lacking checks."""
    token = f"{FIELDS.token_user}!{outside.AUDIT}"
    with _admin(host, pki) as admin:
        if token in {each.id for user in admin.users() for each in user.tokens}:
            admin.token_delete(FIELDS.token_user, outside.AUDIT)
        held = admin.token_make(FIELDS.token_user, outside.AUDIT, "made by hand", False)
        admin.acl_set("/", "Administrator", token)
        before = len(_pve_requests(host[1]))
        secret = outside.audit_token(admin, FIELDS.token_user, FIELDS.token_id)
        sent = {each["method"] for each in _pve_requests(host[1])[before:]}
        assert sent == {call.method for call in privileges.CONTROL_CALLS if call.name == "audit_token"}
        [user] = [each for each in admin.users() if each.userid == FIELDS.token_user]
        assert [(each.id, each.privsep) for each in user.tokens] == [(token, True)]
        assert [(each.path, each.role) for each in admin.acl() if each.subject == token] == [("/", outside.AUDITOR)]
        assert secret.reveal() != held.secret.reveal()


@pytest.mark.parametrize(
    ("step", "said", "sent", "address"),
    [
        ("store", "The passphrase given does not open the store this control VM keeps.", [], "192.0.2.66/24"),
        ("tailnet", "The control VM's Tailscale is Stopped, so no key was asked.", [None], "192.0.2.67/24"),
        ("computer", handover.UNNODED.format(peer="192.0.2.9"), [None], "192.0.2.69/24"),
    ],
)
def test_a_step_the_control_vm_refuses_is_said_as_what_was_made_stays(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys, step, said, sent, address
) -> None:
    """A tailnet the control VM holds with a login (handover.py's HELD) is said, and no key is asked for it."""
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    given = {"address": address, "gateway": "192.0.2.1", "name": f"control-un{step}"}
    steps = {step: [{"ok": False, "said": said}]}
    status, asked = _control(host, pki, tmp_path, monkeypatch, login, engine_guard, steps=steps, **given)
    tailnet = [json.loads(each["stdin"])["key"] for each in _calls(tmp_path / "ssh", "tailnet")]
    assert (status, capsys.readouterr().err.strip(), tailnet) == (
        control.EXITS["failed"],
        control.HANDOVER_REFUSED.format(said=said),
        sent,
    )
    assert control.TAILNET_KEY not in asked


def test_the_host_s_token_is_read_from_the_vault_and_its_absence_said_before_anything_is_made(tmp_path: Path) -> None:
    home = paths.Home(tmp_path, tmp_path / "state", tmp_path / "key", "variable")
    unset = {"vault_key_file": "", "vault_key_command": []}
    values = {**VALUES, **{name: overrides.Value(name, value, overrides.CLIENT) for name, value in unset.items()}}
    place = control._Place(home, "pve", "pve", "https://pve.invalid:8006", None, None, SETTINGS, FIELDS, values)
    record.write(home, record.first(record.new_id()))
    key = vaultkey.make_key(home.key_file)
    sealed.create(home, key)
    sealed.write(home, key, {"vm_password": Secret(PASSWORD)}, expect={})
    # The key opened once, as a run opens it, for the token and the export alike (card L19a, review 607's L4).
    assert control.vault_key(place, {}).reveal() == key.reveal()
    with pytest.raises(control.Refused) as refused:
        control.fleet_token(place, key)
    assert str(refused.value).startswith("error: control hands the host pve's token") and "aw vault" in str(
        refused.value
    )
    sealed.write(
        home,
        key,
        {"vm_password": Secret(PASSWORD), "token@pve": Secret(HOST_UUID)},
        expect=sealed.read(home, key) or {},
    )
    assert control.fleet_token(place, key).reveal() == HOST_UUID


def test_a_hop_gone_after_the_wait_is_said_before_step_4_s_ssh_and_what_was_made_stays(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    # The hop made sure of again before step 4, as a run does after a wait (review 563's L3).
    class Gone(routes.Way):
        async def ready(self) -> str:
            return "ssh could not log in to the hop"

    async def way(*_args) -> routes.Way:
        return Gone(("-o", "ProxyCommand=ssh -W %h:%p hop.invalid"))

    monkeypatch.setattr(routes, "way", way)
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    status, _ = _control(
        host, pki, tmp_path, monkeypatch, login, engine_guard, address="192.0.2.63/24", gateway="192.0.2.1"
    )
    why = "ssh could not log in to the hop, so the control VM was not reached"
    assert (status, capsys.readouterr().err.strip()) == (control.EXITS["failed"], control.UNREACHED.format(why=why))
    assert (tmp_path / "state" / "controller" / control.RECORD).exists()
    assert not (tmp_path / "ssh" / "argv.json").exists()


def test_a_state_folder_that_cannot_be_written_is_said_and_no_traceback(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    folder = tmp_path / "state" / "controller"
    (folder / control.KEY).mkdir(parents=True)
    status, _ = _control(
        host, pki, tmp_path, monkeypatch, login, engine_guard, address="192.0.2.60/24", gateway="192.0.2.1"
    )
    err = capsys.readouterr().err
    assert (
        status == control.EXITS["failed"]
        and err.startswith(f"error: {folder / control.KEY}")
        and "Traceback" not in err
    )
    assert not (folder / control.RECORD).exists()


def test_a_fleet_token_named_as_the_audit_token_is_refused_before_anything_is_asked(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Review 580's H1: control would delete the token the fleet runs on, so its ID being AUDIT is refused first, and
    audit_token itself refuses it before any call."""
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
    fields = dataclasses.replace(FIELDS, token_id=outside.AUDIT)
    given = {"address": "192.0.2.68/24", "gateway": "192.0.2.1"}
    status, asked = _control(host, pki, tmp_path, monkeypatch, login, engine_guard, fields=fields, **given)
    token = f"{FIELDS.token_user}!{outside.AUDIT}"
    assert status == control.EXITS["refused"] and asked == []
    assert capsys.readouterr().err == control.AUDIT_TAKEN.format(host="pve", token=token) + "\n"
    with _admin(host, pki) as admin:
        before = len(_pve_requests(host[1]))
        with pytest.raises(outside.Taken, match=re.escape(token)):
            outside.audit_token(admin, FIELDS.token_user, outside.AUDIT)
        assert _pve_requests(host[1])[before:] == []


FREE = 9400
IMAGE_URL = "https://images.example/noble-server-cloudimg-amd64.img"
IMAGE_BYTES = b"the stock cloud image, as its vendor serves it\n" * 64


def _engine_settings(**changes: object) -> dict[str, object]:
    """Every row's value for a run against pve, as overrides resolves them in this test's home, with changes over them
    and the defaults worked out from them again (test_aw_engine_template.py's _settings)."""
    resolved = overrides.resolve(paths.home(REPO), "pve")
    settings = {**{name: found.value for name, found in resolved.items()}, **changes}
    for row in registry.rows():
        given = inspect.signature(row.default).parameters if callable(row.default) else {}
        if row.name not in changes and given and set(given) & set(changes) and set(given) <= set(settings):
            settings[row.name] = row.default(**{name: settings[name] for name in given})
    return settings


@pytest.fixture
def unbuilt(tmp_path: Path, pki, home):
    """A fake of its own with no guest at FREE, the engine's token granted the seed route's privileges (card E17),
    the image served, a VM booted from its seed sealed on its second read: the fake as host gives it, and the host
    the template stage runs against, its client a Files, its settings the seed route's with FREE as the template's."""
    with_port(9, "pve")
    for base in fake_fleet(tmp_path / "fake", engine=True, certificate=(pki["cert"], pki["key"])):
        _pve(base, "PUT", "fake/administrator", userid=ADMIN, password=PASSWORD)
        _pve(base, "PUT", "fake/agent-ready-after", polls=0)
        _pve(base, "PUT", "fake/seal", after=1)
        engine_grant(base, "/vms", "VM.Audit")
        engine_grant(base, f"/storage/{STORAGE}", ",".join(sorted(privileges.needed("storage"))))
        engine_grant(base, "/sdn/zones/localnetwork/vmbr0", ",".join(sorted(privileges.needed("bridge"))))
        seed = {"storage": "/storage/local", "node": f"/nodes/{NODE}", "pool": f"/pool/{ENGINE_POOL}"}
        for kind, held in privileges.SEED_ROUTE:
            engine_grant(base, seed[kind], ",".join(held))
        (tmp_path / "image.img").write_bytes(IMAGE_BYTES)
        _pve(base, "PUT", "fake/served", url=IMAGE_URL, path=str(tmp_path / "image.img"))
        token_id, secret = engine_token(tmp_path / "fake")
        settings = _engine_settings(
            proxmox_template_vmid=FREE,
            proxmox_template_image_url=IMAGE_URL,
            proxmox_template_image_checksum=f"sha256:{hashlib.sha256(IMAGE_BYTES).hexdigest()}",
            proxmox_template_image_signature="",
            proxmox_template_route="api",
            proxmox_template_file_storage="local",
        )
        with Files(base, pin.kept(pki["ca"]), Token(token_id, Secret(secret))) as files:
            engine = types.SimpleNamespace(
                name="pve",
                client=files,
                pool=ENGINE_POOL,
                nic="net0",
                user="dev",
                host_flag="",
                layout=hosts.Layout(paths.home(REPO)),
                environ={},
                values={name: overrides.Value(name, value, overrides.CLIENT) for name, value in settings.items()},
            )
            yield (base, tmp_path / "fake"), engine


def _unbuilt_run(
    unbuilt,
    pki,
    tmp_path: Path,
    monkeypatch,
    guard,
    address: str,
    answer: str = "yes",
    unopened: Exception | None = None,
    **changes,
) -> tuple[int, list[str]]:
    """control run against unbuilt's fake, the template stage's host its engine, with changes over its settings; with
    unopened, the host refused as it is opened, by that error."""
    fake, engine = unbuilt
    values = {name: value.value for name, value in engine.values.items()} | {"proxmox_template_vmid": FREE, **changes}
    monkeypatch.setitem(SETTINGS, "proxmox_template_vmid", values["proxmox_template_vmid"])
    opened = types.SimpleNamespace(
        **{
            **vars(engine),
            "values": {name: overrides.Value(name, value, overrides.CLIENT) for name, value in values.items()},
        }
    )

    def engine_host(_place, _environ):
        if unopened is not None:
            raise unopened
        return contextlib.nullcontext(opened)

    monkeypatch.setattr(control, "engine_host", engine_host)
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": answer}
    fields = dataclasses.replace(FIELDS, token_user=ENGINE_USER, token_id=ENGINE_TOKEN)
    given = {"address": address, "gateway": "192.0.2.1"}
    return _control(fake, pki, tmp_path, monkeypatch, login, guard, fields=fields, stage=True, **given)


def _yes(asked: list[str]) -> str:
    return next(text for text in asked if text.endswith("Make it? (yes/no)"))


def _guests(base: str) -> set[int]:
    return {entry["vmid"] for entry in _pve(base, "GET", "cluster/resources", type="vm")["data"]}


def _cloned_from(directory: Path) -> list[int]:
    return [
        int(each["path"].split("/qemu/")[1].split("/")[0])
        for each in _pve_requests(directory)
        if each.get("method") == "POST" and each.get("path", "").endswith("/clone")
    ]


def test_with_no_guest_at_the_template_s_vmid_the_template_stage_builds_it_and_the_clone_goes_on(
    unbuilt, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Card L18d: the build and its route said in the yes's question, its start said with where its log is, made after
    the yes by the template stage's own road (the seed route here), the control VM's VMID asked only then, though the
    template's is the one Proxmox gives as free before it (review 577's L1), and cloned from it; a run again with that
    VMID filed has the stage judge the template again (review 581's L4, L5)."""
    (base, directory), _ = unbuilt
    free = int(_pve(base, "GET", "cluster/nextid")["data"])
    for name, seconds in (("POLL", 0.05), ("ASK", 0.05)):
        monkeypatch.setattr(template, name, seconds)
    status, asked = _unbuilt_run(
        unbuilt, pki, tmp_path / "first", monkeypatch, engine_guard, "192.0.2.71/24", proxmox_template_vmid=free
    )
    out = capsys.readouterr()
    assert status == 0, out.err
    question = _yes(asked).splitlines()
    how = control.BUILT_BY_API.format(storage="local")
    assert question[0].endswith(f"The template stage builds it first on pve, as a deploy's builds it: {how}.")
    assert question[0].startswith(
        f'The base template "ubuntu-24.04-cloudinit" is not on the host: no guest has its ID, {free}.'
    )
    assert "at the VMID Proxmox gives as free once the template is built" in question[1]
    assert f"Building the base template {free} on pve now, which takes minutes" in out.err
    vmid = control.recorded(tmp_path / "first" / "state" / "controller")["vmid"]
    assert _config(base, free)["template"] == 1 and _cloned_from(directory).count(free) == 1 and vmid != free
    judged, foreseen = [], template.foreseen

    async def counted(*args, **kwargs):
        judged.append(args[1].values["proxmox_template_vmid"].value)
        return await foreseen(*args, **kwargs)

    monkeypatch.setattr(template, "foreseen", counted)
    _unhanded(tmp_path / "first", tmp_path / "again")
    status, asked = _unbuilt_run(
        unbuilt, pki, tmp_path / "again", monkeypatch, engine_guard, "192.0.2.71/24", proxmox_template_vmid=free
    )
    assert (status, judged) == (0, [free]), capsys.readouterr().err
    assert _yes(asked).startswith(f"control makes the control VM {control.NAME}, VMID {vmid}, on pve")


@pytest.mark.parametrize(
    ("outcome", "at", "said"),
    [
        (
            "missing",
            "ByApi",
            "Found. The template stage builds it first on pve, as a deploy's builds it: through the API with the"
            " fleet's token, the image and its seed put on local, the build VM made in the fleet's pool from them and"
            " made the template.",
        ),
        (
            "different",
            "Target",
            "Found. The template stage first removes it and builds it again at its ID, 9400, on pve, as a deploy's"
            " rebuilds it: over root's SSH to pve, the image fetched into its image folder, the image tool installed by"
            " apt where proxmox_template_manage_libguestfs is on and it is not there, then qm create in the fleet's"
            " pool, the disk imported and qm template.",
        ),
    ],
    ids=["seed-route", "ssh-differs"],
)
def test_the_question_says_how_each_route_builds_and_that_a_template_that_differs_is_removed_first(
    tmp_path: Path, outcome: str, at: str, said: str
) -> None:
    """Review 581's L1 and L4 (R1): building's line, on the seed route (its ByApi) and over root's SSH (a Target)."""
    found = types.SimpleNamespace(outcome=outcome, template_id=FREE, said=lambda: "Found.")
    way = (
        template.ByApi("local")
        if at == "ByApi"
        else runner.Target(identity=None, address="192.0.2.2", account="root", control_dir=tmp_path)
    )
    assert control.building(types.SimpleNamespace(name="pve"), found, way) == said


def test_on_the_seed_route_a_build_stopped_short_is_finished_by_running_again(
    unbuilt, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """A build whose VM never seals is stopped at its deadline, its build VM removed as the stage removes it, and
    nothing is cloned or filed; the run again builds the template and goes on (the SSH route's cut VM: card L18g)."""
    (base, directory), _ = unbuilt
    _pve(base, "PUT", "fake/seal", after=-1)
    for name, seconds in (("DEADLINE", 0.4), ("POLL", 0.05), ("ASK", 0.05)):
        monkeypatch.setattr(template, name, seconds)
    status, _ = _unbuilt_run(unbuilt, pki, tmp_path / "first", monkeypatch, engine_guard, "192.0.2.72/24")
    err = capsys.readouterr().err
    assert (status, FREE in _guests(base), _cloned_from(directory).count(FREE)) == (
        control.EXITS["failed"],
        False,
        0,
    ), err
    assert control.recorded(tmp_path / "first" / "state" / "controller") is None
    _pve(base, "PUT", "fake/seal", after=1)
    shutil.copytree(tmp_path / "first" / "state", tmp_path / "again" / "state")
    status, _ = _unbuilt_run(unbuilt, pki, tmp_path / "again", monkeypatch, engine_guard, "192.0.2.72/24")
    assert status == 0, capsys.readouterr().err
    assert _config(base, FREE)["template"] == 1 and _cloned_from(directory).count(FREE) == 1


@pytest.mark.parametrize(
    ("vmid", "sentence"),
    [
        (9010, 'ID 9010 holds a VM, not the finished template "ubuntu-24.04-cloudinit": remove it (qm destroy 9010)'),
        (8000, "ID 8000 holds a guest, which is no member of the pool aw-fleet, so it is not this fleet's"),
        (9003, 'ID 9003 holds a container, not the base template "ubuntu-24.04-cloudinit": it is left as it is'),
    ],
)
def test_a_guest_at_the_template_s_vmid_that_is_no_template_is_refused_with_the_stage_s_sentence_before_the_yes(
    unbuilt, pki, tmp_path: Path, monkeypatch, engine_guard, capsys, vmid: int, sentence: str
) -> None:
    """Review 577's H1 and M2: a VM in the fleet's pool that no build marked as its own (card L18g), another node's
    guest and a container are each judged by the template stage, said as deploy says them, nothing filed or built."""
    (base, directory), _ = unbuilt
    if vmid == 9010:
        _pve(base, "PUT", "fake/pool-member", vmid=vmid, pool=ENGINE_POOL)
    clones = len(_cloned_from(directory))
    status, asked = _unbuilt_run(
        unbuilt, pki, tmp_path, monkeypatch, engine_guard, "192.0.2.73/24", proxmox_template_vmid=vmid
    )
    err = capsys.readouterr().err.strip()
    assert (status, len(asked), err.startswith(f"error: {sentence}")) == (control.EXITS["refused"], 2, True), err
    assert "500" not in err and "what was made stays" not in err
    assert err.endswith(" Then run aw control --address 192.0.2.73/24 --gateway 192.0.2.1 again.")
    assert not (tmp_path / "state" / "controller" / control.RECORD).exists() and len(_cloned_from(directory)) == clones


@pytest.mark.parametrize("custom", [False, True])
def test_only_a_template_the_stage_finds_usable_is_cloned_and_a_custom_one_is_never_built(
    unbuilt, pki, tmp_path: Path, monkeypatch, engine_guard, capsys, custom: bool
) -> None:
    """Review 577's M1 and M3: the fake's template at 9000, outside the fleet's pool, is refused, not cloned; named by
    proxmox_template_custom, with nothing at the VMID, no build is said and it is cloned as deploy clones it."""
    (base, directory), _ = unbuilt
    changes = {"proxmox_template_custom": "ubuntu-24.04-cloudinit"} if custom else {"proxmox_template_vmid": 9000}
    before = _cloned_from(directory).count(9000)
    status, asked = _unbuilt_run(unbuilt, pki, tmp_path, monkeypatch, engine_guard, "192.0.2.74/24", **changes)
    err = capsys.readouterr().err.strip()
    if custom:
        assert status == 0 and _yes(asked).startswith("control makes the control VM "), err
        assert "a full clone of the base template 9000" in _yes(asked) and FREE not in _guests(base)
    else:
        assert status == control.EXITS["refused"] and "so it is not this fleet's" in err and len(asked) == 2
    assert _cloned_from(directory).count(9000) == before + custom


@pytest.mark.parametrize("road", ["no", "ungranted", "unopened"])
def test_a_no_a_stage_s_refusal_and_a_host_not_opened_leave_the_template_unbuilt(
    unbuilt, pki, tmp_path: Path, monkeypatch, engine_guard, capsys, road: str
) -> None:
    """Review 577's M4 and 581's L2-L4: a no to a pending build; the stage's foreseen, at a terminal, refusing (no seed
    route's grant on the storage named), its way on control's own line; the fleet's record or vault refused as the
    host is opened, before the administrator is asked: each said, exit refused, nothing filed and nothing built."""
    (base, _), _ = unbuilt
    changes = {"proxmox_template_file_storage": "local-lvm"} if road == "ungranted" else {}
    ours = "aw control --address 192.0.2.75/24 --gateway 192.0.2.1"
    unopened = [
        fleet.Refused("error: the fleet has no record of its own (fleet.json) yet: aw init writes it"),
        vaultkey.NoKey("error: nothing here opens the vault: copy the key file of the computer that made the fleet"),
    ]
    for refused in unopened if road == "unopened" else [None]:
        at = tmp_path / type(refused).__name__
        status, asked = _unbuilt_run(
            unbuilt,
            pki,
            at,
            monkeypatch,
            engine_guard,
            "192.0.2.75/24",
            "no" if road == "no" else "yes",
            refused,
            **changes,
        )
        err = capsys.readouterr().err.strip()
        assert status == control.EXITS["refused"] and FREE not in _guests(base), err
        assert not (at / "state" / "controller" / control.RECORD).exists()
        if road == "no":
            assert err == control.LEFT
        elif road == "unopened":
            assert (err, asked) == (str(refused), [])
        else:
            assert len(asked) == 2 and err == (
                f'error: The base template "ubuntu-24.04-cloudinit" is not on the host: no guest has its ID, {FREE}. It'
                " is not built: the engine's token lacks the seed route's grant (Datastore.AllocateTemplate on"
                f" /storage/local-lvm). aw init offers it as a line of its plan; then run {ours} again."
            )


def test_control_refuses_before_anything_is_asked_where_this_program_is_no_installed_release(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Step 4 installs the release this program runs, so a checkout's run, which has none, is refused first."""
    with pytest.raises(control.Refused, match="install one first with aw install; nothing was made"):
        control.released(tmp_path)
    (tmp_path / control.RELEASE_FILE).write_text(json.dumps({"version": "v1.0.0", "repository": ORIGIN}))
    with pytest.raises(control.Refused, match="is no installed release"):
        control.released(tmp_path)
    # A release of a repository the control VM cannot clone, an SSH origin's, is refused as early (review 560's L5).
    (tmp_path / control.SIGNERS).write_text(SIGNERS)
    assert control.released(tmp_path) == ("v1.0.0", ORIGIN, SIGNERS)
    ssh_origin = {"version": "v1.0.0", "repository": "git@forge.invalid:a.git"}
    (tmp_path / control.RELEASE_FILE).write_text(json.dumps(ssh_origin))
    with pytest.raises(control.Refused, match="cannot clone with no key of its own: .* from the repository's https://"):
        control.released(tmp_path)
    status, asked = _control(
        host,
        pki,
        tmp_path / "run",
        monkeypatch,
        {},
        engine_guard,
        release=False,
        address="192.0.2.62/24",
        gateway="192.0.2.1",
    )
    assert (status, asked) == (control.EXITS["refused"], []) and "is no installed release" in capsys.readouterr().err
    assert not (tmp_path / "run" / "state" / "controller").exists()


def test_step_4_runs_the_stub_as_root_over_the_bootstrap_key_and_the_pinned_host_key_and_says_the_answer(
    tmp_path: Path, engine_guard
) -> None:
    """Step 4's one call: ssh with no configuration read, the bootstrap key alone, the host key pinned by address, no
    master and nothing forwarded, as the bootstrap account, running STUB as root; on its standard input this tree's
    updater and names.py and FIRST's request: the address, the bridge's placeholder, and the name's until
    controller.json keeps the tailnet's (card L18j). The answer said; a refusal and a lost answer said as what control
    run again goes on from, the busy updater's alone as what it goes on from."""
    root, folder = _released(tmp_path / "release"), tmp_path / "state"
    plan = _plan("control-four", address="192.0.2.70/24")
    home = paths.Home(tmp_path, tmp_path / "home-state", tmp_path / "key", "variable")
    job = jobs.create(paths.jobs_dir(home), "control", "control", "pve", [], {"kind": "terminal"}, True)

    def installed(answer: object, status: int = 0, said: str = "") -> str:
        _ssh(tmp_path / "ssh", engine_guard, answer, status, said)
        return asyncio.run(control.installed(job, folder, plan, root=root, most=60.0))

    try:
        folder.mkdir()
        assert installed(INSTALLED) == INSTALLED["said"]
        placeholder = json.loads((tmp_path / "ssh" / "stdin").read_text())["request"]["name"]
        control.client_written(folder, record.new_id(), "control.tail0123.ts.net", "laptop")
        assert installed(INSTALLED) == INSTALLED["said"]
        # Once step 7 kept the tailnet's name, a run again's step 4 sends it, not the placeholder (card L18j).
        assert placeholder == "control-four.invalid"
        words = json.loads((tmp_path / "ssh" / "argv.json").read_text())
        options = dict(each.split("=", 1) for each in words[4:-4:2])
        assert words[:4] == ["-F", "none", "-T", "-o"] and set(words[3:-4:2]) == {"-o"}
        assert {key: options[key] for key in ("BatchMode", "IdentitiesOnly", "IdentityAgent", "ControlPath")} == {
            "BatchMode": "yes",
            "IdentitiesOnly": "yes",
            "IdentityAgent": "none",
            "ControlPath": "none",
        }
        assert options["IdentityFile"] == f'"{folder / control.KEY}"' and options["HostKeyAlias"] == "192.0.2.70"
        assert options["UserKnownHostsFile"] == f'"{folder / "known_hosts"}"'
        assert options["StrictHostKeyChecking"] == "yes"
        assert (options["GlobalKnownHostsFile"], options["ForwardAgent"], options["ClearAllForwardings"]) == (
            "none",
            "no",
            "yes",
        )
        assert words[-4:] == ["-p", "22", f"{names.BOOTSTRAP}@192.0.2.70", shlex.join([*control.SUDO, control.STUB])]
        sent = json.loads((tmp_path / "ssh" / "stdin").read_text())
        assert sent["files"] == {name: (REPO / "lib" / "claude_vm" / name).read_text() for name in control.SENT}
        assert sent["request"] == {
            "version": "v1.0.0",
            "repository": ORIGIN,
            "signers": SIGNERS,
            "name": "control.tail0123.ts.net",
            "agents": control.BRIDGE,
            "address": "192.0.2.70",
        }
        busy = {"ok": False, "said": "Another request to the updater is under way: ask again when it has ended."}
        with pytest.raises(control.Refused) as caught:
            installed({**busy, "busy": True})
        assert str(caught.value) == control.INSTALL_BUSY.format(said=busy["said"])
        # A refusal a run again meets again says what was made stays, and no more (review 560's L1).
        refused = {"ok": False, "said": "v1.0.0's tag is signed by no key of the signers given."}
        with pytest.raises(control.Refused) as caught:
            installed(refused)
        assert str(caught.value) == control.INSTALL_REFUSED.format(said=refused["said"])
        assert str(caught.value).endswith("What was made stays")
        with pytest.raises(control.Refused) as caught:
            installed(None, 255, "ssh: connect to host 192.0.2.70 port 22: Connection refused\n")
        why = "ssh: connect to host 192.0.2.70 port 22: Connection refused"
        assert str(caught.value) == control.INSTALL_LOST.format(why=why)
        # Review 687's H5 and H6: control --on's plan, of no host, at its machine's port, the updater asked for OWN;
        # the hand-over's steps at that port too.
        plan = dataclasses.replace(plan, host="", port=2222)
        assert installed(INSTALLED) == INSTALLED["said"]
        assert json.loads((tmp_path / "ssh" / "argv.json").read_text())[-4:-2] == ["-p", "2222"]
        assert json.loads((tmp_path / "ssh" / "stdin").read_text())["request"][updater.OWN] == "yes"
        _ssh(tmp_path / "ssh", engine_guard, {"ok": True, "said": "Handed."}, 0, "")
        asyncio.run(control.handed(job, folder, plan, handover.HAND, {"name": "n"}, most=60.0))
        assert json.loads((tmp_path / "ssh" / "argv.json").read_text())[-4:-2] == ["-p", "2222"]
    finally:
        jobs.drop(job)


def test_a_plan_s_port_is_kept_in_its_record_where_it_is_not_ssh_s_own_and_another_port_is_another_plan(
    tmp_path: Path,
) -> None:
    """Review 687's H5: control --on's machine's port, as the person's ssh resolves it, kept in the record (Plan.kept)
    where it is not PORT, read back, and a run at another port refused as another plan (Differs)."""
    folder = tmp_path / "state"
    plan = control.Plan("", "", 0, "", "", "", "ctl", "192.0.2.9/32", "", "", False, 2222)
    assert plan.kept["port"] == 2222 and "port" not in dataclasses.replace(plan, port=control.PORT).kept
    assert control.prepared(folder, plan) is None
    control._record(folder, plan, 0)
    assert control.recorded(folder)["port"] == 2222 and control.prepared(folder, plan)["port"] == 2222
    with pytest.raises(control.Differs):
        control.prepared(folder, dataclasses.replace(plan, port=control.PORT))


@pytest.mark.parametrize("own", [False, True])
def test_step_4_s_ssh_takes_the_route_s_words_after_its_own_and_the_person_s_configuration_for_their_jump_alone(
    tmp_path: Path, own: bool
) -> None:
    """Through the host, the hop's ProxyCommand to the control VM's address; with a jump of the person's own, that jump,
    their ssh configuration read for it (routes.way): each after the bootstrap key, the pin and no forwarding, which ssh
    takes first (review 560's H1)."""
    words = ("-o", "ProxyJump=jump.invalid") if own else ("-o", "ProxyCommand=ssh -W %h:%p root@192.0.2.1")
    plain = control.argv(tmp_path, "192.0.2.70")
    routed = control.argv(tmp_path, "192.0.2.70", routes.Way(words, own), "/opt/ssh/bin/ssh")
    assert plain[:3] == [control.SSH, "-F", "none"] and plain[-4:-2] == ["-p", "22"]
    kept = plain[3:] if own else plain[1:]
    # The ssh_executable a run takes, and its port named, as every other connection to a VM (review 563's L2).
    assert routed == ["/opt/ssh/bin/ssh", *kept[:-4], *words, *kept[-4:]]


def test_the_stub_writes_what_it_is_sent_runs_the_updater_it_was_sent_on_the_request_and_leaves_nothing(
    tmp_path: Path,
) -> None:
    """STUB as root runs it on the control VM: the files written in a folder of its own, the updater run there by the
    same Python, isolated and with no site, with FIRST and the request on its standard input, its answer said, and the
    folder removed."""
    updater = (
        "import json, os, sys\n"
        "here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n"
        "names = open(os.path.join(here, 'names.py')).read()\n"
        "flags = [sys.flags.isolated, sys.flags.no_site]\n"
        "print(json.dumps({'argv': sys.argv[1:], 'request': json.load(sys.stdin), 'names': names, 'flags': flags}))\n"
    )
    request = {"version": "v1.0.0", "address": "192.0.2.70"}
    given = {"files": {"control/names.py": "BOOTSTRAP = 'aw-bootstrap'\n", "control/updater/updater.py": updater}}
    (tmp_path / "tmp").mkdir()
    done = subprocess.run(
        [sys.executable, "-I", "-S", "-c", control.STUB],
        input=json.dumps({**given, "request": request}).encode(),
        capture_output=True,
        env={"PATH": "/usr/bin:/bin", "TMPDIR": str(tmp_path / "tmp"), "GIT_CONFIG_NOSYSTEM": "1"},
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {
        "argv": ["first"],
        "request": request,
        "names": "BOOTSTRAP = 'aw-bootstrap'\n",
        "flags": [1, 1],
    }
    assert list((tmp_path / "tmp").iterdir()) == []
    # A request it cannot run on fails, and its folder goes all the same (review 560's P7).
    failed = subprocess.run(
        [sys.executable, "-I", "-S", "-c", control.STUB],
        input=json.dumps(given).encode(),
        capture_output=True,
        env={"PATH": "/usr/bin:/bin", "TMPDIR": str(tmp_path / "tmp"), "GIT_CONFIG_NOSYSTEM": "1"},
        timeout=60,
        check=False,
    )
    assert failed.returncode != 0 and b"KeyError" in failed.stderr
    assert list((tmp_path / "tmp").iterdir()) == []


# §16.11
RESTORED = {
    "ok": True,
    "said": "The export's key holder's store is opened by its passphrase, and the service's store is the export's.",
    "made": False,
    "slot": None,
    "public": {"probe_key": None, "fleet_ssh_key": FLEET_KEY},
    "imported": True,
}
LOGIN = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD), "(yes/no)": "yes"}
REBUILT_AT = {"address": "192.0.2.66/24", "gateway": "192.0.2.1"}
OLDER_LIST = b"{}\n"


def _lost(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, two=None, listing: bytes = OLDER_LIST
) -> tuple[Path, Path, object]:
    """A controller handed over at tmp_path/first (over host and two, where given), its control VM then stopped, its
    computer's folder, fleet and vault key copied into tmp_path/again, and an export of a controller that holds this
    computer's device and the fleet's folder whose record names it (card L78) with a list older than this computer's,
    naming no machine this one does not, which the rebuild would hold on its list (card L98) (listing, else), sealed
    to its key to the saves: the client folder, the export and the key."""
    from test_control_restore import _store

    status, _ = _control(host, pki, tmp_path / "first", monkeypatch, LOGIN, engine_guard, two=two, **REBUILT_AT)
    assert status == 0
    _copied(tmp_path / "first", tmp_path / "again")
    folder = tmp_path / "again" / "state" / "controller"
    _pve(host[0], "POST", f"nodes/{NODE}/qemu/{control.recorded(folder)['vmid']}/status/stop")
    key = client_saves.key_of((folder / client_saves.KEY).read_bytes())
    device = json.loads((folder / client_state.FILE).read_text())["device"]
    store = asyncio.run(_store(tmp_path / "old", device))
    document = '{"format": 1, "slots": {}, "secrets": {}}\n'
    held = record.read(_home(tmp_path / "again"))
    assert held is not None
    fleet = {record.FILE: record.text(held).encode(), "machines.yml": listing}
    plain = exporting.archive(export.packed(store), document, exporting.head(store), 1_800_000_000.0, folder=fleet)
    sealed_to = (str(key.to_public()),)  # type: ignore[attr-defined]
    (tmp_path / "controller.age").write_bytes(exporting.sealed(plain, sealed_to))
    return folder, tmp_path / "controller.age", key


def test_a_lost_controller_is_rebuilt_from_its_export_on_a_new_control_vm_that_takes_its_name_back(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """The old controller is asked once whether it answers; the plan says the export and the old control VM, stopped,
    which is set not to start at boot and nothing else; a new control VM is made, the old one's pin dropped; the
    restore step sends the export's document and packed store after its line, with this computer's device, its key to
    the saves (card L73) and the status reads' token alone, the host's token being the export's; the tailnet must give
    the old name back; no computer, passkey, approver or saves step is sent; this computer's agents are pinned again;
    the fleet's record and the pool's mark name the same controller, and the finished record keeps no rebuild, so the
    same export again asks the controller first; the sentence asks the review's end here and GitHub's sign-in again."""
    base, _ = host
    folder, made, key = _lost(host, pki, tmp_path, monkeypatch, engine_guard)
    capsys.readouterr()
    old, controller = control.recorded(folder), _fleet(tmp_path / "again")[0]
    before = _config(base, old["vmid"])
    agent = folder / client_state.AGENTS / "agent1"
    agent.mkdir(parents=True)
    (agent / client_state.KNOWN_HOSTS).write_text("the lost control VM's host key\n")
    full = json.loads((folder / client_state.FILE).read_text())["address"]
    asked_old: list[str] = []
    monkeypatch.setattr(rebuilt, "answering", lambda client, _dir: bool(asked_old.append(client.controller)))

    def ensured(_folder: Path) -> str:
        raise AssertionError("review 698's L3: a rebuild sends the key that opened its export, never one ensured makes")

    monkeypatch.setattr(client_saves, "ensured", ensured)
    steps = {"restore": [RESTORED]}
    status, asked = _control(
        host, pki, tmp_path / "again", monkeypatch, LOGIN, engine_guard, steps=steps, rebuild=str(made), **REBUILT_AT
    )
    said = capsys.readouterr()
    out = said.out
    assert status == 0, said.err
    ssh, kept = tmp_path / "again" / "ssh", control.recorded(folder)
    found = restore.opened(made.read_bytes(), [Secret(str(key))])
    line, _, tail = (ssh / "restore.bin").read_bytes().partition(b"\n")
    request = json.loads(line)
    [tailnet] = [json.loads(each["stdin"]) for each in _calls(ssh, "tailnet")]
    assert status == 0 and asked_old == [controller], out
    assert rebuilt.asked(controller, str(made), found) in _yes(asked)
    assert on.SECOND not in _yes(asked) and on.PERSON in _yes(asked), "review 628's M1: a rebuild says its own words"
    assert rebuilt.OLD_KEPT.format(vmid=old["vmid"], host="pve") in _yes(asked)
    after = _config(base, old["vmid"])
    assert (after.pop("onboot"), before.pop("onboot"), after.pop("digest") != before.pop("digest")) == (0, 1, True)
    assert after == before and after["protection"] == "1"
    assert [step for step in ("store", "computer", "passkey", "approvers", "saves") if _calls(ssh, step)] == []
    stored = len(found.document) + len(found.packed)
    assert tail[:stored] == found.document + found.packed and request["digest"] == found.digest
    assert export.folder_read(tail[stored:]) == found.folder and request["fleet"] == len(tail) - stored
    assert (request["seq"], request["hash"], request["passphrase"]) == (found.seq, found.hashed, STORE_PASSPHRASE)
    assert list(request["secrets"]) == ["audit_token@pve"] and request["device"] == client_state_device(folder)
    assert request["controller"] == controller, "card L72: the ID the restore keeps, which the pool's mark names"
    recipient = str(key.to_public())  # type: ignore[attr-defined]
    assert request["computer"] == recipient, "card L73: the computer that rebuilt it is kept for the hand-back"
    assert (agent / client_state.KNOWN_HOSTS).read_bytes() == (folder / client_state.KNOWN_HOSTS).read_bytes()
    assert {"rebuild", "handing", "old"} & kept.keys() == set()
    older = hashlib.sha256(OLDER_LIST).hexdigest()
    assert kept["imported_machines"] == older != control._listed_digest(_home(tmp_path / "again")), "review 714's M2"
    assert (tailnet[handover.FREED], tailnet["hostname"]) == (full, full.partition(".")[0])
    assert kept["vmid"] != old["vmid"] and not (folder / control.KEY).exists()
    assert _fleet(tmp_path / "again") == (controller, None)
    assert mark.parse(_comment(base)).controller == controller
    assert _own(out).startswith(f"The controller {controller} is rebuilt") and "GitHub" in out, out
    assert "aw control reviewed" in out
    left = _next_steps(out)
    assert "end the review here with aw control reviewed." in left and rebuilt.SIGNED_OUT in left, out
    asked_old.clear()
    monkeypatch.setattr(rebuilt, "answering", lambda client, _dir: not asked_old.append(client.controller))
    again = {"rebuild": str(made), **REBUILT_AT}
    status, _ = _control(host, pki, tmp_path / "again", monkeypatch, LOGIN, engine_guard, steps=steps, **again)
    assert status == control.EXITS["refused"] and asked_old == [controller]
    assert capsys.readouterr().err.strip() == rebuilt.ANSWERS.format(controller=controller, address=full)


HERE_LIST = "".join(f"{name}:\n  address: 192.0.2.4{at}\n  user: me\n" for at, name in enumerate(("pi", "box", "cat")))
EXPORT_LIST = HERE_LIST + "far:\n  address: 192.0.2.49\n  user: me\n"


def test_a_rebuild_that_lists_adopted_machines_finishes_on_its_run_again_and_is_rebuilt_or_taken_over_once_lost(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Card L99a (review 743's H1, probes P1 and P2): a rebuild stopped once its last step has listed the adopted
    machines finishes on its run again, the list standing; the controller lost again while one is owed is rebuilt
    again, which lists it again, and the take-over and the retire plan past the list, whose record drops it. Review
    745's L2: one with no terminal is refused NO_SCREEN, the list standing; L3: one machine is said as one."""
    from claude_vm.control import retire, take_over

    _, made, _ = _lost(host, pki, tmp_path, monkeypatch, engine_guard)
    again, third, fourth = tmp_path / "again", tmp_path / "third", tmp_path / "fourth"
    controller = _fleet(again)[0]
    (paths.fleet_dir(_home(again)) / fleet_machines.FILE).write_text("pi:\n  address: 192.0.2.40\n  user: me\n")
    monkeypatch.setattr(rebuilt, "answering", lambda _client, _dir: False)
    forget, stops = control.forget_key, [True]

    def stopping(at: Path) -> None:
        if stops:
            stops.pop()
            raise control.Refused("error: review 743's probe P2: stopped once the machines are listed")
        forget(at)

    def owed(at: Path) -> tuple[str, record.HandingOver | None]:
        found = record.read(_home(at))
        assert found is not None
        return found.controller, found.handing_over

    monkeypatch.setattr(control, "forget_key", stopping)
    steps, at = {"restore": [RESTORED]}, {"rebuild": str(made), **REBUILT_AT}
    first, _ = _control(host, pki, again, monkeypatch, LOGIN, engine_guard, steps=steps, **at)
    said = capsys.readouterr()
    listed = (controller, record.HandingOver(controller, ("pi",)))
    assert first == control.EXITS["failed"] and owed(again) == listed, said.err
    piped = tmp_path / "piped"
    _copied(again, piped)
    refused, _ = _control(host, pki, piped, monkeypatch, LOGIN, engine_guard, steps=steps, piped=True, **at)
    assert (refused, capsys.readouterr().err.strip()) == (control.EXITS["refused"], control.NO_SCREEN)
    _copied(again, third)
    finished, _ = _control(host, pki, third, monkeypatch, LOGIN, engine_guard, steps=steps, **at)
    said = capsys.readouterr()
    kept = control.recorded(third / "state" / "controller")
    assert finished == 0 and owed(third) == listed and {"rebuild", "handing", "old"} & kept.keys() == set(), said.err
    _pve(host[0], "POST", f"nodes/{NODE}/qemu/{kept['vmid']}/status/stop")
    _copied(third, fourth)
    rebuilt_again, _ = _control(host, pki, fourth, monkeypatch, LOGIN, engine_guard, steps=steps, **at)
    said = capsys.readouterr()
    assert rebuilt_again == 0 and owed(fourth) == listed, said.err
    one = control.REVIEWED_PROVES_ONE.format(names="pi")
    assert one in " ".join(_next_steps(said.out).split()), said.out
    assert control.recorded(fourth / "state" / "controller")["vmid"] != kept["vmid"]
    plan = take_over.planned(_home(fourth))
    assert (plan.controller, plan.vms, plan.stage) == (controller, (), retire.FRESH)
    try:
        retire.planned(_home(fourth), lambda: ())
    except retire.Refused as refused:
        assert "handing the fleet over" not in str(refused), refused
    retire._recorded(_home(fourth), plan)
    assert owed(fourth) == (record.NONE, None)


def test_a_rebuilt_controller_names_each_adopted_machine_and_its_review_s_end_proves_each_again_from_this_computer(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Card L99a (review 738's M1, review 743's M1, M2, L5): no export carries an adopted machine's host key and a
    rebuilt controller's review admits no job, so the plan says each is proved again, the last step lists each this
    computer's machines.yml lists and names one only the export's does with what to do; control before the review
    names control reviewed, and control reviewed proves each, its key filed, names one it does not reach, a stop
    leaving the rest listed; a run again finishes, taking nothing; machines.yml is never sent, being the export's.
    Review 745: a second reviewed names control (L4); the review's end holds a wider file for its approval (L9); THEIRS
    names the deploy that files a key (L6); the take runs as the record kept it (L7). Card L98: far, only the export's,
    stays on the list and the controller's copy, a narrower file unsent, until listed here, then proved; once a run
    sees it listed here it is this computer's, so never reached and taken out, it leaves as UNLISTED_NOW (review 748's
    H1)."""
    from claude_vm.cli import status_pool
    from claude_vm.control.client import handing, transport
    from claude_vm.control.job import prove
    from claude_vm.control.keys import relay
    from claude_vm.control.service import api, controls
    from claude_vm.guest import marker

    again = tmp_path / "again"
    _, export_file, _ = _lost(host, pki, tmp_path, monkeypatch, engine_guard, listing=EXPORT_LIST.encode())
    capsys.readouterr()
    every, whole = ("pi", "box", "cat"), ("pi", "box", "cat", "far")
    controller, fleet_id = _fleet(again)[0], record.read(_home(again)).fleet  # type: ignore[union-attr]
    (paths.fleet_dir(_home(again)) / fleet_machines.FILE).write_text(HERE_LIST)
    day, person = datetime.date(2026, 12, 1), "ssh-ed25519 AAAAperson me@laptop"
    data = {name: marker.render(name, day, fleet_id, controller=controller) for name in whole}

    def host_key(fill: int) -> str:
        blob = struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", 32) + bytes([fill]) * 32
        return f"ssh-ed25519 {base64.b64encode(blob).decode()}"

    hosts, lines = {name: host_key(at) for at, name in enumerate(whole)}, [person, f"{FLEET_KEY} agent-warehouse"]
    made = {name: _Adopted(name, data[name], list(lines), held=(hosts[name],)) for name in whole}
    by_identity = {runner.listed_identity(name): name for name in whole}
    made["pi"].shut = made["box"].stops = True
    filed, over, reached, reviews = tmp_path / "key-holder" / "known_hosts", control.adopted_over, [], []
    filed.parent.mkdir()
    review = transport.Answered(api.REVIEW, "a device is answered only for that review", {})
    unowed: list[bool] = []
    sent: list[str] = []
    held_for: list[bool] = []

    async def unasked(*given, **named):
        reached.append(given)
        return control.EXITS["failed"], ""

    def ran(kind, params, *rest):
        if not reviews:
            raise handing.Reviewing(transport.told(review))
        ended = stood(kind, params, *rest)
        if kind == names.SCAN_MACHINE:
            return ({"kind": prove.SCANNED, "data": {prove.KEYS: [hosts[by_identity[str(params[prove.MACHINE])]]]}},)
        if kind == names.PROVE_MACHINE and not isinstance(ended, str):
            relay.file(filed, str(params[prove.MACHINE]), str(params[prove.KEY]))
        return ended

    class Reviewed:
        def call(self, method: str, params: dict[str, object]) -> object:
            reviews.append(method)
            if method == later.ENDED_REVIEW and unowed:
                raise transport.Answered(controls.NONE_OWED, "no review of the devices is owed", {})
            if method == controls.LISTED:
                sent.append(str(params["text"]))
                if held_for:
                    facts = {later.APPROVAL: "a1", "link": "https://controller.example/a1"}
                    raise transport.Answered(later.REQUIRED, "a person approves it", facts)
                return {"digest": hashlib.sha256(str(params["text"]).encode()).hexdigest(), "listed": True}
            return {}

        def end(self) -> None:
            pass

        def close(self) -> None:
            pass

    def listed(at: Path) -> record.HandingOver | None:
        found = record.read(_home(at))
        assert found is not None
        return found.handing_over

    def unfiled(name: str) -> str:
        known = tmp_path / "status-known"
        known.write_text("".join(f"{line}\n" for line in relay.known(filed)))
        row = {"name": name, "identity": runner.listed_identity(name), "user": "me", "reach": {}, "vm": {}}
        given = {"home": _home(again), "known_hosts": known, "machines": [row], "refused": "", "own": True}
        return status_pool.Listed(given).listed()[0]["refused"]

    def run(at: Path, **values: object) -> tuple[int, str, str]:
        monkeypatch.setattr(dispatch, "_home", lambda *_: _home(at))
        status = dispatch.dispatch(REPO, VERBS["control"], before.RunWords(), values, environ=dict(os.environ))
        said = capsys.readouterr()
        return status, said.out, said.err

    monkeypatch.setattr(control, "adopted_over", unasked)
    monkeypatch.setattr(rebuilt, "answering", lambda _client, _dir: False)
    steps, at = {"restore": [RESTORED]}, {"rebuild": str(export_file), **REBUILT_AT}
    status, questions = _control(host, pki, again, monkeypatch, LOGIN, engine_guard, steps=steps, **at)
    said = capsys.readouterr()
    assert status == 0 and reached == [], said.err
    assert on.REPROVED in _yes(questions) and on.UNREACHED not in _yes(questions)
    assert listed(again) == record.HandingOver(controller, (*every, "far"))
    assert "aw control reviewed ends the review and goes on to prove each again from here" in said.out, said.out
    theirs = "The adopted machine far is on the export's machines.yml but not on this computer's"
    left = _next_steps(said.out)
    assert theirs in " ".join(said.out.split()) and theirs in left, said.out
    assert "That run then goes on to prove the adopted machines pi, box, cat again from here." in left, left
    assert "and aw deploy far at a terminal files its key before aw control run again proves it" in left, left
    assert "then goes on to prove it where this computer holds its host key, else names it" in left, left
    assert unfiled("box") == status_pool.UNFILED.format(name="box")
    third, fourth, fifth = tmp_path / "third", tmp_path / "fourth", tmp_path / "fifth"
    _copied(again, third)
    (paths.fleet_dir(_home(third)) / fleet_machines.FILE).write_text(EXPORT_LIST)
    monkeypatch.setattr(control, "adopted_over", over)
    real_read, real_relisted = client_state.read, control._relisted
    asked, stood = _adopting(monkeypatch, made), handing.ran
    monkeypatch.setattr(client_state, "read", real_read)
    monkeypatch.setattr(control, "_relisted", real_relisted)
    monkeypatch.setattr(handing, "ran", ran)
    monkeypatch.setattr(transport, "connect", lambda *_: Reviewed())
    status, out, err = run(third)
    assert status == control.EXITS["failed"] and asked == [] and listed(third) == listed(again), err
    assert "that computer ends it with aw control reviewed" in err and "cannot reach it at the address" not in err, err
    _copied(third, fourth)
    status, out, err = run(fourth, word="reviewed")
    assert status == control.EXITS["failed"] and reviews == [later.ENDED_REVIEW] and not _calls(fourth / "ssh", "hand")
    assert later.REVIEW_ENDED.format(controller=controller) in out, out
    proved = [(names.PROVE_MACHINE, "pi"), (names.PROVE_MACHINE, "box")]
    assert asked == [(names.SCAN_MACHINE, name) for name in whole] + proved, asked
    assert listed(fourth) == record.HandingOver(controller, ("pi", "cat", "far")), err
    assert "Still to hand over, on this computer's record's list: pi, cat, far. aw control run again" in err, err
    assert control.ADOPTED_STOPPED.format(name="cat") in err
    assert (unfiled("box"), unfiled("pi")) == ("", status_pool.UNFILED.format(name="pi"))
    second, scanned = tmp_path / "second", len(asked)
    _copied(fourth, second)
    unowed.append(True)
    status, out, err = run(second, word="reviewed")
    unowed.clear()
    assert status == control.EXITS["refused"] and reviews == [later.ENDED_REVIEW] * 2 and len(asked) == scanned, err
    still = later.UNOWED_LISTED.format(names="pi, cat, far", control="aw control")
    assert "no review of the devices is owed" in err and still in " ".join(err.split()), err
    made["pi"].shut = made["box"].stops = False
    _copied(fourth, fifth)
    status, out, err = run(fifth)
    assert status == 0 and [unfiled(name) for name in whole] == ["", "", "", ""], err
    assert listed(fifth) is None and reviews == [later.ENDED_REVIEW] * 2
    assert control.HANDED_WHOLE in out and control.LISTED_WHOLE not in out, out
    assert taken.UNIMPORTED.split(",")[0] not in out + err and control.LISTED_SENT not in out + err and sent == []
    assert [made[name].data for name in whole] == [data[name] for name in whole]
    narrow, wide = tmp_path / "narrow", tmp_path / "wide"
    for fork, text, start in ((narrow, HERE_LIST, again), (wide, EXPORT_LIST + "  repos: [app]\n", third)):
        _copied(start, fork)
        (paths.fleet_dir(_home(fork)) / fleet_machines.FILE).write_text(text)
    status, out, err = run(narrow, word="reviewed")
    kept = control.LISTED_KEPT_ONE.format(names="far", control="aw control")
    assert status == control.EXITS["failed"] and sent == [] and kept in " ".join((out + err).split()), out + err
    assert listed(narrow) == record.HandingOver(controller, ("far",)), err
    bare = tmp_path / "bare"
    _copied(narrow, bare)
    (paths.fleet_dir(_home(bare)) / fleet_machines.FILE).write_text("{}\n")
    status, out, err = run(bare)
    assert status == control.EXITS["failed"] and sent == [] and kept in " ".join(err.split()), out + err
    assert listed(bare) == record.HandingOver(controller, ("far",)), err
    added = tmp_path / "added"
    _copied(narrow, added)
    (paths.fleet_dir(_home(added)) / fleet_machines.FILE).write_text(EXPORT_LIST)
    status, out, err = run(added)
    assert status == 0 and listed(added) is None and sent == [] and control.HANDED_WHOLE in out, out + err
    assert control._waiting(_home(added)) == () and control.recorded(client_state.folder(_home(added)))["theirs"] == []
    lost = tmp_path / "lost"
    _copied(fourth, lost)
    made["far"].gone = True
    status, out, err = run(lost)
    assert status == control.EXITS["failed"] and listed(lost) == record.HandingOver(controller, ("far",)), out + err
    assert control.recorded(client_state.folder(_home(lost)))["theirs"] == [] and sent == [], out + err
    out_here = tmp_path / "out-here"
    _copied(lost, out_here)
    (paths.fleet_dir(_home(out_here)) / fleet_machines.FILE).write_text(HERE_LIST)
    status, out, err = run(out_here)
    unlisted = "far: machines.yml lists it no longer, so it is taken off the hand-over's list"
    assert status == 0 and listed(out_here) is None and sent == [HERE_LIST] and unlisted in out + err, out + err
    sent.clear()
    held_for.append(True)
    status, out, err = run(wide, word="reviewed")
    assert status == control.EXITS["failed"] and sent == [EXPORT_LIST + "  repos: [app]\n"], out + err
    assert "which waits for a person's approval (a1): approve it at" in " ".join(err.split()), err
    assert listed(wide) == listed(third), err


def test_a_machine_only_the_export_lists_is_named_only_in_a_machine_name_s_form(tmp_path: Path) -> None:
    """Review 745's L5 (probe PC): a name of the export's machines.yml outside a machine name's form, control
    characters among them, is never said by THEIRS; one in that form is, one this computer lists left out."""
    home = _home(tmp_path)
    paths.fleet_dir(home).mkdir(parents=True, exist_ok=True)
    text = '"\\e[2Jfar":\n  address: 192.0.2.49\n  user: me\nnear:\n  address: 192.0.2.48\n  user: me\n'
    text += "pi:\n  address: 192.0.2.40\n  user: me\n"
    assert control._theirs(home, {fleet_machines.FILE: text.encode()}, ("PI",)) == ("near",)


def client_state_device(folder: Path) -> str:
    return json.loads((folder / client_state.FILE).read_text())["device"]


def test_a_rebuild_beside_its_old_control_vm_running_is_refused_after_the_login_with_nothing_made(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    base, _ = host
    folder, made, _ = _lost(host, pki, tmp_path, monkeypatch, engine_guard)
    old = control.recorded(folder)
    _pve(base, "POST", f"nodes/{NODE}/qemu/{old['vmid']}/status/start")
    capsys.readouterr()
    monkeypatch.setattr(rebuilt, "answering", lambda _client, _dir: False)
    guests = _guests(base)
    again = {"rebuild": str(made), **REBUILT_AT}
    status, asked = _control(host, pki, tmp_path / "again", monkeypatch, LOGIN, engine_guard, **again)
    err = capsys.readouterr().err.strip()
    assert status == control.EXITS["refused"] and not any(text.endswith("Make it? (yes/no)") for text in asked)
    assert err == rebuilt.OLD_RUNS.format(vmid=old["vmid"], node=NODE, host="pve")
    assert _guests(base) == guests and control.recorded(folder) == old
    assert _config(base, old["vmid"])["onboot"] == 1


def test_a_rebuild_beside_a_controller_that_answers_is_refused_before_anything_is_asked_or_made(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    folder, made, _ = _lost(host, pki, tmp_path, monkeypatch, engine_guard)
    capsys.readouterr()
    old, controller = control.recorded(folder), _fleet(tmp_path / "again")[0]
    address = json.loads((folder / client_state.FILE).read_text())["address"]
    monkeypatch.setattr(rebuilt, "answering", lambda _client, _dir: True)
    again = {"rebuild": str(made), **REBUILT_AT}
    status, asked = _control(host, pki, tmp_path / "again", monkeypatch, LOGIN, engine_guard, **again)
    err = capsys.readouterr().err.strip()
    assert status == control.EXITS["refused"] and asked == []
    assert err == rebuilt.ANSWERS.format(controller=controller, address=address)
    assert _calls(tmp_path / "again" / "ssh", "stub") == [] and control.recorded(folder) == old


@pytest.mark.parametrize("stop", ["restore", "name", "hand"])
def test_a_rebuild_stopped_at_a_step_is_finished_by_a_run_again_that_never_asks_the_old_controller_again(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys, stop
) -> None:
    """The restore's, the name's or the last step's ssh lost ends the run; a run again with the same export makes no
    other control VM, asks no one whether the old controller answers, and finishes, the last step alone where it was
    sent before (the record marked handing)."""
    folder, made, _ = _lost(host, pki, tmp_path, monkeypatch, engine_guard)
    controller = _fleet(tmp_path / "again")[0]
    monkeypatch.setattr(rebuilt, "answering", lambda _client, _dir: False)
    steps = {"restore": [RESTORED], stop: [LOST]} if stop != "restore" else {"restore": [LOST]}
    again = {"rebuild": str(made), **REBUILT_AT}
    status, _ = _control(host, pki, tmp_path / "again", monkeypatch, LOGIN, engine_guard, steps=steps, **again)
    capsys.readouterr()
    vmid = control.recorded(folder)["vmid"]

    def never(_client: object, _dir: object) -> bool:
        raise AssertionError("the old controller was asked again")

    monkeypatch.setattr(rebuilt, "answering", never)
    _copied(tmp_path / "again", tmp_path / "third")
    steps = {"restore": [RESTORED]}
    finished, _ = _control(host, pki, tmp_path / "third", monkeypatch, LOGIN, engine_guard, steps=steps, **again)
    said = capsys.readouterr()
    assert status == control.EXITS["failed"] and finished == 0, said.err
    third = tmp_path / "third" / "state" / "controller"
    assert control.recorded(third)["vmid"] == vmid and _fleet(tmp_path / "third") == (controller, None)
    assert len(_calls(tmp_path / "third" / "ssh", "restore")) == (0 if stop == "hand" else 1)


@pytest.mark.parametrize("end", ["no", "refused", "stopped"])
def test_a_rebuild_planned_again_and_ended_before_its_yes_took_keeps_its_record_for_a_rebuild_again(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys, end
) -> None:
    """Review 664's H1 (probe P1): a rebuild stopped before its clone, run again with --no-tpm and a yes to drop its
    plan, then ended at a no, a refusal after its yes or a stop: its record kept whole (its old control VM and the
    rebuild's digest), so the rebuild run again as planned finishes."""
    folder, made, _ = _lost(host, pki, tmp_path, monkeypatch, engine_guard)
    monkeypatch.setattr(rebuilt, "answering", lambda _client, _dir: False)
    real_made, real_unbooted = control.made, rebuilt.unbooted

    def unmade(*_args, **_kwargs):
        raise control.Refused("error: review 664's probe: stopped before the clone")

    monkeypatch.setattr(control, "made", unmade)
    again = {"rebuild": str(made), **REBUILT_AT}
    first, _ = _control(host, pki, tmp_path / "again", monkeypatch, LOGIN, engine_guard, **again)
    kept = (folder / control.RECORD).read_text()
    assert first != 0 and {"old", "rebuild"} <= set(json.loads(kept)), kept

    def kept_up(*_args, **_kwargs):
        raise rebuilt.Refused("error: review 664's probe: the old control VM was not kept down")

    if end == "refused":
        monkeypatch.setattr(rebuilt, "unbooted", kept_up)
    ends = {"no": "no", "stopped": asyncio.CancelledError("stopped (test)")}
    answers = {**({"Make it? (yes/no)": ends[end]} if end in ends else {}), **LOGIN}
    second = _copied(tmp_path / "again", tmp_path / "second")
    status, asked = _control(host, pki, tmp_path / "second", monkeypatch, answers, engine_guard, no_tpm=True, **again)
    capsys.readouterr()
    assert status != 0 and [text for text in asked if "Drop the" in text] and second.read_text() == kept, asked
    monkeypatch.setattr(control, "made", real_made)
    monkeypatch.setattr(rebuilt, "unbooted", real_unbooted)
    _copied(tmp_path / "second", tmp_path / "third")
    steps = {"restore": [RESTORED]}
    finished, _ = _control(host, pki, tmp_path / "third", monkeypatch, LOGIN, engine_guard, steps=steps, **again)
    assert finished == 0, capsys.readouterr().err


def test_a_first_rebuild_whose_vmid_is_taken_before_its_clone_keeps_the_old_control_vm_for_a_run_again(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Card L64: a first rebuild whose free VMID another takes before the clone, the listing behind (the race): TAKEN,
    the record given up but for the rebuild's digest and old control VM, which plans nothing; the rebuild run again
    goes on from them, never asking the old controller again, and finishes on a VMID of its own."""
    folder, made, _ = _lost(host, pki, tmp_path, monkeypatch, engine_guard)
    monkeypatch.setattr(rebuilt, "answering", lambda _client, _dir: False)
    taken, next_id, found = [9010], access.Administrator.next_id, control._found
    monkeypatch.setattr(access.Administrator, "next_id", lambda admin: taken.pop() if taken else next_id(admin))

    def behind(admin, plan, vmid, lag, waits, say):
        return None if vmid == 9010 and not lag else found(admin, plan, vmid, lag, waits, say)

    monkeypatch.setattr(control, "_found", behind)
    again = {"rebuild": str(made), **REBUILT_AT}
    first, _ = _control(host, pki, tmp_path / "again", monkeypatch, LOGIN, engine_guard, **again)
    err = capsys.readouterr().err
    left = json.loads((folder / control.RECORD).read_text())
    assert first != 0 and "VMID 9010 was taken by another VM" in err and set(left) == {"rebuild", "old"}, err
    assert control.recorded(folder) is None and left["old"]["vmid"] != 9010

    def never(_client: object, _dir: object) -> bool:
        raise AssertionError("the old controller was asked again")

    monkeypatch.setattr(rebuilt, "answering", never)
    _copied(tmp_path / "again", tmp_path / "third")
    steps = {"restore": [RESTORED]}
    finished, _ = _control(host, pki, tmp_path / "third", monkeypatch, LOGIN, engine_guard, steps=steps, **again)
    third = control.recorded(tmp_path / "third" / "state" / "controller")
    assert finished == 0 and third is not None and third["vmid"] not in (9010, left["old"]["vmid"])


def test_a_controller_of_two_hosts_is_rebuilt_whole_its_old_vm_read_and_kept_down_on_its_own_host(
    host, two, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Card L24d: a controller handed over over two hosts, rebuilt with the second host current, so its old control
    VM is on the other: that host's administrator lacking VM.Config.Options, which the onboot write asks (CALLS_OLD,
    review 633's M2), or VM.Config.Cloudinit, which the last step's machine_keys asks there (review 635's M3), or the
    old VM running there, the rebuild is refused before the yes with nothing made; stopped,
    the plan names the other host and the old VM on it, which its own administrator sets not to start at boot; the new
    control VM is made on the current host; the restore step gives each host's own new status token; both pools' marks
    and the fleet's record name the controller."""
    folder, made, _ = _lost(host, pki, tmp_path, monkeypatch, engine_guard, two=two)
    old, controller = control.recorded(folder), _fleet(tmp_path / "again")[0]
    _pve(host[0], "POST", f"nodes/{NODE}/qemu/{old['vmid']}/status/start")
    capsys.readouterr()
    monkeypatch.setattr(rebuilt, "answering", lambda _client, _dir: False)
    guests = (_guests(host[0]), _guests(two[0]))
    again = {"rebuild": str(made), "two": two, "current_two": True, **REBUILT_AT}
    permissions, urls = access.Administrator.permissions, _signing(monkeypatch)
    for privilege in ("VM.Config.Options", "VM.Config.Cloudinit"):
        _copied(tmp_path / "again", tmp_path / privilege)
        _held_back(monkeypatch, urls, host[0], privilege)
        status, asked = _control(host, pki, tmp_path / privilege, monkeypatch, LOGIN, engine_guard, **again)
        lacked = {"who": ADMIN, "privileges": privilege, "host": "pve", "calls": control.CALLS_OLD}
        said = (status, capsys.readouterr().err.strip())
        assert said == (control.EXITS["refused"], control.LACKING.format(**lacked))
        assert not any(text.endswith("Make it? (yes/no)") for text in asked)
        monkeypatch.setattr(access.Administrator, "permissions", permissions)
    status, asked = _control(host, pki, tmp_path / "again", monkeypatch, LOGIN, engine_guard, **again)
    err = capsys.readouterr().err.strip()
    assert status == control.EXITS["refused"] and not any(text.endswith("Make it? (yes/no)") for text in asked)
    assert err == rebuilt.OLD_RUNS.format(vmid=old["vmid"], node=NODE, host="pve")
    assert (_guests(host[0]), _guests(two[0])) == guests and control.recorded(folder) == old
    _pve(host[0], "POST", f"nodes/{NODE}/qemu/{old['vmid']}/status/stop")
    before = _config(host[0], old["vmid"])
    steps = {"restore": [RESTORED]}
    _copied(tmp_path / "again", tmp_path / "third")
    folder = tmp_path / "third" / "state" / "controller"
    status, asked = _control(host, pki, tmp_path / "third", monkeypatch, LOGIN, engine_guard, steps=steps, **again)
    said = capsys.readouterr()
    assert status == 0, said.err
    yes = _yes(asked)
    assert rebuilt.OLD_KEPT.format(vmid=old["vmid"], host="pve") in yes
    assert control.OTHER_HOSTS.format(hosts="pve") in yes
    after = _config(host[0], old["vmid"])
    assert (after.pop("onboot"), before.pop("onboot"), after.pop("digest") != before.pop("digest")) == (0, 1, True)
    assert after == before
    kept = control.recorded(folder)
    assert kept["host"] == TWO and _guests(two[0]) - guests[1] == {kept["vmid"]} and _guests(host[0]) == guests[0]
    request = json.loads((tmp_path / "third" / "ssh" / "restore.bin").read_bytes().partition(b"\n")[0])
    assert sorted(request["secrets"]) == ["audit_token@pve", f"audit_token@{TWO}"]
    assert _marks(host, two) == (controller, controller) and _fleet(tmp_path / "third") == (controller, None)


@pytest.mark.parametrize("stop", ["first", "second"])
def test_a_rebuild_over_two_hosts_stopped_after_each_host_s_mark_is_finished_by_a_run_again(
    host, two, pki, tmp_path: Path, monkeypatch, engine_guard, capsys, stop
) -> None:
    """Card L24d: the rebuild's last step stopped after the first host's mark is named, or after the second's before
    the fleet's record, leaves the record handing over; a run again with the same export sends the last step alone,
    the old controller never asked again and no restore sent, signs in to both hosts and names both marks, each by
    its own administrator, the current host's first, then the record."""
    folder, made, _ = _lost(host, pki, tmp_path, monkeypatch, engine_guard, two=two)
    controller = _fleet(tmp_path / "again")[0]
    monkeypatch.setattr(rebuilt, "answering", lambda _client, _dir: False)
    real, written, recorded = outside.pool_marked, [], control._marked

    def stopping(admin, pool, named, write=True):
        written.append(write)
        if stop == "first" and write and written.count(True) == 2:
            raise control.Refused("error: the run stopped")
        return real(admin, pool, named, write)

    def unrecorded(home, named, handed, *rest):
        if stop == "second" and handed is True:
            raise control.Refused("error: the run stopped")
        return recorded(home, named, handed, *rest)

    monkeypatch.setattr(outside, "pool_marked", stopping)
    monkeypatch.setattr(control, "_marked", unrecorded)
    again = {"rebuild": str(made), "two": two, **REBUILT_AT}
    steps = {"restore": [RESTORED]}
    status, _ = _control(host, pki, tmp_path / "again", monkeypatch, LOGIN, engine_guard, steps=steps, **again)
    err = capsys.readouterr().err.strip()
    stopped = (status, err, control.recorded(folder).get("handing"))
    urls, named = _signing(monkeypatch), []

    def naming(admin, pool, named_by, write=True):
        named.append((urls.get(id(admin)), write))
        return real(admin, pool, named_by, write)

    monkeypatch.setattr(outside, "pool_marked", naming)
    monkeypatch.setattr(control, "_marked", recorded)

    def never(_client: object, _dir: object) -> bool:
        raise AssertionError("the old controller was asked again")

    monkeypatch.setattr(rebuilt, "answering", never)
    _copied(tmp_path / "again", tmp_path / "third")
    steps = {"restore": [RESTORED], "hand": [DENIED]}
    finished, _ = _control(host, pki, tmp_path / "third", monkeypatch, {}, engine_guard, steps=steps, **again)
    said = capsys.readouterr()
    assert stopped == (control.EXITS["failed"], "error: the run stopped", True)
    assert finished == 0 and _marks(host, two) == (controller, controller), said.err
    assert [each for each in named if each[1]] == [(host[0], True), (two[0], True)]
    third = tmp_path / "third" / "state" / "controller"
    assert _fleet(tmp_path / "third") == (controller, None) and _calls(tmp_path / "third" / "ssh", "restore") == []
    assert {"rebuild", "handing", "old"} & control.recorded(third).keys() == set()


def test_a_host_that_does_not_answer_is_left_behind_on_the_person_s_typed_word(
    host, two, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Review 633's H1: the host the old control VM is on answers no connection at the rebuild's sign-in. With its
    name not typed, the rebuild is refused (KEPT_BACK) with nothing made; typed, it goes on without that host: the plan
    says it (BEHIND) and its old VM as unreached (OLD_HOST), nothing is asked, made or named there, and a run again
    after a stop at the last step leaves it too, never asking of it, then drops it from the record."""
    folder, made, _ = _lost(host, pki, tmp_path, monkeypatch, engine_guard, two=two)
    old, controller = control.recorded(folder), _fleet(tmp_path / "again")[0]
    monkeypatch.setattr(rebuilt, "answering", lambda _client, _dir: False)
    guests, before, marked = (_guests(host[0]), _guests(two[0])), _config(host[0], old["vmid"]), _comment(host[0])
    again = {"rebuild": str(made), "two": two, "current_two": True, "unanswered": "pve", **REBUILT_AT}
    _copied(tmp_path / "again", tmp_path / "third")
    status, asked = _control(host, pki, tmp_path / "again", monkeypatch, LOGIN, engine_guard, **again)
    err = capsys.readouterr().err.strip()
    assert status == control.EXITS["refused"] and err.startswith("error: the host pve does not answer (")
    assert _ended(tmp_path / "again") == ("declined", 1)
    assert asked[-1].endswith(control.LEAVE) and not any(text.endswith("Make it? (yes/no)") for text in asked)
    recorded = control._marked

    def unrecorded(home, named, handed, *rest):
        if handed is True:
            raise control.Refused("error: the run stopped")
        return recorded(home, named, handed, *rest)

    monkeypatch.setattr(control, "_marked", unrecorded)
    steps = {"restore": [RESTORED]}
    left = {**LOGIN, control.LEAVE: "pve"}
    status, asked = _control(host, pki, tmp_path / "third", monkeypatch, left, engine_guard, steps=steps, **again)
    said = capsys.readouterr()
    third = tmp_path / "third" / "state" / "controller"
    assert (status, said.err.strip()) == (control.EXITS["failed"], "error: the run stopped")
    yes = _yes(asked)
    assert rebuilt.OLD_HOST.format(vmid=old["vmid"], host="pve") in yes and control.BEHIND.format(hosts="pve") in yes
    assert control.recorded(third)["behind"] == ["pve"]
    request = json.loads((tmp_path / "third" / "ssh" / "restore.bin").read_bytes().partition(b"\n")[0])
    assert sorted(request["secrets"]) == [f"audit_token@{TWO}"]
    monkeypatch.setattr(control, "_marked", recorded)
    _copied(tmp_path / "third", tmp_path / "fourth")
    finished, asked = _control(host, pki, tmp_path / "fourth", monkeypatch, {}, engine_guard, steps=steps, **again)
    said = capsys.readouterr()
    fourth = tmp_path / "fourth" / "state" / "controller"
    assert finished == 0 and not any(text.endswith(control.LEAVE) for text in asked), said.err
    assert "behind" not in control.recorded(fourth) and _fleet(tmp_path / "fourth") == (controller, None)
    assert _marks(host, two)[1] == controller and _comment(host[0]) == marked
    assert _config(host[0], old["vmid"]) == before and _guests(host[0]) == guests[0]


def _added_here(at: Path) -> Path:
    """TWO's host.yml in at's fleet, as this computer holds a host added since the hand-over (review 714's M1)."""
    added = paths.fleet_dir(_home(at)) / "hosts" / TWO / hosts.HOST_FILE
    added.parent.mkdir(parents=True)
    added.write_text("address: 192.0.2.250\napi_port: 8006\ntoken_user: aw@pve\ntoken_id: aw\n")
    return added


def test_a_rebuild_compares_the_fleet_s_hosts_with_those_the_old_controller_was_handed(
    host, two, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Review 633's M1: a controller handed over on one host, rebuilt over two. Its host now at another Proxmox under
    its kept name refuses the rebuild by name with nothing asked (REBUILD_MOVED); the host added since is said
    (REBUILD_ADDED) and refused where the vault gives no token of its own, nothing made (fleet_token's guard, which
    stands behind engine_host's opened.connect, stood in here: review 635's L1); given one, that token reaches
    the restore step beside both status tokens, and both pools' marks name the controller; a host gone since is said
    (LEFT_BEHIND)."""
    folder, made, _ = _lost(host, pki, tmp_path, monkeypatch, engine_guard)
    controller = _fleet(tmp_path / "again")[0]
    monkeypatch.setattr(rebuilt, "answering", lambda _client, _dir: False)
    for each in ("moved", "third", "fourth"):
        _copied(tmp_path / "again", tmp_path / each)
        _added_here(tmp_path / each)
    moved = control.recorded(tmp_path / "moved" / "state" / "controller")
    moved["hosts"] = [{"name": "pve", "at": "https://192.0.2.9:8006"}]
    (tmp_path / "moved" / "state" / "controller" / control.RECORD).write_text(json.dumps(moved))
    again = {"rebuild": str(made), "two": two, **REBUILT_AT}
    status, asked = _control(host, pki, tmp_path / "moved", monkeypatch, LOGIN, engine_guard, **again)
    assert (status, asked) == (control.EXITS["refused"], [])
    assert capsys.readouterr().err.strip() == control.REBUILD_MOVED.format(hosts="pve")
    guests = _guests(two[0])
    untokened = {TWO: control.Refused("error: the vault holds no token of pve-two's")}
    given = {"vault_tokens": untokened, **again}
    status, asked = _control(host, pki, tmp_path / "third", monkeypatch, LOGIN, engine_guard, **given)
    assert (status, capsys.readouterr().err.strip()) == (control.EXITS["refused"], str(untokened[TWO]))
    assert not any(text.endswith("Make it? (yes/no)") for text in asked) and _guests(two[0]) == guests
    steps, tokens = {"restore": [RESTORED]}, {TWO: "0b1c2d3e-0000-4000-8000-000000000002"}
    gone = control.recorded(tmp_path / "fourth" / "state" / "controller")
    gone["hosts"] += [{"name": "pve-gone", "at": "https://192.0.2.10:8006"}]
    (tmp_path / "fourth" / "state" / "controller" / control.RECORD).write_text(json.dumps(gone))
    given = {"steps": steps, "vault_tokens": tokens, **again}
    status, asked = _control(host, pki, tmp_path / "fourth", monkeypatch, LOGIN, engine_guard, **given)
    said = capsys.readouterr()
    assert status == 0, said.err
    assert control.REBUILD_ADDED.format(hosts=TWO) in _yes(asked)
    assert control.LEFT_BEHIND.format(hosts="pve-gone") in _yes(asked)
    line, _, tail = (tmp_path / "fourth" / "ssh" / "restore.bin").read_bytes().partition(b"\n")
    request = json.loads(line)
    sent = export.folder_read(tail[request["document"] + request["store"] :])
    added = paths.fleet_dir(_home(tmp_path / "fourth")) / "hosts" / TWO / hosts.HOST_FILE
    assert sent[f"hosts/{TWO}/host.yml"] == added.read_bytes(), "review 714's M1: the added host's files go too"
    assert sorted(request["secrets"]) == ["audit_token@pve", f"audit_token@{TWO}", f"token@{TWO}"]
    assert request["secrets"][f"token@{TWO}"] == tokens[TWO]
    assert _marks(host, two) == (controller, controller)


def test_a_rebuild_leaves_an_added_host_whose_files_it_cannot_read_unmarked_untokened_and_said(
    host, two, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Review 714's M1: a host added since the hand-over whose files this computer cannot read (rebuilt.added's why,
    stood in) is left behind: said in the plan (ADDED_UNREAD), never REBUILD_ADDED, its token never given and its
    pool's mark as it was, while the rebuild goes on over the host the old controller was handed."""
    _, made, _ = _lost(host, pki, tmp_path, monkeypatch, engine_guard)
    controller = _fleet(tmp_path / "again")[0]
    monkeypatch.setattr(rebuilt, "answering", lambda _client, _dir: False)
    monkeypatch.setattr(rebuilt, "added", lambda _home, hosts, _environ: ({}, {each: "probe" for each in hosts}))
    given = {"rebuild": str(made), "two": two, "steps": {"restore": [RESTORED]}, **REBUILT_AT}
    status, asked = _control(host, pki, tmp_path / "again", monkeypatch, LOGIN, engine_guard, **given)
    said = capsys.readouterr()
    assert status == 0, said.err
    assert rebuilt.ADDED_UNREAD.format(hosts=TWO, why=f"{TWO}: probe") in _yes(asked)
    assert control.REBUILD_ADDED.format(hosts=TWO) not in _yes(asked)
    request = json.loads((tmp_path / "again" / "ssh" / "restore.bin").read_bytes().partition(b"\n")[0])
    assert sorted(request["secrets"]) == ["audit_token@pve"]
    assert mark.parse(_comment(host[0])).controller == controller != mark.parse(_comment(two[0])).controller


def test_a_host_that_answers_and_refuses_is_never_left_behind(
    host, two, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Review 635's M1 and M2: at the old control VM's host, a login Proxmox refuses, a first read it refuses and a
    certificate that does not verify (Untrusted), at the login or at the first read, each refuse the rebuild before
    the yes: the host answered, so LEAVE is never asked, and nothing is made on either host."""
    _, made, _ = _lost(host, pki, tmp_path, monkeypatch, engine_guard, two=two)
    monkeypatch.setattr(rebuilt, "answering", lambda _client, _dir: False)
    guests = (_guests(host[0]), _guests(two[0]))
    again = {"rebuild": str(made), "two": two, "current_two": True, **REBUILT_AT}
    logged_in, permissions, urls = init_api._logged_in, access.Administrator.permissions, _signing(monkeypatch)
    cases = {
        "login": (ProxmoxError("authentication failure (probe)"), False),
        "read": (ProxmoxError("permission denied (probe)"), True),
        "untrusted": (Untrusted("certificate has expired", 10), False),
        "untrusted-read": (Untrusted("certificate has expired", 10), True),
    }
    failing: list[tuple[Exception, bool]] = []

    async def logging_in(url, *rest):
        if url == host[0] and not failing[0][1]:
            raise failing[0][0]
        return await logged_in(url, *rest)

    def reading(admin, path):
        if failing[0][1] and urls.get(id(admin)) == host[0]:
            raise failing[0][0]
        return permissions(admin, path)

    monkeypatch.setattr(init_api, "_logged_in", logging_in)
    monkeypatch.setattr(access.Administrator, "permissions", reading)
    for name, (error, at_read) in cases.items():
        failing[:] = [(error, at_read)]
        _copied(tmp_path / "again", tmp_path / name)
        status, asked = _control(host, pki, tmp_path / name, monkeypatch, LOGIN, engine_guard, **again)
        err = capsys.readouterr().err.strip()
        assert status != 0 and err.startswith("error: ") and str(error) in err, (name, err)
        assert not any(text.endswith((control.LEAVE, "Make it? (yes/no)")) for text in asked), name
        assert (_guests(host[0]), _guests(two[0])) == guests, name


def test_the_half_after_the_controller_answers_runs_its_last_step_where_the_fleet_has_no_proxmox_host(
    tmp_path: Path, monkeypatch
) -> None:
    """Card L60: control's half, bound to a Where with no Proxmox host (control --on's, card L20g), sends the last step
    alone to a controller a record hands over to: no host signed in or marked, the record naming it, the run done; a
    name left on the record's list that machines.yml does not list refused, never dropped (card L20g). Card L86: no
    host's sign-in said and no pool handed to the adopted machines' hand-over; cloud-init named for a VM alone."""
    home = paths.Home(tmp_path, tmp_path / "state", tmp_path / "key", "variable")
    held = record.first(record.new_id())
    record.write(home, held)
    folder, controller, full = client_state.folder(home), "ctl-1", "ctl.example.ts.net"
    marked: list[tuple[object, ...]] = []
    asked: list[tuple[str, object]] = []
    keys: list[str] = []

    async def handed(job, folder, plan, step, request, *_, **__) -> dict:
        asked.append((step, dict(request)))
        return {"said": "Handed."}

    async def adopted_over(ctx, at, named, environ, opened, *, pool, **__) -> tuple[int, str]:
        keys.append(opened().reveal())
        pools.append(pool)
        return control.EXITS["done"], ""

    pools: list[object] = []
    spoken: list[str] = []
    monkeypatch.setattr(control, "prepared", lambda *_: {"vmid": 7})
    monkeypatch.setattr(control, "client_kept", lambda _: (controller, full))
    monkeypatch.setattr(control, "client_name", lambda _: full)
    monkeypatch.setattr(control, "recorded", lambda _: {"fleet_key": MACHINE_HOST})
    monkeypatch.setattr(control, "held_key", lambda _: None)
    monkeypatch.setattr(control, "forget_key", lambda _: None)
    monkeypatch.setattr(control, "handed", handed)
    monkeypatch.setattr(control, "adopted_over", adopted_over)
    monkeypatch.setattr(control, "_marked", lambda *given: marked.append(given[1:]))
    monkeypatch.setattr(report, "say", lambda run, machine, matter, text, *_, **__: spoken.append(text))
    plan = control.Plan("", "", 0, "", "", "", "ctl", "192.0.2.9/24", "192.0.2.1", "192.0.2.1", False)
    said: list[str] = []

    async def run(noun: str = control.VM_NOUN) -> int:
        where = control.Where(home, (), {}, lambda: Secret("key"), {})
        ctx = types.SimpleNamespace(job=None, emit=lambda *_, **__: None)
        again = on.spoken("ctl", {"on": "ctl"})[1]
        half = control.Half(ctx, where, plan, folder, "ssh", {}, said, held, None, None, None, [], noun, again)
        return await control._half(half).rehanded(controller)

    assert asyncio.run(run()) == control.EXITS["done"], said
    assert asked == [(handover.HAND, {"name": full, "address": plan.ip})]
    assert marked == [(controller, False, (), MACHINE_HOST, ""), (controller, True)] and keys == ["key"]
    assert pools == [None] and not [each for each in spoken if "administrator" in each], spoken
    assert f"Handed. {control.FORGOTTEN}" in said[-1], said
    assert asyncio.run(run(on.spoken("ctl", {})[0])) == control.EXITS["done"], said
    assert f"Handed. {control.FORGOTTEN_ON}" in said[-1] and "cloud-init" not in said[-1], said
    # Card L20g: with no host, a name the record hands over that machines.yml does not list is said, never dropped.
    record.write(home, dataclasses.replace(held, handing_over=record.HandingOver(record.new_id(), ("vm-gone",))))
    assert asyncio.run(run()) == control.EXITS["failed"]
    assert said[-1] == control.UNHOSTED_LEFT_ONE.format(record=record.path(home), names="vm-gone")


ON_AT = "192.0.2.31"


def _on(host, pki, tmp_path: Path, monkeypatch, answers: dict, guard, **more) -> tuple[int, list[str]]:
    """control --on ctl.example.net run by _control at its fleet of the fake host (card L20h), and of TWO with two:
    each host's host.yml written and the fleet's home named by its variable, so that --on's own reads find the hosts
    _control's places give; the machine resolved at ON_AT, its probe and its enrolment stood in, the enrolment pinning
    a key for it (tests/unit/test_control_on.py holds the two)."""
    for name in ("pve", *([TWO] if more.get("two") else [])):
        folder = tmp_path / "fleet" / overrides.HOSTS / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "host.yml").write_text(f"address: {FIELDS.address}\ntoken_user: {FIELDS.token_user}\ntoken_id: aw\n")
    monkeypatch.setenv(paths.VARIABLE, str(tmp_path))

    async def resolving(_job, machine, _environ, _ssh):
        return on.Reached(machine, ON_AT, "me", 22)

    async def probing(*_):
        return on.Probed(types.SimpleNamespace(), None)

    async def enrolling(_ctx, _host, plan, _reached, _public, folder, _reaching):
        control.pinned(folder, plan.ip, _ed25519(7))
        return True, ""

    monkeypatch.setattr(on, "resolved", resolving)
    monkeypatch.setattr(on, "aliased", lambda *_: "")
    monkeypatch.setattr(on, "probed", probing)
    monkeypatch.setattr(on, "enrolled", enrolling)
    export = str(tmp_path / "fleet.age")
    return _control(host, pki, tmp_path, monkeypatch, answers, guard, on="ctl.example.net", export=export, **more)


@pytest.mark.parametrize("count", [1, 2])
def test_control_on_at_a_fleet_with_hosts_drives_them_as_control_does_but_for_the_vm_s_making(
    host, two, pki, tmp_path: Path, monkeypatch, engine_guard, capsys, count
) -> None:
    """Card L20h, end to end against the fake, at one host and at two (review 699's M2): each host's administrator
    signed in before the plan and held to ELSEWHERE_CALLS alone, there and at the last step (VM.Clone not held,
    passed); the plan naming the hosts (on.HOSTS); each host's read-only token made by its own administrator and the
    store given each one's two tokens; the record keeping them; each pool's mark then the fleet's record naming the
    controller; the export written once, none in the home folder (M1); the controller on the machine; logins closed."""
    urls = _signing(monkeypatch)
    _held_back(monkeypatch, urls, host[0], "VM.Clone")
    logins, closed = _logins(monkeypatch)
    made, audit = [], outside.audit_token

    def auditing(admin, user, fleet_id):
        secret = audit(admin, user, fleet_id)
        made.append((urls.get(id(admin)), secret.reveal()))
        return secret

    monkeypatch.setattr(outside, "audit_token", auditing)
    vault = {"pve": HOST_UUID, TWO: "fedcba98-7654-3210-fedc-ba9876543210"}
    # test: card L86 (review 724's L2), at one host the first join answers not joined, so the auth key is asked
    more = {"two": two, "vault_tokens": vault} if count == 2 else {"steps": {"tailnet": [UNJOINED, JOINED]}}
    status, asked = _on(host, pki, tmp_path, monkeypatch, YES, engine_guard, **more)
    said = capsys.readouterr()
    assert status == 0, said.err
    out, bases = said.out.strip().splitlines(), {"pve": host[0], TWO: two[0]}
    hosts = list(bases)[:count]
    named = json.loads((tmp_path / "state" / "controller" / client_state.FILE).read_text())["controller"]
    found = record.read(_home(tmp_path))
    assert found is not None and (found.controller, found.handing_over) == (named, None), out
    assert [mark.parse(_comment(bases[each])) for each in hosts] == [mark.Mark(found.fleet, named)] * count
    yes = next(at for at, text in enumerate(asked) if text.endswith("Install it? (yes/no)"))
    assert [text.split()[-1] for text in asked[:yes]] == ["Administrator:", "Password:"] * count
    assert on.HOSTS.format(hosts=", ".join(hosts)) in asked[yes].splitlines()
    # test: card L86, with a host the plan keeps its pool's mark, Proxmox and rebuild words
    assert on.SECOND in asked[yes].splitlines() and "or Proxmox changes" in asked[yes]
    [request] = _store_requests(tmp_path / "ssh")
    by_url = dict(made)
    tokens = {f"token@{each}": vault[each] for each in hosts}
    assert len(made) == count and request["secrets"] == {
        **tokens,
        **{f"audit_token@{each}": by_url[bases[each]] for each in hosts},
    }
    kept = control.recorded(tmp_path / "state" / "controller")
    assert kept is not None and [each["name"] for each in kept["hosts"]] == hosts
    renewed = control.EXPORT_RENEWED.split("{")[0]
    assert renewed not in said.out + said.err and list((tmp_path / "person").iterdir()) == []
    assert out[-1].startswith(f"The controller runs on ctl at {ON_AT}")
    assert len(logins) == count and _all_closed(logins, closed)
    # test: card L86 (review 722's L2), the store's passphrase, Serve's question and, at one host, the auth key's asked
    # of the machine, none of them of a control VM
    noun, line = on.spoken("ctl.example.net", {})
    for question in (control.PASSPHRASE, control.HTTPS_ASKED.format(name="ctl"), control.TAILNET_KEY):
        worded = control.worded(question, noun, line)
        seen = [each for each in asked if worded in each] or (count == 2 and question == control.TAILNET_KEY)
        assert worded != question and seen and not [each for each in asked if question in each], (worded, asked)
    # test: card L86, the machine's own words name no cloud-init, which a person's machine runs none of to write it back
    assert control.FORGOTTEN_ON in said.out and "cloud-init writes" not in said.out + said.err, said.out


@pytest.mark.parametrize("case", ["no", "left", "audit"])
def test_control_on_at_a_fleet_with_a_host_refused_before_the_yes_makes_nothing_and_closes_its_login(
    host, pki, tmp_path: Path, monkeypatch, engine_guard, capsys, case
) -> None:
    """Card L20h: the plan naming the host's VMs (HANDING_VMS) answered no, the host's login left (LEFT, its login
    named), or its token's ID the read-only token's (AUDIT_TAKEN, nothing asked): nothing recorded or marked, and every
    login closed."""
    if case == "left":
        monkeypatch.setattr(init_api, "signed_in", lambda *_a, **_k: asyncio.sleep(0))
    logins, closed = _logins(monkeypatch)
    answers = {**YES, "(yes/no)": "no"}
    fields = dataclasses.replace(FIELDS, token_id=outside.AUDIT) if case == "audit" else FIELDS
    status, asked = _on(host, pki, tmp_path, monkeypatch, answers, engine_guard, vms=("alpha",), fields=fields)
    err = capsys.readouterr().err.strip()
    said = {"no": control.LEFT, "left": control.LEFT, "audit": control.AUDIT_TAKEN}[case]
    token = f"{FIELDS.token_user}!{outside.AUDIT}"
    values = {"on": "ctl.example.net", "export": str(tmp_path / "fleet.age")}
    worded = control.worded(said.format(host="pve", token=token), *on.spoken("ctl.example.net", values), True, "ctl")
    assert (status, err) == (control.EXITS["refused"], worded) and "control again" not in err
    assert not (tmp_path / "state" / "controller" / control.RECORD).exists()
    assert mark.parse(_comment(host[0])).controller == mark.NONE
    if case == "no":
        assert control.HANDING_VMS.format(names="alpha") in asked[-1].splitlines()
        assert len(logins) == 1 and _all_closed(logins, closed)
    else:
        assert logins == [] and asked == []


def test_control_on_at_two_hosts_refused_at_the_second_before_the_yes_closes_both_logins(
    host, two, pki, tmp_path: Path, monkeypatch, engine_guard, capsys
) -> None:
    """Review 699's M2: the second host's administrator lacking Pool.Allocate, which ELSEWHERE_CALLS asks there,
    refused before the yes (LACKING) with nothing recorded or marked, both logins closed (its fault FD)."""
    urls = _signing(monkeypatch)
    _held_back(monkeypatch, urls, two[0], "Pool.Allocate")
    logins, closed = _logins(monkeypatch)
    status, asked = _on(host, pki, tmp_path, monkeypatch, YES, engine_guard, two=two)
    lacked = {"who": ADMIN, "privileges": "Pool.Allocate", "host": TWO, "calls": control.CALLS_ELSEWHERE}
    assert (status, capsys.readouterr().err.strip()) == (control.EXITS["refused"], control.LACKING.format(**lacked))
    assert [text.split()[-1] for text in asked] == ["Administrator:", "Password:"] * 2
    assert not (tmp_path / "state" / "controller" / control.RECORD).exists()
    assert [mark.parse(_comment(each[0])).controller for each in (host, two)] == [mark.NONE] * 2
    assert len(logins) == 2 and _all_closed(logins, closed)
