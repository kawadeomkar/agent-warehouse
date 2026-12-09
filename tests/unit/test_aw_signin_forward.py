"""Claude's sign-in at this computer: lib/claude_vm/guest/signin/claude.py's attend and forward.py (docs/architecture/
engine.md §16.10).

Every machine is F30's stand-in (tests/unit/aw_machine.py), its claude F38's (tests/unit/aw_signins.py), which listens
on 127.0.0.1 for its own callback and never ends at its input's end; its ssh records a forward and never opens it, so
the browser's return is the test's own request to claude's callback, as the forward would bring it, and a port held
here is the stand-in's forward_held. The opener is a recorder of the test's own; the guard's stand-ins catch any other.

The forward path: the full page opened once, the browser's return signing the machine in, nothing pasted, the forward
B3's (a connection of its own, one -L for each loopback family, its far end `timeout <deadline> cat` on a held pipe) and
ended with the sign-in, at a Ctrl-C, at the run's end and with the run killed, nothing left on either side; a port held
on either family, and a forward that ends while the browser is away, falling back to the paste; no forward where
login_desktop is off, the run is over SSH, no opener is here or the full page is not Claude's; the browser's wait ended
at claude_code_login_approval_timeout and said with NEXT STEPS's line. The paste, at a pseudo-terminal of the test's
own: the code read hidden, the space around it taken off, the whole code asked again, Enter alone or a blank code the
skip, one Ctrl-C ending the run, the code in no event, log or process. Standard input on /dev/null: never asked, the
skip's NEXT STEPS line. And the rules: the rows read, the forward's specs, a blank code no answer, an opener of the
computer's own caught by the guard's stand-in. The full page reaches claude's output only through Linux's /proc, so the
tests of the forward are skipped elsewhere.
"""

from __future__ import annotations

import ast
import asyncio
import json
import math
import os
import signal
import subprocess
import sys
import threading
import urllib.parse
from collections.abc import Iterator
from pathlib import Path

import harness
import pytest
from aw_kit import environment, searched_for, stand_ins
from aw_machine import CONTROL, Machine, filed, forward_held, known_hosts, left, machine, ssh_stand_in, target
from harness import REPO
from test_aw_signin_claude import (
    LEFT,
    LINUX,
    _callback,
    _calls,
    _credentials,
    _gone,
    _processes_saying,
    _states,
    _writer,
)
from test_processes import _until

from claude_vm import desktop
from claude_vm.fleet import paths, registry
from claude_vm.guest import signin as signins
from claude_vm.guest.layer2 import step
from claude_vm.guest.signin import claude, forward
from claude_vm.runs import job as jobs
from claude_vm.schema import printer
from claude_vm.schema.words import Line
from claude_vm.secret import Secret
from claude_vm.ssh import runner

RECORDER = '#!/bin/sh\nprintf \'%s %s\\n\' "${0##*/}" "$*" >> "$(dirname "$0")/desktop.log"\n'
LOGIN = Line("login", {"names": ["alpha"], "only": "claude"}, host_flag="")
LOGIN_LINE = printer.line("login", {"names": ["alpha"], "only": "claude"}, refused=False, host_flag="")
SKIPPED = printer.said(claude.SKIPPED, {"name": "alpha", "login": LOGIN})
SIGNED = claude.SIGNED.format(name="alpha")
CANARY = "f17-canary-code"


@pytest.fixture
def job(home: Path):
    """A job of this process's own, as a run that holds the runner's children has; dropped after the test."""
    made = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "login", "login alpha", None, ["alpha"], {"kind": "terminal"}, True
    )
    yield made
    jobs.drop(made)


@pytest.fixture
def alpha(tmp_path: Path, engine_guard, monkeypatch) -> Iterator[Machine]:
    """A stand-in machine, its key filed, reached through the stand-in ssh first on this test's PATH, with the page
    writer layer 1 installs in its folder; this process's standard input /dev/null, nobody to ask."""
    root = tmp_path / "machines"
    made = machine(root, "alpha")
    filed(made)
    engine_guard.first_on_path(ssh_stand_in(root, [made]))
    monkeypatch.setattr(claude, "PAGE_WRITER_PATH", str(_writer(made)))
    monkeypatch.setattr(claude, "FULL_SECONDS", 1.0)
    monkeypatch.setattr(forward, "SETTLE", 1.0)
    with open(os.devnull) as nobody:
        monkeypatch.setattr(sys, "stdin", nobody)
        yield made


@pytest.fixture
def opened(tmp_path: Path, engine_guard) -> Path:
    """A recorder of open first on PATH, writing what it was given to desktop.log beside it."""
    folder = tmp_path / "desktop"
    folder.mkdir()
    harness._executable(folder / "open", RECORDER)
    engine_guard.first_on_path(folder)
    return folder / "desktop.log"


class _Nobody:
    """What ask reads of a run's Context where it asks nobody: its job, its emit, and whether it is stopping. A read
    fails the test."""

    def __init__(self, job: jobs.Job) -> None:
        self.job = job
        self.cancelled = asyncio.Event()

    def emit(self, kind: str, machine: str | None, text: str, **data: object) -> jobs.Event:
        return self.job.emit(kind, machine, text, **data)

    async def typed(self, fd: int, most: int = 4096) -> bytes:
        pytest.fail("a question with nobody to ask read its standard input")


def _settings(**given: object) -> dict[str, object]:
    """The rows read at their defaults, login_desktop on, the machine's name and no host's flag, but those given."""
    rows = {name: registry.row(name).default for name in (*claude.ROWS, *forward.ROWS)}
    return {**rows, "login_desktop": True, "vm_name": "alpha", "host_flag": "", **given}


def _no_browser(**given: str) -> dict[str, str]:
    return {**{name: value for name, value in os.environ.items() if name != "BROWSER"}, **given}


def _ctx(job, made: Machine, settings: dict[str, object], env: dict[str, str]) -> step.Context:
    return step.Context(job, target(made), made.identity, settings, env, threading.Event())


def _attend(job, made: Machine, settings, env, *, attended=True, during=None):
    """One attempt on made, started and attended, nobody at a terminal; during(attempt), where given, run in a thread
    beside it. The attempt, attend's Signin and every event the job heard."""
    heard: list[jobs.Event] = []
    job.listen(heard.append)

    async def go():
        attempt = await claude.start(_ctx(job, made, settings, env))
        try:
            task = asyncio.ensure_future(claude.attend(attempt, _Nobody(job), attended=attended))
            if during is not None:
                await asyncio.to_thread(during, attempt)
            return attempt, await task
        finally:
            await claude.end(attempt)

    attempt, found = asyncio.run(go())
    return attempt, found, heard


def _of(heard: list[jobs.Event], kind: str) -> list[str]:
    return [event.text for event in heard if event.kind == kind]


def _forwards(made: Machine) -> list[dict]:
    return [call for call in made.calls() if "-L" in call["argv"]]


def _spied(monkeypatch) -> list[runner.Forwarded]:
    held: list[runner.Forwarded] = []
    real = runner.forward

    async def spied(*args, **kwargs):
        made = await real(*args, **kwargs)
        held.append(made)
        return made

    monkeypatch.setattr(runner, "forward", spied)
    return held


def _browser(opened: Path):
    """The browser here: once the page has opened, back at claude's callback with a code, as the forward brings it."""

    def back(attempt: claude.Attempt) -> None:
        _until(opened.exists, "the page opened here", timeout=LEFT)
        state = urllib.parse.parse_qs(urllib.parse.urlsplit(attempt.signin.full_page).query)["state"][0]
        assert _callback(attempt.signin.port, f"/callback?code=browser-code&state={state}") == 302

    return back


# ------------------------------------------------------------------ the forward ----


@LINUX
def test_the_browser_comes_back_over_the_forward_with_nothing_pasted(job, alpha, opened, monkeypatch) -> None:
    held = _spied(monkeypatch)
    attempt, found, heard = _attend(job, alpha, _settings(), _no_browser(), during=_browser(opened))
    assert found.state == "signed_in" and _states(attempt) == ["starting", "waiting", "signed_in"], attempt.seen
    assert _credentials(alpha).exists() and "TERM" not in _calls(alpha), _calls(alpha)
    full, port = attempt.signin.full_page, attempt.signin.port
    assert harness._lines(opened) == [f"open {full}"]
    # B3's forward, a connection of its own, one -L a loopback family, its far end cat on the pipe the run held.
    ((call,),) = [_forwards(alpha)]
    words = call["argv"]
    specs = [words[at + 1] for at, word in enumerate(words) if word == "-L"]
    assert specs == forward.specs(port) == [f"127.0.0.1:{port}:127.0.0.1:{port}", f"[::1]:{port}:127.0.0.1:{port}"]
    assert {"ControlPath=none", "ExitOnForwardFailure=yes", "AddressFamily=any"} <= set(words), words
    assert words[-1] == f"timeout {math.ceil(forward.SETTLE + 300 + claude.END_SECONDS)} cat", words
    assert [type(each) for each in held] == [runner.Forwarded] and held[0].process.returncode is not None
    said = claude.COMES_BACK.format(name="alpha", page=full, opens=claude.OPENS, wait="5 minutes")
    assert _of(heard, "report") == [said, SIGNED]
    assert _of(heard, "next") == [LOGIN_LINE, ""]
    assert _of(heard, "waiting") == [claude.WAITS, ""]
    assert [event.data["page"] for event in heard if event.kind == "waiting" and event.text] == [full]
    _gone(alpha)
    assert _processes_saying(specs[0]) == []


@LINUX
@pytest.mark.parametrize("address", ["127.0.0.1", "::1"])
def test_a_port_held_here_on_either_family_falls_back_to_the_paste(job, alpha, opened, address) -> None:
    forward_held(alpha, address)
    attempt, found, heard = _attend(job, alpha, _settings(), _no_browser())
    assert found.state == "cancelled" and _states(attempt) == ["starting", "waiting", "cancelled"], attempt.seen
    assert [call["outcome"] for call in _forwards(alpha)] == [
        f"refused: a forward's port is held, {forward.specs(attempt.signin.port)[address == '::1']}"
    ]
    assert not opened.exists()
    fell, skipped = _of(heard, "report")
    start = (
        "alpha: the browser cannot come back here by itself, since the forward of its port from this computer failed:"
    )
    assert fell.startswith(start) and "Address already in use" in fell, fell
    assert fell.endswith("so the code is pasted instead."), fell
    assert skipped == SKIPPED and _of(heard, "next")[-1] == LOGIN_LINE
    _gone(alpha)


@LINUX
def test_a_forward_that_ends_while_the_browser_is_away_falls_back_to_the_paste(job, alpha, opened, monkeypatch) -> None:
    held = _spied(monkeypatch)

    def lost(attempt: claude.Attempt) -> None:
        _until(opened.exists, "the page opened here", timeout=LEFT)
        os.kill(held[0].process.pid, signal.SIGKILL)

    attempt, found, heard = _attend(job, alpha, _settings(), _no_browser(), during=lost)
    assert found.state == "cancelled", attempt.seen
    reports = _of(heard, "report")
    assert reports[0].startswith("alpha: sign Claude Code in at https://claude.com/cai/oauth/authorize?"), reports
    lost_said = (
        "alpha: the browser cannot come back here by itself, since the forward of its port from this computer ended"
    )
    assert reports[1].startswith(lost_said) and reports[2] == SKIPPED, reports
    assert _of(heard, "waiting") == [claude.WAITS, ""]
    _gone(alpha)


@LINUX
@pytest.mark.parametrize("way", ["login_desktop off", "over ssh", "no opener", "a full page not Claude's"])
def test_no_forward_is_made_where_the_browser_cannot_come_back(job, alpha, opened, monkeypatch, way) -> None:
    settings, env = _settings(), _no_browser()
    if way == "login_desktop off":
        settings["login_desktop"] = False
    elif way == "over ssh":
        env["SSH_CONNECTION"] = "192.0.2.1 50000 192.0.2.2 22"
    elif way == "no opener":
        monkeypatch.setattr(desktop, "OPENERS", ("aw-no-such-opener",))
    else:
        (alpha.home / ".claude" / "fake").mkdir(parents=True, exist_ok=True)
        (alpha.home / ".claude" / "fake" / "fake-foreign-page").write_text("")
    attempt, found, heard = _attend(job, alpha, settings, env)
    assert found.state == "cancelled" and _forwards(alpha) == [] and not opened.exists(), attempt.seen
    assert _of(heard, "report") == [SKIPPED] and _of(heard, "next") == [LOGIN_LINE]
    _gone(alpha)


@LINUX
def test_an_opener_of_this_computer_s_own_is_caught_and_the_browser_s_wait_ends_said(job, alpha, engine_guard) -> None:
    """The guard's BROWSER, a stand-in that records the call and fails its test: a run that reached this computer's
    opener is caught. Nobody comes back, so the wait ends at claude_code_login_approval_timeout, said with the line."""
    attempt, found, heard = _attend(job, alpha, _settings(claude_code_login_approval_timeout=2), dict(os.environ))
    assert found.state == "failed" and "did not come back within 2 seconds" in found.said, attempt.seen
    assert _of(heard, "report")[-1] == printer.said(claude.LATER, {"said": found.said + ".", "login": LOGIN})
    assert _of(heard, "next")[-1] == LOGIN_LINE
    root = engine_guard.stand_ins
    _until(lambda: attempt.seen[1].full_page in harness._desktop_calls(root), "the guard's opener called", LEFT)
    with pytest.raises(pytest.fail.Exception):
        harness._fail_if_the_desktop_was_reached(root)
    (root / ".desktop" / "calls.log").unlink()
    _gone(alpha)


# An attached run, in a child process as a verb makes one, whose body starts Claude's sign-in on a machine and attends
# it, every event written to a file: argv is the lib folder, the jobs folder, the machine's identity, address, account,
# control directory and known-hosts file, the page writer, the events' file, the settings as JSON, attended (1 or 0)
# and the ending: "attend" (attend awaited, its state printed), or, the attempt's state printed and attend left to run,
# "end" (the body returns once the file go beside the events is there) or "wait" (the body waits to be ended).
ATTEND_RUN = r"""
import asyncio, dataclasses, json, os, sys
from pathlib import Path

lib, jobs_dir, identity, address, account, control, known, writer, events, settings, attended, ending = sys.argv[1:]
sys.path.insert(0, lib)
from claude_vm.guest.layer2 import step
from claude_vm.guest.signin import claude, forward
from claude_vm.runs import attached
from claude_vm.runs import job as jobs
from claude_vm.ssh import runner

attached.STOP_GRACE = 2
claude.PAGE_WRITER_PATH = writer
claude.FULL_SECONDS = 1.0
forward.SETTLE = 1.0
job = jobs.create(Path(jobs_dir), "login", "login alpha", None, ["alpha"], {"kind": "terminal"}, True)


def heard(event):
    with open(events, "a") as kept:
        kept.write(json.dumps({"kind": event.kind, "text": event.text}) + "\n")


job.listen(heard)
made = runner.machine(identity, address, account, control, known_hosts=known)
target = dataclasses.replace(made, routed_as="direct", routed_from=runner.decided_from(made))
env = {name: value for name, value in os.environ.items() if name != "BROWSER"}


async def body(ctx):
    context = step.Context(ctx.job, target, identity, json.loads(settings), env, ctx.cancelled)
    attempt = await claude.start(context)
    if ending == "attend":
        found = await claude.attend(attempt, ctx, attended=attended == "1")
        print("state:", found.state, flush=True)
        return 0
    asyncio.ensure_future(claude.attend(attempt, ctx, attended=attended == "1"))
    print(attempt.signin.state, flush=True)
    if ending == "end":
        while not os.path.exists(os.path.join(os.path.dirname(events), "go")):
            await asyncio.sleep(0.1)
        return 0
    await asyncio.sleep(600)
    return 0


sys.exit(attached.run(job, body))
"""


def _argv(made: Machine, events: Path, settings: dict[str, object], attended: str, ending: str) -> list[str]:
    jobs_dir = paths.jobs_dir(paths.home(REPO))
    return [
        sys.executable,
        "-I",
        "-c",
        ATTEND_RUN,
        str(REPO / "lib"),
        str(jobs_dir),
        made.identity,
        made.address,
        made.account,
        str(CONTROL),
        str(known_hosts(made)),
        claude.PAGE_WRITER_PATH,
        str(events),
        json.dumps(settings),
        attended,
        ending,
    ]


def _events(events: Path, kind: str) -> list[str]:
    found = [json.loads(line) for line in events.read_text().splitlines()] if events.exists() else []
    return [event["text"] for event in found if event["kind"] == kind]


@LINUX
@pytest.mark.parametrize("ending", ["ctrl-c", "end", "killed"])
def test_the_forward_ends_with_the_run_leaving_nothing_on_either_side(job, alpha, opened, tmp_path, ending) -> None:
    """Held by an attached run with no terminal, attended: at a Ctrl-C, at the run's end with the browser still away,
    and with the run killed outright, whose pipe the kernel closes, the forward's ssh here and its far end there end,
    and claude with the wrapper."""
    events = tmp_path / "events" / "events.jsonl"
    events.parent.mkdir()
    argv = _argv(alpha, events, _settings(), "1", "end" if ending == "end" else "wait")
    run = subprocess.Popen(
        argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True, preexec_fn=harness._default_signals
    )
    try:
        assert run.stdout is not None
        assert run.stdout.readline().strip() == "waiting"
        _until(lambda: opened.exists() and len(_forwards(alpha)) == 1, "the forward up and the page opened", LEFT)
        ((call,),) = [_forwards(alpha)]
        spec = call["argv"][call["argv"].index("-L") + 1]
        assert _processes_saying(spec) != [] and left(alpha) != []
        if ending == "ctrl-c":
            os.kill(run.pid, signal.SIGINT)
            assert run.wait(60) == 130
        elif ending == "killed":
            run.kill()
            run.wait(10)
        else:
            (events.parent / "go").write_text("")
            assert run.wait(60) == 0
        _gone(alpha)
        _until(lambda: _processes_saying(spec) == [], "the forward's ssh here ended", LEFT)
        assert "TERM" in _calls(alpha) and "deadline" not in _calls(alpha), _calls(alpha)
    finally:
        run.kill()
        run.wait(10)
        run.stdout.close()


# ------------------------------------------------------------------ the paste ----


def _at_a_terminal(
    home: Path, made: Machine, tmp_path: Path, plan: list[tuple[bytes, bytes]], *, desk=None, given=None
):
    """The run at a pseudo-terminal of the test's own, each answer typed once its prompt is shown, login_desktop off,
    or on with desk, a folder of openers first on PATH, and given in its environment: its status, what it wrote and
    its events' file. A run that reached this computer's desktop fails the test."""
    events = tmp_path / "events" / "events.jsonl"
    events.parent.mkdir()
    argv = _argv(made, events, _settings(login_desktop=desk is not None), "0", "attend")
    ssh = ssh_stand_in(tmp_path / "machines", [made])
    first = (ssh,) if desk is None else (ssh, desk)
    env = environment(home, {"PYTHONUTF8": "1", "TERM": "xterm-256color", **(given or {})}, first_on_path=first)
    left_to_type, state = list(plan), {"at": 0}

    def act(chunk: bytes, output: bytes, master: int, process: subprocess.Popen) -> None:
        if not left_to_type:
            return
        wanted, keys = left_to_type[0]
        found = output.find(wanted, state["at"])
        if found < 0:
            return
        left_to_type.pop(0)
        state["at"] = found + len(wanted)
        os.write(master, keys)

    rc, raw = harness._at_a_pseudo_terminal(argv, tmp_path, env, size=(100, 30), act=act, timeout=90, poll=0.05)
    harness._fail_if_the_desktop_was_reached(stand_ins(home))
    assert not left_to_type, raw.decode(errors="replace")
    return rc, raw, events


PROMPT = b"Code: "


@pytest.mark.parametrize(
    ("typed", "state", "again"),
    [
        ([f"  {CANARY}#state  \n".encode()], "signed_in", False),
        ([b"no-hash-here\n", f"{CANARY}#state\n".encode()], "signed_in", True),
        ([b"\n"], "cancelled", False),
        ([b"   \t \n"], "cancelled", False),
    ],
    ids=["a code, the space around it taken off", "the whole code asked again", "Enter alone", "a blank code"],
)
def test_the_code_is_pasted_hidden_at_the_terminal(home, alpha, tmp_path, typed, state, again) -> None:
    rc, raw, events = _at_a_terminal(home, alpha, tmp_path, [(PROMPT, keys) for keys in typed])
    shown = raw.decode(errors="replace")
    assert rc == 0 and f"state: {state}" in shown, shown
    reports = _events(events, "report")
    page = next(line for line in _events(events, "report") if line.startswith("alpha: sign Claude Code in at "))
    assert page.endswith(
        "Authorise there, then paste the code the page shows at the prompt below. Enter alone skips this machine."
    ), page
    assert any(line.startswith("alpha: claude asks for the whole code again: ") for line in reports) is again
    if state == "signed_in":
        assert reports[-1] == SIGNED and _events(events, "next")[-1] == "" and _credentials(alpha).exists()
    else:
        assert reports[-1] == SKIPPED and _events(events, "next")[-1] == LOGIN_LINE and not _credentials(alpha).exists()
        assert "TERM" in _calls(alpha), _calls(alpha)
    assert [line for line in _events(events, "waiting") if line] == ["Code"] * len(typed)
    screen = tmp_path / "screen.out"
    screen.write_bytes(raw)
    jobs_dir = paths.jobs_dir(paths.home(REPO))
    assert searched_for([CANARY], screen, jobs_dir, events) == []
    assert _processes_saying(CANARY) == []
    _gone(alpha)


@pytest.mark.parametrize("over_ssh", [False, True], ids=["here", "the run over ssh"])
def test_the_paste_s_page_opens_here_only_where_the_run_is_not_over_ssh(home, alpha, tmp_path, over_ssh) -> None:
    """At a terminal, login_desktop on and no full page of Claude's, so no forward: the paste's short page opens once
    on this computer, by an opener of the test's own first on PATH, and the paste says so; with SSH_CONNECTION set, the
    browser another computer's, it is never opened nor said to open. Enter skips."""
    fake = alpha.home / ".claude" / "fake"
    fake.mkdir(parents=True, exist_ok=True)
    (fake / "fake-foreign-page").write_text("")
    desk = tmp_path / "desktop"
    desk.mkdir()
    harness._executable(desk / "open", RECORDER)
    given = {"SSH_CONNECTION": "192.0.2.1 50000 192.0.2.2 22"} if over_ssh else {}
    rc, raw, events = _at_a_terminal(home, alpha, tmp_path, [(PROMPT, b"\n")], desk=desk, given=given)
    assert rc == 0 and "state: cancelled" in raw.decode(errors="replace"), raw.decode(errors="replace")
    said = next(line for line in _events(events, "report") if line.startswith("alpha: sign Claude Code in at "))
    page = said.removeprefix("alpha: sign Claude Code in at ").removesuffix(claude.PASTE.split("{opens}")[1])
    log = desk / "desktop.log"
    if over_ssh:
        assert not page.endswith(claude.OPENS) and not log.exists(), said
    else:
        page = page.removesuffix(claude.OPENS)
        _until(lambda: harness._lines(log), "the paste's page opened here", LEFT)
        assert harness._lines(log) == [f"open {page}"]
    assert page.startswith("https://") and _forwards(alpha) == []
    assert _events(events, "report")[-1] == SKIPPED
    _gone(alpha)


def test_one_ctrl_c_at_the_paste_ends_the_run(home, alpha, tmp_path) -> None:
    rc, raw, events = _at_a_terminal(home, alpha, tmp_path, [(PROMPT, b"\x03")])
    assert rc == 130 and "state:" not in raw.decode(errors="replace"), raw.decode(errors="replace")
    assert not _credentials(alpha).exists()
    _gone(alpha)


def test_with_no_terminal_and_not_attended_nothing_is_asked_or_forwarded(job, alpha, opened) -> None:
    attempt, found, heard = _attend(job, alpha, _settings(), _no_browser(), attended=False)
    assert found.state == "cancelled" and _states(attempt) == ["starting", "waiting", "cancelled"], attempt.seen
    assert _forwards(alpha) == [] and not opened.exists()
    assert _of(heard, "report") == [SKIPPED] and _of(heard, "next") == [LOGIN_LINE]
    assert _of(heard, "waiting") == [] and not [text for text in _of(heard, "step") if "Code" in text]
    assert "TERM" in _calls(alpha), _calls(alpha)
    _gone(alpha)


# ------------------------------------------------------------------ the rules ----


def test_a_blank_code_is_no_answer_and_the_space_around_a_code_is_taken_off() -> None:
    kept = signins.pasted(Secret(" \t abc#def  "))
    assert kept is not None and kept.reveal() == "abc#def"
    assert signins.pasted(Secret("")) is None and signins.pasted(Secret(" \t ")) is None


def test_the_forward_is_one_l_for_each_loopback_family_to_a_port_a_forward_takes() -> None:
    assert forward.specs(1024) == ["127.0.0.1:1024:127.0.0.1:1024", "[::1]:1024:127.0.0.1:1024"]
    for port in (0, 1023, 65536, True, "8080"):
        with pytest.raises(runner.Refused):
            forward.specs(port)  # type: ignore[arg-type]


@pytest.mark.parametrize("value", ["yes", None, 1])
def test_login_desktop_not_true_or_false_fails_the_attempt_before_anything_is_forwarded(job, alpha, value) -> None:
    attempt, found, _ = _attend(job, alpha, _settings(login_desktop=value), _no_browser())
    assert found.state == "failed" and found.said.endswith("login_desktop is true or false"), attempt.seen
    assert _forwards(alpha) == []
    _gone(alpha)


def test_the_settings_forward_py_reads_are_its_rows() -> None:
    every = {row.name for row in registry.rows()}
    assert forward.ROWS == ("login_desktop",) and registry.row("login_desktop").default is True
    named = {
        node.value
        for node in ast.walk(ast.parse(Path(forward.__file__).read_text()))
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in every
    }
    assert named == set(forward.ROWS)
