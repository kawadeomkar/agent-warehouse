"""Jobs in the service's store: a job-starting call admitted in one transaction that checks its locks and writes
the job, its lock rows and its audit row; a repeat of a device's request_id answered with that job; a job closed once
its unit is gone, from its exit record, never its row alone; and one follower that relays a job's numbered events from
a sequence number, as notices on a connection and in the service's own process (docs/architecture/engine/11-control.md
§16.11)."""

from __future__ import annotations

import contextlib
import enum
import errno
import functools
import json
import math
import os
import secrets
import sqlite3
import stat
import time
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, Protocol

from claude_vm.control import names, restore
from claude_vm.control.service import api
from claude_vm.runs import job as runs
from claude_vm.schema import patterns

if TYPE_CHECKING:
    import asyncio

    from claude_vm.control.service.store import Store

FOLLOW: Final = "job.follow"
EVENT: Final = "job.event"
END: Final = "job.ended"
UNKNOWN: Final = "job.unknown"
FOLLOWED: Final = "job.followed"
FOLLOWS: Final = "job.follows_most"
OWN_ONLY: Final[Mapping[str, tuple[str, tuple[str, ...]]]] = {
    "signin": ("held", ("full_page", "port")),
    "tailscale": ("", ("page",)),
}
OWN_KINDS: Final = frozenset({names.START_SIGNIN, names.START_TAILSCALE})
WITHHELD: Final = "<a page shown to the computer that asked for it alone>"
CANCEL: Final = "job.cancel"
OVER: Final = "job.over"
CANCELLING: Final = "cancelling"
CANCELLED: Final = "cancelled"
REQUEST_ID: Final = "request_id"
VALIDATE_ONLY: Final = "validate_only"
THEN: Final = "then"
EVENTS: Final = "events.jsonl"
INPUTS: Final = "inputs.json"
HANDED_IN: Final = "handed.sqlite"
AGENT: Final = "agent"
# §16.11
MACHINES: Final = "machines"
HOLD: Final = restore.HELD
RETIRED: Final = "retire.retired"  # §16.11
RELEASED: Final = "retire.released"  # §16.11
REKEY: Final = "retire.rekey"  # §16.11
KEYED: Final = names.RETIRE_KEYED
ASKER: Final = "device"
DEPLOYS_MOST: Final = 20  # §16.11
FOLDER_MODE: Final = 0o770
INPUTS_MODE: Final = 0o640
STEP: Final = 0.25
FOLLOWS_MOST: Final = 16
RECORD_MOST: Final = 1 << 20
READ_MOST: Final = 1 << 20
LINE_MOST: Final = 1 << 20
LOST: Final = "lost"
OPEN: Final = ("admitted", "running", "cancelling")
ENDED: Final = (*runs.OUTCOMES, LOST)
STATES: Final = (*OPEN, *ENDED)
_IN_OPEN: Final = f"state IN ({', '.join('?' * len(OPEN))})"
_REPEAT: Final = "SELECT id, kind, arguments, state FROM jobs WHERE coalesce(device, 0) = ? AND request_id = ?"
CAP: Final = "agents.cap"
UNNAMED: Final = "agents.unnamed"
CREATES: Final = frozenset({"deploy"})
DESTROYS: Final = "destroy"
SUCCEEDED: Final = "succeeded"
_MADE: Final = (
    "SELECT jobs.rowid, jobs.creates, jobs.state, jobs.freed FROM jobs JOIN devices ON devices.id = jobs.device "
    "WHERE devices.kind = ? AND jobs.creates IS NOT NULL ORDER BY jobs.rowid"
)
CLONING: Final = "cloning"
SENT: Final = "sent"
FREE: Final = "agents.free"
UNCOUNTED: Final = "agents.uncounted"
RUNNING: Final = "agents.running"
FREED: Final = "freed"
DEFAULTED: Final = frozenset({None, "", "provision"})
AGENT: Final = "agent"


class Mode(enum.StrEnum):
    """How a job holds a resource: shared with other shared holders, or exclusive of every other."""

    SHARED = "shared"
    EXCLUSIVE = "exclusive"


Locks = Mapping[str, Mode]


def machine(identity: str) -> str:
    """The resource a sign-in's jobs lock, by the machine's identity: a job of another kind that must not run beside
    a sign-in locks it too."""
    return f"machine:{identity}"


@dataclass(frozen=True)
class Plan:
    """What a job-starting operation's arguments ask for: its lock set, named whole, each resource with its mode, and
    the stages its job runs; handed, where given, puts what the job is handed (HANDED_IN) in its folder before it
    starts, which the job's settling removes; inputs, what its inputs hold beside, read for its arguments as it
    starts; reached, the machines of those inputs its grant is opened with (Allowed.handed); asker, the asker's
    device in its arguments (ASKER)."""

    locks: Callable[[Mapping[str, object]], Locks]
    stages: Callable[[Mapping[str, object]], Sequence[str]]
    handed: Callable[[Path], Awaitable[None]] | None = None
    inputs: Callable[[Mapping[str, object]], Awaitable[Mapping[str, object]]] | None = None
    reached: Callable[[Mapping[str, object]], tuple[str, ...]] | None = None
    asker: bool = False


@dataclass(frozen=True)
class Act:
    """An act on a job as its audit row records it: the asking device's row and the caller's role (None for the
    service's own), the method, the job (None where none was made), and the outcome: admitted, a refusal's code, or
    the state the job ended in; the approval it was asked or admitted by, what it acted on and a detail in the
    service's own words, where it has them."""

    device: int | None
    role: str | None
    method: str
    job: str | None
    outcome: str
    approval: str | None = None
    subject: str | None = None
    detail: str | None = None


@dataclass(frozen=True)
class Cap:
    """The cap on the VMs agents' devices make: most, agents_vm_cap at the ask (0 for none), and held, the names of the
    machines the fleet holds then, None where it is unread and every name a request gives is one it makes."""

    most: Callable[[], Awaitable[int]]
    held: Callable[[], Awaitable[frozenset[str] | None]]


@dataclass(frozen=True)
class Capped:
    """A creating request's cap as read at its ask: most, the fleet's machines held, the names it gives, the methods
    whose job, once succeeded, has deleted the VMs it names, and those whose job, once succeeded, has made them."""

    most: int
    held: frozenset[str] | None
    names: tuple[str, ...]
    destroys: frozenset[str] = frozenset()
    makes: frozenset[str] = frozenset()


Audit = Callable[[sqlite3.Connection, Act], None]
Gate = Callable[
    [str, str | None, Mapping[str, object], str, api.Caller, "Jobs"], Awaitable[Mapping[str, object] | None]
]
Follows = Callable[[str, Mapping[str, object], api.Caller], None]


class Starter(Protocol):
    """Starts a job admitted, its inputs in its folder and its method and arguments the row's, and says whether its unit
    still lives."""

    async def start(
        self, job: str, folder: Path, method: str, arguments: Mapping[str, object], hosts: tuple[str, ...] = ()
    ) -> None: ...

    def busy(self) -> bool:
        """True while no job can start: the updater's switch has the job socket stopped."""
        ...

    async def alive(self, job: str) -> bool:
        """True until the job's unit is inactive, the program its stop runs included: its exit record is whole once
        this is false."""
        ...

    async def cancel(self, job: str, by: str) -> bool:
        """A stop asked of the job by by; whether it was sent."""
        ...


@dataclass(frozen=True)
class Notice:
    """One event of a job's event file: its sequence number and the event."""

    seq: int
    event: Mapping[str, object]


@dataclass(frozen=True)
class _Taken:
    job: str
    state: str
    made: bool


@dataclass(frozen=True)
class _Refusal:
    code: str
    facts: Mapping[str, str]


def _now() -> int:
    return int(time.time())


class Jobs:
    """The jobs of store, each with its folder under folder, started by starter; audit writes an act's row in its own
    transaction; step is how long a watch and a follower wait to look again; fault is given each exception they go on
    past, with its job; gate, where given, answers, refuses or starts a request before its admission, or returns None
    to admit it; ended, where given, is told each job closed and its state; handed, where given, gives what each job's
    inputs hold beside its own (control/layer.py), None where it cannot be read."""

    def __init__(
        self,
        store: Store,
        starter: Starter,
        audit: Audit,
        folder: Path | str = names.JOBS_STATE,
        step: float = STEP,
        clock: Callable[[], int] = _now,
        fault: Callable[[str, BaseException], None] | None = None,
        gate: Gate | None = None,
        cap: Cap | None = None,
        ended: Callable[[str, str], None] | None = None,
        handed: Callable[[], Awaitable[Mapping[str, object] | None]] | None = None,
    ) -> None:
        self.store = store
        self.starter = starter
        self.audit = audit
        self.folder = Path(folder)
        self.step = step
        self.clock = clock
        self.fault = fault
        self.gate = gate
        self.cap = cap
        self.ended = ended
        self.handed = handed
        self.plans: dict[str, Plan] = {}
        self.verbs: dict[str, str | None] = {}
        self.follows: dict[str, Follows] = {}
        self._watching: dict[str, asyncio.Task[None]] = {}
        self._launching: dict[str, str | None] = {}

    def operation(
        self, method: str, verb: str | None, plan: Plan, taken: Mapping[str, api.Own] | None = None
    ) -> api.Operation:
        """A job-starting operation: its verb's arguments, those it takes of its own (taken), a request_id and
        validate_only."""
        own = {**(taken or {}), REQUEST_ID: api.Own("value", api._ID.fullmatch), VALIDATE_ONLY: api.Own("flag")}
        self.plans[method] = plan
        self.verbs[method] = verb
        return api.Operation(method, verb, functools.partial(self._asked, method, verb, plan), own=own)

    def follower(self) -> api.Operation:
        """job.follow: a job's events past after sent as notices on the caller's connection, then its end."""
        own = {"id": api.Own("value", functools.partial(patterns.full, "job_id"), True), "after": api.Own("counted")}
        refusals = {
            UNKNOWN: api.Error(api.LIVE, "no job of that ID"),
            FOLLOWED: api.Error(api.LIVE, "a job this connection follows already"),
            FOLLOWS: api.Error(api.LIVE, "as many jobs as a connection may follow at once"),
        }
        return api.Operation(FOLLOW, None, self._follow, refusals, own)

    def canceller(self, cancel: Callable[[str, str], Awaitable[bool]]) -> api.Operation:
        """job.cancel: a job the caller may follow, still open, set cancelling with its audit row, then asked to stop
        by cancel (the starter's, given the job and who asked); job.unknown is the follower's code, registered beside
        it."""
        own = {"id": api.Own("value", functools.partial(patterns.full, "job_id"), True)}
        refusals = {OVER: api.Error(api.LIVE, "a job that has ended")}
        return api.Operation(CANCEL, None, functools.partial(self._cancel, cancel), refusals, own)

    async def state(self, job: str) -> str | None:
        """The job's state as its row holds it; None where there is no such job."""
        row = await self.store.read(functools.partial(_state, job))
        return None if row is None else row[0]

    async def kind(self, job: str) -> str | None:
        """The job's kind as its row holds it; None where there is no such job."""
        row = await self.store.read(functools.partial(_kind, job))
        return None if row is None else row[0]

    async def closed(self, kind: str) -> list[str]:
        """The jobs of kind closed, by ID, oldest first."""
        return await self.store.read(functools.partial(_closed, kind))

    async def whole(self, job: str, caller: api.Caller) -> bool:
        """Whether caller reads job's events whole (_whole)."""
        return await self.store.read(functools.partial(_whole, job, caller))

    async def followable(self, job: str, caller: api.Caller) -> str | None:
        """None where caller may follow job, as job.follow admits it; else the code that refuses it, job.unknown for a
        job there is not or an ID not of a job's form."""
        if not patterns.full("job_id", job):
            return UNKNOWN
        return await self.store.read(functools.partial(_followable, job, caller))

    async def recover(self) -> dict[str, str]:
        """Each job the service's last run left open settled, each on its own, and watched while its unit lives or its
        settling failed (given to fault): the state of each, by its ID."""
        states: dict[str, str] = {}
        for job, state in await self.store.read(_open):
            ended = None
            try:
                ended = await self.settle(job)
                if ended is None:
                    await self.store.write(functools.partial(_running, job))
                    state = "running" if state == "admitted" else state
            except Exception as error:
                self._said(job, error)
            if ended is None:
                self._watch(job)
            states[job] = ended or state
        return states

    async def settle(self, job: str) -> str | None:
        """None while the job's unit lives; once it is gone, the job closed, its lock rows with it, in the state its
        exit record says, lost where it has none, and a sealed save it left with no record removed: that state."""
        import asyncio

        if await self.starter.alive(job):
            return None
        record = await asyncio.to_thread(_record, self.folder / job)
        ended = _outcome(record) or LOST
        await self._closing(job, ended, cloned(record))
        return ended

    async def _closing(self, job: str, ended: str, made: frozenset[str] | None) -> None:
        import asyncio

        from claude_vm.control.service import saves

        await asyncio.to_thread(saves.unrecorded, self.folder / job)
        await asyncio.to_thread(_unhanded, self.folder / job)
        closed = await self.store.write(functools.partial(_close, self.audit, job, ended, self.clock(), made=made))
        if closed and self.ended is not None:
            try:
                self.ended(job, ended)
            except Exception as error:
                self._said(job, error)

    async def _unstarted(self, job: str) -> dict[str, object]:
        # test: tests/unit/test_control_jobs.py::test_a_cancel_before_the_start_begins_closes_the_job_unstarted
        await self._closing(job, CANCELLED, frozenset())
        return {"id": job, "state": CANCELLED}

    async def counted(self) -> Mapping[str, object]:
        """The agents' cap as it stands: most, agents_vm_cap (0 for none, and where no cap is given); counted, each name
        it counts; and ended, those only ended creates count, which a person may free (agents.free)."""
        most = 0 if self.cap is None else await self.cap.most()
        counting = await self.store.read(functools.partial(_counting, self._capped()))
        ended = sorted(name for name, open_ in counting.items() if not open_)
        return {"most": most, "counted": sorted(counting), "ended": ended}

    def freeing(self, given: Mapping[str, object], connection: sqlite3.Connection) -> str | None:
        """agents.free's check, in its approval's transaction: given's name freed on each ended create of an agent's
        that counts it, None; agents.running where an open one counts it, agents.uncounted where none does."""
        return _freeing(self._capped(), str(given["name"]), connection)

    def lasting(self) -> frozenset[str]:
        """The kinds whose ended rows the cap reads for as long as the store holds them, a verb's that makes or deletes
        VMs: a sweep keeps them (card L24c)."""
        return frozenset(each for each, verb in self.verbs.items() if verb in CREATES or verb == DESTROYS)

    def _capped(self) -> Capped:
        destroys = frozenset(each for each, verb in self.verbs.items() if verb == DESTROYS)
        return Capped(0, None, (), destroys)

    async def follow(self, job: str, after: int = 0, whole: bool = True) -> AsyncGenerator[Notice]:
        """Each event of the job numbered past after, in order and once, as its job appends it, until the job has ended
        and every event written before its end is said, withheld unless whole; a line is said once its newline is
        written, and passed over where more than LINE_MOST bytes of it were read before its newline. ValueError for an
        ID not of a job's form."""
        import asyncio

        if not patterns.full("job_id", job):
            raise ValueError("no job's ID")
        folder = self.folder / job
        read, torn, over, last = 0, b"", False, after
        while True:
            ended = await self.state(job) not in OPEN
            chunk = await asyncio.to_thread(_tail, folder, read, READ_MOST)
            read += len(chunk)
            *lines, torn = (torn + chunk).split(b"\n")
            if over and lines:
                over, lines = False, lines[1:]
            if over or len(torn) > LINE_MOST:
                over, torn = True, b""
            for line in lines:
                notice = _notice(line)
                if notice is not None and notice.seq > last:
                    last = notice.seq
                    yield notice if whole else withheld(notice)
            if len(chunk) < READ_MOST:
                if ended:
                    return
                await asyncio.sleep(self.step)

    async def aclose(self) -> None:
        """Every watch of an open job ended; the jobs stay as they are, for the next start's recover."""
        import asyncio

        watching = list(self._watching.values())
        for task in watching:
            task.cancel()
        await asyncio.gather(*watching, return_exceptions=True)

    async def capping(self, method: str, given: Mapping[str, object]) -> Capped | None:
        """The cap a request of method with given is held to at its admission, read now: None where its verb makes no
        VM, it is a dry run, it names none or no cap is given."""
        named = given.get("names")
        names = tuple(str(name) for name in named) if isinstance(named, list) else ()
        if self.cap is None or self.verbs.get(method) not in CREATES or given.get("check") is True or not names:
            return None
        held = await self.cap.held()
        destroys = frozenset(each for each, verb in self.verbs.items() if verb == DESTROYS)
        makes = frozenset(each for each, verb in self.verbs.items() if verb in CREATES)
        return Capped(await self.cap.most(), held, names, destroys, makes)

    def admitted(
        self,
        job: str,
        method: str,
        given: Mapping[str, object],
        request: str,
        caller: api.Caller,
        approval: str | None,
        connection: sqlite3.Connection,
        capped: Capped | None = None,
    ) -> api.Refused | None:
        """job admitted as method of given, the request of caller, by approval, in the transaction connection is in,
        held to capped where its device is an agent's: None where its row, its lock rows and its audit row are written,
        else the refusal, its audit row written: api.BUSY, before any row of the job, while the starter is busy;
        api.FULL for a deploy while DEPLOYS_MOST deploy jobs are open."""
        locks = dict(self.plans[method].locks(given))
        said = json.dumps(given, sort_keys=True, separators=(",", ":"))
        now = self.clock()
        admit = (self.audit, job, method, said, request, locks, caller, now, connection, approval, capped, self._busy)
        taken = _admit(*admit)
        if isinstance(taken, _Refusal):
            return api.Audited(taken.code, **taken.facts)
        return None if taken.made else api.Refused("request.reused")

    async def launch(
        self,
        job: str,
        method: str,
        given: Mapping[str, object],
        approved: Mapping[str, object] | None = None,
        agent: bool = False,
    ) -> dict[str, object]:
        """The job admitted started through the starter, its compact inputs in its folder (with approved, the approval's
        ID and the machines approved, by name, identity and VMID, where one admitted it; AGENT where an agent asked;
        what handed gives, its layer kept as its kind's last where it starts, and what its plan's inputs gives), and
        watched: its ID and state. One cancelled before its start begins, its row read last or its cancel kept here
        from launch's first line, is never started, but closed cancelled."""
        import asyncio

        self._launching[job] = None
        try:
            folder = self.folder / job
            plan = self.plans.get(method)
            handed = None if self.handed is None else await self.handed()
            asked = {"method": method, "arguments": given, **(approved or {}), **({AGENT: True} if agent else {})}
            asked |= {} if plan is None or plan.inputs is None else dict(await plan.inputs(given))
            asked |= {} if handed is None else dict(handed)
            inputs = json.dumps(asked, sort_keys=True, separators=(",", ":"))
            await asyncio.to_thread(_made, folder, f"{inputs}\n".encode())
            handing = None if plan is None else plan.handed
            if handing is not None:
                await handing(folder)
            hosts = () if plan is None or plan.reached is None else plan.reached(asked)
            cancelled = await self.state(job) == CANCELLING
            if self._launching.pop(job, None) is not None or cancelled:
                return await self._unstarted(job)
            await self.starter.start(job, folder, method, given, hosts=hosts)
        except BaseException:
            self._watch(job)
            raise
        finally:
            self._launching.pop(job, None)
        await self.store.write(functools.partial(_started, job, method, handed, self.clock()))
        self._watch(job)
        return {"id": job, "state": "running"}

    async def _asked(
        self, method: str, verb: str | None, plan: Plan, arguments: Mapping[str, object], caller: api.Caller
    ) -> object:
        given = {name: value for name, value in arguments.items() if name not in (REQUEST_ID, VALIDATE_ONLY)}
        given |= {ASKER: caller.device or ""} if plan.asker else {}
        own = owned(given)
        locks = dict(plan.locks(own))
        if arguments.get(VALIDATE_ONLY) is True:
            return await self._validated(caller, locks, list(plan.stages(own)))
        request = arguments.get(REQUEST_ID)
        if not isinstance(request, str):
            raise api.Refused(f"{method}.{REQUEST_ID}:type")
        if caller.agent and verb in CREATES and own.get("check") is not True and own.get("only") in DEFAULTED:
            if not own.get("names"):
                raise api.Refused(UNNAMED)
        capped = await self.capping(method, own) if caller.agent else None
        if capped is not None and self.gate is not None:
            over = await self.store.write(functools.partial(_over, self.audit, method, request, caller, capped))
            if over is not None:
                raise api.Audited(over.code, **over.facts)
        if self.gate is not None:
            answered = await self.gate(method, verb, given, request, caller, self)
            if answered is not None:
                return self.followed(answered, given, caller)
        job = secrets.token_hex(runs.ID_HEX // 2)
        said = json.dumps(own, sort_keys=True, separators=(",", ":"))
        admit = functools.partial(_admit, self.audit, job, method, said, request, locks, caller, self.clock())
        admit = functools.partial(admit, capped=capped, busy=self._busy)
        taken = await self.store.write(admit)
        if isinstance(taken, _Refusal):
            raise api.Audited(taken.code, **taken.facts)
        if not taken.made:
            return self.followed({"id": taken.job, "state": taken.state}, given, caller)
        return self.followed(await self.launch(job, method, own, agent=caller.agent), given, caller)

    def followed(
        self, answer: Mapping[str, object], given: Mapping[str, object], caller: api.Caller
    ) -> Mapping[str, object]:
        """answer, a job's, once what given's `then` names (follows) is set to follow that job, as caller's."""
        follows, job = self.follows.get(str(given.get(THEN))), answer.get("id")
        if follows is not None and isinstance(job, str):
            follows(job, given, caller)
        return answer

    async def _validated(self, caller: api.Caller, locks: Locks, stages: list[str]) -> object:
        checked = await self.store.read(functools.partial(_checked, caller, locks))
        if isinstance(checked, _Refusal):
            raise api.Refused(checked.code)
        said = [{"resource": resource, "mode": str(mode)} for resource, mode in sorted(locks.items())]
        return {"locks": said, "refusals": checked, "stages": stages}

    async def _follow(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        job, after, notices = arguments["id"], arguments.get("after", 0), caller.notices
        if notices is None:
            raise api.Refused("method.not_admitted")
        if not isinstance(job, str) or not isinstance(after, int):
            raise api.Refused(UNKNOWN)
        refused = await self.store.read(functools.partial(_followable, job, caller))
        if refused is None and job in notices.running():
            refused = FOLLOWED
        if refused is None and len(notices.running()) >= FOLLOWS_MOST:
            refused = FOLLOWS
        if refused is not None:
            raise api.Refused(refused)
        whole = await self.store.read(functools.partial(_whole, job, caller))
        notices.run(job, self._relay(job, after, notices, whole))
        return {"id": job, "after": after}

    async def _cancel(
        self, cancel: Callable[[str, str], Awaitable[bool]], arguments: Mapping[str, object], caller: api.Caller
    ) -> object:
        job = arguments["id"]
        if not isinstance(job, str):
            raise api.Refused(UNKNOWN)
        refused = await self.store.write(functools.partial(_cancelling, self.audit, job, caller))
        if refused is not None:
            raise api.Refused(refused)
        by = caller.device or str(caller.role or names.Role.SERVICE)
        if job in self._launching:
            self._launching[job] = self._launching[job] or by
            return {"id": job, "state": CANCELLING, "sent": True}
        return {"id": job, "state": CANCELLING, "sent": await cancel(job, by)}

    async def _relay(self, job: str, after: int, notices: api.Notices, whole: bool = False) -> None:
        try:
            async with contextlib.aclosing(self.follow(job, after, whole)) as following:
                await _sent(job, following, notices)
        except Exception as error:
            self._said(job, error)
        state = None
        try:
            state = await self.state(job)
        except Exception as error:
            self._said(job, error)
        await notices.send(END, {"id": job, "state": state})

    def _watch(self, job: str) -> None:
        import asyncio

        if job not in self._watching:
            task = asyncio.create_task(self._watched(job))
            self._watching[job] = task
            task.add_done_callback(lambda _: self._watching.pop(job, None))

    async def _watched(self, job: str) -> None:
        import asyncio

        while True:
            try:
                if await self.settle(job) is not None:
                    return
            except Exception as error:
                self._said(job, error)
            await asyncio.sleep(self.step)

    def _busy(self) -> bool:
        return self.starter.busy()

    def _said(self, job: str, error: BaseException) -> None:
        if self.fault is not None:
            with contextlib.suppress(Exception):
                self.fault(job, error)


async def _sent(job: str, following: AsyncIterator[Notice], notices: api.Notices) -> None:
    async for notice in following:
        if not await notices.send(EVENT, {"id": job, "seq": notice.seq, "event": dict(notice.event)}):
            return


def _made(folder: Path, inputs: bytes) -> None:
    os.mkdir(folder, FOLDER_MODE)
    handle = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        os.fchmod(handle, FOLDER_MODE | stat.S_ISVTX)
        _new(handle, INPUTS, inputs, INPUTS_MODE, os.fstat(handle).st_gid)
    finally:
        os.close(handle)


def handed(folder: Path, source: Path) -> None:
    """source's bytes copied as folder's HANDED_IN, new, INPUTS_MODE and of the folder's group, as a job's inputs are
    written, READ_MOST bytes at a time."""
    handle = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        with open(source, "rb") as stream:
            parts = iter(functools.partial(stream.read, READ_MOST), b"")
            _new(handle, HANDED_IN, parts, INPUTS_MODE, os.fstat(handle).st_gid)
    finally:
        os.close(handle)


def _unhanded(folder: Path) -> None:
    with contextlib.suppress(FileNotFoundError, NotADirectoryError):
        os.unlink(folder / HANDED_IN)


def _new(folder: int, name: str, said: bytes | Iterable[bytes], mode: int, group: int) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
    handle = os.open(name, flags, mode, dir_fd=folder)
    try:
        os.fchown(handle, -1, group)
        os.fchmod(handle, mode)
        _wrote(handle, (said,) if isinstance(said, bytes) else said)
    finally:
        os.close(handle)


def _wrote(handle: int, parts: Iterable[bytes]) -> None:
    """Each of parts written whole to handle, in order: a loop of its own, so that a raise at its back edge comes out
    at the call, which _new's finally covers (tests/unit/test_aw_back_edges.py)."""
    for part in parts:
        left = memoryview(part)
        while left:
            left = left[os.write(handle, left) :]


def _opened(path: Path | str, flags: int, folder: int | None = None) -> int | None:
    try:
        return os.open(path, flags | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=folder)
    except OSError as error:
        if error.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP):
            return None
        raise


def _read(folder: Path, name: str, start: int, most: int) -> bytes:
    where = _opened(folder, os.O_RDONLY | os.O_DIRECTORY)
    if where is None:
        return b""
    try:
        handle = _opened(name, os.O_RDONLY | os.O_NONBLOCK, where)
        if handle is None:
            return b""
        try:
            return os.pread(handle, most, start) if stat.S_ISREG(os.fstat(handle).st_mode) else b""
        finally:
            os.close(handle)
    finally:
        os.close(where)


def _record(folder: Path) -> Mapping[str, object] | None:
    try:
        said = _read(folder, runs.RECORD, 0, RECORD_MOST + 1)
    except OSError:
        return None
    try:
        record = json.loads(said, parse_constant=_constant, parse_float=_finite) if len(said) <= RECORD_MOST else None
    except (ValueError, RecursionError):
        return None
    return record if isinstance(record, dict) else None


def _outcome(record: Mapping[str, object] | None) -> str | None:
    outcome = None if record is None else record.get("outcome")
    return outcome if isinstance(outcome, str) and outcome in runs.OUTCOMES else None


def cloned(record: Mapping[str, object] | None) -> frozenset[str] | None:
    """The names a job's exit record says a clone was sent for or a machine is held by: each of a clone no run saw end
    (cloning), each of a clone sent whatever its end (sent) and each it names a machine by (names); None where the job
    wrote no word of its clones."""
    unseen, sent, held = (None, None, None) if record is None else (record.get(k) for k in (CLONING, SENT, "names"))
    if not isinstance(unseen, dict) or not isinstance(sent, list) or not isinstance(held, dict):
        return None
    return frozenset({*map(str, unseen), *map(str, sent), *map(str, held.values())})


def _tail(folder: Path, start: int, most: int) -> bytes:
    return _read(folder, EVENTS, start, most)


def _constant(name: str) -> object:
    raise ValueError(name)


def _finite(said: str) -> float:
    number = float(said)
    if not math.isfinite(number):
        raise ValueError(said)
    return number


def _notice(line: bytes) -> Notice | None:
    try:
        event = json.loads(line, parse_constant=_constant, parse_float=_finite)
    except (ValueError, RecursionError):
        return None
    if not isinstance(event, dict):
        return None
    seq = event.pop("seq", None)
    if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
        return None
    return Notice(seq, event)


def _kind(job: str, connection: sqlite3.Connection) -> tuple[str] | None:
    return connection.execute("SELECT kind FROM jobs WHERE id = ?", (job,)).fetchone()


def _closed(kind: str, connection: sqlite3.Connection) -> list[str]:
    query = f"SELECT id FROM jobs WHERE kind = ? AND NOT {_IN_OPEN} ORDER BY id"
    return [row[0] for row in connection.execute(query, (kind, *OPEN))]


def _state(job: str, connection: sqlite3.Connection) -> tuple[str] | None:
    return connection.execute("SELECT state FROM jobs WHERE id = ?", (job,)).fetchone()


def _deploying(connection: sqlite3.Connection) -> int:
    query = f"SELECT count(*) FROM jobs WHERE kind = ? AND {_IN_OPEN}"
    return int(connection.execute(query, (names.DEPLOY, *OPEN)).fetchone()[0])


def _open(connection: sqlite3.Connection) -> list[tuple[str, str]]:
    return connection.execute(f"SELECT id, state FROM jobs WHERE {_IN_OPEN} ORDER BY id", OPEN).fetchall()


def _running(job: str, connection: sqlite3.Connection) -> None:
    connection.execute("UPDATE jobs SET state = 'running' WHERE id = ? AND state = 'admitted'", (job,))


def _started(job: str, kind: str, handed: Mapping[str, object] | None, at: int, connection: sqlite3.Connection) -> None:
    """job running, and the layer handed gave it, where it gave one, kept as kind's last at at: one transaction."""
    from claude_vm.control import layer
    from claude_vm.control.service import settings

    _running(job, connection)
    given = None if handed is None else handed.get(layer.INPUT)
    fleet = given.get(layer.FLEET) if isinstance(given, Mapping) else None
    if isinstance(fleet, Mapping):
        settings.handed(kind, fleet, at, connection)


def owned(given: Mapping[str, object]) -> dict[str, object]:
    """given less its `then`: what follows a job is never the job's own argument."""
    return {name: value for name, value in given.items() if name != THEN}


def _asker(caller: api.Caller, connection: sqlite3.Connection) -> tuple[int | None, bool]:
    if caller.device is None:
        return None, True
    row = connection.execute("SELECT id, revoked_at FROM devices WHERE name = ?", (caller.device,)).fetchone()
    return (None, False) if row is None else (row[0], row[1] is None)


def withheld(notice: Notice) -> Notice:
    """notice as anyone reads it but the computer whose own start its job is (_whole): the fields OWN_ONLY names of its
    event's kind struck (in its data, or within one of its fields), and WITHHELD for each in its text: a sign-in's full
    page and its callback's port (card L21k, review 674's H1), Tailscale's sign-in page (card L21m)."""
    data, said = notice.event.get("data"), notice.event.get("text")
    within, struck = OWN_ONLY.get(str(notice.event.get("kind")), ("", ()))
    inner = (data.get(within) if within else data) if isinstance(data, Mapping) else None
    if not struck or not isinstance(data, Mapping) or not isinstance(inner, Mapping):
        return notice
    kept = {name: value for name, value in inner.items() if name not in struck}
    for value in (inner.get(name) for name in struck):
        said = said.replace(value, WITHHELD) if isinstance(said, str) and isinstance(value, str) and value else said
    return Notice(notice.seq, {**notice.event, "text": said, "data": {**data, within: kept} if within else kept})


def _whole(job: str, caller: api.Caller, connection: sqlite3.Connection) -> bool:
    """Whether caller reads job's events whole, as the computer with a key, not revoked, whose own job it is: its
    bridge for OWN_KINDS, or its page for a Tailscale start its page made, as the job's admitted row says by the
    service's account (D1), a row folded away failing closed; never an agent, a phone, another device, or the page
    for a terminal's start."""
    if caller.role not in (names.Role.BRIDGE, names.Role.SERVICE) or caller.agent or caller.device is None:
        return False
    row = connection.execute(
        "SELECT jobs.kind, EXISTS (SELECT 1 FROM audit WHERE audit.job = jobs.id AND audit.device = jobs.device"
        " AND audit.outcome = 'admitted' AND audit.account = ?) FROM jobs JOIN devices ON devices.id = jobs.device"
        " WHERE jobs.id = ? AND devices.name = ? AND devices.kind = 'computer' AND devices.public_key IS NOT NULL"
        " AND devices.revoked_at IS NULL",
        (names.ROLE_ACCOUNTS[names.Role.SERVICE], job, caller.device),
    ).fetchone()
    if row is None:
        return False
    if caller.role is names.Role.BRIDGE:
        return row[0] in OWN_KINDS
    return row[0] == names.START_TAILSCALE and bool(row[1])


def _followable(job: str, caller: api.Caller, connection: sqlite3.Connection) -> str | None:
    row = connection.execute("SELECT device FROM jobs WHERE id = ?", (job,)).fetchone()
    if caller.device is None:
        return None if row is not None else UNKNOWN
    query = "SELECT id, kind = 'agent' FROM devices WHERE name = ? AND revoked_at IS NULL"
    asker = connection.execute(query, (caller.device,)).fetchone()
    if asker is None:
        return "method.not_admitted"
    return UNKNOWN if row is None or asker[1] and row[0] != asker[0] else None


def _cancelling(audit: Audit, job: str, caller: api.Caller, connection: sqlite3.Connection) -> str | None:
    refused = _followable(job, caller, connection)
    if refused is not None:
        return refused
    row = connection.execute("SELECT state FROM jobs WHERE id = ?", (job,)).fetchone()
    if row is None or row[0] not in OPEN:
        return OVER
    connection.execute(f"UPDATE jobs SET state = ? WHERE id = ? AND {_IN_OPEN}", (CANCELLING, job, *OPEN))
    device = _asker(caller, connection)[0]
    audit(connection, Act(device, None if caller.role is None else str(caller.role), CANCEL, job, CANCELLING))
    return None


def _holders(locks: Locks, connection: sqlite3.Connection) -> list[tuple[str, str, str]]:
    """Each job that holds a resource of locks against its mode, with that resource and the job's kind."""
    held: list[tuple[str, str, str]] = []
    for resource, mode in sorted(locks.items()):
        query = "SELECT job_locks.job, jobs.kind FROM job_locks LEFT JOIN jobs ON jobs.id = job_locks.job"
        query += " WHERE job_locks.resource = ?"
        if mode is not Mode.EXCLUSIVE:
            query += " AND job_locks.mode = 'exclusive'"
        found = connection.execute(f"{query} ORDER BY job_locks.job LIMIT 1", (resource,))
        held += [(row[0], resource, str(row[1] or "")) for row in found]
    return held


def _checked(caller: api.Caller, locks: Locks, connection: sqlite3.Connection) -> list[dict[str, str]] | _Refusal:
    if not _asker(caller, connection)[1]:
        return _Refusal("method.not_admitted", {})
    held = dict.fromkeys(_holders(locks, connection))
    return [
        {"code": "lock.held", "holder": holder, "resource": resource, "kind": kind} for holder, resource, kind in held
    ]


def _agents_made(capped: Capped, connection: sqlite3.Connection) -> set[str]:
    """The names agents' rows record that count (_creates folds their case): an open job's, and an ended
    job's, whatever it ended in, until a destroy of the name succeeds after it or the name is freed on its row; the
    listing is no way out, being read outside the transaction that judges it."""
    return set(_counting(capped, connection))


def _counting(capped: Capped, connection: sqlite3.Connection) -> dict[str, bool]:
    """Each name _agents_made counts, and whether an open job counts it."""
    counting: dict[str, bool] = {}
    gone = _named(capped.destroys, connection)
    for row, creates, state, freed in connection.execute(_MADE, (AGENT,)).fetchall():
        names = set(json.loads(creates))
        if state in OPEN:
            counting |= dict.fromkeys(names, True)
            continue
        kept = names - set(json.loads(freed or "[]"))
        counting |= {name: counting.get(name, False) for name in kept if gone.get(name, 0) < row}
    return counting


def _freeing(capped: Capped, name: str, connection: sqlite3.Connection) -> str | None:
    counting = _counting(capped, connection)
    if name not in counting:
        return UNCOUNTED
    if counting[name]:
        return RUNNING
    for row, creates, _, freed in connection.execute(_MADE, (AGENT,)).fetchall():
        kept = json.loads(freed or "[]")
        if name in json.loads(creates) and name not in kept:
            connection.execute("UPDATE jobs SET freed = ? WHERE rowid = ?", (json.dumps(sorted({*kept, name})), row))
    return None


def _named(methods: frozenset[str], connection: sqlite3.Connection) -> dict[str, int]:
    """Each name a job of methods that succeeded named, with the last such job's row."""
    if not methods:
        return {}
    marks = ", ".join("?" * len(methods))
    query = f"SELECT rowid, arguments FROM jobs WHERE state = ? AND kind IN ({marks}) ORDER BY rowid"
    named: dict[str, int] = {}
    for row, arguments in connection.execute(query, (SUCCEEDED, *sorted(methods))).fetchall():
        given = json.loads(arguments).get("names")
        named |= {str(name): row for name in (given if isinstance(given, list) else ())}
    return named


def _stale(capped: Capped, connection: sqlite3.Connection) -> set[str]:
    """Each name a succeeded destroy named that no job, anyone's, has made again since: a job of capped's makes that
    succeeded after it, naming it. The listing may hold such a name still, the VM gone."""
    made = _named(capped.makes, connection)
    return {name for name, row in _named(capped.destroys, connection).items() if made.get(name, 0) < row}


def _creates(capped: Capped | None, device: int | None, connection: sqlite3.Connection) -> list[str] | None:
    """The names capped makes, recorded on device's job: none where device is no agent's; None past the cap. Names
    compare with case folded, as a run refuses a name a VM's differs from only in case (fleet.CASED, card L37). A name
    the listing holds is a create still where a destroy of it succeeded that no job has made it again since."""
    kind = None if device is None else connection.execute("SELECT kind FROM devices WHERE id = ?", (device,)).fetchone()
    if capped is None or kind != (AGENT,):
        return []
    held = capped.held
    stale: set[str] = set() if held is None else _stale(capped, connection)
    folded = None if held is None else {patterns.named_vm(name) for name in held}
    gone = {patterns.named_vm(name) for name in stale}
    creates = sorted(
        {
            name
            for name in capped.names
            if folded is None or patterns.named_vm(name) not in folded or patterns.named_vm(name) in gone
        }
    )
    counted = {patterns.named_vm(name) for name in _agents_made(capped, connection) | set(creates)}
    if capped.most and creates and len(counted) > capped.most:
        return None
    return creates


def _over(
    audit: Audit, method: str, request: str, caller: api.Caller, capped: Capped, connection: sqlite3.Connection
) -> _Refusal | None:
    """The cap held at the ask, before an approval is written: agents.cap, audited, where a new request passes it."""
    device, admitted = _asker(caller, connection)
    if not admitted or connection.execute(_REPEAT, (device or 0, request)).fetchone() is not None:
        return None
    if _creates(capped, device, connection) is not None:
        return None
    audit(connection, Act(device, None if caller.role is None else str(caller.role), method, None, CAP))
    return _Refusal(CAP, {})


def _admit(
    audit: Audit,
    job: str,
    method: str,
    arguments: str,
    request: str,
    locks: Locks,
    caller: api.Caller,
    now: int,
    connection: sqlite3.Connection,
    approval: str | None = None,
    capped: Capped | None = None,
    busy: Callable[[], bool] | None = None,
) -> _Taken | _Refusal:
    device, admitted = _asker(caller, connection)
    role = None if caller.role is None else str(caller.role)

    def refused(code: str, **facts: str) -> _Refusal:
        audit(connection, Act(device, role, method, None, code, approval))
        return _Refusal(code, facts)

    if not admitted:
        return refused("method.not_admitted")
    made = connection.execute(_REPEAT, (device or 0, request)).fetchone()
    if made is not None:
        return _Taken(made[0], made[3], False) if made[1:3] == (method, arguments) else refused("request.reused")
    if busy is not None and busy():
        return refused(api.BUSY)
    if rekeying(connection) is not None and method != names.EXPORT_BACKUP:
        return refused(api.REKEYING)
    if not _held_admits(method, caller, connection):
        return refused(api.HELD)
    creates = _creates(capped, device, connection)
    if creates is None:
        return refused(CAP)
    if method == names.DEPLOY and _deploying(connection) >= DEPLOYS_MOST:
        return refused(api.FULL)
    held = _holders(locks, connection)
    if held:
        return refused("lock.held", holder=held[0][0], resource=held[0][1], kind=held[0][2])
    if method == names.RETIRE_HANDED:
        released(connection, caller.device, now)
        if holder(connection) is None:
            held = "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, ?)"
            connection.execute(held, (HOLD, caller.device, now))
    connection.execute(
        "INSERT INTO jobs (id, kind, state, device, request_id, arguments, approval, creates, created_at) "
        "VALUES (?, ?, 'admitted', ?, ?, ?, ?, ?, ?)",
        (job, method, device, request, arguments, approval, json.dumps(creates) if creates else None, now),
    )
    connection.executemany(
        "INSERT INTO job_locks (job, resource, mode) VALUES (?, ?, ?)",
        [(job, resource, str(mode)) for resource, mode in sorted(locks.items())],
    )
    audit(connection, Act(device, role, method, job, "admitted", approval))
    return _Taken(job, "admitted", True)


def _held_admits(method: str, caller: api.Caller, connection: sqlite3.Connection) -> bool:
    """Whether method, asked by caller, is admitted as the controller's hold stands: any job where none does; while
    one does, an export, and the retire's own hand-back again inside the window where the store changed and its key job
    (KEYED) where the holding computer asks them over its bridge, and no other job (review 673's L1); none once told
    it is retired (RETIRED, card L68b)."""
    if retired(connection):
        return False
    held = holder(connection)
    if held is None or method == names.EXPORT_BACKUP:
        return True
    from claude_vm.control.service.admission import Kind

    if method not in (KEYED, names.RETIRE_HANDED) or caller.role is not names.Role.BRIDGE or caller.device != held:
        return False
    kind = connection.execute("SELECT kind FROM devices WHERE name = ?", (held,)).fetchone()
    return kind is not None and kind[0] == Kind.COMPUTER


def rekeying(connection: sqlite3.Connection) -> str | None:
    """The computer the controller is held for the re-key a hand-back's release owes by (REKEY, §16.11's rule 5): the
    one that gave its retire up, was revoked, or rebuilt it; None where it is not."""
    found = connection.execute("SELECT value FROM settings WHERE name = ?", (REKEY,)).fetchone()
    return None if found is None else str(found[0])


def release(connection: sqlite3.Connection) -> tuple[str, str | None] | None:
    """The release a hand-back made (RELEASED): the device it went to and the name of the store's identity it
    released, None until it is read from the key holder; None where none stands."""
    found = connection.execute("SELECT value FROM settings WHERE name = ?", (RELEASED,)).fetchone()
    if found is None:
        return None
    try:
        said = json.loads(found[0])
    except ValueError:
        said = None
    said = said if isinstance(said, dict) else {}
    device, identity = said.get("device"), said.get("identity")
    return str(device or ""), identity if isinstance(identity, str) else None


def released(connection: sqlite3.Connection, device: str | None, now: int, identity: str | None = None) -> None:
    """RELEASED kept for device, the store's identity named where known (§16.11's rule 5): at the hand-back's
    admission, before the key holder can release, and once the key holder names what it released."""
    connection.execute(
        "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, ?)"
        " ON CONFLICT (name) DO UPDATE SET value = excluded.value, changed_at = excluded.changed_at",
        (RELEASED, json.dumps({"device": device, "identity": identity}), now),
    )


def retired(connection: sqlite3.Connection) -> bool:
    """Whether the controller was told it is retired (RETIRED, retiring.TOLD), as the store connection reads it."""
    return connection.execute("SELECT 1 FROM settings WHERE name = ?", (RETIRED,)).fetchone() is not None


def revoked(connection: sqlite3.Connection, device: str | None) -> bool:
    """Whether device is a device the controller revoked, as the store connection reads it; False for None."""
    query = "SELECT 1 FROM devices WHERE name = ? AND revoked_at IS NOT NULL"
    return device is not None and connection.execute(query, (device,)).fetchone() is not None


def holder(connection: sqlite3.Connection) -> str | None:
    """The computer device that holds the controller for its retire (HOLD), as the store connection reads it; None
    where none does."""
    found = connection.execute("SELECT value FROM settings WHERE name = ?", (HOLD,)).fetchone()
    return None if found is None else str(found[0])


def _close(
    audit: Audit, job: str, state: str, now: int, connection: sqlite3.Connection, made: frozenset[str] | None = None
) -> bool:
    """job closed in state at now, its lock rows with it; each name it creates freed that made, its exit record's
    word, holds not, and said in its audit row's detail. Whether it was open to close."""
    row = connection.execute(f"SELECT kind, creates FROM jobs WHERE id = ? AND {_IN_OPEN}", (job, *OPEN)).fetchone()
    if row is not None:
        freed = [] if row[1] is None or made is None else sorted(set(json.loads(row[1])) - made)
        connection.execute(
            "UPDATE jobs SET state = ?, ended_at = ?, freed = ? WHERE id = ?",
            (state, now, json.dumps(freed) if freed else None, job),
        )
        connection.execute("DELETE FROM job_locks WHERE job = ?", (job,))
        detail = f"{FREED}: {', '.join(freed)}" if freed else None
        audit(connection, Act(None, None, row[0], job, state, detail=detail))
    return row is not None
