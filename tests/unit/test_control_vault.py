"""aw vault and aw host at a controller's client (docs/architecture/engine/11-control.md §16.11, card L21h): the
controller's vault and host, control/service/lists.py, list the vault's closed list the key holder keeps, by name only,
and the fleet's hosts; the clients, control/client/vault.py and control/client/hosts.py, show them, and vault <name>
hands one secret to the key holder's secret.put on the bridge's input channel, never said back. Every other form is
refused with what it is at a controller, nothing asked.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import sys
import tempfile
import types
from collections.abc import Mapping, Sequence
from pathlib import Path

import harness
import pytest
from aw_kit import environment
from harness import REPO

from claude_vm.control.client import control, hosts, remote, state, transport, vault
from claude_vm.control.names import Role
from claude_vm.control.service import api, holder, lists, store
from claude_vm.fleet import vaultkey
from claude_vm.schema.words import EXITS, VERBS

CONTROLLER = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
RUN = types.SimpleNamespace(detach=False, detached_run=False, set=(), verbosity=0)
VALUE = "ghp_" + "Zq9" * 12
LAPTOP = api.Caller(frozenset({lists.VAULT, lists.HOST}), 1000, Role.BRIDGE, "laptop1")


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
    ({"name": SHAPED, "remove": True}, VALUE, "has the shape of a secret's value"),
    ({"name": SHAPED, "rotate": True}, VALUE, "has the shape of a secret's value"),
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
        (KeyboardInterrupt(), EXITS["cancelled"], "may have put it. aw vault --list says whether it is set"),
    ):
        got, out, err, session, _ = _put(tmp_path, {"name": "github_token"}, session=_Input(answer))
        assert (got, out, err.count("\n")) == (status, "", 1) and said in " ".join(err.split()), err
        sure = "never which value it keeps, so put it again to be sure" in " ".join(err.split())
        assert sure is (status != EXITS["refused"]), err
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
    named = {"name": "github_token"}
    got = vault.asked(_controller(tmp_path), tmp_path, named, opened=lambda *_: session, read=read, out=out, err=err)
    unlock = {control.WORD: control.UNLOCK}
    unlocked = control.asked(_controller(tmp_path), tmp_path, unlock, opened=lambda *_: session, read=read, err=err)
    assert (got, unlocked, seen) == (EXITS["done"], EXITS["refused"], [["_put"], ["_put", "_unlock"]])
    failed = vaultkey.NO_CORE.format(why="a test's own")

    def no_core() -> None:
        raise vaultkey.Failed(failed)

    monkeypatch.setattr(vaultkey, "undumpable", no_core)
    for word, values in ((vault, named), (control, unlock)):
        err = io.StringIO()
        status = word.asked(_controller(tmp_path), tmp_path, values, opened=lambda *_: session, read=read, err=err)
        assert (status, err.getvalue()) == (EXITS["refused"], failed + "\n")
    assert len(seen) == 2 and len(session.calls) == 1


# The client run at a pseudo-terminal of its own, vault <name> with no read given, its put stood in: what the put got
# written to argv[1], the value as its hash.
AT_A_TERMINAL = """\
import hashlib, sys
sys.path.insert(0, {lib!r})
from pathlib import Path
from claude_vm.control.client import state, vault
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
sys.exit(vault.asked(controller, Path(sys.argv[2]), {{"name": "github_token"}}, opened=lambda *_: Put()))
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
