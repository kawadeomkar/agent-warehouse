"""aw vault and aw host at a controller's client (docs/architecture/engine/11-control.md §16.11, cards L21h and L21j):
the controller's vault and host, control/service/lists.py, list the vault's closed list the key holder keeps, by name
only, and the fleet's hosts; the clients, control/client/vault.py and control/client/hosts.py, show them, and vault
<name> asks secret.replace's approval for the entry, waits for a passkey, then hands one secret to the key holder's
secret.put on the bridge's input channel, never said back, which the key holder takes once the service told it of the
spent approval; secret.remove takes out a name the key holder lets go behind the same approval, and vault --remove
asks it. Every other form is refused with what it is at a controller, nothing asked.
"""

from __future__ import annotations

import asyncio
import functools
import hashlib
import io
import json
import os
import re
import socket
import sqlite3
import sys
import tempfile
import types
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import harness
import pytest
from aw_kit import environment
from harness import REPO

from claude_vm.control.client import control, hosts, remote, state, transport, vault
from claude_vm.control.keys import service as key_holder
from claude_vm.control.keys.store import Store as KeyStore
from claude_vm.control.names import Role
from claude_vm.control.service import api, approvals, audit, credentials, holder, jobs, lists, store
from claude_vm.control.service.admission import Kind
from claude_vm.fleet import vaultkey
from claude_vm.schema.words import EXITS, VERBS
from claude_vm.secret import Secret

CONTROLLER = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
RUN = types.SimpleNamespace(detach=False, detached_run=False, set=(), verbosity=0)
VALUE = "ghp_" + "Zq9" * 12
LAPTOP = api.Caller(frozenset({lists.VAULT, lists.HOST}), 1000, Role.BRIDGE, "laptop1")
NOW = 1_000_000
SPENT = {"approval": "a" * 32, "name": "github_token"}


# ---------------------------------------------------------------- the controller's lists ----


@pytest.mark.anyio
async def test_the_controller_lists_the_closed_list_s_names_it_keeps_and_its_hosts_never_a_value() -> None:
    """The service's vault over a Holder over a stand-in key holder: its status's names of the closed list alone, the
    key holder's own (the fleet key, a probe key, a minted token, an audit token) left out, its hosts null while the
    fleet is unread; sealed is vault.sealed, a key holder that does not answer, answers an error or lists no names
    vault.unreached; host the fleet's hosts, host.unread while none is read."""
    said: list[dict[str, object]] = [
        {
            "sealed": False,
            "secrets": {"github_token": 2, "token@lab": 1, "fleet_ssh_key": 1, "probe_key": 1, "github_login": 3},
            "refused": ["github_token"],
        },
        {"sealed": True, "secrets": {"github_token": 2}, "refused": []},
        {"sealed": False, "secrets": {"github_token": 2}, "refused": []},
        {"sealed": False, "secrets": {"github_token": 2}},
    ]
    read: list[Sequence[str] | None] = [["nuc", "lab"], None, ["nuc", "lab"], None]

    async def answered(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while line := await reader.readline():
            asked = json.loads(line)
            result = said.pop(0) if asked["method"] == "status" else {}
            writer.write(json.dumps({"jsonrpc": "2.0", "id": asked["id"], "result": result}).encode() + b"\n")
            await writer.drain()
        writer.close()

    async def fleet_hosts() -> Sequence[str] | None:
        return read.pop(0)

    async def internal() -> holder.Names | None:
        raise api.Refused("internal")

    with tempfile.TemporaryDirectory(prefix="l21h-", dir="/tmp") as folder:
        async with await store.Store.open(Path(folder) / "store.sqlite") as opened:
            keys = holder.Holder(opened, Path(folder) / "k", wait=2)
            served = api.Api("3.1.0", lists.operations(keys.held, fleet_hosts))
            async with await asyncio.start_unix_server(answered, str(Path(folder) / "k")):
                replies = [await served.dispatch(api.Request(lists.VAULT, {}), LAPTOP) for _ in range(4)]
            replies.append(await served.dispatch(api.Request(lists.VAULT, {}), LAPTOP))
            replies += [await served.dispatch(api.Request(lists.HOST, {}), LAPTOP) for _ in range(2)]
            replies.append(await served.dispatch(api.Request(lists.VAULT, {"name": "github_token"}), LAPTOP))
            erring = api.Api("3.1.0", lists.operations(internal, fleet_hosts))
            replies.append(await erring.dispatch(api.Request(lists.VAULT, {}), LAPTOP))
    assert replies[0] == {"result": {"secrets": ["github_token", "token@lab"], "hosts": ["lab", "nuc"]}}
    assert replies[2] == {"result": {"secrets": ["github_token"], "hosts": None}}
    assert [_code(reply) for reply in (replies[1], *replies[3:5])] == [lists.SEALED, lists.UNREACHED, lists.UNREACHED]
    assert replies[5] == {"result": {"hosts": ["lab", "nuc"]}}
    assert [_code(reply) for reply in replies[6:]] == [lists.UNREAD, "vault:unknown", lists.UNREACHED]


def _code(reply: Mapping[str, object]) -> object:
    error = reply.get("error")
    return error["data"]["code"] if isinstance(error, dict) else None


async def _machines(verb: str, given: Mapping[str, object]) -> list[approvals.Machine]:
    return []


async def _untold(device: str, name: str) -> None:
    raise OSError("the key holder did not answer")


@pytest.mark.anyio
async def test_a_computer_s_put_is_refused_until_a_passkey_s_approval_of_its_entry_is_spent_then_taken_once() -> None:
    """Card L21j, the bridge's road whole: a computer's secret.replace asks the approval of its entry; the key holder
    refuses the bridge's put (secret.unapproved) until a passkey approved it and its repeat spent it, which tells the
    key holder through the service's Holder, and then takes it once; the page's spend tells it nothing; the approval
    and each spend's audit row name the entry, never a value; a spend the key holder was not told of is untold; under
    approvals_cli typed, the typed computer's own replace is approved at its terminal and told as after a passkey.
    While a retire holds the controller, an approved replace is refused controller.held (review 673's M5)."""
    asking = api.Caller(frozenset({credentials.REPLACE}), 1000, Role.BRIDGE, "laptop1")
    paged = api.Caller(frozenset({credentials.REPLACE}), None, Role.SERVICE, "laptop1")
    bridge = key_holder.Peer(1000, Role.BRIDGE, device="laptop1")

    def device(connection: sqlite3.Connection) -> None:
        connection.execute(
            "INSERT INTO devices (name, kind, public_key, fingerprint, added_at) VALUES (?, ?, ?, ?, 0)",
            ("laptop1", "computer", "ssh-ed25519 l", "SHA256:l"),
        )

    async def put() -> object:
        reply = await keys.dispatch(api.Request(key_holder.PUT, {"name": "github_token", "value": VALUE}), bridge)
        return reply.get("result", _code(reply))

    with tempfile.TemporaryDirectory(prefix="l21j-", dir="/tmp") as folder:
        root = Path(folder)
        keys = key_holder.Holder({os.getuid(): Role.SERVICE}, root / "keys")
        keys.store = KeyStore.create(root / "keys", {})
        keys.devices = {"laptop1": key_holder.Device(Kind.COMPUTER, False)}
        async with await store.Store.open(root / "store.sqlite") as opened:
            await opened.write(device)
            trail = await audit.Trail.open(opened, str(root / "journal"), lambda: NOW, lambda fault: None)
            listing = approvals.Approvals(opened, trail.job, _machines, "https://ctl.example", lambda: NOW)
            told = holder.Holder(opened, root / "k", wait=2)
            served = api.Api("3.1.0", (credentials.operation(listing, told.approved),))

            async def asked(request: str, caller: api.Caller = asking) -> dict[str, object]:
                given = {credentials.NAME: "github_token", "request_id": request}
                return await served.dispatch(api.Request(credentials.REPLACE, given), caller)

            async def approve(reply: Mapping[str, object]) -> None:
                error = reply["error"]
                assert isinstance(error, dict), reply
                query = "UPDATE approvals SET state = 'approved' WHERE id = ?"
                await opened.write(lambda connection: connection.execute(query, (error["data"]["approval"],)))

            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.bind(str(root / "k"))
                sock.listen()
                server = await keys.serve(sock)
                try:
                    first = await asked("1" * 32)
                    puts = [await put()]
                    await approve(first)
                    puts.append(await put())
                    spent = await asked("1" * 32)
                    puts += [await put(), await put()]
                    await approve(await asked("2" * 32, paged))
                    by_page = await asked("2" * 32, paged)
                    await opened.write(functools.partial(_typed, "typed:laptop1"))
                    typed = await asked("5" * 32)
                    puts.append(await put())
                    await opened.write(functools.partial(_typed, None))
                finally:
                    server.close()
                    server.abort_clients()
                    await server.wait_closed()
            told_nothing = dict(keys.approved)
            unheard = api.Api("3.1.0", (credentials.operation(listing, _untold),))
            given = {credentials.NAME: "github_token", "request_id": "3" * 32}
            await approve(await unheard.dispatch(api.Request(credentials.REPLACE, given), asking))
            untold = await unheard.dispatch(api.Request(credentials.REPLACE, given), asking)
            hold = "INSERT INTO settings (name, value, changed_at) VALUES (?, 'laptop1', 0)"
            await opened.write(lambda connection: connection.execute(hold, (jobs.HOLD,)))
            given = {credentials.NAME: "github_token", "request_id": "4" * 32}
            await approve(await unheard.dispatch(api.Request(credentials.REPLACE, given), asking))
            held = await unheard.dispatch(api.Request(credentials.REPLACE, given), asking)
            kept = await opened.read(lambda connected: connected.execute("SELECT operation FROM approvals").fetchall())
            rows = await opened.read(lambda connected: connected.execute("SELECT * FROM audit").fetchall())
            query = "SELECT subject, outcome FROM audit WHERE operation = ? ORDER BY seq"
            named = await opened.read(lambda connected: connected.execute(query, (credentials.REPLACE,)).fetchall())
            await trail.aclose()
    assert _code(first) == approvals.REQUIRED
    assert puts == ["secret.unapproved", "secret.unapproved", {"version": 1}, "secret.unapproved", {"version": 2}]
    approval = json.loads(json.dumps(first))["error"]["data"]["approval"]
    assert spent == {"result": {"approval": approval, "name": "github_token"}}
    assert json.loads(json.dumps(by_page))["result"]["name"] == "github_token" and told_nothing == {}
    assert _code(untold) == credentials.UNTOLD and _code(held) == api.HELD
    assert [json.loads(row[0])["arguments"] for row in kept] == [{"name": "github_token"}] * 5
    assert [row for row in named if row[1] == "admitted"] == [("github_token", "admitted")] * 5
    assert json.loads(json.dumps(typed))["result"]["name"] == "github_token"
    assert VALUE not in repr(kept) + repr(rows) + json.dumps([first, spent, by_page, untold])


REMOVED = "kept-" + "a" * 8


@pytest.mark.anyio
async def test_a_removable_secret_goes_after_a_passkey_and_any_other_name_is_refused_before_an_approval() -> None:
    """secret.remove, the service's API method, beside secret.replace: a name the key holder's REMOVABLE has not is
    secret.kept with no approval made; anthropic_api_key waits for its approval, then the key holder's own secret.remove
    takes it out at the repeat; again, unset, it says so; under a retire's hold it is controller.held. Each ask is
    audited for a secret's reason, and each spend writes one row saying the road, a computer's or the page's, never the
    value."""
    asking = api.Caller(frozenset({credentials.REMOVE}), 1000, Role.BRIDGE, "laptop1")
    paged = api.Caller(frozenset({credentials.REMOVE}), None, Role.SERVICE, "laptop1")

    def device(connection: sqlite3.Connection) -> None:
        connection.execute(
            "INSERT INTO devices (name, kind, public_key, fingerprint, added_at) VALUES (?, ?, ?, ?, 0)",
            ("laptop1", "computer", "ssh-ed25519 l", "SHA256:l"),
        )

    with tempfile.TemporaryDirectory(prefix="b8-", dir="/tmp") as folder:
        root = Path(folder)
        keys = key_holder.Holder({os.getuid(): Role.SERVICE}, root / "keys")
        keys.store = KeyStore.create(root / "keys", {})
        keys.store.put("anthropic_api_key", Secret(REMOVED))
        async with await store.Store.open(root / "store.sqlite") as opened:
            await opened.write(device)
            trail = await audit.Trail.open(opened, str(root / "journal"), lambda: NOW, lambda fault: None)
            listing = approvals.Approvals(opened, trail.job, _machines, "https://ctl.example", lambda: NOW)
            told = holder.Holder(opened, root / "k", wait=2)
            served = api.Api("3.1.0", (credentials.removal(listing, told.remove),))

            async def asked(name: str, request: str, caller: api.Caller = asking) -> dict[str, object]:
                given = {credentials.NAME: name, "request_id": request}
                return await served.dispatch(api.Request(credentials.REMOVE, given), caller)

            async def approved(name: str, request: str, caller: api.Caller = asking) -> dict[str, object]:
                reply = await asked(name, request, caller)
                query = "UPDATE approvals SET state = 'approved' WHERE id = ?"
                approval = reply["error"]["data"]["approval"]  # type: ignore[index]
                await opened.write(lambda connection: connection.execute(query, (approval,)))
                return await asked(name, request, caller)

            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.bind(str(root / "k"))
                sock.listen()
                server = await keys.serve(sock)
                try:
                    kept = [await asked(name, "1" * 32) for name in ("github_token", "vm_password")]
                    unlisted = await asked("fleet_ssh_key", "1" * 32)
                    approvals_made = await opened.read(lambda c: c.execute("SELECT id FROM approvals").fetchall())
                    first = await asked("anthropic_api_key", "2" * 32)
                    removed = await approved("anthropic_api_key", "2" * 32)
                    left = set(keys.store.kept)
                    unset = await approved("anthropic_api_key", "3" * 32, paged)
                    hold = "INSERT INTO settings (name, value, changed_at) VALUES (?, 'laptop1', 0)"
                    await opened.write(lambda connection: connection.execute(hold, (jobs.HOLD,)))
                    held = await approved("anthropic_api_key", "4" * 32)
                finally:
                    server.close()
                    server.abort_clients()
                    await server.wait_closed()
            query = "SELECT subject, outcome, detail FROM audit WHERE operation = ? AND outcome != ? ORDER BY seq"
            rows = await opened.read(lambda c: c.execute(query, (credentials.REMOVE, approvals.REQUIRED)).fetchall())
            why = "SELECT DISTINCT detail FROM audit WHERE operation = ? AND outcome = ?"
            asks = await opened.read(lambda c: c.execute(why, (credentials.REMOVE, approvals.REQUIRED)).fetchall())
            every = await opened.read(lambda c: c.execute("SELECT * FROM audit").fetchall())
            await trail.aclose()
    assert [_code(one) for one in kept] == [credentials.KEPT] * 2 and approvals_made == []
    assert _code(unlisted) == f"{credentials.REMOVE}.{credentials.NAME}:value" and _code(first) == approvals.REQUIRED
    assert removed["result"]["name"] == "anthropic_api_key" and "anthropic_api_key" not in left  # type: ignore[index]
    assert [_code(unset), _code(held)] == [credentials.UNSET, api.HELD]
    assert asks == [(str(approvals.Reason.SECRET),)], asks
    roads = [row for row in rows if row[2] is not None]
    assert roads == [
        ("anthropic_api_key", "admitted", credentials.COMPUTER),
        ("anthropic_api_key", credentials.UNSET, credentials.PAGE),
        ("anthropic_api_key", api.HELD, credentials.COMPUTER),
    ]
    assert REMOVED not in repr(every) + json.dumps([first, removed, unset, held])


def _typed(value: str | None, connection: sqlite3.Connection) -> None:
    connection.execute("DELETE FROM settings WHERE name = ?", (approvals.CLI,))
    if value is not None:
        query = "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, 0)"
        connection.execute(query, (approvals.CLI, json.dumps(value)))


# ---------------------------------------------------------------- the client ----


class _Session:
    """A session stood in: each method's answers in turn (an exception raised), each call recorded."""

    def __init__(self, **answers: list[object]) -> None:
        self.answers = {method.replace("_", "."): list(each) for method, each in answers.items()}
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.closed = self.ended = False

    def call(self, method: str, params: Mapping[str, object]) -> object:
        self.calls.append((method, dict(params)))
        answer = self.answers[method].pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def close(self) -> None:
        self.closed = True

    def end(self) -> None:
        self.ended = True


def _controller(tmp_path: Path) -> state.Controller:
    return state.Controller(CONTROLLER, "ctl.example", "laptop1", tmp_path)


def _asked(tmp_path: Path, verb: str, values: dict[str, object], session: _Session) -> tuple[int, str, str]:
    """verb asked through remote.asked, as cli/dispatch.py hands it, each connect given session."""
    out, err = io.StringIO(), io.StringIO()
    controller, row = _controller(tmp_path), VERBS[verb]
    got = remote.asked(controller, tmp_path, row, RUN, values, connect=lambda *_: session, out=out, err=err)
    return got, out.getvalue(), err.getvalue()


KEPT = {"secrets": ["github_token", "token@lab", "fleet_ssh_key"], "hosts": ["lab", "nuc", "Not A Host"]}


def test_a_client_lists_each_secret_set_or_not_and_a_host_s_token_for_each_host(tmp_path: Path) -> None:
    session = _Session(vault=[KEPT, KEPT, KEPT])
    got, listed, err = _asked(tmp_path, "vault", {"list": True}, session)
    assert (got, err) == (EXITS["done"], "")
    lines = [line.split() for line in listed.splitlines()]
    assert ["github_token", "set"] in lines and ["vm_password", "not", "set"] in lines
    assert ["token", "set", "for", "the", "host", "lab"] in lines
    assert ["token", "not", "set", "for", "the", "host", "nuc"] in lines
    assert "fleet_ssh_key" not in listed and "Not A Host" not in listed and "editor" not in listed
    got, bare, _ = _asked(tmp_path, "vault", {}, session)
    assert got == EXITS["done"] and bare.startswith(listed) and "No editor opens here" in bare
    assert "aw vault <name> puts one" in " ".join(bare.split())
    got, one, _ = _asked(tmp_path, "vault", {"list": True, "host": "nuc"}, session)
    assert (got, one.split()) == (EXITS["done"], ["token", "not", "set", "for", "the", "host", "nuc"])
    assert [method for method, _ in session.calls] == ["vault"] * 3 and all(not p for _, p in session.calls)
    kept_unread = {"secrets": ["github_token", "token@lab"], "hosts": None}
    unread = _Session(vault=[kept_unread, {"secrets": [], "hosts": None}])
    kept, none = (_asked(tmp_path, "vault", {"list": True}, unread)[1].splitlines() for _ in range(2))
    kept, none = [" ".join(line.split()) for line in kept], [" ".join(line.split()) for line in none]
    assert "token set for the host lab" in kept and f"token not known for any other host: {lists.NO_FLEET}" in kept
    assert f"token not known: {lists.NO_FLEET}" in none and not any("no host yet" in line for line in kept + none)


def test_a_client_says_a_locked_store_an_unknown_host_and_an_answer_it_does_not_read(tmp_path: Path) -> None:
    sealed = transport.Answered(lists.SEALED, "sealed", {})
    for values, answer, status, said in (
        ({"list": True}, sealed, EXITS["refused"], "is locked"),
        ({"list": True, "host": "ghost"}, KEPT, EXITS["refused"], "keeps no host ghost: aw host lists them"),
        ({"list": True}, {"secrets": "github_token"}, EXITS["failed"], "in a form this aw does not read"),
        ({"list": True}, {"secrets": [], "hosts": "lab"}, EXITS["failed"], "in a form this aw does not read"),
        ({"list": True, "host": "lab"}, {"secrets": [], "hosts": None}, EXITS["refused"], "no host, and the vault"),
    ):
        got, out, err = _asked(tmp_path, "vault", values, _Session(vault=[answer]))
        assert (got, out, err.count("\n")) == (status, "", 1) and said in " ".join(err.split()), err
    assert "aw control unlock" in _asked(tmp_path, "vault", {}, _Session(vault=[sealed]))[2]


class _Input(_Session):
    """The input channel's session stood in, the key holder's secret.put answered with its version."""

    def __init__(self, *answers: object) -> None:
        super().__init__(secret_put=list(answers) or [{"version": 1}])


def _spent() -> _Session:
    """The API's session stood in, secret.replace answered as an approval spent."""
    return _Session(secret_replace=[SPENT])


def _put(
    tmp_path: Path,
    values: dict[str, object],
    typed: object = VALUE,
    session: _Input | None = None,
    asking: _Session | None = None,
    sleep: Callable[[float], None] = lambda _: None,
) -> tuple[int, str, str, _Input, list[str], _Session]:
    """vault with values at the client, typed given at its hidden prompt (an exception raised), the input channel
    session and the API's: the exit, out, err, the input session, each prompt said and the API's session."""
    out, err, prompts = io.StringIO(), io.StringIO(), []
    session, asking = session or _Input(), asking or _spent()

    def read(prompt: str) -> str | None:
        prompts.append(prompt)
        if isinstance(typed, BaseException):
            raise typed
        return typed if isinstance(typed, str) or typed is None else None

    got = vault.asked(
        _controller(tmp_path),
        tmp_path,
        values,
        connect=lambda *_: asking,
        opened=lambda *_: session,
        read=read,
        sleep=sleep,
        out=out,
        err=err,
    )
    return got, out.getvalue(), err.getvalue(), session, prompts, asking


def test_a_client_puts_one_secret_typed_hidden_through_the_key_holder_and_never_says_it(tmp_path: Path) -> None:
    got, out, err, session, prompts, asking = _put(tmp_path, {"name": "github_token"})
    assert (got, err) == (EXITS["done"], "")
    assert out == f"Put github_token in the vault of the controller {CONTROLLER}.\n"
    assert session.calls == [(vault.PUT, {"name": "github_token", "value": VALUE})] and session.closed
    assert prompts == ["github_token, typed hidden, then Enter: "] and VALUE not in out + err
    [(method, params)] = asking.calls
    assert (method, sorted(params), params["name"]) == (credentials.REPLACE, ["name", "request_id"], "github_token")
    assert re.fullmatch(r"[0-9a-f]{32}", str(params["request_id"])) and asking.closed
    held = tmp_path / "token"
    held.write_text(VALUE + "\n")
    held.chmod(0o600)
    got, out, err, session, prompts, _ = _put(tmp_path, {"name": "github_token", "file": str(held)})
    assert (got, prompts, VALUE in out + err) == (EXITS["done"], [], False)
    assert session.calls == [(vault.PUT, {"name": "github_token", "value": VALUE})]


def test_a_client_waits_for_the_entry_s_approval_before_it_sends_the_value_and_sends_none_where_none_is_spent(
    tmp_path: Path,
) -> None:
    """Card L21j: vault <name> asks secret.replace for the entry alone, says it waits for a person, reads the approval
    until it is approved, then asks again with the same request_id and puts; stopped while it waits, refused (the key
    holder not told) or expired, the value is never sent and never said."""
    approval = "b" * 32
    required = transport.Answered(control.REQUIRED, "waits for an approval", {"approval": approval})
    asking = _Session(secret_replace=[required, SPENT], approval_read=[{"state": "pending"}, {"state": "approved"}])
    got, out, err, session, _, _ = _put(tmp_path, {"name": "github_token"}, asking=asking)
    assert got == EXITS["done"] and f"Approval {approval} waits for a person" in err, err
    assert [method for method, _ in asking.calls] == [credentials.REPLACE, *[control.READ] * 2, credentials.REPLACE]
    assert asking.calls[0] == asking.calls[-1] and len(session.calls) == 1
    untold = transport.Answered(credentials.UNTOLD, credentials.REFUSALS[credentials.UNTOLD].message, {})
    gone = transport.Answered(control.UNKNOWN_APPROVAL, "no such approval", {})

    def stopped(_: float) -> None:
        raise KeyboardInterrupt

    for asked, sleep, status, said in (
        (_Session(secret_replace=[required]), stopped, EXITS["cancelled"], "expires unsigned"),
        (_Session(secret_replace=[untold]), lambda _: None, EXITS["refused"], "was not told of it"),
        (_Session(secret_replace=[required], approval_read=[gone]), lambda _: None, EXITS["refused"], "expired"),
    ):
        got, out, err, session, _, _ = _put(tmp_path, {"name": "github_token"}, asking=asked, sleep=sleep)
        assert (got, out, session.calls) == (status, "", []) and said in " ".join(err.split()), err
        assert VALUE not in err + repr(asked.calls)


def test_a_client_removes_a_secret_the_key_holder_lets_go_once_a_person_approves_sending_its_name_alone(
    tmp_path: Path,
) -> None:
    """vault --remove anthropic_api_key asks secret.remove with the name alone, says it waits for a person, reads the
    approval until approved, then asks again with the same request_id; no value is read or sent. Where the reply to
    that repeat is lost and the next is a request spent, it says what was done is not known, never that it removed."""
    approval = "c" * 32
    required = transport.Answered(control.REQUIRED, "waits for an approval", {"approval": approval})
    done = {"approval": approval, "name": "anthropic_api_key", "removed": True}
    asking = _Session(secret_remove=[required, done], approval_read=[{"state": "approved"}])
    got, out, err, session, prompts, _ = _put(tmp_path, {"name": "anthropic_api_key", "remove": True}, asking=asking)
    assert got == EXITS["done"] and f"Approval {approval} waits for a person" in err, err
    assert out == f"Removed anthropic_api_key from the vault of the controller {CONTROLLER}.\n"
    assert [method for method, _ in asking.calls] == [credentials.REMOVE, control.READ, credentials.REMOVE]
    assert asking.calls[0] == asking.calls[-1] and sorted(asking.calls[0][1]) == ["name", "request_id"]
    assert (session.calls, prompts) == ([], [])
    reused = transport.Answered(control.REUSED, "that request was spent", {})
    lost = _Session(secret_remove=[required, transport.Lost("Broken"), reused], approval_read=[{"state": "approved"}])
    got, out, err, _, _, _ = _put(tmp_path, {"name": "anthropic_api_key", "remove": True}, asking=lost)
    assert (got, out) == (EXITS["failed"], "") and "what it did is not known" in " ".join(err.split()), err
    assert [method for method, _ in lost.calls] == [credentials.REMOVE, control.READ, *[credentials.REMOVE] * 2]


SHAPED = "ghp_" + "q7" * 18
REFUSED = (
    ({"name": SHAPED}, VALUE, "has the shape of a secret's value"),
    ({"name": SHAPED, "remove": True}, VALUE, "has the shape of a secret's value"),
    ({"name": SHAPED, "rotate": True}, VALUE, "has the shape of a secret's value"),
    ({"name": "token", "host": "lab"}, VALUE, "renewed at a computer, with aw init --host lab"),
    ({"name": "github_token", "remove": True}, VALUE, "takes out only anthropic_api_key"),
    ({"name": "anthropic_api_key", "remove": True, "rotate": True}, VALUE, "sealed by its key holder's slots"),
    ({"name": "anthropic_api_key", "remove": True, "host": "lab"}, VALUE, "takes out only anthropic_api_key"),
    ({"rotate": True}, VALUE, "sealed by its key holder's slots"),
    ({"name": "no_such"}, VALUE, "no_such is no secret the vault keeps"),
    ({"name": "github_token", "host": "lab"}, VALUE, "one for the whole fleet"),
    ({"name": "github_token"}, None, "aw vault github_token --file <file>"),
    ({"name": "github_token"}, "", "nothing was typed"),
    ({"name": "vm_password"}, "a\tsecret word", "that value of vm_password is not one line"),
    ({"name": "github_token"}, KeyboardInterrupt(), "Stopped before aw vault github_token was asked"),
    ({"name": "github_token", "file": "/no/such/file"}, VALUE, "the file --file names cannot be read"),
)


def test_a_client_refuses_each_form_a_controller_does_not_take_saying_no_value_and_sending_nothing(
    tmp_path: Path,
) -> None:
    for values, typed, said in REFUSED:
        got, out, err, session, _, asking = _put(tmp_path, values, typed)
        assert got in (EXITS["refused"], EXITS["cancelled"]) and out == "" and err.count("\n") == 1, (values, err)
        assert said in " ".join(err.split()) and session.calls == asking.calls == [], (values, err)
        assert "q7q7" not in err and "secret word" not in err and VALUE not in err


def test_a_key_holder_s_refusal_a_lost_session_and_a_stop_after_the_send_each_say_one_line(tmp_path: Path) -> None:
    for answer, status, said in (
        (transport.Answered("store.none", "the key holder holds no store yet", {}), EXITS["refused"], "no store yet"),
        (transport.Lost("Broken pipe"), EXITS["failed"], "whether it was put is not known here"),
        (KeyboardInterrupt(), EXITS["cancelled"], "may have put it. aw vault --list says whether it is set"),
    ):
        got, out, err, session, _, _ = _put(tmp_path, {"name": "github_token"}, session=_Input(answer))
        assert (got, out, err.count("\n")) == (status, "", 1) and said in " ".join(err.split()), err
        sure = "never which value it keeps, so put it again to be sure" in " ".join(err.split())
        assert sure is (status != EXITS["refused"]), err
        assert VALUE not in err and len(session.calls) == 1
    out, err = io.StringIO(), io.StringIO()

    def lost(*_: object) -> _Input:
        raise transport.Lost("no route")

    named, spent = {"name": "github_token"}, _spent()
    got = vault.asked(
        _controller(tmp_path), tmp_path, named, connect=lambda *_: spent, opened=lost, read=lambda _: VALUE, err=err
    )
    assert got == EXITS["refused"] and "cannot be reached" in err.getvalue() and VALUE not in err.getvalue()


def test_host_at_a_client_lists_the_controller_s_hosts_and_refuses_every_other_form_unasked(tmp_path: Path) -> None:
    session = _Session(host=[{"hosts": ["lab", "nuc", "Bad!"]}, {"hosts": []}])
    got, out, err = _asked(tmp_path, "host", {}, session)
    assert (got, err) == (EXITS["done"], "") and out.splitlines()[:4] == ["HOST", "lab", "nuc", ""]
    assert "--host <name> on a command reaches one" in " ".join(out.split()) and "Bad!" not in out
    assert _asked(tmp_path, "host", {}, session)[1] == f"No host yet on the controller {CONTROLLER}.\n"
    for values, said in (
        ({"name": "lab"}, "keeps no current host"),
        ({"name": "lab", "remove": True}, "none is removed from a client"),
        ({"json": True}, "the hosts' document is a computer's"),
    ):
        got, out, err = _asked(tmp_path, "host", values, session)
        assert (got, out, err.count("\n")) == (EXITS["refused"], "", 1) and said in " ".join(err.split()), err
    assert [method for method, _ in session.calls] == ["host"] * 2
    for answer in ({"hosts": "lab"}, {"hosts": ["lab", 7]}, ["lab"]):
        got, out, err = _asked(tmp_path, "host", {}, _Session(host=[answer]))
        assert (got, out) == (EXITS["failed"], "") and "in a form this aw does not read" in " ".join(err.split()), err
    unread = transport.Answered(lists.UNREAD, "the controller has opened no fleet, so it reads no host", {})
    out, err = io.StringIO(), io.StringIO()
    refusing = _Session(host=[unread])
    got = hosts.asked(_controller(tmp_path), tmp_path, {}, connect=lambda *_: refusing, out=out, err=err)
    assert (got, out.getvalue()) == (EXITS["refused"], "") and "opened no fleet" in err.getvalue()


def test_a_client_is_kept_from_a_core_before_it_reads_a_secret_in_a_put_and_in_control_unlock(
    tmp_path: Path, engine_guard, monkeypatch: pytest.MonkeyPatch
) -> None:
    """vaultkey.undumpable, which the kit stands in for and records, is called before the value or the passphrase is
    read; where this process cannot be kept from a core, each is refused in vaultkey's words, nothing read or sent."""
    seen: list[list[str]] = []

    def read(*_: str) -> str:
        seen.append(list(engine_guard.undumpable))
        return VALUE if len(seen) == 1 else ""

    session, out, err = _Input(), io.StringIO(), io.StringIO()
    named, spent = {"name": "github_token"}, _spent()
    controller = _controller(tmp_path)
    got = vault.asked(
        controller, tmp_path, named, connect=lambda *_: spent, opened=lambda *_: session, read=read, out=out, err=err
    )
    unlock = {control.WORD: control.UNLOCK}
    unlocked = control.asked(_controller(tmp_path), tmp_path, unlock, opened=lambda *_: session, read=read, err=err)
    assert (got, unlocked, seen) == (EXITS["done"], EXITS["refused"], [["_put"], ["_put", "passphrase"]])
    failed = vaultkey.NO_CORE.format(why="a test's own")

    def no_core() -> None:
        raise vaultkey.Failed(failed)

    monkeypatch.setattr(vaultkey, "undumpable", no_core)
    for word, values in ((vault, named), (control, unlock)):
        err = io.StringIO()
        status = word.asked(_controller(tmp_path), tmp_path, values, opened=lambda *_: session, read=read, err=err)
        assert (status, err.getvalue()) == (EXITS["refused"], failed + "\n")
    assert len(seen) == 2 and len(session.calls) == len(spent.calls) == 1


# The client run at a pseudo-terminal of its own, vault <name> with no read given, its put stood in: what the put got
# written to argv[1], the value as its hash.
AT_A_TERMINAL = """\
import hashlib, sys
sys.path.insert(0, {lib!r})
from pathlib import Path
from claude_vm.control.client import state, vault
class Api:
    def call(self, method, params):
        return {{"approval": "a" * 32, "name": params["name"]}}
    def close(self):
        pass
    def end(self):
        pass
class Put:
    def call(self, method, params):
        value = hashlib.sha256(params["value"].encode()).hexdigest()
        Path(sys.argv[1]).write_text(f"{{method}} {{params['name']}} {{value}}")
        return {{"version": 1}}
    def close(self):
        pass
    def end(self):
        pass
controller = state.Controller({controller!r}, "ctl.example", "laptop1", Path(sys.argv[2]))
sys.exit(vault.asked(controller, Path(sys.argv[2]), {{"name": "github_token"}}, connect=lambda *_: Api(),
    opened=lambda *_: Put()))
"""


def test_a_put_at_a_client_reads_the_value_at_its_terminal_with_the_echo_off(home: Path, tmp_path: Path) -> None:
    """vault <name> with no read given reads at standard input's terminal (control._hidden): the value typed after its
    prompt is put, and the terminal shows no byte of it. An echoing read there fails here alone."""
    typed: list[bool] = []

    def act(_chunk: bytes, output: bytes, master: int, _process: object) -> None:
        if b"typed hidden, then Enter: " in output and not typed:
            typed.append(True)
            os.write(master, VALUE.encode() + b"\n")

    put = tmp_path / "put"
    code = AT_A_TERMINAL.format(lib=str(REPO / "lib"), controller=CONTROLLER)
    rc, output = harness._at_a_pseudo_terminal(
        [sys.executable, "-I", "-c", code, str(put), str(tmp_path)], home, environment(home), act=act, timeout=60
    )
    said = output.decode(errors="replace")
    assert (rc, typed) == (EXITS["done"], [True]), said
    assert VALUE not in said and f"Put github_token in the vault of the controller {CONTROLLER}." in said, said
    assert put.read_text() == f"{vault.PUT} github_token {hashlib.sha256(VALUE.encode()).hexdigest()}"
