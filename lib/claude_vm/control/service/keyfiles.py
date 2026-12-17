"""The key files sshd reads for the bridge's and the jump's accounts (§16.11): a line for each device not revoked,
forcing its key to the bridge with its name, and one for each editor device with a permitopen for each machine it holds,
by its known address. A part outside its form is left out and said; check and lost, which the updater reads by its path
(the standard library and names.py alone), hold a line to its one form and find the keys a rewrite takes an address
from. written is the service's call of the updater's request that writes them and ends those keys' jump sessions."""

from __future__ import annotations

import base64
import binascii
import functools
import hashlib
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
FINGERPRINT: Final = re.compile(r"SHA256:[A-Za-z0-9+/]{43}")
ENDED: Final = "jump.ended"
UNREAD: Final = "jump.unread"
MISSED: Final = "jump.missed"

Files = Mapping[str, tuple[str, ...]]
Address = Callable[[str], object]


class Refused(ValueError):
    """A device's name or key, or a machine's address, outside its form: no line is made of it."""


class Unwritten(Exception):
    """The updater wrote no key file, or not each: its own words, or OUT_OF_FORM, and the jump's sessions it ended."""

    def __init__(self, said: str, ended: Ended | None = None) -> None:
        super().__init__(said)
        self.ended = ended or Ended(MappingProxyType({}), 0)


class Left(NamedTuple):
    """A part left out of the files: the device whose line it was, which part (NAME, KEY or ADDRESS), and the part, or,
    for a machine an editor holds whose address cannot be read, what address gave or raised, its name where None."""

    device: str
    part: str
    value: object


class Ended(NamedTuple):
    """What the updater ended at a rewrite that took an address from a key's jump line: the jump's sessions of each
    such key, by its fingerprint, how many sessions of the jump whose key it could not read, and how many of such a
    key whose end failed."""

    sessions: Mapping[str, int]
    unread: int
    missed: int = 0


class Ending(NamedTuple):
    """An audit row of the jump's sessions ended: the device whose key they were (None where no device has it), ENDED,
    and how many; or, the device None, UNREAD or MISSED and how many sessions' keys were not read or ends failed."""

    device: str | None
    outcome: str
    sessions: int


Send = Callable[[Files], Awaitable[Ended | None]]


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

    @property
    def machines(self) -> tuple[str, ...]: ...


class Key(NamedTuple):
    """A device not revoked, as the device table holds it, with the machines it holds where it is an editor."""

    name: str
    kind: str
    public_key: str
    machines: tuple[str, ...] = ()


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


def _opened(device: Enrolled, address: Address, left: list[Left]) -> list[str]:
    held: set[ipaddress.IPv4Address] = set()
    for machine in device.machines:
        try:
            found = address(machine)
        except Exception as error:
            left.append(Left(device.name, ADDRESS, error))
            continue
        try:
            held.add(_address(found))
        except Refused:
            left.append(Left(device.name, ADDRESS, machine if found is None else found))
    return [str(each) for each in sorted(held)]


def files(devices: Iterable[Enrolled], address: Address) -> Made:
    """Both files' lines, by path: a bridge line for each device, and a jump line for each editor device with a machine
    whose address is known (address(machine), a string), devices by name and addresses in order, each once; a device
    whose name or key is outside its form, an address outside it, and a machine whose address raises or is not given,
    left out and named in left."""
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
        opened = _opened(device, address, left) if device.kind == EDITOR else []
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


def fingerprint(key: str) -> str:
    """The SHA256 fingerprint of an OpenSSH public key line, as ssh-keygen -l prints it."""
    blob = binascii.a2b_base64(key.split(" ")[1], strict_mode=True)
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode("ascii").rstrip("=")


def _forwards(lines: Iterable[str]) -> dict[str, frozenset[str]]:
    found: dict[str, frozenset[str]] = {}
    for line in lines:
        held = JUMP_LINE.fullmatch(line)
        if held is not None:
            found.setdefault(held["key"], frozenset(OPENED.findall(held["opened"])))
    return found


def _printed(key: str) -> str | None:
    try:
        return fingerprint(key)
    except (ValueError, IndexError):
        return None


def lost(before: Iterable[str], after: Iterable[str]) -> frozenset[str]:
    """The fingerprints of the keys whose jump line in before forwards to an address their line in after does not, or
    that after has no line for; a key's first line of the jump's shape is read whole, its one form or not, as sshd
    reads it, one of no such shape as no line, and a key that has no fingerprint as none."""
    was, now = _forwards(before), _forwards(after)
    taken = (_printed(key) for key, opened in was.items() if not opened <= now.get(key, frozenset()))
    return frozenset(key for key in taken if key is not None)


def text(lines: Sequence[str]) -> str:
    """A key file's text: each line ended by a newline."""
    return "".join(f"{line}\n" for line in lines)


async def written(files: Files, path: str = names.UPDATER_SOCKET, seconds: float = ASKED) -> Ended:
    """files given to the updater's request on its socket at path, which writes each file that differs as root, within
    seconds: the jump's sessions it ended; Unwritten, with those, where it refuses or answers out of form (a line past
    ANSWER_MOST too), OSError or TimeoutError where it cannot be asked."""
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
    ended = _ended(said) if isinstance(said, dict) else Ended(MappingProxyType({}), 0)
    if isinstance(said, dict) and said.get("ok") is True:
        return ended
    refusal = said.get("said") if isinstance(said, dict) and said.get("ok") is False else None
    raise Unwritten(refusal if isinstance(refusal, str) else OUT_OF_FORM, ended)


def _ended(said: dict[str, object]) -> Ended:
    sessions, counts = said.get("ended"), [said.get("unread"), said.get("missed")]
    given = sessions.items() if isinstance(sessions, dict) else ()
    kept = {key: count for key, count in given if FINGERPRINT.fullmatch(key) and type(count) is int and count > 0}
    unread, missed = (count if type(count) is int and count > 0 else 0 for count in counts)
    return Ended(MappingProxyType(kept), unread, missed)


def _owners(keys: Sequence[str], connection: sqlite3.Connection) -> dict[str, str]:
    marks = ", ".join("?" * len(keys))
    rows = connection.execute(f"SELECT fingerprint, name FROM devices WHERE fingerprint IN ({marks})", tuple(keys))
    return dict(rows.fetchall())


def held(connection: sqlite3.Connection) -> Mapping[str, tuple[str, ...]]:
    """The machines each editor device not revoked holds, by the device's name, each device's in order."""
    rows = connection.execute(
        "SELECT devices.name, editor_machines.machine FROM editor_machines JOIN devices ON devices.id = "
        "editor_machines.device WHERE devices.revoked_at IS NULL AND devices.kind = ? ORDER BY 1, 2",
        (EDITOR,),
    )
    found: dict[str, tuple[str, ...]] = {}
    for device, machine in rows:
        found[device] = (*found.get(device, ()), machine)
    return MappingProxyType(found)


def kept(connection: sqlite3.Connection) -> tuple[Key, ...]:
    """The device table's devices not revoked that hold an SSH key, each editor with the machines it holds."""
    machines = held(connection)
    rows = connection.execute(
        "SELECT name, kind, public_key FROM devices WHERE revoked_at IS NULL AND public_key IS NOT NULL ORDER BY name"
    )
    return tuple(Key(name, kind, key, machines.get(name, ())) for name, kind, key in rows)


def _read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8") as present:
            return present.read()
    except (OSError, UnicodeDecodeError):
        return None


class Keyfiles:
    """The writer an enrolment, a revoke and an editor's machines call: under one lock, both files made whole from
    store's devices not revoked and each editor's machines at address's addresses, given to send (the updater's
    request), then each part left out to left and each Ending of what send ended to ended (the service's log and audit
    rows); a later call never sends older files. read is a file's present text, None where it cannot be read."""

    def __init__(
        self,
        store: Store,
        send: Send,
        address: Address,
        left: Callable[[Left], Awaitable[None]],
        read: Callable[[str], str | None] = _read,
        ended: Callable[[Ending], Awaitable[None]] | None = None,
    ) -> None:
        self.store = store
        self.send = send
        self.address = address
        self.left = left
        self.read = read
        self.ended = ended
        self._lock: asyncio.Lock | None = None

    async def __call__(self, devices: Sequence[object] = ()) -> None:
        await self._make(every=True)

    async def start(self) -> tuple[str, ...]:
        """At the service's start: the paths of the files that differ from the store's, both files sent where any
        does."""
        return await self._make(every=False)

    async def _make(self, every: bool) -> tuple[str, ...]:
        import asyncio

        self._lock = self._lock or asyncio.Lock()
        async with self._lock:
            made = files(await self.store.read(kept), self.address)
            stale = tuple(path for path, lines in made.files.items() if every or self.read(path) != text(lines))
            try:
                ended = await self.send(made.files) if stale else None
            except Unwritten as unwritten:
                await self._told(unwritten.ended)
                raise
            for part in made.left:
                await self.left(part)
            await self._told(ended)
        return stale

    async def _told(self, ended: Ended | None) -> None:
        if ended is None or self.ended is None:
            return
        owners = await self.store.read(functools.partial(_owners, tuple(ended.sessions))) if ended.sessions else {}
        for key, count in ended.sessions.items():
            await self.ended(Ending(owners.get(key), ENDED, count))
        for outcome, count in ((UNREAD, ended.unread), (MISSED, ended.missed)):
            if count:
                await self.ended(Ending(None, outcome, count))
