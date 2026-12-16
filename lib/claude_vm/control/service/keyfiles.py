"""The key files sshd reads for the bridge's and the jump's accounts (§16.11): a line for each device not revoked,
forcing its key to the bridge with its name, and a line for each editor device with one permitopen for each of its
machines. A name, key or address outside its form is left out and said; check holds a line to its one form, which the
updater runs again before it writes a file: the standard library and names.py alone, read by its path there. written
is the service's call of the updater's request that writes them."""

from __future__ import annotations

import binascii
import ipaddress
import json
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
    import asyncio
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
NAME: Final = "a device's name"
KEY: Final = "a device's key"
ADDRESS: Final = "a machine's address"
REQUEST: Final = "keyfiles"
ASKED: Final = 30.0
ANSWER_MOST: Final = 1 << 16
OUT_OF_FORM: Final = "The updater answered out of form."

Files = Mapping[str, tuple[str, ...]]
Send = Callable[[Files], Awaitable[None]]
Machines = Callable[[str], Sequence[object]]


class Refused(ValueError):
    """A device's name or key, or a machine's address, outside its form: no line is made of it."""


class Unwritten(Exception):
    """The updater wrote no key file: its own words, or OUT_OF_FORM."""


class Left(NamedTuple):
    """A part left out of the files: the device whose line it was, which part (NAME, KEY or ADDRESS), and the part, or,
    for an editor's machines that cannot be read, what machines gave or raised."""

    device: str
    part: str
    value: object


class Made(NamedTuple):
    """Both files' lines, by path, and the parts left out of them."""

    files: Files
    left: tuple[Left, ...]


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


def _address(address: object) -> ipaddress.IPv4Address:
    if not isinstance(address, str):
        raise Refused(ADDRESS)
    try:
        held = ipaddress.IPv4Address(address)
    except ValueError:
        raise Refused(ADDRESS) from None
    unreachable = held.is_loopback or held.is_unspecified or held.is_multicast or held.is_link_local
    if unreachable or held.is_reserved:
        raise Refused(ADDRESS)
    return held


def bridge_line(device: str, key: str) -> str:
    """The bridge's line of device: its key forced to the bridge with its name, and nothing else allowed."""
    if not isinstance(device, str) or DEVICE.fullmatch(device) is None:
        raise Refused(NAME)
    if not isinstance(key, str) or not _key(key):
        raise Refused(KEY)
    return f'{BRIDGE_HEAD}{device}" {key}'


def jump_line(key: str, addresses: Sequence[str]) -> str:
    """The jump's line of an editor device's key: a forward to port 22 of each address, in order, and no session."""
    if not isinstance(key, str) or not _key(key):
        raise Refused(KEY)
    if not addresses:
        raise Refused(ADDRESS)
    opened = "".join(f'permitopen="{_address(address)}:{PORT}",' for address in addresses)
    return f'restrict,port-forwarding,{opened}command="{NOLOGIN}" {key}'


def _machines(addresses: Iterable[object]) -> list[str]:
    return [str(held) for held in sorted({_address(address) for address in addresses})]


def _opened(device: str, machines: Machines, left: list[Left]) -> list[str]:
    try:
        found = machines(device)
        addresses = tuple(found) if isinstance(found, (list, tuple)) else None
    except Exception as error:
        left.append(Left(device, ADDRESS, error))
        return []
    if addresses is None:
        left.append(Left(device, ADDRESS, found))
        return []
    held: set[ipaddress.IPv4Address] = set()
    for address in addresses:
        try:
            held.add(_address(address))
        except Refused:
            left.append(Left(device, ADDRESS, address))
    return [str(address) for address in sorted(held)]


def files(devices: Iterable[Enrolled], machines: Machines) -> Made:
    """Both files' lines, by path: a bridge line for each device, and a jump line for each editor device with a machine
    (machines(name), a list or tuple of its addresses), devices by name and addresses in order, each once; a device
    whose name or key is outside its form, an address outside it, and an editor's machines that raise or give no list
    or tuple, left out and named in left."""
    bridge: list[str] = []
    jump: list[str] = []
    left: list[Left] = []
    for device in sorted(devices, key=lambda device: device.name):
        try:
            bridge.append(bridge_line(device.name, device.public_key))
        except Refused as refused:
            part = refused.args[0]
            left.append(Left(device.name, part, device.name if part == NAME else device.public_key))
            continue
        opened = _opened(device.name, machines, left) if device.kind == EDITOR else []
        if opened:
            jump.append(jump_line(device.public_key, opened))
    held = MappingProxyType({names.AUTHORIZED_KEYS: tuple(bridge), names.JUMP_AUTHORIZED_KEYS: tuple(jump)})
    return Made(held, tuple(left))


def check(path: object, line: object) -> bool:
    """Whether line is a line of the key file at path in its one form, as files makes one; False for a non-string."""
    if not isinstance(path, str) or not isinstance(line, str):
        return False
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


async def written(files: Files, path: str = names.UPDATER_SOCKET, seconds: float = ASKED) -> None:
    """files given to the updater's request on its socket at path, which writes each file that differs as root, within
    seconds; Unwritten where it refuses or answers out of form (a line past ANSWER_MOST too), OSError or TimeoutError
    where it cannot be asked."""
    import asyncio

    asked = {"request": REQUEST, "files": {each: list(lines) for each, lines in files.items()}}
    async with asyncio.timeout(seconds):
        reader, writer = await asyncio.open_unix_connection(path, limit=ANSWER_MOST)
        try:
            writer.write(json.dumps(asked).encode() + b"\n")
            await writer.drain()
            try:
                line = await reader.readline()
            except ValueError:
                line = b""
        finally:
            writer.close()
    try:
        said = json.loads(line)
    except ValueError:
        said = None
    if isinstance(said, dict) and said.get("ok") is True:
        return
    refusal = said.get("said") if isinstance(said, dict) and said.get("ok") is False else None
    raise Unwritten(refusal if isinstance(refusal, str) else OUT_OF_FORM)


def kept(connection: sqlite3.Connection) -> tuple[Key, ...]:
    """The device table's devices not revoked that hold an SSH key."""
    rows = connection.execute(
        "SELECT name, kind, public_key FROM devices WHERE revoked_at IS NULL AND public_key IS NOT NULL ORDER BY name"
    )
    return tuple(Key(*row) for row in rows)


def _read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8") as present:
            return present.read()
    except (OSError, UnicodeDecodeError):
        return None


class Keyfiles:
    """The writer an enrolment and a revoke call: under one lock, both files made whole from store's devices not
    revoked and machines, given to send (the updater's request that writes them), then each part left out to left
    (the service's log and audit row); the devices a caller passes are not read, so a later call never sends older
    files. read is a file's present text, None where it cannot be read."""

    def __init__(
        self,
        store: Store,
        send: Send,
        machines: Machines,
        left: Callable[[Left], Awaitable[None]],
        read: Callable[[str], str | None] = _read,
    ) -> None:
        self.store = store
        self.send = send
        self.machines = machines
        self.left = left
        self.read = read
        self._lock: asyncio.Lock | None = None

    async def __call__(self, devices: Sequence[Enrolled] = ()) -> None:
        await self._make(every=True)

    async def start(self) -> tuple[str, ...]:
        """At the service's start: the paths of the files that differ from the store's, both files sent where any
        does."""
        return await self._make(every=False)

    async def _make(self, every: bool) -> tuple[str, ...]:
        import asyncio

        self._lock = self._lock or asyncio.Lock()
        async with self._lock:
            made = files(await self.store.read(kept), self.machines)
            stale = tuple(path for path, lines in made.files.items() if every or self.read(path) != text(lines))
            if stale:
                await self.send(made.files)
            for part in made.left:
                await self.left(part)
        return stale
