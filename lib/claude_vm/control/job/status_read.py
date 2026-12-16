"""The status read job, names.READ_STATUS (cards L14, L14a): granted each host's audit token and the probe key alone,
its key in an ssh-agent that is its own child, each host read by a child (cli/status_given.py) given its settings, token
and the job's control folder, killed by its session at the deadline, each host's document, or its unread line, written
by atomic replace and said by an event; and the service's side: its row, its operation, status's own (SHOWN, L21b).
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import signal
import stat
import sys
import time
from collections.abc import Awaitable, Callable, Coroutine, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from claude_vm.control import names
from claude_vm.control.job import units
from claude_vm.control.keys import store
from claude_vm.control.service import api, jobs
from claude_vm.fleet import overrides, secrets
from claude_vm.schema import patterns
from claude_vm.text import one_line

if TYPE_CHECKING:
    import asyncio
    import sqlite3

    from claude_vm.control.job.main import Context
    from claude_vm.control.service.schedule import Scheduler
    from claude_vm.control.service.store import Store

ROW: Final = names.READ_STATUS
PERIOD: Final = 900
WATCHED: Final = 60
RESOURCE: Final = "status"
TARGET: Final = "status"
STAGES: Final = ("read",)
LISTED: Final = overrides.ADOPTED
DEADLINE: Final = 120.0
DEADLINE_MOST: Final = 600.0
AGENT: Final = "agent"
SSH_AGENT: Final = "ssh-agent"
SSH_ADD: Final = "ssh-add"
LISTEN_STEP: Final = 0.02
LISTEN_MOST: Final = 5.0
LANDED: Final = "status.landed"
NOT_LANDED: Final = "status.unread"
FORMAT: Final = 1
SETTINGS: Final = "settings"
SETTINGS_MOST: Final = 1 << 22
DOCUMENT: Final = re.compile(r"status-([a-z0-9][a-z0-9-]{0,30})\.json")
DOCUMENT_MOST: Final = 1 << 24
REFUSED: Final = "refused"
COMMAND: Final = "command"
REFUSED_MOST: Final = 400
JOB_CONTROL: Final = "control"
SHELL: Final = "/bin/sh"  # §16.11
JOB_CONTROL_REFUSED: Final = "control_refused"
UNREAD: Final = "unread"
PROXMOX: Final = "proxmox"
CHILD: Final = (sys.executable, "-I", "-m", "claude_vm.cli.status_given")
PLAN: Final = jobs.Plan(lambda _given: {RESOURCE: jobs.Mode.EXCLUSIVE}, lambda _given: STAGES)
SHOWN: Final = "status"
LOOKBACK: Final = 8
SHOWN_MOST: Final = 1 << 19
ANSWER_MOST: Final = 1 << 20
UNSET: Final = "status.set"
SHOWN_REFUSALS: Final[Mapping[str, api.Error]] = {
    UNSET: api.Error(api.LIVE, "status at a controller is its read job's documents, which a run's --set never changes"),
}
UNSENT: Final = "not sent: its document is past the {most} bytes the controller's answer holds for a host"

Fresh = Callable[[], Awaitable[Mapping[str, Mapping[str, object]]]]


class Refused(Exception):
    """A read job's arguments that are not what it takes, in one sentence."""


def document(host: str) -> str:
    """The name of host's document in a read job's folder."""
    return f"status-{host}.json"


def grant(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """The grant a job of method is opened (starter.Units' grants): a read job's kind, whatever its arguments."""
    return (names.READ_STATUS, TARGET) if method == names.READ_STATUS else None


def arguments(hosts: Mapping[str, Mapping[str, object]], deadline: float = DEADLINE) -> dict[str, str]:
    """A read job's arguments: SETTINGS, one JSON text of each host's settings (cli/status_given.py's settings), by the
    host, and its deadline, the one argument its operation takes of its own."""
    said = {"hosts": {host: dict(given) for host, given in hosts.items()}, "deadline": deadline}
    return {SETTINGS: json.dumps(said, sort_keys=True, separators=(",", ":"), allow_nan=False)}


def operation(made: jobs.Jobs, fresh: Fresh, deadline: float = DEADLINE) -> api.Operation:
    """names.READ_STATUS as the service serves it: made's job-starting operation under PLAN, each read it starts, the
    scheduler's row's or an asker's, given SETTINGS of each host's settings as fresh works them out at that ask, never
    a row's or an asker's."""
    served = made.operation(names.READ_STATUS, None, PLAN)

    async def asked(given: Mapping[str, object], caller: api.Caller) -> object:
        if given.get(jobs.VALIDATE_ONLY) is True:
            return await served.handler(given, caller)
        return await served.handler({**given, **arguments(await fresh(), deadline)}, caller)

    return dataclasses.replace(served, handler=asked)


def _hosts(given: Mapping[str, object]) -> tuple[dict[str, Mapping[str, Any]], float]:
    text = given.get(SETTINGS)
    try:
        said = json.loads(text) if isinstance(text, str) and len(text) <= SETTINGS_MOST else None
    except (ValueError, RecursionError):
        said = None
    if not isinstance(said, dict):
        raise Refused("A read job is given its settings as one JSON object.")
    hosts, deadline = said.get("hosts"), said.get("deadline", DEADLINE)
    if not isinstance(hosts, dict) or not hosts:
        raise Refused("A read job is given each host's settings.")
    for host, settings in hosts.items():
        if not (host == LISTED or patterns.full("current_host", host)) or not isinstance(settings, dict):
            raise Refused("A read job's host is a host's name, its settings an object.")
    if isinstance(deadline, bool) or not isinstance(deadline, (int, float)) or not 0 < deadline <= DEADLINE_MOST:
        raise Refused(f"A read job's deadline is a number of seconds, {DEADLINE_MOST:g} at most.")
    return hosts, float(deadline)


async def _listening(path: str, agent: asyncio.subprocess.Process) -> None:
    import asyncio

    for _ in range(int(LISTEN_MOST / LISTEN_STEP)):
        if os.path.exists(path):
            return
        if agent.returncode is not None:
            break
        await asyncio.sleep(LISTEN_STEP)
    raise Refused("The read job's ssh-agent did not listen.")


def _killed(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            return


async def _ended(process: asyncio.subprocess.Process) -> None:
    _killed(process)
    await process.wait()


def unread(text: str, command: str = "") -> dict[str, object]:
    """A host's report in status --json's shape where it was not read: its one unread line about its Proxmox host, as
    status says one whose API did not answer, with command, the one that reads it instead where there is one."""
    item = {"level": UNREAD, "vm": PROXMOX, "source": "status", "subject": PROXMOX, "text": text, "command": command}
    counts = {"unread": 1, "problem": 0, "todo": 0}
    return {"exit": 2, "proxmox": {UNREAD: text}, "vms": [], "attention": [item], "counts": counts}


def _control(ctx: Context, settings: Mapping[str, Any]) -> dict[str, str]:
    """What the child is given for its host's hop, where its settings hold one: the job's control folder
    (Context.control, made the job's alone), or why it has none."""
    from claude_vm.control.job import main

    hop = settings.get("hop")
    if not isinstance(hop, Mapping) or not hop:
        return {}
    try:
        path = ctx.control(str(hop.get("user") or ""), int(hop.get("port") or units.SSH_PORT))
    except (main.Refused, TypeError, ValueError) as error:
        return {JOB_CONTROL: "", JOB_CONTROL_REFUSED: one_line(str(error), REFUSED_MOST)}
    return {JOB_CONTROL: os.path.dirname(path)}


def _unread(ctx: Context, host: str, why: str, command: str = "") -> bool:
    body = {"format": FORMAT, "host": host, "read_at": None, "report": unread(why, command)}
    ctx.write(document(host), json.dumps(body, sort_keys=True))
    ctx.emit(NOT_LANDED, None, why, host=host, document=document(host), command=command)
    return False


async def _read(
    ctx: Context, child: Sequence[str], host: str, settings: Mapping[str, Any], token: str | None, deadline: float
) -> bool:
    import asyncio

    said = {**settings, **({"token": token} if token is not None else {}), **_control(ctx, settings)}
    env = {**os.environ, "SSH_AUTH_SOCK": ctx.home + "/" + AGENT, "SHELL": SHELL}
    process = await ctx.start(list(child), piped=True, env=env)
    assert process.stdin is not None and process.stdout is not None
    stdin, stdout = process.stdin, process.stdout

    refused: list[tuple[str, str]] = []

    async def lines() -> dict[str, Any] | None:
        stdin.write(json.dumps(said).encode())
        await stdin.drain()
        stdin.close()
        end = None
        while line := await stdout.readline():
            try:
                found = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if isinstance(found, dict) and isinstance(found.get("end"), dict):
                end = found["end"]
            elif isinstance(found, dict) and isinstance(found.get(REFUSED), str):
                command = found.get(COMMAND)
                named = one_line(command, REFUSED_MOST) if isinstance(command, str) else ""
                refused.append((one_line(found[REFUSED], REFUSED_MOST), named))
        await process.wait()
        return end

    try:
        end = await asyncio.wait_for(lines(), deadline)
    except (TimeoutError, OSError, ValueError, asyncio.LimitOverrunError) as error:
        await _ended(process)
        why = f"it took longer than {deadline:g} s" if isinstance(error, TimeoutError) else type(error).__name__
        return _unread(ctx, host, f"not read: {why}")
    if end is None or not isinstance(end.get("report"), dict):
        if refused:
            return _unread(ctx, host, *refused[-1])
        return _unread(ctx, host, f"not read: its read ended with exit {process.returncode} and no report")
    body = {"format": FORMAT, "host": host, "read_at": end.get("done_at"), "report": end["report"]}
    ctx.write(document(host), json.dumps(body, sort_keys=True))
    ctx.emit(LANDED, None, "", host=host, document=document(host))
    return True


def work(child: Sequence[str] = CHILD) -> Callable[[Context], Coroutine[Any, Any, str]]:
    """The read job's work, each host's read run by child: succeeded where at least one host's read landed, a host not
    read its unread line; failed where none did."""

    async def read(ctx: Context) -> str:
        import asyncio

        hosts, deadline = _hosts(ctx.arguments)
        key = await ctx.secret(store.PROBE_KEY)
        tokens = {host: await ctx.secret(f"{store.AUDIT_TOKEN}{secrets.AT}{host}") for host in hosts if host != LISTED}
        socket = os.path.join(ctx.home, AGENT)
        agent = await ctx.start([SSH_AGENT, "-D", "-a", socket])
        try:
            await _listening(socket, agent)
            added = await ctx.start([SSH_ADD, "-q", "-"], piped=True, env={**os.environ, "SSH_AUTH_SOCK": socket})
            await asyncio.wait_for(added.communicate(key.reveal().encode()), LISTEN_MOST)
            if added.returncode != 0:
                raise Refused("The read job's ssh-agent did not take its key.")
            reads = (
                _read(ctx, child, host, settings, None if host == LISTED else tokens[host].reveal(), deadline)
                for host, settings in hosts.items()
            )
            landed = await asyncio.gather(*reads)
        finally:
            await _ended(agent)
            if os.path.lexists(socket):
                os.unlink(socket)
        return "succeeded" if any(landed) else "failed"

    return read


async def put(scheduler: Scheduler, now: int, period: int = PERIOD) -> bool:
    """The read job's row, of no arguments (its operation works the settings out at each run), put through the
    scheduler's keep where it is missing or its period changed, due now; else left as it is, its due run kept: whether
    it was put."""
    return await scheduler.keep(ROW, names.READ_STATUS, {}, due_at=now, period=period)


class Documents:
    """The documents a read job wrote, each read whole as it lands: status --json's report of each host, by the host
    (attention.Documents), from the job's folder under folder."""

    def __init__(self, folder: Path | str = names.JOBS_STATE) -> None:
        self.folder = Path(folder)

    async def read(self, job: str) -> Mapping[str, object]:
        import asyncio

        if not patterns.full("job_id", job):
            return {}
        found = await asyncio.to_thread(_bodies, self.folder / job)
        return {host: body["report"] for host, body in found.items()}

    async def shown(self, reads: Sequence[tuple[str, int]], now: float) -> dict[str, object]:
        """What SHOWN answers from reads, the read jobs that succeeded, newest first, with when each ended: each host of
        the newest's, its newest document that landed a read among them, else the newest's unread line, with the job
        that wrote it and when it was read (the report's now, else that job's end); the newest job's ID and now."""
        import asyncio

        return await asyncio.to_thread(self._shown, reads, now)

    def _shown(self, reads: Sequence[tuple[str, int]], now: float) -> dict[str, object]:
        hosts: dict[str, dict[str, object]] = {}
        landed: set[str] = set()
        for index, (job, ended) in enumerate(reads):
            found = _bodies(self.folder / job) if patterns.full("job_id", job) else {}
            for host, body in found.items():
                read = body.get("read_at") is not None
                if host in landed or (index and (host not in hosts or not read)):
                    continue
                at = body["report"].get("now")
                when = at if read and isinstance(at, (int, float)) and not isinstance(at, bool) else ended
                hosts[host] = {"read_job": job, "read_at": when, "report": body["report"]}
                if read:
                    landed.add(host)
        return {"now": now, "read_job": reads[0][0] if reads else None, "hosts": _sized(hosts)}


def _sized(hosts: dict[str, dict[str, object]]) -> dict[str, dict[str, object]]:
    """hosts, each report past SHOWN_MOST bytes, or past what is left of ANSWER_MOST, given as its unread line."""
    left = ANSWER_MOST
    for host in sorted(hosts):
        size = len(json.dumps(hosts[host]["report"], separators=(",", ":")))
        if size > min(SHOWN_MOST, left):
            hosts[host] = {**hosts[host], "report": unread(UNSENT.format(most=SHOWN_MOST))}
            continue
        left -= size
    return hosts


def shown(opened: Store, documents: Documents, clock: Callable[[], float] = time.time) -> api.Operation:
    """SHOWN, the operation of the verb status at a controller: Documents.shown of the LOOKBACK newest read jobs that
    succeeded, read as they stand at the ask, starting no read and writing nothing; a --set refused UNSET."""

    async def answer(given: Mapping[str, object], caller: api.Caller) -> object:
        if given.get("set"):
            raise api.Refused(UNSET)
        reads = await opened.read(_reads)
        return await documents.shown(reads, clock())

    return api.Operation(SHOWN, "status", answer, SHOWN_REFUSALS)


def _reads(connection: sqlite3.Connection) -> list[tuple[str, int]]:
    query = "SELECT id, ended_at FROM jobs WHERE kind = ? AND state = 'succeeded' ORDER BY ended_at DESC, id DESC"
    found = connection.execute(f"{query} LIMIT ?", (names.READ_STATUS, LOOKBACK)).fetchall()
    return [(str(job), int(ended or 0)) for job, ended in found]


def _bodies(folder: Path) -> dict[str, dict[str, Any]]:
    """Each whole document in folder that names its own host, by the host."""
    try:
        listed = sorted(os.listdir(folder))
    except OSError:
        return {}
    found: dict[str, dict[str, Any]] = {}
    for name in listed:
        named = DOCUMENT.fullmatch(name)
        said = _document(folder / name) if named else None
        if named and said is not None and said.get("host") == named.group(1):
            found[named.group(1)] = said
    return found


def _document(path: Path) -> dict[str, Any] | None:
    try:
        handle = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return None
    with os.fdopen(handle, "rb") as stream:
        if not stat.S_ISREG(os.fstat(handle).st_mode):
            return None
        said = stream.read(DOCUMENT_MOST + 1)
    try:
        found = json.loads(said) if len(said) <= DOCUMENT_MOST else None
    except (ValueError, RecursionError):
        return None
    if not isinstance(found, dict) or found.get("format") != FORMAT or not isinstance(found.get("report"), dict):
        return None
    return found
