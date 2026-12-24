"""aw logs at a controller (§16.11): LOGS, the operation of the verb logs. With no job, the jobs its caller may follow,
newest first, LISTED_MOST at most, each with its kind, state, start, end, the device that asked and its command; with a
job, its events from a byte of its events file on, PAGE_MOST bytes at most, whole lines alone, and its state."""

from __future__ import annotations

import functools
import json
import sqlite3
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.service import api, jobs
from claude_vm.schema import check, patterns, printer
from claude_vm.schema.words import VERBS
from claude_vm.text import one_line

if TYPE_CHECKING:
    from claude_vm.control.service.store import Store

LOGS: Final = "logs"
JOB: Final = VERBS[LOGS].words.field if VERBS[LOGS].words else ""
AT: Final = "at"
LISTED_MOST: Final = 200
PAGE_MOST: Final = 1 << 17
COMMAND_MOST: Final = 400
HERE: Final = "logs.here"
UNKNOWN: Final = "logs.unknown"
REFUSALS: Final[Mapping[str, api.Error]] = {
    HERE: api.Error(api.LIVE, "--follow and --save are the computer's own: a job is followed by job.follow"),
    UNKNOWN: api.Error(api.LIVE, "no job of that ID"),
}


def operation(opened: Store, folder: Path | str = names.JOBS_STATE) -> api.Operation:
    """LOGS over opened's jobs and each job's folder under folder: a job past what its caller may follow is UNKNOWN,
    as job.follow refuses it; a --follow or --save given is HERE."""
    own = {AT: api.Own("counted")}
    return api.Operation(LOGS, "logs", functools.partial(_answer, opened, Path(folder)), REFUSALS, own)


async def _answer(opened: Store, folder: Path, given: Mapping[str, object], caller: api.Caller) -> object:
    import asyncio

    if given.get("follow") is True or given.get("save") is True:
        raise api.Refused(HERE)
    job = given.get(JOB)
    if job is None:
        return {"jobs": await opened.read(functools.partial(_listed, caller))}
    if not isinstance(job, str) or not patterns.full("job_id", job):
        raise api.Refused(UNKNOWN)
    found = await opened.read(functools.partial(_one, job, caller))
    if isinstance(found, str):
        raise api.Refused(UNKNOWN if found == jobs.UNKNOWN else found)
    kind, state, started = found
    at = given.get(AT)
    start = at if isinstance(at, int) else 0
    chunk = await asyncio.to_thread(jobs._tail, folder / job, start, PAGE_MOST)
    events, after = _page(chunk, start, await opened.read(functools.partial(jobs._whole, job, caller)))
    return {"id": job, "kind": kind, "state": state, "started": started, "events": events, AT: after}


def _page(chunk: bytes, start: int, whole: bool = False) -> tuple[list[dict[str, object]], int]:
    """The whole lines of chunk, read from start, as events, withheld unless whole (jobs.withheld), and the byte the
    next page starts at: past a page with no newline, so that a line longer than a page is passed over, its rest no
    event's and dropped as any such line is."""
    end = chunk.rfind(b"\n")
    if end < 0:
        return [], start + len(chunk) if len(chunk) >= PAGE_MOST else start
    events: list[dict[str, object]] = []
    for line in chunk[:end].split(b"\n"):
        notice = jobs._notice(line)
        notice = notice if notice is None or whole else jobs.withheld(notice)
        if notice is not None:
            events.append({"seq": notice.seq, "event": dict(notice.event)})
    return events, start + end + 1


def _listed(caller: api.Caller, connection: sqlite3.Connection) -> list[dict[str, object]]:
    """The jobs caller may follow, newest first, LISTED_MOST at most: a device of kind agent its own alone."""
    own = _own(caller, connection)
    if own is False:
        return []
    query = (
        "SELECT jobs.id, jobs.kind, jobs.state, jobs.created_at, jobs.ended_at, devices.name, jobs.arguments FROM jobs"
        " LEFT JOIN devices ON devices.id = jobs.device"
    )
    rows = connection.execute(
        f"{query}{' WHERE jobs.device = ?' if own is not None else ''} ORDER BY jobs.created_at DESC, jobs.id DESC"
        " LIMIT ?",
        (*(() if own is None else (own,)), LISTED_MOST),
    ).fetchall()
    fields = ("id", "kind", "state", "started", "ended", "device")
    return [{**dict(zip(fields, row[:6], strict=True)), "command": _said(row[1], row[6])} for row in rows]


def _own(caller: api.Caller, connection: sqlite3.Connection) -> int | bool | None:
    """The device whose jobs alone caller may list: None for every job, False for none."""
    if caller.device is None:
        return None
    query = "SELECT id, kind = 'agent' FROM devices WHERE name = ? AND revoked_at IS NULL"
    asker = connection.execute(query, (caller.device,)).fetchone()
    if asker is None:
        return False
    return int(asker[0]) if asker[1] else None


def _one(job: str, caller: api.Caller, connection: sqlite3.Connection) -> tuple[str, str, int] | str:
    """job's kind, state and start, or the code that refuses caller it, as job.follow refuses it."""
    refused = jobs._followable(job, caller, connection)
    if refused is not None:
        return refused
    row = connection.execute("SELECT kind, state, created_at FROM jobs WHERE id = ?", (job,)).fetchone()
    return jobs.UNKNOWN if row is None else (str(row[0]), str(row[1]), int(row[2]))


def _said(kind: str, arguments: str) -> str:
    """A job's command as the printer writes it from its arguments, for a kind that is a verb; else its kind."""
    verb = VERBS.get(kind)
    if verb is None:
        return kind
    try:
        given = json.loads(arguments)
    except (ValueError, RecursionError):
        return kind
    fields = {option.field for option in check.options_of(verb)} | ({verb.words.field} if verb.words else set())
    values = {name: value for name, value in given.items() if name in fields} if isinstance(given, dict) else {}
    try:
        return one_line(printer.line(kind, values, refused=True, host_flag=""), COMMAND_MOST)
    except (KeyError, TypeError, ValueError):
        return kind
