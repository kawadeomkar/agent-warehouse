"""The scheduled export's side of the service (card L24, §16.11): names.EXPORT_BACKUP's row, kept each day; its
operation, a job of no lock given the recipients the saves are sealed to and, in its folder, the store's checked backup;
the last backup's time and check, the health record's; and the exports waiting past the newest KEPT removed, audited."""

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
    """The exports of store: each job handed the store's checked backup, made beside the store as BACKUP, and sealed to
    recipients' answer; the waiting exports read and removed through saves, each removal one row written by act."""

    def __init__(
        self,
        store: Store,
        recipients: Callable[[], Awaitable[str | None]],
        saves: Saves,
        act: Act,
        clock: Callable[[], int] = _now,
    ) -> None:
        self.store = store
        self.recipients = recipients
        self.saves = saves
        self.act = act
        self.clock = clock
        self.last: dict[str, object] | None = None

    @property
    def plan(self) -> jobs.Plan:
        """The job's plan: no lock, one stage, and the backup handed into its folder before it starts."""
        return jobs.Plan(lambda arguments: {}, lambda arguments: [STAGE], self.handed)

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
        await asyncio.to_thread(_handed, target, folder)

    async def record(self) -> Mapping[str, object] | None:
        """The last backup's time and check, or None where none was made since the service started."""
        return self.last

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

    async def pruned(self) -> list[str]:
        """The exports waiting past the newest KEPT removed, oldest first, each audited: their names."""
        import asyncio

        from claude_vm.control.service import saves

        waiting = await asyncio.to_thread(self.saves.listed)
        exports = [str(each["save"]) for each in waiting if each.get(saves.KIND) == saves.EXPORT]
        gone = exports[: max(0, len(exports) - KEPT)]
        service = api.Caller(frozenset(), None, Role.SERVICE)
        for save in gone:
            await asyncio.to_thread(self.saves.removed, save)
            await self.act(service, PRUNED, ADMITTED, save)
        return gone


def _handed(target: Path, folder: Path) -> None:
    with open(target, "rb") as stream:
        data = stream.read()
    jobs.handed(folder, data)


async def put(scheduler: Scheduler, now: int, period: int = PERIOD) -> bool:
    """The export's row, of no arguments, put through the scheduler's keep where it is missing or its period changed,
    due now; else left as it is, its due run kept: whether it was put."""
    return await scheduler.keep(ROW, names.EXPORT_BACKUP, {}, due_at=now, period=period)


def grant(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """The grant the job is opened with (starter.Grants): its kind, for the controller."""
    return (names.EXPORT_BACKUP, TARGET) if method == names.EXPORT_BACKUP else None
