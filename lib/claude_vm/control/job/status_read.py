"""The status read job, names.READ_STATUS (card L14): granted each host's audit token and the probe key alone, its key
in an ssh-agent that is its own child, each host read by a child (cli/status_given.py) whose standard input carries its
settings and token, killed by its session at the deadline, each document written into the job's folder by atomic
replace and said by an event; and the service's side of it: its row, its lock, its grant and its documents (§16.11).
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import signal
import stat
import sys
from collections.abc import Callable, Coroutine, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from claude_vm.control import names
from claude_vm.control.keys import store
from claude_vm.control.service import api, jobs
from claude_vm.fleet import overrides, secrets
from claude_vm.schema import patterns
from claude_vm.text import one_line

if TYPE_CHECKING:
    import asyncio

    from claude_vm.control.job.main import Context
    from claude_vm.control.service.schedule import Scheduler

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
REFUSED_MOST: Final = 400
CHILD: Final = (sys.executable, "-I", "-m", "claude_vm.cli.status_given")
PLAN: Final = jobs.Plan(lambda _given: {RESOURCE: jobs.Mode.EXCLUSIVE}, lambda _given: STAGES)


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


def operation(made: jobs.Jobs) -> api.Operation:
    """names.READ_STATUS as the service serves it: made's job-starting operation under PLAN, taking SETTINGS too."""
    served = made.operation(names.READ_STATUS, None, PLAN)
    return dataclasses.replace(served, own={**served.own, SETTINGS: api.Own("value", _taken, True)})


def _taken(text: str) -> bool:
    try:
        _hosts({SETTINGS: text})
    except Refused:
        return False
    return True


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


async def _read(
    ctx: Context, child: Sequence[str], host: str, settings: Mapping[str, Any], token: str | None, deadline: float
) -> bool:
    import asyncio

    said = {**settings, **({"token": token} if token is not None else {})}
    process = await ctx.start(list(child), piped=True, env={**os.environ, "SSH_AUTH_SOCK": ctx.home + "/" + AGENT})
    assert process.stdin is not None and process.stdout is not None
    stdin, stdout = process.stdin, process.stdout

    refused: list[str] = []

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
                refused.append(one_line(found[REFUSED], REFUSED_MOST))
        await process.wait()
        return end

    try:
        end = await asyncio.wait_for(lines(), deadline)
    except (TimeoutError, OSError, ValueError, asyncio.LimitOverrunError) as error:
        await _ended(process)
        why = f"it took longer than {deadline:g} s" if isinstance(error, TimeoutError) else type(error).__name__
        ctx.emit(NOT_LANDED, None, why, host=host)
        return False
    if end is None or not isinstance(end.get("report"), dict):
        why = refused[-1] if refused else f"its read ended with exit {process.returncode} and no report"
        ctx.emit(NOT_LANDED, None, why, host=host)
        return False
    body = {"format": FORMAT, "host": host, "read_at": end.get("done_at"), "report": end["report"]}
    ctx.write(document(host), json.dumps(body, sort_keys=True))
    ctx.emit(LANDED, None, "", host=host, document=document(host))
    return True


def work(child: Sequence[str] = CHILD) -> Callable[[Context], Coroutine[Any, Any, str]]:
    """The read job's work, each host's read run by child: succeeded once every host's document landed."""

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
        return "succeeded" if all(landed) else "failed"

    return read


async def put(scheduler: Scheduler, given: Mapping[str, object], now: int, period: int = PERIOD) -> bool:
    """The read job's row put where it is missing or its arguments or period changed, due now; else left as it is,
    its due run kept: whether it was put."""
    import functools

    said = json.dumps(dict(given), sort_keys=True, separators=(",", ":"), allow_nan=False)
    found = await scheduler.store.read(functools.partial(_row, ROW))
    if found == (names.READ_STATUS, said, period):
        return False
    await scheduler.put(ROW, names.READ_STATUS, given, due_at=now, period=period)
    return True


def _row(name: str, connection: Any) -> tuple[str, str, int | None] | None:
    row = connection.execute("SELECT operation, arguments, period FROM schedules WHERE name = ?", (name,)).fetchone()
    return None if row is None else (row[0], row[1], row[2])


class Documents:
    """The documents a read job wrote, each read whole as it lands: status --json's report of each host, by the host
    (attention.Documents), from the job's folder under folder."""

    def __init__(self, folder: Path | str = names.JOBS_STATE) -> None:
        self.folder = Path(folder)

    async def read(self, job: str) -> Mapping[str, object]:
        import asyncio

        if not patterns.full("job_id", job):
            return {}
        return await asyncio.to_thread(self._found, self.folder / job)

    def _found(self, folder: Path) -> dict[str, object]:
        try:
            listed = sorted(os.listdir(folder))
        except OSError:
            return {}
        found: dict[str, object] = {}
        for name in listed:
            named = DOCUMENT.fullmatch(name)
            said = _document(folder / name) if named else None
            if named and said is not None and said.get("host") == named.group(1):
                found[named.group(1)] = said["report"]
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
