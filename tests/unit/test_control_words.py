"""control's later words at a controller's client, lib/claude_vm/control/client/control.py
(docs/architecture/engine/11-control.md §16.11).

unlock reads the passphrase hidden and hands it to the key holder on the bridge's input channel, never in an argument,
a line said or a file; --update, --reboot and --add-device are asked with a request_id, asked again while their
approval waits, and an agent's or an editor's key is made and enrolled here. A stand-in ssh first on PATH speaks for
the bridge where a test runs ssh; elsewhere a session is stood in, in this process.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import stat
import sys
import tempfile
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path

import pytest
from aw_kit import Guard
from cryptography.hazmat.primitives import serialization
from hypothesis import example, given
from hypothesis import strategies as st

from claude_vm.cli import parse
from claude_vm.control import bootstrap
from claude_vm.control.client import control, remote, state, taken, transport
from claude_vm.control.keys import service as keys_service
from claude_vm.control.keys import store as keys_store
from claude_vm.control.service import api, approvals, keyfiles, passkeys
from claude_vm.control.service import controller as acts
from claude_vm.schema import printer
from claude_vm.schema.patterns import PATTERNS
from claude_vm.schema.words import EXITS, VERBS

CONTROLLER = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
ADDRESS = "ctl.example"
PASSPHRASE = "correct horse battery staple 7"
APPROVAL = "a" * 32
DEVICE = "agent0a1b2c3d"
LINK = "https://ctl.example/enrol#" + "T" * 22
REQUIRED = transport.Answered(approvals.REQUIRED, "the request waits for a person's approval", {"approval": APPROVAL})
PENDING = {"approval": APPROVAL, "state": approvals.PENDING}
SIGNED = {"approval": APPROVAL, "state": approvals.APPROVED}
GONE = transport.Answered("approval.unknown", "no pending approval of that ID", {})


def _keyed(folder: Path) -> state.Controller:
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name, text in ((state.KEY, b"the device's key\n"), (state.KNOWN_HOSTS, b"ctl.example ssh-ed25519 AAAA\n")):
        (folder / name).write_bytes(text)
        (folder / name).chmod(0o600)
    return state.Controller(CONTROLLER, ADDRESS, "laptop1", folder)


class Fake:
    """A session stood in: each call recorded and answered by the next of its method's answers, an exception
    raised, a function's answer returned."""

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
        return answer() if callable(answer) else answer

    def close(self) -> None:
        self.closed = True

    def end(self) -> None:
        self.closed = True


def _ask(
    controller: state.Controller, values: Mapping[str, object], fake: Fake, sleep: object = None
) -> tuple[int, str, str, int]:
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
        sleep=sleep or (lambda seconds: None),  # type: ignore[arg-type]
        out=out,
        err=err,
    )
    return status, out.getvalue(), err.getvalue(), len(opened)


def test_the_words_literals_are_the_key_holder_s_and_the_service_s() -> None:
    assert control.UNLOCK == keys_service.UNLOCK and control.SLOT == keys_store.PASSPHRASE
    assert control.METHODS == {
        "update": acts.UPDATE,
        "reboot": acts.REBOOT,
        "add_device": acts.ADD,
        "lift": "retire.lift",
    }
    assert (control.ENROL, control.UNWRITTEN, control.REQUIRED) == (acts.ENROL, acts.UNWRITTEN, approvals.REQUIRED)
    assert control.KEYED < set(acts.KINDS) and set(control.WHERE) == set(acts.KINDS) - control.KEYED
    assert (control.BY_UPDATER, control.UNANSWERED) == (acts.REFUSED, acts.UNANSWERED)
    minutes = {5: "five", 10: "ten", 15: "fifteen", 30: "thirty"}[passkeys.LINK_LIFE // 60]
    assert control.UNLOADED in keys_service.ERRORS
    assert all(f"within {minutes} minutes" in said for said in control.WHERE.values())
    assert (control.READ, control.APPROVAL, control.APPROVED) == (
        approvals.READ,
        approvals.APPROVAL,
        approvals.APPROVED,
    )
    assert control.UNKNOWN_APPROVAL in approvals.REFUSALS
    assert (control.REFUSAL, control.REFUSED_STATE) == (approvals.REFUSED, approvals.REFUSED_STATE)
    for name in ("a", "agent0a1b2c3d", "9" * 40):
        assert state.DEVICE.fullmatch(name) and keyfiles.DEVICE.fullmatch(name)


def test_control_at_a_computer_whose_record_names_no_controller_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    assert control.computer(None, word="unlock") == EXITS["refused"]
    assert capsys.readouterr().err == control.AT_A_COMPUTER + "\n"
    assert bootstrap.control(None, word="unlock") == EXITS["refused"]
    assert capsys.readouterr().err == control.AT_A_COMPUTER + "\n"


def test_one_word_at_a_time_is_refused_with_nothing_asked(tmp_path: Path) -> None:
    """More than one word or option, or none, is refused with nothing asked, in a sentence that names every word the
    pattern takes and every option (review 639's L4: app among them)."""
    controller = _keyed(tmp_path / "controller")
    both = _ask(controller, {"reboot": True, "update": "3.2.0"}, Fake({}))
    none = _ask(controller, {"reboot": False}, Fake({}))
    empty = _ask(controller, {"word": ""}, Fake({}))
    assert both[0] == none[0] == empty[0] == EXITS["refused"] and both[3] == none[3] == empty[3] == 0
    assert both[2] == none[2] == empty[2] == control.ONE + "\n"
    shown = PATTERNS["control_word"].examples
    assert control.WORDS == shown and f"one word ({', '.join(shown[:-1])} or {shown[-1]})" in control.ONE
    assert all(f"--{name.replace('_', '-')}" in control.ONE for name in control.FIELDS if name != control.WORD)
    # test: Formal #3's finding 3, a hand-over stopped in its take is said to be finished by control take, not control
    vm = "agent-warehouse-0123abcd-0123-4567-89ab-0123456789ab"
    kept = {"format": 1, "vmid": 100, "tpm": False, "mark": "m1", "handed": [vm], "handed_names": {vm: "alpha"}}
    kept |= {"imported": "0" * 64} | dict.fromkeys(("host", "node", "name", "address", "gateway", "nameserver"), "x")
    (controller.folder / "bootstrap.json").write_text(json.dumps(kept))
    stopped = _ask(controller, {}, Fake({}))
    assert stopped[0] == EXITS["refused"] and stopped[3] == 0 and f"alpha ({vm})" in stopped[2], stopped
    assert printer.said("{c}", {"c": taken.TAKE_LINE}) in stopped[2] and control.ONE not in stopped[2], stopped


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
        (lambda: PASSPHRASE, transport.Answered(control.UNLOADED, "the agent did not take it", {})),
        (lambda: PASSPHRASE, transport.Answered("unlock.busy", "busy or slower", {})),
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
        assert status == (EXITS["failed"] if answer and answer.code == control.UNLOADED else EXITS["refused"])
        said.append(err.getvalue())
        assert PASSPHRASE not in out.getvalue() + err.getvalue()
    assert said[0] == control.NO_TERMINAL + "\n" and said[1] == control.EMPTY + "\n"
    assert "in 4 seconds" in said[2] and "no store" in said[3]
    assert said[4] == control.UNLOADED_SAID.format(controller=CONTROLLER, message="the agent did not take it") + "\n"
    assert said[5] == control.BUSY.format(controller=CONTROLLER) + "\n"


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
    elif method == "approval.read":
        reads = int(kept("reads", "0")) + 1
        open(os.path.join(here, "reads"), "w").write(str(reads))
        say({"id": ident, "result": {"approval": params["approval"], "state": "approved" if reads > 1 else "pending"}})
    elif method == "controller.update":
        asks = int(kept("asks", "0")) + 1
        open(os.path.join(here, "asks"), "w").write(str(asks))
        if asks == 1:
            refuse(ident, "approval.required", approval="%(approval)s")
        elif asks == 2:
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
    assert (bin_ / "asks").read_text() == "3" and (bin_ / "reads").read_text() == "2" and len(sessions) == 2
    assert err.getvalue().count(control.WAITS.format(approval=APPROVAL, controller=CONTROLLER)) == 1
    if mode == "took":
        assert status == EXITS["done"]
        assert out.getvalue() == control.UPDATED.format(controller=CONTROLLER, release="3.2.0") + "\n"
    else:
        stale = control.NOT_UPDATED.format(controller=CONTROLLER, release="3.1.0", version="3.2.0")
        assert status == EXITS["failed"] and err.getvalue().endswith(stale + "\n") and "still waits" in stale


def _interrupted(seconds: float) -> None:
    raise KeyboardInterrupt


def _interrupted_after(times: int) -> Callable[[float], None]:
    slept = [0]

    def sleep(seconds: float) -> None:
        slept[0] += 1
        if slept[0] > times:
            raise KeyboardInterrupt

    return sleep


def test_a_reboot_waits_reading_its_approval_and_a_ctrl_c_says_whether_it_may_run(tmp_path: Path) -> None:
    controller = _keyed(tmp_path / "controller")
    said = {"approval": APPROVAL, "said": "The controller reboots."}
    rebooted = Fake({acts.REBOOT: [REQUIRED, said], approvals.READ: [PENDING, PENDING, SIGNED]})
    done = _ask(controller, {"reboot": True}, rebooted)
    stopped = _ask(controller, {"reboot": True}, Fake({acts.REBOOT: [REQUIRED]}), _interrupted)
    signed = _ask(
        controller, {"reboot": True}, Fake({acts.REBOOT: [REQUIRED], approvals.READ: [SIGNED]}), _interrupted_after(1)
    )
    running = _ask(
        controller, {"reboot": True}, Fake({acts.REBOOT: [REQUIRED, KeyboardInterrupt()], approvals.READ: [SIGNED]})
    )
    sent = Fake({control.UNLOCK: [KeyboardInterrupt()]})
    unlocking = _ask(controller, {"word": "unlock"}, sent)
    lost = Fake(
        {
            acts.REBOOT: [REQUIRED, transport.Lost("closed"), transport.Answered("request.reused", "x", {})],
            approvals.READ: [SIGNED],
        }
    )
    unknown = _ask(controller, {"reboot": True}, lost)
    ids = {params[control.REQUEST_ID] for method, params in rebooted.calls if method == acts.REBOOT}
    reads = [params for method, params in rebooted.calls if method == approvals.READ]
    assert done[:3] == (EXITS["done"], f"The controller {CONTROLLER}: The controller reboots.\n", done[2])
    assert done[2].count(APPROVAL) == 1 and len(ids) == 1 and reads == [{"approval": APPROVAL}] * 3
    assert [method for method, _ in rebooted.calls] == [acts.REBOOT, *[approvals.READ] * 3, acts.REBOOT]
    assert stopped[0] == EXITS["cancelled"] and control.LEFT.format(approval=APPROVAL) in stopped[2]
    assert signed[0] == EXITS["cancelled"] and signed[2].endswith(control.LEFT_SIGNED.format(approval=APPROVAL) + "\n")
    assert running[0] == EXITS["cancelled"] and running[2].endswith(
        control.MAY_RUN.format(controller=CONTROLLER, act=acts.REBOOT) + "\n"
    )
    assert unlocking[0] == EXITS["cancelled"] and unlocking[2] == control.SENT.format(controller=CONTROLLER) + "\n"
    assert unknown[0] == EXITS["failed"] and "what it did is not known here" in unknown[2]


OTHER = transport.Answered(approvals.REQUIRED, "waits", {"approval": "b" * 32})
REFUSED = transport.Answered(approvals.REFUSED, api.ERRORS[approvals.REFUSED].message, {"approval": APPROVAL})
EXPIRED = control.EXPIRED.format(approval=APPROVAL, controller=CONTROLLER)


@pytest.mark.parametrize(
    ("after", "again", "said"),
    [
        ([GONE], OTHER, EXPIRED),
        ([PENDING, GONE], OTHER, EXPIRED),
        ([SIGNED], OTHER, EXPIRED),
        ([PENDING, {**PENDING, "state": approvals.REFUSED_STATE}], REFUSED, ""),
    ],
    ids=["expired", "expired after a while", "another named", "refused"],
)
def test_a_wait_ends_with_its_approval_and_never_waits_on_another(
    tmp_path: Path, after: list[object], again: transport.Answered, said: str
) -> None:
    controller = _keyed(tmp_path / "controller")
    fake = Fake({acts.UPDATE: [REQUIRED, again], approvals.READ: list(after)})
    status, out, err, _ = _ask(controller, {"update": "3.2.0"}, fake)
    said = said or control.REFUSED.format(controller=CONTROLLER, message=REFUSED.message)
    assert (status, out) == (EXITS["refused"], "") and err.endswith(said + "\n")
    assert err.count("Approval ") == 1 and "b" * 32 not in err


def test_the_updater_s_refusal_is_said_in_its_own_words_and_its_lost_answer_as_not_known(tmp_path: Path) -> None:
    controller = _keyed(tmp_path / "controller")
    words = "install v3.2.0 with aw control: its plan changes more than an update applies"
    refused = transport.Answered(acts.REFUSED, "the controller's updater refused the request", {"said": words})
    lost = transport.Answered(acts.UNANSWERED, "the controller's updater was asked, and its answer was lost", {})
    update = _ask(controller, {"update": "3.2.0"}, Fake({acts.UPDATE: [REQUIRED, refused], approvals.READ: [SIGNED]}))
    reboot = _ask(controller, {"reboot": True}, Fake({acts.REBOOT: [lost]}))
    assert update[0] == EXITS["refused"]
    assert update[2].endswith(control.UPDATER_REFUSED.format(controller=CONTROLLER, said=words) + "\n")
    assert reboot[0] == EXITS["failed"] and reboot[2] == control.UPDATER_LOST.format(controller=CONTROLLER) + "\n"


def _added(kind: str, enrolled: object = None) -> Fake:
    minted = {
        "device": DEVICE if kind != "passkey" else "laptop1",
        "kind": kind,
        "link": LINK,
        "token": "T" * 22,
        "code": "ACD EFG",
    }
    if kind in ("editor", "phone"):
        minted["device"] = f"{kind}0a1b2c3d"
    enrol = [enrolled or {"device": minted["device"]}]
    return Fake({acts.ADD: [REQUIRED, minted], acts.ENROL: enrol, approvals.READ: [SIGNED]})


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


def test_approve_goes_with_an_agent_s_device_add_and_beside_any_other_word_asks_nothing(tmp_path: Path) -> None:
    """Review 590's M3 (card L30c): --add-device agent --approve every_change asks device.add with it, which the
    approval's page lists; beside another kind, or alone, nothing is asked."""
    controller = _keyed(tmp_path / "controller")
    fake, editor, none = _added("agent"), Fake({}), Fake({})
    status = _ask(controller, {"add_device": "agent", "approve": "every_change"}, fake)[0]
    refused = _ask(controller, {"add_device": "editor", "approve": "every_change"}, editor)
    alone = _ask(controller, {"approve": "every_change"}, none)
    assert status == EXITS["done"] and fake.calls[0] == (acts.ADD, {**fake.calls[0][1], "approve": "every_change"})
    assert fake.calls[0][1]["kind"] == "agent"
    assert refused[:3] == (EXITS["refused"], "", control.UNAPPROVED + "\n") and editor.calls == []
    assert alone[:3] == (EXITS["refused"], "", control.ONE + "\n") and none.calls == []


def test_an_editor_s_key_is_the_client_s_editor_key_once_and_a_refused_enrolment_keeps_nothing(tmp_path: Path) -> None:
    controller = _keyed(tmp_path / "controller")
    path = controller.folder / state.EDITOR_KEY
    no = transport.Answered(acts.BAD_KEY, "the key is not one SSH public key", {})
    unkept = _ask(controller, {"add_device": "editor"}, _added("editor", no))
    unkept_left = path.exists()
    editor = _added("editor")
    first = _ask(controller, {"add_device": "editor"}, editor)
    again = _ask(controller, {"add_device": "editor"}, _added("editor"))
    refused = transport.Answered(acts.BAD_KEY, "the key is not one SSH public key", {})
    agent = _ask(controller, {"add_device": "agent"}, _added("agent", refused))
    left = (controller.folder / state.AGENTS / DEVICE).exists()
    unwritten = transport.Answered(acts.UNWRITTEN, "no key file", {"device": DEVICE, "said": "not root's"})
    kept = _ask(controller, {"add_device": "agent"}, _added("agent", unwritten))
    assert unkept[0] == EXITS["refused"] and not unkept_left
    assert first[0] == EXITS["done"] and editor.calls[-1][1]["key"] == _public(path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert again[0] == EXITS["refused"] and again[3] == 0 and again[2] == control.HELD.format(path=path) + "\n"
    assert agent[0] == EXITS["refused"] and not left
    assert (
        kept[0] == EXITS["failed"] and "not root's" in kept[2] and (controller.folder / state.AGENTS / DEVICE).is_dir()
    )


def test_an_enrolment_whose_answer_is_lost_or_not_its_own_keeps_the_key_and_says_where(tmp_path: Path) -> None:
    controller = _keyed(tmp_path / "controller")
    path = controller.folder / state.AGENTS / DEVICE / state.KEY
    said = []
    for answer in (transport.Lost("closed"), transport.Answered("internal", "internal error", {}), KeyboardInterrupt()):
        status, _, err, _ = _ask(controller, {"add_device": "agent"}, _added("agent", answer))
        said.append((status, err.splitlines()[-1], path.is_file()))
        shutil.rmtree(path.parent)
    told = _ask(controller, {"add_device": "agent"}, _added("agent", {"device": DEVICE, "pushed": False}))
    kept = control.KEPT.format(kind="agent", device=DEVICE, path=path, controller=CONTROLLER, why="{why}")
    whys = ("closed", "internal error", "stopped before its answer")
    exits = (EXITS["failed"], EXITS["failed"], EXITS["cancelled"])
    assert said == [(status, kept.format(why=why), True) for status, why in zip(exits, whys, strict=True)]
    assert told[0] == EXITS["done"] and told[1].endswith(control.NOT_TOLD.format(device=DEVICE) + "\n")


@pytest.mark.parametrize(
    ("asked", "kind", "device"),
    [
        ("agent", "agent", ""),
        ("passkey", "agent", "../../.."),
        ("agent", "agent", "agent/../../.."),
        ("editor", "editor", "agent1"),
        ("passkey", "agent", "agent0a1b2c3d"),
    ],
)
def test_an_answer_out_of_form_writes_and_removes_nothing(tmp_path: Path, asked: str, kind: str, device: str) -> None:
    controller = _keyed(tmp_path / "home" / "state" / "controller")
    other = controller.folder / state.AGENTS / "agentffffffff"
    other.mkdir(parents=True)
    (other / state.KEY).write_bytes(b"another agent's key")
    (tmp_path / "home" / "vault.key").write_bytes(b"the vault's key")
    before = sorted((path, path.read_bytes() if path.is_file() else b"") for path in tmp_path.rglob("*"))
    minted = {"device": device, "kind": kind, "link": LINK, "token": "T" * 22, "code": "ACD EFG"}
    fake = Fake({acts.ADD: [REQUIRED, minted], approvals.READ: [SIGNED]})
    status, out, err, _ = _ask(controller, {"add_device": asked}, fake)
    assert status == EXITS["failed"] and "out of form" in err and out == ""
    assert sorted((path, path.read_bytes() if path.is_file() else b"") for path in tmp_path.rglob("*")) == before


def test_an_editor_key_another_run_writes_during_the_wait_is_kept_and_nothing_enrolled(tmp_path: Path) -> None:
    controller = _keyed(tmp_path / "controller")
    path = controller.folder / state.EDITOR_KEY
    minted = {"device": "editor0a1b2c3d", "kind": "editor", "link": LINK, "token": "T" * 22, "code": "ACD EFG"}

    def written() -> object:
        path.write_bytes(b"another run's key")
        return minted

    fake = Fake({acts.ADD: [REQUIRED, written], approvals.READ: [SIGNED]})
    status, _, err, _ = _ask(controller, {"add_device": "editor"}, fake)
    assert status == EXITS["failed"] and str(path) in err and "nothing more was asked" in err
    assert path.read_bytes() == b"another run's key" and [call[0] for call in fake.calls] == [
        acts.ADD,
        approvals.READ,
        acts.ADD,
    ]


def test_a_passkey_s_a_phone_s_or_a_computer_s_link_is_said_and_nothing_is_written(tmp_path: Path) -> None:
    controller = _keyed(tmp_path / "controller")
    before = sorted(controller.folder.iterdir())
    passkey = _ask(controller, {"add_device": "passkey"}, _added("passkey"))
    phone = _ask(controller, {"add_device": "phone"}, _added("phone"))
    named = _added("computer")
    sent = named.answers[acts.ADD][1]
    named.answers[acts.ADD][1] = lambda: {**sent, "device": named.calls[-1][1]["name"]}  # type: ignore[dict-item]
    computer = _ask(controller, {"add_device": "computer"}, named)
    asked = named.calls[0][1]
    unnamed = _ask(controller, {"add_device": "computer"}, _added("computer"))
    assert passkey[0] == phone[0] == computer[0] == EXITS["done"] and sorted(controller.folder.iterdir()) == before
    assert passkey[1] == control.WHERE["passkey"].format(device="laptop1", code="ACD EFG", link=LINK) + "\n"
    assert "in this computer's browser (its tailnet node)" in passkey[1] and "approves for laptop1" in passkey[1]
    assert "in the new phone's browser" in phone[1] and LINK in phone[1] and "phone0a1b2c3d" in phone[1]
    assert control.NAME.fullmatch(str(asked["name"])) and str(asked["name"]).startswith("computer")
    assert f"as the device {asked['name']}" in computer[1] and "control --join" in computer[1]
    assert LINK in computer[1] and "{join}" not in computer[1]
    assert unnamed[0] == EXITS["failed"] and "out of form" in unnamed[2]


def test_a_client_hands_control_to_its_words(tmp_path: Path) -> None:
    controller = _keyed(tmp_path / "controller")
    fake = Fake({acts.REBOOT: [{"approval": APPROVAL, "said": "The controller reboots."}]})
    out, err = io.StringIO(), io.StringIO()
    run = type("Run", (), {"detach": False, "set": (), "verbosity": 0})()
    connect = lambda at, where: fake  # noqa: E731
    reading = parse.read(["control", "--reboot"])
    row = VERBS[reading.verb]
    status = remote.asked(controller, tmp_path, row, run, reading.values, connect=connect, out=out, err=err)  # type: ignore[arg-type]
    assert status == EXITS["done"] and fake.calls[0][0] == acts.REBOOT


PAGE = f"https://ctl.example/approvals/{APPROVAL}"
HOST_NAMES = st.from_regex(r"[a-z0-9]([a-z0-9-]{0,20}\.){0,3}[a-z0-9-]{1,20}", fullmatch=True)
LINKS = st.builds(
    lambda scheme, host, path, approval, tail: f"{scheme}://{host}/{path}/{approval}{tail}",
    st.sampled_from(["https", "http", "HTTPS", "javascript"]),
    HOST_NAMES | st.text(max_size=12),
    st.sampled_from(["approvals", "enrol", "approvals/x", "Approvals"]),
    st.sampled_from([APPROVAL, "b" * 32, APPROVAL.upper(), APPROVAL[:-1]]),
    st.sampled_from(["", "\n", "/", "?x", "#y", " "]),
)


@given(link=st.none() | st.integers() | LINKS, answer=st.none() | st.booleans())
@example(link=PAGE, answer=True)
@example(link=PAGE, answer=False)
@example(link=PAGE, answer=None)
@example(link=None, answer=True)
@example(link=f"https://ctl.example/approvals/{'b' * 32}", answer=True)
@example(link=f"http://ctl.example/approvals/{APPROVAL}", answer=True)
@example(link=f"https://ctl.example/enrol/{APPROVAL}", answer=True)
@example(link=f"https://ctl.example/approvals/{APPROVAL}\n", answer=True)
@example(link=f"https://ctl.example\x1b/approvals/{APPROVAL}", answer=True)
@example(link=f"https://-x;open/approvals/{APPROVAL}", answer=True)
def test_an_approval_that_waits_is_said_with_its_link_and_its_own_page_alone_is_opened(
    link: object, answer: bool | None
) -> None:
    """P10: the waiting line says the approval and its page's link, opened in this computer's browser where an opener is
    given, exactly when the link is that approval's own page on https at a host's name; any other link is neither said
    nor opened."""
    opened: list[str] = []

    def browse(page: str) -> bool:
        opened.append(page)
        return bool(answer)

    said = control.waits(APPROVAL, link, CONTROLLER, None if answer is None else browse)
    own = isinstance(link, str) and re.fullmatch(rf"https://[a-z0-9][a-z0-9.-]*/approvals/{APPROVAL}", link) is not None
    sentence = (control.OPENED if opened and answer else control.LINKED) if own else control.WAITS
    assert said == sentence.format(approval=APPROVAL, controller=CONTROLLER, link=link)
    assert opened == ([link] if own and answer is not None else [])
