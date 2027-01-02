"""Approvals, lib/claude_vm/control/service/approvals.py (docs/architecture/engine/11-control.md §16.11).

A listed request makes an approval: its ID, the canonical operation's digest (every machine's identity and VMID and the
asking device in it), a nonce and an expiry, its challenge SHA-256(nonce || digest). The service verifies a passkey's
assertion with fido2 against its own store's passkeys, at one exact origin with user verification and presence, compares
the counter itself, and consumes the approval, writes its audit row and admits the job in one transaction. A software
authenticator with a fixed key and credential stands in for a passkey; fido2 comes with the group `control`, which just
install syncs, so a missing group fails here rather than skips.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import dataclasses
import hashlib
import inspect
import json
import re
import sqlite3
import warnings
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fido2.cose import ES256
from fido2.webauthn import AttestationObject, AttestedCredentialData, AuthenticatorData

from claude_vm.control.job import github_manifest
from claude_vm.control.names import COMPLETE_GITHUB_APP, MAKE_GITHUB_APP, ROLE_ACCOUNTS, Role
from claude_vm.control.service import admission, api, approvals, attention, audit, jobs, settings, signins, store
from claude_vm.fleet import registry
from claude_vm.mcp import confirm
from claude_vm.runs import job as runs_job

RP = "control.example.test"
ORIGIN = f"https://{RP}"
NOW = 1_800_000_000
BY_COMPUTER = "(SELECT min(id) FROM devices WHERE kind = 'computer' AND ?2 IN ('agent', 'editor'))"
FLEET = {
    "alpha": approvals.Machine("alpha", "4a1f0c3e-0000-4000-8000-00000000000a", 4010),
    "beta": approvals.Machine("beta", "4a1f0c3e-0000-4000-8000-00000000000b", 4011),
}
KEY_SCALAR = 0x5EED_0F_A9_9A0E_1C0D_E5_0F_1A_10
OTHER_SCALAR = 0x0DD_5EED_0F_2B
# Who a row of the trail says sent a request, as SQL reads it, and as laptop1 sends one through the bridge and the page.
WHO = "(SELECT name FROM devices WHERE id = audit.device), account"
BY_LAPTOP, BY_PAGE = (("laptop1", ROLE_ACCOUNTS[role]) for role in (Role.BRIDGE, Role.SERVICE))
CREDENTIAL = bytes(range(32))
COPY = bytes(range(32, 64))


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _reached(arguments: Mapping[str, object]) -> list[approvals.Machine]:
    named = arguments.get("names")
    names = [str(name) for name in named] if isinstance(named, list) else sorted(FLEET)
    return [FLEET.get(name) or approvals.Machine(name, f"identity-{name}", 4100) for name in names]


def _locks(arguments: Mapping[str, object]) -> jobs.Locks:
    return {jobs.machine(machine.identity): jobs.Mode.EXCLUSIVE for machine in _reached(arguments)}


PLAN = jobs.Plan(_locks, lambda arguments: ["save", "delete"])
SETTING = jobs.Plan(lambda arguments: {}, lambda arguments: ["set"])


async def _machines(verb: str, arguments: Mapping[str, object]) -> Sequence[approvals.Machine]:
    return _reached(arguments)


class Unit:
    """The job's unit, stood in: started, and alive until the test ends; busy while stopped is set, and a start refused
    busy, its job alive no longer, where refusing is set (the job socket stopped after its admission)."""

    def __init__(self) -> None:
        self.started: list[str] = []
        self.stopped = False
        self.refusing = False
        self.refused: set[str] = set()

    async def start(
        self, job: str, folder: Path, method: str, arguments: Mapping[str, object], hosts: tuple[str, ...] = ()
    ) -> None:
        if self.refusing:
            self.refused.add(job)
            raise api.Refused(api.BUSY)
        self.started.append(job)

    def busy(self) -> bool:
        return self.stopped

    async def alive(self, job: str) -> bool:
        return job not in self.refused


def _put(connection: sqlite3.Connection) -> None:
    for name, kind in (("laptop1", "computer"), ("phone1", "computer"), ("agent1", "agent"), ("editor1", "editor")):
        connection.execute(
            "INSERT INTO devices (name, kind, public_key, fingerprint, added_at, enrolled_by)"
            f" VALUES (?, ?, ?, ?, 0, {BY_COMPUTER})",
            (name, kind, f"ssh-ed25519 {name}", f"SHA256:{name}"),
        )


@dataclass
class Service:
    store: store.Store
    approvals: approvals.Approvals
    api: api.Api
    unit: Unit
    clock: list[int]
    faults: list[BaseException] = field(default_factory=list[BaseException])
    work: jobs.Jobs | None = None

    async def ask(self, method: str, caller: api.Caller, **params: object) -> dict[str, object]:
        return await self.api.dispatch(api.Request(method, params), caller)

    async def rows(self, query: str, *values: object) -> list[tuple[object, ...]]:
        return await self.store.read(lambda connection: connection.execute(query, values).fetchall())

    async def write(self, query: str, *values: object) -> None:
        await self.store.write(lambda connection: connection.execute(query, values))


@contextlib.asynccontextmanager
async def _service(
    tmp_path: Path,
    fleet: approvals.Read = approvals.unread,
    cap: jobs.Cap | None = None,
    signing: bool = False,
    machines: approvals.Machines = _machines,
    placed: approvals.Place = approvals.unplaced,
) -> AsyncIterator[Service]:
    folder = tmp_path / "state"
    (folder / "jobs").mkdir(parents=True)
    clock = [NOW]
    faults: list[BaseException] = []
    async with await store.Store.open(folder / "store.sqlite") as opened:
        await opened.write(_put)
        trail = await audit.Trail.open(opened, str(folder / "journal"), lambda: clock[0], faults.append)
        made = approvals.Approvals(opened, trail.job, machines, RP, lambda: clock[0], fleet=fleet, placed=placed)
        unit = Unit()
        work = jobs.Jobs(opened, unit, trail.job, folder / "jobs", 0.01, lambda: clock[0], gate=made.gate, cap=cap)
        operations = (
            work.operation("vm.destroy", "destroy", PLAN),
            work.operation("deploy", "deploy", PLAN),
            work.operation("settings", "settings", SETTING),
            work.operation("status", "status", PLAN),
            settings.operations(opened, made)[1],
            work.operation(MAKE_GITHUB_APP, None, github_manifest.PLAN, github_manifest.TAKES),
            work.operation(COMPLETE_GITHUB_APP, None, github_manifest.COMPLETE_PLAN),
        )
        held = None
        if signing:
            held = signins.Signins(opened, work, trail.job, _machines, clock=lambda: clock[0], changing=made)
        starts = () if held is None else held.operations()
        served = api.Api("3.1.0", (*operations, *made.operations(work), *starts), audit=trail.refused)
        try:
            yield Service(opened, made, served, unit, clock, faults, work)
        finally:
            if held is not None:
                await held.aclose()
            await work.aclose()
            await trail.aclose()


def _caller(device: str, role: Role = Role.SERVICE) -> api.Caller:
    methods = frozenset({"vm.destroy", "deploy", "settings", approvals.GET, approvals.APPROVE})
    methods |= {MAKE_GITHUB_APP, COMPLETE_GITHUB_APP}
    return api.Caller(methods, None if role is Role.SERVICE else 1000, role, device)


PAGE = _caller("laptop1")
LAPTOP = _caller("laptop1", Role.BRIDGE)
AGENT = _caller("agent1", Role.BRIDGE)


def _code(reply: Mapping[str, object]) -> object:
    error = reply.get("error")
    return error["data"]["code"] if isinstance(error, dict) else None


class _Read:
    async def read(self, job: str) -> Mapping[str, object]:
        return {}


async def _unsealed() -> bool:
    return False


def _attention(service: Service) -> attention.Attention:
    return attention.Attention(service.store, _Read(), _unsealed)


def _approval(reply: Mapping[str, object]) -> str:
    error = reply["error"]
    assert isinstance(error, dict) and error["data"]["code"] == approvals.REQUIRED, reply
    return str(error["data"]["approval"])


@dataclass
class Soft:
    """A passkey in software: a P-256 key from a fixed scalar and a fixed credential ID, which signs what a browser
    would relay, its counter, flags, origin, type, crossOrigin and topOrigin as each case sets them."""

    scalar: int = KEY_SCALAR
    credential: bytes = CREDENTIAL

    def _key(self) -> ec.EllipticCurvePrivateKey:
        return ec.derive_private_key(self.scalar, ec.SECP256R1())

    def registered(self, options: Mapping[str, object], **said: object) -> str:
        flags = said.get("flags", AuthenticatorData.FLAG.UP | AuthenticatorData.FLAG.UV)
        flags |= AuthenticatorData.FLAG.AT
        client = self._client("webauthn.create", str(options["challenge"]), **said)
        cose = ES256.from_cryptography_key(self._key().public_key())
        data = bytes(AttestedCredentialData.create(bytes(16), self.credential, cose))
        made = AuthenticatorData.create(hashlib.sha256(RP.encode()).digest(), flags, int(said.get("counter", 0)), data)
        attestation = bytes(AttestationObject.create("none", made, {}))
        body = {"clientDataJSON": _b64(client), "attestationObject": _b64(attestation)}
        return json.dumps({**self._ids(), "response": body, "clientExtensionResults": {}})

    def asserted(self, challenge: str, counter: int, **said: object) -> str:
        flags = said.get("flags", AuthenticatorData.FLAG.UP | AuthenticatorData.FLAG.UV)
        client = self._client(str(said.pop("kind", "webauthn.get")), challenge, **said)
        rp = hashlib.sha256(str(said.get("rp", RP)).encode()).digest()
        data = bytes(AuthenticatorData.create(rp, flags, counter))
        signature = self._key().sign(data + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
        body = {"clientDataJSON": _b64(client), "authenticatorData": _b64(data), "signature": _b64(signature)}
        return json.dumps({**self._ids(), "response": body, "clientExtensionResults": {}})

    def _ids(self) -> dict[str, str]:
        return {"id": _b64(self.credential), "rawId": _b64(self.credential), "type": "public-key"}

    def _client(self, kind: str, challenge: str, **said: object) -> bytes:
        origin, cross = said.get("origin", ORIGIN), said.get("cross", False)
        top = {"topOrigin": said["top"]} if "top" in said else {}
        data = {"type": kind, "challenge": challenge, "origin": origin, "crossOrigin": cross, **top}
        return json.dumps(data).encode()


async def _enrolled(service: Service, soft: Soft, device: str = "laptop1", **said: object) -> bytes:
    registration, options = await service.approvals.enrol(device)
    return await service.approvals.enrolled(registration, soft.registered(options, **said))


async def _challenge(service: Service, approval: str) -> str:
    reply = await service.ask(approvals.GET, PAGE, approval=approval)
    result = reply["result"]
    assert isinstance(result, dict), reply
    return str(result["publicKey"]["challenge"])


async def _destroy(service: Service, request: str, caller: api.Caller = LAPTOP, name: str = "alpha") -> str:
    asked = {"names": [name], "confirm": name}
    return _approval(await service.ask("vm.destroy", caller, request_id=request, **asked))


async def _approve(service: Service, approval: str, response: str, **more: object) -> dict[str, object]:
    return await service.ask(approvals.APPROVE, PAGE, approval=approval, response=response, **more)


LISTED = [
    ("destroy", {"names": ["alpha"], "confirm": "alpha"}, approvals.Reason.DESTROY),
    ("deploy", {"only": "configure"}, approvals.Reason.FLEET),
    ("deploy", {"tags": "claude_code"}, approvals.Reason.FLEET),
    ("deploy", {"names": ["alpha"], "start": True}, approvals.Reason.START),
    ("deploy", {"start": True}, approvals.Reason.START),
    ("deploy", {"names": ["alpha"], "only": "configure"}, None),
    ("deploy", {"only": "configure", "check": True}, None),
    ("deploy", {}, None),
    ("deploy", {"names": ["alpha"]}, None),
    ("login", {}, None),
    (None, {}, None),
]


def test_the_list_is_one_for_every_client_and_says_why_a_request_waits() -> None:
    """The list keys on the verb and its arguments, never the caller: a destroy, a change to the whole fleet with no
    names (configure or roles with none named), and the start of a stopped VM; --check changes nothing."""
    assert [approvals.listed(verb, given, approvals.OFF) for verb, given, _ in LISTED] == [w for _, _, w in LISTED]
    assert [approvals.listed(verb, given, approvals.UNREAD) for verb, given, _ in LISTED] == [w for _, _, w in LISTED]


HELD = approvals.Fleet(True, frozenset({"alpha", "beta"}))
UNOPTED = approvals.Fleet(False, frozenset({"alpha", "beta"}))
REPOSITORIES, PUSH, START = approvals.Reason.REPOSITORIES, approvals.Reason.PUSH, approvals.Reason.START
APP_LISTED = [
    ("deploy", {"names": ["alpha"], "repos": "a,b"}, UNOPTED, None),
    ("deploy", {"names": ["alpha"], "repos": "a,b"}, HELD, REPOSITORIES),
    ("deploy", {"names": ["gamma"], "repos": "a,b"}, HELD, None),
    ("deploy", {"names": ["gamma", "beta"], "repos": "a"}, HELD, REPOSITORIES),
    ("deploy", {"names": ["gamma"], "repos": "a"}, approvals.UNREAD, REPOSITORIES),
    ("deploy", {"names": ["alpha"]}, HELD, None),
    ("deploy", {"repos": "a"}, HELD, REPOSITORIES),
    ("deploy", {"names": [], "repos": "a"}, HELD, REPOSITORIES),
    ("deploy", {"repos": "a", "set": ["vm_default_name=alpha"]}, HELD, REPOSITORIES),
    ("deploy", {"repos": "a"}, approvals.UNREAD, REPOSITORIES),
    ("deploy", {"repos": "a"}, UNOPTED, None),
    ("deploy", {"names": [], "only": "configure"}, HELD, approvals.Reason.FLEET),
    ("deploy", {"names": ["al_pha"], "repos": "a"}, approvals.Fleet(True, frozenset({"al-pha"})), REPOSITORIES),
    ("deploy", {"names": ["al-pha"], "repos": "a"}, approvals.Fleet(True, frozenset({"al_pha"})), REPOSITORIES),
    ("deploy", {"names": ["Al_Pha"], "repos": "a"}, approvals.Fleet(True, frozenset({"al-pha"})), REPOSITORIES),
    ("deploy", {"names": ["alpha"], "repos": "a", "check": True}, HELD, None),
    ("settings", {"name": "github_projects", "value": "a,b"}, HELD, REPOSITORIES),
    ("settings", {"name": "github_projects", "value": "a,b"}, UNOPTED, None),
    ("settings", {"name": "github_projects_exclude", "reset": True}, HELD, REPOSITORIES),
    ("settings", {"name": "github_app", "value": "false"}, HELD, REPOSITORIES),
    ("settings", {"name": "github_username", "value": "someoneelse"}, HELD, REPOSITORIES),
    ("settings", {"name": "github_app", "value": "true"}, UNOPTED, None),
    ("settings", {"name": "edit"}, HELD, REPOSITORIES),
    ("settings", {"name": "github_projects"}, HELD, None),
    ("settings", {"name": "vm_cores", "value": "4"}, HELD, None),
    ("settings", {"name": "github_app_api_url", "value": "https://elsewhere.example.test"}, HELD, REPOSITORIES),
    ("settings", {"name": "tls_ca_file", "value": "/etc/ssl/other.crt"}, HELD, REPOSITORIES),
    ("settings", {"name": "network_proxy", "value": "none"}, HELD, approvals.Reason.SETTING),
    # Review 518's L1: an empty value is a change, the exclude emptied (overrides.typed), not one left out.
    ("settings", {"name": "github_projects_exclude", "value": ""}, HELD, REPOSITORIES),
    ("deploy", {"names": ["alpha"], "push": "on"}, HELD, PUSH),
    ("deploy", {"names": ["gamma"], "push": "on"}, HELD, PUSH),
    ("deploy", {"names": ["alpha"], "push": "on"}, approvals.UNREAD, PUSH),
    ("deploy", {"push": "on"}, HELD, PUSH),
    ("deploy", {"names": ["alpha"], "push": "off"}, HELD, None),
    ("deploy", {"names": ["alpha"], "push": ""}, HELD, None),
    ("deploy", {"names": ["alpha"], "push": "on"}, UNOPTED, None),
    ("deploy", {"names": ["alpha"], "push": "on", "check": True}, HELD, None),
    ("deploy", {"names": ["alpha"], "repos": "a", "push": "on"}, HELD, REPOSITORIES),
    ("deploy", {"repos": "a", "start": True}, HELD, START),
    ("deploy", {"push": "on", "start": True}, HELD, START),
]


def test_under_the_github_app_opt_in_a_change_to_what_a_machine_s_token_reaches_waits() -> None:
    """Off, no change to a repository list or push waits; on, a later list for a machine the fleet holds does (- and _
    alike), and one naming none, the default VM; a first list does not; push on waits for any machine, push off never;
    github_projects, github_projects_exclude (emptied too), github_username and the opt-in turned off wait; a nameless
    start waits as a start. Unread, the opt-in is on and every name held; listed is never told the opt-in is off by
    leaving the fleet out. The opt-in is the fleet's, off by default, no agent's to change; its description says so."""
    said = [approvals.listed(verb, arguments, fleet) for verb, arguments, fleet, _ in APP_LISTED]
    assert said == [why for *_, why in APP_LISTED]
    assert asyncio.run(approvals.unread()) is approvals.UNREAD
    row = registry.row("github_app")
    assert (row.type, row.default, row.agent, row.name in confirm.ALLOWED) == ("bool", False, False, False)
    assert set(approvals.WIDENS) <= {each.name for each in registry.rows()}
    named = (*(approvals.WIDENS - {"github_app"}), "settings edit", "deploy --repos", "deploy --push on")
    assert all(name in row.description for name in named)
    for verb, given, *_ in (*LISTED, *APP_LISTED):
        unread, off = (approvals.listed(verb, given, fleet) for fleet in (approvals.UNREAD, approvals.OFF))
        assert unread == off or approvals.reads(verb, given), (verb, given)
    assert inspect.signature(approvals.listed).parameters["fleet"].default is inspect.Parameter.empty


STATED = approvals.Fleet(True, frozenset({"alpha", "beta"}), {"alpha": "running", "beta": "stopped"})
STARTS = [
    ({"names": ["alpha"], "start": True}, STATED, None),
    ({"names": ["beta"], "start": True}, STATED, START),
    ({"names": ["alpha", "beta"], "start": True}, STATED, START),
    ({"names": ["delta"], "start": True}, STATED, START),
    ({"start": True}, STATED, START),
    ({"names": [], "start": True}, STATED, START),
    ({"names": ["alpha"], "start": True}, approvals.UNREAD, START),
    ({"names": ["alpha"], "start": True}, approvals.OFF, START),
    ({"names": ["alpha"], "start": True}, approvals.Fleet(False, None, {"alpha": "paused"}), START),
    ({"names": ["alpha"], "start": True, "repos": "a"}, STATED, REPOSITORIES),
    ({"names": ["alpha"], "start": True, "only": "configure"}, STATED, None),
    ({"names": ["beta"], "start": True, "check": True}, STATED, None),
    ({"names": ["beta"], "start": False}, STATED, None),
]


def test_a_start_waits_only_where_a_machine_it_names_is_not_running() -> None:
    """X29: the list's start keys on the machine's state, never on --start given: a start of machines each found running
    waits for nothing, and goes on to the list's other rows; one of a machine found in another state, one not found,
    none named (the default VM) or with the states unread waits as a start; each spelling of a name is
    test_control_name_identity.py's. The list reads the fleet for a start; a whole-fleet change is a nameless configure
    or roles."""
    said = [approvals.listed("deploy", arguments, fleet) for arguments, fleet, _ in STARTS]
    assert said == [why for *_, why in STARTS]
    assert approvals.reads("deploy", {"names": ["alpha"], "start": True})
    assert not approvals.reads("deploy", {"names": ["alpha"], "start": False})
    assert approvals.whole("deploy", {"only": "configure"}) and approvals.whole("deploy", {"names": [], "tags": "x"})
    assert not approvals.whole("deploy", {"names": ["alpha"], "only": "configure"})
    assert not approvals.whole("deploy", {}) and not approvals.whole("destroy", {"only": "configure"})


DIFFERS = [
    ("alpha,beta", ["alpha", "beta"], None),
    ("beta,alpha", ["alpha", "beta"], None),
    ("alpha_one", ["alpha-one"], None),
    ("alpha,", ["alpha"], None),
    ("alpha,gamma", ["alpha", "beta"], "gamma"),
    ("alpha", ["alpha", "beta"], "beta"),
    ("alpha,,beta", ["alpha", "beta"], ""),
]


def test_the_named_validator_says_which_typed_name_differs() -> None:
    """A name typed that is no machine's first, else a machine's not typed, compared as aw destroy compares them."""
    assert [approvals.differs(typed, names) for typed, names, _ in DIFFERS] == [which for _, _, which in DIFFERS]


def test_the_digest_covers_the_operation_every_machine_and_the_device_and_the_challenge_its_nonce() -> None:
    operation = approvals.canonical("vm.destroy", "destroy", {"names": ["alpha"]}, [FLEET["alpha"]], "laptop1")
    assert json.loads(operation) == {
        "method": "vm.destroy",
        "verb": "destroy",
        "arguments": {"names": ["alpha"]},
        "machines": [{"name": "alpha", "identity": FLEET["alpha"].identity, "vmid": 4010}],
        "device": "laptop1",
    }
    others = [
        approvals.canonical("vm.destroy", "destroy", {"names": ["alpha"]}, [FLEET["alpha"]], "phone1"),
        approvals.canonical("vm.destroy", "destroy", {"names": ["alpha"]}, [FLEET["beta"]], "laptop1"),
        approvals.canonical("deploy", "destroy", {"names": ["alpha"]}, [FLEET["alpha"]], "laptop1"),
    ]
    digest = approvals.digest_of(operation)
    assert digest == hashlib.sha256(operation.encode()).digest()
    assert digest not in {approvals.digest_of(other) for other in others}
    nonce = bytes(32)
    assert approvals.challenge_of(nonce, digest) == hashlib.sha256(nonce + digest).digest()


def test_the_page_alone_may_ask_for_or_give_an_approval_and_no_device_of_the_bridge() -> None:
    """An agent can never give one: no seat of the bridge's holds the approval's methods, and the page holds both."""
    seats = admission.table({})
    assert {approvals.GET, approvals.APPROVE} <= seats[Role.SERVICE, None]
    assert all(approvals.APPROVE not in methods for (role, _), methods in seats.items() if role is not Role.SERVICE)


@pytest.mark.anyio
async def test_a_listed_request_makes_one_approval_a_repeat_names_and_an_unlisted_one_is_admitted(
    tmp_path: Path,
) -> None:
    async with _service(tmp_path) as service:
        approval = await _destroy(service, "r1")
        again = await _destroy(service, "r1")
        other = await service.ask("vm.destroy", LAPTOP, request_id="r1", names=["beta"], confirm="beta")
        unlisted = await service.ask("deploy", LAPTOP, request_id="r2", names=["beta"])
        rows = await service.rows("SELECT device, role, request_id, operation, digest, nonce, state FROM approvals")
        acts = await service.rows(f"SELECT operation, outcome, approval, detail, {WHO} FROM audit ORDER BY seq")
    assert again == approval and _code(other) == "request.reused"
    assert unlisted["result"] == {"id": service.unit.started[0], "state": "running"}
    [(_, role, request, operation, digest, nonce, state)] = rows
    assert (role, request, state) == ("bridge", "r1", "pending") and len(bytes(nonce)) == approvals.NONCE
    assert json.loads(str(operation))["machines"] == [
        {"name": "alpha", "identity": FLEET["alpha"].identity, "vmid": 4010}
    ]
    assert digest == approvals.digest_of(str(operation))
    assert acts[:3] == [
        ("vm.destroy", approvals.REQUIRED, approval, "destroy", *BY_LAPTOP),
        ("vm.destroy", approvals.REQUIRED, approval, "destroy", *BY_LAPTOP),
        ("vm.destroy", "request.reused", None, "destroy", *BY_LAPTOP),
    ]


@pytest.mark.anyio
async def test_get_gives_the_challenge_of_the_digest_recomputed_with_user_verification_required(tmp_path: Path) -> None:
    async with _service(tmp_path) as service:
        passkey = await _enrolled(service, Soft())
        approval = await _destroy(service, "r1")
        reply = await service.ask(approvals.GET, PAGE, approval=approval)
        [(operation, nonce)] = await service.rows("SELECT operation, nonce FROM approvals")
    result = reply["result"]
    assert isinstance(result, dict)
    digest = approvals.digest_of(str(operation))
    assert result["digest"] == digest.hex() and result["operation"] == json.loads(str(operation))
    options = result["publicKey"]
    assert options["challenge"] == _b64(approvals.challenge_of(bytes(nonce), digest))
    assert options["rpId"] == RP and options["userVerification"] == "required"
    assert [one["id"] for one in options["allowCredentials"]] == [_b64(passkey)]


@pytest.mark.anyio
async def test_a_counter_that_does_not_rise_is_refused_audited_and_an_attention_item_until_the_passkey_is_revoked(
    tmp_path: Path,
) -> None:
    """A clone at a lower count is refused, so is a fall to 0 and an equal count; a rise is accepted. The refusal
    leaves the approval pending and the stored count as it was, spends the assertion (the same bytes again are refused
    for the challenge, with no second row), and names the passkey: revoke it and enrol again."""
    async with _service(tmp_path) as service:
        soft = Soft()
        passkey = await _enrolled(service, soft)
        said = []
        for request, counter in (("r1", 5), ("r2", 0), ("r3", 5), ("r4", 6)):
            approval = await _destroy(service, request, name=f"vm-{request}")
            signed = soft.asserted(await _challenge(service, approval), counter)
            said.append(
                (_code(await _approve(service, approval, signed)), _code(await _approve(service, approval, signed)))
            )
        [(counter,)] = await service.rows("SELECT counter FROM passkeys")
        pending = await service.rows("SELECT request_id FROM approvals WHERE state = 'pending' ORDER BY request_id")
        query = f"SELECT subject, detail, {WHO} FROM audit WHERE outcome = ? AND approval IS NOT NULL"
        refused = await service.rows(query, approvals.COUNTER)
        listed = _attention(service)
        items = await listed.items()
        await service.write("UPDATE passkeys SET revoked_at = ? WHERE id = ?", NOW, passkey)
        after = await listed.items()
    spent = [(approvals.COUNTER, "assertion.invalid")] * 2
    assert said == [(None, "approval.used"), *spent, (None, "approval.used")] and counter == 6
    assert pending == [("r2",), ("r3",)]
    assert refused == [
        (approvals.subject(passkey), "stored 5, assertion 0", *BY_PAGE),
        (approvals.subject(passkey), "stored 5, assertion 5", *BY_PAGE),
    ]
    [item] = items
    assert (item.kind, item.machine) == (attention.COPIED, approvals.subject(passkey))
    text = str(item.line["text"])
    assert all(word in text for word in ("laptop1", "out of order", "restored key", "revoke it")), text
    assert after == []


ORIGINS = [
    {"origin": f"{ORIGIN}:443"},
    {"origin": f"{ORIGIN}/"},
    {"origin": ORIGIN.upper()},
    {"origin": f"{ORIGIN}:8443"},
    {"origin": f"https://sub.{RP}"},
    {"origin": f"http://{RP}"},
    {"origin": "https://other.test"},
    {"origin": "http://localhost"},
    {"cross": True},
    {"cross": "yes"},
    {"top": "https://other.test"},
    {"rp": f"sub.{RP}"},
    {"kind": "webauthn.create"},
]


@pytest.mark.anyio
async def test_one_exact_origin_compared_whole_and_no_assertion_from_another_site_s_frame(tmp_path: Path) -> None:
    """fido2's own verify_origin takes another port, a subdomain, :443, a trailing / and upper case, and its default
    verify_top_origin takes crossOrigin true or a topOrigin (X12): the service compares the origin whole, refuses
    crossOrigin but false and has fido2 refuse any topOrigin."""
    async with _service(tmp_path) as service:
        soft = Soft()
        await _enrolled(service, soft)
        said = []
        for number, case in enumerate([*ORIGINS, {}]):
            approval = await _destroy(service, f"o{number}")
            said.append(
                _code(await _approve(service, approval, soft.asserted(await _challenge(service, approval), 0, **case)))
            )
    assert said == ["assertion.invalid"] * len(ORIGINS) + [None]


@pytest.mark.anyio
async def test_no_passkey_is_enrolled_from_another_site_s_frame_and_fido2_s_server_warns_of_nothing(
    tmp_path: Path,
) -> None:
    """fido2 2.3.0's default verify_top_origin takes a topOrigin and warns as its server is made: the service's server
    is made with no warning and refuses a registration with a topOrigin, crossOrigin false, as an approval's."""
    async with _service(tmp_path) as service:
        with warnings.catch_warnings():
            warnings.simplefilter("error", DeprecationWarning)
            type(service.approvals).server.func(service.approvals)
        soft = Soft()
        with pytest.raises(ValueError):
            await _enrolled(service, soft, top="https://other.test")
        await _enrolled(service, soft)


@pytest.mark.anyio
async def test_user_verification_and_presence_are_both_required_at_registration_and_approval(tmp_path: Path) -> None:
    flag = AuthenticatorData.FLAG
    async with _service(tmp_path) as service:
        soft = Soft()
        for flags in (flag.UP, flag.UV):
            with pytest.raises(ValueError):
                await _enrolled(service, soft, flags=flags)
        refused = await service.rows("SELECT count(*) FROM passkeys")
        with pytest.raises(ValueError):
            await _enrolled(service, soft, origin=f"{ORIGIN}:443")
        with pytest.raises(ValueError):
            await _enrolled(service, soft, cross=True)
        await _enrolled(service, soft)
        said = []
        for number, flags in enumerate((flag.UP, flag.UV)):
            approval = await _destroy(service, f"u{number}")
            said.append(
                _code(
                    await _approve(
                        service, approval, soft.asserted(await _challenge(service, approval), 0, flags=flags)
                    )
                )
            )
        [stored] = await service.rows("SELECT counter, backup_eligible, backed_up FROM passkeys")
    assert refused == [(0,)]
    assert said == ["assertion.invalid", "assertion.invalid"] and stored == (0, 0, 0)


@pytest.mark.anyio
async def test_a_row_rewritten_after_its_challenge_was_given_admits_nothing(tmp_path: Path) -> None:
    """The challenge is made from the digest recomputed from the stored operation (X12): a row whose operation was
    rewritten with its digest kept is refused by the recompute, and one rewritten whole by the challenge."""
    async with _service(tmp_path) as service:
        soft = Soft()
        await _enrolled(service, soft)
        said = []
        for number, whole in enumerate((False, True)):
            approval = await _destroy(service, f"t{number}")
            signed = soft.asserted(await _challenge(service, approval), 0)
            [(operation,)] = await service.rows("SELECT operation FROM approvals WHERE id = ?", approval)
            other = str(operation).replace('"alpha"', '"beta"').replace(FLEET["alpha"].identity, FLEET["beta"].identity)
            digest = approvals.digest_of(other) if whole else None
            await service.write(
                "UPDATE approvals SET operation = ?, digest = coalesce(?, digest) WHERE id = ?", other, digest, approval
            )
            said.append(_code(await _approve(service, approval, signed)))
        made = await service.rows("SELECT id FROM jobs")
    assert said == ["approval.digest", "assertion.invalid"] and made == []


@pytest.mark.anyio
async def test_an_agent_s_typed_names_are_not_accepted_and_the_person_types_them_at_the_approval(
    tmp_path: Path,
) -> None:
    """vm.destroy carries the names as a person typed them: from a person's device with the request, from an agent's
    never, the approval asking the person for them; an agent asks exactly where any client does and gives none."""
    async with _service(tmp_path) as service:
        soft = Soft()
        await _enrolled(service, soft)
        agent_named = await service.ask("vm.destroy", AGENT, request_id="a1", names=["alpha"], confirm="alpha")
        person_unnamed = await service.ask("vm.destroy", LAPTOP, request_id="p1", names=["alpha"])
        approval = _approval(await service.ask("vm.destroy", AGENT, request_id="a1", names=["alpha"]))
        said = []
        for typed in (None, "beta", "alpha,beta", "alpha"):
            signed = soft.asserted(await _challenge(service, approval), 0)
            said.append(
                _code(await _approve(service, approval, signed, **({} if typed is None else {"confirm": typed})))
            )
        by_agent = await service.ask(
            approvals.APPROVE, _caller("agent1"), approval=approval, response=soft.asserted("AAAA", 0)
        )
        typed_twice = await _destroy(service, "p2")
        twice = await _approve(
            service, typed_twice, soft.asserted(await _challenge(service, typed_twice), 0), confirm="alpha"
        )
        [(asked_by,)] = await service.rows("SELECT devices.name FROM jobs JOIN devices ON devices.id = jobs.device")
    assert _code(agent_named) == "confirm.agent" and _code(person_unnamed) == "confirm.needed"
    assert said == ["confirm.needed", "confirm.differs", "confirm.differs", None]
    assert _code(by_agent) == "method.not_admitted" and _code(twice) == "confirm.unasked" and asked_by == "agent1"


@pytest.mark.anyio
async def test_a_destroy_naming_a_vm_the_newest_read_did_not_find_is_said_not_read_yet_never_differs(
    tmp_path: Path,
) -> None:
    """Card L88 (review 725's M1): a destroy naming a VM the service's newest status read did not find, one a job has
    just made, is refused confirm.unread at the ask, typed by a person or an agent's untyped, never confirm.differs;
    names all found ask for the approval. Review 728's M1: its data names the host and the names; one another host's
    read found is confirm.elsewhere, one machines.yml lists confirm.listed, said as the job says it (listed_destroy),
    whatever else is named; the client says each with its facts (remote._placed_said)."""
    from claude_vm.control.client import remote, transport
    from claude_vm.engine import fleet
    from claude_vm.schema import printer
    from claude_vm.schema.words import Line

    async def found(verb: str, arguments: Mapping[str, object]) -> Sequence[approvals.Machine]:
        named = arguments.get("names")
        return [FLEET[str(name)] for name in named if str(name) in FLEET] if isinstance(named, list) else []

    async def placed(arguments: Mapping[str, object]) -> approvals.Placed:
        return approvals.Placed("lab", frozenset({"delta"}), frozenset({"Pi"}))

    async with _service(tmp_path, machines=found, placed=placed) as service:
        typed = await service.ask(
            "vm.destroy", LAPTOP, request_id="u1", names=["alpha", "gamma"], confirm="alpha,gamma"
        )
        untyped = await service.ask("vm.destroy", AGENT, request_id="u2", names=["gamma"])
        asked = await service.ask("vm.destroy", LAPTOP, request_id="u3", names=["alpha"], confirm="alpha")
        two = {"names": ["gamma", "delta"], "confirm": "gamma,delta"}
        other = await service.ask("vm.destroy", LAPTOP, request_id="u4", **two)
        listed = await service.ask("vm.destroy", AGENT, request_id="u5", names=["delta", "pi", "gamma"])
    assert _code(typed) == _code(untyped) == approvals.NOT_READ and _code(asked) == approvals.REQUIRED
    said = typed["error"]["message"]
    assert said == approvals.REFUSALS[approvals.NOT_READ].message and "ask again once that read has landed" in said
    assert typed["error"]["data"] == {"code": approvals.NOT_READ, "host": "lab", "names": "gamma"}
    assert other["error"]["data"] == {"code": approvals.ELSEWHERE, "host": "lab", "names": "delta"}
    assert listed["error"]["data"] == {"code": approvals.LISTED_NAMED, "names": "pi"}
    assert "machines.yml lists" in listed["error"]["message"] and "ask again" not in other["error"]["message"]
    assert [approvals.unfound(given, list(FLEET)) for given in (["alpha"], ["beta", "gamma", "gamma"], "alpha")] == [
        [],
        ["gamma"],
        [],
    ]
    line, lab = Line("destroy", {"names": ["gamma"]}, host_flag=""), {"host": "lab"}
    replies = [one["error"]["data"] for one in (typed, other, listed)]
    answered = [transport.Answered(str(one.pop("code")), "", one) for one in replies]
    assert [remote._placed_said(each, line) for each in answered] == [
        printer.said(remote.UNREAD_NAMED, {"command": line, "names": "gamma", "be": "is", **lab}),
        printer.said(remote.ELSEWHERE_NAMED, {"command": line, "names": "delta", "be": "is", "them": "it", **lab}),
        printer.said(remote.LISTED_NAMED, {"command": line, "listed": fleet.listed_destroy(["pi"])}),
    ]
    assert remote._placed_said(transport.Answered("confirm.differs", "", {}), line) is None


def test_the_not_read_yet_and_the_listed_sentences_are_each_one_constant_wherever_they_are_said() -> None:
    """Review 733's L3 (card L88): the not-read-yet way out, as the ask, the client and a controller's job say it, is
    words.NOT_YET_READ in each; the listed machine's refusal, at the ask and in the job, is words.LISTED_DESTROY's."""
    from claude_vm.control.client import remote, transport
    from claude_vm.engine import fleet
    from claude_vm.schema.words import LISTED_DESTROY, NOT_YET_READ, Line

    answered = transport.Answered(approvals.NOT_READ, "", {"host": "lab", "names": "gamma"})
    client = remote._placed_said(answered, Line("destroy", {"names": ["gamma"]}, host_flag=""))
    job = fleet.UNREAD.format(host="lab", names="gamma", be="is", why="", them="it")
    unread = [approvals.REFUSALS[approvals.NOT_READ].message, str(client), job]
    assert all(one.endswith(f": {NOT_YET_READ}") for one in unread), unread
    tail = LISTED_DESTROY.format(them="")
    listed = [approvals.REFUSALS[approvals.LISTED_NAMED].message, fleet.listed_destroy(["pi"])]
    assert all(one.endswith(tail) for one in listed), listed
    assert all(refusal.message for refusal in approvals.REFUSALS.values()), "a refusal that says nothing of why"


@pytest.mark.anyio
async def test_only_a_computer_s_passkey_not_revoked_approves(tmp_path: Path) -> None:
    async with _service(tmp_path) as service:
        soft, copy = Soft(), Soft(OTHER_SCALAR, COPY)
        with pytest.raises(ValueError):
            await _enrolled(service, copy, "agent1")
        with pytest.raises(ValueError):
            await _enrolled(service, copy, "editor1")
        await _enrolled(service, copy, "phone1")
        await _enrolled(service, soft)
        await service.write("UPDATE devices SET revoked_at = ? WHERE name = 'phone1'", NOW)
        approval = await _destroy(service, "r1")
        shown = [
            _code(await service.ask(approvals.GET, _caller(device), approval=approval))
            for device in ("agent1", "editor1", "phone1", "gone1")
        ]
        challenge = await _challenge(service, approval)
        revoked = await _approve(service, approval, copy.asserted(challenge, 0))
        garbled = await _approve(service, approval, "{}")
        approved = await _approve(service, approval, soft.asserted(challenge, 0))
    assert shown == ["method.not_admitted"] * 4 and _code(garbled) == "assertion.invalid"
    assert _code(revoked) == "assertion.invalid" and _code(approved) is None


@pytest.mark.anyio
async def test_a_verified_assertion_whose_job_is_not_admitted_is_spent_its_count_kept_and_the_approval_pending(
    tmp_path: Path,
) -> None:
    """A verified assertion is spent whatever follows: where its job is refused lock.held the approval stays pending
    under a new nonce with the count stored, so the same bytes sent again are refused for the challenge, never as
    counter.not_rising and with no attention item, for a synced passkey (0) and a counting key alike; the person's
    next touch, over the new challenge, admits it."""
    said = {}
    for name, first, second in (("synced", 0, 0), ("counting", 3, 4)):
        async with _service(tmp_path / name) as service:
            soft = Soft()
            await _enrolled(service, soft)
            approval = await _destroy(service, "r1")
            held = await service.ask("deploy", LAPTOP, request_id="d1", names=["alpha"])
            signed = soft.asserted(await _challenge(service, approval), first)
            locked = await _approve(service, approval, signed)
            [(counter, state)] = await service.rows("SELECT counter, state FROM passkeys, approvals")
            await service.write("DELETE FROM job_locks")
            again = await _approve(service, approval, signed)
            fresh = await _approve(service, approval, soft.asserted(await _challenge(service, approval), second))
            copied = await service.rows("SELECT outcome FROM audit WHERE outcome = ?", approvals.COUNTER)
            items = await _attention(service).items()
        said[name] = ("result" in held, _code(locked), counter, state, _code(again), _code(fresh), copied, items)
    assert said == {
        "synced": (True, "lock.held", 0, "pending", "assertion.invalid", None, [], []),
        "counting": (True, "lock.held", 3, "pending", "assertion.invalid", None, [], []),
    }


@pytest.mark.anyio
async def test_the_job_is_given_what_the_person_approved(tmp_path: Path) -> None:
    """inputs.json holds the approval's ID and the machines approved, by name, identity and VMID, beside the arguments
    stored, and an approved destroy runs confirmed, the approved names its confirm: an agent's too, which carried none,
    its inputs saying an agent asked (jobs.AGENT);
    the job's own row keeps the arguments as asked, which a repeat of the request is held to."""
    async with _service(tmp_path) as service:
        soft = Soft()
        await _enrolled(service, soft)
        approval = _approval(await service.ask("vm.destroy", AGENT, request_id="a1", names=["beta", "alpha"]))
        signed = soft.asserted(await _challenge(service, approval), 0)
        reply = await _approve(service, approval, signed, confirm="alpha,beta")
        result = reply["result"]
        assert isinstance(result, dict), reply
        inputs = json.loads((tmp_path / "state" / "jobs" / str(result["id"]) / jobs.INPUTS).read_text())
        [(stored,)] = await service.rows("SELECT arguments FROM jobs")
    machines = [
        {"name": name, "identity": FLEET[name].identity, "vmid": FLEET[name].vmid} for name in ("beta", "alpha")
    ]
    assert inputs == {
        "method": "vm.destroy",
        "arguments": {"names": ["beta", "alpha"], "confirm": "beta,alpha"},
        "approval": approval,
        "machines": machines,
        jobs.AGENT: True,
    }
    assert json.loads(str(stored)) == {"names": ["beta", "alpha"]}


@pytest.mark.anyio
async def test_a_registration_asks_a_resident_key_is_good_once_within_its_time_and_a_passkey_is_enrolled_once(
    tmp_path: Path,
) -> None:
    async with _service(tmp_path) as service:
        soft = Soft()
        registration, options = await service.approvals.enrol("laptop1")
        service.clock[0] += approvals.TTL
        refused = []
        for given in (registration, "0" * 32):
            with pytest.raises(ValueError) as raised:
                await service.approvals.enrolled(given, soft.registered(options))
            refused.append(str(raised.value))
        await _enrolled(service, soft)
        with pytest.raises(ValueError) as twice:
            await _enrolled(service, soft)
        [(count,)] = await service.rows("SELECT count(*) FROM passkeys")
    chosen = options["authenticatorSelection"]
    assert (chosen["residentKey"], chosen["requireResidentKey"], chosen["userVerification"]) == (
        "required",
        True,
        "required",
    )
    assert refused == ["no registration of that ID"] * 2 and str(twice.value) == "a passkey enrolled already"
    assert count == 1


@pytest.mark.anyio
async def test_an_enrolment_excludes_its_own_device_s_passkeys_alone_never_another_device_s(tmp_path: Path) -> None:
    """L43's fourth round (L10, found live at the sitting): a registration's excludeCredentials holds the enrolling
    device's own passkeys alone, so a second device whose password manager syncs the first's passkey is not refused
    (InvalidStateError); the same device enrolling again excludes its own."""

    def excluded(options: Mapping[str, object]) -> list[bytes]:
        given = options.get("excludeCredentials") or []
        assert isinstance(given, list), options
        ids = [str(one["id"]) for one in given]
        return [base64.urlsafe_b64decode(one + "=" * (-len(one) % 4)) for one in ids]

    async with _service(tmp_path) as service:
        laptop, phone = Soft(), Soft(scalar=KEY_SCALAR + 1, credential=bytes(reversed(CREDENTIAL)))
        await _enrolled(service, laptop)
        _, second = await service.approvals.enrol("phone1")
        await _enrolled(service, phone, "phone1")
        _, again = await service.approvals.enrol("laptop1")
    assert excluded(second) == [] and excluded(again) == [laptop.credential], (second, again)


def test_an_act_s_approval_subject_and_detail_reach_its_audit_row(tmp_path: Path) -> None:
    connection = sqlite3.connect(tmp_path / "audit.sqlite")
    connection.executescript(store.SCHEMA_1)
    trail = audit.Trail(store=None, sent=0, loop=_Loop(), clock=lambda: NOW)
    trail.job(connection, jobs.Act(None, "service", approvals.APPROVE, None, "approved", "a" * 32, "passkey:00", "d"))
    row = connection.execute("SELECT approval, subject, detail FROM audit").fetchone()
    connection.close()
    assert row == ("a" * 32, "passkey:00", "d")


class _Loop:
    def call_soon_threadsafe(self, callback: object) -> None:
        return None


@pytest.mark.anyio
async def test_a_request_of_a_revoked_or_unknown_device_makes_no_approval(tmp_path: Path) -> None:
    async with _service(tmp_path) as service:
        await service.write("UPDATE devices SET revoked_at = ? WHERE name = 'laptop1'", NOW)
        revoked = await service.ask("vm.destroy", LAPTOP, request_id="r1", names=["alpha"], confirm="alpha")
        unknown = await service.ask("vm.destroy", _caller("gone1", Role.BRIDGE), request_id="r1", names=["alpha"])
        scheduled = api.Caller(frozenset({"deploy"}), role=Role.SERVICE)
        unattended = await service.ask("deploy", scheduled, request_id="s1", only="configure")
        left = await service.rows("SELECT id FROM approvals")
        acts = await service.rows(
            "SELECT device, operation, outcome FROM audit WHERE outcome = ?", approvals.UNATTENDED
        )
    assert _code(revoked) == _code(unknown) == "method.not_admitted" and left == []
    assert _code(unattended) == approvals.UNATTENDED and acts == [(None, "deploy", approvals.UNATTENDED)]


@pytest.mark.anyio
async def test_a_destroy_that_names_no_vm_is_refused_at_the_ask(tmp_path: Path) -> None:
    """The job would be given a confirm with no names beside it, which the base's destroy refuses: so no approval is
    asked for one, whoever asks, and none is written."""
    async with _service(tmp_path) as service:
        agent = await service.ask("vm.destroy", AGENT, request_id="a1")
        empty = await service.ask("vm.destroy", AGENT, request_id="a2", names=[])
        left = await service.rows("SELECT id FROM approvals")
    assert _code(agent) == _code(empty) == approvals.UNNAMED and left == []


@pytest.mark.anyio
async def test_under_the_opt_in_a_settings_change_asked_of_the_service_waits_and_a_nameless_list_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Asked as the API decodes it, the setting by the word's field name: on, a change to github_projects, the opt-in
    turned off and settings edit wait, the fleet read for each, another setting is admitted, and a deploy --repos or
    --push on naming no machine is refused at the ask; off, none waits. A request the fleet is not read for is taken
    as unread."""
    fleet = [HELD]
    read: list[approvals.Fleet] = []

    async def port() -> approvals.Fleet:
        read.append(fleet[0])
        return fleet[0]

    changes = ({"name": "github_projects", "value": "a,b"}, {"name": "github_app", "value": "false"}, {"name": "edit"})
    async with _service(tmp_path, port) as service:
        waits = [await service.ask("settings", AGENT, request_id=f"w{n}", **one) for n, one in enumerate(changes)]
        other = await service.ask("settings", AGENT, request_id="o1", name="vm_cores", value="4")
        nameless = await service.ask("deploy", AGENT, request_id="n1", repos="a")
        unnamed = await service.ask("deploy", AGENT, request_id="n2", push="on")
        fleet[0] = UNOPTED
        off = await service.ask("settings", AGENT, request_id="f1", name="github_projects", value="a,b")
        asked = len(read)
        monkeypatch.setattr(approvals, "reads", lambda verb, given: False)
        unread = await service.ask("settings", AGENT, request_id="u1", name="github_projects", value="c")
        written = await service.rows("SELECT COUNT(*) FROM approvals")
    assert [_code(each) for each in waits] == [approvals.REQUIRED] * 3 and asked == 7
    assert _code(other) is None and _code(off) is None and _code(nameless) == approvals.UNNAMED_LIST
    assert _code(unnamed) == approvals.UNNAMED_LIST
    assert _code(unread) == approvals.REQUIRED and len(read) == asked and written == [(4,)]


@pytest.mark.anyio
async def test_a_later_repository_list_waits_under_the_opt_in_and_only_a_person_s_passkey_gives_it(
    tmp_path: Path,
) -> None:
    """Off, a list for a machine the fleet holds is admitted with no approval; on, an agent's waits, a first list for a
    machine not yet held does not, the agent cannot give the approval, and the person's passkey admits it. The fleet
    is read for a request that gives repos alone."""
    fleet = [UNOPTED]
    read_for: list[str] = []

    async def read() -> approvals.Fleet:
        read_for.append("read")
        return fleet[0]

    async with _service(tmp_path, read) as service:
        soft = Soft()
        await _enrolled(service, soft)
        unopted = await service.ask("deploy", LAPTOP, request_id="d1", names=["beta"], repos="a,b")
        fleet[0] = HELD
        approval = _approval(await service.ask("deploy", AGENT, request_id="a1", names=["alpha"], repos="a,b"))
        first = await service.ask("deploy", AGENT, request_id="a2", names=["gamma"], repos="c")
        plain = await service.ask("deploy", AGENT, request_id="a3", names=["delta"])
        challenge = await _challenge(service, approval)
        by_agent = await service.ask(
            approvals.APPROVE, _caller("agent1"), approval=approval, response=soft.asserted(challenge, 0)
        )
        given = await _approve(service, approval, soft.asserted(challenge, 0))
        acts = await service.rows("SELECT outcome, approval, detail FROM audit WHERE operation = 'deploy'")
    assert unopted["result"] == {"id": service.unit.started[0], "state": "running"}
    assert first["result"] == {"id": service.unit.started[1], "state": "running"}
    assert plain["result"] == {"id": service.unit.started[2], "state": "running"} and len(read_for) == 3
    assert _code(by_agent) == "method.not_admitted"
    assert given["result"] == {"approval": approval, "id": service.unit.started[3], "state": "running"}
    assert (approvals.REQUIRED, approval, "repositories") in acts


# A device as admission seats it, the bridge's set narrowed by its kind, with the verbs' operations; an agent's tool's
# refusals held at the API.
SEATS = admission.table({})
AGENT_SEAT = api.Caller(
    SEATS[Role.BRIDGE, admission.Kind.AGENT] | {"vm.destroy", "deploy"}, 1000, Role.BRIDGE, "agent1", agent=True
)
LAPTOP_SEAT = api.Caller(
    SEATS[Role.BRIDGE, admission.Kind.COMPUTER] | {"vm.destroy", "deploy"}, 1000, Role.BRIDGE, "laptop1"
)


def _facts(reply: Mapping[str, object]) -> dict[str, object]:
    error = reply["error"]
    assert isinstance(error, dict) and error["data"]["code"] == approvals.REQUIRED, reply
    return {**error["data"], "message": error["message"]}


@pytest.mark.anyio
async def test_an_agent_s_listed_request_answers_its_approval_and_a_named_create_or_configure_is_admitted_at_once(
    tmp_path: Path,
) -> None:
    """X22's shape: a destroy and a fleet-wide deploy with no names each answer approval.required with the approval's
    server-minted ID, its page, the operation and its digest, and a sentence that a person approves and an agent
    cannot; a create and a configure of named VMs are admitted at once. A field naming an approval or its state is
    dropped by the decode, never read: the request still waits, a repeat answering the same approval."""
    async with _service(tmp_path) as service:
        destroy = _facts(await service.ask("vm.destroy", AGENT_SEAT, request_id="a1", names=["alpha"]))
        fleet = _facts(await service.ask("deploy", AGENT_SEAT, request_id="a2", only="configure"))
        smuggled = [
            _facts(await service.ask("vm.destroy", AGENT_SEAT, request_id="a1", names=["alpha"], **extra))
            for extra in ({"approve": True}, {"state": "approved"}, {"approved": True, "approval": destroy["approval"]})
        ]
        fresh = _facts(await service.ask("deploy", AGENT_SEAT, request_id="a3", only="configure", approve=True))
        created = await service.ask("deploy", AGENT_SEAT, request_id="a4", names=["gamma"])
        configured = await service.ask("deploy", AGENT_SEAT, request_id="a5", names=["alpha"], only="configure")
        stored = dict(await service.rows("SELECT id, digest FROM approvals"))
        own = await service.ask(approvals.READ, AGENT_SEAT, approval=destroy["approval"], state="approved")
    for facts, method in ((destroy, "vm.destroy"), (fleet, "deploy"), (fresh, "deploy")):
        approval = str(facts["approval"])
        assert facts["link"] == f"{ORIGIN}{approvals.PAGE}{approval}" and facts["operation"] == method, facts
        assert facts["digest"] == bytes(stored[approval]).hex(), facts
        assert "a person approves it on the page or at a terminal, and an agent cannot" in str(facts["message"])
    assert smuggled == [destroy] * 3 and len(stored) == 3
    assert created["result"] == {"id": service.unit.started[0], "state": "running"}
    assert configured["result"] == {"id": service.unit.started[1], "state": "running"}
    assert _code(own) == f"{approvals.READ}:unknown"


@pytest.mark.anyio
async def test_the_person_s_approval_moves_it_to_approved_and_the_agent_s_poll_reads_it_with_its_job(
    tmp_path: Path,
) -> None:
    """The agent polls its own approval by its ID, auditing nothing: pending with its page, then, once a person's
    passkey approved it (the agent's own approving call refused at admission), approved with its job, which
    runs confirmed by the names the person typed. An unknown ID, another device's approval and one expired unsigned
    are refused alike, saying nothing of which; a person's computer, which approves it, reads the agent's approval as
    the agent does, never told it was never made (card L10/L38, found live at L43's sitting)."""
    async with _service(tmp_path) as service:
        soft = Soft()
        await _enrolled(service, soft)
        asked = await service.ask("vm.destroy", AGENT_SEAT, request_id="a1", names=["alpha"])
        approval = str(_facts(asked)["approval"])
        audited = len(await service.rows("SELECT seq FROM audit"))
        pending = await service.ask(approvals.READ, AGENT_SEAT, approval=approval)
        polled = len(await service.rows("SELECT seq FROM audit")) - audited
        by_person = await service.ask(approvals.READ, LAPTOP_SEAT, approval=approval)
        challenge = await _challenge(service, approval)
        by_agent = await service.ask(approvals.APPROVE, AGENT_SEAT, approval=approval, response="{}")
        given = await _approve(service, approval, soft.asserted(challenge, 0), confirm="alpha")
        approved = await service.ask(approvals.READ, AGENT_SEAT, approval=approval)
        person_after = await service.ask(approvals.READ, LAPTOP_SEAT, approval=approval)
        theirs = await _destroy(service, "p1")
        not_its_own = await service.ask(approvals.READ, AGENT_SEAT, approval=theirs)
        their_own = await service.ask(approvals.READ, LAPTOP_SEAT, approval=theirs)
        unknown = await service.ask(approvals.READ, AGENT_SEAT, approval="0" * 32)
        late = _facts(await service.ask("vm.destroy", AGENT_SEAT, request_id="a2", names=["beta"]))["approval"]
        service.clock[0] += approvals.TTL
        expired = await service.ask(approvals.READ, AGENT_SEAT, approval=late)
        job = str(given["result"]["id"]) if isinstance(given["result"], dict) else ""
        inputs = json.loads((tmp_path / "state" / "jobs" / job / jobs.INPUTS).read_text())
    shown = pending["result"]
    assert isinstance(shown, dict) and polled == 0, pending
    assert shown["state"] == approvals.PENDING and shown["link"] == f"{ORIGIN}{approvals.PAGE}{approval}"
    assert shown["expires_at"] == NOW + approvals.TTL
    assert shown["operation"]["machines"] == [{"name": "alpha", "identity": FLEET["alpha"].identity, "vmid": 4010}]
    assert _code(by_agent) == "method.not_admitted"
    assert not {approvals.GET, approvals.APPROVE} & AGENT_SEAT.methods and approvals.READ in AGENT_SEAT.methods
    assert approved["result"] == {
        "approval": approval,
        "operation": shown["operation"],
        "digest": shown["digest"],
        "state": approvals.APPROVED,
        approvals.JOB: job,
        "job_state": "running",
    }
    assert inputs["arguments"]["confirm"] == "alpha" and inputs["machines"] == shown["operation"]["machines"]
    assert _code(not_its_own) == _code(unknown) == _code(expired) == "approval.unknown"
    assert isinstance(their_own["result"], dict) and their_own["result"]["state"] == approvals.PENDING
    assert (by_person["result"], person_after["result"]) == (shown, approved["result"]), (by_person, person_after)


PAGE_SEAT = api.Caller(SEATS[Role.SERVICE, None] | {"vm.destroy", "settings"}, None, Role.SERVICE, "laptop1")


def _listed(reply: Mapping[str, object]) -> list[dict[str, object]]:
    result = reply.get("result")
    assert isinstance(result, dict), reply
    return list(result["approvals"])


@pytest.mark.anyio
async def test_a_person_s_computer_lists_the_approvals_that_wait_newest_first_and_no_other_device_does(
    tmp_path: Path,
) -> None:
    """approval.list answers a computer's page what waits for a person, each with what it signs and who asked it,
    pending, unexpired (one lapsed though not yet swept too) and of an asker not revoked alone, read-only, and a revoked
    asker's approval unknown to a refusal; an agent's or an editor's device, or a revoked computer, is refused it and
    approval.refuse alike, the approval still waiting. A deploy that waits is listed with the names and the host it
    asks, a VM the fleet does not hold yet among them."""

    async def machines(verb: str, given: Mapping[str, object]) -> Sequence[approvals.Machine]:
        return [] if verb == "deploy" else _reached(given)

    async with _service(tmp_path, machines=machines) as service:
        soft = Soft()
        await _enrolled(service, soft)
        given = await _destroy(service, "r1", name="gamma")
        await _approve(service, given, soft.asserted(await _challenge(service, given), 0))
        await _destroy(service, "r2", name="beta")
        service.clock[0] += approvals.TTL // 2
        older = _facts(await service.ask("vm.destroy", AGENT_SEAT, request_id="a1", names=["alpha"]))["approval"]
        service.clock[0] += approvals.TTL // 2
        newer = await _destroy(service, "r3", name="beta")
        audited = await service.rows("SELECT count(*) FROM audit")
        listed = _listed(await service.ask(approvals.WAITING, PAGE_SEAT))
        unchanged = await service.rows("SELECT count(*) FROM audit")
        service.clock[0] += approvals.TTL // 2
        lapsed = _listed(await service.ask(approvals.WAITING, PAGE_SEAT))
        fresh = _facts(await service.ask("vm.destroy", AGENT_SEAT, request_id="a2", names=["delta"]))["approval"]
        await service.write("UPDATE devices SET revoked_at = 1 WHERE name = 'agent1'")
        unasked = _listed(await service.ask(approvals.WAITING, PAGE_SEAT))
        orphaned = await service.ask(approvals.REFUSE, PAGE_SEAT, approval=fresh, request_id="b" * 32)
        refusal = {"approval": newer, "request_id": "d" * 32}
        others = [
            await service.ask(method, dataclasses.replace(PAGE_SEAT, device=device), **given)
            for device in ("agent1", "editor1", "nobody")
            for method, given in ((approvals.WAITING, {}), (approvals.REFUSE, refusal))
        ]
        await service.write("UPDATE devices SET revoked_at = 1 WHERE name = 'phone1'")
        phone = dataclasses.replace(PAGE_SEAT, device="phone1")
        revoked = [await service.ask(approvals.WAITING, phone), await service.ask(approvals.REFUSE, phone, **refusal)]
        still = await service.rows("SELECT state FROM approvals WHERE id = ?", newer)
        await service.ask("deploy", LAPTOP_SEAT, request_id="s1", names=["zeta"], start=True, host="lab")
        waits = _listed(await service.ask(approvals.WAITING, PAGE_SEAT))
        [deploy] = [item for item in waits if item["reason"] == START]
    assert [item["approval"] for item in listed] == [newer, older] and audited == unchanged
    assert [item["approval"] for item in lapsed] == [item["approval"] for item in unasked] == [newer]
    assert _code(orphaned) == "approval.unknown"
    assert listed[1] == {
        "approval": older,
        "asked_at": NOW + approvals.TTL // 2,
        "expires_at": NOW + approvals.TTL // 2 + approvals.TTL,
        "reason": str(approvals.Reason.DESTROY),
        "operation": {"method": "vm.destroy", "verb": "destroy", "names": ["alpha"], "host": None},
        "asker": {"device": "agent1", "kind": "agent"},
    }
    assert listed[0]["asker"] == {"device": "laptop1", "kind": "computer"}
    assert deploy["operation"] == {"method": "deploy", "verb": "deploy", "names": ["zeta"], "host": "lab"}
    assert [_code(each) for each in (*others, *revoked)] == ["method.not_admitted"] * 8
    assert still == [("pending",)]
    seats = admission.table({})
    assert [seat for seat, methods in seats.items() if {approvals.WAITING, approvals.REFUSE} & methods] == [
        (Role.SERVICE, None)
    ]


@pytest.mark.anyio
async def test_a_refusal_ends_a_waiting_approval_with_no_passkey_starts_nothing_and_its_asker_reads_refused(
    tmp_path: Path,
) -> None:
    """A computer's page refuses an agent's destroy with no passkey: the approval is consumed with one audit row, the
    refuser's device and the asker as its subject, and nothing starts. It can no longer be shown or approved, the
    agent reads it refused, never told by whom, and its repeat of the request is answered approval.refused (another
    request under its ID request.reused, as before). The same refusal sent again under its ID is answered as the first
    was, writing nothing; under another ID it is approval.unknown."""
    async with _service(tmp_path) as service:
        soft = Soft()
        await _enrolled(service, soft)
        asked = await service.ask("vm.destroy", AGENT_SEAT, request_id="a1", names=["alpha"])
        approval = str(_facts(asked)["approval"])
        challenge = await _challenge(service, approval)
        refused = await service.ask(approvals.REFUSE, PAGE_SEAT, approval=approval, request_id="c" * 32)
        shown = await service.ask(approvals.GET, PAGE_SEAT, approval=approval)
        approved = await _approve(service, approval, soft.asserted(challenge, 0), confirm="alpha")
        read = await service.ask(approvals.READ, AGENT_SEAT, approval=approval)
        again = await service.ask("vm.destroy", AGENT_SEAT, request_id="a1", names=["alpha"])
        other = await service.ask("vm.destroy", AGENT_SEAT, request_id="a1", names=["beta"])
        retried = await service.ask(approvals.REFUSE, PAGE_SEAT, approval=approval, request_id="c" * 32)
        twice = await service.ask(approvals.REFUSE, PAGE_SEAT, approval=approval, request_id="d" * 32)
        state = await service.rows("SELECT state FROM approvals WHERE id = ?", approval)
        rows = await service.rows(
            "SELECT devices.name, subject, outcome FROM audit JOIN devices ON devices.id = audit.device"
            " WHERE outcome = ? AND approval = ? ORDER BY seq",
            approvals.REFUSED,
            approval,
        )
        made = await service.rows("SELECT id FROM jobs")
    assert refused == retried == {"result": {"approval": approval, "state": approvals.REFUSED_STATE}}
    assert _code(other) == "request.reused"
    assert _code(shown) == _code(approved) == _code(twice) == "approval.unknown"
    assert state == [(approvals.CONSUMED,)] and made == [] and service.unit.started == []
    said = read["result"]
    assert isinstance(said, dict) and said["state"] == approvals.REFUSED_STATE
    assert not {approvals.JOB, "job_state", "link", "refused"} & said.keys() and "laptop1" not in json.dumps(said)
    error = again["error"]
    assert isinstance(error, dict) and error["data"] == {"code": approvals.REFUSED, "approval": approval}
    assert rows == [("laptop1", "agent1", approvals.REFUSED), ("agent1", None, approvals.REFUSED)]


@pytest.mark.anyio
async def test_only_a_waiting_approval_is_refused_and_never_under_a_retire_s_hold(tmp_path: Path) -> None:
    """An expired approval, one approved for its asker's repeat, one its job consumed and one already refused are each
    approval.unknown to a refusal, as it was, each under its own request ID; while a retire holds the controller, a
    waiting one is controller.held, still pending."""
    async with _service(tmp_path) as service:
        soft = Soft()
        await _enrolled(service, soft)

        async def given(approval: str) -> None:
            await _approve(service, approval, soft.asserted(await _challenge(service, approval), 0))

        expired = await _destroy(service, "r1", name="alpha")
        service.clock[0] += approvals.TTL
        lapsed = await service.ask(approvals.REFUSE, PAGE_SEAT, approval=expired, request_id="f" * 32)
        setting = {"name": approvals.CLI, "value": "page"}
        setter = dataclasses.replace(LAPTOP, methods=LAPTOP.methods | {settings.SET})
        marked = _approval(await service.ask(settings.SET, setter, request_id="r2", **setting))
        await given(marked)
        consumed = await _destroy(service, "r3", name="beta")
        await given(consumed)
        refused = await _destroy(service, "r4", name="gamma")
        await service.ask(approvals.REFUSE, PAGE_SEAT, approval=refused, request_id="e" * 32)
        held = await _destroy(service, "r5", name="delta")
        holding = "INSERT INTO settings (name, value, changed_at) VALUES (?, 'laptop2', 0)"
        said, kept = {}, {}
        for number, approval in enumerate((expired, marked, consumed, refused, held), 1):
            if approval == held:
                await service.write(holding, jobs.HOLD)
            before = await service.rows("SELECT state, consumed_at FROM approvals WHERE id = ?", approval)
            reply = await service.ask(approvals.REFUSE, PAGE_SEAT, approval=approval, request_id=f"{number:032x}")
            after = await service.rows("SELECT state, consumed_at FROM approvals WHERE id = ?", approval)
            said[approval], kept[approval] = _code(reply), before == after
        rows = await service.rows("SELECT approval FROM audit WHERE operation = ?", approvals.REFUSE)
    assert _code(lapsed) == "approval.unknown"
    assert said == {
        expired: "approval.unknown",
        marked: "approval.unknown",
        consumed: "approval.unknown",
        refused: "approval.unknown",
        held: api.HELD,
    }
    assert all(kept.values()) and rows == [(refused,)]


@pytest.mark.anyio
async def test_an_approval_given_while_the_job_socket_is_stopped_stays_pending_and_one_a_busy_start_spent_says_so(
    tmp_path: Path,
) -> None:
    """Review 551's M1 and L1 on the approve road: while the updater's switch has the job socket stopped, a verified
    approval is refused controller.busy at its job's admission, no job made, and stays pending for the next touch; a
    start refused busy after its admission (the socket stopped between the two) spends it, bound to the release it was
    given on, and says so to the person approving and to the device that asked, whose read names it beside its job.
    One that computer's typed names gave is spent and said alike, each with its row of the trail."""
    async with _service(tmp_path) as service:
        soft = Soft()
        await _enrolled(service, soft)
        approval = await _destroy(service, "r1")
        service.unit.stopped = True
        busy = await _approve(service, approval, soft.asserted(await _challenge(service, approval), 0))
        pending = await service.ask(approvals.READ, LAPTOP_SEAT, approval=approval)
        made = await service.rows("SELECT id FROM jobs")
        service.unit.stopped, service.unit.refusing = False, True
        spent = await _approve(service, approval, soft.asserted(await _challenge(service, approval), 0))
        [(job,)] = await service.rows("SELECT id FROM jobs")
        for _ in range(500):
            read = await service.ask(approvals.READ, LAPTOP_SEAT, approval=approval)
            if isinstance(read["result"], dict) and read["result"]["job_state"] == "lost":
                break
            await asyncio.sleep(0.01)
        cli = "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, 0)"
        await service.write(cli, approvals.CLI, '"typed:laptop1"')
        typed = await service.ask("vm.destroy", LAPTOP, request_id="t1", names=["beta"], confirm="beta")
        [given] = await service.rows("SELECT id, approval FROM jobs WHERE request_id = 't1'")
        trail = await service.rows(
            "SELECT operation, job, approval FROM audit WHERE outcome = ? ORDER BY seq", approvals.SPENT
        )
    assert _code(typed) == approvals.SPENT
    assert trail == [(approvals.APPROVE, job, approval), ("vm.destroy", *given)]
    assert (_code(busy), made) == (api.BUSY, [])
    assert isinstance(pending["result"], dict) and pending["result"]["state"] == approvals.PENDING
    assert _code(spent) == approvals.SPENT and spent["error"]["message"] == approvals.REFUSALS[approvals.SPENT].message
    shown = read["result"]
    assert isinstance(shown, dict) and (shown["state"], shown[approvals.JOB]) == (approvals.APPROVED, job)
    assert (shown["job_state"], shown["refused"]) == ("lost", approvals.SPENT)


@pytest.mark.anyio
async def test_an_agent_s_creates_past_agents_vm_cap_are_refused_at_admission_from_the_job_rows(
    tmp_path: Path,
) -> None:
    """The cap counts, from the job rows, the VMs agents' devices asked to make that the fleet still holds or whose job
    is open, names compared exactly; a create past it is refused agents.cap, audited, nothing started, a listed one at
    the ask and at its approval; a held VM's configure, a person's create and a repeat are not; a VM a destroy deleted
    after it lowers the count; unread, every name counts; 0 is no cap; an agent's nameless create is refused before
    all."""
    held: list[frozenset[str] | None] = [frozenset({"alpha", "beta", "my-vm"})]
    most = [2]

    async def capped() -> int:
        return most[0]

    async def holds() -> frozenset[str] | None:
        return held[0]

    async with _service(tmp_path, cap=jobs.Cap(capped, holds)) as service:
        soft = Soft()
        await _enrolled(service, soft)

        async def create(request: str, *names: str, caller: api.Caller = AGENT_SEAT, **more: object) -> object:
            return _code(await service.ask("deploy", caller, request_id=request, names=list(names), **more))

        said = [
            await create("a1", "gamma"),
            await create("a2", "delta"),
            await create("a3", "epsilon"),
            await create("a1", "gamma"),
            await create("a4", "alpha"),
            await create("a9", "my-vm"),
            await create("p1", "zeta", caller=LAPTOP),
            await create("u1"),
            await create("u2", only="provision"),
            await create("p0", caller=LAPTOP),
        ]
        started = len(service.unit.started)
        held[0] = frozenset({"alpha", "beta", "gamma"})
        await service.write("UPDATE jobs SET state = 'failed' WHERE request_id = 'a2'")
        await _job(service, "d2", "vm.destroy", "delta")
        listed = _facts(await service.ask("deploy", AGENT_SEAT, request_id="a6", names=["eta"], start=True))
        said.append(await create("a5", "epsilon"))
        held[0] = frozenset({"alpha", "beta", "gamma", "epsilon"})
        waiting = str(listed["approval"])
        said.append(_code(await _approve(service, waiting, soft.asserted(await _challenge(service, waiting), 0))))
        said.append(await create("a10", "kappa", start=True))
        person = _facts(await service.ask("deploy", LAPTOP, request_id="p2", names=["iota"], start=True))
        waiting = str(person["approval"])
        said.append(_code(await _approve(service, waiting, soft.asserted(await _challenge(service, waiting), 0))))
        held[0] = None
        said.append(await create("a7", "beta"))
        most[0] = 0
        said.append(await create("a8", "theta"))
        acts = await service.rows("SELECT outcome FROM audit WHERE outcome = ?", jobs.CAP)
        asked = await service.rows("SELECT count(*) FROM approvals")
        made = await service.rows("SELECT request_id, creates FROM jobs WHERE creates IS NOT NULL ORDER BY request_id")
    assert said[:10] == [None, None, jobs.CAP, None, None, None, None, jobs.UNNAMED, jobs.UNNAMED, None]
    assert said[10:] == [None, jobs.CAP, jobs.CAP, None, jobs.CAP, None]
    assert started == 6 and len(acts) == 4 and asked == [(2,)]
    assert made == [("a1", '["gamma"]'), ("a2", '["delta"]'), ("a5", '["epsilon"]'), ("a8", '["theta"]')]


@pytest.mark.anyio
async def test_two_agent_creates_asked_at_once_at_cap_1_admit_one(tmp_path: Path) -> None:
    """The count is read in the transaction that writes the job (review 542's F1): two creates at once, one admitted."""

    async def one() -> int:
        return 1

    async def holds() -> frozenset[str] | None:
        return frozenset()

    async with _service(tmp_path, cap=jobs.Cap(one, holds)) as service:
        both = await asyncio.gather(
            service.ask("deploy", AGENT_SEAT, request_id="a1", names=["gamma"]),
            service.ask("deploy", AGENT_SEAT, request_id="a2", names=["delta"]),
        )
        made = await service.rows("SELECT creates FROM jobs WHERE creates IS NOT NULL")
    assert sorted(str(_code(each)) for each in both) == ["None", jobs.CAP] and len(made) == 1


class _Fleet:
    """The cap's reads of the fleet, stood in: the setting's most and the names the listing holds, as a test sets; a
    read waits on held_back where it is set, holding what it read."""

    def __init__(self, most: int, held: frozenset[str]) -> None:
        self.most, self.held = most, held
        self.held_back: asyncio.Event | None = None

    async def read_most(self) -> int:
        return self.most

    async def read_held(self) -> frozenset[str] | None:
        read, waiting = self.held, self.held_back
        if waiting is not None:
            self.held_back = None
            await waiting.wait()
        return read

    def cap(self) -> jobs.Cap:
        return jobs.Cap(self.read_most, self.read_held)


async def _job(service: Service, job: str, kind: str, name: str, state: str = jobs.SUCCEEDED) -> None:
    await service.write(
        "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at) VALUES (?, ?, ?, ?, ?, 0)",
        job,
        kind,
        state,
        job,
        json.dumps({"names": [name], "confirm": name}),
    )


async def _counted(service: Service, fleet: _Fleet) -> list[str]:
    capped = jobs.Capped(fleet.most, fleet.held, (), frozenset({"vm.destroy"}), frozenset({"deploy"}))
    return await service.store.write(lambda connection: sorted(jobs._agents_made(capped, connection)))


@pytest.mark.anyio
async def test_every_ended_create_counts_until_a_later_destroy_of_it_succeeds_whatever_the_listing_says(
    tmp_path: Path,
) -> None:
    """X30's case 2 and reviews 569's H2 and M2 and 575's H1 (card L30b): a create counts from its ask whatever its run
    ended in, the listing lagging its clone, holding it or lacking it after; only a destroy that succeeded after it, not
    a failed one or one before it, frees it, so a person's VM made later under its name is not the agents'."""
    fleet = _Fleet(3, frozenset())
    async with _service(tmp_path, cap=fleet.cap()) as service:
        await _job(service, "d0", "vm.destroy", "kappa")

        async def create(request: str, name: str, ended: str | None = None) -> object:
            said = _code(await service.ask("deploy", AGENT_SEAT, request_id=request, names=[name]))
            if ended is not None:
                await service.write("UPDATE jobs SET state = ? WHERE request_id = ?", ended, request)
            return said

        said = [await create("a1", "kappa", "cancelled"), await create("a2", "lam", "failed")]
        said += [await create("a3", "mu", "lost"), await create("a4", "nu")]
        fleet.held = frozenset({"kappa", "lam", "mu"})
        said.append(await create("a5", "nu"))
        fleet.held = frozenset()
        said.append(await create("a6", "nu"))
        await _job(service, "d1", "vm.destroy", "lam", "failed")
        said.append(await create("a7", "nu"))
        await _job(service, "d2", "vm.destroy", "kappa")
        said.append(await create("a8", "nu"))
        fleet.held = frozenset({"kappa", "lam", "mu"})
        counted = await _counted(service, fleet)
    assert said == [None, None, None, jobs.CAP, jobs.CAP, jobs.CAP, jobs.CAP, None]
    assert counted == ["lam", "mu", "nu"]


@pytest.mark.anyio
async def test_a_create_whose_record_says_it_started_no_clone_frees_its_names_at_its_end(tmp_path: Path) -> None:
    """Card L30c: at a create's end its names its job's exit record says no clone was sent for (none in `cloning` or
    `sent`, no machine held) are freed, said in the close's audit row, and count again once made again (review 598's
    L4); one whose clone was sent and failed, one that holds a VM it adopted, and one whose job wrote no word of its
    clones (the unit's word alone, or no record) still count."""
    fleet = _Fleet(1, frozenset())
    async with _service(tmp_path, cap=fleet.cap()) as service:
        assert service.work is not None

        async def create(request: str, name: str, record: dict[str, object] | None) -> object:
            said = _code(await service.ask("deploy", AGENT_SEAT, request_id=request, names=[name]))
            if said is None:
                job = str((await service.rows("SELECT id FROM jobs WHERE request_id = ?", request))[0][0])
                if record is not None:
                    (tmp_path / "state" / "jobs" / job / runs_job.RECORD).write_text(json.dumps(record))
                service.unit.refused.add(job)
                assert service.work is not None
                await service.work.settle(job)
            return said

        making = {"making:0123456789abcdef": "alpha"}
        nothing = {"outcome": "failed", "cloning": {}, "sent": [], "making": making, "names": {}}
        failed = {"outcome": "failed", "cloning": {}, "sent": ["beta"], "names": {}}
        said = [await create("a1", "alpha", nothing), await create("a2", "alpha", None)]
        said.append(await create("a3", "beta", failed))
        fleet.most = 9
        said.append(await create("a4", "beta", failed))
        adopted = {"outcome": "succeeded", "cloning": {}, "sent": [], "names": {"id-g": "gamma"}}
        said.append(await create("a5", "gamma", adopted))
        said.append(await create("a6", "delta", {"outcome": "failed"}))
        said.append(await create("a7", "eps", None))
        counted = await _counted(service, fleet)
        freed = await service.rows("SELECT request_id, freed FROM jobs WHERE freed IS NOT NULL")
        told = await service.rows("SELECT detail FROM audit WHERE detail LIKE 'freed%'")
    assert said == [None, None, jobs.CAP, None, None, None, None]
    assert counted == ["alpha", "beta", "delta", "eps", "gamma"]
    assert freed == [("a1", '["alpha"]')] and told == [("freed: alpha",)]


@pytest.mark.anyio
async def test_a_listing_read_before_another_ask_s_never_lets_a_create_past_the_cap(tmp_path: Path) -> None:
    """Review 575's P1 (card L30b): a create's listing read held back past another ask that read the listing holding a
    cancelled create's VM is judged after it; the cancelled create counts all the same, and the late create is
    refused."""
    fleet = _Fleet(1, frozenset())
    async with _service(tmp_path, cap=fleet.cap()) as service:
        first = _code(await service.ask("deploy", AGENT_SEAT, request_id="r1", names=["x"]))
        await service.write("UPDATE jobs SET state = 'cancelled' WHERE request_id = 'r1'")
        fleet.held_back = asyncio.Event()
        released = fleet.held_back
        late = asyncio.ensure_future(service.ask("deploy", AGENT_SEAT, request_id="r2", names=["y"]))
        while fleet.held_back is not None:
            await asyncio.sleep(0)
        fleet.held = frozenset({"x"})
        between = _code(await service.ask("deploy", AGENT_SEAT, request_id="r3", names=["z"]))
        released.set()
        after = _code(await late)
        made = await service.rows("SELECT request_id, creates FROM jobs WHERE creates IS NOT NULL ORDER BY rowid")
    assert [first, between, after] == [None, jobs.CAP, jobs.CAP]
    assert made == [("r1", '["x"]')]


@pytest.mark.anyio
async def test_the_cap_compares_names_as_the_vms_they_name_and_a_destroyed_name_is_a_create_until_made_again(
    tmp_path: Path,
) -> None:
    """Reviews 569's H1 and H2 and 575's M1 (card L30b), under card L37's ruling (finding 17): a run refuses a name a
    VM's differs from only in case (fleet.CASED), so the cap folds case: Mine and MINE beside an agent's mine count as
    mine, never two more creates past the cap, and Web beside the fleet's web is no create; a name the listing holds
    past a destroy of it that succeeded is a create until a job, anyone's, made it again, so a person's VM made again
    is a configure."""
    fleet = _Fleet(1, frozenset({"web", "pers"}))
    async with _service(tmp_path, cap=fleet.cap()) as service:

        async def create(request: str, name: str, **more: object) -> object:
            return _code(await service.ask("deploy", AGENT_SEAT, request_id=request, names=[name], **more))

        said = [await create(f"c{index}", name) for index, name in enumerate(["mine", "Mine", "MINE", "Web", "WEB"])]
        fleet.most = 2
        await _job(service, "d1", "vm.destroy", "web")
        await _job(service, "d2", "vm.destroy", "pers")
        await _job(service, "p2", "deploy", "pers")
        said.append(await create("c5", "web"))
        said.append(await create("c6", "pers", only="configure"))
        said.append(await create("c7", "other"))
        made = await service.rows("SELECT request_id, creates FROM jobs WHERE creates IS NOT NULL ORDER BY rowid")
        counted = await _counted(service, fleet)
    assert said == [None, None, None, None, None, None, None, jobs.CAP], said
    assert made == [("c0", '["mine"]'), ("c1", '["Mine"]'), ("c2", '["MINE"]'), ("c5", '["web"]')], made
    assert sorted({name.casefold() for name in counted}) == ["mine", "web"], counted


@pytest.mark.anyio
async def test_each_refusal_of_an_agent_s_is_one_row_of_the_trail_whichever_wrote_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reviews 569's M3 and 575's M2 (card L30b), through the service's own api and trail: the cap at the ask, a lock at
    admission, a sign-in's refusal and a setting's at its check and at its write, each written by its handler, and a
    deploy that names nothing, written by the dispatch, are one row each, the dispatch's minute passed between."""
    fleet = _Fleet(1, frozenset())
    checking, calls = settings._check, [0]

    def check(given: Mapping[str, object], agent: bool = False) -> str | None:
        calls[0] += 1
        return settings.VALUE if given.get("name") == "vm_cores" and calls[0] > 1 else checking(given, agent=agent)

    monkeypatch.setattr(settings, "_check", check)
    async with _service(tmp_path, cap=fleet.cap(), signing=True) as service:
        now = [0.0]
        service.api.clock = lambda: now[0]
        seat = dataclasses.replace(AGENT_SEAT, methods=AGENT_SEAT.methods | {settings.SET})
        asks = [
            ("deploy", {"names": ["one"]}),
            ("deploy", {"names": ["two"]}),
            ("deploy", {"names": ["one"]}),
            ("deploy", {}),
            (signins.START, {"machine": "in-one"}),
            (signins.START, {"machine": "in-one"}),
            (settings.SET, {"name": "vm_user", "value": "someone"}),
            (settings.SET, {"name": "vm_cores", "value": "4"}),
        ]
        said = []
        for index, (method, given) in enumerate(asks):
            calls[0] = 0
            said.append(_code(await service.ask(method, seat, request_id=f"w{index}", **given)))
            now[0] += api.SAID_EVERY
        rows = await service.rows(
            "SELECT audit.operation, audit.outcome, count(*) FROM audit JOIN devices ON devices.id = audit.device "
            "WHERE devices.name = 'agent1' AND audit.outcome NOT IN ('admitted', 'starting') "
            "GROUP BY audit.operation, audit.outcome ORDER BY min(audit.seq)"
        )
    assert said == [None, jobs.CAP, "lock.held", jobs.UNNAMED, None, signins.TAKEN, settings.AGENT, settings.VALUE]
    assert rows == [
        ("deploy", jobs.CAP, 1),
        ("deploy", "lock.held", 1),
        ("deploy", jobs.UNNAMED, 1),
        (signins.START, signins.TAKEN, 1),
        (settings.SET, settings.AGENT, 1),
        (settings.SET, settings.VALUE, 1),
    ]


@pytest.mark.anyio
async def test_an_agent_at_every_change_waits_for_each_change_and_one_at_destructive_only_for_the_list_alone(
    tmp_path: Path,
) -> None:
    """X30's case 4 and review 575's H2 (card L30b): the same requests from two agents' devices answer differently. At
    every_change a create, a named configure, a sign-in's start and each setting changed wait for a person, the reason
    change, and a dry run and a read for none; at destructive_only, the default, only the list's wait. A person's
    passkey lets each through once: the create's job admitted at the approval, the start run by its repeat, never by
    one naming another host (card B6)."""
    async with _service(tmp_path, signing=True) as service:
        soft = Soft()
        await _enrolled(service, soft)
        await service.write(
            "INSERT INTO devices (name, kind, public_key, fingerprint, added_at, approve, enrolled_by)"
            f" VALUES (?, ?, ?, ?, 0, ?, {BY_COMPUTER})",
            "agent2",
            "agent",
            "ssh-ed25519 agent2",
            "SHA256:agent2",
            approvals.EVERY,
        )
        plain = dataclasses.replace(AGENT_SEAT, methods=AGENT_SEAT.methods | {settings.SET, "status"})
        every = dataclasses.replace(plain, device="agent2")
        said: dict[str, list[object]] = {}
        replies: dict[str, list[dict[str, object]]] = {}
        for seat, cores, saves in ((plain, "4", "false"), (every, "8", "true")):
            asks = [
                ("deploy", {"names": [f"new-{seat.device}"]}),
                ("deploy", {"names": [f"old-{seat.device}"], "only": "configure"}),
                ("deploy", {"names": [f"dry-{seat.device}"], "check": True}),
                (signins.START, {"machine": f"in-{seat.device}", **({"host": "lab"} if seat is every else {})}),
                ("deploy", {"only": "configure"}),
                ("vm.destroy", {"names": ["alpha"]}),
                ("status", {}),
                (settings.SET, {"name": "vm_cores", "value": cores}),
                (settings.SET, {"name": "destroy_save_sessions", "value": saves}),
                (settings.SET, {"name": "vm_default_name", "value": f"by-{seat.device}"}),
            ]
            for index, (method, given) in enumerate(asks):
                reply = await service.ask(method, seat, request_id=f"r{index}", **given)
                replies.setdefault(str(seat.device), []).append(reply)
                said.setdefault(str(seat.device), []).append(_code(reply))
        why = await service.rows(
            "SELECT audit.detail FROM audit JOIN devices ON devices.id = audit.device "
            "WHERE devices.name = 'agent2' AND audit.outcome = ? ORDER BY audit.seq",
            approvals.REQUIRED,
        )
        create, configure, start = (_approval(replies["agent2"][index]) for index in (0, 1, 3))
        shown = (await service.ask(approvals.GET, PAGE, approval=configure))["result"]
        admitted = await _approve(service, create, soft.asserted(await _challenge(service, create), 0))
        marked = await _approve(service, start, soft.asserted(await _challenge(service, start), 1))
        elsewhere = await service.ask(signins.START, every, request_id="r3", machine="in-agent2", host="far")
        started = await service.ask(signins.START, every, request_id="r3", machine="in-agent2", host="lab")
        again = await service.ask(signins.START, every, request_id="r3", machine="in-agent2", host="lab")
        repeated = await service.ask(signins.START, plain, request_id="r3", machine="in-agent1")
        kept = await service.rows("SELECT name, value FROM settings ORDER BY name")
        query = f"SELECT outcome, {WHO} FROM audit WHERE approval = ? ORDER BY seq"
        trail = await service.rows(query, start)
    required, by_agent = approvals.REQUIRED, ("agent2", ROLE_ACCOUNTS[Role.BRIDGE])
    assert trail == [(required, *by_agent), (approvals.APPROVED, *BY_PAGE), ("admitted", *by_agent)]
    assert said["agent1"] == [None, None, None, None, required, required, None, None, None, None]
    assert said["agent2"] == [required, required, None, required, required, required, "lock.held", *[required] * 3]
    assert why == [*[("change",)] * 3, ("fleet",), ("destroy",), *[("change",)] * 3]
    assert kept == [("destroy_save_sessions", "false"), ("vm_cores", "4"), ("vm_default_name", '"by-agent1"')]
    assert isinstance(shown, dict) and shown["operation"]["machines"] == [
        {"name": "old-agent2", "identity": "identity-old-agent2", "vmid": 4100}
    ]
    assert isinstance(admitted["result"], dict) and admitted["result"]["state"] == "running", admitted
    assert marked["result"] == {"approval": start, "state": approvals.APPROVED}
    assert _code(elsewhere) == "request.reused", elsewhere
    assert isinstance(started["result"], dict) and started["result"]["state"] == "starting", started
    assert _code(again) == _code(repeated) == signins.TAKEN, (again, repeated)


TYPED = "typed:laptop1"
DEVICE, ENROL, SETTING_, CONTROLLER_ = (approvals.Reason[name] for name in ("DEVICE", "ENROL", "SETTING", "CONTROLLER"))
# Each: approvals_cli's device, the reason, the arguments, the asking device, its kind, the caller's agent flag and
# its role (the bridge's, B; the page's is the service's), and whether typed admits it with no passkey.
B = Role.BRIDGE
AT_ONCE = [
    ("laptop1", approvals.Reason.DESTROY, {"names": ["alpha"]}, "laptop1", "computer", False, B, True),
    ("laptop1", approvals.Reason.FLEET, {}, "laptop1", "computer", False, B, True),
    ("laptop1", START, {}, "laptop1", "computer", False, B, True),
    ("laptop1", REPOSITORIES, {}, "laptop1", "computer", False, B, True),
    ("laptop1", PUSH, {}, "laptop1", "computer", False, B, True),
    ("laptop1", CONTROLLER_, {}, "laptop1", "computer", False, B, True),
    ("laptop1", SETTING_, {"name": "vm_user"}, "laptop1", "computer", False, B, True),
    ("laptop1", SETTING_, {"name": approvals.CLI}, "laptop1", "computer", False, B, False),
    ("laptop1", DEVICE, {}, "laptop1", "computer", False, B, False),
    ("laptop1", ENROL, {}, "laptop1", "computer", False, B, False),
    ("laptop1", approvals.Reason.DESTROY, {}, "phone1", "computer", False, B, False),
    ("laptop1", approvals.Reason.DESTROY, {}, "laptop1", "computer", True, B, False),
    ("agent1", approvals.Reason.DESTROY, {}, "agent1", "agent", False, B, False),
    ("laptop1", approvals.Reason.DESTROY, {}, None, "computer", False, B, False),
    (None, approvals.Reason.DESTROY, {}, "laptop1", "computer", False, B, False),
    ("laptop1", approvals.Reason.DESTROY, {}, "laptop1", "computer", False, Role.SERVICE, False),
    ("laptop1", SETTING_, {"name": "vm_user"}, "laptop1", "computer", False, Role.SERVICE, False),
    ("laptop1", approvals.Reason.DESTROY, {}, "laptop1", "computer", False, Role.JOB, False),
    ("agent1", approvals.Reason.CHANGE, {}, "agent1", "agent", True, B, False),
]


def test_approvals_cli_is_page_or_one_computer_s_typed_names() -> None:
    """page is the default; typed: names the one computer, by its device as the controller's key lines name one, whose
    typed names approve with no passkey, for no agent, and never a device added or revoked or a change to approvals_cli
    itself; key is not built yet (experiment 12's second half, X12b), refused saying so at the client's typing and at
    the service."""
    from claude_vm.control.service import keyfiles, settings

    row = registry.row(approvals.CLI)
    assert (row.default, row.home, row.agent, row.form) == ("page", "fleet", False, registry.APPROVALS_CLI)
    assert all(registry.APPROVALS_CLI.allows(value) for value in ("page", TYPED, "typed:" + "a" * 40))
    for value in ("key", "typed:", "typed:Laptop1", "typed: laptop1", "typed:" + "a" * 41, "page2", "typed"):
        assert not registry.APPROVALS_CLI.allows(value), value
    assert registry.APPROVALS_CLI.pattern.endswith(keyfiles.DEVICE.pattern)
    assert "key is not built yet" in registry.APPROVALS_CLI.said and "not built yet" in row.description
    assert "not built yet" in settings.REFUSALS[settings.NOT_BUILT].message
    assert settings._check({"name": approvals.CLI, "value": "key"}) == settings.NOT_BUILT
    assert [approvals.typed_device(value) for value in ("page", TYPED, "typed:", None)] == [None, "laptop1", None, None]
    assert approvals.CLI in approvals.LISTED and approvals.ALWAYS == {DEVICE, ENROL}
    said = [approvals.admits_typed(*case[:7]) for case in AT_ONCE]
    assert said == [case[7] for case in AT_ONCE]


@pytest.mark.anyio
async def test_under_typed_the_named_computer_s_typed_names_admit_its_destroy_and_any_other_asker_waits(
    tmp_path: Path,
) -> None:
    """Under approvals_cli typed:laptop1 a destroy laptop1 asks with the names typed is admitted at once: its approval
    made and consumed in the transaction that admits the job, its audit row naming approvals_cli:typed, the job given
    what an approved destroy is, and a repeat answered with that job; one its admission refuses (busy) leaves no
    approval and no job, and its repeat runs. phone1, an agent's device, a caller with the agent flag, laptop1's page
    session and laptop1 under page each wait for a passkey; names that differ are refused by destroy's rule."""
    agent_flag = dataclasses.replace(LAPTOP, agent=True)
    page_session = dataclasses.replace(LAPTOP, role=Role.SERVICE)
    phone = _caller("phone1", Role.BRIDGE)
    async with _service(tmp_path) as service:
        under_page = await service.ask("vm.destroy", LAPTOP, request_id="p1", names=["alpha"], confirm="alpha")
        await service.write(
            "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, 0)", approvals.CLI, '"typed:laptop1"'
        )
        typed = await service.ask("vm.destroy", LAPTOP, request_id="t1", names=["alpha"], confirm="alpha")
        again = await service.ask("vm.destroy", LAPTOP, request_id="t1", names=["alpha"], confirm="alpha")
        others = [
            await service.ask("vm.destroy", caller, request_id=f"o{n}", names=["beta"], **confirmed)
            for n, (caller, confirmed) in enumerate(
                [
                    (phone, {"confirm": "beta"}),
                    (AGENT, {}),
                    (agent_flag, {"confirm": "beta"}),
                    (page_session, {"confirm": "beta"}),
                ]
            )
        ]
        differs = await service.ask("vm.destroy", LAPTOP, request_id="d1", names=["beta"], confirm="alpha")
        service.unit.stopped = True
        busy = await service.ask("vm.destroy", LAPTOP, request_id="t2", names=["beta"], confirm="beta")
        left = await service.rows("SELECT count(*) FROM approvals WHERE request_id = 't2'")
        service.unit.stopped = False
        repeat = await service.ask("vm.destroy", LAPTOP, request_id="t2", names=["beta"], confirm="beta")
        job = str(typed["result"]["id"])
        inputs = json.loads((tmp_path / "state" / "jobs" / job / jobs.INPUTS).read_text())
        [(approval, state, passkey)] = await service.rows(
            "SELECT id, state, passkey FROM approvals WHERE request_id = 't1'"
        )
        query = f"SELECT job, outcome, subject, detail, {WHO} FROM audit WHERE approval = ?"
        trail = await service.rows(query, approval)
    assert re.fullmatch("[0-9a-f]{16}", job), "an ID aw logs and aw cancel take"
    assert _code(under_page) == approvals.REQUIRED and typed["result"] == {"id": job, "state": "running"}
    assert again["result"]["id"] == job and service.unit.started == [job, repeat["result"]["id"]]
    assert [_code(reply) for reply in others] == [approvals.REQUIRED] * 4 and _code(differs) == "vm.destroy:destroy.2"
    assert (_code(busy), left) == (api.BUSY, [(0,)])
    assert (state, passkey) == (approvals.CONSUMED, None)
    said = (job, approvals.APPROVED, approvals.BY_TYPED, "destroy", *BY_LAPTOP)
    assert trail == [(job, "admitted", None, None, *BY_LAPTOP), said]
    machines = [{"name": "alpha", "identity": FLEET["alpha"].identity, "vmid": 4010}]
    assert inputs == {
        "method": "vm.destroy",
        "arguments": {"names": ["alpha"], "confirm": "alpha"},
        "approval": approval,
        "machines": machines,
    }


APP = {github_manifest.DIGEST: "d" * 64, github_manifest.PORT: 43210}
REPLACING = {**APP, github_manifest.REPLACE: True}


@pytest.mark.anyio
async def test_a_replace_of_the_github_app_waits_for_a_secret_s_approval_starts_once_and_a_make_asks_none(
    tmp_path: Path,
) -> None:
    """A start of the App's making asked to replace the App kept waits for a secret's approval, as secret.replace does,
    under the App's own verb (APP, of no machine), the page titling it; a passkey's approval starts it once, the job
    given the approval and replace, and the asker's repeat is answered with that job. A start that replaces nothing
    and a complete each start at once, asking nothing (review 591's M2). The repeat with another port, as
    `aw control app --replace` sent again would ask, is refused request.reused, nothing more started (review 631's
    L2)."""
    from claude_vm.control.service.page import deleting

    async with _service(tmp_path / "replace") as service:
        soft = Soft()
        await _enrolled(service, soft)
        approval = _approval(await service.ask(MAKE_GITHUB_APP, LAPTOP, request_id="r1", **REPLACING))
        again = _approval(await service.ask(MAKE_GITHUB_APP, LAPTOP, request_id="r1", **REPLACING))
        waiting = list(service.unit.started)
        reply = await _approve(service, approval, soft.asserted(await _challenge(service, approval), 0))
        repeat = await service.ask(MAKE_GITHUB_APP, LAPTOP, request_id="r1", **REPLACING)
        moved = await service.ask(
            MAKE_GITHUB_APP, LAPTOP, request_id="r1", **{**REPLACING, github_manifest.PORT: 43211}
        )
        [(operation, state)] = await service.rows("SELECT operation, state FROM approvals")
        query = f"SELECT outcome, detail, {WHO} FROM audit WHERE approval = ? ORDER BY seq"
        trail = await service.rows(query, approval)
        job = str(reply["result"]["id"]) if isinstance(reply["result"], dict) else ""
        inputs = json.loads((tmp_path / "replace" / "state" / "jobs" / job / jobs.INPUTS).read_text())
    kept = json.loads(str(operation))
    assert again == approval and waiting == [] and service.unit.started == [job]
    assert repeat["result"] == {"id": job, "state": "running"} and state == approvals.CONSUMED
    assert _code(moved) == "request.reused" and service.unit.started == [job]
    assert (kept["verb"], kept["machines"], kept["arguments"]) == (approvals.APP, [], REPLACING)
    assert trail[0] == (approvals.REQUIRED, str(approvals.Reason.SECRET), *BY_LAPTOP)
    assert (approvals.APPROVED, "counter 0 to 0", *BY_PAGE) in trail
    assert (inputs["arguments"], inputs["approval"]) == (REPLACING, approval)
    assert deleting.asked({"operation": kept}, "computer", NOW).title == "Replace the GitHub App?"
    assert approvals.REPLACING == github_manifest.REPLACE
    for name, method, given in (
        ("make", MAKE_GITHUB_APP, APP),
        ("kept", MAKE_GITHUB_APP, {**APP, github_manifest.REPLACE: False}),
        ("complete", COMPLETE_GITHUB_APP, {}),
    ):
        async with _service(tmp_path / name) as service:
            made = await service.ask(method, LAPTOP, request_id="m1", **given)
            asked = await service.rows("SELECT count(*) FROM approvals")
        assert (made["result"], asked) == ({"id": service.unit.started[0], "state": "running"}, [(0,)]), name


@pytest.mark.anyio
async def test_under_typed_the_named_computer_s_replace_of_the_github_app_starts_once_and_any_other_asker_waits(
    tmp_path: Path,
) -> None:
    """Under approvals_cli typed:laptop1 a replace of the App laptop1 asks is admitted at once, as its other secrets'
    are: its approval made and consumed with no passkey, its audit row naming approvals_cli:typed and a secret, a
    repeat answered with the one job; phone1, another computer, laptop1's page session and an agent's device each wait
    for a passkey."""
    phone = _caller("phone1", Role.BRIDGE)
    page_session = dataclasses.replace(LAPTOP, role=Role.SERVICE)
    async with _service(tmp_path) as service:
        await service.write(
            "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, 0)", approvals.CLI, '"typed:laptop1"'
        )
        others = [
            await service.ask(MAKE_GITHUB_APP, caller, request_id=f"o{n}", **REPLACING)
            for n, caller in enumerate([phone, page_session, AGENT])
        ]
        waiting = list(service.unit.started)
        typed = await service.ask(MAKE_GITHUB_APP, LAPTOP, request_id="t1", **REPLACING)
        again = await service.ask(MAKE_GITHUB_APP, LAPTOP, request_id="t1", **REPLACING)
        [(approval, state, passkey)] = await service.rows(
            "SELECT id, state, passkey FROM approvals WHERE request_id = 't1'"
        )
        trail = await service.rows("SELECT job, outcome, subject, detail FROM audit WHERE approval = ?", approval)
    job = str(typed["result"]["id"])
    assert [_code(reply) for reply in others] == [approvals.REQUIRED] * 3 and waiting == []
    assert again["result"] == {"id": job, "state": "running"} and service.unit.started == [job]
    assert (state, passkey) == (approvals.CONSUMED, None)
    assert trail == [(job, "admitted", None, None), (job, approvals.APPROVED, approvals.BY_TYPED, "secret")]


@pytest.mark.anyio
async def test_a_relist_spent_once_is_asked_again_when_the_same_text_widens_again(tmp_path: Path, monkeypatch) -> None:
    """Review 703's H1 (probe P1): a widening machines.yml text approved and spent, then narrowed, then sent again
    byte for byte, is a new ask with its own request_id (bootstrap's LISTING), never request.reused; a text that waits
    keeps its request, so the run after the approval spends it. The real approvals, a software passkey."""
    from claude_vm.control import bootstrap
    from claude_vm.control.client import transport
    from claude_vm.control.service import controls
    from claude_vm.fleet import export

    base, wider = "pi:\n  address: 192.0.2.40\n  user: me\n", "nas:\n  address: 192.0.2.41\n  user: me\n"
    copy, file, taken, acts = [base], [base + wider], [""], []
    folder = tmp_path / "client"
    folder.mkdir()
    monkeypatch.setattr(bootstrap.state, "folder", lambda home: folder)
    monkeypatch.setattr(bootstrap, "recorded", lambda at: {"imported_machines": taken[0]})
    monkeypatch.setattr(bootstrap, "_listed_digest", lambda home: "unread")
    monkeypatch.setattr(bootstrap, "_listed_taken", lambda at, digest: taken.__setitem__(0, digest))
    monkeypatch.setattr(bootstrap, "_wider", lambda home, sent, text: ("nas",))
    monkeypatch.setattr(export, "listed", lambda home: file[0].encode())
    monkeypatch.setattr(bootstrap.state, "read", lambda at, controller: None)

    async def relist(text: str) -> str:
        copy[0] = text
        return hashlib.sha256(text.encode()).hexdigest()

    async def widens(text: str) -> tuple[str, ...]:
        return ("nas",) if "nas" in text and "nas" not in copy[0] else ()

    async def act(caller: api.Caller, method: str, outcome: str, subject: str | None) -> None:
        acts.append(outcome)

    async with _service(tmp_path) as service:
        served = api.Api("3.1.0", (controls.listed(act, relist, service.approvals, widens),))
        caller = api.Caller(frozenset({controls.LISTED}), 1000, Role.BRIDGE, "laptop1")
        loop, asked = asyncio.get_running_loop(), []

        class Session:
            def call(self, method: str, params: dict[str, object]) -> object:
                asked.append(params["request_id"])
                said = asyncio.run_coroutine_threadsafe(served.dispatch(api.Request(method, params), caller), loop)
                refused = transport._answered(said.result())
                if refused is not None:
                    raise refused
                return said.result()["result"]

            def close(self) -> None:
                pass

        def sent() -> str:
            return bootstrap._relisted(None, "ctl", {}, connect=lambda *_: Session())  # type: ignore[arg-type]

        async def send() -> str:
            return await asyncio.to_thread(sent)

        soft = Soft()
        await _enrolled(service, soft)
        for counter in (1, 2):
            with pytest.raises(bootstrap.Refused, match="gives nas") as held:
                await send()
            approval = str(held.value).split("approval (")[1][:32]
            await _approve(service, approval, soft.asserted(await _challenge(service, approval), counter))
            assert await send() == bootstrap.LISTED_SENT and copy[0] == base + wider
            if counter == 1:
                file[0] = base
                assert await send() == bootstrap.LISTED_SENT and copy[0] == base
                file[0] = base + wider
        assert len(asked) == 5 and asked[0] == asked[1] != asked[3] == asked[4], asked
        assert not (folder / bootstrap.LISTING).read_text().count("request"), acts
