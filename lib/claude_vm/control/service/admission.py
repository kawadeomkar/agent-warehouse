"""Admission: a peer of the API's socket is admitted by its account, read when it connects, to its role's frozen set of
methods; the bridge's peer must first attach a device, whose kind narrows the set again; a request of the page is
admitted by its session's device to the page's set. A revoke marks the device, closes its connections and has the key
file rewritten without it (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import enum
import functools
import ipaddress
import pwd
import socket
import sqlite3
import struct
import sys
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Protocol

from claude_vm.control import names, restore
from claude_vm.control.job.status_read import REFRESH, SHOWN
from claude_vm.control.names import Role
from claude_vm.control.service import api, jobs, retiring
from claude_vm.control.service.api import ATTACH, FLEET_OPTED, HELLO, TAKEN, Caller, Operation
from claude_vm.control.service.approvals import APPROVE, GET, READ, REFUSE
from claude_vm.control.service.approvals import WAITING as APPROVALS
from claude_vm.control.service.controller import ADD, ENROL, FIRST, REBOOT, SET, UPDATE
from claude_vm.control.service.controls import (
    DEVICES,
    FREE,
    LISTED,
    MACHINES,
    RELEASED,
    REMOVE,
    REVIEWED,
    RUNNING,
    TRAIL,
)
from claude_vm.control.service.credentials import REMOVE as SECRET_REMOVE
from claude_vm.control.service.credentials import REPLACE
from claude_vm.control.service.health import HEALTH
from claude_vm.control.service.inbox import READ as INBOX
from claude_vm.control.service.jobs import CANCEL, FOLLOW
from claude_vm.control.service.lists import HOST, VAULT
from claude_vm.control.service.notices import SUBSCRIBE, UNSUBSCRIBE
from claude_vm.control.service.passkeys import LINK, REVOKE, SIGNERS
from claude_vm.control.service.retiring import DRAINED, GIVEN_UP, HOLD, LIFT, TOLD
from claude_vm.control.service.road import ROAD
from claude_vm.control.service.saves import COLLECTED, KEEP, KEPT, LIST, NAME, UNKEEP
from claude_vm.control.service.schedule import KICK
from claude_vm.control.service.setup import ANSWER, TASKS
from claude_vm.control.service.signins import CANCEL as STOP
from claude_vm.control.service.signins import COMPLETE, START
from claude_vm.control.service.signins import READ as ATTEMPT
from claude_vm.schema.words import VERBS

if TYPE_CHECKING:
    import asyncio

    from claude_vm.control.service.store import Store

LINUX_UCRED: Final = struct.Struct("=iII")
DARWIN_SOL_LOCAL: Final = 0
DARWIN_LOCAL_PEERCRED: Final = 1
DARWIN_XUCRED: Final = struct.Struct("=II")
DARWIN_XUCRED_SIZE: Final = 76
API_ROLES: Final = (Role.ROOT, Role.JOB, Role.BRIDGE)
ATTACH_MEMBERS: Final = frozenset({"jsonrpc", "method", "params"})
ATTACH_PARAMS: Final = ("device", "key", "from", "channel")
BULK: Final = "bulk"
REVOKE_LIFTS: Final = "its holding computer revoked"
CHANNELS: Final = frozenset({"api", BULK})


class Kind(enum.StrEnum):
    """A device's kind, as the store's devices table holds it."""

    COMPUTER = "computer"
    AGENT = "agent"
    EDITOR = "editor"


class Barred(enum.StrEnum):
    """The four kinds of thing the page may not call: what needs the administrator's credential, the first device's
    enrolment and an export's import, what carries a secret or a code, and the computer's own features."""

    ADMINISTRATOR = "administrator"
    ENROLMENT = "enrolment"
    SECRET = "secret"
    LAPTOP = "laptop"


BARRED: Final = MappingProxyType(
    {
        Barred.ADMINISTRATOR: frozenset({"init", "control"}),
        Barred.ENROLMENT: frozenset({"init"}),
        Barred.SECRET: frozenset({"vault"}),
        Barred.LAPTOP: frozenset({"code", "control", "help", "host", "install", "mcp", "release"}),
    }
)
PERSONS: Final = frozenset(VERBS).difference(*BARRED.values())


@dataclass(frozen=True)
class Methods:
    """What a role, a device's kind or the page is admitted to: own, the service's methods of no verb, and, where
    persons is true, every operation of a verb of PERSONS."""

    own: frozenset[str]
    persons: bool = False


ROLES: Final = MappingProxyType(
    {
        Role.ROOT: Methods(frozenset({HELLO, KICK, LINK, FIRST, SIGNERS, KEEP})),
        Role.JOB: Methods(frozenset({HELLO, FLEET_OPTED})),
        Role.BRIDGE: Methods(
            frozenset(
                {HELLO, FOLLOW, CANCEL, HEALTH, START, COMPLETE, READ, UPDATE, REBOOT, ADD, ENROL, SET, LIST, COLLECTED}
            )
            | {VAULT, HOST, REPLACE, REVIEWED, RELEASED, LISTED, ROAD, ATTEMPT, STOP, HOLD, DRAINED, LIFT, TOLD}
            | {GIVEN_UP, retiring.REKEY}
            | {names.MAKE_GITHUB_APP, names.COMPLETE_GITHUB_APP, names.TAKE_MACHINE, TAKEN}
            | {names.SCAN_MACHINE, names.PROVE_MACHINE, names.RETIRE_HANDED, names.RETIRE_KEYED}
            | {names.START_TAILSCALE, names.CHECK_TAILSCALE, names.RENEW_GITHUB}
            | {names.LIST_GITHUB}
            | {SECRET_REMOVE},
            persons=True,
        ),
    }
)
KINDS: Final = MappingProxyType(
    {
        Kind.COMPUTER: Methods(
            frozenset(
                {HELLO, FOLLOW, CANCEL, HEALTH, START, COMPLETE, READ, UPDATE, REBOOT, ADD, ENROL, SET, LIST, COLLECTED}
            )
            | {VAULT, HOST, REPLACE, REVIEWED, RELEASED, LISTED, ROAD, ATTEMPT, STOP, HOLD, DRAINED, LIFT, TOLD}
            | {GIVEN_UP, retiring.REKEY}
            | {names.MAKE_GITHUB_APP, names.COMPLETE_GITHUB_APP, names.TAKE_MACHINE, TAKEN}
            | {names.SCAN_MACHINE, names.PROVE_MACHINE, names.RETIRE_HANDED, names.RETIRE_KEYED}
            | {names.START_TAILSCALE, names.CHECK_TAILSCALE, names.RENEW_GITHUB}
            | {names.LIST_GITHUB}
            | {SECRET_REMOVE},
            persons=True,
        ),
        Kind.AGENT: Methods(frozenset({HELLO, FOLLOW, CANCEL, HEALTH, START, READ, HOST, ATTEMPT}), persons=True),
        Kind.EDITOR: Methods(frozenset({HELLO})),
    }
)
PAGE: Final = Methods(
    frozenset(
        {HELLO, HEALTH, GET, APPROVE, START, COMPLETE, ATTEMPT, STOP, FOLLOW, CANCEL, REVOKE}
        | {REBOOT, ADD, ENROL, DEVICES, TRAIL, RUNNING, MACHINES, REMOVE}
        | {TASKS, ANSWER, names.CHECK_API_KEY, SUBSCRIBE}
        | {REPLACE, FREE}
        | {KEPT, UNKEEP, LIFT}
        | {REFRESH}
        | {names.LIST_GITHUB}
        | {APPROVALS, REFUSE}
        | {names.START_TAILSCALE, names.CHECK_TAILSCALE, names.RENEW_GITHUB}
        | {INBOX}
        | {SECRET_REMOVE}
        | {UNSUBSCRIBE}
    ),
    persons=True,
)
REVIEWING: Final = frozenset({HELLO, DEVICES, REVOKE, REMOVE, GET, APPROVE, REVIEWED, SHOWN} | {APPROVALS, REFUSE})

Seat = tuple[Role, Kind | None]


def table(operations: Mapping[str, Operation]) -> Mapping[Seat, frozenset[str]]:
    """The methods of operations each caller is admitted to: (role, None) for root and a job, (bridge, kind) for a
    device the bridge attached, the role's set narrowed by its kind's, and (service, None) for the page."""
    persons = frozenset(operation.method for operation in operations.values() if operation.verb in PERSONS)

    def of(methods: Methods) -> frozenset[str]:
        return methods.own | persons if methods.persons else methods.own

    seats: dict[Seat, frozenset[str]] = {(role, None): of(ROLES[role]) for role in (Role.ROOT, Role.JOB)}
    for kind, methods in KINDS.items():
        seats[Role.BRIDGE, kind] = of(ROLES[Role.BRIDGE]) & of(methods)
    seats[Role.SERVICE, None] = of(PAGE)
    return MappingProxyType(seats)


class Peer(Protocol):
    def getsockopt(self, level: int, option: int, length: int, /) -> bytes: ...


def peer_uid(sock: Peer) -> int:
    """The uid of the account at the other end of a connected Unix socket, as the kernel recorded it at connect."""
    if sys.platform == "darwin":
        given = sock.getsockopt(DARWIN_SOL_LOCAL, DARWIN_LOCAL_PEERCRED, DARWIN_XUCRED_SIZE)
        return DARWIN_XUCRED.unpack_from(given)[1]
    return LINUX_UCRED.unpack(sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, LINUX_UCRED.size))[1]


def _uid(account: str) -> int:
    return pwd.getpwnam(account).pw_uid


def accounts(uid: Callable[[str], int] = _uid, roles: Sequence[Role] = API_ROLES) -> Mapping[int, Role]:
    """The role of each uid a peer of a socket can have, of roles (the API's by default), its account's read by uid
    (the account database's); KeyError where an account is missing, ValueError where two roles' accounts share a uid."""
    found: dict[int, Role] = {}
    for role in roles:
        number = uid(names.ROLE_ACCOUNTS[role])
        if number in found:
            raise ValueError(f"{names.ROLE_ACCOUNTS[role]} shares its uid with {names.ROLE_ACCOUNTS[found[number]]}")
        found[number] = role
    return MappingProxyType(found)


@dataclass(frozen=True)
class Attach:
    """The bridge's first line: the device its key is forced to, the key's fingerprint, the client's address and the
    channel, with the save a bulk channel collects."""

    device: str
    key: str
    address: str
    channel: str
    save: str | None = None


def attachment(line: bytes, channels: frozenset[str] = CHANNELS) -> Attach | None:
    """The bridge's attach in line, a JSON-RPC message of no ID whose method is bridge.attach and whose arguments are
    exactly ATTACH_PARAMS, each a string, the address an IP address and the channel one of channels (the API's or the
    bulk channel's by default), a bulk channel's with the save it collects beside them; None for any other line."""
    try:
        members = api._members(api._parse(line))
    except api.Refused:
        return None
    if members is None or members.keys() != ATTACH_MEMBERS or members["method"] != ATTACH:
        return None
    params = api._members(members["params"])
    if members["jsonrpc"] != api.JSONRPC or params is None:
        return None
    given = params.pop("save", None) if params.get("channel") == BULK else None
    save = given if isinstance(given, str) and NAME.fullmatch(given) else None
    if params.keys() != set(ATTACH_PARAMS) or (params["channel"] == BULK) != (save is not None):
        return None
    device, key, address, channel = (params[name] for name in ATTACH_PARAMS)
    if not (isinstance(device, str) and isinstance(key, str) and isinstance(address, str) and isinstance(channel, str)):
        return None
    try:
        ipaddress.ip_address(address)
    except ValueError:
        return None
    return Attach(device, key, address, channel, save) if channel in channels else None


@dataclass(frozen=True)
class Device:
    """A device as the bridge's key file is written from: its name, kind, public key and the key's fingerprint."""

    name: str
    kind: str
    public_key: str
    fingerprint: str


class Connection(Protocol):
    def close(self) -> None: ...

    def is_closing(self) -> bool: ...


Rewrite = Callable[[Sequence[Device]], Awaitable[None]]
Revoked = Callable[[str], Awaitable[None]]


def _now() -> int:
    return int(time.time())


class Admission:
    """Admits each connection of api's socket and each request of the page, by the table of api's registry, the
    devices and sessions of store and the roles of accounts (by uid); rewrite, L8's writer of the bridge's key file, is
    given the devices left after a revoke, and revoked, where given, the device revoked. A peer of no role is admitted
    to nothing."""

    def __init__(
        self,
        served: api.Api,
        store: Store,
        accounts: Mapping[int, Role],
        rewrite: Rewrite,
        clock: Callable[[], int] = _now,
        revoked: Revoked | None = None,
        audit: jobs.Audit | None = None,
    ) -> None:
        self.api = served
        self.store = store
        self.accounts = accounts
        self.rewrite = rewrite
        self.clock = clock
        self.revoked = revoked
        self.audit = audit
        self.table = table(served.operations)
        self._open: dict[str, set[Connection]] = {}

    async def admit(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> Caller | None:
        """The caller of a connection, by its peer's uid; for the bridge's, by the device its first line attaches, or
        None, the connection to be closed, where that line is no attach of a device admission takes."""
        import asyncio

        uid = peer_uid(writer.get_extra_info("socket"))
        role = self.accounts.get(uid)
        if role is None:
            return Caller(frozenset(), uid)
        if role is not Role.BRIDGE:
            return Caller(self.table[role, None], uid, role)
        try:
            line = await reader.readuntil(b"\n")
        except (asyncio.LimitOverrunError, asyncio.IncompleteReadError):
            line = b""
        return await self.attach(line, writer.transport, uid)

    async def attach(self, line: bytes, connection: Connection, uid: int | None = None) -> Caller | None:
        """The caller of the bridge's connection whose first line is line: its device's, admitted to the bridge's set
        narrowed by the device's kind; None, audited, where line is no attach, its device is unknown, revoked or of
        another key, or its connection closed meanwhile, being the device's from before the read, as a revoke sees."""
        stated = attachment(line)
        if stated is not None:
            device = stated.device
            self.hold(device, connection)
            row, owed = await self.store.read(functools.partial(_attached, device))
            if row is not None and row[1] == stated.key and row[2] is None and not connection.is_closing():
                kind = Kind(row[0])
                if stated.save is not None and kind is Kind.COMPUTER:
                    return Caller(frozenset(), uid, Role.BRIDGE, device, save=stated.save)
                if stated.save is None:
                    methods = self.table[Role.BRIDGE, kind]
                    agent = kind is Kind.AGENT
                    review = None if owed is None else REVIEWING
                    return Caller(methods, uid, Role.BRIDGE, device, agent=agent, review=review)
            self.drop(device, connection)
        await self.api.not_admitted(Caller(frozenset(), uid, Role.BRIDGE), ATTACH)
        return None

    def hold(self, device: str, connection: Connection) -> None:
        """connection held open under device, which its revoke closes, until dropped."""
        opened = {other for other in self._open.get(device, ()) if not other.is_closing()}
        self._open[device] = opened | {connection}

    def drop(self, device: str, connection: Connection) -> None:
        """connection no longer held under device."""
        left = self._open.get(device, set()) - {connection}
        if left:
            self._open[device] = left
        else:
            self._open.pop(device, None)

    async def page(self, session: bytes, node: str) -> Caller | None:
        """The caller of a request of the page from the tailnet node node whose session's digest is session: its
        device's, admitted to the page's set; None where no such session is current, it was made from another node,
        or its device is revoked or is not that node's; while a rebuild's review is owed, the review's alone. It
        carries the session's expiry."""
        row, owed = await self.store.read(functools.partial(_paged, session, node, self.clock()))
        if row is None:
            return None
        review = None if owed is None else REVIEWING
        return Caller(self.table[Role.SERVICE, None], None, Role.SERVICE, row[0], review=review, expires_at=row[1])

    async def node(self, node: str) -> str | None:
        """The name of the device not revoked whose tailnet node's stable ID is node; None where there is none."""
        row = await self.store.read(functools.partial(_node, node))
        return None if row is None else row[0]

    async def kind(self, device: str) -> Kind | None:
        """The kind of device where it is not revoked; None where there is no such device."""
        row = await self.store.read(functools.partial(_kind, device))
        return None if row is None else Kind(row[0])

    async def revoke(self, device: str, marked: bool = False) -> bool:
        """Marks device revoked, closes its open connections, gives revoked the device, then rewrite the devices left,
        the second whether or not the first raised; False, and neither called, where no device of that name was left
        to revoke. Where marked, device was marked revoked already, in the transaction that checked it may be."""
        revoking = functools.partial(_revoke, device, self.clock(), marked, self.audit)
        marked, kept = await self.store.write(revoking)
        for connection in self._open.pop(device, set()):
            connection.close()
        if marked:
            try:
                if self.revoked is not None:
                    await self.revoked(device)
            finally:
                await self.rewrite(kept)
        return marked


def _device(name: str, connection: sqlite3.Connection) -> tuple[str, str, int | None] | None:
    return connection.execute("SELECT kind, fingerprint, revoked_at FROM devices WHERE name = ?", (name,)).fetchone()


def _attached(name: str, connection: sqlite3.Connection) -> tuple[tuple[str, str, int | None] | None, str | None]:
    return _device(name, connection), restore.reviewing(connection)


def _paged(
    digest: bytes, node: str, now: int, connection: sqlite3.Connection
) -> tuple[tuple[str, int] | None, str | None]:
    return _session(digest, node, now, connection), restore.reviewing(connection)


def _kind(name: str, connection: sqlite3.Connection) -> tuple[str] | None:
    return connection.execute("SELECT kind FROM devices WHERE name = ? AND revoked_at IS NULL", (name,)).fetchone()


def _node(node: str, connection: sqlite3.Connection) -> tuple[str] | None:
    return connection.execute("SELECT name FROM devices WHERE node = ? AND revoked_at IS NULL", (node,)).fetchone()


def _session(digest: bytes, node: str, now: int, connection: sqlite3.Connection) -> tuple[str, int] | None:
    return connection.execute(
        "SELECT devices.name, sessions.expires_at FROM sessions JOIN devices ON devices.id = sessions.device "
        "WHERE sessions.digest = ? AND sessions.node = ? AND devices.node = sessions.node "
        "AND sessions.expires_at > ? AND devices.revoked_at IS NULL",
        (digest, node, now),
    ).fetchone()


def _revoke(
    name: str, now: int, already: bool, audit: jobs.Audit | None, connection: sqlite3.Connection
) -> tuple[bool, tuple[Device, ...]]:
    retiring.revoked_hold(connection, name, now, audit, REVOKE_LIFTS)
    if already:
        query = "SELECT count(*) FROM devices WHERE name = ? AND revoked_at IS NOT NULL"
        marked = connection.execute(query, (name,)).fetchone()[0]
    else:
        query = "UPDATE devices SET revoked_at = ? WHERE name = ? AND revoked_at IS NULL"
        marked = connection.execute(query, (now, name)).rowcount
    connection.execute(
        "DELETE FROM enrolments WHERE device IN (SELECT id FROM devices WHERE name = ? AND revoked_at IS NOT NULL)",
        (name,),
    )
    kept = connection.execute(
        "SELECT name, kind, public_key, fingerprint FROM devices "
        "WHERE revoked_at IS NULL AND public_key IS NOT NULL ORDER BY name"
    ).fetchall()
    return marked == 1, tuple(Device(*row) for row in kept)
