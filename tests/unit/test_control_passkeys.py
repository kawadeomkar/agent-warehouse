"""The page's ceremonies, lib/claude_vm/control/service/passkeys.py and page/ceremony.py
(docs/architecture/engine/11-control.md §16.11), driven in this process through httpx's transport, a software
authenticator (test_control_approvals.py's) standing in for a passkey and a stand-in whois for tailscale; L41's browser
job drives the same ceremonies through a browser's virtual authenticator.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import sqlite3
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fido2.webauthn import AuthenticatorData
from test_control_admission import _attach, _listening, _request
from test_control_approvals import BY_COMPUTER, COPY, CREDENTIAL, OTHER_SCALAR, RP, Soft, Unit, _b64
from test_control_keyfiles import _key

from claude_vm.control.names import Role
from claude_vm.control.service import admission, api, approvals, audit, jobs, keyfiles, passkeys, store
from claude_vm.control.service.page import app as page_app
from claude_vm.control.service.page import ceremony, session

NOW = 1_800_000_000
ORIGIN = f"https://{RP}"
PHONE, LAPTOP, STRANGER = "100.64.0.7", "100.64.0.8", "100.64.0.10"
NODES = {PHONE: "nPHONE1", LAPTOP: "nLAPTOP1", STRANGER: "nSTRANGER"}
LAPTOP_KEY = _key(1)
PASSPHRASE = "canned-L35-passphrase-4e1d"
ROOT = api.Caller(frozenset({passkeys.LINK}), 0, Role.ROOT)
NO_PASSKEY = "No passkey on this device yet?"


def _put(connection: sqlite3.Connection) -> None:
    rows = (
        ("laptop1", "computer", LAPTOP_KEY, "SHA256:laptop1", "nLAPTOP1"),
        ("editor1", "editor", _key(2), "SHA256:editor1", None),
    )
    for row in rows:
        connection.execute(
            "INSERT INTO devices (name, kind, public_key, fingerprint, node, added_at, enrolled_by)"
            f" VALUES (?, ?, ?, ?, ?, 0, {BY_COMPUTER})",
            row,
        )


@dataclass
class Holder:
    sealed_now: bool = True
    given: list[str] = field(default_factory=list[str])
    refuse: str | None = None
    broken: bool = False

    async def unlock(self, passphrase: str) -> None:
        if self.broken:
            raise OSError("no key holder")
        if self.refuse is not None:
            raise api.Refused(self.refuse)
        self.given.append(passphrase)
        self.sealed_now = False

    async def sealed(self) -> bool:
        return self.sealed_now

    async def put(self, name: str, value: str) -> None:
        raise AssertionError(name)

    async def input(self, job: str, name: str, value: str) -> None:
        raise AssertionError(name)


@dataclass
class Page:
    client: httpx2.AsyncClient
    app: Any
    store: store.Store
    passkeys: passkeys.Passkeys
    api: api.Api
    admission: admission.Admission
    holder: Holder
    clock: list[int]
    sent: list[dict[str, tuple[str, ...]]]
    told: list[str]
    folder: Path
    breaks: list[bool]
    cookies: dict[str, str] = field(default_factory=dict[str, str])

    def headers(self, at: str, **more: str) -> dict[str, str]:
        said = {"origin": ORIGIN, "sec-fetch-site": "same-origin", "content-type": "application/json"}
        cookie = {"cookie": f"{session.COOKIE}={self.cookies[at]}"} if at in self.cookies else {}
        return {**said, "x-forwarded-for": at, **cookie, **more}

    async def post(self, path: str, body: Mapping[str, object], at: str = PHONE, **more: str) -> httpx2.Response:
        answer = await self.client.post(path, content=json.dumps(body).encode(), headers=self.headers(at, **more))
        made = re.match(rf"{session.COOKIE}=([A-Za-z0-9_-]+);", answer.headers.get("set-cookie", ""))
        if made is not None:
            self.cookies[at] = made.group(1)
        return answer

    async def get(self, path: str, at: str = PHONE) -> httpx2.Response:
        headers = {key: value for key, value in self.headers(at).items() if key in ("cookie", "x-forwarded-for")}
        return await self.client.get(path, headers=headers)

    async def rows(self, query: str, *values: object) -> list[tuple[object, ...]]:
        return await self.store.read(lambda connection: connection.execute(query, values).fetchall())

    async def link(self, name: str = "phone1", node: str = "nPHONE1") -> str:
        reply = await self.api.dispatch(api.Request(passkeys.LINK, {"name": name, "node": node}), ROOT)
        result = reply.get("result")
        assert isinstance(result, dict), reply
        return str(result["link"]).removeprefix(f"https://{RP}/enrol#")

    async def enrol(self, soft: Soft) -> None:
        token = await self.link()
        opened = (await self.post("/enrol/begin", {"link": token})).json()["result"]
        made = {"link": token, "registration": opened["registration"], "response": soft.registered(opened["publicKey"])}
        assert "result" in (await self.post("/enrol/done", made)).json()

    async def signed(self, path: str, soft: Soft, counter: int, at: str = PHONE, **more: object) -> dict[str, object]:
        begun = (await self.post(f"{path}/begin", {}, at)).json()["result"]
        response = soft.asserted(begun["publicKey"]["challenge"], counter, **more)
        given = {"ceremony": begun["ceremony"], "response": response}
        if path == "/unlock":
            given["passphrase"] = PASSPHRASE
        return (await self.post("/signin/done" if path == "/signin" else path, given, at)).json()


def _code(reply: Mapping[str, Any]) -> object:
    error = reply.get("error")
    return error["data"]["code"] if isinstance(error, dict) else None


async def _none(verb: str, arguments: Mapping[str, object]) -> list[approvals.Machine]:
    return []


@contextlib.asynccontextmanager
async def _page(tmp_path: Path) -> AsyncIterator[Page]:
    folder = tmp_path / "state"
    (folder / "jobs").mkdir(parents=True)
    clock = [NOW]
    sent: list[dict[str, tuple[str, ...]]] = []
    told: list[str] = []
    holder = Holder()
    breaks = [False]

    async def whois(address: str) -> str | None:
        return NODES.get(address)

    async def send(files: keyfiles.Files) -> None:
        if breaks[0]:
            raise OSError("no updater")
        sent.append(dict(files))

    async def left(part: keyfiles.Left) -> None:
        raise AssertionError(part)

    async def revoked(device: str) -> None:
        told.append(device)

    async def revoke(device: str) -> bool:
        return await admitted.revoke(device, marked=True)

    async with await store.Store.open(folder / "store.sqlite") as opened:
        await opened.write(_put)
        trail = await audit.Trail.open(opened, str(folder / "journal"), lambda: clock[0])
        approving = approvals.Approvals(opened, trail.job, _none, RP, lambda: clock[0])
        work = jobs.Jobs(opened, Unit(), trail.job, folder / "jobs", 0.01, lambda: clock[0], gate=approving.gate)
        held = passkeys.Passkeys(
            opened, approving, trail.job, trail.act, revoke, holder.unlock, holder.sealed, lambda: clock[0]
        )
        operations = (work.follower(), *approving.operations(work), *held.operations())
        served = api.Api("3.1.0", operations, audit=trail.refused)
        writer = keyfiles.Keyfiles(opened, send, lambda machine: None, left)
        roles = {os.getuid(): Role.BRIDGE}
        admitted = admission.Admission(served, opened, roles, writer, clock=lambda: clock[0], revoked=revoked)
        app = page_app.application(page_app.Page(RP, served, admitted, work, holder, trail.act, whois, passkeys=held))
        transport = httpx2.ASGITransport(app=app)
        base = {"x-forwarded-host": RP}
        try:
            async with httpx2.AsyncClient(transport=transport, base_url="http://localhost", headers=base) as client:
                yield Page(client, app, opened, held, served, admitted, holder, clock, sent, told, folder, breaks)
        finally:
            await work.aclose()
            await trail.aclose()


LINKS = [
    ({"name": "Phone 1", "node": "nPHONE1"}, "enrol.link.name:value"),
    ({"name": "phone1", "node": "n PHONE"}, "enrol.link.node:value"),
    ({"name": "laptop1", "node": "nPHONE1"}, "device.taken"),
    ({"name": "editor1", "node": "nPHONE1"}, "device.taken"),
    ({"name": "phone1", "node": "nLAPTOP1"}, "node.taken"),
    ({"name": "laptop0", "node": "nLAPTOP0"}, "device.taken"),
]
REVOKED = (
    "INSERT INTO devices (name, kind, public_key, fingerprint, node, added_at, revoked_at)"
    " VALUES ('laptop0', 'computer', ?, 'SHA256:laptop0', 'nLAPTOP0', 0, 1)"
)


@pytest.mark.anyio
async def test_root_mints_a_first_link_for_a_node_its_device_written_before_the_phone_opens_it(tmp_path: Path) -> None:
    async with _page(tmp_path) as page:
        await page.store.write(lambda connection: connection.execute(REVOKED, (_key(3),)))
        before = (await page.get("/enrol")).status_code
        refused = [_code(await page.api.dispatch(api.Request(passkeys.LINK, given), ROOT)) for given, _ in LINKS]
        unwritten = await page.rows("SELECT count(*) FROM enrolments")
        await page.link()
        token = await page.link()
        devices = await page.rows("SELECT name, kind, public_key, node FROM devices WHERE name = 'phone1'")
        links = await page.rows("SELECT digest, length(code), attempts, expires_at FROM enrolments")
        trail = await page.rows("SELECT account, outcome, subject FROM audit WHERE operation = 'enrol.link'")
        shown = await page.get("/enrol")
        await page.enrol(Soft())
        later = await page.api.dispatch(api.Request(passkeys.LINK, {"name": "phone2", "node": "nPHONE2"}), ROOT)
    assert before == 403 and refused == [code for _, code in LINKS] and unwritten == [(0,)]
    assert passkeys.TOKEN.fullmatch(token)
    assert devices == [("phone1", "computer", None, "nPHONE1")]
    assert links == [(passkeys.digest(token), 7, 0, NOW + 600)]
    assert trail == [("root", "admitted", "phone1")] * 2
    assert shown.status_code == 200 and "One-time link for phone1 only." in shown.text
    # test: card L35 (L43's fourth round, finding 14), the page says how it is put on an iPhone's Home Screen
    said = " ".join(shown.text.split())
    assert "in Safari, Share, then Add to Home Screen. Open it from the icon and sign in there once" in said
    assert '<a href="/setup#notifications">Set up, then Notifications</a> and turn them on' in said
    assert _code(later) == "enrol.not_first"


@pytest.mark.anyio
async def test_root_links_the_first_passkey_of_the_computer_device_first_wrote_and_reads_whose_passkeys_sign(
    tmp_path: Path,
) -> None:
    """Card L18h: enrol.link takes the computer row device.first wrote, its key kept, from its own node alone; root's
    enrol.signers names the computers whose passkeys sign, none before and that one after."""
    signers = api.Caller(frozenset({passkeys.SIGNERS}), 0, Role.ROOT)
    async with _page(tmp_path) as page:

        async def signing() -> object:
            reply = await page.api.dispatch(api.Request(passkeys.SIGNERS, {}), signers)
            return reply.get("result")

        before = await signing()
        token = await page.link("laptop1", "nLAPTOP1")
        opened = (await page.post("/enrol/begin", {"link": token}, LAPTOP)).json()["result"]
        response = Soft().registered(opened["publicKey"])
        made = {"link": token, "registration": opened["registration"], "response": response}
        done = await page.post("/enrol/done", made, LAPTOP)
        after = await signing()
        kept = await page.rows("SELECT kind, public_key, node FROM devices WHERE name = 'laptop1'")
        later = await page.api.dispatch(api.Request(passkeys.LINK, {"name": "laptop1", "node": "nLAPTOP1"}), ROOT)
    assert before == {"signers": []} and done.json() == {"result": {"device": "laptop1"}}
    assert after == {"signers": ["laptop1"]} and kept == [("computer", LAPTOP_KEY, "nLAPTOP1")]
    assert _code(later) == "enrol.not_first"


SIGNERS_ROWS = (
    ("phone1", "computer", None),
    ("oldphone", "computer", 1),
    ("agent1", "agent", None),
    ("phone2", "computer", None),
)
WRITTEN = (
    "SELECT devices.name, passkeys.revoked_at IS NOT NULL FROM passkeys JOIN devices ON devices.id = passkeys.device"
)
HELD = (("laptop1", None), ("laptop1", None), ("phone1", 1), ("oldphone", None), ("agent1", None))


def _devices(connection: sqlite3.Connection) -> None:
    for name, kind, revoked in SIGNERS_ROWS:
        node, key = (f"n{name.upper()}", None) if kind == "computer" else (None, f"ssh-ed25519 {name}")
        connection.execute(
            "INSERT INTO devices (name, kind, public_key, fingerprint, node, added_at, revoked_at, enrolled_by)"
            f" VALUES (?, ?, ?, ?, ?, 0, ?, {BY_COMPUTER})",
            (name, kind, key, key and f"SHA256:{name}", node, revoked),
        )


def _signing(connection: sqlite3.Connection, held: tuple[tuple[str, int | None], ...]) -> None:
    for name, revoked in held:
        connection.execute(
            "INSERT INTO passkeys (id, device, credential, counter, backup_eligible, backed_up, added_at, revoked_at)"
            " SELECT ?, id, ?, 0, 0, 0, 0, ? FROM devices WHERE name = ?",
            (os.urandom(16), os.urandom(16), revoked, name),
        )


@pytest.mark.anyio
async def test_the_signers_are_each_live_computer_with_a_live_passkey_once(tmp_path: Path) -> None:
    """Review 596's H1: two passkeys of one computer count it once; a revoked passkey, a revoked computer's and an
    agent's (its row in the store's own shape, review 597's L1) never; a computer with none is no signer until its
    passkey is there."""
    signers = api.Caller(frozenset({passkeys.SIGNERS}), 0, Role.ROOT)
    async with _page(tmp_path) as page:
        await page.store.write(_devices)
        await page.store.write(lambda connection: _signing(connection, HELD))
        written = await page.store.read(lambda connection: connection.execute(WRITTEN).fetchall())
        before = (await page.api.dispatch(api.Request(passkeys.SIGNERS, {}), signers)).get("result")
        await page.store.write(lambda connection: _signing(connection, (("phone2", None),)))
        after = (await page.api.dispatch(api.Request(passkeys.SIGNERS, {}), signers)).get("result")
    assert (before, after) == ({"signers": ["laptop1"]}, {"signers": ["laptop1", "phone2"]})
    assert sorted(written) == sorted((name, revoked is not None) for name, revoked in HELD)


@pytest.mark.anyio
async def test_a_link_enrols_one_passkey_from_its_own_node_once_and_opens_the_device_s_session(tmp_path: Path) -> None:
    async with _page(tmp_path) as page:
        token = await page.link()
        opened = (await page.post("/enrol/begin", {"link": token})).json()["result"]
        made = {
            "link": token,
            "registration": opened["registration"],
            "response": Soft().registered(opened["publicKey"]),
        }
        done = await page.post("/enrol/done", made)
        again = (await page.post("/enrol/begin", {"link": token})).json()
        held = await page.rows(
            "SELECT devices.name, counter FROM passkeys JOIN devices ON devices.id = passkeys.device"
        )
        links = await page.rows("SELECT count(*) FROM enrolments")
        caller = await page.admission.page(session.digest(page.cookies[PHONE]) or b"", "nPHONE1")
        trail = await page.rows("SELECT account, outcome FROM audit WHERE operation = 'enrol'")
    selection = opened["publicKey"]["authenticatorSelection"]
    assert selection["residentKey"] == "required" and selection["userVerification"] == "required"
    assert re.fullmatch(r"[A-Z0-9]{3} [A-Z0-9]{3}", opened["code"]) and opened["expires_at"] == NOW + 600
    assert done.json() == {"result": {"device": "phone1"}} and "Max-Age=43200" in done.headers["set-cookie"]
    assert _code(again) == "enrol.unknown" and links == [(0,)]
    assert held == [("phone1", 0)] and caller is not None and caller.device == "phone1"
    assert trail == [("aw-service", "admitted")]


@pytest.mark.anyio
async def test_a_link_is_refused_from_another_node_after_its_time_or_attempts_or_once_ended(tmp_path: Path) -> None:
    async with _page(tmp_path) as page:

        async def opened(token: str, at: str = PHONE) -> object:
            answer = await page.post("/enrol/begin", {"link": token}, at)
            return _code(answer.json()) if answer.status_code == 200 else answer.status_code

        async def done(token: str, at: str, response: Callable[[Mapping[str, Any]], str]) -> object:
            begun = (await page.post("/enrol/begin", {"link": token})).json()["result"]
            made = {"link": token, "registration": begun["registration"], "response": response(begun["publicKey"])}
            return _code((await page.post("/enrol/done", made, at)).json())

        phone = "SELECT count(*) FROM devices WHERE name = 'phone1'"
        token = await page.link()
        other, stranger = await opened(token, LAPTOP), await page.post("/enrol/begin", {"link": token}, STRANGER)
        counted = await page.rows("SELECT attempts FROM enrolments")
        tries = [await opened(token) for _ in range(4)]
        removed = await page.rows(phone)
        token = await page.link()
        page.clock[0] += 600
        late = await opened(token)
        token = await page.link()
        ended = [(await page.post("/enrol/end", {"link": token}, at)).json() for at in (LAPTOP, PHONE)]
        after = [await opened(token), await page.rows(phone)]
        token = await page.link()
        wrong = await done(
            token, PHONE, lambda options: Soft().registered(options, origin="https://other.example.test")
        )
        unformed = await done(token, PHONE, lambda options: json.dumps({"id": "x"}))
        spent = await page.rows("SELECT attempts FROM enrolments")
        token = await page.link()
        moved = await done(token, LAPTOP, Soft().registered)
        trail = await page.rows("SELECT outcome FROM audit WHERE operation = 'enrol' ORDER BY seq")
        unknown = await opened("not-a-token")
    assert other == "enrol.node" and stranger.status_code == 403 and counted == [(1,)]
    assert tries == [None, None, None, "enrol.unknown"] and removed == [(0,)] and late == "enrol.unknown"
    assert ended == [{"result": {"ended": False}}, {"result": {"ended": True}}] and after == [403, [(0,)]]
    assert [wrong, unformed, spent, moved] == ["enrol.refused", "enrol.refused", [(4,)], "enrol.node"]
    assert trail == [("enrol.refused",), ("enrol.refused",), ("enrol.node",)] and unknown == "enrol.unknown"


@pytest.mark.anyio
async def test_a_sign_in_opens_a_session_of_the_node_s_device_by_that_device_s_own_passkey(tmp_path: Path) -> None:
    async with _page(tmp_path) as page:
        phone, laptop = Soft(), Soft(OTHER_SCALAR, COPY)
        await page.enrol(phone)
        page.cookies.clear()
        shown = [(await page.get("/signin", at)).text for at in (PHONE, LAPTOP)]
        none = _code((await page.post("/signin/begin", {}, LAPTOP)).json())
        registration, options = await page.passkeys.approvals.enrol("laptop1")
        await page.passkeys.approvals.enrolled(registration, laptop.registered(options))
        begun = (await page.post("/signin/begin", {})).json()["result"]
        allowed = [one["id"] for one in begun["publicKey"]["allowCredentials"]]
        answer = {"ceremony": begun["ceremony"], "response": phone.asserted(begun["publicKey"]["challenge"], 1)}
        signed = await page.post("/signin/done", answer)
        replayed = _code((await page.post("/signin/done", answer)).json())
        unlocking = (await page.post("/unlock/begin", {})).json()["result"]
        purposed = {
            "ceremony": unlocking["ceremony"],
            "response": phone.asserted(unlocking["publicKey"]["challenge"], 2),
        }
        purpose = _code((await page.post("/signin/done", purposed)).json())
        another = _code(await page.signed("/signin", laptop, 1))
        begun = (await page.post("/signin/begin", {})).json()["result"]
        moved = {"ceremony": begun["ceremony"], "response": phone.asserted(begun["publicKey"]["challenge"], 2)}
        elsewhere = _code((await page.post("/signin/done", moved, LAPTOP)).json())
        counted = _code(await page.signed("/signin", phone, 1))
        framed = _code(await page.signed("/signin", phone, 3, cross=True))
        unverified = _code(await page.signed("/signin", phone, 4, flags=AuthenticatorData.FLAG.UP))
        held = [(await page.post("/signin/begin", {})).json()["result"] for _ in range(passkeys.HELD_MOST + 1)]
        oldest = {"ceremony": held[0]["ceremony"], "response": phone.asserted(held[0]["publicKey"]["challenge"], 5)}
        bounded = _code((await page.post("/signin/done", oldest)).json())
        kept = [one.device for one in page.passkeys._begun.values()].count("phone1")
        begun = (await page.post("/signin/begin", {})).json()["result"]
        page.clock[0] += passkeys.LIFE
        late = {"ceremony": begun["ceremony"], "response": phone.asserted(begun["publicKey"]["challenge"], 5)}
        late_code = _code((await page.post("/signin/done", late)).json())
        token = page.cookies[PHONE]
        out = await page.post("/signout", {})
        closed = await page.admission.page(session.digest(token) or b"", "nPHONE1")
        page.cookies[PHONE] = await session.opened(page.store, "phone1", "nPHONE1", lambda: page.clock[0]) or ""
        formed = await page.client.post("/signout", headers=page.headers(PHONE, **{"content-type": page_app.FORM}))
        ended = await page.admission.page(session.digest(page.cookies[PHONE]) or b"", "nPHONE1")
        begun = (await page.post("/signin/begin", {})).json()["result"]
        await page.store.write(
            lambda connection: connection.execute("UPDATE devices SET node = 'nMOVED' WHERE name = 'phone1'")
        )
        with pytest.raises(api.Refused, match=passkeys.NONE):
            await page.passkeys.signin(
                begun["ceremony"], "phone1", "nPHONE1", phone.asserted(begun["publicKey"]["challenge"], 9)
            )
        trail = await page.rows("SELECT outcome, subject FROM audit WHERE operation = 'signin' ORDER BY seq")
    assert NO_PASSKEY not in shown[0] and NO_PASSKEY in shown[1] and none == "signin.none"
    assert allowed == [_b64(CREDENTIAL)]
    asked = [one["publicKey"]["userVerification"] for one in (begun, unlocking)]
    assert asked == ["required", "required"]
    assert signed.json() == {"result": {"device": "phone1"}} and session.COOKIE in signed.headers["set-cookie"]
    assert [replayed, purpose, another, elsewhere] == [*["signin.unknown"] * 2, "assertion.invalid", "signin.unknown"]
    assert bounded == "signin.unknown" and kept == passkeys.HELD_MOST
    assert [counted, framed, unverified, late_code] == [
        "counter.not_rising",
        "assertion.invalid",
        "assertion.invalid",
        "signin.unknown",
    ]
    roads = {"json": (out, closed), "form": (formed, ended)}
    assert {road: (said.headers["set-cookie"].partition(";")[0], left) for road, (said, left) in roads.items()} == {
        "json": (f"{session.COOKIE}=", None),
        "form": (f"{session.COOKIE}=", None),
    }
    assert (formed.status_code, formed.headers["location"]) == (303, "/signin")
    mine, unknown, invalid = approvals.subject(CREDENTIAL), ("signin.unknown", None), ("assertion.invalid", None)
    assert trail == [
        ("signin.none", None),
        ("admitted", mine),
        unknown,
        unknown,
        invalid,
        unknown,
        ("counter.not_rising", mine),
        invalid,
        invalid,
        unknown,
        unknown,
        ("signin.none", None),
    ]


@pytest.mark.anyio
async def test_the_unlock_asks_the_passkey_again_and_hands_the_passphrase_on_keeping_it_nowhere(tmp_path: Path) -> None:
    async with _page(tmp_path) as page:
        await page.enrol(Soft())
        shown = (await page.get("/unlock")).text
        opened = await page.signed("/unlock", Soft(), 1)
        page.holder.refuse = "unlock.refused"
        refused = _code(await page.signed("/unlock", Soft(), 2))
        page.holder.broken = True
        failed = _code(await page.signed("/unlock", Soft(), 3))
        unverified = _code(await page.signed("/unlock", Soft(), 4, flags=AuthenticatorData.FLAG.UP))
        page.cookies.clear()
        anonymous = [(await page.post(path, {})).status_code for path in ("/unlock/begin", "/unlock")]
        away = await page.get("/unlock")
        trail = await page.rows("SELECT outcome FROM audit WHERE operation = 'unlock' ORDER BY seq")
        kept = [path for path in page.folder.rglob("*") if path.is_file() and PASSPHRASE.encode() in path.read_bytes()]
    assert "The store is locked" in shown and opened == {"result": {"sealed": False}}
    assert page.holder.given == [PASSPHRASE] and [refused, failed] == ["unlock.refused", "internal"]
    assert unverified == "assertion.invalid"
    assert anonymous == [401, 401] and away.status_code == 303 and away.headers["location"] == "/signin"
    assert trail == [("admitted",), ("unlock.refused",), ("internal",), ("assertion.invalid",)] and kept == []


@pytest.mark.anyio
async def test_a_revoke_on_the_page_waits_for_a_passkey_then_ends_the_device_s_sessions_and_key_line(
    tmp_path: Path,
) -> None:
    async with _page(tmp_path) as page, _listening(page.api, page.admission) as path:
        soft = Soft()
        await page.enrol(soft)

        async def revoke(device: str, request: str, counter: int) -> dict[str, Any]:
            asked = (await page.post(f"/call/{passkeys.REVOKE}", {"device": device, "request_id": request})).json()
            approval = asked["error"]["data"]["approval"]
            shown = (await page.post(f"/call/{approvals.GET}", {"approval": approval})).json()["result"]
            given = {"approval": approval, "response": soft.asserted(shown["publicKey"]["challenge"], counter)}
            return (await page.post(f"/call/{approvals.APPROVE}", given)).json()

        laptop = await session.opened(page.store, "laptop1", "nLAPTOP1", clock=lambda: page.clock[0])
        reader, writer = await asyncio.open_unix_connection(str(path))
        try:
            writer.write(_attach("laptop1") + _request("hello", 1))
            hello = json.loads(await asyncio.wait_for(reader.readline(), 10))
            unsent = list(page.sent)
            done = await revoke("laptop1", "r1", 1)
            ended = await asyncio.wait_for(reader.read(), 10)
        finally:
            writer.close()
        page.breaks[0] = True
        unwritten = await revoke("editor1", "r2", 2)
        last = await revoke("phone1", "r3", 3)
        gone = await page.admission.page(session.digest(laptop or "") or b"", "nLAPTOP1")
        guarded = (await page.get("/signin", LAPTOP)).status_code
        query = "SELECT operation, outcome FROM audit WHERE operation IN (?, ?) ORDER BY seq"
        trail = await page.rows(query, passkeys.REVOKE, approvals.APPROVE)
    lines = [line for files in page.sent for kept in files.values() for line in kept]
    assert "result" in hello and unsent == [] and done["result"]["revoked"] is True
    assert ended == b"" and page.told == ["laptop1", "editor1"] and gone is None and guarded == 403
    assert len(page.sent) == 1 and not any(LAPTOP_KEY.split()[1] in line for line in lines)
    assert _code(unwritten) == passkeys.UNWRITTEN and _code(last) == "device.last"
    asked, approved = (passkeys.REVOKE, approvals.REQUIRED), (approvals.APPROVE, approvals.APPROVED)
    revoked, last_one = (passkeys.REVOKE, "admitted"), (approvals.APPROVE, "device.last")
    told = (passkeys.REVOKE, passkeys.UNWRITTEN)
    assert trail == [asked, approved, revoked, asked, approved, revoked, told, asked, last_one]


@pytest.mark.anyio
async def test_two_revokes_approved_at_once_leave_a_computer_whose_passkey_approves(tmp_path: Path) -> None:
    async with _page(tmp_path) as page:
        phone = Soft()
        await page.enrol(phone)
        registration, options = await page.passkeys.approvals.enrol("laptop1")
        await page.passkeys.approvals.enrolled(registration, Soft(OTHER_SCALAR, COPY).registered(options))
        given: list[dict[str, str]] = []
        for request, device in (("r1", "laptop1"), ("r2", "phone1")):
            asked = (await page.post(f"/call/{passkeys.REVOKE}", {"device": device, "request_id": request})).json()
            approval = asked["error"]["data"]["approval"]
            shown = (await page.post(f"/call/{approvals.GET}", {"approval": approval})).json()["result"]
            given.append({"approval": approval, "response": phone.asserted(shown["publicKey"]["challenge"], 0)})
        answers = await asyncio.gather(*(page.post(f"/call/{approvals.APPROVE}", one) for one in given))
        left = await page.rows("SELECT count(*) FROM devices WHERE kind = 'computer' AND revoked_at IS NULL")
    codes = sorted(str(_code(answer.json()) or answer.json()["result"]["revoked"]) for answer in answers)
    assert codes == ["True", "device.last"] and left == [(1,)]


@pytest.mark.anyio
async def test_no_ceremony_is_served_to_a_stranger_a_cross_site_post_or_a_body_of_another_shape(
    tmp_path: Path,
) -> None:
    async with _page(tmp_path) as page:
        await page.link()
        waiting = [(await page.get(path)).status_code for path in ("/signin", "/unlock", "/static/page.css", "/enrol")]
        await page.enrol(Soft())
        signed = (await page.get("/signin")).status_code
        served = [
            (method, route.path)
            for route in page.app.app.app.routes
            if route.endpoint.__module__ == ceremony.__name__
            for method in sorted(route.methods)
            if method != "HEAD"
        ]
        strangers = {
            (method, path): (await page.client.request(method, path, headers={"x-forwarded-for": STRANGER})).status_code
            for method, path in served
        }
        posts = [path for method, path in served if method == "POST"]
        across = {
            (path, kind): {"sec-fetch-site": "cross-site", "content-type": kind}
            for path in posts
            for kind in (page_app.JSON, page_app.FORM)
        }
        crossed = {key: (await page.post(key[0], {}, **headers)).status_code for key, headers in across.items()}
        typed = {path: (await page.post(path, {}, **{"content-type": "text/plain"})).status_code for path in posts}
        shaped = (await page.post("/enrol/begin", {"link": "x", "more": "y"})).status_code
        style, script, other = [await page.get(f"/static/{name}") for name in ("page.css", "ceremony.js", "base.html")]
    assert len(served) == 17 and set(strangers.values()) == {403}
    assert waiting == [403, 403, 200, 200] and signed == 200
    assert set(crossed.values()) == {403} and set(typed.values()) == {415}
    assert shaped == 400
    assert style.headers["content-type"].startswith("text/css") and script.text.startswith("const bytes")
    assert other.status_code == 404 and "script-src 'self'" in style.headers["content-security-policy"]
