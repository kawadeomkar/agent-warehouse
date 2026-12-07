"""Jobs in the service's store, lib/claude_vm/control/service/jobs.py (docs/architecture/engine.md §16.11).

A job-starting call names its whole lock set and is admitted in one transaction that refuses a revoked device, answers
a repeat of its request_id with the job already made and refuses one with other arguments, refuses a conflict at once
with the holder's job, and writes the job, its lock rows and its audit row, all of them or none. A job ends, its state
and the deletion of its lock rows in one transaction, from its exit record (the base's job.json) or, where it has none,
from its unit, as lost where its unit is gone too: never from its row alone. validate_only writes nothing. One follower
relays a job's numbered events from a sequence number, in the service's own process and as notices on a connection.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import json
import socket
import sqlite3
import tempfile
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import pytest

from claude_vm.control.names import Role
from claude_vm.control.service import api, jobs, store
from claude_vm.runs import job as runs

STEP = 0.01
TEMPLATE = "template:pve"
METHODS = frozenset({"hello", "deploy", "rebuild", jobs.FOLLOW})
LAPTOP = api.Caller(METHODS, 1000, Role.BRIDGE, "laptop1")
STAGES = ["clone", "configure"]


def _deploy(arguments: Mapping[str, object]) -> jobs.Locks:
    named = arguments.get("names")
    machines = named if isinstance(named, list) else ["default"]
    return {TEMPLATE: jobs.Mode.SHARED, **{f"machine:{name}": jobs.Mode.EXCLUSIVE for name in machines}}


DEPLOY = jobs.Plan(_deploy, lambda arguments: STAGES)
REBUILD = jobs.Plan(lambda arguments: {TEMPLATE: jobs.Mode.EXCLUSIVE}, lambda arguments: ["template"])


class StandIn:
    """The job's unit, stood in: a task of this process that does what the test sends it, appending bytes to the job's
    event file, writing the base's record with an outcome and ending, or ending with no record."""

    def __init__(self) -> None:
        self.started: list[str] = []
        self.units: dict[str, asyncio.Task[None]] = {}
        self.sent: dict[str, asyncio.Queue[tuple[str, bytes]]] = {}

    async def start(self, job: str, folder: Path) -> None:
        self.started.append(job)
        self.sent[job] = asyncio.Queue()
        self.units[job] = asyncio.create_task(self._unit(folder, self.sent[job]))

    async def alive(self, job: str) -> bool:
        return job in self.units and not self.units[job].done()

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
    connection.execute(
        "INSERT OR IGNORE INTO devices (name, kind, public_key, fingerprint, added_at) "
        "VALUES ('laptop1', 'computer', 'ssh-ed25519 laptop1', 'SHA256:laptop1', 0)"
    )


@dataclass
class Service:
    store: store.Store
    jobs: jobs.Jobs
    api: api.Api
    unit: StandIn
    folder: Path

    async def ask(self, method: str, caller: api.Caller = LAPTOP, **params: object) -> dict[str, object]:
        return await self.api.dispatch(api.Request(method, params), caller)

    async def started(self, method: str = "deploy", **params: object) -> str:
        reply = await self.ask(method, **params)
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
async def _service(tmp_path: Path, unit: StandIn | None = None, audit: jobs.Audit = _audit) -> AsyncIterator[Service]:
    folder = tmp_path / "jobs"
    folder.mkdir(exist_ok=True)
    unit = unit or StandIn()
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(_put)
        made = jobs.Jobs(opened, unit, audit, folder, step=STEP)
        operations = (made.operation("deploy", "deploy", DEPLOY), made.operation("rebuild", None, REBUILD))
        try:
            yield Service(opened, made, api.Api("3.1.0", (*operations, made.follower())), unit, folder)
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
        acts = await service.rows("SELECT device, account, operation, job, outcome FROM audit ORDER BY seq")
        made = await service.rows("SELECT id, kind, state, request_id, device FROM jobs")
    assert again == {"result": {"id": job, "state": "running"}}
    assert [_code(other), _code(another)] == ["request.reused", "request.reused"]
    assert [_code(unasked), _code(formless)] == ["deploy.request_id:type", "deploy.request_id:value"]
    assert service.unit.started == [job]
    assert made == [(job, "deploy", "running", "r1", 1)]
    assert acts == [
        (1, "bridge", "deploy", job, "admitted"),
        (1, "bridge", "deploy", None, "request.reused"),
        (1, "bridge", "rebuild", None, "request.reused"),
    ]
    inputs = json.loads((service.folder / job / jobs.INPUTS).read_text())
    assert inputs == {"method": "deploy", "arguments": {"names": ["alpha"]}}


@pytest.mark.anyio
async def test_two_exclusive_requests_for_one_machine_the_second_refused_with_the_first_s_job(tmp_path: Path) -> None:
    async with _service(tmp_path) as service:
        first = await service.started(request_id="r1", names=["alpha"])
        second = await service.ask("deploy", request_id="r2", names=["alpha"])
        held = await service.rows("SELECT job, resource, mode FROM job_locks ORDER BY resource")
        service.unit.end(first, "succeeded")
        await service.until(first, "succeeded")
        left = await service.rows("SELECT job FROM job_locks")
        third = await service.ask("deploy", request_id="r3", names=["alpha"])
    assert (_code(second), _holder(second)) == ("lock.held", first)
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
            "refusals": [{"code": "lock.held", "holder": holder}],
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
    start each open job is closed from its exit record, the base's job.json, or from its unit where it has none, and is
    lost only where it has neither, which a row that says running cannot tell."""
    found = {
        "a000000000000001": ("running", "failed", False, "failed"),
        "a000000000000002": ("running", None, True, "running"),
        "a000000000000003": ("running", None, False, "lost"),
        "a000000000000004": ("admitted", "succeeded", False, "succeeded"),
        "a000000000000005": ("admitted", None, True, "running"),
        "a000000000000006": ("cancelling", "cancelled", True, "cancelled"),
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
                await unit.start(job, service.folder / job)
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

    def tail(path: Path, start: int) -> bytes:
        reads.append(start)
        return read(path, start)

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
