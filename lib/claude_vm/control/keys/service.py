"""The key holder: the sealed store behind its socket, one JSON-RPC 2.0 request a line as the service's API frames it,
each verb admitted by the peer's account; a job's grant redeemed on the job's own connection from its own unit, an
input taken once, and every release a line of a log the key holder's account alone writes
(docs/architecture/engine.md §16.11)."""

from __future__ import annotations

import base64
import json
import math
import os
import re
import socket
import struct
import sys
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from secrets import token_urlsafe
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, cast

from claude_vm.control import names
from claude_vm.control.keys import store
from claude_vm.control.keys.store import PASSPHRASE, Store
from claude_vm.control.names import Role
from claude_vm.control.service import admission, api
from claude_vm.control.service.api import ARGUMENTS, LIVE, Error, Refused
from claude_vm.fleet import files
from claude_vm.fleet.secrets import AT, KINDS
from claude_vm.schema import patterns
from claude_vm.secret import Secret

if TYPE_CHECKING:
    import asyncio

UNLOCK: Final = "unlock"
PUT: Final = "secret.put"
INPUT_PUT: Final = "input.put"
STATUS: Final = "status"
LOCK: Final = "lock"
OPEN: Final = "grant.open"
REDEEM: Final = "grant.redeem"
GET: Final = "secret.get"
INPUT_TAKE: Final = "input.take"
SIGN: Final = "sign.jwt"
EXPORT: Final = "store.export"
SLOT_ADD: Final = "slot.add"
SLOT_REMOVE: Final = "slot.remove"
REKEY: Final = "rekey"
CLOSE: Final = "grant.close"

KEY_ROLES: Final = (Role.SERVICE, Role.JOB, Role.BRIDGE, Role.ROOT)
METHODS: Final[Mapping[Role, frozenset[str]]] = MappingProxyType(
    {
        Role.SERVICE: frozenset({UNLOCK, PUT, INPUT_PUT, STATUS, LOCK, OPEN}),
        Role.BRIDGE: frozenset({UNLOCK, PUT, INPUT_PUT}),
        Role.JOB: frozenset({REDEEM}),
        Role.ROOT: frozenset({SLOT_ADD, SLOT_REMOVE, REKEY}),
    }
)
GRANTED: Final = frozenset({GET, PUT, INPUT_TAKE, SIGN, EXPORT})
PARAMS: Final[Mapping[str, frozenset[str]]] = MappingProxyType(
    {
        UNLOCK: frozenset({"slot", "secret"}),
        PUT: frozenset({"name", "value"}),
        INPUT_PUT: frozenset({"job_id", "name", "value"}),
        STATUS: frozenset(),
        LOCK: frozenset(),
        OPEN: frozenset({"job_id", "kind", "target"}),
        REDEEM: frozenset({"grant"}),
        GET: frozenset({"name"}),
        INPUT_TAKE: frozenset({"name"}),
        SIGN: frozenset({"name", "issuer"}),
        EXPORT: frozenset(),
        SLOT_ADD: frozenset({"slot", "secret"}),
        SLOT_REMOVE: frozenset({"slot"}),
        REKEY: frozenset({"secret"}),
    }
)

CEILING: Final = 900
INPUT_LIFE: Final = 600
JWT_BACK: Final = 60
JWT_LIFE: Final = 540
LOG: Final = "release.jsonl"
ATTEMPTS: Final = "attempts.json"
INPUT: Final = re.compile(r"[a-z][a-z0-9_.]{0,63}")
ISSUER: Final = re.compile(r"[A-Za-z0-9.]{1,64}")
DARWIN_LOCAL_PEERPID: Final = 2
DARWIN_PID: Final = struct.Struct("=i")

ERRORS: Final[Mapping[str, Error]] = MappingProxyType(
    {
        **{
            code: api.ERRORS[code]
            for code in ("parse", "request.invalid", "request.too_long", "method.unknown", "method.not_admitted")
        },
        "store.sealed": api.ERRORS["store.sealed"],
        "internal": api.ERRORS["internal"],
        "arguments": Error(ARGUMENTS, "the arguments are not the method's"),
        "store.none": Error(LIVE, "the key holder holds no store yet"),
        "slot.unknown": Error(LIVE, "the store has no slot of that name"),
        "slot.kept": Error(LIVE, "the passphrase's slot is never taken out"),
        "unlock.refused": Error(LIVE, "that slot does not open with what was given"),
        "unlock.wait": Error(LIVE, "that slot opens again after a wait", ("seconds",)),
        "secret.unknown": Error(LIVE, "no secret the store keeps has that name"),
        "secret.value": Error(ARGUMENTS, "a value that is not of its secret's kind"),
        "secret.unset": Error(LIVE, "that secret is not set"),
        "grant.kind": Error(LIVE, "no kind of job the key holder grants"),
        "grant.unknown": Error(LIVE, "no grant of that ID waits to be redeemed"),
        "grant.unit": Error(LIVE, "the peer is in no job's unit of its own"),
        "grant.refused": Error(LIVE, "the grant's kind and target do not allow that"),
        "input.none": Error(LIVE, "no input of that name waits for this job"),
    }
)


@dataclass(frozen=True)
class Allowed:
    """What a grant of a kind may have: the names it may get, put and sign with, a host's own name only for the
    grant's target unless every_host, and whether it may take the store's ciphertext."""

    get: frozenset[str]
    put: frozenset[str] = frozenset()
    sign: frozenset[str] = frozenset()
    export: bool = False
    every_host: bool = False


GRANTS: Final[Mapping[str, Allowed]] = MappingProxyType(
    {names.READ_STATUS: Allowed(frozenset({store.AUDIT_TOKEN, store.PROBE_KEY}), every_host=True)}
)


@dataclass(eq=False)
class Grant:
    """A grant open for one job, of a kind for a target, and the connection that redeemed it once it is."""

    ident: str
    job_id: str
    kind: str
    target: str
    allowed: Allowed
    peer: Peer | None = None


@dataclass(eq=False)
class Peer:
    """A connection's peer: its uid and role, its unit where its role is a job's, and the grant it redeemed."""

    uid: int | None
    role: Role | None
    unit: str | None = None
    grant: Grant | None = field(default=None, repr=False)


Handler = Callable[[Mapping[str, str], Peer], Awaitable[dict[str, object]]]


def delay(failures: int) -> int:
    """The seconds a slot waits after its failures-th wrong unlock in a row: one, doubled each time, to CEILING."""
    return min(2 ** (failures - 1), CEILING)


def peer_pid(sock: admission.Peer) -> int:
    """The pid of the process at the other end of a connected Unix socket, as the kernel recorded it at connect."""
    if sys.platform == "darwin":
        return DARWIN_PID.unpack(sock.getsockopt(admission.DARWIN_SOL_LOCAL, DARWIN_LOCAL_PEERPID, DARWIN_PID.size))[0]
    ucred = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, admission.LINUX_UCRED.size)
    return admission.LINUX_UCRED.unpack(ucred)[0]


def unit_of(pid: int, proc: Path = Path("/proc")) -> str | None:
    """The last part of pid's control group, its unit's name for a process of a unit's own; None where it has none."""
    try:
        text = (proc / str(pid) / "cgroup").read_text()
    except OSError:
        return None
    for line in text.splitlines():
        if line.startswith("0::/"):
            return line.rpartition("/")[2] or None
    return None


def instance(unit: str | None) -> bool:
    """Whether unit is an instance of the job's template unit."""
    if unit is None:
        return False
    head, at, rest = unit.partition("@")
    given, dot, suffix = rest.rpartition(".")
    return bool(at and given and dot) and head + at + dot + suffix == names.JOB_UNIT


class Holder:
    """The key holder over the store in folder: accounts gives each peer's role by uid, unit a peer's unit by pid, and
    kinds what each kind of job may be granted; fault is given each failure answered internal."""

    def __init__(
        self,
        accounts: Mapping[int, Role],
        folder: Path = Path(names.KEYS_STATE),
        *,
        unit: Callable[[int], str | None] = unit_of,
        kinds: Mapping[str, Allowed] = GRANTS,
        clock: Callable[[], float] = time.time,
        fault: Callable[[str, BaseException], None] | None = None,
    ) -> None:
        self.accounts = accounts
        self.folder = folder
        self.unit = unit
        self.kinds = kinds
        self.clock = clock
        self.fault = fault
        self.store = Store.load(folder)
        self.grants: dict[str, Grant] = {}
        self.shelf: dict[tuple[str, str], tuple[Secret, float]] = {}
        self._lock: asyncio.Lock | None = None
        self._handlers: dict[str, Handler] = {
            UNLOCK: self._unlock,
            PUT: self._put,
            INPUT_PUT: self._input_put,
            STATUS: self._status,
            LOCK: self._lock_store,
            OPEN: self._open,
            REDEEM: self._redeem,
            GET: self._get,
            INPUT_TAKE: self._input_take,
            SIGN: self._sign,
            EXPORT: self._export,
            SLOT_ADD: self._slot_add,
            SLOT_REMOVE: self._slot_remove,
            REKEY: self._rekey,
        }

    def peer(self, sock: socket.socket) -> Peer:
        """A connection's peer, read from the kernel as it is accepted: its unit only where its role is a job's."""
        uid = admission.peer_uid(sock)
        role = self.accounts.get(uid)
        return Peer(uid, role, self.unit(peer_pid(sock)) if role is Role.JOB else None)

    def methods(self, peer: Peer) -> frozenset[str]:
        """What peer is admitted to: GRANTED once it redeemed a grant, else its role's METHODS, or nothing."""
        if peer.grant is not None:
            return GRANTED
        return frozenset() if peer.role is None else METHODS.get(peer.role, frozenset())

    def error(self, code: str, facts: Mapping[str, str] | None = None) -> dict[str, object]:
        """The error object of a code of ERRORS: its number, its message and its data, the code and facts."""
        known = ERRORS[code]
        return {"code": known.number, "message": known.message, "data": {"code": code, **(facts or {})}}

    async def dispatch(self, request: api.Request, peer: Peer) -> dict[str, object]:
        """{"result": ...}, or {"error": ...} with a code of ERRORS; a refusal of a code or facts ERRORS has not got,
        or any other exception, is internal and given to fault."""
        handler = self._handlers.get(request.method)
        if handler is None:
            return {"error": self.error("method.unknown")}
        try:
            if request.method not in self.methods(peer):
                return {"error": self.error("method.not_admitted")}
            return {"result": await handler(_arguments(request.method, request.params), peer)}
        except Refused as refused:
            known = ERRORS.get(refused.code)
            if known is not None and set(refused.facts) == set(known.facts):
                return {"error": self.error(refused.code, refused.facts)}
            failed: Exception = refused
        except Exception as error:
            failed = error
        if self.fault is not None:
            self.fault(request.method, failed)
        return {"error": self.error("internal")}

    async def answer(self, line: bytes, peer: Peer) -> bytes:
        """The line that answers one line read off the socket, with the request's ID where it has one of its form."""
        ident: int | str | None = None
        try:
            message = api._parse(line)
            ident = api._ident(message)
            request = api._request(message)
        except Refused as refused:
            return api._line(ident, {"error": self.error(refused.code)})
        return api._line(ident, await self.dispatch(request, peer))

    def end(self, peer: Peer) -> None:
        """A connection ended: the grant it redeemed ends, and every input left for that grant's job is dropped."""
        grant, peer.grant = peer.grant, None
        if grant is None:
            return
        self.grants.pop(grant.ident, None)
        self.shelf = {key: item for key, item in self.shelf.items() if key[0] != grant.job_id}
        self._log(grant, CLOSE)

    async def serve(self, sock: socket.socket) -> asyncio.Server:
        """Serves on sock, a listening Unix socket whose path is never removed, a line past api.LINE_MOST bytes answered
        request.too_long and its connection closed; each connection's end is given to end."""
        import asyncio

        async def connected(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            peer = self.peer(writer.get_extra_info("socket"))
            try:
                while True:
                    try:
                        line = await reader.readuntil(b"\n")
                    except asyncio.LimitOverrunError:
                        writer.write(api._line(None, {"error": self.error("request.too_long")}))
                        await writer.drain()
                        return
                    except asyncio.IncompleteReadError:
                        return
                    writer.write(await self.answer(line, peer))
                    await writer.drain()
            except ConnectionError:
                return
            finally:
                try:
                    self.end(peer)
                finally:
                    writer.close()

        return await asyncio.start_unix_server(
            connected, sock=sock, limit=api.LINE_MOST, backlog=socket.SOMAXCONN, cleanup_socket=False
        )

    def _serial(self) -> asyncio.Lock:
        import asyncio

        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    def _made(self) -> Store:
        if self.store is None:
            raise Refused("store.none")
        return self.store

    def _grant(self, peer: Peer) -> Grant:
        if peer.grant is None:
            raise Refused("method.not_admitted")
        return peer.grant

    def _attempts(self) -> dict[str, tuple[int, float]]:
        try:
            given = json.loads((self.folder / ATTEMPTS).read_text())
        except FileNotFoundError:
            return {}
        if not isinstance(given, dict):
            raise store.Unreadable("the key holder's count of wrong unlocks is not a mapping")
        counted: dict[str, tuple[int, float]] = {}
        for slot, each in given.items():
            if not (isinstance(each, list) and len(each) == 2 and type(each[0]) is int):
                raise store.Unreadable("the key holder's count of wrong unlocks holds a slot in no form")
            counted[slot] = (each[0], float(each[1]))
        return counted

    def _count(self, slot: str, counted: tuple[int, float] | None) -> None:
        attempts = self._attempts()
        if counted is None:
            attempts.pop(slot, None)
        else:
            attempts[slot] = counted
        files.write(self.folder / ATTEMPTS, json.dumps({slot: list(each) for slot, each in attempts.items()}) + "\n")

    def _log(
        self, grant: Grant, verb: str, name: str | None = None, version: int | None = None, refused: str | None = None
    ) -> None:
        line: dict[str, object] = {
            "time": datetime.fromtimestamp(self.clock(), UTC).isoformat(timespec="milliseconds"),
            "grant": grant.ident,
            "job_id": grant.job_id,
            "kind": grant.kind,
            "name": name,
            "version": version,
            "verb": verb,
        }
        if refused is not None:
            line["refused"] = refused
        written = os.open(self.folder / LOG, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_CLOEXEC, 0o600)
        try:
            os.write(written, (json.dumps(line, separators=(",", ":")) + "\n").encode())
        finally:
            os.close(written)

    def _granted(self, grant: Grant, verb: str, entry: str, allowed: frozenset[str]) -> None:
        try:
            store.rule(entry)
        except Refused:
            self._log(grant, verb, refused="secret.unknown")
            raise
        name, at, owner = entry.partition(AT)
        if name not in allowed or (at and not grant.allowed.every_host and owner != grant.target):
            self._log(grant, verb, entry, refused="grant.refused")
            raise Refused("grant.refused")

    def _released(self, grant: Grant, verb: str, entry: str) -> tuple[Secret, int]:
        try:
            return self._made().get(entry)
        except Refused as refused:
            self._log(grant, verb, entry, refused=refused.code)
            raise

    def _sweep(self) -> None:
        now = self.clock()
        self.shelf = {key: item for key, item in self.shelf.items() if item[1] > now}

    async def _unlock(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        import asyncio

        slot = given["slot"]
        async with self._serial():
            held = self._made()
            if slot not in held.slots:
                raise Refused("slot.unknown")
            failures, until = self._attempts().get(slot, (0, 0.0))
            now = self.clock()
            if now < until:
                raise Refused("unlock.wait", seconds=str(math.ceil(until - now)))
            if await asyncio.to_thread(held.unlock, slot, Secret(given["secret"])):
                if failures:
                    self._count(slot, None)
                return {"sealed": False}
            self._count(slot, (failures + 1, self.clock() + delay(failures + 1)))
            raise Refused("unlock.refused")

    async def _put(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        entry = given["name"]
        if peer.grant is not None:
            self._granted(peer.grant, PUT, entry, peer.grant.allowed.put)
        async with self._serial():
            version = self._made().put(entry, Secret(given["value"]))
        if peer.grant is not None:
            self._log(peer.grant, PUT, entry, version)
        return {"version": version}

    async def _input_put(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        job_id, name = given["job_id"], given["name"]
        if not (api._ID.fullmatch(job_id) and INPUT.fullmatch(name) and KINDS["word"].allows(given["value"])):
            raise Refused("arguments")
        self._sweep()
        self.shelf[job_id, name] = (Secret(given["value"]), self.clock() + INPUT_LIFE)
        return {}

    async def _status(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        held = self.store
        return {
            "made": held is not None,
            "sealed": held is None or held.sealed,
            "secrets": {} if held is None else held.names(),
            "slots": [] if held is None else sorted(held.slots),
            "grants": len(self.grants),
        }

    async def _lock_store(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        async with self._serial():
            if self.store is not None:
                self.store.lock()
        return {"sealed": True}

    async def _open(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        job_id, kind, target = given["job_id"], given["kind"], given["target"]
        if not (api._ID.fullmatch(job_id) and patterns.full("vm_name", target) and "," not in target):
            raise Refused("arguments")
        allowed = self.kinds.get(kind)
        if allowed is None:
            raise Refused("grant.kind")
        grant = Grant(token_urlsafe(24), job_id, kind, target, allowed)
        self.grants[grant.ident] = grant
        self._log(grant, OPEN)
        return {"grant": grant.ident}

    async def _redeem(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        grant = self.grants.get(given["grant"])
        refused = None
        if not instance(peer.unit) or any(
            other.peer is not None and other.peer.unit == peer.unit for other in self.grants.values()
        ):
            refused = "grant.unit"
        elif grant is None or grant.peer is not None:
            refused = "grant.unknown"
        if refused is not None:
            if grant is not None:
                self._log(grant, REDEEM, refused=refused)
            raise Refused(refused)
        grant = cast("Grant", grant)
        grant.peer, peer.grant = peer, grant
        self._log(grant, REDEEM)
        return {"job_id": grant.job_id, "kind": grant.kind, "target": grant.target}

    async def _get(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        grant, entry = self._grant(peer), given["name"]
        self._granted(grant, GET, entry, grant.allowed.get)
        value, version = self._released(grant, GET, entry)
        self._log(grant, GET, entry, version)
        return {"value": value.reveal(), "version": version}

    async def _input_take(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        grant, name = self._grant(peer), given["name"]
        said = name if INPUT.fullmatch(name) else None
        self._sweep()
        held = self.shelf.pop((grant.job_id, name), None)
        if held is None:
            self._log(grant, INPUT_TAKE, said, refused="input.none")
            raise Refused("input.none")
        self._log(grant, INPUT_TAKE, said)
        return {"value": held[0].reveal()}

    async def _sign(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        grant, entry, issuer = self._grant(peer), given["name"], given["issuer"]
        if not ISSUER.fullmatch(issuer):
            raise Refused("arguments")
        self._granted(grant, SIGN, entry, grant.allowed.sign)
        key, version = self._released(grant, SIGN, entry)
        signed = _jwt(key, issuer, int(self.clock()))
        self._log(grant, SIGN, entry, version)
        return {"jwt": signed}

    async def _export(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        grant = self._grant(peer)
        if not grant.allowed.export:
            self._log(grant, EXPORT, refused="grant.refused")
            raise Refused("grant.refused")
        document = self._made().exported()
        self._log(grant, EXPORT)
        return {"store": document}

    async def _slot_add(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        import asyncio

        slot = given["slot"]
        if not (store.SLOT.fullmatch(slot) and KINDS["password"].allows(given["secret"])):
            raise Refused("arguments")
        secret = Secret(given["secret"])
        async with self._serial():
            if self.store is not None:
                await asyncio.to_thread(self.store.add_slot, slot, secret)
            elif slot == PASSPHRASE:
                self.store = await asyncio.to_thread(Store.create, self.folder, {slot: secret})
            else:
                raise Refused("store.none")
        return {}

    async def _slot_remove(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        async with self._serial():
            self._made().remove_slot(given["slot"])
        return {}

    async def _rekey(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        import asyncio

        if not KINDS["password"].allows(given["secret"]):
            raise Refused("arguments")
        async with self._serial():
            await asyncio.to_thread(self._made().rekey, Secret(given["secret"]))
        return {}


def _arguments(method: str, params: object) -> dict[str, str]:
    members = api._members(params)
    if members is None or members.keys() != PARAMS[method]:
        raise Refused("arguments")
    given: dict[str, str] = {}
    for name, value in members.items():
        if not isinstance(value, str):
            raise Refused("arguments")
        given[name] = value
    return given


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _jwt(key: Secret, issuer: str, now: int) -> str:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    private = serialization.load_pem_private_key(key.reveal().encode(), password=None)
    if not isinstance(private, rsa.RSAPrivateKey):
        raise Refused("secret.value")
    head = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode())
    claims = {"iat": now - JWT_BACK, "exp": now + JWT_LIFE, "iss": issuer}
    signed = f"{head}.{_b64(json.dumps(claims, separators=(',', ':')).encode())}"
    return f"{signed}.{_b64(private.sign(signed.encode(), padding.PKCS1v15(), hashes.SHA256()))}"
