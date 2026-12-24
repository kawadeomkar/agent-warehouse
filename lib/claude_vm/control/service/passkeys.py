"""The page's ceremonies: a sign-in by a passkey of the node's own device, a fresh assertion before the store's unlock,
a first passkey enrolled by a one-time link root mints for a node, the devices whose passkeys sign, root's to read, and
a device revoked behind an approval; every
assertion is checked by the approvals' one check, in the service's process (docs/architecture/engine/11-control.md
§16.11)."""

from __future__ import annotations

import functools
import hashlib
import re
import secrets
import sqlite3
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from claude_vm.control import restore
from claude_vm.control.names import Role
from claude_vm.control.service import api, approvals, jobs
from claude_vm.control.service.audit import ADMITTED
from claude_vm.control.service.keyfiles import DEVICE
from claude_vm.control.service.page import session
from claude_vm.control.service.page.guard import STABLE_ID
from claude_vm.schema import printer
from claude_vm.schema.words import Line

if TYPE_CHECKING:
    from claude_vm.control.service.store import Store

LINK: Final = "enrol.link"
SIGNERS: Final = "enrol.signers"
REVOKE: Final = "device.revoke"
SIGNIN: Final = "signin"
UNLOCK: Final = "unlock"
ENROL: Final = "enrol"
ENDED: Final = "enrol.end"
LIFE: Final = 300
LINK_LIFE: Final = 600
LINK_BYTES: Final = 16
ATTEMPTS: Final = 5
CHALLENGE: Final = 32
HELD_MOST: Final = 4
CODE_LETTERS: Final = "ACDEFGHJKMNPQRTUVWXY34679"
CODE_LENGTH: Final = 6
TOKEN: Final = re.compile(r"[A-Za-z0-9_-]{22}")
CEREMONY: Final = re.compile(r"[0-9a-f]{32}")
SERVICE: Final = str(Role.SERVICE)
UNKNOWN: Final = "enrol.unknown"
NODE: Final = "enrol.node"
BEGUN: Final = "signin.unknown"
NONE: Final = "signin.none"
UNWRITTEN: Final = "device.unwritten"
INTERNAL: Final = "internal"
REFUSALS: Final = MappingProxyType(
    {
        BEGUN: api.Error(api.LIVE, "no ceremony of that ID begun from this device: never begun, used or expired"),
        NONE: api.Error(api.LIVE, "this device holds no passkey: add one from a signed-in device"),
        UNKNOWN: api.Error(
            api.LIVE,
            printer.said(
                "no one-time link of that token: never made, used, ended or expired. One load of the page spends its"
                " link, so it is never reloaded: for a fresh one, run {passkey} at the computer the passkey is for, or"
                " for a phone, {phone} at a computer already enrolled",
                {kind: Line("control", {"add_device": kind}, host_flag="") for kind in ("passkey", "phone")},
            ),
        ),
        NODE: api.Error(api.LIVE, "the one-time link was made for another device: open it on that one"),
        "enrol.refused": api.Error(api.LIVE, "the passkey was not registered: open the link again"),
    }
)
LINKS: Final = MappingProxyType(
    {
        "enrol.not_first": api.Error(api.LIVE, "a passkey is enrolled already: add a device from a signed-in one"),
        "device.taken": api.Error(api.LIVE, "a device of that name is no computer, is another node's, or was revoked"),
        "node.taken": api.Error(api.LIVE, "that node is another device's"),
    }
)
REVIEWER: Final = "device.reviewer"
REVOKES: Final = MappingProxyType(
    {
        "device.unknown": api.Error(api.LIVE, "no device of that name that is not revoked"),
        REVIEWER: api.Error(api.LIVE, "the computer that rebuilt the controller ends its review: revoke it after"),
        "device.last": api.Error(api.LIVE, "the last device whose passkey approves: enrol another before"),
        UNWRITTEN: api.Error(
            api.LIVE, "the device is revoked and its sessions ended, but its key files or the key holder were not told"
        ),
    }
)

Act = Callable[[api.Caller, str, str, str | None], Awaitable[None]]


def _now() -> int:
    return int(time.time())


def error(code: str) -> dict[str, object]:
    """The error object of a ceremony's refusal, in the API's shape; internal for a code no table of its holds."""
    known = REFUSALS.get(code) or approvals.REFUSALS.get(code)
    if known is None:
        return {"code": api.INTERNAL, "message": api.ERRORS["internal"].message, "data": {"code": "internal"}}
    return {"code": known.number, "message": known.message, "data": {"code": code}}


def digest(token: str) -> bytes | None:
    """The stored digest of a one-time link's token; None for a token not of its form."""
    return hashlib.sha256(token.encode()).digest() if TOKEN.fullmatch(token) else None


def code() -> str:
    """A comparison code, shown on the computer and on the page, in two groups of three."""
    said = "".join(secrets.choice(CODE_LETTERS) for _ in range(CODE_LENGTH))
    return f"{said[:3]} {said[3:]}"


@dataclass(frozen=True)
class _Begun:
    purpose: str
    device: str
    node: str
    challenge: bytes
    expires: int


class Passkeys:
    """The ceremonies over store, verified by approving's check for its relying party; audit writes an act's row in the
    act's transaction, act one of the page's own after it; revoke is admission's revoke, unlock the key holder's
    unlock by passphrase, sealed whether its store is sealed; a ceremony lasts life seconds and a link link_life."""

    def __init__(
        self,
        store: Store,
        approving: approvals.Approvals,
        audit: jobs.Audit,
        act: Act,
        revoke: Callable[[str], Awaitable[bool]],
        unlock: Callable[[str], Awaitable[None]],
        sealed: Callable[[], Awaitable[bool]],
        clock: Callable[[], int] = _now,
        life: int = LIFE,
        link_life: int = LINK_LIFE,
    ) -> None:
        self.store = store
        self.approvals = approving
        self.audit = audit
        self.act = act
        self.revoke = revoke
        self.unlock = unlock
        self.sealed = sealed
        self.clock = clock
        self.life = life
        self.link_life = link_life
        self._begun: dict[str, _Begun] = {}

    def operations(self) -> tuple[api.Operation, ...]:
        """enrol.link, root's: a first passkey's one-time link for a computer's node, its device written or the one
        device.first wrote; enrol.signers, root's: the devices whose passkeys sign; and device.revoke, a device revoked
        behind an approval."""
        named = api.Own("value", DEVICE.fullmatch, True)
        own = {"name": named, "node": api.Own("value", STABLE_ID.fullmatch, True)}
        link = api.Operation(LINK, None, self._link, LINKS, own)
        signers = api.Operation(SIGNERS, None, self._signers)
        act = approvals.Act(self._revocable, self._revoked)
        return link, signers, self.approvals.act(REVOKE, act, {"device": named}, REVOKES)

    async def _signers(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        found = await self.store.read(lambda connection: connection.execute(SIGNERS_OF).fetchall())
        return {"signers": [name for (name,) in found]}

    async def pending(self, device: str) -> bool:
        """Whether device is a link's, its first passkey not enrolled yet: no SSH key and no passkey."""
        return await self.store.read(functools.partial(_pending, device))

    async def holds(self, device: str) -> bool:
        """Whether device holds a passkey that may sign."""
        return bool(await self.store.read(functools.partial(_held, device)))

    async def begin(self, purpose: str, device: str, node: str) -> tuple[str, Mapping[str, object]]:
        """A ceremony of purpose for device from node: its ID and the options its passkeys sign by, user verification
        required; Refused where the device holds none."""
        from fido2.webauthn import UserVerificationRequirement

        held = await self.store.read(functools.partial(_held, device))
        if not held:
            await self.act(_service(device), purpose, NONE, None)
            raise api.Refused(NONE)
        challenge, ceremony, now = secrets.token_bytes(CHALLENGE), secrets.token_hex(16), self.clock()
        options, _ = self.approvals.server.authenticate_begin(
            credentials=[approvals._credential(credential) for credential, _ in held.values()],
            user_verification=UserVerificationRequirement.REQUIRED,
            challenge=challenge,
        )
        self._begun = {key: kept for key, kept in self._begun.items() if kept.expires > now}
        mine = [key for key, kept in self._begun.items() if kept.device == device]
        for key in mine[: max(0, len(mine) - HELD_MOST + 1)]:
            del self._begun[key]
        self._begun[ceremony] = _Begun(purpose, device, node, challenge, now + self.life)
        return ceremony, dict(options)["publicKey"]

    async def signin(self, ceremony: str, device: str, node: str, response: str) -> str:
        """The token of a session of device from node, its ceremony's assertion verified in the transaction that makes
        it; Refused otherwise, each outcome audited."""
        begun = await self._taken(ceremony, SIGNIN, device, node)
        check = functools.partial(self._signed, begun, SIGNIN, device, node, response, self.clock())
        made = await self.store.write(check)
        if isinstance(made, api.Refused):
            raise made
        return made

    async def unlocked(self, ceremony: str, device: str, node: str, response: str, passphrase: str) -> None:
        """The key holder's store unsealed with passphrase, once the ceremony's assertion is verified; Refused with
        the ceremony's or the key holder's code, each outcome audited and the passphrase kept nowhere."""
        begun = await self._taken(ceremony, UNLOCK, device, node)
        check = functools.partial(self._signed, begun, UNLOCK, device, node, response, self.clock())
        made = await self.store.write(check)
        if isinstance(made, api.Refused):
            raise made
        caller = _service(device)
        try:
            await self.unlock(passphrase)
        except api.Refused as refused:
            await self.act(caller, UNLOCK, refused.code, None)
            raise
        except Exception:
            await self.act(caller, UNLOCK, INTERNAL, None)
            raise api.Refused(INTERNAL) from None
        await self.act(caller, UNLOCK, ADMITTED, None)

    async def opened(self, token: str, node: str) -> Mapping[str, object]:
        """The one-time link of token opened from node: its comparison code, its expiry and a registration's ID and
        options, an attempt counted; Refused where it is unknown, spent, expired or another node's."""
        held = digest(token)
        found = None if held is None else await self.store.write(functools.partial(_opening, held, node, self.clock()))
        if not isinstance(found, tuple):
            raise api.Refused(UNKNOWN if found is None else found)
        device, said, expires = found
        try:
            registration, options = await self.approvals.enrol(device)
        except ValueError:
            raise api.Refused(UNKNOWN) from None
        return {"code": said, "expires_at": expires, "registration": registration, "publicKey": options}

    async def enrolled(self, token: str, node: str, registration: str, response: str) -> tuple[str, str]:
        """The passkey of a link's registration stored and the link spent in one transaction, then a session of its
        device from node: the device's name and the session's token; Refused otherwise, an attempt counted."""
        held = digest(token)
        if held is None:
            raise api.Refused(UNKNOWN)
        spent = functools.partial(_spent, held, node, self.clock())
        caller = api.Caller(frozenset(), None, Role.SERVICE)
        try:
            passkey = await self.approvals.enrolled(registration, response, spent)
        except ValueError as refused:
            why = str(refused)
            outcome = why if why in REFUSALS else "enrol.refused"
            await self.store.write(functools.partial(_attempted, held))
            await self.act(caller, ENROL, outcome, None)
            raise api.Refused(outcome) from None
        device = await self.store.read(functools.partial(_owner, passkey))
        token_made = None if device is None else await session.opened(self.store, device, node, clock=self.clock)
        if device is None or token_made is None:
            raise api.Refused(UNKNOWN)
        await self.act(api.Caller(frozenset(), None, Role.SERVICE, device), ENROL, ADMITTED, approvals.subject(passkey))
        return device, token_made

    async def ended(self, token: str, node: str) -> bool:
        """The one-time link of token ended from its own node, as a person who saw another code ends it."""
        held = digest(token)
        gone = held is not None and await self.store.write(functools.partial(_ended, held, node, self.clock()))
        if gone:
            await self.act(api.Caller(frozenset(), None, Role.SERVICE), ENDED, ADMITTED, None)
        return gone

    async def _taken(self, ceremony: str, purpose: str, device: str, node: str) -> _Begun:
        begun = self._begun.pop(ceremony, None) if CEREMONY.fullmatch(ceremony) else None
        wanted = (purpose, device, node)
        if begun is None or begun.expires <= self.clock() or (begun.purpose, begun.device, begun.node) != wanted:
            await self.act(_service(device), purpose, BEGUN, None)
            raise api.Refused(BEGUN)
        return begun

    def _signed(
        self,
        begun: _Begun,
        purpose: str,
        device: str,
        node: str,
        response: str,
        now: int,
        connection: sqlite3.Connection,
    ) -> str | api.Refused:
        row = connection.execute(
            "SELECT id FROM devices WHERE name = ? AND node = ? AND revoked_at IS NULL", (device, node)
        ).fetchone()
        held = _held(device, connection)

        owner = None if row is None else row[0]

        def audited(outcome: str, passkey: bytes | None = None, detail: str | None = None) -> None:
            named = None if passkey is None else approvals.subject(passkey)
            self.audit(connection, jobs.Act(owner, SERVICE, purpose, None, outcome, None, named, detail))

        none = (NONE, "the device holds no passkey")
        verified = none if row is None else self.approvals.asserted(response, begun.challenge, held)
        if not isinstance(verified, approvals.Asserted):
            audited(verified[0], detail=verified[1])
            return api.Refused(verified[0])
        wrong = approvals.counted(verified)
        if wrong is not None:
            audited(wrong[0], verified.passkey, wrong[1])
            return api.Refused(wrong[0])
        approvals.keep_counter(verified, connection)
        token = session.within(device, node, now, connection) if purpose == SIGNIN else ""
        if token is None:
            audited(NONE, verified.passkey)
            return api.Refused(NONE)
        if purpose == SIGNIN:
            audited(ADMITTED, verified.passkey, f"counter {verified.last} to {verified.counter}")
        return token

    async def _link(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        name, node = str(arguments["name"]), str(arguments["node"])
        token, said, now = secrets.token_urlsafe(LINK_BYTES), code(), self.clock()
        held = hashlib.sha256(token.encode()).digest()
        role = None if caller.role is None else str(caller.role)
        minted = functools.partial(self._minted, name, node, held, said, now, role)
        refused = await self.store.write(minted)
        if refused is not None:
            raise api.Refused(refused)
        link = f"https://{self.approvals.rp_id}/enrol#{token}"
        return {"device": name, "link": link, "code": said, "expires_at": now + self.link_life}

    def _minted(
        self, name: str, node: str, held: bytes, said: str, now: int, role: str | None, connection: sqlite3.Connection
    ) -> str | None:
        _swept(now, connection)
        if connection.execute(SIGNING + " LIMIT 1").fetchone() is not None:
            return "enrol.not_first"
        row = connection.execute("SELECT id, kind, public_key, node, revoked_at FROM devices WHERE name = ?", (name,))
        found = row.fetchone()
        if found is not None and (found[1], found[3], found[4]) != (approvals.APPROVER, node, None):
            return "device.taken"
        other = connection.execute(
            "SELECT 1 FROM devices WHERE node = ? AND name != ? AND revoked_at IS NULL", (node, name)
        ).fetchone()
        if other is not None:
            return "node.taken"
        if found is None:
            made = connection.execute(
                "INSERT INTO devices (name, kind, node, added_at) VALUES (?, ?, ?, ?)",
                (name, approvals.APPROVER, node, now),
            )
            device = made.lastrowid
        else:
            device = found[0]
        connection.execute("DELETE FROM enrolments WHERE device = ? AND kind = 'passkey'", (device,))
        connection.execute(
            "INSERT INTO enrolments (digest, device, code, attempts, made_at, expires_at) VALUES (?, ?, ?, 0, ?, ?)",
            (held, device, said, now, now + self.link_life),
        )
        self.audit(connection, jobs.Act(device, role, LINK, None, ADMITTED, None, name))
        return None

    def _revocable(self, arguments: Mapping[str, object], connection: sqlite3.Connection) -> str | None:
        name = str(arguments["device"])
        row = connection.execute("SELECT id FROM devices WHERE name = ? AND revoked_at IS NULL", (name,)).fetchone()
        if row is None:
            return "device.unknown"
        if restore.reviewing(connection) == name:
            return REVIEWER
        signing = {owner for (owner,) in connection.execute(SIGNING)}
        if signing == {row[0]}:
            return "device.last"
        connection.execute("UPDATE devices SET revoked_at = ? WHERE id = ?", (self.clock(), row[0]))
        return None

    async def _revoked(self, arguments: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        name = str(arguments["device"])
        await self.act(caller, REVOKE, ADMITTED, name)
        try:
            await self.revoke(name)
        except Exception:
            await self.act(caller, REVOKE, UNWRITTEN, name)
            raise api.Refused(UNWRITTEN) from None
        return {"device": name, "revoked": True}


SIGNED: Final = (
    "FROM passkeys JOIN devices ON devices.id = passkeys.device "
    "WHERE passkeys.revoked_at IS NULL AND devices.revoked_at IS NULL AND devices.kind = 'computer'"
)
SIGNING: Final = f"SELECT passkeys.device {SIGNED}"
SIGNERS_OF: Final = f"SELECT DISTINCT devices.name {SIGNED} ORDER BY devices.name"


def _service(device: str | None) -> api.Caller:
    return api.Caller(frozenset(), None, Role.SERVICE, device)


def _pending(device: str, connection: sqlite3.Connection) -> bool:
    row = connection.execute(
        "SELECT 1 FROM devices WHERE name = ? AND revoked_at IS NULL AND public_key IS NULL "
        "AND NOT EXISTS (SELECT 1 FROM passkeys WHERE passkeys.device = devices.id)",
        (device,),
    ).fetchone()
    return row is not None


def _swept(now: int, connection: sqlite3.Connection) -> None:
    connection.execute(
        "DELETE FROM enrolments WHERE (expires_at <= ? OR attempts >= ?) AND handle IS NULL", (now, ATTEMPTS)
    )
    connection.execute(
        "DELETE FROM devices WHERE public_key IS NULL AND revoked_at IS NULL "
        "AND NOT EXISTS (SELECT 1 FROM passkeys WHERE passkeys.device = devices.id) "
        "AND NOT EXISTS (SELECT 1 FROM enrolments WHERE enrolments.device = devices.id) "
        "AND NOT EXISTS (SELECT 1 FROM sessions WHERE sessions.device = devices.id)"
    )


def _held(device: str, connection: sqlite3.Connection) -> dict[bytes, tuple[bytes, int]]:
    row = connection.execute("SELECT id FROM devices WHERE name = ? AND revoked_at IS NULL", (device,)).fetchone()
    return {
        passkey: (credential, counter)
        for passkey, credential, counter, owner in approvals.usable(connection)
        if row is not None and owner == row[0]
    }


def _owner(passkey: bytes, connection: sqlite3.Connection) -> str | None:
    row = connection.execute(
        "SELECT devices.name FROM passkeys JOIN devices ON devices.id = passkeys.device WHERE passkeys.id = ?",
        (passkey,),
    ).fetchone()
    return None if row is None else row[0]


def _link_of(held: bytes, now: int, connection: sqlite3.Connection) -> tuple[str, str | None, str, int, int] | None:
    _swept(now, connection)
    return connection.execute(
        "SELECT devices.name, devices.node, enrolments.code, enrolments.attempts, enrolments.expires_at "
        "FROM enrolments JOIN devices ON devices.id = enrolments.device "
        "WHERE enrolments.digest = ? AND enrolments.kind = 'passkey' AND devices.revoked_at IS NULL",
        (held,),
    ).fetchone()


def _opening(held: bytes, node: str, now: int, connection: sqlite3.Connection) -> tuple[str, str, int] | str | None:
    found = _link_of(held, now, connection)
    if found is None:
        return None
    device, owner, said, attempts, expires = found
    if attempts + 1 >= ATTEMPTS:
        connection.execute("DELETE FROM enrolments WHERE digest = ?", (held,))
        _swept(now, connection)
        return None
    connection.execute("UPDATE enrolments SET attempts = attempts + 1 WHERE digest = ?", (held,))
    return NODE if owner != node else (device, said, expires)


def _spent(held: bytes, node: str, now: int, device: str, connection: sqlite3.Connection) -> str | None:
    found = _link_of(held, now, connection)
    if found is None or found[0] != device:
        return UNKNOWN
    if found[1] != node:
        return NODE
    connection.execute("DELETE FROM enrolments WHERE digest = ?", (held,))
    return None


def _attempted(held: bytes, connection: sqlite3.Connection) -> None:
    connection.execute("UPDATE enrolments SET attempts = attempts + 1 WHERE digest = ? AND kind = 'passkey'", (held,))


def _ended(held: bytes, node: str, now: int, connection: sqlite3.Connection) -> bool:
    gone = connection.execute(
        "DELETE FROM enrolments WHERE digest = ? AND kind = 'passkey' "
        "AND device IN (SELECT id FROM devices WHERE node = ?)",
        (held, node),
    )
    _swept(now, connection)
    return gone.rowcount == 1
