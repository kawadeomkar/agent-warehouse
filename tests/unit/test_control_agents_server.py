"""The agents' server at a controller's client (card L30a): a run it starts asks as the agent device it names, never as
the computer, through that device's own folder, key and master, and reaches the service as admission's own attach makes
a device of kind agent; one that names no device is refused, naming aw mcp. The service is the real one (its store,
approvals, jobs and API, admission attaching each session by the key the client's folder holds, as the bridge's key file
names a device by its key), run on a loop of its own beside the client's synchronous calls."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import io
import json
import sqlite3
import threading
import types
from collections.abc import Coroutine, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, TypeVar

import pytest

from claude_vm.cli import mcp_runs, mcp_serve
from claude_vm.control.client import agents, control, remote, state, transport
from claude_vm.control.names import Role
from claude_vm.control.service import admission, api, approvals, audit, jobs, store
from claude_vm.fleet import record
from claude_vm.schema import check
from claude_vm.schema.patterns import full
from claude_vm.schema.words import EXITS, VERBS, fate

CONTROLLER = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
FLEET = "11111111-2222-4333-8444-555555555555"
ADDRESS = "ctl.example"
COMPUTER = "laptop1"
AGENT = "agent0a1b2c3d"
BRIDGE_UID = 1000
NOW = 1_800_000_000
RP = "control.example.test"
RUN = types.SimpleNamespace(detach=True, detached_run=False, set=(), verbosity=0)
T = TypeVar("T")


def _machines_of(arguments: Mapping[str, object]) -> list[approvals.Machine]:
    named = arguments.get("names")
    names = [str(name) for name in named] if isinstance(named, list) else ["alpha"]
    return [approvals.Machine(name, f"identity-{name}", 4100) for name in names]


async def _machines(verb: str, arguments: Mapping[str, object]) -> Sequence[approvals.Machine]:
    return _machines_of(arguments)


PLAN = jobs.Plan(
    lambda arguments: {jobs.machine(one.identity): jobs.Mode.EXCLUSIVE for one in _machines_of(arguments)},
    lambda arguments: ["run"],
)


class _Unit:
    async def start(self, job: str, folder: Path, method: str, arguments: Mapping[str, object]) -> None:
        pass

    def busy(self) -> bool:
        return False

    async def alive(self, job: str) -> bool:
        return True


class _Connection:
    def close(self) -> None:
        pass

    def is_closing(self) -> bool:
        return False


async def _rewrite(devices: object) -> None:
    pass


def _key(name: str) -> bytes:
    return f"the private key of {name}\n".encode()


def _folder(at: Path, device: str) -> Path:
    """A client's state folder, the account's alone, of device with its own key."""
    at.mkdir(mode=0o700, parents=True)
    said = {"format": state.FORMAT, "controller": CONTROLLER, "address": ADDRESS, "device": device}
    for name, data in ((state.FILE, json.dumps(said).encode()), (state.KEY, _key(device)), (state.KNOWN_HOSTS, b"k")):
        (at / name).write_bytes(data)
        (at / name).chmod(0o600)
    return at


class _Served:
    """The service on a loop of its own: its store with the computer's and the agent's devices, approvals, jobs, API
    and admission; run() waits for a coroutine on it."""

    def __init__(self, folder: Path) -> None:
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self.stack = contextlib.AsyncExitStack()
        self.keys = {hashlib.sha256(_key(name)).hexdigest(): name for name in (COMPUTER, AGENT)}
        self.sessions: list[_Bridged] = []
        self.run(self._open(folder))

    def run(self, made: Coroutine[Any, Any, T]) -> T:
        return asyncio.run_coroutine_threadsafe(made, self.loop).result(30)

    async def _open(self, folder: Path) -> None:
        (folder / "jobs").mkdir(parents=True)
        self.store = await self.stack.enter_async_context(await store.Store.open(folder / "store.sqlite"))
        await self.store.write(_devices)
        trail = await audit.Trail.open(self.store, str(folder / "journal"), lambda: NOW, lambda fault: None)
        self.stack.push_async_callback(trail.aclose)
        made = approvals.Approvals(self.store, trail.job, _machines, RP, lambda: NOW)
        work = jobs.Jobs(self.store, _Unit(), trail.job, folder / "jobs", 0.01, lambda: NOW, gate=made.gate)
        self.stack.push_async_callback(work.aclose)
        operations = (work.operation("destroy", "destroy", PLAN), work.operation("deploy", "deploy", PLAN))
        self.api = api.Api("3.1.0", (*operations, *made.operations(work)), audit=trail.refused)
        self.admitted = admission.Admission(self.api, self.store, {BRIDGE_UID: Role.BRIDGE}, _rewrite, lambda: NOW)

    def close(self) -> None:
        self.run(self.stack.aclose())
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(10)
        self.loop.close()

    def rows(self, query: str) -> list[tuple[object, ...]]:
        return self.run(self.store.read(lambda connection: connection.execute(query).fetchall()))

    def connect(self, controller: state.Controller, control_dir: Path) -> _Bridged:
        self.sessions.append(_Bridged(self, controller, control_dir))
        return self.sessions[-1]


def _devices(connection: sqlite3.Connection) -> None:
    for name, kind in ((COMPUTER, "computer"), (AGENT, "agent")):
        connection.execute(
            "INSERT INTO devices (name, kind, public_key, fingerprint, added_at) VALUES (?, ?, ?, ?, 0)",
            (name, kind, f"ssh-ed25519 {name}", f"SHA256:{name}"),
        )


class _Bridged:
    """A session through the bridge, stood in: the key the client's folder holds names its device, as the bridge's key
    file does, which admission attaches as the bridge's first line says; each call is the service's API's."""

    def __init__(self, served: _Served, controller: state.Controller, control_dir: Path) -> None:
        self.served = served
        self.controller = controller
        # The master's socket as a short control directory names it: the test's own HOME is too long for one.
        self.socket = transport.socket(controller, Path("/tmp/cp"))
        self.control_dir = control_dir
        self.device = served.keys[hashlib.sha256(controller.key.read_bytes()).hexdigest()]
        stated = {"device": self.device, "key": f"SHA256:{self.device}", "from": "100.64.0.7", "channel": "api"}
        line = json.dumps({"jsonrpc": "2.0", "method": api.ATTACH, "params": stated}).encode() + b"\n"
        caller = served.run(served.admitted.attach(line, _Connection(), BRIDGE_UID))
        assert caller is not None
        self.caller = caller
        self.hello = transport.Hello("3.1.0", 1, frozenset())
        self.answers: dict[int, dict[str, object]] = {}

    def call(self, method: str, params: Mapping[str, object]) -> object:
        return self.answer(self.send(method, params))

    def send(self, method: str, params: Mapping[str, object]) -> int:
        reply = self.served.run(self.served.api.dispatch(api.Request(method, dict(params)), self.caller))
        self.answers[len(self.answers)] = reply
        return len(self.answers) - 1

    def answer(self, ident: int) -> object:
        reply = self.answers.pop(ident)
        error = reply.get("error")
        if isinstance(error, dict):
            data = error.get("data") if isinstance(error.get("data"), dict) else {}
            facts = {str(key): str(value) for key, value in data.items() if key != "code"}
            raise transport.Answered(str(data.get("code", "")), str(error.get("message", "")), facts)
        return reply["result"]

    def close(self) -> None:
        pass

    def end(self) -> None:
        pass


@pytest.fixture
def served(tmp_path: Path) -> Iterator[_Served]:
    made = _Served(tmp_path / "service")
    try:
        yield made
    finally:
        made.close()


def _client(
    tmp_path: Path,
    served: _Served,
    monkeypatch: pytest.MonkeyPatch,
    verb: str,
    values: Mapping[str, object],
    **env: str,
) -> tuple[int, str, str]:
    """verb run at the client as cli/dispatch.py hands it, its standard streams caught."""
    monkeypatch.setattr(transport, "connect", served.connect)
    out, err = io.StringIO(), io.StringIO()
    monkeypatch.setattr("sys.stdout", out)
    monkeypatch.setattr("sys.stderr", err)
    where = types.SimpleNamespace(state=tmp_path / "fleet-state")
    controlled = record.FleetRecord(record.CONTROLLED, FLEET, dict(record.KNOWN), CONTROLLER)
    status = remote.client(where, controlled, VERBS[verb], RUN, values, environ={"HOME": str(tmp_path), **env})
    return status, out.getvalue(), err.getvalue()


def test_an_agents_server_s_runs_ask_as_its_agent_device_through_its_own_master_and_never_as_the_computer(
    tmp_path: Path, served: _Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L30a's Goal and Tests (review 584's M1): a run an agents' server starts names its agent device, reaches the
    service on that device's own master, and admission's own attach makes it a caller of kind agent, seated as one, its
    job the agent device's; one naming no device asks nothing and says aw mcp; a person's run is the computer."""
    folder = _folder(tmp_path / "fleet-state" / state.FOLDER, COMPUTER)
    _folder(folder / state.AGENTS / AGENT, AGENT)
    _folder(folder / state.AGENTS / "agent0000beef", AGENT)
    unnamed = _client(tmp_path, served, monkeypatch, "deploy", {"names": ["mine"]}, **{state.AGENT_DEVICE: ""})
    other = _client(tmp_path, served, monkeypatch, "deploy", {}, **{state.AGENT_DEVICE: "agent0000beef"})
    asked_before = len(served.sessions)
    as_agent = _client(tmp_path, served, monkeypatch, "deploy", {"names": ["mine"]}, **{state.AGENT_DEVICE: AGENT})
    agent = served.sessions[-1]
    as_person = _client(tmp_path, served, monkeypatch, "deploy", {"names": ["theirs"]})
    person = served.sessions[-1]
    jobs_of = served.rows(
        "SELECT devices.name, json_extract(jobs.arguments, '$.names[0]') FROM jobs JOIN devices "
        "ON devices.id = jobs.device ORDER BY jobs.rowid"
    )
    assert unnamed[0] == EXITS["refused"] and asked_before == 0
    assert "aw mcp" in unnamed[2] and "agent device" in unnamed[2] and unnamed[1] == ""
    assert other[0] == EXITS["refused"] and "it names another device" in other[2]
    assert as_agent[0] == EXITS["done"] and f"runs on the controller {CONTROLLER}" in as_agent[1]
    assert mcp_runs.CONTROLLED.search(as_agent[1]) is not None
    assert (agent.device, agent.controller.device) == (AGENT, AGENT)
    assert agent.controller.folder == folder / state.AGENTS / AGENT
    seat = served.admitted.table[Role.BRIDGE, admission.Kind.AGENT]
    assert agent.caller.agent is True and agent.caller.methods == seat
    assert (person.device, person.caller.agent) == (COMPUTER, False) and as_person[0] == EXITS["done"]
    assert None not in (agent.socket, person.socket) and agent.socket != person.socket
    assert jobs_of == [(AGENT, "mine"), (COMPUTER, "theirs")]


def test_an_agents_server_s_listed_request_says_its_approval_which_its_poll_reads_and_nothing_it_holds_approves(
    tmp_path: Path, served: _Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L30a's Tests: the agent's destroy waits for a person, said with its approval's ID, link and the read of it; aw
    control --approval, as the agent device, reads it pending with its link; the agent's own approve, as admission
    attached it, is refused, and its approval still waits."""
    folder = _folder(tmp_path / "fleet-state" / state.FOLDER, COMPUTER)
    _folder(folder / state.AGENTS / AGENT, AGENT)
    agent = {state.AGENT_DEVICE: AGENT}
    destroyed = _client(tmp_path, served, monkeypatch, "destroy", {"names": ["alpha"]}, **agent)
    pending = served.rows("SELECT id, state FROM approvals")
    approval = str(pending[0][0])
    read = _client(tmp_path, served, monkeypatch, "control", {"approval": approval}, **agent)
    reader = served.sessions[-1]
    with pytest.raises(transport.Answered) as approving:
        reader.call(approvals.APPROVE, {"approval": approval, "response": "{}"})
    still = served.rows("SELECT id, state FROM approvals")
    assert destroyed[0] == EXITS["refused"] and len(pending) == 1 and full("approval_id", approval)
    assert f"approval {approval}" in destroyed[2] and f"https://{RP}/approvals/{approval}" in destroyed[2]
    assert f"aw control --approval {approval}" in " ".join(destroyed[2].split())
    assert read[0] == EXITS["done"] and reader.device == AGENT
    assert f"Approval {approval} waits for a person" in read[1] and f"https://{RP}/approvals/{approval}" in read[1]
    assert approving.value.code == "method.not_admitted" and still == pending


def test_each_word_the_server_fills_for_an_agent_is_refused_from_its_device_or_never_asked(
    tmp_path: Path, served: _Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L21b's Note: api.refused_to_agents lets a fixed word through, and a fixed(None, ...) word is the dialog's answer
    the server fills, which an agent device's own request can carry: destroy's confirm is refused by the service, no
    approval asked and no job made, as only a person types the names (L21c); release's is never asked of a controller
    (L21's Notes, L44)."""
    filled = {
        (name, option.field)
        for name, row in VERBS.items()
        if isinstance(row.tools, tuple)
        for option in check.options_of(row)
        for tool in row.tools
        if fate(option.agent, tool).kind == "fixed" and fate(option.agent, tool).value is None
    }
    folder = _folder(tmp_path / "fleet-state" / state.FOLDER, COMPUTER)
    _folder(folder / state.AGENTS / AGENT, AGENT)
    agent = {state.AGENT_DEVICE: AGENT}
    confirmed = _client(tmp_path, served, monkeypatch, "destroy", {"names": ["alpha"], "confirm": "alpha"}, **agent)
    waiting = served.rows("SELECT state FROM approvals")
    asked = len(served.sessions)
    released = _client(tmp_path, served, monkeypatch, "release", {"name": "alpha", "confirm": "alpha"}, **agent)
    assert filled == {("destroy", "confirm"), ("release", "confirm")}
    assert confirmed[0] == EXITS["refused"] and "an agent's request carries no typed names" in confirmed[2]
    assert waiting == [] and served.rows("SELECT count(*) FROM jobs") == [(0,)]
    assert released[0] == EXITS["refused"] and len(served.sessions) == asked


def test_an_approval_read_says_its_job_once_approved_and_the_controller_s_refusal_otherwise(tmp_path: Path) -> None:
    """control --approval's read, once, of the answers approval.read gives: approved with its job and its state, an
    act's approval with none, and an unknown ID refused."""
    controller = state.Controller(CONTROLLER, ADDRESS, AGENT, tmp_path)
    approval = "a" * 32
    answers: list[object] = [
        {"approval": approval, "operation": {"method": "destroy"}, "state": "approved", "job_id": "0123456789abcdef"},
        {"approval": approval, "operation": {"method": "settings.set"}, "state": "approved", "job_id": None},
        transport.Answered("approval.unknown", "no approval of yours has that ID", {}),
    ]

    class Session:
        hello = transport.Hello("3.1.0", 1, frozenset())

        def call(self, method: str, params: Mapping[str, object]) -> object:
            assert (method, dict(params)) == (control.READ, {"approval": approval})
            answer = answers.pop(0)
            if isinstance(answer, BaseException):
                raise answer
            return answer

        def close(self) -> None:
            pass

    said = []
    for _ in range(3):
        out, err = io.StringIO(), io.StringIO()
        given = {"approval": approval}
        status = control.asked(controller, tmp_path, given, connect=lambda *_: Session(), out=out, err=err)
        said.append((status, out.getvalue(), err.getvalue()))
    assert said[0][0] == EXITS["done"] and "destroy runs as job 0123456789abcdef (unknown)" in said[0][1]
    assert said[1][0] == EXITS["done"] and "settings.set runs at its asker's repeat" in said[1][1]
    assert said[2][0] == EXITS["refused"] and "no approval of yours has that ID" in said[2][2]


def test_aw_mcp_at_a_client_registers_the_agent_device_it_enrols_or_the_newest_it_holds_and_never_the_computer(
    tmp_path: Path,
) -> None:
    """L30a's Build: aw mcp at a client enrols an agent device behind its approval by --add-device agent's road where
    none is held, else names the newest whole one held; a removal enrols nothing."""
    folder = _folder(tmp_path / state.FOLDER, COMPUTER)
    computer = state.Controller(CONTROLLER, ADDRESS, COMPUTER, folder)
    registered: list[tuple[Mapping[str, object], str]] = []

    def register(run: object, values: Mapping[str, object], device: str) -> int:
        registered.append((dict(values), device))
        return EXITS["done"]

    enrolled: list[Mapping[str, object]] = []

    def enrol(controller: state.Controller, control_dir: Path, values: Mapping[str, object], **rest: object) -> int:
        enrolled.append(dict(values))
        _folder(controller.folder / state.AGENTS / "agent00000001", "agent00000001")
        return EXITS["done"]

    out, err = io.StringIO(), io.StringIO()
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(control, "asked", enrol)
        first = agents.asked(computer, tmp_path, RUN, {"attended": "1"}, register=register, out=out, err=err)
        again = agents.asked(computer, tmp_path, RUN, {}, register=register, out=out, err=err)
        removed = agents.asked(computer, tmp_path, RUN, {"remove": True}, register=register, out=out, err=err)
    (folder / state.AGENTS / "agent00000002").mkdir(mode=0o700)
    held = agents.held_device(computer)
    assert (first, again, removed) == (EXITS["done"],) * 3 and enrolled == [{control.ADD_DEVICE: "agent"}]
    assert [device for _, device in registered] == ["agent00000001"] * 3 and registered[0][0] == {"attended": "1"}
    assert held == "agent00000001" and "enrolled here already" in out.getvalue()


def test_aw_mcp_at_a_client_is_agents_py_s_and_asks_as_the_computer(
    tmp_path: Path, served: _Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    """aw mcp at a controller's client is handed to agents.py with the computer's controller, whose approval enrols the
    agent device: a person's command, never an agents' server's run."""
    folder = _folder(tmp_path / "fleet-state" / state.FOLDER, COMPUTER)
    handed: list[tuple[str, Mapping[str, object]]] = []

    def asked(
        controller: state.Controller, control_dir: Path, run: object, values: Mapping[str, object], **_: object
    ) -> int:
        handed.append((controller.device, dict(values)))
        return EXITS["done"]

    monkeypatch.setattr(agents, "asked", asked)
    status = _client(tmp_path, served, monkeypatch, "mcp", {"attended": "1"})[0]
    assert (status, handed, served.sessions) == (EXITS["done"], [(COMPUTER, {"attended": "1"})], [])
    assert state.read(folder, CONTROLLER).device == COMPUTER


def test_the_server_names_the_agent_device_as_the_client_reads_it() -> None:
    """mcp_serve.py writes the variable and the device's form again, as no module outside control/ imports it."""
    assert (mcp_serve.AGENT_DEVICE, mcp_serve.DEVICE_NAME.pattern) == (state.AGENT_DEVICE, state.DEVICE.pattern)
