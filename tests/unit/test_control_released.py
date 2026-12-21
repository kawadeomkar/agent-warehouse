"""Card L44: `aw release <machine>` where the fleet's record names a controller. The person's computer runs J13's
steps itself (control/client/released.py's run, engine/release.py's run under the machine's run lock), then takes
the machine off the record's hand-over and retire lists and tells the controller by machine.released, which the
controller holds to the name, has the key holder take the identity out of the hosts it files (host.released), and
records; docs/architecture/engine/11-control.md §16.11.

In this process, against F30's stand-in machines (test_aw_release_machine.py's) and a fake controller, the API's own
dispatch of machine.released behind a computer's bridge: pi released and recorded, its hand-over entry gone and
machines.yml untouched, and a release its marker refused telling it nothing; a controller not reached said with the line
that tells it again, the release kept; that line telling it, answered as the first. The call admitted to a computer's
bridge alone, held to its identity, answered the same again, a key holder that did not answer recorded and refused. The
key holder's host.released, the service's alone, takes a listed machine's identity out and nothing else. The lists taken
off, a retire's too.
"""

from __future__ import annotations

import asyncio
import dataclasses
import functools
import json
import os
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_machine import SSH_FOLDER
from fleet_fixture import Template
from harness import REPO
from test_aw_adopt import OTHER, _fleet_id, _marker, _planted, _three, made, pki
from test_aw_adopt import _stood as _adopt_stood
from test_aw_release_machine import _listed, _reports, _seams, _stood
from test_aw_retiring import _retired
from test_aw_run_lock_wired import _ctx
from test_control_relay import KINDS, SERVICE, Loading, _call, _code, _group, _log, _ok, _redeemed

from claude_vm import runs
from claude_vm.control.client import released, state, transport
from claude_vm.control.keys import service, store
from claude_vm.control.keys.service import Holder
from claude_vm.control.names import Role
from claude_vm.control.service import admission, api, controls
from claude_vm.control.service.admission import Kind
from claude_vm.control.service.audit import ADMITTED
from claude_vm.engine import fleet
from claude_vm.fleet import paths, record
from claude_vm.runs import job as jobs
from claude_vm.runs import live, rundir
from claude_vm.schema.words import EXITS, Line
from claude_vm.secret import Secret
from claude_vm.ssh import runner

__all__ = ["made", "pki"]
EACH_WORKER = {"worker_fleet"}
C = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
ME = os.getuid()
PI = runner.listed_identity("pi")
AGAIN = r"\S*aw release pi tells it again\."


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet made copies for this module's tests on this worker, made again on each worker (EACH_WORKER)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@dataclasses.dataclass
class Controller:
    """The fake controller: machine.released alone, served by the API's own dispatch to the seat given, each act and
    each identity the key holder was asked to take out kept, the key holder failing where fails."""

    seat: tuple[Role, Kind | None] = (Role.BRIDGE, Kind.COMPUTER)
    fails: bool = False
    acts: list[tuple[str, str, str | None]] = dataclasses.field(default_factory=list)
    unfiled: list[str] = dataclasses.field(default_factory=list)

    def api(self) -> api.Api:
        async def act(caller: api.Caller, operation: str, outcome: str, subject: str | None) -> None:
            self.acts.append((operation, outcome, subject))

        async def unfile(identity: str) -> bool:
            if self.fails:
                raise OSError("the key holder did not answer")
            self.unfiled.append(identity)
            return True

        return api.Api("3.1.0", (controls.released(act, unfile),))

    def caller(self, served: api.Api) -> api.Caller:
        role, kind = self.seat
        device = {Kind.COMPUTER: "laptop1", Kind.AGENT: "agent1", Kind.EDITOR: "editor1", None: "laptop1"}[kind]
        methods = admission.table(served.operations)[self.seat]
        return api.Caller(methods, ME, role, device, agent=kind is Kind.AGENT)

    def ask(self, method: str, params: Mapping[str, object]) -> dict[str, object]:
        served = self.api()
        return asyncio.run(served.dispatch(api.Request(method, dict(params)), self.caller(served)))


class Session:
    """A session on the fake controller: each call dispatched, an error raised as transport.Answered."""

    def __init__(self, controller: Controller) -> None:
        self.controller = controller
        self.calls: list[tuple[str, dict[str, object]]] = []

    def call(self, method: str, params: Mapping[str, object]) -> object:
        self.calls.append((method, dict(params)))
        said = self.controller.ask(method, params)
        refused = transport._answered(said)
        if refused is not None:
            raise refused
        return said["result"]

    def close(self) -> None:
        pass

    def end(self) -> None:
        pass


def _enrolled(where: paths.Home) -> None:
    """This computer's state folder for the controller C, as an enrolment leaves it."""
    folder = state.folder(where)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    fields = {"format": state.FORMAT, "controller": C, "address": "192.0.2.7", "device": "laptop1"}
    for name, text in ((state.FILE, json.dumps(fields)), (state.KEY, "key"), (state.KNOWN_HOSTS, "known")):
        (folder / name).write_text(text)
        (folder / name).chmod(0o600)


def _client(where: paths.Home, *handing: str) -> None:
    """The record of a client of C, handing over the machines named still."""
    found = record.read(where)
    assert found is not None
    over = record.HandingOver(C, handing) if handing else None
    record.write(where, dataclasses.replace(found, controller=C, handing_over=over))


def _released(monkeypatch: pytest.MonkeyPatch, connect: Callable[..., object]) -> tuple[int, str]:
    """aw release pi --confirm pi through its handler, in this process, the run's body run at once as a job of its
    own: its exit and its reports."""
    job = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "release", "release pi", fleet.LISTED, [], {"kind": "terminal"}, True
    )
    rundir.make(job)
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    ctx = _ctx(job)
    ctx.decline = lambda *_: None
    try:
        with monkeypatch.context() as patch:
            patch.setattr(fleet, "key_ready", lambda *given: None)
            patch.setattr(runs, "Draft", lambda *given, **more: None)
            patch.setattr(runs, "run", lambda draft, body: asyncio.run(body(ctx)))
            patch.setattr(live, "Live", functools.partial(live.Live, clock=lambda: 0.0))
            patch.setattr(transport, "connect", connect)
            given = SimpleNamespace(set=["claude_code_install_method=npm"], verbosity=0)
            status = released.run(given, name="pi", confirm="pi")
    finally:
        rundir.remove(job)
        jobs.drop(job)
    return status, _reports(heard)


def test_at_a_client_the_computer_releases_pi_and_the_controller_records_it_or_is_told_again(
    made, engine_guard, monkeypatch
) -> None:
    """pi released by this computer and recorded by the controller, its hand-over entry gone, nas's kept, machines.yml
    untouched; then a controller not reached said with the line that tells it again, the release kept; then that line
    telling it, answered as the first."""
    machines = _listed(made, pi={})
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _adopt_stood(monkeypatch, machines)
    _stood(monkeypatch, machines)
    _seams(monkeypatch, machines["pi"])
    where = paths.home(REPO)
    _planted(machines, pi=_three("pi", _fleet_id()))
    _client(where, "pi", "nas")
    _enrolled(where)
    listed = (paths.fleet_dir(where) / "machines.yml").read_bytes()
    told = Controller()
    sessions: list[Session] = []

    def reached(controller: state.Controller, control_dir: Path) -> Session:
        assert controller.controller == C and controller.device == "laptop1"
        sessions.append(Session(told))
        return sessions[-1]

    def unreached(controller: state.Controller, control_dir: Path) -> Session:
        raise transport.Lost("ssh: connect to host 192.0.2.7 port 22: Connection refused")

    status, said = _released(monkeypatch, reached)
    assert status == EXITS["done"], said[-3000:]
    assert not _marker(machines["pi"]).exists() and f"The controller {C} recorded pi's release." in said, said[-3000:]
    held = record.read(where)
    assert held is not None and held.handing_over == record.HandingOver(C, ("nas",)) and held.controller == C
    asked = (controls.RELEASED, {"machine": "pi", "identity": PI})
    assert [each.calls for each in sessions] == [[asked]] and told.unfiled == [PI]
    assert told.acts == [(controls.RELEASED, ADMITTED, "machine:pi")]
    status, said = _released(monkeypatch, unreached)
    assert status == EXITS["failed"] and not _marker(machines["pi"]).exists(), said[-3000:]
    untold = rf"pi is released, but the controller {C} was not told \(ssh: connect to host 192\.0\.2\.7 port 22: "
    assert re.search(untold + r"Connection refused\): " + AGAIN, said), said[-3000:]
    status, said = _released(monkeypatch, reached)
    assert status == EXITS["done"] and f"The controller {C} recorded pi's release." in said, said[-3000:]
    assert [each.calls for each in sessions] == [[asked], [asked]] and told.unfiled == [PI, PI]
    assert record.read(where) == held and (paths.fleet_dir(where) / "machines.yml").read_bytes() == listed


def test_at_a_client_a_release_its_marker_refuses_tells_the_controller_nothing(made, engine_guard, monkeypatch) -> None:
    """pi, another fleet's, refused unattended (3): the controller never reached, the hand-over list kept."""
    machines = _listed(made, pi={})
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _adopt_stood(monkeypatch, machines)
    _stood(monkeypatch, machines)
    _seams(monkeypatch, machines["pi"])
    where = paths.home(REPO)
    _planted(machines, pi=_three("pi", OTHER))
    _client(where, "pi")
    _enrolled(where)
    held = record.read(where)
    reached: list[Path] = []

    def connect(controller: state.Controller, control_dir: Path) -> Session:
        reached.append(control_dir)
        return Session(Controller())

    status, said = _released(monkeypatch, connect)
    assert status == EXITS["machine_refused"] and _marker(machines["pi"]).exists(), said[-3000:]
    assert reached == [] and record.read(where) == held and "recorded" not in said


def test_machine_released_is_a_computer_s_alone_held_to_its_identity_and_answers_the_same_again() -> None:
    """Admitted to a computer's bridge alone, never an agent's, an editor's or the page; no passkey asked; the identity
    held to the name; the same call again answered the same; a key holder that did not answer recorded and refused."""
    asked = {"machine": "pi", "identity": PI}
    computer = Controller()
    first, again = computer.ask(controls.RELEASED, asked), computer.ask(controls.RELEASED, asked)
    assert first == again == {"result": {**asked, "released": True}}
    assert computer.acts == [(controls.RELEASED, ADMITTED, "machine:pi")] * 2 and computer.unfiled == [PI, PI]
    for seat in ((Role.BRIDGE, Kind.AGENT), (Role.BRIDGE, Kind.EDITOR), (Role.SERVICE, None), (Role.ROOT, None)):
        other = Controller(seat)
        assert _code(other.ask(controls.RELEASED, asked)) == api.NOT_ADMITTED, seat
        assert other.acts == other.unfiled == [], seat
    seats = admission.table(computer.api().operations)
    assert [seat for seat, methods in seats.items() if controls.RELEASED in methods] == [(Role.BRIDGE, Kind.COMPUTER)]
    wrong = Controller()
    for given, code in (
        ({"machine": "pi", "identity": runner.listed_identity("nas")}, controls.UNIDENTIFIED),
        ({"machine": "pi", "identity": "agent-warehouse-1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"}, ".identity:"),
        ({"machine": "pi_box", "identity": runner.listed_identity("pi_box")}, ".machine:"),
        ({"machine": "pi"}, ".identity:"),
    ):
        said = str(_code(wrong.ask(controls.RELEASED, given)))
        assert said == code or said.startswith(controls.RELEASED + code), (given, said)
    assert wrong.acts == wrong.unfiled == []
    failing = Controller(fails=True)
    assert _code(failing.ask(controls.RELEASED, asked)) == controls.UNFILED
    assert failing.acts == [(controls.RELEASED, controls.UNFILED, "machine:pi")]


@pytest.mark.anyio
async def test_the_key_holder_takes_a_listed_machine_s_identity_out_for_the_service_alone(tmp_path: Path) -> None:
    """host.released, the service's alone and on no grant: a listed machine's identity taken out, whether filed said,
    sealed or not, a line of the release log naming the service; a VM's identity refused, a job's grant not admitted;
    with no agent, none filed."""
    folder, vm = tmp_path / "keys", "agent-warehouse-1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
    folder.mkdir()
    known = folder / "known_hosts"
    known.write_text(f"{vm} ssh-ed25519 AAAAvm\n{PI} ssh-ed25519 AAAApi\n")
    known.chmod(0o600)
    loading = Loading(known)
    group = lambda pid: _group("job-1")  # noqa: E731
    holder = Holder({ME: Role.JOB}, folder, group=group, kinds=KINDS, agent=loading)  # type: ignore[arg-type]
    holder.store = store.Store.create(folder, {})
    holder.store.put(store.FLEET_KEY, Secret(service._ed25519()))
    assert await _ok(holder, SERVICE, service.HOST_RELEASED, host=PI) == {"unfiled": True}
    assert known.read_text() == f"{vm} ssh-ed25519 AAAAvm\n" and loading.loads == [(vm,)]
    holder.store = store.Store.load(folder)
    assert await _ok(holder, SERVICE, service.HOST_RELEASED, host=PI) == {"unfiled": False}
    assert _code(await _call(holder, SERVICE, service.HOST_RELEASED, host=vm)) == "arguments"
    grant = await _redeemed(holder, "job-1")
    assert grant.peer is not None
    assert _code(await _call(holder, grant.peer, service.HOST_RELEASED, host=PI)) == api.NOT_ADMITTED
    assert known.read_text() == f"{vm} ssh-ed25519 AAAAvm\n"
    said = [(line["verb"], line["name"], line["unfiled"]) for line in _log(holder) if line.get("role") == "service"]
    assert said == [(service.HOST_RELEASED, PI, True), (service.HOST_RELEASED, PI, False)]
    (tmp_path / "bare").mkdir()
    bare = Holder({ME: Role.JOB}, tmp_path / "bare", group=group)
    assert await _ok(bare, SERVICE, service.HOST_RELEASED, host=PI) == {"unfiled": False}


def test_a_release_takes_the_machine_off_the_hand_over_and_the_retire_and_nothing_else(made) -> None:
    """off: a hand-over's entry taken off (the hand-over dropped once none is left), a retire's too (Retiring.finished);
    a record that lists it nowhere not written; a record that cannot be read said with the line that does it again."""
    where = paths.home(REPO)
    again = Line("release", {"name": "pi"}, host_flag="")
    _client(where, "Pi")
    assert released.off(where, "pi", again) == ""
    found = record.read(where)
    assert found is not None and found.handing_over is None and found.controller == C
    retiring = _retired(_fleet_id(), "pi", "nas")
    record.write(where, retiring)
    assert released.off(where, "PI", again) == ""
    assert record.read(where) == dataclasses.replace(retiring, retiring=record.Retiring(C, ("nas",)))
    before = record.path(where).stat().st_mtime_ns
    assert released.off(where, "box", again) == "" and record.path(where).stat().st_mtime_ns == before
    record.path(where).write_text("{")
    said = released.off(where, "pi", again)
    assert said.startswith(f"pi is released, but {record.path(where)} still lists it (") and "release pi" in said


def test_release_is_the_person_s_computer_s_where_the_record_names_a_controller() -> None:
    """release is never asked of the controller (cli/dispatch.py's AT_THE_COMPUTER): its handler, released.py's run,
    runs at the computer, where deploy, at the same record, is the controller's."""
    from claude_vm.cli import dispatch
    from claude_vm.schema.words import VERBS

    found = record.FleetRecord(record.CONTROLLED, "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b", record.KNOWN, C)
    assert not dispatch.controlled(found, VERBS["release"]) and dispatch.controlled(found, VERBS["deploy"])
    assert VERBS["release"].handler == "control.client.released:run"
