"""The command line as a controller's client, lib/claude_vm/control/client/ and the switch in
lib/claude_vm/cli/dispatch.py (docs/architecture/engine/11-control.md §16.11, card L21).

Where the fleet's record names a controller, every verb but init and install is asked of it: a job's verb as its method
with a fresh request_id, followed by sequence number to its end and exiting as the run would at a computer; cancel as
job.cancel; logs <job> --follow as job.follow. The client reaches the controller by its state folder, the account's
alone, over one ssh connection with a fixed option list ahead of the person's config (the keepalives X10 asked for
among them), one session a call, hello first. A connection that ends is opened again and followed from the last number
drawn; the first Ctrl-C sends job.cancel and keeps following, the second stops following.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest
from aw_kit import Guard

from claude_vm.cli import dispatch
from claude_vm.control.client import follow, remote, state, transport
from claude_vm.fleet import record
from claude_vm.schema.words import EXITS, VERBS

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
    """A session stood in, in this process: each call recorded and answered from answers (an exception raised), each
    notice the next of notices, a Ctrl-C at each count in interrupts, and Lost once notices run out."""

    def __init__(
        self,
        notices: list[dict[str, object]],
        answers: Mapping[str, object] | None = None,
        interrupts: tuple[int, ...] = (),
        extensions: tuple[str, ...] = (follow.CANCEL,),
    ) -> None:
        self.hello = transport.Hello("3.1.0", 1, frozenset(extensions))
        self.notices = list(notices)
        self.answers = dict(answers or {})
        self.interrupts = set(interrupts)
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.asked = 0
        self.closed = False

    def call(self, method: str, params: Mapping[str, object]) -> object:
        self.calls.append((method, dict(params)))
        answer = self.answers.get(method, {})
        if isinstance(answer, Exception):
            raise answer
        return answer

    def notice(self) -> dict[str, object]:
        self.asked += 1
        if self.asked in self.interrupts:
            raise KeyboardInterrupt
        if not self.notices:
            raise transport.Lost("the stand-in ended")
        return self.notices.pop(0)

    def close(self) -> None:
        self.closed = True


def _controller(folder: Path) -> state.Controller:
    return state.Controller(CONTROLLER, ADDRESS, "laptop1", folder)


# ---------------------------------------------------------------- the transport's options ----


def test_every_ssh_to_the_controller_carries_the_fixed_options_first_and_the_keepalives_x10_asked_for(
    tmp_path: Path,
) -> None:
    controller = _controller(tmp_path)
    words = transport.options(controller, Path("/tmp/cp"))
    pairs = dict(word.split("=", 1) for word in words[2::2])
    assert words[0] == "-T" and words[1::2][1:] == ["-o"] * (len(words[2::2]) - 1)
    assert pairs == {
        "BatchMode": "yes",
        "IdentitiesOnly": "yes",
        "IdentityFile": str(tmp_path / state.KEY),
        "IdentityAgent": "none",
        "StrictHostKeyChecking": "yes",
        "UserKnownHostsFile": str(tmp_path / state.KNOWN_HOSTS),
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
        "ControlPath": "/tmp/cp/%C",
    }
    assert transport.destination(controller) == f"aw-bridge@{ADDRESS}"
    assert transport.options(controller, Path("/" + "x" * 60))[-1] == "ControlPath=none"


# ---------------------------------------------------------------- the state folder ----


def _folder(tmp_path: Path, **said: object) -> Path:
    folder = tmp_path / state.FOLDER
    folder.mkdir(mode=0o700)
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
    folder = _folder(tmp_path, **said)
    if change == "missing":
        shutil.rmtree(folder)
    elif change == "open":
        folder.chmod(0o750)
    elif change == "key":
        (folder / state.KEY).chmod(0o644)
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


def test_with_a_controller_s_record_every_verb_but_init_and_install_is_asked_of_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controlled = record.FleetRecord(record.CONTROLLED, FLEET, dict(record.KNOWN), CONTROLLER)
    alone = record.FleetRecord(record.FORMAT, FLEET, dict(record.KNOWN))
    asked = sorted(name for name, verb in VERBS.items() if dispatch.controlled(controlled, verb))
    assert asked == sorted(set(VERBS) - {"init", "install"})
    assert not any(dispatch.controlled(found, verb) for found in (alone, None) for verb in VERBS.values())
    loaded: list[tuple[str, tuple[object, ...]]] = []

    def load(handler: str) -> object:
        return lambda *given, **named: loaded.append((handler, given)) or 7

    monkeypatch.setattr(dispatch, "_home", lambda root, environ: types.SimpleNamespace())
    monkeypatch.setattr(dispatch, "_fleet", lambda *given, **named: None)
    monkeypatch.setattr(dispatch, "_held", lambda home, verb: controlled)
    monkeypatch.setattr(dispatch, "_load", load)
    assert dispatch.dispatch(REPO, VERBS["deploy"], RUN, {"names": ["alpha"]}, environ={}) == 7
    assert dispatch.dispatch(REPO, VERBS["init"], RUN, {}, environ={}) == 7
    assert [handler for handler, _ in loaded] == [dispatch.CLIENT, VERBS["init"].handler]
    assert loaded[0][1][1:] == (controlled, VERBS["deploy"], RUN, {"names": ["alpha"]})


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
    assert ended == follow.Followed("cancelled", 2) and drawn == ["step 1", "step 2"]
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


# ---------------------------------------------------------------- a verb at a client ----


def _asked(
    tmp_path: Path, verb: str, values: Mapping[str, object], session: Fake | Exception, **run: object
) -> tuple[int, str, str, list[int]]:
    out, err, opened = io.StringIO(), io.StringIO(), []

    def connect(controller: state.Controller, folder: Path) -> Fake:
        opened.append(1)
        if isinstance(session, Exception):
            raise session
        return session

    words = types.SimpleNamespace(**{**vars(RUN), **run})
    controller = _controller(tmp_path)
    status = remote.asked(controller, tmp_path, VERBS[verb], words, values, connect=connect, out=out, err=err)
    return status, out.getvalue(), err.getvalue(), opened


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


def test_cancel_and_a_followed_log_are_the_job_s_own_calls_and_every_other_verb_is_refused_unasked(
    tmp_path: Path,
) -> None:
    cancelled = Fake([])
    assert _asked(tmp_path, "cancel", {"job": JOB}, cancelled)[0] == EXITS["done"]
    assert cancelled.calls == [(follow.CANCEL, {"id": JOB})]
    logged = Fake([_event(1), _ended("succeeded")])
    assert _asked(tmp_path, "logs", {"job": JOB, "follow": True, "save": False}, logged)[0] == EXITS["done"]
    assert logged.calls == [(follow.FOLLOW, {"id": JOB, "after": 0})]
    for verb, values in (("status", {}), ("logs", {"job": JOB}), ("cancel", {}), ("settings", {}), ("code", {})):
        got, _, err, opened = _asked(tmp_path, verb, values, Fake([]))
        command = f"aw {verb}"
        assert (got, opened) == (EXITS["refused"], [])
        said = f"error: {command} is not built yet at a client of the controller {CONTROLLER}: nothing was asked of it"
        assert err == said + "\n"


def test_a_refusal_an_unreachable_or_skewed_controller_a_stop_and_a_lost_follow_each_say_one_line(
    tmp_path: Path,
) -> None:
    held = transport.Answered("lock.held", "a lock the request takes is held by another run", {"holder": JOB})
    got, _, err, _ = _asked(tmp_path, "destroy", {"names": ["a"]}, Fake([], answers={"destroy": held}))
    assert got == EXITS["refused"]
    assert err == "error: the controller refused aw destroy: a lock the request takes is held by another run" + (
        f" (job {JOB} holds it)\n"
    )
    unknown = transport.Answered("method.unknown", "no such method", {})
    got, _, err, _ = _asked(tmp_path, "release", {}, Fake([], answers={"release": unknown}))
    assert err == f"error: the controller {CONTROLLER}, release 3.1.0, does not run aw release: nothing was run\n"
    got, _, err, _ = _asked(tmp_path, "login", {}, transport.Lost("Connection refused"))
    facts = {"controller": CONTROLLER, "address": ADDRESS, "why": "Connection refused"}
    assert (got, err) == (EXITS["refused"], transport.UNREACHABLE.format(**facts) + "\n")
    assert _asked(tmp_path, "login", {}, transport.Skewed("skewed"))[:3] == (EXITS["refused"], "", "skewed\n")
    answered = {"login": {"id": JOB, "state": "running"}}
    got, _, err, _ = _asked(tmp_path, "login", {}, Fake([_event(1)], answers=answered, interrupts=(2, 3)))
    stopped = f"Stopped following job {JOB}: it goes on. Follow it again: aw logs {JOB} --follow"
    assert (got, err.splitlines()[-1]) == (EXITS["cancelled"], stopped)


# ---------------------------------------------------------------- through a stand-in ssh ----

STAND_IN = """
import json, os, sys
here = os.path.dirname(os.path.realpath(__file__))
argv = sys.argv[1:]
with open(os.path.join(here, "calls"), "a") as log:
    log.write(json.dumps(argv) + "\\n")
master = os.path.join(here, "master")
if "-O" in argv:
    sys.exit(0 if os.path.exists(master) else 255)
if "-N" in argv:
    open(master, "w").close()
    sys.exit(0)
mode = open(os.path.join(here, "mode")).read().strip()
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
"""


@pytest.fixture
def stand_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, engine_guard: Guard | None
) -> Iterator[tuple[Path, Path]]:
    """A stand-in ssh first on PATH, and a control directory short enough for a socket's path."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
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


@pytest.mark.parametrize("mode", ["ok", "drop", "skew"])
def test_through_ssh_a_master_is_opened_once_hello_comes_first_and_a_job_is_followed_by_number(
    tmp_path: Path, stand_in: tuple[Path, Path], mode: str
) -> None:
    """ok: the master opened after a failed check, one session, the job followed to its end. drop: the session ends
    with 255 after two events, a second is opened on the master and followed from the second, nothing drawn twice.
    skew: a controller of another schema refused at hello, nothing asked."""
    bin_, control_dir = stand_in
    (bin_ / "mode").write_text(mode)
    out, err = io.StringIO(), io.StringIO()
    controller = _controller(tmp_path)
    named = {"names": ["alpha"]}
    status = remote.asked(controller, control_dir, VERBS["deploy"], RUN, named, out=out, err=err)
    calls = _calls(bin_)
    masters = [call for call in calls if "-N" in call]
    assert calls[0][-3:] == ["-O", "check", f"aw-bridge@{ADDRESS}"]
    assert len(masters) == 1 and masters[0][-3:] == ["-N", "-f", f"aw-bridge@{ADDRESS}"]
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


def test_the_client_imports_nothing_the_add_on_s_group_brings() -> None:
    """cli/dispatch.py loads control/client/remote.py by name, so it runs in a release with no group control: its
    imports, all the way down, take none of the group's packages (tests/unit/test_aw_guards.py's ADD_ON)."""
    code = (
        "import sys\n"
        f"sys.path.insert(0, {str(REPO / 'lib')!r})\n"
        "for name in ('fido2', 'segno', 'starlette', 'uvicorn', 'pydantic'):\n"
        "    sys.modules[name] = None\n"
        "import claude_vm.control.client.remote, claude_vm.control.client.follow\n"
    )
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
