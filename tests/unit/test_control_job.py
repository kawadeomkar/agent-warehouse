"""A job's unit, lib/claude_vm/control/job/ and the service's starter, lib/claude_vm/control/service/starter.py
(docs/architecture/engine/11-control.md §16.11).

The job is one process under the job's account: it takes the service's connection as descriptor 3 and its own folder as
a descriptor handed on it, every write it makes going through that descriptor and its record never through a link,
answers with its unit and invocation, and only then is handed its grant, which it redeems at the key holder itself
before it reads any secret. Its events are numbered on from the last whole line of their file, each read as soon as it
is written, a torn last line ended first. A stop, the service's cancel or systemd's SIGTERM, runs one ladder: SIGINT to
the Ansible children's groups, the grace ended as soon as none lives (X4: the literal 30 s held a step and the masters
for nothing), SIGTERM to the rest, then the job's own masters closed with -O exit before the exit record. The program
after the stop leaves systemd's result in the file the job handed the service, which writes it into the record once the
unit is gone, whatever the job wrote, and the outcome where the unit ended the job or the job wrote none (X2). A job's
sockets live in /tmp/cp of its unit's private /tmp, short enough for a 32-character VM user, never in the run's
directory (X56). The service keeps which instance runs which job, opens the grant naming it after the handshake, closes
one never redeemed, and calls a job alive while its unit runs the invocation it answered with.

Every job runs as one account (review 470): so the service takes the grant's method and arguments from what it admitted,
never from a file a job could replace; reads its own files only as regular files it owns, never waiting on a FIFO a job
put there; a job's home and temporary directory are its unit's runtime directory, a tmpfs no other job sees (L45); a
cancel after the service started again stops the job's unit; and a line the job cannot read ends it, failed, rather
than spinning its loop. No job reaches another's folder (reviews 474 and 481): the jobs' folder is out of the unit's
reach by path, each job is handed its own, and the service hands none from a jobs' folder its group can search, so `..`
from a job's descriptor leads nowhere (the job scenario, molecule/job/, holds both in real units); the job takes only a
folder and inputs its own account does not own, since under PrivateUsers=yes the service's uid reads as the overflow
uid; the result the unit leaves decides no outcome; a cancel with no connection stops only the unit that still runs the
job, and none goes on the connection before the grant is redeemed.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Generator, Iterator, Mapping
from pathlib import Path

import pytest
from test_control_jobs import _restricted

from claude_vm import route
from claude_vm.control import names
from claude_vm.control.job import drawn, main, units
from claude_vm.control.job import exit as after
from claude_vm.control.keys.client import Keys
from claude_vm.control.service import jobs, starter
from claude_vm.control.service.api import BUSY, Refused
from claude_vm.runs import children, rundir
from claude_vm.runs import job as runs
from claude_vm.runs.attached import STOP_GRACE
from claude_vm.secret import MARK, Secret
from claude_vm.text import one_line

JOB = "0123456789abcdef"
KIND = "test.kind"
UNIT = names.JOB_UNIT.replace("@", "@0-4242-990")
INVOCATION = "0f" * 16
GRANT = "grant-for-the-job"
HANDED = tuple(f"agent-warehouse-{each}123-4567-89ab-cdef-0123456789ab" for each in ("01234", "56789"))
VALUE = "hunter2-the-probe-key"
FOREVER = 30


@pytest.fixture(autouse=True)
def _filtered(monkeypatch: pytest.MonkeyPatch) -> None:
    _restricted(monkeypatch)


@pytest.fixture
def short() -> Iterator[Path]:
    with tempfile.TemporaryDirectory(prefix="l13-", dir="/tmp") as folder:
        yield Path(folder)


def _state(tmp_path: Path, method: str = KIND) -> tuple[Path, Path]:
    state, runtime = tmp_path / "jobs", tmp_path / "run"
    (state / JOB).mkdir(parents=True)
    runtime.mkdir()
    (state / JOB / jobs.INPUTS).write_text(json.dumps({"method": method, "arguments": {}}))
    return state, runtime


class Keyholder:
    """The key holder, stood in on a socket: each method answered from answers (None: refused grant.unknown), and
    written into order as it is asked."""

    def __init__(self, order: list[str], **answers: Mapping[str, object] | None) -> None:
        self.order = order
        self.answers = {
            "grant.redeem": {"job_id": JOB, "kind": KIND, "target": "lab"},
            "secret.get": {"value": VALUE, "version": 1},
            "grant.open": {"grant": GRANT},
            "grant.close": {},
            **{name.replace("_", "."): answer for name, answer in answers.items()},
        }
        self.asked: list[tuple[str, Mapping[str, object]]] = []

    async def connected(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while line := await reader.readline():
            request = json.loads(line)
            self.order.append(request["method"])
            self.asked.append((request["method"], request["params"]))
            answer = self.answers.get(request["method"])
            said = {"result": answer} if answer is not None else {"error": {"data": {"code": "grant.unknown"}}}
            writer.write(json.dumps({"jsonrpc": "2.0", "id": request["id"], **said}).encode() + b"\n")
            await writer.drain()
        writer.close()


@contextlib.asynccontextmanager
async def _serving(path: Path, connected: object) -> AsyncIterator[Path]:
    server = await asyncio.start_unix_server(connected, path=str(path))  # type: ignore[arg-type]
    try:
        yield path
    finally:
        server.close()
        await server.wait_closed()


def _handed() -> tuple[socket.socket, socket.socket]:
    """The service's end of a connection and the job's, the job's handed over as systemd hands it: as a descriptor."""
    service, job_end = socket.socketpair()
    there, here = socket.socketpair()
    with there, here, job_end:
        socket.send_fds(there, [b"connection"], [job_end.fileno()])
        _, handed, _, _ = socket.recv_fds(here, 64, 1)
    return service, main.take({"LISTEN_FDS": "1", "LISTEN_PID": str(os.getpid())}, os.getpid(), handed[0])


async def _asked(
    service: socket.socket, folder: int
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter, dict[str, object] | None, list[int]]:
    """The service's side of the handshake: the job named and its folder handed on the connection, then the job's
    answer read with the descriptors it hands back."""
    socket.send_fds(service, [main.framed({"id": JOB})], [folder])
    said, handed = await asyncio.to_thread(main.received, service, main.HANDED)
    reader, writer = await asyncio.open_unix_connection(sock=service)
    return reader, writer, said, handed


def _opened(folder: Path) -> int:
    return os.open(folder, os.O_RDONLY | os.O_DIRECTORY)


async def _said(reader: asyncio.StreamReader) -> dict[str, object]:
    return json.loads(await asyncio.wait_for(reader.readline(), 10))


def _events(folder: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in (folder / jobs.EVENTS).read_text().splitlines() if line]


@pytest.mark.anyio
async def test_the_job_answers_then_redeems_its_grant_then_reads_a_secret_and_records_its_end(
    tmp_path: Path, short: Path
) -> None:
    order: list[str] = []
    state, runtime = _state(tmp_path)
    aside = tmp_path / "aside"
    aside.write_text("another job's file\n")
    (state / JOB / runs.RECORD).symlink_to(aside)
    ended: list[int] = []
    refused: list[str] = []

    async def work(context: main.Context) -> str:
        secret = await context.secret("probe_key")
        assert secret.reveal() == VALUE
        context.emit("report", None, f"read {VALUE}", key=VALUE)
        # each child's HOME the job's home, whatever it is given; an ssh child the SSH runner's alone (review 474 E, H)
        home = [sys.executable, "-c", "import os, sys; sys.exit(os.environ['HOME'] != sys.argv[1])", context.home]
        ended.append(await (await context.start(home, env={"HOME": "/elsewhere"})).wait())
        try:
            await context.start(["/usr/bin/ssh", "-G", "x"])
        except main.Refused as refusal:
            refused.append(str(refusal))
        return "succeeded"

    service, connection = _handed()
    job = main.Job(
        connection, UNIT, invocation=INVOCATION, runtime=runtime, account=os.getuid() + 1,
        keys=short / "keys.sock", work={KIND: work}, control=str(short / "cp"), home=str(short / "home"), environ={},
    )  # fmt: skip
    where = _opened(state / JOB)
    # the jobs' folder out of the job's reach but through the descriptor handed it, as in its unit (review 474 A)
    state.chmod(0)
    try:
        async with _serving(short / "keys.sock", Keyholder(order).connected):
            running = asyncio.create_task(job.run())
            reader, writer, answer, handed = await _asked(service, where)
            order.append("answered")
            writer.write(main.framed({"grant": GRANT}))
            redeemed = await _said(reader)
            assert await asyncio.wait_for(running, 10) == 0
            writer.close()
    finally:
        state.chmod(0o700)
        os.close(where)
    kept = [os.fstat(handle) for handle in handed]
    main.close_all(handed)
    assert answer == {"unit": UNIT, "invocation": INVOCATION}
    assert redeemed == {"redeemed": True}
    assert order == ["answered", "grant.redeem", "secret.get"]
    result, events = (os.stat(path) for path in (runtime / units.RESULT, state / JOB / jobs.EVENTS))
    assert [(each.st_ino, each.st_size) for each in kept] == [(result.st_ino, 0), (events.st_ino, events.st_size)]
    assert stat.S_IMODE(result.st_mode) == main.RESULT_MODE
    assert stat.S_IMODE(os.lstat(short / "home").st_mode) == 0o700 and ended == [0]
    assert len(refused) == 1 and "the SSH runner's" in refused[0]
    # a link at the record replaced, its target never written (review 474 B)
    assert aside.read_text() == "another job's file\n" and not (state / JOB / runs.RECORD).is_symlink()
    record = json.loads((state / JOB / runs.RECORD).read_text())
    assert set(record) <= set(runs.FIELDS)
    assert (record["id"], record["verb"], record["outcome"], record["stop"]) == (JOB, KIND, "succeeded", None)
    said = _events(state / JOB)
    assert [event["seq"] for event in said] == list(range(1, len(said) + 1))
    assert [event["kind"] for event in said] == ["job.started", "report", "end"]
    assert said[1]["text"] == f"read {MARK}" and said[1]["data"] == {"key": MARK}
    assert VALUE not in (state / JOB / jobs.EVENTS).read_text() + (state / JOB / runs.RECORD).read_text()


@pytest.mark.anyio
async def test_a_job_refuses_a_handshake_that_is_not_the_service_s(tmp_path: Path) -> None:
    state, runtime = _state(tmp_path)
    for environ in ({"LISTEN_FDS": "2", "LISTEN_PID": str(os.getpid())}, {"LISTEN_FDS": "1", "LISTEN_PID": "1"}):
        with pytest.raises(main.Refused, match="no one connection"):
            main.take(environ, os.getpid())
    plain = tmp_path / "plain"
    plain.write_text("")
    # a folder of the job's own account is one a job could have made: under PrivateUsers=yes the service's uid reads as
    # the overflow uid, so the job knows the service's files only as not its own (review 481)
    for account, line, handed, said in (
        (os.getuid() + 1, {"id": "../" + JOB}, state / JOB, "named no job"),
        (os.getuid() + 1, {"id": JOB}, None, "no folder made for it"),
        (os.getuid() + 1, {"id": JOB}, plain, "no folder made for it"),
        (os.getuid(), {"id": JOB}, state / JOB, "no folder made for it"),
    ):
        service, connection = socket.socketpair()
        job = main.Job(connection, UNIT, invocation=INVOCATION, runtime=runtime, account=account, environ={})
        with service:
            if handed is None:
                service.sendall(main.framed(line))
            else:
                given = os.open(handed, os.O_RDONLY)
                socket.send_fds(service, [main.framed(line)], [given])
                os.close(given)
            with pytest.raises(main.Refused, match=said):
                await job.run()
    assert not (state / JOB / runs.RECORD).exists()
    assert main.main(["--unit"], {}) == 1


@pytest.mark.anyio
async def test_a_job_whose_connection_breaks_before_it_began_ends_in_the_named_sentence_never_the_exception(
    tmp_path: Path,
) -> None:
    """L43's fourth round (L15a's drain, found live): the service's end of a job's connection gone once the job's unit
    has it and before the job began, as across the updater's drain with the job socket stopped, ends the job failed in
    UNSTARTED_SAID, drawn.UNSTARTED its end's code, nothing run, never the bare exception (BrokenPipeError); one the
    service closes after the handshake, before it hands the grant, alike."""
    ran: list[str] = []

    async def work(context: main.Context) -> str:
        ran.append(context.method)
        return "succeeded"

    ends = []
    for case in ("answer", "grant"):
        state, runtime = _state(tmp_path / case)
        service, connection = _handed()
        job = main.Job(
            connection, UNIT, invocation=INVOCATION, runtime=runtime, account=os.getuid() + 1, work={KIND: work},
            environ={},
        )  # fmt: skip
        where = _opened(state / JOB)
        try:
            if case == "answer":
                socket.send_fds(service, [main.framed({"id": JOB})], [where])
                service.close()
                await job.run()
            else:
                running = asyncio.create_task(job.run())
                _, writer, _, handed = await _asked(service, where)
                main.close_all(handed)
                writer.close()
                await running
        finally:
            os.close(where)
        ends += [(event["text"], event["data"]) for event in _events(state / JOB) if event["kind"] == "end"]
    assert ends == [(main.UNSTARTED_SAID, {"outcome": "failed", "code": drawn.UNSTARTED})] * 2 and ran == []


def test_events_are_numbered_on_read_at_once_and_a_torn_last_line_is_ended_first(tmp_path: Path) -> None:
    where = _opened(tmp_path)
    events = main.Events.opened(where)
    assert (events.add("stage", "m1", "clone"), events.add("step", "m1", "cloned")) == (1, 2)
    first = (tmp_path / jobs.EVENTS).read_bytes()
    assert first.count(b"\n") == 2 and first.endswith(b"\n")
    with open(tmp_path / jobs.EVENTS, "ab") as torn:
        torn.write(b'{"seq":3,"time":1,"ki')
    again = main.Events.opened(where)
    assert again.add("end", None, "done", outcome="succeeded") == 3
    lines = (tmp_path / jobs.EVENTS).read_bytes().split(b"\n")
    assert lines[2] == b'{"seq":3,"time":1,"ki' and lines[-1] == b""
    notices = [jobs._notice(line) for line in lines[:-1]]
    assert [notice.seq for notice in notices if notice is not None] == [1, 2, 3]
    events.close()
    again.close()
    os.close(where)


UP = "open(sys.argv[1], 'w'); time.sleep(30)"
ANSIBLE_ENDS = f"import signal, sys, time; signal.signal(2, lambda *a: sys.exit(99)); {UP}"
ANSIBLE_STAYS = f"import signal, sys, time; signal.signal(2, signal.SIG_IGN); {UP}"
OTHER = f"import sys, time; {UP}"
SSH = "import sys, time\nwith open({log!r}, 'a') as log:\n    log.write(' '.join([repr(time.time()), *sys.argv[1:]]))\n"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("ansible", "grace", "ended", "most", "by"),
    [
        (ANSIBLE_ENDS, 5, 99, 2.5, "a person"),
        # the bound for an Ansible child that does not end at SIGINT: SIGTERM at the grace, never sooner
        (ANSIBLE_STAYS, 0.3, -signal.SIGTERM, 2.5, "a person"),
        # X3's fact 3: a job with no Ansible child stops at once, never at the grace; and systemd's SIGTERM (a stop,
        # the runtime limit) runs the same ladder as the service's cancel (review 470 M3)
        (None, 5, None, 2.5, "SIGTERM"),
    ],
)
async def test_a_stop_runs_the_ladder_over_its_own_and_a_base_run_s_children_then_closes_its_masters(
    tmp_path: Path, short: Path, ansible: str | None, grace: float, ended: int | None, most: float, by: str
) -> None:
    state, runtime = _state(tmp_path)
    control = short / "cp"
    control.mkdir()
    master = socket.socket(socket.AF_UNIX)
    master.bind(str(control / "m"))
    log = tmp_path / "ssh.log"
    ssh = tmp_path / "ssh"
    ssh.write_text(f"#!{sys.executable}\n" + SSH.format(log=str(log)))
    ssh.chmod(0o755)
    marks = [tmp_path / name for name in ("ansible", "other", "base-ansible", "base-other")]
    started: list[asyncio.subprocess.Process] = []
    base = runs.create(tmp_path / "base", "deploy", "deploy alpha", "pve", ["alpha"], {"kind": "terminal"}, True)

    async def work(context: main.Context) -> str:
        if ansible is not None:
            started.append(await context.start([sys.executable, "-c", ansible, str(marks[0])], ansible=True))
            started.append(await context.start([sys.executable, "-c", OTHER, str(marks[1])]))
            context.register(base)
            for kind, code, mark in ((children.ANSIBLE, ansible, marks[2]), (children.PROGRAM, OTHER, marks[3])):
                argv = [sys.executable, "-c", code, str(mark)]
                null = asyncio.subprocess.DEVNULL
                own = children.SESSION
                started.append(await children.start(base, argv, own, dict(os.environ), null, null, null, kind))
        await asyncio.sleep(FOREVER)
        return "succeeded"

    service, connection = _handed()
    job = main.Job(
        connection, UNIT, invocation=INVOCATION, runtime=runtime, account=os.getuid() + 1,
        work={KIND: work}, grace=grace, control=str(control), home=str(short / "home"), ssh=str(ssh), environ={},
        signals=by == "SIGTERM",
    )  # fmt: skip
    kept = signal.signal(signal.SIGTERM, lambda *_: None)
    where = _opened(state / JOB)
    try:
        running = asyncio.create_task(job.run())
        reader, writer, _, handed = await _asked(service, where)
        main.close_all(handed)
        writer.write(main.framed({"grant": None}))
        assert await _said(reader) == {"redeemed": False}
        for _ in range(200):
            if ansible is None or all(mark.exists() for mark in marks):
                break
            await asyncio.sleep(0.05)
        asked = time.monotonic()
        if by == "SIGTERM":
            os.kill(os.getpid(), signal.SIGTERM)
        else:
            writer.write(main.framed({"cancel": by}))
            await writer.drain()
        assert await asyncio.wait_for(running, 30) == 0
    finally:
        signal.signal(signal.SIGTERM, kept)
        runs.drop(base)
        os.close(where)
    took = time.monotonic() - asked
    master.close()
    writer.close()
    record = json.loads((state / JOB / runs.RECORD).read_text())
    assert (record["outcome"], record["stop"]["by"]) == ("cancelled", by)
    assert took < most if grace > most else grace <= took < grace + most
    each = [] if ended is None else [ended, -signal.SIGTERM]
    assert [process.returncode for process in started] == each + each
    stop = next(event for event in _events(state / JOB) if event["kind"] == "job.stop")
    assert stop["data"] == {"by": by, "interrupted": 0 if ansible is None else 2}
    closed = log.read_text().split()
    assert closed[1:] == ["-F", "none", "-o", f"ControlPath={control / 'm'}", "-O", "exit", "--", main.HOST]
    assert float(closed[0]) <= record["ended"]


def _spun(*_: object) -> None:
    """A loop that never yields, ended: raised where it spins."""
    raise RuntimeError("the job's loop spun without yielding")


@pytest.mark.anyio
async def test_a_line_the_job_cannot_read_ends_it_failed_and_never_spins_its_loop(tmp_path: Path, short: Path) -> None:
    state, runtime = _state(tmp_path)

    async def work(context: main.Context) -> str:
        await asyncio.sleep(FOREVER)
        return "succeeded"

    service, connection = _handed()
    job = main.Job(
        connection, UNIT, invocation=INVOCATION, runtime=runtime, account=os.getuid() + 1,
        work={KIND: work}, control=str(short / "cp"), home=str(short / "home"), environ={},
    )  # fmt: skip
    where = _opened(state / JOB)
    running = asyncio.create_task(job.run())
    reader, writer, _, handed = await _asked(service, where)
    main.close_all(handed)
    os.close(where)
    writer.write(main.framed({"grant": None}))
    await _said(reader)
    kept = signal.signal(signal.SIGALRM, _spun)
    signal.alarm(10)
    try:
        writer.write(b"x" * (main.LINE_MOST + 1) + b"\n")
        await writer.drain()
        assert await asyncio.wait_for(running, 5) == 0
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, kept)
    writer.close()
    record = json.loads((state / JOB / runs.RECORD).read_text())
    assert record["outcome"] == "failed" and "not one" in record["why"]


RESULTS = [
    ("success", "exited", "0"),
    ("exit-code", "exited", "3"),
    ("signal", "killed", "KILL"),
    ("timeout", "exited", "0"),
    ("watchdog", "killed", "KILL"),
    ("oom-kill", "killed", "KILL"),
    ("start-limit-hit", "", ""),
]


# what the unit leaves the job could have written itself, so it decides no outcome: the job's own is kept, and one that
# wrote none failed, the unit's word in its why (review 481)
@pytest.mark.parametrize("written", [None, "succeeded", "failed", "cancelled", "declined"])
def test_the_result_the_unit_leaves_decides_no_outcome(written: str | None) -> None:
    for result, code, status in [each for each in RESULTS if each[0] != units.OOM]:
        decided = starter.ended({} if written is None else {"outcome": written}, result, code, status)
        if written is not None:
            assert decided is None
        else:
            assert decided is not None and decided[0] == "failed"
            assert f"its unit left {result} ({code}, {status})" in decided[1]


@pytest.mark.parametrize("written", [None, "cancelled", "succeeded"])
def test_a_job_whose_unit_left_oom_kill_is_said_stopped_at_the_jobs_memory_bound_never_cancelled(
    written: str | None,
) -> None:
    record = {} if written is None else {"outcome": written, "why": "Stopped by SIGTERM."}
    decided = starter.ended(record, units.OOM, "killed", "KILL")
    if written == "succeeded":
        assert decided is None
    else:
        assert decided is not None and decided[0] == "failed" and "cancel" not in decided[1].lower()
        assert f"memory bound, {units.SLICE_MEMORY_MIB} MiB of {names.JOBS_SLICE}" in decided[1]


def test_a_machine_s_last_end_is_kept_with_its_stage_plain_struck_and_cut(tmp_path: Path) -> None:
    where = _opened(tmp_path)
    events = main.Events.opened(where)
    held = "held-secret-of-the-job"
    events.secrets.append(Secret(held))
    events.add("stage", "id-a", "configure")
    events.add("end", "id-a", "the first end", outcome="succeeded")
    events.add("end", "id-a", f"E: \x1b[31m{held}\x1b[0m\nno lock " + "x" * 3000, outcome="failed")
    events.add("stage", "new-1", "create")
    events.add("join", "id-b", "new-1")
    events.add("end", "id-b", "made", outcome="succeeded")
    events.add("end", "id-c", "booted", outcome="failed", stage="boot")
    events.add("stage", "id-d", "clone")
    events.add("end", None, "done", outcome="failed")
    kept, why = events.ended, str(events.ended["id-a"]["why"])
    events.close()
    os.close(where)
    assert {machine: (each["outcome"], each["stage"]) for machine, each in kept.items()} == {
        "id-a": ("failed", "configure"), "id-b": ("succeeded", "create"), "id-c": ("failed", "boot"),
    }  # fmt: skip
    assert len(why) == main.WHY_MOST and why.startswith(f"E: {MARK} no lock x") and why.endswith("…")
    assert held not in why and "\x1b" not in why and "\n" not in why


def _gone(state: Path, runtime: Path) -> starter.Units:
    """The service holding the job's files for its result and its events, as its start took them, its unit gone."""

    async def show(unit: str) -> tuple[str, str]:
        return "inactive", ""

    gone = starter.Units(folder=state, show=show)
    result = os.open(runtime / units.RESULT, os.O_RDONLY)
    events = os.open(state / JOB / jobs.EVENTS, os.O_RDWR | os.O_APPEND)
    gone.held[JOB] = starter.Held(UNIT, INVOCATION, result=result, events=events)
    return gone


@pytest.mark.anyio
async def test_the_program_after_the_stop_leaves_systemd_s_result_and_the_service_writes_it_and_an_end(
    tmp_path: Path,
) -> None:
    state, runtime = _state(tmp_path)
    folder = state / JOB
    (folder / runs.RECORD).write_text(json.dumps({"id": JOB, "pid": 1, "stop": None}))
    (folder / jobs.EVENTS).write_text('{"seq":1,"kind":"job.started"}\n{"seq":2,"kind":"job.stop"}\n{"se')
    environ = {"SERVICE_RESULT": "timeout", "EXIT_CODE": "exited", "EXIT_STATUS": "0"}
    environ["RUNTIME_DIRECTORY"] = str(runtime)
    # a job that made no file for its result, as one refused before its answer: nothing to write
    assert after.main(environ) == 0 and not (runtime / units.RESULT).exists()
    (runtime / units.RESULT).write_bytes(b"")
    assert after.main(environ) == 0
    assert json.loads((runtime / units.RESULT).read_text()) == {"result": "timeout", "code": "exited", "status": "0"}
    assert not await _gone(state, runtime).alive(JOB)
    record = json.loads((folder / runs.RECORD).read_text())
    assert record["systemd"] == {"result": "timeout", "code": "exited", "status": "0"}
    assert (record["outcome"], record["exit"]) == ("failed", 0) and "its unit left timeout" in record["why"]
    lines = (folder / jobs.EVENTS).read_text().split("\n")
    assert lines[2] == '{"se' and json.loads(lines[3])["seq"] == 3 and json.loads(lines[3])["kind"] == "end"
    # a link at the record is replaced, its target never written (review 474 B)
    aside = tmp_path / "aside"
    aside.write_text("the job's own file\n")
    (folder / runs.RECORD).unlink()
    (folder / runs.RECORD).symlink_to(aside)
    assert not await _gone(state, runtime).alive(JOB)
    assert aside.read_text() == "the job's own file\n" and not (folder / runs.RECORD).is_symlink()
    assert json.loads((folder / runs.RECORD).read_text())["systemd"]["result"] == "timeout"


@pytest.mark.anyio
@pytest.mark.parametrize("left", [b"", b"{", b"[]", b'{"result": "success", "code": 0, "status": "0"}'])
async def test_a_job_whose_unit_left_no_result_and_that_wrote_no_outcome_is_failed_with_an_end(
    tmp_path: Path, left: bytes
) -> None:
    # a job that emptied or unlinked the file for its result, or whose exit program never ran: failed, never lost
    # (review 486)
    state, runtime = _state(tmp_path)
    folder = state / JOB
    (folder / runs.RECORD).write_text(json.dumps({"id": JOB, "pid": 1, "stop": None}))
    (folder / jobs.EVENTS).write_text('{"seq":1,"kind":"job.started"}\n')
    (runtime / units.RESULT).write_bytes(left)
    assert not await _gone(state, runtime).alive(JOB)
    record = json.loads((folder / runs.RECORD).read_text())
    assert (record["outcome"], record["exit"], record["systemd"]) == ("failed", None, None)
    assert "its unit left no result" in record["why"]
    assert json.loads((folder / jobs.EVENTS).read_text().split("\n")[1])["kind"] == "end"


ENDED_BY_ITSELF = {"id": JOB, "outcome": "succeeded", "exit": 0, "ended": 1.0, "why": "Its work ended: succeeded."}


def _restarted(state: Path) -> starter.Units:
    """A service started again since the job's start: it holds none of the job's files, only the unit and invocation it
    kept in the job's folder, and systemd shows that unit collected, as it is at its end (CollectMode, X2)."""

    async def show(unit: str) -> tuple[str, str]:
        return "inactive", ""

    (state / JOB / starter.UNIT).write_text(json.dumps({"unit": UNIT, "invocation": INVOCATION}))
    return starter.Units(folder=state, show=show)


# X5's cases 2 and 4c: a job that ended by itself keeps its own end; one killed meanwhile is lost, with why and when,
# since systemd collected its unit and that unit's word with it (review 735's M1)
@pytest.mark.anyio
@pytest.mark.parametrize(("written", "state"), [(ENDED_BY_ITSELF, "succeeded"), ({"id": JOB, "stop": None}, jobs.LOST)])
async def test_a_service_started_again_writes_each_job_s_end_into_its_record(
    tmp_path: Path, written: Mapping[str, object], state: str
) -> None:
    folder, _ = _state(tmp_path)
    (folder / JOB / runs.RECORD).write_text(json.dumps(written))
    begun = time.time()
    assert not await _restarted(folder).alive(JOB)
    record = json.loads((folder / JOB / runs.RECORD).read_text())
    assert (jobs._outcome(record) or jobs.LOST, record["outcome"], record["systemd"]) == (state, state, None)
    if written is ENDED_BY_ITSELF:
        assert {key: record[key] for key in written} == written
    else:
        assert begun <= record["ended"] <= time.time() and record["exit"] is None and record["why"] == starter.UNKEPT
    # settled once: a service that settles it again writes nothing over the end it wrote
    assert not await _restarted(folder).alive(JOB)
    assert json.loads((folder / JOB / runs.RECORD).read_text()) == record


@pytest.mark.anyio
async def test_the_service_s_systemctl_is_handed_no_notify_socket(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """X5's item 7: the service's own systemctl children, under NotifyAccess=main, flooded its journal with
    notifications refused by PID; they drop NOTIFY_SOCKET and the rest as the job's children do (main.NOT_HANDED)."""
    systemctl = tmp_path / "systemctl"
    systemctl.write_text(
        f"#!{sys.executable}\nimport os, sys\n"
        "print('ActiveState=' + ' '.join(sys.argv[1:]))\n"
        f"print('InvocationID=' + ','.join(name for name in {main.NOT_HANDED!r} if name in os.environ))\n"
    )
    systemctl.chmod(0o755)
    for name in main.NOT_HANDED:
        monkeypatch.setenv(name, "1")
    assert await starter.shown(UNIT, [str(systemctl)]) == (f"{' '.join(starter.SHOWN)} -- {UNIT}", "")


@pytest.mark.anyio
async def test_a_create_s_exit_record_names_each_clone_as_it_is_sent(tmp_path: Path, short: Path) -> None:
    """X5's case 1: a create killed after its clone was sent left a record that named no clone, since the job carried
    its base runs' words in at its end alone. Each clone a registered run records is carried at once, so the record a
    kill leaves names it, and the agents' cap counts it (jobs.cloned)."""
    state, runtime = _state(tmp_path)
    runtime.chmod(0o700)
    seen: list[dict[str, object]] = []

    async def work(context: main.Context) -> str:
        made = runs.create(tmp_path / "base", "deploy", "deploy alpha", "pve", ["alpha"], {"kind": "detach"}, False)
        context.register(made)
        made.cloning("alpha", vmid=110, node="pve", source=9000)
        seen.append(json.loads((state / JOB / runs.RECORD).read_text()))
        made.uncloned("alpha", 110, sent=True)
        seen.append(json.loads((state / JOB / runs.RECORD).read_text()))
        return "succeeded"

    service, connection = _handed()
    job = main.Job(
        connection, UNIT, invocation=INVOCATION, runtime=runtime, account=os.getuid() + 1,
        work={KIND: work}, control=str(short / "cp"), environ={},
    )  # fmt: skip
    where = _opened(state / JOB)
    running = asyncio.create_task(job.run())
    reader, writer, _, handed = await _asked(service, where)
    main.close_all(handed)
    os.close(where)
    writer.write(main.framed({"grant": None}))
    await _said(reader)
    assert await asyncio.wait_for(running, 10) == 0
    writer.close()
    sent, ended = seen[0][jobs.CLONING], json.loads((state / JOB / runs.RECORD).read_text())
    assert isinstance(sent, dict) and sent["alpha"]["vmid"] == 110 and "outcome" not in seen[0]
    assert jobs.cloned(seen[0]) == jobs.cloned(seen[1]) == jobs.cloned(ended) == frozenset({"alpha"})
    assert (seen[1][jobs.CLONING], seen[1][jobs.SENT], ended["outcome"]) == ({}, ["alpha"], "succeeded")


@pytest.mark.anyio
async def test_the_work_s_temporary_directory_and_every_child_s_are_the_runtime_directory_the_unit_gave(
    tmp_path: Path, short: Path
) -> None:
    """L45: a base run's directory is made in the unit's runtime directory (rundir.parent, by tempfile's own), which is
    the job's home by default and every child's TMPDIR and HOME, whatever the child is given; tempfile's directory is
    given back once the work ends, and the job's end removes each run directory it made (review 695's L1)."""
    state, runtime = _state(tmp_path)
    runtime.chmod(0o700)
    before = tempfile.gettempdir()
    seen: dict[str, object] = {}
    directories: list[Path] = []

    async def work(context: main.Context) -> str:
        seen["parent"], seen["home"] = rundir.parent(), context.home
        made = runs.create(tmp_path / "base", "deploy", "deploy alpha", "pve", ["alpha"], {"kind": "detach"}, False)
        directories.append(rundir.make(made))
        context.register(made)
        told = [sys.executable, "-I", "-c", "import os, tempfile; print(tempfile.gettempdir(), os.environ['HOME'])"]
        child = await context.start(told, env={"TMPDIR": str(tmp_path), "HOME": "/elsewhere"}, output=True)
        seen["child"] = (await child.communicate())[0].decode().split()
        return "succeeded"

    service, connection = _handed()
    job = main.Job(
        connection, UNIT, invocation=INVOCATION, runtime=runtime, account=os.getuid() + 1,
        work={KIND: work}, control=str(short / "cp"), environ={},
    )  # fmt: skip
    where = _opened(state / JOB)
    running = asyncio.create_task(job.run())
    reader, writer, _, handed = await _asked(service, where)
    main.close_all(handed)
    os.close(where)
    writer.write(main.framed({"grant": None}))
    await _said(reader)
    assert await asyncio.wait_for(running, 10) == 0
    writer.close()
    assert seen == {"parent": str(runtime), "home": str(runtime), "child": [str(runtime), str(runtime)]}
    assert [each.parent for each in directories] == [runtime] and not directories[0].exists()
    assert tempfile.gettempdir() == before
    assert json.loads((state / JOB / runs.RECORD).read_text())["outcome"] == "succeeded"


def test_a_job_s_sockets_fit_under_tmp_cp_and_never_inside_the_run_s_directory() -> None:
    account = "u" * 32
    assert len(units.control_path(account)) == 59
    assert units.fits(account)
    inside = f"{rundir.FALLBACK}/{rundir.PREFIX}{JOB}-abcdefgh/cp"
    assert not units.CONTROL.startswith(f"{rundir.FALLBACK}/{rundir.PREFIX}")
    assert not units.fits(account, control=inside)
    assert len(units.control_path(account, control=inside).encode()) > route.SOCKET_MOST


def test_a_job_s_own_folder_is_refused_off_linux_where_no_socket_fits_and_where_it_is_not_the_job_s_alone(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection, other = socket.socketpair()
    with connection, other:
        job = main.Job(connection, UNIT, invocation=INVOCATION, runtime=tmp_path, control=str(short / "cp"))
        context = main.Context(job)
        monkeypatch.setattr(sys, "platform", "linux")
        assert context.control("u" * 32) == units.control_path("u" * 32, control=str(short / "cp"))
        assert stat.S_IMODE(os.lstat(short / "cp").st_mode) == 0o700
        with pytest.raises(main.Refused, match="no socket short enough"):
            context.control("u" * 100)
        os.chmod(short / "cp", 0o750)
        with pytest.raises(main.Refused, match="not a folder of the job's alone"):
            context.control("u")
        monkeypatch.setattr(sys, "platform", "darwin")
        with pytest.raises(main.Refused, match="a Linux unit's"):
            context.control("u")


def test_the_units_run_the_job_under_its_account_with_the_mixed_kill_and_a_stop_past_the_grace() -> None:
    every = units.units("/opt/agent-warehouse/current/.venv/bin/python")
    assert set(every) == {names.JOB_SOCKET_UNIT, names.JOB_UNIT}
    sock, service = every[names.JOB_SOCKET_UNIT].splitlines(), every[names.JOB_UNIT].splitlines()
    assert {"Accept=yes", f"SocketUser={names.SERVICE}", "SocketMode=0600"} <= set(sock)
    assert f"MaxConnections={units.CONNECTIONS}" in sock
    assert f"ListenStream={names.in_unit(names.JOB_SOCKET)}" in sock
    wanted = {
        f"User={names.JOB}",
        "KillMode=mixed",
        "OOMPolicy=kill",
        "WatchdogSignal=SIGKILL",
        "Type=notify",
        "PrivateTmp=yes",
        # each unit a user namespace of its own: one job's /proc/<pid>/fd/<n>, root and environ refused to another (481)
        "PrivateUsers=yes",
        f"Slice={names.JOBS_SLICE}",
        f"InaccessiblePaths={names.in_unit(names.JOBS_STATE)}",
        # every job is one account, /run not read-only under ProtectSystem=strict and /dev/shm the machine's: another
        # job's runtime directory and the file for its result, /run/lock and /dev/shm shared by none (481, 486)
        "ReadOnlyPaths=/run",
        "TemporaryFileSystem=/dev/shm:mode=1777,nosuid,nodev,noexec",
        f"Environment=SSH_AUTH_SOCK={names.in_unit(names.AGENT_SOCKET)}",
        # ssh starts a ProxyCommand with $SHELL, and the job's account's is nologin (L46a's Note, review 640's H2)
        "Environment=SHELL=/bin/sh",
        f"RuntimeDirectory={names.JOBS_RUNTIME}/%i",
        "RuntimeDirectoryMode=0700",
        # a job's short-lived files on the tmpfs of its runtime directory, which no other job sees (L45)
        f"TemporaryFileSystem={names.in_unit(names.JOBS_RUN)}",
        f"BindPaths={units.RUN}",
        f"Environment=HOME={units.RUN}",
        f"Environment=TMPDIR={units.RUN}",
        # no core and no swap holds a job's memory on a disk (review 533's 4 and 5)
        "LimitCORE=0",
        "CoredumpFilter=0",
        "MemorySwapMax=0",
        f"ExecStart=/opt/agent-warehouse/current/.venv/bin/python -I -m {units.MAIN} --unit %n",
        f"ExecStopPost=/opt/agent-warehouse/current/.venv/bin/python -I -m {units.EXIT}",
    }
    assert wanted <= set(service)
    assert f"TimeoutStopSec={units.STOP}" in service and units.STOP > units.GRACE == STOP_GRACE
    # the worst stop the job makes itself, the grace and every wait after it, well inside systemd's (review 470 L4)
    assert units.STOP - (units.GRACE + 3 * main.SETTLE + main.MASTER_WAIT) >= 5
    assert units.RUN == f"%t/{names.JOBS_RUNTIME}/%i" and units.CONTROL.startswith("/tmp/")
    assert names.JOB in names.GROUPS[names.API_CLIENTS] and names.JOB in names.GROUPS[names.KEY_CLIENTS]
    # the service in the jobs' group: its fchown gives inputs.json a job's folder's group, which the job reads it by
    # (the job scenario, 481; L17c)
    assert names.OWN_GROUPS == {names.JOB: (names.SERVICE,)} and set(names.OWN_GROUPS) <= set(names.ACCOUNTS)
    assert names.JOB != names.SERVICE and not any(line.startswith("StateDirectory=") for line in service)
    # no job writes the jobs' folder but through the descriptor of its own the service hands it (review 474 A)
    assert not any(line.startswith("ReadWritePaths=") for line in service)
    # remote_tmp is a folder on the managed machine, never the controller's runtime directory (review 533's 2)
    assert not any("ANSIBLE_REMOTE_TMP" in line for line in service)
    assert [line for line in service if line.startswith("BindPaths=")] == [f"BindPaths={units.RUN}"]


@pytest.mark.skipif(sys.platform != "linux" or not shutil.which("systemd-analyze"), reason="systemd reads the units")
def test_systemd_reads_both_units(tmp_path: Path) -> None:
    every = units.units(sys.executable)
    for name, text in every.items():
        (tmp_path / name).write_text(text)
    done = subprocess.run(
        ["systemd-analyze", "verify", "--man=no", *(str(tmp_path / name) for name in every)],
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    assert (done.returncode, [line for line in done.stderr.splitlines() if str(tmp_path) in line]) == (0, [])


class JobUnit:
    """The job's unit, stood in on the job socket: it answers as said (None: it ends the connection unanswered), handing
    files for its result and its events, and keeps each line the service sent and each folder it was handed."""

    def __init__(self, answer: Mapping[str, object] | None, files: list[Path], redeemed: bool = True) -> None:
        self.answer = answer
        self.files = files
        self.redeemed = redeemed
        self.got: list[dict[str, object] | None] = []
        self.folders: list[int] = []

    def connected(self, connection: socket.socket) -> None:
        with connection, contextlib.suppress(OSError):
            said, handed = main.received(connection, 1)
            self.got.append(said)
            self.folders += [os.fstat(handle).st_ino for handle in handed]
            main.close_all(handed)
            if self.answer is None:
                return
            files = [os.open(path, os.O_RDWR | os.O_CREAT, 0o600) for path in self.files]
            try:
                socket.send_fds(connection, [main.framed(self.answer)], files)
            finally:
                main.close_all(files)
            stream = connection.makefile("rb")
            self.got.append(json.loads(stream.readline()))
            connection.sendall(main.framed({"redeemed": self.redeemed}))
            while line := stream.readline():
                self.got.append(json.loads(line))


@contextlib.contextmanager
def _threaded(path: Path, connected: Callable[[socket.socket], None]) -> Generator[Path]:
    """connected served on a socket at path, a thread each connection, as a unit of systemd's takes it."""
    listening = socket.socket(socket.AF_UNIX)
    listening.bind(str(path))
    listening.listen()
    listening.settimeout(0.05)
    done = threading.Event()

    def served() -> None:
        while not done.is_set():
            with contextlib.suppress(TimeoutError):
                connection, _ = listening.accept()
                connection.settimeout(10)
                threading.Thread(target=connected, args=(connection,), daemon=True).start()

    serving = threading.Thread(target=served, daemon=True)
    serving.start()
    try:
        yield path
    finally:
        done.set()
        serving.join(5)
        listening.close()


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("answer", "redeemed", "refused"),
    [
        ({"unit": UNIT, "invocation": INVOCATION}, True, None),
        ({"unit": UNIT, "invocation": INVOCATION}, False, "did not redeem"),
        # past MaxConnections= the connect succeeds and the connection is reset unanswered (X2's J3)
        (None, True, "before it answered"),
    ],
)
async def test_the_service_opens_the_grant_for_the_unit_that_answered_and_tells_a_job_alive_by_its_invocation(
    tmp_path: Path, short: Path, answer: Mapping[str, object] | None, redeemed: bool, refused: str | None
) -> None:
    state, _ = _state(tmp_path, "a.kind.a.job.wrote")
    state.chmod(starter.JOBS_MODE)
    order: list[str] = []
    shown = {UNIT: ("active", INVOCATION)}
    clock = [0.0]
    granted: list[tuple[str, Mapping[str, object]]] = []
    stopped: list[str] = []

    async def show(unit: str) -> tuple[str, str]:
        return shown.get(unit, ("inactive", ""))

    async def stop(unit: str) -> bool:
        stopped.append(unit)
        return True

    def grants(method: str, arguments: Mapping[str, object]) -> tuple[str, str]:
        granted.append((method, arguments))
        return names.READ_STATUS, "lab"

    stand_in, keys = JobUnit(answer, [tmp_path / "result", tmp_path / "events"], redeemed), Keyholder(order)
    made = {
        "folder": state, "path": short / "job.sock", "keys": short / "keys.sock",
        "grants": grants, "show": show, "stop": stop, "clock": lambda: clock[0],
    }  # fmt: skip
    by = "a person " * 1000
    with _threaded(short / "job.sock", stand_in.connected):
        async with _serving(short / "keys.sock", keys.connected):
            units_ = starter.Units(**made)  # type: ignore[arg-type]
            await _started(units_, refused, by, stand_in)
            assert await units_.alive(JOB)
            clock[0] = starter.PENDING + 1
            shown[UNIT] = ("inactive", "")
            assert not await units_.alive(JOB)
    opened = [params for method, params in keys.asked if method == "grant.open"]
    # the service hands the job its own folder before anything else (review 474 A)
    assert stand_in.folders == [(state / JOB).stat().st_ino]
    if answer is None:
        assert (opened, stand_in.got, stopped) == ([], [{"id": JOB}], [])
        return
    # the grant from what the service admitted, never from the inputs a job could have put in their place (470 H2)
    assert granted == [(KIND, {"target": "lab"})]
    # with the machines the service handed it, by identity, fixed in the grant as it is opened (review 640's H1)
    hosts = ",".join(HANDED)
    assert opened == [{"job_id": JOB, "kind": names.READ_STATUS, "target": "lab", "unit": UNIT, "hosts": hosts}]
    assert stand_in.got[:2] == [{"id": JOB}, {"grant": GRANT}]
    assert ("grant.close" in order) == (not redeemed)
    # a unit that answered and then failed its start is stopped: nothing runs that the service said did not (470 L6)
    assert stopped == ([] if redeemed else [UNIT])
    assert json.loads((state / JOB / starter.UNIT).read_text()) == {"unit": UNIT, "invocation": INVOCATION}
    if redeemed:
        assert stand_in.got[2:] == [{"cancel": one_line(by, main.BY_MOST)}]
        again = starter.Units(**made)  # type: ignore[arg-type]
        shown[UNIT] = ("deactivating", INVOCATION)
        assert await again.alive(JOB)
        # a service started again holds no connection of the job's: its cancel stops the job's unit (470 M4)
        assert await again.cancel(JOB, "a person") and stopped == [UNIT]
        # but never a unit of that name that runs another invocation (474 D)
        shown[UNIT] = ("active", "1f" * 16)
        assert not await again.cancel(JOB, "a person") and stopped == [UNIT]
        assert not await again.alive(JOB)


async def _started(units_: starter.Units, refused: str | None, by: str, stand_in: JobUnit) -> None:
    if refused is not None:
        with pytest.raises(starter.NotStarted, match=refused):
            await units_.start(JOB, units_.folder / JOB, KIND, {"target": "lab"}, hosts=HANDED)
        return
    await units_.start(JOB, units_.folder / JOB, KIND, {"target": "lab"}, hosts=HANDED)
    assert await units_.cancel(JOB, by)
    for _ in range(200):
        if len(stand_in.got) > 2:
            break
        await asyncio.sleep(0.01)


async def _cancelled_at(
    at: str, folder: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[list[bool], list[str], list[dict[str, object] | None]]:
    """A start through a stand-in unit, a cancel asked at its await at: what each cancel said, the units stopped and
    what the job read on its connection."""
    loop = asyncio.get_running_loop()
    state = folder / "jobs"
    (state / JOB).mkdir(parents=True)
    state.chmod(starter.JOBS_MODE)
    stopped: list[str] = []
    sent: list[bool] = []

    async def show(unit: str) -> tuple[str, str]:
        return ("active", INVOCATION) if unit == UNIT and not stopped else ("inactive", "")

    async def stop(unit: str) -> bool:
        stopped.append(unit)
        return True

    units_ = starter.Units(
        folder=state, path=short / f"{at}.sock", keys=short / "keys.sock", show=show, stop=stop,
        grants=lambda method, arguments: (names.READ_STATUS, "lab"),
    )  # fmt: skip

    async def cancelled() -> None:
        sent.append(await units_.cancel(JOB, "a person"))

    def threaded(function: Callable[..., object], point: str) -> Callable[..., object]:
        def gated(*args: object) -> object:
            found = function(*args)
            if point == at:
                asyncio.run_coroutine_threadsafe(cancelled(), loop).result(10)
            return found

        return gated

    def awaited(function: Callable[..., Awaitable[object]], point: str) -> Callable[..., Awaitable[object]]:
        async def gated(*args: object) -> object:
            if point == at:
                await cancelled()
            return await function(*args)

        return gated

    monkeypatch.setattr(starter, "_handshake", threaded(starter._handshake, "handshake"))
    monkeypatch.setattr(starter, "_kept", threaded(starter._kept, "kept"))
    monkeypatch.setattr(units_, "_opened", awaited(units_._opened, "opened"))
    monkeypatch.setattr(units_, "_answer", awaited(units_._answer, "answer"))
    stand_in = JobUnit({"unit": UNIT, "invocation": INVOCATION}, [folder / "result", folder / "events"])
    try:
        with _threaded(short / f"{at}.sock", stand_in.connected):
            async with _serving(short / "keys.sock", Keyholder([]).connected):
                await units_.start(JOB, state / JOB, KIND, {"target": "lab"})
                for _ in range(500):
                    if len(stand_in.got) > 2:
                        break
                    await asyncio.sleep(0.01)
                units_._forget(JOB)
    finally:
        monkeypatch.undo()
    return sent, stopped, stand_in.got


@pytest.mark.anyio
async def test_a_cancel_during_a_start_reaches_the_job_after_its_grant(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 2026-12-24's O2: a Ctrl-C in the first seconds after aw destroy or aw deploy at a controller. A cancel
    asked at each await of Units.start, the handshake's before the service knows the unit, is sent: kept, and written
    on the job's connection once its grant is redeemed (never before it, which the job would read as its grant), so the
    job ends cancelled by its own ladder, and its unit is never stopped under a start that then fails."""
    read = [{"id": JOB}, {"grant": GRANT}, {"cancel": "a person"}]
    for at in ("handshake", "kept", "opened", "answer"):
        assert await _cancelled_at(at, tmp_path / at, short, monkeypatch) == ([True], [], read), at


@pytest.mark.anyio
async def test_the_service_hands_no_folder_from_a_jobs_folder_its_group_can_reach(tmp_path: Path, short: Path) -> None:
    state, _ = _state(tmp_path)
    # the group's search of the jobs' folder is a road from any job's descriptor to every other job's folder (481)
    for mode in (0o2770, 0o2750, 0o2710, 0o700):
        state.chmod(mode)
        units_ = starter.Units(folder=state, path=short / "job.sock", keys=short / "keys.sock")
        with pytest.raises(starter.NotStarted, match="2700"):
            await units_.start(JOB, state / JOB, KIND, {})
    state.chmod(starter.JOBS_MODE)
    assert stat.S_IMODE(state.stat().st_mode) == starter.JOBS_MODE


@pytest.mark.anyio
async def test_a_stopped_job_socket_refuses_the_start_as_a_busy_controller_and_holds_the_job_no_longer(
    tmp_path: Path, short: Path
) -> None:
    """X21's finding 2: the updater stops the job socket across its switch, its file then gone (RemoveOnStop=yes) or,
    where one is left, refusing; either connect is the controller busy, never a start that may have happened, so the
    job is alive no longer at once and its locks free for the start asked again. A path gone is the starter busy
    (review 551's M1), which admission asks before it writes a job."""
    state, _ = _state(tmp_path)
    state.chmod(starter.JOBS_MODE)
    busy = []
    with socket.socket(socket.AF_UNIX) as left:
        left.bind(str(short / "left.sock"))
        for path in (short / "gone.sock", short / "left.sock"):
            units_ = starter.Units(folder=state, path=path, keys=short / "keys.sock")
            busy.append(units_.busy())
            with pytest.raises(Refused) as refused:
                await units_.start(JOB, state / JOB, KIND, {})
            assert refused.value.code == BUSY and not await units_.alive(JOB), path.name
    assert busy == [True, False]


@pytest.mark.anyio
async def test_the_unit_s_state_and_invocation_are_read_from_systemctl_show(tmp_path: Path) -> None:
    """A unit's state and invocation, and whether the key holder is past its start limit (card L46p), as systemctl
    show says: systemd 255 leaves the service's Result at its last failure (exit-code) and its socket's at
    service-start-limit-hit (review 658's H1, read on a lane's user manager)."""
    systemctl = tmp_path / "systemctl"
    asked = tmp_path / "asked"
    systemctl.write_text(
        f"#!{sys.executable}\nimport sys\n"
        f"open({str(asked)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
        "if sys.argv[-1] == 'gone.service': sys.exit(1)\n"
        "results = {'aw-keys.socket': 'service-start-limit-hit', 'aw-keys.service': 'exit-code'}\n"
        "if '--property=Result' in sys.argv: print(results[sys.argv[-1]]); sys.exit(0)\n"
        f"print('InvocationID={INVOCATION}'); print('ActiveState=active')\n"
    )
    systemctl.chmod(0o755)
    assert await starter.shown(UNIT, [str(systemctl)]) == ("active", INVOCATION)
    with pytest.raises(RuntimeError, match="ended with exit 1"):
        await starter.shown("gone.service", [str(systemctl)])
    assert await starter.stopped(UNIT, [str(systemctl)])
    assert not await starter.stopped("gone.service", [str(systemctl)])
    assert asked.read_text().splitlines()[2:] == [f"stop --no-block -- {UNIT}", "stop --no-block -- gone.service"]
    assert await starter.limited(names.KEYS_SOCKET_UNIT, [str(systemctl)])
    assert not await starter.limited(names.KEYS_UNIT, [str(systemctl)])
    assert asked.read_text().splitlines()[-1] == f"show --property=Result --value -- {names.KEYS_UNIT}"


def _released(*fifos: Path) -> None:
    """A reader or a writer held in open on each of fifos let go: the other end opened and closed at once."""
    for fifo in fifos:
        with contextlib.suppress(OSError):
            reading = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)
            with contextlib.suppress(OSError):
                os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))
            os.close(reading)


@pytest.mark.anyio
async def test_the_service_and_the_job_read_only_regular_files_of_their_owner_and_never_wait_on_a_fifo(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    read_in: list[threading.Thread] = []
    found = starter._found

    def watched(folder: Path) -> starter.Held | None:
        read_in.append(threading.current_thread())
        return found(folder)

    monkeypatch.setattr(starter, "_found", watched)
    folder = tmp_path / JOB
    folder.mkdir()
    fifo, result = folder / starter.UNIT, folder / units.RESULT
    os.mkfifo(fifo)
    os.mkfifo(result)
    release = threading.Timer(3, _released, [fifo, result])
    release.start()
    try:
        units_ = starter.Units(folder=tmp_path, path=short / "job.sock", keys=short / "keys.sock")
        begun = time.monotonic()
        # a job's FIFO where the service keeps which unit runs it: passed over at once, the service's loop never held
        assert await asyncio.wait_for(units_.alive(JOB), 2) is False
        assert time.monotonic() - begun < 1 and read_in and threading.main_thread() not in read_in
        assert main.document(fifo, os.getuid()) == {}
        # the program after the stop, the file for its result a FIFO: refused, and no wait until its unit's stop bound
        begun = time.monotonic()
        assert after.main({"RUNTIME_DIRECTORY": str(folder)}) == 1
        assert time.monotonic() - begun < 1
    finally:
        release.cancel()
        _released(fifo, result)
    regular, linked, large = folder / "regular.json", folder / "linked.json", folder / "large.json"
    regular.write_text(json.dumps({"method": KIND}))
    linked.symlink_to(regular)
    large.write_text(json.dumps({"method": "x" * jobs.RECORD_MOST}))
    assert main.document(regular, os.getuid()) == {"method": KIND}
    # a file another account made, as a job's planted before the service's own: not the service's word
    assert main.document(regular, os.getuid() + 1) == {}
    assert main.document(linked, os.getuid()) == main.document(large, os.getuid()) == {}
    os.mkfifo(folder / jobs.EVENTS)
    where = _opened(folder)
    try:
        with pytest.raises(main.Refused, match="no file of events"):
            main.Events.opened(where)
    finally:
        os.close(where)


@pytest.mark.anyio
async def test_a_key_holder_that_does_not_answer_is_refused_within_the_bound(short: Path) -> None:
    async def silent(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.read()
        writer.close()

    async with _serving(short / "keys.sock", silent):
        keys = await Keys.connect(short / "keys.sock", wait=0.2)
        begun = time.monotonic()
        try:
            with pytest.raises(Refused, match="internal"):
                await asyncio.wait_for(keys.ask("grant.redeem", {"grant": GRANT}), 5)
            # its late answer never taken for a later call's: the connection closed, each later call refused (474 C)
            assert keys.writer.is_closing()
            with pytest.raises(Refused, match="internal"):
                await asyncio.wait_for(keys.ask("secret.get", {"name": "probe_key"}), 0.1)
        finally:
            await keys.aclose()
        assert time.monotonic() - begun < 2
