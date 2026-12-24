"""Card G13: a destroy saves what of a VM's Claude Code sessions exists only there before it deletes it
(docs/architecture/engine/4-engine.md §16.4), on F30's stand-in machines planted on the fake's VMs."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import os
import shutil
import stat
import subprocess
import tempfile
import threading
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_machine import LOOPBACK, Machine, filed, hop, hop_modes, interfaces, machine, planted, ssh_stand_in, unsigned
from fleet_fixture import ROUTE, Template
from harness import REPO, _executable, _json_lines, _pve
from pki import proxmox_pki
from test_aw_claude_settings import SYSTEMCTL
from test_aw_destroy import ALPHA, BETA, GAMMA, Fake, _flat, _fleet, _ok, _record
from test_aw_export import CONTINUED, GNU, SAVED, STARTED, VM_FOLDER, _archive, _member, _sessions, _tree
from test_aw_routes import _set

from claude_vm import proxmox, route
from claude_vm.engine import destroy, fleet, routes
from claude_vm.fleet import hosts, overrides, paths
from claude_vm.guest import export
from claude_vm.hosts.model import Request
from claude_vm.pve import agent
from claude_vm.pve.client import Refused, TaskTimedOut
from claude_vm.runs import children, model, rundir
from claude_vm.runs import job as jobs
from claude_vm.schema.words import EXITS
from claude_vm.ssh import connections, runner
from claude_vm.vendors.transport import TimedOut, Unknown

SERVICE = "claude-remote-control"
UNITS = (f"{SERVICE}.path", f"{SERVICE}.service")
MOST = 4 * 1024**3
NOWHERE = "198.51.100.77"
KEPT = "kept, neither released nor deleted"
ON = ("--set", "destroy_release=false")
VERBS = ("start", "stop")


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
def fake(home, tmp_path, pki, worker_fleet) -> Iterator[Fake]:
    for found, _ in _fleet(home, tmp_path, pki, template=worker_fleet):
        yield found


@pytest.fixture
def job(fake) -> Iterator[jobs.Job]:
    made = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "destroy", "destroy alpha", "pve", ["alpha"], {"kind": "terminal"}, True
    )
    rundir.make(made)
    yield made
    rundir.remove(made)
    jobs.drop(made)


@pytest.fixture
def heard(job) -> list[jobs.Event]:
    found: list[jobs.Event] = []
    job.listen(found.append)
    return found


@dataclasses.dataclass
class Stand:
    """The stand-in machines under root, each made the fake's VM it is planted on, the stand-in ssh first on PATH."""

    fake: Fake
    root: Path
    monkeypatch: pytest.MonkeyPatch
    machines: list[Machine] = dataclasses.field(default_factory=list)

    def on(self, vmid: int, name: str, service: str = SERVICE, **given: object) -> Machine:
        """A stand-in named name made VM vmid, its key filed in the product's known-hosts file, Remote Control running
        under this file's systemctl, and its record written again for its new SMBIOS UUID."""
        made = machine(self.root, name, **given)
        planted(self.fake.base, vmid, made)
        _record(self.fake, vmid, name=name)
        filed(made, Path(os.environ["HOME"]) / ".ssh" / "agent-warehouse.known_hosts")
        self.monkeypatch.setattr(destroy, "UNITS", str(_remote_control(made, service)))
        self.machines.append(made)
        ssh_stand_in(self.root, self.machines)
        return made

    def hop(self) -> Machine:
        made = hop(self.root, address=LOOPBACK)
        self.machines.append(made)
        ssh_stand_in(self.root, self.machines)
        return made


@pytest.fixture
def stand(fake, tmp_path, monkeypatch, engine_guard) -> Stand:
    root = tmp_path / "machines"
    engine_guard.first_on_path(ssh_stand_in(root, []))
    monkeypatch.setattr(destroy, "SUDO", "sudo")
    monkeypatch.setattr(destroy, "PYTHON", "python3")
    monkeypatch.setattr(destroy, "SSHD", 5.0)
    monkeypatch.setattr(destroy, "ASKED", 0.0)
    monkeypatch.setattr(destroy, "PAUSE", 0.2)
    return Stand(fake, root, monkeypatch)


@pytest.fixture
def short() -> Iterator[Path]:
    directory = tempfile.mkdtemp(prefix="aw-", dir="/tmp")
    yield Path(directory)
    shutil.rmtree(directory, ignore_errors=True)


def _remote_control(made: Machine, service: str = SERVICE) -> Path:
    """made's Remote Control, its path unit and its service (service's), running under the stand-in systemctl: the
    units' folder."""
    named = (f"{service}.path", f"{service}.service")
    (made.bin / "systemctl").unlink()
    _executable(made.bin / "systemctl", SYSTEMCTL)
    units = made.system / "etc" / "systemd" / "system"
    units.mkdir(parents=True, exist_ok=True)
    (units / named[0]).write_text(f"[Path]\nPathExists={made.home}/.claude\n")
    (units / named[1]).write_text("[Service]\nExecStart=/bin/true\n")
    for words in (["daemon-reload"], ["start", named[0]], ["start", named[1]]):
        env = {**os.environ, "STAND_IN": str(made.home)}
        subprocess.run([str(made.bin / "systemctl"), *words], env=env, check=True)
    (made.home / "systemctl.log").unlink()
    return units


def _systemctl(made: Machine) -> list[tuple[str, str, bool]]:
    log = made.home / "systemctl.log"
    entries = _json_lines(log)
    return [(each["args"][0], each["args"][-1], each["root"]) for each in entries if each["args"][0] in VERBS]


def _sends(made: Machine, data: bytes) -> None:
    sent = made.directory / "sent.tar"
    sent.write_bytes(data)
    _executable(made.bin / "tar", f'#!/bin/sh\ncat >/dev/null\ncat "{sent}"\n')


class Ctx(SimpleNamespace):
    """A run's context in this process, its shield refusing once the run is stopping, as runs/attached.py's does."""

    @contextlib.asynccontextmanager
    async def shield(self, reason: str) -> AsyncIterator[None]:
        if self.cancelled.is_set():
            raise asyncio.CancelledError(f"the run is stopping: {reason} is not begun")
        yield


def _destroyed(
    names: tuple[str, ...], job: jobs.Job, short: Path | None = None, kept: list | None = None, **how: object
) -> int | str:
    """destroy.delete run in this process against the fleet's host, confirmed, the save on into how's folder, as a
    task of its own: its context and the task put in kept, where given; "cancelled at once" where it was cancelled."""
    where = paths.home(REPO)

    async def body() -> int:
        ctx = Ctx(job=job, cancelled=asyncio.Event(), stopping=threading.Event(), emit=job.emit)
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            environ = opened.environ if short is None else {**opened.environ, "HOME": str(short)}
            host = dataclasses.replace(opened, environ=environ)
            given = {"confirmed": ",".join(names), "save": True, "most": MOST, **how}
            run = asyncio.ensure_future(destroy.delete(ctx, host, names, destroy.How(**given)))
            if kept is not None:
                kept.extend([ctx, run])
            await asyncio.wait({run})
            return "cancelled at once" if run.cancelled() else run.result()

    return asyncio.run(body())


def _reports(heard: list[jobs.Event]) -> str:
    return _flat(" ".join(event.text for event in heard if event.kind == "report"))


def _ends(heard: list[jobs.Event]) -> list[tuple[str | None, str, object]]:
    return [(event.machine, _flat(event.text), event.data.get("outcome")) for event in heard if event.kind == "end"]


def _remote_control_next(heard: list[jobs.Event]) -> list[str]:
    return [event.text for event in heard if event.kind == "next" and event.data.get("matter") == "remote_control"]


def _status(fake: Fake, vmid: int) -> str:
    return _pve(fake.base, "GET", f"nodes/pve/qemu/{vmid}/status/current")["data"]["status"]


def _fed(heard: list[jobs.Event]) -> model.Run:
    run = model.Run(destroy.DECLARED_SAVING, 0.0)
    for event in heard:
        run.feed(event, 1.0)
    return run


def _nowhere(fake: Fake, vmid: int) -> None:
    mac = proxmox.net_mac(str(fake.config(vmid).get("net0", "")))
    _pve(fake.base, "PUT", "fake/agent-answer", vmid=vmid, result=json.dumps(interfaces(mac, NOWHERE)))


@GNU
def test_a_destroy_saves_a_stand_in_s_two_sessions_as_they_were_then_deletes_it(fake, stand, job, heard, tmp_path):
    """test_release.py's save: begun there and continued there, with the auto memory, saved at 0700 and 0600 with
    sessions.json beside them, nothing of the VM's changed; Remote Control paused as root first, and the VM deleted."""
    alpha = stand.on(ALPHA, "alpha")
    _sessions(alpha.home)
    before = _tree(alpha.home / ".claude")
    assert _destroyed(("alpha",), job, sessions=tmp_path / "saved") == EXITS["done"], _ends(heard)
    assert ALPHA not in fake.listed()
    [folder] = (tmp_path / "saved").iterdir()
    assert folder.name.startswith("alpha-"), folder
    here = sorted(str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file())
    assert here == [*SAVED, "sessions.json"]
    for name in SAVED:
        assert (folder / name).read_bytes() == (alpha.home / ".claude" / name).read_bytes(), name
    for path in [folder.parent, folder, *folder.rglob("*")]:
        assert not path.is_symlink() and stat.S_IMODE(path.stat().st_mode) == (0o700 if path.is_dir() else 0o600)
    assert _tree(alpha.home / ".claude") == before
    listed = json.loads((folder / "sessions.json").read_text())
    assert ([item["id"] for item in listed["sessions"]], listed["vm"], listed["host"]) == (
        [CONTINUED, STARTED],
        "alpha",
        "pve",
    )
    said = _reports(heard)
    assert (
        f"Claude Code sessions: 2 saved (1 started there, 1 continued there), with the auto memory of 1 project(s), in"
        f" {folder} - its sessions.json has the `claude --resume <path>`"
    ) in said, said
    assert "deleted, with its disks." in said
    assert _systemctl(alpha) == [("stop", UNITS[0], True), ("stop", UNITS[1], True)]
    assert (folder / "projects" / VM_FOLDER / "memory" / "MEMORY.md").is_file()
    run = _fed(heard)
    # Card C60: the start of a VM running already is passed over, and no step the run declared is left to come.
    assert run.progress(destroy.SAVE, destroy.START_STEP).passed
    declared = [(stage.key, each.key) for stage in run.declared.stages for each in stage.steps]
    assert [key for key in declared if run.state(*key) == "to come"] == []


@GNU
def test_remote_control_is_paused_by_the_unit_its_setting_names(fake, stand, job, heard, tmp_path):
    """claude_code_remote_control_service set (rc-alpha): the pause script is given that unit, read through
    remote_control.unit as code and the handoff read it (card G40), and stops its path unit and service as root."""
    where = paths.home(REPO)
    expect = overrides.read(where, "pve").fleet.digest
    overrides.set(where, "claude_code_remote_control_service", "rc-alpha", "pve", expect)
    alpha = stand.on(ALPHA, "alpha", service="rc-alpha")
    _sessions(alpha.home)
    assert _destroyed(("alpha",), job, sessions=tmp_path / "saved") == EXITS["done"], _ends(heard)
    assert ALPHA not in fake.listed()
    assert _systemctl(alpha) == [("stop", "rc-alpha.path", True), ("stop", "rc-alpha.service", True)]


@pytest.mark.parametrize("sent", ["not an archive", "part way"])
def test_a_save_that_fails_keeps_the_vm_and_resumes_remote_control(fake, stand, job, heard, tmp_path, sent):
    """A stream that is no archive, or one that stops part way: the save fails, so the VM is neither released nor
    deleted, never stopped, Remote Control started again in reverse, and no sessions.json says it was saved."""
    alpha = stand.on(ALPHA, "alpha")
    _sessions(alpha.home)
    whole = _archive(_member(f"{VM_FOLDER}/{STARTED}.jsonl", data=b"x" * 8192))
    _sends(alpha, b"no archive at all\n" if sent == "not an archive" else whole[:2048])
    written = len(fake.writes())
    assert _destroyed(("alpha",), job, sessions=tmp_path / "saved") == EXITS["failed"]
    assert ALPHA in fake.listed() and _status(fake, ALPHA) == "running" and fake.writes(written) == []
    [(_, text, outcome)] = _ends(heard)
    assert outcome == "failed" and text.startswith(f"{KEPT} - its Claude Code sessions could not be saved ("), text
    again = "Run aw destroy alpha --confirm alpha again once that is fixed, or set destroy_save_sessions: false"
    assert again in text, text
    assert _systemctl(alpha) == [
        ("stop", UNITS[0], True),
        ("stop", UNITS[1], True),
        ("start", UNITS[1], True),
        ("start", UNITS[0], True),
    ]
    assert not list((tmp_path / "saved").rglob("sessions.json"))
    _fed(heard)


class Sealing:
    """A controller's job's place for a sealed save (guest/export.py's Sealing), stood in by a folder: each VM's save a
    file, those dropped and those kept."""

    def __init__(self, folder: Path, recipients: tuple[str, ...]) -> None:
        self.folder, self.recipients = folder, recipients
        self.dropped_names: list[str] = []
        self.made: list[export.Sealed] = []

    def opened(self, vm: str):
        return f"{vm}-1", open(self.folder / f"{vm}-1.age", "xb")

    def dropped(self, name: str) -> None:
        self.dropped_names.append(name)
        (self.folder / f"{name}.age").unlink()

    def kept(self, sealed: export.Sealed) -> None:
        self.made.append(sealed)


@GNU
@pytest.mark.parametrize("sent", ["whole", "part way"])
def test_at_a_controller_a_save_is_sealed_then_the_vm_deleted_and_a_save_that_fails_keeps_the_vm(
    fake, stand, job, heard, tmp_path, sent
):
    """Card L23: sealed to the computer's key and the recovery key, a save holds what a save here holds and either key
    opens it, then the VM is deleted; one that stops part way is dropped, nothing kept, and the VM is kept, running."""
    from claude_vm.fleet import sealed

    age = sealed.age()
    laptop, recovery = age.x25519.Identity.generate(), age.x25519.Identity.generate()
    sealing = Sealing(tmp_path, (str(laptop.to_public()), str(recovery.to_public())))
    alpha = stand.on(ALPHA, "alpha")
    _sessions(alpha.home)
    if sent == "part way":
        _sends(alpha, _archive(_member(f"{VM_FOLDER}/{STARTED}.jsonl", data=b"x" * 8192))[:2048])
        assert _destroyed(("alpha",), job, sealed=sealing) == EXITS["failed"]
        assert ALPHA in fake.listed() and _status(fake, ALPHA) == "running"
        assert (sealing.dropped_names, sealing.made, list(tmp_path.glob("*.age"))) == (["alpha-1"], [], [])
        [(_, text, outcome)] = _ends(heard)
        assert outcome == "failed" and text.startswith(f"{KEPT} - its Claude Code sessions could not be saved ("), text
        return
    assert _destroyed(("alpha",), job, sealed=sealing) == EXITS["done"], _ends(heard)
    assert ALPHA not in fake.listed()
    [made] = sealing.made
    assert (made.name, made.vm, made.host, made.sessions, made.files) == ("alpha-1", "alpha", "pve", 2, len(SAVED))
    for key, root in ((laptop, tmp_path / "laptop"), (recovery, tmp_path / "recovery")):
        with open(tmp_path / "alpha-1.age", "rb") as source:
            unsealed = export.unseal(source, key, root)
        folder = unsealed.saved.folder
        assert unsealed.opened == made.opened and folder is not None
        here = sorted(str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file())
        assert here == [*SAVED, "sessions.json"]
        for name in SAVED:
            assert (folder / name).read_bytes() == (alpha.home / ".claude" / name).read_bytes(), name
    said = _reports(heard)
    assert "and sealed on the controller as save alpha-1, for the computer that holds its key to collect." in said
    assert "deleted, with its disks." in said


def test_a_stop_whose_task_ended_403_after_the_save_resumes_remote_control_and_says_the_refusal(
    fake, stand, job, heard, tmp_path
):
    """Review 186's medium 1: the stop after a save, its task ended with a 403's words, ended refused (Denied, one of
    client.TASK_ENDED), its end read: the VM still runs, so Remote Control, paused for the save, is started again,
    and the refusal is said, never that the stop's end could not be read."""
    alpha = stand.on(ALPHA, "alpha")
    _sessions(alpha.home)
    refused = f"403 Permission check failed (/vms/{ALPHA}, VM.PowerMgmt)"
    _pve(fake.base, "PUT", "fake/task-fail", type="qmstop", error=refused)
    assert _destroyed(("alpha",), job, sessions=tmp_path / "saved") == EXITS["failed"], _ends(heard)
    assert ALPHA in fake.listed() and _status(fake, ALPHA) == "running"
    assert _systemctl(alpha) == [
        ("stop", UNITS[0], True),
        ("stop", UNITS[1], True),
        ("start", UNITS[1], True),
        ("start", UNITS[0], True),
    ]
    [(_, text, outcome)] = _ends(heard)
    assert outcome == "failed" and f"VM.PowerMgmt on /vms/{ALPHA}" in text, text
    said = _reports(heard)
    assert destroy.STOP_UNKNOWN not in said + text and "Could not start Remote Control again" not in said, said


def test_a_stopped_vm_started_for_its_save_is_stopped_again_when_kept_the_listing_lagging(
    fake, stand, job, heard, tmp_path
):
    """Its state read from its own endpoint, never the listing, which still says what it was; started, owned again,
    and once its save fails stopped again, as this run found it, and said."""
    gamma = stand.on(GAMMA, "gamma")
    _sessions(gamma.home)
    _sends(gamma, b"no archive at all\n")
    _pve(fake.base, "PUT", "fake/listing-lag", listings=5)
    written = len(fake.writes())
    assert _destroyed(("gamma",), job, sessions=tmp_path / "saved") == EXITS["failed"]
    assert _status(fake, GAMMA) == "stopped" and GAMMA in fake.listed()
    sent = [(entry["method"], entry["path"].rpartition("/")[2]) for entry in fake.writes(written)]
    assert sent == [("POST", "start"), ("POST", "stop")], sent
    assert "Stopped gamma again, as this run found it: started for the save" in _reports(heard)
    [(_, text, _)] = _ends(heard)
    assert text.startswith(KEPT), text


@pytest.mark.parametrize("during", ["start", "sshd"])
def test_a_ctrl_c_during_the_save_stops_again_the_vm_this_run_started(
    fake, stand, job, heard, tmp_path, monkeypatch, during
):
    """Once the run is stopping its shield refuses, so the stop again is sent without it, within the grace; and the
    wait for its sshd ends at the Ctrl-C, never at SSHD's end."""
    gamma = stand.on(GAMMA, "gamma")
    _sessions(gamma.home)
    if during == "start":

        async def stopped(client, node, vmid, mac, deadline, cancelled):
            cancelled.set()
            raise asyncio.CancelledError(f"the run is stopping: VM {vmid}'s address is no longer waited for")

        monkeypatch.setattr(agent, "wait_for_address", stopped)
    else:
        monkeypatch.setattr(destroy, "SSHD", 600.0)

        async def answer(ctx, host, reach, reached):
            ctx.cancelled.set()
            return "Connection timed out during banner exchange", False

        monkeypatch.setattr(destroy, "_answer", answer)
    written = len(fake.writes())
    assert _destroyed(("gamma",), job, sessions=tmp_path / "saved") == EXITS["cancelled"], _ends(heard)
    assert _status(fake, GAMMA) == "stopped" and GAMMA in fake.listed()
    sent = [(entry["method"], entry["path"].rpartition("/")[2]) for entry in fake.writes(written)]
    assert sent == [("POST", "start"), ("POST", "stop")], sent
    assert "Stopped gamma again, as this run found it: started for the save" in _reports(heard)
    [(_, _, outcome)] = _ends(heard)
    assert outcome == "cancelled"


@pytest.mark.parametrize("during", ["reach", "export"])
def test_a_ctrl_c_the_save_would_outlast_ends_it_at_once_and_stops_the_vm_again(
    fake, stand, job, heard, tmp_path, monkeypatch, during
):
    """Review 109b's q1 and q2: a reach of 60 s, or an export of 60 s, outlasts the run's 30 s grace; each is raced
    against the Ctrl-C, its ssh ended, and the VM stopped again; then Remote Control, paused, is never started again
    (review 169): the VM, stopped, gets it back at its next boot."""
    gamma = stand.on(GAMMA, "gamma")
    _sessions(gamma.home)
    kept: list = []
    if during == "reach":

        async def answer(ctx, host, reach, reached):
            asyncio.get_running_loop().call_later(0.5, ctx.cancelled.set)
            await asyncio.sleep(60)
            return ""

        monkeypatch.setattr(destroy, "_answer", answer)
    else:
        _executable(gamma.bin / "tar", "#!/bin/sh\ncat >/dev/null\nsleep 60\n")
        real = export.save

        async def save(*args, **kwargs):
            asyncio.get_running_loop().call_later(2.0, kept[0].cancelled.set)
            return await real(*args, **kwargs)

        monkeypatch.setattr(export, "save", save)
    began = time.monotonic()
    assert _destroyed(("gamma",), job, kept=kept, sessions=tmp_path / "saved") == EXITS["cancelled"], _ends(heard)
    assert time.monotonic() - began < 25
    assert _status(fake, GAMMA) == "stopped" and GAMMA in fake.listed() and children.live(job) == []
    assert "Stopped gamma again, as this run found it: started for the save" in _reports(heard)
    if during == "export":
        assert _systemctl(gamma) == [("stop", UNITS[0], True), ("stop", UNITS[1], True)], _systemctl(gamma)


def test_a_body_the_run_ends_at_once_still_stops_again_the_vm_it_started(
    fake, stand, job, heard, tmp_path, monkeypatch
):
    """At the grace's end, or at a signal, the run cancels its body and waits SETTLE seconds for it: the VM this run
    started is stopped again within them, and the cancellation goes on."""
    gamma = stand.on(GAMMA, "gamma")
    _sessions(gamma.home)
    kept: list = []

    async def answer(ctx, host, reach, reached):
        asyncio.get_running_loop().call_later(0.5, kept[1].cancel)
        await asyncio.sleep(60)
        return ""

    monkeypatch.setattr(destroy, "_answer", answer)
    began = time.monotonic()
    assert _destroyed(("gamma",), job, kept=kept, sessions=tmp_path / "saved") == "cancelled at once"
    assert time.monotonic() - began < 25
    sent = [entry["path"].rpartition("/")[2] for entry in fake.writes() if entry["method"] == "POST"]
    assert sent == ["start", "stop"], sent


def test_a_vm_whose_connection_this_computer_cannot_make_is_kept_never_deleted_unsaved(
    fake, stand, job, heard, tmp_path, monkeypatch
):
    """Route.targets' refusal is this computer's, nothing dialled: the VM is kept, the refusal said, never stopped."""
    stand.on(ALPHA, "alpha")
    refusal = "alpha (VMID 9010)'s vm_ssh_options cannot be read: client.yml unreadable"

    async def targets(self, machines):
        raise routes.Refused(refusal)

    monkeypatch.setattr(routes.Route, "targets", targets)
    written = len(fake.writes())
    assert _destroyed(("alpha",), job, sessions=tmp_path / "saved") == EXITS["failed"]
    assert ALPHA in fake.listed() and _status(fake, ALPHA) == "running" and fake.writes(written) == []
    [(_, text, outcome)] = _ends(heard)
    assert outcome == "failed" and text.startswith(f"{KEPT} - its Claude Code sessions could not be saved"), text
    assert f"({refusal}, so nothing was dialled)" in text and "destroy_save_sessions: false" in text, text


@pytest.mark.parametrize(
    ("vmid", "through", "silent", "how"),
    [
        (GAMMA, "direct", "vm", {"save": False, "release": True}),
        (ALPHA, "host", "vm", {"release": True}),
        (ALPHA, "host", "hop", {"release": True}),
    ],
    ids=["a stopped VM, direct", "through the hop", "the hop's own login"],
)
def test_a_vm_whose_login_the_agent_never_signs_is_kept_as_it_was_found(
    fake, stand, job, heard, tmp_path, short, monkeypatch, vmid, through, silent, how
):
    """Card G45: its sshd answered and the person's agent gave no signature, so the fault is this computer's. Tried
    once, never waited for; nothing on it run, paused or released, and its power as it was."""
    name = "gamma" if vmid == GAMMA else "alpha"
    made, found = stand.on(vmid, name), _status(fake, vmid)
    pve = stand.hop() if through == "host" else None
    _set(ROUTE, through)
    asked = made if silent == "vm" else pve
    assert asked is not None
    unsigned(asked)
    monkeypatch.setattr(runner, "OPEN", 1.0)
    written = len(fake.writes())
    assert _destroyed((name,), job, short, sessions=tmp_path / "saved", **how) == EXITS["failed"]
    assert vmid in fake.listed() and _status(fake, vmid) == found and not (tmp_path / "saved").exists()
    sent = [entry["path"].rpartition("/")[2] for entry in fake.writes(written)]
    assert sent == (["start", "stop"] if found == "stopped" else []), sent
    [(_, text, outcome)] = _ends(heard)
    assert outcome == "failed" and text.startswith(KEPT), text
    assert "answered, but your ssh-agent gave no signature for its key within 1 s: touch or confirm your key" in text
    both = "or set destroy_release: false and destroy_save_sessions: false"
    assert (both if how.get("save", True) else "set destroy_release: false to delete it unreleased") in text, text
    assert [call["outcome"] for call in asked.calls()].count("unsigned") == 1
    assert "ran" not in [call["outcome"] for call in made.calls()] and _systemctl(made) == []
    assert _destroyed((name,), job, short, save=False, release=False) == EXITS["done"] and vmid not in fake.listed()


def test_a_route_that_cannot_be_used_keeps_every_vm_and_starts_none(fake, job, heard, tmp_path, monkeypatch):
    """The builder's point 6 (review 109's Later 1): nothing is deleted unsaved for a road fault, and a stopped VM is
    not started only to be stopped again."""
    refusal = "the Proxmox host pve cannot be used as the hop to its VMs: set vm_ssh_route: direct"

    async def settle(run, host):
        raise routes.Unusable(refusal)

    monkeypatch.setattr(routes, "settle", settle)
    assert _destroyed(("alpha", "gamma"), job, sessions=tmp_path / "saved") == EXITS["failed"]
    assert {ALPHA, GAMMA} <= fake.listed() and fake.writes() == []
    assert (_status(fake, ALPHA), _status(fake, GAMMA)) == ("running", "stopped")
    ends = _ends(heard)
    assert len(ends) == 2, ends
    for _, text, outcome in ends:
        assert outcome == "failed" and text.startswith(f"{KEPT} - {refusal}"), text


def test_a_vm_unreached_under_direct_is_deleted_said_unsaved(fake, stand, job, heard, tmp_path):
    stand.on(ALPHA, "alpha")
    _nowhere(fake, ALPHA)
    assert _destroyed(("alpha",), job, sessions=tmp_path / "saved") == EXITS["done"], _ends(heard)
    assert ALPHA not in fake.listed() and not (tmp_path / "saved").exists()
    said = _reports(heard)
    unsaved = "Claude Code sessions: not saved, nor its auto memory, if it had any"
    assert f"{unsaved}: alpha at {NOWHERE} did not answer" in said, said
    assert "vm_ssh_route: host carries every connection through the host" in said, said
    _fed(heard)


@pytest.mark.parametrize("forward", ["answer", "prohibited"])
def test_through_the_host_a_vm_is_deleted_unsaved_where_it_is_at_fault_and_kept_where_the_road_is(
    fake, stand, job, heard, tmp_path, short, forward
):
    """The hop's own forward says which: one the host refused to make keeps the VM, in this engine's words; one whose
    connection to the VM was refused is the VM's own fault, and it goes."""
    pve = stand.hop()
    stand.on(ALPHA, "alpha")
    _nowhere(fake, ALPHA)
    _set(ROUTE, "host")
    hop_modes(pve, forward=forward)
    ended = _destroyed(("alpha",), job, short, sessions=tmp_path / "saved")
    said, ends = _reports(heard), _ends(heard)
    if forward == "answer":
        assert ended == EXITS["done"] and ALPHA not in fake.listed(), ends
        assert "the host's connection to it was refused (No route to host)" in said, said
        assert "deleted, with its disks." in said
    else:
        assert ended == EXITS["failed"] and ALPHA in fake.listed(), ends
        [(_, text, _)] = ends
        assert text.startswith(f"{KEPT} - ") and "refused to forward to alpha at" in text, text
        assert "(jump, in the host's" in text and "vm_ssh_jump" not in text, text
        assert "aw status alpha says what the host reports for it" in text, text


class Road:
    """A route whose answers the test gives: each login's, why it failed ("" where it answered) and whether its sshd
    spoke, the forward's verdict and the hop's connection made again."""

    kept = routes.Route.kept
    gone = routes.Route.gone
    _prohibited = routes.Route._prohibited

    def __init__(self, way: str, logins: list[tuple[str, bool]], verdict: dict | None, held: dict | None) -> None:
        self.way, self.logins, self.given, self.held, self.alone = way, logins, verdict, held, 0
        hop = {"label": "pve (root@pve)", "user": "root", "host": "pve", "port": 0, "key": ""}
        self.settled = {"route": "host", "setting": "host", "hop": hop}
        if way != "host":
            self.settled = {"route": "direct", "setting": "direct"}
        self.label = "pve (root@pve)"

    async def targets(self, machines):
        return [SimpleNamespace(hop=object() if self.way == "host" else None, shared=True)]

    async def jumped(self, target):
        return self.way == "jump"

    async def take(self, target, alone):
        self.alone += 1
        why, spoke = self.logins.pop(0)
        return connections.Master(not why, False, why, spoke)

    async def verdict(self, target):
        return self.given

    async def made_again(self):
        return self.held


VM = SimpleNamespace(name="alpha", address="192.0.2.5", identity="agent-warehouse-0a1b")
ENDED = "kex_exchange_identification: Connection closed by remote host"
MANY = "Received disconnect from 192.0.2.5 port 22:2: Too many authentication failures"
CHANGED = "@@@\nWARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!\nHost key verification failed."
DENIED = "user@192.0.2.5: Permission denied (publickey)."
BOOTS = "Connection closed by 192.0.2.5 port 22"
GONE = "channel 0: open failed: connect failed: No route to host\nstdio forwarding failed\n"
SILENT = "no answer within 45 s"
HERE = "ssh: connect to host 192.0.2.5 port 22: "
ANSWERED, MADE = {"why": "answered"}, {"ok": True}
NO_KEY, OTHER = "let in no key this computer's ssh offered it", "its SSH host key is not the one filed under"
NOT_LET_IN, NOT_REACHED = "an SSH server answered for alpha at", "your ssh, with any jump its settings give, did not"
UNANSWERED = "did not answer"


@pytest.mark.parametrize(
    ("way", "logins", "verdict", "held", "end", "words"),
    [
        ("direct", [(DENIED, True), "never"], None, None, "kept", NO_KEY),
        ("direct", [(MANY, True), "never"], None, None, "kept", NO_KEY),
        ("direct", [(CHANGED, True), "never"], None, None, "kept", OTHER),
        ("direct", [(route.UNSIGNED.format(seconds=45.0), True), "never"], None, None, "kept", "touch or confirm"),
        ("direct", [(BOOTS, True), ("", True)], None, None, "reached", ""),
        ("direct", [(BOOTS, True), (ENDED, False), "late"], None, None, "kept", NOT_LET_IN),
        ("direct", [(SILENT, False), "late"], None, None, "unsaved", UNANSWERED),
        ("direct", [(f"{HERE}Connection refused", False), "late"], None, None, "unsaved", UNANSWERED),
        ("direct", [(f"{HERE}Connection timed out", False), "late"], None, None, "unsaved", UNANSWERED),
        ("direct", [(f"{HERE}No route to host", False), "late"], None, None, "unsaved", UNANSWERED),
        ("direct", [(f"{HERE}Network is unreachable", False), "late"], None, None, "kept", NOT_REACHED),
        ("direct", [(f"{HERE}Cannot assign requested address", False), "late"], None, None, "kept", NOT_REACHED),
        ("direct", [("the control directory /x: Permission denied", False), "late"], None, None, "kept", NOT_REACHED),
        ("direct", [("/x/awh-1: Connection refused", False), "late"], None, None, "kept", NOT_REACHED),
        ("jump", [(ENDED, False), ("", True)], None, None, "reached", ""),
        ("jump", [(ENDED, False), "late", (GONE + ENDED, False)], None, None, "unsaved", UNANSWERED),
        ("jump", [(ENDED, False), "late", (f"{GONE}{ENDED}\n{ENDED}", False)], None, None, "kept", NOT_REACHED),
        ("jump", [(ENDED, False), "late", (f"{DENIED}\n{ENDED}", False)], None, None, "kept", NOT_REACHED),
        ("jump", [(SILENT, False), "late", (SILENT, False)], None, None, "kept", NOT_REACHED),
        ("jump", [(ENDED, False), "late", (DENIED, True)], None, None, "kept", NO_KEY),
        ("jump", [(ENDED, False), "late", ("", True), ("", True)], None, None, "reached", ""),
        ("host", [(DENIED, True), "never"], None, None, "kept", NO_KEY),
        ("host", [(BOOTS, True), (ENDED, False), "late"], {"why": "refused"}, None, "kept", NOT_LET_IN),
        ("host", [(CHANGED, False), "never"], {"why": "failed", "said": "x"}, None, "road", "ssh could not use pve"),
        ("host", [(DENIED, False), "never"], {"why": "refused", "said": ""}, None, "unsaved", "it was refused"),
        ("host", [(ENDED, False), "late"], {"why": "prohibited", "said": "x"}, None, "road", "jump, in the host's"),
        ("host", [(ENDED, False), "late"], {"why": "stalled", "said": ""}, None, "road", "a forward of its own to"),
        ("host", [(ENDED, False), "late"], {"why": "silent", "said": ""}, None, "unsaved", "it said nothing to the"),
        ("host", [(ENDED, False), "late"], ANSWERED, {"ok": False, "said": "x"}, "road", "could not be made again"),
        ("host", [(ENDED, False), "late", (ENDED, False)], ANSWERED, MADE, "road", "but not this run's connection"),
        ("host", [(ENDED, False), "late", (SILENT, False)], ANSWERED, MADE, "kept", NOT_LET_IN),
        ("host", [(ENDED, False), "late", (CHANGED, True)], ANSWERED, MADE, "kept", OTHER),
        ("host", [(ENDED, False), "late", ("", True)], ANSWERED, MADE, "reached", ""),
    ],
)
def test_a_vm_goes_unsaved_only_where_its_sshd_was_tried_and_nothing_answered(
    monkeypatch, way, logins, verdict, held, end, words
):
    """The owner's word of 2026-12-04 (card G45): a VM whose sshd answered and whose login failed is kept, whatever ssh
    said of it, and so is one this computer could not dial. One this run started is waited for until late, but not past
    a login no wait changes; a jump of the person's own is heard alone once, when that wait has ended; and through the
    host a forward of its own says whether the road is what fails."""
    road = Road(way, list(logins), verdict, held)
    clock = SimpleNamespace(now=0.0)

    async def answer(ctx, host, reach, reached):
        login = reach.logins.pop(0)
        if reach.logins[:1] == ["late"]:
            reach.logins.pop(0)
            clock.now = destroy.SSHD
        return login

    monkeypatch.setattr(destroy, "_answer", answer)
    monkeypatch.setattr(destroy, "PAUSE", 0.0)
    monkeypatch.setattr(time, "monotonic", lambda: clock.now)
    ctx = SimpleNamespace(cancelled=asyncio.Event())
    reach = destroy._reached(ctx, None, VM, road, True)  # type: ignore[arg-type]
    if end in ("kept", "road"):
        with pytest.raises(destroy.Kept) as found:
            asyncio.run(reach)
        got = found.value.sentence
        assert (found.value.road, found.value.unreached) == (end == "road", end == "kept"), got
        assert "vm_ssh_jump" not in got
    else:
        got = asyncio.run(reach)
        assert isinstance(got, str) is (end == "unsaved"), got
    assert words in str(got) and "WARNING" not in str(got), got
    assert road.logins == (["never"] if "never" in logins else []) and road.alone <= (way == "jump")


MAC = "bc:24:11:00:00:05"
CARD = {"hardware-address": MAC, "ip-addresses": [{"ip-address": VM.address, "ip-address-type": "ipv4"}]}
NO_AGENT = Refused(500, "QEMU guest agent is not running", "x")


@pytest.mark.parametrize(
    ("answers", "end"),
    [
        ([Refused(500, "got timeout", "x"), [CARD], VM.address], "reached"),
        ([NO_AGENT], "unsaved"),
        ([[]], "gave no address"),
        ([[], NO_AGENT], "gave no address"),
        ([[CARD], "", NO_AGENT], "gave no address"),
        ([[CARD], fleet.Shared("x", VM.address)], "another VM reports its address"),
        ([Refused(500, "got timeout", "x")], "got timeout"),
        ([TimedOut("no answer in 15 s")], "no answer in 15 s"),
        ([NO_AGENT, "off"], "no QEMU guest agent configured"),
        ([], "another VM reports its address"),
    ],
    ids="once,silent,none,none then silent,given once,met shared,refused,timed out,turned off,shared".split(","),
)
def test_a_vm_with_no_address_goes_unsaved_only_where_its_agent_is_silent(monkeypatch, answers, end):
    """Reviews 297 and 299: never for one failed call, nor for what another VM's agent says. The address is asked for
    again; an agent that answered once is a VM that is up, and what Proxmox answers for any other reason says nothing of
    the VM."""
    off = "off" in answers
    left = [answer for answer in answers if answer != "off"]

    def asked(*_):
        answer = left.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def config(*_):
        if off:
            left.clear()
        return SimpleNamespace(agent=not off, vmid=ALPHA, values={"agent": "0"})

    client = SimpleNamespace(agent_interfaces=asked, agent_call_most=1.0, config=config)
    monkeypatch.setattr(fleet, "address", asked)
    monkeypatch.setattr(time, "monotonic", lambda: 0.0 if left else destroy.ASKED)
    monkeypatch.setattr(destroy, "PAUSE", 0.0)
    shared = "" if answers else VM.address
    owned = SimpleNamespace(node="pve", vmid=ALPHA)
    target = SimpleNamespace(owned=owned, mac=MAC, shared=shared)
    ctx = SimpleNamespace(cancelled=asyncio.Event())
    address = destroy._address(ctx, SimpleNamespace(client=client), target, False, "x")  # type: ignore[arg-type]
    if end in ("reached", "unsaved"):
        assert asyncio.run(address) == (VM.address if end == "reached" else "")
    else:
        with pytest.raises(destroy.Kept) as found:
            asyncio.run(address)
        assert found.value.unreached and end in found.value.sentence, found.value.sentence
    assert not left


def test_a_vm_whose_address_another_s_agent_reports_too_is_kept(fake, stand, job, heard, tmp_path):
    """Review 297's finding 1: the root of beta chooses what its guest agent says, never what becomes of alpha."""
    made = stand.on(ALPHA, "alpha")
    mac = proxmox.net_mac(str(fake.config(BETA).get("net0", "")))
    _pve(fake.base, "PUT", "fake/agent-answer", vmid=BETA, result=json.dumps(interfaces(mac, made.address)))
    assert _destroyed(("alpha",), job, sessions=tmp_path / "saved", release=True) == EXITS["failed"]
    [(_, text, _)] = _ends(heard)
    assert ALPHA in fake.listed() and text.startswith(KEPT) and "another VM reports its address" in text, text
    assert "set destroy_release: false and destroy_save_sessions: false" in text, text


def test_a_live_connection_whose_command_fails_is_an_sshd_that_answered(monkeypatch):
    async def ensure(target):
        return connections.Master(True, False, "")

    async def run(*_):
        return runner.TimedOut((), "")

    monkeypatch.setattr(runner, "run", run)
    ctx, host = SimpleNamespace(job=None), SimpleNamespace(environ={})
    why, spoke = asyncio.run(destroy._answer(ctx, host, SimpleNamespace(ensure=ensure), None))  # type: ignore[arg-type]
    assert spoke and "a command on its open connection did not end" in why


def test_the_folder_and_the_size_are_held_before_anything_is_sent(fake) -> None:
    for setting, words in (
        ("destroy_sessions_dir=saved/here", "a relative path is not taken"),
        ("destroy_sessions_max_size=lots", "destroy_sessions_max_size is the most one VM's saved sessions may hold"),
    ):
        sent = len(fake.calls())
        ran = fake.destroy("gamma", "--confirm=gamma", settings=(*ON, "--set", setting))
        _ok(ran, EXITS["refused"])
        assert words in _flat(ran.stderr), ran.stderr
        assert len(fake.calls()) == sent and _status(fake, GAMMA) == "stopped"


def test_the_default_folder_is_a_checkout_s_own_or_the_installed_program_s_data_folder(tmp_path) -> None:
    unset = {
        "destroy_sessions_dir": SimpleNamespace(value=""),
        "destroy_sessions_max_size": SimpleNamespace(value="4G"),
    }
    environ = {"HOME": str(tmp_path / "person")}
    assert destroy._saving(unset, environ) == (REPO / ".sessions", 4 * 1024**3)
    data = tmp_path / "person" / ".local" / "share" / "agent-warehouse"
    release = data / "releases" / "v3.0.0"
    release.mkdir(parents=True)
    (release / "release.json").write_text("{}")
    assert paths.kind(release, environ) == "installed"
    assert destroy.sessions_root(release, environ) == data / "sessions"
    given = {**unset, "destroy_sessions_dir": SimpleNamespace(value="/srv/saved")}
    assert destroy._saving(given, environ)[0] == Path("/srv/saved")


ENDED_STOP = (
    "Could not stop gamma again, which this run started for the save or the release (the run was ended before it)"
)
NOT_RESUMED = "Could not start Remote Control again on gamma, paused by this run for the save or the release"


@pytest.mark.parametrize("how", ["a ctrl-c, then ended", "kept, then ended", "at once, a slow read"])
def test_a_body_ended_at_the_stop_again_s_read_says_the_vm_running_and_remote_control_paused(
    fake, stand, job, heard, tmp_path, monkeypatch, how
):
    """Review 171's high: the run ended while the stop again reads the VM it started (a second Ctrl-C after a first at
    the export, a signal in a kept VM's stop again, or the at-once path given a read slower than its seconds): the VM
    is left running with Remote Control paused, and both are said, with the configure that starts Remote Control."""
    gamma = stand.on(GAMMA, "gamma")
    _sessions(gamma.home)
    kept: list = []
    armed: list = []
    real_call = destroy._call

    async def calling(function, *args, **kwargs):
        if armed and getattr(function, "__name__", "") == "current":
            if how != "at once, a slow read":
                kept[1].cancel()
            await asyncio.sleep(60)
        return await real_call(function, *args, **kwargs)

    real_save = export.save

    async def save(*args, **kwargs):
        armed.append(True)
        if how == "kept, then ended":
            return await real_save(*args, **kwargs)
        if how == "a ctrl-c, then ended":
            kept[0].cancelled.set()
        else:
            kept[1].cancel()
        await asyncio.sleep(60)

    if how == "kept, then ended":
        _sends(gamma, b"no archive at all\n")
    monkeypatch.setattr(destroy, "_call", calling)
    monkeypatch.setattr(export, "save", save)
    began = time.monotonic()
    assert _destroyed(("gamma",), job, kept=kept, sessions=tmp_path / "saved") == "cancelled at once", _ends(heard)
    assert time.monotonic() - began < 25
    assert _status(fake, GAMMA) == "running" and ("stop", UNITS[1], True) in _systemctl(gamma), _systemctl(gamma)
    assert not [each for each in _systemctl(gamma) if each[0] == "start"], _systemctl(gamma)
    said = _reports(heard)
    assert ENDED_STOP in said and f"{NOT_RESUMED} (the run was ended before it)" in said, said
    assert _remote_control_next(heard) == ["aw deploy gamma --only configure"], _remote_control_next(heard)


def test_a_stop_again_whose_end_is_not_known_is_never_followed_by_a_resume_but_said(
    fake, stand, job, heard, tmp_path, monkeypatch
):
    """Review 171's medium (probe D): the stop again sent and its end not read (its deadline passed): the VM may be
    stopped, so Remote Control is not started again on it; said, with the configure."""
    gamma = stand.on(GAMMA, "gamma")
    _sessions(gamma.home)
    _sends(gamma, b"no archive at all\n")
    armed: list = []
    real_call = destroy._call
    real_save = export.save

    async def calling(function, *args, **kwargs):
        done = await real_call(function, *args, **kwargs)
        if armed and getattr(function, "__name__", "") == "follow":
            raise TaskTimedOut(args[0], 600.0)
        return done

    async def save(*args, **kwargs):
        armed.append(True)
        return await real_save(*args, **kwargs)

    monkeypatch.setattr(destroy, "_call", calling)
    monkeypatch.setattr(export, "save", save)
    assert _destroyed(("gamma",), job, sessions=tmp_path / "saved") == EXITS["failed"], _ends(heard)
    assert _status(fake, GAMMA) == "stopped" and not [each for each in _systemctl(gamma) if each[0] == "start"]
    said = _reports(heard)
    assert "Could not stop gamma again, which this run started for the save or the release (" in said, said
    assert f"{NOT_RESUMED} ({destroy.STOP_UNKNOWN}): run aw deploy gamma --only configure to start it." in said, said
    assert _remote_control_next(heard) == ["aw deploy gamma --only configure"], _remote_control_next(heard)


def test_a_body_ended_in_the_pause_of_a_vm_this_run_started_stops_it_again_and_asks_no_configure(
    fake, stand, job, heard, tmp_path, monkeypatch
):
    """Review 171's low (probe F): what the pause stopped is not known, but the VM is stopped again, so it gets Remote
    Control back at its next boot: nothing of Remote Control is said, and no configure asked for."""
    gamma = stand.on(GAMMA, "gamma")
    _sessions(gamma.home)
    kept: list = []
    real = runner.run

    async def ending(job, target, words, *rest, **kwargs):
        if destroy.PAUSE_UNITS in words:
            kept[1].cancel()
            await asyncio.sleep(60)
        return await real(job, target, words, *rest, **kwargs)

    monkeypatch.setattr(runner, "run", ending)
    assert _destroyed(("gamma",), job, kept=kept, sessions=tmp_path / "saved") == "cancelled at once", _ends(heard)
    assert _status(fake, GAMMA) == "stopped"
    said = _reports(heard)
    assert "Stopped gamma again, as this run found it" in said and NOT_RESUMED not in said, said
    assert _remote_control_next(heard) == []


def _posts(fake: Fake, written: int) -> list[str]:
    return [entry["path"].rpartition("/")[2] for entry in fake.writes(written) if entry["method"] == "POST"]


@pytest.mark.parametrize("start", ["ends", "runs on"])
@pytest.mark.parametrize("ended", ["ctrl-c", "at once"])
def test_a_run_ended_while_the_start_it_sent_runs_stops_the_vm_again_or_says_it_running(
    fake, stand, job, heard, tmp_path, monkeypatch, ended, start
):
    """Review 174's high: a Ctrl-C, or the at-once end, while the start's task of a VM this run started still runs
    (Proxmox says it stopped until that task ends): the task is followed to its end before the VM is read, and the
    stop sent; or, where it does not end in time, the VM said left running."""
    gamma = stand.on(GAMMA, "gamma")
    _sessions(gamma.home)
    kept: list = []
    timers: list[threading.Timer] = []
    real_call = destroy._call

    def end() -> None:
        _pve(fake.base, "PUT", "fake/task-polls", polls=0)
        _pve(fake.base, "PUT", "fake/task-end")

    async def calling(function, *args, **kwargs):
        done = await real_call(function, *args, **kwargs)
        if getattr(function, "__name__", "") == "start" and not timers:
            timers.append(threading.Timer(1.0 if start == "ends" else 8.0, end))
            timers[0].start()
            if ended == "at once":
                kept[1].cancel()
                return done
            kept[0].cancelled.set()
            kept[0].stopping.set()
            if start == "runs on":
                asyncio.get_running_loop().call_later(3.0, kept[1].cancel)
        return done

    monkeypatch.setattr(destroy, "_call", calling)
    _pve(fake.base, "PUT", "fake/task-polls", polls=10**6)
    written = len(fake.writes())
    try:
        result = _destroyed(("gamma",), job, kept=kept, sessions=tmp_path / "saved")
    finally:
        timers[0].join()
    said = _reports(heard)
    if start == "ends":
        assert result == ("cancelled at once" if ended == "at once" else EXITS["cancelled"]), _ends(heard)
        assert _posts(fake, written) == ["start", "stop"] and _status(fake, GAMMA) == "stopped", said
        assert "Stopped gamma again, as this run found it" in said, said
    else:
        assert result == "cancelled at once", _ends(heard)
        assert _posts(fake, written) == ["start"] and _status(fake, GAMMA) == "running"
        assert ENDED_STOP in said and NOT_RESUMED not in said, said


def test_a_start_whose_end_is_still_not_known_says_the_vm_may_run(fake, stand, job, heard, tmp_path, monkeypatch):
    """The start's task past its deadline, followed again by the stop again and still not ended: the VM read stopped
    may yet run, so it is said, with the way to stop it by hand."""
    gamma = stand.on(GAMMA, "gamma")
    _sessions(gamma.home)
    real_call = destroy._call

    async def calling(function, *args, **kwargs):
        if getattr(function, "__name__", "") == "follow" and args[0].kind == "start":
            raise TaskTimedOut(args[0], 600.0)
        return await real_call(function, *args, **kwargs)

    monkeypatch.setattr(destroy, "_call", calling)
    _pve(fake.base, "PUT", "fake/task-polls", polls=10**6)
    written = len(fake.writes())
    try:
        assert _destroyed(("gamma",), job, sessions=tmp_path / "saved") == EXITS["failed"], _ends(heard)
        assert _posts(fake, written) == ["start"] and _status(fake, GAMMA) == "stopped"
    finally:
        _pve(fake.base, "PUT", "fake/task-polls", polls=0)
        _pve(fake.base, "PUT", "fake/task-end")
    said = _reports(heard)
    assert "Could not stop gamma again, which this run started for the save or the release (" in said, said
    assert "Stopped gamma again" not in said, said


def test_a_stop_again_sent_then_cut_says_nothing_of_the_vm_or_remote_control(
    fake, stand, job, heard, tmp_path, monkeypatch
):
    """Review 174's medium: the run ended once the stop again was sent, while it is followed: the VM is being
    stopped, so neither it nor Remote Control is said left, and no configure is asked for."""
    gamma = stand.on(GAMMA, "gamma")
    _sessions(gamma.home)
    _sends(gamma, b"no archive at all\n")
    kept: list = []
    armed: list = []
    real_call = destroy._call
    real_save = export.save

    async def calling(function, *args, **kwargs):
        if armed and getattr(function, "__name__", "") == "follow":
            kept[1].cancel()
            await asyncio.sleep(60)
        return await real_call(function, *args, **kwargs)

    async def save(*args, **kwargs):
        armed.append(True)
        return await real_save(*args, **kwargs)

    monkeypatch.setattr(destroy, "_call", calling)
    monkeypatch.setattr(export, "save", save)
    written = len(fake.writes())
    assert _destroyed(("gamma",), job, kept=kept, sessions=tmp_path / "saved") == "cancelled at once", _ends(heard)
    assert _posts(fake, written) == ["start", "stop"]
    said = _reports(heard)
    assert "Could not stop gamma again" not in said and NOT_RESUMED not in said, said
    assert _remote_control_next(heard) == []


def test_a_pause_ended_then_a_stop_again_cut_at_its_read_says_remote_control_too(
    fake, stand, job, heard, tmp_path, monkeypatch
):
    """Review 174's medium: the run ended during the pause (what it stopped not known, no unit recorded), then the
    stop again cut at its read: the VM is said left running, and Remote Control with the configure that starts it."""
    gamma = stand.on(GAMMA, "gamma")
    _sessions(gamma.home)
    kept: list = []
    armed: list = []
    real = runner.run
    real_call = destroy._call

    async def ending(job, target, words, *rest, **kwargs):
        if destroy.PAUSE_UNITS in words:
            armed.append(True)
            kept[1].cancel()
            await asyncio.sleep(60)
        return await real(job, target, words, *rest, **kwargs)

    async def calling(function, *args, **kwargs):
        if armed and getattr(function, "__name__", "") == "current":
            await asyncio.sleep(10)
        return await real_call(function, *args, **kwargs)

    monkeypatch.setattr(runner, "run", ending)
    monkeypatch.setattr(destroy, "_call", calling)
    assert _destroyed(("gamma",), job, kept=kept, sessions=tmp_path / "saved") == "cancelled at once", _ends(heard)
    assert _status(fake, GAMMA) == "running"
    said = _reports(heard)
    assert ENDED_STOP in said and f"{NOT_RESUMED} (the run was ended before it)" in said, said
    assert _remote_control_next(heard) == ["aw deploy gamma --only configure"], _remote_control_next(heard)


@pytest.mark.parametrize("how", ["cancelled in its call", "unanswered"])
def test_a_start_with_no_task_back_says_the_vm_may_run(fake, stand, job, heard, tmp_path, monkeypatch, how):
    """Review 178's medium: a start with no task back, the run ended at once while its call ran, or its request sent
    and answered by none: there is nothing to follow, so the VM read stopped may yet run; said."""
    gamma = stand.on(GAMMA, "gamma")
    _sessions(gamma.home)
    kept: list = []
    real_call = destroy._call

    async def calling(function, *args, **kwargs):
        if getattr(function, "__name__", "") == "start":
            if how == "cancelled in its call":
                kept[1].cancel()
                await asyncio.sleep(60)
            await real_call(function, *args, **kwargs)
            raise Unknown("the start was sent and no answer came")
        return await real_call(function, *args, **kwargs)

    monkeypatch.setattr(destroy, "_call", calling)
    _pve(fake.base, "PUT", "fake/task-polls", polls=10**6)
    written = len(fake.writes())
    try:
        ended = _destroyed(("gamma",), job, kept=kept, sessions=tmp_path / "saved")
        assert ended == ("cancelled at once" if how == "cancelled in its call" else EXITS["failed"]), _ends(heard)
        assert _status(fake, GAMMA) == "stopped"
    finally:
        _pve(fake.base, "PUT", "fake/task-polls", polls=0)
        _pve(fake.base, "PUT", "fake/task-end")
    assert _posts(fake, written) == ([] if how == "cancelled in its call" else ["start"])
    said = _reports(heard)
    assert f"save or the release ({destroy.START_UNKNOWN}): stop it in the Proxmox web interface." in said, said
    assert "Stopped gamma again" not in said, said
