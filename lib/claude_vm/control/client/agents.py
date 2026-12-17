"""aw mcp at a controller's client (§16.11): the agents' server registered with an agent device of its own, never as
this computer: the newest agent device's folder made here already, else one enrolled now, behind a person's approval,
by control --add-device agent's road; the server then gives every run it starts that device (state.AGENT_DEVICE)."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any, Final

from claude_vm.control.client import control, state, transport
from claude_vm.schema.words import EXITS

if TYPE_CHECKING:
    from claude_vm.cli.before import RunWords

KIND: Final = "agent"
KEPT: Final = "The agents' server asks the controller {controller} as its agent device {device}, enrolled here already."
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
) -> int:
    """aw mcp at a client of controller: its exit status. A removal, and a registration shown, enrol nothing."""
    out, err = out or sys.stdout, err or sys.stderr
    held = held_device(controller)
    if values.get("remove") or values.get("show"):
        return (register or registered)(run, values, held or "")
    named = {"controller": controller.controller}
    if held is not None:
        print(KEPT.format(device=held, **named), file=out)
        return (register or registered)(run, values, held)
    before = set(_devices(controller))
    status = control.asked(controller, control_dir, {control.ADD_DEVICE: KIND}, connect=connect, out=out, err=err)
    if status != EXITS["done"]:
        return status
    made = sorted(set(_devices(controller)) - before)
    if len(made) != 1:
        print(UNMADE.format(**named), file=err)
        return EXITS["failed"]
    return (register or registered)(run, values, made[0])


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
