"""The controller's own acts: at a client's word, each behind a person's approval (Approvals.act), its update and its
reboot, each one request the service sends to the updater; a device added by a single-use link: an agent's or an
editor's key enrolled by it, and a phone or a computer joining by its own node, which alone the page's guard admits to
that link's path, once; and an agent's device's approve set. Root's alone, before any passkey signs: the first
computer's row, its key and its node (docs/architecture/engine/11-control.md §16.11)."""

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
from claude_vm.control.service import api, approvals, jobs, keyfiles, passkeys
from claude_vm.control.service.page.guard import STABLE_ID
from claude_vm.schema import printer
from claude_vm.schema.words import Line
from claude_vm.text import one_line

if TYPE_CHECKING:
    import sqlite3

    from claude_vm.control.service.store import Store

UPDATE: Final = "controller.update"
REBOOT: Final = "controller.reboot"
ADD: Final = "device.add"
ENROL: Final = "device.enrol"
SET: Final = "device.set"
FIRST: Final = "device.first"
NODE: Final = "node"
VERSION: Final = "version"
KIND: Final = "kind"
TOKEN: Final = "token"
KEY: Final = "key"
APPROVE: Final = "approve"
DEVICE: Final = "device"
PASSKEY: Final = "passkey"
NAME: Final = "name"
PHONE: Final = "phone"
COMPUTER: Final = "computer"
KINDS: Final = (PASSKEY, PHONE, COMPUTER, "agent", "editor")
BRIDGED: Final = frozenset({"agent", "editor"})
JOINED: Final = frozenset({PHONE, COMPUTER})
DEVICE_NAME: Final = re.compile(r"[a-z0-9]{1,40}")
HANDLE: Final = re.compile(r"[0-9a-f]{32}")
HOST_KEY: Final = "/etc/ssh/ssh_host_ed25519_key.pub"
HOST_KEY_MOST: Final = 4096
JOIN: Final = "join"
JOIN_LINK: Final = "join.link"
JOIN_EXPIRED: Final = "join.expired"
JOIN_REPLACED: Final = "join.replaced"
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
KEYLESS: Final = "enrolment.keyless"
NODELESS: Final = "enrolment.node"
UNWRITTEN: Final = "enrolment.unwritten"
UNAGENT: Final = "enrolment.approve"
NO_AGENT: Final = "device.not_agent"
ADDS: Final = MappingProxyType(
    {UNAGENT: api.Error(api.LIVE, "approve is an agent's device's alone: every_change or destructive_only")}
)
SETS: Final = MappingProxyType({NO_AGENT: api.Error(api.LIVE, "no agent's device of that name that is not revoked")})
NAMED: Final = "enrolment.name"
TAKEN: Final = "enrolment.taken"
JOIN_UNKNOWN: Final = "join.unknown"
JOIN_DEVICE: Final = "join.device"
JOIN_KIND: Final = "join.kind"
JOIN_NODE: Final = "join.node"
JOIN_KEY: Final = "join.key"
JOIN_HOST: Final = "join.host_key"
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
            api.LIVE, "a passkey's link is opened in its device's browser, a phone's or a computer's by it"
        ),
        BAD_KEY: api.Error(api.LIVE, "the key is not one SSH public key of the bridge's form, or another device's"),
        OTHER: api.Error(api.LIVE, "a device's link is spent by the device that asked for it alone"),
        KEYLESS: api.Error(
            api.LIVE,
            "an editor device is enrolled at the computer that holds its key, whose SSH key the road answers it to:"
            " add it as an editor device there",
        ),
        NODELESS: api.Error(
            api.LIVE, "a passkey's link is opened from its asking device's tailnet node, and this device has none"
        ),
        NAMED: api.Error(api.LIVE, "a computer's link names the computer, and no other kind's names a device"),
        TAKEN: api.Error(api.LIVE, "a device of that name is enrolled, was revoked, or has a link of its own"),
        UNWRITTEN: api.Error(
            api.LIVE,
            "the device is enrolled, but the bridge's key file was not written: the next rewrite writes it",
            ("device", "said"),
        ),
    }
)

SIGNED: Final = "first.signed"
FIRST_TAKEN: Final = "first.taken"
FIRST_KEY: Final = "first.key"
FIRST_UNWRITTEN: Final = "first.unwritten"
FIRSTS: Final = MappingProxyType(
    {
        SIGNED: api.Error(api.LIVE, "a passkey is enrolled already: the first computer is written only before one"),
        FIRST_TAKEN: api.Error(
            api.LIVE, "another computer is written already, or a device of that name is no computer or was revoked"
        ),
        FIRST_KEY: api.Error(
            api.LIVE, "the key is not one SSH public key of the bridge's form, or is another device's"
        ),
        FIRST_UNWRITTEN: api.Error(
            api.LIVE,
            "the computer is written, but the bridge's key file was not: the next rewrite writes it",
            ("device", "said"),
        ),
    }
)

Send = Callable[[Mapping[str, object]], Awaitable[str]]


JOINS: Final = MappingProxyType(
    {
        JOIN_UNKNOWN: api.Error(
            api.LIVE,
            printer.said(
                "no one-time link of that token: never made, used, expired or tried too often. One load of the page"
                " spends its link, so it is never reloaded: for a fresh one, run {phone} (or {computer}, for a"
                " computer) at a computer already enrolled",
                {kind: Line("control", {"add_device": kind}, host_flag="") for kind in ("phone", "computer")},
            ),
        ),
        JOIN_DEVICE: api.Error(api.LIVE, "this device is enrolled already: open the link on the device it adds"),
        JOIN_KIND: api.Error(api.LIVE, "a phone's link is opened in its browser, a computer's at its terminal"),
        JOIN_NODE: api.Error(api.LIVE, "this tailnet node is another device's"),
        JOIN_KEY: api.Error(api.LIVE, "the key is not one SSH public key of the bridge's form, or another device's"),
        JOIN_HOST: api.Error(api.LIVE, "the controller's host key could not be read: nothing was spent"),
    }
)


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
    """The six operations on store: approving's act gates the four a person asks, root's first none; the updater is
    asked by send, the link is https:// and rp_id, and an enrolment ends with write (L8's writer, both key files whole
    from the store) and push (the key holder's devices, a failure given to fault); audit writes each act's row in its
    transaction, and host_key gives the control VM's ed25519 host key line a computer joining is told."""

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
        host_key: Callable[[], str | None] = lambda: _host_key(HOST_KEY),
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
        self.host_key = host_key

    def operations(self) -> tuple[api.Operation, ...]:
        """controller.update, controller.reboot and device.add, acts the asker's repeat runs once approved;
        device.enrol; device.set, an act the approval runs; and device.first, root's: the first computer's row, its
        key and its tailnet node (§16.11)."""
        version = {VERSION: api.Own("value", RELEASE.match, True)}
        approve = api.Own("value", approvals.APPROVES.__contains__)
        named_kind = {NAME: api.Own("value", DEVICE_NAME.fullmatch)}
        kind = {KIND: api.Own("value", KINDS.__contains__, True), APPROVE: approve, **named_kind}
        device = api.Own("value", keyfiles.DEVICE.fullmatch, True)
        named = {DEVICE: device, APPROVE: dataclasses.replace(approve, needed=True)}
        enrol = {TOKEN: api.Own("value", passkeys.TOKEN.fullmatch, True), KEY: api.Own("value", None, True)}
        first = {
            NAME: api.Own("value", keyfiles.DEVICE.fullmatch, True),
            NODE: api.Own("value", STABLE_ID.fullmatch, True),
            KEY: api.Own("value", None, True),
        }
        controller = approvals.Reason.CONTROLLER
        update = approvals.Act(_free, functools.partial(self._updater, UPDATE), controller)
        reboot = approvals.Act(_free, functools.partial(self._updater, REBOOT), controller)
        added = self.approving.act(ADD, approvals.Act(_free, self._add, approvals.Reason.ENROL), kind, ADDS)
        return (
            self.approving.act(UPDATE, update, version, UPDATER),
            self.approving.act(REBOOT, reboot, {}, {}),
            api.Operation(ADD, None, functools.partial(self._checked, added.handler), added.refusals, added.own),
            api.Operation(ENROL, None, self._enrol, ENROLMENT, enrol),
            self.approving.act(SET, approvals.Act(_settable, _set), named, SETS),
            api.Operation(FIRST, None, self._first, FIRSTS, first),
        )

    async def joining(self, handle: str) -> bool:
        """Whether handle is a phone's or a computer's one-time link that is live and unused."""
        return HANDLE.fullmatch(handle) is not None and await self.store.write(
            functools.partial(_joining, handle, self.clock(), self.audit)
        )

    async def joined(
        self, handle: str, token: str, node: str, key: str | None, pending: str | None = None
    ) -> Mapping[str, object]:
        """The link of handle and token used, once, from node, no device's or pending's alone (node's, with no key,
        passkey or session, then ended, audited): its device written with node (a computer's with key), the link spent
        and a passkey's link minted for that device's browser; Refused with a JOINS code, audited, never the token."""
        stamp = keyfiles.fingerprint(key) if key is not None and _keyed(key) else None
        line = None if key is None else self.host_key()
        if key is not None and line is None:
            raise api.Refused(JOIN_HOST)
        passkey, now = secrets.token_urlsafe(passkeys.LINK_BYTES), self.clock()
        given = (handle, _digest(token), node, key, stamp, _digest(passkey), now, pending)
        answer = await self.store.write(functools.partial(_joined, given, self.audit))
        if isinstance(answer, api.Refused):
            raise answer
        device, kind, said = answer
        made = {"device": device, KIND: kind, "code": said, "expires_at": now + passkeys.LINK_LIFE}
        made["link"] = f"{self.origin}/enrol#{passkey}"
        if kind == PHONE:
            return made
        try:
            await self.write()
        except Exception as error:
            self.fault(error)
            unwritten = jobs.Act(None, None, JOIN, None, UNWRITTEN, None, f"device:{device}")
            await self.store.write(lambda connection: self.audit(connection, unwritten))
            return {**made, "host_key": line, "written": False}
        try:
            await self.push()
        except Exception as error:
            self.fault(error)
        return {**made, "host_key": line, "written": True}

    async def _checked(self, asked: api.Handler, arguments: Mapping[str, object], caller: api.Caller) -> object:
        kind, name = arguments[KIND], arguments.get(NAME)
        if APPROVE in arguments and kind != approvals.AGENT:
            raise api.Refused(UNAGENT)
        if kind == PASSKEY and await self.store.read(functools.partial(_nodeless, str(caller.device))):
            raise api.Refused(NODELESS)
        if (kind == COMPUTER) != (name is not None):
            raise api.Refused(NAMED)
        if name is not None and await self.store.read(functools.partial(_taken, str(name), self.clock())):
            raise api.Refused(TAKEN)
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
        name = None if kind == PASSKEY else str(given.get(NAME) or f"{kind}{secrets.token_hex(4)}")
        token, said, now = secrets.token_urlsafe(passkeys.LINK_BYTES), passkeys.code(), self.clock()
        expires = now + passkeys.LINK_LIFE
        handle = secrets.token_hex(16) if kind in JOINED else None
        row = (_digest(token), str(caller.device), said, now, expires, kind, name, approve, handle)
        refused = await self.store.write(functools.partial(_minted, row, caller, self.audit))
        if refused is not None:
            raise api.Refused(refused)
        link = f"{self.origin}/enrol#{token}" if handle is None else f"{self.origin}/join/{handle}/#{token}"
        made = {"device": name or caller.device, KIND: kind, "link": link, TOKEN: token, "code": said}
        return {**made, "expires_at": expires, **({"qr": _qr(link)} if handle is not None else {})}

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

    async def _first(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        name, node, key = (str(arguments[field]) for field in (NAME, NODE, KEY))
        try:
            keyfiles.bridge_line(name, key)
            held = keyfiles.fingerprint(key)
        except (keyfiles.Refused, binascii.Error, IndexError):
            raise api.Refused(FIRST_KEY) from None
        role = None if caller.role is None else str(caller.role)
        refused = await self.store.write(functools.partial(self._firsted, name, node, key, held, role, self.clock()))
        if refused is not None:
            raise api.Refused(refused)
        try:
            await self.write()
        except Exception as error:
            said = one_line(str(error) or type(error).__name__, 512)
            raise api.Refused(FIRST_UNWRITTEN, device=name, said=said) from None
        try:
            await self.push()
        except Exception as error:
            self.fault(error)
            return {"device": name, KIND: COMPUTER, NODE: node, "fingerprint": held, "pushed": False}
        return {"device": name, KIND: COMPUTER, NODE: node, "fingerprint": held, "pushed": True}

    def _firsted(
        self, name: str, node: str, key: str, held: str, role: str | None, now: int, connection: sqlite3.Connection
    ) -> str | None:
        found = connection.execute(
            "SELECT id, kind, public_key, node, revoked_at FROM devices WHERE name = ?", (name,)
        ).fetchone()
        if found is not None and found[1:] == (COMPUTER, key, node, None):
            return None
        if connection.execute(passkeys.SIGNING + " LIMIT 1").fetchone() is not None:
            return SIGNED
        other = "SELECT 1 FROM devices WHERE kind = ? AND revoked_at IS NULL AND name != ?"
        if connection.execute(other, (COMPUTER, name)).fetchone() is not None:
            return FIRST_TAKEN
        if found is not None and found[1:2] + found[4:] != (COMPUTER, None):
            return FIRST_TAKEN
        if connection.execute("SELECT 1 FROM devices WHERE fingerprint = ? AND name != ?", (held, name)).fetchone():
            return FIRST_KEY
        if found is not None:
            connection.execute(
                "UPDATE devices SET public_key = ?, fingerprint = ?, node = ? WHERE id = ?", (key, held, node, found[0])
            )
            device = found[0]
        else:
            device = connection.execute(
                "INSERT INTO devices (name, kind, public_key, fingerprint, node, added_at) VALUES (?, ?, ?, ?, ?, ?)",
                (name, COMPUTER, key, held, node, now),
            ).lastrowid
        self.audit(connection, jobs.Act(device, role, FIRST, None, "admitted", None, f"device:{name}", node))
        return None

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
        asker = connection.execute("SELECT id, public_key FROM devices WHERE name = ?", (caller.device,)).fetchone()
        device = None if asker is None else asker[0]

        def refused(code: str, subject: str | None = None) -> api.Refused:
            if subject is not None:
                connection.execute(
                    "UPDATE enrolments SET attempts = attempts + 1 WHERE digest = ? AND kind != 'passkey'", (digest,)
                )
            self.audit(connection, jobs.Act(device, role, ENROL, None, code, None, subject))
            return api.Audited(code)

        connection.execute(
            "DELETE FROM enrolments WHERE (expires_at <= ? OR attempts >= ?) AND handle IS NULL",
            (now, passkeys.ATTEMPTS),
        )
        row = connection.execute(
            "SELECT enrolments.kind, enrolments.name, devices.name, enrolments.approve FROM enrolments "
            "JOIN devices ON devices.id = enrolments.device WHERE enrolments.digest = ? AND devices.revoked_at IS NULL",
            (digest,),
        ).fetchone()
        if row is None:
            return refused(UNKNOWN)
        kind, name, bound, approve = row
        if kind not in BRIDGED or name is None:
            return refused(BY_PAGE, f"device:{bound}")
        if bound != caller.device:
            return refused(OTHER, f"device:{name}")
        if kind == keyfiles.EDITOR and (asker is None or asker[1] is None):
            return refused(KEYLESS, f"device:{name}")
        taken = (
            held is not None
            and connection.execute("SELECT 1 FROM devices WHERE fingerprint = ? OR name = ?", (held, name)).fetchone()
        )
        if held is None or taken:
            return refused(BAD_KEY, f"device:{name}")
        connection.execute(
            "INSERT INTO devices (name, kind, public_key, fingerprint, added_at, approve, enrolled_by) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (name, kind, key, held, now, approve, device),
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


def _host_key(path: str) -> str | None:
    """The ed25519 host key line at path, its type and key alone; None where it cannot be read or is no such line."""
    try:
        with open(path, "rb") as stream:
            said = stream.read(HOST_KEY_MOST + 1)
    except OSError:
        return None
    words = said.decode("ascii", "replace").split()
    if len(said) > HOST_KEY_MOST or len(words) < 2 or words[0] != "ssh-ed25519":
        return None
    return f"{words[0]} {words[1]}"


def _keyed(key: str) -> bool:
    try:
        keyfiles.bridge_line("device", key)
        keyfiles.fingerprint(key)
    except (keyfiles.Refused, binascii.Error, IndexError):
        return False
    return True


def _qr(link: str) -> list[str]:
    """link's QR code, a row of 0s and 1s for each line of its modules, its quiet zone included."""
    import segno

    made = segno.make(link, error="m")
    return ["".join("1" if module else "0" for module in row) for row in made.matrix_iter(border=4)]


def _taken(name: str, now: int, connection: sqlite3.Connection) -> bool:
    if connection.execute("SELECT 1 FROM devices WHERE name = ?", (name,)).fetchone() is not None:
        return True
    live = "SELECT 1 FROM enrolments WHERE name = ? AND expires_at > ? AND attempts < ?"
    return connection.execute(live, (name, now, passkeys.ATTEMPTS)).fetchone() is not None


PENDING: Final = (
    "SELECT id FROM devices WHERE name = ? AND node = ? AND revoked_at IS NULL AND public_key IS NULL "
    "AND NOT EXISTS (SELECT 1 FROM passkeys WHERE passkeys.device = devices.id) "
    "AND NOT EXISTS (SELECT 1 FROM sessions WHERE sessions.device = devices.id)"
)
ASKED: Final = "FROM enrolments JOIN devices ON devices.id = enrolments.device AND devices.revoked_at IS NULL"


def _swept(now: int, audit: jobs.Audit, connection: sqlite3.Connection) -> None:
    """Each phone's or computer's link past its time or its tries deleted, its expiry audited, never its token."""
    gone = connection.execute(
        "SELECT enrolments.handle, enrolments.name, enrolments.kind, enrolments.device FROM enrolments "
        "WHERE enrolments.handle IS NOT NULL AND (enrolments.expires_at <= ? OR enrolments.attempts >= ?)",
        (now, passkeys.ATTEMPTS),
    ).fetchall()
    for handle, name, kind, asker in gone:
        connection.execute("DELETE FROM enrolments WHERE handle = ?", (handle,))
        audit(connection, jobs.Act(asker, None, JOIN_EXPIRED, None, "admitted", None, f"device:{name}", kind))


def _joining(handle: str, now: int, audit: jobs.Audit, connection: sqlite3.Connection) -> bool:
    _swept(now, audit, connection)
    return connection.execute(f"SELECT 1 {ASKED} WHERE enrolments.handle = ?", (handle,)).fetchone() is not None


def _minted(
    row: tuple[bytes, str, str, int, int, str, str | None, str, str | None],
    caller: api.Caller,
    audit: jobs.Audit,
    connection: sqlite3.Connection,
) -> str | None:
    digest, asker, said, now, expires, kind, name, approve, handle = row
    if kind == PASSKEY:
        connection.execute(
            "DELETE FROM enrolments WHERE kind = ? AND device = (SELECT id FROM devices WHERE name = ?)", (kind, asker)
        )
    if handle is not None:
        _swept(now, audit, connection)
        if _taken(str(name), now, connection):
            return TAKEN
    connection.execute(
        "INSERT INTO enrolments (digest, device, code, attempts, made_at, expires_at, kind, name, approve, handle) "
        "SELECT ?, devices.id, ?, 0, ?, ?, ?, ?, ?, ? FROM devices WHERE devices.name = ?",
        (digest, said, now, expires, kind, name, approve, handle, asker),
    )
    if handle is not None:
        device = connection.execute("SELECT id FROM devices WHERE name = ?", (asker,)).fetchone()
        role = None if caller.role is None else str(caller.role)
        named = f"device:{name}"
        asker = None if device is None else device[0]
        audit(connection, jobs.Act(asker, role, JOIN_LINK, None, "admitted", None, named, kind))
    return None


def _joined(
    given: tuple[str, bytes, str, str | None, str | None, bytes, int, str | None],
    audit: jobs.Audit,
    connection: sqlite3.Connection,
) -> tuple[str, str, str] | api.Refused:
    handle, digest, node, key, stamp, passkey, now, pending = given
    _swept(now, audit, connection)
    row = connection.execute(
        "SELECT enrolments.digest, enrolments.device, enrolments.code, enrolments.kind, enrolments.name "
        f"{ASKED} WHERE enrolments.handle = ?",
        (handle,),
    ).fetchone()

    def refused(code: str, kind: str | None = None, name: str | None = None) -> api.Refused:
        named = None if name is None else f"device:{name}"
        audit(connection, jobs.Act(None, None, JOIN, None, code, None, named, f"{kind or 'no link'} from node:{node}"))
        return api.Refused(code)

    if row is None:
        return refused(JOIN_UNKNOWN)
    held, asker, said, kind, name = row
    if not secrets.compare_digest(held, digest):
        connection.execute("UPDATE enrolments SET attempts = attempts + 1 WHERE handle = ?", (handle,))
        return refused(JOIN_UNKNOWN, kind, name)
    if (kind == COMPUTER) != (key is not None):
        return refused(JOIN_KIND, kind, name)
    ended = None if pending is None else connection.execute(PENDING, (pending, node)).fetchone()
    if pending is not None and ended is None:
        return refused(JOIN_DEVICE, kind, name)
    held_by = connection.execute("SELECT id FROM devices WHERE node = ? AND revoked_at IS NULL", (node,)).fetchall()
    if any(ended is None or each[0] != ended[0] for each in held_by):
        return refused(JOIN_NODE, kind, name)
    if key is not None and (
        stamp is None or connection.execute("SELECT 1 FROM devices WHERE fingerprint = ?", (stamp,)).fetchone()
    ):
        return refused(JOIN_KEY, kind, name)
    if connection.execute("SELECT 1 FROM devices WHERE name = ?", (name,)).fetchone() is not None:
        return refused(TAKEN, kind, name)
    if ended is not None:
        connection.execute("DELETE FROM enrolments WHERE device = ?", (ended[0],))
        connection.execute("DELETE FROM devices WHERE id = ?", (ended[0],))
        detail = f"by device:{name} from node:{node}"
        audit(connection, jobs.Act(asker, None, JOIN_REPLACED, None, "admitted", None, f"device:{pending}", detail))
    made = connection.execute(
        "INSERT INTO devices (name, kind, public_key, fingerprint, node, added_at) VALUES (?, ?, ?, ?, ?, ?)",
        (name, approvals.APPROVER, key, stamp, node, now),
    )
    connection.execute("DELETE FROM enrolments WHERE handle = ?", (handle,))
    connection.execute(
        "INSERT INTO enrolments (digest, device, code, attempts, made_at, expires_at) VALUES (?, ?, ?, 0, ?, ?)",
        (passkey, made.lastrowid, said, now, now + passkeys.LINK_LIFE),
    )
    audit(connection, jobs.Act(asker, None, JOIN, None, "admitted", None, f"device:{name}", f"{kind} from node:{node}"))
    return str(name), str(kind), str(said)


def _settable(given: Mapping[str, object], connection: sqlite3.Connection) -> str | None:
    query = "UPDATE devices SET approve = ? WHERE name = ? AND kind = ? AND revoked_at IS NULL"
    changed = connection.execute(query, (given[APPROVE], given[DEVICE], approvals.AGENT)).rowcount
    return None if changed else NO_AGENT


async def _set(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
    return {DEVICE: given[DEVICE], APPROVE: given[APPROVE]}
