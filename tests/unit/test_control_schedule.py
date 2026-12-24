"""The scheduler's tick, the attention list and the health record, lib/claude_vm/control/service/schedule.py,
attention.py and health.py (docs/architecture/engine/11-control.md §16.11), with a clock the test owns.

What is due is a row of the store, started through the one dispatch as the service's own request and recorded; a tick is
held while the store is sealed, and a row due meanwhile runs once when it is released; a row whose job is still open is
not started again; a start made again after a tick that failed sends the same request_id, so the job its first start
made is the one recorded. The attention list is derived from the newest status read's documents and the store: an item
of a document is the line status prints for that state. The health record says each of its parts.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import json
import re
import sqlite3
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import pytest

from claude_vm.cli import status_inputs
from claude_vm.control import names
from claude_vm.control.names import Role
from claude_vm.control.service import api, attention, health, jobs, schedule, store
from claude_vm.control.updater import updater
from claude_vm.runs import job as runs
from claude_vm.schema import patterns
from claude_vm.status import model
from claude_vm.tui import status as shown

STEP = 0.01
GIB = 1024**3
READ = jobs.Plan(lambda arguments: {}, lambda arguments: ["read"])
ROOT = api.Caller(frozenset({schedule.KICK}), role=Role.ROOT)
DEVICES = ("phone", "laptop")


class Clock:
    """The wall clock, the test's: it says at until the test moves it."""

    def __init__(self, at: int) -> None:
        self.at = at

    def __call__(self) -> int:
        return self.at


class Seal:
    """Whether the store is sealed, the key holder's answer stood in: sealed, or a look that fails."""

    def __init__(self) -> None:
        self.sealed = False
        self.failing = False

    async def __call__(self) -> bool:
        if self.failing:
            raise OSError("the key holder did not answer")
        return self.sealed


class Units:
    """The job's unit, stood in: alive from its start until the test ends it, its record written with an outcome; a
    start waits for gate where the test sets one, and raises, its unit alive all the same, where raising is set; busy
    while stopped is set."""

    def __init__(self) -> None:
        self.living: set[str] = set()
        self.folders: dict[str, Path] = {}
        self.entered = asyncio.Event()
        self.gate: asyncio.Event | None = None
        self.raising = False
        self.stopped = False

    async def start(
        self, job: str, folder: Path, method: str, arguments: Mapping[str, object], hosts: tuple[str, ...] = ()
    ) -> None:
        self.living.add(job)
        self.folders[job] = folder
        self.entered.set()
        if self.gate is not None:
            await self.gate.wait()
        if self.raising:
            raise OSError("systemd did not answer")

    def busy(self) -> bool:
        return self.stopped

    async def alive(self, job: str) -> bool:
        return job in self.living

    def end(self, job: str, outcome: str) -> None:
        (self.folders[job] / runs.RECORD).write_text(json.dumps({"outcome": outcome}))
        self.living.discard(job)


class Read:
    """The read job's documents, stood in: what the test put for each job, by host."""

    def __init__(self) -> None:
        self.documents: dict[str, dict[str, object]] = {}

    async def read(self, job: str) -> Mapping[str, object]:
        return self.documents.get(job, {})


def _audit(connection: sqlite3.Connection, act: jobs.Act) -> None:
    connection.execute(
        "INSERT INTO audit (at, device, account, operation, job, outcome, prev_hash, hash) "
        "VALUES (0, ?, ?, ?, ?, ?, x'', x'')",
        (act.device, act.role or "-", act.method, act.job, act.outcome),
    )


@dataclass
class Service:
    store: store.Store
    jobs: jobs.Jobs
    scheduler: schedule.Scheduler
    api: api.Api
    units: Units
    clock: Clock
    seal: Seal
    expired: list[int] = field(default_factory=list[int])
    faults: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])

    async def rows(self, query: str, *values: object) -> list[tuple[object, ...]]:
        return await self.store.read(lambda connection: connection.execute(query, values).fetchall())

    async def row(self, name: str) -> tuple[object, ...]:
        found = await self.rows("SELECT job, started_at, ended_at, outcome, due_at FROM schedules WHERE name = ?", name)
        return found[0]

    async def until(self, job: str, state: str) -> None:
        for _ in range(1000):
            if await self.jobs.state(job) == state:
                return
            await asyncio.sleep(STEP)
        raise AssertionError(f"{job} never reached {state}")


@contextlib.asynccontextmanager
async def _service(tmp_path: Path, at: int = 1000) -> AsyncIterator[Service]:
    folder = tmp_path / "jobs"
    folder.mkdir(exist_ok=True)
    units, clock, seal = Units(), Clock(at), Seal()
    faults: list[tuple[str, str]] = []

    def fault(name: str, error: BaseException) -> None:
        faults.append((name, str(error) or type(error).__name__))

    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        made = jobs.Jobs(opened, units, _audit, folder, STEP, clock, fault)
        scheduler = schedule.Scheduler(opened, seal, clock, STEP, fault)
        service = Service(opened, made, scheduler, api.Api("3.1.0"), units, clock, seal, faults=faults)

        async def expire(arguments: Mapping[str, object], caller: api.Caller) -> object:
            service.expired.append(clock())
            return {}

        async def seal(arguments: Mapping[str, object], caller: api.Caller) -> object:
            service.seal.sealed = True
            return {}

        async def blind(arguments: Mapping[str, object], caller: api.Caller) -> object:
            service.seal.failing = True
            return {}

        async def hang(arguments: Mapping[str, object], caller: api.Caller) -> object:
            return await asyncio.Event().wait()

        operations = (
            made.operation(names.READ_STATUS, None, READ),
            api.Operation("expire", None, expire),
            api.Operation("seal", None, seal),
            api.Operation("blind", None, blind),
            api.Operation("hang", None, hang),
            scheduler.operation(),
        )
        service.api = api.Api("3.1.0", operations)
        try:
            yield service
        finally:
            await scheduler.aclose()
            await made.aclose()


@pytest.mark.anyio
async def test_a_row_due_while_the_tick_was_held_runs_once_when_it_is_released(tmp_path: Path) -> None:
    """A sealed store holds the tick, and so does a seal that cannot be read; a row due meanwhile, by many periods,
    starts once when the tick is released, and is due next at the first of its periods past then."""
    async with _service(tmp_path) as service:
        await service.scheduler.put("status", names.READ_STATUS, due_at=1000, period=3600)
        service.seal.sealed = True
        held = [await service.scheduler.tick(service.api)]
        service.clock.at = 9000
        held.append(await service.scheduler.tick(service.api))
        service.seal.failing = True
        held.append(await service.scheduler.tick(service.api))
        assert held == [[], [], []] and service.scheduler.held
        assert await service.rows("SELECT id FROM jobs") == []
        assert service.faults == [("", "the key holder did not answer")]
        service.seal.failing = service.seal.sealed = False
        released = await service.scheduler.tick(service.api)
        again = await service.scheduler.tick(service.api)
        made = await service.rows("SELECT id, kind, device, request_id FROM jobs")
        assert (released, again, service.scheduler.held, service.scheduler.ticked_at) == (["status"], [], False, 9000)
        assert made == [(made[0][0], names.READ_STATUS, None, schedule.request_id("status", 1000))]
        assert await service.row("status") == (made[0][0], 9000, None, None, 1000 + 3 * 3600)
        assert await service.rows("SELECT account, operation, outcome FROM audit") == [
            ("service", names.READ_STATUS, "admitted")
        ]


@pytest.mark.anyio
async def test_a_tick_that_crashes_loses_nothing(tmp_path: Path) -> None:
    """The record of a start fails once, after its job was made: the row stays due, and the next tick, of a service
    started again, sends the same request_id and records the job the first start made, never a second."""
    async with _service(tmp_path) as service:
        await service.scheduler.put("status", names.READ_STATUS, due_at=1000, period=60)
        written = service.store.write
        failed: list[bool] = []

        async def write(work: Callable[[sqlite3.Connection], object]) -> object:
            if isinstance(work, functools.partial) and work.func is schedule._started and not failed:
                failed.append(True)
                raise sqlite3.OperationalError("disk I/O error")
            return await written(work)

        service.store.write = write  # type: ignore[method-assign]
        crashed = await service.scheduler.tick(service.api)
        made = await service.rows("SELECT id FROM jobs")
        assert (crashed, service.faults, len(made)) == ([], [("status", "disk I/O error")], 1)
        assert await service.row("status") == (None, None, None, None, 1000)
        restarted = schedule.Scheduler(service.store, service.seal, service.clock, STEP)
        assert await restarted.tick(service.api) == ["status"]
        assert await service.rows("SELECT id FROM jobs") == made
        assert await service.row("status") == (made[0][0], 1000, None, None, 1060)


@pytest.mark.anyio
async def test_a_read_row_due_while_its_last_job_runs_is_not_started_twice(tmp_path: Path) -> None:
    """The read's plan takes no lock here, so that only the scheduler's own look keeps a second job from starting:
    while the row's job runs, ten periods pass and none starts; once it has ended, its end is recorded and one more
    starts, due next past then; and the end of a job is recorded while the tick is held too."""
    async with _service(tmp_path) as service:
        await service.scheduler.put("status", names.READ_STATUS, due_at=1000, period=60)
        assert await service.scheduler.tick(service.api) == ["status"]
        (first,) = [row[0] for row in await service.rows("SELECT id FROM jobs")]
        running = []
        for at in range(1060, 1660, 60):
            service.clock.at = at
            running.append(await service.scheduler.tick(service.api))
        assert running == [[]] * 10
        assert await service.row("status") == (first, 1000, None, None, 1060)
        service.units.end(str(first), "succeeded")
        await service.until(str(first), "succeeded")
        assert await service.scheduler.tick(service.api) == ["status"]
        jobs_made = await service.rows("SELECT id, state FROM jobs ORDER BY created_at, id")
        assert sorted(state for _, state in jobs_made) == ["running", "succeeded"]
        second = next(job for job, state in jobs_made if state == "running")
        assert await service.row("status") == (second, 1600, None, None, 1660)
        ended = await service.rows("SELECT ended_at, state FROM jobs WHERE id = ?", first)
        service.units.end(str(second), "failed")
        await service.until(str(second), "failed")
        service.seal.sealed = True
        assert await service.scheduler.tick(service.api) == []
        assert ended == [(1600, "succeeded")]
        assert await service.row("status") == (second, 1600, 1600, "failed", 1660)


def _open(job: str, state: str, connection: sqlite3.Connection) -> None:
    connection.execute(
        "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at) VALUES (?, 'expire', ?, ?, '{}', 0)",
        (job, state, job),
    )
    connection.execute("UPDATE schedules SET job = ? WHERE name = 'x'", (job,))


@pytest.mark.anyio
async def test_a_row_whose_job_is_in_any_open_state_is_not_started_again(tmp_path: Path) -> None:
    """A row's job admitted, running or cancelling holds its next start alike; once the job is closed, the row
    starts."""
    async with _service(tmp_path) as service:
        await service.scheduler.put("x", "expire", due_at=1000, period=60)
        held = []
        for at, state in enumerate(jobs.OPEN, start=1):
            await service.store.write(functools.partial(_open, f"000000000000000{at}", state))
            held.append(await service.scheduler.tick(service.api))
        closed = "UPDATE jobs SET state = 'cancelled', ended_at = 990 WHERE ended_at IS NULL"
        await service.store.write(lambda connection: connection.execute(closed))
        assert (held, await service.scheduler.tick(service.api)) == ([[]] * len(jobs.OPEN), ["x"])
        assert service.expired == [1000]


@pytest.mark.anyio
async def test_a_row_put_while_a_tick_starts_it_waits_for_that_tick(tmp_path: Path) -> None:
    """A put of a row whose start the tick awaits waits for the tick, so that the start's job is recorded, and the row,
    put due again at once, is not started a second time while that job runs."""
    async with _service(tmp_path) as service:
        await service.scheduler.put("status", names.READ_STATUS, due_at=900, period=60)
        service.units.gate = asyncio.Event()
        ticking = asyncio.create_task(service.scheduler.tick(service.api))
        await asyncio.wait_for(service.units.entered.wait(), 10)
        putting = asyncio.create_task(service.scheduler.put("status", names.READ_STATUS, due_at=1000, period=60))
        await asyncio.sleep(10 * STEP)
        waited = putting.done()
        service.units.gate.set()
        assert (waited, await ticking) == (False, ["status"])
        await putting
        (made,) = await service.rows("SELECT id FROM jobs")
        assert await service.row("status") == (made[0], 1000, None, None, 1000)
        assert await service.scheduler.tick(service.api) == []
        assert await service.rows("SELECT id FROM jobs") == [made]


@pytest.mark.anyio
async def test_a_row_made_due_while_a_tick_starts_it_waits_for_that_tick(tmp_path: Path) -> None:
    """Review 728's L3 (card L88): a due of a row whose start the tick awaits waits for the tick as a put does, so that
    the start's job is recorded on the row before it is made due again, and the row is not started a second time
    while that job runs."""
    async with _service(tmp_path) as service:
        scheduler = service.scheduler
        await scheduler.put("status", names.READ_STATUS, due_at=900, period=60)
        service.units.gate = asyncio.Event()
        ticking = asyncio.create_task(scheduler.tick(service.api))
        await asyncio.wait_for(service.units.entered.wait(), 10)
        hastening = asyncio.create_task(scheduler.due("status", 800))
        await asyncio.sleep(10 * STEP)
        waited = hastening.done()
        service.units.gate.set()
        assert (waited, await ticking, await hastening) == (False, ["status"], True)
        (made,) = await service.rows("SELECT id FROM jobs")
        assert await service.row("status") == (made[0], 1000, None, None, 800)
        assert await scheduler.tick(service.api) == []
        assert await service.rows("SELECT id FROM jobs") == [made]


@pytest.mark.anyio
@pytest.mark.parametrize("change", ["keep", "drop"])
async def test_a_row_kept_or_dropped_while_a_tick_starts_it_waits_for_that_tick(tmp_path: Path, change: str) -> None:
    """A keep of a changed row, or a drop of a row, whose start the tick awaits waits for the tick as a put does, so
    that the start's job is recorded on the row before it is put due again or deleted (review 507's 1)."""
    async with _service(tmp_path) as service:
        scheduler = service.scheduler
        await scheduler.put("build.a", names.READ_STATUS, due_at=900, period=60)
        service.units.gate = asyncio.Event()
        ticking = asyncio.create_task(scheduler.tick(service.api))
        await asyncio.wait_for(service.units.entered.wait(), 10)

        async def changed() -> object:
            if change == "keep":
                return await scheduler.keep("build.a", names.READ_STATUS, due_at=1000, period=120)
            return await scheduler.drop("build.", ())

        changing = asyncio.create_task(changed())
        await asyncio.sleep(10 * STEP)
        waited = changing.done()
        service.units.gate.set()
        assert (waited, await ticking) == (False, ["build.a"])
        (made,) = await service.rows("SELECT id FROM jobs")
        if change == "keep":
            assert await changing is True
            assert await service.row("build.a") == (made[0], 1000, None, None, 1000)
        else:
            assert await changing == ["build.a"]
            assert await service.store.read(schedule.named) == set()


@pytest.mark.anyio
async def test_a_seal_that_falls_during_a_tick_holds_the_rows_after_it(tmp_path: Path) -> None:
    """A row's start seals the store, or leaves its seal unreadable: the seal is read before each start, so the tick
    holds every row after it, and they start once the store is unsealed."""
    async with _service(tmp_path) as service:
        await service.scheduler.put("a", "seal", due_at=1000)
        await service.scheduler.put("b", "blind", due_at=1000)
        await service.scheduler.put("status", names.READ_STATUS, due_at=1000, period=60)
        sealed = (await service.scheduler.tick(service.api), service.scheduler.held)
        service.seal.sealed = False
        unread = (await service.scheduler.tick(service.api), service.scheduler.held)
        assert (sealed, unread) == ((["a"], True), (["b"], True))
        assert await service.rows("SELECT id FROM jobs") == []
        assert service.faults == [("", "the key holder did not answer")]
        service.seal.failing = False
        assert await service.scheduler.tick(service.api) == ["status"]


@pytest.mark.anyio
async def test_a_start_past_its_deadline_is_given_up_and_its_row_left_due(tmp_path: Path) -> None:
    """A start that never returns is given to fault at the scheduler's deadline, its row left due, and the rows after
    it start in the same tick."""
    async with _service(tmp_path) as service:
        service.scheduler.deadline = 10 * STEP
        await service.scheduler.put("a", "hang", due_at=1000)
        await service.scheduler.put("b", "expire", due_at=1000)
        assert await service.scheduler.tick(service.api) == ["b"]
        assert (service.faults, service.expired) == ([("a", "TimeoutError")], [1000])
        assert await service.row("a") == (None, None, None, None, 1000)


@pytest.mark.anyio
async def test_a_start_answered_with_an_error_records_the_job_its_request_made(tmp_path: Path) -> None:
    """The unit starts but its start raises, so the API answers internal: the row records the job the service's own
    request_id made, and while that job is open no second starts."""
    async with _service(tmp_path) as service:
        await service.scheduler.put("status", names.READ_STATUS, due_at=1000, period=60)
        service.units.raising = True
        assert await service.scheduler.tick(service.api) == ["status"]
        made = await service.rows("SELECT id FROM jobs")
        assert await service.row("status") == (made[0][0], 1000, None, None, 1060)
        service.units.raising = False
        service.clock.at = 1060
        assert await service.scheduler.tick(service.api) == []
        assert await service.rows("SELECT id FROM jobs") == made


def _held(connection: sqlite3.Connection) -> None:
    connection.execute("INSERT INTO settings (name, value, changed_at) VALUES (?, 'laptop1', 0)", (jobs.HOLD,))


def _unheld(connection: sqlite3.Connection) -> None:
    connection.execute("DELETE FROM settings WHERE name = ?", (jobs.HOLD,))


@pytest.mark.anyio
@pytest.mark.parametrize("held", [False, True], ids=["busy", "held"])
async def test_a_start_refused_as_a_busy_controller_writes_nothing_and_its_row_stays_due(
    tmp_path: Path, held: bool
) -> None:
    """Review 551's M1: while the updater's switch has the job socket stopped, a row's start is refused controller.busy
    before its admission: no job, so no lost one the attention list names and no request_id bound, and the row is not
    recorded, its due time unmoved, so a tick once the socket is back starts it under the same request_id. A
    controller held for its retire (card L25a) starts no row at all, so nothing is refused or audited each tick while
    it holds (review 673's L5), and leaves the row due the same way."""
    async with _service(tmp_path) as service:
        await service.scheduler.put("status", names.READ_STATUS, due_at=1000, period=3600)
        if held:
            await service.store.write(_held)
        service.units.stopped = not held
        assert await service.scheduler.tick(service.api) == []
        row, made = await service.row("status"), await service.rows("SELECT id FROM jobs")
        refused = await service.rows("SELECT outcome FROM audit WHERE outcome = 'controller.held'")
        items = [item.kind for item in await attention.Attention(service.store, Read(), service.seal).items()]
        await service.store.write(_unheld)
        service.units.stopped = False
        service.clock.at = 1060
        assert await service.scheduler.tick(service.api) == ["status"]
        started = await service.rows("SELECT id, request_id FROM jobs")
    assert (row, made, [kind for kind in items if kind.startswith(attention.JOBS)]) == ((None,) * 4 + (1000,), [], [])
    assert refused == [], refused
    assert [request for _, request in started] == [schedule.request_id("status", 1000)]
    assert service.faults == []


@pytest.mark.anyio
async def test_a_hold_taken_inside_a_tick_leaves_the_row_it_refused_due(tmp_path: Path) -> None:
    """Review 681's L2: a retire's hold taken between the tick's read of the hold and a row's start refuses that start
    controller.held; the row is not recorded and stays due, so the tick after the hold is lifted starts it, never
    skipping the run (the scheduled export among them)."""

    async def holding(given: Mapping[str, object], caller: api.Caller) -> object:
        await service.store.write(_held)
        raise api.Refused(api.HELD)

    async with _service(tmp_path) as service:
        served = api.Api("3.1.0", (api.Operation("hold.taken", None, holding),))
        await service.scheduler.put("taken", "hold.taken", due_at=1000, period=3600)
        assert await service.scheduler.tick(served) == []
        row = await service.row("taken")
    assert row == (None,) * 4 + (1000,), row


@pytest.mark.anyio
async def test_a_row_s_start_is_recorded_with_its_outcome_and_its_next_due(tmp_path: Path) -> None:
    """An operation served in process ends at its start, succeeded; one the API refuses is recorded by its code; a row
    of no period runs once; a row due past a period from now, the clock stepped back, is due now; and a row is held to
    its form and its range when it is put, its period by the store too."""
    async with _service(tmp_path, at=1950) as service:
        await service.scheduler.put("expiry", "expire", due_at=1000)
        await service.scheduler.put("gone", "removed.method", due_at=1900, period=100)
        await service.scheduler.put("later", "expire", due_at=1951, period=100)
        await service.scheduler.put("ahead", "expire", due_at=5000, period=100)
        assert await service.scheduler.tick(service.api) == ["expiry", "gone", "ahead"]
        assert await service.scheduler.tick(service.api) == []
        assert service.expired == [1950, 1950]
        assert await service.row("expiry") == (None, 1950, 1950, "succeeded", None)
        assert await service.row("gone") == (None, 1950, 1950, "method.unknown", 2000)
        assert await service.row("later") == (None, None, None, None, 1951)
        assert await service.row("ahead") == (None, 1950, 1950, "succeeded", 2000)
        for due_at, period in ((-1, None), (schedule.LATEST + 1, None), (0, schedule.YEAR + 1)):
            with pytest.raises(ValueError, match="a due time|a year"):
                await service.scheduler.put("never", "expire", due_at=due_at, period=period)
        await service.scheduler.put("yearly", "expire", due_at=schedule.LATEST, period=schedule.YEAR)
        for name, operation in (("Status", "expire"), ("a b", "expire"), ("x", "No"), ("kick", schedule.KICK)):
            with pytest.raises(ValueError, match="no row"):
                await service.scheduler.put(name, operation, due_at=0)
        with pytest.raises(ValueError, match="positive"):
            await service.scheduler.put("never", "expire", due_at=0, period=0)
        with pytest.raises(sqlite3.IntegrityError):
            await service.store.write(
                lambda connection: connection.execute(
                    "INSERT INTO schedules (name, operation, arguments, period) VALUES ('never', 'expire', '{}', 0)"
                )
            )
    ids = {schedule.request_id("status", 1000), schedule.request_id("status", 1060), schedule.request_id("statu", 1000)}
    longest = schedule.request_id("a" * 32, 2**63 - 1)
    assert len(ids) == 3 and all(api._ID.fullmatch(each) for each in {*ids, longest})
    assert [schedule.row_of(each) for each in (longest, "schedule.a.b:7", "schedule.a:", "status:7")] == [
        "a" * 32,
        "a.b",
        None,
        None,
    ]


@pytest.mark.anyio
async def test_keep_puts_a_row_only_where_it_is_missing_or_changed_and_drop_removes_a_prefix_s_others(
    tmp_path: Path,
) -> None:
    """keep puts a row missing; an equal row, its arguments in any order, is left with its due time and its last start,
    since a put makes it due again and a restart would move it; another operation, argument or period puts it again,
    due at the time given; it is held to put's form, arguments JSON cannot hold a ValueError. drop deletes a prefix's
    rows but those kept, and refuses a prefix that does not end at a dot, which reaches another kind's rows (L28's
    `github`), and a str for kept, which would be its letters (review 507's 2 and 4)."""
    base = ("expire", {"host": "a", "n": 1}, 100)
    async with _service(tmp_path, at=1950) as service:
        keep, put = service.scheduler.keep, service.scheduler.put
        assert await keep("build.a", "expire", {"host": "a", "n": 1}, due_at=1000, period=100)
        assert await service.scheduler.tick(service.api) == ["build.a"]
        started = await service.row("build.a")
        assert not await keep("build.a", "expire", {"n": 1, "host": "a"}, due_at=3000, period=100)
        assert await service.row("build.a") == started and started[1::3] == (1950, 2000)
        for operation, arguments, period in (
            ("seal", base[1], base[2]),
            (base[0], {"host": "b", "n": 1}, base[2]),
            (base[0], {"host": "a"}, base[2]),
            (base[0], base[1], 60),
            (base[0], base[1], None),
        ):
            assert await keep("build.a", operation, arguments, due_at=3000, period=period)
            assert (await service.row("build.a"))[-1] == 3000
            await put("build.a", base[0], base[1], due_at=2000, period=base[2])
        with pytest.raises(ValueError, match="no row"):
            await keep("Build", "expire", due_at=0)
        with pytest.raises(ValueError, match="a year"):
            await keep("build.a", "expire", due_at=0, period=schedule.YEAR + 1)
        for unheld in ({"a": object()}, cast("Mapping[str, object]", {1: "a", "b": 2})):
            with pytest.raises(ValueError, match="JSON"):
                await keep("build.a", "expire", unheld, due_at=0)
        for name in ("build.b", "build.c", "builder", "collect"):
            await put(name, "expire", due_at=5000)
        assert await service.scheduler.drop("build.", {"build.a", "build.z"}) == ["build.b", "build.c"]
        assert await service.store.read(schedule.named) == {"build.a", "builder", "collect"}
        for prefix, kept in (("", ()), ("build", ()), ("build.", "build.a")):
            with pytest.raises(ValueError, match="prefix|kept"):
                await service.scheduler.drop(prefix, kept)
        assert await service.store.read(schedule.named) == {"build.a", "builder", "collect"}


SQL_ON_SCHEDULES = (
    "DELETE FROM schedules WHERE name = ?",
    "delete from schedules where name = ?",
    '"SELECT name, due_at FROM "\n    "schedules WHERE name = ?"',
    'SELECT name FROM "schedules"',
    "SELECT name FROM main.schedules",
)


def test_no_module_but_the_scheduler_and_the_store_s_schema_names_the_schedules_table() -> None:
    """A kind's put calls the scheduler's keep and drop, never SQL of its own on the schedules, so the rule of when a
    row is put again is written once (review 501's C). The scan sees SQL_ON_SCHEDULES: any case, the name after a
    break between string literals, quoted, or qualified (review 507's 3)."""
    lib = Path(schedule.__file__).parents[2]
    sql = re.compile(r"\b(?:FROM|INTO|UPDATE|TABLE|JOIN)[\s\"']+(?:\w+\.)?schedules\b", re.IGNORECASE)
    assert [spelling for spelling in SQL_ON_SCHEDULES if not sql.search(spelling)] == []
    named = {str(path.relative_to(lib)) for path in lib.rglob("*.py") if sql.search(path.read_text(encoding="utf-8"))}
    assert named == {"control/service/schedule.py", "control/service/store.py"}


def test_no_function_of_the_scheduler_s_module_shares_a_name_with_a_method_of_the_scheduler() -> None:
    """A bare call and a method's call are never confused: a function of the module is named apart from each of the
    scheduler's own methods (review 507's 5)."""
    methods = {name for name in vars(schedule.Scheduler) if not name.startswith("__")}
    assert methods & set(vars(schedule)) == set()


@pytest.mark.anyio
async def test_scheduler_kick_wakes_the_loop_at_once(tmp_path: Path) -> None:
    """The loop ticks at its start and then waits an hour; root's kick answers at once and the loop ticks then."""
    async with _service(tmp_path) as service:
        service.scheduler.step = 3600
        service.scheduler.start(service.api)
        for _ in range(1000):
            if service.scheduler.ticked_at is not None:
                break
            await asyncio.sleep(STEP)
        await service.scheduler.put("expiry", "expire", due_at=1500)
        service.clock.at = 2000
        reply = await service.api.dispatch(api.Request(schedule.KICK, {}), ROOT)
        assert reply == {"result": {"held": False, "ticked_at": 1000}}
        for _ in range(1000):
            if service.expired:
                break
            await asyncio.sleep(STEP)
        assert service.expired == [2000]


@pytest.mark.anyio
async def test_due_makes_a_row_held_due_at_once_wakes_the_loop_and_never_makes_one_missing(tmp_path: Path) -> None:
    """Card L88: due makes a row due later due at the time given, its period kept, and wakes the loop, which starts it
    then; a row due by then already is left as it is, a row missing is never made, and a name or a time out of put's
    form is a ValueError."""
    async with _service(tmp_path) as service:
        service.scheduler.step = 3600
        await service.scheduler.put("expiry", "expire", due_at=1900, period=900)
        service.scheduler.start(service.api)
        for _ in range(1000):
            if service.scheduler.ticked_at is not None:
                break
            await asyncio.sleep(STEP)
        assert service.expired == [] and await service.scheduler.due("expiry", 1000)
        for _ in range(1000):
            if service.expired:
                break
            await asyncio.sleep(STEP)
        assert service.expired == [1000] and (await service.row("expiry"))[-1] == 1900
        assert not await service.scheduler.due("expiry", 1950)
        assert not await service.scheduler.due("missing", 1000)
        assert await service.store.read(schedule.named) == {"expiry"}
        for name, at in (("Expiry", 1000), ("expiry", -1)):
            with pytest.raises(ValueError, match="no row"):
                await service.scheduler.due(name, at)


@pytest.mark.anyio
async def test_a_deploy_s_or_a_destroy_s_job_makes_the_status_read_due_once_it_has_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Card L88 (review 725's M1): once a deploy's or a destroy's job has closed (Jobs' ended), whatever its end, the
    service makes the status read's row due at once, so a VM it made or deleted is known then, never a period later;
    another kind's job leaves the row due when it was, and a job still open makes nothing due."""
    from claude_vm.control.job import status_read
    from claude_vm.control.service import admission, audit
    from claude_vm.control.service import main as service_main

    monkeypatch.setattr(admission, "accounts", lambda: {})

    class Living:
        living = True

        async def alive(self, job: str) -> bool:
            return self.living

    units, folder = Living(), tmp_path / "jobs"
    kinds = {"2026121612000001": names.RENEW_GITHUB, "2026121612000002": names.DEPLOY}
    kinds["2026121612000003"] = names.DESTROY
    due: list[object] = []
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        trail = await audit.Trail.open(opened, path=str(tmp_path / "no-journal"))
        starter = cast("Any", lambda granted: units)
        made = service_main.parts(opened, trail, "control", "3.1.0", service_main.Unopened(), starter, folder=folder)
        made.scheduler.clock = Clock(1000)
        for job, kind in kinds.items():
            (folder / job).mkdir(parents=True)
            (folder / job / jobs.INPUTS).write_text(json.dumps({"method": kind, jobs.MACHINES: []}))
            (folder / job / jobs.EVENTS).write_text("")
            await opened.write(
                lambda connection, job=job, kind=kind: connection.execute(
                    "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at) "
                    "VALUES (?, ?, 'running', ?, '{}', 0)",
                    (job, kind, job),
                )
            )
        for job in kinds:
            await made.scheduler.put(status_read.ROW, names.READ_STATUS, {}, due_at=1900, period=status_read.PERIOD)
            for living in (True, False):
                units.living = living
                await made.jobs.settle(job)
                await asyncio.gather(*made.watching)
                due += await opened.read(
                    lambda connection: connection.execute(
                        "SELECT due_at FROM schedules WHERE name = ?", (status_read.ROW,)
                    ).fetchone()
                )
        await trail.aclose()
    assert due == [1900, 1900, 1900, 1000, 1900, 1000]


@pytest.mark.anyio
async def test_a_sign_in_s_completion_that_succeeded_makes_the_status_read_due(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Card L21k, found live at L43's sitting: eight minutes after a sign-in, status still said to sign in, as no read
    followed it. A sign-in's completion that succeeded makes the status read's row due at once (main._reread), as a
    deploy's close does; one that failed leaves the row due when it was."""
    from claude_vm.control.job import status_read
    from claude_vm.control.service import admission, audit
    from claude_vm.control.service import main as service_main

    monkeypatch.setattr(admission, "accounts", lambda: {})
    job, due = "2026121612000004", []
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        trail = await audit.Trail.open(opened, path=str(tmp_path / "no-journal"))
        starter = cast("Any", lambda granted: None)
        made = service_main.parts(opened, trail, "control", "3.1.0", service_main.Unopened(), starter, folder=tmp_path)
        made.scheduler.clock = Clock(1000)
        await opened.write(
            lambda connection: connection.execute(
                "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at) "
                "VALUES (?, ?, 'running', ?, '{}', 0)",
                (job, names.COMPLETE_SIGNIN, job),
            )
        )
        for state in ("failed", "succeeded"):
            await made.scheduler.put(status_read.ROW, names.READ_STATUS, {}, due_at=1900, period=status_read.PERIOD)
            await service_main._reread(made.jobs, made.scheduler, job, state)
            due += await opened.read(
                lambda connection: connection.execute(
                    "SELECT due_at FROM schedules WHERE name = ?", (status_read.ROW,)
                ).fetchone()
            )
        await trail.aclose()
    assert due == [1900, 1000]


def _found() -> dict[str, object]:
    vms = [
        {"name": "alpha", "vmid": 101, "read": True, "status": "running", "unfinished": True, "config": {}},
        {"name": "beta", "vmid": 102, "read": True, "status": "running", "config": {}},
    ]
    fleet = {"settings": {"editor_name": "VS Code"}, "proxmox": {"nodes": ["pve"], "version": "9.1"}, "vms": vms}
    return {
        "localhost": {"fleet": fleet},
        "alpha": {"api": {"state": "running", "root": {"used": 95 * GIB, "total": 100 * GIB}}},
        "beta": {"api": {"state": "running", "pending": ["memory"], "root": {"used": 85 * GIB, "total": 100 * GIB}}},
    }


async def _read_ended(service: Service, job: str, ended: int, state: str = "succeeded") -> None:
    await service.store.write(
        lambda connection: connection.execute(
            "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at) "
            "VALUES (?, ?, ?, ?, '{}', 0, ?)",
            (job, names.READ_STATUS, state, job, ended),
        )
    )


@pytest.mark.anyio
async def test_an_attention_item_s_line_equals_what_status_prints_for_the_same_state(tmp_path: Path) -> None:
    """The newest read job's document is status's report of a state, as model.status_report makes it for aw status:
    each item of the list is that report's item as it stands, in its order, and the report drawn with the list's lines
    in place of its own is the same text, line for line."""
    async with _service(tmp_path) as service:
        report = model.status_report(_found(), read_at="12:00", now=1000)
        read = Read()
        read.documents = {"0000000000000001": {"old": {"attention": []}}, "0000000000000002": {"pve": report}}
        await _read_ended(service, "0000000000000001", 900)
        await _read_ended(service, "0000000000000002", 950)
        await _read_ended(service, "0000000000000003", 990, "running")
        items = await attention.Attention(service.store, read, service.seal).items()
    assert {item["level"] for item in report["attention"]} == {"todo", "problem"}
    assert [dict(item.line) for item in items] == report["attention"]
    lines = [dict(item.line) for item in items]
    drawn = functools.partial(shown.status_lines, lines=status_inputs.lines(""))
    assert drawn({**report, "attention": lines}) == drawn(report)
    assert attention.LEVELS == model.LEVELS
    assert [item.machine for item in items] == [str(item["subject"]) for item in report["attention"]]
    assert len({(item.kind, item.machine) for item in items}) == len(items)


@pytest.mark.anyio
async def test_a_dismissed_item_is_marked_and_forgotten_once_its_cause_is_gone(tmp_path: Path) -> None:
    """The store says the seal and each job that ended failed or lost, with the command that shows its log; a document's
    item not of status's shape is passed over; a dismissal marks an item on the list alone, keeps it through a change of
    its numbers, and is forgotten once the item is gone, so that it comes back undismissed."""
    async with _service(tmp_path) as service:
        full = {"level": "problem", "vm": "alpha", "source": "status", "subject": "alpha", "command": "free space"}
        said = {**full, "text": "its root disk is 91% full"}
        unread = {**full, "level": "unread", "text": "not read over SSH", "command": ""}
        odd = [{**said, "level": "bad"}, {**said, "text": None}, "a line", {**said, "vm": 3}]
        read = Read()
        read.documents["0000000000000002"] = {"pve": {"attention": [said, unread, *odd]}}
        await _read_ended(service, "0000000000000002", 950)
        await _read_ended(service, "0000000000000004", 960, "lost")
        service.seal.sealed = True
        listed = attention.Attention(service.store, read, service.seal, service.clock)
        items = await listed.items()
        assert [(item.kind, item.machine, item.line["level"], item.line["text"]) for item in items] == [
            (items[0].kind, "alpha", "unread", "not read over SSH"),
            (attention.SEALED, attention.CONTROLLER, "problem", attention.SEALED_SAID),
            ("jobs.lost", "0000000000000004", "problem", f"job 0000000000000004, {names.READ_STATUS}, ended lost"),
            (items[3].kind, "alpha", "problem", "its root disk is 91% full"),
        ]
        assert items[2].line["command"] == "aw logs 0000000000000004"
        assert items[1].line == {
            "level": "problem",
            "vm": None,
            "source": "service",
            "subject": None,
            "text": attention.SEALED_SAID,
            "command": "",
        }
        assert await listed.dismiss(items[3].kind, "alpha") and not await listed.dismiss("status:none", "alpha")
        read.documents["0000000000000002"] = {"pve": {"attention": [{**full, "text": "its root disk is 97% full"}]}}
        marked = [(item.machine, item.dismissed_at) for item in await listed.items()]
        assert marked == [(attention.CONTROLLER, None), ("0000000000000004", None), ("alpha", 1000)]
        assert await listed.forget() == 0
        read.documents["0000000000000002"] = {"pve": {"attention": []}}
        assert await listed.forget() == 1
        read.documents["0000000000000002"] = {"pve": {"attention": [said]}}
        assert [item.dismissed_at for item in await listed.items()] == [None, None, None]
    assert patterns.full("job_id", "0000000000000004")


@pytest.mark.anyio
async def test_only_the_newest_failure_of_each_row_or_kind_since_its_success_is_an_item(tmp_path: Path) -> None:
    """Of the jobs a row started, and apart from them of each kind, the newest that ended is an item where it failed or
    was lost, and none where it succeeded; a seal that cannot be read is an item of its own, never a raise."""
    ended = [
        ("0000000000000001", names.READ_STATUS, "failed", "r1", 900),
        ("0000000000000002", names.READ_STATUS, "succeeded", "r2", 910),
        ("0000000000000003", names.READ_STATUS, "failed", "r3", 920),
        ("0000000000000004", names.READ_STATUS, "lost", "r4", 930),
        ("0000000000000005", "expire", "failed", schedule.request_id("one", 1), 940),
        ("0000000000000006", "expire", "failed", schedule.request_id("two", 2), 950),
        ("0000000000000007", "expire", "failed", schedule.request_id("two", 1), 945),
        ("0000000000000008", "expire", "succeeded", schedule.request_id("three", 2), 960),
        ("0000000000000009", "expire", "failed", schedule.request_id("three", 1), 955),
        ("000000000000000a", "expire", "cancelled", schedule.request_id("one", 2), 970),
    ]
    async with _service(tmp_path) as service:
        await service.store.write(
            lambda connection: connection.executemany(
                "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at) "
                "VALUES (?, ?, ?, ?, '{}', 0, ?)",
                ended,
            )
        )
        service.seal.failing = True
        items = await attention.Attention(service.store, Read(), service.seal).items()
    assert [(item.kind, item.machine) for item in items] == [
        (attention.UNREAD, attention.CONTROLLER),
        ("jobs.lost", "0000000000000004"),
        ("jobs.failed", "0000000000000005"),
        ("jobs.failed", "0000000000000006"),
    ]
    assert items[0].line["text"] == attention.UNREAD_SAID


@pytest.mark.anyio
async def test_a_key_holder_past_its_start_limit_is_said_with_its_remedy_in_place_of_an_unread_seal(
    tmp_path: Path,
) -> None:
    """X19's fourth bug left the key holder in its start limit, which an unread seal said as no answer alone (card
    L46p): where systemd says the key holder is past it, the item says so and where its remedy is; it is asked only
    where the seal is unread, and one that cannot be asked leaves the unread seal's item."""
    asked: list[bool] = []

    def limit(said: bool | None) -> Callable[[], Awaitable[bool]]:
        async def limited() -> bool:
            asked.append(True)
            if said is None:
                raise RuntimeError("systemctl show did not answer")
            return said

        return limited

    async with _service(tmp_path) as service:
        found = []
        for failing, said in ((True, True), (True, None), (True, False), (False, True)):
            service.seal.failing = failing
            items = await attention.Attention(service.store, Read(), service.seal, limited=limit(said)).items()
            found.append([(item.kind, item.line["text"]) for item in items])
    assert found == [
        [(attention.LIMITED, attention.LIMITED_SAID)],
        [(attention.UNREAD, attention.UNREAD_SAID)],
        [(attention.UNREAD, attention.UNREAD_SAID)],
        [],
    ]
    assert len(asked) == 3
    assert "The machine slot's way out" in attention.LIMITED_SAID and names.KEYS_UNIT in attention.LIMITED_SAID


def test_a_document_s_item_is_made_one_line_at_status_s_limits() -> None:
    """Each string of a document's item is made one line of plain text, its text cut where status cuts a field and its
    command where status cuts a line; and an item is known by its host, the same item of two hosts two."""
    said = {"level": "problem", "vm": "alpha", "source": "status", "subject": "alpha"}
    dirty = {**said, "text": "evil\x1b[2J\nsecond line\r\x07", "command": "free space\nrm -rf ~"}
    long = {**said, "text": "x " * 300, "command": "y " * 300}
    items = attention.documented({"pve": {"attention": [dirty, long]}})
    assert (items[0].line["text"], items[0].line["command"]) == ("evil second line", "free space rm -rf ~")
    assert [len(str(items[1].line[field])) for field in ("text", "command")] == [model.FIELD_LIMIT, model.LINE_LIMIT]
    assert (attention.FIELD_LIMIT, attention.LINE_LIMIT) == (model.FIELD_LIMIT, model.LINE_LIMIT)
    twice = attention.documented({host: {"attention": [dirty]} for host in ("pve", "pve2")})
    assert len({item.kind for item in twice}) == 2


TCP = (
    "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
    "   0: 00000000:0016 00000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 1 1\n"
    "   1: 0100007F:0050 00000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 2 1\n"
    "   2: 0100007F:0016 0200007F:D431 01 00000000:00000000 00:00000000 00000000     0        0 3 1\n"
    "   3: 0100007F:zz16 00000000:0000 0A\n"
    "   4: short\n"
)
TCP6 = (
    "  sl  local_address                         remote_address                        st\n"
    "   0: 00000000000000000000000001000000:0016 00000000000000000000000000000000:0000 0A 0 0\n"
    "   1: 0000000000000000FFFF00000100007F:0016 00000000000000000000000000000000:0000 0A 0 0\n"
    "   2: 00000000000000000000000001000000:0016 00000000000000000000000000000000:0000 0A 0 0\n"
)


@pytest.mark.anyio
async def test_the_health_record_says_each_of_its_parts(tmp_path: Path) -> None:
    """Each part read from the store, the scheduler, the seal, the machine slot's record (none where no slot is made),
    the backup's record, the disk, the kernel's tables of TCP sockets (only those listening at sshd's port, each address
    once; a table that cannot be read passed over, none read null), the restart's mark, and from the updater's report
    the firewall's table (or "none" by design), the product's units left to restart, by a patch or a library update,
    and an update a crash cut short (review 551's L2: the job socket it may have left stopped); a seal, a backup's
    record or a report that cannot be read, or a part of it out of its form, is null; and an agent's device is not told
    the oldest open job."""
    async with _service(tmp_path) as service:
        tcp, tcp6, reboot, slot = tmp_path / "tcp", tmp_path / "tcp6", tmp_path / "reboot-required", tmp_path / "slot"
        tcp.write_text(TCP)
        tcp6.write_text(TCP6)
        await _read_ended(service, "0000000000000002", 950)
        await _read_ended(service, "0000000000000005", 970, "failed")
        await service.store.write(
            lambda connection: connection.executemany(
                "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at) "
                "VALUES (?, 'deploy', ?, ?, '{}', ?)",
                [("0000000000000006", "running", "a", 50), ("0000000000000007", "admitted", "b", 40)],
            )
        )
        await service.scheduler.tick(service.api)
        times = iter([10.0, 75.5, 80.0, 85.0, 90.0, 95.0, 100.0])
        said_backups: list[Mapping[str, object] | None] = [{"at": 800, "check": "ok"}]

        async def backup() -> Mapping[str, object] | None:
            if not said_backups:
                raise OSError("the backup's record cannot be read")
            return said_backups.pop()

        reports: list[Mapping[str, object]] = [
            {"ok": True, "firewall": health.NO_FIREWALL, "restart": []},
            {"ok": True, "firewall": "yes", "restart": [names.SERVICE_UNIT, 1], "pending": "yes"},
            {"ok": True, "firewall": True, "restart": [names.SERVICE_UNIT], "pending": True},
        ]

        async def report() -> Mapping[str, object] | None:
            if not reports:
                raise OSError("the updater does not answer")
            return reports.pop()

        record = health.Health(
            service.store,
            service.scheduler,
            service.seal,
            "3.1.0",
            backup,
            folder=tmp_path,
            tables=(tcp, tcp6, tmp_path / "absent"),
            reboot=reboot,
            report=report,
            slot=slot,
            uptime=lambda: next(times),
            report_for=0.0,
        )
        said = await record.record()
        reboot.write_text("")
        slot.write_text("host\n")
        service.seal.failing = True
        later = await record.record()
        said_later = (later["restart_pending"], later["sealed"], later["uptime"], later["backup"], later["slot"])
        assert said_later == (True, None, 70, None, "host")
        assert (later["firewall"], later["restart"], later["update_pending"]) == (None, None, None)
        assert ((await record.record())["firewall"], health.NO_FIREWALL) == (updater.NO_FIREWALL, updater.NO_FIREWALL)
        assert ((await record.record())["firewall"], reports) == (None, [])
        await service.store.write(
            lambda connection: connection.executemany(
                "INSERT INTO devices (name, kind, public_key, fingerprint, added_at, enrolled_by)"
                " VALUES (?, ?, ?, ?, 0, (SELECT id FROM devices WHERE name = 'laptop'))",
                [("laptop", "computer", "k2", "f2"), ("phone", "agent", "k1", "f1")],
            )
        )
        asked = record.operation().handler
        told = [await asked({}, api.Caller(frozenset({health.HEALTH}), device=device)) for device in DEVICES]
        assert [isinstance(each, dict) and "oldest_open" in each for each in told] == [False, True]
    free = said.pop("disk_free")
    assert isinstance(free, int) and free > 0
    assert said == {
        "release": "3.1.0",
        "schema": api.SCHEMA,
        "store": len(store.MIGRATIONS),
        "sqlite": sqlite3.sqlite_version,
        "uptime": 65,
        "jobs": {"admitted": 1, "failed": 1, "running": 1, "succeeded": 1},
        "oldest_open": {"id": "0000000000000007", "kind": "deploy", "since": 40},
        "scheduler": {"held": False, "ticked_at": 1000},
        "backup": {"at": 800, "check": "ok"},
        "swept": None,
        "status_read": 950,
        "sealed": False,
        "slot": "none",
        "listening": ["0.0.0.0", "::1", "::ffff:127.0.0.1"],
        "restart_pending": False,
        "firewall": True,
        "restart": [names.SERVICE_UNIT],
        "update_pending": True,
    }
    assert health.REBOOT_REQUIRED == updater.REBOOT_REQUIRED
    assert health.listening((tcp,), 80) == ["127.0.0.1"]
    assert (health.listening((tmp_path / "absent",)), health.listening((tmp_path / "absent", tcp), 99)) == (None, [])


@pytest.mark.anyio
async def test_the_updater_s_report_is_asked_once_in_its_time_however_many_health_calls_come() -> None:
    """Reviews 465 and 467 (card L18c): calls at once share one report, one within REPORT_FOR seconds of it is
    answered from it, a failure is kept as none for as long, and the record asks through the cache by default."""
    asked: list[float] = []
    now = [0.0]

    async def report() -> Mapping[str, object] | None:
        asked.append(now[0])
        await asyncio.sleep(0)
        if len(asked) == 3:
            raise OSError("the updater does not answer")
        return {"ok": True, "firewall": True}

    cached = health.Cached(report, health.REPORT_FOR, lambda: now[0])
    said = await asyncio.gather(*(cached() for _ in range(5)))
    assert asked == [0.0] and said == [{"ok": True, "firewall": True}] * 5
    now[0] = health.REPORT_FOR - 0.1
    assert await cached() == {"ok": True, "firewall": True} and asked == [0.0]
    now[0] = health.REPORT_FOR
    await cached()
    now[0] = 2 * health.REPORT_FOR
    assert (await cached(), await cached(), len(asked)) == (None, None, 3)
    made = health.Health(None, None, None, "3.1.0", None, report=report)
    assert isinstance(made.report, health.Cached) and made.report.seconds == health.REPORT_FOR == 15.0


@pytest.mark.anyio
async def test_the_health_record_asks_the_updater_for_its_report_on_its_socket() -> None:
    """One line asked, one answered and read; an answer that is not ok is no report."""
    answers = [b'{"ok": false, "said": "no"}\n', b'{"ok": true, "firewall": true, "restart": []}\n']
    asked: list[bytes] = []

    async def answering(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        asked.append(await reader.readline())
        writer.write(answers.pop())
        await writer.drain()
        writer.close()

    with tempfile.TemporaryDirectory(prefix="upd-", dir="/tmp") as folder:
        path = Path(folder) / "s"
        server = await asyncio.start_unix_server(answering, str(path))
        async with server:
            assert await health.reported(path) == {"ok": True, "firewall": True, "restart": []}
            assert await health.reported(path) is None
    assert asked == [b'{"request": "report"}\n'] * 2
    assert json.loads(health.REPORT) == {"request": "report"}
    assert updater.decode(health.REPORT) == {"request": "report"}
