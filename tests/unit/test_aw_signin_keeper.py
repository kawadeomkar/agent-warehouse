"""Claude Code's sign-in kept waiting on a machine, lib/claude_vm/guest/signin/keeper.py and the helper's verbs
signin-start, signin-complete and signin-end, lib/claude_vm/guest/helper/signin.py (card F16a, the add-on's;
docs/architecture/engine/10-guest.md §16.10).

Every machine is F30's stand-in (tests/unit/aw_machine.py), reached through B3's runner and the stand-in ssh; its claude
is F38's stand-in (tests/unit/aw_signins.py), whose every call but the sign-in is tests/molecule/fake_claude.sh's. It
carries test_claude_login.py's keeper cases, which stays as it is: the page read and a code accepted, the whole code
asked again, an attempt nobody completes ended by its recorded pid, a waiting attempt of a live run refused, one of a
dead run ended, and a plain file at the pipe's path refused, the code never written into it. And the keeper's own: the
code in no argument, environment, file, event or log, every child the run starts here and every python3 there
recorded and the files read while the attempt waits; the files of an earlier attempt unlinked, never truncated, and a
recorded pid that is not claude's never signalled, by start or by end, and end of an attempt its record does not name
touching nothing; an attempt past its deadline ended by its reaper; a stale attempt's code never handed to the one
waiting, start removing the old record before it makes the new pipe; a blank code no code, the attempt ended; the
writer's pipe opened before it reads whose attempt it is, never through a link, never made, the first line alone
written; the three verbs in the dispatcher's one table, each its own exit status; and the refusal's words, decided by
controller_run_state's rule alone.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import signal
import subprocess
import sys
import threading
import urllib.parse
from pathlib import Path

import harness
import pytest
from aw_machine import Machine, filed, machine, ssh_stand_in, target
from harness import REPO
from test_aw_signin_claude import (
    CANARY,
    NOT_WHOLE,
    SHORT,
    _calls,
    _credentials,
    _files_saying,
    _processes_saying,
    _settings,
)
from test_processes import _until

from claude_vm import desktop
from claude_vm.fleet import paths
from claude_vm.guest import bundle
from claude_vm.guest.helper import main as dispatcher
from claude_vm.guest.helper import signin as helper
from claude_vm.guest.layer2 import step
from claude_vm.guest.signin import claude, keeper
from claude_vm.runs import children
from claude_vm.runs import job as jobs
from claude_vm.secret import Secret

PYTHON = "python3"
WAITS = 20.0
THIS, OTHER = "a" * 32, "b" * 32
RECORDING = '#!/bin/sh\n{{ printf "%s\\n" "$@"; env; }} >> "{log}"\nexec "{program}" "$@"\n'


@pytest.fixture
def job(home: Path):
    """A job of this process's own, as a run that holds the runner's children has; dropped after the test."""
    made = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "login", "login alpha", None, ["alpha"], {"kind": "terminal"}, True
    )
    yield made
    jobs.drop(made)


@pytest.fixture
def alpha(tmp_path: Path, engine_guard, monkeypatch):
    """A stand-in machine, its key filed, reached through the stand-in ssh first on this test's PATH, with a second's
    wait for the full page; what an attempt left there ended once the test ends, its reaper being of its own session."""
    root = tmp_path / "machines"
    made = machine(root, "alpha")
    filed(made)
    engine_guard.first_on_path(ssh_stand_in(root, [made]))
    monkeypatch.setattr(claude, "FULL_SECONDS", 1.0)
    yield made
    pid = _pid(made)
    if pid is not None and _claude(pid):
        os.kill(pid, signal.SIGKILL)


def _ctx(job: jobs.Job, made: Machine) -> step.Context:
    # The stand-in's own sudo, where F26's unit is asked first as root: it runs the helper as the test's own user, never
    # root, so the helper answers NO_UNIT and the pipe is kept; these tests are hermetic only while pytest is not root.
    events = threading.Event()
    return step.Context(job, target(made), made.identity, _settings(), dict(os.environ), events, become_exe="sudo")


def _file(made: Machine, name: str) -> Path:
    return made.home / keeper.FILES[name].removeprefix("~/")


def _pid(made: Machine) -> int | None:
    try:
        return int(_file(made, "pid").read_text())
    except (OSError, ValueError):
        return None


def _claude(pid: int) -> bool:
    found = subprocess.run(["ps", "-ww", "-o", "args=", "-p", str(pid)], capture_output=True, text=True, check=False)
    return "auth login" in found.stdout


def _left(made: Machine) -> list[str]:
    folder = _file(made, "out").parent
    return sorted(path.name for path in folder.iterdir()) if folder.exists() else []


def _recording(made: Machine, log: Path, monkeypatch) -> list[str]:
    """Every child the run starts here, by children.start, and every python3 made runs, recorded with its arguments
    and environment: what the children were started with; what made's python3 ran with is log's."""
    started: list[str] = []
    real = children.start

    async def recorded(job, argv, own, env, *rest, **given):
        started.append(json.dumps([list(argv), dict(env)]))
        return await real(job, argv, own, env, *rest, **given)

    monkeypatch.setattr(children, "start", recorded)
    (made.bin / "python3").unlink()
    harness._executable(made.bin / "python3", RECORDING.format(log=log, program=sys.executable))
    return started


def _writer():
    """keeper.WRITER's write, in this process."""
    namespace: dict[str, object] = {"__name__": "writer"}
    exec(compile(keeper.WRITER, "keeper.WRITER", "exec"), namespace)
    return namespace["write"]


def _dead_run() -> dict[str, object]:
    """The record of a run of this computer that has ended, as desktop.controller_run records one."""
    ended = subprocess.Popen(["sleep", "30"])
    try:
        return desktop._record(ended.pid)
    finally:
        ended.kill()
        ended.wait()


# ------------------------------------------------------------------ an attempt ----


def test_a_canned_code_goes_starting_waiting_signed_in_and_leaves_no_file(job, alpha) -> None:
    seen: list[claude.Signin] = []

    async def go() -> None:
        ctx = _ctx(job, alpha)
        signin = await keeper.start(ctx, told=seen.append, python=PYTHON)
        await keeper.complete(ctx, signin, Secret("canned#code"), told=seen.append, python=PYTHON)

    asyncio.run(go())
    assert [signin.state for signin in seen] == ["starting", "waiting", "signed_in"], seen
    waiting = seen[1]
    assert (waiting.identity, waiting.said, waiting.again) == (alpha.identity, "", False), waiting
    assert SHORT.fullmatch(waiting.page), waiting.page
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(waiting.full_page).query)
    assert query["redirect_uri"] == [f"http://localhost:{waiting.port}/callback"], waiting.full_page
    assert _credentials(alpha).exists() and "accepted" in _calls(alpha), _calls(alpha)
    assert _left(alpha) == []


def test_the_whole_code_asked_again_signs_in_and_no_code_reaches_an_argument_environment_file_event_or_log(
    job, alpha, home, monkeypatch, tmp_path
) -> None:
    log = tmp_path / "python3.log"
    started = _recording(alpha, log, monkeypatch)
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    seen: list[claude.Signin] = []
    found: list[str] = []
    waiting: list[str] = []

    async def go() -> None:
        ctx = _ctx(job, alpha)
        signin = await keeper.start(ctx, told=seen.append, python=PYTHON)
        signin = await keeper.complete(ctx, signin, Secret(CANARY), told=seen.append, python=PYTHON)
        waiting.extend(_left(alpha))
        found.extend(_processes_saying(CANARY))
        found.extend(str(path) for folder in (alpha.directory, home) for path in _files_saying(folder, CANARY))
        await keeper.complete(ctx, signin, Secret(f"{CANARY}#whole"), told=seen.append, python=PYTHON)

    asyncio.run(go())
    assert [signin.state for signin in seen] == ["starting", "waiting", "waiting", "signed_in"], seen
    assert (seen[2].again, seen[2].said) == (True, NOT_WHOLE["2.1.333"]), seen[2]
    assert {Path(path).name for name, path in keeper.FILES.items() if name != "status"} <= set(waiting), waiting
    assert found == []
    assert not [event for event in heard if CANARY in json.dumps([event.text, event.data], default=str)]
    assert CANARY not in json.dumps([vars(signin) for signin in seen])
    assert [path for folder in (alpha.directory, home) for path in _files_saying(folder, CANARY)] == []
    python = log.read_text()
    assert [each for each in started if "def write(run, status, pipe, out, ident, given):" in each], started
    assert "def write(run, status, pipe, out, ident, given):" in python and "PATH=" in python, python
    assert not [each for each in started if CANARY in each] and CANARY not in python


def test_end_ends_an_attempt_nobody_completes_by_its_recorded_pid(job, alpha) -> None:
    seen: list[claude.Signin] = []
    pids: list[int | None] = []

    async def go() -> None:
        ctx = _ctx(job, alpha)
        signin = await keeper.start(ctx, told=seen.append, python=PYTHON)
        pids.append(_pid(alpha))
        await keeper.end(ctx, signin, told=seen.append, python=PYTHON)

    asyncio.run(go())
    assert [signin.state for signin in seen] == ["starting", "waiting", "cancelled"], seen
    pid = pids[0]
    assert pid is not None and not _claude(pid)
    assert "TERM" in _calls(alpha) and _left(alpha) == [], (_calls(alpha), _left(alpha))


def test_an_attempt_past_its_deadline_is_ended_by_its_reaper(job, alpha, monkeypatch) -> None:
    monkeypatch.setattr(claude.Bounds, "deadline", property(lambda _: 4.0))

    async def go() -> claude.Signin:
        ctx = _ctx(job, alpha)
        signin = await keeper.start(ctx, python=PYTHON)
        assert signin.state == "waiting", signin
        await asyncio.to_thread(_until, lambda: _file(alpha, "status").exists(), "the reaper's record", timeout=WAITS)
        return await keeper.end(ctx, signin, python=PYTHON)

    assert asyncio.run(go()).state == "cancelled"
    assert "TERM" in _calls(alpha) and _left(alpha) == [], (_calls(alpha), _left(alpha))


# ------------------------------------------------------------------ an earlier attempt ----


def test_a_waiting_attempt_of_a_run_still_under_way_is_refused_and_left_waiting(job, alpha) -> None:
    async def go() -> tuple[claude.Signin, claude.Signin, int | None, bool]:
        ctx = _ctx(job, alpha)
        first = await keeper.start(ctx, python=PYTHON)
        second = await keeper.start(ctx, python=PYTHON)
        pid = _pid(alpha)
        waits = pid is not None and _claude(pid)
        await keeper.end(ctx, first, python=PYTHON)
        return first, second, pid, waits

    first, second, pid, waits = asyncio.run(go())
    assert (first.state, second.state, waits) == ("waiting", "failed", True), (first, second)
    whence = keeper.RUNNING.format(by=os.getpid())
    assert second.said == keeper.WAITING.format(machine=alpha.identity, pid=pid, whence=whence)


def test_a_waiting_attempt_of_a_dead_run_is_ended_and_its_stale_code_never_reaches_the_next(job, alpha) -> None:
    async def go() -> tuple[claude.Signin, ...]:
        ctx = _ctx(job, alpha)
        earlier = await keeper.start(ctx, python=PYTHON, record=_dead_run())
        pid = _pid(alpha)
        later = await keeper.start(ctx, python=PYTHON)
        assert pid is not None and not _claude(pid) and _pid(alpha) != pid
        stale = await keeper.complete(ctx, earlier, Secret("stale#code"), python=PYTHON)
        ended = await keeper.end(ctx, later, python=PYTHON)
        return earlier, later, stale, ended

    earlier, later, stale, ended = asyncio.run(go())
    assert (earlier.state, later.state, ended.state) == ("waiting", "waiting", "cancelled"), (earlier, later, ended)
    assert (stale.state, stale.said) == ("failed", keeper.NOT_THIS_ONE.format(machine=alpha.identity)), stale
    calls = _calls(alpha)
    assert calls.count("TERM") == 2 and "accepted" not in calls and "invalid" not in calls, calls


def test_the_files_of_an_earlier_attempt_are_unlinked_never_truncated_and_a_pid_not_claude_s_never_signalled(
    job, alpha
) -> None:
    folder = _file(alpha, "out").parent
    folder.mkdir(parents=True)
    _file(alpha, "out").write_text("what the earlier attempt printed\n")
    os.link(_file(alpha, "out"), alpha.directory / "earlier.out")
    other = subprocess.Popen(["sleep", "60"])
    try:
        _file(alpha, "pid").write_text(f"{other.pid}\n")
        _file(alpha, "run").write_text(json.dumps({**desktop.controller_run(), "id": "0" * 32}) + "\n")

        async def go() -> claude.Signin:
            ctx = _ctx(job, alpha)
            signin = await keeper.start(ctx, python=PYTHON)
            assert other.poll() is None and signin.state == "waiting", signin
            assert os.stat(_file(alpha, "out")).st_ino != os.stat(alpha.directory / "earlier.out").st_ino
            return await keeper.end(ctx, signin, python=PYTHON)

        assert asyncio.run(go()).state == "cancelled"
        assert other.poll() is None
    finally:
        other.kill()
        other.wait()
    assert (alpha.directory / "earlier.out").read_text() == "what the earlier attempt printed\n"


def test_a_blank_code_writes_nothing_and_ends_the_attempt_saying_no_code_was_given(job, alpha) -> None:
    pids: list[int | None] = []

    async def go() -> claude.Signin:
        ctx = _ctx(job, alpha)
        signin = await keeper.start(ctx, python=PYTHON)
        pids.append(_pid(alpha))
        return await keeper.complete(ctx, signin, Secret(" \r\nsecond#line"), python=PYTHON)

    done = asyncio.run(go())
    assert (done.state, done.said) == ("cancelled", keeper.NO_CODE.format(machine=alpha.identity)), done
    pid, calls = pids[0], _calls(alpha)
    assert pid is not None and not _claude(pid)
    assert "TERM" in calls and "accepted" not in calls and "invalid" not in calls and _left(alpha) == [], calls


def test_a_plain_file_at_the_pipe_s_path_is_refused_and_never_written(job, alpha) -> None:
    held = alpha.directory / "held"

    async def go() -> claude.Signin:
        ctx = _ctx(job, alpha)
        signin = await keeper.start(ctx, python=PYTHON)
        _file(alpha, "pipe").unlink()
        _file(alpha, "pipe").write_bytes(b"")
        os.link(_file(alpha, "pipe"), held)
        return await keeper.complete(ctx, signin, Secret("plain#file"), python=PYTHON)

    done = asyncio.run(go())
    assert (done.state, done.said) == ("failed", keeper.NOT_A_PIPE_SAID.format(machine=alpha.identity)), done
    assert held.read_bytes() == b""
    assert "accepted" not in _calls(alpha) and "TERM" in _calls(alpha) and _left(alpha) == [], _calls(alpha)


# ------------------------------------------------------------------ in this process ----


def test_whether_an_earlier_attempt_is_refused_is_controller_run_state_s_rule_alone() -> None:
    running = json.dumps({**desktop.controller_run(), "id": "a" * 32})
    elsewhere = json.dumps({"host": "another-computer", "boot": "x", "pid": 4242, "start": "1", "id": "a" * 32})
    gone = json.dumps({**_dead_run(), "id": "a" * 32})
    lasts = 2075
    cannot = {
        "elsewhere": keeper.ELSEWHERE.format(host="another-computer"),
        "unknown": keeper.NONE_RECORDED,
    }
    rows = {
        running: keeper.RUNNING.format(by=os.getpid()),
        elsewhere: keeper.CANNOT.format(why=cannot["elsewhere"], pid=77, minutes=34),
        "not a record": keeper.CANNOT.format(why=cannot["unknown"], pid=77, minutes=34),
        "": keeper.CANNOT.format(why=cannot["unknown"], pid=77, minutes=34),
    }
    for run, whence in rows.items():
        assert keeper.refused("alpha", 77, run, lasts) == keeper.WAITING.format(machine="alpha", pid=77, whence=whence)
    assert keeper.refused("alpha", 77, gone, lasts) == ""


def test_signin_s_steps_are_three_verbs_of_the_dispatcher_s_one_table_each_its_own_exit_status(
    capsys, monkeypatch
) -> None:
    verbs = {f"signin-{step}": ("signin", step) for step in helper.STEPS}
    assert {verb: dispatcher.STEPS[verb] for verb in dispatcher.STEPS if verb.startswith("signin")} == verbs
    assert {verb: bundle.OWN[verb] for verb in bundle.OWN if verb.startswith("signin")} == dict.fromkeys(
        verbs, ("signin.py", "signin")
    )
    monkeypatch.setitem(sys.modules, "signin", helper)
    assert dispatcher.main(["signin"], {}) == dispatcher.REFUSED
    assert capsys.readouterr().err.startswith('helper: no verb "signin": the verbs are ')
    assert dispatcher.main(["signin-start", "start"], {}) == dispatcher.REFUSED
    assert capsys.readouterr().err == "helper: signin-start takes no words\n"
    for verb in verbs:
        assert dispatcher.main([verb], {}) == helper.BAD, verb
        assert json.loads(capsys.readouterr().out) == {"error": "signin is asked for its attempt's id and files"}
    assert helper.main("begin", {"id": THIS, "files": keeper.FILES}) == helper.BAD
    capsys.readouterr()
    assert (keeper.DONE, keeper.IN_THE_WAY) == (helper.DONE, helper.IN_THE_WAY)


@pytest.mark.parametrize(
    "asked",
    [
        {},
        {"id": "a" * 32},
        {"id": "A" * 32, "files": keeper.FILES},
        {"id": "a" * 32, "files": {**keeper.FILES, "page": "/elsewhere/claude-login.page"}},
        {"id": "a" * 32, "files": {**keeper.FILES, "page": "claude-login.page"}},
    ],
)
def test_a_step_not_given_its_attempt_s_id_and_files_in_one_folder_does_nothing(asked, capsys) -> None:
    assert helper.main("start", asked) == helper.BAD
    assert json.loads(capsys.readouterr().out) == {"error": "signin is asked for its attempt's id and files"}


def _attempt_files(folder: Path) -> dict[str, str]:
    return {name: str(folder / f"claude-login.{name}") for name in helper.NAMES}


@pytest.mark.parametrize(
    ("args", "claude_s"),
    [(["sleep", "60"], False), ([sys.executable, "-c", "import time; time.sleep(60)", "auth", "login"], True)],
)
def test_end_signals_the_recorded_pid_only_while_it_is_still_a_claude_auth_login(
    args, claude_s, tmp_path, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(helper, "SETTLE", 0.1)
    files = _attempt_files(tmp_path)
    process = subprocess.Popen(args)
    try:
        Path(files["pid"]).write_text(f"{process.pid}\n")
        Path(files["run"]).write_text(json.dumps({"id": THIS}) + "\n")
        assert helper.end({}, files, THIS) == helper.DONE
        assert json.loads(capsys.readouterr().out) == {"ended": claude_s, "status": None, "lines": []}
        if claude_s:
            assert process.wait(timeout=WAITS) == -signal.SIGTERM
        else:
            assert process.poll() is None
        assert [name for name in helper.NAMES if os.path.lexists(files[name])] == []
    finally:
        process.kill()
        process.wait()


def test_end_of_an_attempt_its_record_does_not_name_touches_neither_that_claude_nor_a_file(
    tmp_path, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(helper, "SETTLE", 0.1)
    files = _attempt_files(tmp_path)
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "auth", "login"])
    try:
        os.mkfifo(files["pipe"], 0o600)
        for name in ("out", "browser", "page"):
            Path(files[name]).write_text(name)
        Path(files["pid"]).write_text(f"{process.pid}\n")
        Path(files["run"]).write_text(json.dumps({"id": OTHER}) + "\n")
        assert helper.end({}, files, THIS) == helper.IN_THE_WAY
        assert json.loads(capsys.readouterr().out) == {"other": True}
        assert process.poll() is None
        assert [name for name in helper.NAMES if not os.path.lexists(files[name])] == ["status"]
    finally:
        process.kill()
        process.wait()


def test_start_removes_the_old_record_before_it_makes_the_new_pipe_and_writes_the_new_record_after_it(
    tmp_path, monkeypatch, capsys
) -> None:
    files = _attempt_files(tmp_path)
    os.mkfifo(files["pipe"], 0o600)
    Path(files["run"]).write_text(json.dumps({"id": OTHER}) + "\n")
    done: list[tuple[str, str]] = []
    unlink, mkfifo, written = os.unlink, os.mkfifo, helper._written

    def unlinked(path, *args, **kwargs):
        done.append(("unlink", str(path)))
        return unlink(path, *args, **kwargs)

    def made(path, *args, **kwargs):
        done.append(("mkfifo", str(path)))
        return mkfifo(path, *args, **kwargs)

    def wrote(path, text, ident):
        done.append(("written", str(path)))
        return written(path, text, ident)

    monkeypatch.setattr(os, "unlink", unlinked)
    monkeypatch.setattr(os, "mkfifo", made)
    monkeypatch.setattr(helper, "_written", wrote)
    monkeypatch.setattr(helper, "_started", lambda *_: 4242)
    asked = {"claude": "/usr/bin/claude", "words": [], "record": {}, "lasts": 60, "page": 0, "full": 0}
    assert helper.start(asked, files, THIS) == helper.DONE
    monkeypatch.undo()
    assert json.loads(capsys.readouterr().out) == {"started": 4242, "ended": None, "lines": []}
    steps = (("unlink", files["run"]), ("mkfifo", files["pipe"]), ("written", files["run"]))
    order = [done.index(step) for step in steps]
    assert order == sorted(order), done
    assert json.loads(Path(files["run"]).read_text()) == {"id": THIS}


@pytest.mark.parametrize(
    ("at", "record", "ended", "given", "exit", "written"),
    [
        ("pipe", THIS, None, b"first#line\r\nsecond#line\n", keeper.WRITTEN, b"first#line\n"),
        ("pipe", THIS, OTHER, b"first#line\n", keeper.WRITTEN, b"first#line\n"),
        ("pipe", THIS, THIS, b"first#line\n", keeper.ENDED, b""),
        ("pipe", OTHER, None, b"first#line\n", keeper.NOT_THIS, b""),
        ("pipe", None, None, b"first#line\n", keeper.NOT_THIS, b""),
        ("pipe", THIS, None, b"\r\nsecond#line\n", keeper.NO_LINE, b""),
        ("link", THIS, None, b"first#line\n", keeper.NOT_A_PIPE, b""),
        ("plain", THIS, None, b"first#line\n", keeper.NOT_A_PIPE, b""),
        ("folder", THIS, None, b"first#line\n", keeper.NOT_A_PIPE, None),
        ("nothing", THIS, None, b"first#line\n", keeper.NOT_A_PIPE, None),
        ("nothing", OTHER, None, b"first#line\n", keeper.NOT_THIS, None),
    ],
)
def test_the_writer_never_follows_a_link_never_makes_a_file_and_writes_the_first_line_alone(
    at, record, ended, given, exit, written, tmp_path, capsys
) -> None:
    files = _attempt_files(tmp_path)
    pipe = Path(files["pipe"])
    Path(files["out"]).write_bytes(b"said")
    if record is not None:
        Path(files["run"]).write_text(json.dumps({"id": record}))
    if ended is not None:
        Path(files["status"]).write_text(json.dumps({"id": ended, "status": 0}))
    behind = tmp_path / "elsewhere" if at == "link" else pipe
    if at in ("pipe", "link"):
        os.mkfifo(behind, 0o600)
    if at == "link":
        pipe.symlink_to(behind)
    elif at == "plain":
        pipe.write_bytes(b"")
    elif at == "folder":
        pipe.mkdir()
    reader = os.open(behind, os.O_RDONLY | os.O_NONBLOCK) if at in ("pipe", "link") else None
    try:
        assert _writer()(files["run"], files["status"], str(pipe), files["out"], THIS, io.BytesIO(given)) == exit
        if reader is not None:
            try:
                assert os.read(reader, 4096) == written
            except BlockingIOError:
                assert written == b""
    finally:
        if reader is not None:
            os.close(reader)
    assert capsys.readouterr().out == ("4\n" if exit == keeper.WRITTEN else "")
    if at == "plain":
        assert pipe.read_bytes() == b""
    if at == "nothing":
        assert not os.path.lexists(pipe)


def test_the_writer_opens_the_pipe_before_it_reads_whose_attempt_it_is(tmp_path, monkeypatch, capsys) -> None:
    files = _attempt_files(tmp_path)
    os.mkfifo(files["pipe"], 0o600)
    Path(files["run"]).write_text(json.dumps({"id": THIS}))
    opened: list[str] = []
    real = os.open

    def recorded(path, *args, **kwargs):
        opened.append(str(path))
        return real(path, *args, **kwargs)

    reader = os.open(files["pipe"], os.O_RDONLY | os.O_NONBLOCK)
    try:
        monkeypatch.setattr(os, "open", recorded)
        write = _writer()
        assert write(files["run"], files["status"], files["pipe"], files["out"], THIS, io.BytesIO(b"x\n")) == 0
        monkeypatch.undo()
        assert os.read(reader, 4096) == b"x\n"
    finally:
        os.close(reader)
    capsys.readouterr()
    assert opened[:3] == [files["pipe"], files["run"], files["status"]], opened
