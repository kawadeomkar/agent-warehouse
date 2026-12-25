"""The service's Starter (jobs.Starter): a job started by a connection to the job socket, handed its folder there from
a jobs' folder that gives the jobs' group nothing, its unit answering with its unit and invocation, its grant opened
for that unit and handed over, the job alive while that unit runs that invocation and its exit record then written with
the result its unit left (lost, after a restart, where it wrote none), and a cancel sent on its connection or, with
none, a stop of the unit that still runs it (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import contextlib
import json
import os
import re
import socket
import stat
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.job import main as job_main
from claude_vm.control.job import units
from claude_vm.control.keys.service import CLOSE, OPEN, instance
from claude_vm.control.service import jobs
from claude_vm.control.service.api import BUSY, Refused
from claude_vm.runs import job as runs
from claude_vm.text import one_line

if TYPE_CHECKING:
    import asyncio

UNIT: Final = "unit.json"
UNIT_MODE: Final = 0o640
WAIT: Final = 10
PENDING: Final = units.START + units.STOP
SYSTEMCTL: Final = ("systemctl",)
SHOWN: Final = ("show", "--property=ActiveState,InvocationID")
STOP: Final = ("stop", "--no-block")
RESULT: Final = ("show", "--property=Result", "--value")
START_LIMIT: Final = "service-start-limit-hit"
ENDED: Final = ("inactive", "failed")
INVOCATION: Final = re.compile(r"[0-9a-f]{32}")
SAID_MOST: Final = 64
JOBS_MODE: Final = 0o2700
LEFT: Final = ("result", "code", "status")
BOUND: Final = (
    f"The job was stopped at the jobs' memory bound, {units.SLICE_MEMORY_MIB} MiB of {names.JOBS_SLICE}: its unit left"
    f" {units.OOM} ({{code}}, {{status}}). Ask again once fewer jobs run."
)
UNKEPT: Final = (
    "The job ended without saying how across a restart of the service, and its unit's word went with that unit, which"
    " systemd collects at its end."
)

Grants = Callable[[str, Mapping[str, object]], tuple[str, str] | None]
Show = Callable[[str], Awaitable[tuple[str, str]]]
Stop = Callable[[str], Awaitable[bool]]


class NotStarted(Exception):
    """A start that went no further, said in one sentence."""


@dataclass
class Held:
    unit: str
    invocation: str
    writer: asyncio.StreamWriter | None = None
    result: int | None = None
    events: int | None = None


def ended(record: Mapping[str, object], result: str | None, code: str = "", status: str = "") -> tuple[str, str] | None:
    """The outcome and why the exit record takes where the job wrote no outcome: failed, with the result, code and
    status its unit left (None: none), which the job could have written and so decide nothing; an oom-kill, over no
    outcome or a cancel, said as the jobs' memory bound; None where it keeps the job's own."""
    own = record.get("outcome")
    if result == units.OOM and own in (None, "cancelled"):
        return "failed", BOUND.format(code=code, status=status)
    if own in runs.OUTCOMES:
        return None
    if result is None:
        return "failed", "The job ended without saying how; its unit left no result."
    return "failed", f"The job ended without saying how; its unit left {result} ({code}, {status})."


def ungranted(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """No grant, for every job: what Units is given where no kind of job is granted yet."""
    return None


async def shown(unit: str, systemctl: Sequence[str] = SYSTEMCTL, wait: float = WAIT) -> tuple[str, str]:
    """unit's ActiveState and InvocationID as systemctl shows them, which needs no privilege; RuntimeError where it
    does not answer."""
    said = await _systemctl(systemctl, SHOWN, unit, wait)
    found: dict[str, str] = {}
    for line in said.decode(errors="replace").splitlines():
        key, _, value = line.partition("=")
        found[key] = value
    return found.get("ActiveState", ""), found.get("InvocationID", "")


async def limited(unit: str, systemctl: Sequence[str] = SYSTEMCTL, wait: float = WAIT) -> bool:
    """Whether the socket unit unit stopped once its service failed its starts past its start limit, by the socket's
    Result as systemctl shows it, which needs no privilege; RuntimeError where it does not answer."""
    said = await _systemctl(systemctl, RESULT, unit, wait)
    return said.decode(errors="replace").strip() == START_LIMIT


async def stopped(unit: str, systemctl: Sequence[str] = SYSTEMCTL, wait: float = WAIT) -> bool:
    """unit's stop queued with systemd, which runs the job's ladder as a SIGTERM (KillMode=mixed): whether systemctl
    took it."""
    try:
        await _systemctl(systemctl, STOP, unit, wait)
    except (RuntimeError, OSError):
        return False
    return True


async def _systemctl(systemctl: Sequence[str], verb: Sequence[str], unit: str, wait: float) -> bytes:
    import asyncio

    process = await asyncio.create_subprocess_exec(
        *systemctl, *verb, "--", unit,
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        env={key: value for key, value in os.environ.items() if key not in job_main.NOT_HANDED},
    )  # fmt: skip
    try:
        said, _ = await asyncio.wait_for(process.communicate(), wait)
    except TimeoutError:
        process.kill()
        await process.wait()
        raise RuntimeError(f"systemctl {verb[0]} {unit} did not answer within {wait:g} s") from None
    if process.returncode != 0:
        raise RuntimeError(f"systemctl {verb[0]} {unit} ended with exit {process.returncode}")
    return said


class Units:
    """Jobs started through the job socket at path, each with its folder under folder; grants names a job's grant from
    its method and arguments (its kind and target, or None), keys is the key holder's socket, show reads a unit's state
    and invocation, stop queues a unit's stop, and a job whose start failed before its unit answered is
    alive until pending seconds have passed."""

    def __init__(
        self,
        folder: str | Path = names.JOBS_STATE,
        path: str | Path = names.JOB_SOCKET,
        keys: str | Path = names.KEYS_SOCKET,
        grants: Grants = ungranted,
        show: Show = shown,
        stop: Stop = stopped,
        wait: float = WAIT,
        pending: float = PENDING,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.folder = Path(folder)
        self.path = path
        self.keys = keys
        self.grants = grants
        self.show = show
        self.stop = stop
        self.wait = wait
        self.pending = pending
        self.clock = clock
        self.held: dict[str, Held] = {}
        self.until: dict[str, float] = {}
        self.asked: dict[str, str | None] = {}

    async def start(
        self, job: str, folder: Path, method: str, arguments: Mapping[str, object], hosts: tuple[str, ...] = ()
    ) -> None:
        """The job's unit started, handed its folder and the grant its admitted method and arguments ask (with hosts,
        the machines the service handed it by identity, a renewal's); NotStarted, the connection closed, where its unit
        does not answer, answers with no unit's name or no files for its result and events, or does not redeem its
        grant; a unit that answered is stopped, a grant opened closed; Refused BUSY, the job alive no longer, where the
        job socket is stopped (the updater's switch). A cancel asked meanwhile is sent once it redeems."""
        # test: tests/unit/test_control_job.py::test_a_cancel_during_a_start_reaches_the_job_after_its_grant
        self.asked[job] = None
        try:
            await self._start(job, folder, method, arguments, hosts)
        finally:
            by = self.asked.pop(job, None)
        if by is not None:
            await self._sent(self.held[job], by)

    async def _start(
        self, job: str, folder: Path, method: str, arguments: Mapping[str, object], hosts: tuple[str, ...]
    ) -> None:
        import asyncio

        self.until[job] = self.clock() + self.pending
        try:
            connection, said, handed = await asyncio.to_thread(_handshake, self.path, self.wait, job, Path(folder))
        except Refused:
            self.until.pop(job, None)
            raise
        reader, writer = await asyncio.open_unix_connection(sock=connection, limit=job_main.LINE_MOST)
        grant: str | None = None
        try:
            held = self.held[job] = _held(said, handed)
            await asyncio.to_thread(_kept, Path(folder), held)
            grant = await self._opened(job, held.unit, method, arguments, hosts)
            writer.write(job_main.framed({"grant": grant}))
            await writer.drain()
            redeemed = (await self._answer(reader)).get("redeemed") is True
            if grant is not None and not redeemed:
                raise NotStarted("The job did not redeem its grant.")
            held.writer = writer
        except BaseException:
            writer.close()
            answered = self.held.get(job)
            if answered is not None:
                with contextlib.suppress(Exception):
                    await self.stop(answered.unit)
            if grant is not None:
                await self._close(grant)
            raise

    def busy(self) -> bool:
        """True while the job socket's path is missing: its unit stopped, as across the updater's switch."""
        return not os.path.lexists(self.path)

    async def alive(self, job: str) -> bool:
        """True while the job's unit runs the invocation it answered with, the program its stop runs included; for a
        job whose unit never answered, until pending seconds after its start. Its exit record is then written, from
        the file the job handed this service or, after a restart, as lost where the job wrote no outcome."""
        import asyncio

        held = self.held.get(job) or await asyncio.to_thread(_found, self.folder / job)
        if held is None:
            if self.clock() < self.until.get(job, 0):
                return True
            self.until.pop(job, None)
            return False
        self.held[job] = held
        state, invocation = await self.show(held.unit)
        if invocation == held.invocation and state not in ENDED:
            return True
        with contextlib.suppress(OSError, job_main.Refused):
            if held.result is None:
                await asyncio.to_thread(_unkept, self.folder / job)
            else:
                await asyncio.to_thread(_recorded, self.folder / job, held)
        self._forget(job)
        return False

    async def cancel(self, job: str, by: str) -> bool:
        """A stop asked of the job by by: kept for its connection while its start is under way, on its connection, or,
        where the service holds none (it started again since), its unit stopped while it still runs the job's
        invocation; whether it was sent or kept."""
        import asyncio

        if job in self.asked:
            self.asked[job] = self.asked[job] or by
            return True
        held = self.held.get(job)
        if held is None:
            held = await asyncio.to_thread(_found, self.folder / job)
            if held is None:
                return False
            self.held[job] = held
        if held.writer is None or held.writer.is_closing():
            try:
                state, invocation = await self.show(held.unit)
            except (RuntimeError, OSError):
                return False
            return invocation == held.invocation and state not in ENDED and await self.stop(held.unit)
        return await self._sent(held, by)

    @staticmethod
    async def _sent(held: Held, by: str) -> bool:
        assert held.writer is not None
        held.writer.write(job_main.framed({"cancel": one_line(by, job_main.BY_MOST)}))
        try:
            await held.writer.drain()
        except OSError:
            return False
        return True

    async def _opened(
        self, job: str, unit: str, method: str, arguments: Mapping[str, object], hosts: tuple[str, ...]
    ) -> str | None:
        from claude_vm.control.keys.client import Keys

        asked = self.grants(method, arguments)
        if asked is None:
            return None
        given = {"job_id": job, "kind": asked[0], "target": asked[1], "unit": unit}
        keys = await Keys.connect(self.keys)
        try:
            opened = await keys.ask(OPEN, {**given, "hosts": ",".join(hosts)} if hosts else given)
        finally:
            await keys.aclose()
        grant = opened.get("grant")
        if not isinstance(grant, str):
            raise NotStarted("The key holder opened no grant.")
        return grant

    async def _answer(self, reader: asyncio.StreamReader) -> dict[str, object]:
        import asyncio

        try:
            said = await asyncio.wait_for(reader.readuntil(b"\n"), self.wait)
            found = json.loads(said)
        except (asyncio.IncompleteReadError, ConnectionError):
            raise NotStarted("The job's unit ended the connection before it answered.") from None
        except TimeoutError:
            raise NotStarted(f"The job's unit did not answer within {self.wait:g} s.") from None
        except (ValueError, asyncio.LimitOverrunError):
            raise NotStarted("The job's unit answered with no line of its own.") from None
        if not isinstance(found, dict):
            raise NotStarted("The job's unit answered with no line of its own.")
        return found

    async def _close(self, grant: str) -> None:
        from claude_vm.control.keys.client import Keys

        keys = await Keys.connect(self.keys)
        try:
            await keys.ask(CLOSE, {"grant": grant})
        except Refused as refused:
            if refused.code != "grant.unknown":
                raise
        finally:
            await keys.aclose()

    def _forget(self, job: str) -> None:
        held = self.held.pop(job, None)
        self.until.pop(job, None)
        if held is None:
            return
        if held.writer is not None:
            held.writer.close()
        job_main.close_all(handle for handle in (held.result, held.events) if handle is not None)


def _handshake(
    path: str | Path, wait: float, job: str, folder: Path
) -> tuple[socket.socket, dict[str, object], list[int]]:
    where = _folder(folder)
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        connection.set_inheritable(False)
        connection.settimeout(wait)
        try:
            connection.connect(str(path))
        except (FileNotFoundError, ConnectionRefusedError):
            raise Refused(BUSY) from None
        try:
            socket.send_fds(connection, [job_main.framed({"id": job})], [where])
            said, handed = job_main.received(connection, job_main.HANDED)
        except TimeoutError:
            raise NotStarted(f"The job's unit did not answer within {wait:g} s.") from None
        except ConnectionError:
            said, handed = None, list[int]()
        except job_main.Refused:
            raise NotStarted("The job's unit answered with no line of its own.") from None
        if said is None:
            raise NotStarted("The job's unit ended the connection before it answered.")
    except BaseException:
        connection.close()
        raise
    finally:
        os.close(where)
    return connection, said, handed


def _folder(folder: Path) -> int:
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    jobs = os.open(folder.parent, flags)
    try:
        if stat.S_IMODE(os.fstat(jobs).st_mode) != JOBS_MODE:
            raise NotStarted(f"The jobs' folder is not {JOBS_MODE:o}: one job could reach another's.")
        return os.open(folder.name, flags, dir_fd=jobs)
    finally:
        os.close(jobs)


def _held(said: Mapping[str, object], handed: Sequence[int]) -> Held:
    try:
        unit, invocation = said.get("unit"), said.get("invocation")
        if not (isinstance(unit, str) and instance(unit)):
            raise NotStarted("The job's unit answered with no name of an instance of its template.")
        if not (isinstance(invocation, str) and INVOCATION.fullmatch(invocation)):
            raise NotStarted("The job's unit answered with no invocation.")
        if len(handed) != job_main.HANDED or not _regular(handed):
            raise NotStarted("The job's unit handed no files for its result and its events.")
    except BaseException:
        job_main.close_all(handed)
        raise
    return Held(unit, invocation, result=handed[0], events=handed[1])


def _regular(handles: Sequence[int]) -> bool:
    return all(stat.S_ISREG(os.fstat(handle).st_mode) for handle in handles)


def _recorded(folder: Path, held: Held) -> None:
    if held.result is None or held.events is None:
        return
    left = _left(held.result)
    record = job_main.document(folder / runs.RECORD, os.fstat(held.result).st_uid)
    decided = ended(record, None) if left is None else ended(record, left["result"], left["code"], left["status"])
    record["systemd"] = left
    record.setdefault("id", folder.name)
    if decided is not None:
        outcome, why = _closed(record, decided, left)
        events = job_main.Events(os.dup(held.events))
        try:
            events.add("end", None, why, outcome=outcome)
        finally:
            events.close()
    _written(folder, record)


def _unkept(folder: Path) -> None:
    path = folder / runs.RECORD
    record = job_main.document(path, os.getuid(), others=True) or job_main.document(path, os.getuid())
    if "systemd" in record:
        return
    record["systemd"] = None
    record.setdefault("id", folder.name)
    if record.get("outcome") not in runs.OUTCOMES:
        _closed(record, (jobs.LOST, UNKEPT), None)
    _written(folder, record)


def _closed(record: dict[str, object], decided: tuple[str, str], left: Mapping[str, str] | None) -> tuple[str, str]:
    outcome, why = decided
    code, status = (left or {}).get("code"), (left or {}).get("status", "")
    exited = int(status) if code == "exited" and status.isdigit() else None
    record.update(outcome=outcome, why=why, exit=exited, ended=time.time())
    return decided


def _written(folder: Path, record: Mapping[str, object]) -> None:
    where = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        job_main.replace(where, runs.RECORD, json.dumps(record, indent=2) + "\n")
    finally:
        os.close(where)


def _left(result: int) -> dict[str, str] | None:
    try:
        found = json.loads(os.pread(result, job_main.LINE_MOST, 0))
    except (ValueError, RecursionError):
        return None
    said = [found.get(key) if isinstance(found, dict) else None for key in LEFT]
    if not all(isinstance(each, str) for each in said):
        return None
    return dict(zip(LEFT, (one_line(str(each), SAID_MOST) for each in said), strict=True))


def _kept(folder: Path, held: Held) -> None:
    said = json.dumps({"unit": held.unit, "invocation": held.invocation}).encode()
    where = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
        handle = os.open(UNIT, flags, UNIT_MODE, dir_fd=where)
        try:
            os.fchmod(handle, UNIT_MODE)
            os.write(handle, said)
        finally:
            os.close(handle)
    finally:
        os.close(where)


def _found(folder: Path) -> Held | None:
    said = job_main.document(folder / UNIT, os.getuid())
    unit, invocation = said.get("unit"), said.get("invocation")
    if isinstance(unit, str) and instance(unit) and isinstance(invocation, str) and INVOCATION.fullmatch(invocation):
        return Held(unit, invocation)
    return None
