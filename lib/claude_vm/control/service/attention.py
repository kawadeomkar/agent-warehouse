"""The attention list: what waits for a person, derived each time it is asked from the newest succeeded status read
job's documents, the events of the newest image build job of each host a row still names and of the newest export, and
the store, and never kept as text; a person's dismissal is a mark by the item's kind and machine, which is forgotten
once its item is gone (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import functools
import hashlib
import json
import re
import sqlite3
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Final, Protocol

from claude_vm.control import names, restore
from claude_vm.control.job import backup, images
from claude_vm.control.names import Role
from claude_vm.control.service import approvals, jobs, schedule, titles
from claude_vm.schema import patterns, printer
from claude_vm.schema.words import VERBS, Line
from claude_vm.text import one_line

if TYPE_CHECKING:
    from claude_vm.control.service import api
    from claude_vm.control.service.store import Store

LEVELS: Final = ("unread", "problem", "todo")
FIELDS: Final = ("level", "vm", "source", "subject", "text", "command")
NAMED: Final = frozenset({"vm", "subject"})
FIELD_LIMIT: Final = 120
LINE_LIMIT: Final = 400
SEALED: Final = "sealed"
UNREAD: Final = "seal.unread"
LIMITED: Final = "keys.limited"
COPIED: Final = "passkey.copied"
BROKEN: Final = "audit.broken"
LARGE: Final = "store.large"
REVIEW: Final = "devices.review"
RELEASED: Final = "retire.released"
# §16.11
MADE: Final = "template.made"
JOBS: Final = "jobs"
CONTROLLER: Final = "controller"
STATUS: Final = "status"
SOURCE: Final = Role.SERVICE.value
FAILED: Final = ("failed", "lost")
BROKEN_SAID: Final = (
    "the audit trail's last break is at row {seq}: a row was changed or removed outside the service, and each export"
    " holds the trail as it is"
)
LARGE_SAID: Final = "the service's store is {size} MiB, and an export carries {most} MiB of it: past that none is made"
REVIEW_SAID: Final = (
    "the controller was rebuilt from an export: every device came back as it was then, so each is answered for the"
    " review alone (the page's Devices, a revoke, a passkey's removal) until the computer that rebuilt it ends it with"
    " {reviewed}"
)
REVIEWED: Final = Line("control", {"word": "reviewed"}, host_flag="")
RELEASED_SAID: Final = (
    "the controller's store was released to {device} by the hand-back of {holder}'s retire, which is under way: it"
    " starts no job but that retire's own and an export, and takes no secret, until {holder} finishes the retire, or"
    " gives it up with {give_up}, which holds it for the re-key the release owes"
)
REKEY_SAID: Final = (
    "the controller's store was released to {device} by a retire's hand-back, and the retire was given up: it is held"
    " for its re-key by {rekey}, starting no job but an export (the retire's own jobs among those refused) and taking"
    " no secret, until {rekey} runs {rekeyed} and a person approves it; a controller rebuilt from an export after the"
    " release is re-keyed already, and {rekey}'s {give_up} alone lifts its hold"
)
REVOKED_SAID: Final = (
    "the controller's store was released to {device} by a retire's hand-back, and {rekey}, which held it for the"
    " re-key the release owes, was revoked: it starts no job but an export and takes no secret until another computer"
    " of the fleet runs {rekeyed} and a person approves it, and then {lift} lifts the hold at a person's approval"
)
UNHELD_SAID: Final = (
    "the controller's store was released to {device} by a retire's hand-back, and no computer holds it now for that"
    " retire or a re-key"
)
GIVE_UP: Final = Line("control", {"retire": True, "give_up": True}, host_flag="")
REKEYED: Final = Line("control", {"word": "rekey"}, host_flag="")
SEALED_SAID: Final = (
    "the controller is sealed: nothing scheduled runs and no job is given a secret until the store is unlocked"
)
UNREAD_SAID: Final = "the controller cannot tell whether its store is sealed: the key holder did not answer"
LIMITED_SAID: Final = (
    "the key holder failed its last starts, and systemd starts it no more: as root on the control VM, journalctl -u"
    f" {names.KEYS_UNIT} says why, and where its machine slot does not open, the guide's \"The machine slot's way out\""
    " says what to do"
)
COPIED_SAID: Final = (
    "passkey {passkey} of {device} signed with a counter that did not rise: two approvals sent out of order or a "
    "restored key do that, and so does a copy: where neither of the first is so, revoke it and enrol a new one"
)
_DIGITS: Final = re.compile(r"[0-9]+")
_LOGS: Final = VERBS["logs"]
_ENDED: Final = (
    f"SELECT id, kind, state, device, request_id FROM jobs WHERE state IN ({', '.join('?' * (1 + len(FAILED)))}) "
    "ORDER BY coalesce(ended_at, created_at), created_at, id"
)
_EXPORTED: Final = (
    "SELECT id FROM jobs WHERE kind = ? AND state = ? ORDER BY coalesce(ended_at, created_at) DESC, id DESC LIMIT 1"
)
_BUILT: Final = (
    "SELECT id, request_id FROM jobs AS j WHERE kind = ? AND state IN (?, ?) "
    "AND NOT EXISTS (SELECT 1 FROM jobs AS n "
    "WHERE n.kind = j.kind AND n.arguments = j.arguments AND n.state IN (?, ?) "
    "AND (coalesce(n.ended_at, n.created_at), n.created_at, n.id) "
    "> (coalesce(j.ended_at, j.created_at), j.created_at, j.id)) "
    "ORDER BY id"
)
_COPIED: Final = (
    "SELECT DISTINCT audit.subject, devices.name FROM audit "
    "JOIN passkeys ON audit.subject = ? || lower(hex(passkeys.id)) JOIN devices ON devices.id = passkeys.device "
    "WHERE audit.outcome = ? AND passkeys.revoked_at IS NULL ORDER BY audit.subject"
)


Said = Callable[[str], Awaitable[Sequence[Mapping[str, object]]]]
Act = Callable[["api.Caller", str, str, str | None], Awaitable[None]]


class Documents(Protocol):
    """The documents a status read job wrote: status --json's report of each host the job read, by the host."""

    async def read(self, job: str) -> Mapping[str, object]: ...


@dataclass(frozen=True)
class Item:
    """An item of the list: its kind and what it is of (a machine, or a job by its ID), which a dismissal's mark is kept
    by; its line, an item of status's attention as status prints it; when a person dismissed it, if one did; a repair's
    build job (job) and when a computer made that repair since (made_at, card L82)."""

    kind: str
    machine: str
    line: Mapping[str, str | None]
    dismissed_at: int | None = None
    job: str = ""
    made_at: int | None = None


def _now() -> int:
    return int(time.time())


def copied_from(connection: sqlite3.Connection) -> int | None:
    """The oldest row of the trail a passkey.copied item reads, its passkey still standing (_COPIED): the trail is never
    folded past it while the item stands; None where none is."""
    found = connection.execute(
        "SELECT min(audit.seq) FROM audit JOIN passkeys ON audit.subject = ? || lower(hex(passkeys.id)) "
        "WHERE audit.outcome = ? AND passkeys.revoked_at IS NULL",
        (approvals.PASSKEY, approvals.COUNTER),
    ).fetchone()[0]
    return None if found is None else int(found)


def newest_read(connection: sqlite3.Connection) -> tuple[str, int] | None:
    """The status read job that ended last of those that succeeded, and when it ended; None where none has."""
    found = read_jobs(connection)
    return None if not found else (found[0][0], found[0][1])


def read_jobs(
    connection: sqlite3.Connection, state: str = "succeeded", most: int = 1, after: int | None = None
) -> list[tuple[str, int, str]]:
    """The status read jobs in state, the last ended first, at most most of them, each ended after after where it is
    given: each one's ID, its end and its arguments."""
    since = "" if after is None else " AND ended_at > ?"
    query = (
        f"SELECT id, ended_at, arguments FROM jobs WHERE kind = ? AND state = ?{since} ORDER BY ended_at DESC, id DESC"
    )
    given = (names.READ_STATUS, state, *(() if after is None else (after,)), most)
    return [
        (str(job), int(ended or 0), str(said)) for job, ended, said in connection.execute(f"{query} LIMIT ?", given)
    ]


def line(level: str, text: str, command: str = "") -> dict[str, str | None]:
    """An item's line in status's shape, the service's own: of no VM and no subject."""
    return {"level": level, "vm": None, "source": SOURCE, "subject": None, "text": text, "command": command}


def documented(documents: Mapping[str, object]) -> list[Item]:
    """The items of each host's document, each line as status said it, each string one line at status's limits; an
    item not of status's shape is passed over."""
    items: list[Item] = []
    for host in sorted(documents):
        report = documents[host]
        said = report.get("attention") if isinstance(report, Mapping) else None
        for one in said if isinstance(said, list) else []:
            kept = _kept(one)
            if kept is not None:
                items.append(Item(_kind(host, kept), kept["subject"] or "", kept))
    return items


def _released(device: str, holder: str | None, rekey: str | None, revoked: bool = False) -> str:
    """The release's item by state (review 710's L3): a re-key owed (or a rebuilt controller's hold), by a computer
    since revoked (review 717's L3), a retire under way, or neither."""
    filled = {"device": device, "holder": holder, "rekey": rekey, "give_up": GIVE_UP, "rekeyed": REKEYED}
    filled["lift"] = Line("control", {"lift": holder or rekey}, host_flag="")
    owed = REVOKED_SAID if revoked else REKEY_SAID
    shown = owed if rekey is not None else RELEASED_SAID if holder is not None else UNHELD_SAID
    return printer.said(shown, filled)


def _holds(
    connection: sqlite3.Connection,
) -> tuple[tuple[str, str | None] | None, str | None, str | None, bool]:
    rekey = jobs.rekeying(connection)
    return jobs.release(connection), jobs.holder(connection), rekey, jobs.revoked(connection, rekey)


def stored(
    sealed: bool | None,
    ended: Sequence[tuple[str, str, str]],
    copied: Sequence[tuple[str, str]] = (),
    size: int = 0,
    review: bool = False,
    limited: bool = False,
    released: tuple[str, str | None, str | None, bool] | None = None,
) -> list[Item]:
    """The items the store and the seal say: the controller sealed, or its seal unread (None; the key holder's start
    limit where limited), each job of ended (ID, title, state) failed or lost, with its log's command, each passkey of
    copied (audit subject, device) standing whose counter did not rise, the store's size from half an export's bound,
    the review an import owes, and a release (device, holder, re-key's computer, whether that is revoked)."""
    from claude_vm.fleet import export

    items = [Item(SEALED, CONTROLLER, line("problem", SEALED_SAID))] if sealed else []
    said = printer.said(REVIEW_SAID, {"reviewed": REVIEWED})
    items += [Item(REVIEW, CONTROLLER, line("problem", said))] if review else []
    if released is not None:
        items.append(Item(RELEASED, CONTROLLER, line("problem", _released(*released))))
    if 2 * size >= export.MOST_STORE:
        said = LARGE_SAID.format(size=size >> 20, most=export.MOST_STORE >> 20)
        items.append(Item(LARGE, CONTROLLER, line("problem", said)))
    unread = (LIMITED, LIMITED_SAID) if limited else (UNREAD, UNREAD_SAID)
    items += [Item(unread[0], CONTROLLER, line("problem", unread[1]))] if sealed is None else []
    for job, title, state in ended:
        said = f"{state.capitalize()}: {title}"
        items.append(Item(f"{JOBS}.{state}", job, line("problem", said, _logs(job))))
    for passkey, device in copied:
        said = COPIED_SAID.format(passkey=passkey.removeprefix(approvals.PASSKEY)[:16], device=device)
        items.append(Item(COPIED, passkey, line("problem", said)))
    return items


def repairs(events: Sequence[Mapping[str, object]]) -> list[Item]:
    """The items of an image build job's events: each host whose base template waits for a computer's repair
    (images.REPAIR), with its sentence and the command that repairs it, each string one line at status's limits."""
    items: list[Item] = []
    for event in events:
        data, host, text = event.get("data"), event.get("machine"), event.get("text")
        command = data.get("command") if isinstance(data, Mapping) else None
        if event.get("kind") != images.REPAIR or not isinstance(host, str) or not host:
            continue
        kept = _kept(line("todo", text, command)) if isinstance(text, str) and isinstance(command, str) else None
        if kept is not None:
            items.append(Item(images.REPAIR, host, kept))
    return items


def broken(events: Sequence[Mapping[str, object]]) -> list[Item]:
    """The item of an export job's events where the audit trail it exported breaks (backup.BROKEN): one, by the last
    row it breaks at, so that a dismissal holds for each export after that finds the same last break, and a row changed
    after it is an item of its own."""
    for event in events:
        data = event.get("data")
        seq = data.get("seq") if isinstance(data, Mapping) else None
        if event.get("kind") == backup.BROKEN and isinstance(seq, int) and not isinstance(seq, bool):
            return [Item(BROKEN, str(seq), line("problem", BROKEN_SAID.format(seq=seq)))]
    return []


def failures(ended: Sequence[tuple[str, str, str, int | None, str]]) -> list[tuple[str, str, str]]:
    """Of the jobs that ended succeeded, failed or lost, in the order they ended, the newest of each row that started
    one, or of each kind where none did, where that job failed or was lost: its ID, kind and state."""
    newest: dict[tuple[str, str], tuple[int, str, str, str]] = {}
    for at, (job, kind, state, device, request) in enumerate(ended):
        row = schedule.row_of(request) if device is None else None
        newest[("row", row) if row is not None else ("kind", kind)] = (at, job, kind, state)
    return [(job, kind, state) for _, job, kind, state in sorted(newest.values()) if state in FAILED]


def _logs(job: str) -> str:
    words = _LOGS.words
    if words is None or words.pattern is None or not patterns.full(words.pattern, job):
        return ""
    return printer.as_aw(Line(_LOGS.name, {words.field: job}))


class Attention:
    """The list over store, the documents of its newest status read job (documents), whether the store is sealed
    (sealed), and the events of the newest image build job that ended of each host a row still names, whose failure
    too is listed only while that row is, and of the newest export that succeeded (said, where given); clock is the
    time a dismissal is marked at."""

    def __init__(
        self,
        store: Store,
        documents: Documents,
        sealed: schedule.Sealed,
        clock: Callable[[], int] = _now,
        said: Said | None = None,
        limited: Callable[[], Awaitable[bool]] | None = None,
        act: Act | None = None,
    ) -> None:
        self.store = store
        self.documents = documents
        self.sealed = sealed
        self.clock = clock
        self.said = said
        self.limited = limited
        self.act = act

    async def items(self) -> list[Item]:
        """Every item now, ranked by level as status ranks them, each with its dismissal, a repair with its build and
        made mark, where it has one."""
        newest, ended, copied, marks, built, exported, size, review = await self.store.read(_known)
        sealed = await self._sealed()
        limited = sealed is None and await self._limited()
        said = await self.documents.read(newest[0]) if newest is not None else {}
        events = self.said
        repaired = [replace(item, job=job) for job in built for item in repairs(await events(job))] if events else []
        breaks = broken(await self.said(exported)) if self.said is not None and exported is not None else []
        release, holder, rekey, revoked = await self.store.read(_holds)
        released = None if release is None else (release[0], holder, rekey, revoked)
        listed = [*stored(sealed, ended, copied, size, review is not None, limited, released), *documented(said)]
        listed += [*repaired, *breaks]
        items = sorted(listed, key=lambda item: LEVELS.index(item.line["level"]))
        return [_marked(item, marks.get((item.kind, item.machine)), marks.get(_made(item))) for item in items]

    async def _sealed(self) -> bool | None:
        try:
            return bool(await self.sealed())
        except Exception:
            return None

    async def _limited(self) -> bool:
        try:
            return self.limited is not None and await self.limited()
        except Exception:
            return False

    async def dismiss(self, kind: str, machine: str) -> bool:
        """The item of kind and machine marked dismissed, where it is on the list now: whether it is."""
        if not any((item.kind, item.machine) == (kind, machine) for item in await self.items()):
            return False
        await self.store.write(functools.partial(_dismissed, kind, machine, self.clock()))
        return True

    async def made(self, host: str, caller: api.Caller | None = None) -> bool:
        """host's repair listed now (images.REPAIR) marked made at caller's computer (card L82), until a newer build
        lists it, its act audited by act (MADE, naming host): whether one is."""
        found = [_made(item) for item in await self.items() if (item.kind, item.machine) == (images.REPAIR, host)]
        for kind, machine in [each for each in found if each[0]]:
            await self.store.write(functools.partial(_dismissed, kind, machine, self.clock()))
        if any(each[0] for each in found) and self.act is not None and caller is not None:
            await self.act(caller, names.DEPLOY, MADE, host)
        return any(each[0] for each in found)

    async def forget(self) -> int:
        """Each mark whose item is gone, its cause with it, removed, so that it comes back undismissed, and each made
        mark of a build no longer the newest: how many."""
        listed = await self.items()
        present = sorted({(item.kind, item.machine) for item in listed} | {_made(item) for item in listed})
        return await self.store.write(functools.partial(_forgotten, present))


def _marked(item: Item, dismissed: int | None, made: int | None) -> Item:
    """item with its dismissal and made mark, a repair made since its build read as dismissed then (card L82)."""
    return replace(item, dismissed_at=dismissed if dismissed is not None else made, made_at=made)


def _made(item: Item) -> tuple[str, str]:
    """The mark (MADE) of item's repair made since its build: ("", "") for an item of no build."""
    return (MADE, f"{item.machine} {item.job}") if item.kind == images.REPAIR and item.job else ("", "")


def _kept(one: object) -> dict[str, str | None] | None:
    if not isinstance(one, Mapping) or one.get("level") not in LEVELS:
        return None
    kept: dict[str, str | None] = {}
    for field in FIELDS:
        value = one.get(field)
        if isinstance(value, str):
            kept[field] = one_line(value, LINE_LIMIT if field == "command" else FIELD_LIMIT)
        elif field in NAMED and value is None:
            kept[field] = None
        else:
            return None
    return kept


def _kind(host: str, kept: Mapping[str, str | None]) -> str:
    shape = [host, kept["source"], kept["level"], _DIGITS.sub("#", kept["text"] or "")]
    return f"{STATUS}:" + hashlib.sha256(json.dumps(shape).encode()).hexdigest()[:16]


def _known(
    connection: sqlite3.Connection,
) -> tuple[
    tuple[str, int] | None,
    list[tuple[str, str, str]],
    list[tuple[str, str]],
    dict[tuple[str, str], int],
    list[str],
    str | None,
    int,
    str | None,
]:
    rows = schedule.named(connection)
    every = connection.execute(_ENDED, (schedule.SUCCEEDED, *FAILED)).fetchall()
    failed = failures([job for job in every if job[1] != names.BUILD_IMAGES or _rowed(job[4], rows)])
    given = "SELECT arguments FROM jobs WHERE id = ?"
    ended = [
        (job, titles.stored(kind, str(connection.execute(given, (job,)).fetchone()[0])), state)
        for job, kind, state in failed
    ]
    copied = connection.execute(_COPIED, (approvals.PASSKEY, approvals.COUNTER)).fetchall()
    marks = connection.execute("SELECT kind, machine, dismissed_at FROM attention_marks").fetchall()
    ended_as = (schedule.SUCCEEDED, "failed")
    newest = connection.execute(_BUILT, (names.BUILD_IMAGES, *ended_as, *ended_as)).fetchall()
    built = [job for job, request in newest if _rowed(request, rows)]
    found = {(kind, machine): at for kind, machine, at in marks}
    exported = connection.execute(_EXPORTED, (names.EXPORT_BACKUP, schedule.SUCCEEDED)).fetchone()
    count = connection.execute("PRAGMA page_count").fetchone()[0]
    size = int(count) * int(connection.execute("PRAGMA page_size").fetchone()[0])
    exported_id = None if exported is None else str(exported[0])
    return newest_read(connection), ended, copied, found, built, exported_id, size, restore.reviewing(connection)


def _rowed(request: object, rows: frozenset[str]) -> bool:
    return isinstance(request, str) and schedule.row_of(request) in rows


def _dismissed(kind: str, machine: str, now: int, connection: sqlite3.Connection) -> None:
    connection.execute(
        "INSERT INTO attention_marks (kind, machine, dismissed_at) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
        (kind, machine, now),
    )


def _forgotten(present: Sequence[tuple[str, str]], connection: sqlite3.Connection) -> int:
    kept = set(present)
    gone = [mark for mark in connection.execute("SELECT kind, machine FROM attention_marks") if tuple(mark) not in kept]
    connection.executemany("DELETE FROM attention_marks WHERE kind = ? AND machine = ?", gone)
    return len(gone)
