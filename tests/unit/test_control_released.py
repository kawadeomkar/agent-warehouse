"""Card L44: `aw release <machine>` where the fleet's record names a controller. The person's computer runs J13's
steps itself (control/client/released.py's run, engine/release.py's run under the machine's run lock), then takes
the machine off the record's hand-over and retire lists and tells the controller by machine.released, which the
controller holds to the name, has the key holder take the identity out of the hosts it files (host.released), and
records; docs/architecture/engine/11-control.md §16.11.

In this process, against F30's stand-in machines (test_aw_release_machine.py's) and a fake controller, the API's own
dispatch of machine.released behind a computer's bridge, at a client whose record lists its controllers' keys: pi
released and recorded, the controllers' key lines gone and every other byte kept, its hand-over entry gone and
machines.yml untouched; a handed-over pi released by its name typed; a release its marker refused telling it nothing; a
controller not reached said with --tell, which tells it alone, reaching no machine. The call admitted to a computer's
bridge alone, held to its identity, answered the same again, a key holder that did not answer recorded and refused. The
key holder's host.released, the service's alone, takes a listed machine's identity out and nothing else, and a retry
reloads its agent. The lists taken off, a retire's too, and a list not written a failed release.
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
from test_aw_adopt import OTHER, _fleet_id, _marker, _planted, _three, job, made, pki
from test_aw_adopt import _stood as _adopt_stood
from test_aw_controller_lines import ACTIVE, C2, RETIRED, SSHD, _files, _ours, _without
from test_aw_keylines import _key, _sshd
from test_aw_keys import _stood as _keylines_stood
from test_aw_release_machine import _listed, _reports, _seams, _stood
from test_aw_retiring import _retired
from test_aw_run_lock_wired import _ctx
from test_control_relay import KINDS, SERVICE, Loading, _call, _code, _group, _log, _ok, _redeemed

from claude_vm import runs
from claude_vm.cli import before, dispatch
from claude_vm.control.client import released, state, transport
from claude_vm.control.keys import service, store
from claude_vm.control.keys.service import Holder
from claude_vm.control.names import Role
from claude_vm.control.service import admission, api, controls
from claude_vm.control.service.admission import Kind
from claude_vm.control.service.audit import ADMITTED
from claude_vm.engine import fleet, release
from claude_vm.fleet import hosts, overrides, paths, record
from claude_vm.hosts.model import Request
from claude_vm.runs import ask, live, rundir
from claude_vm.runs import job as jobs
from claude_vm.schema.words import EXITS, VERBS, Line
from claude_vm.secret import Secret
from claude_vm.ssh import runner

__all__ = ["job", "made", "pki"]
EACH_WORKER = {"worker_fleet"}
C = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
ME = os.getuid()
PI = runner.listed_identity("pi")
AGAIN = r"\S*aw release pi --tell tells it again\."
CONTROLLERS = (record.Controller(C, _key(ACTIVE)), record.Controller(C2, _key(RETIRED), record.RETIRED))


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
    """The record of a client of C, listing C's key and a retired controller's as L20 records them, handing over the
    machines named still."""
    found = record.read(where)
    assert found is not None
    over = record.HandingOver(C, handing) if handing else None
    named = dataclasses.replace(found, format=record.CONTROLLED, controller=C, controllers=CONTROLLERS, retiring=None)
    record.write(where, dataclasses.replace(named, handing_over=over))


def _lined(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, one, fleet_id: str) -> tuple[tuple[Path, Path], tuple]:
    """one's two files of key lines holding _ours', read through the stand-ins: the files, and the lines planted."""
    _keylines_stood(monkeypatch, _sshd(tmp_path, SSHD)[0])
    planted = _ours(fleet_id)
    return _files(one, *planted), planted


def _released(monkeypatch: pytest.MonkeyPatch, connect: Callable[..., object]) -> tuple[int, str]:
    """aw release pi --confirm pi through cli/dispatch.py, which runs its handler here, in this process, the run's body
    run at once as a job of its own: its exit and its reports."""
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
            given = before.RunWords(set=("claude_code_install_method=npm",))
            status = dispatch.dispatch(REPO, VERBS["release"], given, {"name": "pi", "confirm": "pi"})
    finally:
        rundir.remove(job)
        jobs.drop(job)
    return status, _reports(heard)


def test_at_a_client_the_computer_releases_pi_and_the_controller_records_it_or_is_told_again(
    made, engine_guard, monkeypatch, tmp_path, capsys
) -> None:
    """pi released by this computer and recorded by the controller, the controllers' key lines gone and every other
    byte of both files kept, its hand-over entry gone, nas's kept, machines.yml untouched; then a controller not reached
    said with --tell, the release kept; then --tell telling it, answered as the first, reaching no machine."""
    machines = _listed(made, pi={})
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _adopt_stood(monkeypatch, machines)
    _stood(monkeypatch, machines)
    _seams(monkeypatch, machines["pi"])
    where = paths.home(REPO)
    _planted(machines, pi=_three("pi", _fleet_id()))
    (keys, keys2), (first, second) = _lined(monkeypatch, tmp_path, machines["pi"], _fleet_id())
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
    assert (keys.read_text(), keys2.read_text()) == (_without(first, 1, 4), _without(second, 0))
    held = record.read(where)
    assert held is not None and held.handing_over == record.HandingOver(C, ("nas",)) and held.controller == C
    asked = (controls.RELEASED, {"machine": "pi", "identity": PI})
    assert [each.calls for each in sessions] == [[asked]] and told.unfiled == [PI]
    assert told.acts == [(controls.RELEASED, ADMITTED, "machine:pi")]
    status, said = _released(monkeypatch, unreached)
    assert status == EXITS["failed"] and not _marker(machines["pi"]).exists(), said[-3000:]
    untold = rf"pi is released, but the controller {C} was not told \(ssh: connect to host 192\.0\.2\.7 port 22: "
    assert re.search(untold + r"Connection refused\): " + AGAIN, said), said[-3000:]
    capsys.readouterr()
    with monkeypatch.context() as patch:
        for module, name in ((release, "run"), (release, "run_machine"), (fleet, "listed")):
            patch.setattr(module, name, lambda *given, **more: pytest.fail("--tell reached the machine"))
        patch.setattr(transport, "connect", reached)
        status = released.run(SimpleNamespace(set=[], verbosity=0), name="pi", tell=True)
    printed = capsys.readouterr()
    assert status == EXITS["done"] and printed.out == f"The controller {C} recorded pi's release.\n", printed
    assert [each.calls for each in sessions] == [[asked], [asked]] and told.unfiled == [PI, PI]
    assert record.read(where) == held and (paths.fleet_dir(where) / "machines.yml").read_bytes() == listed


def test_at_a_client_a_release_its_marker_refuses_tells_the_controller_nothing(
    made, engine_guard, monkeypatch, tmp_path
) -> None:
    """pi, another fleet's, refused unattended (3): the controller never reached, the hand-over list kept."""
    machines = _listed(made, pi={})
    _lined(monkeypatch, tmp_path, machines["pi"], _fleet_id())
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


def test_at_a_client_a_handed_over_machine_is_released_by_its_name_typed_and_the_controller_told(
    made, job, engine_guard, monkeypatch, tmp_path
) -> None:
    """pi handed over (its marker names C), at a terminal: released by its name typed, the controllers' key lines gone
    and every other byte kept; then told takes it off the hand-over list and tells C."""
    machines = _listed(made, pi={})
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _adopt_stood(monkeypatch, machines)
    _stood(monkeypatch, machines)
    _seams(monkeypatch, machines["pi"])
    where = paths.home(REPO)
    _planted(machines, pi=_three("pi", _fleet_id()).replace(b"controller=none", f"controller={C}".encode()))
    (keys, keys2), (first, second) = _lined(monkeypatch, tmp_path, machines["pi"], _fleet_id())
    _client(where, "pi")
    _enrolled(where)
    told, asked = Controller(), []

    async def typed(ctx, question, default, *_, machine=None, **__):
        asked.append(question)
        return "pi"

    monkeypatch.setattr(ask, "ask", typed)
    monkeypatch.setattr(transport, "connect", lambda *given: Session(told))
    heard: list[jobs.Event] = []
    job.listen(heard.append)

    async def body() -> tuple[int, int]:
        ctx = _ctx(job)
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            npm = overrides.Value("claude_code_install_method", "npm", overrides.RUN)
            host = dataclasses.replace(opened, values={**opened.values, npm.name: npm})
            ran = await release.run_machine(ctx, host, release.Asking("pi", False, True, False))
            return ran, await released.told(ctx, host, "pi")

    ran, status = asyncio.run(body())
    said = _reports(heard)
    assert (ran, status) == (EXITS["done"], EXITS["done"]) and len(asked) == 1, said[-3000:]
    assert "Type pi to release it" in asked[0] and not _marker(machines["pi"]).exists(), asked
    assert (keys.read_text(), keys2.read_text()) == (_without(first, 1, 4), _without(second, 0))
    found = record.read(where)
    assert found is not None and found.handing_over is None and told.unfiled == [PI], said[-3000:]


def test_at_a_client_confirm_naming_a_handed_over_machine_releases_it_unattended_and_tells_the_controller(
    made, engine_guard, monkeypatch, tmp_path
) -> None:
    """Card L44d (e): pi handed over (its marker names C), with no terminal: aw release pi --confirm pi releases it in
    place of its name typed, said so, then takes it off the hand-over list and tells C."""
    machines = _listed(made, pi={})
    _lined(monkeypatch, tmp_path, machines["pi"], _fleet_id())
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _adopt_stood(monkeypatch, machines)
    _stood(monkeypatch, machines)
    _seams(monkeypatch, machines["pi"])
    where = paths.home(REPO)
    _planted(machines, pi=_three("pi", _fleet_id()).replace(b"controller=none", f"controller={C}".encode()))
    _client(where, "pi")
    _enrolled(where)
    told = Controller()
    status, said = _released(monkeypatch, lambda *given: Session(told))
    assert status == EXITS["done"] and not _marker(machines["pi"]).exists(), said[-3000:]
    assert "Released by --confirm, which names it." in said and told.unfiled == [PI], said[-3000:]
    found = record.read(where)
    assert found is not None and found.handing_over is None


def test_a_client_s_confirm_stands_for_a_handed_over_machine_s_typed_name_alone_and_a_bare_one_is_refused() -> None:
    """Card L44d (e), in process: release.asked_by at a client of C takes --confirm as the typed name only where the
    marker is this fleet's and C's (handed over); plain otherwise, an agent's always; a computer's never. A bare
    --confirm is refused before any run."""
    from claude_vm.cli import parse
    from claude_vm.engine import adoption
    from claude_vm.guest import marker

    fleet_id = record.new_id()
    found = record.first(fleet_id)
    client = adoption.party_of(dataclasses.replace(found, format=record.CONTROLLED, controller=C))
    computer = adoption.party_of(dataclasses.replace(found, format=record.CONTROLLED))
    handed, own, theirs = marker.Fields(fleet_id, C), marker.Fields(fleet_id, "none"), marker.Fields(OTHER, C)
    typed, plain, agent = adoption.Asked.TYPED, adoption.Asked.PLAIN, adoption.Asked.AGENT
    for party, read, asking, way in (
        (client, handed, release.Asking("pi", True, False, False), typed),
        (client, handed, release.Asking("pi", True, True, False), typed),
        (client, handed, release.Asking("pi", False, True, False), plain),
        (client, handed, release.Asking("pi", True, False, True), agent),
        (client, own, release.Asking("pi", True, False, False), plain),
        (client, theirs, release.Asking("pi", True, False, False), plain),
        (client, marker.Absent(), release.Asking("pi", True, False, False), plain),
        (computer, handed, release.Asking("pi", True, False, False), plain),
    ):
        assert release.asked_by(party, read, asking) is way, (party.kind, read, asking)
    gone = release.letting(fleet_id, handed, typed, machine="pi", confirmed=True)
    assert gone.go and gone.sentence.endswith("Released by --confirm, which names it.")
    with pytest.raises(parse.Refused, match="--confirm takes a value"):
        parse.read(["release", "pi", "--confirm"])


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
    sealed or not, a line of the release log naming the service; one whose agent did not take the key gives it again
    when asked again (review 638's L2); a VM's identity refused, a job's grant not admitted; with no agent, none."""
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
    known.write_text(f"{vm} ssh-ed25519 AAAAvm\n{PI} ssh-ed25519 AAAApi\n")
    loading.fails = True
    assert _code(await _call(holder, SERVICE, service.HOST_RELEASED, host=PI)) == "agent.unloaded"
    loading.fails = False
    assert await _ok(holder, SERVICE, service.HOST_RELEASED, host=PI) == {"unfiled": False}
    assert known.read_text() == f"{vm} ssh-ed25519 AAAAvm\n" and loading.loads == [(vm,), (vm,)]
    holder.store = store.Store.load(folder)
    assert await _ok(holder, SERVICE, service.HOST_RELEASED, host=PI) == {"unfiled": False}
    assert _code(await _call(holder, SERVICE, service.HOST_RELEASED, host=vm)) == "arguments"
    grant = await _redeemed(holder, "job-1")
    assert grant.peer is not None
    assert _code(await _call(holder, grant.peer, service.HOST_RELEASED, host=PI)) == api.NOT_ADMITTED
    assert known.read_text() == f"{vm} ssh-ed25519 AAAAvm\n"
    said = [(line["verb"], line["name"], line["unfiled"]) for line in _log(holder) if line.get("role") == "service"]
    assert said == [(service.HOST_RELEASED, PI, True), *[(service.HOST_RELEASED, PI, False)] * 2]
    (tmp_path / "bare").mkdir()
    bare = Holder({ME: Role.JOB}, tmp_path / "bare", group=group)
    assert await _ok(bare, SERVICE, service.HOST_RELEASED, host=PI) == {"unfiled": False}


def test_a_release_takes_the_machine_off_the_hand_over_and_the_retire_and_nothing_else(made, job) -> None:
    """off: a hand-over's entry taken off (the hand-over dropped once none is left), a retire's too (Retiring.finished);
    a record that lists it nowhere not written; a record that cannot be read said with the line that does it again,
    and told's release then failed (2) though the controller recorded it."""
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
    _client(where)
    held = record.read(where)
    record.path(where).write_text("{")
    said = released.off(where, "pi", again)
    assert said.startswith(f"pi is released, but {record.path(where)} still lists it (") and "release pi" in said
    _enrolled(where)
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(transport, "connect", lambda *given: Session(Controller()))
        host = SimpleNamespace(home=where, fleet=held, environ={})
        status = asyncio.run(released.told(_ctx(job), host, "pi"))  # type: ignore[arg-type]
    nexts = [re.sub(r"^\S*aw ", "aw ", event.text) for event in heard if event.kind == "next"]
    assert status == EXITS["failed"] and f"The controller {C} recorded pi's release." in _reports(heard)
    assert nexts == ["aw release pi", ""], nexts


def test_release_is_the_person_s_computer_s_where_the_record_names_a_controller() -> None:
    """release is never asked of the controller (cli/dispatch.py's AT_THE_COMPUTER): its handler, released.py's run,
    runs at the computer, where deploy, at the same record, is the controller's."""
    found = record.FleetRecord(record.CONTROLLED, "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b", record.KNOWN, C)
    assert not dispatch.controlled(found, VERBS["release"]) and dispatch.controlled(found, VERBS["deploy"])
    assert VERBS["release"].handler == "control.client.released:run"


def test_tell_is_refused_where_no_controller_is_named_the_machine_is_still_listed_or_confirm_is_given(
    made, monkeypatch, capsys
) -> None:
    """--tell, never reaching the controller: refused (1) with a record naming none, with pi still on the hand-over
    list or the retire's (the line releasing it said), and with --confirm."""
    where = paths.home(REPO)
    monkeypatch.setattr(transport, "connect", lambda *given: pytest.fail("--tell reached the controller"))
    tell = functools.partial(released.run, SimpleNamespace(set=[], verbosity=0), name="pi", tell=True)
    assert tell() == EXITS["refused"] and "and this fleet's record names no controller" in capsys.readouterr().err
    _client(where, "Pi")
    assert tell() == EXITS["refused"]
    assert re.search(r"still lists pi on its hand-over list, so it was not released here: \S*aw release pi releases",
                     " ".join(capsys.readouterr().err.split()))  # fmt: skip
    record.write(where, _retired(_fleet_id(), "pi"))
    assert tell() == EXITS["refused"] and "on its retire's list" in capsys.readouterr().err
    _client(where)
    assert tell(confirm="pi") == EXITS["refused"] and released.UNASKED in capsys.readouterr().err
