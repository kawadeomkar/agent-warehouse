"""aw mcp at a controller's client (§16.11): the agents' server registered with an agent device of its own, never as
this computer: the newest agent device's folder made here already, once the controller lets it in; where it refuses it,
or none is here, one enrolled now, behind a person's approval, by control --add-device agent's road, given --approve's
word; an unreachable controller said, nothing enrolled. One aw mcp at a time; the server gives every run it starts that
device."""

from __future__ import annotations

import contextlib
import os
import sys
from collections.abc import Callable, Generator, Mapping
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any, Final

from claude_vm.control.client import control, state, transport
from claude_vm.runs import locks
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS, Line

if TYPE_CHECKING:
    from claude_vm.cli.before import RunWords

KIND: Final = "agent"
KEPT: Final = "The agents' server asks the controller {controller} as its agent device {device}, enrolled here already."
BUSY: Final = (
    "error: another {mcp} at this computer is enrolling an agent device on the controller {controller}: nothing was"
    " asked; run it again once that one has ended"
)
SHUT: Final = (
    "The controller {controller} does not let in the agent device {device} held here ({why}): enrolling another,"
    " behind a person's approval."
)
APPROVE: Final = control.APPROVE
ENROLLED: Final = (
    "error: the agent device {device} held here was enrolled on the controller {controller} already, and --approve"
    " gives only a device it enrols: run {mcp} without --approve to keep it, or revoke it on the controller's page and"
    " run this again to enrol another: nothing was registered"
)
UNMADE: Final = (
    "error: the controller {controller} enrolled an agent device, but no new one is here to name: nothing was"
    " registered"
)

Connect = Callable[[state.Controller, Path], transport.Session]
Register = Callable[["RunWords", Mapping[str, object], str], int]


def asked(
    controller: state.Controller,
    control_dir: Path,
    run: RunWords,
    values: Mapping[str, object],
    *,
    connect: Connect | None = None,
    register: Register | None = None,
    out: IO[str] | None = None,
    err: IO[str] | None = None,
    browse: control.Browse | None = None,
) -> int:
    """aw mcp at a client of controller: its exit status, the enrolment's page opened by browse. A removal, and a
    registration shown, enrol nothing, and are refused beside --approve."""
    out, err = out or sys.stdout, err or sys.stderr
    if values.get(APPROVE) and (values.get("remove") or values.get("show")):
        from claude_vm.engine import mcp

        print(mcp.UNENROLLING, file=err)
        return EXITS["refused"]
    if values.get("remove") or values.get("show"):
        return (register or registered)(run, values, held_device(controller) or "")
    named = {"controller": controller.controller}
    with _alone(controller) as alone:
        if not alone:
            print(printer.said(BUSY, {**named, "mcp": Line("mcp")}), file=err)
            return EXITS["refused"]
        held = held_device(controller)
        if held is not None:
            why, unasked = _shut(controller, held, control_dir, connect)
            if unasked:
                print(unasked, file=err)
                return EXITS["failed"]
            if not why and values.get(APPROVE):
                print(printer.said(ENROLLED, {**named, "device": held, "mcp": Line("mcp")}), file=err)
                return EXITS["refused"]
            if not why:
                print(KEPT.format(device=held, **named), file=out)
                return (register or registered)(run, values, held)
            print(SHUT.format(device=held, why=why, **named), file=out)
        before = set(_devices(controller))
        added = {control.ADD_DEVICE: KIND, APPROVE: values.get(APPROVE)}
        status = control.asked(controller, control_dir, added, connect=connect, out=out, err=err, browse=browse)
        if status != EXITS["done"]:
            return status
        made = sorted(set(_devices(controller)) - before)
        if len(made) != 1:
            print(UNMADE.format(**named), file=err)
            return EXITS["failed"]
        return (register or registered)(run, values, made[0])


@contextlib.contextmanager
def _alone(controller: state.Controller) -> Generator[bool]:
    """Whether this aw mcp holds the client folder's lock (runs/locks.py's folder_held), held until the block ends."""
    held = locks.folder_held(controller.folder)
    try:
        yield held is not None
    finally:
        if held is not None:
            locks.folder_let_go(held)


def _shut(controller: state.Controller, device: str, control_dir: Path, connect: Connect | None) -> tuple[str, str]:
    """Why the controller refuses device's own folder at its hello, and what kept it from being asked (a controller
    unreachable or of another schema), said: both "" where it lets the device in."""
    try:
        agent = state.read(controller.folder / state.AGENTS / device, controller.controller)
        session = (connect or transport.connect)(agent, control_dir)
    except state.Unenrolled as unread:
        return unread.why, ""
    except transport.Lost as lost:
        if lost.refusal:
            return lost.why, ""
        named = {"controller": controller.controller, "address": controller.address, "why": lost.why}
        return "", transport.UNREACHABLE.format(**named)
    except transport.Skewed as skewed:
        return "", str(skewed)
    session.close()
    return "", ""


def held_device(controller: state.Controller) -> str | None:
    """The newest agent device whose whole folder is here, enrolled at controller; None where there is none."""
    found = _devices(controller)
    return max(found, key=lambda device: (found[device], device), default=None)


def _devices(controller: state.Controller) -> dict[str, float]:
    """Each agent device with a whole folder here for controller, and when its controller.json was written."""
    root = controller.folder / state.AGENTS
    try:
        names = os.listdir(root)
    except OSError:
        return {}
    found: dict[str, float] = {}
    for name in names:
        try:
            read = state.read(root / name, controller.controller)
        except state.Unenrolled:
            continue
        if read.device == name and state.DEVICE.fullmatch(name):
            found[name] = os.lstat(root / name / state.FILE).st_mtime
    return found


def registered(run: RunWords, values: Mapping[str, object], device: str) -> int:
    """aw mcp's own handler, given device as the agent device the server's runs are."""
    from claude_vm.engine import mcp

    given: dict[str, Any] = {name: values.get(name) for name in mcp.FIELDS}
    return mcp.mcp(run, device=device, **given)
