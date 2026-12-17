"""The controller's own acts at a client's word, each behind a person's approval (Approvals.act): its update and its
reboot, each one request the service sends to the updater; a device added by a single-use link, whose key L8's writer
puts in the bridge's key file once the device is enrolled, a computer's only where the page enrols it; and an agent's
device's approve set (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import binascii
import dataclasses
import functools
import hashlib
import json
import re
import secrets
import time
from collections.abc import Awaitable, Callable, Mapping
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.names import Role
from claude_vm.control.service import api, approvals, jobs, keyfiles, passkeys
from claude_vm.text import one_line

if TYPE_CHECKING:
    import sqlite3

    from claude_vm.control.service.store import Store

UPDATE: Final = "controller.update"
REBOOT: Final = "controller.reboot"
ADD: Final = "device.add"
ENROL: Final = "device.enrol"
SET: Final = "device.set"
VERSION: Final = "version"
KIND: Final = "kind"
TOKEN: Final = "token"
KEY: Final = "key"
APPROVE: Final = "approve"
DEVICE: Final = "device"
PASSKEY: Final = "passkey"
KINDS: Final = ("passkey", "computer", "agent", "editor")
BRIDGED: Final = frozenset({"agent", "editor"})
PAGED: Final = frozenset({*BRIDGED, "computer"})
NODED: Final = frozenset({PASSKEY, "computer"})
RELEASE: Final = re.compile(r"v?[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}(-[0-9a-z]+(\.[0-9a-z]+)*)?\Z")
UPDATER_MOST: Final = 3900.0
ANSWER_MOST: Final = 1 << 16
REFUSED: Final = "controller.refused"
UNREACHED: Final = "controller.unreached"
UNANSWERED: Final = "controller.unanswered"
UNKNOWN: Final = "enrolment.unknown"
BY_PAGE: Final = "enrolment.passkey"
BAD_KEY: Final = "enrolment.key"
OTHER: Final = "enrolment.device"
NODELESS: Final = "enrolment.node"
UNWRITTEN: Final = "enrolment.unwritten"
UNAGENT: Final = "enrolment.approve"
NO_AGENT: Final = "device.not_agent"
ADDS: Final = MappingProxyType(
    {UNAGENT: api.Error(api.LIVE, "approve is an agent's device's alone: every_change or destructive_only")}
)
SETS: Final = MappingProxyType({NO_AGENT: api.Error(api.LIVE, "no agent's device of that name that is not revoked")})
UPDATER: Final = MappingProxyType(
    {
        REFUSED: api.Error(api.LIVE, "the controller's updater refused the request", ("said",)),
        UNREACHED: api.Error(api.LIVE, "the controller's updater could not be asked"),
        UNANSWERED: api.Error(api.LIVE, "the controller's updater was asked, and its answer was lost"),
    }
)
ENROLMENT: Final = MappingProxyType(
    {
        UNKNOWN: api.Error(api.LIVE, "no enrolment link of that token: never made, used, expired or tried too often"),
        BY_PAGE: api.Error(
            api.LIVE, "a passkey's link is opened on the controller's page, and a computer's enrolled there"
        ),
        BAD_KEY: api.Error(api.LIVE, "the key is not one SSH public key of the bridge's form, or another device's"),
        OTHER: api.Error(api.LIVE, "a device's link is spent by the device that asked for it alone"),
        NODELESS: api.Error(
            api.LIVE,
            "a passkey's or a computer's link is used from its asking device's tailnet node, and this device has none",
        ),
        UNWRITTEN: api.Error(
            api.LIVE,
            "the device is enrolled, but the bridge's key file was not written: the next rewrite writes it",
            ("device", "said"),
        ),
    }
)

Send = Callable[[Mapping[str, object]], Awaitable[str]]


class Unasked(Exception):
    """The updater refused a request, or answered out of form: its own words."""


class Unreached(Exception):
    """The updater's socket refused the request before any of it was sent."""


class Unanswered(Exception):
    """The request was sent, and the updater's answer never came: what it did is not known."""


def _now() -> int:
    return int(time.time())


async def asked(request: Mapping[str, object], path: str = names.UPDATER_SOCKET, seconds: float = UPDATER_MOST) -> str:
    """request sent as one line to the updater's socket at path: its answer's sentence within seconds; Unasked where it
    refuses or answers out of form, Unreached where nothing was sent, Unanswered where no answer came after."""
    import asyncio

    sent = False
    try:
        async with asyncio.timeout(seconds):
            reader, writer = await asyncio.open_unix_connection(path, limit=ANSWER_MOST)
            try:
                sent = True
                writer.write(json.dumps(dict(request)).encode() + b"\n")
                await writer.drain()
                try:
                    line = await reader.readline()
                except ValueError:
                    raise Unasked(keyfiles.OUT_OF_FORM) from None
            finally:
                writer.close()
    except OSError as error:
        raise (Unanswered if sent else Unreached)(str(error) or type(error).__name__) from None
    if not line:
        raise Unanswered("the updater ended the connection with no answer")
    try:
        said = json.loads(line)
    except ValueError:
        said = None
    words = said.get("said") if isinstance(said, dict) else None
    if not isinstance(said, dict) or not isinstance(words, str) or said.get("ok") not in (True, False):
        raise Unasked(keyfiles.OUT_OF_FORM)
    if said["ok"] is not True:
        raise Unasked(words)
    return words


class Controller:
    """The four operations on store: approving's act gates the three a person asks, the updater is asked by send, the
    link is https:// and rp_id, and an enrolment ends with write (L8's writer, both key files whole from the store)
    and push (the key holder's devices, a failure given to fault); audit writes each act's row in its transaction."""

    def __init__(
        self,
        store: Store,
        approving: approvals.Approvals,
        audit: jobs.Audit,
        write: Callable[[], Awaitable[None]],
        push: Callable[[], Awaitable[None]],
        rp_id: str,
        send: Send = asked,
        clock: Callable[[], int] = _now,
        fault: Callable[[BaseException], None] = lambda error: None,
    ) -> None:
        self.store = store
        self.approving = approving
        self.audit = audit
        self.write = write
        self.push = push
        self.origin = f"https://{rp_id}"
        self.send = send
        self.clock = clock
        self.fault = fault

    def operations(self) -> tuple[api.Operation, ...]:
        """controller.update, controller.reboot and device.add, acts the asker's repeat runs once approved,
        device.enrol, and device.set, an act the approval runs."""
        version = {VERSION: api.Own("value", RELEASE.match, True)}
        approve = api.Own("value", approvals.APPROVES.__contains__)
        kind = {KIND: api.Own("value", KINDS.__contains__, True), APPROVE: approve}
        device = api.Own("value", keyfiles.DEVICE.fullmatch, True)
        named = {DEVICE: device, APPROVE: dataclasses.replace(approve, needed=True)}
        enrol = {TOKEN: api.Own("value", passkeys.TOKEN.fullmatch, True), KEY: api.Own("value", None, True)}
        controller = approvals.Reason.CONTROLLER
        update = approvals.Act(_free, functools.partial(self._updater, UPDATE), controller)
        reboot = approvals.Act(_free, functools.partial(self._updater, REBOOT), controller)
        added = self.approving.act(ADD, approvals.Act(_free, self._add, approvals.Reason.ENROL), kind, ADDS)
        return (
            self.approving.act(UPDATE, update, version, UPDATER),
            self.approving.act(REBOOT, reboot, {}, {}),
            api.Operation(ADD, None, functools.partial(self._noded, added.handler), added.refusals, added.own),
            api.Operation(ENROL, None, self._enrol, ENROLMENT, enrol),
            self.approving.act(SET, approvals.Act(_settable, _set), named, SETS),
        )

    async def _noded(self, asked: api.Handler, arguments: Mapping[str, object], caller: api.Caller) -> object:
        if APPROVE in arguments and arguments[KIND] != approvals.AGENT:
            raise api.Refused(UNAGENT)
        if arguments[KIND] in NODED and await self.store.read(functools.partial(_nodeless, str(caller.device))):
            raise api.Refused(NODELESS)
        return await asked(arguments, caller)

    async def _updater(self, method: str, given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        try:
            said = await self.send({"request": method.rpartition(".")[2], **dict(given), "wait": True})
        except Unasked as unasked:
            raise api.Refused(REFUSED, said=one_line(str(unasked), 512)) from None
        except Unreached:
            raise api.Refused(UNREACHED) from None
        except Unanswered:
            raise api.Refused(UNANSWERED) from None
        return {"said": one_line(said, 512)}

    async def _add(self, given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        kind, approve = str(given[KIND]), str(given.get(APPROVE, approvals.DESTRUCTIVE))
        name = None if kind == PASSKEY else f"{kind}{secrets.token_hex(4)}"
        token, said, now = secrets.token_urlsafe(passkeys.LINK_BYTES), passkeys.code(), self.clock()
        expires = now + passkeys.LINK_LIFE
        minted = (_digest(token), str(caller.device), said, now, expires, kind, name, approve)
        await self.store.write(functools.partial(_minted, minted))
        link = f"{self.origin}/enrol#{token}"
        return {
            "device": name or caller.device,
            KIND: kind,
            "link": link,
            TOKEN: token,
            "code": said,
            "expires_at": expires,
        }

    async def _enrol(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        key = str(arguments[KEY])
        try:
            keyfiles.bridge_line("device", key)
            held: str | None = keyfiles.fingerprint(key)
        except (keyfiles.Refused, binascii.Error, IndexError):
            held = None
        enrolled = functools.partial(self._enrolled, _digest(str(arguments[TOKEN])), key, held, caller, self.clock())
        answer = await self.store.write(enrolled)
        if isinstance(answer, api.Refused):
            raise answer
        kind, name = answer
        try:
            await self.write()
        except Exception as error:
            raise api.Refused(UNWRITTEN, device=name, said=one_line(str(error) or type(error).__name__, 512)) from None
        try:
            await self.push()
        except Exception as error:
            self.fault(error)
            return {"device": name, KIND: kind, "fingerprint": held, "pushed": False}
        return {"device": name, KIND: kind, "fingerprint": held, "pushed": True}

    def _enrolled(
        self,
        digest: bytes,
        key: str,
        held: str | None,
        caller: api.Caller,
        now: int,
        connection: sqlite3.Connection,
    ) -> tuple[str, str] | api.Refused:
        role = None if caller.role is None else str(caller.role)
        asker = connection.execute("SELECT id FROM devices WHERE name = ?", (caller.device,)).fetchone()
        device = None if asker is None else asker[0]

        def refused(code: str, subject: str | None = None) -> api.Refused:
            if subject is not None:
                connection.execute(
                    "UPDATE enrolments SET attempts = attempts + 1 WHERE digest = ? AND kind != 'passkey'", (digest,)
                )
            self.audit(connection, jobs.Act(device, role, ENROL, None, code, None, subject))
            return api.Audited(code)

        connection.execute("DELETE FROM enrolments WHERE expires_at <= ? OR attempts >= ?", (now, passkeys.ATTEMPTS))
        row = connection.execute(
            "SELECT enrolments.kind, enrolments.name, devices.name, enrolments.approve FROM enrolments "
            "JOIN devices ON devices.id = enrolments.device WHERE enrolments.digest = ? AND devices.revoked_at IS NULL",
            (digest,),
        ).fetchone()
        if row is None:
            return refused(UNKNOWN)
        kind, name, bound, approve = row
        if kind not in (PAGED if caller.role is Role.SERVICE else BRIDGED) or name is None:
            return refused(BY_PAGE, f"device:{bound}")
        if bound != caller.device:
            return refused(OTHER, f"device:{name}")
        taken = (
            held is not None
            and connection.execute("SELECT 1 FROM devices WHERE fingerprint = ? OR name = ?", (held, name)).fetchone()
        )
        if held is None or taken:
            return refused(BAD_KEY, f"device:{name}")
        connection.execute(
            "INSERT INTO devices (name, kind, public_key, fingerprint, added_at, approve) VALUES (?, ?, ?, ?, ?, ?)",
            (name, kind, key, held, now, approve),
        )
        connection.execute("DELETE FROM enrolments WHERE digest = ?", (digest,))
        self.audit(connection, jobs.Act(device, role, ENROL, None, "admitted", None, f"device:{name}", kind))
        return kind, name


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def _free(given: Mapping[str, object], connection: sqlite3.Connection) -> str | None:
    return None


def _nodeless(device: str, connection: sqlite3.Connection) -> bool:
    row = connection.execute("SELECT node FROM devices WHERE name = ? AND revoked_at IS NULL", (device,)).fetchone()
    return row is None or row[0] is None


def _minted(row: tuple[object, ...], connection: sqlite3.Connection) -> None:
    digest, asker, said, now, expires, kind, name, approve = row
    if kind == PASSKEY:
        connection.execute(
            "DELETE FROM enrolments WHERE kind = ? AND device = (SELECT id FROM devices WHERE name = ?)", (kind, asker)
        )
    connection.execute(
        "INSERT INTO enrolments (digest, device, code, attempts, made_at, expires_at, kind, name, approve) "
        "SELECT ?, devices.id, ?, 0, ?, ?, ?, ?, ? FROM devices WHERE devices.name = ?",
        (digest, said, now, expires, kind, name, approve, asker),
    )


def _settable(given: Mapping[str, object], connection: sqlite3.Connection) -> str | None:
    query = "UPDATE devices SET approve = ? WHERE name = ? AND kind = ? AND revoked_at IS NULL"
    changed = connection.execute(query, (given[APPROVE], given[DEVICE], approvals.AGENT)).rowcount
    return None if changed else NO_AGENT


async def _set(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
    return {DEVICE: given[DEVICE], APPROVE: given[APPROVE]}
