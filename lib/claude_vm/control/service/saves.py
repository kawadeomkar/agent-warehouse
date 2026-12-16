"""The saves a destroy job sealed (control/job/verbs.py's Saves), waiting in its job's folder to be collected
(docs/architecture/engine/11-control.md §16.11): the recipients a job seals to, kept in the store; the list a computer
reads; a save sent down the bridge's bulk channel, a header of its size and digest, then its bytes; and a save removed
once a computer shows it opened what it sealed."""

from __future__ import annotations

import functools
import hmac
import json
import os
import re
import sqlite3
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.service import api

if TYPE_CHECKING:
    import asyncio

    from claude_vm.control.service.store import Store

LIST: Final = "save.list"
COLLECTED: Final = "save.collected"
RECIPIENTS: Final = "saves.recipients"
NAME: Final = re.compile(r"([0-9a-f]{16})-([1-9][0-9]{0,5})")
RECORD: Final = re.compile(r"save-([1-9][0-9]{0,5})\.json")
DIGEST: Final = re.compile(r"[0-9a-f]{64}")
RECORD_MOST: Final = 65536
LISTED: Final = ("save", "vm", "host", "at", "size", "digest", "sessions")
UNKNOWN: Final = f"{COLLECTED}.unknown"
UNOPENED: Final = f"{COLLECTED}.unopened"
REFUSALS: Final = {
    UNKNOWN: api.Error(api.LIVE, "no save of that name waits on the controller"),
    UNOPENED: api.Error(api.LIVE, "the digest of what the save seals is not that one: it was not opened here"),
}


class Saves:
    """The saves waiting in the jobs' folders under folder, and the recipients kept in store."""

    def __init__(self, store: Store, folder: Path | str = names.JOBS_STATE) -> None:
        self.store = store
        self.folder = Path(folder)

    async def recipients(self) -> str | None:
        """The age recipients a destroy job seals a save to, as verbs.recipients_of takes them; None where none are
        kept or they are out of that form."""
        from claude_vm.control.job import verbs

        row = await self.store.read(functools.partial(_setting, RECIPIENTS))
        return row if row is not None and verbs.recipients_of(row) else None

    async def keep(self, recipients: Sequence[str]) -> None:
        """recipients kept as those a save is sealed to from now on (the enrolled computer's and the recovery key's);
        ValueError where they are not verbs.recipients_of's form."""
        from claude_vm.control.job import verbs

        joined = " ".join(recipients)
        if not verbs.recipients_of(joined):
            raise ValueError("the keys a save is sealed to are one to four age recipients")
        await self.store.write(functools.partial(_kept, RECIPIENTS, joined, int(time.time())))

    def listed(self) -> list[dict[str, object]]:
        """Each save waiting, its record's LISTED members, oldest first."""
        found: list[tuple[float, str, dict[str, object]]] = []
        for job in _names(self.folder):
            for name in _names(self.folder / job):
                matched = RECORD.fullmatch(name)
                record = self.record(f"{job}-{matched[1]}") if matched else None
                at = record["at"] if record is not None else None
                if record is not None and isinstance(at, (int, float)):
                    found.append((float(at), str(record["save"]), {key: record[key] for key in LISTED}))
        return [each for _, _, each in sorted(found, key=lambda one: one[:2])]

    def record(self, save: str) -> dict[str, object] | None:
        """save's record where it waits whole, its sealed file beside it; None otherwise."""
        where = _where(self.folder, save)
        if where is None:
            return None
        folder, number = where
        try:
            text = _read(folder / f"save-{number}.json", RECORD_MOST)
            sealed = os.stat(folder / f"save-{number}.age", follow_symlinks=False)
            said = json.loads(text)
        except (OSError, ValueError, RecursionError):
            return None
        if not (isinstance(said, dict) and said.get("save") == save and set(LISTED) | {"opened"} <= said.keys()):
            return None
        at, size = said["at"], said["size"]
        if not (isinstance(at, (int, float)) and not isinstance(at, bool)) or type(size) is not int:
            return None
        if size != sealed.st_size or not DIGEST.fullmatch(str(said["digest"])):
            return None
        return said

    def operations(self) -> tuple[api.Operation, ...]:
        """save.list, the saves waiting; save.collected, a save removed once the caller names the digest of what it
        seals, which only a computer that opened it knows."""
        own = {
            "save": api.Own("value", NAME.fullmatch, needed=True),
            "opened": api.Own("value", DIGEST.fullmatch, needed=True),
        }
        return (
            api.Operation(LIST, None, self._list),
            api.Operation(COLLECTED, None, self._collected, refusals=REFUSALS, own=own),
        )

    async def _list(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        import asyncio

        return {"saves": await asyncio.to_thread(self.listed)}

    async def _collected(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        import asyncio

        save, opened = str(arguments["save"]), str(arguments["opened"])
        record = await asyncio.to_thread(self.record, save)
        if record is None:
            raise api.Refused(UNKNOWN)
        if not hmac.compare_digest(str(record["opened"]), opened):
            raise api.Refused(UNOPENED)
        await asyncio.to_thread(self._removed, save)
        return {"removed": save}

    def _removed(self, save: str) -> None:
        where = _where(self.folder, save)
        assert where is not None
        folder, number = where
        for name in (f"save-{number}.age", f"save-{number}.json"):
            try:
                os.unlink(folder / name)
            except FileNotFoundError:
                pass

    async def send(self, save: str, writer: asyncio.StreamWriter) -> None:
        """save down the bridge's bulk channel: a line of its name, size and SHA-256, then its bytes; nothing where it
        does not wait whole."""
        import asyncio

        record = await asyncio.to_thread(self.record, save)
        where = _where(self.folder, save)
        if record is None or where is None:
            return
        try:
            handle = os.open(where[0] / f"save-{where[1]}.age", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        except OSError:
            return
        with os.fdopen(handle, "rb") as sealed:
            if os.fstat(sealed.fileno()).st_size != record["size"]:
                return
            head = {"save": save, "size": record["size"], "digest": record["digest"]}
            writer.write(json.dumps(head, separators=(",", ":")).encode() + b"\n")
            await writer.drain()
            await asyncio.get_running_loop().sendfile(writer.transport, sealed)
            await writer.drain()


def _where(folder: Path, save: str) -> tuple[Path, str] | None:
    matched = NAME.fullmatch(save)
    return None if matched is None else (folder / matched[1], matched[2])


def _names(folder: Path) -> list[str]:
    try:
        return os.listdir(folder)
    except OSError:
        return []


def _read(path: Path, most: int) -> bytes:
    handle = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    with os.fdopen(handle, "rb") as stream:
        text = stream.read(most + 1)
    if len(text) > most:
        raise ValueError("a save's record is longer than a record is")
    return text


def _setting(name: str, connection: sqlite3.Connection) -> str | None:
    row = connection.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
    return None if row is None else str(row[0])


def _kept(name: str, value: str, now: int, connection: sqlite3.Connection) -> None:
    connection.execute(
        "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, ?) "
        "ON CONFLICT (name) DO UPDATE SET value = excluded.value, changed_at = excluded.changed_at",
        (name, value, now),
    )
