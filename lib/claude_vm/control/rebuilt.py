"""The computer's half of a controller rebuilt from its export (card L24b, §16.11): the export read with this computer's
key to the saves, the old controller asked whether it still answers, never a second copy beside one that runs, and
the restore step's request framed for the control VM (handover.py's restore)."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from claude_vm.control import restore
    from claude_vm.control.client import state, transport
    from claude_vm.fleet.paths import Home
    from claude_vm.fleet.record import FleetRecord

REBUILD: Final = "rebuild"
OTHERS: Final = ("word", "add_device", "update", "reboot", "approval", "join", "approve", "retire", "export")
ALONE: Final = (
    "error: control --rebuild takes the control VM's own options alone (--address, --gateway, --nameserver, --name"
    " and --no-tpm): nothing was made"
)
PASSPHRASE: Final = "The passphrase of the store the export was made from, the one that opens it:"
UNCONTROLLED: Final = (
    "error: {file} names no controller: control --rebuild makes again a controller the fleet was handed to, and"
    " control alone makes the first, so nothing was made"
)
HANDING: Final = (
    "error: {file} hands the fleet over to the controller {controller}: control run again ends that hand-over, and a"
    " controller is rebuilt only once it has the fleet, so nothing was made"
)
UNKEYED: Final = (
    "error: this computer holds no key to the controller's saves ({path}), which its exports are sealed to: nothing"
    " was made"
)
UNREAD: Final = "error: {file} is not read ({why}): nothing was made"
ANSWERS: Final = (
    "error: the controller {controller} still answers at {address}: a controller is rebuilt once its control VM is"
    " lost or broken, never beside one that runs, so nothing was made"
)
OTHER: Final = (
    "error: {record} rebuilds the controller from another export (its digest begins {kept}): control --rebuild names"
    " that export again, so nothing was made"
)
ASKED: Final = (
    "control rebuilds the controller {controller} from the export {file}, made {made}, its trail's row {seq}: every"
    " device, passkey and approver comes back as it was then, the page's sessions, enrolments, pending approvals and"
    " push subscriptions do not, GitHub's sign-in is asked again, and every device is reviewed at the page first."
)
REBUILT: Final = (
    "The controller {controller} is rebuilt on the control VM {name} (VMID {vmid}) at {address}, its host key pinned"
    " in {folder}, from the export {file}. {installed} {restored} {joined} {named} {handed} Before any device is"
    " answered, review every device at the page's Devices; then sign in to GitHub again there, since an export never"
    " carries that sign-in. {recorded}"
)


class Refused(Exception):
    """Why the rebuild is not made, one sentence."""


def read(path: Path, controller: state.Controller) -> restore.Restored:
    """The export at path, a control VM's, opened with this computer's key to controller's saves and checked
    (restore.opened); Refused, saying why, where there is no key, the file is not read or is no such export."""
    from claude_vm.control import restore
    from claude_vm.control.client import saves
    from claude_vm.fleet import export
    from claude_vm.secret import Secret

    try:
        key = saves.identity(controller)
    except saves.Failed as failed:
        raise Refused(f"error: {failed}: nothing was made") from None
    if key is None:
        raise Refused(UNKEYED.format(path=controller.folder / saves.KEY))
    try:
        with open(path, "rb") as source:
            data = source.read(export.MOST_SOURCE + 1)
    except OSError as error:
        raise Refused(UNREAD.format(file=path, why=error.strerror or error)) from None
    try:
        return restore.opened(data, [Secret(str(key))])
    except restore.Refused as refused:
        raise Refused(str(refused)) from None


def controller_of(where: Home, record: FleetRecord) -> state.Controller:
    """The controller record names, as this computer's client folder reaches it; Refused where record names none, hands
    the fleet over still, or the folder does not reach it."""
    from claude_vm.control.client import state
    from claude_vm.fleet import record as records
    from claude_vm.fleet.record import NONE

    if record.handing_over is not None:
        raise Refused(HANDING.format(file=records.path(where), controller=record.handing_over.controller))
    if record.controller == NONE:
        raise Refused(UNCONTROLLED.format(file=records.path(where)))
    try:
        found = state.switch(where, record)
    except state.Unenrolled as unenrolled:
        raise Refused(str(unenrolled)) from None
    if found is None:
        raise Refused(UNCONTROLLED.format(file=records.path(where)))
    return found


def answering(
    controller: state.Controller,
    control_dir: Path,
    connect: Callable[[state.Controller, Path], transport.Session] | None = None,
) -> bool:
    """Whether the controller answers a hello at all: greeted, refused at hello, or of another schema, all answers;
    a connection that never opened or ended unanswered, none."""
    from claude_vm.control.client import transport

    try:
        session = (connect or transport.connect)(controller, control_dir)
    except transport.Lost as lost:
        return bool(lost.refusal)
    except transport.Skewed:
        return True
    session.end()
    return True


def framed(request: Mapping[str, Any], found: restore.Restored) -> tuple[dict[str, Any], bytes]:
    """The restore step's request (handover.py's restore): request with the export's digest and trail head, and the
    sizes of the document and the packed store that follow its line; and those bytes."""
    sized = {**request, "digest": found.digest, "seq": found.seq, "hash": found.hashed}
    sized |= {"document": len(found.document), "store": len(found.packed)}
    return sized, found.document + found.packed


def line(request: Mapping[str, Any], tail: bytes) -> bytes:
    """The step's standard input: its request's JSON line, then tail, where it has one."""
    given = json.dumps(dict(request)).encode()
    return given + b"\n" + tail if tail else given


def asked(controller: str, file: object, found: restore.Restored) -> str:
    """What the question says of the rebuild of controller from the export file, found."""
    made = "at a time it does not say" if found.made is None else found.made
    return ASKED.format(controller=controller, file=file, made=made, seq=found.seq)


def shown(path: object) -> Path:
    """The --rebuild value as a path, its ~ expanded."""
    return Path(os.path.expanduser(str(path)))
