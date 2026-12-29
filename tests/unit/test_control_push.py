"""Notifications, lib/claude_vm/control/service/push.py and notices.py (docs/architecture/engine/11-control.md §16.11).

A push is one request: its message encrypted as RFC 8291 has it, held byte for byte to that RFC's own example and to
RFC 8188's, and signed by RFC 8292's VAPID, which the test checks as that RFC's own example token is checked. The
service makes one when a run a device started ends while no page of that device's shows it and /setup's notifications
are on, the store sealed or not, of its own words and the run's ID alone; a stand-in push service records each request
and the test decrypts it. push.sent, open point 17's sender, is held against a stand-in push service over HTTPS on
loopback, its name looked up to it in the test's process: nothing reaches a push service. Its allow-list is a property
over push.sent whose lookup is recorded and refused. The signing key's maker runs a stand-in systemd-creds.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import http.server
import json
import os
import socket
import ssl
import struct
import sys
import threading
import time
from collections.abc import AsyncIterator, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NoReturn, cast

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from hypothesis import example, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from pki import proxmox_pki
from servers import ThreadingServer
from test_control_signins import HELD

from claude_vm.control import names
from claude_vm.control.names import Role
from claude_vm.control.service import (
    admission,
    api,
    approvals,
    audit,
    holder,
    main,
    notices,
    push,
    settings,
    setup,
    signins,
    store,
)
from claude_vm.control.service import opened as fleet_opened
from claude_vm.runs import job as runs
from claude_vm.vendors import transport

NAME = "control.stand-in.ts.net"
ENDPOINT = "https://web.push.apple.com/QGuB9cVxH2N0iW5bqOq3"
MARK = "alpha-said-this"
# RFC 8291 section 5 and appendix A
AS_PRIVATE = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
UA_PRIVATE = "q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"
UA_PUBLIC = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
AUTH, SALT = "BTBZMqHH6r4Tts7J_aSIgg", "DGv6ra1nlYgDCS1FRnbzlw"
BODY = (
    "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl"
    "7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
)
PLAIN = b"When I grow up, I want to be a watermelon"
# RFC 8188 section 3.1
CODED_IKM = "yqdlZ-tYemfogSmv7Ws5PQ"
CODED = "I1BsxtFttlv3u_Oo94xnmwAAEAAA-NAVub2qFgBEuQKRapoZu-IxkIva3MEB1PD-ly8Thjg"
# RFC 8292 section 2.4, figure 1
VAPID_TOKEN = (
    "eyJ0eXAiOiJKV1QiLCJhbGciOiJFUzI1NiJ9.eyJhdWQiOiJodHRwczovL3B1c2guZXhhbXBsZS5uZXQiLCJleHAiOjE0NTM1MjM3NjgsInN1YiI6"
    "Im1haWx0bzpwdXNoQGV4YW1wbGUuY29tIn0.i3CYb7t4xfxCDquptFOepC9GAu_HLGkMlMuCGSK2rpiUfnK9ojFwDXb1JrErtmysazNjjvW2L9OkS"
    "SHzvoD1oA"
)
SIGNED_BY = "BA1Hxzyi1RUM1b5wjxsn7nGxAszw2u61m164i3MrAIxHF6YK5h4SDYic-dRuU_RCPCfA5aq9ojSwk5Y2EmClBPs"
VAPID_CLAIMS = {"aud": "https://push.example.net", "exp": 1453523768, "sub": "mailto:push@example.com"}
JOBS = {
    "deploy": "1a2b3c4d5e6f7a8b",
    "read": "2a2b3c4d5e6f7a8b",
    "check": "3a2b3c4d5e6f7a8b",
    "shown": "4a2b3c4d5e6f7a8b",
    "revoked": "5a2b3c4d5e6f7a8b",
    "unsubscribed": "6a2b3c4d5e6f7a8b",
    "off": "7a2b3c4d5e6f7a8b",
    "gone": "8a2b3c4d5e6f7a8b",
    "after": "9a2b3c4d5e6f7a8b",
    "failing": "0b2b3c4d5e6f7a8b",
    "other": "1b2b3c4d5e6f7a8b",
    "seen": "2b2b3c4d5e6f7a8b",
    "repos": "3b2b3c4d5e6f7a8b",
    "unanswered": "4b2b3c4d5e6f7a8b",
    "laptop": "5b2b3c4d5e6f7a8b",
    "signin": "6b2b3c4d5e6f7a8b",
    "agent_signin": "7b2b3c4d5e6f7a8b",
    "nobody_signin": "8b2b3c4d5e6f7a8b",
    "gone_signin": "9b2b3c4d5e6f7a8b",
}


def _key(private: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(push.unb64u(private), "big"), ec.SECP256R1())


def _derived(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def _opened(body: bytes, ikm: bytes) -> tuple[bytes, bytes]:
    """The receiver's side of RFC 8188, written apart from push.py: the plaintext of a body of one record, its keyid."""
    salt, (size, length) = body[:16], struct.unpack("!IB", body[16:21])
    keyid, record = body[21 : 21 + length], body[21 + length :]
    cek = _derived(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    plain = AESGCM(cek).decrypt(_derived(salt, ikm, b"Content-Encoding: nonce\x00", 12), record, None)
    assert len(record) <= size and plain.endswith(b"\x02"), "not one last record"
    return plain[:-1], keyid


def _decrypted(body: bytes, receiver: ec.EllipticCurvePrivateKey, auth: bytes) -> bytes:
    """The receiver's side of RFC 8291: the sender's key from the body's keyid, then RFC 8188's."""
    sender = body[21 : 21 + body[20]]
    shared = receiver.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), sender))
    own = receiver.public_key().public_bytes(*push.X962)
    return _opened(body, _derived(auth, shared, b"WebPush: info\x00" + own + sender, 32))[0]


def _verified(token: str, key: str) -> tuple[dict[str, object], dict[str, object]]:
    """A VAPID token's header and claims, its ES256 signature verified by key, as a push service checks it."""
    head, claims, signature = token.split(".")
    raw = push.unb64u(signature)
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), push.unb64u(key))
    encoded = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    public.verify(encoded, f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
    return json.loads(push.unb64u(head)), json.loads(push.unb64u(claims))


def test_the_body_is_rfc_8291_s_example_byte_for_byte_in_rfc_8188_s_one_record() -> None:
    receiver = push.Subscription(ENDPOINT, push.unb64u(UA_PUBLIC), push.unb64u(AUTH))
    body = push.encrypted(PLAIN, receiver, _key(AS_PRIVATE), push.unb64u(SALT))
    assert body == push.unb64u(BODY)
    assert _decrypted(body, _key(UA_PRIVATE), push.unb64u(AUTH)) == PLAIN
    coded = push.coded(b"I am the walrus", push.unb64u(CODED_IKM), push.unb64u(CODED)[:16])
    assert coded == push.unb64u(CODED) and _opened(coded, push.unb64u(CODED_IKM)) == (b"I am the walrus", b"")
    fresh = ec.generate_private_key(ec.SECP256R1())
    made = push.Subscription(ENDPOINT, fresh.public_key().public_bytes(*push.X962), os.urandom(16))
    first, second = push.encrypted(PLAIN, made), push.encrypted(PLAIN, made)
    assert first[:16] != second[:16] and first[21:86] != second[21:86]
    assert _decrypted(first, fresh, made.auth) == PLAIN
    longest = push.encrypted(b"x" * push.MOST, made)
    assert len(longest) == push.RECORD and _decrypted(longest, fresh, made.auth) == b"x" * push.MOST
    with pytest.raises(push.Unfit):
        push.encrypted(b"x" * (push.MOST + 1), made)
    with pytest.raises(push.Unfit):
        push.coded(b"x" * (push.RECORD - push.TAG), made.auth, made.auth)
    for unfit in (b"\x04" + bytes(64), made.key[:64], b"\x02" + made.key[1:33]):
        with pytest.raises(push.Unfit):
            push.encrypted(PLAIN, push.Subscription(ENDPOINT, unfit, made.auth))
    assert [push.unb64u(text) for text in ("", "AA", "AAA", "AAAA")] == [b"", b"\0", b"\0\0", b"\0\0\0"]
    for unfit_text in ("A", "AAAAA", "AA==", "A+/A", "AA A"):
        with pytest.raises(push.Unfit):
            push.unb64u(unfit_text)


def test_the_vapid_token_signs_what_rfc_8292_s_example_signs_and_verifies_by_the_key_it_names() -> None:
    assert _verified(VAPID_TOKEN, SIGNED_BY) == ({"typ": "JWT", "alg": "ES256"}, VAPID_CLAIMS)
    key = ec.generate_private_key(ec.SECP256R1())
    claims = VAPID_CLAIMS
    made = push.token(str(claims["aud"]), str(claims["sub"]), int(str(claims["exp"])), key)
    assert made.rpartition(".")[0] == VAPID_TOKEN.rpartition(".")[0]
    assert _verified(made, push.public(key)) == ({"typ": "JWT", "alg": "ES256"}, VAPID_CLAIMS)
    with pytest.raises(push.Unfit):
        push.loaded(key.private_bytes(*_PEM)[:80])
    other = ec.generate_private_key(ec.SECP384R1())
    with pytest.raises(push.Unfit):
        push.loaded(other.private_bytes(*_PEM))
    assert push.public(push.loaded(key.private_bytes(*_PEM))) == push.public(key)


_PEM = (serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


@dataclass
class PushService:
    """A stand-in push service, open point 17's send: each request recorded and answered status, or raising where
    status is an exception; the subscription a browser's push manager would make, with its keys."""

    receiver: ec.EllipticCurvePrivateKey = field(default_factory=lambda: ec.generate_private_key(ec.SECP256R1()))
    auth: bytes = field(default_factory=lambda: os.urandom(16))
    status: int | Exception | None = 201
    asked: list[push.Request] = field(default_factory=list[push.Request])

    async def __call__(self, request: push.Request) -> int:
        self.asked.append(request)
        if isinstance(self.status, Exception):
            raise self.status
        if self.status is None:
            await asyncio.Event().wait()
        return 0 if self.status is None else self.status

    def subscription(self, endpoint: str = ENDPOINT) -> dict[str, str]:
        key = push.b64u(self.receiver.public_key().public_bytes(*push.X962))
        return {"endpoint": endpoint, "p256dh": key, "auth": push.b64u(self.auth)}

    def said(self, request: push.Request) -> object:
        return json.loads(_decrypted(request.body, self.receiver, self.auth))


@dataclass
class Gone:
    """The jobs' starter: every unit gone, so a settle closes its job."""

    async def start(
        self, job: str, folder: Path, method: str, arguments: Mapping[str, object], hosts: tuple[str, ...] = ()
    ) -> None:
        return None

    def busy(self) -> bool:
        return False

    async def alive(self, job: str) -> bool:
        return False

    async def cancel(self, job: str, by: str) -> bool:
        return False


PAGE = frozenset({notices.SUBSCRIBE, notices.UNSUBSCRIBE, setup.ANSWER, setup.TASKS})
PHONE = api.Caller(PAGE, role=Role.SERVICE, device="phone1")
LAPTOP = api.Caller(PHONE.methods, role=Role.SERVICE, device="laptop1")


def _devices(connection: Any) -> None:
    for name, revoked in (("phone1", None), ("laptop1", None), ("gone1", 5)):
        connection.execute(
            "INSERT INTO devices (name, kind, node, added_at, revoked_at) VALUES (?, 'computer', ?, 0, ?)",
            (name, f"n{name}", revoked),
        )


@dataclass
class Made:
    parts: main.Parts
    folder: Path
    service: PushService

    async def ask(self, method: str, caller: api.Caller = PHONE, **given: object) -> dict[str, Any]:
        return dict(await self.parts.api.dispatch(api.Request(method, given), caller))

    async def ended(self, job: str, kind: str, device: str | None, outcome: str = "succeeded") -> None:
        """job, a run of kind device asked, its machine's words in its arguments and events, closed in outcome."""
        query = (
            "INSERT INTO jobs (id, kind, state, device, request_id, arguments, created_at) "
            "VALUES (?, ?, 'running', (SELECT id FROM devices WHERE name = ?), ?, ?, 0)"
        )
        arguments = json.dumps({"names": [MARK]})
        await self.parts.store.write(lambda connection: connection.execute(query, (job, kind, device, job, arguments)))
        (self.folder / job).mkdir()
        (self.folder / job / "events.jsonl").write_text(json.dumps({"seq": 1, "kind": "log", "text": MARK}) + "\n")
        (self.folder / job / runs.RECORD).write_text(json.dumps({"outcome": outcome}))
        assert await self.parts.jobs.settle(job) == outcome
        await asyncio.gather(*self.parts.notices.sending)


@contextlib.asynccontextmanager
async def _made(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: Any = ..., pushes: Any = ...
) -> AsyncIterator[Made]:
    """The service's parts as main.parts joins them, the push signed by key (a key of the test's where not given) and
    sent by pushes (a stand-in push service where not given), the key holder sealed."""

    async def sealed(self: holder.Holder) -> bool:
        return True

    async def held(self: holder.Holder) -> holder.Names | None:
        return None

    monkeypatch.setattr(admission, "accounts", lambda: {})
    monkeypatch.setattr(holder.Holder, "sealed", sealed)
    monkeypatch.setattr(holder.Holder, "held", held)
    folder, service = tmp_path / "jobs", PushService()
    folder.mkdir()
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(_devices)
        trail = await audit.Trail.open(opened, path=str(tmp_path / "no-journal"))
        key = ec.generate_private_key(ec.SECP256R1()) if key is ... else key
        pushes = service if pushes is ... else pushes
        parts = main.parts(
            opened, trail, NAME, "3.1.0", units=lambda grants: Gone(), folder=folder, key=key, pushes=pushes
        )
        try:
            yield Made(parts, folder, service)
        finally:
            await parts.notices.aclose()
            await parts.jobs.aclose()
            await trail.aclose()


@pytest.mark.anyio
async def test_a_run_s_end_is_one_push_the_stand_in_decrypts_made_while_the_store_is_sealed_with_no_word_of_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _made(tmp_path, monkeypatch) as made:
        tasks = await made.ask(setup.TASKS)
        line = next(one for one in tasks["result"]["tasks"] if one["task"] == setup.NOTIFICATIONS)
        assert line["status"] == str(setup.Status.NOT_STARTED)
        assert made.parts.notices.on and made.parts.page.push_key is not None
        assert "result" in await made.ask(notices.SUBSCRIBE, **made.service.subscription())
        assert "result" in await made.ask(setup.ANSWER, task=setup.NOTIFICATIONS, on="on")
        assert await made.parts.keys.sealed()
        before = time.time()
        await made.ended(JOBS["deploy"], names.DEPLOY, "phone1")
        [request] = made.service.asked
    assert request.url == ENDPOINT
    assert made.service.said(request) == {
        "web_push": 8030,
        "notification": {
            "title": "A run is done",
            "navigate": f"https://{NAME}/runs/{JOBS['deploy']}",
            "tag": JOBS["deploy"],
            "lang": "en",
        },
    }
    assert MARK.encode() not in _decrypted(request.body, made.service.receiver, made.service.auth)
    vapid = request.headers["authorization"]
    token, _, key = vapid.removeprefix("vapid t=").partition(", k=")
    assert key == made.parts.page.push_key
    head, claims = _verified(token, key)
    assert head == {"typ": "JWT", "alg": "ES256"} and claims["aud"] == "https://web.push.apple.com"
    assert claims["sub"] == f"https://{NAME}" and before < int(str(claims["exp"])) <= time.time() + 24 * 3600
    assert {name: value for name, value in request.headers.items() if name != "authorization"} == {
        "content-encoding": "aes128gcm",
        "content-type": "application/octet-stream",
        "ttl": "43200",
        "urgency": "high",
        "topic": JOBS["deploy"],
    }


def _rows(connection: Any) -> list[tuple[str, str]]:
    query = "SELECT devices.name, endpoint FROM push_subscriptions JOIN devices ON devices.id = device ORDER BY 1"
    return connection.execute(query).fetchall()


@pytest.mark.anyio
async def test_no_push_for_a_run_a_page_shows_a_scheduled_one_a_key_s_check_another_device_or_while_turned_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each push the service makes has its own salt and its own sender's key, never the signing key (review 604 H1);
    a page of another run's, or another device's page of this run, holds back no push (M4); a run settled twice is
    told once (L2); Not now, and no answer, are each device's own (D3)."""
    async with _made(tmp_path, monkeypatch) as made:
        await made.ask(notices.SUBSCRIBE, **made.service.subscription())
        await made.ask(setup.ANSWER, task=setup.NOTIFICATIONS, on="on")
        revoked = made.service.subscription()
        query = "INSERT INTO push_subscriptions SELECT id, ?, ?, ?, 0 FROM devices WHERE name = 'gone1'"
        given = (ENDPOINT, push.unb64u(revoked["p256dh"]), push.unb64u(revoked["auth"]))
        await made.parts.store.write(lambda connection: connection.execute(query, given))
        await made.ended(JOBS["read"], names.READ_STATUS, None)
        await made.ended(JOBS["check"], names.CHECK_API_KEY, "phone1", "failed")
        await made.ended(JOBS["repos"], names.LIST_GITHUB, "phone1", "failed")
        holding = made.parts.page.streams.open("phone1", JOBS["shown"])
        await made.ended(JOBS["shown"], names.DEPLOY, "phone1")
        await made.ended(JOBS["unsubscribed"], names.DEPLOY, "laptop1")
        await made.ended(JOBS["revoked"], names.DEPLOY, "gone1")
        await made.ask(notices.SUBSCRIBE, LAPTOP, **made.service.subscription(ENDPOINT + "2"))
        await made.ended(JOBS["unanswered"], names.DEPLOY, "laptop1")
        assert made.service.asked == []
        await made.ask(setup.ANSWER, task=setup.NOTIFICATIONS, on="off")
        statuses = [await _notifications(made, caller) for caller in (PHONE, LAPTOP)]
        await made.ask(setup.ANSWER, LAPTOP, task=setup.NOTIFICATIONS, on="on")
        await made.ended(JOBS["off"], names.DEPLOY, "phone1")
        await made.ended(JOBS["laptop"], names.DEPLOY, "laptop1")
        assert [request.url for request in made.service.asked] == [ENDPOINT + "2"]
        await made.ask(setup.ANSWER, task=setup.NOTIFICATIONS, on="on")
        await made.ended(JOBS["other"], names.DEPLOY, "phone1", "failed")
        assert holding is not None and made.parts.page.streams.open("laptop1", JOBS["seen"]) is not None
        await made.ended(JOBS["seen"], names.DEPLOY, "phone1")
        assert await made.parts.jobs.settle(JOBS["seen"]) == "succeeded"
        await asyncio.gather(*made.parts.notices.sending)
        signing = push.unb64u(str(made.parts.page.push_key))
    assert statuses == [str(setup.Status.COMPLETED), str(setup.Status.NOT_STARTED)]
    said = [cast(Any, made.service.said(request))["notification"]["tag"] for request in made.service.asked]
    assert said == [JOBS["laptop"], JOBS["other"], JOBS["seen"]]
    _, first, second = (request.body for request in made.service.asked)
    assert first[:16] != second[:16] and first[21:86] != second[21:86] and signing not in (first[21:86], second[21:86])


async def _notifications(made: Made, caller: api.Caller) -> str:
    """The status of /setup's notifications as caller's device reads it."""
    tasks = (await made.ask(setup.TASKS, caller))["result"]["tasks"]
    return str(next(one for one in tasks if one["task"] == setup.NOTIFICATIONS)["status"])


ASKS = (("phone1", 0, "r1"), ("phone1", 59, "r2"), ("laptop1", 0, "r3"), ("phone1", 1, "r1"), ("phone1", 0, "r4"))


@pytest.mark.anyio
async def test_an_approval_asked_is_told_to_each_other_computer_that_is_on_once_a_minute_of_its_asker_s(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A new approval that waits is one push to every computer not revoked whose own answer is on but the asker's,
    opening the approval's page; a re-ask tells none, nor an asker's new one within ASKED_EVERY seconds of its last
    told, by the service's clock, another asker's apart, and an ask told to no one starts no such wait."""
    async with _made(tmp_path, monkeypatch) as made:
        now = [1_000.0]
        made.parts.notices.clock = lambda: now[0]
        for caller, endpoint in ((PHONE, ENDPOINT), (LAPTOP, ENDPOINT + "2")):
            await made.ask(notices.SUBSCRIBE, caller, **made.service.subscription(endpoint))
            await made.ask(setup.ANSWER, caller, task=setup.NOTIFICATIONS, on="on")
        revoked = "INSERT INTO push_subscriptions SELECT id, ?, ?, ?, 0 FROM devices WHERE name = 'gone1'"
        kept = made.service.subscription(ENDPOINT + "3")
        given = (kept["endpoint"], push.unb64u(kept["p256dh"]), push.unb64u(kept["auth"]))
        own = "INSERT INTO settings SELECT ? || id, ?, 0 FROM devices WHERE name = 'gone1'"
        on = (notices.OWN, '{"answers":{"on":"on"}}')
        await made.parts.store.write(lambda connection: connection.execute(revoked, given))
        await made.parts.store.write(lambda connection: connection.execute(own, on))
        told: list[list[tuple[str, str]]] = []
        waits: list[str] = []
        for asker, at, asked_as in (*ASKS, ("phone1", notices.ASKED_EVERY, "r5"), ("phone1", 1, "r6")):
            now[0] += at
            if asked_as in ("r5", "r6"):
                await made.ask(setup.ANSWER, LAPTOP, task=setup.NOTIFICATIONS, on="off" if asked_as == "r5" else "on")
            made.service.asked.clear()
            caller = api.Caller(PAGE | {settings.SET}, role=Role.SERVICE, device=asker)
            answer = await made.ask(settings.SET, caller, name=approvals.CLI, value="page", request_id=asked_as)
            waits.append(answer["error"]["data"]["approval"])
            await asyncio.gather(*made.parts.notices.sending)
            said = [cast(Any, made.service.said(request))["notification"] for request in made.service.asked]
            told.append([(request.url, one["navigate"]) for request, one in zip(made.service.asked, said, strict=True)])
    page = f"https://{NAME}/approvals/"
    assert waits[3] == waits[0] and len(set(waits)) == 6
    assert told == [
        [(ENDPOINT + "2", page + waits[0])],
        [],
        [(ENDPOINT, page + waits[2])],
        [],
        [(ENDPOINT + "2", page + waits[4])],
        [],
        [(ENDPOINT + "2", page + waits[6])],
    ]


SIGNINS = (("signin", "phone1"), ("agent_signin", "agent1"), ("nobody_signin", None), ("gone_signin", "gone1"))


@pytest.mark.anyio
async def test_a_sign_in_that_first_waits_is_told_once_to_its_computer_or_for_an_agent_s_to_each_computer_never_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The sign-ins' watch hands Notices.waiting the job of an attempt once it moves from starting to waiting: one
    push, opening the run's page, to that job's device where it is a computer, a revoked one told none, and to every
    computer not revoked whose own answer is on where it is an agent's or no device's; waiting again, or again after a
    code it refused, tells none."""
    async with _made(tmp_path, monkeypatch) as made:
        for caller, endpoint in ((PHONE, ENDPOINT), (LAPTOP, ENDPOINT + "2")):
            await made.ask(notices.SUBSCRIBE, caller, **made.service.subscription(endpoint))
            await made.ask(setup.ANSWER, caller, task=setup.NOTIFICATIONS, on="on")
        kept = made.service.subscription(ENDPOINT + "3")
        given = (kept["endpoint"], push.unb64u(kept["p256dh"]), push.unb64u(kept["auth"]))
        revoked = "INSERT INTO push_subscriptions SELECT id, ?, ?, ?, 0 FROM devices WHERE name = 'gone1'"
        own = "INSERT INTO settings SELECT ? || id, ?, 0 FROM devices WHERE name = 'gone1'"
        agent = (
            "INSERT INTO devices (name, kind, public_key, fingerprint, added_at, enrolled_by) VALUES ('agent1',"
            " 'agent', 'ssh-ed25519 AAAAagent1', 'SHA256:agent1', 0, (SELECT id FROM devices WHERE name = 'phone1'))"
        )
        await made.parts.store.write(lambda connection: connection.execute(revoked, given))
        on = (notices.OWN, '{"answers":{"on":"on"}}')
        await made.parts.store.write(lambda connection: connection.execute(own, on))
        await made.parts.store.write(lambda connection: connection.execute(agent))
        query = (
            "INSERT INTO jobs (id, kind, state, device, request_id, arguments, created_at) "
            "VALUES (?, ?, 'running', (SELECT id FROM devices WHERE name = ?), ?, ?, 0)"
        )
        attempted = "INSERT INTO signins VALUES (?, ?, ?, 'starting', ?, '{}', '', 0, NULL, NULL)"
        completing = "UPDATE signins SET state = 'completing' WHERE id = ?"
        told: dict[str, list[list[str]]] = {}
        pages: dict[str, list[tuple[str, str]]] = {}
        for at, (name, device) in enumerate(SIGNINS, 1):
            job, attempt, identity = JOBS[name], f"{at:x}" * 32, f"{at:x}" * 40
            started = (job, signins.START, device, job, json.dumps({"names": [MARK]}))
            await made.parts.store.write(lambda connection, started=started: connection.execute(query, started))
            row = (attempt, HELD["machine"], identity, job)
            await made.parts.store.write(lambda connection, row=row: connection.execute(attempted, row))
            event = {"kind": signins.EVENT, "machine": HELD["machine"], "text": MARK}
            event["data"] = {signins.ATTEMPT: attempt, signins.HELD: {**HELD, "identity": identity}, "lasts": 600}
            told[name] = []
            for retry in (False, False, True):
                if retry:
                    ended = (attempt,)
                    await made.parts.store.write(lambda connection, ended=ended: connection.execute(completing, ended))
                made.service.asked.clear()
                await made.parts.signins._took(attempt, job, event)
                await asyncio.gather(*made.parts.notices.sending)
                told[name].append(sorted(request.url for request in made.service.asked))
                if not retry and name not in pages:
                    said = [cast(Any, made.service.said(request))["notification"] for request in made.service.asked]
                    pages[name] = [(one["navigate"], one["tag"]) for one in said]
    each = [ENDPOINT, ENDPOINT + "2"]
    assert told == {
        "signin": [[ENDPOINT], [], []],
        "agent_signin": [each, [], []],
        "nobody_signin": [each, [], []],
        "gone_signin": [[], [], []],
    }
    assert pages == {name: [(f"https://{NAME}/runs/{JOBS[name]}", JOBS[name])] * len(told[name][0]) for name in told}


_MACHINE = st.from_regex(r"[A-Za-z0-9][A-Za-z0-9._-]{0,40}", fullmatch=True)


@hypothesis_settings(max_examples=25)
@example("1a2b3c4d5e6f7a8b", "f" * 32, MARK, "succeeded")
@given(
    st.from_regex(r"[0-9a-f]{16}", fullmatch=True),
    st.from_regex(r"[0-9a-f]{32}", fullmatch=True),
    _MACHINE,
    st.sampled_from(sorted(notices.TITLES)),
)
def test_each_push_says_fixed_words_a_page_of_the_control_vm_s_and_its_tag_alone_never_a_machine_s_name(
    job: str, approval: str, machine: str, state: str
) -> None:
    """What each trigger sends, a run's end, an approval asked and a sign-in waiting, for drawn IDs and a machine's
    name that the run's arguments, the approval's operation and the attempt all hold: exactly a declarative push of
    TITLES' or the trigger's own words, a path of this control VM's page and the ID as its tag, nothing else."""
    import tempfile

    async def sent() -> list[tuple[bytes, Mapping[str, object]]]:
        service = PushService()
        with tempfile.TemporaryDirectory() as folder:
            async with await store.Store.open(Path(folder) / "store.sqlite") as kept:
                await kept.write(functools.partial(_machine_named, job, approval, machine, service))
                told = notices.Notices(kept, cast(Any, None), NAME, lambda device, job: False, SIGNING, service)
                told.ended(job, state)
                told.asked(approval, "laptop1")
                told.waiting(job)
                await asyncio.gather(*told.sending)
        return [(_decrypted(one.body, service.receiver, service.auth), one.headers) for one in service.asked]

    words = {*notices.TITLES.values(), notices.ASKED, notices.WAITS}
    run, asked = (f"/runs/{job}", job), (f"/approvals/{approval}", approval)
    told = []
    for plain, headers in asyncio.run(sent()):
        said = json.loads(plain)
        notification = said["notification"]
        assert notification["title"] in words, said
        path = notification["navigate"].removeprefix(f"https://{NAME}")
        whole = {"title": notification["title"], "navigate": f"https://{NAME}{path}", "tag": headers["topic"]}
        assert said == {"web_push": notices.DECLARATIVE, "notification": {**whole, "lang": "en"}}, said
        assert plain == json.dumps(said, separators=(",", ":")).encode(), plain
        told.append((path, notification["tag"]))
    assert sorted(told) == sorted([run, run, asked]), told


def _machine_named(job: str, approval: str, machine: str, service: PushService, connection: Any) -> None:
    """phone1's run of job, its arguments naming machine, with a sign-in of machine's; laptop1's approval of machine's
    destroy; both subscribed to service and on."""
    on = '{"answers":{"on":"on"}}'
    for name in ("phone1", "laptop1"):
        device = connection.execute(
            "INSERT INTO devices (name, kind, node, added_at) VALUES (?, 'computer', ?, 0) RETURNING id",
            (name, f"n{name}"),
        ).fetchone()[0]
        held = service.subscription(f"{ENDPOINT}{name}")
        subscribed = (device, held["endpoint"], push.unb64u(held["p256dh"]), push.unb64u(held["auth"]))
        connection.execute("INSERT INTO push_subscriptions VALUES (?, ?, ?, ?, 0)", subscribed)
        connection.execute("INSERT INTO settings VALUES (?, ?, 0)", (f"{notices.OWN}{device}", on))
    named = json.dumps({"names": [machine], "confirm": machine})
    connection.execute(
        "INSERT INTO jobs (id, kind, state, device, request_id, arguments, created_at) "
        "VALUES (?, ?, 'running', (SELECT id FROM devices WHERE name = 'phone1'), ?, ?, 0)",
        (job, names.DEPLOY, machine, named),
    )
    connection.execute(
        "INSERT INTO signins VALUES (?, ?, ?, 'starting', ?, '{}', ?, 0, NULL, NULL)",
        ("b" * 32, machine, machine, job, machine),
    )
    operation = json.dumps({"method": "vm.destroy", "arguments": json.loads(named)})
    connection.execute(
        "INSERT INTO approvals (id, device, role, request_id, operation, digest, nonce, state, expires_at) "
        "VALUES (?, (SELECT id FROM devices WHERE name = 'laptop1'), 'service', ?, ?, ?, ?, 'pending', 0)",
        (approval, machine, operation, machine.encode(), machine.encode()),
    )


@pytest.mark.anyio
async def test_a_404_or_410_takes_out_that_device_s_subscription_alone_any_other_failure_is_said_and_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review 604's M1 to M3: a 410 or a 404 takes out the device's own row, never another device's on the same
    endpoint; a 403, a 429, a 500, a send that fails and one that never answers by its deadline are each said with the
    job and keep the row."""
    async with _made(tmp_path, monkeypatch) as made:
        made.parts.notices.wait = 0.05
        await made.ask(setup.ANSWER, task=setup.NOTIFICATIONS, on="on")
        await made.ask(notices.SUBSCRIBE, LAPTOP, **made.service.subscription())
        kept: list[list[tuple[str, str]]] = []
        answers = (403, 429, 500, RuntimeError("no answer"), None, push.Unsent(push.REDIRECT), 410, 404)
        for at, status in enumerate(answers):
            made.service.status = status
            await made.ask(notices.SUBSCRIBE, **made.service.subscription())
            await made.ended(f"{at}c2b3c4d5e6f7a8b", names.DEPLOY, "phone1", "failed")
            kept.append(await made.parts.store.read(_rows))
    assert len(made.service.asked) == 8
    both, alone = [("laptop1", ENDPOINT), ("phone1", ENDPOINT)], [("laptop1", ENDPOINT)]
    assert kept == [both] * 6 + [alone] * 2
    err = capsys.readouterr().err
    redirect = f"{push.REDIRECT}: Unsent"
    whys = ("403: Unanswered", "429: Unanswered", "500: Unanswered", "RuntimeError", "TimeoutError", redirect)
    said = [f"{names.SERVICE}: notices: {at}c2b3c4d5e6f7a8b: {why}" for at, why in enumerate(whys)]
    assert [line for line in said if line not in err] == [] and "6c2b3c4d5e6f7a8b" not in err


@pytest.mark.anyio
async def test_a_device_s_subscription_is_one_of_a_push_service_s_kept_in_place_of_the_last_each_audited(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _made(tmp_path, monkeypatch) as made:
        good = made.service.subscription()
        unfit = [
            {**good, "endpoint": ENDPOINT.replace("web.push.apple.com", "push.example.net")},
            {**good, "p256dh": push.b64u(b"\x04" + bytes(64))},
            {**good, "p256dh": good["p256dh"] + "="},
            {**good, "auth": push.b64u(bytes(15))},
        ]
        codes = [(await made.ask(notices.SUBSCRIBE, **given))["error"]["data"]["code"] for given in unfit]
        assert codes == [notices.UNFIT] * len(unfit)
        computer = api.Caller(frozenset({notices.SUBSCRIBE}), role=Role.SERVICE)
        assert (await made.ask(notices.SUBSCRIBE, computer, **good))["error"]["data"]["code"] == notices.UNFIT
        assert await made.ask(notices.SUBSCRIBE, **good) == {"result": {}}
        again = PushService().subscription(ENDPOINT + "2")
        assert await made.ask(notices.SUBSCRIBE, **again) == {"result": {}}
        assert await made.ask(notices.SUBSCRIBE, LAPTOP, **good) == {"result": {}}
        assert await made.ask(notices.UNSUBSCRIBE, LAPTOP) == {"result": {}}
        rows = await made.parts.store.read(_rows)
        audited = await made.parts.store.read(
            lambda connection: connection.execute(
                "SELECT operation, outcome FROM audit WHERE operation IN (?, ?) ORDER BY seq",
                (notices.SUBSCRIBE, notices.UNSUBSCRIBE),
            ).fetchall()
        )
    assert rows == [("phone1", ENDPOINT + "2")]
    subscribed = [(notices.SUBSCRIBE, notices.UNFIT)] * (len(unfit) + 1) + [(notices.SUBSCRIBE, "admitted")] * 3
    assert audited == [*subscribed, (notices.UNSUBSCRIBE, "admitted")]


def test_the_signing_key_is_the_unit_s_credential_read_where_systemd_hands_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    missing = (None, f"{names.SERVICE}: no push is made: the push's signing key is not there")
    assert main.signing({}) == missing == main.signing({"CREDENTIALS_DIRECTORY": str(tmp_path)})
    (tmp_path / names.PUSH_CREDENTIAL_NAME).write_bytes(key.private_bytes(*_PEM))
    found, said = main.signing({"CREDENTIALS_DIRECTORY": str(tmp_path)})
    assert found is not None and push.public(found) == push.public(key) and said == ""
    (tmp_path / names.PUSH_CREDENTIAL_NAME).write_bytes(b"not a key")
    found, said = main.signing({"CREDENTIALS_DIRECTORY": str(tmp_path)})
    assert found is None and "no push is made: the push's signing key cannot be read" in said
    assert capsys.readouterr().err == ""
    unsent = notices.Notices(cast(Any, None), cast(Any, None), NAME, lambda device, job: False, key)
    assert not unsent.on
    unsent.ended(JOBS["deploy"], "succeeded")
    assert unsent.sending == set()


SAID = {
    ENDPOINT.replace("https", "http"): push.NOT_HTTPS,
    ENDPOINT.replace("web.push.apple.com", "web.push.apple.com:8443"): push.PORTED,
    ENDPOINT.replace("https://", "https://me@"): push.USERED,
    ENDPOINT.replace("web.push.apple.com", "push.example.net"): push.UNKNOWN,
}


def test_an_endpoint_refused_at_the_send_is_said_in_the_words_of_its_refusal() -> None:
    """push.sent's refusal of each kind §16.11 names, in its words: not https, a port of its own, a user, no push
    service's."""
    assert {endpoint: _refusal(endpoint) for endpoint in SAID} == SAID


def _refusal(endpoint: str) -> str:
    try:
        asyncio.run(push.sent(push.Request(endpoint, {}, b""), CONTEXT))
    except push.Unsent as error:
        return str(error)
    return "sent"


# The allowed push services, written from §16.11 and never read from push.py: Google's one host, and any host under
# Apple's, Mozilla's and Microsoft's domains. A service added there is a row here.
WHOLE = ("fcm.googleapis.com",)
UNDER = ("push.apple.com", "push.services.mozilla.com", "notify.windows.com")
LDH = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-")
# Each look-alike of a service's host h, made with a label l and an allowed domain d: suffix and prefix tricks, a user,
# a port, a backslash, percent-encoding, case, IDN and punycode, dots, IP literals and private names in every form.
LOOKALIKES = (
    *("{h}.evil.example", "{h}evil", "{l}{d}", "{d}", "{l}-{d}", "{d}.evil.example", "{l}.{d}.example", "evil{h}"),
    *("{h}.", "{h}..", ".{h}", "{l}..{d}", "{h}%2e", "-{h}", "{l}-.{d}"),
    *("{h}@evil.example", "evil.example@{h}", "{h}:x@evil.example", "@{h}", "{h}@", "{h}%40evil.example"),
    *("{h}:443", "{h}:", "{h}:8443", "{h}:0443", "{h}:443:443", "{h}:65536", "{h}:-1", "evil.example:443@{h}"),
    *("{h}\\@evil.example", "evil.example\\.{d}", "{h}\\", "evil.example\\{h}", "{h}\\.evil.example"),
    *("%77{h}", "evil.example%2f.{d}", "{l}%2e{d}", "{l}%00.{d}"),
    *("{H}", "{l}.{D}", "{l}\u3002{d}", "{l}\uff0e{d}", "{l}.push.xn--pple-43d.com", "{l}.push.\u0430pple.com"),
    *("\u0435{h}", "{l}\u0435.{d}", "xn--{l}-.{d}", "{l}\u200b.{d}", "{l}\u202e.{d}", "{l}\u00ad.{d}"),
    *("127.0.0.1", "127.1", "0x7f.0.0.1", "0x7f000001", "2130706433", "017700000001", "0177.0.0.1", "0.0.0.0"),
    *("10.0.0.1", "172.16.0.1", "192.168.0.1", "169.254.169.254", "100.64.0.1", "localhost", "localhost."),
    *("[::1]", "[::ffff:127.0.0.1]", "[::ffff:7f00:1]", "[0:0:0:0:0:0:0:1]", "[::]", "[fe80::1%25eth0]", "[fd00::1]"),
    *("[{h}]", "[::1]@{h}", "{h}@[::1]", "[", "[::1", "]", "{h}]", "[{h}", "127.0.0.1.{d}", "{l}.127.0.0.1"),
)
# Each scheme's look-alike, before a service's host.
SCHEMES = (
    *("http://", "HTTPS://", "Https://", "wss://", "ftp://", "file://", "javascript://", "web+https://", "https ://"),
    *("https:/", "https:", "https:///", "//", "https:\\\\", "https:/\\", " https://", "\x00https://", "\thttps://"),
)
# What a mutation puts into an endpoint at any place: what ends, splits or hides a host, and what a parser drops.
INSERTED = (*"@:/\\#?%[]. \t\n\r\x00\x0b\x7f", "\u200b", "\u202e", "\u3002", "\uff0e", "%2e", "%40", "%2f", ":443")
# An endpoint is visible ASCII after its host: a browser's serialization, which a push service's endpoint is.
VISIBLE = frozenset(chr(code) for code in range(0x21, 0x7F))
KEY = push.b64u(ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(*push.X962))
SIGNING = ec.generate_private_key(ec.SECP256R1())


def _under(labels: list[str], under: str) -> str:
    return ".".join([*labels, under])


_LABEL = st.from_regex(r"[a-z0-9](?:[a-z0-9-]{0,14}[a-z0-9])?", fullmatch=True)
_HOST = st.one_of(
    st.sampled_from(WHOLE),
    st.builds(_under, st.lists(_LABEL, min_size=1, max_size=3), st.sampled_from(UNDER)),
)
_PATH = st.from_regex(r"/[A-Za-z0-9_:=?./~!$&'()*+,;@%-]{1,80}", fullmatch=True)
_FREE = st.text(st.characters(codec="utf-8"), max_size=12)


def _given(endpoint: str) -> str | None:
    """The host endpoint names where a browser's push manager could have been handed it by an allowed service: https,
    a host of lower-case ASCII labels, then a path of visible ASCII with no fragment; None where it could not."""
    if not endpoint.startswith("https://"):
        return None
    host, slash, path = endpoint.removeprefix("https://").partition("/")
    labels = host.split(".")
    if not slash or not all(label and set(label) <= LDH and "-" not in (label[0], label[-1]) for label in labels):
        return None
    if not set(path) <= VISIBLE or "#" in path:
        return None
    return host if host in WHOLE or any(host.endswith(f".{under}") for under in UNDER) else None


@st.composite
def _endpoints(draw: st.DrawFn) -> tuple[str, tuple[str, ...]]:
    """A service's endpoint, which must be sent to, and every look-alike, scheme, mutation and overlong form of it."""
    host, path, label, free = draw(_HOST), draw(_PATH), draw(_LABEL), draw(_FREE)
    under = draw(st.sampled_from((*UNDER, *WHOLE)))
    real = f"https://{host}{path}"
    at = draw(st.integers(0, len(real)))
    inserted = draw(st.sampled_from(INSERTED))
    names = {"h": host, "H": host.upper(), "l": label, "d": under, "D": under.upper()}
    hosts = [shape.format(**names) for shape in LOOKALIKES]
    hosts += [free, f"{free}.{under}", f"{host}{free}", f"{label}{free}.{under}"]
    hosts += ["a" * 64 + f".{under}", f"{label}." * 9 + under, f"{label}." * 120 + under]
    others = [f"https://{each}{path}" for each in hosts]
    others += [f"{scheme}{host}{path}" for scheme in SCHEMES]
    others += [real[:at] + inserted + real[at:], real[:at] + real[at + 1 :], f"https://{host}", f"https://{host}?x"]
    others += [f"{real}#x", f"https://{host}#{path}", f"https://{host}/" + "a" * 2001, real + "a" * 100_000]
    return real, tuple(others)


async def _sent(endpoint: str) -> bool:
    """Whether push.sent took endpoint, as far as its connection's lookup, which the test refuses."""
    try:
        await push.sent(push.Request(endpoint, {}, b""), CONTEXT)
    except push.Unsent:
        return False
    except transport.Unreachable:
        return True
    raise AssertionError("a send whose lookup was refused was answered")


def _subscribed(endpoint: str) -> bool:
    try:
        notices.subscription(endpoint, KEY, push.b64u(bytes(push.AUTH)))
    except push.Unfit:
        return False
    return True


def _audience(endpoint: str) -> object:
    asked = push.request(push.Subscription(endpoint, push.unb64u(KEY), bytes(push.AUTH)), {}, SIGNING, NAME, 0, "t")
    token = asked.headers["authorization"].removeprefix("vapid t=").split(",")[0]
    return json.loads(push.unb64u(token.split(".")[1]))["aud"]


CONTEXT = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


@example((ENDPOINT, ()))
@example(("https://fcm.googleapis.com/fcm/send/dGVzdA:APA91b", ()))
@example(("https://updates.push.services.mozilla.com/wpush/v2/gAAAAABk", ()))
@example(("https://wns2-par02p.notify.windows.com/w/?token=BQYAAAB", ()))
@given(_endpoints())
def test_a_push_reaches_only_the_host_of_an_allowed_service_that_its_check_approved(
    drawn: tuple[str, tuple[str, ...]],
) -> None:
    """Open point 17's allow-list over push.sent: an endpoint is sent to only where a browser could have been handed
    it by an allowed service (_given), and then only its host is looked up, on 443, its VAPID token for that origin;
    push.subscribe keeps exactly what the send takes. A service's own endpoint is sent to; nothing else is looked up.
    A new reader of an endpoint, a push of another kind among them, is one more row of _readers' (below)."""
    real, others = drawn

    dialed: list[tuple[object, object]] = []

    def looked_up(host: object, port: object, *args: object, **kwargs: object) -> NoReturn:
        dialed.append((host, port))
        raise OSError("looked up, never connected")

    async def checked() -> None:
        hosts: list[tuple[object, object]] = []
        for endpoint in (real, *others):
            dialed.clear()
            took = await _sent(endpoint)
            host = _given(endpoint)
            said = f"{endpoint[:200]!r}: sent {took}, looked up {dialed}, a browser's host {host}"
            assert took or endpoint != real, said
            assert _subscribed(endpoint) == took, said
            if not took:
                assert dialed == [], said
                continue
            assert host is not None and dialed == [(host, 443)], said
            assert push.held(endpoint) == (f"https://{host}", endpoint.removeprefix(f"https://{host}")), said
            assert _audience(endpoint) == f"https://{host}", said
            hosts.append((host, 443))
        for reader, looked in (await _readers((real, *others), dialed)).items():
            assert sorted(looked) == sorted(hosts), (reader, looked, hosts)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(socket, "getaddrinfo", looked_up)
        asyncio.run(checked())


async def _readers(endpoints: tuple[str, ...], dialed: list[tuple[object, object]]) -> dict[str, list[object]]:
    """What each push that reads a device's endpoint from the store looked up, a device of its own subscribed to each
    of endpoints and on, sent by push.sent: an approval another computer asked, told to every one; a sign-in waiting,
    told to each device by a run of its own; a sign-in of no device's, told to every one."""
    import tempfile

    looked: dict[str, list[object]] = {}
    with tempfile.TemporaryDirectory() as folder:
        async with await store.Store.open(Path(folder) / "store.sqlite") as kept:
            await kept.write(functools.partial(_endpoints_held, endpoints))
            sent = functools.partial(push.sent, context=CONTEXT)
            told = notices.Notices(kept, cast(Any, None), NAME, lambda device, job: False, SIGNING, sent)
            for reader, tell in (
                ("approval", lambda: told.asked("a" * 32, "asker")),
                ("sign-in", lambda: [told.waiting(f"{at:016x}") for at in range(len(endpoints))]),
                ("no device's sign-in", lambda: told.waiting(UNOWNED)),
            ):
                dialed.clear()
                tell()
                await asyncio.gather(*told.sending)
                looked[reader] = list(dialed)
    return looked


UNOWNED = "f" * 16


def _endpoints_held(endpoints: tuple[str, ...], connection: Any) -> None:
    connection.execute("INSERT INTO devices (name, kind, node, added_at) VALUES ('asker', 'computer', 'nasker', 0)")
    on = '{"answers":{"on":"on"}}'
    for at, endpoint in enumerate(endpoints):
        device = connection.execute(
            "INSERT INTO devices (name, kind, node, added_at) VALUES (?, 'computer', ?, 0) RETURNING id",
            (f"d{at}", f"n{at}"),
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO push_subscriptions VALUES (?, ?, ?, ?, 0)", (device, endpoint, push.unb64u(KEY), bytes(16))
        )
        connection.execute("INSERT INTO settings VALUES (?, ?, 0)", (f"{notices.OWN}{device}", on))
        connection.execute(
            "INSERT INTO jobs (id, kind, state, device, request_id, arguments, created_at) "
            "VALUES (?, ?, 'running', ?, ?, '{}', 0)",
            (f"{at:016x}", signins.START, device, f"r{at}"),
        )
    connection.execute(
        "INSERT INTO jobs (id, kind, state, device, request_id, arguments, created_at) "
        "VALUES (?, ?, 'running', NULL, 'unowned', '{}', 0)",
        (UNOWNED, signins.START),
    )


class _Answering(http.server.BaseHTTPRequestHandler):
    """The stand-in push service: each POST recorded, then answered as the server's mode says."""

    def do_POST(self) -> None:
        server = cast(_Serving, self.server)
        body = self.rfile.read(int(self.headers["content-length"]))
        server.asked.append((self.path, {name.lower(): value for name, value in self.headers.items()}, body))
        if server.mode == "silent":
            server.release.wait(5)
        self.send_response(301 if server.mode == "moved" else 201)
        if server.mode == "moved":
            self.send_header("location", "https://web.push.apple.com/elsewhere")
        self.send_header("content-length", "0")
        self.end_headers()

    def log_message(self, *args: object) -> None:
        return None


class _Serving(ThreadingServer):
    """The stand-in push service's server: what it was asked, how it answers, and the release of a silent answer."""

    asked: list[tuple[str, dict[str, str], bytes]]
    mode: str
    release: threading.Event


@contextlib.contextmanager
def _push_service(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[_Serving, ssl.SSLContext]]:
    """A push service on loopback that web.push.apple.com is looked up to in this process, with a certificate naming it
    from a CA of the test's, and the client's context that trusts that CA alone."""
    pki = proxmox_pki(tmp_path, key_usage=True, dns="web.push.apple.com")
    server = _Serving(("127.0.0.1", 0), _Answering)
    served = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    served.load_cert_chain(pki["cert"], pki["key"])
    server.socket = served.wrap_socket(server.socket, server_side=True)
    server.asked, server.mode, server.release = [], "created", threading.Event()
    looked_up = socket.getaddrinfo

    def getaddrinfo(host: object, port: object, *args: object, **kwargs: object) -> object:
        if host == "web.push.apple.com" and port == 443:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", server.server_address[1]))]
        return looked_up(cast(Any, host), cast(Any, port), *cast(Any, args), **cast(Any, kwargs))

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cadata=pki["ca"])
    try:
        yield server, context
    finally:
        server.release.set()
        server.shutdown()
        server.server_close()


def test_a_push_is_sent_over_https_to_its_push_service_once_never_redirected_within_its_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """push.sent: RFC 8291's body as one POST over HTTPS, its headers and length, the status alone returned; a 301 is
    refused, never followed (the stand-in records one request); an answer that never comes ends at the deadline."""
    standing = PushService()
    asked = push.request(
        push.Subscription(ENDPOINT, standing.receiver.public_key().public_bytes(*push.X962), standing.auth),
        notices.message(NAME, JOBS["deploy"], "succeeded"),
        ec.generate_private_key(ec.SECP256R1()),
        f"https://{NAME}",
        int(time.time()),
        JOBS["deploy"],
    )
    with _push_service(tmp_path, monkeypatch) as (server, context):
        assert asyncio.run(push.sent(asked, context)) == 201
        server.mode = "moved"
        with pytest.raises(push.Unsent, match=push.REDIRECT):
            asyncio.run(push.sent(asked, context))
        server.mode = "silent"
        began = time.monotonic()
        with pytest.raises(transport.TransportError):
            asyncio.run(push.sent(asked, context, deadline=0.3))
        took = time.monotonic() - began
        recorded = list(server.asked)
    assert took < 3 and len(recorded) == 3
    path, headers, body = recorded[0]
    assert path == "/QGuB9cVxH2N0iW5bqOq3" and body == asked.body and headers["content-length"] == str(len(body))
    assert {name: headers[name] for name in asked.headers} == dict(asked.headers)
    assert standing.said(push.Request(ENDPOINT, headers, body)) == notices.message(NAME, JOBS["deploy"], "succeeded")


@pytest.mark.anyio
async def test_the_service_s_run_sends_pushes_exactly_where_its_signing_key_is_there_and_setup_offers_turn_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """main.run hands parts push.sent beside the key it read from the unit's credential, and nothing where there is
    none, said once; parts made so offer /setup's Turn on with the key's public half, or say it cannot start yet."""
    given: list[dict[str, object]] = []

    class Made(Exception):
        pass

    def parts(*args: object, key: object = None, pushes: object = None, **kwargs: object) -> object:
        given.append({"key": key, "pushes": pushes})
        return Made

    async def started(made: object) -> None:
        assert made is Made
        raise Made

    async def stopped(made: object) -> None:
        return None

    async def at(*args: object, **kwargs: object) -> object:
        return None

    async def opening() -> store.Store:
        return await store.Store.open(tmp_path / "run.sqlite")

    async def trail(_kept: store.Store) -> None:
        return None

    monkeypatch.setattr(fleet_opened, "at", at)
    monkeypatch.setattr(main, "parts", parts)
    monkeypatch.setattr(main, "started", started)
    monkeypatch.setattr(main, "stopped", stopped)
    monkeypatch.setattr(main, "_store", opening)
    monkeypatch.setattr(main, "_trail", trail)
    credentials = tmp_path / "credentials"
    credentials.mkdir()
    key = ec.generate_private_key(ec.SECP256R1())
    for environ in ({}, {"CREDENTIALS_DIRECTORY": str(credentials)}):
        with pytest.raises(Made):
            await main.run(NAME, "3.1.0", {}, environ)
        (credentials / names.PUSH_CREDENTIAL_NAME).write_bytes(key.private_bytes(*_PEM))
    assert given[0] == {"key": None, "pushes": None} and given[1]["pushes"] is push.sent
    assert push.public(cast(Any, given[1]["key"])) == push.public(key)
    assert capsys.readouterr().err.count("the push's signing key is not there") == 1
    monkeypatch.undo()
    offered = []
    for at, each in enumerate(given):
        (tmp_path / f"made{at}").mkdir()
        async with _made(tmp_path / f"made{at}", monkeypatch, **each) as made:
            tasks = (await made.ask(setup.TASKS))["result"]["tasks"]
            line = next(one for one in tasks if one["task"] == setup.NOTIFICATIONS)
            offered.append((line["status"], made.parts.notices.on, made.parts.page.push_key))
    assert offered == [(str(setup.Status.CANNOT), False, None), (str(setup.Status.NOT_STARTED), True, push.public(key))]


STAND_IN_CREDS = """
import pathlib, sys
pathlib.Path(sys.argv[0]).with_name("argv").write_text(" ".join(sys.argv[1:]))
pathlib.Path(sys.argv[-1]).write_bytes(b"sealed:" + sys.stdin.buffer.read())
sys.exit(1 if "--name=refused" in sys.argv else 0)
"""


def test_the_signing_key_is_made_once_sealed_to_the_host_s_key_under_its_name_never_replaced(tmp_path: Path) -> None:
    """push.made, the role's step: a new P-256 key handed to systemd-creds on its standard input, sealed to the host's
    key alone under the credential's name, renamed onto it at 0600; a second run keeps it; a seal that fails part
    written leaves nothing."""
    creds = tmp_path / "creds.py"
    creds.write_text(STAND_IN_CREDS)
    folder, name = tmp_path / "credstore", names.PUSH_CREDENTIAL_NAME
    argv = (sys.executable, "-I", str(creds))
    assert push.made(str(folder / name), str(folder), name, argv)
    sealed = (folder / name).read_bytes()
    said = (tmp_path / "argv").read_text().split()
    assert said[:4] == ["encrypt", f"--name={name}", "--with-key=host", "-"] and len(said) == 5
    assert Path(said[4]).name == name and Path(said[4]).parent.parent == folder
    assert sealed.startswith(b"sealed:") and push.public(push.loaded(sealed.removeprefix(b"sealed:")))
    assert (folder / name).stat().st_mode & 0o777 == 0o600 and folder.stat().st_mode & 0o777 == 0o700
    assert not push.made(str(folder / name), str(folder), name, argv) and (folder / name).read_bytes() == sealed
    with pytest.raises(Exception, match="returned non-zero"):
        push.made(str(folder / "refused"), str(folder), "refused", argv)
    assert sorted(path.name for path in folder.iterdir()) == [name]
