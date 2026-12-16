"""The service's wiring, lib/claude_vm/control/service/main.py's parts, started and rows, and the job's table,
lib/claude_vm/control/job/main.py's works (docs/architecture/engine/11-control.md §16.11; card L46).

The service's one function makes every kind's operation, each job's grant and the sign-ins, and refuses to start where
an operation starts a kind the job's table has no work for, so a missing kind is said at the start, never by a job.
Each kind's own work against its stand-ins is its card's test; here the joins are held: the operation, admission, the
grant, the unit, the job's table and the kind's work, each kind reaching its machines and hosts through the one reach.
An attempt a stopped service left open is heard again at the next start, and the rows are put where missing alone.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import secrets
import socket
import tempfile
from collections.abc import AsyncIterator, Iterator, Mapping, Sequence
from pathlib import Path

import pytest
from test_control_job import _handed, _serving

from claude_vm.control import names
from claude_vm.control.job import github, github_app, images, status_read
from claude_vm.control.job import main as job
from claude_vm.control.keys import service as keys
from claude_vm.control.names import Role
from claude_vm.control.service import admission, api, approvals, audit, jobs, main, schedule, signins, store
from claude_vm.control.service.starter import Grants

NAME = "control.stand-in.ts.net"
RELEASE = "3.1.0"
IDENTITY = "f" * 40
OTHER = "f" * 39 + "e"
WAITS = 20.0
STEP = 0.01
HELD = {
    "id": "b" * 32,
    "identity": IDENTITY,
    "machine": "alpha",
    "state": "waiting",
    "page": "https://claude.ai/oauth/authorize?z-" + "c" * 43,
    "full_page": "",
    "port": None,
    "again": False,
    "unit": "aw-signin-" + "a" * 32 + ".service",
    "invocation": "0f" * 16,
    "began": 12.5,
    "login": [1, 2, 3, 4],
}
OPERATIONS = sorted(
    {
        "health",
        "hello",
        jobs.FOLLOW,
        schedule.KICK,
        approvals.GET,
        approvals.APPROVE,
        signins.START,
        signins.COMPLETE,
        *names.JOB_KINDS,
    }
)
CALLER = api.Caller(frozenset(OPERATIONS), role=Role.SERVICE)


@pytest.fixture
def short() -> Iterator[Path]:
    """A folder short enough for the key holder stand-in's socket."""
    with tempfile.TemporaryDirectory(prefix="l46-", dir="/tmp") as folder:
        yield Path(folder)


class Fleet:
    """The controller's fleet, stood in: one host, lab, the machine alpha, the machines the App mints for, and each
    status read's settings as asked."""

    def __init__(self) -> None:
        self.listed: list[str] | None = ["lab"]
        self.minting: list[str] | None = [IDENTITY]
        self.asked = 0

    async def hosts(self) -> Sequence[str] | None:
        return self.listed

    async def fresh(self) -> Mapping[str, Mapping[str, object]]:
        self.asked += 1
        return {}

    async def machines(self, verb: str, arguments: Mapping[str, object]) -> Sequence[approvals.Machine]:
        named = arguments.get("names")
        return [approvals.Machine("alpha", IDENTITY, 100)] if named == ["alpha"] else []

    async def approving(self) -> approvals.Fleet:
        return approvals.Fleet(False, frozenset({"alpha"}))

    async def minted(self) -> Sequence[str] | None:
        return self.minting

    def seeded(self, host: str) -> bool:
        return host == "lab"


class Reach:
    """The one reach, stood in: each ask kept, by the kind that asked, and answered with a refusal that names it."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str, str | None]] = []
        self.gate = asyncio.Event()
        self.gate.set()

    async def machine(self, ctx: job.Context, name: str) -> object:
        await self.gate.wait()
        return self._refused(ctx, "machine", name)

    async def running(self, ctx: job.Context) -> Sequence[object]:
        return self._refused(ctx, "running", None)

    async def scopes(self, ctx: job.Context) -> Sequence[str]:
        self.asked.append((ctx.method, "scopes", None))
        return ["repo"]

    async def hosts(self, ctx: job.Context, host: str | None) -> Sequence[images.Opened]:
        return self._refused(ctx, "hosts", host)

    def _refused(self, ctx: job.Context, what: str, name: str | None) -> object:
        self.asked.append((ctx.method, what, name))
        raise job.Refused(f"the stand-in reaches no {what}")


class Keyholder:
    """The key holder, stood in on one socket: the devices taken, its seal open, each grant the units stand-in opened
    redeemed by its job, and each job's inputs as the service put them, taken once."""

    def __init__(self) -> None:
        self.grants: dict[str, tuple[str, str, str]] = {}
        self.shelf: dict[tuple[str, str], str] = {}

    async def connected(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """One connection served to its end; a peer that resets it ends it, as a stop ends the service's."""
        with contextlib.suppress(ConnectionError):
            await self._served(reader, writer)
        writer.close()

    async def _served(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        redeemed: tuple[str, str, str] | None = None
        while line := await reader.readline():
            request = json.loads(line)
            method, params = request["method"], request.get("params", {})
            said: dict[str, object] = {"error": {"data": {"code": "input.none"}}}
            if method in (keys.DEVICES_SET, keys.STATUS):
                said = {"result": {"sealed": False}}
            elif method == keys.INPUT_PUT:
                self.shelf[params["job_id"], params["name"]] = params["value"]
                said = {"result": {}}
            elif method == "grant.redeem" and params["grant"] in self.grants:
                redeemed = self.grants[params["grant"]]
                said = {"result": dict(zip(("job_id", "kind", "target"), redeemed, strict=True))}
            elif method == "input.take" and redeemed and (redeemed[0], params["name"]) in self.shelf:
                said = {"result": {"value": self.shelf.pop((redeemed[0], params["name"]))}}
            writer.write(json.dumps({"jsonrpc": "2.0", "id": request["id"], **said}).encode() + b"\n")
            await writer.drain()


class Units:
    """The jobs' units, stood in: each job job/main.py's own Job, given the table work, in a task of this process,
    handed its folder as the starter hands it, then the grant grants names, which the key holder stand-in redeems."""

    def __init__(self, short: Path, held: Keyholder, work: Mapping[str, job.Work]) -> None:
        self.short = short
        self.held = held
        self.work = work
        self.grants: Grants = _ungranted
        self.opened: list[tuple[str, tuple[str, str] | None]] = []
        self.units: dict[str, tuple[asyncio.Task[int], asyncio.StreamWriter]] = {}

    def made(self, grants: Grants) -> Units:
        self.grants = grants
        return self

    async def start(self, ident: str, folder: Path, method: str, arguments: Mapping[str, object]) -> None:
        asked = self.grants(method, arguments)
        self.opened.append((method, asked))
        assert asked is not None, method
        service, connection = _handed()
        runtime = self.short / ident
        runtime.mkdir()
        made = job.Job(
            connection, f"aw-job@{ident}.service", invocation="0f" * 16, runtime=runtime, account=os.getuid() + 1,
            keys=self.short / "keys.sock", work=self.work, control=str(runtime / "cp"), home=str(runtime / "home"),
            environ={},
        )  # fmt: skip
        running = asyncio.create_task(made.run())
        handle = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            socket.send_fds(service, [job.framed({"id": ident})], [handle])
        finally:
            os.close(handle)
        _, handed = await asyncio.to_thread(job.received, service, job.HANDED)
        job.close_all(handed)
        reader, writer = await asyncio.open_unix_connection(sock=service)
        grant = secrets.token_hex(8)
        self.held.grants[grant] = (ident, *asked)
        writer.write(job.framed({"grant": grant}))
        await writer.drain()
        assert json.loads(await reader.readline()) == {"redeemed": True}
        self.units[ident] = (running, writer)

    async def alive(self, ident: str) -> bool:
        return ident in self.units and not self.units[ident][0].done()

    async def aclose(self) -> None:
        for running, writer in self.units.values():
            with contextlib.suppress(Exception):
                await asyncio.wait_for(running, WAITS)
            writer.close()


def _ungranted(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    return None


@contextlib.asynccontextmanager
async def _service(
    tmp_path: Path, short: Path, units: Units, fleet: Fleet, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[main.Parts]:
    """The service's parts as its unit makes them, over a store and a jobs folder of the test's own, its key holder
    the stand-in's socket; ended as its unit's stop ends them."""
    monkeypatch.setattr(admission, "accounts", lambda: {})
    folder = tmp_path / "jobs"
    folder.mkdir(exist_ok=True)
    async with await store.Store.open(tmp_path / "s.sqlite") as kept:
        trail = await audit.Trail.open(kept, path=str(tmp_path / "no-journal"))
        made = main.parts(kept, trail, NAME, RELEASE, fleet, units.made, units.work, folder)
        made.keys.path = short / "keys.sock"
        try:
            yield made
        finally:
            await main.stopped(made)


async def _ended(made: main.Parts, ident: str) -> str:
    for _ in range(int(WAITS / STEP)):
        state = await made.jobs.state(ident)
        if state in ("succeeded", "failed", "cancelled", "lost"):
            return state
        await asyncio.sleep(STEP)
    raise AssertionError(f"{ident} never ended: {await made.jobs.state(ident)}")


async def _why(made: main.Parts, ident: str) -> str:
    events = [notice.event async for notice in made.jobs.follow(ident)]
    return " ".join(str(event.get("text", "")) for event in events if event.get("kind") == "end")


# ------------------------------------------------------------------ the service's start ----


def test_a_kind_missing_from_the_job_s_table_is_refused_when_the_service_starts_and_every_kind_is_granted(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """parts refuses an operation whose kind the job's table lacks, naming it, before anything is started; with the
    whole table every kind's operation is there, the job's table and the kinds are one list, each kind's grant is its
    own for its target, and with no reach each kind refuses before anything is read."""

    async def made(work: Mapping[str, job.Work]) -> main.Parts | str:
        units = Units(short, Keyholder(), work)
        try:
            async with _service(tmp_path, short, units, Fleet(), monkeypatch) as parts:
                return parts
        except main.Refused as refused:
            return str(refused)

    lacking = {kind: work for kind, work in job.WORK.items() if kind != names.MINT_GITHUB}
    said = asyncio.run(made(lacking))
    assert said == f"The job's table has no work for {names.MINT_GITHUB}, which an operation starts.", said
    whole = asyncio.run(made(job.WORK))
    assert isinstance(whole, main.Parts)
    assert sorted(whole.api.operations) == OPERATIONS
    assert asyncio.run(whole.approvals.fleet()) == approvals.Fleet(False, frozenset({"alpha"}))
    assert sorted(whole.jobs.plans) == sorted(job.WORK) == sorted(names.JOB_KINDS)
    assert set(keys.GRANTS) == set(names.JOB_KINDS)
    given = {
        signins.START: {signins.MACHINE: "alpha", signins.IDENTITY: IDENTITY},
        signins.COMPLETE: {signins.MACHINE: "alpha", signins.IDENTITY: IDENTITY, signins.ATTEMPT: "b" * 32},
        names.READ_STATUS: {},
        names.RENEW_GITHUB: {},
        names.MINT_GITHUB: {"machine": IDENTITY},
        names.BUILD_IMAGES: {images.HOST: "lab"},
        names.COLLECT_IMAGES: {},
    }
    targets = {kind: main.grants(kind, arguments) for kind, arguments in given.items()}
    assert targets == {
        signins.START: (signins.START, "alpha"),
        signins.COMPLETE: (signins.COMPLETE, "alpha"),
        names.READ_STATUS: (names.READ_STATUS, status_read.TARGET),
        names.RENEW_GITHUB: (names.RENEW_GITHUB, github.CONTROLLER),
        names.MINT_GITHUB: (names.MINT_GITHUB, IDENTITY),
        names.BUILD_IMAGES: (names.BUILD_IMAGES, "lab"),
        names.COLLECT_IMAGES: (names.COLLECT_IMAGES, images.CONTROLLER),
    }
    assert main.grants("deploy", {"names": ["alpha"]}) is None and main.grants(signins.START, {}) is None
    signed = {kind for kind, allowed in keys.GRANTS.items() if allowed.agent}
    assert signed == {signins.START, signins.COMPLETE, names.RENEW_GITHUB, names.MINT_GITHUB, names.BUILD_IMAGES}
    with pytest.raises(job.Refused, match="No machine is reached from a job yet"):
        asyncio.run(job.unreached(Ctx(signins.START), "alpha"))  # type: ignore[arg-type]


class Ctx:
    def __init__(self, method: str) -> None:
        self.method = method


# ------------------------------------------------------------------ a job of each kind ----


@pytest.mark.anyio
async def test_the_service_runs_a_job_of_each_kind_to_its_end_each_granted_and_reaching_through_the_one_reach(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each operation that starts a job, asked of the service's API, starts it under its own grant through the units,
    and the job's table runs its kind's work, which reaches through the one reach: a sign-in its machine by name, a
    code taken from the key holder first, a renewal the running machines after the fleet's scopes, a mint its machine
    by identity, a build its own host and a collection every host; a status read is given the settings the fleet
    works out at the ask, and once it succeeded the attention list's mark of an item gone is forgotten. Each ends
    with what its work says over the stand-ins."""
    held, reach, fleet = Keyholder(), Reach(), Fleet()

    async def read(ctx: job.Context) -> str:
        return "succeeded" if status_read.SETTINGS in ctx.arguments else "failed"

    units = Units(short, held, {**job.works(reach), names.READ_STATUS: read})
    ended: dict[str, str] = {}
    async with (
        _serving(short / "keys.sock", held.connected),
        _service(tmp_path, short, units, fleet, monkeypatch) as made,
    ):
        made.signins.put = lambda ident, name, value: _put(held, ident, name, value)
        await made.store.write(
            lambda connection: connection.execute("INSERT INTO attention_marks VALUES ('template.repair', 'gone', 1)")
        )
        asked = (
            (signins.START, {signins.MACHINE: "alpha", jobs.REQUEST_ID: "r-start"}),
            (signins.COMPLETE, {signins.CODE: "a-code", jobs.REQUEST_ID: "r-complete"}),
            (names.READ_STATUS, {jobs.REQUEST_ID: "r-read"}),
            (names.RENEW_GITHUB, {"signin": True, jobs.REQUEST_ID: "r-renew"}),
            (names.MINT_GITHUB, {"machine": IDENTITY, jobs.REQUEST_ID: "r-mint"}),
            (names.BUILD_IMAGES, {images.HOST: "lab", jobs.REQUEST_ID: "r-build"}),
            (names.COLLECT_IMAGES, {jobs.REQUEST_ID: "r-collect"}),
        )
        attempt = ""
        for method, params in asked:
            sent = {**params, signins.ATTEMPT: attempt} if method == signins.COMPLETE else dict(params)
            reply = await made.api.dispatch(api.Request(method, sent), CALLER)
            result = reply.get("result")
            assert isinstance(result, dict), (method, reply)
            ident = str(result.get(signins.JOB, result.get("id")))
            ended[method] = f"{await _ended(made, ident)}: {await _why(made, ident)}"
            if method == signins.START:
                attempt = str(result[signins.ATTEMPT])
                await _waiting_again(made, attempt)
        [(arguments,)] = await made.store.read(
            lambda connection: connection.execute(
                "SELECT arguments FROM jobs WHERE kind = ?", (names.READ_STATUS,)
            ).fetchall()
        )
        marks = [1]
        for _ in range(int(WAITS / STEP)):
            marks = await made.store.read(
                lambda connection: connection.execute("SELECT * FROM attention_marks").fetchall()
            )
            if not marks:
                break
            await asyncio.sleep(STEP)
    await units.aclose()
    assert fleet.asked == 1
    assert json.loads(json.loads(arguments)[status_read.SETTINGS]) == {"hosts": {}, "deadline": status_read.DEADLINE}
    assert units.opened == [
        (signins.START, (signins.START, "alpha")),
        (signins.COMPLETE, (signins.COMPLETE, "alpha")),
        (names.READ_STATUS, (names.READ_STATUS, status_read.TARGET)),
        (names.RENEW_GITHUB, (names.RENEW_GITHUB, github.CONTROLLER)),
        (names.MINT_GITHUB, (names.MINT_GITHUB, IDENTITY)),
        (names.BUILD_IMAGES, (names.BUILD_IMAGES, "lab")),
        (names.COLLECT_IMAGES, (names.COLLECT_IMAGES, images.CONTROLLER)),
    ]
    assert reach.asked == [
        (signins.START, "machine", "alpha"),
        (signins.COMPLETE, "machine", "alpha"),
        (names.RENEW_GITHUB, "scopes", None),
        (names.RENEW_GITHUB, "running", None),
        (names.MINT_GITHUB, "machine", IDENTITY),
        (names.BUILD_IMAGES, "hosts", "lab"),
        (names.COLLECT_IMAGES, "hosts", None),
    ]
    assert held.shelf == {}
    assert ended[names.READ_STATUS].startswith("succeeded") and marks == []
    reached = {method: said for method, said in ended.items() if method != names.READ_STATUS}
    assert all(said.startswith("failed:") and "the stand-in reaches no" in said for said in reached.values()), ended


async def _waiting_again(made: main.Parts, attempt: str) -> None:
    """The attempt its start's job ended, made waiting as a start that reached claude leaves it, for its complete."""
    for _ in range(int(WAITS / STEP)):
        if (await made.signins.read(attempt) or {}).get("state") in signins.ENDED:
            break
        await asyncio.sleep(STEP)
    await made.store.write(
        lambda connection: connection.execute(
            "UPDATE signins SET state = 'waiting', held = ?, ended_at = NULL, expires_at = NULL WHERE id = ?",
            (json.dumps({**HELD, "id": attempt}), attempt),
        )
    )


async def _put(held: Keyholder, ident: str, name: str, value: object) -> None:
    held.shelf[ident, name] = value.reveal()  # type: ignore[attr-defined]


# ------------------------------------------------------------------ the next start ----


@pytest.mark.anyio
async def test_an_attempt_a_stopped_service_left_starting_is_heard_by_recover_at_the_next_start(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sign-in's start whose service stops while its job runs leaves the attempt starting; the next service's start
    watches it again, and the job's waiting event, said after, moves it to waiting."""
    held = Keyholder()
    gate = asyncio.Event()

    async def start(ctx: job.Context) -> str:
        await gate.wait()
        ctx.emit(signins.EVENT, "alpha", "", attempt=ctx.arguments[signins.ATTEMPT], lasts=60, held=HELD)
        return "succeeded"

    units = Units(short, held, {**job.WORK, signins.START: start})
    async with _serving(short / "keys.sock", held.connected):
        async with _service(tmp_path, short, units, Fleet(), monkeypatch) as first:
            await main.started(first)
            reply = await first.api.dispatch(
                api.Request(signins.START, {signins.MACHINE: "alpha", jobs.REQUEST_ID: "r1"}), CALLER
            )
            attempt = str(reply["result"][signins.ATTEMPT])  # type: ignore[index]
            assert (await first.signins.read(attempt) or {})["state"] == "starting"
        async with _service(tmp_path, short, units, Fleet(), monkeypatch) as second:
            await main.started(second)
            gate.set()
            for _ in range(int(WAITS / STEP)):
                if (await second.signins.read(attempt) or {}).get("state") == "waiting":
                    break
                await asyncio.sleep(STEP)
            assert (await second.signins.read(attempt) or {}).get("state") == "waiting"
        await units.aclose()


# ------------------------------------------------------------------ the rows and the list ----


@pytest.mark.anyio
async def test_the_rows_are_put_where_missing_a_machine_gone_from_the_opt_in_loses_its_and_a_build_s_repair_is_listed(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The start puts the status read's, the renewal's, each host's build, the collection's and each minted machine's
    rows, due now, two machines alike but for their last letter each its own; a second start puts none, their due times
    kept; a machine gone from the opt-in loses its row, and a fleet unread changes none. The repair the newest build of
    a host said is on the attention list."""
    fleet = Fleet()
    fleet.listed = fleet.minting = None
    units = Units(short, Keyholder(), job.WORK)
    async with _service(tmp_path, short, units, fleet, monkeypatch) as made:
        none = await main.rows(made)
        fleet.listed, fleet.minting = ["lab"], [IDENTITY, OTHER]
        first = await main.rows(made)
        again = await main.rows(made)
        fleet.minting = None
        unread = await main.rows(made)
        named = await _schedules(made)
        fleet.minting = []
        gone = await main.rows(made)
        kept = await _schedules(made)
        ident = "0000000000000001"
        due = made.scheduler.clock()
        request = schedule.request_id(images.build_row("lab"), due)
        await made.store.write(
            lambda connection: connection.execute(
                "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at) "
                "VALUES (?, ?, 'succeeded', ?, '{\"host\":\"lab\"}', ?, ?)",
                (ident, names.BUILD_IMAGES, request, due, due),
            )
        )
        repair = {"kind": images.REPAIR, "machine": "lab", "text": "the template waits", "data": {"command": "aw x"}}
        (tmp_path / "jobs" / ident).mkdir()
        (tmp_path / "jobs" / ident / jobs.EVENTS).write_text(json.dumps({"seq": 1, **repair}) + "\n")
        listed = await made.attention.items()
    mint, other = main.mint_row(IDENTITY), main.mint_row(OTHER)
    rows = [status_read.ROW, github.ROW, images.build_row("lab"), images.COLLECT_ROW, mint, other]
    assert sorted(first) == sorted(rows)
    assert none == again == unread == gone == []
    minted = [
        (row, names.MINT_GITHUB, f'{{"machine":"{one}"}}', github_app.PERIOD)
        for row, one in ((mint, IDENTITY), (other, OTHER))
    ]
    assert sorted(set(named) - set(kept)) == sorted(minted)
    assert sorted(kept) == sorted(
        [
            (status_read.ROW, names.READ_STATUS, "{}", status_read.PERIOD),
            (github.ROW, names.RENEW_GITHUB, "{}", github.PERIOD),
            (images.build_row("lab"), names.BUILD_IMAGES, '{"host":"lab"}', images.DAY),
            (images.COLLECT_ROW, names.COLLECT_IMAGES, "{}", images.HOUR),
        ]
    )
    assert len(mint) <= 32 and mint.startswith(main.MINT_ROW) and mint != other
    repairs = [(item.machine, item.line["command"]) for item in listed if item.kind == images.REPAIR]
    assert repairs == [("lab", "aw x")]


async def _schedules(made: main.Parts) -> list[tuple[str, str, str, int]]:
    return await made.store.read(
        lambda connection: connection.execute("SELECT name, operation, arguments, period FROM schedules").fetchall()
    )
