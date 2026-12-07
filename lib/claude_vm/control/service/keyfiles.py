"""The key files sshd reads for the bridge's and the jump's accounts (§16.11): a line for each device not revoked,
forcing its key to the bridge with its name, and a line for each editor device with one permitopen for each machine.
Each name, key and address is held to its form before a line is made, and check holds a line to its one form, which
the updater runs again before it writes a file: the standard library and names.py alone, read by its path there."""

from __future__ import annotations

import binascii
import ipaddress
import os
import re
import sys
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, NamedTuple, Protocol

if not __package__:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))))

from claude_vm.control import names

if TYPE_CHECKING:
    import sqlite3

    from claude_vm.control.service.store import Store

EDITOR: Final = "editor"
NOLOGIN: Final = "/usr/sbin/nologin"
PORT: Final = 22
DEVICE: Final = re.compile(r"[a-z0-9_]{1,40}")
KEY_TYPES: Final = frozenset(
    {
        "ssh-ed25519",
        "ssh-rsa",
        "ecdsa-sha2-nistp256",
        "ecdsa-sha2-nistp384",
        "ecdsa-sha2-nistp521",
        "sk-ssh-ed25519@openssh.com",
        "sk-ecdsa-sha2-nistp256@openssh.com",
    }
)
BASE64: Final = re.compile(r"[A-Za-z0-9+/]+={0,2}")
BRIDGE_HEAD: Final = f'restrict,command="{names.BRIDGE_COMMAND} '
JUMP_LINE: Final = re.compile(
    rf'restrict,port-forwarding,(?P<opened>(?:permitopen="[^"]*",)+)command="{re.escape(NOLOGIN)}" (?P<key>.*)'
)
OPENED: Final = re.compile(rf'permitopen="([^"]*):{PORT}",')

Files = Mapping[str, tuple[str, ...]]
Send = Callable[[Files], Awaitable[None]]


class Refused(ValueError):
    """A device's name or key, or a machine's address, outside its form: no line is made, and nothing is sent."""


class Enrolled(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def kind(self) -> str: ...

    @property
    def public_key(self) -> str: ...


class Key(NamedTuple):
    """A device not revoked, as the device table holds it."""

    name: str
    kind: str
    public_key: str


def _key(key: str) -> bool:
    kind, _, blob = key.partition(" ")
    if kind not in KEY_TYPES or BASE64.fullmatch(blob) is None:
        return False
    try:
        raw = binascii.a2b_base64(blob, strict_mode=True)
    except binascii.Error:
        return False
    size = int.from_bytes(raw[:4])
    canonical = binascii.b2a_base64(raw, newline=False) == blob.encode()
    return canonical and raw[4 : 4 + size] == kind.encode() and len(raw) > 4 + size


def _address(address: str) -> ipaddress.IPv4Address:
    try:
        return ipaddress.IPv4Address(address)
    except ValueError:
        raise Refused("a machine's address") from None


def bridge_line(device: str, key: str) -> str:
    """The bridge's line of device: its key forced to the bridge with its name, and nothing else allowed."""
    if DEVICE.fullmatch(device) is None:
        raise Refused("a device's name")
    if not _key(key):
        raise Refused("a device's key")
    return f'{BRIDGE_HEAD}{device}" {key}'


def jump_line(key: str, addresses: Sequence[str]) -> str:
    """The jump's line of an editor device's key: a forward to port 22 of each address, in order, and no session."""
    if not _key(key):
        raise Refused("a device's key")
    if not addresses:
        raise Refused("a machine's address")
    opened = "".join(f'permitopen="{_address(address)}:{PORT}",' for address in addresses)
    return f'restrict,port-forwarding,{opened}command="{NOLOGIN}" {key}'


def _machines(addresses: Iterable[str]) -> list[str]:
    return [str(held) for held in sorted({_address(address) for address in addresses})]


def files(devices: Iterable[Enrolled], addresses: Iterable[str]) -> Files:
    """Both files' lines, by path: a bridge line for each device and, where there is a machine, a jump line for each
    editor device, devices by name and addresses in order, each once; Refused where any part is outside its form."""
    machines = _machines(addresses)
    held = sorted(devices, key=lambda device: device.name)
    bridge = tuple(bridge_line(device.name, device.public_key) for device in held)
    editors = [device for device in held if device.kind == EDITOR] if machines else []
    jump = tuple(jump_line(device.public_key, machines) for device in editors)
    return MappingProxyType({names.AUTHORIZED_KEYS: bridge, names.JUMP_AUTHORIZED_KEYS: jump})


def check(path: str, line: str) -> bool:
    """Whether line is a line of the key file at path in its one form, as files makes one."""
    try:
        if path == names.AUTHORIZED_KEYS and line.startswith(BRIDGE_HEAD):
            device, _, key = line.removeprefix(BRIDGE_HEAD).partition('" ')
            return bridge_line(device, key) == line
        found = JUMP_LINE.fullmatch(line)
        if path == names.JUMP_AUTHORIZED_KEYS and found is not None:
            addresses = OPENED.findall(found["opened"])
            return addresses == _machines(addresses) and jump_line(found["key"], addresses) == line
    except Refused:
        return False
    return False


def text(lines: Sequence[str]) -> str:
    """A key file's text: each line ended by a newline."""
    return "".join(f"{line}\n" for line in lines)


def kept(connection: sqlite3.Connection) -> tuple[Key, ...]:
    """The device table's devices not revoked."""
    rows = connection.execute("SELECT name, kind, public_key FROM devices WHERE revoked_at IS NULL ORDER BY name")
    return tuple(Key(*row) for row in rows)


def _read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8") as present:
            return present.read()
    except (OSError, UnicodeDecodeError):
        return None


class Keyfiles:
    """The writer an enrolment and a revoke call with the devices left: both files made whole from them and the
    machines' addresses, then given to send, the updater's request that writes them; nothing is sent where a part is
    refused. read is a file's present text, None where it cannot be read."""

    def __init__(
        self, send: Send, machines: Callable[[], Iterable[str]], read: Callable[[str], str | None] = _read
    ) -> None:
        self.send = send
        self.machines = machines
        self.read = read

    async def __call__(self, devices: Sequence[Enrolled]) -> None:
        await self.send(files(devices, self.machines()))

    async def start(self, store: Store) -> tuple[str, ...]:
        """At the service's start: the paths of the files that differ from the device table's, both files sent where
        any does."""
        made = files(await store.read(kept), self.machines())
        stale = tuple(path for path, lines in made.items() if self.read(path) != text(lines))
        if stale:
            await self.send(made)
        return stale
