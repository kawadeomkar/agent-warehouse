"""The saves a destroy job sealed (control/job/verbs.py's Saves), waiting in its job's folder to be collected
(docs/architecture/engine/11-control.md §16.11): the recipients a job seals to, kept in the store, root's to keep at
the hand-over, each recovery key's removed by a person at the page behind its approval; the list a computer reads; a
save sent down the bridge's bulk channel, a header of its size and digest, then its bytes; and a save removed once a
computer shows it opened what it sealed."""

from __future__ import annotations

import contextlib
import functools
import hashlib
import hmac
import json
import os
import re
import sqlite3
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from types import MappingProxyType
from typing import IO, TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.names import Role
from claude_vm.control.service import api, approvals
from claude_vm.control.service.audit import ADMITTED

if TYPE_CHECKING:
    import asyncio

    from claude_vm.control.service.store import Store

LIST: Final = "save.list"
NEXT_EXPORT: Final = "next_export"
COLLECTED: Final = "save.collected"
RECIPIENTS: Final = "saves.recipients"
KEEP: Final = "saves.keep"
UNRECOVERED: Final = f"{KEEP}.recovery"
FULL: Final = f"{KEEP}.full"
KEEPS: Final = {
    UNRECOVERED: api.Error(
        api.LIVE, "this computer's key is not kept yet: give a recovery key of its own beside it, once"
    ),
    FULL: api.Error(
        api.LIVE,
        "the recovery keys kept before leave no room for this computer's and a new one: remove one on the controller's"
        " page, under Recovery keys, at its passkey's approval",
    ),
}
KEPT_AT: Final = "saves.kept_at"
KEPT: Final = "saves.kept"
UNKEEP: Final = "saves.unkeep"
FINGERPRINT: Final = re.compile(r"[0-9a-f]{16}")
RECOVERY: Final = "recovery:"
UNKEEPS: Final = MappingProxyType(
    {
        f"{UNKEEP}.unknown": api.Error(api.LIVE, "no recovery key of that fingerprint is kept"),
        f"{UNKEEP}.computer": api.Error(api.LIVE, "that is the computer's own key, which its hand-over replaces"),
        f"{UNKEEP}.last": api.Error(api.LIVE, "the last recovery key kept: the saves would have none"),
    }
)
SENT: Final = "save.sent"
NAME: Final = re.compile(r"([0-9a-f]{16})-([1-9][0-9]{0,5})")
RECORD: Final = re.compile(r"save-([1-9][0-9]{0,5})\.json")
SEALED: Final = re.compile(r"save-([1-9][0-9]{0,5})\.age")
DIGEST: Final = re.compile(r"[0-9a-f]{64}")
RECORD_MOST: Final = 65536
LISTED: Final = ("save", "vm", "host", "at", "size", "digest", "sessions")
KIND: Final = "kind"
EXPORT: Final = "export"
HANDBACK: Final = "handback"
UNKNOWN: Final = f"{COLLECTED}.unknown"
UNOPENED: Final = f"{COLLECTED}.unopened"
UNSENT: Final = f"{SENT}.unknown"
REFUSALS: Final = {
    UNKNOWN: api.Error(api.LIVE, "no save of that name waits on the controller"),
    UNOPENED: api.Error(api.LIVE, "the digest of what the save seals is not that one: it was not opened here"),
}

Act = Callable[[api.Caller, str, str, str | None], Awaitable[None]]


def fingerprint(recipient: str) -> str:
    """An age recipient as the page and the audit trail name it: its SHA-256's first 16 hex digits."""
    return hashlib.sha256(recipient.encode()).hexdigest()[:16]


def _now() -> int:
    return int(time.time())


class Saves:
    """The saves waiting in the jobs' folders under folder, and the recipients kept in store; each act one audit row,
    written by act (the trail's); approving, where given, gates a recovery key's removal; kept, where given, is called
    once recipients are kept."""

    def __init__(
        self,
        store: Store,
        act: Act,
        folder: Path | str = names.JOBS_STATE,
        approving: approvals.Approvals | None = None,
        clock: Callable[[], int] = _now,
        kept: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.store = store
        self.act = act
        self.folder = Path(folder)
        self.approving = approving
        self.clock = clock
        self.kept = kept

    async def recipients(self) -> str | None:
        """The age recipients a destroy job seals a save to, as verbs.recipients_of takes them; None where none are
        kept or they are out of that form."""
        from claude_vm.control.job import verbs

        row = await self.store.read(functools.partial(_setting, RECIPIENTS))
        return row if row is not None and verbs.recipients_of(row) else None

    async def keep(self, recipients: Sequence[str], caller: api.Caller | None = None) -> None:
        """recipients kept as those a save is sealed to from now on (the enrolled computer's and the recovery key's);
        ValueError where they are not verbs.recipients_of's form."""
        from claude_vm.control.job import verbs

        joined = " ".join(recipients)
        if not verbs.recipients_of(joined):
            raise ValueError("the keys a save is sealed to are one to four age recipients")
        await self.store.write(functools.partial(_keeping, tuple(recipients), self.clock()))
        named = " ".join(fingerprint(each) for each in recipients)
        await self.act(caller or api.Caller(frozenset(), None, Role.SERVICE), RECIPIENTS, ADMITTED, named)
        if self.kept is not None:
            await self.kept()

    async def waiting(self) -> list[dict[str, object]]:
        """listed's saves, an export's only of a job whose row in the store is names.EXPORT_BACKUP's (EXPORT) or the
        retire's hand-back's (names.RETIRE_HANDED: HANDBACK, which only the retire collects)."""
        import asyncio

        exporting = await self.store.read(_exporting)
        return await asyncio.to_thread(self.listed, exporting)

    def listed(self, exporting: Mapping[str, str] | None = None) -> list[dict[str, object]]:
        """Each save waiting, its record's LISTED members, and KIND for an export's, the kind exporting gives its job
        (none where it gives none), oldest first."""
        found: list[tuple[float, str, dict[str, object]]] = []
        for job in _names(self.folder):
            for name in _names(self.folder / job):
                matched = RECORD.fullmatch(name)
                record = self.record(f"{job}-{matched[1]}") if matched else None
                at = record["at"] if record is not None else None
                if record is not None and isinstance(at, (int, float)):
                    given = (exporting or {}).get(job)
                    kind = {KIND: given} if record.get(KIND) == EXPORT and given is not None else {}
                    found.append((float(at), str(record["save"]), {**{key: record[key] for key in LISTED}, **kind}))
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
        """save.list, the saves waiting and when the export is next due (NEXT_EXPORT); save.collected, a save removed
        once the caller names the digest of what it seals, which only a computer that opened it knows; saves.keep,
        root's: the enrolled computer's recipient kept with a recovery key's, unless it is kept already, beside every
        recovery key kept before; saves.kept, the recovery keys' fingerprints and when each was kept; with approving,
        saves.unkeep, one removed at approval."""
        from claude_vm.control.job import verbs

        recipient = verbs.RECIPIENT.fullmatch
        kept = {"computer": api.Own("value", recipient, needed=True), "recovery": api.Own("value", recipient)}
        own = {
            "save": api.Own("value", NAME.fullmatch, needed=True),
            "opened": api.Own("value", DIGEST.fullmatch, needed=True),
        }
        operations = (
            api.Operation(LIST, None, self._list),
            api.Operation(COLLECTED, None, self._collected, refusals=REFUSALS, own=own),
            api.Operation(KEEP, None, self._keep, refusals=KEEPS, own=kept),
            api.Operation(KEPT, None, self._recoveries),
        )
        if self.approving is None:
            return operations
        removed = {"fingerprint": api.Own("value", FINGERPRINT.fullmatch, needed=True)}
        act = approvals.Act(self._unkeepable, self._unkept)
        return (*operations, self.approving.act(UNKEEP, act, removed, UNKEEPS))

    async def _recoveries(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        held, at = await self.store.read(_held)
        listed = [{"fingerprint": fingerprint(each), "kept_at": at.get(each)} for each in held[1:]]
        return {"recoveries": listed}

    def _unkeepable(self, given: Mapping[str, object], connection: sqlite3.Connection) -> str | None:
        held, _ = _held(connection)
        found = [each for each in held if fingerprint(each) == given["fingerprint"]]
        if not found:
            return f"{UNKEEP}.unknown"
        if found[0] == held[0]:
            return f"{UNKEEP}.computer"
        if len(held) <= 2:
            return f"{UNKEEP}.last"
        _keeping(tuple(each for each in held if each != found[0]), self.clock(), connection)
        return None

    async def _unkept(self, given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        await self.act(caller, UNKEEP, ADMITTED, f"{RECOVERY}{given['fingerprint']}")
        return {"fingerprint": given["fingerprint"], "removed": True}

    async def _keep(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        from claude_vm.control.job import verbs

        computer, recovery = str(arguments["computer"]), arguments.get("recovery")
        held = (await self.recipients() or "").split()
        if computer in held:
            return {"recipients": held, "changed": False, "recoveries": len(held) - 1}
        before = [each for each in held[1:] if each not in (computer, recovery)]
        if 2 + len(before) > verbs.RECIPIENTS_MOST:
            raise api.Refused(FULL)
        if not isinstance(recovery, str) or recovery == computer:
            raise api.Refused(UNRECOVERED)
        await self.keep((computer, recovery, *before), caller)
        return {"recipients": [computer, recovery, *before], "changed": True, "recoveries": 1 + len(before)}

    async def _list(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        import functools

        from claude_vm.control.service import backup, schedule

        due = await self.store.read(functools.partial(schedule.due_at, backup.ROW))
        return {"saves": await self.waiting(), NEXT_EXPORT: due}

    async def _collected(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        import asyncio

        save, opened = str(arguments["save"]), str(arguments["opened"])
        record = await asyncio.to_thread(self.record, save)
        refused = UNKNOWN if record is None else None
        if record is not None and not hmac.compare_digest(str(record["opened"]), opened):
            refused = UNOPENED
        if refused is None:
            await asyncio.to_thread(self.removed, save)
        await self.act(caller, COLLECTED, refused or ADMITTED, save)
        if refused is not None:
            raise api.Audited(refused)
        return {"removed": save}

    def removed(self, save: str) -> None:
        """save's sealed file and record removed, where there; save is of NAME's form."""
        where = _where(self.folder, save)
        assert where is not None
        folder, number = where
        for name in (f"save-{number}.age", f"save-{number}.json"):
            try:
                os.unlink(folder / name)
            except FileNotFoundError:
                pass

    async def send(self, caller: api.Caller, writer: asyncio.StreamWriter) -> None:
        """caller's save down the bridge's bulk channel: a line of its name, size and SHA-256, then its bytes; nothing
        where it does not wait whole. Its row says which, before a byte is sent."""
        import asyncio

        save = str(caller.save)
        record = await asyncio.to_thread(self.record, save)
        where = _where(self.folder, save)
        sealed = None if record is None or where is None else _opened(where, record["size"])
        try:
            await self.act(caller, SENT, UNSENT if sealed is None else ADMITTED, save)
            if sealed is None or record is None:
                return
            head = {"save": save, "size": record["size"], "digest": record["digest"]}
            writer.write(json.dumps(head, separators=(",", ":")).encode() + b"\n")
            await writer.drain()
            await asyncio.get_running_loop().sendfile(writer.transport, sealed)
            await writer.drain()
        finally:
            if sealed is not None:
                sealed.close()


def _opened(where: tuple[Path, str], size: object) -> IO[bytes] | None:
    try:
        handle = os.open(where[0] / f"save-{where[1]}.age", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return None
    sealed = os.fdopen(handle, "rb")
    if os.fstat(handle).st_size != size:
        sealed.close()
        return None
    return sealed


def unrecorded(folder: Path) -> None:
    """Each sealed save of a job's folder with no record beside it, left by a job ended mid-save, removed."""
    for name in _names(folder):
        matched = SEALED.fullmatch(name)
        if matched and not os.path.lexists(folder / f"save-{matched[1]}.json"):
            with contextlib.suppress(FileNotFoundError):
                os.unlink(folder / name)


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


def _exporting(connection: sqlite3.Connection) -> dict[str, str]:
    query = "SELECT id, kind FROM jobs WHERE kind IN (?, ?)"
    found = connection.execute(query, (names.EXPORT_BACKUP, names.RETIRE_HANDED))
    return {str(job): EXPORT if kind == names.EXPORT_BACKUP else HANDBACK for job, kind in found}


def _setting(name: str, connection: sqlite3.Connection) -> str | None:
    row = connection.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
    return None if row is None else str(row[0])


def _held(connection: sqlite3.Connection) -> tuple[list[str], dict[str, int]]:
    held = (_setting(RECIPIENTS, connection) or "").split()
    try:
        at: object = json.loads(_setting(KEPT_AT, connection) or "{}")
    except ValueError:
        at = None
    found: dict[str, object] = at if isinstance(at, dict) else {}
    times = {each: found.get(each) for each in held}
    return held, {each: kept for each, kept in times.items() if isinstance(kept, int) and not isinstance(kept, bool)}


def _keeping(recipients: Sequence[str], now: int, connection: sqlite3.Connection) -> None:
    held, at = _held(connection)
    _kept(RECIPIENTS, " ".join(recipients), now, connection)
    times = {each: at[each] if each in held else now for each in recipients if each in at or each not in held}
    _kept(KEPT_AT, json.dumps(times), now, connection)


def _kept(name: str, value: str, now: int, connection: sqlite3.Connection) -> None:
    connection.execute(
        "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, ?) "
        "ON CONFLICT (name) DO UPDATE SET value = excluded.value, changed_at = excluded.changed_at",
        (name, value, now),
    )
