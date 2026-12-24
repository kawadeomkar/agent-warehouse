"""Admission to the service's API, lib/claude_vm/control/service/admission.py (docs/architecture/engine/11-control.md
§16.11).

A connection to the API's socket is admitted by the account of its peer, read from the kernel when it connects, to a
role's frozen set of methods: root's (the updater runs as root, and no socket tells it from any other root process),
a job's (only what a job sends about its own job) and the bridge's. The bridge's peer must first attach a device in
its connection's first line, and the device's kind narrows the bridge's set again. A client cannot state a device: the
attach is taken from the bridge's account alone and only as a connection's first line, and any later line naming it
cuts the connection off. The page, in the service's own process, is admitted by its session's device to every method
but the four kinds of thing the report says the page may not call, refused by the one dispatch. A revoke marks the
device, closes its open connections at once and has the bridge's key file rewritten without its line: the device's
next login fails at that rewrite, not at a look-up by sshd (the weaker of the owner's B's two points, item 13).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import socket
import sqlite3
import tempfile
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import pytest
from test_control_approvals import BY_COMPUTER

from claude_vm.control import names
from claude_vm.control.names import Role
from claude_vm.control.service import admission, api, health, store
from claude_vm.schema.words import VERBS

NOW = 1_000_000
ME = os.getuid()
PERSONS = ["cancel", "deploy", "destroy", "hello", "login", "logs", "settings", "status"]
FOLLOWS = sorted([*PERSONS, "health", "job.cancel", "job.follow"])
READS = sorted([*FOLLOWS, "approval.read"])
ACTS = ["controller.reboot", "controller.update", "device.add", "device.set"]
CONTROLS = ["audit.list", "controller.reboot", "device.add", "device.enrol", "device.list", "device.machines"]
CONTROLS += ["agents.free", "job.list", "passkey.remove"]
# The whole table, by role and device kind, over a registry of an operation for every verb of the table of verbs (each
# its method named for its verb), scheduler.kick and health. (service, None) is the page. A Claude sign-in is started
# by a computer, an agent or the page, and completed by a computer or the page alone (card L27); read by all three, and
# cancelled by a computer or the page alone (card L21e). The saves a destroy
# sealed are listed and collected by a computer alone (card L23). The GitHub App's making, its start and its complete,
# is a computer's alone, through the bridge (card L46f), and so is Tailscale's web login, its start and its check (card
# L21m), and GitHub's renewal a login at a client asks (card L21l), and the retire's hand-back and key job (L68, L68b).
TABLE = {
    ("root", None): ["device.first", "enrol.link", "enrol.signers", "hello", "saves.keep", "scheduler.kick"],
    ("job", None): ["fleet.opted", "hello"],
    ("bridge", "computer"): sorted(
        [*READS, *ACTS, "device.enrol", "save.collected", "save.list", "signin.complete", "signin.start"]
        + ["signin.cancel", "signin.read"]
        + ["devices.reviewed", "host", "machine.released", "machine.road", "secret.replace", "vault"]
        + ["machines.listed", "retire.drained", "retire.hold", "retire.lift", "retire.handed"]
        + ["retire.keyed", "retire.told", "retire.given_up", "store.rekey"]
        + ["credentials.app", "credentials.app.complete", "machine.take", "taken.read", "machine.scan", "machine.prove"]
        + ["tailscale.check", "tailscale.start", "credentials.renew"]
    ),
    ("bridge", "agent"): sorted([*READS, "host", "signin.read", "signin.start"]),
    ("bridge", "editor"): ["hello"],
    ("service", None): sorted(
        [
            *FOLLOWS,
            *CONTROLS,
            "apikey.check",
            "approval.approve",
            "approval.get",
            "device.revoke",
            "push.subscribe",
            "retire.lift",
            "saves.kept",
            "saves.unkeep",
            "secret.replace",
            "setup.answer",
            "setup.tasks",
            "signin.cancel",
            "signin.complete",
            "signin.read",
            "signin.start",
        ]
    ),
}
BARRED = {
    "administrator": ["control", "init"],
    "enrolment": ["init"],
    "secret": ["vault"],
    "laptop": ["code", "control", "help", "host", "install", "mcp", "release"],
}
DEVICES = {
    "laptop1": ("computer", "SHA256:laptop1", None),
    "agent1": ("agent", "SHA256:agent1", None),
    "editor1": ("editor", "SHA256:editor1", None),
    "gone1": ("computer", "SHA256:gone1", NOW - 10),
    "phone1": ("computer", None, None),
}


async def _echo(arguments: Mapping[str, object], caller: api.Caller) -> object:
    return dict(arguments)


def _api(audits: list[tuple[api.Caller, str, str]]) -> api.Api:
    async def audit(caller: api.Caller, method: str, code: str) -> None:
        audits.append((caller, method, code))

    operations = (
        *(api.Operation(verb, verb, _echo) for verb in VERBS),
        api.Operation(admission.KICK, None, _echo),
        api.Operation(health.HEALTH, None, _echo),
        api.Operation(api.FLEET_OPTED, None, _echo),
    )
    return api.Api("3.1.0", operations, audit=audit)


def _put(connection: sqlite3.Connection) -> None:
    for name, (kind, fingerprint, revoked) in DEVICES.items():
        key = None if fingerprint is None else f"ssh-ed25519 {name}"
        node = f"n{name}" if kind == "computer" else None
        connection.execute(
            "INSERT INTO devices (name, kind, public_key, fingerprint, node, added_at, revoked_at, enrolled_by) "
            f"VALUES (?, ?, ?, ?, ?, 0, ?, {BY_COMPUTER})",
            (name, kind, key, fingerprint, node, revoked),
        )
    sessions = {b"current": ("laptop1", NOW + 60), b"expired": ("laptop1", NOW), b"of-gone": ("gone1", NOW + 60)}
    for digest, (device, expires) in sessions.items():
        connection.execute(
            "INSERT INTO sessions (digest, device, node, created_at, expires_at) "
            "VALUES (?, (SELECT id FROM devices WHERE name = ?), ?, 0, ?)",
            (digest, device, f"n{device}", expires),
        )


@dataclass
class Service:
    admission: admission.Admission
    api: api.Api
    store: store.Store
    audits: list[tuple[api.Caller, str, str]]
    rewrites: list[list[str]]


@contextlib.asynccontextmanager
async def _service(tmp_path: Path, accounts: Mapping[int, Role]) -> AsyncIterator[Service]:
    state = tmp_path / "state"
    state.mkdir(parents=True)
    audits: list[tuple[api.Caller, str, str]] = []
    rewrites: list[list[str]] = []

    async def rewrite(devices: Sequence[admission.Device]) -> None:
        rewrites.append([device.name for device in devices])

    async with await store.Store.open(state / "store.sqlite") as opened:
        await opened.write(_put)
        served = _api(audits)
        admitted = admission.Admission(served, opened, accounts, rewrite, clock=lambda: NOW)
        yield Service(admitted, served, opened, audits, rewrites)


@contextlib.asynccontextmanager
async def _listening(served: api.Api, admitted: admission.Admission) -> AsyncIterator[Path]:
    with tempfile.TemporaryDirectory(prefix="adm-", dir="/tmp") as folder:
        path = Path(folder) / "s"
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.bind(str(path))
            sock.listen()
            async with await api.serve(sock, served, admitted.admit):
                yield path


def _serving(service: Service) -> contextlib.AbstractAsyncContextManager[Path]:
    return _listening(service.api, service.admission)


def _request(method: str, ident: int | None = 1, **params: object) -> bytes:
    message: dict[str, object] = {"jsonrpc": "2.0", "method": method, "params": params}
    if ident is not None:
        message["id"] = ident
    return json.dumps(message).encode() + b"\n"


def _attach(device: str = "laptop1", key: str | None = None, ident: int | None = None, **more: object) -> bytes:
    stated = {"device": device, "key": key or f"SHA256:{device}", "from": "100.64.0.7", "channel": "api", **more}
    return _request(api.ATTACH, ident, **stated)


async def _talk(path: Path, *lines: bytes) -> list[dict[str, object]]:
    """Each line sent on one connection, then its end; the replies read until the service closes it."""
    reader, writer = await asyncio.open_unix_connection(str(path))
    try:
        writer.write(b"".join(lines))
        await writer.drain()
        writer.write_eof()
        replies: list[dict[str, object]] = []
        while line := await asyncio.wait_for(reader.readline(), 10):
            replies.append(json.loads(line))
        return replies
    finally:
        writer.close()


def _outcomes(replies: list[dict[str, object]]) -> list[tuple[object, object]]:
    return [(reply["id"], "result" if "result" in reply else _code(reply)) for reply in replies]


def _code(reply: Mapping[str, object]) -> object:
    error = reply["error"]
    assert isinstance(error, dict)
    data = error["data"]
    assert isinstance(data, dict)
    return data["code"]


def _flat(table: Mapping[admission.Seat, frozenset[str]]) -> dict[tuple[str, str | None], list[str]]:
    return {(str(role), kind and str(kind)): sorted(methods) for (role, kind), methods in table.items()}


def test_the_table_of_methods_by_role_and_device_kind_is_this_literal() -> None:
    assert _flat(admission.table(_api([]).operations)) == TABLE


def test_the_page_s_four_kinds_are_data_beside_the_table_and_every_other_verb_is_a_person_s() -> None:
    assert {str(kind): sorted(verbs) for kind, verbs in admission.BARRED.items()} == BARRED
    assert sorted({*admission.PERSONS, "hello"}) == PERSONS
    assert set(VERBS) == admission.PERSONS.union(*admission.BARRED.values())


def test_peer_uid_is_the_account_at_the_other_end_of_the_socket() -> None:
    one, other = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    with one, other:
        assert admission.peer_uid(one) == ME


def test_each_role_is_its_account_s_uid_and_no_two_roles_share_one() -> None:
    uids = {names.ROLE_ACCOUNTS[role]: number for number, role in enumerate(admission.API_ROLES, start=1)}
    assert dict(admission.accounts(uids.__getitem__)) == {1: Role.ROOT, 2: Role.JOB, 3: Role.BRIDGE}
    with pytest.raises(ValueError):
        admission.accounts(lambda account: 7)
    with pytest.raises(KeyError):
        admission.accounts({}.__getitem__)
    assert admission._uid(names.ROOT) == 0


@pytest.mark.anyio
async def test_a_method_outside_a_role_s_set_answers_not_admitted_and_is_audited(tmp_path: Path) -> None:
    async with _service(tmp_path, {ME: Role.ROOT}) as service, _serving(service) as path:
        replies = await _talk(path, _request("hello", 1), _request(admission.KICK, 2), _request("deploy", 3))
    assert _outcomes(replies) == [(1, "result"), (2, "result"), (3, "method.not_admitted")]
    caller = api.Caller(service.admission.table[Role.ROOT, None], ME, Role.ROOT)
    assert service.audits == [(caller, "deploy", "method.not_admitted")]


@pytest.mark.anyio
async def test_a_job_s_peer_is_refused_every_method_but_its_own_job_s(tmp_path: Path) -> None:
    async with _service(tmp_path, {ME: Role.JOB}) as service, _serving(service) as path:
        methods = sorted(service.api.operations)
        replies = await _talk(path, *(_request(method, number) for number, method in enumerate(methods)))
    admitted = [methods[int(str(ident))] for ident, outcome in _outcomes(replies) if outcome != "method.not_admitted"]
    assert admitted == ["fleet.opted", "hello"]
    assert len(replies) == len(methods) == len(service.audits) + 2


@pytest.mark.anyio
async def test_a_peer_of_no_role_is_admitted_to_nothing(tmp_path: Path) -> None:
    async with _service(tmp_path, {}) as service, _serving(service) as path:
        replies = await _talk(path, _request("hello", 1))
    assert _outcomes(replies) == [(1, "method.not_admitted")]
    assert service.audits == [(api.Caller(frozenset(), ME), "hello", "method.not_admitted")]


@pytest.mark.anyio
async def test_the_bridge_s_device_narrows_its_set_by_its_kind(tmp_path: Path) -> None:
    async with _service(tmp_path, {ME: Role.BRIDGE}) as service, _serving(service) as path:
        computer = await _talk(path, _attach("laptop1"), _request("hello", 1), _request("logs", 2))
        editor = await _talk(path, _attach("editor1"), _request("hello", 1), _request("logs", 2))
    assert _outcomes(computer) == [(1, "result"), (2, "result")]
    assert _outcomes(editor) == [(1, "result"), (2, "method.not_admitted")]
    assert [(caller.device, caller.role, method) for caller, method, _ in service.audits] == [
        ("editor1", Role.BRIDGE, "logs")
    ]


@pytest.mark.anyio
async def test_a_client_cannot_state_a_device(tmp_path: Path) -> None:
    """The bridge states the device its key was forced to, in its connection's first line, before it copies a byte of
    the client's; the service takes that line from the bridge's account alone and only first, so a client's own attach,
    after the bridge's or from another account, cuts its connection off unanswered but for one refusal, and a bridge's
    connection whose first line is no attach is never admitted."""
    async with _service(tmp_path / "bridge", {ME: Role.BRIDGE}) as bridged, _serving(bridged) as path:
        after = await _talk(path, _attach("editor1"), _attach("laptop1", ident=1), _request("logs", 2))
        first = await _talk(path, _request("hello", 1), _attach("laptop1"), _request("logs", 2))
    async with _service(tmp_path / "root", {ME: Role.ROOT}) as rooted, _serving(rooted) as path:
        other = await _talk(path, _attach("laptop1"), _request("hello", 1))
    refused = [(None, "method.not_admitted")]
    assert (_outcomes(after), _outcomes(first), _outcomes(other)) == (refused, refused, refused)
    cut = [("editor1", api.ATTACH), (None, api.ATTACH)]
    assert [(caller.device, method) for caller, method, _ in bridged.audits] == cut
    assert [(caller.role, method) for caller, method, _ in rooted.audits] == [(Role.ROOT, api.ATTACH)]


class _Connection:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True

    def is_closing(self) -> bool:
        return self.closed


ATTACHES = [
    pytest.param(_attach("nobody1"), id="unknown-device"),
    pytest.param(_attach("gone1"), id="revoked-device"),
    pytest.param(_attach("laptop1", key="SHA256:editor1"), id="another-device-s-key"),
    pytest.param(_attach(ident=1), id="an-id"),
    pytest.param(_attach(extra="x"), id="a-member-more"),
    pytest.param(_request(api.ATTACH, None, device="laptop1", key="SHA256:laptop1", channel="api"), id="no-address"),
    pytest.param(_request(api.ATTACH, None, device=7, key="SHA256:7", channel="api", **{"from": "::1"}), id="a-number"),
    pytest.param(_attach(channel=["api"]), id="a-list"),
    pytest.param(_attach(channel="bulk"), id="a-bulk-channel-of-no-save"),
    pytest.param(_attach(save="3f9a0c1e7b2d4a58-1"), id="a-save-on-the-api-s-channel"),
    pytest.param(_attach(channel="bulk", save="../etc"), id="a-save-out-of-its-form"),
    pytest.param(_attach("agent1", channel="bulk", save="3f9a0c1e7b2d4a58-1"), id="an-agent-s-bulk-channel"),
    pytest.param(_attach("editor1", channel="bulk", save="3f9a0c1e7b2d4a58-1"), id="an-editor-s-bulk-channel"),
    pytest.param(_attach(channel="input"), id="another-channel"),
    pytest.param(_attach(**{"from": "100.64.0.7\n"}), id="no-address-s-form"),
    pytest.param(_request("hello", 1), id="a-request"),
    pytest.param(b'{"jsonrpc":"2.0","method":"bridge.attach","method":"bridge.attach","params":{}}\n', id="twice"),
    pytest.param(b"not json\n", id="no-json"),
]


@pytest.mark.anyio
@pytest.mark.parametrize("line", ATTACHES)
async def test_an_attach_is_refused_for_a_device_unknown_revoked_or_of_another_key_and_a_line_of_another_form(
    tmp_path: Path, line: bytes
) -> None:
    async with _service(tmp_path, {}) as service:
        assert await service.admission.attach(line, _Connection(), ME) is None
        assert await service.admission.attach(_attach("agent1"), _Connection(), ME) is not None
        bulk = _attach(channel="bulk", save="3f9a0c1e7b2d4a58-1")
        collecting = await service.admission.attach(bulk, _Connection(), ME)
        assert collecting is not None and (collecting.methods, collecting.save) == (frozenset(), "3f9a0c1e7b2d4a58-1")
    assert [(caller.role, method, code) for caller, method, code in service.audits] == [
        (Role.BRIDGE, api.ATTACH, "method.not_admitted")
    ]


SESSIONS: list[tuple[bytes, str | None]] = [
    (b"current", "laptop1"),
    (b"expired", None),
    (b"of-gone", None),
    (b"nobody", None),
]


@pytest.mark.anyio
async def test_the_page_is_admitted_by_its_session_s_device_and_refused_the_four_kinds_in_process(
    tmp_path: Path,
) -> None:
    async with _service(tmp_path, {}) as service:
        callers = [await service.admission.page(digest, f"n{device or 'gone1'}") for digest, device in SESSIONS]
        page = callers[0]
        assert page is not None
        replies = {name: await service.api.dispatch(api.Request(name, {}), page) for name in service.api.operations}
    assert [None if caller is None else caller.device for caller in callers] == [device for _, device in SESSIONS]
    not_admitted = {"error": service.api.error("method.not_admitted")}
    refused = sorted(method for method, reply in replies.items() if reply == not_admitted)
    barred = {verb for verbs in BARRED.values() for verb in verbs}
    assert refused == sorted({*barred, admission.KICK, api.FLEET_OPTED})
    assert sorted(method for _, method, _ in service.audits) == refused
    assert {caller.role for caller, _, _ in service.audits} == {Role.SERVICE}


@pytest.mark.anyio
async def test_a_revoke_closes_the_device_s_connections_and_has_its_line_left_out_of_the_key_file(
    tmp_path: Path,
) -> None:
    opened: list[tuple[asyncio.StreamReader, asyncio.StreamWriter]] = []
    revoked: list[str] = []

    async def told(device: str) -> None:
        revoked.append(device)

    async with _service(tmp_path, {ME: Role.BRIDGE}) as service, _serving(service) as path:
        service.admission.revoked = told
        try:
            for device in ("laptop1", "laptop1", "agent1"):
                reader, writer = await asyncio.open_unix_connection(str(path))
                opened.append((reader, writer))
                writer.write(_attach(device) + _request("hello", 1))
                assert json.loads(await asyncio.wait_for(reader.readline(), 10))["id"] == 1
            assert await service.admission.revoke("laptop1")
            assert not await service.admission.revoke("laptop1")
            ends = [await asyncio.wait_for(reader.read(), 10) for reader, _ in opened[:2]]
            opened[2][1].write(_request("hello", 2))
            kept = json.loads(await asyncio.wait_for(opened[2][0].readline(), 10))
            again = await _talk(path, _attach("laptop1"), _request("hello", 1))
        finally:
            for _, writer in opened:
                writer.close()
    assert ends == [b"", b""]
    assert kept["id"] == 2 and "result" in kept
    assert _outcomes(again) == [(None, "method.not_admitted")]
    assert service.rewrites == [["agent1", "editor1"]] and revoked == ["laptop1"]


class Failed(Exception):
    pass


@pytest.mark.anyio
@pytest.mark.parametrize("raising", ["rewrite", "revoked"])
async def test_a_revoke_tells_the_key_holder_and_rewrites_the_key_file_whichever_of_the_two_raises(
    tmp_path: Path, raising: str
) -> None:
    called: list[str] = []

    async def told(device: str) -> None:
        called.append(f"revoked {device}")
        if raising == "revoked":
            raise Failed

    async def rewrite(devices: Sequence[admission.Device]) -> None:
        called.append("rewrite " + ",".join(device.name for device in devices))
        if raising == "rewrite":
            raise Failed

    async with _service(tmp_path, {ME: Role.BRIDGE}) as service:
        service.admission.revoked = told
        service.admission.rewrite = rewrite
        with pytest.raises(Failed):
            await service.admission.revoke("laptop1")
        assert not await service.admission.revoke("laptop1")
    assert called == ["revoked laptop1", "rewrite agent1,editor1"]


BIG = 2**21


def _waiting(connection: admission.Connection) -> bool:
    return isinstance(connection, asyncio.WriteTransport) and connection.get_write_buffer_size() > 0


@pytest.mark.anyio
async def test_a_request_read_before_a_revoke_never_reaches_its_handler(tmp_path: Path) -> None:
    """A revoke closes a connection, which stops its reads but leaves the lines the service had already read: a line
    read before the revoke and taken from the buffer after it reaches no handler. The client reads nothing until the
    revoke, so the first reply waits in the service's buffer, the close waits for it, and the reply's drain returns."""
    ran: list[str] = []

    async def big(arguments: Mapping[str, object], caller: api.Caller) -> object:
        ran.append("logs")
        return "x" * BIG

    async def record(arguments: Mapping[str, object], caller: api.Caller) -> object:
        ran.append("status")
        return None

    async with _service(tmp_path, {ME: Role.BRIDGE}) as service:
        served = api.Api("3.1.0", (api.Operation("logs", "logs", big), api.Operation("status", "status", record)))
        admitted = admission.Admission(served, service.store, {ME: Role.BRIDGE}, service.admission.rewrite)
        async with _listening(served, admitted) as path:
            reader, writer = await asyncio.open_unix_connection(str(path))
            try:
                writer.write(_attach("laptop1") + _request("logs", 1) + _request("status", 2))
                for _ in range(500):
                    if any(_waiting(one) for one in admitted._open.get("laptop1", set())):
                        break
                    await asyncio.sleep(0.01)
                assert ran == ["logs"]
                assert await admitted.revoke("laptop1")
                said = await asyncio.wait_for(reader.read(), 10)
            finally:
                writer.close()
    assert ran == ["logs"]
    assert said.count(b"\n") == 1 and len(said) > BIG


class _Held:
    """The store, its reads' answers held until the test lets them go."""

    def __init__(self, real: store.Store) -> None:
        self.real = real
        self.gate = asyncio.Event()

    async def read(self, work: Callable[[sqlite3.Connection], object]) -> object:
        answer = await self.real.read(work)
        await self.gate.wait()
        return answer

    async def write(self, work: Callable[[sqlite3.Connection], object]) -> object:
        return await self.real.write(work)


@pytest.mark.anyio
async def test_a_revoke_while_an_attach_reads_its_device_closes_that_connection_too(tmp_path: Path) -> None:
    async with _service(tmp_path, {}) as service:
        held = _Held(service.store)
        service.admission.store = held  # type: ignore[assignment]
        connection = _Connection()
        attaching = asyncio.create_task(service.admission.attach(_attach("laptop1"), connection, ME))
        for _ in range(100):
            if "laptop1" in service.admission._open:
                break
            await asyncio.sleep(0.01)
        await service.admission.revoke("laptop1")
        held.gate.set()
        caller = await attaching
    assert connection.closed
    assert caller is None
