"""A configure's parts in today's order (card G9; §16.4): lib/claude_vm/engine/configure.py
runs layer 1, then layer 2's steps of claude_code and github_projects, then Tailscale last, its package and its join,
whose failure is said and fails the run at its end but never stops the record or the alias.

Without the fake: layer 2's steps by part, each of its part, in the order they run. Against the fake and F30's stand-in
machines, each VM made first by G3's `aw deploy --only provision`, in this process with the system play swapped for a
play of one task a part over F3's local connection (test_aw_configure.py's Swapped), the steps of claude_code and
github_projects stand-ins of the test's own that record their order and change a machine once, and Tailscale's join the
real step on the stand-in's tailscale: a configure with no --tags runs every part in today's order and reaches finished,
keyed, its join recorded in the VM's notes from the login the step saw and its alias written; a second configure changes
nothing and writes nothing but the run's line on the VM and its clearing (card G22); Tailscale's failure, its package's
or its join's, leaves the VM finished and aliased, said with the line that retries it once the alias is written, and
still said and kept where the alias then fails; a node logged out by hand whose record says it joined is never sent the
key again, since "joined before" is the record's; the vault's fleet secrets struck from a run of layer 2's parts alone;
with vpn none, neither Tailscale's package nor its join runs, and nothing is recorded joined; with github_username empty
and github_projects' own steps, gh's sign-in runs, the checkouts end skipped with their one line, and the VM is finished
(card F53).
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import threading
from collections.abc import Iterator
from types import MappingProxyType, SimpleNamespace
from unittest import mock

import pytest
from aw_machine import SSH_FOLDER, Machine
from fleet_fixture import Template
from harness import REPO, _lines
from pki import proxmox_pki
from test_aw_configure import TOUCHED, Swapped, _provisioned, _tasks
from test_aw_create import FIRST, Made, _making, _ok, _open
from test_aw_tailscale import KEYS, NODE, ON_STDIN

from claude_vm.engine import aliases, configure, deploy, fleet, login
from claude_vm.engine.record import Record
from claude_vm.fleet import hosts, overrides, paths, sealed
from claude_vm.guest import desired, system
from claude_vm.guest.layer2 import github, step, tailscale
from claude_vm.hosts.model import Request
from claude_vm.runs import job as jobs
from claude_vm.runs import rundir
from claude_vm.schema.words import EXITS
from claude_vm.secret import Secret
from claude_vm.ssh import runner
from claude_vm.status.lines import checkouts_unnamed

ORDER = [
    "system",
    "claude-install",
    "claude-settings",
    "remote-control",
    "github-auth",
    "clones",
    "tailscale",
    "vpn-join",
    "home",
    "alias",
]
# Layer 2's own steps, before a fixture stands them in.
LAYER_2 = configure.layer_2
STOOD_IN = {
    "claude_code": ("claude-install", "claude-settings", "remote-control"),
    "github_projects": ("github-auth", "clones"),
}


REMOTE = "claude_code_remote_control"


@dataclasses.dataclass(eq=False)
class Kept:
    name: str
    part: str
    done: set = dataclasses.field(default_factory=set)
    follows: list = dataclasses.field(default_factory=list)
    remote: list = dataclasses.field(default_factory=list)

    async def probe(self, ctx: step.Context) -> bool:
        self.follows.append(ctx.settings.get(configure.FOLLOWS[0]))
        self.remote.append(ctx.settings[REMOTE])
        return ctx.machine in self.done

    async def apply(self, ctx: step.Context, state: object) -> bool:
        if state:
            return False
        self.done.add(ctx.machine)
        return True

    def difference(self, state: object) -> None:
        return None


@dataclasses.dataclass(eq=False)
class Refusing:
    name: str = "vpn-join"
    part: str = "tailscale"
    seen: dict = dataclasses.field(default_factory=dict)

    async def probe(self, ctx: step.Context) -> None:
        return None

    async def apply(self, ctx: step.Context, state: object) -> bool:
        raise step.Failed("tailscaled did not answer")

    def difference(self, state: object) -> None:
        return None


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
    yield from _making(home, tmp_path, pki, True, worker_fleet)


@pytest.fixture
def job(made) -> Iterator[jobs.Job]:
    made_job = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "deploy", "deploy delta", "pve", ["delta"], {"kind": "terminal"}, True
    )
    rundir.make(made_job)
    yield made_job
    rundir.remove(made_job)
    jobs.drop(made_job)


@pytest.fixture
def heard(job) -> list[jobs.Event]:
    found: list[jobs.Event] = []
    job.listen(found.append)
    return found


@pytest.fixture
def parts(monkeypatch, tmp_path, made, engine_guard):
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    swapped = Swapped(monkeypatch, tmp_path / "play", True)
    kept = {part: tuple(Kept(name, part) for name in names) for part, names in STOOD_IN.items()}
    joins: list = []

    def layer_2(part: str) -> tuple:
        if part in kept:
            return kept[part]
        joins.append(Refusing() if swapped.refused else tailscale.VpnJoin())
        return (joins[-1],)

    swapped.refused = False
    swapped.joins = joins
    swapped.kept = kept
    monkeypatch.setattr(configure, "layer_2", layer_2)
    monkeypatch.setattr(configure, "SUDO", "sudo")
    monkeypatch.setattr(tailscale, "FOREIGN", (str(tmp_path / "foreign" / "tailscaled"),))
    return swapped


def _logged_in(machine: Machine) -> None:
    for name, content in {"nodekey": NODE, "state": "Running"}.items():
        (machine.home / ".tailscale-fake" / name).write_text(content)
    (machine.home / "markers" / tailscale.JOINED).write_text(f"nodekey:{NODE}\n")
    (machine.root_home / ".tailscale-fake").symlink_to(machine.home / ".tailscale-fake")


def _calls(machine: Machine) -> list[str]:
    return _lines(machine.home / ".tailscale-fake" / "calls.log")


def _logged_out(machine: Machine) -> None:
    fake = machine.home / ".tailscale-fake"
    for name in ("nodekey", "authurl", "pending-since", "loginerror", "tags", "prefs-touched"):
        (fake / name).unlink(missing_ok=True)
    for name, content in {"state": "NeedsLogin", "prefs-loggedout": "true", "prefs-wantrunning": "false"}.items():
        (fake / name).write_text(content)
    (machine.home / "markers" / tailscale.JOINED).unlink(missing_ok=True)


def _configured(
    job: jobs.Job, machine: Machine, plan: configure.Plan, vpn: str = "tailscale", secrets=None, stop=None, given=None
):
    where = paths.home(REPO)
    given = {"vpn": vpn, "tailscale_marker_dir": str(machine.home / "markers"), **(given or {})}

    async def body():
        cancelled = asyncio.Event() if stop is None else stop
        ctx = SimpleNamespace(job=job, cancelled=cancelled, stopping=threading.Event(), emit=job.emit, shield=_open)
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            run = {name: overrides.Value(name, value, overrides.RUN) for name, value in given.items()}
            kept = MappingProxyType({name: Secret(value) for name, value in (secrets or {}).items()})
            host = dataclasses.replace(opened, values={**opened.values, **run}, secrets=kept)
            return host.environ, await configure.configure(ctx, host, ("delta",), plan)

    environ, (done,) = asyncio.run(body())
    return done, aliases.Files.of(environ, paths.state(paths.home(REPO))).config


def _steps(heard: list[jobs.Event], since: int = 0) -> list[jobs.Event]:
    return [event for event in heard[since:] if event.kind == "step"]


def _started(heard: list[jobs.Event], since: int = 0) -> list[str]:
    return [event.text for event in _steps(heard, since) if "outcome" not in event.data and event.text in ORDER]


def _reports(heard: list[jobs.Event], since: int = 0) -> list[str]:
    return [event.text for event in heard[since:] if event.kind == "report"]


def test_layer_2_s_steps_are_today_s_order_each_of_its_part() -> None:
    made = {part: LAYER_2(part) for part in configure.LAYER_2}
    assert all(each.part == part for part, steps in made.items() for each in steps)
    started = [each.name for steps in made.values() for each in steps]
    [stage] = configure.declared(configure.Plan.read()).stages
    assert [each.key for each in stage.steps if each.key in started] == started


def test_a_configure_declares_only_the_steps_its_options_leave_it() -> None:
    # Card C60: a step its options rule out is never declared, so never drawn to come: start without --start, the key
    # without --remove-key, a part --tags leaves out; a dry run declares what it reads.
    def keys(plan: configure.Plan, check: bool = False) -> list[str]:
        [stage] = configure.declared(plan, check=check).stages
        assert stage.key == configure.STAGE
        return [each.key for each in stage.steps]

    every = [each.key for each in configure.STEPS]
    layer_2 = [key for part in configure.LAYER_2 for key in configure.PART_STEPS[part]]
    assert keys(configure.Plan.read()) == [key for key in every if key not in ("start", "key")]
    assert keys(configure.Plan.read(None, True)) == [key for key in every if key != "key"]
    removing = dataclasses.replace(configure.Plan.read(), remove_key="SHA256:held")
    assert keys(removing) == [key for key in every if key != "start"]
    assert keys(configure.Plan.read("common")) == ["reach", "system", "home", "alias"]
    claude = ["claude-install", "claude-settings", "remote-control"]
    assert keys(configure.Plan.read("claude_code")) == ["reach", *claude, "home", "alias"]
    assert keys(configure.Plan.read("tailscale")) == ["reach", "tailscale", "vpn-join", "home", "alias"]
    assert keys(configure.Plan.read(), check=True) == ["reach", "system", *layer_2]
    assert keys(dataclasses.replace(removing, start=True), check=True) == ["reach", "system", *layer_2]
    assert keys(configure.Plan.read("tailscale"), check=True) == ["reach", "system", "vpn-join"]
    assert keys(configure.Plan.read("claude_code"), check=True) == ["reach", *claude]
    # deploy's: the stage's own, and the chain's configure stage, as the plan declares it.
    plan = configure.Plan.read("common")
    assert deploy.declared(configure.STAGE, True, plan) == configure.declared(plan)
    assert deploy.declared(configure.STAGE, True, plan, check=True) == configure.declared(plan, check=True)
    for images in (True, False):
        chain = deploy.declared(None, images, plan)
        kept = [each.key for each in deploy.CHAIN.stages if images or each.key != deploy.GOLDEN]
        assert [each.key for each in chain.stages] == kept
        assert chain.stage(configure.STAGE) == configure.declared(plan).stages[0]
    assert deploy.declared("provision", True, plan).stages[0].key == "provision"


def test_the_join_field_s_one_writer_adds_and_sets_the_stage_and_keyed_only_where_given(monkeypatch) -> None:
    """configure.record_joined, which configure's record and Tailscale's sign-in both write by (card G12c): the VPNs
    added after the record's own, never one cleared, the stage and keyed set only where given, keyed never cleared, and
    nothing sent where the record already says it all."""
    unfinished = Record(kind="vm", uuid="0b0e8a54-3c1a-4f0e-9d2b-6a7c1e2f3a4b", stage="unfinished")
    finished = dataclasses.replace(unfinished, stage="finished", keyed=True, joined=("tailscale",))
    rows = [
        (unfinished, ("tailscale",), {}, ("unfinished", False, ("tailscale",))),
        (finished, (), {}, None),
        (dataclasses.replace(finished, keyed=False), ("tailscale",), {"stage": "finished"}, None),
        (unfinished, ("tailscale",), {"stage": "finished", "keyed": True}, ("finished", True, ("tailscale",))),
        (unfinished, (), {"stage": "finished", "keyed": True}, ("finished", True, ())),
        (finished, ("tailscale",), {"stage": "finished", "keyed": True}, None),
        (None, ("tailscale",), {"stage": "finished", "keyed": True}, None),
    ]
    for now, vpns, fields, then in rows:
        gave: list[Record | None] = []

        def write(client, owned, change, now=now, gave=gave):
            assert (client, owned) == ("client", "owned")
            gave.append(change(now))

        monkeypatch.setattr("claude_vm.engine.record.write", write)
        configure.record_joined("client", "owned", vpns, **fields)
        [new] = gave
        assert (None if new is None else (new.stage, new.keyed, new.joined)) == then, (now, vpns, fields)


def test_a_deploy_keeps_what_it_switched_off_and_takes_it_back_and_an_agent_s_of_a_person_s_vm_keeps_nothing(
    made, job, heard, parts, monkeypatch
) -> None:
    """A VM's record keeps what a person's deploy switched off (--set name=false) and takes back what a later one gives
    true, written though nothing else changed (review L6-1's H1), so a VM that keeps nothing off is format 1 again; an
    agent's deploy (Plan.agent) of a VM a person made holds its set for that run alone, the record unchanged (H2), and
    leaves the VM's Remote Control, which its step would stop and remove, as it is, and says so (review L6-2's M1).
    Layer 2 is told the chain's sign-ins follow only where the VM keeps deploy_sign_in on (L1). Layer 1's read follows
    the machine, so a later run finds it converged and changes nothing but what it switches."""
    [(vmid, machine)] = _provisioned(made, "delta").values()
    parts.machines[machine.identity] = machine
    _logged_in(machine)

    async def read(job, target, user, ask, *, due, **given):
        now = [part for part in system.PARTS if (machine.home / TOUCHED.format(part=part)).exists()]
        return desired.Found({"common": {"touched": now, "joined": any(each.seen for each in parts.joins)}}, ())

    monkeypatch.setattr(desired, "ask", lambda document, wait: desired.Ask(parts={"common": {}}))
    monkeypatch.setattr(desired, "read", read)
    plan = dataclasses.replace(configure.Plan.read(), follows=True)
    [probe, *_] = next(iter(parts.kept.values()))
    by_agent = dataclasses.replace(plan, agent=True)
    done, _ = _configured(job, machine, by_agent, given={"deploy_sign_in": False, REMOTE: False})
    assert (done.outcome, made.record(vmid).stage, made.record(vmid).switched_off) == ("succeeded", "finished", ())
    told = [text for text in _reports(heard) if "has no effect" in text]
    assert len(told) == 1 and told[0].startswith(f"delta: {REMOTE}=false has no effect on it"), _reports(heard)
    assert probe.remote == [True]
    # test: card L13, vpn=none is kept by the create alone, so given on a VM that exists it is this run's
    off = {"deploy_sign_in": False, "deploy_code": False, REMOTE: False, "vpn": "none"}
    done, _ = _configured(job, machine, plan, given=off)
    assert (done.outcome, made.record(vmid).switched_off) == ("succeeded", ("deploy_code", "deploy_sign_in", REMOTE))
    assert probe.remote[-1] is False and [text for text in _reports(heard) if "has no effect" in text] == told
    assert "agent-warehouse record (format 2)\n" in made.config(vmid)["description"]
    # No switch is a variable of the play's (guest/wiring.py), so only the switch changes: the record is written still.
    done, _ = _configured(job, machine, plan, given={"deploy_code": True})
    kept = ("deploy_sign_in", REMOTE)
    assert (done.outcome, made.record(vmid).switched_off, probe.follows[-1]) == ("succeeded", kept, False)
    done, _ = _configured(job, machine, plan, given={"deploy_sign_in": True, REMOTE: True})
    assert (done.outcome, made.record(vmid).switched_off, probe.follows[-1]) == ("succeeded", (), True)
    assert "agent-warehouse record (format 1)\n" in made.config(vmid)["description"]


def test_an_agent_s_run_takes_remote_control_off_only_a_vm_an_agent_made_in_its_configure_and_its_sign_ins(
    made, job
) -> None:
    """Review L6-2's M1: what layer 2's steps and the deploy's sign-ins, which run Remote Control's step again, read of
    a machine under --set claude_code_remote_control=false: off for a person's run, and for an agent's only on a VM an
    agent made, never on a person's, one of no record or a listed machine. And card L13's rule, the other way: the
    vault's github_token is every machine's in a person's run, and in an agent's any but a VM an agent made, whose steps
    are told it is withheld."""
    by_agent = Record(kind="vm", uuid="0b0e8a54-3c1a-4f0e-9d2b-6a7c1e2f3a4b", stage="finished", made_by_agent=True)
    vm = fleet.Target("vm", "delta", "id-delta", "pve", "pve", FIRST, "dev", record=by_agent, running=True)
    person_s = dataclasses.replace(vm, record=dataclasses.replace(by_agent, made_by_agent=False))
    pi = fleet.Target(fleet.MACHINE, "pi", "id-pi", fleet.LISTED, "", 0, "pi", "203.0.113.9", running=True)
    every, where = [vm, person_s, dataclasses.replace(vm, record=None), pi], paths.home(REPO)
    run = SimpleNamespace(job=job, cancelled=threading.Event(), emit=job.emit)
    at = runner.machine(runner.listed_identity("pi"), "203.0.113.9", "dev", where.root / "control")
    read, tokens = {}, {}
    with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
        values = {**opened.values, REMOTE: overrides.Value(REMOTE, False, "run")}
        host = dataclasses.replace(opened, values=values, secrets={**opened.secrets, "github_token": Secret("ghp_0")})
        for agent in (False, True):
            plan = dataclasses.replace(configure.Plan.read(), agent=agent)
            steps = [configure.Configuring(run, host, None, plan, each, configure.Failures()) for each in every]
            signing = login.targets(run, host, [(each, at, None) for each in every], False, agent)
            read[agent] = ([each.settings[REMOTE] for each in steps], [each.ctx.settings[REMOTE] for each in signing])
            handed = [each.settings for each in steps], [each.ctx.settings for each in signing]
            tokens[agent] = [[("github_token" in one, one[github.WITHHELD]) for one in each] for each in handed]
    given, kept = (True, False), (False, True)
    assert tokens == {False: [[given] * 4] * 2, True: [[kept, given, given, given]] * 2}
    assert read == {False: ([False] * 4, [False] * 4), True: ([False, True, True, True],) * 2}


def test_a_configure_runs_every_part_in_today_s_order_and_records_finished_keyed_and_joined(
    made, job, heard, parts, monkeypatch
) -> None:
    called: list[tuple[tuple[str, ...], dict]] = []
    joined = configure.record_joined

    def spied(client, owned, vpns, **fields) -> None:
        called.append((tuple(vpns), fields))
        joined(client, owned, vpns, **fields)

    monkeypatch.setattr(configure, "record_joined", spied)
    [(vmid, machine)] = _provisioned(made, "delta").values()
    parts.machines[machine.identity] = machine
    _logged_in(machine)
    sent = len(made.sent())
    done, config = _configured(job, machine, configure.Plan.read())
    assert (done.outcome, done.stage, done.late) == ("succeeded", "finished", ""), _reports(heard)
    assert _started(heard) == ORDER
    assert [each["tags"] for each in parts.calls] == [configure.SYSTEM_PARTS, ("tailscale",)]
    assert [part for part in system.PARTS if (machine.home / TOUCHED.format(part=part)).exists()] == list(system.PARTS)
    assert all(event.data.get("stage") == configure.STAGE for event in _steps(heard) if event.text in ORDER)
    record = made.record(vmid)
    assert (record.stage, record.keyed, record.joined) == ("finished", True, ("tailscale",))
    assert parts.joins[-1].seen == {machine.identity: True}
    # The join at once, before step 7 (review 2026-12-24's O3), then the stage with its digest (card F28), nothing read
    # of it here.
    finished = {"stage": "finished", "keyed": True, "converged": (record.converged, ""), "values": mock.ANY}
    assert called == [(("tailscale",), {}), (("tailscale",), finished)]
    assert len(record.converged) == 64 and record.present == ""
    # The record's two writes, between the run's line on it and its clearing (card G22: tests/unit/test_aw_claims.py).
    assert len(made.writes(sent)) == 4 and made.record(vmid).job == ""
    assert "Host delta" in config.read_text()
    again = len(heard)
    sent = len(made.sent())
    done, _ = _configured(job, machine, configure.Plan.read())
    assert (done.outcome, done.stage, done.late) == ("succeeded", "finished", "")
    changed = [event.text for event in _steps(heard, again) if event.text in ORDER and event.data.get("changed")]
    # The run's line, its digests cleared before layer 1 runs (nothing was read of it), recorded after, the line
    # cleared.
    assert changed == [] and len(made.writes(sent)) == 4 and made.record(vmid).job == ""


@pytest.mark.parametrize("vpn", ["tailscale", "none"])
def test_a_whole_configure_records_the_vm_as_its_last_layer_1_child_left_it_before_the_join(
    made, job, parts, monkeypatch, vpn
) -> None:
    # Review 305's H1: present is read after the run's last layer-1 child, Tailscale's package where vpn is tailscale,
    # and before its join; a read that follows the machine sees every part that child touched and no join yet.
    [(vmid, machine)] = _provisioned(made, "delta").values()
    parts.machines[machine.identity] = machine
    _logged_in(machine)
    touched = [part for part in system.PARTS if vpn == "tailscale" or part != "tailscale"]

    async def read(job, target, user, ask, *, due, **given):
        now = [part for part in system.PARTS if (machine.home / TOUCHED.format(part=part)).exists()]
        return desired.Found({"common": {"touched": now, "joined": any(each.seen for each in parts.joins)}}, ())

    monkeypatch.setattr(desired, "ask", lambda document, wait: desired.Ask(parts={"common": {}}))
    monkeypatch.setattr(desired, "read", read)
    done, _ = _configured(job, machine, configure.Plan.read(), vpn=vpn)
    assert (done.outcome, done.stage, done.late) == ("succeeded", "finished", "")
    assert made.record(vmid).present == desired.seen({"common": {"touched": touched, "joined": False}})


@pytest.mark.parametrize("where", ["package", "join"])
def test_tailscale_s_failure_is_said_and_late_and_the_vm_still_finished_and_aliased(
    made, job, heard, parts, where
) -> None:
    [(vmid, machine)] = _provisioned(made, "delta").values()
    parts.machines[machine.identity] = machine
    _logged_in(machine)
    if where == "package":
        failing = {"name": "Install tailscale", "ansible.builtin.fail": {"msg": "no package"}, "tags": ["tailscale"]}
        parts.write([*_tasks()[:-1], failing])
    else:
        parts.refused = True
    done, config = _configured(job, machine, configure.Plan.read())
    assert (done.outcome, done.stage) == ("succeeded", "finished")
    assert done.late.startswith('delta: Tailscale failed at "'), done.late
    assert ("its package" if where == "package" else "vpn-join") in done.late
    assert _started(heard)[-2:] == ["home", "alias"]
    record = made.record(vmid)
    assert (record.stage, record.keyed) == ("finished", True) and record.joined == ()
    # Review 303: Tailscale's late failure records no digest, so the next configure runs layer 1 and its package.
    assert (record.converged, record.present) == ("", "")
    assert "Host delta" in config.read_text()
    assert _reports(heard).count(done.late) == 1
    [then] = [event for event in heard if event.kind == "next" and event.data.get("matter") == "tailscale"]
    assert then.text.startswith("aw deploy delta --tags tailscale"), then.text
    ended = [at for at, event in enumerate(heard) if event.kind == "step" and "outcome" in event.data]
    [aliased] = [at for at in ended if heard[at].text == "alias"]
    [late] = [at for at, event in enumerate(heard) if event.kind == "report" and event.text == done.late]
    assert aliased < late


def test_with_vpn_none_neither_tailscale_s_package_nor_its_join_runs_and_nothing_is_recorded_joined(
    made, job, heard, parts
) -> None:
    [(vmid, machine)] = _provisioned(made, "delta").values()
    parts.machines[machine.identity] = machine
    (machine.root_home / ".tailscale-fake").symlink_to(machine.home / ".tailscale-fake")
    done, _ = _configured(job, machine, configure.Plan.read(), vpn="none")
    assert (done.outcome, done.stage, done.late) == ("succeeded", "finished", "")
    assert [each["tags"] for each in parts.calls] == [configure.SYSTEM_PARTS]
    assert not (machine.home / TOUCHED.format(part="tailscale")).exists()
    assert "tailscale" not in _started(heard) and "vpn-join" in _started(heard)
    assert made.record(vmid).joined == () and parts.joins[-1].seen == {}
    assert any("is left as it is" in line for line in _reports(heard)), _reports(heard)


def test_a_whole_configure_with_no_github_user_passes_the_checkouts_over_makes_the_projects_folder_and_finishes(
    made, job, heard, parts, monkeypatch
) -> None:
    [(vmid, machine)] = _provisioned(made, "delta").values()
    parts.machines[machine.identity] = machine
    stood_in = configure.layer_2
    monkeypatch.setattr(
        configure, "layer_2", lambda part: LAYER_2(part) if part == "github_projects" else stood_in(part)
    )
    done, _ = _configured(job, machine, configure.Plan.read(), vpn="none")
    assert (done.outcome, done.stage) == ("succeeded", "finished"), _reports(heard)
    ends = {event.text: event.data["outcome"] for event in _steps(heard) if "outcome" in event.data}
    assert (ends["github-auth"], ends["clones"]) == ("done", "done"), ends
    assert (machine.home / "projects").is_dir()
    line = f"delta: {checkouts_unnamed('aw deploy delta --tags github_projects')}"
    said = [event.text for event in heard if event.kind == "next" and event.data["matter"] == "github_identity"]
    assert said == [line] and made.record(vmid).stage == "finished"


def test_tags_naming_layer_2_s_parts_run_them_alone_and_leave_the_stage(made, job, heard, parts) -> None:
    [(vmid, machine)] = _provisioned(made, "delta").values()
    parts.machines[machine.identity] = machine
    done, _ = _configured(job, machine, configure.Plan.read("github_projects,claude_code"), vpn="none")
    assert (done.outcome, done.stage) == ("succeeded", "unfinished")
    assert _started(heard) == [*STOOD_IN["claude_code"], *STOOD_IN["github_projects"], "home", "alias"]
    assert parts.calls == [] and made.record(vmid).stage == "unfinished"
    again = len(heard)
    done, _ = _configured(job, machine, configure.Plan.read("github_projects"), vpn="none")
    assert _started(heard, again) == [*STOOD_IN["github_projects"], "home", "alias"]


def test_a_failed_step_of_claude_code_fails_the_vm_before_github_projects_and_tailscale(
    made, job, heard, parts
) -> None:
    [(vmid, machine)] = _provisioned(made, "delta").values()
    parts.machines[machine.identity] = machine
    first = configure.layer_2("claude_code")[0]

    async def refused(ctx, state):
        raise step.Failed("the signed manifest did not verify")

    first.apply = refused
    done, _ = _configured(job, machine, configure.Plan.read(), vpn="none")
    assert done.outcome == "failed"
    assert _started(heard) == ["system", "claude-install"]
    assert made.record(vmid).stage == "unfinished"


def test_a_keyed_vm_whose_key_is_gone_is_never_taken_at_first_use_again_by_provision(made) -> None:
    """Gone from the fleet's vault too: it is a copy made before the VM."""
    vault = sealed.path(paths.home(REPO))
    older = vault.read_bytes()
    [(vmid, machine)] = _provisioned(made, "delta").values()
    vault.write_bytes(older)
    filed = made.home / ".ssh" / "agent-warehouse.known_hosts"
    filed.write_text("".join(line + "\n" for line in made.filed() if line != machine.line))
    calls, sent = len(machine.calls()), len(made.sent())
    ran = made.deploy("delta")
    _ok(ran, EXITS["failed"])
    said = " ".join((ran.stdout + ran.stderr).split())
    assert "delta's SSH host key was filed before" in said and "copy the fleet's folder" in said
    assert "cat /etc/ssh/ssh_host_ed25519_key.pub" in said
    assert "✓ host key" not in ran.stdout
    assert len(machine.calls()) == calls and made.writes(sent) == [] and machine.line not in made.filed()


def test_the_vault_s_fleet_secrets_are_struck_from_a_run_of_layer_2_s_parts_alone(made, job, heard, parts) -> None:
    [(vmid, machine)] = _provisioned(made, "delta").values()
    parts.machines[machine.identity] = machine
    canary = "ghp_" + "c4n4ry" * 6
    first = configure.layer_2("claude_code")[0]

    async def refused(ctx, state):
        raise step.Failed(f"the release could not be fetched with {canary}")

    first.apply = refused
    plan = configure.Plan.read("claude_code")
    done, _ = _configured(job, machine, plan, vpn="none", secrets={"github_token": canary})
    assert done.outcome == "failed" and parts.calls == []
    assert [event.text for event in heard if event.kind == "step" and event.data.get("outcome") == "failed"]
    assert all(canary not in json.dumps(event.data) + event.text for event in heard)
    record = job.folder / jobs.RECORD
    assert not record.exists() or canary not in record.read_text()


@pytest.mark.parametrize(
    ("at", "stopping"),
    [
        ("marker", False),
        # the run's stop ending the step's wait after the key, which no later step of the run sees
        ("marker", True),
        ("home", False),
    ],
)
def test_a_used_key_s_join_is_recorded_before_a_later_step_fails(
    made, job, heard, parts, monkeypatch, at, stopping
) -> None:
    """Review 2026-12-24's O3: the key joins a VM once, as its record in Proxmox keeps, never the VM's word. Once the
    key is used and Tailscale reports a login, the join is in the record before anything else can fail or stop the
    run: the join's marker write failing (as tailscale set may, after the login is read) or the run's stop ending it,
    or step 7's home failing (as the read job's account, the still read and the record's own write may), so a VM whose
    root logs Tailscale out is never sent the key again."""
    [(vmid, machine)] = _provisioned(made, "delta").values()
    parts.machines[machine.identity] = machine
    (machine.root_home / ".tailscale-fake").symlink_to(machine.home / ".tailscale-fake")
    key, stop = {"tailscale_auth_key": KEYS["good"]}, asyncio.Event()
    marked, home = tailscale.mark, configure.Configuring._home

    async def failing_mark(ctx, want, content) -> None:
        if content.startswith("nodekey:"):
            if stopping:
                stop.set()
                raise asyncio.CancelledError
            raise step.Failed("the marker could not be written")
        await marked(ctx, want, content)

    async def failing_home(self, reached) -> None:
        raise configure.Failed("delta: getent did not answer")

    if at == "marker":
        monkeypatch.setattr(tailscale, "mark", failing_mark)
    else:
        monkeypatch.setattr(configure.Configuring, "_home", failing_home)
    with contextlib.suppress(asyncio.CancelledError):
        _configured(job, machine, configure.Plan.read(), secrets=key, stop=stop)
    assert _calls(machine).count(ON_STDIN) == 1 and made.record(vmid).joined == ("tailscale",), _reports(heard)
    monkeypatch.setattr(tailscale, "mark", marked)
    monkeypatch.setattr(configure.Configuring, "_home", home)
    _logged_out(machine)
    _configured(job, machine, configure.Plan.read(), secrets=key)
    assert _calls(machine).count(ON_STDIN) == 1, _calls(machine)


def test_joined_before_is_the_record_s_so_a_logged_out_node_that_joined_is_never_sent_the_key_again(
    made, job, heard, parts
) -> None:
    [(vmid, machine)] = _provisioned(made, "delta").values()
    parts.machines[machine.identity] = machine
    (machine.root_home / ".tailscale-fake").symlink_to(machine.home / ".tailscale-fake")
    key = {"tailscale_auth_key": KEYS["good"]}
    done, _ = _configured(job, machine, configure.Plan.read(), secrets=key)
    assert (done.outcome, done.late) == ("succeeded", ""), _reports(heard)
    assert _calls(machine).count(ON_STDIN) == 1 and made.record(vmid).joined == ("tailscale",)
    _logged_out(machine)
    again = len(heard)
    done, _ = _configured(job, machine, configure.Plan.read(), secrets=key)
    assert done.outcome == "succeeded"
    assert _calls(machine).count(ON_STDIN) == 1, _calls(machine)
    assert made.record(vmid).joined == ("tailscale",)
    assert any("not sent again to a VM that joined before" in line for line in _reports(heard, again)), _reports(heard)


def test_tailscale_s_failure_is_still_said_and_kept_when_the_alias_fails_after_it(
    made, job, heard, parts, monkeypatch
) -> None:
    [(vmid, machine)] = _provisioned(made, "delta").values()
    parts.machines[machine.identity] = machine
    parts.refused = True

    async def refused(*given, **more):
        raise aliases.Refused("ssh -G refused the block")

    monkeypatch.setattr(aliases, "one", refused)
    done, _ = _configured(job, machine, configure.Plan.read())
    assert done.outcome == "failed" and done.late.startswith('delta: Tailscale failed at "vpn-join"'), done
    assert _reports(heard).count(done.late) == 1
    [then] = [event for event in heard if event.kind == "next" and event.data.get("matter") == "tailscale"]
    assert then.text.startswith("aw deploy delta --tags tailscale"), then.text
    assert made.record(vmid).stage == "finished"
