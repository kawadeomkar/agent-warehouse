"""control's later words at a controller's client, lib/claude_vm/control/client/control.py
(docs/architecture/engine/11-control.md §16.11).

unlock reads the passphrase hidden and hands it to the key holder on the bridge's input channel, never in an argument,
a line said or a file; --update, --reboot and --add-device are asked with a request_id, asked again while their
approval waits, and an agent's or an editor's key is made and enrolled here. A stand-in ssh first on PATH speaks for
the bridge where a test runs ssh; elsewhere a session is stood in, in this process.
"""

from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import os
import shutil
import stat
import sys
import tempfile
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest
from aw_kit import Guard
from cryptography.hazmat.primitives import serialization

from claude_vm.control.client import control, remote, state, transport
from claude_vm.control.keys import service as keys_service
from claude_vm.control.keys import store as keys_store
from claude_vm.control.service import approvals
from claude_vm.control.service import controller as acts
from claude_vm.schema.words import EXITS, VERBS

CONTROLLER = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
ADDRESS = "ctl.example"
PASSPHRASE = "correct horse battery staple 7"
APPROVAL = "a" * 32
DEVICE = "agent0a1b2c3d"
LINK = "https://ctl.example/enrol#" + "T" * 22
REQUIRED = transport.Answered(approvals.REQUIRED, "the request waits for a person's approval", {"approval": APPROVAL})


def _keyed(folder: Path) -> state.Controller:
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name, text in ((state.KEY, b"the device's key\n"), (state.KNOWN_HOSTS, b"ctl.example ssh-ed25519 AAAA\n")):
        (folder / name).write_bytes(text)
        (folder / name).chmod(0o600)
    return state.Controller(CONTROLLER, ADDRESS, "laptop1", folder)


class Fake:
    """A session stood in: each call recorded and answered by the next of its method's answers, an exception
    raised."""

    def __init__(self, answers: Mapping[str, list[object]], release: str = "3.1.0") -> None:
        self.hello = transport.Hello(release, 1, frozenset())
        self.answers = {method: list(said) for method, said in answers.items()}
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.closed = False

    def call(self, method: str, params: Mapping[str, object]) -> object:
        self.calls.append((method, dict(params)))
        answer = self.answers[method].pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def close(self) -> None:
        self.closed = True

    def end(self) -> None:
        self.closed = True


def _ask(controller: state.Controller, values: Mapping[str, object], fake: Fake) -> tuple[int, str, str, int]:
    out, err = io.StringIO(), io.StringIO()
    opened: list[Fake] = []

    def connect(at: state.Controller, control_dir: Path) -> transport.Session:
        opened.append(fake)
        return fake  # type: ignore[return-value]

    status = control.asked(
        controller,
        Path("/nowhere"),
        values,
        connect=connect,
        opened=connect,
        read=lambda: PASSPHRASE,
        sleep=lambda seconds: None,
        out=out,
        err=err,
    )
    return status, out.getvalue(), err.getvalue(), len(opened)


def test_the_words_literals_are_the_key_holder_s_and_the_service_s() -> None:
    assert control.UNLOCK == keys_service.UNLOCK and control.SLOT == keys_store.PASSPHRASE
    assert control.METHODS == {"update": acts.UPDATE, "reboot": acts.REBOOT, "add_device": acts.ADD}
    assert (control.ENROL, control.UNWRITTEN, control.REQUIRED) == (acts.ENROL, acts.UNWRITTEN, approvals.REQUIRED)
    assert control.KEYED < set(acts.KINDS) and set(control.WHERE) == set(acts.KINDS) - control.KEYED


def test_one_word_at_a_time_and_a_word_not_built_is_refused_with_nothing_asked(tmp_path: Path) -> None:
    controller = _keyed(tmp_path / "controller")
    both = _ask(controller, {"reboot": True, "update": "3.2.0"}, Fake({}))
    none = _ask(controller, {"reboot": False}, Fake({}))
    sync = _ask(controller, {"word": "sync"}, Fake({}))
    assert both[0] == none[0] == sync[0] == EXITS["refused"] and both[3] == none[3] == sync[3] == 0
    assert "one of unlock" in both[2] and "not built yet" in sync[2]


def test_unlock_is_refused_before_anything_is_asked_where_no_passphrase_is_typed_and_says_each_refusal(
    tmp_path: Path,
) -> None:
    controller = _keyed(tmp_path / "controller")
    said: list[str] = []
    for read, answer in (
        (lambda: None, None),
        (lambda: "", None),
        (lambda: PASSPHRASE, transport.Answered("unlock.wait", "that slot opens again after a wait", {"seconds": "4"})),
        (lambda: PASSPHRASE, transport.Answered("store.none", "no store", {})),
    ):
        out, err = io.StringIO(), io.StringIO()
        fake = Fake({control.UNLOCK: [answer]})
        status = control.asked(
            controller,
            tmp_path,
            {"word": "unlock"},
            opened=lambda at, where, held=fake: held,
            read=read,
            out=out,
            err=err,
        )
        assert status == EXITS["refused"]
        said.append(err.getvalue())
        assert PASSPHRASE not in out.getvalue() + err.getvalue()
    assert said[0] == control.NO_TERMINAL + "\n" and said[1] == control.EMPTY + "\n"
    assert "in 4 seconds" in said[2] and "no store" in said[3]


def test_the_passphrase_is_read_at_the_terminal_hidden_and_never_without_one(monkeypatch: pytest.MonkeyPatch) -> None:
    from claude_vm.fleet import vault_verb
    from claude_vm.runs import ask

    typed: list[tuple[int, str]] = []
    monkeypatch.setattr(vault_verb, "_typed", lambda fd, prompt: typed.append((fd, prompt)) or PASSPHRASE)
    monkeypatch.setattr(ask, "terminal", lambda: None)
    assert control._hidden() is None and typed == []
    monkeypatch.setattr(ask, "terminal", lambda: 7)
    assert control._hidden() == PASSPHRASE and typed == [(7, control.PROMPT)]


STAND_IN = """
import hashlib, json, os, sys
here = os.path.dirname(os.path.realpath(__file__))
argv = sys.argv[1:]
with open(os.path.join(here, "calls"), "a") as log:
    log.write(json.dumps(argv) + "\\n")
path = [word.split("=", 1)[1].strip('"') for word in argv if word.startswith("ControlPath=")][0]
if "-O" in argv:
    if os.path.exists(path):
        sys.exit(0)
    sys.stderr.write("Control socket connect(%%s): No such file or directory\\n" %% path)
    sys.exit(255)
if "-N" in argv:
    open(path, "w").write("live")
    sys.exit(0)
def kept(name, default=""):
    try:
        return open(os.path.join(here, name)).read()
    except OSError:
        return default
def say(message):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", **message}) + "\\n")
    sys.stdout.flush()
def refuse(ident, code, **facts):
    say({"id": ident, "error": {"code": -32001, "message": code, "data": {"code": code, **facts}}})
for line in sys.stdin:
    asked = json.loads(line)
    ident, method, params = asked["id"], asked["method"], asked["params"]
    if argv[-1] == "input":
        got = hashlib.sha256(params["secret"].encode()).hexdigest()
        open(os.path.join(here, "got"), "w").write(json.dumps([method, params["slot"], got]))
        if got == kept("right"):
            say({"id": ident, "result": {"sealed": False}})
        else:
            refuse(ident, "unlock.refused")
    elif method == "hello":
        say({"id": ident, "result": {"release": kept("release", "3.1.0"), "schema": 1, "extensions": []}})
    elif method == "controller.update":
        asks = int(kept("asks", "0")) + 1
        open(os.path.join(here, "asks"), "w").write(str(asks))
        if asks <= 2:
            refuse(ident, "approval.required", approval="%(approval)s")
        elif asks == 3:
            if kept("mode") == "took":
                open(os.path.join(here, "release"), "w").write(params["version"])
            sys.stderr.write("Connection closed by remote host\\n")
            sys.exit(255)
        else:
            refuse(ident, "request.reused")
    else:
        refuse(ident, "method.unknown")
"""


@pytest.fixture
def stand_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, engine_guard: Guard | None
) -> Iterator[tuple[Path, Path]]:
    """A stand-in ssh first on PATH, and a control directory short enough for a socket's path."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    program = bin_ / transport.SSH
    program.write_text(f"#!{sys.executable} -I\n" + STAND_IN % {"approval": APPROVAL})
    program.chmod(0o755)
    if engine_guard is None:
        monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ.get('PATH', '')}")
    else:
        engine_guard.first_on_path(bin_)
    control_dir = Path(tempfile.mkdtemp(prefix="cp", dir="/tmp"))
    try:
        yield bin_, control_dir
    finally:
        shutil.rmtree(control_dir)


def _everything(*folders: Path) -> bytes:
    return b"".join(path.read_bytes() for folder in folders for path in folder.rglob("*") if path.is_file())


@pytest.mark.parametrize("right", [True, False])
def test_through_ssh_the_passphrase_goes_on_the_input_channel_alone_and_in_no_argument_line_or_file(
    tmp_path: Path, stand_in: tuple[Path, Path], right: bool
) -> None:
    bin_, control_dir = stand_in
    (bin_ / "right").write_text(hashlib.sha256((PASSPHRASE if right else "another").encode()).hexdigest())
    controller = _keyed(tmp_path / "state" / "controller")
    out, err = io.StringIO(), io.StringIO()
    status = control.asked(controller, control_dir, {"word": "unlock"}, read=lambda: PASSPHRASE, out=out, err=err)
    calls = [json.loads(line) for line in (bin_ / "calls").read_text().splitlines()]
    assert status == (EXITS["done"] if right else EXITS["refused"])
    assert json.loads((bin_ / "got").read_text()) == [
        "unlock",
        "passphrase",
        hashlib.sha256(PASSPHRASE.encode()).hexdigest(),
    ]
    assert [call[-1] for call in calls if "-O" not in call and "-N" not in call] == ["input"]
    assert PASSPHRASE.encode() not in (out.getvalue() + err.getvalue()).encode() + _everything(tmp_path, control_dir)
    said = control.UNLOCKED if right else control.WRONG
    assert (out.getvalue() if right else err.getvalue()) == said.format(controller=CONTROLLER) + "\n"


@pytest.mark.parametrize("mode", ["took", "stale"])
def test_through_ssh_an_update_waits_for_its_approval_and_is_checked_by_the_release_the_controller_runs_after(
    tmp_path: Path, stand_in: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    bin_, control_dir = stand_in
    (bin_ / "mode").write_text(mode)
    monkeypatch.setattr(control, "POLL", 0.01)
    controller = _keyed(tmp_path / "state" / "controller")
    out, err = io.StringIO(), io.StringIO()
    status = control.asked(controller, control_dir, {"update": "3.2.0"}, out=out, err=err)
    calls = [json.loads(line) for line in (bin_ / "calls").read_text().splitlines()]
    sessions = [call for call in calls if "-O" not in call and "-N" not in call]
    assert (bin_ / "asks").read_text() == "4" and len(sessions) == 2
    assert err.getvalue().count(control.WAITS.format(approval=APPROVAL, controller=CONTROLLER)) == 1
    if mode == "took":
        assert status == EXITS["done"]
        assert out.getvalue() == control.UPDATED.format(controller=CONTROLLER, release="3.2.0") + "\n"
    else:
        assert status == EXITS["failed"] and "runs release 3.1.0, not 3.2.0" in err.getvalue()


def test_a_reboot_is_asked_again_until_approved_and_a_ctrl_c_while_it_waits_leaves_the_approval_to_expire(
    tmp_path: Path,
) -> None:
    controller = _keyed(tmp_path / "controller")
    said = {"approval": APPROVAL, "said": "The controller reboots."}
    rebooted = Fake({acts.REBOOT: [REQUIRED, REQUIRED, said]})
    done = _ask(controller, {"reboot": True}, rebooted)
    stopped = _ask(controller, {"reboot": True}, Fake({acts.REBOOT: [REQUIRED, KeyboardInterrupt()]}))
    lost = Fake({acts.REBOOT: [REQUIRED, transport.Lost("closed"), transport.Answered("request.reused", "x", {})]})
    unknown = _ask(controller, {"reboot": True}, lost)
    ids = {params[control.REQUEST_ID] for _, params in rebooted.calls}
    assert done[:3] == (EXITS["done"], f"The controller {CONTROLLER}: The controller reboots.\n", done[2])
    assert done[2].count(APPROVAL) == 1 and len(ids) == 1 and len(rebooted.calls) == 3
    assert stopped[0] == EXITS["cancelled"] and control.LEFT.format(approval=APPROVAL) in stopped[2]
    assert unknown[0] == EXITS["failed"] and "what it did is not known here" in unknown[2]


def _added(kind: str, enrolled: object = None) -> Fake:
    minted = {
        "device": DEVICE if kind != "passkey" else "laptop1",
        "kind": kind,
        "link": LINK,
        "token": "T" * 22,
        "code": "ACD EFG",
    }
    if kind == "editor":
        minted["device"] = "editor0a1b2c3d"
    return Fake({acts.ADD: [REQUIRED, minted], acts.ENROL: [enrolled or {"device": minted["device"]}]})


def _public(path: Path) -> str:
    key = serialization.load_ssh_private_key(path.read_bytes(), None)
    return key.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()


def test_an_agent_s_key_and_state_folder_are_made_here_and_its_public_key_enrolled_by_the_link(tmp_path: Path) -> None:
    controller = _keyed(tmp_path / "controller")
    fake = _added("agent")
    status, out, err, _ = _ask(controller, {"add_device": "agent"}, fake)
    folder = controller.folder / state.AGENTS / DEVICE
    agent = state.read(folder, CONTROLLER)
    assert status == EXITS["done"] and agent == state.Controller(CONTROLLER, ADDRESS, DEVICE, folder)
    assert fake.calls[-1] == (acts.ENROL, {"token": "T" * 22, "key": _public(agent.key)})
    assert agent.known_hosts.read_bytes() == controller.known_hosts.read_bytes()
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700 and stat.S_IMODE(agent.key.stat().st_mode) == 0o600
    assert out == control.ADDED.format(kind="agent", device=DEVICE, path=agent.key) + "\n"


def test_an_editor_s_key_is_the_client_s_editor_key_once_and_a_refused_enrolment_keeps_nothing(tmp_path: Path) -> None:
    controller = _keyed(tmp_path / "controller")
    editor = _added("editor")
    first = _ask(controller, {"add_device": "editor"}, editor)
    path = controller.folder / state.EDITOR_KEY
    again = _ask(controller, {"add_device": "editor"}, _added("editor"))
    refused = transport.Answered(acts.BAD_KEY, "the key is not one SSH public key", {})
    agent = _ask(controller, {"add_device": "agent"}, _added("agent", refused))
    left = (controller.folder / state.AGENTS / DEVICE).exists()
    unwritten = transport.Answered(acts.UNWRITTEN, "no key file", {"device": DEVICE, "said": "not root's"})
    kept = _ask(controller, {"add_device": "agent"}, _added("agent", unwritten))
    assert first[0] == EXITS["done"] and editor.calls[-1][1]["key"] == _public(path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert again[0] == EXITS["refused"] and again[3] == 0 and str(path) in again[2]
    assert agent[0] == EXITS["refused"] and not left
    assert (
        kept[0] == EXITS["failed"] and "not root's" in kept[2] and (controller.folder / state.AGENTS / DEVICE).is_dir()
    )


def test_a_passkey_s_or_a_computer_s_link_is_said_and_nothing_is_written(tmp_path: Path) -> None:
    controller = _keyed(tmp_path / "controller")
    before = sorted(controller.folder.iterdir())
    passkey = _ask(controller, {"add_device": "passkey"}, _added("passkey"))
    computer = _ask(controller, {"add_device": "computer"}, _added("computer"))
    assert passkey[0] == computer[0] == EXITS["done"] and sorted(controller.folder.iterdir()) == before
    assert (
        LINK in passkey[1]
        and "laptop1" in passkey[1]
        and "ACD EFG" in passkey[1]
        and DEVICE in computer[1]
        and "page" in computer[1]
    )


def test_a_client_hands_control_to_its_words(tmp_path: Path) -> None:
    controller = _keyed(tmp_path / "controller")
    row = dataclasses.replace(VERBS["cancel"], name="control", options=(), words=None)
    fake = Fake({acts.REBOOT: [{"approval": APPROVAL, "said": "The controller reboots."}]})
    out, err = io.StringIO(), io.StringIO()
    run = type("Run", (), {"detach": False, "set": (), "verbosity": 0})()
    connect = lambda at, where: fake  # noqa: E731
    status = remote.asked(controller, tmp_path, row, run, {"reboot": True}, connect=connect, out=out, err=err)  # type: ignore[arg-type]
    assert status == EXITS["done"] and fake.calls[0][0] == acts.REBOOT
