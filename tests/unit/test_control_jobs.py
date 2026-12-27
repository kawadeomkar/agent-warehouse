"""Jobs in the service's store, lib/claude_vm/control/service/jobs.py (docs/architecture/engine/11-control.md §16.11).

A job-starting call names its whole lock set and is admitted in one transaction that refuses a revoked device, answers
a device's repeat of its request_id with the job already made and refuses one with other arguments, refuses a conflict
at once with the holder's job, and writes the job, its lock rows and its audit row, all of them or none. A job ends,
its state and the deletion of its lock rows in one transaction, once its unit is gone, from its exit record (the base's
job.json), lost where it has none: never from its row alone, nor while its unit lives. A failed look at a job is said
and looked at again. validate_only writes nothing. One follower relays a job's numbered events from a sequence number,
in the service's own process and as notices on a connection, which follows a bounded number of jobs, an agent's its own.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import errno
import functools
import json
import os
import socket
import sqlite3
import stat
import sys
import tempfile
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import FrameType

import pytest
from test_control_approvals import BY_COMPUTER

import claude_vm
from claude_vm.control import names
from claude_vm.control.names import Role
from claude_vm.control.service import api, jobs, store
from claude_vm.runs import job as runs

SET_ID = stat.S_ISUID | stat.S_ISGID
STEP = 0.01
TEMPLATE = "template:pve"
METHODS = frozenset({"hello", "deploy", "rebuild", jobs.FOLLOW, jobs.CANCEL})
LAPTOP = api.Caller(METHODS, 1000, Role.BRIDGE, "laptop1")
AGENT = api.Caller(METHODS, 1000, Role.BRIDGE, "agent1")
STAGES = ["clone", "configure"]


def _deploy(arguments: Mapping[str, object]) -> jobs.Locks:
    named = arguments.get("names")
    machines = named if isinstance(named, list) else ["default"]
    return {TEMPLATE: jobs.Mode.SHARED, **{f"machine:{name}": jobs.Mode.EXCLUSIVE for name in machines}}


DEPLOY = jobs.Plan(_deploy, lambda arguments: STAGES)
REBUILD = jobs.Plan(lambda arguments: {TEMPLATE: jobs.Mode.EXCLUSIVE}, lambda arguments: ["template"])
PRODUCT = os.path.dirname(claude_vm.__file__) + os.sep
# where each call systemd's RestrictSUIDSGID= filters takes its mode (X30's B0)
FILTERED = {"chmod": 1, "fchmod": 1, "lchmod": 1, "mkdir": 1, "mknod": 1, "mkfifo": 1, "open": 2}


@pytest.fixture(autouse=True)
def _filtered(monkeypatch: pytest.MonkeyPatch) -> None:
    _restricted(monkeypatch)


def _restricted(monkeypatch: pytest.MonkeyPatch) -> None:
    """os's calls of the product's that make or set a setuid or setgid mode refused EPERM, as RestrictSUIDSGID= refuses
    a chmod, mkdir, mknod (a FIFO's too) and an open with O_CREAT under the service's and the jobs' units (X30's B0);
    a test's own calls are let through."""

    def refusing(name: str, call: Callable[..., object], at: int) -> Callable[..., object]:
        def called(*given: object, **named: object) -> object:
            mode = named.get("mode", given[at] if len(given) > at else 0)
            flags = named.get("flags", given[1] if len(given) > 1 else 0) if name == "open" else os.O_CREAT
            asked = isinstance(mode, int) and mode & SET_ID and isinstance(flags, int) and flags & os.O_CREAT
            if asked and _product(sys._getframe(1)):
                raise PermissionError(errno.EPERM, "Operation not permitted")
            return call(*given, **named)

        return called

    for name, at in FILTERED.items():
        if hasattr(os, name):
            monkeypatch.setattr(os, name, refusing(name, getattr(os, name), at))


def _product(frame: FrameType | None) -> bool:
    while frame is not None and not frame.f_code.co_filename.startswith(PRODUCT):
        frame = frame.f_back
    return frame is not None


class StandIn:
    """The job's unit, stood in: a task of this process that does what the test sends it, appending bytes to the job's
    event file, writing the base's record with an outcome and ending, or ending with no record; a look at a job in
    failing raises, once; busy while stopped is set."""

    def __init__(self) -> None:
        self.started: list[str] = []
        self.units: dict[str, asyncio.Task[None]] = {}
        self.sent: dict[str, asyncio.Queue[tuple[str, bytes]]] = {}
        self.failing: set[str] = set()
        self.cancelled: list[tuple[str, str]] = []
        self.stopped = False

    async def start(
        self, job: str, folder: Path, method: str, arguments: Mapping[str, object], hosts: tuple[str, ...] = ()
    ) -> None:
        self.started.append(job)
        self.sent[job] = asyncio.Queue()
        self.units[job] = asyncio.create_task(self._unit(folder, self.sent[job]))

    def busy(self) -> bool:
        return self.stopped

    async def alive(self, job: str) -> bool:
        if job in self.failing:
            self.failing.discard(job)
            raise OSError("the unit's manager did not answer")
        return job in self.units and not self.units[job].done()

    async def cancel(self, job: str, by: str) -> bool:
        self.cancelled.append((job, by))
        return True

    def append(self, job: str, *lines: bytes) -> None:
        for line in lines:
            self.sent[job].put_nowait(("append", line))

    def end(self, job: str, outcome: str | None) -> None:
        self.sent[job].put_nowait(("end", (outcome or "").encode()))

    async def _unit(self, folder: Path, sent: asyncio.Queue[tuple[str, bytes]]) -> None:
        while True:
            what, said = await sent.get()
            if what == "append":
                with open(folder / jobs.EVENTS, "ab") as handle:
                    handle.write(said)
                continue
            if said:
                (folder / runs.RECORD).write_text(json.dumps({"outcome": said.decode()}))
            return


def _event(seq: int) -> bytes:
    return json.dumps({"seq": seq, "kind": "step", "text": f"step {seq}"}).encode() + b"\n"


def _audit(connection: sqlite3.Connection, act: jobs.Act) -> None:
    connection.execute(
        "INSERT INTO audit (at, device, account, operation, job, outcome, prev_hash, hash) "
        "VALUES (0, ?, ?, ?, ?, ?, x'', x'')",
        (act.device, act.role or "-", act.method, act.job, act.outcome),
    )


def _in(state: str, connection: sqlite3.Connection) -> None:
    connection.execute(
        "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at) VALUES (?, 'deploy', ?, ?, '{}', 0)",
        (state, state, state),
    )


def _put(connection: sqlite3.Connection) -> None:
    for name, kind in (("laptop1", "computer"), ("agent1", "agent")):
        connection.execute(
            "INSERT OR IGNORE INTO devices (name, kind, public_key, fingerprint, added_at, enrolled_by)"
            f" VALUES (?, ?, ?, ?, 0, {BY_COMPUTER})",
            (name, kind, f"ssh-ed25519 {name}", f"SHA256:{name}"),
        )


@dataclass
class Service:
    store: store.Store
    jobs: jobs.Jobs
    api: api.Api
    unit: StandIn
    folder: Path
    faults: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])

    async def ask(self, method: str, caller: api.Caller = LAPTOP, **params: object) -> dict[str, object]:
        return await self.api.dispatch(api.Request(method, params), caller)

    async def started(self, method: str = "deploy", caller: api.Caller = LAPTOP, **params: object) -> str:
        reply = await self.ask(method, caller, **params)
        result = reply["result"]
        assert isinstance(result, dict)
        return str(result["id"])

    async def rows(self, query: str) -> list[tuple[object, ...]]:
        return await self.store.read(lambda connection: connection.execute(query).fetchall())

    async def until(self, job: str, state: str) -> None:
        for _ in range(1000):
            if await self.jobs.state(job) == state:
                return
            await asyncio.sleep(STEP)
        raise AssertionError(f"{job} never reached {state}")


@contextlib.asynccontextmanager
async def _service(
    tmp_path: Path, unit: StandIn | None = None, audit: jobs.Audit = _audit, raising: bool = False
) -> AsyncIterator[Service]:
    folder = tmp_path / "jobs"
    folder.mkdir(exist_ok=True)
    unit = unit or StandIn()
    faults: list[tuple[str, str]] = []

    def fault(job: str, error: BaseException) -> None:
        faults.append((job, str(error)))
        if raising:
            raise RuntimeError("the fault hook failed")

    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(_put)
        made = jobs.Jobs(opened, unit, audit, folder, STEP, fault=fault)
        operations = (made.operation("deploy", "deploy", DEPLOY), made.operation("rebuild", None, REBUILD))
        operations += (made.operation(names.READ_STATUS, None, jobs.Plan(lambda arguments: {}, lambda given: [])),)
        try:
            served = api.Api("3.1.0", (*operations, made.follower(), made.canceller(unit.cancel)))
            yield Service(opened, made, served, unit, folder, faults)
        finally:
            await made.aclose()


def _code(reply: Mapping[str, object]) -> object:
    error = reply.get("error")
    return error["data"]["code"] if isinstance(error, dict) else None


def _seq(line: Mapping[str, object]) -> object:
    params = line.get("params")
    return params.get("seq") if isinstance(params, dict) else None


def _holder(reply: Mapping[str, object]) -> object:
    error = reply["error"]
    assert isinstance(error, dict)
    return error["data"]["holder"]


@pytest.mark.anyio
async def test_a_repeat_of_a_request_id_is_the_job_already_made_and_one_with_other_arguments_is_refused(
    tmp_path: Path,
) -> None:
    async with _service(tmp_path) as service:
        job = await service.started(request_id="r1", names=["alpha"])
        again = await service.ask("deploy", request_id="r1", names=["alpha"])
        other = await service.ask("deploy", request_id="r1", names=["beta"])
        another = await service.ask("rebuild", request_id="r1")
        unasked = await service.ask("deploy", names=["alpha"])
        formless = await service.ask("deploy", request_id="r 1", names=["alpha"])
        elsewhere = await service.ask("deploy", AGENT, request_id="r1", names=["alpha"])
        agent_s = await service.started(caller=dataclasses.replace(AGENT, agent=True), request_id="r1", names=["beta"])
        acts = await service.rows("SELECT device, account, operation, job, outcome FROM audit ORDER BY seq")
        made = await service.rows("SELECT id, kind, state, request_id, device FROM jobs ORDER BY device")
    assert again == {"result": {"id": job, "state": "running"}}
    assert [_code(other), _code(another)] == ["request.reused", "request.reused"]
    assert [_code(unasked), _code(formless)] == ["deploy.request_id:type", "deploy.request_id:value"]
    assert (_code(elsewhere), _holder(elsewhere)) == ("lock.held", job)
    assert service.unit.started == [job, agent_s]
    assert made == [(job, "deploy", "running", "r1", 1), (agent_s, "deploy", "running", "r1", 2)]
    assert acts == [
        (1, "bridge", "deploy", job, "admitted"),
        (1, "bridge", "deploy", None, "request.reused"),
        (1, "bridge", "rebuild", None, "request.reused"),
        (2, "bridge", "deploy", None, "lock.held"),
        (2, "bridge", "deploy", agent_s, "admitted"),
    ]
    inputs, agent_s_inputs = (json.loads((service.folder / each / jobs.INPUTS).read_text()) for each in (job, agent_s))
    assert inputs == {"method": "deploy", "arguments": {"names": ["alpha"]}}
    assert agent_s_inputs == {"method": "deploy", "arguments": {"names": ["beta"]}, jobs.AGENT: True}


@pytest.mark.anyio
async def test_a_start_while_the_job_socket_is_stopped_is_refused_busy_before_its_admission_binding_nothing(
    tmp_path: Path,
) -> None:
    """Review 551's M1: while the updater's switch has the job socket stopped, a job-starting request is refused
    controller.busy before its admission, its refusal audited alone: no job row, no lock row, its request_id bound to
    nothing, so the same request asked once the socket is back starts its job; a repeat of one admitted before is still
    that job."""
    async with _service(tmp_path) as service:
        job = await service.started(request_id="r0", names=["beta"])
        service.unit.stopped = True
        refused = await service.ask("deploy", request_id="r1", names=["alpha"])
        again = await service.ask("deploy", request_id="r0", names=["beta"])
        held = (await service.rows("SELECT count(*) FROM jobs"), await service.rows("SELECT count(*) FROM job_locks"))
        service.unit.stopped = False
        started = await service.started(request_id="r1", names=["alpha"])
        acts = await service.rows("SELECT job, outcome FROM audit ORDER BY seq")
    error = refused["error"]
    assert isinstance(error, dict) and (_code(refused), error["message"]) == (api.BUSY, api.ERRORS[api.BUSY].message)
    assert again == {"result": {"id": job, "state": "running"}} and held == ([(1,)], [(2,)])
    assert service.unit.started == [job, started]
    assert acts == [(job, "admitted"), (None, api.BUSY), (started, "admitted")]


@pytest.mark.anyio
async def test_two_exclusive_requests_for_one_machine_the_second_refused_with_the_first_s_job(tmp_path: Path) -> None:
    async with _service(tmp_path) as service:
        first = await service.started(request_id="r1", names=["alpha"])
        second = await service.ask("deploy", request_id="r2", names=["alpha"])
        held = await service.rows("SELECT job, resource, mode FROM job_locks ORDER BY resource")
        (service.folder / first / runs.RECORD).write_text(json.dumps({"outcome": "cancelled"}))
        living = await service.jobs.settle(first)
        recorded = await service.ask("deploy", request_id="r4", names=["alpha"])
        service.unit.end(first, "succeeded")
        await service.until(first, "succeeded")
        left = await service.rows("SELECT job FROM job_locks")
        third = await service.ask("deploy", request_id="r3", names=["alpha"])
    assert (_code(second), _holder(second)) == ("lock.held", first)
    assert (living, _code(recorded), _holder(recorded)) == (None, "lock.held", first)
    assert held == [(first, "machine:alpha", "exclusive"), (first, TEMPLATE, "shared")]
    assert left == []
    assert _code(third) is None


@pytest.mark.anyio
async def test_a_host_s_template_is_shared_by_its_clones_and_held_whole_by_a_rebuild(tmp_path: Path) -> None:
    async with _service(tmp_path) as service:
        clones = [await service.started(request_id=f"c{n}", names=[name]) for n, name in enumerate(("alpha", "beta"))]
        refused = await service.ask("rebuild", request_id="r1")
        for clone in clones:
            service.unit.end(clone, "succeeded")
            await service.until(clone, "succeeded")
        rebuild = await service.started("rebuild", request_id="r2")
        clone = await service.ask("deploy", request_id="c3", names=["gamma"])
    assert (_code(refused), _holder(refused)) == ("lock.held", min(clones))
    assert (_code(clone), _holder(clone)) == ("lock.held", rebuild)


@pytest.mark.anyio
async def test_the_store_itself_refuses_a_second_exclusive_row_for_one_resource_and_a_state_it_has_not_got(
    tmp_path: Path,
) -> None:
    def put(*rows: tuple[str, str, str]) -> Callable[[sqlite3.Connection], None]:
        def work(connection: sqlite3.Connection) -> None:
            for job, resource, mode in rows:
                connection.execute(
                    "INSERT OR IGNORE INTO jobs (id, kind, state, request_id, arguments, created_at) "
                    "VALUES (?, 'deploy', 'running', ?, '{}', 0)",
                    (job, job),
                )
                connection.execute("INSERT INTO job_locks VALUES (?, ?, ?)", (job, resource, mode))

        return work

    async with _service(tmp_path) as service:
        await service.store.write(put(("a", "machine:alpha", "exclusive"), ("a", TEMPLATE, "shared")))
        await service.store.write(put(("b", TEMPLATE, "shared"), ("b", "machine:beta", "exclusive")))
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            await service.store.write(put(("c", "machine:alpha", "exclusive")))
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            await service.store.write(
                lambda connection: connection.execute(
                    "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at) "
                    "VALUES ('d', 'deploy', 'starting', 'd', '{}', 0)"
                )
            )
        for state in jobs.STATES:
            await service.store.write(functools.partial(_in, state))
        assert len(await service.rows("SELECT id FROM jobs WHERE id NOT IN ('a', 'b')")) == len(jobs.STATES)
        plan = await service.store.read(
            lambda connection: connection.execute(f"EXPLAIN QUERY PLAN {jobs._REPEAT}", (1, "r1")).fetchall()
        )
    assert [row[-1].split(" (")[0] for row in plan] == ["SEARCH jobs USING INDEX jobs_request"]


@pytest.mark.anyio
async def test_a_job_its_lock_rows_and_its_audit_row_are_written_together_or_not_at_all(tmp_path: Path) -> None:
    def failing(connection: sqlite3.Connection, act: jobs.Act) -> None:
        _audit(connection, act)
        if act.outcome == "admitted":
            raise sqlite3.OperationalError("the audit row is refused")

    async with _service(tmp_path, audit=failing) as service:
        reply = await service.ask("deploy", request_id="r1", names=["alpha"])
        left = [await service.rows(f"SELECT * FROM {table}") for table in ("jobs", "job_locks", "audit")]
    assert _code(reply) == "internal"
    assert left == [[], [], []]
    assert service.unit.started == []
    assert list(service.folder.iterdir()) == []


@pytest.mark.anyio
async def test_a_device_revoked_after_its_caller_was_admitted_starts_no_job(tmp_path: Path) -> None:
    """A revoke closes its device's connections, but a request already in its handler runs on with the caller it was
    admitted as: the transaction that would admit its job reads the device again and refuses it."""
    async with _service(tmp_path) as service:
        await service.store.write(lambda connection: connection.execute("UPDATE devices SET revoked_at = 1"))
        started = await service.ask("deploy", request_id="r1", names=["alpha"])
        checked = await service.ask("deploy", request_id="r2", names=["alpha"], validate_only=True)
        unknown = await service.ask("deploy", api.Caller(METHODS, device="nobody1"), request_id="r3")
        made = await service.rows("SELECT * FROM jobs")
        acts = await service.rows("SELECT device, outcome FROM audit")
    assert [_code(started), _code(checked), _code(unknown)] == ["method.not_admitted"] * 3
    assert made == []
    assert acts == [(1, "method.not_admitted"), (None, "method.not_admitted")]


@pytest.mark.anyio
async def test_validate_only_says_the_locks_the_refusals_from_live_state_and_the_stages_and_writes_nothing(
    tmp_path: Path,
) -> None:
    async with _service(tmp_path) as service:
        holder = await service.started(request_id="r1", names=["alpha"])
        before = await service.store.read(lambda connection: list(connection.iterdump()))
        taken = await service.ask("deploy", names=["alpha"], validate_only=True)
        free = await service.ask("deploy", request_id="r1", names=["beta"], validate_only=True)
        after = await service.store.read(lambda connection: list(connection.iterdump()))
    assert taken == {
        "result": {
            "locks": [
                {"resource": "machine:alpha", "mode": "exclusive"},
                {"resource": TEMPLATE, "mode": "shared"},
            ],
            "refusals": [{"code": "lock.held", "holder": holder, "resource": "machine:alpha", "kind": "deploy"}],
            "stages": STAGES,
        }
    }
    result = free["result"]
    assert isinstance(result, dict) and result["refusals"] == []
    assert after == before
    assert service.unit.started == [holder]
    assert [path.name for path in service.folder.iterdir()] == [holder]


@pytest.mark.anyio
async def test_a_service_restarted_closes_a_job_whose_unit_is_gone_and_watches_one_whose_unit_runs(
    tmp_path: Path,
) -> None:
    unit = StandIn()
    async with _service(tmp_path, unit) as service:
        running = await service.started(request_id="r1", names=["alpha"])
        gone = await service.started(request_id="r2", names=["beta"])
    unit.end(gone, None)
    await unit.units[gone]
    async with _service(tmp_path, unit) as service:
        states = await service.jobs.recover()
        held = await service.rows("SELECT DISTINCT job FROM job_locks")
        unit.end(running, "failed")
        await service.until(running, "failed")
        left = await service.rows("SELECT job FROM job_locks")
        acts = await service.rows("SELECT job, outcome FROM audit WHERE device IS NULL ORDER BY seq")
    assert states == {running: "running", gone: "lost"}
    assert held == [(running,)]
    assert left == []
    assert acts == [(gone, "lost"), (running, "failed")]


@pytest.mark.anyio
async def test_a_job_s_outcome_is_never_taken_from_its_row_alone(tmp_path: Path) -> None:
    """The row says what the service last knew, and a job may end, or its unit die, while the service is down; so at
    start each open job whose unit is gone is closed from its exit record, the base's job.json, and is lost only where
    it has none, which a row that says running cannot tell; one whose unit lives stays open, a record written or not."""
    found = {
        "a000000000000001": ("running", "failed", False, "failed"),
        "a000000000000002": ("running", None, True, "running"),
        "a000000000000003": ("running", None, False, "lost"),
        "a000000000000004": ("admitted", "succeeded", False, "succeeded"),
        "a000000000000005": ("admitted", None, True, "running"),
        "a000000000000006": ("cancelling", "cancelled", True, "cancelling"),
        "a000000000000007": ("running", "", False, "lost"),
    }
    unit = StandIn()

    def put(connection: sqlite3.Connection) -> None:
        for job, (state, _, _, _) in found.items():
            _in(state, connection)
            connection.execute("UPDATE jobs SET id = ?, request_id = ? WHERE id = ?", (job, job, state))

    async with _service(tmp_path, unit) as service:
        await service.store.write(put)
        for job, (_, outcome, alive, _) in found.items():
            (service.folder / job).mkdir()
            if outcome is not None:
                (service.folder / job / runs.RECORD).write_text(json.dumps({"verb": "deploy", "outcome": outcome}))
            if alive:
                await unit.start(job, service.folder / job, "deploy", {})
        states = await service.jobs.recover()
        rows = dict(await service.rows("SELECT id, state FROM jobs"))
        for job in unit.units:
            unit.end(job, None)
    assert states == rows == {job: state for job, (_, _, _, state) in found.items()}


async def _until(done: Callable[[], bool]) -> None:
    for _ in range(1000):
        if done():
            return
        await asyncio.sleep(STEP)
    raise AssertionError("never done")


async def _followed(service: Service, job: str, after: int, most: int) -> list[jobs.Notice]:
    said: list[jobs.Notice] = []
    async with contextlib.aclosing(service.jobs.follow(job, after)) as following:
        async for notice in following:
            said.append(notice)
            if len(said) == most:
                break
    return said


@pytest.mark.anyio
async def test_a_follower_that_follows_again_from_a_sequence_number_misses_nothing_and_sees_nothing_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second follower reads the file while its last line is torn, and again once the job has ended it."""
    reads: list[int] = []

    def tail(path: Path, start: int, most: int) -> bytes:
        reads.append(start)
        return read(path, start, most)

    read = jobs._tail
    monkeypatch.setattr(jobs, "_tail", tail)
    async with _service(tmp_path) as service:
        job = await service.started(request_id="r1", names=["alpha"])
        third = _event(3)
        service.unit.append(job, _event(1), b"not json\n", _event(2), third[:9])
        first = await _followed(service, job, 0, 2)
        events = service.folder / job / jobs.EVENTS
        await _until(lambda: events.read_bytes().endswith(third[:9]))
        reads.clear()
        async with contextlib.aclosing(service.jobs.follow(job, first[-1].seq)) as following:
            pending = asyncio.ensure_future(anext(following))
            await _until(lambda: bool(reads))
            service.unit.append(job, third[9:], _event(2), _event(4))
            service.unit.end(job, "succeeded")
            rest = [await pending, *[notice async for notice in following]]
        state = await service.jobs.state(job)
    assert [notice.seq for notice in first + rest] == [1, 2, 3, 4]
    assert rest[0].event == {"kind": "step", "text": "step 3"}
    assert state == "succeeded"


async def _line(reader: asyncio.StreamReader) -> dict[str, object]:
    return json.loads(await asyncio.wait_for(reader.readline(), 10))


@contextlib.asynccontextmanager
async def _connected(path: Path) -> AsyncIterator[tuple[asyncio.StreamReader, asyncio.StreamWriter]]:
    reader, writer = await asyncio.open_unix_connection(str(path))
    try:
        yield reader, writer
    finally:
        writer.close()


def _follow(ident: int, job: str, **params: object) -> bytes:
    message = {"jsonrpc": "2.0", "id": ident, "method": jobs.FOLLOW, "params": {"id": job, **params}}
    return json.dumps(message).encode() + b"\n"


@pytest.mark.anyio
async def test_a_follower_through_the_socket_is_answered_then_sent_each_event_once_and_the_job_s_end(
    tmp_path: Path,
) -> None:
    async def admit(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> api.Caller:
        return LAPTOP

    async def until(reader: asyncio.StreamReader, done: Callable[[dict[str, object]], bool]) -> list[dict[str, object]]:
        lines = [await _line(reader)]
        while not done(lines[-1]):
            lines.append(await _line(reader))
        return lines

    async with _service(tmp_path) as service:
        job = await service.started(request_id="r1", names=["alpha"])
        service.unit.append(job, _event(1), _event(2))
        with tempfile.TemporaryDirectory(prefix="jobs-", dir="/tmp") as where:
            path = Path(where) / "s"
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.bind(str(path))
                sock.listen()
                async with await api.serve(sock, service.api, admit):
                    async with _connected(path) as (reader, writer):
                        writer.write(_follow(1, job))
                        first = await until(reader, lambda line: _seq(line) == 2)
                    service.unit.append(job, _event(3))
                    service.unit.end(job, "succeeded")
                    async with _connected(path) as (reader, writer):
                        writer.write(_follow(2, "0123456789abcdef") + _follow(3, "x") + _follow(4, job, after=2))
                        refused = [_code(await _line(reader)), _code(await _line(reader))]
                        second = await until(reader, lambda line: line.get("method") == jobs.END)
    assert first[0] == {"jsonrpc": "2.0", "id": 1, "result": {"id": job, "after": 0}}
    assert second[0] == {"jsonrpc": "2.0", "id": 4, "result": {"id": job, "after": 2}}
    events = [line["params"] for line in first[1:] + second[1:-1]]
    assert events == [{"id": job, "seq": seq, "event": {"kind": "step", "text": f"step {seq}"}} for seq in (1, 2, 3)]
    assert second[-1] == {"jsonrpc": "2.0", "method": jobs.END, "params": {"id": job, "state": "succeeded"}}
    assert refused == [jobs.UNKNOWN, "job.follow.id:value"]


@pytest.mark.anyio
async def test_a_follow_asked_with_no_connection_to_send_on_is_refused(tmp_path: Path) -> None:
    async with _service(tmp_path) as service:
        job = await service.started(request_id="r1", names=["alpha"])
        reply = await service.ask(jobs.FOLLOW, id=job)
    assert _code(reply) == "method.not_admitted"


@pytest.mark.anyio
@pytest.mark.parametrize("after", [False, True], ids=["before-its-first-write", "after-its-first-write"])
async def test_a_lock_is_checked_in_the_transaction_that_writes_the_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, after: bool
) -> None:
    """A rebuild asked for while a clone is admitted, before the clone's first write or after it, and the clone: one of
    the two is admitted and the other refused with its job, wherever a lock check was split from the job's write."""
    async with _service(tmp_path) as service:
        write = service.store.write
        cut: list[dict[str, object]] = []

        async def racing(work: Callable[[sqlite3.Connection], object]) -> object:
            if not after and not cut:
                cut.append({})
                cut[0] = await service.ask("rebuild", request_id="r1")
            done = await write(work)
            if after and not cut:
                cut.append({})
                cut[0] = await service.ask("rebuild", request_id="r1")
            return done

        monkeypatch.setattr(service.store, "write", racing)
        clone = await service.ask("deploy", request_id="c1", names=["alpha"])
        made = await service.rows("SELECT id FROM jobs")
    refused = [reply for reply in (clone, cut[0]) if _code(reply) == "lock.held"]
    assert len(made) == len(refused) == 1
    assert _holder(refused[0]) == made[0][0]


@pytest.mark.anyio
async def test_a_failed_look_at_a_job_is_said_and_its_watch_and_a_restart_go_on(tmp_path: Path) -> None:
    unit = StandIn()
    refused: list[str | None] = []

    def audit(connection: sqlite3.Connection, act: jobs.Act) -> None:
        if act.outcome == "succeeded" and not refused:
            refused.append(act.job)
            raise sqlite3.OperationalError("the audit row is refused")
        _audit(connection, act)

    async with _service(tmp_path, unit, audit, raising=True) as service:
        first = await service.started(request_id="r1", names=["alpha"])
        unit.failing.add(first)
        unit.end(first, "succeeded")
        await service.until(first, "succeeded")
        watched = list(service.faults)
        later = [await service.started(request_id=f"r{n}", names=[f"m{n}"]) for n in (2, 3)]
    for job in later:
        unit.end(job, None)
        await unit.units[job]
    unit.failing.add(later[0])
    async with _service(tmp_path, unit, raising=True) as service:
        states = await service.jobs.recover()
        await service.until(later[0], "lost")
        restarted = list(service.faults)
    assert watched == [(first, "the unit's manager did not answer"), (first, "the audit row is refused")]
    assert states == {later[0]: "running", later[1]: "lost"}
    assert restarted == [(later[0], "the unit's manager did not answer")]


@pytest.mark.anyio
@pytest.mark.parametrize("umask", [0o022, 0o077])
async def test_a_job_s_folder_is_its_group_s_whatever_the_umask_and_nothing_in_it_is_followed_or_waited_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, umask: int
) -> None:
    """Under the unit's RestrictSUIDSGID= no write of the service's asks a setuid or setgid mode: the job's folder
    takes the jobs' folder's group from its setgid at mkdir, and inputs.json is given that group, never by a chmod that
    keeps a setgid bit, which the filter refuses and every job is lost at its launch (X30's B0, card L17c)."""
    jobs_folder = tmp_path / "jobs"
    jobs_folder.mkdir(mode=0o700)
    group = next((each for each in os.getgroups() if each != os.getegid()), os.getegid())
    os.chown(jobs_folder, -1, group)
    os.chmod(jobs_folder, 0o2770)
    # the group asked, held where the account has no second group (review 556's L1)
    chowned: list[int] = []
    fchown = os.fchown
    monkeypatch.setattr(os, "fchown", lambda handle, uid, gid: chowned.append(gid) or fchown(handle, uid, gid))
    kept = os.umask(umask)
    try:
        async with _service(tmp_path) as service:
            job = await service.started(request_id="r1", names=["alpha"])
    finally:
        os.umask(kept)
    folder = jobs_folder / job
    assert chowned == [group]
    assert (folder.stat().st_gid, (folder / jobs.INPUTS).stat().st_gid) == (group, group)
    outside = tmp_path / "outside"
    outside.write_text(json.dumps({"seq": 1, "outcome": "succeeded"}) + "\n")
    linked, piped = tmp_path / "linked", tmp_path / "piped"
    for made in (linked, piped):
        made.mkdir()
    for name in (runs.RECORD, jobs.EVENTS, jobs.INPUTS):
        (linked / name).symlink_to(outside)
        os.mkfifo(piped / name)
    handle = os.open(linked, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with pytest.raises(FileExistsError):
            jobs._new(handle, jobs.INPUTS, b"{}\n", jobs.INPUTS_MODE, os.getegid())
    finally:
        os.close(handle)
    # the sticky bit: a job, every one the same account, replaces no file of the service's here (review 470 H2)
    assert stat.S_IMODE(folder.stat().st_mode) == jobs.FOLDER_MODE | stat.S_ISVTX
    assert stat.S_IMODE((folder / jobs.INPUTS).stat().st_mode) == jobs.INPUTS_MODE
    elsewhere, swapped, shut, padded = (tmp_path / name for name in ("elsewhere", "swapped", "shut", "padded"))
    for made in (elsewhere, shut, padded):
        made.mkdir()
    for name in (runs.RECORD, jobs.EVENTS):
        (elsewhere / name).write_text(outside.read_text())
    swapped.symlink_to(elsewhere)
    (shut / runs.RECORD).write_text(outside.read_text())
    os.chmod(shut / runs.RECORD, 0)
    sizes: list[str | None] = []
    for size in (jobs.RECORD_MOST, jobs.RECORD_MOST + 1):
        (padded / runs.RECORD).write_text(json.dumps({"outcome": "succeeded"}).ljust(size))
        sizes.append(jobs._outcome(jobs._record(padded)))
    with tempfile.TemporaryDirectory(prefix="jobs-", dir="/tmp") as where:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as bound:
            bound.bind(str(Path(where) / runs.RECORD))
            unopened = jobs._outcome(jobs._record(Path(where)))
    assert jobs._outcome(jobs._record(elsewhere)) == "succeeded"
    assert [jobs._outcome(jobs._record(where)) for where in (linked, piped, swapped, shut)] + [unopened] == [None] * 5
    assert [jobs._tail(where, 0, 100) for where in (linked, piped, swapped)] == [b""] * 3
    assert sizes == ["succeeded", None]
    assert json.loads(outside.read_text()) == {"seq": 1, "outcome": "succeeded"}


@pytest.mark.anyio
async def test_a_follower_reads_the_job_s_row_before_its_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A job that ends between a read of its file and the next read of its row has each event written before its end
    said."""
    reads: list[int] = []
    ended: list[str] = []

    def tail(path: Path, start: int, most: int) -> bytes:
        reads.append(start)
        return read(path, start, most)

    read = jobs._tail
    monkeypatch.setattr(jobs, "_tail", tail)
    async with _service(tmp_path) as service:
        job = await service.started(request_id="r1", names=["alpha"])
        events, state = service.folder / job / jobs.EVENTS, service.jobs.state
        service.unit.append(job, _event(1))
        await _until(lambda: events.exists() and events.read_bytes() == _event(1))

        async def ending(asked: str) -> str | None:
            if reads and not ended:
                ended.append(asked)
                with open(events, "ab") as handle:
                    handle.write(_event(2))
                await service.store.write(functools.partial(jobs._close, _audit, job, "succeeded", 0))
            return await state(asked)

        monkeypatch.setattr(service.jobs, "state", ending)
        said = await _followed(service, job, 0, 10)
        service.unit.end(job, None)
    assert [notice.seq for notice in said] == [1, 2]
    assert ended == [job]


@pytest.mark.anyio
async def test_a_follower_holds_its_id_to_a_job_s_form_reads_in_pieces_and_passes_over_a_line_past_its_most(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(jobs, "READ_MOST", 7)
    monkeypatch.setattr(jobs, "LINE_MOST", 64)
    long = json.dumps({"seq": 9, "text": "x" * 80}).encode() + b"\n"
    async with _service(tmp_path) as service:
        job = await service.started(request_id="r1", names=["alpha"])
        service.unit.append(job, _event(1), long, _event(2), long, long, _event(3))
        service.unit.end(job, "succeeded")
        said = await _followed(service, job, 0, 10)
        with pytest.raises(ValueError, match="no job's ID"):
            await anext(service.jobs.follow("../outside"))
    assert [notice.seq for notice in said] == [1, 2, 3]


@contextlib.asynccontextmanager
async def _notices() -> AsyncIterator[tuple[api.Notices, asyncio.StreamReader]]:
    ours, theirs = socket.socketpair()
    reader, their_writer = await asyncio.open_unix_connection(sock=theirs)
    _, writer = await asyncio.open_unix_connection(sock=ours)
    notices = api.Notices(writer)
    try:
        yield notices, reader
    finally:
        notices.end()
        for each in (writer, their_writer):
            each.close()
            with contextlib.suppress(ConnectionError):
                await each.wait_closed()


@pytest.mark.anyio
async def test_a_connection_follows_a_job_once_so_many_at_once_and_an_agent_only_the_jobs_its_device_admitted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(jobs, "FOLLOWS_MOST", 2)
    async with _service(tmp_path) as service, _notices() as (laptop, _), _notices() as (agent, _):
        made = [await service.started(request_id=f"r{n}", names=[f"m{n}"]) for n in range(3)]
        own = await service.started(caller=AGENT, request_id="r1", names=["m9"])
        by_laptop = [await service.ask(jobs.FOLLOW, replace(LAPTOP, notices=laptop), id=job) for job in [*made, own]]
        again = await service.ask(jobs.FOLLOW, replace(LAPTOP, notices=laptop), id=made[0])
        by_agent = [await service.ask(jobs.FOLLOW, replace(AGENT, notices=agent), id=job) for job in (made[0], own)]
        await service.store.write(lambda connection: connection.execute("UPDATE devices SET revoked_at = 1"))
        revoked = await service.ask(jobs.FOLLOW, replace(LAPTOP, notices=agent), id=made[1])
    assert [_code(reply) for reply in by_laptop] == [None, None, jobs.FOLLOWS, jobs.FOLLOWS]
    assert _code(again) == jobs.FOLLOWED
    assert [_code(reply) for reply in by_agent] == [jobs.UNKNOWN, None]
    assert _code(revoked) == "method.not_admitted"


@pytest.mark.anyio
async def test_a_relay_that_ends_for_any_cause_says_job_ended(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A line holding a number past a float's range is passed over; a follower that fails is said and ends its relay
    with job.ended, the job's state as its row holds it."""

    def failing(line: bytes) -> jobs.Notice | None:
        raise RuntimeError("the follower failed")

    async with _service(tmp_path) as service, _notices() as (notices, reader):
        job = await service.started(request_id="r1", names=["alpha"])
        service.unit.append(job, _event(1), b'{"seq": 2, "size": 1e999}\n', _event(3))
        reply = await service.ask(jobs.FOLLOW, replace(LAPTOP, notices=notices), id=job)
        lines = [await _line(reader), await _line(reader)]
        monkeypatch.setattr(jobs, "_notice", failing)
        service.unit.append(job, _event(4))
        lines.append(await _line(reader))
        service.unit.end(job, None)
    assert _code(reply) is None
    assert [_seq(line) for line in lines[:2]] == [1, 3]
    assert lines[2] == {"jsonrpc": "2.0", "method": jobs.END, "params": {"id": job, "state": "running"}}
    assert service.faults == [(job, "the follower failed")]


@pytest.mark.anyio
async def test_a_cancel_sets_an_open_job_cancelling_with_its_audit_row_and_asks_its_unit_to_stop(
    tmp_path: Path,
) -> None:
    """job.cancel (card L21): what a client's first Ctrl-C sends. A job the caller may follow and still open is set
    cancelling, audited, and its unit asked to stop by the device that asked; an ended job is job.over, a job of
    another device's is job.unknown to an agent, as job.follow has it."""
    async with _service(tmp_path) as service:
        job = await service.started(names=["alpha"], request_id="r1")
        assert _code(await service.ask(jobs.CANCEL, AGENT, id=job)) == jobs.UNKNOWN
        assert _code(await service.ask(jobs.CANCEL, id="0123456789abcdef")) == jobs.UNKNOWN
        reply = await service.ask(jobs.CANCEL, id=job)
        assert reply == {"result": {"id": job, "state": "cancelling", "sent": True}}
        assert service.unit.cancelled == [(job, "laptop1")]
        assert await service.rows(f"SELECT state FROM jobs WHERE id = '{job}'") == [("cancelling",)]
        audited = await service.rows(f"SELECT operation, outcome FROM audit WHERE job = '{job}' ORDER BY seq")
        assert audited == [("deploy", "admitted"), (jobs.CANCEL, "cancelling")]
        service.unit.end(job, "cancelled")
        await service.until(job, "cancelled")
        assert _code(await service.ask(jobs.CANCEL, id=job)) == jobs.OVER
        assert service.unit.cancelled == [(job, "laptop1")]


class Unfound(StandIn):
    """A unit that a cancel cannot find before its start begins, as Units.cancel finds none: nothing asked of
    Units.start yet, no connection held and no unit.json."""

    async def cancel(self, job: str, by: str) -> bool:
        self.cancelled.append((job, by))
        return False


@pytest.mark.anyio
async def test_a_cancel_before_the_start_begins_closes_the_job_unstarted(tmp_path: Path) -> None:
    """A cancel between the job's admission and its start (F2 of the update's model, §16.11), which the starter could
    not find: kept by launch from its first line and answered sent, never asked of the starter; the start never
    begins, and the job closes cancelled with its lock rows, made nothing."""
    async with _service(tmp_path, Unfound()) as service:
        answered: list[dict[str, object]] = []

        async def handed() -> None:
            [(job,)] = await service.rows("SELECT id FROM jobs")
            answered.append(await service.ask(jobs.CANCEL, id=job))

        service.jobs.handed = handed
        reply = await service.ask("deploy", request_id="r1", names=["alpha"])
        [(job,)] = await service.rows("SELECT id FROM jobs")
        assert reply == {"result": {"id": job, "state": jobs.CANCELLED}}
        assert answered == [{"result": {"id": job, "state": jobs.CANCELLING, "sent": True}}]
        assert service.unit.started == [] and service.unit.cancelled == []
        assert await service.rows(f"SELECT state FROM jobs WHERE id = '{job}'") == [(jobs.CANCELLED,)]
        assert await service.rows("SELECT count(*) FROM job_locks") == [(0,)]
        audited = await service.rows(f"SELECT operation, outcome FROM audit WHERE job = '{job}' ORDER BY seq")
        assert audited == [("deploy", "admitted"), (jobs.CANCEL, jobs.CANCELLING), ("deploy", jobs.CANCELLED)]


@pytest.mark.anyio
async def test_the_twenty_first_open_deploy_is_refused_full_binding_nothing_and_admitted_once_one_ends(
    tmp_path: Path,
) -> None:
    """X17 (card L21f): a deploy job takes about 115 MiB of a 4 GiB control VM, so twenty open at once are its most. The
    twenty-first is refused controller.full, audited alone with no row, lock or request_id bound, and the same request
    is admitted once one of the twenty has ended; a status job, about 0.1 GiB, is not counted and starts beside them."""
    reader = dataclasses.replace(LAPTOP, methods=LAPTOP.methods | {names.READ_STATUS})
    async with _service(tmp_path) as service:
        twenty = [await service.started(request_id=f"d{n}", names=[f"vm{n}"]) for n in range(jobs.DEPLOYS_MOST)]
        refused = await service.ask("deploy", request_id="d21", names=["vm21"])
        bound = await service.rows("SELECT count(*) FROM jobs WHERE request_id = 'd21'")
        status = await service.started(names.READ_STATUS, reader, request_id="s1")
        service.unit.end(twenty[0], "failed")
        await service.until(twenty[0], "failed")
        admitted = await service.started(request_id="d21", names=["vm21"])
        acts = await service.rows("SELECT job, outcome FROM audit WHERE operation = 'deploy' ORDER BY seq")
    error = refused["error"]
    assert isinstance(error, dict) and (_code(refused), error["message"]) == (api.FULL, api.ERRORS[api.FULL].message)
    assert bound == [(0,)] and service.unit.started == [*twenty, status, admitted]
    assert acts[jobs.DEPLOYS_MOST :] == [(None, api.FULL), (twenty[0], "failed"), (admitted, "admitted")]


class Slow(StandIn):
    """A unit that answers its start only after a while, its job's row admitted meanwhile."""

    async def start(
        self, job: str, folder: Path, method: str, arguments: Mapping[str, object], hosts: tuple[str, ...] = ()
    ) -> None:
        await asyncio.sleep(0.2)
        await super().start(job, folder, method, arguments)


@pytest.mark.anyio
async def test_of_twenty_five_deploys_asked_at_once_while_their_units_start_twenty_start_and_five_are_full(
    tmp_path: Path,
) -> None:
    async with _service(tmp_path, Slow()) as service:
        asked = [service.ask("deploy", request_id=f"d{n}", names=[f"vm{n}"]) for n in range(jobs.DEPLOYS_MOST + 5)]
        codes = [_code(reply) for reply in await asyncio.gather(*asked)]
        started = list(service.unit.started)
    assert (codes.count(None), codes.count(api.FULL)) == (jobs.DEPLOYS_MOST, 5)
    assert len(started) == jobs.DEPLOYS_MOST


@pytest.mark.anyio
async def test_a_cancelling_deploy_still_counts_against_the_twenty(tmp_path: Path) -> None:
    async with _service(tmp_path) as service:
        twenty = [await service.started(request_id=f"d{n}", names=[f"vm{n}"]) for n in range(jobs.DEPLOYS_MOST)]
        cancelled = await service.ask(jobs.CANCEL, id=twenty[0])
        refused = await service.ask("deploy", request_id="d21", names=["vm21"])
    assert cancelled["result"] == {"id": twenty[0], "state": "cancelling", "sent": True}
    assert _code(refused) == api.FULL
