"""The key holder: the sealed store behind its socket, one JSON-RPC 2.0 request a line as the service's API frames it,
each verb admitted by the peer's account, a bridge's by its device's kind, a device's put or removal for the closed
list's fleet-wide names alone; a grant redeemed on the job's own connection from its unit, an input taken once; every
release, every refusal on a grant and every write of no grant's a line of a log the key holder alone writes; a
job's unit found in the jobs slice's cgroup.procs, never /proc (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import base64
import contextlib
import errno
import hashlib
import json
import math
import os
import re
import signal
import socket
import stat
import struct
import sys
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Generator, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from secrets import token_urlsafe
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, cast

from claude_vm import checks
from claude_vm.control import names
from claude_vm.control.keys import store
from claude_vm.control.keys.store import PASSPHRASE, Store
from claude_vm.control.names import Role
from claude_vm.control.service import admission, api
from claude_vm.control.service.admission import Kind
from claude_vm.control.service.api import ARGUMENTS, LIVE, Error, Refused
from claude_vm.fleet import files
from claude_vm.fleet.secrets import AT, KINDS, ROWS
from claude_vm.schema import patterns
from claude_vm.secret import Secret

if TYPE_CHECKING:
    import asyncio

    from claude_vm.control.keys.relay import Agent

UNLOCK: Final = "unlock"
PUT: Final = "secret.put"
REMOVE: Final = "secret.remove"
INPUT_PUT: Final = "input.put"
INPUT_DROP: Final = "input.drop"
APPROVED: Final = "secret.approved"
STATUS: Final = "status"
LOCK: Final = "lock"
OPEN: Final = "grant.open"
CLOSE: Final = "grant.close"
DEVICES_SET: Final = "devices.set"
DEVICE_REVOKE: Final = "device.revoke"
REDEEM: Final = "grant.redeem"
GET: Final = "secret.get"
INPUT_TAKE: Final = "input.take"
SIGN: Final = "sign.jwt"
EXPORT: Final = "store.export"
SLOT_ADD: Final = "slot.add"
SLOT_REMOVE: Final = "slot.remove"
REKEY: Final = "rekey"
AGENT_LOAD: Final = "agent.load"
KEYS_MAKE: Final = "keys.make"
HOST_FILE: Final = "host.file"
HOST_UNFILE: Final = "host.unfile"
HOST_RELEASED: Final = "host.released"
HOST_KEY: Final = "host.key"
STATUS_FACTS: Final = "status.facts"
STATUS_KEYED: Final = "status.keyed"
SETTING_GET: Final = "setting.get"
KEY_PUBLIC: Final = "key.public"
COMPUTER_KEEP: Final = "computer.keep"
WRAP: Final = "store.wrap"
REKEY_APPROVED: Final = "rekey.approved"
PASSWORD: Final = "vm_password"
TOKEN: Final = "token"
START: Final = "start"

KEY_ROLES: Final = (Role.SERVICE, Role.JOB, Role.BRIDGE, Role.ROOT)
DEVICE_ROLES: Final = frozenset({Role.SERVICE, Role.BRIDGE})
METHODS: Final[Mapping[Role, frozenset[str]]] = MappingProxyType(
    {
        Role.SERVICE: frozenset(
            {UNLOCK, PUT, REMOVE, INPUT_PUT, APPROVED, STATUS, LOCK, OPEN, CLOSE, DEVICES_SET, DEVICE_REVOKE}
            | {AGENT_LOAD, HOST_RELEASED, HOST_KEY, REKEY_APPROVED, INPUT_DROP}
        ),
        Role.BRIDGE: frozenset({UNLOCK, PUT, INPUT_PUT, REKEY}),
        Role.JOB: frozenset({REDEEM}),
        Role.ROOT: frozenset({SLOT_ADD, SLOT_REMOVE, REKEY, STATUS, UNLOCK, PUT, KEYS_MAKE, HOST_FILE, COMPUTER_KEEP}),
    }
)
DEVICE_METHODS: Final[Mapping[Kind, frozenset[str]]] = MappingProxyType(
    {
        Kind.COMPUTER: frozenset({UNLOCK, PUT, INPUT_PUT, REKEY}),
        Kind.AGENT: frozenset({INPUT_PUT}),
        Kind.EDITOR: frozenset(),
    }
)
GRANTED: Final = frozenset(
    {GET, PUT, INPUT_TAKE, SIGN, EXPORT, HOST_FILE, HOST_UNFILE, HOST_KEY, STATUS_FACTS, STATUS_KEYED, SETTING_GET}
    | {KEY_PUBLIC}
)
REMOVABLE: Final = frozenset({"anthropic_api_key"})
WRITES: Final = frozenset({PUT, REMOVE, KEYS_MAKE, COMPUTER_KEEP, REKEY})
PARAMS: Final[Mapping[str, frozenset[str]]] = MappingProxyType(
    {
        UNLOCK: frozenset({"slot", "secret"}),
        PUT: frozenset({"name", "value"}),
        REMOVE: frozenset({"name"}),
        INPUT_PUT: frozenset({"job_id", "name", "value"}),
        INPUT_DROP: frozenset({"job_id"}),
        APPROVED: frozenset({"device", "name"}),
        REKEY_APPROVED: frozenset({"device"}),
        STATUS: frozenset(),
        LOCK: frozenset(),
        OPEN: frozenset({"job_id", "kind", "target", "unit"}),
        CLOSE: frozenset({"grant"}),
        DEVICES_SET: frozenset({"devices"}),
        DEVICE_REVOKE: frozenset({"device"}),
        REDEEM: frozenset({"grant"}),
        GET: frozenset({"name"}),
        INPUT_TAKE: frozenset({"name"}),
        SIGN: frozenset({"name", "issuer"}),
        EXPORT: frozenset(),
        SLOT_ADD: frozenset({"slot", "secret"}),
        SLOT_REMOVE: frozenset({"slot"}),
        REKEY: frozenset({"secret"}),
        AGENT_LOAD: frozenset(),
        KEYS_MAKE: frozenset(),
        HOST_FILE: frozenset({"host", "key"}),
        HOST_UNFILE: frozenset({"host"}),
        HOST_RELEASED: frozenset({"host"}),
        HOST_KEY: frozenset({"host"}),
        STATUS_FACTS: frozenset({"host"}),
        STATUS_KEYED: frozenset({"host"}),
        SETTING_GET: frozenset({"name"}),
        KEY_PUBLIC: frozenset(),
        COMPUTER_KEEP: frozenset({"device", "recipient"}),
    }
)
OPTIONAL: Final[Mapping[str, frozenset[str]]] = MappingProxyType(
    {OPEN: frozenset({"hosts"}), KEY_PUBLIC: frozenset({"name"})}
)
MADE_KEYS: Final = (store.FLEET_KEY, store.PROBE_KEY, store.HOP_KEY)
DEVICE_MEMBERS: Final = frozenset({"device", "kind", "revoked"})
KEY_CHANNELS: Final = frozenset({"input"})

CEILING: Final = 900
LONGEST: Final = CEILING.bit_length() + 1
INPUT_LIFE: Final = 600
APPROVED_LIFE: Final = 120
JWT_BACK: Final = 60
JWT_LIFE: Final = 540
DEVICES_MOST: Final = 1024
HOSTS_MOST: Final = 1024
DIGEST: Final = 16
LOG: Final = "release.jsonl"
COMPUTER: Final = "computer.json"
COMPUTER_FORMAT: Final = 1
COMPUTER_MOST: Final = 4096
LOG_MODE: Final = 0o600
ATTEMPTS: Final = "attempts.json"
INPUT: Final = re.compile(r"[a-z][a-z0-9_.]{0,63}")
ISSUER: Final = re.compile(r"[A-Za-z0-9.]{1,64}")
SLICE: Final = ".slice"
CGROUP: Final = Path("/sys/fs/cgroup")
PROCS: Final = "cgroup.procs"
INSTANCE: Final = re.compile(r"[A-Za-z0-9:_.\\-]{1,200}\Z")
DARWIN_LOCAL_PEERPID: Final = 2
DARWIN_PID: Final = struct.Struct("=i")
PIDFD: Final = struct.Struct("=i")
GENERIC: Final = ("x86_64", "aarch64")
PEERPIDFD: Final[int | None] = getattr(
    socket, "SO_PEERPIDFD", 77 if sys.platform == "linux" and os.uname().machine in GENERIC else None
)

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
        "store.full": Error(LIVE, f"the store would be over {store.MOST} bytes"),
        "slot.unknown": Error(LIVE, "the store has no slot of that name"),
        "slot.kept": Error(LIVE, "the passphrase's slot is never taken out"),
        "slot.machine": Error(LIVE, "the machine slot is taken out before a re-key"),
        "store.kept": Error(LIVE, "the store is sealed, but systemd still keeps its identity for the next start"),
        "unlock.refused": Error(LIVE, "that slot does not open with what was given"),
        "unlock.wait": Error(LIVE, "that slot opens again after a wait", ("seconds",)),
        "unlock.busy": Error(
            LIVE, "the slot's work factor is more than this computer opens now, busy or slower: nothing was tried"
        ),
        "secret.unknown": Error(LIVE, "no secret the store keeps has that name"),
        "secret.value": Error(ARGUMENTS, "a value that is not of its secret's kind"),
        "secret.unset": Error(LIVE, "that secret is not set"),
        "secret.kept": Error(LIVE, "that secret is never taken out"),
        "secret.device": Error(LIVE, "a device puts or takes out only a secret of the vault's list for the fleet"),
        "secret.unapproved": Error(LIVE, "a secret is put only once, after a passkey approved its entry"),
        "rekey.unapproved": Error(LIVE, "a computer's re-key is taken only once, after a person approved it"),
        "grant.kind": Error(LIVE, "no kind of job the key holder grants"),
        "grant.unknown": Error(LIVE, "no grant of that ID waits to be redeemed"),
        "grant.unit": Error(LIVE, "the peer is not in the unit the grant names"),
        "grant.refused": Error(LIVE, "the grant's kind and target do not allow that"),
        "input.none": Error(LIVE, "no input of that name waits for this job"),
        "agent.unloaded": Error(LIVE, "OpenSSH's agent did not take the fleet key"),
        "agent.kept": Error(LIVE, "the store is sealed, but OpenSSH's agent may still hold the fleet key"),
        "unlock.unloaded": Error(LIVE, "the store is unsealed, but OpenSSH's agent did not take the fleet key"),
        "host.differs": Error(LIVE, "another key is filed for that host, and a host's key is never replaced"),
        "host.elsewhere": Error(LIVE, "that key is filed for another host, and a key is filed for one host alone"),
        "host.unfiled": Error(LIVE, "no key is filed for that host"),
        "wrap.unkept": Error(
            LIVE,
            "no computer's key is kept to wrap the store's identity for: a control or control --rebuild stopped before"
            " it kept one is run again at the computer that ran it, and a controller made already keeps one again"
            " when it is rebuilt from its last export with its control VM stopped (control --rebuild)",
        ),
        "wrap.device": Error(LIVE, "the computer whose key is kept did not ask, or is no computer now, or is revoked"),
    }
)


@dataclass(frozen=True)
class Allowed:
    """What a grant of a kind may have: names to get, put and sign with, a host's own only for its target (every_host:
    any; hosted: the hosts it was opened with), the store's ciphertext, signing through the relay (host.key for its
    target, and where handed each machine it was opened with, listed: a listed machine's too), filing a VM's host key
    and taking one out, facts, status's names and the VMs' password keyed, settings (setting.get), wrap (the identity
    sealed to the computer root kept), public and reader (key.public's fleet key's and probe key's lines; §16.11)."""

    get: frozenset[str]
    put: frozenset[str] = frozenset()
    sign: frozenset[str] = frozenset()
    export: bool = False
    every_host: bool = False
    agent: bool = False
    file: bool = False
    unfile: bool = False
    handed: bool = False
    hosted: bool = False
    facts: bool = False
    settings: frozenset[str] = frozenset()
    wrap: bool = False
    listed: bool = False
    public: bool = False
    reader: bool = False


TAILSCALE_API: Final = frozenset({"tailscale_api_token", "tailscale_oauth_client_id", "tailscale_oauth_client_secret"})
FLEETS: Final = frozenset(row.name for row in ROWS if row.scope == "global")
HOSTED: Final = frozenset(
    {row.name for row in ROWS if row.scope == "host"}
    | {name for name, (scope, _) in store.ADDED.items() if scope == "host"}
)
GRANTS: Final[Mapping[str, Allowed]] = MappingProxyType(
    {
        names.READ_STATUS: Allowed(
            frozenset({store.AUDIT_TOKEN, store.PROBE_KEY, store.HOP_KEY}), hosted=True, facts=True, public=True
        ),
        names.CHECK_API_KEY: Allowed(frozenset()),
        names.LIST_GITHUB: Allowed(frozenset({store.GITHUB_ACCESS, "github_token"})),
        names.START_SIGNIN: Allowed(frozenset({store.HOP_KEY}), agent=True),
        names.COMPLETE_SIGNIN: Allowed(frozenset({store.HOP_KEY}), agent=True),
        names.TAKE_MACHINE: Allowed(frozenset({store.HOP_KEY}), agent=True),
        names.RETIRE_KEYED: Allowed(frozenset({store.HOP_KEY, store.CHANGE_TOKEN}), agent=True, hosted=True),
        names.START_TAILSCALE: Allowed(frozenset({store.HOP_KEY, store.CHANGE_TOKEN}), agent=True, hosted=True),
        names.CHECK_TAILSCALE: Allowed(frozenset({store.HOP_KEY, store.CHANGE_TOKEN}), agent=True, hosted=True),
        names.CANCEL_SIGNIN: Allowed(frozenset({store.HOP_KEY}), agent=True),
        names.SCAN_MACHINE: Allowed(frozenset()),
        names.PROVE_MACHINE: Allowed(frozenset(), agent=True, file=True, unfile=True, reader=True),
        names.RENEW_GITHUB: Allowed(
            frozenset(
                {store.GITHUB_LOGIN, store.GITHUB_ACCESS, store.GITHUB_REFUSED, store.GITHUB_DELIVERED, store.HOP_KEY}
            ),
            put=frozenset(
                {
                    store.GITHUB_LOGIN,
                    store.GITHUB_ACCESS,
                    store.GITHUB_EXPIRES,
                    store.GITHUB_REFUSED,
                    store.GITHUB_DELIVERED,
                }
            ),
            agent=True,
            handed=True,
        ),
        names.MINT_GITHUB: Allowed(
            frozenset({store.GITHUB_APP_ID, store.HOP_KEY}), sign=frozenset({store.GITHUB_APP_KEY}), agent=True
        ),
        names.MAKE_GITHUB_APP: Allowed(frozenset({store.GITHUB_APP_ID}), put=frozenset({store.GITHUB_APP_STARTED})),
        names.COMPLETE_GITHUB_APP: Allowed(
            frozenset({store.GITHUB_APP_ID, store.GITHUB_APP_STARTED}),
            put=frozenset({store.GITHUB_APP_ID, store.GITHUB_APP_KEY, store.GITHUB_APP_STARTED}),
        ),
        names.BUILD_IMAGES: Allowed(frozenset({store.CHANGE_TOKEN}), agent=True, file=True, unfile=True, public=True),
        names.COLLECT_IMAGES: Allowed(frozenset({store.CHANGE_TOKEN}), every_host=True),
        names.READ_POOLS: Allowed(frozenset({store.CHANGE_TOKEN}), every_host=True),
        names.EXPORT_BACKUP: Allowed(frozenset(), export=True),
        names.RETIRE_HANDED: Allowed(frozenset(), export=True, wrap=True),
        names.DEPLOY: Allowed(
            frozenset(row.name for row in ROWS) - TAILSCALE_API | {store.HOP_KEY},
            agent=True,
            file=True,
            handed=True,
            settings=frozenset({store.MANAGED}),
            listed=True,
            public=True,
            reader=True,
        ),
        names.DESTROY: Allowed(
            frozenset({store.CHANGE_TOKEN, "vm_password", "github_token", store.HOP_KEY}) | TAILSCALE_API,
            agent=True,
            unfile=True,
            handed=True,
            listed=False,
            public=False,
        ),
    }
)


@dataclass(frozen=True)
class Device:
    """A device as the service gives it: its kind, and whether it is revoked."""

    kind: Kind
    revoked: bool


@dataclass(eq=False)
class Grant:
    """A grant open for one job, of a kind for a target, held to the job's unit, the machines the service handed it
    (hosts, by identity: a renewal's), the connection that redeemed it once it is, and the VMs' identities it filed a
    key under now (filed, host.file's, once its line is written); digest names it in the log."""

    ident: str
    job_id: str
    kind: str
    target: str
    unit: str
    allowed: Allowed
    hosts: frozenset[str] = frozenset()
    peer: Peer | None = None
    filed: set[str] = field(default_factory=set[str])
    digest: str = field(init=False)

    def __post_init__(self) -> None:
        self.digest = hashlib.sha256(self.ident.encode()).hexdigest()[:DIGEST]


@dataclass(eq=False)
class Peer:
    """A connection's peer: its uid and role, its control group where its role is a job's, the device a bridge's
    attaches, the grant it redeemed and its connection."""

    uid: int | None
    role: Role | None
    group: str | None = None
    device: str | None = None
    grant: Grant | None = field(default=None, repr=False)
    connection: admission.Connection | None = field(default=None, repr=False)


Handler = Callable[[Mapping[str, Any], Peer], Awaitable[dict[str, object]]]


def delay(failures: int) -> int:
    """The seconds a slot waits after its failures-th wrong unlock in a row: one, doubled each time, to CEILING."""
    return min(2 ** (failures - 1), CEILING)


def peer_pid(sock: admission.Peer) -> int:
    """The pid of the process at the other end of a connected Unix socket, as the kernel recorded it at connect."""
    if sys.platform == "darwin":
        return DARWIN_PID.unpack(sock.getsockopt(admission.DARWIN_SOL_LOCAL, DARWIN_LOCAL_PEERPID, DARWIN_PID.size))[0]
    ucred = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, admission.LINUX_UCRED.size)
    return admission.LINUX_UCRED.unpack(ucred)[0]


def peer_group(sock: admission.Peer, group: Callable[[int], str | None]) -> str | None:
    """group's answer for the pid at the other end of sock, None where the process that connected has ended before it
    is read, so its pid reused names no unit (SO_PEERPIDFD, Linux 6.5); without SO_PEERPIDFD, the answer as read."""
    handle = None
    if PEERPIDFD is not None:
        try:
            handle = PIDFD.unpack(sock.getsockopt(socket.SOL_SOCKET, PEERPIDFD, PIDFD.size))[0]
        except OSError as error:
            if error.errno != errno.ENOPROTOOPT:
                return None
    try:
        found = group(peer_pid(sock))
        return found if handle is None or _lives(handle) else None
    finally:
        if handle is not None:
            os.close(handle)


def _lives(pidfd: int) -> bool:
    if sys.platform != "linux":
        return True
    try:
        with contextlib.suppress(PermissionError):
            signal.pidfd_send_signal(pidfd, 0)
    except ProcessLookupError:
        return False
    return True


def slice_group(name: str) -> str:
    """The control group of the slice name as the system manager makes it: under one slice for each dash of its name,
    from the root."""
    stems = name.removesuffix(SLICE).split("-")
    return "".join(f"/{'-'.join(stems[: depth + 1])}{SLICE}" for depth in range(len(stems)))


def group_of(pid: int, root: Path = CGROUP) -> str | None:
    """pid's control group where it is a unit's under the jobs slice, found in that unit's cgroup.procs under root, the
    unified hierarchy; None elsewhere. Never /proc/<pid>, which the key holder's ProtectProc= hides."""
    jobs = slice_group(names.JOBS_SLICE)
    try:
        units = sorted(root.joinpath(*jobs.split("/")[1:]).iterdir())
    except OSError:
        return None
    for unit in units:
        try:
            procs = (unit / PROCS).read_text().split()
        except OSError:
            continue
        if str(pid) in procs:
            return f"{jobs}/{unit.name}"
    return None


def _handed(identity: str, listed: bool) -> bool:
    """Whether identity is one a grant may be handed: a VM's, or where listed a listed machine's (card L44c)."""
    from claude_vm.ssh import runner

    return bool(checks.HOST_KEY_ALIAS_RE.fullmatch(identity) or (listed and runner.LISTED_IDENTITY.fullmatch(identity)))


def instance(unit: str) -> bool:
    """Whether unit is an instance of the job's template unit, named as the system manager names a socket's
    per-connection instance; which job it runs is the service's to say."""
    head, at, rest = unit.partition("@")
    given, dot, suffix = rest.rpartition(".")
    return bool(at and dot) and INSTANCE.match(given) is not None and head + at + dot + suffix == names.JOB_UNIT


def in_jobs_slice(group: str | None, unit: str) -> bool:
    """Whether group is unit's control group as the system manager makes it: unit under the jobs slice, under each
    of that slice's parents, one for each dash of its name, from the root."""
    if group is None:
        return False
    parts = group.split("/")
    slices = parts[1:-1]
    if parts[0] or parts[-1] != unit or not slices or slices[-1] != names.JOBS_SLICE:
        return False
    if not all(part.endswith(SLICE) for part in slices):
        return False
    stems = [part.removesuffix(SLICE) for part in slices]
    return all(
        stem.count("-") == depth and (depth == 0 or stem.startswith(stems[depth - 1] + "-"))
        for depth, stem in enumerate(stems)
    )


class Holder:
    """The key holder over the store in folder: accounts gives each peer's role by uid, group a job's control group by
    pid, and kinds what each kind of job may be granted; fault is given each failure answered internal, keep the
    identity to carry across a restart, or None to drop it (kept), and agent the fleet key while unsealed. The service
    gives it the devices the bridge may attach. Each connection's handler that serve starts is held in handling until
    it ends."""

    def __init__(
        self,
        accounts: Mapping[int, Role],
        folder: Path = Path(names.KEYS_STATE),
        *,
        group: Callable[[int], str | None] = group_of,
        kinds: Mapping[str, Allowed] = GRANTS,
        clock: Callable[[], float] = time.time,
        fault: Callable[[str, BaseException], None] | None = None,
        keep: Callable[[store.Identity | None], None] | None = None,
        agent: Agent | None = None,
        credentials: str | Path | None = None,
    ) -> None:
        self.accounts = accounts
        self.credentials = credentials
        self.folder = folder
        self.group = group
        self.kinds = kinds
        self.clock = clock
        self.fault = fault
        self.keep = keep
        self.agent = agent
        self.store = Store.load(folder)
        self.devices: dict[str, Device] = {}
        self.attached: dict[str, set[Peer]] = {}
        self.grants: dict[str, Grant] = {}
        self.shelf: dict[tuple[str, str], tuple[Secret, float]] = {}
        self.approved: dict[tuple[str, str], float] = {}
        self._said: dict[tuple[str, str], float] = {}
        self._lock: asyncio.Lock | None = None
        self.handling: set[asyncio.Task[None]] = set()
        self._released: set[str] | None = None
        self._wrapped: set[str] = set()
        self._handlers: dict[str, Handler] = {
            UNLOCK: self._unlock,
            PUT: self._put,
            REMOVE: self._remove,
            INPUT_PUT: self._input_put,
            INPUT_DROP: self._input_drop,
            APPROVED: self._approved,
            STATUS: self._status,
            LOCK: self._lock_store,
            OPEN: self._open,
            CLOSE: self._close,
            DEVICES_SET: self._devices_set,
            DEVICE_REVOKE: self._device_revoke,
            REDEEM: self._redeem,
            GET: self._get,
            INPUT_TAKE: self._input_take,
            SIGN: self._sign,
            EXPORT: self._export,
            SLOT_ADD: self._slot_add,
            SLOT_REMOVE: self._slot_remove,
            REKEY: self._rekey,
            AGENT_LOAD: self._agent_load,
            KEYS_MAKE: self._keys_make,
            HOST_FILE: self._host_file,
            HOST_UNFILE: self._host_unfile,
            HOST_RELEASED: self._host_released,
            HOST_KEY: self._host_key,
            STATUS_FACTS: self._status_facts,
            STATUS_KEYED: self._status_keyed,
            SETTING_GET: self._setting_get,
            KEY_PUBLIC: self._key_public,
            COMPUTER_KEEP: self._computer_keep,
            REKEY_APPROVED: self._rekey_approved,
        }

    def peer(self, sock: socket.socket) -> Peer:
        """A connection's peer, read from the kernel as it is accepted: its control group only where its role is a
        job's, and while the process that connected lives (peer_group)."""
        uid = admission.peer_uid(sock)
        role = self.accounts.get(uid)
        return Peer(uid, role, peer_group(sock, self.group) if role is Role.JOB else None)

    def methods(self, peer: Peer) -> frozenset[str]:
        """What peer is admitted to: GRANTED once it redeemed a grant; a bridge's, its role's narrowed by the kind of
        the device it attached, while that device is known and not revoked, and nothing before; else its role's."""
        if peer.grant is not None:
            return GRANTED
        if peer.role is None:
            return frozenset()
        if peer.role is not Role.BRIDGE:
            return METHODS.get(peer.role, frozenset())
        device = None if peer.device is None else self.devices.get(peer.device)
        if device is None or device.revoked:
            return frozenset()
        return METHODS[Role.BRIDGE] & DEVICE_METHODS[device.kind]

    def attach(self, line: bytes, peer: Peer) -> bool:
        """Whether line, a bridge's first, attaches a device of the input channel known and not revoked, which peer
        is then; the line is never answered."""
        stated = admission.attachment(line, KEY_CHANNELS)
        device = None if stated is None else self.devices.get(stated.device)
        if stated is None or device is None or device.revoked:
            return False
        peer.device = stated.device
        self.attached.setdefault(stated.device, set()).add(peer)
        return True

    def error(self, code: str, facts: Mapping[str, str] | None = None) -> dict[str, object]:
        """The error object of a code of ERRORS: its number, its message and its data, the code and facts."""
        known = ERRORS[code]
        return {"code": known.number, "message": known.message, "data": {"code": code, **(facts or {})}}

    async def dispatch(self, request: api.Request, peer: Peer) -> dict[str, object]:
        """{"result": ...}, or {"error": ...} with a code of ERRORS, a line of the release log where peer holds a
        grant or is a write of no grant's; a refusal of a code or facts ERRORS has not got, or any other exception,
        is internal and given to fault."""
        handler = self._handlers.get(request.method)
        grant = peer.grant
        written = request.method in WRITES and grant is None
        failed: Exception | None = None
        code: str = "internal"
        facts: Mapping[str, str] = {}
        try:
            if handler is None:
                raise Refused("method.unknown")
            if request.method not in self.methods(peer):
                raise Refused("method.not_admitted")
            return {"result": await handler(_arguments(request.method, request.params), peer)}
        except Refused as refused:
            known = ERRORS.get(refused.code)
            if known is not None and set(refused.facts) == set(known.facts):
                code, facts = refused.code, refused.facts
            else:
                failed = refused
        except Exception as error:
            failed = error
        if failed is not None:
            self._failed(request.method, failed)
        if grant is not None or written:
            try:
                verb, name = (request.method, _named(request.method, request.params)) if handler else (None, None)
                if grant is not None:
                    self.log(grant, verb, name, refused=code)
                elif not self._quiet(peer, request.method):
                    self._wrote(peer, request.method, name, None, code)
            except Exception as error:
                self._failed(request.method, error)
        return {"error": self.error(code, facts)}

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
        """A connection ended: its device's attach and the grant it redeemed end, and every input left for that
        grant's job is dropped."""
        if peer.device is not None:
            self.attached.get(peer.device, set()).discard(peer)
        if peer.grant is not None:
            self._ended(peer.grant)

    async def serve(self, sock: socket.socket) -> asyncio.Server:
        """Serves on sock, a listening Unix socket whose path is never removed: a bridge's first line its attach, its
        connection closed unanswered where that is none; a line past api.LINE_MOST bytes answered request.too_long and
        its connection closed; each connection's end given to end."""
        import asyncio

        async def connected(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            peer = self.peer(writer.get_extra_info("socket"))
            peer.connection = writer.transport
            handler = cast("asyncio.Task[None]", asyncio.current_task())
            self.handling.add(handler)  # §16.11
            try:
                if peer.role is Role.BRIDGE:
                    try:
                        line = await reader.readuntil(b"\n")
                    except (asyncio.LimitOverrunError, asyncio.IncompleteReadError):
                        return
                    if not self.attach(line, peer):
                        return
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
                except Exception as error:
                    self._failed(CLOSE, error)
                finally:
                    writer.close()
                    self.handling.discard(handler)

        return await asyncio.start_unix_server(
            connected, sock=sock, limit=api.LINE_MOST, backlog=socket.SOMAXCONN, cleanup_socket=False
        )

    def kept(self, method: str = UNLOCK) -> bool:
        """The identity given to keep while the store is unsealed and has no machine slot (unlock: ask), keep told to
        drop it otherwise; whether keep did, a keep that fails given to fault as method's."""
        if self.keep is None:
            return True
        held = self.store
        try:
            self.keep(None if held is None or store.MACHINE in held.slots else held.identity)
        except OSError as error:
            self._failed(method, error)
            return False
        return True

    async def started(self) -> bool:
        """At the key holder's start: the fleet key given to the agent where the store opened, the agent emptied where
        it did not, so no key a key holder that failed left is held while sealed; whether it was."""
        async with self._serial():
            return await self._loaded(START)

    async def _loaded(self, method: str) -> bool:
        """The agent given the fleet key where the store is unsealed and keeps one, else emptied; whether it was, a
        failure given to fault as method's."""
        import asyncio

        if self.agent is None:
            return True
        held = self.store
        try:
            key = None
            if held is not None and not held.sealed and store.FLEET_KEY in held.kept:
                key = held.get(store.FLEET_KEY)[0]
            await asyncio.to_thread(self.agent.load, key)
        except (OSError, ValueError) as error:
            self._failed(method, error)
            return False
        return True

    def _failed(self, method: str, error: BaseException) -> None:
        if self.fault is not None:
            self.fault(method, error)

    def _still(self, method: str, peer: Peer) -> None:
        if method not in self.methods(peer):
            raise Refused("method.not_admitted")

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

    def _ended(self, grant: Grant) -> None:
        self.grants.pop(grant.ident, None)
        peer, grant.peer = grant.peer, None
        self.shelf = {key: item for key, item in self.shelf.items() if key[0] != grant.job_id}
        if peer is not None:
            peer.grant = None
            if peer.connection is not None:
                peer.connection.close()
        self.log(grant, CLOSE)

    def _close_unadmitted(self) -> None:
        for device, peers in list(self.attached.items()):
            known = self.devices.get(device)
            if known is None or known.revoked:
                del self.attached[device]
                for peer in peers:
                    if peer.connection is not None:
                        peer.connection.close()

    def _attempts(self, now: float) -> dict[str, tuple[int, float]]:
        try:
            given = json.loads((self.folder / ATTEMPTS).read_text())
        except FileNotFoundError:
            return {}
        except ValueError:
            given = None
        longest = (LONGEST, now + CEILING)
        if not isinstance(given, dict):
            counted = {slot: longest for slot in (self.store.slots if self.store is not None else {})}
            self._counted(counted)
            return counted
        counted: dict[str, tuple[int, float]] = {}
        for slot, each in given.items():
            fits = isinstance(each, list) and len(each) == 2 and type(each[0]) is int and each[0] >= 1
            fits = fits and type(each[1]) in (int, float) and math.isfinite(each[1]) and each[1] <= now + CEILING
            counted[slot] = (each[0], float(each[1])) if fits else longest
        if longest in counted.values():
            self._counted(counted)
        return counted

    def _counted(self, counted: Mapping[str, tuple[int, float]]) -> None:
        files.write(self.folder / ATTEMPTS, json.dumps({slot: list(each) for slot, each in counted.items()}) + "\n")

    def _count(self, slot: str, now: float, counted: tuple[int, float] | None) -> None:
        attempts = self._attempts(now)
        if counted is None:
            attempts.pop(slot, None)
        else:
            attempts[slot] = counted
        self._counted(attempts)

    def log(
        self,
        grant: Grant | None,
        verb: str | None,
        name: str | None = None,
        version: int | None = None,
        refused: str | None = None,
        into: int | None = None,
        **more: object,
    ) -> None:
        """One line of the release log, into the log opened already where given: grant's (None where the line is no
        grant's), the verb, the name and version where one was released, the refusal and more; store.Unreadable where
        the log is no file of LOG_MODE."""
        line: dict[str, object] = {
            "time": datetime.fromtimestamp(self.clock(), UTC).isoformat(timespec="milliseconds"),
            "grant": None if grant is None else grant.digest,
            "job_id": None if grant is None else grant.job_id,
            "kind": None if grant is None else grant.kind,
            "name": name,
            "version": version,
            "verb": verb,
            **more,
        }
        if refused is not None:
            line["refused"] = refused
        said = (json.dumps(line, separators=(",", ":")) + "\n").encode()
        if into is not None:
            os.write(into, said)
            return
        with self._opened() as written:
            os.write(written, said)

    @contextlib.contextmanager
    def _opened(self) -> Generator[int]:
        """The release log opened to append, closed after; store.Unreadable where it is no file of LOG_MODE."""
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK
        written = os.open(self.folder / LOG, flags, LOG_MODE)
        try:
            held = os.fstat(written)
            if not stat.S_ISREG(held.st_mode) or stat.S_IMODE(held.st_mode) != LOG_MODE:
                raise store.Unreadable(f"the release log is not a regular file of mode {LOG_MODE:o}")
            yield written
        finally:
            os.close(written)

    def _quiet(self, peer: Peer, method: str) -> bool:
        """Whether an agent's refused write goes unlogged: one was logged for its device and method within
        api.SAID_EVERY, or api.KEPT_MOST are kept; else it is taken as logged now. Never a person's device."""
        device = None if peer.device is None else self.devices.get(peer.device)
        if device is None or device.kind is not Kind.AGENT:
            return False
        now = self.clock()
        self._said = {key: at for key, at in self._said.items() if now - at < api.SAID_EVERY}
        if (peer.device, method) in self._said or len(self._said) >= api.KEPT_MOST:
            return True
        self._said[peer.device or "", method] = now
        return False

    def _wrote(
        self,
        peer: Peer,
        verb: str,
        name: str | None,
        version: int | None,
        refused: str | None = None,
        into: int | None = None,
    ) -> None:
        self.log(None, verb, name, version, refused, into, device=peer.device, role=peer.role)

    @contextlib.asynccontextmanager
    async def _writing(self, peer: Peer, verb: str) -> AsyncGenerator[list[tuple[str, int | None]]]:
        """The store held for a write, the release log opened and checked first so that nothing lands unlogged; a line
        for each entry (its name and version) the body adds as it puts it, peer's grant's or else peer's own, written
        once the store is let go, though the body then refuses."""
        self._made()
        with self._opened() as log:
            written: list[tuple[str, int | None]] = []
            try:
                async with self._serial():
                    self._still(verb, peer)
                    yield written
            finally:
                for entry, version in written:
                    if peer.grant is not None:
                        self.log(peer.grant, verb, entry, version, into=log)
                    else:
                        self._wrote(peer, verb, entry, version, into=log)

    def _granted(self, grant: Grant, entry: str, allowed: frozenset[str]) -> None:
        from claude_vm.hosts import model

        store.rule(entry)
        name, at, owner = entry.partition(AT)
        mine = owner in grant.hosts if grant.allowed.hosted else owner == grant.target and not model.name_refusal(owner)
        if name not in allowed or (at and not grant.allowed.every_host and not mine):
            raise Refused("grant.refused")

    def _sweep(self) -> None:
        now = self.clock()
        self.shelf = {key: item for key, item in self.shelf.items() if item[1] > now}
        self.approved = {key: until for key, until in self.approved.items() if until > now}

    async def _unlock(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        import asyncio

        slot = given["slot"]
        async with self._serial():
            self._still(UNLOCK, peer)
            held = self._made()
            if slot not in held.slots:
                raise Refused("slot.unknown")
            now = self.clock()
            failures, until = self._attempts(now).get(slot, (0, 0.0))
            if now < until:
                raise Refused("unlock.wait", seconds=str(math.ceil(until - now)))
            identity = await asyncio.to_thread(held.opened, slot, Secret(given["secret"]))
            if identity is not None:
                self._still(UNLOCK, peer)
                held.hold(identity)
                self.kept(UNLOCK)
                loaded = await self._loaded(UNLOCK)
                if failures:
                    self._count(slot, now, None)
                if not loaded:
                    raise Refused("unlock.unloaded")
                return {"sealed": False}
            now = self.clock()
            self._count(slot, now, (failures + 1, now + delay(failures + 1)))
            raise Refused("unlock.refused")

    async def _put(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        entry = given["name"]
        if peer.grant is not None:
            self._granted(peer.grant, entry, peer.grant.allowed.put)
        elif _device(peer):
            _fleet_s(entry)
        async with self._writing(peer, PUT) as written:
            if peer.role is Role.BRIDGE:
                self._spent(peer, entry, given["value"])
            version = await self._stored(entry, Secret(given["value"]), written)
        return {"version": version}

    async def _stored(self, entry: str, value: Secret, written: list[tuple[str, int | None]]) -> int:
        held = self._made()
        version = held.put(entry, value)
        written.append((entry, version))
        if entry == store.FLEET_KEY and not held.sealed:
            await self._loaded(PUT)
        return version

    def _spent(self, peer: Peer, entry: str, value: str) -> None:
        """A bridge's put of value as entry let through once, the log and the store held: refused as the store refuses
        it, or secret.unapproved where the service has not said a passkey approved entry for its device in time."""
        if not store.rule(entry).allows(value):
            raise Refused("secret.value")
        self._sweep()
        if self.approved.pop((str(peer.device), entry), None) is None:
            raise Refused("secret.unapproved")

    async def _remove(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        entry = given["name"]
        if _device(peer):
            _fleet_s(entry)
        if entry not in REMOVABLE:
            raise Refused("secret.kept")
        async with self._writing(peer, REMOVE) as written:
            self._made().remove(entry)
            written.append((entry, None))
        return {}

    async def _input_put(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        job_id, name = given["job_id"], given["name"]
        if not (api._ID.fullmatch(job_id) and INPUT.fullmatch(name) and KINDS["word"].allows(given["value"])):
            raise Refused("arguments")
        self._sweep()
        self.shelf[job_id, name] = (Secret(given["value"]), self.clock() + INPUT_LIFE)
        return {}

    async def _input_drop(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        """Each input put for the job taken off the shelf unread: the service's, for a job it closed unstarted."""
        job_id = given["job_id"]
        if not api._ID.fullmatch(job_id):
            raise Refused("arguments")
        self.shelf = {key: item for key, item in self.shelf.items() if key[0] != job_id}
        return {}

    async def _approved(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        device, entry = given["device"], given["name"]
        if not api._ID.fullmatch(device):
            raise Refused("arguments")
        store.rule(entry)
        self._sweep()
        self.approved[device, entry] = self.clock() + APPROVED_LIFE
        return {}

    async def _status(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        held = self.store
        return {
            "made": held is not None,
            "sealed": held is None or held.sealed,
            "secrets": {} if held is None else held.names(),
            "slots": [] if held is None else sorted(held.slots),
            "refused": [] if held is None else held.refused(),
            "grants": len(self.grants),
            "exported": None if held is None else await self._handed(held),
            "identity": None if held is None else held.named(),
            "rekey": await self._owed(held),
        }

    async def _owed(self, held: Store | None) -> bool:
        """Whether a hand-back released held's identity (a store.wrap line of the release log naming it, no refusal)
        and no re-key has made another since (§16.12's rule 5); true where the log cannot be read."""
        import asyncio

        named = None if held is None else held.named()
        if named is None:
            return False
        if self._released is None:
            try:
                self._released = await asyncio.to_thread(_released, self.folder / LOG)
            except (OSError, store.Unreadable):
                return True
        return named in self._released or named in self._wrapped

    async def _lock_store(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        async with self._serial():
            if self.store is not None:
                self.store.lock()
            kept = self.kept(LOCK)
            emptied = await self._loaded(LOCK)
        if not kept:
            raise Refused("store.kept")
        if not emptied:
            raise Refused("agent.kept")
        return {"sealed": True}

    async def _open(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        """A grant of given's kind for its target and unit, and, where the kind is handed machines (Allowed.handed),
        the VMs' identities given's hosts names (and listed machines', where it may: Allowed.listed), comma-separated,
        HOSTS_MOST at most, or where it reads hosts (Allowed.hosted), those hosts' names: the grant's ident."""
        job_id, kind, target, unit = given["job_id"], given["kind"], given["target"], given["unit"]
        if not (api._ID.fullmatch(job_id) and patterns.full("vm_name", target) and "," not in target):
            raise Refused("arguments")
        if not instance(unit):
            raise Refused("arguments")
        allowed = self.kinds.get(kind)
        if allowed is None:
            raise Refused("grant.kind")
        hosts = given.get("hosts", "").split(",") if given.get("hosts") else []
        if (
            (hosts and not (allowed.handed or allowed.hosted))
            or len(hosts) > HOSTS_MOST
            or len(set(hosts)) != len(hosts)
        ):
            raise Refused("arguments")
        if allowed.hosted:
            named = all(patterns.full("current_host", each) for each in hosts)
        else:
            named = all(_handed(each, allowed.listed) for each in hosts)
        if not named:
            raise Refused("arguments")
        grant = Grant(token_urlsafe(24), job_id, kind, target, unit, allowed, frozenset(hosts))
        self.grants[grant.ident] = grant
        if hosts:
            self.log(grant, OPEN, hosts=len(hosts))
        else:
            self.log(grant, OPEN)
        return {"grant": grant.ident}

    async def _close(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        grant = self.grants.get(given["grant"])
        if grant is None:
            raise Refused("grant.unknown")
        self._ended(grant)
        return {}

    async def _devices_set(self, given: Mapping[str, Any], peer: Peer) -> dict[str, object]:
        self.devices = dict(given["devices"])
        self._close_unadmitted()
        return {}

    async def _device_revoke(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        device = given["device"]
        if not api._ID.fullmatch(device):
            raise Refused("arguments")
        known = self.devices.get(device)
        self.devices[device] = Device(Kind.EDITOR if known is None else known.kind, True)
        self._close_unadmitted()
        return {}

    async def _redeem(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        grant = self.grants.get(given["grant"])
        if grant is None or grant.peer is not None:
            if grant is not None:
                self.log(grant, REDEEM, refused="grant.unknown")
            raise Refused("grant.unknown")
        if not in_jobs_slice(peer.group, grant.unit):
            self.log(grant, REDEEM, refused="grant.unit")
            raise Refused("grant.unit")
        grant.peer, peer.grant = peer, grant
        self.log(grant, REDEEM)
        return {"job_id": grant.job_id, "kind": grant.kind, "target": grant.target}

    async def _get(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        grant, entry = self._grant(peer), given["name"]
        self._granted(grant, entry, grant.allowed.get)
        value, version = self._made().get(entry)
        self.log(grant, GET, entry, version)
        return {"value": value.reveal(), "version": version}

    async def _setting_get(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        grant, entry = self._grant(peer), given["name"]
        self._granted(grant, entry, grant.allowed.settings)
        value, version = self._made().get(entry)
        self.log(grant, SETTING_GET, entry, version)
        return {"value": json.loads(value.reveal()), "version": version}

    async def _key_public(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        """The fleet key's public line, "<type> <base64>", where the grant's kind makes VMs (Allowed.public), whose
        first boot's keys take it (card L81), or reads them, counting it as the controller's own (live check F8); or the
        probe key's where given its name and the kind writes the read job's line (Allowed.reader, card L84): a line of
        the release log by its name and version, never a value."""
        grant, entry = self._grant(peer), given.get("name", store.FLEET_KEY)
        allowed = {store.FLEET_KEY: grant.allowed.public, store.PROBE_KEY: grant.allowed.reader}
        if not allowed.get(entry, False):
            raise Refused("grant.refused")
        key, version = self._made().get(entry)
        line = store.public(key)
        self.log(grant, KEY_PUBLIC, entry, version)
        return {"key": line, "version": version}

    async def _input_take(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        grant, name = self._grant(peer), given["name"]
        self._sweep()
        held = self.shelf.pop((grant.job_id, name), None)
        if held is None:
            raise Refused("input.none")
        self.log(grant, INPUT_TAKE, name)
        return {"value": held[0].reveal()}

    async def _sign(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        grant, entry, issuer = self._grant(peer), given["name"], given["issuer"]
        if not ISSUER.fullmatch(issuer):
            raise Refused("arguments")
        self._granted(grant, entry, grant.allowed.sign)
        key, version = self._made().get(entry)
        signed = _jwt(key, issuer, int(self.clock()))
        self.log(grant, SIGN, entry, version)
        return {"jwt": signed}

    async def _export(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        """The store's document and the host keys filed; for a grant of Allowed.wrap, read under the store's lock, the
        identity sealed to the computer root kept (computer.keep) and its recipient beside them, released only once its
        line is in the log (§16.12): wrap.unkept where none is kept, wrap.device where that device is not the grant's
        target (the asker) or no computer of the service's table or revoked, store.sealed while sealed."""
        grant = self._grant(peer)
        if not grant.allowed.export:
            raise Refused("grant.refused")
        if not grant.allowed.wrap:
            document = self._made().exported()
            filed = await self._filed()
            self.log(grant, EXPORT)
            return {"store": document, "hosts": filed}
        from claude_vm.control.service.saves import fingerprint

        with self._opened() as log:
            async with self._serial():
                held = self._made()
                try:
                    device, recipient = self._computer()
                    known = self.devices.get(device)
                    if device != grant.target or known is None or known.revoked or known.kind is not Kind.COMPUTER:
                        raise Refused("wrap.device")
                    wrap = held.wrapped(recipient)
                except Refused as refused:
                    self.log(grant, WRAP, refused=refused.code, into=log)
                    raise
                document = held.exported()
                filed = await self._filed()
            named = held.named()
            self.log(grant, WRAP, into=log, device=device, recipient=fingerprint(recipient), identity=named)
            if named is not None:
                self._wrapped.add(named)
        return {"store": document, "hosts": filed, "wrap": wrap, "recipient": recipient}

    def _computer(self) -> tuple[str, str]:
        """The device and recipient root kept (computer.keep); Refused wrap.unkept where none is, or not in its form."""
        from claude_vm.control.service.keyfiles import DEVICE

        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        try:
            handle = os.open(self.folder / COMPUTER, flags)
        except OSError:
            raise Refused("wrap.unkept") from None
        try:
            if not stat.S_ISREG(os.fstat(handle).st_mode):
                raise Refused("wrap.unkept")
            data = os.read(handle, COMPUTER_MOST + 1)
        except OSError:
            raise Refused("wrap.unkept") from None
        finally:
            os.close(handle)
        try:
            said = json.loads(data) if len(data) <= COMPUTER_MOST else None
        except ValueError:
            said = None
        if not isinstance(said, dict) or set(said) != {"format", "device", "recipient"}:
            raise Refused("wrap.unkept")
        device, recipient = said["device"], said["recipient"]
        whole = isinstance(device, str) and isinstance(recipient, str) and type(said["format"]) is int
        if not (whole and said["format"] == COMPUTER_FORMAT and DEVICE.fullmatch(device) and _recipient(recipient)):
            raise Refused("wrap.unkept")
        return device, recipient

    async def _computer_keep(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        """Root's word at the hand-over's saves step and the rebuild's restore step: the computer's device and the
        recipient its saves are sealed to, kept as COMPUTER in the holder's folder, the one recipient the hand-back's
        wrap is sealed to (§16.12)."""
        import asyncio

        from claude_vm.control.service.keyfiles import DEVICE
        from claude_vm.control.service.saves import fingerprint

        device, recipient = given["device"], given["recipient"]
        if not (DEVICE.fullmatch(device) and _recipient(recipient)):
            raise Refused("arguments")
        text = json.dumps({"format": COMPUTER_FORMAT, "device": device, "recipient": recipient}) + "\n"
        with self._opened() as log:
            async with self._serial():
                await asyncio.to_thread(files.write, self.folder / COMPUTER, text)
            self.log(None, COMPUTER_KEEP, into=log, device=device, recipient=fingerprint(recipient), role=peer.role)
        return {"kept": True}

    async def _handed(self, held: Store) -> str | None:
        """The hand-back's digest (store.handed) of held and the host keys filed; None where the known-hosts file
        cannot be read (relay.Unloaded, review 681's L1), which the hold refuses as no digest, the hold standing."""
        from claude_vm.control.keys import relay

        try:
            filed = await self._filed()
        except relay.Unloaded:
            return None
        return store.handed(held.exported(), filed)

    async def _filed(self) -> dict[str, str]:
        """Each VM's public host key filed in the agent's known-hosts file, by identity (relay.filed_keys); {} with no
        agent loaded."""
        import asyncio

        from claude_vm.control.keys import relay

        if self.agent is None:
            return {}
        return await asyncio.to_thread(relay.filed_keys, self.agent.known_hosts)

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
            self.kept(SLOT_ADD)
        return {}

    async def _slot_remove(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        async with self._serial():
            self._made().remove_slot(given["slot"])
            self.kept(SLOT_REMOVE)
        return {}

    async def _agent_load(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        async with self._serial():
            if self._made().sealed:
                raise Refused("store.sealed")
            if not await self._loaded(AGENT_LOAD):
                raise Refused("agent.unloaded")
        return {}

    async def _keys_make(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        """MADE_KEYS made here where the store keeps none, so neither exists anywhere else: which were made, and each
        one's public line."""
        import asyncio

        async with self._writing(peer, KEYS_MAKE) as written:
            held = self._made()
            if held.sealed:
                raise Refused("store.sealed")
            made = await asyncio.to_thread(_keys_made, held, written)
            if store.FLEET_KEY in made and not await self._loaded(KEYS_MAKE):
                raise Refused("agent.unloaded")
            public = _publics(held)
        return {"made": made, "public": public}

    async def _host_file(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        """given's key filed under its host for the fleet key (relay.file), where the grant's kind may file or root
        asks (the hand-over's import, card L19c), a listed machine's only by a proof's grant for its own machine, which
        may unfile it too (card L20f, review 703's L5), the grant's own once written (Grant.filed), and the agent given
        the key again for every host filed, this one now or before: whether it was filed now."""
        import asyncio

        from claude_vm.control.keys import relay
        from claude_vm.ssh import hostkeys, runner

        grant, host, key = None if peer.role is Role.ROOT else self._grant(peer), given["host"], given["key"]
        if grant is not None and not grant.allowed.file:
            raise Refused("grant.refused")
        proof = grant is not None and grant.kind == names.PROVE_MACHINE and host == grant.target
        if grant is not None and runner.LISTED_IDENTITY.fullmatch(host) and not proof:
            raise Refused("arguments")
        if grant is not None and grant.kind == names.PROVE_MACHINE and host != grant.target:
            raise Refused("grant.refused")
        if self.agent is None:
            raise Refused("agent.unloaded")
        with self._opened() as log:
            async with self._serial():
                if self._made().sealed:
                    raise Refused("store.sealed")
                try:
                    filed = await asyncio.to_thread(relay.file, self.agent.known_hosts, host, key)
                except relay.Differs:
                    raise Refused("host.differs") from None
                except relay.Elsewhere:
                    raise Refused("host.elsewhere") from None
                except ValueError:
                    raise Refused("arguments") from None
                if grant is not None and filed:
                    grant.filed.add(host)
                if not await self._loaded(HOST_FILE):
                    raise Refused("agent.unloaded")
            self.log(grant, HOST_FILE, host, into=log, key=hostkeys.parse(key).fingerprint, filed=filed)
        return {"filed": filed}

    async def _host_unfile(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        """given's host, a VM's identity (checks.HOST_KEY_ALIAS_RE), or a listed machine's by a proof's grant for it
        alone (review 663's M3; else host.released), taken out of the hosts filed for the fleet key (relay.unfile),
        where the grant's kind may take one out, a handed grant's of its hosts alone (review 707's M1), or the grant
        filed it itself (Grant.filed: a first use's login that failed, card L59), and the agent given the key again for
        those left: whether it was filed."""
        import asyncio

        from claude_vm.control.keys import relay
        from claude_vm.ssh import runner

        grant, host = self._grant(peer), given["host"]
        if not grant.allowed.unfile and host not in grant.filed:
            raise Refused("grant.refused")
        if grant.allowed.handed and host not in grant.hosts and host not in grant.filed:
            raise Refused("grant.refused")
        proving = grant.kind == names.PROVE_MACHINE
        if proving and host != grant.target:
            raise Refused("grant.refused")
        listed = proving and runner.LISTED_IDENTITY.fullmatch(host)
        if not (listed or checks.HOST_KEY_ALIAS_RE.fullmatch(host)):
            raise Refused("arguments")
        if self.agent is None:
            raise Refused("agent.unloaded")
        with self._opened() as log:
            async with self._serial():
                if self._made().sealed:
                    raise Refused("store.sealed")
                try:
                    unfiled = await asyncio.to_thread(relay.unfile, self.agent.known_hosts, host)
                except ValueError:
                    raise Refused("arguments") from None
                if not await self._loaded(HOST_UNFILE):
                    raise Refused("agent.unloaded")
                grant.filed.discard(host)
            self.log(grant, HOST_UNFILE, host, into=log, unfiled=unfiled)
        return {"unfiled": unfiled}

    async def _host_released(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        """A listed machine's identity alone (runner.LISTED_IDENTITY) taken out of the hosts filed for the fleet key,
        the service's once a client released it (card L44), sealed or not, the agent given the key again for those
        left, filed or not, so a retry loads it where a reload failed: whether it was filed. With no agent, none is."""
        import asyncio

        from claude_vm.control.keys import relay
        from claude_vm.ssh import runner

        host = given["host"]
        if not runner.LISTED_IDENTITY.fullmatch(host):
            raise Refused("arguments")
        if self.agent is None:
            return {"unfiled": False}
        with self._opened() as log:
            async with self._serial():
                unfiled = await asyncio.to_thread(relay.unfile, self.agent.known_hosts, host)
                if not await self._loaded(HOST_RELEASED):
                    raise Refused("agent.unloaded")
            self.log(None, HOST_RELEASED, host, into=log, unfiled=unfiled, role=peer.role)
        return {"unfiled": unfiled}

    async def _host_key(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        """The public key filed under given's host (relay.kept), where the grant's kind may sign through the relay and
        its target is that host, or one of the machines it was handed (Grant.hosts), or for the service, which asks it
        only for a VM the asking editor device holds (control/service/road.py); host.unfiled where none is."""
        import asyncio

        from claude_vm.control.keys import relay
        from claude_vm.ssh import hostkeys, runner

        grant, host = None if peer.role is Role.SERVICE else self._grant(peer), given["host"]
        if grant is None and not runner.is_vm(host):
            raise Refused("arguments")
        if grant is not None and (not grant.allowed.agent or host not in {grant.target, *grant.hosts}):
            raise Refused("grant.refused")
        if self.agent is None:
            raise Refused("agent.unloaded")
        try:
            kept = await asyncio.to_thread(relay.kept, self.agent.known_hosts, host)
        except ValueError:
            raise Refused("arguments") from None
        if kept is None:
            raise Refused("host.unfiled")
        with self._opened() as log:
            self.log(grant, HOST_KEY, host, into=log, key=hostkeys.parse(kept).fingerprint)
        return {"key": kept}

    async def _status_facts(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        """What a status read is told for host, one of the hosts its grant was opened with (Allowed.facts): which of
        status's names (status/held.py) the store holds, those held empty, whether the Tailscale key is an OAuth
        client's secret, the identities the fleet key's known-hosts file files a key under (relay.filed) and each with
        its public host key (relay.known, card L66); never a value or a private key."""
        import asyncio

        from claude_vm.control.keys import relay
        from claude_vm.status import held

        grant, host = self._grant(peer), given["host"]
        if not grant.allowed.facts or host not in grant.hosts:
            raise Refused("grant.refused")
        made, found = self._made(), dict[str, Secret]()
        for name in held.NAMES:
            try:
                found[name] = made.get(name)[0]
            except Refused as refused:
                if refused.code != "secret.unset":
                    raise
        filed = () if self.agent is None else await asyncio.to_thread(relay.filed, self.agent.known_hosts)
        known = () if self.agent is None else await asyncio.to_thread(relay.known, self.agent.known_hosts)
        self.log(grant, STATUS_FACTS, host)
        return {**held.of(found).said(), "filed": list(filed), "known": list(known)}

    async def _status_keyed(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        """The VMs' password as a status read of host, one of the hosts its grant was opened with, compares it: its
        digest keyed with host's own token as configure keys it (guest/desired.py's keyed), "" where either is not held;
        never the password or the token."""
        from claude_vm.guest import desired

        grant, host = self._grant(peer), given["host"]
        if not grant.allowed.facts or host not in grant.hosts:
            raise Refused("grant.refused")
        made, found = self._made(), list[Secret | None]()
        for entry in (PASSWORD, f"{TOKEN}{AT}{host}"):
            try:
                found.append(made.get(entry)[0])
            except Refused as refused:
                if refused.code != "secret.unset":
                    raise
                found.append(None)
        self.log(grant, STATUS_KEYED, host)
        return {"keyed": desired.keyed(*found)}

    async def _rekey(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        """A new identity, every secret sealed again, logged with its name, so the hand-back's wrap opens nothing
        sealed after (§16.12's rule 5): root's, refused while the machine slot exists; a computer's, its passphrase
        relayed by its bridge, once the service said a person approved it (rekey.approved), only where it opens the
        passphrase's slot, the machine slot kept by the credential systemd hands the key holder."""
        import asyncio

        if not KINDS["password"].allows(given["secret"]):
            raise Refused("arguments")
        secret = Secret(given["secret"])
        with self._opened() as log:
            async with self._serial():
                self._still(REKEY, peer)
                held = self._made()
                if held.sealed:
                    raise Refused("store.sealed")
                others = await self._rekeying(held, secret, peer)
                await asyncio.to_thread(held.rekey, secret, others)
                self.kept(REKEY)
            self.log(None, REKEY, into=log, device=peer.device, role=peer.role, identity=held.named())
        return {}

    async def _rekeying(self, held: Store, secret: Secret, peer: Peer) -> dict[str, Secret]:
        """The slots a re-key keeps beside the passphrase's, by their secrets; Refused as _rekey says, a computer's
        refused unlock.wait while the passphrase's slot waits and its wrong passphrase counted as an unlock's."""
        import asyncio

        if peer.role is not Role.BRIDGE:
            if store.MACHINE in held.slots:
                raise Refused("slot.machine")
            return {}
        now = self.clock()
        failures, until = self._attempts(now).get(PASSPHRASE, (0, 0.0))
        if now < until:
            raise Refused("unlock.wait", seconds=str(math.ceil(until - now)))
        self._sweep()
        if self.approved.pop((str(peer.device), REKEY), None) is None:
            raise Refused("rekey.unapproved")
        if await asyncio.to_thread(held.opened, PASSPHRASE, secret) is None:
            now = self.clock()
            self._count(PASSPHRASE, now, (failures + 1, now + delay(failures + 1)))
            raise Refused("unlock.refused")
        if failures:
            self._count(PASSPHRASE, now, None)
        if store.MACHINE not in held.slots:
            return {}
        machine = await asyncio.to_thread(self._machine, held)
        if machine is None:
            raise Refused("slot.machine")
        return {store.MACHINE: machine}

    def _machine(self, held: Store) -> Secret | None:
        """The machine slot's secret from the credential systemd hands the key holder, where it opens that slot."""
        from claude_vm.control.keys import slots

        try:
            found = slots.credential(self.credentials)
        except OSError:
            return None
        machine = None if found is None else Secret(found)
        return machine if machine is not None and held.opened(store.MACHINE, machine) is not None else None

    async def _rekey_approved(self, given: Mapping[str, str], peer: Peer) -> dict[str, object]:
        """The service's word that a person approved device's re-key, which its bridge then asks once, within
        APPROVED_LIFE."""
        device = given["device"]
        if not api._ID.fullmatch(device):
            raise Refused("arguments")
        self._sweep()
        self.approved[device, REKEY] = self.clock() + APPROVED_LIFE
        return {}


def _released(path: Path) -> set[str]:
    """The name of each identity a store.wrap line of the release log at path released, none where it is not made yet;
    store.Unreadable where it is no regular file."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    try:
        handle = os.open(path, flags)
    except FileNotFoundError:
        return set()
    with os.fdopen(handle, "rb") as file:
        if not stat.S_ISREG(os.fstat(handle).st_mode):
            raise store.Unreadable("the release log is not a regular file")
        return _wraps(file)


def _wraps(lines: Iterable[bytes]) -> set[str]:
    # §16.8
    return {named for line in lines if (named := _wrapped(line)) is not None}


def _wrapped(line: bytes) -> str | None:
    """The identity a store.wrap line of the release log released, None where line is no such line or refused."""
    if WRAP.encode() not in line:
        return None
    try:
        said = json.loads(line)
    except ValueError:
        return None
    if not isinstance(said, dict) or said.get("verb") != WRAP or "refused" in said:
        return None
    named = said.get("identity")
    return named if isinstance(named, str) else None


def _arguments(method: str, params: object) -> dict[str, Any]:
    members = api._members(params)
    if members is None or members.keys() - OPTIONAL.get(method, frozenset()) != PARAMS[method]:
        raise Refused("arguments")
    if method == DEVICES_SET:
        return {"devices": _devices(members["devices"])}
    given: dict[str, Any] = {}
    for name, value in members.items():
        if not isinstance(value, str):
            raise Refused("arguments")
        given[name] = value
    return given


def _devices(given: object) -> dict[str, Device]:
    if not isinstance(given, list) or len(given) > DEVICES_MOST:
        raise Refused("arguments")
    found: dict[str, Device] = {}
    for each in given:
        members = api._members(each)
        if members is None or members.keys() != DEVICE_MEMBERS:
            raise Refused("arguments")
        name, kind, revoked = members["device"], members["kind"], members["revoked"]
        if not (isinstance(name, str) and api._ID.fullmatch(name)) or name in found:
            raise Refused("arguments")
        if not isinstance(kind, str) or kind not in frozenset(Kind) or type(revoked) is not bool:
            raise Refused("arguments")
        found[name] = Device(Kind(kind), revoked)
    return found


def _device(peer: Peer) -> bool:
    return peer.grant is None and peer.role in DEVICE_ROLES


def _fleet_s(entry: str) -> None:
    store.rule(entry)
    if entry not in FLEETS:
        raise Refused("secret.device")


def _recipient(text: str) -> bool:
    from claude_vm.control.job.verbs import RECIPIENT

    return bool(RECIPIENT.fullmatch(text)) and store.sealable(text)


def _named(method: str, params: object) -> str | None:
    from claude_vm.ssh import runner

    members = api._members(params)
    hosted = method in (HOST_FILE, HOST_UNFILE, HOST_KEY)
    name = (
        None if members is None else members.get("host" if hosted or method in (STATUS_FACTS, STATUS_KEYED) else "name")
    )
    if method in (STATUS_FACTS, STATUS_KEYED):
        return name if isinstance(name, str) and patterns.full("current_host", name) else None
    if hosted:
        return name if isinstance(name, str) and runner.is_identity(name) else None
    if not isinstance(name, str):
        return None
    if method == INPUT_TAKE:
        return name if INPUT.fullmatch(name) else None
    try:
        store.rule(name)
    except Refused:
        row, at, _ = name.partition(AT)
        return row + AT if at and row in HOSTED else None
    return name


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


def _keys_made(held: store.Store, written: list[tuple[str, int | None]]) -> list[str]:
    """Each of MADE_KEYS held keeps none of, made and put, each added to written with its version as it is put: their
    names."""
    made = [entry for entry in MADE_KEYS if entry not in held.kept]
    for entry in made:
        written.append((entry, held.put(entry, Secret(_ed25519()))))
    return made


def _publics(held: store.Store) -> dict[str, str]:
    """Each of MADE_KEYS' public line."""
    return {entry: store.public(held.get(entry)[0]) for entry in MADE_KEYS}


def _ed25519() -> str:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519

    made = ed25519.Ed25519PrivateKey.generate()
    kept = made.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption()
    )
    return kept.decode("ascii")
