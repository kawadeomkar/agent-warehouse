"""aw logs at a controller (§16.11): LOGS, the operation of the verb logs. With no job, the jobs its caller may follow,
newest first, LISTED_MOST at most, each with its kind, state, start, end, the device that asked, its command, and a
verb's host and machines read from its stored arguments, those of one MACHINE or HOST alone where given; with a job,
its events from a byte of its events file on, PAGE_MOST bytes at most, whole lines alone, and its state. renewal reads
when GitHub's login ends, or that GitHub refused it, as the newest renewal or check that said so wrote it."""

from __future__ import annotations

import functools
import json
import sqlite3
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.job.verbs import ALONE, HOSTED
from claude_vm.control.service import api, jobs
from claude_vm.schema import check, patterns, printer
from claude_vm.schema.words import VERBS
from claude_vm.text import one_line

if TYPE_CHECKING:
    from claude_vm.control.service.store import Store

LOGS: Final = "logs"
JOB: Final = VERBS[LOGS].words.field if VERBS[LOGS].words else ""
AT: Final = "at"
MACHINE: Final = "machine"
HOST: Final = "host"
LISTED_MOST: Final = 200
RENEWALS_MOST: Final = 8
SIGNIN: Final = "signin"
FAILED: Final = "failed"
PAGE_MOST: Final = 1 << 17
COMMAND_MOST: Final = 400
HERE: Final = "logs.here"
UNKNOWN: Final = "logs.unknown"
REFUSALS: Final[Mapping[str, api.Error]] = {
    HERE: api.Error(api.LIVE, "--follow and --save are the computer's own: a job is followed by job.follow"),
    UNKNOWN: api.Error(api.LIVE, "no job of that ID"),
}


@dataclass(frozen=True)
class Renewal:
    """What a renewal or a check of GitHub's login said of it: when the login ends, as gh wrote it ("" where a renewal
    found it refused), when it was said, and whether it said that GitHub refuses it."""

    expires: str
    said_at: float
    refused: bool = False


def renewal(opened: Store, folder: Path | str = names.JOBS_STATE) -> Callable[[], Awaitable[Renewal | None]]:
    """The last word of opened's names.RENEW_GITHUB jobs on GitHub's login, from their events under folder: the newest
    renewal's (github.RENEWED's expires) or the newest check's, whichever is later, but a check's refusal stands while
    the renewals since name the same end, as none of them had GitHub answer for the login: None where none said any.
    Dates and states alone, never a value."""

    async def newest() -> Renewal | None:
        import asyncio

        renewals, checks = await opened.read(_renewals)
        renewed = await asyncio.to_thread(_renewed, Path(folder), renewals)
        checked = await asyncio.to_thread(_renewed, Path(folder), checks)
        if renewed is None or checked is None:
            return renewed or checked
        stands = checked.refused and checked.expires == renewed.expires
        return checked if stands or checked.said_at > renewed.said_at else renewed

    return newest


def _renewals(connection: sqlite3.Connection) -> tuple[list[str], list[str]]:
    """The last RENEWALS_MOST succeeded and RENEWALS_MOST failed renewals, and as many checks, each newest first."""
    query = (
        "SELECT ended_at, id FROM jobs WHERE kind = ? AND state = ? AND coalesce(json_extract(arguments, ?), 0) = ?"
        " ORDER BY ended_at DESC, id DESC LIMIT ?"
    )

    def newest(check: bool) -> list[str]:
        found = [
            (float(ended or 0), str(job))
            for state in (jobs.SUCCEEDED, FAILED)
            for ended, job in connection.execute(
                query, (names.RENEW_GITHUB, state, "$.check", check, RENEWALS_MOST)
            ).fetchall()
        ]
        return [job for _, job in sorted(found, reverse=True)]

    return newest(False), newest(True)


def _renewed(folder: Path, found: list[str]) -> Renewal | None:
    from claude_vm.control.job import github

    for job in found:
        if not patterns.full("job_id", job):
            continue
        lines = jobs._tail(folder / job, 0, PAGE_MOST).split(b"\n")
        for notice in filter(None, map(jobs._notice, reversed(lines))):
            event = notice.event
            data, said_at = event.get("data"), event.get("time")
            if not isinstance(data, Mapping) or isinstance(said_at, bool) or not isinstance(said_at, (int, float)):
                continue
            expires, signin = data.get("expires"), event.get("kind") == SIGNIN and data.get("provider") == github.ROW
            if signin and data.get("state") == "wanted" and data.get("refused") is True:
                return Renewal(expires if isinstance(expires, str) else "", float(said_at), refused=True)
            said = event.get("kind") == github.RENEWED or (signin and data.get("state") == "works")
            if said and isinstance(expires, str) and github.EXPIRY.fullmatch(expires):
                return Renewal(expires, float(said_at))
    return None


def operation(opened: Store, folder: Path | str = names.JOBS_STATE) -> api.Operation:
    """LOGS over opened's jobs and each job's folder under folder: a job past what its caller may follow is UNKNOWN,
    as job.follow refuses it; a --follow or --save given is HERE."""
    own = {
        AT: api.Own("counted"),
        MACHINE: api.Own("value", functools.partial(patterns.full, "vm_name")),
        HOST: api.Own("value", functools.partial(patterns.full, "current_host")),
    }
    return api.Operation(LOGS, "logs", functools.partial(_answer, opened, Path(folder)), REFUSALS, own)


async def _answer(opened: Store, folder: Path, given: Mapping[str, object], caller: api.Caller) -> object:
    import asyncio

    if given.get("follow") is True or given.get("save") is True:
        raise api.Refused(HERE)
    job = given.get(JOB)
    if job is None:
        return {"jobs": await opened.read(functools.partial(_listed, caller, given))}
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


def _listed(caller: api.Caller, given: Mapping[str, object], connection: sqlite3.Connection) -> list[dict[str, object]]:
    """The jobs caller may follow, newest first, LISTED_MOST at most: a device of kind agent its own alone; of those,
    with MACHINE or HOST given, a verb's alone whose stored arguments name that machine or host, chosen before the
    cap."""
    own = _own(caller, connection)
    if own is False:
        return []
    where, values = _chosen(given)
    if own is not None:
        where, values = ["jobs.device = ?", *where], [own, *values]
    query = (
        "SELECT jobs.id, jobs.kind, jobs.state, jobs.created_at, jobs.ended_at, devices.name, jobs.arguments FROM jobs"
        " LEFT JOIN devices ON devices.id = jobs.device"
    )
    rows = connection.execute(
        f"{query}{' WHERE ' if where else ''}{' AND '.join(where)} ORDER BY jobs.created_at DESC, jobs.id DESC LIMIT ?",
        (*values, LISTED_MOST),
    ).fetchall()
    fields = ("id", "kind", "state", "started", "ended", "device")
    return [
        {**dict(zip(fields, row[:6], strict=True)), "command": _said(row[1], row[6]), **_reached(row[1], row[6])}
        for row in rows
    ]


def _chosen(given: Mapping[str, object]) -> tuple[list[str], list[object]]:
    """The clauses and values that keep a verb's jobs whose arguments name given's MACHINE among their names under the
    one fold (patterns.named_vm), its HOST as theirs (HOSTED, never ALONE), or both: each value held to its pattern by
    its Own, arguments that are no JSON never read."""
    machine, host = given.get(MACHINE), given.get(HOST)
    if not isinstance(machine, str) and not isinstance(host, str):
        return [], []
    verbs = tuple(VERBS)
    where = [f"jobs.kind IN ({', '.join('?' * len(verbs))})"]
    values: list[object] = [*verbs]
    read = "CASE WHEN json_valid(jobs.arguments) THEN jobs.arguments END"
    if isinstance(machine, str):
        named = f"CASE WHEN json_type({read}, '$.names') = 'array' THEN jobs.arguments END"
        folded = "replace(lower(named.value), '_', '-')"
        where.append(
            f"EXISTS (SELECT 1 FROM json_each({named}, '$.names') AS named WHERE named.type = 'text' AND {folded} = ?)"
        )
        values.append(patterns.named_vm(machine))
    if isinstance(host, str):
        where.append(f"json_extract({read}, '$.{HOSTED}') = ? AND json_extract({read}, '$.{HOSTED}') != ?")
        values.extend((host, ALONE))
    return where, values


def _reached(kind: str, arguments: str) -> dict[str, object]:
    """A verb's host (HOSTED, None for listed machines alone: ALONE) and machines (the names its stored arguments hold
    that are a VM's name, in order, COMMAND_MOST characters at most in all, as the command is cut); None and none for
    another kind, or for arguments out of their form."""
    try:
        given = json.loads(arguments) if kind in VERBS else None
    except (ValueError, RecursionError):
        given = None
    if not isinstance(given, dict):
        return {HOST: None, "machines": []}
    host, named = given.get(HOSTED), given.get("names")
    machines: list[str] = []
    left = COMMAND_MOST
    for name in named if isinstance(named, list) else ():
        if not isinstance(name, str) or not patterns.full("vm_name", name):
            continue
        if len(name) > left:
            break
        machines.append(name)
        left -= len(name)
    hosted = isinstance(host, str) and host != ALONE and patterns.full("current_host", host)
    return {HOST: host if hosted else None, "machines": machines}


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
