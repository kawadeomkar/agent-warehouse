"""Claude's sign-in as a resource of the service's, lib/claude_vm/control/service/signins.py, and its two jobs' work,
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
import json
import os
import secrets
import signal
import socket
import sqlite3
import tempfile
from collections.abc import AsyncIterator, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from aw_machine import Machine, filed, machine, ssh_stand_in, target
from aw_signins import CLAUDE_RELEASE
from harness import REPO
from test_aw_signin_claude import REFUSED, SHORT, _calls, _credentials, _settings, _state
from test_aw_signin_keeper import _claude, _file, _pid
from test_control_job import _handed, _serving
from test_control_jobs import DEPLOY, _audit, _put
from test_processes import _until

from claude_vm.control import names
from claude_vm.control.job import main
from claude_vm.control.job import signin as work
from claude_vm.control.names import Role
from claude_vm.control.service import admission, api, approvals, jobs, signins, store
from claude_vm.fleet import paths
from claude_vm.guest.layer2 import step
from claude_vm.guest.signin import claude, keeper
from claude_vm.runs import job as base
from claude_vm.secret import Secret

NOW = 1_000_000
STEP = 0.01
WAITS = 20.0
CANARY = "l27-canary-code"
METHODS = frozenset({signins.START, signins.COMPLETE, "deploy", jobs.FOLLOW})
LAPTOP = api.Caller(METHODS, 1000, Role.BRIDGE, "laptop1")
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
    inputs, as the service put them, each taken once."""

    def __init__(self) -> None:
        self.grants: dict[str, str] = {}
        self.shelf: dict[tuple[str, str], str] = {}
        self.puts: list[tuple[str, str]] = []

    async def put(self, job: str, name: str, value: Secret) -> None:
        self.puts.append((job, name))
        self.shelf[job, name] = value.reveal()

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

    async def start(self, job: str, folder: Path, method: str, arguments: Mapping[str, object]) -> None:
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


def _machines(made: Machine | None) -> approvals.Machines:
    async def machines(verb: str, arguments: Mapping[str, object]) -> list[approvals.Machine]:
        named = arguments.get("names")
        known = [] if made is None else [approvals.Machine("alpha", made.identity, 100)]
        return [one for one in known if isinstance(named, list) and one.name in named]

    return machines


def _reach(made: Machine, runs: list[base.Job]) -> work.Reach:
    async def reach(ctx: main.Context, machine: str) -> step.Context:
        assert machine == "alpha"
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
    tmp_path: Path, short: Path, made: Machine | None, kinds: Mapping[str, main.Work] | None = None
) -> AsyncIterator[Service]:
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
            made_jobs = jobs.Jobs(kept, units, _audit, folder, STEP, fault=fault)
            held = signins.Signins(kept, made_jobs, _audit, _machines(made), keys.put, lambda: now[0], fault)
            operations = (*held.operations(), held.then(made_jobs.operation("deploy", "deploy", DEPLOY)))
            served = api.Api("3.1.0", (*operations, made_jobs.follower()))
            try:
                yield Service(kept, made_jobs, held, served, keys, folder, now, faults)
            finally:
                await units.aclose()
                await held.aclose()
                await made_jobs.aclose()
    finally:
        for run in runs:
            base.drop(run)


def _code(reply: Mapping[str, object]) -> object:
    error = reply.get("error")
    return error["data"] if isinstance(error, dict) else reply


async def _events(service: Service, job: str) -> list[Mapping[str, object]]:
    return [notice.event async for notice in service.jobs.follow(job)]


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
        written = [path.read_bytes() for path in [*service.folder.rglob("*"), tmp_path / "s.sqlite"] if path.is_file()]
        assert all(CANARY.encode() not in each for each in written)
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


# ------------------------------------------------------------------ then: signin ----


@pytest.mark.anyio
async def test_a_create_with_then_signin_starts_an_attempt_once_its_job_succeeded_and_none_where_it_failed(
    tmp_path: Path, short: Path, alpha: Machine
) -> None:
    outcomes = {"alpha": "succeeded"}

    async def deploy(ctx: main.Context) -> str:
        named = ctx.arguments.get("names")
        return outcomes[str(named[0])] if isinstance(named, list) else "failed"

    async def start(ctx: main.Context) -> str:
        held = {**HELD, "identity": alpha.identity}
        ctx.emit(signins.EVENT, "alpha", "", attempt=ctx.arguments[signins.ATTEMPT], lasts=60, held=held)
        return "succeeded"

    async with _service(tmp_path, short, alpha, {"deploy": deploy, signins.START: start}) as service:
        for request, outcome in (("create-1", "failed"), ("create-2", "succeeded")):
            outcomes["alpha"] = outcome
            reply = await service.ask("deploy", names=["alpha"], then="signin", request_id=request)
            created = reply["result"]
            assert isinstance(created, dict), reply
            for _ in range(int(WAITS / STEP)):
                if await service.jobs.state(str(created["id"])) == outcome:
                    break
                await asyncio.sleep(STEP)
        for _ in range(int(WAITS / STEP)):
            if await service.rows("SELECT state FROM signins") == [("waiting",)]:
                break
            await asyncio.sleep(STEP)
        chained = "SELECT s.machine, s.state, j.request_id FROM signins s JOIN jobs j ON j.id = s.job"
        assert await service.rows(chained) == [("alpha", "waiting", f"{signins.SIGNIN}:{created['id']}:0")]
        (attempt,) = await service.rows("SELECT id FROM signins")
        taken = await service.ask(signins.START, machine="alpha", request_id="start-again")
        assert _code(taken) == {"code": signins.TAKEN, "attempt": attempt[0]}
        refused = await service.ask("deploy", names=["alpha"], then="later", request_id="create-3")
        assert _code(refused)["code"] == "deploy.then:value"
        assert service.faults == []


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
    connection = sqlite3.connect(":memory:")
    connection.executescript(store.SCHEMA_1)
    connection.execute("INSERT INTO jobs (id, kind, state, request_id, arguments, created_at) VALUES ('j', 'k', "
                       "'running', 'r', '{}', 0)")  # fmt: skip
    connection.execute("INSERT INTO signins (id, machine, identity, state, job, held, said, created_at) VALUES ('a', "
                       "'alpha', 'i', ?, 'j', '{}', '', 0)", (state,))  # fmt: skip
    signins._heard("a", "j", signins.Said(said, HELD, "", 60), NOW, connection)
    signins._heard("a", "other", signins.Said("signed_in", HELD, "", 60), NOW, connection)
    assert connection.execute("SELECT state FROM signins").fetchall() == [(becomes,)]


def test_a_sign_in_is_started_by_a_computer_an_agent_or_the_page_and_completed_by_a_computer_or_the_page_alone() -> (
    None
):
    seats = admission.table({})
    for seat, starts, completes in (
        ((Role.BRIDGE, admission.Kind.COMPUTER), True, True),
        ((Role.BRIDGE, admission.Kind.AGENT), True, False),
        ((Role.BRIDGE, admission.Kind.EDITOR), False, False),
        ((Role.SERVICE, None), True, True),
        ((Role.JOB, None), False, False),
        ((Role.ROOT, None), False, False),
    ):
        assert (signins.START in seats[seat], signins.COMPLETE in seats[seat]) == (starts, completes), seat
