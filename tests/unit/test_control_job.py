"""A job's unit, lib/claude_vm/control/job/ and the service's starter, lib/claude_vm/control/service/starter.py
(docs/architecture/engine/11-control.md §16.11).

The job is one process under the job's account: it takes the service's connection as descriptor 3, answers with its
unit and invocation, and only then is handed its grant, which it redeems at the key holder itself before it reads any
secret. Its events are numbered on from the last whole line of their file, each read as soon as it is written, a torn
last line ended first. A stop, the service's cancel or systemd's SIGTERM, runs one ladder: SIGINT to the Ansible
children's groups, the grace ended as soon as none lives (X4: the literal 30 s held a step and the masters for nothing),
SIGTERM to the rest, then the job's own masters closed with -O exit before the exit record. The program after the stop
writes systemd's result into the record whatever the job wrote, and the outcome where the unit ended the job or the job
wrote none (X2). A job's sockets live in /tmp/cp of its unit's private /tmp, short enough for a 32-character VM user,
never in the run's directory (X56). The service keeps which instance runs which job, opens the grant naming it after the
handshake, closes one never redeemed, and calls a job alive while its unit runs the invocation it answered with.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import AsyncIterator, Iterator, Mapping
from pathlib import Path

import pytest

from claude_vm import route
from claude_vm.control import names
from claude_vm.control.job import exit as after
from claude_vm.control.job import main, units
from claude_vm.control.service import jobs, starter
from claude_vm.runs import job as runs
from claude_vm.runs import rundir
from claude_vm.runs.attached import STOP_GRACE
from claude_vm.secret import MARK

JOB = "0123456789abcdef"
KIND = "test.kind"
UNIT = names.JOB_UNIT.replace("@", "@0-4242-990")
INVOCATION = "0f" * 16
GRANT = "grant-for-the-job"
VALUE = "hunter2-the-probe-key"
FOREVER = 30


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

    async def work(context: main.Context) -> str:
        secret = await context.secret("probe_key")
        assert secret.reveal() == VALUE
        context.emit("report", None, f"read {VALUE}", key=VALUE)
        return "succeeded"

    service, connection = _handed()
    job = main.Job(
        connection, UNIT, invocation=INVOCATION, runtime=runtime, service=os.getuid(), state=state,
        keys=short / "keys.sock", work={KIND: work}, control=str(short / "cp"),
        undumpable=lambda: order.append("undumpable"), environ={},
    )  # fmt: skip
    async with _serving(short / "keys.sock", Keyholder(order).connected):
        running = asyncio.create_task(job.run())
        reader, writer = await asyncio.open_unix_connection(sock=service)
        writer.write(main.framed({"job": JOB}))
        answer = await _said(reader)
        order.append("answered")
        writer.write(main.framed({"grant": GRANT}))
        redeemed = await _said(reader)
        assert await asyncio.wait_for(running, 10) == 0
        writer.close()
    assert answer == {"unit": UNIT, "invocation": INVOCATION}
    assert redeemed == {"redeemed": True}
    assert order == ["answered", "undumpable", "grant.redeem", "secret.get"]
    assert (runtime / units.MARKER).read_text() == f"{JOB}\n"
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
    for uid, line, said in (
        (os.getuid() + 1, {"job": JOB}, "not the service's"),
        (os.getuid(), {"job": "../" + JOB}, "named no job"),
        (os.getuid(), {"job": "fedcba9876543210"}, "has no folder"),
    ):
        service, connection = socket.socketpair()
        job = main.Job(connection, UNIT, invocation=INVOCATION, runtime=runtime, service=uid, state=state, environ={})
        with service:
            service.sendall(main.framed(line))
            with pytest.raises(main.Refused, match=said):
                await job.run()
    assert not (state / JOB / runs.RECORD).exists()
    assert main.main(["--unit"], {}) == 1


def test_events_are_numbered_on_read_at_once_and_a_torn_last_line_is_ended_first(tmp_path: Path) -> None:
    events = main.Events(tmp_path)
    assert (events.add("stage", "m1", "clone"), events.add("step", "m1", "cloned")) == (1, 2)
    first = (tmp_path / jobs.EVENTS).read_bytes()
    assert first.count(b"\n") == 2 and first.endswith(b"\n")
    with open(tmp_path / jobs.EVENTS, "ab") as torn:
        torn.write(b'{"seq":3,"time":1,"ki')
    again = main.Events(tmp_path)
    assert again.add("end", None, "done", outcome="succeeded") == 3
    lines = (tmp_path / jobs.EVENTS).read_bytes().split(b"\n")
    assert lines[2] == b'{"seq":3,"time":1,"ki' and lines[-1] == b""
    notices = [jobs._notice(line) for line in lines[:-1]]
    assert [notice.seq for notice in notices if notice is not None] == [1, 2, 3]
    events.close()
    again.close()


UP = "open(sys.argv[1], 'w'); time.sleep(30)"
ANSIBLE_ENDS = f"import signal, sys, time; signal.signal(2, lambda *a: sys.exit(99)); {UP}"
ANSIBLE_STAYS = f"import signal, sys, time; signal.signal(2, signal.SIG_IGN); {UP}"
OTHER = f"import sys, time; {UP}"
SSH = "import sys, time\nwith open({log!r}, 'a') as log:\n    log.write(' '.join([repr(time.time()), *sys.argv[1:]]))\n"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("ansible", "grace", "ended", "most"),
    [
        (ANSIBLE_ENDS, 5, 99, 2.5),
        # the bound for an Ansible child that does not end at SIGINT: SIGTERM at the grace, never sooner
        (ANSIBLE_STAYS, 0.3, -signal.SIGTERM, 2.5),
        # X3's fact 3: a job with no Ansible child stops at once, never at the grace
        (None, 5, None, 2.5),
    ],
)
async def test_a_cancel_runs_the_ladder_and_closes_the_job_s_masters_before_its_record(
    tmp_path: Path, short: Path, ansible: str | None, grace: float, ended: int | None, most: float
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
    marks = [tmp_path / "ansible", tmp_path / "other"]
    started: list[asyncio.subprocess.Process] = []

    async def work(context: main.Context) -> str:
        if ansible is not None:
            started.append(await context.start([sys.executable, "-c", ansible, str(marks[0])], ansible=True))
            started.append(await context.start([sys.executable, "-c", OTHER, str(marks[1])]))
        await asyncio.sleep(FOREVER)
        return "succeeded"

    service, connection = _handed()
    job = main.Job(
        connection, UNIT, invocation=INVOCATION, runtime=runtime, service=os.getuid(), state=state,
        work={KIND: work}, grace=grace, control=str(control), ssh=str(ssh), environ={},
    )  # fmt: skip
    running = asyncio.create_task(job.run())
    reader, writer = await asyncio.open_unix_connection(sock=service)
    writer.write(main.framed({"job": JOB}))
    await _said(reader)
    writer.write(main.framed({"grant": None}))
    assert await _said(reader) == {"redeemed": False}
    for _ in range(200):
        if ansible is None or all(mark.exists() for mark in marks):
            break
        await asyncio.sleep(0.05)
    asked = time.monotonic()
    writer.write(main.framed({"cancel": "a person"}))
    await writer.drain()
    assert await asyncio.wait_for(running, 30) == 0
    took = time.monotonic() - asked
    master.close()
    writer.close()
    record = json.loads((state / JOB / runs.RECORD).read_text())
    assert (record["outcome"], record["stop"]["by"]) == ("cancelled", "a person")
    assert took < most if grace > most else grace <= took < grace + most
    assert [process.returncode for process in started] == ([] if ended is None else [ended, -signal.SIGTERM])
    stop = next(event for event in _events(state / JOB) if event["kind"] == "job.stop")
    assert stop["data"] == {"by": "a person", "interrupted": 0 if ansible is None else 1}
    closed = log.read_text().split()
    assert closed[1:] == ["-F", "none", "-o", f"ControlPath={control / 'm'}", "-O", "exit", "--", names.DIRECTORY]
    assert float(closed[0]) <= record["ended"]


@pytest.mark.parametrize(
    ("written", "result", "code", "status", "outcome", "why"),
    [
        (None, "success", "exited", "0", "failed", "ended without saying how: systemd says success (exited, 0)"),
        (None, "exit-code", "exited", "3", "failed", "systemd says exit-code (exited, 3)"),
        (None, "signal", "killed", "KILL", "failed", "systemd says signal (killed, KILL)"),
        (None, "core-dump", "dumped", "ABRT", "failed", "systemd says core-dump (dumped, ABRT)"),
        (None, "start-limit-hit", "", "", "failed", "systemd says start-limit-hit"),
        ("cancelled", "timeout", "exited", "0", "failed", "a time limit of its unit"),
        ("failed", "watchdog", "killed", "KILL", "failed", "its unit's watchdog"),
        ("cancelled", "oom-kill", "killed", "KILL", "failed", "want of memory"),
        ("cancelled", "success", "exited", "0", None, None),
        ("succeeded", "timeout", "exited", "0", None, None),
        ("declined", "exit-code", "exited", "1", None, None),
    ],
)
def test_the_program_after_the_stop_reads_each_of_systemd_s_results(
    written: str | None, result: str, code: str, status: str, outcome: str | None, why: str | None
) -> None:
    decided = after.ended({} if written is None else {"outcome": written}, result, code, status)
    if outcome is None:
        assert decided is None
    else:
        assert decided is not None and decided[0] == outcome and why in decided[1]


def test_the_program_after_the_stop_writes_systemd_s_result_and_an_end_after_a_torn_line(tmp_path: Path) -> None:
    state, runtime = _state(tmp_path)
    folder = state / JOB
    (folder / runs.RECORD).write_text(json.dumps({"id": JOB, "outcome": "cancelled", "why": "Stopped by SIGTERM."}))
    (folder / jobs.EVENTS).write_text('{"seq":1,"kind":"job.started"}\n{"seq":2,"kind":"job.stop"}\n{"se')
    environ = {"SERVICE_RESULT": "timeout", "EXIT_CODE": "exited", "EXIT_STATUS": "0"}
    assert after.main({**environ, "RUNTIME_DIRECTORY": str(runtime)}, state) == 0
    assert json.loads((folder / runs.RECORD).read_text())["outcome"] == "cancelled"
    (runtime / units.MARKER).write_text(f"{JOB}\n")
    assert after.main({**environ, "RUNTIME_DIRECTORY": str(runtime)}, state) == 0
    record = json.loads((folder / runs.RECORD).read_text())
    assert record["systemd"] == {"result": "timeout", "code": "exited", "status": "0"}
    assert (record["outcome"], record["exit"]) == ("failed", 0) and "time limit" in record["why"]
    lines = (folder / jobs.EVENTS).read_text().split("\n")
    assert lines[2] == '{"se' and json.loads(lines[3])["seq"] == 3 and json.loads(lines[3])["kind"] == "end"


def test_a_job_s_sockets_fit_under_tmp_cp_and_never_inside_the_run_s_directory() -> None:
    account = "u" * 32
    assert len(units.control_path(account)) == 59
    assert units.fits(account)
    inside = f"{rundir.FALLBACK}/{rundir.PREFIX}{JOB}-abcdefgh/cp"
    assert not units.CONTROL.startswith(f"{rundir.FALLBACK}/{rundir.PREFIX}")
    assert not units.fits(account, control=inside)
    assert len(units.control_path(account, control=inside).encode()) > route.SOCKET_MOST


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
        "WatchdogSignal=SIGKILL",
        "Type=notify",
        "PrivateTmp=yes",
        f"Slice={names.JOBS_SLICE}",
        f"ReadWritePaths={names.in_unit(names.JOBS_STATE)}",
        f"Environment=HOME={names.in_unit(names.JOBS_RUN)}/%i",
        f"Environment=ANSIBLE_REMOTE_TMP={units.REMOTE_TMP}",
        f"RuntimeDirectory={names.JOBS_RUNTIME}/%i",
        f"ExecStart=/opt/agent-warehouse/current/.venv/bin/python -I -m {units.MAIN} --unit %n",
        f"ExecStopPost=/opt/agent-warehouse/current/.venv/bin/python -I -m {units.EXIT}",
    }
    assert wanted <= set(service)
    assert f"TimeoutStopSec={units.STOP}" in service and units.STOP > units.GRACE == STOP_GRACE
    assert units.REMOTE_TMP.startswith("/tmp/") and units.CONTROL.startswith("/tmp/")
    assert names.JOB in names.GROUPS[names.API_CLIENTS] and names.JOB in names.GROUPS[names.KEY_CLIENTS]
    assert names.JOB != names.SERVICE and not any(line.startswith("StateDirectory=") for line in service)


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
    """The job's unit, stood in on the job socket: it answers as said (None: it ends the connection unanswered) and
    keeps each line the service sent."""

    def __init__(self, answer: Mapping[str, object] | None, redeemed: bool = True) -> None:
        self.answer = answer
        self.redeemed = redeemed
        self.got: list[dict[str, object]] = []

    async def connected(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.got.append(json.loads(await reader.readline()))
        if self.answer is None:
            writer.close()
            return
        writer.write(main.framed(self.answer))
        self.got.append(json.loads(await reader.readline()))
        writer.write(main.framed({"redeemed": self.redeemed}))
        while line := await reader.readline():
            self.got.append(json.loads(line))
        writer.close()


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
    state, _ = _state(tmp_path)
    order: list[str] = []
    shown = {UNIT: ("active", INVOCATION)}
    clock = [0.0]

    async def show(unit: str) -> tuple[str, str]:
        return shown.get(unit, ("inactive", ""))

    stand_in, keys = JobUnit(answer, redeemed), Keyholder(order)
    made = {
        "folder": state, "path": short / "job.sock", "keys": short / "keys.sock",
        "grants": lambda method, arguments: (names.READ_STATUS, "lab"), "show": show, "clock": lambda: clock[0],
    }  # fmt: skip
    async with _serving(short / "job.sock", stand_in.connected), _serving(short / "keys.sock", keys.connected):
        units_ = starter.Units(**made)  # type: ignore[arg-type]
        if refused is not None:
            with pytest.raises(starter.NotStarted, match=refused):
                await units_.start(JOB, state / JOB)
        else:
            await units_.start(JOB, state / JOB)
            assert await units_.cancel(JOB, "a person")
            for _ in range(200):
                if len(stand_in.got) > 2:
                    break
                await asyncio.sleep(0.01)
        assert await units_.alive(JOB)
        clock[0] = starter.PENDING + 1
        shown[UNIT] = ("inactive", "")
        assert not await units_.alive(JOB)
    opened = [params for method, params in keys.asked if method == "grant.open"]
    if answer is None:
        assert (opened, stand_in.got) == ([], [{"job": JOB}])
        return
    assert opened == [{"job_id": JOB, "kind": names.READ_STATUS, "target": "lab", "unit": UNIT}]
    assert stand_in.got[:2] == [{"job": JOB}, {"grant": GRANT}]
    assert ("grant.close" in order) == (not redeemed)
    assert json.loads((state / JOB / starter.UNIT).read_text()) == {"unit": UNIT, "invocation": INVOCATION}
    if redeemed:
        assert stand_in.got[2:] == [{"cancel": "a person"}]
        again = starter.Units(**made)  # type: ignore[arg-type]
        shown[UNIT] = ("deactivating", INVOCATION)
        assert await again.alive(JOB)
        shown[UNIT] = ("active", "1f" * 16)
        assert not await again.alive(JOB)


@pytest.mark.anyio
async def test_the_unit_s_state_and_invocation_are_read_from_systemctl_show(tmp_path: Path) -> None:
    systemctl = tmp_path / "systemctl"
    systemctl.write_text(
        f"#!{sys.executable}\nimport sys\n"
        "if sys.argv[-1] == 'gone.service': sys.exit(1)\n"
        f"print('InvocationID={INVOCATION}'); print('ActiveState=active')\n"
    )
    systemctl.chmod(0o755)
    assert await starter.shown(UNIT, [str(systemctl)]) == ("active", INVOCATION)
    with pytest.raises(RuntimeError, match="ended with exit 1"):
        await starter.shown("gone.service", [str(systemctl)])
