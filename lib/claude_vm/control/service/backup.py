"""The scheduled export's side of the service (card L24, §16.11): names.EXPORT_BACKUP's row, kept each day and made due
once keys are kept; its operation, a job of no lock given the recipients and the fleet's folder and, in its folder, the
store's checked backup; the last export's end, the copy's check and the store's size against its bound, the health
record's; and the exports waiting past the newest KEPT, the new one counted, removed, audited."""

from __future__ import annotations

import dataclasses
import time
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.names import Role
from claude_vm.control.service import api, jobs
from claude_vm.control.service.audit import ADMITTED

if TYPE_CHECKING:
    import sqlite3

    from claude_vm.control.service.saves import Saves
    from claude_vm.control.service.schedule import Scheduler
    from claude_vm.control.service.store import Store

ROW: Final = names.EXPORT_BACKUP
TARGET: Final = "controller"
PERIOD: Final = 86400
BACKUP: Final = "backup.sqlite"
STAGE: Final = "export"
KEPT: Final = 7
PRUNED: Final = "backup.pruned"
UNSEALED: Final = f"{names.EXPORT_BACKUP}.unsealed"
REFUSALS: Final = {
    UNSEALED: api.Error(
        api.LIVE, "no key is kept to seal the export to: the hand-over keeps this computer's and a recovery key"
    )
}

Act = Callable[[api.Caller, str, str, str | None], Awaitable[None]]


def _now() -> int:
    return int(time.time())


class Backups:
    """The exports of store: each job handed the store's checked backup, made beside the store as BACKUP, and the
    fleet's folder folder reads (none where not given), and sealed to recipients' answer; the waiting exports read and
    removed through saves, each removal one row written by act."""

    def __init__(
        self,
        store: Store,
        recipients: Callable[[], Awaitable[str | None]],
        saves: Saves,
        act: Act,
        clock: Callable[[], int] = _now,
        folder: Callable[[], Awaitable[Mapping[str, str]]] | None = None,
    ) -> None:
        self.store = store
        self.folder = folder
        self.recipients = recipients
        self.saves = saves
        self.act = act
        self.clock = clock
        self.last: dict[str, object] | None = None

    @property
    def plan(self) -> jobs.Plan:
        """The job's plan: no lock, one stage, the backup handed into its folder before it starts, and the fleet's
        folder in its inputs."""
        return jobs.Plan(lambda arguments: {}, lambda arguments: [STAGE], self.handed, self.inputs)

    async def inputs(self, arguments: Mapping[str, object]) -> Mapping[str, object]:
        """The fleet's folder as the controller holds it (layer.FOLDER, card L78), or why it is not read
        (layer.UNFOLDED), which the job fails with."""
        from claude_vm.control import layer

        try:
            return {layer.FOLDER: {} if self.folder is None else dict(await self.folder())}
        except layer.Unread as unread:
            return {layer.UNFOLDED: str(unread)}

    async def handed(self, folder: Path) -> None:
        """The store backed up and checked beside itself (BACKUP), then that copy handed into folder (jobs.HANDED_IN);
        the time and the check kept as the last backup's either way, and a backup that fails raised."""
        import asyncio

        from claude_vm.control.service.store import Unusable

        target = self.store.path.with_name(BACKUP)
        try:
            await self.store.backup(target)
        except Unusable as error:
            self.last = {"at": self.clock(), "check": str(error)}
            raise
        self.last = {"at": self.clock(), "check": "ok"}
        await asyncio.to_thread(jobs.handed, folder, target)

    async def record(self) -> Mapping[str, object]:
        """The last backup, the newest export job that ended: its ID, state and end (each None where none has); the
        store's copy made for it, its time and check (None where none was made since the service started); and the
        store's size against the bound an export carries (fleet/export.py's MOST_STORE)."""
        from claude_vm.fleet import export

        job, state, at, size = await self.store.read(_recorded)
        return {"id": job, "state": state, "at": at, "copy": self.last, "size": size, "most": export.MOST_STORE}

    def operation(self, made: jobs.Jobs) -> api.Operation:
        """names.EXPORT_BACKUP as the service serves it: made's job-starting operation under plan, given the
        recipients the saves are sealed to at the ask (the job's verbs.SEALED, never the caller's), the exports
        waiting past the newest KEPT removed first; refused UNSEALED where none are kept; a validate_only asks
        neither."""
        from claude_vm.control.job import verbs

        served = made.operation(names.EXPORT_BACKUP, None, self.plan)

        async def asked(given: Mapping[str, object], caller: api.Caller) -> object:
            if given.get(jobs.VALIDATE_ONLY) is True:
                return await served.handler(given, caller)
            sealed = await self.recipients()
            if sealed is None:
                raise api.Refused(UNSEALED)
            await self.pruned()
            return await served.handler({**given, verbs.SEALED: sealed}, caller)

        return dataclasses.replace(served, handler=asked, refusals={**served.refusals, **REFUSALS})

    def handback(self, made: jobs.Jobs) -> api.Operation:
        """names.RETIRE_HANDED, the retire's hand-back (§16.11): made's job-starting operation under plan, given no
        recipient, since the job seals it to the computer the key holder keeps alone, its grant for the asking device
        (jobs.ASKER); approvals.py lists it."""
        return made.operation(names.RETIRE_HANDED, None, dataclasses.replace(self.plan, asker=True))

    async def pruned(self) -> list[str]:
        """The exports waiting past the newest KEPT - 1 removed, oldest first, each audited, so that KEPT wait once the
        one about to be made is: their names."""
        import asyncio

        from claude_vm.control.service import saves

        waiting = await self.saves.waiting()
        exports = [str(each["save"]) for each in waiting if each.get(saves.KIND) == saves.EXPORT]
        gone = exports[: max(0, len(exports) - (KEPT - 1))]
        service = api.Caller(frozenset(), None, Role.SERVICE)
        for save in gone:
            await asyncio.to_thread(self.saves.removed, save)
            await self.act(service, PRUNED, ADMITTED, save)
        return gone


def _recorded(connection: sqlite3.Connection) -> tuple[str | None, str | None, int | None, int]:
    marks = ", ".join("?" * len(jobs.ENDED))
    last = connection.execute(
        f"SELECT id, state, ended_at FROM jobs WHERE kind = ? AND state IN ({marks}) "
        "ORDER BY coalesce(ended_at, created_at) DESC, id DESC LIMIT 1",
        (names.EXPORT_BACKUP, *jobs.ENDED),
    ).fetchone()
    count = connection.execute("PRAGMA page_count").fetchone()[0]
    size = connection.execute("PRAGMA page_size").fetchone()[0]
    job, state, at = last if last is not None else (None, None, None)
    return job, state, at, int(count) * int(size)


async def put(scheduler: Scheduler, now: int, period: int = PERIOD) -> bool:
    """The export's row, of no arguments, put through the scheduler's keep where it is missing or its period changed,
    due now; else left as it is, its due run kept: whether it was put."""
    return await scheduler.keep(ROW, names.EXPORT_BACKUP, {}, due_at=now, period=period)


async def due(scheduler: Scheduler, now: int, period: int = PERIOD) -> None:
    """The export's row put again due now, as the keys the saves are sealed to are kept, so that the first export
    comes at once, not a period after a run refused for want of keys."""
    await scheduler.put(ROW, names.EXPORT_BACKUP, {}, due_at=now, period=period)


async def again(scheduler: Scheduler, store: Store, handed: int | None) -> bool:
    """The export's row made due now where the fleet's record naming the controller was written at handed, after the
    newest export not failed began or with none begun, so the export a take-over reads carries it (card L43's finding
    29): whether it was. None, where no record names one, makes none due."""
    if handed is None:
        return False
    began = await store.read(_began)
    if began is not None and began >= handed:
        return False
    return await scheduler.due(ROW, scheduler.clock())


def _began(connection: sqlite3.Connection) -> int | None:
    held = (*jobs.OPEN, jobs.SUCCEEDED)
    marks = ", ".join("?" * len(held))
    query = f"SELECT max(created_at) FROM jobs WHERE kind = ? AND state IN ({marks})"
    found = connection.execute(query, (names.EXPORT_BACKUP, *held)).fetchone()
    return None if found is None or found[0] is None else int(found[0])


def grant(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """The grant the job is opened with (starter.Grants): its kind, for the controller; the hand-back's for the device
    that asked it (jobs.ASKER), the one computer the key holder wraps for (§16.11)."""
    if method == names.RETIRE_HANDED:
        return method, str(arguments.get(jobs.ASKER, ""))
    return (method, TARGET) if method == names.EXPORT_BACKUP else None
