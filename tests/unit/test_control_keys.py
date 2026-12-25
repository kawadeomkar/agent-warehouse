"""The key holder, lib/claude_vm/control/keys/service.py and its store, keys/store.py
(docs/architecture/engine/11-control.md §16.11).

One process holds the sealed store behind its socket and tells its callers apart by the peer's account. The service and
the bridge may unlock, put a secret and put an input, and never get a value back; a secret they put, or the service
takes out, is one of the vault's closed list for the whole fleet, never the key holder's own nor a host's, which its own
roads alone write (card L21i); a bridge's connection first attaches a
device the service gave the key holder, known and not revoked, whose kind narrows those three, and a revoke closes it.
The service alone may ask the state, lock, give the devices, revoke one, and open a grant for one job, of a kind and a
target, held to the job's unit, or end one. A job, under the job's own account and from that unit (its control group,
found by its pid in the cgroup.procs of a unit under the jobs slice as the connection is accepted, never by /proc, which
the key holder's ProtectProc= hides), redeems its grant once on a connection of its own, and on it gets only the names
its kind and target allow and takes an input once; the grant ends with that connection, and what was left on the shelf
for its job is dropped. Root adds and removes slots and re-keys. A put seals the value to the store's recipient, kept in
clear, so it works while sealed; an unlock that finds the recipient changed says so, never counting it. Every release,
every refusal on a grant and every write of no grant's (a device's, root's) is a line of the release log, naming the
grant by a digest or the device by its name and never holding a value; a write that cannot be logged lands nothing.
Wrong unlocks are counted per slot in a file, each doubling the wait from one second to a ceiling, one tried at a time,
so a restart keeps the wait; one age refuses for its work factor, at once and before it tries the passphrase, is tried
again, then said as busy and never counted. The peers are given in this process (Peer), and through a real socket the
test is its own peer, its control group given by a stand-in.
"""

from __future__ import annotations

import ast
import asyncio
import base64
import contextlib
import dataclasses
import functools
import gc
import hashlib
import json
import os
import socket
import tempfile
import time
import types
from collections.abc import AsyncIterator, Callable, Mapping
from pathlib import Path
from types import MappingProxyType

import pytest

from claude_vm.control import names
from claude_vm.control.keys import service, store
from claude_vm.control.keys.service import Allowed, Device, Holder, Peer
from claude_vm.control.names import Role
from claude_vm.control.service import api
from claude_vm.control.service.admission import Kind
from claude_vm.fleet import sealed, vaultkey
from claude_vm.fleet.registry import ValueRule
from claude_vm.secret import Secret

ME = os.getuid()
PASSPHRASE = "made up passphrase l9"
OTHER_PASSPHRASE = "another made up passphrase l9"
HOST_UUID = "01234567-89ab-cdef-0123-456789abcdef"
AUDIT = "fedcba98-7654-3210-fedc-ba9876543210"
OTHER_AUDIT = "aaaaaaaa-7654-3210-fedc-ba9876543210"
PROBE = f"-----BEGIN {store.ARMOR}\nbDljYW5uZWRwcm9iZWtleQ==\n-----END {store.ARMOR}\n"
CODE = "l9-canned-pasted-code-0001"
CANNED = (
    HOST_UUID,
    AUDIT,
    OTHER_AUDIT,
    "bDljYW5uZWRwcm9iZWtleQ",
    CODE,
    PASSPHRASE,
    OTHER_PASSPHRASE,
    "AGE-SECRET-KEY-",
)


def _unit(job_id: str) -> str:
    return names.JOB_UNIT.replace("@", f"@{job_id}")


def _group(job_id: str) -> str:
    return f"/aw.slice/{names.JOBS_SLICE}/{_unit(job_id)}"


UNIT_A = _unit("job-1")
SOCKET_UNIT = names.JOB_UNIT.replace("@", "@0-4242-990")
GROUP_A = _group("job-1")
SERVICE = Peer(101, Role.SERVICE)
BRIDGE = Peer(102, Role.BRIDGE, device="laptop")
ROOT = Peer(0, Role.ROOT)
DEVICES = {
    "laptop": Device(Kind.COMPUTER, False),
    "phone": Device(Kind.AGENT, False),
    "pad": Device(Kind.EDITOR, False),
    "gone": Device(Kind.COMPUTER, True),
}
TABLE = {
    "service": [
        "agent.load",
        "device.revoke",
        "devices.set",
        "grant.close",
        "grant.open",
        "host.key",
        "host.released",
        "input.put",
        "lock",
        "rekey.approved",
        "secret.approved",
        "secret.put",
        "secret.remove",
        "status",
        "unlock",
    ],
    "bridge": ["input.put", "rekey", "secret.put", "unlock"],
    "job": ["grant.redeem"],
    "root": [
        "computer.keep",
        "host.file",
        "keys.make",
        "rekey",
        "secret.put",
        "slot.add",
        "slot.remove",
        "status",
        "unlock",
    ],
    "on a grant": [
        "host.file",
        "host.key",
        "host.unfile",
        "input.take",
        "key.public",
        "secret.get",
        "secret.put",
        "setting.get",
        "sign.jwt",
        "status.facts",
        "status.keyed",
        "store.export",
    ],
}
DEVICE_TABLE = {"computer": ["input.put", "rekey", "secret.put", "unlock"], "agent": ["input.put"], "editor": []}
GRANTS = {
    "status.read": {
        "get": ["audit_token", "hop_key", "probe_key"],
        "put": [],
        "sign": [],
        "export": False,
        "every_host": False,
        "agent": False,
        "file": False,
        "unfile": False,
        "handed": False,
        "hosted": True,
        "facts": True,
        "settings": [],
        "wrap": False,
        "listed": False,
        "public": False,
        "reader": False,
    },
    "apikey.check": {
        "get": [],
        "put": [],
        "sign": [],
        "export": False,
        "every_host": False,
        "agent": False,
        "file": False,
        "unfile": False,
        "handed": False,
        "hosted": False,
        "facts": False,
        "settings": [],
        "wrap": False,
        "listed": False,
        "public": False,
        "reader": False,
    },
    "signin.start": {
        "get": ["hop_key"],
        "put": [],
        "sign": [],
        "export": False,
        "every_host": False,
        "agent": True,
        "file": False,
        "unfile": False,
        "handed": False,
        "hosted": False,
        "facts": False,
        "settings": [],
        "wrap": False,
        "listed": False,
        "public": False,
        "reader": False,
    },
    "signin.complete": {
        "get": ["hop_key"],
        "put": [],
        "sign": [],
        "export": False,
        "every_host": False,
        "agent": True,
        "file": False,
        "unfile": False,
        "handed": False,
        "hosted": False,
        "facts": False,
        "settings": [],
        "wrap": False,
        "listed": False,
        "public": False,
        "reader": False,
    },
    "machine.take": {
        "get": ["hop_key"],
        "put": [],
        "sign": [],
        "export": False,
        "every_host": False,
        "agent": True,
        "file": False,
        "unfile": False,
        "handed": False,
        "hosted": False,
        "facts": False,
        "settings": [],
        "wrap": False,
        "listed": False,
        "public": False,
        "reader": False,
    },
    "signin.cancel": {
        "get": ["hop_key"],
        "put": [],
        "sign": [],
        "export": False,
        "every_host": False,
        "agent": True,
        "file": False,
        "unfile": False,
        "handed": False,
        "hosted": False,
        "facts": False,
        "settings": [],
        "wrap": False,
        "listed": False,
        "public": False,
        "reader": False,
    },
    "machine.scan": {
        "get": [],
        "put": [],
        "sign": [],
        "export": False,
        "every_host": False,
        "agent": False,
        "file": False,
        "unfile": False,
        "handed": False,
        "hosted": False,
        "facts": False,
        "settings": [],
        "wrap": False,
        "listed": False,
        "public": False,
        "reader": False,
    },
    "machine.prove": {
        "get": [],
        "put": [],
        "sign": [],
        "export": False,
        "every_host": False,
        "agent": True,
        "file": True,
        "unfile": True,
        "handed": False,
        "hosted": False,
        "facts": False,
        "settings": [],
        "wrap": False,
        "listed": False,
        "public": False,
        "reader": True,
    },
    "retire.keyed": {
        "get": ["hop_key", "token"],
        "put": [],
        "sign": [],
        "export": False,
        "every_host": False,
        "agent": True,
        "file": False,
        "unfile": False,
        "handed": False,
        "hosted": True,
        "facts": False,
        "settings": [],
        "wrap": False,
        "listed": False,
        "public": False,
        "reader": False,
    },
    "tailscale.start": {
        "get": ["hop_key", "token"],
        "put": [],
        "sign": [],
        "export": False,
        "every_host": False,
        "agent": True,
        "file": False,
        "unfile": False,
        "handed": False,
        "hosted": True,
        "facts": False,
        "settings": [],
        "wrap": False,
        "listed": False,
        "public": False,
        "reader": False,
    },
    "tailscale.check": {
        "get": ["hop_key", "token"],
        "put": [],
        "sign": [],
        "export": False,
        "every_host": False,
        "agent": True,
        "file": False,
        "unfile": False,
        "handed": False,
        "hosted": True,
        "facts": False,
        "settings": [],
        "wrap": False,
        "listed": False,
        "public": False,
        "reader": False,
    },
    "credentials.renew": {
        "get": ["github_access", "github_delivered", "github_login", "github_refused", "hop_key"],
        "put": ["github_access", "github_delivered", "github_expires", "github_login", "github_refused"],
        "sign": [],
        "export": False,
        "every_host": False,
        "agent": True,
        "file": False,
        "unfile": False,
        "handed": True,
        "hosted": False,
        "facts": False,
        "settings": [],
        "wrap": False,
        "listed": False,
        "public": False,
        "reader": False,
    },
    "image.build": {
        "get": ["token"],
        "put": [],
        "sign": [],
        "export": False,
        "every_host": False,
        "agent": True,
        "file": True,
        "unfile": True,
        "handed": False,
        "hosted": False,
        "facts": False,
        "settings": [],
        "wrap": False,
        "listed": False,
        "public": True,
        "reader": False,
    },
    "image.collect": {
        "get": ["token"],
        "put": [],
        "sign": [],
        "export": False,
        "every_host": True,
        "agent": False,
        "file": False,
        "unfile": False,
        "handed": False,
        "hosted": False,
        "facts": False,
        "settings": [],
        "wrap": False,
        "listed": False,
        "public": False,
        "reader": False,
    },
    "pool.read": {
        "get": ["token"],
        "put": [],
        "sign": [],
        "export": False,
        "every_host": True,
        "agent": False,
        "file": False,
        "unfile": False,
        "handed": False,
        "hosted": False,
        "facts": False,
        "settings": [],
        "wrap": False,
        "listed": False,
        "public": False,
        "reader": False,
    },
    "backup.export": {
        "get": [],
        "put": [],
        "sign": [],
        "export": True,
        "every_host": False,
        "agent": False,
        "file": False,
        "unfile": False,
        "handed": False,
        "hosted": False,
        "facts": False,
        "settings": [],
        "wrap": False,
        "listed": False,
        "public": False,
        "reader": False,
    },
    "retire.handed": {
        "get": [],
        "put": [],
        "sign": [],
        "export": True,
        "every_host": False,
        "agent": False,
        "file": False,
        "unfile": False,
        "handed": False,
        "hosted": False,
        "facts": False,
        "settings": [],
        "wrap": True,
        "listed": False,
        "public": False,
        "reader": False,
    },
    "credentials.mint": {
        "get": ["github_app_id", "hop_key"],
        "put": [],
        "sign": ["github_app_key"],
        "export": False,
        "every_host": False,
        "agent": True,
        "file": False,
        "unfile": False,
        "handed": False,
        "hosted": False,
        "facts": False,
        "settings": [],
        "wrap": False,
        "listed": False,
        "public": False,
        "reader": False,
    },
    "credentials.app": {
        "get": ["github_app_id"],
        "put": ["github_app_started"],
        "sign": [],
        "export": False,
        "every_host": False,
        "agent": False,
        "file": False,
        "unfile": False,
        "handed": False,
        "hosted": False,
        "facts": False,
        "settings": [],
        "wrap": False,
        "listed": False,
        "public": False,
        "reader": False,
    },
    "credentials.app.complete": {
        "get": ["github_app_id", "github_app_started"],
        "put": ["github_app_id", "github_app_key", "github_app_started"],
        "sign": [],
        "export": False,
        "every_host": False,
        "agent": False,
        "file": False,
        "unfile": False,
        "handed": False,
        "hosted": False,
        "facts": False,
        "settings": [],
        "wrap": False,
        "listed": False,
        "public": False,
        "reader": False,
    },
    "deploy": {
        "get": [
            "anthropic_api_key",
            "github_token",
            "hop_key",
            "tailscale_auth_key",
            "token",
            "vm_password",
        ],
        "put": [],
        "sign": [],
        "export": False,
        "every_host": False,
        "agent": True,
        "file": True,
        "unfile": False,
        "handed": True,
        "hosted": False,
        "facts": False,
        "settings": ["claude_code_settings"],
        "wrap": False,
        "listed": True,
        "public": True,
        "reader": True,
    },
    "destroy": {
        "get": [
            "github_token",
            "hop_key",
            "tailscale_api_token",
            "tailscale_oauth_client_id",
            "tailscale_oauth_client_secret",
            "token",
            "vm_password",
        ],
        "put": [],
        "sign": [],
        "export": False,
        "every_host": False,
        "agent": True,
        "file": False,
        "unfile": True,
        "handed": True,
        "hosted": False,
        "facts": False,
        "settings": [],
        "wrap": False,
        "listed": False,
        "public": False,
        "reader": False,
    },
}
LOG_MEMBERS = {"time", "grant", "job_id", "kind", "name", "version", "verb"}


class Clock:
    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each slot wrapped by a stand-in for age's passphrase (its scrypt takes seconds): the identity sealed to a key of
    the fixture's own, never in clear, and a digest of the secret, so the count of wrong unlocks is tested at no
    scrypt's cost; a real wrap opened is the work-factor test's (test_an_unlock_age_refuses_...)."""
    sealer = sealed.age().x25519.Identity.generate()

    def wrapped(identity: object, secret: Secret) -> str:
        boxed = base64.b64encode(sealed.age().encrypt(str(identity).encode(), [sealer.to_public()])).decode()
        return json.dumps([boxed, hashlib.sha256(secret.reveal().encode()).hexdigest()])

    def unwrapped(wrapped: str, secret: Secret) -> object:
        boxed, digest = json.loads(wrapped)
        if digest != hashlib.sha256(secret.reveal().encode()).hexdigest():
            return None
        identity = sealed.age().decrypt(base64.b64decode(boxed), [sealer]).decode()
        return sealed.age().x25519.Identity.from_str(identity)

    monkeypatch.setattr(store, "_wrapped", wrapped)
    monkeypatch.setattr(store, "_unwrapped", unwrapped)


def _job(group: str | None = GROUP_A) -> Peer:
    return Peer(103, Role.JOB, group)


def _attach(device: str, channel: str = "input") -> bytes:
    params = {"device": device, "key": "SHA256:made-up", "from": "192.0.2.7", "channel": channel}
    return json.dumps({"jsonrpc": "2.0", "method": "bridge.attach", "params": params}).encode() + b"\n"


async def _call(holder: Holder, peer: Peer, method: str, **params: object) -> dict[str, object]:
    return await holder.dispatch(api.Request(method, params), peer)


def _code(reply: Mapping[str, object]) -> object:
    error = reply.get("error")
    assert isinstance(error, dict), reply
    return error["data"]["code"]


async def _ok(holder: Holder, peer: Peer, method: str, **params: object) -> dict[str, object]:
    reply = await _call(holder, peer, method, **params)
    assert "result" in reply, reply
    result = reply["result"]
    assert isinstance(result, dict)
    return result


def _holder(folder: Path, **given: object) -> Holder:
    """A holder over the store in folder, given DEVICES as the service gives them."""
    holder = Holder({}, folder, **given)
    holder.devices = dict(DEVICES)
    return holder


def _unsealed(folder: Path, **given: object) -> Holder:
    """A holder whose store is made in folder with no slot: unsealed, at no passphrase's cost."""
    holder = _holder(folder, **given)
    holder.store = store.Store.create(folder, {})
    return holder


async def _opened(holder: Holder, job_id: str = "job-1", kind: str = names.READ_STATUS) -> str:
    """A grant of kind for lab, a read's opened with lab among its hosts (Allowed.hosted)."""
    hosts = {"hosts": "lab"} if kind == names.READ_STATUS else {}
    opened = await _ok(
        holder, SERVICE, "grant.open", job_id=job_id, kind=kind, target="lab", unit=_unit(job_id), **hosts
    )
    grant = opened["grant"]
    assert isinstance(grant, str)
    return grant


async def _redeemed(holder: Holder, job_id: str = "job-1", kind: str = names.READ_STATUS) -> Peer:
    grant = await _opened(holder, job_id, kind)
    peer = _job(_group(job_id))
    await _ok(holder, peer, "grant.redeem", grant=grant)
    return peer


def _kept(holder: Holder, entries: Mapping[str, str]) -> None:
    """Each of entries put straight into holder's store, as root's or a grant's put would, with no peer."""
    assert holder.store is not None
    for name, value in entries.items():
        holder.store.put(name, Secret(value))


def _log(folder: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in (folder / service.LOG).read_text().splitlines()]


def _flat(allowed: Allowed) -> dict[str, object]:
    given = dataclasses.asdict(allowed)
    return {key: sorted(value) if isinstance(value, frozenset) else value for key, value in given.items()}


def test_the_table_of_verbs_by_peer_is_this_literal() -> None:
    flat = {str(role): sorted(methods) for role, methods in service.METHODS.items()}
    flat["on a grant"] = sorted(service.GRANTED)
    assert flat == TABLE
    assert {str(kind): sorted(methods) for kind, methods in service.DEVICE_METHODS.items()} == DEVICE_TABLE
    assert set(service.DEVICE_METHODS) == set(Kind)
    assert {kind: _flat(allowed) for kind, allowed in service.GRANTS.items()} == GRANTS
    assert set(service.METHODS) == set(service.KEY_ROLES)
    assert set(service.PARAMS) == set().union(*service.METHODS.values(), service.GRANTED)


TOKEN = "ghp_" + "Zq9" * 12


@pytest.mark.anyio
async def test_a_computer_s_put_is_taken_once_and_only_after_the_service_says_a_passkey_approved_its_entry(
    tmp_path: Path,
) -> None:
    """Card L21j: a bridge's secret.put is taken only where the service said (secret.approved, the service's alone) that
    a passkey approved that entry for the bridge's device, once, within APPROVED_LIFE, each refusal a refused write's
    line; a value its entry refuses, or a log that cannot be written, spends nothing; no value is said or left bare."""
    now = [1_000_000.0]
    folder = tmp_path / "keys"
    holder = _unsealed(folder, clock=lambda: now[0])
    holder.devices["desk"] = Device(Kind.COMPUTER, False)
    desk = Peer(103, Role.BRIDGE, device="desk")
    put = {"name": "github_token", "value": TOKEN}
    approve = {"device": "laptop", "name": "github_token"}
    said = [await _call(holder, BRIDGE, "secret.put", **put), await _call(holder, BRIDGE, "secret.approved", **approve)]
    assert await _ok(holder, SERVICE, "secret.approved", **approve) == {}
    said += [
        await _call(holder, BRIDGE, "secret.put", name="tailscale_auth_key", value="tskey-auth-" + "k" * 20),
        await _call(holder, desk, "secret.put", **put),
        await _call(holder, BRIDGE, "secret.put", name="github_token", value="a\tb"),
    ]
    assert await _ok(holder, BRIDGE, "secret.put", **put) == {"version": 1}
    said.append(await _call(holder, BRIDGE, "secret.put", **put))
    await _ok(holder, SERVICE, "secret.approved", **approve)
    now[0] += service.APPROVED_LIFE
    said.append(await _call(holder, BRIDGE, "secret.put", **put))
    said += [
        await _call(holder, SERVICE, "secret.approved", device="not a device", name="github_token"),
        await _call(holder, SERVICE, "secret.approved", device="laptop", name="no_such"),
    ]
    await _ok(holder, SERVICE, "secret.approved", **approve)
    (folder / service.LOG).chmod(0o644)
    said.append(await _call(holder, BRIDGE, "secret.put", **put))
    (folder / service.LOG).chmod(0o600)
    assert await _ok(holder, BRIDGE, "secret.put", **put) == {"version": 2}
    unapproved = "secret.unapproved"
    assert [_code(reply) for reply in said] == [
        *(unapproved, "method.not_admitted", unapproved, unapproved, "secret.value", unapproved, unapproved),
        *("arguments", "secret.unknown", "internal"),
    ]
    refused = [(line["role"], line["device"]) for line in _log(folder) if line.get("refused") == unapproved]
    assert refused == [("bridge", "laptop")] * 2 + [("bridge", "desk")] + [("bridge", "laptop")] * 2
    assert holder.store is not None and holder.store.kept["github_token"].version == 2
    assert holder.approved == {} and TOKEN not in json.dumps(said)
    assert not any(TOKEN.encode() in path.read_bytes() for path in folder.rglob("*") if path.is_file())


@pytest.mark.anyio
async def test_a_secret_put_while_sealed_is_got_after_the_unlock(tmp_path: Path, quick: None) -> None:
    """Card L76: the slot wrapped by quick's stand-in, as age times its scrypt work factor at each decrypt and refuses,
    under load, the passphrase a quiet moment wrapped (unlock.busy since L70)."""
    folder = tmp_path / "keys"
    assert await _ok(Holder({}, folder), ROOT, "slot.add", slot="passphrase", secret=PASSPHRASE) == {}
    holder = _holder(folder)
    sealed = {"made": True, "sealed": True, "secrets": {}, "slots": ["passphrase"], "refused": [], "grants": 0}
    assert holder.store is not None
    sealed["exported"] = store.handed(holder.store.exported(), {})
    sealed |= {"identity": holder.store.named(), "rekey": False}
    assert await _ok(holder, SERVICE, "status") == sealed
    assert await _ok(holder, SERVICE, "secret.approved", device="laptop", name="github_token") == {}
    assert await _ok(holder, BRIDGE, "secret.put", name="github_token", value=CODE) == {"version": 1}
    assert await _ok(holder, SERVICE, "secret.put", name="vm_password", value=CODE) == {"version": 1}
    _kept(holder, {"audit_token@lab": AUDIT, "probe_key": PROBE})
    job = await _redeemed(holder)
    assert _code(await _call(holder, job, "secret.get", name="audit_token@lab")) == "store.sealed"
    assert await _ok(holder, SERVICE, "unlock", slot="passphrase", secret=PASSPHRASE) == {"sealed": False}
    assert await _ok(holder, job, "secret.get", name="audit_token@lab") == {"value": AUDIT, "version": 1}
    assert await _ok(holder, job, "secret.get", name="probe_key") == {"value": PROBE, "version": 1}
    assert {"github_token": 1, "vm_password": 1}.items() <= (await _ok(holder, SERVICE, "status"))["secrets"].items()
    written = (folder / store.FILE).read_text()
    assert not [canned for canned in CANNED if canned in written]


@pytest.mark.anyio
async def test_a_deploy_s_grant_reads_the_fleet_s_claude_code_settings_by_a_verb_of_its_own_and_no_other_kind(
    tmp_path: Path,
) -> None:
    """Card L59c: claude_code_settings may hold a secret, so the layer never carries it; the key holder keeps it, JSON's
    text of an object, and setting.get gives it a deploy's grant alone, as the mapping, logged by its name and version
    and never its value; it is no secret.get, and an unset one is secret.unset."""
    folder = tmp_path / "keys"
    holder = _unsealed(folder)
    kept = '{"env":{"ANTHROPIC_BASE_URL":"https://l59c.invalid"},"theme":"dark"}'
    refused = [
        _code(await _call(holder, ROOT, "secret.put", name=store.MANAGED, value=value)) for value in ("[1]", "{1}")
    ]
    deploy, read = await _redeemed(holder, "job-1", names.DEPLOY), await _redeemed(holder, "job-2", names.READ_STATUS)
    unset = _code(await _call(holder, deploy, "setting.get", name=store.MANAGED))
    assert await _ok(holder, ROOT, "secret.put", name=store.MANAGED, value=kept) == {"version": 1}
    got = await _ok(holder, deploy, "setting.get", name=store.MANAGED)
    assert got == {"value": json.loads(kept), "version": 1}
    codes = [
        _code(await _call(holder, read, "setting.get", name=store.MANAGED)),
        _code(await _call(holder, deploy, "secret.get", name=store.MANAGED)),
        _code(await _call(holder, deploy, "setting.get", name="vm_password")),
    ]
    assert (refused, unset, codes) == (["secret.value"] * 2, "secret.unset", ["grant.refused"] * 3)
    lines = [line for line in _log(folder) if line.get("verb") == "setting.get"]
    assert [(line["name"], line["version"], line.get("refused")) for line in lines] == [
        (store.MANAGED, None, "secret.unset"),
        (store.MANAGED, 1, None),
        (store.MANAGED, None, "grant.refused"),
        ("vm_password", None, "grant.refused"),
    ]
    assert "l59c.invalid" not in (folder / service.LOG).read_text()


@pytest.mark.anyio
async def test_the_fleet_key_s_public_line_is_given_to_a_vm_making_kind_s_grant_alone_and_logged_never_its_secret(
    tmp_path: Path,
) -> None:
    """Card L81: key.public gives a grant of a kind that makes VMs (Allowed.public: a deploy's, an image build's) the
    fleet key's public line, which their VMs' first boot's keys take, a line of the release log by the key's name and
    version; every other kind's grant is refused grant.refused, the service (no grant) method.not_admitted, and an
    unset key secret.unset; the fleet key's secret is never said nor logged."""
    folder = tmp_path / "keys"
    holder = _unsealed(folder)
    deploy = await _redeemed(holder, "job-0", names.DEPLOY)
    unset = _code(await _call(holder, deploy, "key.public"))
    kept = service._ed25519()
    _kept(holder, {store.FLEET_KEY: kept})
    line = store.public(Secret(kept))
    given, refused = {}, {}
    for n, kind in enumerate(sorted(service.GRANTS), start=1):
        peer = await _redeemed(holder, f"job-{n}", kind)
        reply = await _call(holder, peer, "key.public")
        if "result" in reply:
            given[kind] = reply["result"]
        else:
            refused[kind] = _code(reply)
    assert unset == "secret.unset" and set(given) == {names.DEPLOY, names.BUILD_IMAGES}
    assert all(each == {"key": line, "version": 1} for each in given.values())
    assert set(refused.values()) == {"grant.refused"} and set(refused) | set(given) == set(service.GRANTS)
    assert _code(await _call(holder, SERVICE, "key.public")) == "method.not_admitted"
    lines = [line for line in _log(folder) if line.get("verb") == "key.public"]
    assert [(each["kind"], each["name"], each["version"], each.get("refused")) for each in lines] == [
        (names.DEPLOY, None, None, "secret.unset"),
        *(
            (kind, store.FLEET_KEY, 1, None) if kind in given else (kind, None, None, "grant.refused")
            for kind in sorted(service.GRANTS)
        ),
    ]
    assert kept not in (folder / service.LOG).read_text() and kept.splitlines()[1] not in json.dumps(given)


@pytest.mark.anyio
async def test_the_probe_key_s_public_line_is_given_by_its_name_to_a_kind_that_writes_the_read_job_s_line_alone(
    tmp_path: Path,
) -> None:
    """Card L84: key.public with the probe key's name gives its public line to a grant whose kind writes the read job's
    line (Allowed.reader: a proof's, a deploy's), logged by name and version; every other kind, and any other name, is
    refused grant.refused; the probe key's secret is never said nor logged."""
    folder = tmp_path / "keys"
    holder = _unsealed(folder)
    probe, fleet = service._ed25519(), service._ed25519()
    _kept(holder, {store.PROBE_KEY: probe, store.FLEET_KEY: fleet})
    given, refused = {}, set()
    for n, kind in enumerate(sorted(service.GRANTS), start=1):
        peer = await _redeemed(holder, f"job-{n}", kind)
        reply = await _call(holder, peer, "key.public", name=store.PROBE_KEY)
        given.update({kind: reply["result"]} if "result" in reply else {})
        refused |= set() if "result" in reply else {_code(reply)}
        if kind == names.PROVE_MACHINE:
            assert _code(await _call(holder, peer, "key.public")) == "grant.refused"
            assert _code(await _call(holder, peer, "key.public", name=store.HOP_KEY)) == "grant.refused"
    assert set(given) == {names.DEPLOY, names.PROVE_MACHINE} and refused == {"grant.refused"}, given
    assert all(each == {"key": store.public(Secret(probe)), "version": 1} for each in given.values())
    logged = [each for each in _log(folder) if each.get("verb") == "key.public" and not each.get("refused")]
    assert {(each["kind"], each["name"]) for each in logged} == {(kind, store.PROBE_KEY) for kind in given}, logged
    assert probe not in (folder / service.LOG).read_text() and probe.splitlines()[1] not in json.dumps(given)


@pytest.mark.anyio
async def test_the_service_takes_the_api_key_out_sealed_or_not_and_no_other_secret_nor_any_peer_but_it(
    tmp_path: Path,
) -> None:
    """Card L40 (review 568's M2): a choice that leaves the key behind takes it out, its value never said."""
    folder = tmp_path / "keys"
    assert await _ok(Holder({}, folder), ROOT, "slot.add", slot="passphrase", secret=PASSPHRASE) == {}
    holder = _holder(folder)
    await _ok(holder, SERVICE, "secret.put", name="anthropic_api_key", value=CODE)
    await _ok(holder, SERVICE, "secret.put", name="vm_password", value=CODE)
    named = (await _ok(holder, SERVICE, "status"))["secrets"]
    assert await _ok(holder, SERVICE, "secret.remove", name="anthropic_api_key") == {}
    left = (await _ok(holder, SERVICE, "status"))["secrets"]
    asked = [(SERVICE, "anthropic_api_key"), (SERVICE, "vm_password"), (SERVICE, "probe_key"), (BRIDGE, "vm_password")]
    codes = [_code(await _call(holder, peer, "secret.remove", name=name)) for peer, name in asked]
    kept = (await _ok(holder, SERVICE, "status"))["secrets"]
    assert (named, left, kept) == ({"anthropic_api_key": 1, "vm_password": 1}, {"vm_password": 1}, {"vm_password": 1})
    assert codes == ["secret.unset", "secret.kept", "secret.device", "method.not_admitted"]
    assert CODE not in (folder / store.FILE).read_text()


OWN = {
    "fleet_ssh_key": PROBE,
    "probe_key": PROBE,
    "hop_key": PROBE,
    "audit_token@lab": AUDIT,
    "github_login": "github.com:\n    oauth_token: l9-canned-login\n",
    "github_access": CODE,
    "github_expires": "2026-12-17T10:00:00Z",
    "github_refused": "0" * 64,
    "github_delivered": "0" * 64,
    "github_app_id": "12345",
    "github_app_key": f"-----BEGIN RSA PRIVATE {'KEY-----'}\nbDljYW5uZWQ=\n-----END RSA PRIVATE {'KEY-----'}\n",
    "github_app_started": f"{'0' * 64} 1766000000 1",
    "claude_code_settings": '{"env":{"KEEP":"1"},"theme":"dark"}',
    "token@lab": HOST_UUID,
}
FLEETS = {
    "vm_password": CODE,
    "anthropic_api_key": CODE,
    "github_token": CODE,
    "tailscale_auth_key": f"tskey-auth-{CODE}",
    "tailscale_api_token": CODE,
    "tailscale_oauth_client_id": CODE,
    "tailscale_oauth_client_secret": CODE,
}


@pytest.mark.anyio
async def test_a_device_puts_and_takes_out_the_fleet_s_secrets_of_the_closed_list_alone_each_logged_never_its_value(
    tmp_path: Path,
) -> None:
    """Card L21i (review 572's M1): the key holder's own entries and a host's token are written by its own roads alone,
    so an enrolled device never replaces the fleet key; each put or removal a device sends is a line of the release log
    with its device, the name, the version and the outcome."""
    assert {name.partition("@")[0] for name in OWN} == {*store.ADDED, "token"}
    assert all(store.rule(name).allows(value) for name, value in {**OWN, **FLEETS}.items())
    assert service.FLEETS == set(FLEETS) and service.REMOVABLE <= service.FLEETS
    folder = tmp_path / "keys"
    holder = _unsealed(folder)
    agent = Peer(102, Role.BRIDGE, device="phone")
    codes = {
        (str(peer.role), method, name): _code(await _call(holder, peer, method, **params))
        for name, value in OWN.items()
        for peer in (SERVICE, BRIDGE)
        for method, params in (("secret.put", {"name": name, "value": value}), ("secret.remove", {"name": name}))
    }
    assert set(codes.values()) == {"secret.device", "method.not_admitted"}
    assert [key for key, code in codes.items() if code == "method.not_admitted"] == [
        ("bridge", "secret.remove", name) for name in OWN
    ]
    assert holder.store is not None and holder.store.names() == {}
    for peer in (BRIDGE, SERVICE):
        for name, value in FLEETS.items():
            if peer is BRIDGE:
                await _ok(holder, SERVICE, "secret.approved", device="laptop", name=name)
            assert "version" in await _ok(holder, peer, "secret.put", name=name, value=value), (peer, name)
    assert holder.store.names() == dict.fromkeys(FLEETS, 2)
    assert await _ok(holder, SERVICE, "secret.remove", name="anthropic_api_key") == {}
    assert _code(await _call(holder, agent, "secret.put", name="github_token", value=CODE)) == "method.not_admitted"
    lines = [line for line in _log(folder) if line["grant"] is None]
    assert all(line.keys() == LOG_MEMBERS | {"device", "role", *line.keys() & {"refused"}} for line in lines)
    members = ("role", "device", "verb", "name", "version", "refused")
    said = [tuple(line.get(member) for member in members) for line in lines]
    refused = [
        (str(peer.role), peer.device, method, name, None, codes[str(peer.role), method, name])
        for name in OWN
        for peer in (SERVICE, BRIDGE)
        for method in ("secret.put", "secret.remove")
    ]
    taken = [
        (str(peer.role), peer.device, "secret.put", name, version, None)
        for peer, version in ((BRIDGE, 1), (SERVICE, 2))
        for name in FLEETS
    ]
    assert said == [
        *refused,
        *taken,
        ("service", None, "secret.remove", "anthropic_api_key", None, None),
        ("bridge", "phone", "secret.put", "github_token", None, "method.not_admitted"),
    ]
    written = (folder / service.LOG).read_text()
    assert [value for value in (*OWN.values(), *FLEETS.values()) if value in written] == []


@pytest.mark.anyio
async def test_an_agent_s_refused_writes_are_logged_once_a_minute_for_its_device_and_method_and_a_person_s_each_time(
    tmp_path: Path,
) -> None:
    """Card L42 (review 587's L4): an agent's refused puts, a thousand in a minute, write one line of the release log
    for its device and method, as the service's trail writes one row; a person's device's refusals are each a line."""
    now = [1000.0]
    folder = tmp_path / "keys"
    holder = _unsealed(folder, clock=lambda: now[0])
    agent = Peer(102, Role.BRIDGE, device="phone")
    own = next(iter(OWN))
    for _ in range(3):
        assert _code(await _call(holder, agent, "secret.put", name="github_token", value=CODE)) == "method.not_admitted"
        assert _code(await _call(holder, BRIDGE, "secret.put", name=own, value=CODE)) == "secret.device"
    assert _code(await _call(holder, agent, "secret.remove", name="github_token")) == "method.not_admitted"
    now[0] += api.SAID_EVERY
    assert _code(await _call(holder, agent, "secret.put", name="github_token", value=CODE)) == "method.not_admitted"
    said = [(line["device"], line["verb"]) for line in _log(folder)]
    put, remove = ("phone", "secret.put"), ("phone", "secret.remove")
    assert said == [put, ("laptop", "secret.put"), ("laptop", "secret.put"), ("laptop", "secret.put"), remove, put]


NAMED = {
    HOST_UUID: None,
    CODE: None,
    f"token@{HOST_UUID}": "token@",
    f"audit_token@-{CODE}": "audit_token@",
    "token@lab": "token@lab",
    f"vm_password@{HOST_UUID}": None,
    f"{HOST_UUID}@lab": None,
}


@pytest.mark.anyio
async def test_a_write_of_no_grant_s_logs_no_value_given_as_a_name_root_s_too_and_none_lands_where_it_cannot_be_logged(
    tmp_path: Path,
) -> None:
    """Card L21i (review 587's M1, L1, L2, L3): a value sent as a device's name is never in the release log, a host's
    row named alone where its host is not of the host's pattern; root's puts are lines too; and where the log cannot be
    written, a device's, root's or a grant's write is refused with nothing put or taken out."""
    folder = tmp_path / "keys"
    holder = _unsealed(folder)
    codes = [
        _code(await _call(holder, peer, method, name=name, **({"value": CODE} if method == "secret.put" else {})))
        for name in NAMED
        for peer in (BRIDGE, SERVICE)
        for method in ("secret.put", "secret.remove")
    ]
    assert codes == [
        code if (peer, method) != ("bridge", "secret.remove") else "method.not_admitted"
        for name in NAMED
        for code in ["secret.device" if name == "token@lab" else "secret.unknown"]
        for peer in ("bridge", "service")
        for method in ("secret.put", "secret.remove")
    ]
    assert await _ok(holder, ROOT, "secret.put", name="token@lab", value=HOST_UUID) == {"version": 1}
    assert await _ok(holder, SERVICE, "secret.put", name="anthropic_api_key", value=CODE) == {"version": 1}
    lines = _log(folder)
    assert [line["name"] for line in lines[: 4 * len(NAMED)]] == [name for name in NAMED.values() for _ in range(4)]
    members = ("role", "device", "verb", "name", "version")
    assert [tuple(line.get(member) for member in members) for line in lines[-2:]] == [
        ("root", None, "secret.put", "token@lab", 1),
        ("service", None, "secret.put", "anthropic_api_key", 1),
    ]
    assert HOST_UUID not in (folder / service.LOG).read_text() and CODE not in (folder / service.LOG).read_text()
    assert holder.store is not None
    held = holder.store.names()
    job = await _redeemed(holder, "job-1", names.COMPLETE_GITHUB_APP)
    logged = len(_log(folder))
    (folder / service.LOG).chmod(0o644)
    unlogged = [
        await _call(holder, BRIDGE, "secret.put", name="vm_password", value=CODE),
        await _call(holder, SERVICE, "secret.put", name="github_token", value=CODE),
        await _call(holder, SERVICE, "secret.remove", name="anthropic_api_key"),
        await _call(holder, ROOT, "secret.put", name="token@nuc", value=HOST_UUID),
        await _call(holder, ROOT, "keys.make"),
        await _call(holder, job, "secret.put", name="github_app_id", value="12345"),
    ]
    assert [_code(answer) for answer in unlogged] == ["internal"] * 6
    assert holder.store.names() == held == {"token@lab": 1, "anthropic_api_key": 1}
    assert len(_log(folder)) == logged


@pytest.mark.anyio
async def test_the_status_says_a_github_login_refused_while_its_refusal_stands_and_never_while_sealed(
    tmp_path: Path,
) -> None:
    """Card L40 (review 568's L4): the refusal is the login's SHA-256 as the renewal keeps it (job/github.py)."""
    from claude_vm.control.job import github

    login = "github.com:\n    oauth_token: l9-canned-login\n"
    holder = _unsealed(tmp_path / "keys")
    _kept(holder, {store.GITHUB_LOGIN: login})
    unrefused = (await _ok(holder, SERVICE, "status"))["refused"]
    _kept(holder, {store.GITHUB_REFUSED: github.digest(login)})
    refused = (await _ok(holder, SERVICE, "status"))["refused"]
    _kept(holder, {store.GITHUB_LOGIN: login + "# again\n"})
    again = (await _ok(holder, SERVICE, "status"))["refused"]
    _kept(holder, {store.GITHUB_REFUSED: github.digest(login + "# again\n")})
    assert holder.store is not None
    holder.store.lock()
    sealed = (await _ok(holder, SERVICE, "status"))["refused"]
    assert (unrefused, refused, again, sealed) == ([], [store.GITHUB_LOGIN], [], [])


@pytest.mark.anyio
async def test_the_service_and_the_bridge_can_neither_get_nor_redeem(tmp_path: Path) -> None:
    holder = _unsealed(tmp_path / "keys")
    _kept(holder, {"probe_key": PROBE})
    grant = await _opened(holder)
    for peer in (SERVICE, BRIDGE, ROOT, Peer(ME, None), _job()):
        for method, params in (("secret.get", {"name": "probe_key"}), ("input.take", {"name": "code"})):
            assert _code(await _call(holder, peer, method, **params)) == "method.not_admitted", (peer, method)
        if peer.role is not Role.JOB:
            assert _code(await _call(holder, peer, "grant.redeem", grant=grant)) == "method.not_admitted", peer
    job = _job()
    await _ok(holder, job, "grant.redeem", grant=grant)
    assert await _ok(holder, job, "secret.get", name="probe_key") == {"value": PROBE, "version": 1}


@pytest.mark.anyio
async def test_a_grant_is_redeemed_once_from_the_unit_it_names_alone_and_the_log_names_it_by_a_digest(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "keys"
    holder = _unsealed(folder)
    one, two = await _opened(holder, "job-1"), await _opened(holder, "job-2")
    user = f"/user.slice/user-990.slice/user@990.service/aw.slice/{names.JOBS_SLICE}/{UNIT_A}"
    for group in (_group("job-2"), user, f"{GROUP_A}/{UNIT_A}", None):
        assert _code(await _call(holder, _job(group), "grant.redeem", grant=one)) == "grant.unit", group
    first = _job(GROUP_A)
    assert await _ok(holder, first, "grant.redeem", grant=one) == {
        "job_id": "job-1",
        "kind": names.READ_STATUS,
        "target": "lab",
    }
    assert _code(await _call(holder, _job(GROUP_A), "grant.redeem", grant=one)) == "grant.unknown"
    assert _code(await _call(holder, first, "grant.redeem", grant=one)) == "method.not_admitted"
    holder.end(first)
    assert _code(await _call(holder, _job(GROUP_A), "grant.redeem", grant=one)) == "grant.unknown"
    assert await _ok(holder, SERVICE, "grant.close", grant=two) == {}
    assert _code(await _call(holder, _job(_group("job-2")), "grant.redeem", grant=two)) == "grant.unknown"
    assert _code(await _call(holder, SERVICE, "grant.close", grant=two)) == "grant.unknown"
    lines = [(line["job_id"], line["verb"], line.get("refused")) for line in _log(folder)]
    assert lines == [
        ("job-1", "grant.open", None),
        ("job-2", "grant.open", None),
        *[("job-1", "grant.redeem", "grant.unit")] * 4,
        ("job-1", "grant.redeem", None),
        ("job-1", "grant.redeem", "grant.unknown"),
        ("job-1", "grant.redeem", "method.not_admitted"),
        ("job-1", "grant.close", None),
        ("job-2", "grant.close", None),
    ]
    written = (folder / service.LOG).read_text()
    assert one not in written and two not in written
    digests = {line["grant"] for line in _log(folder)}
    assert digests == {hashlib.sha256(grant.encode()).hexdigest()[: service.DIGEST] for grant in (one, two)}


CLIENT_KEY = "tskey-client-kFacts0CNTRL-TestOnly0000"
FILED_A, FILED_B = (
    "agent-warehouse-3f2a1b4c-5d6e-4f70-8a9b-0c1d2e3f4a5b",
    "agent-warehouse-0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d",
)
LISTED = "agent-warehouse-machine-pi"
FILED_KEY = base64.b64encode(b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + bytes(range(1, 33))).decode()


@pytest.mark.anyio
async def test_a_status_read_is_told_what_is_held_of_its_names_for_its_own_hosts_and_never_a_value(
    tmp_path: Path,
) -> None:
    """Card L46j: a read's grant, opened with the hosts it reads, is told for each of them which of status's names the
    store holds, whether the Tailscale key is an OAuth client's, and the identities filed for the fleet key, each with
    the one public host key filed under it (card L66: FILED_A's is no key, so it has none); never a value. A host it
    was not opened with, another kind's grant, and a hosts list on a kind that takes none are refused and logged; its
    hosts' own tokens alone are its. Where sudo asks, it is told the VMs' password's digest keyed with the host's own
    token, as configure keys it, never the password (review 653's H1)."""
    from claude_vm.control.keys.relay import Agent
    from claude_vm.guest import desired

    folder, known = tmp_path / "keys", tmp_path / "known_hosts"
    known.write_text(f"{FILED_B} ssh-ed25519 {FILED_KEY}\n# {FILED_A} a comment\n{FILED_A},x ssh-rsa AAAAB\n")
    holder = _unsealed(folder, agent=Agent(known, tmp_path / "agent"))
    values = {
        "anthropic_api_key": "sk-ant-api03-facts-key-0000",
        "tailscale_auth_key": CLIENT_KEY,
        "vm_password": "a-Password-0",
    }
    main = "aaaaaaaa-0000-4000-8000-00000000000a"
    _kept(holder, {**values, "audit_token@lab": AUDIT, "audit_token@lab2": OTHER_AUDIT, "token@lab": main})
    reader = await _redeemed(holder)
    facts = await _ok(holder, reader, "status.facts", host="lab")
    assert facts == {
        "held": ["anthropic_api_key", "tailscale_auth_key"],
        "blank": [],
        "client": True,
        "filed": [FILED_B, FILED_A],
        "known": [f"{FILED_B} ssh-ed25519 {FILED_KEY}"],
    }
    assert _code(await _call(holder, reader, "secret.get", name="vm_password")) == "grant.refused"
    keyed = desired.keyed(Secret(values["vm_password"]), Secret(main))
    assert await _ok(holder, reader, "status.keyed", host="lab") == {"keyed": keyed}
    assert keyed != desired.keyed(Secret(values["vm_password"]), Secret(AUDIT))
    assert _code(await _call(holder, reader, "status.keyed", host="lab2")) == "grant.refused"
    assert _code(await _call(holder, reader, "status.facts", host="lab2")) == "grant.refused"
    assert _code(await _call(holder, reader, "secret.get", name="audit_token@lab2")) == "grant.refused"
    other = await _redeemed(holder, "job-2", names.RENEW_GITHUB)
    assert _code(await _call(holder, other, "status.facts", host="lab")) == "grant.refused"
    assert _code(await _call(holder, other, "status.keyed", host="lab")) == "grant.refused"
    # Another kind's grant opened with hosts of its own (the renewal's handed machines) is told nothing of them either.
    handed = {"job_id": "job-4", "kind": names.RENEW_GITHUB, "target": "lab", "unit": _unit("job-4"), "hosts": FILED_A}
    grant = (await _ok(holder, SERVICE, "grant.open", **handed))["grant"]
    renewal = _job(_group("job-4"))
    await _ok(holder, renewal, "grant.redeem", grant=grant)
    assert _code(await _call(holder, renewal, "status.facts", host=FILED_A)) == "grant.refused"
    assert _code(await _call(holder, renewal, "status.keyed", host=FILED_A)) == "grant.refused"
    hosted = {"job_id": "job-3", "kind": names.RENEW_GITHUB, "target": "lab", "unit": _unit("job-3"), "hosts": "lab"}
    assert _code(await _call(holder, SERVICE, "grant.open", **hosted)) == "arguments"
    named = {**hosted, "kind": names.READ_STATUS, "hosts": FILED_A}
    assert _code(await _call(holder, SERVICE, "grant.open", **named)) == "arguments"
    written = (folder / service.LOG).read_text()
    assert not any(
        value in written + json.dumps(facts) for value in (*values.values(), main, "AAAAC3NzaC1lZDI1NTE5AAAAIB")
    )
    said = [
        (line["verb"], line["name"], line.get("refused"))
        for line in _log(folder)
        if line["verb"] in ("status.facts", "status.keyed")
    ]
    assert said == [
        ("status.facts", "lab", None),
        ("status.keyed", "lab", None),
        ("status.keyed", "lab2", "grant.refused"),
        ("status.facts", "lab2", "grant.refused"),
        ("status.facts", "lab", "grant.refused"),
        ("status.keyed", "lab", "grant.refused"),
        ("status.facts", None, "grant.refused"),
        ("status.keyed", None, "grant.refused"),
    ]


@pytest.mark.anyio
async def test_a_name_outside_the_grant_s_kind_and_target_is_refused_and_logged(tmp_path: Path) -> None:
    folder = tmp_path / "keys"
    one_host = Allowed(frozenset({store.AUDIT_TOKEN}), put=frozenset({store.AUDIT_TOKEN}))
    holder = _unsealed(folder, kinds={**service.GRANTS, "test.one_host": one_host})
    _kept(holder, {"token@lab": HOST_UUID, "audit_token@lab": AUDIT, "audit_token@lab2": OTHER_AUDIT})
    reader = await _redeemed(holder)
    assert await _ok(holder, reader, "secret.get", name="audit_token@lab") == {"value": AUDIT, "version": 1}
    refusals = [
        ("secret.get", {"name": "audit_token@lab2"}, "grant.refused"),
        ("secret.get", {"name": "token@lab"}, "grant.refused"),
        ("secret.get", {"name": "github_token"}, "grant.refused"),
        ("secret.get", {"name": "no_such_secret"}, "secret.unknown"),
        ("secret.put", {"name": "probe_key", "value": PROBE}, "grant.refused"),
        ("sign.jwt", {"name": "probe_key", "issuer": "1"}, "grant.refused"),
        ("store.export", {}, "grant.refused"),
        ("sign.jwt", {"name": "probe_key", "issuer": "no issuer"}, "arguments"),
        ("secret.get", {"name": 1}, "arguments"),
        ("grant.open", {"job_id": "job-9", "kind": names.READ_STATUS, "target": "lab", "unit": UNIT_A}, ""),
        ("no.such_verb", {"name": "probe_key"}, "method.unknown"),
    ]
    for method, params, code in refusals:
        assert _code(await _call(holder, reader, method, **params)) == (code or "method.not_admitted"), method
    narrow = await _redeemed(holder, "job-2", "test.one_host")
    assert await _ok(holder, narrow, "secret.get", name="audit_token@lab") == {"value": AUDIT, "version": 1}
    assert _code(await _call(holder, narrow, "secret.get", name="audit_token@lab2")) == "grant.refused"
    assert _code(await _call(holder, narrow, "secret.put", name="audit_token@lab", value=CODE)) == "secret.value"
    refused = [(line["verb"], line["name"], line["refused"]) for line in _log(folder) if "refused" in line]
    assert refused == [
        ("secret.get", "audit_token@lab2", "grant.refused"),
        ("secret.get", "token@lab", "grant.refused"),
        ("secret.get", "github_token", "grant.refused"),
        ("secret.get", None, "secret.unknown"),
        ("secret.put", "probe_key", "grant.refused"),
        ("sign.jwt", "probe_key", "grant.refused"),
        ("store.export", None, "grant.refused"),
        ("sign.jwt", "probe_key", "arguments"),
        ("secret.get", None, "arguments"),
        ("grant.open", None, "method.not_admitted"),
        (None, None, "method.unknown"),
        ("secret.get", "audit_token@lab2", "grant.refused"),
        ("secret.put", "audit_token@lab", "secret.value"),
    ]
    assert CODE not in (folder / service.LOG).read_text() and "no.such_verb" not in (folder / service.LOG).read_text()
    assert holder.store is not None and "probe_key" not in holder.store.names()


@pytest.mark.anyio
async def test_an_input_is_taken_once_by_its_own_job_and_not_after_its_life(tmp_path: Path) -> None:
    clock = Clock()
    holder = _unsealed(tmp_path / "keys", clock=clock)
    await _ok(holder, SERVICE, "input.put", job_id="job-1", name="claude.code", value=CODE)
    await _ok(holder, BRIDGE, "input.put", job_id="job-2", name="claude.code", value=CODE)
    await _ok(holder, BRIDGE, "input.put", job_id="job-1", name="late", value=CODE)
    job = await _redeemed(holder)
    assert await _ok(holder, job, "input.take", name="claude.code") == {"value": CODE}
    assert _code(await _call(holder, job, "input.take", name="claude.code")) == "input.none"
    clock.now += service.INPUT_LIFE
    assert _code(await _call(holder, job, "input.take", name="late")) == "input.none"
    assert list(holder.shelf) == []


@contextlib.asynccontextmanager
async def _listening(holder: Holder) -> AsyncIterator[str]:
    with tempfile.TemporaryDirectory(prefix="keys-", dir="/tmp") as folder:
        path = str(Path(folder) / "s")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.bind(path)
            sock.listen()
            server = await holder.serve(sock)
            try:
                yield path
            finally:
                server.close()
                server.abort_clients()
                await server.wait_closed()


async def _line(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, method: str, **params: object) -> object:
    writer.write(json.dumps({"jsonrpc": "2.0", "id": 7, "method": method, "params": params}).encode() + b"\n")
    await writer.drain()
    reply = json.loads(await asyncio.wait_for(reader.readline(), 10))
    assert reply["id"] == 7
    return reply.get("result", reply.get("error"))


@pytest.mark.anyio
async def test_a_grant_ends_with_its_connection_and_drops_what_its_job_left_on_the_shelf(tmp_path: Path) -> None:
    folder = tmp_path / "keys"
    pids: list[int] = []

    def group(pid: int) -> str:
        pids.append(pid)
        return GROUP_A

    holder = Holder({ME: Role.JOB}, folder, group=group)
    holder.store = store.Store.create(folder, {})
    _kept(holder, {"probe_key": PROBE})
    grant = await _opened(holder)
    for job_id, name in (("job-1", "a"), ("job-1", "b"), ("job-2", "a")):
        await _ok(holder, SERVICE, "input.put", job_id=job_id, name=name, value=CODE)
    async with _listening(holder) as path:
        reader, writer = await asyncio.open_unix_connection(path)
        assert await _line(reader, writer, "grant.redeem", grant=grant) == {
            "job_id": "job-1",
            "kind": names.READ_STATUS,
            "target": "lab",
        }
        assert await _line(reader, writer, "input.take", name="a") == {"value": CODE}
        assert await _line(reader, writer, "secret.get", name="probe_key") == {"value": PROBE, "version": 1}
        assert pids == [os.getpid()]
        writer.close()
        await writer.wait_closed()
        for _ in range(100):
            if grant not in holder.grants:
                break
            await asyncio.sleep(0.02)
        assert list(holder.shelf) == [("job-2", "a")]
        again = await _opened(holder)
        reader, writer = await asyncio.open_unix_connection(path)
        assert await _line(reader, writer, "grant.redeem", grant=again) == {
            "job_id": "job-1",
            "kind": names.READ_STATUS,
            "target": "lab",
        }
        assert await _ok(holder, SERVICE, "grant.close", grant=again) == {}
        assert await asyncio.wait_for(reader.read(), 10) == b""
        writer.close()
        reader, writer = await asyncio.open_unix_connection(path)
        writer.write(b"x" * (api.LINE_MOST + 1) + b"\n")
        await writer.drain()
        assert _code({"error": json.loads(await asyncio.wait_for(reader.readline(), 10))["error"]}) == (
            "request.too_long"
        )
        assert await asyncio.wait_for(reader.read(), 10) == b""
        writer.close()
    assert _code(await _call(holder, _job(GROUP_A), "grant.redeem", grant=grant)) == "grant.unknown"
    assert [line["verb"] for line in _log(folder)][-2:] == ["grant.redeem", "grant.close"]


@pytest.mark.anyio
async def test_a_handler_waiting_after_its_caller_s_end_is_held_until_it_answers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L77, as L76 found at the relay: once a caller has sent its end (the bridge's, at its input's end), a handler
    waiting on another connection is reached from nothing but itself, so serve holds it in handling, and a collection
    while it waits ends no request. Today's handlers wait on a thread or the holder's lock; the stand-in reads a
    connection of its own."""
    holder = Holder({ME: Role.SERVICE}, tmp_path / "keys")
    asked, collected = asyncio.Event(), asyncio.Event()

    async def answering(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readline()
        asked.set()
        await collected.wait()
        writer.write(b"answered\n")
        await writer.drain()
        writer.close()

    async with _listening(holder) as path:
        other = str(Path(path).with_name("other"))

        async def waiting(arguments: Mapping[str, object], peer: Peer) -> dict[str, object]:
            reader, writer = await asyncio.open_unix_connection(other)
            try:
                writer.write(b"?\n")
                return {"said": (await reader.readline()).decode().strip()}
            finally:
                writer.close()

        monkeypatch.setitem(holder._handlers, service.STATUS, waiting)
        standing = await asyncio.start_unix_server(answering, path=other)
        try:
            reader, writer = await asyncio.open_unix_connection(path)
            writer.write(json.dumps({"jsonrpc": "2.0", "id": 7, "method": service.STATUS, "params": {}}).encode())
            writer.write(b"\n")
            writer.write_eof()
            await asyncio.wait_for(asked.wait(), 10)
            gc.collect()
            collected.set()
            said = await asyncio.wait_for(reader.read(), 10)
            writer.close()
        finally:
            standing.close()
            await standing.wait_closed()
    replies = [json.loads(line).get("result") for line in said.splitlines()]
    assert (replies, holder.handling) == ([{"said": "answered"}], set())


def test_the_wait_doubles_from_one_second_to_its_ceiling() -> None:
    assert [service.delay(failures) for failures in range(1, 13)] == [1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 900, 900]


@pytest.mark.anyio
@pytest.mark.usefixtures("quick")
async def test_five_wrong_passphrases_wait_longer_each_time_and_a_restart_keeps_the_wait(tmp_path: Path) -> None:
    folder, clock = tmp_path / "keys", Clock()
    await _ok(_holder(folder, clock=clock), ROOT, "slot.add", slot="passphrase", secret=PASSPHRASE)
    waits = []
    for _ in range(5):
        holder = _holder(folder, clock=clock)
        assert _code(await _call(holder, BRIDGE, "unlock", slot="passphrase", secret=OTHER_PASSPHRASE)) == (
            "unlock.refused"
        )
        holder = _holder(folder, clock=clock)
        waiting = await _call(holder, SERVICE, "unlock", slot="passphrase", secret=PASSPHRASE)
        assert _code(waiting) == "unlock.wait"
        error = waiting["error"]
        assert isinstance(error, dict)
        waits.append(int(error["data"]["seconds"]))
        clock.now += waits[-1]
    assert waits == [1, 2, 4, 8, 16]
    assert await _ok(holder, SERVICE, "unlock", slot="passphrase", secret=PASSPHRASE) == {"sealed": False}
    assert json.loads((folder / service.ATTEMPTS).read_text()) == {}


@pytest.mark.anyio
@pytest.mark.usefixtures("quick")
async def test_no_verb_of_the_service_or_the_bridge_returns_a_value(tmp_path: Path) -> None:
    folder = tmp_path / "keys"
    holder = _holder(folder)
    await _ok(holder, ROOT, "slot.add", slot="passphrase", secret=PASSPHRASE)
    _kept(holder, {"token@lab": HOST_UUID})
    await _ok(holder, SERVICE, "secret.put", name="anthropic_api_key", value=CODE)
    closing = await _opened(holder, "job-3")
    calls = {
        "unlock": {"slot": "passphrase", "secret": PASSPHRASE},
        "secret.put": {"name": "github_token", "value": CODE},
        "secret.approved": {"device": "laptop", "name": "github_token"},
        "rekey.approved": {"device": "laptop"},
        "secret.remove": {"name": "anthropic_api_key"},
        "input.put": {"job_id": "job-1", "name": "code", "value": CODE},
        "rekey": {"secret": PASSPHRASE},
        "status": {},
        "grant.open": {"job_id": "job-1", "kind": names.READ_STATUS, "target": "lab", "unit": UNIT_A},
        "grant.close": {"grant": closing},
        "devices.set": {"devices": [{"device": "laptop", "kind": "computer", "revoked": False}]},
        "device.revoke": {"device": "pad"},
        "agent.load": {},
        "host.released": {"host": "agent-warehouse-machine-pi"},
        "lock": {},
    }
    answered = []
    for peer in (SERVICE, BRIDGE):
        assert peer.role is not None
        # test: test_control_relay.py's road test; host.key answers a public host key, never a secret.
        for method in sorted(service.METHODS[peer.role] - {service.HOST_KEY}, key=list(calls).index):
            reply = await _call(holder, peer, method, **calls[method])
            assert "result" in reply, (peer, method, reply)
            said = json.dumps(reply)
            assert [canned for canned in CANNED if canned in said] == [], (peer, method)
            answered.append((str(peer.role), method))
    assert len(answered) == len(service.METHODS[Role.SERVICE]) - 1 + len(service.METHODS[Role.BRIDGE])
    assert holder.store is not None and holder.store.names()["github_token"] == 2


@pytest.mark.anyio
async def test_no_canned_secret_is_in_the_release_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    armor = "PRIVATE " + "KEY-----"
    pem = ValueRule(rf"-----BEGIN {armor}\n[A-Za-z0-9+/=\n]+-----END {armor}\n", "a PEM key")
    monkeypatch.setattr(store, "ADDED", MappingProxyType({**store.ADDED, "app_key": ("global", pem)}))
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    text = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    folder, clock = tmp_path / "keys", Clock()
    kinds = {
        **service.GRANTS,
        "test.app": Allowed(
            frozenset({"probe_key"}), put=frozenset({"probe_key"}), sign=frozenset({"app_key"}), export=True
        ),
    }
    holder = _unsealed(folder, kinds=kinds, clock=clock)
    _kept(holder, {"app_key": text, "audit_token@lab": AUDIT})
    await _ok(holder, SERVICE, "input.put", job_id="job-2", name="code", value=CODE)
    reader = await _redeemed(holder)
    await _ok(holder, reader, "secret.get", name="audit_token@lab")
    app = await _redeemed(holder, "job-2", "test.app")
    await _ok(holder, app, "input.take", name="code")
    assert await _ok(holder, app, "secret.put", name="probe_key", value=PROBE) == {"version": 1}
    assert await _ok(holder, app, "secret.get", name="probe_key") == {"value": PROBE, "version": 1}
    signed = (await _ok(holder, app, "sign.jwt", name="app_key", issuer="12345"))["jwt"]
    assert isinstance(signed, str)
    head, claims, signature = (base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)) for part in signed.split("."))
    key.public_key().verify(signature, signed.rpartition(".")[0].encode(), padding.PKCS1v15(), hashes.SHA256())
    assert json.loads(head) == {"alg": "RS256", "typ": "JWT"}
    now = int(clock.now)
    assert json.loads(claims) == {"iat": now - service.JWT_BACK, "exp": now + service.JWT_LIFE, "iss": "12345"}
    exported = (await _ok(holder, app, "store.export"))["store"]
    kept = json.loads((folder / store.FILE).read_text())
    assert json.loads(exported) == {key: value for key, value in kept.items() if key != "recipient"}
    holder.end(app)
    holder.end(reader)
    written = (folder / service.LOG).read_text()
    lines = _log(folder)
    verbs = [line["verb"] for line in lines]
    assert verbs.count("secret.get") == 2 and "input.take" in verbs and "sign.jwt" in verbs and "store.export" in verbs
    # A read's grant is opened with its hosts (Allowed.hosted), its open's line their count; the App's with none.
    assert (lines[0]["verb"], lines[0]["kind"]) == ("grant.open", names.READ_STATUS)
    assert lines[0].keys() == LOG_MEMBERS | {"hosts"}
    assert all(line.keys() == LOG_MEMBERS for line in lines[1:])
    assert [canned for canned in (*CANNED, text.splitlines()[1]) if canned in written + exported] == []
    assert os.stat(folder / service.LOG).st_mode & 0o777 == 0o600


@pytest.mark.anyio
@pytest.mark.usefixtures("quick")
async def test_root_adds_and_removes_slots_and_a_rekey_keeps_every_secret(tmp_path: Path) -> None:
    folder, clock = tmp_path / "keys", Clock()
    assert _code(await _call(Holder({}, folder), ROOT, "slot.add", slot="machine", secret=PASSPHRASE)) == "store.none"
    holder = Holder({}, folder, clock=clock)
    await _ok(holder, ROOT, "slot.add", slot="passphrase", secret=PASSPHRASE)
    github = {
        store.GITHUB_LOGIN: "github.com:\n    user: someone\n",
        store.GITHUB_ACCESS: CODE,
        store.GITHUB_EXPIRES: "2026-12-17T10:00:00Z",
        store.GITHUB_REFUSED: "0" * 64,
        store.GITHUB_DELIVERED: "1" * 64,
        store.GITHUB_APP_STARTED: store.SPENT,
    }
    _kept(holder, {"token@lab": HOST_UUID, **github})
    await _ok(holder, ROOT, "slot.add", slot="machine", secret=OTHER_PASSPHRASE)
    exported = json.loads(holder.store.exported())  # type: ignore[union-attr]
    assert sorted(github) == sorted(store.UNEXPORTED)
    assert set(github) <= set(holder.store.kept)  # type: ignore[union-attr]
    assert list(exported["slots"]) == ["passphrase"] and list(exported["secrets"]) == ["token@lab"]
    assert _code(await _call(holder, ROOT, "slot.remove", slot="passphrase")) == "slot.kept"
    assert _code(await _call(holder, ROOT, "slot.remove", slot="nothing")) == "slot.unknown"
    assert await _ok(holder, ROOT, "slot.remove", slot="machine") == {}
    recipient = json.loads((folder / store.FILE).read_text())["recipient"]
    assert await _ok(holder, ROOT, "rekey", secret=OTHER_PASSPHRASE) == {}
    after = json.loads((folder / store.FILE).read_text())
    assert after["recipient"] != recipient and list(after["slots"]) == ["passphrase"]
    holder = Holder({}, folder, clock=clock)
    assert _code(await _call(holder, ROOT, "slot.add", slot="machine", secret=PASSPHRASE)) == "store.sealed"
    assert _code(await _call(holder, SERVICE, "unlock", slot="passphrase", secret=PASSPHRASE)) == "unlock.refused"
    clock.now += 1
    assert await _ok(holder, SERVICE, "unlock", slot="passphrase", secret=OTHER_PASSPHRASE) == {"sealed": False}
    assert holder.store is not None and holder.store.get("token@lab")[1] == 1
    assert holder.store.get("token@lab")[0].reveal() == HOST_UUID


@pytest.mark.anyio
async def test_root_s_keys_make_makes_the_fleet_key_the_probe_key_and_the_hop_s_key_once_and_only_while_unsealed(
    tmp_path: Path, quick: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The hand-over's (card L18c; the hop's, L46b): the three keys made in the key holder alone, once, their secrets
    never said; each key put is a line of the release log, though the run is then refused (an agent that takes no key,
    a store full at the second key: card L21i)."""
    folder = tmp_path / "keys"
    holder = Holder({}, folder)
    assert _code(await _call(holder, ROOT, "keys.make")) == "store.none"
    await _ok(holder, ROOT, "slot.add", slot="passphrase", secret=PASSPHRASE)
    assert _code(await _call(Holder({}, folder), ROOT, "keys.make")) == "store.sealed"
    unmade = store.Store.load(folder)
    assert unmade is not None and unmade.names() == {}
    first = await _ok(holder, ROOT, "keys.make")
    assert first["made"] == [store.FLEET_KEY, store.PROBE_KEY, store.HOP_KEY]
    public = first["public"]
    assert isinstance(public, dict) and all(line.startswith("ssh-ed25519 ") for line in public.values())
    assert store.ARMOR not in json.dumps(first)
    assert await _ok(holder, ROOT, "keys.make") == {"made": [], "public": public}
    made = {store.FLEET_KEY: 1, store.PROBE_KEY: 1, store.HOP_KEY: 1}
    assert holder.store is not None and holder.store.names() == made
    assert _code(await _call(Holder({}, folder), ROOT, "keys.make")) == "store.sealed"
    assert _code(await _call(holder, SERVICE, "keys.make")) == "method.not_admitted"
    members = ("role", "verb", "name", "version", "refused")
    said = [tuple(line.get(member) for member in members) for line in _log(folder)]
    assert said == [
        ("root", "keys.make", None, None, "store.sealed"),
        ("root", "keys.make", store.FLEET_KEY, 1, None),
        ("root", "keys.make", store.PROBE_KEY, 1, None),
        ("root", "keys.make", store.HOP_KEY, 1, None),
        ("root", "keys.make", None, None, "store.sealed"),
        ("service", "keys.make", None, None, "method.not_admitted"),
    ]
    assert store.ARMOR not in (folder / service.LOG).read_text()
    unloaded, full = _unsealed(tmp_path / "unloaded", agent=Unloading()), _unsealed(tmp_path / "full")
    assert full.store is not None
    monkeypatch.setattr(full.store, "put", functools.partial(_full_at_the_probe_key, full.store.put))
    codes = [_code(await _call(holder, ROOT, "keys.make")) for holder in (unloaded, full)]
    assert codes == ["agent.unloaded", "store.full"]
    assert unloaded.store is not None and unloaded.store.names() == made
    assert full.store.names() == {store.FLEET_KEY: 1}
    lines = {
        name: [tuple(line.get(member) for member in members) for line in _log(tmp_path / name)]
        for name in ("unloaded", "full")
    }
    assert lines == {
        "unloaded": [
            ("root", "keys.make", store.FLEET_KEY, 1, None),
            ("root", "keys.make", store.PROBE_KEY, 1, None),
            ("root", "keys.make", store.HOP_KEY, 1, None),
            ("root", "keys.make", None, None, "agent.unloaded"),
        ],
        "full": [("root", "keys.make", store.FLEET_KEY, 1, None), ("root", "keys.make", None, None, "store.full")],
    }


class Unloading:
    """OpenSSH's agent, stood in, taking no key."""

    def load(self, key: Secret | None) -> None:
        raise OSError("the agent took no key")


def _full_at_the_probe_key(put: Callable[[str, Secret], int], entry: str, value: Secret) -> int:
    """put, refused store.full for the probe key alone, as a store near its size would."""
    if entry == store.PROBE_KEY:
        raise api.Refused("store.full")
    return put(entry, value)


OPEN = {"job_id": "job-1", "kind": names.READ_STATUS, "target": "lab", "unit": UNIT_A}
LAPTOP = {"device": "laptop", "kind": "computer", "revoked": False}
BAD = [
    (SERVICE, "unlock", {"slot": "passphrase"}, "arguments"),
    (SERVICE, "unlock", {"slot": "passphrase", "secret": HOST_UUID, "more": HOST_UUID}, "arguments"),
    (SERVICE, "unlock", {"slot": "nothing", "secret": HOST_UUID}, "slot.unknown"),
    (BRIDGE, "secret.put", {"name": "token@lab", "value": 1}, "arguments"),
    (BRIDGE, "secret.put", {"name": HOST_UUID, "value": HOST_UUID}, "secret.unknown"),
    (BRIDGE, "secret.put", {"name": "token", "value": HOST_UUID}, "secret.unknown"),
    (BRIDGE, "secret.put", {"name": "audit_token", "value": HOST_UUID}, "secret.unknown"),
    (BRIDGE, "secret.put", {"name": "probe_key@lab", "value": PROBE}, "secret.unknown"),
    (BRIDGE, "secret.put", {"name": "github_token", "value": HOST_UUID + " x"}, "secret.value"),
    (BRIDGE, "secret.put", {"name": "token@lab", "value": HOST_UUID}, "secret.device"),
    (SERVICE, "secret.remove", {"name": HOST_UUID}, "secret.unknown"),
    (BRIDGE, "input.put", {"job_id": HOST_UUID + " x", "name": "code", "value": CODE}, "arguments"),
    (BRIDGE, "input.put", {"job_id": "job-1", "name": "code", "value": CODE + " x"}, "arguments"),
    (SERVICE, "grant.open", {**OPEN, "kind": HOST_UUID}, "grant.kind"),
    (SERVICE, "grant.open", {**OPEN, "target": "lab,lab2"}, "arguments"),
    (SERVICE, "grant.open", {**OPEN, "target": HOST_UUID + "\n"}, "arguments"),
    (SERVICE, "grant.open", {key: value for key, value in OPEN.items() if key != "unit"}, "arguments"),
    (SERVICE, "grant.open", {**OPEN, "unit": names.JOB_UNIT}, "arguments"),
    (SERVICE, "grant.open", {**OPEN, "unit": names.JOB_UNIT.replace("@", "@" + HOST_UUID + "\n")}, "arguments"),
    (SERVICE, "grant.open", {**OPEN, "unit": names.JOB_UNIT.replace("@", "@" + HOST_UUID + "/x")}, "arguments"),
    (SERVICE, "grant.open", {**OPEN, "unit": HOST_UUID}, "arguments"),
    (SERVICE, "grant.close", {"grant": HOST_UUID}, "grant.unknown"),
    (SERVICE, "devices.set", {"devices": {"laptop": "computer"}}, "arguments"),
    (SERVICE, "devices.set", {"devices": [{**LAPTOP, "kind": HOST_UUID}]}, "arguments"),
    (SERVICE, "devices.set", {"devices": [{**LAPTOP, "revoked": "no"}]}, "arguments"),
    (SERVICE, "devices.set", {"devices": [{"device": "laptop", "kind": "computer"}]}, "arguments"),
    (SERVICE, "devices.set", {"devices": [LAPTOP, LAPTOP]}, "arguments"),
    (SERVICE, "devices.set", {"devices": [{**LAPTOP, "device": HOST_UUID + " x"}]}, "arguments"),
    (SERVICE, "device.revoke", {"device": HOST_UUID + " x"}, "arguments"),
    (SERVICE, HOST_UUID, {}, "method.unknown"),
    (ROOT, "slot.add", {"slot": "Machine", "secret": HOST_UUID}, "arguments"),
    (ROOT, "rekey", {"secret": "a\nb"}, "arguments"),
]


@pytest.mark.anyio
@pytest.mark.parametrize(("peer", "method", "params", "code"), BAD)
async def test_a_refusal_never_says_the_input_back(tmp_path: Path, peer: Peer, method, params, code) -> None:
    holder = _unsealed(tmp_path / "keys")
    reply = await _call(holder, peer, method, **params)
    assert _code(reply) == code
    assert HOST_UUID not in json.dumps(reply) and CODE not in json.dumps(reply)
    assert holder.store is not None and holder.store.names() == {} and holder.shelf == {} and holder.grants == {}
    assert holder.devices == DEVICES


@pytest.mark.anyio
async def test_a_ciphertext_moved_to_another_name_or_version_is_never_released(tmp_path: Path) -> None:
    faults: list[tuple[str, BaseException]] = []
    holder = _unsealed(tmp_path / "keys", fault=lambda method, error: faults.append((method, error)))
    _kept(holder, {"audit_token@lab": AUDIT, "audit_token@lab2": OTHER_AUDIT})
    _kept(holder, {"audit_token@lab": AUDIT})
    held = holder.store
    assert held is not None
    lab, lab2 = held.kept["audit_token@lab"], held.kept["audit_token@lab2"]
    job = await _redeemed(holder)
    for kept in ({"audit_token@lab": lab2, "audit_token@lab2": lab}, {"audit_token@lab": store.Kept(1, lab.age)}):
        held.kept.update(kept)
        reply = await _call(holder, job, "secret.get", name="audit_token@lab")
        assert _code(reply) == "internal" and OTHER_AUDIT not in json.dumps(reply)
    assert [(method, type(error)) for method, error in faults] == [("secret.get", store.Unreadable)] * 2


UNREADABLE = [
    b"not json",
    b'{"format": 2, "recipient": "age1", "slots": {}, "secrets": {}}',
    b'{"format": 1, "recipient": "age1x", "slots": {}, "secrets": {}}',
    b'{"format": 1, "recipient": "%s", "slots": {}, "secrets": {}, "more": 1}',
    b'{"format": 1, "recipient": "%s", "slots": {"Pass": "x"}, "secrets": {}}',
    b'{"format": 1, "recipient": "%s", "slots": {}, "secrets": {"no_such": {"version": 1, "age": "x"}}}',
    b'{"format": 1, "recipient": "%s", "slots": {}, "secrets": {"probe_key": {"version": 0, "age": "x"}}}',
    b'{"format": 1, "recipient": "%s", "slots": {}, "secrets": {"probe_key": {"version": 1}}}',
]


@pytest.mark.parametrize("text", UNREADABLE)
def test_a_store_file_this_code_did_not_write_is_refused(tmp_path: Path, text: bytes) -> None:
    made = store.Store.create(tmp_path / "keys", {})
    (tmp_path / "keys" / store.FILE).write_bytes(text.replace(b"%s", made.recipient.encode()))
    with pytest.raises(store.Unreadable):
        store.Store.load(tmp_path / "keys")
    assert store.Store.load(tmp_path / "nothing") is None


def test_peer_pid_is_the_process_at_the_other_end_of_the_socket() -> None:
    one, other = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    with one, other:
        assert service.peer_pid(one) == os.getpid()


def _jobs(root: Path, procs: Mapping[str, str | None]) -> Path:
    """A unified hierarchy at root with a folder for each unit of procs under the jobs slice, its cgroup.procs holding
    procs' text (None: no such file)."""
    for unit, text in procs.items():
        folder = root.joinpath(*service.slice_group(names.JOBS_SLICE).split("/")[1:], unit)
        folder.mkdir(parents=True)
        if text is not None:
            (folder / service.PROCS).write_text(text)
    return root


def _gone() -> int:
    pid = 4_194_000
    while Path(f"/proc/{pid}").exists():
        pid -= 1
    return pid


def test_a_peer_s_control_group_is_the_jobs_slice_s_unit_whose_cgroup_procs_holds_its_pid(tmp_path: Path) -> None:
    """X13: under the key holder's ProtectProc=invisible, /proc/<pid> of another unit's process is hidden, so a job's
    unit is found from the other side, each unit's cgroup.procs under the jobs slice; a pid /proc does not show too."""
    gone = _gone()
    root = _jobs(tmp_path, {UNIT_A: f"77\n{gone}\n", _unit("job-2"): "177\n", _unit("job-3"): None})
    found = {pid: service.group_of(pid, root) for pid in (77, gone, 177, 7, 1777)}
    assert found == {77: GROUP_A, gone: GROUP_A, 177: _group("job-2"), 7: None, 1777: None}
    assert service.group_of(77, tmp_path / "nothing") is None
    assert service.slice_group(names.JOBS_SLICE) + f"/{UNIT_A}" == GROUP_A
    assert service.in_jobs_slice(service.slice_group(names.JOBS_SLICE) + f"/{UNIT_A}", UNIT_A)
    assert service.slice_group("a-b-c.slice") == "/a.slice/a-b.slice/a-b-c.slice"
    assert service.CGROUP == Path("/sys/fs/cgroup")


@pytest.mark.anyio
async def test_a_job_redeems_through_a_real_socket_where_proc_hides_it(tmp_path: Path) -> None:
    """The redeem's group is read by group_of over a hierarchy whose unit lists this process: a read of
    /proc/<pid>/cgroup would find this process's own group, no job's, and refuse grant.unit."""
    folder = tmp_path / "keys"
    root = _jobs(tmp_path / "cgroup", {UNIT_A: f"{os.getpid()}\n"})
    holder = Holder({ME: Role.JOB}, folder, group=functools.partial(service.group_of, root=root))
    holder.store = store.Store.create(folder, {})
    grant = await _opened(holder)
    async with _listening(holder) as path:
        reader, writer = await asyncio.open_unix_connection(path)
        assert await _line(reader, writer, "grant.redeem", grant=grant) == {
            "job_id": "job-1",
            "kind": names.READ_STATUS,
            "target": "lab",
        }
        writer.close()


def test_a_job_s_unit_is_an_instance_of_the_job_s_template_as_a_socket_names_one() -> None:
    units = {
        UNIT_A: True,
        SOCKET_UNIT: True,
        names.JOB_UNIT.replace("@", "@1-127.0.0.1:22-127.0.0.1:4242"): True,
        names.JOB_UNIT.replace("@", "@a\\x2db"): True,
        names.JOB_UNIT.replace("@", "@" + "1" * 200): True,
        names.JOB_UNIT.replace("@", "@" + "1" * 201): False,
        names.JOB_UNIT: False,
        names.SERVICE_UNIT: False,
        names.JOB_UNIT.replace("@.service", "@job-1.scope"): False,
        names.JOB_UNIT.replace("@", "@1/2"): False,
        names.JOB_UNIT.replace("@", "@x@y"): False,
        names.JOB_UNIT.replace("@", "@1 2"): False,
        names.JOB_UNIT.replace("@", "@1\n"): False,
        "x" + UNIT_A: False,
    }
    assert {unit: service.instance(unit) for unit in units} == units


def test_a_redeem_s_control_group_is_the_unit_s_under_the_jobs_slice_as_the_system_manager_makes_it() -> None:
    groups = {
        GROUP_A: True,
        f"/{names.JOBS_SLICE}/{UNIT_A}": False,
        f"/x.slice/{names.JOBS_SLICE}/{UNIT_A}": False,
        f"/aw.slice/aw-x.slice/{names.JOBS_SLICE}/{UNIT_A}": False,
        f"/user.slice/user-990.slice/user@990.service/app.slice/{UNIT_A}": False,
        f"/user.slice/user-990.slice/user@990.service/aw.slice/{names.JOBS_SLICE}/{UNIT_A}": False,
        f"{GROUP_A}/{UNIT_A}": False,
        f"{GROUP_A}/": False,
        f"/aw/{names.JOBS_SLICE}/{UNIT_A}": False,
        GROUP_A[1:]: False,
        _group("job-2"): False,
    }
    assert {group: service.in_jobs_slice(group, UNIT_A) for group in groups} == groups
    assert service.in_jobs_slice(None, UNIT_A) is False


def _vault_named(path: str) -> list[str]:
    """What of the fleet's vault a module of keys/ names: sealed's attributes, vaultkey, the vault key's variable."""
    found: set[str] = set()
    for node in ast.walk(ast.parse((Path(service.__file__).parent / path).read_text())):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "sealed":
            found.add(f"sealed.{node.attr}")
        elif isinstance(node, ast.alias) and "vaultkey" in node.name:
            found.add("vaultkey")
        elif isinstance(node, ast.Name) and node.id == "vaultkey":
            found.add("vaultkey")
        elif isinstance(node, ast.Constant) and node.value == vaultkey.VARIABLE:
            found.add(vaultkey.VARIABLE)
    return sorted(found)


@pytest.mark.anyio
@pytest.mark.usefixtures("quick")
async def test_the_store_keeps_a_key_of_its_own_never_the_vault_s_and_never_says_its_recipient(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    names = ["sealed.Excessive", "sealed.Identity", "sealed.age", "sealed.by_passphrase"]
    assert [_vault_named("store.py"), _vault_named("service.py")] == [names, []]
    vault = sealed.age().x25519.Identity.generate()
    (tmp_path / "vault.key").write_text(f"{vault}\n")
    (tmp_path / "vault.key").chmod(0o600)
    monkeypatch.setenv(vaultkey.VARIABLE, str(tmp_path / "vault.key"))
    folder = tmp_path / "keys"
    kinds = {**service.GRANTS, "test.export": Allowed(frozenset({"probe_key"}), export=True)}
    holder = _holder(folder, kinds=kinds)
    said = [await _call(holder, ROOT, "slot.add", slot="passphrase", secret=PASSPHRASE)]
    held = holder.store
    assert held is not None and held.recipient != str(vault.to_public())
    await _ok(holder, SERVICE, "secret.approved", device="laptop", name="github_token")
    said.append(await _call(holder, BRIDGE, "secret.put", name="github_token", value=CODE))
    _kept(holder, {"probe_key": PROBE})
    said.append(await _call(holder, BRIDGE, "input.put", job_id="job-1", name="code", value=CODE))
    said += [await _call(holder, SERVICE, method) for method in ("status", "lock")]
    said.append(await _call(holder, SERVICE, "unlock", slot="passphrase", secret=PASSPHRASE))
    job = await _redeemed(holder, kind="test.export")
    asked: list[tuple[str, dict[str, object]]] = [
        ("store.export", {}),
        ("secret.get", {"name": "probe_key"}),
        ("input.take", {"name": "code"}),
    ]
    for method, params in asked:
        said.append(await _call(holder, job, method, **params))
    holder.end(job)
    assert [reply.keys() for reply in said] == [{"result"}] * 9
    printed = capsys.readouterr()
    text = json.dumps(said) + (folder / service.LOG).read_text() + printed.out + printed.err + caplog.text
    assert [half for half in (held.recipient, str(vault.to_public()), str(vault)) if half in text] == []
    kept = (folder / store.FILE).read_text()
    assert held.recipient in kept and str(vault.to_public()) not in kept and str(vault) not in kept


@pytest.mark.anyio
async def test_a_bridge_s_verbs_are_its_device_s_kind_s_and_none_before_its_attach(tmp_path: Path) -> None:
    holder = _unsealed(tmp_path / "keys")
    devices = {name: Peer(102, Role.BRIDGE, device=name) for name in (*DEVICES, "nobody")}
    admitted = {name: sorted(holder.methods(peer)) for name, peer in devices.items()}
    assert admitted == {
        "laptop": ["input.put", "rekey", "secret.put", "unlock"],
        "phone": ["input.put"],
        "pad": [],
        "gone": [],
        "nobody": [],
    }
    assert holder.methods(Peer(102, Role.BRIDGE)) == frozenset()
    for name in ("phone", "pad", "gone"):
        for method, params in (("secret.put", {"name": "probe_key", "value": PROBE}), ("unlock", {})):
            assert _code(await _call(holder, devices[name], method, **params)) == "method.not_admitted", name
    assert await _ok(holder, devices["phone"], "input.put", job_id="job-1", name="code", value=CODE) == {}
    lines = {
        "laptop": True,
        "phone": True,
        "gone": False,
        "nobody": False,
    }
    attached = {}
    for name in lines:
        peer = Peer(102, Role.BRIDGE)
        attached[name] = holder.attach(_attach(name), peer) and peer.device == name
    assert attached == lines
    stray = Peer(102, Role.BRIDGE)
    request = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "unlock", "params": {}}).encode() + b"\n"
    assert [holder.attach(line, stray) for line in (_attach("laptop", "api"), request)] == [False, False]
    assert stray.device is None
    revoked = [{"device": "laptop", "kind": "computer", "revoked": True}]
    assert await _ok(holder, SERVICE, "devices.set", devices=revoked) == {}
    assert holder.methods(devices["laptop"]) == frozenset()
    assert holder.devices == {"laptop": Device(Kind.COMPUTER, True)}
    assert holder.store is not None and holder.store.names() == {}


class Closing:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True

    def is_closing(self) -> bool:
        return self.closed


@pytest.mark.anyio
async def test_a_revoke_or_a_device_left_out_closes_its_attached_connections(tmp_path: Path) -> None:
    holder = _unsealed(tmp_path / "keys")
    held = [Peer(102, Role.BRIDGE, connection=Closing()) for _ in range(3)]
    for peer, name in zip(held, ("laptop", "laptop", "phone"), strict=True):
        assert holder.attach(_attach(name), peer)
    assert await _ok(holder, SERVICE, "device.revoke", device="laptop") == {}
    assert [isinstance(peer.connection, Closing) and peer.connection.closed for peer in held] == [True, True, False]
    assert not holder.attach(_attach("laptop"), Peer(102, Role.BRIDGE))
    assert await _ok(holder, SERVICE, "devices.set", devices=[]) == {}
    assert [isinstance(peer.connection, Closing) and peer.connection.closed for peer in held] == [True, True, True]
    assert holder.attached == {}


@pytest.mark.anyio
async def test_a_bridge_attaches_on_its_first_line_unanswered_and_nothing_is_read_before_it(tmp_path: Path) -> None:
    holder = Holder({ME: Role.BRIDGE}, tmp_path / "keys")
    holder.store = store.Store.create(tmp_path / "keys", {})
    holder.devices = dict(DEVICES)
    await _ok(holder, SERVICE, "secret.approved", device="laptop", name="github_token")
    async with _listening(holder) as path:
        reader, writer = await asyncio.open_unix_connection(path)
        writer.write(_attach("laptop"))
        assert await _line(reader, writer, "secret.put", name="github_token", value=CODE) == {"version": 1}
        unattached, stray = await asyncio.open_unix_connection(path)
        stray.write(json.dumps({"jsonrpc": "2.0", "id": 7, "method": "status", "params": {}}).encode() + b"\n")
        assert await asyncio.wait_for(unattached.read(), 10) == b""
        stray.close()
        assert await _ok(holder, SERVICE, "device.revoke", device="laptop") == {}
        assert await asyncio.wait_for(reader.read(), 10) == b""
        assert holder.attached == {}
        writer.close()


@pytest.mark.anyio
@pytest.mark.usefixtures("quick")
async def test_an_unlock_that_finds_the_recipient_changed_says_so_and_counts_nothing(tmp_path: Path) -> None:
    folder, faults = tmp_path / "keys", []
    await _ok(_holder(folder), ROOT, "slot.add", slot="passphrase", secret=PASSPHRASE)
    swapper = sealed.age().x25519.Identity.generate()
    document = json.loads((folder / store.FILE).read_text())
    (folder / store.FILE).write_text(json.dumps({**document, "recipient": str(swapper.to_public())}))
    holder = _holder(folder, fault=lambda method, error: faults.append((method, type(error))))
    await _ok(holder, SERVICE, "secret.approved", device="laptop", name="github_token")
    assert await _ok(holder, BRIDGE, "secret.put", name="github_token", value=CODE) == {"version": 1}
    assert holder.store is not None
    opened = json.loads(sealed.age().decrypt(holder.store.kept["github_token"].age.encode(), [swapper]))
    assert opened["value"] == CODE
    reply = await _call(holder, SERVICE, "unlock", slot="passphrase", secret=PASSPHRASE)
    assert _code(reply) == "internal" and faults == [("unlock", store.Unreadable)]
    assert holder.store.sealed and not (folder / service.ATTEMPTS).exists()


class _Measured:
    """pyrage, its passphrase's decrypts counted and the first `refused` of them refused as age refuses a work factor
    past what it measures the computer opens, which load brings about (review 686's probe P3)."""

    def __init__(self, refused: int = 0) -> None:
        self.real, self.calls, self.refused = sealed.age(), 0, refused
        self.passphrase = types.SimpleNamespace(decrypt=self._decrypt)

    def __getattr__(self, name: str) -> object:
        return getattr(self.real, name)

    def _decrypt(self, data: bytes, passphrase: str) -> bytes:
        self.calls += 1
        if self.calls <= self.refused:
            raise self.real.DecryptError("Excessive work parameter for passphrase.")
        return self.real.passphrase.decrypt(data, passphrase)


@pytest.mark.anyio
async def test_an_unlock_age_refuses_for_its_work_factor_is_tried_again_said_busy_and_never_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """age refuses at once, before it tries the passphrase, a slot whose scrypt work factor is past what it measures the
    computer opens at that moment, which load brings about: tried again, then said as busy and never counted, where a
    wrong passphrase is still counted as wrong, and a try refused so then opened opens. The refusal is forced by a
    factor no computer opens (2^40), never by load (review 686's L-2)."""
    monkeypatch.setattr(sealed, "PAUSE", 0)
    folder, clock = tmp_path / "keys", Clock()
    await _ok(_holder(folder, clock=clock), ROOT, "slot.add", slot="passphrase", secret=PASSPHRASE)
    path = folder / store.FILE
    document = json.loads(path.read_text())
    head, stanza, rest = base64.b64decode(document["slots"]["passphrase"]).split(b"\n", 2)
    slower = base64.b64encode(b"\n".join((head, stanza.rpartition(b" ")[0] + b" 40", rest))).decode()
    path.write_text(json.dumps({**document, "slots": {"passphrase": slower}}))
    measured = _Measured()
    monkeypatch.setattr(sealed, "age", lambda: measured)
    holder = _holder(folder, clock=clock)
    assert _code(await _call(holder, SERVICE, "unlock", slot="passphrase", secret=PASSPHRASE)) == "unlock.busy"
    assert measured.calls == sealed.TRIES and holder.store is not None and holder.store.sealed
    assert not (folder / service.ATTEMPTS).exists()
    path.write_text(json.dumps(document))
    holder = _holder(folder, clock=clock)
    assert _code(await _call(holder, SERVICE, "unlock", slot="passphrase", secret=OTHER_PASSPHRASE)) == (
        "unlock.refused"
    )
    assert json.loads((folder / service.ATTEMPTS).read_text())["passphrase"][0] == 1
    clock.now += 1
    measured.calls, measured.refused = 0, 1
    assert await _ok(holder, SERVICE, "unlock", slot="passphrase", secret=PASSPHRASE) == {"sealed": False}
    assert measured.calls == 2 and json.loads((folder / service.ATTEMPTS).read_text()) == {}


@pytest.mark.anyio
async def test_a_put_that_would_take_the_store_past_its_most_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(store, "MOST", 8192)
    folder = tmp_path / "keys"
    every = Allowed(frozenset(), put=frozenset({store.AUDIT_TOKEN}), every_host=True)
    holder = _unsealed(folder, kinds={**service.GRANTS, "test.every": every})
    job = await _redeemed(holder, "job-1", "test.every")
    codes, unchanged = [], []
    for number in range(40):
        before = (folder / store.FILE).read_bytes()
        reply = await _call(holder, job, "secret.put", name=f"audit_token@lab{number}", value=AUDIT)
        codes.append("ok" if "result" in reply else _code(reply))
        unchanged.append((folder / store.FILE).read_bytes() == before)
        assert len((folder / store.FILE).read_bytes()) <= 8192
    assert set(codes) == {"ok", "store.full"} and codes[:3] == ["ok"] * 3
    assert unchanged == [code == "store.full" for code in codes]
    loaded = store.Store.load(folder)
    assert loaded is not None and len(loaded.names()) == codes.count("ok")


@pytest.mark.anyio
@pytest.mark.usefixtures("quick")
async def test_unlocks_asked_at_once_try_one_and_the_rest_wait(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = tmp_path / "keys"
    await _ok(_holder(folder), ROOT, "slot.add", slot="passphrase", secret=PASSPHRASE)
    holder, tried = _holder(folder, clock=Clock()), []
    stand_in = store._unwrapped

    def slow(wrapped: str, secret: Secret) -> object:
        tried.append(secret)
        time.sleep(0.05)
        return stand_in(wrapped, secret)

    monkeypatch.setattr(store, "_unwrapped", slow)
    asked = [_call(holder, BRIDGE, "unlock", slot="passphrase", secret=OTHER_PASSPHRASE) for _ in range(5)]
    codes = sorted(str(_code(reply)) for reply in await asyncio.gather(*asked))
    assert codes == ["unlock.refused"] + ["unlock.wait"] * 4 and len(tried) == 1


@pytest.mark.anyio
@pytest.mark.usefixtures("quick")
async def test_a_count_of_wrong_unlocks_of_no_form_is_the_longest_wait(tmp_path: Path) -> None:
    folder, clock = tmp_path / "keys", Clock()
    await _ok(_holder(folder, clock=clock), ROOT, "slot.add", slot="passphrase", secret=PASSPHRASE)
    written = [
        '{"passphrase": [1, NaN]}',
        '{"passphrase": [1, "1e99"]}',
        '{"passphrase": [1, 1e99]}',
        '{"passphrase": [true, 0]}',
        '{"passphrase": [1.5, 0]}',
        "not json",
    ]
    waits = []
    for text in written:
        (folder / service.ATTEMPTS).write_text(text)
        reply = await _call(_holder(folder, clock=clock), SERVICE, "unlock", slot="passphrase", secret=PASSPHRASE)
        error = reply["error"]
        assert isinstance(error, dict)
        waits.append(error["data"].get("seconds"))
    assert waits == [str(service.CEILING)] * len(written)
    clock.now += service.CEILING
    assert await _ok(_holder(folder, clock=clock), SERVICE, "unlock", slot="passphrase", secret=PASSPHRASE) == {
        "sealed": False
    }


@pytest.mark.anyio
async def test_no_value_is_released_where_the_release_log_is_a_link_or_open_to_others(tmp_path: Path) -> None:
    folder, faults = tmp_path / "keys", []
    holder = _unsealed(folder, fault=lambda method, error: faults.append(method))
    _kept(holder, {"probe_key": PROBE})
    job = await _redeemed(holder)
    log = folder / service.LOG
    log.rename(tmp_path / "elsewhere")
    log.symlink_to(tmp_path / "elsewhere")
    linked = await _call(holder, job, "secret.get", name="probe_key")
    log.unlink()
    log.write_text("")
    log.chmod(0o644)
    shared = await _call(holder, job, "secret.get", name="probe_key")
    assert [_code(linked), _code(shared)] == ["internal", "internal"]
    assert PROBE not in json.dumps([linked, shared]) and faults == ["secret.get"] * 4
    log.chmod(0o600)
    assert await _ok(holder, job, "secret.get", name="probe_key") == {"value": PROBE, "version": 1}


@pytest.mark.anyio
async def test_a_grant_opens_for_the_unit_a_socket_named_and_is_redeemed_from_it_alone(tmp_path: Path) -> None:
    holder = _unsealed(tmp_path / "keys")
    opened = {"job_id": "job-1", "kind": names.READ_STATUS, "target": "lab", "unit": SOCKET_UNIT}
    grant = (await _ok(holder, SERVICE, "grant.open", **opened))["grant"]
    group = f"/aw.slice/{names.JOBS_SLICE}/{SOCKET_UNIT}"
    assert _code(await _call(holder, _job(GROUP_A), "grant.redeem", grant=grant)) == "grant.unit"
    assert await _ok(holder, _job(group), "grant.redeem", grant=grant) == {
        "job_id": "job-1",
        "kind": names.READ_STATUS,
        "target": "lab",
    }


@pytest.mark.anyio
@pytest.mark.parametrize("ending", ["device.revoke", "devices.set", "grant.close"])
async def test_a_put_or_an_unlock_waiting_on_the_store_lands_nothing_after_its_peer_is_revoked(
    tmp_path: Path, ending: str
) -> None:
    granted = Allowed(frozenset({store.AUDIT_TOKEN}), put=frozenset({store.AUDIT_TOKEN}))
    holder = _unsealed(tmp_path / "keys", kinds={**service.GRANTS, "test.put": granted})
    grant = await _opened(holder, "job-1", "test.put")
    job = _job(GROUP_A)
    await _ok(holder, job, "grant.redeem", grant=grant)
    await _ok(holder, SERVICE, "secret.approved", device="laptop", name="github_token")
    peer, name = (job, "audit_token@lab") if ending == "grant.close" else (BRIDGE, "github_token")
    ends = {
        "device.revoke": {"device": "laptop"},
        "devices.set": {"devices": []},
        "grant.close": {"grant": grant},
    }
    async with holder._serial():
        waiting = [asyncio.ensure_future(_call(holder, peer, "secret.put", name=name, value=AUDIT))]
        if peer is BRIDGE:
            unlock = _call(holder, peer, "unlock", slot="passphrase", secret=PASSPHRASE)
            waiting.append(asyncio.ensure_future(unlock))
        for _ in range(5):
            await asyncio.sleep(0)
        assert not any(task.done() for task in waiting)
        assert await _ok(holder, SERVICE, ending, **ends[ending]) == {}
    codes = [_code(reply) for reply in await asyncio.gather(*waiting)]
    assert codes == ["method.not_admitted"] * len(waiting)
    assert holder.store is not None and holder.store.names() == {}


@pytest.mark.anyio
@pytest.mark.usefixtures("quick")
@pytest.mark.parametrize("ending", ["device.revoke", "devices.set"])
async def test_an_unlock_whose_device_is_revoked_while_its_passphrase_opens_leaves_the_store_sealed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ending: str
) -> None:
    import threading

    folder = tmp_path / "keys"
    await _ok(_holder(folder), ROOT, "slot.add", slot="passphrase", secret=PASSPHRASE)
    holder = _holder(folder)
    started, go = threading.Event(), threading.Event()
    stand_in = store._unwrapped

    def held_open(wrapped: str, secret: Secret) -> object:
        started.set()
        go.wait(10)
        return stand_in(wrapped, secret)

    monkeypatch.setattr(store, "_unwrapped", held_open)
    unlock = asyncio.ensure_future(_call(holder, BRIDGE, "unlock", slot="passphrase", secret=PASSPHRASE))
    assert await asyncio.to_thread(started.wait, 10)
    ends = {"device.revoke": {"device": "laptop"}, "devices.set": {"devices": []}}
    assert await _ok(holder, SERVICE, ending, **ends[ending]) == {}
    go.set()
    assert _code(await unlock) == "method.not_admitted"
    assert holder.store is not None and holder.store.sealed
    assert await _ok(holder, SERVICE, "status") == {
        "made": True,
        "sealed": True,
        "secrets": {},
        "slots": ["passphrase"],
        "refused": [],
        "grants": 0,
        "exported": store.handed(holder.store.exported(), {}),
        "identity": holder.store.named(),
        "rekey": False,
    }


@pytest.mark.anyio
async def test_an_export_s_grant_is_told_each_vm_s_public_host_key_filed_beside_the_store(tmp_path: Path) -> None:
    """Card L62: store.export answers, beside the store's document, the public host key filed under each VM's identity
    (relay.filed_keys), so that the export carries the keys of the VMs the controller made; a line under no VM's
    identity, an adopted machine's listed one among them (card L99), a comment and an identity with two keys are left
    out; a holder with no agent loaded answers none."""
    from test_control_backup import host_key

    from claude_vm.control.keys.relay import Agent

    known = tmp_path / "known_hosts"
    one, two = host_key(1), host_key(2)
    known.write_text(
        f"{FILED_A} {one}\n# {FILED_B} {one}\nlab {two}\n{LISTED} {two}\n{FILED_B} {one}\n{FILED_B} {two}\n"
    )
    holder = _unsealed(tmp_path / "keys", agent=Agent(known, tmp_path / "agent"))
    peer = await _redeemed(holder, kind=names.EXPORT_BACKUP)
    said = await _ok(holder, peer, "store.export")
    assert said == {"store": holder.store.exported(), "hosts": {FILED_A: one}}  # type: ignore[union-attr]
    alone = _unsealed(tmp_path / "alone")
    assert (await _ok(alone, await _redeemed(alone, kind=names.EXPORT_BACKUP), "store.export"))["hosts"] == {}


@pytest.mark.anyio
async def test_a_controller_holding_an_adopted_machine_s_host_key_makes_its_export_and_its_hand_back(
    tmp_path: Path,
) -> None:
    """Card L99 (review 734's H1): a key holder filing a VM's host key and an adopted machine's (L20f's proof) answers
    the export job (the scheduled one, which control sync collects) and the retire's hand-back, each made and read by
    the base's reader with the VM's key alone, and the hold's digest is the hand-back's."""
    from test_control_backup import Ctx, _acted, host_key
    from test_control_saves import _channel, _header

    from claude_vm.control.client import saves as collecting
    from claude_vm.control.job import backup as exporting
    from claude_vm.control.job import main as job_main
    from claude_vm.control.keys.relay import Agent
    from claude_vm.control.service import backup as backups
    from claude_vm.control.service import store as kept_store
    from claude_vm.fleet import export

    class Asked:
        def __init__(self, peer: Peer) -> None:
            self.peer = peer

        async def ask(self, method: str, params: dict[str, object]) -> dict[str, object]:
            return await _ok(holder, self.peer, method, **params)

    class Granted(Ctx):
        exported = job_main.Context.exported
        wrapped = job_main.Context.wrapped

    known = tmp_path / "known_hosts"
    known.write_text(f"{FILED_A} {host_key(1)}\n{LISTED} {host_key(2)}\n")
    holder = _unsealed(tmp_path / "keys", agent=Agent(known, tmp_path / "agent"))
    laptop = sealed.age().x25519.Identity.generate()
    recipient = str(laptop.to_public())
    assert await _ok(holder, ROOT, "computer.keep", device="laptop", recipient=recipient) == {"kept": True}
    opened = await _ok(
        holder, SERVICE, "grant.open", job_id="job-2", kind=names.RETIRE_HANDED, target="laptop", unit=_unit("job-2")
    )
    handing = _job(_group("job-2"))
    await _ok(holder, handing, "grant.redeem", grant=opened["grant"])
    made: dict[str, bytes] = {}
    async with await kept_store.Store.open(tmp_path / "store.sqlite") as kept:
        trail = await _acted(kept, 1, tmp_path / "no-journal")
        for job, peer, work in (
            ("5e1d0c2b3a4f6e7d", await _redeemed(holder, "job-1", names.EXPORT_BACKUP), exporting.work),
            ("6f2e1d0c3b4a5f6e", handing, exporting.handed_back),
        ):
            folder = tmp_path / "jobs" / job
            folder.mkdir(parents=True)
            ctx = Granted(folder, recipient)
            ctx._job.granted = lambda peer=peer: Asked(peer)
            await backups.Backups(kept, lambda: None, None, trail.act).handed(folder)  # type: ignore[arg-type]
            assert await work(ctx) == "succeeded"  # type: ignore[arg-type]
            made[job] = (folder / exporting.SEALED).read_bytes()
        await trail.aclose()
    save = "5e1d0c2b3a4f6e7d-1"
    collected, _ = collecting.exported(
        save, tmp_path / "exports", laptop, _channel(_header(made["5e1d0c2b3a4f6e7d"], save=save), tmp_path)
    )
    synced = export.read(collected.read_bytes(), [Secret(str(laptop))], lambda: None)
    handed = export.read(made["6f2e1d0c3b4a5f6e"], [Secret(str(laptop))], lambda: None)
    assert export.vm_host_keys(synced) == export.vm_host_keys(handed) == {FILED_A: host_key(1)}
    assert export.KEYS_IDENTITY in handed and export.KEYS_IDENTITY not in synced
    digest = store.handed(handed[export.KEYS_STORE], export.vm_host_keys(handed))
    assert (await _ok(holder, SERVICE, "status"))["exported"] == digest


@pytest.mark.anyio
async def test_the_hold_s_digest_is_the_hand_back_s_and_changes_with_a_host_key_filed_after_it(tmp_path: Path) -> None:
    """Review 673's M2: status's exported, the digest the retire's hold answers, is the digest of the store's document
    and the host keys filed beside it, the same an export's archive gives (KEYS_STORE and VM_HOST_KEYS read back); a
    VM a drained job made after the export, its key filed then, changes it, so the retire exports again. A known-hosts
    file that cannot be read gives no digest, the status answered all the same (review 681's L1)."""
    from test_control_backup import host_key

    from claude_vm.control.job import backup
    from claude_vm.control.keys.relay import Agent
    from claude_vm.fleet import export

    known = tmp_path / "known_hosts"
    known.write_text(f"{FILED_A} {host_key(1)}\n")
    holder = _unsealed(tmp_path / "keys", agent=Agent(known, tmp_path / "agent"))
    said = await _ok(holder, await _redeemed(holder, kind=names.EXPORT_BACKUP), "store.export")
    members = export._members(backup.archive(export.packed(b"s" * 64), said["store"], {"seq": 0}, 0.0, said["hosts"]))
    before = (await _ok(holder, SERVICE, "status"))["exported"]
    with known.open("a") as filed:
        filed.write(f"{FILED_B} {host_key(2)}\n")
    after = (await _ok(holder, SERVICE, "status"))["exported"]
    assert before == store.handed(members[export.KEYS_STORE], export.vm_host_keys(members))
    assert after != before and before != store.digest(said["store"])
    known.rename(tmp_path / "kept_hosts")
    known.symlink_to(tmp_path / "kept_hosts")
    linked = await _ok(holder, SERVICE, "status")
    assert linked["exported"] is None and linked["made"] is True
