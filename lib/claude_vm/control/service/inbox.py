"""inbox.read, the page's one read of what waits for a person (card B3): the approvals approval.list gives the caller,
the sign-ins that wait for a code, the attention list's lines that need a person (needs) and no one dismissed, the setup
tasks left, and the count of each, the approvals' stopping at approvals.LISTED_MOST as the list does (capped). It takes
no argument, writes nothing, audits nothing, and carries no sign-in's page, full page, port or code and no value of a
secret (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import functools
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Final

from claude_vm.control.service import api, approvals, attention, setup

if TYPE_CHECKING:
    from claude_vm.control.service.attention import Item

READ: Final = "inbox.read"
APPROVALS: Final = "approvals"
WAITING: Final = "waiting"
TODO: Final = "todo"
SETUP: Final = "setup"
NEEDS: Final = ("problem", "todo")
LEFT: Final = (setup.Status.NOT_STARTED, setup.Status.PROBLEM)

Approvals = Callable[[str | None], Awaitable[Sequence[Mapping[str, object]] | None]]
Signins = Callable[[], Awaitable[Sequence[Mapping[str, object]]]]
Items = Callable[[], Awaitable[Sequence["Item"]]]
Tasks = Callable[[str | None], Awaitable[Mapping[str, object]]]


def needs(line: Mapping[str, object]) -> bool:
    """Whether a line of the attention list needs a person: a problem, a to-do, or what was not read where the line
    carries the command that mends it. One with no command is for the next read to clear: no step of a person's."""
    return line.get("level") in NEEDS or (line.get("level") == "unread" and bool(line.get("command")))


def operation(listed: Approvals, waiting: Signins, items: Items, tasks: Tasks) -> api.Operation:
    """READ over listed, approval.list's read for a device (approvals.Approvals.waiting), none where it is no
    person's computer; waiting, the sign-ins that wait (signins.Signins.waiting); items, the attention list
    (attention.Attention.items); and tasks, the setup list as a device reads it (setup.Setup.listed)."""
    return api.Operation(READ, None, functools.partial(_read, listed, waiting, items, tasks))


async def _read(
    listed: Approvals,
    waiting: Signins,
    items: Items,
    tasks: Tasks,
    arguments: Mapping[str, object],
    caller: api.Caller,
) -> object:
    asked = [dict(item) for item in await listed(caller.device) or ()]
    signed = [dict(item) for item in await waiting()]
    todo = [
        {field: item.line.get(field) for field in attention.FIELDS}
        for item in await items()
        if item.dismissed_at is None and needs(item.line)
    ]
    kept = (await tasks(caller.device)).get("tasks")
    left = [
        {"task": task.get("task"), "status": task.get("status")}
        for task in (kept if isinstance(kept, list) else [])
        if isinstance(task, Mapping) and task.get("status") in LEFT
    ]
    counts = {APPROVALS: len(asked), WAITING: len(signed), TODO: len(todo), SETUP: len(left)}
    return {
        APPROVALS: asked,
        WAITING: signed,
        TODO: todo,
        SETUP: left,
        "counts": {**counts, "total": sum(counts.values())},
        "capped": len(asked) >= approvals.LISTED_MOST,
    }
