"""A VM configured by the new engine, the frame: lib/claude_vm/engine/configure.py, and deploy's branch --only configure
in lib/claude_vm/engine/deploy.py (card G4; docs/architecture/engine/4-engine.md §16.4).

Without the fake: the parts a configure asks for and runs (Plan), the stage a record takes (finished only once one
configure ran all six of today's parts), the home read from getent's line, and the failures heard from layer 1's events.
Layer 2's own parts, Tailscale last and the alias, are tests/unit/test_aw_configure_parts.py's (card G9); here every run
in this process has layer 2's steps none (Swapped), so that the frame is what is held.

On a whole fleet folder against the fake Proxmox, each VM made first by G3's `aw deploy --only provision` and reached at
a stand-in machine (tests/unit/aw_machine.py), its key filed under its identity. Through `aw deploy` as a person runs
it: a stopped VM left stopped and never reached; a VM with no key filed refused before any connection, with the line
that files it; a VM the fleet may not
change refused before any connection where it is named, and left out and said where none is. Beside a run's locks held
in this process: a configure that names no VM refused beside a run on one, as are a configure and a provision of delta,
and a configure of delta beside a run that holds the whole fleet. In this process, through the frame, the system play
swapped for a play of one task a part that touches only the stand-in's own directory and run over F3's test-only local
connection (F30's layer1_host), which the test alone hands layer 1 (the real roles converge only in F6's
molecule/system/ scenario, never here): a VM left by G3 has its three parts run and, layer 2's steps none, becomes
finished, its digest recorded, its user's home and workspace read, every connection to it by its
identity, its key checked strictly and the person's vm_ssh_options given; --tags common runs that part alone and --tags
with no names finds every VM (2.x's test_configure_tags.py's case); a failed task fails the VM naming the task,
cloud-init's in this engine's lines; a callback of the product's name beside the play, which ran in its place, refused;
every secret the run holds struck from what layer 1 says; a stopped VM started where the plan says, and a stop during
its agent's wait ending it stopped; a task that failed as the stop came still the VM's failure, drawn failed (review
83's finding 3); a whole configure's digest recorded, the next one leaving layer 1 out where nothing is due and the
read is the same, and a due state running it, the digests cleared before it and a failure recording none (card F28).
Through the kit at a terminal, the play swapped the same way in the run's own process (aw_kit.Layer1): a Ctrl-C in the
middle of a task of layer 1's child drawn stopped, never failed (the first checkpoint's finding 3). And, over the
stand-in's real SSH connection (as G7 proved its route), a configure through the stand-in hop reaches the VM only
through it, and with the hop's login refused stops before the VM.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import functools
import hashlib
import json
import os
import re
import shlex
import shutil
import tempfile
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_kit import Layer1, aw_at_a_terminal, run_aw
from aw_machine import (
    LOOPBACK,
    SSH_FOLDER,
    Machine,
    _made_up_key,
    also_takes,
    hop,
    hop_modes,
    layer1_host,
    ssh_stand_in,
)
from fleet_fixture import ROUTE, Template
from harness import REPO, _pve
from live_kit import ESCAPES, SYNC_ON
from pki import proxmox_pki
from test_aw_claims import _theirs
from test_aw_create import FIRST, SECOND, Made, _making, _ok, _open
from test_aw_create import _ends as _job_ends
from test_aw_routes import _set

from claude_vm import route
from claude_vm.cli import parse
from claude_vm.engine import claims, configure, deploy, fleet, routes
from claude_vm.engine.record import Record
from claude_vm.fleet import hosts, overrides, paths, sealed, secrets, vaultkey
from claude_vm.guest import desired, keylines, layer1, remote, system
from claude_vm.hosts.model import Request
from claude_vm.pve import record as block
from claude_vm.runs import detached, locks, model, rundir
from claude_vm.runs import job as jobs
from claude_vm.schema.rules import CONFIGURE_ROLES
from claude_vm.schema.words import EXITS
from claude_vm.secret import MARK, Secret
from claude_vm.ssh import hostkeys, runner

CONFIGURE_PY = REPO / "lib" / "claude_vm" / "engine" / "configure.py"
# The UUID of a VM no stand-in is: a record that names it is a copy of another VM's notes.
OTHER_UUID = "0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0"
# A made-up VMs' password, for the one test that puts one in the vault.
BECOME = "f24 configure's made-up password"


# ---------------------------------------------------------------- without the fake ----


def test_a_configure_asks_every_part_unless_tags_name_some_and_runs_layer_1_s_alone() -> None:
    every = configure.Plan.read()
    assert every.parts == CONFIGURE_ROLES
    # Tailscale's part, its package, is the play's, and runs last, with its join (layer 2's), never among these.
    assert every.system_parts == configure.SYSTEM_PARTS == ("common", "vscode_server", "dev_tools")
    assert system.PARTS == (*configure.SYSTEM_PARTS, "tailscale")
    assert configure.LAYER_2 == ("claude_code", "github_projects", "tailscale")
    # Named in any order: in today's order, the play's parts alone run.
    named = configure.Plan.read("dev_tools,common")
    assert (named.parts, named.system_parts) == (("common", "dev_tools"), ("common", "dev_tools"))
    assert configure.Plan.read("common", True).start is True and configure.Plan.read("common", "yes").start is False
    with pytest.raises(ValueError):
        configure.Plan.read("nginx")


def test_the_stage_is_finished_only_once_one_configure_ran_all_six_parts() -> None:
    assert configure.stage_after(system.PARTS) is None
    assert configure.stage_after(("common",)) is None and configure.stage_after(()) is None
    assert configure.stage_after(CONFIGURE_ROLES) == "finished"
    assert configure.stage_after(tuple(reversed(CONFIGURE_ROLES))) == "finished"


def test_the_home_is_getent_s_sixth_field_an_absolute_path() -> None:
    assert configure.home_of(["dev:x:1000:1000:dev:/home/dev:/bin/bash"], "dev") == "/home/dev"
    assert configure.home_of(["devs:x:1:1::/srv/devs:/bin/sh", "dev:x:2:2::/opt/dev:/bin/sh"], "dev") == "/opt/dev"
    for lines in ([], ["dev:x:1000:1000:dev:home/dev:/bin/bash"], ["dev:x:1000"], ["other:x:1:1::/home/o:/bin/sh"]):
        with pytest.raises(ValueError):
            configure.home_of(lines, "dev")


def _event(kind: str, machine: str | None, **data: object) -> jobs.Event:
    return jobs.Event(0.0, kind, machine, "t", data)


def test_the_failures_heard_are_layer_1_s_failed_tasks_by_machine() -> None:
    heard = configure.Failures()
    one, two = "agent-warehouse-" + OTHER_UUID, "agent-warehouse-" + OTHER_UUID.replace("0f", "1f", 1)
    heard(_event("step", one, status="failed", task="Check the disk", message="full"))
    # An ignored failure, an item's, a verb's own step, and another kind of event: none is the machine's failure.
    heard(_event("step", two, status="failed", task="ignored", message="", ignored=True))
    heard(_event("step", two, status="failed", task="an item", message="", item="x"))
    heard(_event("step", two, status="failed", stage="configure"))
    heard(_event("report", two, status="failed", task="a report"))
    heard(_event("step", two, status="unreachable", task="Gather", message="no route"))
    assert heard.found == {one: ("Check the disk", "full"), two: ("Gather", "no route")}


def test_only_a_vm_that_succeeded_gives_its_home_and_workspace_for_its_alias() -> None:
    target = SimpleNamespace(name="delta", identity="agent-warehouse-" + OTHER_UUID)
    read = configure.Configuring(None, None, None, configure.Plan(), target, configure.Failures())
    read.stage, read.home, read.workspace = "unfinished", "/home/dev", "/home/dev/projects"
    done = read.outcome("succeeded")
    assert (done.outcome, done.stage, done.home, done.workspace, done.ok) == (
        "succeeded",
        "unfinished",
        "/home/dev",
        "/home/dev/projects",
        True,
    )
    for outcome in ("failed", "cancelled", "left stopped"):
        ended = read.outcome(outcome)
        assert (ended.home, ended.workspace, ended.ok) == ("", "", outcome == "left stopped"), outcome


def test_configure_names_no_test_connection_nor_a_first_use() -> None:
    text = CONFIGURE_PY.read_text()
    for name in ("test_connection", "test_collections", "first_use", "runner.machine", "ansible_"):
        assert name not in text, name


# ---------------------------------------------------------------- against the fake ----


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
def made(home, tmp_path, pki, worker_fleet) -> Iterator[Made]:
    """A whole fleet against the fake, as test_aw_create.py's: the template in the pool, this computer's key in its
    home, the guests' agents answering at once."""
    yield from _making(home, tmp_path, pki, True, worker_fleet)


def _provisioned(made: Made, *names: str) -> dict[str, tuple[int, Machine]]:
    """names made by G3's provision, each at a stand-in machine: by name, its VMID and its machine."""
    machines = [made.stand_in(f"m{index}", vmid) for index, vmid in enumerate((FIRST, SECOND)[: len(names)])]
    _ok(made.deploy(*names))
    found = {}
    for vmid, each in zip((FIRST, SECOND), machines, strict=False):
        record = made.record(vmid)
        assert (record.stage, record.provisioned, record.keyed, record.converged) == ("unfinished", True, True, "")
        found[record.name] = (vmid, each)
    return found


def _aw(made: Made, *words: str):
    """aw deploy <words> as a person runs it, the stand-in ssh first on its PATH."""
    return run_aw("deploy", *words, home=made.home, first_on_path=(made.root / SSH_FOLDER,), timeout=180)


def _said(ran) -> str:
    """What a run said, its lines as the live view wraps them joined again."""
    return " ".join((ran.stdout + ran.stderr).split())


def test_a_stopped_vm_is_left_stopped_and_never_reached(made) -> None:
    [(vmid, machine)] = _provisioned(made, "delta").values()
    _pve(made.base, "POST", f"nodes/pve/qemu/{vmid}/status/stop")
    calls, sent = len(machine.calls()), len(made.sent())
    ran = _aw(made, "delta", "--only", "configure")
    _ok(ran)
    assert 'VM "delta" (VMID 9001) is stopped, so it was left as it is and not configured' in _said(ran)
    assert "or run aw deploy delta --start, which starts it and finishes its deploy" in _said(ran)
    assert made.status(vmid) == "stopped" and made.writes(sent) == [] and len(machine.calls()) == calls


def test_a_keyed_vm_with_no_key_here_or_in_the_vault_is_refused_before_any_connection(made) -> None:
    """The vault is a copy made before the VM, so it holds no key of the VM's, as the known-hosts file holds none."""
    vault = sealed.path(paths.home(REPO))
    older = vault.read_bytes()
    [(vmid, machine)] = _provisioned(made, "delta").values()
    vault.write_bytes(older)
    filed = made.home / ".ssh" / "agent-warehouse.known_hosts"
    filed.write_text("".join(line + "\n" for line in made.filed() if line != machine.line))
    calls, sent = len(machine.calls()), len(made.sent())
    ran = _aw(made, "delta", "--only", "configure")
    _ok(ran, EXITS["failed"])
    assert "delta's SSH host key was filed before" in _said(ran) and machine.identity in _said(ran)
    assert "Run aw deploy delta --only provision on the computer that made it" in _said(ran)
    assert "copy the fleet's folder" in _said(ran) and "aw deploy delta --only configure again" in _said(ran)
    assert len(machine.calls()) == calls and made.writes(sent) == []


def test_a_vm_the_fleet_may_not_change_is_refused_named_and_left_out_unnamed_before_any_connection(made) -> None:
    [(vmid, machine)] = _provisioned(made, "delta").values()
    # Its notes a copy of another VM's: a record that names another UUID, provisioned as G3 leaves one.
    copy = Record(kind=fleet.KIND, uuid=OTHER_UUID, name="delta", stage="unfinished", provisioned=True)
    _pve(made.base, "PUT", f"nodes/pve/qemu/{vmid}/config", description=block.render("", copy.fields()))
    calls, sent = len(machine.calls()), len(made.sent())
    ran = _aw(made, "delta", "--only", "configure")
    _ok(ran, EXITS["refused"])
    assert f"error: the record in VM {vmid}'s notes" in _said(ran) and "never changed or deleted" in _said(ran)
    ran = _aw(made, "--only", "configure")
    _ok(ran)
    assert f"Left out: the record in VM {vmid}'s notes" in _said(ran), _said(ran)
    assert len(machine.calls()) == calls and made.writes(sent) == []


@contextlib.contextmanager
def _holding(*names: str) -> Iterator[jobs.Job]:
    """A run beside the test's, its locks held in this process as a run's are: each VM named's, under the fleet's
    shared, or the fleet's whole where none is. Let go, and its job dropped, at the end."""
    holder = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "deploy", "aw deploy", "pve", list(names), {"kind": "terminal"}, True
    )
    try:
        locks.take(holder, "machines", [("pve", name) for name in names], "machine")
        yield holder
    finally:
        locks._let_go(jobs._key(holder.folder))
        jobs.drop(holder)


def test_a_configure_that_names_no_vm_holds_the_fleet_s_lock_whole_and_one_that_names_one_its_lock(made) -> None:
    # Two runs never configure one VM at once (review 75's finding 1, its probe P8): a configure that names none
    # reaches every VM, so it is refused beside any run on one, and one that names delta beside a run that holds the
    # whole fleet.
    [(vmid, machine)] = _provisioned(made, "delta").values()
    calls, sent = len(machine.calls()), len(made.sent())
    with _holding("delta") as holder:
        ran = _aw(made, "delta", "--only", "configure")
        _ok(ran, EXITS["refused"])
        assert f"error: delta on pve is held by job {holder.id}" in _said(ran), _said(ran)
        ran = _aw(made, "--only", "configure")
        _ok(ran, EXITS["refused"])
        assert "error: runs on machines of this fleet are under way, and this run needs the whole fleet" in _said(ran)
        ran = _aw(made, "delta", "--only", "provision")
        _ok(ran, EXITS["refused"])
        assert f"error: delta on pve is held by job {holder.id}" in _said(ran), _said(ran)
    with _holding() as holder:
        ran = _aw(made, "delta", "--only", "configure")
        _ok(ran, EXITS["refused"])
        assert f"error: the fleet is held by job {holder.id}" in _said(ran), _said(ran)
    assert len(machine.calls()) == calls and made.writes(sent) == []
    assert made.record(vmid).converged == ""


# ---------------------------------------------------------------- the frame, in this process ----

# The play a test runs in system.yml's place: one task a part, each tagged with its part, touching a file of its own in
# the machine's home by a module's path option, which the module expands on the machine.
TOUCHED = "ran-{part}"


# A key's fingerprint --remove-key names, which no line of the stand-in holds.
REMOVED = "SHA256:VuCrzCgeFJdAXFzVbn7iuTlLv6paTsaO8S1mXyLsHQA"


def _tasks() -> list[dict]:
    return [
        {
            "name": f"Converge {part}",
            "ansible.builtin.file": {"path": f"~/{TOUCHED.format(part=part)}", "state": "touch", "mode": "0600"},
            "tags": [part],
        }
        for part in system.PARTS
    ]


@pytest.fixture
def job(made) -> Iterator[jobs.Job]:
    """A job of this process's own with its run's directory, as the run that configures has; gone after."""
    made_job = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "deploy", "deploy delta", "pve", ["delta"], {"kind": "terminal"}, True
    )
    rundir.make(made_job)
    yield made_job
    rundir.remove(made_job)
    jobs.drop(made_job)


@pytest.fixture
def heard(job) -> list[jobs.Event]:
    """Every event the run emits."""
    found: list[jobs.Event] = []
    job.listen(found.append)
    return found


class Swapped:
    """The system play swapped for a play of the test's own, in its own folder, which layer 1 takes the play's names
    for, and layer 2's steps none; and layer 1's run wrapped to hand it F3's test-only local connection on the machine
    its target names - the test's alone to give - with every call it was given kept; the helper's present read as found
    says."""

    def __init__(self, monkeypatch, folder: Path, local: bool) -> None:
        self.folder = folder
        folder.mkdir(parents=True)
        self.play = folder / "system.yml"
        self.write(_tasks())
        monkeypatch.setattr(system, "PLAY", self.play)
        monkeypatch.setattr(layer1, "PLAY_NAMES", {**layer1.PLAY_NAMES, self.play: system.NAMES})
        monkeypatch.setattr(configure, "layer_2", lambda part: ())
        self.machines: dict[str, Machine] = {}
        # A machine that does not answer is given up on in seconds here, not SSHD's three minutes.
        monkeypatch.setattr(configure, "SSHD", 5.0)
        monkeypatch.setattr(configure, "PAUSE", 0.2)
        self.calls: list[dict] = []
        real = layer1.run

        async def run(job, target, play, variables_file=None, **given):
            assert "test_connection" not in given and "test_collections" not in given, given
            self.calls.append({"target": target, "play": play, "variables": variables_file, **given})
            if local:
                given["test_connection"] = layer1_host(self.machines[target.identity])
            return await real(job, target, play, variables_file, **given)

        monkeypatch.setattr(layer1, "run", run)
        # What the helper's present finds on the machine, None (not read) unless a test sets it, a read not due ended's
        # where set; each read's due kept.
        self.found: desired.Found | None = None
        self.ended: desired.Found | None = None
        self.reads: list[bool] = []

        async def read(job, target, user, ask, *, due, **given):
            self.reads.append(due)
            return self.ended if self.ended is not None and not due else self.found

        monkeypatch.setattr(desired, "read", read)

    def write(self, tasks: list[dict]) -> None:
        self.play.write_text(json.dumps([{"hosts": "all", "gather_facts": False, "tasks": tasks}]))


@pytest.fixture
def swapped(monkeypatch, tmp_path, made, engine_guard) -> Swapped:
    """The play swapped and layer 1 over the local connection; the stand-in ssh first on this process's PATH."""
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    return Swapped(monkeypatch, tmp_path / "play", True)


def _configured(
    names: tuple[str, ...],
    plan: configure.Plan,
    job: jobs.Job,
    short: Path | None = None,
    kept: list | None = None,
    *,
    aliased: bool = True,
    probe: str = "",
) -> tuple[configure.Configured, ...]:
    """The frame run in this process, against the fleet's host as a run opens it: its environment's HOME short where
    given, short enough for a shared connection's socket in its .ansible/cp; its context put in kept, where given; its
    aliases off where aliased is false, as claude_ssh_config: false has them; its home handed as a controller's, the
    probe key's line on it, where probe is given (card L93)."""
    where = paths.home(REPO)

    async def body() -> tuple[configure.Configured, ...]:
        ctx = SimpleNamespace(
            job=job, cancelled=asyncio.Event(), stopping=threading.Event(), emit=job.emit, shield=_open
        )
        if kept is not None:
            kept.append(ctx)
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            environ = opened.environ if short is None else {**opened.environ, "HOME": str(short)}
            host = dataclasses.replace(opened, environ=environ, aliases=opened.aliases and aliased)
            if probe:
                layers = functools.partial(overrides.read, host.home)
                handed = paths.Handed("", "", "", layers, controller="c")
                host = dataclasses.replace(host, home=dataclasses.replace(host.home, handed=handed), reader=probe)
            return await configure.configure(ctx, host, names, plan)

    return asyncio.run(body())


def _fed(heard: list[jobs.Event]) -> model.Run:
    """The run's events as its live view's model takes them: each accepted, as configure declares its steps."""
    run = model.Run(configure.DECLARED, 0.0)
    for event in heard:
        run.feed(event, 1.0)
    return run


def _ran(machine: Machine) -> list[list[str]]:
    """The words of every connection the stand-in ssh made to machine."""
    return [call["argv"] for call in machine.calls() if call["outcome"] == "ran"]


def _reports(heard: list[jobs.Event]) -> list[str]:
    return [event.text for event in heard if event.kind == "report"]


def _ends(heard: list[jobs.Event]) -> list[tuple[str | None, str, object]]:
    return [(event.machine, event.text, event.data.get("outcome")) for event in heard if event.kind == "end"]


def test_a_vm_left_by_provision_runs_its_three_parts_and_with_layer_2_s_steps_none_becomes_finished(
    made, job, heard, swapped
) -> None:
    [(vmid, machine)] = _provisioned(made, "delta").values()
    _set("vm_ssh_options", {"ServerAliveInterval": "7"})
    swapped.machines[machine.identity] = machine
    calls, sent = len(machine.calls()), len(made.sent())
    [done] = _configured(("delta",), configure.Plan.read(), job)
    assert (done.name, done.identity) == ("delta", machine.identity)
    assert (done.outcome, done.stage) == ("succeeded", "finished")
    # Each part of layer 1 ran, given as the child's tags, and the variables made for those parts alone.
    for part in configure.SYSTEM_PARTS:
        assert (machine.home / TOUCHED.format(part=part)).is_file(), part
    assert not (machine.home / TOUCHED.format(part="tailscale")).exists()
    [call] = swapped.calls
    assert call["tags"] == configure.SYSTEM_PARTS and call["play"] == swapped.play and call["host_flag"] == ""
    assert call["target"].identity == machine.identity and call["target"].routed_as == "direct"
    variables = json.loads(call["variables"].read_text())
    assert {"common_user", "vscode_server_user", "dev_tools_user"} <= set(variables)
    # The machine's hostname is the name a person chose, never its identity; every string wrapped, as F36 writes it.
    assert variables["common_hostname"] == {"__ansible_unsafe": "delta"}
    assert not [name for name in variables if name.startswith("ansible_")]
    # Its user's real home and its workspace, read over its connection, for G8's alias.
    assert (done.home, done.workspace) == (str(machine.home), f"{machine.home}/projects")
    # Every part ran, so the stage is finished, in one write with its digest, nothing read of it; no line says a part
    # was not run.
    assert not [line for line in _reports(heard) if "were not run" in line], _reports(heard)
    # Between the run's line on it and its clearing (card G22: tests/unit/test_aw_claims.py).
    assert len(made.writes(sent)) == 3 and made.record(vmid).stage == "finished"
    assert block.DIGEST.fullmatch(made.record(vmid).converged) and made.record(vmid).present == ""
    assert made.record(vmid).job == ""
    # Every connection to it by its identity, its key checked strictly in the product's file, with the person's own
    # options.
    words = [call["argv"] for call in machine.calls()[calls:] if call["outcome"] == "ran"]
    assert words
    for argv in words:
        assert f"HostKeyAlias={machine.identity}" in argv and "StrictHostKeyChecking=yes" in argv, argv
        assert "BatchMode=yes" in argv and "ServerAliveInterval=7" in argv, argv
        assert any(word.startswith("UserKnownHostsFile=") and "agent-warehouse.known_hosts" in word for word in argv)
    assert [argv for argv in words if "getent passwd dev" in " ".join(argv)], words
    # The model takes every event: configure's steps declared, layer 1's as lines of work.
    fed = _fed(heard)
    assert fed.outcomes[machine.identity].outcome == "succeeded"
    assert ("delta" in fed.name(machine.identity)) and _ends(heard) == [
        (machine.identity, "configured, finished", "succeeded")
    ]


@pytest.mark.parametrize(("starter", "minutes"), [({}, 0), ({detached.SERVER: "0123456789abcdef"}, 30)])
def test_a_vm_an_agent_s_run_made_turns_itself_off_after_the_setting_s_minutes_and_a_person_s_never(
    made, job, swapped, starter, minutes
) -> None:
    """Who made the VM as its create recorded it, in what the configure hands layer 1."""
    machine = made.stand_in("one", FIRST)
    words = ("deploy", "delta", "--only", "provision", "--detach")
    ran = run_aw(*words, home=made.home, env=starter, first_on_path=(made.root / SSH_FOLDER,), timeout=180)
    _ok(ran)
    making = jobs.find(paths.jobs_dir(paths.home(REPO)), ran.stdout.splitlines()[0])
    end = time.monotonic() + 180
    while jobs.lock_held(making) and time.monotonic() < end:
        time.sleep(0.1)
    where = paths.home(REPO)
    overrides.set(where, "agents_vm_idle_shutdown_minutes", 30, None, overrides.read(where, None).fleet.digest)
    swapped.machines[machine.identity] = machine
    [done] = _configured(("delta",), configure.Plan.read(), job)
    assert done.outcome == "succeeded"
    [call] = swapped.calls
    assert json.loads(call["variables"].read_text())["common_idle_shutdown_minutes"] == minutes


def test_a_configure_at_a_controller_makes_the_vm_s_read_job_account_once_its_home_is_read(
    made, job, heard, swapped, monkeypatch
) -> None:
    """Card L93: a VM's configure at a controller (its home handed, the probe key's line on its host) makes the read
    job's account aw-reader (account.reader, here a recorder: test_aw_made_vm_read.py holds the verb) through layer 1's
    login, for the VM user and the workspace its home gives."""
    from claude_vm.guest import account

    [(_, machine)] = _provisioned(made, "delta").values()
    swapped.machines[machine.identity] = machine
    probe = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGZha2UtcmVhZGVyLWtleS1mb3ItdGhlLXRlc3Rz"
    asked: list[tuple[str, ...]] = []

    async def reader(job_, target, key, person, folder, **_):
        asked.append((target.account, f"{key.type} {key.data}", person, folder))
        return account.Made(True, ("account", "rule", "keys"), 0, 0)

    monkeypatch.setattr(configure.automated, "reader", reader)
    [done] = _configured(("delta",), configure.Plan.read(), job, aliased=False, probe=probe)
    assert done.outcome == "succeeded", _ends(heard)
    [call] = swapped.calls
    assert asked == [(call["target"].account, probe, "dev", done.workspace)], asked


def _logins(machine: Machine, since: int) -> list[tuple[str, str]]:
    """Each connection the stand-in ssh was asked for since that many calls: the account it named and its words."""
    found = []
    for call in machine.calls()[since:]:
        argv = call["argv"]
        assert not str(call["outcome"]).startswith("refused"), call
        if "-l" in argv:
            found.append((argv[argv.index("-l") + 1], " ".join(argv)))
    return found


def test_an_automation_account_is_cloud_init_s_and_layer_1_s_login_and_the_person_s_the_rest_s(
    made, job, heard, swapped, monkeypatch
) -> None:
    """Card F23: with vm_automation_user set, the create sends it as ciuser, takes the host key logged in as it, and
    records it; a run whose setting names another account than the record is refused, naming both (review 357's H2);
    configure's layer 1 logs in as it, and layer 2's steps, the VPN's join, the home and the alias as vm_user (H5); and
    --remove-key reads each account, the person's first, and takes the key off each that holds it, a VM neither of
    whose accounts holds it going on, said with what its listing says (K14c; review 502's L1); and a removal refused
    at the second account fails the VM, saying what was taken from the first and the line to run again (review 502's
    L2 and M1)."""
    where = paths.home(REPO)
    digest = overrides.set(where, "vm_automation_user", "aw", None, overrides.read(where, None).fleet.digest)
    machine = made.stand_in("m0", FIRST)
    also_takes(made.root, machine, "aw")
    _ok(made.deploy("delta"))
    assert (made.config(FIRST)["ciuser"], made.record(FIRST).automation) == ("aw", "aw")
    assert {who for who, _ in _logins(machine, 0)} == {"aw"}
    swapped.machines[machine.identity] = machine
    ran: list[tuple[str, tuple[str, ...]]] = []
    aliased: list[str] = []
    holders: set[str] = set()
    taken: list[str] = []
    refusing: set[str] = set()
    nothing = (
        "this computer's ssh offers delta the identities ssh -G names for it, so this run cannot tell that no key to"
        " remove is its own: nothing was removed"
    )

    async def steps(self, reached, done) -> None:
        ran.append((reached.account, tuple(each.name for each in done)))

    async def alias(self, reached) -> None:
        aliased.append(reached.account)

    async def holding(job, target, fingerprint, **given):
        taken.append(target.account)
        word = ".ssh/authorized_keys"
        line = keylines.KeyLine(word, 1, fingerprint, False, None, None, False)
        lines = (line,) if target.account in holders else ()
        listed = keylines.Listed((keylines.File(word, "read"),), lines, keylines.DEFAULTED, (), command=True)
        return keylines.Holding(fingerprint, listed)

    async def remove(job, target, *, given, **more):
        if target.account in refusing:
            raise keylines.Refused(nothing)
        return keylines.Removed((keylines.File(".ssh/authorized_keys", "removed", count=1),), keylines.SSHD)

    monkeypatch.setattr(configure.Configuring, "_steps", steps)
    monkeypatch.setattr(configure.Configuring, "_alias", alias)
    monkeypatch.setattr(keylines, "holding", holding)
    monkeypatch.setattr(keylines, "remove", remove)
    plan = _plan_of(["deploy", "delta", "--only", "configure", "--remove-key", REMOVED])
    # The setting unset after the VM was made with aw: the create and configure refuse it, reaching nothing.
    digest = overrides.unset(where, "vm_automation_user", None, digest)
    calls = len(machine.calls())
    moved = "delta was made with the automation account aw, and vm_automation_user names none"
    again = made.deploy("delta")
    assert again.returncode != 0 and moved in " ".join(again.stdout.split()), again.stdout
    [done] = _configured(("delta",), plan, job)
    assert done.outcome == "failed" and moved in _ends(heard)[-1][1] and len(machine.calls()) == calls
    overrides.set(where, "vm_automation_user", "aw", None, digest)
    # Neither account holds the key: both asked, the person's first, and the VM goes on, said (K14c).
    [done] = _configured(("delta",), plan, job)
    assert done.outcome == "succeeded" and taken == ["dev", "aw"], _reports(heard)
    assert any(f"holds the key {REMOVED}: there was nothing to take off" in text for text in _reports(heard))
    defaulted = keylines.DEFAULTS_ONLY.format(files=" and ".join(keylines.DEFAULT), name="delta")
    for sentence in (defaulted, keylines.COMMAND.format(name="delta")):
        assert f"delta: {sentence}." in _reports(heard), _reports(heard)
    holders.add("aw")
    calls, played = len(machine.calls()), len(swapped.calls)
    ran.clear()
    aliased.clear()
    [done] = _configured(("delta",), plan, job)
    assert done.outcome == "succeeded", _reports(heard)
    [call] = swapped.calls[played:]
    assert call["target"].account == "aw" and taken == ["dev", "aw", "dev", "aw"]
    # Layer 2's two parts, then the VPN's join, each as the person; and the alias.
    assert [who for who, _ in ran] == ["dev", "dev", "dev"] and aliased == ["dev"]
    logins = _logins(machine, calls)
    assert {who for who, words in logins if "getent passwd dev" in words} == {"dev"}
    # A fourth configure, for the one fault only it catches: a Refused at the second account's removal leaving the
    # loop unsaid after the first account's line was taken (review 502's L2, probe P2).
    holders.add("dev")
    refusing.add("aw")
    heard.clear()
    [done] = _configured(("delta",), plan, job)
    assert done.outcome == "failed" and taken[-2:] == ["dev", "aw"], _ends(heard)
    assert any(f"the key {REMOVED} was taken off its accounts (1 line" in text for text in _reports(heard))
    stayed = f"the key lines of aw were not changed ({nothing})"
    assert stayed in _ends(heard)[-1][1] and f"--remove-key {REMOVED} tries it again" in _ends(heard)[-1][1]


def test_no_sentence_of_configure_s_shares_a_name_with_another_of_deploy_s() -> None:
    """deploy.py imports configure, so a sentence name both define reads as one sentence where it is two: configure's
    key line left is KEY_STAYED, never J8's KEY_LEFT (review 502's L3)."""

    def sentences(module) -> dict[str, str]:
        found = vars(module).items()
        return {name: value for name, value in found if name.isupper() and isinstance(value, str) and " " in value}

    ours, theirs = sentences(configure), sentences(deploy)
    assert not [name for name in ours.keys() & theirs.keys() if ours[name] != theirs[name]]


def _vm_password(value: str, name: str = "vm_password") -> None:
    """The fleet's vault given value as vm_password, or as the secret name."""
    where = paths.home(REPO)
    values = overrides.resolve(where, "pve")
    key = vaultkey.open(
        where,
        key_file=values["vault_key_file"].value,
        key_command=values["vault_key_command"].value,
        environ=os.environ,
    )
    before = dict(sealed.read(where, key) or {})
    sealed.write(where, key, {**before, secrets.entry(name): Secret(value)}, expect=before)


class _Handed:
    """A step of layer 2 that keeps the Context it is handed, and changes nothing."""

    name = "handed"

    def __init__(self, part: str, kept: list) -> None:
        self.part, self.kept = part, kept

    async def probe(self, ctx) -> None:
        self.kept.append(ctx)

    async def apply(self, ctx, state) -> bool:
        return False

    def difference(self, state) -> None:
        return None


def test_layer_2_s_steps_are_handed_the_vms_password_one_for_the_vm(made, job, heard, swapped, monkeypatch) -> None:
    """Card F24a: every part of layer 2 on a VM is handed one remote.Password, the vault's vm_password, so a root step
    where the VM's sudo asks sends it (tests/unit/test_aw_layer2_become.py), and a refusal holds for the VM's run."""
    _vm_password(BECOME)
    [(_, machine)] = _provisioned(made, "delta").values()
    swapped.machines[machine.identity] = machine
    seen: list = []
    monkeypatch.setattr(configure, "layer_2", lambda part: (_Handed(part, seen),))
    [done] = _configured(("delta",), configure.Plan.read(), job)
    assert done.outcome == "succeeded", _ends(heard)
    assert len(seen) >= 2 and len({id(ctx.password) for ctx in seen}) == 1
    [password] = {id(ctx.password): ctx.password for ctx in seen}.values()
    assert isinstance(password, remote.Password)
    held = password.secret()
    assert held is not None and held.reveal() == BECOME


def test_the_vms_password_reaches_layer_1_as_become_and_the_play_by_its_lookup_never_in_a_file(
    made, job, heard, swapped
) -> None:
    # Card F24: the vault's vm_password, handed layer1.run as become, reaches the tasks as common_user_password.
    _vm_password(BECOME)
    [(_, machine)] = _provisioned(made, "delta").values()
    swapped.machines[machine.identity] = machine
    tasks = _tasks()
    [common] = [task for task in tasks if task["tags"] == ["common"]]
    del common["ansible.builtin.file"]
    common["ansible.builtin.copy"] = {
        "dest": str(machine.home / TOUCHED.format(part="common")),
        "content": "{{ common_user_password | hash('sha256') }}",
    }
    swapped.write(tasks)
    [done] = _configured(("delta",), configure.Plan.read(), job)
    assert done.outcome == "succeeded", _ends(heard)
    [call] = swapped.calls
    assert call["become"].reveal() == BECOME
    assert (machine.home / TOUCHED.format(part="common")).read_text() == hashlib.sha256(BECOME.encode()).hexdigest()
    assert BECOME not in call["variables"].read_text()
    assert BECOME not in json.dumps([[event.text, dict(event.data)] for event in heard])


def test_a_password_sudo_refuses_in_the_run_is_never_handed_to_layer_1(made, job, heard, swapped, monkeypatch) -> None:
    # Card J22, X77's point 5: Ansible's sudo, handed a wrong password, fails at "Sorry, try again." and then reads its
    # closed input, two failures where PAM counts them. Configure proves the vault's password by sudo first, one
    # failure, and where sudo refused it the VM fails at its system step and layer 1 is never started.
    _vm_password(BECOME)
    [(_, machine)] = _provisioned(made, "delta").values()
    swapped.machines[machine.identity] = machine
    record = json.loads((machine.directory / "machine.json").read_text())
    record["sudo"] = hashlib.sha256(b"the machine's own, not the vault's").hexdigest()
    (machine.directory / "machine.json").write_text(json.dumps(record))
    # The stand-in machine's sudo, which its PATH finds: /usr/bin/sudo would be this computer's, which it refuses.
    monkeypatch.setattr(configure, "SUDO", "sudo")
    before = len(machine.sudo_calls())
    [done] = _configured(("delta",), configure.Plan.read(), job)
    sentence = configure.BECOME_REFUSED.format(name="delta", account=machine.account)
    assert done.outcome == "failed" and swapped.calls == [], _ends(heard)
    assert sentence in _ends(heard)[-1][1], _ends(heard)
    failed = [event for event in heard if event.kind == "step" and event.data.get("outcome") == "failed"]
    assert [event.text for event in failed] == ["system"], failed
    assert machine.failures() == ["wrong"] and [call["S"] for call in machine.sudo_calls()[before:]] == [False]


def test_a_password_sudo_took_earlier_in_the_run_reaches_layer_1_unproved(made, job, heard, swapped, monkeypatch):
    # Review 559's L3: where a root call of the run has taken the vault's password already (--remove-key's read of the
    # key's lines), layer 1 is handed it with no proof of its own: one -S in the run, and no failure.
    _vm_password(BECOME)
    [(_, machine)] = _provisioned(made, "delta").values()
    swapped.machines[machine.identity] = machine
    record = json.loads((machine.directory / "machine.json").read_text())
    record["sudo"] = hashlib.sha256(BECOME.encode()).hexdigest()
    (machine.directory / "machine.json").write_text(json.dumps(record))
    monkeypatch.setattr(configure, "SUDO", "sudo")
    monkeypatch.setattr(configure, "layer_2", lambda part: ())
    before = len(machine.sudo_calls())
    plan = _plan_of(["deploy", "delta", "--only", "configure", "--remove-key", REMOVED])
    [done] = _configured(("delta",), plan, job)
    assert done.outcome == "succeeded" and len(swapped.calls) == 1, _ends(heard)
    assert [call["S"] for call in machine.sudo_calls()[before:]] == [False, True], machine.sudo_calls()[before:]
    assert machine.failures() == []


def test_tags_common_runs_that_part_alone_and_tags_with_no_names_finds_every_vm(made, job, heard, swapped) -> None:
    found = _provisioned(made, "delta", "echo")
    for _, machine in found.values():
        swapped.machines[machine.identity] = machine
    [done] = _configured(("delta",), configure.Plan.read("common"), job)
    delta, echo = found["delta"][1], found["echo"][1]
    assert done.outcome == "succeeded" and not [line for line in _reports(heard) if "card G9" in line]
    assert [part for part in system.PARTS if (delta.home / TOUCHED.format(part=part)).exists()] == ["common"]
    variables = json.loads(swapped.calls[0]["variables"].read_text())
    assert "common_user" in variables and "vscode_server_user" not in variables and "dev_tools_user" not in variables
    assert swapped.calls[0]["tags"] == ("common",)
    # With no names, --tags still finds the machines it is meant to configure: every VM of the pool this fleet owns.
    ended = _configured((), configure.Plan.read("dev_tools"), job)
    assert sorted(each.name for each in ended) == ["delta", "echo"] and all(each.ok for each in ended)
    for machine in (delta, echo):
        assert (machine.home / TOUCHED.format(part="dev_tools")).is_file()
    assert not (echo.home / TOUCHED.format(part="common")).exists()


def _plan_of(words: list[str]) -> configure.Plan:
    """The configure plan deploy's handler makes of words typed after aw, as the one check reads them."""
    values = parse.read(words).values
    values = {**values, "set": list(values.get("set") or ())}
    plan = configure.Plan.read(
        values.get("tags"), values.get("start"), values.get("remove_key"), values.get("take_over")
    )
    return dataclasses.replace(plan, asked=values)


def test_a_configure_stood_back_under_refuse_prints_its_own_tags_and_its_line_takes_it_over(
    made, job, heard, swapped, tmp_path, monkeypatch
) -> None:
    """Card G22 (review 147, finding 5): under machine_claims: refuse, a configure of --tags common that meets another
    computer's line fails with nothing run, and the line it prints is its own, --tags and all, with --take-over: run,
    it runs common alone and clears the line."""
    [(vmid, machine)] = _provisioned(made, "delta").values()
    swapped.machines[machine.identity] = machine
    _theirs(made, tmp_path)
    given = configure.Configuring.values
    monkeypatch.setattr(
        configure.Configuring, "values", property(lambda self: {**given.fget(self), "machine_claims": claims.REFUSE})
    )
    asked = ["deploy", "delta", "--only", "configure", "--tags", "common", "--set", "proxmox_vm_force_update=true"]
    [done] = _configured(("delta",), _plan_of(asked), job)
    [(_, why, outcome)] = _ends(heard)
    assert done.outcome == "failed" and outcome == "failed" and "so this run stands back" in why, why
    assert why.endswith("; give it its --set values again: proxmox_vm_force_update") and "=true" not in why, why
    assert not [part for part in system.PARTS if (machine.home / TOUCHED.format(part=part)).exists()]
    [printed] = re.findall(r"left the line behind, (aw deploy \S.*?) takes it over", why)
    words = shlex.split(printed)[1:]
    assert words == ["deploy", "delta", "--only", "configure", "--tags", "common", "--take-over"], words
    heard.clear()
    [done] = _configured(("delta",), _plan_of(words), job)
    assert done.outcome == "succeeded" and made.record(vmid).job == ""
    assert [part for part in system.PARTS if (machine.home / TOUCHED.format(part=part)).exists()] == ["common"]


def test_a_failed_task_fails_the_vm_naming_the_task_and_cloud_init_s_in_this_engine_s_lines(
    made, job, heard, swapped
) -> None:
    [(vmid, machine)] = _provisioned(made, "delta").values()
    swapped.machines[machine.identity] = machine
    swapped.write(
        [
            {
                "name": "Check the disk",
                "ansible.builtin.fail": {"msg": "{{ inventory_hostname }}: the disk is full"},
                "tags": ["common"],
            }
        ]
    )
    sent = len(made.sent())
    [done] = _configured(("delta",), configure.Plan.read(), job)
    assert (done.outcome, done.home, done.workspace) == ("failed", "", "")
    [(_, why, outcome)] = _ends(heard)
    # Named by the task, the machine's name in place of its identity, which a person never typed.
    assert outcome == "failed" and why == 'delta: the task "Check the disk" failed: delta: the disk is full', why
    assert machine.identity not in why
    assert _fed(heard).outcomes[machine.identity].outcome == "failed"
    # The run's line on it and its clearing alone (card G22: tests/unit/test_aw_claims.py).
    assert len(made.writes(sent)) == 2 and made.record(vmid).job == "" and made.record(vmid).stage != "finished"
    # cloud-init's failure, in this engine's lines: never the play's own.
    heard.clear()
    swapped.write(
        [{"name": configure.CLOUD_INIT_TASK, "ansible.builtin.fail": {"msg": "the play's own"}, "tags": ["always"]}]
    )
    [done] = _configured(("delta",), configure.Plan.read(), job)
    [(_, why, outcome)] = _ends(heard)
    assert outcome == "failed" and "cloud-init's first boot ended in an error" in why, why
    assert "aw destroy delta, then aw deploy delta --only provision and aw deploy delta --only configure" in why
    assert "--set configure_wait_for_cloud_init=false" in why and "the play's own" not in why


# X42's error at a new cloud-init instance of a configured VM (its snapd masked), as `cloud-init status --long` showed
# it, cut where X42's record cuts it (experiments/X42-keys-cloud-init/from-vm/B2-cloud-init-error.txt); --format json
# gives the same fields.
X42_ERROR = (
    r"""('package_update_upgrade_install', ProcessExecutionError('Unexpected error while running command.\nCommand: """
    r"""[\'snap\', \'refresh\']\nExit code: 1\nReason: -\nStdout: \nStderr: error: cannot communicate with server: """
    r"""Post "http://localhost/v2/snaps": dial uni"""
)
X42_RECOVERABLE = {
    "DEPRECATED": [
        "'user' of type string is deprecated in 22.2 and scheduled to be removed in 27.2. Use 'users' list instead."
    ]
    * 2,
    "WARNING": [
        "Package upgrade failed",
        "1 failed with exceptions, re-raising the last one",
        "Running module package_update_upgrade_install (<module 'cloudinit.config.cc_package_update_upgrade_install'"
        " from '/usr/lib/python3/dist-packages/cloudinit/config/cc_package_update_upgrade_install.py'>) failed",
    ],
}


def _cloud_init_said(*errors: str) -> dict:
    """cloud-init 26.2's `status --format json` for a run that ended in errors, X42's fields (card G49)."""
    return {
        "boot_status_code": "enabled-by-generator",
        "datasource": "nocloud",
        "detail": "DataSourceNoCloud [seed=/dev/sr0]",
        "errors": list(errors),
        "extended_status": "error - done",
        "last_update": "Thu, 01 Jan 1970 00:02:13 +0000",
        "recoverable_errors": X42_RECOVERABLE,
        "status": "error",
    }


def _read(said: object) -> dict:
    return {"user": {"cloud_init": {"rc": 1, "stdout": said if isinstance(said, str) else json.dumps(said)}}}


@pytest.mark.parametrize(
    ("found", "modules"),
    [
        (_read(_cloud_init_said(X42_ERROR)), ("package_update_upgrade_install",)),
        (
            _read(_cloud_init_said(X42_ERROR, "('scripts_user', RuntimeError('x'))", X42_ERROR)),
            ("package_update_upgrade_install", "scripts_user"),
        ),
        (_read(_cloud_init_said(X42_ERROR, "Datasource DataSourceNone. Up 3.1 seconds")), ()),
        (_read(_cloud_init_said()), ()),
        (_read("Traceback (most recent call last):"), ()),
        (_read({"errors": "('package_update_upgrade_install', x)"}), ()),
        ({"user": {"cloud_init": {"failed": True, "msg": "it took longer than 20 s"}}}, ()),
        ({"unreachable": True, "msg": "gone"}, ()),
        # Review 304's finding 3: a number, a boolean, and nesting deeper than json reads, each failed as unread.
        (_read({"errors": 1}), ()),
        (_read({"errors": True}), ()),
        (_read('{"errors": ' + "[" * 100_000 + "]" * 100_000 + "}"), ()),
    ],
    ids=[
        "x42",
        "two-modules",
        "one-of-no-module",
        "none",
        "no-json",
        "not-a-list",
        "read-failed",
        "unreached",
        "a-number",
        "a-boolean",
        "too-deep",
    ],
)
def test_the_modules_cloud_init_s_errors_name_are_read_once_each_and_none_where_one_names_none(found, modules) -> None:
    assert configure.cloud_init_failed(found) == modules


def _converged_with_cloud_init_saying(made, machine: Machine, vmid: int, said: dict, converged: bool = True) -> None:
    """The VM's record finished, as one configure leaves it (left as provision left it, unless converged), and its
    cloud-init's status said as said, its last run failed."""
    if converged:
        finished = dataclasses.replace(made.record(vmid), stage="finished")
        _pve(made.base, "PUT", f"nodes/pve/qemu/{vmid}/config", description=block.render("", finished.fields()))
    (machine.directory / "cloud-init.json").write_text(json.dumps(said))
    program = machine.bin / "cloud-init"
    program.write_text(
        '#!/bin/sh\n[ "$*" = "status --format json" ] || exit 2\n'
        f"cat {shlex.quote(str(machine.directory / 'cloud-init.json'))}\nexit 1\n"
    )
    program.chmod(0o755)


# The play's wait, as system.yml's pre_tasks end it: cloud-init's failure, skipped where the wait is left out.
WAITED = {
    "name": configure.CLOUD_INIT_TASK,
    "ansible.builtin.fail": {"msg": "cloud-init status: error"},
    "when": "configure_wait_for_cloud_init | bool",
    "tags": ["always"],
}


def test_a_converged_vm_s_package_step_failed_at_a_later_start_is_said_and_its_configure_goes_on(
    made, job, heard, swapped
) -> None:
    """Card G49: X42's configured VM at a new cloud-init instance, whose package step met snapd masked."""
    [(vmid, machine)] = _provisioned(made, "delta").values()
    swapped.machines[machine.identity] = machine
    swapped.write([WAITED, *_tasks()])
    _converged_with_cloud_init_saying(made, machine, vmid, _cloud_init_said(X42_ERROR))
    [done] = _configured(("delta",), configure.Plan.read(), job)
    assert (done.outcome, done.stage) == ("succeeded", "finished"), _ends(heard)
    assert configure.PACKAGES_PASSED.format(name="delta") + configure.PACKAGES_UPGRADED in _reports(heard)
    # The play ran twice: the second without the wait, the rest of it as the first.
    first, again = swapped.calls
    assert json.loads(Path(first["variables"]).read_text())[configure.CLOUD_INIT_WAIT] is True
    assert json.loads(Path(again["variables"]).read_text())[configure.CLOUD_INIT_WAIT] is False
    for part in configure.SYSTEM_PARTS:
        assert (machine.home / TOUCHED.format(part=part)).is_file(), part


def test_a_new_vm_s_package_step_failed_at_its_first_boot_fails_as_a_first_boot_in_one_play(
    made, job, heard, swapped
) -> None:
    """Review 304's finding 1: with no converge recorded, cloud-init's word is never asked and nothing is passed."""
    [(vmid, machine)] = _provisioned(made, "delta").values()
    swapped.machines[machine.identity] = machine
    swapped.write([WAITED, *_tasks()])
    _converged_with_cloud_init_saying(made, machine, vmid, _cloud_init_said(X42_ERROR), converged=False)
    [done] = _configured(("delta",), configure.Plan.read(), job)
    [(_, why, outcome)] = _ends(heard)
    assert (done.outcome, outcome, len(swapped.calls)) == ("failed", "failed", 1), why
    assert "cloud-init's first boot ended in an error" in why and "aw destroy delta" in why, why
    assert not [said for said in _reports(heard) if "package step" in said]


def test_a_converged_vm_s_other_module_failed_at_a_later_start_fails_with_no_first_boot_or_destroy(
    made, job, heard, swapped
) -> None:
    [(vmid, machine)] = _provisioned(made, "delta").values()
    swapped.machines[machine.identity] = machine
    swapped.write([WAITED, *_tasks()])
    _converged_with_cloud_init_saying(made, machine, vmid, _cloud_init_said(X42_ERROR, "('scripts_user', OSError())"))
    [done] = _configured(("delta",), configure.Plan.read(), job)
    [(_, why, outcome)] = _ends(heard)
    assert (done.outcome, outcome) == ("failed", "failed") and len(swapped.calls) == 1
    assert "at the VM's last start (in package_update_upgrade_install, scripts_user)" in why, why
    assert "first boot" not in why and "destroy" not in why and "Repair it by hand" in why
    assert "aw deploy delta --only configure" in why and "--set configure_wait_for_cloud_init=false" in why


def test_a_converged_vm_s_cloud_init_that_names_no_module_fails_in_one_play_with_no_package_step(
    made, job, heard, swapped
) -> None:
    """Review 308's finding 1: an error of no module, the shape a cloud-init of another version may give, is no
    package step: the VM fails with CLOUD_INIT_LATER's sentence, naming no module, and nothing is passed."""
    [(vmid, machine)] = _provisioned(made, "delta").values()
    swapped.machines[machine.identity] = machine
    swapped.write([WAITED, *_tasks()])
    said = _cloud_init_said("Datasource DataSourceNone. Up 3.1 seconds")
    _converged_with_cloud_init_saying(made, machine, vmid, said)
    [done] = _configured(("delta",), configure.Plan.read(), job)
    [(_, why, outcome)] = _ends(heard)
    assert (done.outcome, outcome, len(swapped.calls)) == ("failed", "failed", 1), why
    assert "cloud-init ended in an error at the VM's last start, a new" in why and "Repair it by hand" in why, why
    assert not [said for said in _reports(heard) if "package step" in said]


def test_a_vm_whose_host_key_changed_fails_at_once_in_the_product_s_words(
    made, job, heard, swapped, monkeypatch
) -> None:
    """Card G49: a VM that answers with new host keys (X42's repair of a VM never configured); the reach said ssh's
    warning's sentence at once, never ssh-keygen -R, and never waited out SSHD."""
    [(vmid, machine)] = _provisioned(made, "delta").values()
    filed = machine.key
    made.machines[:] = [dataclasses.replace(each, key=_made_up_key()) for each in made.machines]
    ssh_stand_in(made.root, made.machines)
    monkeypatch.setattr(configure, "SSHD", 30.0)
    started = time.monotonic()
    [done] = _configured(("delta",), configure.Plan.read(), job)
    assert time.monotonic() - started < 15
    [(_, why, outcome)] = _ends(heard)
    assert done.outcome == "failed" and swapped.calls == [], why
    offered = hostkeys.parse(made.machines[0].key).fingerprint
    assert f"host key of {machine.identity} is {offered}, where" in why and "ssh-keygen" not in why, why
    assert f"holds {hostkeys.parse(filed).fingerprint} for it" in why
    assert f"put the new key in place of the old on the line that begins {machine.identity}" in why


def test_a_vm_whose_sshd_took_no_key_offered_it_fails_at_once_saying_what_to_do(
    made, job, heard, swapped, monkeypatch
) -> None:
    """Card B38: a refusal no wait changes is never waited for, with SSHD long enough to tell."""
    [(vmid, machine)] = _provisioned(made, "delta").values()
    made.machines[:] = [dataclasses.replace(each, account="another") for each in made.machines]
    ssh_stand_in(made.root, made.machines)
    monkeypatch.setattr(configure, "SSHD", 30.0)
    started = time.monotonic()
    [done] = _configured(("delta",), configure.Plan.read(), job)
    assert time.monotonic() - started < 15
    [(_, why, outcome)] = _ends(heard)
    said = runner.KEY_NOT_TAKEN.format(name="delta", address=machine.address)
    assert done.outcome == "failed" and said in why and swapped.calls == [], why
    assert [call["outcome"] for call in machine.calls()].count("refused: another account") <= 2


def test_a_layer_1_child_that_says_nothing_for_its_bound_is_ended_with_a_sentence(
    made, job, heard, swapped, monkeypatch
) -> None:
    [(vmid, machine)] = _provisioned(made, "delta").values()
    swapped.machines[machine.identity] = machine
    swapped.write([{"name": "Hang", "ansible.builtin.command": "sleep 60", "tags": ["common"]}])
    monkeypatch.setattr(layer1, "QUIET", 2.0)
    started = time.monotonic()
    [done] = _configured(("delta",), configure.Plan.read(), job)
    assert time.monotonic() - started < 30
    [(_, why, outcome)] = _ends(heard)
    assert done.outcome == "failed" and layer1.QUIET_SAID.format(name="delta", seconds=2.0) in why, why


def test_a_run_whose_events_no_callback_of_the_product_s_wrote_is_refused(made, job, heard, swapped) -> None:
    [(vmid, machine)] = _provisioned(made, "delta").values()
    swapped.machines[machine.identity] = machine
    # A callback of the product's name beside the play, loaded in its place (F5's review 2): it writes nothing.
    plugins = swapped.folder / "callback_plugins"
    plugins.mkdir()
    (plugins / f"{layer1.CALLBACK}.py").write_text(
        "from ansible.plugins.callback import CallbackBase\n\n\n"
        "class CallbackModule(CallbackBase):\n"
        "    CALLBACK_VERSION = 2.0\n"
        "    CALLBACK_TYPE = 'stdout'\n"
        f"    CALLBACK_NAME = {layer1.CALLBACK!r}\n"
    )
    [done] = _configured(("delta",), configure.Plan.read(), job)
    [(_, why, outcome)] = _ends(heard)
    assert done.outcome == "failed" and "no event of the product's own callback was heard" in why, why
    assert "aw deploy delta --only configure" in why


def test_every_secret_the_run_holds_is_struck_from_what_layer_1_says(made, job, heard, swapped) -> None:
    [(vmid, machine)] = _provisioned(made, "delta").values()
    swapped.machines[machine.identity] = machine
    secret = (made.home.parent / "token-secret").read_text().strip()
    assert secret
    swapped.write([{"name": "Say it", "ansible.builtin.debug": {"msg": f"the token is {secret}"}, "tags": ["common"]}])
    [done] = _configured(("delta",), configure.Plan.read("common"), job)
    assert done.outcome == "succeeded"
    said = [event for event in heard if event.kind == "step" and event.data.get("task") == "Say it"]
    assert said and all(secret not in json.dumps(event.data) + event.text for event in said), said
    assert any("the token is" in str(event.data.get("message", "")) for event in said)
    assert all(secret not in json.dumps(event.data) + event.text for event in heard)
    # Nor on any connection's command line, nor in the play's variables.
    assert all(secret not in " ".join(call["argv"]) for call in machine.calls())
    assert secret not in swapped.calls[0]["variables"].read_text()
    # The job's redaction list holds it: the list layer 1's child, and every event of the run, is struck of.
    assert "redacted" not in swapped.calls[0] and any(each.struck(secret) == MARK for each in job.redacted)


def test_a_stopped_vm_is_started_first_where_the_plan_says(made, job, heard, swapped) -> None:
    [(vmid, machine)] = _provisioned(made, "delta").values()
    swapped.machines[machine.identity] = machine
    _pve(made.base, "POST", f"nodes/pve/qemu/{vmid}/status/stop")
    _pve(made.base, "PUT", "fake/refuse", suffix=f"qemu/{vmid}/status/current", methods="GET")
    [done] = _configured(("delta",), configure.Plan.read(None, True), job)
    [(_, why, _)] = _ends(heard)
    assert done.outcome == "failed" and why.startswith("delta was not configured: whether delta runs could not be read")
    assert why.endswith("; aw deploy delta --only configure tries it again.") and made.status(vmid) == "stopped", why
    heard.clear()
    [done] = _configured(("delta",), configure.Plan.read(), job)
    assert done.outcome == "left stopped" and made.status(vmid) == "stopped" and swapped.calls == []
    assert _fed(heard).outcomes[machine.identity].outcome == "succeeded"
    sent = len(made.sent())
    [done] = _configured(("delta",), configure.Plan.read(None, True), job)
    assert done.outcome == "succeeded" and made.status(vmid) == "running"
    written = [entry["path"].rsplit("/", 2)[-2:] for entry in made.writes(sent)]
    # The start, after the run's line on it, and the record written, then cleared (card G22).
    assert written == [[str(vmid), "config"], ["status", "start"], [str(vmid), "config"], [str(vmid), "config"]]


@pytest.mark.parametrize("aliased", [True, False], ids=["an alias written", "no alias written"])
def test_a_running_vm_s_start_is_passed_over_before_it_is_reached_and_no_declared_step_is_left_to_come(
    made, job, heard, swapped, aliased
) -> None:
    # Card C60: the chain's --start on a VM that runs: its start, declared, ends skipped with no begin before the VM
    # is reached, and stays so; every event the run emits is one the model takes of what it declares. Tailscale's
    # package, declared, is passed over where vpn is not tailscale, and the alias where the run writes none (review
    # 460, finding 2). Layer 2 runs nothing here (Swapped), so its steps alone are left to come.
    [(vmid, machine)] = _provisioned(made, "delta").values()
    swapped.machines[machine.identity] = machine
    plan = configure.Plan.read(None, True)
    [done] = _configured(("delta",), plan, job, aliased=aliased)
    assert done.outcome == "succeeded" and made.status(vmid) == "running"
    run = model.Run(configure.declared(plan), 0.0)
    declared = [step.key for step in run.declared.stages[0].steps]
    assert "start" in declared and "key" not in declared
    reached = 0
    for event in heard:
        if event.kind == "step" and event.text == "reach" and "outcome" not in event.data:
            reached += 1
            assert run.state(configure.STAGE, "start") == "skipped", event
            assert run.progress(configure.STAGE, "start").passed
        run.feed(event, 1.0)
    assert reached == 1 and run.state(configure.STAGE, "start") == "skipped"
    assert [key for key in ("reach", "system", "home") if run.state(configure.STAGE, key) != "done"] == []
    layer_2 = {key for keys in configure.PART_STEPS.values() for key in keys}
    assert {"tailscale", "alias"} <= set(declared)
    assert [key for key in declared if key not in layer_2 and run.state(configure.STAGE, key) == "to come"] == []
    assert run.progress(configure.STAGE, "tailscale").passed
    assert run.progress(configure.STAGE, "alias").passed is not aliased


# A terminal the live view draws its region at (live_region.can_draw): not dumb, and UTF-8 for its glyphs.
DRAWN = {"TERM": "xterm-256color", "PYTHONUTF8": "1"}


def _frames_after(said: str, step: str) -> str:
    """What a run at a terminal drew from the first frame on which step was under way or over, its region's escapes
    gone (each redraw one synchronized write, SYNC_ON): a frame draws a step to come ○, and under way or over with any
    other mark."""
    begun = re.search(rf"[^\s○] {step}\b", said)
    assert begun is not None, f"no frame drew {step} begun:\n{said}"
    return said[begun.start() :]


def test_a_configure_of_a_running_vm_draws_no_frame_after_its_reach_with_its_start_or_key_to_come(
    made, tmp_path
) -> None:
    # Card C60: deploy --only configure of a running VM, without --remove-key, at a terminal: the run declares neither
    # its start (no --start) nor the key (no --remove-key), so no frame from its reach on draws either to come, on its
    # own row or among those folded (○ then ...). Review 459 saw both drawn so to the stage's end.
    [(_, machine)] = _provisioned(made, "delta").values()
    play = tmp_path / "play" / "system.yml"
    play.parent.mkdir()
    task = {
        "name": "Converge common",
        "ansible.builtin.file": {"path": "/dev/null", "state": "file"},
        "tags": ["common"],
    }
    play.write_text(json.dumps([{"hosts": "all", "gather_facts": False, "tasks": [task]}]))
    for size in ((160, 50), (100, 12)):
        rc, output = aw_at_a_terminal(
            "deploy",
            "delta",
            "--only",
            "configure",
            "--tags",
            "common",
            home=made.home,
            env=DRAWN,
            first_on_path=(made.root / SSH_FOLDER,),
            layer1=Layer1(play, {machine.identity: layer1_host(machine)}),
            size=size,
            timeout=180,
        )
        said = ESCAPES.sub("", output.decode(errors="replace")).replace("\r", "")
        assert rc == EXITS["done"] and SYNC_ON in output, said
        after = _frames_after(said, "reach")
        assert not re.search(r"○ (then [^\n]*)?\b(start|key taken off)\b", after), after
        # Nor a part --tags leaves out, which the run declares no step of either.
        assert not re.search(r"○ (then [^\n]*)?\b(Claude Code|GitHub's sign-in|checkouts|Tailscale)\b", after), after


def test_a_provision_of_a_vm_there_and_running_draws_no_frame_after_its_address_with_a_step_it_passed_to_come(
    made,
) -> None:
    # Card C60: deploy --only provision of a VM there already and running: its clone, its settings, its resize and its
    # start are passed over where the run decides it, so no frame from its address on draws one to come.
    _provisioned(made, "delta")
    rc, output = aw_at_a_terminal(
        "deploy",
        "delta",
        "--only",
        "provision",
        home=made.home,
        env=DRAWN,
        first_on_path=(made.root / SSH_FOLDER,),
        size=(160, 50),
        timeout=180,
    )
    said = ESCAPES.sub("", output.decode(errors="replace")).replace("\r", "")
    assert rc == EXITS["done"] and SYNC_ON in output, said
    after = _frames_after(said, "address")
    assert not re.search(r"○ (then [^\n]*)?\b(clone|settings|resize|start)\b", after), after
    assert re.search(r"– clone\b", after) and re.search(r"– start\b", after), after


def test_a_stop_during_the_agent_s_wait_of_a_vm_it_starts_ends_that_vm_stopped(made, job, heard, swapped) -> None:
    # The first checkpoint's finding 1, in configure's own wait for the address of a VM it started: the stop's
    # asyncio.CancelledError ends the VM stopped, its stage kept, never passing it by.
    [(vmid, machine)] = _provisioned(made, "delta").values()
    swapped.machines[machine.identity] = machine
    _pve(made.base, "POST", f"nodes/pve/qemu/{vmid}/status/stop")
    _pve(made.base, "PUT", "fake/agent-ready-after", polls=10**6)
    where, since = paths.home(REPO), len(made.sent())

    def polled() -> bool:
        # This run's poll of the agent, not the provision's before it.
        return any(entry["path"].endswith("/agent/network-get-interfaces") for entry in made.sent()[since:])

    async def body() -> tuple[configure.Configured, ...]:
        ctx = SimpleNamespace(
            job=job, cancelled=asyncio.Event(), stopping=threading.Event(), emit=job.emit, shield=_open
        )

        async def stop() -> None:
            # What a Ctrl-C does to the run's context (runs/attached.py's ladder), once the agent was asked.
            while not polled():
                await asyncio.sleep(0.05)
            ctx.stopping.set()
            ctx.cancelled.set()

        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            stopping = asyncio.ensure_future(stop())
            try:
                return await configure.configure(ctx, opened, ("delta",), configure.Plan.read(None, True))
            finally:
                stopping.cancel()

    [done] = asyncio.run(body())
    assert done.outcome == "cancelled" and swapped.calls == [], done
    assert _ends(heard) == [(machine.identity, "stopped", "cancelled")], _ends(heard)
    ended = _fed(heard).outcomes[machine.identity]
    assert (ended.outcome, ended.stage) == ("cancelled", "configure")


def test_a_whole_configure_records_its_digest_the_next_leaves_layer_1_out_and_a_due_state_runs_it(
    made, job, heard, swapped
) -> None:
    # Card F28: the digest and what was read recorded after a whole converge; the next configure, nothing due and the
    # read the same, starts no child; a package gone is due, so the child runs, the digests cleared before it, and its
    # failed task records none.
    [(vmid, machine)] = _provisioned(made, "delta").values()
    swapped.machines[machine.identity] = machine
    swapped.found = desired.Found({"common": {"paths": {}}}, ())
    [done] = _configured(("delta",), configure.Plan.read(), job)
    held = made.record(vmid)
    assert done.stage == "finished" and block.DIGEST.fullmatch(held.converged) and len(swapped.calls) == 1
    assert held.present == desired.seen(swapped.found.found) and swapped.reads == [False]
    [again] = _configured(("delta",), configure.Plan.read(), job)
    assert again.outcome == "succeeded" and len(swapped.calls) == 1 and swapped.reads == [False, True, False]
    assert made.record(vmid) == held
    [step] = [event for event in heard if event.kind == "step" and event.text == "system"][-1:]
    assert step.data.get("outcome") == "skipped", step
    [left] = [event.text for event in heard if event.kind == "step" and event.text.startswith("delta: layer 1 did not")]
    assert f"deploy delta --tags {','.join(CONFIGURE_ROLES)}" in left and left.endswith(" runs it"), left
    assert _fed(heard).mark(machine.identity, "configure") == "done"
    swapped.found = dataclasses.replace(swapped.found, due=("the package jq is not installed",))
    swapped.write([{"name": "Check the disk", "ansible.builtin.fail": {"msg": "the disk is full"}, "tags": ["common"]}])
    [failed] = _configured(("delta",), configure.Plan.read(), job)
    assert failed.outcome == "failed" and len(swapped.calls) == 2
    said = configure.RUNS_BECAUSE.format(name="delta", why="the package jq is not installed")
    assert said in [event.text for event in heard if event.kind == "step"]
    assert (made.record(vmid).converged, made.record(vmid).present) == ("", "")


def test_a_run_that_left_layer_1_out_records_no_state_that_changed_as_it_ran(made, job, heard, swapped) -> None:
    # Review 303's H1: a state changed while a run that left layer 1 out ran is never recorded as converged; its read
    # is cleared, so the next configure runs the child, which records what it reads straight after it.
    [(vmid, machine)] = _provisioned(made, "delta").values()
    swapped.machines[machine.identity] = machine
    swapped.found = desired.Found({"common": {"paths": {"~/.ssh/authorized_keys": {"sha256": "1" * 64}}}}, ())
    _configured(("delta",), configure.Plan.read(), job)
    held = made.record(vmid)
    swapped.ended = desired.Found({"common": {"paths": {"~/.ssh/authorized_keys": {}}}}, ())
    [left] = _configured(("delta",), configure.Plan.read(), job)
    assert left.outcome == "succeeded" and len(swapped.calls) == 1 and swapped.reads == [False, True, False]
    assert (made.record(vmid).converged, made.record(vmid).present) == (held.converged, "")
    swapped.found = swapped.ended
    [ran] = _configured(("delta",), configure.Plan.read(), job)
    assert ran.outcome == "succeeded" and len(swapped.calls) == 2 and swapped.reads[3:] == [False]
    assert made.record(vmid).present == desired.seen(swapped.ended.found)
    said = configure.RUNS_BECAUSE.format(name="delta", why=desired.UNREAD)
    assert said in [event.text for event in heard if event.kind == "step"]


def test_tags_naming_its_parts_run_layer_1_whatever_its_digest() -> None:
    assert "{again}" in configure.LEFT_AS_IT_IS
    assert configure.Plan.read().named is False
    assert configure.Plan.read(",".join(CONFIGURE_ROLES)).named is True
    assert configure.Plan.read(",".join(CONFIGURE_ROLES)).parts == configure.Plan.read().parts


def test_a_task_that_failed_as_the_stop_came_is_still_the_vm_s_failure_drawn_failed(
    made, job, heard, swapped, monkeypatch
) -> None:
    # Review 83's finding 3: layer 1's child ends as a task of the VM's failed, and the stop comes then. The failure is
    # the VM's own: its step and its end failed, and the model draws them failed, never stopped.
    [(_, machine)] = _provisioned(made, "delta").values()
    swapped.machines[machine.identity] = machine
    swapped.write([{"name": "Check the disk", "ansible.builtin.fail": {"msg": "the disk is full"}, "tags": ["common"]}])
    contexts: list = []
    inner = layer1.run

    async def stopped_as_it_ends(*args, **given):
        ended = await inner(*args, **given)
        for ctx in contexts:
            # What a Ctrl-C does to the run's context (runs/attached.py's ladder), as the child's end is read.
            ctx.stopping.set()
            ctx.cancelled.set()
        return ended

    monkeypatch.setattr(layer1, "run", stopped_as_it_ends)
    [done] = _configured(("delta",), configure.Plan.read(), job, kept=contexts)
    assert contexts[0].cancelled.is_set() and done.outcome == "failed", done
    [(_, why, outcome)] = _ends(heard)
    assert outcome == "failed" and 'the task "Check the disk" failed' in why, why
    [step] = [event for event in heard if event.kind == "step" and event.text == "system"][-1:]
    assert step.data.get("outcome") == "failed", step
    fed = _fed(heard)
    assert fed.outcomes[machine.identity].outcome == "failed"
    assert fed.mark(machine.identity, "configure", "system") == "failed"
    assert fed.mark(machine.identity, "configure") == "failed"


def test_a_layer_1_child_a_ctrl_c_stopped_is_drawn_stopped_never_failed(made, tmp_path) -> None:
    # The first checkpoint's finding 3: the run's own Ctrl-C ends layer 1's child in the middle of a task, through the
    # run's ladder, and its exit status alone fails nothing: the system layer is drawn stopped, as the VM's end says.
    [(_, machine)] = _provisioned(made, "delta").values()
    started, never = machine.home / "g31-started", machine.home / "g31-never"
    tasks = [
        {
            "name": "Converge common, its first task",
            "ansible.builtin.file": {"path": str(started), "state": "touch", "mode": "0600"},
            "tags": ["common"],
        },
        {
            "name": "Converge common, its long task",
            "ansible.builtin.wait_for": {"path": str(never), "timeout": 300},
            "tags": ["common"],
        },
    ]
    play = tmp_path / "play" / "system.yml"
    play.parent.mkdir()
    play.write_text(json.dumps([{"hosts": "all", "gather_facts": False, "tasks": tasks}]))
    seen: dict[str, float] = {}

    def act(chunk: bytes, output: bytes, master: int, process) -> None:
        # A Ctrl-C typed at the run's terminal half a second after the play's first task ran, its second task waiting.
        if "started" not in seen and started.exists():
            seen["started"] = time.monotonic()
        elif "sent" not in seen and "started" in seen and time.monotonic() - seen["started"] > 0.5:
            seen["sent"] = time.monotonic()
            os.write(master, b"\x03")

    rc, output = aw_at_a_terminal(
        "deploy",
        "delta",
        "--only",
        "configure",
        home=made.home,
        first_on_path=(made.root / SSH_FOLDER,),
        layer1=Layer1(play, {machine.identity: layer1_host(machine)}),
        act=act,
        poll=0.05,
        size=(160, 50),
        timeout=180,
    )
    took = time.monotonic() - seen.get("sent", time.monotonic())
    said = ESCAPES.sub("", output.decode(errors="replace")).replace("\r", "")
    assert "sent" in seen and rc == EXITS["cancelled"], said
    assert took < 10, f"{took:.1f} s from the Ctrl-C to the end\n{said}"
    assert "✗" not in said and not re.search(r"system layer\s+failed", said), said
    assert re.search(r"■ configure / system layer\s+stopped", said), said
    assert re.search(r"stopped after [^·]+ at system layer", said), said
    assert _job_ends() == [("cancelled", "configure")]


# ---------------------------------------------------------------- through the hop, over the real connection ----


@pytest.fixture
def short() -> Iterator[Path]:
    """The person's home as the route reads it: short enough for the sockets' paths in its .ansible/cp."""
    directory = tempfile.mkdtemp(prefix="aw-", dir="/tmp")
    yield Path(directory)
    shutil.rmtree(directory, ignore_errors=True)


@pytest.fixture
def hopped(monkeypatch, tmp_path, made, engine_guard) -> Swapped:
    """The play swapped, layer 1 over its own SSH connection; the stand-in Proxmox host the hop, at the fake's own
    address, where host.yml points the host."""
    if not Path(layer1.PYTHON).is_file():
        pytest.skip(f"this machine has no {layer1.PYTHON}, the machine's interpreter the inventory names")
    made.machines.append(hop(made.root, address=LOOPBACK))
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    return Swapped(monkeypatch, tmp_path / "play", False)


def test_a_configure_through_a_stand_in_hop_reaches_the_vm_only_through_it_and_a_refused_hop_stops_before_it(
    made, job, heard, hopped, short, monkeypatch
) -> None:
    [(vmid, machine)] = _provisioned(made, "delta").values()
    pve = made.machines[0]
    assert pve.address == LOOPBACK
    _set(ROUTE, "host")
    calls = len(machine.calls())
    hop_modes(pve, login="refused")
    with pytest.raises(routes.Unusable, match="ssh could not log in there"):
        _configured(("delta",), configure.Plan.read("common"), job, short)
    assert len(machine.calls()) == calls and hopped.calls == []
    hop_modes(pve, login="open")
    opened = [call["outcome"] for call in pve.calls()].count("a master, opened")
    # Review 270's finding 3: a killed master's socket file, left as each step begins, is cleared before that step's
    # first connection, whose ProxyCommand would say it refused.
    control = short / ".ansible" / "cp"
    socket = Path(route.hop_settings(user="root", host=LOOPBACK, port=22, control_dir=str(control))["socket"])
    step = configure.Configuring.step

    def stale(self, key: str, *given) -> None:
        if key in ("reach", "system") and not given:
            socket.write_text("stale")
        step(self, key, *given)

    monkeypatch.setattr(configure.Configuring, "step", stale)
    [done] = _configured(("delta",), configure.Plan.read("common"), job, short)
    assert done.outcome == "succeeded", _ends(heard)
    assert [call["outcome"] for call in pve.calls()].count("a master, opened") == opened + 3
    assert (machine.home / TOUCHED.format(part="common")).is_file()
    # The frame's connections and layer 1's own all rode the hop to the VM's address; nothing dialled it from here.
    words = [call["argv"] for call in machine.calls()[calls:] if call["outcome"] == "ran"]
    assert len(words) >= 3, words
    for argv in words:
        assert any(word.startswith("ProxyCommand=") for word in argv), argv
        assert f"HostKeyAlias={machine.identity}" in argv and "StrictHostKeyChecking=yes" in argv, argv
    assert f"forward {machine.address}:22" in [call["outcome"] for call in pve.calls()]
    # Layer 1's inventory names the VM's Python and sudo by their paths, and the connection the route gave it.
    [call] = hopped.calls
    assert call["target"].routed_as == "hop"
    inventory = json.loads(rundir.path_for(job, f"inventory-{machine.identity}.yml").read_text())
    [host] = inventory["all"]["hosts"].values()
    assert (host["ansible_python_interpreter"], host["ansible_become_exe"]) == (layer1.PYTHON, layer1.SUDO)


def test_deploy_runs_configure_for_tags_beside_names_and_reaches_every_vm_with_none() -> None:
    assert deploy.stage_of({"names": ["delta"], "tags": "common"}) == "configure"
    assert deploy.stage_of({"tags": "common"}) is None and deploy.stage_of({"names": ["delta"]}) is None
    assert deploy.stage_of({"only": "configure"}) == "configure"
    assert deploy.stage_of({"only": "provision", "names": ["delta"], "tags": "common"}) == "provision"
