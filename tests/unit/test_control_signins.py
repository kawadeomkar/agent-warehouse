"""Claude's sign-in as a resource of the service's, lib/claude_vm/control/service/signins.py, and its three jobs' work,
lib/claude_vm/control/job/signin.py (docs/architecture/engine/11-control.md §16.11; card L27).

An attempt is the service's own record: signin.start writes it `starting` with its job, all or none, and only that
job's `signin` events, held to their form, move it, so the link every device shows is the page claude printed.
signin.complete hands the code to the key holder as its own job's input and writes it nowhere: no row, audit row, job
argument, event or file of the service's. A code claude refuses ends the attempt `failed` with claude's words, the start
offered again, and a code posted to it after is refused unsent. An attempt nobody completes is `expired` by the
service's own clock alone, read from neither the machine nor systemd. A create with `then: signin` starts an attempt
once its job has succeeded, and none where it failed. The jobs here are job/main.py's own, in this process, on F30's
stand-in machines with the engine's stand-in claude (2.1.333's words), through the keeper's pipe, as no test is root.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import functools
import json
import os
import secrets
import signal
import socket
import sqlite3
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_machine import Machine, filed, machine, ssh_stand_in, target
from aw_signins import CLAUDE_RELEASE
from harness import REPO
from test_aw_signin_claude import REFUSED, SHORT, _calls, _credentials, _settings, _state
from test_aw_signin_keeper import _claude, _file, _pid
from test_control_approvals import RP, Soft, _Loop
from test_control_job import _handed, _serving
from test_control_jobs import DEPLOY, REBUILD, _audit, _line, _notices, _put
from test_processes import _until

from claude_vm.control import names
from claude_vm.control.job import main
from claude_vm.control.job import signin as work
from claude_vm.control.names import Role
from claude_vm.control.service import admission, api, approvals, audit, jobs, listing, opened, signins, store
from claude_vm.fleet import paths
from claude_vm.guest.layer2 import step
from claude_vm.guest.signin import claude, keeper
from claude_vm.runs import job as base
from claude_vm.secret import Secret
from claude_vm.ssh import runner as base_runner

NOW = 1_000_000
STEP = 0.01
WAITS = 20.0
CANARY = "l27-canary-code"
METHODS = frozenset({signins.START, signins.COMPLETE, signins.READ, signins.CANCEL, "deploy", jobs.FOLLOW})
LAPTOP = api.Caller(METHODS, 1000, Role.BRIDGE, "laptop1")
AGENT = api.Caller(METHODS, 1000, Role.BRIDGE, "agent1")
PAGE = api.Caller(frozenset({approvals.GET, approvals.APPROVE}), None, Role.SERVICE, "laptop1")
UNIT = "aw-signin-" + "a" * 32 + ".service"
HELD = {
    "id": "b" * 32,
    "identity": "f" * 40,
    "machine": "alpha",
    "state": "waiting",
    "page": "https://claude.ai/oauth/authorize?z-" + "c" * 43,
    "full_page": "",
    "port": None,
    "again": False,
    "unit": UNIT,
    "invocation": "0f" * 16,
    "began": 12.5,
    "login": [1, 2, 3, 4],
}


@pytest.fixture
def short() -> Iterator[Path]:
    """A folder short enough for the key holder stand-in's socket."""
    with tempfile.TemporaryDirectory(prefix="l27-", dir="/tmp") as folder:
        yield Path(folder)


@pytest.fixture
def alpha(tmp_path: Path, engine_guard, monkeypatch):
    """A stand-in machine, its key filed, reached through the stand-in ssh first on this test's PATH, with a second's
    wait for the full page; a claude an attempt left there ended once the test ends."""
    root = tmp_path / "machines"
    made = machine(root, "alpha")
    filed(made)
    engine_guard.first_on_path(ssh_stand_in(root, [made]))
    monkeypatch.setattr(claude, "FULL_SECONDS", 1.0)
    yield made
    pid = _pid(made)
    if pid is not None and _claude(pid):
        os.kill(pid, signal.SIGKILL)


class Keyholder:
    """The key holder, stood in on a socket: a grant the units stand-in opened redeemed by its job, and that job's
    inputs, as the service put them, each taken once or dropped; putting, where set, is told each job put for."""

    def __init__(self) -> None:
        self.grants: dict[str, str] = {}
        self.shelf: dict[tuple[str, str], str] = {}
        self.puts: list[tuple[str, str]] = []
        self.dropped: list[str] = []
        self.putting: Callable[[str], Awaitable[None]] | None = None
        self.fails = False

    async def put(self, job: str, name: str, value: Secret) -> None:
        if self.fails:
            raise ConnectionRefusedError("the key holder stand-in is down")
        self.puts.append((job, name))
        self.shelf[job, name] = value.reveal()
        if self.putting is not None:
            await self.putting(job)

    async def drop(self, job: str) -> None:
        self.dropped.append(job)
        self.shelf = {key: value for key, value in self.shelf.items() if key[0] != job}

    async def connected(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        job = None
        while line := await reader.readline():
            request = json.loads(line)
            method, params = request["method"], request["params"]
            said: dict[str, object] = {"error": {"data": {"code": "input.none"}}}
            if method == "grant.redeem" and params["grant"] in self.grants:
                job = self.grants[params["grant"]]
                said = {"result": {"job_id": job, "kind": names.COMPLETE_SIGNIN, "target": "lab"}}
            elif method == "input.take" and (job, params["name"]) in self.shelf:
                said = {"result": {"value": self.shelf.pop((str(job), params["name"]))}}
            writer.write(json.dumps({"jsonrpc": "2.0", "id": request["id"], **said}).encode() + b"\n")
            await writer.drain()
        writer.close()


class Units:
    """The jobs' units, stood in: each job job/main.py's own Job in a task of this process, handed its folder on its
    connection as the starter hands it, then a grant the key holder stand-in knows; alive while that task runs."""

    def __init__(self, short: Path, keys: Keyholder, work: Mapping[str, main.Work]) -> None:
        self.short = short
        self.keys = keys
        self.work = work
        self.units: dict[str, tuple[asyncio.Task[int], asyncio.StreamWriter]] = {}

    async def start(
        self, job: str, folder: Path, method: str, arguments: Mapping[str, object], hosts: tuple[str, ...] = ()
    ) -> None:
        service, connection = _handed()
        runtime = self.short / job
        runtime.mkdir()
        made = main.Job(
            connection, f"aw-job@{job}.service", invocation="0f" * 16, runtime=runtime, account=os.getuid() + 1,
            keys=self.short / "keys.sock", work=self.work, control=str(runtime / "cp"), home=str(runtime / "home"),
            environ={},
        )  # fmt: skip
        running = asyncio.create_task(made.run())
        handle = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            socket.send_fds(service, [main.framed({"id": job})], [handle])
        finally:
            os.close(handle)
        _, handed = await asyncio.to_thread(main.received, service, main.HANDED)
        main.close_all(handed)
        reader, writer = await asyncio.open_unix_connection(sock=service)
        grant = secrets.token_hex(8)
        self.keys.grants[grant] = job
        writer.write(main.framed({"grant": grant}))
        await writer.drain()
        assert json.loads(await reader.readline()) == {"redeemed": True}
        self.units[job] = (running, writer)

    def busy(self) -> bool:
        return False

    async def alive(self, job: str) -> bool:
        return job in self.units and not self.units[job][0].done()

    async def aclose(self) -> None:
        for running, writer in self.units.values():
            with contextlib.suppress(Exception):
                await asyncio.wait_for(running, WAITS)
            writer.close()


@dataclass
class Service:
    store: store.Store
    jobs: jobs.Jobs
    signins: signins.Signins
    api: api.Api
    keys: Keyholder
    folder: Path
    now: list[int]
    faults: list[str] = field(default_factory=list[str])
    approving: approvals.Approvals | None = None

    async def ask(self, method: str, **params: object) -> dict[str, object]:
        return await self.api.dispatch(api.Request(method, params), LAPTOP)

    async def started(self, request: str = "start-1") -> tuple[str, str]:
        result = (await self.ask(signins.START, machine="alpha", request_id=request))["result"]
        assert isinstance(result, dict), result
        return str(result[signins.ATTEMPT]), str(result[signins.JOB])

    async def until(self, attempt: str, *states: str) -> dict[str, object]:
        for _ in range(int(WAITS / STEP)):
            shown = await self.signins.read(attempt)
            if shown is not None and shown["state"] in states:
                return shown
            await asyncio.sleep(STEP)
        (job,) = await self.rows(f"SELECT job FROM signins WHERE id = '{attempt}'")
        events = [notice.event async for notice in self.jobs.follow(str(job[0]))]
        raise AssertionError(f"{attempt} never reached {states}: {await self.signins.read(attempt)}, {events}")

    async def rows(self, query: str) -> list[tuple[object, ...]]:
        return await self.store.read(lambda connection: connection.execute(query).fetchall())


def _machines(identity: str) -> approvals.Machines:
    async def machines(verb: str, arguments: Mapping[str, object]) -> list[approvals.Machine]:
        named = arguments.get("names")
        return [
            one for one in [approvals.Machine("alpha", identity, 100)] if isinstance(named, list) and one.name in named
        ]

    return machines


def _reach(made: Machine, runs: list[base.Job]) -> work.Reach:
    async def reach(ctx: main.Context, identity: str, machine: str | None = None) -> step.Context:
        assert (identity, machine) == (made.identity, "alpha")
        command = f"login {machine}"
        run = base.create(
            paths.jobs_dir(paths.home(REPO)), "login", command, None, [machine], {"kind": "terminal"}, True
        )
        runs.append(run)
        return step.Context(
            run, target(made), made.identity, _settings(), dict(os.environ), ctx.stopping, become_exe="sudo"
        )

    return reach


@contextlib.asynccontextmanager
async def _service(
    tmp_path: Path,
    short: Path,
    made: Machine | None,
    kinds: Mapping[str, main.Work] | None = None,
    approving: bool = False,
    machines: approvals.Machines | None = None,
) -> AsyncIterator[Service]:
    """The service's sign-ins over a store of their own, their jobs run by the units stand-in: on made, the stand-in
    machine, through the two kinds' own work, else kinds alone, alpha's identity HELD's, or the machines given; with
    approving, a listed request waits for an approval at RP."""
    folder = tmp_path / "jobs"
    folder.mkdir()
    keys, runs, now, faults = Keyholder(), list[base.Job](), [NOW], list[str]()
    reach = _reach(made, runs) if made is not None else None
    units = Units(short, keys, {**(work.works(reach) if reach else {}), **(kinds or {})})

    def fault(subject: str, error: BaseException) -> None:
        faults.append(f"{subject}: {error}")

    try:
        async with _serving(short / "keys.sock", keys.connected), await store.Store.open(tmp_path / "s.sqlite") as kept:
            await kept.write(_put)
            if machines is None:
                machines = _machines(made.identity if made is not None else str(HELD["identity"]))
            gate = approvals.Approvals(kept, _audit, machines, RP, lambda: now[0]) if approving else None
            waits = None if gate is None else gate.gate
            made_jobs = jobs.Jobs(kept, units, _audit, folder, STEP, fault=fault, gate=waits)
            held = signins.Signins(
                kept, made_jobs, _audit, machines, keys.put, lambda: now[0], fault, WAITS, drop=keys.drop
            )
            operations = (*held.operations(), held.then(made_jobs.operation("deploy", "deploy", DEPLOY)))
            asked = gate.operations(made_jobs) if gate is not None else ()
            served = api.Api("3.1.0", (*operations, made_jobs.follower(), *asked))
            try:
                yield Service(kept, made_jobs, held, served, keys, folder, now, faults, gate)
            finally:
                await units.aclose()
                await held.aclose()
                await made_jobs.aclose()
    finally:
        for run in runs:
            base.drop(run)


LAPTOP2 = api.Caller(METHODS, 1000, Role.BRIDGE, "laptop2")


def _another(connection: sqlite3.Connection) -> None:
    """A second person's computer, laptop2."""
    connection.execute(
        "INSERT INTO devices (name, kind, public_key, fingerprint, added_at) VALUES ('laptop2', 'computer',"
        " 'ssh-ed25519 laptop2', 'SHA256:laptop2', 0)"
    )


async def _followed(service: Service, job: str, caller: api.Caller) -> Mapping[str, object]:
    """The held attempt of the first signin event of a waiting attempt job.follow relays to caller."""
    async with _notices() as (notices, reader):
        following = dataclasses.replace(caller, notices=notices)
        reply = await service.api.dispatch(api.Request(jobs.FOLLOW, {"id": job}), following)
        assert "result" in reply, reply
        while True:
            line = await _line(reader)
            params = line["params"]
            assert isinstance(params, dict) and line["method"] == jobs.EVENT, line
            event = params["event"]
            if event["kind"] == signins.EVENT and event["data"][signins.HELD]["state"] == "waiting":
                return event["data"][signins.HELD]


def _code(reply: Mapping[str, object]) -> object:
    error = reply.get("error")
    return error["data"] if isinstance(error, dict) else reply


async def _events(service: Service, job: str) -> list[Mapping[str, object]]:
    return [notice.event async for notice in service.jobs.follow(job)]


async def _polled(seen: Callable[[], Awaitable[bool]]) -> bool:
    for _ in range(int(WAITS / STEP)):
        if await seen():
            return True
        await asyncio.sleep(STEP)
    return False


async def _approved(service: Service, approval: object) -> tuple[object, dict[str, object]]:
    """approval as the page shows its operation's arguments, and its answer once laptop1's passkey, enrolled for it,
    has approved it on the page."""
    assert service.approving is not None
    soft = Soft()
    registration, options = await service.approving.enrol("laptop1")
    await service.approving.enrolled(registration, soft.registered(options))
    read = await service.api.dispatch(api.Request(approvals.GET, {"approval": approval}), PAGE)
    shown = read["result"]
    assert isinstance(shown, dict), read
    given = {"approval": approval, "response": soft.asserted(shown["publicKey"]["challenge"], 0)}
    approved = (await service.api.dispatch(api.Request(approvals.APPROVE, given), PAGE))["result"]
    assert isinstance(approved, dict), approved
    return shown["operation"]["arguments"], approved


async def _chained(service: Service) -> list[tuple[object, ...]]:
    """Once an attempt waits: each attempt's machine, its start job's device and kind, and that job's request_id."""

    async def waiting() -> bool:
        return await service.rows("SELECT state FROM signins") == [("waiting",)]

    assert await _polled(waiting)
    started = "SELECT s.machine, d.name, d.kind, j.request_id FROM signins s JOIN jobs j ON j.id = s.job"
    return await service.rows(f"{started} JOIN devices d ON d.id = j.device")


class Gated:
    """The two kinds' work stood in, reaching no machine: start says its attempt waits, complete takes its code once
    and says the attempt ends, signed in or failed, each once its gate before is open, and each ends once its gate
    after is open."""

    def __init__(self) -> None:
        self.gates = {name: asyncio.Event() for name in ("start-before", "start-after", "complete-after")}
        for gate in self.gates.values():
            gate.set()
        self.codes: list[str] = []
        self.ends = "signed_in"

    def works(self) -> dict[str, main.Work]:
        return {signins.START: self.start, signins.COMPLETE: self.complete}

    def opened(self) -> None:
        for gate in self.gates.values():
            gate.set()

    async def start(self, ctx: main.Context) -> str:
        await self.gates["start-before"].wait()
        ctx.emit(signins.EVENT, "alpha", "", attempt=ctx.arguments[signins.ATTEMPT], lasts=60, held=HELD)
        await self.gates["start-after"].wait()
        return "succeeded"

    async def complete(self, ctx: main.Context) -> str:
        self.codes.append((await ctx.take(signins.CODE)).reveal())
        held = {**HELD, "state": self.ends}
        ctx.emit(signins.EVENT, "alpha", "", attempt=ctx.arguments[signins.ATTEMPT], lasts=0, held=held)
        await self.gates["complete-after"].wait()
        return "succeeded"


# ------------------------------------------------------------------ an attempt from start to complete ----


@pytest.mark.anyio
async def test_the_page_claude_printed_is_the_link_every_device_shows_and_the_code_is_written_nowhere(
    tmp_path: Path, short: Path, alpha: Machine
) -> None:
    async with _service(tmp_path, short, alpha) as service:
        attempt, job = await service.started()
        shown = await service.until(attempt, "waiting")
        assert SHORT.fullmatch(str(shown["page"])), shown
        assert (shown["state"], shown["offered"], shown["again"]) == ("waiting", None, False)
        said = [event for event in await _events(service, job) if event["kind"] == signins.EVENT]
        assert [event["data"]["held"]["state"] for event in said] == ["starting", "waiting"]
        assert said[-1]["data"]["held"]["page"] == shown["page"]
        code = f"{CANARY}#state"
        reply = await service.ask(signins.COMPLETE, attempt=attempt, code=code, request_id="complete-1")
        completing = reply["result"]
        assert isinstance(completing, dict) and completing["state"] == "completing", reply
        assert (await service.until(attempt, "signed_in"))["offered"] is None
        assert _credentials(alpha).exists() and "accepted" in _calls(alpha)
        assert service.keys.puts == [(completing[signins.JOB], signins.CODE)] and service.keys.shelf == {}
        kept = [await service.rows(f"SELECT * FROM {table}") for table in ("signins", "jobs", "audit")]
        assert all(kept) and CANARY not in str(kept), kept
        machines = tmp_path / "machines"
        files = [path for root in (tmp_path, short) for path in root.rglob("*") if machines not in path.parents]
        written = [path.read_bytes() for path in files if path.is_file()]
        assert written and all(CANARY.encode() not in each for each in written)
        assert service.faults == []


@pytest.mark.anyio
async def test_a_refused_code_ends_the_attempt_failed_in_claude_s_words_and_a_code_posted_after_is_refused_unsent(
    tmp_path: Path, short: Path, alpha: Machine
) -> None:
    (_state(alpha) / "fake-reject").write_text("")
    async with _service(tmp_path, short, alpha) as service:
        attempt, _ = await service.started()
        await service.until(attempt, "waiting")
        await service.ask(signins.COMPLETE, attempt=attempt, code="refused#code", request_id="complete-1")
        failed = await service.until(attempt, "failed", "signed_in")
        assert failed["state"] == "failed" and str(failed["said"]).endswith(REFUSED[CLAUDE_RELEASE]), failed
        assert failed["offered"] == signins.START
        assert _calls(alpha).count("rejected") == 1
        calls, puts = list(_calls(alpha)), list(service.keys.puts)
        late = await service.ask(signins.COMPLETE, attempt=attempt, code="late#code", request_id="complete-2")
        assert _code(late) == {"code": signins.NOT_WAITING, "state": "failed"}
        assert service.keys.puts == puts and _calls(alpha) == calls
        again, _ = await service.started("start-2")
        assert again != attempt and (await service.until(again, "waiting", "failed"))["state"] == "waiting"
        assert service.faults == []


@pytest.mark.anyio
async def test_an_attempt_nobody_completes_is_expired_by_the_service_s_own_clock_and_nothing_of_it_lives_on(
    tmp_path: Path, short: Path, alpha: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(claude.Bounds, "deadline", property(lambda _: 4.0))
    async with _service(tmp_path, short, alpha) as service:
        attempt, _ = await service.started()
        waiting = await service.until(attempt, "waiting")
        assert waiting["expires_at"] == NOW + 4
        pid = _pid(alpha)
        assert pid is not None and _claude(pid)
        await asyncio.to_thread(_until, lambda: _file(alpha, "status").exists(), "the reaper's end", WAITS)
        assert not _claude(pid)
        # the machine's claude is gone, and the service, which reads neither the machine nor systemd, still waits
        assert (await service.signins.read(attempt) or {})["state"] == "waiting"
        service.now[0] = NOW + 4
        expired = await service.signins.read(attempt)
        assert expired is not None and (expired["state"], expired["offered"]) == ("expired", signins.START)
        late = await service.ask(signins.COMPLETE, attempt=attempt, code="late#code", request_id="complete-1")
        assert _code(late) == {"code": signins.NOT_WAITING, "state": "expired"}
        assert service.keys.puts == [] and await service.rows("SELECT state FROM signins") == [("expired",)]


@pytest.mark.anyio
async def test_an_attempt_is_read_by_its_id_and_a_waiting_one_cancelled_ends_its_claude_and_nothing_else(
    tmp_path: Path, short: Path, alpha: Machine
) -> None:
    """Card L21e: signin.read answers the attempt as every device shows it, an ID no attempt has refused; signin.cancel
    ends a waiting attempt's claude by a job of its own, and is refused once the attempt waits no more. Review 674's
    H1: its full page and port reach the computer whose start began it alone, by signin.read and its start's events;
    M2: an attempt on the pipe, as the stand-in's is, shows no full page even to that computer."""
    async with _service(tmp_path, short, alpha) as service:
        attempt, start = await service.started()
        waiting = await service.until(attempt, "waiting")
        await service.store.write(_another)
        wholes: list[bool] = []
        reading = service.signins.read

        async def read(attempt: str, whole: bool = False) -> dict[str, object] | None:
            wholes.append(whole)
            return await reading(attempt, whole)

        service.signins.read = read  # type: ignore[method-assign]
        for caller in (LAPTOP, LAPTOP2, api.Caller(METHODS, None, Role.SERVICE, "laptop1")):
            shown = await service.api.dispatch(api.Request(signins.READ, {"attempt": attempt}), caller)
            assert shown["result"] == waiting, (caller, shown)
        agent = await service.api.dispatch(api.Request(signins.READ, {"attempt": attempt}), AGENT)
        service.signins.read = reading  # type: ignore[method-assign]
        assert _code(agent) == {"code": signins.UNKNOWN} and wholes == [True, False, False]
        held = [await _followed(service, start, caller) for caller in (LAPTOP, LAPTOP2)]
        assert f"localhost%3A{held[0]['port']}%2Fcallback" in str(held[0]["full_page"]) and type(held[0]["port"]) is int
        assert "full_page" not in held[1] and "port" not in held[1] and held[1]["page"] == waiting["page"]
        unknown = await service.ask(signins.READ, attempt="c" * 32)
        assert _code(unknown) == {"code": signins.UNKNOWN}
        pid = _pid(alpha)
        assert pid is not None and _claude(pid)
        reply = await service.ask(signins.CANCEL, attempt=attempt, request_id="cancel-1")
        cancelling = reply["result"]
        assert isinstance(cancelling, dict) and cancelling["state"] == "waiting", reply
        ended = await service.until(attempt, "cancelled", "failed")
        assert (ended["state"], ended["offered"]) == ("cancelled", signins.START), ended
        await asyncio.to_thread(_until, lambda: not _claude(pid), "claude's end", WAITS)
        (row,) = await service.rows(f"SELECT kind, state FROM jobs WHERE id = '{cancelling[signins.JOB]}'")
        assert row == (signins.CANCEL, "succeeded")
        again = await service.ask(signins.CANCEL, attempt=attempt, request_id="cancel-2")
        assert _code(again) == {"code": signins.NOT_WAITING, "state": "cancelled"}
        assert service.keys.puts == [] and service.faults == []


# ------------------------------------------------------------------ a code, the machine's lock and the key holder ----


@pytest.mark.anyio
async def test_a_code_waits_while_a_job_holds_its_machine_within_a_bound_and_of_two_codes_at_once_one_is_put(
    tmp_path: Path, short: Path
) -> None:
    gated = Gated()
    gated.gates["start-after"].clear()
    async with _service(tmp_path, short, None, gated.works()) as service:
        try:
            attempt, start = await service.started()
            await service.until(attempt, "waiting")
            service.signins.wait = 0.2
            held = await service.ask(signins.COMPLETE, attempt=attempt, code="early#code", request_id="complete-0")
            machine = jobs.machine(str(HELD["identity"]))
            assert _code(held) == {"code": "lock.held", "holder": start, "resource": machine, "kind": signins.START}
            assert service.keys.puts == [] and (await service.signins.read(attempt) or {})["state"] == "waiting"
            service.signins.wait = WAITS
            gated.gates["complete-after"].clear()
            posted = [
                asyncio.create_task(
                    service.ask(signins.COMPLETE, attempt=attempt, code=f"code-{n}#x", request_id=f"complete-{n}")
                )
                for n in (1, 2)
            ]
            for _ in range(10):
                await asyncio.sleep(STEP)
                assert service.keys.puts == [] and not any(task.done() for task in posted)
            gated.gates["start-after"].set()
            replies = await asyncio.gather(*posted)
            taken = [reply["result"] for reply in replies if "result" in reply]
            assert [_code(reply) for reply in replies if "error" in reply] == [
                {"code": signins.NOT_WAITING, "state": "completing"}
            ]
            assert len(taken) == 1 and len(service.keys.puts) == 1, replies
            gated.gates["complete-after"].set()
            assert (await service.until(attempt, "signed_in"))["state"] == "signed_in"
            assert len(gated.codes) == 1 and gated.codes[0] in ("code-1#x", "code-2#x")
            assert service.faults == []
        finally:
            gated.opened()


@pytest.mark.anyio
async def test_a_code_the_key_holder_cannot_take_starts_no_job_and_its_attempt_still_waits(
    tmp_path: Path, short: Path
) -> None:
    gated = Gated()
    async with _service(tmp_path, short, None, gated.works()) as service:
        attempt, start = await service.started()
        await service.until(attempt, "waiting")
        service.keys.fails = True
        unsent = await service.ask(signins.COMPLETE, attempt=attempt, code="unsent#code", request_id="complete-1")
        assert _code(unsent) == {"code": signins.UNSENT}
        assert await service.rows("SELECT state, job FROM signins") == [("waiting", start)]
        completing = f"SELECT state FROM jobs WHERE kind = '{signins.COMPLETE}'"
        assert await service.rows(completing) == [("failed",)] and gated.codes == []
        assert len(service.faults) == 1 and "unsent#code" not in service.faults[0]
        service.keys.fails = False
        sent = await service.ask(signins.COMPLETE, attempt=attempt, code="sent#code", request_id="complete-2")
        assert isinstance(sent.get("result"), dict), sent
        assert (await service.until(attempt, "signed_in"))["state"] == "signed_in" and gated.codes == ["sent#code"]


@pytest.mark.anyio
async def test_a_code_of_a_job_closed_unstarted_is_dropped_its_attempt_failed(tmp_path: Path, short: Path) -> None:
    """A complete's job cancelled while its code is put, before its start begins (F2 of the update's model, §16.11):
    the job closes cancelled unstarted, its code is taken off the key holder's shelf unread, and the answer says the
    attempt failed, as its row does, never completing."""
    gated = Gated()
    async with _service(tmp_path, short, None, gated.works()) as service:
        attempt, _ = await service.started()
        await service.until(attempt, "waiting")

        async def cancelled(job: str) -> None:
            assert await service.store.write(functools.partial(jobs._cancelling, _audit, job, LAPTOP)) is None

        service.keys.putting = cancelled
        reply = await service.ask(signins.COMPLETE, attempt=attempt, code="late#code", request_id="complete-1")
        result = reply["result"]
        assert isinstance(result, dict) and result["state"] == "failed", reply
        job = result[signins.JOB]
        assert await service.rows(f"SELECT state FROM jobs WHERE id = '{job}'") == [(jobs.CANCELLED,)]
        assert service.keys.dropped == [job] and service.keys.shelf == {} and gated.codes == []
        shown = await service.signins.read(attempt)
        assert shown is not None and shown["state"] == "failed", shown


@pytest.mark.anyio
async def test_a_start_offered_once_a_code_was_refused_waits_while_the_code_s_job_ends_within_a_bound(
    tmp_path: Path, short: Path
) -> None:
    """Review 496's P1: the page offers signin.start as the attempt turns failed, while the complete's job still holds
    the machine; the start waits for it as a code does, and is refused lock.held only past Signins.wait."""
    gated = Gated()
    gated.ends = "failed"
    gated.gates["complete-after"].clear()
    async with _service(tmp_path, short, None, gated.works()) as service:
        try:
            attempt, _ = await service.started()
            await service.until(attempt, "waiting")
            reply = await service.ask(signins.COMPLETE, attempt=attempt, code="refused#code", request_id="complete-1")
            completing = reply["result"]
            assert isinstance(completing, dict), reply
            assert (await service.until(attempt, "failed"))["offered"] == signins.START
            service.signins.wait = 0.2
            held = await service.ask(signins.START, machine="alpha", request_id="start-2")
            machine = jobs.machine(str(HELD["identity"]))
            holder = completing[signins.JOB]
            assert _code(held) == {"code": "lock.held", "holder": holder, "resource": machine, "kind": signins.COMPLETE}
            service.signins.wait = WAITS
            again = asyncio.create_task(service.started("start-3"))
            for _ in range(10):
                await asyncio.sleep(STEP)
                assert not again.done()
            gated.gates["complete-after"].set()
            fresh, _ = await again
            assert fresh != attempt and (await service.until(fresh, "waiting"))["state"] == "waiting"
            assert service.faults == []
        finally:
            gated.opened()


@pytest.mark.anyio
async def test_a_service_started_again_hears_the_job_of_an_attempt_its_last_run_left_starting(
    tmp_path: Path, short: Path
) -> None:
    gated = Gated()
    gated.gates["start-before"].clear()
    async with _service(tmp_path, short, None, gated.works()) as service:
        attempt, _ = await service.started()
        await service.signins.aclose()
        machines = _machines(str(HELD["identity"]))
        again = signins.Signins(service.store, service.jobs, _audit, machines, service.keys.put, lambda: NOW)
        try:
            await again.recover()
            gated.gates["start-before"].set()

            async def waiting() -> bool:
                return (await again.read(attempt) or {}).get("state") == "waiting"

            assert await _polled(waiting), await again.read(attempt)
        finally:
            gated.opened()
            await again.aclose()


# ------------------------------------------------------------------ then: signin ----


@pytest.mark.anyio
async def test_a_create_with_then_signin_starts_an_attempt_once_its_job_succeeded_and_none_where_it_failed(
    tmp_path: Path, short: Path
) -> None:
    outcomes, held = {"alpha": "succeeded"}, asyncio.Event()

    async def deploy(ctx: main.Context) -> str:
        await held.wait()
        named = ctx.arguments.get("names")
        return outcomes[str(named[0])] if isinstance(named, list) else "failed"

    async def ended(service: Service, job: str, outcome: str) -> None:
        async def seen() -> bool:
            return await service.jobs.state(job) == outcome

        assert await _polled(seen), job

    gated = Gated()
    async with _service(tmp_path, short, None, {"deploy": deploy, **gated.works()}) as service:
        try:
            for named in ({}, {"names": []}):
                unnamed = await service.ask("deploy", then="signin", request_id="create-0", **named)
                assert _code(unnamed) == {"code": f"deploy.{signins.THEN}:value"}
                assert unnamed["error"]["code"] == api.ARGUMENTS
            first = (await service.ask("deploy", names=["alpha"], then="signin", request_id="create-1"))["result"]
            again = (await service.ask("deploy", names=["alpha"], then="signin", request_id="create-1"))["result"]
            assert isinstance(first, dict) and isinstance(again, dict) and again["id"] == first["id"]
            inputs = json.loads((service.folder / str(first["id"]) / jobs.INPUTS).read_text())
            stored = await service.rows(f"SELECT arguments FROM jobs WHERE id = '{first['id']}'")
            assert inputs["arguments"] == json.loads(str(stored[0][0])) == {"names": ["alpha"]}
            await service.signins.aclose()
            held.set()
            await ended(service, str(first["id"]), "succeeded")
            for _ in range(50):
                await asyncio.sleep(STEP)
                assert await service.rows("SELECT id FROM signins") == []
            for request, outcome in (("create-2", "failed"), ("create-3", "succeeded")):
                outcomes["alpha"] = outcome
                reply = await service.ask("deploy", names=["alpha"], then="signin", request_id=request)
                created = reply["result"]
                assert isinstance(created, dict), reply
                await ended(service, str(created["id"]), outcome)

            async def waiting() -> bool:
                return await service.rows("SELECT state FROM signins") == [("waiting",)]

            assert await _polled(waiting)
            chained = "SELECT s.machine, s.state, j.request_id FROM signins s JOIN jobs j ON j.id = s.job"
            assert await service.rows(chained) == [("alpha", "waiting", f"{signins.SIGNIN}:{created['id']}:0")]
            (attempt,) = await service.rows("SELECT id FROM signins")
            taken = await service.ask(signins.START, machine="alpha", request_id="start-again")
            assert _code(taken) == {"code": signins.TAKEN, "attempt": attempt[0]}
            refused = await service.ask("deploy", names=["alpha"], then="later", request_id="create-4")
            assert _code(refused)["code"] == "deploy.then:value"
            assert service.faults == []
        finally:
            held.set()
            gated.opened()


@pytest.mark.anyio
async def test_a_create_with_then_signin_starts_its_attempt_once_a_status_read_lands_the_vm_it_made(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card L37, found live at L43's sitting: the VM a create makes is in no status read that landed before its job
    ended, so the chain found nothing and started nothing, silently. It asks again, CHAINED_EVERY apart, until a read
    lands the VM (the deploy's close makes one due), said meanwhile, and starts the sign-in then."""
    monkeypatch.setattr(signins, "CHAINED_EVERY", 0.02)
    gated = Gated()
    async with _service(tmp_path, short, None, {"deploy": _succeeded, **gated.works()}) as service:
        try:
            real, looked = service.signins.machines, []

            async def landed_late(verb: str, arguments: Mapping[str, object]) -> list[approvals.Machine]:
                looked.append(verb)
                return [] if len(looked) < 4 else await real(verb, arguments)

            service.signins.machines = landed_late
            created = (await service.ask("deploy", names=["alpha"], then="signin", request_id="create-1"))["result"]
            assert isinstance(created, dict), created

            async def waiting() -> bool:
                return await service.rows("SELECT state FROM signins") == [("waiting",)]

            assert await _polled(waiting) and len(looked) >= 4
            assert service.signins.chained(str(created["id"])) == [] and service.faults == []
        finally:
            gated.opened()


async def _succeeded(ctx: main.Context) -> str:
    return "succeeded"


@pytest.mark.anyio
async def test_a_create_that_waits_for_an_approval_keeps_then_signin_in_what_is_approved_and_follows_its_job(
    tmp_path: Path, short: Path
) -> None:
    """An agent asks and a computer's page approves: the sign-in starts as the agent, the device that asked, whose
    own jobs alone it may follow. A repeat that drops then while the approval waits is answered with that approval,
    which still names the sign-in."""

    async def deploy(ctx: main.Context) -> str:
        return "succeeded"

    async def ask(**params: object) -> dict[str, object]:
        return await service.api.dispatch(api.Request("deploy", params), AGENT)

    async with _service(tmp_path, short, None, {"deploy": deploy, **Gated().works()}, approving=True) as service:
        asked = {"names": ["alpha"], "start": True, "then": signins.SIGNIN, "request_id": "create-1"}
        waits = _code(await ask(**asked))
        assert isinstance(waits, dict) and waits["code"] == approvals.REQUIRED, waits
        dropped = {name: value for name, value in asked.items() if name != signins.THEN}
        assert _code(await ask(**dropped)) == {"code": approvals.THEN_DIFFERS, "approval": waits["approval"]}
        assert await service.rows("SELECT id FROM signins") == []
        shown, approved = await _approved(service, waits["approval"])
        assert shown == {"names": ["alpha"], "start": True, "then": signins.SIGNIN}
        assert await _chained(service) == [("alpha", "agent1", "agent", f"{signins.SIGNIN}:{approved['id']}:0")]
        stored = await service.rows(f"SELECT arguments FROM jobs WHERE id = '{approved['id']}'")
        assert json.loads(str(stored[0][0])) == {"names": ["alpha"], "start": True}
        again = (await ask(**asked))["result"]
        assert isinstance(again, dict) and again["id"] == approved["id"], again
        assert service.faults == []


@pytest.mark.anyio
async def test_then_signin_added_on_a_repeat_is_answered_with_the_waiting_approval_and_after_it_starts_the_sign_in(
    tmp_path: Path, short: Path
) -> None:
    """A repeat that adds then while the approval waits is answered with that approval, which names no sign-in, so
    none follows its job; a repeat that adds it once the job is approved starts one, as a direct create's repeat may
    (signin.start is on no approval list, and every creator may start one)."""

    async def deploy(ctx: main.Context) -> str:
        return "succeeded"

    async with _service(tmp_path, short, None, {"deploy": deploy, **Gated().works()}, approving=True) as service:
        asked = {"names": ["alpha"], "start": True, "request_id": "create-1"}
        waits = _code(await service.ask("deploy", **asked))
        assert isinstance(waits, dict) and waits["code"] == approvals.REQUIRED, waits
        added = _code(await service.ask("deploy", **asked, then=signins.SIGNIN))
        assert added == {"code": approvals.THEN_DIFFERS, "approval": waits["approval"]}
        shown, approved = await _approved(service, waits["approval"])
        assert shown == {"names": ["alpha"], "start": True}

        async def succeeded() -> bool:
            return await service.jobs.state(str(approved["id"])) == "succeeded"

        assert await _polled(succeeded)
        assert await service.rows("SELECT id FROM signins") == []
        again = (await service.ask("deploy", **asked, then=signins.SIGNIN))["result"]
        assert isinstance(again, dict) and again["id"] == approved["id"], again
        assert await _chained(service) == [("alpha", "laptop1", "computer", f"{signins.SIGNIN}:{approved['id']}:0")]
        assert service.faults == []


def test_then_signin_wraps_only_an_operation_that_starts_a_job_over_the_machines_it_names() -> None:
    made = jobs.Jobs(None, None, _audit)
    held = signins.Signins(None, made, _audit, _machines("i"))

    async def handler(arguments: Mapping[str, object], caller: api.Caller) -> object:
        return {}

    assert signins.THEN in held.then(made.operation("deploy", "deploy", DEPLOY)).own
    nameless = made.operation("cancel", "cancel", REBUILD)
    for operation in (made.operation("rebuild", None, REBUILD), nameless, api.Operation("create", "deploy", handler)):
        with pytest.raises(ValueError, match="no then: signin"):
            held.then(operation)


# ------------------------------------------------------------------ held to their forms, in this process ----


def _event(**over: object) -> dict[str, object]:
    data = {"attempt": "e" * 32, "lasts": 60} | {name: over.pop(name) for name in ("attempt", "lasts") if name in over}
    return {"kind": signins.EVENT, "machine": "alpha", "text": "said", "data": {**data, signins.HELD: {**HELD, **over}}}


@pytest.mark.parametrize(
    ("event", "taken"),
    [
        pytest.param(_event(), True, id="whole"),
        pytest.param({**_event(), "kind": "step"}, False, id="another-kind"),
        pytest.param(_event(attempt="d" * 32), False, id="another-attempt"),
        pytest.param(_event(machine="beta"), False, id="another-machine"),
        pytest.param(_event(state="starting"), False, id="starting-moves-nothing"),
        pytest.param(_event(state="expired"), False, id="expired-is-the-service-s-own"),
        pytest.param(_event(page="https://example.com/oauth/authorize?x"), False, id="a-page-not-claude-s"),
        pytest.param(_event(page=""), True, id="no-short-page"),
        pytest.param(_event(page=f"{HELD['page']} x"), False, id="a-page-with-more-after-it"),
        pytest.param(_event(port=0), False, id="port-zero"),
        pytest.param(_event(port=65536), False, id="port-past"),
        pytest.param(_event(port=True), False, id="port-a-flag"),
        pytest.param(_event(invocation="x" * 32), False, id="invocation-not-hex"),
        pytest.param(_event(invocation=""), True, id="on-the-pipe"),
        pytest.param(_event(unit="a b"), False, id="unit-with-a-space"),
        pytest.param(_event(began=float("nan")), False, id="began-nan"),
        pytest.param(_event(login=None), True, id="login-unknown"),
        pytest.param(_event(login=["1"]), False, id="login-of-strings"),
        pytest.param(_event(lasts=-1), False, id="lasts-negative"),
        pytest.param(_event(lasts=signins.LASTS_MOST + 1), False, id="lasts-past"),
        pytest.param({**_event(), "text": 7}, False, id="words-not-text"),
    ],
)
def test_a_job_s_signin_event_moves_its_attempt_only_whole_and_of_its_form(
    event: dict[str, object], taken: bool
) -> None:
    assert (signins.heard(event, "e" * 32) is not None) == taken


def test_the_attempt_the_record_holds_is_the_keeper_s_held_again() -> None:
    held = work.held_of(HELD)
    assert held == keeper.Held(
        HELD["id"], HELD["identity"], "alpha", "waiting", HELD["page"], unit=UNIT, invocation="0f" * 16, began=12.5,
        login=(1, 2, 3, 4),
    )  # fmt: skip
    said = {**dataclasses.asdict(held), "login": [1, 2, 3, 4]}
    said.pop("said")
    event = {
        "kind": signins.EVENT,
        "machine": "alpha",
        "text": "",
        "data": {"attempt": "e" * 32, "lasts": 0, "held": said},
    }
    found = signins.heard(event, "e" * 32)
    assert found is not None and work.held_of({**found.held, "login": list(held.login or ())}) == held
    with pytest.raises(main.Refused):
        work.held_of({**HELD, "state": "failed"})


@pytest.mark.parametrize(
    ("state", "said", "becomes"),
    [
        ("starting", "waiting", "waiting"),
        ("starting", "failed", "failed"),
        ("starting", "signed_in", "starting"),
        ("completing", "waiting", "waiting"),
        ("completing", "signed_in", "signed_in"),
        ("completing", "cancelled", "cancelled"),
        ("waiting", "signed_in", "waiting"),
        ("failed", "waiting", "failed"),
        ("expired", "signed_in", "expired"),
    ],
)
def test_an_event_moves_an_attempt_only_from_the_states_its_job_acts_in(state: str, said: str, becomes: str) -> None:
    connection = _kept(state)
    signins._unheard("a", "other", "failed", NOW, connection)
    signins._heard("a", "other", signins.Said("failed", HELD, "", 60), NOW, connection)
    signins._heard("a", "j", signins.Said(said, HELD, "", 60), NOW, connection)
    expires = 60 if (state, becomes) == ("starting", "waiting") else None
    assert connection.execute("SELECT state, expires_at FROM signins").fetchall() == [(becomes, expires)]


@pytest.mark.parametrize(
    ("ended", "outcome"), [("cancelled", "succeeded"), ("waiting", "failed"), ("signed_in", "failed")]
)
def test_a_cancel_s_job_succeeds_only_where_the_keeper_ended_claude(
    monkeypatch: pytest.MonkeyPatch, ended: str, outcome: str
) -> None:
    """Review 652's L2: the cancel's work ends succeeded only where the keeper's end left claude cancelled, else
    failed, which the client then says as a cancel that missed."""

    async def reached(reach: object, ctx: object) -> object:
        return SimpleNamespace()

    async def end(on: object, held: object, told: object = None) -> object:
        return SimpleNamespace(state=ended)

    monkeypatch.setattr(work, "_reached", reached)
    monkeypatch.setattr(work.keeper, "end", end)
    ctx = SimpleNamespace(arguments={signins.ATTEMPT: "a" * 32, signins.HELD: {"state": "waiting", "id": "a" * 32}})
    assert asyncio.run(work._cancel(None, ctx)) == outcome


def test_a_waiting_attempt_moves_on_only_by_its_cancel_s_job_and_that_job_is_watched_again_at_a_restart() -> None:
    """Card L21e: a cancel's job holds a waiting attempt, whose own event alone moves it on from waiting; recover
    watches it again as it does a start's or a complete's."""
    connection = _kept("waiting")
    assert signins._unsettled(connection) == []
    signins._heard("a", "j", signins.Said("cancelled", HELD, "", 0), NOW, connection)
    assert connection.execute("SELECT state FROM signins").fetchall() == [("waiting",)]
    connection.execute("UPDATE jobs SET kind = ?", (signins.CANCEL,))
    assert signins._unsettled(connection) == [("a", "j")]
    signins._heard("a", "j", signins.Said("waiting", HELD, "", 60), NOW, connection)
    signins._heard("a", "j", signins.Said("cancelled", HELD, "", 0), NOW, connection)
    assert connection.execute("SELECT state, ended_at FROM signins").fetchall() == [("cancelled", NOW)]
    assert signins._unsettled(connection) == []


def _kept(state: str) -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.executescript(store.SCHEMA_1)
    _put(connection)
    connection.execute("INSERT INTO jobs (id, kind, state, request_id, arguments, created_at) VALUES ('j', 'k', "
                       "'running', 'r', '{}', 0)")  # fmt: skip
    connection.execute("INSERT INTO signins (id, machine, identity, state, job, held, said, created_at) VALUES ('a', "
                       "'alpha', 'i', ?, 'j', '{}', '', 0)", (state,))  # fmt: skip
    return connection


def test_an_agent_reads_only_an_attempt_its_own_start_began_and_a_person_s_device_any() -> None:
    """Review 652's M4: signin.read's rule, as an agent follows only its own jobs: agent1 reads the attempt its start
    began, never the one a person's start began nor one another agent's start only names in another argument."""
    connection = _kept("waiting")
    connection.execute(
        "INSERT INTO devices (name, kind, public_key, fingerprint, added_at, enrolled_by) VALUES (?, 'agent', ?, ?, 0,"
        " (SELECT min(id) FROM devices WHERE kind = 'computer'))",
        ("agent2", "ssh-ed25519 agent2", "SHA256:agent2"),
    )
    ids = dict(connection.execute("SELECT name, id FROM devices").fetchall())
    mine, theirs, named = "a" * 32, "b" * 32, "c" * 32
    for job, device, given in (
        ("s1", ids["agent1"], {signins.ATTEMPT: mine}),
        ("s2", ids["laptop1"], {signins.ATTEMPT: theirs}),
        ("s3", ids["agent2"], {signins.ATTEMPT: named, "note": theirs}),
    ):
        connection.execute(
            "INSERT INTO jobs (id, kind, state, device, request_id, arguments, created_at) VALUES (?, ?, 'succeeded', "
            "?, ?, ?, 0)",
            (job, signins.START, device, job, json.dumps(given)),
        )
    other = api.Caller(METHODS, 1000, Role.BRIDGE, "agent2")
    read = [
        (str(caller.device), attempt)
        for caller in (LAPTOP, AGENT, other)
        for attempt in (mine, theirs)
        if signins._readable(attempt, caller, connection)
    ]
    assert read == [("laptop1", mine), ("laptop1", theirs), ("agent1", mine)]


PORT = 41234
FULL = (
    "https://claude.ai/oauth/authorize?code=true&client_id=x&redirect_uri=http%3A%2F%2Flocalhost%3A41234%2Fcallback"
    "&state=s1"
)
RETURN = Secret(f"http://localhost:{PORT}/callback?code=c1&state=s1")


def test_only_the_computer_whose_start_began_a_waiting_attempt_reads_its_full_page_and_an_address_is_a_value() -> None:
    """Card L21k (L21e's Q3): signin.read shows a waiting attempt's full page and its callback's port to the computer
    whose own start began it alone, never to an agent, another device or the page; and the complete takes the address
    a browser came back to as its value beside the code, one word of that form alone."""
    connection = _kept("waiting")
    ids = dict(connection.execute("SELECT name, id FROM devices").fetchall())
    mine, theirs = "a" * 32, "b" * 32
    for job, device, attempt in (("s1", ids["laptop1"], mine), ("s2", ids["agent1"], theirs)):
        connection.execute(
            "INSERT INTO jobs (id, kind, state, device, request_id, arguments, created_at) VALUES (?, ?, 'succeeded', "
            "?, ?, ?, 0)",
            (job, signins.START, device, job, json.dumps({signins.ATTEMPT: attempt})),
        )
    page = api.Caller(METHODS, 1000, Role.BRIDGE, None)
    whole = [
        (str(caller.device), attempt)
        for caller in (LAPTOP, AGENT, page)
        for attempt in (mine, theirs)
        if signins._begun_by(attempt, caller, "computer", connection)
    ]
    assert whole == [("laptop1", mine)]
    held = {**HELD, "full_page": FULL, "port": PORT}
    found = signins.Attempt(mine, "alpha", "i", "waiting", "s1", held, "", 0, None, None)
    assert (found.shown(NOW, True)["full_page"], found.shown(NOW, True)["port"]) == (FULL, PORT)
    assert "full_page" not in found.shown(NOW) and "port" not in found.shown(NOW)
    assert "full_page" not in dataclasses.replace(found, state="signed_in").shown(NOW, True)
    assert "full_page" not in dataclasses.replace(found, held={**held, "unit": ""}).shown(NOW, True)
    connection.execute(
        "INSERT INTO jobs (id, kind, state, device, request_id, arguments, created_at) VALUES ('c1', ?, 'succeeded', ?,"
        " 'c1', '{}', 0)",
        (signins.COMPLETE, ids["laptop1"]),
    )
    asked = [(caller, job) for caller in (LAPTOP, AGENT, page, PAGE) for job in ("s1", "s2", "c1")]
    assert [(str(caller.device), job) for caller, job in asked if jobs._whole(job, caller, connection)] == [
        ("laptop1", "s1")
    ]
    event = {"kind": signins.EVENT, "text": "t", "data": {signins.ATTEMPT: mine, signins.HELD: held}}
    line = json.dumps({"seq": 1, **event}).encode() + b"\n"
    kept = {name: value for name, value in held.items() if name not in ("full_page", "port")}
    assert listing._page(line, 0, False)[0][0]["event"]["data"][signins.HELD] == kept
    assert listing._page(line, 0, True)[0][0]["event"]["data"][signins.HELD] == held
    assert signins.coded(RETURN.reveal()) and signins.coded("the-code#the-state")
    for value in ("http://evil.example:1/callback?code=c", f"http://localhost:{PORT}/callback?code=c d", "x"):
        assert not signins.coded(value), value


@pytest.mark.parametrize("given", ["an address", "another's address", "a code"])
def test_a_complete_given_the_browser_s_return_sends_it_on_and_one_not_the_attempt_s_own_is_refused(
    monkeypatch: pytest.MonkeyPatch, given: str
) -> None:
    """Card L21k: the complete's job hands an address of the attempt's own callback to keeper.returned, succeeding only
    where the attempt signed in; one of another port or state is refused before the machine is touched; a code goes to
    keeper.complete as before."""
    called: list[str] = []

    async def reached(reach: object, ctx: object) -> object:
        called.append("reached")
        return SimpleNamespace()

    async def returned(on: object, held: object, address: Secret, told: object = None) -> object:
        called.append(f"returned {address.reveal()}")
        return SimpleNamespace(state="signed_in")

    async def complete(on: object, held: object, code: Secret, told: object = None) -> object:
        called.append("complete")
        return SimpleNamespace(state="waiting")

    monkeypatch.setattr(work, "_reached", reached)
    monkeypatch.setattr(work.keeper, "returned", returned)
    monkeypatch.setattr(work.keeper, "complete", complete)
    another = RETURN.reveal().replace("s1", "s2")
    value = {"an address": RETURN.reveal(), "a code": "the-code#the-state"}.get(given, another)

    async def take(name: str) -> Secret:
        return Secret(value)

    held = {**HELD, "full_page": FULL, "port": PORT}
    ctx = SimpleNamespace(arguments={signins.ATTEMPT: "a" * 32, signins.HELD: held}, take=take)
    if given == "another's address":
        with pytest.raises(main.Refused):
            asyncio.run(work._complete(None, ctx))
        assert called == []
        return
    assert asyncio.run(work._complete(None, ctx)) == "succeeded"
    assert called == ["reached", f"returned {value}" if given == "an address" else "complete"]


def test_the_keeper_sends_a_return_from_the_machine_to_claude_s_callback_then_watches_the_attempt_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Card L21k: keeper.returned sends the attempt's own callback address, a Secret on standard input alone, by
    RETURNER, its watch of claude's end started first (review 674's L3); one not its own, or an attempt not in its
    unit, sends nothing; a return that reaches no listener ends the attempt failed, the address struck from its
    words."""
    runs: list[tuple[list[str], object]] = []
    status = {"now": 0}
    ended: list[str] = []

    order: list[str] = []

    async def run(argv: list[str], limits: object = None, stdin: object = None, **_: object) -> object:
        runs.append((argv, stdin))
        order.append("returned")
        return base_runner.Done(status["now"], () if status["now"] == 0 else ("ConnectionRefusedError",), "")

    async def watched(ctx: object, signin: claude.Signin, told: object = None, python: str = "") -> claude.Signin:
        order.append("watch")
        await asyncio.sleep(0)
        return dataclasses.replace(signin, state="signed_in")

    async def end(ctx: object, ident: str, python: str, invocation: object) -> None:
        ended.append(ident)

    monkeypatch.setattr(keeper, "watch", watched)
    monkeypatch.setattr(keeper, "_end", end)
    ctx = SimpleNamespace(job=SimpleNamespace(redact=lambda secret: None), run=run, machine="alpha")
    held = work.held_of({**HELD, "full_page": FULL, "port": PORT})
    assert asyncio.run(keeper.returned(ctx, held, RETURN)).state == "signed_in" and order == ["watch", "returned"]
    assert runs[0][0][4:] == [str(PORT), str(keeper.RETURN_SECONDS)] and runs[0][1] is RETURN
    assert RETURN.reveal() not in " ".join(runs[0][0])
    other = Secret(RETURN.reveal().replace("s1", "s2"))
    assert asyncio.run(keeper.returned(ctx, held, other)) is held and len(runs) == 1
    piped = dataclasses.replace(held, unit="")
    assert asyncio.run(keeper.returned(ctx, piped, RETURN)) is piped and len(runs) == 1
    status["now"] = 4
    failed = asyncio.run(keeper.returned(ctx, held, RETURN))
    assert failed.state == "failed" and "ConnectionRefusedError" in failed.said and RETURN.reveal() not in failed.said
    assert ended == [held.id]


@pytest.mark.parametrize("address", ["its own", "another's", "its own, a proxy set"])
def test_returner_sends_the_return_to_claude_s_callback_on_the_machine_s_loopback_and_follows_no_redirect(
    address: str,
) -> None:
    """Card L21k: RETURNER, run on the machine, sends the address read from its standard input to localhost at the
    port it is given, taking claude's redirect as the return's answer without following it, never by a proxy the
    environment names (review 674's M3); an address of another port is refused (3) unsent. Its redirect points back
    here, so one followed would be seen, and the proxy stood in sees what reaches it."""
    import http.server
    import subprocess
    import sys
    import threading

    from servers import Server

    seen: list[str] = []

    class Claude(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append(self.path)
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_address[1]}/followed")
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            return None

    with Server(("127.0.0.1", 0), Claude) as server, Server(("127.0.0.1", 0), Claude) as proxy:
        port, through = server.server_address[1], proxy.server_address[1]
        for each in (server, proxy):
            threading.Thread(target=each.serve_forever, args=(0.05,), daemon=True).start()
        to = port + 1 if address == "another's" else port
        given = f"http://localhost:{to}/callback?code=c1&state=s1"
        argv = [sys.executable, "-I", "-c", keeper.RETURNER, str(port), "5"]
        set_ = f"http://127.0.0.1:{through}" if address == "its own, a proxy set" else ""
        env = {**os.environ, "no_proxy": "", "NO_PROXY": "", "http_proxy": set_, "HTTP_PROXY": set_}
        ran = subprocess.run(argv, input=given + "\n", capture_output=True, text=True, timeout=30, check=False, env=env)
        server.shutdown()
        proxy.shutdown()
    own = (0, ["/callback?code=c1&state=s1"])
    assert (ran.returncode, seen) == (own if address != "another's" else (3, [])), ran.stdout


def test_tailscale_s_page_reaches_the_computer_whose_start_it_is_alone() -> None:
    """Card L21m with review 674's H1, and card B6's D1: a tailscale.start job's page, in its event's data and its
    words, is relayed whole to the person's computer whose own start it is, and to that computer's page for a start its
    page made, as the job's admitted row says; struck for another computer, an agent, a revoked device, the page for a
    terminal's start or a Claude sign-in's, a phone's page (a joined device with no key) for its own, and the page once
    that row is folded away."""
    connection = _kept("waiting")
    _another(connection)
    connection.execute(
        "INSERT INTO devices (name, kind, public_key, fingerprint, added_at) VALUES ('laptop3', 'computer',"
        " 'ssh-ed25519 laptop3', 'SHA256:laptop3', 0)"
    )
    connection.execute(
        "INSERT INTO devices (name, kind, public_key, fingerprint, node, added_at) VALUES ('phone1', ?, NULL, NULL,"
        " 'nPHONE1', 0)",
        (approvals.APPROVER,),
    )
    phone = api.Caller(frozenset(), None, Role.SERVICE, "phone1")
    clock = [NOW]
    trail = audit.Trail(store=None, sent=0, loop=_Loop(), clock=lambda: clock[0])

    def admitted(job: str, caller: api.Caller, kind: str = names.START_TAILSCALE) -> None:
        taken = jobs._admit(trail.job, job, kind, "{}", job, {}, caller, clock[0], connection)
        assert isinstance(taken, jobs._Taken), taken

    admitted("folded", PAGE)
    clock[0] = NOW + 1
    admitted("t1", LAPTOP)
    admitted("p1", PAGE)
    admitted("s1", PAGE, names.START_SIGNIN)
    admitted("p3", api.Caller(frozenset(), None, Role.SERVICE, "laptop3"))
    admitted("ph", phone)
    audit.mark(connection.execute("SELECT max(seq) FROM audit").fetchone()[0], connection)
    assert audit.fold(connection, NOW + 1, NOW + 1, 1) == (1, None)
    connection.execute("UPDATE devices SET revoked_at = 1 WHERE name = 'laptop3'")
    page = "https://login.tailscale.com/a/0123456789ab"
    event = {"kind": "tailscale", "text": f"alpha: sign in to Tailscale at {page} now", "data": {"page": page}}
    rows = [
        ("t1", LAPTOP, True),
        ("t1", AGENT, False),
        ("t1", api.Caller(METHODS, 1000, Role.BRIDGE, "agent1", agent=True), False),
        ("t1", PAGE, False),
        ("p1", PAGE, True),
        ("p1", api.Caller(frozenset(), None, Role.SERVICE, "laptop2"), False),
        ("p1", AGENT, False),
        ("p3", api.Caller(frozenset(), None, Role.SERVICE, "laptop3"), False),
        ("folded", PAGE, False),
        ("s1", PAGE, False),
        ("ph", phone, False),
    ]
    assert [jobs._whole(job, caller, connection) for job, caller, _ in rows] == [whole for _, _, whole in rows]
    struck = jobs.withheld(jobs.Notice(1, {**event, "data": {**event["data"], "state": "waiting"}})).event
    assert struck["data"] == {"state": "waiting"}
    assert struck["text"] == f"alpha: sign in to Tailscale at {jobs.WITHHELD} now"


@pytest.mark.parametrize("held", [1, 0, 2])
def test_tailscale_s_jobs_are_asked_by_a_vm_s_name_and_given_its_one_machine_s_identity(held: int) -> None:
    """Card L21m: the service gives a Tailscale job the identity of the one machine of the name asked, as a sign-in's
    start finds it; none or several of that name is refused signin.no_machine, no job started."""
    from claude_vm.control.service import main as served

    given: list[Mapping[str, object]] = []

    async def handler(arguments: Mapping[str, object], caller: object) -> object:
        given.append(arguments)
        return {"job_id": "j"}

    async def machines(verb: str, arguments: Mapping[str, object]) -> list[object]:
        assert (verb, arguments) == ("login", {"names": ["alpha"]})
        found = [SimpleNamespace(name="alpha", identity=f"{n}" * 40) for n in range(held)]
        return [SimpleNamespace(name="beta", identity="e" * 40), *found]

    operation = api.Operation(names.START_TAILSCALE, None, handler)  # type: ignore[arg-type]
    named = served._naming(operation, SimpleNamespace(machines=machines))  # type: ignore[arg-type]
    if held != 1:
        with pytest.raises(api.Refused) as refused:
            asyncio.run(named.handler({"machine": "alpha", "request_id": "r"}, LAPTOP))
        assert refused.value.code == signins.NO_MACHINE and given == []
        return
    assert asyncio.run(named.handler({"machine": "alpha", "request_id": "r"}, LAPTOP)) == {"job_id": "j"}
    assert given == [{"machine": "0" * 40, "request_id": "r"}]


@pytest.mark.anyio
async def test_a_name_two_hosts_hold_is_signed_in_on_the_host_its_start_names_alone(
    tmp_path: Path, short: Path
) -> None:
    """Card B6: signin.start finds a name two hosts hold on the host it names (HOSTED, as the opened fleet reads its
    machines); with no host, or a host that holds no such name, it answers signin.no_machine and starts nothing."""
    fleet = opened.Opened(None, None, None)  # type: ignore[arg-type]
    placed = (("lab", "alpha", "e"), ("far", "alpha", "f"), ("spare", "beta", "0"))
    held = {host: (opened.Found(host, name, n * 40, 100, "running", ""),) for host, name, n in placed}

    async def refresh() -> dict[str, tuple[opened.Found, ...]]:
        return held

    fleet.refresh = refresh  # type: ignore[method-assign]
    gated = Gated()
    async with _service(tmp_path, short, None, gated.works(), machines=fleet.machines) as service:
        try:
            unnamed = await service.ask(signins.START, machine="alpha", request_id="start-1")
            hosted = await service.ask(signins.START, machine="alpha", host="far", request_id="start-2")
            elsewhere = await service.ask(signins.START, machine="alpha", host="spare", request_id="start-3")
            started = await service.rows("SELECT identity FROM signins")
        finally:
            gated.opened()
    refused = {"code": signins.NO_MACHINE}
    assert (_code(unnamed), _code(elsewhere)) == (refused, refused)
    assert "result" in hosted and started == [("f" * 40,)], (hosted, started)


def test_a_cancel_s_job_shows_the_attempt_it_cancels() -> None:
    """Review 652's L4: the jobs page's attempts of a job (of_job) are those of its start, complete and cancel alike."""
    connection = _kept("cancelled")
    connection.execute(
        "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at) VALUES ('c', ?, 'succeeded', 'c', ?, 0)",
        (signins.CANCEL, json.dumps({signins.ATTEMPT: "a"})),
    )
    assert [found.id for found in signins._of_job("c", connection) if found is not None] == ["a"]


def test_a_code_for_an_attempt_not_waiting_and_a_start_for_no_machine_are_refused_once_the_caller_is_checked() -> None:
    held = signins.Signins(None, jobs.Jobs(None, None, _audit), _audit, _machines("i"))
    for state in ("starting", "completing", "signed_in", "failed", "expired", "cancelled"):
        connection = _kept(state)
        refused = held._completing("a", "c" * 32, "complete-1", LAPTOP, NOW, True, connection)
        assert isinstance(refused, api.Refused) and (refused.code, refused.facts) == (
            signins.NOT_WAITING,
            {"state": state},
        )
        assert connection.execute("SELECT id FROM jobs").fetchall() == [("j",)]
    given = {signins.ATTEMPT: "d" * 32, signins.MACHINE: "beta", signins.IDENTITY: None}
    nowhere = held._begun("d" * 32, "e" * 32, given, "start-1", LAPTOP, NOW, True, connection)
    assert nowhere is not None and nowhere.code == signins.NO_MACHINE
    connection.execute("UPDATE devices SET revoked_at = 1 WHERE name = 'laptop1'")
    revoked = held._begun("d" * 32, "e" * 32, given, "start-2", LAPTOP, NOW, True, connection)
    assert revoked is not None and revoked.code == "method.not_admitted"
    outcomes = "SELECT operation, outcome FROM audit WHERE operation = ? ORDER BY rowid"
    audited = connection.execute(outcomes, (signins.START,)).fetchall()
    assert audited == [(signins.START, signins.NO_MACHINE), (signins.START, "method.not_admitted")]


def test_each_job_of_a_sign_in_is_given_its_machine_s_place_and_a_machine_the_fleet_places_nowhere_is_refused() -> None:
    """L46c (the coordinator's Q2): a start's job and a complete's are each given the place the fleet gives the identity
    resolved at admission; a machine it gives none, never read or since gone from the fleet, is refused
    machine.no_address, audited, its attempt as it was and no job admitted."""
    places: dict[str, dict[str, object]] = {"i": {"host": "lab", "address": "192.0.2.5", "vmid": 100}}
    held = signins.Signins(None, jobs.Jobs(None, None, _audit), _audit, _machines("i"), place=places.get)
    assert held._placed("i") == {signins.PLACE: places["i"]} and held._placed("k") == {signins.PLACE: None}
    began = _kept("failed")
    given = {signins.ATTEMPT: "d" * 32, signins.MACHINE: "alpha", signins.IDENTITY: "k", **held._placed("k")}
    started = held._begun("d" * 32, "e" * 32, given, "start-1", LAPTOP, NOW, True, began)
    assert started is not None and started is not True and started.code == signins.UNPLACED
    places.clear()
    gone = _kept("waiting")
    refused = held._completing("a", "c" * 32, "complete-2", LAPTOP, NOW, True, gone)
    assert isinstance(refused, api.Refused) and refused.code == signins.UNPLACED
    assert gone.execute("SELECT state FROM signins").fetchall() == [("waiting",)]
    assert gone.execute("SELECT id FROM jobs").fetchall() == [("j",)]
    for connection, method in ((began, signins.START), (gone, signins.COMPLETE)):
        outcomes = "SELECT outcome FROM audit WHERE operation = ? AND outcome = ?"
        assert connection.execute(outcomes, (method, signins.UNPLACED)).fetchall() == [(signins.UNPLACED,)]


def test_a_sign_in_and_a_deploy_of_one_vm_never_run_at_once_whichever_is_let_in_first() -> None:
    """Card L59c's Q5 (review 536): a sign-in's job holds the VM its place names as a deploy naming it holds it (case,
    - and _ alike), and its host's VMs shared, so a deploy of that VM, or one naming none, is refused lock.held while
    the sign-in holds it, and a sign-in while the deploy does; another VM's sign-in goes on beside a deploy."""
    from claude_vm.control.job import verbs

    made = jobs.Jobs(None, SimpleNamespace(busy=lambda: False), _audit)  # type: ignore[arg-type]
    made.plans[names.DEPLOY] = verbs.plan()
    places = {"i": {"host": "lab", "name": "Alpha_1"}, "k": {"host": "lab", "name": "beta"}}
    held = signins.Signins(None, made, _audit, _machines("i"), place=places.get)

    def signing(identity: str, n: int, connection: sqlite3.Connection) -> object:
        given: dict[str, object] = {signins.ATTEMPT: f"{n:032x}", signins.MACHINE: "x", signins.IDENTITY: identity}
        given.update(held._placed(identity))
        return held._begun(f"{n:032x}", f"{n:032x}", given, f"start-{n}", LAPTOP, NOW, False, connection)

    def deploying(named: list[str] | None, n: int, connection: sqlite3.Connection) -> object:
        given = {verbs.HOSTED: "lab", **({"names": named} if named is not None else {})}
        return made.admitted(f"d{n}", names.DEPLOY, given, f"deploy-{n}", LAPTOP, None, connection)

    first = _kept("failed")
    assert deploying(["alpha-1"], 1, first) is None
    refused = signing("i", 2, first)
    assert isinstance(refused, api.Refused) and refused.code == "lock.held"
    assert refused.facts["resource"] == "vm:lab/alpha-1" and refused.facts["holder"] == "d1"
    assert signing("k", 3, first) is True
    second = _kept("failed")
    assert signing("i", 4, second) is True
    for n, named in enumerate((["ALPHA-1"], ["alpha_1"], None), 5):
        lost = deploying(named, n, second)
        assert isinstance(lost, api.Refused) and lost.code == "lock.held", named
    assert verbs.placed(None) == {} and verbs.placed({"host": "lab"}) == {}


def test_a_sign_in_is_started_by_a_computer_an_agent_or_the_page_and_completed_by_a_computer_or_the_page_alone() -> (
    None
):
    seats = admission.table({})
    for seat, starts, completes, reads in (
        ((Role.BRIDGE, admission.Kind.COMPUTER), True, True, True),
        ((Role.BRIDGE, admission.Kind.AGENT), True, False, True),
        ((Role.BRIDGE, admission.Kind.EDITOR), False, False, False),
        ((Role.SERVICE, None), True, True, True),
        ((Role.JOB, None), False, False, False),
        ((Role.ROOT, None), False, False, False),
    ):
        assert (signins.START in seats[seat], signins.COMPLETE in seats[seat]) == (starts, completes), seat
        # card L21e: an attempt read by whoever may start one, and cancelled by whoever may complete one
        assert (signins.READ in seats[seat], signins.CANCEL in seats[seat]) == (reads, completes), seat
