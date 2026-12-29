"""The controller's job lifecycle, lib/claude_vm/control/service/jobs.py over starter.py's Units
(docs/architecture/engine/11-control.md §16.11), as a state machine over the real code.

The service's real Jobs, Units and store run in one event loop of the test's own; the job socket and the key holder are
real Unix sockets whose far ends the machine answers, and systemd is a stand-in show and stop over the units it knows.
Each await of a job's start that a cancel can fall into is a gate the machine opens: the launch's first await (handed),
the unit's handshake, the key holder's grant.open and the job's redeem. So the machine places admission, each step of
the start, a cancel, a unit's end, the pending bound, the job socket's stop and a service restart (recover) in any
order a person, an agent or systemd can make, and after every step checks what each of them can observe:

- a job ends once, in one terminal state that never changes, said once to `ended` and once in the audit, and every end
  its events file holds names that state, which a follower reads to its end;
- a cancel is never lost: one accepted while the job was open and its unit had not ended ends the job cancelled, unless
  its start failed for a cause of its own; one accepted before its start answered is on the job's connection before
  the job can take a step, never before its grant; and `sent: false` once its launch began means no stop reached it;
- a lock row is held only by an open job, the whole set its plan names, never two holders against an exclusive one,
  and is deleted only once every unit of its job is gone;
- no more deploys are open than the cap, and a refusal makes no row;
- nothing waits forever: once a job's launch is over and its unit gone (or its start's pending bound passed), it closes.

A card that changes this lifecycle adds a rule, a gate or a clause here, never a rewrite: the run-end push on
`Jobs.ended` (B4) a clause of `the_store_agrees` over `self.told`; capacity as a wrapper in main.py (B5) another bound
beside `MOST`; a sign-in started from the page (B6) another kind in `KINDS` with its own plan and admission path beside
`admit`.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import inspect
import json
import os
import shutil
import socket
import sqlite3
import tempfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from unittest import mock

from hypothesis import HealthCheck, event, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule, run_state_machine_as_test
from test_control_jobs import DEPLOY, LAPTOP, REBUILD, _audit, _put

from claude_vm.control import names
from claude_vm.control.job import github_repos
from claude_vm.control.job import main as job_main
from claude_vm.control.service import api, capacity, jobs, main, starter, store
from claude_vm.runs import job as runs
from claude_vm.status import model

KINDS = ("deploy", "rebuild", names.LIST_GITHUB)
PLANS = {"deploy": DEPLOY, "rebuild": REBUILD, names.LIST_GITHUB: github_repos.PLAN}
NAMES = ("alpha", "beta", "gamma")
OUTCOMES = ("succeeded", "failed", "declined", None)
# the open deploys' cap, small so that the machine reaches it (jobs.DEPLOYS_MOST, X17's twenty)
MOST = 2
# the CPU threads of the host's one node a deploy's validate_only is sized against (main._sizing), as its read made it
LARGEST = 4
NODE = {"node": "pve", "status": "online", "maxcpu": LARGEST, "cpu": 0, "maxmem": 1 << 33, "mem": 0}
ROOM = model.status_clean(model.status_capacity([NODE], [], "", ""))
# the jobs open at once, the refusals past them, the restarts and the job socket's stops in one run: room to go far
OPEN_MOST = 2
REFUSED_MOST = 4
AGAIN_MOST = 2
# the starter's pending bound and wait, and how long the machine waits for anything it is owed
PENDING = 5.0
WAIT = 60.0
BOUND = 5.0
# the jobs' poll, a value nothing else sleeps: each watch's poll waits for the machine (_sleep), so that a job closes
# where the machine lets its watches look, never as the real clock falls; and the rounds a closing job is given
STEP = 0.00493
ROUNDS = 8
_SLEEP = asyncio.sleep
GRANTED = ("test.kind", "lab")
RESULT = {"result": "success", "code": "exited", "status": "0"}
Held = list[tuple[str, str, str]]
Acts = list[tuple[str, str]]
Rows = tuple[dict[str, tuple[str, str, str]], Held, Acts]


def _read(connection: sqlite3.Connection) -> Rows:
    """The jobs by ID (kind, state, arguments), their lock rows and the audit's rows of a job, oldest first."""
    made = connection.execute("SELECT id, kind, state, arguments FROM jobs").fetchall()
    held = connection.execute("SELECT job, resource, mode FROM job_locks").fetchall()
    acts = connection.execute("SELECT job, outcome FROM audit WHERE job IS NOT NULL ORDER BY seq").fetchall()
    return {job: (kind, state, arguments) for job, kind, state, arguments in made}, held, acts


def _states(connection: sqlite3.Connection) -> dict[str, str]:
    return dict(connection.execute("SELECT id, state FROM jobs").fetchall())


@dataclass
class Peer:
    """A job's unit at the far end of its connection to the job socket: what it read there, and where it is."""

    job: str
    connection: socket.socket
    unit: str = ""
    invocation: str = ""
    answered: bool = False
    redeemed: bool = False
    finished: bool = False
    exited: bool = False
    stopped: bool = False
    steps: int = 0
    lines: list[dict[str, object]] = field(default_factory=list[dict[str, object]])
    torn: bytes = b""
    eof: bool = False
    result: Path | None = None
    events: job_main.Events | None = None

    @property
    def live(self) -> bool:
        return self.answered and not self.exited

    @property
    def granted(self) -> bool:
        return any("grant" in line for line in self.lines)

    @property
    def cancelled(self) -> bool:
        return any("cancel" in line for line in self.lines)

    def read(self) -> None:
        while not self.eof and self.connection.fileno() >= 0:
            try:
                chunk = self.connection.recv(65536)
            except BlockingIOError:
                return
            except OSError:
                chunk = b""
            if not chunk:
                self.eof = True
                return
            *whole, self.torn = (self.torn + chunk).split(b"\n")
            self.lines += [json.loads(line) for line in whole]


@dataclass
class Cancel:
    """A job.cancel the service accepted, and where the job stood as it was answered."""

    sent: bool
    begun: bool
    starting: bool
    ended: bool


@dataclass
class Fact:
    """What the machine did to one job, beside what the service holds of it."""

    kind: str
    given: dict[str, object]
    task: asyncio.Task[object] | None = None
    dead: bool = False
    failed: bool = False
    pending: tuple[int, float] | None = None
    asked: bool = False
    cancels: list[Cancel] = field(default_factory=list[Cancel])


@dataclass
class Service:
    """One run of the service: its store, starter, jobs and API."""

    store: store.Store
    units: starter.Units
    jobs: jobs.Jobs
    api: api.Api


class Keyholder:
    """The key holder on its socket: grant.open waits at a gate the machine opens, opening the grant or refusing it;
    grant.close is answered."""

    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop
        self.parked: dict[str, asyncio.Future[bool]] = {}
        self.closed: list[str] = []

    async def connected(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(ConnectionError):
            while line := await reader.readline():
                request = json.loads(line)
                method, params = request["method"], request["params"]
                said: dict[str, object] = {"result": {}}
                if method == "grant.open":
                    gate = self.parked[params["job_id"]] = self.loop.create_future()
                    opened = await gate
                    grant = {"grant": f"grant-{params['job_id']}"}
                    said = {"result": grant} if opened else {"error": {"data": {"code": "grant.refused"}}}
                elif method == "grant.close":
                    self.closed.append(params["grant"])
                writer.write(json.dumps({"jsonrpc": "2.0", "id": request["id"], **said}).encode() + b"\n")
                await writer.drain()
        writer.close()


class Lifecycle(RuleBasedStateMachine):
    """The machine: rules a person, an agent, systemd or the updater can cause; invariants what each observes."""

    def __init__(self) -> None:
        super().__init__()
        self.place = Path(tempfile.mkdtemp(prefix="jl-", dir="/tmp"))
        # The test's own group, as a folder made on Linux has: macOS's /tmp gives its own (wheel), whose setgid bit, the
        # jobs' folder's (starter.JOBS_MODE), chmod clears for an account not of that group.
        os.chown(self.place, -1, os.getegid())
        self.folder = self.place / "jobs"
        self.folder.mkdir()
        self.folder.chmod(starter.JOBS_MODE)
        self.path = self.place / "job.sock"
        self.keys_path = self.place / "keys.sock"
        self.loop = asyncio.new_event_loop()
        self.polls: list[asyncio.Future[None]] = []
        self.waiting: set[asyncio.Task[object]] = set()
        self.clock = [0.0]
        self.listening: socket.socket | None = None
        self._listen()
        self.peers: dict[str, Peer] = {}
        self.units: dict[str, Peer] = {}
        self.handing: dict[str, asyncio.Future[None]] = {}
        self.tasks: dict[asyncio.Task[object], str] = {}
        self.facts: dict[str, Fact] = {}
        self.final: dict[str, str] = {}
        self.told: list[tuple[str, str]] = []
        self.faults: list[tuple[str, str]] = []
        self.count = 0
        self.incarnation = 0
        self.switches = 0
        self.refused = 0
        self.stores: list[store.Store] = []
        self.keys = Keyholder(self.loop)
        self.server = self.loop.run_until_complete(asyncio.start_unix_server(self.keys.connected, str(self.keys_path)))
        self.service = self._service()
        # last, so that an __init__ that raises (outside Hypothesis's teardown) leaves no patch behind in its worker
        self.capped = mock.patch.object(jobs, "DEPLOYS_MOST", MOST)
        self.slept = mock.patch.object(asyncio, "sleep", self._sleep)
        self.capped.start()
        self.slept.start()

    # the service and its surroundings

    def _service(self) -> Service:
        async def opened() -> store.Store:
            made = await store.Store.open(self.place / "store.sqlite")
            await made.write(_put)
            return made

        made_store = self.loop.run_until_complete(opened())
        self.stores.append(made_store)
        units = starter.Units(
            folder=self.folder, path=self.path, keys=self.keys_path, grants=lambda method, given: GRANTED,
            show=self._show, stop=self._stop, wait=WAIT, pending=PENDING, clock=lambda: self.clock[0],
        )  # fmt: skip
        made = jobs.Jobs(
            made_store, units, _audit, self.folder, STEP, fault=self._fault, ended=self._ended, handed=self._handed
        )
        for kind in KINDS:
            made.operation(kind, kind if kind == names.DEPLOY else None, PLANS[kind])
        served = api.Api("3.1.0", (made.follower(), made.canceller(units.cancel)))
        return Service(made_store, units, made, served)

    def _listen(self) -> None:
        listening = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listening.bind(str(self.path))
        listening.listen(16)
        listening.setblocking(False)
        self.listening = listening

    async def _show(self, unit: str) -> tuple[str, str]:
        peer = self.units.get(unit)
        if peer is None or peer.exited:
            return "inactive", ""
        return ("deactivating" if peer.stopped else "active"), peer.invocation

    async def _stop(self, unit: str) -> bool:
        peer = self.units.get(unit)
        if peer is not None and not peer.exited:
            peer.stopped = True
        return True

    async def _sleep(self, delay: float, result: object = None) -> object:
        if delay != STEP:
            return await _SLEEP(delay, result)
        task = asyncio.current_task()
        assert task is not None
        poll = self.loop.create_future()
        self.polls.append(poll)
        self.waiting.add(task)
        try:
            await poll
        finally:
            self.waiting.discard(task)
        return result

    def _round(self) -> None:
        """Each watch looks once: its poll released, then the loop run until every watch waits for its next."""
        polls, self.polls = self.polls, []
        for poll in polls:
            if not poll.done():
                poll.set_result(None)
        watching = self.service.jobs._watching

        def looked() -> bool:
            return all(task.done() or task in self.waiting for task in watching.values())

        self.run(looked, "every watch at its next poll")

    async def _handed(self) -> None:
        task = asyncio.current_task()
        assert task is not None
        gate = self.handing[self.tasks[task]] = self.loop.create_future()
        await gate

    def _ended(self, job: str, state: str) -> None:
        self.told.append((job, state))

    def _fault(self, job: str, error: BaseException) -> None:
        self.faults.append((job, f"{type(error).__name__}: {error}"))

    def _pump(self) -> None:
        while self.listening is not None:
            try:
                connection, _ = self.listening.accept()
            except BlockingIOError:
                break
            connection.settimeout(BOUND)
            said, handed = job_main.received(connection, 1)
            job_main.close_all(handed)
            connection.setblocking(False)
            assert said is not None, "a connection to the job socket that names no job"
            self.peers[str(said["id"])] = Peer(str(said["id"]), connection)
        for peer in self.peers.values():
            peer.read()

    def run(self, done: Callable[[], bool | Awaitable[bool]], what: str) -> None:
        """The loop run, the far ends answered as it runs, until done says so; failed past BOUND seconds."""

        async def until() -> None:
            spins = 0
            while True:
                self._pump()
                said = done()
                if await said if inspect.isawaitable(said) else said:
                    return
                spins += 1
                await asyncio.sleep(0 if spins < 50 else 0.001)

        try:
            self.loop.run_until_complete(asyncio.wait_for(until(), BOUND))
        except TimeoutError:
            raise AssertionError(f"{what}: not within {BOUND:g} s") from None

    def _rows(self) -> Rows:
        return self.loop.run_until_complete(self.service.store.read(_read))

    def _states(self) -> dict[str, str]:
        return {job: state for job, (_, state, _) in self._rows()[0].items()}

    def _launching(self, job: str) -> bool:
        task = self.facts[job].task
        return task is not None and not task.done()

    def _closable(self) -> set[str]:
        """The jobs that must be closed by now: launch over (or never to come), no unit live, pending bound passed."""
        closable = set()
        for job, fact in self.facts.items():
            if (fact.task is None and not fact.dead) or self._launching(job):
                continue
            peer = self.peers.get(job)
            if peer is not None and peer.live:
                continue
            if fact.pending is not None and fact.pending[0] == self.incarnation:
                if self.clock[0] < fact.pending[1] + PENDING:
                    continue
            closable.add(job)
        return closable

    def _settled(self) -> None:
        """The watches let look, a round at a time, until every job that must close by now has (ROUNDS at most)."""
        closable = self._closable()
        for _ in range(ROUNDS):
            self._round()
            states = self._states()
            if all(states[job] in jobs.ENDED for job in closable):
                return
        raise AssertionError(f"a job whose launch is over and whose unit is gone closed ({sorted(closable)})")

    def _launched(self, job: str) -> None:
        """Where the launch of job ended: a start that failed before any unit answered is pending."""
        task, fact = self.facts[job].task, self.facts[job]
        if task is None or not task.done() or task.cancelled():
            return
        error = task.exception()
        peer = self.peers.get(job)
        if isinstance(error, starter.NotStarted) and (peer is None or not peer.answered) and fact.pending is None:
            fact.pending = (self.incarnation, self.clock[0])

    # the steps of a job's start, which the rules and the teardown take

    def _launch(self, job: str) -> None:
        fact = self.facts[job]
        fact.task = self.loop.create_task(self.service.jobs.launch(job, fact.kind, fact.given))
        self.tasks[fact.task] = job
        task = fact.task
        task.add_done_callback(_retrieved)
        self.run(lambda: job in self.handing or task.done(), f"{job}'s launch at its first await")

    def _hand(self, job: str) -> None:
        fact = self.facts[job]
        fact.failed |= self.listening is None
        self.handing.pop(job).set_result(None)
        task = fact.task
        assert task is not None
        self.run(lambda: job in self.peers or task.done(), f"{job}'s start at the job socket")
        if job not in self.peers and not fact.failed and not fact.cancels:
            error = None if task.cancelled() else task.exception()
            raise AssertionError(f"{job}'s start never reached the job socket: {error!r}")
        self._launched(job)

    def _answer(self, job: str, answering: bool) -> None:
        peer, fact = self.peers[job], self.facts[job]
        task = fact.task
        assert task is not None
        if not answering:
            fact.failed = True
            peer.exited = True
            peer.connection.close()
            self.run(task.done, f"{job}'s start, its unit gone unanswered")
            self._launched(job)
            return
        self.count += 1
        peer.unit = names.JOB_UNIT.replace("@", f"@{self.count}-4242-990")
        peer.invocation = f"{self.count:032x}"
        peer.result = self.place / f"{job}.result"
        files = [
            os.open(peer.result, os.O_RDWR | os.O_CREAT, 0o600),
            os.open(self.folder / job / jobs.EVENTS, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o644),
        ]
        try:
            said = job_main.framed({"unit": peer.unit, "invocation": peer.invocation})
            socket.send_fds(peer.connection, [said], files)
            peer.events = job_main.Events(os.dup(files[1]))
        finally:
            job_main.close_all(files)
        peer.answered = True
        self.units[peer.unit] = peer
        self.run(lambda: job in self.keys.parked or task.done(), f"{job}'s grant asked of the key holder")
        self._launched(job)

    def _grant(self, job: str, opened: bool) -> None:
        fact, peer = self.facts[job], self.peers[job]
        fact.failed |= not opened
        self.keys.parked.pop(job).set_result(opened)
        task = fact.task
        assert task is not None
        self.run(lambda: peer.granted or peer.eof or task.done(), f"{job}'s grant on its connection")
        self._launched(job)

    def _redeem(self, job: str, redeemed: bool) -> None:
        fact, peer = self.facts[job], self.peers[job]
        task = fact.task
        assert task is not None
        if peer.stopped:
            peer.exited = True
            peer.connection.close()
        else:
            fact.failed |= not redeemed
            peer.redeemed = redeemed
            peer.connection.sendall(job_main.framed({"redeemed": redeemed}))
        self.run(task.done, f"{job}'s start after its redeem")
        self._launched(job)

    def _finish(self, job: str, outcome: str | None) -> None:
        """The job's own end: cancelled where a cancel or a stop reached its run, failed where it never began, else
        outcome; its record and its end event written, its unit still running until it exits."""
        peer = self.peers[job]
        self._pump()
        if not peer.redeemed:
            self.facts[job].failed = True
            outcome = "failed"
        elif peer.cancelled or peer.stopped:
            outcome = "cancelled"
        if outcome is not None:
            (self.folder / job / runs.RECORD).write_text(json.dumps({"id": job, "outcome": outcome}))
            assert peer.events is not None
            peer.events.add("end", None, f"Its work ended: {outcome}.", outcome=outcome)
        peer.finished = True

    def _exit(self, job: str) -> None:
        peer = self.peers[job]
        assert peer.result is not None
        peer.result.write_text(json.dumps(RESULT))
        if peer.events is not None:
            os.close(peer.events.handle)
            peer.events = None
        peer.exited = True
        peer.connection.close()

    # the rules

    @precondition(lambda self: len(set(self.facts) - set(self.final)) < OPEN_MOST or self.refused < REFUSED_MOST)
    @rule(
        kind=st.sampled_from((*KINDS, names.DEPLOY)),
        name=st.sampled_from(NAMES),
        free=st.booleans(),
        later=st.sampled_from((False, False, True)),
    )
    def admit(self, kind: str, name: str, free: bool, later: bool) -> None:
        """A request admitted, as an approval admits it: its row, lock rows and audit row, or a refusal and no row; its
        launch begun at once, as approvals' is, or later, as a sign-in's is after it puts its code. Where free, its
        VM is one no open job names, so that the cap, not a lock, is what a deploy meets as often."""
        if free:
            found = self._rows()[0]
            held = {each for _, state, arguments in found.values() if state in jobs.OPEN
                    for each in json.loads(arguments).get("names", ())}  # fmt: skip
            name = next((each for each in NAMES if each not in held), name)
        job, request = f"{self.count:016x}", f"r{self.count}"
        self.count += 1
        given: dict[str, object] = {"names": [name]} if kind == names.DEPLOY else {}
        made = self.service.jobs

        def admitting(connection: sqlite3.Connection) -> tuple[api.Refused | None, Rows]:
            refused = made.admitted(job, kind, given, request, LAPTOP, None, connection)
            return refused, _read(connection)

        refused, (found, held, _) = self.loop.run_until_complete(self.service.store.write(admitting))
        if refused is None:
            self.facts[job] = Fact(kind, given)
            if not later:
                self._launch(job)
            return
        self.refused += 1
        event(f"refused {refused.code}")
        assert job not in found, f"a refused request ({refused.code}) left a row of its job"
        opened = [each for each, (_, state, _) in found.items() if state in jobs.OPEN]
        if refused.code == "lock.held":
            wanted = PLANS[kind].locks(given)
            conflicting = {
                holder for holder, resource, mode in held
                if resource in wanted and jobs.Mode.EXCLUSIVE in (jobs.Mode(mode), wanted[resource])
            }  # fmt: skip
            holder = refused.facts.get("holder")
            assert holder in conflicting, f"a request refused lock.held, by {holder}, of {sorted(conflicting)}"
        elif refused.code == api.BUSY:
            assert self.listening is None, "a request refused busy while the job socket listens"
        elif refused.code == api.FULL:
            deploys = [each for each in opened if found[each][0] == names.DEPLOY]
            assert kind == names.DEPLOY and len(deploys) >= MOST, "a request refused full below the cap"
        else:
            raise AssertionError(f"a request refused {refused.code}")

    @precondition(lambda self: [job for job, fact in self.facts.items() if fact.task is None and not fact.dead])
    @rule(data=st.data())
    def launch(self, data: st.DataObject) -> None:
        """The admitted job's launch begun (approvals' or a sign-in's, after its own awaits)."""
        unlaunched = sorted(job for job, fact in self.facts.items() if fact.task is None and not fact.dead)
        self._launch(data.draw(st.sampled_from(unlaunched)))
        self._settled()

    def _redeemable(self) -> list[str]:
        return sorted(
            job for job, peer in self.peers.items()
            if peer.granted and not peer.redeemed and not peer.exited and self._launching(job)
        )  # fmt: skip

    def _next(self, job: str, going: bool) -> Callable[[], None] | None:
        """The next gate of job's start opened, as a start that goes well (going) or one that fails there."""
        peer = self.peers.get(job)
        if job in self.handing:
            return functools.partial(self._hand, job)
        if peer is not None and not peer.answered and not peer.exited:
            return functools.partial(self._answer, job, going)
        if job in self.keys.parked:
            return functools.partial(self._grant, job, going)
        if job in self._redeemable():
            return functools.partial(self._redeem, job, going)
        return None

    def _starting(self) -> list[str]:
        return sorted(job for job in self.facts if self._next(job, True) is not None)

    @precondition(lambda self: self._starting())
    @rule(data=st.data(), far=st.integers(0, 4), cancelled=st.sampled_from((False, False, True)))
    def advance(self, data: st.DataObject, far: int, cancelled: bool) -> None:
        """A job's start taken through its next far gates as a start that goes well: its launch past its own awaits
        to the job socket, the unit's handshake, the key holder's grant, the job's redeem; then, where cancelled, at the
        gate it waits at, so that a cancel lands at each gate as often."""
        job = data.draw(st.sampled_from(self._starting()))
        for _ in range(far):
            opened = self._next(job, True)
            if opened is None:
                break
            opened()
            self._settled()
        if cancelled and job in self._cancellable() and (job in self.handing or self._inside(job)):
            self._cancel(job)

    @precondition(lambda self: [job for job in self._starting() if job not in self.handing])
    @rule(data=st.data())
    def fail(self, data: st.DataObject) -> None:
        """A job's start failed at its next gate: the unit gone unanswered, the grant refused, or not redeemed."""
        job = data.draw(st.sampled_from([job for job in self._starting() if job not in self.handing]))
        failing = self._next(job, False)
        assert failing is not None
        failing()
        self._settled()

    def _inside(self, job: str) -> bool:
        """Whether job's start waits at a gate past the job socket: the handshake, the grant or the redeem."""
        peer = self.peers.get(job)
        answering = peer is not None and not peer.answered and not peer.exited
        return self._launching(job) and (answering or job in self.keys.parked or job in self._redeemable())

    def _cancellable(self) -> list[str]:
        return sorted(job for job, fact in self.facts.items() if job not in self.final and not fact.asked)

    def _outside(self) -> list[str]:
        return [job for job in self._cancellable() if job not in self.handing and not self._inside(job)]

    @precondition(lambda self: self._outside())
    @rule(data=st.data())
    def cancel(self, data: st.DataObject) -> None:
        """job.cancel, a person's first Ctrl-C, once a job, where no gate of its start holds it (advance cancels at
        those): before its launch, once its start is over, once it ended (job.over)."""
        self._cancel(data.draw(st.sampled_from(self._outside())))

    def _cancel(self, job: str) -> None:
        self.facts[job].asked = True
        fact, peer = self.facts[job], self.peers.get(job)
        was = self._states()[job]
        event(f"a cancel {self._where(job)}")
        asked = self.loop.create_task(self.service.api.dispatch(api.Request(jobs.CANCEL, {"id": job}), LAPTOP))
        self.run(asked.done, f"the cancel of {job} answered")
        reply = asked.result()
        if was in jobs.ENDED:
            error = reply.get("error")
            assert isinstance(error, dict) and error["data"]["code"] == jobs.OVER, f"a cancel of an ended job: {reply}"
            return
        result = reply.get("result")
        if isinstance(result, dict):
            assert result["state"] == jobs.CANCELLING
            ended = peer is not None and peer.finished
            fact.cancels.append(Cancel(result["sent"] is True, fact.task is not None, self._launching(job), ended))
        self._settled()

    def _where(self, job: str) -> str:
        peer = self.peers.get(job)
        if job in self.final:
            return "once it ended"
        if self.facts[job].task is None:
            return "before its launch"
        if job in self.handing:
            return "at its launch's first await"
        if job in self.keys.parked:
            return "at its grant"
        if self._launching(job) and peer is not None:
            return "at its redeem" if peer.granted else "in its handshake"
        return "while its unit runs" if peer is not None and peer.live else "after its start"

    def _working(self) -> list[str]:
        self._pump()
        return sorted(
            job for job, peer in self.peers.items()
            if peer.redeemed and not peer.finished and not peer.cancelled and not peer.stopped
        )  # fmt: skip

    @precondition(lambda self: self._working())
    @rule(data=st.data())
    def step(self, data: st.DataObject) -> None:
        """The job takes a step of its work: an event, the job's own; never once a cancel or a stop reached it."""
        peer = self.peers[data.draw(st.sampled_from(self._working()))]
        assert peer.events is not None
        peer.events.add("step", None, "a step")
        peer.steps += 1
        event("step")

    def _finishing(self) -> list[str]:
        return sorted(job for job, peer in self.peers.items() if peer.live and not peer.finished)

    @precondition(lambda self: self._finishing())
    @rule(data=st.data(), outcome=st.sampled_from(OUTCOMES))
    def finish(self, data: st.DataObject, outcome: str | None) -> None:
        """The job ends of itself, its record written (or none: it said nothing), its unit still running; one that
        never redeemed its grant dies with its unit."""
        job = data.draw(st.sampled_from(self._finishing()))
        self._finish(job, outcome)
        if not self.peers[job].redeemed:
            self._exit(job)
            task = self.facts[job].task
            if task is not None and job not in self.keys.parked:
                self.run(task.done, f"{job}'s start, its unit gone before it redeemed")
                self._launched(job)
        self._settled()

    @precondition(lambda self: [job for job, peer in self.peers.items() if peer.finished and not peer.exited])
    @rule(data=st.data())
    def exit(self, data: st.DataObject) -> None:
        """The job's unit ends, systemd's result left for the service."""
        self._exit(data.draw(st.sampled_from(sorted(j for j, p in self.peers.items() if p.finished and not p.exited))))
        self._settled()

    @precondition(lambda self: any(fact.pending is not None for fact in self.facts.values()))
    @rule()
    def tick(self) -> None:
        """Time passes the pending bound of a start whose unit never answered."""
        self.clock[0] += PENDING + 1
        self._settled()

    @rule(cores=st.integers(1, LARGEST + 2), name=st.sampled_from(NAMES))
    def size(self, cores: int, name: str) -> None:
        """A deploy's validate_only asked through the service's wrapper (main._sizing) of a host whose one node, its
        template's, has LARGEST threads: refused deploy.too_large past them, answered with the host's room within,
        unless the ask itself is refused first; neither makes a job's row."""
        made, before = self.service.jobs, set(self._rows()[0])

        async def hosts() -> list[str]:
            return ["pve"]

        async def documents() -> object:
            return {"hosts": {"pve": {"read_job": "0" * 16, "read_at": 0, "report": {"capacity": ROOM}}}}

        async def sizes(host: str) -> dict[str, object]:
            return {"proxmox_node": "pve"}

        deploy = made.operation(names.DEPLOY, names.DEPLOY, PLANS[names.DEPLOY])
        sized = main._sizing(deploy, hosts, lambda identity: None, documents, sizes)
        given = {"names": [name], "cores": str(cores), "memory": "1G", jobs.VALIDATE_ONLY: True}
        try:
            answer = self.loop.run_until_complete(sized.handler(given, LAPTOP))
        except api.Refused as refused:
            event(f"sized refused {refused.code}")
            assert refused.code != capacity.TOO_LARGE or cores > LARGEST, f"{cores} cores refused too large"
        else:
            assert cores <= LARGEST, f"{cores} cores past the largest node answered"
            assert isinstance(answer, dict) and answer[capacity.CAPACITY]["fits"] is True, answer
        assert set(self._rows()[0]) <= before, "a deploy's validate_only made a job's row"

    @precondition(lambda self: self.switches < AGAIN_MOST)
    @rule()
    def switch(self) -> None:
        """The updater's switch: the job socket stopped (its file removed), or listening again."""
        self.switches += self.listening is None
        self._pump()
        if self.listening is None:
            self._listen()
            return
        self.listening.close()
        self.listening = None
        self.path.unlink()

    @precondition(lambda self: self.incarnation < AGAIN_MOST and self.facts)
    @precondition(lambda self: not any(self._launching(job) for job in self.facts))
    @rule()
    def restart(self) -> None:
        """The service started again: its watches, connections and files gone with it, its store read by recover."""
        old = self.service
        event(f"a restart with {sum(state in jobs.OPEN for state in self._states().values())} jobs open")
        self.loop.run_until_complete(old.jobs.aclose())
        for held in old.units.held.values():
            if held.writer is not None:
                held.writer.close()
            job_main.close_all(handle for handle in (held.result, held.events) if handle is not None)
        old.units.held.clear()
        self.loop.run_until_complete(old.store.close())
        self.stores.remove(old.store)
        for fact in self.facts.values():
            fact.dead |= fact.task is None
        self.incarnation += 1
        self.service = self._service()
        self.loop.run_until_complete(self.service.jobs.recover())
        self._settled()

    # what is observed

    @invariant()
    def the_store_agrees(self) -> None:
        found, held, acts = self._rows()
        for job, (_, state, _) in found.items():
            assert self.final.get(job, state) == state, f"{job} ended {self.final[job]}, then became {state}"
            if state in jobs.ENDED:
                self.final[job] = state
        holding: dict[str, dict[str, jobs.Mode]] = {}
        for job, resource, mode in held:
            holding.setdefault(job, {})[resource] = jobs.Mode(mode)
        for job, (kind, state, arguments) in found.items():
            wanted = dict(PLANS[kind].locks(json.loads(arguments))) if state in jobs.OPEN else {}
            assert holding.get(job, {}) == wanted, f"{job}, {state}, holds {holding.get(job)}, its plan {wanted}"
            peer = self.peers.get(job)
            if state in jobs.ENDED:
                assert peer is None or not peer.live, f"{job} closed {state}, its machines freed, its unit running"
            admitted = [outcome for each, outcome in acts if each == job and outcome == "admitted"]
            closes = [outcome for each, outcome in acts if each == job and outcome in jobs.ENDED]
            assert len(admitted) == 1, f"{job} has {len(admitted)} admitted audit rows"
            assert closes == ([state] if state in jobs.ENDED else []), f"{job}, {state}, audited closed {closes}"
        resources: dict[str, list[jobs.Mode]] = {}
        for _, resource, mode in held:
            resources.setdefault(resource, []).append(jobs.Mode(mode))
        for resource, modes in resources.items():
            assert jobs.Mode.EXCLUSIVE not in modes or len(modes) == 1, f"{resource} held {modes}"
        deploys = [job for job, (kind, state, _) in found.items() if kind == names.DEPLOY and state in jobs.OPEN]
        assert len(deploys) <= MOST, f"{len(deploys)} deploys open past the cap of {MOST}"
        told: dict[str, list[str]] = {}
        for job, state in self.told:
            told.setdefault(job, []).append(state)
        for job, states in told.items():
            assert states == [found[job][1]], f"{job} said ended {states}, its row {found[job][1]}"

    def _parked(self, job: str) -> bool:
        """Whether job's start waits at a gate the machine holds: its first await, the handshake, grant or redeem."""
        peer = self.peers.get(job)
        answering = peer is not None and not peer.answered and not peer.exited
        return job in self.handing or answering or job in self.keys.parked or job in self._redeemable()

    @invariant()
    def nothing_runs_past_its_rule(self) -> None:
        """Every task of the loop waits where the machine holds it, so that no rule's work runs on into the next and
        what the machine draws next never depends on how far it got: a start at its gate, a watch at its poll, the key
        holder's connection at its socket."""
        for task in asyncio.all_tasks(self.loop):
            if task.done() or task in self.waiting:
                continue
            job = self.tasks.get(task)
            if job is not None and self._parked(job):
                continue
            name = getattr(task.get_coro(), "__qualname__", repr(task))
            assert name == "Keyholder.connected", f"{name} ({job}) runs on past the rule that began it"

    @invariant()
    def a_cancel_reaches_the_run(self) -> None:
        for job, peer in self.peers.items():
            early = any(cancel.starting or not cancel.begun for cancel in self.facts[job].cancels)
            assert not (early and peer.steps), f"{job} took a step after a cancel accepted before its start answered"
            assert not peer.lines or "grant" in peer.lines[0], f"{job} read {peer.lines[0]} before its grant"

    def teardown(self) -> None:
        try:
            self._drive()
            self._ends()
        finally:
            self._close()

    def _drive(self) -> None:
        """Every gate opened and every unit ended, as a run that goes well from here: then everything closes."""
        for _ in range(8 * len(self.facts) + 8):
            unlaunched = sorted(job for job, fact in self.facts.items() if fact.task is None and not fact.dead)
            exiting = sorted(job for job, peer in self.peers.items() if peer.finished and not peer.exited)
            if unlaunched:
                self._launch(unlaunched[0])
            elif self._starting():
                opened = self._next(self._starting()[0], True)
                assert opened is not None
                opened()
            elif self._finishing():
                self._finish(self._finishing()[0], "succeeded")
            elif exiting:
                self._exit(exiting[0])
            else:
                break
            self._settled()
        self.clock[0] += PENDING + 1
        self._settled()

    def _ends(self) -> None:
        found, _, _ = self._rows()
        assert self.faults == [], f"the service's looks at a job failed: {self.faults}"
        for job in sorted(self.facts)[:1]:
            asked = self.loop.create_task(self.service.api.dispatch(api.Request(jobs.CANCEL, {"id": job}), LAPTOP))
            self.run(asked.done, f"the cancel of {job}, ended, answered")
            error = asked.result().get("error")
            assert isinstance(error, dict) and error["data"]["code"] == jobs.OVER, f"{job} ended, cancelled: {error}"
            assert self._states()[job] == found[job][1], f"{job} ended {found[job][1]}, then a cancel changed it"
        for job, fact in self.facts.items():
            state = found[job][1]
            assert state in jobs.ENDED, f"{job} is still {state} with nothing left to happen"
            assert self.told.count((job, state)) == 1, f"{job} closed {state} but said ended {self.told}"
            accepted = fact.cancels[0] if fact.cancels else None
            if accepted is not None and not accepted.ended and not fact.failed and not fact.dead:
                assert state == jobs.CANCELLED, f"{job}'s cancel accepted while it ran, yet it ended {state}"
            if accepted is not None and not accepted.sent and accepted.begun:
                assert state != jobs.CANCELLED, f"{job}'s cancel answered unsent, yet it ended cancelled by it"
            ends, seqs = self._read(job)
            assert set(ends) <= {state}, f"{job} closed {state}, its events say it ended {ends}"
            followed = self.loop.run_until_complete(asyncio.wait_for(self._followed(job), BOUND))
            assert followed == seqs, f"{job}'s follower read {followed} of {seqs}"

    def _read(self, job: str) -> tuple[list[str], list[int]]:
        path = self.folder / job / jobs.EVENTS
        lines = [json.loads(line) for line in path.read_text().splitlines() if line] if path.exists() else []
        ends = [str(line["data"]["outcome"]) for line in lines if line.get("kind") == "end"]
        return ends, [int(line["seq"]) for line in lines]

    async def _followed(self, job: str) -> list[int]:
        return [notice.seq async for notice in self.service.jobs.follow(job)]

    def _close(self) -> None:
        loop = self.loop
        try:
            pending = [task for task in asyncio.all_tasks(loop) if not task.done()]
            for task in pending:
                task.cancel()
            for gate in [*self.handing.values(), *self.keys.parked.values()]:
                if not gate.done():
                    gate.cancel()
            for peer in self.peers.values():
                peer.connection.close()
                if peer.events is not None:
                    os.close(peer.events.handle)
            loop.run_until_complete(_gathered(pending))
            loop.run_until_complete(self.service.jobs.aclose())
            for held in self.service.units.held.values():
                if held.writer is not None:
                    held.writer.close()
                job_main.close_all(handle for handle in (held.result, held.events) if handle is not None)
            self.server.close()
            loop.run_until_complete(self.server.wait_closed())
            for each in self.stores:
                loop.run_until_complete(each.close())
            loop.run_until_complete(loop.shutdown_asyncgens())
            loop.run_until_complete(loop.shutdown_default_executor())
        finally:
            if self.listening is not None:
                self.listening.close()
            loop.close()
            self.slept.stop()
            self.capped.stop()
            shutil.rmtree(self.place, ignore_errors=True)


def _retrieved(task: asyncio.Task[object]) -> None:
    if not task.cancelled():
        task.exception()


async def _gathered(tasks: list[asyncio.Task[object]]) -> None:
    await asyncio.gather(*tasks, return_exceptions=True)


def test_a_job_ends_once_frees_its_machines_at_its_end_and_never_loses_a_cancel() -> None:
    """Review 2026-12-24's O2 and the update model's F2 (§16.11): a Ctrl-C at any await of a job's start, its
    admission's, its launch's or its unit's, reaches the run or ends the job cancelled, its lock rows freed only once
    its unit is gone, across the job socket's stop and the service's restart."""
    run_state_machine_as_test(
        Lifecycle,
        settings=settings(max_examples=25, stateful_step_count=50, suppress_health_check=[HealthCheck.too_slow]),
    )
