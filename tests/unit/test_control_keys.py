"""The key holder, lib/claude_vm/control/keys/service.py and its store, keys/store.py (docs/architecture/engine.md
§16.11).

One process holds the sealed store behind its socket and tells its callers apart by the peer's account. The service and
the bridge may unlock, put a secret and put an input, and never get a value back; the service alone may ask the state,
lock, and open a grant for one job, of a kind and a target. A job, under the job's own account and from its own unit
(the control group read from its pid as the connection is accepted), redeems its grant once on a connection of its own,
and on it gets only the names its kind and target allow and takes an input once; the grant ends with that connection,
and what was left on the shelf for its job is dropped. Root adds and removes slots and re-keys. A put seals the value to
the store's recipient, kept in clear, so it works while sealed. Every release, and every refusal on a grant, is a line
of the release log, which never holds a value. Wrong unlocks are counted per slot in a file, each doubling the wait from
one second to a ceiling, so a restart keeps the wait. The peers are given in this process (Peer), and through a real
socket the test is its own peer, its unit given by a stand-in for the control group.
"""

from __future__ import annotations

import ast
import asyncio
import base64
import contextlib
import dataclasses
import hashlib
import json
import os
import socket
import tempfile
from collections.abc import AsyncIterator, Mapping
from pathlib import Path
from types import MappingProxyType

import pytest

from claude_vm.control import names
from claude_vm.control.keys import service, store
from claude_vm.control.keys.service import Allowed, Holder, Peer
from claude_vm.control.names import Role
from claude_vm.control.service import api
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
UNIT_A = names.JOB_UNIT.replace("@", "@1-4242-990")
UNIT_B = names.JOB_UNIT.replace("@", "@2-4242-990")
UNIT_C = names.JOB_UNIT.replace("@", "@3-4242-990")
SERVICE = Peer(101, Role.SERVICE)
BRIDGE = Peer(102, Role.BRIDGE)
ROOT = Peer(0, Role.ROOT)
TABLE = {
    "service": ["grant.open", "input.put", "lock", "secret.put", "status", "unlock"],
    "bridge": ["input.put", "secret.put", "unlock"],
    "job": ["grant.redeem"],
    "root": ["rekey", "slot.add", "slot.remove"],
    "on a grant": ["input.take", "secret.get", "secret.put", "sign.jwt", "store.export"],
}
GRANTS = {
    "status.read": {"get": ["audit_token", "probe_key"], "put": [], "sign": [], "export": False, "every_host": True}
}
LOG_MEMBERS = {"time", "grant", "job_id", "kind", "name", "version", "verb"}


class Clock:
    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each slot wrapped by a stand-in for age's passphrase (its scrypt takes seconds): the identity and a digest of the
    secret, so the count of wrong unlocks is tested at no scrypt's cost; the real wrap is the first test's."""

    def wrapped(identity: object, secret: Secret) -> str:
        return json.dumps([str(identity), hashlib.sha256(secret.reveal().encode()).hexdigest()])

    def unwrapped(wrapped: str, secret: Secret) -> object:
        identity, digest = json.loads(wrapped)
        if digest != hashlib.sha256(secret.reveal().encode()).hexdigest():
            return None
        return sealed.age().x25519.Identity.from_str(identity)

    monkeypatch.setattr(store, "_wrapped", wrapped)
    monkeypatch.setattr(store, "_unwrapped", unwrapped)


def _job(unit: str | None = UNIT_A) -> Peer:
    return Peer(103, Role.JOB, unit)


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


def _unsealed(folder: Path, **given: object) -> Holder:
    """A holder whose store is made in folder with no slot: unsealed, at no passphrase's cost."""
    holder = Holder({}, folder, **given)
    holder.store = store.Store.create(folder, {})
    return holder


async def _redeemed(holder: Holder, job_id: str = "job-1", kind: str = names.READ_STATUS, unit: str = UNIT_A) -> Peer:
    grant = (await _ok(holder, SERVICE, "grant.open", job_id=job_id, kind=kind, target="lab"))["grant"]
    peer = _job(unit)
    await _ok(holder, peer, "grant.redeem", grant=grant)
    return peer


def _log(folder: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in (folder / service.LOG).read_text().splitlines()]


def _flat(allowed: Allowed) -> dict[str, object]:
    given = dataclasses.asdict(allowed)
    return {key: sorted(value) if isinstance(value, frozenset) else value for key, value in given.items()}


def test_the_table_of_verbs_by_peer_is_this_literal() -> None:
    flat = {str(role): sorted(methods) for role, methods in service.METHODS.items()}
    flat["on a grant"] = sorted(service.GRANTED)
    assert flat == TABLE
    assert {kind: _flat(allowed) for kind, allowed in service.GRANTS.items()} == GRANTS
    assert set(service.METHODS) == set(service.KEY_ROLES)
    assert set(service.PARAMS) == set().union(*service.METHODS.values(), service.GRANTED)


@pytest.mark.anyio
async def test_a_secret_put_while_sealed_is_got_after_the_unlock(tmp_path: Path) -> None:
    folder = tmp_path / "keys"
    assert await _ok(Holder({}, folder), ROOT, "slot.add", slot="passphrase", secret=PASSPHRASE) == {}
    holder = Holder({}, folder)
    sealed = {"made": True, "sealed": True, "secrets": {}, "slots": ["passphrase"], "grants": 0}
    assert await _ok(holder, SERVICE, "status") == sealed
    assert await _ok(holder, BRIDGE, "secret.put", name="audit_token@lab", value=AUDIT) == {"version": 1}
    assert await _ok(holder, SERVICE, "secret.put", name="probe_key", value=PROBE) == {"version": 1}
    job = await _redeemed(holder)
    assert _code(await _call(holder, job, "secret.get", name="audit_token@lab")) == "store.sealed"
    assert await _ok(holder, SERVICE, "unlock", slot="passphrase", secret=PASSPHRASE) == {"sealed": False}
    assert await _ok(holder, job, "secret.get", name="audit_token@lab") == {"value": AUDIT, "version": 1}
    assert await _ok(holder, job, "secret.get", name="probe_key") == {"value": PROBE, "version": 1}
    written = (folder / store.FILE).read_text()
    assert not [canned for canned in CANNED if canned in written]


@pytest.mark.anyio
async def test_the_service_and_the_bridge_can_neither_get_nor_redeem(tmp_path: Path) -> None:
    holder = _unsealed(tmp_path / "keys")
    await _ok(holder, SERVICE, "secret.put", name="probe_key", value=PROBE)
    grant = (await _ok(holder, SERVICE, "grant.open", job_id="job-1", kind=names.READ_STATUS, target="lab"))["grant"]
    for peer in (SERVICE, BRIDGE, ROOT, Peer(ME, None), _job()):
        for method, params in (("secret.get", {"name": "probe_key"}), ("input.take", {"name": "code"})):
            assert _code(await _call(holder, peer, method, **params)) == "method.not_admitted", (peer, method)
        if peer.role is not Role.JOB:
            assert _code(await _call(holder, peer, "grant.redeem", grant=grant)) == "method.not_admitted", peer
    job = _job()
    await _ok(holder, job, "grant.redeem", grant=grant)
    assert await _ok(holder, job, "secret.get", name="probe_key") == {"value": PROBE, "version": 1}


@pytest.mark.anyio
async def test_a_redeem_outside_the_job_s_own_unit_or_a_second_redeem_of_one_grant_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "keys"
    holder = _unsealed(folder)
    one = (await _ok(holder, SERVICE, "grant.open", job_id="job-1", kind=names.READ_STATUS, target="lab"))["grant"]
    two = (await _ok(holder, SERVICE, "grant.open", job_id="job-2", kind=names.READ_STATUS, target="lab"))["grant"]
    await _ok(holder, _job(UNIT_B), "grant.redeem", grant=two)
    assert _code(await _call(holder, _job(UNIT_B), "grant.redeem", grant=one)) == "grant.unit"
    for unit in (None, "ssh.service", names.JOB_UNIT, names.SERVICE_UNIT, "user@990.service", UNIT_A + ".d"):
        assert _code(await _call(holder, _job(unit), "grant.redeem", grant=one)) == "grant.unit", unit
    first = _job(UNIT_A)
    assert await _ok(holder, first, "grant.redeem", grant=one) == {
        "job_id": "job-1",
        "kind": names.READ_STATUS,
        "target": "lab",
    }
    assert _code(await _call(holder, _job(UNIT_C), "grant.redeem", grant=one)) == "grant.unknown"
    assert _code(await _call(holder, first, "grant.redeem", grant=one)) == "method.not_admitted"
    holder.end(first)
    assert _code(await _call(holder, _job(UNIT_A), "grant.redeem", grant=one)) == "grant.unknown"
    lines = [(line["job_id"], line["verb"], line.get("refused")) for line in _log(folder)]
    assert lines == [
        ("job-1", "grant.open", None),
        ("job-2", "grant.open", None),
        ("job-2", "grant.redeem", None),
        *[("job-1", "grant.redeem", "grant.unit")] * 7,
        ("job-1", "grant.redeem", None),
        ("job-1", "grant.redeem", "grant.unknown"),
        ("job-1", "grant.close", None),
    ]


@pytest.mark.anyio
async def test_a_name_outside_the_grant_s_kind_and_target_is_refused_and_logged(tmp_path: Path) -> None:
    folder = tmp_path / "keys"
    one_host = Allowed(frozenset({store.AUDIT_TOKEN}))
    holder = _unsealed(folder, kinds={**service.GRANTS, "test.one_host": one_host})
    for name, value in (("token@lab", HOST_UUID), ("audit_token@lab", AUDIT), ("audit_token@lab2", OTHER_AUDIT)):
        await _ok(holder, SERVICE, "secret.put", name=name, value=value)
    reader = await _redeemed(holder)
    assert await _ok(holder, reader, "secret.get", name="audit_token@lab2") == {"value": OTHER_AUDIT, "version": 1}
    refusals = [
        ("secret.get", {"name": "token@lab"}, "grant.refused"),
        ("secret.get", {"name": "vm_password"}, "grant.refused"),
        ("secret.get", {"name": "no_such_secret"}, "secret.unknown"),
        ("secret.put", {"name": "probe_key", "value": PROBE}, "grant.refused"),
        ("sign.jwt", {"name": "probe_key", "issuer": "1"}, "grant.refused"),
        ("store.export", {}, "grant.refused"),
    ]
    for method, params, code in refusals:
        assert _code(await _call(holder, reader, method, **params)) == code, method
    narrow = await _redeemed(holder, "job-2", "test.one_host", UNIT_B)
    assert await _ok(holder, narrow, "secret.get", name="audit_token@lab") == {"value": AUDIT, "version": 1}
    assert _code(await _call(holder, narrow, "secret.get", name="audit_token@lab2")) == "grant.refused"
    refused = [(line["verb"], line["name"], line["refused"]) for line in _log(folder) if "refused" in line]
    assert refused == [
        ("secret.get", "token@lab", "grant.refused"),
        ("secret.get", "vm_password", "grant.refused"),
        ("secret.get", None, "secret.unknown"),
        ("secret.put", "probe_key", "grant.refused"),
        ("sign.jwt", "probe_key", "grant.refused"),
        ("store.export", None, "grant.refused"),
        ("secret.get", "audit_token@lab2", "grant.refused"),
    ]
    assert await _ok(holder, SERVICE, "secret.put", name="probe_key", value=PROBE) == {"version": 1}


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
            async with await holder.serve(sock):
                yield path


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

    def unit(pid: int) -> str:
        pids.append(pid)
        return UNIT_A

    holder = Holder({ME: Role.JOB}, folder, unit=unit)
    holder.store = store.Store.create(folder, {})
    await _ok(holder, SERVICE, "secret.put", name="probe_key", value=PROBE)
    grant = (await _ok(holder, SERVICE, "grant.open", job_id="job-1", kind=names.READ_STATUS, target="lab"))["grant"]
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
        reader, writer = await asyncio.open_unix_connection(path)
        writer.write(b"x" * (api.LINE_MOST + 1) + b"\n")
        await writer.drain()
        assert _code({"error": json.loads(await asyncio.wait_for(reader.readline(), 10))["error"]}) == (
            "request.too_long"
        )
        assert await asyncio.wait_for(reader.read(), 10) == b""
        writer.close()
    assert _code(await _call(holder, _job(UNIT_A), "grant.redeem", grant=grant)) == "grant.unknown"
    assert [line["verb"] for line in _log(folder)][-1] == "grant.close"


def test_the_wait_doubles_from_one_second_to_its_ceiling() -> None:
    assert [service.delay(failures) for failures in range(1, 13)] == [1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 900, 900]


@pytest.mark.anyio
@pytest.mark.usefixtures("quick")
async def test_five_wrong_passphrases_wait_longer_each_time_and_a_restart_keeps_the_wait(tmp_path: Path) -> None:
    folder, clock = tmp_path / "keys", Clock()
    await _ok(Holder({}, folder, clock=clock), ROOT, "slot.add", slot="passphrase", secret=PASSPHRASE)
    waits = []
    for _ in range(5):
        holder = Holder({}, folder, clock=clock)
        assert _code(await _call(holder, BRIDGE, "unlock", slot="passphrase", secret=OTHER_PASSPHRASE)) == (
            "unlock.refused"
        )
        holder = Holder({}, folder, clock=clock)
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
    holder = Holder({}, folder)
    await _ok(holder, ROOT, "slot.add", slot="passphrase", secret=PASSPHRASE)
    await _ok(holder, SERVICE, "secret.put", name="token@lab", value=HOST_UUID)
    calls = {
        "unlock": {"slot": "passphrase", "secret": PASSPHRASE},
        "secret.put": {"name": "audit_token@lab", "value": AUDIT},
        "input.put": {"job_id": "job-1", "name": "code", "value": CODE},
        "status": {},
        "grant.open": {"job_id": "job-1", "kind": names.READ_STATUS, "target": "lab"},
        "lock": {},
    }
    answered = []
    for peer in (SERVICE, BRIDGE):
        assert peer.role is not None
        for method in sorted(service.METHODS[peer.role], key=list(calls).index):
            reply = await _call(holder, peer, method, **calls[method])
            assert "result" in reply, (peer, method, reply)
            said = json.dumps(reply)
            assert [canned for canned in CANNED if canned in said] == [], (peer, method)
            answered.append((str(peer.role), method))
    assert len(answered) == len(service.METHODS[Role.SERVICE]) + len(service.METHODS[Role.BRIDGE])
    reader = await _redeemed(holder)
    assert await _ok(holder, reader, "secret.get", name="audit_token@lab") == {"value": AUDIT, "version": 2}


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
    await _ok(holder, SERVICE, "secret.put", name="app_key", value=text)
    await _ok(holder, SERVICE, "secret.put", name="audit_token@lab", value=AUDIT)
    await _ok(holder, SERVICE, "input.put", job_id="job-2", name="code", value=CODE)
    reader = await _redeemed(holder)
    await _ok(holder, reader, "secret.get", name="audit_token@lab")
    app = await _redeemed(holder, "job-2", "test.app", UNIT_B)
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
    assert all(line.keys() == LOG_MEMBERS for line in lines)
    assert [canned for canned in (*CANNED, text.splitlines()[1]) if canned in written + exported] == []
    assert os.stat(folder / service.LOG).st_mode & 0o777 == 0o600


@pytest.mark.anyio
@pytest.mark.usefixtures("quick")
async def test_root_adds_and_removes_slots_and_a_rekey_keeps_every_secret(tmp_path: Path) -> None:
    folder, clock = tmp_path / "keys", Clock()
    assert _code(await _call(Holder({}, folder), ROOT, "slot.add", slot="machine", secret=PASSPHRASE)) == "store.none"
    holder = Holder({}, folder, clock=clock)
    await _ok(holder, ROOT, "slot.add", slot="passphrase", secret=PASSPHRASE)
    await _ok(holder, SERVICE, "secret.put", name="token@lab", value=HOST_UUID)
    await _ok(holder, ROOT, "slot.add", slot="machine", secret=OTHER_PASSPHRASE)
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


BAD = [
    (SERVICE, "unlock", {"slot": "passphrase"}, "arguments"),
    (SERVICE, "unlock", {"slot": "passphrase", "secret": HOST_UUID, "more": HOST_UUID}, "arguments"),
    (SERVICE, "unlock", {"slot": "nothing", "secret": HOST_UUID}, "slot.unknown"),
    (BRIDGE, "secret.put", {"name": "token@lab", "value": 1}, "arguments"),
    (BRIDGE, "secret.put", {"name": HOST_UUID, "value": HOST_UUID}, "secret.unknown"),
    (BRIDGE, "secret.put", {"name": "token", "value": HOST_UUID}, "secret.unknown"),
    (BRIDGE, "secret.put", {"name": "audit_token", "value": HOST_UUID}, "secret.unknown"),
    (BRIDGE, "secret.put", {"name": "probe_key@lab", "value": PROBE}, "secret.unknown"),
    (BRIDGE, "secret.put", {"name": "token@lab", "value": HOST_UUID + "x"}, "secret.value"),
    (BRIDGE, "secret.put", {"name": "probe_key", "value": HOST_UUID}, "secret.value"),
    (BRIDGE, "input.put", {"job_id": HOST_UUID + " x", "name": "code", "value": CODE}, "arguments"),
    (BRIDGE, "input.put", {"job_id": "job-1", "name": "code", "value": CODE + " x"}, "arguments"),
    (SERVICE, "grant.open", {"job_id": "job-1", "kind": HOST_UUID, "target": "lab"}, "grant.kind"),
    (SERVICE, "grant.open", {"job_id": "job-1", "kind": names.READ_STATUS, "target": "lab,lab2"}, "arguments"),
    (SERVICE, "grant.open", {"job_id": "job-1", "kind": names.READ_STATUS, "target": HOST_UUID + "\n"}, "arguments"),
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
    assert holder.store is not None and holder.store.names() == {} and holder.shelf == {}


@pytest.mark.anyio
async def test_a_ciphertext_moved_to_another_name_or_version_is_never_released(tmp_path: Path) -> None:
    faults: list[tuple[str, BaseException]] = []
    holder = _unsealed(tmp_path / "keys", fault=lambda method, error: faults.append((method, error)))
    for host, value in (("lab", AUDIT), ("lab2", OTHER_AUDIT)):
        await _ok(holder, SERVICE, "secret.put", name=f"audit_token@{host}", value=value)
    await _ok(holder, SERVICE, "secret.put", name="audit_token@lab", value=AUDIT)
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


@pytest.mark.parametrize(
    ("cgroup", "unit"),
    [
        (f"0::/system.slice/system-x.slice/{UNIT_A}\n", UNIT_A),
        (f"12:pids:/elsewhere\n0::/{names.JOBS_SLICE}/{UNIT_B}\n", UNIT_B),
        ("0::/\n", None),
        ("1:name=systemd:/x.service\n", None),
        (None, None),
    ],
)
def test_a_peer_s_unit_is_the_last_part_of_its_control_group(tmp_path: Path, cgroup: str | None, unit) -> None:
    if cgroup is not None:
        (tmp_path / "77").mkdir()
        (tmp_path / "77" / "cgroup").write_text(cgroup)
    assert service.unit_of(77, tmp_path) == unit


@pytest.mark.parametrize(
    ("unit", "ours"),
    [
        (UNIT_A, True),
        (names.JOB_UNIT, False),
        (names.SERVICE_UNIT, False),
        (names.JOB_UNIT.replace("@.service", "@1.scope"), False),
        ("x" + UNIT_A, False),
        (None, False),
    ],
)
def test_a_job_s_unit_is_an_instance_of_the_job_s_template(unit: str | None, ours: bool) -> None:
    assert service.instance(unit) is ours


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
    assert [_vault_named("store.py"), _vault_named("service.py")] == [["sealed.Identity", "sealed.age"], []]
    vault = sealed.age().x25519.Identity.generate()
    (tmp_path / "vault.key").write_text(f"{vault}\n")
    (tmp_path / "vault.key").chmod(0o600)
    monkeypatch.setenv(vaultkey.VARIABLE, str(tmp_path / "vault.key"))
    folder = tmp_path / "keys"
    kinds = {**service.GRANTS, "test.export": Allowed(frozenset({"probe_key"}), export=True)}
    holder = Holder({}, folder, kinds=kinds)
    said = [await _call(holder, ROOT, "slot.add", slot="passphrase", secret=PASSPHRASE)]
    held = holder.store
    assert held is not None and held.recipient != str(vault.to_public())
    said.append(await _call(holder, BRIDGE, "secret.put", name="probe_key", value=PROBE))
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
