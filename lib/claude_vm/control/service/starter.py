"""The service's Starter (jobs.Starter): a job started by a connection to the job socket, the instance of the job's
template unit answering with its unit and invocation, its grant opened for that unit and handed over, and the job alive
while that unit runs that invocation (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.job import main as job_main
from claude_vm.control.job import units
from claude_vm.control.keys.service import CLOSE, OPEN, instance
from claude_vm.control.service.api import Refused
from claude_vm.control.service.jobs import INPUTS

if TYPE_CHECKING:
    import asyncio

UNIT: Final = "unit.json"
UNIT_MODE: Final = 0o640
WAIT: Final = 10
PENDING: Final = units.START + units.STOP
SYSTEMCTL: Final = ("systemctl",)
SHOWN: Final = "--property=ActiveState,InvocationID"
ENDED: Final = ("inactive", "failed")
INVOCATION: Final = re.compile(r"[0-9a-f]{32}")

Grants = Callable[[str, Mapping[str, object]], tuple[str, str] | None]
Show = Callable[[str], Awaitable[tuple[str, str]]]


class NotStarted(Exception):
    """A start that went no further, said in one sentence."""


@dataclass
class Held:
    unit: str
    invocation: str
    writer: asyncio.StreamWriter | None = None


def ungranted(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """No grant, for every job: what Units is given where no kind of job is granted yet."""
    return None


async def shown(unit: str, systemctl: Sequence[str] = SYSTEMCTL, wait: float = WAIT) -> tuple[str, str]:
    """unit's ActiveState and InvocationID as systemctl shows them, which needs no privilege; RuntimeError where it
    does not answer."""
    import asyncio

    process = await asyncio.create_subprocess_exec(
        *systemctl, "show", SHOWN, "--", unit,
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )  # fmt: skip
    try:
        said, _ = await asyncio.wait_for(process.communicate(), wait)
    except TimeoutError:
        process.kill()
        await process.wait()
        raise RuntimeError(f"systemctl show {unit} did not answer within {wait:g} s") from None
    if process.returncode != 0:
        raise RuntimeError(f"systemctl show {unit} ended with exit {process.returncode}")
    found: dict[str, str] = {}
    for line in said.decode(errors="replace").splitlines():
        key, _, value = line.partition("=")
        found[key] = value
    return found.get("ActiveState", ""), found.get("InvocationID", "")


class Units:
    """Jobs started through the job socket at path, each with its folder under folder; grants names a job's grant from
    its method and arguments (its kind and target, or None), keys is the key holder's socket, show reads a unit's state
    and invocation, and a job whose start failed before its unit answered is alive until pending seconds have passed."""

    def __init__(
        self,
        folder: str | Path = names.JOBS_STATE,
        path: str | Path = names.JOB_SOCKET,
        keys: str | Path = names.KEYS_SOCKET,
        grants: Grants = ungranted,
        show: Show = shown,
        wait: float = WAIT,
        pending: float = PENDING,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.folder = Path(folder)
        self.path = path
        self.keys = keys
        self.grants = grants
        self.show = show
        self.wait = wait
        self.pending = pending
        self.clock = clock
        self.held: dict[str, Held] = {}
        self.until: dict[str, float] = {}

    async def start(self, job: str, folder: Path) -> None:
        """The job's unit started and handed its grant; NotStarted, the connection closed, where its unit does not
        answer, answers with no unit's name, or does not redeem the grant opened for it, which is closed then."""
        import asyncio

        self.until[job] = self.clock() + self.pending
        reader, writer = await asyncio.open_unix_connection(str(self.path), limit=job_main.LINE_MOST)
        try:
            writer.write(job_main.framed({"job": job}))
            await writer.drain()
            said = await self._answer(reader)
            unit, invocation = said.get("unit"), said.get("invocation")
            if not (isinstance(unit, str) and instance(unit)):
                raise NotStarted("The job's unit answered with no name of an instance of its template.")
            if not (isinstance(invocation, str) and INVOCATION.fullmatch(invocation)):
                raise NotStarted("The job's unit answered with no invocation.")
            self.held[job] = Held(unit, invocation, writer)
            _kept(Path(folder), self.held[job])
            await self._granted(job, Path(folder), self.held[job], reader)
        except BaseException:
            writer.close()
            if job in self.held:
                self.held[job].writer = None
            raise

    async def alive(self, job: str) -> bool:
        """True while the job's unit runs the invocation it answered with, the program its stop runs included; for a
        job whose unit never answered, until pending seconds after its start."""
        held = self.held.get(job) or _found(self.folder / job)
        if held is None:
            if self.clock() < self.until.get(job, 0):
                return True
            self.until.pop(job, None)
            return False
        self.held[job] = held
        state, invocation = await self.show(held.unit)
        if invocation == held.invocation and state not in ENDED:
            return True
        self._forget(job)
        return False

    async def cancel(self, job: str, by: str) -> bool:
        """A stop asked of the job on its connection, by by: whether it was sent, which it is not where the service
        holds no connection of the job's."""
        held = self.held.get(job)
        if held is None or held.writer is None or held.writer.is_closing():
            return False
        held.writer.write(job_main.framed({"cancel": by}))
        try:
            await held.writer.drain()
        except OSError:
            return False
        return True

    async def _granted(self, job: str, folder: Path, held: Held, reader: asyncio.StreamReader) -> None:
        from claude_vm.control.keys.client import Keys

        assert held.writer is not None
        inputs = job_main.document(folder / INPUTS)
        method, arguments = inputs.get("method"), inputs.get("arguments")
        asked = self.grants(method, arguments) if isinstance(method, str) and isinstance(arguments, dict) else None
        grant: str | None = None
        if asked is not None:
            keys = await Keys.connect(self.keys)
            try:
                opened = await keys.ask(OPEN, {"job_id": job, "kind": asked[0], "target": asked[1], "unit": held.unit})
            finally:
                await keys.aclose()
            named = opened.get("grant")
            grant = named if isinstance(named, str) else None
            if grant is None:
                raise NotStarted("The key holder opened no grant.")
        try:
            held.writer.write(job_main.framed({"grant": grant}))
            await held.writer.drain()
            redeemed = (await self._answer(reader)).get("redeemed") is True
        except BaseException:
            if grant is not None:
                await self._close(grant)
            raise
        if grant is not None and not redeemed:
            await self._close(grant)
            raise NotStarted("The job did not redeem its grant.")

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
        if held is not None and held.writer is not None:
            held.writer.close()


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
    said = job_main.document(folder / UNIT)
    unit, invocation = said.get("unit"), said.get("invocation")
    if isinstance(unit, str) and instance(unit) and isinstance(invocation, str) and INVOCATION.fullmatch(invocation):
        return Held(unit, invocation)
    return None
