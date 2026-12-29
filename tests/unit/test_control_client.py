"""The command line as a controller's client, lib/claude_vm/control/client/ and the switch in
lib/claude_vm/cli/dispatch.py (docs/architecture/engine/11-control.md §16.11, card L21).

Where the fleet's record names a controller, every verb but init, install and release is asked of it: a job's verb as
its method with a fresh request_id, followed by sequence number to its end and exiting as the run would at a computer;
cancel as job.cancel; logs <job> --follow as job.follow. The client reaches the controller by its state folder, the
account's alone, over one ssh connection reading no config (-F none) with a fixed option list (the keepalives X10 asked
for among them) on a master one key's alone, one session a call, hello first. A connection that ends is opened again and
followed from the last number drawn; the first Ctrl-C sends job.cancel and keeps following, the second stops following.
"""

from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import types
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest
from aw_kit import Guard

from claude_vm.cli import dispatch
from claude_vm.control.client import control, follow, remote, state, transport
from claude_vm.control.job import drawn
from claude_vm.control.service import api
from claude_vm.fleet import paths, record
from claude_vm.runs import locks
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS, VERBS, Line

REPO = Path(__file__).resolve().parents[2]
JOB = "0123456789abcdef"
CONTROLLER = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
FLEET = "11111111-2222-4333-8444-555555555555"
ADDRESS = "ctl.example"
RUN = types.SimpleNamespace(detach=False, detached_run=False, set=(), verbosity=0)


def _event(seq: int, job: str = JOB) -> dict[str, object]:
    event = {"time": 0, "kind": "step", "machine": None, "text": f"step {seq}", "data": {}}
    return {"jsonrpc": "2.0", "method": follow.EVENT, "params": {"id": job, "seq": seq, "event": event}}


def _ended(state_: str, job: str = JOB) -> dict[str, object]:
    return {"jsonrpc": "2.0", "method": follow.ENDED, "params": {"id": job, "state": state_}}


class Fake:
    """A session stood in, in this process: each call recorded and answered from answers (an exception raised, a
    KeyboardInterrupt the first time alone), a write failed once by sends, each notice the next of notices, a Ctrl-C at
    each count in interrupts, and Lost once notices run out."""

    def __init__(
        self,
        notices: list[dict[str, object]],
        answers: Mapping[str, object] | None = None,
        interrupts: tuple[int, ...] = (),
        extensions: tuple[str, ...] = (follow.CANCEL,),
        sends: Mapping[str, BaseException] | None = None,
    ) -> None:
        self.hello = transport.Hello("3.1.0", 1, frozenset(extensions))
        self.sends = dict(sends or {})
        self.notices = list(notices)
        self.answers = dict(answers or {})
        self.interrupts = set(interrupts)
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.asked = 0
        self.closed = False
        self.ended = False

    def send(self, method: str, params: Mapping[str, object]) -> int:
        if method in self.sends:
            raise self.sends.pop(method)
        self.calls.append((method, dict(params)))
        return len(self.calls)

    def answer(self, ident: int) -> object:
        method = self.calls[ident - 1][0]
        answer = self.answers.get(method, {"sent": True} if method == follow.CANCEL else {})
        if isinstance(answer, list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        if isinstance(answer, KeyboardInterrupt):
            self.answers[method] = {}
            raise answer
        if isinstance(answer, Exception):
            raise answer
        return answer

    def call(self, method: str, params: Mapping[str, object]) -> object:
        return self.answer(self.send(method, params))

    def notice(self) -> dict[str, object]:
        self.asked += 1
        if self.asked in self.interrupts:
            raise KeyboardInterrupt
        if not self.notices:
            raise transport.Lost("the stand-in ended")
        return self.notices.pop(0)

    def close(self) -> None:
        self.closed = True

    def end(self) -> None:
        self.ended = self.closed = True


def _controller(folder: Path) -> state.Controller:
    return state.Controller(CONTROLLER, ADDRESS, "laptop1", folder)


def _keyed(folder: Path, key: bytes = b"the device's key\n", device: str = "laptop1") -> state.Controller:
    """A controller whose state folder is made, with key as the device's key: what a master's socket is named from."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / state.KEY).write_bytes(key)
    return state.Controller(CONTROLLER, ADDRESS, device, folder)


# ---------------------------------------------------------------- the transport's options ----


def test_every_ssh_to_the_controller_carries_the_fixed_options_first_and_the_keepalives_x10_asked_for(
    tmp_path: Path,
) -> None:
    controller = _keyed(tmp_path)
    words = transport.options(controller, Path("/tmp/cp"))
    pairs = dict(word.split("=", 1) for word in words[4::2])
    assert words[:3] == ["-F", "none", "-T"] and words[3::2] == ["-o"] * len(words[4::2])
    assert pairs == {
        "BatchMode": "yes",
        "IdentitiesOnly": "yes",
        "IdentityFile": f'"{tmp_path / state.KEY}"',
        "IdentityAgent": "none",
        "StrictHostKeyChecking": "yes",
        "UserKnownHostsFile": f'"{tmp_path / state.KNOWN_HOSTS}"',
        "GlobalKnownHostsFile": "none",
        "HostKeyAlias": CONTROLLER,
        "UpdateHostKeys": "no",
        "CheckHostIP": "no",
        "ForwardAgent": "no",
        "ForwardX11": "no",
        "ClearAllForwardings": "yes",
        "PermitLocalCommand": "no",
        "RequestTTY": "no",
        "ServerAliveInterval": "15",
        "ServerAliveCountMax": "3",
        "ConnectTimeout": "10",
        "LogLevel": "INFO",
        "ControlPath": f'"{transport.socket(controller, Path("/tmp/cp"))}"',
    }
    key = hashlib.sha256(b"the device's key\n").hexdigest()
    named = "\0".join((CONTROLLER, ADDRESS, os.path.realpath(tmp_path), "laptop1", key))
    assert transport.socket(controller, Path("/tmp/cp")) == Path("/tmp/cp") / (
        transport.SOCKET + hashlib.sha256(named.encode()).hexdigest()[:24]
    )
    assert transport.destination(controller) == f"aw-bridge@{ADDRESS}"
    assert transport.options(controller, Path("/" + "x" * 90))[-1] == "ControlPath=none"
    assert transport.options(controller, Path("/tmp/c%p"))[-1] == "ControlPath=none"
    spaced = transport.options(_controller(Path("/tmp/My Fleet/controller")), Path("/tmp/cp"))
    assert 'IdentityFile="/tmp/My Fleet/controller/key"' in spaced


def test_a_master_s_socket_is_one_key_s_alone(tmp_path: Path) -> None:
    """Review 540's finding 1: a session on a master never authenticates, and the bridge names the device by the
    master's key, so a second device, state folder or key never rides another's master; one folder reached by a link
    is the same."""
    cp = Path("/tmp/cp")
    first = _keyed(tmp_path / "one" / "controller")
    other_folder = _keyed(tmp_path / "two" / "controller")
    agent = dataclasses.replace(first, device="agent1")
    (tmp_path / "link").symlink_to(tmp_path / "one")
    linked = dataclasses.replace(first, folder=tmp_path / "link" / "controller")
    sockets = [transport.socket(each, cp) for each in (first, other_folder, agent, linked)]
    assert None not in sockets and len(set(sockets)) == 3 and sockets[0] == sockets[3]
    _keyed(first.folder, b"a key made again\n")
    assert transport.socket(first, cp) not in (sockets[0], None)
    assert transport.socket(_controller(tmp_path / "none"), cp) is None


def test_an_agent_s_device_takes_its_own_master_never_the_computer_s(tmp_path: Path) -> None:
    """Review 540's M1, for L30: the agent's device and the computer's reach one controller at one address, each from
    its own state folder with its own key, and get two masters: an agent's request never reaches it as the computer."""
    cp = Path("/tmp/cp")
    computer = _keyed(tmp_path / "fleet" / "controller")
    agent = _keyed(tmp_path / "agent" / "controller", b"the agent's key\n", device="agent1")
    assert (agent.controller, agent.address) == (computer.controller, computer.address)
    sockets = {transport.socket(computer, cp), transport.socket(agent, cp)}
    assert None not in sockets and len(sockets) == 2


# ---------------------------------------------------------------- the state folder ----


def _folder(tmp_path: Path, **said: object) -> Path:
    folder = tmp_path / state.FOLDER
    folder.mkdir(mode=0o700, parents=True)
    fields = {"format": state.FORMAT, "controller": CONTROLLER, "address": ADDRESS, "device": "laptop1", **said}
    for name, text in ((state.FILE, json.dumps(fields)), (state.KEY, "key"), (state.KNOWN_HOSTS, "known")):
        (folder / name).write_text(text)
        (folder / name).chmod(0o600)
    return folder


@pytest.mark.parametrize(
    ("change", "why"),
    [
        (None, None),
        ("missing", "it is missing"),
        ("open", "it is not a folder of this account's alone"),
        ("key", "its key is not a file of this account's alone"),
        ("known_hosts", "its known_hosts is not a file of this account's alone"),
        ("percent", "its path holds a %, a double quote or a control character, which ssh cannot be given"),
        ("json", f"its {state.FILE} cannot be read"),
        ("format", f"its {state.FILE} is not of format {state.FORMAT}"),
        ("address", "its address is not a host's name or an IP address"),
        ("device", "its device is not a device's name"),
        ("other", "it names another controller"),
    ],
)
def test_the_state_folder_says_how_to_reach_the_controller_or_the_client_refuses_with_why(
    tmp_path: Path, change: str | None, why: str | None
) -> None:
    said = {"format": 2} if change == "format" else {}
    said |= {"address": "-oProxyCommand=x"} if change == "address" else {}
    said |= {"device": "Laptop 1"} if change == "device" else {}
    said |= {"controller": FLEET} if change == "other" else {}
    folder = _folder(tmp_path / "50%" if change == "percent" else tmp_path, **said)
    if change == "missing":
        shutil.rmtree(folder)
    elif change == "open":
        folder.chmod(0o750)
    elif change == "key":
        (folder / state.KEY).chmod(0o644)
    elif change == "known_hosts":
        (folder / state.KNOWN_HOSTS).chmod(0o644)
    elif change == "json":
        (folder / state.FILE).write_text("{")
    if why is None:
        assert state.read(folder, CONTROLLER) == state.Controller(CONTROLLER, ADDRESS, "laptop1", folder)
        return
    with pytest.raises(state.Unenrolled) as refused:
        state.read(folder, CONTROLLER)
    assert str(refused.value) == state.UNENROLLED.format(controller=CONTROLLER, folder=folder, why=why)


def test_a_record_that_names_no_controller_switches_nothing(tmp_path: Path) -> None:
    where = types.SimpleNamespace(state=tmp_path)
    alone = record.FleetRecord(record.FORMAT, FLEET, dict(record.KNOWN))
    assert state.switch(where, alone) is None and state.switch(where, None) is None
    controlled = record.FleetRecord(record.CONTROLLED, FLEET, dict(record.KNOWN), CONTROLLER)
    with pytest.raises(state.Unenrolled):
        state.switch(where, controlled)


# ---------------------------------------------------------------- the switch ----


def test_with_a_controller_s_record_every_verb_but_init_install_and_release_is_asked_of_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The switch, through the real _held over a fleet.json this program reads once FORMAT is CONTROLLED (raised by
    L21b or the merge): a record naming a controller hands deploy to the client and init and release (card L44) to
    their own handlers; one naming none hands deploy to its own."""
    controlled = record.FleetRecord(record.CONTROLLED, FLEET, dict(record.KNOWN), CONTROLLER)
    alone = record.FleetRecord(record.FORMAT, FLEET, dict(record.KNOWN))
    asked = sorted(name for name, verb in VERBS.items() if dispatch.controlled(controlled, verb))
    assert asked == sorted(set(VERBS) - {"init", "install", "release"})
    assert not any(dispatch.controlled(found, verb) for found in (alone, None) for verb in VERBS.values())
    loaded: list[tuple[str, tuple[object, ...]]] = []

    def load(handler: str) -> object:
        return lambda *given, **named: loaded.append((handler, given)) or 7

    home = paths.Home(tmp_path, tmp_path / "state", tmp_path / "key", "variable")
    paths.fleet_dir(home).mkdir(parents=True)
    monkeypatch.setattr(record, "FORMAT", record.CONTROLLED)
    monkeypatch.setattr(dispatch, "_home", lambda root, environ: home)
    monkeypatch.setattr(dispatch, "_fleet", lambda *given, **named: None)
    monkeypatch.setattr(dispatch, "_load", load)
    record.write(home, controlled)
    assert dispatch.dispatch(REPO, VERBS["deploy"], RUN, {"names": ["alpha"]}, environ={}) == 7
    assert dispatch.dispatch(REPO, VERBS["init"], RUN, {}, environ={}) == 7
    assert [handler for handler, _ in loaded] == [dispatch.CLIENT, VERBS["init"].handler]
    assert loaded[0][1][1:] == (controlled, VERBS["deploy"], RUN, {"names": ["alpha"]})
    record.write(home, record.FleetRecord(record.CONTROLLED, FLEET, dict(record.KNOWN)))
    loaded.clear()
    assert dispatch.dispatch(REPO, VERBS["deploy"], RUN, {"names": ["alpha"]}, environ={}) == 7
    assert [handler for handler, _ in loaded] == [VERBS["deploy"].handler]


# ---------------------------------------------------------------- the follower ----


def _followed(*sessions: Fake, interrupts: int = 0) -> tuple[follow.Followed, list[str], list[str], list[float]]:
    drawn: list[str] = []
    said: list[str] = []
    slept: list[float] = []
    left = list(sessions[1:])

    def reopen() -> Fake:
        if not left:
            raise transport.Lost("unreachable")
        return left.pop(0)

    ended = follow.follow(
        JOB,
        lambda event: drawn.append(str(event["text"])),
        reopen,
        sessions[0],
        say=said.append,
        sleep=slept.append,
    )
    return ended, drawn, said, slept


def test_each_event_is_drawn_once_in_order_and_the_follow_ends_with_the_job() -> None:
    other = _event(4, job="fedcba9876543210")
    session = Fake([_event(1), _event(2), _event(2), _event(1), other, _event(3), _ended("succeeded")])
    ended, drawn, said, slept = _followed(session)
    assert ended == follow.Followed("succeeded", 3)
    assert drawn == ["step 1", "step 2", "step 3"] and said == [] and slept == []
    assert session.calls == [(follow.FOLLOW, {"id": JOB, "after": 0})]


def test_a_connection_that_ends_is_opened_again_and_followed_from_the_last_number_drawn() -> None:
    first, second = Fake([_event(1), _event(2)]), Fake([_event(2), _event(3), _ended("failed")])
    ended, drawn, _, slept = _followed(first, second)
    assert ended == follow.Followed("failed", 3) and drawn == ["step 1", "step 2", "step 3"]
    assert second.calls == [(follow.FOLLOW, {"id": JOB, "after": 2})] and slept == [follow.BACKOFF]
    ended, drawn, _, slept = _followed(Fake([_event(1)]))
    assert ended == follow.Followed(None, 1, lost="unreachable")
    assert slept == [follow.BACKOFF * 2**n for n in range(follow.TRIES)]
    # A connection that opens and ends again with nothing drawn is no progress: TRIES of them, and the follow ends.
    flapping = [Fake([]) for _ in range(follow.TRIES + 2)]
    ended, drawn, _, slept = _followed(*flapping)
    assert ended == follow.Followed(None, 0, lost="the stand-in ended") and drawn == []
    assert slept == [follow.BACKOFF * 2**n for n in range(follow.TRIES)] and not flapping[-1].calls


def test_the_first_ctrl_c_cancels_the_job_and_keeps_following_and_the_second_stops_following() -> None:
    session = Fake([_event(1), _event(2), _ended("cancelled")], interrupts=(2,))
    ended, drawn, said, _ = _followed(session)
    assert ended == follow.Followed("cancelled", 2, interrupted=True) and drawn == ["step 1", "step 2"]
    assert [method for method, _ in session.calls] == [follow.FOLLOW, follow.CANCEL]
    assert said == [follow.CANCELLING.format(job=JOB)]
    twice = Fake([_event(1), _event(2), _ended("cancelled")], interrupts=(2, 3))
    ended, drawn, said, _ = _followed(twice)
    assert ended == follow.Followed(None, 1, stopped=True)
    assert [method for method, _ in twice.calls] == [follow.FOLLOW, follow.CANCEL]
    older = Fake([_event(1), _ended("succeeded")], interrupts=(2,), extensions=())
    ended, _, said, _ = _followed(older)
    assert ended == follow.Followed(None, 1, stopped=True) and [m for m, _ in older.calls] == [follow.FOLLOW]
    assert said == [follow.UNCANCELLED.format(release="3.1.0", job=JOB)]
    unsent = Fake([_event(1), _ended("cancelled")], answers={follow.CANCEL: {"sent": False}}, interrupts=(2,))
    assert _followed(unsent)[2] == [follow.NOT_SENT.format(job=JOB)]


def test_a_ctrl_c_while_the_follow_waits_for_its_answer_cancels_and_keeps_following() -> None:
    """Review 534's P8: the first Ctrl-C lands while job.follow waits; the follow is not asked again, the cancel is
    sent, and the job is followed to its end."""
    session = Fake([_event(1), _ended("cancelled")], answers={follow.FOLLOW: KeyboardInterrupt()})
    ended, drawn, said, _ = _followed(session)
    assert ended == follow.Followed("cancelled", 1, interrupted=True) and drawn == ["step 1"]
    assert [method for method, _ in session.calls] == [follow.FOLLOW, follow.CANCEL]
    assert said == [follow.CANCELLING.format(job=JOB)]


def test_a_follow_dropped_after_each_event_goes_on_past_tries_and_an_open_end_is_a_drop() -> None:
    """TRIES + 1 drops, each after an event drawn, never end the follow (the tries are since the last event); a
    job.ended whose state is still open is a relay that stopped, so the follow opens again; a reopen that meets a
    controller of another schema ends the follow with its sentence."""
    sessions = [Fake([_event(n)]) for n in range(1, follow.TRIES + 2)]
    sessions.append(Fake([_event(follow.TRIES + 2), _ended("running")]))
    sessions.append(Fake([_ended("succeeded")]))
    ended, drawn, _, slept = _followed(*sessions)
    assert ended == follow.Followed("succeeded", follow.TRIES + 2)
    assert drawn == [f"step {n}" for n in range(1, follow.TRIES + 3)]
    assert slept == [follow.BACKOFF] * (follow.TRIES + 2)
    assert all(session.ended for session in sessions[:-1])
    skew = transport.Skewed("skewed")

    def skewed() -> Fake:
        raise skew

    ended = follow.follow(JOB, lambda event: None, skewed, Fake([_event(1)]), sleep=lambda _: None)
    assert ended == follow.Followed(None, 1, skewed="skewed")


# ---------------------------------------------------------------- a verb at a client ----


def _asked(
    tmp_path: Path,
    verb: str,
    values: Mapping[str, object],
    session: Fake | BaseException | list[Fake | BaseException],
    browse: control.Browse | None = None,
    repair: remote.Repair | None = None,
    stopping: threading.Event | None = None,
    **run: object,
) -> tuple[int, str, str, list[int]]:
    """verb asked through remote.asked, each connect the next of session (the one session, where not a list, again
    and again), repair its offer of a template's repair: the exit, what it said on out and err, one 1 for each
    connect."""
    out, err, opened = io.StringIO(), io.StringIO(), []
    given = session if isinstance(session, list) else None

    def connect(controller: state.Controller, folder: Path) -> Fake:
        opened.append(1)
        each = session if given is None else (given.pop(0) if given else transport.Lost("no more sessions"))
        if isinstance(each, BaseException):
            raise each
        return each

    words = types.SimpleNamespace(**{**vars(RUN), **run})
    controller = _controller(tmp_path)
    status = remote.asked(
        controller,
        tmp_path,
        VERBS[verb],
        words,
        values,
        connect=connect,
        out=out,
        err=err,
        browse=browse,
        repair=repair,
        stopping=stopping,
    )
    return status, out.getvalue(), err.getvalue(), opened


def test_a_job_whose_connection_broke_before_it_began_is_said_with_the_line_that_asks_it_again(tmp_path: Path) -> None:
    """L43's fourth round (L15a's drain, found live): a failed job whose end carries drawn.UNSTARTED, its connection
    broken before it began, is said in its end's sentence and the command again (ASK_AGAIN); a failed job's end with no
    such code, or another, says no such line."""

    def ending(code: str | None) -> dict[str, object]:
        data = {"outcome": "failed", **({"code": code} if code else {})}
        event = {"time": 0, "kind": "end", "machine": None, "text": "nothing ran", "data": data}
        return {"jsonrpc": "2.0", "method": follow.EVENT, "params": {"id": JOB, "seq": 1, "event": event}}

    said = []
    for code in (drawn.UNSTARTED, None, "job.other"):
        session = Fake([ending(code), _ended("failed")], answers={"deploy": {"id": JOB, "state": "running"}})
        got, out, err, _ = _asked(tmp_path, "deploy", {"names": ["alpha"], "check": None}, session)
        said.append((got, "nothing ran" in out, err))
    again = printer.said(remote.ASK_AGAIN, {"command": Line("deploy", host_flag="")})
    assert said[0] == (EXITS["failed"], True, again + "\n"), said
    assert said[1:] == [(EXITS["failed"], True, "")] * 2, said


def test_a_job_s_verb_is_asked_with_a_fresh_request_id_and_exits_as_the_run_would_at_a_computer(tmp_path: Path) -> None:
    for ended, status in remote.EXIT_OF.items():
        session = Fake([_event(1), _ended(ended)], answers={"deploy": {"id": JOB, "state": "running"}})
        got, out, err, _ = _asked(tmp_path, "deploy", {"names": ["alpha"], "check": None}, session, set=("a=b",))
        assert (got, err) == (status, "") and out == "step: step 1\n" and session.closed
        method, params = session.calls[0]
        request = params.pop(remote.REQUEST_ID)
        assert method == "deploy" and params == {"names": ["alpha"], "set": ["a=b"]}
        assert isinstance(request, str) and len(request) == 32
    detached = Fake([], answers={"deploy": {"id": JOB, "state": "running"}})
    got, out, _, _ = _asked(tmp_path, "deploy", {}, detached, detach=True)
    assert got == EXITS["done"] and [m for m, _ in detached.calls] == ["deploy"]
    assert out == f"Job {JOB} runs on the controller {CONTROLLER}. Follow it: aw logs {JOB} --follow\n"
    _, again, _, _ = _asked(tmp_path, "deploy", {}, Fake([], answers={"deploy": {"id": JOB, "state": "running"}}),
                            detached_run=True)  # fmt: skip
    assert again == out


def test_a_destroy_collects_each_save_its_job_said_once_it_ends_and_a_deploy_collects_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card L23: the job.saved events a destroy's job says are drawn as any other and handed, at the job's end, to
    control/client/saves.py's after, into destroy_sessions_dir's default; a deploy's are not."""
    from claude_vm.control.client import saves

    handed: list[tuple[list[object], Path]] = []
    monkeypatch.setattr(saves, "after", lambda c, d, saved, root, *, err: handed.append((list(saved), root)))
    said = {"time": 0, "kind": "job.saved", "machine": "alpha", "text": "", "data": {"save": f"{JOB}-1"}}
    notice = {"jsonrpc": "2.0", "method": follow.EVENT, "params": {"id": JOB, "seq": 2, "event": said}}
    for verb in ("destroy", "deploy"):
        session = Fake([_event(1), notice, _ended("succeeded")], answers={verb: {"id": JOB, "state": "running"}})
        got, _, err, _ = _asked(tmp_path, verb, {"names": ["alpha"], "confirm": "alpha"}, session)
        assert (got, err) == (EXITS["done"], ""), err
    [(saved, root)] = handed
    assert saved == [said] and root.name == ".sessions"


def test_a_destroy_at_a_client_asks_the_names_typed_at_a_terminal_and_with_none_is_refused_naming_confirm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card L88/L21, found live at L43's sitting: a destroy at a client asked nothing and sent no confirm, and the
    controller refused it with no word of --confirm. At a terminal it asks the names, holds them to the names given and
    sends them as confirm, never asking where --confirm was given; with stdin /dev/null it is refused before any call,
    naming --confirm, as the controller's own confirm.needed does."""
    from claude_vm.control.service import approvals
    from claude_vm.runs import ask

    def destroyed() -> Fake:
        return Fake([_event(1), _ended("succeeded")], answers={"destroy": {"id": JOB, "state": "running"}})

    with open(os.devnull) as nothing:
        monkeypatch.setattr(sys, "stdin", nothing)
        got, _, err, opened = _asked(tmp_path, "destroy", {"names": ["alpha", "beta"]}, destroyed())
    line = "aw destroy alpha beta --confirm alpha,beta"
    assert (got, opened) == (EXITS["refused"], []) and err == printer.said(
        remote.UNTYPED,
        {"line": Line("destroy", {"names": ["alpha", "beta"], "confirm": "alpha,beta"}, host_flag="")}
        | {"controller": CONTROLLER},
    ) + "\n", err
    assert "--confirm=<names>" in err and line in err
    monkeypatch.setattr(ask, "terminal", lambda: 0)
    sent = []
    for typed in ("beta, alpha\n", "alpha\n"):
        monkeypatch.setattr(sys, "stdin", io.StringIO(typed))
        session = destroyed()
        got, _, err, opened = _asked(tmp_path, "destroy", {"names": ["alpha", "beta"]}, session)
        sent.append((got, [given.get("confirm") for method, given in session.calls if method == "destroy"]))
        assert "Type their names to continue:" in err, err
    assert sent == [(EXITS["done"], ["beta, alpha"]), (EXITS["refused"], [])], sent
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    session = destroyed()
    assert _asked(tmp_path, "destroy", {"names": ["alpha"], "confirm": "alpha"}, session)[0] == EXITS["done"]
    assert [given.get("confirm") for method, given in session.calls if method == "destroy"] == ["alpha"]
    assert "--confirm=<names>" in approvals.REFUSALS["confirm.needed"].message


def test_cancel_and_a_followed_log_are_the_job_s_own_calls_and_every_other_verb_is_refused_unasked(
    tmp_path: Path,
) -> None:
    cancelled = Fake([], answers={follow.CANCEL: {"id": JOB, "state": "cancelling", "sent": True}})
    got, out, _, _ = _asked(tmp_path, "cancel", {"job": JOB}, cancelled)
    assert (got, out) == (EXITS["done"], f"Stopping job {JOB} on the controller.\n")
    assert cancelled.calls == [(follow.CANCEL, {"id": JOB})]
    unsent = Fake([], answers={follow.CANCEL: {"id": JOB, "state": "cancelling", "sent": False}})
    got, out, _, _ = _asked(tmp_path, "cancel", {"job": JOB}, unsent)
    said = f"Job {JOB} is set to stop on the controller, but no stop has reached its run yet.\n"
    assert (got, out) == (EXITS["done"], said)
    logged = Fake([_event(1), _ended("succeeded")])
    assert _asked(tmp_path, "logs", {"job": JOB, "follow": True, "save": False}, logged)[0] == EXITS["done"]
    assert logged.calls == [(follow.FOLLOW, {"id": JOB, "after": 0})]
    for verb, values in (("release", {}),):
        got, _, err, opened = _asked(tmp_path, verb, values, Fake([]))
        command = f"aw {verb}"
        assert (got, opened) == (EXITS["refused"], [])
        said = f"error: {command} is not built yet at a client of the controller {CONTROLLER}: nothing was asked of it"
        assert err == said + "\n"
    got, _, err, opened = _asked(tmp_path, "cancel", {}, Fake([]))
    assert (got, opened) == (EXITS["refused"], []) and "aw logs lists them" in err and "not built" not in err


def test_a_refusal_an_unreachable_or_skewed_controller_a_stop_and_a_lost_follow_each_say_one_line(
    tmp_path: Path,
) -> None:
    held = transport.Answered("lock.held", "a lock the request takes is held by another run", {"holder": JOB})
    got, _, err, _ = _asked(tmp_path, "destroy", {"names": ["a"], "confirm": "a"}, Fake([], answers={"destroy": held}))
    assert got == EXITS["refused"]
    assert err == "error: the controller refused aw destroy: a lock the request takes is held by another run" + (
        f" (job {JOB} holds it)\n"
    )
    busy = transport.Answered(api.BUSY, api.ERRORS[api.BUSY].message, {})
    got, _, err, _ = _asked(tmp_path, "deploy", {"names": ["a"]}, Fake([], answers={"deploy": busy}))
    assert (got, err) == (EXITS["refused"], f"error: the controller refused aw deploy: {busy.message}\n")
    assert busy.message.startswith("the controller is busy switching to another release")
    unknown = transport.Answered("method.unknown", "no such method", {})
    got, _, err, _ = _asked(tmp_path, "deploy", {}, Fake([], answers={"deploy": unknown}))
    assert err == f"error: the controller {CONTROLLER}, release 3.1.0, does not run aw deploy: nothing was run\n"
    got, _, err, _ = _asked(tmp_path, "deploy", {}, transport.Lost("Connection refused"))
    facts = {"controller": CONTROLLER, "address": ADDRESS, "why": "Connection refused"}
    assert (got, err) == (EXITS["refused"], transport.UNREACHABLE.format(**facts) + "\n")
    assert _asked(tmp_path, "deploy", {}, transport.Skewed("skewed"))[:3] == (EXITS["refused"], "", "skewed\n")
    answered = {"deploy": {"id": JOB, "state": "running"}}
    twice = Fake([_event(1)], answers=answered, interrupts=(2, 3))
    got, _, err, _ = _asked(tmp_path, "deploy", {}, twice)
    stopped = f"Stopped following job {JOB}: it goes on. Follow it again: aw logs {JOB} --follow"
    assert (got, err.splitlines()[-1], twice.ended) == (EXITS["cancelled"], stopped, True)
    reopened = [Fake([_event(1)], answers=answered), transport.Skewed("skewed")]
    got, _, err, _ = _asked(tmp_path, "deploy", {}, reopened)
    again = f"Job {JOB} goes on on the controller. Follow it again: aw logs {JOB} --follow"
    assert (got, err.splitlines()) == (EXITS["refused"], ["skewed", again])
    odd = {"time": 0, "kind": "st\x1bep\n", "machine": "al\npha", "text": "x", "data": {"k\ney": "v"}}
    drawn = {"jsonrpc": "2.0", "method": follow.EVENT, "params": {"id": JOB, "seq": 1, "event": odd}}
    got, out, _, _ = _asked(tmp_path, "deploy", {}, Fake([drawn, _ended("succeeded")], answers=answered))
    assert got == EXITS["done"] and len(out.splitlines()) == 1 and "\x1b" not in out


APPROVAL = "a" * 32
PAGE = f"https://ctl.example/approvals/{APPROVAL}"
REQUIRED = transport.Answered(control.REQUIRED, "waits for a person", {"approval": APPROVAL, "link": PAGE})
PENDING = {"approval": APPROVAL, "state": "pending", "link": PAGE}
GIVEN = {"approval": APPROVAL, "state": "approved", "job_id": JOB, "job_state": "running"}


def test_a_start_that_waits_for_an_approval_says_it_opens_its_page_and_follows_its_job_once_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """approvals_cli page: a destroy the controller answers approval.required says the approval's ID and its link,
    opens that page in this computer's browser, reads the approval until a person gives it and follows the job it
    admitted, its connection opened again up to three times in a row between reads; or stops, saying so, where it
    expires, is spent, a Ctrl-C comes or the connection does not come back."""
    monkeypatch.setattr(control, "POLL", 0.0)
    opened: list[str] = []

    def browse(link: str) -> bool:
        opened.append(link)
        return True

    session = Fake([_event(1), _ended("succeeded")], answers={"destroy": REQUIRED, "approval.read": [PENDING, GIVEN]})
    got, out, err, _ = _asked(tmp_path, "destroy", {"names": ["alpha"], "confirm": "alpha"}, session, browse)
    assert got == EXITS["done"] and out == "step: step 1\n" and opened == [PAGE]
    assert err.splitlines()[0] == control.OPENED.format(approval=APPROVAL, controller=CONTROLLER, link=PAGE)
    assert [method for method, _ in session.calls] == ["destroy", "approval.read", "approval.read", follow.FOLLOW]
    gone = transport.Lost("gone")
    flaky = [gone] * (follow.TRIES - 1) + [PENDING] + [gone] * (follow.TRIES - 1) + [GIVEN]
    session = Fake([_event(1), _ended("succeeded")], answers={"destroy": REQUIRED, "approval.read": flaky})
    got, out, _, opened_again = _asked(tmp_path, "destroy", {"names": ["alpha"], "confirm": "alpha"}, session)
    assert (got, out, len(opened_again)) == (EXITS["done"], "step: step 1\n", 1 + 2 * (follow.TRIES - 1))
    named = {"approval": APPROVAL, "controller": CONTROLLER}
    lost = Fake([], answers={"destroy": REQUIRED, "approval.read": transport.Lost("gone")})
    for answers, status, last in (
        (KeyboardInterrupt(), EXITS["cancelled"], remote.UNWAITED),
        (transport.Answered(control.UNKNOWN_APPROVAL, "no pending approval", {}), EXITS["refused"], control.EXPIRED),
        ({**GIVEN, "refused": remote.SPENT_CODE}, EXITS["refused"], remote.SPENT),
        ({"approval": APPROVAL, "state": "refused"}, EXITS["refused"], control.REFUSED_APPROVAL),
        (None, EXITS["failed"], remote.WAIT_LOST),
    ):
        stopped = lost if answers is None else Fake([], answers={"destroy": REQUIRED, "approval.read": answers})
        got, out, err, _ = _asked(tmp_path, "destroy", {"names": ["alpha"], "confirm": "alpha"}, stopped)
        line = printer.said(last, {**named, "list": Line("logs", host_flag=""), "why": "gone"})
        assert (got, out, err.splitlines()[-1]) == (status, "", line)
        assert err.splitlines()[0] == control.LINKED.format(link=PAGE, **named)


def test_a_detached_run_s_approval_wait_ends_at_its_cancel_saying_the_approval_still_waits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 720's L1 (card L44d): a detached run's ask whose start waits for an approval reads it no more once the
    run's stopping is set (its cancel), saying the approval still waits there: cancelled, no job followed."""
    monkeypatch.setattr(control, "POLL", 0.0)
    stopping = threading.Event()
    stopping.set()
    session = Fake([], answers={"deploy": REQUIRED, "approval.read": [PENDING, GIVEN]})
    got, out, err, _ = _asked(tmp_path, "deploy", {"names": ["pi"]}, session, stopping=stopping, detached_run=True)
    named = {"approval": APPROVAL, "controller": CONTROLLER, "list": Line("logs", host_flag="")}
    assert (got, out) == (EXITS["cancelled"], "") and err.splitlines()[-1] == printer.said(remote.UNWAITED, named), err
    assert [method for method, _ in session.calls] == ["deploy"]


def test_a_start_whose_answer_is_lost_or_interrupted_is_asked_again_with_its_request_id_and_followed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 534's finding 1: once the start is written, a drop or a first Ctrl-C before its answer reopens and asks
    again with the same request_id (the service's repeat answers the same job), then follows, the Ctrl-C as the
    ladder's first rung; "Nothing was asked of it" only where the connection never opened."""
    monkeypatch.setattr(follow, "BACKOFF", 0.0)
    started = {"id": JOB, "state": "running"}
    first = Fake([], answers={"deploy": transport.Lost("Connection closed by remote host")})
    second = Fake([_event(1), _ended("succeeded")], answers={"deploy": started})
    got, out, err, opened = _asked(tmp_path, "deploy", {"names": ["alpha"]}, [first, second])
    assert (got, out, err, len(opened)) == (EXITS["done"], "step: step 1\n", "", 2)
    asked = [params[remote.REQUEST_ID] for _, params in first.calls + second.calls if remote.REQUEST_ID in params]
    assert len(asked) == 2 and asked[0] == asked[1] and first.ended
    interrupted = Fake([], answers={"deploy": KeyboardInterrupt()})
    then = Fake([_event(1), _ended("cancelled")], answers={"deploy": started, follow.CANCEL: {"sent": True}})
    got, _, err, _ = _asked(tmp_path, "deploy", {"names": ["alpha"]}, [interrupted, then])
    assert got == EXITS["cancelled"] and [m for m, _ in then.calls] == ["deploy", follow.FOLLOW, follow.CANCEL]
    assert err == follow.CANCELLING.format(job=JOB) + "\n"
    assert interrupted.calls[0][1][remote.REQUEST_ID] == then.calls[0][1][remote.REQUEST_ID]
    lost = Fake([], answers={"destroy": transport.Lost("gone")})
    got, _, err, opened = _asked(tmp_path, "destroy", {"names": ["alpha"], "confirm": "alpha"}, [lost])
    assert len(opened) == follow.TRIES + 1
    assert got == EXITS["failed"] and "Nothing was asked" not in err
    assert err == (
        "error: the connection to the controller ended after aw destroy was asked of it (no more sessions): it may run"
        " there, and its job is not known here\n"
    )
    twice = [Fake([], answers={"deploy": KeyboardInterrupt()}), Fake([], answers={"deploy": KeyboardInterrupt()})]
    got, _, err, _ = _asked(tmp_path, "deploy", {"names": ["alpha"]}, twice)
    assert got == EXITS["cancelled"]
    assert err == "Stopped: aw deploy was asked of the controller and may run there; its job is not known here\n"
    got, _, err, opened = _asked(tmp_path, "deploy", {"names": ["alpha"]}, KeyboardInterrupt())
    said = "Stopped before aw deploy was asked of the controller: nothing was asked of it\n"
    assert (got, err, len(opened)) == (EXITS["cancelled"], said, 1)


NOT_ADMITTED = transport.Answered("method.not_admitted", "the caller may not ask this", {})


def test_a_connection_refused_at_hello_is_the_connection_s_end_never_the_verb_s_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 540's finding 2: the service refuses a device it does not admit with an error of no request's (id null)
    at hello. connect makes it the connection's own Lost: the first connect says nothing was asked (1), a start's reopen
    that it was asked and may run (2), a follow's reopen that it goes on, with the follow line (2); a start's reopen of
    another schema says so in its own sentence (2)."""
    monkeypatch.setattr(follow, "BACKOFF", 0.0)
    error = {"code": -32001, "message": NOT_ADMITTED.message, "data": {"code": NOT_ADMITTED.code}}
    piped = Piped([{"jsonrpc": "2.0", "id": None, "error": error}])
    with pytest.raises(transport.Lost) as lost:
        transport.connect(_controller(tmp_path), tmp_path, start=lambda line, **named: piped)
    why = "it refused this connection (method.not_admitted: the caller may not ask this)"
    assert lost.value.why == why
    refused = transport.refused(NOT_ADMITTED)
    got, _, err, _ = _asked(tmp_path, "deploy", {"names": ["alpha"]}, [refused])
    facts = {"controller": CONTROLLER, "address": ADDRESS, "why": why}
    assert (got, err) == (EXITS["refused"], transport.UNREACHABLE.format(**facts) + "\n")
    dropped = Fake([], answers={"deploy": transport.Lost("Connection closed by remote host")})
    got, _, err, _ = _asked(tmp_path, "deploy", {"names": ["alpha"]}, [dropped, refused])
    assert got == EXITS["failed"] and err.startswith("error: the connection to the controller ended after aw deploy")
    assert err.endswith("it may run there, and its job is not known here\n")
    running = Fake([_event(1)], answers={"deploy": {"id": JOB, "state": "running"}})
    got, out, err, _ = _asked(tmp_path, "deploy", {"names": ["alpha"]}, [running, refused, refused, refused, refused])
    assert (got, out) == (EXITS["failed"], "step: step 1\n")
    assert err == (
        f"error: the connection to the controller ended while following job {JOB} ({why}): it goes on. Follow it"
        f" again: aw logs {JOB} --follow\n"
    )
    dropped = Fake([], answers={"deploy": transport.Lost("Connection closed by remote host")})
    got, _, err, _ = _asked(tmp_path, "deploy", {"names": ["alpha"]}, [dropped, transport.Skewed("error: skewed")])
    assert (got, err.splitlines()) == (
        EXITS["failed"],
        [
            "error: skewed",
            "error: aw deploy was asked of the controller before its release changed, and may run there; its job is"
            " not known here",
        ],
    )


def test_a_cancel_a_detached_start_and_a_start_never_written_each_say_what_happened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 540's lows: a first Ctrl-C's job.cancel lost at a drop is sent again after the reopen; a first Ctrl-C
    during a --detach start cancels; aw cancel <job> lost says so of the stop; a start no write of which reached ssh is
    never asked afresh after a Ctrl-C (nothing asked, 130), and its spent tries say the controller was not reached."""
    monkeypatch.setattr(follow, "BACKOFF", 0.0)
    started = {"id": JOB, "state": "running"}
    cut = Fake([_event(1), _event(2)], answers={"deploy": started, follow.CANCEL: transport.Lost("dropped")})
    cut.interrupts = {2}
    after = Fake([_event(2), _ended("cancelled")])
    got, _, err, _ = _asked(tmp_path, "deploy", {"names": ["alpha"]}, [cut, after])
    assert got == EXITS["cancelled"] and [method for method, _ in after.calls] == [follow.FOLLOW, follow.CANCEL]
    assert err == follow.CANCELLING.format(job=JOB) + "\n"
    interrupted = Fake([], answers={"deploy": KeyboardInterrupt()})
    then = Fake([], answers={"deploy": started})
    got, out, err, _ = _asked(tmp_path, "deploy", {"names": ["alpha"]}, [interrupted, then], detach=True)
    assert [method for method, _ in then.calls] == ["deploy", follow.CANCEL] and got == EXITS["cancelled"]
    assert err == f"Stopping job {JOB} on the controller.\n" and out.startswith(f"Job {JOB} runs on the controller")
    lost = Fake([], answers={follow.CANCEL: transport.Lost("gone")})
    got, out, err, _ = _asked(tmp_path, "cancel", {"job": JOB}, [lost])
    assert (got, out) == (EXITS["failed"], "")
    assert err == (
        f"error: the connection to the controller ended while the stop of job {JOB} was asked (gone): whether it was"
        f" asked is not known here. Follow it: aw logs {JOB} --follow\n"
    )
    broken = Fake([], sends={"deploy": transport.Lost("Broken pipe")})
    fresh = Fake([_event(1), _ended("cancelled")], answers={"deploy": started})
    got, _, err, opened = _asked(tmp_path, "deploy", {"names": ["alpha"]}, [broken, KeyboardInterrupt(), fresh])
    said = "Stopped before aw deploy was asked of the controller: nothing was asked of it\n"
    assert (got, err, len(opened), fresh.calls) == (EXITS["cancelled"], said, 2, [])
    never = [Fake([], sends={"deploy": transport.Lost("Broken pipe")}) for _ in range(follow.TRIES + 1)]
    got, _, err, _ = _asked(tmp_path, "deploy", {"names": ["alpha"]}, never)
    facts = {"controller": CONTROLLER, "address": ADDRESS, "why": "Broken pipe"}
    assert (got, err) == (EXITS["refused"], transport.UNREACHABLE.format(**facts) + "\n")


# ---------------------------------------------------------------- through a stand-in ssh ----

STAND_IN = """
import json, os, sys, time
here = os.path.dirname(os.path.realpath(__file__))
argv = sys.argv[1:]
with open(os.path.join(here, "calls"), "a") as log:
    log.write(json.dumps(argv) + "\\n")
mode = open(os.path.join(here, "mode")).read().strip()
path = [word.split("=", 1)[1].strip('"') for word in argv if word.startswith("ControlPath=")][0]
if "-O" in argv:
    if os.path.exists(path):
        if open(path).read() == "live":
            sys.exit(0)
        sys.stderr.write("Control socket connect(%%s): Connection refused\\n" %% path)
        sys.exit(255)
    if mode == "race":
        open(path, "w").write("live")
    sys.stderr.write("Control socket connect(%%s): No such file or directory\\n" %% path)
    sys.exit(255)
if "-N" in argv:
    if os.path.exists(path):
        open(os.path.join(here, "plain.pid"), "w").write(str(os.getpid()))
        sys.stderr.write("ControlSocket %%s already exists, disabling multiplexing\\n" %% path)
        sys.stderr.flush()
        time.sleep(30)
    open(path, "w").write("live")
    sys.exit(0)
counted = os.path.join(here, "sessions")
n = int(open(counted).read()) + 1 if os.path.exists(counted) else 1
open(counted, "w").write(str(n))
def say(message):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", **message}) + "\\n")
    sys.stdout.flush()
for line in sys.stdin:
    asked = json.loads(line)
    ident, method, params = asked["id"], asked["method"], asked["params"]
    if method == "hello":
        schema = 99 if mode == "skew" else 1
        say({"id": ident, "result": {"release": "3.1.0", "schema": schema, "extensions": ["job.cancel"]}})
    elif method == "deploy":
        say({"id": ident, "result": {"id": "%(job)s", "state": "running"}})
    elif method == "job.follow":
        say({"id": ident, "result": {"id": params["id"], "after": params["after"]}})
        for seq in range(params["after"] + 1, 4):
            event = {"time": 0, "kind": "step", "machine": None, "text": "step %%d" %% seq, "data": {}}
            say({"method": "job.event", "params": {"id": params["id"], "seq": seq, "event": event}})
            if mode == "drop" and n == 1 and seq == 2:
                sys.stderr.write("Connection closed by remote host\\n")
                sys.exit(255)
        say({"method": "job.ended", "params": {"id": params["id"], "state": "succeeded"}})
    elif method == "secret.replace":
        say({"id": ident, "result": {"approval": "a" * 32, "name": params["name"]}})
    elif method == "secret.put":
        import hashlib
        digest = hashlib.sha256(params["value"].encode()).hexdigest()
        open(os.path.join(here, "put"), "w").write(digest + " " + params["name"])
        say({"id": ident, "result": {"version": 1}})
"""


@pytest.fixture
def stand_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, engine_guard: Guard | None
) -> Iterator[tuple[Path, Path]]:
    """A stand-in ssh first on PATH, and a control directory short enough for a socket's path."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (tmp_path / "state").mkdir()
    program = bin_ / transport.SSH
    program.write_text(f"#!{sys.executable} -I\n" + STAND_IN % {"job": JOB})
    program.chmod(0o755)
    if engine_guard is None:
        monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ.get('PATH', '')}")
    else:
        engine_guard.first_on_path(bin_)
    monkeypatch.setattr(follow, "BACKOFF", 0.01)
    control_dir = Path(tempfile.mkdtemp(prefix="cp", dir="/tmp"))
    try:
        yield bin_, control_dir
    finally:
        shutil.rmtree(control_dir)


def _calls(bin_: Path) -> list[list[str]]:
    return [json.loads(line) for line in (bin_ / "calls").read_text().splitlines()]


@pytest.mark.parametrize("mode", ["ok", "drop", "skew", "stale", "race", "unmade"])
def test_through_ssh_a_master_is_opened_once_hello_comes_first_and_a_job_is_followed_by_number(
    tmp_path: Path, stand_in: tuple[Path, Path], mode: str
) -> None:
    """ok: the master opened after a failed check, one session, the job followed to its end. drop: the session ends
    with 255 after two events, a second is opened on the master and followed from the second, nothing drawn twice.
    skew: a controller of another schema refused at hello, nothing asked. stale: a socket nothing listens at removed
    before the open. race: another call's master made meanwhile taken, this open's plain connection ended. unmade: the
    control directory made 0700 (review 534's finding 2)."""
    bin_, control_dir = stand_in
    (bin_ / "mode").write_text(mode)
    out, err = io.StringIO(), io.StringIO()
    controller = _keyed(tmp_path / "state" / "controller")
    shared = transport.socket(controller, control_dir)
    assert shared is not None
    if mode == "stale":
        shared.write_text("dead")
    if mode == "unmade":
        shutil.rmtree(control_dir)
    named = {"names": ["alpha"]}
    began = time.monotonic()
    status = remote.asked(controller, control_dir, VERBS["deploy"], RUN, named, out=out, err=err)
    took = time.monotonic() - began
    calls = _calls(bin_)
    masters = [call for call in calls if "-N" in call]
    assert all(call[:3] == ["-F", "none", "-T"] for call in calls)
    assert calls[0][-3:] == ["-O", "check", f"aw-bridge@{ADDRESS}"]
    assert len(masters) == 1 and masters[0][-3:] == ["-N", "-f", f"aw-bridge@{ADDRESS}"]
    assert shared.read_text() == "live" and stat.S_IMODE(control_dir.stat().st_mode) == 0o700
    if mode == "race":
        plain = int((bin_ / "plain.pid").read_text())
        with pytest.raises(ProcessLookupError):
            os.kill(plain, 0)
        assert took < transport.OPEN_MOST / 3
    assert "ControlMaster=yes" in masters[0] and "ControlPersist=60" in masters[0]
    sessions = [call for call in calls if call[-1] == transport.API]
    assert all(call[-2] == f"aw-bridge@{ADDRESS}" and "ControlMaster=no" in call for call in sessions)
    if mode == "skew":
        assert (status, out.getvalue(), len(sessions)) == (EXITS["refused"], "", 1)
        skewed = f"error: the controller {CONTROLLER} runs release 3.1.0, whose API is schema 99"
        assert err.getvalue().startswith(skewed)
        return
    assert (status, err.getvalue()) == (EXITS["done"], "")
    assert out.getvalue() == "step: step 1\nstep: step 2\nstep: step 3\n"
    assert len(sessions) == (2 if mode == "drop" else 1)


def test_through_ssh_a_secret_put_is_on_the_input_channel_s_standard_input_alone(
    tmp_path: Path, stand_in: tuple[Path, Path]
) -> None:
    """Card L21h: vault <name> at a client sends secret.put on the bridge's input channel, opened on the master, after
    its entry's approval is spent on the API's (card L21j); the value is on no ssh's command line, in no file the run
    leaves, and said on neither stream."""
    from claude_vm.control.client import vault

    bin_, control_dir = stand_in
    (bin_ / "mode").write_text("ok")
    value = "tskey-api-" + "Sq7" * 10
    out, err = io.StringIO(), io.StringIO()
    controller = _keyed(tmp_path / "state" / "controller")
    named = {"name": "tailscale_api_token"}
    status = vault.asked(controller, control_dir, named, read=lambda _: value, out=out, err=err)
    assert (status, err.getvalue()) == (EXITS["done"], "") and value not in out.getvalue()
    calls = _calls(bin_)
    assert [call[-1] for call in calls if "ControlMaster=no" in call] == ["api", "input"]
    assert not any(value in word for call in calls for word in call)
    assert (bin_ / "put").read_text() == f"{hashlib.sha256(value.encode()).hexdigest()} tailscale_api_token"
    left = [path for root in (tmp_path, control_dir) for path in root.rglob("*") if path.is_file()]
    assert left and not any(value.encode() in path.read_bytes() for path in left)


def test_a_control_directory_others_may_write_in_is_refused_and_nothing_is_run(
    tmp_path: Path, stand_in: tuple[Path, Path]
) -> None:
    """engine.md's Unsafe rule, kept by the client's master (connections._owned): nothing is started."""
    bin_, control_dir = stand_in
    (bin_ / "mode").write_text("ok")
    control_dir.chmod(0o770)
    with pytest.raises(transport.Lost) as lost:
        transport.master(_keyed(tmp_path / "state" / "controller"), control_dir)
    assert "may be written in by its group or others" in lost.value.why and not (bin_ / "calls").exists()


def test_a_master_s_open_waits_for_another_call_s_and_takes_its_master(
    tmp_path: Path, stand_in: tuple[Path, Path]
) -> None:
    """Two calls at once share one master: the second's open waits on the base's short lock on the socket, then finds
    the first's by -O check and opens none (the real sshd's probe D left two connections without it)."""
    bin_, control_dir = stand_in
    (bin_ / "mode").write_text("ok")
    controller = _keyed(tmp_path / "state" / "controller")
    shared = transport.socket(controller, control_dir)
    assert shared is not None
    waiting = threading.Thread(target=transport.master, args=(controller, control_dir))
    with locks.short(tmp_path / "state", shared):
        waiting.start()
        time.sleep(0.5)
        assert waiting.is_alive() and not (bin_ / "calls").exists()
        shared.write_text("live")
    waiting.join(10)
    assert not waiting.is_alive() and [call[-2:] for call in _calls(bin_)] == [["check", f"aw-bridge@{ADDRESS}"]]


class Piped:
    """A session's ssh stood in: what it wrote, read from a pipe; ended already."""

    def __init__(self, lines: list[dict[str, object]]) -> None:
        read, write = os.pipe()
        os.write(write, b"".join(json.dumps(line).encode() + b"\n" for line in lines))
        os.close(write)
        self.pid = 0
        self.stdin = io.BytesIO()
        self.stdout = open(read, "rb", buffering=0)

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def poll(self) -> int | None:
        return 0


def _answer(ident: int, **said: object) -> dict[str, object]:
    return {"jsonrpc": "2.0", "id": ident, **said}


def test_a_session_passes_over_an_answer_given_up_on_and_keeps_a_line_whose_parse_was_interrupted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review 534's finding 6: a follow given up on at a Ctrl-C is answered later, between the cancel's answer and the
    events; its answer is passed over (its error raised), and a line whose parse a Ctrl-C ended is read again."""
    lines = [_answer(1, result={"id": JOB}), _event(1), _answer(2, result={"sent": True}), _event(2)]
    session = transport.Session(Piped(lines), tempfile.TemporaryFile())
    session.send(follow.FOLLOW, {"id": JOB, "after": 0})
    assert session.call(follow.CANCEL, {"id": JOB}) == {"sent": True}
    assert session.notice() == _event(1)
    real, broken = json.loads, [True]

    def loads(text: object) -> object:
        if broken.pop() if broken else False:
            raise KeyboardInterrupt
        return real(text)

    monkeypatch.setattr(transport.json, "loads", loads)
    with pytest.raises(KeyboardInterrupt):
        session.notice()
    assert session.notice() == _event(2)
    refused = {"code": -32001, "message": "a job this connection follows already", "data": {"code": "job.unknown"}}
    errs = transport.Session(Piped([_answer(1, error=refused), _answer(2, result={})]), tempfile.TemporaryFile())
    errs.send(follow.FOLLOW, {"id": JOB, "after": 0})
    with pytest.raises(transport.Answered) as answered:
        errs.call(follow.CANCEL, {"id": JOB})
    assert answered.value.code == "job.unknown"


def test_an_answer_no_request_asked_for_ends_the_session() -> None:
    """Review 540's low: an answer whose ID is neither the one waited for nor one given up on is never taken for it."""
    stray = transport.Session(Piped([_answer(7, result={"id": "f" * 16})]), tempfile.TemporaryFile())
    with pytest.raises(transport.Lost, match="no request asked for"):
        stray.call("deploy", {})


def test_a_stop_ends_the_session_s_ssh_at_once_even_one_that_takes_no_term(monkeypatch: pytest.MonkeyPatch) -> None:
    """Review 534's finding 8: after the second Ctrl-C the ssh's group is asked to stop and killed past END_MOST."""
    monkeypatch.setattr(transport, "END_MOST", 0.05)
    deaf = "import signal, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\nprint(1, flush=True)\ntime.sleep(60)\n"
    child = subprocess.Popen(
        [sys.executable, "-I", "-c", deaf], stdin=subprocess.PIPE, stdout=subprocess.PIPE, process_group=0
    )
    assert child.stdout is not None and child.stdout.readline() == b"1\n"
    ending = threading.Thread(target=transport.Session(child, tempfile.TemporaryFile()).end, daemon=True)
    ending.start()
    ending.join(transport.END_MOST + 2)
    ended = not ending.is_alive()
    if not ended:
        os.killpg(child.pid, signal.SIGKILL)
    assert ended and child.returncode == -signal.SIGKILL


def test_hello_s_release_is_kept_to_one_short_line() -> None:
    """A controller's release is said in sentences: hello's is kept to one line of at most 64 characters."""
    told = {"release": "3.1.0\x1b[2J\n" + "x" * 200, "schema": transport.api.SCHEMA, "extensions": []}
    session = transport.Session(Piped([_answer(1, result=told)]), tempfile.TemporaryFile())
    hello = session.greet(_controller(Path("/nonexistent")))
    assert len(hello.release) <= 64 and "\n" not in hello.release and "\x1b" not in hello.release


def test_the_client_imports_nothing_the_add_on_s_group_brings() -> None:
    """cli/dispatch.py loads control/client/remote.py by name, so it runs in a release with no group control: its
    imports, all the way down, take none of the group's packages (tests/unit/test_aw_guards.py's ADD_ON), nor do those
    a deploy's repair offer loads when it runs (client/repair.py, card L82), which load no service module more."""
    code = (
        "import sys\n"
        f"sys.path.insert(0, {str(REPO / 'lib')!r})\n"
        "for name in ('fido2', 'segno', 'starlette', 'uvicorn', 'pydantic'):\n"
        "    sys.modules[name] = None\n"
        "import claude_vm.control.client.remote, claude_vm.control.client.follow, claude_vm.control.client.status\n"
        "import claude_vm.control.client.vault, claude_vm.control.client.hosts, claude_vm.control.client.released\n"
        "served = {name for name in sys.modules if name.startswith('claude_vm.control.service.')}\n"
        "import claude_vm.control.client.repair, claude_vm.control.client.settings, claude_vm.engine.deploy\n"
        "import claude_vm.engine.init_api, claude_vm.fleet.opened\n"
        "assert {name for name in sys.modules if name.startswith('claude_vm.control.service.')} == served\n"
        "import claude_vm.status.model, claude_vm.status.hosts, claude_vm.status.engine, claude_vm.tui.status\n"
        "import claude_vm.cli.status_inputs\n"
    )
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr


def test_a_verb_naming_no_vm_is_asked_of_the_controller_in_values_its_operation_takes() -> None:
    """Card L43's third round (the sitting's block 3, L21): habits.names gives a verb of plural VM names typed with none
    its own default_vm, which no operation takes, so remote.sent leaves it out and the controller's job reads no names
    as a computer's handler does (a deploy the default VM, a configure every VM; a destroy refused unnamed); the values
    pass the service's one decode for each job verb's operation, named or not (in this process)."""
    from claude_vm.cli import habits
    from claude_vm.control.job import verbs
    from claude_vm.control.service import jobs

    class Made:
        def operation(self, method: str, verb: str, plan: object, own: Mapping[str, api.Own]) -> api.Operation:
            async def echo(given: Mapping[str, object], caller: api.Caller) -> object:
                return dict(given)

            return api.Operation(method, verb, echo, own={**own, jobs.REQUEST_ID: api.Own("value")})

    async def hosts() -> list[str]:
        return ["lab"]

    asked = {
        "deploy": ({}, {"only": "configure"}, {"only": "provision"}, {"check": True}, {"only": "ssh-config"}),
        "destroy": ({},),
    }
    assert set(asked) == remote.JOBS
    for name, forms in asked.items():
        verb = VERBS[name]
        assert verb.words is not None and verb.words.plural and verb.words.pattern == habits.VM_NAMES
        operation = verbs.operation(Made(), hosts, name)  # type: ignore[arg-type]
        for form in (*forms, {"names": ["alpha"]}):
            values, _ = habits.names(verb, dict(form))
            sent = remote.sent(verb, RUN, values, offered=name == "deploy")
            decoded = api._decode(operation, {**sent, remote.REQUEST_ID: "0" * 32})
            assert decoded.get("names") == form.get("names"), (name, form, decoded)
            assert "default_vm" not in sent and ("names" in sent) is ("names" in form), (name, form, sent)


# ------------------------------------------------- every option of every client verb ----

# test: what each verb a client asks of its controller is typed with, before an option of it: the words it needs.
# control's and mcp's options at a client, the controller's administration and an agent device's enrolment, are each
# held by their own files (test_control_controller.py, test_control_agents.py).
TYPED = {
    "deploy": ["alpha"], "destroy": ["alpha", "--confirm", "alpha"], "login": ["alpha"], "logs": ["3f9a0c1e7b2d4a68"],
    "vault": ["github_token"], "host": ["pve"], "settings": ["github_auth"], "status": [],
}  # fmt: skip
# test: an option given with none of its verb's words, or with words beside it, to be taken at all; a value of its own.
ALONE = {
    ("host", "json"), ("host", "for_"), ("host", "host"), ("vault", "list"), ("vault", "rotate"), ("settings", "all"),
    ("settings", "changed"), ("settings", "json"),
}  # fmt: skip
BESIDE = {("logs", "save"): ["--follow"], ("host", "for_"): ["--json"], ("host", "host"): ["--json"]}
VALUE = {("destroy", "confirm"): "alpha", ("settings", "value"): "true", ("host", "for_"): "alpha"}
# test: the controller's answer a verb is given where an option shows only in how the answer is said.
# A job's verb is answered held, so the run ends once it has asked, never following a job.
HELD = transport.Answered("lock.held", "a lock the request takes is held by another run", {"holder": JOB})
ANSWERS: dict[str, dict[str, object]] = {
    "vault": {"vault": {"secrets": [], "hosts": []}}, "deploy": {"deploy": HELD}, "destroy": {"destroy": HELD},
}  # fmt: skip
# test: the options a client refuses by design, each saying so, nothing asked: card L92 found login's --only among
# them, refused at once as "not built yet", as the handler read it by another name than its field.
REFUSED = {
    ("login", "host"), ("login", "take_over"), ("login", "set"), ("login", "detach"), ("settings", "host"),
    ("vault", "host"), ("vault", "remove"), ("vault", "rotate"), ("host", "remove"), ("host", "json"), ("host", "for_"),
    ("host", "host"),
}  # fmt: skip


def _client_options() -> list[tuple[str, str]]:
    from claude_vm.schema import check

    return [
        (name, option.long)
        for name in sorted(TYPED)
        for option in check.options_of(VERBS[name])
        if option.long is not None and option.help is not None
    ]


@pytest.mark.parametrize(("verb", "spelled"), _client_options())
def test_every_option_of_every_client_verb_typed_changes_what_its_controller_is_asked_or_is_refused_by_design(
    tmp_path: Path, verb: str, spelled: str
) -> None:
    """Card L92, found live at L43's sitting: `aw login <vm> --only github` at a client was refused at once as not built
    yet, as the handler read --only by another name than the field the parser hands it by. Each option of each verb a
    client asks of its controller, typed through the real parser (parse.read) and asked through remote.asked of a
    session stood in: the run with it differs from the run without it, in what the controller is asked or what is
    said, and is no "not built yet"; or it is one of REFUSED, refused by design, saying so, and nothing asked."""
    from claude_vm.cli import parse
    from claude_vm.schema import check
    from claude_vm.schema.patterns import PATTERNS

    [option] = [each for each in check.options_of(VERBS[verb]) if each.long == spelled]
    key = (verb, option.field)
    example = VALUE.get(key) or option.example or (PATTERNS[option.pattern].examples[0] if option.pattern else "")
    given = [f"--{spelled}", example] if option.kind in ("value", "repeatable") else [f"--{spelled}"]
    words = [*([] if key in ALONE else TYPED[verb]), *BESIDE.get(key, [])]
    if key == ("destroy", "confirm"):
        words = ["alpha"]
    values = parse.read([verb, *words, *given]).values
    assert values.get(option.field) is not None, values
    without = {name: value for name, value in values.items() if name != option.field}
    ran = []
    for each in (values, without):
        session = Fake([], answers=ANSWERS.get(verb, {}))
        status, out, err, _ = _asked(tmp_path, verb, each, session)
        ran.append((status, out, err, session.calls))
    (status, _, err, calls), unchanged = ran
    if key in REFUSED:
        assert status == EXITS["refused"] and not calls, (status, err)
        assert f"--{spelled}" in err or "controller" in err, err
    else:
        assert "is not built yet" not in err and ran[0] != unchanged, (status, err, calls)
