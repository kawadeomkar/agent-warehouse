"""The service's API, lib/claude_vm/control/service/api.py (docs/architecture/engine/11-control.md §16.11).

One JSON-RPC 2.0 request a line on the socket the service is handed, a line at most 262,144 bytes before its newline;
a longer one is answered request.too_long and its connection closed, and the server never removes the socket's path,
which systemd's socket unit holds. Each request is decoded strictly: the envelope's members exactly, an ID of its form,
the arguments of an operation made from a verb of the table of verbs and options held by the one check with exact JSON
types (schema/check.py), a member the operation does not take refused even as null, and a VM's name given as JSON
holding no comma, since the check takes alpha,beta whole and a list already holds several names. The page calls the
same Api.dispatch the socket does, so a form's request meets the one decode and the one refusal. An error never
carries the input: its data.code is a code of the API's one table, its message that code's in the table, and its facts
the service's own values, so that a secret given anywhere in a request is said back by no refusal.
"""

from __future__ import annotations

import asyncio
import gc
import json
import os
import socket
import string
import tempfile
import time
from collections.abc import Iterator, Mapping
from pathlib import Path

import hypothesis
import pytest
from hypothesis import strategies as st

from claude_vm.control import names
from claude_vm.control.job import verbs
from claude_vm.control.keys import service as key_holder
from claude_vm.control.names import Role
from claude_vm.control.service import api
from claude_vm.schema import patterns
from claude_vm.schema.words import VERBS, Option, fate

SECRET = "zqcannedsecret"
RELEASE = "3.1.0"
HOLDER = "0123456789abcdef"
RESOURCE = "machine:alpha"
METHODS = frozenset({"hello", "deploy", "locked", "lying", "factless", "broken", "exits", "opaque", "nan"})
EVERY = api.Caller(METHODS)


async def _echo(arguments: Mapping[str, object], caller: api.Caller) -> object:
    return dict(arguments)


async def _locked(arguments: Mapping[str, object], caller: api.Caller) -> object:
    raise api.Refused("lock.held", holder=HOLDER, resource=RESOURCE, kind="deploy")


async def _lying(arguments: Mapping[str, object], caller: api.Caller) -> object:
    raise api.Refused("lock.held", holder=HOLDER, resource=RESOURCE, kind="deploy", said=SECRET)


async def _factless(arguments: Mapping[str, object], caller: api.Caller) -> object:
    raise api.Refused("lock.held")


async def _exits(arguments: Mapping[str, object], caller: api.Caller) -> object:
    raise SystemExit(0)


async def _nan(arguments: Mapping[str, object], caller: api.Caller) -> object:
    return {"x": float("nan")}


async def _broken(arguments: Mapping[str, object], caller: api.Caller) -> object:
    raise RuntimeError(SECRET)


async def _opaque(arguments: Mapping[str, object], caller: api.Caller) -> object:
    return object()


def _api(faults: list[tuple[str, BaseException]] | None = None) -> api.Api:
    operations = (
        api.Operation("deploy", "deploy", _echo),
        api.Operation("locked", None, _locked),
        api.Operation("lying", None, _lying),
        api.Operation("factless", None, _factless),
        api.Operation("broken", None, _broken),
        api.Operation("exits", None, _exits),
        api.Operation("opaque", None, _opaque),
        api.Operation("nan", None, _nan),
    )
    if faults is None:
        return api.Api(RELEASE, operations)
    return api.Api(RELEASE, operations, lambda method, error: faults.append((method, error)))


def _line(method: object = "hello", params: object = None, ident: object = 1, **envelope: object) -> bytes:
    message: dict[str, object] = {"jsonrpc": "2.0", "id": ident, "method": method, **envelope}
    if params is not None:
        message["params"] = params
    return json.dumps(message).encode() + b"\n"


def _reply(line: bytes) -> dict[str, object]:
    assert line.endswith(b"\n") and line.count(b"\n") == 1, line
    reply = json.loads(line)
    assert isinstance(reply, dict)
    return reply


def _deploy(**params: object) -> bytes:
    return _line("deploy", params)


# Each refusal by the code it is answered with: one in-process call of Api.answer a row.
REFUSED = [
    pytest.param(b"not json\n", "parse", id="not-json"),
    pytest.param(b"\n", "parse", id="empty"),
    pytest.param(b"\xff\n", "parse", id="no-utf-8"),
    pytest.param(b'{"jsonrpc":"2.0","id":1,"method":"hello","params":{"a":NaN}}\n', "parse", id="nan"),
    pytest.param(b"[" * 100_000 + b"\n", "parse", id="too-deep"),
    pytest.param(b"[]\n", "request.invalid", id="batch"),
    pytest.param(b"1\n", "request.invalid", id="no-object"),
    pytest.param(b'{"jsonrpc":"2.0","method":"hello"}\n', "request.invalid", id="no-id"),
    pytest.param(_line(ident=True), "request.invalid", id="id-bool"),
    pytest.param(_line(ident=1.5), "request.invalid", id="id-float"),
    pytest.param(_line(ident=2**53), "request.invalid", id="id-past-its-most"),
    pytest.param(_line(ident=-(2**53)), "request.invalid", id="id-past-its-least"),
    pytest.param(_line(ident=None), "request.invalid", id="id-null"),
    pytest.param(_line(ident="a b"), "request.invalid", id="id-out-of-form"),
    pytest.param(_line(jsonrpc="1.0"), "request.invalid", id="jsonrpc-1.0"),
    pytest.param(_line(extra=1), "request.invalid", id="unknown-member"),
    pytest.param(_line(method=7), "request.invalid", id="method-no-string"),
    pytest.param(b'{"jsonrpc":"2.0","id":1,"id":2,"method":"hello"}\n', "request.invalid", id="member-twice"),
    pytest.param(_line("nope"), "method.unknown", id="unknown-method"),
    pytest.param(_line("hello", []), "hello:object", id="params-array"),
    pytest.param(_line("hello", {"a": 1}), "hello:unknown", id="hello-takes-none"),
    pytest.param(_deploy(names="alpha"), "deploy.names:type", id="names-one-string"),
    pytest.param(_deploy(names=["alpha\n"]), "deploy.names:value", id="trailing-newline"),
    pytest.param(_deploy(names=["alpha,-b"]), "deploy.names:value", id="names-piece-out-of-form"),
    pytest.param(_deploy(names=["alpha,beta"]), "deploy.names:value", id="names-a-comma"),
    pytest.param(_deploy(names=["alpha,"]), "deploy.names:value", id="names-an-empty-piece"),
    pytest.param(_deploy(names=["alpha,,b"]), "deploy.names:value", id="names-an-empty-piece-within"),
    pytest.param(_deploy(names=["<name>"]), "deploy.names:value", id="placeholder"),
    pytest.param(_deploy(cores=8), "deploy.cores:type", id="cores-no-coercion"),
    pytest.param(_deploy(cores="0"), "deploy.cores:value", id="cores-pattern"),
    pytest.param(_deploy(check="yes"), "deploy.check:type", id="flag-no-coercion"),
    pytest.param(_deploy(tags="common", only="template"), "deploy:deploy.6", id="rule"),
    pytest.param(_deploy(names=None, cored=None), "deploy:unknown", id="unknown-even-null"),
    pytest.param(_line("locked"), "lock.held", id="locked"),
    pytest.param(_line("lying"), "internal", id="facts-not-the-table-s"),
    pytest.param(_line("factless"), "internal", id="a-fact-missing"),
    pytest.param(_line("broken"), "internal", id="handler-fails"),
    pytest.param(_line("exits"), "internal", id="handler-exits"),
    pytest.param(_line("opaque"), "internal", id="result-no-json"),
    pytest.param(_line("nan"), "internal", id="result-nan"),
]


@pytest.mark.anyio
@pytest.mark.parametrize(("line", "code"), REFUSED)
async def test_each_refusal_is_a_code_of_the_table_said_by_the_table(line: bytes, code: str) -> None:
    served = _api()
    reply = _reply(await served.answer(line, EVERY))
    assert "result" not in reply
    error = reply["error"]
    assert isinstance(error, dict)
    assert error["data"]["code"] == code
    assert code in served.errors
    facts = {"holder": HOLDER, "resource": RESOURCE, "kind": "deploy"} if code == "lock.held" else {}
    assert error == served.error(code, facts)


@pytest.mark.anyio
async def test_hello_says_the_release_the_schema_s_version_and_the_extensions() -> None:
    reply = _reply(await _api().answer(_line(ident="a-1"), EVERY))
    assert reply == {
        "jsonrpc": "2.0",
        "id": "a-1",
        "result": {"release": RELEASE, "schema": api.SCHEMA, "extensions": ["job.cancel"]},
    }


@pytest.mark.anyio
async def test_a_request_the_check_takes_reaches_its_handler_decoded() -> None:
    reply = _reply(await _api().answer(_deploy(names=["alpha", "b"], cores="8", detach=True, check=None), EVERY))
    assert reply["result"] == {"names": ["alpha", "b"], "cores": "8", "detach": True}


@pytest.mark.anyio
async def test_a_method_the_caller_is_not_admitted_to_is_refused() -> None:
    served = _api()
    reply = _reply(await served.answer(_deploy(names=["alpha"]), api.Caller(frozenset({"hello"}))))
    assert reply["error"] == served.error("method.not_admitted")


@pytest.mark.anyio
async def test_an_internal_error_is_said_to_the_service_s_fault_alone() -> None:
    faults: list[tuple[str, BaseException]] = []
    served = _api(faults)
    methods = ["lying", "factless", "broken", "exits", "opaque", "nan"]
    for method in methods:
        await served.answer(_line(method), EVERY)
    assert [method for method, _ in faults] == methods
    kinds = [api.Refused, api.Refused, RuntimeError, SystemExit, TypeError, ValueError]
    assert [type(error) for _, error in faults] == kinds


# A secret given in each place a request has, each refused; the property below draws every other place.
SECRETS = [
    pytest.param(SECRET.encode() + b"\n", id="the-line"),
    pytest.param(_line(SECRET), id="method"),
    pytest.param(_line(ident=f"{SECRET} x"), id="id"),
    pytest.param(_line(jsonrpc=SECRET), id="jsonrpc"),
    pytest.param(_line(**{SECRET: SECRET}), id="envelope-member"),
    pytest.param(_line("deploy", SECRET), id="params"),
    pytest.param(_deploy(names=[f"{SECRET}\n"]), id="names"),
    pytest.param(_deploy(names=[f"{SECRET},-b"]), id="names-piece"),
    pytest.param(_deploy(cores=SECRET), id="value"),
    pytest.param(_deploy(cores=[SECRET]), id="value-type"),
    pytest.param(_line("lying"), id="facts"),
    pytest.param(_deploy(**{SECRET: SECRET}), id="argument-name"),
    pytest.param(_deploy(tags=SECRET), id="rule-that-names-the-value"),
    pytest.param(_line("broken"), id="exception"),
]


@pytest.mark.anyio
@pytest.mark.parametrize("line", SECRETS)
async def test_an_error_never_carries_the_input(line: bytes) -> None:
    """The rule: a refusal never says a value back, which may be a secret (CLAUDE.md, the command line's values), and
    the API's errors are said by code alone: no member of an error is copied from the request but the ID, held to its
    form first. check's own sentence for the rule row says the value: the API never says a sentence of the check's."""
    reply = await _api().answer(line, EVERY)
    assert SECRET.encode() not in reply
    assert "error" in _reply(reply)


# Capitals alone: no code, message or fact of the table holds eight in a row, so eight of them in an error are copied.
DRAWN_SECRET = st.text(alphabet=string.ascii_uppercase, min_size=8, max_size=24)
DEPLOY_FIELDS = sorted(api._fields(VERBS["deploy"]))


@st.composite
def _secret_requests(draw: st.DrawFn) -> tuple[str, bytes]:
    """A drawn secret and a line holding it: the line whole, or a request built from the API's envelope with the
    secret in its method, ID, jsonrpc, a member of its own, its arguments' names or values, or a piece of a value."""
    secret = draw(DRAWN_SECRET)
    if draw(st.booleans()) and draw(st.booleans()):
        junk = st.binary(max_size=8)
        return secret, draw(junk) + secret.encode() + draw(junk) + b"\n"
    held = st.builds(
        lambda before, after: f"{before}{secret}{after}",
        st.sampled_from(["", "alpha,", " ", "-"]),
        st.sampled_from(["", "\n", ",-b", " x"]),
    )
    leaf = st.none() | st.booleans() | st.integers() | st.sampled_from(["alpha", "8", ""]) | held
    value = st.recursive(
        leaf,
        lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.sampled_from([secret, *DEPLOY_FIELDS]), inner),
        max_leaves=6,
    )
    message: dict[str, object] = {
        "jsonrpc": draw(st.sampled_from([api.JSONRPC, secret]) | value),
        "id": draw(st.integers(-(2**53) + 1, 2**53 - 1) | st.just(secret) | value),
        "method": draw(st.sampled_from(["hello", "deploy", "locked", secret]) | value),
    }
    if draw(st.booleans()):
        message["params"] = draw(st.dictionaries(st.sampled_from([secret, *DEPLOY_FIELDS]), value, max_size=4) | value)
    if draw(st.booleans()):
        message[draw(st.sampled_from([secret, "extra", "params"]))] = draw(value)
    return secret, json.dumps(message).encode() + b"\n"


@hypothesis.given(drawn=_secret_requests())
def test_no_eight_bytes_of_a_secret_anywhere_in_a_request_reach_its_error(drawn: tuple[str, bytes]) -> None:
    """C5: for any request built from the API's envelope, the error holds no eight bytes in a row of the secret it was
    given, the ID apart, which is said back only once held to its form."""
    secret, line = drawn
    reply = _reply(asyncio.run(_api().answer(line, EVERY)))
    said = json.dumps(reply.get("error", {}))
    assert not [secret[at : at + 8] for at in range(len(secret) - 7) if secret[at : at + 8] in said], said


@pytest.fixture
def listening() -> Iterator[tuple[socket.socket, Path]]:
    with tempfile.TemporaryDirectory(prefix="api-", dir="/tmp") as folder:
        path = Path(folder) / "s"
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.bind(str(path))
        sock.listen()
        yield sock, path
        sock.close()


def _talk(path: Path, *writes: bytes) -> list[dict[str, object]]:
    """Each write sent on one connection, a tenth of a second apart, then the replies read to its end."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(10)
        client.connect(str(path))
        try:
            for number, write in enumerate(writes):
                if number:
                    time.sleep(0.1)
                client.sendall(write)
            client.shutdown(socket.SHUT_WR)
        except (BrokenPipeError, ConnectionResetError):
            pass
        read = b""
        while True:
            try:
                chunk = client.recv(65536)
            except ConnectionResetError:
                break
            if not chunk:
                break
            read += chunk
    return [_reply(line + b"\n") for line in read.split(b"\n")[:-1]]


async def _every(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> api.Caller:
    return EVERY


async def _serving(sock: socket.socket) -> asyncio.Server:
    return await api.serve(sock, _api(), _every)


HELLO = {"release": RELEASE, "schema": api.SCHEMA, "extensions": ["job.cancel"]}


@pytest.mark.anyio
async def test_a_request_split_across_writes_is_one_request(listening: tuple[socket.socket, Path]) -> None:
    sock, path = listening
    line = _line()
    async with await _serving(sock):
        replies = await asyncio.to_thread(_talk, path, line[:9], line[9:20], line[20:])
    assert [reply.get("result") for reply in replies] == [HELLO]


@pytest.mark.anyio
async def test_two_requests_in_one_write_are_answered_in_order(listening: tuple[socket.socket, Path]) -> None:
    sock, path = listening
    async with await _serving(sock):
        replies = await asyncio.to_thread(_talk, path, _line(ident=1) + _line("nope", ident=2))
    assert [(reply["id"], "result" in reply) for reply in replies] == [(1, True), (2, False)]


@pytest.mark.anyio
async def test_a_line_past_its_most_is_refused_and_ends_its_connection(listening: tuple[socket.socket, Path]) -> None:
    sock, path = listening
    most = _line().rstrip(b"\n").ljust(api.LINE_MOST) + b"\n"
    past = _line(SECRET).rstrip(b"\n").ljust(api.LINE_MOST + 1) + b"\n"
    async with await _serving(sock):
        held = await asyncio.to_thread(_talk, path, most)
        refused = await asyncio.to_thread(_talk, path, past, _line())
    assert [reply.get("result") for reply in held] == [HELLO]
    assert [reply.get("error") for reply in refused] == [_api().error("request.too_long")]
    assert SECRET not in json.dumps(refused)


@pytest.mark.anyio
async def test_a_form_s_request_meets_the_socket_s_decode_and_refusal(listening: tuple[socket.socket, Path]) -> None:
    sock, path = listening
    taken = {"names": ["alpha"], "cores": "8"}
    refused = {"names": ["alpha\n"]}
    async with await _serving(sock):
        replies = await asyncio.to_thread(_talk, path, _deploy(**taken) + _deploy(**refused))
    form = _api()
    by_form = [await form.dispatch(api.Request("deploy", params), EVERY) for params in (taken, refused)]
    assert [{key: reply[key] for key in reply if key not in ("jsonrpc", "id")} for reply in replies] == by_form
    assert by_form[0] == {"result": taken}
    assert by_form[1] == {"error": form.error("deploy.names:value")}


@pytest.mark.anyio
async def test_the_server_never_removes_the_socket_s_path(listening: tuple[socket.socket, Path]) -> None:
    sock, path = listening
    async with await _serving(sock):
        assert path.is_socket()
    assert path.is_socket()


@pytest.mark.anyio
@pytest.mark.parametrize("server", ["api.serve", "Holder.serve"])
async def test_a_handler_waiting_after_its_caller_s_end_is_held_until_it_answers(
    listening: tuple[socket.socket, Path], tmp_path: Path, server: str
) -> None:
    """L77, as L76 found at the relay: once a caller has sent its end (the bridge's, at its input's end), a handler
    waiting on another connection is reached from nothing but itself, so serve holds it in handling, and a collection
    while it waits ends no request (without the hold: no reply, "Task was destroyed but it is pending"). The API's
    server and the key holder's each hold their own; today's key holder's handlers wait on a thread or the holder's
    lock, and the stand-in reads a connection of its own."""
    sock, path = listening
    asked, collected = asyncio.Event(), asyncio.Event()

    async def answering(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readline()
        asked.set()
        await collected.wait()
        writer.write(b"answered\n")
        await writer.drain()
        writer.close()

    async def waiting(arguments: Mapping[str, object], caller: object) -> dict[str, object]:
        reader, writer = await asyncio.open_unix_connection(str(path.with_name("other")))
        try:
            writer.write(b"?\n")
            return {"said": (await reader.readline()).decode().strip()}
        finally:
            writer.close()

    async def admitted(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> api.Caller:
        return api.Caller(frozenset({"waiting"}))

    if server == "api.serve":
        served = api.Api(RELEASE, (api.Operation("waiting", None, waiting),))
        method, handling, serving = "waiting", served.handling, api.serve(sock, served, admitted)
    else:
        holder = key_holder.Holder({os.getuid(): Role.SERVICE}, tmp_path / "keys")
        holder._handlers[key_holder.STATUS] = waiting
        method, handling, serving = key_holder.STATUS, holder.handling, holder.serve(sock)
    other = await asyncio.start_unix_server(answering, path=str(path.with_name("other")))
    try:
        async with await serving:
            reader, writer = await asyncio.open_unix_connection(str(path))
            writer.write(_line(method, {}))
            writer.write_eof()
            await asyncio.wait_for(asked.wait(), 10)
            gc.collect()
            collected.set()
            said = await asyncio.wait_for(reader.read(), 10)
            writer.close()
    finally:
        other.close()
        await other.wait_closed()
    replies = [json.loads(line).get("result") for line in said.splitlines()]
    assert (replies, handling) == ([{"said": "answered"}], set())


# The classes of N-13's table, by their codes: JSON-RPC's own, and the service's in its range for a server's errors.
CLASSES = {
    "parse": api.PARSE,
    "request.invalid": api.INVALID,
    "request.too_long": api.INVALID,
    "method.unknown": api.NO_METHOD,
    "method.not_admitted": api.NO_METHOD,
    "lock.held": api.LOCKED,
    "request.reused": api.LIVE,
    "approval.required": api.APPROVAL,
    "approval.refused": api.APPROVAL,
    "agents.cap": api.LIVE,
    "agents.unnamed": api.ARGUMENTS,
    "controller.busy": api.LIVE,
    "controller.held": api.LIVE,
    "controller.rekey": api.LIVE,
    "controller.full": api.LIVE,
    "store.sealed": api.SEALED,
    "devices.review": api.LIVE,
    "internal": api.INTERNAL,
}


def test_the_table_holds_each_class_and_an_operation_s_arguments_are_refused_as_arguments() -> None:
    served = _api()
    assert {code: error.number for code, error in api.ERRORS.items()} == CLASSES
    assert api.LIVE == -32001 and api.ARGUMENTS == -32602
    own = {code: error for code, error in served.errors.items() if code not in api.ERRORS}
    assert own and all(error.number == api.ARGUMENTS for error in own.values())
    assert {code.split(":")[0].split(".")[0] for code in own} == METHODS


@pytest.mark.parametrize(
    "operations",
    [
        pytest.param((api.Operation("Deploy", None, _echo),), id="method-out-of-form"),
        pytest.param((api.Operation("hello", None, _echo),), id="method-twice"),
        pytest.param((api.Operation("bridge.attach", None, _echo),), id="attach"),
        pytest.param((api.Operation("x", "nope", _echo),), id="no-verb"),
        pytest.param((api.Operation("x", None, _echo, {"x.taken": api.Error(api.LOCKED, "taken")}),), id="no-live"),
        pytest.param((api.Operation("x", None, _echo, {"internal": api.Error(api.LIVE, "taken")}),), id="code-taken"),
        pytest.param((api.Operation("x", None, _echo, {"x:unknown": api.Error(api.LIVE, "taken")}),), id="own-code"),
        pytest.param((api.Operation("x", None, _echo, own={"A": api.Own("flag")}),), id="own-out-of-form"),
        pytest.param((api.Operation("x", None, _echo, own={"a": api.Own("list")}),), id="own-of-no-kind"),
        pytest.param((api.Operation("deploy", "deploy", _echo, own={"names": api.Own("flag")}),), id="own-the-verb-s"),
    ],
)
def test_a_registry_out_of_its_rules_is_refused(operations: tuple[api.Operation, ...]) -> None:
    with pytest.raises(ValueError):
        api.Api(RELEASE, operations)


OWN = {
    "key": api.Own("value", lambda value: value.isalpha(), needed=True),
    "quick": api.Own("flag"),
    "after": api.Own("counted"),
}
OWNS = [
    pytest.param({"key": "a"}, {"key": "a"}, id="taken"),
    pytest.param({"key": "a", "quick": True, "after": 0, "names": ["alpha"]}, None, id="taken-beside-the-verb-s"),
    pytest.param({"names": ["alpha"]}, "deploy.key:type", id="needed"),
    pytest.param({"key": None}, "deploy.key:type", id="null"),
    pytest.param({"key": "a1"}, "deploy.key:value", id="not-held"),
    pytest.param({"key": "a", "quick": 1}, "deploy.quick:type", id="flag-a-number"),
    pytest.param({"key": "a", "after": True}, "deploy.after:type", id="counted-a-flag"),
    pytest.param({"key": "a", "after": -1}, "deploy.after:value", id="counted-below-0"),
    pytest.param({"key": "a", "after": 2**53}, "deploy.after:value", id="counted-past-its-most"),
    pytest.param({"key": "a", "other": 1}, "deploy:unknown", id="unknown"),
    pytest.param({"key": "a", "names": ["alpha,"]}, "deploy.names:value", id="the-verb-s-still-held"),
]


@pytest.mark.anyio
@pytest.mark.parametrize(("params", "said"), OWNS)
async def test_an_operation_s_own_arguments_are_decoded_strictly_beside_its_verb_s(
    params: Mapping[str, object], said: object
) -> None:
    served = api.Api(RELEASE, (api.Operation("deploy", "deploy", _echo, own=OWN),))
    reply = await served.dispatch(api.Request("deploy", params), api.Caller(frozenset({"deploy"})))
    if isinstance(said, str):
        assert reply == {"error": served.error(said)}
    else:
        assert reply == {"result": said or params}
    assert {code for code in served.errors if code.split(":")[0] in {"deploy.key", "deploy.quick", "deploy.after"}} == {
        "deploy.key:type",
        "deploy.key:value",
        "deploy.quick:type",
        "deploy.after:type",
        "deploy.after:value",
    }


def test_an_operation_s_live_refusals_join_the_table() -> None:
    taken = api.Error(api.LIVE, "a VM of that name exists")
    served = api.Api(RELEASE, (api.Operation("x", None, _echo, {"vm.name.taken": taken}),))
    assert served.errors["vm.name.taken"] == taken


class _Listening(socket.socket):
    backlog: int | None = None

    def listen(self, backlog: int = 0, /) -> None:
        self.backlog = backlog
        super().listen(backlog)


@pytest.mark.anyio
async def test_the_server_keeps_the_kernel_s_backlog_as_systemd_s_socket_unit_does() -> None:
    """asyncio listens again on the socket it is handed, at 100 unless told: the unit's Backlog= is the kernel's
    SOMAXCONN by default, which a client with a timeout on its connect would otherwise meet as EAGAIN past 100."""
    with tempfile.TemporaryDirectory(prefix="api-", dir="/tmp") as folder:
        sock = _Listening(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.bind(str(Path(folder) / "s"))
        async with await _serving(sock):
            assert sock.backlog == socket.SOMAXCONN


def _given(item: object) -> object:
    """A value the check takes for an option or a verb's words: True, 1, or its pattern's example."""
    kind = item.kind if isinstance(item, Option) else ("repeatable" if item.plural else "value")
    if kind == "flag":
        return True
    if kind == "counted":
        return 1
    example = patterns.PATTERNS[item.pattern].examples[0] if item.pattern else "x"
    return [example] if kind == "repeatable" else example


@pytest.mark.anyio
async def test_an_agent_never_gives_an_argument_its_tool_refuses_whatever_the_opt_in_says() -> None:
    """Card L21 (review 522's M2): each argument an agent's tool refuses, of every verb, is refused at the API for a
    device of kind agent, `--push` among them, while a person's call with it reaches the handler; held in this process
    over the one dispatch."""
    served = api.Api(RELEASE, tuple(api.Operation(verb, verb, _echo) for verb in VERBS))
    person, agent = api.Caller(frozenset(VERBS)), api.Caller(frozenset(VERBS), agent=True)
    refused = {verb: api.refused_to_agents(row) for verb, row in VERBS.items()}
    # deploy's set reaches the job, which holds an agent's to the switch-off list (test_control_verbs.py).
    assert "push" in refused["deploy"] and "adopt" in refused["deploy"] and "set" not in refused["deploy"]
    assert "set" in refused["login"] and "set" in refused["destroy"]
    checked = set()
    for verb, row in VERBS.items():
        tools = row.tools if isinstance(row.tools, tuple) else ()
        fields = {**{o.field: o for o in row.options}, **({row.words.field: row.words} if row.words else {})}
        expected = {
            name
            for name, item in fields.items()
            if not tools or any(fate(item.agent, tool).kind == "refused" for tool in tools)
        }
        assert refused[verb] >= expected, verb
        named = {row.words.field: [patterns.PATTERNS["vm_name"].examples[0]]} if verb == "deploy" and row.words else {}
        for name in sorted(refused[verb] & fields.keys()):
            asked = api.Request(verb, {**named, name: _given(fields[name])})
            reply = await served.dispatch(asked, person)
            if "error" in reply:
                continue
            assert await served.dispatch(asked, agent) == {"error": served.error(f"{verb}.{name}:agent")}, (verb, name)
            checked.add((verb, name))
    assert {("deploy", "push"), ("deploy", "adopt"), ("deploy", "verbosity")} <= checked, checked
    plain = await served.dispatch(api.Request("deploy", {"names": ["alpha"]}), agent)
    assert plain == {"result": {"names": ["alpha"]}}


class _Made:
    """jobs.Jobs's making of an operation, stood in: its handler answers what it was given."""

    def operation(self, method: str, verb: str, plan: object, own: Mapping[str, api.Own]) -> api.Operation:
        return api.Operation(method, verb, _echo, own={**own, "request_id": api.Own("value")})


@pytest.mark.anyio
async def test_an_agent_s_refusals_are_audited_once_a_minute_and_a_person_s_where_admission_refused() -> None:
    """X30's case 3 and review 569's M1 (card L30b): an agent's request refused leaves a row of the trail - a method
    there is none of, under method alone, an argument its tool refuses or the method does not take, a refusal its
    handler made - once a minute for its device and method, none where its handler wrote its own (api.Audited); a
    person's, only admission's."""
    rows: list[tuple[object, str, str]] = []

    async def audit(caller: api.Caller, method: str, code: str) -> None:
        rows.append((caller.device, method, code))

    async def unopened() -> list[str] | None:
        return None

    async def audited(arguments: Mapping[str, object], caller: api.Caller) -> object:
        raise api.Audited("lock.held", holder=HOLDER, resource=RESOURCE, kind="deploy")

    hidden = api.Operation("hidden", None, _echo)
    unhosted = verbs.operation(_Made(), unopened)  # type: ignore[arg-type]
    operations = (unhosted, api.Operation("locked", None, audited), hidden)
    served = api.Api(RELEASE, operations, audit=audit)
    now = [0.0]
    served.clock = lambda: now[0]
    methods = frozenset({names.DEPLOY, "locked"})
    agents = [api.Caller(methods, 1000, Role.BRIDGE, device, agent=True) for device in ("agent1", "agent2")]
    person = api.Caller(methods, 1000, Role.BRIDGE, "laptop1")
    deploy = names.DEPLOY
    asks = [
        (agents[0], "signin", {}),
        (agents[0], "Settings!", {}),
        (agents[0], deploy, {"names": ["x30-d1"], "push": "on"}),
        (agents[0], deploy, {"names": ["x30-d1"], "agents_vm_cap": 50}),
        (agents[1], "signin", {}),
        (None, "", {}),
        (agents[0], deploy, {"names": ["x30-d1"]}),
        (agents[0], "locked", {}),
        (agents[0], "hidden", {}),
        (person, "signin", {}),
        (person, deploy, {"names": ["x30-d1"], "set": ["agents_vm_cap=50"]}),
        (person, "locked", {}),
        (person, "hidden", {}),
    ]
    said = []
    for caller, method, given in asks:
        if caller is None:
            now[0] += api.SAID_EVERY
            continue
        reply = await served.dispatch(api.Request(method, given), caller)
        said.append(reply["error"]["data"]["code"])  # type: ignore[index]
    unknown, refused = "method.unknown", f"{deploy}.unopened"
    assert said == [unknown, unknown, f"{deploy}.push:agent", f"{deploy}:unknown", unknown, refused, "lock.held"] + [
        "method.not_admitted",
        unknown,
        refused,
        "lock.held",
        "method.not_admitted",
    ]
    assert rows == [
        ("agent1", api.UNNAMED, unknown),
        ("agent1", deploy, f"{deploy}.push:agent"),
        ("agent2", api.UNNAMED, unknown),
        ("agent1", deploy, refused),
        ("agent1", "hidden", "method.not_admitted"),
        ("laptop1", "hidden", "method.not_admitted"),
    ]


@pytest.mark.anyio
async def test_an_agent_s_refusals_past_kept_most_keys_are_not_written_until_one_ages_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review 575's L2 (card L30b): the throttle keeps at most KEPT_MOST keys of device and method, a refusal past them
    written only once one is a minute old, so no number of agents' devices grows it or fills the trail."""
    rows: list[tuple[object, str, str]] = []

    async def audit(caller: api.Caller, method: str, code: str) -> None:
        rows.append((caller.device, method, code))

    monkeypatch.setattr(api, "KEPT_MOST", 2)
    served = api.Api(RELEASE, (), audit=audit)
    now = [0.0]
    served.clock = lambda: now[0]
    for device in ("agent1", "agent2", "agent3"):
        await served.dispatch(api.Request("signin", {}), api.Caller(frozenset(), 1000, Role.BRIDGE, device, agent=True))
    now[0] += api.SAID_EVERY
    await served.dispatch(api.Request("signin", {}), api.Caller(frozenset(), 1000, Role.BRIDGE, "agent3", agent=True))
    assert [device for device, _, _ in rows] == ["agent1", "agent2", "agent3"]
