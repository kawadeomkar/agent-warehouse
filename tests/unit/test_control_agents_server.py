"""The agents' server at a controller's client (card L30a): a run it starts asks as the agent device it names, never as
the computer, through that device's own folder, key and master, and reaches the service as admission's own attach makes
a device of kind agent; one that names no device is refused, naming aw mcp. The service is the real one (its store,
approvals, jobs and API, admission attaching each session by the key the client's folder holds, as the bridge's key file
names a device by its key), run on a loop of its own beside the client's synchronous calls."""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import socket
import sqlite3
import tempfile
import threading
import time
import types
from collections.abc import Coroutine, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, TypeVar

import pytest
from test_aw_mcp_confirm import _accept, _talk
from test_aw_mcp_jobs import World, _call, _serve, _text, made_world
from test_control_approvals import BY_COMPUTER

from claude_vm.cli import mcp_runs, mcp_serve
from claude_vm.control.client import agents, control, remote, state, transport
from claude_vm.control.names import Role
from claude_vm.control.service import admission, api, approvals, audit, jobs, lists, store
from claude_vm.control.service import settings as kept
from claude_vm.fleet import record
from claude_vm.runs import locks
from claude_vm.schema import check
from claude_vm.schema.patterns import full
from claude_vm.schema.words import EXITS, VERBS, Line, fate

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
    async def start(
        self, job: str, folder: Path, method: str, arguments: Mapping[str, object], hosts: tuple[str, ...] = ()
    ) -> None:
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
        listed = lists.operations(_unheld, _hosts)
        held = (*listed, *kept.operations(self.store, made), *made.operations(work))
        self.api = api.Api("3.1.0", (*operations, *held), audit=trail.refused)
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


async def _unheld() -> None:
    return None


async def _hosts() -> list[str]:
    return ["attic", "lab2"]


def _devices(connection: sqlite3.Connection) -> None:
    for name, kind in ((COMPUTER, "computer"), (AGENT, "agent")):
        connection.execute(
            "INSERT INTO devices (name, kind, public_key, fingerprint, added_at, enrolled_by)"
            f" VALUES (?, ?, ?, ?, 0, {BY_COMPUTER})",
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
def short() -> Iterator[Path]:
    """A folder short enough for the bridge's socket under it (a Unix socket's path is short: 104 bytes on macOS, whose
    temporary folder is long)."""
    folder = Path(tempfile.mkdtemp(prefix="l30a-", dir="/tmp"))
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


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
    where = types.SimpleNamespace(state=tmp_path / "fleet-state", root=tmp_path / "aw-home", handed=None)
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
    missing = _client(tmp_path, served, monkeypatch, "deploy", {}, **{state.AGENT_DEVICE: "agent0000dead"})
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
    assert other[0] == EXITS["refused"] and "it names another device" in other[2] and "aw mcp" in other[2]
    assert missing[0] == EXITS["refused"] and "(it is missing)" in missing[2] and "aw mcp" in missing[2]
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
    assert f"approval_read tool, with approval_id {approval}" in " ".join(destroyed[2].split())
    assert read[0] == EXITS["done"] and reader.device == AGENT
    assert f"Approval {approval} waits for a person" in read[1] and f"https://{RP}/approvals/{approval}" in read[1]
    assert approving.value.code == "method.not_admitted" and still == pending


# A run of the agents' server, the program it registers: aw's own parse of its words, then the client as dispatch hands
# it a controller's record, every session over the test's bridge socket to the test's own service.
CHILD = r"""
import hashlib, json, os, socket, sys, time, types
from pathlib import Path
sys.path.insert(0, @LIB@)
CONTROL = Path(@CONTROL@)
with open(CONTROL / "runs" / f"{time.time_ns()}-{os.getpid()}.json", "w") as note:
    json.dump({"kind": "program", "argv": sys.argv[1:], "device": os.environ.get("@VARIABLE@")}, note)
from claude_vm.cli import before, habits, parse
from claude_vm.control.client import remote, transport
from claude_vm.fleet import record
from claude_vm.schema.words import VERBS


class Bridged:
    hello = transport.Hello("3.1.0", 1, frozenset())

    def __init__(self, controller, control_dir):
        self.wire = socket.socket(socket.AF_UNIX)
        self.wire.connect(str(CONTROL / "bridge"))
        self.lines = self.wire.makefile("rwb")
        if not self.say({"key": hashlib.sha256(controller.key.read_bytes()).hexdigest()}).get("attached"):
            raise transport.Lost("it refused this connection")
        self.answers = {}

    def say(self, message):
        self.lines.write(json.dumps(message).encode() + b"\n")
        self.lines.flush()
        return json.loads(self.lines.readline())

    def send(self, method, params):
        self.answers[len(self.answers)] = self.say({"method": method, "params": dict(params)})
        return len(self.answers) - 1

    def answer(self, ident):
        reply = self.answers.pop(ident)
        error = reply.get("error")
        if isinstance(error, dict):
            data = error.get("data") if isinstance(error.get("data"), dict) else {}
            facts = {str(key): str(value) for key, value in data.items() if key != "code"}
            raise transport.Answered(str(data.get("code", "")), str(error.get("message", "")), facts)
        return reply["result"]

    def call(self, method, params):
        return self.answer(self.send(method, params))

    def close(self):
        self.wire.close()

    end = close


transport.connect = Bridged
reading = parse.read(sys.argv[1:])
verb = VERBS[reading.verb]
values, _ = habits.names(verb, reading.values)
run, values = before.run_words(reading.before, values, os.environ)
controlled = record.FleetRecord(record.CONTROLLED, @FLEET@, dict(record.KNOWN), @CONTROLLER@)
where = types.SimpleNamespace(state=CONTROL / "fleet-state")
sys.exit(remote.client(where, controlled, verb, run, values, environ=dict(os.environ)))
"""


class _Bridge:
    """The bridge's socket, stood in: each connection attached as the key its first line names, as the bridge's key
    file does, then each line one call of the service's API, answered as the API answers it."""

    def __init__(self, served: _Served, path: Path) -> None:
        self.served = served
        self.listening = socket.socket(socket.AF_UNIX)
        self.listening.bind(str(path))
        self.listening.listen()
        self.attached: list[api.Caller] = []
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        with contextlib.suppress(OSError):
            while True:
                connection, _ = self.listening.accept()
                threading.Thread(target=self._serve, args=(connection,), daemon=True).start()

    def _serve(self, connection: socket.socket) -> None:
        with connection, connection.makefile("rwb") as lines:
            first = json.loads(lines.readline())
            device = self.served.keys.get(first["key"], "")
            stated = {"device": device, "key": f"SHA256:{device}", "from": "100.64.0.7", "channel": "api"}
            line = json.dumps({"jsonrpc": "2.0", "method": api.ATTACH, "params": stated}).encode() + b"\n"
            caller = self.served.run(self.served.admitted.attach(line, _Connection(), BRIDGE_UID)) if device else None
            lines.write(json.dumps({"attached": caller is not None}).encode() + b"\n")
            lines.flush()
            if caller is None:
                return
            self.attached.append(caller)
            for asked in lines:
                message = json.loads(asked)
                request = api.Request(message["method"], message["params"])
                reply = self.served.run(self.served.api.dispatch(request, caller))
                lines.write(json.dumps(reply, default=str).encode() + b"\n")
                lines.flush()

    def close(self) -> None:
        self.listening.close()


def test_the_agents_server_s_tools_reach_the_controller_as_its_device_and_its_destroy_waits_for_a_person(
    short: Path, home: Path, served: _Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 590's H1 and H2, through tools/mcp registered with --device: no run asks host --json; hosts is plain aw
    host, the controller's hosts by name; destroy shows no dialog, sends no --confirm and is answered its approval,
    which approval_read reads pending as the agent device; every run is the agent device's, never the computer's."""
    filled = {"@VARIABLE@": state.AGENT_DEVICE, "@FLEET@": repr(FLEET), "@CONTROLLER@": repr(CONTROLLER)}
    child = CHILD
    for mark, value in filled.items():
        child = child.replace(mark, value)
    monkeypatch.setattr(World, "args", lambda self, given=World.args: [*given(self), f"--device={AGENT}"])
    with made_world(short / "server", home, child) as world:
        folder = _folder(world.control / "fleet-state" / state.FOLDER, COMPUTER)
        _folder(folder / state.AGENTS / AGENT, AGENT)
        bridge = _Bridge(served, world.control / "bridge")

        async def script(client: Any) -> list[Any]:
            hosts = await _call(client, "hosts", {})
            destroyed = await _call(client, "destroy", {"names": ["alpha"]})
            found = re.search(r"approval ([0-9a-f]{32})", _text(destroyed))
            read = await _call(client, "approval_read", {"approval_id": found[1] if found else "0" * 32})
            return [hosts, destroyed, read, client.instructions]

        try:
            hosts, destroyed, read, instructions = _serve(world, script)
        finally:
            bridge.close()
        runs = world.notes("program")
    pending = served.rows("SELECT approvals.id, devices.name FROM approvals JOIN devices ON devices.id = device")
    assert not hosts.is_error and "lab2" in _text(hosts) and "attic" in _text(hosts), _text(hosts)
    assert destroyed.is_error and f"https://{RP}/approvals/{pending[0][0]}" in _text(destroyed), _text(destroyed)
    assert "approval_read tool" in " ".join(_text(destroyed).split())
    assert not read.is_error and f"Approval {pending[0][0]} waits for a person" in _text(read), _text(read)
    assert len(pending) == 1 and pending[0][1] == AGENT and served.rows("SELECT count(*) FROM jobs") == [(0,)]
    assert [run["device"] for run in runs] == [AGENT] * 3 and len(bridge.attached) == 3
    assert all(caller.agent for caller in bridge.attached) and instructions == mcp_serve.DEVICE_INSTRUCTIONS
    verbs = [word for run in runs for word in ("host", "destroy", "control") if word in run["argv"]]
    assert verbs == ["host", "destroy", "control"]
    assert not any("--json" in run["argv"] or "--confirm" in run["argv"] for run in runs)


def test_with_a_device_the_server_s_words_hold_its_settings_set_waits_on_nothing_and_release_is_a_terminal_s(
    short: Path, home: Path, served: _Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 594's M1, L1 and L4, through tools/mcp registered with --device: a listed setting's settings_set is
    answered its approval, said for approval_read, never waited on; an unlisted one is written and its report read;
    release is refused before any dialog; a destroy from a client that cannot show the prompt runs nothing; and the
    tools are described as they hold with a controller."""
    filled = {"@VARIABLE@": state.AGENT_DEVICE, "@FLEET@": repr(FLEET), "@CONTROLLER@": repr(CONTROLLER)}
    child = CHILD
    for mark, value in filled.items():
        child = child.replace(mark, value)
    monkeypatch.setattr(World, "args", lambda self, given=World.args: [*given(self), f"--device={AGENT}"])
    with made_world(short / "server", home, child) as world:
        folder = _folder(world.control / "fleet-state" / state.FOLDER, COMPUTER)
        _folder(folder / state.AGENTS / AGENT, AGENT)
        bridge = _Bridge(served, world.control / "bridge")
        steps = [
            ("release", {"name": "m1"}),
            ("settings_set", {"name": "github_projects_include_forks", "value": "true"}),
            ("settings_set", {"name": "vm_cores", "value": "4"}),
        ]
        try:
            tools, asked, (release, listed, unlisted) = _talk(world, steps, _accept)
            _, _, (destroyed,) = _talk(world, [("destroy", {"names": ["alpha"]})], None, ("claude-code", "2.1.308"))
        finally:
            bridge.close()
        runs = [run["argv"] for run in world.notes("program")]
    pending = served.rows("SELECT approvals.id, devices.name FROM approvals JOIN devices ON devices.id = device")
    written = served.rows("SELECT name, value FROM settings")
    assert release.is_error and "at a terminal" in _text(release) and len(asked) == 2, asked
    assert listed.is_error and len(pending) == 1 and pending[0][1] == AGENT, _text(listed)
    assert f"approval_read tool, with approval_id {pending[0][0]}" in " ".join(_text(listed).split())
    assert not unlisted.is_error and ("vm_cores", "4") in written, _text(unlisted)
    assert destroyed.is_error and not [argv for argv in runs if "destroy" in argv or "release" in argv]
    assert "approval_read" in tools["destroy"].description and "dialog" not in tools["destroy"].description
    assert "names" in tools["hosts"].description and "address" not in tools["hosts"].description
    assert "terminal" in tools["release"].description and "logs and log" in tools["job"].description
    assert len(mcp_serve.DEVICE_INSTRUCTIONS) < 800 and "approval_read" in mcp_serve.DEVICE_INSTRUCTIONS


def test_each_word_the_server_fills_for_an_agent_is_refused_from_its_device_or_never_asked(
    tmp_path: Path, served: _Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L21b's Note: api.refused_to_agents lets a fixed word through, and a fixed(None, ...) word is the dialog's answer
    the server fills, which an agent device's own request can carry: destroy's confirm is refused by the service, no
    approval asked and no job made, as only a person types the names (L21c); release's is never asked of a controller
    (L21's Notes, L44: dispatch runs it at the computer, test_control_released.py)."""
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
    assert filled == {("destroy", "confirm"), ("release", "confirm")}
    assert confirmed[0] == EXITS["refused"] and "an agent's request carries no typed names" in confirmed[2]
    assert waiting == [] and served.rows("SELECT count(*) FROM jobs") == [(0,)]


def test_an_approval_read_says_its_job_once_approved_and_the_controller_s_refusal_otherwise(tmp_path: Path) -> None:
    """control --approval's read, once, of the answers approval.read gives: approved with its job and its state, an
    act's approval with none, a spent one as nothing started (review 590's L1), an unknown ID refused, and one a person
    refused said so, the run refused."""
    controller = state.Controller(CONTROLLER, ADDRESS, AGENT, tmp_path)
    approval = "a" * 32
    answers: list[object] = [
        {"approval": approval, "operation": {"method": "destroy"}, "state": "approved", "job_id": "0123456789abcdef"},
        {"approval": approval, "operation": {"method": "settings.set"}, "state": "approved", "job_id": None},
        {"approval": approval, "operation": {"method": "destroy"}, "state": "approved", "job_id": "0123456789abcdef"}
        | {"job_state": "failed", "refused": approvals.SPENT},
        transport.Answered("approval.unknown", "no approval of yours has that ID", {}),
        {"approval": approval, "operation": {"method": "destroy"}, "digest": "00", "state": "refused"},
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
    for _ in range(5):
        out, err = io.StringIO(), io.StringIO()
        given = {"approval": approval}
        status = control.asked(controller, tmp_path, given, connect=lambda *_: Session(), out=out, err=err)
        said.append((status, out.getvalue(), err.getvalue()))
    assert said[0][0] == EXITS["done"] and "destroy runs as job 0123456789abcdef (unknown)" in said[0][1]
    assert said[1][0] == EXITS["done"] and "settings.set runs at its asker's repeat" in said[1][1]
    assert said[2][0] == EXITS["done"] and "it is spent" in said[2][1] and "nothing was started" in said[2][1]
    assert said[3][0] == EXITS["refused"] and "no approval of yours has that ID" in said[3][2]
    assert (control.SPENT, control.JOB_ID) == (approvals.SPENT, approvals.JOB) and "runs as job" not in said[2][1]
    refused = control.REFUSED_APPROVAL.format(approval=approval, controller=CONTROLLER)
    assert said[4] == (EXITS["refused"], "", f"{refused}\n")


def test_an_agent_device_s_approval_line_names_the_approval_read_tool_and_a_person_s_is_no_such_line(
    tmp_path: Path,
) -> None:
    """Review 590's L2: an agents' server's run names the tool it reads its approval with, as the approval option
    of control at a terminal is the computer's; a person's run waits on its approval instead (card L33), said no such
    line."""
    approval = "b" * 32
    answered = transport.Answered(control.REQUIRED, "waits", {"approval": approval, "link": "https://x/a"})
    computer = state.Controller(CONTROLLER, ADDRESS, COMPUTER, tmp_path / state.FOLDER)
    agent = state.Controller(CONTROLLER, ADDRESS, AGENT, tmp_path / state.FOLDER / state.AGENTS / AGENT)
    command = Line("destroy", host_flag="")
    by_agent, by_person = (" ".join(remote.awaits(answered, command, each).split()) for each in (agent, computer))
    assert f"approval_read tool, with approval_id {approval}" in by_agent and "aw control" not in by_agent
    assert by_person == ""


def test_an_agent_device_s_run_opens_no_page_and_waits_on_no_approval_where_a_person_s_does_both(
    tmp_path: Path, served: _Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 590's M1, with card L33: an agents' server's destroy is answered its approval, which it says for
    approval_read and returns, its run handed no page opener; a person's same destroy opens the approval's page and
    waits on it (stopped here by its Ctrl-C)."""
    folder = _folder(tmp_path / "fleet-state" / state.FOLDER, COMPUTER)
    _folder(folder / state.AGENTS / AGENT, AGENT)
    opened: list[str] = []
    waited: list[str] = []
    handed: list[object] = []

    def wait(approval: str, session: object, reopen: object) -> tuple[str, object]:
        waited.append(approval)
        raise remote.Unapproved(approval, remote.WAIT_STOPPED)

    monkeypatch.setattr(control, "browse", lambda link: opened.append(link) or True)
    monkeypatch.setattr(remote, "_approved", wait)
    agent = _client(tmp_path, served, monkeypatch, "destroy", {"names": ["alpha"]}, **{state.AGENT_DEVICE: AGENT})
    by_agent = (list(opened), list(waited))
    person = _client(tmp_path, served, monkeypatch, "destroy", {"names": ["beta"], "confirm": "beta"})
    pending = [str(row[0]) for row in served.rows("SELECT id FROM approvals ORDER BY rowid")]

    def asked(*args: object, browse: object = None, **rest: object) -> int:
        handed.append(browse)
        return EXITS["done"]

    monkeypatch.setattr(remote, "asked", asked)
    _client(tmp_path, served, monkeypatch, "destroy", {"names": ["alpha"]}, **{state.AGENT_DEVICE: AGENT})
    _client(tmp_path, served, monkeypatch, "destroy", {"names": ["alpha"]})
    assert agent[0] == EXITS["refused"] and by_agent == ([], []) and len(pending) == 2
    assert f"approval_read tool, with approval_id {pending[0]}" in " ".join(agent[2].split())
    assert person[0] == EXITS["cancelled"] and waited == [pending[1]]
    assert opened == [f"https://{RP}/approvals/{pending[1]}"] and "still waits" in person[2]
    assert handed[0] is None and handed[1] is not None


def test_aw_mcp_at_a_client_registers_the_newest_agent_device_the_controller_lets_in_or_enrols_one(
    tmp_path: Path,
) -> None:
    """L30a's Build, and review 590's M2, L5 and L7: aw mcp at a client registers the newest whole agent folder held
    whose device the controller lets in at its hello, else says why and enrols one behind its approval by --add-device
    agent's road, the person's page opener handed on; a removal enrols nothing; a folder naming another device is no
    device's; an enrolment that leaves other than one new folder registers none; an unreachable or skewed controller is
    said and nothing enrolled (review 594's L2 and L4); and one aw mcp enrols at a time."""
    folder = _folder(tmp_path / state.FOLDER, COMPUTER)
    computer = state.Controller(CONTROLLER, ADDRESS, COMPUTER, folder)
    registered: list[tuple[Mapping[str, object], str]] = []
    made = iter(("agent00000001", "agent00000003", "agent00000004 agent00000005"))
    shut: dict[str, Exception] = {
        "agent00000002": transport.refused(transport.Answered("device.revoked", "revoked", {})),
        "agent00000006": transport.Lost("ssh: connect to host ctl.example port 22: Operation timed out"),
        "agent00000007": transport.Skewed("error: the controller runs another schema"),
    }
    hellos: list[str] = []
    opened: list[object] = []

    def opener(link: str) -> bool:
        return False

    def register(run: object, values: Mapping[str, object], device: str) -> int:
        registered.append((dict(values), device))
        return EXITS["done"]

    def enrol(controller: state.Controller, control_dir: Path, values: Mapping[str, object], **rest: object) -> int:
        assert controller.device == COMPUTER
        assert dict(values) == {control.ADD_DEVICE: "agent", control.APPROVE: None}
        opened.append(rest.get("browse"))
        for name in next(made).split():
            _folder(controller.folder / state.AGENTS / name, name)
        return EXITS["done"]

    class Greeted:
        def close(self) -> None:
            pass

    def connect(controller: state.Controller, control_dir: Path) -> Greeted:
        hellos.append(controller.device)
        if controller.device in shut:
            raise shut[controller.device]
        return Greeted()

    def asked(values: Mapping[str, object]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        status = agents.asked(
            computer, tmp_path, RUN, values, connect=connect, register=register, out=out, err=err, browse=opener
        )
        return status, out.getvalue(), err.getvalue()

    base = int(time.time()) - 1000

    def aged(name: str, seconds: int, device: str | None = None) -> None:
        _folder(folder / state.AGENTS / name, device or name)
        os.utime(folder / state.AGENTS / name / state.FILE, (seconds, seconds))

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(control, "asked", enrol)
        removed = asked({"remove": True})
        first = asked({"attended": "1"})
        os.utime(folder / state.AGENTS / "agent00000001" / state.FILE, (base - 20, base - 20))
        again = asked({})
        aged("agent0000beef", base, device="agent00000001")
        aged("agent00000002", base - 10)
        revoked = asked({})
        os.utime(folder / state.AGENTS / "agent00000003" / state.FILE, (base - 30, base - 30))
        unmade = asked({})
        aged("agent00000006", int(time.time()) + 100)
        unreachable = asked({})
        aged("agent00000007", int(time.time()) + 200)
        skewed = asked({})
        with open(folder / locks.FOLDER_LOCK, "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            busy = asked({})
    assert removed[0] == first[0] == again[0] == revoked[0] == EXITS["done"]
    assert [device for _, device in registered] == ["", "agent00000001", "agent00000001", "agent00000003"]
    assert registered[1][0] == {"attended": "1"} and "enrolled here already" in again[1]
    assert hellos == ["agent00000001", "agent00000002", "agent00000002", "agent00000006", "agent00000007"]
    assert opened == [opener] * 3
    assert unreachable[0] == skewed[0] == EXITS["failed"] and "cannot be reached" in unreachable[2]
    assert "another schema" in skewed[2] and "enrolling another" not in unreachable[1] + skewed[1]
    assert "agent00000002" in revoked[1] and "device.revoked" in revoked[1] and "enrolling another" in revoked[1]
    assert unmade[0] == EXITS["failed"] and "no new one is here to name" in unmade[2] and len(registered) == 4
    assert busy[0] == EXITS["refused"] and "another aw mcp" in busy[2] and len(registered) == 4


def test_aw_mcp_s_approve_goes_to_the_device_it_enrols_and_is_refused_for_one_held_or_with_no_controller(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review 590's M3 (card L30c): aw mcp --approve every_change at a client enrols its device with it, as it does
    where the controller shuts out the one held here (review 598's L5); with a device held here that the controller
    lets in, which it cannot change, it registers nothing; beside --remove or --show (L2), and standalone, refused."""
    from claude_vm.engine import mcp

    folder = _folder(tmp_path / state.FOLDER, COMPUTER)
    computer = state.Controller(CONTROLLER, ADDRESS, COMPUTER, folder)
    asked: list[dict[str, object]] = []
    registered: list[str] = []

    def enrol(controller: state.Controller, control_dir: Path, values: Mapping[str, object], **rest: object) -> int:
        asked.append(dict(values))
        made = f"agent0000000{len(asked)}"
        _folder(controller.folder / state.AGENTS / made, made)
        return EXITS["done"]

    class Greeted:
        def close(self) -> None:
            pass

    shut: list[str] = []

    def connect(*_: object) -> Greeted:
        if shut:
            raise transport.Lost(shut[0], "revoked")
        return Greeted()

    def register(run: object, values: Mapping[str, object], device: str) -> int:
        registered.append(device)
        return EXITS["done"]

    def ask(**more: object) -> tuple[int, str]:
        err = io.StringIO()
        given = {"approve": "every_change", **more}
        status = agents.asked(
            computer, tmp_path, RUN, given, connect=connect, register=register, out=io.StringIO(), err=err
        )
        return status, err.getvalue()

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(control, "asked", enrol)
        first, held = ask(), ask()
        unenrolling = [ask(remove=True), ask(show=True)]
        shut.append("it revoked this device")
        replaced = ask()
    standalone = [mcp.mcp(RUN, approve="every_change", remove=True), mcp.mcp(RUN, approve="every_change")]
    assert first[0] == EXITS["done"] and replaced == (EXITS["done"], "")
    assert asked == [{control.ADD_DEVICE: "agent", control.APPROVE: "every_change"}] * 2
    assert held[0] == EXITS["refused"] and "agent00000001 held here was enrolled" in held[1]
    assert "without --approve" in held[1] and registered == ["agent00000001", "agent00000002"]
    assert unenrolling == [(EXITS["refused"], mcp.UNENROLLING + "\n")] * 2
    assert standalone == [EXITS["refused"]] * 2
    assert capsys.readouterr().err == mcp.UNENROLLING + "\n" + mcp.UNCONTROLLED + "\n"


def test_aw_mcp_at_a_client_hands_on_every_field_of_the_mcp_row() -> None:
    """Review 590's L6: engine/mcp.py's FIELDS, what agents.py hands aw mcp's handler, are the mcp row's own."""
    from claude_vm.engine import mcp

    row = VERBS["mcp"]
    fields = {option.field for option in check.options_of(row)} | ({row.words.field} if row.words else set())
    assert set(mcp.FIELDS) == fields and len(mcp.FIELDS) == len(fields)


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
        opener.append(_.get("browse"))
        return EXITS["done"]

    opener: list[object] = []
    monkeypatch.setattr(agents, "asked", asked)
    status = _client(tmp_path, served, monkeypatch, "mcp", {"attended": "1"})[0]
    assert (status, handed, served.sessions) == (EXITS["done"], [(COMPUTER, {"attended": "1"})], [])
    assert opener == [control.browse]
    assert state.read(folder, CONTROLLER).device == COMPUTER


def test_the_server_names_the_agent_device_as_the_client_reads_it() -> None:
    """mcp_serve.py writes the variable and the device's form again, as no module outside control/ imports it."""
    assert (mcp_serve.AGENT_DEVICE, mcp_serve.DEVICE_NAME.pattern) == (state.AGENT_DEVICE, state.DEVICE.pattern)
