"""A client's state folder, `controller/` in the fleet's state folder: `controller.json` names the controller, its
address and this computer's device; `key` is the device's private key and `known_hosts` the controller's pinned host
key; `editor_key` is the editor device's key, and `agents/<device>/` an agent device's own folder of the same three,
which a run an agents' server started reaches the controller by, never the computer's. The folder is the account's
alone, and is read only where the fleet's record names that controller (§16.11)."""

from __future__ import annotations

import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.schema import patterns, printer
from claude_vm.schema.words import Line

if TYPE_CHECKING:
    from claude_vm.fleet.paths import Home
    from claude_vm.fleet.record import FleetRecord

FOLDER: Final = "controller"
FILE: Final = "controller.json"
KEY: Final = "key"
EDITOR_KEY: Final = "editor_key"
BOOTSTRAP_KEY: Final = "bootstrap_key"
KNOWN_HOSTS: Final = "known_hosts"
AGENTS: Final = "agents"
AGENT_DEVICE: Final = "AGENT_WAREHOUSE_MCP_DEVICE"
FORMAT: Final = 1
FIELDS: Final = frozenset({"format", "controller", "address", "device"})
FILE_MOST: Final = 4096
USER: Final = names.BRIDGE
DEVICE: Final = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
UNENROLLED: Final = (
    "error: the fleet's record names the controller {controller}, and {folder} does not say how this computer reaches"
    " it ({why}): nothing is run"
)

AGENTLESS: Final = (
    "error: the fleet's record names the controller {controller}, and this agents' server has no agent device there"
    " to ask it as, which {mcp} at this computer enrols behind a person's approval: nothing is run"
)
AGENT_UNREAD: Final = (
    "error: the fleet's record names the controller {controller}, and this agents' server's agent device {device} has"
    " no whole folder at {folder} ({why}): {mcp} at this computer enrols another behind a person's approval: nothing is"
    " run"
)


class Unenrolled(ValueError):
    """The record names a controller this computer has no whole state folder for: the sentence says why, and why the
    reason alone."""

    def __init__(self, sentence: str, why: str = "") -> None:
        super().__init__(sentence)
        self.why = why


@dataclass(frozen=True)
class Controller:
    """The controller a client reaches: its ID, its address, this computer's device, and the state folder."""

    controller: str
    address: str
    device: str
    folder: Path

    @property
    def key(self) -> Path:
        return self.folder / KEY

    @property
    def known_hosts(self) -> Path:
        return self.folder / KNOWN_HOSTS

    @property
    def editor_key(self) -> Path:
        return self.folder / EDITOR_KEY


def folder(where: Home) -> Path:
    """The client's state folder in the fleet's home where."""
    return where.state / FOLDER


def switch(where: Home, record: FleetRecord | None, agent: str | None = None) -> Controller | None:
    """The controller record names, read from where's state folder, or from agent's own folder in it where agent is
    given (an agents' server's run); None where record names none. Unenrolled where the folder is missing, not the
    account's alone, names another controller or another device, or agent is given and names no device."""
    from claude_vm.fleet.record import NONE

    if record is None or record.controller == NONE:
        return None
    if agent is None:
        return read(folder(where), record.controller)
    if not DEVICE.fullmatch(agent):
        raise Unenrolled(printer.said(AGENTLESS, {"controller": record.controller, "mcp": Line("mcp")}))
    at = folder(where) / AGENTS / agent
    try:
        found = read(at, record.controller)
    except Unenrolled as unread:
        why = unread.why
    else:
        if found.device == agent:
            return found
        why = "it names another device"
    named = {"controller": record.controller, "device": agent, "folder": at, "why": why, "mcp": Line("mcp")}
    raise Unenrolled(printer.said(AGENT_UNREAD, named))


def read(at: Path, controller: str) -> Controller:
    """The controller at says, held to be controller; Unenrolled with the reason otherwise."""

    def unenrolled(why: str) -> Unenrolled:
        return Unenrolled(UNENROLLED.format(controller=controller, folder=at, why=why), why)

    if any(ch in str(at) for ch in '%"') or any(ord(ch) < 32 or ord(ch) == 127 for ch in str(at)):
        raise unenrolled("its path holds a %, a double quote or a control character, which ssh cannot be given")
    try:
        held = os.lstat(at)
    except OSError:
        raise unenrolled("it is missing") from None
    if not stat.S_ISDIR(held.st_mode) or held.st_uid != os.geteuid() or held.st_mode & 0o077:
        raise unenrolled("it is not a folder of this account's alone")
    said = _file(at / FILE)
    if said is None:
        raise unenrolled(f"its {FILE} cannot be read")
    if set(said) != FIELDS or said["format"] != FORMAT:
        raise unenrolled(f"its {FILE} is not of format {FORMAT}")
    address, device, named = said["address"], said["device"], said["controller"]
    if not (isinstance(address, str) and address and not address.startswith("-") and patterns.full("address", address)):
        raise unenrolled("its address is not a host's name or an IP address")
    if not (isinstance(device, str) and DEVICE.fullmatch(device)):
        raise unenrolled("its device is not a device's name")
    if named != controller:
        raise unenrolled("it names another controller")
    for name in (KEY, KNOWN_HOSTS):
        if _file(at / name, parsed=False) is None:
            raise unenrolled(f"its {name} is not a file of this account's alone")
    return Controller(controller, address, device, at)


def held(path: Path) -> bool:
    """Whether path is a regular file of the account's alone, opened through no link."""
    return _file(path, parsed=False) is not None


def _file(path: Path, parsed: bool = True) -> dict[str, object] | None:
    try:
        handle = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    except OSError:
        return None
    with os.fdopen(handle, "rb") as stream:
        held = os.fstat(handle)
        if not stat.S_ISREG(held.st_mode) or held.st_uid != os.geteuid() or held.st_mode & 0o077:
            return None
        if not parsed:
            return {}
        text = stream.read(FILE_MOST + 1)
    try:
        found = json.loads(text) if len(text) <= FILE_MOST else None
    except (ValueError, RecursionError):
        return None
    return found if isinstance(found, dict) else None
