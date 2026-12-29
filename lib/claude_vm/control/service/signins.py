"""Claude's sign-in as a resource of the service's (card L27): its start writes an attempt and starts the job that
leaves claude waiting on its machine; its complete hands a code to the key holder for a job of its own and keeps it
nowhere; an attempt's state is this record's, from its jobs' events and the service's own deadline, never systemd's
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import contextlib
import dataclasses
import functools
import json
import math
import re
import secrets
import sqlite3
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, cast

from claude_vm.control import names
from claude_vm.control.job.verbs import HOSTED
from claude_vm.control.service import api, approvals, jobs
from claude_vm.fleet.secrets import KINDS
from claude_vm.guest.signin.claude import PAGE_PATTERN, URL
from claude_vm.runs import job as runs
from claude_vm.schema import patterns
from claude_vm.schema.words import VERBS
from claude_vm.secret import Secret
from claude_vm.text import one_line

if TYPE_CHECKING:
    import asyncio

    from claude_vm.control.service.store import Store

START: Final = names.START_SIGNIN
COMPLETE: Final = names.COMPLETE_SIGNIN
READ: Final = names.READ_SIGNIN
CANCEL: Final = names.CANCEL_SIGNIN
EVENT: Final = "signin"
CODE: Final = "code"
ATTEMPT: Final = "attempt"
JOB: Final = "job_id"
MACHINE: Final = "machine"
HOST: Final = "host"
IDENTITY: Final = "identity"
HELD: Final = "held"
PLACE: Final = "place"
THEN: Final = jobs.THEN
SIGNIN: Final = "signin"
OPEN: Final = ("starting", "waiting", "completing")
ENDED: Final = ("signed_in", "failed", "expired", "cancelled")
STATES: Final = (*OPEN, *ENDED)
TAKEN: Final = "signin.taken"
NO_MACHINE: Final = "signin.no_machine"
UNKNOWN: Final = "signin.unknown"
NOT_WAITING: Final = names.NOT_WAITING_SIGNIN
UNSENT: Final = "signin.unsent"
UNPLACED: Final = "machine.no_address"
STARTS: Final[Mapping[str, api.Error]] = {
    TAKEN: api.Error(api.LIVE, "an attempt to sign this machine in is under way", (ATTEMPT,)),
    NO_MACHINE: api.Error(api.LIVE, "no machine of that name"),
    UNPLACED: api.Error(api.LIVE, "no status read that landed gave this machine an address"),
}
COMPLETES: Final[Mapping[str, api.Error]] = {
    UNKNOWN: api.Error(api.LIVE, "no sign-in attempt of that ID"),
    NOT_WAITING: api.Error(api.LIVE, "the attempt waits for no code", ("state",)),
    UNSENT: api.Error(api.LIVE, "the key holder could not take the code, so nothing was sent: the attempt still waits"),
}
GONE: Final = "its job ended {state} before claude answered"
CHAINED_EVERY: Final = 5.0
CHAINED_MOST: Final = 300.0
FINDING: Final = "finding"
UNSTARTED: Final = "unstarted"
FINDING_SAID: Final = "Waiting for the controller's status read to find {machine}, so that its sign-in can start."
UNFOUND_SAID: Final = (
    "No sign-in was started: no status read that landed within {most} minutes found {machine}. Start one with the"
    " line below."
)
UNSTARTED_SAID: Final = "No sign-in was started: the controller refused it ({why}). Start one with the line below."
SAID_MOST: Final = 1000
LASTS_MOST: Final = 86_400
WAIT: Final = 10.0
_ATTEMPT: Final = re.compile(r"[0-9a-f]{32}")
CODE_FORM: Final = re.compile(r"[!-\"$-~]{1,2047}#[!-\"$-~]{1,2047}")
RETURN_FORM: Final = re.compile(r"http://localhost:[1-9][0-9]{0,4}/callback\?[!-~]{1,4094}")
_INVOCATION: Final = re.compile(r"(?:[0-9a-f]{32})?")
_UNIT: Final = re.compile(r"[A-Za-z0-9@_.:-]{0,255}")
_PAGE: Final = re.compile(PAGE_PATTERN)
_FROM: Final[Mapping[str, tuple[str, ...]]] = {
    "waiting": ("starting", "completing"),
    "signed_in": ("completing",),
    "failed": ("starting", "completing"),
    "cancelled": ("starting", "completing"),
}
_IN_OPEN: Final = f"state IN ({', '.join('?' * len(OPEN))})"

Put = Callable[[str, str, Secret], Awaitable[None]]
Drop = Callable[[str], Awaitable[None]]
Written = Callable[[bool], Callable[[sqlite3.Connection], object]]


async def put(job: str, name: str, value: Secret, path: str | Path = names.KEYS_SOCKET) -> None:
    """value put at the key holder as job's input name, on a connection of the service's own, closed after."""
    from claude_vm.control.keys.client import Keys
    from claude_vm.control.keys.service import INPUT_PUT

    keys = await Keys.connect(path)
    try:
        await keys.ask(INPUT_PUT, {"job_id": job, "name": name, "value": value.reveal()})
    finally:
        await keys.aclose()


async def drop(job: str, path: str | Path = names.KEYS_SOCKET) -> None:
    """Each input put for job taken off the key holder's shelf unread, on a connection of the service's own, closed
    after: a job closed before its start began never takes its code."""
    from claude_vm.control.keys.client import Keys
    from claude_vm.control.keys.service import INPUT_DROP

    keys = await Keys.connect(path)
    try:
        await keys.ask(INPUT_DROP, {"job_id": job})
    finally:
        await keys.aclose()


def _now() -> int:
    return int(time.time())


def _locks(given: Mapping[str, object]) -> jobs.Locks:
    """What a sign-in's job holds: its machine by identity, and the VM its place names as a deploy naming it holds it
    (verbs.placed)."""
    from claude_vm.control.job import verbs

    return {jobs.machine(str(given.get(IDENTITY))): jobs.Mode.EXCLUSIVE, **verbs.placed(given.get(PLACE))}


PLAN: Final = jobs.Plan(_locks, lambda given: [SIGNIN])


@dataclass(frozen=True)
class Said:
    """What a job said of its attempt in one `signin` event, held to its form: the state the keeper entered, the
    attempt as the keeper holds it (never its code), claude's words, and the seconds claude is kept waiting."""

    state: str
    held: Mapping[str, object]
    said: str
    lasts: int


def heard(event: Mapping[str, object], attempt: str) -> Said | None:
    """The `signin` event of a job about attempt held to its form; None for any other event, or one out of form."""
    data = event.get("data")
    if event.get("kind") != EVENT or not isinstance(data, Mapping) or data.get(ATTEMPT) != attempt:
        return None
    said, text, lasts = data.get(HELD), event.get("text"), data.get("lasts")
    if not isinstance(said, Mapping) or not isinstance(text, str) or not _counted(lasts, LASTS_MOST):
        return None
    held = {name: said.get(name) for name in _HELD}
    state = held["state"]
    if held[MACHINE] != event.get(MACHINE) or not all(_HELD[name](value) for name, value in held.items()):
        return None
    return Said(str(state), held, one_line(text, SAID_MOST), lasts if isinstance(lasts, int) else 0)


def _counted(value: object, most: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= most


def _page(value: object) -> bool:
    if value == "":
        return True
    if not isinstance(value, str) or len(value) > 4096:
        return False
    return _PAGE.match(value) is not None and URL.fullmatch(value) is not None


def _text(pattern: re.Pattern[str]) -> Callable[[object], bool]:
    return lambda value: isinstance(value, str) and pattern.fullmatch(value) is not None


def _began(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def _login(value: object) -> bool:
    return value is None or isinstance(value, list) and len(value) <= 8 and all(_counted(one, 2**63) for one in value)


_HELD: Final[Mapping[str, Callable[[object], bool]]] = {
    "id": _text(_ATTEMPT),
    "identity": lambda value: isinstance(value, str) and 0 < len(value) <= 255,
    "machine": lambda value: isinstance(value, str) and 0 < len(value) <= 255,
    "state": lambda value: value in _FROM,
    "page": _page,
    "full_page": _page,
    "port": lambda value: value is None or _counted(value, 65535) and value != 0,
    "again": lambda value: isinstance(value, bool),
    "unit": _text(_UNIT),
    "invocation": _text(_INVOCATION),
    "began": _began,
    "login": _login,
}


def _whole(held: Mapping[str, object]) -> dict[str, object]:
    return {"full_page": held.get("full_page", ""), "port": held.get("port")}


@dataclass(frozen=True)
class Attempt:
    """An attempt as the service's record holds it: its ID, machine and identity, state, the job acting on it, the
    attempt as the keeper last said it, claude's words, and when it began, expires and ended."""

    id: str
    machine: str
    identity: str
    state: str
    job: str
    held: Mapping[str, object]
    said: str
    created_at: int
    expires_at: int | None
    ended_at: int | None

    def shown(self, now: int, whole: bool = False) -> dict[str, object]:
        """What every device shows: the link claude printed, the expiry, the state (expired once the service's own
        deadline has passed), claude's words, whether it asks for the whole code again, and the start offered again
        once it ended unsigned; whole, a waiting attempt's full page and its callback's port besides, one held in its
        unit alone (card L21k)."""
        state = self.state
        if state == "waiting" and self.expires_at is not None and now >= self.expires_at:
            state = "expired"
        offered = START if state in ENDED and state != "signed_in" else None
        page, again = self.held.get("page", ""), self.held.get("again") is True
        return {
            ATTEMPT: self.id,
            MACHINE: self.machine,
            "state": state,
            "page": page,
            "expires_at": self.expires_at,
            "said": self.said,
            "again": again,
            "offered": offered,
        } | (_whole(self.held) if whole and state == "waiting" and self.held.get("unit") else {})


class Signins:
    """The sign-in attempts of store, each started and completed by a job of made's; audit writes a refusal's row;
    machines gives a name's machine; put hands a code to the key holder; clock keeps an attempt's deadline; fault is
    given each exception a watch or a put goes on past; a start and a code wait up to wait seconds for the machine's
    lock; changing holds an agent's start at every_change for a person's approval; place gives each job its machine's
    place (main.Fleet.place), none refused UNPLACED; told is given the job of each attempt that first waits."""

    def __init__(
        self,
        store: Store,
        made: jobs.Jobs,
        audit: jobs.Audit,
        machines: approvals.Machines,
        put: Put = put,
        clock: Callable[[], int] = _now,
        fault: Callable[[str, BaseException], None] | None = None,
        wait: float = WAIT,
        changing: approvals.Approvals | None = None,
        place: Callable[[str], Mapping[str, object] | None] | None = None,
        drop: Drop = drop,
        told: Callable[[str], None] | None = None,
    ) -> None:
        self.store = store
        self.jobs = made
        self.told = told
        self.audit = audit
        self.machines = machines
        self.put = put
        self.clock = clock
        self.fault = fault
        self.wait = wait
        self.hold = None if changing is None else changing.changing(START)
        self.place = place
        self.drop = drop
        made.plans[START] = made.plans[COMPLETE] = made.plans[CANCEL] = PLAN
        made.follows[SIGNIN] = self._follows
        self._watching: dict[tuple[str, str], asyncio.Task[None]] = {}
        self._chain: dict[str, dict[str, tuple[str, str]]] = {}

    def operations(self) -> tuple[api.Operation, ...]:
        """The start, a machine's name and, where given, its host's; the complete, an attempt's ID and its code; the
        cancel, an attempt's ID; each with a request_id, the start's never in a chain's form (chain), which the chain
        alone gives; and the read, an attempt's ID, which starts nothing. The read and the cancel refuse in the start's
        and the complete's codes."""
        request = api.Own("value", api._ID.fullmatch, True)
        asked = api.Own("value", _asked, True)
        machine = api.Own("value", functools.partial(patterns.full, "vm_name"), True)
        host = api.Own("value", functools.partial(patterns.full, "current_host"))
        attempt, code = api.Own("value", _ATTEMPT.fullmatch, True), api.Own("value", coded, True)
        own = {MACHINE: machine, HOST: host, jobs.REQUEST_ID: asked}
        start = api.Operation(START, None, self._start, STARTS, own)
        own = {ATTEMPT: attempt, CODE: code, jobs.REQUEST_ID: request}
        complete = api.Operation(COMPLETE, None, self._complete, COMPLETES, own)
        read = api.Operation(READ, None, self._read, {}, {ATTEMPT: attempt})
        cancel = api.Operation(CANCEL, None, self._cancel, {}, {ATTEMPT: attempt, jobs.REQUEST_ID: request})
        return start, complete, read, cancel

    def then(self, operation: api.Operation) -> api.Operation:
        """operation, a create's job-starting one over the machines it names, taking `then: signin` beside its own: once
        its job has succeeded, an attempt is started for each machine it names, as the device that asked, never the one
        that approved; nothing waits between the two. A request that names no machine is refused `<method>.then:value`;
        ValueError for an operation that starts no job or names no machine."""
        verb = VERBS.get(operation.verb) if operation.verb is not None else None
        if operation.method not in self.jobs.plans or verb is None or "names" not in api._fields(verb):
            raise ValueError(f"{operation.method} starts no job over the machines it names: no then: signin for it")
        own = {**operation.own, THEN: api.Own("value", SIGNIN.__eq__)}
        handler = functools.partial(_then, operation.handler, f"{operation.method}.{THEN}:value")
        return dataclasses.replace(operation, handler=handler, own=own)

    async def start(self, name: str, identity: str | None, request: str, caller: api.Caller) -> dict[str, object]:
        """An attempt for the machine name is, by its identity, written `starting` with its job admitted, all or none,
        once no job holds its machine (wait seconds at most), and the job started; with no identity, signin.no_machine
        once the caller is checked."""
        attempt, job = secrets.token_hex(16), secrets.token_hex(runs.ID_HEX // 2)
        given = {ATTEMPT: attempt, MACHINE: name, IDENTITY: identity, **self._placed(identity)}
        refused = await self._waited(
            lambda waits: functools.partial(self._begun, attempt, job, given, request, caller, self.clock(), waits)
        )
        if isinstance(refused, api.Refused):
            raise refused
        launched = await self._launched(attempt, job, START, given)
        return {ATTEMPT: attempt, JOB: job, "state": await self._unstarted(attempt, job) if launched else "starting"}

    async def complete(self, attempt: str, code: Secret, request: str, caller: api.Caller) -> dict[str, object]:
        """code handed on for a waiting attempt, once no job holds its machine (wait seconds at most): its job admitted
        and the attempt `completing`, all or none, then code put at the key holder as that job's input and the job
        started; code is never written. An attempt not waiting is refused, and a put that fails starts no job and
        leaves the attempt waiting, code unsent."""
        job = secrets.token_hex(runs.ID_HEX // 2)
        answer = await self._waited(
            lambda waits: functools.partial(self._completing, attempt, job, request, caller, self.clock(), waits)
        )
        if isinstance(answer, api.Refused):
            raise answer
        given, before = cast("tuple[Mapping[str, object], str]", answer)
        try:
            await self.put(job, CODE, code)
        except Exception as error:
            self._said(attempt, error)
            unsent = functools.partial(self._unsent, attempt, job, before, caller, self.clock())
            raise await self.store.write(unsent) from None
        if not await self._launched(attempt, job, COMPLETE, given):
            return {ATTEMPT: attempt, JOB: job, "state": "completing"}
        try:
            await self.drop(job)
        except Exception as error:
            self._said(attempt, error)
        return {ATTEMPT: attempt, JOB: job, "state": await self._unstarted(attempt, job)}

    async def cancel(self, attempt: str, request: str, caller: api.Caller) -> dict[str, object]:
        """A waiting attempt ended on its machine by a job of its own, admitted once no job holds the machine (wait
        seconds at most); the attempt stays waiting under that job, which ends it `cancelled` or says why not. One
        not waiting is refused, as an ID no attempt has is."""
        job = secrets.token_hex(runs.ID_HEX // 2)
        answer = await self._waited(
            lambda waits: functools.partial(self._cancelling, attempt, job, request, caller, self.clock(), waits)
        )
        if isinstance(answer, api.Refused):
            raise answer
        await self._launched(attempt, job, CANCEL, cast("Mapping[str, object]", answer))
        return {ATTEMPT: attempt, JOB: job, "state": "waiting"}

    async def read(self, attempt: str, whole: bool = False) -> dict[str, object] | None:
        """The attempt as every device shows it (Attempt.shown), whole as its own computer sees it, by the service's
        clock; None where there is none."""
        found = await self.store.read(functools.partial(_attempt, attempt))
        return None if found is None else found.shown(self.clock(), whole)

    async def of_job(self, job: str) -> list[dict[str, object]]:
        """The attempts job acted on, or its create started (then: signin), each the newest attempt of its machine begun
        since, as every device shows it (Attempt.shown), in the order they began."""
        return [
            found.shown(self.clock())
            for found in await self.store.read(functools.partial(_of_job, job))
            if found is not None
        ]

    async def waiting(self) -> list[dict[str, object]]:
        """Each attempt that waits for a person's code now, by the service's clock, newest first: its machine, the
        job acting on it and when it expires; never its page, full page, port or claude's words, which READ gives
        (its full page and port to its own computer alone, jobs.OWN_ONLY)."""
        return [
            {MACHINE: machine, JOB: job, "expires_at": expires}
            for machine, job, expires in await self.store.read(functools.partial(_waiting, self.clock()))
        ]

    async def recover(self) -> None:
        """Each attempt the service's last run left starting or completing, or waiting under a cancel's job, watched
        again from its job's first event."""
        for attempt, job in await self.store.read(_unsettled):
            self._watch(attempt, job)

    async def aclose(self) -> None:
        """Every watch of an attempt's job ended; the attempts stay as they are, for the next start's recover."""
        import asyncio

        watching = list(self._watching.values())
        for task in watching:
            task.cancel()
        await asyncio.gather(*watching, return_exceptions=True)

    async def _start(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        name, request, host = str(arguments[MACHINE]), str(arguments[jobs.REQUEST_ID]), arguments.get(HOST)
        hosted = {HOST: host} if isinstance(host, str) else {}
        if self.hold is not None:
            await self.hold({MACHINE: name, **hosted}, request, caller)
        asked = {"names": [name], **({HOSTED: host} if isinstance(host, str) else {})}
        found = [one for one in await self.machines("login", asked) if one.name == name]
        return await self.start(name, found[0].identity if len(found) == 1 else None, request, caller)

    async def _complete(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        code = Secret(str(arguments[CODE]))
        return await self.complete(str(arguments[ATTEMPT]), code, str(arguments[jobs.REQUEST_ID]), caller)

    async def _read(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        attempt = str(arguments[ATTEMPT])
        readable = await self.store.read(functools.partial(_readable, attempt, caller))
        person = caller.role is names.Role.BRIDGE and not caller.agent
        whole = readable and person and await self.store.read(functools.partial(_begun_by, attempt, caller, "computer"))
        found = await self.read(attempt, whole) if readable else None
        if found is None:
            raise api.Refused(UNKNOWN)
        return found

    async def _cancel(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        return await self.cancel(str(arguments[ATTEMPT]), str(arguments[jobs.REQUEST_ID]), caller)

    async def _waited(self, written: Written) -> object:
        import asyncio

        until = time.monotonic() + self.wait
        while True:
            answer = await self.store.write(written(time.monotonic() < until))
            if answer is not None:
                return answer
            await asyncio.sleep(self.jobs.step)

    def _follows(self, job: str, given: Mapping[str, object], caller: api.Caller) -> None:
        import asyncio

        named = given.get("names")
        if isinstance(named, list) and named and (job, THEN) not in self._watching:
            task = asyncio.create_task(self._chained(job, [str(name) for name in named], caller))
            self._watching[job, THEN] = task
            task.add_done_callback(lambda _: self._watching.pop((job, THEN), None))

    async def _chained(self, job: str, named: Sequence[str], caller: api.Caller) -> None:
        try:
            async with contextlib.aclosing(self.jobs.follow(job)) as following:
                async for _ in following:
                    pass
            if await self.jobs.state(job) != "succeeded":
                return
            await self._started(job, named, caller)
        except Exception as error:
            self._said(job, error)

    async def _started(self, job: str, named: Sequence[str], caller: api.Caller) -> None:
        """Each machine named, once a landed status read finds it (the deploy's close makes one due, main._reread),
        asked CHAINED_EVERY seconds apart for CHAINED_MOST at most, its sign-in started; a start refused for no landed
        address asked again. One never found, or refused otherwise, is kept as said (chained), never dropped (L37)."""
        import asyncio

        kept = self._chain.setdefault(job, {})
        left = list(dict.fromkeys(named))
        for name in left:
            kept[name] = (FINDING, FINDING_SAID.format(machine=name))
        for _ in range(max(1, math.ceil(CHAINED_MOST / CHAINED_EVERY))):
            found = {
                patterns.named_vm(machine.name): machine for machine in await self.machines("login", {"names": left})
            }
            for name in list(left):
                machine = found.get(patterns.named_vm(name))
                if machine is None:
                    continue
                try:
                    await self.start(machine.name, machine.identity, f"{chain(job)}{named.index(name)}", caller)
                except api.Refused as refused:
                    if refused.code == UNPLACED:
                        continue
                    why = STARTS.get(refused.code)
                    kept[name] = (UNSTARTED, UNSTARTED_SAID.format(why=why.message if why else refused.code))
                else:
                    kept.pop(name, None)
                left.remove(name)
            if not left:
                return
            await asyncio.sleep(CHAINED_EVERY)
        for name in left:
            kept[name] = (UNSTARTED, UNFOUND_SAID.format(machine=name, most=round(CHAINED_MOST / 60)))

    def chained(self, job: str) -> list[dict[str, object]]:
        """The machines job's create named whose sign-in has not started (then: signin): each still found (FINDING),
        or never started (UNSTARTED), with what is said of it, as the run's screen draws an attempt."""
        return [
            {"attempt": "", "machine": name, "state": state, "said": said}
            for name, (state, said) in self._chain.get(job, {}).items()
        ]

    def _begun(
        self,
        attempt: str,
        job: str,
        given: Mapping[str, object],
        request: str,
        caller: api.Caller,
        now: int,
        waits: bool,
        connection: sqlite3.Connection,
    ) -> api.Refused | bool | None:
        _expire(now, connection)
        device, admitted = jobs._asker(caller, connection)
        if admitted and given[IDENTITY] is None:
            return self._refused(connection, device, caller, START, NO_MACHINE, {})
        if admitted and PLACE in given and given[PLACE] is None:
            return self._refused(connection, device, caller, START, UNPLACED, {})
        query = f"SELECT id FROM signins WHERE identity = ? AND {_IN_OPEN}"
        held = connection.execute(query, (given[IDENTITY], *OPEN)).fetchone()
        if admitted and held is not None:
            return self._refused(connection, device, caller, START, TAKEN, {ATTEMPT: held[0]})
        if admitted and waits and jobs._holders(_locks(given), connection):
            return None
        refused = self.jobs.admitted(job, START, given, request, caller, None, connection)
        if refused is not None:
            return refused
        connection.execute(
            "INSERT INTO signins (id, machine, identity, state, job, held, said, created_at) "
            "VALUES (?, ?, ?, 'starting', ?, '{}', '', ?)",
            (attempt, given[MACHINE], given[IDENTITY], job, now),
        )
        return True

    def _completing(
        self,
        attempt: str,
        job: str,
        request: str,
        caller: api.Caller,
        now: int,
        waits: bool,
        connection: sqlite3.Connection,
    ) -> tuple[Mapping[str, object], str] | api.Refused | None:
        _expire(now, connection)
        device, admitted = jobs._asker(caller, connection)
        found = _attempt(attempt, connection)
        if admitted and found is None:
            return self._refused(connection, device, caller, COMPLETE, UNKNOWN, {})
        if admitted and found is not None and found.state != "waiting":
            return self._refused(connection, device, caller, COMPLETE, NOT_WAITING, {"state": found.state})
        given: dict[str, object] = {ATTEMPT: attempt}
        if found is not None:
            given |= {MACHINE: found.machine, IDENTITY: found.identity, HELD: dict(found.held)}
            given |= self._placed(found.identity)
        if admitted and PLACE in given and given[PLACE] is None:
            return self._refused(connection, device, caller, COMPLETE, UNPLACED, {})
        if admitted and waits and jobs._holders(_locks(given), connection):
            return None
        refused = self.jobs.admitted(job, COMPLETE, given, request, caller, None, connection)
        if refused is not None:
            return refused
        connection.execute("UPDATE signins SET state = 'completing', job = ? WHERE id = ?", (job, attempt))
        return given, found.job if found is not None else ""

    def _cancelling(
        self,
        attempt: str,
        job: str,
        request: str,
        caller: api.Caller,
        now: int,
        waits: bool,
        connection: sqlite3.Connection,
    ) -> Mapping[str, object] | api.Refused | None:
        _expire(now, connection)
        device, admitted = jobs._asker(caller, connection)
        found = _attempt(attempt, connection)
        if admitted and found is None:
            return self._refused(connection, device, caller, CANCEL, UNKNOWN, {})
        if admitted and found is not None and found.state != "waiting":
            return self._refused(connection, device, caller, CANCEL, NOT_WAITING, {"state": found.state})
        given: dict[str, object] = {ATTEMPT: attempt}
        if found is not None:
            given |= {MACHINE: found.machine, IDENTITY: found.identity, HELD: dict(found.held)}
            given |= self._placed(found.identity)
        if admitted and PLACE in given and given[PLACE] is None:
            return self._refused(connection, device, caller, CANCEL, UNPLACED, {})
        if admitted and waits and jobs._holders(_locks(given), connection):
            return None
        refused = self.jobs.admitted(job, CANCEL, given, request, caller, None, connection)
        if refused is not None:
            return refused
        connection.execute("UPDATE signins SET job = ? WHERE id = ? AND state = 'waiting'", (job, attempt))
        return given

    def _unsent(
        self, attempt: str, job: str, before: str, caller: api.Caller, now: int, connection: sqlite3.Connection
    ) -> api.Refused:
        jobs._close(self.audit, job, "failed", now, connection)
        update = "UPDATE signins SET state = 'waiting', job = ? WHERE id = ? AND job = ? AND state = 'completing'"
        connection.execute(update, (before, attempt, job))
        return self._refused(connection, jobs._asker(caller, connection)[0], caller, COMPLETE, UNSENT, {})

    def _refused(
        self,
        connection: sqlite3.Connection,
        device: int | None,
        caller: api.Caller,
        method: str,
        code: str,
        facts: Mapping[str, str],
    ) -> api.Refused:
        role = None if caller.role is None else str(caller.role)
        self.audit(connection, jobs.Act(device, role, method, None, code))
        return api.Audited(code, **facts)

    def _placed(self, identity: str | None) -> dict[str, object]:
        """The place argument of a job of identity's machine: none where no place is given or no identity is."""
        if self.place is None or identity is None:
            return {}
        where = self.place(identity)
        return {PLACE: None if where is None else dict(where)}

    async def _launched(self, attempt: str, job: str, method: str, given: Mapping[str, object]) -> bool:
        try:
            launched = await self.jobs.launch(job, method, given)
        finally:
            self._watch(attempt, job)
        return launched.get("state") == jobs.CANCELLED

    async def _unstarted(self, attempt: str, job: str) -> str:
        # test: tests/unit/test_control_signins.py::test_a_code_of_a_job_closed_unstarted_is_dropped_its_attempt_failed
        await self.store.write(functools.partial(_unheard, attempt, job, jobs.CANCELLED, self.clock()))
        found = await self.store.read(functools.partial(_attempt, attempt))
        return "failed" if found is None else found.state

    def _watch(self, attempt: str, job: str) -> None:
        import asyncio

        key = (attempt, job)
        if key not in self._watching:
            task = asyncio.create_task(self._watched(attempt, job))
            self._watching[key] = task
            task.add_done_callback(lambda _: self._watching.pop(key, None))

    async def _watched(self, attempt: str, job: str) -> None:
        try:
            async with contextlib.aclosing(self.jobs.follow(job)) as following:
                async for notice in following:
                    await self._took(attempt, job, notice.event)
            state = await self.jobs.state(job)
            await self.store.write(functools.partial(_unheard, attempt, job, str(state), self.clock()))
        except Exception as error:
            self._said(attempt, error)

    async def _took(self, attempt: str, job: str, event: Mapping[str, object]) -> None:
        # test: tests/unit/test_aw_back_edges.py::test_no_back_edge_out_of_the_exception_table_skips_a_cleanup
        found = heard(event, attempt)
        if found is not None:
            waits = await self.store.write(functools.partial(_heard, attempt, job, found, self.clock()))
            if waits and self.told is not None:
                self.told(job)

    def _said(self, attempt: str, error: BaseException) -> None:
        if self.fault is not None:
            with contextlib.suppress(Exception):
                self.fault(attempt, error)


def coded(value: str) -> bool:
    """Whether value has the form of the code claude.ai shows, `<code>#<state>`, or of the address the browser came back
    to at a computer (card L21k), and is one word: anything else is refused before it reaches claude, which ends an
    attempt at the first code it refuses."""
    return KINDS["word"].allows(value) and (CODE_FORM.fullmatch(value) or RETURN_FORM.fullmatch(value)) is not None


def _asked(value: str) -> bool:
    return api._ID.fullmatch(value) is not None and not value.startswith(f"{SIGNIN}:")


def chain(job: str) -> str:
    """The start of each request_id job's create gives the attempts it starts (then: signin)."""
    return f"{SIGNIN}:{job}:"


def _readable(attempt: str, caller: api.Caller, connection: sqlite3.Connection) -> bool:
    """Whether caller reads attempt: the page and a person's device any, an agent's only one its own start began, as
    an agent follows only its own jobs (jobs._followable); an unknown attempt is the store's to say."""
    if caller.device is None:
        return True
    query = "SELECT id, kind = 'agent' FROM devices WHERE name = ? AND revoked_at IS NULL"
    asker = connection.execute(query, (caller.device,)).fetchone()
    if asker is None or not asker[1]:
        return asker is not None
    return _begun_by(attempt, caller, "agent", connection)


def _begun_by(attempt: str, caller: api.Caller, kind: str, connection: sqlite3.Connection) -> bool:
    """Whether caller is a device of kind, not revoked, whose own start began attempt."""
    query = "SELECT id FROM devices WHERE name = ? AND kind = ? AND revoked_at IS NULL"
    asker = connection.execute(query, (caller.device, kind)).fetchone() if caller.device is not None else None
    if asker is None:
        return False
    rows = connection.execute(
        "SELECT arguments FROM jobs WHERE kind = ? AND device = ? AND instr(arguments, ?) > 0",
        (START, asker[0], attempt),
    ).fetchall()
    return any(isinstance(said := json.loads(given), dict) and said.get(ATTEMPT) == attempt for (given,) in rows)


def _of_job(job: str, connection: sqlite3.Connection) -> list[Attempt | None]:
    rows = connection.execute(
        "SELECT arguments FROM jobs WHERE (id = ? AND kind IN (?, ?, ?)) "
        "OR (kind = ? AND substr(request_id, 1, ?) = ?) ORDER BY created_at, rowid",
        (job, START, COMPLETE, CANCEL, START, len(chain(job)), chain(job)),
    ).fetchall()
    attempts: list[str] = []
    for (given,) in rows:
        said = json.loads(given)
        attempt = said.get(ATTEMPT) if isinstance(said, dict) else None
        if isinstance(attempt, str) and attempt not in attempts:
            attempts.append(attempt)
    newest = (
        "SELECT later.id FROM signins AS first JOIN signins AS later ON later.identity = first.identity "
        "AND (later.created_at, later.rowid) >= (first.created_at, first.rowid) WHERE first.id = ? "
        "ORDER BY later.created_at DESC, later.rowid DESC LIMIT 1"
    )
    shown = [row[0] for attempt in attempts if (row := connection.execute(newest, (attempt,)).fetchone())]
    return [_attempt(attempt, connection) for attempt in dict.fromkeys(shown)]


async def _then(handler: api.Handler, unnamed: str, arguments: Mapping[str, object], caller: api.Caller) -> object:
    named = arguments.get("names")
    if arguments.get(THEN) == SIGNIN and not (isinstance(named, list) and named):
        raise api.Refused(unnamed)
    return await handler(arguments, caller)


def _expire(now: int, connection: sqlite3.Connection) -> None:
    connection.execute(
        "UPDATE signins SET state = 'expired', ended_at = ? WHERE state = 'waiting' AND expires_at <= ?", (now, now)
    )


def _attempt(attempt: str, connection: sqlite3.Connection) -> Attempt | None:
    row = connection.execute(
        "SELECT id, machine, identity, state, job, held, said, created_at, expires_at, ended_at FROM signins "
        "WHERE id = ?",
        (attempt,),
    ).fetchone()
    if row is None:
        return None
    held = json.loads(row[5])
    held = held if isinstance(held, dict) else {}
    return Attempt(row[0], row[1], row[2], row[3], row[4], held, row[6], row[7], row[8], row[9])


def _waiting(now: int, connection: sqlite3.Connection) -> list[tuple[str, str, int | None]]:
    query = (
        "SELECT machine, job, expires_at FROM signins WHERE state = 'waiting' "
        "AND (expires_at IS NULL OR expires_at > ?) ORDER BY created_at DESC, rowid DESC"
    )
    return connection.execute(query, (now,)).fetchall()


def _unsettled(connection: sqlite3.Connection) -> list[tuple[str, str]]:
    query = (
        "SELECT id, job FROM signins WHERE state IN ('starting', 'completing') "
        "OR (state = 'waiting' AND job IN (SELECT id FROM jobs WHERE kind = ?)) ORDER BY id"
    )
    return connection.execute(query, (CANCEL,)).fetchall()


def _heard(attempt: str, job: str, heard: Said, now: int, connection: sqlite3.Connection) -> bool:
    row = connection.execute(
        "SELECT state, expires_at, created_at FROM signins WHERE id = ? AND job = ?", (attempt, job)
    ).fetchone()
    kind = connection.execute("SELECT kind FROM jobs WHERE id = ?", (job,)).fetchone()
    ending = ("waiting",) if kind is not None and kind[0] == CANCEL and heard.state != "waiting" else ()
    if row is None or row[0] not in (*_FROM[heard.state], *ending):
        return False
    held = json.dumps(dict(heard.held), sort_keys=True, separators=(",", ":"))
    if heard.state != "waiting":
        update = "UPDATE signins SET state = ?, held = ?, said = ?, ended_at = ? WHERE id = ?"
        connection.execute(update, (heard.state, held, heard.said, now, attempt))
        return False
    if row[0] == "starting" and heard.lasts < 1:
        return False
    expires = row[2] + heard.lasts if row[0] == "starting" else row[1]
    update = "UPDATE signins SET state = 'waiting', held = ?, said = ?, expires_at = ? WHERE id = ?"
    connection.execute(update, (held, heard.said, expires, attempt))
    return row[0] == "starting"


def _unheard(attempt: str, job: str, state: str, now: int, connection: sqlite3.Connection) -> None:
    connection.execute(
        "UPDATE signins SET state = 'failed', said = ?, ended_at = ? "
        "WHERE id = ? AND job = ? AND state IN ('starting', 'completing')",
        (GONE.format(state=state), now, attempt, job),
    )
