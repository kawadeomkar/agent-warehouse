"""control's bootstrap at a computer, its first part (lib/claude_vm/control/bootstrap.py, card L18; §16.11): the values
to their forms, the configuration the control VM lacks, the record, the plan it keeps and the bootstrap key kept across
runs, the host key pinned once, the privileges checked; against the fake Proxmox (tests/molecule/fake_pve_api.py) as an
administrator, the control VM cloned into no pool, configured, grown, started and, once its first boot is done, its host
key read through its agent; a run again changing nothing, a stop at each step and a clone under way finished by running
again, a VMID that holds another VM, a template or a pool's member refused, and no credential of the administrator's
reaching the control VM; and its handler, in this process: the login, its refusal, the yes and the record before the
clone."""

from __future__ import annotations

import dataclasses
import types
import urllib.parse
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from harness import _pve, _pve_requests, fake_fleet
from pki import proxmox_pki

from claude_vm.control import bootstrap as control
from claude_vm.control import names
from claude_vm.fleet import paths
from claude_vm.pve import access, outside, pin, privileges
from claude_vm.pve.answers import Malformed, ProxmoxError
from claude_vm.runs import ask
from claude_vm.schema import check
from claude_vm.schema.words import VERBS
from claude_vm.secret import Secret

EACH_WORKER = {"pki", "host"}
ADMIN = "admin@pve"
# Low in entropy, so that gitleaks takes it for no key.
PASSWORD = "unit-test-administrator-password"
NODE, TEMPLATE, POOL, STORAGE = "pve", 9000, "aw-fleet", "local-lvm"
PUBLIC = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIBootstrapKeyOfTheUnitTestsOnly000000000000 aw-bootstrap"
WAITS = control._Waits(sleep=lambda _: None)
SETTINGS = {
    "proxmox_node": NODE,
    "proxmox_template_vmid": TEMPLATE,
    "proxmox_pool": POOL,
    "proxmox_storage": STORAGE,
    "proxmox_vm_disk": "scsi0",
}


def _plan(name: str, tpm: bool = True, address: str = "192.0.2.20/24") -> control.Plan:
    return control.Plan(NODE, TEMPLATE, POOL, STORAGE, "scsi0", name, address, "192.0.2.1", "192.0.2.1", tpm)


def _filed(folder: Path, plan: control.Plan, admin: access.Administrator) -> int:
    """A free VMID filed for plan, as a run files it after its yes."""
    assert control.prepared(folder, plan) is None
    vmid = admin.next_id()
    control._record(folder, plan, vmid)
    return vmid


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
    plan = _plan("c", tpm=False)
    assert control.prepared(folder, plan) is None and not (folder / control.RECORD).exists()
    control._record(folder, plan, 201)
    assert control.prepared(folder, plan) == 201
    assert (folder.stat().st_mode & 0o777, (folder / control.RECORD).stat().st_mode & 0o777) == (0o700, 0o600)
    before = (folder / control.RECORD).read_text()
    for other in (_plan("other", tpm=False), _plan("c"), _plan("c", tpm=False, address="192.0.2.21/24")):
        with pytest.raises(control.Refused, match="keeps control's plan for VMID 201") as refused:
            control.prepared(folder, other)
        said = str(refused.value)
        assert "c on pve at 192.0.2.20/24" in said and "with no virtual TPM" in said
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

    def admin(held: set[str]):
        found = types.SimpleNamespace(privileges=dict.fromkeys(held, 1))
        return types.SimpleNamespace(permissions=lambda path: found if path == "/" else None)

    assert control.lacking(admin(every)) == []
    assert control.lacking(admin(every - {"VM.PowerMgmt", "Datastore.AllocateSpace"})) == [
        "Datastore.AllocateSpace",
        "VM.PowerMgmt",
    ]
    assert control.lacking(admin(every - {"VM.Config.Network"})) == []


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
    """Cloned from the base template into no pool with notes of its own, its configuration written, its disk grown,
    started, its host key read through its agent once its first boot is done, and pinned; each step said; a second run
    reads each and does nothing."""
    base, _ = host
    plan, folder, said = _plan("control-whole"), tmp_path / "controller", []
    with _admin(host, pki) as admin:
        vmid = _filed(folder, plan, admin)
        first = control.made(admin, plan, folder, vmid, public=PUBLIC, fresh=True, say=said.append, waits=WAITS)
        again = control.made(admin, plan, folder, vmid, public=PUBLIC, waits=WAITS)
        [entry] = [entry for entry in admin.resources("vm") if entry.vmid == vmid]
    assert first.did == ("cloned", "configured", "resized", "started") and again.did == ()
    assert [line.split()[0] for line in said] == ["Cloning", "Writing", "Growing", "Starting", "Waiting", "Its"]
    assert first.fingerprint == again.fingerprint and entry.pool == "" and entry.status == "running"
    config = _config(base, vmid)
    assert config["ipconfig0"] == "ip=192.0.2.20/24,gw=192.0.2.1" and config["ciuser"] == names.BOOTSTRAP
    assert str(config["protection"]) == str(config["onboot"]) == "1" and "backup=0" in config["scsi0"].split(",")
    assert (int(config["cores"]), int(config["memory"]), "size=16G" in config["scsi0"].split(",")) == (2, 4096, True)
    assert config["tpmstate0"].startswith(f"{STORAGE}:") and "version=v2.0" in config["tpmstate0"]
    assert config["description"] == outside.NOTES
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
            control.made(admin, plan, folder, vmid, public=PUBLIC, fresh=True, waits=WAITS)
        done = control.made(admin, plan, folder, vmid, public=PUBLIC, waits=WAITS)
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
                    control.made(admin, plan, folder, vmid, public=PUBLIC, fresh=True, waits=WAITS)
            _pve(base, "PUT", "fake/task-polls", polls=0)
            assert _config(base, vmid).get("lock") == "clone"

            def polled(_seconds):
                _pve(base, "GET", f"nodes/{NODE}/tasks/{tasks[0].upid}/status")

            waits = dataclasses.replace(WAITS, sleep=polled)
        else:
            admin.follow(outside.clone(admin, NODE, TEMPLATE, vmid, plan.name))
            listed, lagging = admin.resources, [()]
            monkeypatch.setattr(admin, "resources", lambda kind: lagging.pop() if lagging else listed(kind))
            waits = WAITS
        done = control.made(admin, plan, folder, vmid, public=PUBLIC, say=said.append, waits=waits)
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
            control.made(admin, plan, folder, 9010, public=PUBLIC, fresh=True, waits=WAITS)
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
                    control.made(admin, plan, folder, vmid, public=PUBLIC, waits=waits)
            finally:
                _pve(base, "PUT", undo[0], **undo[1])
            assert not (folder / "known_hosts").exists()
        control.made(admin, plan, folder, vmid, public=PUBLIC, waits=WAITS)
    assert (folder / "known_hosts").is_file()


def test_a_vmid_that_holds_another_vm_a_template_or_a_pool_s_member_is_refused(host, pki, tmp_path: Path) -> None:
    """Judged by the VM's own configuration and its pool: refused with nothing changed, the record kept, and no
    sentence telling the person to remove it."""
    base, _ = host
    folder = tmp_path / "controller"
    _pve(base, "POST", "pools", poolid="control-pool", comment="a pool the control VM is never in")
    _pve(base, "POST", f"nodes/{NODE}/qemu/{TEMPLATE}/clone", newid=9051, name="control-pooled", pool="control-pool")
    template = _config(base, TEMPLATE)["name"]
    cases = [
        ("control-other", 9010, "holds alpha, not it"),
        (template, TEMPLATE, f"holds the template {template}, never the control VM"),
        ("control-pooled", 9051, "holds control-pooled in the pool control-pool, and the control VM is in none"),
    ]
    with _admin(host, pki) as admin:
        for name, vmid, said in cases:
            before = _config(base, vmid)
            with pytest.raises(control.Refused, match=said) as refused:
                control.made(admin, _plan(name), folder, vmid, public=PUBLIC, waits=WAITS)
            assert "remove" not in str(refused.value).lower() and _config(base, vmid) == before
        with pytest.raises(control.Refused, match="is no template"):
            control.made(admin, dataclasses.replace(_plan("control-other"), template=9011), folder, 9010, public=PUBLIC)


def test_no_credential_reaches_the_vm(host, pki, tmp_path: Path) -> None:
    """What the control VM is given - its configuration, which cloud-init hands it, and the files kept here for it -
    holds no password, ticket or CSRF value of the administrator's; the session went to Proxmox's API alone."""
    base, directory = host
    plan, folder = _plan("control-secret"), tmp_path / "controller"
    with _admin(host, pki) as admin:
        session = admin._token
        vmid = _filed(folder, plan, admin)
        control.made(admin, plan, folder, vmid, public=PUBLIC, fresh=True, waits=WAITS)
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
        "L18",
    )
    assert {option.field for option in check.options_of(row) if option.until is None} == {
        "address",
        "gateway",
        "nameserver",
        "name",
        "no_tpm",
    }
    functions = {
        name for name, value in vars(outside).items() if callable(value) and value.__module__ == outside.__name__
    }
    assert {call.name for call in privileges.CONTROL_CALLS} == functions


def test_a_file_is_read_on_the_agent_s_transport_and_only_whole() -> None:
    asked = []

    def admin(answer):
        def get(path, query, *, agent=False):
            asked.append((path, query, agent))
            return answer

        return types.SimpleNamespace(_get=get)

    assert outside.read_file(admin({"content": "boot\n"}), NODE, 9001, control.BOOT_FINISHED) == "boot\n"
    assert asked == [(f"nodes/{NODE}/qemu/9001/agent/file-read", {"file": control.BOOT_FINISHED}, True)]
    for answer in ({"content": "cut", "truncated": True}, {"content": "x" * (outside.FILE_MOST + 1)}, {}):
        with pytest.raises(Malformed, match="no whole file"):
            outside.read_file(admin(answer), NODE, 9001, control.HOST_KEY)


def test_with_no_terminal_control_asks_nothing_and_retire_is_not_built(capsys) -> None:
    status = control.control(None, address="192.0.2.20/24", gateway="192.0.2.1")
    assert (status, capsys.readouterr().err.strip()) == (1, control.NO_TERMINAL)
    status = control.control(None, retire=True)
    assert (status, capsys.readouterr().err.strip()) == (1, control.UNBUILT)


def _control(host, pki, tmp_path: Path, monkeypatch, answers: dict, **values) -> tuple[int, list[str]]:
    """control's handler run in this process with the real run, at a terminal stood in, against the fake, in a home of
    its own at tmp_path (a run's locks are its process's for as long as it lives): the current host's place given, each
    question answered by the first of answers whose label ends it, else its default."""
    home = paths.Home(tmp_path, tmp_path / "state", tmp_path / "key", "variable")
    place = control._Place(home, "pve", "pve", host[0], pin.kept(pki["ca"]), None, SETTINGS)
    monkeypatch.setattr(control, "_place", lambda _environ: place)
    monkeypatch.setattr(ask, "terminal", lambda: 0)
    asked: list[str] = []

    async def answered(_running, text, default, choices=(), hidden=False, **_kwargs):
        asked.append(text)
        return next((answer for label, answer in answers.items() if text.endswith(label)), default)

    monkeypatch.setattr(ask, "ask", answered)
    return control.control(None, **values), asked


def test_control_asks_the_yes_after_the_login_and_files_the_vmid_before_the_clone(
    host, pki, tmp_path: Path, monkeypatch, capsys
) -> None:
    """A no makes and files nothing; a yes files the VMID and the plan before the clone's call, makes the control VM,
    and its last line runs it again with every option given."""
    base, _ = host
    login = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD)}
    given = {"address": "192.0.2.30/24", "gateway": "192.0.2.1", "nameserver": "192.0.2.53", "name": "control-asked"}
    status, asked = _control(host, pki, tmp_path / "no", monkeypatch, {**login, "(yes/no)": "no"}, **given, no_tpm=True)
    assert (status, capsys.readouterr().err.strip()) == (1, control.LEFT)
    folder = tmp_path / "no" / "state" / "controller"
    assert asked[-1].startswith("control makes the control VM control-asked, VMID ") and len(asked) == 3
    assert not (folder / control.RECORD).exists() and not (folder / control.KEY).exists()
    seen, folder = [], tmp_path / "yes" / "state" / "controller"
    cloned = outside.clone

    def clone(admin, node, source, newid, name):
        seen.append(control.recorded(folder))
        return cloned(admin, node, source, newid, name)

    monkeypatch.setattr(outside, "clone", clone)
    status, asked = _control(
        host, pki, tmp_path / "yes", monkeypatch, {**login, "(yes/no)": "yes"}, **given, no_tpm=True
    )
    out = capsys.readouterr().out.strip().splitlines()[-1]
    assert status == 0 and [each["address"] for each in seen] == ["192.0.2.30/24"]
    vmid = seen[0]["vmid"]
    assert out.startswith(f"The control VM control-asked (VMID {vmid}) runs at 192.0.2.30")
    assert out.endswith(
        "aw control --address 192.0.2.30/24 --gateway 192.0.2.1 --nameserver 192.0.2.53 --name control-asked --no-tpm"
    )
    assert "tpmstate0" not in _config(base, vmid) and _config(base, vmid)["nameserver"] == "192.0.2.53"


def test_a_login_proxmox_refuses_another_plan_and_a_privilege_lacking_are_said_and_nothing_is_asked_after(
    host, pki, tmp_path: Path, monkeypatch, capsys
) -> None:
    given = {"address": "192.0.2.40/24", "gateway": "192.0.2.1", "name": "control-said"}
    wrong = {"Administrator:": ADMIN, "Password:": Secret("not-the-password")}
    status, asked = _control(host, pki, tmp_path / "wrong", monkeypatch, wrong, **given)
    err = capsys.readouterr().err
    assert status == 1 and err.startswith("error: Proxmox refused the administrator's login") and "Traceback" not in err
    assert len(asked) == 2 and not (tmp_path / "wrong" / "state" / "controller").exists()
    folder = tmp_path / "planned" / "state" / "controller"
    folder.mkdir(parents=True, mode=0o700)
    control._record(folder, _plan("control-said", address="192.0.2.41/24"), 9052)
    right = {"Administrator:": ADMIN, "Password:": Secret(PASSWORD)}
    status, asked = _control(host, pki, tmp_path / "planned", monkeypatch, right, **given)
    err = capsys.readouterr().err
    assert status == 1 and "keeps control's plan for VMID 9052" in err and "--address 192.0.2.41/24" in err
    assert len(asked) == 2
    monkeypatch.setattr(control, "lacking", lambda _admin: ["VM.PowerMgmt"])
    status, asked = _control(host, pki, tmp_path / "unheld", monkeypatch, right, **given)
    err = capsys.readouterr().err
    assert (
        status == 1 and err.startswith(f"error: the administrator {ADMIN} lacks VM.PowerMgmt on /") and len(asked) == 2
    )
