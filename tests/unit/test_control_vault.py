"""aw vault and aw host at a controller's client (docs/architecture/engine/11-control.md §16.11, card L21h): the
controller's vault and host, control/service/lists.py, list the vault's closed list the key holder keeps, by name only,
and the fleet's hosts; the clients, control/client/vault.py and control/client/hosts.py, show them, and vault <name>
hands one secret to the key holder's secret.put on the bridge's input channel, never said back. Every other form is
refused with what it is at a controller, nothing asked.
"""

from __future__ import annotations

import asyncio
import io
import json
import tempfile
import types
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest

from claude_vm.control.client import hosts, remote, state, transport, vault
from claude_vm.control.names import Role
from claude_vm.control.service import api, holder, lists, store
from claude_vm.schema.words import EXITS, VERBS

CONTROLLER = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
RUN = types.SimpleNamespace(detach=False, detached_run=False, set=(), verbosity=0)
VALUE = "ghp_" + "Zq9" * 12
LAPTOP = api.Caller(frozenset({lists.VAULT, lists.HOST}), 1000, Role.BRIDGE, "laptop1")


# ---------------------------------------------------------------- the controller's lists ----


@pytest.mark.anyio
async def test_the_controller_lists_the_closed_list_s_names_it_keeps_and_its_hosts_never_a_value() -> None:
    """The service's vault over a Holder over a stand-in key holder: its status's names of the closed list alone, the
    key holder's own (the fleet key, a probe key, a minted token, an audit token) left out; sealed is vault.sealed, a
    key holder that does not answer vault.unreached; host the fleet's hosts, host.unread while none is read."""
    said: list[dict[str, object]] = [
        {
            "sealed": False,
            "secrets": {"github_token": 2, "token@lab": 1, "fleet_ssh_key": 1, "probe_key": 1, "github_login": 3},
        },
        {"sealed": True, "secrets": {"github_token": 2}},
    ]
    read: list[Sequence[str] | None] = [["nuc", "lab"], ["nuc", "lab"], None]

    async def answered(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while line := await reader.readline():
            asked = json.loads(line)
            result = said.pop(0) if asked["method"] == "status" else {}
            writer.write(json.dumps({"jsonrpc": "2.0", "id": asked["id"], "result": result}).encode() + b"\n")
            await writer.drain()
        writer.close()

    async def fleet_hosts() -> Sequence[str] | None:
        return read.pop(0)

    with tempfile.TemporaryDirectory(prefix="l21h-", dir="/tmp") as folder:
        async with await store.Store.open(Path(folder) / "store.sqlite") as opened:
            keys = holder.Holder(opened, Path(folder) / "k", wait=2)
            served = api.Api("3.1.0", lists.operations(keys.held, fleet_hosts))
            async with await asyncio.start_unix_server(answered, str(Path(folder) / "k")):
                replies = [await served.dispatch(api.Request(lists.VAULT, {}), LAPTOP) for _ in range(2)]
            replies.append(await served.dispatch(api.Request(lists.VAULT, {}), LAPTOP))
            replies += [await served.dispatch(api.Request(lists.HOST, {}), LAPTOP) for _ in range(2)]
            replies.append(await served.dispatch(api.Request(lists.VAULT, {"name": "github_token"}), LAPTOP))
    assert replies[0] == {"result": {"secrets": ["github_token", "token@lab"], "hosts": ["lab", "nuc"]}}
    assert [_code(reply) for reply in replies[1:3]] == [lists.SEALED, lists.UNREACHED]
    assert replies[3] == {"result": {"hosts": ["lab", "nuc"]}}
    assert [_code(reply) for reply in replies[4:]] == [lists.UNREAD, "vault:unknown"]


def _code(reply: Mapping[str, object]) -> object:
    error = reply.get("error")
    return error["data"]["code"] if isinstance(error, dict) else None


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


def test_a_client_says_a_locked_store_an_unknown_host_and_an_answer_it_does_not_read(tmp_path: Path) -> None:
    sealed = transport.Answered(lists.SEALED, "sealed", {})
    for values, answer, status, said in (
        ({"list": True}, sealed, EXITS["refused"], "is locked"),
        ({"list": True, "host": "ghost"}, KEPT, EXITS["refused"], "keeps no host ghost: aw host lists them"),
        ({"list": True}, {"secrets": "github_token"}, EXITS["failed"], "in a form this aw does not read"),
    ):
        got, out, err = _asked(tmp_path, "vault", values, _Session(vault=[answer]))
        assert (got, out, err.count("\n")) == (status, "", 1) and said in " ".join(err.split()), err
    assert "aw control unlock" in _asked(tmp_path, "vault", {}, _Session(vault=[sealed]))[2]


class _Input(_Session):
    """The input channel's session stood in, the key holder's secret.put answered with its version."""

    def __init__(self, *answers: object) -> None:
        super().__init__(secret_put=list(answers) or [{"version": 1}])


def _put(
    tmp_path: Path, values: dict[str, object], typed: object = VALUE, session: _Input | None = None
) -> tuple[int, str, str, _Input, list[str]]:
    """vault with values at the client, typed given at its hidden prompt (an exception raised), the input channel
    session: the exit, out, err, the session and each prompt said."""
    out, err, prompts = io.StringIO(), io.StringIO(), []
    session = session or _Input()

    def read(prompt: str) -> str | None:
        prompts.append(prompt)
        if isinstance(typed, BaseException):
            raise typed
        return typed if isinstance(typed, str) or typed is None else None

    got = vault.asked(_controller(tmp_path), tmp_path, values, opened=lambda *_: session, read=read, out=out, err=err)
    return got, out.getvalue(), err.getvalue(), session, prompts


def test_a_client_puts_one_secret_typed_hidden_through_the_key_holder_and_never_says_it(tmp_path: Path) -> None:
    got, out, err, session, prompts = _put(tmp_path, {"name": "github_token"})
    assert (got, err) == (EXITS["done"], "")
    assert out == f"Put github_token in the vault of the controller {CONTROLLER}.\n"
    assert session.calls == [(vault.PUT, {"name": "github_token", "value": VALUE})] and session.closed
    assert prompts == ["github_token, typed hidden, then Enter: "] and VALUE not in out + err
    held = tmp_path / "token"
    held.write_text(VALUE + "\n")
    held.chmod(0o600)
    got, out, err, session, prompts = _put(tmp_path, {"name": "github_token", "file": str(held)})
    assert (got, prompts, VALUE in out + err) == (EXITS["done"], [], False)
    assert session.calls == [(vault.PUT, {"name": "github_token", "value": VALUE})]


SHAPED = "ghp_" + "q7" * 18
REFUSED = (
    ({"name": SHAPED}, VALUE, "has the shape of a secret's value"),
    ({"name": "token", "host": "lab"}, VALUE, "renewed at a computer, with aw init --host lab"),
    ({"name": "github_token", "remove": True}, VALUE, "takes none out"),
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
        got, out, err, session, _ = _put(tmp_path, values, typed)
        assert got in (EXITS["refused"], EXITS["cancelled"]) and out == "" and err.count("\n") == 1, (values, err)
        assert said in " ".join(err.split()) and session.calls == [], (values, err)
        assert "q7q7" not in err and "secret word" not in err and VALUE not in err


def test_a_key_holder_s_refusal_a_lost_session_and_a_stop_after_the_send_each_say_one_line(tmp_path: Path) -> None:
    for answer, status, said in (
        (transport.Answered("store.none", "the key holder holds no store yet", {}), EXITS["refused"], "no store yet"),
        (transport.Lost("Broken pipe"), EXITS["failed"], "whether it was put is not known here"),
        (KeyboardInterrupt(), EXITS["cancelled"], "may have put it, and aw vault --list says"),
    ):
        got, out, err, session, _ = _put(tmp_path, {"name": "github_token"}, session=_Input(answer))
        assert (got, out, err.count("\n")) == (status, "", 1) and said in " ".join(err.split()), err
        assert VALUE not in err and len(session.calls) == 1
    out, err = io.StringIO(), io.StringIO()

    def lost(*_: object) -> _Input:
        raise transport.Lost("no route")

    named = {"name": "github_token"}
    got = vault.asked(_controller(tmp_path), tmp_path, named, opened=lost, read=lambda _: VALUE, out=out, err=err)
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
    unread = transport.Answered(lists.UNREAD, "the controller has opened no fleet, so it reads no host", {})
    out, err = io.StringIO(), io.StringIO()
    refusing = _Session(host=[unread])
    got = hosts.asked(_controller(tmp_path), tmp_path, {}, connect=lambda *_: refusing, out=out, err=err)
    assert (got, out.getvalue()) == (EXITS["refused"], "") and "opened no fleet" in err.getvalue()
