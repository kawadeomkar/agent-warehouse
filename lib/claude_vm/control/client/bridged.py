"""control --retire's acts of the held controller, asked from the computer over the bridge (card L68b, §16.11 of
docs/architecture/engine/11-control.md): the saves collected before the record (synced), and the controller told it is
retired at the end (told), which from then admits no job and lifts its hold for nothing."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import IO, Final

from claude_vm.control import retire
from claude_vm.control.client import hold, saves, state
from claude_vm.control.service import retiring
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS
from claude_vm.text import one_line

SYNCED: Final = "The saves waiting on the controller {controller} were collected into {root}."
UNSYNCED: Final = (
    "error: the saves waiting on the controller {controller} were not all collected (said above): nothing of the"
    " record or the pool's mark was changed; {retire} run again collects them"
)
UNROOTED: Final = (
    "error: the saves waiting on the controller {controller} have no folder here ({why}): nothing of the record or the"
    " pool's mark was changed; {retire} run again collects them"
)
TOLD: Final = "The controller {controller} was told it is retired: it starts no job again, and its hold stands."


def synced(
    controller: state.Controller,
    control_dir: Path,
    *,
    err: IO[str],
    connect: saves.Connect | None = None,
    environ: Mapping[str, str] | None = None,
) -> str:
    """Every save waiting on the controller collected as `aw control sync` collects it (saves.sync, its lines on err):
    SYNCED; retire.Refused with its exit status where one is not, the retire stopping before the record."""
    named = {"controller": controller.controller, "retire": retire.RETIRE}
    try:
        root = saves.root(environ)
    except ValueError as error:
        raise retire.Refused(printer.said(UNROOTED, {**named, "why": error}), EXITS["refused"]) from None
    status = saves.sync(controller, control_dir, root, err=err, connect=connect)
    if status != EXITS["done"]:
        raise retire.Refused(printer.said(UNSYNCED, named), status)
    return SYNCED.format(controller=controller.controller, root=root)


def told(session: hold.Session, controller: str) -> str:
    """retire.told over session, the controller kept as retired by the computer that holds it: TOLD; else
    retire.Refused with why alone, which the retire says (retire.UNTOLD)."""
    from claude_vm.control.client import transport

    try:
        answer = session.call(retiring.TOLD, {})
    except transport.Answered as answered:
        raise retire.Refused(one_line(f"{answered.code}: {answered.message}", 300)) from None
    except transport.Lost as lost:
        raise retire.Refused(one_line(lost.why, 300)) from None
    if not isinstance(answer, Mapping) or answer.get("retired") is not True:
        raise retire.Refused(hold.UNREAD)
    return TOLD.format(controller=controller)
