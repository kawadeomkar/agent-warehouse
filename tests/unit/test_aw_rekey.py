"""init --rekey: this computer's public key put on VMs through Proxmox's cloud-init keys (lib/claude_vm/engine/rekey.py;
docs/architecture/engine/4-engine.md §16.4; card D16, built on base-next, experiment 43, review 464).

In-process: a key's line read as sshd reads one; the keys Proxmox keeps decoded from its percent-encoding, the key
added as a line, a key there already, under any comment, never added twice, and a commented-out one not counted; the
plan's words, the other keys it names among them.

On a whole fleet folder against the fake Proxmox (tests/molecule/fake_pve_api.py), the engine's token held to its
table, alpha and beta running and gamma stopped: at a terminal, the names typed, alpha's keys written with the digest
and alpha restarted by Proxmox, gamma's written and gamma left stopped; with no terminal, nothing read or changed; names
typed that are not the VMs' change nothing; a configuration changed between the read and the write (Proxmox's 500
checksum mismatch) refuses that VM alone and the run goes on; a VM whose keys hold the key is restarted alone while its
cloud-init drive does not hold it (Proxmox's cloudinit read), and left once it does; a restart Proxmox fails, a write
with no answer, a Ctrl-C during a write and a VM whose state was unread are each said and fail the run; the automation
account's next step said; a machine machines.yml lists refuses the run by name, --host kept in the line it gives.
In this process against the fake, alpha and gamma on a take-over's retire's list (card L25d): every other changing read
of them refused naming control --retire, and the key put on both all the same, alpha restarted and gamma left stopped.
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import json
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
from claude_vm.fleet import hosts, overrides, paths
from claude_vm.fleet import record as records
from claude_vm.guest.keys import fingerprint_of
from claude_vm.hosts.model import Request
from claude_vm.pve import pin
from claude_vm.pve import record as block
from claude_vm.pve.client import Proxmox
from claude_vm.runs import ask
from claude_vm.schema.words import EXITS, Line
from claude_vm.vendors.transport import Unknown

ALPHA, BETA, GAMMA = 9010, 9011, 9012
BLOB = struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", 32) + bytes(range(32))
KEY = f"ssh-ed25519 {base64.b64encode(BLOB).decode()} me@new-laptop"
OTHER_BLOB = struct.pack(">I", 11) + b"ssh-ed25519" + bytes(36)
OTHER = f"ssh-ed25519 {base64.b64encode(OTHER_BLOB).decode()} old"
AGAIN = Line("init", {"rekey": "alpha,gamma"})
WINDOW = (160, 50)


# ---------------------------------------------------------------- the keys ----


def test_a_key_s_line_is_read_as_sshd_reads_one() -> None:
    assert rekey.shown(KEY) == f"ssh-ed25519 {fingerprint_of(BLOB)} (me@new-laptop)"
    assert rekey.shown(KEY.rsplit(" ", 1)[0]) == f"ssh-ed25519 {fingerprint_of(BLOB)}"
    # A blob that names another type than its line's is no key, nor is a line commented out.
    for text in ("", "ssh-ed25519", "ssh-ed25519 not*base64", f"ssh-rsa {KEY.split()[1]}", f"# {KEY}"):
        with pytest.raises(ValueError):
            rekey.keys_with("", text)


def test_the_key_is_added_as_a_line_to_the_keys_proxmox_keeps_and_never_twice() -> None:
    kept = urllib.parse.quote(OTHER + "\n\n", safe="")
    assert rekey.keys_with(kept, KEY) == f"{OTHER}\n{KEY}"
    assert rekey.keys_with("", KEY) == KEY
    # Proxmox may hold a key without its comment (experiment 42): its type and base64 are what name it.
    there = urllib.parse.quote(f"{OTHER}\n{KEY.rsplit(' ', 1)[0]}", safe="")
    assert rekey.keys_with(there, KEY) == ""
    commented = urllib.parse.quote(f"# {KEY}", safe="")
    assert rekey.keys_with(commented, KEY) == f"# {KEY}\n{KEY}"
    assert rekey.others(urllib.parse.quote(f"{OTHER}\n{KEY}\n{OTHER} again", safe=""), KEY) == (
        fingerprint_of(OTHER_BLOB),
    )


def test_the_plan_says_the_restart_the_other_keys_the_new_instance_and_the_host_keys() -> None:
    def named(name: str) -> fleet.Target:
        return fleet.Target("vm", name, "", "pve", "pve", ALPHA, "dev")

    planned = [
        rekey.Planned(named("alpha"), "k", True, others=("SHA256:lost",)),
        rekey.Planned(named("gamma"), "k", False),
        rekey.Planned(named("beta"), "", True, restart=True),
        rekey.Planned(named("delta"), "k", False, "its state could not be read"),
        rekey.Planned(named("epsilon"), "", True),
    ]
    said = " ".join(rekey.question(planned, KEY, "nuc").split())
    assert "## CONFIRM KEY" in said and "on alpha, gamma, beta, delta on nuc, through the cloud-init keys" in said
    assert "alpha runs: Proxmox restarts it, which ends whatever runs there now, Claude Code's work among it." in said
    assert "gamma is stopped: it takes the key at its next start." in said and "epsilon" not in said
    assert "beta runs, and its cloud-init keys hold this key already, which its cloud-init has not taken" in said
    assert "delta: whether it runs could not be read (its state could not be read)" in said
    assert "alpha's cloud-init keys hold one other key besides, which each start puts back too: SHA256:lost." in said
    assert "the lost-computer guide's section 6, The lost key out of Proxmox's copy" in said
    assert "a new cloud-init instance, which adds the keys Proxmox lists to the account, removing none" in said
    assert "A VM whose first deploy finished keeps its SSH host keys; one that never finished it may come back" in said
    assert "The password is put back to Proxmox's own, where Proxmox holds one." in said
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


def _put(monkeypatch, names: list[str], typed: str, *, then=None, change=None, ctx=None) -> tuple[int, list]:
    """rekey.put in this process for names, with typed as the answer to its question (then() run as it is asked; the
    plan given to change(), where given, first; ctx the run's context, where given): the exit status and what was said,
    each line made one."""
    asked: list[str] = []

    async def answer(ctx: object, question: str, default: str, *_: object, **__: object) -> str:
        asked.append(question)
        if then is not None:
            then()
        return typed

    monkeypatch.setattr(ask, "ask", answer)
    events: list = []
    context = ctx if ctx is not None else _context(events)
    if ctx is not None:
        ctx.emit = lambda *args, **data: events.append((args, data))
    where = paths.home(REPO)
    with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as host:
        planned = rekey.planned(host, names, KEY)
        planned = change(planned) if change is not None else planned
        status = asyncio.run(rekey.put(context, host, planned, KEY, AGAIN))
    return status, [_flat(each) for each in (*asked, *(" ".join(str(part) for part in args) for args, _ in events))]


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
    assert "alpha: the key is written, and Proxmox restarted it: it holds the key once it has booted." in said, said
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


def test_a_vm_on_a_take_over_s_list_takes_the_key_running_and_stopped_and_a_retire_s_list_refuses_it(
    fake, monkeypatch
) -> None:
    """Card L25d and review 726's L6: a retire's list refuses init --rekey as every changing run, naming it for a
    take-over; once retire.json keeps the list a take-over's (rekey.taken_over), the key goes on both VMs."""
    where = paths.home(REPO)
    found = records.read(where)
    assert found is not None
    gone = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
    named = (records.Controller(gone, " ".join(OTHER.split()[:2]), records.RETIRED),)
    listing = records.Retiring(gone, ("alpha", "gamma"))
    taken = records.FleetRecord(records.CONTROLLED, found.fleet, records.KNOWN, controllers=named, retiring=listing)
    records.write(where, taken)
    with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as host:
        with pytest.raises(fleet.Refused, match="alpha: this computer's retire .* control --retire run again"):
            fleet.requested(host, ("alpha",), change=True, addresses=False)
        with pytest.raises(fleet.Refused, match="where a take-over made the list, aw init --rekey alpha,gamma"):
            rekey.planned(host, ["alpha", "gamma"], KEY)
    paths.retire_record(where).parent.mkdir(parents=True, exist_ok=True)
    paths.retire_record(where).write_text(json.dumps({"controller": gone, rekey.TAKING: True}))
    status, said = _put(monkeypatch, ["alpha", "gamma"], "alpha,gamma")
    assert status == EXITS["done"], said
    assert KEY in fake.keys(ALPHA).splitlines() and KEY in fake.keys(GAMMA).splitlines()
    assert ("POST", f"/api2/json/nodes/pve/qemu/{ALPHA}/status/reboot") in fake.writes()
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


def _ended(base: str, answer: dict) -> None:
    """The fake's task answer polled until it ends, as Proxmox's worker would end it."""
    upid = urllib.parse.quote(answer["data"], safe="")
    for _ in range(50):
        if _pve(base, "GET", f"nodes/pve/tasks/{upid}/status")["data"]["status"] == "stopped":
            return
    raise AssertionError(f"the fake's task {upid} did not end")


def test_a_vm_whose_keys_hold_the_key_is_restarted_alone_until_its_cloud_init_has_taken_it(fake, monkeypatch) -> None:
    there = urllib.parse.quote(f"{OTHER}\n{KEY.rsplit(' ', 1)[0]} another-comment", safe="")
    for vmid in (ALPHA, BETA, GAMMA):
        _pve(fake.base, "PUT", f"nodes/pve/qemu/{vmid}/config", sshkeys=there)
    _ended(fake.base, _pve(fake.base, "POST", f"nodes/pve/qemu/{BETA}/status/reboot"))
    # Proxmox's documented answer: the drive's value, and the config's as pending where they differ.
    drive = {item["key"]: item for item in _pve(fake.base, "GET", f"nodes/pve/qemu/{ALPHA}/cloudinit")["data"]}
    assert drive["sshkeys"]["pending"] == there and "value" not in drive["sshkeys"], drive
    drive = {item["key"]: item for item in _pve(fake.base, "GET", f"nodes/pve/qemu/{BETA}/cloudinit")["data"]}
    assert drive["sshkeys"] == {"key": "sshkeys", "value": there}, drive
    held = fake.keys(ALPHA)
    status, said = _put(monkeypatch, ["alpha", "beta", "gamma"], "alpha")
    assert status == EXITS["done"], said
    assert f"step None {rekey.THERE.format(name='beta')}" in said, said
    assert f"step None {rekey.THERE.format(name='gamma')}" in said and "alpha has this key" not in " ".join(said)
    assert any("alpha runs, and its cloud-init keys hold this key already" in line for line in said), said
    restarted = "alpha: its cloud-init keys held the key already, and Proxmox restarted it: it holds the key once"
    assert f"step None {restarted} it has booted." in said, said
    assert fake.writes() == [("POST", f"/api2/json/nodes/pve/qemu/{ALPHA}/status/reboot")]
    assert fake.keys(ALPHA) == held
    # Run again, alpha's drive holds the key now: nothing is asked, written or restarted.
    status, said = _put(monkeypatch, ["alpha"], "alpha")
    assert (status, said) == (EXITS["done"], [f"step None {rekey.THERE.format(name='alpha')}"]), said
    assert len(fake.writes()) == 1


def test_a_restart_proxmox_fails_is_followed_to_its_end_and_said(fake, monkeypatch) -> None:
    _pve(fake.base, "PUT", "fake/task-fail", error="VM quit/powerdown failed", type="qmreboot")
    status, said = _put(monkeypatch, ["alpha"], "alpha")
    assert status == EXITS["failed"], said
    failed = "step None alpha: the key is written, but Proxmox's restart of it failed ("
    assert any(line.startswith(failed) for line in said), said
    assert not any("Proxmox restarted it" in line for line in said), said


def test_a_write_with_no_answer_is_said_as_unknown_and_nothing_is_restarted(fake, monkeypatch) -> None:
    def unanswered(self: Proxmox, *args: object, **named: object) -> None:
        raise Unknown("the write was sent and no answer came")

    monkeypatch.setattr(Proxmox, "write_config", unanswered)
    status, said = _put(monkeypatch, ["alpha"], "alpha")
    assert status == EXITS["failed"], said
    unknown = (
        "step None alpha: whether the key was written is unknown - the write was sent and no answer came: run aw init"
        " --rekey alpha,gamma again, which reads its keys anew and restarts it where it holds the key and runs."
    )
    assert unknown in said, said
    assert not any("not written" in line for line in said) and fake.writes() == []


def test_a_ctrl_c_during_a_write_sends_no_restart_and_reaches_no_other_vm(fake, monkeypatch) -> None:
    ctx = _context([])
    written = Proxmox.write_config

    def write(self: Proxmox, *args: object, **named: object) -> object:
        answer = written(self, *args, **named)  # type: ignore[arg-type]
        ctx.cancelled.set()
        ctx.stopping.set()
        return answer

    monkeypatch.setattr(Proxmox, "write_config", write)
    status, said = _put(monkeypatch, ["alpha", "gamma"], "alpha,gamma", ctx=ctx)
    assert status == EXITS["cancelled"], said
    unsent = (
        "step None alpha: the key is written, but it was not restarted, since the run was stopped: run aw init --rekey"
        " alpha,gamma again to restart it."
    )
    assert unsent in said, said
    assert fake.writes() == [("PUT", f"/api2/json/nodes/pve/qemu/{ALPHA}/config")] and KEY not in fake.keys(GAMMA)


def test_a_vm_whose_state_was_unread_is_written_and_fails_the_run(fake, monkeypatch) -> None:
    def unread(planned: list) -> list:
        return [dataclasses.replace(each, unread="its state could not be read") for each in planned]

    status, said = _put(monkeypatch, ["gamma"], "gamma", change=unread)
    assert status == EXITS["failed"], said
    assert "step None gamma: the key is written: it takes it at its next start." in said and KEY in fake.keys(GAMMA)


def test_with_an_automation_account_the_run_says_the_configure_that_gives_vm_user_the_key(fake, monkeypatch) -> None:
    where = paths.home(REPO)
    overrides.set(where, "vm_automation_user", "aw", None, overrides.read(where, None).fleet.digest)
    status, said = _put(monkeypatch, ["gamma"], "gamma")
    assert status == EXITS["done"], said
    automation = (
        "step None vm_automation_user is set, so the key reaches the account aw alone: aw deploy gamma --only configure"
        " puts the keys vm_ssh_public_keys lists in vm_user's"
    )
    assert said[-1].startswith(automation), said


def test_a_machine_machines_yml_lists_refuses_the_run_by_name_before_anything_else(fake, capsys) -> None:
    (paths.fleet_dir(paths.home(REPO)) / "machines.yml").write_text("pi:\n  address: 192.0.2.10\n  user: dev\n")
    before = len(fake.calls())
    assert rekey.rekey(SimpleNamespace(set=(), verbosity=0), rekey="pi,alpha", host="pve") == EXITS["refused"]
    out, err = capsys.readouterr()
    assert _flat(err) == (
        "error: pi is a machine machines.yml lists, which Proxmox does not start: put this computer's key in its"
        " account's ~/.ssh/authorized_keys by your own means, then run aw init --host pve --rekey alpha. Nothing was"
        " done."
    ), err
    assert out == "" and len(fake.calls()) == before and KEY not in fake.keys(ALPHA)
