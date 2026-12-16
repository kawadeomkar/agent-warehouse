"""control's bootstrap at a computer, its first part (lib/claude_vm/control/bootstrap.py, card L18; §16.11): the values
to their forms, the configuration the control VM lacks, the record and the bootstrap key kept across runs, the host key
pinned once; and, against the fake Proxmox (tests/molecule/fake_pve_api.py) as an administrator, the control VM cloned
into no pool, configured, started and its host key read through its agent, a run again changing nothing, a stop at each
step finished by running again, a VMID that holds another VM refused, and no credential of the administrator's reaching
the control VM. Its handler, with no terminal, asks nothing."""

from __future__ import annotations

import dataclasses
import urllib.parse
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from harness import _pve, _pve_requests, fake_fleet
from pki import proxmox_pki

from claude_vm.control import bootstrap as control
from claude_vm.control import names
from claude_vm.pve import access, outside, pin, privileges
from claude_vm.pve.answers import ProxmoxError
from claude_vm.schema.words import VERBS
from claude_vm.secret import Secret

EACH_WORKER = {"pki", "host"}
ADMIN = "admin@pve"
# Low in entropy, so that gitleaks takes it for no key.
PASSWORD = "unit-test-administrator-password"
NODE, TEMPLATE, POOL, STORAGE = "pve", 9000, "aw-fleet", "local-lvm"
PUBLIC = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIBootstrapKeyOfTheUnitTestsOnly000000000000 aw-bootstrap"


def _plan(name: str, tpm: bool = True) -> control.Plan:
    return control.Plan(NODE, TEMPLATE, POOL, STORAGE, name, "192.0.2.20/24", "192.0.2.1", "192.0.2.1", tpm)


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    return proxmox_pki(tmp_path_factory.mktemp("pki"), key_usage=True)


@pytest.fixture(scope="module")
def host(tmp_path_factory, pki):
    directory = tmp_path_factory.mktemp("pve")
    for base in fake_fleet(directory, certificate=(pki["cert"], pki["key"])):
        _pve(base, "PUT", "fake/administrator", userid=ADMIN, password=PASSWORD)
        _pve(base, "PUT", "fake/agent-ready-after", polls=0)
        yield base, directory


def _admin(host, pki) -> access.Administrator:
    return access.login(host[0], pin.kept(pki["ca"]), ADMIN, Secret(PASSWORD), None)


def _config(base: str, vmid: int) -> dict:
    return _pve(base, "GET", f"nodes/{NODE}/qemu/{vmid}/config")["data"]


@pytest.mark.parametrize(
    ("values", "said"),
    [
        ({}, "give --address and --gateway"),
        ({"address": "192.0.2.20/24"}, "give --gateway"),
        ({"address": "192.0.2.20", "gateway": "192.0.2.1"}, "no address with its prefix's length"),
        ({"address": "192.0.2.20/32", "gateway": "192.0.2.1"}, "no address with its prefix's length"),
        ({"address": "192.0.2.20/24", "gateway": "198.51.100.1"}, "is outside 192.0.2.0/24"),
        ({"address": "192.0.2.20/24", "gateway": "gw.lan"}, "--gateway gw.lan is no IP address"),
        ({"address": "192.0.2.20/24", "gateway": "192.0.2.1", "nameserver": "dns"}, "--nameserver dns is no IP"),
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
    bare = {"scsi0": "local-lvm:vm-200-disk-0,size=8G,backup=1"}
    changes = control.wanted(plan, bare, PUBLIC)
    assert changes == {
        "ipconfig0": "ip=192.0.2.20/24,gw=192.0.2.1",
        "nameserver": "192.0.2.1",
        "ciuser": names.BOOTSTRAP,
        "onboot": "1",
        "protection": "1",
        "agent": "1",
        "sshkeys": urllib.parse.quote(PUBLIC + "\n", safe=""),
        "scsi0": "local-lvm:vm-200-disk-0,size=8G,backup=0",
        "tpmstate0": "local-lvm:1,version=v2.0",
    }
    held = {**bare, **changes, "tpmstate0": "local-lvm:vm-200-disk-1,size=4M,version=v2.0"}
    assert control.wanted(plan, held, PUBLIC) == {}
    assert "tpmstate0" not in control.wanted(_plan("c", tpm=False), bare, PUBLIC)
    with pytest.raises(control.Refused, match="has no disk"):
        control.wanted(plan, {}, PUBLIC)


def test_the_record_and_the_bootstrap_key_are_kept_across_runs(tmp_path: Path) -> None:
    folder = tmp_path / "controller"
    ids = iter([201, 202])
    assert control.prepared(folder, _plan("c"), lambda: next(ids)) == 201
    assert control.prepared(folder, _plan("c"), lambda: next(ids)) == 201
    assert (folder.stat().st_mode & 0o777, (folder / control.RECORD).stat().st_mode & 0o777) == (0o700, 0o600)
    with pytest.raises(control.Refused, match="not other on pve"):
        control.prepared(folder, _plan("other"), lambda: next(ids))
    public = control.bootstrap_key(folder)
    assert public == control.bootstrap_key(folder) and public.startswith("ssh-ed25519 ")
    assert public.endswith(f" {names.BOOTSTRAP}") and (folder / control.KEY).stat().st_mode & 0o777 == 0o600
    kept = serialization.load_ssh_private_key((folder / control.KEY).read_bytes(), None).public_key()
    assert kept.public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode() in public
    (folder / f"{control.KEY}.pub").unlink()
    assert control.bootstrap_key(folder) != public


def test_the_host_key_is_pinned_once_and_another_is_refused(tmp_path: Path) -> None:
    import base64

    blob = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + bytes(range(32))
    key = f"ssh-ed25519 {base64.b64encode(blob).decode()} root@control\n"
    other = f"ssh-ed25519 {base64.b64encode(blob[:-1] + b'x').decode()}\n"
    fingerprint = control.pinned(tmp_path, "192.0.2.20", key)
    assert (tmp_path / "known_hosts").read_text() == f"192.0.2.20 {' '.join(key.split()[:2])}\n"
    assert control.pinned(tmp_path, "192.0.2.20", key) == fingerprint
    with pytest.raises(control.Refused, match="is not the one"):
        control.pinned(tmp_path, "192.0.2.20", other)
    for said in ("", "ssh-rsa AAAAB3NzaC1yc2E= x", f"{key}{key}"):
        with pytest.raises(control.Refused, match="no ed25519 host key"):
            control.pinned(tmp_path / "none", "192.0.2.20", said)


def test_the_control_vm_is_made_outside_the_pool_and_a_run_again_changes_nothing(host, pki, tmp_path: Path) -> None:
    """Cloned from the base template into no pool, its configuration written, started, its host key read through its
    agent and pinned; a second run reads each and does nothing."""
    base, _ = host
    plan, folder = _plan("control-whole"), tmp_path / "controller"
    with _admin(host, pki) as admin:
        vmid = control.prepared(folder, plan, admin.next_id)
        first = control.made(admin, plan, folder, vmid, public=PUBLIC, sleep=lambda _: None)
        again = control.made(admin, plan, folder, vmid, public=PUBLIC, sleep=lambda _: None)
        [entry] = [entry for entry in admin.resources("vm") if entry.vmid == vmid]
    assert first.did == ("cloned", "configured", "started") and again.did == ()
    assert first.fingerprint == again.fingerprint and entry.pool == "" and entry.status == "running"
    config = _config(base, vmid)
    assert config["ipconfig0"] == "ip=192.0.2.20/24,gw=192.0.2.1" and config["ciuser"] == names.BOOTSTRAP
    assert str(config["protection"]) == str(config["onboot"]) == "1" and "backup=0" in config["scsi0"].split(",")
    assert config["tpmstate0"].startswith(f"{STORAGE}:") and "version=v2.0" in config["tpmstate0"]
    assert (folder / "known_hosts").read_text().startswith("192.0.2.20 ssh-ed25519 ")


@pytest.mark.parametrize("step", ["clone", "configure", "start", "ping", "read_file"])
def test_a_stop_at_each_step_is_finished_by_running_again(host, pki, tmp_path: Path, monkeypatch, step) -> None:
    """The step fails once, after the ones before it were sent; the next run does what is left alone."""
    plan, folder = _plan(f"control-stop-{step.replace('_', '-')}"), tmp_path / "controller"
    kept = getattr(outside, step)

    def stops(*args, **kwargs):
        monkeypatch.setattr(outside, step, kept)
        raise ProxmoxError(f"the run stopped at {step}")

    monkeypatch.setattr(outside, step, stops)
    with _admin(host, pki) as admin:
        vmid = control.prepared(folder, plan, admin.next_id)
        with pytest.raises(ProxmoxError, match=f"stopped at {step}"):
            control.made(admin, plan, folder, vmid, public=PUBLIC, sleep=lambda _: None)
        done = control.made(admin, plan, folder, vmid, public=PUBLIC, sleep=lambda _: None)
    before = {"clone": (), "configure": ("cloned",), "start": ("cloned", "configured")}.get(step)
    left = ("cloned", "configured", "started")[len(before) :] if before is not None else ()
    assert done.did == left and (folder / "known_hosts").is_file()


def test_an_agent_that_never_answers_stops_the_run_and_a_vmid_another_vm_holds_is_refused(
    host, pki, tmp_path: Path
) -> None:
    base, _ = host
    plan, folder = _plan("control-quiet"), tmp_path / "controller"
    with _admin(host, pki) as admin:
        vmid = control.prepared(folder, plan, admin.next_id)
        times = iter(range(100))
        _pve(base, "PUT", "fake/agent-ready-after", polls=100)
        try:
            with pytest.raises(control.Refused, match="did not answer within 3 s"):
                control.made(
                    admin, plan, folder, vmid, public=PUBLIC, clock=lambda: next(times), sleep=lambda _: None, most=3
                )
        finally:
            _pve(base, "PUT", "fake/agent-ready-after", polls=0)
        before = _config(base, 9010)
        with pytest.raises(control.Refused, match="holds alpha, not the control VM"):
            control.made(admin, _plan("control-other"), folder, 9010, public=PUBLIC)
        with pytest.raises(control.Refused, match="is no template"):
            control.made(admin, dataclasses.replace(_plan("control-other"), template=9011), folder, 9010, public=PUBLIC)
    assert _config(base, 9010) == before


def test_no_credential_reaches_the_vm(host, pki, tmp_path: Path) -> None:
    """What the control VM is given - its configuration, which cloud-init hands it, and the files kept here for it -
    holds no password, ticket or CSRF value of the administrator's; the session went to Proxmox's API alone."""
    base, directory = host
    plan, folder = _plan("control-secret"), tmp_path / "controller"
    with _admin(host, pki) as admin:
        session = admin._token
        vmid = control.prepared(folder, plan, admin.next_id)
        control.made(admin, plan, folder, vmid, public=PUBLIC, sleep=lambda _: None)
    secrets = [PASSWORD, session.ticket.reveal(), session.csrf.reveal()]
    given = [repr(_config(base, vmid)), *(path.read_text() for path in folder.iterdir())]
    sent = [repr(call) for call in _pve_requests(directory) if f"/qemu/{vmid}/" in call.get("path", "")]
    assert sent and not [secret for secret in secrets for text in (*given, *sent) if secret in text]


def test_the_row_and_its_calls() -> None:
    row = VERBS["control"]
    assert (row.handler, row.locks, row.changes, row.card) == ("control.bootstrap:control", "fleet", True, "L18")
    assert {option.field for option in row.options if option.until is None} == {
        "address",
        "gateway",
        "nameserver",
        "name",
        "no_tpm",
    }
    functions = {
        name for name, value in vars(outside).items() if callable(value) and value.__module__ == outside.__name__
    }
    assert {call.name for call in privileges.CONTROL_CALLS} == functions - {"_sent"}


def test_with_no_terminal_control_asks_nothing_and_retire_is_not_built(capsys) -> None:
    status = control.control(None, address="192.0.2.20/24", gateway="192.0.2.1")
    assert (status, capsys.readouterr().err.strip()) == (1, control.NO_TERMINAL)
    status = control.control(None, retire=True)
    assert (status, capsys.readouterr().err.strip()) == (1, control.UNBUILT)
