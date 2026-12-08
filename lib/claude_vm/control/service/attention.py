"""The attention list: what waits for a person, derived each time it is asked from the newest status read job's
documents and the store, and never kept as text; a person's dismissal is a mark by the item's kind and machine, which is
forgotten once its item is gone (docs/architecture/engine.md §16.11)."""

from __future__ import annotations

import functools
import hashlib
import json
import re
import sqlite3
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Final, Protocol

from claude_vm.control import names
from claude_vm.schema import patterns, printer
from claude_vm.schema.words import VERBS, Line

if TYPE_CHECKING:
    from claude_vm.control.service.schedule import Sealed
    from claude_vm.control.service.store import Store

LEVELS: Final = ("unread", "problem", "todo")
FIELDS: Final = ("level", "vm", "source", "subject", "text", "command")
NAMED: Final = frozenset({"vm", "subject"})
SEALED: Final = "sealed"
JOBS: Final = "jobs"
CONTROLLER: Final = "controller"
STATUS: Final = "status"
FAILED: Final = ("failed", "lost")
SEALED_SAID: Final = (
    "the controller is sealed: nothing scheduled runs and no job is given a secret until the store is unlocked"
)
_DIGITS: Final = re.compile(r"[0-9]+")
_LOGS: Final = VERBS["logs"]
_IN_FAILED: Final = f"({', '.join('?' * len(FAILED))})"


class Documents(Protocol):
    """The documents a status read job wrote: status --json's report of each host the job read, by the host."""

    async def read(self, job: str) -> Mapping[str, object]: ...


@dataclass(frozen=True)
class Item:
    """An item of the list: its kind and what it is of (a machine, or a job by its ID), which a dismissal's mark is kept
    by; its line, an item of status's attention as status prints it; and when a person dismissed it, if one did."""

    kind: str
    machine: str
    line: Mapping[str, str | None]
    dismissed_at: int | None = None


def _now() -> int:
    return int(time.time())


def newest_read(connection: sqlite3.Connection) -> tuple[str, int] | None:
    """The status read job that ended last of those that succeeded, and when it ended; None where none has."""
    row = connection.execute(
        "SELECT id, ended_at FROM jobs WHERE kind = ? AND state = 'succeeded' ORDER BY ended_at DESC, id DESC LIMIT 1",
        (names.READ_STATUS,),
    ).fetchone()
    return None if row is None else (row[0], row[1])


def line(level: str, subject: str, text: str, command: str = "") -> dict[str, str | None]:
    """An item's line in status's shape, said of subject."""
    return {"level": level, "vm": subject, "source": STATUS, "subject": subject, "text": text, "command": command}


def documented(documents: Mapping[str, object]) -> list[Item]:
    """The items of each host's document, each line as status said it; an item not of status's shape is passed over."""
    items: list[Item] = []
    for host in sorted(documents):
        report = documents[host]
        said = report.get("attention") if isinstance(report, Mapping) else None
        for one in said if isinstance(said, list) else []:
            kept = _kept(one)
            if kept is not None:
                items.append(Item(_kind(host, kept), kept["subject"] or "", kept))
    return items


def stored(sealed: bool, ended: Sequence[tuple[str, str, str]]) -> list[Item]:
    """The items the store and the seal say: the controller sealed, and each job that ended failed or lost, with the
    command that shows its log."""
    items = [Item(SEALED, CONTROLLER, line("problem", CONTROLLER, SEALED_SAID))] if sealed else []
    for job, kind, state in ended:
        said = f"job {job}, {kind}, ended {state}"
        items.append(Item(f"{JOBS}.{state}", job, line("problem", JOBS, said, _logs(job))))
    return items


def _logs(job: str) -> str:
    words = _LOGS.words
    if words is None or words.pattern is None or not patterns.full(words.pattern, job):
        return ""
    return printer.as_aw(Line(_LOGS.name, {words.field: job}))


class Attention:
    """The list over store, the documents of its newest status read job (documents), and whether the store is sealed
    (sealed); clock is the time a dismissal is marked at."""

    def __init__(self, store: Store, documents: Documents, sealed: Sealed, clock: Callable[[], int] = _now) -> None:
        self.store = store
        self.documents = documents
        self.sealed = sealed
        self.clock = clock

    async def items(self) -> list[Item]:
        """Every item now, ranked by level as status ranks them, each with its dismissal where it has one."""
        newest, ended, marks = await self.store.read(_known)
        sealed = await self.sealed()
        said = await self.documents.read(newest[0]) if newest is not None else {}
        items = sorted([*stored(sealed, ended), *documented(said)], key=lambda item: LEVELS.index(item.line["level"]))
        return [replace(item, dismissed_at=marks.get((item.kind, item.machine))) for item in items]

    async def dismiss(self, kind: str, machine: str) -> bool:
        """The item of kind and machine marked dismissed, where it is on the list now: whether it is."""
        if not any((item.kind, item.machine) == (kind, machine) for item in await self.items()):
            return False
        await self.store.write(functools.partial(_dismissed, kind, machine, self.clock()))
        return True

    async def forget(self) -> int:
        """Each mark whose item is gone, its cause with it, removed, so that it comes back undismissed: how many."""
        present = sorted({(item.kind, item.machine) for item in await self.items()})
        return await self.store.write(functools.partial(_forgotten, present))


def _kept(one: object) -> dict[str, str | None] | None:
    if not isinstance(one, Mapping) or one.get("level") not in LEVELS:
        return None
    kept: dict[str, str | None] = {}
    for field in FIELDS:
        value = one.get(field)
        if not isinstance(value, str) and not (field in NAMED and value is None):
            return None
        kept[field] = value
    return kept


def _kind(host: str, kept: Mapping[str, str | None]) -> str:
    shape = [host, kept["source"], kept["level"], _DIGITS.sub("#", kept["text"] or "")]
    return f"{STATUS}:" + hashlib.sha256(json.dumps(shape).encode()).hexdigest()[:16]


def _known(
    connection: sqlite3.Connection,
) -> tuple[tuple[str, int] | None, list[tuple[str, str, str]], dict[tuple[str, str], int]]:
    ended = connection.execute(
        f"SELECT id, kind, state FROM jobs WHERE state IN {_IN_FAILED} ORDER BY created_at, id", FAILED
    ).fetchall()
    marks = connection.execute("SELECT kind, machine, dismissed_at FROM attention_marks").fetchall()
    return newest_read(connection), ended, {(kind, machine): at for kind, machine, at in marks}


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
